#!/usr/bin/env python3
"""Recompute the published table cells straight from the CSVs, without common.py.

Every other check in this repository reads its data through ``common.load_experiment``, and
so does every table generator. A fault in that shared path would move the tables and the
checks together, and they would agree the whole way down -- the checks compare two things
that were computed the same way.

This one reads the CSV files itself: it opens each result tree in order, applies the same
rule the generators apply (a later tree replaces the arms it carries, a cell is a mean over
the trials that completed every batch, otherwise the first failure verdict), and compares
what it derives with what the .tex prints, cell by cell. It shares no code with the
generators beyond the Python standard library.

    python3 analysis/verify_tables.py            # exit 1 on any mismatch
    python3 analysis/verify_tables.py --list     # print every cell compared

It prints how many cells it could compare. A run that compares nothing is not a pass.
"""
from __future__ import annotations

import argparse
import collections
import csv
import os
import pathlib
import re
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LATEX = ROOT / "analysis_out" / "paper" / "latex"
#: The measurement campaign, the one tree the tables are built from (HAUSP_CAMPAIGN_RESULTS points
#: both this file and common.py at a stand-in). Kept as lists: the layering below still walks them.
_CAMPAIGN = os.environ.get("HAUSP_CAMPAIGN_RESULTS")
_GEN2 = os.environ.get("HAUSP_GEN2_RESULTS") or (None if _CAMPAIGN else str(ROOT / "results-gen2"))
TREES = [pathlib.Path(_CAMPAIGN).name if _CAMPAIGN else "results"] + ([pathlib.Path(_GEN2).name] if _GEN2 else [])
MEM_TREES = [t + "/mem" for t in TREES]
#: Generation 2 (2026-10-16), the same rule common.py applies, written again here so that a fault in
#: one does not move the tables and this check together: once the generation-2 tree holds a result
#: file outside its calibration block, a generation-1 row is read only if its arm is a baseline that
#: the generation-2 file of the same experiment does not carry.
BASELINE_ARMS = {"EHAUSM-R", "EHAUSM-I", "Pre-HAUSPM"}


def _tree_path(tree: str) -> pathlib.Path:
    if _GEN2 and tree.split("/")[0] == pathlib.Path(_GEN2).name:
        return pathlib.Path(_GEN2).parent / tree
    if _CAMPAIGN and tree.split("/")[0] == pathlib.Path(_CAMPAIGN).name:
        return pathlib.Path(_CAMPAIGN).parent / tree
    return ROOT / tree


def gen2_active() -> bool:
    """Written independently of common.py: generation 2 is active once it holds a CSV at a relative
    path that also names a file of the campaign tree, i.e. a file it replaces. Campaigns that write
    into the generation-2 tree under a directory of their own (maintenance/exp15, ...) replace
    nothing and do not count."""
    if not _GEN2 or not pathlib.Path(_GEN2).is_dir():
        return False
    g, base = pathlib.Path(_GEN2), _tree_path(TREES[0])
    return any((base / f.relative_to(g)).is_file() for f in g.rglob("*.csv"))
DONE = {"SUCCESS", "SUCCESS_MATCH"}
#: Column heading in the .tex -> dataset name in the CSVs.
DS = {"BIBLE": "BIBLE", "BMS1": "BMS1_SPMF", "FIFA": "FIFA", "KOSARAK": "KOSARAK",
      "LEVIATHAN": "LEVIATHAN", "SIGN": "SIGN", "Ta-Feng": "TAFENG", "SYN": "C8T1S5I8N5K"}
# A module-level ORDER of seven database names stood here, defined once and read by
# nothing -- a list that had stopped being maintained while looking authoritative. It
# was already missing the eighth database, so wiring it up would have dropped that
# database from whatever it was wired into, silently. Removed rather than corrected:
# the order this file needs comes from DS, which the checks below already read.


def _ladder_agrees() -> str:
    """TREES above must be the trees common.py reads, in that order.

    Two copies of one ordered list, in two files, is the arrangement that drifts:
    a generation added to one and not the other makes this file verify the tables
    against data the tables were not built from, and nothing says so. They agree
    today; this is what notices when they stop.
    """
    from common import ladder_names, memory_ladder_names
    theirs = ladder_names()
    if theirs != TREES:
        return ("verify_tables: FAIL -- the ladder here and the one common.py merges differ.\n"
                "  here      : %s\n  common.py : %s" % (TREES, theirs))
    # The memory copy had drifted before anyone checked it: it lacked the tenth generation.
    mem = memory_ladder_names()
    if mem != MEM_TREES:
        return ("verify_tables: FAIL -- the memory ladder here and the one load_memory walks differ.\n"
                "  here      : %s\n  common.py : %s" % (MEM_TREES, mem))
    return ""
#: Arm order of the five-arm tables, as the generator writes their columns.
PAPER_UB_CSV = "HAUSP-UB[noEUCS]"
#: Column heading in the .tex -> arm name in the CSVs, for the tables with one column per arm. The
#: arms are read from the heading, never by position: a column dropped from a table would otherwise
#: shift every later cell onto the wrong arm and still be "compared".
HEADER_ARMS = {"APEAU-R": "EHAUSM-R", "APEAU-I": "EHAUSM-I", "Pre-HAUSPM": "Pre-HAUSPM",
               r"HAUSP-UB$^{L1}_{\mathrm{EUCS}}$": "HAUSP-UB-L1", "HAUSP-UB": "HAUSP-UB[noEUCS]"}


def header_arms(fname: str) -> list[str]:
    """The arm of each data column of a wide table, from its heading row."""
    t = (LATEX / fname).read_text(encoding="utf-8")
    rows = [l for l in t[t.find(r"\toprule"):t.find(r"\midrule")].split("\n") if l.strip().startswith("Dataset &")]
    if len(rows) != 1:
        raise SystemExit("%s: expected one heading row starting 'Dataset &', found %d" % (fname, len(rows)))
    names = [c.strip() for c in rows[0].replace(r"\\", "").split("&")][1:]
    unknown = [n for n in names if n not in HEADER_ARMS]
    if unknown:
        raise SystemExit("%s: column heading(s) %s are not in HEADER_ARMS; add them" % (fname, unknown))
    return [HEADER_ARMS[n] for n in names]
TOL = 0.005          # the tables print three significant figures


def _read_raw(tree: str, name: str):
    p = _tree_path(tree) / name
    if not p.exists():
        return []
    with p.open(encoding="utf-8", errors="ignore") as f:
        return list(csv.DictReader([l for l in f if not l.startswith("#")]))


def read(tree: str, name: str):
    """Rows of one file of one tree; a generation-1 file keeps only the rows the rule above lets in."""
    rows = _read_raw(tree, name)
    later = {TREES[0]: TREES[-1], MEM_TREES[0]: MEM_TREES[-1]}.get(tree)
    if len(TREES) > 1 and later and later != tree and gen2_active():
        carried = {r.get("Algorithm", "all") for r in _read_raw(later, name)}
        rows = [r for r in rows if r.get("Algorithm", "all") in BASELINE_ARMS
                and r.get("Algorithm", "all") not in carried]
    return rows


def cells(name: str, nbatch: int, trees=TREES, value="tTotal(ms)", where=None, reduce="sum"):
    """(dataset, arm) -> ('num', mean over complete trials) or ('fail', 'OT@b').

    ``reduce`` is how a trial's batches become one number, and it is not decoration: a
    runtime cell is the sum over the batches, a peak-memory cell is the largest of them.
    Summing a memory series gives a number four to five times too big, and it looks like a
    plausible memory figure.
    """
    out: dict = {}
    for tree in trees:
        rows = [r for r in read(tree, name) if where is None or where(r)]
        if not rows:
            continue
        by = collections.defaultdict(list)
        for r in rows:
            by[(r["Dataset"], r["Algorithm"])].append(r)
        for key, group in by.items():
            trials = collections.defaultdict(list)
            for r in group:
                if r.get("Status") in DONE:
                    trials[r["RunIndex"]].append(r)
            fold = sum if reduce == "sum" else max
            full = [fold(float(x[value]) for x in v) for v in trials.values() if len(v) == nbatch]
            if full:
                out[key] = ("num", statistics.mean(full))
            else:
                bad = sorted((r for r in group if r.get("Status") in ("OT", "OOM")),
                             key=lambda r: (int(r["RunIndex"]), int(r["BatchID"])))
                if bad:
                    out[key] = ("fail", "%s@%s" % (bad[0]["Status"], bad[0]["BatchID"]))
    return out


def body(fname: str) -> list[str]:
    """The data rows: from the rule under the header to the bottom rule. The header rule is a
    full midrule, or a row of partial cmidrules when the header groups its columns."""
    t = (LATEX / fname).read_text(encoding="utf-8")
    end = t.find(r"\bottomrule")
    start = t.find(r"\midrule")
    if start < 0 or start > end:
        start = t.rfind(r"\cmidrule", 0, end)
        start = t.find("\n", start) if start >= 0 else -1
    if start < 0 or end < 0:
        return []
    return t[start:end].split("\n")


def agrees(printed: str, derived, scale: float) -> bool:
    """Compare at the precision the cell was printed with, not at full precision.

    A cell printed as an integer cannot carry more than half a unit, so 44.40 printed as 44
    is right and a fixed relative tolerance calls it wrong. The comparison allows half of the
    last printed digit, plus a small relative slack for the cells printed to three
    significant figures.
    """
    printed = printed.replace(r"\textbf{", "").replace("}", "").replace(r"\,", "").strip()
    if derived[0] == "fail":
        return derived[1] in printed
    m = re.search(r"([0-9]+\.?[0-9]*)", printed)
    if not m:
        return False
    shown = m.group(1)
    want = derived[1] / scale
    decimals = len(shown.split(".")[1]) if "." in shown else 0
    half_digit = 0.5 * 10 ** (-decimals)
    return abs(float(shown) - want) <= half_digit + TOL * abs(want)


#: DS keyed by the same sanitisation the row labels go through, so a display name containing a
#: hyphen ("Ta-Feng") is still found. Without this the row was silently skipped and its cells
#: were never compared -- the check passed while covering one database fewer than the table had.
DS_SANITISED = {re.sub(r"[^A-Za-z0-9]", "", k).upper(): v for k, v in DS.items()}


def row_dataset(line: str):
    first = re.sub(r"[^A-Za-z0-9]", "", line.split("&")[0])
    return DS.get(first) or DS_SANITISED.get(first.upper())


def check_wide(fname, source, nbatch, arms, scale, label, trees=TREES, value="tTotal(ms)",
               where=None, reduce="sum"):
    """A table with one row per dataset and one column per arm (the arms read from its heading)."""
    arms = header_arms(fname)
    derived = cells(source, nbatch, trees=trees, value=value, where=where, reduce=reduce)
    found, bad, unmatched = 0, [], []
    for line in body(fname):
        if "&" not in line:
            continue
        ds = row_dataset(line)
        if ds is None:
            continue
        printed = [c.strip() for c in line.replace(r"\\", "").split("&")][1:]
        for arm, cell in zip(arms, printed):
            d = derived.get((ds, arm))
            if d is None:
                # A printed cell with nothing behind it is not a pass, it is an uncovered cell.
                # Ta-Feng's rows were skipped this way for three attempts, because the tree that
                # holds them was missing from TREES above while the denominator still read 35.
                unmatched.append("%s / %s / %s" % (label, ds, arm))
                continue
            found += 1
            if not agrees(cell, d, scale):
                bad.append("%s / %s / %s: printed %r, derived %s"
                           % (label, ds, arm, cell.strip(), d[1]))
    return found, bad, unmatched


def parse_printed(s: str):
    """(value, half of the last printed digit) for a cell written by human()/fmt_eta().

    ``human`` prints one decimal and a magnitude suffix, so "2.8K" carries 2800 give or take
    50 and comparing it at full precision would call every correct cell wrong.
    """
    s = s.replace(r"\textbf{", "").replace("}", "").replace(r"\,", "").strip()
    m = re.match(r"^([0-9][0-9,]*\.?[0-9]*)\s*([KMB]?)$", s)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    scale = {"": 1.0, "K": 1e3, "M": 1e6, "B": 1e9}[m.group(2)]
    decimals = len(m.group(1).split(".")[1]) if "." in m.group(1) else 0
    return v * scale, 0.5 * 10 ** (-decimals) * scale


def eta_rows(name: str, trees=TREES):
    """(dataset, algorithm, minUtil) -> mean over batches of Cand/HAUSP, from the CSVs.

    The same rule the generators use: a later tree replaces the arms it carries, then the
    lowest RunIndex of each (dataset, arm, threshold) is the trial that is read.
    """
    keep: dict = {}
    for tree in trees:
        rows = [r for r in read(tree, name) if r.get("Status") in DONE]
        if not rows:
            continue
        # Replace the arms this tree carries FOR THE CONDITIONS IT CARRIES, not globally. The
        # Ta-Feng generation holds every arm but one dataset; dropping by arm alone deleted the
        # other databases' rows and took this check from 21 comparable cells down to 3.
        carried = {(r["Dataset"], r["Algorithm"]) for r in rows}
        keep = {k: v for k, v in keep.items() if (k[0], k[1]) not in carried}
        for r in rows:
            k = (r["Dataset"], r["Algorithm"], round(float(r["MinUtil"]), 6), int(r["BatchID"]))
            if k not in keep or int(r["RunIndex"]) < int(keep[k]["RunIndex"]):
                keep[k] = r
    per = collections.defaultdict(list)
    for (ds, algo, mu, _b), r in keep.items():
        h = float(r["HAUSP"])
        if h:
            per[(ds, algo, mu)].append(float(r["Cand"]) / h)
    return {k: statistics.mean(v) for k, v in per.items() if v}


def check_eta_tables(problems: list):
    """Recompute the two eta tables cell by cell; return (report lines, cells compared)."""
    covered, compared = [], 0

    if (LATEX / "tab_exp1_eta_avg.tex").exists():
        eta = eta_rows("exp1/experiment1_tightness.csv")
        # one threshold per dataset in this experiment; collapse the key
        flat = {}
        for (ds, algo, _mu), v in eta.items():
            flat[(ds, algo)] = v
        arms = ["EHAUSM-I", "EHAUSM-R", PAPER_UB_CSV]
        n = 0
        for line in body("tab_exp1_eta_avg.tex"):
            ds = row_dataset(line) if "&" in line else None
            if ds is None:
                continue
            printed = [c.strip() for c in line.replace(r"\\", "").split("&")][1:]
            for arm, cell in zip(arms, printed):
                want = flat.get((ds, arm))
                got = parse_printed(cell)
                if want is None or got is None:
                    continue
                n += 1
                if abs(got[0] - want) > got[1] + 0.005 * abs(want):
                    problems.append("Exp 1 eta / %s / %s: printed %r, derived %.4f"
                                    % (ds, arm, cell, want))
        if n == 0:
            problems.append("Exp 1 eta: 0 cells compared -- the parser matched no row, which is the "
                            "check failing rather than the table being empty")
        covered.append("%-22s %3d cells" % ("Exp 1 eta", n)); compared += n

    if (LATEX / "tab_exp8_eta.tex").exists():
        eta = eta_rows("exp8/experiment8_threshold_sensitivity.csv")
        n = 0
        # One row per dataset: thresholds across in three equal groups (minUtil, |HAUSP|, eta),
        # position k of the first group naming the threshold of position k in the third.
        for line in body("tab_exp8_eta.tex"):
            if "&" not in line or "multicolumn" in line:
                continue
            parts = [c.strip() for c in line.replace(r"\\", "").split("&")]
            ds = row_dataset(line)
            if ds is None or (len(parts) - 1) % 3:
                continue
            w = (len(parts) - 1) // 3
            for k in range(w):
                if not parts[1 + k]:
                    continue
                try:
                    mu = round(float(parts[1 + k]) / 100.0, 6)
                except ValueError:
                    continue
                cell = parts[1 + 2 * w + k]
                # The value carries no arm name because every arm agrees here; check that it
                # does, against BOTH arms, so a single value can never stand for one arm only.
                for arm in ("EHAUSM-I", PAPER_UB_CSV):
                    want = eta.get((ds, arm, mu))
                    got = parse_printed(cell)
                    if want is None or got is None:
                        continue
                    n += 1
                    if abs(got[0] - want) > got[1] + 0.005 * abs(want):
                        problems.append("Exp 8 eta / %s / %s%% / %s: printed %r, derived %.4f"
                                        % (ds, parts[1 + k], arm, cell, want))
        if n == 0:
            problems.append("Exp 8 eta: 0 cells compared -- the parser matched no row, which is the "
                            "check failing rather than the table being empty")
        covered.append("%-22s %3d cells" % ("Exp 8 eta", n)); compared += n
    return covered, compared


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()

    drift = _ladder_agrees()
    if drift:
        print(drift)
        return 1

    total, problems, covered, uncovered = 0, [], [], []
    plans = [
        ("tab_exp1_runtime.tex", "exp1/experiment1_tightness.csv", 5, None, 1000.0,
         "Exp 1 runtime (s)", TREES, "tTotal(ms)", None, "sum"),
        ("tab_exp4_memory.tex", "exp4/experiment4_memory_prelarge.csv", 5, None, 1.0,
         "Exp 4 live heap (MB)", MEM_TREES, "MemLive(MB)", None, "max"),
    ]
    for fname, source, nbatch, arms, scale, label, trees, value, where, reduce in plans:
        if not (LATEX / fname).exists():
            problems.append("%s is not generated any more; update this check" % fname)
            continue
        n, bad, un = check_wide(fname, source, nbatch, arms, scale, label, trees, value, where, reduce)
        total += n
        problems += bad
        uncovered += un
        if n == 0:
            problems.append("%s: 0 cells compared -- the plan matched no row, which is the check "
                            "failing rather than the table being empty" % label)
        covered.append("%-22s %3d cells" % (label, n))

    # Experiment 9: the runtime rows of the merged attribution table.
    if (LATEX / "tab_exp9_attribution.tex").exists():
        derived = cells("exp9/experiment9_attribution.csv", 5)
        head = (LATEX / "tab_exp9_attribution.tex").read_text(encoding="utf-8")
        head = head[head.find(r"\toprule"):head.find(r"\midrule")]
        hrow = [l for l in head.split("\n") if "&" in l][0]
        # The first column is the arm; every other heading must be a dataset (a quantity column
        # stood second until 2026-10-16 and would now be reported here as unknown).
        header_order = [DS.get(c.strip()) for c in hrow.replace(r"\\", "").split("&")][1:]
        unknown = [c.strip() for c, m in zip(hrow.replace(r"\\", "").split("&")[1:],
                                             header_order) if m is None]
        if unknown:
            problems.append("tab_exp9_attribution.tex has column heading(s) %s that this check "
                            "cannot map to a dataset; add them to DS" % unknown)
        # Every runtime row by its printed label, the subscripted UB arms included: until
        # 2026-10-16 only the two APEAU rows were mapped and the UB rows were skipped, so the
        # chain and the campaign-12 block went unchecked. Rows below the "separate session" line
        # are campaign 12 and are read from that campaign's own CSV.
        exp9_label = {"APEAU-I": "EHAUSM-I", "APEAU-R": "EHAUSM-R",
                      r"UB$_{\mathrm{layout}}$": "HAUSP-UB[noL2+L3@node+nopool+noEUCS]",
                      r"UB$_{\mathrm{+child}}$": "HAUSP-UB[noL2+nopool+noEUCS]",
                      r"UB$_{\mathrm{+pool}}$": "HAUSP-UB[noL2+noEUCS]",
                      r"UB$_{\mathrm{+L2}}$ (HAUSP-UB)": "HAUSP-UB[noEUCS]"}
        exp12_label = {r"UB$_{\mathrm{+pool}}$": "HAUSP-UB[noL2+noEUCS]",
                       r"UB$_{\mathrm{+L2}}$ (HAUSP-UB)": "HAUSP-UB[noEUCS]",
                       r"UB$_{\mathrm{rebuild}}$": "HAUSP-UB[rebuild+noEUCS]",
                       r"UB$_{\mathrm{eagerC}}$": "HAUSP-UB[eagerC+noEUCS]"}
        derived12 = cells("exp12/experiment12_controls.csv", 5)
        # The quantity of each row is named by the sub-heading row above it. Runtime rows are the
        # ones under a "total time" sub-heading; the campaign-12 block opens with "separate
        # session". A filter on a quantity column went from 16 compared cells to 0 once when the
        # column was renamed, which is why a section that compares nothing is reported below.
        n = n12 = 0
        in12 = False
        section = None
        for line in body("tab_exp9_attribution.tex"):
            if r"\multicolumn" in line:
                low = line.lower()
                if "separate session" in low:
                    in12, section = True, "time"
                elif "total time" in low:
                    section = "time"
                elif "every arm from" not in low:
                    section = "count"
                continue
            if section != "time" or "&" not in line:
                continue
            parts = [c.strip() for c in line.replace(r"\\", "").split("&")]
            labels, source = (exp12_label, derived12) if in12 else (exp9_label, derived)
            arm = labels.get(parts[0])
            if arm is None:
                problems.append("tab_exp9_attribution.tex: runtime row %r maps to no arm%s"
                                % (parts[0], " of campaign 12" if in12 else ""))
                continue
            # Column order comes from the table's own header, not from a list kept here. A list
            # here has to be edited whenever a database is added, and when Ta-Feng was inserted
            # before SYN this loop read Ta-Feng's cells under SYN's name and reported SYN's
            # numbers as wrong -- which is how this was found.
            for ds, cell in zip(header_order, parts[1:]):
                d = source.get((ds, arm))
                if d is None:
                    if cell.strip("- ") != "":
                        problems.append("Exp %s runtime / %s / %s: printed %r, no rows behind it"
                                        % ("12" if in12 else "9", ds, arm, cell))
                    continue
                if in12:
                    n12 += 1
                else:
                    n += 1
                if not agrees(cell, d, 1000.0):
                    problems.append("Exp %s runtime / %s / %s: printed %r, derived %s"
                                    % ("12" if in12 else "9", ds, arm, cell, d[1]))
        total += n + n12
        covered.append("%-22s %3d cells" % ("Exp 9 runtime (s)", n))
        if in12:
            covered.append("%-22s %3d cells" % ("Exp 12 runtime (s)", n12))
            if n12 == 0:
                problems.append("Exp 12 runtime: the table has a campaign-12 block but 0 cells were "
                                "compared")
        if n == 0:
            problems.append("Exp 9 runtime: 0 cells compared. The table has rows and the CSVs "
                            "have data, so this is the check failing to find them, not an empty "
                            "table.")

    eta_lines, eta_cells = check_eta_tables(problems)
    covered += eta_lines
    total += eta_cells
    for line in covered:
        print("  " + line)
    print("verify_tables: compared %d published cells against the CSVs, without common.py" % total)
    if uncovered:
        print("verify_tables: %d printed cell(s) had no row behind them in the trees this check "
              "reads; they were NOT verified:" % len(uncovered))
        for u in uncovered[:12]:
            print("  UNCOVERED  %s" % u)
    if total == 0:
        print("verify_tables: FAIL -- nothing was compared, which is not a pass")
        return 1
    if problems:
        for p in problems:
            print("  MISMATCH  %s" % p)
        print("verify_tables: FAIL -- %d cell(s) disagree" % len(problems))
        return 1
    print("verify_tables: PASS -- every cell compared matches the rows behind it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
