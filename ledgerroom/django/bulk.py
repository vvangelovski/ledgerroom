"""PostgreSQL fast path for contiguous, entirely new stream segments."""

from django.db import IntegrityError, transaction, OperationalError
from .delivery import check_mode
from .store import RetryTransaction, _event_constraint


def insert(db, events):
    heads = {}
    for e in events:
        key = e.tenant, e.stream
        if key in heads and heads[key] + 1 != e.revision:
            return False
        heads[key] = e.revision
    dual = check_mode(db.alias, initialize=True)
    send = (
        """ ,sent AS (
        INSERT INTO ledgerroom_sendpending(record_id,attempts)
        SELECT id,0 FROM added RETURNING record_id)"""
        if dual
        else ""
    )
    count = "(SELECT count(*) FROM sent)" if dual else "0"
    try:
        with transaction.atomic(using=db.alias), db.cursor() as c:
            c.execute(
                f"""
            WITH incoming AS (
                SELECT * FROM unnest(%s::text[],%s::text[],%s::bigint[],
                    %s::text[],%s::text[],%s::text[])
                    WITH ORDINALITY i(tenant,stream,revision,event_id,kind,body,pos)
            ), missing AS (
                SELECT 1 FROM (SELECT tenant,stream,min(revision) first_rev
                    FROM incoming GROUP BY tenant,stream) h
                WHERE first_rev>1 AND NOT EXISTS (
                    SELECT FROM ledgerroom_record r WHERE r.tenant=h.tenant
                    AND r.stream=h.stream AND r.revision=h.first_rev-1)
            ), added AS (
                INSERT INTO ledgerroom_record(tenant,stream,revision,event_id,kind,body,envelope_schema)
                SELECT tenant,stream,revision,event_id,kind,body,1 FROM incoming
                WHERE NOT EXISTS(SELECT FROM missing) ORDER BY pos RETURNING id
            ), queued AS (
                INSERT INTO ledgerroom_pending(record_id,attempts,archive_failures,archive_only)
                SELECT id,0,0,%s FROM added RETURNING record_id
            ){send}
            SELECT EXISTS(SELECT FROM missing),(SELECT count(*) FROM added),
                (SELECT count(*) FROM queued),{count}
            """,
                [
                    [getattr(e, k) for e in events]
                    for k in (
                        "tenant",
                        "stream",
                        "revision",
                        "event_id",
                        "kind",
                        "body",
                    )
                ]
                + [dual],
            )
            missing, added, queued, sent = c.fetchone()
            if missing:
                return False
            if added != len(events) or queued != added or (dual and sent != added):
                raise IntegrityError("Incomplete bulk write")
    except IntegrityError as exc:
        if _event_constraint(db, exc):
            return False
        raise
    except OperationalError as exc:
        if getattr(getattr(exc.__cause__, "diag", None), "sqlstate", None) in (
            "40001",
            "40P01",
        ):
            raise RetryTransaction(events[0].stream) from exc
        raise
    return True
