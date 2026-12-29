import unittest
from dataclasses import replace
from ledgerroom import Event
from ledgerroom.schema import Family, Registry, SchemaError


def validate(body):
    if type(body["units"]) is not int:
        raise ValueError


def rename(body):
    body["units"] = body.pop("qty")
    return body


def stamp(body):
    body["unit"] = "piece"
    return body


class Schemas(unittest.TestCase):
    def setUp(self):
        self.event = Event("shop", "stock", 42, "a", "receipt.v1", '{"qty":3}')
        self.family = Family(
            "receipt.v3", validate, (("receipt.v1", rename), ("receipt.v2", stamp))
        )
        self.registry = Registry(self.family)

    def test_chain_and_original_identity(self):
        old = self.registry.decode(self.event)
        self.assertIs(old.source, self.event)
        self.assertEqual(old.source.body, '{"qty":3}')
        self.assertEqual(old.source.revision, 42)
        self.assertEqual(old.kind, "receipt.v3")
        self.assertEqual(old.payload, {"units": 3, "unit": "piece"})
        old.payload.clear()
        self.assertEqual(self.registry.decode(self.event).payload["units"], 3)

    def test_lazy_mixed_versions(self):
        stream = self.registry.replay(
            iter(
                [
                    replace(self.event, kind="receipt.v2", body='{"units":2}'),
                    replace(
                        self.event, kind="receipt.v3", body='{"units":4,"unit":"box"}'
                    ),
                    replace(self.event, kind="receipt.v4"),
                ]
            )
        )
        self.assertEqual(next(stream).payload["unit"], "piece")
        self.assertEqual(next(stream).payload["unit"], "box")
        with self.assertRaises(SchemaError):
            next(stream)

    def test_duplicate_registration(self):
        with self.assertRaises(ValueError):
            Registry(self.family, Family("receipt.v1", validate))

    def test_bad_payloads(self):
        for body in ['{"qty":true}', '{"private":"secret"}', "null", "[]"]:
            with self.assertRaises(SchemaError) as error:
                self.registry.decode(replace(self.event, body=body))
            self.assertNotIn("secret", str(error.exception))

    def test_non_json_upgrade(self):
        reader = Registry(
            Family(
                "current",
                validate,
                (("receipt.v1", lambda p: dict(units=1, invalid=float("nan"))),),
            )
        )
        with self.assertRaises(SchemaError):
            reader.decode(self.event)


class HistoricalContract(unittest.TestCase):
    def test_corpus(self):
        from ledgerroom.schema import Family, Registry, SchemaError
        from ledgerroom import Event

        registry = Registry(
            Family(
                "v3",
                lambda p: None,
                (
                    ("v1", lambda p: {"count": p["n"]}),
                    ("v2", lambda p: {"quantity": p["count"]}),
                ),
            )
        )
        corpus = [
            (Event("t", "s", i, str(i), f"v{i}", body), "v3", {"quantity": 1})
            for i, body in enumerate(('{"n":1}', '{"count":1}', '{"quantity":1}'), 1)
        ]
        self.assertEqual(registry.check_history(corpus), 3)
        with self.assertRaises(SchemaError):
            registry.check_history(corpus[1:])
        with self.assertRaises(SchemaError):
            registry.check_history(corpus + [(corpus[0][0], "v3", {"quantity": True})])
