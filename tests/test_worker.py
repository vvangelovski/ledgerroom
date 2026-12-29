from unittest import skipUnless
from unittest.mock import patch
from django.core.management import call_command, CommandError
from django.db import connection, transaction
from django.test import TransactionTestCase, override_settings
from ledgerroom.django.worker import Listener, run_loop, _delay
from ledgerroom.django.store import DjangoStore
from .test_core import entry


class Worker(TransactionTestCase):
    def test_options(self):
        for args in [
            ("stats", "--loop"),
            ("work", "--adaptive"),
            ("work", "--idle-seconds", "1"),
            ("work", "--loop", "--idle-seconds", "0"),
        ]:
            with self.assertRaises(CommandError):
                call_command("ledger_outbox", *args)

    def test_adaptive(self):
        waits = []

        def wait(delay, stopped):
            waits.append(delay)
            if len(waits) == 4:
                DjangoStore().append(entry())
            return False

        with patch.object(Listener, "wait", side_effect=wait):
            run_loop(
                DjangoStore(),
                idle_seconds=1,
                adaptive=True,
                send=lambda _: None,
                stopped=lambda: len(waits) == 5,
                report=lambda _: None,
            )
        self.assertEqual(waits, [0.25, 0.5, 1, 1, 0.25])

    def test_poll(self):
        store = DjangoStore()
        sent = []
        reports = []

        def produce(seconds):
            if not store.records.exists():
                store.append(entry())

        with patch("ledgerroom.django.worker.time.sleep", side_effect=produce):
            run_loop(
                store,
                idle_seconds=0.01,
                send=sent.append,
                stopped=lambda: bool(sent),
                report=reports.append,
            )
        self.assertEqual(sent, [entry()])
        self.assertEqual(reports[0]["delivered"], 1)

    def test_retry_delay(self):
        store = DjangoStore()
        store.append(entry())

        def fail(e):
            raise ValueError

        store.work(send=fail)
        self.assertLessEqual(_delay("default", "send", 30), 5)

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL only")
    @override_settings(LEDGERROOM_NOTIFY=True)
    def test_commit_rollback_and_reconnect(self):
        listener = Listener("default")
        self.addCleanup(listener.close)
        listener.subscribe()
        self.assertIsNotNone(listener.session)
        with transaction.atomic():
            DjangoStore().append(entry())
            transaction.set_rollback(True)
        self.assertFalse(listener.wait(0.1, lambda: False))
        with transaction.atomic():
            DjangoStore().append(entry())
            self.assertFalse(listener.wait(0.1, lambda: False))
        self.assertTrue(listener.wait(2, lambda: False))
        listener.session.close()
        with self.assertLogs("ledgerroom.worker"):
            self.assertFalse(listener.wait(0.1, lambda: False))
        listener.subscribe()
        DjangoStore().append(entry(2, "b"))
        self.assertTrue(listener.wait(2, lambda: False))
