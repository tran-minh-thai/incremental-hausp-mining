#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the self-check of the anchored backward update (BackwardUpdateCheck) and keep its record.

Counts only (no times): the record goes to results-invariant/backward-update/<label>/ with the full output, the
per-batch table and run_meta.json (command, commit, tree state, JAR digest, Java version, host).

Usage:
  python3 analysis/run_backward_check.py --label random400-seed7 -- --random 400 --seed 7
  python3 analysis/run_backward_check.py --label TAFENG-L5-xi1.49e-3 -- --dataset datasets/maint/TAFENG-L5 --xi 0.0014865088937534012
  ... --fault stale|noTypeI|noStep4 after the "--" for a fault-injection run (the check must then exit 1).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--heap", default="16g")
    ap.add_argument("--java", default="java")
    ap.add_argument("--expect-fail", action="store_true", help="a fault-injection run: exit status 1 is the pass")
    ap.add_argument("rest", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    rest = a.rest[1:] if a.rest[:1] == ["--"] else a.rest
    jar = ROOT / "build" / "incremental-hausp-mining-1.0.0.jar"
    if not jar.exists():
        sys.exit(f"refusing: {jar} not found; run mvn -q package -DskipTests")
    if any(p.stat().st_mtime > jar.stat().st_mtime for p in (ROOT / "src").rglob("*.java")):
        sys.exit(f"refusing: {jar} is older than src/")
    out = ROOT / "results-invariant" / "backward-update" / a.label
    if out.exists():
        sys.exit(f"refusing: {out} exists (one directory per run)")
    out.mkdir(parents=True)
    cmd = [a.java, f"-Xmx{a.heap}", "-cp", jar.relative_to(ROOT).as_posix(), "BackwardUpdateCheck", *rest,
           "--out", out.relative_to(ROOT).as_posix()]
    t0 = time.time()
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (out / "output.txt").write_text(r.stdout + "\n--- stderr ---\n" + r.stderr, encoding="utf-8")
    git = lambda *x: subprocess.run(["git", "-C", str(ROOT), *x], capture_output=True, text=True).stdout.strip()
    dirty = git("status", "--porcelain", "--", "src", "pom.xml")
    meta = {"kind": "INVARIANT (counts and result sets; no times)",
            "command": "python3 analysis/run_backward_check.py " + " ".join(sys.argv[1:]),
            "java_command": " ".join(cmd), "exit": r.returncode, "expect_fail": a.expect_fail,
            "git_commit": git("rev-parse", "HEAD"), "tree": "clean" if not dirty else f"MODIFIED ({len(dirty.splitlines())} files)",
            "jar_sha256": hashlib.sha256(jar.read_bytes()).hexdigest(),
            "code_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "java": subprocess.run([a.java, "-version"], capture_output=True, text=True).stderr.splitlines()[:1],
            "host": platform.node(), "date": time.strftime("%Y-%m-%d %H:%M:%S"), "wall_s": round(time.time() - t0, 1),
            "last_line": (r.stdout.strip().splitlines() or [""])[-1]}
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(meta["last_line"], f"(exit {r.returncode})")
    import re
    m = re.match(r"compared (\d+) batches, (\d+) result patterns; disagreements: (\d+)", meta["last_line"])
    if not m or int(m.group(2)) == 0:
        sys.exit("no comparison was made (zero patterns or no summary line): unverified, not passed")
    if "BUDGET" in r.stdout:
        sys.exit("incomplete: a batch exceeded the node budget (see output.txt); not a pass")
    ok = (r.returncode == 1 and int(m.group(3)) > 0) if a.expect_fail else (r.returncode == 0 and int(m.group(3)) == 0)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
