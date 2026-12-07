#!/bin/bash
# Confirmatory local arms (eval/CONFIRMATORY.md): after the v1.4 check's choice, run BA (the chosen tag), SB (plain
# sandbox, eval-v1.2) and BI (Biomni, venv-biomni-full) with Qwen3.6 on the 10 confirmatory scRNA sets and 12 SEA-AD
# donors, 3 runs each, as three parallel streams on the same server (so the three arms share the same load).
#   nohup caffeinate -ims bash eval/chain_confirmatory_local.sh >> eval/results/2026-11-28-confirmatory/local_chain.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
CHOICE=eval/results/2026-11-28-v1.4-devcheck-qwen36/choice.json
OUT=eval/results/2026-11-28-confirmatory
export SCRNA="c_liver_cd45neg c_kidney_fetal c_colorectum_stromal c_brain_ms_oligo c_skin_aging c_sclc_immune c_ureter_immune c_meninges_immune c_lung_alveolus c_colon_development"
export DONORS="H21.33.044 H20.33.037 H20.33.012 H21.33.029 H21.33.006 H20.33.043 H21.33.011 H20.33.039 H21.33.021 H21.33.004 H20.33.034 H21.33.031"
mkdir -p "$OUT"
log() { echo "$(date '+%F %T') $*"; }
log "waiting for the tag choice"
until [ -s "$CHOICE" ]; do sleep 120; done
choice=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["choose"])' "$CHOICE")
case $choice in
  *v1.4*) BA_ROOT=$HOME/Code/cs2680-eval-v1.4-rc1/project ;;
  *) BA_ROOT=$HOME/Code/cs2680-eval-v1.3.1/project ;;
esac
log "choice: $choice -> BA from $BA_ROOT"
"$BA_ROOT/.venv/bin/python" -c "import igraph, leidenalg" 2>/dev/null || { log "BA environment lacks igraph/leidenalg: stop (fix before running)"; exit 1; }
source deploy/cluster_env.sh > /dev/null 2>&1
code=$(curl -s -m 10 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")
[ "$code" = 200 ] || { log "model server not answering ($code)"; exit 1; }
cp eval/results/2026-11-28-v1.4-devcheck-qwen36/served_model.txt "$OUT/served_model_local.txt" 2>/dev/null
echo "$choice ($BA_ROOT; $(cd $BA_ROOT && git rev-parse --short HEAD))" > "$OUT/ba_tag.txt"
log "starting BA, SB, BI and the exploratory BA-rc1 in parallel"
( BENCH_ROOT=$BA_ROOT SYSTEMS=agent bash eval/heldout_v12_suite.sh "$OUT/ba" scrna seaad >> "$OUT/ba.log" 2>&1; log "BA done" ) &
( SANDBOX_CAP_S=2700 BENCH_ROOT=$HOME/Code/cs2680-eval-v1.2/project SYSTEMS=sandbox bash eval/heldout_v12_suite.sh "$OUT/sb" scrna seaad >> "$OUT/sb.log" 2>&1; log "SB done" ) &
( bash eval/biomni_suite_full.sh "$OUT/bi" scrna seaad >> "$OUT/bi.log" 2>&1; log "BI done" ) &
# exploratory arm (PROTOCOL.md 2026-11-29): eval-v1.4-rc1, outside the registered hypotheses
( BENCH_ROOT=$HOME/Code/cs2680-eval-v1.4-rc1/project SYSTEMS=agent bash eval/heldout_v12_suite.sh "$OUT/ba_rc1" scrna seaad >> "$OUT/ba_rc1.log" 2>&1; log "BA-rc1 (exploratory) done" ) &
wait
log "confirmatory local arms done"
