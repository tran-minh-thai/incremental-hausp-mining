// SPDX-License-Identifier: MIT
import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.TreeMap;

/**
 * The result set of one arm after every batch, as counts and a digest: for comparing arms pattern by pattern and utility
 * by utility on real data, one JVM per arm, and for the lengths of the patterns. No times.
 *
 * <pre>
 *   java -cp JAR ArmDigest --dataset datasets/maint/TAFENG-L5 --xi X --arm ARM --out FILE.tsv [--whole]
 *   java -cp JAR ArmDigest --random N --seed S      every arm on N random databases of 4 batches, in one JVM
 * </pre>
 * Columns: arm, batch, patterns, digest (SHA-256 over the sorted lines "pattern TAB utility"), nodes (the candidates
 * column of experiment 16), lengths (length:patterns, ascending). ARM is a name of experiment 16.
 * Work files go to a directory out/ under the working directory: run it in a directory of its own.
 */
public class ArmDigest {
    static final String[] ALL = {"HAUSP-UB[prefix+noEUCS]", "HAUSP-UB[prefix+noEUCS+objects]", "HAUSP-UB[noEUCS]",
        "HAUSP-UB[noEUCS+objects]", "HAUSP-UB[rebuild+noEUCS]", "EHAUSM-2020", "Backward-global", "Backward-global[least]",
        "Backward-global[common]", "Backward-scratch[least]"};

    /** An arm of experiment 16 with its result sets readable. */
    static final class Arm {
        final String name;
        final double xi;
        HAUSP_UB ub; HAUSP_UB_ObjectList uo; BackwardUpdate bu; EhausmTruong2020 eh;
        final Map<Integer, Sequence> acc = new LinkedHashMap<>();
        long nodes;

        Arm(String name, double xi) throws IOException {
            this.name = name; this.xi = xi;
            if (name.equals(Experiment16Runner.EHAUSM)) {
                eh = new EhausmTruong2020(xi);
                eh.collect = true;
                eh.kernel = System.getProperty("ehausm.kernel", eh.kernel);
            } else if (name.startsWith("Backward-")) bu = fresh();
            else {
                File props = File.createTempFile("digest", ".properties");
                props.deleteOnExit();
                Files.write(props.toPath(), ("dataset.path=digest_seq.txt\nminUtil.percentage=" + xi + "\n").getBytes(StandardCharsets.UTF_8));
                if (name.endsWith(Experiment16Runner.OBJECTS)) {
                    uo = HAUSP_UB_ObjectList.fromArmName(name.replace(Experiment16Runner.OBJECTS, "]"), props.getPath());
                    uo.setConfig(xi); uo.topK = 0; uo.enableIO = true;
                } else {
                    ub = HAUSP_UB.fromArmName(name, props.getPath());
                    ub.setConfig(xi); ub.topK = 0; ub.enableIO = true;
                }
            }
        }

        private BackwardUpdate fresh() {
            BackwardUpdate b = new BackwardUpdate(xi, "");
            b.pruning = "global";
            b.selfCheck = false;
            b.scratch = name.equals(Experiment16Runner.BACK_SCRATCH);
            b.bound = name.equals(Experiment16Runner.BACK_GLOBAL) ? "pair" : name.equals(Experiment16Runner.BACK_GLOBAL_COMMON) ? "common" : "least";
            return b;
        }

        Map<String, Long> batch(List<Sequence> batch, int b) throws IOException {
            boolean scratch = bu != null && name.equals(Experiment16Runner.BACK_SCRATCH);
            if (eh != null || scratch) {
                for (Sequence p : batch) acc.put(p.sid, join(acc.get(p.sid), p));
                batch = new ArrayList<>(acc.values());
            }
            if (scratch) bu = fresh();
            if (eh != null) { eh.processBatch(batch, b); nodes = eh.candidates; return eh.results; }
            if (bu != null) { bu.processBatch(batch, b); nodes = bu.nodes; return new TreeMap<>(bu.result()); }
            nodes = ub != null ? ub.processBatch(batch, b).numCand : uo.processBatch(batch, b).numCand;
            File[] f = new File("out").listFiles((d, n) -> n.startsWith("HAUSP_digest_B" + b + "_"));
            if (f == null || f.length != 1) throw new IOException((f == null ? 0 : f.length) + " dump files of batch " + b);
            Map<String, Long> r = new TreeMap<>();
            for (String line : Files.readAllLines(f[0].toPath(), StandardCharsets.UTF_8)) {
                if (!line.startsWith("<(")) continue;
                String[] p = line.split("\t");
                r.put(p[0], Long.parseLong(p[3]));
            }
            if (!f[0].delete()) throw new IOException("cannot delete " + f[0]);
            return r;
        }
    }

    static Sequence join(Sequence head, Sequence tail) {
        Sequence s = new Sequence(tail.sid);
        if (head != null) for (Itemset is : head.itemsets) s.addItemset(is);
        for (Itemset is : tail.itemsets) s.addItemset(is);
        return s;
    }

    public static void main(String[] a) throws Exception {
        Map<String, String> o = new LinkedHashMap<>();
        for (int i = 0; i < a.length; i++) o.put(a[i], i + 1 < a.length ? a[i + 1] : "");
        if (o.containsKey("--random")) { random(Integer.parseInt(o.get("--random")), Long.parseLong(o.get("--seed"))); return; }
        double xi = Double.parseDouble(o.get("--xi"));
        Path dir = Paths.get(o.get("--dataset"));
        Experiment15Runner.verifyInputs(dir);
        String[] keys = new String(Files.readAllBytes(dir.resolve("keys.txt")), StandardCharsets.UTF_8).trim().split("\\s+");
        String[] tok = new String(Files.readAllBytes(dir.resolve("sizes.txt")), StandardCharsets.UTF_8).trim().split(",");
        List<Sequence> db = QSDB_Parser.loadDB(dir.resolve("db_eui.txt").toString(), dir.resolve("db_seq.txt").toString());
        for (int i = 0; i < keys.length; i++) db.get(i).sid = Integer.parseInt(keys[i]);
        int[] sizes = new int[tok.length];
        for (int i = 0; i < tok.length; i++) sizes[i] = Integer.parseInt(tok[i].trim());
        if (o.containsKey("--whole")) {
            Map<Integer, Sequence> all = new LinkedHashMap<>();
            for (Sequence p : db) all.put(p.sid, join(all.get(p.sid), p));
            db = new ArrayList<>(all.values());
            sizes = new int[]{db.size()};
        }
        Arm arm = new Arm(o.get("--arm"), xi);
        StringBuilder out = new StringBuilder("arm\tbatch\tpatterns\tdigest\tnodes\tlengths\n");
        int start = 0;
        for (int b = 0; b < sizes.length; b++) {
            Map<String, Long> r = arm.batch(new ArrayList<>(db.subList(start, start + sizes[b])), b);
            start += sizes[b];
            MessageDigest d = MessageDigest.getInstance("SHA-256");
            TreeMap<Integer, Integer> len = new TreeMap<>();
            for (Map.Entry<String, Long> e : new TreeMap<>(r).entrySet()) {
                d.update((e.getKey() + "\t" + e.getValue() + "\n").getBytes(StandardCharsets.UTF_8));
                len.merge(EhausmCheck.len(e.getKey()), 1, Integer::sum);
            }
            StringBuilder h = new StringBuilder(), l = new StringBuilder();
            for (byte x : d.digest()) h.append(String.format("%02x", x));
            len.forEach((k, v) -> l.append(l.length() > 0 ? " " : "").append(k).append(':').append(v));
            out.append(String.join("\t", arm.name, b + "", r.size() + "", h, arm.nodes + "", l)).append('\n');
            Files.write(Paths.get(o.get("--out")), out.toString().getBytes(StandardCharsets.UTF_8));   // readable after a stop
        }
    }

    static void random(int n, long seed) throws IOException {
        double[] xis = {0.02, 0.05, 0.1, 0.15, 0.25};
        long compared = 0, patterns = 0, wrong = 0, nodesWrong = 0, least = 0, common = 0, pair = 0;
        for (int c = 0, kept = 0; kept < n; c++) {
            // the result can be exponential in the length of a sequence: databases with a sequence over 13 items are skipped
            Map<Integer, Integer> items = new LinkedHashMap<>();
            for (List<Sequence> part : BackwardUpdateCheck.randomBatches(new Random(seed * 1_000_003 + c)))
                for (Sequence q : part) for (Itemset is : q.itemsets) items.merge(q.sid, is.items.size(), Integer::sum);
            if (items.values().stream().anyMatch(v -> v > 13)) continue;
            kept++;
            Map<String, List<Map<String, Long>>> sets = new LinkedHashMap<>();
            Map<String, List<Long>> nodes = new LinkedHashMap<>();
            for (String name : ALL) {
                Arm arm = new Arm(name, xis[c % xis.length]);
                List<List<Sequence>> batches = BackwardUpdateCheck.randomBatches(new Random(seed * 1_000_003 + c));   // own copy
                List<Map<String, Long>> r = new ArrayList<>();
                List<Long> k = new ArrayList<>();
                for (int b = 0; b < batches.size(); b++) { r.add(new TreeMap<>(arm.batch(batches.get(b), b))); k.add(arm.nodes); }
                sets.put(name, r);
                nodes.put(name, k);
            }
            List<Map<String, Long>> ref = sets.get(ALL[0]);
            for (String name : ALL) for (int b = 0; b < ref.size(); b++) {
                compared++;
                patterns += ref.get(b).size();
                if (!sets.get(name).get(b).equals(ref.get(b))) { wrong++; System.out.println("database " + c + " batch " + b + ": " + name + " differs"); }
            }
            for (int i = 0; i < 4; i += 2) if (!nodes.get(ALL[i]).equals(nodes.get(ALL[i + 1]))) nodesWrong++;
            for (int b = 0; b < ref.size(); b++) {
                long p = nodes.get("Backward-global").get(b), l = nodes.get("Backward-global[least]").get(b), m = nodes.get("Backward-global[common]").get(b);
                if (m > l || l > p) nodesWrong++;
                pair += p; least += l; common += m;
            }
        }
        System.out.printf("compared %d result sets (%d patterns) of %d arms: %d differ; node counts out of order: %d; backward nodes pair %d least %d common %d%n",
                compared, patterns, ALL.length, wrong, nodesWrong, pair, least, common);
        System.exit(wrong + nodesWrong == 0 && patterns > 0 ? 0 : 1);
    }
}
