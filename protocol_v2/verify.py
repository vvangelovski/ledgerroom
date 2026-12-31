"""Independent bounded reader for the fixed v2 corpus. No generator imports."""

import json
from pathlib import Path
import sys
from typing import Any


def unique(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate key")
    return result


def reject(token: str) -> None:
    raise ValueError(token)


def check(data: bytes) -> None:
    if len(data) >= 65536:
        raise ValueError("size")
    try:
        rows = json.loads(
            data.decode("utf8"),
            object_pairs_hook=unique,
            parse_constant=reject,
            parse_float=reject,
        )
    except RecursionError as exc:
        raise ValueError("depth") from exc
    # Number of records, external tip, artifact and optional bad suffix.
    expected: dict[str, tuple[int, int | None, str | None, str]] = {
        "live": (1, 1, "alpha", ""),
        "undone": (2, 2, "alpha", ""),
        "removed": (2, 2, None, ""),
        "rollback": (1, 2, "alpha", ""),
        "unavailable": (1, None, "alpha", ""),
        "missing": (1, 1, None, ""),
        "replaced": (1, 1, "beta", ""),
        "foreign": (2, 2, "alpha", "west"),
        "gap": (2, 3, "alpha", "skip"),
        "absent": (0, 0, "alpha", ""),
    }
    if type(rows) != list or len(rows) != len(expected):
        raise ValueError("case count")
    r = dict(tenant="east", op="r1", revision=1, pin="alpha")
    for row in rows:
        if type(row) != dict or set(row) != {
            "case",
            "receipt",
            "history",
            "tip",
            "artifact",
            "historical",
            "current",
        }:
            raise ValueError("row fields")
        name = row["case"]
        if type(name) != str or name not in expected:
            raise ValueError("case")
        length, height, pin, error = expected.pop(name)
        history = row["history"]
        if type(history) != list or len(history) != length:
            raise ValueError(name)
        if row["receipt"] != r or type(row["receipt"]["revision"]) is not int:
            raise ValueError("receipt")
        if (
            row["artifact"] != pin
            or row["tip"] != height
            or type(row["tip"]) is not type(height)
        ):
            raise ValueError("evidence")
        settled = False
        reversed_effect = False
        conflict = row["artifact"] not in (None, r["pin"])
        for index, entry in enumerate(history, 1):
            seq = 3 if index == 2 and error == "skip" else index
            who = dict(r, tenant="west") if index == 2 and error == "west" else r
            kind = "settle" if index == 1 else "compensate"
            if (
                entry != dict(kind=kind, seq=seq, receipt=who)
                or type(entry["seq"]) is not int
                or type(entry["receipt"]["revision"]) is not int
            ):
                raise ValueError("record")
            if entry["receipt"] != row["receipt"] or entry["seq"] != index:
                conflict = True
            elif entry["kind"] == "settle":
                settled = True
            else:
                reversed_effect = settled
        verdict = "unknown"
        if conflict:
            verdict = "conflict"
        elif settled and row["tip"] == len(history):
            if reversed_effect:
                verdict = "reversed"
            elif row["artifact"] == r["pin"]:
                verdict = "active"
        if row["historical"] is not settled or row["current"] != verdict:
            raise ValueError(name + " verdict")


if __name__ == "__main__":
    with Path(sys.argv[1]).open("rb") as f:
        check(f.read(65536))
    print("10 v2 observations verified")
