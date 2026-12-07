#!/bin/bash
# On ca5090: serve one of the project's candidate models on the box's RTX 5090 with vLLM 0.31.0 in Docker
# (eval/MODELCHOICE.md). Listens on the box's 127.0.0.1:31810 only; the laptop reaches it through
# deploy/ca5090/tunnel.sh. Never touches the course cluster or Assignment 5's ports (30000-30003).
#   bash ~/benchanalyst-serve/serve.sh start NAME    # NAME: a folder under ~/benchanalyst-serve/models
#   bash ~/benchanalyst-serve/serve.sh stop | status
# The API key is ~/benchanalyst-serve/key (made once, mode 600, never printed).
set -u
S=~/benchanalyst-serve; C=benchanalyst-vllm; IMG=vllm/vllm-openai:v0.31.0; PORT=31810
[ -s $S/key ] || { umask 077; openssl rand -hex 24 > $S/key; }
up() { curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $(cat $S/key)" http://127.0.0.1:$PORT/v1/models; }
case ${1:-} in
start)
  name=${2:?usage: serve.sh start NAME}
  [ -s "$S/models/$name/.source" ] || { echo "no finished download at $S/models/$name"; exit 1; }
  docker rm -f $C >/dev/null 2>&1
  extra=()
  # Qwen3.8-27B: no vision tower (A5: memory); at most 64 sequences (the default 256 needs more mamba cache blocks than
  # the 5090 leaves: 178; the suites send one request at a time); its MTP head as a lossless draft (A5: 74% accepted,
  # 1.5-2x faster for one request); 98,304 tokens max (one 131k request needs 4.6 GiB of KV, 3.8 free; BenchAnalyst
  # uses at most 65,536 of context plus 16,384 of output).
  case $name in qwen3.8-27b-nvfp4) extra=(--language-model-only --max-num-seqs 64 --max-model-len 98304
    --speculative-config "'{\"method\":\"qwen3_5_mtp\",\"num_speculative_tokens\":2}'") ;; esac
  docker run -d --name $C --device nvidia.com/gpu=all --ipc=host -p 127.0.0.1:$PORT:8000 \
    -v "$S/models/$name:/model:ro" -v "$S/key:/key:ro" --entrypoint bash $IMG -c \
    "exec vllm serve /model --served-model-name $name --api-key \$(cat /key) --host 0.0.0.0 --port 8000 \
     --max-model-len 131072 --gpu-memory-utilization 0.90 --kv-cache-dtype fp8 --mamba-ssm-cache-dtype bfloat16 \
     --enable-prefix-caching --reasoning-parser qwen3 --enable-auto-tool-choice --tool-call-parser qwen3_coder \
     ${extra[*]}" >/dev/null || exit 1
  echo "$(date -Is) start $name ($(cat "$S/models/$name/.source"))" >> $S/logs/serve.log
  for i in $(seq 1 120); do
    [ "$(up)" = 200 ] && { echo "$(date -Is) ready $name" | tee -a $S/logs/serve.log; exit 0; }
    docker ps -q -f name=$C | grep -q . || { echo "server exited:"; docker logs --tail 30 $C; exit 1; }
    sleep 10
  done
  echo "not ready after 20 min"; docker logs --tail 30 $C; exit 1 ;;
stop)   docker rm -f $C >/dev/null 2>&1; echo "$(date -Is) stop" >> $S/logs/serve.log ;;
status) docker ps -f name=$C --format '{{.Status}}'; echo "endpoint: $(up)" ;;
*) echo "usage: serve.sh start NAME | stop | status"; exit 2 ;;
esac
