// SPDX-License-Identifier: MIT
import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Prints the result of every miner on the last batch of a small dataset, as (miner, utility, length) lines, so that
 * a checker written independently of this code (analysis/check_threshold_boundary.py) can compare them with the
 * result computed from the definition.
 *
 * <pre>
 * java -cp JAR ThresholdBoundaryProbe &lt;dataset dir with db_eui.txt, db_seq.txt, keys.txt, sizes.txt&gt; &lt;xi&gt;
 * </pre>
 * Miners: IncHAUSP-PU (HAUSP-UB[prefix+noEUCS]), Rebuild (HAUSP-UB[rebuild+noEUCS]), the re-miner (EHAUSM_Remining,
 * on the accumulated database), and the backward update (least bound, pruned by the batch and by the whole database).
 * The working directory receives out/; run it in a directory of its own.
 */
public final class ThresholdBoundaryProbe {

    private ThresholdBoundaryProbe() { }

    public static void main(String[] args) throws Exception {
        Path dir = Paths.get(args[0]);
        double xi = Double.parseDouble(args[1]);
        String[] keys = new String(Files.readAllBytes(dir.resolve("keys.txt")), StandardCharsets.UTF_8).trim().split("\\s+");
        String[] tok = new String(Files.readAllBytes(dir.resolve("sizes.txt")), StandardCharsets.UTF_8).trim().split(",");
        String eui = dir.resolve("db_eui.txt").toString(), seq = dir.resolve("db_seq.txt").toString();
        File props = new File("probe.properties");
        Files.write(props.toPath(), ("dataset.path=" + seq + "\nminUtil.percentage=" + xi + "\n").getBytes(StandardCharsets.UTF_8));
        File out = new File("out");
        out.mkdirs();

        List<String> lines = new ArrayList<>();
        for (String arm : new String[]{"HAUSP-UB[prefix+noEUCS]", "HAUSP-UB[rebuild+noEUCS]"}) {
            List<List<Sequence>> batches = batches(eui, seq, keys, tok);
            HAUSP_UB m = HAUSP_UB.fromArmName(arm, props.getPath());
            m.setConfig(xi);
            m.topK = 0;
            m.enableIO = true;
            for (int b = 0; b < batches.size(); b++) {
                clear(out);
                m.processBatch(batches.get(b), b);
            }
            dump(out, "HAUSP_", arm, lines);
        }

        // the re-miner on the accumulated database (stored sequences with their appended itemsets)
        List<List<Sequence>> batches = batches(eui, seq, keys, tok);
        Map<Integer, Sequence> acc = new LinkedHashMap<>();
        for (List<Sequence> batch : batches) {
            for (Sequence part : batch) {
                Sequence old = acc.get(part.sid);
                if (old == null) acc.put(part.sid, part);
                else for (Itemset is : part.itemsets) old.addItemset(is);
            }
        }
        clear(out);
        EHAUSM_Remining re = new EHAUSM_Remining(props.getPath());
        re.setConfig(xi);
        re.enableIO = true;
        re.processBatch(new ArrayList<>(acc.values()), batches.size() - 1);
        dump(out, "EHAUSM_Remining_", "Remine", lines);

        for (String pruning : new String[]{"batch", "global"}) {
            BackwardUpdate bu = new BackwardUpdate(xi, "");
            bu.pruning = pruning;
            bu.bound = "least";
            List<List<Sequence>> bs = batches(eui, seq, keys, tok);
            for (int b = 0; b < bs.size(); b++) bu.processBatch(bs.get(b), b);
            for (Map.Entry<String, Long> e : bu.result().entrySet()) {
                lines.add("Backward-" + pruning + "[least]\t" + e.getValue() + "\t" + BackwardUpdate.length(bu.patternOf(e.getKey())));
            }
        }
        for (String l : lines) System.out.println(l);
    }

    private static List<List<Sequence>> batches(String eui, String seq, String[] keys, String[] tok) throws IOException {
        List<Sequence> db = QSDB_Parser.loadDB(eui, seq);
        for (int i = 0; i < keys.length; i++) db.get(i).sid = Integer.parseInt(keys[i]);
        List<List<Sequence>> out = new ArrayList<>();
        int start = 0;
        for (String t : tok) {
            int n = Integer.parseInt(t.trim());
            out.add(new ArrayList<>(db.subList(start, start + n)));
            start += n;
        }
        return out;
    }

    private static void clear(File out) {
        File[] fs = out.listFiles();
        if (fs != null) for (File f : fs) if (!f.delete()) throw new IllegalStateException("could not delete " + f);
    }

    /** Appends (miner, integer utility, length) of every pattern line of the one dump file with this prefix. */
    private static void dump(File out, String prefix, String miner, List<String> lines) throws IOException {
        File[] fs = out.listFiles((d, n) -> n.startsWith(prefix));
        if (fs == null || fs.length != 1) throw new IllegalStateException((fs == null ? 0 : fs.length) + " dump files " + prefix + "* in " + out);
        for (String l : Files.readAllLines(fs[0].toPath(), StandardCharsets.UTF_8)) {
            if (l.isEmpty() || l.startsWith("#")) continue;
            String[] p = l.split("\t");
            if (p.length < 5) throw new IllegalStateException("dump line without integer utility and length: " + l);
            lines.add(String.format(Locale.ROOT, "%s\t%s\t%s", miner, p[3], p[4]));
        }
    }
}
