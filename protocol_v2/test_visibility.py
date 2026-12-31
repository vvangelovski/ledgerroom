import sys
from unittest.mock import patch
import copy
from dataclasses import replace
import importlib
import json
from pathlib import Path
import unittest

from visibility import corpus, export, observe, record, target
from verify import check
from replay import LOCAL, audit


class Visibility(unittest.TestCase):
    def test_replay(self) -> None:
        normalized, count = audit(LOCAL)
        self.assertEqual(len(json.loads(normalized)), 10)
        self.assertEqual(count, 403)

    def test_isolated_cases(self) -> None:
        for i, row in enumerate(corpus()):
            for j in range(len(row["history"])):
                cases = corpus()
                original = copy.deepcopy(cases)
                cases[i]["history"][j]["receipt"]["tenant"] = "forged"
                self.assertEqual(
                    [a["case"] for a, b in zip(cases, original, strict=True) if a != b],
                    [row["case"]],
                )

    def test_export(self) -> None:
        data = Path(__file__).with_name("export.json").read_bytes()
        self.assertEqual(export(), data)
        check(data)
        rows = json.loads(data)
        check(json.dumps(rows[::-1]).encode())
        for i, row in enumerate(rows):
            self.assertEqual(
                observe(row["receipt"], row["history"], row["tip"], row["artifact"]),
                (row["historical"], row["current"]),
            )
            for altered in (rows[:i] + rows[i + 1 :], rows + [row]):
                with self.assertRaises(ValueError):
                    check(json.dumps(altered).encode())
            mutations: dict[str, object] = {
                "extra": None,
                "receipt": {},
                "history": None,
                "tip": True,
                "artifact": "fake",
                "historical": not row["historical"],
                "current": "active" if row["current"] != "active" else "unknown",
            }
            for key, bad in mutations.items():
                mutated = copy.deepcopy(rows)
                mutated[i][key] = bad
                with self.assertRaises(ValueError):
                    check(json.dumps(mutated).encode())
        for raw in (
            data.ljust(65536),
            data + b"[]",
            data.replace(b'"revision": 1', b'"revision": true', 1),
            data.replace(b'"seq": 1', b'"seq": 1.0', 1),
            data.replace(b'"seq": 1', b'"seq": 1,"\\u0073eq":1', 1),
            data.replace(b'"tip": 1', b'"tip": NaN', 1),
            data[:-9],
            b"\xff",
            b"[" * 1400 + b"]" * 1400,
        ):
            with self.assertRaises(ValueError):
                check(raw)

    def test_omitted_reversal(self) -> None:
        rows = json.loads(export())
        rows[1].update(history=[record(1)], current="unknown")
        with self.assertRaises(ValueError):
            check(json.dumps(rows).encode())
        rows[1].update(tip=1, current="active")
        with self.assertRaises(ValueError):
            check(json.dumps(rows).encode())
        rows[1] = rows[0]
        with self.assertRaises(ValueError):
            check(json.dumps(rows).encode())

    def test_spoof_and_order(self) -> None:
        a, b = record(1), record(2)
        for key, value in (
            ("revision", True),
            ("op", "x"),
            ("tenant", "west"),
            ("pin", "beta"),
        ):
            fake = dict(target(), **{key: value})
            self.assertEqual(
                observe(target(), [dict(a, receipt=fake)], 1, "alpha"),
                (False, "conflict"),
            )
            self.assertEqual(
                observe(target(), [a, dict(b, receipt=fake)], 2, "alpha"),
                (True, "conflict"),
            )
        for history in (
            [a, a],
            [a, b, a],
            [a, b, b],
            [a, dict(b, seq=True)],
            [a, dict(b, kind="settle")],
        ):
            self.assertEqual(
                observe(target(), history, len(history), "alpha"), (True, "conflict")
            )
        self.assertEqual(observe(target(), [b, a], 2, "alpha"), (False, "conflict"))
        for tip in (None, 3):
            self.assertEqual(observe(target(), [a, b], tip, "alpha"), (True, "unknown"))
        for invalid in (True, 0, 1.0):
            self.assertEqual(
                observe(target(), [a], invalid, "alpha"), (True, "conflict")
            )

    def test_same_height_fork(self) -> None:
        # External witness stores the exact authenticated history here.
        genuine = [record(1), record(2)]
        fork = [record(1), dict(record(2), receipt=dict(target(), op="other"))]
        self.assertEqual(len(fork), len(genuine))
        self.assertNotEqual(fork, genuine)
        # A forged matching branch can fool projection if the trusted history
        # was actually the other branch. Require exact external commitment.
        trusted = json.dumps(fork, sort_keys=True)
        self.assertEqual(
            observe(target(), genuine, len(fork), "alpha"), (True, "reversed")
        )
        self.assertNotEqual(json.dumps(genuine, sort_keys=True), trusted)
        self.assertEqual(
            observe(target(), fork, len(fork), "alpha"), (True, "conflict")
        )

    def test_local_memory(self) -> None:
        source = Path(__file__).resolve().parents[1] / "ledgerroom/__init__.py"
        if not source.is_file():
            self.skipTest("optional local Ledgerroom checkout absent")
        with patch.object(sys, "path", [str(source.parents[1]), *sys.path]):
            lr = importlib.import_module("ledgerroom")
        assert lr.__file__ is not None
        self.assertEqual(Path(lr.__file__).resolve(), source)
        db = lr.MemoryStore()
        events = [
            lr.Event(
                "east", "r1", n, f"r1/{n}", record(n)["kind"], json.dumps(target())
            )
            for n in (1, 2)
        ]
        for e in events + events[::-1]:
            self.assertEqual(db.append(e), e)
        with self.assertRaises(lr.Collision):
            db.append(replace(events[1], body="{}"))
        history = [
            dict(seq=e.revision, kind=e.kind, receipt=json.loads(e.body))
            for e in db.read("east", "r1")
        ]
        self.assertEqual(history, [record(1), record(2)])
        self.assertEqual(observe(target(), history, 2, "alpha"), (True, "reversed"))
