"""Steering a running analysis: the scientist's message reaches the agent before its next step, is logged, and is
kept in the report."""

import json
import threading
import time

from fastapi.testclient import TestClient

from benchanalyst import agent
from benchanalyst.agent import AgentConfig
from benchanalyst.web import create_app
from conftest import ScriptedClient
from test_lab import _gating, _wait


def test_message_reaches_the_next_step_and_the_report(flow_dir, tmp_path):
    box = [[], ["the control is s1"], []]
    calls = iter(box + [[]] * 50)
    client = ScriptedClient([[("list_files", {})]] + _gating(review=False))
    meta = agent.analyze(flow_dir.path, tmp_path / "run", AgentConfig(max_turns=25), client=client,
                         inbox=lambda: next(calls))
    assert meta["finished"]
    assert meta["steering"] == [{"turn": 2, "text": "the control is s1"}]
    conv = client.seen[-1]                     # the whole conversation (seen holds the live list)
    i = next(k for k, m in enumerate(conv) if m["role"] == "user" and "the control is s1" in m["content"])
    assert sum(m["role"] == "assistant" for m in conv[:i]) == 1   # delivered right after the first step
    rep = (tmp_path / "run" / "report.md").read_text()
    assert "Instructions from the scientist during the analysis" in rep and "the control is s1" in rep
    ev = [json.loads(x) for x in (tmp_path / "run" / "trajectory.jsonl").read_text().splitlines()]
    assert any(e["event"] == "steer" and e["text"] == "the control is s1" for e in ev)


def test_web_message_while_running(flow_dir, tmp_path):
    ready, go = threading.Event(), threading.Event()

    def wait_for_message(messages):
        ready.set()
        go.wait(10)
        return [("list_files", {})]
    client = ScriptedClient([wait_for_message] + _gating(review=False))
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=25), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(flow_dir.path)], "title": "steer"}).json()["id"]
    assert ready.wait(10)
    for _ in range(50):
        if c.get(f"/api/runs/{jid}").json()["steerable"]:
            break
        time.sleep(0.1)
    assert c.post(f"/api/runs/{jid}/message", json={"text": "  "}).status_code == 400
    r = c.post(f"/api/runs/{jid}/message", json={"text": "exclude s3, it clogged"})
    assert r.status_code == 200 and r.json()["pending"] == 1
    assert c.get(f"/api/runs/{jid}").json()["pending_messages"] == ["exclude s3, it clogged"]
    go.set()
    st = _wait(c, jid)
    assert st["status"] == "finished"
    assert any(m.get("from") == "scientist" and m["text"] == "exclude s3, it clogged" for m in st["messages"])
    conv = client.seen[-1]
    i = next(k for k, m in enumerate(conv) if m["role"] == "user" and "exclude s3, it clogged" in m["content"])
    assert sum(m["role"] == "assistant" for m in conv[:i]) == 1
    assert c.post(f"/api/runs/{jid}/message", json={"text": "too late"}).status_code == 409
