#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""PROBE (development machine; seconds are not measurements): does the memory layout explain why the search phase
of HAUSP-UB[prefix+noEUCS] is slower than that of HAUSP-UB[rebuild+noEUCS] on long-search cells?

Both arms do the same search work (equal candidate counts). The rebuild arm allocates every per-sequence array in one
pass in internal-id order; the prefix arm re-allocates the arrays of each touched sequence when it grows, at different
times. Variants of the prefix arm, selected with the JVM property hausp.probe.compact (probe branch only):
  prefix          no compaction (the measured arm)
  prefix+flat     after maintenance, per-sequence arrays copied to exact length in internal-id order
  prefix+roots    after maintenance, root lists rebuilt fresh (compactRoots)
  prefix+both     both
Hypothesis registered before the run: the search-phase ratio prefix/rebuild is above 1 without compaction and falls to
about 1 with prefix+flat or prefix+both; patterns and candidates are equal across all variants.

Usage: python3 analysis/probe_layout_compaction.py --dataset hm-l5 --xi 2.6450303651111185E-5 --reps 3
       [--variants rebuild prefix prefix+flat] [--warmup] [--java PATH] [--heap 24g]
--warmup runs the first variant once before the repetitions, into _warmup/ (ignored by the summary), so that the file
cache and the CPU frequency state are the same for every recorded run. Creating <tempdir>/hausp-stop stops the probe
after the run in progress; a stopped probe is not resumed (run it again from the start).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import tempfile
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VARIANTS = {"rebuild": ("HAUSP-UB[rebuild+noEUCS]", ""), "prefix": ("HAUSP-UB[prefix+noEUCS]", ""),
            "prefix+flat": ("HAUSP-UB[prefix+noEUCS]", "flat"), "prefix+roots": ("HAUSP-UB[prefix+noEUCS]", "roots"),
            "prefix+both": ("HAUSP-UB[prefix+noEUCS]", "flat,roots")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--xi", required=True)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--variants", nargs="+", default=list(VARIANTS))
    ap.add_argument("--heap", default="8g")
    ap.add_argument("--limit-s", default="3600")
    ap.add_argument("--java", default="java")
    ap.add_argument("--warmup", action="store_true")
    a = ap.parse_args()
    bad = [v for v in a.variants if v not in VARIANTS]
    if bad or "rebuild" not in a.variants:
        sys.exit(f"refusing: unknown variants {bad} or no rebuild variant to compare against")
    jar = max((ROOT / "build").glob("incremental-hausp-mining-*.jar"), key=lambda p: p.stat().st_mtime)
    if jar.name.startswith("original-"):
        sys.exit("refusing: picked the unshaded JAR")
    if any(p.stat().st_mtime > jar.stat().st_mtime for p in (ROOT / "src").rglob("*.java")):
        sys.exit(f"refusing: {jar} is older than src/")
    out = ROOT / "results-probe" / "layout-compaction" / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True)
    env = dict(os.environ, HAUSP_NO_MEASURE="1")
    log = []
    stop = Path(tempfile.gettempdir()) / "hausp-stop"
    plan = ([(0, a.variants[0], "_warmup")] if a.warmup else []) + [
        (rep, v, v) for rep in range(1, a.reps + 1)
        for v in a.variants[(rep - 1) % len(a.variants):] + a.variants[:(rep - 1) % len(a.variants)]]  # rotated order
    for rep, v, sub in plan:
            if stop.exists():
                sys.exit(f"stop file {stop} found; probe stopped before {v} rep {rep} (not resumable)")
            algo, prop = VARIANTS[v]
            rd = (out / sub).relative_to(ROOT).as_posix()
            cmd = [a.java, f"-Xmx{a.heap}", "-XX:+UseG1GC"] + ([f"-Dhausp.probe.compact={prop}"] if prop else []) + [
                "-jar", jar.relative_to(ROOT).as_posix(), "--exp", "16", "--dataset", a.dataset, "--algo", algo,
                "--xi", a.xi, "--rep", str(max(rep, 1)), "--limit-s", a.limit_s, "--results-dir", rd, "--timeout", "90"]
            t0 = time.time()
            r = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
            name = "_warmup.log" if sub == "_warmup" else f"{v}_rep{rep}.log"
            (out / name).write_text(r.stdout + "\n--- stderr ---\n" + r.stderr, encoding="utf-8")
            log.append({"variant": v, "rep": rep, "rc": r.returncode, "wall_s": round(time.time() - t0, 1),
                        "cmd": " ".join(cmd)})
            print(json.dumps(log[-1]), flush=True)
            if r.returncode != 0:
                sys.exit(f"{v} rep {rep} failed (rc {r.returncode}); see {out}")
    git = lambda *x: subprocess.run(["git", "-C", str(ROOT), *x], capture_output=True, text=True).stdout.strip()
    meta = {"kind": "PROBE (development machine; seconds are not measurements)",
            "command": "python3 analysis/probe_layout_compaction.py " + " ".join(sys.argv[1:]),
            "git_commit": git("rev-parse", "HEAD"), "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
            "tree": "clean" if not git("status", "--porcelain", "--", "src", "pom.xml") else "MODIFIED",
            "jar_sha256": hashlib.sha256(jar.read_bytes()).hexdigest(),
            "code_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "java": subprocess.run([a.java, "-version"], capture_output=True, text=True).stderr.splitlines()[:2],
            "host": platform.node(), "python": platform.python_version(), "date": time.strftime("%Y-%m-%d %H:%M:%S"),
            "runs": log}
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
