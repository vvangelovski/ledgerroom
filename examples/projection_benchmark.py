"""Compare a warm snapshot with a full replay of the same stream."""

import json
from time import perf_counter
from ledgerroom import Event, MemoryStore
from ledgerroom.projections import Projection, MemorySnapshots


def main():
    store = MemoryStore()
    cache = MemorySnapshots()

    def count(state, event):
        return state + json.loads(event.body)["units"]

    projection = Projection("inventory", 1, int, count)
    for i in range(1, 10001):
        store.append(Event("shop", "stock", i, str(i), "received", '{"units":1}'))
        if i == 9900:
            projection.run(store, "shop", "stock", snapshots=cache)
    start = perf_counter()
    full = projection.run(store, "shop", "stock")
    middle = perf_counter()
    resumed = projection.run(store, "shop", "stock", snapshots=cache)
    end = perf_counter()
    if full != resumed or resumed.state != 10000:
        raise RuntimeError("Replay mismatch")
    print(
        f"Full 10000: {(middle - start) * 1000:.3f} ms, resumed 100: {(end - middle) * 1000:.3f} ms"
    )


if __name__ == "__main__":
    main()
