#!/bin/bash
# eval-v1.8-rc1 development check (scRNA only), the candidate rule of eval/CONFIRMATORY-3.md: the 20 seen sets (round 1's
# 10 and round 2's 10), 3 runs each, Qwen3.6 on one cluster GPU, the same suite, seeds and 45-minute limit as the
# v1.7-rc1 check (eval/results/2026-12-04-v1.7-devcheck/v17rc1, three streams); Claude Code's runs on the same sets beside them as a
# reference (they do not enter the choice). The changes are in eval/SCRNA-DIAGNOSIS-4.md.
#   git worktree add ~/Code/cs2680-eval-v1.8-rc1 eval-v1.8-rc1
#   (cd ~/Code/cs2680-eval-v1.8-rc1/project && uv sync --frozen --all-extras)
#   nohup caffeinate -ims bash eval/chain_v18_devcheck.sh >> eval/results/2026-12-04-v1.8-devcheck.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
log() { echo "$(date '+%F %T') $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }
OUT=eval/results/2026-12-04-v1.8-devcheck
V18=$HOME/Code/cs2680-eval-v1.8-rc1/project
R1="c_brain_ms_oligo c_colon_development c_colorectum_stromal c_kidney_fetal c_liver_cd45neg c_lung_alveolus c_meninges_immune c_sclc_immune c_skin_aging c_ureter_immune"
R2="r2_airway r2_crc_epithelial r2_eye_nonneuronal r2_forebrain_organoid r2_heart_infarct r2_kidney_normal r2_medulla_sensory r2_muscle_vascular r2_retina_adult r2_tendon_hamstring"
# three streams, as the v1.7-rc1 run on the same sets (60 runs in about 3.5 h)
SETS_A="c_brain_ms_oligo c_colon_development c_colorectum_stromal c_kidney_fetal r2_airway r2_crc_epithelial r2_eye_nonneuronal"
SETS_B="c_liver_cd45neg c_lung_alveolus c_meninges_immune r2_forebrain_organoid r2_heart_infarct r2_kidney_normal r2_medulla_sensory"
SETS_C="c_sclc_immune c_skin_aging c_ureter_immune r2_muscle_vascular r2_retina_adult r2_tendon_hamstring"
mkdir -p $OUT
[ "$(git -C "$V18" rev-parse HEAD)" = "$(git rev-parse 'eval-v1.8-rc1^{commit}')" ] || { log "checkout is not eval-v1.8-rc1"; exit 1; }
"$V18/.venv/bin/python" -c "import igraph, leidenalg, celltypist" || { log "the v1.8 environment lacks igraph/leidenalg/celltypist"; exit 1; }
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
log "Qwen3.6 job $job on $node ready; v1.8-rc1 scRNA runs in three streams"
( SCRNA="$SETS_A" BENCH_ROOT=$V18 SYSTEMS=agent bash eval/heldout_v12_suite.sh $OUT/v18rc1 scrna >> $OUT/scrna_a.log 2>&1 ) & a=$!
( SCRNA="$SETS_B" BENCH_ROOT=$V18 SYSTEMS=agent bash eval/heldout_v12_suite.sh $OUT/v18rc1 scrna >> $OUT/scrna_b.log 2>&1 ) & b=$!
( SCRNA="$SETS_C" BENCH_ROOT=$V18 SYSTEMS=agent bash eval/heldout_v12_suite.sh $OUT/v18rc1 scrna >> $OUT/scrna_c.log 2>&1 ) & cc=$!
wait $a $b $cc
log "runs done: $(ls $OUT/v18rc1/scrna/*/meta.json 2>/dev/null | wc -l | tr -d ' ') of 60 with meta.json"
c "scancel $job" && log "GPU job released"
kill "$tunnel" 2>/dev/null
V17RUNS=eval/results/2026-12-04-v1.7-devcheck/v17rc1
# BA = v1.8-rc1, SB slot = v1.7-rc1 (the other candidate), per round; CC beside as the reference
.venv/bin/python eval/confirmatory_stats.py --arm BA=$OUT/v18rc1:agent --arm SB=$V17RUNS:agent \
  --arm CC=eval/results/2026-11-28-confirmatory/cc:claude \
  --scrna "$(echo $R1 | tr ' ' ',')" --out $OUT/stats_r1 > $OUT/stats_r1.txt 2>/dev/null
.venv/bin/python eval/confirmatory_stats.py --arm BA=$OUT/v18rc1:agent --arm SB=$V17RUNS:agent \
  --arm CC=eval/results/2026-12-03-confirmatory-r2/cc:claude \
  --scrna "$(echo $R2 | tr ' ' ',')" --out $OUT/stats_r2 > $OUT/stats_r2.txt 2>/dev/null
cat $OUT/stats_r1.txt $OUT/stats_r2.txt
log "done (arm SB in stats_*/ is eval-v1.7-rc1, not the sandbox; the choice rule uses the mean ARI over all 20 sets)"
