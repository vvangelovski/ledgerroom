"""Benchmark-only PostgreSQL control outbox and idempotent receiver."""

from concurrent.futures import ThreadPoolExecutor
from time import perf_counter, sleep
from uuid import uuid4
import json
import statistics
import os

from django.db import connection, connections, transaction
from django.db.models.signals import post_save


class LostAck(BaseException):
    """Interrupt the worker after a committed external effect."""


def install(model, buy, ledger):
    with connection.cursor() as c:
        c.execute("""CREATE TABLE sink (
            id text PRIMARY KEY, stream text, rev bigint, body jsonb,
            UNIQUE(stream,rev), received bigint GENERATED ALWAYS AS IDENTITY)""")
        if ledger:
            return
        c.execute("""CREATE TABLE spool (
            id text PRIMARY KEY, stream text, rev bigint, body text, lease uuid,
            until_at timestamptz, UNIQUE(stream,rev))""")
        c.execute("CREATE TABLE cooldown (id int PRIMARY KEY, resume timestamptz)")

    def enqueue(sender, instance, **kwargs):
        e = instance
        j = e.purchase if buy else e.job
        body = dict(actor=e.actor, action=e.action)
        if buy:
            body.update(evidence=e.evidence)
        else:
            body.update(reason=e.reason, priority=e.priority)
        stream = ("purchase/" if buy else "job/") + str(j.pk)
        with connection.cursor() as c:
            c.execute(
                "INSERT INTO spool(id,stream,rev,body) VALUES(%s,%s,%s,%s)",
                [f"event/{e.pk}", stream, j.revision, json.dumps(body)],
            )

    post_save.connect(enqueue, sender=model, weak=False)


def control(send, limit):
    for _ in range(limit):
        lease = uuid4()
        with connection.cursor() as c:
            c.execute("SELECT 1 FROM cooldown WHERE resume>now()")
            if c.fetchone():
                return
            c.execute(
                """WITH pick AS (
             SELECT id FROM spool q WHERE (until_at IS NULL OR until_at<=now())
             AND NOT EXISTS (SELECT 1 FROM spool p WHERE p.stream=q.stream AND p.rev<q.rev)
             ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)
             UPDATE spool SET lease=%s,until_at=now()+interval '1 second'
             FROM pick WHERE spool.id=pick.id RETURNING spool.id,stream,rev,body""",
                [lease],
            )
            row = c.fetchone()
            if not row:
                return
            try:
                send(*row)
            except ConnectionError:
                with transaction.atomic():
                    c.execute(
                        "UPDATE spool SET lease=NULL,until_at=NULL WHERE id=%s AND lease=%s",
                        [row[0], lease],
                    )
                    if c.rowcount:
                        c.execute("""INSERT INTO cooldown VALUES(1,now()+interval '1 second')
                         ON CONFLICT(id) DO UPDATE SET resume=excluded.resume""")
                return
            c.execute("DELETE FROM spool WHERE id=%s AND lease=%s", [row[0], lease])
            assert c.rowcount == 1


def measure(mode, app, trial, new, cycle, steps, model, count):
    ledger = mode == "ledger"
    if ledger:
        from ledgerroom.django.store import DjangoStore
        from ledgerroom.django.delivery import RetryPolicy

        policy = RetryPolicy(lease_seconds=1, pause_seconds=1)

    def worker(send, limit):
        try:
            if ledger and os.getenv("BATCH_SEND"):

                def receive(events):
                    for e in events:
                        send(e.event_id, e.stream, e.revision, e.body)

                DjangoStore().work_batch(
                    send=receive,
                    size=int(os.environ["BATCH"]),
                    limit=limit,
                    policy=policy,
                )
            elif ledger:
                DjangoStore().work(
                    send=lambda e: send(e.event_id, e.stream, e.revision, e.body),
                    limit=limit,
                    policy=policy,
                    **({"prefetch": 16} if os.getenv("LR_PREFETCH") else {}),
                )
            else:
                control(send, limit)
        finally:
            connections.close_all()

    def pending():
        with connection.cursor() as c:
            c.execute(
                "SELECT count(*) FROM " + ("ledgerroom_pending" if ledger else "spool")
            )
            return c.fetchone()[0]

    def accept(key, stream, rev, body):
        with connection.cursor() as c:
            c.execute(
                """INSERT INTO sink(id,stream,rev,body) VALUES(%s,%s,%s,%s)
            ON CONFLICT(id) DO NOTHING""",
                [key, stream, rev, body],
            )
            if not c.rowcount:
                c.execute(
                    "SELECT 1 FROM sink WHERE id=%s AND stream=%s AND rev=%s AND body=%s::jsonb",
                    [key, stream, rev, body],
                )
                assert c.fetchone()
                return False
            return True

    def outage(*args):
        raise ConnectionError

    def crash(*args):
        assert accept(*args)
        raise LostAck

    # The setup case was committed and the rollback case may have a submission.
    assert pending() == model.objects.count()
    worker(outage, 1)
    worker(accept, 1)
    assert pending() == model.objects.count()
    with connection.cursor() as c:
        c.execute("SELECT count(*) FROM sink")
        assert c.fetchone()[0] == 0
    sleep(1.1)
    try:
        worker(crash, 1)
    except LostAck:
        pass
    else:
        raise AssertionError("lost acknowledgement was not exercised")
    assert pending() == model.objects.count()
    sleep(1.1)
    duplicates = []

    def resume(*args):
        if not accept(*args):
            duplicates.append(args[0])

    worker(resume, pending() + 1)
    assert len(duplicates) == 1 and pending() == 0
    result = dict(
        mode=mode, app=app, trial=int(trial), duplicate_retries=len(duplicates)
    )
    for threads in (1, 4):
        keys = [new() for _ in range(count)]
        start = perf_counter()
        for pk in keys:
            cycle(pk)
        result[f"produce{threads}"] = count * len(steps) / (perf_counter() - start)
        depth = pending()
        assert depth == count * (len(steps) + (app == "procurement"))
        completed = []
        start = perf_counter()

        def timed(*args, completed=completed, start=start):
            result = accept(*args)
            if result:
                completed.append((perf_counter() - start) * 1000)
            return result

        with ThreadPoolExecutor(threads) as pool:
            list(
                pool.map(
                    lambda _, limit=depth + 1, timed=timed: worker(timed, limit),
                    range(threads),
                )
            )
        result[f"drain{threads}"] = depth / (perf_counter() - start)
        result["backlog"] = depth
        assert len(completed) == depth
        quantiles = statistics.quantiles(completed, n=100, method="inclusive")
        for q in (50, 95, 99):
            result[f"completion{threads}_p{q}_ms"] = quantiles[q - 1]
        assert pending() == 0
        with connection.cursor() as c:
            c.execute("SELECT count(*) FROM sink")
            assert c.fetchone()[0] == model.objects.count()
            c.execute("""SELECT count(*) FROM (
             SELECT rev,row_number() OVER (PARTITION BY stream ORDER BY received) AS pos FROM sink
            ) r WHERE pos<>rev""")
            assert c.fetchone()[0] == 0
    if os.environ.get("SQL_PROFILE") == "1":
        # Warm the same connection in the calling thread and measure one
        # eligible delivery only. Exclude setup, idle polling and teardown.
        cycle(new())
        before = pending()
        commands = []

        def profile(execute, sql, params, many, context):
            commands.append(sql.split()[0].upper())
            return execute(sql, params, many, context)

        with connection.execute_wrapper(profile):
            worker(accept, 1)
        assert pending() == before - 1
        result["commands"] = commands
    if os.getenv("BATCH_SEND"):
        result["mode"] = "b2batch" if os.getenv("BEFORE") else "batch"
    elif os.getenv("BEFORE"):
        result["mode"] = (
            ("b1" if os.getenv("BEFORE") == "b1" else "b2")
            if os.getenv("M45")
            else "previous"
        )
    if os.getenv("M50"):
        result["mode"] = os.environ["LR_LABEL"]
    print(json.dumps(result))
