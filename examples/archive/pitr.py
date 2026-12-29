"""Disposable physical backup and named WAL target, driven by pitr.sh."""

from datetime import datetime, timedelta, timezone
import os
import subprocess
import sys
import django
from django.conf import settings
from .service import local_client


def main(engine, container, source, target):
    def inside(*args):
        subprocess.run(
            [engine, "exec", "-u", "postgres", container, *args], check=True, timeout=90
        )

    settings.configure(
        SECRET_KEY="drill",
        USE_TZ=True,
        INSTALLED_APPS=["ledgerroom.django"],
        DATABASES={
            alias: dict(
                ENGINE="django.db.backends.postgresql",
                HOST="127.0.0.1",
                PORT=int(port),
                NAME="drill",
                USER="postgres",
                PASSWORD=os.environ["POSTGRES_PASSWORD"],
            )
            for alias, port in (("default", source), ("recovered", target))
        },
    )
    django.setup()
    from django.core.management import call_command
    from django.db import connection
    from ledgerroom import Event
    from ledgerroom.django.store import DjangoStore
    from ledgerroom.django import guard
    from ledgerroom.django.recovery import checkpoint, verify_local
    from ledgerroom.django.projections import DjangoSnapshots, inspect_projection
    from ledgerroom.projections import Projection
    from ledgerroom.s3 import S3Archive, Unverified

    client = local_client()
    bucket = "ledgerroom-pitr"
    client.create_bucket(Bucket=bucket, ObjectLockEnabledForBucket=True)
    client.put_object_lock_configuration(
        Bucket=bucket,
        ObjectLockConfiguration={
            "ObjectLockEnabled": "Enabled",
            "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 2}},
        },
    )
    archive = S3Archive(
        client, bucket, minimum_until=datetime.now(timezone.utc) + timedelta(days=1)
    )
    call_command("migrate", verbosity=0)
    guard.install()
    inside("pg_basebackup", "-D", "/tmp/recovered", "-X", "stream", "-c", "fast")
    store = DjangoStore()

    def append(n):
        store.append(Event("shop", "stock", n, str(n), "receipt", "{}"))

    append(1)
    store.archive(archive)
    anchor = checkpoint(archive)
    append(2)
    projection = Projection("count", 1, int, lambda count, event: count + 1)
    projection.run(store, "shop", "stock", snapshots=DjangoSnapshots())
    with connection.cursor() as c:
        c.execute("SELECT pg_create_restore_point('before_ack')")
    store.archive(archive)
    append(3)
    store.archive(archive)
    later = checkpoint(archive)
    with connection.cursor() as c:
        c.execute("SELECT pg_walfile_name(pg_current_wal_insert_lsn())")
        segment = c.fetchone()[0]
        c.execute("SELECT pg_switch_wal()")
    inside(
        "sh",
        "-ec",
        """
    for n in $(seq 1 50); do
        test -e "$PGDATA/pg_wal/archive_status/$1.done" && break
        sleep 1
    done
    test -e "$PGDATA/pg_wal/archive_status/$1.done"
    cd /tmp/recovered
    cat >>postgresql.auto.conf <<'CONF'
port=5433
archive_mode=off
restore_command='cp /tmp/wal-%f %p'
recovery_target_name='before_ack'
recovery_target_action='promote'
CONF
    touch recovery.signal
    pg_ctl -D . -l /tmp/recovery.log -w start || { cat /tmp/recovery.log; exit 1; }
    """,
        "sh",
        segment,
    )
    recovered = DjangoStore("recovered")

    def verify(ref):
        return verify_local(archive, ref["digest"], ref["version"], using="recovered")

    report = verify(anchor)
    if (
        report != dict(verified=1, uncheckpointed=1)
        or not guard.status("recovered")["installed"]
    ):
        raise RuntimeError("Unexpected recovery coverage or guard")
    try:
        verify(later)
    except Unverified as exc:
        if "Missing local history" not in str(exc):
            raise
    else:
        raise RuntimeError("Future checkpoint accepted")
    if recovered.pending.get().record.revision != 2:
        raise RuntimeError("Expected the pre-acknowledgment job")
    if (
        inspect_projection(projection, "shop", "stock", using="recovered", verify=True)[
            "status"
        ]
        != "verified"
    ):
        raise RuntimeError("Recovered projection differs")
    print(
        "PITR verified",
        report,
        "pending revision 2, later checkpoint rejected, projection verified",
    )
    inside("pg_ctl", "-D", "/tmp/recovered", "-m", "fast", "stop")


if __name__ == "__main__":
    main(*sys.argv[1:])
