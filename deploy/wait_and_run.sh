#!/bin/bash
# Wait until ca5090 is free (A4 idle and the GPU has room), then run a command under
# run_guarded.sh. Checks every BENCH_WAIT_S seconds (default 600); needs two passing checks in a
# row; gives up after BENCH_WAIT_MAX_H hours (default 72).
#   bash deploy/wait_and_run.sh -- COMMAND...
set -u
here=$(cd "$(dirname "$0")" && pwd)
box=${BENCH_BOX:-ca5090}
every=${BENCH_WAIT_S:-600}
max_h=${BENCH_WAIT_MAX_H:-72}
min_free=${BENCH_MIN_FREE_GPU_MB:-26000}
log=${BENCH_LOG:-$here/guard.log}
[ "${1:-}" = "--" ] && shift
start=$(date +%s) ok=0
while true; do
  free=$(ssh -o ConnectTimeout=10 "$box" "nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits" 2>/dev/null | head -1 | tr -d ' ')
  if bash "$here/a4_guard.sh" "$box" >/dev/null 2>&1 && [ -n "$free" ] && [ "$free" -ge "$min_free" ]; then
    ok=$((ok + 1))
  else
    ok=0
  fi
  echo "$(date '+%F %T') waiting: gpu_free=${free:-?}MB guard_ok_checks=$ok" >> "$log"
  [ $ok -ge 2 ] && break
  if [ $(( $(date +%s) - start )) -gt $(( max_h * 3600 )) ]; then
    echo "$(date '+%F %T') gave up after $max_h h" | tee -a "$log"; exit 9
  fi
  sleep "$every"
done
echo "$(date '+%F %T') ca5090 free: starting" | tee -a "$log"
exec bash "$here/run_guarded.sh" -- "$@"
