# Deliver one event at a time with prefetch

A repair service accepts a single job per request. One malformed job should
not cause successful requests for other jobs to be retried. Prefetch lets a
worker lease several independent heads in one call and invoke your existing
single-event sender for each. It acknowledges the successful group together.

| Receiver | Start with | Failure and retry scope |
| --- | --- | --- |
| Slow, unpredictable, or one busy stream | `store.work(send=send)` | One claim and acknowledgement per callback |
| Fast, independent and idempotent requests | `store.work(send=send, prefetch=8)` | Each ordinary exception affects one event. Successful callbacks share an acknowledgement |
| Bulk endpoint with a single success response | [work_batch](batches.md) | A raised exception retries the whole owned group |
| Archive | [archive worker](archive.md) | One version-specific receipt per event |

## Try a failed inspection

Install `python -m pip install '.[django]'` from the checkout. Run this
script in a fresh interpreter. No provider account or running database is
required.

```python
from django.conf import settings
settings.configure(
    INSTALLED_APPS=["ledgerroom.django"],
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
    USE_TZ=True,
)
import django
django.setup()
from django.core.management import call_command
from ledgerroom import Event
from ledgerroom.django.delivery import RetryPolicy, metrics
from ledgerroom.django.store import DjangoStore

call_command("migrate", verbosity=0)
store = DjangoStore()
store.append_many(
    Event("depot", f"lift/{i}", 1, str(i), "inspected.v1", "{}")
    for i in range(3)
)
receipts = set()

def send(event):
    if event.stream == "lift/1":
        raise ValueError("Receiver rejected this inspection")
    receipts.add((event.tenant, event.event_id))

report = store.work(send=send, prefetch=3, policy=RetryPolicy(attempts=1))
assert report == {"delivered": 2, "dead": 1, "retried": 0, "lost": 0}
assert receipts == {("depot", "0"), ("depot", "2")}
assert metrics()["dead"] == 1
print("Two accepted, one parked")
```

Investigate the rejected event before [redriving it](workers.md#monitor-and-redrive).
A real receiver needs durable deduplication by tenant and event ID. The set
above lives only for the exercise.

## Size the lease

Assume a 30-second lease, a five-second margin for database and scheduling
delays and an enforced three-second total deadline per callback. Start at
eight heads because eight times three plus five is 29 seconds. A timeout
that only covers the connection is insufficient. Include internal retries.

Use a small value first, then compare oldest ready age, throughput, expired
leases and receiver errors. One stream contributes at most one head.
`limit` caps total attempts, including newly exhausted rows. Prefetch bounds
the number held together, from 1 to 128. It does not bound bytes, introduce
parallel callbacks, renew leases or interrupt a running callback.

```sh
python manage.py ledger_outbox work --prefetch 8 --limit 32
python manage.py ledger_diagnose
python manage.py ledger_outbox work --prefetch 8 --loop --adaptive
```

Use `LEDGERROOM_SEND`. In dual mode supply `--destination send`. Omit
`--prefetch` to return to strict mode. Do not combine it with `--batch-size`.

## Failure boundaries

- An ordinary exception uses that item's attempt budget. Processing continues
  with other heads. Raise on failure. A normal return, even False, means success.
- A shared outage pauses the destination. The current and remaining owned
  claims are refunded. Successful earlier callbacks can be acknowledged.
- A graceful stop or elapsed group deadline refunds unstarted owned claims.
  A callback already running may finish after expiry. Lease checks protect
  acknowledgement. They cannot prevent duplicate receiver effects.
- A process kill before acknowledgement can replay successful callbacks.
  The initial claim charged attempts to every reserved row, including unsent
  ones. A hard crash can therefore exhaust an unsent row's budget. Use
  strict delivery if this window is unacceptable.
- Resolve tenant credentials separately for each callback. One group can
  span tenants. Never hold a database transaction across remote I/O.
