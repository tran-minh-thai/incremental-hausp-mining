#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Refuse a path written into a Java .properties value without .as_posix().

java.util.Properties reads a backslash as an escape, so a Windows path such as C:\\Users\\x\\db_seq.txt is
loaded as C:Usersxdb_seq.txt. The miners derive the dataset name from that value and put it in their
output file name; the colon makes the name invalid on Windows and the run fails before it writes anything
(exactness checks on the measurement machine, 2026-12-19). Paths in .properties values must use '/'.

Checks every f-string that writes "<key>={...}" for a key ending in ".path": the braced expression must
end with .as_posix(). Exit 1 on a violation. --self-test runs the check on the line that failed.

  python3 analysis/check_portable_paths.py            scan analysis/ and scripts/
  python3 analysis/check_portable_paths.py --self-test
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATTERN = re.compile(r"[A-Za-z_.]*\.path=\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}")


def violations(text: str) -> list[tuple[int, str]]:
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        for m in PATTERN.finditer(line):
            if not m.group(1).rstrip().endswith(".as_posix()"):
                out.append((n, line.strip()))
    return out


def self_test() -> int:
    cases = {
        "the line that failed on Windows": ("(d / 'p').write_text(f\"dataset.path={d / 'db_seq.txt'}\\nx=0\\n\")", 1),
        "a str() of a path": ("p.write_text(f\"dataset.path={str(seq)}\\n\")", 1),
        "the fixed line": ("(d / 'p').write_text(f\"dataset.path={(d / 'db_seq.txt').as_posix()}\\nx=0\\n\")", 0),
        "Path(...).as_posix()": ("p.write_text(f\"dataset.path={Path(seq).as_posix()}\\n\")", 0),
        "a literal relative name": ("p.write_text(\"dataset.path=worked_example_seq.txt\\n\")", 0),
        "a commented line": ("# f\"dataset.path={d / 'x'}\"", 0),
    }
    bad = 0
    for name, (line, want) in cases.items():
        got = len(violations(line))
        ok = got == want
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {got} violation(s), expected {want}")
    print(f"self-test: {len(cases) - bad}/{len(cases)} cases as expected")
    return 0 if bad == 0 else 1


def main() -> int:
    if sys.argv[1:] == ["--self-test"]:
        return self_test()
    me = Path(__file__).resolve()
    files = sorted(p for d in ("analysis", "scripts") for p in (ROOT / d).rglob("*.py") if p.resolve() != me)
    found = 0
    for p in files:
        for n, line in violations(p.read_text(encoding="utf-8")):
            found += 1
            print(f"{p.relative_to(ROOT).as_posix()}:{n}: path in a .properties value without .as_posix(): {line}")
    print(f"scanned {len(files)} files; {found} violation(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
