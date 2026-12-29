# M39–M45 · Write, deliver and recover

[Generated tables](measurements.md) · [Action timings](writes.jsonl) · [Delivery](delivery.jsonl) · [SQL profiles](profile.jsonl) · [Failure probes](probes.jsonl) · [Recovery](scale.jsonl)

## Findings and open targets

| Milestone | Result | What remains |
| --- | --- | --- |
| M39 | Warm transaction-scoped append added one SQL call. Maintenance reached 1,116 actions/s with four writers, up 16.6% over b2. Procurement reached 698, up 3.5%. | Below the Maintenance target of 1,300. Trigger capture led both workloads. Procurement ranges overlap heavily |
| M40 | A single worker call fell from six SQL calls to four including receiver insertion. Four-worker batch medians reached 1,891/s and 1,939/s. | Single-event medians of 743/s and 956/s missed 1,600. Procurement single delivery regressed 2.8% against b2 in this sample |
| M41 | Bounded groups of 500 reached 36,026 events/s versus 1,711 one at a time in an outer transaction. | This 21× result only applies to contiguous new segments. Mixed retries can fall back to individual appends |
| M42 | Short keys reduced record and index allocation by 29.7% on the million-row fixture. | No automatic savings on unchanged business keys. Application storage per action was unchanged from b2 |
| M43 | Paged replay improved 1.80×. Traced peak allocation dropped 44%. Full projection time fell from 1,029 to 603 ms. | Below the 2× replay goal. Resume time changed little |
| M44 | Hot-stream races, restart, payload tests and sampled backlogs passed. An optional single-mode index reduced the million-job median from 26.8 to 2.8 ms per 16 jobs. | The exercise sampled queue heads. Sustained saturation and a complete million-job drain remain untested |
| M45 | Both application comparisons include matching b2 batch runs. Every timeline copy restored successfully. | [Live S3 verification](../../docs/aws-sandbox.md) passed for the recorded b3 wheel. Publication remains pending |

The four-worker batch medians exceeded the fastest custom control by 36%
in Maintenance and 29% in Procurement. Maintenance had especially wide
variation while other tests shared the machine. A [separate repeat](repeat.jsonl)
uses the same seven rounds after the million-row recovery comparison
finished. A release rehearsal overlapped some repeat trials. The b3 batch
median in that repeat was 2,192/s, ahead of b2 at 2,044 and the fastest
custom control at 1,580. Single-event delivery reached 828/s. Both sets are shown.
Choose single delivery when retries must be isolated to one item, even when
the batch numbers look attractive.

## Which result applies?

| Question | Evidence | Important boundary |
| --- | --- | --- |
| Will an existing Django command slow down? | Seven rounds of writes in each app | Ledgerroom adds a durable job. History-only configurations do less work |
| Can the receiver keep up? | One and four workers with a committed receiver insert per effect | Same local PostgreSQL server. Remote latency is excluded |
| Can we import a spreadsheet atomically? | [500-event transaction trials](replay.jsonl) | Preconstructed events and no business model inserts |
| How large will our database be? | [Identifier layouts](storage.jsonl) and [queue depth](backlog.jsonl) | Synthetic data, new tables, different identifier lengths |
| Can we rebuild a projection? | [100,000-event replay](replay.jsonl) and [timeline copies](scale.jsonl) | A timeline copy does not restore an application |
| Does retry create another effect? | [Restart](restart.jsonl), [contention](contention.jsonl) and [paced exercise](soak.jsonl) | The receiver must deduplicate by stable key |

## How to read the tables

**plain** retains the existing application Event table. **pg** uses
django-pghistory. **simple** uses django-simple-history. **es** uses
eventsourcing-django's recorder. Each control uses the same hand-written
SQL queue for delivery only. Its drain speed measures that implementation.
It covers the exercised failure cases and lacks Ledgerroom's full retry
and dead-letter handling. See [dependencies](../requirements.txt),
[application wiring](../README.md) and [failure protocol](../m32-34/README.md).

**b1** and **b2** use their normal append. **ledger** is b3 with
`append_in_transaction` in the application's existing transaction. That
choice makes an append error abort the enclosing atomic block. Ordinary
`append` still uses its nested savepoint. **b2batch** and **batch** use
the b2 and b3 workers respectively with a maximum of 16 independent heads.
All modes commit one effect at a time. Fault delays are outside the timers.
Each delivery trial checks rollback, outage, a lost acknowledgement, exactly
one duplicate attempt in the drill, final effect count and stream order.
The one-item SQL profile includes receiver insertion and validation at
worker startup. Its savings amortize over a long drain.

Seven rotating rounds used fresh PostgreSQL databases per adapter. Median
throughput is reported alongside all observed extremes. For seven independent
continuous observations the interval from minimum to maximum is a 98.44%
distribution-free confidence interval for the population median
(1 − 2 × 0.5⁷). This shared Mac also ran a paced background test, and
some trials overlapped local recovery or integration checks. Independence
is uncertain. Treat the ranges as descriptive. They are neither bounds on
production throughput nor significance tests. Paired wins compare the same
round number. The seven writes rounds used the rehearsed wheel after the
initial source run. The delivery rounds used the rehearsed wheel after
serialization tuning. SQL profiles, fault probes and scale use matching
source. The earlier tuning runs are excluded from these tables.

## What the isolated tests measure

- **Bulk and replay.** Each paired write uses one outer transaction. The
  one-at-a-time case calls the transaction-scoped method 500 times. Bulk
  calls it zero times and inserts one contiguous segment. Readers alternate
  between b2 and b3 interpreters against the same 100,000-row stream.
  Both sum revisions, rebuild a units projection and resume at its head.
  Peak traced Python allocation is a separate pass over 500-event pages.
- **Storage.** Width 36 pads decimal identifiers with zeros. Width 0 stores
  the same numbers as short decimal strings. The record figure includes
  indexes. Queue storage is separate. WAL is a cluster position delta.
  Empty queue space can be reused. Never rewrite archived identifiers.
- **Backlogs.** Ten calls of 16 jobs sample the front of a queue with
  distinct streams. The optional partial index is installed second, so
  cache warmth can affect the comparison. Large payloads use repeated ASCII.
  Peak client RSS is cumulative and reported in bytes on this Mac.
- **Contention.** Each group races for one hot revision, then appends 32
  records per independent tenant. One writer wins the race. Drainers check
  each tenant's sequence. Worker counts are capped at 16. This is a short
  contention test. CPU utilization and starvation under sustained overload
  were not measured.
- **Recovery.** A disposable PostgreSQL container restarts after a sender
  exits after committing a receiver effect and before acknowledgement.
  A primary key makes receiver retries safe. The independent thirty-minute
  exercise runs one eight-tenant cycle per second and checks replay each
  cycle. It started on the development build before the final small-event
  serialization shortcut. It measures correctness under mixed activity.
  Separately, the timeline fixture verifies 100k and 1M rows for all five
  configurations in both applications.

## Reproduce

Use CPython 3.12, PostgreSQL 16 Alpine via Podman and a fresh environment.
Run from the Ledgerroom root. Obtain the application fixtures described
in [the original protocol](../README.md). Maintenance is public at
[Roomkit c40f856](https://github.com/vvangelovski/django-roomkit/tree/c40f856952636d49b8a3fbe2bac23f5f6ee7d42b/examples/maintenance).
The separate Procurement prototype is private. Set MAINTENANCE and
PROCUREMENT to the absolute fixture directories. Use an unpacked wheel
directory for each baseline. The b1 build used here has the same Python
package files as the separately rehearsed b1 with different packaging.

| Build | SHA-256 |
| --- | --- |
| b1 | `c48f6ee2c7a7e8b807d3f6804f8288f773de9e8fb02a22ebd93fd416b91c935c` |
| b2 | `9513b664a6786bc0d4082764e05a79684492678449c3f7182ea996223cea5d5d` |
| b3 | `0bcf3f8310814867596c8a80bd15d9a11d782c64ed88c01a7cd63f6d9da2263e` |

```sh
python -m pip install -r benchmarks/requirements.txt dist/b3/*.whl
export M45=1
for LAB in maintenance procurement; do
  export LAB
  B1="$B1_DIR" BASELINE="$B2_DIR" ROUNDS=7 sh benchmarks/run.sh
  B1="$B1_DIR" BASELINE="$B2_DIR" ROUNDS=7 BATCH=16 DELIVERY=32 sh benchmarks/run.sh
  B1="$B1_DIR" BASELINE="$B2_DIR" ROUNDS=1 BATCH=16 DELIVERY=4 SQL_PROFILE=1 sh benchmarks/run.sh
  PROBES=1 ROUNDS=1 CASES=8 sh benchmarks/run.sh
  SCALE=100000,1000000 ROUNDS=1 sh benchmarks/run.sh
done
BASELINE="$B2_DIR" LAB_ROWS=100000 sh benchmarks/lab.sh replay
for mode in restart storage contention backlog soak; do
  sh benchmarks/lab.sh "$mode"
done
```

For a quick check without containers, dependencies or private fixtures, run

```sh
python benchmarks/campaign.py | diff - benchmarks/m39-45/measurements.md
```
