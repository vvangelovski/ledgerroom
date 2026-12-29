# Ledgerroom 0.1.0b1 on two Django applications

[Latest comparison of b4, three earlier betas and four controls](m46-50/README.md)

[Comparison of b3, both earlier betas and four controls](m39-45/README.md)

[Comparison of worker strategies and queue storage](m35-38/README.md)

[Updated M32–M34 comparison](m32-34/README.md) includes the optimized PostgreSQL path, durable delivery and million-row recovery. The figures below are the original baseline.

Ledgerroom's strongest measured result was handling ambiguous retries and missing
revisions together. PostgreSQL triggers led the history adapters on write speed.
The first performance target is reducing the extra database calls for a durable
append. No implementation changes were made for these results.

## What ran

Each application already records an Event. We kept that insert, authorization
and concurrency checks in every adapter. Maintenance used the Roomkit Job
model and apply function with optional rooms off. It ran inspect, request_repair,
inspect and approve. Procurement used the original Rooms lab 01 Flowroom submit
and act functions. Each low-risk €3,000 purchase went to finance under V2.
Submission was setup. Claim and approve were timed with four finance actors.

- **plain** reads the existing application Event table.
- **pg** uses django-pghistory 3.9.2 on Event inserts with context disabled.
- **simple** uses django-simple-history 3.13.0 registered on Event.
- **es** uses eventsourcing 9.4.6 with eventsourcing-django 0.6's
  DjangoApplicationRecorder, including its notification ordering lock.
- **ledger** uses the installed Ledgerroom wheel and default single outbox.
  Each event leaves a durable pending delivery. No workers run during timing.

Both stream adapters use the same post_save hook, revision and JSON body.
Maintenance passes the pre-update Job revision as the one-based event number.
Procurement includes the full evidence JSON. The synthetic data uses one tenant.
The hook assumes an outer transaction and the apps' attached model instances.
It is benchmark wiring, not a general integration recommendation. History
adapters copy model columns. Only Ledgerroom pays for a separate leased
delivery queue here. These comparisons measure the cost of each configuration
and cannot establish which is fastest at identical durability guarantees.

## Measurements

Five rotating rounds per adapter per application on one Mac with PostgreSQL
16 Alpine in Podman, CPython 3.12.16 and Django 5.2.20. Fresh database per
trial, four warmup cases, then 64 serial cases and 64 independent cases across
four threads including connection startup. 19,200 timed actions total.
All rollback and ordered action checks passed. Values are medians across rounds.
Latency percentiles are serial per action. SQL counts client execute calls in
a warm case including savepoints, excluding commit and trigger internals.
Read time covers one ordered action list per case, including JSON decoding
for streams. Extra storage is incremental pg_total_relation_size including
indexes for adapter tables divided by timed actions, excluding WAL and the
base application. Small samples and page allocation make this approximate.
Raw trials are in [results.jsonl](results.jsonl). Small differences, including
pg beating plain and ledger edging simple in procurement, are inconclusive.

### Maintenance

| Adapter | Serial/s | Four workers/s | SQL | p50 ms | p95 ms | Read ms | Extra B/action |
|---|---:|---:|---:|---:|---:|---:|---:|
| plain | 642 | 1332 | 3.00 | 1.54 | 1.76 | 0.367 | 0 |
| pg | 726 | 1363 | 3.00 | 1.37 | 1.58 | 0.365 | 224 |
| simple | 535 | 1023 | 4.00 | 1.84 | 2.19 | 0.314 | 256 |
| es | 457 | 855 | 7.00 | 2.16 | 2.63 | 0.363 | 384 |
| ledger | 331 | 661 | 8.75 | 2.99 | 3.60 | 0.395 | 496 |

### Procurement

| Adapter | Serial/s | Four workers/s | SQL | p50 ms | p95 ms | Read ms | Extra B/action |
|---|---:|---:|---:|---:|---:|---:|---:|
| plain | 543 | 908 | 4.50 | 1.75 | 2.61 | 0.325 | 0 |
| pg | 555 | 944 | 4.50 | 1.74 | 2.30 | 0.307 | 448 |
| simple | 321 | 694 | 5.50 | 3.07 | 3.80 | 0.299 | 448 |
| es | 380 | 669 | 8.50 | 2.52 | 3.59 | 0.350 | 672 |
| ledger | 323 | 509 | 10.50 | 3.05 | 3.68 | 0.470 | 896 |

## Failure probes

[Separate short runs](probes.jsonl) exercised both applications. Ignore their
timings. Every two-writer race produced one winner through the application's
own revision checks. Only pg among the added adapters captured both a direct
QuerySet update and bulk_create on the Event table. The probe enables an
additional update trigger for pg. Plain sees changed rows directly without
preserving their previous values.

On both apps Ledgerroom returned the same event on identical retry, rejected
a changed body for the same ID and refused a jump to revision 99. The tested
ES recorder raised a duplicate error on retry and accepted revision 99.
Higher-level domain code could add stricter rules. Model history tools have
no equivalent stream append in this test. Ledgerroom alone was tested for
delivery failure. A simulated connection outage paused work, a new connection
observed the pause, and the same event was delivered after a one-second pause.
This demonstrates recovery across reconnects, not exactly-once delivery.

## Next experiments

1. Reduce Ledgerroom's 5.75–6 extra SQL calls per action. Profile the mode
   lookup, predecessor check, savepoint and paired inserts. Target at most four
   extra calls without losing rollback, gap rejection or pending delivery.
2. Give each adapter an equivalent durable delivery worker. Measure drained
   throughput, backlog growth and time to recover after a worker crash.
3. Test long streams and retained storage separately. These short timelines
   cannot predict million-event replay or archive costs.

## Reproduce

Use a fresh Python 3.12 environment, Podman and the verified wheel described
in [release notes](../docs/aws-sandbox.md). Maintenance uses django-roomkit
at c40f856952636d49b8a3fbe2bac23f5f6ee7d42b. Procurement requires the
separate original rooms-lab.zip (SHA-256
b19b88609fb76f31fba34f6d14c2c4f86c462941ee982d528eb74b10fbbfcf8e).
The private prototype is not bundled here. Set PROCUREMENT to the extracted
directory containing decisionroom.py and flowroom/. Run from benchmarks/.

```sh
python -m pip install -r requirements.txt ../dist/b1-repro/*.whl
export MAINTENANCE=/absolute/path/to/django-roomkit/examples/maintenance
export PROCUREMENT=/absolute/path/to/rooms-lab
LAB=maintenance sh run.sh > local.jsonl
LAB=procurement sh run.sh >> local.jsonl
python summarize.py local.jsonl
for LAB in maintenance procurement; do
  LAB="$LAB" PROBES=1 CASES=8 ROUNDS=1 sh run.sh
done
```
