"""Compare supported Python call shapes, ignoring implementation annotations."""

import importlib
import inspect
import json
import sys
from pathlib import Path
from difflib import unified_diff

import django
from django.conf import settings

settings.configure(INSTALLED_APPS=["ledgerroom.django"])
django.setup()

SURFACE = {
    "ledgerroom": "Event Event.from_payload Capabilities MemoryStore MemoryStore.read MemoryStore.append MemoryStore.append_many Store.read Store.append",
    "ledgerroom.schema": "Family Decoded Registry Registry.decode Registry.replay Registry.check_history",
    "ledgerroom.streams": "Page read_page iter_events",
    "ledgerroom.projections": "Projection Projection.run Projection.key Snapshot MemorySnapshots",
    "ledgerroom.django.store": "DjangoStore DjangoStore.read DjangoStore.append DjangoStore.append_many DjangoStore.append_in_transaction DjangoStore.work DjangoStore.work_batch DjangoStore.archive DjangoStore.drain",
    "ledgerroom.django.projections": "DjangoSnapshots inspect_projection resume_rebuild",
    "ledgerroom.django.delivery": "RetryPolicy metrics redrive",
    "ledgerroom.django.recovery": "checkpoint restore verify_local",
    "ledgerroom.s3": "S3Archive Receipt S3Archive.store S3Archive.verify S3Archive.inspect",
}


def contract():
    result = {}
    for module, names in SURFACE.items():
        for name in names.split():
            obj = importlib.import_module(module)
            for part in name.split("."):
                obj = getattr(obj, part)
            signature = inspect.signature(obj)
            parameters = [
                p.replace(annotation=inspect.Parameter.empty)
                for p in signature.parameters.values()
            ]
            result[f"{module}.{name}"] = str(
                signature.replace(
                    parameters=parameters, return_annotation=inspect.Signature.empty
                )
            )
    for module, names in {
        "ledgerroom": "Conflict Collision",
        "ledgerroom.schema": "SchemaError",
        "ledgerroom.projections": "StaleSnapshot",
        "ledgerroom.django.delivery": "DestinationUnavailable",
        "ledgerroom.s3": "Unverified",
    }.items():
        for name in names.split():
            assert issubclass(getattr(importlib.import_module(module), name), Exception)
            result[f"{module}.{name}"] = "exception"
    for module, name in [
        ("ledgerroom", "Event.payload"),
        ("ledgerroom.streams", "Page.more"),
        ("ledgerroom.projections", "Snapshot.state"),
        ("ledgerroom.schema", "Registry.kinds"),
    ]:
        cls, prop = name.split(".")
        assert isinstance(
            getattr(getattr(importlib.import_module(module), cls), prop), property
        )
        result[f"{module}.{name}"] = "property"
    return json.dumps(result, indent=2, sort_keys=True) + "\n"


actual = contract()
if sys.argv[1] == "--show":
    print(actual, end="")
else:
    expected = Path(sys.argv[1]).read_text()
    if actual != expected:
        print("".join(unified_diff(expected.splitlines(True), actual.splitlines(True))))
        raise SystemExit("Review API changes before replacing the contract")
    print("Installed API matches contract")
