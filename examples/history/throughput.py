"""Disposable database worker baseline. Only run through the test runner."""

from time import perf_counter
from django.test import TransactionTestCase
from ledgerroom import Event
from ledgerroom.django.store import DjangoStore


class Throughput(TransactionTestCase):
    def test_single_worker(self):
        store = DjangoStore()
        for i in range(500):
            store.append(
                Event("demo", str(i % 50), 1 + i // 50, str(i), "receipt", "{}")
            )
        start = perf_counter()
        result = store.work(send=lambda event: None, limit=500)
        seconds = perf_counter() - start
        self.assertEqual(result["delivered"], 500)
        print(
            f"500 events across 50 streams, one worker, {seconds:.3f}s, {500 / seconds:.1f} deliveries/s"
        )

    def test_projection(self):
        from django.db import connection
        from ledgerroom.projections import Projection
        from ledgerroom.django.projections import DjangoSnapshots

        store = DjangoStore()
        projection = Projection("count", 1, int, lambda count, event: count + 1)
        cache = DjangoSnapshots()
        for index in range(1, 501):
            store.append(Event("demo", "orders", index, str(index), "receipt", "{}"))
            if index == 490:
                projection.run(store, "demo", "orders", snapshots=cache)
        start = perf_counter()
        full = projection.run(store, "demo", "orders")
        middle = perf_counter()
        resumed = projection.run(store, "demo", "orders", snapshots=cache)
        end = perf_counter()
        self.assertEqual(full, resumed)
        self.assertEqual(full.state, 500)
        print(
            f"{connection.vendor} projection: full 500 {(middle - start) * 1000:.2f} ms, persisted tail 10 {(end - middle) * 1000:.2f} ms"
        )
