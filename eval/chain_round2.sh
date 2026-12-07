#!/bin/bash
# Round 2 of the confirmatory comparison (eval/CONFIRMATORY-2.md), local arms. After the v1.6 development check:
#   1. its chain ends in a bare `wait`, which also waits for the tunnel it started; once its two suites are done, stop
#      that tunnel's loop with SIGKILL (no trap runs, so the chain itself is not hit) so the chain writes choice.json;
#   2. apply the registered rule's result: BA = eval-v1.6 (tag eval-v1.6 = eval-v1.6-rc1, local) or eval-v1.5; the
#      version is appended to PROTOCOL.md (committed later by hand) before any round-2 run;
#   3. if the Qwen3.6 job has under 20 h left, replace it with a fresh one (23 h limit) and move the tunnel;
#   4. run BA, SB (eval-v1.2, SANDBOX_CAP_S=2700) and BI (Biomni 0.0.8) on the 10 round-2 scRNA sets and 12 donors,
#      3 runs each, as six parallel streams (each arm: scRNA and SEA-AD) on the same server, so all arms share the load.
# The CC arm runs separately on the laptop. Stops before the analysis.
#   nohup caffeinate -ims bash eval/chain_round2.sh >> eval/results/2026-12-03-confirmatory-r2/local_chain.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
log() { echo "$(date '+%F %T') $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }
DEV=eval/results/2026-12-02-v1.6-devcheck
OUT=eval/results/2026-12-03-confirmatory-r2
export SCRNA="r2_crc_epithelial r2_retina_adult r2_muscle_vascular r2_medulla_sensory r2_forebrain_organoid r2_heart_infarct r2_tendon_hamstring r2_eye_nonneuronal r2_airway r2_kidney_normal"
export DONORS="H19.33.004 H20.33.016 H20.33.026 H21.33.036 H20.33.004 H20.33.024 H20.33.025 H21.33.012 H20.33.019 H20.33.017 H21.33.028 H21.33.023"
mkdir -p "$OUT"

# 1. the development check
log "waiting for the development-check runs"
while pgrep -f "heldout_v12_suite.sh $DEV" > /dev/null; do sleep 60; done
n_done=$(ls $DEV/v16rc1/scrna/*/meta.json $DEV/v16rc1/seaad/*/meta.json 2>/dev/null | wc -l | tr -d ' ')
log "development-check suites ended with $n_done of 33 runs finished"
[ "$n_done" -ge 33 ] || { log "fewer than 33 runs: not applying the rule automatically (look first)"; exit 1; }
if [ ! -s $DEV/choice.json ]; then
  for p in $(pgrep -f "deploy/cluster/tunnel.sh"); do
    parent=$(ps -o ppid= -p "$p" | tr -d ' ')
    if ps -o command= -p "$parent" | grep -q chain_v16_devcheck; then
      kill -9 "$p" && log "stopped the development check's tunnel loop ($p; its ssh keeps the forward) so its chain can finish"
    fi
  done
fi
for i in $(seq 90); do [ -s $DEV/choice.json ] && break; sleep 10; done
[ -s $DEV/choice.json ] || { log "no choice.json after 15 min: stop"; exit 1; }

# 2. the version, by the registered rule
version=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' $DEV/choice.json)
case $version in
  eval-v1.6) BA_ROOT=$HOME/Code/cs2680-eval-v1.6-rc1/project
             git rev-parse -q --verify refs/tags/eval-v1.6 > /dev/null || git tag eval-v1.6 eval-v1.6-rc1 ;;
  eval-v1.5) BA_ROOT=$HOME/Code/cs2680-eval-v1.5-rc1/project ;;
  *) log "unknown version '$version': stop"; exit 1 ;;
esac
want=$(git rev-parse "$version^{commit}"); have=$(git -C "$BA_ROOT" rev-parse HEAD)
[ "$want" = "$have" ] || { log "checkout $BA_ROOT is at $have, not $version ($want): stop"; exit 1; }
"$BA_ROOT/.venv/bin/python" -c "import igraph, leidenalg" 2>/dev/null || { log "BA environment lacks igraph/leidenalg: stop"; exit 1; }
[ -x "$HOME/Code/cs2680-eval-v1.2/project/.venv/bin/python" ] || { log "SB environment missing: stop"; exit 1; }
[ -x "$HOME/Code/cs2680-scratch/venv-biomni-full/bin/python" ] || { log "Biomni environment missing: stop"; exit 1; }
echo "$version ($BA_ROOT; $(git -C "$BA_ROOT" rev-parse --short HEAD))" > "$OUT/ba_tag.txt"
python3 - "$DEV/choice.json" "$version" "$(git rev-parse --short "$version^{commit}")" >> PROTOCOL.md <<'EOF'
import json, sys, time
ch, version, sha = json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3]
v, r, ok = ch["v16rc1"], ch["rc1_round1"], ch["passes"]
yn = lambda b: "passes" if b else "fails"
print(f"- {time.strftime('%Y-%m-%d, %H:%M')} ET, round-2 BenchAnalyst version by the registered rule "
      f"(`eval/CONFIRMATORY-2.md`; `{sys.argv[1]}`): eval-v1.6-rc1 vs eval-v1.4-rc1's round-1 runs on the same 5 sets / 6 "
      f"donors, Qwen3.6, 3 runs each: mean ARI {v['ari']} vs {r['ari']} ({yn(ok['ari'])} >= rc1 - 0.02), mean SEA-AD error "
      f"{v['error']} vs {r['error']} ({yn(ok['error'])} <= rc1 + 0.05), completion over 33 runs {v['completion']} vs "
      f"{r['completion']} ({yn(ok['completion'])} >= rc1). **BA = {version}** ({sha}"
      + (", tag eval-v1.6 = eval-v1.6-rc1, local" if version == "eval-v1.6" else "") + "). Written by "
      "`eval/chain_round2.sh` from choice.json before the first round-2 run.")
EOF
log "version: $version -> BA from $BA_ROOT (PROTOCOL.md line appended)"

# 3. a server job with enough time left for the round
job=$(c 'squeue -h -u $USER -n ba-qwen36 -t R -o %i' | head -1)
left_h=$(c "squeue -h -j $job -o %L" 2>/dev/null | python3 -c '
import sys
s = sys.stdin.read().strip() or "0:0"
d, _, hms = s.rpartition("-")
p = [int(x) for x in hms.split(":")]
while len(p) < 3: p.insert(0, 0)
print(int(d or 0) * 24 + p[0] + p[1] / 60)')
log "Qwen3.6 job ${job:-none}: ${left_h} h left"
if [ -z "$job" ] || python3 -c "import sys; sys.exit(0 if float('$left_h') < 20 else 1)"; then
  c 'for j in $(squeue -h -u $USER -o %i); do scancel $j; done; for i in $(seq 60); do squeue -h -u $USER | grep -q . || exit 0; sleep 10; done; exit 1' \
    || { log "could not release the GPU"; exit 1; }
  job=$(c 'cd ~/benchanalyst && sbatch --parsable -J ba-qwen36 serve_job.sh') || { log "sbatch failed"; exit 1; }
  log "new Qwen3.6 job $job submitted"
fi
node=""; for i in $(seq 160); do node=$(c "squeue -h -j $job -t R -o %N") && [ -n "$node" ] && break; sleep 15; done
[ -n "$node" ] || { log "job $job did not start"; exit 1; }
# tunnel loops started before the tunnel.sh fix keep the old trap: stop them with SIGKILL, then their ssh children
for p in $(pgrep -f "deploy/cluster/tunnel.sh"); do kill -9 "$p"; done
pkill -f "127.0.0.1:31800:gpu-g7"; sleep 3
nohup bash deploy/cluster/tunnel.sh "$node" > "$OUT/tunnel.log" 2>&1 &
source deploy/cluster_env.sh > /dev/null 2>&1
code=""
for i in $(seq 200); do
  code=$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")
  [ "$code" = 200 ] && break; sleep 15
done
[ "$code" = 200 ] || { log "model server not answering: stop"; exit 1; }
curl -s -m 10 -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models" \
  | python3 -c 'import json,sys; print(" ".join(m["id"] for m in json.load(sys.stdin)["data"]))' > "$OUT/served_model_local.txt"
echo "cluster job $job on $node ($(date '+%F %T'))" >> "$OUT/served_model_local.txt"
log "Qwen3.6 job $job on $node ready"

# 4. the arms: six streams; wait only for them (not for the tunnel)
V12=$HOME/Code/cs2680-eval-v1.2/project
pids=""
( BENCH_ROOT=$BA_ROOT SYSTEMS=agent bash eval/heldout_v12_suite.sh "$OUT/ba" scrna >> "$OUT/ba.log" 2>&1; log "BA scRNA done" ) & pids="$pids $!"
( BENCH_ROOT=$BA_ROOT SYSTEMS=agent bash eval/heldout_v12_suite.sh "$OUT/ba" seaad >> "$OUT/ba.log" 2>&1; log "BA SEA-AD done" ) & pids="$pids $!"
( SANDBOX_CAP_S=2700 BENCH_ROOT=$V12 SYSTEMS=sandbox bash eval/heldout_v12_suite.sh "$OUT/sb" scrna >> "$OUT/sb.log" 2>&1; log "SB scRNA done" ) & pids="$pids $!"
( SANDBOX_CAP_S=2700 BENCH_ROOT=$V12 SYSTEMS=sandbox bash eval/heldout_v12_suite.sh "$OUT/sb" seaad >> "$OUT/sb.log" 2>&1; log "SB SEA-AD done" ) & pids="$pids $!"
( bash eval/biomni_suite_full.sh "$OUT/bi" scrna >> "$OUT/bi.log" 2>&1; log "BI scRNA done" ) & pids="$pids $!"
( bash eval/biomni_suite_full.sh "$OUT/bi" seaad >> "$OUT/bi.log" 2>&1; log "BI SEA-AD done" ) & pids="$pids $!"
log "started BA, SB and BI (six streams)"
wait $pids
log "round-2 local arms done"
