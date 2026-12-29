"""Render medians, refusing incomplete or duplicated benchmark rounds."""

import json
import statistics
import sys
from pathlib import Path

rows = [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()]
metrics = ["serial", "parallel", "sql", "p50", "p95", "read_ms", "bytes_per_action"]
for app in ["maintenance", "procurement"]:
    print("###", app.capitalize())
    print(
        "\n| Adapter | Serial/s | Four workers/s | SQL | p50 ms | p95 ms | Read ms | Extra B/action |"
    )
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    for name in ["plain", "pg", "simple", "es", "ledger"]:
        group = [r for r in rows if r["app"] == app and r["mode"] == name]
        if sorted(r["trial"] for r in group) != [1, 2, 3, 4, 5] or any(
            r.get("probes") for r in group
        ):
            raise ValueError((app, name))
        data = [statistics.median(r[m] for r in group) for m in metrics]
        print(
            f"| {name} | "
            + " | ".join(
                f"{v:.{p}f}" for v, p in zip(data, [0, 0, 2, 2, 2, 3, 0], strict=True)
            )
            + " |"
        )
    print()
