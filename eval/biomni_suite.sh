#!/bin/bash
# Biomni (A1, biomni 0.0.8) on the same local model, HSCT and the planted copy, 3 runs each.
# Run under deploy/run_guarded.sh.   bash deploy/run_guarded.sh -- bash eval/biomni_suite.sh OUT_DIR
set -u
# the time cap counts time frozen by run_guarded.sh while A4 runs, so it is generous (6 h)
out=${1:?usage: biomni_suite.sh OUT_DIR}
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
cd "$(dirname "$0")/.."
mkdir -p "$out"
# TASKS / REPS select a subset, e.g. TASKS=hsct REPS=1 to rerun one run lost to an infrastructure failure
for task in ${TASKS:-hsct planted}; do
  src=$D/task_hsct; [ $task = planted ] && src=$D/task_planted
  for rep in ${REPS:-1 2 3}; do
    run=$out/biomni_${task}_r$rep
    echo "$(date +%T) $run"
    perl -e 'alarm shift; exec @ARGV' 21600 .venv-biomni/bin/python baselines/run_biomni.py --task "$src" --out "$run" --model "$BENCHANALYST_MODEL" \
      --base-url "$BENCHANALYST_BASE_URL" --timeout 600 > "$run.log" 2>&1
    tail -1 "$run.log" | cut -c1-300
    .venv/bin/python baselines/score.py --labels "$D/labels/hsct_labels.csv" --run "$run" > "$run/score.json" 2>/dev/null
    .venv/bin/python -c "import json; s=json.load(open('$run/score.json')); print(json.dumps({'run':'$(basename $run)','gating_f1':s.get('mean_gating_f1'),'summary_mae_pp':s.get('summary_mae_pp')}))" \
      2>/dev/null | tee -a "$out/results.jsonl" || echo "{\"run\": \"$(basename $run)\", \"scored\": false}" | tee -a "$out/results.jsonl"
  done
done
echo "$(date +%T) biomni suite done"
