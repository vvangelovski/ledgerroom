# Diagnose a failed operation

Start by identifying the tenant, stream, event ID and destination. Keep
payloads and credentials out of incident tickets. Check whether the database
committed before attempting another business operation.

## The client lost the reply

If the event ID and original content are available, retrying the identical
append returns the same event. It does not requeue an acknowledged job.
Check the receiver's own receipt to find out whether it performed the effect.
If you generated a new ID after a timeout, stop and correlate with the
original command before trying again.

| Symptom | Inspect first | Safe next step |
| --- | --- | --- |
| `Collision` | Did the original ID have different content, stream or revision? | Recover the original event. Issue an explicit correction with a new ID if necessary |
| `Conflict` | Current head, gaps and concurrent writers | Re-read and revalidate the business action. Never just increment the revision |
| `RetryTransaction` | PostgreSQL serialization or deadlock abort | Retry the whole outer transaction with bounded retries and stable IDs |
| Changes absent after bulk update | Was an event explicitly appended? | Use explicit domain writes. For automatic SQL capture, see [alternatives](alternatives.md) |
| Empty result in another tenant | Actor permissions and trusted scope | Fix authorization or scope. Never enumerate tenants to find a match |

## Nothing reaches the destination

Run these read-only commands on the correct database. In dual mode add
`--destination send` or `--destination archive` to the outbox commands.

```sh
python manage.py ledger_mode
python manage.py ledger_outbox stats
python manage.py ledger_outbox dead
```

1. **Paused** — check provider status and authentication. An outage refunds
   attempts. Leave polling active so a later probe can resume work.
2. **Dead** — locate the earliest blocked revision. Resolve the cause,
   inspect external effects, then [preview redrive](workers.md#monitor-and-redrive).
3. **Delayed or leased** — compare the lease to actual callback duration.
   An expired lease can result in a duplicate. Inspect receiver deduplication
   before increasing concurrency.
4. **Ready but idle** — confirm the worker uses the producer's database,
   destination and settings. A successful exit can still contain retries.
5. **No pending row** — check the original transaction, queue mode, prior
   acknowledgements and any restore. Restoring history does not resend it.

## A batch was partly accepted

Treat the whole batch as unacknowledged. Compare receiver keys with the
original event IDs. Use a receiver that can recognize the successful subset.
If one record is malformed, isolate it with size 1 and investigate before
redrive. [Reproduce the partial failure locally](batches.md).

## Verification failed

Pause writes and preserve the original database and trusted checkpoint.
Start with [archive audit](archive.md#audit-and-recover-receipts) and a
[dry restore](recovery.md#restore-into-an-isolated-database). A newer
version under the same key is not a substitute for the version pinned
in a receipt. Escalate missing versions and unexpected bytes before
changing any independent reference.
