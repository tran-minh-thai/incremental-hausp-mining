#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Two statements behind IncHAUSP-BT, checked against the definitions on random small databases, with fault injection.

  invariance   S' = S . A_S and a pattern a over a fixed item set J whose last itemset is contained in no itemset of A_S.
               Then u, sigma_k for every k, rho and the terms of the bounds BiUB and twaub are the same in S and S', for a and
               for every proper backward extension of a over J. Cells are pairs (pattern, sequence); a cell where the last
               item of a does occur in A_S is counted apart, since only there the condition says more than the condition on
               the last item.
  hiding       a pattern a of two or more items, all distinct, that omits an item and gains more than k * U(batch) from a
               batch, with k = minUtil * |a| < 1. The proof builds two sets R1 and R2 of untouched sequences. Checked on the
               four databases, in rational arithmetic: equal total utility; a outside the result before the batch with both;
               a in the result after the batch with R1 and not with R2; every other pattern with the same utility before the
               batch with R1 and R2.

Utilities of 0 are included. Nothing is taken from a miner; every quantity comes from the enumeration of occurrences.

Faults (each must make its statement fail at least once):
  equal_itemset   invariance asked when the last itemset only differs from every itemset of A_S (it may be contained in one)
  item_set        J is all items before the append and J without one item after it
  extension_front invariance asked for patterns extended after the last itemset instead of before the first
  repeated_items  hiding asked for patterns that repeat an item
  single_item     hiding asked for patterns of one item
  parity          C1 and C2 split by |P| in place of l - |P| and the largest set left out of both

Usage: python3 analysis/check_backward_theory.py [--dbs 60] [--jobs 7]
Writes results-invariant/theory-checks/backward-<date>.txt; exit status 1 if a statement fails or a fault is not detected.
"""
import argparse
import datetime
import hashlib
import random
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_append_theory import index, occurrences, plen, positions, subpatterns, suffixes, u_of  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FAULTS = {"equal_itemset": "invariance", "item_set": "invariance", "extension_front": "invariance",
          "repeated_items": "hiding", "single_item": "hiding", "parity": "hiding"}
XIS = [Fraction(1, 20), Fraction(1, 10), Fraction(1, 6), Fraction(1, 4), Fraction(1, 3)]
ITEMS = range(1, 6)


def itemset(rng):
    items = sorted(rng.sample(ITEMS, rng.choices([1, 2, 3], weights=[50, 35, 15])[0]))
    return tuple((i, 0 if rng.random() < 0.15 else rng.randint(1, 12)) for i in items)


def sequence(rng, lo, hi):
    return tuple(itemset(rng) for _ in range(rng.randint(lo, hi)))


def restrict(seq, use):
    return tuple(x for x in (tuple((i, u) for i, u in e if i in use) for e in seq) if x)


def terms(al, seq):
    """(u, all sigma_k, rho, term of BiUB, term of twaub) of a pattern in a sequence without the items outside J; None if absent."""
    occ = occurrences(al, seq)
    if not occ:
        return None
    ut, last, end = positions(seq), al[-1], -1
    for d in index(seq):
        if all(i in d for i in last):
            end = d[last[-1]][0]
    window = sorted(ut[:end + 1], reverse=True)
    sigma = [sum(window[:k]) for k in range(1, len(window) + 1)]
    at = lambda k: sigma[min(k, len(sigma)) - 1]
    l, rho = plen(al), None
    for start, _, u in occ:
        if start:
            m = max(ut[:start])
            rho = max([Fraction(u + n * m, l + n) for n in (1, start)] + ([] if rho is None else [rho]))
    return max(o[2] for o in occ), tuple(sigma), rho, at(l), None if rho is None else min(Fraction(at(l + 1), l + 1), rho)


def invariance(rng, fault, c):
    S, A = sequence(rng, 1, 3), sequence(rng, 1, 2)
    use = set(ITEMS) - ({rng.choice(ITEMS)} if rng.random() < 0.5 else set())
    old, new = restrict(S, use), restrict(S + A, use - {rng.choice(sorted(use))} if fault == "item_set" else use)
    added = [set(i for i, _ in e) for e in A]
    before, after = subpatterns(old), subpatterns(restrict(S + A, use))
    below = {}                                   # pattern -> its proper extensions among the patterns of S'
    for b in after:
        for s in ([b[:k] for k in range(1, len(b))] if fault == "extension_front" else suffixes(b)):
            below.setdefault(s, []).append(b)
    cache = {}

    def moved(b):
        if b not in cache:
            cache[b] = terms(b, old) != terms(b, new)
        return cache[b]

    for al in after:
        last = set(al[-1])
        contained = any(last <= e for e in added)
        if fault == "equal_itemset":
            contained = any(last == e for e in added)
        if contained:
            continue
        c["cells"] += 1
        c["last_item_appended"] += any(al[-1][-1] in e for e in added)
        group = [al] + below.get(al, [])
        c["compared"] += len(group)
        if any(moved(b) for b in group):
            c["violations"] += 1
    c["absent_before"] += len(after - before)


def part(al, P, w):
    """The sequence of the items of al at the positions P, each with utility w."""
    out, k = [], 0
    for e in al:
        x = []
        for i in e:
            if k in P:
                x.append((i, w))
            k += 1
        if x:
            out.append(tuple(x))
    return tuple(out)


def hiding(rng, fault, c):
    T = [sequence(rng, 1, 2) for _ in range(rng.randint(1, 2))]
    Tp = [S + sequence(rng, 1, 1) for S in T] + [sequence(rng, 1, 2) for _ in range(rng.randint(0, 2))]
    U, Up = (sum(sum(positions(S)) for S in X) for X in (T, Tp))
    for al in sorted(set().union(*map(subpatterns, Tp))):
        l, its = plen(al), [i for e in al for i in e]
        distinct = len(set(its)) == l
        wanted = (not distinct) if fault == "repeated_items" else l == 1 if fault == "single_item" else distinct and l >= 2
        outside = [i for i in ITEMS if i not in its]
        if not wanted or not outside or l > 4:
            continue
        uT, uTp = (sum(u_of(al, S) for S in X) for X in (T, Tp))
        for xi in XIS:
            k = xi * l
            w = uTp - uT - k * (Up - U)
            if k >= 1 or w <= 0:
                continue
            C = [[], []]
            for r in range(1, l + 1):
                if fault == "parity" and r == l:
                    continue
                for P in combinations(range(l), r):
                    C[(l - r) % 2 if fault != "parity" else r % 2].append(part(al, P, w))
            uC, UC = sum(u_of(al, S) for S in C[0]), sum(sum(positions(S)) for S in C[0])
            z = k * (U + UC) - uT - uC
            R = []
            if z > w:
                e = (z - w) / (1 - k)
                R.append(part(al, range(l), e / l))
            elif z <= 0:
                R.append((((outside[0], (w - z) / k),),))
            c["cells"] += 1
            R12 = [R + C[0], R + C[1]]
            db = [T + x for x in R12]
            dbp = [Tp + x for x in R12]
            total = lambda X: sum(sum(positions(S)) for S in X)
            result = lambda X: sum(u_of(al, S) for S in X) >= l * xi * total(X)
            ok = total(R12[0]) == total(R12[1]) and not result(db[0]) and not result(db[1]) and result(dbp[0]) and not result(dbp[1])
            seen = set().union(*map(subpatterns, R12[0] + R12[1])) - {al}
            c["compared"] += len(seen)
            ok &= all(sum(u_of(b, S) for S in R12[0]) == sum(u_of(b, S) for S in R12[1]) for b in seen)
            c["violations"] += not ok


def run(job):
    fault, n = job
    out = {}
    for name, check, extra, dbs in (("invariance", invariance, ("last_item_appended", "absent_before"), 8 * n), ("hiding", hiding, (), n)):
        if fault and FAULTS[fault] != name:
            continue
        rng, c = random.Random(f"{name} {n}"), dict.fromkeys(("cells", "compared", "violations") + extra, 0)
        for _ in range(dbs):
            check(rng, fault, c)
        out[name] = c
    return fault, out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dbs", type=int, default=60)
    ap.add_argument("--jobs", type=int, default=7)
    a = ap.parse_args()
    with ProcessPoolExecutor(a.jobs) as ex:
        res = list(ex.map(run, [(None, a.dbs)] + [(f, a.dbs) for f in FAULTS]))
    git = lambda *x: subprocess.run(["git", *x], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    lines = [f"# commit {git('rev-parse', 'HEAD')}, script sha256 {hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:16]}, --dbs {a.dbs}"]
    bad = 0
    for fault, out in res:
        for name, c in out.items():
            ok = c["cells"] > 0 and (c["violations"] > 0) == bool(fault) and c.get("last_item_appended", 1) > 0
            bad += not ok
            lines.append(f"{name:10s} {'fault ' + fault if fault else 'as stated':22s} {'as expected' if ok else 'NOT AS EXPECTED'}: "
                         + ", ".join(f"{k} {v}" for k, v in c.items()))
    lines.append(f"check_backward_theory: {'PASS' if not bad else 'FAIL'}")
    out = ROOT / "results-invariant" / "theory-checks" / f"backward-{datetime.date.today()}.txt"
    out.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    print("\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
