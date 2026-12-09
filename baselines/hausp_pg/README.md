# HAUSP-PG as a static re-miner in experiment 16

HAUSP-PG: K. Cao, Y. Duan, W. Gan, "Dual Pruning and Sorting-Free Overestimation for Average-Utility Sequential
Pattern Mining", arXiv:2510.04014. Public code: <https://github.com/HNUSCS-DMLab/hausp-pg>, commit
`b82fcccf11701f59faf4a42a9fcef0b6dae7ca6c` (2025-08-28), variant `src_v2.1` (the later of the two in the repository;
it computes the global length of the remaining rising sequence exactly instead of by an inequality).

**Licence.** The HAUSP-PG repository has no licence file and no licence notice, so all rights stay with its authors.
This repository therefore holds none of its code: `build.py` clones it at the pinned commit into `build/` (ignored by
git), checks the SHA-256 of every source file against `source_sha256.txt`, and compiles it unmodified together with
`HauspPgDriver.java`. The driver is the only code here that touches it; it copies none of it.

## Files

| file | role |
|---|---|
| `build.py` | clone at the pinned commit, verify source hashes, compile with the driver |
| `make_input.py` | write the cumulative database after each batch of a cell in the HAUSP-PG input format; refuse cells where the code would overflow |
| `HauspPgDriver.java` | run one cell, one fresh HAUSP-PG object per batch, time the two phases, write experiment-16 rows (arm `HAUSP-PG`) |
| `check_example.py` | the running example of the paper: stated average utilities, and HAUSP-PG against an independent enumeration and the reference miner |
| `compare_counts.py` | per-batch pattern counts against the independent re-miner of experiment 16 |

## Three properties of the public code that decide how it is run

1. **No pattern is recorded.** Every call of `recordPattern` is commented out, so the output is the count `hauspNum`.
   Correctness is checked on counts (per batch, per cell), not on pattern sets.
2. **Database-wide sums are Java `int`.** The SWU of an item, pattern utilities and upper bounds summed over sequences,
   `minAU` and `minAU x length` are `int`. Each of these is at most the largest item SWU or the product
   `minAU x (longest sequence + 1)`, and both grow with the database. `make_input.py` measures them on the last
   cumulative database of a cell and refuses the cell when either exceeds 2^31 - 1: the code would return wrong
   counts without an error. In experiment 16 this leaves the Ta-Feng and REES46-cosmetics cells; REES46-multi (largest
   item SWU 8.6e9) and H&M (5.8e10) are not runnable with the published code.
3. **The threshold is truncated.** `minAU = (int) (u(D) x xi)`; patterns with average utility in
   `[minAU, xi x u(D))` would be accepted by HAUSP-PG and not by the miners of this repository. `compare_counts.py`
   reports any count difference.

## What is inside the clock

`runAlgo()` starts its clock before reading the file and stops it after writing the output file. The driver does not
call it. It calls the two phases inside, each timed with `System.nanoTime`:

| column | HAUSP-PG phase | contains |
|---|---|---|
| `maint_ns` | `getDBFromTxt_Reduce` | reading and parsing the text file, `u(D)` and `minAU`, item SWU, building the sequence structures |
| `search_ns` | `firstUSpan` | the whole mining |

The other static arm of experiment 16 (`Remine-PEAU`) receives the accumulated database as objects built before its
clock, so its `maint_ns` holds structure building only. HAUSP-PG has a single entry point that reads text, so its
`maint_ns` also holds text parsing, which no other arm pays. `search_ns` alone is a lower bound of its time.

Both readings are reported: `search_ns` alone (a lower bound of HAUSP-PG's time, the reading least favourable to the
proposed algorithm) and `maint_ns + search_ns` (the sum used for every arm of experiment 16). Writing the output, which
`runAlgo()` would time, does not run at all.

## Measurement campaign

`scripts/plans/end-to-end-hausp-pg.json` (written by `analysis/campaign_plan.py --end-to-end-hausp-pg`) runs the
driver through `scripts/campaign.py` as `java_main` commands, with the JVM settings of every other run. Its `prepare`
steps run `build.py` and `make_input.py` for the 10 cells on every start; each command pins the SHA-256 of its
`manifest.json`, and the driver checks that hash and the hash of every cumulative file before the first batch, so the
input measured is the input whose pattern counts were checked here. Every run of the driver appends a provenance line
(`# run_id=... git=... jvm=... heap=... host=... tree=... hausp_pg=... input=... cmd=...`) to
`results-gen2/end-to-end-hausp-pg/exp16/experiment16_hausp_pg.csv`.

## Commands

```
python3 baselines/hausp_pg/build.py
python3 baselines/hausp_pg/check_example.py
python3 baselines/hausp_pg/make_input.py --cell datasets/maint/TAFENG-L5 --xi 0.0014865088937534012 --out build/hausp-pg-input/TAFENG-L5-0.0014865088937534012
java -Xmx24g -cp build/hausp-pg/classes src.HAUSP_PG.HauspPgDriver --input build/hausp-pg-input/TAFENG-L5-0.0014865088937534012 --xi 0.0014865088937534012 --csv OUT.csv --dataset TAFENG --schedule L5 --rep 1 --manifest-sha256 SHA256_OF_MANIFEST --limit-s 1800
python3 baselines/hausp_pg/compare_counts.py --probe DIR_HOLDING_THE_CSVS
python3 scripts/campaign.py scripts/plans/end-to-end-hausp-pg.json
```
