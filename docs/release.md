# Beta rehearsal

The current candidate is 0.1.0b4. Python 3.12 or newer is required. The rehearsed 0.1.0b4 wheel passed the [AWS S3 sandbox check](aws-sandbox.md).
**Publication is on hold** for maintainer approval. The rehearsal produces no release, tag
or upload. It tests a wheel built from a fresh source distribution.
Use a full Git checkout, Python 3.12, uv 0.13.8 and Podman. The SQLite run
does not need Podman.

```sh
sh ci/rehearse.sh
sh ci/rehearse.sh postgres
```

To include the [maintenance lab](https://github.com/vvangelovski/django-roomkit/tree/c40f856952636d49b8a3fbe2bac23f5f6ee7d42b/examples/maintenance),
check out Roomkit at c40f856952636d49b8a3fbe2bac23f5f6ee7d42b beside
Ledgerroom and run the following from Ledgerroom.

```sh
mkdir -p dist
LEDGER_ARTIFACTS="$PWD/dist/b4" LEDGER_ROOMKIT=../django-roomkit sh ci/rehearse.sh postgres
```

The script prints artifact hashes and removes temporary files and its
own PostgreSQL 16 container on exit. It uses Django 5.2.20. CI uses Docker.
The [contract](../ci/api.json) and executable examples run outside the
source tree. The maintenance suite installs the very same wheel in
a separate environment. Delivery uses local test doubles.

## Reproduce the wheel

Run `sh ci/candidate.sh /tmp/ledgerroom-build-1` and repeat with a new
directory. Compare the two wheels with `cmp`. The rehearsal does this
automatically before installing the candidate. Use a clean checkout of
the recorded commit. The builder pins setuptools for both steps, fixes
ZIP timestamps with SOURCE_DATE_EPOCH and sets UTC, a fixed hash seed
and a consistent umask. This applies to the wheel. The source tarball
can still contain build-time metadata.

Keep the successful rehearsal directory intact. Use a new directory for
each rehearsal. Compute the digest with `shasum -a 256 dist/b4/*.whl`
and supply it to both manual S3 runs. Release only the matching wheel.
Changing README.md can change wheel metadata, even without Python edits.
A different digest requires another rehearsal and live check.

## Upgrade paths exercised

| Starting commit | Starting migration | Candidate migration |
| --- | --- | --- |
| 8b5da3dda2d7d923b209e4762cb7be39608ea13e | 0010 | 0010 |
| 26ed0e1e3b09dbaa6a7db5a9a17f2f67bb0efa99 | 0010 | 0010 |
| e7b6e8d0e2b8ea0c6cd1ce483cc560b881c1a8c3 | 0007 | 0010 |
| c4e26f4dcdcc226556884f7f35e2a9187322a7f7 | 0009 | 0010 |

The last pre-beta checkout `fc227ca990e944334524c06c0cd0a1a63fab4cfb`
and the b1 source at 8d99e1a also exercise the 0009 to 0010 path. Set LEDGER_ARTIFACTS to a new
absolute directory to keep the tested wheel and source archive after success.

Historical builds have the same development version. Each gets its own
interpreter. The old wheel seeds two tenants sharing identifiers. The
candidate migrates, compares schema 1 bytes, checks retries, conflicts,
transaction rollback and projection replay, then drains pending deliveries.
The old wheel reopens a restored pre-upgrade backup and verifies the
original events and pending work. PostgreSQL uses pg_dump and pg_restore.
SQLite uses a file copy after database close. The drill covers a stopped
application, a single outbox and synthetic data. It makes no rolling
upgrade or live provider guarantee. MySQL has separate migration coverage.

## Operator decision

1. Stop writers and workers. Record the installed build, database schema,
   outbox mode, queue state and independent checkpoints. Rehearse restoring
   a backup to an isolated database before changing the original.
2. Run the [schema checks](schemas.md), apply migrations and run
   [health and replay checks](streams.md). Keep external delivery paused.
3. If validation fails, preserve diagnostic evidence. Restore the matching
   application and database backup together. Reconcile any later writes
   or deliveries before restarting. Reverting only the package can leave
   an incompatible schema. A backup cannot recall a sent message.
4. Resume writers and workers after validation. Watch retries and compare
   checkpoint evidence with the expected stream heads.

Before a public beta, review API changes and release notes and ask a
developer unfamiliar with Ledgerroom to follow the [lending tutorial](adoption.md).
Record setup time, errors and where help was required. Automated execution
does not measure independent adoption. Approve tagging and publication separately.
