// SPDX-License-Identifier: MIT
import java.io.BufferedReader;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/**
 * How the result of {@link IncHAUSP_BT} changes from batch to batch on one dataset directory of experiment 17; no times.
 *
 * <p>With R_t the patterns after batch t (R_0: after the load of the base), a row per batch gives |R_t|, |R_t \ R_{t-1}|
 * (entering), |R_{t-1} \ R_t| (leaving), |R_t \ R_0| (absent_from_base) and the SHA-256 over the sorted lines
 * "pattern TAB utility", which is the digest of experiment 17 in its result mode.
 *
 * <p>Lines "S TAB name TAB value" follow. For the base result over the base database, and for the final result over the final
 * database: the patterns that occur in the history of exactly one customer, the customer that holds most of them, and how many
 * it holds. For the final result, also how many of the patterns of one customer were not in R_0, and how many hold the
 * item of the largest item occurrence. Then the largest utility of an item occurrence, and the example of a pattern that enters with the last batch:
 * among the patterns of R_T \ R_{T-1} with at least two itemsets that occur in the histories of at least two customers, the
 * one with the largest average utility (ties: the first in the order of the pattern strings).
 * <pre>java -cp JAR ResultChange DIRECTORY MINUTIL CAP [FILE]</pre>
 * FILE receives the lines "batch TAB pattern" of every result, for a recount by another program.
 *
 * <p>Second use, for a result too large to be held: the patterns after one batch, how many of them occur in the history of exactly one
 * customer, the customer that holds most of these and how many it holds. The patterns come one by one from U-HPAUSM.
 * <pre>java -cp JAR ResultChange DIRECTORY MINUTIL --owners BATCH</pre>
 */
public final class ResultChange {
    private final Map<Integer, Integer> index = new HashMap<>();
    private final List<int[]> ids = new ArrayList<>(), sets = new ArrayList<>();
    private final List<Integer> keys = new ArrayList<>();
    private long totalUtility, topUtility;
    private int topCustomer, topItem, topBatch;

    public static void main(String[] a) throws Exception {
        if (a[2].equals("--owners")) new ResultChange().ownersAfter(Paths.get(a[0]), Double.parseDouble(a[1]), Integer.parseInt(a[3]));
        else new ResultChange().run(Paths.get(a[0]), Double.parseDouble(a[1]), Double.parseDouble(a[2]), a.length > 3 ? a[3] : null);
    }

    private void ownersAfter(Path dir, double xi, int batch) throws Exception {
        Experiment15Runner.verifyInputs(dir);
        String[] key = Files.readString(dir.resolve("keys.txt")).trim().split("\\s+");
        String[] sizes = Files.readString(dir.resolve("sizes.txt")).trim().split(",");
        Map<Integer, StringBuilder> all = new LinkedHashMap<>();
        int lines = 0;
        for (int b = 0; b <= batch; b++) lines += Integer.parseInt(sizes[b].trim());
        try (BufferedReader in = Files.newBufferedReader(dir.resolve("db_seq.txt"))) {
            for (int i = 0; i < lines; i++) {
                String s = in.readLine();
                all.computeIfAbsent(Integer.parseInt(key[i]), k -> new StringBuilder()).append(s, 0, s.lastIndexOf("-2"));
            }
        }
        File input = File.createTempFile("result-change", ".txt"), spare = new File(input.getPath() + ".next");
        input.deleteOnExit();
        spare.deleteOnExit();
        Experiment17Runner.writeInput(input, spare, all, false);
        List<Sequence> db = Experiment17Runner.read(input);
        store(db, 0);
        Map<Integer, int[]> h = holders();
        int[] sole = new int[ids.size()];
        long[] n = new long[2];
        UhpausmDuong2025 m = new UhpausmDuong2025(xi);
        m.collect = true;
        m.sink = (p, u) -> {
            List<Integer> c = customers(p, h, 2);
            if (c.isEmpty()) throw new IllegalStateException("no history holds " + p);
            n[0]++;
            if (c.size() == 1) { n[1]++; sole[c.get(0)]++; }
        };
        long found = m.processBatch(db, 0).hauspFound;
        if (n[0] != found) throw new IllegalStateException(n[0] + " patterns taken, " + found + " counted");
        int top = 0;
        for (int c = 1; c < sole.length; c++) if (sole[c] > sole[top]) top = c;
        System.out.println(batch + "\t" + found + "\t" + n[1] + "\t" + (n[1] == 0 ? "none" : keys.get(top)) + "\t" + sole[top]);
    }

    private void run(Path dir, double xi, double cap, String dump) throws Exception {
        Experiment15Runner.verifyInputs(dir);
        String[] key = Files.readString(dir.resolve("keys.txt")).trim().split("\\s+");
        String[] sizes = Files.readString(dir.resolve("sizes.txt")).trim().split(",");
        IncHAUSP_BT bt = new IncHAUSP_BT(xi);
        bt.cap = cap;
        bt.collect = true;
        File input = File.createTempFile("result-change", ".txt"), spare = new File(input.getPath() + ".next");
        input.deleteOnExit();
        spare.deleteOnExit();
        StringBuilder last = new StringBuilder();
        System.out.println("batch\tpatterns\tentering\tleaving\tabsent_from_base\tdigest");
        Map<String, Long> base = null, before = null;
        int line = 0;
        try (BufferedReader in = Files.newBufferedReader(dir.resolve("db_seq.txt"));
             java.io.Writer out = dump == null ? null : Files.newBufferedWriter(Paths.get(dump))) {
            for (int b = 0; b < sizes.length; b++) {
                Map<Integer, StringBuilder> part = new LinkedHashMap<>();
                for (int i = Integer.parseInt(sizes[b].trim()); i > 0; i--) {
                    String s = in.readLine();
                    part.computeIfAbsent(Integer.parseInt(key[line++]), k -> new StringBuilder()).append(s, 0, s.lastIndexOf("-2"));
                }
                Experiment17Runner.writeInput(input, spare, part, false);
                List<Sequence> db = Experiment17Runner.read(input);
                store(db, b);
                long found = bt.processBatch(db, b).hauspFound;
                Map<String, Long> now = bt.results();
                if (!(now instanceof TreeMap)) now = new TreeMap<>(now);
                if (now.size() != found) throw new IllegalStateException(now.size() + " patterns collected, " + found + " counted");
                if (out != null) for (String p : now.keySet()) out.write(b + "\t" + p + "\n");
                if (b == 0) {
                    base = now;
                    owners("base", now.keySet(), null, last);
                }
                System.out.println(b + "\t" + found + "\t" + (b == 0 ? 0 : minus(now, before)) + "\t" + (b == 0 ? 0 : minus(before, now))
                        + "\t" + minus(now, base) + "\t" + digest(now));
                if (b == sizes.length - 1) {
                    owners("final", now.keySet(), base, last);
                    example(now, before, xi, last);
                }
                before = now;
            }
        }
        last.append("S\ttotal_utility\t").append(totalUtility).append("\nS\ttop_occurrence_utility\t").append(topUtility)
                .append("\nS\ttop_occurrence_customer\t").append(topCustomer).append("\nS\ttop_occurrence_item\t").append(topItem)
                .append("\nS\ttop_occurrence_batch\t").append(topBatch).append("\n");
        System.out.print(last);
    }

    private static long minus(Map<String, Long> a, Map<String, Long> b) {
        if (a == b) return 0;
        long n = 0;
        for (String p : a.keySet()) if (!b.containsKey(p)) n++;
        return n;
    }

    private static String digest(Map<String, Long> r) throws Exception {
        MessageDigest d = MessageDigest.getInstance("SHA-256");
        for (Map.Entry<String, Long> e : r.entrySet()) d.update((e.getKey() + "\t" + e.getValue() + "\n").getBytes(StandardCharsets.UTF_8));
        StringBuilder h = new StringBuilder();
        for (byte x : d.digest()) h.append(String.format("%02x", x));
        return h.toString();
    }

    // ------------------------------------------------------------------------------------ the histories, kept apart from the arm
    private void store(List<Sequence> db, int batch) {
        for (Sequence q : db) {
            Integer c = index.get(q.sid);
            if (c == null) {
                index.put(q.sid, c = ids.size());
                keys.add(q.sid); ids.add(new int[0]); sets.add(new int[0]);
            }
            int n = 0;
            for (Itemset e : q.itemsets) n += e.items.size();
            int p = ids.get(c).length, t = p == 0 ? 0 : sets.get(c)[p - 1] + 1;
            int[] id = Arrays.copyOf(ids.get(c), p + n), set = Arrays.copyOf(sets.get(c), p + n);
            for (Itemset e : q.itemsets) {
                for (ItemQ i : e.items) {
                    id[p] = i.id; set[p++] = t;
                    totalUtility += i.utility;
                    if (i.utility > topUtility) { topUtility = i.utility; topCustomer = q.sid; topItem = i.id; topBatch = batch; }
                }
                t++;
            }
            ids.set(c, id); sets.set(c, set);
        }
    }

    /** item -> the customers whose history holds it. */
    private Map<Integer, int[]> holders() {
        Map<Integer, int[]> h = new HashMap<>();
        Map<Integer, Integer> n = new HashMap<>();
        for (int c = 0; c < ids.size(); c++) for (int i : Arrays.stream(ids.get(c)).distinct().toArray()) {
            int k = n.merge(i, 1, Integer::sum) - 1;
            int[] l = h.computeIfAbsent(i, x -> new int[4]);
            if (k == l.length) h.put(i, l = Arrays.copyOf(l, 2 * k));
            l[k] = c;
        }
        h.replaceAll((i, l) -> Arrays.copyOf(l, n.get(i)));
        return h;
    }

    /** "&lt;(1,2)(3)>" as {{1, 2}, {3}}. */
    private static int[][] parse(String p) {
        int sets = 0;
        for (int i = 0; i < p.length(); i++) if (p.charAt(i) == '(') sets++;
        int[][] r = new int[sets][];
        int[] buffer = new int[8];
        for (int i = 0, s = 0, n = 0, v = 0; i < p.length(); i++) {
            char c = p.charAt(i);
            if (c >= '0' && c <= '9') v = 10 * v + c - '0';
            else if (c == '(') { n = 0; v = 0; }
            else if (c == ',' || c == ')') {
                if (n == buffer.length) buffer = Arrays.copyOf(buffer, 2 * n);
                buffer[n++] = v;
                v = 0;
                if (c == ')') r[s++] = Arrays.copyOf(buffer, n);
            }
        }
        return r;
    }

    /** The first itemset that holds the wanted one, again and again; the items of a basket and of an itemset are sorted. */
    private boolean occurs(int[][] pattern, int c) {
        int[] id = ids.get(c), set = sets.get(c);
        int p = 0;
        for (int[] want : pattern) {
            boolean found = false;
            while (p < id.length && !found) {
                int t = set[p], k = 0;
                for (; p < id.length && set[p] == t; p++) if (k < want.length && id[p] == want[k]) k++;
                found = k == want.length;
            }
            if (!found) return false;
        }
        return true;
    }

    /** The customers that hold the pattern, no more than {@code most} of them. */
    private List<Integer> customers(String p, Map<Integer, int[]> holders, int most) {
        int[][] pattern = parse(p);
        int[] least = null;
        for (int[] e : pattern) for (int i : e) if (least == null || holders.get(i).length < least.length) least = holders.get(i);
        List<Integer> r = new ArrayList<>();
        for (int c : least) if (occurs(pattern, c)) {
            r.add(c);
            if (r.size() == most) break;
        }
        return r;
    }

    private void owners(String name, Iterable<String> result, Map<String, Long> base, StringBuilder last) {
        Map<Integer, int[]> h = holders();
        int[] sole = new int[ids.size()];
        long one = 0, absent = 0, withTop = 0;
        for (String p : result) {
            List<Integer> c = customers(p, h, 2);
            if (c.isEmpty()) throw new IllegalStateException("no history holds " + p);
            if (c.size() == 1) {
                one++;
                sole[c.get(0)]++;
                if (base != null && !base.containsKey(p)) absent++;
                if (Arrays.stream(parse(p)).flatMapToInt(Arrays::stream).anyMatch(i -> i == topItem)) withTop++;
            }
        }
        int top = 0;
        for (int c = 1; c < sole.length; c++) if (sole[c] > sole[top]) top = c;
        last.append("S\t").append(name).append("_one_customer\t").append(one).append("\nS\t").append(name).append("_top_customer\t")
                .append(one == 0 ? "none" : keys.get(top)).append("\nS\t").append(name).append("_top_customer_patterns\t").append(sole[top]).append("\n");
        if (base != null) last.append("S\t").append(name).append("_one_customer_absent_from_base\t").append(absent).append("\nS\t").append(name)
                .append("_one_customer_with_top_item\t").append(withTop).append("\n");
    }

    private void example(Map<String, Long> now, Map<String, Long> before, double xi, StringBuilder last) {
        Map<Integer, int[]> h = holders();
        String best = "none";
        long u = 0, eligible = 0;
        int length = 1;
        for (Map.Entry<String, Long> e : now.entrySet()) {
            if (before.containsKey(e.getKey())) continue;
            int[][] p = parse(e.getKey());
            if (p.length < 2 || customers(e.getKey(), h, 2).size() < 2) continue;
            eligible++;
            int l = 0;
            for (int[] s : p) l += s.length;
            if (Math.multiplyExact(e.getValue(), (long) length) > Math.multiplyExact(u, (long) l)) { best = e.getKey(); u = e.getValue(); length = l; }
        }
        last.append("S\texample_eligible\t").append(eligible).append("\nS\texample_pattern\t").append(best);
        if (eligible > 0) last.append("\nS\texample_utility\t").append(u).append("\nS\texample_length\t").append(length)
                .append("\nS\texample_customers\t").append(customers(best, h, Integer.MAX_VALUE).size())
                .append("\nS\texample_ratio\t").append(u / (length * xi * totalUtility));
        last.append("\n");
    }
}
