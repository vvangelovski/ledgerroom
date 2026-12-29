"""Rehearse the persisted-mode upgrade on real historical tables."""

from datetime import timedelta
from uuid import uuid4

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone
from ledgerroom.django.models import (
    ArchiveReceipt,
    OutboxMode,
    Pending,
    Record,
    SendPending,
)


class Upgrade(TransactionTestCase):
    def test_populated_seven_to_current(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes("ledgerroom")
        old = [("ledgerroom", "0007_sendpending_pending_archive_only")]
        executor.migrate(old)
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        apps = executor.loader.project_state(old).apps

        def rows(name):
            return apps.get_model("ledgerroom", name).objects

        past = timezone.now() - timedelta(hours=1)
        lease = uuid4()
        for tenant in ("north", "south"):
            record = rows("Record").create(
                tenant=tenant,
                stream="orders",
                revision=1,
                event_id="created",
                kind="order",
                body="{}",
            )
            if tenant == "north":
                rows("Pending").create(
                    record=record,
                    archive_only=True,
                    attempts=2,
                    lease=lease,
                    available_at=past,
                )
            else:
                rows("ArchiveReceipt").create(
                    record=record,
                    bucket="test",
                    key="orders",
                    version="v1",
                    retain_until=past + timedelta(days=2),
                )
                rows("SendPending").create(record=record, attempts=5, dead_at=past)
        MigrationExecutor(connection).migrate(latest)
        self.assertTrue(OutboxMode.objects.get().dual)
        self.assertEqual(
            [
                (r.tenant, r.event().event_id, r.event().body)
                for r in Record.objects.order_by("tenant")
            ],
            [("north", "created", "{}"), ("south", "created", "{}")],
        )
        pending = Pending.objects.get()
        self.assertEqual(
            (pending.record.tenant, pending.lease, pending.attempts),
            ("north", lease, 2),
        )
        self.assertLess(pending.available_at, timezone.now())
        self.assertTrue(pending.archive_only)
        dead = SendPending.objects.get()
        self.assertEqual((dead.record.tenant, dead.attempts), ("south", 5))
        self.assertIsNotNone(dead.dead_at)
        receipt = ArchiveReceipt.objects.get()
        self.assertEqual((receipt.record_id, receipt.version), (dead.record_id, "v1"))
