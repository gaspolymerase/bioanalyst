#!/bin/bash
# Before ca5090 shuts down (10:00 ET 2026-11-22): at STOP_AT stop everything that needs its GPU (the Qwen3.6 chain, the v1.2
# development check and any analysis they are running), log what was cut as an infrastructure stop, stop the model
# server, and take a last backup of ~/benchanalyst-serve (weights excluded: public, pinned revisions; the link to
# ca5090 runs at ~130 KB/s). The Claude Code baseline runs on this laptop only and is left running.
#   nohup bash eval/stop_before_ca5090_shutdown.sh >> eval/results/ca5090-shutdown.log 2>&1 &
set -u
here=$(cd "$(dirname "$0")/.." && pwd)
stop_at=${STOP_AT:-"2026-11-22 09:30"}
B=${BACKUP:-$HOME/Code/cs2680-scratch/ca5090-backup-2026-11-21}
t=$(date -j -f "%Y-%m-%d %H:%M" "$stop_at" +%s)
echo "$(date '+%F %T') will stop the ca5090 work at $stop_at ET"
while [ "$(date +%s)" -lt "$t" ]; do sleep 60; done
echo "$(date '+%F %T') stopping"
for f in "$here"/eval/results/2026-11-21-qwen3.6-ca5090/chain.log "$here"/eval/results/2026-11-22-v1.2-devcheck/chain.log; do
  [ -f "$f" ] && echo "$(date '+%F %T') stopped for the ca5090 shutdown (runs in progress are infrastructure stops)" >> "$f"
done
pkill -f "eval/v12_devcheck_chain.sh"; pkill -f "eval/model_choice_chain.sh"; pkill -f "eval/model_choice_suite.sh"
pkill -f "eval/ca5090_main_chain.sh"; pkill -f "eval/ca5090_suite.sh"
for s in ada_agent.py run_biomni.py "eval/kb/run_chat.py" "benchanalyst analyze"; do
  pgrep -fl "$s" | grep -v claude_code | awk '{print $1}' | xargs -r kill
done
sleep 5
echo "still running (should be only the Claude Code baseline):"; pgrep -fl "benchanalyst|ada_agent|run_biomni|run_chat|claude_code_suite" | cut -c1-120
mkdir -p "$B"
ssh -o ConnectTimeout=20 -o BatchMode=yes ca5090 'docker logs benchanalyst-vllm 2>&1 | tail -400' > "$B/vllm_last_server.log" 2>&1
ssh -o ConnectTimeout=20 -o BatchMode=yes ca5090 'bash benchanalyst-serve/serve.sh stop; nvidia-smi --query-gpu=memory.used --format=csv,noheader'
rsync -a --exclude models ca5090:benchanalyst-serve/ "$B/benchanalyst-serve/" && echo "backup refreshed in $B"
echo "$(date '+%F %T') ca5090 work stopped; resume elsewhere with deploy/ca5090/serve.sh on any GPU box (weights: fetch_models.sh)"
