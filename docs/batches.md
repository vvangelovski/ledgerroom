# Recover a partially delivered batch

A purchase and a repair request are ready. The receiver accepts the first
item and rejects the second. This exercise makes both jobs eligible for
a deliberate retry and proves that only two receiver effects survive.

Choose `work_batch` when the destination can safely accept the same items
again. Choose [work](workers.md) when a failure needs to affect only one
event. Archive delivery always uses the single-event interface.

## Run the drill

Install `python -m pip install '.[django]'` from the checkout. Save this
block in a fresh file and run it once. SQLite and the receiver both live
only for this process. The attempt budget of one makes the failure visible
immediately.

```python
import django
from django.conf import settings

settings.configure(
    SECRET_KEY="demo", INSTALLED_APPS=["ledgerroom.django"], USE_TZ=True,
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
)
django.setup()

from django.core.management import call_command
from ledgerroom import Event
from ledgerroom.django.store import DjangoStore
from ledgerroom.django.delivery import RetryPolicy, metrics, redrive
import io
import json

call_command("migrate", verbosity=0)
store = DjangoStore()
for stream in ("purchase/7", "repair/8"):
    store.append(Event.from_payload(
        tenant="north", stream=stream, revision=1, event_id=stream + "/1",
        kind="requested.v1", payload={"priority": "normal"},
    ))

effects = {}
def accept(event):
    key = (event.tenant, event.event_id)
    assert effects.setdefault(key, event.body) == event.body

def interrupted(events):
    accept(events[0])
    raise ValueError("Second item was rejected")

failed = store.work_batch(send=interrupted, size=2, policy=RetryPolicy(attempts=1))
assert failed["dead"] == 2 and len(effects) == 1
out = io.StringIO()
call_command("ledger_outbox", "dead", stdout=out)
records = [json.loads(line)["record"] for line in out.getvalue().splitlines()]
assert len(records) == 2
for record in records:
    assert redrive(record)

def recovered(events):
    for event in events:
        accept(event)

assert store.work_batch(send=recovered, size=2)["delivered"] == 2
assert metrics()["total"] == 0
assert len(effects) == 2
print("2 receiver effects, queue empty")
```

Expected output is `2 receiver effects, queue empty`. The dictionary is
a test double. In production, commit each effect and its unique receiver
key in one durable operation. Inspect remote receipts before redriving.
When only one event is malformed, retry the corrected handler with
`size=1` to avoid repeatedly parking healthy neighbors.

## Callback contract

| Option | Meaning |
| --- | --- |
| `send` | Synchronous callable receiving a nonempty tuple, even for one event |
| `size=16` | At most 1–128 events per call. One head per tenant and stream |
| `limit=100` | Maximum jobs claimed or exhausted per invocation, across callbacks |
| `policy` | RetryPolicy. Size the lease for the entire callback including remote waits |
| `stopped` | Checked between claims. It cannot interrupt an in-flight request |

A tuple can span tenants. Group by authorized destination before using a
tenant-specific credential. Never forward a mixed tuple to one tenant.
Set a conservative size for large payloads. A count limit does not bound bytes.

Returning normally acknowledges all still-owned jobs. Returning False also
counts as success. Raise on any incomplete bulk response. An ordinary
exception retries or parks each owned item according to its own attempt
count. A shared outage pauses the destination and refunds the owned attempts.
A lost lease increments `lost`. A hard crash leaves claims for expiry.

## Run a supervised sender

Set `LEDGERROOM_SEND_BATCH` to your importable tuple callback, for example
`"orders.delivery.send_batch"`. The existing single-event setting is separate.
Run a small batch first and check the counters.

```sh
python manage.py ledger_outbox work --batch-size 8 --limit 32
python manage.py ledger_outbox stats
python manage.py ledger_outbox work --batch-size 8 --loop
```

In dual mode add `--destination send` to each command. Use a separate
archive process. See [redrive and pause handling](workers.md#monitor-and-redrive).
