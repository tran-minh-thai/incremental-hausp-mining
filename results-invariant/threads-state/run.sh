#!/bin/sh
# Whole tree and counters of IncHAUSP-BT after every batch, for 1 to 16 threads, on the cells of the plans threads and threads-lowest.
# Usage, from the repository root after "mvn -q -DskipTests package": sh results-invariant/threads-state/run.sh [DATA ...]
# Then: python3 analysis/count_threads_state.py
set -e
out=results-invariant/threads-state
for data in ${*:-HM-W8 HM-D56 TAFENG-W8 TAFENG-D56 REES46_COSMETICS-W8 REES46_COSMETICS-D56 REES46_MULTI-W8 REES46_MULTI-D56}; do
  case $data in
    HM-*) xi=2.6450303651111185E-5;; TAFENG-*) xi=0.001006556457468284;;
    REES46_COSMETICS-*) xi=1.1048543456039807E-4;; REES46_MULTI-*) xi=7.8125E-5;; *) echo "unknown $data"; exit 2;;
  esac
  for n in 1 16 8 4 2; do
    java -Xmx14g -cp build/incremental-hausp-mining-1.0.0.jar MulticoreCheck datasets/maint/$data $xi 10 $n > $out/$data.threads$n.tsv.part
    mv $out/$data.threads$n.tsv.part $out/$data.threads$n.tsv
  done
done
