# AWS S3 release check

Status for 0.1.0b1 is **pending**. No live calls run on push, on a
schedule or during the release rehearsal. CI exercises the probe with
Moto. Record a live pass before tagging or publishing.

## Manual GitHub Actions check

Set repository variables AWS_REGION, S3_BUCKET and AWS_ROLE_ARN from the
sandbox stack outputs. Restrict the role to this repository's main branch
OIDC subject and the sts.amazonaws.com audience. Use Actions → Verify AWS S3
→ Run workflow on main. Start with preflight. Its session excludes PutObject.
Only choose write with explicit approval for the retained object and costs.

The run builds a wheel from the selected main commit, prints its SHA-256
and runs the probe in isolated Python. Record the commit, digest and run URL.
If the digest differs from the release wheel, verify that exact artifact
separately using the local steps below before release.

## Prepare the sandbox

Use an existing, dedicated, private AWS S3 general purpose bucket in the
same account as the selected profile. Require versioning, Object Lock and
default COMPLIANCE retention of exactly one day. Use a simple bucket name
without dots. Confirm the account's storage, request and lifecycle costs.
Avoid replication, notifications or lifecycle rules that interfere with
this test. Check how locked versions will be cleaned up after expiration.
Retention expiry alone does not remove them.

Use temporary credentials through an AWS profile. Allow the identity to
check its account, use HeadBucket (s3:ListBucket), read bucket versioning
and Object Lock configuration, and get current objects, specific versions
and retention metadata under ledgerroom/v1/. Only the write run needs
s3:PutObject there. Use default S3-managed encryption for this exercise.
The probe does not request deletion, bypass retention or change bucket policy.

## Verify the exact build

In a fresh virtual environment install the rehearsed local wheel and boto3.
Run from the repository root with the real profile, region, account and
bucket supplied through the four shell variables. No access keys in commands.

```sh
python -m pip install ./dist/0.1.0b1/ledgerroom-0.1.0b1-py3-none-any.whl 'boto3>=1.36,<2'
python -I ci/aws_s3.py --profile "$PROFILE" --region "$REGION" --account "$ACCOUNT" --bucket "$BUCKET"
```

The first run is read-only. Require status `preflight`. Check the target
again before the next step. The optional write creates a synthetic version
that cannot be deleted during compliance retention. The deadline observed
on the version is authoritative. Bucket policy changes during a run can
affect the actual retention. AWS charges may apply.

```sh
python -I ci/aws_s3.py --profile "$PROFILE" --region "$REGION" --account "$ACCOUNT" --bucket "$BUCKET" --write-one-day-compliance
```

Require exit zero, status `verified`, the expected package version and
region, a non-null version ID and a future retain-until timestamp. The
probe checks the returned bytes, retries the conditional write with the
same key and verifies the exact original version again. It does not try
to delete a version or attest to compliance. A failed run can leave a
locked object. Each new invocation uses a fresh event ID.

Keep the JSON receipt privately with the commit, wheel SHA-256 and UTC
run time. Publish only a redacted result. Recheck after rebuilding the
artifact or changing the archive adapter.

See [AWS Object Lock](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html)
and [conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html).
