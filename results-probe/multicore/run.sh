export HAUSP_NO_MEASURE=1
X=2.6450303651111185E-5
one() { # dataset threads rep
  if [ $2 = 0 ]; then d=$HOME/work/hausp-v2; t=""; else d=$HOME/work/hausp-v2-mc; t="--threads $2"; fi
  cd $d; s=$(date +%s)
  java -Xmx14g -XX:+UseG1GC -jar build/incremental-hausp-mining-1.0.0.jar --exp 17 --dataset $1 --algo IncHAUSP-BT --results-dir results-probe/multicore/$4 --xi $X --rep $3 $t --limit-s 600 > last_run.log 2>&1; e=$?; [ $e = 0 ] || { tail -5 last_run.log; exit 1; }
  echo "$1 threads=$2 rep $3 ok $(( $(date +%s)-s )) s; load $(uptime | sed 's/.*averages: //')"
}
for k in 10 4 1 0 2 8; do one hm-w8 $k 1 $([ $k = 0 ] && echo sequential || echo t); done
for k in 8 1 4; do one hm-d56 $k 1 t; done
for k in 8 2 0 1 4 10; do one hm-w8 $k 2 $([ $k = 0 ] && echo sequential || echo t); done
