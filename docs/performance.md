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
