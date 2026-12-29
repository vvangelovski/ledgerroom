# Import inspections atomically

A van returns with two inspections for one lift and one for another.
The tablet may upload the same file twice. Keep each inspection's ID stable
across uploads. A conflict in the last row must leave no partial import.

Install `python -m pip install '.[django]'` from the repository root. Run
this example as a fresh Python script. It uses an in-memory SQLite database.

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
from django.db import transaction
from ledgerroom import Conflict, Event
from ledgerroom.django.store import DjangoStore
from ledgerroom.streams import iter_events

call_command("migrate", verbosity=0)
store = DjangoStore()

def inspection(lift, rev, identity):
    return Event.from_payload(
        tenant="depot", stream=lift, revision=rev, event_id=identity,
        kind="inspected.v1", payload={"condition": "good"},
    )

first = inspection("lift-a", 1, "sheet-7/1")
other = inspection("lift-b", 1, "sheet-7/2")
second = inspection("lift-a", 2, "sheet-7/3")
try:
    store.append_many([first, other, inspection("lift-b", 3, "gap")])
except Conflict:
    assert store.read("depot", "lift-a") == ()
    assert store.read("depot", "lift-b") == ()
else:
    raise AssertionError("Gap accepted")

upload = (first, other, second)
assert store.append_many(upload) == upload
assert store.append_many(upload) == upload
assert list(iter_events(store, "depot", "lift-a", batch=1)) == [first, second]

try:
    with transaction.atomic():
        store.append_in_transaction(inspection("lift-b", 2, "temporary"))
        store.append_in_transaction(inspection("lift-b", 4, "gap"))
except Conflict:
    assert store.read("depot", "lift-b") == (other,)
else:
    raise AssertionError("Expected the entire command to roll back")

sent = []
assert store.work_batch(send=sent.extend)["delivered"] == 3
assert set(sent) == set(upload)
print("3 inspections, 3 deliveries, no partial import")
```

## Choose a write method

| Method | When to use it | On failure |
| --- | --- | --- |
| `append(event)` | A single fact, including when the caller catches conflicts inside a transaction | The normal nested savepoint isolates an append conflict |
| `append_in_transaction(event)` | The business command already owns a Django atomic block and must fail as a unit | Catch errors **outside** that block. An exception marks it for rollback |
| `append_many(events, limit=500)` | A bounded group of related facts | The whole group rolls back, including pending work |

Both concrete stores support bulk append. Only Django offers the transaction
method. Use the same database alias for the business change, atomic block
and store. The fast PostgreSQL path requires no per-row save listeners.
Other backends use ordinary appends inside the group transaction.

## Retry and ordering rules

- Supply events in revision order **within each stream**. The returned tuple
  follows input order, including identical repeats. Django orders writes by
  tenant and stream to reduce deadlocks. Cross-stream delivery order is unspecified.
- An identical event can appear twice or already exist. It queues no extra job.
  Reusing an ID with changed data raises `Collision`. A skipped or occupied
  revision raises `Conflict`. Inspect current state before changing the command.
- For PostgreSQL serialization failures or deadlocks, retry the entire business
  transaction with a bounded policy. Never retry an external effect blindly.
- The limit accepts integers from 1 through 1,000. The method consumes at most
  limit plus one input before rejecting overflow. It never splits a group.
  Size large payloads by bytes too. Each separate call can commit independently.
- IDs deduplicate events. Protect other writes with a command key if the client
  can resubmit them. See [partial receiver success](batches.md).
