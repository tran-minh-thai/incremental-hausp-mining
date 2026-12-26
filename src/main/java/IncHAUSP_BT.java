// SPDX-License-Identifier: MIT
import it.unimi.dsi.fastutil.ints.Int2LongMap;
import it.unimi.dsi.fastutil.ints.Int2LongOpenHashMap;
import it.unimi.dsi.fastutil.ints.Int2ObjectMap;
import it.unimi.dsi.fastutil.ints.Int2ObjectOpenHashMap;
import it.unimi.dsi.fastutil.ints.IntArrayList;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/**
 * IncHAUSP-BT, the incremental miner with a stored backward tree. The tree is over the reversed sequences: a pattern
 * grows from its last item, so an append changes the entry of a pattern in a sequence only if the pattern's last item
 * occurs in the new part. The bounds are those of EHAUSM ({@link EhausmTruong2020} for the notation). A node keeps, over
 * the whole database, its utility, the sum twaub (upward rounded fixed point) and, for every item allowed after it, the
 * sum S_{l+1} (BiUB of the child times its length).
 *
 * <p>Batch: (1) the changed sequences are read in their old and new form and the difference is added to every stored node
 * they hold; (2) a node missing from the tree whose bounds now pass, a node without sums, and a node whose allowed set
 * gained an item are evaluated on the whole database, through the lists of their ancestors. A sum never recorded is zero
 * for an item that was allowed when the node was evaluated, and unknown otherwise, which is why a gained item forces the
 * evaluation.
 *
 * <p>Items enter the bounds once their AMUB1 reaches the threshold and stay; the sequences holding an item that enters
 * count as changed. A child whose sum falls below the threshold leaves the tree, and its sum stays with its parent.
 *
 * <p>With {@link #cap} > 0 the tree may hold at most cap nodes and sums per stored item occurrence. Passing it drops the
 * tree, and the batch is mined again by {@link EhausmTruong2020} on the stored database; the tree is built again at the
 * first batch after a result with no more patterns than that limit.
 */
public final class IncHAUSP_BT {
    public final double xi;
    /** The sequences in their own order, for comparison: an append then changes the bounds of every pattern of the sequence. */
    public boolean forward = false;
    /** Nodes and sums allowed per stored item occurrence; 0: no limit. */
    public double cap = 0;
    public boolean collect = false, remined;
    /** With {@link #collect}: takes the patterns of a batch that is mined again; see {@link EhausmTruong2020#sink}. */
    public java.util.function.ObjLongConsumer<String> sink = null;
    public long stored, size;
    private long minedCount = 0;
    private EhausmTruong2020 mined;
    private static final class Full extends RuntimeException { Full() { super(null, null, false, false); } }
    /** Fault injections: "old" (old form not subtracted), "gain" (gained items ignored), "enter" (holders of an entering item not re-read),
     * "cap" (the size tested only when an evaluation starts, without the sums the differences add), "kids" (a child whose
     * extension the new sums of its parent leave out stays). */
    public String fault = "";
    /** When set, called once the batch is in the store; from then on the list given to {@link #processBatch} is not read. */
    public Runnable onLoaded = null;
    public long lastMaintNanos, lastDeltaNanos, lastFullNanos;
    /** fullNodes: the nodes evaluated; newNodes of them were not in the tree, sumNodes were and got new sums, the rest are ancestors passed. */
    public long nodes, tracked, fullNodes, newNodes, sumNodes, readDelta, readFull, evaluated;

    /** A sequence reversed, without the items outside the set in use. */
    private static final class View {
        int[] id, tid, ord; long[] ut, sufMax; int newEnd;
    }

    /** Per sequence holding a pattern: its endings with utilities, and its list of utilities by decreasing value. */
    private static final class Lst {
        int n, tuples;
        View[] v = new View[4];
        int[] off = new int[5], sl = new int[4], slLen = new int[4], pos = new int[8], first;
        long[] u = new long[8];
        Lst(boolean one) { if (one) first = new int[8]; }
        void open(View w, int s, int len) {
            if (n == v.length) {
                int c = 2 * n;
                v = Arrays.copyOf(v, c); off = Arrays.copyOf(off, c + 1); sl = Arrays.copyOf(sl, c); slLen = Arrays.copyOf(slLen, c);
            }
            v[n] = w; sl[n] = s; slLen[n] = len; n++;
            off[n] = tuples;
        }
        void add(int p, long util, int f) {
            if (tuples == pos.length) {
                int c = 2 * tuples;
                pos = Arrays.copyOf(pos, c); u = Arrays.copyOf(u, c);
                if (first != null) first = Arrays.copyOf(first, c);
            }
            pos[tuples] = p; u[tuples] = util;
            if (first != null) first[tuples] = f;
            off[n] = ++tuples;
        }
    }

    static final class Node {
        final int item; final boolean s;
        long u, tw;
        Int2LongOpenHashMap acc;                // key 2 * item + kind (1: new itemset); null: not evaluated
        Int2LongOpenHashMap cold;               // the sums below the threshold; acc holds the others
        Int2ObjectOpenHashMap<Node> kids;
        int[] allowI, allowS;                   // sets the sums were taken over; null at a root: every item
        int[] keepI, keepS; int keepAt = -1, needAt = -1; boolean needs;
        Node(int item, boolean s) { this.item = item; this.s = s; }
    }

    // ---- store ----
    private final Map<Integer, Integer> keyToIdx = new HashMap<>();
    private final List<int[]> ids = new ArrayList<>(), tids = new ArrayList<>();
    private final List<long[]> uts = new ArrayList<>();
    private final List<View> view = new ArrayList<>();
    private long[] allMax = new long[1024], am = new long[1024];
    private int[] stampA = new int[1024];
    boolean[] inUse = new boolean[1024];
    private IntArrayList[] holders = new IntArrayList[1024];
    private int stampNo, batchNo;
    private long totalU;
    final Int2ObjectOpenHashMap<Node> roots = new Int2ObjectOpenHashMap<>();
    // ---- thresholds of the batch ----
    private ExactThreshold exact;
    private long[] need = new long[8];
    private long twNeed;
    // ---- scratch ----
    private long[] slSum = new long[1 << 16];
    private int[] slPos = new int[1 << 16];
    private int slTop;
    private final long[][] acc = {new long[1024], new long[1024]};
    private final int[][] mark = {new int[1024], new int[1024]}, seen = {new int[1024], new int[1024]};
    private final Lst[][] slot = {new Lst[1024], new Lst[1024]};
    private int markNo, seenNo;
    private final IntArrayList hit = new IntArrayList();

    public IncHAUSP_BT(double xi) { this.xi = xi; }

    public RunResult processBatch(List<Sequence> batch, int b) {
        long t0 = System.nanoTime();
        added = nodes = tracked = fullNodes = newNodes = sumNodes = readDelta = readFull = evaluated = 0;
        batchNo++;
        // ---- store ----
        Map<Integer, Integer> from = new java.util.LinkedHashMap<>();
        for (Sequence part : batch) {
            Integer k = keyToIdx.get(part.sid);
            if (k == null) {
                k = ids.size();
                keyToIdx.put(part.sid, k);
                ids.add(new int[0]); tids.add(new int[0]); uts.add(new long[0]); view.add(null);
                if (k >= allMax.length) allMax = Arrays.copyOf(allMax, 2 * k);
            }
            from.putIfAbsent(k, ids.get(k).length);
            append(k, part);
        }
        exact = new ExactThreshold(xi, totalU);
        for (int l = 1; l < need.length; l++) need[l] = Math.max(1, exact.need(l));
        twNeed = (long) Math.floor(xi * totalU * (1 - 1e-9) * 65536);
        // ---- items that enter the set in use, and the sequences whose view changes ----
        Map<Integer, View> old = new java.util.LinkedHashMap<>();
        for (int s : from.keySet()) old.put(s, view.get(s));
        java.util.Set<Integer> whole = new java.util.HashSet<>();
        for (int i = 0; i < am.length; i++) if (!inUse[i] && am[i] >= need[1]) {
            inUse[i] = true;
            if (!fault.equals("enter")) for (int s : holders[i]) { old.putIfAbsent(s, view.get(s)); whole.add(s); }
        }
        for (int s : old.keySet()) view.set(s, build(s, whole.contains(s) ? 0 : from.get(s)));
        if (onLoaded != null) onLoaded.run();
        long t1 = System.nanoTime();
        // ---- 1. differences ----
        Int2ObjectOpenHashMap<IntArrayList> at = new Int2ObjectOpenHashMap<>();
        for (int s : old.keySet()) {
            View v = view.get(s);
            seenNo++;
            for (int p = 0; p < v.newEnd; p++) if (seen[0][v.id[p]] != seenNo) {
                seen[0][v.id[p]] = seenNo;
                if (!roots.containsKey(v.id[p])) continue;
                IntArrayList l = at.get(v.id[p]);
                if (l == null) at.put(v.id[p], l = new IntArrayList());
                l.add(s);
            }
        }
        for (Int2ObjectMap.Entry<IntArrayList> e : at.int2ObjectEntrySet()) {
            slTop = 0;
            Lst nw = new Lst(true), od = new Lst(true);
            for (int s : e.getValue()) {
                rootEntry(nw, view.get(s), e.getIntKey());
                if (old.get(s) != null) rootEntry(od, old.get(s), e.getIntKey());
            }
            difference(roots.get(e.getIntKey()), 1, true, nw, od);
        }
        long t2 = System.nanoTime();
        // ---- 2. evaluations on the whole database ----
        remined = false; mined = null;
        limit = cap > 0 ? (long) (cap * stored) : Long.MAX_VALUE;
        try {
            if (minedCount > limit) throw new Full();
            if (!fault.equals("cap")) withinLimit();
            evaluations();
        } catch (Full e) {
            roots.clear();
            size = 0;
            remined = true;
            mined = new EhausmTruong2020(xi);
            mined.collect = collect;
            mined.sink = sink;
            List<Sequence> db = sequences();
            if (onLoaded != null) mined.onLoaded = () -> Experiment17Runner.empty(db);
            minedCount = mined.processBatch(db, b).hauspFound;
            lastMaintNanos = t1 - t0; lastDeltaNanos = t2 - t1; lastFullNanos = System.nanoTime() - t2;
            RunResult res = new RunResult();
            res.hauspFound = minedCount;
            res.numCand = mined.candidates;
            return res;
        }
        minedCount = 0;
        long found = 0;
        for (Node r : roots.values()) found += count(r, 1);
        size = tracked + nodes;
        long t3 = System.nanoTime();
        lastMaintNanos = t1 - t0; lastDeltaNanos = t2 - t1; lastFullNanos = t3 - t2;
        RunResult res = new RunResult();
        res.hauspFound = found;
        res.numCand = evaluated;
        return res;
    }

    private long limit, added;

    /** The size of the tree at the start of the batch plus every node and sum added since; removals are not subtracted. */
    private void withinLimit() {
        if (size + (fault.equals("cap") ? 0 : added) + evaluated + fullNodes > limit) throw new Full();
    }

    private List<Sequence> sequences() {
        List<Sequence> db = new ArrayList<>(ids.size());
        for (Map.Entry<Integer, Integer> k : keyToIdx.entrySet()) {
            int[] id = ids.get(k.getValue()), td = tids.get(k.getValue());
            long[] ut = uts.get(k.getValue());
            Sequence q = new Sequence(k.getKey());
            Itemset is = new Itemset();
            for (int p = 0; p < id.length; p++) {
                if (p > 0 && td[p] != td[p - 1]) { q.addItemset(is); is = new Itemset(); }
                is.items.add(new ItemQ(id[p], (int) ut[p], ut[p]));
            }
            q.addItemset(is);
            db.add(q);
        }
        return db;
    }

    private void evaluations() {
        for (int i = 0; i < am.length; i++) {
            if (!inUse[i]) continue;
            Node r = roots.get(i);
            if (am[i] < need[1]) { if (r != null) roots.remove(i); continue; }
            if (r != null && !needs(r, 1, null, null)) continue;
            slTop = 0;
            Lst f = new Lst(true);
            for (int s : holders[i]) { rootEntry(f, view.get(s), i); readFull += view.get(s).id.length; }
            boolean made = r == null;
            if (made) roots.put(i, r = new Node(i, true));
            evaluate(r, 1, true, f, null, null, made);
        }
    }

    private void append(int s, Sequence part) {
        int old = ids.get(s).length, add = 0, maxId = 0;
        long big = allMax[s];
        for (Itemset e : part.itemsets) for (ItemQ q : e.items) { add++; big = Math.max(big, q.utility); maxId = Math.max(maxId, q.id); }
        if (maxId >= am.length) {
            int c = Math.max(maxId + 1, 2 * am.length);
            am = Arrays.copyOf(am, c); stampA = Arrays.copyOf(stampA, c); inUse = Arrays.copyOf(inUse, c); holders = Arrays.copyOf(holders, c);
            for (int k = 0; k < 2; k++) {
                acc[k] = Arrays.copyOf(acc[k], c); mark[k] = Arrays.copyOf(mark[k], c); seen[k] = Arrays.copyOf(seen[k], c); slot[k] = Arrays.copyOf(slot[k], c);
            }
        }
        int[] id = Arrays.copyOf(ids.get(s), old + add), td = Arrays.copyOf(tids.get(s), old + add);
        long[] ut = Arrays.copyOf(uts.get(s), old + add);
        stampNo++;
        long up = big - allMax[s];
        for (int p = 0; p < old; p++) if (stampA[id[p]] != stampNo) { stampA[id[p]] = stampNo; am[id[p]] += up; }
        int p = old, t = old == 0 ? 0 : td[old - 1] + 1;
        for (Itemset e : part.itemsets) {
            int prev = -1;
            for (ItemQ q : e.items) {
                if (q.id <= prev) throw new IllegalStateException("itemset not sorted by item id");
                prev = q.id;
                id[p] = q.id; td[p] = t; ut[p++] = q.utility;
                totalU += q.utility;
                stored++;
                if (stampA[q.id] != stampNo) {
                    stampA[q.id] = stampNo;
                    am[q.id] += big;
                    if (holders[q.id] == null) holders[q.id] = new IntArrayList();
                    holders[q.id].add(s);
                }
            }
            t++;
        }
        allMax[s] = big;
        ids.set(s, id); tids.set(s, td); uts.set(s, ut);
    }

    private View build(int s, int firstNew) {
        int[] a = ids.get(s), t = tids.get(s);
        long[] w = uts.get(s);
        int n = 0;
        for (int i : a) if (inUse[i]) n++;
        View v = new View();
        v.id = new int[n]; v.tid = new int[n]; v.ord = new int[n]; v.ut = new long[n]; v.sufMax = new long[n];
        int k = 0;
        for (int r = a.length - 1; r >= 0; r--) {
            int p = forward ? a.length - 1 - r : r;
            if (!inUse[a[p]]) continue;
            v.id[k] = a[p]; v.tid[k] = forward ? t[p] : -t[p]; v.ut[k++] = w[p];
            if (forward || p >= firstNew) v.newEnd = k;
        }
        long m = -1;
        long[] keys = new long[n];
        for (int q = n - 1; q >= 0; q--) { v.sufMax[q] = m; m = Math.max(m, v.ut[q]); keys[q] = ((1L << 40) - v.ut[q]) << 22 | q; }
        Arrays.sort(keys);
        for (int q = 0; q < n; q++) v.ord[q] = (int) (keys[q] & ((1 << 22) - 1));
        return v;
    }

    // ------------------------------------------------------------------------------------------------------- lists
    private void rootEntry(Lst l, View v, int x) {
        int f = 0;
        while (f < v.id.length && v.id[f] != x) f++;
        if (f == v.id.length) return;
        int start = slTop;
        push(v, v.ord, 0, v.ord.length, f);
        l.open(v, start, slTop - start);
        for (int p = f; p < v.id.length; p++) if (v.id[p] == x) l.add(p, v.ut[p], p);
    }

    private void push(View v, int[] src, int a, int b, int from) {
        if (slTop + (b - a) > slSum.length) {
            int cap = Math.max(slTop + (b - a), slSum.length + (slSum.length >> 1));
            slSum = Arrays.copyOf(slSum, cap);
            boolean same = src == slPos;
            slPos = Arrays.copyOf(slPos, cap);
            if (same) src = slPos;
        }
        long sum = 0;
        for (int q = a; q < b; q++) if (src[q] >= from) { sum += v.ut[src[q]]; slSum[slTop] = sum; slPos[slTop++] = src[q]; }
    }

    private long best(Lst e) {
        long u = 0;
        for (int i = 0; i < e.n; i++) {
            long b = 0;
            for (int j = e.off[i]; j < e.off[i + 1]; j++) b = Math.max(b, e.u[j]);
            u += b;
        }
        return u;
    }

    private long twaub(Lst e, int l) {
        long sum = 0;
        for (int i = 0; i < e.n; i++) {
            View v = e.v[i];
            int end = v.id.length;
            if (e.pos[e.off[i]] == end - 1) continue;
            double tm = (double) slSum[e.sl[i] + l] / (l + 1), rm = 0;
            for (int j = e.off[i]; j < e.off[i + 1]; j++) {
                int p = e.pos[j];
                long left = end - 1 - p, big = v.sufMax[p];
                if (left == 0) continue;
                rm = Math.max(rm, big * l > e.u[j] ? (double) (e.u[j] + left * big) / (l + left) : (double) (e.u[j] + big) / (l + 1));
            }
            sum += (long) Math.ceil(Math.min(tm, rm) * 65536) + 1;
        }
        return sum;
    }

    /** Adds sign * S_{l+1} of every sequence to the sums of the marked items that follow the pattern in it. */
    private void sums(Lst e, int l, boolean one, int x, boolean all, int sign) {
        int st = markNo;
        for (int i = 0; i < e.n; i++) {
            View v = e.v[i];
            int[] id = v.id, tid = v.tid;
            int end = id.length, f = e.pos[e.off[i]];
            long full = l < e.slLen[i] ? slSum[e.sl[i] + l] : 0;
            seenNo++;
            if (sign == 0) readFull += end - f; else readDelta += end - f;
            for (int j = e.off[i]; j < e.off[i + 1]; j++) {
                int p = e.pos[j];
                long w = -1;
                for (int q = p + 1; q < end && tid[q] == tid[p]; q++) {
                    int y = id[q];
                    if (!all && mark[0][y] != st || seen[0][y] == seenNo) continue;
                    seen[0][y] = seenNo;
                    if (w < 0) {
                        w = full;
                        if (one && j > e.off[i]) {
                            w = 0;
                            int k = l + 1;
                            for (int r = e.sl[i]; r < e.sl[i] + e.slLen[i] && k > 0; r++) if (slPos[r] >= e.first[j]) { w += v.ut[slPos[r]]; k--; }
                        }
                    }
                    if (acc[0][y] == 0) hit.add(2 * y);
                    acc[0][y] += sign < 0 ? -w : w;
                }
            }
            int q = f + 1;
            while (q < end && tid[q] == tid[f]) q++;
            for (; q < end; q++) {
                int y = id[q];
                if (!all && mark[1][y] != st || seen[1][y] == seenNo) continue;
                seen[1][y] = seenNo;
                if (acc[1][y] == 0) hit.add(2 * y + 1);
                acc[1][y] += sign < 0 ? -full : full;
            }
        }
    }

    /** Fills the lists of the children present in {@link #slot}. */
    private void project(Lst e, boolean one) {
        for (int i = 0; i < e.n; i++) {
            View v = e.v[i];
            int[] id = v.id, tid = v.tid;
            int end = id.length;
            for (int j = e.off[i]; j < e.off[i + 1]; j++) {
                int p = e.pos[j];
                for (int q = p + 1; q < end && tid[q] == tid[p]; q++) {
                    Lst c = slot[0][id[q]];
                    if (c == null) continue;
                    if (c.n == 0 || c.v[c.n - 1] != v) {
                        if (one && j > e.off[i]) {
                            int start = slTop;
                            push(v, slPos, e.sl[i], e.sl[i] + e.slLen[i], e.first[j]);
                            c.open(v, start, slTop - start);
                        } else c.open(v, e.sl[i], e.slLen[i]);
                    }
                    c.add(q, e.u[j] + v.ut[q], one ? e.first[j] : -1);
                }
            }
            int j = e.off[i], q = e.pos[j] + 1;
            while (q < end && tid[q] == tid[e.pos[j]]) q++;
            long best = -1;
            for (; q < end; q++) {
                while (j < e.off[i + 1] && tid[e.pos[j]] < tid[q]) best = Math.max(best, e.u[j++]);
                Lst c = slot[1][id[q]];
                if (c == null) continue;
                if (c.n == 0 || c.v[c.n - 1] != v) c.open(v, e.sl[i], e.slLen[i]);
                c.add(q, best + v.ut[q], -1);
            }
        }
    }

    private void markSets(Node n) {
        markNo++;
        if (n.allowS == null) return;
        for (int y : n.allowI) if (forward ? y > n.item : y < n.item) mark[0][y] = markNo;
        for (int y : n.allowS) mark[1][y] = markNo;
    }

    // --------------------------------------------------------------------------------------------- 1. differences
    private void difference(Node n, int l, boolean one, Lst nw, Lst od) {
        if (fault.equals("old") && l > 1) od = new Lst(one);
        n.u += best(nw) - best(od);
        n.tw += twaub(nw, l) - twaub(od, l);
        if (n.acc == null) return;
        lengths(l + 1);
        markSets(n);
        hit.clear();
        sums(nw, l, one, n.item, n.allowS == null, 1);
        sums(od, l, one, n.item, n.allowS == null, -1);
        for (int h : hit) {
            long d = acc[h & 1][h >> 1];
            acc[h & 1][h >> 1] = 0;
            if (d == 0) continue;
            if (n.acc.containsKey(h)) { n.acc.addTo(h, d); continue; }
            if (!n.cold.containsKey(h)) added++;
            if (n.cold.get(h) + d >= need[l + 1]) n.acc.put(h, n.cold.remove(h) + d);
            else n.cold.addTo(h, d);
        }
        if (n.kids == null || n.kids.isEmpty()) return;
        int top = slTop, size = n.kids.size(), c = 0;
        int[] key = new int[size];
        Lst[][] li = new Lst[2][size];
        for (Int2ObjectMap.Entry<Node> k : n.kids.int2ObjectEntrySet()) key[c++] = k.getIntKey();
        for (int r = 0; r < 2; r++) {
            for (int i = 0; i < size; i++) slot[key[i] & 1][key[i] >> 1] = li[r][i] = new Lst(one && (key[i] & 1) == 0);
            project(r == 0 ? nw : od, one);
            for (int i = 0; i < size; i++) slot[key[i] & 1][key[i] >> 1] = null;
        }
        for (int i = 0; i < size; i++) {
            if (li[0][i].n + li[1][i].n > 0) difference(n.kids.get(key[i]), l + 1, one && (key[i] & 1) == 0, li[0][i], li[1][i]);
            li[0][i] = li[1][i] = null;
        }
        slTop = top;
    }

    // --------------------------------------------------------------------------------------------- 2. evaluations
    private void lengths(int l) {
        if (l < need.length) return;
        int c = 2 * l;
        need = Arrays.copyOf(need, c);
        for (int i = l; i < c; i++) need[i] = Math.max(1, exact.need(i));
    }

    /** The allowed sets of the children: items whose sums reach the threshold. The other children leave the tree. */
    private void keep(Node n, int l) {
        if (n.keepAt == batchNo) return;
        n.keepAt = batchNo;
        lengths(l + 1);
        IntArrayList a = new IntArrayList(), b = new IntArrayList();
        for (it.unimi.dsi.fastutil.objects.ObjectIterator<Int2LongMap.Entry> it = n.acc.int2LongEntrySet().iterator(); it.hasNext(); ) {
            Int2LongMap.Entry e = it.next();
            int k = e.getIntKey();
            if (e.getLongValue() >= need[l + 1]) { ((k & 1) == 0 ? a : b).add(k >> 1); continue; }
            n.cold.put(k, e.getLongValue());
            it.remove();
            if (n.kids != null) n.kids.remove(k);
        }
        n.keepI = set(a, n.keepI); n.keepS = set(b, n.keepS);
    }

    private static int[] set(IntArrayList l, int[] before) {
        int[] r = l.toIntArray();
        Arrays.sort(r);
        return Arrays.equals(r, before) ? before : r;
    }

    private static boolean gains(int[] now, int[] was, int above, int below) {
        if (now == was) return false;
        for (int i = 0, j = 0; i < now.length; i++) {
            if (now[i] <= above) continue;
            if (now[i] >= below) return false;
            while (j < was.length && was[j] < now[i]) j++;
            if (j == was.length || was[j] != now[i]) return true;
        }
        return false;
    }

    private boolean stale(Node n, int[] allowI, int[] allowS) {
        if (n.acc == null) return true;
        if (fault.equals("gain") || allowS == null) return false;
        return gains(allowI, n.allowI, forward ? n.item : -1, forward ? Integer.MAX_VALUE : n.item) || gains(allowS, n.allowS, -1, Integer.MAX_VALUE);
    }

    /** Whether the node or one below it must be evaluated on the whole database. */
    private boolean needs(Node n, int l, int[] allowI, int[] allowS) {
        if (n.needAt == batchNo) return n.needs;
        n.needAt = batchNo;
        if (n.tw < twNeed) {
            n.acc = null; n.cold = null; n.kids = null;
            return n.needs = false;
        }
        if (stale(n, allowI, allowS)) return n.needs = true;
        keep(n, l);
        n.needs = false;
        for (Int2LongMap.Entry e : n.acc.int2LongEntrySet()) {
            Node k = n.kids == null ? null : n.kids.get(e.getIntKey());
            if (k == null || needs(k, l + 1, (e.getIntKey() & 1) == 1 ? n.keepS : n.keepI, n.keepS)) { n.needs = true; break; }
        }
        return n.needs;
    }

    /** After new sums: the children whose sum is below the threshold, or whose item is no longer allowed, leave the tree. */
    private static void dropKids(Node n) {
        for (it.unimi.dsi.fastutil.ints.IntIterator k = n.kids.keySet().iterator(); k.hasNext(); ) if (!n.acc.containsKey(k.nextInt())) k.remove();
    }

    private void evaluate(Node n, int l, boolean one, Lst f, int[] allowI, int[] allowS, boolean made) {
        fullNodes++;
        withinLimit();
        if (made) { newNodes++; n.u = best(f); n.tw = twaub(f, l); }
        if (n.tw < twNeed) return;
        if (n.acc == null || stale(n, allowI, allowS)) {
            if (!made) sumNodes++;
            n.allowI = allowI; n.allowS = allowS;
            markSets(n);
            hit.clear();
            sums(f, l, one, n.item, allowS == null, 0);
            n.acc = new Int2LongOpenHashMap(); n.cold = new Int2LongOpenHashMap(hit.size());
            lengths(l + 1);
            for (int h : hit) {                          // an item can be listed twice after a zero contribution
                long w = acc[h & 1][h >> 1];
                if (w != 0) { (w >= need[l + 1] ? n.acc : n.cold).put(h, w); acc[h & 1][h >> 1] = 0; }
            }
            if (n.kids != null && !fault.equals("kids")) dropKids(n);
            evaluated += hit.size();
            if (!fault.equals("cap")) withinLimit();
            n.keepAt = -1;
        }
        keep(n, l);
        IntArrayList go = new IntArrayList();
        java.util.BitSet fresh = new java.util.BitSet();
        for (Int2LongMap.Entry e : n.acc.int2LongEntrySet()) {
            int k = e.getIntKey();
            Node c = n.kids == null ? null : n.kids.get(k);
            if (c != null && !needs(c, l + 1, (k & 1) == 1 ? n.keepS : n.keepI, n.keepS)) continue;
            if (c == null) fresh.set(go.size());
            go.add(k);
        }
        if (go.isEmpty()) return;
        if (n.kids == null) n.kids = new Int2ObjectOpenHashMap<>();
        int top = slTop;
        Lst[] li = new Lst[go.size()];
        for (int i = 0; i < li.length; i++) slot[go.getInt(i) & 1][go.getInt(i) >> 1] = li[i] = new Lst(one && (go.getInt(i) & 1) == 0);
        project(f, one);
        for (int i = 0; i < li.length; i++) slot[go.getInt(i) & 1][go.getInt(i) >> 1] = null;
        for (int i = 0; i < li.length; i++) {
            int k = go.getInt(i);
            boolean s = (k & 1) == 1;
            Node c = n.kids.get(k);
            if (c == null) n.kids.put(k, c = new Node(k >> 1, s));
            evaluate(c, l + 1, one && !s, li[i], s ? n.keepS : n.keepI, n.keepS, fresh.get(i));
            li[i] = null;
        }
        slTop = top;
    }

    private long count(Node n, int l) {
        nodes++;
        lengths(l);
        long c = n.u >= need[l] ? 1 : 0;
        if (n.acc != null) tracked += n.acc.size() + n.cold.size();
        if (n.kids != null) for (Node k : n.kids.values()) c += count(k, l + 1);
        return c;
    }

    // --------------------------------------------------------------------------------------------------- the result
    public Map<String, Long> results() {
        if (remined) return mined.results;
        Map<String, Long> r = new TreeMap<>();
        for (Node n : roots.values()) collect(n, 1, "", r);
        return r;
    }

    /** Patterns grow to the left: an item joins the first itemset, or opens a new one before it. */
    private void collect(Node n, int l, String after, Map<String, Long> r) {
        String t = forward ? l == 1 ? "(" + n.item + ")" : n.s ? after + "(" + n.item + ")" : after.substring(0, after.length() - 1) + "," + n.item + ")" : l == 1 ? "(" + n.item + ")" : n.s ? "(" + n.item + ")" + after : "(" + n.item + "," + after.substring(1);
        if (n.u >= need[l]) r.put("<" + t + ">", n.u);
        if (n.kids != null) for (Node k : n.kids.values()) collect(k, l + 1, t, r);
    }
}
