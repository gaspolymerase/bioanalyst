#!/bin/bash
# Round 3 (eval/CONFIRMATORY-3.md): download the 10 drawn CELLxGENE datasets by version id and build them with the
# frozen eval-v1.1 builder, as round 2 did (CONFIRMATORY-2-DATA.md). No label or expression value is looked at.
set -u
D=$HOME/Code/cs2680-scratch/benchanalyst-data
SRC=$D/cellxgene_conf3
mkdir -p $SRC
log() { echo "$(date '+%F %T') $*"; }
DRAW=$(dirname "$0")/results/2026-12-04-confirmatory-r3/draw.jsonl
# names from each dataset's tissue and title (the draw's order)
NAMES=(r3_lung_tip_organoid r3_small_intestine_fetal r3_skin_psoriasis r3_liver_immune r3_tonsil r3_kidney_cortex
       r3_prostate r3_ovary r3_breast_immune r3_ofc_nuclei)
i=0
while read -r line; do
  v=$(echo "$line" | python3 -c 'import json,sys; print(json.load(sys.stdin)["version_id"])')
  n=${NAMES[$i]}; i=$((i+1))
  log "download $n ($v)"
  curl -sS --fail -C - --retry 4 -o $SRC/$n.h5ad https://datasets.cellxgene.cziscience.com/$v.h5ad || { log "download failed: $n"; exit 1; }
  echo "$n $v" >> $SRC/names.txt
done < "$DRAW"
log "downloads done ($(du -sh $SRC | cut -f1)); building with the frozen eval-v1.1 builder"
cd $HOME/Code/cs2680-eval/project
.venv/bin/python eval/make_cellxgene_task.py --src $SRC --out $D 2>&1 | grep -viE "warn" | tail -30
log "build done: $(ls -d $D/task_scrna_r3_* 2>/dev/null | wc -l | tr -d ' ') task folders"
