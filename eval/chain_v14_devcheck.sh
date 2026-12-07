#!/bin/bash
# Choice of the final tag (eval/CONFIRMATORY.md, "Freeze and order"): after the held-out v1.3 arms finish, pause the
# Biomni fill (resumable), move the cluster GPU from Ornith to Qwen3.6, and run eval-v1.4-rc1 and eval-v1.3.1 x3 on the
# registered seen tasks; write devcheck/choice.json. The Qwen3.6 server stays up for the confirmatory runs.
#   nohup caffeinate -ims bash eval/chain_v14_devcheck.sh >> eval/results/2026-11-28-v1.4-devcheck-qwen36/chain.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
OUT=eval/results/2026-11-28-v1.4-devcheck-qwen36
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
export SCRNA="dental_pulp hippocampus endometrium_immune gut_epithelium"
export DONORS="H20.33.001 H21.33.009 H20.33.031"
mkdir -p "$OUT"
log() { echo "$(date '+%F %T') $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }

log "waiting for the held-out v1.3 arms"
until grep -q "held-out v1.3 done" eval/results/2026-11-27-heldout-v1.3/chain.log 2>/dev/null; do sleep 120; done
log "held-out v1.3 done; pausing the Biomni fill (resumable)"
pkill -f "biomni_suite_full.sh eval/results/2026-11-27-biomni-ornith-fill"; sleep 1; pkill -f "run_biomni.py"; sleep 5
c 'for j in $(squeue -h -u $USER -o %i); do scancel $j; done; for i in $(seq 60); do squeue -h -u $USER | grep -q . || exit 0; sleep 5; done; exit 1' \
  || { log "could not release the GPU"; exit 1; }
job=$(c 'cd ~/benchanalyst && sbatch --parsable -J ba-qwen36 serve_job.sh') || { log "sbatch failed"; exit 1; }
log "Qwen3.6 job $job submitted"
node=""
for i in $(seq 120); do node=$(c "squeue -h -j $job -t R -o %N") && [ -n "$node" ] && break; sleep 15; done
[ -n "$node" ] || { log "job $job did not start"; exit 1; }
pkill -f "deploy/cluster/tunnel.sh"; pkill -f "31800:gpu-g7"; sleep 2
nohup bash deploy/cluster/tunnel.sh "$node" > "$OUT/tunnel.log" 2>&1 &
source deploy/cluster_env.sh > /dev/null 2>&1
for i in $(seq 160); do
  [ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")" = 200 ] && break
  sleep 15
done
log "Qwen3.6 server on $node ready"
echo "nvidia/Qwen3.6-35B-A3B-NVFP4@1355db6a, vLLM 0.31.0, flags-qwen3.6.txt, cluster job $job" > "$OUT/served_model.txt"
for arm in v14rc1:$HOME/Code/cs2680-eval-v1.4-rc1/project v131:$HOME/Code/cs2680-eval-v1.3.1/project; do
  log "arm ${arm%%:*}"
  BENCH_ROOT=${arm#*:} SYSTEMS=agent bash eval/heldout_v12_suite.sh "$OUT/${arm%%:*}" scrna seaad >> "$OUT/${arm%%:*}.log" 2>&1
done
.venv/bin/python eval/confirmatory_stats.py --arm BA=$OUT/v14rc1:agent --arm SB=$OUT/v131:agent \
  --scrna ${SCRNA// /,} --donors ${DONORS// /,} --out "$OUT/stats" > "$OUT/stats.txt" 2>/dev/null
python3 - "$OUT" > "$OUT/choice.json" <<'PY'
import csv, json, sys
from collections import defaultdict
out = sys.argv[1]
rows = list(csv.DictReader(open(f"{out}/stats/scores.csv")))
agg = defaultdict(list); comp = defaultdict(list)
for r in rows:
    if r["exists"] != "True":
        continue
    agg[(r["arm"], r["assay"])].append(float(r["score"])); comp[r["arm"]].append(r["completed"] == "True")
m = {k: sum(v) / len(v) for k, v in agg.items()}
c = {k: sum(v) / len(v) for k, v in comp.items()}
# BA = rc1, SB = v1.3.1 (labels reused from the stats script)
ok = m.get(("BA", "scrna"), 0) >= m.get(("SB", "scrna"), 0) and m.get(("BA", "seaad"), 9) <= m.get(("SB", "seaad"), 9) \
     and c.get("BA", 0) >= c.get("SB", 0)
print(json.dumps({"rc1": {"scrna_ari": m.get(("BA", "scrna")), "seaad_err": m.get(("BA", "seaad")), "completion": c.get("BA")},
                  "v131": {"scrna_ari": m.get(("SB", "scrna")), "seaad_err": m.get(("SB", "seaad")), "completion": c.get("SB")},
                  "choose": "eval-v1.4 (rc1)" if ok else "eval-v1.3.1"}, indent=1))
PY
log "choice: $(cat $OUT/choice.json | tr -d '\n' | cut -c1-300)"
log "done; the Qwen3.6 server (job $job) stays up"
