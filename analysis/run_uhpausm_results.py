#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Result digests of U-HPAUSM after every batch on every cell of experiment 17, against those of EHAUSM (no times).

The rows go beside those of analysis/run_batch_update_results.py, whose format and cells are used; the outcome goes to
summary-u-hpausm.json there. Exit 1 when a batch differs or is missing.

Usage: python3 analysis/run_uhpausm_results.py [--jobs 3] [--heap 8g] [--check]
       --check compares the recorded runs without running any
"""
import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
import run_batch_update_results as res  # noqa: E402

ARM, EHAUSM = "U-HPAUSM-2025", res.ARMS[2]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--heap", default="8g")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if not a.check:
        jar, = (ROOT / "build").glob("incremental-hausp-mining-*.jar")

        def run(t):
            d = res.where(*t, ARM)
            for p in d.rglob("*.csv"):                      # rows of an interrupted run
                p.unlink()
            t0 = time.time()
            p = subprocess.run(["java", f"-Xmx{a.heap}", "-XX:+UseG1GC", "-jar", jar.relative_to(ROOT).as_posix(), "--exp", "17",
                                "--dataset", t[0].lower(), "--algo", ARM, "--xi", t[1], "--rep", "1", "--mode", "result",
                                "--results-dir", d.relative_to(ROOT).as_posix()], cwd=ROOT, capture_output=True, text=True)
            print(f"{t[0]} {t[1]} exit {p.returncode} {time.time() - t0:.0f} s, {len(res.rows(*t, ARM))} of {res.batches(t[0])} batches"
                  + ("" if p.returncode == 0 else " | " + (p.stdout + p.stderr).strip().splitlines()[-1][:200]), flush=True)
        todo = [t for t in res.CELLS if [r["status"] for r in res.rows(*t, ARM)] != ["OK"] * res.batches(t[0])]
        with ThreadPoolExecutor(a.jobs) as ex:
            list(ex.map(run, todo))
    cells, bad, compared, commits = {}, 0, 0, set()
    for c, x in res.CELLS:
        mine, ref = ({int(r["batch"]): r for r in res.rows(c, x, m)} for m in (ARM, EHAUSM))
        want = set(range(res.batches(c)))
        differ = sum(any(mine[b][k] != ref[b][k] for k in ("patterns", "digest", "lengths")) for b in want & set(mine) & set(ref))
        compared += len(want & set(mine) & set(ref))
        bad += differ + (set(mine) != want or set(ref) != want)
        nodes = [sum(int(r["nodes"]) for b, r in t.items() if b) for t in (mine, ref)]
        cells[f"{c} {x}"] = {"compared": len(want & set(mine) & set(ref)), "different": differ, "nodes": nodes[0], "nodes_ehausm": nodes[1]}
        f = res.where(c, x, ARM) / "exp17" / "experiment17_results.csv"
        if f.exists():
            commits |= {w for line in f.read_text().splitlines() if line.startswith("#") for w in line.split() if w.startswith(("git=", "tree="))}
    if not a.check:
        (res.OUT / "summary-u-hpausm.json").write_bytes((json.dumps(
            {"cells": len(cells), "provenance": sorted(commits), "batches_compared": compared, "detail": cells}, indent=1) + "\n").encode("utf-8"))
    print(f"run_uhpausm_results: {len(cells)} cells, {compared} batches compared with EHAUSM, problems {bad}; provenance {sorted(commits)}; "
          + ("PASS" if bad == 0 and compared else "FAIL"))
    return 0 if bad == 0 and compared else 1


if __name__ == "__main__":
    sys.exit(main())
