from django.test import TransactionTestCase
from ledgerroom.django.store import DjangoStore
from ledgerroom.django.projections import DjangoSnapshots
from .test_projections import Contract


class DatabaseProjections(Contract, TransactionTestCase):
    def setUp(self):
        self.store = DjangoStore()
        self.cache = self.fresh_cache()

    def fresh_cache(self):
        return DjangoSnapshots()

    def test_recovery_rejects_existing_cache(self):
        from ledgerroom.django.recovery import restore
        from ledgerroom.django.models import ProjectionState
        from ledgerroom.s3 import Unverified

        ProjectionState.objects.create(key="x", revision=1, anchor="a", body="0")
        with self.assertRaisesRegex(Unverified, "empty recovery"):
            restore(None, "x", "y", apply=True)

    def test_operator_commands(self):
        import json
        from io import StringIO
        from django.core.management import call_command, CommandError
        from ledgerroom.django.models import ProjectionState
        from .test_projections import populate

        def run(action, **kw):
            return json.loads(
                call_command(
                    "ledger_projection",
                    action,
                    "balance",
                    tenant="north",
                    stream="stock",
                    stdout=StringIO(),
                    **kw,
                )
            )

        populate(self.store)
        with self.settings(
            LEDGERROOM_PROJECTIONS={"balance": "tests.test_projections.balance"}
        ):
            self.assertEqual(run("rebuild")["status"], "missing")
            self.assertFalse(ProjectionState.objects.exists())
            with self.assertRaises(CommandError):
                run("inspect", generation="trial")
            self.assertEqual(
                run("rebuild", apply=True, generation="trial")["status"], "verified"
            )
            ProjectionState.objects.all().delete()
            with self.assertRaisesRegex(CommandError, "missing"):
                run("verify")
            self.assertEqual(run("rebuild", apply=True)["status"], "verified")
            self.assertEqual(run("inspect")["status"], "at_head")
            populate(self.store, 7, 7)
            with self.assertRaisesRegex(CommandError, "behind"):
                run("verify")
            ProjectionState.objects.update(body="999")
            with self.assertRaisesRegex(CommandError, "inconsistent"):
                run("verify")
            self.assertEqual(run("rebuild", apply=True)["revision"], 7)
            self.assertEqual(ProjectionState.objects.get().body, "28")
            with self.assertRaises(CommandError):
                run("inspect", apply=True)

    def test_parallel_writers(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import connection, connections
        from ledgerroom.projections import Projection, StaleSnapshot
        from .test_projections import populate, add

        if connection.vendor == "sqlite":
            self.skipTest("server databases only")
        populate(self.store)
        gate = Barrier(2, timeout=10)

        def step(state, event):
            if event.revision == 1:
                gate.wait()
            return add(state, event)

        def run(_):
            try:
                return self.run_balance(Projection("balance", 1, int, step)).state
            except StaleSnapshot:
                return "stale"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(run, range(2)), [21, "stale"])
        self.assertEqual(self.run_balance().state, 21)


class SustainedRebuild(TransactionTestCase):
    def test_recover(self):
        import os
        from ledgerroom.django.store import DjangoStore
        from ledgerroom.django.projections import DjangoSnapshots, inspect_projection
        from ledgerroom.projections import Projection
        from .test_core import entry

        store, cache = DjangoStore(), DjangoSnapshots()
        size = max(120, int(os.environ.get("LEDGER_REBUILD_SIZE", 120)))
        args = (store, "shop", "stock")
        key = ("shop", "stock")

        def append(i):
            store.append(entry(i, str(i)))

        def count(n, event):
            return n + 1

        def run(reducer=count, rebuild=False):
            return Projection("volume", 1, int, reducer).run(
                *args, snapshots=cache, batch=37, rebuild=rebuild
            )

        append(1)
        original = run()
        for i in range(2, size + 1):
            append(i)

        def broken(n, event):
            if n == size // 2:
                raise RuntimeError("interrupted")
            return n + 1

        with self.assertRaises(RuntimeError):
            run(broken, True)
        projection = Projection("volume", 1, int, count)
        self.assertEqual(cache.load(projection.key(*key)), original)

        def concurrent(n, event):
            if n == 40:
                append(size + 1)
            return n + 1

        self.assertEqual(run(concurrent, True).state, size)
        self.assertEqual(run().state, size + 1)
        self.assertEqual(
            inspect_projection(projection, *key, verify=True, batch=37)["status"],
            "verified",
        )
        self.assertEqual(run(rebuild=True), run())

    def test_resume_shadow(self):
        from .test_core import entry
        from ledgerroom.projections import Projection
        from ledgerroom.django.projections import resume_rebuild

        store = DjangoStore()
        calls = []

        def reduce(n, event):
            calls.append(event.revision)
            if len(calls) == 4:
                raise RuntimeError
            return n + 1

        p = Projection("counter", 1, int, reduce)
        for i in range(1, 8):
            store.append(entry(i, str(i)))
        with self.assertRaises(RuntimeError):
            resume_rebuild(p, "shop", "stock", generation="trial", batch=3)
        cache = DjangoSnapshots()
        self.assertIsNone(cache.load(p.key("shop", "stock")))
        result = resume_rebuild(p, "shop", "stock", generation="trial", batch=3)
        self.assertEqual(calls[4], 4)
        self.assertEqual(result.state, 7)
        self.assertEqual(cache.rows.count(), 1)

    def test_empty_generation(self):
        from ledgerroom.projections import Projection
        from ledgerroom.django.projections import resume_rebuild

        p = Projection("empty", 1, int, lambda n, e: n + 1)
        self.assertEqual(resume_rebuild(p, "shop", "stock", generation="1").revision, 0)
