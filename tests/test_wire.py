import json
from ledgerroom import Event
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

    def test_escaped_size_boundary(self):
        identifier = "🚲" * 128
        e = Event(
            identifier,
            identifier,
            2**63 - 1,
            identifier,
            identifier,
            json.dumps('"' * 10000),
        )
        size = len(wire.envelope(e))
        with patch.object(wire, "MAX_EVENT", size):
            self.assertEqual(wire.decode(wire.envelope(e)), e)
        with patch.object(wire, "MAX_EVENT", size - 1), self.assertRaises(ValueError):
            wire.decode(wire.envelope(e))

    def test_small_event_avoids_second_encoding(self):
        with patch.object(wire, "envelope", side_effect=AssertionError):
            entry()
