#!/bin/bash
# Run a BenchAnalyst command on the laptop against a model served by Ollama on ca5090's GPU,
# without getting in Assignment 4's way.
#
#   bash deploy/run_guarded.sh -- .venv/bin/python eval/run_flowcap.py --system agent ...
#
# What it does:
#   1. refuses to start while A4 is active (deploy/a4_guard.sh) or ca5090's GPU lacks room
#      for the model (BENCH_MIN_FREE_GPU_MB, default 26000): with no room, Ollama would run the
#      model on the CPU and load the box A4 uses;
#   2. creates the Ollama model $BENCH_MODEL (num_ctx $BENCH_CTX, no presence penalty) from
#      $BENCH_BASE_MODEL if missing, loads it, and refuses unless it sits 100% on the GPU;
#   3. tunnels laptop 127.0.0.1:31800 -> ca5090 127.0.0.1:11434 (never port 30000, A4's);
#   4. runs the command in its own process group with BENCHANALYST_BASE_URL/MODEL set;
#   5. every BENCH_CHECK_S seconds (default 20) re-runs the guard: when A4 becomes active it
#      freezes the command (SIGSTOP) and unloads the model from the GPU, and resumes only after
#      A4 has been idle for two checks in a row;
#   6. on exit (or ctrl-c) unloads the model and closes the tunnel.
# All BenchAnalyst computation stays on the laptop; ca5090 only runs the model on its GPU.
set -u
here=$(cd "$(dirname "$0")" && pwd)
box=${BENCH_BOX:-ca5090}
port=${BENCH_PORT:-31800}
base_model=${BENCH_BASE_MODEL:-qwen3.5:35b-a3b}
model=${BENCH_MODEL:-benchanalyst-qwen-64k}
ctx=${BENCH_CTX:-65536}
min_free=${BENCH_MIN_FREE_GPU_MB:-26000}
check_s=${BENCH_CHECK_S:-20}
log=${BENCH_LOG:-$here/guard.log}
[ "${1:-}" = "--" ] && shift
[ $# -gt 0 ] || { echo "usage: run_guarded.sh -- COMMAND..."; exit 2; }
if [ "$port" = 30000 ]; then echo "port 30000 belongs to A4; pick another BENCH_PORT"; exit 2; fi

say() { echo "$(date +%T) $*" | tee -a "$log"; }
gpu_free() { ssh -o ConnectTimeout=10 "$box" "nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits" | head -1 | tr -d ' '; }
unload() { ssh -o ConnectTimeout=10 "$box" "curl -s -m 20 localhost:11434/api/generate -d '{\"model\":\"$model\",\"keep_alive\":0}' >/dev/null" 2>/dev/null; }

bash "$here/a4_guard.sh" "$box" | tee -a "$log" || { say "not starting: A4 is active"; exit 3; }
free=$(gpu_free)
if [ -z "$free" ] || [ "$free" -lt "$min_free" ]; then
  say "not starting: $box GPU has ${free:-?} MB free, need $min_free (the model would spill onto the CPU)"
  exit 4
fi

ssh -o ConnectTimeout=10 "$box" "ollama list | awk '{print \$1}' | grep -qx '$model:latest' || {
  printf 'FROM $base_model\nPARAMETER num_ctx $ctx\nPARAMETER presence_penalty 0\n' > /tmp/benchanalyst.Modelfile &&
  ollama create '$model' -f /tmp/benchanalyst.Modelfile; }" >>"$log" 2>&1 || { say "could not create $model"; exit 5; }

# load the model once and make sure all of it is on the GPU: a partial CPU offload would load the
# CPU that A4's agent side uses
ssh -o ConnectTimeout=10 "$box" "curl -s -m 600 localhost:11434/api/generate -d '{\"model\":\"$model\",\"prompt\":\"hi\",\"stream\":false,\"keep_alive\":\"30m\",\"options\":{\"num_predict\":1}}' >/dev/null"
placement=$(ssh -o ConnectTimeout=10 "$box" "ollama ps | awk 'NR>1 && \$1 ~ /^$model/'")
say "loaded: $placement"
if ! echo "$placement" | grep -q "100% GPU"; then
  say "not starting: $model is not fully on the GPU (would use ca5090's CPU)"; unload; exit 7
fi

ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 127.0.0.1:$port:127.0.0.1:11434 "$box" &
tunnel=$!
sleep 2
kill -0 $tunnel 2>/dev/null || { say "tunnel failed (is 127.0.0.1:$port in use?)"; exit 6; }

export BENCHANALYST_BASE_URL=http://127.0.0.1:$port/v1 BENCHANALYST_MODEL=$model BENCHANALYST_CONTEXT_TOKENS=$ctx
set -m                       # the command gets its own process group, so SIGSTOP reaches all of it
"$@" &
job=$!
set +m
cleanup() { kill -CONT -$job 2>/dev/null; kill -TERM -$job 2>/dev/null; unload; kill $tunnel 2>/dev/null; say "cleaned up"; }
trap 'cleanup; exit 130' INT TERM
say "started pid $job: $*"

paused=0 idle_checks=0
while kill -0 $job 2>/dev/null; do
  sleep "$check_s"
  kill -0 $job 2>/dev/null || break
  if bash "$here/a4_guard.sh" "$box" >/dev/null 2>&1; then
    idle_checks=$((idle_checks + 1))
    if [ $paused = 1 ] && [ $idle_checks -ge 2 ]; then
      # before resuming: the tunnel may have died while paused (e.g. the laptop lost its network),
      # and the model was unloaded, so reload it and check it is still entirely on the GPU
      if ! kill -0 $tunnel 2>/dev/null; then
        ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 127.0.0.1:$port:127.0.0.1:11434 "$box" &
        tunnel=$!
        sleep 2
        kill -0 $tunnel 2>/dev/null || { say "tunnel could not be reopened; staying paused"; idle_checks=0; continue; }
        say "tunnel reopened"
      fi
      free=$(gpu_free)
      ssh -o ConnectTimeout=10 "$box" "curl -s -m 600 localhost:11434/api/generate -d '{\"model\":\"$model\",\"prompt\":\"hi\",\"stream\":false,\"keep_alive\":\"30m\",\"options\":{\"num_predict\":1}}' >/dev/null"
      placement=$(ssh -o ConnectTimeout=10 "$box" "ollama ps | awk 'NR>1 && \$1 ~ /^$model/'")
      if ! echo "$placement" | grep -q "100% GPU"; then
        unload; say "model not fully on the GPU after reload (free before: ${free:-?} MB); staying paused"
        idle_checks=0; continue
      fi
      kill -CONT -$job && paused=0 && say "A4 idle again: resumed"
    fi
  else
    idle_checks=0
    if [ $paused = 0 ]; then
      kill -STOP -$job && paused=1
      unload
      say "A4 active: paused the run and unloaded the model ($(bash "$here/a4_guard.sh" "$box" | tail -n +2 | tr '\n' ';'))"
    fi
  fi
done
wait $job; rc=$?
unload; kill $tunnel 2>/dev/null
say "finished with exit $rc"
exit $rc
