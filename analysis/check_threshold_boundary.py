#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Threshold tests at the boundary: every miner against the result computed from the definition, in exact arithmetic.

A pattern alpha of length len is a HAUSP when u(alpha) >= minUtil * len * totalU. With minUtil = 0.07 and totalU = 100,
minUtil * totalU is 7.000000000000001 in floating point, so a test computed in doubles loses a pattern of utility 7.
The miners read minUtil as the fraction of its decimal digits and test q * u >= p * len * totalU in integers
(src/main/java/ExactThreshold.java). This checker computes the result from the definition with Python fractions,
independently of that code, and compares it with what every miner prints (src/main/java/ThresholdBoundaryProbe.java):
IncHAUSP-PU, Rebuild, the re-miner, and the backward update pruned by the batch and by the whole database.

Cases:
  reported   a stored sequence <(x:90)>, then a batch that appends the basket (y:3) to it and adds the new sequence
             <(a:7)>; minUtil = 0.07, so totalU = 100 and <(a)> meets the threshold exactly.
  random     small databases under the mixed update model with a threshold chosen so that some pattern meets it
             exactly; minUtil is a short decimal that is not exact in binary.

The report gives, per case and miner, the number of patterns compared; a case whose expected result has no pattern
at the threshold exactly fails, since it could not see the defect. Exit 0 only if every miner agrees on every case.

Writes results-invariant/threshold-boundary/<stamp>/report.json and run_meta.json.
Usage: python3 analysis/check_threshold_boundary.py [--jar build/incremental-hausp-mining-1.0.0.jar] [--random N] [--no-save]
"""
import argparse
import itertools
import json
import random
import subprocess
import sys
import tempfile
import time
from collections import Counter
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MINERS = ["HAUSP-UB[prefix+noEUCS]", "HAUSP-UB[rebuild+noEUCS]", "Remine", "Backward-batch[least]", "Backward-global[least]"]


def patterns_of(seq):
    """Every pattern contained in seq (a list of itemsets, each a sorted list of (item, utility)), with its utility in
    seq: the largest utility over its embeddings."""
    best = {}
    n = len(seq)

    def rec(start, pat, u):
        if pat:
            k = tuple(tuple(x) for x in pat)
            if best.get(k, -1) < u:
                best[k] = u
        for j in range(start, n):
            items = seq[j]
            for r in range(1, len(items) + 1):
                for sub in itertools.combinations(items, r):
                    rec(j + 1, pat + [[i for i, _ in sub]], u + sum(v for _, v in sub))

    rec(0, [], 0)
    return best


def expected(db, xi):
    """Counter of (utility, length) of the HAUSPs of db (dict key -> sequence) at threshold ratio xi (a Fraction)."""
    total = sum(v for s in db.values() for its in s for _, v in its)
    util = Counter()
    for s in db.values():
        for k, u in patterns_of(s).items():
            util[k] += u
    out = Counter()
    exact_hits = 0
    for k, u in util.items():
        ln = sum(len(x) for x in k)
        if u >= xi * ln * total:
            out[(u, ln)] += 1
            if u == xi * ln * total:
                exact_hits += 1
    return out, total, exact_hits


def write_case(d: Path, lines, items):
    """lines: (key, [[(item, utility), ...] itemsets]) in arrival order; one batch per inner list."""
    d.mkdir(parents=True, exist_ok=True)
    (d / "db_eui.txt").write_text("".join(f"{i}:1\n" for i in sorted(items)), encoding="utf-8")
    seq, keys, sizes = [], [], []
    for batch in lines:
        sizes.append(len(batch))
        for key, itemsets in batch:
            keys.append(str(key))
            seq.append(" ".join(" ".join(f"{i}[{u}]" for i, u in its) + " -1" for its in itemsets) + " -2")
    (d / "db_seq.txt").write_text("\n".join(seq) + "\n", encoding="utf-8")
    (d / "keys.txt").write_text("\n".join(keys) + "\n", encoding="utf-8")
    (d / "sizes.txt").write_text(",".join(map(str, sizes)) + "\n", encoding="utf-8")


def accumulate(lines):
    db = {}
    for batch in lines:
        for key, itemsets in batch:
            db.setdefault(key, []).extend([sorted(its) for its in itemsets])
    return db


def run_probe(jar, d: Path, xi_text):
    w = d / "work"
    w.mkdir()
    p = subprocess.run(["java", "-Xmx1g", "-cp", str(jar), "ThresholdBoundaryProbe", str(d), xi_text],
                       capture_output=True, text=True, cwd=w)
    if p.returncode != 0:
        raise SystemExit(f"probe failed ({p.returncode}) on {d}:\n{p.stderr[-2000:]}")
    got = {m: Counter() for m in MINERS}
    for line in p.stdout.splitlines():
        m, u, ln = line.split("\t")
        if m not in got:
            raise SystemExit(f"unknown miner {m!r} in the probe output")
        got[m][(int(u), int(ln))] += 1
    return got


def check(name, jar, lines, xi_text, tmp: Path):
    items = {i for b in lines for _, its in b for x in its for i, _ in x}
    d = tmp / name
    write_case(d, lines, items)
    want, total, hits = expected(accumulate(lines), Fraction(xi_text))
    got = run_probe(jar, d, xi_text)
    rows = []
    for m in MINERS:
        miss = want - got[m]
        extra = got[m] - want
        rows.append({"case": name, "miner": m, "xi": xi_text, "total_utility": total, "expected": sum(want.values()),
                     "at_threshold_exactly": hits, "missing": sum(miss.values()), "extra": sum(extra.values()),
                     "examples": [f"missing u={u} len={ln}" for u, ln in list(miss)[:3]]
                     + [f"extra u={u} len={ln}" for u, ln in list(extra)[:3]]})
    return rows


def random_case(rnd):
    """A small mixed-model database and a decimal threshold that some pattern meets exactly."""
    for _ in range(1000):
        nkeys = rnd.randint(2, 4)
        lines, seen = [], set()
        for b in range(rnd.randint(2, 3)):
            batch = []
            for key in rnd.sample(range(nkeys), rnd.randint(1, nkeys)):
                if b > 0 or key not in seen:
                    its = [sorted({(rnd.randint(1, 4), 0) for _ in range(rnd.randint(1, 2))}) for _ in range(rnd.randint(1, 2))]
                    its = [[(i, rnd.randint(1, 20)) for i, _ in x] for x in its]
                    batch.append((key, its))
                    seen.add(key)
            if batch:
                lines.append(batch)
        db = accumulate(lines)
        total = sum(v for s in db.values() for its in s for _, v in its)
        util = Counter()
        for s in db.values():
            for k, u in patterns_of(s).items():
                util[k] += u
        # thresholds a pattern meets exactly: u / (len * total), kept when it is a short decimal not exact in binary
        cands = []
        for k, u in util.items():
            ln = sum(len(x) for x in k)
            f = Fraction(u, ln * total)
            for digits in range(1, 4):
                s = f"{float(f):.{digits}f}"
                if Fraction(s) == f and float(s) * total * ln != u and 0 < f < 1:
                    cands.append(s)
        if cands:
            return lines, rnd.choice(sorted(set(cands)))
    raise SystemExit("no random case with a threshold met exactly")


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


#: the threshold strings of the timed cells (results-gen2), as Double.toString writes them
MEASURED_XI = ["2.627801297667858E-4", "9.702014156824094E-5", "2.6450303651111185E-5", "2.2097086912079613E-4",
               "1.5625E-4", "1.1048543456039807E-4", "0.0014865088937534012", "2.51639114367071E-4", "7.8125E-5",
               "0.001363134665831572", "0.001006556457468284"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jar", default=str(ROOT / "build" / "incremental-hausp-mining-1.0.0.jar"))
    ap.add_argument("--random", type=int, default=40)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--no-save", action="store_true", help="do not write results-invariant/threshold-boundary/")
    a = ap.parse_args()
    rows = []
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        reported = [[(0, [[(1, 90)]])], [(0, [[(2, 3)]]), (1, [[(3, 7)]])]]
        rows += check("reported", a.jar, reported, "0.07", tmp)
        rnd = random.Random(a.seed)
        for c in range(a.random):
            lines, xi = random_case(rnd)
            rows += check(f"random{c}", a.jar, lines, xi, tmp)
        # every threshold string of the timed cells: up to 16 significant digits, so q reaches 10^20 (beyond long);
        # added 2026-12-22 after the exactness rerun crashed on 9.702014156824094E-5, which the cases above never used
        for c, xi in enumerate(MEASURED_XI):
            lines, _ = random_case(rnd)
            rows += check(f"measured{c}", a.jar, lines, xi, tmp)
    bad = [r for r in rows if r["missing"] or r["extra"]]
    blind = [r for r in rows if r["expected"] == 0
             or (r["at_threshold_exactly"] == 0 and not r["case"].startswith("measured"))]
    cases = sorted({r["case"] for r in rows})
    print(json.dumps({"cases": len(cases), "comparisons": len(rows),
                      "patterns_compared": sum(r["expected"] for r in rows),
                      "patterns_at_threshold_exactly": sum(r["at_threshold_exactly"] for r in rows),
                      "disagreements": len(bad), "blind_comparisons": len(blind)}))
    for r in bad[:12]:
        print("DISAGREE", r["case"], r["miner"], "xi", r["xi"], "missing", r["missing"], "extra", r["extra"], r["examples"])
    for r in rows:
        if r["case"] == "reported":
            print("reported", r["miner"], "expected", r["expected"], "missing", r["missing"], "extra", r["extra"])
    if not a.no_save:
        out = ROOT / "results-invariant" / "threshold-boundary" / time.strftime("%Y%m%d-%H%M%S")
        out.mkdir(parents=True)
        (out / "report.json").write_text(json.dumps({"rows": rows}, indent=1) + "\n", encoding="utf-8")
        write_meta(out, a.jar)
        print(out.relative_to(ROOT).as_posix())
    sys.exit(0 if not bad and not blind else 1)


if __name__ == "__main__":
    main()
