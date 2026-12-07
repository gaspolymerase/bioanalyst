#!/bin/bash
# The main runs on ca5090 (PROTOCOL.md amendment of 2026-11-19; model chosen in eval/MODELCHOICE.md), from the frozen
# eval-v1.1 checkout, against the model deploy/ca5090/serve.sh serves (through deploy/ca5090/tunnel.sh). Stages, in
# priority order; before each the endpoint is checked, and if it is down for 10 min the chain stops (infrastructure).
#   bash eval/ca5090_main_chain.sh OUT [STAGE...]
# After an interruption: STAGE kbchat_resume in place of kbchat (keeps complete lab-chat repeats).
set -u
out=${1:?usage: ca5090_main_chain.sh OUT [STAGE...]}; shift
here=$(cd "$(dirname "$0")/.." && pwd)
F=${BENCH_ROOT:-$HOME/Code/cs2680-eval/project}
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
out=$(mkdir -p "$out" && cd "$out" && pwd)
source "$here/deploy/ca5090_env.sh" ""
[ -n "$BENCHANALYST_MODEL" ] || { echo "no model served on ca5090"; exit 1; }
cd "$F"
export BENCHANALYST_TEMPERATURE=0.7 BENCHANALYST_TOP_P=0.8
echo "$(date '+%F %T') model $BENCHANALYST_MODEL at $BENCHANALYST_BASE_URL"
up() { for i in $(seq 1 20); do .venv/bin/benchanalyst check-endpoint >/dev/null 2>&1 && return 0; sleep 30; done; return 1; }
run() {
  local name=$1; shift
  echo "$(date '+%F %T') == $name"
  up || { echo "$(date '+%F %T') endpoint down for 10 min before $name; stopping"; exit 1; }
  "$@" > "$out/$name.log" 2>&1
  echo "$(date '+%F %T') == $name done (exit $?)"
}
kbchat_resume() {   # after an interruption: only the lab-chat repeats without all 109 answers
  mkdir -p "$out/kbchat"
  for r in 1 2 3; do
    f=$out/kbchat/benchanalyst_r$r.jsonl
    [ -f "$f" ] && [ "$(wc -l < "$f")" -ge 109 ] && continue
    rm -f "$f"
    .venv/bin/python "$here/eval/kb/run_chat.py" --run $r --out "$f"
  done
}
kbchat() {
  mkdir -p "$out/kbchat"
  for r in 1 2 3; do .venv/bin/python "$here/eval/kb/run_chat.py" --run $r --out "$out/kbchat/benchanalyst_r$r.jsonl"; done
}
for s in ${@:-flow sandbox scrna seaad rare plantedset ablation kbchat biomni}; do
  case $s in
    flow)       run flow bash eval/ca5090_suite.sh "$out/flow" ;;          # HSCT x3, planted x3, ELISA 5 plates
    sandbox)    run sandbox bash eval/sandbox_suite.sh "$out/sandbox" ;;
    scrna)      run scrna bash eval/scrna_suite.sh "$out/scrna" ts_skin ts_pancreas kidney_immune endometrium_immune hippocampus ;;
    seaad)      run seaad bash eval/seaad_suite.sh "$out/seaad" H20.33.002 H20.33.005 H20.33.011 H20.33.020 H20.33.029 \
                  H20.33.032 H21.33.001 H21.33.010 H21.33.017 H21.33.026 H21.33.030 H21.33.040 ;;
    rare)       run rare bash eval/rare_suite.sh "$out/rare" ;;
    plantedset) run plantedset bash "$here/eval/plantedset_suite.sh" "$out/plantedset" ;;
    ablation)   run ablation bash eval/ablation_suite.sh "$out/ablation" ;;
    kbchat)     run kbchat kbchat ;;
    kbchat_resume) run kbchat_resume kbchat_resume ;;
    biomni)     run biomni bash eval/biomni_suite.sh "$out/biomni" ;;
    *) echo "unknown stage $s"; exit 2 ;;
  esac
done
echo "$(date '+%F %T') ca5090 main chain done"
