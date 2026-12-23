#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline simulation of a per-batch selector between the backward update and the incremental arm (probe).

No new measurement: the selector is composed from the per-batch times of the paired campaign
(results-gen2/end-to-end-backward-paired and its tie round), in which both arms ran back to back in every repetition.
Integrity of the campaign is checked by analysis/analyze_backward_paired.py; run it first. A cell uses the repetitions
that analysis uses (1..5, or 1..10 where its tie round is read), and outcomes come from the same bootstrap interval.

Features of batch b of a cell, all known before the update of batch b starts, fixed before the first run:
  share            utility share (U_b - U_{b-1}) / U_b, U_b the total utility of the database after batch b;
  root-scan        R_b / N_b. R_b = sum over the items i present in the parts of batch b of the total length (after the
                   append) of the sequences holding i: the positions the root scan of the backward update reads.
                   N_b = total length of the database after batch b;
  scan-per-forward R_b / C_0. C_0 = candidates examined by the incremental arm when it mined batch 0 at the threshold of
                   the cell (deterministic column `candidates`).

Policies (batch 0, the initial mining, is excluded from every total, as in the analyzers):
  incremental      always the incremental arm;
  backward         always the backward update (must reproduce analyze_backward_paired.py);
  oracle           per batch, the arm with the smaller median batch time (knows the winner in advance);
  threshold-lodo   backward when the feature is below tau, else incremental; tau is chosen on the other datasets only
                   (leave one dataset out), minimizing the sum over their cells of log(median selector total / median
                   incremental total) without added cost; tau ranges over 0, the midpoints of the sorted distinct values
                   and infinity, and among optimal values the median one is taken;
  threshold-in     the same rule with tau chosen on all datasets (in sample, for reference only).
Repetition r of the selector sums, batch by batch, repetition r of the chosen arm.

Cost of keeping the states of both arms current, two levels: "none" adds nothing; "full" adds, for every batch, the
maintenance time (maint_ns) of the arm not chosen. The true cost lies between them: both arms append the same item,
itemset, utility and prefix-utility arrays and look the sequence keys up, which "full" counts twice; the item utilities
and single-item lists belong to the incremental arm alone, the prefix maxima, itemset starts and the item-to-sequence
index to the backward update alone. The pattern set the backward update starts from is the output of either arm.

Gate, on threshold-lodo with the full added cost: (a) it names the faster arm in more batches than always-incremental
and than always-backward; (b) it is faster than the incremental arm in at least one cell on at least two datasets, and
slower in none. The oracle is put through (b) as well: when it fails, no selector between these two arms can pass.

Usage: python3 analysis/simulate_selector.py [--out DIR]
"""
from __future__ import annotations

import argparse
import collections
import datetime
import hashlib
import json
import math
import multiprocessing
import platform
import re
import statistics
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_backward as ab  # noqa: E402
import analyze_backward_paired as pa  # noqa: E402
import analyze_end_to_end as ae  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BACK, INC = pa.ARM, pa.OTHER
FEATURES = ("share", "root-scan", "scan-per-forward")
LEVELS = ("none", "full")


def load(ref):
    """T[cell][arm][rep][batch] = (total ns, maintenance ns), repetitions used by the paired analysis; C0[cell]."""
    rows = [r for p in pa.CSVS for r in ae.read(p)[1]]
    probs = []
    runs = ab.index(rows, probs, "paired")
    bad = sum(r["status"] != "OK" for r in rows)
    if probs or bad:
        sys.exit(f"{len(probs)} duplicate rows, {bad} rows not OK")
    T, C0 = {}, {}
    for (c, a, rp), by in runs.items():
        if rp > (10 if ref["/".join(c)]["tie_round_read"] else 5):
            continue
        T.setdefault(c, {}).setdefault(a, {})[rp] = {
            b: (int(r["maint_ns"]) + int(r["search_ns"]), int(r["maint_ns"])) for b, r in by.items() if b >= 1}
        if a == INC:
            C0.setdefault(c, set()).add(int(by[0]["candidates"]))
    if any(len(v) != 1 for v in C0.values()):
        sys.exit("candidates of batch 0 differ between repetitions")
    return T, {c: v.pop() for c, v in C0.items()}


def measure(name):
    """(name, [U_b] and [N_b] for every batch, {b: R_b} for b >= 1); see the module docstring.
    A line of db_seq.txt holds "item[quantity]" tokens, -1 after each itemset and one -2 at its end."""
    d = ROOT / "datasets" / "maint" / name
    v = np.array((d / "db_seq.txt").read_bytes().translate(bytes.maketrans(b"[]\n", b"   ")).split(), dtype=np.int64)
    line = np.cumsum(v == -2) - (v == -2)                 # line of every number, its closing -2 included
    keep = v >= 0
    if keep.sum() % 2 or (v < -2).any() or v[-1] != -2:
        raise SystemExit(f"{d}: unexpected token in db_seq.txt")
    (item, qty), line = v[keep].reshape(-1, 2).T, line[keep][::2]
    del v, keep
    keys = np.array((d / "keys.txt").read_text().split(), dtype=np.int64)
    sizes = [int(x) for x in (d / "sizes.txt").read_text().strip().split(",")]
    if not sum(sizes) == len(keys) == line[-1] + 1:
        raise SystemExit(f"{d}: {line[-1] + 1} lines, {len(keys)} keys, {sum(sizes)} lines in sizes.txt")
    price = np.ones(item.max() + 1, dtype=np.int64)
    for x in (d / "db_eui.txt").read_text(encoding="utf-8").splitlines():
        if x.strip() and not x.startswith("#"):
            i, u = re.split(r"[:\s,]+", x.strip())[:2]
            if int(i) < len(price):
                price[int(i)] = int(u)
    batch = np.repeat(np.arange(len(sizes)), sizes)[line]
    seq = np.unique(keys, return_inverse=True)[1][line]
    util = np.cumsum(np.bincount(batch, weights=price[item] * qty, minlength=len(sizes))).astype(np.int64).tolist()
    n = np.cumsum(np.bincount(batch, minlength=len(sizes))).tolist()
    # distinct (sequence, item) pairs with the batch in which each first occurs (np.unique returns the first index)
    pair, first = np.unique(seq * len(price) + item, return_index=True)
    pseq, pitem, pbatch = pair // len(price), pair % len(price), batch[first]
    r = {}
    for b in range(1, len(sizes)):
        length = np.bincount(seq[batch <= b], minlength=len(keys))
        present = np.zeros(len(price), dtype=bool)
        present[item[batch == b]] = True
        r[b] = int(length[pseq[(pbatch <= b) & present[pitem]]].sum())
    return name, util, n, r


def composite(T, cell, choice, level):
    """{rep: total ns} of the selector that runs arm choice[b] in batch b."""
    out = {}
    for rp in T[cell][INC]:
        tot = 0
        for b, arm in choice.items():
            tot += T[cell][arm][rp][b][0]
            if level == "full":
                tot += T[cell][INC if arm == BACK else BACK][rp][b][1]
        out[rp] = tot
    return out


def rule(T, f, cell, tau):
    return {b: BACK if v < tau else INC for b, v in f[cell].items()}


def choose_tau(T, cells, f):
    inc = {c: math.log(statistics.median(composite(T, c, dict.fromkeys(f[c], INC), "none").values())) for c in cells}
    memo = {}

    def gain(c, tau):
        ch = rule(T, f, c, tau)
        key = (c, tuple(ch.values()))
        if key not in memo:
            memo[key] = math.log(statistics.median(composite(T, c, ch, "none").values())) - inc[c]
        return memo[key]
    vals = sorted({v for c in cells for v in f[c].values()})
    grid = [0.0] + [(x + y) / 2 for x, y in zip(vals, vals[1:])] + [math.inf]
    score = [(sum(gain(c, t) for c in cells), t) for t in grid]
    best = min(x for x, _ in score)
    opt = [t for x, t in score if x <= best + 1e-12]
    return opt[len(opt) // 2], best


def outcome(T, cell, choice, level, memo={}):
    """Selector against the incremental arm; keyed as the backward update is in the paired analysis, so the resamples
    are the same and always-backward must give the same interval."""
    key = (cell, tuple(choice.items()), level)
    if key in memo:
        return memo[key]
    sel, inc = composite(T, cell, choice, level), composite(T, cell, dict.fromkeys(T[cell][INC][1], INC), "none")
    r = ae.compare({(cell, BACK): sel, (cell, INC): inc}, cell, BACK, INC)
    memo[key] = {"ratio": r["ratio_of_medians"], "ci95": r["ci95"], "outcome": r["outcome"]}
    return memo[key]


def part_b(cells, per):
    wins = sorted({c[0] for c in cells if per["/".join(c)]["outcome"] == "win"})
    losses = sum(per["/".join(c)]["outcome"] == "loss" for c in cells)
    return {"datasets_with_a_win": wins, "cells_slower": losses, "passed": len(wins) >= 2 and losses == 0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args()
    ref_path = pa.CSVS[0].parent / "analysis.json"
    ref = json.loads(ref_path.read_text())["cells_detail"]
    T, C0 = load(ref)
    cells = sorted(T)
    datasets = sorted({c[0] for c in cells})
    with multiprocessing.Pool(3) as pool:
        meas = {x[0]: x[1:] for x in pool.map(measure, sorted({f"{d}-{s}" for d, s, _ in cells}), chunksize=1)}
    feats = {k: {} for k in FEATURES}
    for c in cells:
        u, n, r = meas[f"{c[0]}-{c[1]}"]
        bs = sorted(T[c][INC][1])
        if bs != list(range(1, len(u))):
            sys.exit(f"{c}: batches {bs}, the data has {len(u)}")
        feats["share"][c] = {b: (u[b] - u[b - 1]) / u[b] for b in bs}
        feats["root-scan"][c] = {b: r[b] / n[b] for b in bs}
        feats["scan-per-forward"][c] = {b: r[b] / C0[c] for b in bs}
    med = {(c, b, x): statistics.median(T[c][x][rp][b][0] for rp in T[c][x])
           for c in cells for x in (BACK, INC) for b in T[c][INC][1]}
    truth = {c: {b: BACK if med[c, b, BACK] < med[c, b, INC] else INC for b in T[c][INC][1]} for c in cells}
    nb = sum(len(v) for v in truth.values())

    def evaluate(choice):
        res = {"batches_named_correctly": sum(choice[c][b] == t for c in cells for b, t in truth[c].items()),
               "batches_backward": sum(x == BACK for c in cells for x in choice[c].values())}
        for lv in LEVELS:
            per = {"/".join(c): outcome(T, c, choice[c], lv) for c in cells}
            cnt = collections.Counter(v["outcome"] for v in per.values())
            res[lv] = {"counts": {k: cnt[k] for k in ("win", "tie", "loss")}, "part_b": part_b(cells, per), "cells": per}
        return res
    const = {"incremental": evaluate({c: dict.fromkeys(truth[c], INC) for c in cells}),
             "backward": evaluate({c: dict.fromkeys(truth[c], BACK) for c in cells}), "oracle": evaluate(truth)}
    # self-check: always-backward without added cost against the paired analysis, ratio, interval and outcome
    mism = [k for k, v in const["backward"]["none"]["cells"].items()
            if (v["ratio"], v["ci95"], v["outcome"]) != tuple(ref[k]["B1_vs_incremental"][x] for x in
                                                              ("ratio_of_medians", "ci95", "outcome"))]
    result = {"cells": len(cells), "batches": nb, "constant_policies": const, "features": {},
              "self_check": {"cells_compared": len(cells), "mismatches": mism,
                             "always_backward_counts": const["backward"]["none"]["counts"]}}
    f3 = lambda r: "/".join(str(r["counts"][k]) for k in ("win", "tie", "loss"))
    line = lambda n, r: f"| {n} | {r['batches_named_correctly']}/{nb} | {f3(r['none'])} | {f3(r['full'])} |"
    lines = ["# Per-batch selector, offline simulation (probe: composed from measured batch times, no new run)", "",
             f"{len(cells)} cells, {nb} batches. Outcomes: selector against the incremental arm, cells faster/tied/slower.",
             "", "| policy | faster arm named | no added cost | full added cost |", "|---|---|---|---|"]
    lines += [line(k, const[k]) for k in const]
    for name in FEATURES:
        f = feats[name]
        tau = {d: choose_tau(T, [c for c in cells if c[0] != d], f) for d in datasets}
        tin = choose_tau(T, cells, f)
        lodo = evaluate({c: rule(T, f, c, tau[c[0]][0]) for c in cells})
        ins = evaluate({c: rule(T, f, c, tin[0]) for c in cells})
        k = lodo["batches_named_correctly"]
        ga = k > max(const[p]["batches_named_correctly"] for p in ("incremental", "backward"))
        gb = lodo["full"]["part_b"]
        result["features"][name] = {
            "tau_leaving_out": {d: str(v[0]) if math.isinf(v[0]) else v[0] for d, v in tau.items()},
            "tau_in_sample": str(tin[0]) if math.isinf(tin[0]) else tin[0],
            "gate": {"a": ga, "b": gb["passed"], "passed": ga and gb["passed"]},
            "threshold-lodo": lodo, "threshold-in": ins,
            "batches": [{"cell": "/".join(c), "batch": b, "feature": f[c][b], "winner": truth[c][b],
                         "median_backward_over_incremental": round(med[c, b, BACK] / med[c, b, INC], 4),
                         "lodo_choice": BACK if f[c][b] < tau[c[0]][0] else INC} for c in cells for b in f[c]]}
        lines += [line(f"{name}, threshold-lodo", lodo), line(f"{name}, threshold-in", ins)]
    lines += ["", "| feature | tau chosen leaving out: " + " | ".join(datasets) + " | in sample | gate (a) | gate (b) |",
              "|---|" + "---|" * (len(datasets) + 3)]
    for name, r in result["features"].items():
        g = lambda x: f"{float(x):.4g}"
        lines.append(f"| {name} | " + " | ".join(g(r["tau_leaving_out"][d]) for d in datasets) +
                     f" | {g(r['tau_in_sample'])} | {'pass' if r['gate']['a'] else 'fail'} | "
                     f"{'pass' if r['gate']['b'] else 'fail'} |")
    lines += ["", "Part (b) of the gate per policy (datasets with a faster cell; slower cells):", ""]
    pol = {"oracle": const["oracle"], **{f"{n}, threshold-lodo": r["threshold-lodo"] for n, r in result["features"].items()}}
    for n, r in pol.items():
        lines.append(f"- {n}: " + "; ".join(f"{lv} added cost: {len(r[lv]['part_b']['datasets_with_a_win'])} "
                     f"({', '.join(r[lv]['part_b']['datasets_with_a_win']) or '-'}), {r[lv]['part_b']['cells_slower']} slower"
                     for lv in LEVELS))
    lines += ["", f"Self-check: always-backward agrees with the paired analysis in {len(cells) - len(mism)}/{len(cells)} "
              f"cells (ratio, interval, outcome)."]
    if mism or not cells:
        print("SELF-CHECK FAILED", mism[:5])
        sys.exit(1)
    out = a.out or ROOT / "results-probe" / "selector-simulation" / (
        datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-paired")
    out.mkdir(parents=True, exist_ok=True)
    (out / "selector.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    (out / "selector.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    git = lambda *x: subprocess.run(["git", "-C", str(ROOT), *x], capture_output=True, text=True).stdout.strip()
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    meta = {"command": "python3 analysis/simulate_selector.py", "kind": "probe", "tool_sha256": sha(Path(__file__).resolve()),
            "git_commit": git("rev-parse", "HEAD"),
            "tree": "MODIFIED" if git("status", "--porcelain", "--", "analysis", "src") else "clean",
            "inputs": {p.relative_to(ROOT).as_posix(): sha(p) for p in [*pa.CSVS, ref_path]},
            "data_manifest_sha256": sha(ROOT / "datasets" / "maint" / "MANIFEST.sha256"),
            "python": platform.python_version()}
    (out / "run_meta.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print("written", out)


if __name__ == "__main__":
    main()
