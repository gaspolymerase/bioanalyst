"""The status lights and alerts: the server reports a run waiting at a review card (a checkpoint, a decide card) or
an ask_user question as needing the scientist, with what it waits for, in /api/runs and /api/tree; the interface's
decisions (status.js: the mapping, transitions without duplicate alerts, "seen" per run, the title count) run under
node.
"""

import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from benchanalyst.agent import AgentConfig
from benchanalyst.web import create_app
from conftest import ScriptedClient
from test_agent import _steps
from test_phase2 import REPORT, _checkpoint_steps

ROOT = Path(__file__).resolve().parents[1]


def _until(c, jid, ok, t=60):
    t0 = time.time()
    while time.time() - t0 < t:
        st = c.get(f"/api/runs/{jid}").json()
        if ok(st):
            return st
        time.sleep(0.05)
    raise AssertionError(f"run did not get there: {st['status']}")


def _tree_row(c, jid):
    t = c.get("/api/tree").json()
    rows = t["inbox"] + [a for p in t["projects"] for a in p["analyses"]]
    return next(a for a in rows if a["latest"] == jid)


def _run_row(c, jid):
    return next(r for r in c.get("/api/runs").json()["runs"] if r["id"] == jid)


def test_a_review_checkpoint_needs_the_scientist(flow_dir, tmp_path):
    client = ScriptedClient(_checkpoint_steps(REPORT))
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=30), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(flow_dir.path)], "title": "checkpoints",
                                          "checkpoints": True}).json()["id"]
    _until(c, jid, lambda st: (st["review"] or {}).get("kind") == "labels_sheet")
    r = _run_row(c, jid)
    assert r["status"] == "running" and r["waiting_for_answer"] is True        # the thread runs; the scientist is asked
    assert r["needs"] == {"kind": "labels_sheet", "id": "r1", "title": "Confirm the sample labels"}
    assert isinstance(r["changed"], float)
    row = _tree_row(c, jid)
    assert row["status"] == "waiting" and row["needs"]["title"] == "Confirm the sample labels" and row["error"] is None
    live = next(j for j in c.get("/api/runs").json()["jobs"] if j["id"] == jid)
    assert live["waiting_for_answer"] is True
    # the plan checkpoint is a second card: a new id, so the interface alerts again
    c.post(f"/api/runs/{jid}/review", json={"decision": "approve"})
    _until(c, jid, lambda st: (st["review"] or {}).get("kind") == "plan")
    row = _tree_row(c, jid)
    assert row["status"] == "waiting" and row["needs"]["kind"] == "plan" and row["needs"]["id"] == "r2"
    c.post(f"/api/runs/{jid}/review", json={"decision": "approve"})
    st = _until(c, jid, lambda st: st["status"] in ("finished", "stopped", "error"))
    assert st["status"] == "finished", st.get("error")
    row = _tree_row(c, jid)
    assert row["status"] == "finished" and row["needs"] is None and row["changed"] >= r["changed"]
    assert _run_row(c, jid)["waiting_for_answer"] is False


def test_a_question_needs_the_scientist(flow_dir, tmp_path):
    steps = _steps("T cells: [[flow/metric/pct_t_of_live/s1]].")
    steps.insert(1, [("ask_user", {"question": "Is s1 the control?", "options": ["yes", "no"]})])
    client = ScriptedClient(steps)
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=20), client_factory=lambda: client))
    d = tmp_path / "data"
    shutil.copytree(flow_dir.path, d)
    jid = c.post("/api/runs/local", json={"paths": [str(d)], "title": "asks"}).json()["id"]
    _until(c, jid, lambda st: st["question"])
    row = _tree_row(c, jid)
    assert row["status"] == "waiting"
    assert row["needs"] == {"kind": "question", "id": None, "title": "Is s1 the control?"}
    c.post(f"/api/runs/{jid}/answer", json={"answer": "yes"})
    st = _until(c, jid, lambda st: st["status"] in ("finished", "stopped", "error"))
    assert st["status"] == "finished"
    assert _tree_row(c, jid)["needs"] is None


def test_a_model_server_failure_is_reported_as_the_error(flow_dir, tmp_path):
    def down(_messages):
        raise ConnectionError("Connection refused")
    client = ScriptedClient([[("read_file", {"name": "task.md"})], down])
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=10), client_factory=lambda: client))
    d = tmp_path / "data"
    shutil.copytree(flow_dir.path, d)
    jid = c.post("/api/runs/local", json={"paths": [str(d)], "title": "server down"}).json()["id"]
    st = _until(c, jid, lambda st: st["status"] in ("finished", "stopped", "error"))
    assert st["status"] == "stopped"                     # the agent stops and says why; the light shows it as an error
    row = _tree_row(c, jid)
    assert row["status"] == "stopped" and row["error"].startswith("ConnectionError: Connection refused. ")
    assert "by hand" in row["error"]                    # and what to do: the model's settings, or carry on by hand


def test_status_lights_logic_under_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    out = subprocess.run([node, "--test", str(ROOT / "tests" / "js" / "status_lights.test.mjs")],
                         capture_output=True, text=True, timeout=120, cwd=ROOT)
    assert out.returncode == 0, out.stdout[-4000:] + out.stderr[-2000:]
    assert "# fail 0" in out.stdout or "fail 0" in out.stdout
