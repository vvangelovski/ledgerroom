"""A parent removes only its own disposable database between two child processes."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from io import StringIO


def project(events, using):
    from examples.stock.models import Stock

    from examples.stock.schemas import receipts

    balances = {}
    for event in events:
        if not event.stream.startswith("stock:"):
            raise ValueError("Unknown stock event")
        key = (event.tenant, event.stream)
        previous = balances.get(key, (0, 0, None))
        body = receipts.decode(event).payload
        balances[key] = (
            previous[0] + body["units"],
            event.revision,
            body["receiver"],
        )
    for (workspace, stream), (quantity, revision, receiver) in balances.items():
        Stock.objects.using(using).create(
            pk=int(stream[6:]),
            workspace=workspace,
            quantity=quantity,
            revision=revision,
            receiver=receiver,
        )


def run(phase, path):
    from django.conf import settings
    from examples.stock.settings import INSTALLED_APPS

    settings.configure(
        SECRET_KEY="temporary",
        USE_TZ=True,
        INSTALLED_APPS=INSTALLED_APPS,
        DATABASES={
            "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(path)}
        },
        DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
    )
    import django

    django.setup()
    from django.core.management import call_command
    from engineroom import ActorRef, CallContext, Status
    from ledgerroom.django.models import Record, ArchiveReceipt, Pending, SendPending
    from ledgerroom.django.recovery import restore
    from ledgerroom.s3 import S3Archive
    from examples.stock.models import Stock
    from examples.stock.operations import warehouse
    from .service import local_client

    call_command("migrate", run_syncdb=True, verbosity=0)
    client = local_client()
    bucket = "ledgerroom-drill"
    archive = S3Archive(
        client, bucket, minimum_until=datetime.now(timezone.utc) + timedelta(days=1)
    )
    settings.LEDGERROOM_ARCHIVE_FACTORY = lambda: archive
    settings.LEDGERROOM_DUAL_OUTBOX = True
    delivered = []
    settings.LEDGERROOM_SEND = delivered.append

    def fingerprint():
        tables = [
            list(m.objects.order_by("pk").values())
            for m in (Stock, Record, ArchiveReceipt)
        ]
        return sha256(
            json.dumps(tables, sort_keys=True, default=str).encode()
        ).hexdigest()

    if phase == "seed":
        client.create_bucket(Bucket=bucket, ObjectLockEnabledForBucket=True)
        client.put_object_lock_configuration(
            Bucket=bucket,
            ObjectLockConfiguration={
                "ObjectLockEnabled": "Enabled",
                "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 2}},
            },
        )
        options = {}
        for workspace, quantities in [("north", [4, 3]), ("south", [8, 2])]:
            item = Stock.objects.create(workspace=workspace, receiver="alice")
            for i, qty in enumerate(quantities):
                settings.STOCK_WRITE_V1 = i == 0
                context = CallContext(
                    actor=ActorRef("user", "warehouse", "alice"),
                    workspace=workspace,
                    correlation_id=f"{workspace}-{i}",
                )
                outcome = warehouse.execute(
                    context,
                    item.pk,
                    operation="receive",
                    version=1,
                    expected_revision=str(i),
                    data={"delivery_id": str(i), "quantity": qty},
                )
                if outcome.status != Status.OK:
                    raise RuntimeError(outcome.status)
            batch = StringIO()
            call_command("ledger_outbox", "work", destination="archive", stdout=batch)
            if json.loads(batch.getvalue())["delivered"] != len(quantities):
                raise RuntimeError("Incomplete archive batch")
            out = StringIO()
            call_command("ledger_checkpoint", "create", stdout=out, **options)
            anchor = json.loads(out.getvalue())
            options = dict(base_digest=anchor["digest"], base_version=anchor["version"])
        if SendPending.objects.count() != 4:
            raise RuntimeError("Archive consumed sender jobs")
        call_command("ledger_outbox", "work", destination="send", stdout=StringIO())
        if delivered != [r.event() for r in Record.objects.order_by("pk")]:
            raise RuntimeError("Sender mismatch")
        print(
            json.dumps(
                dict(anchor=json.loads(out.getvalue()), fingerprint=fingerprint())
            )
        )
    else:
        anchor = json.load(sys.stdin)
        call_command(
            "ledger_checkpoint",
            "restore",
            digest=anchor["digest"],
            object_version=anchor["version"],
            stdout=StringIO(),
        )
        if Record.objects.exists():
            raise RuntimeError("Dry run wrote data")
        restore(
            archive, anchor["digest"], anchor["version"], apply=True, project=project
        )
        call_command("ledger_archive", "audit", stdout=StringIO())
        settings.LEDGERROOM_SCHEMAS = "examples.stock.schemas.receipts"
        call_command("ledger_schemas", stdout=StringIO())
        if (
            Record.objects.filter(kind="stock.received.v1").count() != 2
            or Record.objects.filter(kind="stock.received.v2").count() != 2
        ):
            raise RuntimeError("Original event formats changed")
        verified = StringIO()
        call_command(
            "ledger_checkpoint",
            "verify",
            digest=anchor["digest"],
            object_version=anchor["version"],
            stdout=verified,
        )
        if json.loads(verified.getvalue()) != dict(
            verified=anchor["count"], uncheckpointed=0
        ):
            raise RuntimeError("Checkpoint mismatch")
        if Pending.objects.exists() or SendPending.objects.exists():
            raise RuntimeError("Duplicate delivery queued")
        print(
            json.dumps(
                dict(
                    fingerprint=fingerprint(),
                    balances=dict(Stock.objects.values_list("workspace", "quantity")),
                    receipts=ArchiveReceipt.objects.count(),
                )
            )
        )


def main():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "stock.sqlite3"

        def child(phase, anchor=None):
            result = subprocess.run(
                [sys.executable, "-m", "examples.archive.drill", phase, str(path)],
                input=json.dumps(anchor),
                text=True,
                check=True,
                capture_output=False,
                stdout=subprocess.PIPE,
            )
            return json.loads(result.stdout)

        original = child("seed")
        path.unlink()
        print("Removed disposable SQLite database", flush=True)
        rebuilt = child("restore", original["anchor"])
        if original["fingerprint"] != rebuilt["fingerprint"]:
            raise RuntimeError("Restored data differs")
        print("Stock, events and receipts match", rebuilt)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        main()
    else:
        run(sys.argv[1], Path(sys.argv[2]))
