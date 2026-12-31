import json
import unittest
from dataclasses import replace
from ledgerroom import Event, MemoryStore
from ledgerroom.projections import MemorySnapshots, Projection, StaleSnapshot


def add(total, event):
    return total + json.loads(event.body)["units"]


balance = Projection("balance", 1, int, add)


def populate(store, start=1, end=6, tenant="north"):
    for i in range(start, end + 1):
        store.append(
            Event(tenant, "stock", i, str(i), "arrival", json.dumps({"units": i}))
        )


class Contract:
    def run_balance(self, projection=balance, **options):
        return projection.run(
            self.store, "north", "stock", snapshots=self.cache, batch=2, **options
        )

    def test_incremental(self):
        populate(self.store)
        first = self.run_balance()
        self.assertEqual(first.state, 21)
        populate(self.store, 7, 8)
        seen = []

        def counting(state, event):
            seen.append(event.revision)
            return add(state, event)

        result = self.run_balance(replace(balance, reduce=counting))
        self.assertEqual(seen, [7, 8])
        self.assertEqual(result, balance.run(self.store, "north", "stock"))
        self.assertEqual(result, self.run_balance(rebuild=True))
        self.assertEqual(result.state, 36)
        self.assertEqual(
            self.run_balance(replace(balance, version=2, initial=lambda: 100)).state,
            136,
        )
        self.assertEqual(self.run_balance(), result)
        self.assertEqual(
            balance.run(self.store, "south", "stock", snapshots=self.cache).revision, 0
        )
        self.assertEqual(
            balance.run(self.store, "north", "other", snapshots=self.cache).state, 0
        )

    def test_interrupted_and_rebuilt(self):
        populate(self.store)

        def fail(state, event):
            if event.revision == 4:
                raise RuntimeError()
            return add(state, event)

        with self.assertRaises(RuntimeError):
            self.run_balance(replace(balance, reduce=fail))
        self.cache = self.fresh_cache()
        seen = []

        def observe(state, event):
            seen.append(event.revision)
            return add(state, event)

        before = self.run_balance(replace(balance, reduce=observe))
        self.assertEqual(seen, [3, 4, 5, 6])
        with self.assertRaises(RuntimeError):
            self.run_balance(replace(balance, reduce=fail), rebuild=True)
        self.assertEqual(before, self.run_balance())

    def test_old_writer_cannot_replace_newer(self):
        populate(self.store)

        def race(state, event):
            if event.revision == 1:
                self.run_balance()
            return add(state, event)

        with self.assertRaises(StaleSnapshot):
            self.run_balance(replace(balance, reduce=race))
        self.assertEqual(self.run_balance().state, 21)

    def test_truncated_or_changed_source(self):
        populate(self.store)
        self.run_balance()
        other = MemoryStore()
        populate(other, end=5)
        with self.assertRaises(StaleSnapshot):
            balance.run(other, "north", "stock", snapshots=self.cache)
        other.append(Event("north", "stock", 6, "6", "arrival", '{"units":99}'))
        with self.assertRaises(StaleSnapshot):
            balance.run(other, "north", "stock", snapshots=self.cache)


class InMemory(Contract, unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.cache = MemorySnapshots()

    def fresh_cache(self):
        return self.cache

    def test_minimal_store(self):
        populate(self.store)

        class Basic:
            read = self.store.read

        self.assertEqual(balance.run(Basic(), "north", "stock").state, 21)


class JsonReplay(unittest.TestCase):
    def test_explicit_order_and_separate_lists(self):
        def fold(state, event):
            if event.revision == 1:
                return {"order": ["z", "a"], "votes": {"z": [], "a": []}}
            state["votes"][state["order"][0]].append(event.revision)
            return state

        projection = Projection("votes", 2, dict, fold)
        expected = {"order": ["z", "a"], "votes": {"z": [2], "a": []}}
        store = MemoryStore()
        cache = MemorySnapshots()
        populate(store, end=1)
        projection.run(store, "north", "stock", snapshots=cache)
        populate(store, start=2, end=2)
        resumed = projection.run(store, "north", "stock", snapshots=cache)
        self.assertEqual(resumed.state, expected)
        for size in (1, 2):
            self.assertEqual(
                projection.run(store, "north", "stock", batch=size), resumed
            )
