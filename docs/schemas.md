# Read old events with new application code

A receipt used to store `quantity`. It now stores `units`. Both represent the same number of items. The application knows that the rename is safe, so it supplies the conversion.

An event kind identifies a payload format. The stream revision identifies the event's position. The Engineroom operation version controls the command input. These can change independently. The [stock example](../examples/stock/operations.py) still accepts a version 1 command with a quantity field and writes a `stock.received.v2` event.

## Declare readers

```python
from ledgerroom import Event
from ledgerroom.schema import Family, Registry

def rename(data):
    if set(data) != {"quantity", "receiver"}:
        raise ValueError
    return {"units": data["quantity"], "receiver": data["receiver"]}

def validate(data):
    if type(data["units"]) is not int or data["units"] <= 0:
        raise ValueError
    if not isinstance(data["receiver"], str):
        raise ValueError

receipts = Registry(Family(
    current="stock.received.v2",
    validate=validate,
    history=(("stock.received.v1", rename),),
))

event = Event("north", "stock:1", 42, "delivery:A", "stock.received.v1",
              '{"quantity":4,"receiver":"alice"}')
view = receipts.decode(event)
assert view.kind == "stock.received.v2"
assert view.payload["units"] == 4
assert view.source is event
assert event.kind == "stock.received.v1" and event.revision == 42
```

List historical kinds oldest first. Each function receives a decoded JSON object and returns the next shape. For v3, retain the v1 conversion, append a v2-to-v3 step and supply the v3 validator. The validator returns None on success and raises on failure. Kind strings match exactly. Duplicate names fail at registration. Unknown kinds, invalid data and conversion errors raise SchemaError. Keep a fixture for every supported version.

Use `receipts.replay(events)` to iterate lazily over decoded views. The library preserves the source event, including its original JSON string. Changes to a view's payload do not update the source. Keep conversion functions deterministic and free of database reads, time, randomness and external calls. If historical data cannot establish a new fact, model it as unknown or record a separate correction.

## Deploy readers before writers

1. Register all event families handled by the application. Deploy readers and workers that understand old and new formats. Keep writers on the previous format during rollout. The stock example uses `STOCK_WRITE_V1 = True` for this phase.
2. Set `LEDGERROOM_SCHEMAS = "examples.stock.schemas.receipts"` in the example or point to your own Registry instance. Run `python manage.py ledger_schemas --database default` against a representative copy or a quiesced ledger. The command reads all tenants in batches, prints incompatible record IDs and totals, and exits nonzero on incompatibility. It runs application conversion code. Keep readers side-effect free.
3. Validate new events with `registry.decode(event)` before appending. Enable new writers. The generic store remains schema-independent. Existing senders and archive workers still receive the original event. Decode at each consumer that wants the current shape.
4. Repeat the scan after rollout. Keep a rollback build capable of reading all emitted versions. Retrying an existing event ID requires the original kind and body. A converted view is never a replacement for an original event.

The scan checks decodability only. Checkpoint verification protects the original bytes against a trusted reference. Neither check proves a business conversion is correct. Test expected balances and other domain invariants independently.

## Exercise recovery

Follow the [database-loss drill](recovery.md). Each workspace writes one v1 and one v2 receipt. A new process restores all four original events and reconstructs balances using the current reader. It verifies original version counts, hashes and receipts. A projection that raises during restore rolls back the import. A raw restore without a projection preserves even unknown event kinds.

## Upgrading historical checks

The final validated payload and the expected payload in each history
fixture must round-trip through JSON. An integer object key can otherwise
match a string key in a fixture even though a string lookup fails at
runtime. A tuple can likewise match a list. These conversions now raise
SchemaError. Invalid mixed keys in a fixture also raise SchemaError.

Before deploying, run check_history with every supported source kind.
Use string keys and lists throughout upgraded objects and fixtures. Resolve
colliding keys explicitly in the application. Keep original event bytes,
IDs and schema 1 unchanged. No database migration is needed. If correcting
a conversion changes business meaning, version the affected projection
and rebuild it from verified source events.
