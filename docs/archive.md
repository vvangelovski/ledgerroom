# Archive pending events to S3

Experimental. Tested with botocore Stubber and a local RustFS server. The 0.1.0b1, 0.1.0b2, 0.1.0b3 and 0.1.0b4 candidates also passed a live S3 write, retry and pinned read in eu-north-1. Follow the [manual AWS sandbox check](aws-sandbox.md) before release.

Use a dedicated versioned bucket with Object Lock and default COMPLIANCE retention covering your required deadline. Check policy before sending data. Locked versions can incur storage costs throughout retention. Keep sensitive data out of test events. The adapter creates no buckets and changes no policies.

Install with `python -m pip install '.[django,s3]'`, enable USE_TZ and apply migrations. Configure a future ISO 8601 timestamp with an explicit offset in LEDGERROOM_MINIMUM_UNTIL. Use a stable deadline for a batch and its retries. The operator owns policy selection and renewal.

For the fail-fast example below run one worker outside database transactions. See [leased workers](workers.md) for concurrent delivery. In default mode choose either archive or drain. In [dual mode](workers.md#independent-archive-and-sender) they consume separate rows. Events already drained are excluded.

```python
import os
from datetime import datetime
import boto3
from ledgerroom.s3 import S3Archive
from ledgerroom.django.store import DjangoStore

archive = S3Archive(
    boto3.client("s3"),
    os.environ["LEDGERROOM_BUCKET"],
    minimum_until=datetime.fromisoformat(os.environ["LEDGERROOM_MINIMUM_UNTIL"]),
)
count = DjangoStore().archive(archive, limit=100)
```

The worker needs conditional writes, current and version-specific reads and access to retention metadata. Each key derives from tenant and event ID. Dedicate the prefix to one deployment. On a precondition failure the worker checks the existing object. Wrong bytes, missing version, insufficient retention or permission errors stop the batch. Investigate and rerun. A short retention policy can leave an existing object that continues to fail checks. Never discard pending rows to clear a failure.

A successful check records a receipt and removes the pending row in one database transaction. A receipt describes a past observation. To check again, read the exact version.

```python
from ledgerroom.django.models import ArchiveReceipt
from ledgerroom.s3 import Receipt

for row in ArchiveReceipt.objects.select_related("record").iterator():
    receipt = Receipt(row.bucket, row.key, row.version, row.retain_until)
    archive.verify(row.record.event(), receipt)
```

A newer version or delete marker may obscure a locked version. Retain and back up receipts. The local database remains editable. This check alone cannot establish completeness of history or regulatory compliance.

Pending rows record the count and last time of backend failures. Run migrations before upgrading workers. Exception messages are not persisted. See the [Backroom example](../examples/history/README.md) for read-only inspection.

## Audit and recover receipts

Install both the django and s3 extras. In Django settings set `LEDGERROOM_ARCHIVE_FACTORY = "myapp.archive.build_archive"`. Define a zero-argument factory in your application using the same storage configuration as your worker.

```python
import os
from datetime import datetime
import boto3
from ledgerroom.s3 import S3Archive

def build_archive():
    return S3Archive(
        boto3.client("s3"),
        os.environ["LEDGERROOM_BUCKET"],
        minimum_until=datetime.fromisoformat(os.environ["LEDGERROOM_MINIMUM_UNTIL"]),
    )
```

Run `python manage.py ledger_archive audit` with an operator account that can read every tenant in the selected database. Both actions accept `--database ALIAS`. The audit reads each receipted version and may incur storage request and retrieval charges. If GET omits retention headers, the adapter requests HEAD on that same version. No object is uploaded or deleted.

Each issue produces one JSON line with the local record primary key and status. A final counts line precedes a nonzero exit if issues exist. Counts include findings, so one row may contribute to multiple counters.

| Finding | Next action |
| --- | --- |
| pending or failed | Check worker health and whether an upload completed without acknowledgment. |
| untracked | Check whether a different consumer drained the event. |
| inconsistent | Investigate a receipt and pending row coexisting. |
| revision_gap | Inspect the missing stream revision before relying on replay. |
| unverified | Compare event content, object version and retention policy. |
| verification_error | Check connectivity, permissions and object existence. |

The audit covers the archive queue only. A scan starts from local rows. It cannot detect an entirely deleted stream, a missing tail or remote-only objects. Concurrent deliveries may change the result. A summary with no rows gives no evidence of coverage.

### Repair one lost acknowledgment

Pause all workers. Confirm the pending record ID from the audit and the exact version ID from the storage provider. Check the intended bucket and database. Replace the sample values.

```sh
python manage.py ledger_archive recover --record 42 --object-version VERSION_ID
python manage.py ledger_archive recover --record 42 --object-version VERSION_ID --apply
python manage.py ledger_archive audit
```

The first call verifies bytes, version and retention without writing. The second repeats verification, checks the event again and atomically replaces the pending row with a local receipt. It cannot repair missing bytes or replace an existing receipt. If no upload occurred, use the regular worker. Resume the worker when done.

### Disposable integration test

From a checkout with the django and s3 extras installed, run `sh examples/archive/podman.sh`. It uses a pinned RustFS image, random credentials and a loopback port. The test attempts deletion of a protected test version, writes a second version and recovers the original without uploading a third. The container is removed on exit. This exercises one compatible implementation and does not certify AWS or regulatory compliance.
