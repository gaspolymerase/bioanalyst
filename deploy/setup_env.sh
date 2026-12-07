#!/usr/bin/env bash
# Set up BenchAnalyst's Python environment from the committed lock: exactly the locked versions, every extra.
#
#   deploy/setup_env.sh                       project/.venv (where the desktop app and the docs look first)
#   deploy/setup_env.sh ~/.benchanalyst/venv  an environment outside the repository (the app looks there too)
#   deploy/setup_env.sh --dry-run [DIR]       show what uv would install, change nothing
#
# It checks first that uv.lock still matches pyproject.toml (uv lock --check) and stops if not: a lock that drifted
# from the pins is fixed on purpose (uv lock), never by this script. Then `uv sync --frozen --all-extras` installs from
# the lock alone (no resolution), and `benchanalyst env` prints the result (the lock's sha256 and whether the installed
# set matches it). uv sync is exact: packages the lock does not list are removed from that environment.
set -euo pipefail

dry=()
if [[ "${1:-}" == "--dry-run" ]]; then dry=(--dry-run); shift; fi
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"          # project/
env_dir="${1:-}"

command -v uv >/dev/null || { echo "uv is not installed: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }

echo "Checking that uv.lock matches pyproject.toml ..."
if ! uv lock --check --project "$here"; then
  echo "uv.lock does not match pyproject.toml: nothing was installed. Update the lock on purpose (uv lock) first." >&2
  exit 2
fi

if [[ -n "$env_dir" ]]; then
  env_dir="${env_dir/#\~/$HOME}"
  echo "Installing the locked environment into $env_dir ..."
  UV_PROJECT_ENVIRONMENT="$env_dir" uv sync --frozen --all-extras --project "$here" ${dry[@]+"${dry[@]}"}
  py="$env_dir/bin/python"
else
  echo "Installing the locked environment into $here/.venv ..."
  uv sync --frozen --all-extras --project "$here" ${dry[@]+"${dry[@]}"}
  py="$here/.venv/bin/python"
fi

if [[ ${#dry[@]} -eq 0 ]]; then
  (cd "$here" && "$py" -m benchanalyst.cli env)
fi
