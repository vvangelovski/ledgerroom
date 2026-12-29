# AWS S3 release check

## Verified 0.1.0b4 wheel

On 2026-12-29, [cd5545f](https://github.com/vvangelovski/ledgerroom/commit/cd5545f)
passed [CI](https://github.com/vvangelovski/ledgerroom/actions/runs/52585672128),
[read-only preflight](https://github.com/vvangelovski/ledgerroom/actions/runs/52586193188)
and [live verification](https://github.com/vvangelovski/ledgerroom/actions/runs/52586376256)
in eu-north-1. Both AWS runs matched the rehearsed
`ledgerroom-0.1.0b4-py3-none-any.whl` SHA-256
`44d972f5ebf647fbdf8812683dfeb5806c21b383c7fc4af506d4b5c1bf588f76`.

The synthetic write, conditional retry and pinned-version read passed.
S3 reported COMPLIANCE retention until 2026-12-30 18:31:20.035 UTC.
Deletion and lifecycle cleanup remain untested. Repeat verification if the digest changes.

## Verified 0.1.0b3 wheel

On 2026-12-29, [8b5da3d](https://github.com/vvangelovski/ledgerroom/commit/8b5da3d)
passed [read-only preflight](https://github.com/vvangelovski/ledgerroom/actions/runs/52566073883)
and [live verification](https://github.com/vvangelovski/ledgerroom/actions/runs/52566238902)
in eu-north-1. Both builds matched the locally rehearsed
`ledgerroom-0.1.0b3-py3-none-any.whl` SHA-256
`0bcf3f8310814867596c8a80bd15d9a11d782c64ed88c01a7cd63f6d9da2263e`.

The synthetic event write, conditional retry and pinned-version read returned
identical receipts. S3 reported COMPLIANCE retention until 2026-12-30
16:41:22.240 UTC. Deletion and lifecycle cleanup were outside this test.
A different wheel digest requires a new check.

## Verified 0.1.0b2 wheel

On 2026-12-29, [26ed0e1](https://github.com/vvangelovski/ledgerroom/commit/26ed0e1)
passed [read-only preflight](https://github.com/vvangelovski/ledgerroom/actions/runs/52557832578)
and [live verification](https://github.com/vvangelovski/ledgerroom/actions/runs/52558020320)
in eu-north-1. Both workflows matched the locally rehearsed
`ledgerroom-0.1.0b2-py3-none-any.whl` SHA-256
`9513b664a6786bc0d4082764e05a79684492678449c3f7182ea996223cea5d5d`.

The synthetic event write, conditional retry and read of the pinned version
returned identical receipts. S3 reported COMPLIANCE retention until
2026-12-30 15:57:49.058 UTC. This check did not test deletion or lifecycle
cleanup. A changed wheel needs a new check.

## Archived 0.1.0b1 wheel

On 2026-12-29, Ledgerroom 0.1.0b1 at [8d99e1a](https://github.com/vvangelovski/ledgerroom/commit/8d99e1a)
passed [preflight](https://github.com/vvangelovski/ledgerroom/actions/runs/52523656672)
and [live verification](https://github.com/vvangelovski/ledgerroom/actions/runs/52523795208)
in eu-north-1. Both Linux jobs built the same wheel as the macOS
[release rehearsal](release.md). The SHA-256 of
`ledgerroom-0.1.0b1-py3-none-any.whl` was
`c62698872446929e96454bf891af6611daf38f145158422c6274010020bb9423`.

The write run stored one synthetic event, retried conditionally and read
the pinned version. All three receipts matched. S3 reported COMPLIANCE
retention until 2026-12-30 12:47:43.781 UTC. This check did not attempt
deletion or verify lifecycle cleanup. Earlier builds of the same version
with different hashes are outside this result. No live calls run on push,
on a schedule or during rehearsal.

## Manual GitHub Actions check

Set repository variables AWS_REGION, S3_BUCKET and AWS_ROLE_ARN from the
sandbox stack outputs. Restrict the role to this repository's main branch
OIDC subject and the sts.amazonaws.com audience. Use Actions → Verify AWS S3
→ Run workflow on main. Enter the locally rehearsed wheel SHA-256 in wheel_sha256. Start with preflight. Its session excludes PutObject.
Only choose write with explicit approval for the retained object and costs.

The run builds a wheel from the selected main commit, prints its SHA-256
and runs the probe in isolated Python. Record the commit, digest and run URL.
A mismatch stops the job before role assumption. Investigate the build
instead of substituting the runner digest. Use the same digest for write.
Public logs omit the object key and version ID.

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
python -m pip install ./dist/b4/ledgerroom-0.1.0b4-py3-none-any.whl 'boto3>=1.36,<2'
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

For local runs, keep the JSON receipt privately with the commit, wheel SHA-256 and UTC
run time. Publish only a redacted result. Recheck after rebuilding the
artifact or changing the archive adapter.

See [AWS Object Lock](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html)
and [conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html).
