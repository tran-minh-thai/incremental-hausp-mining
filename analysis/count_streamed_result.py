#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Result of the four arms of experiment 17 on the added cell, pattern by pattern (class StreamedResult); no times.

After its second day this cell has 73 million patterns, too many to hold as strings, so every pattern is hashed as it is found.
Outputs: results-invariant/streamed-result/<CELL>_<minUtil>_<arm>.tsv; the first line names the commit and the JAR.
--check compares, without running an arm: every batch present; the number of patterns, the sum of the hashes of the lines
"pattern TAB utility", the lengths and the changes of the result equal over the four arms; the first and the last batch
with as many patterns as the weekly schedule, which reaches the same data; exit 1 otherwise, or if a changed value goes unseen.

--owners counts, after the batches OWNED, the patterns found in the history of one customer only and the customer that holds most of
them (class ResultChange), into <CELL>_<minUtil>_owners.tsv. The comparison also reads that file: numbers of patterns against the arms,
and the load against results-invariant/result-change of the weekly schedule, which starts from the same data.

Usage: python3 analysis/count_streamed_result.py [--jobs 2] [--heap 9g] [--owners] [--check]
"""
import argparse
import csv
import hashlib
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
import analyze_added_cells as added  # noqa: E402
import count_result_change as change  # noqa: E402

OUT = ROOT / "results-invariant" / "streamed-result"
ARMS = (added.UHPAUSM, added.BT, added.EHAUSM, added.FORWARD)
SAME = ("patterns", "entering", "leaving", "absent_from_base", "sum", "lengths")
CELL, XI = added.DAILY
OWNERS = OUT / f"{CELL}_{XI}_owners.tsv"
OWNED = (0, 1)                      # the load, and the first day, after which the result is largest


def owners():
    """{batch: row} of the file of --owners."""
    if not OWNERS.exists():
        return {}
    return {int(r["batch"]): r for r in csv.DictReader((x for x in OWNERS.read_text(encoding="utf-8").splitlines() if x[0] != "#"), delimiter="\t")}


def owner_problems(rows, ref):
    _, facts = change.load("REES46_MULTI-W8", XI)
    if set(rows) != set(OWNED) or max(range(len(ref)), key=lambda b: int(ref[b]["patterns"])) != OWNED[1]:
        return ["patterns of one customer: not counted for the load and the batch with the largest result"], 0
    want = [(rows[b]["patterns"], ref[b]["patterns"]) for b in OWNED] + [
        (rows[0][c], facts[f"base_{c}"]) for c in ("one_customer", "top_customer", "top_customer_patterns")]
    return [f"patterns of one customer: {x}, recorded {y}" for x, y in want if x != y], len(want)


def problems(tables, weekly):
    bad, seen, ref = [], 0, tables[added.EHAUSM]
    for arm, t in tables.items():
        if len(t) != added.abu.res.batches(CELL):
            bad.append(f"{arm}: {len(t)} batches")
            continue
        for r, q in zip(t, ref):
            for c in SAME:
                seen += 1
                if r[c] != q[c]:
                    bad.append(f"{arm} batch {r['batch']} {c}: {r[c][:40]}, EHAUSM {q[c][:40]}")
        for b in (0, -1):
            seen += 1
            if t[b]["patterns"] != weekly[b]["patterns"]:
                bad.append(f"{arm} batch {t[b]['batch']}: {t[b]['patterns']} patterns, weekly schedule {weekly[b]['patterns']}")
    return bad, seen


def compare():
    tables = {m: added.streamed(m) for m in ARMS}
    weekly = added.abu.res.rows("REES46_MULTI-W8", XI, added.EHAUSM)
    bad, seen = problems(tables, weekly)
    if not bad:
        for c in SAME:
            t = {m: [dict(r) for r in v] for m, v in tables.items()}
            t[added.BT][7][c] = "0" + t[added.BT][7][c]
            if not problems(t, weekly)[0]:
                bad.append(f"a wrong value in {c} goes unseen")
        o, n = owner_problems(owners(), tables[added.EHAUSM])
        bad, seen = bad + o, seen + n
        if not o and not owner_problems({**owners(), 0: {**owners()[0], "top_customer_patterns": "1"}}, tables[added.EHAUSM])[0]:
            bad.append("a wrong number of patterns of one customer goes unseen")
    for b in bad[:20]:
        print("count_streamed_result: " + b)
    print(f"count_streamed_result: {len(tables)} arms, {seen} values compared, {len(bad)} problems; {'PASS' if seen and not bad else 'FAIL'}")
    return 0 if seen and not bad else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--heap", default="9g")
    ap.add_argument("--owners", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        return compare()
    git = lambda *x: subprocess.run(["git", *x], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    if git("status", "--porcelain", "--", "src"):
        print("count_streamed_result: src/ has uncommitted changes; the commit written into the files would not describe the code")
        return 1
    jar, = (ROOT / "build").glob("incremental-hausp-mining-*.jar")
    head = f"# commit {git('rev-parse', 'HEAD')}, jar sha256 {hashlib.sha256(jar.read_bytes()).hexdigest()[:16]}, size limit 10"
    OUT.mkdir(parents=True, exist_ok=True)

    if a.owners:
        def count(b):
            return subprocess.run(["java", f"-Xmx{a.heap}", "-cp", str(jar), "ResultChange", f"datasets/maint/{CELL}", XI, "--owners", str(b)], cwd=ROOT,
                                  capture_output=True, text=True, check=True).stdout
        with ThreadPoolExecutor(a.jobs) as ex:
            body = "".join(ex.map(count, OWNED))
        OWNERS.write_bytes(f"{head.split(', size')[0]}\nbatch\tpatterns\tone_customer\ttop_customer\ttop_customer_patterns\n{body}".encode("utf-8"))
        return compare()

    def run(arm):
        p = subprocess.run(["java", f"-Xmx{a.heap}", "-cp", str(jar), "StreamedResult", f"datasets/maint/{CELL}", XI, "10", arm], cwd=ROOT,
                           capture_output=True, text=True)
        if p.returncode == 0:
            (OUT / f"{CELL}_{XI}_{arm.replace('[', '_').replace(']', '')}.tsv").write_bytes(f"{head}\n{p.stdout}".encode("utf-8"))
        print(f"{arm} exit {p.returncode} {p.stderr.strip()[-200:]}", flush=True)
    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(run, [m for m in ARMS if len(added.streamed(m)) != added.abu.res.batches(CELL)]))
    return compare()


if __name__ == "__main__":
    sys.exit(main())
