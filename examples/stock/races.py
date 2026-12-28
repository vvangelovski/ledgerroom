from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless

from django.db import connection, connections
from django.test import TransactionTestCase
from engineroom import ActorRef, CallContext, Status
from ledgerroom import Conflict, Event
from .operations import store, warehouse, replay
from .models import Stock


@skipUnless(connection.vendor in ("postgresql", "mysql"), "Requires a server database")
class ServerRace(TransactionTestCase):
    def race(self, write):
        barrier = Barrier(8, timeout=20)

        def worker(n):
            try:
                connection.ensure_connection()
                barrier.wait()
                return write(n)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(8) as pool:
            return list(pool.map(worker, range(8)))

    def test_stock(self):
        item = Stock.objects.create(workspace="north", receiver="alice")

        def receive(n):
            ctx = CallContext(
                actor=ActorRef("user", "warehouse", "alice"),
                workspace="north",
                correlation_id=str(n),
            )
            return warehouse.execute(
                ctx,
                item.pk,
                operation="receive",
                version=1,
                expected_revision="0",
                data={"delivery_id": str(n), "quantity": n + 1},
            ).status

        results = self.race(receive)
        self.assertCountEqual(results, [Status.OK] + [Status.CONFLICT] * 7)
        item.refresh_from_db()
        events = store.read("north", f"stock:{item.pk}")
        self.assertEqual(item.quantity, results.index(Status.OK) + 1)
        self.assertEqual(replay(events), item.quantity)
        self.assertEqual((item.revision, len(events), store.pending.count()), (1, 1, 1))

    def test_competing_appends(self):
        def append(n):
            try:
                store.append(Event("north", "stock", 1, str(n), "received", "{}"))
                return True
            except Conflict:
                return False

        self.assertEqual(sum(self.race(append)), 1)
        self.assertEqual(store.pending.count(), 1)

    def test_identical_retries(self):
        event = Event("north", "stock", 1, "one", "received", "{}")
        self.assertEqual(self.race(lambda n: store.append(event)), [event] * 8)
        self.assertEqual(store.read("north", "stock"), (event,))
        self.assertEqual(store.pending.count(), 1)

    def test_concurrent_workers(self):
        from threading import Lock
        from ledgerroom.django.store import DjangoStore

        log = []
        guard = Lock()
        for revision in range(1, 4):
            for i in range(8):
                store.append(
                    Event(
                        "north", str(i), revision, f"{i}-{revision}", "received", "{}"
                    )
                )

        def send(event):
            with guard:
                log.append((event.stream, event.revision))

        results = self.race(lambda _: DjangoStore().work(send=send))
        self.assertEqual(sum(r["delivered"] for r in results), 24)
        self.assertFalse(store.pending.exists())
        for i in range(8):
            self.assertEqual([r for s, r in log if s == str(i)], [1, 2, 3])

    def test_two_destinations_under_contention(self):
        from ledgerroom.django.models import ArchiveReceipt, SendPending
        from ledgerroom.django.store import DjangoStore
        from tests.test_dual import Target

        with self.settings(LEDGERROOM_DUAL_OUTBOX=True):
            events = [
                Event("tenant", str(i), 1, str(i), "receipt", "{}") for i in range(12)
            ]
            for event in events:
                store.append(event)
            sent = []

            def run(i):
                db = DjangoStore()
                return db.work(archive=Target()) if i % 2 else db.work(send=sent.append)

            counts = self.race(run)
            self.assertEqual(sum(r["delivered"] for r in counts), 24)
            self.assertCountEqual(sent, events)
            self.assertEqual(ArchiveReceipt.objects.count(), 12)
            self.assertFalse(SendPending.objects.exists())
            self.assertFalse(store.pending.exists())

    @skipUnless(connection.vendor == "mysql", "MySQL identifier collation")
    def test_collation_drift(self):
        from ledgerroom.django.apps import check_identifiers

        self.assertEqual(check_identifiers(databases=["default"]), [])
        with connection.cursor() as cursor:
            try:
                cursor.execute(
                    "ALTER TABLE ledgerroom_record MODIFY tenant varchar(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci NOT NULL"
                )
                self.assertEqual(
                    [e.id for e in check_identifiers(databases=["default"])],
                    ["ledgerroom.E005"],
                )
            finally:
                cursor.execute(
                    "ALTER TABLE ledgerroom_record MODIFY tenant varchar(128) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin NOT NULL"
                )
