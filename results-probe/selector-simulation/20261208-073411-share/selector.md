# Per-batch selector, offline simulation (probe: composed from measured batch times, no new run)

Feature share. Cells 20; datasets HM, REES46_COSMETICS, REES46_MULTI, TAFENG.

Gate (batch winner named): leave-one-dataset-out 98/130, always incremental 98/130, in sample 122/130: FAILED

tau chosen leaving each dataset out: HM 0, REES46_COSMETICS 0.03306, REES46_MULTI 0.02755, TAFENG 0.02755
tau in sample: 0.02755

| policy | vs incremental (win/tie/loss) | vs rebuild | vs backward |
|---|---|---|---|
| incremental | 0/0/0 (+20 identical) | 11/9/0 | 15/1/4 |
| incremental+surcharge | 0/0/20 | 8/12/0 | 15/1/4 |
| backward | 4/1/15 | 5/5/10 | 0/0/0 (+20 identical) |
| backward+surcharge | 4/0/16 | 4/5/11 | 0/0/20 |
| oracle | 7/1/0 (+12 identical) | 16/4/0 | 17/0/0 (+3 identical) |
| oracle+surcharge | 6/0/14 | 13/7/0 | 15/1/4 |
| threshold-lodo | 0/0/0 (+20 identical) | 11/9/0 | 15/1/4 |
| threshold-lodo+surcharge | 0/0/20 | 8/12/0 | 15/1/4 |
| threshold-in | 3/0/0 (+17 identical) | 14/6/0 | 15/1/1 (+3 identical) |
| threshold-in+surcharge | 3/0/17 | 11/9/0 | 15/1/4 |

Per cell, threshold-lodo (ratio selector / other arm; backward batches of all batches):

| cell | feature range | backward batches | vs incremental | vs rebuild |
|---|---|---|---|---|
| HM/L5/2.627801297667858E-4 | 0.0953-0.172 | 0/5 | 1.0 identical | 0.9677 tie |
| HM/L5/2.6450303651111185E-5 | 0.0953-0.172 | 0/5 | 1.0 identical | 1.005 tie |
| HM/L5/9.702014156824094E-5 | 0.0953-0.172 | 0/5 | 1.0 identical | 0.9772 tie |
| HM/W8/2.627801297667858E-4 | 0.00807-0.0104 | 0/8 | 1.0 identical | 0.9681 tie |
| HM/W8/2.6450303651111185E-5 | 0.00807-0.0104 | 0/8 | 1.0 identical | 0.9794 tie |
| HM/W8/9.702014156824094E-5 | 0.00807-0.0104 | 0/8 | 1.0 identical | 0.9597 tie |
| REES46_COSMETICS/L5/1.5625E-4 | 0.108-0.139 | 0/5 | 1.0 identical | 0.9167 win |
| REES46_COSMETICS/L5/2.2097086912079613E-4 | 0.108-0.139 | 0/5 | 1.0 identical | 0.8206 win |
| REES46_COSMETICS/W8/1.5625E-4 | 0.0447-0.0703 | 0/8 | 1.0 identical | 0.9179 win |
| REES46_COSMETICS/W8/2.2097086912079613E-4 | 0.0447-0.0703 | 0/8 | 1.0 identical | 0.8615 win |
| REES46_MULTI/L5/0.0014865088937534012 | 0.0737-0.228 | 0/5 | 1.0 identical | 0.5747 win |
| REES46_MULTI/L5/2.51639114367071E-4 | 0.0737-0.228 | 0/5 | 1.0 identical | 0.7719 win |
| REES46_MULTI/W8/0.0014865088937534012 | 0.104-0.583 | 0/8 | 1.0 identical | 0.5045 win |
| REES46_MULTI/W8/2.51639114367071E-4 | 0.104-0.583 | 0/8 | 1.0 identical | 0.7014 win |
| TAFENG/L5/0.001006556457468284 | 0.0865-0.242 | 0/5 | 1.0 identical | 0.9608 tie |
| TAFENG/L5/0.001363134665831572 | 0.0865-0.242 | 0/5 | 1.0 identical | 0.9027 win |
| TAFENG/L5/0.0014865088937534012 | 0.0865-0.242 | 0/5 | 1.0 identical | 0.9068 tie |
| TAFENG/W8/0.001006556457468284 | 0.0557-0.156 | 0/8 | 1.0 identical | 0.9551 win |
| TAFENG/W8/0.001363134665831572 | 0.0557-0.156 | 0/8 | 1.0 identical | 0.8942 win |
| TAFENG/W8/0.0014865088937534012 | 0.0557-0.156 | 0/8 | 1.0 identical | 0.945 tie |
