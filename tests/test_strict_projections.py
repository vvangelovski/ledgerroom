"""Small two-revision counterexamples and supported JSON alternatives."""

import unittest
from functools import partial
from typing import Any
from ledgerroom import Event, MemoryStore
from ledgerroom import projections as p


def constant(value: object) -> object:
    return value


def event(n: int) -> Event:
    return Event("1", "s", n, str(n), "vote", "{}")


def unstable(mode: str, state: Any, e: Event) -> Any:
    if e.revision == 1:
        shared: list[int] = []
        return (
            [{"z": "first", "a": "second"}]
            if mode == "order"
            else {"a": [shared], "b": shared}
        )
    if mode == "order":
        return next(iter(state[0].values()))
    state["a"][0].append(7)
    return state


def safe(state: Any, e: Event) -> Any:
    if e.revision == 1:
        return {"a": [[]], "b": [], "order": ["z", "a"]}
    state["a"][0].append(7)
    return state


EXPECTED = {"a": [[7]], "b": [], "order": ["z", "a"]}


class Contract(unittest.TestCase):
    def setUp(self) -> None:
        self.store = MemoryStore()
        self.cache = p.MemorySnapshots()
        self.store.append(event(1))

    def test_existing_behavior(self) -> None:
        for mode, full, resumed in [
            ("order", "first", "second"),
            ("alias", {"a": [[7]], "b": [7]}, {"a": [[7]], "b": []}),
        ]:
            with self.subTest(mode=mode):
                store = MemoryStore()
                store.append(event(1))
                projection = p.Projection(mode, 1, dict, partial(unstable, mode))
                projection.run(store, "1", "s", snapshots=self.cache)
                store.append(event(2))
                self.assertEqual(projection.run(store, "1", "s", batch=1).state, full)
                self.assertEqual(
                    projection.run(store, "1", "s", snapshots=self.cache).state, resumed
                )

    def test_transient_state(self) -> None:
        self.store.append(event(2))
        for mode, reason in [("order", "sort"), ("alias", "shared")]:
            for batch in (1, 2):
                projection = p.StrictProjection(mode, 2, dict, partial(unstable, mode))
                with (
                    self.subTest(mode=mode, batch=batch),
                    self.assertRaisesRegex(ValueError, rf"revision 1 .*{reason}"),
                ):
                    projection.run(
                        self.store, "1", "s", batch=batch, snapshots=self.cache
                    )
                self.assertIsNone(self.cache.load(projection.key("1", "s")))

    def test_initial_and_nested_errors(self) -> None:
        cycle: list[Any] = []
        cycle.append(cycle)
        for value in [
            cycle,
            {"secret": [{"z": 0, "a": 1}]},
            {"secret": [(1,)]},
            [float("nan")],
            ["\ud800\udc00"],
            {1: "private"},
        ]:
            with self.subTest(kind=type(value)):
                projection = p.StrictProjection("x", 1, partial(constant, value), safe)
                with self.assertRaisesRegex(ValueError, "revision 0") as error:
                    projection.run(self.store, "1", "s")
                self.assertNotIn("secret", str(error.exception))
                self.assertNotIn("private", str(error.exception))

    def test_version_and_rollback(self) -> None:
        old = p.Projection("vote", 1, int, lambda n, e: n + 1)
        original = old.run(self.store, "1", "s", snapshots=self.cache)
        new = p.StrictProjection("vote", 2, dict, safe)
        prefix = new.run(self.store, "1", "s", snapshots=self.cache)
        self.store.append(event(2))
        bad = p.StrictProjection(
            "vote",
            2,
            dict,
            lambda s, e: safe(s, e) if e.revision == 1 else {"z": 0, "a": 1},
        )
        for rebuild in (True, False):
            with self.assertRaisesRegex(ValueError, "revision 2"):
                bad.run(
                    self.store, "1", "s", snapshots=self.cache, batch=1, rebuild=rebuild
                )
            self.assertEqual(self.cache.load(new.key("1", "s")), prefix)
        resumed = new.run(self.store, "1", "s", snapshots=self.cache)
        self.assertEqual(resumed.state, EXPECTED)
        self.assertEqual(new.run(self.store, "1", "s", batch=2), resumed)
        self.assertEqual(self.cache.load(old.key("1", "s")), original)

    def test_validate_at_head(self) -> None:
        projection = p.StrictProjection("x", 3, dict, safe)
        key = projection.key("1", "s")
        valid = projection.run(self.store, "1", "s")
        bad = p.Snapshot(1, valid.anchor, '{"z":0,"a":1}')
        self.cache.replace(key, None, bad)
        with self.assertRaisesRegex(ValueError, "revision 1 .*sort"):
            projection.run(self.store, "1", "s", snapshots=self.cache)
        self.assertEqual(self.cache.load(key), bad)
        self.assertEqual(
            projection.run(self.store, "1", "s", snapshots=self.cache, rebuild=True),
            valid,
        )
