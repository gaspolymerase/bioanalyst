#!/bin/bash
# Round 3 (eval/CONFIRMATORY-3.md): BenchAnalyst (eval-v1.8-rc1, chosen by the registered rule) vs Claude Code on the
# 10 drawn scRNA sets, 3 runs each. Waits for the build, then BA on one cluster GPU (three streams) and CC on the
# laptop (sequential, waits out usage limits), then the registered analysis (CC in the comparison slot, so the primary
# scRNA row is the one-sided BA > CC test).
#   nohup caffeinate -ims bash eval/chain_round3.sh >> eval/results/2026-12-04-confirmatory-r3/chain.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
log() { echo "$(date '+%F %T') $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }
OUT=eval/results/2026-12-04-confirmatory-r3
D=$HOME/Code/cs2680-scratch/benchanalyst-data
V18=$HOME/Code/cs2680-eval-v1.8-rc1/project
R3="r3_lung_tip_organoid r3_small_intestine_fetal r3_skin_psoriasis r3_liver_immune r3_tonsil r3_kidney_cortex r3_prostate r3_ovary r3_breast_immune r3_ofc_nuclei"
A="r3_lung_tip_organoid r3_small_intestine_fetal r3_skin_psoriasis r3_liver_immune"
B="r3_tonsil r3_kidney_cortex r3_prostate"
C="r3_ovary r3_breast_immune r3_ofc_nuclei"
log "waiting for the round-3 build"
until grep -q "build done" $OUT/build.log 2>/dev/null; do sleep 30; done
n=$(ls -d $D/task_scrna_r3_* 2>/dev/null | wc -l | tr -d ' ')
[ "$n" = 10 ] || { log "only $n task folders built: stop"; exit 1; }
[ "$(git -C "$V18" rev-parse HEAD)" = "$(git rev-parse 'eval-v1.8-rc1^{commit}')" ] || { log "checkout is not eval-v1.8-rc1"; exit 1; }
# CC: sequential on the laptop with the eval-v1.1 runner, outside any repository
( SCRNA="$R3" bash eval/claude_code_suite.sh $OUT/cc scrna >> $OUT/cc.log 2>&1; log "CC done" ) & ccpid=$!
log "CC arm started"
# BA: one cluster GPU
until nc -z 127.0.0.1 11080 2>/dev/null; do sleep 20; done
running=$(c 'squeue -h -u $USER -o %i' 2>/dev/null) || { log "cluster not reachable"; exit 1; }
[ -n "$running" ] && { log "a job of ours is running ($running); not starting another"; exit 1; }
job=$(c 'cd ~/benchanalyst && sbatch --parsable -J ba-qwen36 serve_job.sh') || { log "sbatch failed"; exit 1; }
node=""; for i in $(seq 160); do node=$(c "squeue -h -j $job -t R -o %N") && [ -n "$node" ] && break; sleep 15; done
[ -n "$node" ] || { log "job $job did not start"; exit 1; }
for p in $(pgrep -f "deploy/cluster/tunnel.sh"); do kill -9 "$p"; done; pkill -f "127.0.0.1:31800:gpu-g7"; sleep 2
nohup bash deploy/cluster/tunnel.sh "$node" > $OUT/tunnel.log 2>&1 &
tunnel=$!
source deploy/cluster_env.sh > /dev/null 2>&1
code=""; for i in $(seq 200); do
  code=$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")
  [ "$code" = 200 ] && break; sleep 15
done
[ "$code" = 200 ] || { log "model server not answering"; c "scancel $job"; kill "$tunnel"; exit 1; }
curl -s -m 10 -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models" \
  | python3 -c 'import json,sys; print(" ".join(m["id"] for m in json.load(sys.stdin)["data"]))' > $OUT/served_model.txt
echo "eval-v1.8-rc1 ($(git -C $V18 rev-parse --short HEAD)); cluster job $job on $node ($(date '+%F %T'))" > $OUT/ba_version.txt
log "Qwen3.6 job $job on $node ready; BA in three streams"
( SCRNA="$A" BENCH_ROOT=$V18 SYSTEMS=agent bash eval/heldout_v12_suite.sh $OUT/ba scrna >> $OUT/ba_a.log 2>&1 ) & a=$!
( SCRNA="$B" BENCH_ROOT=$V18 SYSTEMS=agent bash eval/heldout_v12_suite.sh $OUT/ba scrna >> $OUT/ba_b.log 2>&1 ) & b=$!
( SCRNA="$C" BENCH_ROOT=$V18 SYSTEMS=agent bash eval/heldout_v12_suite.sh $OUT/ba scrna >> $OUT/ba_c.log 2>&1 ) & cc3=$!
wait $a $b $cc3
log "BA done: $(ls $OUT/ba/scrna/*/meta.json 2>/dev/null | wc -l | tr -d ' ') of 30 with meta.json"
c "scancel $job" && log "GPU job released"
kill "$tunnel" 2>/dev/null
wait $ccpid
log "CC: $(ls $OUT/cc/scrna/*/meta.json 2>/dev/null | wc -l | tr -d ' ') of 30 with meta.json"
.venv/bin/python eval/confirmatory_stats.py --arm BA=$OUT/ba:agent --arm SB=$OUT/cc:claude \
  --scrna "$(echo $R3 | tr ' ' ',')" --out $OUT/stats > $OUT/stats.txt 2>/dev/null
cat $OUT/stats.txt
log "round 3 done (arm SB in stats/ is Claude Code: the registered one-sided BA > CC test is the primary scRNA row)"
