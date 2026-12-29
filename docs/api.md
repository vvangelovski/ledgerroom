# Beta API baseline

Version 0.1.0b4 is a prerelease. The [candidate contract](../ci/api.json)
records import paths, callable parameter names, order, defaults and keyword
boundaries. CI checks the installed wheel against this file. Changes require
an explicit review and changelog entry. During beta, preserve these call
shapes across patches. Introduce incompatible operations under new names
or versions. Review behavioral compatibility separately. Review the changelog before upgrading. The archive format is a separate compatibility commitment. Keep old readers and byte fixtures when adding formats.

| Import | Entry points |
| --- | --- |
| ledgerroom | Event, Store, MemoryStore, MemoryStore.append_many, Capabilities, Conflict, Collision, __version__ |
| ledgerroom.streams | Page, read_page, iter_events |
| ledgerroom.projections | Projection, Snapshot, MemorySnapshots, StaleSnapshot |
| ledgerroom.django.projections | DjangoSnapshots, inspect_projection, resume_rebuild |
| ledgerroom.schema | Registry, Family, Decoded, SchemaError |
| ledgerroom.django.store | DjangoStore, DjangoStore.work_batch, [append_many and append_in_transaction](imports.md) |
| ledgerroom.django.delivery | RetryPolicy, DestinationUnavailable, metrics, redrive |
| ledgerroom.django.recovery | checkpoint, restore, verify_local |
| ledgerroom.s3 | S3Archive, Receipt, Unverified |

Other helpers and ORM models are internal. Append returns the original event for an identical retry. Conflict means a stale or skipped revision. Collision means the tenant already used that ID for different content. Reads return tuples. Use exact, valid Unicode identifiers up to 128 characters. Caller input and the canonical schema 1 envelope are limited to 64 MiB. Use smaller events to fit database transport limits.

Tested locally with Python 3.12, Django 5.2, SQLite, PostgreSQL 16 and MySQL 8.4. MySQL requires utf8mb4_0900_bin. MariaDB is unsupported. Python 3.12 is the package minimum. Other combinations remain provisional.

For upgrade safety stop writers and workers before migrations, take a tested backup and resume with matching code everywhere. Do not assume rolling upgrades. Management commands use JSON output for [workers](workers.md), [archive operations](archive.md), [recovery](recovery.md) and [schema checks](schemas.md). Command failures exit nonzero. Handled worker failures are counters in a successful batch result.

## Event fields

The constructor accepts the six fields below in order or by keyword.

| Field | Python type | Meaning |
| --- | --- | --- |
| tenant | str | Namespace for streams and event IDs. The caller enforces access. |
| stream | str | Ordered history within that tenant, such as a reservation ID. |
| revision | int | Next sequence number within the stream, starting at 1 and below 2⁶³. |
| event_id | str | Stable ID unique within the tenant. Reuse for identical retries. |
| kind | str | Application-defined event type, such as `reserved.v1`. Use it to select a reducer. |
| body | str | JSON text. Construction normalizes whitespace and object key order. |

Use `Event.from_payload(tenant=..., stream=..., revision=..., event_id=..., kind=..., payload=...)`
to serialize JSON data. All parameters are keyword-only. Supply string
object keys and finite numbers. Use `Event(..., body=...)` for already
encoded JSON. In both forms, `body` is canonical JSON text.

`event.payload` returns a fresh recursively read-only value. Arrays become
tuples. Objects are read-only mappings (`frozendict` on Python 3.15,
`MappingProxyType` on earlier supported versions). Depend on the mapping
interface, not its concrete type. For a mutable copy use `json.loads(event.body)`.
Neither property upgrades historical schemas. Use [Registry](schemas.md)
to validate and convert older payloads.

 The four identifiers are
nonempty Unicode strings of at most 128 characters without NUL. The
[standalone tutorial](adoption.md) shows a transactional write.

## Sender work

`DjangoStore.work(send=callback, prefetch=1, limit=100)` keeps one claim
per callback by default. With prefetch from 2 through 128, individual
callbacks share a claim group and successful acknowledgements. Read the
[lease and crash contract](prefetch.md) before enabling it. Archives retain
single-item handling. [ledger_diagnose](diagnostics.md) inspects queue state.

## Settings and checks

| Setting | Meaning |
| --- | --- |
| LEDGERROOM_NOTIFY | Boolean, default false. E007 checks type. Enables PostgreSQL wakeups for ledger_outbox work --loop [--idle-seconds N]. |
| LEDGERROOM_REQUIRE_GUARD | Boolean, default false. E006 checks PostgreSQL triggers on explicit database checks. |
| LEDGERROOM_DUAL_OUTBOX | Boolean, default false. The database stores the selected mode. |
| LEDGERROOM_PROJECTIONS | Mapping from names to projection instances or dotted paths. |
| LEDGERROOM_SEND | Sender callable or dotted path accepting one Event. |
| LEDGERROOM_SEND_BATCH | Separate tuple callback selected by --batch-size. See [batch delivery](batches.md). |
| LEDGERROOM_ARCHIVE_FACTORY | Zero-argument factory or dotted path returning the archive adapter. |
| LEDGERROOM_RETRY | Keyword arguments for RetryPolicy. Values must be positive integers. |
| LEDGERROOM_SCHEMAS | Registry instance or dotted path for the compatibility scan. |
| LEDGERROOM_OUTAGE_EXCEPTIONS | List or tuple of specific sender exception classes or dotted paths. Defaults to empty. |

Use `python manage.py check --database default`. Errors E001–E004 identify invalid mode, retry settings, callbacks or outage exceptions respectively. E005 flags MySQL identifier collation drift. Checks do not authenticate to external services. The [operations guide](operations.md) describes ledger_mode and incident response.

Hosted CI targets Python 3.12–3.14 on Django 5.2, Python 3.12 on Django 6.0 and Python 3.14 and 3.15 on the latest compatible Django 6.x. Server and RustFS drills run on Python 3.12 with Django 5.2. Check the [workflow results](https://github.com/vvangelovski/ledgerroom/actions/workflows/tests.yml) for the exact commit.

### PostgreSQL append races

DjangoStore.append recognises unique violations on the event identity and
stream revision constraints. A visible identical retry returns the original
event. Under a fixed snapshot an invisible winner can cause Conflict even
for identical input. Retry from a new transaction and re-read the stream.
Other integrity errors propagate. A serialization failure or deadlock inside
append raises ledgerroom.django.store.RetryTransaction (an OperationalError).
Roll back and retry the entire business transaction with bounded backoff.
The caller owns the outer commit, which may still raise a driver-backed
OperationalError (40001 or 40P01) after append returns. Never retry arbitrary
database errors or repeat external side effects inside a retry loop.

Use ledger_guard status|install|remove [--database ALIAS] [--apply].
The ledgerroom.django.guard module provides status, install and remove,
each accepting using="default". Only the CLI defaults to dry run for
changes. See [operations](operations.md) for role and teardown requirements.
