"""Optional, stream-local materialized state. Reducers must be deterministic."""

import hashlib
import json
from dataclasses import dataclass
from threading import Lock
from typing import Callable, Protocol

from . import Store, wire


class StaleSnapshot(Exception):
    """The checkpoint no longer matches its source or a competing writer won."""


@dataclass(frozen=True)
class Snapshot:
    revision: int
    anchor: str
    body: str

    @property
    def state(self):
        return json.loads(self.body)


class Snapshots(Protocol):
    def load(self, key: str) -> Snapshot | None: ...
    def replace(
        self, key: str, previous: Snapshot | None, current: Snapshot
    ) -> None: ...


class MemorySnapshots:
    def __init__(self):
        self.rows = {}
        self.lock = Lock()

    def load(self, key):
        with self.lock:
            return self.rows.get(key)

    def replace(self, key, previous, current):
        with self.lock:
            if self.rows.get(key) != previous:
                raise StaleSnapshot("Concurrent projection update")
            self.rows[key] = current


def encode(value):
    body = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    if json.loads(body) != value:
        raise ValueError("Projection state must round-trip through JSON")
    return body


def digest(event):
    return hashlib.sha256(wire.envelope(event)).hexdigest()


@dataclass(frozen=True)
class Projection:
    name: str
    version: int
    initial: Callable
    reduce: Callable

    def key(self, tenant, stream):
        if type(self.version) is not int or self.version < 1:
            raise ValueError("Expected positive projection version")
        for part in (tenant, stream, self.name):
            if not isinstance(part, str) or not part or "\0" in part or len(part) > 128:
                raise ValueError("Invalid projection identity")
        return hashlib.sha256(
            encode([tenant, stream, self.name, self.version]).encode()
        ).hexdigest()

    def run(
        self,
        store: Store,
        tenant: str,
        stream: str,
        *,
        snapshots: Snapshots | None = None,
        batch=500,
        rebuild=False,
    ) -> Snapshot:
        """Fold a point-in-time prefix. Incremental batches save only completed state."""
        if (
            type(batch) is not int
            or batch < 1
            or type(self.version) is not int
            or self.version < 1
        ):
            raise ValueError("Expected positive batch and projection version")
        key = self.key(tenant, stream)
        old = snapshots.load(key) if snapshots is not None else None
        cursor = None if rebuild else old
        revision = cursor.revision if cursor else 0
        state = cursor.state if cursor else self.initial()
        anchor = cursor.anchor if cursor else ""
        page = getattr(store, "projection_page", None)
        history = store.read(tenant, stream) if page is None else None

        def read(offset, size):
            if history is not None:
                return history[offset : offset + size]
            return page(tenant, stream, offset, size)

        if revision:
            last = read(revision - 1, 1)
            if not last or last[0].revision != revision or digest(last[0]) != anchor:
                raise StaleSnapshot("Source no longer matches saved revision")
        if history is not None:
            ceiling = len(history)
        else:
            ceiling = store.projection_head(tenant, stream)
        if ceiling < revision or (old and old.revision > ceiling):
            raise StaleSnapshot("Source truncated")
        result = cursor or Snapshot(0, "", encode(state))
        while revision < ceiling:
            rows = read(revision, min(batch, ceiling - revision))
            if not rows or len(rows) > min(batch, ceiling - revision):
                raise StaleSnapshot("Missing source events")
            for event in rows:
                if (event.tenant, event.stream, event.revision) != (
                    tenant,
                    stream,
                    revision + 1,
                ):
                    raise StaleSnapshot("Unexpected event or revision gap")
                state = self.reduce(state, event)
                revision += 1
            result = Snapshot(revision, digest(rows[-1]), encode(state))
            if snapshots is not None and not rebuild:
                snapshots.replace(key, old, result)
                old = result
        if rebuild and snapshots is not None:
            snapshots.replace(key, old, result)
        return result
