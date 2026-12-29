"""Paged checkpoints and disk-backed restore for an offline ledger."""

import json
import sqlite3
from contextlib import contextmanager, closing
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from django.db import transaction
from ledgerroom import Event
from ledgerroom.wire import decode, MAX_EVENT
from ledgerroom.s3 import Receipt, Unverified, envelope, key_for
from .models import Record, ArchiveReceipt, Pending, ProjectionState

MAX_INDEX = 8 * 1024 * 1024

PAGE = 500
PREFIX = "ledgerroom/checkpoints/v1/"


@contextmanager
def _scratch():
    with TemporaryDirectory(prefix="ledgerroom-") as folder:
        with closing(sqlite3.connect(Path(folder) / "stage.db")) as db:
            db.executescript("""
            CREATE TABLE pages (data BLOB);
            CREATE TABLE heads (tenant TEXT, stream TEXT, rev INTEGER, PRIMARY KEY(tenant,stream));
            CREATE TABLE staged (tenant TEXT, stream TEXT, revision INTEGER, event_id TEXT, kind TEXT, body TEXT, bucket TEXT, key TEXT, version TEXT, until_date TEXT, UNIQUE(tenant,event_id));
            """)
            yield db


def _advance(db, e):
    if e.revision == 1:
        cursor = db.execute(
            "INSERT OR IGNORE INTO heads VALUES (?,?,1)", (e.tenant, e.stream)
        )
    else:
        cursor = db.execute(
            "UPDATE heads SET rev=? WHERE tenant=? AND stream=? AND rev=?",
            (e.revision, e.tenant, e.stream, e.revision - 1),
        )
    if not cursor.rowcount:
        raise Unverified("Non-contiguous history")


def _entries(archive, anchor, db):
    count = None
    while anchor:
        digest = anchor["digest"]
        data, _ = archive.read_version(PREFIX + digest, anchor["version"], MAX_INDEX)
        if sha256(data).hexdigest() != digest:
            raise Unverified("Checkpoint digest mismatch")
        index = json.loads(data)
        if index["schema"] not in (1, 2) or index["bucket"] != archive.bucket:
            raise Unverified("Unexpected checkpoint")
        entries = index["entries"]
        total = index["count"] if index["schema"] == 2 else len(entries)
        if (
            not entries
            or (count is not None and total != count)
            or total < len(entries)
        ):
            raise Unverified("Invalid checkpoint count")
        count = total - len(entries)
        anchor = index["parent"] if index["schema"] == 2 else None
        if bool(anchor) != bool(count):
            raise Unverified("Invalid checkpoint chain")
        db.execute("INSERT INTO pages VALUES (?)", (data,))
    for (raw,) in db.execute("SELECT data FROM pages ORDER BY rowid DESC"):
        yield from json.loads(raw)["entries"]


def _write(archive, page, parent, count):
    data = json.dumps(
        dict(schema=2, bucket=archive.bucket, parent=parent, count=count, entries=page),
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    if len(data) > MAX_INDEX:
        raise Unverified("Index too large")
    digest = sha256(data).hexdigest()
    key = PREFIX + digest
    result = archive.client.put_object(
        Bucket=archive.bucket, Key=key, Body=data, ChecksumAlgorithm="SHA256"
    )
    version = result.get("VersionId")
    stored, _ = archive.read_version(key, version, MAX_INDEX)
    if stored != data:
        raise Unverified("Index mismatch")
    return dict(digest=digest, version=version)


def _rows(using):
    rows = (
        Record.objects.using(using)
        .select_related("archivereceipt", "pending")
        .order_by("pk")
    )
    last = None
    while True:
        batch = list((rows if last is None else rows.filter(pk__gt=last))[:PAGE])
        if not batch:
            return
        yield from batch
        last = batch[-1].pk


def checkpoint(archive, using="default", *, base=None):
    with _scratch() as db:
        parent = {k: base[k] for k in ("digest", "version")} if base else None
        prior = _entries(archive, parent, db)
        page = []
        count = 0
        for row in _rows(using):
            if hasattr(row, "pending") or not hasattr(row, "archivereceipt"):
                raise Unverified("Every record must be acknowledged")
            saved = row.archivereceipt
            event = row.event()
            _advance(db, event)
            data = envelope(event)
            if len(data) > MAX_EVENT:
                raise Unverified("Event too large")
            receipt = Receipt(
                saved.bucket, saved.key, saved.version, saved.retain_until
            )
            item = dict(
                key=receipt.key,
                version=receipt.version,
                until=receipt.retain_until.isoformat(),
                size=len(data),
                digest=sha256(data).hexdigest(),
            )
            count += 1
            old = next(prior, None)
            if old is not None:
                if saved.bucket != archive.bucket or item != old:
                    raise Unverified("Base history changed")
                continue
            archive.verify(event, receipt)
            page.append(item)
            if len(page) == PAGE:
                parent = _write(archive, page, parent, count)
                page = []
        if not count or next(prior, None) is not None:
            raise Unverified("Empty or truncated source")
        if page:
            parent = _write(archive, page, parent, count)
        return dict(**parent, count=count)


def _stage(db, archive, item):
    size = item["size"]
    if type(size) != int or not 0 < size <= MAX_EVENT:
        raise Unverified("Invalid event size")
    raw, r = archive.read_version(item["key"], item["version"], size)
    if (
        len(raw) != size
        or sha256(raw).hexdigest() != item["digest"]
        or r.retain_until < datetime.fromisoformat(item["until"])
    ):
        raise Unverified("Event or retention mismatch")
    e = decode(raw)
    if key_for(e) != r.key:
        raise Unverified("Unexpected event envelope")
    _advance(db, e)
    try:
        db.execute(
            "INSERT INTO staged VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                e.tenant,
                e.stream,
                e.revision,
                e.event_id,
                e.kind,
                e.body,
                r.bucket,
                r.key,
                r.version,
                r.retain_until.isoformat(),
            ),
        )
    except sqlite3.IntegrityError as error:
        raise Unverified("Duplicate identity") from error


def _batches(cursor):
    batch = []
    size = 0
    for row in cursor:
        batch.append(row)
        size += len(row[5])
        if len(batch) >= PAGE or size >= 4 * 1024 * 1024:
            yield batch
            batch = []
            size = 0
    if batch:
        yield batch


def _import(db, using):
    records = Record.objects.using(using)
    cursor = db.execute("SELECT * FROM staged ORDER BY rowid")
    last = 0
    for batch in _batches(cursor):
        rows = [Record(None, *row[:6]) for row in batch]
        records.bulk_create(rows)
        if rows[0].pk is None:
            # MySQL does not return generated keys for bulk inserts.
            generated = list(
                records.filter(pk__gt=last)
                .order_by("pk")
                .values_list("pk", "tenant", "event_id")[: len(rows)]
            )
            ids = {(t, i): pk for pk, t, i in generated}
            for row in rows:
                row.pk = ids[row.tenant, row.event_id]
            last = generated[-1][0]
        ArchiveReceipt.objects.using(using).bulk_create(
            [
                ArchiveReceipt(
                    record_id=row.pk,
                    bucket=data[6],
                    key=data[7],
                    version=data[8],
                    retain_until=datetime.fromisoformat(data[9]),
                )
                for row, data in zip(rows, batch, strict=True)
            ]
        )


def restore(archive, digest, version, *, using="default", apply=False, project=None):
    def ensure_empty():
        if any(
            m.objects.using(using).exists()
            for m in (Record, Pending, ArchiveReceipt, ProjectionState)
        ):
            raise Unverified("Use an empty recovery database")

    ensure_empty()
    with _scratch() as db:
        count = 0
        for item in _entries(archive, dict(digest=digest, version=version), db):
            _stage(db, archive, item)
            count += 1
        if apply:
            with transaction.atomic(using=using):
                ensure_empty()
                _import(db, using)
                if project:
                    project(
                        (
                            Event(*r)
                            for r in db.execute(
                                "SELECT tenant,stream,revision,event_id,kind,body FROM staged ORDER BY rowid"
                            )
                        ),
                        using,
                    )
        return count


def verify_local(archive, digest, version, *, using="default"):
    """Check local canonical bytes against an independently trusted reference."""
    with _scratch() as db:
        rows = _rows(using)
        checked = 0
        for item in _entries(archive, dict(digest=digest, version=version), db):
            row = next(rows, None)
            if row is None:
                raise Unverified("Missing local history")
            event = row.event()
            data = envelope(event)
            if (
                len(data) != item["size"]
                or key_for(event) != item["key"]
                or sha256(data).hexdigest() != item["digest"]
            ):
                raise Unverified("Local history differs from checkpoint")
            checked += 1
        return dict(verified=checked, uncheckpointed=sum(1 for _ in rows))
