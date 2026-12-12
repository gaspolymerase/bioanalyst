#!/bin/bash
# Round 4 (eval/CONFIRMATORY-4.md): download the drawn CELLxGENE datasets by version id and build them with
# eval/make_cellxgene_task.py (byte-identical to the frozen eval-v1.1 builder), in BioAnalyst's environment, into
# ~/Code/bioanalyst-data/round4 (ROUND4_DATA to change it). The course data folder is not written. No label or
# expression value is looked at. Names are fixed by rule before the draw (eval/run_round4.py names):
# r4_<draw position>_<first tissue>.
#
#   bash eval/build_round4.sh DRAW.jsonl [PYTHON]
set -u
DRAW=${1:?usage: build_round4.sh DRAW.jsonl [PYTHON]}
HERE=$(cd "$(dirname "$0")" && pwd)
PY=${2:-$HERE/../.venv/bin/python}
D=${ROUND4_DATA:-$HOME/Code/bioanalyst-data/round4}
SRC=$D/cellxgene
mkdir -p "$SRC"
log() { echo "$(date '+%F %T') $*"; }
"$PY" "$HERE/run_round4.py" names "$DRAW" > "$SRC/names.txt" || { log "could not name the drawn sets"; exit 1; }
while read -r n v; do
  log "download $n ($v)"
  curl -sS --fail -C - --retry 4 -o "$SRC/$n.h5ad" "https://datasets.cellxgene.cziscience.com/$v.h5ad" \
    || { log "download failed: $n"; exit 1; }
done < "$SRC/names.txt"
log "downloads done ($(du -sh "$SRC" | cut -f1)); building"
"$PY" "$HERE/make_cellxgene_task.py" --src "$SRC" --out "$D" 2>&1 | grep -viE "warn" | tail -30
log "build done: $(ls -d "$D"/task_scrna_r4_* 2>/dev/null | wc -l | tr -d ' ') task folders, labels in $D/labels"
