#!/bin/bash
#SBATCH -p gpu-g7-reserved
#SBATCH --gres=gpu:rtxpro4500:1
#SBATCH -c 8
#SBATCH --mem=28G
#SBATCH -t 23:00:00
#SBATCH -J ba-basalt-serve
#SBATCH -o /shared/home/%u/benchanalyst/runs/basalt-serve-%j.out
# Qwen3.8-27B served by Basalt v0.5.7 (its QUASAR NVFP4 pack) for a measured arm: one slot (131,072 tokens per request),
# served as cs2680-model on port 30000 with ~/a4/serve.key (as serve_job.sh), so the laptop tunnel and the suites work
# unchanged. Basalt is a copy in ~/benchanalyst/basalt whose binaries load a bundled glibc 2.39 (the nodes have 2.34).
#   sbatch ~/benchanalyst/basalt_serve_job.sh
set -u
W=~/benchanalyst; out=$W/runs/basalt-serve-$SLURM_JOB_ID; mkdir -p "$out"
B=$W/basalt/basalt-v0.5.7-linux-x64
M=$HOME/a5/basalt/models/Qwen3.8-27B-QUASAR-NVFP4.basalt
echo "$(date +%T) node $(hostname) model $M" | tee "$out/status"
cat > "$out/basalt_cfg.json" <<CFG
{"version": 2, "models": [{"model": "$M", "alias": "cs2680-model", "gpu": "0", "max-context": 131072, "kv": "nvfp4",
  "parallel": 1}], "server": {"host": "0.0.0.0", "port": 30000}}
CFG
cd $B && exec ./bin/basalt serve --config "$out/basalt_cfg.json" --api-key-file ~/a4/serve.key > "$out/server.log" 2>&1
