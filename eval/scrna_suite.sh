#!/bin/bash
# scRNA annotation (CELLxGENE tasks from eval/make_cellxgene_task.py): BenchAnalyst x3 and the same model
# in a plain Python sandbox x3 per task, scored with eval/score_annotation.py.
# Run under deploy/run_guarded.sh.   bash deploy/run_guarded.sh -- bash eval/scrna_suite.sh OUT_DIR NAME...
set -u
out=${1:?usage: scrna_suite.sh OUT_DIR NAME...}; shift
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
cd "$(dirname "$0")/.."
mkdir -p "$out"
export BENCHANALYST_TEMPERATURE=0.7 BENCHANALYST_TOP_P=0.8
for name in "$@"; do
  for rep in 1 2 3; do
    for sys in agent sandbox; do
      run=$out/${sys}_${name}_r$rep
      echo "$(date +%T) $run"
      if [ $sys = agent ]; then
        BENCHANALYST_SEED=$((1000 + rep)) .venv/bin/benchanalyst analyze "$D/task_scrna_$name" --out "$run" > "$run.log" 2>&1
      else
        .venv/bin/python baselines/ada_agent.py --task "$D/task_scrna_$name" --out "$run" --base-url "$BENCHANALYST_BASE_URL" \
          --model "$BENCHANALYST_MODEL" --temperature 0.7 --top-p 0.8 --seed $((1000 + rep)) > "$run.log" 2>&1
      fi
      .venv/bin/python eval/score_annotation.py --labels "$D/labels/${name}_celltypes.csv" --run "$run" \
        | .venv/bin/python -c "import json,sys,os; r=json.load(sys.stdin); p='$run/meta.json'; m=json.load(open(p)) if os.path.exists(p) else {}
r.update(system='$sys', task='$name', rep=$rep, finished=m.get('finished'), turns=m.get('turns'), wall_s=m.get('wall_s')); print(json.dumps(r))" \
        | tee -a "$out/results.jsonl"
    done
  done
done
echo "$(date +%T) scrna suite done"
