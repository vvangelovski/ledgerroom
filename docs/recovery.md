# Restore a ledger after database loss

The recovery point is the last trusted checkpoint. Each checkpoint names exact object versions, their sizes, digests and retention deadlines. A missing final event cannot be detected by revision order alone. The independent checkpoint records that the event should exist.

## Run the disposable drill

From the checkout with Python 3.12 and Podman, run

```sh
python -m pip install '.[django,s3]' 'Django~=5.2.0' -r examples/stock/requirements.txt
sh examples/archive/podman.sh drill
```

The [drill](../examples/archive/drill.py) uses loopback RustFS and a temporary SQLite file. It accepts no existing database path through the shell script.

1. Execute four Engineroom receipts across two workspaces. Archive them and write a base checkpoint and a linked increment.
2. Exit the writer process and unlink its temporary database.
3. In a fresh process, migrate an empty database, verify the checkpoint, restore the events and receipts and rebuild stock.
4. Recheck every receipt and ensure no deliveries were queued. The parent compares fingerprints of stock, events and receipts, including both balances (north 7 and south 10). The child receives the checkpoint reference only.

## Create a recovery point

Configure [the archive factory](archive.md#audit-and-recover-receipts). Pause application writes, finish all pending archive deliveries and stop the worker. Keep the source quiescent until the command finishes. Each event requires a verified archive receipt. The command checks per-stream revisions and writes a new locked object under `ledgerroom/checkpoints/v1/`.

```sh
python manage.py ledger_archive audit
python manage.py ledger_checkpoint create
```

Save the **digest, object version, count and bucket** in a trusted location independent of the application database. Keep the region, credentials recovery procedure and application migrations available separately. Never select a checkpoint solely by the newest object listing. Monitor retention on both the checkpoint and its events. Resume writes after saving the reference.

## Restore into an isolated database

Migrate a fresh target and keep writers and workers stopped. Configure the same bucket and retention policy. Supply the trusted values in place of the placeholders.

```sh
python manage.py ledger_checkpoint restore --database recovery --digest DIGEST --object-version VERSION
python manage.py ledger_checkpoint restore --database recovery --digest DIGEST --object-version VERSION --apply
python manage.py ledger_archive audit --database recovery
```

The first command validates without importing. The second verifies again, refuses occupied ledger tables and inserts events and receipts in one transaction without outbox delivery. Compare the count with the trusted reference before promoting the database. Investigate any missing version, changed bytes, retention failure or revision gap. No command clears a database.

## Application state and limits

The CLI restores ledger history only. For transactional projection use `restore(archive, digest, version, using="recovery", apply=True, project=callback)` from `ledgerroom.django.recovery`. The callback receives a single-pass iterator of ordered events and the database alias. Consume it inside the callback. Earlier development builds passed a tuple. Use that alias for every write and avoid external side effects. Exceptions roll back the import. Ledger record primary keys may change. Use tenant and event ID as durable identifiers.

The demo starts from zero, assumes fixed receiver assignments and uses explicit stock IDs. In a real application separately restore unrecorded data, permissions and sequences before allowing new writes. Events after the checkpoint, or data already missing before checkpoint creation, are outside the guarantee. Use an isolated transactional target. Online merging is unsupported.

## Incremental checkpoints

Use the digest and version from a previously trusted checkpoint in the same bucket. Pause writers and drain deliveries as for a full checkpoint.

```sh
python manage.py ledger_checkpoint create --base-digest DIGEST --base-version VERSION
```

The Python equivalent is `checkpoint(archive, base=previous_result)`. Keep the returned digest and version independently. Restore from those values with the same command used for a full checkpoint. A no-change run returns the prior reference.

Each new manifest page links to its parent's exact version and digest. Pages cover up to 500 new events each. The reader also accepts the original single-manifest format. The writer walks all prior pages and compares their entries to the local database in primary-key order, including receipt versions and deadlines. Changed or truncated prefixes fail. Only appended event bodies are fetched from storage during incremental creation. A successful increment does not prove older event objects remain available. Keep auditing and scheduling full restore drills.

Keep every parent version and every event version available and protected for the full recovery window. Adding a page does not extend earlier retention. A missing parent invalidates dependent checkpoints. Create a periodic full checkpoint without base flags to start a new manifest chain. This still references existing event versions. Failed creates can leave unreferenced, locked pages in storage.

## Resource requirements

Recovery verifies the manifest chain and streams events into a private temporary SQLite database before importing in batches in one target transaction. It uses the system temporary directory. Use a protected volume with space for plaintext event bodies, metadata, indexes and journals. Normal exit removes temporary files. Account for crash cleanup and target transaction logs. Even dry runs need staging space.

Limits are 8 MiB per manifest page and 64 MiB per encoded event. A restore batch ends at 500 rows or after reaching 4 MiB of body text, whichever occurs first. One large event can exceed the batch threshold. Checkpoint creation reads up to 500 local rows at a time. Projection memory depends on your callback. The stock example retains one balance per stream.

## Reproduce the local benchmark

Run `python -m examples.archive.benchmark --events 100000` from the checkout with Django and the s3 extra installed. The [benchmark](../examples/archive/benchmark.py) builds a disposable SQLite source and a separate empty SQLite target. A local SQLite blob table simulates versioned object responses. No credentials or cloud services are used.

One macOS run with Python 3.12 and Django 5.2 produced the following results. The workload used 100 streams and a 640-character text field per event. After seeding 90,000 records and adding 10,000, both checkpoint methods processed the same source.

| Phase | Elapsed seconds | Time in object fixture SQL, seconds | Event body reads |
| --- | ---: | ---: | ---: |
| Initial 90,000 | 4.952 | 0.809 | 90,000 |
| Incremental | 3.409 | 0.095 | 10,000 |
| Full 100,000 | 5.418 | 0.921 | 100,000 |
| Dry run | 4.424 | 1.413 | 100,000 |
| Restore including verification | 9.381 | 2.061 | 100,000 |

All 100,000 records and receipts matched row for row after restore. Peak RSS across the entire process was 220.1 MiB. Object SQL time is included in elapsed time. Event read counts exclude manifest traffic. The incremental run read 180 prior pages and wrote and checked 20 new pages. The full run wrote and checked 200 pages. The fixture deduplicates identical keys. Seeding uses bulk inserts, so these numbers do not measure application write throughput. The elapsed times include no network latency and should not be used as S3 recovery estimates. Run the separate RustFS drill to exercise Object Lock and versioned reads.

## Verify local data against an independent checkpoint

```sh
python manage.py ledger_checkpoint verify --digest DIGEST --object-version VERSION
```

Supply the independently retained digest and version. For a consistent report, pause writers. This read-only check verifies the SHA-256 digest of every manifest page and the canonical event bytes of the corresponding local records in order. A missing or altered covered record fails the command. The JSON result separates verified events from later uncheckpointed rows. Those later rows have no integrity assurance from this reference.

This check reads manifest pages only from the archive. Use `ledger_archive audit` to inspect the archived event bodies and receipts themselves. A digest obtained from the same compromised source as the data cannot establish authenticity. Keep the trusted reference separately.

## PostgreSQL to MySQL recovery drill

From a checkout with Podman running, use a fresh Python 3.12 environment.

```sh
python -m pip install '.[django,s3]' 'psycopg[binary]' 'PyMySQL[rsa]'
sh examples/archive/podman.sh cross
```

The script starts disposable PostgreSQL 16, RustFS and MySQL 8.4 containers on loopback. It creates two linked checkpoints for 40 events across eight streams and two tenants. Each recovery phase runs in a fresh process without the source database credentials. The parent retains the original rows for comparison.

1. Redirect one event read to an absent object key. The real service must return 404 and the target must stay empty. Locked objects are left intact.
2. Kill the process after importing events and receipts inside the recovery transaction. The next process checks that MySQL rolled it back.
3. Restore from the trusted anchor, verify the history, compare all event and receipt fields by logical identity, rebuild and verify all eight stock projections and check that no sender or archive jobs appeared.

The final JSON reports the time spent inside the successful restore call and peak resident memory of the recovery process through verification. It excludes database server memory. This small correctness check does not predict production downtime. Rehearse with representative volumes and account separately for provisioning, verification and rebuilding application state.

Run it on demand with the Resilience workflow. Never point these scripts at a live deployment.

## PostgreSQL backups and checkpoints

Stop writers and workers, preserve evidence and recover into an isolated
cluster. A physical backup with continuous WAL covers the database, including
business tables, job leases and snapshots. A checkpoint covers a specific
event prefix and archive receipts. Keep digest and object version independently.

| Situation | First step | Validate before reopening |
| --- | --- | --- |
| Usable backup and WAL | Restore to the selected point in time | Verify a trusted checkpoint at or before that point, then audit archived bodies |
| No trustworthy backup | Restore a trusted checkpoint into an empty migrated database | Rebuild projections and reconcile business data and external effects separately |
| Suspected tampering | Freeze writes and preserve the original | Verify trusted history, investigate differences and choose a clean recovery source |
| Events beyond a checkpoint | Recover a later trusted backup plus WAL or a later checkpoint | Identify the remaining uncovered interval |

A checkpoint newer than the recovery point should fail verification if it
contains absent events. Record that gap. A successful older verification
does not establish completeness. Run the following against the isolated alias:

```sh
python manage.py ledger_guard status --database recovery
python manage.py ledger_checkpoint verify --database recovery --digest DIGEST --object-version VERSION
python manage.py ledger_archive audit --database recovery
python manage.py ledger_projection verify NAME --tenant TENANT --stream STREAM --database recovery
python manage.py ledger_outbox stats --database recovery
```

Compare verified and uncheckpointed counts with the intended recovery point.
Investigate every uncovered row. If a snapshot is missing or stale, check the
source first, run ledger_projection rebuild with the same arguments and
--apply, then verify again. For dual mode inspect stats with --destination
archive and --destination send separately. Acknowledgments after the target
can disappear while provider effects survive. Reconcile by stable delivery
identity before releasing leases or restarting workers.

Run `sh examples/archive/podman.sh pitr` with the server and archive example
dependencies. Disposable PostgreSQL 16 and RustFS containers exercise a
physical base backup, WAL archiving, a named restore target before the second
acknowledgment and promotion on another port. The drill checks the guard,
one covered event, one uncovered event, a pending job at revision two,
rejection of a newer checkpoint and a verified projection. Temporary WAL
shares the source container for this test. Keep real backups and WAL in
independent storage and rehearse recovery with your own infrastructure.
