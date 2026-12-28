import unittest
from concurrent.futures import ThreadPoolExecutor
from ledgerroom import MemoryStore, Conflict, Collision, Event


def entry(n=1, id="a", tenant="shop"):
    return Event(tenant, "stock", n, id, "received", '{"qty": 3}')


class Contract:
    def test_exact_identifiers(self):
        for tenant in ("acme", "ACME", "ácme", "acme ", "ácme"):
            for stream in ("stock", "STOCK", "stock "):
                event = Event(tenant, stream, 1, stream, "receipt", "{}")
                self.store.append(event)
                self.assertEqual(self.store.read(tenant, stream), (event,))
        self.assertEqual(
            self.store.read("acme", "stock"),
            (Event("acme", "stock", 1, "stock", "receipt", "{}"),),
        )

    def test_retry(self):
        self.store.append(entry())
        self.store.append(entry(2, "b"))
        self.assertEqual(self.store.append(entry()), entry())
        self.assertEqual(self.store.read("shop", "stock"), (entry(), entry(2, "b")))
        with self.assertRaises(Collision):
            self.store.append(entry(2))

    def test_scope(self):
        self.store.append(entry())
        self.store.append(entry(tenant="other"))
        self.assertEqual(self.store.read("shop", "stock"), (entry(),))

    def test_versions(self):
        with self.assertRaises(Conflict):
            self.store.append(entry(2))
        self.store.append(entry())
        with self.assertRaises(Conflict):
            self.store.append(entry(1, "b"))


class Memory(Contract, unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()

    def test_race(self):
        def write(i):
            try:
                self.store.append(entry(1, str(i)))
            except Conflict:
                return False
            return True

        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(write, range(8))), 1)
