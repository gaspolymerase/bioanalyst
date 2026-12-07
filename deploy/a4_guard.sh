#!/bin/bash
# Is Assignment 4 using the laptop or ca5090 right now? Exit 0 = A4 idle (safe), 1 = A4 active.
# Prints the reason when active. Read-only: it never touches A4 processes.
#
#   bash deploy/a4_guard.sh [BOX]        # BOX: ssh alias of the agent box (default ca5090)
#
# (Patterns use the [x]yz trick so pgrep does not match this script's own command line.)
# Signs of A4 activity, any one is enough:
#   laptop: tools/relay.sh or serve_for_run.sh/bench_for_run.sh running, or anything listening on :30000
#   box:    the relay's reverse tunnel on 172.17.0.1:30000, run_all.py / a4run / madsServe /
#           prepare_images running, or SWE-bench task containers up
#   box:    load average above BENCH_MAX_LOAD (default 12; the box also runs other people's jobs)
set -u
box=${1:-ca5090}
max_load=${BENCH_MAX_LOAD:-12}
reasons=()

if pgrep -f "[t]ools/relay.sh|[s]erve_for_run.sh|[b]ench_for_run.sh|[l]aunch_hold.sh" >/dev/null 2>&1; then
  reasons+=("laptop: an A4 relay/serve/bench script is running")
fi
if lsof -nP -iTCP:30000 -sTCP:LISTEN >/dev/null 2>&1; then
  reasons+=("laptop: something listens on :30000 (the A4 relay)")
fi

remote=$(ssh -o ConnectTimeout=10 -o BatchMode=yes "$box" "
  ss -ltn 2>/dev/null | grep -q '172.17.0.1:30000 ' && echo 'box: A4 reverse tunnel 172.17.0.1:30000 is up'
  pgrep -f '[e]valuation_scripts/run_all.py|[a]4run|[m]adsServe|[p]repare_images|[r]un_task.sh' >/dev/null && echo 'box: an A4 harness process is running'
  docker ps --format '{{.Image}}' 2>/dev/null | grep -qiE 'sweb|swe-bench|swebench' && echo 'box: SWE-bench task containers are up'
  awk -v m=$max_load '\$1 > m {print \"box: load average \" \$1 \" > \" m}' /proc/loadavg
" 2>&1)
status=$?
if [ $status -ne 0 ] && [ -z "$remote" ]; then
  reasons+=("cannot reach $box (treating as unsafe)")
fi
while IFS= read -r line; do [ -n "$line" ] && reasons+=("$line"); done <<< "$remote"

if [ ${#reasons[@]} -eq 0 ]; then
  echo "A4 idle"
  exit 0
fi
printf 'A4 active or box busy:\n'; printf '  %s\n' "${reasons[@]}"
exit 1
