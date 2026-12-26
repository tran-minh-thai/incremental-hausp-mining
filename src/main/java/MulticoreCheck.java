// SPDX-License-Identifier: MIT
import java.io.BufferedReader;
import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * {@link IncHAUSP_BT} with a number of threads on one cell of experiment 17: after every batch the counters and a value over the
 * whole stored tree, to be compared between numbers of threads. With "profile", also the balance of the two parallel phases:
 * elapsed ms, ms spent in all tasks, ms of the longest task.
 * <pre>java -cp JAR MulticoreCheck DIRECTORY MINUTIL CAP THREADS [profile]</pre>
 */
public final class MulticoreCheck {
    public static void main(String[] a) throws Exception {
        Path dir = Paths.get(a[0]);
        Experiment15Runner.verifyInputs(dir);
        String[] key = Files.readString(dir.resolve("keys.txt")).trim().split("\\s+");
        String[] sizes = Files.readString(dir.resolve("sizes.txt")).trim().split(",");
        IncHAUSP_BT bt = new IncHAUSP_BT(Double.parseDouble(a[1]));
        bt.cap = Double.parseDouble(a[2]);
        bt.threads = Integer.parseInt(a[3]);
        bt.profile = a.length > 4;
        File input = File.createTempFile("multicore", ".txt"), spare = new File(input.getPath() + ".next");
        input.deleteOnExit();
        System.out.println("batch\tpatterns\tnodes\tsize\tmined_again\tchanged\tevaluated\tstate" + (bt.profile
                ? "\tstore_ms\tdiff_ms\tdiff_tasks_ms\tdiff_longest_ms\teval_ms\teval_tasks_ms\teval_longest_ms\trest_ms" : ""));
        int line = 0;
        try (BufferedReader in = Files.newBufferedReader(dir.resolve("db_seq.txt"))) {
            for (int b = 0; b < sizes.length; b++) {
                Map<Integer, StringBuilder> part = new LinkedHashMap<>();
                for (int i = Integer.parseInt(sizes[b].trim()); i > 0; i--) {
                    String s = in.readLine();
                    part.computeIfAbsent(Integer.parseInt(key[line++]), k -> new StringBuilder()).append(s, 0, s.lastIndexOf("-2"));
                }
                Experiment17Runner.writeInput(input, spare, part, false);
                List<Sequence> db = Experiment17Runner.read(input);
                System.gc();
                long found = bt.processBatch(db, b).hauspFound;
                StringBuilder r = new StringBuilder(b + "\t" + found + "\t" + bt.nodes + "\t" + bt.size + "\t" + (bt.remined ? 1 : 0) + "\t"
                        + (bt.remined ? "-\t-" : bt.readDelta + "\t" + bt.readFull) + "\t" + Long.toHexString(bt.state()));
                if (bt.profile) {
                    long[] v = {bt.lastMaintNanos, bt.phaseNanos[1], bt.taskNanos[1], bt.taskMax[1], bt.phaseNanos[2], bt.taskNanos[2], bt.taskMax[2],
                            bt.lastDeltaNanos + bt.lastFullNanos - bt.phaseNanos[1] - bt.phaseNanos[2]};
                    for (long x : v) r.append('\t').append(x / 1_000_000);
                }
                System.out.println(r);
            }
        }
    }
}
