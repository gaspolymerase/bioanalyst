#!/bin/bash
# Claude Code (headless, the user's claude.ai subscription login; no API key) on the held-out scRNA sets, the
# synthetic ELISA plates and the SEA-AD NeuN donors, 3 runs each, with baselines/run_claude_code.sh (task.md as
# the prompt, the frozen venv's Python on PATH). One run at a time, at low CPU priority (the main-model chain shares
# this laptop). A run stopped by the subscription's usage limit is an infrastructure failure: wait and re-run it.
#   bash eval/claude_code_suite.sh OUT [STAGE...]      # stages: scrna elisa seaad hsct planted
set -u
out=${1:?usage: claude_code_suite.sh OUT [STAGE...]}; shift
here=$(cd "$(dirname "$0")/.." && pwd)
F=${BENCH_ROOT:-$HOME/Code/cs2680-eval/project}
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
out=$(mkdir -p "$out" && cd "$out" && pwd)
PY=$F/.venv/bin/python
limited() {   # stopped by the usage limit: the final result is an error that says so, or there is no result and stderr does
  # (the stream also carries routine rate_limit_event lines in runs that finish normally; those do not count)
  python3 - "$1" <<'PY'
import json, re, sys
d = sys.argv[1]
pat = re.compile(r"usage limit|limit reached|resets at|rate.limit|overloaded|hit your .*limit|limit · resets", re.I)  # 2026-12-03: "You've hit your 5-hour limit · resets 8:10pm" was not matched
last = None
try:
    for line in open(f"{d}/trajectory.jsonl"):
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") == "result":
            last = e
except FileNotFoundError:
    pass
if last is not None:
    sys.exit(0 if last.get("is_error") and (last.get("api_error_status") == 429 or pat.search(str(last.get("result", "")))) else 1)
try:
    sys.exit(0 if pat.search(open(f"{d}/stderr.txt").read()) else 1)
except FileNotFoundError:
    sys.exit(1)
PY
}
# RUNROOT (added 2026-11-27): run Claude Code in a folder outside this repository and copy the run back. Inside the
# repository it inherits the repo's private CLAUDE.local.md (it committed its outputs and refreshed the session archive
# in the 2026-11-27 flow runs) and could read the whole repository.
RUNROOT=${RUNROOT:-$HOME/Code/cs2680-scratch/cc-runs}
cc() {   # task dir, run dir: run, and re-run while the usage limit stopped it (log each)
  local task=$1 run=$2 n=0
  local work=$RUNROOT/$(basename "$out")/${run#$out/}
  [ -f "$run/meta.json" ] && ! limited "$run" && return 0          # done earlier (resumable)
  while :; do
    echo "$(date '+%F %T') $run (working in $work)"
    nice -n 10 bash "$F/baselines/run_claude_code.sh" "$task" "$work" "$F/.venv"
    rm -f "$work"/*.h5ad "$work"/*.tif 2>/dev/null
    rm -rf "$run" && mkdir -p "$run" && cp -R "$work"/. "$run"/
    limited "$run" || break
    n=$((n + 1)); echo "$(date '+%F %T') usage limit on $run (attempt $n); waiting 1 h" | tee -a "$out/infra_failures.log"
    [ $n -ge 8 ] && { echo "giving up on $run"; return 1; }
    sleep 3600
  done
  rm -f "$run"/*.h5ad "$run"/*.tif                                   # input copies (large; kept out of git anyway)
}
for s in ${@:-scrna elisa seaad}; do
  case $s in
  scrna)
    for name in ${SCRNA:-ts_skin ts_pancreas kidney_immune endometrium_immune hippocampus}; do for rep in 1 2 3; do
      run=$out/scrna/claude_${name}_r$rep; mkdir -p "$out/scrna"
      cc "$D/task_scrna_$name" "$run" || continue
      $PY "$F/eval/score_annotation.py" --labels "$D/labels/${name}_celltypes.csv" --run "$run" \
        | $PY -c "import json,sys; r=json.load(sys.stdin); r.update(system='claude_code', task='$name', rep=$rep); print(json.dumps(r))" \
        | tee -a "$out/scrna/results.jsonl"
    done; done ;;
  elisa)
    for i in 0 1 2 3 4; do for rep in 1 2 3; do
      run=$out/elisa/claude_plate_0${i}_r$rep; mkdir -p "$out/elisa"
      cc "$D/task_elisa/plate_0$i" "$run" || continue
      (cd "$F" && $PY -c "
import json, sys; sys.path[:0] = ['eval', '.']
import pandas as pd, run_elisa as R
plant = R.PLANTS[$i % len(R.PLANTS)]
rec = R.score('$run', pd.read_csv('$D/task_elisa/plate_0${i}_truth.csv'), plant)
rec.update(system='claude_code', plate=$i, rep=$rep, plant=list(plant))   # planted flags: graded by reading (no findings.json)
print(json.dumps(rec))") | tee -a "$out/elisa/results.jsonl"
    done; done ;;
  seaad)
    donors=${DONORS:-"H20.33.002 H20.33.005 H20.33.011 H20.33.020 H20.33.029 H20.33.032 H21.33.001 H21.33.010 H21.33.017 H21.33.026 H21.33.030 H21.33.040"}
    for rep in 1 2 3; do
      pairs=()
      for donor in $donors; do
        run=$out/seaad/claude_${donor}_r$rep; mkdir -p "$out/seaad"
        cc "$D/task_seaad_${donor}_NEUN" "$run" && pairs+=(--pair "$D/labels/seaad_${donor}_NEUN.csv" "$run")
      done
      $PY "$F/eval/score_seaad.py" "${pairs[@]}" | tee -a "$out/seaad/results_r$rep.jsonl" | tail -1
    done ;;
  hsct|planted)   # flow (added 2026-11-27, to fill the table's "not run": scored as biomni_suite.sh does)
    src=$D/task_hsct; [ $s = planted ] && src=$D/task_planted
    for rep in 1 2 3; do
      run=$out/flow/claude_${s}_r$rep; mkdir -p "$out/flow"
      cc "$src" "$run" || continue
      (cd "$F" && $PY baselines/score.py --labels "$D/labels/hsct_labels.csv" --run "$run" > "$run/score.json" 2>/dev/null)
      $PY -c "import json; s=json.load(open('$run/score.json')); print(json.dumps({'system':'claude_code','task':'$s','rep':$rep,'gating_f1':s.get('mean_gating_f1'),'summary_mae_pp':s.get('summary_mae_pp')}))" \
        2>/dev/null | tee -a "$out/flow/results.jsonl" || echo "{\"task\": \"$s\", \"rep\": $rep, \"scored\": false}" | tee -a "$out/flow/results.jsonl"
    done ;;
  *) echo "unknown stage $s"; exit 2 ;;
  esac
done
echo "$(date '+%F %T') claude code suite done"
