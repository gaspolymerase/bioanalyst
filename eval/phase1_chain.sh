#!/bin/bash
# Phase 1 main-model runs (Qwen3.6-35B-A3B on the course HPC, deploy/hpc_serve.sh), from the frozen eval-v1.1
# checkout (~/Code/cs2680-eval/project, venv pinned per eval/env/eval-v1.1-laptop.txt). Stages, in order:
#   scrna      the 25 runs lost to the 2026-11-10 cluster outage (4 sets x 3 reps x agent+sandbox, sandbox ts_skin r3)
#   seaad rare plantedset ablation biomni kbchat
# Before each stage the endpoint is checked; if it is down for 10 min the chain stops (infrastructure failure).
#   bash eval/phase1_chain.sh OUT [STAGE...]
# After an interruption: STAGE scrna_resume in place of scrna (skips runs already scored in OUT/scrna/results.jsonl).
set -u
out=${1:?usage: phase1_chain.sh OUT [STAGE...]}; shift
here=$(cd "$(dirname "$0")/.." && pwd)
F=${BENCH_ROOT:-$HOME/Code/cs2680-eval/project}
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
out=$(mkdir -p "$out" && cd "$out" && pwd)
cd "$F"
source deploy/hpc_env.sh
export BENCHANALYST_TEMPERATURE=0.7 BENCHANALYST_TOP_P=0.8
up() { for i in $(seq 1 20); do .venv/bin/benchanalyst check-endpoint >/dev/null 2>&1 && return 0; sleep 30; done; return 1; }
run() {
  local name=$1; shift
  echo "$(date '+%F %T') == $name"
  up || { echo "$(date '+%F %T') endpoint down for 10 min before $name; stopping"; exit 1; }
  "$@" > "$out/$name.log" 2>&1
  echo "$(date '+%F %T') == $name done (exit $?)"
}
sandbox_ts_skin_r3() {   # the one ts_skin run lost to the outage, as eval/scrna_suite.sh runs and scores it
  local o=$out/scrna run=$out/scrna/sandbox_ts_skin_r3; mkdir -p "$o"
  .venv/bin/python baselines/ada_agent.py --task "$D/task_scrna_ts_skin" --out "$run" --base-url "$BENCHANALYST_BASE_URL" \
    --model "$BENCHANALYST_MODEL" --temperature 0.7 --top-p 0.8 --seed 1003 > "$run.log" 2>&1
  .venv/bin/python eval/score_annotation.py --labels "$D/labels/ts_skin_celltypes.csv" --run "$run" \
    | .venv/bin/python -c "import json,sys,os; r=json.load(sys.stdin); p='$run/meta.json'; m=json.load(open(p)) if os.path.exists(p) else {}
r.update(system='sandbox', task='ts_skin', rep=3, finished=m.get('finished'), turns=m.get('turns'), wall_s=m.get('wall_s')); print(json.dumps(r))" \
    | tee -a "$o/results.jsonl"
}
scrna_resume() {   # eval/scrna_suite.sh's runs and scoring, verbatim, skipping runs already in results.jsonl
  local o=$out/scrna name rep sys run; mkdir -p "$o" "$o/infra_failed"
  for name in ts_pancreas kidney_immune endometrium_immune hippocampus; do
    for rep in 1 2 3; do
      for sys in agent sandbox; do
        run=$o/${sys}_${name}_r$rep
        grep -q "\"run\": \"$run\"" "$o/results.jsonl" 2>/dev/null && continue
        # a run cut off by an infrastructure failure (no score line) is moved aside and run again
        [ -e "$run" ] && mv "$run" "$o/infra_failed/" && mv "$run.log" "$o/infra_failed/" 2>/dev/null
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
          | tee -a "$o/results.jsonl"
      done
    done
  done
  echo "$(date +%T) scrna suite done"
}
kbchat() {
  mkdir -p "$out/kbchat"
  for r in 1 2 3; do .venv/bin/python "$here/eval/kb/run_chat.py" --run $r --out "$out/kbchat/benchanalyst_r$r.jsonl"; done
}
for s in ${@:-scrna seaad rare plantedset ablation biomni kbchat}; do
  case $s in
    scrna)      run scrna bash eval/scrna_suite.sh "$out/scrna" ts_pancreas kidney_immune endometrium_immune hippocampus
                run scrna_ts_skin_r3 sandbox_ts_skin_r3 ;;
    scrna_resume) run scrna_resume scrna_resume   # after an interruption: the scrna stage's unfinished runs only
                run scrna_ts_skin_r3 sandbox_ts_skin_r3 ;;
    seaad)      run seaad bash eval/seaad_suite.sh "$out/seaad" H20.33.002 H20.33.005 H20.33.011 H20.33.020 H20.33.029 \
                  H20.33.032 H21.33.001 H21.33.010 H21.33.017 H21.33.026 H21.33.030 H21.33.040 ;;
    rare)       run rare bash eval/rare_suite.sh "$out/rare" ;;
    plantedset) run plantedset bash "$here/eval/plantedset_suite.sh" "$out/plantedset" ;;
    ablation)   run ablation bash eval/ablation_suite.sh "$out/ablation" ;;
    biomni)     run biomni bash eval/biomni_suite.sh "$out/biomni" ;;
    kbchat)     run kbchat kbchat ;;
    *) echo "unknown stage $s"; exit 2 ;;
  esac
done
echo "$(date '+%F %T') phase 1 chain done"
