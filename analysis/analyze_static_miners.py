#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""IncHAUSP-BT against re-mining by two static miners, EHAUSM and U-HPAUSM (plan static-miners).

Reads a campaign directory (default results-gen2/static-miners) and writes analysis.json and analysis.md into it. The three
arms of a cell ran back to back in every repetition, the order changing with the repetition; every ratio here is taken
inside this campaign, never across campaigns. Statistic and outcome rule are those of analysis/analyze_batch_update.py: the
median over the repetitions of the total time of batches 1..k, reading included, and the 95% percentile bootstrap interval
of the ratio of medians (common.bootstrap_ratio).

Integrity checks (exit 1 if one fails): every row OK; one clean commit and one environment, that of the main campaign; every
planned cell, arm and repetition with every batch, and nothing else; deterministic columns equal across repetitions; pattern
counts of the three arms equal to the recorded results at every batch, and the node counts of both static miners too; the
digests of the recorded results of U-HPAUSM equal to those of EHAUSM; between the main campaign and this one, no source file
changed but those in MAY_DIFFER; phases not above the total.

Usage: python3 analysis/analyze_static_miners.py [--dir DIR] [--partial]
       --partial: a probe twin; cells and repetitions may be missing and the environment may differ
"""
import argparse
import collections
import json
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
import analyze_batch_update as abu  # noqa: E402

BT, EHAUSM, UHPAUSM = abu.BT, abu.EHAUSM, "U-HPAUSM-2025"
ARMS = (BT, EHAUSM, UHPAUSM)
CSV = "exp17/experiment17_batch_update.csv"
MAIN = ROOT / "results-gen2" / "batch-update" / CSV
#: Source files that differ from the main campaign: the new arm, the runner that calls it, and checkers no campaign runs.
MAY_DIFFER = {f"src/main/java/{n}.java" for n in ("Experiment17Runner", "ExperimentConfig", "UhpausmDuong2025", "UhpausmCheck",
                                                  "IncHAUSP_BTCheck", "ResultChange", "UpdateWork")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="results-gen2/static-miners")
    ap.add_argument("--partial", action="store_true")
    a = ap.parse_args()
    base, problems, compared = ROOT / a.dir, [], 0
    prov, rows = abu.ae.read(base / CSV)
    main_prov, _ = abu.ae.read(MAIN)
    table = abu.index(rows)
    problems += [f"{n} rows not OK" for n in [sum(r["status"] != "OK" for r in rows)] if n]
    if len(prov) != 1 or any(k[4] != "clean" for k in prov):
        problems.append(f"not one clean commit and environment: {sorted(map(str, prov))}")
    else:
        (p,), (q,) = prov, main_prov
        if p[1:] != q[1:] and not a.partial:
            problems.append(f"environment {p[1:]} differs from that of the main campaign {q[1:]}")
        d = subprocess.run(["git", "diff", "--name-only", q[0], p[0], "--", "src", "pom.xml"], cwd=ROOT, capture_output=True, text=True)
        if d.returncode or set(d.stdout.split()) - MAY_DIFFER:
            problems.append(f"code changed since the main campaign: {sorted(set(d.stdout.split()) - MAY_DIFFER) or d.stderr}")
    planned, detail = set(), {}
    for c, x in abu.res.CELLS:
        cell, n = (c, float(x)), abu.res.batches(c)
        rec = {m: {int(r["batch"]): r for r in abu.res.rows(c, x, m)} for m in (EHAUSM, UHPAUSM)}
        if any(set(v) != set(range(n)) for v in rec.values()) or any(rec[EHAUSM][b]["digest"] != rec[UHPAUSM][b]["digest"] for b in range(n)):
            problems.append(f"{c} {x}: recorded results incomplete, or those of the two static miners differ")
            continue
        runs = {m: table.get((cell, m, "10.0" if m == BT else "0"), {}) for m in ARMS}
        planned |= {(cell, m, "10.0" if m == BT else "0") for m in ARMS}
        if a.partial and not any(runs.values()):
            continue
        ok = True
        for m, t in runs.items():
            if set(t) != set(abu.REPS) and not (a.partial and t):
                problems.append(f"{c} {x} {m}: repetitions {sorted(t)}")
                ok = False
            first = t[min(t)] if t else {}
            for rp, batches in t.items():
                if set(batches) != set(range(n)):
                    problems.append(f"{c} {x} {m} rep {rp}: {len(batches)} batches")
                    ok = False
                    continue
                for b, r in batches.items():
                    compared += 2 + (m != BT)
                    if any(r[k] != first[b][k] for k in abu.DET):
                        problems.append(f"{c} {x} {m} rep {rp} batch {b}: deterministic columns differ")
                    if r["patterns"] != rec[EHAUSM][b]["patterns"] or (m != BT and r["nodes"] != rec[m][b]["nodes"]):
                        problems.append(f"{c} {x} {m} rep {rp} batch {b}: patterns or nodes differ from the recorded results")
                    if sum(int(r[k]) for k in abu.PHASES) > int(r["total_ns"]):
                        problems.append(f"{c} {x} {m} rep {rp} batch {b}: phases above the total")
        if not ok or (a.partial and len(set.intersection(*(set(t) for t in runs.values()))) < 2):
            continue
        total = {(cell, m): {rp: sum(int(r["total_ns"]) for b, r in t.items() if b) for rp, t in runs[m].items()} for m in ARMS}
        nodes = {m: sum(int(r["nodes"]) for b, r in rec[m].items() if b) for m in (EHAUSM, UHPAUSM)}
        med = lambda v: round(statistics.median(v) / 1e6, 3)
        detail[f"{c}/{float(x)}"] = {
            "update_ms": {m: med(total[(cell, m)].values()) for m in ARMS},
            "phases_ms": {m: {k[:-3]: med([sum(int(r[k]) for b, r in t.items() if b) for t in runs[m].values()]) for k in abu.PHASES} for m in ARMS},
            "vs_ehausm": abu.ae.compare(total, cell, BT, EHAUSM), "vs_uhpausm": abu.ae.compare(total, cell, BT, UHPAUSM),
            "uhpausm_vs_ehausm": abu.ae.compare(total, cell, UHPAUSM, EHAUSM),
            "batches_ms": {m: [med([int(t[b]["total_ns"]) for t in runs[m].values()]) for b in range(n)] for m in ARMS},
            "batches_search_ms": {m: [med([int(t[b]["search_ns"]) for t in runs[m].values()]) for b in range(n)] for m in (EHAUSM, UHPAUSM)},
            "batches_nodes": {m: [int(rec[m][b]["nodes"]) for b in range(n)] for m in (EHAUSM, UHPAUSM)},
            "nodes": nodes, "node_ratio": round(nodes[UHPAUSM] / nodes[EHAUSM], 4)}
    problems += [f"unplanned run {k}" for k in set(table) - planned]
    out = {"source": a.dir, "commits": sorted({str(k[0]) for k in prov}), "values_compared": compared, "problems": problems}
    lines = ["# Two static miners (generated by analysis/analyze_static_miners.py)", ""]
    if not problems and detail:
        count = lambda name, s: dict(collections.Counter(d[name]["outcome"] for k, d in detail.items() if f"-{s}/" in k))
        out["counts"] = {f"{n}_{name}": count(name, s) for name in ("vs_ehausm", "vs_uhpausm", "uhpausm_vs_ehausm") for n, s in (("daily", "D56"), ("weekly", "W8"))}
        main = json.loads((MAIN.parents[1] / "analysis.json").read_text(encoding="utf-8"))["cells"]
        differ = lambda f: {k: [f(k, d)["outcome"], d["vs_ehausm"]["outcome"]] for k, d in detail.items() if f(k, d)["outcome"] != d["vs_ehausm"]["outcome"]}
        out["outcome_differs_from_main_campaign"] = differ(lambda k, d: main[k]["vs_ehausm"])
        out["outcome_differs_between_miners"] = differ(lambda k, d: d["vs_uhpausm"])
        out["cells"] = detail
        f = lambda r: f"{r['ratio_of_medians']} [{r['ci95'][0]}, {r['ci95'][1]}] {r['outcome']}"
        lines += ["Total time of the update batches, medians, all from this campaign. A ratio below 1: the arm named first is faster.", "",
                  "| cell | IncHAUSP-BT ms | EHAUSM ms | U-HPAUSM ms | IncHAUSP-BT / EHAUSM | IncHAUSP-BT / U-HPAUSM | U-HPAUSM / EHAUSM | nodes U-HPAUSM / EHAUSM |",
                  "|---|---|---|---|---|---|---|---|"]
        lines += [f"| {k} | {d['update_ms'][BT]} | {d['update_ms'][EHAUSM]} | {d['update_ms'][UHPAUSM]} | {f(d['vs_ehausm'])} | {f(d['vs_uhpausm'])} | "
                  f"{f(d['uhpausm_vs_ehausm'])} | {d['node_ratio']} |" for k, d in detail.items()]
        lines += ["", f"Outcomes: {json.dumps(out['counts'])}", "Cells where the outcome against EHAUSM is another one than in the main campaign [main, here]: "
                  + (json.dumps(out["outcome_differs_from_main_campaign"]) if out["outcome_differs_from_main_campaign"] else "none"),
                  "Cells where the outcome against U-HPAUSM is another one than against EHAUSM [U-HPAUSM, EHAUSM]: "
                  + (json.dumps(out["outcome_differs_between_miners"]) if out["outcome_differs_between_miners"] else "none")]
    lines += ["", f"Integrity: {len(problems)} problems; {compared} values compared."] + [f"- {p}" for p in problems[:30]]
    (base / "analysis.json").write_bytes((json.dumps(out, indent=1) + "\n").encode("utf-8"))
    (base / "analysis.md").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    print("\n".join(lines))
    return 1 if problems or not compared else 0


if __name__ == "__main__":
    sys.exit(main())
