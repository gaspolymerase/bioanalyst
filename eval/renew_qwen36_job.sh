#!/bin/bash
# Before the Qwen3.6 server job reaches its 23 h limit: pause the confirmatory local streams, set aside runs cut off
# mid-way (they lack meta.json; the resumable suites redo them), replace the job with a fresh one, move the tunnel, and
# restart the confirmatory chain (finished runs are skipped). Infrastructure only; logged in the chain log.
#   AT="2026-11-29 20:40" nohup bash eval/renew_qwen36_job.sh >> eval/results/2026-11-28-confirmatory/renew.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
OUT=eval/results/2026-11-28-confirmatory
log() { echo "$(date '+%F %T') $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }
target=$(date -j -f "%Y-%m-%d %H:%M" "${AT:?set AT}" +%s)
while [ "$(date +%s)" -lt "$target" ]; do
  grep -q "confirmatory local arms done" "$OUT/local_chain.log" 2>/dev/null && { log "arms already done; no renewal"; exit 0; }
  sleep 60
done
grep -q "confirmatory local arms done" "$OUT/local_chain.log" 2>/dev/null && { log "arms already done; no renewal"; exit 0; }
log "renewing the Qwen3.6 job: pausing the streams"
pkill -f chain_confirmatory_local.sh; pkill -f "heldout_v12_suite.sh eval/results/2026-11-28-confirmatory"; pkill -f "biomni_suite_full.sh eval/results/2026-11-28-confirmatory"
sleep 2; pkill -f "benchanalyst analyze .*2026-11-28-confirmatory"; pkill -f "ada_agent.py .*2026-11-28-confirmatory"; pkill -f "run_biomni.py .*2026-11-28-confirmatory"; sleep 5
mkdir -p "$OUT/cut_by_renewal"
for d in "$OUT"/{ba,sb,bi,ba_rc1}/{scrna,seaad}/*_r[0-9]; do
  [ -d "$d" ] || continue
  [ -f "$d/meta.json" ] || [ -f "$d/biomni_meta.json" ] && continue
  arm=$(basename "$(dirname "$(dirname "$d")")")
  mkdir -p "$OUT/cut_by_renewal/$arm"; mv "$d" "$OUT/cut_by_renewal/$arm/"; [ -f "$d.log" ] && mv "$d.log" "$OUT/cut_by_renewal/$arm/"
  log "set aside (cut mid-run): $arm/$(basename "$d")"
done
c 'for j in $(squeue -h -u $USER -o %i); do scancel $j; done; for i in $(seq 60); do squeue -h -u $USER | grep -q . || exit 0; sleep 5; done; exit 1' || { log "could not release the GPU"; exit 1; }
job=$(c 'cd ~/benchanalyst && sbatch --parsable -J ba-qwen36 serve_job.sh') || { log "sbatch failed"; exit 1; }
node=""; for i in $(seq 120); do node=$(c "squeue -h -j $job -t R -o %N") && [ -n "$node" ] && break; sleep 15; done
[ -n "$node" ] || { log "job $job did not start"; exit 1; }
pkill -f "deploy/cluster/tunnel.sh"; pkill -f "31800:gpu-g7"; sleep 2
nohup bash deploy/cluster/tunnel.sh "$node" > "$OUT/tunnel.log" 2>&1 &
source deploy/cluster_env.sh > /dev/null 2>&1
for i in $(seq 160); do
  [ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")" = 200 ] && break; sleep 15
done
log "new Qwen3.6 job $job on $node ready; restarting the confirmatory chain"
echo "renewed: cluster job $job ($(date '+%F %T'))" >> "$OUT/served_model_local.txt"
nohup caffeinate -ims bash eval/chain_confirmatory_local.sh >> "$OUT/local_chain.log" 2>&1 &
