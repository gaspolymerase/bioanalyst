#!/bin/bash
# Protect the Qwen4 matrix's runs from a full disk (eval/QWEN4-MATRIX-NOTES.md, check-in 5). Local Time Machine
# snapshots keep everything written and deleted on the laptop for a day, so free space falls even when the runs clean
# up after themselves. Every 2 minutes, read APFS's free space. Below 12 GB, allow at most 2 CPU-heavy runs (the
# scRNA and SEA-AD runs churn the most data); below 8 GB, start no new heavy run. Runs in progress are never touched.
# Restore the cap that was set before once 15 GB is free again. Snapshots are never deleted here (that is the user's
# decision). Exit when the chain's PID is gone.
# The optional second argument names the cap file in the results folder (default heavy_slots; the second driver's is
# heavy_slots2).
#   nohup bash eval/disk_guard.sh <chain pid> [cap file] >> eval/results/2026-12-06-qwen4-matrix/disk_guard.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
chain=$1
R=eval/results/2026-12-06-qwen4-matrix
F=$R/${2:-heavy_slots}
normal=$(cat "$F" 2>/dev/null || echo 4)
state=normal
while kill -0 "$chain" 2>/dev/null; do
  # whole GB from e.g. "34.5 GB" or "148.0 MB" (2026-12-06 11:28: the unit was ignored, so 148 MB read as 148 GB
  # and the guard never acted while the disk filled)
  gb=$(diskutil info / | awk -F: '/Container Free Space/ {print $2}' \
       | awk '{v = $1; u = $2; if (u == "TB") v *= 1000; else if (u == "MB") v /= 1000; else if (u == "KB" || u == "B") v = 0; print int(v)}')
  if [ -n "$gb" ]; then
    want=$state
    if [ "$gb" -lt 8 ]; then want=stop; elif [ "$gb" -lt 12 ]; then want=low; elif [ "$gb" -ge 15 ]; then want=normal; fi
    if [ "$want" != "$state" ]; then
      [ "$state" = normal ] && normal=$(cat "$F" 2>/dev/null || echo "$normal")
      case $want in stop) cap=0 ;; low) cap=2 ;; normal) cap=$normal ;; esac
      echo "$cap" > "$F"
      echo "$(date '+%F %T') DISK: ${gb} GB free; heavy_slots -> $cap ($want)" | tee -a $R/runs.log
      state=$want
    fi
  fi
  sleep 120
done
echo "$(date '+%F %T') chain $chain ended; disk guard stops"
