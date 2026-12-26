// SPDX-License-Identifier: MIT
import it.unimi.dsi.fastutil.ints.Int2LongMap;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.TreeMap;

/**
 * Checks of {@link IncHAUSP_BT} against the definitions, by enumerating every occurrence; no code of the tree is reused.
 *
 * <ol>
 * <li>append: utility, window sums and remainder bound of a pattern are the same before and after an append that does not
 *     hold its last item;</li>
 * <li>state: after every batch, every stored utility, bound and extension sum equals its definition on the whole database
 *     with the items in use, and every absent sum of a recorded extension is zero;</li>
 * <li>result: the result equals that of {@link EhausmTruong2020}, over batches that mine again and batches that rebuild;</li>
 * <li>children: the sum of the extension that leads to a stored child reaches the threshold and is recorded at its parent;</li>
 * <li>size: nodes and sums after a batch stay within the limit.</li>
 * </ol>
 * <pre>java -cp JAR IncHAUSP_BTCheck DATABASES SEED CAP [FAULT]</pre>
 * One line of counts; exit 0 when nothing differs and every check compared something.
 */
public final class IncHAUSP_BTCheck {
    /** A sequence by position, restricted to a set of items. */
    private static final class Seq { int[] id, tid; long[] ut; }

    /** What the definitions say of a pattern in a sequence. */
    private static final class Terms {
        long u = -1;
        double rho = -1;
        int end = -1;                 // position of the last item in the latest itemset holding the last itemset
        long sigma(Seq s, int k) {
            long[] w = Arrays.copyOf(s.ut, end + 1);
            Arrays.sort(w);
            long r = 0;
            for (int i = 0; i < k && i < w.length; i++) r += w[w.length - 1 - i];
            return r;
        }
    }

    private static Seq restrict(Sequence q, boolean[] use) {
        int n = 0;
        for (Itemset e : q.itemsets) for (ItemQ i : e.items) if (use == null || i.id < use.length && use[i.id]) n++;
        Seq s = new Seq();
        s.id = new int[n]; s.tid = new int[n]; s.ut = new long[n];
        int p = 0, t = 0;
        for (Itemset e : q.itemsets) {
            for (ItemQ i : e.items) if (use == null || i.id < use.length && use[i.id]) { s.id[p] = i.id; s.tid[p] = t; s.ut[p++] = i.utility; }
            t++;
        }
        return s;
    }

    /** Null if the pattern (itemsets in order, items ascending) does not occur. */
    private static Terms terms(int[][] pat, Seq s) {
        int len = 0;
        for (int[] x : pat) len += x.length;
        int[] it = new int[len], set = new int[len];
        int k = 0;
        for (int i = 0; i < pat.length; i++) for (int y : pat[i]) { it[k] = y; set[k++] = i; }
        Terms r = new Terms();
        place(it, set, 0, -1, 0, -1, s, r);
        if (r.u < 0) return null;
        int[] last = pat[pat.length - 1];
        for (int p = 0; p < s.id.length; p++) {
            if (s.id[p] != last[last.length - 1]) continue;
            int have = 0;
            for (int q = 0; q < s.id.length; q++) if (s.tid[q] == s.tid[p]) for (int y : last) if (s.id[q] == y) have++;
            if (have == last.length) r.end = p;
        }
        return r;
    }

    private static void place(int[] it, int[] set, int k, int prev, long u, int first, Seq s, Terms r) {
        if (k == it.length) {
            r.u = Math.max(r.u, u);
            if (first > 0) {
                long m = 0;
                for (int q = 0; q < first; q++) m = Math.max(m, s.ut[q]);
                for (int n : new int[]{1, first}) r.rho = Math.max(r.rho, (double) (u + n * m) / (it.length + n));
            }
            return;
        }
        for (int p = prev + 1; p < s.id.length; p++) {
            if (s.id[p] != it[k]) continue;
            if (k > 0 && (set[k] == set[k - 1]) != (s.tid[p] == s.tid[prev])) continue;
            place(it, set, k + 1, p, u + s.ut[p], k == 0 ? p : first, s, r);
        }
    }

    private static int[][] grow(int[][] pat, int y, boolean own) {
        if (own) {
            int[][] r = new int[pat.length + 1][];
            r[0] = new int[]{y};
            System.arraycopy(pat, 0, r, 1, pat.length);
            return r;
        }
        int[][] r = pat.clone();
        r[0] = new int[pat[0].length + 1];
        r[0][0] = y;
        System.arraycopy(pat[0], 0, r[0], 1, pat[0].length);
        return r;
    }

    private static long appends, appendWrong, values, valueWrong, results, resultWrong, sizes, sizeWrong, kept, mined, rebuilt, entered, control, controlMoved, children, childWrong;
    private static double theta;

    public static void main(String[] a) throws Exception {
        int n = Integer.parseInt(a[0]);
        long seed = Long.parseLong(a[1]);
        double cap = Double.parseDouble(a[2]);
        String fault = a.length > 3 ? a[3] : "";
        double[] xis = {0.02, 0.05, 0.1, 0.15, 0.25};
        if (!example(fault)) { resultWrong++; System.out.println("example: result differs"); }
        for (int k = 0; k < WHAT.length; k++) if (!batches(k, fault)) { resultWrong++; System.out.println("example with " + WHAT[k] + ": result differs"); }
        for (int c = 0, done = 0; done < n; c++) {
            List<List<Sequence>> batches = BackwardUpdateCheck.randomBatches(new Random(seed * 1_000_003 + c));
            Map<Integer, Integer> items = new LinkedHashMap<>();
            for (List<Sequence> part : batches) for (Sequence q : part) for (Itemset is : q.itemsets) items.merge(q.sid, is.items.size(), Integer::sum);
            if (items.values().stream().anyMatch(v -> v > 11)) continue;
            if (batches.get(0).stream().mapToLong(q -> q.totalUtility).sum() == 0) continue;
            done++;
            run(batches, xis[c % xis.length], cap, fault);
        }
        System.out.printf("append terms %d wrong %d (control %d moved %d); stored values %d wrong %d; stored children %d wrong %d; results %d wrong %d; sizes %d over %d; batches kept %d mined again %d rebuilt %d; items entering later %d%n",
                appends, appendWrong, control, controlMoved, values, valueWrong, children, childWrong, results, resultWrong, sizes, sizeWrong, kept, mined, rebuilt, entered);
        boolean compared = appends > 0 && controlMoved > 0 && values > 0 && children > 0 && results > 0 && (cap == 0 || sizes > 0 && mined > 0 && rebuilt > 0);
        System.exit(compared && appendWrong + valueWrong + childWrong + resultWrong + sizeWrong == 0 ? 0 : 1);
    }

    private static void run(List<List<Sequence>> batches, double xi, double cap, String fault) {
        IncHAUSP_BT t = new IncHAUSP_BT(xi);
        t.cap = cap; t.collect = true; t.fault = fault; t.threads = Integer.getInteger("threads", 1);
        Map<Integer, Sequence> acc = new LinkedHashMap<>();
        boolean before = false;
        boolean[] use = new boolean[0];
        for (int b = 0; b < batches.size(); b++) {
            List<Sequence> batch = batches.get(b);
            Map<Integer, Sequence> was = new LinkedHashMap<>(acc);
            for (Sequence p : batch) acc.put(p.sid, ArmDigest.join(acc.get(p.sid), p));
            t.processBatch(batch, b);
            for (int i = 0; b > 0 && i < t.inUse.length; i++) if (t.inUse[i] && (i >= use.length || !use[i])) entered++;
            use = t.inUse.clone();
            EhausmTruong2020 e = new EhausmTruong2020(xi);
            e.collect = true;
            e.processBatch(new ArrayList<>(acc.values()), b);
            results++;
            if (!new TreeMap<>(t.results()).equals(new TreeMap<>(e.results))) resultWrong++;
            if (t.remined) mined++; else { kept++; if (before) rebuilt++; }
            before = t.remined;
            List<Seq> db = new ArrayList<>();
            long held = 0;
            for (Sequence q : acc.values()) { db.add(restrict(q, use)); for (Itemset is : q.itemsets) held += is.items.size(); }
            long[] size = new long[1];
            theta = 0;
            for (Sequence q : acc.values()) for (Itemset is : q.itemsets) for (ItemQ i : is.items) theta += xi * i.utility;
            for (IncHAUSP_BT.Node r : t.roots.values()) node(r, new int[][]{{r.item}}, 1, db, use, size);
            if (cap > 0) { sizes++; if (size[0] > (long) (cap * held)) sizeWrong++; }
            for (Map.Entry<Integer, Sequence> q : was.entrySet()) {
                Sequence now = acc.get(q.getKey());
                if (now == q.getValue()) continue;
                Seq s = restrict(q.getValue(), use), s2 = restrict(now, use);
                java.util.Set<Integer> brought = new java.util.HashSet<>();
                for (int p = s.id.length; p < s2.id.length; p++) brought.add(s2.id[p]);
                for (IncHAUSP_BT.Node r : t.roots.values()) {
                    long wrong = appendWrong, seen = appends;
                    append(r, new int[][]{{r.item}}, 1, s, s2);
                    if (brought.contains(r.item)) {      // control: here the terms are expected to move
                        control += appends - seen; controlMoved += appendWrong - wrong;
                        appends = seen; appendWrong = wrong;
                    }
                }
            }
        }
    }

    private static void append(IncHAUSP_BT.Node n, int[][] pat, int l, Seq s, Seq s2) {
        Terms x = terms(pat, s), y = terms(pat, s2);
        appends++;
        if ((x == null) != (y == null)) appendWrong++;
        else if (x != null && (x.u != y.u || x.rho != y.rho || x.sigma(s, l) != y.sigma(s2, l) || x.sigma(s, l + 1) != y.sigma(s2, l + 1))) appendWrong++;
        if (n.kids != null) for (Map.Entry<Integer, IncHAUSP_BT.Node> k : n.kids.entrySet()) append(k.getValue(), grow(pat, k.getKey() >> 1, (k.getKey() & 1) == 1), l + 1, s, s2);
    }

    private static void node(IncHAUSP_BT.Node n, int[][] pat, int l, List<Seq> db, boolean[] use, long[] size) {
        size[0]++;
        long u = 0;
        double tw = 0;
        int in = 0;
        for (Seq s : db) {
            Terms x = terms(pat, s);
            if (x == null) continue;
            u += x.u;
            if (x.rho >= 0) { in++; tw += Math.min((double) x.sigma(s, l + 1) / (l + 1), x.rho); }
        }
        values += 2;
        if (u != n.u) valueWrong++;
        double over = n.tw - tw * 65536;           // every term is stored rounded up, by at most 2 / 65536
        if (over < -1e-3 || over > 2 * in + 1e-3) valueWrong++;
        if (n.acc == null) return;
        size[0] += n.acc.size() + n.cold.size();
        for (int kind = 0; kind < 2; kind++) for (int y = 0; y < use.length; y++) {
            boolean recorded = use[y] && (kind == 1 || y < pat[0][0]) && (n.allowS == null || Arrays.binarySearch(kind == 1 ? n.allowS : n.allowI, y) >= 0);
            int key = 2 * y + kind;
            if (!recorded) { if (n.acc.containsKey(key) || n.cold.containsKey(key)) { values++; valueWrong++; } continue; }
            if (n.acc.containsKey(key) && n.cold.containsKey(key)) valueWrong++;
            int[][] q = grow(pat, y, kind == 1);
            long b = 0;
            for (Seq s : db) { Terms x = terms(q, s); if (x != null) b += x.sigma(s, l + 1); }
            values++;
            if (b != n.acc.get(key) + n.cold.get(key)) valueWrong++;
        }
        if (n.kids != null) for (int k : n.kids.keySet()) {
            children++;
            if (!n.acc.containsKey(k) || n.acc.get(k) < (l + 1) * theta * (1 - 1e-12)) childWrong++;
        }
        if (n.kids != null) for (Map.Entry<Integer, IncHAUSP_BT.Node> k : n.kids.entrySet()) node(k.getValue(), grow(pat, k.getKey() >> 1, (k.getKey() & 1) == 1), l + 1, db, use, size);
    }

    /** An item enters at the second batch, and an old sequence without a new basket holds it. */
    private static boolean example(String fault) {
        IncHAUSP_BT t = new IncHAUSP_BT(0.3);
        t.fault = fault;
        t.processBatch(Arrays.asList(seq(1, 1, 10, 2, 10), seq(2, 2, 20)), 0);
        t.processBatch(Arrays.asList(seq(3, 1, 10, 2, 10)), 1);
        results++;
        return Long.valueOf(40).equals(t.results().get("<(1)(2)>"));
    }

    private static final String[] WHAT = {"an item that enters while stored nodes gain its extensions", "a node that was not expanded before the batch"};

    /** Two batches whose result is lost when the difference step treats recorded items wrongly; items 1 to 3 stand for a, b, c. */
    private static boolean batches(int k, String fault) {
        double xi = k == 0 ? 0.225 : 0.25;
        List<List<Sequence>> parts = k == 0
                ? Arrays.asList(Arrays.asList(baskets(1, new int[]{4, 1}, new int[]{2, 0})),
                                Arrays.asList(baskets(2, new int[]{1, 2, 2, 2})))
                : Arrays.asList(Arrays.asList(baskets(1, new int[]{3, 0}, new int[]{2, 16, 3, 26})),
                                Arrays.asList(baskets(1, new int[]{1, 6, 2, 1, 3, 2}), baskets(2, new int[]{2, 6})));
        IncHAUSP_BT t = new IncHAUSP_BT(xi);
        t.fault = fault;
        Map<Integer, Sequence> acc = new LinkedHashMap<>();
        Map<String, Long> want = null;
        for (int b = 0; b < parts.size(); b++) {
            for (Sequence p : parts.get(b)) acc.put(p.sid, ArmDigest.join(acc.get(p.sid), p));
            t.processBatch(parts.get(b), b);
            EhausmTruong2020 e = new EhausmTruong2020(xi);
            e.collect = true;
            e.processBatch(new ArrayList<>(acc.values()), b);
            want = new TreeMap<>(e.results);
        }
        return want.equals(new TreeMap<>(t.results())) && Long.valueOf(k == 0 ? 4 : 43).equals(want.get(k == 0 ? "<(1,2)>" : "<(2,3)(2)>"));
    }

    /** Each array is a basket: item, utility, item, utility, ... */
    private static Sequence baskets(int sid, int[]... parts) {
        Sequence s = new Sequence(sid);
        for (int[] x : parts) {
            Itemset e = new Itemset();
            for (int i = 0; i < x.length; i += 2) e.items.add(new ItemQ(x[i], x[i + 1], x[i + 1]));
            s.addItemset(e);
        }
        return s;
    }

    private static Sequence seq(int sid, int... itemUtility) {
        Sequence s = new Sequence(sid);
        for (int i = 0; i < itemUtility.length; i += 2) {
            Itemset e = new Itemset();
            e.items.add(new ItemQ(itemUtility[i], itemUtility[i + 1], itemUtility[i + 1]));
            s.addItemset(e);
        }
        return s;
    }
}
