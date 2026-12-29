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
