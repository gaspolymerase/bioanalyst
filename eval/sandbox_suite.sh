#!/bin/bash
# The claim's key comparison: the same local model in a plain Python sandbox (baselines/ada_agent.py,
# as in the Oct 28 baselines), same tasks, same sampling. Run under deploy/run_guarded.sh.
#   bash deploy/run_guarded.sh -- bash eval/sandbox_suite.sh OUT_DIR
set -u
out=${1:?usage: sandbox_suite.sh OUT_DIR}
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
cd "$(dirname "$0")/.."
mkdir -p "$out"
for task in hsct planted; do
  src=$D/task_hsct; [ $task = planted ] && src=$D/task_planted
  for rep in 1 2 3; do
    run=$out/sandbox_${task}_r$rep
    echo "$(date +%T) $run"
    .venv/bin/python baselines/ada_agent.py --task "$src" --out "$run" --base-url "$BENCHANALYST_BASE_URL" \
      --model "$BENCHANALYST_MODEL" --temperature 0.7 --top-p 0.8 --seed $((1000 + rep)) > "$run.log" 2>&1
    tail -1 "$run.log"
    .venv/bin/python baselines/score.py --labels "$D/labels/hsct_labels.csv" --run "$run" > "$run/score.json" 2>/dev/null
    .venv/bin/python -c "import json,sys; s=json.load(open('$run/score.json')); print(json.dumps({'run':'$(basename $run)','gating_f1':s.get('mean_gating_f1'),'summary_mae_pp':s.get('summary_mae_pp')}))" \
      2>/dev/null | tee -a "$out/results.jsonl" || echo "{\"run\": \"$(basename $run)\", \"scored\": false}" | tee -a "$out/results.jsonl"
  done
done
echo "$(date +%T) sandbox suite done"
