#!/bin/bash
# After the confirmatory sandbox arm reaches 66 runs: (1) v1.5 check on the seen development tasks (Qwen3.6, the same
# server), compared with rc1's v1.4-check runs; (2) move the GPU to Ornith and run, as three parallel streams, the
# registered secondary arm BA-O (eval-v1.3.1 with Ornith on the confirmatory sets), the rest of the v1.3 held-out v1.2
# reference arm and the rest of the Biomni-Ornith fill. Resumable suites; infrastructure failures are re-run.
#   nohup caffeinate -ims bash eval/chain_after_sb.sh >> eval/results/2026-11-30-after-sb.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
C=eval/results/2026-11-28-confirmatory
V15=eval/results/2026-11-30-v1.5-devcheck-qwen36
log() { echo "$(date '+%F %T') $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }
done_count() { python3 -c "import glob,os,sys; print(sum(1 for d in glob.glob(sys.argv[1]+'/*/*_r[0-9]') if os.path.exists(d+'/meta.json') or os.path.exists(d+'/biomni_meta.json')))" "$1"; }
log "waiting for the confirmatory sandbox arm"
until [ "$(done_count $C/sb)" -ge 66 ] && ! pgrep -f "heldout_v12_suite.sh $C/sb" >/dev/null; do sleep 120; done
log "sandbox arm done ($(done_count $C/sb)/66)"
source deploy/cluster_env.sh > /dev/null 2>&1

# (1) v1.5 check, development data only
mkdir -p "$V15"
SCRNA="dental_pulp hippocampus endometrium_immune gut_epithelium" DONORS="H20.33.001 H21.33.009 H20.33.031" \
  BENCH_ROOT=$HOME/Code/cs2680-eval-v1.5-rc1/project SYSTEMS=agent bash eval/heldout_v12_suite.sh "$V15/v15rc1" scrna seaad >> "$V15/v15rc1.log" 2>&1
.venv/bin/python eval/confirmatory_stats.py --arm BA=$V15/v15rc1:agent --arm SB=eval/results/2026-11-28-v1.4-devcheck-qwen36/v14rc1:agent \
  --scrna dental_pulp,hippocampus,endometrium_immune,gut_epithelium --donors H20.33.001,H21.33.009,H20.33.031 --out "$V15/stats" > "$V15/stats.txt" 2>/dev/null
log "v1.5 check done (BA = v1.5-rc1, SB = v1.4-rc1): $(tr '\n' ' ' < $V15/stats.txt | cut -c1-300)"

# (2) Ornith
c 'for j in $(squeue -h -u $USER -o %i); do scancel $j; done; for i in $(seq 60); do squeue -h -u $USER | grep -q . || exit 0; sleep 5; done; exit 1' || { log "could not release the GPU"; exit 1; }
job=$(c 'cd ~/benchanalyst && sbatch --parsable -J ba-ornith --export=ALL,MODEL=/shared/courseSharedFolders/176914outer/176914/a5-models/$USER/ornith-1.5-35b-a3b-nvfp4,FLAGS_FILE=$HOME/benchanalyst/flags-qwen3.6.txt serve_job.sh') || { log "sbatch failed"; exit 1; }
node=""; for i in $(seq 120); do node=$(c "squeue -h -j $job -t R -o %N") && [ -n "$node" ] && break; sleep 15; done
[ -n "$node" ] || { log "job $job did not start"; exit 1; }
pkill -f "deploy/cluster/tunnel.sh"; pkill -f "31800:gpu-g7"; sleep 2
nohup bash deploy/cluster/tunnel.sh "$node" > eval/results/2026-11-30-tunnel.log 2>&1 &
for i in $(seq 160); do
  [ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")" = 200 ] && break; sleep 15
done
log "Ornith job $job on $node ready"
echo "ornith-ai/Ornith-1.5-35B-A3B-NVFP4@94e431d9cc47, vLLM 0.31.0, flags-qwen3.6.txt, cluster job $job" > "$C/served_model_ornith.txt"
( SCRNA="c_liver_cd45neg c_kidney_fetal c_colorectum_stromal c_brain_ms_oligo c_skin_aging c_sclc_immune c_ureter_immune c_meninges_immune c_lung_alveolus c_colon_development" \
  DONORS="H21.33.044 H20.33.037 H20.33.012 H21.33.029 H21.33.006 H20.33.043 H21.33.011 H20.33.039 H21.33.021 H21.33.004 H20.33.034 H21.33.031" \
  BENCH_ROOT=$HOME/Code/cs2680-eval-v1.3.1/project SYSTEMS=agent bash eval/heldout_v12_suite.sh "$C/ba_o" scrna seaad >> "$C/ba_o.log" 2>&1; log "BA-O done" ) &
( SCRNA="tendon_quadriceps palate parotid prostate" DONORS="H21.33.027 H21.33.033 H20.33.030 H20.33.035 H21.33.037 H21.33.018" \
  BENCH_ROOT=$HOME/Code/cs2680-eval-v1.2/project SYSTEMS=agent bash eval/heldout_v12_suite.sh eval/results/2026-11-27-heldout-v1.3/v12ref scrna seaad \
  >> eval/results/2026-11-27-heldout-v1.3/v12ref.log 2>&1; log "v1.3 held-out v1.2 reference done" ) &
( bash eval/biomni_suite_full.sh eval/results/2026-11-27-biomni-ornith-fill elisa scrna seaad >> eval/results/2026-11-27-biomni-ornith-fill/suite.log 2>&1; log "Biomni fill done" ) &
wait
log "all Ornith streams done"
