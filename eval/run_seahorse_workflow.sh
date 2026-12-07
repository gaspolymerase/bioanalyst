#!/bin/bash
# Launch eval/seahorse_workflow.py: wait for the Qwen4 server job (ba-qwen4) to run, open the tunnel to its node, wait
# for the endpoint, run the three arms, score, then release the GPU (one GPU at a time) and close the tunnel.
#   nohup bash eval/run_seahorse_workflow.sh >> eval/results/2026-12-06-seahorse-workflow/launcher.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
OUT=eval/results/2026-12-06-seahorse-workflow; mkdir -p $OUT
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }
node=""
for i in $(seq 1 180); do
  node=$(c "squeue -h -u \$USER -t R -o '%j %N'" 2>/dev/null | awk '$1 == "ba-qwen4" {print $2}' | head -1)
  [ -n "$node" ] && break; sleep 30
done
[ -z "$node" ] && { echo "$(date '+%F %T') no running ba-qwen4 job after 90 min"; exit 1; }
echo "$(date '+%F %T') server job on $node"
source deploy/cluster_env.sh > /dev/null 2>&1
for p in $(pgrep -f "deploy/cluster/tunnel.sh"); do kill "$p"; done
nohup bash deploy/cluster/tunnel.sh "$node" >> $OUT/tunnel.log 2>&1 &
up() { .venv/bin/python - <<'PY'
import os, sys, urllib.request
r = urllib.request.Request(os.environ["BENCHANALYST_BASE_URL"].rstrip("/") + "/models",
                           headers={"Authorization": "Bearer " + os.environ.get("BENCHANALYST_API_KEY", "")})
try:
    sys.exit(0 if urllib.request.urlopen(r, timeout=10).status == 200 else 1)
except Exception:
    sys.exit(1)
PY
}
for i in $(seq 1 120); do up && break; sleep 30; [ $((i % 10)) = 0 ] && { for p in $(pgrep -f "deploy/cluster/tunnel.sh"); do kill "$p"; done; nohup bash deploy/cluster/tunnel.sh "$node" >> $OUT/tunnel.log 2>&1 & }; done
up || { echo "$(date '+%F %T') endpoint never answered"; exit 1; }
echo "$(date '+%F %T') endpoint up; running"
nice -n 5 .venv/bin/python eval/seahorse_workflow.py run >> $OUT/run.txt 2>&1
echo "$(date '+%F %T') runs ended"
jobs=$(c 'squeue -h -u $USER -o "%i %j"' 2>/dev/null | awk '$2 == "ba-qwen4" {print $1}' | tr "\n" " ")
[ -n "$jobs" ] && c "scancel $jobs"
for p in $(pgrep -f "deploy/cluster/tunnel.sh"); do kill "$p"; done
echo "$(date '+%F %T') done; GPU job(s) ${jobs:-none} released"
