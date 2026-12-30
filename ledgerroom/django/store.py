from dataclasses import asdict
from .worker import notify_after_commit
from .delivery import deliver, check_mode, configured_mode
from django.db.models.signals import pre_save, post_save
from django.db import transaction, IntegrityError, connections, OperationalError
from ledgerroom import Capabilities, Conflict, Event, _batch, _retry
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


def _combined(db):
    # Preserve ORM callbacks for projects listening to individual inserts.
    return db.vendor == "postgresql" and not any(
        signal.has_listeners(model)
        for model in (Record, Pending, SendPending)
        for signal in (pre_save, post_save)
    )


def _insert_postgres(db, event, dual, *, skip_duplicates=False):
    """Require the predecessor and queue the returned record in one statement."""
    send = (
        """, sent AS (
        INSERT INTO ledgerroom_sendpending (record_id, attempts)
        SELECT id, 0 FROM added RETURNING record_id
    )"""
        if dual
        else ""
    )
    sent_id = "(SELECT record_id FROM sent)" if dual else "(SELECT id FROM added)"
    with db.cursor() as cursor:
        cursor.execute(
            f"""WITH mode AS (SELECT dual FROM ledgerroom_outboxmode WHERE id=1),
            added AS (
                INSERT INTO ledgerroom_record
                    (tenant, stream, revision, event_id, kind, body, envelope_schema)
                SELECT %s, %s, %s, %s, %s, %s, 1
                WHERE (SELECT dual FROM mode) = %s AND (%s = 1 OR EXISTS (
                    SELECT 1 FROM ledgerroom_record
                    WHERE tenant = %s AND stream = %s AND revision = %s
                ))
                {"ON CONFLICT DO NOTHING" if skip_duplicates else ""}
                RETURNING id
             ){send}, queued AS (
            INSERT INTO ledgerroom_pending
                (record_id, attempts, archive_failures, archive_only)
            SELECT id, 0, 0, %s FROM added RETURNING record_id)
            SELECT (SELECT dual FROM mode), (SELECT id FROM added),
                   (SELECT record_id FROM queued), {sent_id}""",
            [
                event.tenant,
                event.stream,
                event.revision,
                event.event_id,
                event.kind,
                event.body,
                dual,
                event.revision,
                event.tenant,
                event.stream,
                event.revision - 1,
                dual,
            ],
        )
        actual, record, pending, sent = cursor.fetchone()
    if actual is None:
        return None
    if actual != dual:
        raise RuntimeError("Outbox mode differs from the database")
    if pending != record or sent != record:
        raise IntegrityError("Missing outbox row")
    return record is not None


class DjangoStore:
    capabilities = Capabilities(True, True)

    def __init__(self, using="default"):
        self.using = using
        self.records = Record.objects.using(using)
        self.pending = Pending.objects.using(using)

    def read(self, tenant, stream):
        if not isinstance(tenant, str) or not isinstance(stream, str):
            return ()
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
        def prior():
            return self.records.filter(
                tenant=event.tenant, event_id=event.event_id
            ).first()

        def exists(revision):
            return self.records.filter(
                tenant=event.tenant, stream=event.stream, revision=revision
            ).exists()

        combined = _combined(db)
        if not combined and event.revision > 1 and not exists(event.revision - 1):
            if old := prior():
                return _retry(old.event(), event)
            raise Conflict(event.stream)
        try:
            with transaction.atomic(using=self.using):
                if combined:
                    dual = configured_mode()
                    inserted = _insert_postgres(db, event, dual)
                    if inserted is None:
                        # First append in this database. Resolve concurrent initializers
                        # through the same unique mode row as the ORM path.
                        check_mode(self.using, initialize=True)
                        inserted = _insert_postgres(db, event, dual)
                    if not inserted:
                        if old := prior():
                            return _retry(old.event(), event)
                        raise Conflict(event.stream)
                else:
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
            if old := prior():
                return _retry(old.event(), event)
            if postgres or exists(event.revision):
                raise Conflict(event.stream) from None
            raise
        return event

    def append_in_transaction(self, event):
        """Join the caller's atomic block. An error invalidates that block."""
        db = connections[self.using]
        if not db.in_atomic_block:
            raise RuntimeError("Requires transaction.atomic()")
        with transaction.atomic(using=self.using, savepoint=False):
            if _combined(db):
                try:
                    added = _insert_postgres(
                        db, event, configured_mode(), skip_duplicates=True
                    )
                except OperationalError as exc:
                    if getattr(
                        getattr(exc.__cause__, "diag", None), "sqlstate", None
                    ) in ("40001", "40P01"):
                        raise RetryTransaction(event.stream) from exc
                    raise
                if added:
                    notify_after_commit(db)
                    return event
            # Cold initialization, gaps, conflicts and unrelated constraints
            # use append's existing classification and retry rules.
            return self.append(event)

    def append_many(self, events, *, limit=500):
        """Append atomically, preserving input order within each stream."""
        items = _batch(events, limit)
        if not items:
            return items
        db = connections[self.using]
        ordered = sorted(items, key=lambda e: (e.tenant, e.stream))
        with transaction.atomic(using=self.using):
            if _combined(db) and len(items) > 1:
                from .bulk import insert

                if insert(db, ordered):
                    notify_after_commit(db)
                    return items
            for event in ordered:
                self.append(event)
        return items

    def drain(self, send, limit=100):
        """Fail fast and leave a failed delivery immediately eligible."""
        return deliver(self, send, limit, False, None)["delivered"]

    def archive(self, backend, limit=100):
        if hasattr(backend, "preflight"):
            backend.preflight()
        return deliver(self, backend.store, limit, True, None)["delivered"]

    def work(
        self,
        *,
        send=None,
        archive=None,
        limit=100,
        policy=None,
        stopped=None,
        prefetch=1,
    ):
        """Process up to limit attempts with leases and persistent retry state."""
        from .delivery import RetryPolicy

        if (
            type(prefetch) is not int
            or not 1 <= prefetch <= 128
            or (archive is not None and prefetch != 1)
        ):
            raise ValueError("Prefetch requires a sender and a size from 1 to 128")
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
            prefetch=prefetch,
        )

    def work_batch(self, *, send, size=16, limit=100, policy=None, stopped=None):
        """Send tuples of independent stream heads. A callback succeeds or fails as a unit."""
        from .delivery import RetryPolicy

        if type(size) is not int or not 1 <= size <= 128:
            raise ValueError("Batch size must be 1 to 128")
        return deliver(
            self, send, limit, False, policy or RetryPolicy(), stopped, batch_size=size
        )

    def projection_head(self, tenant, stream):
        if not isinstance(tenant, str) or not isinstance(stream, str):
            return 0
        return (
            self.records.filter(tenant=tenant, stream=stream)
            .order_by("-revision")
            .values_list("revision", flat=True)
            .first()
            or 0
        )

    def projection_page(self, tenant, stream, offset, size):
        if not isinstance(tenant, str) or not isinstance(stream, str):
            return ()
        rows = self.records.filter(
            tenant=tenant, stream=stream, revision__gt=offset
        ).order_by("revision")[:size]

        def decode(schema, *fields):
            if schema != 1:
                raise ValueError("Unsupported stored event envelope")
            return Event(*fields)

        return tuple(
            decode(*row)
            for row in rows.values_list(
                "envelope_schema",
                "tenant",
                "stream",
                "revision",
                "event_id",
                "kind",
                "body",
            )
        )
