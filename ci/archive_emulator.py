"""Run the existing versioned-object contract against an in-process S3 emulator."""

import os
from unittest.mock import patch
import boto3
import django
from django.core.management import call_command
from moto import mock_aws


def main():
    os.environ["DJANGO_SETTINGS_MODULE"] = "tests.settings"
    django.setup()
    with (
        mock_aws(),
        patch(
            "examples.archive.checks.local_client",
            return_value=boto3.client("s3", region_name="us-east-1"),
        ),
    ):
        call_command("test", "examples.archive.checks")


if __name__ == "__main__":
    main()
