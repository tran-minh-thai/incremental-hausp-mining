#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Count, on every cell of experiment 17, the nodes IncHAUSP-BT computes from the stored sequences (class UpdateWork).

The counts do not depend on the machine. Every other column is compared with the timed runs of the measurement machine
(results-gen2/batch-update), batch by batch; exit 1 if one differs or a cell is missing.
Output: results-invariant/update-work/<CELL>_<minUtil>.tsv, whose first line names the commit and the JAR.

Usage: python3 analysis/count_update_work.py [--jobs 3] [--heap 6g] [--only NAME-SCHEDULE ...] [--check]
"""
import argparse
import csv
import hashlib
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
import run_batch_update_results as res  # noqa: E402

OUT = ROOT / "results-invariant" / "update-work"
TIMED = ROOT / "results-gen2" / "batch-update" / "exp17" / "experiment17_batch_update.csv"
SAME = ("patterns", "nodes", "tree_size", "occurrences", "mined_again", "positions_changed", "positions_evaluated")


def path(cell, xi):
    return OUT / f"{cell}_{xi}.tsv"


def table(p):
    if not p.exists():
        return []
    return list(csv.DictReader((l for l in p.read_text().splitlines() if not l.startswith("#")), delimiter="\t"))


def compare():
    timed = {}
    for r in csv.DictReader(l for l in TIMED.read_text().splitlines() if not l.startswith("#")):
        if r["dataset"] != "dataset" and r["arm"] == res.ARMS[0] and r["rep"] == "1":
            timed[(f"{r['dataset']}-{r['schedule']}", float(r["xi"]), r["batch"])] = r
    seen = bad = 0
    for cell, xi in res.CELLS:
        rows = table(path(cell, xi))
        if len(rows) != res.batches(cell):
            bad += 1
            print(f"count_update_work: {cell} {xi}: {len(rows)} of {res.batches(cell)} batches")
        for r in rows:
            for c in SAME:
                seen += 1
                if r[c] != timed[(cell, float(xi), r["batch"])][c]:
                    bad += 1
                    print(f"count_update_work: {cell} {xi} batch {r['batch']} {c}: {r[c]}, timed run {timed[(cell, float(xi), r['batch'])][c]}")
    # the added cell: its timed runs come from another campaign; until then, only the patterns can be compared
    for cell, xi in res.ADDED:
        rows, ref = table(path(cell, xi)), table(ROOT / "results-invariant" / "streamed-result" / f"{cell}_{xi}_{res.ARMS[0]}.tsv")
        if [(r["patterns"], r["mined_again"]) for r in rows] != [(r["patterns"], r["mined_again"]) for r in ref] or not rows:
            bad += 1
            print(f"count_update_work: {cell} {xi}: patterns or re-mined batches differ from the streamed result, or were not counted")
        seen += 2 * len(rows)
    print(f"count_update_work: {len(res.CELLS) + len(res.ADDED)} cells, {seen} values compared with the recorded runs, {bad} problems; {'PASS' if seen and not bad else 'FAIL'}")
    return 0 if seen and not bad else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--heap", default="6g")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        return compare()
    git = lambda *x: subprocess.run(["git", *x], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    if git("status", "--porcelain", "--", "src"):
        print("count_update_work: src/ has uncommitted changes; the commit written into the files would not describe the code")
        return 1
    jar, = (ROOT / "build").glob("incremental-hausp-mining-*.jar")
    head = f"# commit {git('rev-parse', 'HEAD')}, jar sha256 {hashlib.sha256(jar.read_bytes()).hexdigest()[:16]}, size limit 10"
    OUT.mkdir(parents=True, exist_ok=True)

    def run(t):
        p = subprocess.run(["java", f"-Xmx{a.heap}", "-cp", str(jar), "UpdateWork", f"datasets/maint/{t[0]}", t[1], "10"], cwd=ROOT,
                           capture_output=True, text=True)
        if p.returncode == 0:
            path(*t).write_bytes(f"{head}\n{p.stdout}".encode("utf-8"))
        print(f"{t[0]} {t[1]} exit {p.returncode} {p.stderr.strip()[-200:]}", flush=True)
    todo = [t for t in res.CELLS + res.ADDED if (not a.only or t[0] in a.only) and len(table(path(*t))) != res.batches(t[0])]
    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(run, todo))
    return compare()


if __name__ == "__main__":
    sys.exit(main())
