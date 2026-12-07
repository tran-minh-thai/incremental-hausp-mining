#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Which measured cells could the threshold rounding of HAUSP-UB before the fix have touched?

Before the fix, the extension threshold of a child of length c was computed as t*c + t (t = xi * totalU, a double),
the HAUSP test as t*(c+1). When t*c + t rounds above t*(c+1), a pattern of length c+1 whose utility is an integer in
[t*(c+1), t*c + t) is cut although it is a HAUSP. This tool lists, for every measured cell (dataset, schedule, xi) and
every batch, the child lengths c <= 1/xi + 1 where such an integer exists. A pattern of that length is the only one
the rounding can lose.

Counts only. Writes results-invariant/threshold-rounding/<stamp>/gaps.tsv and summary.json.
Usage: python3 analysis/check_threshold_gap.py
"""
import csv
import glob
import json
import math
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def batch_totals(d: Path):
    eui = {}
    for line in open(d / "db_eui.txt", encoding="utf-8"):
        if line.startswith("#") or not line.strip():
            continue
        a, b = re.split(r"[:\s,]+", line.strip())[:2]
        eui[int(a)] = int(b)
    lineu = []
    for line in open(d / "db_seq.txt", encoding="utf-8"):
        u = 0
        for t in line.split():
            if "[" in t:
                i = t.index("[")
                u += eui.get(int(t[:i]), 1) * int(t[i + 1:t.index("]")])
        lineu.append(u)
    sizes = [int(x) for x in open(d / "sizes.txt", encoding="utf-8").read().strip().split(",")]
    tot, s, out = 0, 0, []
    for n in sizes:
        tot += sum(lineu[s:s + n]); s += n; out.append(tot)
    return out


def main():
    cells = set()
    for f in glob.glob(str(ROOT / "results-gen2/end-to-end*/exp16/experiment16_end_to_end.csv")):
        for r in csv.DictReader(l for l in open(f, encoding="utf-8") if not l.startswith("#")):
            if r["schedule"] != "ALL":
                cells.add((r["dataset"], r["schedule"], r["xi"]))
    rows, checked = [], 0
    for ds, sch, x in sorted(cells):
        totals = batch_totals(ROOT / "datasets" / "maint" / f"{ds}-{sch}")
        xi = float(x)
        for b, T in enumerate(totals):
            t = xi * T
            for c in range(1, int(1 / xi) + 2):
                checked += 1
                lo, hi = t * (c + 1), t * c + t
                if hi > lo and math.ceil(lo) < hi:
                    rows.append((ds, sch, x, b, c + 1, math.ceil(lo)))
    out = ROOT / "results-invariant" / "threshold-rounding" / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True)
    with open(out / "gaps.tsv", "w", encoding="utf-8", newline="") as f:
        f.write("dataset\tschedule\txi\tbatch\tpattern_length\tutility_in_gap\n")
        for r in rows:
            f.write("\t".join(map(str, r)) + "\n")
    shortest = min((r[4] for r in rows), default=None)
    summary = {"cells": len(cells), "pairs_checked": checked, "pairs_with_gap": len(rows),
               "shortest_pattern_length_with_gap": shortest}
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(summary), out.relative_to(ROOT).as_posix())
    if not cells or checked == 0:
        raise SystemExit("no measured cell found: unverified")


if __name__ == "__main__":
    main()
