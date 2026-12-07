#!/bin/bash
# One-time setup on the demo laptop (macOS). Needs internet once (about 1-2 GB of Python packages); run it the night
# before, not at the venue.   ./setup.sh
set -euo pipefail
KIT="$(cd "$(dirname "$0")" && pwd)"
if ! command -v uv >/dev/null 2>&1; then
  if [ -x "$HOME/.local/bin/uv" ]; then export PATH="$HOME/.local/bin:$PATH"
  else
    echo "uv (the Python package manager BenchAnalyst uses) is not installed."
    read -r -p "Install it now from https://astral.sh/uv? [y/N] " ok
    [ "$ok" = y ] || [ "$ok" = Y ] || { echo "stopped; install uv and rerun"; exit 1; }
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
  fi
fi
mkdir -p "$KIT/benchanalyst"
tar -xzf "$KIT/benchanalyst-code.tar.gz" -C "$KIT/benchanalyst"
cd "$KIT/benchanalyst/project"
echo "installing the exact package versions of uv.lock (Python 3.13 is fetched by uv if needed)..."
uv sync --frozen --all-extras
"$KIT/benchanalyst/project/.venv/bin/python" "$KIT/relocate.py"
"$KIT/benchanalyst/project/.venv/bin/benchanalyst" env | head -5
echo
echo "Setup done. Start the app with:  $KIT/start.sh"
