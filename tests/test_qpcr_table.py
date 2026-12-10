"""The qPCR well table (web_qpcr.py, qpcrtable.js): the wells and settings of a finished analysis, edits of single
wells (sample, target, Ct, left out) recorded as qpcr_load's overrides, a dry run that recomputes the results
without saving, a new version with the edits that equals the dry run, and the same edits in an analysis built by
hand. Every edit is listed in a finding."""

import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from benchanalyst import tools_qpcr  # noqa: F401
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import qpcr
from benchanalyst.synth_qpcr import make_run
from benchanalyst.web import create_app
from conftest import ScriptedClient
from test_lab import _wait


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("qt")
    task = tmp / "plate"
    info = make_run(task, seed=11)
    conditions = {s: {"treatment": g} for s, g in info["samples"].items()}

    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "noted"})
                for f in res["open_findings"]] or [("list_artifacts", {"prefix": "qpcr/IL6/group"})]
    steps = [
        [("qpcr_load", {})],
        [("record_conditions", {"conditions": conditions})],
        [("qpcr_relative_expression", {"reference_genes": ["GAPDH", "ACTB"], "control_group": "vehicle"})],
        [("qpcr_write_table", {"filename": "fold_changes.csv", "what": "fold_changes"})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": "LPS raised IL6 [[qpcr/IL6/group/LPS/fold_change]]-fold."})],
    ]
    client = ScriptedClient(steps)
    home = tmp / "home"
    c = TestClient(create_app(home, AgentConfig(max_turns=20), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(task)], "title": "qPCR"}).json()["id"]
    st = _wait(c, jid, timeout=90)
    assert st["status"] == "finished", st
    return type("Run", (), {"c": c, "jid": jid, "home": home, "task": task, "info": info})


def _stored(run_dir, aid):
    a = ArtifactStore.load(run_dir).get(aid)
    return None if a is None else a.value


def test_the_table_has_every_well_the_settings_and_the_results(run):
    t = run.c.get(f"/api/runs/{run.jid}/qpcr/table").json()
    assert len(t["wells"]) > 40 and {"well", "sample", "target", "ct"} <= set(t["wells"][0])
    assert t["expression"]["reference_genes"] == ["GAPDH", "ACTB"] and t["expression"]["control_group"] == "vehicle"
    assert {"IL6", "GAPDH"} <= set(t["targets"]) and t["results"] and not t["overrides"]


def test_a_dry_run_with_edited_wells_then_a_new_version_with_the_same_numbers(run):
    t = run.c.get(f"/api/runs/{run.jid}/qpcr/table").json()
    il6 = [w for w in t["wells"] if w["target"] == "IL6" and w["task"] == "unknown" and w["ct"] is not None]
    a, b = il6[0], il6[1]
    edits = {a["well"]: {"ct": round(a["ct"] - 2.0, 3)}, b["well"]: {"omit": "bubble in the well"}}
    change = [{"kind": "qpcr_wells", "wells": edits}]
    p = run.c.post(f"/api/runs/{run.jid}/qpcr/table/preview", json={"changes": change}).json()
    assert not p["errors"], p["errors"]
    assert p["overrides"] == edits
    wa = next(w for w in p["wells"] if w["well"] == a["well"])
    wb = next(w for w in p["wells"] if w["well"] == b["well"])
    assert wa["ct"] == pytest.approx(a["ct"] - 2.0, abs=1e-3) and wb["excluded"] == "bubble in the well"
    assert any(f["code"] == "qpcr.wells_edited" for f in p["findings"])
    fc_before = {(r["sample"], r["target"]): r["fold_change"] for r in t["results"]}
    fc_after = {(r["sample"], r["target"]): r["fold_change"] for r in p["results"]}
    assert fc_after[(a["sample"], "IL6")] != pytest.approx(fc_before[(a["sample"], "IL6")])
    # nothing saved: the analysis is as it was
    assert run.c.get(f"/api/runs/{run.jid}/qpcr/table").json()["overrides"] == {}
    new = run.c.post(f"/api/runs/{run.jid}/regate", json={"changes": change}).json()["id"]
    assert _wait(run.c, new, timeout=90)["status"] == "finished"
    nd = run.home / "runs" / new
    got = _stored(nd, f"qpcr/IL6/{a['sample']}/fold_change")
    assert got == pytest.approx(fc_after[(a["sample"], "IL6")], rel=1e-6)
    t2 = run.c.get(f"/api/runs/{new}/qpcr/table").json()
    assert t2["overrides"] == edits
    assert "well table edited" in (nd / "report.md").read_text()


def test_renaming_a_sample_and_switching_the_reference_gene(run):
    t = run.c.get(f"/api/runs/{run.jid}/qpcr/table").json()
    unk = [x for x in t["wells"] if x["target"] == "IL6" and x["task"] == "unknown"]
    w, other = unk[0], next(x for x in unk if x["sample"] != unk[0]["sample"])
    n_other = sum(1 for x in unk if x["sample"] == other["sample"])
    # the well belongs to another sample (a pipetting map error), and GAPDH alone is the reference
    changes = [{"kind": "qpcr_wells", "wells": {w["well"]: {"sample": other["sample"]}}},
               {"kind": "qpcr_reference_genes", "genes": ["GAPDH"]}]
    p = run.c.post(f"/api/runs/{run.jid}/qpcr/table/preview", json={"changes": changes}).json()
    assert not p["errors"], p["errors"]
    rep = next(r for r in p["replicates"] if r["sample"] == other["sample"] and r["target"] == "IL6")
    assert rep["n_wells"] == n_other + 1 and p["expression"]["reference_genes"] == ["GAPDH"]
    # a sample with no recorded group is said, not guessed
    bad = run.c.post(f"/api/runs/{run.jid}/qpcr/table/preview", json={"changes": [
        {"kind": "qpcr_wells", "wells": {w["well"]: {"sample": "renamed"}}}]}).json()
    assert any("renamed" in e for e in bad["errors"])


def test_an_unknown_well_is_refused(run):
    r = run.c.post(f"/api/runs/{run.jid}/qpcr/table/preview",
                   json={"changes": [{"kind": "qpcr_wells", "wells": {"Z99": {"ct": 20}}}]})
    assert r.status_code == 400 and "Z99" in r.json()["detail"]


def test_by_hand_the_steps_change(run):
    mid = run.c.post("/api/manual/from-run", json={"run": run.jid}).json()["id"]
    t = run.c.get(f"/api/runs/{mid}/qpcr/table").json()
    w = next(x for x in t["wells"] if x["target"] == "IL6" and x["task"] == "unknown")
    r = run.c.post(f"/api/manual/{mid}/qpcr-changes", json={"changes": [
        {"kind": "qpcr_wells", "wells": {w["well"]: {"omit": True}}}, {"kind": "qpcr_method", "method": "pfaffl"}]})
    assert r.status_code == 200, r.text
    t2 = run.c.get(f"/api/runs/{mid}/qpcr/table").json()
    assert t2["overrides"] == {w["well"]: {"omit": True}} and t2["expression"]["method"] == "pfaffl"
    assert next(x for x in t2["wells"] if x["well"] == w["well"])["excluded"] == "left out in the well table"


def test_overrides_replay_from_the_recipe(tmp_path):
    task = tmp_path / "plate"
    info = make_run(task, seed=3)
    s = qpcr.QpcrSession(ArtifactStore(tmp_path / "out"))
    w0 = None
    s.load(["results.csv"], lambda n: task / n)
    w0 = s.wells[(s.wells.target == "IL6") & (s.wells.task == "unknown")].iloc[0]
    s2 = qpcr.QpcrSession(ArtifactStore(tmp_path / "out2"))
    s2.load(["results.csv"], lambda n: task / n, overrides={w0.well: {"target": "IL6b", "ct": 30.0}})
    row = s2.wells[s2.wells.well == w0.well].iloc[0]
    assert row.target == "IL6b" and row.ct == 30.0 and bool(row.detected)
    assert s2.ops[0]["overrides"] == {w0.well: {"target": "IL6b", "ct": 30.0}}
    s3 = qpcr.QpcrSession(ArtifactStore(tmp_path / "out3"))
    s3.load(["results.csv"], lambda n: task / n, overrides={w0.well: {"ct": None}})
    assert not bool(s3.wells[s3.wells.well == w0.well].iloc[0].detected)
    assert isinstance(info, dict) and isinstance(s3.wells, pd.DataFrame)
