# Development changes

## [0.1.0b4](https://pypi.org/project/ledgerroom/0.1.0b4/) (2026-12-30)

- Verified the rehearsed b4 wheel against [AWS S3](docs/aws-sandbox.md). See the [eleven-round comparison](benchmarks/m46-50/README.md) for performance and retry trade-offs.
- Opt in to [prefetch](docs/prefetch.md) for individual sender callbacks. The default remains one claim per callback.
- Inspect queues and PostgreSQL storage with [ledger_diagnose](docs/diagnostics.md).
- Reuse JSON encoders for small events. Schema 1, migration 0010 and database defaults remain unchanged.

## 0.1.0b3 (unpublished candidate)

- Add bounded atomic imports to DjangoStore and MemoryStore. See [the import drill](docs/imports.md).
- Add DjangoStore.append_in_transaction for commands that abort on error.
- Combine PostgreSQL worker configuration checks and avoid ORM model construction during paged replay.
- Keep schema 1 and migration 0010. The rehearsed b3 wheel passed [AWS S3 verification](docs/aws-sandbox.md).

## 0.1.0b2 (unpublished candidate)

- Require Python 3.12+. Upgrade the interpreter before upgrading Ledgerroom.
- Add Event.from_payload and the read-only Event.payload view. The original constructor and schema 1 bytes remain supported.
- Combine PostgreSQL claims with leasing and fence acknowledgements by job ID and lease.
- Add opt-in DjangoStore.work_batch and ledger_outbox work --batch-size. Read [partial delivery](docs/batches.md) before using it.
- Apply migration 0010 with writers stopped. It replaces queue scheduling indexes. [Upgrade notes](docs/operations.md#migration-0010).
- The rehearsed b2 wheel passed [live AWS S3 verification](docs/aws-sandbox.md).

## 0.1.0b2.dev0 (development)

- Combine PostgreSQL revision, mode, event and queue checks in one warm write.
  Existing save receivers keep the ORM path. No schema changes.
- Compare both application workloads, queued delivery after a lost
  acknowledgement and PostgreSQL projection recovery in benchmarks/.
- The S3 result below applies only to the archived b1 wheel.

## 0.1.0b1 (unreleased)

- Add a manual S3 sandbox verification command. The archived candidate passed live verification.
- Fix editable imports beside a checkout named ledgerroom. Reinstall editable copies to regenerate the import path.
- Document Event fields and when to choose work or drain. No new database migration since 0.1.0.dev1 at fc227ca.

### Changes carried forward from development

- Check the candidate API and rehearse wheel upgrades, backup restoration and standalone Django adoption. No runtime or migration changes in this rehearsal.

- Add revision pages, resumable verified Django rebuilds, historical schema fixtures and queue diagnostics.
- Exercise maintenance history and refresh pinned downstream compatibility checks.

- Exercise named PostgreSQL WAL recovery against RustFS checkpoints and projection state.
- Add supervised outbox loops and optional best-effort PostgreSQL wakeups after commit.
- Use short SKIP LOCKED PostgreSQL claims and add an isolated comparison harness.
- Add an optional PostgreSQL event guard and runtime privilege report.
- Distinguish PostgreSQL event races, transaction aborts and unrelated integrity errors.
- Migration 0005 uses exact comparisons for MySQL identifiers. See SECURITY.md before upgrading.
- Freeze the six-field archive envelope and enforce its 64 MiB encoded limit at construction. Earlier oversized rows need separate handling before upgrading.
- Declare the Python API, make the retry helper private and verify installed wheels.
- The recovery projection takes a single-pass iterator. Existing schema 1 manifests and schema 2 pages remain readable.
- Migration 0006 adds shared outage pauses. Workers accept repeated record IDs for atomic redrive and finish active work on SIGTERM.
- Migration 0007 adds opt-in independent archive and sender jobs. Drain the previous mode before changing settings. Read docs/workers.md before upgrading.
- Migration 0008 records the outbox mode, per-record envelope schema and consecutive destination pauses. See docs/operations.md before upgrading.
