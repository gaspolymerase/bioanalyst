#!/bin/bash
# eval-v1.6-rc1 development check (eval/CONFIRMATORY-2.md, "Choosing the BenchAnalyst version"): after the Biomni
# leftover chain has released the GPU, a Qwen3.6 job runs v1.6-rc1 on round 1's hardest tasks (now development data),
# 3 runs each, then the registered rule compares it with eval-v1.4-rc1's round-1 runs on the same tasks and writes
# choice.json. Stops there: the version is named in PROTOCOL.md and tagged before any round-2 BenchAnalyst run.
#   nohup caffeinate -ims bash eval/chain_v16_devcheck.sh >> eval/results/2026-12-02-v1.6-devcheck.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
log() { echo "$(date '+%F %T') $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }
OUT=eval/results/2026-12-02-v1.6-devcheck
SCRNA="c_colon_development c_meninges_immune c_kidney_fetal c_sclc_immune c_colorectum_stromal"
DONORS="H20.33.043 H21.33.031 H21.33.006 H20.33.037 H21.33.044 H20.33.034"
mkdir -p $OUT
log "waiting for the Biomni leftover chain to finish"
while pgrep -f chain_biomni_leftover.sh > /dev/null; do sleep 60; done
until nc -z 127.0.0.1 11080 2>/dev/null; do sleep 20; done
# a job cancelled just before (the Biomni chain's scancel) can stay listed while it completes: wait up to 10 min
for i in $(seq 20); do
  running=$(c 'squeue -h -u $USER -o %i' 2>/dev/null) || { log "cluster not reachable"; exit 1; }
  [ -z "$running" ] && break; sleep 30
done
[ -n "$running" ] && { log "a job of ours is still running ($running); not starting another"; exit 1; }
job=$(c 'cd ~/benchanalyst && sbatch --parsable -J ba-qwen36 serve_job.sh') || { log "sbatch failed"; exit 1; }
node=""; for i in $(seq 120); do node=$(c "squeue -h -j $job -t R -o %N") && [ -n "$node" ] && break; sleep 15; done
[ -n "$node" ] || { log "job $job did not start"; exit 1; }
pkill -f "deploy/cluster/tunnel.sh"; sleep 2
nohup bash deploy/cluster/tunnel.sh "$node" > eval/results/2026-12-02-tunnel-qwen36.log 2>&1 &
source deploy/cluster_env.sh > /dev/null 2>&1
for i in $(seq 160); do
  [ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")" = 200 ] && break; sleep 15
done
echo "$job $node" > $OUT/qwen36_job.txt
log "Qwen3.6 job $job on $node ready"
V16=$HOME/Code/cs2680-eval-v1.6-rc1/project
( SCRNA="$SCRNA" DONORS="$DONORS" BENCH_ROOT=$V16 SYSTEMS=agent bash eval/heldout_v12_suite.sh $OUT/v16rc1 scrna >> $OUT/scrna.log 2>&1 ) &
( SCRNA="$SCRNA" DONORS="$DONORS" BENCH_ROOT=$V16 SYSTEMS=agent bash eval/heldout_v12_suite.sh $OUT/v16rc1 seaad >> $OUT/seaad.log 2>&1 ) &
wait
log "dev check runs done"
.venv/bin/python eval/confirmatory_stats.py --arm BA=$OUT/v16rc1:agent --arm SB=eval/results/2026-11-28-confirmatory/ba_rc1:agent \
  --scrna "$(echo $SCRNA | tr ' ' ',')" --donors "$(echo $DONORS | tr ' ' ',')" --out $OUT/stats > $OUT/stats.txt 2>/dev/null
.venv/bin/python - "$OUT" <<'EOF'
import json, sys
out = sys.argv[1]
t = json.load(open(f"{out}/stats/tests.json"))
p = {r["assay"]: r for r in t["primary"] if r}
s = {r["assay"]: r for r in t["secondary"] if r}
ari_v, ari_r = p["scrna"]["mean_a"], p["scrna"]["mean_b"]
err_v, err_r = p["seaad"]["mean_a"], p["seaad"]["mean_b"]
comp_v = (s["scrna"]["completion"]["a"] * 15 + s["seaad"]["completion"]["a"] * 18) / 33
comp_r = (s["scrna"]["completion"]["b"] * 15 + s["seaad"]["completion"]["b"] * 18) / 33
ok = {"ari": ari_v >= ari_r - 0.02, "error": err_v <= err_r + 0.05, "completion": comp_v >= comp_r - 1e-9}
choice = {"rule": "CONFIRMATORY-2.md: ARI >= rc1 - 0.02, SEA-AD error <= rc1 + 0.05, completion >= rc1 (33 runs)",
          "v16rc1": {"ari": round(ari_v, 4), "error": round(err_v, 4), "completion": round(comp_v, 4)},
          "rc1_round1": {"ari": round(ari_r, 4), "error": round(err_r, 4), "completion": round(comp_r, 4)},
          "passes": ok, "version": "eval-v1.6" if all(ok.values()) else "eval-v1.5"}
json.dump(choice, open(f"{out}/choice.json", "w"), indent=1)
print(json.dumps(choice))
EOF
log "decision written to $OUT/choice.json; the Qwen3.6 job stays up for round 2"
