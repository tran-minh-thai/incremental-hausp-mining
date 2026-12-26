#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Result digests of the arms of experiment 17 after every batch, on every cell of the campaign (no times).

Each (cell, arm) is a JVM of Experiment17Runner with --mode result; its rows go to
results-probe/inchausp-bt-results/<DATASET-SCHEDULE>_<xi>_<arm>/exp17/experiment17_results.csv. A finished run is not
repeated. The rows do not depend on the machine: pattern counts, counts by length, work counters and a SHA-256 over the
sorted lines "pattern TAB utility". Then every batch of the two trees is compared with the same batch of EHAUSM-2020 and
the outcome is written to summary.json; exit 1 when a batch differs or is missing.

Usage: python3 analysis/run_batch_update_results.py [--jobs 3] [--heap 8g] [--only NAME-SCHEDULE ...] [--check]
       --check compares the recorded runs without running any
"""
import argparse
import csv
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results-probe" / "inchausp-bt-results"
ARMS = ("IncHAUSP-BT", "IncHAUSP-BT[forward]", "EHAUSM-2020")
XI = {"TAFENG": ("0.001006556457468284", "0.001363134665831572", "0.0014865088937534012"),
      "REES46_COSMETICS": ("1.1048543456039807E-4", "1.5625E-4", "2.2097086912079613E-4"),
      "REES46_MULTI": ("7.8125E-5", "2.51639114367071E-4", "0.0014865088937534012"),
      "HM": ("2.6450303651111185E-5", "9.702014156824094E-5", "2.627801297667858E-4")}
#: left out by day: its second day has tens of millions of patterns
EXCLUDED = {("REES46_MULTI-D56", "7.8125E-5")}
ADDED = sorted(EXCLUDED)            # measured later, plan added-cells
CELLS = [(f"{d}-{s}", x) for d in XI for s in ("W8", "D56") for x in XI[d] if (f"{d}-{s}", x) not in EXCLUDED]


def where(cell, xi, arm):
    return OUT / f"{cell}_{xi}_{arm.replace('[', '_').replace(']', '')}"


def rows(cell, xi, arm):
    p = where(cell, xi, arm) / "exp17" / "experiment17_results.csv"
    if not p.exists():
        return []
    with p.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(x for x in fh if not x.startswith("#")))


def batches(cell):
    """Batches of a cell, the load of the base included: 1 + 8 weeks or 1 + 56 days. The inputs are not in the repository;
    where they are present, their number must be the same."""
    n = 1 + {"W8": 8, "D56": 56}[cell.rsplit("-", 1)[1]]
    f = ROOT / "datasets" / "maint" / cell / "sizes.txt"
    if f.exists() and len(f.read_text(encoding="utf-8").split(",")) != n:
        raise SystemExit(f"run_batch_update_results: {cell} does not have {n} batches in {f.relative_to(ROOT).as_posix()}")
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--heap", default="8g")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if not a.check:
        jar, = [p for p in (ROOT / "build").glob("incremental-hausp-mining-*.jar")]
        todo = [(c, x, m) for c, x in CELLS for m in ARMS if not a.only or c in a.only]
        todo = [t for t in todo if [r["status"] for r in rows(*t)] != ["OK"] * batches(t[0])]

        def run(t):
            d = where(*t)
            for p in d.rglob("*.csv"):                      # rows of an interrupted run
                p.unlink()
            t0 = time.time()
            p = subprocess.run(["java", f"-Xmx{a.heap}", "-XX:+UseG1GC", "-jar", jar.relative_to(ROOT).as_posix(), "--exp", "17",
                                "--dataset", t[0].lower(), "--algo", t[2], "--xi", t[1], "--rep", "1", "--mode", "result",
                                "--results-dir", d.relative_to(ROOT).as_posix()], cwd=ROOT, capture_output=True, text=True)
            print(f"{t[0]} {t[1]} {t[2]} exit {p.returncode} {time.time() - t0:.0f} s, {len(rows(*t))} of {batches(t[0])} batches"
                  + ("" if p.returncode == 0 else " | " + (p.stdout + p.stderr).strip().splitlines()[-1][:200]), flush=True)
        with ThreadPoolExecutor(a.jobs) as ex:
            list(ex.map(run, todo))
    cells, bad, commits = {}, 0, set()
    for c, x in CELLS:
        ref = {r["batch"]: (r["patterns"], r["digest"]) for r in rows(c, x, ARMS[2])}
        n = len(ref)
        for m in ARMS:
            p = where(c, x, m) / "exp17" / "experiment17_results.csv"
            if p.exists():
                commits |= {w for line in p.read_text().splitlines() if line.startswith("#") for w in line.split() if w.startswith(("git=", "tree="))}
        d = {}
        for m in ARMS[:2]:
            got = {r["batch"]: (r["patterns"], r["digest"]) for r in rows(c, x, m)}
            d[m] = {"compared": len(set(got) & set(ref)), "different": sum(got[b] != ref[b] for b in set(got) & set(ref)),
                    "mined_again": sum(r["mined_again"] == "1" for r in rows(c, x, m))}
            bad += d[m]["different"] + (len(got) != n or n == 0)
        cells[f"{c} {x}"] = {"batches": n, "patterns": [int(r["patterns"]) for r in rows(c, x, ARMS[2])],
                             "max_length": max((int(p.split(":")[0]) for r in rows(c, x, ARMS[2]) for p in r["lengths"].split("|") if p), default=0), **d}
    tot = {m: (sum(v[m]["compared"] for v in cells.values()), sum(v[m]["different"] for v in cells.values())) for m in ARMS[:2]}
    out = {"cells": len(cells), "provenance": sorted(commits), "compared_and_different": tot, "detail": cells}
    if not a.check:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "summary.json").write_bytes((json.dumps(out, indent=1) + "\n").encode("utf-8"))
    print(f"run_batch_update_results: {len(cells)} cells; compared and different by arm {tot}; {'PASS' if bad == 0 else 'FAIL'}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
