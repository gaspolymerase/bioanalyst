#!/bin/sh
# Claude Code (headless) on the shared task: the "Claude data analysis" baseline.
# Runs on the local machine with the user's Claude Code login, not the course API.
# The run directory holds only the task's files and task.md; the expert labels are
# not on this machine. The prompt is task.md as written, nothing added but where
# the files are.
#
# Usage: run_claude_code.sh <task dir> <run dir> <python venv dir>
#
# With no CC_* variable set this is the eval-v1.1 runner. Round 4 (eval/CONFIRMATORY-4.md) sets:
#   CC_MODEL=claude-sonnet-5-5   --model
#   CC_EFFORT=high               --effort
#   CC_ISOLATED=1                --setting-sources "" (none of the user's settings, hooks, plugins, MCP servers or
#                                instructions) and --disallowedTools "WebSearch WebFetch" (no web search)
# and writes the CLI's version into the run directory (cli_version.txt).
set -eu
task=$1 run=$2 venv=$3
rm -rf "$run" && mkdir -p "$run" && cp "$task"/* "$run"/
cd "$run"
set --
if [ -n "${CC_MODEL:-}" ]; then set -- "$@" --model "$CC_MODEL"; fi
if [ -n "${CC_EFFORT:-}" ]; then set -- "$@" --effort "$CC_EFFORT"; fi
if [ -n "${CC_ISOLATED:-}" ]; then set -- "$@" --setting-sources "" --disallowedTools "WebSearch WebFetch"; fi
version=$(claude --version 2>&1 || true)
start=$(date +%s)
PATH="$venv/bin:$PATH" claude -p "$(cat task.md)

The files are in the current directory." \
  --output-format stream-json --verbose --max-turns 60 \
  --permission-mode acceptEdits --allowedTools "Bash,Read,Write,Edit,Glob,Grep" "$@" \
  > trajectory.jsonl 2> stderr.txt || true
echo "{\"wall_s\": $(( $(date +%s) - start ))}" > meta.json
echo "$version" > cli_version.txt   # after the run, so it is not among the files Claude Code sees
