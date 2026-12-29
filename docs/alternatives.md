# Choose a history model

Suppose a job changed from reported to repair requested. A snapshot can
tell you which columns changed. A business event can explain who requested
the repair, which inspection it concerned and why. Capture both if the
application has both requirements, and assign a clear owner to each.

| Starting requirement | Evaluate first | What to prove in the application |
| --- | --- | --- |
| Inspect and revert Django model versions | [django-simple-history](https://django-simple-history.readthedocs.io/en/latest/) | Check admin workflows and [bulk operations](https://django-simple-history.readthedocs.io/en/latest/common_issues.html) |
| Record changes from ORM, bulk writes and SQL on PostgreSQL | [django-pghistory](https://django-pghistory.readthedocs.io/en/latest/) | Test the selected triggers, database permissions and actor context |
| Build aggregates whose authoritative state is their event history | [eventsourcing](https://eventsourcing.readthedocs.io/en/stable/) | Prototype aggregate reconstruction and [read models](https://eventsourcing.readthedocs.io/en/stable/topics/tutorial/part4.html) |
| Add explicit events to existing Django writes, queue delivery and retain versions | [Ledgerroom adoption exercise](adoption.md) | Test the same transaction, a dropped reply and a restore |
| Only reconstruct one timeline already stored in a durable table | Keep the existing design as a baseline | Measure whether another copy or queue earns its cost |

## A fair evaluation

Choose an operation people repeat after a timeout. Run it against a disposable
database and observe the business row, event count, pending work and external
effects. Test the following cases separately.

- Roll back after appending and confirm no effect escapes.
- Repeat the identical event, then change its payload under the same ID.
- Race two writers and try a direct SQL update.
- Lose the reply after a receiver commit. Reconcile effects by stable key.
- Rebuild the read model from stored evidence and compare it with the original.

The [application benchmarks](../benchmarks/README.md) use both Maintenance
and Procurement. They compare specific configurations. The history packages
use an added SQL queue for the delivery comparison. Their measurements do
not describe a built-in queue. Ledgerroom does not automatically record
arbitrary SQL changes or supply actor authorization.

## Adopting an existing timeline

Keep the old reader while validating the new one against a copy. If the
old data only stores current state, record an opening snapshot with an
explicit cutover time. Do not invent actors, timestamps or intermediate
revisions. Turn on one authoritative writer at cutover. Reconcile before
retiring the old reader. For historical backfills, plan what happens to
each newly queued delivery before starting a worker.
