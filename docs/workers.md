# Run the outbox

Stop producers and workers before applying migrations through 0010 with `python manage.py migrate`. Restart all producers and workers on the new version. Use the same mode and retry policy across each deployment. By default each event has one pending row.

New to the outbox? [Run a delivery in memory](first-delivery.md) before connecting a real destination.

## Default mode with one destination

Set `LEDGERROOM_ARCHIVE_FACTORY` as described in [archive setup](archive.md) or set `LEDGERROOM_SEND` to a callable or its dotted path. A sender accepts one Event, returns after success and raises on failure. In default mode the work command refuses both settings together. Archive delivery requires USE_TZ.

```python
LEDGERROOM_SEND = "myapp.delivery.send"
LEDGERROOM_RETRY = {
    "attempts": 5,
    "lease_seconds": 60,
    "initial_seconds": 5,
    "max_seconds": 3600,
    "pause_seconds": 60,
}
```

These are the defaults for the retry policy. Choose a lease longer than the maximum callback duration and configure network timeouts. Keep worker clocks synchronized. No heartbeat extends the lease.

```sh
python manage.py ledger_outbox work --limit 100
python manage.py ledger_outbox stats
python manage.py ledger_outbox dead
```

Schedule repeated batches. Each invocation exits after at most the requested number of claims or exhausted rows, or when no work is eligible. Use `--database ALIAS` for a separate database. Several processes can run on PostgreSQL or MySQL. Prefer one on SQLite. For Python callers use `store.work(send=send)` or `store.work(archive=backend)` outside transactions, optionally passing a RetryPolicy from ledgerroom.django.delivery.

For a destination that accepts multiple events, configure
`LEDGERROOM_SEND_BATCH` and pass `--batch-size 16`. This option never
reuses the single-event callback. See [the partial failure drill](batches.md)
before enabling it. For the default single queue, do not combine sender
work with archive delivery.

## Delivery semantics

The first pending revision of each tenant and stream can be claimed. A conditional update assigns a random lease token. Delivery runs outside a transaction. Acknowledgment removes only a row with the matching token and commits any archive receipt in the same transaction. An expired lease permits another worker to reclaim the row. An older worker cannot acknowledge the new claim.

Delivery is at least once with retries and operator intervention. Consumers must deduplicate by tenant and event ID. A slow sender can still complete externally after its replacement. Enforce revision order at the destination if late duplicates matter.

Claims count toward the attempt limit even when a worker crashes. Ordinary per-event failures delay retries by 5, 10, 20 and 40 seconds by default. The fifth failed attempt parks the row. A final crashed attempt is parked on a subsequent poll after expiry. Later revisions wait behind that row. Other streams can proceed. The older drain and archive helpers retain fail-fast behavior. Do not mix them with scheduled workers.

## Choose the callback boundary

A worker acknowledges the entire callback. Suppose it emails a customer, then calls a CRM and the connection times out. The next delivery starts at the email step again. A timeout can also mean the CRM applied the write and lost the reply.

| What happened | Worker behavior | What to check |
| --- | --- | --- |
| Callback returned normally | Acknowledges the event if the lease still belongs to this worker | Confirm the callback persisted or completed its work. A false return value still counts as success. |
| Ordinary event-specific exception | Backs off that event and eventually parks it | Inspect the failing event and earlier revisions of its stream. |
| Built-in `TimeoutError`, `ConnectionError` or `DestinationUnavailable` | Pauses that destination across streams and tenants on the database and refunds the attempt | Check provider health and reconcile uncertain writes before repeating side effects. |
| Worker died after a remote write | Another worker can retry after lease expiry | Look up the remote result using a stable operation identifier. |

For multiple independent effects, a callback can commit a local delivery plan and return. In one transaction, insert a unique parent keyed by tenant and event ID and its child jobs. On replay, reuse the original plan, even if it had no recipients. Give each child a stable destination and target identity. The application owns dispatch and reconciliation of these jobs. In this design, Ledgerroom's delivered count measures accepted plans.

See the [Mailroom comparison](https://github.com/vvangelovski/mailroom/tree/87c2e6a) for a runnable fault simulation. It uses synthetic data and requires no provider credentials.

## Monitor and redrive

The work command emits JSON with delivered, retried, dead and lost counts, plus `paused=1` during a destination outage. Lost means another operation superseded the claim. Handled delivery failures can yield a successful process exit. Alert on dead letters and repeated lost claims. Investigate database errors separately. An acknowledgment failure leaves the lease to expire.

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

## Independent archive and sender

To enable both destinations, stop producers, finish all legacy jobs including dead letters, stop workers, back up and migrate. Set these values consistently on every producer and worker. Apply the [offline mode change](operations.md) before restarting.

```python
LEDGERROOM_DUAL_OUTBOX = True
LEDGERROOM_SEND = "myapp.delivery.send"
LEDGERROOM_ARCHIVE_FACTORY = "myapp.archive.build_archive"
```

```sh
python manage.py ledger_outbox work --destination archive
python manage.py ledger_outbox work --destination send
python manage.py ledger_outbox stats --destination send
python manage.py ledger_outbox dead --destination archive
python manage.py ledger_outbox redrive --destination archive --record 42 --apply
```

Each new append commits two jobs with the event. Schedule both workers. Each owns its own leases, ordering, dead letters and outage pauses. The Python methods select the queue by the send or archive argument. For metrics and redrive pass destination explicitly. Record IDs can appear in both queues. Never change modes while jobs remain. A mixed deployment can strand jobs. If detected, stop producers and restore the previous configuration before draining. Enabling dual mode does not backfill existing events.

An archive checkpoint can complete while sender jobs are pending. It contains events and archive references only. Recovery does not recreate delivery obligations or acknowledgments. Retain separate delivery evidence and reconcile the destination after a disaster. The database-loss drill verifies that creating a checkpoint leaves sender jobs intact and that restore queues no duplicates.

## Worker baseline

Run `sh examples/history/podman.sh postgresql benchmark` with the example dependencies. A local PostgreSQL 16 Podman run acknowledged 500 events across 50 streams in 2.673 seconds (187 deliveries per second). One worker used a no-op callback. Setup and append time are excluded. Real network destinations add latency. Use a representative workload for capacity planning.

## Sender-specific outages

For a transport with its own exception hierarchy, configure a narrow set such as `LEDGERROOM_OUTAGE_EXCEPTIONS = ["myapp.transport.ServiceOffline"]`. Only sender callbacks use this extension. Do not include errors that indicate a malformed event. The worker logs a warning from ledgerroom.delivery after three consecutive pauses. See [operations](operations.md) for alerting and recovery.

See [individual callbacks with prefetch](prefetch.md) and the [read-only diagnostic command](diagnostics.md).

## Adaptive polling

For bursty traffic, try `python manage.py ledger_outbox work --loop --adaptive --idle-seconds 8`.
After draining work, the first empty poll waits up to 250 ms. Successive
empty polls double the delay up to eight seconds. Work or a notification
resets it. A destination pause uses the configured maximum and still checks
the pause deadline. This adds polls after a burst. Leave the flag off to
keep fixed idle polling. Use [capacity planning](performance.md) to tune
the maximum wait against your latency budget.

## PostgreSQL claims

PostgreSQL work locks eligible stream heads with FOR UPDATE SKIP LOCKED and
commits the lease before external I/O. Earlier jobs, even locked, dead or
delayed ones, block later revisions in that tenant, stream and queue.
SQLite and MySQL retain conditional updates. Both paths fence acknowledgments.

Run `LEDGER_BENCH_PAIR=1 sh examples/history/podman.sh postgresql claims`
for a disposable 20,000-event comparison (2,000 streams, four workers).
Historical results before the combined claim, arm64 Podman, PostgreSQL 16.16, one run per path with a no-op sender,
including worker startup, excluding seeding, with other local tests active:

| Claim | Deliveries/s | Median claim ms | p95 ms | Django SQL calls/delivery |
| --- | ---: | ---: | ---: | ---: |
| Conditional | 217.5 | 6.29 | 46.42 | 7.84 |
| Skip locked | 434.2 | 4.74 | 8.73 | 5.00 |

Both delivered every ID once in revision order in this exercise. These
figures do not predict external delivery speed or guarantee unique effects.
SQL counts use Django execute wrappers and omit driver-level commits.

For the 24-case matrix, run
`LEDGER_BENCH_EVENTS=500 sh examples/history/podman.sh postgresql claims`.
It prints EXPLAIN plans and compares 1/4/8 workers with and without an
extra partial available_at index, on healthy queues and queues with 20%
of streams blocked by dead letters or delayed retries. Omit both variables
for the slower 20,000-event matrix. In the 500-event run four-worker skip
locked throughput changed from 472 to 420/s (healthy) and 443 to 448/s
(mixed) with the extra index. Migration 0010 instead indexes non-null scheduling times when the backend supports partial indexes.

## Long-running workers

Run `python manage.py ledger_outbox work --loop --idle-seconds 30`
with the usual destination and limit options. Without --loop one batch runs.
The loop reports batches with activity as JSON, honours scheduled retries
and pauses and checks for SIGTERM every half second during idle waits.
Use a supervisor to restart workers after database or process failure.

Polling is the default. Set LEDGERROOM_NOTIFY=True on PostgreSQL producers
and workers with psycopg 3.2.4+ and session routing. Budget one extra
dedicated listener connection per worker. Use polling behind transaction
poolers. Workers subscribe before checking the queue and reconnect after
listener failure. Post-commit notifications use an empty ledgerroom_outbox
payload and add a round trip to successful writes. Failure or loss of a hint
leaves the durable queue intact. The idle timeout bounds normal polling
delay. Other backends always poll.
