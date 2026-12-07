"""'Adjust' on a finished analysis of any assay: its review cards rebuilt without the model, and a new version made
from the scientist's answers."""

import json

from fastapi.testclient import TestClient

from benchanalyst import synth_platereader as synth
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.web import create_app
from conftest import ScriptedClient
from test_lab import _gating, _wait


def _plate_steps():
    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat"})
                for f in res["open_findings"]] or [("list_artifacts", {"prefix": "plate/viability/qc"})]
    report = "CMP-A IC50 [[plate/viability/CMP-A/ic50]] ([[plate/viability/CMP-A/ic50_type]])."
    return [
        [("plate_load", {"plate_file": "viability.csv", "layout_file": "viability_layout.csv", "name": "viability",
                         "readout": "luminescence"})],
        [("plate_dose_response", {"plate": "viability"})],
        [("plate_write_table", {"filename": "ic50.csv", "what": "ic50",
                                "columns": ["compound", "ic50", "ci_low", "ci_high", "hill", "status"]})],
        [("verify", {})], ack_all, [("finish", {"report": report})]]


def test_adjust_plate_run_without_the_model(tmp_path):
    task = tmp_path / "plates"
    synth.make_task(task, seed=1, parts=("viability",))
    client = ScriptedClient(_plate_steps())
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=12), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(task)], "title": "viability"}).json()["id"]
    assert _wait(c, jid)["status"] == "finished"
    d = c.get(f"/api/runs/{jid}/adjust")
    assert d.status_code == 200, d.text
    kinds = [r["kind"] for r in d.json()["reviews"]]
    assert kinds == ["plate"]
    plate = d.json()["reviews"][0]
    assert plate["curves"] and plate["plates"]
    r = c.post(f"/api/runs/{jid}/adjust", json={"responses": [{"kind": "plate", "decision": "adjust", "ic50": "absolute"}]})
    assert r.status_code == 200, r.text
    st = _wait(c, r.json()["id"])
    assert st["status"] == "finished" and st["parent"] == jid
    store = ArtifactStore.load(tmp_path / "home" / "runs" / r.json()["id"])
    assert store.get("plate/viability/CMP-A/ic50_type").value == "absolute"
    assert c.post(f"/api/runs/{jid}/adjust", json={"responses": [{"kind": "plate", "decision": "approve"}]}).status_code == 400


def test_adjust_flow_run_lists_the_gates(flow_dir, tmp_path):
    client = ScriptedClient(_gating(review=False))
    c = TestClient(create_app(tmp_path / "home", AgentConfig(max_turns=20), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(flow_dir.path)], "title": "flow"}).json()["id"]
    assert _wait(c, jid)["status"] == "finished"
    d = c.get(f"/api/runs/{jid}/adjust").json()
    assert d["reviews"][0]["kind"] == "gates" and any(g["name"] == "T" for g in d["reviews"][0]["gates"])
