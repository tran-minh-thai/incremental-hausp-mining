#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Largest live heap of experiment 17 on the weekly cells (plan added-cells): median over repetitions of the maximum over batches.

The list of objects read from the file is emptied once the arm has built its structures. "build" is the largest value up to
that moment, "work" the largest after it (differences and search), "peak" the larger of the two; "read" is what the heap holds
once the file has been read, which for the incremental arms includes the state kept from the batch before.

Integrity checks (exit 1 if one fails): every row OK; one clean commit and one environment, with the JVM, heap and host of
the timed runs; between their commits, no source file changed but those listed in MAY_DIFFER; every cell, arm and repetition
with every batch; at least MIN_SAMPLES readings in every batch; in every batch, read <= build, end <= work, peak the larger of
build and work; every deterministic column equal to the timed runs.

Usage: python3 analysis/analyze_live_heap.py [--dir results-gen2/added-cells/live-mem] [--partial]
       --partial: a probe twin; cells and repetitions may be missing and the environment may differ
"""
import argparse
import json
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
import analyze_batch_update as abu  # noqa: E402

TIMED = ROOT / "results-gen2" / "batch-update" / "exp17" / "experiment17_batch_update.csv"
MIN_SAMPLES = 20
#: Runner, checkers and counters; and the three arms, which got a call when the input list is no longer read, a way to hand out
#: patterns one by one for a check, and a test that skips sequences of utility 0, which no dataset has (check_zero_utility.py).
MAY_DIFFER = {f"src/main/java/{n}.java" for n in ("Experiment17Runner", "UpdateWork", "StreamedResult", "BackwardUpdateCheck", "EhausmCheck",
                                                  "UhpausmCheck", "IncHAUSP_BTCheck", "EhausmTruong2020", "UhpausmDuong2025", "IncHAUSP_BT",
                                                  "ExperimentConfig", "ResultChange")}
VALUES = {"peak": "live_peak_bytes", "build": "live_build_bytes", "work": "live_work_bytes", "read": "live_read_bytes"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="results-gen2/added-cells/live-mem")
    ap.add_argument("--partial", action="store_true")
    a = ap.parse_args()
    base, problems, compared = ROOT / a.dir, [], 0
    prov, rows = abu.ae.read(base / "exp17" / "experiment17_live_heap.csv")
    timed_prov, timed_rows = abu.ae.read(TIMED)
    table, timed = abu.index(rows), abu.index(timed_rows)
    if len({k[:5] for k in prov}) != 1 or any(k[4] != "clean" for k in prov):
        problems.append(f"not one clean commit and environment: {sorted(map(str, prov))}")
    elif not a.partial:
        (p,), (q,) = {k[:5] for k in prov}, {k[:5] for k in timed_prov}
        if p[1:] != q[1:]:
            problems.append(f"environment {p[1:]} differs from that of the timed runs {q[1:]}")
        d = subprocess.run(["git", "diff", "--name-only", q[0], p[0], "--", "src", "pom.xml"], cwd=ROOT, capture_output=True, text=True)
        if d.returncode or set(d.stdout.split()) - MAY_DIFFER:
            problems.append(f"code changed since the timed runs: {d.stdout.split() or d.stderr}")
    problems += [f"{sum(r['status'] != 'OK' for r in rows)} rows not OK"] if any(r["status"] != "OK" for r in rows) else []
    fewest, out = None, {}
    for c, x in abu.MEM_CELLS:
        cell, line = (c, float(x)), {}
        for arm in abu.res.ARMS:
            k = (cell, arm, "0" if arm == abu.EHAUSM else "10.0")
            runs = table.get(k, {})
            if set(runs) != set(abu.MEM_REPS) and not (a.partial and runs):
                if not a.partial:
                    problems.append(f"{k}: repetitions {sorted(runs)}")
                    continue
            for rp, batches in runs.items():
                if set(batches) != set(range(abu.res.batches(c))):
                    problems.append(f"{k} rep {rp}: {len(batches)} batches")
                for b, r in batches.items():
                    fewest = min(fewest or 10 ** 9, int(r["samples"]))
                    v = {n: int(r[f"live_{n}_bytes"]) for n in ("peak", "read", "build", "work", "end")}
                    if v["read"] > v["build"] or v["end"] > v["work"] or v["peak"] != max(v["build"], v["work"]):
                        problems.append(f"{k} rep {rp} batch {b}: inconsistent readings {v}")
                    for col in abu.DET:
                        compared += 1
                        if r[col] != timed[k][1][b][col]:
                            problems.append(f"{k} rep {rp} batch {b}: {col} {r[col]}, timed run {timed[k][1][b][col]}")
            if runs:
                line[arm] = {"runs": len(runs)}
                for name, col in VALUES.items():
                    v = [max(int(r[col]) for r in batches.values()) / 1e6 for batches in runs.values()]
                    line[arm][name] = {"median": round(statistics.median(v), 1), "min": round(min(v), 1), "max": round(max(v), 1)}
        if line:
            out[f"{c}/{float(x)}"] = line
    if fewest is None or fewest < MIN_SAMPLES:
        problems.append(f"a batch has {fewest} readings of the heap, at least {MIN_SAMPLES} wanted")
    lines = ["# Live heap of experiment 17 (generated by analysis/analyze_live_heap.py)", "",
             "Largest live heap over the batches of a run, MB (10^6 bytes), as build phase / rest: medians over repetitions; then the ratio of the "
             "two arms for the larger of the two phases and for the rest alone.", "",
             "| cell | " + " | ".join(abu.res.ARMS) + " | " + abu.BT + " / " + abu.EHAUSM + ", largest | rest |", "|---|---|---|---|---|---|"]
    for k, v in out.items():
        both = abu.BT in v and abu.EHAUSM in v
        lines.append(f"| {k} | " + " | ".join(f"{v[m]['build']['median']} / {v[m]['work']['median']}" if m in v else "-" for m in abu.res.ARMS)
                     + "".join(f" | {v[abu.BT][n]['median'] / v[abu.EHAUSM][n]['median']:.2f}" if both else " | -" for n in ("peak", "work")) + " |")
    lines += ["", f"Integrity: {len(problems)} problems; {compared} values compared with the timed runs; fewest readings in a batch: {fewest}."]
    lines += [f"- {p}" for p in problems[:30]]
    (base / "analysis.json").write_bytes((json.dumps({"problems": problems, "values_compared": compared, "fewest_samples": fewest,
                                                       "live_heap_mb": out}, indent=1) + "\n").encode("utf-8"))
    (base / "analysis.md").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    print("\n".join(lines))
    return 1 if problems or not compared else 0


if __name__ == "__main__":
    sys.exit(main())
