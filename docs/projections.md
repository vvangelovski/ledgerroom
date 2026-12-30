# Projections and snapshots

A projection reduces one stream to JSON state. A snapshot caches the state and its last processed revision. The same projection runs with an in-memory store, Django or any store implementing read.

```python
import json
from ledgerroom import Event, MemoryStore
from ledgerroom.projections import Projection, MemorySnapshots

def receive(quantity, event):
    if event.kind != "received":
        raise ValueError(event.kind)
    return quantity + json.loads(event.body)["units"]

balance = Projection("stock", 1, int, receive)
store = MemoryStore()
cache = MemorySnapshots()
store.append(Event("shop", "part", 1, "first", "received", '{"units":3}'))
assert balance.run(store, "shop", "part", snapshots=cache).state == 3
store.append(Event("shop", "part", 2, "next", "received", '{"units":4}'))
current = balance.run(store, "shop", "part", snapshots=cache)
assert (current.revision, current.state) == (2, 7)
assert current == balance.run(store, "shop", "part")
```

## Persist progress

After running Django migrations through 0010, substitute `DjangoStore()` from `ledgerroom.django.store` and `DjangoSnapshots()` from `ledgerroom.django.projections`. Pass the same database alias to each. Use a separate cache per source ledger. The cache key includes tenant, stream, projection name and integer version. Bump the version when changing reducer semantics. Old versions stay available.

Call run outside an enclosing transaction for independently committed batches. By default every 500 events the state and cursor are saved together. On error rerun with the same version. Completed batches survive. Reducers should be deterministic, have no external effects and return JSON values with string object keys. New events beyond the captured head wait for the next call.

Use `rebuild=True` to replay from zero and replace the previous snapshot only after success. A failed explicit rebuild starts over. A competing update raises StaleSnapshot. Reload and retry after inspecting the source. Built-in stores page by revision. A custom store may implement projection_head and projection_page for efficient reads, otherwise the entire stream is read. Custom snapshot stores implement load and atomic compare-and-replace.

## Limits and recovery

The resume check compares the boundary event to its saved digest. It does not authenticate the snapshot or verify earlier history. Protect the snapshot database like other application tables. For source integrity use [independent checkpoints](recovery.md). Restore into an empty database and rebuild projections from restored events. Snapshots are disposable and absent from archives.

Run `python -m examples.projection_benchmark` to compare full replay of 10,000 in-memory events with a cached replay of the final 100. Both must return equal snapshots. The timing excludes seeding and creating the first snapshot.

## Operator commands

Register trusted projection objects or dotted paths in Django settings, for example `LEDGERROOM_PROJECTIONS = {"stock": "warehouse.projections.balance"}`. Use the same version and reducer on every worker. Stop writers during recovery. After restoring and verifying the event archive, run these commands for each configured tenant and stream.

```sh
python manage.py ledger_projection inspect stock --tenant shop --stream part
python manage.py ledger_projection rebuild stock --tenant shop --stream part
python manage.py ledger_projection rebuild stock --tenant shop --stream part --apply
python manage.py ledger_projection verify stock --tenant shop --stream part
```

The first two commands report position without writing or replaying. Only rebuild with --apply replaces the cache. It replays from revision one and verifies the result against another replay. Use --database for the ledger and cache alias, and --batch to bound each read. A successful command prints JSON with the name, version, head, cached revision and status. It never prints snapshot contents.

| Status | Interpretation |
| --- | --- |
| missing | No saved state for this version. Rebuild a populated stream. |
| at_head | Positions match. Contents have not been checked. |
| behind | The source has advanced. Verify checks the saved prefix before reporting lag. |
| ahead | The source is shorter than the snapshot. Check the database and trusted archive before rebuilding. |
| inconsistent | Replaying the saved prefix produced different state or a different boundary event. Inspect source history and reducer versions. |
| verified | Full replay matched the snapshot at the observed head. |

Verification exits unsuccessfully unless the result is verified. An empty stream has no persisted snapshot until explicitly rebuilt. Concurrent changes during comparison can invalidate the check. Retry after writes settle. Projection verification does not authenticate event history.

The [cross-database drill](recovery.md#postgresql-to-mysql-recovery-drill) now rebuilds all eight projections from restored events and compares every balance to PostgreSQL. Run `sh examples/history/podman.sh postgresql benchmark` and the same with `mysql` for a 500-event full replay and a 10-event persisted tail. Timings include the incremental snapshot write.

## Reducer compatibility on resume

Treat state as a JSON value at every revision. A checkpoint sorts object
keys and loading it allocates separate lists for each occurrence. A reducer
that chooses the first dictionary value can pick a different winner after
resume. A reducer that shares one list between two keys can update both
on full replay but only one after resume.

Represent business order explicitly with an array of IDs. Use separate
containers for independent state. If two fields must refer to the same
entry, store the entry once and refer to it by ID. Test each prefix by
saving it, appending the next event and comparing resumed state with a
fresh fold. Also run with different page sizes. Page boundaries alone do
not reload state.

For affected applications, correct the reducer, bump its version, and
rebuild from verified events with a new cache key. Compare the result
against independent business expectations before switching readers.
There is no SQL migration. Existing snapshots cannot recover lost object
order or shared Python references.

## Opt in to strict checkpoint validation

Use `StrictProjection` for a new projection version when you want to detect
state that can change meaning after a JSON checkpoint. Existing `Projection`
objects keep their current behavior. Both constructors take the same
arguments and use the same snapshot format.

Strict validation checks the initial or resumed value and every reducer
result, even between page boundaries. It requires plain JSON scalars,
finite numbers, lists and dictionaries with string keys already inserted
in ascending Python string order at every depth. It rejects cycles and
shared list or dict references. Two equal but independent lists are fine.
The rule is conservative. Even a reducer that never iterates a dictionary
must produce sorted keys. Validation checks a JSON round trip and does
not reorder the reducer's live state. It traverses and serializes state
per event, so account for extra memory and CPU with large projections.

For example, store business order in a list. Here version 1 only counted
votes and version 2 keeps the order needed to identify the first voter.

```python
from ledgerroom import Event, MemoryStore
from ledgerroom.projections import MemorySnapshots, Projection, StrictProjection

store, cache = MemoryStore(), MemorySnapshots()
for n, voter in enumerate(["z", "a"], 1):
    store.append(Event("east", "poll", n, voter, "vote", "{}"))

old = Projection("votes", 1, int, lambda count, event: count + 1)
saved = old.run(store, "east", "poll", snapshots=cache)

def record(state, event):
    return {"count": state["count"] + 1,
            "order": [*state["order"], event.event_id]}

new = StrictProjection("votes", 2, lambda: {"count": 0, "order": []}, record)
candidate = new.run(store, "east", "poll", snapshots=cache, rebuild=True)
assert candidate.state == {"count": 2, "order": ["z", "a"]}
assert candidate == new.run(store, "east", "poll", batch=1)
assert cache.load(old.key("east", "poll")) == saved
```

**Always allocate a fresh version when switching to strict validation.**
The cache key does not include the Python class. A sorted snapshot cannot
reveal earlier insertion order or lost references. Rebuild from verified
events in a separate version, check independent business expectations,
then switch readers and workers together. Keep the prior definition and
cache available for rollback. To roll back, resume the old version on
the same verified source. Never copy a new cache body into an old key.
No event rewrite or database migration is required.

For Django, register the new object separately in LEDGERROOM_PROJECTIONS
and use the rebuild and verify commands above with its registration name.
Use a fresh generation for a staged rebuild. A failed explicit rebuild
leaves the live checkpoint intact. An incremental run can retain earlier
completed pages. Fix the reducer before retrying.

Direct calls raise ValueError on a strict state violation. For example,
`Projection revision 1 at $.value[1]: shared or cyclic container also at
$.value[0][0]; use separate containers or IDs` points to the second
dictionary value and the first element under the first value. Positions
are zero-based. Diagnostics omit keys and payload values. The Django
command reports a generic replay error. Use a trusted direct replay
without snapshots to isolate a bad reducer output.

These checks cannot establish reducer purity, deterministic external
inputs or source integrity. Test every relevant resume boundary and
business invariant independently. To reproduce the two-event examples
from a checkout, run `python -S -m unittest tests.test_strict_projections`
and, with Django installed, `python -m ci.projection_contract`. The latter
uses two serial interpreters and a private temporary SQLite database.
