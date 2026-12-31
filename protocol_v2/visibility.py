"""Read-only interpretation of the fixed east/r1 research vector."""

from __future__ import annotations

from copy import deepcopy
import json
from typing import Any

Row = dict[str, Any]


def target() -> Row:
    return {"tenant": "east", "op": "r1", "revision": 1, "pin": "alpha"}


def record(seq: int) -> Row:
    return {
        "seq": seq,
        "kind": {1: "settle", 2: "compensate"}[seq],
        "receipt": target(),
    }


def same(value: object, expected: object) -> bool:
    """Compare JSON values without bool/int or float/int coercion."""

    def encode(item: object) -> str:
        return json.dumps(item, sort_keys=True, allow_nan=False)

    try:
        return encode(value) == encode(expected)
    except (ValueError, TypeError, RecursionError):
        return False


def observe(
    receipt: object, history: object, tip: object, artifact: object
) -> tuple[bool, str]:
    if not same(receipt, target()) or type(history) is not list:
        return False, "conflict"
    first = bool(history) and same(history[0], record(1))
    if (
        (history and not first)
        or len(history) > 2
        or (len(history) == 2 and not same(history[1], record(2)))
    ):
        return first, "conflict"
    if artifact is not None and artifact != "alpha":
        return first, "conflict"
    if tip is None:
        return first, "unknown"
    if type(tip) is not int or tip < len(history):
        return first, "conflict"
    if tip > len(history) or not first:
        return first, "unknown"
    if len(history) == 2:
        return True, "reversed"
    return True, "active" if artifact is not None else "unknown"


def corpus() -> list[Row]:
    a, b = record(1), record(2)
    foreign = dict(b, receipt=dict(target(), tenant="west"))
    cases: list[tuple[str, list[Row], int | None, str | None]] = [
        ("live", [a], 1, "alpha"),
        ("undone", [a, b], 2, "alpha"),
        ("removed", [a, b], 2, None),
        ("rollback", [a], 2, "alpha"),
        ("unavailable", [a], None, "alpha"),
        ("missing", [a], 1, None),
        ("replaced", [a], 1, "beta"),
        ("foreign", [a, foreign], 2, "alpha"),
        ("gap", [a, dict(b, seq=3)], 3, "alpha"),
        ("absent", [], 0, "alpha"),
    ]
    rows = []
    for name, history, tip, artifact in cases:
        historical, current = observe(target(), history, tip, artifact)
        rows.append(
            dict(
                case=name,
                receipt=target(),
                history=deepcopy(history),
                tip=tip,
                artifact=artifact,
                historical=historical,
                current=current,
            )
        )
    return rows


def export() -> bytes:
    return (json.dumps(corpus(), indent=2, allow_nan=False) + "\n").encode()


if __name__ == "__main__":
    import sys

    sys.stdout.buffer.write(export())
