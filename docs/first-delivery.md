# From a Django transaction to one delivery

This example uses a disposable SQLite database in memory. It needs no Django project, broker or external service. Run it from a Ledgerroom checkout with Python 3.12 in a fresh virtual environment.

```sh
python -m pip install -e '.[django]'
```

Paste the following block into a file and run it with Python. Use one process for the entire example because SQLite discards this database at exit.

```python
import django
from django.conf import settings

settings.configure(
    SECRET_KEY="local-example-only",
    INSTALLED_APPS=["ledgerroom.django"],
    DATABASES={"default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }},
    USE_TZ=True,
)
django.setup()

from django.core.management import call_command
from django.db import transaction
from ledgerroom import Event
from ledgerroom.django.store import DjangoStore

call_command("migrate", verbosity=0)
store = DjangoStore()
event = Event("shop", "stock:42", 1, "delivery-1", "received", '{"delta":10}')
received = []

with transaction.atomic():
    store.append(event)
    transaction.set_rollback(True)

assert store.read("shop", "stock:42") == ()
assert store.work(send=received.append)["delivered"] == 0

with transaction.atomic():
    store.append(event)
    store.append(event)

assert store.read("shop", "stock:42") == (event,)
assert store.work(send=received.append)["delivered"] == 1
assert store.work(send=received.append)["delivered"] == 0
assert received == [event]
print(received[0].event_id)
```

Expected output is `delivery-1`. The first transaction rolled back both the event and its pending work. The second committed one event despite the identical retry. The first successful callback removed the pending job. The event remains readable.

## Move to your Django project

1. Add `ledgerroom.django` to `INSTALLED_APPS` and run `python manage.py migrate` for a fresh installation. Follow the [upgrade runbook](operations.md) for an existing database.
2. Use your application's settings and database. Save the business change and append in the same atomic block. For another alias, use the same alias for the business write, `transaction.atomic(using=alias)` and `DjangoStore(using=alias)`.
3. Reuse the same event ID and content when retrying a submission. A new change gets a new ID and the next stream revision. See [Conflict and Collision](api.md).
4. Configure [a sender and scheduled batches](workers.md#default-mode-with-one-destination). A worker can deliver other tenants' events too. Run it outside the transaction, in a separate process.

The list in this example is a test double. Real callbacks can run again after a crash. Design the receiver to recognize a repeated tenant and event ID. [Choose the callback boundary](workers.md#choose-the-callback-boundary) before adding multiple side effects.
