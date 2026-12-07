#!/bin/bash
# Watch the tunnel to the Qwen4 server while the matrix runs (eval/QWEN4-MATRIX.md). The path goes through the course
# VPN's ocproxy, and a long-lived ssh tunnel over it can collapse to a few KB/s while the server itself is fine. Every
# 60 s, time /v1/models. After 3 checks in a row that fail or take over 5 s, restart deploy/cluster/tunnel.sh (requests
# in flight retry). Log only problems, restarts and an hourly heartbeat. Exit when the chain's PID is gone.
#
# NODE "auto" (the overnight completion, when one GPU job hands over to the next): the server's node is looked up on
# the cluster every 5 minutes and at each restart, and the tunnel follows it when it changes.
#   nohup bash eval/tunnel_watchdog.sh <chain pid> <node|auto> >> eval/results/2026-12-06-qwen4-matrix/tunnel_watch.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
chain=$1 node=$2
R=eval/results/2026-12-06-qwen4-matrix
bad=0 last_beat=0 last_look=0
mode=fixed; [ "$node" = auto ] && { mode=auto; node=""; }
running_node() {
  ssh -o BatchMode=yes -o ConnectTimeout=15 cs2680 "squeue -h -u \$USER -t R -o '%j %N'" 2>/dev/null \
    | awk '$1 == "ba-qwen4" {print $2}' | head -1
}
restart() {   # $1: the node to open the tunnel to
  for p in $(pgrep -f "deploy/cluster/tunnel.sh"); do kill "$p"; done
  sleep 1
  nohup bash deploy/cluster/tunnel.sh "$1" >> $R/tunnel.log 2>&1 &
  echo "$(date '+%F %T') TUNNEL: watchdog (re)opened the tunnel to $1 ($2)" >> $R/runs.log
  echo "$(date '+%F %T') tunnel -> $1 ($2)"
}
if [ "$mode" = auto ]; then
  node=$(running_node)
  echo "$(date '+%F %T') auto mode; server node now: ${node:-none running}"
fi
while kill -0 "$chain" 2>/dev/null; do
  now=$(date +%s)
  if [ "$mode" = auto ] && [ $((now - last_look)) -ge 300 ]; then
    last_look=$now
    n=$(running_node)
    if [ -n "$n" ] && [ "$n" != "$node" ]; then
      node=$n; restart "$node" "the server job moved"; bad=0; sleep 20; continue
    fi
  fi
  t=$(curl -s -m 10 -o /dev/null -w '%{http_code} %{time_total}' http://127.0.0.1:31800/v1/models)
  code=${t%% *} secs=${t##* }
  if [ "$code" = 000 ] || awk -v s="$secs" 'BEGIN { exit !(s > 5) }'; then
    bad=$((bad + 1)); echo "$(date '+%F %T') slow or down: $t (in a row: $bad)"
  else
    bad=0
  fi
  if [ "$bad" -ge 3 ]; then
    if [ "$mode" = auto ]; then
      n=$(running_node); last_look=$(date +%s)
      if [ -z "$n" ]; then
        echo "$(date '+%F %T') no running ba-qwen4 job yet; waiting"; bad=0; sleep 60; continue
      fi
      node=$n
    fi
    restart "$node" "3 slow checks"
    bad=0; sleep 20
  fi
  [ $((now - last_beat)) -ge 3600 ] && { echo "$(date '+%F %T') ok: $t"; last_beat=$now; }
  sleep 60
done
echo "$(date '+%F %T') chain $chain ended; watchdog stops"
