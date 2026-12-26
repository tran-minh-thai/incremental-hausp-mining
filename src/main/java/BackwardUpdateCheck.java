// SPDX-License-Identifier: MIT
import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;
import java.util.TreeSet;

/**
 * Self-check of {@link BackwardUpdate}: after every batch its result set must equal that of a full re-mining by
 * HAUSP-UB[rebuild+noEUCS], pattern for pattern and value for value (the integer utility and the length HAUSP-UB
 * prints), and every stored utility must equal the utility recomputed from the definition over the whole database.
 *
 * <p>Usage:
 * <pre>
 *   java -cp JAR BackwardUpdateCheck --dataset datasets/maint/TAFENG-L5 --xi X [--fault F] --out DIR
 *   java -cp JAR BackwardUpdateCheck --random N [--seed S] [--fault F] --out DIR
 * </pre>
 * Option --pruning batch|global (global: the control pruned against the threshold of the whole database).
 * Option --bound pair|least|least-eager (least: {@link BackwardUpdate#leastBound}, evaluated only at nodes where the
 * pair bound passes the extension test; least-eager: at every node; default pair).
 * The per-batch counters of the reference re-mining (lists assembled, nodes recursed into) are the ones HAUSP-UB
 * already keeps in every arm; nothing is added to its timed code.
 * Faults (each must be caught): stale, noTypeI, noStep4 (batch pruning), noUntouched (global pruning). Writes DIR/batches.tsv (one row per batch: counters and the
 * comparison) and exits 1 on any disagreement, 0 otherwise. The comparison counts are printed so that a check over
 * zero patterns is visible as such.
 */
public class BackwardUpdateCheck {
    static String PRUNING = "batch", BOUND = "pair";

    public static void main(String[] args) throws Exception {
        String dataset = null, fault = "", out = null, pruning = "batch";
        double xi = Double.NaN;
        int random = 0;
        long seed = 1;
        long maxNodes = Long.MAX_VALUE;
        for (int i = 0; i + 1 < args.length; i++) {
            switch (args[i]) {
                case "--dataset": dataset = args[i + 1]; break;
                case "--xi": xi = Double.parseDouble(args[i + 1]); break;
                case "--fault": fault = args[i + 1]; break;
                case "--out": out = args[i + 1]; break;
                case "--random": random = Integer.parseInt(args[i + 1]); break;
                case "--seed": seed = Long.parseLong(args[i + 1]); break;
                case "--max-nodes": maxNodes = Long.parseLong(args[i + 1]); break;
                case "--pruning": pruning = args[i + 1]; break;
                case "--bound": BOUND = args[i + 1]; break;
                default:
            }
        }
        if (out == null || (dataset == null && random == 0)) throw new IllegalArgumentException("give --out and --dataset or --random");
        if (!pruning.equals("batch") && !pruning.equals("global")) throw new IllegalArgumentException("--pruning batch|global");
        PRUNING = pruning;
        new File(out).mkdirs();
        StringBuilder tsv = new StringBuilder("case\tbatch\tsequences_in_batch\tu_delta\th_before\tkept\tkept_by_old_value\tdemoted"
                + "\tnodes\texpanded\tcandidates\tc_size\tpromoted\tstep4_reads\tanchored_checks\tresult\treference"
                + "\tmissing\textra\tvalue_mismatch\tdefinition_mismatch\tpruning\tscanned\tscanned_untouched"
                + "\tuntouched_entries\tno_anchor_dropped\tremine_lists_assembled\tremine_nodes_recursed\n");
        long disagreements = 0, comparedPatterns = 0, batchesCompared = 0;
        if (dataset != null) {
            Path dir = Paths.get(dataset);
            Experiment15Runner.verifyInputs(dir);
            String[] keys = new String(Files.readAllBytes(dir.resolve("keys.txt")), StandardCharsets.UTF_8).trim().split("\\s+");
            String[] tok = new String(Files.readAllBytes(dir.resolve("sizes.txt")), StandardCharsets.UTF_8).trim().split(",");
            List<Sequence> db = QSDB_Parser.loadDB(dir.resolve("db_eui.txt").toString(), dir.resolve("db_seq.txt").toString());
            for (int i = 0; i < keys.length; i++) db.get(i).sid = Integer.parseInt(keys[i]);
            List<List<Sequence>> batches = new ArrayList<>();
            int start = 0;
            for (String t : tok) {
                int n = Integer.parseInt(t.trim());
                batches.add(new ArrayList<>(db.subList(start, start + n)));
                start += n;
            }
            long[] r = runCase(dir.getFileName().toString(), batches, xi, fault, tsv, false, maxNodes);
            disagreements += r[0]; comparedPatterns += r[1]; batchesCompared += r[2];
        } else {
            Random rnd = new Random(seed);
            double[] xis = {0.02, 0.05, 0.1, 0.15, 0.25};
            for (int c = 0; c < random; c++) {
                List<List<Sequence>> batches = randomBatches(rnd);
                long[] r = runCase("random" + c, batches, xis[c % xis.length], fault, tsv, true, maxNodes);
                disagreements += r[0]; comparedPatterns += r[1]; batchesCompared += r[2];
            }
        }
        Files.write(Paths.get(out, "batches.tsv"), tsv.toString().getBytes(StandardCharsets.UTF_8));
        System.out.printf(Locale.ROOT, "compared %d batches, %d result patterns; disagreements: %d%n",
                batchesCompared, comparedPatterns, disagreements);
        System.exit(disagreements == 0 && comparedPatterns > 0 ? 0 : 1);
    }

    /** Returns {disagreements, patterns compared, batches compared}. */
    static long[] runCase(String name, List<List<Sequence>> batches, double xi, String fault, StringBuilder tsv,
                          boolean checkDuplicates, long maxNodes) throws Exception {
        File props = File.createTempFile("bucheck", ".properties");
        props.deleteOnExit();
        Files.write(props.toPath(), ("dataset.path=bucheck_seq.txt\nminUtil.percentage=" + xi + "\n").getBytes(StandardCharsets.UTF_8));
        HAUSP_UB ref = HAUSP_UB.fromArmName("HAUSP-UB[rebuild+noEUCS]", props.getPath());
        ref.setConfig(xi);
        ref.topK = 0;
        ref.enableIO = true;
        BackwardUpdate bu = new BackwardUpdate(xi, fault);
        bu.checkDuplicates = checkDuplicates;
        bu.maxNodes = maxNodes;
        bu.pruning = PRUNING;
        bu.bound = BOUND;
        long bad = 0, compared = 0;
        for (int b = 0; b < batches.size(); b++) {
            List<Sequence> batch = batches.get(b);
            try {
                bu.processBatch(batch, b);
            } catch (BackwardUpdate.BudgetExceeded e) {
                tsv.append(String.join("\t", name, Integer.toString(b), Integer.toString(batch.size()), "BUDGET", "", "", "", "",
                        Long.toString(bu.nodes))).append('\n');
                System.out.printf(Locale.ROOT, "%s batch %d: BUDGET (%s); later batches not run%n", name, b, e.getMessage());
                return new long[]{0, compared, b};
            }
            RunResult rr = ref.processBatch(new ArrayList<>(batch), b);
            File f = new File("out/HAUSP_bucheck_B" + b + "_mu" + xi + ".txt");
            Map<String, String> want = new HashMap<>();
            for (String line : Files.readAllLines(f.toPath(), StandardCharsets.UTF_8)) {
                if (line.isEmpty()) continue;
                String[] p = line.split("\t");
                if (p.length < 5) throw new IOException("dump line without integer utility and length: " + line);
                want.put(p[0], p[3] + "\t" + p[4]);
            }
            if (!f.delete()) throw new IOException("could not delete " + f);
            Map<String, Long> got = bu.result();
            int missing = 0, extra = 0, valueBad = 0, defBad = 0;
            TreeSet<String> examples = new TreeSet<>();
            for (String k : want.keySet()) if (!got.containsKey(k)) { missing++; examples.add("missing " + k); }
            for (Map.Entry<String, Long> e : got.entrySet()) {
                int[][] pat = bu.patternOf(e.getKey());
                int len = BackwardUpdate.length(pat);
                if (!want.containsKey(e.getKey())) { extra++; examples.add("extra " + e.getKey() + " u=" + e.getValue() + " len=" + len + " xi*totalU*len=" + (xi * bu.totalUtility() * len)); continue; }
                String v = e.getValue() + "\t" + len;   // integer utility and length, not a rounded average
                if (!v.equals(want.get(e.getKey()))) { valueBad++; examples.add("value " + e.getKey() + " " + v + " vs " + want.get(e.getKey())); }
                long def = bu.utilityFromDefinition(pat);
                if (def != e.getValue()) { defBad++; examples.add("definition " + e.getKey() + " " + e.getValue() + " vs " + def); }
            }
            compared += want.size();
            int n = missing + extra + valueBad + defBad;
            bad += n;
            tsv.append(String.join("\t", name, Integer.toString(b), Integer.toString(batch.size()),
                    Long.toString(bu.totalUtility()), Long.toString(bu.hSizeBefore), Long.toString(bu.kept),
                    Long.toString(bu.keptByOldValue), Long.toString(bu.demoted), Long.toString(bu.nodes),
                    Long.toString(bu.expanded), Long.toString(bu.candidates), Long.toString(bu.cSize),
                    Long.toString(bu.promoted), Long.toString(bu.step4Reads), Long.toString(bu.anchoredChecks),
                    Integer.toString(got.size()), Integer.toString(want.size()), Integer.toString(missing),
                    Integer.toString(extra), Integer.toString(valueBad), Integer.toString(defBad), bu.pruning,
                    Long.toString(bu.scanned), Long.toString(bu.scannedUntouched), Long.toString(bu.untouchedEntries),
                    Long.toString(bu.noAnchorDropped), Long.toString(rr.numCand), Long.toString(rr.numRecursed))).append('\n');
            System.out.printf(Locale.ROOT, "%s batch %d: result %d, reference %d, nodes %d, C %d, promoted %d, demoted %d, problems %d,"
                    + " re-mining lists %d recursed %d%n",
                    name, b, got.size(), want.size(), bu.nodes, bu.cSize, bu.promoted, bu.demoted, n, rr.numCand, rr.numRecursed);
            int shown = 0;
            for (String ex : examples) { if (shown++ >= 3) break; System.out.println("   " + ex); }
        }
        return new long[]{bad, compared, batches.size()};
    }

    /** A small random database in 4 batches: new sequences and appends of new itemsets to stored ones. */
    static List<List<Sequence>> randomBatches(Random rnd) {
        List<List<Sequence>> out = new ArrayList<>();
        List<Integer> keys = new ArrayList<>();
        int next = 1;
        for (int b = 0; b < 4; b++) {
            List<Sequence> batch = new ArrayList<>();
            int newSeqs = b == 0 ? 3 + rnd.nextInt(4) : rnd.nextInt(3);
            for (int i = 0; i < newSeqs; i++) { batch.add(randomSeq(rnd, next)); keys.add(next++); }
            if (b > 0) for (int k : keys) if (rnd.nextInt(3) == 0 && batch.stream().noneMatch(s -> s.sid == k)) batch.add(randomSeq(rnd, k));
            out.add(batch);
        }
        return out;
    }

    /** -Dcheck.zeros=true: a third of the sequences have utilities 0 only, and a third of the other items utility 0. */
    static final boolean ZEROS = Boolean.getBoolean("check.zeros");

    static Sequence randomSeq(Random rnd, int sid) {
        Sequence s = new Sequence(sid);
        boolean allZero = ZEROS && rnd.nextInt(3) == 0;
        int n = 1 + rnd.nextInt(3);
        for (int t = 0; t < n; t++) {
            Itemset is = new Itemset();
            TreeSet<Integer> items = new TreeSet<>();
            int k = 1 + rnd.nextInt(3);
            while (items.size() < k) items.add(1 + rnd.nextInt(5));
            for (int it : items) {
                int q = 1 + rnd.nextInt(4);
                long u = q * (1 + rnd.nextInt(5));
                if (ZEROS && (allZero || rnd.nextInt(3) == 0)) u = 0;
                is.addItem(new ItemQ(it, q, u));
            }
            s.addItemset(is);
        }
        return s;
    }
}
