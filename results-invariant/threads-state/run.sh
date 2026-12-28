#!/bin/sh
# Whole tree and counters of IncHAUSP-BT after every batch, for 1 to 16 threads, on the two cells of plan threads.
# Usage, from the repository root after "mvn -q -DskipTests package": sh results-invariant/threads-state/run.sh
# Then: python3 analysis/count_threads_state.py
set -e
out=results-invariant/threads-state
for data in HM-W8 HM-D56; do
  for n in 1 16 8 4 2; do
    java -Xmx14g -cp build/incremental-hausp-mining-1.0.0.jar MulticoreCheck datasets/maint/$data 2.6450303651111185E-5 10 $n > $out/$data.threads$n.tsv.part
    mv $out/$data.threads$n.tsv.part $out/$data.threads$n.tsv
  done
done
