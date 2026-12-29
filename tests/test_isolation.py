from concurrent.futures import ThreadPoolExecutor
from unittest import skipUnless
from unittest.mock import patch
from django.db import connection, transaction, IntegrityError
from django.test import TransactionTestCase
from ledgerroom import Conflict
from ledgerroom.django.store import DjangoStore, RetryTransaction
from ledgerroom.django.delivery import check_mode
from .test_core import entry


@skipUnless(connection.vendor == "postgresql", "PostgreSQL only")
class Isolation(TransactionTestCase):
    def race(self, level, same=False):
        check_mode("default", initialize=True)

        def winner():
            try:
                DjangoStore().append(entry())
            finally:
                connection.close()

        store = DjangoStore()
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL " + level)
            self.assertFalse(store.read("shop", "stock"))
            with ThreadPoolExecutor(1) as pool:
                pool.submit(winner).result(timeout=15)
            store.append(entry(id="a" if same else "b"))

    def test_snapshot(self):
        with self.assertRaises(Conflict):
            self.race("REPEATABLE READ", True)
        self.assertEqual(DjangoStore().append(entry()), entry())

    def test_serializable(self):
        with self.assertRaises((Conflict, RetryTransaction)):
            self.race("SERIALIZABLE")

    def test_committed(self):
        with self.assertRaises(Conflict):
            self.race("READ COMMITTED")

    def test_unrelated_failure(self):
        store = DjangoStore()
        with patch(
            "ledgerroom.django.store._insert_postgres",
            side_effect=IntegrityError("queue"),
        ):
            with self.assertRaisesRegex(IntegrityError, "queue"):
                store.append(entry())
        self.assertFalse(store.records.exists())

    def test_transaction_abort(self):
        def fail(*args):
            with connection.cursor() as cursor:
                cursor.execute(
                    "DO $$ BEGIN RAISE EXCEPTION USING ERRCODE='40001'; END $$"
                )

        store = DjangoStore()
        with patch("ledgerroom.django.store._insert_postgres", side_effect=fail):
            with self.assertRaises(RetryTransaction):
                store.append(entry())
        self.assertFalse(store.records.exists())

    def test_outer_commit_belongs_to_caller(self):
        with connection.cursor() as c:
            c.execute(
                "CREATE TEMP TABLE commit_failure (id int UNIQUE DEFERRABLE INITIALLY DEFERRED) ON COMMIT PRESERVE ROWS"
            )
            try:
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        c.execute("INSERT INTO commit_failure VALUES (1),(1)")
                        self.assertEqual(DjangoStore().append(entry()), entry())
                self.assertFalse(DjangoStore().records.exists())
            finally:
                c.execute("DROP TABLE commit_failure")

    def test_combined_write_budget(self):
        store = DjangoStore()
        store.append(entry())
        with transaction.atomic(), self.assertNumQueries(3):
            store.append(entry(2, "b"))
        self.assertEqual(store.pending.count(), 2)

    def test_queue_rejection_rolls_back_record(self):
        with connection.cursor() as c:
            c.execute(
                "ALTER TABLE ledgerroom_pending ADD CONSTRAINT bench_reject CHECK (attempts > 0) NOT VALID"
            )
            try:
                with self.assertRaises(IntegrityError):
                    DjangoStore().append(entry())
                self.assertFalse(DjangoStore().records.exists())
            finally:
                c.execute("ALTER TABLE ledgerroom_pending DROP CONSTRAINT bench_reject")

    def test_receiver_keeps_orm_path(self):
        from django.db.models.signals import post_save
        from ledgerroom.django.models import Pending

        seen = []

        def receiver(sender, instance, **kwargs):
            seen.append(instance.record_id)

        post_save.connect(receiver, sender=Pending)
        try:
            DjangoStore().append(entry())
            self.assertEqual(seen, [Pending.objects.get().record_id])
        finally:
            post_save.disconnect(receiver, sender=Pending)

    def test_dual_queue_cannot_silently_skip_a_send(self):
        from ledgerroom.django.models import SendPending

        store = DjangoStore()
        with self.settings(LEDGERROOM_DUAL_OUTBOX=True), connection.cursor() as c:
            store.append(entry())
            with transaction.atomic(), self.assertNumQueries(3):
                store.append(entry(2, "b"))
            c.execute("""CREATE FUNCTION pg_temp.skip_delivery() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN RETURN NULL; END $$""")
            c.execute("""CREATE TRIGGER skip_delivery BEFORE INSERT ON ledgerroom_sendpending
                FOR EACH ROW EXECUTE FUNCTION pg_temp.skip_delivery()""")
            try:
                with self.assertRaisesRegex(IntegrityError, "Missing outbox row"):
                    store.append(entry(3, "c"))
                self.assertEqual(store.records.count(), 2)
                self.assertEqual(store.pending.count(), 2)
                self.assertEqual(SendPending.objects.count(), 2)
            finally:
                c.execute("DROP TRIGGER skip_delivery ON ledgerroom_sendpending")
                c.execute("DROP FUNCTION pg_temp.skip_delivery()")
