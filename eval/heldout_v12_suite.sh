#!/bin/bash
# The v1.2 held-out measurement (eval/HELDOUT-v1.2.md): 4 new CELLxGENE scRNA tasks and 6 new SEA-AD NeuN donors that
# no system and no developer has looked at. BenchAnalyst x3 and the same model in the plain Python sandbox x3 per task,
# from the checkout BENCH_ROOT (the tagged version being measured, with its own .venv), as eval/scrna_suite.sh and
# eval/seaad_suite.sh do; scored with this checkout's eval/score_annotation.py and eval/score_seaad.py (unchanged
# since eval-v1.1, so scored the same way). Measured once per (version, model): a run that fails for an infrastructure
# reason is moved aside and re-run (the suite skips runs that have meta.json); nothing is re-run to get a better number.
# Needs the model endpoint in the environment (BENCHANALYST_BASE_URL, BENCHANALYST_MODEL, BENCHANALYST_API_KEY), e.g.
#   source deploy/cluster_env.sh   (or deploy/ca5090_env.sh)
#   BENCH_ROOT=~/Code/cs2680-eval-v1.2/project nohup caffeinate -ims bash eval/heldout_v12_suite.sh OUT [scrna] [seaad] \
#       >> OUT/suite.log 2>&1 &
set -u
out=${1:?usage: BENCH_ROOT=CHECKOUT heldout_v12_suite.sh OUT [scrna] [seaad]}; shift
F=${BENCH_ROOT:?set BENCH_ROOT to the checkout being measured (eval-v1.2 or later)}
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
here=$(cd "$(dirname "$0")/.." && pwd)
: "${BENCHANALYST_BASE_URL:?no model endpoint (source deploy/ca5090_env.sh)}" "${BENCHANALYST_MODEL:?no model name}"
SCRNA=${SCRNA:-"bal_lung retina_fovea liver gut_epithelium"}   # v1.3 set: SCRNA=... DONORS=... (HELDOUT-v1.3.md)
# SYSTEMS: which arms (default both). The eval-v1.1 reference arm runs only "agent": the plain sandbox is the same model
# and code under both versions, so it is measured once, with the v1.2 run.
SYSTEMS=${SYSTEMS:-agent sandbox}
DONORS=${DONORS:-"H20.33.031 H21.33.022 H21.33.009 H20.33.028 H21.33.041 H20.33.015"}
out=$(mkdir -p "$out" && cd "$out" && pwd)
F=$(cd "$F" && pwd)
PY=$F/.venv/bin/python
(cd "$F" && git rev-parse HEAD && git describe --tags --always) > "$out/code_version.txt"
echo "$BENCHANALYST_MODEL" > "$out/model.txt"
export BENCHANALYST_TEMPERATURE=0.7 BENCHANALYST_TOP_P=0.8
. "$here/eval/conn_guard.sh"
cd "$F"
one() {   # system, task dir, run dir, rep: up to 3 attempts when the run dies on the connection (infrastructure)
  local a
  for a in 1 2 3; do
    one_attempt "$@"
    conn_failed "$3" || return 0
    set_aside "$3" "$out"
  done
}
one_attempt() {
  local sys=$1 task=$2 run=$3 rep=$4
  [ -f "$run/meta.json" ] && return 0
  wait_endpoint
  echo "$(date '+%F %T') $run"
  if [ "$sys" = agent ]; then
    BENCHANALYST_SEED=$((1000 + rep)) .venv/bin/benchanalyst analyze "$task" --out "$run" > "$run.log" 2>&1
  else
    # SANDBOX_CAP_S (confirmatory study): the same wall-clock limit as BenchAnalyst's 45 minutes; unset = none, as before
    ${SANDBOX_CAP_S:+perl -e 'alarm shift; exec @ARGV' "$SANDBOX_CAP_S"} .venv/bin/python baselines/ada_agent.py --task "$task" --out "$run" --base-url "$BENCHANALYST_BASE_URL" \
      --model "$BENCHANALYST_MODEL" --temperature 0.7 --top-p 0.8 --seed $((1000 + rep)) > "$run.log" 2>&1
    # a run stopped by the cap leaves no meta.json: mark it, so a restart does not take it for an interrupted run
    [ -n "${SANDBOX_CAP_S:-}" ] && [ ! -f "$run/meta.json" ] && mkdir -p "$run" && \
      echo '{"finished": false, "reason": "time_limit: stopped at the 45-minute cap"}' > "$run/meta.json"
  fi
}
for stage in ${@:-scrna seaad}; do
  case $stage in
  scrna)
    mkdir -p "$out/scrna"
    for name in $SCRNA; do for rep in 1 2 3; do for sys in $SYSTEMS; do
      one $sys "$D/task_scrna_$name" "$out/scrna/${sys}_${name}_r$rep" $rep
    done; done; done
    : > "$out/scrna/results.jsonl"
    for name in $SCRNA; do for rep in 1 2 3; do for sys in $SYSTEMS; do
      run=$out/scrna/${sys}_${name}_r$rep
      $PY "$here/eval/score_annotation.py" --labels "$D/labels/${name}_celltypes.csv" --run "$run" \
        | $PY -c "import json,sys,os; r=json.load(sys.stdin); p='$run/meta.json'; m=json.load(open(p)) if os.path.exists(p) else {}
r.update(system='$sys', task='$name', rep=$rep, finished=m.get('finished'), turns=m.get('turns'), wall_s=m.get('wall_s')); print(json.dumps(r))" \
        | tee -a "$out/scrna/results.jsonl"
    done; done; done ;;
  seaad)
    mkdir -p "$out/seaad"
    for sys in $SYSTEMS; do for rep in 1 2 3; do for donor in $DONORS; do
      one $sys "$D/task_seaad_${donor}_NEUN" "$out/seaad/${sys}_${donor}_r$rep" $rep
    done; done; done
    for sys in $SYSTEMS; do for rep in 1 2 3; do
      pairs=()
      for donor in $DONORS; do pairs+=(--pair "$D/labels/seaad_${donor}_NEUN.csv" "$out/seaad/${sys}_${donor}_r$rep"); done
      $PY "$here/eval/score_seaad.py" "${pairs[@]}" > "$out/seaad/results_${sys}_r$rep.jsonl"
      tail -1 "$out/seaad/results_${sys}_r$rep.jsonl"
    done; done ;;
  *) echo "unknown stage $stage"; exit 2 ;;
  esac
done
echo "$(date '+%F %T') held-out v1.2 suite done"
