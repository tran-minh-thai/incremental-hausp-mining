#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""How often does the outcome rule call two identical arms different, by number of paired runs? (simulation, no times)

Both arms draw their run times from one distribution, so every outcome other than a tie is false. The rule is the one of
common.bootstrap_ratio: 1000 resamples of the pairs, ratio of medians, the 25th and 975th sorted values as the interval,
a win when it lies below one, a loss when above. "with round" adds the rule of the protocol: when the ratio after the
first n pairs lies less than three standard deviations of the per-pair ratios from one, five more pairs are drawn and
the interval uses all of them.

Run times: (a) lognormal with a relative standard deviation of 2%; (b) resampled from the measured campaigns: a cell and
arm is drawn at random and both arms draw, with replacement, from its measured totals divided by their median (cells with
five or more runs of experiment 16). The rate does not depend on the scale of (a), since the rule compares ratios with
one; this is checked at 0.5% and 5%.

Every simulated comparison goes through a vectorized form of the rule; the first --check of them also go through
common.bootstrap_ratio on the same numbers with its own generator, and the two rates are printed side by side.

Usage: python3 analysis/simulate_pair_count.py [--sims 4000] [--out results-invariant/pair-count-simulation]
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_end_to_end as ae  # noqa: E402
import common  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PAIRS = (3, 4, 5, 6, 7, 10)
SEED = 20261223


def outcomes(a: np.ndarray, b: np.ndarray, rng, chunk: int = 500) -> np.ndarray:
    """-1 win, 0 tie, 1 loss for each row of paired times, by the rule of common.bootstrap_ratio."""
    out = np.empty(len(a), int)
    n, reps = a.shape[1], common.BOOT_REPS
    for i in range(0, len(a), chunk):
        x, y = a[i:i + chunk], b[i:i + chunk]
        idx = rng.integers(0, n, (len(x), reps, n))
        rows = np.arange(len(x))[:, None, None]
        r = np.sort(np.median(x[rows, idx], axis=2) / np.median(y[rows, idx], axis=2), axis=1)
        lo, hi = r[:, int(0.025 * reps)], r[:, int(0.975 * reps) - 1]
        out[i:i + chunk] = np.where(hi < 1, -1, np.where(lo > 1, 1, 0))
    return out


def with_round(draw, n: int, sims: int, rng) -> np.ndarray:
    a, b = draw(sims, n + 5)
    first = np.median(a[:, :n], 1) / np.median(b[:, :n], 1)
    near = np.abs(first - 1) < 3 * np.std(a[:, :n] / b[:, :n], axis=1, ddof=1)
    out = outcomes(a[:, :n], b[:, :n], rng)
    if near.any():
        out[near] = outcomes(a[near], b[near], rng)
    return out


def measured_noise() -> list:
    """Totals of batches 1.. over their median, one array per (cell, arm) with at least five complete runs."""
    runs = collections.defaultdict(dict)
    for d in ("end-to-end", "end-to-end-backward-paired"):
        for r in ae.read(ROOT / "results-gen2" / d / "exp16" / "experiment16_end_to_end.csv")[1]:
            if r["schedule"] != "ALL" and int(r["batch"]) > 0:
                k = (d, r["dataset"], r["schedule"], r["xi"], r["arm"])
                runs[k].setdefault(r["rep"], []).append((int(r["maint_ns"]) + int(r["search_ns"])) if r["status"] == "OK" else None)
    out = []
    for v in runs.values():
        t = [sum(x) for x in v.values() if None not in x]
        if len(t) >= 5 and len(t) == len(v):
            out.append(np.array(t) / np.median(t))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sims", type=int, default=4000)
    ap.add_argument("--check", type=int, default=1000)
    ap.add_argument("--out", type=Path, default=ROOT / "results-invariant" / "pair-count-simulation")
    a = ap.parse_args()
    rng = np.random.default_rng(SEED)
    pool = measured_noise()

    def normal(sd):
        return lambda sims, n: tuple(np.exp(rng.normal(0, sd, (sims, n))) for _ in range(2))

    def resampled(sims, n):
        x, y = np.empty((sims, n)), np.empty((sims, n))
        for i, k in enumerate(rng.integers(0, len(pool), sims)):
            x[i], y[i] = rng.choice(pool[k], n), rng.choice(pool[k], n)
        return x, y

    rows = []
    for name, draw in (("lognormal 2%", normal(0.02)), ("measured runs", resampled)):
        for n in PAIRS:
            x, y = draw(a.sims, n)
            o = outcomes(x, y, rng)
            c = [common.bootstrap_ratio(dict(enumerate(x[i])), dict(enumerate(y[i])), f"{name}{n}{i}")["outcome"] for i in range(a.check)]
            w = with_round(draw, n, a.sims, rng)
            rows.append({"noise": name, "pairs": n, "sims": a.sims, "false": round(float(np.mean(o != 0)), 4),
                         "false_with_round": round(float(np.mean(w != 0)), 4), "checked": a.check,
                         "false_checked_vectorized": round(float(np.mean(o[:a.check] != 0)), 4),
                         "false_checked_common": round(sum(z != "tie" for z in c) / a.check, 4)})
    scale = {sd: round(float(np.mean(outcomes(*normal(sd)(a.sims, 5), rng) != 0)), 4) for sd in (0.005, 0.05)}
    bad = [r for r in rows if abs(r["false_checked_vectorized"] - r["false_checked_common"]) > 0.02]
    # a rule that cannot call a difference would also show a low false rate: a true 10% difference must be found
    x, y = normal(0.02)(2000, 5)
    power = round(float(np.mean(outcomes(0.9 * x, y, rng) == -1)), 4)
    git = lambda *z: subprocess.run(["git", "-C", str(ROOT), *z], capture_output=True, text=True).stdout.strip()
    meta = {"kind": "SIMULATION (no measurement)", "command": "python3 analysis/simulate_pair_count.py " + " ".join(sys.argv[1:]),
            "seed": SEED, "code_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), "git_commit": git("rev-parse", "HEAD"),
            "numpy": np.__version__, "python": platform.python_version(), "host": platform.node(),
            "date": time.strftime("%Y-%m-%d %H:%M:%S"), "measured_cell_arms": len(pool), "false_at_5_pairs_by_sd": scale,
            "true_10_percent_difference_found_at_5_pairs": power, "rules_disagree": bad, "rows": rows}
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "result.json").write_text(json.dumps(meta, indent=1) + "\n", encoding="utf-8")
    print(f"{len(pool)} measured cell-arms; {a.sims} simulated comparisons per row")
    for r in rows:
        print(f"{r['noise']:14} pairs {r['pairs']:2}: false {r['false']:.3f}, with round {r['false_with_round']:.3f} "
              f"(check {r['false_checked_vectorized']:.3f} / {r['false_checked_common']:.3f})")
    print("5 pairs by sd", scale, "power at a 10% difference", power, "rules disagree:", len(bad))
    return 1 if bad or power < 0.5 else 0


if __name__ == "__main__":
    sys.exit(main())
