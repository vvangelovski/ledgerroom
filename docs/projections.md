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

After running Django migrations through 0009, substitute `DjangoStore()` from `ledgerroom.django.store` and `DjangoSnapshots()` from `ledgerroom.django.projections`. Pass the same database alias to each. Use a separate cache per source ledger. The cache key includes tenant, stream, projection name and integer version. Bump the version when changing reducer semantics. Old versions stay available.

Call run outside an enclosing transaction for independently committed batches. By default every 500 events the state and cursor are saved together. On error rerun with the same version. Completed batches survive. Reducers should be deterministic, have no external effects and return JSON values with string object keys. New events beyond the captured head wait for the next call.

Use `rebuild=True` to replay from zero and replace the previous snapshot only after success. A failed explicit rebuild starts over. A competing update raises StaleSnapshot. Reload and retry after inspecting the source. Built-in stores page by revision. A custom store may implement projection_head and projection_page for efficient reads, otherwise the entire stream is read. Custom snapshot stores implement load and atomic compare-and-replace.

## Limits and recovery

The resume check compares the boundary event to its saved digest. It does not authenticate the snapshot or verify earlier history. Protect the snapshot database like other application tables. For source integrity use [independent checkpoints](recovery.md). Restore into an empty database and rebuild projections from restored events. Snapshots are disposable and absent from archives.

Run `python -m examples.projection_benchmark` to compare full replay of 10,000 in-memory events with a cached replay of the final 100. Both must return equal snapshots. The timing excludes seeding and creating the first snapshot.
