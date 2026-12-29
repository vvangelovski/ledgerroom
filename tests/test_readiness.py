from datetime import timedelta
from io import StringIO
from unittest.mock import patch
from django.core.management import call_command, CommandError
from django.test import TransactionTestCase
from django.utils import timezone
from ledgerroom.django.apps import check_settings
from ledgerroom.django.delivery import metrics
from ledgerroom.django.models import Record, Pending, SendPending
from ledgerroom.django.store import DjangoStore
from .test_core import entry


class Readiness(TransactionTestCase):
    def setUp(self):
        self.store = DjangoStore()

    def test_conflicting_producers(self):
        with self.settings(LEDGERROOM_DUAL_OUTBOX=True):
            self.store.append(entry())
        with self.assertRaises(RuntimeError):
            self.store.append(entry(2, "b"))
        for table in (Record, Pending, SendPending):
            self.assertEqual(table.objects.count(), 1)

    def test_offline_switch(self):
        self.store.append(entry())
        with self.settings(LEDGERROOM_DUAL_OUTBOX=True):
            with self.assertRaises(CommandError):
                call_command("ledger_mode", apply=True, stdout=StringIO())
        self.store.drain(lambda e: None)
        with self.settings(LEDGERROOM_DUAL_OUTBOX=True):
            with self.assertRaises(RuntimeError):
                self.store.append(entry(2, "b"))
            call_command("ledger_mode", apply=True, stdout=StringIO())
            self.store.append(entry(2, "b"))
            self.assertEqual(SendPending.objects.count(), 1)
        with self.assertRaises(RuntimeError):
            self.store.append(entry(3, "c"))

    def test_schema(self):
        self.store.append(entry())
        self.assertEqual(Record.objects.get().envelope_schema, 1)
        Record.objects.update(envelope_schema=2)
        with self.assertRaises(ValueError):
            self.store.read("shop", "stock")

    def test_pause_alert(self):
        self.store.append(entry())

        def offline(event):
            raise LookupError

        now = timezone.now()
        with (
            self.settings(LEDGERROOM_OUTAGE_EXCEPTIONS=["builtins.LookupError"]),
            self.assertLogs("ledgerroom.delivery", level="WARNING") as logs,
        ):
            for i in range(3):
                with patch(
                    "ledgerroom.django.delivery.timezone.now",
                    return_value=now + timedelta(seconds=61 * i),
                ):
                    self.assertEqual(self.store.work(send=offline)["paused"], 1)
                    self.assertEqual(metrics()["consecutive_pauses"], {"send": i + 1})
        self.assertEqual(len(logs.output), 1)
        self.assertEqual(Pending.objects.get().attempts, 0)
        with patch(
            "ledgerroom.django.delivery.timezone.now",
            return_value=now + timedelta(seconds=200),
        ):
            self.store.work(send=lambda e: None)
            self.assertEqual(metrics()["consecutive_pauses"], {})

    def test_invalid_config(self):
        self.store.append(entry())
        with self.settings(LEDGERROOM_OUTAGE_EXCEPTIONS=[Exception]):
            self.assertEqual([e.id for e in check_settings()], ["ledgerroom.E004"])
            with self.assertRaises(ValueError):
                self.store.work(send=lambda e: None)
        self.assertEqual(Pending.objects.get().attempts, 0)

    def test_health(self):
        import json

        self.store.append(entry())
        output = StringIO()
        call_command("ledger_health", tenant="shop", stream="stock", stdout=output)
        self.assertEqual(json.loads(output.getvalue())["checked"], 1)
        Record.objects.update(envelope_schema=2)
        output = StringIO()
        with self.assertRaises(CommandError):
            call_command(
                "ledger_health",
                tenant="shop",
                stream="stock",
                max_pending=0,
                stdout=output,
            )
        self.assertEqual(
            json.loads(output.getvalue())["issues"],
            ["combined.backlog", "stream.invalid"],
        )
        self.assertNotIn("qty", output.getvalue())
