# Sourced by the suite runners. A dropped tunnel or VPN makes every remaining run fail in about 3 s with a
# connection error, so one short outage used to burn through a whole queue (2026-11-30, 04:18: 103 runs lost).
# wait_endpoint holds the queue until the model answers again; conn_failed tells a run that died on the connection
# (an infrastructure failure, re-run under the protocol) from one that ended for any other reason (kept as is).
wait_endpoint() {   # waits up to ENDPOINT_WAIT_S (default 2 h) for /models to answer 200
  local waited=0 limit=${ENDPOINT_WAIT_S:-7200}
  until [ "$(curl -s -m 8 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer ${BENCHANALYST_API_KEY:-none}" \
        "$BENCHANALYST_BASE_URL/models")" = 200 ]; do
    [ $waited -eq 0 ] && echo "$(date '+%F %T') endpoint not answering; holding the queue"
    [ $waited -ge "$limit" ] && { echo "$(date '+%F %T') endpoint down for ${limit}s; stopping"; exit 3; }
    sleep 30; waited=$((waited + 30))
  done
  [ $waited -gt 0 ] && echo "$(date '+%F %T') endpoint back after ${waited}s"
  return 0
}
conn_failed() {     # run dir: did it stop on a connection error?
  local run=$1
  grep -qs 'APIConnectionError\|OpenAIConnectionError' "$run/meta.json" && return 0
  head -c 200 "$run/report.md" 2>/dev/null | grep -q 'ConnectionError' && return 0
  return 1
}
set_aside() {       # run dir, results root: move a connection-failed run (and its log) out of the way
  local run=$1 root=$2 dest
  dest=$root/infra_failed_conn/$(basename "$(dirname "$run")")
  mkdir -p "$dest"
  mv "$run" "$dest/$(basename "$run").$(date +%s)"
  [ -f "$run.log" ] && mv "$run.log" "$dest/"
  echo "$(date '+%F %T') connection failure set aside: $run"
}
