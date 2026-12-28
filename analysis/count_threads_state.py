#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The tree and the counters of IncHAUSP-BT over 2 to 16 threads against those of one thread (results-invariant/threads-state).

Every line of MulticoreCheck is one batch: patterns, nodes, size, whether the batch was mined again, positions read, and a hash over
every node of the tree with its utility, bounds and stored sums. All values must equal those of one thread; the counts of one thread
must equal those of the timed runs (batch-update and added-cells of results-gen2). A batch that is mined again leaves no tree; it must be the
same batches for every number of threads. Exit 1 on a difference, a missing run or a missing batch.

Usage: python3 analysis/count_threads_state.py
"""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "results-invariant" / "threads-state"
THREADS = (2, 4, 8, 16)
LOWEST = {"HM": 2.6450303651111185e-05, "TAFENG": 0.001006556457468284, "REES46_COSMETICS": 1.1048543456039807e-04, "REES46_MULTI": 7.8125e-05}
BATCHES = {f"{d}-{s}": n for d in LOWEST for s, n in (("W8", 9), ("D56", 57))}
TIMED = [ROOT / "results-gen2" / d / "exp17" / "experiment17_batch_update.csv" for d in ("batch-update", "added-cells")]


def table(p):
    with open(p, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def main() -> int:
    problems, compared, against_timed = [], 0, 0
    timed = []
    for p in TIMED:
        with open(p, encoding="utf-8", newline="") as f:
            timed += [r for r in csv.DictReader(l for l in f if not l.startswith("#")) if float(r["xi"]) == LOWEST[r["dataset"]] and r["arm"] == "IncHAUSP-BT" and r["cap"] == "10.0"]
    for data, n in BATCHES.items():
        one = table(DIR / f"{data}.threads1.tsv")
        if len(one) != n or any(not r["state"] for r in one):
            problems.append(f"{data}, one thread: {len(one)} of {n} batches, or a batch without a state")
        for t in THREADS:
            other = table(DIR / f"{data}.threads{t}.tsv")
            if len(other) != n:
                problems.append(f"{data}, {t} threads: {len(other)} of {n} batches")
            for a, b in zip(one, other):
                compared += len(a)
                problems += [f"{data}, {t} threads, batch {a['batch']}: {c} {b[c]} against {a[c]}" for c in a if a[c] != b[c]]
        pat = {}
        for r in timed:
            if f"{r['dataset']}-{r['schedule']}" == data:
                pat.setdefault(int(r["batch"]), set()).add((r["patterns"], r["mined_again"]))
        for a in one:
            against_timed += 1
            if pat.get(int(a["batch"])) != {(a["patterns"], a["mined_again"])}:
                problems.append(f"{data}, batch {a['batch']}: {a['patterns']} patterns, mined again {a['mined_again']}; {pat.get(int(a['batch']))} in the timed runs")
    for p in problems[:20]:
        print("count_threads_state: " + p)
    print(f"count_threads_state: {compared} values compared with one thread, {against_timed} batches with the timed runs, {len(problems)} problems; {'FAIL' if problems or not compared else 'PASS'}")
    return 1 if problems or not compared else 0


if __name__ == "__main__":
    sys.exit(main())
