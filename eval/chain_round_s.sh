#!/bin/bash
# Round S (eval/CONFIRMATORY-S.md): runs the three arms on the 15 built tasks, on the registered schedule, then scores.
#  - CC: after eval/chain_cc_public.sh has finished (the two must not share the subscription's usage limit);
#    one smoke run on a development task first, then the 45 runs, sequential.
#  - BA and SB: after 12:00 on 2026-12-05 (after the user's demo) and after eval/chain_overnight_1205.sh has exited,
#    on the Qwen3.6 server that chain leaves running; if it is gone and no job of ours is queued, one is started the
#    same way (one GPU). One smoke run per arm on the development task first; then two streams per arm.
#   nohup caffeinate -ims bash eval/chain_round_s.sh >> eval/results/2026-12-05-round-s.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
log() { echo "$(date '+%F %T') $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }
OUT=eval/results/2026-12-05-round-s
mkdir -p $OUT
PY=.venv/bin/python
[ -f "$HOME/Code/cs2680-scratch/synth-round/truth/plan.json" ] || { log "stop: the round's tasks are not built"; exit 1; }

cc_phase() {
  while pgrep -f "eval/chain_cc_public.sh" > /dev/null; do sleep 300; done
  log "CC: chain_cc_public.sh finished; smoke run"
  $PY eval/synth_round.py smoke --arm cc >> $OUT/cc_smoke.log 2>&1 || { log "CC: smoke failed (see $OUT/cc_smoke.log); CC arm not started"; return 1; }
  log "CC: smoke passed; 45 runs"
  $PY eval/synth_round.py run --arm cc >> $OUT/cc_runs.log 2>&1
  log "CC: arm done ($(ls ~/Code/cs2680-scratch/synth-round/runs/cc/*/r*/meta.json 2>/dev/null | wc -l | tr -d ' ') of 45)"
}

serve() {   # the overnight chain's server if it answers, else start one the same way
  source deploy/cluster_env.sh > /dev/null 2>&1
  if curl -s -m 8 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models" | grep -q 200; then
    log "GPU: the Qwen3.6 server answers; using it"; return 0
  fi
  running=$(c 'squeue -h -u $USER -o %i') || { log "GPU: cluster not reachable"; return 1; }
  [ -z "$running" ] || { log "GPU: a job of ours is queued ($running) but the server does not answer; not starting another"; return 1; }
  job=$(c 'cd ~/benchanalyst && sbatch --parsable -J ba-qwen36 serve_job.sh') || { log "GPU: sbatch failed"; return 1; }
  node=""; for i in $(seq 160); do node=$(c "squeue -h -j $job -t R -o %N") && [ -n "$node" ] && break; sleep 15; done
  [ -n "$node" ] || { log "GPU: job $job did not start"; return 1; }
  for p in $(pgrep -f "deploy/cluster/tunnel.sh"); do kill -9 "$p"; done; sleep 2
  nohup bash deploy/cluster/tunnel.sh "$node" > $OUT/tunnel.log 2>&1 &
  for i in $(seq 200); do
    curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models" | grep -q 200 && break
    sleep 15
  done
  log "GPU: started job $job on $node"
}

gpu_phase() {
  until [ "$(date +%Y%m%d%H%M)" -ge 202612051200 ]; do sleep 300; done
  while pgrep -f "eval/chain_overnight_1205.sh" > /dev/null; do sleep 300; done
  serve || return 1
  source deploy/cluster_env.sh > /dev/null 2>&1
  curl -s -m 10 -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models" > $OUT/served_model.json
  for arm in ba sb; do
    $PY eval/synth_round.py smoke --arm $arm >> $OUT/${arm}_smoke.log 2>&1 || { log "GPU: $arm smoke failed (see $OUT/${arm}_smoke.log)"; return 1; }
  done
  log "GPU: smoke runs passed; BA and SB, two streams each"
  nice -n 5 $PY eval/synth_round.py run --arm ba --jobs 2 >> $OUT/ba_runs.log 2>&1 &
  nice -n 5 $PY eval/synth_round.py run --arm sb --jobs 2 >> $OUT/sb_runs.log 2>&1 &
  wait
  log "GPU: BA $(ls ~/Code/cs2680-scratch/synth-round/runs/ba/*/r*/meta.json 2>/dev/null | wc -l | tr -d ' ') and SB $(ls ~/Code/cs2680-scratch/synth-round/runs/sb/*/r*/meta.json 2>/dev/null | wc -l | tr -d ' ') of 45 done"
}

log "round S chain started"
cc_phase &
gpu_phase &
wait
$PY eval/synth_round.py score > $OUT/stats_printout.txt 2>&1
log "scored: $OUT/stats.txt"
cat $OUT/stats.txt
