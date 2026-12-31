import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import flowio
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# subprocesses (reproduce.py) import the checkout under test too, not whichever checkout the venv's editable install
# points to (a worktree shares the main checkout's venv)
os.environ["PYTHONPATH"] = os.pathsep.join(x for x in (str(Path(__file__).resolve().parents[1]),
                                                       os.environ.get("PYTHONPATH")) if x)


def pytest_configure(config):
    """calcium_detect_rois method 'auto' uses Cellpose-SAM when its weights are on this computer: the tests see an
    empty model folder, so their results never depend on what a developer has downloaded. A developer's own folder,
    if set, is kept in BA_TEST_CELLPOSE_MODELS for the test that runs the real model (skipped without it). (A hook,
    not module code: desktop/dev/demo_server.py imports this file for its demo data.)"""
    if os.environ.get("CELLPOSE_LOCAL_MODELS_PATH") and "BA_TEST_CELLPOSE_MODELS" not in os.environ:
        os.environ["BA_TEST_CELLPOSE_MODELS"] = os.environ["CELLPOSE_LOCAL_MODELS_PATH"]
    os.environ["CELLPOSE_LOCAL_MODELS_PATH"] = tempfile.mkdtemp(prefix="ba-test-cellpose-")
    # runs finished in tests are anchored (anchor.py) in a temporary home, never in the developer's ~/.bioanalyst
    os.environ["BIOANALYST_HOME"] = tempfile.mkdtemp(prefix="ba-test-home-")
    config.addinivalue_line("markers", "slow: a long test (still run by default; -m 'not slow' leaves it out)")

CHANNELS = ["FL1-H", "FL2-H", "FL3-H"]
STAINS = ["CD3 FITC", "CD19 PE", "PI"]


def write_fcs(path, x, stains=STAINS):
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, x.astype(np.float32).flatten().tolist(), channel_names=CHANNELS,
                          opt_channel_names=stains, metadata_dict={"$CYT": "test"})


def synth_sample(rng, n=4000, frac_t=0.5, frac_dead=0.05):
    """T cells (CD3 high), B cells (CD19 high), dead cells (PI high). Returns events, truth labels."""
    n_dead = int(n * frac_dead)
    n_live = n - n_dead
    n_t = int(n_live * frac_t)
    n_b = n_live - n_t
    t = np.column_stack([rng.normal(700, 40, n_t), rng.normal(150, 40, n_t), rng.normal(120, 50, n_t)])
    b = np.column_stack([rng.normal(150, 40, n_b), rng.normal(700, 40, n_b), rng.normal(120, 50, n_b)])
    d = np.column_stack([rng.normal(400, 150, n_dead), rng.normal(400, 150, n_dead), rng.normal(800, 60, n_dead)])
    x = np.clip(np.vstack([t, b, d]), 0, 1023)
    lab = np.array(["T"] * n_t + ["B"] * n_b + ["dead"] * n_dead)
    perm = rng.permutation(n)
    return x[perm], lab[perm]


TASK = """# Test task

Three FCS files (s1, s2, s3) of blood. Panel: FL1-H CD3 FITC (T cells), FL2-H CD19 PE
(B cells), FL3-H PI (dead cells).

Report the percentage of live cells that are T cells for each sample in `summary.csv`
with columns `subject,pct_t_of_live`.
"""


@pytest.fixture
def flow_dir(tmp_path):
    rng = np.random.default_rng(1)
    d = tmp_path / "flow"
    d.mkdir()
    truth = {}
    for i, ft in enumerate([0.3, 0.5, 0.7], start=1):
        x, lab = synth_sample(rng, frac_t=ft)
        write_fcs(d / f"s{i}.fcs", x)
        truth[f"s{i}"] = lab
    (d / "task.md").write_text(TASK)
    return SimpleNamespace(path=d, truth=truth)


# ----------------------------------------------------------- scripted model
def _last_finish(steps):
    """A refused finish is called again, as a model would: the script's last finish step, if any."""
    for s in reversed(steps):
        if isinstance(s, list) and any(n == "finish" for n, _ in s):
            return s
    return None


class ScriptedClient:
    """Stands in for the OpenAI client: replays a list of steps.

    Each step is a list of (tool name, args) or a callable(messages) returning one,
    or a string (a text-only turn).
    """

    def __init__(self, steps):
        self.steps = list(steps)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        self.n = 0
        self.seen = []
        self.critic_prompts = []
        self.critic_reply = '{"issues": []}'

    def create(self, model, messages, tools=None, **kw):
        if tools is None:  # the critic: no tools, answers with JSON; does not use a scripted step
            self.critic_prompts.append(messages[-1]["content"])
            msg = SimpleNamespace(content=self.critic_reply, tool_calls=None)
            return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")], usage=None)
        self.seen.append(messages)
        last = messages[-1] if messages else {}
        if last.get("role") == "tool" and str(last.get("content", "")).startswith("error: a scientist is following"):
            # finish was refused until the reviews are offered: a model would call finish again (scripts that want
            # the reviews call them themselves); this does not use up a scripted step
            prev = next(m for m in reversed(messages) if m.get("role") == "assistant" and m.get("tool_calls"))
            import json
            calls = [(c["function"]["name"], json.loads(c["function"]["arguments"])) for c in prev["tool_calls"]]
            msg = SimpleNamespace(content="", tool_calls=[
                SimpleNamespace(id=f"r{self.n}_{j}", function=SimpleNamespace(name=nm, arguments=json.dumps(a)))
                for j, (nm, a) in enumerate(calls)])
            return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")],
                                   usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5))
        step = self.steps[self.n] if self.n < len(self.steps) else _last_finish(self.steps) or "nothing left to do"
        self.n += 1
        if callable(step):
            step = step(messages)
        if isinstance(step, str):
            msg = SimpleNamespace(content=step, tool_calls=None)
        else:
            import json
            msg = SimpleNamespace(content="", tool_calls=[
                SimpleNamespace(id=f"c{self.n}_{j}", function=SimpleNamespace(name=nm, arguments=json.dumps(a)))
                for j, (nm, a) in enumerate(step)])
        usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")], usage=usage)
