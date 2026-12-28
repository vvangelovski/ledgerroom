"""Bounded checkpoints for a quiesced, archive-only ledger."""

import json
from dataclasses import asdict
from datetime import datetime
from hashlib import sha256
from django.db import transaction
from ledgerroom import Event
from ledgerroom.s3 import Receipt, Unverified, envelope, key_for
from .models import Record, ArchiveReceipt, Pending

MAX_INDEX = 8 * 1024 * 1024
MAX_DATA = 64 * 1024 * 1024
PREFIX = "ledgerroom/checkpoints/v1/"


def validate(events):
    heads = {}
    ids = set()
    for e in events:
        k = (e.tenant, e.stream)
        identity = (e.tenant, e.event_id)
        if identity in ids or e.revision != heads.get(k, 0) + 1:
            raise Unverified("Duplicate identity or non-contiguous history")
        heads[k] = e.revision
        ids.add(identity)
    if not ids:
        raise Unverified("Empty checkpoint")


def checkpoint(archive, using="default"):
    entries = []
    events = []
    total = 0
    rows = (
        Record.objects.using(using)
        .select_related("archivereceipt", "pending")
        .order_by("pk")
    )
    for row in rows.iterator():
        if hasattr(row, "pending") or not hasattr(row, "archivereceipt"):
            raise Unverified("Every record must be acknowledged")
        saved = row.archivereceipt
        event = row.event()
        events.append(event)
        data = envelope(event)
        total += len(data)
        if total > MAX_DATA:
            raise Unverified("Checkpoint exceeds data limit")
        receipt = Receipt(saved.bucket, saved.key, saved.version, saved.retain_until)
        archive.verify(event, receipt)
        entries.append(
            dict(
                key=receipt.key,
                version=receipt.version,
                until=receipt.retain_until.isoformat(),
                size=len(data),
                digest=sha256(data).hexdigest(),
            )
        )
    validate(events)
    data = json.dumps(
        dict(schema=1, bucket=archive.bucket, entries=entries),
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    if len(data) > MAX_INDEX:
        raise Unverified("Checkpoint exceeds index limit")
    digest = sha256(data).hexdigest()
    key = PREFIX + digest
    result = archive.client.put_object(
        Bucket=archive.bucket, Key=key, Body=data, ChecksumAlgorithm="SHA256"
    )
    version = result.get("VersionId")
    stored, _ = archive.read_version(key, version, MAX_INDEX)
    if stored != data:
        raise Unverified("Index mismatch")
    return dict(digest=digest, version=version, count=len(entries))


def restore(archive, digest, version, *, using="default", apply=False, project=None):
    """Verify first, then import into an isolated empty target without delivery."""

    def ensure_empty():
        if any(
            m.objects.using(using).exists() for m in (Record, Pending, ArchiveReceipt)
        ):
            raise Unverified("Use an empty recovery database")

    ensure_empty()
    data, _ = archive.read_version(PREFIX + digest, version, MAX_INDEX)
    if sha256(data).hexdigest() != digest:
        raise Unverified("Checkpoint digest mismatch")
    index = json.loads(data)
    if index["schema"] != 1 or index["bucket"] != archive.bucket:
        raise Unverified("Unexpected checkpoint")
    verified = []
    remaining = MAX_DATA
    for item in index["entries"]:
        size = item["size"]
        if type(size) != int or not 0 < size <= remaining:
            raise Unverified("Invalid event size")
        remaining -= size
        raw, receipt = archive.read_version(item["key"], item["version"], size)
        if (
            len(raw) != size
            or sha256(raw).hexdigest() != item["digest"]
            or receipt.retain_until < datetime.fromisoformat(item["until"])
        ):
            raise Unverified("Event or retention mismatch")
        event = Event(**json.loads(raw)["event"])
        if envelope(event) != raw or key_for(event) != receipt.key:
            raise Unverified("Unexpected event envelope")
        verified.append((event, receipt))
    events = tuple(e for e, _ in verified)
    validate(events)
    if apply:
        with transaction.atomic(using=using):
            ensure_empty()
            for event, receipt in verified:
                row = Record.objects.using(using).create(**asdict(event))
                ArchiveReceipt.objects.using(using).create(
                    record=row, **asdict(receipt)
                )
            if project:
                project(events, using)
    return len(events)
