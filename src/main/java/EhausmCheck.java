// SPDX-License-Identifier: MIT
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;

/**
 * Self-check of {@link EhausmTruong2020}.
 *
 * <pre>
 *   java -cp JAR EhausmCheck example                      the worked example of the paper (Table 2, pp. 305-316)
 *   java -cp JAR EhausmCheck random N SEED [FAULT]        N random databases against exhaustive enumeration
 *   java -cp JAR EhausmCheck printed N SEED               results lost when the last printed line is followed
 * </pre>
 * The exhaustive side enumerates every occurrence of every pattern of every sequence from the definition and shares
 * only the item classes with the miner. Checked per database: the result sets of both kernels equal the exhaustive one
 * with the same utilities; the two kernels visit the same number of nodes; and, on a run that visits every pattern,
 * au(a) and au of every forward extension of a are at most BiUB(a), au of every super-pattern of a is at most AMUB1(a),
 * au of every proper forward extension of a is at most twaub(a), and the BiUB computed for a candidate equals the one
 * of its node. Exits 0 only if nothing disagrees and something was compared.
 */
public class EhausmCheck {
    static final double EPS = 1e-9;

    public static void main(String[] a) {
        if (a[0].equals("example")) example();
        else if (a[0].equals("random")) random(Integer.parseInt(a[1]), Long.parseLong(a[2]), a.length > 3 ? a[3] : "");
        else if (a[0].equals("printed")) printed(Integer.parseInt(a[1]), Long.parseLong(a[2]));
        else throw new IllegalArgumentException(a[0]);
    }

    // ------------------------------------------------------------------------------------------------ worked example
    static final String[] TABLE2 = {
        "d80 a5c40 a3b25f3 e1", "b35 c2e6 d1 d4 g45 a1f9", "d8 a7c35e15 d22 a9f72", "c5e6 a3 d50 a5c40 a4c10f36"};
    static int bad = 0, done = 0;

    static List<Sequence> table2(String without) {
        List<Sequence> db = new ArrayList<>();
        for (String line : TABLE2) {
            Sequence s = new Sequence(db.size() + 1);
            for (String e : line.split(" ")) {
                Itemset is = new Itemset();
                java.util.regex.Matcher m = java.util.regex.Pattern.compile("([a-g])(\\d+)").matcher(e);
                while (m.find()) if (without.indexOf(m.group(1).charAt(0)) < 0)
                    is.addItem(new ItemQ(m.group(1).charAt(0) - 'a' + 1, Integer.parseInt(m.group(2)), Integer.parseInt(m.group(2))));
                if (!is.items.isEmpty()) s.addItemset(is);
            }
            db.add(s);
        }
        return db;
    }

    static void eq(String what, double want, Double got, double tol) {
        done++;
        boolean ok = got != null && Math.abs(want - got) <= tol;
        if (!ok) bad++;
        System.out.printf(Locale.ROOT, "%s %-38s paper %s computed %s%n", ok ? "ok  " : "BAD ", what, want, got);
    }

    static String letters(int[][] pat) {
        StringBuilder b = new StringBuilder();
        for (int[] e : pat) { if (b.length() > 0) b.append('>'); for (int i : e) b.append((char) ('a' + i - 1)); }
        return b.toString();
    }

    /** {au, twaub, BiUB, AMUB1} per node and BiUB per candidate, by pattern in letters. */
    static final class Rec implements EhausmTruong2020.Trace {
        final Map<String, double[]> node = new TreeMap<>();
        final Map<String, Double> cand = new TreeMap<>(), item = new TreeMap<>();
        final Map<String, String> cmap = new TreeMap<>();
        EhausmTruong2020 m;
        public void item(int i, double v) { item.put("" + (char) ('a' + i - 1), v); }
        public void node(int[][] p, long u, double tw, double bi, double am) {
            int l = Arrays.stream(p).mapToInt(e -> e.length).sum();
            node.put(letters(p), new double[]{(double) u / l, tw, bi, am});
            if (l == 1) { cmap.put("i" + letters(p), letters(new int[][]{m.cmapRow(p[0][0], false)})); cmap.put("s" + letters(p), letters(new int[][]{m.cmapRow(p[0][0], true)})); }
        }
        public void candidate(int[][] p, double bi) { cand.put(letters(p), bi); }
    }

    static Rec run(List<Sequence> db, double mu, boolean noReduce, String kernel, Map<String, Long> res) {
        long total = 0;
        for (Sequence s : db) total += s.totalUtility;
        EhausmTruong2020 m = new EhausmTruong2020(mu / total);
        m.noReduce = noReduce; m.kernel = kernel; m.collect = true;
        Rec r = new Rec();
        r.m = m; m.trace = r;
        m.processBatch(db, 0);
        res.putAll(m.results);
        return r;
    }

    static void example() {
        for (String kernel : new String[]{"scan", "join"}) {
            System.out.println("kernel " + kernel);
            Map<String, Long> res = new TreeMap<>();
            Rec r = run(table2(""), 126, false, kernel, res);
            eq("number of results, mu=126", 3, (double) res.size(), 0);
            eq("au(d)", 156, r.node.get("d")[0], EPS);
            eq("au(d>c)", 126.5, r.node.get("d>c")[0], EPS);
            eq("au(d>f)", 138, r.node.get("d>f")[0], EPS);
            for (String k : new String[]{"<(4)>", "<(4)(3)>", "<(4)(6)>"}) eq("result holds " + k, 1, res.containsKey(k) ? 1.0 : 0.0, 0);
            eq("AMUB1(b)", 125, r.item.get("b"), EPS);
            eq("AMUB1(g)", 45, r.item.get("g"), EPS);
            eq("twaub(d)", 165, r.node.get("d")[1], EPS);
            eq("BiUB(d)", 211, r.node.get("d")[2], EPS);
            eq("AMUB1(d)", 211, r.node.get("d")[3], EPS);
            eq("twaub(e) after removal", 99, r.node.get("e")[1], EPS);
            eq("BiUB(e) after removal", 132, r.node.get("e")[2], EPS);
            eq("AMUB1(e) after removal", 211, r.node.get("e")[3], EPS);
            eq("twaub(a)", 124.3, r.node.get("a")[1], 0.05);
            eq("BiUB(a)", 171, r.node.get("a")[2], EPS);
            eq("au(a)", 20, r.node.get("a")[0], EPS);
            eq("BiUB(d>e)", 113.5, r.cand.get("d>e"), EPS);
            String[][] cm = {{"ia", "cf"}, {"sa", "af"}, {"id", ""}, {"sd", "acef"}};
            for (String[] c : cm) {
                done++;
                boolean ok = c[1].equals(r.cmap.get(c[0]));
                if (!ok) bad++;
                System.out.printf("%s %cCMAP(%c) paper {%s} computed {%s}%n", ok ? "ok  " : "BAD ", c[0].charAt(0), c[0].charAt(1), c[1], r.cmap.get(c[0]));
            }
            r = run(table2(""), 126, true, kernel, new TreeMap<>());
            eq("twaub(e) before removal", 118.5, r.node.get("e")[1], EPS);
            eq("BiUB(e) before removal", 168, r.node.get("e")[2], EPS);
            eq("AMUB1(e) before removal", 247, r.node.get("e")[3], EPS);
            // p. 309 introduces these four as values after the removal of b and g; they are the values before it (item b,
            // 25 in the first sequence, is among the two largest). After it, Fig. 4 and Fig. 2 of the paper give 114
            // and 121: (45 + 107 + 76) / 2 for ac and
            // (45 + 107 + 90) / 2 for a>a.
            r = run(table2(""), 1, true, kernel, new TreeMap<>());
            eq("BiUB(ac) before removal", 124, r.cand.get("ac"), EPS);
            eq("BiUB(af) before removal", 82.5, r.cand.get("af"), EPS);
            eq("BiUB(a>a) before removal", 131, r.cand.get("a>a"), EPS);
            eq("BiUB(a>f) before removal", 131, r.cand.get("a>f"), EPS);
            r = run(table2("bg"), 1, true, kernel, new TreeMap<>());
            eq("BiUB(ac) after removal, from Fig. 4", 114, r.cand.get("ac"), EPS);
            eq("au(a>ac)", 16, r.node.get("a>ac")[0], EPS);
            eq("twaub(a>ac)", 26, r.node.get("a>ac")[1], EPS);
            eq("BiUB(a>ac)", 42, r.node.get("a>ac")[2], EPS);
            eq("AMUB1(a>ac)", 50, r.node.get("a>ac")[3], EPS);
            eq("BiUB(a>acf)", 34, r.node.get("a>acf")[2], EPS);
            eq("au(a>ac>f)", 21, r.node.get("a>ac>f")[0], EPS);
            res.clear();
            r = run(table2(""), 75, false, kernel, res);
            eq("au(d>ac>af), mu=75", 79.4, r.node.get("d>ac>af")[0], EPS);
        }
        System.out.printf("compared %d stated values; disagreements: %d%n", done, bad);
        System.exit(bad == 0 && done > 0 ? 0 : 1);
    }

    // --------------------------------------------------------------------------------------------- exhaustive side
    /** Utility of every pattern: sum over the sequences of the largest occurrence utility. Key: the dump notation. */
    static Map<String, Long> all(List<Sequence> db) {
        Map<String, Long> total = new HashMap<>();
        for (Sequence s : db) {
            Map<String, Long> best = new HashMap<>();
            occurrences(s, 0, "", 0, best);
            best.forEach((k, v) -> total.merge(k, v, Long::sum));
        }
        Map<String, Long> r = new HashMap<>();
        total.forEach((k, v) -> r.put("<" + k + ">", v));
        return r;
    }

    static void occurrences(Sequence s, int t, String prefix, long u, Map<String, Long> best) {
        if (t == s.itemsets.size()) { if (!prefix.isEmpty()) best.merge(prefix, u, Math::max); return; }
        List<ItemQ> it = s.itemsets.get(t).items;
        for (int mask = 0; mask < 1 << it.size(); mask++) {
            StringBuilder b = new StringBuilder();
            long v = u;
            for (int i = 0; i < it.size(); i++) if ((mask >> i & 1) != 0) { b.append(b.length() == 0 ? "(" : ",").append(it.get(i).id); v += it.get(i).utility; }
            occurrences(s, t + 1, mask == 0 ? prefix : prefix + b + ")", v, best);
        }
    }

    static int len(String p) { return p.replaceAll("[^,(]", "").length(); }

    /** Every pattern reached from p by removing its last item once or more. */
    static List<String> prefixes(String p) {
        List<String> r = new ArrayList<>();
        String q = p.substring(1, p.length() - 1);
        while (true) {
            int c = q.lastIndexOf(','), o = q.lastIndexOf('(');
            q = c > o ? q.substring(0, c) + ")" : q.substring(0, o);
            if (q.isEmpty()) return r;
            r.add("<" + q + ">");
        }
    }

    /** Every pattern reached from p by removing items anywhere. */
    static Set<String> subPatterns(String p) {
        Set<String> r = new HashSet<>();
        String[] e = p.substring(2, p.length() - 2).split("\\)\\(");
        sub(e, 0, "", r);
        return r;
    }
    private static void sub(String[] e, int t, String prefix, Set<String> r) {
        if (t == e.length) { if (!prefix.isEmpty()) r.add("<" + prefix + ">"); return; }
        String[] it = e[t].split(",");
        for (int mask = 0; mask < 1 << it.length; mask++) {
            StringBuilder b = new StringBuilder();
            for (int i = 0; i < it.length; i++) if ((mask >> i & 1) != 0) b.append(b.length() == 0 ? "(" : ",").append(it[i]);
            sub(e, t + 1, mask == 0 ? prefix : prefix + b + ")", r);
        }
    }

    static List<Sequence> db(Random rnd) {
        List<Sequence> db = new ArrayList<>();
        int n = 3 + rnd.nextInt(5);
        for (int i = 0; i < n; i++) {
            Sequence a = BackwardUpdateCheck.randomSeq(rnd, i + 1);
            // appended while small: the exhaustive side is exponential in the number of items
            if (rnd.nextBoolean()) for (Itemset is : BackwardUpdateCheck.randomSeq(rnd, i + 1).itemsets)
                if (a.itemsets.stream().mapToInt(e -> e.items.size()).sum() + is.items.size() <= 11) a.addItemset(is);
            db.add(a);
        }
        return db.stream().mapToLong(s -> s.totalUtility).sum() > 0 ? db : db(rnd);
    }

    /** At the lowest threshold a miner visits every pattern; with utilities of 0, all but patterns of utility 0. */
    static boolean visited(Set<String> nodes, Map<String, Long> all) {
        if (!BackwardUpdateCheck.ZEROS) return nodes.equals(all.keySet());
        for (Map.Entry<String, Long> e : all.entrySet()) if (e.getValue() > 0 && !nodes.contains(e.getKey())) return false;
        return all.keySet().containsAll(nodes);
    }

    static final double[] XIS = {0.02, 0.05, 0.1, 0.15, 0.25};

    static Map<String, Long> want(Map<String, Long> all, double xi, long total) {
        ExactThreshold t = new ExactThreshold(xi, total);
        Map<String, Long> r = new TreeMap<>();
        all.forEach((k, v) -> { if (t.meets(v, len(k))) r.put(k, v); });
        return r;
    }

    static void random(int n, long seed, String fault) {
        Random rnd = new Random(seed);
        long sets = 0, patterns = 0, bounds = 0, wrongSets = 0, wrongNodes = 0, wrongBounds = 0;
        for (int c = 0; c < n; c++) {
            List<Sequence> db = db(rnd);
            long total = 0;
            for (Sequence s : db) total += s.totalUtility;
            Map<String, Long> all = all(db);
            for (double xi : XIS) {
                Map<String, Long> want = want(all, xi, total);
                long[] nodes = new long[2];
                for (int k = 0; k < 2; k++) {
                    EhausmTruong2020 m = new EhausmTruong2020(xi);
                    m.kernel = k == 0 ? "scan" : "join"; m.collect = true; m.fault = fault;
                    m.processBatch(db, 0);
                    nodes[k] = m.nodes;
                    sets++;
                    patterns += want.size();
                    if (!m.results.equals(want)) wrongSets++;
                }
                if (nodes[0] != nodes[1]) wrongNodes++;
            }
            // every bound against the exhaustive maxima, on a run that visits every pattern
            Map<String, Double> fwd = new HashMap<>(), sup = new HashMap<>();
            for (Map.Entry<String, Long> e : all.entrySet()) {
                double au = (double) e.getValue() / len(e.getKey());
                for (String p : prefixes(e.getKey())) fwd.merge(p, au, Math::max);
                for (String p : subPatterns(e.getKey())) sup.merge(p, au, Math::max);
            }
            EhausmTruong2020 m = new EhausmTruong2020(1e-9);
            m.kernel = c % 2 == 0 ? "scan" : "join"; m.fault = fault;
            Map<String, double[]> node = new HashMap<>();
            Map<String, Double> cand = new HashMap<>();
            m.trace = new EhausmTruong2020.Trace() {
                public void item(int i, double v) { }
                public void node(int[][] p, long u, double tw, double bi, double am) { node.put(EhausmTruong2020.format(p), new double[]{u, tw, bi, am}); }
                public void candidate(int[][] p, double bi) { cand.put(EhausmTruong2020.format(p), bi); }
            };
            m.processBatch(db, 0);
            if (!visited(node.keySet(), all)) wrongBounds++;
            for (Map.Entry<String, double[]> e : node.entrySet()) {
                String p = e.getKey();
                double[] v = e.getValue();
                double au = (double) all.getOrDefault(p, -1L) / len(p), f = fwd.getOrDefault(p, 0.0);
                bounds += 4;
                if (v[0] != all.getOrDefault(p, -1L)) wrongBounds++;
                if (Math.max(au, f) > v[2] + EPS) wrongBounds++;
                if (sup.getOrDefault(p, 1e18) > v[3] + EPS) wrongBounds++;
                if (f > v[1] + EPS) wrongBounds++;
                if (cand.containsKey(p)) { bounds++; if (Math.abs(cand.get(p) - v[2]) > EPS) wrongBounds++; }
            }
        }
        System.out.printf("fault '%s': compared %d result sets (%d patterns) and %d bound values; wrong sets %d, node counts %d, bounds %d%n",
                fault, sets, patterns, bounds, wrongSets, wrongNodes, wrongBounds);
        System.exit(wrongSets + wrongNodes + wrongBounds == 0 && patterns > 0 && bounds > 0 ? 0 : 1);
    }

    static void printed(int n, long seed) {
        Random rnd = new Random(seed);
        long sets = 0, lossy = 0, lost = 0, wanted = 0;
        String example = null;
        for (int c = 0; c < n; c++) {
            List<Sequence> db = db(rnd);
            long total = 0;
            for (Sequence s : db) total += s.totalUtility;
            Map<String, Long> all = all(db);
            for (double xi : XIS) {
                Map<String, Long> want = want(all, xi, total);
                EhausmTruong2020 m = new EhausmTruong2020(xi);
                m.collect = true; m.asPrinted = true;
                m.processBatch(db, 0);
                TreeSet<String> miss = new TreeSet<>(want.keySet());
                miss.removeAll(m.results.keySet());
                sets++; wanted += want.size(); lost += miss.size();
                if (!miss.isEmpty()) { lossy++; if (example == null) example = "database " + c + " minUtil " + xi + " " + miss.first(); }
            }
        }
        System.out.printf("printed last line: %d of %d result sets incomplete, %d of %d patterns lost; first: %s%n", lossy, sets, lost, wanted, example);
        List<Sequence> db = table2("");
        for (double mu : new double[]{126, 75, 50, 30}) {
            int[] k = new int[2];
            for (int p = 0; p < 2; p++) {
                EhausmTruong2020 m = new EhausmTruong2020(mu / 587);
                m.asPrinted = p == 1; m.collect = true;
                m.processBatch(db, 0);
                k[p] = m.results.size();
            }
            System.out.printf("Table 2 of the paper, mu=%.0f: %d results by the theorem, %d by the printed line%n", mu, k[0], k[1]);
        }
    }
}
