<img src="docs/images/logo.svg" alt="Ledgerroom logo" width="80" height="80">

# Ledgerroom

Keep a history of business events in Python. Replay a stream to rebuild state, or use Django to save events alongside your application data and queue them for delivery.

**Early prototype.** The API may change. Install from this checkout with Python 3.10+.

Keep personal data and secrets out of archives. See the [API](docs/api.md), [security boundaries](SECURITY.md), [changes](CHANGELOG.md) and [local checks](CONTRIBUTING.md) and [operations runbook](docs/operations.md).

## Try a stream

Run `python -m pip install -e .` and try this example.

```python
import json
from ledgerroom import Event, MemoryStore

store = MemoryStore()
received = Event("shop", "stock:42", 1, "delivery-1", "received", '{"delta":10}')
store.append(received)
store.append(received)  # safe retry
store.append(Event("shop", "stock:42", 2, "sale-1", "sold", '{"delta":-3}'))

balance = sum(json.loads(e.body)["delta"] for e in store.read("shop", "stock:42"))
assert balance == 7
```

Revisions start at 1. Submit the next revision you expect. A stale or skipped revision raises `Conflict`. Reusing a tenant's event ID for different content raises `Collision`.

## Try a business operation

[Run the Engineroom stock example](examples/stock/README.md) to see two duplicate requests rejected and seven units of stock reconstructed from two events. Requires Python 3.12+.

[Inspect the same stock history in Backroom](examples/history/README.md). Open a revision to reconstruct the balance and see which archive attempts failed. The example includes disposable Podman tests for PostgreSQL and MySQL.

[Run a database-loss drill](docs/recovery.md). Archive four receipts, remove a disposable database and rebuild both workspaces from linked checkpoints. See the [100,000-event benchmark](docs/recovery.md#reproduce-the-local-benchmark).

[Read old events with new application code](docs/schemas.md). Replay mixed versions without rewriting archived events, and check a candidate reader against existing history before rollout.

## Save events with Django

Install with `python -m pip install -e '.[django]'`, add `"ledgerroom.django"` to `INSTALLED_APPS` and run `python manage.py migrate`.

```python
from django.db import transaction
from ledgerroom import Event
from ledgerroom.django.store import DjangoStore

store = DjangoStore()
with transaction.atomic():
    # Save your business change here on the same database connection.
    store.append(Event("shop", "stock:42", 1, "delivery-1", "received", '{"delta":10}'))
```

The default outbox has one destination. Opt into [independent archive and sender queues](docs/workers.md#independent-archive-and-sender) when you need both.

For concurrent delivery, use [leased workers, retries and dead letters](docs/workers.md). [Verify local event hashes](docs/recovery.md#verify-local-data-against-an-independent-checkpoint) against an independent checkpoint.

Run `store.drain(send)` from a single worker outside transactions. The callback receives one event and should raise on failure. Deduplicate by tenant and event ID. A crash after sending can cause redelivery.

[Optional S3 archive](docs/archive.md) verifies event bytes and retention before saving a version-specific receipt. [Audit and recover receipts](docs/archive.md#audit-and-recover-receipts) with Django management commands. Tested with RustFS in Podman and a stubbed AWS client.

[Design decisions and limits](docs/design.md) · [Roomkit](https://github.com/vvangelovski/django-roomkit)

## Local checks

```sh
python -S -m unittest tests.test_core tests.test_schema
python -m django test --settings=tests.settings
python -m django makemigrations --check --dry-run --settings=tests.settings
```
