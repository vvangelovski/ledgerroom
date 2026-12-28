# Development API

The 0.1 development line can change. Review the changelog before upgrading. The archive format is a separate compatibility commitment. Keep old readers and byte fixtures when adding formats.

| Import | Entry points |
| --- | --- |
| ledgerroom | Event, Store, MemoryStore, Capabilities, Conflict, Collision, __version__ |
| ledgerroom.schema | Registry, Family, Decoded, SchemaError |
| ledgerroom.django.store | DjangoStore |
| ledgerroom.django.delivery | RetryPolicy, metrics, redrive |
| ledgerroom.django.recovery | checkpoint, restore, verify_local |
| ledgerroom.s3 | S3Archive, Receipt, Unverified |

Other helpers and ORM models are internal. Append returns the original event for an identical retry. Conflict means a stale or skipped revision. Collision means the tenant already used that ID for different content. Reads return tuples. Use exact, valid Unicode identifiers up to 128 characters. Caller input and the canonical schema 1 envelope are limited to 64 MiB. Use smaller events to fit database transport limits.

Tested locally with Python 3.12, Django 5.2, SQLite, PostgreSQL 16 and MySQL 8.4. MySQL requires utf8mb4_0900_bin. MariaDB is unsupported. The Python 3.10 package floor is separate from the Python 3.12 examples. Other combinations remain provisional.

For upgrade safety stop writers and workers before migrations, take a tested backup and resume with matching code everywhere. Do not assume rolling upgrades. Management commands use JSON output for [workers](workers.md), [archive operations](archive.md), [recovery](recovery.md) and [schema checks](schemas.md). Command failures exit nonzero. Handled worker failures are counters in a successful batch result.
