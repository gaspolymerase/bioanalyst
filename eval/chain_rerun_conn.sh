#!/bin/bash
# Re-runs the runs a 2026-11-30 04:18 tunnel drop killed on the Ornith job (connection errors in about 3 s each: 25 BA-O,
# 27 v1.3 held-out v1.2 reference, 51 Biomni fill). Infrastructure failures, re-run under the protocol; the failed runs
# are kept under each results folder's infra_failed_conn/. The suites now hold the queue while the endpoint is down
# (eval/conn_guard.sh). Six streams on the one Ornith server; afterwards each arm is re-scored with its full lists.
#   nohup caffeinate -ims bash eval/chain_rerun_conn.sh >> eval/results/2026-11-30-rerun-conn.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
log() { echo "$(date '+%F %T') $*"; }
source deploy/cluster_env.sh > /dev/null 2>&1
. eval/conn_guard.sh
C=eval/results/2026-11-28-confirmatory
R=eval/results/2026-11-27-heldout-v1.3/v12ref
B=eval/results/2026-11-27-biomni-ornith-fill
for root in $C/ba_o $R $B; do
  for run in $root/*/*_r[0-9]; do [ -d "$run" ] && conn_failed "$run" && set_aside "$run" "$root"; done
done
wait_endpoint
OSCRNA="c_liver_cd45neg c_kidney_fetal c_colorectum_stromal c_brain_ms_oligo c_skin_aging c_sclc_immune c_ureter_immune c_meninges_immune c_lung_alveolus c_colon_development"
ODONORS="H21.33.044 H20.33.037 H20.33.012 H21.33.029 H21.33.006 H20.33.043 H21.33.011 H20.33.039 H21.33.021 H21.33.004 H20.33.034 H21.33.031"
RSCRNA="tendon_quadriceps palate parotid prostate"
RDONORS="H21.33.027 H21.33.033 H20.33.030 H20.33.035 H21.33.037 H21.33.018"
V131=$HOME/Code/cs2680-eval-v1.3.1/project
V12=$HOME/Code/cs2680-eval-v1.2/project
( SCRNA="c_liver_cd45neg c_kidney_fetal c_colorectum_stromal c_brain_ms_oligo c_skin_aging" DONORS="$ODONORS" BENCH_ROOT=$V131 SYSTEMS=agent \
    bash eval/heldout_v12_suite.sh $C/ba_o scrna >> $C/ba_o.log 2>&1; log "BA-O stream A done" ) &
( SCRNA="c_sclc_immune c_ureter_immune c_meninges_immune c_lung_alveolus c_colon_development" DONORS="$ODONORS" BENCH_ROOT=$V131 SYSTEMS=agent \
    bash eval/heldout_v12_suite.sh $C/ba_o scrna >> $C/ba_o.log 2>&1; log "BA-O stream B done" ) &
( SCRNA="$RSCRNA" DONORS="$RDONORS" BENCH_ROOT=$V12 SYSTEMS=agent bash eval/heldout_v12_suite.sh $R scrna >> $R.log 2>&1; log "v12ref scRNA done" ) &
( SCRNA="$RSCRNA" DONORS="$RDONORS" BENCH_ROOT=$V12 SYSTEMS=agent bash eval/heldout_v12_suite.sh $R seaad >> $R.log 2>&1; log "v12ref SEA-AD done" ) &
( bash eval/biomni_suite_full.sh $B scrna >> $B/suite.log 2>&1; log "Biomni fill scRNA done" ) &
( bash eval/biomni_suite_full.sh $B seaad >> $B/suite.log 2>&1; log "Biomni fill SEA-AD done" ) &
wait
# re-score each arm over its full lists (every run exists now, so the suites only score)
SCRNA="$OSCRNA" DONORS="$ODONORS" BENCH_ROOT=$V131 SYSTEMS=agent bash eval/heldout_v12_suite.sh $C/ba_o scrna seaad >> $C/ba_o.log 2>&1
SCRNA="$RSCRNA" DONORS="$RDONORS" BENCH_ROOT=$V12 SYSTEMS=agent bash eval/heldout_v12_suite.sh $R scrna seaad >> $R.log 2>&1
bash eval/biomni_suite_full.sh $B elisa scrna seaad >> $B/suite.log 2>&1
log "all re-runs done and scored"
# release the GPU (one job at a time on the course cluster)
ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 'for j in $(squeue -h -u $USER -n ba-ornith -o %i); do scancel $j; done' && log "Ornith job released"
pkill -f "deploy/cluster/tunnel.sh"
