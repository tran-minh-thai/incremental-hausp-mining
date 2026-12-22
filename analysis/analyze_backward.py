#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Experiment 16, arm Backward-global (exact backward update of the result set): integrity checks and comparisons.

Reads the main end-to-end campaign (and its tie-rule batch) and the campaign of the backward arm
(results-gen2/end-to-end-backward), and writes analysis.json and analysis.md beside the backward CSV. The statistic and
the tie rule are those of analysis/analyze_end_to_end.py (median over repetitions of the total time of batches 1..k;
a tie when the 95% percentile bootstrap interval of the ratio of medians contains one, since 2026-12-22).

Comparisons (Backward-global is the numerator: a ratio below 1 means the backward update is faster):
  B1 against HAUSP-UB[prefix+noEUCS] (the incremental arm), B2 against HAUSP-UB[rebuild+noEUCS] (re-mining with the
  same search), B3 against Remine-PEAU (independent re-miner). Repetition r of one arm is paired with repetition r of
  the other; the two arms come from two sessions.

Session check: the backward campaign starts with one repetition of HAUSP-UB[prefix+noEUCS] on one cell per dataset.
Its total is set beside the repetitions of the same arm and cell in the main campaign: ratio to their median, and the
range of their own ratios to that median. Pass mark (author's approval, 2026-12-07): the check passes when
|check / median - 1| is at most the largest |repetition / median - 1| of the main campaign on that cell. A dataset whose
check fails is not paired across the two sessions: its comparisons are listed apart ("held") and not counted.

Integrity checks (exit 1 if one fails): every row OK or OT; one environment (JVM, heap, host, clean tree, data) across
both campaigns; the measured code differs between the two campaigns only in the files of ALLOWED_DIFF; every threshold
registered; repetitions 1..n without a gap; deterministic columns equal across repetitions of the backward arm;
pattern counts of the backward arm equal to those of every arm of the main campaign at every batch of the cell.

Least bound (--arm Backward-global[least] --pair-arm Backward-global): the campaign holds both bounds, measured in one
session, the order of the two arms alternating by repetition. B1-B3 are then computed for --arm, and per cell L1 sets
the pair arm over the least arm (ratio of medians of the total time, tie rule as above) and the node ratio, the nodes
visited over batches 1..k by the pair arm over those of the least arm (deterministic, read from repetition 1). The node
ratio is at least 1 in theory, since the least bound never exceeds the pair bound; a ratio below 1 is a problem.

Usage: python3 analysis/analyze_backward.py [--main CSV ...] [--backward CSV] [--arm A] [--pair-arm A]
"""
from __future__ import annotations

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

BACK = "Backward-global"
COMPARISONS = (("B1_vs_incremental", BACK, ae.P), ("B2_vs_rebuild", BACK, ae.REBUILD), ("B3_vs_remine", BACK, ae.REMINE))
#: Files whose change between the main campaign and the backward campaign is accounted for.
ALLOWED_DIFF = {
    "src/main/java/BackwardUpdate.java": "the new arm",
    "src/main/java/BackwardUpdateCheck.java": "self-check of the new arm, never run by a campaign",
    "src/main/java/Experiment16Runner.java": "the new arm added to the runner",
    "src/main/java/ExperimentConfig.java": "the new arm added to the arm list",
    "src/main/java/HAUSP_UB.java": "threshold rounding fix (b392cfb), kept without re-measurement by the author's decision "
                                   "of 2026-12-07: it can change only patterns of length >= 2560 on the measured cells",
    "src/main/java/BackwardBoundCheck.java": "exact check of the least backward bound, never run by a campaign",
    "src/main/java/CandidateTreeAU.java": "comments only (bbe43c0); an arm no backward campaign runs",
    "scripts/campaign.py": "driver: java_main commands and prepare steps for the HAUSP-PG plan (c772a76); the command "
                           "line of a run of the repository JAR is unchanged",
}
MAIN_CSV = [ROOT / "results-gen2/end-to-end/exp16/experiment16_end_to_end.csv",
            ROOT / "results-gen2/end-to-end-ties/exp16/experiment16_end_to_end.csv"]
BACK_CSV = ROOT / "results-gen2/end-to-end-backward/exp16/experiment16_end_to_end.csv"


def totals(runs):
    """{(cell, arm): {rep: total ns of batches 1..k, or None when a batch timed out}}."""
    out = {}
    for (c, a, rp), r in runs.items():
        use = [r[b] for b in sorted(r) if b >= 1]
        t = None if not use or any(x["status"] == "OT" for x in use) else sum(
            int(x["maint_ns"]) + int(x["search_ns"]) for x in use)
        out.setdefault((c, a), {})[rp] = t
    return out


def index(rows, problems, tag):
    runs = collections.defaultdict(dict)
    for r in rows:
        key = ((r["dataset"], r["schedule"], r["xi"]), r["arm"], int(r["rep"]))
        if int(r["batch"]) in runs[key]:
            problems.append(f"{tag} {key} batch {r['batch']}: two rows")
        runs[key][int(r["batch"])] = r
    return runs


def main():
    global BACK, COMPARISONS
    ap = argparse.ArgumentParser()
    ap.add_argument("--main", type=Path, nargs="+", default=MAIN_CSV)
    ap.add_argument("--backward", type=Path, default=BACK_CSV)
    ap.add_argument("--arm", default=BACK)
    ap.add_argument("--pair-arm", default=None)
    a = ap.parse_args()
    BACK = a.arm
    COMPARISONS = (("B1_vs_incremental", BACK, ae.P), ("B2_vs_rebuild", BACK, ae.REBUILD), ("B3_vs_remine", BACK, ae.REMINE))
    PAIR = a.pair_arm
    problems = []
    prov_m, rows_m = collections.Counter(), []
    for p in a.main:
        pv, rw = ae.read(p.resolve())
        prov_m.update(pv)
        rows_m += [r for r in rw if r["schedule"] != "ALL"]
    prov_b, rows_b = ae.read(a.backward.resolve())
    # environment and code
    envs = {k[1:] for k in list(prov_m) + list(prov_b)}
    if len(envs) != 1 or any(k[4] != "clean" for k in list(prov_m) + list(prov_b)):
        problems.append(f"provenance is not one clean environment: {sorted(envs)}")
    commits_m, commits_b = sorted({k[0] for k in prov_m}), sorted({k[0] for k in prov_b})
    diff = {}
    for cm in commits_m:
        for cb in commits_b:
            r = subprocess.run(["git", "-C", str(ROOT), "diff", "--name-only", cm, cb, "--", *ae.MEASURED_CODE],
                               capture_output=True, text=True)
            files = r.stdout.split() if r.returncode == 0 else [f"git failed: {r.stderr.strip()}"]
            diff[f"{cm}..{cb}"] = files
            extra = [f for f in files if f not in ALLOWED_DIFF]
            if r.returncode != 0 or extra:
                problems.append(f"measured code differs between {cm} and {cb} beyond the allowed files: {extra}")
    if len(commits_b) > 1:
        problems.append(f"the backward campaign spans several commits: {commits_b}")
    for r in rows_m + rows_b:
        if r["status"] not in ("OK", "OT"):
            problems.append(f"row neither OK nor OT: {r}")
            break
    reg = ae.registered_xi()
    for r in rows_b:
        if float(r["xi"]) not in reg.get(r["dataset"], set()):
            problems.append(f"{r['dataset']} xi={r['xi']} is not a registered threshold")
            break
    runs_m = index(rows_m, problems, "main")
    check_rows = [r for r in rows_b if r["arm"] == ae.P]
    runs_b = index([r for r in rows_b if r["arm"] == BACK], problems, "backward")
    runs_p = index([r for r in rows_b if r["arm"] == PAIR], problems, "pair") if PAIR else {}
    runs_c = index(check_rows, problems, "session check")
    if any(r["arm"] not in (BACK, ae.P, PAIR) for r in rows_b):
        problems.append("the backward campaign holds an arm other than " + BACK + (", " + PAIR if PAIR else "")
                        + " and the session check")
    compared = 0
    cells = sorted({k[0] for k in runs_b})
    reps_b = {c: sorted(rp for cc, _, rp in runs_b if cc == c) for c in cells}
    for c in cells:
        if reps_b[c] != list(range(1, len(reps_b[c]) + 1)):
            problems.append(f"{c} {BACK}: repetitions {reps_b[c]} have a gap")
        ref = runs_b[(c, BACK, reps_b[c][0])]
        for rp in reps_b[c][1:]:
            cur = runs_b[(c, BACK, rp)]
            for b in set(ref) & set(cur):
                if ref[b]["status"] == cur[b]["status"] == "OK":
                    for k in ("lines", "appended", "sequences", "patterns", "candidates"):
                        compared += 1
                        if ref[b][k] != cur[b][k]:
                            problems.append(f"{c} {BACK} rep {rp} batch {b}: {k} differs across repetitions")
        if PAIR:
            reps_p = sorted(rp for cc, _, rp in runs_p if cc == c)
            if reps_p != reps_b[c]:
                problems.append(f"{c}: repetitions of {PAIR} {reps_p} differ from those of {BACK} {reps_b[c]}")
            for rp in reps_p:
                cur = runs_p[(c, PAIR, rp)]
                for b in set(ref) & set(cur):
                    if ref[b]["status"] == cur[b]["status"] == "OK":
                        compared += 1
                        if ref[b]["patterns"] != cur[b]["patterns"]:
                            problems.append(f"{c} rep {rp} batch {b}: {PAIR} finds {cur[b]['patterns']} patterns, {BACK} "
                                            f"{ref[b]['patterns']}")
                        if PAIR and rp == reps_p[0] and int(cur[b]["candidates"]) < int(ref[b]["candidates"]):
                            problems.append(f"{c} batch {b}: {PAIR} visits fewer nodes than {BACK}")
        main_arms = sorted({aa for cc, aa, _ in runs_m if cc == c})
        if not main_arms:
            problems.append(f"{c}: no arm of the main campaign")
        for arm in main_arms:
            other = runs_m[(c, arm, min(rp for cc, aa, rp in runs_m if cc == c and aa == arm))]
            for b in set(ref) & set(other):
                if ref[b]["status"] == other[b]["status"] == "OK":
                    compared += 1
                    if ref[b]["patterns"] != other[b]["patterns"]:
                        problems.append(f"{c} batch {b}: {BACK} finds {ref[b]['patterns']} patterns, {arm} "
                                        f"{other[b]['patterns']}")
    tot = totals(runs_m)
    tot.update(totals(runs_b))
    tot.update(totals(runs_p))
    out = {"arm": BACK, "pair_arm": PAIR, "source": [(p.resolve().relative_to(ROOT).as_posix() if p.resolve().is_relative_to(ROOT) else p.name) for p in list(a.main) + [a.backward]],
           "commits_main": commits_m, "commits_backward": commits_b, "measured_code_diff": diff,
           "allowed_diff": ALLOWED_DIFF, "cells": len(cells), "values_compared": compared, "problems": problems,
           "counts": {}, "cells_detail": {}, "session_check": {}}
    counts = collections.defaultdict(collections.Counter)
    for c in cells:
        key = "/".join(c)
        d = {}
        t = tot[(c, BACK)]
        okv = [v for v in t.values() if v is not None]
        d["backward_median_total_ms"] = round(statistics.median(okv) / 1e6, 3) if okv and len(okv) == len(t) else None
        for name, num, den in COMPARISONS:
            res = ae.compare(tot, c, num, den)
            d[name] = res
            if res is not None:
                counts[name][res["outcome"]] += 1
        if PAIR:
            d["L1_least_vs_pair"] = ae.compare(tot, c, BACK, PAIR)  # ratio = BACK over PAIR, as in the table header
            r1p, r1b = runs_p.get((c, PAIR, 1), {}), runs_b.get((c, BACK, 1), {})
            bs = [b for b in sorted(r1b) if b >= 1]
            if bs and all(b in r1p and r1p[b]["status"] == r1b[b]["status"] == "OK" for b in bs):
                np_, nb = sum(int(r1p[b]["candidates"]) for b in bs), sum(int(r1b[b]["candidates"]) for b in bs)
                d["node_ratio_pair_over_least"] = round(np_ / nb, 4) if nb else None
                d["nodes_pair"], d["nodes_least"] = np_, nb
            else:
                d["node_ratio_pair_over_least"] = None
                d["node_ratio_note"] = "a batch of repetition 1 timed out in one arm"
        out["cells_detail"][key] = d
    out["counts"] = {k: dict(v) for k, v in counts.items()}
    tot_c = totals(runs_c)
    for (c, _), t in sorted(tot_c.items()):
        main_t = [v for v in tot.get((c, ae.P), {}).values() if v is not None]
        chk = t.get(1)
        if not main_t or chk is None:
            out["session_check"]["/".join(c)] = {"note": "no comparable total (time-out or no main repetitions)"}
            continue
        med = statistics.median(main_t)
        own = [v / med for v in main_t]
        dev, spread = abs(chk / med - 1), max(abs(x - 1) for x in own)
        out["session_check"]["/".join(c)] = {"check_over_main_median": round(chk / med, 4),
                                             "main_repetitions": len(main_t),
                                             "main_range_over_median": [round(min(own), 4), round(max(own), 4)],
                                             "passed": dev <= spread}
    if not out["session_check"]:
        problems.append("no session-check row: the session cannot be set beside the main campaign")
    passed = {k.split("/")[0] for k, v in out["session_check"].items() if v.get("passed")}
    held = sorted({c[0] for c in cells} - passed)
    counts = collections.defaultdict(collections.Counter)
    for key, d in out["cells_detail"].items():
        d["held"] = key.split("/")[0] in held
        for name in [x[0] for x in COMPARISONS] + (["L1_least_vs_pair"] if PAIR else []):
            if d.get(name) is not None and (not d["held"] or name == "L1_least_vs_pair"):
                counts[name][d[name]["outcome"]] += 1
    out["counts"] = {k: dict(v) for k, v in counts.items()}
    out["held_datasets"] = held
    dst = a.backward.resolve().parent
    (dst / "analysis.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    lines = ["# Experiment 16, backward update (generated by analysis/analyze_backward.py)", "",
             f"Ratio = {BACK} over the other arm (below 1: the backward update is faster); median over repetitions "
             "of the total time of batches 1..k.", "",
             "| cell | backward median ms | B1 vs incremental | B2 vs rebuild | B3 vs remine | held |", "|---|---|---|---|---|---|"]
    for key, d in out["cells_detail"].items():
        f = lambda r: "-" if r is None else (f"{r['ratio_of_medians']} [{r['ci95'][0]}, {r['ci95'][1]}] ({r['repetitions']}) {r['outcome']}"
                                             if "ratio_of_medians" in r else r["outcome"])
        lines.append(f"| {key} | {d['backward_median_total_ms']} | {f(d['B1_vs_incremental'])} | {f(d['B2_vs_rebuild'])} | "
                     f"{f(d['B3_vs_remine'])} | {'yes' if d['held'] else ''} |")
    if PAIR:
        lines += ["", f"{BACK} over {PAIR} (L1; below 1: {BACK} is faster), and nodes visited by {PAIR} over {BACK} "
                  "in repetition 1:", "", "| cell | time ratio | node ratio |", "|---|---|---|"]
        for key, d in out["cells_detail"].items():
            r = d.get("L1_least_vs_pair")
            lines.append(f"| {key} | {'-' if r is None else str(r['ratio_of_medians']) + ' [' + str(r['ci95'][0]) + ', ' + str(r['ci95'][1]) + '] ' + r['outcome']} "
                         f"| {d.get('node_ratio_pair_over_least', '-')} |")
    lines += ["", "Session check (HAUSP-UB[prefix+noEUCS], one repetition, over the median of the main campaign):", "",
              "| cell | check / main median | main repetitions | main range / median | passed |", "|---|---|---|---|---|"]
    for key, v in out["session_check"].items():
        lines.append(f"| {key} | {v.get('check_over_main_median', '-')} | {v.get('main_repetitions', '-')} | "
                     f"{v.get('main_range_over_median', v.get('note'))} | {v.get('passed', '-')} |")
    lines += ["", f"Counts (held datasets excluded): {json.dumps(out['counts'])}",
              f"Held datasets (session check failed or missing): {held}",
              f"Integrity: {len(problems)} problems; {compared} values compared."] + [f"- {p}" for p in problems[:20]]
    (dst / "analysis.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    sys.exit(1 if problems or compared == 0 else 0)


if __name__ == "__main__":
    main()
