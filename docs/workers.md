# Run the outbox

Stop old workers before applying migration 0004 with `python manage.py migrate`. Restart all producers and workers on the new version. Use the same destination and policy for all workers sharing a database. Each event has one pending row. Sending and archiving compete for that row.

## Configure one destination

Set `LEDGERROOM_ARCHIVE_FACTORY` as described in [archive setup](archive.md) or set `LEDGERROOM_SEND` to a callable or its dotted path. A sender accepts one Event, returns after success and raises on failure. The command refuses both settings together. Archive delivery requires USE_TZ.

```python
LEDGERROOM_SEND = "myapp.delivery.send"
LEDGERROOM_RETRY = {
    "attempts": 5,
    "lease_seconds": 60,
    "initial_seconds": 5,
    "max_seconds": 3600,
}
```

These are the defaults for the retry policy. Choose a lease longer than the maximum callback duration and configure network timeouts. Keep worker clocks synchronized. No heartbeat extends the lease.

```sh
python manage.py ledger_outbox work --limit 100
python manage.py ledger_outbox stats
python manage.py ledger_outbox dead
```

Schedule repeated batches. Each invocation exits after at most the requested number of claims or exhausted rows, or when no work is eligible. Use `--database ALIAS` for a separate database. Several processes can run on PostgreSQL or MySQL. Prefer one on SQLite. For Python callers use `store.work(send=send)` or `store.work(archive=backend)` outside transactions, optionally passing a RetryPolicy from ledgerroom.django.delivery.

## Delivery semantics

The first pending revision of each tenant and stream can be claimed. A conditional update assigns a random lease token. Delivery runs outside a transaction. Acknowledgment removes only a row with the matching token and commits any archive receipt in the same transaction. An expired lease permits another worker to reclaim the row. An older worker cannot acknowledge the new claim.

Delivery is at least once with retries and operator intervention. Consumers must deduplicate by tenant and event ID. A slow sender can still complete externally after its replacement. Enforce revision order at the destination if late duplicates matter.

Claims count toward the attempt limit even when a worker crashes. Callback failures delay retries by 5, 10, 20 and 40 seconds by default. The fifth failed attempt parks the row. A final crashed attempt is parked on a subsequent poll after expiry. Later revisions wait behind that row. Other streams can proceed. The older drain and archive helpers retain fail-fast behavior. Do not mix them with scheduled workers.

## Monitor and redrive

The work command emits JSON with delivered, retried, dead and lost counts. Lost means another operation superseded the claim. Handled delivery failures can yield a successful process exit. Alert on dead letters and repeated lost claims. Investigate database errors separately. An acknowledgment failure leaves the lease to expire.

Stats are approximate during concurrent writes. Total includes blocked rows. Ready counts eligible stream heads, including expired heads. Leased, delayed, expired and dead describe current queue state. These are gauges, not historical totals. Capture batch results externally for trends.

The dead command emits one JSON line per parked row with record ID, attempt count and timestamp. Inspect the destination and check for prior success before retrying. If an archive write succeeded, consider [recovering the receipt](archive.md) with workers paused.

```sh
python manage.py ledger_outbox redrive --record 42
python manage.py ledger_outbox redrive --record 42 --apply
```

The first command only checks eligibility. The second resets the attempt budget for that row and preserves archive failure history. The next poll can claim it.

## Outages and shutdown

Migration 0006 stores a pause per database and destination. With work(), raise DestinationUnavailable from ledgerroom.django.delivery for a shared outage. ConnectionError, TimeoutError and selected archive transport failures (including HTTP 503) also pause that destination. The worker releases its claim, refunds the attempt and returns paused=1. Workers already in flight can finish. Poll again after LEDGERROOM_RETRY's pause_seconds (default 60). Other errors follow normal per-event backoff. Expired S3 minimum deadlines fail preflight before the first claim.

Repeat --record to redrive a bounded list of dead letters atomically. The command handles SIGTERM on the main thread by finishing the active delivery and stopping before the next claim. Allow time for the callback to finish. A forced kill still relies on lease expiry.
