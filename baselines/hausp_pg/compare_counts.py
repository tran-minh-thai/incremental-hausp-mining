#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare the per-batch output of HAUSP-PG (HauspPgDriver CSVs) with the independent re-miner of experiment 16.

The public HAUSP-PG code records no pattern, so the comparison is on counts: for every (dataset, schedule, xi, batch)
present in a driver CSV, the pattern count must equal the Remine-PEAU count of experiment 16 (repetition 1), and the
deterministic columns lines, appended and sequences must agree, since both describe the same cumulative database.
HAUSP-PG compares against minAU = (int) (xi x u(D)), the re-miner against xi x u(D); a count difference confined to
patterns with average utility in [minAU, xi x u(D)) would be that rounding, so any difference is reported, not
excused. Prints the number of batches and cells compared; exit 1 on any difference or when nothing was compared.

Usage: python3 baselines/hausp_pg/compare_counts.py [--probe DIR] [--reference CSV] [--fault]
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE = ROOT / "results-probe" / "hausp-pg-probe"
REFERENCE = ROOT / "results-gen2" / "end-to-end" / "exp16" / "experiment16_end_to_end.csv"


def rows(path: Path):
    with path.open() as f:
        return list(csv.DictReader(l for l in f if not l.startswith("#")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", type=Path, default=PROBE)
    ap.add_argument("--reference", type=Path, default=REFERENCE)
    ap.add_argument("--fault", action="store_true", help="add 1 to one HAUSP-PG count; the comparison must then fail")
    a = ap.parse_args()
    ref = {}
    for r in rows(a.reference):
        if r["arm"] == "Remine-PEAU" and r["rep"] == "1" and r["status"] == "OK":
            ref[(r["dataset"], r["schedule"], float(r["xi"]), int(r["batch"]))] = r
    got = [r for f in sorted(a.probe.rglob("*.csv")) for r in rows(f) if r["arm"] == "HAUSP-PG"]
    if a.fault and got:
        got[len(got) // 2]["patterns"] = str(int(got[len(got) // 2]["patterns"]) + 1)
    diffs, compared, cells, missing, not_ok = [], 0, set(), [], []
    for r in got:
        k = (r["dataset"], r["schedule"], float(r["xi"]), int(r["batch"]))
        if r["status"] != "OK":
            not_ok.append(k)
            continue
        if k not in ref:
            missing.append(k)
            continue
        compared += 1
        cells.add(k[:3])
        for col in ("patterns", "lines", "appended", "sequences"):
            if r[col] != ref[k][col]:
                diffs.append((k, col, r[col], ref[k][col]))
    print(f"compared {compared} batches in {len(cells)} cells; differences {len(diffs)}; "
          f"without reference {len(missing)}; not OK {len(not_ok)}")
    for d in diffs[:20]:
        print("  DIFF", d)
    for k in missing[:5]:
        print("  NO REFERENCE", k)
    for k in not_ok[:5]:
        print("  NOT OK", k)
    sys.exit(0 if compared and not diffs and not missing else 1)


if __name__ == "__main__":
    main()
