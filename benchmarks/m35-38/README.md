# M35–M38 · Choosing a delivery strategy

[Measurements and ranges](measurements.md) · [Writes](writes.jsonl) · [Delivery](delivery.jsonl) · [SQL](profile.jsonl) · [Faults](probes.jsonl) · [Recovery](scale.jsonl) · [Indexes](indexes.jsonl)

Use single delivery to limit each retry to one event. Deduplicate every effect.
For independent streams and an idempotent receiver, try
[bounded batches](../../docs/batches.md). A retry can repeat a successful
effect in either mode. A single busy stream cannot fill a batch by itself.

## M35 · PostgreSQL claims

The worker now locks eligible stream heads with SKIP LOCKED, writes their
leases and returns their events in one statement. Another statement removes
only leases still owned by the worker. No database lock spans the callback.
The one-event profile fell from nine database calls to six including the
receiver. The shared SQL control takes four. Its smaller failure policy is
described in the [delivery protocol](../m32-34/README.md).

## M36 · Batches

Four-worker drain rates in events per second, median of three runs.

| Application | Previous | Single | Batch of up to 16 |
| --- | ---: | ---: | ---: |
| Maintenance | 448 | 898 | 2,154 |
| Procurement | 425 | 987 | 1,983 |

Both batch medians passed 1,200/s and exceeded the four custom control
medians. Single delivery still trails the controls. The first Maintenance
batch trial fell below target. Small queues and connection startup make
these results sensitive to load. Recheck on your own hardware and payloads.
The benchmark still commits one receiver insert per event. The SQL profile
limits work to one event, so it cannot show the amortized batch cost.

All 42 delivery trials checked rollback, a destination outage, one duplicate
attempt after a lost acknowledgement, receiver order and an empty queue.
These runs exercise a local receiver and short backlogs of 128 and 96 events.
A partial callback failure is tested separately in the tutorial and test suite.

## M37 · Scheduled jobs

At one million jobs with 1% scheduled, the scheduling index shrank from
7,110,656 to 245,760 bytes. The queue including indexes shrank 8.4%.
With every job scheduled, both layouts used the same space. These are
rebuilt PostgreSQL queue clones, excluding the event table and live churn.
The migration uses a partial index on PostgreSQL and SQLite. MySQL keeps
a full index. Plan for index rebuild time when upgrading a busy queue.

## M38 · Scope and reproduction

The [application protocol](../README.md) and [previous recovery drill](../m32-34/README.md)
define the fixtures and limitations. Every app retained its Event insert.
The four controls are Django alone (plain), django-pghistory (pg),
django-simple-history (simple) and eventsourcing-django (es). Their delivery
numbers measure the same custom outbox. The history packages do not supply
that worker. Only Ledgerroom pays for the pending queue in the writes table.
The 20 verified recovery runs cover indexed timeline copies at 100k and 1M
rows. They do not demonstrate a complete business database restore.

CPython 3.12.16, Django 5.2.20, PostgreSQL 16 Alpine, local Podman.
Benchmark builds predate final packaging and CLI changes. Release hashes
must be verified separately.

| Adapter | Wheel SHA-256 |
| --- | --- |
| previous (0.1.0b2.dev0) | `25b90c67558fa2a2b1ac6c547427bfe08e143b629b64be4bf55e768f489b3a0f` |
| ledger and batch (0.1.0b2) | `76de9fd9390458306facd4b231745e8a0c14c5b79449a944173603a881f7d3f7` |

From the repo root, install the candidate in a fresh environment alongside
[the pinned dependencies](../requirements.txt). Set MAINTENANCE and PROCUREMENT
as in the application protocol. Procurement requires the separate private lab.
Set BASELINE_DIR to the absolute directory containing the unpacked previous
wheel. Omit BASELINE to run without it. The report checks committed evidence
without either app.

```sh
python benchmarks/report.py benchmarks/m35-38 | diff - benchmarks/m35-38/measurements.md
python benchmarks/indexes.py
export M38=1
for LAB in maintenance procurement; do
  export LAB
  DELIVERY=32 BATCH=16 BASELINE="$BASELINE_DIR" ROUNDS=3 sh benchmarks/run.sh
  BASELINE="$BASELINE_DIR" ROUNDS=5 sh benchmarks/run.sh
  PROBES=1 ROUNDS=1 CASES=8 sh benchmarks/run.sh
  SQL_PROFILE=1 DELIVERY=4 BATCH=16 BASELINE="$BASELINE_DIR" ROUNDS=1 sh benchmarks/run.sh
  SCALE=100000,1000000 ROUNDS=1 sh benchmarks/run.sh
done
```
