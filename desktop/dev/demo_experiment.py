"""A BenchAnalyst server for the experiment page (experiment.js): one project made from a folder of experiment folders
(copies of desktop/dev's demo-real folders; never the originals), and a scripted stand-in for the model, so analyses can
be started in each mode (Auto, With the AI, By hand) without a model server.

    .venv/bin/python desktop/dev/demo_experiment.py --home <scratch>/home --project <scratch>/demo-project --port 8826

The scripted model lists the files, reads the sheet and finishes: enough for a run to start, show its steps and end
(an AI run records its environment.json when it ends). No number is made up: the script computes nothing.
"""

import argparse
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from benchanalyst.agent import AgentConfig  # noqa: E402
from benchanalyst.web import create_app  # noqa: E402

SCRIPT = [[("list_files", {})], [("read_file", {"name": "experiment.md"})],
          "The sheet and the files are read; this demo model computes nothing.",
          [("finish", {"report": "This demo model read the sheet and the files and ran no analysis step."})]]


class ScriptClient:
    """Answers like a model would, from SCRIPT; the step is the number of assistant turns so far (one instance serves
    every run)."""

    def __init__(self):
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        self.models = SimpleNamespace(list=lambda: SimpleNamespace(data=[SimpleNamespace(id="demo-scripted")]))

    def _reply(self, content="", calls=()):
        msg = SimpleNamespace(content=content, tool_calls=[
            SimpleNamespace(id=f"c{time.monotonic_ns()}_{j}", function=SimpleNamespace(name=n, arguments=json.dumps(a)))
            for j, (n, a) in enumerate(calls)] or None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")],
                               usage=SimpleNamespace(prompt_tokens=900, completion_tokens=120))

    def create(self, model, messages, tools=None, **kw):
        time.sleep(0.2)
        if tools is None:
            return self._reply("OK" if "Say OK" in str(messages[-1]["content"]) else '{"issues": []}')
        n = sum(1 for m in messages if m["role"] == "assistant")
        step = SCRIPT[min(n, len(SCRIPT) - 1)]
        return self._reply(step) if isinstance(step, str) else self._reply("", step)


def build(home, project, name="Real data demo"):
    client = ScriptClient()
    app = create_app(home, AgentConfig(max_turns=8, base_url="http://127.0.0.1:31800/v1", model="demo-scripted"),
                     client_factory=lambda: client)
    app.state.labeling_assistant = "rules"
    app.state.bench_assistant = "rules"
    tc = TestClient(app)
    got = tc.get("/api/projects").json()
    if not any(Path(p["path"]).resolve() == Path(project).resolve() for p in got["projects"]):
        r = tc.post("/api/projects", json={"path": str(project), "name": name,
                                           "description": "copies of the real-data demo folders"})
        print("project:", r.json().get("id"), r.json().get("n_experiments"), "experiments", flush=True)
    return app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True, help="a scratch folder for the server's data")
    ap.add_argument("--project", required=True, help="a folder of experiment folders (copies, not the originals)")
    ap.add_argument("--port", type=int, default=8826)
    args = ap.parse_args()
    import uvicorn
    app = build(Path(args.home).expanduser(), Path(args.project).expanduser())
    print(f"http://127.0.0.1:{args.port}/app/", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
