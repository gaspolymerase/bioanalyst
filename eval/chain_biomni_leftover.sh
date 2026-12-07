#!/bin/bash
# The five Biomni-Ornith fill runs the Ornith job's time limit cut on 2026-12-01 (SEA-AD r3: H21.33.010, H21.33.017,
# H21.33.026, H21.33.030, H21.33.040): wait for the VPN, start an Ornith job on one cluster GPU (only if none of ours is
# running), re-run just the missing runs (the suite skips finished ones), re-score every stage, release the GPU.
#   nohup caffeinate -ims bash eval/chain_biomni_leftover.sh >> eval/results/2026-12-02-biomni-leftover.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
log() { echo "$(date '+%F %T') $*"; }
c() { ssh -o BatchMode=yes -o ConnectTimeout=20 cs2680 "$@"; }
B=eval/results/2026-11-27-biomni-ornith-fill
log "waiting for the VPN (SOCKS on 127.0.0.1:11080)"
until nc -z 127.0.0.1 11080 2>/dev/null; do sleep 20; done
log "VPN up"
running=$(c 'squeue -h -u $USER -o %i' 2>/dev/null) || { log "cluster not reachable"; exit 1; }
[ -n "$running" ] && { log "a job of ours is already running ($running); not starting another (one GPU at a time)"; exit 1; }
job=$(c 'cd ~/benchanalyst && sbatch --parsable -J ba-ornith --export=ALL,MODEL=/shared/courseSharedFolders/176914outer/176914/a5-models/$USER/ornith-1.5-35b-a3b-nvfp4,FLAGS_FILE=$HOME/benchanalyst/flags-qwen3.6.txt serve_job.sh') || { log "sbatch failed"; exit 1; }
node=""; for i in $(seq 120); do node=$(c "squeue -h -j $job -t R -o %N") && [ -n "$node" ] && break; sleep 15; done
[ -n "$node" ] || { log "job $job did not start"; exit 1; }
pkill -f "deploy/cluster/tunnel.sh"; sleep 2
nohup bash deploy/cluster/tunnel.sh "$node" > eval/results/2026-12-02-tunnel.log 2>&1 &
source deploy/cluster_env.sh > /dev/null 2>&1
for i in $(seq 160); do
  [ "$(curl -s -m 5 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $BENCHANALYST_API_KEY" "$BENCHANALYST_BASE_URL/models")" = 200 ] && break; sleep 15
done
log "Ornith job $job on $node ready"
bash eval/biomni_suite_full.sh $B seaad >> $B/suite.log 2>&1
log "missing SEA-AD runs done; re-scoring every stage"
bash eval/biomni_suite_full.sh $B elisa scrna seaad >> $B/suite.log 2>&1
c "scancel $job" && log "Ornith job released"
pkill -f "deploy/cluster/tunnel.sh"
log "done"
