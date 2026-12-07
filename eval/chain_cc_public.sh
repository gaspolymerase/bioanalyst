#!/bin/bash
# Item 2 (exploratory, development data for both sides; eval/PUBLIC-AGENT-2.md): Claude Code (headless, the user's
# subscription) on the 14 task folders of eval/public_agent_suite2.py, 3 runs each, sequential, with the eval-v1.1 runner
# (baselines/run_claude_code.sh: task.md as the prompt, the frozen eval-v1.1 venv's Python on PATH), run outside any
# repository and copied back. A run stopped by the usage limit is an infrastructure failure: moved to
# infra_failed_limit/, waited out and re-run (the detection of eval/claude_code_suite.sh). Scored with the same scorers
# as BenchAnalyst: .venv/bin/python eval/public_agent_suite2.py score
#   nohup caffeinate -ims bash eval/chain_cc_public.sh >> eval/results/2026-12-05-public-cc.log 2>&1 &
#   ONLY="survival_lung" REPS="1" bash eval/chain_cc_public.sh        # one task / one run (the smoke test)
set -u
here=$(cd "$(dirname "$0")/.." && pwd)
F=${BENCH_ROOT:-$HOME/Code/cs2680-eval/project}                      # eval-v1.1: runner and Python environment
SCR=${PA2_SCRATCH:-$HOME/Code/cs2680-scratch/public-agent-v18}
TASKS=$SCR/tasks
out=$SCR/runs/cc
RUNROOT=${RUNROOT:-$HOME/Code/cs2680-scratch/cc-runs}/public-v18
ALL="qpcr_yuan2006 qpcr_livak2001 plate_gdsc2_del plate_bca plate_dualluc wb_licor_cparp_lot2 if_bbbc013_wortmannin survival_lung multiplex_drlumi gel_gelgenie bulkrna_pasilla proteomics_hye zstack_bbbc024 calcium_neurofinder"
ONLY=${ONLY:-$ALL}
REPS=${REPS:-1 2 3}
# the frozen eval-v1.1 environment stays as it is: no package downloads during the runs (both arms use what is installed)
export PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1 UV_OFFLINE=1
mkdir -p "$out"
[ "$(git -C "$F" describe --tags 2>/dev/null)" = "eval-v1.1" ] || { echo "$F is not eval-v1.1"; exit 1; }
limited() {   # same rule as eval/claude_code_suite.sh
  python3 - "$1" <<'PY'
import json, re, sys
d = sys.argv[1]
pat = re.compile(r"usage limit|limit reached|resets at|rate.limit|overloaded|hit your .*limit|limit · resets", re.I)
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
cc() {   # task dir, run dir
  local task=$1 run=$2 n=0
  local work=$RUNROOT/${run#$out/}
  [ -f "$run/meta.json" ] && ! limited "$run" && return 0          # done earlier (resumable)
  while :; do
    echo "$(date '+%F %T') $run (working in $work)"
    nice -n 10 bash "$F/baselines/run_claude_code.sh" "$task" "$work" "$F/.venv"
    find "$work" -maxdepth 1 \( -name '*.tif' -o -name '*.TIF' -o -name '*.BMP' -o -name '*.bmp' \) -delete 2>/dev/null
    rm -rf "$run" && mkdir -p "$run" && cp -R "$work"/. "$run"/
    rm -rf "$work"
    limited "$run" || break
    n=$((n + 1))
    mkdir -p "$out/infra_failed_limit" && cp -R "$run" "$out/infra_failed_limit/$(basename "$(dirname "$run")")_$(basename "$run")_$n"
    echo "$(date '+%F %T') usage limit on $run (attempt $n); waiting 1 h" | tee -a "$out/infra_failures.log"
    [ $n -ge 8 ] && { echo "giving up on $run"; return 1; }
    sleep 3600
  done
}
for t in $ONLY; do for rep in $REPS; do
  run=$out/$t/r$rep; mkdir -p "$out/$t"
  cc "$TASKS/$t" "$run" || continue
  echo "$(date '+%F %T') done $t r$rep: $(ls "$run"/*.csv 2>/dev/null | xargs -n1 basename 2>/dev/null | tr '\n' ' ')"
done; done
echo "$(date '+%F %T') claude code public suite done"
