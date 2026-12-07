"""Frontier model + Python sandbox, the "same input to a frontier model" baseline.

Mimics ChatGPT/Claude data analysis: the model gets the task files in a working
directory and one tool that runs Python there. No assay-specific tools, QC or
prompting beyond the task text. The run ends when the model answers without a
tool call; its last message is saved as report.md.

Usage: python ada_agent.py --task data/task_hsct --out runs/ada_local_r1 \
           --base-url http://127.0.0.1:31800/v1 --model qwen3.6-35b-a3b
The Oct 28 runs used --base-url https://api.cs2680.com/v1 --model expert with CS2680_API_KEY;
the project no longer uses the course API, so the default is a local server.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from openai import OpenAI

DEFAULT_BASE_URL = "http://127.0.0.1:31800/v1"
MAX_TURNS = 40
EXEC_TIMEOUT_S = 180
MAX_OUTPUT_CHARS = 8000

SYSTEM = (
    "You are a data analyst with a Python environment (numpy, pandas, scipy, "
    "scikit-learn, matplotlib, flowio, flowkit). The user's files are in the current "
    "working directory. Use the python tool to run code; each call is a fresh process, "
    "so save anything you need to files. When you are finished, reply with your final "
    "answer and no tool call."
)

TOOLS = [{
    "type": "function",
    "function": {
        "name": "python",
        "description": "Run a Python script in the working directory and return stdout and stderr.",
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string"}},
            "required": ["code"],
        },
    },
}]


def run_python(code, cwd):
    try:
        p = subprocess.run([sys.executable, "-c", code], cwd=cwd, capture_output=True,
                           text=True, timeout=EXEC_TIMEOUT_S)
        out = p.stdout + (("\n[stderr]\n" + p.stderr) if p.stderr else "")
    except subprocess.TimeoutExpired:
        out = f"[timed out after {EXEC_TIMEOUT_S}s]"
    if len(out) > MAX_OUTPUT_CHARS:
        out = out[:MAX_OUTPUT_CHARS] + f"\n[truncated {len(out) - MAX_OUTPUT_CHARS} chars]"
    return out or "[no output]"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="qwen3.6-35b-a3b")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    ap.add_argument("--temperature", type=float)
    ap.add_argument("--top-p", type=float)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--api-key-env", default="BENCHANALYST_API_KEY",
                    help="environment variable holding the key (a local server accepts any)")
    args = ap.parse_args()

    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(args.task, out)
    client = OpenAI(base_url=args.base_url, api_key=os.environ.get(args.api_key_env, "local"))

    task = (out / "task.md").read_text()
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": task + "\n\nFiles: " + ", ".join(sorted(p.name for p in out.iterdir()))}]
    log = open(out / "trajectory.jsonl", "w")
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    t0 = time.time()
    final = None
    for turn in range(MAX_TURNS):
        extra = {k: v for k, v in (("temperature", args.temperature), ("top_p", args.top_p),
                                    ("seed", args.seed)) if v is not None}
        if args.temperature is not None:
            extra["presence_penalty"] = 0.0
        r = client.chat.completions.create(model=args.model, messages=msgs, tools=TOOLS, **extra)
        for k in usage:
            usage[k] += getattr(r.usage, k, 0) or 0
        msg = r.choices[0].message
        msgs.append(msg.model_dump(exclude_none=True))
        log.write(json.dumps({"turn": turn, "assistant": msg.model_dump(exclude_none=True)}) + "\n")
        if not msg.tool_calls:
            final = msg.content
            break
        for tc in msg.tool_calls:
            try:
                code = json.loads(tc.function.arguments)["code"]
            except (json.JSONDecodeError, KeyError):
                result = "[could not parse tool arguments]"
            else:
                result = run_python(code, out)
            msgs.append({"role": "tool", "tool_call_id": tc.id, "content": result})
            log.write(json.dumps({"turn": turn, "tool": result}) + "\n")
        log.flush()
    (out / "report.md").write_text(final or "[no final answer within turn limit]")
    meta = {"model": args.model, "temperature": args.temperature, "seed": args.seed, "turns": turn + 1, "finished": final is not None,
            "wall_s": round(time.time() - t0, 1), **usage}
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
