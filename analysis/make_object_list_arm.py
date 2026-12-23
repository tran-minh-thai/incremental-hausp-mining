#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Write src/main/java/HAUSP_UB_ObjectList.java, the control arm that stores a utility list as objects.

The class is HAUSP_UB.java with the replacements below and nothing else, so the arm differs from the proposed algorithm
in one respect: an entry is an object {sid, k, iutil} in an array of references instead of a slot of two parallel arrays
of primitives. The flat database, the pool of list shells, the traversal order, the tests and the bounds are the same
source text. HAUSP_UB.java itself stays untouched, so every other arm keeps the code it was measured with. A returned
list drops its references, as ArrayList.clear does. Every replacement must match exactly the stated number of times.

Usage: python3 analysis/make_object_list_arm.py [--check]     --check: fail if the committed file differs
"""
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "main" / "java"
GROW = """                if (owner != null) owner.onResize(this, 16L * (newCapacity - locs.length));
                locs = Arrays.copyOf(locs, newCapacity);
                iutils = Arrays.copyOf(iutils, newCapacity);
"""
R = [
    (GROW, """                if (owner != null) owner.onResize(this, 4L * (newCapacity - entries.length));
                entries = Arrays.copyOf(entries, newCapacity);
""", 2),
    ("            if (count >= locs.length) {\n                int newCapacity = locs.length * 2;",
     "            if (count >= entries.length) {\n                int newCapacity = entries.length * 2;", 2),
    ("""            locs[count] = ((long) sid << 32) | (flatIdx & 0xFFFFFFFFL);
            iutils[count++] = iu;
""", """            entries[count++] = new Entry(sid, flatIdx, iu);
""", 2),
    ("""        long[] locs = new long[8];
        long[] iutils = new long[8];
""", """        Entry[] entries = new Entry[8];
""", 1),
    ("            return 8L * (locs.length + iutils.length);", "            return 4L * entries.length;     // references only", 1),
    ("            return (int) (locs[index] >>> 32);", "            return entries[index].sid;", 1),
    ("            return (int) locs[index];", "            return entries[index].k;", 1),
    ("dul.iutils[i]", "dul.entries[i].iutil", 2),
    ("v.iutils[e]", "v.entries[e].iutil", 1),
    ("old.iutils[e]", "old.entries[e].iutil", 1),
    ("""            if (a.locs.length > 8192) {
                long before = a.arrayBytes();
                a.locs = new long[8192];
                a.iutils = new long[8192];
                arrayBytes += a.arrayBytes() - before;
            }
""", """            if (a.entries.length > 8192) {
                long before = a.arrayBytes();
                a.entries = new Entry[8192];
                arrayBytes += a.arrayBytes() - before;
            } else Arrays.fill(a.entries, 0, a.count, null);
""", 1),
    ("""            if (mergeTmpLocs.length < m) {
                mergeTmpLocs = new long[m + (m >> 1)];
                mergeTmpUtils = new long[m + (m >> 1)];
            }
            System.arraycopy(r.locs, b, mergeTmpLocs, 0, m);
            System.arraycopy(r.iutils, b, mergeTmpUtils, 0, m);
""", """            if (mergeTmp.length < m) mergeTmp = new Entry[m + (m >> 1)];
            System.arraycopy(r.entries, b, mergeTmp, 0, m);
""", 1),
    ("            long[] locs = r.locs, iu = r.iutils;\n", "            Entry[] list = r.entries;\n", 1),
    ("""                if (i >= 0 && locs[i] > mergeTmpLocs[j]) {
                    locs[k] = locs[i];
                    iu[k] = iu[i];
                    i--;
                } else {
                    locs[k] = mergeTmpLocs[j];
                    iu[k] = mergeTmpUtils[j];
                    j--;
                }
""", """                if (i >= 0 && list[i].after(mergeTmp[j])) {
                    list[k] = list[i];
                    i--;
                } else {
                    list[k] = mergeTmp[j];
                    j--;
                }
""", 1),
    ("    private long[] mergeTmpLocs = new long[0], mergeTmpUtils = new long[0];",
     "    private Entry[] mergeTmp = new Entry[0];", 1),
    ("""    static final class AUDUL {
""", """    /** One entry of a utility list. */
    static final class Entry {
        final int sid, k;
        final long iutil;
        Entry(int sid, int k, long iutil) { this.sid = sid; this.k = k; this.iutil = iutil; }
        boolean after(Entry o) { return sid != o.sid ? sid > o.sid : k > o.k; }
    }

    static final class AUDUL {
""", 1),
    ("public class HAUSP_UB {", "public class HAUSP_UB_ObjectList {", 1),
    ("    public HAUSP_UB(String configPath) {", "    public HAUSP_UB_ObjectList(String configPath) {", 1),
    ("    public static HAUSP_UB fromArmName(", "    public static HAUSP_UB_ObjectList fromArmName(", 1),
    ("        HAUSP_UB alg = new HAUSP_UB(conf);", "        HAUSP_UB_ObjectList alg = new HAUSP_UB_ObjectList(conf);", 1),
]
HEAD = "// Generated by analysis/make_object_list_arm.py from HAUSP_UB.java; edit those, not this file.\n"


def main():
    s = (SRC / "HAUSP_UB.java").read_text(encoding="utf-8").replace("\r\n", "\n")
    for old, new, n in R:
        if s.count(old) != n:
            sys.exit(f"expected {n} occurrence(s), found {s.count(old)}: {old.strip().splitlines()[0]}")
        s = s.replace(old, new)
    for left in (".locs", ".iutils", "mergeTmpLocs", "mergeTmpUtils"):
        if left in s:
            sys.exit(f"an access to {left} is left")
    out = SRC / "HAUSP_UB_ObjectList.java"
    text = HEAD + s
    if "--check" in sys.argv[1:]:
        if not out.exists() or out.read_text(encoding="utf-8").replace("\r\n", "\n") != text:
            sys.exit(f"{out.name} is not what this script writes; run it again")
        print(f"{out.name}: up to date ({len(R)} replacements)")
        return
    out.write_bytes(text.encode("utf-8"))
    print(f"wrote {out.name} ({len(R)} replacements)")


if __name__ == "__main__":
    main()
