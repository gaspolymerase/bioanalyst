#!/bin/bash
#SBATCH -p gpu-g7-reserved
#SBATCH --gres=gpu:rtxpro4500:1
#SBATCH -c 8
#SBATCH --mem=28G
#SBATCH -t 23:00:00
#SBATCH -J ba-qwen36
#SBATCH -o /shared/home/%u/benchanalyst/runs/job-%j.out
# The BenchAnalyst final project's model server on the course cluster (one GPU; the course allows one at a time):
# Qwen3.6-35B-A3B NVFP4 from the course catalog, stock vLLM 0.31.0 (VLLM_SRC points nowhere, so none of Assignment 5's
# engine changes apply), the project's flags, served as cs2680-model on port 30000 with ~/a4/serve.key.
#   sbatch ~/benchanalyst/serve_job.sh      then on the laptop: bash deploy/cluster/tunnel.sh
set -u
export A5=/shared/courseSharedFolders/176914outer/176914/a5 ENGINE=vllm
# Another model: sbatch -J ba-qwen38 --export=ALL,MODEL=<a5-models folder>,FLAGS_FILE=<flags> serve_job.sh
export MODEL=${MODEL:-nvidia/Qwen3.6-35B-A3B-NVFP4@1355db6a052410cfd62085d94b58866fd0f2c3c5}
export FLAGS_FILE=${FLAGS_FILE:-$HOME/benchanalyst/flags-qwen3.6.txt} VLLM_SRC=/nonexistent-stock-vllm
out=$HOME/benchanalyst/runs/$SLURM_JOB_ID; mkdir -p "$out"
cp "$FLAGS_FILE" "$out/flags.txt"
echo "$(date +%T) node $(hostname) model $MODEL" | tee "$out/status"
bash "$A5/bin/setup.sh" --vllm > "$out/setup.log" 2>&1 || { echo "$(date +%T) setup.sh failed" | tee -a "$out/status"; exit 1; }
echo "$(date +%T) setup done; starting the server" | tee -a "$out/status"
export SERVE_KEY=$(cat ~/a4/serve.key)
trap 'bash "$A5/bin/cleanup.sh" > "$out/cleanup.log" 2>&1' EXIT
bash "$A5/bin/serve.sh" > "$out/server.log" 2>&1
echo "$(date +%T) server exited ($?)" | tee -a "$out/status"
