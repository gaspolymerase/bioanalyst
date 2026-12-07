# source deploy/ca5090_env.sh [NAME]: point BenchAnalyst and the baselines at the model on ca5090's RTX 5090
# (deploy/ca5090/serve.sh, through deploy/ca5090/tunnel.sh). NAME is the served model (default: whatever is up).
# The key is read from ~/.benchanalyst_ca5090_key; never printed.
export BENCHANALYST_BASE_URL=http://127.0.0.1:31800/v1
export BENCHANALYST_API_KEY=$(cat ~/.benchanalyst_ca5090_key)
export BENCHANALYST_MODEL=${1:-$(curl -s -m 10 -H "Authorization: Bearer $BENCHANALYST_API_KEY" $BENCHANALYST_BASE_URL/models \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"][0]["id"])' 2>/dev/null)}
