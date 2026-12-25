#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check U-HPAUSM (class UhpausmCheck): the running example of its paper, random databases against exhaustive enumeration and
against EHAUSM, then the same with injected faults.

Each configuration is a JVM. Without a fault it must exit 0, which needs something to have been compared; with a fault it
must exit 1. Counts are written, with the commit and the hash of the JAR, to results-invariant/uhpausm-check/<date>.txt.

Usage: python3 analysis/check_uhpausm.py [--jobs 4]
"""
import argparse
import datetime
import hashlib
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAULTS = ("reduce", "cmap", "width", "depth", "depth1")
RUNS = [("example",)] + [("random", "500", str(seed)) for seed in (20261225, 1, 2, 3)]
FAULTY = [("example", f) for f in FAULTS] + [("random", "100", "7", f) for f in FAULTS]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    jar, = (ROOT / "build").glob("incremental-hausp-mining-*.jar")

    def run(c):
        p = subprocess.run(["java", "-Xmx1g", "-cp", str(jar), "UhpausmCheck", *c], capture_output=True, text=True)
        return c, p.returncode, ((p.stdout + p.stderr).strip().splitlines() or [""])[-1]
    with ThreadPoolExecutor(a.jobs) as ex:
        res = list(ex.map(run, RUNS + FAULTY))
    git = lambda *x: subprocess.run(["git", *x], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = len(git("status", "--porcelain", "--", "src").splitlines())
    lines = [f"# commit {git('rev-parse', 'HEAD')}, {dirty} modified files under src, jar sha256 {hashlib.sha256(jar.read_bytes()).hexdigest()[:16]}"]
    lines += [f"{' '.join(c)} | exit {rc} | {out}" for c, rc, out in res]
    bad = [c for c, rc, out in res if rc != (1 if c in FAULTY else 0) or "compared" not in out]
    lines.append(f"{len(res)} configurations, {len(FAULTY)} with a fault; not as expected: {len(bad)}")
    out = ROOT / "results-invariant" / "uhpausm-check" / f"{datetime.date.today()}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    print("\n".join(lines))
    print("check_uhpausm:", "FAIL" if bad else "PASS")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
