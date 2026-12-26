// SPDX-License-Identifier: MIT
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/**
 * EHAUSM, the static miner of Truong, Duong, Le and Fournier-Viger, "EHAUSM: An efficient algorithm for high average
 * utility sequence mining", Information Sciences 515 (2020) 302-323, written from the paper alone. It mines the
 * database it is given from scratch and keeps nothing between calls. It shares no code with {@link EHAUSM_Remining} or
 * {@link EHAUSM_Inc}, which prune with another bound.
 *
 * <p>Notation of the paper: u(S) and UMax(S) are the total and the largest utility of a sequence (vectors ISU and
 * ISUMax); T(a, S) holds the utilities of S from the first item of the first occurrence of pattern a on, and S_k is the
 * sum of its k largest values (list SL); l is the length of a. Bounds on the average utility:
 * <ul>
 *   <li>AMUB1(a) = sum over the sequences holding a of min(u(S) / l, UMax(S));</li>
 *   <li>BiUB(a) = sum of S_l / l;</li>
 *   <li>twaub(a) = sum, over the sequences with an item left after the first ending of a, of min(tmwub, rmwub), with
 *       tmwub = S_{l+1} / (l+1) and rmwub the largest, over the endings of a with n' items left of largest utility Mu,
 *       of (u + n' Mu) / (l + n') if Mu exceeds u / l and (u + Mu) / (l + 1) otherwise. It bounds the proper forward
 *       extensions of a only.</li>
 * </ul>
 * Strategies: items with AMUB1 below the threshold are removed and the bounds computed again on the reduced database
 * (RedS); an extension by y after last item x is formed only if AMUB1 of the pair is not below it (CMAPS) and is
 * searched only if its BiUB is not below it (WPS), and the items that pass become the candidates of the children (TS);
 * a pattern with twaub below the threshold is not extended (SDPS).
 *
 * <p>Structures. The EUL of a pattern holds, per sequence and ending, the ending, the utility, the largest utility left
 * and the number of items left. The last two depend on the ending only, so a tuple stores the position of the ending
 * and its utility, and the other two are read from arrays indexed by position. SL lists are shared with the parent
 * where the paper says they are equal.
 *
 * <p>Two kernels assemble the children of a node, with the same candidates, bounds and lists: {@code join} joins the EUL
 * of the pattern with the EUL of each candidate item, as the paper describes; {@code scan} reads each sequence of the
 * pattern once and fills the EULs of all candidates.
 *
 * <p>Reading of the procedure SearchHAUS. Its last line passes the i-extension candidates of a to an s-extension of a,
 * which contradicts the tightening strategy as the paper proves it: i-extensions of an s-extension of a are candidates
 * among the s-extensions of a. As printed, the procedure misses results (a pattern a, then {b, c}, when no itemset
 * holding a also holds c). This class follows the theorem; {@link #asPrinted} follows the printed line.
 *
 * <p>Threshold tests on utilities, AMUB1 and BiUB compare integers ({@link ExactThreshold}); twaub is a sum of fractions
 * in floating point, compared with the threshold lowered by more than its rounding error.
 */
public final class EhausmTruong2020 {
    public final double xi;
    /** "scan" or "join"; both visit the same nodes. */
    public String kernel = "scan";
    /** Follow the last line of the printed search procedure instead of the tightening theorem (loses results). */
    public boolean asPrinted = false;
    /** Skip the removal of items (used to check the values the paper gives before the removal). */
    public boolean noReduce = false;
    /** Fault injections of the self-check: "biub", "twaub", "cmap", "amub", "zero". Empty for the algorithm. */
    public String fault = "";
    /** Keep the results as text (pattern to utility). */
    public boolean collect = false;
    /** With {@link #collect}: takes every pattern and its utility in place of the map, for results that do not fit in memory. */
    public java.util.function.ObjLongConsumer<String> sink = null;
    public final Map<String, Long> results = new TreeMap<>();
    /** When set, called with every node visited and every candidate evaluated. */
    public Trace trace = null;

    public interface Trace {
        void item(int item, double amub1);
        void node(int[][] pattern, long u, double twaub, double biub, double amub1);
        void candidate(int[][] pattern, double biub);
    }

    /** When set, called once the structures are built; from then on the list given to {@link #processBatch} is not read. */
    public Runnable onLoaded = null;
    public long lastBuildNanos = -1, lastSearchNanos = -1;
    public long nodes, candidates, found;
    public int relevantItems;

    // ---- reduced database, by absolute position ----
    private int nSeq, M;
    private int[] sOff, id, tid, ord;           // ord: positions of each sequence by decreasing utility
    private long[] ut, sufMax, sU, sMax;        // sufMax[p]: largest utility after position p in its sequence, -1 if none
    private int[] itemOf;                       // dense item -> item id
    // ---- occurrences of each item: sequences, and positions within them ----
    private int[] iSeqOff, iSeq, iPosOff, iPos; // iPosOff is aligned with iSeq
    private long[][] iCmap, sCmap;              // bit y of row x
    private ExactThreshold exact;
    private double mu;
    // ---- SL lists of the root being searched, a stack ----
    private long[] slSum = new long[1 << 16];
    private int[] slPos = new int[1 << 16];
    private int slTop;
    // ---- scratch of the scan kernel, per kind (0: i-extension, 1: s-extension) ----
    private final long[][] acc = new long[2][];
    private final int[][] lastSeq = new int[2][], cntSeq = new int[2][], cntTup = new int[2][];
    private final Eul[][] slot = new Eul[2][];
    private int[] markI, markS;                 // stamp of the node whose candidate set holds the item
    private int stamp;

    public EhausmTruong2020(double xi) { this.xi = xi; }

    /** Extended utility list of a pattern; tuples of a sequence are ascending by position. */
    private static final class Eul {
        int n, tuples;                          // sequences and tuples filled
        int[] seq, off, pos, sl, slLen;         // off[n] is the number of tuples; sl: start of the SL list
        int[] first;                            // one-itemset patterns: position of the first item of the occurrence
        long[] u;
        Eul(int nSeq, int nTup, boolean oneItemset) {
            seq = new int[nSeq]; off = new int[nSeq + 1]; sl = new int[nSeq]; slLen = new int[nSeq];
            pos = new int[nTup]; u = new long[nTup];
            if (oneItemset) first = new int[nTup];
        }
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
        ut = sufMax = sU = sMax = null;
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
        // AMUB1 of an item (l = 1) is the sum of min(u(S), UMax(S)) = UMax(S) over the sequences holding it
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
        // remove the irrelevant items, then compute u(S) and UMax(S) again; itemset indices are kept, only their order matters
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
        sufMax = new long[n];
        ord = new int[n];
        long[] keys = new long[64];
        for (int s = 0; s < nSeq; s++) {
            int a = sOff[s], b = sOff[s + 1], len = b - a;
            long m = -1;
            for (int q = b - 1; q >= a; q--) { sufMax[q] = m; m = Math.max(m, ut[q]); }
            if (sMax[s] >= 1L << 40 || len >= 1 << 22) throw new IllegalStateException("sequence beyond the sort key range");
            if (keys.length < len) keys = new long[Math.max(len, 2 * keys.length)];
            for (int q = 0; q < len; q++) keys[q] = ((1L << 40) - ut[a + q]) << 22 | q;
            Arrays.sort(keys, 0, len);
            for (int q = 0; q < len; q++) ord[a + q] = a + (int) (keys[q] & ((1 << 22) - 1));
        }
        indexItems(n);
        cmaps();
        for (int k = 0; k < 2; k++) {
            acc[k] = new long[M]; lastSeq[k] = new int[M]; cntSeq[k] = new int[M]; cntTup[k] = new int[M]; slot[k] = new Eul[M];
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
            am[id[p]] += fault.equals("amub") ? ut[p] : sMax[s];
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

    /** For every item x, the items y with AMUB1({x, y}) and with AMUB1(x, then y) not below the threshold. */
    private void cmaps() {
        long need = exact.need(2);               // AMUB1 * 2 = sum of min(u(S), 2 UMax(S))
        int words = (M + 63) >>> 6;
        iCmap = new long[M][]; sCmap = new long[M][];
        long[] ai = new long[M], as = new long[M];
        int[] li = new int[M], ls = new int[M], touched = new int[M];
        int mark = 0;
        for (int x = 0; x < M; x++) {
            int nt = 0;
            for (int k = iSeqOff[x]; k < iSeqOff[x + 1]; k++) {
                int s = iSeq[k], end = sOff[s + 1];
                long v = Math.min(sU[s], 2 * sMax[s]);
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
            // AMUB1 of x on the reduced database (WPS)
            int a = iSeqOff[x], b = iSeqOff[x + 1];
            long am = 0;
            for (int k = a; k < b; k++) am += sMax[iSeq[k]];
            if (am < need && !noReduce) continue;
            slTop = 0;
            Eul e = new Eul(b - a, iPosOff[b] - iPosOff[a], true);
            for (int k = a; k < b; k++) {
                int s = iSeq[k], i = e.n++;
                e.seq[i] = s;
                for (int j = iPosOff[k]; j < iPosOff[k + 1]; j++) {
                    int p = iPos[j];
                    e.pos[e.tuples] = p; e.first[e.tuples] = p; e.u[e.tuples++] = ut[p];
                }
                e.off[i + 1] = e.tuples;
                int from = iPos[iPosOff[k]];
                e.sl[i] = slTop;
                pushSl(ord, sOff[s], sOff[s + 1], from);
                e.slLen[i] = slTop - e.sl[i];
            }
            visit(new int[][]{{x}}, 1, e, all, all);
        }
    }

    /** Appends the list of sums of the positions >= from among src[a..b), which are by decreasing utility. */
    private void pushSl(int[] src, int a, int b, int from) {
        if (slTop + (b - a) > slSum.length) {
            int cap = Math.max(slTop + (b - a), slSum.length + (slSum.length >> 1));
            slSum = Arrays.copyOf(slSum, cap);
            boolean same = src == slPos;
            slPos = Arrays.copyOf(slPos, cap);
            if (same) src = slPos;
        }
        long sum = 0;
        for (int q = a; q < b; q++) {
            int p = src[q];
            if (p < from) continue;
            sum += ut[p];
            slSum[slTop] = sum; slPos[slTop++] = p;
        }
    }

    private double twaub(Eul e, int l) {
        double sum = 0;
        for (int i = 0; i < e.n; i++) {
            int end = sOff[e.seq[i] + 1];
            if (e.pos[e.off[i]] == end - 1) continue;           // nothing left after the first ending
            int m = fault.equals("twaub") ? l - 1 : l;
            double tm = (double) slSum[e.sl[i] + m] / (l + 1), rm = 0;
            for (int j = e.off[i]; j < e.off[i + 1]; j++) {
                int p = e.pos[j];
                long left = end - 1 - p, big = sufMax[p];
                if (left == 0) continue;
                rm = Math.max(rm, big * l > e.u[j] ? (double) (e.u[j] + left * big) / (l + left) : (double) (e.u[j] + big) / (l + 1));
            }
            sum += Math.min(tm, rm);
        }
        return sum;
    }

    private void visit(int[][] pat, int l, Eul e, int[] candI, int[] candS) {
        nodes++;
        long u = 0;
        for (int i = 0; i < e.n; i++) {
            long best = 0;
            for (int j = e.off[i]; j < e.off[i + 1]; j++) best = Math.max(best, e.u[j]);
            u += best;
        }
        if (exact.meets(u, l)) {
            found++;
            if (collect) { if (sink == null) results.put(text(pat), u); else sink.accept(text(pat), u); }
        }
        double tw = twaub(e, l);
        if (trace != null) {
            double bi = 0, am = 0;
            for (int i = 0; i < e.n; i++) {
                bi += (double) slSum[e.sl[i] + l - 1] / l;
                am += Math.min((double) sU[e.seq[i]] / l, sMax[e.seq[i]]);
            }
            trace.node(named(pat), u, tw, bi, am);
        }
        if (tw < mu * (1 - slack(e.n))) return;
        int x = pat[pat.length - 1][pat[pat.length - 1].length - 1];
        int mark = slTop;
        List<Eul> kids = new ArrayList<>();
        int[] newI, newS;
        if (kernel.equals("join")) {
            newI = joinAll(pat, l, e, x, candI, false, kids);
            newS = joinAll(pat, l, e, x, candS, true, kids);
        } else {
            int[][] r = scan(pat, l, e, x, candI, candS, kids);
            newI = r[0]; newS = r[1];
        }
        for (int c = 0; c < newI.length + newS.length; c++) {
            boolean s = c >= newI.length;
            int y = s ? newS[c - newI.length] : newI[c];
            Eul k = kids.set(c, null);
            visit(extend(pat, y, s), l + 1, k, s && !asPrinted ? newS : newI, newS);
        }
        slTop = mark;
    }

    /** Relative rounding error of a sum of m positive quotients and of the threshold, with room to spare. */
    static double slack(long m) { return Math.max(1e-12, (m + 8) * 0x1p-52); }

    /** Sum of the l+1 largest utilities of T for the i-extension of a one-itemset pattern whose first ending moves. */
    private long topSum(int slStart, int slLen, int from, int k) {
        long sum = 0;
        for (int q = slStart; q < slStart + slLen && k > 0; q++) if (slPos[q] >= from) { sum += ut[slPos[q]]; k--; }
        return sum;
    }

    // ---- scan kernel ----
    private int[][] scan(int[][] pat, int l, Eul e, int x, int[] candI, int[] candS, List<Eul> kids) {
        int st = ++stamp;
        long[] rowI = iCmap[x], rowS = sCmap[x];
        for (int y : candI) if (y > x && (rowI[y >>> 6] >>> y & 1) != 0) markI[y] = st;
        for (int y : candS) if ((rowS[y >>> 6] >>> y & 1) != 0) markS[y] = st;
        boolean one = pat.length == 1;
        int top = fault.equals("biub") ? l - 1 : l;
        // first pass: BiUB of every candidate, and the sizes of its list
        for (int i = 0; i < e.n; i++) {
            int s = e.seq[i], end = sOff[s + 1], f = e.pos[e.off[i]];
            long v = slSum.length > e.sl[i] + top && top < e.slLen[i] ? slSum[e.sl[i] + top] : 0;
            for (int j = e.off[i]; j < e.off[i + 1]; j++) {
                int p = e.pos[j], t = tid[p];
                long vi = -1;
                for (int q = p + 1; q < end && tid[q] == t; q++) {
                    int y = id[q];
                    if (markI[y] != st) continue;
                    cntTup[0][y]++;
                    if (lastSeq[0][y] == i) continue;
                    lastSeq[0][y] = i;
                    cntSeq[0][y]++;
                    if (vi < 0) vi = one && j > e.off[i] ? topSum(e.sl[i], e.slLen[i], e.first[j], top + 1) : v;
                    acc[0][y] += vi;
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
                    if (acc[k][y] >= need) {
                        keep[nk++] = y;
                        kids.add(slot[k][y] = new Eul(cntSeq[k][y], cntTup[k][y], one && k == 0));
                    }
                }
                acc[k][y] = 0; cntSeq[k][y] = 0; cntTup[k][y] = 0; lastSeq[k][y] = -1;
            }
            out[k] = Arrays.copyOf(keep, nk);
        }
        // second pass: the lists of the candidates kept
        if (!kids.isEmpty()) for (int i = 0; i < e.n; i++) {
            int s = e.seq[i], end = sOff[s + 1];
            if (out[0].length > 0) for (int j = e.off[i]; j < e.off[i + 1]; j++) {
                int p = e.pos[j], t = tid[p];
                for (int q = p + 1; q < end && tid[q] == t; q++) {
                    Eul c = slot[0][id[q]];
                    if (c != null) addTuple(c, e, i, q, e.u[j] + ut[q], one ? e.first[j] : -1, one && j > e.off[i]);
                }
            }
            if (out[1].length > 0) {
                int j = e.off[i], f = e.pos[j];
                int q = f + 1;
                while (q < end && tid[q] == tid[f]) q++;
                long best = -1;
                for (; q < end; q++) {
                    while (j < e.off[i + 1] && tid[e.pos[j]] < tid[q]) best = Math.max(best, e.u[j++]);
                    Eul c = slot[1][id[q]];
                    if (c != null) addTuple(c, e, i, q, best + ut[q], -1, false);
                }
            }
        }
        for (int k = 0; k < 2; k++) for (int y : out[k]) slot[k][y] = null;
        return out;
    }

    /** Appends a tuple of sequence e.seq[i] to a child list; its SL list is the parent's unless the first ending moved. */
    private void addTuple(Eul c, Eul e, int i, int p, long u, int first, boolean moved) {
        int s = e.seq[i];
        if (c.n == 0 || c.seq[c.n - 1] != s) {
            int k = c.n++;
            c.seq[k] = s;
            if (moved) {
                int start = slTop;
                pushSl(slPos, e.sl[i], e.sl[i] + e.slLen[i], first);
                c.sl[k] = start; c.slLen[k] = slTop - start;
            } else { c.sl[k] = e.sl[i]; c.slLen[k] = e.slLen[i]; }
        }
        c.pos[c.tuples] = p; c.u[c.tuples] = u;
        if (c.first != null) c.first[c.tuples] = first;
        c.off[c.n] = ++c.tuples;
    }

    // ---- join kernel ----
    private int[] joinAll(int[][] pat, int l, Eul e, int x, int[] cand, boolean sExt, List<Eul> kids) {
        long[] row = sExt ? sCmap[x] : iCmap[x];
        long need = exact.need(l + 1);
        int top = fault.equals("biub") ? l - 1 : l;
        int[] keep = new int[cand.length];
        int nk = 0;
        for (int y : cand) {
            if (!sExt && y <= x || (row[y >>> 6] >>> y & 1) == 0) continue;
            int nS = 0, nT = 0;
            long sum = 0;
            for (int pass = 0; pass < 2; pass++) {
                Eul c = pass == 0 ? null : new Eul(nS, nT, pat.length == 1 && !sExt);
                int i = 0, k = iSeqOff[y], kEnd = iSeqOff[y + 1];
                while (i < e.n && k < kEnd) {
                    int a = e.seq[i], b = iSeq[k];
                    if (a < b) { i = gallop(e.seq, i, e.n, b); continue; }
                    if (b < a) { k = gallop(iSeq, k, kEnd, a); continue; }
                    int j = e.off[i], jEnd = e.off[i + 1], q = iPosOff[k], qEnd = iPosOff[k + 1];
                    boolean hit = false;
                    if (sExt) {
                        long best = -1;
                        for (; q < qEnd; q++) {
                            int p = iPos[q];
                            while (j < jEnd && tid[e.pos[j]] < tid[p]) best = Math.max(best, e.u[j++]);
                            if (best < 0) continue;
                            if (pass == 0) { nT++; if (!hit) sum += top < e.slLen[i] ? slSum[e.sl[i] + top] : 0; }
                            else addTuple(c, e, i, p, best + ut[p], -1, false);
                            hit = true;
                        }
                    } else {
                        while (j < jEnd && q < qEnd) {
                            int ta = tid[e.pos[j]], p = iPos[q];
                            if (ta < tid[p]) { j++; continue; }
                            if (tid[p] < ta) { q++; continue; }
                            boolean one = pat.length == 1, moved = one && j > e.off[i];
                            if (pass == 0) {
                                nT++;
                                if (!hit) sum += moved ? topSum(e.sl[i], e.slLen[i], e.first[j], top + 1)
                                        : top < e.slLen[i] ? slSum[e.sl[i] + top] : 0;
                            } else addTuple(c, e, i, p, e.u[j] + ut[p], one ? e.first[j] : -1, moved);
                            hit = true;
                            j++; q++;
                        }
                    }
                    if (hit && pass == 0) nS++;
                    i++; k++;
                }
                if (pass == 0) {
                    if (nS == 0) break;
                    candidates++;
                    if (trace != null) trace.candidate(named(extend(pat, y, sExt)), (double) sum / (l + 1));
                    if (sum < need) break;
                } else { keep[nk++] = y; kids.add(c); }
            }
        }
        return Arrays.copyOf(keep, nk);
    }

    /** First index in [i, n) whose value is at least v; a[i] < v. */
    private static int gallop(int[] a, int i, int n, int v) {
        int step = 1, lo = i;
        while (i + step < n && a[i + step] < v) { lo = i + step; step <<= 1; }
        int hi = Math.min(n, i + step);
        while (lo + 1 < hi) { int m = (lo + hi) >>> 1; if (a[m] < v) lo = m; else hi = m; }
        return hi;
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

    private String text(int[][] pat) { return format(named(pat)); }

    /** The notation of the pattern dumps: item ids, itemsets in parentheses. */
    static String format(int[][] pat) {
        StringBuilder b = new StringBuilder("<");
        for (int[] e : pat) {
            b.append('(');
            for (int j = 0; j < e.length; j++) b.append(j > 0 ? "," : "").append(e[j]);
            b.append(')');
        }
        return b.append('>').toString();
    }
}
