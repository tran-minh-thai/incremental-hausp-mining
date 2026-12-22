#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the proposed arm on the paper's running example and compare its output with datasets/example-mixed/expected.txt.

The example has a base database of four sequences and one batch that appends two itemsets to sequence 4 and adds
sequence 5. ExactnessProbe mines it batch by batch with the proposed arm (HAUSP-UB[prefix+noEUCS]) at minUtil 0.2,
checks every batch against re-mining the accumulated database, and prints the patterns of every batch.

    mvn -q -DskipTests package
    python3 analysis/run_small_example.py              # exit 1 on any difference
    python3 analysis/run_small_example.py --self-test  # a changed expected line must be reported
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EX = ROOT / "datasets" / "example-mixed"
JAR = ROOT / "build" / "incremental-hausp-mining-1.0.0.jar"
ARM = "HAUSP-UB[prefix+noEUCS]"


def mined() -> list:
    with tempfile.TemporaryDirectory() as t:
        props = Path(t) / "db.properties"
        props.write_text(f"dataset.path={(EX / 'db_seq.txt').as_posix()}\nminUtil.percentage=0.0\n", encoding="utf-8")
        sizes = (EX / "sizes.txt").read_text(encoding="utf-8").strip()
        p = subprocess.run(["java", "-Dhausp.printPatterns=true", "-cp", str(JAR), "ExactnessProbe", str(EX / "db_eui.txt"),
                            str(EX / "db_seq.txt"), str(props), "0.2", sizes, "@" + str(EX / "keys.txt"), ARM, "-"],
                           capture_output=True, text=True, cwd=t)
    if p.returncode != 0:
        raise SystemExit(f"ExactnessProbe failed ({p.returncode}):\n{p.stdout}{p.stderr}")
    lines = [" ".join(l.split()[1:]) for l in p.stdout.splitlines() if l.startswith("pattern ")]
    if not lines:
        raise SystemExit(f"ExactnessProbe printed no 'pattern' line: {JAR} was probably built before "
                         "-Dhausp.printPatterns existed; rebuild it with 'mvn -q -DskipTests package'")
    return lines


def expected() -> list:
    return [l.strip() for l in (EX / "expected.txt").read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")]


def compare(got, want) -> int:
    missing, extra = sorted(set(want) - set(got)), sorted(set(got) - set(want))
    print(f"compared {len(want)} expected lines with {len(got)} mined lines; missing {len(missing)}, extra {len(extra)}")
    for l in missing:
        print("MISSING", l)
    for l in extra:
        print("EXTRA", l)
    return 1 if missing or extra or not want else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    got, want = mined(), expected()
    if a.self_test:
        bad = [want[0].replace("40.00", "41.00")] + want[1:]
        caught = compare(got, bad) == 1
        print("self-test:", "a changed expected line is reported" if caught else "NOT CAUGHT")
        return 0 if caught and compare(got, want) == 0 else 1
    return compare(got, want)


if __name__ == "__main__":
    sys.exit(main())
