from datetime import timedelta
from unittest.mock import patch
from io import StringIO
import json
from django.core.management import call_command, CommandError
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone
from ledgerroom.django.delivery import RetryPolicy, metrics
from ledgerroom.django.store import DjangoStore
from .test_core import entry


class Delivery(TransactionTestCase):
    def setUp(self):
        self.db = DjangoStore()
        self.db.append(entry())
        self.pk = self.db.pending.get().pk

    def cmd(self, action, **kwargs):
        out = StringIO()
        call_command("ledger_outbox", action, stdout=out, **kwargs)
        return json.loads(out.getvalue())

    def expire(self):
        self.db.pending.filter(pk=self.pk).update(
            available_at=timezone.now() - timedelta(seconds=1)
        )

    def test_isolation_and_redrive(self):
        self.db.append(entry(2, "b"))
        self.db.append(entry(tenant="other"))
        sent = []

        def send(e):
            if e.tenant == "shop":
                raise IOError("private error")
            sent.append(e)

        with self.settings(LEDGERROOM_SEND=send, LEDGERROOM_RETRY=dict(attempts=2)):
            self.assertEqual(
                self.cmd("work"), dict(delivered=1, retried=1, dead=0, lost=0)
            )
            self.assertEqual(sent, [entry(tenant="other")])
            self.assertEqual(self.cmd("stats")["delayed"], 1)
            self.assertEqual(metrics()["ready"], 0)
            self.expire()
            self.assertEqual(self.cmd("work")["dead"], 1)
            self.assertEqual(self.cmd("dead")["record"], self.pk)
            self.assertEqual(self.cmd("redrive", record=self.pk)["status"], "eligible")
            self.assertEqual(metrics()["dead"], 1)
            self.assertEqual(
                self.cmd("redrive", record=self.pk, apply=True)["status"], "queued"
            )
            with self.assertRaises(CommandError):
                self.cmd("redrive", record=self.pk, apply=True)
        self.assertEqual(self.db.work(send=sent.append)["delivered"], 2)
        self.assertEqual(sent[1:], [entry(), entry(2, "b")])

    def test_backoff(self):
        def fail(e):
            raise IOError

        now = timezone.now()
        for delay in (5, 10, 12):
            with patch("ledgerroom.django.delivery.timezone.now", return_value=now):
                self.db.work(send=fail, policy=RetryPolicy(max_seconds=12))
                now += timedelta(seconds=delay)
                self.assertEqual(self.db.pending.get().available_at, now)

    def test_crash_after_send(self):
        sent = []

        def crash(e):
            sent.append(e)
            raise SystemExit

        with self.assertRaises(SystemExit):
            self.db.work(send=crash)
        self.assertEqual(metrics()["leased"], 1)
        self.assertEqual(self.db.work(send=sent.append)["delivered"], 0)
        self.expire()
        self.assertEqual(metrics()["expired"], 1)
        self.assertEqual(self.db.work(send=sent.append)["delivered"], 1)
        self.assertEqual(sent, [entry(), entry()])

    def test_stale_claim(self):
        def crash(e):
            raise SystemExit

        def slow(e):
            self.expire()
            with self.assertRaises(SystemExit):
                self.db.work(send=crash)

        self.assertEqual(self.db.work(send=slow)["lost"], 1)
        self.assertEqual(metrics()["leased"], 1)
        self.expire()
        self.assertEqual(
            self.db.work(send=slow, policy=RetryPolicy(attempts=2))["dead"], 1
        )

    def test_rollback_after_send(self):
        sent = []
        with (
            patch(
                "ledgerroom.django.pg_worker.ack"
                if connection.vendor == "postgresql"
                else "django.db.models.query.QuerySet.delete",
                side_effect=IOError,
            ),
            self.assertRaises(IOError),
        ):
            self.db.work(send=sent.append)
        self.expire()
        self.assertEqual(self.db.work(send=sent.append)["delivered"], 1)
        self.assertEqual(sent, [entry(), entry()])

    def test_outage_preserves_budget_and_pauses_other_workers(self):
        def offline(event):
            raise ConnectionError

        self.db.append(entry(tenant="other"))
        self.assertEqual(
            self.db.work(send=offline, policy=RetryPolicy(attempts=1))["paused"], 1
        )
        self.assertFalse(self.db.pending.exclude(attempts=0).exists())
        sent = []
        self.assertEqual(DjangoStore().work(send=sent.append)["paused"], 1)
        with patch(
            "ledgerroom.django.delivery.timezone.now",
            return_value=timezone.now() + timedelta(seconds=61),
        ):
            self.assertEqual(self.db.work(send=sent.append)["delivered"], 2)

    def test_bulk_atomic(self):
        self.db.append(entry(tenant="other"))

        def fail(event):
            raise ValueError

        self.db.work(send=fail, policy=RetryPolicy(attempts=1))
        ids = list(self.db.pending.values_list("pk", flat=True))
        with self.assertRaises(CommandError):
            self.cmd("redrive", record=ids + [max(ids) + 1], apply=True)
        self.assertEqual(metrics()["dead"], 2)
        self.assertEqual(
            self.cmd("redrive", record=ids, apply=True)["status"], "queued"
        )
        self.assertEqual(metrics()["ready"], 2)

    def test_stop_after_ack(self):
        import signal

        self.db.append(entry(tenant="other"))
        previous = signal.getsignal(signal.SIGTERM)

        def stop(event):
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)

        with self.settings(LEDGERROOM_SEND=stop):
            self.assertEqual(self.cmd("work")["delivered"], 1)
        self.assertEqual(signal.getsignal(signal.SIGTERM), previous)
        self.assertEqual(metrics()["ready"], 1)
