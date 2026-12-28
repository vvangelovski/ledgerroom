"""Optional S3 archive with bucket-managed retention."""

import json
from hashlib import sha256
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from contextlib import closing
from botocore.exceptions import ClientError
from ledgerroom import Event


class Unverified(Exception):
    """Content, version or retention did not meet policy."""


@dataclass(frozen=True)
class Receipt:
    bucket: str
    key: str
    version: str
    retain_until: datetime


def envelope(event: Event):
    return json.dumps(
        dict(schema=1, event=asdict(event)), sort_keys=True, separators=(",", ":")
    ).encode()


def key_for(event):
    identity = json.dumps(
        [event.tenant, event.event_id], separators=(",", ":")
    ).encode()
    return "ledgerroom/v1/" + sha256(identity).hexdigest() + ".json"


class S3Archive:
    def __init__(self, client, bucket, *, minimum_until: datetime):
        if minimum_until.utcoffset() is None:
            raise ValueError("Use a timezone-aware retention deadline")
        self.client = client
        self.bucket = bucket
        self.minimum_until = minimum_until

    def store(self, event: Event) -> Receipt:
        if self.minimum_until <= datetime.now(timezone.utc):
            raise Unverified("Configure a future retention deadline")
        try:
            result = self.client.put_object(
                Bucket=self.bucket,
                Key=key_for(event),
                Body=envelope(event),
                ChecksumAlgorithm="SHA256",
                IfNoneMatch="*",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in ("PreconditionFailed", "412"):
                raise
            # Recover a previous write whose acknowledgement was lost.
            return self._check(event, None)
        version = result.get("VersionId")
        if not version or version == "null":
            raise Unverified("Missing version")
        return self._check(event, version)

    def inspect(self, event: Event, version: str) -> Receipt:
        """Read a specific existing version without writing to the archive."""
        if not version or version == "null":
            raise Unverified("Expected an exact version")
        return self._check(event, version)

    def verify(self, event: Event, receipt: Receipt) -> Receipt:
        if (
            (receipt.bucket, receipt.key) != (self.bucket, key_for(event))
            or not receipt.version
            or receipt.version == "null"
        ):
            raise Unverified("Wrong object")
        checked = self._check(event, receipt.version)
        if checked.retain_until < receipt.retain_until:
            raise Unverified("Retention shortened")
        return checked

    def _check(self, event, version):
        expected = envelope(event)
        body, receipt = self._read(key_for(event), version, len(expected))
        if body != expected:
            raise Unverified("Content mismatch")
        return receipt

    def read_version(self, key, version, limit):
        if not version or version == "null" or limit < 1:
            raise Unverified("Expected a bounded, versioned object")
        return self._read(key, version, limit)

    def _read(self, key, version, limit):
        args = dict(Bucket=self.bucket, Key=key)
        if version:
            args["VersionId"] = version
        response = self.client.get_object(**args)
        with closing(response["Body"]) as stream:
            body = stream.read(limit + 1)
            if len(body) > limit:
                raise Unverified("Object exceeds expected size")
        actual = response.get("VersionId")
        if not actual or actual == "null" or (version and actual != version):
            raise Unverified("Version mismatch")
        # Some compatible services only expose lock headers on HEAD.
        if (
            "ObjectLockMode" not in response
            or "ObjectLockRetainUntilDate" not in response
        ):
            response = self.client.head_object(
                Bucket=self.bucket, Key=args["Key"], VersionId=actual
            )
            if response.get("VersionId") != actual:
                raise Unverified("Retention version mismatch")
        until = response.get("ObjectLockRetainUntilDate")
        if (
            response.get("ObjectLockMode") != "COMPLIANCE"
            or not until
            or until < self.minimum_until
            or until <= datetime.now(timezone.utc)
        ):
            raise Unverified("Insufficient retention")
        return body, Receipt(self.bucket, key, actual, until)
