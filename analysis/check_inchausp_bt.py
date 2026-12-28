#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check IncHAUSP-BT against the definitions on random small databases (class IncHAUSP_BTCheck), then with injected faults.

Each configuration is a JVM: a number of databases, a seed, a size limit (0: none) and a fault. Without a fault the JVM
must exit 0, which needs every kind of comparison to have happened; with a fault it must exit 1. Counts are printed and
written, with the commit and the hash of the JAR, to results-invariant/inchausp-bt-check/<date>.txt.

Usage: python3 analysis/check_inchausp_bt.py [--jobs 4]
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
CLEAN = [(200, 100 + int(c), c, "") for c in ("2", "4", "5", "6", "10", "14", "20", "30")] + [(400, 1, "0", ""), (400, 2, "10", "")]
FAULTS = [(60, 1, "0", "old"), (60, 1, "0", "gain"), (60, 1, "0", "enter"), (60, 1, "0", "kids"), (200, 102, "2", "miner")]
#: the size tested only when an evaluation starts lets a tree through rarely, so its fault runs over several limits
CAP_FAULTS = [(60, 100 + int(c), c, "cap") for c in ("2", "4", "5", "6", "8", "10")]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    jars = [p for p in (ROOT / "build").glob("incremental-hausp-mining-*.jar")]
    if len(jars) != 1:
        print(f"check_inchausp_bt: expected one JAR in build/, found {len(jars)}; run mvn -q package -DskipTests")
        return 1

    def run(c):
        p = subprocess.run(["java", "-Xmx1g", "-cp", str(jars[0]), "IncHAUSP_BTCheck", *map(str, c)], capture_output=True, text=True)
        out = (p.stdout + p.stderr).strip().splitlines()
        return c, p.returncode, out[-1] if out else ""
    with ThreadPoolExecutor(a.jobs) as ex:
        res = list(ex.map(run, CLEAN + FAULTS + CAP_FAULTS))
    git = lambda *x: subprocess.run(["git", *x], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = len(git("status", "--porcelain", "--", "src").splitlines())
    lines = [f"# commit {git('rev-parse', 'HEAD')}, {dirty} modified files under src, jar sha256 {hashlib.sha256(jars[0].read_bytes()).hexdigest()[:16]}"]
    bad, tot = 0, {}
    for (n, seed, cap, fault), rc, out in res:
        lines.append(f"databases={n} seed={seed} cap={cap} fault={fault or 'none'} exit={rc} | {out}")
        if not fault:
            bad += rc != 0
            for k, v in re.findall(r"(append terms|stored values|stored children|results|sizes) (\d+)", out):
                tot[k] = tot.get(k, 0) + int(v)
    caught = {f: any(rc == 1 for (_, _, _, g), rc, _ in res if g == f) for f in ("old", "gain", "enter", "kids", "cap", "miner")}
    bad += sum(not v for v in caught.values())
    lines.append(f"compared without a fault: {tot}; failed configurations {sum(rc != 0 for (_, _, _, f), rc, _ in res if not f)} of {len(CLEAN)}; "
                 f"faults caught: {caught}")
    out = ROOT / "results-invariant" / "inchausp-bt-check" / f"{datetime.date.today()}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    print("\n".join(lines))
    print("check_inchausp_bt:", "PASS" if bad == 0 and all(tot.values()) and len(tot) == 5 else "FAIL")
    return 0 if bad == 0 and len(tot) == 5 and all(tot.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
