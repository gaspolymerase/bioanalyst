#!/bin/bash
# On the course HPC, inside the GPU job's screen session "work" (deploy/hpc_serve.sh starts it):
# BenchAnalyst's main model, Qwen3.6-35B-A3B (the course's NVFP4 checkpoint, served as
# qwen3.6-35b-a3b-fp4), on the course's SGLang v0.5.20 with no changes and the course's basic flags
# ($A4/basic-sglang-flags.txt), not any A4 submission's tuned flags. Port 30000 on the node.
#   bash ~/benchanalyst/serve-basic.sh NAME      # console: ~/benchanalyst/serve-NAME.console
name=${1:?usage: serve-basic.sh NAME}
export A4=/shared/courseSharedFolders/176914outer/176914/a4 ENGINE=sglang SERVE_KEY=$(cat ~/a4/serve.key)
con=~/benchanalyst/serve-$name.console
bash "$A4/bin/setup.sh" > ~/benchanalyst/setup-$name.log 2>&1 || { echo "setup failed (see setup-$name.log)" > "$con"; exit 1; }
FLAGS_FILE=$A4/basic-sglang-flags.txt bash ~/a4/tools/serve_for_run.sh "$name" > "$con" 2>&1
