#!/bin/bash
# The main-model server on the course HPC, for the laptop (on the Harvard VPN), where BenchAnalyst
# and the baselines run. One GPU job; the server is deploy/hpc/serve-basic.sh; a tunnel carries
# laptop 127.0.0.1:31800 to the node's port 30000 and is reopened whenever it drops.
#   bash deploy/hpc_serve.sh start [HOURS]   # submit, wait for the server, open the tunnel (default 12 h)
#   bash deploy/hpc_serve.sh status
#   bash deploy/hpc_serve.sh stop            # close the tunnel, stop the server, cleanup.sh, scancel
# Clients: source deploy/hpc_env.sh. Log: deploy/hpc.log (gitignored), state in deploy/hpc.job.
set -u
here=$(cd "$(dirname "$0")" && pwd)
log=$here/hpc.log state=$here/hpc.job tpid=$here/hpc.tunnel.pid
C() { ssh -o ConnectTimeout=15 -o ServerAliveInterval=15 -o ServerAliveCountMax=4 cs2680 "$@"; }
say() { echo "$(date '+%F %T') $*" | tee -a "$log"; }
alive() { curl -s -m 10 -o /dev/null -w '%{http_code}' -H "Authorization: Bearer $(cat ~/.a4_serve_key)" \
            http://127.0.0.1:31800/v1/models; }

case ${1:-} in
start)
  hours=${2:-12}
  [ -s "$state" ] && { say "deploy/hpc.job exists (job $(cat "$state")); stop it first"; exit 1; }
  n=$(C 'squeue -u $USER -h | wc -l') || { say "cannot reach cs2680 (VPN?)"; exit 1; }
  [ "$n" = 0 ] || { say "a job of ours is already queued or running"; exit 1; }
  C 'mkdir -p ~/benchanalyst' && scp -q "$here/hpc/serve-basic.sh" cs2680:benchanalyst/ || exit 1
  job=$(C "sbatch --parsable -p gpu-g7-reserved --gres=gpu:rtxpro4500:1 -c 8 --mem=28G -t $hours:00:00 -J bench -o /dev/null --wrap 'screen -dmS work; while screen -ls | grep -q work; do sleep 30; done'")
  [ -n "$job" ] || { say "sbatch failed"; exit 1; }
  echo "$job" > "$state"; say "job $job submitted ($hours h)"
  for i in $(seq 1 180); do [ "$(C "squeue -j $job -h -o %T")" = RUNNING ] && break; sleep 20; done
  [ "$(C "squeue -j $job -h -o %T")" = RUNNING ] || { say "job $job not running after 60 min"; exit 1; }
  node=$(C "squeue -j $job -h -o %N"); echo "$node" >> "$state"; say "job $job running on $node"
  name=bench-$job
  for i in $(seq 1 36); do C "srun --jobid=$job --overlap screen -ls" 2>/dev/null | grep -q '\.work' && break; sleep 5; done
  C "srun --jobid=$job --overlap screen -S work -X stuff 'bash ~/benchanalyst/serve-basic.sh $name\n'"
  say "setup + server $name started; waiting (setup ~8 min, server a few min)"
  for i in $(seq 1 90); do
    c=$(C "cat ~/benchanalyst/serve-$name.console 2>/dev/null")
    grep -q '^ready at' <<<"$c" && break
    grep -qE 'setup failed|exited before it was ready' <<<"$c" && { say "server failed: $(tail -3 <<<"$c")"; exit 1; }
    sleep 20
  done
  grep -q '^ready at' <<<"$c" || { say "no server after 30 min"; exit 1; }
  say "server ready ($(C "grep -h -o 'KV Cache is allocated. dtype: [a-z0-9_.]*, #tokens: [0-9]*' ~/a4/runs/$name/server.log | head -1"))"
  nohup bash "$0" tunnel "$node" >> "$log" 2>&1 &
  echo $! > "$tpid"
  for i in $(seq 1 12); do [ "$(alive)" = 200 ] && break; sleep 5; done
  [ "$(alive)" = 200 ] && say "laptop 127.0.0.1:31800 reaches the server" || { say "tunnel up but /v1/models not 200"; exit 1; }
  ;;
tunnel)   # internal: keep laptop:31800 -> NODE:30000 open, and the laptop awake
  node=${2:?}
  caffeinate -ims -w $$ &
  trap 'trap - INT TERM; kill 0' INT TERM
  while true; do
    ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -L 127.0.0.1:31800:"$node":30000 cs2680
    echo "$(date '+%F %T') tunnel closed (exit $?), reopening in 5 s"
    sleep 5
  done
  ;;
status)
  [ -s "$state" ] && echo "job $(head -1 "$state") on $(sed -n 2p "$state"): $(C "squeue -j $(head -1 "$state") -h -o '%T %M/%l'")" || echo "no job"
  echo "endpoint: $(alive)"
  ;;
stop)
  [ -s "$tpid" ] && { pkill -P "$(cat "$tpid")"; kill "$(cat "$tpid")" 2>/dev/null; rm -f "$tpid"; say "tunnel closed"; }
  [ -s "$state" ] || { say "no job recorded"; exit 0; }
  job=$(head -1 "$state")
  C "srun --jobid=$job --overlap screen -S work -X stuff '^C'" 2>/dev/null; sleep 30
  C "srun --jobid=$job --overlap pkill -u \$USER -f '[s]glang.launch_server'; srun --jobid=$job --overlap bash -c 'export A4=/shared/courseSharedFolders/176914outer/176914/a4; bash \$A4/bin/cleanup.sh' 2>&1 | tail -2; scancel $job"
  rm -f "$state"; say "job $job stopped; jobs left: $(C 'squeue -u $USER -h | wc -l')"
  ;;
*) sed -n 2,9p "$0"; exit 2 ;;
esac
