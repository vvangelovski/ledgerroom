"""Standalone consumer run by three isolated interpreters against disposable stores."""

import json
import sys
from pathlib import Path

import django
from django.conf import settings

phase, backend, baseline = sys.argv[1:]
settings.configure(
    SECRET_KEY="synthetic",
    INSTALLED_APPS=["ledgerroom.django"],
    DATABASES={
        "default": {"ENGINE": "django.db.backends." + backend, "NAME": "orders"}
    },
)
django.setup()


def check():
    from django.core.management import call_command
    from django.db import transaction, connection
    from django.db.migrations.recorder import MigrationRecorder
    from ledgerroom import Event, Conflict, Collision, wire
    from ledgerroom.django.store import DjangoStore

    if phase != "restore":
        call_command("migrate", verbosity=0, interactive=False)
    expected = 10 if phase == "candidate" else int(baseline)
    applied = MigrationRecorder(connection).applied_migrations()
    assert sum(app == "ledgerroom" for app, name in applied) == expected
    store = DjangoStore()
    events = [
        Event(t, "order/1", 1, "created", "order.v1", '{"units":2}')
        for t in ("north", "south")
    ]
    if phase == "seed":
        with transaction.atomic():
            for event in events:
                store.append(event)
        Path("before.json").write_bytes(wire.envelope(events[0]))
    for event in events:
        assert store.read(event.tenant, event.stream) == (event,)
        assert store.append(event) == event
    assert (
        wire.envelope(store.read("north", "order/1")[0])
        == Path("before.json").read_bytes()
    )
    if phase == "seed":
        return

    follow = Event("north", "order/1", 2, "updated", "order.v2", '{"units":3}')
    with transaction.atomic():
        store.append(follow)
        transaction.set_rollback(True)
    assert store.read("north", "order/1") == (events[0],)
    for revision, identity, error in [(3, "gap", Conflict), (1, "created", Collision)]:
        try:
            store.append(
                Event("north", "order/1", revision, identity, "order.v1", "{}")
            )
        except error:
            continue
        raise AssertionError("expected a rejected write")
    if phase == "candidate":
        from ledgerroom.streams import iter_events
        from ledgerroom.django.projections import resume_rebuild
        from ledgerroom.projections import Projection

        store.append(follow)
        assert list(iter_events(store, "north", "order/1", batch=1)) == [
            events[0],
            follow,
        ]
        total = Projection(
            "total", 1, int, lambda n, e: n + json.loads(e.body)["units"]
        )
        snapshot = resume_rebuild(
            total, "north", "order/1", generation="trial", batch=1
        )
        assert snapshot.state == 5
        events.append(follow)
    received = []
    for _ in range(4):
        store.work(send=received.append)
    assert len(received) == len(events) and set(received) == set(events)

    connection.close()


check()
print(backend, baseline, phase, "passed")
