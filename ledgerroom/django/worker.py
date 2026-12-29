"""Queue polling with optional PostgreSQL session wakeups."""

from contextlib import closing
import logging
import time
from django.conf import settings
from django.db import connections, close_old_connections, transaction
from django.utils import timezone
from .delivery import queue
from .models import DestinationPause

log = logging.getLogger("ledgerroom.worker")


def notify_after_commit(db):
    if db.vendor == "postgresql" and getattr(settings, "LEDGERROOM_NOTIFY", False):

        def notify():
            with db.cursor() as c:
                c.execute("SELECT pg_notify('ledgerroom_outbox','')")

        transaction.on_commit(notify, using=db.alias, robust=True)


class Listener:
    def __init__(self, using):
        self.using = using
        self.session = None

    def close(self):
        if self.session is not None:
            self.session.close()
            self.session = None

    def subscribe(self):
        db = connections[self.using]
        if (
            self.session is not None
            or db.vendor != "postgresql"
            or not getattr(settings, "LEDGERROOM_NOTIFY", False)
        ):
            return
        if db.Database.__name__ != "psycopg":
            return
        params = db.get_connection_params()
        params.update(autocommit=True, connect_timeout=5)
        try:
            self.session = db.Database.connect(**params)
            self.session.execute("LISTEN ledgerroom_outbox")
        except db.Database.Error:
            log.warning("Listener unavailable, polling", exc_info=True)
            self.close()

    def wait(self, timeout, stopped):
        deadline = time.monotonic() + timeout
        while not stopped():
            remaining = min(0.5, deadline - time.monotonic())
            if remaining <= 0:
                return False
            if self.session is None:
                time.sleep(remaining)
                continue
            try:
                with closing(
                    self.session.notifies(timeout=remaining, stop_after=1)
                ) as events:
                    if next(events, None) is not None:
                        return True
            except (connections[self.using].Database.Error, TypeError):
                log.warning("Listener disconnected, polling", exc_info=True)
                self.close()
        return False


def _delay(using, destination, idle):
    now = timezone.now()
    pause = (
        DestinationPause.objects.using(using)
        .filter(destination=destination, until__gt=now)
        .first()
    )
    due = (
        pause.until
        if pause
        else queue(using, destination)
        .filter(dead_at=None, available_at__isnull=False)
        .order_by("available_at")
        .values_list("available_at", flat=True)
        .first()
    )
    return min(idle, max(0.05, (due - now).total_seconds())) if due else idle


def run_loop(store, *, idle_seconds, stopped, report, adaptive=False, **options):
    destination = "archive" if options.get("archive") is not None else "send"
    initial = min(0.25, idle_seconds) if adaptive else idle_seconds
    interval = initial
    with closing(Listener(store.using)) as listener:
        while not stopped():
            close_old_connections()
            listener.subscribe()
            work = store.work_batch if "size" in options else store.work
            result = work(stopped=stopped, **options)
            if any(result[key] for key in ("delivered", "retried", "dead", "lost")):
                interval = initial
                report(result)
                if not result.get("paused"):
                    continue
            if not stopped():
                if result.get("paused"):
                    interval = idle_seconds
                woke = listener.wait(
                    _delay(store.using, destination, interval), stopped
                )
                interval = initial if woke else min(idle_seconds, interval * 2)
