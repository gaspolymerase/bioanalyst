#!/bin/bash
# The v1.2 development check (eval/PLAN-2026-11-21.md): the model-choice development tasks (HSCT, planted HSCT, 5 ELISA
# plates, dental pulp scRNA, SEA-AD H20.33.001; 3 runs each) with the v1.2 code (this checkout, not the frozen eval-v1.1
# one), for Qwen3.6-35B-A3B, Ornith-1.5-35B-A3B and Qwen3.8-27B on ca5090. Waits for the Qwen3.6 main chain to end so
# the GPU is free. Development data only: no held-out set is used.
#   nohup caffeinate -ims bash eval/v12_devcheck_chain.sh OUT >> OUT/chain.log 2>&1 &
set -u
out=${1:?usage: v12_devcheck_chain.sh OUT}
here=$(cd "$(dirname "$0")/.." && pwd)
wait_for=$here/eval/results/2026-11-21-qwen3.6-ca5090/chain.log
echo "$(date '+%F %T') waiting for the Qwen3.6 main chain to end"
until grep -q "ca5090 main chain done" "$wait_for" 2>/dev/null; do sleep 120; done
mkdir -p "$out"
(cd "$here" && git rev-parse HEAD > "$out/code_version.txt")
BENCH_ROOT=$here bash "$here/eval/model_choice_chain.sh" "$out" qwen3.6-35b-a3b-nvfp4 ornith-1.5-35b-a3b-nvfp4 qwen3.8-27b-nvfp4
echo "$(date '+%F %T') v1.2 development check done"
