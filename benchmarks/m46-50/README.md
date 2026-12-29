# M46–M50 · Writes and single-event delivery

[Generated tables](measurements.md) · [Writes](writes.jsonl) · [Delivery](delivery.jsonl) · [Failure probes](probes.jsonl) · [Previous study](../m39-45/README.md)

## Results at default connection settings

| Four workers, median per second | Maintenance | Procurement |
| --- | ---: | ---: |
| b4 write actions | 1,090 | 763 |
| b3 write actions | 1,097 | 762 |
| django-pghistory write actions | 1,326 | 858 |
| b4 strict delivery | 872 | 1,029 |
| b4 individual callbacks with prefetch 16 | 2,310 | 2,071 |
| b4 tuple batches of 16 | 2,330 | 2,033 |
| Fastest custom outbox control | 1,723 | 1,588 |

Prefetch beat b3 strict delivery in all eleven paired rounds on each app. It exceeded the fastest control median by 34% and 30%. Procurement varied widely. These backlogs have independent streams and a local database receiver. A single stream cannot fill a group. Strict delivery remains below 1,600/s and Maintenance writes below 1,300/s. Write throughput was essentially unchanged from b3. Prepared statements improved strict delivery but had little effect on application writes. Choose prefetch only when the receiver can tolerate replay of a claimed group.

## What changed

- M46 measured warm SQL, planning time, cold connections and Python costs. Compare [b3](b3.jsonl) with [prepared b3](b3-prepared.jsonl) and [b4](default.jsonl) with [prepared b4](prepared.jsonl). History grows cumulatively across seed steps of 1k, 100k and 1M records. Only a small queue is active. The [experimental join](alternative.patch) and its [measurements](alternative.jsonl) remain research material.
- M47 kept the current append statement. The [write path experiment](paths.jsonl) measured median statement times around 0.42–0.45 ms across three strategies in an open transaction. The [encoding experiment](encode.jsonl) found a small gain from reusing JSON encoders on short events. This saves fractions of a microsecond. See [connection settings](../../docs/performance.md) for the separate database optimization.
- M48 adds [prefetch](../../docs/prefetch.md). A worker can claim up to 16 independent heads in this comparison, call the receiver once per event and acknowledge successes together. A crash before acknowledgement can replay more work. Use an idempotent receiver. Strict mode remains the default.
- M49 kept the index layout. In [27 churn samples](churn.jsonl), switching from B-tree at fillfactor 100 to BRIN at table fillfactor 75 reduced median WAL by about 21% but increased median lookup time over eightfold. Use [diagnostics](../../docs/diagnostics.md) before tuning a real queue.
- M50 repeats both application workloads, [replay](replay.jsonl), [contention](contention.jsonl) and [restart](restart.jsonl). The [one-hour run](soak.jsonl) used a development checkout with prefetch before the final encoder change. It paces eight tenant events per cycle and includes other local verification activity. It measures correctness over time, not peak capacity.

## Reading the tables

Each round rotates adapter order and creates fresh databases. All eleven trials count. Brackets show the spread after excluding one extreme at each end for display only. Wins count paired rounds with higher throughput. Prepared modes enable server-side binding and prepare_threshold=2 across the entire alias, including control adapters. Compare each against its matching control. Comparisons against b3 use its default connection settings.

Plain retains the application event table. The pg, simple and es rows use django-pghistory, django-simple-history and eventsourcing-django respectively. The [original protocol](../README.md) describes the capture differences. A trigger can observe direct updates that bypass application code. Ledgerroom records explicit events with stream revision checks. b1 and b2 use ordinary append, b3 and b4 use append inside the existing transaction. Ledger denotes b4.

Write rates count business actions per second with one or four writers. The percentiles summarize serial action times. Bytes measure added history and pending relation growth per action. Plain adds no such tables. The application event table is excluded throughout. Delivery production is serial in both runs, followed by one or four workers draining 128 Maintenance or 96 Procurement events. Finish percentiles measure elapsed time from pool start until each new receiver insert returns. They include waiting behind earlier jobs. Drain includes worker shutdown. Controls use the harness's custom outbox with fewer guarantees. Batch accepts a tuple, prefetch calls an individual receiver, and ledger claims one at a time. All use the same receiver table. The retry probe is outside timed drains.

## Reproduce

Use the [benchmark environment](../README.md) with Podman and PostgreSQL 16 Alpine. Measurements used macOS arm64, Python 3.12.16 and Django 5.2.20. Pin django-roomkit at c40f856952636d49b8a3fbe2bac23f5f6ee7d42b. Procurement needs the private lab. Omit it for a public rerun. Set B1, B2, B3 and B4 to absolute directories containing the respective unpacked wheels.

```sh
export M50=1 B1 B2 B3 PYTHONPATH="$B4"
for LAB in maintenance procurement; do
  export LAB
  ROUNDS=11 sh benchmarks/run.sh
  ROUNDS=11 DELIVERY=32 sh benchmarks/run.sh
  ROUNDS=1 PROBES=1 CASES=8 sh benchmarks/run.sh
done
export LAB_SOURCE="$B4"
LAB_ROWS=100000 BASELINE="$B3" sh benchmarks/lab.sh replay
for test in contention restart profile paths churn; do sh benchmarks/lab.sh "$test"; done
LAB_PREPARED=1 sh benchmarks/lab.sh profile
SECONDS_TO_RUN=3600 sh benchmarks/lab.sh soak
for src in "$B4" "$B3" "$B3" "$B4"; do PYTHONPATH="$src" python benchmarks/encode.py; done
python benchmarks/release_report.py | diff - benchmarks/m46-50/measurements.md
```

The last command checks the archived data offline. Timings vary across machines. Wheel SHA-256 values in version order follow.

```text
c48f6ee2c7a7e8b807d3f6804f8288f773de9e8fb02a22ebd93fd416b91c935c  dist/0.1.0b1/ledgerroom-0.1.0b1-py3-none-any.whl
9513b664a6786bc0d4082764e05a79684492678449c3f7182ea996223cea5d5d  dist/rehearsal-new/ledgerroom-0.1.0b2-py3-none-any.whl
0bcf3f8310814867596c8a80bd15d9a11d782c64ed88c01a7cd63f6d9da2263e  dist/b3/ledgerroom-0.1.0b3-py3-none-any.whl
44d972f5ebf647fbdf8812683dfeb5806c21b383c7fc4af506d4b5c1bf588f76  dist/b4/ledgerroom-0.1.0b4-py3-none-any.whl
```
