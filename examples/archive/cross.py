"""Disposable PostgreSQL -> RustFS -> MySQL drill. Each phase owns a fresh interpreter."""

import json
import os
import resource
import signal
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from time import perf_counter


def phase(stage, source):
    import django
    from django.conf import settings
    import pymysql

    pymysql.install_as_MySQLdb()
    seed = stage == "seed"
    settings.configure(
        SECRET_KEY="local drill",
        USE_TZ=True,
        INSTALLED_APPS=["ledgerroom.django"],
        DATABASES={
            "default": {
                "ENGINE": "django.db.backends.postgresql"
                if seed
                else "django.db.backends.mysql",
                "HOST": "127.0.0.1",
                "NAME": "drill",
                "PORT": int(os.environ["DRILL_PG_PORT" if seed else "DRILL_MY_PORT"]),
                "USER": "postgres" if seed else "root",
                "PASSWORD": os.environ[
                    "POSTGRES_PASSWORD" if seed else "MYSQL_ROOT_PASSWORD"
                ],
            }
        },
    )
    django.setup()
    from botocore.exceptions import ClientError
    from django.core.management import call_command
    from ledgerroom import Event
    from ledgerroom.django.models import Record, ArchiveReceipt, Pending, SendPending
    from ledgerroom.django.store import DjangoStore
    from ledgerroom.django.recovery import checkpoint, restore, verify_local
    from ledgerroom.s3 import S3Archive
    from .service import local_client

    call_command("migrate", verbosity=0)
    client = local_client()
    bucket = "ledgerroom-cross"
    archive = S3Archive(
        client, bucket, minimum_until=datetime.now(timezone.utc) + timedelta(days=1)
    )

    def balances():
        from ledgerroom.projections import Projection
        from ledgerroom.django.projections import DjangoSnapshots, inspect_projection

        projection = Projection(
            "stock",
            1,
            int,
            lambda total, event: total + json.loads(event.body)["units"],
        )
        result = {}
        for tenant, stream in Record.objects.values_list("tenant", "stream").distinct():
            current = projection.run(
                DjangoStore(), tenant, stream, snapshots=DjangoSnapshots(), rebuild=True
            )
            if (
                inspect_projection(projection, tenant, stream, verify=True)["status"]
                != "verified"
            ):
                raise RuntimeError("Projection verification failed")
            result[f"{tenant}/{stream}"] = current.state
        return result

    def snapshot():
        fields = (
            "tenant",
            "stream",
            "revision",
            "event_id",
            "kind",
            "body",
            "envelope_schema",
            "archivereceipt__bucket",
            "archivereceipt__key",
            "archivereceipt__version",
            "archivereceipt__retain_until",
        )
        return sorted(
            [*row[:-1], row[-1].isoformat()]
            for row in Record.objects.values_list(*fields)
        )

    def empty():
        for model in (Record, ArchiveReceipt, Pending, SendPending):
            if model.objects.exists():
                raise RuntimeError(f"Partial restore in {model.__name__}")

    if seed:
        client.create_bucket(Bucket=bucket, ObjectLockEnabledForBucket=True)
        client.put_object_lock_configuration(
            Bucket=bucket,
            ObjectLockConfiguration={
                "ObjectLockEnabled": "Enabled",
                "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 2}},
            },
        )
        store = DjangoStore()
        anchor = None
        for tenant in ("north", "south"):
            for index in range(20):
                store.append(
                    Event(
                        tenant,
                        f"stock:{index % 4}",
                        1 + index // 4,
                        str(index),
                        "added",
                        json.dumps({"units": index}),
                    )
                )
            if store.archive(archive) != 20:
                raise RuntimeError("Archive incomplete")
            anchor = checkpoint(archive, base=anchor)
        return {"rows": snapshot(), "anchor": anchor, "balances": balances()}

    empty()
    anchor = source["anchor"]
    args = (archive, anchor["digest"], anchor["version"])
    if stage == "missing":
        read = archive.read_version
        missing = source["missing_key"]

        def hide(key, version, limit):
            return read(key + ".missing" if key == missing else key, version, limit)

        archive.read_version = hide
        try:
            restore(*args, apply=True)
        except ClientError as exc:
            if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                raise
        else:
            raise RuntimeError("Accepted missing object")
        empty()
        return {"missing": "refused"}
    if stage == "interrupt":

        def kill(events, using):
            if Record.objects.count() != 40 or ArchiveReceipt.objects.count() != 40:
                raise RuntimeError("Import did not reach projection")
            print("imported", flush=True)
            os.kill(os.getpid(), signal.SIGKILL)

        restore(*args, apply=True, project=kill)
        raise RuntimeError("Expected worker death")

    start = perf_counter()
    count = restore(*args, apply=True)
    elapsed = perf_counter() - start
    if count != 40 or ArchiveReceipt.objects.count() != count:
        raise RuntimeError("Restored events or receipts differ")
    if Pending.objects.exists() or SendPending.objects.exists():
        raise RuntimeError("Recovery queued side effects")
    if verify_local(*args) != {"verified": 40, "uncheckpointed": 0}:
        raise RuntimeError("Verification failed")
    projected = balances()
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {
        "events": count,
        "balances": projected,
        "verified_projections": len(projected),
        "streams": Record.objects.values("tenant", "stream").distinct().count(),
        "rows": snapshot(),
        "receipts": count,
        "restore_seconds": round(elapsed, 3),
        "process_peak_mib": round(
            rss / (1048576 if sys.platform == "darwin" else 1024), 2
        ),
    }


def main():
    source = None
    for stage in ("seed", "missing", "interrupt", "restore"):
        env = os.environ.copy()
        payload = None
        if stage != "seed":
            env.pop("POSTGRES_PASSWORD")
            env.pop("DRILL_PG_PORT")
            payload = {"anchor": source["anchor"]}
            if stage == "missing":
                payload["missing_key"] = source["rows"][-1][8]
        child = subprocess.run(
            [sys.executable, "-m", "examples.archive.cross", stage],
            input=json.dumps(payload),
            env=env,
            stdout=subprocess.PIPE,
            text=True,
            timeout=180,
        )
        if stage == "interrupt":
            if (
                child.returncode != -signal.SIGKILL
                or child.stdout.strip() != "imported"
            ):
                raise RuntimeError("Worker did not die at projection boundary")
            print("Killed restore process before commit")
        else:
            child.check_returncode()
            data = json.loads(child.stdout)
            if stage == "seed":
                source = data
            else:
                if stage == "restore" and (
                    data.pop("rows") != source["rows"]
                    or data.pop("balances") != source["balances"]
                    or data["streams"] != 8
                ):
                    raise RuntimeError("Cross-database history or receipts differ")
                print(json.dumps(data))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        main()
    else:
        print(json.dumps(phase(sys.argv[1], json.load(sys.stdin))))
