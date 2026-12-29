from unittest import TestCase
from django.test import TransactionTestCase, override_settings
from ledgerroom import Event, wire
from ledgerroom.django.store import DjangoStore
from ledgerroom.django.delivery import RetryPolicy
from ledgerroom.django.models import SendPending, Pending
from .test_core import entry


class Payload(TestCase):
    def test_frozen_nested_roundtrip(self):
        args = dict(
            tenant="shop", stream="stock", revision=1, event_id="a", kind="received"
        )
        value = {"items": [{"name": "ø"}], "qty": 3}
        event = Event.from_payload(**args, payload=value)
        value["items"].clear()
        data = event.payload
        self.assertEqual(data["items"][0]["name"], "ø")
        with self.assertRaises(TypeError):
            data["items"][0]["name"] = "changed"
        self.assertEqual(
            Event.from_payload(**args, payload=data), wire.decode(wire.envelope(event))
        )
        with self.assertRaises(TypeError):
            Event.from_payload(**args, payload={1: "bad"})
        with self.assertRaises(ValueError):
            Event.from_payload(**args, payload=float("nan"))


class Batch(TransactionTestCase):
    def seed(self):
        db = DjangoStore()
        for tenant in ("a", "b", "c"):
            db.append(entry(tenant=tenant))
            db.append(entry(2, "b", tenant))
        return db

    def test_order_and_limit(self):
        db = self.seed()
        seen = []
        for size in (True, 0, 129):
            with self.assertRaises(ValueError):
                db.work_batch(send=seen.append, size=size)
        self.assertEqual(
            db.work_batch(send=seen.append, limit=4, size=3)["delivered"], 4
        )
        self.assertEqual(db.work_batch(send=seen.append, size=3)["delivered"], 2)
        for events in seen:
            self.assertIsInstance(events, tuple)
            self.assertEqual(len({e.tenant for e in events}), len(events))
        for tenant in "abc":
            self.assertEqual(
                [e.revision for batch in seen for e in batch if e.tenant == tenant],
                [1, 2],
            )

    def test_fenced_partial_reclaim(self):
        db = self.seed()

        def lose(items):
            self.assertEqual(len(items), 3)
            from uuid import uuid4

            db.pending.filter(
                record__tenant=items[0].tenant, record__revision=1
            ).update(lease=uuid4())

        result = db.work_batch(send=lose, limit=3)
        self.assertEqual((result["lost"], result["delivered"]), (1, 2))
        self.assertEqual(db.pending.count(), 4)

    def test_outage_and_poison(self):
        db = self.seed()

        def refuse(items):
            raise ValueError

        result = db.work_batch(send=refuse, limit=2, policy=RetryPolicy(attempts=1))
        self.assertEqual(result["dead"], 2)

        def outage(items):
            raise ConnectionError

        self.assertEqual(db.work_batch(send=outage)["paused"], 1)
        self.assertEqual(db.pending.filter(attempts=0).count(), 4)

    @override_settings(LEDGERROOM_DUAL_OUTBOX=True)
    def test_independent(self):
        db = self.seed()
        self.assertEqual(db.work_batch(send=lambda events: None)["delivered"], 6)
        self.assertEqual(SendPending.objects.count(), 0)
        self.assertEqual(Pending.objects.count(), 6)

    def test_command_requires_separate_callback(self):
        from django.core.management import call_command, CommandError
        from io import StringIO

        self.seed()
        batches = []
        with self.settings(LEDGERROOM_SEND=batches.append):
            with self.assertRaises(CommandError):
                call_command("ledger_outbox", "work", batch_size=2)
        with self.settings(LEDGERROOM_SEND_BATCH=batches.append):
            call_command(
                "ledger_outbox", "work", batch_size=2, limit=2, stdout=StringIO()
            )
        self.assertEqual([len(b) for b in batches], [2])

    def test_poison_stays_ahead_of_later_revisions(self):
        db = self.seed()

        def fail(events):
            raise ValueError

        result = db.work_batch(send=fail, policy=RetryPolicy(attempts=1))
        self.assertEqual(result["dead"], 3)
        self.assertEqual(db.work_batch(send=self.fail)["delivered"], 0)

    def test_stop_between_batches(self):
        db = self.seed()
        seen = []
        result = db.work_batch(send=seen.append, size=2, stopped=lambda: bool(seen))
        self.assertEqual(result["delivered"], 2)
        self.assertEqual(db.pending.filter(attempts=0).count(), 4)
