"""Run Biomni (A1 agent) on the shared task with the course API model.

Biomni's 11 GB data lake is skipped (expected_data_lake_files=[]); the task needs
no database lookups. The agent runs with the task copy as its working directory.

Usage: python run_biomni.py --task data/task_hsct --out runs/biomni_r1 \
           --model benchanalyst-qwen-64k --base-url http://127.0.0.1:31800/v1
The default is a local OpenAI-compatible server (Biomni source "Custom"); the project no longer
uses the course API (the Oct 28 attempt used --base-url https://api.cs2680.com/v1 with
CS2680_API_KEY). --source Ollama talks to an Ollama on this machine's default port instead.
Biomni runs in its own environment (project/.venv-biomni; biomni 0.0.8 also needs
langchain-openai and tqdm, which it does not declare).
"""

import argparse
import json
import os
import shutil
import time
from pathlib import Path

DEFAULT_BASE_URL = "http://127.0.0.1:31800/v1"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="expert")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--source", default="Custom", help="Custom (OpenAI-compatible --base-url) or Ollama")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    ap.add_argument("--api-key-env", default="BENCHANALYST_API_KEY")
    args = ap.parse_args()

    out = Path(args.out).resolve()
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(args.task, out)
    data_path = Path(args.out).resolve().parent.parent / "biomni_data"
    os.chdir(out)

    from biomni.agent import A1

    if args.source == "Ollama":  # local model on this machine, no API
        remote = {}
    else:
        remote = {"base_url": args.base_url, "api_key": os.environ.get(args.api_key_env, "local")}
    agent = A1(path=str(data_path), llm=args.model, source=args.source, use_tool_retriever=False,
               timeout_seconds=args.timeout, expected_data_lake_files=[], **remote)
    prompt = (out / "task.md").read_text() + f"\n\nAll files are in the working directory {out}. Write the output files there."
    t0 = time.time()
    # Biomni has no retry of its own; a 429 from the course API restarts the run
    for attempt in range(5):
        try:
            log, final = agent.go(prompt)
            status = "finished"
            break
        except Exception as e:  # report the failure instead of losing the run
            log, final, status = [], f"[error] {type(e).__name__}: {e}", "error"
            if "429" not in str(e):
                break
            time.sleep(60 * (attempt + 1))
    (out / "report.md").write_text(str(final))
    (out / "trajectory.json").write_text(json.dumps([str(x) for x in log], indent=1))
    meta = {"system": "biomni", "model": args.model, "source": args.source, "base_url": args.base_url,
            "status": status, "finished": status == "finished",
            "wall_s": round(time.time() - t0, 1)}
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
