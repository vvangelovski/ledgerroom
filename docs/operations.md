# Operations runbook

Use the same settings and database alias on every producer and worker. Commands below use the default database. Pass `--database NAME` for another alias. Queue and archive commands inspect every tenant. Restrict shell access accordingly.

## Upgrade and mode changes

1. Stop producers. Drain workers and resolve dead letters if changing mode. Stop workers. Back up the database, retain the application build and preserve a verified checkpoint reference separately.
2. Apply `python manage.py migrate`. Migration 0008 labels existing rows as envelope schema 1 without rewriting payloads. It infers single or dual mode from outstanding jobs. If it detects mixed jobs it stops before adding tables. Preserve both queues and reconcile each ID against sender acknowledgments and archive receipts in an isolated copy before retrying. Never discard rows to force the migration.
3. Run `python manage.py check --database default` and `python manage.py ledger_mode`. Inspect configured_dual, stored_dual and pending. A null stored mode means the first successful append will bind it. To bind it explicitly or change it, set LEDGERROOM_DUAL_OUTBOX consistently and run `python manage.py ledger_mode --apply` with writers stopped and both queues empty. The command cannot infer whether external processes are stopped.
4. Run `ledger_schemas` if configured. Verify local history using a trusted checkpoint. Start one worker per destination, then enable producers. Monitor queue depth. Do not mix builds across the upgrade. If rollback is necessary, stop traffic and restore the matching backup and build. Reconcile external effects before resuming.

The persisted setting distinguishes single and dual mode. It cannot distinguish two different endpoints configured under the same mode. Keep deployment configuration under change control. A fresh recovery database also needs mode verification before traffic resumes.

## Migration 0010

Upgrade Python to 3.12 or newer first. Stop producers and workers and
take a backup. Budget an index rebuild on both queues. The migration
replaces scheduling indexes on PostgreSQL and SQLite with indexes of
non-null timestamps. MySQL retains a full index. PostgreSQL can block
concurrent writers during index creation. Rehearse on a copy to estimate
downtime. Event rows, identifiers and envelopes are unchanged.

Check `python manage.py showmigrations ledgerroom` for 0010 and compare
pending counts per destination with the pre-upgrade snapshot before resuming.
A rollback needs the earlier application and database backup together.

## Alerts and triage

- Poll `python manage.py ledger_outbox stats` at least once a minute. In dual mode run it separately with `--destination send` and `--destination archive`. Route warnings from the ledgerroom.delivery logger to your monitoring system.
- A paused destination refunds the current attempt. At three consecutive pauses the worker logs a warning. Inspect consecutive_pauses by destination. A successful delivery started after the pause expires clears the counter. A worker must poll again to detect recovery. If no jobs arrive the last count can remain visible.
- Alert on dead jobs, increasing queue depth without completions, repeated lost claims and expired leases. Check worker liveness, clocks, transport timeouts and callback latency before adjusting lease duration. Resolve the oldest blocked revision first. Use the [redrive procedure](workers.md) after checking for external successes.
- On identifier check E005 stop application access. Compare the actual MySQL columns with migration 0005. Back up before repairing. Recheck exact comparison and investigate earlier cross-tenant access. The database check runs when explicitly requested, not on every query.
- If a checkpoint verification fails, stop writes and preserve the source and independent reference. Run the archive audit and a dry restore into a separate database. Investigate missing or modified versions before promotion. Never replace the reference just to clear an alert.

## Retention and credentials

Monitor the configured minimum deadline and the earliest object and checkpoint expiry. Renew required provider retention before moving the minimum forward. Changing a setting cannot extend an existing lock. Rehearse exact-version reads with the new policy and check the entire chain. Do not retire a parent that a live recovery point needs.

For credential rotation provision the replacement through your secret manager. Verify scoped writes on a disposable prefix, version reads and retention metadata. Stop workers, switch credentials and restart. Audit, complete a test delivery, check the receipt and then revoke the old credential. Keep secrets out of command output.

## Recovery and sizing

Run the [recovery drill](recovery.md) after upgrades. Set a checkpoint schedule from the maximum acceptable loss window and measure restoration time against your recovery target. An incremental checkpoint reads all preceding manifest pages and only new event bodies. A full restore reads every manifest page and event body. Missing retention headers add a HEAD request per affected object. Include these requests, retrieval fees, temporary storage and locked versions in cost estimates. Back up sender state independently. Checkpoints do not recreate delivery obligations.

## Optional PostgreSQL event guard

After migrations, run `manage.py ledger_guard install --apply` as the
table owner. Omit --apply for a dry run. Use `ledger_guard status` as the
runtime role and check installed and role_restricted. Each command accepts
--database ALIAS. Enable LEDGERROOM_REQUIRE_GUARD after installation and
run `manage.py check --database default` during deployment. The check
enforces trigger presence and definition. Check role privileges separately.

Example grants for a fresh runtime role in the default schema, separate
from the owner, with no privileged memberships:

```sql
CREATE ROLE ledger_app LOGIN;
GRANT USAGE ON SCHEMA public TO ledger_app;
GRANT SELECT, INSERT ON ledgerroom_record TO ledger_app;
GRANT USAGE ON SEQUENCE ledgerroom_record_id_seq TO ledger_app;
GRANT SELECT, INSERT ON ledgerroom_outboxmode TO ledger_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ledgerroom_pending,
  ledgerroom_sendpending, ledgerroom_destinationpause TO ledger_app;
GRANT SELECT, INSERT ON ledgerroom_archivereceipt TO ledger_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ledgerroom_projectionstate TO ledger_app;
```

Keep schema creation and function ownership with trusted operators.
Reserve the ledgerroom_reject_change() function and ledgerroom_record_no_change
and ledgerroom_record_no_truncate trigger names for this command.
The guard blocks flush and test teardown. Install only on the intended
database. Use `ledger_guard remove --apply` as owner in a controlled
maintenance window and reinstall before resuming writes. Checkpoint
restore can insert into a guarded empty database.

For a physical restore, see [PostgreSQL backups and checkpoints](recovery.md#postgresql-backups-and-checkpoints)
before resuming workers.

## PostgreSQL append cost

With the mode row initialized, an append inside an application transaction
uses a savepoint, one data-modifying statement and a savepoint release.
The statement checks the configured outbox mode and predecessor, appends
the event and queues each required delivery using the returned record ID.
A mismatched mode fails closed. The first append initializes the singleton
mode through the ORM. Conflicts and retries can need additional queries.
Optional wakeups run after commit. Keep the normal migrations and privileges.

Django pre_save or post_save receivers on internal record or queue models
select the ORM path. SQLite and MySQL always use it. No migration or new
setting is required. See the [benchmark protocol](../benchmarks/README.md).
