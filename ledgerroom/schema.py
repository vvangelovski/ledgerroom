"""Explicit, read-time upgrades for application event payloads."""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
import json
from . import Event

Payload = dict[str, object]
Upgrade = Callable[[Payload], Payload]


class SchemaError(ValueError):
    """An event cannot be interpreted by this reader."""


@dataclass(frozen=True)
class Decoded:
    source: Event
    kind: str
    payload: Payload


@dataclass(frozen=True)
class Family:
    current: str
    validate: Callable[[Payload], None]
    # Oldest first. Each function upgrades to the next listed kind.
    history: tuple[tuple[str, Upgrade], ...] = ()


def _payload_json(payload: object, *, sort_keys: bool = False) -> str:
    # JSON encoding alone silently stringifies keys and turns tuples into lists.
    body = json.dumps(payload, sort_keys=sort_keys, allow_nan=False)
    if json.loads(body) != payload:
        raise ValueError("Lossy JSON payload")
    return body


class Registry:
    def __init__(self, *families: Family):
        self._routes: dict[
            str, tuple[str, tuple[Upgrade, ...], Callable[[Payload], None]]
        ] = {}
        for family in families:
            if not callable(family.validate):
                raise ValueError("Expected a validator")
            history = tuple(family.history)
            steps = tuple(step for _, step in history)
            if not all(callable(step) for step in steps):
                raise ValueError("Expected upgrade functions")
            for i, kind in enumerate([name for name, _ in history] + [family.current]):
                if (
                    type(kind) is not str
                    or not 1 <= len(kind) <= 128
                    or "\0" in kind
                    or kind in self._routes
                ):
                    raise ValueError("Invalid or duplicate event kind")
                self._routes[kind] = (family.current, steps[i:], family.validate)

    @property
    def kinds(self) -> tuple[str, ...]:
        return tuple(self._routes)

    def decode(self, event: Event) -> Decoded:
        route = self._routes.get(event.kind)
        if route is None:
            raise SchemaError("Unknown event kind")
        current, steps, validate = route
        try:
            payload = json.loads(event.body)
            if type(payload) is not dict:
                raise TypeError
            for upgrade in steps:
                payload = upgrade(payload)
                if type(payload) is not dict:
                    raise TypeError
            if validate(payload) is not None:
                raise TypeError
            _payload_json(payload)
        except Exception:
            raise SchemaError("Invalid event payload or schema conversion") from None
        return Decoded(event, current, payload)

    def replay(self, events: Iterable[Event]) -> Iterator[Decoded]:
        for event in events:
            yield self.decode(event)

    def check_history(self, examples):  # type: (Iterable[tuple[Event, str, object]]) -> int
        """Require a golden decoded result for every declared source kind."""
        seen = set()
        count = 0
        for source, expected_kind, expected_payload in examples:
            decoded = self.decode(source)
            try:
                actual = json.dumps(decoded.payload, sort_keys=True, allow_nan=False)
                expected = _payload_json(expected_payload, sort_keys=True)
            except (TypeError, ValueError, RecursionError, OverflowError):
                raise SchemaError("Invalid historical payload") from None
            if decoded.kind != expected_kind or actual != expected:
                raise SchemaError("Historical interpretation changed")
            count += 1
            seen.add(source.kind)
        if seen != set(self.kinds):
            raise SchemaError("Missing historical examples")
        return count
