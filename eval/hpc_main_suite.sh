#!/bin/bash
# The main-model runs (PROTOCOL.md): Qwen3.6-35B-A3B on the course HPC (deploy/hpc_serve.sh start),
# in priority order. Each suite's results go to OUT/<suite>/. Before each suite the endpoint is
# checked; if it is down for 10 min the chain stops (an infrastructure failure: re-run, per the rules).
#   bash eval/hpc_main_suite.sh OUT [SUITE...]     # default: all, in the order below
set -u
out=${1:?usage: hpc_main_suite.sh OUT [SUITE...]}; shift
cd "$(dirname "$0")/.."
source deploy/hpc_env.sh
mkdir -p "$out"
up() { for i in $(seq 1 20); do .venv/bin/benchanalyst check-endpoint >/dev/null 2>&1 && return 0; sleep 30; done; return 1; }
run() {
  local name=$1; shift
  echo "$(date '+%F %T') == $name"
  up || { echo "$(date '+%F %T') endpoint down for 10 min before $name; stopping"; exit 1; }
  "$@" > "$out/$name.log" 2>&1
  echo "$(date '+%F %T') == $name done (exit $?)"
}
for s in ${@:-flow sandbox scrna seaad rare ablation biomni}; do
  case $s in
    flow)     run flow bash eval/ca5090_suite.sh "$out/flow" ;;   # HSCT x3, planted x3, ELISA 5 plates
    sandbox)  run sandbox bash eval/sandbox_suite.sh "$out/sandbox" ;;
    scrna)    run scrna bash eval/scrna_suite.sh "$out/scrna" ts_skin ts_pancreas kidney_immune endometrium_immune hippocampus ;;
    seaad)    run seaad bash eval/seaad_suite.sh "$out/seaad" H20.33.002 H20.33.005 H20.33.011 H20.33.020 H20.33.029 \
                H20.33.032 H21.33.001 H21.33.010 H21.33.017 H21.33.026 H21.33.030 H21.33.040 ;;
    rare)     run rare bash eval/rare_suite.sh "$out/rare" ;;
    ablation) run ablation bash eval/ablation_suite.sh "$out/ablation" ;;
    biomni)   run biomni bash eval/biomni_suite.sh "$out/biomni" ;;
    *) echo "unknown suite $s"; exit 2 ;;
  esac
done
echo "$(date '+%F %T') main suite done"
