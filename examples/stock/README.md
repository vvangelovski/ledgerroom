# Receive stock through Engineroom

A warehouse receives four units, retries twice, then receives three more. Engineroom checks the request. Django saves the inventory change, Ledgerroom event and pending delivery in one transaction. Replay rebuilds the balance from zero.

## Run from the repository root

Use a fresh Python 3.12 environment with Git installed. The example pins Engineroom to [c74b9f5](https://github.com/vvangelovski/engineroom/commit/c74b9f560cca7bb3f9eb00010fb7b47e8a6a0c23). The database is disposable SQLite in memory. No server or AWS account is required.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install '.[django]' 'Django~=5.2.0' -r examples/stock/requirements.txt
python -m examples.stock
python -m django test examples.stock.checks --settings=examples.stock.settings
```

Expected output

```text
Delivery A at revision 0 -> ok, stock 4
Delivery A at revision 0 -> conflict, stock 4
Delivery A at revision 1 -> conflict, stock 4
Delivery B at revision 1 -> ok, stock 7
Replayed 2 events, stock 7
Delivered delivery:A
Delivered delivery:B
```

## Why the two conflicts matter

1. Engineroom sees an outdated revision and stops the first retry before the handler runs.
2. The second retry uses the current revision. The service attempts a conditional stock update. Ledgerroom rejects the reused event ID with a different revision. The exception leaves the atomic block, undoing the stock update before Engineroom returns a conflict.

A conflict does not prove a prior request succeeded. Reconcile against the recorded delivery before deciding whether to retry. Keep its ID stable.

## Adapt the example

- [operations.py](operations.py) owns the transaction. Keep all writes on the same database alias. Recheck authorization at write time. A trusted application must authenticate the actor and workspace.
- One delivery ID represents one stock receipt per workspace. For multi-line deliveries, include a stable line identifier. Use a fresh correlation ID per request.
- The example starts at zero and emits exactly one event per revision. Existing stock requires an opening event. Replay expects one complete ordered stream.
- New events carry units and receiver key. [The reader](schemas.py) also accepts the original quantity field in v1 receipts. Review retention and access before storing identifiers. The demo prints deliveries. A real consumer must tolerate duplicate delivery.
- [checks.py](checks.py) covers replay, retries, invalid or unauthorized input, assignment changes, workspace isolation, outbox failure and outer rollback. These are sequential SQLite tests. Concurrent writers on a server database remain unverified.
