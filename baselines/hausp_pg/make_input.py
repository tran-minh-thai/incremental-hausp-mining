#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Write the cumulative databases of one experiment-16 cell in the input format of the public HAUSP-PG code.

Experiment 16 re-mines the database accumulated after each batch: the sequence parts of a customer are joined in
batch order (Experiment16Runner.join), and customers keep the order of their first appearance. This tool writes that
database after every batch b as cumulative_<b>.txt, one line per customer:

    item[utility] item[utility] -1 item[utility] -1 -2  SUtility:<sum>

which is what HAUSP_PG_Algo.getDBFromTxt_Reduce reads: the utility of an occurrence is quantity x external utility
(an integer), the line ends with "-1 -2", two spaces and the sequence utility, which the reader takes from this field
instead of adding up the items.

The public code keeps database-wide sums in Java int (the SWU of an item, pattern utilities and upper bounds summed
over sequences, minAU and minAU x length). Every such sum is at most the largest SWU of an item, and the largest
product is minAU x (longest sequence + 1); both grow with the database, so the last batch bounds every batch. The tool
measures both on the last cumulative database and refuses (exit 2) when either exceeds 2^31 - 1, since the code would
then return wrong counts without an error. manifest.json records the measurements, the per-batch sequence counts and
total utilities, and the minAU the reader must arrive at, so the driver can tell a silent parse failure.

Usage: python3 baselines/hausp_pg/make_input.py --cell datasets/maint/TAFENG-L5 --xi 0.0014865088937534012 [--out DIR]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INT_MAX = 2**31 - 1
TOKEN = re.compile(r"^(\d+)\[(\d+(?:\.\d+)?)\]$")


def read_eui(path: Path) -> dict[int, float]:
    eui = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        a, b = re.split(r"[:\s,]+", line.strip())[:2]
        eui[int(a)] = float(b)
    return eui


def read_parts(path: Path, eui: dict[int, float]) -> list[list[list[tuple[int, int]]]]:
    """Each line is a list of itemsets; each itemset a list of (item, utility), items strictly increasing."""
    parts = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        seq, cur = [], []
        for tok in line.split():
            if tok == "-1":
                if not cur:
                    raise SystemExit(f"{path}:{n}: empty itemset")
                seq.append(cur)
                cur = []
            elif tok == "-2":
                break
            else:
                m = TOKEN.match(tok)
                if not m:
                    raise SystemExit(f"{path}:{n}: cannot read token {tok!r}")
                item = int(m.group(1))
                u = float(m.group(2)) * eui[item]
                if u != int(u) or u <= 0:
                    raise SystemExit(f"{path}:{n}: utility {u} of item {item} is not a positive integer")
                if cur and item <= cur[-1][0]:
                    raise SystemExit(f"{path}:{n}: items of an itemset are not strictly increasing ({cur[-1][0]}, {item})")
                cur.append((item, int(u)))
        if cur:
            raise SystemExit(f"{path}:{n}: last itemset not closed by -1")
        parts.append(seq)
    return parts


def line_of(seq) -> tuple[str, int]:
    total = sum(u for itemset in seq for _, u in itemset)
    body = " -1 ".join(" ".join(f"{i}[{u}]" for i, u in itemset) for itemset in seq)
    return f"{body} -1 -2  SUtility:{total}", total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cell", type=Path, required=True, help="dataset directory, e.g. datasets/maint/TAFENG-L5")
    ap.add_argument("--xi", type=float, required=True, help="relative threshold of the cell (as in experiment 16)")
    ap.add_argument("--out", type=Path, help="default build/hausp-pg-input/<cell>")
    a = ap.parse_args()
    cell = a.cell.resolve()
    out = (a.out or ROOT / "build" / "hausp-pg-input" / cell.name).resolve()
    keys = (cell / "keys.txt").read_text(encoding="utf-8").split()
    sizes = [int(t) for t in (cell / "sizes.txt").read_text(encoding="utf-8").strip().split(",")]
    parts = read_parts(cell / "db_seq.txt", read_eui(cell / "db_eui.txt"))
    if not (len(parts) == len(keys) == sum(sizes)):
        raise SystemExit(f"{cell}: {len(parts)} lines, {len(keys)} keys, sizes add up to {sum(sizes)}")

    # int-range measurements on the last (largest) database, before anything is written
    final: dict[str, list] = {}
    for k, p in zip(keys, parts):
        final[k] = final.get(k, []) + p
    swu, longest = defaultdict(int), 0
    for seq in final.values():
        u = sum(x for itemset in seq for _, x in itemset)
        longest = max(longest, sum(len(itemset) for itemset in seq))
        for item in {i for itemset in seq for i, _ in itemset}:
            swu[item] += u
    total = sum(u for seq in final.values() for itemset in seq for _, u in itemset)
    min_au = int(total * a.xi)                       # as (int) (totalUtil * threshold) in Java, a long times a double
    checks = {"max_item_swu": max(swu.values()), "items_over_int": sum(v > INT_MAX for v in swu.values()),
              "longest_sequence": longest, "min_au_last_batch": min_au,
              "min_au_times_longest_plus_1": min_au * (longest + 1), "int_max": INT_MAX}
    safe = checks["max_item_swu"] <= INT_MAX and checks["min_au_times_longest_plus_1"] <= INT_MAX
    print(f"{cell.name}: largest item SWU {checks['max_item_swu']} ({checks['items_over_int']} items over 2^31-1), "
          f"minAU x (longest+1) = {checks['min_au_times_longest_plus_1']}")
    if not safe:
        print(f"{cell.name}: REFUSED -- the public HAUSP-PG code keeps these sums in Java int and would overflow; "
              f"record the cell as not runnable with the published code; nothing written", file=sys.stderr)
        sys.exit(2)

    accumulated: dict[str, list] = {}
    out.mkdir(parents=True, exist_ok=True)
    batches, start = [], 0
    for b, size in enumerate(sizes):
        for j in range(start, start + size):
            accumulated[keys[j]] = accumulated.get(keys[j], []) + parts[j]
        start += size
        lines, tot = [], 0
        for seq in accumulated.values():
            text, u = line_of(seq)
            lines.append(text)
            tot += u
        f = out / f"cumulative_{b}.txt"
        data = ("\n".join(lines) + "\n").encode()
        f.write_bytes(data)
        batches.append({"batch": b, "file": f.name, "sequences": len(lines), "lines_in_batch": size,
                        "total_utility": tot, "sha256": hashlib.sha256(data).hexdigest()})
    if batches[-1]["total_utility"] != total:
        raise SystemExit(f"{cell.name}: last cumulative total {batches[-1]['total_utility']} != {total}")
    manifest = {"cell": cell.name, "xi": a.xi, "xi_text": repr(a.xi), "batches": batches, "int_checks": checks,
                "int_safe": safe,
                "source_sha256": {n: hashlib.sha256((cell / n).read_bytes()).hexdigest()
                                  for n in ("db_seq.txt", "db_eui.txt", "keys.txt", "sizes.txt")}}
    # bytes, not text: the same manifest on Windows and macOS, so a plan can pin its SHA-256
    (out / "manifest.json").write_bytes((json.dumps(manifest, indent=1) + "\n").encode("ascii"))
    shown = out.relative_to(ROOT) if out.is_relative_to(ROOT) else out
    print(f"{cell.name}: {len(sizes)} cumulative databases in {shown}")


if __name__ == "__main__":
    main()
