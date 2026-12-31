"""Conservative checks for JSON checkpoint compatibility."""

from math import isfinite
from typing import NoReturn


def validate_state(state: object, revision: int) -> None:
    """Check a tree without printing business keys or values."""
    seen: dict[int, str] = {}

    def reject(path: str, reason: str) -> NoReturn:
        raise ValueError(f"Projection revision {revision} at {path}: {reason}")

    def visit(value: object, path: str) -> None:
        if value is None or type(value) in (str, bool, int):
            return
        if type(value) is float:
            if not isfinite(value):
                reject(path, "use a finite number")
            return
        if type(value) not in (dict, list):
            reject(path, "use plain JSON values, lists and dictionaries")
        prior = seen.get(id(value))
        if prior is not None:
            reject(
                path,
                f"shared or cyclic container also at {prior}; use separate containers or IDs",
            )
        seen[id(value)] = path
        if isinstance(value, list):
            for i, item in enumerate(value):
                visit(item, f"{path}[{i}]")
        elif isinstance(value, dict):
            previous = None
            for i, (key, item) in enumerate(value.items()):
                child = f"{path}.value[{i}]"
                if type(key) is not str:
                    reject(child, "use string object keys")
                if previous is not None and key < previous:
                    reject(
                        child,
                        "sort object keys or represent business order with a list",
                    )
                previous = key
                visit(item, child)

    try:
        visit(state, "$")
    except RecursionError:
        reject("$", "reduce JSON nesting")
