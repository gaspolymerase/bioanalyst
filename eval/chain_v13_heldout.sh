#!/bin/bash
# Held-out v1.3 measurement (PROTOCOL.md, 2026-11-27; HELDOUT-v1.3.md): after the v1.3 development check says go and
# the new SEA-AD tasks are built, run BenchAnalyst eval-v1.3 and eval-v1.2 (reference) x3 on the new sets with the
# Ornith server the check used. On the laptop, detached:
#   nohup caffeinate -ims bash eval/chain_v13_heldout.sh >> eval/results/2026-11-27-heldout-v1.3/chain.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
GATE=${GATE:-eval/results/2026-11-27-v1.3.1-devcheck-ornith/gate.json}
OUT=eval/results/2026-11-27-heldout-v1.3
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
export SCRNA="tendon_quadriceps palate parotid prostate"
export DONORS="H21.33.027 H21.33.033 H20.33.030 H20.33.035 H21.33.037 H21.33.018"
mkdir -p "$OUT"
log() { echo "$(date '+%F %T') $*"; }

log "waiting for the development check"
until [ -s $GATE ]; do sleep 120; done
python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))["go"] else 1)' $GATE \
  || { log "development check says no-go: the held-out runs do not start (fixes to be revised first)"; exit 0; }
log "development check: go"
for d in $DONORS; do
  until [ -f "$D/task_seaad_${d}_NEUN/task.md" ]; do sleep 120; done
done
for n in $SCRNA; do [ -d "$D/task_scrna_$n" ] || { log "missing task_scrna_$n"; exit 1; }; done
log "all 10 tasks built"
source deploy/cluster_env.sh > /dev/null 2>&1
code=$(curl -s -m 10 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")
[ "$code" = 200 ] || { log "model server not answering ($code)"; exit 1; }
cp "$(dirname $GATE)/served_model.txt" "$OUT/served_model.txt" 2>/dev/null
for arm in v131:$HOME/Code/cs2680-eval-v1.3.1/project v12ref:$HOME/Code/cs2680-eval-v1.2/project; do
  log "arm ${arm%%:*}"
  BENCH_ROOT=${arm#*:} SYSTEMS=agent bash eval/heldout_v12_suite.sh "$OUT/${arm%%:*}" scrna seaad >> "$OUT/${arm%%:*}.log" 2>&1
  log "arm ${arm%%:*} done"
done
log "held-out v1.3 done"
