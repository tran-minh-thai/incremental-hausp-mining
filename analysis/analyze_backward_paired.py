#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Experiment 16, paired campaign: the backward update against the incremental arm, both timed in one campaign.

Reads results-gen2/end-to-end-backward-paired (repetitions 1..5) and its tie round (ties/, repetitions 6..10) and
writes analysis.json and analysis.md beside the first CSV. In every (cell, repetition) the two arms ran back to back,
the order alternating by repetition, so repetition r of one arm is paired with repetition r of the other.

Statistic: the median over repetitions of the total time (maintenance plus search) of batches 1..k; ratio = backward
update over incremental arm, below 1 when the backward update is faster; outcome from the 95% percentile bootstrap
interval (common.bootstrap_ratio).

Repetitions used (the tie rule of the experiment, registered in the plan before the run): a cell whose ratio after
repetitions 1..5 lies within three standard deviations of the per-repetition ratios from one uses repetitions 1..10;
any other cell uses 1..5, and its tie round is not read into the result. The outcome with every repetition is written
beside it ("all_ten") as a sensitivity reading only.

Integrity checks (exit 1 if one fails): every row OK; one environment and one commit, clean tree; both arms hold
repetitions 1..10 in every cell and the same batches in every repetition; registered thresholds; deterministic columns
equal across the repetitions of an arm; pattern counts equal between the two arms and equal to those of the main
campaign at every batch.

Usage: python3 analysis/analyze_backward_paired.py
"""
from __future__ import annotations

import collections
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
import analyze_backward as ab  # noqa: E402
import analyze_end_to_end as ae  # noqa: E402

ARM, OTHER = "Backward-global[least]", ae.P
E16 = "exp16/experiment16_end_to_end.csv"
DIR = ROOT / "results-gen2/end-to-end-backward-paired"
CSVS = [DIR / E16, DIR / "ties" / E16]
FIRST, ALL = range(1, 6), range(1, 11)


def main() -> int:
    problems, prov, rows = [], collections.Counter(), []
    for p, reps in zip(CSVS, (FIRST, range(6, 11))):
        pv, rw = ae.read(p)
        prov.update(pv)
        rows += rw
        if {int(r["rep"]) for r in rw} != set(reps):
            problems.append(f"{p.relative_to(ROOT)}: repetitions {sorted({int(r['rep']) for r in rw})}")
    if len(prov) != 1 or any(k[4] != "clean" for k in prov):
        problems.append(f"provenance is not one clean commit and environment: {sorted(prov)}")
    if {r["status"] for r in rows} != {"OK"}:
        problems.append(f"row status {sorted({r['status'] for r in rows})}")
    reg = ae.registered_xi()
    if any(float(r["xi"]) not in reg.get(r["dataset"], set()) for r in rows):
        problems.append("a threshold is not registered")
    runs = ab.index(rows, problems, "paired")
    main_rows = [r for p in ab.MAIN_CSV for r in ae.read(p)[1] if r["schedule"] != "ALL" and r["arm"] == OTHER]
    ref_main = {}
    for r in main_rows:
        if r["rep"] == "1":
            ref_main[((r["dataset"], r["schedule"], r["xi"]), int(r["batch"]))] = r["patterns"]
    cells = sorted({k[0] for k in runs})
    compared = 0
    for c in cells:
        if {k[1:] for k in runs if k[0] == c} != {(a, r) for a in (ARM, OTHER) for r in ALL}:
            problems.append(f"{c}: not both arms with repetitions 1..10")
            continue
        batches = set(runs[(c, ARM, 1)])
        for a in (ARM, OTHER):
            for rp in ALL:
                cur = runs[(c, a, rp)]
                if set(cur) != batches:
                    problems.append(f"{c} {a} rep {rp}: batches {sorted(cur)}")
                    continue
                for b in batches:
                    compared += 1
                    if any(cur[b][k] != runs[(c, a, 1)][b][k] for k in ae.DET):
                        problems.append(f"{c} {a} rep {rp} batch {b}: deterministic columns differ")
        for b in batches:
            compared += 2
            x = runs[(c, ARM, 1)][b]["patterns"]
            if x != runs[(c, OTHER, 1)][b]["patterns"]:
                problems.append(f"{c} batch {b}: pattern counts differ between the arms")
            if x != ref_main.get((c, b)):
                problems.append(f"{c} batch {b}: {x} patterns, main campaign {ref_main.get((c, b))}")
    detail, counts = {}, collections.Counter()
    if not problems:
        tot = ab.totals(runs)
        for c in cells:
            def read(reps):
                sub = {(c, a): {r: tot[(c, a)][r] for r in reps} for a in (ARM, OTHER)}
                return ae.compare(sub, c, ARM, OTHER), sub
            first, _ = read(FIRST)
            near = abs(first["ratio_of_medians"] - 1) < 3 * statistics.stdev(first["per_rep"])
            res, sub = read(ALL if near else FIRST)
            whole, _ = read(ALL)
            detail["/".join(c)] = {
                "B1_vs_incremental": res, "tie_round_read": near,
                "backward_median_total_ms": round(statistics.median(sub[(c, ARM)].values()) / 1e6, 3),
                "incremental_median_total_ms": round(statistics.median(sub[(c, OTHER)].values()) / 1e6, 3),
                "first_five": {k: first[k] for k in ("ratio_of_medians", "ci95", "outcome")},
                "all_ten": {k: whole[k] for k in ("ratio_of_medians", "ci95", "outcome")}}
            counts[res["outcome"]] += 1
    out = {"arm": ARM, "against": OTHER, "source": [p.relative_to(ROOT).as_posix() for p in CSVS],
           "commits": sorted({k[0] for k in prov}), "cells": len(cells), "values_compared": compared, "problems": problems,
           "counts": {"B1_vs_incremental": dict(counts)}, "cells_detail": detail}
    dst = CSVS[0].parent
    (dst / "analysis.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    f = lambda r: f"{r['ratio_of_medians']} [{r['ci95'][0]}, {r['ci95'][1]}] {r['outcome']}"
    lines = ["# Experiment 16, backward update against the incremental arm, paired campaign "
             "(generated by analysis/analyze_backward_paired.py)", "",
             f"Ratio = {ARM} over {OTHER} (below 1: the backward update is faster).", "",
             "| cell | backward median ms | incremental median ms | ratio [95% interval] outcome | runs | all ten runs |",
             "|---|---|---|---|---|---|"]
    for k, d in detail.items():
        lines.append(f"| {k} | {d['backward_median_total_ms']} | {d['incremental_median_total_ms']} | "
                     f"{f(d['B1_vs_incremental'])} | {d['B1_vs_incremental']['repetitions']} | {f(d['all_ten'])} |")
    lines += ["", f"Counts: {json.dumps(dict(counts))}",
              f"Integrity: {len(problems)} problems; {compared} values compared."] + [f"- {p}" for p in problems[:20]]
    (dst / "analysis.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 1 if problems or not compared else 0


if __name__ == "__main__":
    sys.exit(main())
