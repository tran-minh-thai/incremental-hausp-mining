#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Spearman rank correlations quoted in the paper on IncHAUSP-BT, per schedule, over the cells of experiment 17.

The time ratio IncHAUSP-BT / EHAUSM of a cell is ranked against two counts that do not depend on the machine: the share of the
stored nodes computed from the stored sequences ("nodes") and the positions read for them over the positions stored
("passes"), both totals over the update batches. Equal values take the mean of their ranks. analysis/export_paper_bt.py writes the four
coefficients into numbers.json under "rank_correlations".

    python3 analysis/rank_correlations.py     # the coefficients of results-gen2/paper-bt/numbers.json, computed again; exit 1 if they differ
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MEASURES = {"nodes": lambda c: c["nodes_computed_sum"] / c["nodes_stored_sum"], "passes": lambda c: c["positions_evaluated_sum"] / c["occurrences_sum"]}


def ranks(v):
    return [sum(b < a for b in v) + (v.count(a) - 1) / 2 for a in v]


def spearman(x, y):
    x, y = ranks(x), ranks(y)
    a, b = sum(x) / len(x), sum(y) / len(y)
    return sum((i - a) * (j - b) for i, j in zip(x, y)) / (sum((i - a) ** 2 for i in x) * sum((j - b) ** 2 for j in y)) ** 0.5


def coefficients(cells):
    out = {}
    for s in ("W8", "D56"):
        g = [c for c in cells.values() if c["schedule"] == s]
        out[s] = {"cells": len(g), **{k: round(spearman([f(c) for c in g], [c["vs_ehausm"]["ratio_of_medians"] for c in g]), 4) for k, f in MEASURES.items()}}
    return out


def main() -> int:
    d = json.loads((ROOT / "results-gen2" / "paper-bt" / "numbers.json").read_text(encoding="utf-8"))
    got = coefficients(d["cells"])
    for s, v in got.items():
        print(f"{s}: {v['cells']} cells, nodes {v['nodes']}, passes {v['passes']}")
    ok = got == d["rank_correlations"]
    print("rank_correlations:", "equal to the exported values" if ok else f"DIFFERENT from the exported values {d['rank_correlations']}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
