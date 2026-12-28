#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Rebuild every analysis behind the paper on IncHAUSP-BT, then the numbers export.

Runs, in order, the analyses of results-gen2/ and the export, with the exact inputs each one reads (the analyses do not
record their inputs, so this file is where they are written down). Every output is deterministic: the bootstrap intervals
use a fixed seed (analysis/common.py). --earlier does the same for the earlier algorithm, IncHAUSP-PU.

  python3 analysis/rebuild_paper_numbers.py            # rewrite the outputs in place
  python3 analysis/rebuild_paper_numbers.py --check    # rebuild, compare byte for byte with the committed outputs, restore them; exit 1 on a difference

Outputs: results-gen2/{batch-update,added-cells,added-cells/live-mem,threads,threads-lowest,remine,remine/live-mem,static-miners}/analysis.{json,md} and results-gen2/paper-bt/{numbers,dataset_profiles}.json;
with --earlier, results-gen2/<campaign>/exp1*/analysis.{json,md} and results-gen2/paper-v2/{numbers,dataset_profiles}.json.
The export measures the dataset table from the batch inputs under datasets/maint/ (built by
analysis/export_maintenance_inputs.py, checked against datasets/maint/MANIFEST.sha256). The inputs are not
redistributed: where they are absent, the export reads the committed profile measured from the same inputs and says how
many cells were not re-measured. The analyses compare commits, so the full git history is needed (no shallow clone).
"""
import argparse
import filecmp
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
G = "results-gen2"
E16 = "exp16/experiment16_end_to_end.csv"
E15 = "exp15/experiment15_maintenance.csv"
STEPS_BT = [["analysis/analyze_batch_update.py"], ["analysis/analyze_added_cells.py"], ["analysis/analyze_live_heap.py"], ["analysis/analyze_threads.py"],
            ["analysis/analyze_threads.py", "--dir", "results-gen2/threads-lowest"], ["analysis/analyze_remine.py"], ["analysis/export_paper_bt.py"]]
OUTPUTS_BT = [f"{G}/{c}/analysis.{x}" for c in ("batch-update", "added-cells", "added-cells/live-mem", "threads", "threads-lowest", "remine", "remine/live-mem") for x in ("json", "md")] + [
    f"{G}/paper-bt/numbers.json", f"{G}/paper-bt/dataset_profiles.json"]
if (ROOT / G / "static-miners" / "analysis.json").exists():         # measured after the others
    STEPS_BT.insert(1, ["analysis/analyze_static_miners.py"])
    OUTPUTS_BT += [f"{G}/static-miners/analysis.{x}" for x in ("json", "md")]
STEPS = [
    ["analysis/analyze_end_to_end.py", "--csv", f"{G}/end-to-end/{E16}", f"{G}/end-to-end-ties/{E16}"],
    ["analysis/analyze_end_to_end.py", "--csv", f"{G}/end-to-end-dear/{E16}"],
    ["analysis/analyze_backward_paired.py"],
    ["analysis/analyze_backward.py", "--backward", f"{G}/end-to-end-backward-least-node/{E16}",
     "--arm", "Backward-global[least]", "--pair-arm", "Backward-global"],
    ["analysis/analyze_maintenance.py", "--csv", f"{G}/maintenance-v2/{E15}", f"{G}/maintenance-v2-ties/{E15}"],
    ["analysis/analyze_maintenance.py", "--csv", f"{G}/maintenance-v2-cosmetics/{E15}",
     f"{G}/maintenance-v2-cosmetics/ties/{E15}", "--later-files-cells"],
    ["analysis/export_paper_v2.py"],
]
OUTPUTS = [f"{G}/{c}/{e}/analysis.{x}" for c, e in (("end-to-end", "exp16"), ("end-to-end-dear", "exp16"),
                                                     ("end-to-end-backward-paired", "exp16"),
                                                     ("end-to-end-backward-least-node", "exp16"),
                                                     ("maintenance-v2", "exp15"), ("maintenance-v2-cosmetics", "exp15"))
           for x in ("json", "md")] + [f"{G}/paper-v2/numbers.json", f"{G}/paper-v2/dataset_profiles.json"]


def run(root: Path, steps: list) -> None:
    for step in steps:
        print("+ python3", " ".join(step), flush=True)
        r = subprocess.run([sys.executable, *step], cwd=root)
        if r.returncode:
            raise SystemExit(f"step failed ({r.returncode}): {' '.join(step)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="rebuild, compare with the committed outputs, restore them")
    ap.add_argument("--earlier", action="store_true", help="the analyses of the earlier algorithm, IncHAUSP-PU")
    a = ap.parse_args()
    steps, outputs = (STEPS, OUTPUTS) if a.earlier else (STEPS_BT, OUTPUTS_BT)
    if not a.check:
        run(ROOT, steps)
        return 0
    # the analyses read the git history, so the rebuild runs in place: the committed outputs are kept aside, rebuilt,
    # compared byte for byte, and put back whatever the result
    with tempfile.TemporaryDirectory() as t:
        keep = Path(t)
        for i, o in enumerate(outputs):
            shutil.copy2(ROOT / o, keep / str(i))
        try:
            run(ROOT, steps)
            bad = [o for i, o in enumerate(outputs) if not filecmp.cmp(keep / str(i), ROOT / o, shallow=False)]
        finally:
            for i, o in enumerate(outputs):
                shutil.copy2(keep / str(i), ROOT / o)
    print(f"compared {len(outputs)} outputs; differing: {len(bad)}")
    for o in bad:
        print("DIFFERS", o)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
