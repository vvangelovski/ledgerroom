# ruff: noqa: E402  -- configure Django before importing application models
"""Run only through run.sh against a fresh disposable database."""

import os
import sys
import json
import time
import statistics
import uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import django
from django.conf import settings
from django.db import connection, transaction, connections
from django.db.models.signals import post_save
from django.core.management import call_command

mode, trial = sys.argv[1:]
app = os.getenv("LAB", "maintenance")
assert app in ("maintenance", "procurement") and __debug__
faults = os.getenv("PROBES") == "1"
buy = app == "procurement"
if buy:
    sys.path.insert(0, os.environ["PROCUREMENT"])
sys.path.insert(
    0,
    str(
        Path(
            os.getenv("MAINTENANCE", "../../django-roomkit/examples/maintenance")
        ).resolve()
    ),
)
settings.configure(
    SECRET_KEY="bench",
    MIGRATION_MODULES={"flowroom": None},
    LAB_ROOMS=False,
    LAB_LEDGER=False,
    USE_TZ=True,
    INSTALLED_APPS=[
        "django.contrib.contenttypes",
        "django.contrib.auth",
        "flowroom" if buy else "jobs",
    ]
    + dict(
        ledger=["ledgerroom.django"],
        pg=["pgtrigger", "pghistory"],
        simple=["simple_history"],
        es=["eventsourcing_django"],
        plain=[],
    )[mode],
    DATABASES={
        "default": dict(
            ENGINE="django.db.backends.postgresql",
            HOST="127.0.0.1",
            OPTIONS={"server_side_binding": True, "prepare_threshold": 2}
            if os.getenv("LR_PREPARE")
            else {},
            PORT=os.environ["PGPORT"],
            NAME=os.environ["PGDATABASE"],
            USER="postgres",
            PASSWORD="disposable",
        )
    },
)
django.setup()
if buy:
    from flowroom.models import Purchase as Job, Event, Actor
    from flowroom.service import submit, act
else:
    from jobs.models import Job, Event, apply
if mode == "pg":
    import pghistory

    History = pghistory.create_event_model(
        Event,
        pghistory.InsertEvent(),
        *([pghistory.UpdateEvent()] if faults else []),
        context_field=None,
        abstract=False,
    )
elif mode == "simple":
    from simple_history import register

    register(Event)
    History = Event.history.model
elif mode == "es":
    from eventsourcing_django.recorders import DjangoApplicationRecorder
    from eventsourcing_django.models import StoredEventRecord as History
    from eventsourcing.persistence import StoredEvent

    recorder = DjangoApplicationRecorder("lab", History)
elif mode == "ledger":
    from ledgerroom import __version__

    if os.getenv("M50"):
        assert __version__ == "0.1.0" + os.getenv("LR_VERSION", "b4")
    elif os.getenv("M45"):
        assert (
            __version__
            == {"1": "0.1.0b2", "b1": "0.1.0b1", None: "0.1.0b3"}[os.getenv("BEFORE")]
        )
    elif os.getenv("BEFORE") and os.getenv("M38"):
        assert __version__ == "0.1.0b2.dev0"
    elif os.getenv("M38"):
        assert __version__ == "0.1.0b2"
    from ledgerroom.django.store import DjangoStore
    from ledgerroom.django.models import Record as History, Pending
    from ledgerroom import Event as Entry, Conflict, Collision

    store = DjangoStore()

call_command("migrate", "auth", verbosity=0)
call_command("migrate", run_syncdb=True, verbosity=0)
if mode == "pg":
    import pgtrigger

    pgtrigger.install()


def capture(sender, instance, **kw):
    e = instance
    j = e.purchase if buy else e.job
    tenant = "east" if buy else j.shop
    stream = stream_name(j.pk)
    if buy:
        body = json.dumps(dict(actor=e.actor, action=e.action, evidence=e.evidence))
    else:
        body = json.dumps(
            dict(actor=e.actor, action=e.action, reason=e.reason, priority=e.priority)
        )
    if mode == "ledger":
        append = (
            store.append_in_transaction
            if (os.getenv("M45") and not os.getenv("BEFORE"))
            or (os.getenv("M50") and os.getenv("LR_VERSION", "b4") in ("b3", "b4"))
            else store.append
        )
        append(Entry(tenant, stream, j.revision, f"event/{e.pk}", "action.v1", body))
    else:
        recorder.insert_events(
            [StoredEvent(uuid.UUID(int=j.pk), j.revision, "action.v1", body.encode())]
        )


if mode in ("es", "ledger"):
    post_save.connect(capture, sender=Event)


def stream_name(pk):
    return f"purchase/{pk}" if buy else f"job/{pk}"


def read(pk):
    if mode == "ledger":
        return [
            json.loads(e.body)["action"] for e in store.read("east", stream_name(pk))
        ]
    if mode == "es":
        return [
            json.loads(bytes(e.state))["action"]
            for e in recorder.select_events(uuid.UUID(int=pk))
        ]
    model = Event if mode == "plain" else History
    return list(
        model.objects.filter(**{"purchase_id" if buy else "job_id": pk})
        .order_by("id")
        .values_list("action", flat=True)
    )


if buy:
    for i in range(4):
        Actor.objects.create(name=f"finance{i}", role="finance")


def new():
    if buy:
        return submit(dict(high=False, cents=300000)).pk
    return Job.objects.create(shop="east", asset="A", tech=1, manager=2).pk


def run(pk, step):
    if buy:
        return act(pk, step[0], f"finance{pk % 4}", step[1])
    j = Job.objects.get(pk=pk)
    apply(j, *step)


def size():
    tables = [] if mode == "plain" else [History]
    if mode == "ledger":
        tables.append(Pending)
    with connection.cursor() as c:
        total = 0
        for t in tables:
            c.execute("SELECT pg_total_relation_size(%s)", [t._meta.db_table])
            total += c.fetchone()[0]
        return total


steps = [
    (1, "inspect", dict(notes="leak")),
    (2, "request_repair", dict(priority="urgent", reason="valve")),
    (1, "inspect", dict(notes="fixed")),
    (2, "approve", {}),
]
if buy:
    steps = [(1, "claim"), (2, "approve")]
expected = ["submitted", "claim", "approve"] if buy else [s[1] for s in steps]
if os.getenv("DELIVERY"):
    from delivery import install, measure as delivery_run

    install(Event, buy, mode == "ledger")
pk = new()
with transaction.atomic():
    run(pk, steps[0])
    assert read(pk) == expected[: 2 if buy else 1]
    transaction.set_rollback(True)
assert read(pk) == expected[: 1 if buy else 0] and Job.objects.get(pk=pk).revision == 1
queries = []


def count_sql(execute, sql, params, many, context):
    queries.append(sql.split()[0])
    return execute(sql, params, many, context)


with connection.execute_wrapper(count_sql):
    for step in steps:
        run(pk, step)
assert read(pk) == expected


def cycle(pk):
    samples = []
    for step in steps:
        start = time.perf_counter_ns()
        run(pk, step)
        samples.append((time.perf_counter_ns() - start) / 1e6)
    return samples


def batch(keys):
    try:
        connection.ensure_connection()
        return [ms for k in keys for ms in cycle(k)]
    finally:
        connections.close_all()


if os.getenv("DELIVERY"):
    delivery_run(
        mode, app, trial, new, cycle, steps, Event, int(os.environ["DELIVERY"])
    )
    sys.exit()

if os.getenv("SCALE"):
    from scale import measure

    measure(
        Event if mode == "plain" else History,
        mode,
        app,
        expected,
        [int(x) for x in os.environ["SCALE"].split(",")],
    )
    sys.exit()

n = int(os.getenv("CASES", "64"))
assert n >= 8 and n % 4 == 0
for _ in range(4):
    cycle(new())
newkey = new()
queries.clear()
with connection.execute_wrapper(count_sql):
    cycle(newkey)
sql = len(queries) / len(steps)
keys = [new() for _ in range(n * 2)]
before = size()
start = time.perf_counter()
latencies = [ms for k in keys[:n] for ms in cycle(k)]
serial = len(latencies) / (time.perf_counter() - start)
with ThreadPoolExecutor(4) as pool:
    start = time.perf_counter()
    workers = list(pool.map(batch, [keys[n + i :: 4] for i in range(4)]))
    parallel = sum(map(len, workers)) / (time.perf_counter() - start)
growth = size() - before
start = time.perf_counter()
for k in keys:
    assert read(k) == expected
read_ms = (time.perf_counter() - start) * 1000 / len(keys)
if mode == "ledger":
    assert Pending.objects.count() == History.objects.count()
    e = store.read("east", stream_name(keys[0]))[0]
    assert store.append(e) == e
    from dataclasses import replace

    for bad in [replace(e, body="{}"), replace(e, revision=99, event_id="gap")]:
        try:
            store.append(bad)
        except (Conflict, Collision):
            pass
        else:
            raise AssertionError
    assert Pending.objects.count() == History.objects.count()


def probes():
    from threading import Barrier

    if buy:
        from flowroom.service import Conflict as Lost
    else:
        from jobs.models import Changed as Lost
    key = new()
    gate = Barrier(2, timeout=10)

    def compete(_):
        try:
            connection.ensure_connection()
            gate.wait()
            run(key, steps[0])
            return True
        except Lost:
            return False
        finally:
            connections.close_all()

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(compete, range(2))) == 1
    assert read(key) == expected[: 2 if buy else 1]
    result = dict(race="one winner")
    with transaction.atomic():
        row = Event.objects.order_by("pk").last()
        Event.objects.filter(pk=row.pk).update(action="direct")
        result["direct_update"] = "direct" in read(key)
        row.pk = None
        if buy:
            row.revision += 1
        row.action = "bulk"
        Event.objects.bulk_create([row])
        result["bulk"] = "bulk" in read(key)
        transaction.set_rollback(True)
    if mode == "es":
        from eventsourcing.persistence import IntegrityError
        from dataclasses import replace

        entry = recorder.select_events(uuid.UUID(int=key))[0]
        try:
            recorder.insert_events([entry])
        except IntegrityError:
            result["retry"] = "duplicate rejected"
        else:
            raise AssertionError
        recorder.insert_events([replace(entry, originator_version=99)])
        result["gap"] = (
            recorder.select_events(uuid.UUID(int=key))[-1].originator_version == 99
        )
    if mode == "ledger":
        from ledgerroom.django.delivery import RetryPolicy

        result.update(retry="same event", gap=False)
        failed = []

        def outage(e):
            failed.append(e)
            raise ConnectionError

        policy = RetryPolicy(pause_seconds=1)
        assert store.work(send=outage, limit=1, policy=policy)["paused"] == 1
        connections.close_all()
        delivered = []
        assert (
            DjangoStore().work(send=delivered.append, limit=1, policy=policy)["paused"]
            == 1
        )
        assert not delivered
        time.sleep(1.1)
        assert (
            DjangoStore().work(send=delivered.append, limit=1, policy=policy)[
                "delivered"
            ]
            == 1
        )
        assert failed == delivered
        result["outage"] = "paused and resumed"
    return result


print(
    json.dumps(
        dict(
            app=app,
            probes=probes() if faults else None,
            mode=os.environ["LR_LABEL"]
            if os.getenv("M50")
            else ("b1" if os.getenv("BEFORE") == "b1" else "b2")
            if os.getenv("BEFORE") and os.getenv("M45")
            else "previous"
            if os.getenv("BEFORE") and os.getenv("M38")
            else "beta"
            if mode == "ledger" and __version__ == "0.1.0b1" and os.getenv("BASELINE")
            else mode,
            trial=int(trial),
            actions=len(latencies) * 2,
            sql=sql,
            serial=serial,
            parallel=parallel,
            p50=statistics.median(latencies),
            p95=statistics.quantiles(latencies, n=100, method="inclusive")[94],
            p99=statistics.quantiles(latencies, n=100, method="inclusive")[98],
            read_ms=read_ms,
            bytes_per_action=growth / (2 * len(latencies)),
        )
    )
)
