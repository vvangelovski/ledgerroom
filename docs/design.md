# Design decisions

## 001 — A small Python contract

Store exposes append, ordered read and capabilities. Each stream belongs to one tenant. The caller must authorize access. A frozen envelope carries normalized JSON text. A corrections workflow appends a compensating event. The original read() materializes a stream. Use [paged reads](streams.md) for long streams.

MemoryStore serializes writes within one instance. DjangoStore checks the predecessor and relies on unique constraints to resolve competing inserts. This assumes records remain append-only. See the [tested databases](api.md). Database lock errors can propagate. Retry transient failures at the outer transaction boundary using the original event ID. No global ordering is promised.

## 002 — Transactional delivery

Each Django append creates a pending row in the same transaction. A worker removes it after successful delivery. This provides at-least-once delivery with repeated drains. The fail-fast helpers stop on a callback error. [Leased workers](workers.md) defer failed rows and continue with other streams. Operators must monitor pending rows and retry failures. Optionally enable separate sender and archive queues with LEDGERROOM_DUAL_OUTBOX.

## 003 — Retention belongs to storage

Both adapters report worm=False. Direct database edits can corrupt history. The durable flag identifies a persistence adapter and assumes a persistent database configuration. The optional S3 archive records the exact version after checking content and retention. See [archive delivery](archive.md). A pending event has no archive guarantee.
