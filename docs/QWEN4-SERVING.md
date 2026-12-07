# Qwen4-35B-A3B on the course cluster (BenchAnalyst)

Set up 2026-12-04 to test Qwen4 (released that day) against Qwen3.6 in BenchAnalyst. It serves on one RTX PRO 4500
(32 GB) with a 131,072-token context and working tool calls. The client side is unchanged: `deploy/cluster/tunnel.sh
NODE` and `source deploy/cluster_env.sh`, model `cs2680-model` on port 30000, key `~/a4/serve.key`.

## Versions

| | |
|---|---|
| checkpoint | `RadixArk/Qwen4-35B-A3B-NVFP4@7d83fac3c8f038eebf69d6373e332853fb5001a7` (46,920,529,054 bytes, 11 shards; every file size-checked by `hfget.sh`) in `/shared/courseSharedFolders/176914outer/176914/a5-models/$USER/qwen4-35b-a3b-nvfp4-radixark/` |
| vLLM | `0.35.0rc1.dev271+gd865a269a` (nightly, commit `d865a269aa219b5cdebd9a6388711e90cc603e07`, 4 commits after the Qwen4 merge `937ab38`), cu132 wheel |
| torch | `2.14.0+cu132` (CUDA 13.2 runtime on the nodes' 580.126.20 driver, CUDA 13.0: works through minor-version compatibility) |
| transformers | `5.25.1`; the checkpoint's `tokenization_qwen4.py` loads under it with `--trust-remote-code` (the breakage PR #71879 describes did not occur with this revision) |
| FlashInfer | `flashinfer-python 0.7.6.post1`, `flashinfer-cubin 0.7.6.post1`, `flashinfer-jit-cache(-sm120f) 0.7.6.post1+cu130` |
| other | triton 3.8.0, tiktoken 0.14.0, xgrammar 0.2.9, Python 3.12.14 (uv-managed); full list in `~/benchanalyst/qwen4/freeze.txt` |

## Flags that work

    vllm serve <checkpoint> --served-model-name cs2680-model --host 0.0.0.0 --port 30000 \
      --trust-remote-code --language-model-only \
      --max-model-len 131072 --max-num-seqs 8 --gpu-memory-utilization 0.92 \
      --kv-cache-dtype fp8 --enable-prefix-caching \
      --enable-auto-tool-choice --tool-call-parser qwen4 --reasoning-parser qwen4
    # environment: VLLM_API_KEY (from ~/a4/serve.key), PYTORCH_ALLOC_CONF=pinned_max_round_threshold_mb:1024

- `PYTORCH_ALLOC_CONF=pinned_max_round_threshold_mb:1024` is required. The n-gram (PLE) table is 20.5 GB of FP8
  (128 shards x 1,250,028 x 128) and vLLM puts it in pinned host memory (Engram `cpu_offload`, the default). PyTorch's
  pinned allocator rounds an allocation up to a power of two, so 20.5 GB becomes a 34.4 GB `cuMemHostAlloc` on a
  31.5 GB node and fails with `CUDA error: out of memory` in `Qwen4ExpPLEFp8EmbeddingMethod.create_weights`.
  Above the threshold it does not round.
- `--language-model-only`: BenchAnalyst sends no images; this skips the vision tower.
- `--kv-cache-dtype fp8` (NVFP4 KV is refused on SM 12.x). No MTP (not tried): its 2B BF16 weights, about 3.7 GiB,
  would cut the 5.1 GiB KV cache to about 1.4 GiB, less than one 131k-token request.
- The tokenizer mode defaults to `qwen4` (native Qwen4 chat encoder from the checkpoint, hence `--trust-remote-code`).
  Thinking is on by default (reasoning effort "high"); `chat_template_kwargs: {"enable_thinking": false}`
  (BenchAnalyst's v1.6 retry after a truncated reply) turns it off.
- The checkpoint's `generation_config.json` sets defaults temperature 1.0, top_k 20, top_p 0.95. BenchAnalyst sends
  temperature 0.7, top_p 0.8 and presence_penalty 0.0, so top_k 20 comes from the checkpoint.

## Measured (job 29212, node gpu-g7-reserved-dy-gpu-g7-reserved-cr-19)

- Startup: about 5 minutes from job start to `Application startup complete` (0.5-2 min importing Python from /shared,
  1 min loading weights, 3 min warmup, autotune and CUDA graphs).
- GPU (32,623 MiB): weights 22.34 GiB, peak activation 0.67 GiB, CUDA graphs 0.18 GiB, KV cache 5.14 GiB =
  413,911 tokens (3.16 requests of 131,072 at once); `nvidia-smi` shows 30,139 MiB in use.
- Host (31.5 GB node, `--mem=30G`): the job holds about 26.1 GB (20.5 GB pinned n-gram table, about 3.2 GB anonymous
  memory, the rest page cache); 5.1 GB stays available. Steady through the runs below.
- Context: a 103,246-token prompt was accepted and answered (`--max-model-len 131072`).
- Decode (thinking off, 1,500 tokens each): 98 tok/s for one stream; 264 tok/s total for 3 streams (88 each); 547 tok/s
  for 8 (68 each). Prefill without a prefix-cache hit: 3,800-10,500 tok/s (a 103k-token prompt in 27 s).
- Endpoint checks through the tunnel: `/v1/models` lists `cs2680-model`; a plain completion answers with the reasoning
  in `reasoning_content` and none in `content`; a tool request returns `tool_calls` with valid JSON arguments
  (`finish_reason=tool_calls`), two calls in one reply also work, and a follow-up with the tool result answers in
  text; `enable_thinking: false` gives no reasoning. No `<think>` or tool-call markup in `content`.
  `benchanalyst check-endpoint` answers `'OK.'` (main and the eval-v1.8-rc1 checkout).
- BenchAnalyst eval-v1.8-rc1, development task `c_liver_cd45neg`, 3 sequential runs (`eval/heldout_v12_suite.sh`,
  results in `eval/results/2026-12-04-qwen4-smoke/`):

  | run | finished | turns | wall | ARI | prompt / completion tokens |
  |---|---|---|---|---|---|
  | r1 | yes | 24 | 372 s | 0.862 | 954k / 11.7k |
  | r2 | yes | 24 | 307 s | 0.918 | 903k / 8.8k |
  | r3 | yes | 21 | 333 s | 0.906 | 799k / 10.3k |

  Mean ARI 0.895. For reference only (one task, 3 runs; that check ran 3 suites in parallel, so its times are not
  comparable): Qwen3.6 under v1.8 had 0.966 / 0.956 / 0.736 (mean 0.886) with 16 / 66 / 68 turns on this task in the
  dev check (`eval/results/2026-12-04-v1.8-devcheck/v18rc1/`). Every turn ended in a tool call (no text-only turns, no
  truncation, no no-think retries); 0 unparseable tool arguments of 77 calls; no markup in content; 98 requests, all
  200, no server errors. The tool errors in the trajectories are BenchAnalyst's own (the citation checker rejecting a
  report draft, 2 per run; one `custom_step` with a wrong input name in r3), not parsing. Prefix-cache hit rate 78%.

## Setup, step by step

1. Download, on the login node (resumable; checks every file's size):

       nohup bash ~/benchanalyst/hfget.sh RadixArk/Qwen4-35B-A3B-NVFP4 7d83fac3c8f038eebf69d6373e332853fb5001a7 \
         /shared/courseSharedFolders/176914outer/176914/a5-models/$USER/qwen4-35b-a3b-nvfp4-radixark \
         > ~/benchanalyst/qwen4/download.log 2>&1 < /dev/null &

2. The venv, on the login node: `nohup bash ~/benchanalyst/qwen4/make_venv.sh > ~/benchanalyst/qwen4/venv.log 2>&1 &`
   (about 10 minutes), then the FlashInfer kernels: `nohup bash ~/benchanalyst/qwen4/kernels.sh >
   ~/benchanalyst/qwen4/kernels.log 2>&1 &` (about 30 minutes: the 1.7 GB cubin wheel unpacks into tens of
   thousands of small files on /shared). Do not start the server while `kernels.sh` runs: a half-installed
   `flashinfer_cubin` stops the engine (`module 'flashinfer_cubin' has no attribute '__version__'`).
3. Serve: check `squeue -u $USER` is empty (one GPU at a time), then `sbatch ~/benchanalyst/serve_qwen4_job.sh`.
   It is ready when `~/benchanalyst/runs/<jobid>/server.log` says `Application startup complete` (about 5 minutes).
4. On the laptop, from `project/`: `bash deploy/cluster/tunnel.sh <node>`, then `source deploy/cluster_env.sh` and
   `.venv/bin/python -m benchanalyst.cli check-endpoint`.

Fallbacks, if a later checkpoint or vLLM needs them: `sbatch --export=ALL,MAXLEN=65536 ...`;
`--export=ALL,EXTRA="--engram-config '{\"disk_offload\":true}'"` keeps the n-gram table in the checkpoint files
(untested here: rows would be read from /shared, a network filesystem).

Login-node pitfalls: `ssh cs2680` lands on one of several login nodes behind a load balancer (same hostname,
different `hostname -I`), so a background process is only visible from the node that started it. The login nodes
cap virtual memory at 2 GB soft / 4 GB hard and user processes at 100 (uv crashed with `memory allocation of ...
failed` until `ulimit -v 4096000` and few threads), and have no GPU (`--torch-backend=auto` picks CPU torch there).

## Cluster scripts

`~/benchanalyst/serve_qwen4_job.sh`:

```bash
#!/bin/bash
#SBATCH -p gpu-g7-reserved
#SBATCH --gres=gpu:rtxpro4500:1
#SBATCH -c 8
#SBATCH --mem=30G
#SBATCH -t 23:00:00
#SBATCH -J ba-qwen4
#SBATCH -o /shared/home/%u/benchanalyst/runs/job-%j.out
# Qwen4-35B-A3B (RadixArk NVFP4 checkpoint) for BenchAnalyst on one RTX PRO 4500 (32 GB, SM 12.0): vLLM nightly
# 0.35.0rc1.dev271+gd865a269a (cu132) from ~/benchanalyst/qwen4/venv (qwen4/make_venv.sh), not the course's vLLM 0.31.0
# (no Qwen4 support). Served as cs2680-model on port 30000 with the key of ~/a4/serve.key (VLLM_API_KEY, never on the
# command line), like serve_job.sh, so deploy/cluster/tunnel.sh and deploy/cluster_env.sh work unchanged.
#   sbatch ~/benchanalyst/serve_qwen4_job.sh                         then on the laptop: bash deploy/cluster/tunnel.sh NODE
#   sbatch --export=ALL,MAXLEN=65536 ~/benchanalyst/serve_qwen4_job.sh                  (fallback context)
#   sbatch --export=ALL,EXTRA="--engram-config '{\"disk_offload\":true}'" ...           (n-gram table on disk, not RAM)
# Logs: ~/benchanalyst/runs/<jobid>/ (status, cmd.txt, server.log, mem.log).
set -u
M=/shared/courseSharedFolders/176914outer/176914/a5-models/$USER/qwen4-35b-a3b-nvfp4-radixark
out=$HOME/benchanalyst/runs/$SLURM_JOB_ID; mkdir -p "$out"
source "$HOME/benchanalyst/qwen4/venv/bin/activate"
# caches on /shared: /tmp is a 16 GB tmpfs, i.e. RAM charged to this job
export HF_HUB_OFFLINE=1 TORCHINDUCTOR_CACHE_DIR=$HOME/.cache/qwen4-inductor TRITON_CACHE_DIR=$HOME/.cache/qwen4-triton \
  VLLM_CACHE_ROOT=$HOME/.cache/qwen4-vllm
# The n-gram (PLE) table, 20.5 GB FP8, goes to pinned host memory (Engram cpu_offload, the default). PyTorch's pinned
# allocator rounds each allocation up to a power of two (20.5 GB -> 34.4 GB > the node's 31.5 GB: cuMemHostAlloc out of
# memory); above this threshold it does not round.
export PYTORCH_ALLOC_CONF=${PYTORCH_ALLOC_CONF:-pinned_max_round_threshold_mb:1024}
args=(serve "$M" --served-model-name cs2680-model --host 0.0.0.0 --port 30000
  --trust-remote-code --language-model-only
  --max-model-len "${MAXLEN:-131072}" --max-num-seqs "${MAXSEQS:-8}" --gpu-memory-utilization "${GPU_UTIL:-0.92}"
  --kv-cache-dtype fp8 --enable-prefix-caching
  --enable-auto-tool-choice --tool-call-parser qwen4 --reasoning-parser qwen4)
[ -n "${EXTRA:-}" ] && eval "args+=($EXTRA)"
printf '%q ' vllm "${args[@]}" > "$out/cmd.txt"; echo >> "$out/cmd.txt"
echo "$(date +%T) node $(hostname) job $SLURM_JOB_ID; $(nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader)" \
  | tee "$out/status"
cg=/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup | sed -E 's#(/job_[0-9]+).*#\1#')   # the whole job's memory
( while sleep 30; do
    echo "$(date +%T) gpu_used_mib=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits)" \
      "job_mem_mib=$(( $(cat "$cg/memory.current" 2>/dev/null || echo 0) / 1048576 ))" \
      "job_anon_mib=$(( $(awk '$1=="anon"{print $2}' "$cg/memory.stat" 2>/dev/null || echo 0) / 1048576 ))" \
      "node_avail_mib=$(free -m | awk '/^Mem:/{print $7}')"
  done ) > "$out/mem.log" 2>&1 &
mon=$!
export VLLM_API_KEY=$(cat "$HOME/a4/serve.key")
vllm "${args[@]}" > "$out/server.log" 2>&1
echo "$(date +%T) server exited ($?)" | tee -a "$out/status"
kill $mon 2>/dev/null
```

`~/benchanalyst/qwen4/make_venv.sh`:

```bash
#!/bin/bash
# Build ~/benchanalyst/qwen4/venv: Python 3.12 + vLLM nightly pinned to commit d865a269a (0.35.0rc1.dev271, after the
# Qwen4 merge 937ab38). The login node caps virtual memory (ulimit -v 2 GB soft, 4 GB hard) and user threads (100),
# so raise the soft cap and keep uv to a few threads. The login node has no GPU, so the torch backend is named (cu132, the only vLLM nightly variant), not auto.
set -euxo pipefail
ulimit -v 4096000
export PATH=$HOME/.local/bin:$PATH MALLOC_ARENA_MAX=2 RAYON_NUM_THREADS=2 UV_CONCURRENT_DOWNLOADS=4 \
  UV_CONCURRENT_INSTALLS=2 UV_CONCURRENT_BUILDS=1 TOKIO_WORKER_THREADS=2 UV_HTTP_TIMEOUT=300
cd ~/benchanalyst/qwen4
rm -rf venv; uv venv --python 3.12 --seed --managed-python venv
source venv/bin/activate
uv pip install -U vllm tiktoken --torch-backend=cu132 --extra-index-url https://wheels.vllm.ai/d865a269aa219b5cdebd9a6388711e90cc603e07
uv pip freeze > freeze.txt
echo VENV_DONE
```

`~/benchanalyst/qwen4/kernels.sh`:

```bash
#!/bin/bash
# FlashInfer precompiled kernels (what `vllm download-kernels` runs), for the RTX PRO 4500 (SM 12.0): the login node has
# no GPU, so the architecture is named.
set -ux
ulimit -v 4096000
export PATH=$HOME/.local/bin:$PATH MALLOC_ARENA_MAX=2 RAYON_NUM_THREADS=2 UV_CONCURRENT_DOWNLOADS=2 UV_CONCURRENT_INSTALLS=2 \
  TOKIO_WORKER_THREADS=2 UV_HTTP_TIMEOUT=300 OMP_NUM_THREADS=1 FLASHINFER_DISABLE_VERSION_CHECK=1
cd ~/benchanalyst/qwen4
venv/bin/python -m flashinfer download-kernels --sm sm120f
echo "KERNELS_EXIT $?"
```
