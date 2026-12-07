#!/bin/bash
# On the laptop: the whole model choice (eval/MODELCHOICE.md). For each candidate in turn: wait for its download on
# ca5090, serve it (deploy/ca5090/serve.sh), run eval/model_choice_suite.sh, stop it. Needs deploy/ca5090/tunnel.sh up.
#   nohup caffeinate -ims bash eval/model_choice_chain.sh OUT [NAME...] >> OUT/chain.log 2>&1 &
set -u
out=${1:?usage: model_choice_chain.sh OUT [NAME...]}; shift
here=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "$out"
for name in ${@:-qwen3.6-35b-a3b-nvfp4 ornith-1.5-35b-a3b-nvfp4 qwen3.8-27b-nvfp4}; do
  echo "$(date '+%F %T') == $name: waiting for its download and the vLLM image"
  until ssh -o BatchMode=yes ca5090 "test -s benchanalyst-serve/models/$name/.source && docker image inspect vllm/vllm-openai:v0.31.0 >/dev/null 2>&1"; do
    sleep 60
  done
  echo "$(date '+%F %T') == $name: starting the server"
  ssh -o BatchMode=yes ca5090 "bash benchanalyst-serve/serve.sh start $name" || { echo "server for $name failed; skipping"; continue; }
  bash "$here/eval/model_choice_suite.sh" "$out"
  ssh -o BatchMode=yes ca5090 "bash benchanalyst-serve/serve.sh stop"
done
echo "$(date '+%F %T') model choice chain done"
