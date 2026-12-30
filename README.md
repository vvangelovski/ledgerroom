<img src="docs/images/logo.svg" alt="Ledgerroom logo" width="80" height="80">

# Ledgerroom

Record business events alongside Django writes, replay them in order and
deliver them after commit. The Python core also runs without Django.

[**0.1.0b4 · public beta**](https://pypi.org/project/ledgerroom/0.1.0b4/) · Python 3.12+ · [Documentation](docs/README.md) · [Upgrade guide](docs/release.md)

Choose Ledgerroom when you can name the business action and need to
recover it later. For example, record who requested a repair and which
inspection it followed. For automatic snapshots of every database update,
consider [trigger-based history](https://django-pghistory.readthedocs.io/).

## Try a stream

Run `python -m pip install ledgerroom==0.1.0b4` in a fresh virtual environment.
This example receives ten items, retries the same delivery and sells three.

```python
from ledgerroom import Event, MemoryStore

store = MemoryStore()
def movement(revision, event_id, delta):
    return Event.from_payload(
        tenant="shop", stream="stock:42", revision=revision,
        event_id=event_id, kind="stock.moved.v1", payload={"delta": delta},
    )

delivery = movement(1, "delivery-1", 10)
store.append(delivery)
store.append(delivery)
store.append(movement(2, "sale-1", -3))
history = store.read("shop", "stock:42")
balance = sum(event.payload["delta"] for event in history)
assert len(history) == 2 and balance == 7
print(balance)
```

Expected output is `7`. An identical event retry is safe. Reusing the
tenant's event ID with different content raises `Collision`. A missing or
stale revision with a fresh ID raises `Conflict`. Re-read the stream before
deciding whether to retry a business command.

**Next step** — [Run a Django rollback and delivery in SQLite](docs/first-delivery.md)
or [recover from a partial batch delivery](docs/batches.md).
Keep secrets and personal data out of retained events. Storage policy
determines whether an administrator can remove an archived version.

| I want to… | Start here |
| --- | --- |
| Deliver individual events efficiently | [Prefetch and lease sizing](docs/prefetch.md) |
| Investigate a slow queue | [Read-only diagnostics](docs/diagnostics.md) |
| Import a file atomically or retry a command | [Inspection import](docs/imports.md) |
| Size a queue or migrate from a history package | [Capacity](docs/performance.md) and [migration](docs/migration.md) |
| Read long streams, resume rebuilds or check queue health | [Operations walkthrough](docs/streams.md) |
| Try an event stream without dependencies | [In-memory example](#try-a-stream) |
| Add history to an existing Django write | [Standalone lending example](docs/adoption.md) |
| Inspect, verify or rebuild a projection | [Projections and snapshots](docs/projections.md) |
| Verify a Django commit, rollback and delivery | [Runnable SQLite walkthrough](docs/first-delivery.md) |
| Handle retries or a destination outage | [Workers](docs/workers.md) and [operations](docs/operations.md) |
| Retain and restore history | [Archive setup](docs/archive.md) and [recovery](docs/recovery.md) |
| Upgrade an existing installation | [Changes](CHANGELOG.md), [schema evolution](docs/schemas.md) and [upgrade procedure](docs/operations.md#upgrade-and-mode-changes) |

[API reference](docs/api.md) · [Security boundaries](SECURITY.md) · [Contributing](CONTRIBUTING.md)

## Try a business operation

[Run the Engineroom stock example](examples/stock/README.md) to see two duplicate requests rejected and seven units of stock reconstructed from two events. Requires Python 3.12+.

[Inspect the same stock history in Backroom](examples/history/README.md). Open a revision to reconstruct the balance and see which archive attempts failed. The example includes disposable Podman tests for PostgreSQL and MySQL.

[Run a database-loss drill](docs/recovery.md). Archive four receipts, remove a disposable database and rebuild both workspaces from linked checkpoints. See the [100,000-event benchmark](docs/recovery.md#reproduce-the-local-benchmark).

[Read old events with new application code](docs/schemas.md). Replay mixed versions without rewriting archived events, and check a candidate reader against existing history before rollout.

## Save events with Django

Install with `python -m pip install 'ledgerroom[django]==0.1.0b4'`, add `"ledgerroom.django"` to `INSTALLED_APPS` and run `python manage.py migrate`.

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

[Optional S3 archive](docs/archive.md) verifies event bytes and retention before saving a version-specific receipt. [Audit and recover receipts](docs/archive.md#audit-and-recover-receipts) with Django management commands. Tested with RustFS in Podman and simulated S3. The archived 0.1.0b3 [live AWS S3 sandbox check](docs/aws-sandbox.md) verified a synthetic write, retry and version-specific read.

[Design decisions and limits](docs/design.md) · [Roomkit](https://github.com/vvangelovski/django-roomkit)

## Local checks

```sh
python -S -m unittest tests.test_core tests.test_schema tests.test_wire
python -m django test tests --settings=tests.settings
python -m django makemigrations --check --dry-run --settings=tests.settings
```
