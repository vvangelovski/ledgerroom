from dataclasses import asdict
from django.db.models import F
from django.utils import timezone
from django.db import transaction, IntegrityError
from ledgerroom import Capabilities, Conflict, retry
from .models import Record, Pending, ArchiveReceipt


class DjangoStore:
    capabilities = Capabilities(True, True)

    def __init__(self, using="default"):
        self.using = using
        self.records = Record.objects.using(using)
        self.pending = Pending.objects.using(using)

    def read(self, tenant, stream):
        return tuple(
            r.event()
            for r in self.records.filter(tenant=tenant, stream=stream).order_by(
                "revision"
            )
        )

    def append(self, event):
        ids = self.records.filter(tenant=event.tenant, event_id=event.event_id)
        history = self.records.filter(tenant=event.tenant, stream=event.stream)
        if (
            event.revision > 1
            and not history.filter(revision=event.revision - 1).exists()
        ):
            if old := ids.first():
                return retry(old.event(), event)
            raise Conflict(event.stream)
        try:
            with transaction.atomic(using=self.using):
                row = self.records.create(**asdict(event))
                self.pending.create(record=row)
        except IntegrityError:
            if old := ids.first():
                return retry(old.event(), event)
            if history.filter(revision=event.revision).exists():
                raise Conflict(event.stream) from None
            raise
        return event

    def drain(self, send, limit=100):
        """Deliver at least once. Run one worker outside business transactions."""
        if not transaction.get_autocommit(self.using):
            raise RuntimeError("Drain outside transactions")
        count = 0
        for item in self.pending.select_related("record").order_by("record_id")[:limit]:
            send(item.record.event())
            self.pending.filter(pk=item.pk).delete()
            count += 1
        return count

    def archive(self, backend, limit=100):
        """Use as the sole consumer of this outbox. Requires USE_TZ."""
        from django.conf import settings

        if not settings.USE_TZ or not transaction.get_autocommit(self.using):
            raise RuntimeError("Archive outside transactions with USE_TZ enabled")
        count = 0
        for item in self.pending.select_related("record").order_by("record_id")[:limit]:
            try:
                receipt = backend.store(item.record.event())
            except Exception:
                self.pending.filter(pk=item.pk).update(
                    archive_failures=F("archive_failures") + 1,
                    last_failure_at=timezone.now(),
                )
                raise
            with transaction.atomic(using=self.using):
                ArchiveReceipt.objects.using(self.using).create(
                    record_id=item.pk, **asdict(receipt)
                )
                self.pending.filter(pk=item.pk).delete()
            count += 1
        return count
