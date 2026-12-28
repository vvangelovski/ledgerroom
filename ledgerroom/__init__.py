"""Versioned, tenant-scoped event streams."""

import json
from dataclasses import dataclass
from threading import Lock
from typing import Protocol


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

    def __post_init__(self):
        for value in (self.tenant, self.stream, self.event_id, self.kind):
            if type(value) is not str or not 1 <= len(value) <= 128 or "\x00" in value:
                raise ValueError("Expected a nonempty identifier up to 128 characters")
        if type(self.revision) is not int or not 1 <= self.revision < 2**63:
            raise ValueError("Expected a positive revision")
        if type(self.body) is not str:
            raise TypeError("Pass a JSON string")
        object.__setattr__(
            self,
            "body",
            json.dumps(
                json.loads(self.body),
                sort_keys=True,
                allow_nan=False,
                separators=(",", ":"),
            ),
        )


@dataclass(frozen=True)
class Capabilities:
    durable: bool
    transactional_outbox: bool
    worm: bool = False


class Store(Protocol):
    capabilities: Capabilities

    def append(self, event: Event) -> Event: ...
    def read(self, tenant: str, stream: str) -> tuple[Event, ...]: ...


def retry(existing: Event, event: Event) -> Event:
    if existing != event:
        raise Collision(event.event_id)
    return existing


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
                return retry(self._events[key], event)
            history = self._streams.setdefault((event.tenant, event.stream), [])
            if len(history) + 1 != event.revision:
                raise Conflict(event.stream)
            history.append(event)
            self._events[key] = event
            return event

    def read(self, tenant: str, stream: str) -> tuple[Event, ...]:
        with self._lock:
            return tuple(self._streams.get((tenant, stream), ()))
