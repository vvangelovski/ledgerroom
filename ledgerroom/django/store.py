from dataclasses import asdict
from .worker import notify_after_commit
from .delivery import deliver, check_mode
from django.db import transaction, IntegrityError, connections, OperationalError
from ledgerroom import Capabilities, Conflict, _retry
from .models import Record, Pending, SendPending


class RetryTransaction(OperationalError):
    """Restart the entire caller transaction after PostgreSQL aborts it."""


def _event_constraint(db, error):
    cause = error.__cause__
    diag = getattr(cause, "diag", None)
    if (
        getattr(diag, "sqlstate", None) != "23505"
        or diag.table_name != Record._meta.db_table
    ):
        return False
    with db.cursor() as cursor:
        cursor.execute(
            """SELECT array_agg(a.attname ORDER BY k.n)
            FROM pg_constraint c
            JOIN pg_class t ON t.oid=c.conrelid
            JOIN pg_namespace s ON s.oid=t.relnamespace
            CROSS JOIN LATERAL unnest(c.conkey) WITH ORDINALITY k(attnum,n)
            JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=k.attnum
            WHERE c.conrelid=%s::regclass AND c.contype='u'
            AND c.conname=%s AND s.nspname=%s""",
            [Record._meta.db_table, diag.constraint_name, diag.schema_name],
        )
        return tuple(cursor.fetchone()[0] or ()) in Record._meta.unique_together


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
        db = connections[self.using]
        try:
            return self._append(event, db)
        except OperationalError as exc:
            if db.vendor == "postgresql" and getattr(
                getattr(exc.__cause__, "diag", None), "sqlstate", None
            ) in ("40001", "40P01"):
                raise RetryTransaction(event.stream) from exc
            raise

    def _append(self, event, db):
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
                notify_after_commit(db)
        except IntegrityError as exc:
            postgres = db.vendor == "postgresql"
            if postgres and not _event_constraint(db, exc):
                raise
            if old := ids.first():
                return _retry(old.event(), event)
            if postgres or history.filter(revision=event.revision).exists():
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
