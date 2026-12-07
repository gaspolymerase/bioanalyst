#!/bin/bash
# The Qwen4 matrix (eval/QWEN4-MATRIX.md; exploratory): BenchAnalyst eval-v2.0, the plain sandbox and Biomni A1 on Qwen4,
# every analysis type that has Claude Code runs, then long.csv, the figure and the scorecard.
#  1. the Qwen4 server (serve_qwen4_job.sh, 23 h limit; a running ba-qwen4 job of ours is used, else one is started
#     once the queue is clear: one GPU at a time), the tunnel to 127.0.0.1:31800, a health check;
#  2. eval/qwen4_matrix.py run: public tasks, round 3's scRNA sets, HSCT flow + ELISA, SEA-AD (6 donors), in that order,
#     5 slots of which at most 4 CPU-heavy (OUT/heavy_slots overrides), nothing started after 22:00 on 2026-12-06;
#  3. collect -> eval/results/2026-12-06-qwen4-matrix/long.csv; docs/poster/make_matrix.py; docs/poster/make_scorecard.py;
#  4. the GPU job is left running (its 23 h limit ends it after midnight; released here only after 07:00 on 2026-12-07).
#   nohup caffeinate -ims bash eval/chain_qwen4_matrix.sh >> eval/results/2026-12-06-qwen4-matrix.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
log() { echo "$(date '+%F %T') $*"; }
status() { echo "$(date '+%F %T') $*" > eval/results/2026-12-06-qwen4-matrix.status; log "STATUS: $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }
OUT=eval/results/2026-12-06-qwen4-matrix
BA=$HOME/Code/cs2680-eval-v2.0/project
mkdir -p $OUT
[ "$(git -C "$BA" rev-parse HEAD)" = "$(git rev-parse 'eval-v2.0^{commit}')" ] || { status "stop: $BA is not eval-v2.0"; exit 1; }
"$BA/.venv/bin/python" -c "import igraph, leidenalg" 2>/dev/null || { status "stop: eval-v2.0 environment lacks igraph/leidenalg"; exit 1; }
[ "$(git -C "$HOME/Code/cs2680-eval/project" describe --tags)" = "eval-v1.1" ] || { status "stop: the SB checkout is not eval-v1.1"; exit 1; }
[ -x "$HOME/Code/cs2680-scratch/venv-biomni-full/bin/python" ] || { status "stop: Biomni environment missing"; exit 1; }

# 1. the server
until nc -z 127.0.0.1 11080 2>/dev/null; do log "VPN SOCKS not up; waiting"; sleep 60; done
job=""
for i in $(seq 20); do
  q=$(c 'squeue -h -u $USER -o "%i %j"' 2>/dev/null) || { log "cluster not reachable (try $i)"; sleep 30; continue; }
  job=$(echo "$q" | awk '$2 == "ba-qwen4" {print $1}' | head -1)
  [ -n "$job" ] && break
  [ -z "$q" ] && { job=$(c 'cd ~/benchanalyst && sbatch --parsable -J ba-qwen4 serve_qwen4_job.sh') || { status "stop: sbatch failed"; exit 1; }; break; }
  log "another job of ours is in the queue ($q); waiting (one GPU at a time)"; sleep 30
done
[ -n "$job" ] || { status "stop: no Qwen4 job (queue not clear after 10 min)"; exit 1; }
node=""; for i in $(seq 160); do node=$(c "squeue -h -j $job -t R -o %N") && [ -n "$node" ] && break; sleep 15; done
[ -n "$node" ] || { status "stop: job $job did not start"; exit 1; }
for p in $(pgrep -f "deploy/cluster/tunnel.sh"); do kill -9 "$p"; done; pkill -f "127.0.0.1:31800:gpu-g7"; sleep 2
nohup bash deploy/cluster/tunnel.sh "$node" > $OUT/tunnel.log 2>&1 &
tunnel=$!
source deploy/cluster_env.sh > /dev/null 2>&1
code=""; for i in $(seq 240); do
  code=$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")
  [ "$code" = 200 ] && break; sleep 15
done
[ "$code" = 200 ] || { status "stop: model server not answering after 60 min (job $job left running for a look)"; exit 1; }
curl -s -m 10 -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models" \
  | python3 -c 'import json,sys; print(" ".join(m["id"] for m in json.load(sys.stdin)["data"]))' > $OUT/served_model.txt
echo "Qwen4-35B-A3B RadixArk NVFP4 7d83fac3 (serve_qwen4_job.sh, nightly vLLM); cluster job $job on $node; tunnel pid $tunnel ($(date '+%F %T'))" > $OUT/job.txt
status "Qwen4 job $job on $node answering; the queue starts"

# 2. the runs
nice -n 5 .venv/bin/python eval/qwen4_matrix.py run >> $OUT/runs.log 2>&1
log "queue ended: $(tail -1 $OUT/runs.log)"

# 3. long.csv, the figure, the scorecard
nice -n 5 .venv/bin/python eval/qwen4_matrix.py collect > $OUT/collect.txt 2>&1
.venv/bin/python docs/poster/make_matrix.py > $OUT/make_matrix.txt 2>&1 || log "make_matrix failed (see $OUT/make_matrix.txt)"
.venv/bin/python docs/poster/make_scorecard.py > $OUT/make_scorecard.txt 2>&1 || log "make_scorecard failed (see $OUT/make_scorecard.txt)"
.venv/bin/python eval/qwen4_matrix.py status > $OUT/final_status.txt 2>&1

# 4. the GPU job
if [ "$(date +%Y%m%d%H%M)" -ge 202612070700 ]; then
  c "scancel $job"; for p in $(pgrep -f "deploy/cluster/tunnel.sh"); do kill -9 "$p"; done
  status "done ($OUT/long.csv, docs/poster/fig_matrix.svg); GPU job $job released"
else
  status "done ($OUT/long.csv, docs/poster/fig_matrix.svg); GPU job $job and the tunnel left running (23 h limit)"
fi
