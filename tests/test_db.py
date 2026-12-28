from django.test import TransactionTestCase
from django.db import transaction
from ledgerroom.django.store import DjangoStore
from .test_core import Contract, entry


class Database(Contract, TransactionTestCase):
    def setUp(self):
        self.store = DjangoStore()

    def test_rollback(self):
        with transaction.atomic():
            self.store.append(entry())
            with self.assertRaises(RuntimeError):
                self.store.drain(print)
            transaction.set_rollback(True)
        self.assertFalse(self.store.pending.exists())
        self.assertFalse(self.store.read("shop", "stock"))

    def test_delivery(self):
        self.store.append(entry())
        self.store.append(entry())

        def fail(e):
            raise IOError()

        with self.assertRaises(IOError):
            self.store.drain(fail)
        sent = []
        self.assertEqual(self.store.drain(sent.append), 1)
        self.assertEqual(sent, [entry()])
        self.assertEqual(self.store.drain(sent.append), 0)
