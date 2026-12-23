// SPDX-License-Identifier: MIT
import java.io.File;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;

/**
 * Exact check of {@link BackwardUpdate#leastBound}, the least backward bound g(v, n, P, M, c) = max over 1 <= r <= c of
 * (v + min(P, r M)) / (n + r), against exhaustive enumeration, in exact rational arithmetic. Four parts:
 * <ol>
 *   <li>closed form: the value at the r returned by {@link BackwardUpdate#leastBoundR} equals the maximum over every
 *       r in 1..c, and the double {@link BackwardUpdate#leastBound} equals it to a relative 1e-12; tuples include
 *       c = 0, M = 0, P = M, P = c M and values near 10^12;</li>
 *   <li>bound: on random small databases (utilities 0..9, zero allowed), every pattern sigma and every proper backward
 *       extension beta of sigma (sigma is beta with its first items removed) found by enumerating every subset of the
 *       positions of every sequence: au(beta) <= BAU(sigma), BAU(beta) <= BAU(sigma), and BAU(sigma) <= the earlier
 *       two-component bound sum_S max_k min{(v + P) / (n + 1), max(v / n, M)};</li>
 *   <li>least: for random tuples with 0 <= M <= P <= c M, the sequence of the proof (c one-item itemsets with utility
 *       M in floor(P / M) of them, the remainder in one more and 0 in the rest, then sigma) has a backward extension of
 *       sigma whose average utility equals g, and none above it;</li>
 *   <li>fault injection: the same checks on four wrong bounds (r = 1 only; floor candidate only; ceiling candidate
 *       only; r M not capped by P); each must be caught;</li>
 *   <li>as computed: the double {@link BackwardUpdate#leastBound} never exceeds the double
 *       {@link BackwardUpdate#pairBound} on random tuples up to 2^50 (the least arm skips the least term wherever the
 *       pair term cannot raise the maximum, which is exact only under this inequality); a pair term with n + 2 in
 *       place of n + 1 must violate it.</li>
 * </ol>
 * Usage: java -cp JAR BackwardBoundCheck --seed S --dbs N --out DIR. Writes DIR/summary.tsv; exits 1 when the real
 * bound fails a check or a wrong bound passes all of them. Every count is printed with its denominator.
 */
public class BackwardBoundCheck {

    /** A bound term as an exact fraction {numerator, denominator}. */
    interface Term { BigInteger[] of(long v, int n, long p, long m, int c); }

    static BigInteger[] frac(long a, long b) { return new BigInteger[]{BigInteger.valueOf(a), BigInteger.valueOf(b)}; }

    static int cmp(BigInteger[] x, BigInteger[] y) { return x[0].multiply(y[1]).compareTo(y[0].multiply(x[1])); }

    static BigInteger[] add(BigInteger[] x, BigInteger[] y) {
        return new BigInteger[]{x[0].multiply(y[1]).add(y[0].multiply(x[1])), x[1].multiply(y[1])};
    }

    static BigInteger[] max(BigInteger[] x, BigInteger[] y) { return cmp(x, y) >= 0 ? x : y; }

    static BigInteger[] at(long v, int n, long p, long m, int r) {
        return r == 0 ? frac(0, 1) : frac(v + Math.min(p, r * m), n + r);
    }

    static final Term REAL = (v, n, p, m, c) -> at(v, n, p, m, BackwardUpdate.leastBoundR(v, n, p, m, c));
    static final Term PAIR = (v, n, p, m, c) -> {
        BigInteger[] c1 = frac(v + p, n + 1);
        BigInteger[] c2 = max(frac(v, n), frac(m, 1));
        return cmp(c1, c2) <= 0 ? c1 : c2;
    };
    static final String[] FAULTS = {"r1", "floorOnly", "ceilOnly", "uncapped"};

    static Term fault(String f) {
        switch (f) {
            case "r1": return (v, n, p, m, c) -> c == 0 ? frac(0, 1) : at(v, n, p, m, 1);
            case "floorOnly": return (v, n, p, m, c) -> c == 0 ? frac(0, 1)
                    : at(v, n, p, m, m == 0 ? 1 : (int) Math.max(1, Math.min(c, p / m)));
            case "ceilOnly": return (v, n, p, m, c) -> c == 0 ? frac(0, 1)
                    : at(v, n, p, m, m == 0 ? 1 : (int) Math.max(1, Math.min(c, (p + m - 1) / m)));
            case "uncapped": return (v, n, p, m, c) -> {
                int r = BackwardUpdate.leastBoundR(v, n, p, m, c);
                return r == 0 ? frac(0, 1) : frac(v + r * m, n + r);
            };
            default: throw new IllegalArgumentException(f);
        }
    }

    /** Counters of one run of the checks: {cases, violations} per check. */
    static final class Tally {
        long closedCases, closedBad, doubleBad, pairs, soundBad, antiBad, pairBad, patterns, tightCases, tightBad;
        boolean failed() { return closedBad + doubleBad + soundBad + antiBad + pairBad + tightBad > 0; }
        String row(String name) {
            return String.join("\t", name, closedCases + "", closedBad + "", doubleBad + "", patterns + "", pairs + "",
                    soundBad + "", antiBad + "", pairBad + "", tightCases + "", tightBad + "");
        }
    }

    public static void main(String[] args) throws Exception {
        long seed = 1;
        int dbs = 400;
        String out = null;
        for (int i = 0; i + 1 < args.length; i++) {
            if (args[i].equals("--seed")) seed = Long.parseLong(args[i + 1]);
            if (args[i].equals("--dbs")) dbs = Integer.parseInt(args[i + 1]);
            if (args[i].equals("--out")) out = args[i + 1];
        }
        if (out == null) throw new IllegalArgumentException("give --out DIR");
        new File(out).mkdirs();
        StringBuilder tsv = new StringBuilder("bound\tclosed_form_cases\tclosed_form_wrong\tdouble_wrong\tpatterns"
                + "\tpairs\tsound_violations\tanti_monotone_violations\tabove_pair_bound\tleast_cases\tleast_wrong\n");
        Tally real = run(REAL, true, seed, dbs);
        tsv.append(real.row("real")).append('\n');
        System.out.println("real bound: " + real.row("real"));
        int caught = 0;
        for (String f : FAULTS) {
            Tally t = run(fault(f), false, seed, dbs);
            tsv.append(t.row("fault:" + f)).append('\n');
            System.out.println("fault " + f + ": " + t.row(f) + (t.failed() ? "  -> caught" : "  -> NOT CAUGHT"));
            if (t.failed()) caught++;
        }
        long[] asComputed = asComputed(seed, false), asComputedFault = asComputed(seed, true);
        tsv.append("as_computed\tcases ").append(asComputed[0]).append("\tleast_above_pair ").append(asComputed[1])
                .append("\tfault_n_plus_2_violations ").append(asComputedFault[1]).append('\n');
        System.out.println("as computed: least above pair in " + asComputed[1] + " of " + asComputed[0]
                + " tuples; fault n + 2: " + asComputedFault[1] + " of " + asComputedFault[0]
                + (asComputedFault[1] > 0 ? "  -> caught" : "  -> NOT CAUGHT"));
        boolean commonOk = true;
        for (String f : new String[]{"", "early", "uncapped"}) {
            long[] c = common(f, seed, dbs);
            boolean failed = c[1] + c[3] + c[4] + c[6] + c[8] > 0;
            String line = "common-length bound" + (f.isEmpty() ? "" : ", fault " + f) + ": values " + c[0] + " wrong " + c[1]
                    + "; pairs " + c[2] + " unsound " + c[3] + " not anti-monotone " + c[4] + "; patterns " + c[5]
                    + " above BAU " + c[6] + "; tests " + c[7] + " wrong " + c[8];
            commonOk &= f.isEmpty() ? !failed && c[2] > 0 : failed;
            tsv.append(line.replace(": ", "\t")).append('\n');
            System.out.println(line + (f.isEmpty() ? "" : failed ? "  -> caught" : "  -> NOT CAUGHT"));
        }
        Files.write(new File(out, "summary.tsv").toPath(), tsv.toString().getBytes(StandardCharsets.UTF_8));
        boolean ok = commonOk && !real.failed() && caught == FAULTS.length && real.pairs > 0 && real.tightCases > 0
                && asComputed[0] > 0 && asComputed[1] == 0 && asComputedFault[1] > 0;
        System.out.println("BackwardBoundCheck: real bound " + (real.failed() ? "FAILED" : "passed") + "; faults caught "
                + caught + "/" + FAULTS.length + " -> " + (ok ? "PASS" : "FAIL"));
        System.exit(ok ? 0 : 1);
    }

    /** {tuples, tuples where the double least term exceeds the double pair term}. */
    static long[] asComputed(long seed, boolean fault) {
        Random rnd = new Random(seed ^ 0x5DEECE66DL);
        long cases = 0, bad = 0;
        for (int i = 0; i < 2_000_000; i++) {
            long scale = 1L << (1 + rnd.nextInt(50));
            int n = 1 + rnd.nextInt(i % 3 == 0 ? 4 : 200);
            int c = rnd.nextInt(i % 4 == 0 ? 3 : 400);
            long m = c == 0 || i % 11 == 0 ? 0 : 1 + (long) (rnd.nextDouble() * scale);
            long p = c == 0 ? 0 : (i % 5 == 0 ? m : Math.min(m * c, m + (long) (rnd.nextDouble() * (double) m * c)));
            if (m > 0 && p > m * c) p = m * c;
            long v = (long) (rnd.nextDouble() * scale * n);
            double least = BackwardUpdate.leastBound(v, n, p, m, c);
            double pair = fault ? Math.min((double) (v + p) / (n + 2), Math.max((double) v / n, (double) m))
                    : BackwardUpdate.pairBound(v, n, p, m);
            cases++;
            if (least > pair) bad++;
        }
        return new long[]{cases, bad};
    }

    static Tally run(Term g, boolean checkDouble, long seed, int dbs) {
        Tally t = new Tally();
        Random rnd = new Random(seed);
        // 1. closed form against every r
        for (int i = 0; i < 20000; i++) {
            long scale = i % 4 == 0 ? 1_000_000_000_000L : 30;
            int c = rnd.nextInt(i % 5 == 0 ? 60 : 8);
            long m = c == 0 ? 0 : (i % 7 == 0 ? 0 : 1 + (long) (rnd.nextDouble() * scale));
            long p;
            switch (i % 3) {
                case 0: p = m; break;                                   // P = M
                case 1: p = m * c; break;                               // P = c M
                default: p = c == 0 ? 0 : m + (long) (rnd.nextDouble() * (m * (c - 1) + 1));
            }
            if (c == 0) { m = 0; p = 0; }
            if (p > m * Math.max(c, 1) && m > 0) p = m * c;
            long v = (long) (rnd.nextDouble() * scale * 3);
            int n = 1 + rnd.nextInt(5);
            BigInteger[] best = frac(0, 1);
            for (int r = 1; r <= c; r++) best = max(best, at(v, n, p, m, r));
            BigInteger[] got = g.of(v, n, p, m, c);
            t.closedCases++;
            if (cmp(got, best) != 0) t.closedBad++;
            if (checkDouble) {
                double d = BackwardUpdate.leastBound(v, n, p, m, c);
                double e = new java.math.BigDecimal(best[0]).divide(new java.math.BigDecimal(best[1]),
                        java.math.MathContext.DECIMAL64).doubleValue();
                if (Math.abs(d - e) > 1e-12 * Math.max(1, Math.abs(e))) t.doubleBad++;
            }
        }
        // 2. bound and anti-monotonicity on random databases
        for (int d = 0; d < dbs; d++) {
            List<int[][]> db = new ArrayList<>();                     // per sequence: {items, tids, utilities}
            int nSeq = 1 + rnd.nextInt(3);
            for (int s = 0; s < nSeq; s++) db.add(randomSeq(rnd));
            Map<String, Pat> pats = enumerate(db);
            Map<String, BigInteger[]> bau = new HashMap<>(), pair = new HashMap<>();
            for (Pat pt : pats.values()) {
                bau.put(pt.key, bound(pt, db, g));
                pair.put(pt.key, bound(pt, db, PAIR));
            }
            for (Pat sigma : pats.values()) {
                t.patterns++;
                if (cmp(bau.get(sigma.key), pair.get(sigma.key)) > 0) t.pairBad++;
            }
            for (Pat beta : pats.values()) {
                for (int r = 1; r < beta.flat.length; r++) {
                    Pat sigma = pats.get(key(suffix(beta.flat, r)));
                    if (sigma == null) throw new IllegalStateException("suffix of an occurring pattern does not occur");
                    t.pairs++;
                    BigInteger au = BigInteger.ZERO;
                    for (Map<Integer, Long> perK : beta.u.values()) {
                        long b = 0;
                        for (long x : perK.values()) b = Math.max(b, x);
                        au = au.add(BigInteger.valueOf(b));
                    }
                    if (cmp(new BigInteger[]{au, BigInteger.valueOf(beta.flat.length)}, bau.get(sigma.key)) > 0) t.soundBad++;
                    if (cmp(bau.get(beta.key), bau.get(sigma.key)) > 0) t.antiBad++;
                }
            }
        }
        // 3. the sequence of the proof attains g
        for (int i = 0; i < 600; i++) {
            int c = rnd.nextInt(6), n = 1 + rnd.nextInt(2);
            long m = c == 0 ? 0 : rnd.nextInt(10);
            long p = c == 0 ? 0 : (m == 0 ? 0 : m + rnd.nextInt((int) (m * (c - 1) + 1)));
            long v = rnd.nextInt(25);
            long q = m == 0 ? c : p / m;
            int L = c + n;
            int[] items = new int[L], tids = new int[L], uts = new int[L];
            for (int k = 0; k < c; k++) {
                items[k] = 100 + k; tids[k] = k;
                uts[k] = (int) (k < q ? m : (k == q ? p - q * m : 0));
            }
            long left = v;
            for (int k = 0; k < n; k++) {
                items[c + k] = 1 + k; tids[c + k] = c + k;
                uts[c + k] = (int) (k == n - 1 ? left : left / 2);
                left -= uts[c + k];
            }
            List<int[][]> db = new ArrayList<>();
            db.add(new int[][]{items, tids, uts});
            Map<String, Pat> pats = enumerate(db);
            int[][] sigma = new int[n][];
            for (int k = 0; k < n; k++) sigma[k] = new int[]{1 + k, k};
            BigInteger[] best = frac(0, 1);
            for (Pat beta : pats.values()) {
                int r = beta.flat.length - n;
                if (r < 1 || !key(suffix(beta.flat, r)).equals(key(sigma))) continue;
                long b = 0;
                for (long x : beta.u.get(0).values()) b = Math.max(b, x);
                best = max(best, frac(b, beta.flat.length));
            }
            t.tightCases++;
            if (cmp(best, g.of(v, n, p, m, c)) != 0) t.tightBad++;
        }
        return t;
    }

    /** A pattern: flat list of {item, itemset index}, and per sequence the largest utility per start position. */
    static final class Pat {
        String key; int[][] flat;
        Map<Integer, Map<Integer, Long>> u = new HashMap<>();
    }

    static int[][] randomSeq(Random rnd) {
        int nIs = 1 + rnd.nextInt(4);
        List<int[]> pos = new ArrayList<>();
        for (int t = 0; t < nIs && pos.size() < 7; t++) {
            int size = 1 + rnd.nextInt(2);
            java.util.TreeSet<Integer> its = new java.util.TreeSet<>();
            while (its.size() < size) its.add(1 + rnd.nextInt(4));
            for (int it : its) if (pos.size() < 7) pos.add(new int[]{it, t, rnd.nextInt(10)});
        }
        int[][] s = new int[3][pos.size()];
        for (int k = 0; k < pos.size(); k++) { s[0][k] = pos.get(k)[0]; s[1][k] = pos.get(k)[1]; s[2][k] = pos.get(k)[2]; }
        return s;
    }

    /**
     * The common-length bound ({@link BackwardUpdate.CommonBound}) on random databases, in exact arithmetic: every h_r
     * equals its definition; au(beta) <= BAU*(sigma), BAU*(beta) <= BAU*(sigma) for every proper backward extension beta
     * of sigma, and BAU*(sigma) <= BAU(sigma); and the threshold test agrees with BAU*(sigma) >= threshold.
     * Returns {values, wrong values, pairs, unsound, not anti-monotone, patterns, above BAU, tests, wrong tests}.
     */
    static long[] common(String fault, long seed, int dbs) {
        long[] t = new long[9];
        Random rnd = new Random(seed * 31 + 7);
        BackwardUpdate.CommonBound cb = new BackwardUpdate.CommonBound();
        cb.fault = fault;
        for (int d = 0; d < dbs; d++) {
            List<int[][]> db = new ArrayList<>();
            int nSeq = 1 + rnd.nextInt(4);
            List<long[]> pres = new ArrayList<>(), pmxs = new ArrayList<>();
            long totalU = 0;
            for (int s = 0; s < nSeq; s++) {
                db.add(randomSeq(rnd));
                int[] ut = db.get(s)[2];
                long[] p = new long[ut.length], m = new long[ut.length];
                for (int k = 1; k < ut.length; k++) { p[k] = p[k - 1] + ut[k - 1]; m[k] = Math.max(m[k - 1], ut[k - 1]); }
                for (int x : ut) totalU += x;
                pres.add(p); pmxs.add(m);
            }
            Map<String, Pat> pats = enumerate(db);
            Map<String, BigInteger[]> star = new HashMap<>();
            for (Pat pt : pats.values()) {
                int n = pt.flat.length;
                BackwardUpdate.NodeBuilder nb = new BackwardUpdate.NodeBuilder();
                for (int s = 0; s < nSeq; s++) if (pt.u.containsKey(s))
                    for (Map.Entry<Integer, Long> e : new java.util.TreeMap<>(pt.u.get(s)).entrySet()) nb.add(s, e.getKey(), e.getValue());
                BackwardUpdate.Node node = nb.build();
                long[] h = cb.values(node, n, pres, pmxs);
                BigInteger[] best = frac(0, 1);
                for (int r = 1; r <= 8; r++) {
                    long want = 0;
                    for (int s : pt.u.keySet()) {
                        long b = 0;
                        for (Map.Entry<Integer, Long> e : pt.u.get(s).entrySet()) if (e.getKey() >= r)
                            b = Math.max(b, e.getValue() + Math.min(pres.get(s)[e.getKey()], r * pmxs.get(s)[e.getKey()]));
                        want += b;
                    }
                    long got = r < h.length ? h[r] : 0;
                    t[0]++;
                    if (got != want) t[1]++;
                    best = max(best, frac(got, n + r));
                }
                star.put(pt.key, best);
                t[5]++;
                if (cmp(best, bound(pt, db, REAL)) > 0) t[6]++;
                for (double xi : new double[]{0.02, 0.1, 0.3, 0.6}) if (totalU > 0) {
                    ExactThreshold ex = new ExactThreshold(xi, totalU);
                    long maxLen = ex.denominator().divide(ex.numerator()).longValue();
                    boolean want = false;       // some r with n + r <= 1 / xi and h_r >= (n + r) xi totalU
                    for (int r = 1; r < h.length && n + r <= maxLen; r++) want |= ex.meets(h[r], n + r);
                    t[7]++;
                    if (cb.reaches(node, n, pres, pmxs, ex, maxLen) != want) t[8]++;
                }
            }
            for (Pat beta : pats.values()) for (int r = 1; r < beta.flat.length; r++) {
                BigInteger[] sigma = star.get(key(suffix(beta.flat, r)));
                BigInteger au = BigInteger.ZERO;
                for (Map<Integer, Long> perK : beta.u.values()) au = au.add(BigInteger.valueOf(perK.values().stream().mapToLong(x -> x).max().getAsLong()));
                t[2]++;
                if (cmp(new BigInteger[]{au, BigInteger.valueOf(beta.flat.length)}, sigma) > 0) t[3]++;
                if (cmp(star.get(beta.key), sigma) > 0) t[4]++;
            }
        }
        return t;
    }

    /** Every subset of positions of every sequence, grouped by the pattern it spells. */
    static Map<String, Pat> enumerate(List<int[][]> db) {
        Map<String, Pat> out = new HashMap<>();
        for (int s = 0; s < db.size(); s++) {
            int[][] seq = db.get(s);
            int L = seq[0].length;
            for (int mask = 1; mask < (1 << L); mask++) {
                int n = Integer.bitCount(mask);
                int[][] flat = new int[n][];
                long util = 0;
                int j = 0, first = -1, lastT = -1, isIdx = -1;
                for (int k = 0; k < L; k++) {
                    if ((mask >> k & 1) == 0) continue;
                    if (first < 0) first = k;
                    if (seq[1][k] != lastT) { isIdx++; lastT = seq[1][k]; }
                    flat[j++] = new int[]{seq[0][k], isIdx};
                    util += seq[2][k];
                }
                String key = key(flat);
                Pat p = out.computeIfAbsent(key, x -> { Pat q = new Pat(); q.key = x; q.flat = flat; return q; });
                p.u.computeIfAbsent(s, x -> new HashMap<>()).merge(first, util, Math::max);
            }
        }
        return out;
    }

    static int[][] suffix(int[][] flat, int r) {
        int[][] out = new int[flat.length - r][];
        int base = flat[r][1];
        for (int k = r; k < flat.length; k++) out[k - r] = new int[]{flat[k][0], flat[k][1] - base};
        return out;
    }

    static String key(int[][] flat) {
        StringBuilder b = new StringBuilder();
        for (int[] e : flat) b.append(e[0]).append(':').append(e[1]).append(' ');
        return b.toString();
    }

    /** sum over sequences of max over start positions k of the term at (u(sigma, S, k), |sigma|, P_k, M_k, k). */
    static BigInteger[] bound(Pat pt, List<int[][]> db, Term g) {
        BigInteger[] sum = frac(0, 1);
        for (Map.Entry<Integer, Map<Integer, Long>> e : pt.u.entrySet()) {
            int[] ut = db.get(e.getKey())[2];
            BigInteger[] best = frac(0, 1);
            for (Map.Entry<Integer, Long> kv : e.getValue().entrySet()) {
                int k = kv.getKey();
                long p = 0, m = 0;
                for (int i = 0; i < k; i++) { p += ut[i]; m = Math.max(m, ut[i]); }
                best = max(best, g.of(kv.getValue(), pt.flat.length, p, m, k));
            }
            sum = add(sum, best);
        }
        return sum;
    }
}
