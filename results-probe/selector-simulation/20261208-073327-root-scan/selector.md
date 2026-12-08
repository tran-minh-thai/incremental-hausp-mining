# Per-batch selector, offline simulation (probe: composed from measured batch times, no new run)

Feature root-scan. Cells 20; datasets HM, REES46_COSMETICS, REES46_MULTI, TAFENG.

Gate (batch winner named): leave-one-dataset-out 58/130, always incremental 98/130, in sample 98/130: FAILED

tau chosen leaving each dataset out: HM 0, REES46_COSMETICS 31.03, REES46_MULTI 30.99, TAFENG 0
tau in sample: 0

| policy | vs incremental (win/tie/loss) | vs rebuild | vs backward |
|---|---|---|---|
| incremental | 0/0/0 (+20 identical) | 11/9/0 | 15/1/4 |
| incremental+surcharge | 0/0/20 | 8/12/0 | 15/1/4 |
| backward | 4/1/15 | 5/5/10 | 0/0/0 (+20 identical) |
| backward+surcharge | 4/0/16 | 4/5/11 | 0/0/20 |
| oracle | 7/1/0 (+12 identical) | 16/4/0 | 17/0/0 (+3 identical) |
| oracle+surcharge | 6/0/14 | 13/7/0 | 15/1/4 |
| threshold-lodo | 0/2/6 (+12 identical) | 4/15/1 | 10/0/4 (+6 identical) |
| threshold-lodo+surcharge | 0/0/20 | 1/17/2 | 10/0/10 |
| threshold-in | 0/0/0 (+20 identical) | 11/9/0 | 15/1/4 |
| threshold-in+surcharge | 0/0/20 | 8/12/0 | 15/1/4 |

Per cell, threshold-lodo (ratio selector / other arm; backward batches of all batches):

| cell | feature range | backward batches | vs incremental | vs rebuild |
|---|---|---|---|---|
| HM/L5/2.627801297667858E-4 | 40.1-47 | 0/5 | 1.0 identical | 0.9677 tie |
| HM/L5/2.6450303651111185E-5 | 40.1-47 | 0/5 | 1.0 identical | 1.005 tie |
| HM/L5/9.702014156824094E-5 | 40.1-47 | 0/5 | 1.0 identical | 0.9772 tie |
| HM/W8/2.627801297667858E-4 | 26.3-30.7 | 0/8 | 1.0 identical | 0.9681 tie |
| HM/W8/2.6450303651111185E-5 | 26.3-30.7 | 0/8 | 1.0 identical | 0.9794 tie |
| HM/W8/9.702014156824094E-5 | 26.3-30.7 | 0/8 | 1.0 identical | 0.9597 tie |
| REES46_COSMETICS/L5/1.5625E-4 | 26.1-33.4 | 3/5 | 1.0119 tie | 0.9276 tie |
| REES46_COSMETICS/L5/2.2097086912079613E-4 | 26.1-33.4 | 3/5 | 1.2485 loss | 1.0245 tie |
| REES46_COSMETICS/W8/1.5625E-4 | 23.9-29.5 | 8/8 | 1.0904 loss | 1.0009 tie |
| REES46_COSMETICS/W8/2.2097086912079613E-4 | 23.9-29.5 | 8/8 | 1.3195 loss | 1.1368 loss |
| REES46_MULTI/L5/0.0014865088937534012 | 3.38-3.9 | 5/5 | 1.8162 loss | 1.0437 tie |
| REES46_MULTI/L5/2.51639114367071E-4 | 3.38-3.9 | 5/5 | 1.1296 tie | 0.872 tie |
| REES46_MULTI/W8/0.0014865088937534012 | 2.51-3.94 | 8/8 | 1.7678 loss | 0.8918 tie |
| REES46_MULTI/W8/2.51639114367071E-4 | 2.51-3.94 | 8/8 | 1.2617 loss | 0.8849 win |
| TAFENG/L5/0.001006556457468284 | 34.8-55.9 | 0/5 | 1.0 identical | 0.9608 tie |
| TAFENG/L5/0.001363134665831572 | 34.8-55.9 | 0/5 | 1.0 identical | 0.9027 win |
| TAFENG/L5/0.0014865088937534012 | 34.8-55.9 | 0/5 | 1.0 identical | 0.9068 tie |
| TAFENG/W8/0.001006556457468284 | 31.3-52.3 | 0/8 | 1.0 identical | 0.9551 win |
| TAFENG/W8/0.001363134665831572 | 31.3-52.3 | 0/8 | 1.0 identical | 0.8942 win |
| TAFENG/W8/0.0014865088937534012 | 31.3-52.3 | 0/8 | 1.0 identical | 0.945 tie |
