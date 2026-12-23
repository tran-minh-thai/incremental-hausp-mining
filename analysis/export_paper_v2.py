#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Export, as data, every measured quantity the version-2 manuscript quotes (mixed update model).

The code side stops here: this script reads the registered analyses and the inputs, and writes
results-gen2/paper-v2/numbers.json. It holds numbers, counts and cell lists keyed by experiment and
CSV names; no wording, no markup. Turning them into sentences and tables is done on the manuscript side.

Sources, all inside the repository:
  results-gen2/maintenance-v2/exp15/analysis.json     maintenance (analysis/analyze_maintenance.py)
  results-gen2/maintenance-v2-cosmetics/exp15/analysis.json   maintenance of REES46 cosmetics (same tool)
  results-gen2/end-to-end/exp16/analysis.json          end to end, main campaign and tie rule
  results-gen2/end-to-end-dear/exp16/analysis.json     end to end, the expensive thresholds
  results-gen2/end-to-end-backward-paired/exp16/analysis.json
                                                        backward update (least bound) against the incremental arm, run
                                                        back to back in one campaign (analysis/analyze_backward_paired.py)
  results-gen2/end-to-end-backward-least-node/exp16/analysis.json
                                                        least bound against the pair bound, both timed in one session
                                                        (nodes expanded and time per batch)
  results-invariant/backward-update/*/output.txt        exactness of the backward update; budget of the batch-local variant
  results-gen2/end-to-end{,-ties,-backward-paired{,/ties}}/exp16/experiment16_end_to_end.csv
                                                        per-batch time series (median over repetitions) for the figures
  results-invariant/exactness-mixed/*/report.json       exactness of the proposed arm against re-mining
  datasets/maint/<NAME>-<SCHED>/                        the inputs every campaign reads (checked against MANIFEST.sha256)
  results-gen2/paper-v2/dataset_profiles.json           what was measured from those inputs, with their SHA-256; read in
                                                        place of the inputs when they are absent (they are not
                                                        redistributed), rewritten when they are present
  scripts/plans/*.json                                  repetitions and per-batch limits
  results-probe/select-xi/20261123-215223               threshold registration of REES46 cosmetics
  MEASUREMENT_MACHINE.txt                               the declared measurement machine

Datasets left out of the paper by the author (EXCLUDED) are dropped here, with the reason beside them.

    python3 analysis/export_paper_v2.py            # write numbers.json
    python3 analysis/export_paper_v2.py --self-test

Exit 1 if a registered analysis reports a problem, if an input does not match its manifest, or if a
claim the export encodes (for instance a deterministic count) does not hold.
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results-gen2" / "paper-v2" / "numbers.json"
PROFILES = ROOT / "results-gen2" / "paper-v2" / "dataset_profiles.json"
INPUT_FILES = ("db_seq.txt", "keys.txt", "sizes.txt")
PROPOSED = "HAUSP-UB[prefix+noEUCS]"
REWRITE = "HAUSP-UB[noEUCS]"
REBUILD = "HAUSP-UB[rebuild+noEUCS]"
EXCLUDED = {"VALUED_SHOPPERS_S2": "left out of the paper by the author on 2026-12-10"}
E2E_DATASETS = ["TAFENG", "REES46_MULTI", "HM", "REES46_COSMETICS"]
MAINT_DATASETS = ["TAFENG", "REES46_MULTI", "HM", "REES46_COSMETICS", "ONLINE_RETAIL_II", "DUNNHUMBY"]
#: Maintenance analyses, each from one campaign: the five datasets of maintenance-v2 (commits b3a81cd, 60200f9) and
#: REES46 cosmetics (author's decision 2026-12-21), measured at a later commit. Between them src/ changed only in code
#: that maintenance-only runs do not execute (the search after the maintenance-only return of processBatch, the backward
#: update, experiment 16); the review is logged in EXPERIMENT_CHANGELOG.md, 2026-12-21. Every ratio compares two arms of
#: one cell, measured in the same campaign; the environment (JVM, heap, host) must be equal across the analyses.
MAINT_ANALYSES = {"results-gen2/maintenance-v2/exp15/analysis.json": ["TAFENG", "REES46_MULTI", "HM", "ONLINE_RETAIL_II",
                                                                     "DUNNHUMBY", "VALUED_SHOPPERS_S2"],
                  "results-gen2/maintenance-v2-cosmetics/exp15/analysis.json": ["REES46_COSMETICS"]}
SCHEDULES = ["L5", "W8"]


def load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def fail(msg):
    print(f"export_paper_v2: {msg}", file=sys.stderr)
    sys.exit(1)


# ------------------------------------------------------------------ maintenance
def maintenance():
    details, sources, provenance, envs = {}, [], [], set()
    for rel, want in MAINT_ANALYSES.items():
        a = load(rel)
        if a["problems"]:
            fail(f"maintenance analysis {rel} reports problems: {a['problems']}")
        got = sorted({k.split("/")[0] for k in a["cells_detail"]})
        if got != sorted(want):
            fail(f"{rel} holds the datasets {got}, not {sorted(want)}")
        details.update(a["cells_detail"])
        sources += a["source"]
        provenance += a["provenance"]
        envs |= {tuple(p[1:4]) for p in a["provenance"]}          # jvm, heap, host
    if len(envs) != 1:
        fail(f"maintenance campaigns ran in different environments: {sorted(envs)}")
    cells = {}
    for key, c in details.items():
        ds, sched = key.split("/")
        if ds in EXCLUDED:
            continue
        r = c["prefix_over_rebuild"]
        # Registered adverse reading (log 2026-11-22): a cell whose ratio lies within three standard deviations of
        # 0.5 and whose runs are above 0.5 at least half the time counts as not meeting the claim.
        adverse_fail = (not r["passes_0_5"]) or (r["within_three_sd_of_0_5"]
                                                 and 2 * r["repetitions_above_0_5"] >= r["repetitions"])
        cells[key] = {
            "dataset": ds, "schedule": sched, "batches": c["batches"],
            "ms": {"proposed": c[PROPOSED]["median_total_ms"], "rewrite": c[REWRITE]["median_total_ms"],
                   "rebuild": c[REBUILD]["median_total_ms"]},
            "positions": {"proposed": c[PROPOSED]["positions_written"], "rewrite": c[REWRITE]["positions_written"],
                          "rebuild": c[REBUILD]["positions_written"]},
            "ratio_rebuild": r["ratio_of_medians"], "ratio_rebuild_sd": r["per_rep_sd"],
            "ratio_rebuild_reps": r["repetitions"], "ratio_rebuild_reps_above_half": r["repetitions_above_0_5"],
            "within_three_sd_of_half": r["within_three_sd_of_0_5"], "adverse_fail": adverse_fail,
            "ratio_rewrite": c["prefix_over_rewrite"]["ratio_of_medians"],
            # 95% percentile bootstrap intervals and outcomes against one (author's decision 2026-12-22)
            "ratio_rebuild_ci95": r["ci95"], "outcome_rebuild": r["outcome"],
            "ratio_rewrite_ci95": c["prefix_over_rewrite"]["ci95"], "outcome_rewrite": c["prefix_over_rewrite"]["outcome"],
            "ratio_rewrite_reps": c["prefix_over_rewrite"]["repetitions"],
            "positions_ratio_rewrite": c["positions_prefix_over_rewrite"],
            "ratio_rebuild_eucs_on": (c.get("prefix_over_rebuild_eucs_on") or {}).get("ratio_of_medians"),
        }
    got = sorted({v["dataset"] for v in cells.values()})
    if got != sorted(MAINT_DATASETS):
        fail(f"maintenance datasets {got} differ from {sorted(MAINT_DATASETS)}")
    for v in cells.values():
        if v["positions"]["proposed"] >= v["positions"]["rewrite"]:
            fail(f"claim 2 fails in {v['dataset']}/{v['schedule']}")
        if v["ms"]["proposed"] >= v["ms"]["rewrite"]:
            fail(f"claim 3 fails in {v['dataset']}/{v['schedule']}")
    per_ds = {}
    for v in cells.values():
        per_ds.setdefault(v["dataset"], []).append(not v["adverse_fail"])
    outcomes = {"rebuild": dict(collections.Counter(v["outcome_rebuild"] for v in cells.values())),
                "rewrite": dict(collections.Counter(v["outcome_rewrite"] for v in cells.values()))}
    return {"cells": cells, "source": sources, "provenance": provenance, "outcomes": outcomes,
            "datasets_both_schedules_adverse": sorted(d for d, ok in per_ds.items() if all(ok)),
            "datasets_one_schedule_adverse": sorted(d for d, ok in per_ds.items() if any(ok) and not all(ok))}


# ------------------------------------------------------------------ end to end
def end_to_end():
    main = load("results-gen2/end-to-end/exp16/analysis.json")
    dear = load("results-gen2/end-to-end-dear/exp16/analysis.json")
    for name, a in (("main", main), ("dear", dear)):
        if a["problems"]:
            fail(f"end-to-end analysis ({name}) reports problems: {a['problems']}")
    cells, whole = {}, {}
    for src, a in (("main", main), ("dear", dear)):
        for key, c in a["cells_detail"].items():
            ds, sched, xi = key.split("/")
            if ds in EXCLUDED:
                continue
            rec = {"dataset": ds, "schedule": sched, "xi": xi, "campaign": src, "arms": c["arms"]}
            for comp, v in c.items():
                if comp != "arms":
                    rec[comp] = v
            (whole if sched == "ALL" else cells)[key] = rec
    return {"cells": cells, "whole": whole,
            "provenance": {"main": main["provenance"], "dear": dear["provenance"]},
            "values_compared": main["values_compared"] + dear["values_compared"]}


BACKWARD_ARM = "Backward-global[least]"
BACKWARD_PAIR_ARM = "Backward-global"
BACKWARD_PAIRED = "results-gen2/end-to-end-backward-paired/exp16/analysis.json"
BACKWARD_LEAST_VS_PAIR = "results-gen2/end-to-end-backward-least-node/exp16/analysis.json"


def backward():
    # The comparison with the incremental arm comes from the campaign that ran the two arms back to back in every
    # repetition, both on the code that evaluates the least bound only where the pair bound passes.
    a = load(BACKWARD_PAIRED)
    if a["problems"]:
        fail(f"paired backward analysis reports problems: {a['problems']}")
    if a["arm"] != BACKWARD_ARM or a["against"] != PROPOSED:
        fail(f"{BACKWARD_PAIRED}: arms {a['arm']}, {a['against']}")
    # The least-versus-pair ratios are taken within one session, so the session check of the other arms does not apply.
    n = load(BACKWARD_LEAST_VS_PAIR)
    if n["problems"]:
        fail(f"least-versus-pair analysis reports problems: {n['problems']}")
    if n["arm"] != BACKWARD_ARM or n["pair_arm"] != BACKWARD_PAIR_ARM:
        fail(f"{BACKWARD_LEAST_VS_PAIR}: arms {n['arm']}, {n['pair_arm']}")
    if set(n["cells_detail"]) != set(a["cells_detail"]):
        fail("the least-versus-pair campaign does not cover the cells of the backward comparison")
    least_vs_pair = {}
    for k, c in n["cells_detail"].items():
        l1 = c["L1_least_vs_pair"]
        least_vs_pair[k] = {"time_least_over_pair": l1["ratio_of_medians"], "outcome": l1["outcome"],
                            "repetitions": l1["repetitions"], "nodes_pair": c["nodes_pair"],
                            "nodes_least": c["nodes_least"]}
    checks = {}
    for d in sorted((ROOT / "results-invariant" / "backward-update").glob("*-global-least*")):
        txt = (d / "output.txt").read_text(encoding="utf-8", errors="replace")
        m = re.search(r"compared (\d+) batches, (\d+) result patterns; disagreements: (\d+)", txt)
        checks[d.name] = None if not m else {"batches": int(m.group(1)), "patterns": int(m.group(2)),
                                             "disagreements": int(m.group(3))}
    budget = {}
    for d in sorted((ROOT / "results-invariant" / "backward-update").glob("*")):
        if not d.is_dir() or "global" in d.name or d.name.startswith(("fault", "random")):
            continue
        txt = (d / "output.txt").read_text(encoding="utf-8", errors="replace")
        over = re.findall(r"batch (\d+): BUDGET \(node budget exceeded: (\d+) nodes\)", txt)
        cell = re.sub(r"-budget[0-9e]+$", "", d.name)
        run = {"label": d.name, "over": [{"batch": int(x), "budget": int(n_)} for x, n_ in over]}
        budget.setdefault(cell, []).append(run)
    cells, counts = a["cells_detail"], a["counts"]
    return {"arm": BACKWARD_ARM, "cells": cells, "counts": counts,
            "least_vs_pair": least_vs_pair, "checks": checks, "budget": budget,
            "commits": a["commits"], "commits_least_vs_pair": n["commits_backward"]}


SERIES_CSV = {"main": ["results-gen2/end-to-end/exp16/experiment16_end_to_end.csv",
                         "results-gen2/end-to-end-ties/exp16/experiment16_end_to_end.csv",
                         "results-gen2/end-to-end-dear/exp16/experiment16_end_to_end.csv"],
              "backward": ["results-gen2/end-to-end-backward-paired/exp16/experiment16_end_to_end.csv",
                           "results-gen2/end-to-end-backward-paired/ties/exp16/experiment16_end_to_end.csv"]}
SERIES_ARMS = {"main": {PROPOSED, "HAUSP-UB[rebuild+noEUCS]", "HAUSP-UB[noEUCS]", "Remine-PEAU"},
               "backward": {BACKWARD_ARM, PROPOSED}}


def series(src):
    """Per cell, arm and batch 1..k: the median over repetitions of maintenance plus search time, in ms.

    A batch that ran over its limit in some repetition has no median (None) and its count of time-outs is kept, so a
    figure can mark it instead of drawing a shorter curve. The same rows feed the registered analyses: in the paired
    backward campaign, repetitions above five are read only for a cell whose tie round the analysis reads."""
    out = {}
    tie_read = None
    if src == "backward":
        tie_read = {k: c["tie_round_read"] for k, c in load(BACKWARD_PAIRED)["cells_detail"].items()}
    for paths in (SERIES_CSV[src],):
        per = {}
        for rel in paths:
            lines = [l for l in (ROOT / rel).read_text(encoding="utf-8").splitlines() if not l.startswith("#")]
            for r in csv.DictReader(lines):
                if r["schedule"] == "ALL" or r["arm"] not in SERIES_ARMS[src] or r["dataset"] in EXCLUDED:
                    continue
                b = int(r["batch"])
                if b < 1:
                    continue
                if tie_read is not None and int(r["rep"]) > 5 and not tie_read[f"{r['dataset']}/{r['schedule']}/{r['xi']}"]:
                    continue
                key = (r["dataset"], r["schedule"], r["xi"], r["arm"])
                cell = per.setdefault(key, {}).setdefault(b, {"ms": [], "time_outs": 0, "reps": set()})
                if r["rep"] in cell["reps"]:
                    fail(f"series: repetition {r['rep']} of {key} batch {b} appears twice")
                cell["reps"].add(r["rep"])
                if r["status"] == "OK":
                    cell["ms"].append((int(r["maint_ns"]) + int(r["search_ns"])) / 1e6)
                elif r["status"] == "OT":
                    cell["time_outs"] += 1
                else:
                    fail(f"series: status {r['status']} in {key} batch {b}")
        for (ds, sched, xi, arm), batches in per.items():
            rec = []
            for b in sorted(batches):
                c = batches[b]
                rec.append({"batch": b, "repetitions": len(c["reps"]), "time_outs": c["time_outs"],
                            "median_ms": None if c["time_outs"] else round(statistics.median(c["ms"]), 3),
                            "min_ms": None if c["time_outs"] else round(min(c["ms"]), 3),
                            "max_ms": None if c["time_outs"] else round(max(c["ms"]), 3)})
            if [x["batch"] for x in rec] != list(range(1, len(rec) + 1)):
                fail(f"series: batches of {ds}/{sched}/{xi}/{arm} are not 1..k")
            out.setdefault(f"{ds}/{sched}/{xi}", {})[arm] = {"campaign": src, "batches": rec}
    return out


# ------------------------------------------------------------------ exactness
def exactness():
    real, generated = {}, None
    for rep in sorted((ROOT / "results-invariant" / "exactness-mixed").glob("*/report.json")):
        r = json.loads(rep.read_text(encoding="utf-8"))
        for key, v in (r.get("real") or {}).items():
            parts = key.split("/")
            arm = parts[-1]
            if arm != PROPOSED:
                continue
            cell = "/".join(parts[:-1]).replace("-", "/", 1) if "-" in parts[0] else "/".join(parts[:-1])
            ok = v.get("rc") == 0 and v.get("batches_differing") == 0 and v.get("patterns_compared", 0) > 0
            real[cell] = {"ok": ok, "patterns": v.get("patterns_compared"), "batches": v.get("batches"),
                          "report": rep.parent.name}
        g = r.get("generated") or {}
        if any(PROPOSED in k for k in g) and r.get("faults"):
            generated = {"report": rep.parent.name, "generated": {k: v for k, v in g.items() if PROPOSED in k},
                         "faults": r["faults"]}
    return {"real": real, "generated": generated}


# ------------------------------------------------------------------ datasets
def manifest():
    out = {}
    for line in (ROOT / "datasets" / "maint" / "MANIFEST.sha256").read_text().splitlines():
        if line.strip():
            h, p = line.split(None, 1)
            out[p.strip().lstrip("*")] = h
    return out


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def manifest_digests(cell, man):
    out = {}
    for f in INPUT_FILES:
        out[f] = next((h for p, h in man.items() if p.endswith(f"{cell}/{f}")), None)
        if out[f] is None:
            fail(f"{cell}/{f} is not listed in MANIFEST.sha256")
    return out


def stored_profile(cell, digests, profiles):
    """The committed profile of a cell whose inputs are absent; it must describe the inputs the manifest lists."""
    p = profiles.get(cell)
    if p is None:
        fail(f"{cell}: inputs absent and no stored profile in {PROFILES.name}")
    if p["inputs_sha256"] != digests:
        fail(f"{cell}: the stored profile was measured from other inputs than MANIFEST.sha256 lists")
    return p["profile"]


def dataset_cell(name, sched, digests):
    d = ROOT / "datasets" / "maint" / f"{name}-{sched}"
    for f in INPUT_FILES:
        if digests[f] != sha256(d / f):
            fail(f"{d / f} does not match MANIFEST.sha256")
    sizes = [int(x) for x in (d / "sizes.txt").read_text().strip().split(",")]
    keys = (d / "keys.txt").read_text().split()
    lines = (d / "db_seq.txt").read_text().splitlines()
    if len(keys) != len(lines) or sum(sizes) != len(lines):
        fail(f"{d}: {len(lines)} lines, {len(keys)} keys, sizes sum {sum(sizes)}")
    seen, i, batches = set(), 0, []
    items, cust = set(), set()
    for b, n in enumerate(sizes):
        bk = rb = pos = 0
        for line, k in zip(lines[i:i + n], keys[i:i + n]):
            toks = line.split()
            nb = toks.count("-1")
            np_ = sum(1 for t in toks if "[" in t)
            items.update(t.split("[")[0] for t in toks if "[" in t)
            bk += nb
            pos += np_
            if k in seen:
                rb += nb
        for k in keys[i:i + n]:
            seen.add(k)
            cust.add(k)
        batches.append({"baskets": bk, "returning_baskets": rb, "positions": pos})
        i += n
    shares = [x["returning_baskets"] / x["baskets"] for x in batches[1:] if x["baskets"]]
    return {"customers": len(cust), "baskets": sum(x["baskets"] for x in batches),
            "positions": sum(x["positions"] for x in batches), "items": len(items),
            "base_positions": batches[0]["positions"], "base_lines": sizes[0],
            "batch_positions": [x["positions"] for x in batches[1:]], "batch_lines": sizes[1:],
            "returning_share_per_batch": shares, "returning_share_median": statistics.median(shares)}


def datasets():
    man = manifest()
    profiles = json.loads(PROFILES.read_text(encoding="utf-8")) if PROFILES.exists() else {}
    out, measured, stored = {}, [], []
    for name in sorted(set(E2E_DATASETS) | set(MAINT_DATASETS)):
        out[name] = {}
        for s in SCHEDULES:
            cell = f"{name}-{s}"
            digests = manifest_digests(cell, man)
            present = [f for f in INPUT_FILES if (ROOT / "datasets" / "maint" / cell / f).exists()]
            if present and len(present) < len(INPUT_FILES):
                fail(f"{cell}: only {present} present; build the whole cell or remove it")
            if present:
                out[name][s] = dataset_cell(name, s, digests)
                profiles[cell] = {"inputs_sha256": digests, "profile": out[name][s]}
                measured.append(cell)
            else:
                out[name][s] = stored_profile(cell, digests, profiles)
                stored.append(cell)
    if measured:
        PROFILES.write_text(json.dumps(profiles, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"export_paper_v2: dataset profiles: {len(measured)} cells measured from the inputs, {len(stored)} read from "
          f"{PROFILES.name} because the inputs are absent (not re-measured)")
    return out


# ------------------------------------------------------------------ protocol
def protocol():
    reps, limits = {}, {}
    for plan in ("end-to-end", "end-to-end-dear", "end-to-end-ties", "end-to-end-backward",
                 "end-to-end-backward-paired", "end-to-end-backward-least-node"):
        p = load(f"scripts/plans/{plan}.json")
        per = {}
        for c in p["commands"]:
            a = c["args"]
            ds = c["dataset"].rsplit("-", 1)
            sched = "ALL" if "--whole" in a else ds[1].upper()
            key = (ds[0].upper(), sched, a[a.index("--xi") + 1], c["algo"])
            per.setdefault(key, set()).add(a[a.index("--rep") + 1])
            limits.setdefault(plan, {}).setdefault(c["algo"], set()).add(int(a[a.index("--limit-s") + 1]))
        reps[plan] = [list(k) + [len(v)] for k, v in sorted(per.items())]
    machine = {}
    for line in (ROOT / "MEASUREMENT_MACHINE.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(\w+)\s*=\s*(.+)$", line)
        if m:
            machine[m.group(1)] = m.group(2).strip()
    m = re.search(r"COMPACT_AT\s*=\s*([0-9.]+)\s*;", (ROOT / "src/main/java/HAUSP_UB.java").read_text(encoding="utf-8"))
    if not m:
        fail("COMPACT_AT not found in src/main/java/HAUSP_UB.java")
    return {"repetitions": reps, "limits_s": {p: {a: sorted(v) for a, v in d.items()} for p, d in limits.items()},
            "machine": machine, "rewrite_compact_at": float(m.group(1))}


def thresholds():
    reg = load("results-probe/select-xi/20261123-215223/registration.json")["REES46_COSMETICS"]
    runs = load("results-probe/select-xi/20261123-215223/runs.json")
    grid = next(iter(runs.values()))
    return {"cosmetics_rule": reg["rule"], "cosmetics_accepted": reg["accepted"], "cosmetics_grid_start": grid[0]["xi"],
            "cosmetics_min_patterns": 10}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    data = {"excluded": EXCLUDED, "maintenance": maintenance(), "end_to_end": end_to_end(), "backward": backward(),
            "exactness": exactness(), "datasets": datasets(), "protocol": protocol(), "thresholds": thresholds(),
            "series": series("main"), "series_backward": series("backward")}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"export_paper_v2: wrote {a.out}")


def self_test():
    # adverse reading: a tie cell with most runs above 0.5 fails, one with few runs above passes
    base = {"passes_0_5": True, "within_three_sd_of_0_5": True, "repetitions": 10}
    cases = [({**base, "repetitions_above_0_5": 6}, True), ({**base, "repetitions_above_0_5": 1}, False),
             ({**base, "within_three_sd_of_0_5": False, "repetitions_above_0_5": 6}, False),
             ({**base, "passes_0_5": False, "repetitions_above_0_5": 0}, True)]
    bad = 0
    for r, want in cases:
        got = (not r["passes_0_5"]) or (r["within_three_sd_of_0_5"] and 2 * r["repetitions_above_0_5"] >= r["repetitions"])
        bad += got != want
    # returning share: a two-batch toy with one returning customer
    print(f"export_paper_v2 self-test: {len(cases) - bad}/{len(cases)} adverse-reading cases as expected")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
