// SPDX-License-Identifier: MIT
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/**
 * U-HPAUSM, the static miner of Duong, Truong, Hoang and Le, "U-HPAUSM: Mining high probability average utility
 * sequences in uncertain quantitative sequential databases", Engineering Applications of Artificial Intelligence 141
 * (2025) 109742, written from the paper alone, for databases without probabilities: every probability test holds, which
 * is the setting in which the paper compares it with EHAUSM (its experiments without the probability factor). It mines the database it is given from
 * scratch and keeps nothing between calls.
 *
 * <p>Bounds on the average utility of a pattern a of length l:
 * <ul>
 *   <li>AMUBau(a): the sum, over the sequences holding a, of the average of their l largest utilities. It
 *       bounds every super-pattern of a;</li>
 *   <li>TWUBau(a): the sum, over the sequences with an item left after some ending of a, of the largest,
 *       over these endings, of the largest average (u + x_1 + ... + x_k) / (l + k), k at least 1, where u is the utility
 *       of a at the ending and x_1, x_2, ... are the utilities left after it in decreasing order (add terms
 *       while the next one is above the average so far). It bounds the proper forward extensions of a only.</li>
 * </ul>
 * Strategies, Theorems 1 and 3: items with AMUBau below the threshold are removed and the values computed again; an
 * extension by y after last item x is formed only if AMUBau of the pair is not below it (the CMAP sets, Eq. 2 and 4) and
 * searched only if its own AMUBau is not below it (Eq. 1 and 3); the items that pass become the candidates of the
 * children; a pattern with TWUBau below the threshold is not extended.
 *
 * <p>Reading of the procedure SearchHPAUS. Its lines 5 to 8 keep an item by the CMAP sets alone, while Eq. 1 and 3 define
 * the candidate sets with the test of AMUBau of the extension as well. This class follows the equations, which prune
 * more; {@link #asPrinted} follows the lines. The results are the same.
 *
 * <p>Structures: those of {@link EhausmTruong2020}, with the same scan of the sequences of a pattern, so that the two
 * miners differ in their bounds and in what these need. Here this is, per sequence, the prefix sums of its utilities in
 * decreasing order (the list avgL of the paper) and, per position, the largest utilities after it (the first entries of
 * its list remul; the rest is read from the sorted sequence when a bound needs it). The lists that EHAUSM keeps for BiUB
 * are absent. The code is separate, so that a change here cannot touch the other miner.
 *
 * <p>Threshold tests on utilities and AMUBau compare integers ({@link ExactThreshold}); TWUBau is a sum of fractions in
 * floating point, compared with the threshold lowered by more than its rounding error.
 */
public final class UhpausmDuong2025 {
    public final double xi;
    /** Keep a candidate by the CMAP sets alone, as the printed search procedure does. */
    public boolean asPrinted = false;
    /** Skip the removal of items (used to check the values the paper gives before the removal). */
    public boolean noReduce = false;
    /** Fault injections of the self-check: "reduce", "cmap", "width", "depth", "depth1", "zero". Empty for the algorithm. */
    public String fault = "";
    /** Keep the results as text (pattern to utility). */
    public boolean collect = false;
    /** With {@link #collect}: takes every pattern and its utility in place of the map. */
    public java.util.function.ObjLongConsumer<String> sink = null;
    public final Map<String, Long> results = new TreeMap<>();
    /** When set, called with every node visited and every candidate evaluated. */
    public Trace trace = null;

    public interface Trace {
        void item(int item, double amubau);
        void node(int[][] pattern, long u, double twubau, double amubau);
        void candidate(int[][] pattern, double amubau);
    }

    /** When set, called once the structures are built; from then on the list given to {@link #processBatch} is not read. */
    public Runnable onLoaded = null;
    public long lastBuildNanos = -1, lastSearchNanos = -1;
    public long nodes, candidates, found;
    public int relevantItems;

    /** Largest utilities kept per position. */
    static final int TOP = 4;

    // ---- reduced database, by absolute position ----
    private int nSeq, M;
    private int[] sOff, id, tid, ord;           // ord: positions of each sequence by decreasing utility
    private long[] ut, pre, sU, sMax;           // pre: prefix sums of the utilities in the order ord, per sequence
    private long[] top;                         // top[TOP * p + k]: (k+1)-th largest utility after p in its sequence, -1 if none
    private int[] itemOf;                       // dense item -> item id
    // ---- occurrences of each item: sequences, and positions within them ----
    private int[] iSeqOff, iSeq, iPosOff, iPos; // iPosOff is aligned with iSeq
    private long[][] iCmap, sCmap;              // bit y of row x
    private ExactThreshold exact;
    private double mu;
    // ---- scratch of the scan, per kind (0: i-extension, 1: s-extension) ----
    private final long[][] acc = new long[2][];
    private final int[][] lastSeq = new int[2][], cntSeq = new int[2][], cntTup = new int[2][];
    private final Nul[][] slot = new Nul[2][];
    private int[] markI, markS;                 // stamp of the node whose candidate set holds the item
    private int stamp;

    public UhpausmDuong2025(double xi) { this.xi = xi; }

    /** Endings and utilities of a pattern; tuples of a sequence are ascending by position. */
    private static final class Nul {
        int n, tuples;                          // sequences and tuples filled
        final int[] seq, off, pos;              // off[n] is the number of tuples
        final long[] u;
        Nul(int nSeq, int nTup) { seq = new int[nSeq]; off = new int[nSeq + 1]; pos = new int[nTup]; u = new long[nTup]; }
    }

    public RunResult processBatch(List<Sequence> db, int batchId) {
        long t0 = System.nanoTime();
        nodes = candidates = found = 0;
        results.clear();
        build(db);
        if (onLoaded != null) onLoaded.run();
        long t1 = System.nanoTime();
        search();
        lastBuildNanos = t1 - t0;
        lastSearchNanos = System.nanoTime() - t1;
        RunResult r = new RunResult();
        r.hauspFound = found;
        r.numCand = candidates;
        sOff = id = tid = ord = iSeqOff = iSeq = iPosOff = iPos = null;
        ut = pre = top = sU = sMax = null;
        iCmap = sCmap = null;
        return r;
    }

    // ------------------------------------------------------------------------------------------------- construction
    private void build(List<Sequence> db) {
        int total = 0, maxId = 0;
        for (Sequence s : db) for (Itemset e : s.itemsets) {
            total += e.items.size();
            for (ItemQ q : e.items) maxId = Math.max(maxId, q.id);
        }
        nSeq = db.size();
        sOff = new int[nSeq + 1]; id = new int[total]; tid = new int[total]; ut = new long[total];
        sU = new long[nSeq]; sMax = new long[nSeq];
        int p = 0;
        long totalU = 0;
        for (int s = 0; s < nSeq; s++) {
            int t = 0;
            for (Itemset e : db.get(s).itemsets) {
                int prev = -1;
                for (ItemQ q : e.items) {
                    if (q.id <= prev) throw new IllegalStateException("itemset not sorted by item id");
                    prev = q.id;
                    id[p] = q.id; tid[p] = t; ut[p] = q.utility;
                    sU[s] += q.utility;
                    sMax[s] = Math.max(sMax[s], q.utility);
                    p++;
                }
                t++;
            }
            sOff[s + 1] = p;
            totalU += sU[s];
        }
        exact = new ExactThreshold(xi, totalU);
        mu = xi * totalU;
        // AMUBau of an item (l = 1) is the sum of the largest utility of the sequences holding it
        long need = exact.need(1);
        long[] am = itemBound(maxId + 1);
        if (trace != null) for (int i = 0; i <= maxId; i++) if (am[i] > 0) trace.item(i, am[i]);
        int[] dense = new int[maxId + 1];
        itemOf = new int[maxId + 1];
        M = 0;
        for (int i = 0; i <= maxId; i++) {
            boolean keep = am[i] > 0 && (noReduce || am[i] >= need);
            dense[i] = keep ? M : -1;
            if (keep) itemOf[M++] = i;
        }
        relevantItems = M;
        // remove the irrelevant items, then compute the values of the sequences again; itemset indices are kept, only their order matters
        int w = 0, from = 0;
        for (int s = 0; s < nSeq; s++) {
            int to = sOff[s + 1];
            long u = 0, mx = 0;
            for (int q = from; q < to; q++) {
                int d = dense[id[q]];
                if (d < 0) continue;
                id[w] = d; tid[w] = tid[q]; ut[w] = ut[q];
                u += ut[w]; mx = Math.max(mx, ut[w]);
                w++;
            }
            from = to;
            sOff[s + 1] = w;
            sU[s] = u; sMax[s] = mx;
        }
        int n = w;
        top = new long[Math.multiplyExact(TOP, n)];
        pre = new long[n];
        ord = new int[n];
        long[] keys = new long[64], best = new long[TOP];
        for (int s = 0; s < nSeq; s++) {
            int a = sOff[s], b = sOff[s + 1], len = b - a;
            Arrays.fill(best, -1);
            for (int q = b - 1; q >= a; q--) {
                System.arraycopy(best, 0, top, TOP * q, TOP);
                long v = ut[q];
                for (int k = 0; k < TOP; k++) if (v > best[k]) { long x = best[k]; best[k] = v; v = x; }
            }
            if (sMax[s] >= 1L << 40 || len >= 1 << 22) throw new IllegalStateException("sequence beyond the sort key range");
            if (keys.length < len) keys = new long[Math.max(len, 2 * keys.length)];
            for (int q = 0; q < len; q++) keys[q] = ((1L << 40) - ut[a + q]) << 22 | q;
            Arrays.sort(keys, 0, len);
            long sum = 0;
            for (int q = 0; q < len; q++) {
                int o = a + (int) (keys[q] & ((1 << 22) - 1));
                ord[a + q] = o;
                pre[a + q] = sum += ut[o];
            }
        }
        indexItems(n);
        cmaps();
        for (int k = 0; k < 2; k++) {
            acc[k] = new long[M]; lastSeq[k] = new int[M]; cntSeq[k] = new int[M]; cntTup[k] = new int[M]; slot[k] = new Nul[M];
            Arrays.fill(lastSeq[k], -1);
        }
        markI = new int[M]; markS = new int[M];
        stamp = 0;
    }

    /** Sum of UMax(S) over the sequences holding each item. */
    private long[] itemBound(int items) {
        long[] am = new long[items];
        int[] seen = new int[items];
        for (int s = 0; s < nSeq; s++) for (int p = sOff[s]; p < sOff[s + 1]; p++) if (seen[id[p]] != s + 1) {
            seen[id[p]] = s + 1;
            am[id[p]] += fault.equals("reduce") ? ut[p] : sMax[s];
        }
        return am;
    }

    private void indexItems(int n) {
        int[] c = new int[M + 1], cs = new int[M + 1], seen = new int[M];
        for (int s = 0; s < nSeq; s++) for (int p = sOff[s]; p < sOff[s + 1]; p++) {
            c[id[p] + 1]++;
            if (seen[id[p]] != s + 1) { seen[id[p]] = s + 1; cs[id[p] + 1]++; }
        }
        for (int i = 0; i < M; i++) { c[i + 1] += c[i]; cs[i + 1] += cs[i]; }
        iSeqOff = cs.clone();
        iSeq = new int[cs[M]];
        iPosOff = new int[cs[M] + 1];
        iPos = new int[n];
        Arrays.fill(seen, 0);
        for (int s = 0; s < nSeq; s++) for (int p = sOff[s]; p < sOff[s + 1]; p++) {
            int i = id[p];
            if (seen[i] != s + 1) { seen[i] = s + 1; iSeq[cs[i]] = s; iPosOff[cs[i]] = c[i]; cs[i]++; }
            iPos[c[i]++] = p;
        }
        iPosOff[iSeq.length] = n;
    }

    /** For every item x, the items y with AMUBau({x, y}) and with AMUBau(x, then y) not below the threshold. */
    private void cmaps() {
        long need = exact.need(2);               // AMUBau * 2 = sum of the two largest utilities
        int words = (M + 63) >>> 6;
        iCmap = new long[M][]; sCmap = new long[M][];
        long[] ai = new long[M], as = new long[M];
        int[] li = new int[M], ls = new int[M], touched = new int[M];
        int mark = 0;
        for (int x = 0; x < M; x++) {
            int nt = 0;
            for (int k = iSeqOff[x]; k < iSeqOff[x + 1]; k++) {
                int s = iSeq[k], end = sOff[s + 1];
                long v = end - sOff[s] > 1 ? pre[sOff[s] + 1] : 0;
                if (v == 0 && !fault.equals("zero")) continue;     // adds nothing, and a zero sum would list its items again and again
                mark++;
                for (int j = iPosOff[k]; j < iPosOff[k + 1]; j++) {
                    int p = iPos[j];
                    for (int q = p + 1; q < end && tid[q] == tid[p]; q++) {
                        int y = id[q];
                        if (li[y] != mark) {
                            li[y] = mark;
                            if (ai[y] == 0 && as[y] == 0) touched[nt++] = y;
                            ai[y] += v;
                        }
                    }
                }
                int q = iPos[iPosOff[k]], t = tid[q];
                while (q < end && tid[q] == t) q++;
                for (; q < end; q++) {
                    int y = id[q];
                    if (ls[y] != mark) {
                        ls[y] = mark;
                        if (ai[y] == 0 && as[y] == 0) touched[nt++] = y;
                        as[y] += v;
                    }
                }
            }
            long[] ri = new long[words], rs = new long[words];
            for (int j = 0; j < nt; j++) {
                int y = touched[j];
                if (ai[y] >= need) ri[y >>> 6] |= 1L << y;
                if (as[y] >= need && !(fault.equals("cmap") && y == x)) rs[y >>> 6] |= 1L << y;
                ai[y] = as[y] = 0;
            }
            iCmap[x] = ri; sCmap[x] = rs;
        }
    }

    // ------------------------------------------------------------------------------------------------------- search
    private void search() {
        int[] all = new int[M];
        for (int i = 0; i < M; i++) all[i] = i;
        long need = exact.need(1);
        for (int x = 0; x < M; x++) {
            int a = iSeqOff[x], b = iSeqOff[x + 1];
            long am = 0;
            for (int k = a; k < b; k++) am += sMax[iSeq[k]];
            if (am < need && !noReduce) continue;       // AMUBau of x on the reduced database
            Nul e = new Nul(b - a, iPosOff[b] - iPosOff[a]);
            for (int k = a; k < b; k++) {
                e.seq[e.n++] = iSeq[k];
                for (int j = iPosOff[k]; j < iPosOff[k + 1]; j++) { int p = iPos[j]; e.pos[e.tuples] = p; e.u[e.tuples++] = ut[p]; }
                e.off[e.n] = e.tuples;
            }
            visit(new int[][]{{x}}, 1, e, all, all);
        }
    }

    private double twubau(Nul e, int l) {
        double sum = 0;
        for (int i = 0; i < e.n; i++) {
            int a = sOff[e.seq[i]], end = sOff[e.seq[i] + 1];
            double best = 0;
            for (int j = e.off[i]; j < e.off[i + 1]; j++) {
                int p = e.pos[j];
                if (p == end - 1) continue;             // nothing left after this ending
                long v = e.u[j] + top[TOP * p];
                int k = l + 1;                          // v / k is the average with the terms taken so far
                if (top[TOP * p] * l > e.u[j] && !fault.equals("depth1")) {
                    int t = 1;
                    while (t < TOP && top[TOP * p + t] * k > v) { v += top[TOP * p + t++]; k++; }
                    if (t == TOP) {                     // the next terms are not in the table
                        int skip = TOP;
                        for (int q = a; q < end; q++) {
                            int o = ord[q];
                            if (o <= p || skip-- > 0) continue;
                            if (ut[o] * k <= v) break;
                            v += ut[o]; k++;
                        }
                    }
                }
                best = Math.max(best, (double) v / (fault.equals("depth") ? k + 1 : k));
            }
            sum += best;
        }
        return sum;
    }

    private void visit(int[][] pat, int l, Nul e, int[] candI, int[] candS) {
        nodes++;
        long u = 0;
        for (int i = 0; i < e.n; i++) {
            long best = 0;
            for (int j = e.off[i]; j < e.off[i + 1]; j++) best = Math.max(best, e.u[j]);
            u += best;
        }
        if (exact.meets(u, l)) {
            found++;
            if (collect) { if (sink == null) results.put(EhausmTruong2020.format(named(pat)), u); else sink.accept(EhausmTruong2020.format(named(pat)), u); }
        }
        double tw = twubau(e, l);
        if (trace != null) {
            double am = 0;
            for (int i = 0; i < e.n; i++) am += (double) pre[sOff[e.seq[i]] + l - 1] / l;
            trace.node(named(pat), u, tw, am);
        }
        if (tw < mu * (1 - EhausmTruong2020.slack(e.n))) return;
        int x = pat[pat.length - 1][pat[pat.length - 1].length - 1];
        List<Nul> kids = new ArrayList<>();
        int[][] r = scan(pat, l, e, x, candI, candS, kids);
        int[] newI = r[0], newS = r[1];
        for (int c = 0; c < newI.length + newS.length; c++) {
            boolean s = c >= newI.length;
            int y = s ? newS[c - newI.length] : newI[c];
            Nul k = kids.set(c, null);
            visit(extend(pat, y, s), l + 1, k, s ? newS : newI, newS);
        }
    }

    /** The children of a node: one pass over its sequences for AMUBau and the sizes, one for the lists of those kept. */
    private int[][] scan(int[][] pat, int l, Nul e, int x, int[] candI, int[] candS, List<Nul> kids) {
        int st = ++stamp;
        long[] rowI = iCmap[x], rowS = sCmap[x];
        for (int y : candI) if (y > x && (rowI[y >>> 6] >>> y & 1) != 0) markI[y] = st;
        for (int y : candS) if ((rowS[y >>> 6] >>> y & 1) != 0) markS[y] = st;
        int last = fault.equals("width") ? l - 1 : l;
        for (int i = 0; i < e.n; i++) {
            int s = e.seq[i], end = sOff[s + 1], f = e.pos[e.off[i]];
            if (sOff[s] + l >= end) continue;           // no item but those of the pattern
            long v = pre[sOff[s] + last];               // the l+1 largest utilities
            for (int j = e.off[i]; j < e.off[i + 1]; j++) {
                int p = e.pos[j], t = tid[p];
                for (int q = p + 1; q < end && tid[q] == t; q++) {
                    int y = id[q];
                    if (markI[y] != st) continue;
                    cntTup[0][y]++;
                    if (lastSeq[0][y] == i) continue;
                    lastSeq[0][y] = i;
                    cntSeq[0][y]++;
                    acc[0][y] += v;
                }
            }
            int q = f + 1;
            while (q < end && tid[q] == tid[f]) q++;
            for (; q < end; q++) {
                int y = id[q];
                if (markS[y] != st) continue;
                cntTup[1][y]++;
                if (lastSeq[1][y] == i) continue;
                lastSeq[1][y] = i;
                cntSeq[1][y]++;
                acc[1][y] += v;
            }
        }
        long need = exact.need(l + 1);
        int[][] out = new int[2][];
        for (int k = 0; k < 2; k++) {
            int[] cand = k == 0 ? candI : candS, mark = k == 0 ? markI : markS, keep = new int[cand.length];
            int nk = 0;
            for (int y : cand) {
                if (mark[y] != st) continue;
                if (cntSeq[k][y] > 0) {
                    candidates++;
                    if (trace != null) trace.candidate(named(extend(pat, y, k == 1)), (double) acc[k][y] / (l + 1));
                    if (asPrinted || acc[k][y] >= need) {
                        keep[nk++] = y;
                        kids.add(slot[k][y] = new Nul(cntSeq[k][y], cntTup[k][y]));
                    }
                }
                acc[k][y] = 0; cntSeq[k][y] = 0; cntTup[k][y] = 0; lastSeq[k][y] = -1;
            }
            out[k] = Arrays.copyOf(keep, nk);
        }
        if (!kids.isEmpty()) for (int i = 0; i < e.n; i++) {
            int s = e.seq[i], end = sOff[s + 1];
            if (out[0].length > 0) for (int j = e.off[i]; j < e.off[i + 1]; j++) {
                int p = e.pos[j], t = tid[p];
                for (int q = p + 1; q < end && tid[q] == t; q++) {
                    Nul c = slot[0][id[q]];
                    if (c != null) add(c, s, q, e.u[j] + ut[q]);
                }
            }
            if (out[1].length > 0) {
                int j = e.off[i], f = e.pos[j], q = f + 1;
                while (q < end && tid[q] == tid[f]) q++;
                long best = -1;
                for (; q < end; q++) {
                    while (j < e.off[i + 1] && tid[e.pos[j]] < tid[q]) best = Math.max(best, e.u[j++]);
                    Nul c = slot[1][id[q]];
                    if (c != null) add(c, s, q, best + ut[q]);
                }
            }
        }
        for (int k = 0; k < 2; k++) for (int y : out[k]) slot[k][y] = null;
        return out;
    }

    private static void add(Nul c, int s, int p, long u) {
        if (c.n == 0 || c.seq[c.n - 1] != s) c.seq[c.n++] = s;
        c.pos[c.tuples] = p; c.u[c.tuples] = u;
        c.off[c.n] = ++c.tuples;
    }

    /** The items (ids) allowed after x by the pair test, for the self-check; call from a {@link Trace}. */
    int[] cmapRow(int item, boolean sExt) {
        int x = Arrays.binarySearch(itemOf, 0, M, item);
        long[] row = (sExt ? sCmap : iCmap)[x];
        int[] r = new int[M];
        int n = 0;
        for (int y = 0; y < M; y++) if ((row[y >>> 6] >>> y & 1) != 0) r[n++] = itemOf[y];
        return Arrays.copyOf(r, n);
    }

    // ---- patterns ----
    private static int[][] extend(int[][] pat, int y, boolean s) {
        int[][] r = Arrays.copyOf(pat, s ? pat.length + 1 : pat.length);
        if (s) r[pat.length] = new int[]{y};
        else {
            int[] last = Arrays.copyOf(pat[pat.length - 1], pat[pat.length - 1].length + 1);
            last[last.length - 1] = y;
            r[pat.length - 1] = last;
        }
        return r;
    }

    private int[][] named(int[][] pat) {
        int[][] r = new int[pat.length][];
        for (int i = 0; i < r.length; i++) { r[i] = pat[i].clone(); for (int j = 0; j < r[i].length; j++) r[i][j] = itemOf[r[i][j]]; }
        return r;
    }
}
