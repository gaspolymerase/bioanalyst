#!/bin/bash
# Round 2: the one BI run that failed on the harness, not the model. The two BI streams (scRNA, SEA-AD) started at the
# same second and both created bi/biomni_data; biomni_r2_crc_epithelial_r1 died with FileExistsError before any model
# call. Once the BI scRNA stream is done (so nothing else writes that set), set it aside under infra_failed_race/ and
# re-run it with the same runner, model, limit and seed rules (the suite skips the runs that have a meta file).
#   nohup caffeinate -ims bash eval/chain_r2_bi_rerun.sh >> eval/results/2026-12-03-confirmatory-r2/bi_rerun.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
log() { echo "$(date '+%F %T') $*"; }
OUT=eval/results/2026-12-03-confirmatory-r2
R=$OUT/bi/scrna/biomni_r2_crc_epithelial_r1
log "waiting for the BI scRNA stream"
until grep -q "BI scRNA done" $OUT/local_chain.log; do sleep 60; done
grep -q FileExistsError "$R.log" || { log "$R did not fail on the data folder: leave it"; exit 1; }
mkdir -p $OUT/bi/infra_failed_race/scrna
mv "$R" "$R.log" $OUT/bi/infra_failed_race/scrna/ && log "set aside $R (FileExistsError on bi/biomni_data)"
source deploy/cluster_env.sh > /dev/null 2>&1
SCRNA="r2_crc_epithelial" bash eval/biomni_suite_full.sh $OUT/bi scrna >> $OUT/bi.log 2>&1
[ -f "$R/biomni_meta.json" ] || [ -f "$R/meta.json" ] && log "re-run done: $(cat $R/biomni_meta.json $R/meta.json 2>/dev/null | head -c 200)"
