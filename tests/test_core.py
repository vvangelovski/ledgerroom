import unittest
from concurrent.futures import ThreadPoolExecutor
from ledgerroom import MemoryStore, Conflict, Collision, Event


def entry(n=1, id="a", tenant="shop"):
    return Event(tenant, "stock", n, id, "received", '{"qty": 3}')


class Contract:
    def test_pages(self):
        from ledgerroom.streams import read_page, iter_events

        for i in range(1, 6):
            self.store.append(entry(i, str(i)))
        page = read_page(self.store, "shop", "stock", limit=2)
        self.assertTrue(page.more)
        self.store.append(entry(6, "6"))
        tail = iter_events(
            self.store, "shop", "stock", after=page.after, head=page.head, batch=2
        )
        self.assertEqual([e.revision for e in tail], [3, 4, 5])
        self.assertEqual(list(iter_events(self.store, "other", "stock")), [])
        for kw in (
            dict(limit=True),
            dict(limit=1001),
            dict(after=-1),
            dict(head=1, after=2),
        ):
            with self.assertRaises(ValueError):
                read_page(self.store, "shop", "stock", **kw)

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

    def test_non_text_scope(self):
        stored = Event("1", "2", 1, "id", "kind", "{}")
        self.store.append(stored)
        self.assertEqual(self.store.read("1", "2"), (stored,))
        for tenant, stream in [(1, "2"), ("1", 2), ("01", "2")]:
            with self.subTest(tenant=tenant, stream=stream):
                self.assertEqual(self.store.read(tenant, stream), ())
                self.assertEqual(self.store.projection_head(tenant, stream), 0)
                self.assertEqual(self.store.projection_page(tenant, stream, 0, 1), ())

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
