#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""PROBE summary for analysis/probe_layout_compaction.py: per variant and repetition, maintenance and search seconds of
batches 1..k, the search ratio against the rebuild arm of the same repetition, and equality of the deterministic
columns (patterns, candidates per batch) across variants. Usage: python3 analysis/summarize_layout_probe.py DIR"""
import csv, json, statistics, sys
from pathlib import Path

d = Path(sys.argv[1])
runs, det, problems = {}, {}, []
for v in sorted(p for p in d.iterdir() if p.is_dir() and not p.name.startswith("_")):
    for f in v.rglob("experiment16_end_to_end.csv"):
        for r in csv.DictReader(l for l in open(f, encoding="utf-8") if not l.startswith("#")):
            if r["status"] != "OK":
                problems.append(f"{v.name} rep {r['rep']} batch {r['batch']}: {r['status']}")
            key = (r["batch"], r["patterns"], r["candidates"])
            det.setdefault(r["batch"], set()).add((r["patterns"], r["candidates"]))
            if r["batch"] == "0":
                continue
            t = runs.setdefault((v.name, int(r["rep"])), [0, 0])
            t[0] += int(r["maint_ns"]); t[1] += int(r["search_ns"])
for log in d.glob("*_rep*.log"):
    v = log.name.rsplit("_rep", 1)[0]
    flagged = "PROBE layout compaction" in log.read_text(encoding="utf-8", errors="replace")
    if flagged != (v not in ("rebuild", "prefix")):
        problems.append(f"{log.name}: compaction flag {'present' if flagged else 'absent'}")
for b, s in sorted(det.items(), key=lambda x: int(x[0])):
    if len(s) != 1:
        problems.append(f"batch {b}: deterministic columns differ across variants: {sorted(s)}")
reps = sorted({r for _, r in runs})
out = {}
for v in sorted({v for v, _ in runs}):
    rows = [(r, runs[(v, r)]) for r in reps if (v, r) in runs]
    ratios = [runs[(v, r)][1] / runs[("rebuild", r)][1] for r, _ in rows if ("rebuild", r) in runs]
    out[v] = {"maint_s": [round(x[0] / 1e9, 2) for _, x in rows], "search_s": [round(x[1] / 1e9, 2) for _, x in rows],
              "search_ratio_vs_rebuild": [round(x, 4) for x in ratios],
              "median_ratio": round(statistics.median(ratios), 4) if ratios else None}
    print(v, json.dumps(out[v]))
print(f"deterministic columns compared over {len(det)} batches; problems: {len(problems)}")
for p in problems:
    print(" -", p)
(d / "summary.json").write_text(json.dumps({"variants": out, "batches_compared": len(det), "problems": problems}, indent=1) + "\n", encoding="utf-8")
sys.exit(1 if problems else 0)
