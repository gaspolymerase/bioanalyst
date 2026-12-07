#!/bin/bash
# Double-click in Finder (with the Harvard VPN on): opens the tunnel from this laptop to the BenchAnalyst model on the
# course cluster (127.0.0.1:31800 -> the GPU node's port 30000). It reopens the tunnel if it drops, and follows the
# server to a new node when one ba-qwen4 job hands over to the next (one at a time). It keeps the Mac awake while open.
# Leave this window open; close it (or Ctrl-C) to stop the tunnel.
caffeinate -ims -w $$ &
lookup() { ssh -o ConnectTimeout=20 cs2680 "squeue -h -u \$USER -t R -o '%j %N'" 2>/dev/null | awk '$1=="ba-qwen4"{print $2}' | head -1; }
trap 'kill $(jobs -p) 2>/dev/null; exit 0' INT TERM
echo "Looking up the GPU node of the ba-qwen4 job on the course cluster..."
while true; do
  node=$(lookup)
  if [ -z "$node" ]; then
    echo "$(date +%T) no running ba-qwen4 job visible (VPN off, or the next job still starting). Retrying in 30 s"
    sleep 30; continue
  fi
  echo "$(date +%T) GPU node: $node. Tunnel open; leave this window open (the app reaches the model through it)."
  ssh -N -C -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
      -L 127.0.0.1:31800:"$node":30000 cs2680 &
  tun=$!
  while kill -0 $tun 2>/dev/null; do          # every 2 minutes: has the server moved to another node?
    sleep 120
    now=$(lookup)
    if [ -n "$now" ] && [ "$now" != "$node" ]; then
      echo "$(date +%T) the server moved to $now; switching the tunnel"
      kill $tun 2>/dev/null
    fi
  done
  wait $tun 2>/dev/null
  echo "$(date +%T) tunnel closed; reopening in 5 s"
  sleep 5
done
