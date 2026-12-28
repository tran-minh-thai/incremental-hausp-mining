#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Purchase lines of the four logs that the inputs of the paper leave out, because their scaled value is not positive.

Reads the source files with the scale and the rounding of analysis/update_profile.py. The check: the SHA-256 of a source file is the
one the inputs were built from (datasets/maint/INPUTS.md), and the kept lines add up to the total utility of those inputs after the
last batch (sum over the exported sequence file). Writes results-invariant/dropped-lines/dropped_lines.json; exit 1 on a disagreement.

Usage: python3 analysis/count_dropped_lines.py NAME=PATH ...      (NAME: TAFENG, REES46_MULTI, REES46_COSMETICS, HM)
       python3 analysis/count_dropped_lines.py --check            the recorded counts against the inputs, without the source files
"""
import hashlib
import json
import re
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
from update_profile import CHUNK, SCALE  # noqa: E402

OUT = ROOT / "results-invariant" / "dropped-lines" / "dropped_lines.json"
NAMES = ("TAFENG", "REES46_MULTI", "REES46_COSMETICS", "HM")
PRICE = {"TAFENG": "SALES_PRICE", "HM": "price"}


def lines(name, path, member):
    """Counts of one source file, or of one file in a zip archive."""
    read = zero = dropped = total = 0
    fh = zipfile.ZipFile(path).open(member) if member else path
    cols = [PRICE[name]] if name in PRICE else ["event_type", "price"]
    for ch in pd.read_csv(fh, dtype=str, usecols=cols, chunksize=CHUNK, encoding="utf-8-sig"):
        if name not in PRICE:
            ch = ch[ch["event_type"] == "purchase"]
        raw = ch[cols[-1]].astype(float)
        util = (raw * SCALE[name]).round().astype(np.int64)
        read += len(ch)
        dropped += int((util <= 0).sum())
        zero += int((raw <= 0).sum())
        total += int(util[util > 0].sum())
    return name, read, dropped, zero, total


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while b := fh.read(1 << 24):
            h.update(b)
    return h.hexdigest()


def exported_total(name):
    """Sum of the utilities in the weekly inputs, or None where they are not present."""
    p = ROOT / "datasets" / "maint" / f"{name}-W8" / "db_seq.txt"
    if not p.exists():
        return None
    with p.open(encoding="utf-8") as fh:
        return sum(int(x) for l in fh for x in re.findall(r"\[(\d+)\]", l))


def main() -> int:
    if sys.argv[1:] == ["--check"]:
        d, problems = json.loads(OUT.read_text(encoding="utf-8")), []
    else:
        paths = dict(a.split("=", 1) for a in sys.argv[1:])
        if sorted(paths) != sorted(NAMES):
            sys.exit(f"count_dropped_lines: give one path for each of {NAMES}")
        jobs = [(n, p, m) for n, p in paths.items()
                for m in ([x for x in sorted(zipfile.ZipFile(p).namelist()) if x.endswith(".csv")] if p.endswith(".zip") else [None])]
        notes = (ROOT / "datasets" / "maint" / "INPUTS.md").read_text(encoding="utf-8")
        with ProcessPoolExecutor(6) as ex:
            parts = [ex.submit(lines, *j) for j in jobs]
            digests = {n: ex.submit(sha256, p) for n, p in paths.items()}
            d, problems = {n: {"purchase_lines": 0, "dropped": 0, "price_not_positive": 0, "kept_utility": 0} for n in NAMES}, []
            for f in parts:
                n, *v = f.result()
                for k, x in zip(d[n], v):
                    d[n][k] += x
            for n, f in digests.items():
                d[n]["source_file"], d[n]["source_sha256"] = Path(paths[n]).name, f.result()
                if d[n]["source_sha256"] not in notes:
                    problems.append(f"{n}: the inputs were built from another file")
    compared = 0
    with ProcessPoolExecutor(4) as ex:
        for n, t in zip(NAMES, ex.map(exported_total, NAMES)):
            compared += t is not None
            if t is not None and t != d[n]["kept_utility"]:
                problems.append(f"{n}: the kept lines add up to {d[n]['kept_utility']}, the inputs to {t}")
            print(f"{n}: {d[n]['dropped']} of {d[n]['purchase_lines']} purchase lines dropped "
                  f"({100 * d[n]['dropped'] / d[n]['purchase_lines']:.4f}%), {d[n]['price_not_positive']} with a price that is not positive")
    for p in problems:
        print("count_dropped_lines: " + p)
    ok = not problems and compared
    print(f"count_dropped_lines: {compared} totals compared with the inputs, {len(problems)} problems; {'PASS' if ok else 'FAIL'}")
    if ok and sys.argv[1:] != ["--check"]:
        OUT.write_bytes((json.dumps(d, indent=1) + "\n").encode("utf-8"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
