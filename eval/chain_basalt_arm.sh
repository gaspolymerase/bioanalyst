#!/bin/bash
# After the Ornith held-out arm: swap the cluster GPU to Qwen3.8-27B on Basalt, run the quality check on development
# data, and start the held-out v1.2 suite only if it passes (PROTOCOL.md, 2026-11-26). Runs on the laptop, detached:
#   nohup caffeinate -ims bash eval/chain_basalt_arm.sh >> eval/results/2026-11-26-heldout-v1.2-qwen38basalt/chain.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
ORNITH=eval/results/2026-11-26-heldout-v1.2-ornith
OUT=eval/results/2026-11-26-heldout-v1.2-qwen38basalt
CHECK=$OUT/devcheck
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
mkdir -p "$CHECK"
log() { echo "$(date '+%F %T') $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }

log "waiting for the Ornith suite"
until grep -q "suite done" $ORNITH/suite.log 2>/dev/null; do sleep 120; done
log "Ornith suite done; releasing its GPU"
c 'for j in $(squeue -h -u $USER -n ba-ornith -o %i); do scancel $j; done; for i in $(seq 60); do squeue -h -u $USER | grep -q . || exit 0; sleep 5; done; exit 1' \
  || { log "a job is still queued; stopping (one GPU at a time)"; exit 1; }
job=$(c 'cd ~/benchanalyst && sbatch --parsable basalt_serve_job.sh') || { log "sbatch failed"; exit 1; }
log "Basalt job $job submitted"
node=""
for i in $(seq 120); do
  node=$(c "squeue -h -j $job -t R -o %N") && [ -n "$node" ] && break; sleep 15
done
[ -n "$node" ] || { log "job $job did not start"; exit 1; }
log "node $node; moving the tunnel"
pkill -f "deploy/cluster/tunnel.sh"; pkill -f "31800:gpu-g7"; sleep 2
nohup bash deploy/cluster/tunnel.sh "$node" > "$OUT/tunnel.log" 2>&1 &
sleep 10
source deploy/cluster_env.sh > /dev/null 2>&1
# Basalt answers at once and loads lazily: a first request, then /health until loaded (20 min max)
curl -s -m 10 -o /dev/null -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models"
for i in $(seq 240); do
  curl -s -m 5 http://127.0.0.1:31800/health | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("service")=="basalt" and d.get("loaded") else 1)' 2>/dev/null && break
  sleep 5
done
curl -s -m 5 http://127.0.0.1:31800/health | grep -q '"loaded": true' || { log "Basalt did not load"; exit 1; }
log "Basalt loaded: $(curl -s -m 5 -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models" | python3 -c 'import json,sys; print([m["id"] for m in json.load(sys.stdin)["data"]])')"
echo "jesdga/Qwen3.8-27B-Basalt@10c9a90e Qwen3.8-27B-QUASAR-NVFP4.basalt, Basalt v0.5.7 (1 slot, served as cs2680-model), cluster job $job" > "$OUT/served_model.txt"

# ---- quality check (development data; eval-v1.2 code, as the held-out runs)
F=$HOME/Code/cs2680-eval-v1.2/project
for rep in 1 2 3; do
  for t in scrna_dental_pulp seaad_H20.33.001_NEUN; do
    run=$CHECK/${t}_r$rep
    [ -f "$run/meta.json" ] && continue
    log "check $t r$rep"
    (cd "$F" && BENCHANALYST_SEED=$((1000 + rep)) .venv/bin/benchanalyst analyze "$D/task_$t" --out "$OLDPWD/$run") > "$run.log" 2>&1
  done
done
python3 - "$CHECK" "$D" > "$CHECK/gate.json" <<'PY'
import json, subprocess, sys
from pathlib import Path
check, data = Path(sys.argv[1]), Path(sys.argv[2])
runs, aris, tables = [], [], 0
for m in sorted(check.glob("*_r*/meta.json")):
    meta = json.loads(m.read_text())
    runs.append({"run": m.parent.name, "finished": bool(meta.get("finished")), "reason": meta.get("reason")})
    if m.parent.name.startswith("scrna"):
        r = subprocess.run([".venv/bin/python", "eval/score_annotation.py", "--labels",
                            str(data / "labels/dental_pulp_celltypes.csv"), "--run", str(m.parent)],
                           capture_output=True, text=True)
        try:
            aris.append(json.loads(r.stdout)["ari"])
        except Exception:  # noqa: BLE001
            aris.append(0.0)
    else:
        s = m.parent / "summary.csv"
        if s.exists() and "layer" in s.read_text().splitlines()[0].lower():
            tables += 1
fin = sum(r["finished"] for r in runs)
mean_ari = sum(aris) / len(aris) if aris else 0.0
ok = len(runs) == 6 and fin >= 5 and mean_ari >= 0.60 and tables >= 2
print(json.dumps({"pass": ok, "finished": fin, "runs": runs, "scrna_ari": aris, "scrna_mean_ari": round(mean_ari, 3),
                  "seaad_tables": tables}, indent=1))
PY
log "gate: $(python3 -c 'import json,sys; g=json.load(open(sys.argv[1])); print({k: g[k] for k in ("pass","finished","scrna_mean_ari","seaad_tables")})' "$CHECK/gate.json")"
python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1]))["pass"] else 1)' "$CHECK/gate.json" \
  || { log "quality check failed: the held-out arm is not run"; exit 0; }

# ---- held-out suite
log "quality check passed; held-out suite"
BENCH_ROOT=$F SYSTEMS=agent bash eval/heldout_v12_suite.sh "$OUT" scrna seaad >> "$OUT/suite.log" 2>&1
log "held-out suite finished"
