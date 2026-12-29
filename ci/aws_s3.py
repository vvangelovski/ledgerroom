"""Manual AWS sandbox check. No automatic credentials or writes by default."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
import re
import uuid

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from ledgerroom import Event, __version__
from ledgerroom.s3 import S3Archive, Unverified


class Owned:
    """Constrain even adapter reads and writes to the preflighted account."""

    def __init__(self, client, owner):
        self.client = client
        self.owner = owner

    def put_object(self, **kw):
        return self.client.put_object(ExpectedBucketOwner=self.owner, **kw)

    def get_object(self, **kw):
        return self.client.get_object(ExpectedBucketOwner=self.owner, **kw)

    def head_object(self, **kw):
        return self.client.head_object(ExpectedBucketOwner=self.owner, **kw)


def verify(client, bucket, owner, run_id, *, write=False):
    args = dict(Bucket=bucket, ExpectedBucketOwner=owner)
    if client.get_bucket_versioning(**args).get("Status") != "Enabled":
        raise Unverified("Versioning must be enabled")
    lock = client.get_object_lock_configuration(**args)["ObjectLockConfiguration"]
    rule = lock.get("Rule", {}).get("DefaultRetention")
    if rule and rule.get("Years") == 0:  # Moto includes an unused zero year count.
        rule = {k: v for k, v in rule.items() if k != "Years"}
    if lock.get("ObjectLockEnabled") != "Enabled" or rule != {
        "Mode": "COMPLIANCE",
        "Days": 1,
    }:
        raise Unverified("Require exactly one day of default COMPLIANCE retention")
    result = dict(package=__version__, run=run_id, status="preflight", written=False)
    if not write:
        return result
    archive = S3Archive(
        Owned(client, owner),
        bucket,
        minimum_until=datetime.now(timezone.utc) + timedelta(hours=23),
    )
    event = Event(
        "ledgerroom-sandbox", "probe", 1, run_id, "probe.v1", '{"synthetic":true}'
    )
    receipt = archive.store(event)
    retry = archive.store(event)
    verified = archive.verify(event, receipt)
    if retry != receipt or verified != receipt:
        raise Unverified("Retry or pinned read differs")
    result.update(
        status="verified",
        written=True,
        key=receipt.key,
        version=receipt.version,
        retain_until=receipt.retain_until.isoformat(),
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    auth = parser.add_mutually_exclusive_group(required=True)
    auth.add_argument("--profile")
    auth.add_argument("--github-oidc", action="store_true")
    for name in ("bucket", "region", "account"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--write-one-day-compliance", action="store_true")
    args = parser.parse_args()
    if args.github_oidc and (
        os.getenv("GITHUB_ACTIONS") != "true"
        or not all(
            os.getenv(key)
            for key in (
                "AWS_ACCESS_KEY_ID",
                "AWS_SECRET_ACCESS_KEY",
                "AWS_SESSION_TOKEN",
            )
        )
    ):
        parser.error("GitHub Actions temporary credentials required")
    if not re.fullmatch(r"[0-9]{12}", args.account) or not re.fullmatch(
        r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", args.bucket
    ):
        parser.error("Use a 12-digit account and simple dedicated sandbox bucket name")
    run_id = str(uuid.uuid4())
    try:
        session = boto3.Session(profile_name=args.profile, region_name=args.region)
        config = Config(
            ignore_configured_endpoint_urls=True, retries={"total_max_attempts": 1}
        )
        if args.region not in session.get_available_regions("s3"):
            parser.error("Choose a standard AWS S3 region")
        account = session.client("sts", config=config).get_caller_identity()["Account"]
        if account != args.account:
            raise Unverified("Unexpected caller account")
        client = session.client("s3", config=config)
        region = client.head_bucket(Bucket=args.bucket, ExpectedBucketOwner=account)
        actual = region.get("BucketRegion") or region["ResponseMetadata"][
            "HTTPHeaders"
        ].get("x-amz-bucket-region")
        if actual != args.region:
            raise Unverified("Unexpected bucket region")
        result = verify(
            client, args.bucket, account, run_id, write=args.write_one_day_compliance
        )
        print(
            json.dumps(dict(result, region=actual, provider="aws-s3"), sort_keys=True)
        )
    except (Unverified, BotoCoreError, ClientError) as exc:
        reason = str(exc) if isinstance(exc, Unverified) else type(exc).__name__
        if isinstance(exc, ClientError):
            reason = exc.response["Error"]["Code"]
        parser.exit(
            1,
            f"Probe {run_id} failed ({reason}). Check for a retained version before retrying.\n",
        )


if __name__ == "__main__":
    main()
