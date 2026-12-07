# source deploy/cluster_env.sh: point BenchAnalyst and the baselines at the model on the course cluster
# (deploy/cluster/serve_job.sh, through deploy/cluster/tunnel.sh). The key is read from ~/.benchanalyst_cluster_key
# (a copy of the cluster's ~/a4/serve.key); never printed. The course's serve.sh serves the model as cs2680-model.
export BENCHANALYST_BASE_URL=http://127.0.0.1:31800/v1
export BENCHANALYST_API_KEY=$(cat ~/.benchanalyst_cluster_key)
export BENCHANALYST_MODEL=cs2680-model
