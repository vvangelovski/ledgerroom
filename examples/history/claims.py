"""PostgreSQL-only experiment in a disposable Django test database."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from statistics import median, quantiles
from threading import Barrier
from time import perf_counter
from unittest.mock import patch
from django.db import connection, connections
from django.test import TransactionTestCase
from django.utils import timezone
from ledgerroom.django import delivery, pg_worker
from ledgerroom.django.models import Pending, Record
from ledgerroom.django.store import DjangoStore


class Claims(TransactionTestCase):
    def test_matrix(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL only")
        size = int(os.environ.get("LEDGER_BENCH_EVENTS", "20000"))
        self.assertTrue(size >= 100 and size % 10 == 0)
        pair = os.getenv("LEDGER_BENCH_PAIR") == "1"
        streams = size // 10
        records = Record.objects.bulk_create(
            [
                Record(
                    tenant="test",
                    stream=str(i % streams),
                    revision=i // streams + 1,
                    event_id=str(i),
                    kind="test",
                    body="{}",
                )
                for i in range(size)
            ],
            batch_size=1000,
        )
        print(connection.pg_version, size, flush=True)
        with connection.cursor() as cursor:
            cursor.execute("ANALYZE ledgerroom_record")
            for indexed in (False, True):
                if indexed:
                    cursor.execute(
                        "CREATE INDEX bench_ready ON ledgerroom_pending (available_at) WHERE dead_at IS NULL"
                    )
                for mixed in (False, True):
                    for claim in (delivery._portable, pg_worker.claim):
                        for count in (1, 4, 8):
                            if pair and (count != 4 or mixed or indexed):
                                continue
                            Pending.objects.all().delete()
                            now = timezone.now()
                            jobs = [Pending(record=r) for r in records]
                            blocked = streams // 5 if mixed else 0
                            for i in range(blocked):
                                if i % 2:
                                    jobs[i].dead_at = now
                                else:
                                    jobs[i].available_at = now + timedelta(days=1)
                            Pending.objects.bulk_create(jobs, batch_size=1000)
                            cursor.execute("ANALYZE ledgerroom_pending")
                            if count == 1 or pair:
                                query = (
                                    delivery._ready(Pending.objects.all(), now)
                                    .select_related("record")
                                    .order_by("pk")
                                )
                                if claim is pg_worker.claim:
                                    query = query.select_for_update(
                                        skip_locked=True, of=("self",)
                                    )
                                from django.db import transaction

                                with transaction.atomic():
                                    print(query[:1].explain())
                            self.measure(
                                claim, count, indexed, mixed, (streams - blocked) * 10
                            )
                if indexed:
                    cursor.execute("DROP INDEX bench_ready")

    def measure(self, claim, count, indexed, mixed, expected):
        barrier = Barrier(count, timeout=30)
        sent = []
        times = []

        def timed(*args):
            start = perf_counter()
            row = claim(*args[:-2]) if claim is delivery._portable else claim(*args)
            if row:
                times.append((perf_counter() - start) * 1000)
            return row

        def worker(_):
            queries = 0

            def track(execute, sql, params, many, context):
                nonlocal queries
                queries += 1
                return execute(sql, params, many, context)

            try:
                connection.ensure_connection()
                barrier.wait()
                with connection.execute_wrapper(track):
                    result = DjangoStore().work(send=sent.append, limit=expected + 1)
                return result["delivered"], queries
            finally:
                connections.close_all()

        with patch.object(pg_worker, "claim", timed), ThreadPoolExecutor(count) as pool:
            start = perf_counter()
            results = list(pool.map(worker, range(count)))
            elapsed = perf_counter() - start
        self.assertEqual(sum(n for n, q in results), expected)
        self.assertEqual(len(sent), expected)
        self.assertEqual(len({e.event_id for e in sent}), expected)
        heads = {}
        for e in sent:
            self.assertEqual(e.revision, heads.get(e.stream, 0) + 1)
            heads[e.stream] = e.revision
        print(
            f"{claim.__name__} index={indexed} mixed={mixed} workers={count} {expected / elapsed:.1f} deliveries/s median={median(times):.2f}ms p95={quantiles(times, n=100)[94]:.2f}ms queries={sum(q for n, q in results) / expected:.2f}",
            flush=True,
        )
