from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4
from django.db import transaction
from django.test import TransactionTestCase
from engineroom import ActorRef, CallContext, Status
from .models import Stock
from .operations import warehouse, store, replay


class StockTests(TransactionTestCase):
    def setUp(self):
        self.item = Stock.objects.create(workspace="north", receiver="alice")
        self.ctx = CallContext(
            actor=ActorRef("user", "warehouse", "alice"),
            workspace="north",
            correlation_id="request-1",
        )
        self.delivery = str(uuid4())

    def execute(self, revision=0, quantity=4, ctx=None, delivery=None):
        return warehouse.execute(
            ctx or self.ctx,
            self.item.pk,
            operation="receive",
            version=1,
            expected_revision=str(revision),
            data={"quantity": quantity, "delivery_id": delivery or self.delivery},
        ).status

    def check_state(self, balance, revision):
        self.item.refresh_from_db()
        events = store.read("north", f"stock:{self.item.pk}")
        self.assertEqual((self.item.quantity, self.item.revision), (balance, revision))
        self.assertEqual(
            (replay(events), len(events), store.pending.count()),
            (balance, revision, revision),
        )
        return events

    def test_replay_and_delivery(self):
        self.assertEqual(self.execute(), Status.OK)
        self.assertEqual(self.execute(1, 3, delivery=str(uuid4())), Status.OK)
        events = self.check_state(7, 2)
        with self.assertRaises(ValueError):
            replay(events[1:])
        delivered = []
        store.drain(delivered.append)
        self.assertEqual(tuple(delivered), events)

    def test_retry(self):
        self.assertEqual(self.execute(), Status.OK)
        self.assertEqual(self.execute(), Status.CONFLICT)
        self.assertEqual(self.execute(1), Status.CONFLICT)
        self.assertEqual(self.execute(1, 9), Status.CONFLICT)
        self.check_state(4, 1)

    def test_rejected(self):
        self.assertEqual(self.execute(quantity=0), Status.INVALID)
        self.assertEqual(
            self.execute(ctx=replace(self.ctx, workspace="south")), Status.UNAVAILABLE
        )
        self.assertEqual(
            self.execute(
                ctx=replace(self.ctx, actor=ActorRef("user", "warehouse", "bob"))
            ),
            Status.FORBIDDEN,
        )
        self.check_state(0, 0)

    def test_outbox_failure(self):
        with patch.object(
            store.pending, "create", side_effect=RuntimeError("outbox unavailable")
        ):
            with self.assertRaises(RuntimeError):
                self.execute()
        self.check_state(0, 0)

    def test_outer_rollback(self):
        with transaction.atomic():
            self.assertEqual(self.execute(), Status.OK)
            self.check_state(4, 1)
            transaction.set_rollback(True)
        self.check_state(0, 0)

    def test_assignment_changed_after_read(self):
        from .operations import receive, StaleReceipt

        Stock.objects.filter(pk=self.item.pk).update(receiver="bob")
        with self.assertRaises(StaleReceipt):
            receive(
                replace(self.ctx, expected_revision="0"),
                self.item,
                delivery_id=self.delivery,
                quantity=4,
            )
        self.check_state(0, 0)

    def test_same_delivery_in_two_workspaces(self):
        self.assertEqual(self.execute(), Status.OK)
        north = self.item
        self.item = Stock.objects.create(workspace="south", receiver="alice")
        self.assertEqual(
            self.execute(quantity=8, ctx=replace(self.ctx, workspace="south")),
            Status.OK,
        )
        self.assertEqual(replay(store.read("north", f"stock:{north.pk}")), 4)
        self.assertEqual(replay(store.read("south", f"stock:{self.item.pk}")), 8)
        self.assertFalse(store.read("north", f"stock:{self.item.pk}"))
