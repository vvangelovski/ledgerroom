"""Versioned, tenant-scoped event streams."""

import json
from . import wire
from collections.abc import Mapping
from types import MappingProxyType
import builtins
from dataclasses import dataclass
from threading import Lock
from typing import Protocol


# Encoder options are constant. Each encode call owns its traversal state.
_canonical = json.JSONEncoder(sort_keys=True, allow_nan=False, separators=(",", ":"))
_compact = json.JSONEncoder(allow_nan=False, separators=(",", ":"))
_frozen = getattr(builtins, "frozendict", MappingProxyType)
type Json = None | bool | int | float | str | list[Json] | dict[str, Json]
type FrozenJson = (
    None | bool | int | float | str | tuple[FrozenJson, ...] | Mapping[str, FrozenJson]
)


def _freeze(value):
    if isinstance(value, dict):
        return _frozen({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(map(_freeze, value))
    return value


def _plain(value):
    if isinstance(value, Mapping):
        if not all(isinstance(k, str) for k in value):
            raise TypeError("JSON object keys must be strings")
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


__version__ = "0.1.0b4"
__all__ = [
    "Event",
    "Store",
    "Capabilities",
    "Conflict",
    "Collision",
    "MemoryStore",
    "__version__",
]


class Conflict(Exception):
    """Stream revision changed."""


class Collision(Exception):
    """An event ID was reused with different content."""


@dataclass(frozen=True)
class Event:
    tenant: str
    stream: str
    revision: int
    event_id: str
    kind: str
    body: str

    @classmethod
    def from_payload(
        cls,
        *,
        tenant: str,
        stream: str,
        revision: int,
        event_id: str,
        kind: str,
        payload: Json | FrozenJson,
    ) -> "Event":
        """Construct a canonical event without assembling a JSON string."""
        return cls(
            tenant,
            stream,
            revision,
            event_id,
            kind,
            _compact.encode(_plain(payload)),
        )

    @property
    def payload(self) -> FrozenJson:
        """Decode a fresh read-only view. JSON arrays become tuples."""
        return _freeze(json.loads(self.body))

    def __post_init__(self):
        for value in (self.tenant, self.stream, self.event_id, self.kind):
            if type(value) is not str or not 1 <= len(value) <= 128 or "\x00" in value:
                raise ValueError("Expected a nonempty identifier up to 128 characters")
        if type(self.revision) is not int or not 1 <= self.revision < 2**63:
            raise ValueError("Expected a positive revision")
        for value in (self.tenant, self.stream, self.event_id, self.kind):
            value.encode("utf8")
        if type(self.body) is not str:
            raise TypeError("Pass a JSON string")
        if len(self.body) > wire.MAX_EVENT:
            raise ValueError("Event too large")
        object.__setattr__(
            self,
            "body",
            _canonical.encode(json.loads(self.body)),
        )

        # The normalized body is ASCII JSON. Quoting it again at most
        # doubles its length. Each identifier character needs at most two
        # Unicode escapes. Allow 512 bytes for keys, schema and revision.
        upper = 2 * len(self.body) + 4 * 128 * 12 + 512
        if upper > wire.MAX_EVENT and len(wire.envelope(self)) > wire.MAX_EVENT:
            raise ValueError("Event too large")


@dataclass(frozen=True)
class Capabilities:
    durable: bool
    transactional_outbox: bool
    worm: bool = False


class Store(Protocol):
    capabilities: Capabilities

    def append(self, event: Event) -> Event: ...
    def read(self, tenant: str, stream: str) -> tuple[Event, ...]: ...


def _retry(existing: Event, event: Event) -> Event:
    if existing != event:
        raise Collision(event.event_id)
    return existing


def _batch(events, limit):
    from itertools import islice

    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("limit must be 1..1000")
    items = tuple(islice(events, limit + 1))
    if len(items) > limit:
        raise ValueError("Batch exceeds limit")
    if not all(isinstance(e, Event) for e in items):
        raise TypeError("Expected events")
    return items


class MemoryStore:
    capabilities = Capabilities(False, False)

    def __init__(self):
        self._lock = Lock()
        self._events = {}
        self._streams = {}

    def append(self, event: Event) -> Event:
        with self._lock:
            key = (event.tenant, event.event_id)
            if key in self._events:
                return _retry(self._events[key], event)
            history = self._streams.setdefault((event.tenant, event.stream), [])
            if len(history) + 1 != event.revision:
                raise Conflict(event.stream)
            history.append(event)
            self._events[key] = event
            return event

    def append_many(self, events, *, limit=500):
        items = _batch(events, limit)
        with self._lock:
            staged = {}
            heads = {}
            for e in items:
                key = e.tenant, e.event_id
                old = staged.get(key) or self._events.get(key)
                if old:
                    _retry(old, e)
                    continue
                stream = e.tenant, e.stream
                if (
                    heads.get(stream, len(self._streams.get(stream, ()))) + 1
                    != e.revision
                ):
                    raise Conflict(e.stream)
                staged[key] = e
                heads[stream] = e.revision
            for key, e in staged.items():
                self._streams.setdefault((e.tenant, e.stream), []).append(e)
                self._events[key] = e
        return items

    def read(self, tenant: str, stream: str) -> tuple[Event, ...]:
        with self._lock:
            return tuple(self._streams.get((tenant, stream), ()))

    def projection_head(self, tenant, stream):
        with self._lock:
            return len(self._streams.get((tenant, stream), ()))

    def projection_page(self, tenant, stream, offset, size):
        with self._lock:
            return tuple(
                self._streams.get((tenant, stream), ())[offset : offset + size]
            )
