#!/bin/bash
# SEA-AD NeuN density per layer (eval/make_seaad_task.py): BenchAnalyst x3 and the same model in a
# plain Python sandbox x3 per donor, then pooled scoring with eval/score_seaad.py.
#   bash deploy/run_guarded.sh -- bash eval/seaad_suite.sh OUT_DIR DONOR...      (e.g. H20.33.002 ...)
set -u
out=${1:?usage: seaad_suite.sh OUT_DIR DONOR...}; shift
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
cd "$(dirname "$0")/.."
mkdir -p "$out"
export BENCHANALYST_TEMPERATURE=0.7 BENCHANALYST_TOP_P=0.8
for sys in agent sandbox; do
  for rep in 1 2 3; do
    pairs=()
    for donor in "$@"; do
      run=$out/${sys}_${donor}_r$rep
      echo "$(date +%T) $run"
      if [ $sys = agent ]; then
        BENCHANALYST_SEED=$((1000 + rep)) .venv/bin/benchanalyst analyze "$D/task_seaad_${donor}_NEUN" --out "$run" > "$run.log" 2>&1
      else
        .venv/bin/python baselines/ada_agent.py --task "$D/task_seaad_${donor}_NEUN" --out "$run" --base-url "$BENCHANALYST_BASE_URL" \
          --model "$BENCHANALYST_MODEL" --temperature 0.7 --top-p 0.8 --seed $((1000 + rep)) > "$run.log" 2>&1
      fi
      pairs+=(--pair "$D/labels/seaad_${donor}_NEUN.csv" "$run")
    done
    .venv/bin/python eval/score_seaad.py "${pairs[@]}" | tee -a "$out/results_${sys}_r$rep.jsonl" | tail -1
  done
done
echo "$(date +%T) seaad suite done"
