# Size a worker and diagnose slow delivery

Start with an arrival rate, a recovery deadline and a queue depth. Record the
oldest ready job's age as well as its count. A worker can drain new streams
while one customer waits behind a dead job.

## How quickly must we recover?

Suppose a supplier is offline for 20 minutes while 50 events arrive per
second. There are 60,000 jobs at recovery. To catch up within 10 minutes
while accepting new jobs, the receiver and workers together must sustain
150 **successful effects** per second. Run this local calculation with
your own numbers.

```python
from math import ceil

arrival = 50
backlog = arrival * 20 * 60
deadline = 10 * 60
required = arrival + backlog / deadline
# Replace this with a conservative measurement at your actual payload size.
per_worker = 40
workers = ceil(required / per_worker)
assert workers == 4
print(required, workers)
```

Four workers are a starting estimate. Run the four together. Include remote
latency, rate limits, retries, database connections and any per-tenant quota.
At 120 successful effects/s the same backlog takes about 857 seconds to
clear. If successes only match arrivals, the queue never catches up.

## Compare the two applications

[Read the paired trials](../benchmarks/m39-45/README.md) for Maintenance
and Procurement. The first comparison found 1,891 and 1,939 events/s with
four batch workers and a local receiver. A separate Maintenance round set
reached 2,192/s when the million-row benchmark was idle. The range matters
more than the best trial when planning an outage budget. Single-event
delivery was slower than the custom SQL control in both applications.

## Find the bottleneck

| Observation | What to measure | First experiment |
| --- | --- | --- |
| Producers wait on commits | SQL per action, WAL bytes, lock waits | Try [transaction-scoped append](imports.md) on commands that abort as a unit |
| Importing hundreds of rows takes seconds | Per-event round trips, payload bytes | Try groups of 50, 100 and 500, verify the same IDs and counts |
| Adding workers has no effect | Distinct ready streams, oldest blocked revision | Inspect dead heads and destination pauses before scaling |
| More retries after increasing batch size | Receiver p99 latency versus lease duration | Reduce size or extend the lease and verify deduplication |
| Replay memory rises with history length | Retained reducer state and page size | Iterate with a smaller page and persist [checkpoints](projections.md) |
| Disk usage stays high after draining | Live/dead tuples, relation sizes, autovacuum activity | Budget for reuse of allocated pages and measure a second fill cycle |

Batch callbacks may contain multiple tenants. A partial receiver success
can repeat on retry. Keep an idempotency key for each item. A single stream
contributes at most one head per claim. See [the failure drill](batches.md).

## Large PostgreSQL queues

A worker checks for incompatible jobs before delivery. In a single-outbox
installation, proving that there are no archive-only rows can scan the
whole pending table. Check a disposable copy first.

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT EXISTS (SELECT FROM ledgerroom_pending WHERE archive_only);
```

If this dominates startup, test a partial index in an application-owned
migration. The following statements run separately outside transactions.
Use a unique name and check the generated plan before adopting it.

```sql
CREATE INDEX CONCURRENTLY lr_archive_probe
ON ledgerroom_pending (record_id) WHERE archive_only;
```

To undo that experiment on the same database, after confirming index ownership, run

```sql
DROP INDEX CONCURRENTLY lr_archive_probe;
```

The [large backlog drill](../benchmarks/lab.py) compares the same predicate
with and without an index on a disposable database. It uses an ordinary
index build while idle. The lab measured the first 160 claims at each depth.
An empty index was 8 KiB. In dual mode it can cover almost every row and
the compatibility check looks for the opposite condition. Do not install
this automatically across deployments.

## Storage budget

Use realistic identifiers, Unicode, payload sizes and tenant skew. Measure
the record heap, indexes, both pending tables, receipts, WAL and backups
separately. For example, a measured 600 bytes/event at 50/s is about
2.59 GB/day before replicas and backups. At a receiver outage of 20 minutes
add space for 60,000 pending jobs per affected destination. Budget for
temporary migration space and restore drills too.

Short, stable identifiers can save space in both indexes and rows. Preserve
uniqueness across a tenant. Never truncate existing IDs, change the identity
of an archived fact or infer capacity from a synthetic two-byte body.
For failure handling use [the troubleshooting guide](troubleshooting.md).

## Test prepared statements on PostgreSQL

Start on a staging connection using Django with psycopg 3. Keep one worker
process alive long enough to reuse its connection. Compare the same workload
before and after setting these Django database options in a test settings
module. Preserve the existing options.

```python
options = DATABASES["default"].setdefault("OPTIONS", {})
options.update(server_side_binding=True, prepare_threshold=2)
```

This changes query handling for **every query on that alias**. Ledgerroom
never sets these options itself. Check your driver, connection pool and
application SQL together. Use a direct session for the first trial. Check
that the pool supports prepared statements before using it with transaction
pooling. Test a reconnect and a deployment. Restore the prior options and
recycle connections if latency or compatibility regresses.

Measure warm and cold latency separately. A warm plan can reduce repeated
planning costs. A generic plan can also perform poorly for uneven tenant
sizes. Compare p95 and p99 alongside medians. Do not infer the speed of a
business command from a profile of one SQL statement.

## Pick an experiment from the symptom

- High claim latency with short callbacks — compare [prefetch](prefetch.md)
  at 1, 4, 8 and 16. Keep the lease comfortably longer than the group.
- Excessive WAL during queue churn — collect [relation statistics](diagnostics.md).
  In the PostgreSQL 16 test a BRIN index with lower fillfactor reduced WAL
  but made the next retry lookup much slower. The default remains B-tree.
- High write latency — compare an ordinary savepoint with a command that
  owns the entire [atomic transaction](imports.md). Include conflict tests.
- A full history read dominates latency — use a bounded prefix or resume a
  [projection](projections.md). Separate JSON costs from SQL and network time.

## Compare with the applications

The [b4 study](../benchmarks/m46-50/README.md) reports serial action latency,
concurrent throughput and time until receivers accept queued events. Use
the same connection settings on both sides when comparing adapters.
