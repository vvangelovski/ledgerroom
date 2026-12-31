"""Optional, stream-local materialized state. Reducers must be deterministic."""

import hashlib
import json
from dataclasses import dataclass
from threading import Lock
from typing import Any, Callable, Protocol

from . import Event, Store, wire
from ._projection_state import validate_state


class StaleSnapshot(Exception):
    """The checkpoint no longer matches its source or a competing writer won."""


@dataclass(frozen=True)
class Snapshot:
    revision: int
    anchor: str
    body: str

    @property
    def state(self) -> Any:
        return json.loads(self.body)


class Snapshots(Protocol):
    def load(self, key: str) -> Snapshot | None: ...
    def replace(
        self, key: str, previous: Snapshot | None, current: Snapshot
    ) -> None: ...


class MemorySnapshots:
    def __init__(self) -> None:
        self.rows: dict[str, Snapshot] = {}
        self.lock = Lock()

    def load(self, key: str) -> Snapshot | None:
        with self.lock:
            return self.rows.get(key)

    def replace(self, key: str, previous: Snapshot | None, current: Snapshot) -> None:
        with self.lock:
            if self.rows.get(key) != previous:
                raise StaleSnapshot("Concurrent projection update")
            self.rows[key] = current


def encode(value: object) -> str:
    body = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    if json.loads(body) != value:
        raise ValueError("Projection state must round-trip through JSON")
    return body


def _strict_body(state: object, revision: int) -> str:
    validate_state(state, revision)
    try:
        return encode(state)
    except (ValueError, RecursionError):
        raise ValueError(
            f"Projection revision {revision} at $: use JSON values that round-trip"
        ) from None


def digest(event: Event) -> str:
    return hashlib.sha256(wire.envelope(event)).hexdigest()


@dataclass(frozen=True)
class Projection:
    name: str
    version: int
    initial: Callable[[], Any]
    reduce: Callable[[Any, Event], Any]

    def key(self, tenant: str, stream: str) -> str:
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
        batch: int = 500,
        rebuild: bool = False,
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

        def read(offset: int, size: int) -> tuple[Event, ...]:
            if history is not None:
                return history[offset : offset + size]
            assert page is not None
            rows: tuple[Event, ...] = page(tenant, stream, offset, size)
            return rows

        if revision:
            last = read(revision - 1, 1)
            if not last or last[0].revision != revision or digest(last[0]) != anchor:
                raise StaleSnapshot("Source no longer matches saved revision")
        if history is not None:
            ceiling = len(history)
        else:
            paged: Any = store
            ceiling = paged.projection_head(tenant, stream)
        if ceiling < revision or (old and old.revision > ceiling):
            raise StaleSnapshot("Source truncated")
        strict = isinstance(self, StrictProjection)
        body = _strict_body(state, revision) if strict else ""
        result = cursor or Snapshot(0, "", body if strict else encode(state))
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
                if strict:
                    body = _strict_body(state, revision)
            result = Snapshot(
                revision, digest(rows[-1]), body if strict else encode(state)
            )
            if snapshots is not None and not rebuild:
                snapshots.replace(key, old, result)
                old = result
        if rebuild and snapshots is not None:
            snapshots.replace(key, old, result)
        return result


@dataclass(frozen=True)
class StrictProjection(Projection):
    """Reject noncanonical JSON trees at initialization, resume and each step.

    Use a new version and rebuild when moving from an unchecked reducer.
    Validation never rewrites the reducer's state.
    """
