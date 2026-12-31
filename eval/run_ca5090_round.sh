#!/bin/bash
# The recent-paper evaluation (16 tasks) and the held-out tasks, run by BioAnalyst against the model served on
# ca5090's RTX 5090 instead of the Claude CLI. Run it ON THE LAPTOP (the box is reached through the ssh tunnel):
#
#   ssh ca5090 'bash ~/benchanalyst-serve/serve.sh status'      # the model must be up (deploy/ca5090/serve.sh start NAME)
#   nohup bash deploy/ca5090/tunnel.sh > deploy/ca5090/tunnel.log 2>&1 &
#   bash eval/run_ca5090_round.sh [TAG] [REPS]                  # e.g. bash eval/run_ca5090_round.sh round6 3
#
# What it does: builds every task folder that is missing (fetch + build: downloads the public data once, into
# $RP_SCRATCH, default ~/bioanalyst-rp), checks the endpoint, then runs every task REPS times (one at a time: the box
# serves one model) with `bioanalyst analyze --provider local`, and scores each run. Arm label: local-<served model>.
# Scores land in eval/recent_papers/results and eval/heldout/results, as for the Claude arms; nothing is pushed.
# Sampling: the Qwen model-card non-thinking settings the earlier ca5090 suites used (temperature 0.7, top_p 0.8).
set -u
TAG=${1:-round6}; REPS=${2:-3}
cd "$(dirname "$0")/.."
export RP_SCRATCH=${RP_SCRATCH:-$HOME/bioanalyst-rp}
mkdir -p "$RP_SCRATCH/tasks" "$RP_SCRATCH/tasks_heldout"
export BENCHANALYST_TEMPERATURE=${BENCHANALYST_TEMPERATURE:-0.7} BENCHANALYST_TOP_P=${BENCHANALYST_TOP_P:-0.8}
py=.venv/bin/python
[ -x "$py" ] || { echo "no .venv: run 'uv sync --frozen --all-extras' first"; exit 1; }

source deploy/ca5090_env.sh
[ -n "${BENCHANALYST_MODEL:-}" ] || { echo "no model answers at $BENCHANALYST_BASE_URL (is the tunnel up?)"; exit 1; }
.venv/bin/bioanalyst check-endpoint || { echo "model endpoint not answering"; exit 1; }
ARM=local-$(echo "$BENCHANALYST_MODEL" | tr '/: ' '---')
echo "$(date +%T) model $BENCHANALYST_MODEL, arm $ARM-$TAG, $REPS runs per task, data in $RP_SCRATCH"

build() {   # $1 = eval dir, $2 = task folder root
  for f in $1/*.py; do
    t=$(basename "$f" .py)
    case $t in run_agent|agent_patched|_common|summarize) continue;; esac
    [ -e "$2/$t/task.md" ] || [ -d "$2/$t/s4a" ] && continue
    echo "$(date +%T) building $t"
    PYTHONPATH=. $py "$f" fetch && PYTHONPATH=. $py "$f" build || echo "  build failed: $t (skipped)"
  done
}
build eval/recent_papers "$RP_SCRATCH/tasks"
build eval/heldout "$RP_SCRATCH/tasks_heldout"

echo "$(date +%T) recent-paper tasks"
$py eval/recent_papers/run_agent.py run --provider local --model "$ARM" --tag "$TAG" --reps "$REPS" --jobs 1
echo "$(date +%T) held-out tasks"
$py eval/heldout/run_agent.py run --provider local --model "$ARM" --tag "$TAG" --reps "$REPS" --jobs 1

# qPCR (Nugent 2025) is three panels, each its own folder; the scorer reads them merged
echo "$(date +%T) qPCR panels"
D=$RP_SCRATCH/runs/$ARM-$TAG/qpcr_nugent2025; mkdir -p "$D"
for k in $(seq 1 "$REPS"); do
  for p in s4a s5c s5d; do
    [ -f "$D/r${k}_$p/meta.json" ] || .venv/bin/bioanalyst analyze "$RP_SCRATCH/tasks/qpcr_nugent2025/$p" \
      --out "$D/r${k}_$p" --provider local --home "$RP_SCRATCH/bahome" > "$D/r${k}_$p.log" 2>&1
  done
  mkdir -p "$D/r$k"
  D=$D K=$k $py - <<'PY'
import os, pathlib, pandas as pd
D = pathlib.Path(os.environ["D"]); K = os.environ["K"]; dfs = []
for p in ("s4a", "s5c", "s5d"):
    c = [q for q in (D / f"r{K}_{p}").glob("*.csv") if q.stem.lower() == "qpcr_groups"]
    if c:
        d = pd.read_csv(c[0]); d.insert(0, "panel", p); dfs.append(d)
if dfs:
    pd.concat(dfs).to_csv(D / f"r{K}" / "qpcr_groups.csv", index=False)
PY
  PYTHONPATH=. $py eval/recent_papers/qpcr_nugent2025.py score "$D/r$k" --label "$ARM-$TAG-r$k" | tail -c 200
done

echo "$(date +%T) audits (with replay)"
for run in "$RP_SCRATCH"/runs/$ARM-$TAG/*/r* "$RP_SCRATCH"/runs_heldout/$ARM-$TAG/*/r*; do
  [ -f "$run/meta.json" ] || continue
  t=$(basename "$(dirname "$run")")
  case $run in *runs_heldout*) data=$RP_SCRATCH/tasks_heldout/$t;; *) data=$RP_SCRATCH/tasks/$t;; esac
  case $(basename "$run") in r?_s*) data=$data/${run##*_};; esac
  .venv/bin/bioanalyst audit "$run" --data "$data" --home "$RP_SCRATCH/bahome" --replay > /dev/null 2>&1
  printf "%s\t%s\n" "$run" "$(head -1 "$run/AUDIT.md" 2>/dev/null)"
done | tee "$RP_SCRATCH/audits_$ARM-$TAG.tsv"
$py eval/recent_papers/run_agent.py table | tail -25
echo "$(date +%T) done: commit eval/recent_papers/results and eval/heldout/results to share the scores"
