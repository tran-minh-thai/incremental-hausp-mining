#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Export, as data, every measured quantity the manuscript on IncHAUSP-BT quotes.

Writes results-gen2/paper-bt/numbers.json: numbers, counts and cell lists keyed by CSV names; no wording, no markup.

Sources, all inside the repository:
  results-gen2/batch-update/                    experiment 17 (analysis/analyze_batch_update.py must report no problem)
  results-invariant/update-work/                nodes computed from the stored sequences (analysis/count_update_work.py)
  results-invariant/result-change/              how the result changes per batch, patterns of one customer (analysis/count_result_change.py)
  results-probe/inchausp-bt-results/summary.json   every pattern set against EHAUSM's; no times
  results-invariant/inchausp-bt-check/          the class against the definitions on random databases, with injected faults
  results-invariant/ehausm-check/               EHAUSM against an exhaustive enumeration on random databases
  results-gen2/added-cells/                     the daily cell measured later, the size limit on H&M, and the live heap by phase, the input list
                                                emptied once the structures are built (analysis/analyze_added_cells.py, analyze_live_heap.py)
  results-gen2/remine/                          the runs in which a batch is mined again, measured with U-HPAUSM at that step; they replace the
                                                runs of the same cell and limit in the three campaigns above and below (analysis/analyze_remine.py)
  results-gen2/threads/, threads-lowest/        IncHAUSP-BT over 1 to 16 threads (analysis/analyze_threads.py)
  results-invariant/dropped-lines/              purchase lines left out of the inputs (analysis/count_dropped_lines.py)
  results-invariant/streamed-result/            the results of that daily cell, compared by hash over its arms (analysis/count_streamed_result.py)
  results-gen2/static-miners/                   two static miners in one campaign (analysis/analyze_static_miners.py); null until it is measured
  results-invariant/pair-count-simulation/      how often the outcome rule separates two identical arms, by paired runs
  datasets/maint/<NAME>-<W8|D56>/               the inputs, checked against MANIFEST.sha256; results-gen2/paper-bt/
                                                dataset_profiles.json holds what was measured from them
  scripts/plans/batch-update.json, MEASUREMENT_MACHINE.txt, results-probe/select-xi/ and results-probe/first-batch-static/
                                                (the registered choice of the thresholds)

Two statistics are computed here, by the rule of the analysis (median over repetitions, percentile bootstrap over paired
repetitions): the comparison with EHAUSM when reading the input is left out of both arms, and when the load of the base
database is added to both.

    python3 analysis/export_paper_bt.py
"""
import csv
import datetime
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
import analyze_batch_update as abu  # noqa: E402
import analyze_added_cells as added  # noqa: E402
import analyze_remine as remine  # noqa: E402
import common  # noqa: E402
import count_result_change as change  # noqa: E402
import count_streamed_result as streamed  # noqa: E402
import count_update_work as work  # noqa: E402
import export_paper_v2 as v2  # noqa: E402
import rank_correlations  # noqa: E402
import run_batch_update_results as res  # noqa: E402
from update_profile import SCALE  # noqa: E402

OUT = ROOT / "results-gen2" / "paper-bt"
BASE = ROOT / "results-gen2" / "batch-update"
BT, FORWARD, EHAUSM = res.ARMS
SCHEDULES = ("W8", "D56")
ADDED, REMINED = ROOT / added.DIR, ROOT / remine.DIR
DAILY = f"{added.DAILY[0]}/{float(added.DAILY[1])}"


def fail(msg):
    print(f"export_paper_bt: {msg}", file=sys.stderr)
    sys.exit(1)


def timed():
    """{(cell, xi, arm): {repetition: {batch: row}}} of the timed runs: the cell measured later included, the cells that mine again replaced."""
    out = {}
    for d in (BASE, ADDED, REMINED):
        if d == REMINED:
            out = {k: v for k, v in out.items() if k[:2] not in [(c, float(xi)) for c, xi in remine.CELLS]}
        for r in csv.DictReader(l for l in (d / added.CSV).read_text(encoding="utf-8").splitlines() if not l.startswith("#")):
            if r["dataset"] != "dataset":
                out.setdefault((f"{r['dataset']}-{r['schedule']}", float(r["xi"]), r["arm"]), {}).setdefault(int(r["rep"]), {})[int(r["batch"])] = r
    return out


def cells(analysis, rows):
    out = {}
    for cell, xi in res.CELLS + res.ADDED:
        k = f"{cell}/{float(xi)}"
        a = analysis[k]
        total = lambda arm, f: {rp: sum(f(b, r) for b, r in v.items()) for rp, v in rows[(cell, float(xi), arm)].items()}
        update = lambda b, r: int(r["total_ns"]) if b else 0
        no_read = lambda b, r: int(r["total_ns"]) - int(r["read_ns"]) if b else 0
        whole = lambda b, r: int(r["total_ns"])
        search = lambda b, r: int(r["search_ns"]) if b else 0
        ratio = lambda f, name: common.bootstrap_ratio(total(BT, f), total(EHAUSM, f), f"{k} {name}")
        share = lambda arm: statistics.median(
            sum(int(r["read_ns"]) for b, r in v.items() if b) / sum(int(r["total_ns"]) for b, r in v.items() if b)
            for v in rows[(cell, float(xi), arm)].values())
        phase = lambda arm, p: statistics.median(sum(int(r[p]) for b, r in v.items() if b) / sum(int(r["total_ns"]) for b, r in v.items() if b)
                                                 for v in rows[(cell, float(xi), arm)].values())
        w = {int(r["batch"]): r for r in work.table(work.path(cell, xi))}
        if len(w) != res.batches(cell):
            fail(f"{k}: update-work covers {len(w)} of {res.batches(cell)} batches; run analysis/count_update_work.py")
        bt = rows[(cell, float(xi), BT)][1]
        fw = rows[(cell, float(xi), FORWARD)][1]
        kept = [b for b in w if b and w[b]["mined_again"] == "0"]
        both = [b for b in kept if fw[b]["mined_again"] == "0"]
        in_both = lambda t, col: sum(int(t[b][col]) for b in both)
        again = lambda b, r: int(r["total_ns"]) if b and r["mined_again"] == "1" else 0
        out[k] = {
            "dataset": cell.rsplit("-", 1)[0], "schedule": cell.rsplit("-", 1)[1], "xi": xi, "batches": a["batches"],
            "patterns_last": a["patterns_last"], "update_ms": a["update_ms"], "load_ms": a["load_ms"], "phases_ms": a["phases_ms"],
            "vs_ehausm": a["vs_ehausm"], "vs_forward": a["vs_forward"], "load_vs_ehausm": a["load_vs_ehausm"],
            "vs_ehausm_without_reading": ratio(no_read, "without reading"), "vs_ehausm_with_load": ratio(whole, "with the load"),
            # everything but reading in IncHAUSP-BT, over the search phase alone of EHAUSM (its reading and building left out)
            "vs_ehausm_search_only": common.bootstrap_ratio(total(BT, no_read), total(EHAUSM, search), f"{k} search only"),
            "phase_share": {arm: {p[:-3]: round(phase(arm, p), 4) for p in abu.PHASES} for arm in (BT, EHAUSM)},
            "read_share": {BT: round(share(BT), 4), EHAUSM: round(share(EHAUSM), 4)},
            "batches_faster": a["batches_faster"], "mined_again": a["mined_again"],
            "tree_per_occurrence_max": max(int(r["tree_size"]) / int(r["occurrences"]) for r in bt.values()),
            "nodes_stored_sum": sum(int(w[b]["nodes"]) for b in kept), "nodes_computed_sum": sum(int(w[b]["nodes_computed"]) for b in kept),
            "nodes_new_sum": sum(int(w[b]["nodes_new"]) for b in kept), "nodes_resummed_sum": sum(int(w[b]["nodes_resummed"]) for b in kept),
            "recorded_per_tree_max": max((int(r["items_recorded"]) / int(r["tree_size"]) for r in w.values() if int(r["tree_size"])), default=0),
            "referred_per_tree_max": max((int(r["items_referred"]) / int(r["tree_size"]) for r in w.values() if int(r["tree_size"])), default=0),
            "items_entered": [int(w[b]["items_entered"]) for b in sorted(w)],
            "batches_kept": len(kept), "occurrences_sum": sum(int(w[b]["occurrences"]) for b in kept),
            "positions_changed_sum": sum(int(w[b]["positions_changed"]) for b in kept),
            "positions_evaluated_sum": sum(int(w[b]["positions_evaluated"]) for b in kept),
            # the reading of the two trees, over the batches that neither mines again
            "batches_kept_by_both": len(both), "forward_mined_again": [b for b in sorted(fw) if fw[b]["mined_again"] == "1"],
            "read_by_both": {arm: {c: in_both(t, f"positions_{c}") for c in ("changed", "evaluated")} for arm, t in ((BT, bt), (FORWARD, fw))},
            "remine_share": round(statistics.median(x / y for x, y in zip(total(BT, again).values(), total(BT, update).values())), 4),
            "series_ms": {arm: [statistics.median(int(v[b]["total_ns"]) for v in rows[(cell, float(xi), arm)].values()) / 1e6
                                for b in range(a["batches"] + 1)] for arm in res.ARMS}}
        if a["update_ms"][BT] != round(statistics.median(total(BT, update).values()) / 1e6, 3):
            fail(f"{k}: the totals read here differ from the analysis")
    return out


def datasets():
    man, store = v2.manifest(), OUT / "dataset_profiles.json"
    profiles = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
    out = {}
    for name in v2.E2E_DATASETS:
        for s in SCHEDULES:
            cell = f"{name}-{s}"
            digests = v2.manifest_digests(cell, man)
            if all((ROOT / "datasets" / "maint" / cell / f).exists() for f in v2.INPUT_FILES):
                profiles[cell] = {"inputs_sha256": digests, "profile": v2.dataset_cell(name, s, digests)}
            out.setdefault(name, {})[s] = v2.stored_profile(cell, digests, profiles)
    store.write_bytes((json.dumps(profiles, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    return out


def initial_days():
    """Days covered by the initial database of the weekly schedule, first and last included, from the generated datasets/maint/INPUTS.md."""
    text, out = (ROOT / "datasets" / "maint" / "INPUTS.md").read_text(encoding="utf-8"), {}
    for name in v2.E2E_DATASETS:
        part = re.search(rf"^### .*\(`{name}`\)$(.*?)(?=^### |\Z)", text, re.M | re.S).group(1)
        first = re.search(r"; days (\S+) to ", part).group(1)
        end = re.search(r"Schedule weekly \(`W8`\): base database before (\S+),", part).group(1)
        out[name] = (datetime.date.fromisoformat(end) - datetime.date.fromisoformat(first)).days
    return out


def result_change():
    """Per cell, medians over the update batches, the empty one included: the share of R_t that was not in R_(t-1), and the
    share of R_(t-1) that is not in R_t; and the counts of the first and the last result."""
    out = {}
    for cell, xi in res.CELLS:
        rows, facts = change.load(cell, xi)
        n = [int(r["patterns"]) for r in rows]
        median = lambda col, of: statistics.median(int(rows[b][col]) / of(b) for b in range(1, len(rows)))
        out[f"{cell}/{float(xi)}"] = {
            "entering_median": median("entering", lambda b: n[b]), "leaving_median": median("leaving", lambda b: n[b - 1]),
            "patterns": n, "patterns_first": n[0], "patterns_last": n[-1], "absent_from_first": int(rows[-1]["absent_from_base"]),
            change.ABSENT: 0, change.WITH_TOP: 0,  # replaced below where a final pattern is of one customer
            **{k: int(v) if v.isdigit() else v for k, v in facts.items() if not k.startswith("example_")}}
    # the cell measured later: its rows from the streamed results; its first and last result are those of the weekly schedule, which
    # reaches the same data (count_streamed_result compares their sizes)
    cell, xi = added.DAILY
    week, rows, own = f"{cell.replace('-D56', '-W8')}/{float(xi)}", added.streamed(BT), streamed.owners()
    n = [int(r["patterns"]) for r in rows]
    median = lambda col, of: statistics.median(int(rows[b][col]) / of(b) for b in range(1, len(rows)))
    if (n[0], n[-1], int(rows[-1]["absent_from_base"])) != tuple(out[week][c] for c in ("patterns_first", "patterns_last", "absent_from_first")):
        fail("the added cell does not start and end as its weekly schedule does")
    top = own[max(own)]
    out[DAILY] = {**{k: v for k, v in out[week].items() if k != "top_occurrence_batch"}, "patterns": n,
                  "entering_median": median("entering", lambda b: n[b]), "leaving_median": median("leaving", lambda b: n[b - 1]),
                  "largest": {"batch": int(top["batch"]), "patterns": int(top["patterns"]), "top_customer": top["top_customer"],
                              "top_customer_patterns": int(top["top_customer_patterns"])}}
    return out


def exactness():
    s = json.loads((ROOT / "results-probe" / "inchausp-bt-results" / "summary.json").read_text(encoding="utf-8"))
    if s["cells"] != len(res.CELLS) or any(d for _, d in s["compared_and_different"].values()):
        fail(f"the comparison with EHAUSM is incomplete or differs: {s['compared_and_different']}")
    files = sorted((ROOT / "results-invariant" / "inchausp-bt-check").glob("*.txt"))
    text = files[-1].read_text(encoding="utf-8")
    total = {k: int(v) for k, v in re.findall(r"'([a-z ]+)': (\d+)", text.splitlines()[-1])}
    faults = dict(re.findall(r"'(\w+)': (True|False)", text.splitlines()[-1]))
    wrong = [int(x) for l in text.splitlines() if "fault=none" in l for x in re.findall(r"wrong (\d+)|over (\d+)", l) for x in x if x]
    if any(wrong) or not wrong or set(faults.values()) != {"True"}:
        fail(f"{files[-1].name}: a check without a fault failed, or a fault was not caught")
    # the cell measured later: count, sum of the hashes of "pattern TAB utility" and lengths of every batch
    ref = added.streamed(EHAUSM)
    longest = max(int(x.split(":")[0]) for r in ref for x in r["lengths"].split())
    return {"cells": s["cells"] + 1, "cells_by_hash": 1, "batches_by_hash": len(ref),
            "batches_compared": {m: [v[0] + len(ref), v[1]] for m, v in s["compared_and_different"].items()},
            "max_length": {**{k: v["max_length"] for k, v in s["detail"].items()}, " ".join(added.DAILY): longest},
            "random_databases": sum(int(m) for m in re.findall(r"^databases=(\d+) .*fault=none", text, re.M)), "random_compared": total,
            "faults": sorted(faults), "file": files[-1].name}


def ehausm_enumeration():
    """Runs of EHAUSM compared with an exhaustive enumeration on random databases, without a fault."""
    text = sorted((ROOT / "results-invariant" / "ehausm-check").glob("*.txt"))[-1].read_text(encoding="utf-8")
    m = re.search(r"random (\d+) \d+ \|", text.splitlines()[0])
    n = re.search(r"^fault '': compared (\d+) result sets .*wrong sets 0, node counts 0, bounds 0$", text, re.M)
    faults = re.findall(r"^fault '\w+': .*wrong sets (\d+)", text, re.M)
    if not m or not n or len(faults) != 4 or "0" in faults:
        fail("the comparison of EHAUSM with the enumeration failed, or a fault was not caught")
    # U-HPAUSM, the step beyond the size limit: the same number of databases and runs, four seeds
    text = sorted((ROOT / "results-invariant" / "uhpausm-check").glob("*.txt"))[-1].read_text(encoding="utf-8")
    runs = re.findall(r"^random (\d+) \d+ \| exit 0 \| fault '': compared (\d+) result sets .*?; wrong sets 0, bounds 0;", text, re.M)
    wrong = re.findall(r"^random \d+ \d+ \w+ \| exit 1 \| fault '\w+': .*?; wrong sets (\d+)", text, re.M)
    if len(re.findall(r"^random \d+ \d+ \|", text, re.M)) != len(runs) or len(wrong) != 5 or "0" in wrong:
        fail("the comparison of U-HPAUSM with the enumeration failed, or a fault was not caught")
    return {"ehausm_databases": int(m.group(1)), "ehausm_results": int(n.group(1)),
            "uhpausm_databases": sum(int(a) for a, _ in runs), "uhpausm_results": sum(int(b) for _, b in runs)}


def live_heap(again):
    """Largest live heap by phase, medians over the repetitions of the plan added-cells; the cell that mines again from its own runs."""
    d = {**json.loads((ADDED / "live-mem" / "analysis.json").read_text(encoding="utf-8"))["live_heap_mb"], **again["live_heap_mb"]}
    runs = {v["runs"] for c in d.values() for v in c.values()}
    if len(runs) != 1:
        fail(f"live heap: numbers of repetitions differ: {runs}")
    overlap = sorted(k for k, c in d.items() if c[BT]["peak"]["min"] <= c[EHAUSM]["peak"]["max"] and c[EHAUSM]["peak"]["min"] <= c[BT]["peak"]["max"])
    return {"live_heap_mb": {k: {m: {p: v[p]["median"] for p in ("peak", "build", "work")} for m, v in c.items()} for k, c in d.items()},
            "live_heap_repetitions": runs.pop(), "live_heap_overlap": overlap}        # cells where the runs of the two arms do not separate


def static_miners(again):
    """IncHAUSP-BT, EHAUSM and U-HPAUSM of the plan static-miners; None until its runs are in. The two cells that mine again: from the plan remine."""
    f = ROOT / "results-gen2" / "static-miners" / "analysis.json"
    if not f.exists():
        return {"static_miners": None}
    subprocess.run([sys.executable, "-B", str(ROOT / "analysis" / "analyze_static_miners.py")], cwd=ROOT, stdout=subprocess.DEVNULL, check=True)
    d = json.loads(f.read_text(encoding="utf-8"))
    if len(d["cells"]) != len(res.CELLS):
        fail(f"static miners: {len(d['cells'])} cells")
    keep = ("update_ms", "vs_ehausm", "vs_uhpausm", "uhpausm_vs_ehausm", "nodes")
    own = lambda a: {"update_ms": {m: v for m, v in a["update_ms"].items() if m != FORWARD}, "vs_ehausm": a["vs"][EHAUSM], "vs_uhpausm": a["vs"][added.UHPAUSM],
                     "uhpausm_vs_ehausm": a["uhpausm_vs_ehausm"], "nodes": a["nodes"]}         # their four arms ran side by side
    return {"static_miners": {"cells": {**{k: {x: c[x] for x in keep} for k, c in d["cells"].items()}, **{k: own(a) for k, a in again["cells"].items()}},
                              "outcome_differs_from_main_campaign": d["outcome_differs_from_main_campaign"]}}


def threads():
    """IncHAUSP-BT over several threads against itself on one thread, in its own campaign."""
    out = {}
    for plan, n in (("threads", 2), ("threads-lowest", 6)):
        d = json.loads((ROOT / "results-gen2" / plan / "analysis.json").read_text(encoding="utf-8"))
        if d["problems"] or len(d["cells"]) != n:
            fail(f"the analysis of {plan} reports a problem")
        out.update({k: {n: {x: v.get(x) for x in ("update_ms", "load_ms", "phases_ms", "update", "load", "repetitions")} for n, v in c["threads"].items()}
                    for k, c in d["cells"].items()})
    return out


def purchase_lines():
    """Purchase lines of the source logs, those left out, and the factor that scales a value to an integer."""
    d = json.loads((ROOT / "results-invariant" / "dropped-lines" / "dropped_lines.json").read_text(encoding="utf-8"))
    return {k: {"read": v["purchase_lines"], "dropped": v["dropped"], "scale": SCALE[k], "kept_utility": v["kept_utility"]} for k, v in d.items()}


def thresholds():
    """The registered choice: neighbours of the target of 10^4 on Ta-Feng, and what limited the grid of REES46 cosmetics."""
    out = v2.thresholds()
    probe = lambda f: json.loads((ROOT / "results-probe" / f).read_text(encoding="utf-8"))
    ok = sorted((r for r in probe("select-xi/20261111-101639/runs.json")["TAFENG"] if r["status"] == "OK"), key=lambda r: -r["xi"])
    i = next(i for i, r in enumerate(ok) if r["patterns"] > 10 ** 4)
    out["tafeng_around_target"] = [{k: r[k] for k in ("xi", "patterns")} for r in ok[i - 1:i + 1]]
    first, meta = (probe("first-batch-static/20261123-201951/" + f) for f in ("runs.json", "run_meta.json"))
    out["selection_limit_s"] = meta["limit_seconds"]
    whole = [r["xi"] for r in next(iter(probe("select-xi/20261123-215223/runs.json").values())) if r["status"] == "OK"]
    timed_out = [r["xi"] for r in first["W8"] if r["status"] == "OT"]
    lowest = min(a["xi"] for a in out["cosmetics_accepted"])
    out["cosmetics_first_batch_decides"] = min(whole) in timed_out and min(whole) < lowest and all(x in timed_out for x in whole if x < lowest)
    return out


def false_difference():
    """The larger rate over the two kinds of simulated run times, without a second round of runs."""
    rows = json.loads((ROOT / "results-invariant" / "pair-count-simulation" / "result.json").read_text(encoding="utf-8"))["rows"]
    return {str(n): max(r["false"] for r in rows if r["pairs"] == n) for n in (3, 5)}


def protocol(prov):
    plan = json.loads((ROOT / "scripts" / "plans" / "batch-update.json").read_text(encoding="utf-8"))
    get = lambda c, k: c["args"][c["args"].index(k) + 1]
    reps, limits = {}, set()
    for c in plan["commands"]:
        d = c["results_dir"].split("/")[-1]
        reps.setdefault(d, set()).add(int(get(c, "--rep")))
        limits.add(int(get(c, "--limit-s")))
    machine = dict(re.findall(r"^(\w+)\s*=\s*(.+?)\s*$", (ROOT / "MEASUREMENT_MACHINE.txt").read_text(encoding="utf-8"), re.M))
    return {"commands": len(plan["commands"]), "repetitions": {k: len(v) for k, v in reps.items()}, "limit_s": sorted(limits),
            "machine": machine, "provenance": prov}


def main():
    for f in ("analyze_batch_update.py", "analyze_added_cells.py", "analyze_live_heap.py", "analyze_threads.py", "analyze_threads.py --dir results-gen2/threads-lowest",
              "analyze_remine.py"):
        subprocess.run([sys.executable, "-B", *f"analysis/{f}".split()], cwd=ROOT, stdout=subprocess.DEVNULL, check=True)
    if work.compare():
        fail("the counts of update work do not match the timed runs")
    if change.compare():
        fail("the counts of the changes of the result do not match the recorded results")
    if streamed.compare():
        fail("the streamed results of the added cell differ over its arms")
    more = json.loads((ADDED / "analysis.json").read_text(encoding="utf-8"))
    analysis = json.loads((BASE / "analysis.json").read_text(encoding="utf-8"))
    again = json.loads((REMINED / "analysis.json").read_text(encoding="utf-8"))
    if analysis["problems"] or more["problems"] or again["problems"]:
        fail("the analysis of experiment 17 reports a problem")
    prov, _ = abu.ae.read(BASE / "exp17" / "experiment17_batch_update.csv")
    if len(prov) != 1:
        fail(f"more than one environment: {prov}")
    OUT.mkdir(parents=True, exist_ok=True)
    limit = {k: {c: {n: v for n, v in x.items() if v is not None and n != "vs_ehausm"} for c, x in y.items()} for k, y in again["limit"].items()}
    data = {"cells": cells({**analysis["cells"], **{k: c["summary"] for k, c in again["cells"].items()}}, timed()), "rank_correlations": None,
            # the daily cell that mines again, with EHAUSM at that step, before the step was given to U-HPAUSM
            "remined_with_ehausm": {"cell": DAILY, "update_ms": more["daily"]["update_ms"]},
            "cap": {**analysis["cap"], **limit}, **live_heap(again), **static_miners(again), "threads": threads(), "purchase_lines": purchase_lines(), "result_change": result_change(), "initial_days": initial_days(), "datasets": datasets(),
            "exactness": {**exactness(), **ehausm_enumeration()}, "false_difference": false_difference(), "protocol": protocol([str(x) for x in next(iter(prov))]), "thresholds": thresholds()}
    data["rank_correlations"] = rank_correlations.coefficients(data["cells"])
    (OUT / "numbers.json").write_bytes((json.dumps(data, indent=1, sort_keys=True) + "\n").encode("utf-8"))
    print(f"export_paper_bt: wrote {(OUT / 'numbers.json').relative_to(ROOT).as_posix()}, {len(data['cells'])} cells")


if __name__ == "__main__":
    main()
