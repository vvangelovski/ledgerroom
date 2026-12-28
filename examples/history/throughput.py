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
