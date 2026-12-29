# ruff: noqa: E402
"""Disposable PostgreSQL measurements. Invoke through lab.sh."""

import os
import sys
import json
import time
import statistics
import django
from django.conf import settings

if (
    os.environ.get("PGDATABASE") != "ledgerroom_lab"
    or not __debug__
    or os.environ["PGHOST"] != "127.0.0.1"
    or not os.environ["PGPORT"]
):
    raise RuntimeError("Use lab.sh with assertions enabled")
settings.configure(
    INSTALLED_APPS=["ledgerroom.django"],
    DATABASES={
        "default": dict(
            ENGINE="django.db.backends.postgresql",
            NAME="ledgerroom_lab",
            OPTIONS=dict(
                server_side_binding=True,
                prepare_threshold=2,
            )
            if os.getenv("LAB_PREPARED")
            else {},
            HOST="127.0.0.1",
            PORT=os.environ["PGPORT"],
            USER="postgres",
        )
    },
    USE_TZ=True,
)
django.setup()
from django.core.management import call_command
from django.db import connection
from ledgerroom import Event
from ledgerroom.django.store import DjangoStore
from ledgerroom.streams import iter_events

call_command("migrate", verbosity=0)
db = DjangoStore()


def emit(**kw):
    print(json.dumps(kw), flush=True)


def latency(samples):
    p = statistics.quantiles(samples, n=100, method="inclusive")
    return dict(p50_ms=statistics.median(samples), p95_ms=p[94], p99_ms=p[98])


def soak():
    seconds = int(os.getenv("SECONDS_TO_RUN", "1800"))
    start = time.monotonic()
    i = 0
    samples = []
    while time.monotonic() - start < seconds:
        t = time.monotonic()
        i += 1
        items = tuple(
            Event(str(k), "job", i, str(i), "checked", "{}") for k in range(8)
        )
        db.append_many(items)
        received = []
        if os.getenv("M50") and i % 3:
            db.work(send=received.append, prefetch=8 if i % 3 == 1 else 1)
        else:
            db.work_batch(send=received.extend)
        assert set(received) == set(items) and len(received) == 8
        assert list(iter_events(db, str(i % 8), "job", after=i - 1)) == [items[i % 8]]
        samples.append((time.monotonic() - t) * 1000)
        if i % 120 == 0:
            emit(cycle=i, **latency(samples))
        time.sleep(max(0, 1 - (time.monotonic() - t)))
    assert db.records.count() == i * 8 and not db.pending.exists()
    emit(events=i * 8, seconds=time.monotonic() - start, **latency(samples))


if sys.argv[1] == "soak":
    soak()


def restart(seed):
    from ledgerroom.django.delivery import RetryPolicy

    if seed:
        db.append_many(Event("a", "s", i, str(i), "x", "{}") for i in range(1, 101))
        with connection.cursor() as c:
            c.execute("CREATE TABLE effects (id text PRIMARY KEY)")

        def crash(event):
            with connection.cursor() as c:
                c.execute("INSERT INTO effects VALUES (%s)", [event.event_id])
            raise SystemExit(0)

        db.work(send=crash, policy=RetryPolicy(lease_seconds=1))
        raise AssertionError
    time.sleep(1.1)

    def accept(event):
        with connection.cursor() as c:
            c.execute(
                "INSERT INTO effects VALUES (%s) ON CONFLICT DO NOTHING",
                [event.event_id],
            )

    assert db.work(send=accept)["delivered"] == 100
    with connection.cursor() as c:
        c.execute("SELECT count(*) FROM effects")
        assert c.fetchone() == (100,)
    emit(restarted=True, effects=100)


def ingest():
    from django.db import transaction

    n = int(os.getenv("LAB_ROWS", "10000"))
    for start in range(1, n + 1, 500):
        db.append_many(
            Event("r", "s", i, str(i), "x", '{"units":2}')
            for i in range(start, min(start + 500, n + 1))
        )
    for trial in range(1, 12 if os.getenv("M50") else 8):
        for bulk in [False, True] if trial % 2 else [True, False]:
            sample = [
                Event(f"b{trial}{bulk}", "s", i, str(i), "x", "{}")
                for i in range(1, 501)
            ]
            start = time.perf_counter()
            with transaction.atomic():
                if bulk:
                    db.append_many(sample)
                else:
                    for e in sample:
                        db.append_in_transaction(e)
            emit(
                operation="bulk" if bulk else "one",
                trial=trial,
                rows=len(sample),
                rate=len(sample) / (time.perf_counter() - start),
            )


def reader():
    import tracemalloc
    from ledgerroom import __version__
    from ledgerroom.projections import Projection, MemorySnapshots

    trial = int(sys.argv[2])
    assert __version__ == "0.1.0" + sys.argv[3]
    n = int(os.getenv("LAB_ROWS", "10000"))
    assert db.projection_head("r", "s") == n
    start = time.perf_counter()
    assert sum(e.revision for e in iter_events(db, "r", "s")) == n * (n + 1) // 2
    elapsed = time.perf_counter() - start
    snapshots = MemorySnapshots()
    projection = Projection(
        "units", 1, int, lambda count, e: count + e.payload["units"]
    )
    t = time.perf_counter()
    assert projection.run(db, "r", "s", snapshots=snapshots).state == 2 * n
    full = time.perf_counter() - t
    t = time.perf_counter()
    assert projection.run(db, "r", "s", snapshots=snapshots).state == 2 * n
    resume = time.perf_counter() - t
    emit(
        operation=sys.argv[3],
        rows=n,
        trial=trial,
        rate=n / elapsed,
        fold_s=full,
        resume_s=resume,
    )
    if trial == (11 if os.getenv("M50") else 7):
        tracemalloc.start()
        assert sum(1 for _ in iter_events(db, "r", "s")) == n
        emit(version=__version__, rows=n, peak_bytes=tracemalloc.get_traced_memory()[1])
        tracemalloc.stop()


def contention():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Lock
    from django.db import connections
    from ledgerroom import Conflict

    for count in (1, 4, 8, 16, 32):
        gate = Barrier(count, timeout=60)

        def produce(k, gate=gate, count=count):
            try:
                connection.ensure_connection()
                gate.wait()
                try:
                    db.append(Event("hot", str(count), 1, f"{count}/{k}", "race", "{}"))
                    won = True
                except Conflict:
                    won = False
                times = []
                for i in range(1, 33):
                    t = time.monotonic()
                    db.append(Event(str(k), str(count), i, f"{count}/{i}", "job", "{}"))
                    times.append((time.monotonic() - t) * 1000)
                return won, times
            finally:
                connections.close_all()

        with ThreadPoolExecutor(count) as pool:
            start = time.monotonic()
            results = list(pool.map(produce, range(count)))
        assert sum(won for won, _ in results) == 1
        emit(
            writers=count,
            writes_s=count * 32 / (time.monotonic() - start),
            **latency([x for _, times in results for x in times]),
        )
        lock = Lock()
        heads = {}

        def receive(events, lock=lock, heads=heads):
            with lock:
                for e in events:
                    assert e.revision == heads.get(e.tenant, 0) + 1
                    heads[e.tenant] = e.revision

        def drain(_, receive=receive):
            try:
                return db.work_batch(send=receive, limit=5000)["delivered"]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(min(count, 16)) as pool:
            start = time.monotonic()
            delivered = sum(pool.map(drain, range(min(count, 16))))
        assert delivered == count * 32 + 1 and not db.pending.exists()
        assert len(heads) == count + 1 and sum(heads.values()) == delivered
        emit(
            workers=min(count, 16),
            delivered=delivered,
            drain_s=delivered / (time.monotonic() - start),
        )


def storage():
    # Same logical stream IDs encoded as fixed-width or short decimal text.
    for n in map(int, os.getenv("STORAGE_ROWS", "100000,1000000").split(",")):
        for width in [36, 0]:
            with connection.cursor() as c:
                c.execute(
                    "CREATE TABLE events (LIKE ledgerroom_record INCLUDING INDEXES INCLUDING DEFAULTS INCLUDING IDENTITY)"
                )
                c.execute(
                    "CREATE TABLE jobs (LIKE ledgerroom_pending INCLUDING INDEXES)"
                )
                c.execute("SELECT pg_current_wal_insert_lsn()")
                lsn = c.fetchone()[0]
                ident = "lpad(g::text,36,'0')" if width else "g::text"
                c.execute(
                    f"""INSERT INTO events (id,tenant,stream,revision,event_id,kind,body,envelope_schema)
                    SELECT g,'east',{ident},1,{ident},'inspection','{{}}',1 FROM generate_series(1,%s) g""",
                    [n],
                )
                c.execute(
                    "INSERT INTO jobs(record_id,attempts,archive_only,archive_failures) SELECT id,0,false,0 FROM events"
                )
                c.execute(
                    """SELECT pg_total_relation_size('events'),pg_indexes_size('events'),
                pg_total_relation_size('jobs'),pg_wal_lsn_diff(pg_current_wal_insert_lsn(),%s)""",
                    [lsn],
                )
                total, indexes, jobs, wal = c.fetchone()
                c.execute("DELETE FROM jobs")
                c.execute("SELECT pg_total_relation_size('jobs')")
                emit(
                    rows=n,
                    width=width,
                    events=total,
                    indexes=indexes,
                    jobs=jobs,
                    wal=int(wal),
                    empty_jobs=c.fetchone()[0],
                )
                c.execute("DROP TABLE events,jobs")


if sys.argv[1] in ("seed", "recover"):
    restart(sys.argv[1] == "seed")
elif sys.argv[1] == "reader":
    reader()
elif sys.argv[1] == "ingest":
    ingest()
elif sys.argv[1] == "contention":
    contention()
elif sys.argv[1] == "storage":
    storage()


def backlog():
    import resource

    for n in map(int, os.getenv("BACKLOG_ROWS", "100000,1000000").split(",")):
        with connection.cursor() as c:
            c.execute(
                "TRUNCATE ledgerroom_pending,ledgerroom_sendpending,ledgerroom_archivereceipt,ledgerroom_record"
            )
            c.execute(
                """INSERT INTO ledgerroom_record(tenant,stream,revision,event_id,kind,body,envelope_schema)
            SELECT 'a',g::text,1,g::text,'test','{}',1 FROM generate_series(1,%s) g""",
                [n],
            )
            c.execute(
                "INSERT INTO ledgerroom_pending(record_id,attempts,archive_only,archive_failures) SELECT id,0,false,0 FROM ledgerroom_record ORDER BY id"
            )
            c.execute("ANALYZE ledgerroom_pending")
            c.execute("ANALYZE ledgerroom_record")
            c.execute("SET statement_timeout = '30s'")
        for indexed in [False, True]:
            with connection.cursor() as c:
                if indexed:
                    c.execute(
                        "CREATE INDEX lr_archive_probe ON ledgerroom_pending(record_id) WHERE archive_only"
                    )
                    c.execute("SELECT pg_relation_size('lr_archive_probe')")
                    index_bytes = c.fetchone()[0]
                else:
                    c.execute("DROP INDEX IF EXISTS lr_archive_probe")
                    index_bytes = 0
            seen = []
            times = []
            for _ in range(10):
                t = time.perf_counter()
                assert db.work_batch(send=seen.extend, limit=16)["delivered"] == 16
                times.append(1000 * (time.perf_counter() - t))
            assert len(set(seen)) == 160 and db.pending.count() == n - (
                320 if indexed else 160
            )
            emit(
                index_bytes=index_bytes, backlog=n, claimed=len(seen), **latency(times)
            )
    for size in (256, 4096, 65536):
        items = tuple(
            Event(
                "large",
                str(size),
                i,
                f"{size}/{i}",
                "test",
                '"' + ("x" * (size - 2)) + '"',
            )
            for i in range(1, 101)
        )
        t = time.monotonic()
        db.append_many(items)
        assert tuple(iter_events(db, "large", str(size), batch=10)) == items
        emit(
            bytes=size,
            events=len(items),
            write_read_ms=(time.monotonic() - t) * 1000,
            client_maxrss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        )


if sys.argv[1] == "backlog":
    backlog()


def churn():
    """Synthetic layout comparison in a disposable PostgreSQL 16 cluster."""
    n = int(os.getenv("CHURN_ROWS", "100000"))
    with connection.cursor() as c:
        for trial in range(1, 4):
            variants = [("btree", 100), ("btree", 75), ("brin", 75)]
            for index, fill in variants[trial:] + variants[:trial]:
                c.execute(f"""CREATE TABLE jobs (LIKE ledgerroom_pending INCLUDING DEFAULTS,
                PRIMARY KEY(record_id)) WITH (fillfactor={fill})""")
                c.execute(
                    f"CREATE INDEX due ON jobs USING {index}(available_at) WHERE available_at IS NOT NULL"
                )
                for cycle in range(3):
                    c.execute("SELECT pg_current_wal_insert_lsn()")
                    lsn = c.fetchone()[0]
                    t = time.perf_counter()
                    c.execute(
                        """INSERT INTO jobs(record_id,attempts,archive_only,archive_failures)
                    SELECT n,0,false,0 FROM generate_series(1,%s) n""",
                        [n],
                    )
                    c.execute("""UPDATE jobs SET attempts=attempts+1,lease=gen_random_uuid(),
                    available_at=now()+interval '60 seconds'""")
                    c.execute(
                        "UPDATE jobs SET lease=NULL, available_at=now()+record_id*interval '1 second' WHERE record_id%20=0"
                    )
                    c.execute("DELETE FROM jobs WHERE lease IS NOT NULL")
                    change = time.perf_counter() - t
                    c.execute("ANALYZE jobs")
                    timings = []
                    for _ in range(10):
                        t = time.perf_counter()
                        c.execute(
                            "SELECT record_id FROM jobs WHERE available_at IS NOT NULL ORDER BY available_at LIMIT 1"
                        )
                        assert c.fetchone() == (20,)
                        timings.append(1000 * (time.perf_counter() - t))
                    c.execute("DELETE FROM jobs")
                    assert c.rowcount == n // 20
                    c.execute("SELECT pg_stat_force_next_flush()")
                    c.execute(
                        """SELECT pg_total_relation_size('jobs'),pg_relation_size('due'),
                    pg_wal_lsn_diff(pg_current_wal_insert_lsn(),%s),n_tup_hot_upd,n_tup_upd
                    FROM pg_stat_user_tables WHERE relid='jobs'::regclass""",
                        [lsn],
                    )
                    total, idx, wal, hot, updates = c.fetchone()
                    emit(
                        trial=trial,
                        cycle=cycle + 1,
                        index=index,
                        fillfactor=fill,
                        rows=n,
                        allocated=total,
                        index_bytes=idx,
                        wal=int(wal),
                        hot=hot,
                        updates=updates,
                        change_s=change,
                        lookup_ms=statistics.median(timings),
                    )
                    c.execute("VACUUM (TRUNCATE FALSE) jobs")
                c.execute("DROP TABLE jobs")


if sys.argv[1] == "churn":
    churn()
