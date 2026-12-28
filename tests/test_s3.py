from datetime import datetime, timezone, timedelta
from io import BytesIO
import unittest
from importlib.util import find_spec

if not find_spec("boto3"):
    raise unittest.SkipTest("Install the s3 extra")
import boto3
from botocore.stub import Stubber
from django.test import TransactionTestCase
from ledgerroom.s3 import S3Archive, Unverified, envelope, key_for, Receipt
from ledgerroom.django.models import ArchiveReceipt
from ledgerroom.django.store import DjangoStore
from .test_core import entry


class ArchiveTests(TransactionTestCase):
    def setUp(self):
        client = boto3.client(
            "s3",
            region_name="us-east-1",
            aws_access_key_id="test",
            aws_secret_access_key="test",
        )
        self.stub = Stubber(client)
        self.stub.activate()
        self.addCleanup(self.stub.deactivate)
        self.addCleanup(self.stub.assert_no_pending_responses)
        self.until = datetime.now(timezone.utc) + timedelta(days=30)
        self.archive = S3Archive(client, "example", minimum_until=self.until)
        self.args = dict(Bucket="example", Key=key_for(entry()))
        self.put = dict(
            self.args,
            Body=envelope(entry()),
            IfNoneMatch="*",
            ChecksumAlgorithm="SHA256",
        )
        self.db = DjangoStore()
        self.db.append(entry())

    def readback(self, pinned=True, **kwargs):
        data = dict(
            Body=BytesIO(envelope(entry())),
            VersionId="v1",
            ObjectLockMode="COMPLIANCE",
            ObjectLockRetainUntilDate=self.until,
        )
        data.update(kwargs)
        self.stub.add_response(
            "get_object", data, dict(self.args, VersionId="v1") if pinned else self.args
        )

    def test_recovery(self):
        self.stub.add_response("put_object", {"VersionId": "v1"}, self.put)
        self.readback(ObjectLockMode="GOVERNANCE")
        with self.assertRaises(Unverified):
            self.db.archive(self.archive)
        self.assertTrue(self.db.pending.exists())
        self.assertFalse(ArchiveReceipt.objects.exists())
        self.stub.add_client_error(
            "put_object",
            "PreconditionFailed",
            http_status_code=412,
            expected_params=self.put,
        )
        self.readback(False)
        self.assertEqual(self.db.archive(self.archive), 1)
        self.assertFalse(self.db.pending.exists())
        saved = ArchiveReceipt.objects.get()
        receipt = Receipt(saved.bucket, saved.key, saved.version, saved.retain_until)
        self.readback()
        self.assertEqual(self.archive.verify(entry(), receipt), receipt)

    def test_reject(self):
        for change in [
            dict(VersionId="v2"),
            dict(Body=BytesIO(b"wrong")),
            dict(ObjectLockRetainUntilDate=self.until - timedelta(days=1)),
        ]:
            self.stub.add_response("put_object", {"VersionId": "v1"}, self.put)
            self.readback(**change)
            with self.assertRaises(Unverified):
                self.db.archive(self.archive)
        self.assertTrue(self.db.pending.exists())
        self.assertFalse(ArchiveReceipt.objects.exists())

    def test_success(self):
        self.stub.add_response("put_object", {"VersionId": "v1"}, self.put)
        self.readback()
        self.assertEqual(self.db.archive(self.archive), 1)
        self.assertEqual(self.db.archive(self.archive), 0)
        self.assertEqual(ArchiveReceipt.objects.get().version, "v1")

    def test_ack_failure_rolls_back_receipt(self):
        from unittest.mock import patch

        self.stub.add_response("put_object", {"VersionId": "v1"}, self.put)
        self.readback()
        with patch("django.db.models.query.QuerySet.delete", side_effect=IOError):
            with self.assertRaises(IOError):
                self.db.archive(self.archive)
        self.assertTrue(self.db.pending.exists())
        self.assertFalse(ArchiveReceipt.objects.exists())

    def test_audit_reports_pending_and_untracked_without_writes(self):
        from django.core.management import call_command, CommandError
        from io import StringIO

        with self.settings(LEDGERROOM_ARCHIVE_FACTORY=lambda: self.archive):
            for state in ("pending", "untracked"):
                output = StringIO()
                with self.assertRaises(CommandError):
                    call_command("ledger_archive", "audit", stdout=output)
                self.assertIn('"status": "' + state + '"', output.getvalue())
                if state == "pending":
                    self.assertEqual(self.db.pending.count(), 1)
                    self.db.drain(lambda e: None)
        self.assertFalse(ArchiveReceipt.objects.exists())

    def test_recovery_mismatch_keeps_pending(self):
        from django.core.management import call_command, CommandError

        self.readback(Body=BytesIO(b"wrong"))
        with (
            self.settings(LEDGERROOM_ARCHIVE_FACTORY=lambda: self.archive),
            self.assertRaises(CommandError),
        ):
            call_command(
                "ledger_archive",
                "recover",
                record=self.db.pending.get().pk,
                object_version="v1",
                apply=True,
            )
        self.assertTrue(self.db.pending.exists())
        self.assertFalse(ArchiveReceipt.objects.exists())

    def test_recovery_rechecks_local_event(self):
        from django.core.management import call_command, CommandError
        from unittest.mock import Mock

        backend = Mock()

        def inspect(event, version):
            self.db.records.update(body='{"qty":0}')
            return Receipt("example", key_for(event), version, self.until)

        backend.inspect.side_effect = inspect
        with (
            self.settings(LEDGERROOM_ARCHIVE_FACTORY=lambda: backend),
            self.assertRaises(CommandError),
        ):
            call_command(
                "ledger_archive",
                "recover",
                record=self.db.pending.get().pk,
                object_version="v1",
                apply=True,
            )
        self.assertTrue(self.db.pending.exists())
        self.assertFalse(ArchiveReceipt.objects.exists())

    def test_audit_detects_changed_content(self):
        from django.core.management import call_command, CommandError
        from io import StringIO

        self.stub.add_response("put_object", {"VersionId": "v1"}, self.put)
        self.readback()
        self.db.archive(self.archive)
        self.db.records.update(body='{"qty":0}')
        self.readback()
        output = StringIO()
        with (
            self.settings(LEDGERROOM_ARCHIVE_FACTORY=lambda: self.archive),
            self.assertRaises(CommandError),
        ):
            call_command("ledger_archive", "audit", stdout=output)
        self.assertIn("unverified", output.getvalue())
        self.assertNotIn("qty", output.getvalue())
        self.assertTrue(ArchiveReceipt.objects.exists())

    def test_head_must_match_get_version(self):
        args = dict(self.args, VersionId="v1")
        self.stub.add_response(
            "get_object", dict(Body=BytesIO(envelope(entry())), VersionId="v1"), args
        )
        self.stub.add_response(
            "head_object",
            dict(
                VersionId="v2",
                ObjectLockMode="COMPLIANCE",
                ObjectLockRetainUntilDate=self.until,
            ),
            args,
        )
        with self.assertRaises(Unverified):
            self.archive.inspect(entry(), "v1")

    def test_archive_format(self):
        from pathlib import Path
        from unittest.mock import Mock
        from ledgerroom.django.recovery import _write

        golden = Path(__file__).with_name("golden")
        self.assertEqual(key_for(entry()), (golden / "key.txt").read_text())
        archive = Mock(bucket="example")
        data = (golden / "manifest.json").read_bytes()
        archive.read_version.return_value = (data, None)
        _write(archive, [{"size": 7}], None, 1)
        self.assertEqual(archive.client.put_object.call_args.kwargs["Body"], data)

    def test_expired_configuration_does_not_claim(self):
        self.archive.minimum_until = datetime.now(timezone.utc) - timedelta(days=1)
        with self.assertRaises(Unverified):
            self.db.work(archive=self.archive)
        self.assertEqual(self.db.pending.get().attempts, 0)

    def test_service_unavailable(self):
        self.stub.add_client_error(
            "put_object",
            "ServiceUnavailable",
            http_status_code=503,
            expected_params=self.put,
        )
        self.assertEqual(self.db.work(archive=self.archive)["paused"], 1)
        self.assertEqual(self.db.pending.get().attempts, 0)
