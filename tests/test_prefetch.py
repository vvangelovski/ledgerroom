from io import StringIO
import json
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4
from django.core.management import call_command, CommandError
from django.db import connection
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from ledgerroom.django.store import DjangoStore
from ledgerroom.django.delivery import RetryPolicy, DestinationUnavailable
from .test_core import entry


class Prefetch(TransactionTestCase):
    def setUp(self):
        self.db = DjangoStore()
        self.items = [entry(tenant=x) for x in ("a", "b", "c")]
        self.db.append_many(self.items)

    def test_independent_poison(self):
        seen = []
        self.db.append(entry(2, "second", "b"))

        def send(e):
            seen.append(e)
            if e.tenant == "b":
                raise ValueError

        result = self.db.work(send=send, prefetch=3, policy=RetryPolicy(attempts=1))
        self.assertEqual((result["delivered"], result["dead"]), (2, 1))
        self.assertEqual(seen, self.items)
        self.assertEqual(self.db.pending.count(), 2)

    def test_outage(self):
        seen = []

        def send(e):
            seen.append(e)
            if len(seen) == 2:
                raise DestinationUnavailable

        result = self.db.work(send=send, prefetch=3)
        self.assertEqual(seen, self.items[:2])
        self.assertEqual((result["delivered"], result["paused"]), (1, 1))
        self.assertEqual(self.db.pending.filter(lease=None, attempts=0).count(), 2)

    def test_stop(self):
        seen = []
        result = self.db.work(send=seen.append, prefetch=3, stopped=lambda: bool(seen))
        self.assertEqual(result["delivered"], 1)
        self.assertEqual(self.db.pending.filter(lease=None, attempts=0).count(), 2)

    def test_interrupt(self):
        with self.assertRaises(KeyboardInterrupt):
            self.db.work(
                send=lambda e: (_ for _ in ()).throw(KeyboardInterrupt()), prefetch=3
            )
        self.assertEqual(self.db.pending.filter(attempts=0, lease=None).count(), 2)
        self.assertEqual(
            self.db.pending.filter(attempts=1, lease__isnull=False).count(), 1
        )

    def test_deadline(self):
        now = timezone.now()
        seen = []

        def send(e):
            seen.append(e)
            clock.return_value = now + timedelta(seconds=90)

        with patch(
            "ledgerroom.django.delivery.timezone.now", return_value=now
        ) as clock:
            self.db.work(send=send, prefetch=3)
        self.assertEqual(len(seen), 1)
        self.assertEqual(self.db.pending.filter(attempts=0, lease=None).count(), 2)

    def test_fenced(self):
        def send(e):
            if e.tenant == "a":
                self.db.pending.filter(record__tenant="a").update(lease=uuid4())

        result = self.db.work(send=send, prefetch=3, limit=3)
        self.assertEqual((result["delivered"], result["lost"]), (2, 1))
        self.assertEqual(self.db.pending.count(), 1)

    def test_bounds(self):
        for size in (True, 0, 129, 1.5):
            with self.assertRaises(ValueError):
                self.db.work(send=lambda e: None, prefetch=size)
        with self.assertRaises(ValueError):
            self.db.work(archive=object(), prefetch=2)
        with self.assertRaises(CommandError):
            call_command(
                "ledger_outbox", "work", "--batch-size", "2", "--prefetch", "2"
            )
        seen = []
        with self.settings(LEDGERROOM_SEND=seen.append):
            call_command(
                "ledger_outbox",
                "work",
                "--limit",
                "2",
                "--prefetch",
                "3",
                stdout=StringIO(),
            )
        self.assertEqual(seen, self.items[:2])

    def test_diagnose(self):
        out = StringIO()
        with CaptureQueriesContext(connection) as queries:
            call_command("ledger_diagnose", stdout=out)
        report = json.loads(out.getvalue())
        self.assertEqual(report["events"], 3)
        self.assertEqual(report["queues"]["combined"]["ready"], 3)
        self.assertNotIn("qty", out.getvalue())
        self.assertEqual(bool(report["postgresql"]), connection.vendor == "postgresql")
        self.assertTrue(
            all(q["sql"].strip().upper().startswith("SELECT") for q in queries)
        )
