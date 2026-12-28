import json
from dataclasses import dataclass
from datetime import datetime
from io import StringIO
from django.core.management import call_command, CommandError
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from django.db import transaction
from ledgerroom.django.models import SendPending, ArchiveReceipt, Pending, Record
from ledgerroom.django.delivery import metrics, RetryPolicy, DestinationUnavailable
from ledgerroom.django.store import DjangoStore
from .test_core import entry


@dataclass
class Receipt:
    bucket: str
    key: str
    version: str
    retain_until: datetime


class Target:
    def store(self, event):
        return Receipt("fixture", event.event_id, "version", timezone.now())


@override_settings(LEDGERROOM_DUAL_OUTBOX=True)
class Dual(TransactionTestCase):
    def setUp(self):
        self.store = DjangoStore()
        self.store.append(entry())

    def test_atomic(self):
        self.store.append(entry())
        with transaction.atomic():
            self.store.append(entry(2, "b"))
            transaction.set_rollback(True)
        for model in (Record, Pending, SendPending):
            self.assertEqual(model.objects.count(), 1)

    def test_sender_outage(self):
        def offline(e):
            raise DestinationUnavailable

        self.assertTrue(self.store.work(send=offline)["paused"])
        self.assertTrue(metrics(destination="send")["paused"])
        self.assertEqual(self.store.work(archive=Target())["delivered"], 1)
        self.assertEqual(ArchiveReceipt.objects.count(), 1)
        self.assertEqual(SendPending.objects.count(), 1)
        self.assertFalse(metrics(destination="archive")["paused"])

    def test_archive_failure(self):
        class Bad:
            def store(self, event):
                raise ValueError

        self.store.work(archive=Bad(), policy=RetryPolicy(attempts=1))
        delivered = []
        self.assertEqual(self.store.work(send=delivered.append)["delivered"], 1)
        self.assertEqual(delivered, [entry()])
        self.assertEqual(metrics(destination="archive")["dead"], 1)
        self.assertEqual(metrics(destination="send")["total"], 0)

    def test_cli(self):
        sent = []
        with self.settings(
            LEDGERROOM_SEND=sent.append, LEDGERROOM_ARCHIVE_FACTORY=Target
        ):
            with self.assertRaises(CommandError):
                call_command("ledger_outbox", "work")
            for target in ("send", "archive"):
                out = StringIO()
                call_command("ledger_outbox", "work", destination=target, stdout=out)
                self.assertEqual(json.loads(out.getvalue())["delivered"], 1)
        self.assertEqual(sent, [entry()])
        self.assertEqual(ArchiveReceipt.objects.count(), 1)

    def test_wrong_mode(self):
        with (
            self.settings(LEDGERROOM_DUAL_OUTBOX=False),
            self.assertRaises(RuntimeError),
        ):
            self.store.drain(lambda e: None)

    def test_settings_check(self):
        from ledgerroom.django.apps import check_settings

        with self.settings(
            LEDGERROOM_RETRY={"attempts": 0}, LEDGERROOM_SEND="missing.func"
        ):
            self.assertEqual(
                [e.id for e in check_settings()], ["ledgerroom.E002", "ledgerroom.E003"]
            )

    def test_redrive_one_queue_only(self):
        def fail(event):
            raise ValueError

        self.store.work(send=fail, policy=RetryPolicy(attempts=1))
        pk = SendPending.objects.get().pk
        with self.assertRaises(CommandError):
            call_command(
                "ledger_outbox", "redrive", destination="archive", record=pk, apply=True
            )
        self.assertEqual(metrics(destination="send")["dead"], 1)
        call_command(
            "ledger_outbox",
            "redrive",
            destination="send",
            record=pk,
            apply=True,
            stdout=StringIO(),
        )
        self.assertEqual(metrics(destination="send")["ready"], 1)
        self.assertEqual(metrics(destination="archive")["ready"], 1)
