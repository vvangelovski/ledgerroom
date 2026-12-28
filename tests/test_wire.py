from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
from ledgerroom import wire
from .test_core import entry


class Wire(TestCase):
    def test_v1(self):
        raw = Path(__file__).with_name("golden").joinpath("event.json").read_bytes()
        self.assertEqual(wire.envelope(entry()), raw)
        self.assertEqual(wire.decode(raw), entry())
        with self.assertRaises(ValueError):
            wire.decode(raw.replace(b'"schema":1', b'"schema":2'))
        with (
            patch.object(wire, "MAX_EVENT", len(raw) - 1),
            self.assertRaises(ValueError),
        ):
            entry()
