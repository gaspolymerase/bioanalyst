#!/bin/bash
# eval-v1.7-rc1 development check (scRNA only): the scRNA changes of eval/SCRNA-DIAGNOSIS-3.md with the real model.
# Round 1's five hardest scRNA sets (development data since round 1), 3 runs each, Qwen3.6 on one cluster GPU, the
# same suite, seeds and 45-minute limit as the v1.6 check; compared with eval-v1.6-rc1's runs on the same sets
# (eval/results/2026-12-02-v1.6-devcheck/v16rc1) and Claude Code's round-1 runs. A development check: it decides whether
# a fresh registered round against Claude Code is worth running, and claims nothing by itself.
#   nohup caffeinate -ims bash eval/chain_v17_devcheck.sh >> eval/results/2026-12-04-v1.7-devcheck.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
log() { echo "$(date '+%F %T') $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }
OUT=eval/results/2026-12-04-v1.7-devcheck
V17=$HOME/Code/cs2680-eval-v1.7-rc1/project
SETS_A="c_colon_development c_meninges_immune c_kidney_fetal"
SETS_B="c_sclc_immune c_colorectum_stromal"
mkdir -p $OUT
[ "$(git -C "$V17" rev-parse HEAD)" = "$(git rev-parse 'eval-v1.7-rc1^{commit}')" ] || { log "checkout is not eval-v1.7-rc1"; exit 1; }
until nc -z 127.0.0.1 11080 2>/dev/null; do sleep 20; done
running=$(c 'squeue -h -u $USER -o %i' 2>/dev/null) || { log "cluster not reachable"; exit 1; }
[ -n "$running" ] && { log "a job of ours is running ($running); not starting another (one GPU at a time)"; exit 1; }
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
echo "$job $node $(date '+%F %T')" > $OUT/qwen36_job.txt
log "Qwen3.6 job $job on $node ready; v1.7-rc1 scRNA runs in two streams"
( SCRNA="$SETS_A" BENCH_ROOT=$V17 SYSTEMS=agent bash eval/heldout_v12_suite.sh $OUT/v17rc1 scrna >> $OUT/scrna_a.log 2>&1 ) & a=$!
( SCRNA="$SETS_B" BENCH_ROOT=$V17 SYSTEMS=agent bash eval/heldout_v12_suite.sh $OUT/v17rc1 scrna >> $OUT/scrna_b.log 2>&1 ) & b=$!
wait $a $b
log "runs done: $(ls $OUT/v17rc1/scrna/*/meta.json 2>/dev/null | wc -l | tr -d ' ') of 15 with meta.json"
c "scancel $job" && log "GPU job released"
kill "$tunnel" 2>/dev/null
.venv/bin/python eval/confirmatory_stats.py --arm BA=$OUT/v17rc1:agent --arm SB=eval/results/2026-12-02-v1.6-devcheck/v16rc1:agent \
  --arm CC=eval/results/2026-11-28-confirmatory/cc:claude \
  --scrna "$(echo $SETS_A $SETS_B | tr ' ' ',')" --out $OUT/stats > $OUT/stats.txt 2>/dev/null
cat $OUT/stats.txt
log "done (arm SB in stats/ is eval-v1.6-rc1, not the sandbox)"
