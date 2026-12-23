#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Experiment 17: IncHAUSP-BT, the same code over the sequences in their own order, and re-mining by EHAUSM.

Reads a campaign directory (default results-gen2/batch-update): the timed runs, cap/ (the size limit) and live-mem/ (the
live heap), and writes analysis.json and analysis.md into it.

Statistic: the median over the repetitions of the total time of batches 1..k, reading included. In every repetition the
arms ran back to back, the order changing with the repetition, so repetition r of one arm is paired with repetition r of
the other. A ratio is IncHAUSP-BT over the other arm: below one, IncHAUSP-BT is faster. Outcome from the 95% percentile
bootstrap interval (common.bootstrap_ratio). Batch 0, the load of the base database, is reported apart.

Integrity checks (exit 1 if one fails): every row OK; one clean commit and one environment; every planned cell, arm and
repetition with every batch; deterministic columns equal across repetitions and, for the counts of patterns, across arms;
these counts equal to the recorded results (results-probe/inchausp-bt-results), whose digests must agree with
EHAUSM's; no change, between the commit of the results of an arm and the commit measured, of a source file that arm can run
(EHAUSM runs everything but the tree and its checker); phases not above the total.

Usage: python3 analysis/analyze_batch_update.py [--dir DIR] [--partial]
       --partial: the plan's other cells may be missing (probe twin); everything present is still checked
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
import analyze_end_to_end as ae  # noqa: E402
import run_batch_update_results as res  # noqa: E402

BT, FORWARD, EHAUSM = res.ARMS
DET = ("lines", "appended", "sequences", "patterns", "nodes", "tree_size", "occurrences", "mined_again", "positions_changed", "positions_evaluated")
PHASES = ("read_ns", "build_ns", "update_ns", "search_ns")
REPS, CAP_REPS, CAPS = range(1, 6), range(1, 4), ("1.0", "2.0", "5.0", "10.0", "20.0")
CAP_CELLS = [("TAFENG-D56", "0.001006556457468284"), ("REES46_COSMETICS-D56", "2.2097086912079613E-4"),
             ("REES46_MULTI-D56", "2.51639114367071E-4"), ("REES46_COSMETICS-W8", "1.1048543456039807E-4"),
             ("REES46_MULTI-W8", "7.8125E-5"), ("HM-W8", "2.627801297667858E-4")]
MEM_CELLS = [c for c in res.CELLS if c[0].endswith("-W8")]


def index(rows):
    """{(cell, arm, cap): {rep: {batch: row}}}"""
    out = collections.defaultdict(lambda: collections.defaultdict(dict))
    for r in rows:
        out[((f"{r['dataset']}-{r['schedule']}", float(r["xi"])), r["arm"], r["cap"])][int(r["rep"])][int(r["batch"])] = r
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="results-gen2/batch-update")
    ap.add_argument("--partial", action="store_true")
    a = ap.parse_args()
    base = ROOT / a.dir
    problems, prov, tables, compared = [], collections.Counter(), {}, 0
    for key, f in (("time", "exp17/experiment17_batch_update.csv"), ("cap", "cap/exp17/experiment17_batch_update.csv"),
                   ("mem", "live-mem/exp17/experiment17_live_heap.csv")):
        if not (base / f).exists():
            problems.append(f"{f} is missing")
            continue
        p, rows = ae.read(base / f)
        prov.update(p)
        tables[key] = index(rows)
        over = sum(r["status"] != "OK" for r in rows)
        if over:
            problems.append(f"{f}: {over} rows not OK")
    if len(prov) != 1 or any(k[4] != "clean" for k in prov):
        problems.append(f"not one clean commit and environment: {sorted(map(str, prov))}")
    want = {"time": {((c, float(x)), m, "0" if m == EHAUSM else "10.0"): REPS for c, x in res.CELLS for m in res.ARMS},
            "cap": {((c, float(x)), BT, k): CAP_REPS for c, x in CAP_CELLS for k in CAPS},
            "mem": {((c, float(x)), m, "0" if m == EHAUSM else "10.0"): range(1, 2) for c, x in MEM_CELLS for m in res.ARMS}}
    known, src = {}, set()
    for c, x in res.CELLS:
        ref = {}
        for m in res.ARMS:
            rows = res.rows(c, x, m)
            got = {int(r["batch"]): (r["patterns"], r["digest"]) for r in rows}
            ref = ref or got
            if len(got) != res.batches(c) or got != ref:
                problems.append(f"recorded results of {c} {x} {m}: incomplete or different from the other arms")
            if rows:
                p, _ = ae.read(res.where(c, x, m) / "exp17" / "experiment17_results.csv")
                src |= {(k[0], k[4], m == EHAUSM) for k in p}
        known[(c, float(x))] = {b: v[0] for b, v in ref.items()}
    if not src or any(k[1] != "clean" for k in src):
        problems.append(f"recorded results come from {sorted(src)}")
    elif len(prov) == 1:
        measured = next(iter(prov))[0]
        for commit, _, remining in sorted(src):
            tree = [":(exclude)src/main/java/IncHAUSP_BT.java", ":(exclude)src/main/java/IncHAUSP_BTCheck.java"] if remining else []
            d = subprocess.run(["git", "diff", "--quiet", commit, measured, "--", "src", "pom.xml", *tree], cwd=ROOT)
            if d.returncode != 0:
                problems.append(f"the code of {'EHAUSM' if remining else 'the tree arms'} differs, or cannot be compared, between the "
                                f"recorded results ({commit}) and the measured commit ({measured})")
    for key, t in tables.items():
        for k, reps in want[key].items():
            if k not in t:
                if not a.partial:
                    problems.append(f"{key}: {k} has no run")
                continue
            if set(t[k]) != set(reps):
                problems.append(f"{key}: {k} has repetitions {sorted(t[k])}")
            first = t[k][min(t[k])]
            for rp, rows in t[k].items():
                if set(rows) != set(range(res.batches(k[0][0]))):
                    problems.append(f"{key}: {k} rep {rp} has {len(rows)} batches")
                    continue
                for b, r in rows.items():
                    compared += 2
                    if any(r[c] != first[b][c] for c in DET):
                        problems.append(f"{key}: {k} rep {rp} batch {b}: deterministic columns differ")
                    if r["patterns"] != known[k[0]].get(b):
                        problems.append(f"{key}: {k} rep {rp} batch {b}: {r['patterns']} patterns, recorded {known[k[0]].get(b)}")
                    if key != "mem" and sum(int(r[p]) for p in PHASES) > int(r["total_ns"]):
                        problems.append(f"{key}: {k} rep {rp} batch {b}: phases above the total")
        for k in set(t) - set(want[key]):
            problems.append(f"{key}: unplanned run {k}")
    out = {"source": a.dir, "commits": sorted({str(k[0]) for k in prov}), "values_compared": compared, "problems": problems}
    lines = ["# Experiment 17 (generated by analysis/analyze_batch_update.py)", ""]
    if not problems and compared:
        total = lambda rows, b0=1: sum(int(r["total_ns"]) for b, r in rows.items() if b >= b0)
        ms = lambda v: round(statistics.median(v) / 1e6, 3)
        t = tables["time"]
        cells = [(c, float(x)) for c, x in res.CELLS if ((c, float(x)), BT, "10.0") in t]
        tot, load = {}, {}
        for (c, m, _), runs in t.items():
            tot[(c, m)] = {r: total(rows) for r, rows in runs.items()}
            load[(c, m)] = {r: int(rows[0]["total_ns"]) for r, rows in runs.items()}
        detail = {}
        for c in cells:
            d = {"update_ms": {m: ms(tot[(c, m)].values()) for m in res.ARMS}, "load_ms": {m: ms(load[(c, m)].values()) for m in res.ARMS},
                 "vs_ehausm": ae.compare(tot, c, BT, EHAUSM), "vs_forward": ae.compare(tot, c, BT, FORWARD),
                 "load_vs_ehausm": ae.compare(load, c, BT, EHAUSM)}
            for m in res.ARMS:
                runs = t[(c, m, "0" if m == EHAUSM else "10.0")]
                d.setdefault("phases_ms", {})[m] = {p[:-3]: ms([sum(int(r[p]) for b, r in rows.items() if b) for rows in runs.values()]) for p in PHASES}
            bt, eh = t[(c, BT, "10.0")], t[(c, EHAUSM, "0")]
            series = {b: (ms([rows[b]["total_ns"] and int(rows[b]["total_ns"]) for rows in bt.values()]),
                          ms([int(rows[b]["total_ns"]) for rows in eh.values()])) for b in range(res.batches(c[0]))}
            d["batches"] = res.batches(c[0]) - 1
            d["batches_faster"] = sum(x < y for b, (x, y) in series.items() if b)
            d["mined_again"] = [b for b, r in bt[1].items() if r["mined_again"] == "1"]
            d["largest_tree_share"] = round(max(int(r["tree_size"]) / (10 * int(r["occurrences"])) for r in bt[1].values()), 4)
            d["patterns_last"] = int(bt[1][max(bt[1])]["patterns"])
            d["series_ms"] = series
            detail[f"{c[0]}/{c[1]}"] = d
        f = lambda r: f"{r['ratio_of_medians']} [{r['ci95'][0]}, {r['ci95'][1]}] {r['outcome']}"
        lines += ["Total time of the update batches, medians; ratio = IncHAUSP-BT over the other arm (below 1: IncHAUSP-BT is faster).", "",
                  "| cell | IncHAUSP-BT ms | EHAUSM ms | forward ms | against EHAUSM | against forward | batches faster | mined again | load against EHAUSM |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for k, d in detail.items():
            u = d["update_ms"]
            lines.append(f"| {k} | {u[BT]} | {u[EHAUSM]} | {u[FORWARD]} | {f(d['vs_ehausm'])} | {f(d['vs_forward'])} | "
                         f"{d['batches_faster']} of {d['batches']} | {d['mined_again'] or 'none'} | {f(d['load_vs_ehausm'])} |")
        by = lambda name, sel: dict(collections.Counter(detail[k][name]["outcome"] for k in detail if sel(k)))
        out["counts"] = {"daily_vs_ehausm": by("vs_ehausm", lambda k: "-D56/" in k), "weekly_vs_ehausm": by("vs_ehausm", lambda k: "-W8/" in k),
                         "vs_forward": by("vs_forward", lambda k: True)}
        lines += ["", f"Outcomes: {json.dumps(out['counts'])}"]
        lim = tables["cap"]
        out["cap"] = {}
        lines += ["", "Size limit: total time over that of the limit 10 (same campaign block), and batches mined again.", "",
                  "| cell | " + " | ".join(f"c = {float(k):g}" for k in CAPS) + " |", "|---|" + "---|" * len(CAPS)]
        for c, x in CAP_CELLS:
            c = (c, float(x))
            if (c, BT, "10.0") not in lim:
                continue
            ct = {(c, k): {r: total(rows) for r, rows in lim[(c, BT, k)].items()} for k in CAPS}
            row = {}
            for k in CAPS:
                row[k] = {"update_ms": ms(ct[(c, k)].values()), "mined_again": sum(r["mined_again"] == "1" for r in lim[(c, BT, k)][1].values()),
                          **({} if k == "10.0" else {"vs_10": ae.compare(ct, c, k, "10.0")})}
            out["cap"][f"{c[0]}/{c[1]}"] = row
            lines.append(f"| {c[0]}/{c[1]} | " + " | ".join(
                (f"{row[k]['vs_10']['ratio_of_medians']}" if k != "10.0" else "1") + f" ({row[k]['mined_again']})" for k in CAPS) + " |")
        out["live_heap_mb"] = {}
        lines += ["", "Largest live heap over the batches, MB (one run, collections forced throughout).", "",
                  "| cell | IncHAUSP-BT | forward | EHAUSM |", "|---|---|---|---|"]
        for c, x in MEM_CELLS:
            c = (c, float(x))
            if (c, BT, "10.0") not in tables["mem"]:
                continue
            v = {m: round(max(int(r["live_peak_bytes"]) for r in tables["mem"][(c, m, "0" if m == EHAUSM else "10.0")][1].values()) / 1e6, 1) for m in res.ARMS}
            out["live_heap_mb"][f"{c[0]}/{c[1]}"] = v
            lines.append(f"| {c[0]}/{c[1]} | {v[BT]} | {v[FORWARD]} | {v[EHAUSM]} |")
        out["cells"] = detail
    lines += ["", f"Integrity: {len(problems)} problems; {compared} values compared."] + [f"- {p}" for p in problems[:30]]
    (base / "analysis.json").write_bytes((json.dumps(out, indent=1) + "\n").encode("utf-8"))
    (base / "analysis.md").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    print("\n".join(lines))
    return 1 if problems or not compared else 0


if __name__ == "__main__":
    sys.exit(main())
