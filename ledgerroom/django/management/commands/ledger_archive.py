import json
from collections import Counter
from dataclasses import asdict
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.module_loading import import_string
from ledgerroom.django.models import Record, Pending, ArchiveReceipt


class Command(BaseCommand):
    help = "Audit all local archive receipts or recover one lost acknowledgement."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["audit", "recover"])
        parser.add_argument("--database", default="default")
        parser.add_argument("--record", type=int)
        parser.add_argument("--object-version")
        parser.add_argument("--apply", action="store_true")

    def handle(self, action, database, record, object_version, apply, **options):
        version = object_version
        if not settings.USE_TZ:
            raise CommandError("Enable USE_TZ")
        if action == "audit" and (record is not None or version is not None or apply):
            raise CommandError("audit takes no recovery options")
        if action == "recover" and (not record or not version):
            raise CommandError("Supply --record and --object-version")
        factory = getattr(settings, "LEDGERROOM_ARCHIVE_FACTORY", None)
        if not factory:
            raise CommandError("Set LEDGERROOM_ARCHIVE_FACTORY")
        if isinstance(factory, str):
            factory = import_string(factory)
        backend = factory()
        records = Record.objects.using(database)
        if action == "recover":
            return self.recover(records, backend, record, version, apply, database)
        from ledgerroom.s3 import Receipt, Unverified

        counts = Counter()
        stream = None
        previous = 0
        for row in (
            records.select_related("pending", "archivereceipt")
            .order_by("tenant", "stream", "revision")
            .iterator(chunk_size=250)
        ):
            if stream != (row.tenant, row.stream):
                stream = (row.tenant, row.stream)
                previous = 0
            if row.revision != previous + 1:
                self.issue(counts, row, "revision_gap")
            previous = row.revision
            pending = getattr(row, "pending", None)
            saved = getattr(row, "archivereceipt", None)
            if pending and saved:
                self.issue(counts, row, "inconsistent")
            elif pending:
                self.issue(
                    counts, row, "failed" if pending.archive_failures else "pending"
                )
            elif not saved:
                self.issue(counts, row, "untracked")
            else:
                try:
                    backend.verify(
                        row.event(),
                        Receipt(
                            saved.bucket, saved.key, saved.version, saved.retain_until
                        ),
                    )
                except (Unverified, ValueError, TypeError):
                    self.issue(counts, row, "unverified")
                except Exception:
                    self.issue(counts, row, "verification_error")
                else:
                    counts["verified"] += 1
        self.stdout.write(json.dumps({"counts": counts}, sort_keys=True))
        if any(key != "verified" for key in counts):
            raise CommandError("Archive audit found issues")

    def issue(self, counts, row, status):
        counts[status] += 1
        self.stdout.write(json.dumps(dict(record=row.pk, status=status)))

    def recover(self, records, backend, record, version, apply, database):
        row = records.filter(
            pk=record, pending__isnull=False, archivereceipt__isnull=True
        ).first()
        if not row:
            raise CommandError("Expected a pending record without a receipt")
        try:
            event = row.event()
            receipt = backend.inspect(event, version)
        except Exception as error:
            raise CommandError(
                f"Verification failed ({type(error).__name__})"
            ) from None
        if apply:
            with transaction.atomic(using=database):
                current = records.select_for_update().get(pk=record)
                if current.event() != event:
                    raise CommandError("Event changed during verification")
                deleted, _ = (
                    Pending.objects.using(database)
                    .filter(
                        Q(lease=None) | Q(available_at__lte=timezone.now()),
                        record_id=record,
                    )
                    .delete()
                )
                if deleted != 1:
                    raise CommandError("Pending delivery changed")
                ArchiveReceipt.objects.using(database).create(
                    record_id=record, **asdict(receipt)
                )
        self.stdout.write(
            json.dumps(
                dict(record=record, status="recovered" if apply else "verified_dry_run")
            )
        )
