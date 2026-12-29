# M32–M34 · PostgreSQL comparison

[Generated tables](measurements.md) · [Writes](writes.jsonl) · [Fault probes](probes.jsonl) · [Delivery](delivery.jsonl) · [Recovery](scale.jsonl)

## What to prioritize

1. Keep the combined append. Against b1, four-writer throughput increased
   43.7% in Maintenance and 35.2% in Procurement. It improved in all five
   paired rounds for each app. Serial gains were 35.6% and 9.3%.
2. Prefer django-pghistory for automatic capture when the PostgreSQL trigger
   model fits. It led the added adapters on write throughput. Ledgerroom
   beat the ES recorder in both four-writer medians and trailed it with a
   single writer. A small median difference is not a general speed claim.
3. Optimize worker claims and acknowledgements next. The custom control
   drained over three times as many events per second as the native worker
   in both apps. A credible improvement must preserve ordered retries, lease
   fencing, dead letters and atomic queue insertion. Repeat the same receiver
   failure drill before accepting a faster implementation.

## M32 · Append inside a business transaction

The development build reduced the additional warm SQL calls from 5.75 to
3 in Maintenance and from 6 to 3 in Procurement. One SQL statement checks
the outbox mode, requires the preceding revision, writes the event and queues
its delivery. Django still issues a savepoint and release. Initialization,
conflicts, optional notifications and ORM listeners have different costs.

We ran the original [application protocol](../README.md) with the archived
beta added to each rotation. The harness used CPython 3.12.16, Django 5.2.20,
PostgreSQL 16 Alpine via local Podman, the pinned Roomkit maintenance app and
the separate Rooms lab 01 procurement prototype. Each of five rounds ran six
adapters against fresh databases. The 60 trials contain 23,040 timed actions.
The serial and four-thread phases use different objects. Threaded measurements
include opening connections. Trials share a machine, so small gaps may reflect
load or caching. These figures are local medians without significance tests.

The benchmark labels are plain Django, pg (django-pghistory), simple
(django-simple-history), es (eventsourcing-django), ledger (0.1.0b2.dev0)
and beta (0.1.0b1). Each keeps the application's original Event insert.
Only Ledgerroom writes a pending delivery during this first comparison.
The same application race, rollback and fault probes ran separately.
Direct updates and bulk inserts bypass the stream hooks. Choose trigger-based
capture when those writes must be recorded automatically.

The benchmark installed the following wheels. Subsequent README changes can
change package metadata. These hashes identify the runs, not a promised release.

| Build | SHA-256 |
|---|---|
| beta | `c62698872446929e96454bf891af6611daf38f145158422c6274010020bb9423` |
| ledger | `25b90c67558fa2a2b1ac6c547427bfe08e143b629b64be4bf55e768f489b3a0f` |

## M33 · Durable delivery

Each adapter must commit a delivery alongside its business data. Ledgerroom
uses its built-in worker. The other four use the same benchmark-only SQL
outbox in [delivery.py](../delivery.py). It stores payloads in PostgreSQL,
uses expiring leases, per-stream ordering, conditional acknowledgements and
a shared destination pause. It only implements the exercised failures.
Ledgerroom also maintains attempt budgets, backoff, dead letters and mode
checks. The control measures what a custom SQL implementation can do.
Its drain time cannot be credited to a particular history library.

Every trial checks that a rollback leaves no extra job. A simulated outage
pauses delivery across connections. The next failure interrupts the worker
after a receiver commit and before acknowledgement. We close its connection,
wait for the lease to expire and observe one duplicate attempt, with a single
durable effect at the idempotent receiver. This is an injected interruption,
not a process kill. The receiver uses a separate committed statement on the
same database. No remote service or exactly-once guarantee is involved.

Three rotating rounds per application and adapter then measure two serial
producer batches A and B, each with 32 cases. A single worker drains A,
four workers drain B. Producer time excludes case creation. The procurement
queue includes submission, claim and approval (96 deliveries). Maintenance
includes all four actions (128 deliveries). Timing includes starting the
worker pool and opening connections. Each run checks empty queues, receiver
cardinality and revision order. Failure delays are outside the throughput
measurements.

The [SQL profile](profile.jsonl) counts client execute calls on a warm
connection for one successful delivery with limit 1. This includes the sink
insert and excludes commit messages. Both apps needed nine calls in
Ledgerroom versus four in the control. Three Ledgerroom SELECTs validate
the queue mode once per worker invocation, so the difference narrows over
a long batch. The remaining path checks the pause, locks a job, updates
its lease, delivers, deletes the job and clears expired pause state.
Start by testing a combined claim and lease update. The profile alone cannot
attribute the full throughput gap to SQL.

## M34 · Large projections and recovery

[scale.py](../scale.py) takes one successful application timeline, copies
the selected history table layout with its indexes and expands it using
generate_series. It cycles the actual action payloads with new row IDs
and revisions. The 100,000-row fixture grows to 1,000,000 rows. This is
a synthetic, single-timeline layout test. It excludes business tables,
foreign keys, triggers, pending jobs, WAL and per-command validation.
The plain layout is the app Event table. The others are the extra history
tables alone. Do not add these figures to the M32 storage measurements.

A server cursor streams rows by ID and reconstructs action counts and an
ordered digest. Model history can read a narrow action column. Stream
adapters must decode JSON. This measures one projection, not complete
domain reconstruction or the speed of each library's high-level replay API.

The same PostgreSQL binary COPY procedure exports all columns in ID order to
a local temporary file. A separately retained SHA-256 checkpoint rejects a
wrong digest before import. Recovery rechecks the file and loads an empty
indexed table without reading the source. Re-export must match the original
digest byte for byte. Restore time includes the checksum and load, excluding
table creation and final verification. This single pass per size is a
recovery drill, not a cross-version backup recommendation, cloud retention
test or full system disaster recovery test. No AWS access is required.

On one million rows the Ledgerroom projection took 1.97 seconds in
Maintenance and 4.04 in Procurement. Both were faster than the ES recorder
layout, and slower than reading an action column directly. Ledgerroom's
indexed tables were the largest in each test. Recovery took 4.69 and
5.93 seconds respectively. Repeat the drill on deployment hardware
before setting operational targets.

## Reproduction

Use Python 3.12, Podman, the two app paths described in the [original
protocol](../README.md) and a clean virtual environment. Run from the
repository root. Set BETA_WHEEL to the archived wheel and PROCUREMENT to
the extracted private lab. Use an empty output directory. The public CI
runs compact maintenance fixtures only.

```sh
python -m pip install . -r benchmarks/requirements.txt
out=$(mktemp -d)
python -m pip install --no-deps --target "$out/beta" "$BETA_WHEEL"
export MAINTENANCE="$PWD/../django-roomkit/examples/maintenance"
export PROCUREMENT
for LAB in maintenance procurement; do
  export LAB
  BASELINE="$out/beta" sh benchmarks/run.sh >> "$out/writes.jsonl"
  PROBES=1 CASES=8 ROUNDS=1 sh benchmarks/run.sh >> "$out/probes.jsonl"
  DELIVERY=32 ROUNDS=3 sh benchmarks/run.sh >> "$out/delivery.jsonl"
  SQL_PROFILE=1 DELIVERY=4 ROUNDS=1 sh benchmarks/run.sh >> "$out/profile.jsonl"
  SCALE=100000,1000000 ROUNDS=1 sh benchmarks/run.sh >> "$out/scale.jsonl"
done
python benchmarks/report.py "$out" > "$out/measurements.md"
```

To verify the committed tables without the application checkouts, run
`python benchmarks/report.py | diff - benchmarks/m32-34/measurements.md`.
