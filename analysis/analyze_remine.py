#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Experiment 17, runs that mine a batch again, measured after that step was given to U-HPAUSM (plan remine, results-gen2/remine):

  exp17/           REES46 multi-category at its lowest threshold, by week and by day, the only cells of the campaign where the limit 10 is
                   passed: four arms side by side, five repetitions
  cap/exp17/       five values of the size limit on the cells where at least one of them is passed, and EHAUSM in the block of H&M
  live-mem/        live heap of the weekly cell above, three arms, three repetitions (analysis/analyze_live_heap.py)

They replace the runs with the same (cell, arm, limit) in batch-update, added-cells and static-miners. No other run of these campaigns
reached the changed step. Statistic and outcome rule are those of analysis/analyze_batch_update.py; every ratio is taken inside this campaign.

Integrity checks (exit 1 if one fails): one clean commit and the environment of the main campaign over the three parts; every planned run
with every batch, status OK, and nothing else; deterministic columns, the batches mined again among them, equal to those of the runs
replaced (abu.fixed); no run outside the plan in the older campaigns mined a batch again; between the main campaign and this one no source file changed
but those in MAY_DIFFER; phases not above the total.

Usage: python3 analysis/analyze_remine.py [--dir DIR] [--partial]
       --partial: a probe twin; runs may be missing and the environment may differ
"""
import argparse
import json
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
import analyze_added_cells as added  # noqa: E402
import analyze_batch_update as abu  # noqa: E402
import analyze_live_heap as heap  # noqa: E402

BT, FORWARD, EHAUSM, UHPAUSM, capped = added.BT, added.FORWARD, added.EHAUSM, added.UHPAUSM, added.capped
ARMS = (BT, FORWARD, EHAUSM, UHPAUSM)
DIR, CSV = "results-gen2/remine", added.CSV
WEEKLY = ("REES46_MULTI-W8", "7.8125E-5")
CELLS = [WEEKLY, added.DAILY]
CAP_CELLS = [("REES46_COSMETICS-D56", "2.2097086912079613E-4"), ("REES46_COSMETICS-W8", "1.1048543456039807E-4"), WEEKLY, added.LIMIT]
OLD = [ROOT / "results-gen2" / d / CSV for d in ("batch-update", "batch-update/cap", "added-cells", "added-cells/cap", "added-cells/control", "static-miners")]
PARTS = {"": {(c, m, capped(m)): abu.REPS for c in CELLS for m in ARMS},
         "cap": {**{(c, BT, k): abu.CAP_REPS for c in CAP_CELLS for k in abu.CAPS}, (added.LIMIT, EHAUSM, "0"): abu.CAP_REPS}}
MAY_DIFFER = heap.MAY_DIFFER | {"src/main/java/MulticoreCheck.java"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=DIR)
    ap.add_argument("--partial", action="store_true")
    a = ap.parse_args()
    base, problems, prov, compared, runs = ROOT / a.dir, [], set(), 0, {}
    main_prov, _ = abu.ae.read(OLD[0])
    known = lambda c: (c[0], float(c[1]))
    plan = {(part, known(c), m, k): reps for part, want in PARTS.items() for (c, m, k), reps in want.items()}
    before = {}
    for f in OLD:
        for k, t in abu.index(abu.ae.read(f)[1]).items():
            rows = t[min(t)]
            if any(r["mined_again"] == "1" for r in rows.values()) and not {("", *k), ("cap", *k)} & set(plan):
                problems.append(f"{f.relative_to(ROOT)}: {k} mined a batch again and is not measured here")
            before.setdefault(k, rows)
    for part in PARTS:
        f = base / part / CSV
        if not f.exists():
            problems.append(f"{f.relative_to(ROOT)} is missing")
            continue
        p, rows = abu.ae.read(f)
        prov |= {k[:5] for k in p}
        table = {(part, *k): t for k, t in abu.index(rows).items()}
        problems += [f"unplanned run {k}" for k in set(table) - set(plan)]
        for k, reps in plan.items():
            if k[0] != part:
                continue
            t, n = table.get(k, {}), abu.res.batches(k[1][0])
            if set(t) != set(reps) and not a.partial:
                problems.append(f"{k} has repetitions {sorted(t)}")
            for rp, batches in sorted(t.items()):
                if set(batches) != set(range(n)) or any(r["status"] != "OK" for r in batches.values()):
                    problems.append(f"{k} rep {rp}: {len(batches)} of {n} batches, last status {batches[max(batches)]['status']}")
                    continue
                runs.setdefault(k, {})[rp] = batches
                for b, r in batches.items():
                    compared += 1
                    if abu.fixed(r) != abu.fixed(before[k[1:]][b]):
                        problems.append(f"{k} rep {rp} batch {b}: a deterministic column differs from the run it replaces")
                    if sum(int(r[c]) for c in abu.PHASES) > int(r["total_ns"]):
                        problems.append(f"{k} rep {rp} batch {b}: phases above the total")
    mem = {}
    if (base / "live-mem").exists():
        q = subprocess.run([sys.executable, "-B", str(ROOT / "analysis" / "analyze_live_heap.py"), "--dir", f"{a.dir}/live-mem", "--partial"], cwd=ROOT,
                           capture_output=True, text=True)
        d = json.loads((base / "live-mem" / "analysis.json").read_text(encoding="utf-8"))
        mem = d["live_heap_mb"]
        prov |= {k[:5] for k in abu.ae.read(base / "live-mem" / "exp17" / "experiment17_live_heap.csv")[0]}
        compared += d["values_compared"]
        problems += [f"live heap: {x}" for x in d["problems"]] + ([] if q.returncode == 0 or d["problems"] else [f"live heap: {q.stderr[-200:]}"])
        whole = {f"{WEEKLY[0]}/{float(WEEKLY[1])}": {m: len(abu.MEM_REPS) for m in abu.res.ARMS}}
        if not a.partial and {k: {m: v["runs"] for m, v in c.items()} for k, c in mem.items()} != whole:
            problems.append(f"live heap: runs {[(k, list(c)) for k, c in mem.items()]}")
    else:
        problems.append("live-mem is missing")
    if len(prov) != 1 or any(k[4] != "clean" for k in prov):
        problems.append(f"not one clean commit and environment: {sorted(map(str, prov))}")
    else:
        (p,), q = prov, next(iter(main_prov))
        if p[1:5] != q[1:5] and not a.partial:
            problems.append(f"environment {p[1:5]} differs from that of the main campaign {q[1:5]}")
        d = subprocess.run(["git", "diff", "--name-only", q[0], p[0], "--", "src", "pom.xml"], cwd=ROOT, capture_output=True, text=True)
        if d.returncode or set(d.stdout.split()) - MAY_DIFFER:
            problems.append(f"code changed since the main campaign: {sorted(set(d.stdout.split()) - MAY_DIFFER) or d.stderr}")
    total = {k: {rp: sum(int(r["total_ns"]) for b, r in v.items() if b) for rp, v in t.items()} for k, t in runs.items()}
    med = lambda v: round(statistics.median(v) / 1e6, 3)
    ratio = lambda x, y, name: abu.ae.compare({(name, "x"): x, (name, "y"): y}, name, "x", "y") if x and y and len(set(x) & set(y)) > 1 else None
    out = {"source": a.dir, "commits": sorted({str(k[0]) for k in prov}), "values_compared": compared, "problems": problems, "cells": {}, "limit": {},
           "live_heap_mb": mem}
    for c in map(known, CELLS):
        at = {m: total.get(("", c, m, capped(m)), {}) for m in ARMS}
        if not all(at.values()):
            continue
        t = {k[1:]: v for k, v in runs.items() if k[:2] == ("", c)}
        again = lambda v: sum(int(r["total_ns"]) for b, r in v.items() if b and r["mined_again"] == "1")
        nodes = {m: sum(int(r["nodes"]) for b, r in next(iter(t[(c, m, "0")].values())).items() if b) for m in (EHAUSM, UHPAUSM)}
        out["cells"][f"{c[0]}/{c[1]}"] = {
            "update_ms": {m: med(v.values()) for m, v in at.items()}, "vs": {m: ratio(at[BT], at[m], c) for m in ARMS[1:]},
            "uhpausm_vs_ehausm": ratio(at[UHPAUSM], at[EHAUSM], c), "nodes": nodes,
            "remined_ms": {m: med([again(v) for v in t[(c, m, "10.0")].values()]) for m in (BT, FORWARD)},
            "mined_again": {m: [b for b, r in sorted(next(iter(t[(c, m, "10.0")].values())).items()) if r["mined_again"] == "1"] for m in (BT, FORWARD)},
            "replaced_ms": {m: round(sum(int(r["total_ns"]) for b, r in before[(c, m, "10.0")].items() if b) / 1e6, 3) for m in (BT, FORWARD)},
            **({} if a.partial else {"summary": abu.summary(t, c)})}
    for c in map(known, CAP_CELLS):
        x = {k: total.get(("cap", c, BT, k), {}) for k in abu.CAPS}
        if x["10.0"]:
            out["limit"][f"{c[0]}/{c[1]}"] = {
                k: {"update_ms": med(v.values()), "mined_again": sum(r["mined_again"] == "1" for r in next(iter(runs[("cap", c, BT, k)].values())).values()),
                    "vs_10": ratio(v, x["10.0"], c) if k != "10.0" else None, "vs_ehausm": ratio(v, total.get(("cap", c, EHAUSM, "0"), {}), c)}
                for k, v in x.items() if v}
    f = lambda r: "-" if r is None else f"{r['ratio_of_medians']} [{r['ci95'][0]}, {r['ci95'][1]}] {r['outcome']}"
    lines = ["# Runs that mine a batch again, with U-HPAUSM (generated by analysis/analyze_remine.py)", "", "Total time of the update batches, medians, ms.", "",
             "| cell | " + " | ".join(ARMS) + " | " + " | ".join(f"{BT} / {m}" for m in ARMS[1:]) + " | mined again: ms, batches | first run replaced, ms |",
             "|" + "---|" * 10]
    lines += [f"| {k} | " + " | ".join(str(d["update_ms"][m]) for m in ARMS) + " | " + " | ".join(f(d["vs"][m]) for m in ARMS[1:])
              + f" | {d['remined_ms'][BT]}, {d['mined_again'][BT]} | {d['replaced_ms'][BT]} |" for k, d in out["cells"].items()]
    lines += ["", "Size limit: ms, ratio to the limit 10, ratio to EHAUSM, batches mined again (the load included).", "",
              "| cell | " + " | ".join(f"c = {float(k):g}" for k in abu.CAPS) + " |", "|" + "---|" * 6]
    lines += [f"| {k} | " + " | ".join("-" if v is None else f"{v['update_ms']}; {f(v['vs_10'])}; {f(v['vs_ehausm'])}; {v['mined_again']}" for v in map(d.get, abu.CAPS)) + " |"
              for k, d in out["limit"].items()]
    lines += ["", f"Live heap, MB: {json.dumps(mem)}", "", f"Integrity: {len(problems)} problems; {compared} comparisons."] + [f"- {p}" for p in problems[:30]]
    (base / "analysis.json").write_bytes((json.dumps(out, indent=1) + "\n").encode("utf-8"))
    (base / "analysis.md").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    print("\n".join(lines))
    return 1 if problems or not compared else 0


if __name__ == "__main__":
    sys.exit(main())
