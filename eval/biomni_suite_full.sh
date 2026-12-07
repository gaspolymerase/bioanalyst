#!/bin/bash
# Biomni (A1, biomni 0.0.8) on the eval-v1.1 held-out ELISA plates, scRNA sets and SEA-AD donors (the table's "not run"
# cells; PROTOCOL.md 2026-11-27), 3 runs each, on the model the endpoint serves, with the frozen eval-v1.1 runner
# (baselines/run_biomni.py) and an environment that adds the analysis stack Biomni's own lacked
# (~/Code/cs2680-scratch/venv-biomni-full: biomni 0.0.8 + scanpy/anndata/scikit-image/scikit-learn/tifffile at
# BenchAnalyst's versions; pandas 2.3.3 for flowkit). Wall cap 45 min per run, as BenchAnalyst's. Scored as
# claude_code_suite.sh scores the same tasks. Resumable.
#   source deploy/cluster_env.sh; bash eval/biomni_suite_full.sh OUT [elisa] [scrna] [seaad]
#   SCRNA=... DONORS=... select other sets (default: the eval-v1.1 held-out sets)
set -u
out=${1:?usage: biomni_suite_full.sh OUT [STAGE...]}; shift
here=$(cd "$(dirname "$0")/.." && pwd)
F=${BENCH_ROOT:-$HOME/Code/cs2680-eval/project}
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
BV=${BIOMNI_VENV:-$HOME/Code/cs2680-scratch/venv-biomni-full}
CAP=${CAP_S:-2700}
out=$(mkdir -p "$out" && cd "$out" && pwd)
PY=$F/.venv/bin/python
: "${BENCHANALYST_BASE_URL:?no model endpoint}" "${BENCHANALYST_MODEL:?no model name}"
SCRNA=${SCRNA:-"ts_skin ts_pancreas kidney_immune endometrium_immune hippocampus"}
DONORS=${DONORS:-"H20.33.002 H20.33.005 H20.33.011 H20.33.020 H20.33.029 H20.33.032 H21.33.001 H21.33.010 H21.33.017 H21.33.026 H21.33.030 H21.33.040"}
echo "$BENCHANALYST_MODEL" > "$out/model.txt"
. "$here/eval/conn_guard.sh"
run_one() {   # task dir, run dir: up to 3 attempts when the run dies on the connection (infrastructure)
  local a
  for a in 1 2 3; do
    run_attempt "$@"
    conn_failed "$2" || return 0
    set_aside "$2" "$out"
  done
}
run_attempt() {
  local task=$1 run=$2
  [ -f "$run/biomni_meta.json" ] || [ -f "$run/meta.json" ] && return 0
  wait_endpoint
  echo "$(date '+%F %T') $run"
  (cd "$F" && nice -n 10 perl -e 'alarm shift; exec @ARGV' "$CAP" "$BV/bin/python" baselines/run_biomni.py --task "$task" \
     --out "$run" --model "$BENCHANALYST_MODEL" --base-url "$BENCHANALYST_BASE_URL" --timeout 600) > "$run.log" 2>&1
  local rc=$?
  [ -d "$run" ] || mkdir -p "$run"
  [ -f "$run/meta.json" ] || echo "{\"exit\": $rc, \"capped\": $([ $rc -eq 142 ] && echo true || echo false)}" > "$run/biomni_meta.json"
  rm -f "$run"/*.h5ad "$run"/*.tif 2>/dev/null
}
for s in ${@:-elisa scrna seaad}; do
  case $s in
  elisa)
    mkdir -p "$out/elisa"
    for i in 0 1 2 3 4; do for rep in 1 2 3; do
      run=$out/elisa/biomni_plate_0${i}_r$rep
      run_one "$D/task_elisa/plate_0$i" "$run"
      (cd "$F" && $PY -c "
import json, sys; sys.path[:0] = ['eval', '.']
import pandas as pd, run_elisa as R
plant = R.PLANTS[$i % len(R.PLANTS)]
try:
    rec = R.score('$run', pd.read_csv('$D/task_elisa/plate_0${i}_truth.csv'), plant)
except Exception as e:
    rec = {'scored': False, 'why': str(e)[:200]}
rec.update(system='biomni', plate=$i, rep=$rep, plant=list(plant))
print(json.dumps(rec, default=str))") | tee -a "$out/elisa/results.jsonl"
    done; done ;;
  scrna)
    mkdir -p "$out/scrna"
    for name in $SCRNA; do for rep in 1 2 3; do
      run=$out/scrna/biomni_${name}_r$rep
      run_one "$D/task_scrna_$name" "$run"
      $PY "$F/eval/score_annotation.py" --labels "$D/labels/${name}_celltypes.csv" --run "$run" 2>/dev/null \
        | $PY -c "import json,sys; r=json.load(sys.stdin); r.update(system='biomni', task='$name', rep=$rep); print(json.dumps(r))" \
        | tee -a "$out/scrna/results.jsonl" \
        || echo "{\"system\": \"biomni\", \"task\": \"$name\", \"rep\": $rep, \"ari\": null}" | tee -a "$out/scrna/results.jsonl"
    done; done ;;
  seaad)
    mkdir -p "$out/seaad"
    for rep in 1 2 3; do
      pairs=()
      for donor in $DONORS; do
        run=$out/seaad/biomni_${donor}_r$rep
        run_one "$D/task_seaad_${donor}_NEUN" "$run"
        pairs+=(--pair "$D/labels/seaad_${donor}_NEUN.csv" "$run")
      done
      $PY "$F/eval/score_seaad.py" "${pairs[@]}" > "$out/seaad/results_biomni_r$rep.jsonl" 2>/dev/null
      "$here/.venv/bin/python" "$here/eval/score_seaad_neun.py" "${pairs[@]}" > "$out/seaad/results_neun_biomni_r$rep.jsonl" 2>/dev/null
      "$here/.venv/bin/python" "$here/eval/score_seaad_neun.py" --layer-from-values "${pairs[@]}" > "$out/seaad/results_neun_lfv_biomni_r$rep.jsonl" 2>/dev/null
      tail -1 "$out/seaad/results_neun_biomni_r$rep.jsonl"
    done ;;
  *) echo "unknown stage $s"; exit 2 ;;
  esac
done
echo "$(date '+%F %T') biomni full suite done"
