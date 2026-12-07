# source deploy/hpc_env.sh: point BenchAnalyst and the baselines at the HPC main-model server
# (deploy/hpc_serve.sh start). The key is the course server's, read from ~/.a4_serve_key; never printed.
export BENCHANALYST_BASE_URL=http://127.0.0.1:31800/v1 BENCHANALYST_MODEL=qwen3.6-35b-a3b-fp4
export BENCHANALYST_API_KEY=$(cat ~/.a4_serve_key)
