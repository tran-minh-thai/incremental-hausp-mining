# HAUSP-PG probe (development machine)

Probe, not measurement: run on the development machine to check that the public HAUSP-PG code, driven by
`baselines/hausp_pg/HauspPgDriver.java`, returns the same per-batch pattern counts as the independent re-miner of
experiment 16. The timing columns are not to be cited.

- Code: HAUSP-PG `src_v2.1` at commit b82fccc, built by `baselines/hausp_pg/build.py`.
- Cells: the 10 experiment-16 cells where the code does not overflow Java int (Ta-Feng L5/W8 at three thresholds,
  REES46 cosmetics L5/W8 at two); `make_input.py` refuses REES46 multi and H&M.
- Check: `python3 baselines/hausp_pg/compare_counts.py` -> 75 batches in 10 cells, 0 differences in pattern count,
  lines, appended and sequences; with `--fault` (one count + 1) it reports the difference and exits 1.
- Share of the load phase (text parsing and building) in HAUSP-PG's time: Ta-Feng 2.0-11.2 % (median 4.0 %),
  REES46 cosmetics 0.6-1.5 % (median 0.7 %); probe numbers.
- Provenance: the driver CSVs carry no header line of their own. They were produced on 2026-12-08 on the development
  machine (macOS, JDK 25.0.4.1, -Xmx24g) from the uncommitted files that this commit adds, unchanged since the run
  (the driver and `make_input.py` were not edited after the classes were built; `make_input.py` was edited once
  before the runs, to refuse before writing).
