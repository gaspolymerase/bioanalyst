#!/bin/bash
# The first real-model evaluation, run under deploy/run_guarded.sh (which sets
# BENCHANALYST_BASE_URL/MODEL to the model on ca5090's GPU).
#   bash deploy/run_guarded.sh -- bash eval/ca5090_suite.sh OUT_DIR
set -u
out=${1:?usage: ca5090_suite.sh OUT_DIR}
D=${BENCH_DATA:-$HOME/Code/cs2680-scratch/benchanalyst-data}
cd "$(dirname "$0")/.."
mkdir -p "$out"
py=.venv/bin/python
# sampled repeats (Qwen model-card non-thinking settings, without the presence penalty), a seed per rep
export BENCHANALYST_TEMPERATURE=${BENCHANALYST_TEMPERATURE:-0.7} BENCHANALYST_TOP_P=${BENCHANALYST_TOP_P:-0.8}
echo "$(date +%T) endpoint check"
.venv/bin/benchanalyst check-endpoint || { echo "model endpoint not answering"; exit 1; }
echo "$(date +%T) HSCT x3"
$py eval/run_flowcap.py --task "$D/task_hsct" --labels "$D/labels/hsct_labels.csv" --system agent --reps 3 \
  --tag hsct --out "$out/flowcap"
echo "$(date +%T) planted HSCT x3"
$py eval/run_flowcap.py --task "$D/task_planted" --labels "$D/labels/hsct_labels.csv" --system agent --reps 3 \
  --tag planted --out "$out/flowcap"
echo "$(date +%T) ELISA, 5 synthetic plates"
$py eval/run_elisa.py --plates 5 --system agent --out "$out/elisa"
echo "$(date +%T) suite done"
