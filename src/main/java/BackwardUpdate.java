// SPDX-License-Identifier: MIT
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import it.unimi.dsi.fastutil.ints.IntArrayList;

/**
 * Exact batch update of the high average-utility sequential patterns under the mixed append model, by an anchored
 * backward search over the touched and new sequences only. State kept between batches: the result set H with the
 * utility of each pattern, and the sequences themselves in prefix encoding (ids, utilities, itemset index and prefix
 * utility per position; the positions of a stored sequence never change under an append). No candidate tree is kept.
 *
 * <p>One batch:
 * <ol>
 *   <li>append the parts of the batch; a(S') is the first new position (0 for a new sequence); U_delta is the
 *       utility added;</li>
 *   <li>for every pattern of H, the exact increase du(alpha) = sum over touched and new sequences of
 *       max(0, anchored utility - old utility); keep alpha when u(alpha) + du(alpha) reaches |alpha| * xi * totalU';</li>
 *   <li>anchored backward search: grow patterns from their last item, by prepending an item to the first itemset
 *       (type I, the item precedes every item of that itemset) or as a new first itemset (type S). A node enters the
 *       candidate set when the sum of its anchored utilities exceeds xi * |sigma| * U_delta, and is extended only when
 *       the anchored bound B(sigma) exceeds xi * U_delta and xi * (|sigma| + 1) <= 1. B(sigma) is the sum over
 *       sequences of max over start positions k of a term in u, the largest anchored utility starting at k, pre[k],
 *       Mx(k), the largest single-position utility before k, and k. Bound "pair" (the earlier arm): the term is
 *       min{(u + pre[k]) / (|sigma| + 1), max(u / |sigma|, Mx(k))}. Bound "least": the term is
 *       {@link #leastBound}, max over 1 <= r <= k of (u + min(pre[k], r * Mx(k))) / (|sigma| + r), which never exceeds
 *       the pair term;</li>
 *   <li>a candidate not in H whose exact increase exceeds xi * |alpha| * U_delta is promoted when its utility over the
 *       whole database, read from the single-item index on the untouched part, reaches the threshold.</li>
 * </ol>
 * Batch 0 (empty database) is the same search with non-strict comparisons, which makes it a full mining.
 *
 * <p>A sum over sequences of rounded nonnegative quotients carries a relative error up to about m * 2^-53 for m
 * sequences, so comparisons that decide pruning lower the threshold by a relative {@link #slackFor}, which exceeds
 * that error: rounding can only enlarge the set of nodes visited. The length test xi * (|sigma| + 1) <= 1, the
 * common-length bound and every membership test compare integers ({@link ExactThreshold}).
 *
 * <p>Two further bounds and one further mode:
 * <ul>
 *   <li>bound "common": where the least sum passes, the node is extended only if some common number r of added items
 *       satisfies h_r >= (|sigma| + r) * threshold, h_r being the sum over sequences of the largest
 *       u + min(pre[k], r * Mx(k)) over the starts k >= r ({@link CommonBound});</li>
 *   <li>{@link #scratch}: the same backward search over a database given whole, with no previous result and no
 *       anchored utilities; a new object mines the accumulated database at every batch.</li>
 * </ul>
 */
public class BackwardUpdate {
    static final long NEG = Long.MIN_VALUE / 4;
    /** Relative slack of a comparison with a sum of m rounded quotients. */
    static double slackFor(long m) { return Math.max(1e-12, (m + 8) * 0x1p-52); }
    /** {@link #slackFor} of the stored sequences, set for every batch. */
    private double slack;
    /** Largest pattern length whose threshold does not exceed the total utility, floor(1 / xi), exact; set for every batch. */
    private long maxLen;

    /** Fault injections for the self-check: "stale" (stored values of H not updated), "noTypeI" (no type-I
     *  extensions), "noStep4" (untouched part not read for promoted patterns). Empty for the real algorithm. */
    public final String fault;
    public final double xi;
    /** Self-check only: refuse a pattern generated twice in one batch (keeps every key; off on large data). */
    public boolean checkDuplicates = false;
    /** Node budget per batch; past it the batch stops with {@link BudgetExceeded}. */
    public long maxNodes = Long.MAX_VALUE;
    /** "batch": the anchored search pruned against xi * U_delta (the algorithm). "global": the control in the style
     *  of BSPinc, the same backward search pruned against the threshold of the whole database xi * totalU', so every
     *  node carries the entries of untouched sequences too; a node with no anchored entry is dropped (its utility and
     *  that of every extension did not change). */
    public String pruning = "batch";
    /** "pair": the two-component bound of the earlier arm; "least": {@link #leastBound}, evaluated only at nodes
     *  where the pair bound passes the extension test; "least-eager": {@link #leastBound} at every node (checks and
     *  probes only); "common": "least", then {@link CommonBound} at nodes where the least sum passes. */
    public String bound = "pair";
    private boolean least, eager;
    private CommonBound common;
    /** Mine the batch as a whole database: no previous result, no anchored utilities (one call per object). */
    public boolean scratch = false;
    /** Cross-check every candidate of the global pruning against the per-sequence dynamic programme (self-check only;
     *  off in timed runs). */
    public boolean selfCheck = true;
    /** Phase times of the last batch (System.nanoTime, two reads per phase): maintenance = appending the parts of the
     *  batch to the store; search = updating H, the backward search and the promotions. */
    public long lastMaintNanos = -1, lastSearchNanos = -1;
    private long tSearchStart;

    public static final class BudgetExceeded extends RuntimeException {
        BudgetExceeded(long n) { super("node budget exceeded: " + n + " nodes"); }
    }

    // ---- prefix-encoded store ----
    private final Map<Integer, Integer> keyToIdx = new HashMap<>();
    private final List<int[]> ids = new ArrayList<>();
    private final List<long[]> uts = new ArrayList<>();
    private final List<int[]> tids = new ArrayList<>();
    private final List<long[]> pres = new ArrayList<>();
    private final List<long[]> pmxs = new ArrayList<>();       // largest utility of a position before each position
    private final List<int[]> isetStart = new ArrayList<>();   // start position of each itemset
    private final IntArrayList lens = new IntArrayList();
    private final IntArrayList nIsets = new IntArrayList();
    private final List<IntArrayList> itemSeqs = new ArrayList<>(); // item -> sequences holding it (each once)
    private long totalU = 0;
    /** The exact threshold tests of the current batch (see ExactThreshold). */
    private ExactThreshold exact;

    // ---- result set H: pattern key -> {pattern, utility} ----
    private final Map<String, Object[]> H = new LinkedHashMap<>();

    // ---- per-batch state ----
    private int[] aPos;            // first new position of each sequence of the batch (indexed by store index)
    private int[] aIset;
    private IntArrayList batchSeqs;
    private long uDelta;
    private Set<String> visitedThisBatch;

    // ---- counters of the last batch ----
    public long nodes, expanded, candidates, cSize, promoted, demoted, kept, keptByOldValue, step4Reads, hSizeBefore;
    /** Nodes at which the least sum was computed (bound "least"). */
    public long leastNodes;
    public long anchoredChecks;        // anchored values cross-checked against the per-sequence dynamic programme
    public long scanned, scannedUntouched; // positions read by the extension scans (and root scans), all / untouched
    public long untouchedEntries;      // node entries in sequences outside the batch (global pruning only)
    public long noAnchorDropped;       // children dropped for having no anchored entry (global pruning only)

    public BackwardUpdate(double xi, String fault) {
        this.xi = xi;
        this.fault = fault == null ? "" : fault;
    }

    public Map<String, Long> result() {
        Map<String, Long> out = new LinkedHashMap<>();
        for (Map.Entry<String, Object[]> e : H.entrySet()) out.put(e.getKey(), (Long) e.getValue()[1]);
        return out;
    }

    public long totalUtility() { return totalU; }

    // ------------------------------------------------------------------------------------------------------------
    public void processBatch(List<Sequence> batch, int batchId) {
        long t0 = System.nanoTime();
        processBatchPhases(batch, batchId);
        long t2 = System.nanoTime();
        lastMaintNanos = tSearchStart - t0;
        lastSearchNanos = t2 - tSearchStart;
    }

    private void processBatchPhases(List<Sequence> batch, int batchId) {
        nodes = expanded = candidates = cSize = promoted = demoted = kept = keptByOldValue = step4Reads = leastNodes = 0;
        anchoredChecks = scanned = scannedUntouched = untouchedEntries = noAnchorDropped = 0;
        hSizeBefore = H.size();
        if (!bound.equals("pair") && !bound.equals("least") && !bound.equals("least-eager") && !bound.equals("common"))
            throw new IllegalArgumentException("bound pair|least|least-eager|common: " + bound);
        if (bound.equals("common") && !pruning.equals("global"))
            throw new IllegalArgumentException("bound common is tested against the threshold of the whole database: pruning global");
        if (scratch && (!ids.isEmpty() || !pruning.equals("global")))
            throw new IllegalStateException("scratch mines one database per object, with pruning global");
        least = bound.equals("least") || bound.equals("common");
        common = bound.equals("common") ? new CommonBound() : null;
        eager = bound.equals("least-eager");
        // 1. append
        Map<Integer, List<Sequence>> parts = new LinkedHashMap<>();
        for (Sequence s : batch) parts.computeIfAbsent(s.sid, k -> new ArrayList<>()).add(s);
        batchSeqs = new IntArrayList();
        Map<Integer, int[]> firstNew = new HashMap<>();
        uDelta = 0;
        for (Map.Entry<Integer, List<Sequence>> e : parts.entrySet()) {
            Integer idx = keyToIdx.get(e.getKey());
            if (idx == null) {
                idx = ids.size();
                keyToIdx.put(e.getKey(), idx);
                ids.add(new int[0]); uts.add(new long[0]); tids.add(new int[0]); pres.add(new long[0]); pmxs.add(new long[0]);
                isetStart.add(new int[0]); lens.add(0); nIsets.add(0);
            }
            firstNew.put(idx, new int[]{lens.getInt(idx), nIsets.getInt(idx)});
            for (Sequence part : e.getValue()) uDelta += append(idx, part);
            batchSeqs.add((int) idx);
        }
        totalU += uDelta;
        tSearchStart = System.nanoTime();
        aPos = new int[ids.size()];
        aIset = new int[ids.size()];
        Arrays.fill(aPos, Integer.MAX_VALUE);
        for (Map.Entry<Integer, int[]> e : firstNew.entrySet()) {
            aPos[e.getKey()] = e.getValue()[0];
            aIset[e.getKey()] = e.getValue()[1];
        }
        final boolean first = batchId == 0 || totalU == uDelta;
        final double thr = xi * totalU;                       // pruning only, loosened by slack
        exact = new ExactThreshold(xi, totalU);              // every membership test
        slack = slackFor(ids.size());
        maxLen = exact.denominator().divide(exact.numerator()).min(java.math.BigInteger.valueOf(Integer.MAX_VALUE)).longValue();
        final double minDelta = xi * uDelta;

        // index: item -> batch sequences holding it at a new position
        Map<Integer, IntArrayList> newItemSeqs = new HashMap<>();
        for (int s : batchSeqs) {
            int[] id = ids.get(s);
            Set<Integer> seen = new HashSet<>();
            for (int p = aPos[s]; p < lens.getInt(s); p++) {
                if (seen.add(id[p])) newItemSeqs.computeIfAbsent(id[p], k -> new IntArrayList()).add(s);
            }
        }

        // 2. update H
        Map<String, Object[]> next = new LinkedHashMap<>();
        for (Map.Entry<String, Object[]> e : H.entrySet()) {
            int[][] pat = (int[][]) e.getValue()[0];
            long uOld = (Long) e.getValue()[1];
            int len = length(pat);
            if (exact.meets(uOld, len)) keptByOldValue++;
            long du = 0;
            int[] lastEl = pat[pat.length - 1];
            IntArrayList cand = newItemSeqs.get(lastEl[lastEl.length - 1]);
            if (cand != null) {
                for (int s : cand) {
                    long[] r = dp(pat, s);
                    if (r[1] > r[0]) du += r[1] - Math.max(r[0], 0);
                }
            }
            long uNew = fault.equals("stale") ? uOld : uOld + du;
            if (exact.meets(uOld + du, len)) {
                next.put(e.getKey(), new Object[]{pat, uNew});
                kept++;
            } else demoted++;
        }

        // 3. anchored backward search, and 4. promotion
        visitedThisBatch = new HashSet<>();
        if (pruning.equals("global")) {
            for (int item : new java.util.TreeSet<>(newItemSeqs.keySet())) {
                NodeBuilder nb = new NodeBuilder();
                IntArrayList holders = itemSeqs.get(item);
                for (int s : holders) {
                    boolean inBatch = aPos[s] != Integer.MAX_VALUE;
                    if (!inBatch && fault.equals("noUntouched")) continue;
                    int[] id = ids.get(s);
                    long[] ut = uts.get(s);
                    int L = lens.getInt(s);
                    scanned += L;
                    if (!inBatch) scannedUntouched += L;
                    if (scratch) {
                        for (int p = 0; p < L; p++) if (id[p] == item) nb.add(s, p, ut[p]);
                        continue;
                    }
                    for (int p = 0; p < L; p++) if (id[p] == item) nb.add(s, p, ut[p], p >= aPos[s] ? ut[p] : NEG);
                }
                if (scratch) visitScratch(new int[][]{{item}}, nb.build(), thr, next);
                else visitGlobal(new int[][]{{item}}, nb.build(), thr, next);
            }
            H.clear();
            H.putAll(next);
            return;
        }
        Map<Integer, NodeBuilder> roots = new LinkedHashMap<>();
        for (int s : batchSeqs) {
            int[] id = ids.get(s);
            long[] ut = uts.get(s);
            scanned += lens.getInt(s) - aPos[s];
            for (int p = aPos[s]; p < lens.getInt(s); p++) {
                roots.computeIfAbsent(id[p], k -> new NodeBuilder()).add(s, p, ut[p]);
            }
        }
        for (Map.Entry<Integer, NodeBuilder> r : roots.entrySet()) {
            int[][] pat = {{r.getKey()}};
            visit(pat, r.getValue().build(), first, thr, minDelta, next);
        }
        H.clear();
        H.putAll(next);
    }

    /** Appends one part to sequence idx (new itemsets after its last one); returns the utility added. */
    private long append(int idx, Sequence part) {
        int oldLen = lens.getInt(idx), oldN = nIsets.getInt(idx);
        int add = 0;
        for (Itemset is : part.itemsets) add += is.items.size();
        int[] id = Arrays.copyOf(ids.get(idx), oldLen + add);
        long[] ut = Arrays.copyOf(uts.get(idx), oldLen + add);
        int[] td = Arrays.copyOf(tids.get(idx), oldLen + add);
        long[] pr = Arrays.copyOf(pres.get(idx), oldLen + add);
        long[] pm = Arrays.copyOf(pmxs.get(idx), oldLen + add);
        int[] st = Arrays.copyOf(isetStart.get(idx), oldN + part.itemsets.size());
        long run = oldLen == 0 ? 0 : pr[oldLen - 1] + ut[oldLen - 1];
        long runMax = oldLen == 0 ? 0 : Math.max(pm[oldLen - 1], ut[oldLen - 1]);
        Set<Integer> had = new HashSet<>();
        for (int p = 0; p < oldLen; p++) had.add(id[p]);
        int p = oldLen, t = oldN;
        long added = 0;
        for (Itemset is : part.itemsets) {
            st[t] = p;
            int prev = Integer.MIN_VALUE;
            for (ItemQ it : is.items) {
                if (it.id <= prev) throw new IllegalStateException("itemset not sorted by item id: " + it.id + " after " + prev);
                prev = it.id;
                id[p] = it.id; ut[p] = it.utility; td[p] = t; pr[p] = run; pm[p] = runMax;
                run += it.utility; added += it.utility; runMax = Math.max(runMax, it.utility);
                if (had.add(it.id)) {
                    while (itemSeqs.size() <= it.id) itemSeqs.add(null);
                    if (itemSeqs.get(it.id) == null) itemSeqs.set(it.id, new IntArrayList());
                    itemSeqs.get(it.id).add(idx);
                }
                p++;
            }
            t++;
        }
        ids.set(idx, id); uts.set(idx, ut); tids.set(idx, td); pres.set(idx, pr); pmxs.set(idx, pm); isetStart.set(idx, st);
        lens.set(idx, oldLen + add); nIsets.set(idx, t);
        return added;
    }

    // ------------------------------------------------------------------------------------------------------------
    /** Entries of a node: per sequence, start positions ascending, each with the largest anchored utility. */
    static final class Node {
        int[] seq, start; long[] u;
        long[] ua;                            // global pruning: largest anchored utility starting there (NEG if none)
    }

    static final class NodeBuilder {
        IntArrayList seq = new IntArrayList(), start = new IntArrayList();
        it.unimi.dsi.fastutil.longs.LongArrayList u = new it.unimi.dsi.fastutil.longs.LongArrayList();
        it.unimi.dsi.fastutil.longs.LongArrayList ua = new it.unimi.dsi.fastutil.longs.LongArrayList();
        boolean anyAnchored;
        void add(int s, int k, long v, long va) {
            add(s, k, v);
            ua.add(va);
            if (va > NEG) anyAnchored = true;
        }
        int segFrom = 0, curSeq = -1;
        boolean descending;
        void add(int s, int k, long v) {
            if (s != curSeq) { close(); curSeq = s; segFrom = seq.size(); }
            seq.add(s); start.add(k); u.add(v);
        }
        void close() {                       // the extension scan emits positions descending; store ascending
            if (descending && curSeq >= 0) {
                for (int i = segFrom, j = seq.size() - 1; i < j; i++, j--) {
                    int a = start.getInt(i); start.set(i, start.getInt(j)); start.set(j, a);
                    long b = u.getLong(i); u.set(i, u.getLong(j)); u.set(j, b);
                    if (!ua.isEmpty()) { long c = ua.getLong(i); ua.set(i, ua.getLong(j)); ua.set(j, c); }
                }
            }
        }
        Node build() {
            close();
            Node n = new Node();
            n.seq = seq.toIntArray(); n.start = start.toIntArray(); n.u = u.toLongArray();
            if (!ua.isEmpty()) n.ua = ua.toLongArray();
            return n;
        }
    }

    /**
     * The least backward bound: max over 1 <= r <= c of (v + min(p, r * m)) / (n + r), 0 when c = 0, for v >= 0, n >= 1
     * and 0 <= m <= p. The maximum is attained at r = 1, min(c, floor(p / m)) or min(c, ceil(p / m)): (v + r m) / (n + r)
     * is monotone in r while r m <= p, and (v + p) / (n + r) decreases once r m >= p. For m = 0 it is v / (n + 1).
     */
    public static double leastBound(long v, int n, long p, long m, int c) {
        int r = leastBoundR(v, n, p, m, c);
        return r == 0 ? 0 : (double) (v + Math.min(p, r * m)) / (n + r);
    }

    /** The r at which {@link #leastBound} is attained (0 when c = 0); ties go to the smallest r. */
    public static int leastBoundR(long v, int n, long p, long m, int c) {
        if (c <= 0) return 0;
        if (m == 0) return 1;
        long fl = p / m, cl = (p + m - 1) / m;
        int r2 = (int) Math.min(c, fl), r3 = (int) Math.min(c, cl);
        int best = 1;
        // compare (v + min(p, r m)) / (n + r) with the best so far exactly, by 128-bit cross-multiplication
        if (greater128(v + Math.min(p, r2 * m), n + best, v + Math.min(p, best * m), n + r2)) best = r2;
        if (greater128(v + Math.min(p, r3 * m), n + best, v + Math.min(p, best * m), n + r3)) best = r3;
        return best;
    }

    /** The two-component bound term of the earlier arm, min{(v + p) / (n + 1), max(v / n, m)}, as computed. */
    public static double pairBound(long v, int n, long p, long m) {
        return Math.min((double) (v + p) / (n + 1), Math.max((double) v / n, (double) m));
    }

    /** a * x > b * y for nonnegative a, b, x, y, without overflow. */
    static boolean greater128(long a, long x, long b, long y) {
        long h1 = Math.multiplyHigh(a, x), h2 = Math.multiplyHigh(b, y);
        if (h1 != h2) return h1 > h2;
        return Long.compareUnsigned(a * x, b * y) > 0;
    }

    /**
     * The bound term of one occurrence in the first pass over a node: the least term with "least-eager", the pair
     * term otherwise. With "least" the pair sum of a node decides the extension test unless it passes; only then is
     * the least sum computed ({@link #leastSum}). This is exact as computed: every division is correctly rounded and
     * so monotone in each argument, the least term never exceeds the pair term (BackwardBoundCheck, part 5), and the
     * per-sequence maxima and their sum, added in the same order, keep that order; a pair sum failing the test
     * therefore leaves the least sum failing it. BackwardUpdateCheck compares "least" with "least-eager".
     */
    private double term(long v, int len, long[] pre, long[] mx, int k) {
        return eager ? leastBound(v, len, pre[k], mx[k], k) : pairBound(v, len, pre[k], mx[k]);
    }

    /** The anchored bound of a node with the least term at every occurrence. */
    private double leastSum(Node node, int len) {
        double bound = 0;
        int n = node.seq.length;
        for (int i = 0; i < n; ) {
            int s = node.seq[i];
            double b = 0;
            long[] pre = pres.get(s), mx = pmxs.get(s);
            int j = i;
            for (; j < n && node.seq[j] == s; j++) b = Math.max(b, leastBound(node.u[j], len, pre[node.start[j]], mx[node.start[j]], node.start[j]));
            bound += b;
            i = j;
        }
        leastNodes++;
        return bound;
    }

    private void visit(int[][] pat, Node node, boolean first, double thr, double minDelta, Map<String, Object[]> next) {
        if (++nodes > maxNodes) throw new BudgetExceeded(maxNodes);
        int len = length(pat);
        String key = key(pat);
        if (checkDuplicates && !visitedThisBatch.add(key)) throw new IllegalStateException("pattern generated twice: " + key);
        double sumU = 0, bound = 0;
        int n = node.seq.length;
        for (int i = 0; i < n; ) {
            int s = node.seq[i];
            long best = 0;
            double b = 0;
            long[] pre = pres.get(s), mx = pmxs.get(s);
            int j = i;
            for (; j < n && node.seq[j] == s; j++) {
                long v = node.u[j];
                int k = node.start[j];
                best = Math.max(best, v);
                b = Math.max(b, term(v, len, pre, mx, k));
            }
            sumU += best;
            bound += b;
            i = j;
        }
        boolean accept = first ? sumU >= minDelta * len * (1 - slack) : sumU > minDelta * len * (1 - slack);
        if (accept) {
            candidates++;
            consider(pat, key, len, node, first, thr, minDelta, next);
        }
        boolean lenOk = len + 1 <= maxLen;
        if (least && lenOk && (first ? bound >= minDelta * (1 - slack) : bound > minDelta * (1 - slack)))
            bound = leastSum(node, len);
        boolean extend = (first ? bound >= minDelta * (1 - slack) : bound > minDelta * (1 - slack)) && lenOk;
        if (!extend) return;
        expanded++;
        Map<Long, NodeBuilder> children = new LinkedHashMap<>();
        for (int i = 0; i < n; ) {
            int s = node.seq[i];
            int j = i;
            while (j < n && node.seq[j] == s) j++;
            int[] id = ids.get(s), td = tids.get(s);
            long[] ut = uts.get(s);
            int e = j - 1;                    // entries i..j-1, start ascending
            long sMax = NEG, inMax = NEG;
            int curT = Integer.MAX_VALUE;
            scanned += node.start[j - 1];
            for (int p = node.start[j - 1] - 1; p >= 0; p--) {
                int tp = td[p];
                if (tp < curT) { sMax = Math.max(sMax, inMax); inMax = NEG; curT = tp; }
                while (e >= i && node.start[e] > p) {
                    if (td[node.start[e]] == tp) inMax = Math.max(inMax, node.u[e]);
                    else sMax = Math.max(sMax, node.u[e]);
                    e--;
                }
                if (sMax > NEG) child(children, id[p], false).add(s, p, ut[p] + sMax);
                if (inMax > NEG && !fault.equals("noTypeI")) child(children, id[p], true).add(s, p, ut[p] + inMax);
            }
            i = j;
        }
        for (Map.Entry<Long, NodeBuilder> c : children.entrySet()) {
            long ck = c.getKey();
            int item = (int) (ck >> 1);
            boolean typeI = (ck & 1) == 1;
            visit(prepend(pat, item, typeI), c.getValue().build(), first, thr, minDelta, next);
        }
    }

    /** The control: the same backward search pruned against the threshold of the whole database. */
    private void visitGlobal(int[][] pat, Node node, double thr, Map<String, Object[]> next) {
        if (++nodes > maxNodes) throw new BudgetExceeded(maxNodes);
        int len = length(pat);
        String key = key(pat);
        if (checkDuplicates && !visitedThisBatch.add(key)) throw new IllegalStateException("pattern generated twice: " + key);
        long sumAll = 0;
        double bound = 0;
        int n = node.seq.length;
        for (int i = 0; i < n; ) {
            int s = node.seq[i];
            long best = 0;
            double b = 0;
            long[] pre = pres.get(s), mx = pmxs.get(s);
            int j = i;
            for (; j < n && node.seq[j] == s; j++) {
                long v = node.u[j];
                int k = node.start[j];
                best = Math.max(best, v);
                b = Math.max(b, term(v, len, pre, mx, k));
            }
            if (aPos[s] == Integer.MAX_VALUE) untouchedEntries += j - i;
            sumAll += best;
            bound += b;
            i = j;
        }
        if ((double) sumAll >= thr * len * (1 - slack)) {
            candidates++;
            considerGlobal(pat, key, len, node, sumAll, thr, next);
        }
        boolean lenOk = len + 1 <= maxLen;
        if (least && lenOk && bound >= thr * (1 - slack)) bound = leastSum(node, len);
        boolean extend = bound >= thr * (1 - slack) && lenOk;
        if (!extend) return;
        if (common != null && !common.reaches(node, len, pres, pmxs, exact, maxLen)) return;
        expanded++;
        Map<Long, NodeBuilder> children = new LinkedHashMap<>();
        for (int i = 0; i < n; ) {
            int s = node.seq[i];
            int j = i;
            while (j < n && node.seq[j] == s) j++;
            int[] id = ids.get(s), td = tids.get(s);
            long[] ut = uts.get(s);
            int e = j - 1;
            long sMax = NEG, inMax = NEG, sMaxA = NEG, inMaxA = NEG;
            int curT = Integer.MAX_VALUE;
            scanned += node.start[j - 1];
            if (aPos[s] == Integer.MAX_VALUE) scannedUntouched += node.start[j - 1];
            for (int p = node.start[j - 1] - 1; p >= 0; p--) {
                int tp = td[p];
                if (tp < curT) {
                    sMax = Math.max(sMax, inMax); inMax = NEG;
                    sMaxA = Math.max(sMaxA, inMaxA); inMaxA = NEG;
                    curT = tp;
                }
                while (e >= i && node.start[e] > p) {
                    if (td[node.start[e]] == tp) { inMax = Math.max(inMax, node.u[e]); inMaxA = Math.max(inMaxA, node.ua[e]); }
                    else { sMax = Math.max(sMax, node.u[e]); sMaxA = Math.max(sMaxA, node.ua[e]); }
                    e--;
                }
                if (sMax > NEG) child(children, id[p], false).add(s, p, ut[p] + sMax, sMaxA > NEG ? ut[p] + sMaxA : NEG);
                if (inMax > NEG && !fault.equals("noTypeI"))
                    child(children, id[p], true).add(s, p, ut[p] + inMax, inMaxA > NEG ? ut[p] + inMaxA : NEG);
            }
            i = j;
        }
        for (Map.Entry<Long, NodeBuilder> c : children.entrySet()) {
            NodeBuilder b = c.getValue();
            if (!b.anyAnchored) { noAnchorDropped++; continue; }
            long ck = c.getKey();
            visitGlobal(prepend(pat, (int) (ck >> 1), (ck & 1) == 1), b.build(), thr, next);
        }
    }

    /** {@link #visitGlobal} without anchored utilities and without a previous result ({@link #scratch}). */
    private void visitScratch(int[][] pat, Node node, double thr, Map<String, Object[]> next) {
        if (++nodes > maxNodes) throw new BudgetExceeded(maxNodes);
        int len = length(pat);
        long sumAll = 0;
        double bound = 0;
        int n = node.seq.length;
        for (int i = 0; i < n; ) {
            int s = node.seq[i];
            long best = 0;
            double b = 0;
            long[] pre = pres.get(s), mx = pmxs.get(s);
            int j = i;
            for (; j < n && node.seq[j] == s; j++) {
                long v = node.u[j];
                best = Math.max(best, v);
                b = Math.max(b, term(v, len, pre, mx, node.start[j]));
            }
            sumAll += best;
            bound += b;
            i = j;
        }
        if (exact.meets(sumAll, len)) next.put(key(pat), new Object[]{pat, sumAll});
        if (len + 1 > maxLen || bound < thr * (1 - slack)) return;
        if (least && leastSum(node, len) < thr * (1 - slack)) return;
        if (common != null && !common.reaches(node, len, pres, pmxs, exact, maxLen)) return;
        expanded++;
        Map<Long, NodeBuilder> children = new LinkedHashMap<>();
        for (int i = 0; i < n; ) {
            int s = node.seq[i];
            int j = i;
            while (j < n && node.seq[j] == s) j++;
            int[] id = ids.get(s), td = tids.get(s);
            long[] ut = uts.get(s);
            int e = j - 1;
            long sMax = NEG, inMax = NEG;
            int curT = Integer.MAX_VALUE;
            scanned += node.start[j - 1];
            for (int p = node.start[j - 1] - 1; p >= 0; p--) {
                int tp = td[p];
                if (tp < curT) { sMax = Math.max(sMax, inMax); inMax = NEG; curT = tp; }
                while (e >= i && node.start[e] > p) {
                    if (td[node.start[e]] == tp) inMax = Math.max(inMax, node.u[e]);
                    else sMax = Math.max(sMax, node.u[e]);
                    e--;
                }
                if (sMax > NEG) child(children, id[p], false).add(s, p, ut[p] + sMax);
                if (inMax > NEG) child(children, id[p], true).add(s, p, ut[p] + inMax);
            }
            i = j;
        }
        for (Map.Entry<Long, NodeBuilder> c : children.entrySet()) {
            long ck = c.getKey();
            visitScratch(prepend(pat, (int) (ck >> 1), (ck & 1) == 1), c.getValue().build(), thr, next);
        }
    }

    /** Global pruning: the utility over the whole database is the sum of the node's entries; cross-check the batch
     *  sequences against the dynamic programme, then promote. */
    private void considerGlobal(int[][] pat, String key, int len, Node node, long sumAll, double thr,
                                Map<String, Object[]> next) {
        if (H.containsKey(key)) return;        // handled in step 2
        cSize++;
        for (int i = 0; selfCheck && i < node.seq.length; ) {
            int s = node.seq[i];
            long best = NEG, bestA = NEG;
            int j = i;
            for (; j < node.seq.length && node.seq[j] == s; j++) { best = Math.max(best, node.u[j]); bestA = Math.max(bestA, node.ua[j]); }
            if (aPos[s] != Integer.MAX_VALUE) {
                long[] r = dp(pat, s);
                anchoredChecks++;
                if (r[2] != best || r[1] != Math.max(bestA, 0)) throw new IllegalStateException("global entries of " + key
                        + " in sequence " + s + ": search " + best + "/" + bestA + ", dynamic programme " + Arrays.toString(r));
            }
            i = j;
        }
        if (exact.meets(sumAll, len)) {
            next.put(key, new Object[]{pat, sumAll});
            promoted++;
        }
    }

    private static NodeBuilder child(Map<Long, NodeBuilder> m, int item, boolean typeI) {
        return m.computeIfAbsent(((long) item << 1) | (typeI ? 1 : 0), k -> {
            NodeBuilder b = new NodeBuilder();
            b.descending = true;
            return b;
        });
    }

    /** A candidate: exact increase from the dynamic programme on its anchored sequences, then promotion. */
    private void consider(int[][] pat, String key, int len, Node node, boolean first, double thr, double minDelta,
                          Map<String, Object[]> next) {
        if (H.containsKey(key)) return;        // handled in step 2
        long du = 0, uTouched = 0;
        Set<Integer> anchored = new HashSet<>();
        for (int i = 0; i < node.seq.length; ) {
            int s = node.seq[i];
            long best = 0;
            int j = i;
            for (; j < node.seq.length && node.seq[j] == s; j++) best = Math.max(best, node.u[j]);
            long[] r = dp(pat, s);
            anchoredChecks++;
            if (r[1] != best) throw new IllegalStateException("anchored utility of " + key + " in sequence " + s
                    + ": search " + best + ", dynamic programme " + r[1]);
            if (r[2] != Math.max(Math.max(r[0], 0), r[1])) throw new IllegalStateException("decomposition fails for "
                    + key + " in sequence " + s + ": " + Arrays.toString(r));
            du += Math.max(0, r[1] - Math.max(r[0], 0));
            uTouched += r[2];
            anchored.add(s);
            i = j;
        }
        boolean inC = first ? du >= minDelta * len * (1 - slack) : du > minDelta * len * (1 - slack);
        if (!inC) return;
        cSize++;
        long u = uTouched;
        if (!fault.equals("noStep4")) {
            // the rest of the database: sequences holding every item of the pattern, read through the item index
            IntArrayList shortest = null;
            for (int[] el : pat) for (int it : el) {
                IntArrayList l = it < itemSeqs.size() ? itemSeqs.get(it) : null;
                if (l == null) return;
                if (shortest == null || l.size() < shortest.size()) shortest = l;
            }
            for (int s : shortest) {
                if (anchored.contains(s)) continue;
                step4Reads++;
                long[] r = dp(pat, s);
                u += Math.max(r[2], 0);
            }
        }
        if (exact.meets(u, len)) {
            next.put(key, new Object[]{pat, u});
            promoted++;
        }
    }

    /**
     * Dynamic programme on one stored sequence: {largest utility of an occurrence inside the old part (NEG if none),
     * largest utility of an anchored occurrence (0 if none), largest utility of any occurrence (NEG if none)}.
     * The old part is the itemsets before aIset; a sequence outside the batch has no new part.
     */
    long[] dp(int[][] pat, int s) {
        int m = pat.length;
        int[] id = ids.get(s), st = isetStart.get(s);
        long[] ut = uts.get(s);
        int nI = nIsets.getInt(s), len = lens.getInt(s);
        int a = s < aIset.length && aPos[s] != Integer.MAX_VALUE ? aIset[s] : nI;
        long[] f = new long[m + 1];
        Arrays.fill(f, NEG);
        f[0] = 0;
        long uOld = a == 0 ? NEG : NEG, anch = 0;
        for (int t = 0; t < nI; t++) {
            if (t == a) uOld = f[m];
            int from = st[t], to = t + 1 < nI ? st[t + 1] : len;
            for (int j = m; j >= 1; j--) {
                if (f[j - 1] == NEG) continue;
                long w = match(pat[j - 1], id, ut, from, to);
                if (w < 0) continue;
                long c = f[j - 1] + w;
                if (j == m && t >= a) anch = Math.max(anch, c);
                if (c > f[j]) f[j] = c;
            }
        }
        if (a >= nI) uOld = f[m];
        return new long[]{uOld, anch, f[m]};
    }

    /** Utility of the itemset pattern el inside positions [from, to), or -1 if not contained (both sorted). */
    private static long match(int[] el, int[] id, long[] ut, int from, int to) {
        long w = 0;
        int p = from;
        for (int x : el) {
            while (p < to && id[p] < x) p++;
            if (p >= to || id[p] != x) return -1;
            w += ut[p++];
        }
        return w;
    }

    /**
     * The common-length test. For r >= 1 let h_r be the sum over the sequences of a node of the largest
     * v + min(P_k, r * M_k) over its starts k >= r (0 when there is none), v the utility stored with start k, P_k the
     * prefix utility and M_k the largest single utility before k. A proper backward extension by r items has utility at
     * most h_r, so a node none of whose h_r reaches (n + r) * threshold is not extended. All integers.
     */
    static final class CommonBound {
        /** Fault injections of the check: "early" (starts k >= r - 1), "uncapped" (r * M_k without the minimum). */
        String fault = "";
        /** Second pass values: h_r = c[r] + r * m[r], both as differences over r. */
        private long[] c = new long[64], m = new long[64];
        private int[] keep = new int[64];

        /** Fills h[1..R] and returns R = min(largest start, longest admissible length - n). */
        int fill(Node node, int n, List<long[]> pres, List<long[]> pmxs, long maxLen) {
            int R = 0, N = node.seq.length;
            for (int k : node.start) R = Math.max(R, k);
            if (fault.equals("early")) R++;
            R = (int) Math.min(R, maxLen - n);
            if (R <= 0) return 0;
            if (c.length < R + 2) { c = new long[Math.max(R + 2, 2 * c.length)]; m = new long[c.length]; }
            for (int i = 0; i < N; ) {
                int s = node.seq[i], j = i;
                while (j < N && node.seq[j] == s) j++;
                long[] pre = pres.get(s), mx = pmxs.get(s);
                // P and M do not decrease with the start, so a start counts only if no later one has as large a utility
                int nk = 0;
                long top = -1;
                if (keep.length < j - i) keep = new int[Math.max(j - i, 2 * keep.length)];
                for (int e = j - 1; e >= i; e--) if (node.u[e] > top) { top = node.u[e]; keep[nk++] = e; }
                if (nk == 1) {
                    int k = node.start[keep[0]];
                    add(node.u[keep[0]], pre[k], mx[k], 1, Math.min(R, reach(k)));
                } else {
                    // starts descending: on r in (next smaller start, this start] only the starts from this one up count
                    for (int r = 1, last = nk - 1; last >= 0 && r <= R; last--) {
                        int hi = Math.min(R, reach(node.start[keep[last]]));
                        for (; r <= hi; r++) {
                            long best = 0;
                            for (int q = 0; q <= last; q++) {
                                int k = node.start[keep[q]];
                                best = Math.max(best, node.u[keep[q]] + part(pre[k], mx[k], r));
                            }
                            c[r] += best; c[r + 1] -= best;
                        }
                    }
                }
                i = j;
            }
            return R;
        }

        private int reach(int k) { return fault.equals("early") ? k + 1 : k; }
        private long part(long p, long mx, int r) { return fault.equals("uncapped") ? r * mx : Math.min(p, r * mx); }

        /** Adds v + min(p, r * mx) for from <= r <= to. */
        private void add(long v, long p, long mx, int from, int to) {
            if (to < from) return;
            c[from] += v; c[to + 1] -= v;
            int f = mx == 0 || fault.equals("uncapped") ? to : (int) Math.min(to, p / mx);
            m[from] += mx; m[f + 1] -= mx;
            if (f < to) { c[f + 1] += p; c[to + 1] -= p; }
        }

        boolean reaches(Node node, int n, List<long[]> pres, List<long[]> pmxs, ExactThreshold t, long maxLen) {
            int R = fill(node, n, pres, pmxs, maxLen);
            boolean hit = false;
            long a = 0, b = 0;
            for (int r = 1; r <= R + 1; r++) {
                a += c[r]; b += m[r];
                c[r] = 0; m[r] = 0;
                if (!hit && r <= R && t.meets(a + r * b, n + r)) hit = true;
            }
            return hit;
        }

        /** h_1..h_R (index 0 unused), for the check. */
        long[] values(Node node, int n, List<long[]> pres, List<long[]> pmxs) {
            int R = fill(node, n, pres, pmxs, Integer.MAX_VALUE);
            long[] h = new long[R + 1];
            long a = 0, b = 0;
            for (int r = 1; r <= R + 1; r++) {
                a += c[r]; b += m[r];
                c[r] = 0; m[r] = 0;
                if (r <= R) h[r] = a + r * b;
            }
            return h;
        }
    }

    static int length(int[][] pat) {
        int n = 0;
        for (int[] el : pat) n += el.length;
        return n;
    }

    static int[][] prepend(int[][] pat, int item, boolean typeI) {
        if (typeI) {
            int[][] q = pat.clone();
            int[] el = new int[pat[0].length + 1];
            el[0] = item;
            System.arraycopy(pat[0], 0, el, 1, pat[0].length);
            q[0] = el;
            return q;
        }
        int[][] q = new int[pat.length + 1][];
        q[0] = new int[]{item};
        System.arraycopy(pat, 0, q, 1, pat.length);
        return q;
    }

    /** The pattern string of HAUSP_UB's output: <(a,b)(c)>. */
    static String key(int[][] pat) {
        StringBuilder sb = new StringBuilder("<");
        for (int[] el : pat) {
            sb.append('(');
            for (int i = 0; i < el.length; i++) { if (i > 0) sb.append(','); sb.append(el[i]); }
            sb.append(')');
        }
        return sb.append('>').toString();
    }

    /** Utility of a stored pattern over the whole database, recomputed from the definition (for the self-check). */
    long utilityFromDefinition(int[][] pat) {
        long u = 0;
        for (int s = 0; s < ids.size(); s++) {
            long[] r = dpWhole(pat, s);
            if (r[0] > 0) u += r[0];
        }
        return u;
    }

    private long[] dpWhole(int[][] pat, int s) {
        int m = pat.length;
        int[] id = ids.get(s), st = isetStart.get(s);
        long[] ut = uts.get(s);
        int nI = nIsets.getInt(s), len = lens.getInt(s);
        long[] f = new long[m + 1];
        Arrays.fill(f, NEG);
        f[0] = 0;
        for (int t = 0; t < nI; t++) {
            int from = st[t], to = t + 1 < nI ? st[t + 1] : len;
            for (int j = m; j >= 1; j--) {
                if (f[j - 1] == NEG) continue;
                long w = match(pat[j - 1], id, ut, from, to);
                if (w >= 0 && f[j - 1] + w > f[j]) f[j] = f[j - 1] + w;
            }
        }
        return new long[]{f[m]};
    }

    int[][] patternOf(String key) {
        Object[] v = H.get(key);
        return v == null ? null : (int[][]) v[0];
    }
}
