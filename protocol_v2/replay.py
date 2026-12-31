"""Bounded v2 data replay. Defaults to the adjacent frozen corpus."""

from collections.abc import Iterator
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

from verify import check
from visibility import Row, observe

LOCAL = Path(__file__).with_name("export.json")


def encode(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def label(row: Row) -> None:
    row["historical"], row["current"] = observe(
        row["receipt"], row["history"], row["tip"], row["artifact"]
    )


def variants(row: Row, rows: list[Row]) -> Iterator[Row]:
    for field in row:
        yield {k: v for k, v in row.items() if k != field}
    yield dict(row, historical=not row["historical"])
    yield dict(row, current="active" if row["current"] != "active" else "reversed")
    yield dict(row, unexpected=True)
    yield dict(row, historical=int(row["historical"]))
    yield dict(row, tip=True)
    # Recompute labels even on coherent substitutions. Checking labels
    # alone would accept a forged but internally consistent observation.
    for source in rows:
        for field in ("history", "tip", "artifact"):
            if source[field] != row[field]:
                changed = dict(row)
                changed[field] = source[field]
                label(changed)
                yield changed
    for j in range(len(row["history"])):
        for field in ("seq", "kind", "receipt"):
            changed = deepcopy(row)
            del changed["history"][j][field]
            label(changed)
            yield changed
        changed = deepcopy(row)
        del changed["history"][j]
        label(changed)
        yield changed
        changed = deepcopy(row)
        changed["history"].append(row["history"][j])
        label(changed)
        yield changed
    if len(row["history"]) == 2:
        changed = dict(row, history=row["history"][::-1])
        label(changed)
        yield changed
        changed = dict(row, history=row["history"][:1], tip=1)
        label(changed)
        yield changed
    for index in range(-1, len(row["history"])):
        for key, value in (
            ("tenant", "spoof"),
            ("op", "r2"),
            ("revision", True),
            ("pin", "beta"),
        ):
            changed = deepcopy(row)
            holder = changed if index == -1 else changed["history"][index]
            holder["receipt"][key] = value
            label(changed)
            yield changed


def mutations(rows: list[Row]) -> Iterator[bytes]:
    for index, row in enumerate(rows):
        yield encode(rows[:index] + rows[index + 1 :])
        yield encode(rows + [row])
        for forged in variants(row, rows):
            if encode(forged) != encode(row):
                yield encode(rows[:index] + [forged] + rows[index + 1 :])
    raw = encode(rows)
    yield raw.replace(b'"seq":1', b'"seq":1,"\\u0073eq":1', 1)
    yield raw.replace(b'"revision":1', b'"revision":1.0', 1)
    yield raw.replace(b'"revision":1', b'"revision":NaN', 1)
    yield raw[:-1]
    yield raw + b"[]"
    yield raw.ljust(65536)
    yield b"\xff" + raw


def audit(path: Path) -> tuple[bytes, int]:
    with path.open("rb") as f:
        data = f.read(65536)
    check(data)
    rows: list[Row] = sorted(json.loads(data), key=lambda row: row["case"])
    normalized = encode(rows)
    for row in rows:
        label(row)
    if encode(rows) != normalized:
        raise ValueError("verdict disagreement")
    check(encode(rows[::-1]))
    probes = set(mutations(rows))
    for raw in sorted(probes):
        try:
            check(raw)
        except ValueError:
            continue
        raise AssertionError("accepted mutation " + sha256(raw).hexdigest())
    return normalized, len(probes)


def main(paths: list[Path]) -> None:
    baseline, count = audit(LOCAL)
    print("local", sha256(baseline).hexdigest(), count, "rejected")
    for path in paths:
        candidate, n = audit(path)
        if candidate != baseline:
            raise ValueError("normalized mismatch")
        print(path.name, sha256(candidate).hexdigest(), n, "rejected")


if __name__ == "__main__":
    main([Path(arg) for arg in sys.argv[1:]])
