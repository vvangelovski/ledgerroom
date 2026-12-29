"""PostgreSQL claims and fenced acknowledgements. Never hold locks across I/O."""

from datetime import timedelta
from uuid import uuid4
from django.db import connections
from .models import Record, Pending


def claim(rows, policy, destination, size, now, dual):
    table = rows.model._meta.db_table
    mode = "AND q.archive_only = %s" if rows.model is Pending else ""
    token = uuid4()
    end = now + timedelta(seconds=policy.lease_seconds)
    with connections[rows.db].cursor() as c:
        c.execute(
            f"""
        WITH paused AS (
          SELECT 1 FROM ledgerroom_destinationpause WHERE destination=%s AND until > %s
        ), heads AS (
          SELECT q.record_id, q.attempts >= %s AS exhausted
          FROM {table} q JOIN ledgerroom_record r ON r.id=q.record_id
          WHERE NOT EXISTS (SELECT FROM paused)
            AND q.dead_at IS NULL AND (q.available_at IS NULL OR q.available_at<=%s)
            {mode}
            AND NOT EXISTS (
              SELECT FROM ledgerroom_record prev JOIN {table} prior ON prior.record_id=prev.id
              WHERE prev.tenant=r.tenant AND prev.stream=r.stream AND prev.revision<r.revision
            )
          ORDER BY q.record_id LIMIT %s FOR UPDATE OF q SKIP LOCKED
        ), claimed AS (
          UPDATE {table} q SET
            attempts=q.attempts + CASE WHEN h.exhausted THEN 0 ELSE 1 END,
            dead_at=CASE WHEN h.exhausted THEN %s::timestamptz END,
            lease=CASE WHEN NOT h.exhausted THEN %s::uuid END,
            available_at=CASE WHEN NOT h.exhausted THEN %s::timestamptz END
          FROM heads h WHERE q.record_id=h.record_id
          RETURNING q.record_id,q.attempts,h.exhausted
        )
        SELECT EXISTS(SELECT FROM paused), x.record_id,x.attempts,x.exhausted,
               r.tenant,r.stream,r.revision,r.event_id,r.kind,r.body,r.envelope_schema
        FROM (VALUES(1)) marker(n) LEFT JOIN claimed x ON true
        LEFT JOIN ledgerroom_record r ON r.id=x.record_id ORDER BY x.record_id
        """,
            [
                destination,
                now,
                policy.attempts,
                now,
                *([dual] if mode else []),
                size,
                now,
                token,
                end,
            ],
        )
        result = c.fetchall()
    if result[0][0]:
        return None
    items = []
    for _, pk, attempts, dead, *fields in result:
        if pk is None:
            continue
        if dead:
            items.append("dead")
        else:
            record = Record(pk, *fields)
            items.append(rows.model(record=record, lease=token, attempts=attempts))
    return items


def ack(rows, items, started):
    # One shared, fresh token per claim. Fence every deletion by both ID and token.
    with connections[rows.db].cursor() as c:
        c.execute(
            f"""WITH done AS (
             DELETE FROM {rows.model._meta.db_table}
             WHERE lease=%s AND record_id=ANY(%s::bigint[]) RETURNING record_id
           ), cleared AS (
             DELETE FROM ledgerroom_destinationpause
             WHERE destination='send' AND until<=%s AND EXISTS(SELECT FROM done)
           ) SELECT count(*) FROM done""",
            [items[0].lease, [x.pk for x in items], started],
        )
        return c.fetchone()[0]
