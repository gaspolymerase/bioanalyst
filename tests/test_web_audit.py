"""The run audit in the app (web_audit.py, desktop/ui/audit.js): GET/POST /api/runs/<id>/audit give PASS / REVIEW /
FAIL with the failed and review items, the numbers the AI chose and the input-data signs; a tampered output file
turns the badge to FAIL; the replay runs on request."""

import json
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from benchanalyst.agent import AgentConfig
from benchanalyst.web import create_app
from test_seal_export import finished_run


@pytest.fixture(scope="module")
def app_run(tmp_path_factory):
    base = tmp_path_factory.mktemp("webaudit")
    home = base / "home"
    app = create_app(home, AgentConfig(max_turns=5), client_factory=lambda: None)
    finished_run(base / "data", home / "runs" / "r1")
    return TestClient(app), app, home


def test_audit_endpoint_gives_verdict_and_details(app_run):
    c, app, home = app_run
    r = c.get("/api/runs/r1/audit", params={"wait": True})
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["state"] == "done" and a["verdict"] in ("PASS", "REVIEW") and a["current"], a
    assert not a["fails"]
    assert {"reviews", "notes", "chosen_numbers", "chosen_total", "forensics", "totals", "replay", "seal"} <= set(a)
    assert a["totals"].get("traced") == 4 and a["replay"] == {"ran": False}
    assert a["seal"]["present"] and a["seal"]["signature_ok"]
    assert all({"tool", "arg", "value"} <= set(x) for x in a["chosen_numbers"])
    assert (home / "runs" / "r1" / "audit.json").exists() and (home / "runs" / "r1" / "AUDIT.md").exists()
    # cached while nothing changed
    assert c.get("/api/runs/r1/audit").json()["at"] == a["at"]
    assert callable(app.state.audit_start)


def test_tampered_output_turns_fail_and_replay_on_request(app_run):
    c, app, home = app_run
    run = home / "runs" / "r1"
    out = pd.read_csv(run / "summary.csv")
    good = out.copy()
    out.loc[0, "p"] = 0.0123
    out.to_csv(run / "summary.csv", index=False)
    try:
        a = c.post("/api/runs/r1/audit", json={"wait": True}).json()
        assert a["state"] == "done" and a["verdict"] == "FAIL", a
        checks = {f["check"] for f in a["fails"]}
        assert {"trace", "outputs"} & checks, a["fails"]
        assert any("0.0123" in f["text"] for f in a["fails"])
    finally:
        good.to_csv(run / "summary.csv", index=False)
    a = c.post("/api/runs/r1/audit", json={"wait": True, "replay": True}).json()
    assert a["replay"]["ran"] and a["replay"]["ok"], a["replay"]
    assert a["replay"]["artifacts"]["mismatch"] == 0


def test_not_finished_and_unknown_runs(app_run):
    c, app, home = app_run
    (home / "runs" / "r2").mkdir()
    assert c.get("/api/runs/r2/audit").json()["state"] == "not_finished"
    assert c.post("/api/runs/r2/audit", json={}).status_code == 409
    assert c.get("/api/runs/nope/audit").status_code == 404


def test_ui_loads_the_audit_module():
    ui = Path(__file__).resolve().parents[1] / "desktop" / "ui"
    html = (ui / "index.html").read_text()
    assert 'src="audit.js"' in html and 'href="audit.css"' in html
    js = (ui / "audit.js").read_text()
    assert "/audit" in js and "window.BAAudit" in js
    assert "BAAudit?.badge" in (ui / "app.js").read_text() and "BAAudit?.mount" in (ui / "results.js").read_text()
