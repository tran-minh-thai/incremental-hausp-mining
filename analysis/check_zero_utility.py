#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""EHAUSM, U-HPAUSM and IncHAUSP-BT on random databases where item occurrences have utility 0, and the zeros of the datasets.

The three self-checks run with -Dcheck.zeros=true: a third of the random sequences have utilities 0 only, and a third of the
other occurrences utility 0. Without a fault each must exit 0, which needs something to have been compared. The fault "zero"
brings back the error that made both static miners stop with an index out of bounds: it must make their checks fail.
Then the occurrences of utility 0 are counted in the inputs under datasets/maint/ (weekly schedule: every line of a dataset).
Written, with the commit and the hash of the JAR, to results-invariant/zero-utility-check/<date>.txt.

Usage: python3 analysis/check_zero_utility.py [--jobs 6]
"""
import argparse
import datetime
import hashlib
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = [("EhausmCheck", "random", "300", s) for s in ("5", "6")] + [("UhpausmCheck", "random", "200", s) for s in ("5", "6")] \
    + [("IncHAUSP_BTCheck", "200", s, c) for s, c in (("5", "0"), ("6", "5"), ("7", "10"))]
FAULTY = [("EhausmCheck", "random", "50", "5", "zero"), ("UhpausmCheck", "random", "50", "5", "zero")]


def zeros(cell):
    p = ROOT / "datasets" / "maint" / cell / "db_seq.txt"
    if not p.exists():
        return cell, None, None
    n = z = 0
    with p.open("rb") as fh:
        for line in fh:
            n += line.count(b"[")
            z += len(re.findall(rb"\[0+\]", line))
    return cell, n, z


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=6)
    a = ap.parse_args()
    jar, = (ROOT / "build").glob("incremental-hausp-mining-*.jar")

    def run(c):
        p = subprocess.run(["java", "-Xmx1g", "-Dcheck.zeros=true", "-cp", str(jar), *c], capture_output=True, text=True)
        out = (p.stdout + p.stderr).strip().splitlines() or [""]
        return c, p.returncode, next((x for x in out if x.startswith("Exception")), out[-1])
    with ThreadPoolExecutor(a.jobs) as ex:
        data = [ex.submit(zeros, f"{d}-W8") for d in ("TAFENG", "REES46_MULTI", "REES46_COSMETICS", "HM")]
        res = list(ex.map(run, RUNS + FAULTY))
        data = [f.result() for f in data]
    git = lambda *x: subprocess.run(["git", *x], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = len(git("status", "--porcelain", "--", "src").splitlines())
    lines = [f"# commit {git('rev-parse', 'HEAD')}, {dirty} modified files under src, jar sha256 {hashlib.sha256(jar.read_bytes()).hexdigest()[:16]}"]
    lines += [f"{' '.join(c)} | exit {rc} | {out}" for c, rc, out in res]
    lines += [f"{c}: " + ("input absent, not counted" if n is None else f"{n} item occurrences, {z} of utility 0") for c, n, z in data]
    bad = [c for c, rc, _ in res if (rc != 0) != (c in FAULTY)]
    lines.append(f"{len(res)} configurations, {len(FAULTY)} with the fault; not as expected: {len(bad)}")
    out = ROOT / "results-invariant" / "zero-utility-check" / f"{datetime.date.today()}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    print("\n".join(lines))
    print("check_zero_utility:", "FAIL" if bad else "PASS")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
