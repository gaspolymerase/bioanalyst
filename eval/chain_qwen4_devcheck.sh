#!/bin/bash
# Model ablation on development data (exploratory, not a registered test): the frozen eval-v1.8-rc1 with Qwen4-35B-A3B
# (RadixArk NVFP4, docs/QWEN4-SERVING.md) on all 30 seen scRNA sets (rounds 1-3), 3 runs each, compared per round with
# the same version on Qwen3.6 and with Claude Code. Uses the Qwen4 job already serving (ba-qwen4) and the open tunnel;
# releases the GPU at the end. The 3 liver runs of the smoke test (same version, flags and seeds) are reused.
#   nohup caffeinate -ims bash eval/chain_qwen4_devcheck.sh >> eval/results/2026-12-04-qwen4-devcheck.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
log() { echo "$(date '+%F %T') $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }
OUT=eval/results/2026-12-04-qwen4-devcheck
V18=$HOME/Code/cs2680-eval-v1.8-rc1/project
R1="c_colon_development c_meninges_immune c_kidney_fetal c_sclc_immune c_colorectum_stromal c_liver_cd45neg c_brain_ms_oligo c_skin_aging c_ureter_immune c_lung_alveolus"
R2="r2_crc_epithelial r2_retina_adult r2_muscle_vascular r2_medulla_sensory r2_forebrain_organoid r2_heart_infarct r2_tendon_hamstring r2_eye_nonneuronal r2_airway r2_kidney_normal"
R3="r3_lung_tip_organoid r3_small_intestine_fetal r3_skin_psoriasis r3_liver_immune r3_tonsil r3_kidney_cortex r3_prostate r3_ovary r3_breast_immune r3_ofc_nuclei"
A="c_colon_development c_meninges_immune c_kidney_fetal r2_crc_epithelial r2_retina_adult r2_muscle_vascular r3_lung_tip_organoid r3_small_intestine_fetal r3_skin_psoriasis r3_liver_immune"
B="c_sclc_immune c_colorectum_stromal c_brain_ms_oligo r2_medulla_sensory r2_forebrain_organoid r2_heart_infarct r3_tonsil r3_kidney_cortex r3_prostate"
C="c_skin_aging c_ureter_immune c_lung_alveolus r2_tendon_hamstring r2_eye_nonneuronal r2_airway r2_kidney_normal r3_ovary r3_breast_immune r3_ofc_nuclei"
mkdir -p $OUT/v18q4/scrna
[ "$(git -C "$V18" rev-parse HEAD)" = "$(git rev-parse 'eval-v1.8-rc1^{commit}')" ] || { log "checkout is not eval-v1.8-rc1"; exit 1; }
for r in 1 2 3; do s=eval/results/2026-12-04-qwen4-smoke/scrna/agent_c_liver_cd45neg_r$r; [ -f $s/meta.json ] && [ ! -e $OUT/v18q4/scrna/agent_c_liver_cd45neg_r$r ] && cp -R $s $OUT/v18q4/scrna/ && cp $s.log $OUT/v18q4/scrna/ 2>/dev/null; done
job=$(c 'squeue -h -u $USER -n ba-qwen4 -t R -o %i' | head -1)
[ -n "$job" ] || { log "no running ba-qwen4 job"; exit 1; }
source deploy/cluster_env.sh > /dev/null 2>&1
code=$(curl -s -m 20 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")
[ "$code" = 200 ] || { log "endpoint not answering ($code)"; exit 1; }
echo "Qwen4-35B-A3B RadixArk NVFP4 7d83fac3; vLLM 0.35.0rc1.dev271+gd865a269a; job $job ($(date '+%F %T'))" > $OUT/served_model.txt
log "Qwen4 job $job answering; eval-v1.8-rc1 on 30 seen sets, three streams"
( SCRNA="$A" BENCH_ROOT=$V18 SYSTEMS=agent bash eval/heldout_v12_suite.sh $OUT/v18q4 scrna >> $OUT/scrna_a.log 2>&1 ) & a=$!
( SCRNA="$B" BENCH_ROOT=$V18 SYSTEMS=agent bash eval/heldout_v12_suite.sh $OUT/v18q4 scrna >> $OUT/scrna_b.log 2>&1 ) & b=$!
( SCRNA="$C" BENCH_ROOT=$V18 SYSTEMS=agent bash eval/heldout_v12_suite.sh $OUT/v18q4 scrna >> $OUT/scrna_c.log 2>&1 ) & c3=$!
wait $a $b $c3
log "runs done: $(ls $OUT/v18q4/scrna/*/meta.json 2>/dev/null | wc -l | tr -d ' ') of 90 with meta.json"
c "scancel $job" && log "GPU job released"
for p in $(pgrep -f "deploy/cluster/tunnel.sh"); do kill -9 "$p"; done; pkill -f "127.0.0.1:31800:gpu-g7"
# per round: BA = v1.8 on Qwen4, SB slot = v1.8 on Qwen3.6 (same version), CC = Claude Code
S="--arm BA=$OUT/v18q4:agent"
.venv/bin/python eval/confirmatory_stats.py $S --arm SB=eval/results/2026-12-04-v1.8-devcheck/v18rc1:agent --arm CC=eval/results/2026-11-28-confirmatory/cc:claude --scrna "$(echo $R1 | tr ' ' ',')" --out $OUT/stats_r1 > $OUT/stats_r1.txt 2>/dev/null
.venv/bin/python eval/confirmatory_stats.py $S --arm SB=eval/results/2026-12-04-v1.8-devcheck/v18rc1:agent --arm CC=eval/results/2026-12-03-confirmatory-r2/cc:claude --scrna "$(echo $R2 | tr ' ' ',')" --out $OUT/stats_r2 > $OUT/stats_r2.txt 2>/dev/null
.venv/bin/python eval/confirmatory_stats.py $S --arm SB=eval/results/2026-12-04-confirmatory-r3/ba:agent --arm CC=eval/results/2026-12-04-confirmatory-r3/cc:claude --scrna "$(echo $R3 | tr ' ' ',')" --out $OUT/stats_r3 > $OUT/stats_r3.txt 2>/dev/null
for r in 1 2 3; do echo "round $r sets (SB = eval-v1.8-rc1 on Qwen3.6):"; cat $OUT/stats_r$r.txt; done | tee $OUT/stats.txt
log "done: Qwen4 ablation on 30 seen sets"
