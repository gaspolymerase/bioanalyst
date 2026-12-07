#!/bin/bash
# Start BenchAnalyst on the demo kit and open it in the browser.   ./start.sh      (Ctrl-c stops it)
# With the model: first the VPN and the tunnel (README.md, "Live analyses"); without them, every finished analysis,
# its figures, the number tracing and gate dragging still work.
set -u
KIT="$(cd "$(dirname "$0")" && pwd)"
APP="$KIT/benchanalyst/project"
PORT=${PORT:-8765}
[ -x "$APP/.venv/bin/benchanalyst" ] || { echo "run $KIT/setup.sh first"; exit 1; }
"$APP/.venv/bin/python" "$KIT/relocate.py"
# The model, in this order: what BENCHANALYST_BASE_URL / BENCHANALYST_MODEL already say; the course cluster (VPN, key,
# tunnel: README section 2); Ollama on this laptop (README section 2b); else offline.
pick=""
if [ -n "${BENCHANALYST_BASE_URL:-}" ]; then
  pick="as set: $BENCHANALYST_BASE_URL (${BENCHANALYST_MODEL:-?})"
elif [ -f "$HOME/.benchanalyst_cluster_key" ]; then
  source "$APP/deploy/cluster_env.sh"
  if "$APP/.venv/bin/benchanalyst" check-endpoint >/dev/null 2>&1; then pick="course cluster ($BENCHANALYST_MODEL)"
  elif curl -s -m 3 http://127.0.0.1:11434/api/tags 2>/dev/null | grep -q '"name"'; then
    unset BENCHANALYST_BASE_URL BENCHANALYST_MODEL BENCHANALYST_API_KEY      # Ollama below
  else
    # kept even though it does not answer yet: a tunnel opened after the app still reaches it
    pick="course cluster ($BENCHANALYST_MODEL), not answering yet: open the VPN and the tunnel; no restart needed"
  fi
fi
if [ -z "$pick" ] && curl -s -m 3 http://127.0.0.1:11434/api/tags 2>/dev/null | grep -q '"name"'; then
  export BENCHANALYST_BASE_URL=http://127.0.0.1:11434/v1 BENCHANALYST_API_KEY=ollama
  export BENCHANALYST_MODEL=${OLLAMA_MODEL:-$(curl -s http://127.0.0.1:11434/api/tags | "$APP/.venv/bin/python" -c "
import json, sys
names = [m['name'] for m in json.load(sys.stdin).get('models', [])]
print(next((n for n in names if n.startswith('qwen')), names[0] if names else ''))")}
  pick="Ollama on this laptop ($BENCHANALYST_MODEL)"
fi
echo "model: ${pick:-none reachable, so offline (finished analyses, figures, tracing and gates still work)}"
if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "port $PORT is busy; run PORT=8766 $0"; exit 1
fi
# matplotlib's font cache, built once with the app's macOS 27 guard (benchanalyst/__init__.py), so no figure step builds
# it without the guard
(cd "$KIT/home" && "$APP/.venv/bin/python" -c "import benchanalyst, matplotlib.font_manager") || echo "matplotlib: font cache not built"
"$APP/.venv/bin/benchanalyst" web --home "$KIT/home" --port "$PORT" &
srv=$!
trap 'kill $srv 2>/dev/null; exit 0' INT TERM
for i in $(seq 1 60); do curl -s -o /dev/null "http://127.0.0.1:$PORT/api/projects" && break; sleep 1; done
if ! curl -s "http://127.0.0.1:$PORT/api/projects" | grep -q "BenchAnalyst demo"; then
  curl -s -X POST "http://127.0.0.1:$PORT/api/projects" -H 'Content-Type: application/json' \
    -d "{\"path\": \"$KIT/data\", \"name\": \"BenchAnalyst demo (published data)\"}" > /dev/null
fi
# link each experiment to the analyses already in its BenchAnalyst/ folder (the app does this when an experiment is first
# opened; doing it here makes the project page count them from the start)
"$APP/.venv/bin/python" - "$PORT" <<'PY'
import json, sys, urllib.request
u = f"http://127.0.0.1:{sys.argv[1]}"
get = lambda p: json.loads(urllib.request.urlopen(u + p, timeout=30).read())
for r in get("/api/projects")["projects"]:
    for e in get(f"/api/projects/{r['id']}")["experiments"]:
        get(f"/api/library/experiments/{e['id']}/log")
PY
open "http://127.0.0.1:$PORT/app/"
echo "BenchAnalyst is at http://127.0.0.1:$PORT/app/  (Ctrl-c here stops it)"
wait $srv
