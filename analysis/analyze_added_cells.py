#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Experiment 17, runs added after the main campaign (plan added-cells, results-gen2/added-cells):

  exp17/          the cell left out at first, REES46 multi-category by day at its lowest threshold: four arms, five repetitions
  cap/exp17/      five values of the size limit on H&M by week at its lowest threshold, and EHAUSM in the same block
  control/exp17/  IncHAUSP-BT and EHAUSM again on one weekly cell of each other dataset: does this campaign give the times of
                  the main one?

Statistic and outcome rule are those of analysis/analyze_batch_update.py. A run that ends early has a last row with status OT
(a batch over the time limit) or OOM (out of heap). It is reported with the batch where it stopped and enters no ratio.

Integrity checks (exit 1 if one fails): one clean commit and the environment of the main campaign; every planned run, with
every batch or an OT/OOM row at its end; deterministic columns equal across repetitions; for limit 10 and EHAUSM on the cells
of the main campaign, these columns equal to its runs; on the added cell, pattern counts equal to those of
results-invariant/streamed-result, whose four arms must have the same results at every batch; phases not above the total.

Usage: python3 analysis/analyze_added_cells.py [--dir DIR] [--partial]
       --partial: a probe twin; runs may be missing and the environment may differ
"""
import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
import analyze_batch_update as abu  # noqa: E402

BT, FORWARD, EHAUSM, UHPAUSM = abu.BT, abu.FORWARD, abu.EHAUSM, "U-HPAUSM-2025"
CSV = "exp17/experiment17_batch_update.csv"
DIR = "results-gen2/added-cells"
DAILY = ("REES46_MULTI-D56", "7.8125E-5")
LIMIT = ("HM-W8", "2.6450303651111185E-5")
CONTROL = [("TAFENG-W8", "0.001006556457468284"), ("REES46_COSMETICS-W8", "1.1048543456039807E-4"), ("REES46_MULTI-W8", "7.8125E-5")]
REPS, LIMIT_REPS, CONTROL_REPS = range(1, 6), range(1, 4), range(1, 4)
capped = lambda m: "10.0" if m in (BT, FORWARD) else "0"
PARTS = {"": {(DAILY, m, capped(m)): REPS for m in (BT, FORWARD, EHAUSM, UHPAUSM)},
         "cap": {**{(LIMIT, BT, k): LIMIT_REPS for k in abu.CAPS}, (LIMIT, EHAUSM, "0"): LIMIT_REPS},
         "control": {(c, m, capped(m)): CONTROL_REPS for c in CONTROL for m in (BT, EHAUSM)}}


def streamed(arm):
    """Rows of analysis/count_streamed_result.py for the added cell."""
    p = ROOT / "results-invariant" / "streamed-result" / f"{DAILY[0]}_{DAILY[1]}_{arm.replace('[', '_').replace(']', '')}.tsv"
    if not p.exists():
        return []
    return list(csv.DictReader((x for x in p.read_text(encoding="utf-8").splitlines() if not x.startswith("#")), delimiter="\t"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=DIR)
    ap.add_argument("--partial", action="store_true")
    a = ap.parse_args()
    base, problems, prov, compared, stopped = ROOT / a.dir, [], set(), 0, {}
    main_prov, main_rows = abu.ae.read(ROOT / "results-gen2" / "batch-update" / CSV)
    before = abu.index(main_rows)
    known = {m: streamed(m) for m in (BT, FORWARD, EHAUSM, UHPAUSM)}
    seen = [[(r["patterns"], r["sum"]) for r in v] for v in known.values()]
    if len(seen[0]) != abu.res.batches(DAILY[0]) or any(v != seen[0] for v in seen):
        problems.append(f"streamed results of the added cell incomplete or different: {[len(v) for v in seen]} batches")
    runs = {}
    for part, want in PARTS.items():
        f = base / part / CSV
        if not f.exists():
            problems.append(f"{f.relative_to(ROOT)} is missing")
            continue
        p, rows = abu.ae.read(f)
        prov |= {k[:5] for k in p}
        table = abu.index(rows)
        plan = {((c[0], float(c[1])), m, k): reps for (c, m, k), reps in want.items()}
        problems += [f"{part}: unplanned run {k}" for k in set(table) - set(plan)]
        for k, reps in plan.items():
            t, n = table.get(k, {}), abu.res.batches(k[0][0])
            if set(t) != set(reps) and not a.partial:
                problems.append(f"{part}: {k} has repetitions {sorted(t)}")
            first = {}
            for rp, batches in sorted(t.items()):
                last = batches[max(batches)]
                if last["status"] in ("OT", "OOM") and all(r["status"] == "OK" for r in batches.values() if r is not last):
                    stopped.setdefault(f"{k[0][0]}/{k[0][1]} {k[1]} c={k[2]}", {})[rp] = [last["status"], int(last["batch"])]
                    batches.pop(max(batches))
                elif set(batches) != set(range(n)) or any(r["status"] != "OK" for r in batches.values()):
                    problems.append(f"{part}: {k} rep {rp}: {len(batches)} of {n} batches, last status {last['status']}")
                    continue
                else:
                    runs.setdefault((part, *k), {})[rp] = batches
                for b, r in batches.items():
                    same = [first.setdefault(b, r)]
                    if part and k[2] in ("0", "10.0"):
                        same.append(before[k][1][b])
                    for q in same:
                        compared += 1
                        if any(r[c] != q[c] for c in abu.DET):
                            problems.append(f"{part}: {k} rep {rp} batch {b}: deterministic columns differ")
                    if not part and seen[0]:
                        compared += 1
                        if r["patterns"] != seen[0][b][0]:
                            problems.append(f"{k} rep {rp} batch {b}: {r['patterns']} patterns, recorded {seen[0][b][0]}")
                    if sum(int(r[c]) for c in abu.PHASES) > int(r["total_ns"]):
                        problems.append(f"{part}: {k} rep {rp} batch {b}: phases above the total")
    if len(prov) != 1 or any(k[4] != "clean" for k in prov):
        problems.append(f"not one clean commit and environment: {sorted(map(str, prov))}")
    elif not a.partial and next(iter(prov))[1:5] != next(iter(main_prov))[1:5]:
        problems.append(f"environment {next(iter(prov))[1:5]} differs from that of the main campaign {next(iter(main_prov))[1:5]}")
    total = lambda batches: sum(int(r["total_ns"]) for b, r in batches.items() if b)
    med = lambda v: round(statistics.median(v) / 1e6, 3)
    ratio = lambda x, y, name: abu.ae.compare({(name, "x"): x, (name, "y"): y}, name, "x", "y") if x and y and len(set(x) & set(y)) > 1 else None
    tot = {k: {rp: total(b) for rp, b in t.items()} for k, t in runs.items()}
    dc, lc = (DAILY[0], float(DAILY[1])), (LIMIT[0], float(LIMIT[1]))
    at = lambda m: tot.get(("", dc, m, capped(m)), {})
    out = {"source": a.dir, "commits": sorted({str(k[0]) for k in prov}), "values_compared": compared, "problems": problems, "stopped": stopped,
           "daily": {"update_ms": {m: med(at(m).values()) for m in known if at(m)},
                     "phases_ms": {m: {p[:-3]: med([sum(int(r[p]) for b, r in t.items() if b) for t in runs[("", dc, m, capped(m))].values()]) for p in abu.PHASES}
                                   for m in known if at(m)},
                     "vs": {m: ratio(at(BT), at(m), dc) for m in (EHAUSM, UHPAUSM, FORWARD)},
                     "mined_again": sorted(b for t in list(runs.get(("", dc, BT, "10.0"), {}).values())[:1] for b, r in t.items() if r["mined_again"] == "1")},
           "limit": {}, "control": {}}
    if len([m for m in known if at(m)]) == len(known):
        cell = {k[1:]: v for k, v in runs.items() if not k[0]}
        nodes = {m: sum(int(r["nodes"]) for b, r in next(iter(cell[(dc, m, "0")].values())).items() if b) for m in (EHAUSM, UHPAUSM)}
        out["daily"].update(summary=abu.summary(cell, dc), uhpausm_vs_ehausm=ratio(at(UHPAUSM), at(EHAUSM), dc), nodes=nodes)
    eh = tot.get(("cap", lc, EHAUSM, "0"), {})
    for k in abu.CAPS:
        x = tot.get(("cap", lc, BT, k), {})
        if x:
            t = next(iter(runs[("cap", lc, BT, k)].values()))
            out["limit"][k] = {"update_ms": med(x.values()), "mined_again": sum(r["mined_again"] == "1" for r in t.values()),
                               "vs_10": ratio(x, tot.get(("cap", lc, BT, "10.0"), {}), lc) if k != "10.0" else None, "vs_ehausm": ratio(x, eh, lc)}
    for (c, m, k) in list(PARTS["control"]) + [(LIMIT, BT, "10.0"), (LIMIT, EHAUSM, "0")]:
        cell = (c[0], float(c[1]))
        x = tot.get(("control" if c != LIMIT else "cap", cell, m, k), {})
        if x:
            out["control"][f"{c[0]}/{float(c[1])} {m}"] = round(statistics.median(x.values()) / statistics.median(total(b) for b in before[(cell, m, k)].values()), 4)
    f = lambda r: "-" if r is None else f"{r['ratio_of_medians']} [{r['ci95'][0]}, {r['ci95'][1]}] {r['outcome']}"
    d = out["daily"]
    lines = ["# Runs added to experiment 17 (generated by analysis/analyze_added_cells.py)", "", "Total time of the update batches, medians.", "",
             f"## {DAILY[0]} at {DAILY[1]}", "", f"Update time, ms: {json.dumps(d['update_ms'])}",
             "IncHAUSP-BT over the other arm: " + "; ".join(f"{m} {f(v)}" for m, v in d["vs"].items()), f"Batches mined again: {d['mined_again'] or 'none'}",
             f"Runs that ended early [status, batch]: {json.dumps(stopped) if stopped else 'none'}", "", f"## Size limit, {LIMIT[0]} at {LIMIT[1]}", "",
             "| limit | ms | over limit 10 | over EHAUSM | mined again |", "|---|---|---|---|---|"]
    lines += [f"| {k} | {v['update_ms']} | {f(v['vs_10'])} | {f(v['vs_ehausm'])} | {v['mined_again']} |" for k, v in out["limit"].items()]
    lines += ["", "## Control: median here over median of the main campaign", ""] + [f"- {k}: {v}" for k, v in out["control"].items()]
    lines += ["", f"Integrity: {len(problems)} problems; {compared} comparisons of a batch."] + [f"- {p}" for p in problems[:30]]
    (base / "analysis.json").write_bytes((json.dumps(out, indent=1) + "\n").encode("utf-8"))
    (base / "analysis.md").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    print("\n".join(lines))
    return 1 if problems or not compared else 0


if __name__ == "__main__":
    sys.exit(main())
