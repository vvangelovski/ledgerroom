"""Golden payloads must agree with the decoded Python shape."""

import unittest
from importlib import import_module
from typing import Any

lr: Any = import_module("ledgerroom")
schema: Any = import_module("ledgerroom.schema")


class Shapes(unittest.TestCase):
    def setUp(self) -> None:
        self.old = lr.Event("t", "s", 1, "a", "old", "{}")
        self.new = lr.Event("t", "s", 2, "b", "new", "{}")

    def reader(self, value: object) -> Any:
        def upgrade(_: object) -> dict[str, object]:
            return {"groups": [value]}

        return schema.Registry(
            schema.Family("new", lambda p: None, (("old", upgrade),))
        )

    def corpus(self, value: object) -> list[tuple[Any, str, dict[str, object]]]:
        return [(self.old, "new", {"groups": [value]}), (self.new, "new", {})]

    def test_lossy_shapes(self) -> None:
        for bad, good in [({1: "A"}, {"1": "A"}), (("A",), ["A"])]:
            with self.subTest(bad=bad):
                registry = self.reader(good)
                self.assertEqual(registry.check_history(self.corpus(good)), 2)
                with self.assertRaises(schema.SchemaError):
                    self.reader(bad).check_history(self.corpus(good))
            with self.subTest(expected=bad), self.assertRaises(schema.SchemaError):
                self.reader(good).check_history(self.corpus(bad))
            with self.subTest(decoded=bad), self.assertRaises(schema.SchemaError):
                self.reader(bad).decode(self.old)

    def test_invalid_goldens(self) -> None:
        for bad in [{1: "A", "B": "C"}, float("inf"), object()]:
            with self.subTest(bad=bad), self.assertRaises(schema.SchemaError):
                self.reader({}).check_history(self.corpus(bad))
        with self.assertRaises(schema.SchemaError):
            self.reader({1: "A", "B": "C"}).check_history(self.corpus({}))

    def test_json_controls(self) -> None:
        valid = {"B": [None, True, 1, 1.0], "1": "A"}
        registry = self.reader(valid)
        self.assertEqual(
            registry.check_history(self.corpus(dict(reversed(valid.items())))), 2
        )
        with self.assertRaises(schema.SchemaError):
            registry.check_history(self.corpus({"1": "A", "B": [None, 1, True, 1]}))
