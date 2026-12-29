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
        with patch.object(store.pending, "create", side_effect=IntegrityError("queue")):
            with self.assertRaisesRegex(IntegrityError, "queue"):
                store.append(entry())
        self.assertFalse(store.records.exists())

    def test_transaction_abort(self):
        def fail(**kwargs):
            with connection.cursor() as cursor:
                cursor.execute(
                    "DO $$ BEGIN RAISE EXCEPTION USING ERRCODE='40001'; END $$"
                )

        store = DjangoStore()
        with patch.object(store.pending, "create", side_effect=fail):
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
