# Restore a ledger after database loss

The recovery point is the last trusted checkpoint. Each checkpoint names exact object versions, their sizes, digests and retention deadlines. A missing final event cannot be detected by revision order alone. The independent checkpoint records that the event should exist.

## Run the disposable drill

From the checkout with Python 3.12 and Podman, run

```sh
python -m pip install '.[django,s3]' 'Django~=5.2.0' -r examples/stock/requirements.txt
sh examples/archive/podman.sh drill
```

The [drill](../examples/archive/drill.py) uses loopback RustFS and a temporary SQLite file. It accepts no existing database path through the shell script.

1. Execute four Engineroom receipts across two workspaces. Archive them and write a protected checkpoint.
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

The CLI restores ledger history only. For transactional projection use `restore(archive, digest, version, using="recovery", apply=True, project=callback)` from `ledgerroom.django.recovery`. The callback receives ordered events and the database alias. Use that alias for every write and avoid external side effects. Exceptions roll back the import. Ledger record primary keys may change. Use tenant and event ID as durable identifiers.

The demo starts from zero, assumes fixed receiver assignments and uses explicit stock IDs. In a real application separately restore unrecorded data, permissions and sequences before allowing new writes. Events after the checkpoint, or data already missing before checkpoint creation, are outside the guarantee. This prototype holds up to 64 MiB of encoded events and an 8 MiB manifest in memory, plus Python overhead. It requires an isolated transactional target. It does not support online merging or incremental backups.
