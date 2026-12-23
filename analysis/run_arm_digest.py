#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare arms of experiment 16 pattern by pattern and utility by utility on real data, and keep the record.

Each (cell, arm) runs once in its own JVM (class ArmDigest) and leaves one table in
results-invariant/arm-digest/<label>/: per batch the number of patterns, a digest of the sorted (pattern, utility)
lines, the node count of the candidates column, and the patterns per length. Counts only, no times: a run stopped at
--limit-s says nothing about speed and is recorded as stopped, with the batches it completed.

Compared, each with the number of cases: digests between the arms of a cell; patterns and nodes with the measured rows
of results-gen2 of the same arm (patterns also with any arm). A cell-arm table that exists is kept, so the same command
continues an interrupted run. Exit 1 on a difference or when nothing was compared.

Usage:
  python3 analysis/run_arm_digest.py --label L --cells "TAFENG-L5@0.00148..." ... --arms "EHAUSM-2020" ... [--heap 4g] [--limit-s 600]
  python3 analysis/run_arm_digest.py --label L --compare     only compare what is there
Cells: DATASET-SCHEDULE@XI, SCHEDULE one of L5, W8, ALL (the final database as one batch).
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import platform
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JAR = ROOT / "build" / "incremental-hausp-mining-1.0.0.jar"


def slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9.+-]+", "_", s).strip("_")


def measured() -> dict:
    """{(dataset, schedule, xi, arm): {batch: (patterns, candidates)}} over every measured campaign of generation 2."""
    out = collections.defaultdict(dict)
    for p in sorted((ROOT / "results-gen2").rglob("experiment16_end_to_end.csv")):
        with open(p, encoding="utf-8") as fh:
            for r in csv.DictReader(line for line in fh if not line.startswith("#")):
                if r["status"] == "OK":
                    k = (r["dataset"], r["schedule"], float(r["xi"]), r["arm"])
                    out[k][int(r["batch"])] = (int(r["patterns"]), int(r["candidates"]))
    return out


def compare(out: Path) -> int:
    ref = measured()
    any_arm = {}
    for (d, s, x, _), v in ref.items():
        for b, (p, _) in v.items():
            any_arm[(d, s, x, b)] = p
    cells = collections.defaultdict(dict)
    for m in sorted(out.glob("*.json")):
        meta = json.loads(m.read_text(encoding="utf-8"))
        t = m.with_suffix(".tsv")
        rows = list(csv.DictReader(open(t, encoding="utf-8"), delimiter="\t")) if t.exists() else []
        cells[meta["cell"]][meta["arm"]] = (meta, rows)
    n = collections.Counter()
    bad = []
    lines = ["| cell | arm | end | batches | digests compared | nodes compared | nodes, all batches |", "|---|---|---|---|---|---|---|"]
    for cell, arms in cells.items():
        name, xi = cell.split("@")
        d, s = name.rsplit("-", 1)
        first = {}
        for arm, (meta, rows) in arms.items():
            dg = nd = 0
            for r in rows:
                b = int(r["batch"])
                if b in first:
                    dg += 1
                    if first[b][1] != r["digest"]:
                        bad.append(f"{cell} batch {b}: {arm} and {first[b][0]} differ in patterns or utilities")
                else:
                    first[b] = (arm, r["digest"])
                k = (d, s, float(xi), b)
                if k in any_arm:
                    n["pattern counts against measured rows"] += 1
                    if any_arm[k] != int(r["patterns"]):
                        bad.append(f"{cell} batch {b}: {arm} has {r['patterns']} patterns, measured {any_arm[k]}")
                own = ref.get((d, s, float(xi), arm.replace("+objects", "")), {}).get(b)
                if own:
                    nd += 1
                    if own[1] != int(r["nodes"]):
                        bad.append(f"{cell} batch {b}: {arm} has {r['nodes']} nodes, measured {own[1]}")
            n["digest pairs"] += dg
            n["node counts against measured rows"] += nd
            lines.append(f"| {cell} | {arm} | {meta['end']} | {len(rows)} | {dg} | {nd} | {sum(int(r['nodes']) for r in rows)} |")
    text = "\n".join(lines + ["", "Compared: " + "; ".join(f"{k} {v}" for k, v in n.items()) + f". Differences: {len(bad)}.", ""]
                     + [f"- {x}" for x in bad]) + "\n"
    (out / "summary.md").write_text(text, encoding="utf-8")
    print(text)
    return 1 if bad or not n["digest pairs"] + n["pattern counts against measured rows"] else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--cells", nargs="*", default=[])
    ap.add_argument("--arms", nargs="*", default=[])
    ap.add_argument("--heap", default="4g")
    ap.add_argument("--limit-s", type=int, default=600)
    ap.add_argument("--compare", action="store_true")
    a = ap.parse_args()
    out = ROOT / "results-invariant" / "arm-digest" / a.label
    if a.compare:
        return compare(out)
    git = lambda *x: subprocess.run(["git", "-C", str(ROOT), *x], capture_output=True, text=True).stdout.strip()
    if git("status", "--porcelain", "--", "src", "pom.xml", Path(__file__).relative_to(ROOT).as_posix()):
        sys.exit("refusing: src/ or this script has uncommitted changes; the record would name a commit that did not run")
    if not JAR.exists() or any(p.stat().st_mtime > JAR.stat().st_mtime for p in (ROOT / "src").rglob("*.java")):
        sys.exit("refusing: the jar is missing or older than src/; run mvn -q package -DskipTests")
    out.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256(JAR.read_bytes()).hexdigest()
    for cell in a.cells:
        name, xi = cell.split("@")
        d, s = name.rsplit("-", 1)
        for arm in a.arms:
            base = out / slug(f"{cell}_{arm}")
            meta_p = base.parent / (base.name + ".json")
            tsv = base.parent / (base.name + ".tsv")
            if meta_p.exists():
                continue
            data = f"datasets/maint/{d}-{'L5' if s == 'ALL' else s}"
            args = [f"-Xmx{a.heap}", "-XX:ActiveProcessorCount=2", "-cp", JAR.as_posix(), "ArmDigest", "--dataset",
                    (ROOT / data).as_posix(), "--xi", xi, "--arm", arm, "--out", tsv.as_posix()] + (["--whole"] if s == "ALL" else [])
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    r = subprocess.run(["java", *args], cwd=tmp, capture_output=True, text=True, timeout=a.limit_s)
                    end = "complete" if r.returncode == 0 else "out of memory" if "OutOfMemoryError" in r.stderr else f"exit {r.returncode}"
                    err = r.stderr[-600:].replace(ROOT.as_posix(), "<repo>") if r.returncode else ""
                except subprocess.TimeoutExpired:
                    end, err = f"stopped at {a.limit_s} s", ""
            meta = {"kind": "INVARIANT (counts and digests; no times)", "cell": cell, "arm": arm, "end": end, "stderr": err,
                    "java_command": " ".join(["java", *args]).replace(ROOT.as_posix(), "<repo>"),
                    "git_commit": git("rev-parse", "HEAD"), "jar_sha256": sha,
                    "code_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                    "java": subprocess.run(["java", "-version"], capture_output=True, text=True).stderr.splitlines()[:1],
                    "host": platform.node(), "date": time.strftime("%Y-%m-%d %H:%M:%S")}
            meta_p.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
            print(cell, arm, end, flush=True)
    return compare(out)


if __name__ == "__main__":
    sys.exit(main())
