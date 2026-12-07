#!/bin/bash
# Ablations (PROTOCOL.md): full system vs no verifier, no citation checker, fixed default thresholds;
# HSCT and the planted copy, 3 sampled runs each. Run under deploy/run_guarded.sh (or against the
# HPC server). Model size ablations: rerun with BENCHANALYST_MODEL set to a smaller/larger model.
#   bash eval/ablation_suite.sh OUT_DIR
set -u
out=${1:?usage: ablation_suite.sh OUT_DIR}
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
cd "$(dirname "$0")/.."
export BENCHANALYST_TEMPERATURE=0.7 BENCHANALYST_TOP_P=0.8
for abl in full no_verifier no_citation_check fixed_defaults; do
  for task in hsct planted; do
    if [ $abl = full ]; then unset BENCHANALYST_ABLATE; else export BENCHANALYST_ABLATE=$abl; fi
    .venv/bin/python eval/run_flowcap.py --task "$D/task_$task" --labels "$D/labels/hsct_labels.csv" \
      --system agent --reps 3 --tag "${abl}_$task" --out "$out"
  done
done
unset BENCHANALYST_ABLATE
echo "$(date +%T) ablation suite done"
