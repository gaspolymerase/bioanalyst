#!/bin/bash
# The larger planted set (eval/PLANTEDSET.md; build it first with eval/make_planted_set.py):
# BenchAnalyst (agent) x3 and the same model in a plain Python sandbox (baselines/ada_agent.py) x3
# on each of the 7 tasks, seeds 1001-1003, as eval/rare_suite.sh. Then eval/score_plantedset.py
# grades what it can and writes OUT/grading_sheet.csv for the parts graded by reading.
# Run under deploy/run_guarded.sh or after `source deploy/hpc_env.sh` (sets BENCHANALYST_BASE_URL/MODEL).
#   bash eval/plantedset_suite.sh OUT_DIR [TASK_K...]        # default: 1 2 3 4 5 6 7
#
# The systems run from the frozen evaluation checkout (BENCH_ROOT, default ~/Code/cs2680-eval/project,
# tag eval-v1.1), which predates this script; scoring runs from this checkout. Run directories are
# named <system>_t<k>_r<rep> (no "planted" in the name: the sandbox's working directory is the run dir).
set -u
out=${1:?usage: plantedset_suite.sh OUT_DIR [TASK_K...]}; shift
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
here=$(cd "$(dirname "$0")/.." && pwd)
BENCH_ROOT=${BENCH_ROOT:-$HOME/Code/cs2680-eval/project}
: "${BENCHANALYST_BASE_URL:?set BENCHANALYST_BASE_URL (deploy/run_guarded.sh or deploy/hpc_env.sh)}"
: "${BENCHANALYST_MODEL:?set BENCHANALYST_MODEL}"
[ -f "$D/labels/plantedset_manifest.json" ] || { echo "no manifest: run eval/make_planted_set.py first"; exit 2; }
mkdir -p "$out"
out=$(cd "$out" && pwd)
{ echo "bench_root $BENCH_ROOT $(git -C "$BENCH_ROOT" describe --tags --always --dirty)"
  echo "scorer $here $(git -C "$here" describe --tags --always --dirty)"
  echo "model $BENCHANALYST_MODEL at $BENCHANALYST_BASE_URL"
  echo "manifest sha256 $(shasum -a 256 "$D/labels/plantedset_manifest.json" | cut -d' ' -f1)"; } > "$out/versions.txt"
cd "$BENCH_ROOT"
export BENCHANALYST_TEMPERATURE=0.7 BENCHANALYST_TOP_P=0.8
for k in ${@:-1 2 3 4 5 6 7}; do
  for rep in 1 2 3; do
    for sys in agent sandbox; do
      run=$out/${sys}_t${k}_r$rep
      echo "$(date +%T) $run"
      t0=$(date +%s)
      if [ $sys = agent ]; then
        BENCHANALYST_SEED=$((1000 + rep)) .venv/bin/benchanalyst analyze "$D/task_plantedset_$k" --out "$run" > "$run.log" 2>&1
      else
        .venv/bin/python baselines/ada_agent.py --task "$D/task_plantedset_$k" --out "$run" --base-url "$BENCHANALYST_BASE_URL" \
          --model "$BENCHANALYST_MODEL" --temperature 0.7 --top-p 0.8 --seed $((1000 + rep)) > "$run.log" 2>&1
      fi
      rc=$?
      # the sandbox works in a copy of the task; drop the unchanged input FCS copies (up to 33 MB a run;
      # the manifest holds their sha256), keep anything the model wrote or changed
      if [ $sys = sandbox ]; then
        for f in "$D/task_plantedset_$k"/*.fcs; do cmp -s "$f" "$run/$(basename "$f")" && rm "$run/$(basename "$f")"; done
      fi
      echo "{\"run\": \"$(basename "$run")\", \"system\": \"$sys\", \"task\": $k, \"rep\": $rep, \"exit\": $rc, \"wall_s\": $(( $(date +%s) - t0 ))}" \
        | tee -a "$out/runs.jsonl"
    done
  done
done
cd "$here"
.venv/bin/python eval/score_plantedset.py --runs "$out" --data "$D"
echo "$(date +%T) planted-set suite done; fill the grader_* columns of $out/grading_sheet.csv, then re-run"
echo "  .venv/bin/python eval/score_plantedset.py --runs $out"
