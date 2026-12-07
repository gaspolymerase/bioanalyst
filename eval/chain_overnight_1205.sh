#!/bin/bash
# Overnight GPU plan for 2026-12-04/05 (the user's hands-on demo is at 10:00 on the 5th; the GPU is ours until then).
#  1. Wait for the Qwen4 ablation (eval/chain_qwen4_devcheck.sh) to finish and release its GPU.
#  2. Qwen3.6 (the registered model, serve_job.sh, 23 h limit) on one cluster GPU, tunnel to 127.0.0.1:31800.
#  3. Item 1: eval/public_agent_suite2.py, all 14 public tasks x 3 seeds with the frozen eval-v1.8-rc1, 3 at a time,
#     then scored (eval/PUBLIC-AGENT-2.md).
#  4. If eval-v1.9-rc1 is tagged and its frozen checkout is built (polled every 10 min until 03:30): its scRNA
#     development check with the real model, as eval/chain_qwen4_devcheck.sh (30 seen sets; only round 3's 10 if it
#     starts after 03:30; skipped after 07:00), with stats per round against eval-v1.8-rc1 on Qwen3.6 and Claude Code.
#  5. The GPU job and the tunnel are LEFT RUNNING for the demo (no scancel).
#   nohup caffeinate -ims bash eval/chain_overnight_1205.sh >> eval/results/2026-12-05-overnight.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
log() { echo "$(date '+%F %T') $*"; }
status() { echo "$(date '+%F %T') $*" > eval/results/2026-12-05-overnight.status; log "STATUS: $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }
QLOG=eval/results/2026-12-04-qwen4-devcheck.log
OUT=eval/results/2026-12-05-overnight
V18=$HOME/Code/cs2680-eval-v1.8-rc1/project
V19=$HOME/Code/cs2680-eval-v1.9-rc1/project
SCR=$HOME/Code/cs2680-scratch/public-agent-v18
mkdir -p $OUT
[ "$(git -C "$V18" rev-parse HEAD)" = "$(git rev-parse 'eval-v1.8-rc1^{commit}')" ] || { status "stop: $V18 is not eval-v1.8-rc1"; exit 1; }

# 1. the Qwen4 ablation done and its job gone
status "waiting for the Qwen4 ablation to finish"
until grep -q "done: Qwen4 ablation" $QLOG 2>/dev/null; do sleep 60; done
log "Qwen4 ablation done"
until nc -z 127.0.0.1 11080 2>/dev/null; do log "VPN SOCKS not up; waiting"; sleep 60; done
clear=""
for i in $(seq 20); do
  running=$(c 'squeue -h -u $USER -o %i' 2>/dev/null) || { log "cluster not reachable (try $i)"; sleep 30; continue; }
  [ -z "$running" ] && { clear=1; break; }
  log "our job(s) still in the queue: $running"; sleep 30
done
[ -n "$clear" ] || { status "stop: a job of ours is still in the queue 10 min after the Qwen4 chain (one GPU at a time)"; exit 1; }

# 2. Qwen3.6 serving + tunnel
job=$(c 'cd ~/benchanalyst && sbatch --parsable -J ba-qwen36 serve_job.sh') || { status "stop: sbatch failed"; exit 1; }
node=""; for i in $(seq 160); do node=$(c "squeue -h -j $job -t R -o %N") && [ -n "$node" ] && break; sleep 15; done
[ -n "$node" ] || { status "stop: job $job did not start"; exit 1; }
for p in $(pgrep -f "deploy/cluster/tunnel.sh"); do kill -9 "$p"; done; pkill -f "127.0.0.1:31800:gpu-g7"; sleep 2
nohup bash deploy/cluster/tunnel.sh "$node" > $OUT/tunnel.log 2>&1 &
tunnel=$!
source deploy/cluster_env.sh > /dev/null 2>&1
code=""; for i in $(seq 200); do
  code=$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")
  [ "$code" = 200 ] && break; sleep 15
done
[ "$code" = 200 ] || { status "stop: model server not answering (job $job left running for a look)"; exit 1; }
curl -s -m 10 -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models" \
  | python3 -c 'import json,sys; print(" ".join(m["id"] for m in json.load(sys.stdin)["data"]))' > $OUT/served_model.txt
echo "Qwen3.6-35B-A3B NVFP4 (serve_job.sh, flags-qwen3.6.txt); cluster job $job on $node; tunnel pid $tunnel ($(date '+%F %T'))" > $OUT/job.txt
status "Qwen3.6 job $job on $node answering; tunnel pid $tunnel; item 1 starting"

# 3. item 1: 14 public tasks x 3 seeds, frozen eval-v1.8-rc1
BENCH_ROOT=$V18 nice -n 5 .venv/bin/python eval/public_agent_suite2.py run --seeds 1001,1002,1003 --jobs 3 \
  --runs $SCR/runs/ba >> $OUT/item1_runs.log 2>&1
log "item 1 runs done: $(ls $SCR/runs/ba/*/s*/meta.json 2>/dev/null | wc -l | tr -d ' ') of 42 with meta.json"
nice -n 10 env PYTHONPATH=. .venv/bin/python eval/public_agent_suite2.py score --arm ba=$SCR/runs/ba > $OUT/item1_scores.txt 2>&1
status "item 1 done and scored ($OUT/item1_scores.txt, eval/results/2026-12-05-public-agent-v18/scores.csv)"

# 4. eval-v1.9-rc1 scRNA development check, if the candidate is ready in time
v19_ready() {
  git rev-parse -q --verify 'refs/tags/eval-v1.9-rc1' >/dev/null || return 1
  [ -x "$V19/.venv/bin/benchanalyst" ] || return 1
  [ "$(git -C "$V19" rev-parse HEAD 2>/dev/null)" = "$(git rev-parse 'eval-v1.9-rc1^{commit}')" ]
}
hm() { date +%H%M | sed 's/^0*//'; }
until v19_ready; do
  now=$(hm); now=${now:-0}
  if [ "$now" -ge 330 ] && [ "$now" -lt 1200 ]; then status "eval-v1.9-rc1 not ready by 03:30: no v1.9 check tonight; GPU job $job and tunnel left running for the demo"; exit 0; fi
  log "eval-v1.9-rc1 not ready; next look in 10 min"; sleep 600
done
now=$(hm); now=${now:-0}
if [ "$now" -ge 700 ] && [ "$now" -lt 1200 ]; then status "eval-v1.9-rc1 ready only after 07:00: skipped; GPU job and tunnel left running"; exit 0; fi
R1="c_colon_development c_meninges_immune c_kidney_fetal c_sclc_immune c_colorectum_stromal c_liver_cd45neg c_brain_ms_oligo c_skin_aging c_ureter_immune c_lung_alveolus"
R2="r2_crc_epithelial r2_retina_adult r2_muscle_vascular r2_medulla_sensory r2_forebrain_organoid r2_heart_infarct r2_tendon_hamstring r2_eye_nonneuronal r2_airway r2_kidney_normal"
R3="r3_lung_tip_organoid r3_small_intestine_fetal r3_skin_psoriasis r3_liver_immune r3_tonsil r3_kidney_cortex r3_prostate r3_ovary r3_breast_immune r3_ofc_nuclei"
if [ "$now" -ge 330 ] && [ "$now" -lt 1200 ]; then
  ROUNDS="3"
  A="r3_lung_tip_organoid r3_small_intestine_fetal r3_skin_psoriasis r3_liver_immune"
  B="r3_tonsil r3_kidney_cortex r3_prostate"
  C="r3_ovary r3_breast_immune r3_ofc_nuclei"
else
  ROUNDS="1 2 3"
  A="c_colon_development c_meninges_immune c_kidney_fetal r2_crc_epithelial r2_retina_adult r2_muscle_vascular r3_lung_tip_organoid r3_small_intestine_fetal r3_skin_psoriasis r3_liver_immune"
  B="c_sclc_immune c_colorectum_stromal c_brain_ms_oligo r2_medulla_sensory r2_forebrain_organoid r2_heart_infarct r3_tonsil r3_kidney_cortex r3_prostate"
  C="c_skin_aging c_ureter_immune c_lung_alveolus r2_tendon_hamstring r2_eye_nonneuronal r2_airway r2_kidney_normal r3_ovary r3_breast_immune r3_ofc_nuclei"
fi
VO=eval/results/2026-12-05-v1.9-devcheck
mkdir -p $VO/v19rc1/scrna
echo "eval-v1.9-rc1 ($(git -C $V19 rev-parse --short HEAD)); Qwen3.6 job $job on $node; rounds $ROUNDS ($(date '+%F %T'))" > $VO/version.txt
status "eval-v1.9-rc1 scRNA development check started (rounds $ROUNDS, three streams)"
( SCRNA="$A" BENCH_ROOT=$V19 SYSTEMS=agent bash eval/heldout_v12_suite.sh $VO/v19rc1 scrna >> $VO/scrna_a.log 2>&1 ) & a=$!
( SCRNA="$B" BENCH_ROOT=$V19 SYSTEMS=agent bash eval/heldout_v12_suite.sh $VO/v19rc1 scrna >> $VO/scrna_b.log 2>&1 ) & b=$!
( SCRNA="$C" BENCH_ROOT=$V19 SYSTEMS=agent bash eval/heldout_v12_suite.sh $VO/v19rc1 scrna >> $VO/scrna_c.log 2>&1 ) & c3=$!
wait $a $b $c3
log "v1.9 runs done: $(ls $VO/v19rc1/scrna/*/meta.json 2>/dev/null | wc -l | tr -d ' ') with meta.json"
# per round: BA = v1.9 on Qwen3.6, SB slot = v1.8 on Qwen3.6 (the same model), CC = Claude Code
S="--arm BA=$VO/v19rc1:agent"
for r in $ROUNDS; do
  case $r in
    1) sets=$R1; sb=eval/results/2026-12-04-v1.8-devcheck/v18rc1; cc=eval/results/2026-11-28-confirmatory/cc ;;
    2) sets=$R2; sb=eval/results/2026-12-04-v1.8-devcheck/v18rc1; cc=eval/results/2026-12-03-confirmatory-r2/cc ;;
    3) sets=$R3; sb=eval/results/2026-12-04-confirmatory-r3/ba; cc=eval/results/2026-12-04-confirmatory-r3/cc ;;
  esac
  .venv/bin/python eval/confirmatory_stats.py $S --arm SB=$sb:agent --arm CC=$cc:claude \
    --scrna "$(echo $sets | tr ' ' ',')" --out $VO/stats_r$r > $VO/stats_r$r.txt 2>/dev/null
done
for r in $ROUNDS; do echo "round $r sets (BA = eval-v1.9-rc1, SB = eval-v1.8-rc1, both on Qwen3.6; CC = Claude Code):"; cat $VO/stats_r$r.txt; done > $VO/stats.txt
.venv/bin/python - $VO $ROUNDS >> $VO/stats.txt <<'PY'
import sys, pandas as pd
vo, rounds = sys.argv[1], sys.argv[2:]
t = pd.concat([pd.read_csv(f"{vo}/stats_r{r}/tasks.csv") for r in rounds])
t = t[t.assay == "scrna"]
print(f"\nmean ARI over the {t.task.nunique()} sets (BA = v1.9, SB = v1.8, both Qwen3.6; CC):")
print(t.groupby("arm").score.agg(["mean", "count"]).round(3).to_string())
PY
cat $VO/stats.txt
status "eval-v1.9-rc1 development check done ($VO/stats.txt); GPU job $job and tunnel left running for the demo"
