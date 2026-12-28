# Archive pending events to S3

Experimental. Tested with botocore Stubber and SQLite. No live AWS validation yet.

Use a dedicated versioned bucket with Object Lock and default COMPLIANCE retention covering your required deadline. Check policy before sending data. Locked versions can incur storage costs throughout retention. Keep sensitive data out of test events. The adapter creates no buckets and changes no policies.

Install with `python -m pip install -e '.[django,s3]'`, enable USE_TZ and apply migrations. Configure a future ISO 8601 timestamp with an explicit offset in LEDGERROOM_MINIMUM_UNTIL. Use a stable deadline for a batch and its retries. The operator owns policy selection and renewal.

Run one worker outside database transactions. Choose either archive or drain for this outbox. They consume the same rows. Events already drained are excluded.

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
