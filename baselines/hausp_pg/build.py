#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fetch the public HAUSP-PG code at a pinned commit and compile it, unmodified, with HauspPgDriver.

The HAUSP-PG repository carries no licence, so this repository holds neither its code nor its classes: only the URL,
the commit and the SHA-256 of every source file used. The clone goes to build/hausp-pg/src (ignored by git), the
classes to build/hausp-pg/classes. The build refuses when the commit or any source hash differs.

Usage: python3 baselines/hausp_pg/build.py [--source EXISTING_CLONE]
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
URL = "https://github.com/HNUSCS-DMLab/hausp-pg.git"
COMMIT = "b82fcccf11701f59faf4a42a9fcef0b6dae7ca6c"
VARIANT = "src_v2.1"          # the later of the two versions in the repository; see README.md
SOURCES = {                   # SHA-256 of the files compiled, at COMMIT
    "HAUSP_PG_Algo.java": None, "HAUSP_PG_Test.java": None, "MemoryLogger.java": None,
    "ProjectULinkList.java": None, "UItem.java": None, "ULinkList.java": None, "UPosition.java": None,
}
HASHES = HERE / "source_sha256.txt"


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw).stdout.strip()


def remove_tree(path: Path) -> None:
    """shutil.rmtree that also removes the read-only object files git leaves on Windows."""
    def retry(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=retry)
    else:
        shutil.rmtree(path, onerror=retry)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", type=Path, help="an existing clone to copy instead of cloning")
    ap.add_argument("--record-hashes", action="store_true", help="write source_sha256.txt (first build only)")
    a = ap.parse_args()
    dest = ROOT / "build" / "hausp-pg"
    src = dest / "src"
    if src.exists():
        remove_tree(src)
    dest.mkdir(parents=True, exist_ok=True)
    # core.autocrlf=false: Git for Windows converts line endings at checkout by default, which would change the
    # bytes, hence the hashes, of the files compiled; with it the checkout holds the files exactly as committed
    raw = ["git", "-c", "core.autocrlf=false", "-c", "core.eol=lf", "clone", "-q",
           "-c", "core.autocrlf=false", "-c", "core.eol=lf"]
    if a.source:
        run([*raw, "--no-local", str(a.source.resolve()), str(src)])
    else:
        run([*raw, URL, str(src)])
    run(["git", "-C", str(src), "checkout", "-q", COMMIT])
    head = run(["git", "-C", str(src), "rev-parse", "HEAD"])
    if head != COMMIT:
        sys.exit(f"HEAD {head} != pinned {COMMIT}")
    if run(["git", "-C", str(src), "status", "--porcelain"]):
        sys.exit("the clone has local changes")
    pkg = src / VARIANT / "HAUSP_PG"
    got = {n: hashlib.sha256((pkg / n).read_bytes()).hexdigest() for n in sorted(SOURCES)}
    text = "".join(f"{h}  {VARIANT}/HAUSP_PG/{n}\n" for n, h in got.items())
    if a.record_hashes:
        HASHES.write_text(text)
    elif not HASHES.exists() or HASHES.read_text(encoding="ascii") != text:
        sys.exit(f"source hashes differ from {HASHES.relative_to(ROOT)}; the upstream files changed")
    classes = dest / "classes"
    if classes.exists():
        remove_tree(classes)
    classes.mkdir()
    files = [str(pkg / n) for n in sorted(SOURCES)] + [str(HERE / "HauspPgDriver.java")]
    # the javac of the JDK the campaign runs (JAVA_HOME, set by the measurement block), else the one on PATH
    home = os.environ.get("JAVA_HOME")
    javac = str(Path(home) / "bin" / "javac") if home and (Path(home) / "bin").is_dir() else "javac"
    run([javac, "-encoding", "UTF-8", "-nowarn", "-d", str(classes), *files])
    jv = run([javac, "-version"])
    (dest / "BUILD.txt").write_bytes(f"hausp_pg_commit={COMMIT}\nvariant={VARIANT}\njavac={jv}\n".encode())
    print(f"built HAUSP-PG {VARIANT} at {COMMIT[:7]} with HauspPgDriver into {classes.relative_to(ROOT)} ({jv})")


if __name__ == "__main__":
    main()
