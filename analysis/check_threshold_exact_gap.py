#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Could the floating-point threshold tests used for the measurements have decided differently from exact ones?

Before the exact tests (src/main/java/ExactThreshold.java), every miner tested a quantity u of a pattern of length k
as u >= t * k with t = xi * totalU in doubles. The smallest integer accepted was ceil(t * k); the exact test accepts
from ceil(p * k * totalU / q), where p/q is xi read from its decimal digits. For every measured cell (dataset,
schedule, xi) of results-gen2, every batch, and every k from 1 to floor(1/xi) + 2 (a pattern of length k needs a
utility of at least xi * k * totalU, which exceeds totalU beyond 1/xi; the search tests lengths up to two beyond a
node), this lists the (batch, k) where the two integers differ.

A test at length k can only concern a pattern of length k or a node whose children have length k - 1 or k - 2, so
such a pattern or node exists only if some sequence of the accumulated database holds at least k - 2 positions. The
report gives, per cell and batch, the longest sequence (in positions), and counts the gaps at a length a sequence
could reach: these are the only tests whose decision could have changed.

Counts only. Writes results-invariant/threshold-exact/<stamp>/gaps.tsv and summary.json.
Usage: python3 analysis/check_threshold_exact_gap.py [--self-test]
"""
import csv
import glob
import json
import math
import sys
import time
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def batches(d: Path):
    """Per batch: total utility of the accumulated database and its longest sequence in positions."""
    eui = {}
    for line in open(d / "db_eui.txt", encoding="utf-8"):
        if line.startswith("#") or not line.strip():
            continue
        a, b = line.strip().split(":")[:2]
        eui[int(a)] = int(b)
    keys = open(d / "keys.txt", encoding="utf-8").read().split()
    sizes = [int(x) for x in open(d / "sizes.txt", encoding="utf-8").read().strip().split(",")]
    lines = open(d / "db_seq.txt", encoding="utf-8").read().splitlines()
    if len(lines) != len(keys) or sum(sizes) != len(lines):
        raise SystemExit(f"{d}: {len(lines)} lines, {len(keys)} keys, batch sizes add up to {sum(sizes)}")
    total, longest, pos, s, out = 0, 0, {}, 0, []
    for n in sizes:
        for i in range(s, s + n):
            u = npos = 0
            for t in lines[i].split():
                if "[" in t:
                    j = t.index("[")
                    u += eui.get(int(t[:j]), 1) * int(t[j + 1:t.index("]")])
                    npos += 1
            total += u
            pos[keys[i]] = pos.get(keys[i], 0) + npos
            longest = max(longest, pos[keys[i]])
        s += n
        out.append((total, longest))
    return out


def gaps_for(xi_text: str, total: int, kmax: int):
    """Lengths k <= kmax where ceil(double(double(xi) * total) * k) differs from ceil(xi * k * total) exactly."""
    xd, xe = float(xi_text), Fraction(xi_text)
    t = xd * total
    out = []
    for k in range(1, kmax + 1):
        old = math.ceil(t * k)
        new = math.ceil(xe * k * total)
        if old != new:
            out.append((k, old, new))
    return out


def self_test():
    # the reported case: 0.07 * 100 = 7.000000000000001 in doubles, so the double test needs 8
    g = gaps_for("0.07", 100, 3)
    assert g and g[0] == (1, 8, 7), g
    # a threshold exact in binary has no gap
    assert gaps_for("0.25", 100, 6) == [], gaps_for("0.25", 100, 6)
    print("self-test: 2 cases as expected")


def write_meta(out: Path, jar=None):
    """The record of this run: command, commit, clean tree, code and jar hashes."""
    import hashlib, platform, subprocess
    git = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True).stdout.strip()
    meta = {"kind": "INVARIANT (no timing)",
            "command": "python3 " + Path(__file__).relative_to(ROOT).as_posix() + " " + " ".join(
                a for a in sys.argv[1:] if not a.startswith("/")),
            "git_commit": git("rev-parse", "HEAD"),
            "tree": "clean" if not git("status", "--porcelain", "--untracked-files=no") else "MODIFIED",
            "code_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "python": platform.python_version(), "date": time.strftime("%Y-%m-%d %H:%M:%S")}
    if jar is not None:
        meta["jar_sha256"] = hashlib.sha256(Path(jar).read_bytes()).hexdigest()
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


def main():
    if "--self-test" in sys.argv:
        self_test()
        return
    cells = set()
    for f in glob.glob(str(ROOT / "results-gen2" / "**" / "*.csv"), recursive=True):
        rd = csv.DictReader(l for l in open(f, encoding="utf-8") if not l.startswith("#"))
        if not rd.fieldnames or "xi" not in rd.fieldnames or "dataset" not in rd.fieldnames:
            continue
        for r in rd:
            cells.add((r["dataset"], r.get("schedule", "ALL"), r["xi"]))
    rows, checked, reachable, longest_all = [], 0, 0, 0
    cache = {}
    for ds, sch, x in sorted(cells):
        # ALL: the database after the last batch, mined once; its totals are those of the last batch of L5
        src = "L5" if sch == "ALL" else sch
        if (ds, src) not in cache:
            cache[(ds, src)] = batches(ROOT / "datasets" / "maint" / f"{ds}-{src}")
        bl = cache[(ds, src)]
        if sch == "ALL":
            bl = [bl[-1]]
        kmax = int(1 / float(x)) + 2
        for b, (total, longest) in enumerate(bl):
            checked += kmax
            longest_all = max(longest_all, longest)
            for k, old, new in gaps_for(x, total, kmax):
                reach = k <= longest + 2
                reachable += reach
                rows.append((ds, sch, x, b, total, longest, k, old, new, int(reach)))
    out = ROOT / "results-invariant" / "threshold-exact" / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True)
    with open(out / "gaps.tsv", "w", encoding="utf-8", newline="") as f:
        f.write("dataset\tschedule\txi\tbatch\ttotal_utility\tlongest_sequence\tlength\tneed_double\tneed_exact\treachable\n")
        for r in rows:
            f.write("\t".join(map(str, r)) + "\n")
    summary = {"cells": len(cells), "length_tests_checked": checked, "tests_with_gap": len(rows),
               "shortest_length_with_gap": min((r[6] for r in rows), default=None),
               "longest_sequence_positions": longest_all, "gaps_at_reachable_length": reachable}
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    write_meta(out)
    print(json.dumps(summary), out.relative_to(ROOT).as_posix())
    if not cells or checked == 0:
        raise SystemExit("no measured cell found: unverified")


if __name__ == "__main__":
    main()
