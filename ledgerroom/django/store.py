from dataclasses import asdict
from .delivery import deliver, check_mode
from django.db import transaction, IntegrityError
from ledgerroom import Capabilities, Conflict, _retry
from .models import Record, Pending, SendPending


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
                return _retry(old.event(), event)
            raise Conflict(event.stream)
        try:
            with transaction.atomic(using=self.using):
                dual = check_mode(self.using, initialize=True)
                row = self.records.create(**asdict(event))
                self.pending.create(record=row, archive_only=dual)
                if dual:
                    SendPending.objects.using(self.using).create(record=row)
        except IntegrityError:
            if old := ids.first():
                return _retry(old.event(), event)
            if history.filter(revision=event.revision).exists():
                raise Conflict(event.stream) from None
            raise
        return event

    def drain(self, send, limit=100):
        """Fail fast and leave a failed delivery immediately eligible."""
        return deliver(self, send, limit, False, None)["delivered"]

    def archive(self, backend, limit=100):
        if hasattr(backend, "preflight"):
            backend.preflight()
        return deliver(self, backend.store, limit, True, None)["delivered"]

    def work(self, *, send=None, archive=None, limit=100, policy=None, stopped=None):
        """Process up to limit attempts with leases and persistent retry state."""
        from .delivery import RetryPolicy

        if (send is None) == (archive is None):
            raise ValueError("Choose one destination")
        if hasattr(archive, "preflight"):
            archive.preflight()
        return deliver(
            self,
            send if archive is None else archive.store,
            limit,
            archive is not None,
            policy or RetryPolicy(),
            stopped,
        )

    def projection_head(self, tenant, stream):
        return (
            self.records.filter(tenant=tenant, stream=stream)
            .order_by("-revision")
            .values_list("revision", flat=True)
            .first()
            or 0
        )

    def projection_page(self, tenant, stream, offset, size):
        rows = self.records.filter(
            tenant=tenant, stream=stream, revision__gt=offset
        ).order_by("revision")[:size]
        return tuple(row.event() for row in rows)
