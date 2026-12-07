#!/bin/bash
# On the laptop, with the Harvard VPN up (assignment5/tools/vpn.sh): forward 127.0.0.1:31800 to the project's model server
# on the cluster (deploy/cluster/serve_job.sh, port 30000 on its GPU node), reopening it if it drops. Local port 31800,
# not 30000: BenchAnalyst refuses port 30000 (the course's Assignment 4 relay). Ctrl-c closes it.
#   bash deploy/cluster/tunnel.sh [NODE]     # NODE: the node of the running ba-* server job (looked up when omitted)
set -u
node=${1:-}
if [ -z "$node" ]; then
  node=$(ssh -o BatchMode=yes -o ConnectTimeout=15 cs2680 "squeue -h -u \$USER -t R -o '%j %N'" | awk '$1 ~ /^ba-/ {print $2}' | head -1)
  [ -n "$node" ] || { echo "no running ba-* server job; pass NODE" >&2; exit 1; }
fi
echo "server node: $node"
caffeinate -ims -w $$ &
# ssh runs in the background and the loop waits on it, so a TERM (pkill) is handled at once (bash defers a trap
# while a foreground child runs, which kept a stale tunnel holding the port); the trap stops only this script's
# own children, never its process group (that is usually the chain script that started the tunnel).
trap 'trap - INT TERM; kill $(jobs -p) 2>/dev/null; exit 0' INT TERM
while true; do
  echo "$(date +%T) 127.0.0.1:31800 -> $node:30000: open"
  # -C: the path runs through the course VPN's ocproxy (userspace TCP, ~250 KB/s); agent requests resend the whole
  # conversation as JSON, which compresses several-fold. Uncompressed, 7 concurrent runs collapsed it to ~3 KB/s.
  ssh -N -C -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -o BatchMode=yes \
    -L 127.0.0.1:31800:"$node":30000 cs2680 &
  wait $!
  echo "$(date +%T) closed (exit $?), reopening in 5 s"
  sleep 5 & wait $!
done
