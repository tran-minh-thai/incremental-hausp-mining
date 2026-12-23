#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the public HAUSP-PG code on the running example of its paper and compare with an independent enumeration.

Example: Table 1 of Cao, Duan, Gan, "Dual Pruning and Sorting-Free Overestimation for Average-Utility Sequential
Pattern Mining" (arXiv:2510.04014v1), external utilities a:2 b:1 c:4 d:3 e:6 f:5 g:8, threshold xi = 12 %, so that
xi x u(D) = 36 (their running example).

Three checks:
1. the enumeration below, written from the definitions of the paper (au(s) = sum over q-sequences of the largest
   utility of an instance divided by the number of items of s), reproduces the average utilities the paper states:
   the seven 1-sequences of Figure 5 and the five extensions of <{a,c},{b}> in its running example;
2. HAUSP-PG (through HauspPgDriver) reports the same number of patterns as the enumeration;
3. the experiment-16 reference miner (ExactnessProbe, HAUSP-UB against the independent re-miner) agrees with the
   enumeration on the same database.
--fault adds 1 to one stated value; the check must then fail.

Usage: python3 baselines/hausp_pg/check_example.py [--fault]   (needs build.py run first)
"""
from __future__ import annotations

import argparse
import itertools
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLASSES = ROOT / "build" / "hausp-pg" / "classes"
JAR = ROOT / "build" / "incremental-hausp-mining-1.0.0.jar"
EU = {"a": 2, "b": 1, "c": 4, "d": 3, "e": 6, "f": 5, "g": 8}
TABLE1 = [  # itemsets of (item, quantity)
    [[("a", 2), ("c", 8)], [("a", 1), ("b", 4), ("e", 5)], [("c", 1), ("d", 1)], [("e", 1), ("f", 1)]],
    [[("a", 1), ("d", 8)], [("b", 2), ("f", 3)], [("a", 1), ("d", 3), ("f", 1)], [("b", 1), ("d", 1)]],
    [[("a", 1), ("c", 3)], [("c", 4), ("b", 9), ("g", 5)], [("b", 1), ("d", 7)], [("e", 6), ("f", 2)]],
]
XI = 0.12
STATED = {  # pattern (itemsets as strings) -> average utility stated in the paper
    ("a",): 8, ("b",): 15, ("c",): 48, ("d",): 48, ("e",): 66, ("f",): 30, ("g",): 40,   # Figure 5
    ("ac", "bg"): 15.75, ("ac", "bg", "e"): 19.8, ("ac", "bg", "d", "e"): 20,            # running example
    ("ac", "b", "e"): 26, ("ac", "be"): 17.5,
}
# The paper prints 26 for <{a,c},{b},{e}>; its definitions give (36 + 4 + 6 + 14 + 9 + 36) / 4 = 105 / 4 = 26.25 (QS1:
# {a,c} 36, b 4, e 6; QS3: {a,c} 14, b 9, e 36; QS2 has no c). Every other stated value is exact, so this one is
# taken as printed rounded and compared within 0.5; all others within 1e-9.
TOLERANCE = {("ac", "b", "e"): 0.5}
IDS = {ch: i + 1 for i, ch in enumerate("abcdefg")}


def db():
    return [[{i: q * EU[i] for i, q in iset} for iset in seq] for seq in TABLE1]


def best_instance(pattern, seq):
    """Largest utility of an instance of pattern (tuple of item strings) in seq, or None."""
    best = {}                                    # dp over pattern position j: best utility ending at itemset k
    prev = {-1: 0}
    for x in pattern:
        cur = {}
        for k, iset in enumerate(seq):
            if all(c in iset for c in x):
                u = sum(iset[c] for c in x)
                cands = [v for p, v in prev.items() if p < k]
                if cands:
                    cur[k] = max(cands) + u
        if not cur:
            return None
        prev = cur
    return max(prev.values())


def all_patterns(data):
    pats = set()
    for seq in data:
        subsets = [[ "".join(sorted(c)) for r in range(1, len(s) + 1) for c in itertools.combinations(sorted(s), r)]
                   for s in seq]

        def grow(start, acc):
            for k in range(start, len(seq)):
                for x in subsets[k]:
                    p = acc + (x,)
                    pats.add(p)
                    grow(k + 1, p)
        grow(0, ())
    return pats


def au(pattern, data):
    n = sum(len(x) for x in pattern)
    return sum(v for v in (best_instance(pattern, s) for s in data) if v is not None) / n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fault", action="store_true")
    a = ap.parse_args()
    stated = dict(STATED)
    if a.fault:
        stated[("ac", "be")] += 1
    data = db()
    total = sum(sum(iset.values()) for seq in data for iset in seq)
    theta = XI * total
    ok = total == 300
    print(f"u(D) = {total} (paper 300), xi x u(D) = {theta}")
    mism = [(p, stated[p], au(p, data)) for p in stated if abs(au(p, data) - stated[p]) > TOLERANCE.get(p, 1e-9)]
    print(f"stated values: {len(stated)} compared, {len(mism)} differ {mism}")
    ok &= not mism
    pats = all_patterns(data)
    hausps = sorted(p for p in pats if au(p, data) >= theta - 1e-9)
    print(f"enumeration: {len(pats)} patterns occur, {len(hausps)} with au >= {theta}: {hausps}")

    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        lines = []
        for seq in data:
            body = " -1 ".join(" ".join(f"{IDS[i]}[{u}]" for i, u in sorted(iset.items(), key=lambda kv: IDS[kv[0]]))
                               for iset in seq)
            lines.append(f"{body} -1 -2  SUtility:{sum(sum(s.values()) for s in seq)}")
        cum = ("\n".join(lines) + "\n").encode()
        (d / "cumulative_0.txt").write_bytes(cum)
        manifest = (json.dumps({"xi": XI, "batches": [
            {"batch": 0, "sequences": 3, "lines_in_batch": 3, "total_utility": total,
             "sha256": hashlib.sha256(cum).hexdigest()}], "int_safe": True}, indent=1) + "\n").encode()
        (d / "manifest.json").write_bytes(manifest)
        csv = d / "out.csv"
        p = subprocess.run(["java", "-cp", str(CLASSES), "src.HAUSP_PG.HauspPgDriver", "--input", str(d), "--xi",
                            repr(XI), "--csv", str(csv), "--dataset", "EXAMPLE", "--schedule", "ALL", "--rep", "1",
                            "--manifest-sha256", hashlib.sha256(manifest).hexdigest()],
                           capture_output=True, text=True)
        body = [r for r in csv.read_text().splitlines() if not r.startswith("#")] if csv.exists() else []
        rows = [r.split(",") for r in body[1:]]
        got = int(rows[0][9]) if rows else None
        print(f"HAUSP-PG: {got} patterns (rc {p.returncode}); enumeration {len(hausps)}")
        ok &= p.returncode == 0 and got == len(hausps)

        seq_lines = []
        for seq in TABLE1:
            itemsets = [" ".join(f"{IDS[i]}[{q}]" for i, q in sorted(iset, key=lambda iq: IDS[iq[0]])) + " -1"
                        for iset in seq]
            seq_lines.append(" ".join(itemsets) + " -2")
        (d / "db_seq.txt").write_text("\n".join(seq_lines) + "\n")
        (d / "db_eui.txt").write_text("".join(f"{IDS[c]}:{EU[c]}\n" for c in EU))
        (d / "keys.txt").write_text("1\n2\n3\n")
        (d / "db.properties").write_text(f"dataset.path={d / 'db_seq.txt'}\nminUtil.percentage=0.0\n")
        w = d / "w"
        w.mkdir()
        p = subprocess.run(["java", "-cp", str(JAR), "ExactnessProbe", str(d / "db_eui.txt"), str(d / "db_seq.txt"),
                            str(d / "db.properties"), repr(XI), "3", "@" + str(d / "keys.txt"),
                            "HAUSP-UB[prefix+noEUCS]", "-"], capture_output=True, text=True, cwd=w)
        ours = sum(1 for f in (w / "out").glob("EHAUSM_Remining_*") for l in f.read_text().splitlines()
                   if l.startswith("<"))
        agree = "only_arm 0 only_reference 0" in p.stdout
        print(f"reference miner: {ours} patterns, proposed arm agrees {agree} (rc {p.returncode}); enumeration {len(hausps)}")
        ok &= p.returncode == 0 and agree and ours == len(hausps)
    print("verdict", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
