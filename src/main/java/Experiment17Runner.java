// SPDX-License-Identifier: MIT

import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.FileReader;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStreamWriter;
import java.io.Writer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Experiment 17: cost of one batch with the reading of its input inside the clock.
 *
 * <p>Arms: {@code IncHAUSP-BT} ({@link IncHAUSP_BT}); {@code IncHAUSP-BT[forward]}, the same code over the sequences in
 * their own order; {@code EHAUSM-2020} ({@link EhausmTruong2020}) and {@code U-HPAUSM-2025} ({@link UhpausmDuong2025}),
 * which keep nothing between batches and mine the accumulated database at every batch.
 *
 * <p>What the clock covers, from its start to the result in memory: the incremental arms read the new part of the batch
 * from a file, change the structures of the changed sequences, and update the tree; a re-mining arm reads the whole
 * accumulated database from a file, builds its structures and searches. All arms use the same reader ({@link #read}). The
 * file holds one line per customer, was written and flushed to the device just before the clock starts, and is in the
 * page cache for every arm. Writing it, and a forced collection before every batch, are outside the clock, and so is any
 * output of patterns. The harness keeps no copy of the database on the heap.
 *
 * <p>Batch 0 loads the base database and has its own row, like the others.
 *
 * <p>{@code --mode}, a run each:
 * <ul>
 *   <li>{@code time} (default): the phases of every batch, System.nanoTime;</li>
 *   <li>{@code memory}: the largest live heap over the batch and the live heap after it, each read right after a forced
 *       collection. The arm itself is sampled after reading the input and at the end of the batch; in between, a thread
 *       takes a sample whenever the arm has run {@code --sample-growth} (default 0.1) longer than at the sample before,
 *       collections not counted, starting at 0.2 ms. The number of samples does not depend much on the length of a batch
 *       that way, and it has its own column. The list of objects read from the file is emptied as soon as the arm has built its
 *       structures from it, in every arm. Four columns: the heap once the file is read (live_read_bytes), the largest value until it is emptied
 *       (live_build_bytes), the largest value after that (live_work_bytes), and the larger of the last two (live_peak_bytes).
 *       The run has no usable time and its file has no time column;</li>
 *   <li>{@code result}: the number of patterns, their number by length and a SHA-256 over the sorted lines
 *       "pattern TAB utility"; no time column either.</li>
 * </ul>
 *
 * <p>One JVM runs one arm, one cell and one repetition: {@code --algo ARM --dataset name-schedule --xi X --rep K
 * [--cap C] [--mode M] [--limit-s S]}. A batch over the limit gets a row with status OT and ends the run,
 * and so does a batch that runs out of heap, with status OOM.
 */
public class Experiment17Runner {
    static final String CELL = "dataset,schedule,xi,arm,cap,rep,batch,lines,appended,sequences,patterns,";
    static final String WORK = "nodes,tree_size,occurrences,mined_again,positions_changed,positions_evaluated,";
    static final String TIME = CELL + WORK + "read_ns,build_ns,update_ns,search_ns,total_ns,gc_ms,status";
    static final String MEMORY = CELL + WORK + "live_peak_bytes,live_read_bytes,live_build_bytes,live_work_bytes,live_end_bytes,samples,status";
    static final String RESULT = CELL + WORK + "digest,lengths,status";
    static final String BT = "IncHAUSP-BT", FORWARD = "IncHAUSP-BT[forward]", EHAUSM = "EHAUSM-2020",
            UHPAUSM = "U-HPAUSM-2025";
    private static final Object WRITE_LOCK = new Object();

    public static void main(String[] args) throws Exception {
        ExperimentConfig.ExperimentSpec spec = ExperimentConfig.EXP17;
        int rep = 1, threads = 0;
        double xi = Double.NaN, limitS = 3600, cap = 10;
        String mode = "time";
        double growth = 0.1;
        for (int i = 0; i + 1 < args.length; i++) {
            if (args[i].equals("--rep")) rep = Integer.parseInt(args[i + 1]);
            if (args[i].equals("--threads")) threads = Integer.parseInt(args[i + 1]);
            if (args[i].equals("--xi")) xi = Double.parseDouble(args[i + 1]);
            if (args[i].equals("--cap")) cap = Double.parseDouble(args[i + 1]);
            if (args[i].equals("--mode")) mode = args[i + 1];
            if (args[i].equals("--sample-growth")) growth = Double.parseDouble(args[i + 1]);
            if (args[i].equals("--limit-s")) limitS = Double.parseDouble(args[i + 1]);
        }
        if (Double.isNaN(xi) || xi <= 0) throw new IllegalArgumentException("experiment 17 needs --xi X (X > 0)");
        if (!cap(cap)) throw new IllegalArgumentException("--cap must be positive, got " + cap);
        if (!mode.equals("time") && !mode.equals("memory") && !mode.equals("result")) {
            throw new IllegalArgumentException("--mode is time, memory or result, got " + mode);
        }
        String[] arms = ExperimentConfig.filteredAlgos(spec);
        List<ExperimentConfig.DatasetRun> runs = ExperimentConfig.filteredRuns(spec);
        if (arms.length != 1 || runs.size() != 1) {
            throw new IllegalArgumentException("experiment 17 runs one arm on one cell per JVM: got " + arms.length
                    + " arm(s) and " + runs.size() + " dataset(s); give --algo and --dataset");
        }
        String arm = arms[0];
        boolean uhpausm = arm.equals(UHPAUSM), remine = uhpausm || arm.equals(EHAUSM), memory = mode.equals("memory"), result = mode.equals("result");
        String header = memory ? MEMORY : result ? RESULT : TIME;
        File csv = new File(spec.outputDir(), memory ? "experiment17_live_heap.csv" : result ? "experiment17_results.csv" : spec.logFileName);
        csv.getAbsoluteFile().getParentFile().mkdirs();
        Path dir = java.nio.file.Paths.get(runs.get(0).dataset.seqPath).getParent();
        Experiment15Runner.verifyInputs(dir);
        String name = dir.getFileName().toString();
        int dash = name.lastIndexOf('-');
        String[] tok = new String(Files.readAllBytes(dir.resolve("keys.txt")), StandardCharsets.UTF_8).trim().split("\\s+");
        int[] keys = new int[tok.length];
        for (int i = 0; i < tok.length; i++) keys[i] = Integer.parseInt(tok[i]);
        tok = new String(Files.readAllBytes(dir.resolve("sizes.txt")), StandardCharsets.UTF_8).trim().split(",");
        int[] sizes = new int[tok.length];
        int total = 0;
        for (int i = 0; i < tok.length; i++) total += sizes[i] = Integer.parseInt(tok[i].trim());
        if (total != keys.length) throw new IllegalStateException(dir + ": " + keys.length + " keys, sizes add up to " + total);
        tok = null;

        IncHAUSP_BT bt = null;
        if (!remine) {
            bt = new IncHAUSP_BT(xi);
            bt.forward = arm.equals(FORWARD);
            bt.cap = cap;
            bt.threads = Math.max(1, threads);
            bt.collect = result;
        }
        if (threads > 0) {
            if (remine) throw new IllegalArgumentException("--threads is for the incremental arms");
            arm += "[threads=" + threads + "]";            // part of the identity of the row
        }
        String capText = remine ? "0" : Double.toString(cap);
        File work = new File("build/batch-input");
        work.mkdirs();
        File input = new File(work, "input-" + ProcessHandle.current().pid() + ".txt"), spare = new File(input.getPath() + ".next");
        input.deleteOnExit();
        spare.deleteOnExit();
        Set<Integer> seen = new HashSet<>();
        long base = memory ? live() : 0;
        Sampler sampler = memory ? new Sampler(growth) : null;
        int line = 0;
        try (BufferedReader in = new BufferedReader(new FileReader(dir.resolve("db_seq.txt").toFile(), StandardCharsets.US_ASCII), 1 << 20)) {
            for (int b = 0; b < sizes.length; b++) {
                Map<Integer, StringBuilder> part = new LinkedHashMap<>();
                int appended = 0;
                for (int i = 0; i < sizes[b]; i++) {
                    int key = keys[line++];
                    String s = in.readLine();
                    if (seen.contains(key)) appended++;
                    part.computeIfAbsent(key, k -> new StringBuilder()).append(s, 0, s.lastIndexOf("-2"));
                }
                seen.addAll(part.keySet());
                writeInput(input, spare, part, remine && b > 0);
                part = null;
                String prefix = String.join(",", name.substring(0, dash), name.substring(dash + 1), Double.toString(xi), arm, capText,
                        Integer.toString(rep), Integer.toString(b), Integer.toString(sizes[b]), Integer.toString(appended), Integer.toString(seen.size()));
                AtomicBoolean finished = new AtomicBoolean(false);
                Thread watchdog = watchdog(csv, header, prefix, limitS, finished, input, spare);
                System.gc();
                if (memory && remine) base = live();
                if (memory) sampler.begin();
                long gc0 = HAUSP_UB.gcMillis(), t0 = System.nanoTime();
                List<Sequence> db = null;
                EhausmTruong2020 eh = null;
                UhpausmDuong2025 uh = null;
                RunResult r = null;
                long t1 = 0, readBytes = 0;
                try {
                    db = read(input);
                    t1 = System.nanoTime();
                    Runnable onLoaded = null;
                    if (memory) {
                        readBytes = sampler.take();
                        List<Sequence> list = db;
                        onLoaded = () -> sampler.release(list);
                    }
                    if (uhpausm) {
                        uh = new UhpausmDuong2025(xi);
                        uh.collect = result;
                        uh.onLoaded = onLoaded;
                        r = uh.processBatch(db, b);
                    } else if (remine) {
                        eh = new EhausmTruong2020(xi);
                        eh.collect = result;
                        eh.onLoaded = onLoaded;
                        r = eh.processBatch(db, b);
                    } else {
                        bt.onLoaded = onLoaded;
                        r = bt.processBatch(db, b);
                    }
                } catch (OutOfMemoryError e) {
                    bt = null; eh = null; uh = null; db = null;
                    stop(csv, header, prefix, "OOM", finished, input, spare);
                }
                if (memory) sampler.finish();
                long t2 = System.nanoTime(), gc1 = HAUSP_UB.gcMillis();
                synchronized (WRITE_LOCK) { finished.set(true); }   // from here the watchdog writes nothing
                watchdog.interrupt();
                String row = prefix + "," + r.hauspFound + "," + (remine
                        ? String.join(",", Long.toString(uhpausm ? uh.nodes : eh.nodes), "0", "0", "0", "0", "0")
                        : String.join(",", Long.toString(bt.nodes), Long.toString(bt.size), Long.toString(bt.stored), bt.remined ? "1" : "0",
                                Long.toString(bt.readDelta), Long.toString(bt.readFull)));
                if (memory) {
                    eh = null; uh = null; r = null; db = null;
                    long end = live();
                    long build = sampler.peak[0] - base, after = Math.max(sampler.peak[1], end) - base;
                    row += "," + String.join(",", Long.toString(Math.max(build, after)), Long.toString(readBytes - base), Long.toString(build),
                            Long.toString(after), Long.toString(end - base), Long.toString(sampler.samples));
                } else if (result) {
                    row += "," + digest(uhpausm ? uh.results : remine ? eh.results : bt.results(), r.hauspFound);
                } else {
                    long build = uhpausm ? uh.lastBuildNanos : remine ? eh.lastBuildNanos : bt.lastMaintNanos, update = remine ? 0 : bt.lastDeltaNanos;
                    long search = uhpausm ? uh.lastSearchNanos : remine ? eh.lastSearchNanos : bt.lastFullNanos;
                    row += "," + String.join(",", Long.toString(t1 - t0), Long.toString(build), Long.toString(update), Long.toString(search),
                            Long.toString(t2 - t0), Long.toString(gc1 - gc0));
                }
                write(csv, header, row + ",OK");
                System.out.println("[exp17] " + row + ",OK");
            }
        } finally {
            input.delete();
            spare.delete();
        }
    }

    private static boolean cap(double c) { return c > 0 && !Double.isInfinite(c); }

    /**
     * Writes the input of a batch, one line "key : item[utility] ... -1 ... -2" per customer, in order of first arrival,
     * and flushes it to the device. With {@code join}, {@code input} holds the accumulated database of the batch before
     * and the new parts are appended to the lines of their customers; only the new parts are held in memory.
     */
    static void writeInput(File input, File spare, Map<Integer, StringBuilder> part, boolean join) throws IOException {
        File to = join ? spare : input;
        try (FileOutputStream out = new FileOutputStream(to); Writer w = new BufferedWriter(new OutputStreamWriter(out, StandardCharsets.US_ASCII), 1 << 20)) {
            if (join) {
                try (BufferedReader in = new BufferedReader(new FileReader(input, StandardCharsets.US_ASCII), 1 << 20)) {
                    for (String s; (s = in.readLine()) != null; ) {
                        StringBuilder add = part.remove(Integer.parseInt(s.substring(0, s.indexOf(' '))));
                        if (add == null) w.write(s);
                        else {
                            w.write(s, 0, s.length() - 2);
                            w.append(add).write("-2");
                        }
                        w.write('\n');
                    }
                }
            }
            for (Map.Entry<Integer, StringBuilder> e : part.entrySet()) {
                w.write(e.getKey() + " : ");
                w.append(e.getValue()).write("-2\n");
            }
            w.flush();
            out.getFD().sync();
        }
        if (join) Files.move(spare.toPath(), input.toPath(), java.nio.file.StandardCopyOption.REPLACE_EXISTING);
    }

    /** One pass over the bytes of a file of {@link #writeInput}. */
    static List<Sequence> read(File f) throws IOException {
        List<Sequence> db = new ArrayList<>();
        byte[] buf = new byte[1 << 16];
        try (InputStream in = new FileInputStream(f)) {
            Sequence s = null;
            Itemset is = new Itemset();
            long v = 0;
            int item = 0;
            boolean neg = false, digit = false;
            for (int n; (n = in.read(buf)) > 0; ) for (int i = 0; i < n; i++) {
                int c = buf[i];
                if (c >= '0' && c <= '9') { v = 10 * v + c - '0'; digit = true; continue; }
                if (c == '-') { neg = true; continue; }
                if (c == '[') item = (int) v;
                else if (c == ']') is.items.add(new ItemQ(item, Math.toIntExact(v), v));
                else if (digit) {
                    if (neg) { if (v == 1 && !is.items.isEmpty()) { s.addItemset(is); is = new Itemset(); } }
                    else if (c == ' ' && s == null) s = new Sequence((int) v);
                }
                if (c == '\n') { db.add(s); s = null; }
                v = 0; neg = digit = false;
            }
        }
        return db;
    }

    /** "sha256,length:count|length:count..." of a result set; checks its size against the count the arm reports. */
    private static String digest(Map<String, Long> r, long found) throws Exception {
        if (r.size() != found) throw new IllegalStateException(r.size() + " patterns collected, " + found + " counted");
        MessageDigest d = MessageDigest.getInstance("SHA-256");
        TreeMap<Integer, Integer> lengths = new TreeMap<>();
        for (Map.Entry<String, Long> e : (r instanceof TreeMap ? r : new TreeMap<>(r)).entrySet()) {
            d.update((e.getKey() + "\t" + e.getValue() + "\n").getBytes(StandardCharsets.UTF_8));
            int items = 0;
            boolean in = false;
            for (int i = 0; i < e.getKey().length(); i++) {
                boolean digit = Character.isDigit(e.getKey().charAt(i));
                if (digit && !in) items++;
                in = digit;
            }
            lengths.merge(items, 1, Integer::sum);
        }
        StringBuilder h = new StringBuilder();
        for (byte x : d.digest()) h.append(String.format("%02x", x));
        h.append(',');
        for (Map.Entry<Integer, Integer> e : lengths.entrySet()) h.append(e.getKey()).append(':').append(e.getValue()).append('|');
        if (!lengths.isEmpty()) h.setLength(h.length() - 1);
        return h.toString();
    }

    /** Drops the sequences of a list, and its array. */
    static void empty(List<Sequence> list) {
        list.clear();
        ((ArrayList<Sequence>) list).trimToSize();
    }

    private static long live() {
        System.gc();
        return Runtime.getRuntime().totalMemory() - Runtime.getRuntime().freeMemory();
    }

    /** Reads the live heap during a batch; the time between two samples grows with the time the arm has run. */
    private static final class Sampler {
        static final long FIRST = 200_000;       // ns
        final double growth;
        final long[] peak = new long[2];         // before and after the input list is emptied
        int phase;
        long samples, ran, last;                 // all guarded by this; ran: time outside samples since begin
        boolean on;

        Sampler(double growth) {
            this.growth = growth;
            Thread t = new Thread(() -> {
                for (long next = FIRST; ; ) {
                    synchronized (this) {
                        if (!on) next = FIRST;
                        else if (ran + System.nanoTime() - last >= next) {
                            sample();
                            next = Math.max(ran + FIRST, (long) (ran * (1 + this.growth)));
                        }
                    }
                    Thread.onSpinWait();
                }
            }, "exp17-heap");
            t.setDaemon(true);
            t.start();
        }

        synchronized void begin() { peak[0] = peak[1] = samples = ran = phase = 0; on = true; last = System.nanoTime(); }
        synchronized long take() { return sample(); }
        /** Ends the first phase: a last sample with the input list on the heap, then one without it. */
        synchronized void release(List<Sequence> list) {
            sample();
            empty(list);
            phase = 1;
            sample();
        }
        synchronized void finish() { sample(); on = false; }

        private long sample() {
            ran += System.nanoTime() - last;
            long now = live();
            peak[phase] = Math.max(peak[phase], now);
            samples++;
            last = System.nanoTime();
            return now;
        }
    }

    private static void write(File csv, String header, String row) {
        synchronized (WRITE_LOCK) {
            try (BufferedWriter w = CSVLogger.openForAppend(csv, header)) {
                w.write(row);
                w.newLine();
            } catch (IOException e) {
                throw new IllegalStateException("cannot write " + csv, e);
            }
        }
    }

    /** A daemon that, if not interrupted within the limit, writes the OT row of the batch and halts the JVM. */
    private static Thread watchdog(File csv, String header, String prefix, double limitS, AtomicBoolean finished, File input, File spare) {
        Thread t = new Thread(() -> {
            try {
                Thread.sleep((long) (limitS * 1000));
            } catch (InterruptedException e) {
                return;
            }
            stop(csv, header, prefix, "OT", finished, input, spare);
        }, "exp17-watchdog");
        t.setDaemon(true);
        t.start();
        return t;
    }

    /** Writes the row of a batch that did not finish, with this status and -1 in every measured column, and halts the JVM. */
    private static void stop(File csv, String header, String prefix, String status, AtomicBoolean finished, File input, File spare) {
        synchronized (WRITE_LOCK) {
            if (finished.get()) return;
            StringBuilder row = new StringBuilder(prefix);
            int fields = header.split(",").length - prefix.split(",").length - 1;
            for (int i = 0; i < fields; i++) row.append(",-1");
            row.append(',').append(status);
            write(csv, header, row.toString());
            System.out.println("[exp17] " + row);
            System.out.flush();
            input.delete();
            spare.delete();
            Runtime.getRuntime().halt(0);
        }
    }
}
