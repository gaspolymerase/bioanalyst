#!/bin/bash
# On ca5090: the vLLM image and the candidate checkpoints for the project's model choice (2026-11-19), into
# ~/benchanalyst-serve/models/<name>. The revisions are the ones Assignment 5 pinned and verified on the cluster.
# Run in tmux:  tmux new -d -s bafetch "bash ~/benchanalyst-serve/fetch_models.sh"
cd ~/benchanalyst-serve
docker pull -q vllm/vllm-openai:v0.31.0 > logs/pull.log 2>&1 &
while read -r repo sha name; do
  bash hfget.sh "$repo" "$sha" "models/$name" > "logs/hfget-$name.log" 2>&1 &
done <<'L'
nvidia/Qwen3.6-35B-A3B-NVFP4 1355db6a052410cfd62085d94b58866fd0f2c3c5 qwen3.6-35b-a3b-nvfp4
ornith-ai/Ornith-1.5-35B-A3B-NVFP4 94e431d9cc47 ornith-1.5-35b-a3b-nvfp4
nvidia/Qwen3.8-27B-NVFP4 482ca0f38322 qwen3.8-27b-nvfp4
L
wait
echo "fetch done $(date -Is)" >> logs/fetch.log
