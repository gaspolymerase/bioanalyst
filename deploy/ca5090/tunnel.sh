#!/bin/bash
# On the laptop: keep 127.0.0.1:31800 forwarded to the model server on ca5090 (deploy/ca5090/serve.sh, box port 31810),
# reopening it when it drops, and keep the laptop awake. Fetches the server's key once into ~/.benchanalyst_ca5090_key.
#   nohup bash deploy/ca5090/tunnel.sh > deploy/ca5090/tunnel.log 2>&1 &
[ -s ~/.benchanalyst_ca5090_key ] || { (umask 077; ssh ca5090 cat benchanalyst-serve/key > ~/.benchanalyst_ca5090_key); }
caffeinate -ims -w $$ &
trap 'trap - INT TERM; kill 0' INT TERM
while true; do
  ssh -N -o BatchMode=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
    -L 127.0.0.1:31800:127.0.0.1:31810 ca5090
  echo "$(date '+%F %T') tunnel closed (exit $?), reopening in 5 s"; sleep 5
done
