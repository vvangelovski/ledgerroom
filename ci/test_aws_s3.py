"""No network. Run inside moto with an isolated account."""

import unittest
from unittest.mock import patch

import boto3
from moto import mock_aws

from ci.aws_s3 import verify, Unverified


@mock_aws
class Probe(unittest.TestCase):
    def test_manual_gate(self):
        s3 = boto3.client("s3", region_name="us-east-1")
        bucket = "ledgerroom-synthetic"
        s3.create_bucket(Bucket=bucket, ObjectLockEnabledForBucket=True)
        args = (s3, bucket, "123456789012", "probe")
        for mode, days in [("GOVERNANCE", 1), ("COMPLIANCE", 2), ("COMPLIANCE", 1)]:
            s3.put_object_lock_configuration(
                Bucket=bucket,
                ObjectLockConfiguration={
                    "ObjectLockEnabled": "Enabled",
                    "Rule": {"DefaultRetention": {"Mode": mode, "Days": days}},
                },
            )
            if mode != "COMPLIANCE" or days != 1:
                with self.assertRaises(Unverified):
                    verify(*args, write=True)
        self.assertFalse(verify(*args)["written"])
        self.assertNotIn("Versions", s3.list_object_versions(Bucket=bucket))
        with patch.object(s3, "put_object", wraps=s3.put_object) as put:
            result = verify(*args, write=True)
            self.assertEqual(put.call_count, 2)
            for call in put.call_args_list:
                self.assertEqual(call.kwargs["ExpectedBucketOwner"], args[2])
                self.assertEqual(call.kwargs["IfNoneMatch"], "*")
        versions = s3.list_object_versions(Bucket=bucket)["Versions"]
        self.assertEqual([v["VersionId"] for v in versions], [result["version"]])

    def test_cli_refuses_unexpected_targets(self):
        import io
        from ci.aws_s3 import main

        session = boto3.Session(region_name="us-east-1")
        s3 = session.client("s3")
        bucket = "ledgerroom-sandbox"
        s3.create_bucket(Bucket=bucket, ObjectLockEnabledForBucket=True)
        command = [
            "probe",
            "--profile",
            "synthetic",
            "--bucket",
            bucket,
            "--region",
            "us-east-1",
            "--account",
            "123456789012",
            "--write-one-day-compliance",
        ]
        for index, value, reason in [
            (8, "000000000000", "caller account"),
            (6, "us-west-2", "bucket region"),
        ]:
            args = command.copy()
            args[index] = value
            with (
                patch("ci.aws_s3.boto3.Session", return_value=session),
                patch("sys.argv", args),
                patch("sys.stderr", new_callable=io.StringIO) as err,
            ):
                with self.assertRaises(SystemExit) as failure:
                    main()
                self.assertEqual(failure.exception.code, 1)
                self.assertIn(reason, err.getvalue())
        self.assertNotIn("Versions", s3.list_object_versions(Bucket=bucket))

    def test_oidc_requires_temporary_credentials(self):
        import io
        from ci.aws_s3 import main

        args = [
            "probe",
            "--github-oidc",
            "--bucket",
            "ledgerroom-sandbox",
            "--region",
            "us-east-1",
            "--account",
            "123456789012",
        ]
        with (
            patch("sys.argv", args),
            patch.dict("os.environ", {"GITHUB_ACTIONS": "true"}, clear=True),
            patch("sys.stderr", new_callable=io.StringIO) as err,
            patch("ci.aws_s3.boto3.Session") as session,
        ):
            with self.assertRaises(SystemExit):
                main()
            session.assert_not_called()
            self.assertIn("temporary credentials required", err.getvalue())
            with patch.dict(
                "os.environ",
                dict.fromkeys(
                    ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"],
                    "test",
                ),
            ):
                session.return_value.get_available_regions.return_value = []
                with self.assertRaises(SystemExit):
                    main()
                session.assert_called_once_with(
                    profile_name=None, region_name="us-east-1"
                )
