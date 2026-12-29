"""Run from checkout with python -m ci.resilience on POSIX."""

import os
import signal
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import django
from django.conf import settings
from hypothesis import given, settings as cases, strategies as st
from ledgerroom import Event, MemoryStore, Collision, Conflict


@cases(max_examples=200, deadline=None)
@given(
    st.lists(
        st.tuples(st.sampled_from(["a", "b"]), st.integers(1, 5), st.integers(1, 5)),
        min_size=1,
        max_size=60,
    )
)
def histories(steps):
    store = MemoryStore()
    history = {"a": [], "b": []}
    for tenant, identity, revision in steps:
        event = Event(tenant, "stock", revision, str(identity), "add", "{}")
        stream = history[tenant]
        prior = next((e for e in stream if e.event_id == event.event_id), None)
        if prior and prior != event:
            expected = Collision
        elif not prior and revision != len(stream) + 1:
            expected = Conflict
        else:
            expected = None
        try:
            saved = store.append(event)
        except (Collision, Conflict) as error:
            assert type(error) is expected
        else:
            assert expected is None and saved == event
            if not prior:
                stream.append(event)
        for key, events in history.items():
            assert store.read(key, "stock") == tuple(events)


def setup(folder):
    settings.configure(
        SECRET_KEY="test",
        INSTALLED_APPS=["ledgerroom.django"],
        DATABASES={
            "default": {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": str(folder / "db"),
            }
        },
    )
    django.setup()


def child(folder, stage):
    setup(folder)
    from ledgerroom.django.store import DjangoStore

    def send(event):
        if stage == "after":
            with (folder / "sent").open("a") as output:
                print(event.event_id, file=output)
        os.kill(os.getpid(), signal.SIGKILL)

    DjangoStore().work(send=send)


def drill(folder):
    setup(folder)
    from django.core.management import call_command
    from django.utils import timezone
    from ledgerroom.django.models import Pending
    from ledgerroom.django.store import DjangoStore

    call_command("migrate", verbosity=0)
    store = DjangoStore()
    for index, stage in enumerate(("before", "after"), 1):
        event = Event("a", "stock", index, stage, "add", "{}")
        store.append(event)
        process = subprocess.run(
            [sys.executable, "-m", "ci.resilience", str(folder), stage], timeout=20
        )
        assert process.returncode == -signal.SIGKILL
        assert Pending.objects.get().lease
        seen = []
        assert store.work(send=seen.append)["delivered"] == 0
        Pending.objects.update(available_at=timezone.now())
        assert store.work(send=seen.append)["delivered"] == 1
        assert seen == [event]
        assert not Pending.objects.exists()
        assert store.read("a", "stock")[-1] == event
    assert (folder / "sent").read_text() == "after\n"

    def disconnect(event):
        channel, peer = socket.socketpair()
        peer.close()
        with channel:
            if channel.recv(1) == b"":
                raise ConnectionError("peer closed")

    store.append(Event("a", "stock", 3, "disconnect", "add", "{}"))
    assert store.work(send=disconnect)["paused"] == 1
    assert Pending.objects.get().attempts == 0


if __name__ == "__main__":
    if len(sys.argv) > 1:
        child(Path(sys.argv[1]), sys.argv[2])
    else:
        histories()
        with tempfile.TemporaryDirectory() as temp:
            drill(Path(temp))
        print("Generated histories, two killed workers and disconnected sender passed")
