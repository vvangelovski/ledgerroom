"""Local checkpoint benchmark. No server or AWS credentials required."""

import argparse
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import time
import resource
import sys


class LocalObjects:
    """Disk fixture emulating immutable version reads without network latency."""

    def __init__(self, db):
        self.db = db
        db.execute("create table objects (k text primary key, body blob)")
        self.until = datetime(2099, 1, 1, tzinfo=timezone.utc)
        self.reads = 0
        self.seconds = 0

    def put_object(self, Key, Body, **kwargs):
        start = time.perf_counter()
        self.db.execute("insert or ignore into objects values (?,?)", (Key, Body))
        self.seconds += time.perf_counter() - start
        return {"VersionId": "fixture"}

    def get_object(self, Key, VersionId, **kwargs):
        start = time.perf_counter()
        if VersionId != "fixture":
            raise ValueError(VersionId)
        if Key.startswith("ledgerroom/v1/"):
            self.reads += 1
        data = self.db.execute("select body from objects where k=?", (Key,)).fetchone()[
            0
        ]
        self.seconds += time.perf_counter() - start
        return dict(
            VersionId=VersionId,
            Body=BytesIO(data),
            ObjectLockMode="COMPLIANCE",
            ObjectLockRetainUntilDate=self.until,
        )


def run(folder, n):
    import django
    from django.conf import settings

    settings.configure(
        SECRET_KEY="fixture",
        USE_TZ=True,
        INSTALLED_APPS=["ledgerroom.django"],
        DATABASES={
            name: dict(ENGINE="django.db.backends.sqlite3", NAME=str(folder / name))
            for name in ("default", "target")
        },
    )
    django.setup()
    from django.core.management import call_command
    from django.db import connections, transaction
    from ledgerroom.django.models import Record, ArchiveReceipt
    from ledgerroom.django.recovery import checkpoint, restore
    from ledgerroom.s3 import S3Archive, key_for, envelope

    for alias in settings.DATABASES:
        call_command("migrate", database=alias, verbosity=0)
    db = sqlite3.connect(folder / "objects")
    client = LocalObjects(db)
    archive = S3Archive(
        client, "fixture", minimum_until=datetime(2098, 1, 1, tzinfo=timezone.utc)
    )

    def timed(label, fn, expected):
        client.reads = client.seconds = 0
        start = time.perf_counter()
        result = fn()
        db.commit()
        elapsed = time.perf_counter() - start
        if client.reads != expected:
            raise RuntimeError(client.reads)
        print(
            f"{label}: {elapsed:.3f}s, object SQL {client.seconds:.3f}s, event reads {client.reads}",
            flush=True,
        )
        return result

    @transaction.atomic
    def seed(start, stop):
        for offset in range(start, stop, 500):
            rows = [
                Record(
                    tenant="demo",
                    stream=str(i % 100),
                    revision=i // 100 + 1,
                    event_id=str(i),
                    kind="receipt",
                    body='{"text":"' + ("a" * 640) + '"}',
                )
                for i in range(offset, min(offset + 500, stop))
            ]
            Record.objects.bulk_create(rows)
            receipts = []
            for r in rows:
                e = r.event()
                key = key_for(e)
                client.put_object(Key=key, Body=envelope(e))
                receipts.append(
                    ArchiveReceipt(
                        record=r,
                        bucket="fixture",
                        key=key,
                        version="fixture",
                        retain_until=client.until,
                    )
                )
            ArchiveReceipt.objects.bulk_create(receipts)

    split = n * 9 // 10
    timed("seed", lambda: seed(0, split), 0)
    base = timed("base", lambda: checkpoint(archive), split)
    timed("append fixture", lambda: seed(split, n), 0)
    tip = timed("incremental", lambda: checkpoint(archive, base=base), n - split)
    timed("full", lambda: checkpoint(archive), n)
    args = (archive, tip["digest"], tip["version"])
    timed("verify", lambda: restore(*args, using="target"), n)
    count = timed("restore", lambda: restore(*args, using="target", apply=True), n)
    if count != n or ArchiveReceipt.objects.using("target").count() != n:
        raise RuntimeError("count mismatch")
    for model in (Record, ArchiveReceipt):

        def rows(alias, model=model):
            return model.objects.using(alias).order_by("pk").values_list().iterator()

        if any(a != b for a, b in zip(rows("default"), rows("target"), strict=True)):
            raise RuntimeError("data mismatch")
    print(
        "Verified",
        n,
        "events and receipts. Peak RSS MiB",
        round(
            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            / (1048576 if sys.platform == "darwin" else 1024),
            1,
        ),
    )
    connections.close_all()
    db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--events", type=int, default=100000)
    with TemporaryDirectory() as folder:
        run(Path(folder), parser.parse_args().events)
