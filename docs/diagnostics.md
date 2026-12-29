# Diagnose a slow queue

Run `python manage.py ledger_diagnose --database default` with a read-only
account. The command prints database-wide JSON without event bodies.
Use [ledger_health](operations.md) for an incident exit status.
Diagnostics collect evidence and suggestions. No index, setting or queue
row is changed. Exact counts and ready-head checks can be expensive on a
large database. Run on demand, with appropriate database statement limits.

## Inspect a local incident

After `python -m pip install '.[django]'`, run this in a fresh interpreter.

```python
import io
import json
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
from ledgerroom.django.store import DjangoStore
from ledgerroom.django.delivery import RetryPolicy

call_command("migrate", verbosity=0)
store = DjangoStore()
store.append(Event("example", "job", 1, "e1", "reported", "{}"))

def reject(event):
    raise ValueError("Invalid receiver data")

store.work(send=reject, policy=RetryPolicy(attempts=1))
out = io.StringIO()
call_command("ledger_diagnose", stdout=out)
report = json.loads(out.getvalue())
assert report["version"] == 1 and report["events"] == 1
assert report["queues"]["combined"]["dead"] == 1
assert report["postgresql"] == {}
assert report["recommendations"]
print(report["recommendations"][0])
```

| Observation | Question to answer next |
| --- | --- |
| Dead rows and newer queued events | Which head is blocking each stream? Check the original failure before redrive |
| Expired leases | Is the receiver slower than the lease budget? Check worker exits and reduce prefetch |
| Paused destination | Is the receiver reachable and authorized? Allow the next probe before adding workers |
| Increasing pending count | Is the sustained receiver rate below arrivals? [Calculate a recovery budget](performance.md) |
| Many dead tuples | Has vacuum kept up with queue churn? Compare two samples before changing settings |

PostgreSQL adds per-table total bytes, index bytes, estimated live and dead
tuples, updates, HOT updates and last automatic vacuum and analysis times.
Index bytes are included in total bytes. A null time may mean no recorded
activity. Counters can reset. SQLite and MySQL return an empty PostgreSQL
section. Counts are taken across several statements and may change while
the command runs. Queue rows have no enqueue timestamp, so an exact oldest
job age requires an application timestamp or external monitoring.
