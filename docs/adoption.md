# Add a ledger to an existing Django write

Suppose a lending library already has a Copy model. A checkout must
change its availability and record the loan together. This standalone
exercise uses a temporary SQLite database, Django and Ledgerroom only.
Install the Django extra with `python -m pip install '.[django]'` from the
checkout. Run the block in a fresh interpreter outside the repository.

```python
import django
from django.conf import settings
settings.configure(
    SECRET_KEY="local-demo",
    INSTALLED_APPS=["ledgerroom.django"],
    DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
)
django.setup()

from django.core.management import call_command
from django.db import connection, models, transaction
from ledgerroom import Event
from ledgerroom.django.store import DjangoStore
from ledgerroom.streams import iter_events

class Copy(models.Model):
    available = models.BooleanField(default=True)
    revision = models.PositiveIntegerField(default=0)
    class Meta:
        app_label = "lending"

call_command("migrate", verbosity=0)
with connection.schema_editor() as editor:
    editor.create_model(Copy)

copy = Copy.objects.create()
store = DjangoStore()
stream = f"copy/{copy.pk}"

@transaction.atomic
def checkout(expected, request_id):
    changed = Copy.objects.filter(
        pk=copy.pk, available=True, revision=expected
    ).update(available=False, revision=expected + 1)
    if not changed:
        raise ValueError("Copy unavailable or revision changed")
    store.append(Event("east", stream, expected + 1, request_id, "loan.opened.v1", "{}"))

with transaction.atomic():
    checkout(0, "request-42")
    transaction.set_rollback(True)
assert Copy.objects.get(pk=copy.pk).available
assert store.read("east", stream) == ()

checkout(0, "request-42")
assert not Copy.objects.get(pk=copy.pk).available
events = list(iter_events(store, "east", stream))
assert [event.event_id for event in events] == ["request-42"]
sent = []
store.work(send=sent.append)
assert sent == events
print("One checkout, one event, one local delivery")
```

In a real project use normal Django migrations for Copy. Derive the
tenant from trusted authentication and scope the business query to it.
An exact event retry is safe, but this example rejects an already checked
out copy. Persist command receipts separately if the whole operation
must return the original result on retry. Workers can redeliver, so
deduplicate at the receiving end by tenant and event ID.
