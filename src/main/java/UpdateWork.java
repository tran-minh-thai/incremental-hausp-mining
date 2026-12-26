// SPDX-License-Identifier: MIT
import java.io.BufferedReader;
import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Collections;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;

/**
 * Counts of the work of {@link IncHAUSP_BT} on one dataset directory of experiment 17, batch by batch; no times.
 *
 * <p>nodes_computed: nodes whose values or sums were computed from the stored sequences, with their ancestors; it is the sum
 * of nodes_new (not in the tree before), nodes_resummed (in it, with sums computed again) and the ancestors passed on the way.
 * These three are not defined for a batch that was mined again (-1). items_entered: items that joined the set in use.
 * items_recorded: items in the recorded sets of the tree after the batch, a set that several nodes refer to counted once;
 * items_referred: the same with a set counted once per node that refers to it. The other columns repeat those of experiment
 * 17, for comparison.
 * <pre>java -cp JAR UpdateWork DIRECTORY MINUTIL CAP</pre>
 */
public final class UpdateWork {
    public static void main(String[] a) throws Exception {
        Path dir = Paths.get(a[0]);
        Experiment15Runner.verifyInputs(dir);
        String[] keys = Files.readString(dir.resolve("keys.txt")).trim().split("\\s+");
        String[] sizes = Files.readString(dir.resolve("sizes.txt")).trim().split(",");
        IncHAUSP_BT bt = new IncHAUSP_BT(Double.parseDouble(a[1]));
        bt.cap = Double.parseDouble(a[2]);
        File input = File.createTempFile("update-work", ".txt"), spare = new File(input.getPath() + ".next");
        input.deleteOnExit();
        spare.deleteOnExit();
        System.out.println("batch\tpatterns\tnodes\tnodes_computed\ttree_size\toccurrences\tmined_again\tpositions_changed\tpositions_evaluated\tnodes_new\tnodes_resummed\titems_entered\titems_recorded\titems_referred");
        int line = 0, inUse = 0;
        try (BufferedReader in = Files.newBufferedReader(dir.resolve("db_seq.txt"))) {
            for (int b = 0; b < sizes.length; b++) {
                Map<Integer, StringBuilder> part = new LinkedHashMap<>();
                for (int i = Integer.parseInt(sizes[b].trim()); i > 0; i--) {
                    String s = in.readLine();
                    part.computeIfAbsent(Integer.parseInt(keys[line++]), k -> new StringBuilder()).append(s, 0, s.lastIndexOf("-2"));
                }
                Experiment17Runner.writeInput(input, spare, part, false);
                long found = bt.processBatch(Experiment17Runner.read(input), b).hauspFound;
                int before = inUse;
                inUse = 0;
                for (boolean u : bt.inUse) if (u) inUse++;
                long[] items = new long[2];
                Set<int[]> seen = Collections.newSetFromMap(new IdentityHashMap<>());
                for (IncHAUSP_BT.Node r : bt.roots.values()) recorded(r, seen, items);
                System.out.println(b + "\t" + found + "\t" + bt.nodes + "\t" + (bt.remined ? -1 : bt.fullNodes) + "\t" + bt.size + "\t" + bt.stored
                        + "\t" + (bt.remined ? 1 : 0) + "\t" + bt.readDelta + "\t" + bt.readFull
                        + "\t" + (bt.remined ? -1 : bt.newNodes) + "\t" + (bt.remined ? -1 : bt.sumNodes) + "\t" + (inUse - before)
                        + "\t" + items[0] + "\t" + items[1]);
            }
        }
    }

    private static void recorded(IncHAUSP_BT.Node n, Set<int[]> seen, long[] items) {
        for (int[] set : new int[][]{n.allowI, n.allowS, n.keepI, n.keepS}) {
            if (set == null) continue;
            items[1] += set.length;
            if (seen.add(set)) items[0] += set.length;
        }
        if (n.kids != null) for (IncHAUSP_BT.Node k : n.kids.values()) recorded(k, seen, items);
    }
}
