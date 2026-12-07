"""Ask BenchAnalyst's lab chat every question, against the SEA-AD stand-in lab's knowledge base.

One fresh LabChat per question (no history carried between questions), the local model on the
course setup, sampled like the other main runs (temperature 0.7, top_p 0.8, seed per run). LabChat
itself (frozen at eval-v1.1) passes only temperature, so top_p and the seed are added here by
wrapping the OpenAI client. Writes one JSONL line per question, resumable.

    PY=~/Code/cs2680-eval/project/.venv/bin/python
    BENCHANALYST_BASE_URL=http://127.0.0.1:31800/v1 BENCHANALYST_MODEL=... \\
      $PY eval/kb/run_chat.py --run 1 --out eval/results/DATE-kb/benchanalyst_r1.jsonl
"""

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab as L  # noqa: E402

HERE = Path(__file__).resolve().parent


class SampledClient:
    """An OpenAI client whose chat.completions.create also sends top_p and a seed."""

    def __init__(self, client, top_p, seed):
        self._c, self.top_p, self.seed = client, top_p, seed
        self.chat = self
        self.completions = self

    def create(self, **kw):
        kw.setdefault("top_p", self.top_p)
        if self.seed is not None:
            kw.setdefault("seed", self.seed)
        return self._c.chat.completions.create(**kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", type=int, required=True, help="1, 2, 3, ...: seed 1000 + run")
    ap.add_argument("--out", required=True)
    ap.add_argument("--questions", default=str(HERE / "questions.jsonl"))
    ap.add_argument("--home", default=str(L.HOME))
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--top-p", type=float, default=0.8)
    ap.add_argument("--only", default="", help="comma-separated question ids")
    args = ap.parse_args()
    from openai import OpenAI

    from benchanalyst.agent import AgentConfig, check_local
    from benchanalyst.chat import LabChat
    from benchanalyst.kb import KB
    cfg = AgentConfig()
    cfg.temperature = args.temperature
    check_local(cfg.base_url)
    base = OpenAI(base_url=cfg.base_url, api_key=cfg.api_key, max_retries=3, timeout=cfg.request_timeout_s)
    client = SampledClient(base, args.top_p, 1000 + args.run)
    kb = KB(Path(args.home) / "lab.db")
    qs = [json.loads(x) for x in Path(args.questions).read_text().splitlines() if x.strip()]
    if args.only:
        keep = set(args.only.split(","))
        qs = [q for q in qs if q["id"] in keep]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = {json.loads(x)["qid"] for x in out.read_text().splitlines() if x.strip()} if out.exists() else set()
    for q in qs:
        if q["id"] in done:
            continue
        t0 = time.monotonic()
        try:
            r = LabChat(kb, cfg, client=client).ask(q["question"])
        except Exception as e:  # noqa: BLE001 - an infrastructure failure is recorded and re-run, not scored
            r = {"answer": "", "citations": [], "unverified": [], "finished": False, "error": f"{type(e).__name__}: {e}"}
        rec = {"qid": q["id"], "system": "benchanalyst", "run": args.run, "model": cfg.model,
               "seed": 1000 + args.run, "wall_s": round(time.monotonic() - t0, 1), **r}
        with open(out, "a") as f:
            f.write(json.dumps(rec, default=str) + "\n")
        print(q["id"], "ok" if r.get("finished") else "unfinished", rec["wall_s"], flush=True)


if __name__ == "__main__":
    main()
