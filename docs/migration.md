# Adopt Ledgerroom alongside existing history

Begin with one operation, such as requesting a repair. Decide who owns
the business row and which action creates a fact. Keep the current reader
available until you have reconciled the new stream and rehearsed rollback.

## Choose the boundary

| Current source | What to keep | First Ledgerroom event | Check before switching |
| --- | --- | --- | --- |
| django-simple-history | Existing snapshots, admin history and revert tools | An explicit repair request alongside the model save | Reverts and bulk edits may bypass the command. Decide which require a compensating event |
| django-pghistory | Triggers for direct SQL and bulk changes | A command carrying intent and actor context | Compare affected entity keys within the same transaction. Multiple row changes can represent one action |
| eventsourcing-django | Authoritative aggregates, original stream versions and subscriptions | A translated integration event at a durable subscription checkpoint | Preserve the source stream ID, version and original schema. Prove restart at the checkpoint |
| Custom outbox | Existing deduplication keys, pending jobs and failure records | The first command after a recorded cutover point | Drain the old sender or gate the new one. Verify exactly one owner per effect |

## Rehearse the switch

1. Restore a disposable copy. Choose a tenant, stream naming rule and cutover
   revision. If historical intent is unknown, start a new stream at revision 1
   with an explicit opening snapshot. Keep the old evidence queryable.
2. Write the new event in the business transaction on the same database alias.
   With separate databases use a durable relay and retry the same event ID.
   A process-local callback cannot bridge a crash between commits.
3. Keep the new sender isolated from production effects. Each import creates
   pending work. Test imports in a separate database or provide a receiver
   that explicitly recognizes historical records and records a no-op.
4. Run [the import exercise](imports.md) and [delivery drill](batches.md).
   Reconcile keys, business state, revision gaps and receiver effects. Include
   a duplicate, a failed save, a direct update and a stale command.
5. Stop the old producer at a recorded boundary, drain or quarantine its pending
   work, reconcile again and enable one sender. Monitor pauses, oldest job
   age and dead letters. Keep the old reader during the observation window.

## Roll back without losing evidence

Stop the new sender first. Export the accepted event IDs and receiver effects
since cutover. Account for commands accepted only on the new path before
resuming the previous producer. Preserve external idempotency keys across the
switch. A database restore cannot undo an accepted external request. Run
[the recovery procedure](recovery.md) against a copy before changing production.

## Prove the cutover boundary locally

This self-contained rehearsal imports a snapshot and then a live repair
request. The receiver keeps a receipt for the opening snapshot without
contacting the supplier. It retries the live delivery after losing a reply.
Save the script and run it with Python after installing the core package.

```python
from ledgerroom import Event, MemoryStore
from ledgerroom.streams import iter_events

store = MemoryStore()
def fact(revision, identity, kind, data):
    return Event.from_payload(
        tenant="depot", stream="job/34", revision=revision,
        event_id=identity, kind=kind, payload=data,
    )

opening = fact(1, "cutover/34", "opening.v1",
               {"status": "inspected", "legacy_row": 928})
repair = fact(2, "command/551", "repair.requested.v1",
              {"status": "repair_requested"})
store.append_many([opening, repair])
store.append_many([opening, repair])

receipts = {}
for attempt in range(2):
    for event in iter_events(store, "depot", "job/34"):
        key = (event.tenant, event.event_id)
        if key not in receipts:
            receipts[key] = {
                "opening.v1": "historical",
                "repair.requested.v1": "notify",
            }[event.kind]

assert list(receipts.values()) == ["historical", "notify"]
assert store.read("depot", "job/34")[-1].payload["status"] == "repair_requested"
print("Two receipts, one notification intent")
```

The dictionary models a receiver's decision. In production, use a durable
unique key and commit the intent and receipt together. A notification sent
to another service still needs that service's own deduplication support.
