"""A small demo server for BenchAnalyst beyond the standard pipeline (desktop/dev/beyond_walkthrough.py): a finished
scRNA-seq analysis (PBMC-like, control vs treated, DE in one population) and a folder to start an Auto run on, with a
scripted stand-in for the model. It answers the bench's words-to-steps question as a local Qwen model does (a think
block, then the JSON wrapped in a sentence with a trailing comma), runs the scRNA script in Auto mode and writes an
"Also found" section citing what the exploration stored. Every number comes from the tools, as in a real run.

    .venv/bin/python desktop/dev/demo_beyond.py --home <scratch>/ba-beyond --port 8825
"""

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import demo_assays  # noqa: E402
from demo_server import DemoClient  # noqa: E402

from benchanalyst.agent import AgentConfig  # noqa: E402
from benchanalyst.web import create_app  # noqa: E402

TITLE = "PBMC scRNA, treated vs control"
KEY = "scRNA-seq analysis task"                  # the synthetic folder's sheet title


class BeyondClient(DemoClient):
    """DemoClient plus the two answers this demo needs: the bench's suggestion question (no tools) and the Auto
    exploration's write-up (the also_found tool)."""

    def create(self, model, messages, tools=None, **kw):
        last = str(messages[-1]["content"]) if messages else ""
        if tools is None and "Steps that can be ADDED" in last:
            ann = re.search(r'"step": "(s\d+)", "name": "Name the cell types"', last)
            con = re.search(r'"default_contrast": (\{[^}]*\})', last)
            c = json.loads(con.group(1)) if con else {}
            reply = {"suggestions": [], "add_steps": [{"tool": "scrna_pseudobulk_de", "args": {
                "cell_type": "each", "group_key": c.get("group_key"), "group_a": c.get("group_a"),
                "group_b": c.get("group_b")}, "why": "Differential expression in every population between the two "
                                                     "conditions, with the donors as replicates."}],
                "show": [{"step": ann.group(1), "why": "The cell types named in this step, labelled on the UMAP."}]
                if ann else [], "answer": "The labelled populations are already drawn; differential expression per "
                                          "population can be added as a new version."}
            text = json.dumps(reply)[:-1] + ',}'             # a trailing comma, as local models write it
            return self._reply("<think>They want the labelled UMAP and DE per population.</think>\nHere you go:\n"
                               f"```json\n{text}\n```")
        if tools is not None and any(t["function"]["name"] == "also_found" for t in tools):
            user = next(m["content"] for m in messages if m["role"] == "user")
            n_sig = re.findall(r"\[\[([^\]]+/n_sig)\]\]", user)
            fdr = re.findall(r"\[\[([^\]]+/fdr)\]\]", user)
            bullets = [f"- Exploratory: {i.split('/')[3].replace('_', ' ')} had [[{i}]] genes at the FDR threshold "
                       "between the conditions." for i in n_sig[:4]]
            if fdr:
                bullets.append(f"- The smallest composition FDR was [[{fdr[0]}]]: no cell type's share differs "
                               "beyond chance (exploratory).")
            return self._reply("", [("also_found", {"section": "\n".join(bullets) or "- Exploratory: nothing stood "
                                                    "out beyond the question."})])
        return super().create(model, messages, tools=tools, **kw)


def build(home):
    from benchanalyst.synth_scrna import make_dataset
    home = Path(home)
    if home.exists():
        shutil.rmtree(home)
    (home / "runs").mkdir(parents=True)
    data = home.parent / (home.name + "-data")
    shutil.rmtree(data, ignore_errors=True)
    make_dataset(data / "pbmc", seed=6, n_cells=300)
    shutil.copytree(data / "pbmc", data / "pbmc-auto")             # the folder an Auto run starts on
    rid, meta = demo_assays._finished(home, data / "pbmc", TITLE, demo_assays.scrna_steps())
    print(f"{TITLE}: {'finished' if meta.get('finished') else 'stopped'} {rid}", flush=True)
    client = BeyondClient({KEY: demo_assays.scrna_steps()})
    app = create_app(home, AgentConfig(max_turns=30, base_url="http://127.0.0.1:31800/v1", model="demo-scripted"),
                     client_factory=lambda: client)
    app.state.labeling_assistant = "rules"
    print("auto data:", data / "pbmc-auto", flush=True)
    return app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True, help="a scratch folder (runs go here)")
    ap.add_argument("--port", type=int, default=8825)
    args = ap.parse_args()
    import uvicorn
    app = build(args.home)
    print(f"http://127.0.0.1:{args.port}/app/", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
