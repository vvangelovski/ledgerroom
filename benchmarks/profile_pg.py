"""Isolated local profiling via lab.sh, on synthetic data only."""

import cProfile
import os
import json
import time
import tracemalloc
from lab import db, connection, Event, emit, latency
from django.db import transaction
from ledgerroom import __version__


def sample(n):
    with connection.cursor() as c:
        c.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")
        c.execute(
            "INSERT INTO ledgerroom_outboxmode(id,dual) VALUES(1,false) ON CONFLICT DO NOTHING"
        )
        c.execute(
            """INSERT INTO ledgerroom_record(tenant,stream,revision,event_id,kind,body,envelope_schema)
            SELECT %s,g::text,1,g::text,'test','{}',1 FROM generate_series(1,%s) g""",
            [str(n), n],
        )
        c.execute("ANALYZE ledgerroom_record")
        c.execute("SELECT pg_stat_statements_reset()")

    def action(i):
        e = Event(str(n), str(i), 2, "update/" + str(i), "test", "{}")
        with transaction.atomic():
            db.append_in_transaction(e)
        assert db.work(send=lambda x: None, limit=1)["delivered"] == 1

    timings = {}
    plans = {}

    def measure(execute, sql, params, many, ctx):
        name = next(
            (
                k
                for k, v in [
                    ("append", "WITH mode"),
                    ("claim", "WITH paused"),
                    ("ack", "WITH done"),
                    ("check", "SELECT (SELECT dual"),
                ]
                if sql.strip().startswith(v)
            ),
            None,
        )
        if name and name not in plans:
            with transaction.atomic():
                with connection.connection.cursor() as c:
                    c.execute(
                        "EXPLAIN (ANALYZE,BUFFERS,WAL,FORMAT JSON) " + sql, params
                    )
                    plan = c.fetchone()[0]
                    if isinstance(plan, str):
                        plan = json.loads(plan)
                    plans[name] = plan[0]
                transaction.set_rollback(True)
        t = time.perf_counter()
        result = execute(sql, params, many, ctx)
        if name:
            timings.setdefault(name, []).append((time.perf_counter() - t) * 1000)
        return result

    connection.close()
    t = time.perf_counter()
    connection.ensure_connection()
    cold = (time.perf_counter() - t) * 1000
    with connection.execute_wrapper(measure):
        for i in range(1, 102):
            action(i)
    with connection.cursor() as c:
        c.execute("""SELECT left(ltrim(query),18),calls,mean_plan_time,mean_exec_time,
            shared_blks_hit,shared_blks_read,wal_bytes::bigint FROM pg_stat_statements
            WHERE calls>=100 AND (ltrim(query) LIKE 'WITH %' OR query LIKE 'SELECT (SELECT dual%') ORDER BY calls DESC""")
        statements = c.fetchall()
    profile = cProfile.Profile()
    tracemalloc.start()
    profile.enable()
    for i in range(102, 122):
        action(i)
    profile.disable()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    cpu = []
    for entry in sorted(profile.getstats(), key=lambda r: r.inlinetime, reverse=True):
        if hasattr(entry.code, "co_name") and "ledgerroom/" in entry.code.co_filename:
            cpu.append(
                (entry.code.co_name, entry.callcount, round(entry.inlinetime * 1000, 4))
            )
    assert set(plans) == {"append", "ack", "claim", "check"}
    emit(
        version=__version__,
        rows=n,
        cold_ms=cold,
        sql={k: latency(v[1:]) for k, v in timings.items()},
        statements=statements,
        peak=peak,
        functions=cpu[:10],
        plans=plans,
    )


for size in map(int, os.getenv("PROFILE_ROWS", "1000,100000,1000000").split(",")):
    sample(size)
