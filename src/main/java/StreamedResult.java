// SPDX-License-Identifier: MIT
import java.io.BufferedReader;
import java.io.File;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.StringJoiner;
import java.util.function.ObjLongConsumer;

/**
 * The result of one arm of experiment 17 after every batch, for a cell whose results do not fit in memory as strings; no times.
 *
 * <p>Every pattern is hashed as it is found. Columns: patterns; entering, leaving and absent_from_base as in {@link
 * ResultChange}, computed on the first 64 bits of the SHA-256 of the pattern (at 10^8 patterns, two of them share these bits
 * with a probability below 10^-3); sum, the SHA-256 values of the lines "pattern TAB utility" added modulo 2^128 (first 128
 * bits), which does not depend on the order; lengths (length:patterns, ascending); mined_again.
 * <pre>java -cp JAR StreamedResult DIRECTORY MINUTIL CAP ARM</pre>
 */
public final class StreamedResult {
    private final MessageDigest sha;
    private long[] keys = new long[1 << 16], lengths = new long[64];
    private int n;
    private long hi, lo;

    private StreamedResult() throws Exception { sha = MessageDigest.getInstance("SHA-256"); }

    private void add(String pattern, long u) {
        if (n == keys.length) keys = Arrays.copyOf(keys, n + (n >> 1));
        keys[n++] = ByteBuffer.wrap(sha.digest(pattern.getBytes(StandardCharsets.UTF_8))).getLong();
        ByteBuffer d = ByteBuffer.wrap(sha.digest((pattern + "\t" + u).getBytes(StandardCharsets.UTF_8)));
        long h = d.getLong(), l = d.getLong();
        lo += l;
        hi += h + (Long.compareUnsigned(lo, l) < 0 ? 1 : 0);
        int len = 0;
        for (int i = 0; i < pattern.length(); i++) if (pattern.charAt(i) == '(' || pattern.charAt(i) == ',') len++;
        lengths[len]++;
    }

    /** How many values of a are not in b; both sorted. */
    private static long minus(long[] a, long[] b) {
        long r = 0;
        for (int i = 0, j = 0; i < a.length; i++) {
            while (j < b.length && b[j] < a[i]) j++;
            if (j == b.length || b[j] != a[i]) r++;
        }
        return r;
    }

    public static void main(String[] a) throws Exception {
        Path dir = Paths.get(a[0]);
        double xi = Double.parseDouble(a[1]);
        String arm = a[3];
        if (!Arrays.asList(Experiment17Runner.BT, Experiment17Runner.FORWARD, Experiment17Runner.EHAUSM, Experiment17Runner.UHPAUSM).contains(arm)) throw new IllegalArgumentException(arm);
        boolean remine = arm.equals(Experiment17Runner.EHAUSM) || arm.equals(Experiment17Runner.UHPAUSM);
        Experiment15Runner.verifyInputs(dir);
        String[] key = Files.readString(dir.resolve("keys.txt")).trim().split("\\s+");
        String[] sizes = Files.readString(dir.resolve("sizes.txt")).trim().split(",");
        IncHAUSP_BT bt = new IncHAUSP_BT(xi);
        bt.cap = Double.parseDouble(a[2]);
        bt.forward = arm.equals(Experiment17Runner.FORWARD);
        bt.collect = true;
        File input = File.createTempFile("streamed-result", ".txt"), spare = new File(input.getPath() + ".next");
        input.deleteOnExit();
        spare.deleteOnExit();
        System.out.println("batch\tpatterns\tentering\tleaving\tabsent_from_base\tsum\tlengths\tmined_again");
        long[] base = null, before = null;
        int line = 0;
        try (BufferedReader in = Files.newBufferedReader(dir.resolve("db_seq.txt"))) {
            for (int b = 0; b < sizes.length; b++) {
                Map<Integer, StringBuilder> part = new LinkedHashMap<>();
                for (int i = Integer.parseInt(sizes[b].trim()); i > 0; i--) {
                    String s = in.readLine();
                    part.computeIfAbsent(Integer.parseInt(key[line++]), k -> new StringBuilder()).append(s, 0, s.lastIndexOf("-2"));
                }
                Experiment17Runner.writeInput(input, spare, part, remine && b > 0);
                List<Sequence> db = Experiment17Runner.read(input);
                StreamedResult r = new StreamedResult();
                ObjLongConsumer<String> sink = r::add;
                long found;
                if (arm.equals(Experiment17Runner.EHAUSM)) {
                    EhausmTruong2020 m = new EhausmTruong2020(xi);
                    m.collect = true;
                    m.sink = sink;
                    found = m.processBatch(db, b).hauspFound;
                } else if (arm.equals(Experiment17Runner.UHPAUSM)) {
                    UhpausmDuong2025 m = new UhpausmDuong2025(xi);
                    m.collect = true;
                    m.sink = sink;
                    found = m.processBatch(db, b).hauspFound;
                } else {
                    bt.sink = sink;
                    found = bt.processBatch(db, b).hauspFound;
                    if (!bt.remined) bt.results().forEach(r::add);
                }
                if (r.n != found) throw new IllegalStateException(r.n + " patterns taken, " + found + " counted");
                long[] now = Arrays.copyOf(r.keys, r.n);
                r.keys = null;
                Arrays.parallelSort(now);
                for (int i = 1; i < now.length; i++) if (now[i] == now[i - 1]) throw new IllegalStateException("a pattern twice, or two patterns with one hash");
                if (b == 0) base = before = now;
                StringJoiner len = new StringJoiner(" ");
                for (int i = 0; i < r.lengths.length; i++) if (r.lengths[i] > 0) len.add(i + ":" + r.lengths[i]);
                System.out.println(b + "\t" + found + "\t" + minus(now, before) + "\t" + minus(before, now) + "\t" + minus(now, base) + "\t"
                        + String.format("%016x%016x", r.hi, r.lo) + "\t" + len + "\t" + (!remine && bt.remined ? 1 : 0));
                before = now;
            }
        }
    }
}
