#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Count, on every cell of experiment 17, how the result changes from batch to batch (class ResultChange).

The counts do not depend on the machine and no time is recorded. Outputs, under results-invariant/result-change/:
  <CELL>_<minUtil>.tsv   a row per batch; the first line names the commit and the JAR, the lines "# name value" at the end hold
                         the patterns of one customer, the largest item occurrence and the example of an entering pattern
  example.json           the items of the example on H&M in the words of the source (--names)

The example is chosen by a rule that was fixed before any result was seen: H&M, middle threshold, weekly batches; among the
patterns present after batch 8 and not after batch 7, with at least two baskets and at least two customers, the one with
the largest average utility, printed as product_type_name.

--check compares, without running an arm, and exits 1 on any problem:
  * the digest of every batch with the one EHAUSM gave (results-probe/inchausp-bt-results), and the number of patterns
    with the timed runs (results-gen2/batch-update);
  * |R_t| = |R_(t-1)| - leaving + entering;
  * the base result, the final result and what is derived from them, between the two schedules of a dataset.
--recount CELL MINUTIL counts the rows and the patterns of one customer again, in Python, from the list of patterns and the batch files.

Usage: python3 analysis/count_result_change.py [--jobs 3] [--heap 8g] [--only NAME-SCHEDULE ...] [--check]
       python3 analysis/count_result_change.py --recount TAFENG-W8 0.0014865088937534012 ...
       python3 analysis/count_result_change.py --names TRANSACTIONS.csv ARTICLES.csv
"""
import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
import run_batch_update_results as res  # noqa: E402

OUT = ROOT / "results-invariant" / "result-change"
TIMED = ROOT / "results-gen2" / "batch-update" / "exp17" / "experiment17_batch_update.csv"
EXAMPLE = ("HM-W8", "9.702014156824094E-5")
HM_SCALE = 10 ** 6


def path(cell, xi):
    return OUT / f"{cell}_{xi}.tsv"


def load(cell, xi):
    """(rows, {name: value}) of a cell; ([], {}) when it was not run."""
    p = path(cell, xi)
    return parse(p.read_text(encoding="utf-8")) if p.exists() else ([], {})


def parse(text):
    lines = text.splitlines()
    rows = list(csv.DictReader((x for x in lines if not x.startswith("#")), delimiter="\t"))
    return rows, dict(x[2:].split(" ", 1) for x in lines[1:] if x.startswith("# "))


def problems(cells, reference, timed):
    """(list of problems, values compared). cells: {(cell, xi): (rows, facts)}; reference, timed: {(cell, xi, batch): value}."""
    bad, seen = [], 0
    for (cell, xi), (rows, facts) in cells.items():
        name = f"{cell} {xi}"
        if len(rows) != res.batches(cell) or "final_one_customer" not in facts:
            bad.append(f"{name}: {len(rows)} of {res.batches(cell)} batches")
            continue
        for r, before in zip(rows, [None] + rows[:-1]):
            k = (cell, xi, r["batch"])
            for what, got, want in (("digest", r["digest"], reference.get(k)), ("patterns", r["patterns"], timed.get(k))):
                seen += 1
                if got != want:
                    bad.append(f"{name} batch {r['batch']} {what}: {got}, recorded {want}")
            if before:
                seen += 1
                if int(r["patterns"]) != int(before["patterns"]) - int(r["leaving"]) + int(r["entering"]):
                    bad.append(f"{name} batch {r['batch']}: entering and leaving do not add up")
        other = cells.get((cell.replace("-D56", "-W8"), xi))
        if cell.endswith("-D56") and other and other[0]:
            for what, a, b in [("base digest", rows[0]["digest"], other[0][0]["digest"]), ("final digest", rows[-1]["digest"], other[0][-1]["digest"]),
                               ("absent_from_base", rows[-1]["absent_from_base"], other[0][-1]["absent_from_base"])] + [
                    (n, facts[n], other[1][n]) for n in facts if n.startswith(("base_", "final_", "total_", "top_occurrence_"))
                    and n != "top_occurrence_batch"]:
                seen += 1
                if a != b:
                    bad.append(f"{name} {what}: {a} by day, {b} by week")
    return bad, seen


def compare():
    cells = {c: load(*c) for c in res.CELLS}
    reference = {(c, x, r["batch"]): r["digest"] for c, x in res.CELLS for r in res.rows(c, x, res.ARMS[2])}
    timed = {}
    for r in csv.DictReader(x for x in TIMED.read_text(encoding="utf-8").splitlines() if not x.startswith("#")):
        if r["dataset"] != "dataset" and r["arm"] == res.ARMS[0] and r["rep"] == "1":
            for c, x in res.CELLS:
                if c == f"{r['dataset']}-{r['schedule']}" and float(x) == float(r["xi"]):
                    timed[(c, x, r["batch"])] = r["patterns"]
    bad, seen = problems(cells, reference, timed)
    for b in bad[:20]:
        print("count_result_change: " + b)
    # the comparison must see a wrong value in each column it reads
    missed = []
    for col in ("digest", "patterns", "entering", "leaving"):
        c = ("TAFENG-W8", res.XI["TAFENG"][2])
        rows = [dict(r) for r in cells[c][0]]
        if rows:
            rows[3][col] = "0" if rows[3][col] != "0" else "1"
            if len(problems({**cells, c: (rows, cells[c][1])}, reference, timed)[0]) <= len(bad):
                missed.append(col)
    if missed:
        print(f"count_result_change: a wrong value in {missed} goes unseen")
    ok = seen and not bad and not missed
    print(f"count_result_change: {len(cells)} cells, {seen} values compared, {len(bad)} problems; {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def java(jar, heap, cell, xi, dump=None):
    return subprocess.run(["java", f"-Xmx{heap}", "-cp", str(jar), "ResultChange", f"datasets/maint/{cell}", xi, "10"] + ([dump] if dump else []),
                          cwd=ROOT, capture_output=True, text=True)


# ------------------------------------------------------------------ the recount
def recount(jar, heap, cell, xi):
    """Sets of patterns, membership by regular expression over the text of a history: nothing shared with the Java class."""
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "patterns.txt"
        p = java(jar, heap, cell, xi, str(f))
        if p.returncode:
            print(p.stderr[-300:])
            return 1
        r = defaultdict(set)
        for x in f.read_text().splitlines():
            b, pat = x.split("\t")
            r[int(b)].add(pat)
    d = ROOT / "datasets" / "maint" / cell
    keys, history = d.joinpath("keys.txt").read_text().split(), defaultdict(str)
    with d.joinpath("db_seq.txt").open() as fh:
        for k, line in zip(keys, fh):
            for basket in re.sub(r"\[\d+\]", "", line).split("-2")[0].split("-1"):
                if basket.strip():
                    history[k] += " " + " ".join(basket.split()) + " /"
    n = res.batches(cell)
    rows = [{"batch": str(b), "patterns": str(len(r[b])), "entering": str(len(r[b] - r[b - 1]) if b else 0),
             "leaving": str(len(r[b - 1] - r[b]) if b else 0), "absent_from_base": str(len(r[b] - r[0]))} for b in range(n)]
    holders = defaultdict(set)
    for k, h in history.items():
        for i in set(h.replace("/", " ").split()):
            holders[i].add(k)
    sole = Counter()
    for pat in r[n - 1]:
        sets = [s.split(",") for s in pat[2:-2].split(")(")]
        rx = re.compile(r"/.*?".join("(?: [^/]*?)?".join(f" {i}(?= )" for i in s) + "[^/]*" for s in sets))
        who = [k for k in set.intersection(*(holders[i] for s in sets for i in s)) if rx.search(history[k])]
        if len(who) == 1:
            sole[who[0]] += 1
    top = sole.most_common(1)[0] if sole else ("none", 0)
    got, facts = load(cell, xi)
    bad = [(a, b) for a, b in zip(rows, got) if any(a[c] != b[c] for c in a)]
    pairs = [("final_one_customer", sum(sole.values())), ("final_top_customer", top[0]), ("final_top_customer_patterns", top[1])]
    bad += [(n, v, facts.get(n)) for n, v in pairs if str(v) != facts.get(n)]
    ok = len(got) == n and not bad
    print(f"count_result_change: recount of {cell} {xi}: {n} batches, {len(r[n - 1])} final patterns, {pairs}; {'PASS' if ok else f'FAIL {bad[:3]}'}")
    return 0 if ok else 1


# ------------------------------------------------------------------ the words of the example
def names(transactions, articles):
    """Items are numbered in order of first appearance among the lines of positive utility (analysis/update_profile.py)."""
    import pandas as pd
    _, facts = load(*EXAMPLE)
    if facts["example_pattern"] == "none":
        print("count_result_change: no pattern satisfies the rule")
        return 1
    code, total = {}, Counter()
    for ch in pd.read_csv(transactions, usecols=["article_id", "price"], dtype=str, chunksize=2_000_000):
        u = (ch["price"].astype(float) * HM_SCALE).round().astype("int64")
        ch = ch.assign(u=u)[u > 0]
        for a in ch["article_id"].drop_duplicates():
            code.setdefault(a, len(code) + 1)
        for a, v in ch.groupby("article_id")["u"].sum().items():
            total[a] += int(v)
    baskets = [[int(i) for i in s.split(",")] for s in facts["example_pattern"][2:-2].split(")(")]
    back = {c: a for a, c in code.items()}
    want = {i for s in baskets for i in s}
    # the numbering is right when the items have, in the batch files, the utility the source gives them
    have = Counter()
    rx = re.compile(r"(?<!\d)(%s)\[(\d+)\]" % "|".join(map(str, sorted(want))))
    with (ROOT / "datasets" / "maint" / EXAMPLE[0] / "db_seq.txt").open() as fh:
        for line in fh:
            for i, u in rx.findall(line):
                have[int(i)] += int(u)
    wrong = [i for i in want if have[i] != total[back[i]]]
    if wrong:
        print(f"count_result_change: the utilities of items {wrong} differ from the source")
        return 1
    art = pd.read_csv(articles, dtype=str).set_index("article_id")
    out = {"cell": EXAMPLE[0], "minUtil": EXAMPLE[1], "pattern": facts["example_pattern"], "eligible": int(facts["example_eligible"]),
           "ratio": float(facts["example_ratio"]), "customers": int(facts["example_customers"]), "items_checked": len(want),
           "baskets": [[{"item": i, "article_id": back[i], "product_type_name": art.loc[back[i], "product_type_name"],
                         "prod_name": art.loc[back[i], "prod_name"]} for i in s] for s in baskets]}
    (OUT / "example.json").write_bytes((json.dumps(out, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    print(json.dumps(out, ensure_ascii=False))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--heap", default="8g")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--recount", nargs="*")
    ap.add_argument("--names", nargs=2)
    a = ap.parse_args()
    if a.check:
        return compare()
    if a.names:
        return names(*a.names)
    git = lambda *x: subprocess.run(["git", *x], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    if git("status", "--porcelain", "--", "src"):
        print("count_result_change: src/ has uncommitted changes; the commit written into the files would not describe the code")
        return 1
    jar, = (ROOT / "build").glob("incremental-hausp-mining-*.jar")
    if a.recount:
        return max(recount(jar, a.heap, *c) for c in zip(a.recount[::2], a.recount[1::2]))
    head = f"# commit {git('rev-parse', 'HEAD')}, jar sha256 {hashlib.sha256(jar.read_bytes()).hexdigest()[:16]}, size limit 10"
    OUT.mkdir(parents=True, exist_ok=True)

    def run(t):
        p = java(jar, a.heap, *t)
        if p.returncode == 0:
            body = [x for x in p.stdout.splitlines() if not x.startswith("S\t")] + ["# " + " ".join(x.split("\t")[1:]) for x in p.stdout.splitlines() if x.startswith("S\t")]
            path(*t).write_bytes("\n".join([head, *body, ""]).encode("utf-8"))
        print(f"{t[0]} {t[1]} exit {p.returncode} {p.stderr.strip()[-200:]}", flush=True)
    todo = [t for t in res.CELLS if (not a.only or t[0] in a.only) and len(load(*t)[0]) != res.batches(t[0])]
    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(run, todo))
    return compare()


if __name__ == "__main__":
    sys.exit(main())
