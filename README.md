<img src="docs/images/logo.svg" alt="Ledgerroom logo" width="80" height="80">

# Ledgerroom

Keep a history of business events in Python. Replay a stream to rebuild state, or use Django to save events alongside your application data and queue them for delivery.

**0.1.0b2.dev0 · development build.** The [beta rehearsal](docs/release.md) checks upgrades and rollback. See the [Event fields and API baseline](docs/api.md#event-fields). Install from this checkout with Python 3.10+.

Keep personal data and secrets out of archives. The store checks revisions and event identities. Enforced retention depends on the storage backend and its configuration.

| I want to… | Start here |
| --- | --- |
| Read long streams, resume rebuilds or check queue health | [Operations walkthrough](docs/streams.md) |
| Try an event stream without dependencies | [In-memory example](#try-a-stream) |
| Add history to an existing Django write | [Standalone lending example](docs/adoption.md) |
| Inspect, verify or rebuild a projection | [Projections and snapshots](docs/projections.md) |
| Verify a Django commit, rollback and delivery | [Runnable SQLite walkthrough](docs/first-delivery.md) |
| Handle retries or a destination outage | [Workers](docs/workers.md) and [operations](docs/operations.md) |
| Retain and restore history | [Archive setup](docs/archive.md) and [recovery](docs/recovery.md) |
| Upgrade an existing installation | [Changes](CHANGELOG.md), [schema evolution](docs/schemas.md) and [upgrade procedure](docs/operations.md#upgrade-and-mode-changes) |

[API reference](docs/api.md) · [Security boundaries](SECURITY.md) · [Contributing](CONTRIBUTING.md)

## Try a stream

Run `python -m pip install .` and try this example.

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

[Rehearse PostgreSQL to MySQL recovery](docs/recovery.md#postgresql-to-mysql-recovery-drill) through RustFS, including a missing object and a killed restore worker.

## Try a business operation

[Run the Engineroom stock example](examples/stock/README.md) to see two duplicate requests rejected and seven units of stock reconstructed from two events. Requires Python 3.12+.

[Inspect the same stock history in Backroom](examples/history/README.md). Open a revision to reconstruct the balance and see which archive attempts failed. The example includes disposable Podman tests for PostgreSQL and MySQL.

[Run a database-loss drill](docs/recovery.md). Archive four receipts, remove a disposable database and rebuild both workspaces from linked checkpoints. See the [100,000-event benchmark](docs/recovery.md#reproduce-the-local-benchmark).

[Read old events with new application code](docs/schemas.md). Replay mixed versions without rewriting archived events, and check a candidate reader against existing history before rollout.

## Save events with Django

Install with `python -m pip install '.[django]'`, add `"ledgerroom.django"` to `INSTALLED_APPS` and run `python manage.py migrate`.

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

Start with `store.work(send=send)` for a scheduled worker. It leases jobs,
schedules retries and returns counters. Check the counters for failures.
[Run a complete example](docs/first-delivery.md).

Use `store.drain(send)` for a single fail-fast script. It returns a count
and propagates a callback exception. Keep it separate from scheduled workers.

Run either outside transactions. Raise on delivery failure and deduplicate
by tenant and event ID at the receiver. A crash after sending can cause
redelivery. See [worker policies](docs/workers.md) and
[verification against independent checkpoints](docs/recovery.md#verify-local-data-against-an-independent-checkpoint).

[Optional S3 archive](docs/archive.md) verifies event bytes and retention before saving a version-specific receipt. [Audit and recover receipts](docs/archive.md#audit-and-recover-receipts) with Django management commands. Tested with RustFS in Podman and simulated S3. The archived 0.1.0b1 [live AWS S3 sandbox check](docs/aws-sandbox.md) verified a synthetic write, retry and version-specific read.

[Design decisions and limits](docs/design.md) · [Roomkit](https://github.com/vvangelovski/django-roomkit)

## Local checks

```sh
python -S -m unittest tests.test_core tests.test_schema tests.test_wire
python -m django test tests --settings=tests.settings
python -m django makemigrations --check --dry-run --settings=tests.settings
```
