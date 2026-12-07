#!/bin/sh
# Claude Code (headless) on the shared task: the "Claude data analysis" baseline.
# Runs on the local machine with the user's Claude Code login, not the course API.
# The run directory holds only the FCS files and task.md; the expert labels are
# not on this machine. The prompt is task.md as written, nothing added but where
# the files are.
#
# Usage: run_claude_code.sh <task dir> <run dir> <python venv dir>
set -eu
task=$1 run=$2 venv=$3
rm -rf "$run" && mkdir -p "$run" && cp "$task"/* "$run"/
cd "$run"
start=$(date +%s)
PATH="$venv/bin:$PATH" claude -p "$(cat task.md)

The files are in the current directory." \
  --output-format stream-json --verbose --max-turns 60 \
  --permission-mode acceptEdits --allowedTools "Bash,Read,Write,Edit,Glob,Grep" \
  > trajectory.jsonl 2> stderr.txt || true
echo "{\"wall_s\": $(( $(date +%s) - start ))}" > meta.json
