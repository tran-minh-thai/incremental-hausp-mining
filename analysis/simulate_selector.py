#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline simulation of a per-batch selector between the backward update and the incremental arm (probe).

No new measurement: the selector is composed from the per-batch times already measured in experiment 16 for
Backward-global (results-gen2/end-to-end-backward) and HAUSP-UB[prefix+noEUCS] (main campaign and its tie-rule batch).
Integrity of both campaigns is checked by analysis/analyze_backward.py; run it first.

Feature of batch b of a cell (option --feature), computed from datasets/maint/<dataset>-<schedule> only, so the choice
is the same for every repetition:
  share       utility share s_b = (U_b - U_{b-1}) / U_b, U_b the total utility of the database after batch b;
  root-scan   R_b / N_b. R_b = sum over the items i present in the parts of batch b of the total length (after the
              append) of the sequences holding i: the positions the root scan of Backward-global reads, a lower bound
              of its work in the batch (checked equal to its scanned counter when no node is extended, results-invariant/
              backward-update/root-scan-check-*). N_b = total length of the database after batch b.
Gate (author's approval 2026-12-08: the feature must predict the ranking of the two arms): per batch, the arm with the
smaller median batch time is the truth; the leave-one-dataset-out rule must name it in more batches than the trivial
rule "always the incremental arm".

Policies (batch 0, the initial mining, is excluded from every total, as in the analyzers):
  incremental      always HAUSP-UB[prefix+noEUCS];
  backward         always Backward-global (must reproduce comparison B1 of analyze_backward.py);
  oracle           per batch, the arm with the smaller median batch time (an upper limit of any selector);
  threshold-lodo   backward when s_b < tau, else incremental; tau is chosen on the other datasets only (leave one
                   dataset out), minimizing the sum over their cells of log(median selector total / median incremental
                   total); tau ranges over the midpoints of the sorted distinct shares, and among optimal values the
                   median one is taken;
  threshold-in     the same rule with tau chosen on all datasets (in-sample, for reference only).
Repetition r of the selector sums, batch by batch, repetition r of the chosen arm (repetitions are paired by index,
as in analyze_backward.py). Each policy is also given with a maintenance surcharge: for every batch, the maintenance
time (maint_ns) of the arm not chosen is added, as a lower estimate of the cost of keeping both states current. The
search phase of the incremental arm may also update state; that part is not in the surcharge and is not measured.

Outcomes use analyze_end_to_end.compare (median of totals, tie when |ratio - 1| < 3 x sd of the per-repetition ratios).

Usage: python3 analysis/simulate_selector.py [--out DIR]
"""
from __future__ import annotations

import argparse
import collections
import datetime
import hashlib
import json
import math
import platform
import statistics
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_backward as ab  # noqa: E402
import analyze_end_to_end as ae  # noqa: E402
from check_threshold_gap import batch_totals  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BACK, INC = ab.BACK, ae.P
TARGETS = (("vs_incremental", INC), ("vs_rebuild", ae.REBUILD), ("vs_backward", BACK))


def load():
    rows_m = []
    for p in ab.MAIN_CSV:
        rows_m += [r for r in ae.read(p)[1] if r["schedule"] != "ALL"]
    rows_b = [r for r in ae.read(ab.BACK_CSV)[1] if r["arm"] == BACK]
    probs = []
    runs = ab.index(rows_m, probs, "main")
    runs.update(ab.index(rows_b, probs, "backward"))
    if probs:
        sys.exit(f"duplicate rows: {probs[:3]}")
    return runs


def shares(cells):
    out, cache = {}, {}
    for ds, sch, xi in cells:
        if (ds, sch) not in cache:
            cache[(ds, sch)] = batch_totals(ROOT / "datasets" / "maint" / f"{ds}-{sch}")
        u = cache[(ds, sch)]
        out[(ds, sch, xi)] = {b: (u[b] - u[b - 1]) / u[b] for b in range(1, len(u))}
    return out


def root_scan_ratio(cells):
    out, cache = {}, {}
    for ds, sch, xi in cells:
        if (ds, sch) not in cache:
            cache[(ds, sch)] = root_scan(ROOT / "datasets" / "maint" / f"{ds}-{sch}")
        r, n = cache[(ds, sch)]
        out[(ds, sch, xi)] = {b: r[b] / n[b] for b in r}
    return out


def root_scan(d: Path):
    """({b: R_b} for b >= 1, [N_b] for every batch); see the module docstring."""
    keys = [int(x) for x in (d / "keys.txt").read_text().split()]
    sizes = [int(x) for x in (d / "sizes.txt").read_text().strip().split(",")]
    length, items, r, n, j = {}, {}, {}, [], 0
    with open(d / "db_seq.txt", encoding="utf-8") as f:
        for b, size in enumerate(sizes):
            batch_items = set()
            for _ in range(size):
                line = f.readline()
                sid = keys[j]
                j += 1
                its = [int(t[:t.index("[")]) for t in line.split() if "[" in t]
                length[sid] = length.get(sid, 0) + len(its)
                items.setdefault(sid, set()).update(its)
                batch_items.update(its)
            if b >= 1:
                r[b] = sum(ln * len(items[sid] & batch_items) for sid, ln in length.items())
            n.append(sum(length.values()))
    if j != len(keys):
        raise SystemExit(f"{d}: {j} lines read, keys.txt has {len(keys)}")
    return r, n


def batch_ns(row):
    return None if row["status"] != "OK" else int(row["maint_ns"]) + int(row["search_ns"])


def composite(runs, cell, choose, surcharge):
    """{rep: total ns} of a selector; choose(b) -> arm name. None for a repetition with a chosen batch not OK."""
    reps = sorted(set(rp for c, a, rp in runs if c == cell and a == BACK) &
                  set(rp for c, a, rp in runs if c == cell and a == INC))
    out = {}
    for rp in reps:
        rb, ri = runs[(cell, BACK, rp)], runs[(cell, INC, rp)]
        tot = 0
        for b in sorted(set(rb) & set(ri)):
            if b == 0:
                continue
            arm = choose(b)
            row, other = (rb[b], ri[b]) if arm == BACK else (ri[b], rb[b])
            t = batch_ns(row)
            if t is None:
                tot = None
                break
            if surcharge:
                if other["status"] != "OK":
                    tot = None
                    break
                t += int(other["maint_ns"])
            tot += t
        out[rp] = tot
    return out


def median_batch(runs, cell, arm, b):
    v = [batch_ns(runs[(cell, arm, rp)][b]) for c, a, rp in runs if c == cell and a == arm and b in runs[(c, a, rp)]]
    return statistics.median(v) if v and None not in v else math.inf


def log_gain(runs, cell, tau, s):
    sel = composite(runs, cell, lambda b: BACK if s[cell][b] < tau else INC, False)
    inc = ab.totals({k: v for k, v in runs.items() if k[0] == cell and k[1] == INC})[(cell, INC)]
    if None in sel.values() or None in inc.values():
        return math.inf
    return math.log(statistics.median(sel.values()) / statistics.median(inc.values()))


def choose_tau(runs, cells, s):
    vals = sorted({v for c in cells for v in s[c].values()})
    grid = [0.0] + [(a + b) / 2 for a, b in zip(vals, vals[1:])] + [math.inf]
    score = [(sum(log_gain(runs, c, t, s) for c in cells), t) for t in grid]
    best = min(x[0] for x in score)
    opt = [t for x, t in score if x <= best + 1e-12]
    return opt[len(opt) // 2], best, len(grid)


def outcomes(runs, cell, sel_tot):
    tot = ab.totals({k: v for k, v in runs.items() if k[0] == cell})
    tot[(cell, "SELECTOR")] = sel_tot
    out = {}
    for name, den in TARGETS:
        # compare() cannot call two identical series a tie (its band is 3 x sd = 0); name that case instead
        d = tot.get((cell, den)) or {}
        same = bool(set(d) & set(sel_tot)) and all(d[r] == sel_tot[r] for r in set(d) & set(sel_tot))
        out[name] = {"ratio_of_medians": 1.0, "outcome": "identical"} if same else ae.compare(tot, cell, "SELECTOR", den)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--feature", choices=("share", "root-scan"), default="share")
    a = ap.parse_args()
    runs = load()
    cells = sorted({k[0] for k in runs if k[1] == BACK})
    s = shares(cells) if a.feature == "share" else root_scan_ratio(cells)
    datasets = sorted({c[0] for c in cells})
    policies = {"incremental": {c: (lambda b: INC) for c in cells},
                "backward": {c: (lambda b: BACK) for c in cells}}
    policies["oracle"] = {c: (lambda b, c=c: BACK if median_batch(runs, c, BACK, b) < median_batch(runs, c, INC, b)
                              else INC) for c in cells}
    taus = {}
    for d in datasets:
        train = [c for c in cells if c[0] != d]
        taus[d] = choose_tau(runs, train, s)
    policies["threshold-lodo"] = {c: (lambda b, c=c: BACK if s[c][b] < taus[c[0]][0] else INC) for c in cells}
    tau_in = choose_tau(runs, cells, s)
    policies["threshold-in"] = {c: (lambda b, c=c: BACK if s[c][b] < tau_in[0] else INC) for c in cells}
    truth = {(c, b): policies["oracle"][c](b) for c in cells for b in s[c]}
    gate = {"batches": len(truth),
            "lodo_correct": sum(policies["threshold-lodo"][c](b) == t for (c, b), t in truth.items()),
            "always_incremental_correct": sum(t == INC for t in truth.values()),
            "in_sample_correct": sum(policies["threshold-in"][c](b) == t for (c, b), t in truth.items())}
    gate["passed"] = gate["lodo_correct"] > gate["always_incremental_correct"]
    batches = [{"cell": "/".join(c), "batch": b, "feature": round(s[c][b], 6), "winner": t,
                "median_backward_over_incremental": round(median_batch(runs, c, BACK, b) / median_batch(runs, c, INC, b), 4),
                "lodo_choice": policies["threshold-lodo"][c](b)} for (c, b), t in sorted(truth.items())]
    result = {"feature": a.feature, "gate": gate, "cells": len(cells), "datasets": datasets,
              "tau_lodo": {d: {"tau": t, "train_log_sum": round(sc, 4), "grid": g} for d, (t, sc, g) in taus.items()},
              "tau_in_sample": {"tau": tau_in[0], "log_sum": round(tau_in[1], 4)}, "policies": {}, "batches": batches}
    for pname, ch in policies.items():
        for sur in (False, True):
            key = pname + ("+surcharge" if sur else "")
            per, counts = {}, {n: collections.Counter() for n, _ in TARGETS}
            for c in cells:
                o = outcomes(runs, c, composite(runs, c, ch[c], sur))
                backward_batches = sum(ch[c](b) == BACK for b in s[c])
                per["/".join(c)] = {"backward_batches": backward_batches, "batches": len(s[c]),
                                    **{n: (o[n] or {}).get("ratio_of_medians", (o[n] or {}).get("outcome"))
                                       for n, _ in TARGETS},
                                    **{n + "_outcome": (o[n] or {}).get("outcome") for n, _ in TARGETS}}
                for n, _ in TARGETS:
                    counts[n][(o[n] or {}).get("outcome", "none")] += 1
            result["policies"][key] = {"counts": {n: dict(v) for n, v in counts.items()}, "cells": per}
    # cross-check against an independent path: always-backward must reproduce B1 and B2 of analyze_backward.py
    ref = json.loads((ab.BACK_CSV.parent / "analysis.json").read_text())["cells_detail"]
    checked, mismatch = 0, []
    for k, v in result["policies"]["backward"]["cells"].items():
        for mine, theirs in (("vs_incremental", "B1_vs_incremental"), ("vs_rebuild", "B2_vs_rebuild")):
            r = ref[k][theirs]
            checked += 1
            if r.get("ratio_of_medians", r.get("outcome")) != v[mine] or r.get("outcome") != v[mine + "_outcome"]:
                mismatch.append((k, mine, v[mine], r.get("ratio_of_medians")))
    # the oracle can never be slower than either arm on the median batch time it is defined on
    worse = [(c, b) for c in cells for b in s[c] if
             min(median_batch(runs, c, BACK, b), median_batch(runs, c, INC, b)) <
             median_batch(runs, c, policies["oracle"][c](b), b)]
    result["self_check"] = {"backward_vs_analyze_backward": {"compared": checked, "mismatches": mismatch},
                            "oracle_batches_checked": sum(len(s[c]) for c in cells), "oracle_worse": worse}
    out = a.out or ROOT / "results-probe" / "selector-simulation" / (
        datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + a.feature)
    out.mkdir(parents=True, exist_ok=True)
    (out / "selector.json").write_text(json.dumps(result, indent=1) + "\n")
    lines = ["# Per-batch selector, offline simulation (probe: composed from measured batch times, no new run)", "",
             f"Feature {a.feature}. Cells {len(cells)}; datasets {', '.join(datasets)}.", "",
             f"Gate (batch winner named): leave-one-dataset-out {gate['lodo_correct']}/{gate['batches']}, always "
             f"incremental {gate['always_incremental_correct']}/{gate['batches']}, in sample {gate['in_sample_correct']}/"
             f"{gate['batches']}: {'PASSED' if gate['passed'] else 'FAILED'}", "",
             "tau chosen leaving each dataset out: " + ", ".join(f"{d} {v[0]:.4g}" for d, v in taus.items()),
             f"tau in sample: {tau_in[0]:.4g}", "",
             "| policy | vs incremental (win/tie/loss) | vs rebuild | vs backward |", "|---|---|---|---|"]
    for k, v in result["policies"].items():
        f = lambda n: "/".join(str(v["counts"][n].get(x, 0)) for x in ("win", "tie", "loss")) + "".join(
            f" (+{c} {o})" for o, c in v["counts"][n].items() if o not in ("win", "tie", "loss"))
        lines.append(f"| {k} | {f('vs_incremental')} | {f('vs_rebuild')} | {f('vs_backward')} |")
    lines += ["", "Per cell, threshold-lodo (ratio selector / other arm; backward batches of all batches):", "",
              "| cell | feature range | backward batches | vs incremental | vs rebuild |", "|---|---|---|---|---|"]
    for c in cells:
        k = "/".join(c)
        v = result["policies"]["threshold-lodo"]["cells"][k]
        lines.append(f"| {k} | {min(s[c].values()):.3g}-{max(s[c].values()):.3g} | {v['backward_batches']}/{v['batches']} "
                     f"| {v['vs_incremental']} {v['vs_incremental_outcome']} | {v['vs_rebuild']} {v['vs_rebuild_outcome']} |")
    (out / "selector.md").write_text("\n".join(lines) + "\n")
    me = Path(__file__).resolve()
    meta = {"command": " ".join([Path(sys.executable).name] + sys.argv), "kind": "probe",
            "tool_sha256": hashlib.sha256(me.read_bytes()).hexdigest(),
            "git_commit": subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True,
                                         text=True).stdout.strip(),
            "tree": "clean" if not subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--", "analysis",
                                                   "src"], capture_output=True, text=True).stdout.strip() else "MODIFIED",
            "inputs": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in ab.MAIN_CSV + [ab.BACK_CSV]},
            "python": platform.python_version(), "host": platform.node()}
    (out / "run_meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    print("\n".join(lines[:len(result["policies"]) + 11]))
    print(f"self-check: always-backward vs analyze_backward {checked - len(mismatch)}/{checked} agree; "
          f"oracle worse than an arm on {len(worse)} of {result['self_check']['oracle_batches_checked']} batches")
    if mismatch or worse or not checked:
        print("SELF-CHECK FAILED", mismatch[:3], worse[:3])
        sys.exit(1)
    print("written", out.relative_to(ROOT) if out.resolve().is_relative_to(ROOT) else out)


if __name__ == "__main__":
    main()
