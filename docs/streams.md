# Long streams and operational checks

Both built-in stores support revision paging. Third-party stores need
projection_head and projection_page with the same append-only semantics.
The existing read() continues to return the whole stream.

```python
from ledgerroom import Event, MemoryStore
from ledgerroom.streams import read_page, iter_events

store = MemoryStore()
for n in range(1, 6):
    store.append(Event("north", "job", n, str(n), "inspection", "{}"))
first = read_page(store, "north", "job", limit=2)
store.append(Event("north", "job", 6, "6", "inspection", "{}"))
rest = iter_events(store, "north", "job", after=first.after, head=first.head, batch=2)
assert [e.revision for e in rest] == [3, 4, 5]
assert next(iter_events(store, "north", "job", after=first.head)).revision == 6
```

Persist the tenant, stream, head and last processed revision together.
Authorize scope on every request. A head is a revision ceiling, not proof of
integrity. Iteration captures it at first consumption. Batch size is 1–1000
events. Memory also depends on event size and any state retained by callers.
Missing revisions raise Conflict. Handle retries idempotently.

## Recover a configured Django projection

```sh
python manage.py ledger_projection rebuild maintenance --tenant north --stream maintenance/1 --generation repair-1 --batch 100 --apply
python manage.py ledger_projection verify maintenance --tenant north --stream maintenance/1
```

Use a deterministic reducer and a fresh generation per repair. Repeat the
same command after interruption. The staged snapshot commits after each
batch outside enclosing transactions. A full second replay verifies the
candidate before atomic replacement. A competing update can raise
StaleSnapshot. New events can leave the published prefix behind, so verify
again and catch up. An abandoned generation retains a staging row until
successfully resumed. Empty streams publish the initial state.

## Check schema compatibility before rollout

Keep synthetic historical Event fixtures and their expected current kind
and payload under version control. Pass triples of those values to
registry.check_history(examples). Every registered kind needs an example.
A changed result raises SchemaError. Also run ledger_schemas with
LEDGERROOM_SCHEMAS configured against representative history. Fixtures
cover only the examples supplied. Neither check rewrites stored history.

## Monitor delivery

```sh
python manage.py ledger_health --max-pending 1000
python manage.py ledger_health --tenant north --stream maintenance/1
```

Queue counts cover the full database even with a stream selected. Restrict
output to operators. Version 1 JSON reports combined or separate queue
counts. Dead letters, expired leases, active pauses, mode inconsistencies,
an exceeded per-queue threshold or unreadable history fail the check.
Counts can change between queries. A missing stream reads as empty.
The optional scan checks envelope readability and revision continuity.
Use independent checkpoints for integrity verification.

## Identifier types on upgrade

Pass tenant and stream as strings. DjangoStore now treats non-string
identifiers on read, projection_head and projection_page as absent before
querying the database. Previously an integer such as 1 could select the
text tenant "1". Review callers using numeric IDs and map them to the
authorized text identity explicitly. Keep "01" distinct from "1".
The guard does not authorize requests. No stored records or database
schema change.
