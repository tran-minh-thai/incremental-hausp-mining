// SPDX-License-Identifier: MIT
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;
import java.util.TreeMap;
import java.util.TreeSet;

/**
 * Self-check of {@link UhpausmDuong2025}.
 *
 * <pre>
 *   java -cp JAR UhpausmCheck example [FAULT]             the running example of the paper (Table 2, Examples 1-10, Fig. 6)
 *   java -cp JAR UhpausmCheck random N SEED [FAULT]       N random databases against exhaustive enumeration
 * </pre>
 * The exhaustive side lists every occurrence of every pattern of every sequence and shares only the item classes with
 * the miner. Checked per database: the result set equals the exhaustive one and that of {@link EhausmTruong2020}, with
 * the same utilities, also when candidates are kept as the printed procedure keeps them; and, on a run that visits every
 * pattern, the utility, TWUBau and AMUBau of every node and the AMUBau of every candidate equal their definitions, and
 * TWUBau is at most the depth bound of EHAUSM and at least au of every proper forward extension. Exits 0 only if nothing
 * disagrees and something was compared.
 */
public class UhpausmCheck {
    static final double EPS = 1e-9;

    public static void main(String[] a) {
        if (a[0].equals("example")) example(a.length > 1 ? a[1] : "");
        else if (a[0].equals("random")) random(Integer.parseInt(a[1]), Long.parseLong(a[2]), a.length > 3 ? a[3] : "");
        else throw new IllegalArgumentException(a[0]);
    }

    // ----------------------------------------------------------------------------------------------- running example
    static final String[] TABLE2 = {
        "a10b8 c16 b6c8e16 f32 g28", "a35 a15d10 b4 c16e12", "b8e8 b30c8d7 c64d56 b4e40"};
    /** Probabilities of the three sequences, in hundredths. */
    static final int[] P = {25, 4, 68};
    /** Fig. 6: pattern, au, TWUBau, AMUBau; items a, f and g removed. Printed to one decimal, some of them cut off. */
    static final Object[][] FIG6 = {
        {"b", 42, 74, 96}, {"d", 66, 61, 80}, {"e", 68, 42.7, 96}, {"c", 96, 90, 96},
        {"bc", 26, 49.6, 76}, {"be", 33, 35.2, 76}, {"b>b", 26, 49.6, 76}, {"b>c", 69, 74, 90}, {"b>e", 55, 0, 90},
        {"b>c>b", 42.6, 46, 66.7}, {"b>c>c", 37.3, 47.2, 66.7}, {"b>c>e", 58, 0, 66.7},
        {"c>b", 45, 48.7, 76}, {"c>c", 48, 56, 76}, {"c>e", 68, 0, 76}};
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
        System.out.printf(Locale.ROOT, "%s %-34s paper %s computed %s%n", ok ? "ok  " : "BAD ", what, want, got);
    }

    /** {utility, TWUBau, AMUBau} per node and AMUBau per candidate, by pattern in the dump notation. */
    static final class Rec implements UhpausmDuong2025.Trace {
        final Map<String, double[]> node = new TreeMap<>();
        final Map<String, Double> cand = new TreeMap<>();
        public void item(int i, double v) { }
        public void node(int[][] p, long u, double tw, double am) { node.put(EhausmTruong2020.format(p), new double[]{u, tw, am}); }
        public void candidate(int[][] p, double am) { cand.put(EhausmTruong2020.format(p), am); }
    }

    static UhpausmDuong2025 miner(double xi, String fault) {
        UhpausmDuong2025 m = new UhpausmDuong2025(xi);
        m.collect = true;
        m.fault = fault;
        return m;
    }

    /** "b>c" to the dump notation. */
    static String key(String letters) {
        StringBuilder b = new StringBuilder("<");
        for (String e : letters.split(">")) {
            b.append('(');
            for (int i = 0; i < e.length(); i++) b.append(i > 0 ? "," : "").append(e.charAt(i) - 'a' + 1);
            b.append(')');
        }
        return b.append('>').toString();
    }

    static void example(String fault) {
        // every pattern visited, on the database with a, f and g removed and on the whole one
        Rec after = new Rec(), before = new Rec();
        for (int i = 0; i < 2; i++) {
            UhpausmDuong2025 m = miner(1e-9, fault);
            m.trace = i == 0 ? after : before;
            m.processBatch(table2(i == 0 ? "afg" : ""), 0);
        }
        for (Object[] f : FIG6) {
            String p = (String) f[0], k = key(p);
            double[] v = after.node.get(k), none = {Double.NaN, Double.NaN, Double.NaN};
            if (v == null) v = none;
            eq("au(" + p + "), Fig. 6", ((Number) f[1]).doubleValue(), v[0] / EhausmCheck.len(k), 0.07);
            eq("TWUBau(" + p + "), Fig. 6", ((Number) f[2]).doubleValue(), v[1], 0.07);
            eq("AMUBau(" + p + "), Fig. 6", ((Number) f[3]).doubleValue(), v[2], 0.07);
        }
        eq("TWUBau(b) before removal", 83.33, before.node.get(key("b"))[1], 0.005);
        eq("AMUBau(b) before removal", 131, before.node.get(key("b"))[2], EPS);
        // the text of p. 12 gives these two for item b after the removal; they are those of item a in Fig. 6
        eq("TWUBau(a) before removal", 48.83, before.node.get(key("a"))[1], 0.005);
        eq("AMUBau(a) before removal", 67, before.node.get(key("a"))[2], EPS);
        eq("TWUBau(f) before removal", 30, before.node.get(key("f"))[1], EPS);
        eq("AMUBau(f) before removal", 32, before.node.get(key("f"))[2], EPS);
        eq("TWUBau(g) before removal", 0, before.node.get(key("g"))[1], EPS);
        eq("au(b>d), Example 2", 43, after.node.get(key("b>d"))[0] / 2, EPS);
        eq("AMUBau(b>d), Example 1", 60, after.node.get(key("b>d"))[2], EPS);
        eq("TWUBau(b>d), Example 5", 42, after.node.get(key("b>d"))[1], EPS);
        eq("AMUBau(b>c>d), Example 2", 160 / 3.0, after.node.get(key("b>c>d"))[2], EPS);
        eq("au(b>d>e), Example 6", 42, after.node.get(key("b>d>e"))[0] / 3, EPS);
        eq("au(b>d>c), Example 5", 79 / 3.0, after.node.get(key("b>d>c"))[0] / 3, EPS);
        eq("AMUBau(d>ce) before removal", 22, before.node.get(key("d>ce"))[2], EPS);
        eq("AMUBau(d>ce) after removal", 38 / 3.0, after.node.get(key("d>ce"))[2], EPS);
        // Table 3 prints 96 for the pair b>c, the sum of the largest utilities; Fig. 6 prints 90, which is what the definition gives.
        // The result of Example 12: mu = 64.1 without probabilities, then the patterns of probability at least 0.70
        for (boolean printed : new boolean[]{false, true}) {
            List<Sequence> db = table2("afg");
            long total = 0;
            for (Sequence s : db) total += s.totalUtility;
            UhpausmDuong2025 m = miner(64.1 / total, fault);
            m.asPrinted = printed;
            m.processBatch(db, 0);
            TreeSet<String> got = new TreeSet<>(), want = new TreeSet<>();
            for (String p : m.results.keySet()) {
                int prob = 0;
                for (int i = 0; i < 3; i++) if (EhausmCheck.all(db.subList(i, i + 1)).containsKey(p)) prob += P[i];
                if (prob >= 70) got.add(p);
            }
            for (String p : new String[]{"c", "d", "e", "b>c", "c>e"}) want.add(key(p));
            done++;
            if (!got.equals(want)) bad++;
            System.out.printf("%s result of Example 12 paper %s computed %s%n", got.equals(want) ? "ok  " : "BAD ", want, got);
        }
        System.out.printf("fault '%s': compared %d stated values; disagreements: %d%n", fault, done, bad);
        System.exit(bad == 0 && done > 0 ? 0 : 1);
    }

    // --------------------------------------------------------------------------------------------- exhaustive side
    /** Definitions 6 and 8 of every pattern: {TWUBau, AMUBau}, by listing the occurrences of every sequence. */
    static Map<String, double[]> bounds(List<Sequence> db) {
        Map<String, double[]> total = new HashMap<>();
        for (Sequence s : db) {
            List<Long> ut = new ArrayList<>();
            for (Itemset e : s.itemsets) for (ItemQ i : e.items) ut.add(i.utility);
            Map<String, Double> tw = new HashMap<>();
            place(s, 0, 0, "", 0, 0, -1, ut, tw);
            ut.sort((x, y) -> Long.compare(y, x));
            for (Map.Entry<String, Double> e : tw.entrySet()) {
                String k = "<" + e.getKey() + ">";
                int l = EhausmCheck.len(k);
                double am = 0;
                for (int i = 0; i < l; i++) am += ut.get(i);
                double[] t = total.computeIfAbsent(k, x -> new double[2]);
                t[0] += e.getValue();
                t[1] += am / l;
            }
        }
        return total;
    }

    /** Extends an occurrence (its text, utility, length and last position) by the itemsets from t on; at is the position of the first item of t. */
    static void place(Sequence s, int t, int at, String text, long u, int l, int last, List<Long> ut, Map<String, Double> tw) {
        if (t == s.itemsets.size()) {
            if (l == 0) return;
            long[] rest = new long[ut.size() - 1 - last];
            for (int i = 0; i < rest.length; i++) rest[i] = -ut.get(last + 1 + i);
            Arrays.sort(rest);
            double best = 0;
            long sum = u;
            for (int k = 1; k <= rest.length; k++) best = Math.max(best, (double) (sum -= rest[k - 1]) / (l + k));
            tw.merge(text, best, Math::max);
            return;
        }
        List<ItemQ> it = s.itemsets.get(t).items;
        for (int mask = 0; mask < 1 << it.size(); mask++) {
            StringBuilder b = new StringBuilder();
            long v = u;
            int n = l, z = last;
            for (int i = 0; i < it.size(); i++) if ((mask >> i & 1) != 0) {
                b.append(b.length() == 0 ? "(" : ",").append(it.get(i).id);
                v += it.get(i).utility; n++; z = at + i;
            }
            place(s, t + 1, at + it.size(), mask == 0 ? text : text + b + ")", v, n, z, ut, tw);
        }
    }

    static void random(int n, long seed, String fault) {
        Random rnd = new Random(seed);
        long sets = 0, patterns = 0, bounds = 0, wrongSets = 0, wrongBounds = 0, more = 0, deep = 0;
        for (int c = 0; c < n; c++) {
            List<Sequence> db = EhausmCheck.db(rnd);
            long total = 0;
            for (Sequence s : db) total += s.totalUtility;
            Map<String, Long> all = EhausmCheck.all(db);
            for (double xi : EhausmCheck.XIS) {
                Map<String, Long> want = EhausmCheck.want(all, xi, total);
                EhausmTruong2020 e = new EhausmTruong2020(xi);
                e.collect = true;
                e.processBatch(db, 0);
                long[] nodes = new long[2];
                for (int k = 0; k < 2; k++) {
                    UhpausmDuong2025 m = miner(xi, fault);
                    m.asPrinted = k == 1;
                    m.processBatch(db, 0);
                    nodes[k] = m.nodes;
                    sets++;
                    patterns += want.size();
                    if (!m.results.equals(want) || !m.results.equals(e.results)) wrongSets++;
                }
                if (nodes[1] > nodes[0]) more++;
            }
            Map<String, double[]> def = bounds(db);
            Map<String, Double> fwd = new HashMap<>(), twaub = new HashMap<>();
            for (Map.Entry<String, Long> e : all.entrySet()) {
                double au = (double) e.getValue() / EhausmCheck.len(e.getKey());
                for (String p : EhausmCheck.prefixes(e.getKey())) fwd.merge(p, au, Math::max);
            }
            EhausmTruong2020 e = new EhausmTruong2020(1e-9);
            e.trace = new EhausmTruong2020.Trace() {
                public void item(int i, double v) { }
                public void node(int[][] p, long u, double tw, double bi, double am) { twaub.put(EhausmTruong2020.format(p), tw); }
                public void candidate(int[][] p, double bi) { }
            };
            e.processBatch(db, 0);
            Rec r = new Rec();
            UhpausmDuong2025 m = miner(1e-9, fault);
            m.trace = r;
            m.processBatch(db, 0);
            if (!EhausmCheck.visited(r.node.keySet(), all) || !def.keySet().equals(all.keySet())) wrongBounds++;
            for (Map.Entry<String, double[]> x : r.node.entrySet()) {
                String p = x.getKey();
                double[] v = x.getValue(), d = def.get(p);
                bounds += 5;
                if (v[0] != all.get(p)) wrongBounds++;
                if (Math.abs(v[1] - d[0]) > EPS) wrongBounds++;
                if (Math.abs(v[2] - d[1]) > EPS) wrongBounds++;
                if (v[1] > twaub.getOrDefault(p, Double.MAX_VALUE) + EPS) wrongBounds++;
                if (fwd.getOrDefault(p, 0.0) > v[1] + EPS) wrongBounds++;
                if (v[1] < twaub.getOrDefault(p, 0.0) - EPS) deep++;
                if (r.cand.containsKey(p)) { bounds++; if (Math.abs(r.cand.get(p) - d[1]) > EPS) wrongBounds++; }
            }
        }
        System.out.printf("fault '%s': compared %d result sets (%d patterns) and %d bound values; wrong sets %d, bounds %d; "
                + "depth bound below that of EHAUSM at %d nodes; printed procedure visits more nodes in %d runs%n",
                fault, sets, patterns, bounds, wrongSets, wrongBounds, deep, more);
        System.exit(wrongSets + wrongBounds == 0 && patterns > 0 && bounds > 0 && deep > 0 ? 0 : 1);
    }
}
