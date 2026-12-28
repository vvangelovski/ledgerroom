import unittest
from importlib.util import find_spec
from datetime import datetime, timezone, timedelta
from io import BytesIO, StringIO
from unittest.mock import Mock

if not find_spec("boto3"):
    raise unittest.SkipTest("Install the s3 extra")
from django.test import TransactionTestCase
from django.core.management import call_command
from ledgerroom.django.recovery import checkpoint, restore
from ledgerroom.django.models import Record, ArchiveReceipt, Pending
from ledgerroom.django.store import DjangoStore
from ledgerroom.s3 import S3Archive, key_for, Unverified
from .test_core import entry


class Recovery(TransactionTestCase):
    def setUp(self):
        until = datetime.now(timezone.utc) + timedelta(days=2)
        self.objects = {}

        def put(Bucket, Key, Body, **opts):
            self.objects[Key] = Body
            return {"VersionId": "exact"}

        def get(Bucket, Key, VersionId):
            self.assertEqual(VersionId, "exact")
            return dict(
                Body=BytesIO(self.objects[Key]),
                VersionId="exact",
                ObjectLockMode="COMPLIANCE",
                ObjectLockRetainUntilDate=until,
            )

        client = Mock()
        client.get_object.side_effect = get
        client.put_object.side_effect = put
        self.archive = S3Archive(
            client, "example", minimum_until=until - timedelta(days=1)
        )
        self.store = DjangoStore()
        self.events = (entry(), entry(2, "b"))
        for e in self.events:
            self.store.append(e)
        self.store.archive(self.archive)
        self.anchor = checkpoint(self.archive)
        self.args = (self.archive, self.anchor["digest"], self.anchor["version"])
        ArchiveReceipt.objects.all().delete()
        Record.objects.all().delete()

    def empty(self):
        for model in (Record, Pending, ArchiveReceipt):
            self.assertFalse(model.objects.exists())

    def test_missing_final_event(self):
        del self.objects[key_for(self.events[-1])]
        with self.assertRaises(KeyError):
            restore(*self.args, apply=True)
        self.empty()

    def test_changed_bytes(self):
        key = key_for(self.events[0])
        self.objects[key] = self.objects[key].replace(b"qty", b"bad")
        with self.assertRaises(Unverified):
            restore(*self.args, apply=True)
        self.empty()

    def test_changed_manifest(self):
        key = next(k for k in self.objects if "checkpoints" in k)
        self.objects[key] += b" "
        with self.assertRaises(Unverified):
            restore(*self.args, apply=True)
        self.empty()

    def test_failed_projection(self):
        def project(events, using):
            self.assertEqual(Record.objects.count(), 2)
            raise RuntimeError("projection error")

        with self.assertRaises(RuntimeError):
            restore(*self.args, apply=True, project=project)
        self.empty()

    def test_restore_once(self):
        with self.settings(LEDGERROOM_ARCHIVE_FACTORY=lambda: self.archive):
            options = dict(
                digest=self.args[1], object_version="exact", stdout=StringIO()
            )
            call_command("ledger_checkpoint", "restore", **options)
            self.empty()
            call_command("ledger_checkpoint", "restore", apply=True, **options)
        self.assertEqual(self.store.read("shop", "stock"), self.events)
        self.assertEqual(ArchiveReceipt.objects.count(), 2)
        self.assertFalse(Pending.objects.exists())
        with self.assertRaises(Unverified):
            restore(*self.args, apply=True)
        self.assertEqual(Record.objects.count(), 2)

    def test_pending_blocks_checkpoint(self):
        self.store.append(entry())
        with self.assertRaises(Unverified):
            checkpoint(self.archive)
