"""Reproduce M46–M50 tables from the archived trials."""

import json
from pathlib import Path
from statistics import median

import report

report.ROOT = Path(__file__).parent / "m46-50"
rounds = range(1, 12)


def rows(name):
    return list(
        map(json.loads, (report.ROOT / f"{name}.jsonl").read_text().splitlines())
    )


def modes(delivery):
    base = report.MODES + (["prefetch", "batch"] if delivery else [])
    return (
        base
        + [m + "_prepared" for m in base]
        + ["b1", "b2", "b3"]
        + (["b2batch", "b3batch"] if delivery else [])
    )


def summary(data, app, mode, fields):
    trials = [data[app, mode, i] for i in rounds]
    result = [mode]
    for field in fields.split():
        values = sorted(r[field] for r in trials)
        assert (
            values[0] >= 0
            if field == "bytes_per_action" and mode.startswith("plain")
            else values[0] > 0
        )
        if field in ("parallel", "drain4"):
            result.append(f"{values[5]:.0f} [{values[1]:.0f}, {values[9]:.0f}]")
        else:
            result.append(f"{median(values):.2f}")
    return result


def render():
    w = report.load("writes", rounds, modes(False))
    d = report.load("delivery", rounds, modes(True))
    for (_, mode, _), r in report.load("probes", [1], modes(False)).items():
        p = r["probes"]
        assert p["race"] == "one winner"
        assert (
            p["direct_update"]
            == p["bulk"]
            == (mode.removesuffix("_prepared") in ("pg", "plain"))
        )
    for (app, m, i), r in w.items():
        assert r["actions"] == (512 if app == "maintenance" else 256)
        assert r["p50"] <= r["p95"] <= r["p99"]
        if m.startswith("ledger"):
            assert r["sql"] - w[app, m.replace("ledger", "plain"), i]["sql"] == 1
    for (app, _, _), r in d.items():
        assert r["backlog"] == (128 if app == "maintenance" else 96)
        assert r["duplicate_retries"] == 1
        for n in (1, 4):
            a, b, c = (r[f"completion{n}_p{x}_ms"] for x in (50, 95, 99))
            assert a <= b <= c
    print("# Maintenance and Procurement\n")
    print(
        "Medians across eleven runs. Brackets show the second and tenth sorted runs. Latencies in milliseconds. See the [protocol](README.md) for units and guarantees.\n"
    )
    for app in report.APPS:
        print(f"## {app.title()} writes\n")
        report.table(
            "Adapter SQL/action Serial/s Parallel/s p50 p95 p99 Read-ms Bytes/action",
            [
                summary(
                    w,
                    app,
                    m,
                    "sql serial parallel p50 p95 p99 read_ms bytes_per_action",
                )
                for m in modes(False)
            ],
        )
        print(f"## {app.title()} delivery\n")
        report.table(
            "Adapter Produce1/s Produce4/s Drain1/s Drain4/s Finish1-p50 Finish1-p95 Finish1-p99 Finish4-p50 Finish4-p95 Finish4-p99",
            [
                summary(
                    d,
                    app,
                    m,
                    "produce1 produce4 drain1 drain4 completion1_p50_ms completion1_p95_ms completion1_p99_ms completion4_p50_ms completion4_p95_ms completion4_p99_ms",
                )
                for m in modes(True)
            ],
        )
        print("Paired four-worker comparisons by round.\n")
        comparisons = []
        for data, key, choices in [
            (w, "parallel", ["ledger", "ledger_prepared"]),
            (d, "drain4", modes(True)[4:7] + modes(True)[11:14]),
        ]:
            for choice in choices:
                suffix = "_prepared" if choice.endswith("_prepared") else ""
                for ref in [
                    "b3batch" if choice.startswith("batch") else "b3",
                    *[m + suffix for m in report.MODES[:4]],
                ]:
                    ratios = [
                        data[app, choice, i][key] / data[app, ref, i][key]
                        for i in rounds
                    ]
                    comparisons.append(
                        [
                            key,
                            choice,
                            ref,
                            f"{median(ratios):.3f}",
                            sum(x > 1 for x in ratios),
                        ]
                    )
        report.table("Metric Candidate Reference Median-ratio Wins/11", comparisons)
    print("## Replay and import\n")
    results = []
    for op in ("b3", "b4", "one", "bulk"):
        trial = [r for r in rows("replay") if r.get("operation") == op]
        assert sorted(r["trial"] for r in trial) == list(rounds)
        assert all(r["rows"] == (100000 if op in ("b3", "b4") else 500) for r in trial)
        results.append(
            [
                op,
                *[
                    f"{median(r[field] for r in trial):.4f}"
                    if field in trial[0]
                    else "—"
                    for field in ("rate", "fold_s", "resume_s")
                ],
            ]
        )
    report.table("Method Events/s Fold-s Resume-s", results)
    soak = rows("soak")[-1]
    assert soak["seconds"] >= 3600 and soak["events"] > 0
    assert rows("restart")[-1] == {"restarted": True, "effects": 100}
    print(
        f"The development soak verified {soak['events']:,} events over {soak['seconds']:.1f} seconds. Cycle p95 was {soak['p95_ms']:.2f} ms. The restart test recovered 100 effects."
    )


if __name__ == "__main__":
    render()
