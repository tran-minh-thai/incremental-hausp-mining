# Per-batch selector, offline simulation (probe: composed from measured batch times, no new run)

20 cells, 130 batches. Outcomes: selector against the incremental arm, cells faster/tied/slower.

| policy | faster arm named | no added cost | full added cost |
|---|---|---|---|
| incremental | 76/130 | 0/20/0 | 0/0/20 |
| backward | 54/130 | 8/0/12 | 5/2/13 |
| oracle | 130/130 | 11/9/0 | 7/3/10 |
| share, threshold-lodo | 76/130 | 5/8/7 | 3/2/15 |
| share, threshold-in | 100/130 | 4/16/0 | 4/0/16 |
| root-scan, threshold-lodo | 29/130 | 3/6/11 | 1/1/18 |
| root-scan, threshold-in | 76/130 | 6/9/5 | 4/1/15 |
| scan-per-forward, threshold-lodo | 57/130 | 4/8/8 | 2/1/17 |
| scan-per-forward, threshold-in | 80/130 | 8/3/9 | 5/2/13 |

| feature | tau chosen leaving out: HM | REES46_COSMETICS | REES46_MULTI | TAFENG | in sample | gate (a) | gate (b) |
|---|---|---|---|---|---|---|---|
| share | 0.04552 | 0.1223 | 0.09777 | 0.1223 | 0.04552 | fail | fail |
| root-scan | 0 | 47.25 | 30.99 | inf | 30.99 | fail | fail |
| scan-per-forward | 1.636 | 14.47 | 14.47 | 17.57 | 14.47 | fail | fail |

Part (b) of the gate per policy (datasets with a faster cell; slower cells):

- oracle: none added cost: 4 (HM, REES46_COSMETICS, REES46_MULTI, TAFENG), 0 slower; full added cost: 2 (HM, REES46_COSMETICS), 10 slower
- share, threshold-lodo: none added cost: 3 (HM, REES46_COSMETICS, REES46_MULTI), 7 slower; full added cost: 1 (HM), 15 slower
- root-scan, threshold-lodo: none added cost: 2 (REES46_COSMETICS, REES46_MULTI), 11 slower; full added cost: 1 (REES46_COSMETICS), 18 slower
- scan-per-forward, threshold-lodo: none added cost: 3 (HM, REES46_COSMETICS, REES46_MULTI), 8 slower; full added cost: 2 (HM, REES46_COSMETICS), 17 slower

Self-check: always-backward agrees with the paired analysis in 20/20 cells (ratio, interval, outcome).
