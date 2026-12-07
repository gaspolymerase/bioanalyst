#!/bin/bash
# Finish the Qwen4 matrix overnight (eval/QWEN4-MATRIX.md; the user asked on 2026-12-06 to complete the cells the
# 22:00 cutoff would leave not run, mainly SEA-AD). Waits for the main chain (eval/chain_qwen4_matrix.sh) to end: its
# driver starts nothing after 22:00, lets the runs in flight finish, then writes long.csv and the figures. Then:
#  1. guards for this chain: the tunnel watchdog in auto mode (it follows the server when GPU job 29811 hands over at
#     its 23 h limit to the next ba-qwen4 job, queued with --dependency=afterany, so one GPU at a time) and the disk
#     guard; the driver now treats EPERM at a time limit as ended, so no rescue loop is needed;
#  2. the same driver on the runs still pending (no score.json), same seeds and settings, 7 slots, cutoff 06:30 Monday;
#     a run cut by the GPU handover dies on the connection and is re-run (infrastructure), as the rule says;
#  3. long.csv, docs/poster/make_matrix.py (fig_matrix and fig_matrix_poster), make_scorecard.py, the status;
#  4. the GPU released (every ba-qwen4 job of ours) and the tunnel closed.
#   nohup caffeinate -ims bash eval/chain_qwen4_matrix_complete.sh <main chain pid> >> eval/results/2026-12-06-qwen4-matrix.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
main=$1
OUT=eval/results/2026-12-06-qwen4-matrix
log() { echo "$(date '+%F %T') $*"; }
status() { echo "$(date '+%F %T') $*" > eval/results/2026-12-06-qwen4-matrix.status; log "STATUS: $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }

log "completion chain $$ waiting for the main chain $main"
while kill -0 "$main" 2>/dev/null; do sleep 60; done
status "completion: the main chain ended; finishing the pending runs (cutoff 2026-12-07 06:30)"
cp $OUT/long.csv $OUT/long_at_cutoff.csv 2>/dev/null
for f in fig_matrix.svg fig_matrix.png fig_matrix_poster.svg fig_matrix_poster.png; do
  [ -f docs/poster/$f ] && cp docs/poster/$f $OUT/at_cutoff_$f
done

# 1. guards
for p in $(pgrep -f "eval/tunnel_watchdog.sh"); do kill "$p"; done
nohup bash eval/tunnel_watchdog.sh $$ auto >> $OUT/tunnel_watch.log 2>&1 &
nohup bash eval/disk_guard.sh $$ >> $OUT/disk_guard.log 2>&1 &
[ "$(cat $OUT/heavy_slots 2>/dev/null)" -ge 6 ] 2>/dev/null || echo 6 > $OUT/heavy_slots
source deploy/cluster_env.sh > /dev/null 2>&1

# 2. the pending runs
MATRIX_CUTOFF=2026-12-07T06:30 MATRIX_SLOTS=7 nice -n 5 .venv/bin/python eval/qwen4_matrix.py run >> $OUT/runs.log 2>&1
log "completion queue ended: $(tail -1 $OUT/runs.log)"

# 3. the table and the figures
nice -n 5 .venv/bin/python eval/qwen4_matrix.py collect > $OUT/collect.txt 2>&1
.venv/bin/python docs/poster/make_matrix.py > $OUT/make_matrix.txt 2>&1 || log "make_matrix failed (see $OUT/make_matrix.txt)"
.venv/bin/python docs/poster/make_scorecard.py > $OUT/make_scorecard.txt 2>&1 || log "make_scorecard failed"
.venv/bin/python eval/qwen4_matrix.py status > $OUT/final_status.txt 2>&1

# 4. the GPU
jobs=$(c 'squeue -h -u $USER -o "%i %j"' 2>/dev/null | awk '$2 == "ba-qwen4" {print $1}' | tr "\n" " ")
[ -n "$jobs" ] && c "scancel $jobs"
for p in $(pgrep -f "deploy/cluster/tunnel.sh"); do kill "$p"; done
status "done, complete ($OUT/long.csv, docs/poster/fig_matrix*.svg); GPU job(s) ${jobs:-none} released"
