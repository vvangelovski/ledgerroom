import os, time
from datetime import datetime, timezone, timedelta
from io import StringIO
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, EndpointConnectionError
from django.core.management import call_command
from django.test import TransactionTestCase
from ledgerroom.django.models import Pending, ArchiveReceipt
from ledgerroom.django.store import DjangoStore
from ledgerroom.s3 import S3Archive
from tests.test_core import entry


class LiveArchive(TransactionTestCase):
    def test_locked_version(self):
        client = boto3.client(
            "s3",
            endpoint_url=f"http://127.0.0.1:{int(os.environ['ARCHIVE_TEST_PORT'])}",
            region_name="us-east-1",
            aws_access_key_id=os.environ["RUSTFS_ACCESS_KEY"],
            aws_secret_access_key=os.environ["RUSTFS_SECRET_KEY"],
            config=Config(retries={"max_attempts": 0}, proxies={}),
        )
        for attempt in range(60):
            try:
                client.list_buckets()
                break
            except (EndpointConnectionError, ClientError, ConnectionError):
                if attempt == 59:
                    raise
                time.sleep(0.5)
        bucket = "ledgerroom-test"
        client.create_bucket(Bucket=bucket, ObjectLockEnabledForBucket=True)
        client.put_object_lock_configuration(
            Bucket=bucket,
            ObjectLockConfiguration={
                "ObjectLockEnabled": "Enabled",
                "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": 2}},
            },
        )
        db = DjangoStore()
        db.append(entry())
        backend = S3Archive(
            client, bucket, minimum_until=datetime.now(timezone.utc) + timedelta(days=1)
        )
        receipt = backend.store(entry())
        self.assertEqual(backend.store(entry()), receipt)
        args = dict(Bucket=bucket, Key=receipt.key)
        with self.assertRaises(ClientError) as error:
            client.delete_object(**args, VersionId=receipt.version)
        self.assertIn(
            error.exception.response["ResponseMetadata"]["HTTPStatusCode"], (403, 405)
        )
        client.put_object(**args, Body=b"newer unrelated version")
        with self.settings(LEDGERROOM_ARCHIVE_FACTORY=lambda: backend):
            opts = dict(
                record=Pending.objects.get().pk,
                object_version=receipt.version,
                stdout=StringIO(),
            )
            call_command("ledger_archive", "recover", **opts)
            self.assertTrue(Pending.objects.exists())
            call_command("ledger_archive", "recover", apply=True, **opts)
            self.assertEqual(ArchiveReceipt.objects.get().version, receipt.version)
            call_command("ledger_archive", "audit", stdout=StringIO())
        self.assertEqual(len(client.list_object_versions(Bucket=bucket)["Versions"]), 2)
