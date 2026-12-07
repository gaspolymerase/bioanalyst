#!/bin/bash
# Resume the ca5090 work after its planned shutdown (2026-11-21 night, back ~10:00 ET Nov 22): wait until after NOT_BEFORE
# and until ca5090 answers with its GPU and model folders, restart the Qwen3.6 server, and run the Qwen3.6 chain's
# remaining stages (lab-chat repeat 3, Biomni). Its "main chain done" line then starts the queued v1.2 check
# (eval/v12_devcheck_chain.sh), which serves its own models.
#   nohup caffeinate -ims bash eval/resume_after_ca5090.sh >> eval/results/2026-11-21-qwen3.6-ca5090/resume.log 2>&1 &
set -u
here=$(cd "$(dirname "$0")/.." && pwd)
out=$here/eval/results/2026-11-21-qwen3.6-ca5090
not_before=${NOT_BEFORE:-"2026-11-22 10:00"}
nb=$(date -j -f "%Y-%m-%d %H:%M" "$not_before" +%s)
echo "$(date '+%F %T') waiting until $not_before ET and for ca5090"
while [ "$(date +%s)" -lt "$nb" ]; do sleep 300; done
until ssh -o ConnectTimeout=10 -o BatchMode=yes ca5090 \
      'nvidia-smi >/dev/null && test -s benchanalyst-serve/models/qwen3.6-35b-a3b-nvfp4/.source && docker info >/dev/null' 2>/dev/null; do
  sleep 300
done
echo "$(date '+%F %T') ca5090 is back"
pgrep -f "deploy/ca5090/tunnel.sh" >/dev/null || { nohup bash "$here/deploy/ca5090/tunnel.sh" >> "$here/deploy/ca5090/tunnel.log" 2>&1 & }
for try in 1 2 3; do
  ssh -o BatchMode=yes ca5090 "bash benchanalyst-serve/serve.sh start qwen3.6-35b-a3b-nvfp4" && break
  echo "$(date '+%F %T') server start failed (try $try); waiting 10 min"; sleep 600
done
echo "$(date '+%F %T') resumed after the ca5090 shutdown" >> "$out/chain.log"
bash "$here/eval/ca5090_main_chain.sh" "$out" kbchat_resume biomni >> "$out/chain.log" 2>&1
echo "$(date '+%F %T') resume done"
