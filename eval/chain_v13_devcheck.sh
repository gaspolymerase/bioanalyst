#!/bin/bash
# eval-v1.3 development check (PROTOCOL.md, 2026-11-27): start Ornith on the cluster (one GPU), move the tunnel, run
# task_scrna_dental_pulp x3 and task_seaad_H20.33.001_NEUN x3 from the frozen v1.3 checkout, and write gate.json.
# The Ornith server is left running for the held-out v1.3 runs. On the laptop, detached:
#   nohup caffeinate -ims bash eval/chain_v13_devcheck.sh >> eval/results/2026-11-27-v1.3-devcheck-ornith/chain.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
OUT=${OUT:-eval/results/2026-11-27-v1.3-devcheck-ornith}
F=${BENCH_ROOT:-$HOME/Code/cs2680-eval-v1.3/project}
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
mkdir -p "$OUT"
log() { echo "$(date '+%F %T') $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }

job=$(c 'squeue -h -u $USER -n ba-ornith -o %i' | head -1)
if [ -n "$job" ]; then
  log "reusing the running Ornith job $job"
else
c 'squeue -h -u $USER | grep -q .' && { log "a job is already queued; one GPU at a time: stopping"; exit 1; }
job=$(c 'cd ~/benchanalyst && sbatch --parsable -J ba-ornith --export=ALL,MODEL=/shared/courseSharedFolders/176914outer/176914/a5-models/$USER/ornith-1.5-35b-a3b-nvfp4,FLAGS_FILE=$HOME/benchanalyst/flags-qwen3.6.txt serve_job.sh') \
  || { log "sbatch failed"; exit 1; }
log "Ornith job $job submitted"
fi
node=""
for i in $(seq 120); do node=$(c "squeue -h -j $job -t R -o %N") && [ -n "$node" ] && break; sleep 15; done
[ -n "$node" ] || { log "job $job did not start"; exit 1; }
log "node $node; moving the tunnel"
pkill -f "deploy/cluster/tunnel.sh"; pkill -f "31800:gpu-g7"; sleep 2
nohup bash deploy/cluster/tunnel.sh "$node" > "$OUT/tunnel.log" 2>&1 &
source deploy/cluster_env.sh > /dev/null 2>&1
# the held-out suite's sampling (agent.py's default is greedy, which would make the 3 runs identical)
export BENCHANALYST_TEMPERATURE=0.7 BENCHANALYST_TOP_P=0.8
for i in $(seq 160); do
  [ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")" = 200 ] && break
  sleep 15
done
[ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")" = 200 ] \
  || { log "server not ready in 40 min"; exit 1; }
log "server ready"
echo "ornith-ai/Ornith-1.5-35B-A3B-NVFP4@94e431d9cc47, vLLM 0.31.0, flags-qwen3.6.txt, cluster job $job; code eval-v1.3" > "$OUT/served_model.txt"
(cd "$F" && git rev-parse HEAD && git describe --tags) > "$OUT/code_version.txt"

for rep in 1 2 3; do
  for t in scrna_dental_pulp seaad_H20.33.001_NEUN; do
    run=$OUT/${t}_r$rep
    [ -f "$run/meta.json" ] && continue
    log "dev $t r$rep"
    (cd "$F" && BENCHANALYST_SEED=$((1000 + rep)) .venv/bin/benchanalyst analyze "$D/task_$t" --out "$OLDPWD/$run") > "$run.log" 2>&1
  done
done

python3 - "$OUT" "$D" > "$OUT/gate.json" <<'PY'
import json, subprocess, sys
from pathlib import Path
out, data = Path(sys.argv[1]), Path(sys.argv[2])
rows = []
for m in sorted(out.glob("*_r*/meta.json")):
    run = m.parent
    meta = json.loads(m.read_text())
    ev = [json.loads(x) for x in (run / "trajectory.jsonl").read_text().splitlines() if x.strip()]
    retries = sum(e.get("event") == "context_retry" for e in ev)
    refusals = sum(e.get("event") == "tool" and e.get("name") == "finish" and e.get("is_error")
                   and "asks for outputs" in (e.get("result") or "") for e in ev)
    r = {"run": run.name, "finished": bool(meta.get("finished")), "reason": meta.get("reason"),
         "turns": meta.get("turns"), "wall_s": meta.get("wall_s"), "context_retries": retries,
         "output_refusals": refusals, "overflow": "context" in str(meta.get("reason", "")).lower()}
    if run.name.startswith("scrna"):
        p = subprocess.run([".venv/bin/python", "eval/score_annotation.py", "--labels",
                            str(data / "labels/dental_pulp_celltypes.csv"), "--run", str(run)],
                           capture_output=True, text=True)
        try:
            r["ari"] = json.loads(p.stdout)["ari"]
        except Exception:  # noqa: BLE001
            r["ari"] = None
    else:
        s = run / "summary.csv"
        head = s.read_text().splitlines()[0].lower().split(",") if s.exists() else []
        r["sheet_columns"] = "layer" in head and "neun_pos_per_mm2" in head
    rows.append(r)
seaad_ok = sum(bool(r.get("sheet_columns")) for r in rows if r["run"].startswith("seaad"))
go = len(rows) == 6 and not any(r["overflow"] for r in rows) and seaad_ok >= 2
print(json.dumps({"go": go, "seaad_with_sheet_columns": seaad_ok, "runs": rows}, indent=1))
PY
log "gate: $(python3 -c 'import json,sys; g=json.load(open(sys.argv[1])); print(g["go"], g["seaad_with_sheet_columns"], [(r["run"], r["finished"], r["reason"], r.get("ari"), r.get("sheet_columns")) for r in g["runs"]])' "$OUT/gate.json")"
log "done; the Ornith server (job $job) stays up for the held-out v1.3 runs"
