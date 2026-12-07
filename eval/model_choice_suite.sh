#!/bin/bash
# The model choice on ca5090 (eval/MODELCHOICE.md): BenchAnalyst only, development tasks only, 3 runs each, against
# whichever candidate deploy/ca5090/serve.sh is serving. Runs the frozen eval-v1.1 checkout's own scripts unchanged.
#   bash eval/model_choice_suite.sh OUT          # OUT/<model>/{flow,scrna,seaad}
set -u
out=${1:?usage: model_choice_suite.sh OUT}
here=$(cd "$(dirname "$0")/.." && pwd)
F=${BENCH_ROOT:-$HOME/Code/cs2680-eval/project}
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
source "$here/deploy/ca5090_env.sh" ""   # "": not the suite's own $1
[ -n "$BENCHANALYST_MODEL" ] || { echo "no model served on ca5090"; exit 1; }
o=$(mkdir -p "$out/$BENCHANALYST_MODEL" && cd "$out/$BENCHANALYST_MODEL" && pwd)
cd "$F"
export BENCHANALYST_TEMPERATURE=0.7 BENCHANALYST_TOP_P=0.8
echo "$(date '+%F %T') model $BENCHANALYST_MODEL"
# 1-3: HSCT x3, planted HSCT x3, ELISA 5 plates (the frozen suite as is)
bash eval/ca5090_suite.sh "$o/flow" > "$o/flow.log" 2>&1
echo "$(date '+%F %T') flow/ELISA done"
# 4: scRNA development set, as eval/scrna_suite.sh runs and scores an agent run
mkdir -p "$o/scrna"
for rep in 1 2 3; do
  run=$o/scrna/agent_dental_pulp_r$rep
  BENCHANALYST_SEED=$((1000 + rep)) .venv/bin/benchanalyst analyze "$D/task_scrna_dental_pulp" --out "$run" > "$run.log" 2>&1
  .venv/bin/python eval/score_annotation.py --labels "$D/labels/dental_pulp_celltypes.csv" --run "$run" \
    | .venv/bin/python -c "import json,sys,os; r=json.load(sys.stdin); p='$run/meta.json'; m=json.load(open(p)) if os.path.exists(p) else {}
r.update(system='agent', task='dental_pulp', rep=$rep, finished=m.get('finished'), turns=m.get('turns'), wall_s=m.get('wall_s')); print(json.dumps(r))" \
    >> "$o/scrna/results.jsonl"
done
echo "$(date '+%F %T') scRNA done"
# 5: SEA-AD development donor, as eval/seaad_suite.sh runs and scores an agent run
mkdir -p "$o/seaad"
for rep in 1 2 3; do
  run=$o/seaad/agent_H20.33.001_r$rep
  BENCHANALYST_SEED=$((1000 + rep)) .venv/bin/benchanalyst analyze "$D/task_seaad_H20.33.001_NEUN" --out "$run" > "$run.log" 2>&1
  .venv/bin/python eval/score_seaad.py --pair "$D/labels/seaad_H20.33.001_NEUN.csv" "$run" >> "$o/seaad/results.jsonl"
done
echo "$(date '+%F %T') SEA-AD done; model choice suite done for $BENCHANALYST_MODEL"
