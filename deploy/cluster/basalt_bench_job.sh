#!/bin/bash
#SBATCH -p gpu-g7-reserved
#SBATCH --gres=gpu:rtxpro4500:1
#SBATCH -c 8
#SBATCH --mem=28G
#SBATCH -t 1:30:00
#SBATCH -J ba-basalt
#SBATCH -o /shared/home/%u/benchanalyst/runs/basalt-%j.out
# Engine comparison for Qwen3.8-27B on one RTX PRO 4500 (one GPU job, the course's one-GPU rule):
#   A. vLLM 0.31.0 (the course's serve.sh) with nvidia/Qwen3.8-27B-NVFP4-QAD and flags-qwen3.8.txt: bench_server.py
#   B. Basalt v0.5.7 (a copy in ~/benchanalyst/basalt whose binaries are patched to a bundled glibc 2.39, since the
#      nodes have 2.34; A5's copy is untouched) with its Qwen3.8-27B QUASAR NVFP4 pack: bench_server.py, then the server
#      stays up on port 30000 for HOLD_MIN minutes so a BenchAnalyst task can be run through the tunnel.
#   sbatch ~/benchanalyst/basalt_bench_job.sh
set -u
A5=/shared/courseSharedFolders/176914outer/176914/a5
W=~/benchanalyst; out=$W/runs/basalt-$SLURM_JOB_ID; mkdir -p "$out"
HOLD_MIN=${HOLD_MIN:-45}
PHASES=${PHASES:-AB}   # A = vLLM, B = Basalt
echo "$(date +%T) node $(hostname)" | tee "$out/status"
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader | tee -a "$out/status"
wait_up() {  # wait_up PID LOG: until /v1/models answers on 30000 (25 min max)
  local t0=$(date +%s)
  until curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $(cat ~/a4/serve.key)" \
      http://127.0.0.1:30000/v1/models | grep -q 200; do
    kill -0 "$1" 2>/dev/null || { echo "$(date +%T) server exited" | tee -a "$out/status"; tail -30 "$2"; return 1; }
    [ $(( $(date +%s) - t0 )) -gt 1500 ] && { echo "not ready in 25 min" | tee -a "$out/status"; return 1; }
    sleep 5
  done
  echo "$(date +%T) ready after $(( $(date +%s) - t0 )) s" | tee -a "$out/status"
}
bench() { BENCH_URL=http://127.0.0.1:30000 BENCH_KEY_FILE=~/a4/serve.key BENCH_LABEL=$1 python3 $W/bench_server.py \
  | tee -a "$out/bench.jsonl"; }

port_free() {  # until nothing listens on 30000 (2 min max)
  for i in $(seq 60); do (exec 3<>/dev/tcp/127.0.0.1/30000) 2>/dev/null || return 0; sleep 2; done
  echo "$(date +%T) port 30000 still in use" | tee -a "$out/status"; return 1
}
port_free || exit 1
# ---- A. vLLM
if [[ $PHASES == *A* ]]; then
echo "$(date +%T) A: vLLM" | tee -a "$out/status"
bash "$A5/bin/setup.sh" --vllm > "$out/setup.log" 2>&1 || { echo "setup.sh failed" | tee -a "$out/status"; exit 1; }
export SERVE_KEY=$(cat ~/a4/serve.key) ENGINE=vllm VLLM_SRC=/nonexistent-stock-vllm
export MODEL=/shared/courseSharedFolders/176914outer/176914/a5-models/$USER/qwen3.8-27b-nvfp4-qad
export FLAGS_FILE=$W/flags-qwen3.8.txt
bash "$A5/bin/serve.sh" > "$out/vllm.log" 2>&1 &
VP=$!
wait_up $VP "$out/vllm.log" && bench vllm-qad
kill $VP; wait $VP 2>/dev/null
pkill -u "$USER" -f 'vllm.entrypoints|vllm serve|VLLM::EngineCore|nix-portable'   # serve.sh's server outlives kill
bash "$A5/bin/cleanup.sh" > "$out/cleanup.log" 2>&1
port_free || exit 1
fi

# ---- B. Basalt: 8 slots (throughput; 131,072 / 8 = 16,384 tokens per request), then 1 slot (131,072 per request, what
# BenchAnalyst needs: its prompts reach ~82k) for the bench and the hold. Basalt answers HTTP at once and loads lazily,
# so wait for /health to say service basalt, loaded.
[[ $PHASES == *B* ]] || exit 0
B=$W/basalt/basalt-v0.5.7-linux-x64
M=$HOME/a5/basalt/models/Qwen3.8-27B-QUASAR-NVFP4.basalt
loaded() {
  local t0=$(date +%s)
  # a first request starts the lazy load
  curl -s -m 5 -o /dev/null -H "Authorization: Bearer $(cat ~/a4/serve.key)" http://127.0.0.1:30000/v1/models
  until curl -s -m 5 http://127.0.0.1:30000/health | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("service")=="basalt" and d.get("loaded") else 1)' 2>/dev/null; do
    kill -0 "$1" 2>/dev/null || { echo "$(date +%T) Basalt exited while loading" | tee -a "$out/status"; return 1; }
    [ $(( $(date +%s) - t0 )) -gt 900 ] && { echo "$(date +%T) Basalt not loaded in 15 min" | tee -a "$out/status"; return 1; }
    sleep 5
  done
  echo "$(date +%T) Basalt loaded after $(( $(date +%s) - t0 )) s" | tee -a "$out/status"
}
for slots in 8 1; do
  echo "$(date +%T) B: Basalt, $slots slot(s)" | tee -a "$out/status"
  cat > "$out/basalt_cfg_$slots.json" <<CFG
{"version": 2, "models": [{"model": "$M", "gpu": "0", "max-context": 131072, "kv": "nvfp4", "parallel": $slots}],
 "server": {"host": "0.0.0.0", "port": 30000}}
CFG
  (cd $B && exec ./bin/basalt serve --config "$out/basalt_cfg_$slots.json" --api-key-file ~/a4/serve.key) \
    > "$out/basalt_$slots.log" 2>&1 &
  BP=$!
  if wait_up $BP "$out/basalt_$slots.log" && loaded $BP; then
    bench basalt-quasar-$slots
    if [ $slots = 1 ]; then
      echo "$(date +%T) holding Basalt (1 slot) on :30000 for $HOLD_MIN min" | tee -a "$out/status"
      sleep $(( HOLD_MIN * 60 ))
    fi
  fi
  kill $BP 2>/dev/null; wait $BP 2>/dev/null
  pkill -u "$USER" -f "$B/bin/basalt" 2>/dev/null
  port_free || exit 1
done
echo "$(date +%T) done" | tee -a "$out/status"
