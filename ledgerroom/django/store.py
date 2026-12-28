from dataclasses import asdict
from django.db import transaction, IntegrityError
from ledgerroom import Capabilities, Conflict, retry
from .models import Record, Pending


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
