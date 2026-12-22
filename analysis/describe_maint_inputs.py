#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Describe the batch inputs of the paper on the mixed update model, measured from the built data (datasets/maint/INPUTS.md).

For each dataset of the paper it reads the rows the inputs were exported from (<NAME>_rows.npz, written by
analysis/build_raw_sequences.py) and the build manifest beside them, and writes:
  * the source file and its SHA-256, the columns used for customer, basket, item and utility, and the integer scale;
  * the first and last day, and for each schedule the day ranges of the base database and of every batch, computed
    with the schedule function the export uses (analysis/update_profile.py);
  * the lines per batch, counted here as distinct (batch, customer) pairs and compared with datasets/maint/<cell>/sizes.txt
    (the run stops on a difference);
  * the SHA-256 of every input file of the cell (from datasets/maint/MANIFEST.sha256) and the threshold strings measured on
    the cell (every "DATASET/SCHEDULE/minUtil" key of results-gen2/paper-v2/numbers.json), as the runners received them.

The reader descriptions below are checked against the source of each reader: every column they name must occur in it.

    python3 analysis/describe_maint_inputs.py --raw TAFENG=~/data-local/prepared-raw ... [--check]

--raw NAME=DIR, where DIR/NAME/NAME_rows.npz exists. --check compares with the committed INPUTS.md instead of writing it.
"""
import argparse
import hashlib
import inspect
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
import update_profile as up  # noqa: E402
import export_maintenance_inputs as emi  # noqa: E402

OUT = ROOT / "datasets" / "maint" / "INPUTS.md"
DATASETS = ["TAFENG", "REES46_MULTI", "REES46_COSMETICS", "HM", "ONLINE_RETAIL_II", "DUNNHUMBY"]
#: name in the paper, columns used (customer, basket, item, utility), and how a day number reads as a date
READER = {
    "TAFENG": ("Ta-Feng", "CUSTOMER_ID", "CUSTOMER_ID and TRANSACTION_DT", "PRODUCT_ID", "SALES_PRICE", "ordinal"),
    "REES46_MULTI": ("REES46 multi-category", "user_id", "user_id and user_session (purchase events only)",
                     "product_id", "price", "ordinal"),
    "REES46_COSMETICS": ("REES46 cosmetics", "user_id", "user_id and user_session (purchase events only)",
                         "product_id", "price", "ordinal"),
    "HM": ("H&M", "customer_id", "customer_id and t_dat", "article_id", "price", "ordinal"),
    "ONLINE_RETAIL_II": ("Online Retail II", "Customer ID", "Invoice", "StockCode", "Quantity times Price", "excel"),
    "DUNNHUMBY": ("Dunnhumby", "household_key", "BASKET_ID", "PRODUCT_ID", "SALES_VALUE", "index"),
}


def day_text(d: int, kind: str) -> str:
    if kind == "ordinal":
        return date.fromordinal(d).isoformat()
    if kind == "excel":
        return (date(1899, 12, 30) + timedelta(days=d)).isoformat()
    return f"day {d}"


def check_readers() -> int:
    n = 0
    for name, (_, cust, basket, item, util, _) in READER.items():
        src = inspect.getsource(up.READERS[name])
        for text in (cust, basket, item, util):
            for col in re.split(r" and | times ", re.sub(r"\s*\(.*\)", "", text)):
                n += 1
                if f'"{col}"' not in src:
                    raise SystemExit(f"reader of {name} does not use the column {col!r} the description names")
    return n


def thresholds() -> dict:
    s = (ROOT / "results-gen2" / "paper-v2" / "numbers.json").read_text(encoding="utf-8")
    out = {}
    for ds, sched, xi in re.findall(r'"([A-Z0-9_]+)/(L5|W8|ALL)/([0-9.Ee+-]+)', s):
        out.setdefault((ds, sched), set()).add(xi)
    return out


def manifest() -> dict:
    m = {}
    for line in (ROOT / "datasets" / "maint" / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            h, f = line.split(None, 1)
            m[f.strip()] = h
    return m


def describe(name: str, raw: Path, xis: dict, man: dict) -> list:
    paper, cust, basket, item, util, kind = READER[name]
    meta = json.loads((raw / name / f"{name}_manifest.json").read_text(encoding="utf-8"))
    cols = emi.load(raw, name, 1.0)
    h = hashlib.sha256()
    with open(raw / name / f"{name}_rows.npz", "rb") as fh:
        for blk in iter(lambda: fh.read(1 << 24), b""):
            h.update(blk)
    if h.hexdigest() != meta["outputs"][f"{name}_rows.npz"]:
        raise SystemExit(f"{name}: rows.npz differs from its build manifest")
    lines = [f"### {paper} (`{name}`)", "",
             f"- Source file `{meta['source_file']}`, SHA-256 `{meta['source_sha256']}`.",
             f"- Customer: `{cust}`; basket: {basket}; item: `{item}`; utility of a line: {util} times "
             f"{meta['scale']}, rounded to an integer; lines of the same item in a basket are summed.",
             f"- {len(cols['day'])} rows; days {day_text(int(cols['day'].min()), kind)} to "
             f"{day_text(int(cols['day'].max()), kind)}.", ""]
    checked = 0
    for sched in ("L5", "W8"):
        cell = f"{name}-{sched}"
        bounds = emi.bounds_of(cols, sched)
        b = emi.batch_index(cols["day"], bounds)
        pairs = np.unique(np.stack([b, cols["cust"]]), axis=1)
        counted = np.bincount(pairs[0], minlength=len(bounds)).tolist()
        sizes = [int(x) for x in (ROOT / "datasets" / "maint" / cell / "sizes.txt").read_text().strip().split(",")]
        if counted != sizes:
            raise SystemExit(f"{cell}: lines per batch counted here {counted} differ from sizes.txt {sizes}")
        checked += 1
        label = {"L5": "half", "W8": "weekly"}[sched]
        lines.append(f"Schedule {label} (`{sched}`): base database before {day_text(bounds[0][1], kind)}, "
                     f"{sizes[0]} lines.")
        lines.append("")
        lines.append("| batch | first day | last day | lines |")
        lines.append("|---|---|---|---|")
        for i, (s, e) in enumerate(bounds[1:], start=1):
            lines.append(f"| {i} | {day_text(s, kind)} | {day_text(e - 1, kind)} | {sizes[i]} |")
        lines.append("")
        files = sorted(f for f in man if f.startswith(cell + "/"))
        lines.append("Input files: " + "; ".join(f"`{f}` `{man[f]}`" for f in files) + ".")
        x = sorted(xis.get((name, sched), set()) | xis.get((name, "ALL"), set()), key=float, reverse=True)
        lines.append("")
        lines.append("Thresholds (minUtil) measured: " + (", ".join(f"`{v}`" for v in x) if x else "none (maintenance only)") + ".")
        lines.append("")
    return lines, checked


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", nargs="+", required=True, help="NAME=DIR, DIR/NAME/NAME_rows.npz")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    raw = {}
    for spec in a.raw:
        k, v = spec.split("=", 1)
        raw[k] = Path(v).expanduser()
    missing = [d for d in DATASETS if d not in raw]
    if missing:
        raise SystemExit(f"--raw missing for {missing}")
    cols_checked = check_readers()
    xis, man = thresholds(), manifest()
    text = ["# Batch inputs of the paper on the mixed update model",
            "",
            "Generated by `analysis/describe_maint_inputs.py` from the rows the inputs were exported from; do not edit.",
            "A line is one customer's baskets within one batch; a line whose customer is already stored appends to that",
            "customer's sequence. Days are calendar dates, except Dunnhumby, whose files number the days of the study.",
            ""]
    cells = 0
    for d in DATASETS:
        part, n = describe(d, raw[d], xis, man)
        text += part
        cells += n
    body = "\n".join(text).rstrip() + "\n"
    print(f"{len(DATASETS)} datasets, {cells} cells: lines per batch counted and equal to sizes.txt; "
          f"{cols_checked} reader columns found in the reader source")
    if a.check:
        same = OUT.exists() and OUT.read_text(encoding="utf-8") == body
        print("INPUTS.md", "matches" if same else "DIFFERS")
        return 0 if same else 1
    OUT.write_text(body, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
