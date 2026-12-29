# Ledgerroom handbook

A technician submits an inspection. Their phone loses the reply. Did the
repair request commit? Will retrying create another job? Can you rebuild
the timeline after a disk failure? These guides show where to answer
each question in a Python or Django application.

**Start here** — [Record an inspection and retry it](start.md) with no database,
then [prove a Django rollback](first-delivery.md) in SQLite. All examples use
synthetic data. You can run the tutorials without credentials.

## Pick the right tool

| What you need | Where to start |
| --- | --- |
| A business change and its event must commit together | [Add a ledger to an existing model](adoption.md) |
| A file import must succeed as a unit | [Import and retry](imports.md) |
| A production queue is growing | [Capacity planning](performance.md) |
| Another history library already owns the data | [Stage a migration](migration.md) |
| A single-event receiver needs more throughput | [Prefetch](prefetch.md) |
| A worker may crash after a successful external request | [Recover a partial delivery](batches.md) |
| A dashboard must catch up without reading every event again | [Projections](projections.md) and [paging](streams.md) |
| The meaning of a field changed last year | [Read multiple schema versions](schemas.md) |
| A worker is stuck or users see duplicate effects | [Read queue evidence](diagnostics.md) and [diagnose a failure](troubleshooting.md) |
| An operator needs evidence after database loss | [Archive versions](archive.md) and [restore from a checkpoint](recovery.md) |
| Audit every update, including direct SQL | [Compare capture strategies](alternatives.md) |

## What commits together?

Within one Django database transaction, your application saves a business
row and appends an event. Ledgerroom records the event and a pending
delivery. The worker sends only after the transaction commits. A successful
acknowledgement removes pending work. The event stays readable.

| Boundary | Ledgerroom checks | Application responsibility |
| --- | --- | --- |
| Command | Event identity, next revision | Authorization, request deduplication, validation |
| Database | Event and pending insert succeed together | Same database alias and transaction for the business write |
| Receiver | Lease ownership when acknowledging | Deduplicate by tenant and event ID, account for late arrivals |
| Archive | Version, bytes and retention deadline | Retention policy, credentials, independent checkpoint custody |

The core can run independently of Django. No other Rooms project is required.
An in-memory store disappears when the process exits. Django persistence
does not prevent privileged database edits. See [design](design.md) and
[security boundaries](../SECURITY.md).

## Reference and operations

- [API and compatibility](api.md) · [Worker settings](workers.md) · [Operations](operations.md)
- [Rehearse upgrades](release.md) · [AWS verification](aws-sandbox.md) · [Performance evidence](../benchmarks/README.md)
- [Documentation checks](documentation.md) · [Changes](../CHANGELOG.md)
