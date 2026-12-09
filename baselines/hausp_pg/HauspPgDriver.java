// SPDX-License-Identifier: MIT
// Driver for the public HAUSP-PG code (github.com/HNUSCS-DMLab/hausp-pg). It is compiled together with that code,
// unmodified, and lives in its package only to reach the two package-private phases of HAUSP_PG_Algo.runAlgo().
// No line of the HAUSP-PG code is copied here.
package src.HAUSP_PG;

import java.io.BufferedWriter;
import java.io.File;
import java.io.FileWriter;
import java.io.IOException;
import java.lang.management.GarbageCollectorMXBean;
import java.lang.management.ManagementFactory;
import java.lang.management.MemoryPoolMXBean;
import java.lang.management.MemoryType;
import java.net.InetAddress;
import java.security.MessageDigest;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Runs HAUSP-PG as the static re-miner of experiment 16: on the database accumulated after every batch, one fresh
 * HAUSP_PG_Algo per batch. runAlgo() is not called, because its clock also covers writing the output file; instead
 * the driver times the two phases it calls, each with System.nanoTime:
 * <ul>
 *   <li>load: getDBFromTxt_Reduce (reads the text file, computes minAU, builds the sequence structures; it is the
 *       only entry point of the code, so text parsing cannot be separated from building);</li>
 *   <li>search: firstUSpan (the whole mining).</li>
 * </ul>
 * The published code records no pattern (every call of recordPattern is commented out), so the driver reports the
 * pattern count hauspNum and the candidate count candidateNum. It refuses a batch whose minAU or whose number of
 * sequences differs from manifest.json, since getDBFromTxt_Reduce prints and swallows any exception while reading.
 *
 * <p>Usage: java -cp build/hausp-pg/classes src.HAUSP_PG.HauspPgDriver --input DIR --xi X --csv FILE
 * --dataset NAME --schedule L5|W8 --rep N --manifest-sha256 HEX [--limit-s 1800]
 *
 * <p>Before the first batch, outside every clock, it checks that manifest.json has the SHA-256 the plan pins and that
 * every cumulative file has the SHA-256 the manifest records, so the input that ran is the input verified on the
 * development machine. Each run first appends a provenance line (# ...) to the CSV: commit and state of this
 * repository, JVM, -Xmx, host, the HAUSP-PG commit of the build, the manifest hash and the arguments.
 */
public final class HauspPgDriver {
    static final String HEADER = "dataset,schedule,xi,arm,rep,batch,lines,appended,sequences,patterns,candidates,"
            + "maint_ns,maint_gc_ms,search_ns,search_gc_ms,heap_peak_bytes,heap_live_bytes,status";
    static final String ARM = "HAUSP-PG";
    static final Object LOCK = new Object();

    public static void main(String[] args) throws Exception {
        String input = null, csv = null, dataset = null, schedule = null, manifestSha = null;
        double xi = Double.NaN, limitS = 1800;
        int rep = -1;
        for (int i = 0; i < args.length; i++) {
            switch (args[i]) {
                case "--input": input = args[++i]; break;
                case "--xi": xi = Double.parseDouble(args[++i]); break;
                case "--csv": csv = args[++i]; break;
                case "--dataset": dataset = args[++i]; break;
                case "--schedule": schedule = args[++i]; break;
                case "--rep": rep = Integer.parseInt(args[++i]); break;
                case "--limit-s": limitS = Double.parseDouble(args[++i]); break;
                case "--manifest-sha256": manifestSha = args[++i]; break;
                default: throw new IllegalArgumentException("unknown argument " + args[i]);
            }
        }
        if (input == null || csv == null || dataset == null || schedule == null || rep < 1 || Double.isNaN(xi)
                || manifestSha == null) {
            throw new IllegalArgumentException("give --input --xi --csv --dataset --schedule --rep --manifest-sha256");
        }
        Path dir = Paths.get(input);
        byte[] manifestBytes = Files.readAllBytes(dir.resolve("manifest.json"));
        String gotSha = sha256(manifestBytes);
        if (!gotSha.equals(manifestSha)) {
            throw new IllegalStateException(dir.resolve("manifest.json") + " has SHA-256 " + gotSha + ", the plan pins "
                    + manifestSha + "; rebuild the input with make_input.py from the verified datasets");
        }
        String manifest = new String(manifestBytes, StandardCharsets.UTF_8);
        if (!manifest.contains("\"int_safe\": true")) throw new IllegalStateException(dir + ": manifest is not int-safe");
        double manifestXi = Double.parseDouble(field(manifest, "\"xi\": ([^,\\s]+)").get(0));
        if (manifestXi != xi) throw new IllegalStateException("manifest xi " + manifestXi + " != --xi " + xi);
        List<String> seqs = field(manifest, "\"sequences\": (\\d+)");
        List<String> lines = field(manifest, "\"lines_in_batch\": (\\d+)");
        List<String> totals = field(manifest, "\"total_utility\": (\\d+)");
        List<String> fileShas = field(manifest, "\"sha256\": \"([0-9a-f]{64})\"");
        if (fileShas.size() != seqs.size() || lines.size() != seqs.size() || totals.size() != seqs.size()) {
            throw new IllegalStateException("manifest lists " + seqs.size() + " batches but " + fileShas.size()
                    + " file hashes, " + lines.size() + " batch sizes, " + totals.size() + " totals");
        }
        for (int b = 0; b < seqs.size(); b++) {
            Path f = dir.resolve("cumulative_" + b + ".txt");
            String h = sha256(Files.readAllBytes(f));
            if (!h.equals(fileShas.get(b))) {
                throw new IllegalStateException(f + " has SHA-256 " + h + ", the manifest records " + fileShas.get(b));
            }
        }
        provenance(csv, args, gotSha);

        List<MemoryPoolMXBean> heapPools = new ArrayList<>();
        for (MemoryPoolMXBean p : ManagementFactory.getMemoryPoolMXBeans()) if (p.getType() == MemoryType.HEAP) heapPools.add(p);
        String xiText = Double.toString(xi);
        int previous = 0;
        for (int b = 0; b < seqs.size(); b++) {
            int sequences = Integer.parseInt(seqs.get(b));
            int inBatch = Integer.parseInt(lines.get(b));
            int appended = inBatch - (sequences - previous);           // lines of the batch that joined an old customer
            previous = sequences;
            String prefix = String.join(",", dataset, schedule, xiText, ARM, Integer.toString(rep), Integer.toString(b),
                    Integer.toString(inBatch), Integer.toString(appended));
            String file = dir.resolve("cumulative_" + b + ".txt").toString();
            HAUSP_PG_Algo algo = new HAUSP_PG_Algo(file, xi, null);
            for (MemoryPoolMXBean p : heapPools) p.resetPeakUsage();
            AtomicBoolean finished = new AtomicBoolean(false);
            Thread watchdog = watchdog(csv, prefix, sequences, limitS, finished);
            long g0 = gcMillis(), t0 = System.nanoTime();
            algo.getDBFromTxt_Reduce(file);
            long t1 = System.nanoTime(), g1 = gcMillis();
            algo.firstUSpan();
            long t2 = System.nanoTime(), g2 = gcMillis();
            synchronized (LOCK) { finished.set(true); }
            watchdog.interrupt();
            long expectedMinAU = (long) (Long.parseLong(totals.get(b)) * xi);
            if (algo.minAU != (int) expectedMinAU || algo.uLinkListDB.length > sequences) {
                throw new IllegalStateException("batch " + b + ": minAU " + algo.minAU + " (expected " + expectedMinAU
                        + "), " + algo.uLinkListDB.length + " sequences kept of " + sequences + "; the reader failed");
            }
            long peak = 0;
            for (MemoryPoolMXBean p : heapPools) peak += p.getPeakUsage().getUsed();
            String row = String.join(",", prefix, Integer.toString(sequences), Long.toString(algo.hauspNum),
                    Long.toString(algo.candidateNum), Long.toString(t1 - t0), Long.toString(g1 - g0),
                    Long.toString(t2 - t1), Long.toString(g2 - g1), Long.toString(peak), "-1", "OK");
            write(csv, row);
            System.out.println("[hausp-pg] " + row + " minAU=" + algo.minAU);
        }
    }

    static String sha256(byte[] data) throws Exception {
        StringBuilder sb = new StringBuilder();
        for (byte x : MessageDigest.getInstance("SHA-256").digest(data)) sb.append(String.format("%02x", x));
        return sb.toString();
    }

    static String git(String... args) {
        try {
            List<String> cmd = new ArrayList<>();
            cmd.add("git");
            for (String a : args) cmd.add(a);
            Process p = new ProcessBuilder(cmd).redirectErrorStream(true).start();
            String out = new String(p.getInputStream().readAllBytes(), StandardCharsets.UTF_8).trim();
            return p.waitFor() == 0 ? out : "?";
        } catch (Exception e) {
            return "?";
        }
    }

    /** Appends "# run_id=... git=... tree=... jvm=... heap=... host=... hausp_pg=... input=... cmd=..." and,
     *  for a new file, the header after it. */
    static void provenance(String csv, String[] args, String manifestSha) throws Exception {
        String heap = "?";
        for (String a : ManagementFactory.getRuntimeMXBean().getInputArguments()) if (a.startsWith("-Xmx")) heap = a.substring(4);
        String dirty = git("status", "--porcelain", "--untracked-files=no");
        String tree = dirty.equals("?") ? "?" : dirty.isEmpty() ? "clean" : "MODIFIED(" + dirty.split("\n").length + ")";
        String build = "?";
        Path classes = Paths.get(HauspPgDriver.class.getProtectionDomain().getCodeSource().getLocation().toURI());
        Path buildTxt = classes.getParent().resolve("BUILD.txt");
        if (Files.exists(buildTxt)) {
            for (String l : Files.readAllLines(buildTxt, StandardCharsets.UTF_8)) {
                if (l.startsWith("hausp_pg_commit=")) build = l.substring(16, Math.min(l.length(), 23));
            }
        }
        String line = "# run_id=" + LocalDateTime.now().format(DateTimeFormatter.ofPattern("yyyyMMdd-HHmm"))
                + " git=" + git("rev-parse", "--short=7", "HEAD") + " jvm=" + System.getProperty("java.runtime.version")
                + " vendor=" + System.getProperty("java.vendor").replace(' ', '_') + " heap=" + heap
                + " host=" + InetAddress.getLocalHost().getHostName() + " tree=" + tree + " hausp_pg=" + build
                + " input=" + manifestSha.substring(0, 12) + " cmd=" + String.join(" ", args);
        synchronized (LOCK) {
            File f = new File(csv);
            if (f.getAbsoluteFile().getParentFile() != null) f.getAbsoluteFile().getParentFile().mkdirs();
            boolean fresh = !f.exists() || f.length() == 0;
            try (BufferedWriter w = new BufferedWriter(new FileWriter(f, true))) {
                w.write(line);
                w.newLine();
                if (fresh) { w.write(HEADER); w.newLine(); }
            }
        }
    }

    static List<String> field(String json, String regex) {
        List<String> out = new ArrayList<>();
        Matcher m = Pattern.compile(regex).matcher(json);
        while (m.find()) out.add(m.group(1));
        return out;
    }

    static long gcMillis() {
        long s = 0;
        for (GarbageCollectorMXBean g : ManagementFactory.getGarbageCollectorMXBeans()) s += Math.max(0, g.getCollectionTime());
        return s;
    }

    static void write(String csv, String row) {
        synchronized (LOCK) {
            File f = new File(csv);
            try (BufferedWriter w = new BufferedWriter(new FileWriter(f, true))) {
                w.write(row);
                w.newLine();
            } catch (IOException e) {
                throw new IllegalStateException("cannot write " + csv, e);
            }
        }
    }

    /** If not interrupted within the limit, writes the OT row of the batch and halts the JVM. */
    static Thread watchdog(String csv, String prefix, int sequences, double limitS, AtomicBoolean finished) {
        Thread t = new Thread(() -> {
            try {
                Thread.sleep((long) (limitS * 1000));
            } catch (InterruptedException e) {
                return;
            }
            synchronized (LOCK) {
                if (finished.get()) return;
                write(csv, String.join(",", prefix, Integer.toString(sequences), "-1", "-1", "-1", "-1", "-1", "-1",
                        "-1", "-1", "OT"));
                Runtime.getRuntime().halt(0);
            }
        });
        t.setDaemon(true);
        t.start();
        return t;
    }
}
