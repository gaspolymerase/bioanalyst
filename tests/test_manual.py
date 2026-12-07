"""Analyses built by hand (manual.py), who decides (whodecides.py) and the hand-over between the scientist and the AI.

- A flow, an ELISA and a qPCR analysis built by hand through the API with no model call: every step runs the tool the
  agent uses, is recorded with its actor, the report and methods are written without a model and name the scientist,
  and reproduce.py replays it.
- The AI continues a manual analysis (scripted client) with the scientist's steps given, and hands back.
- Per-decision modes in an AI run: "I decide" holds the gates for the scientist; "AI suggests, I confirm" confirms.
- The lab's defaults and the overrides (analysis, step), and the review switches mapped into the model.
- Batch runs are unchanged: no Decider, no actors, no new prompt text or tools.
"""

import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from benchanalyst import agent, manual, revise
from benchanalyst import tools as T
from benchanalyst import whodecides as wd
from benchanalyst.agent import AgentConfig
from benchanalyst.web import create_app
from conftest import TASK, ScriptedClient, synth_sample, write_fcs


class NoModel:
    """A client that fails the test if anything asks a model."""

    def __init__(self):
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        self.calls = 0

    def create(self, *a, **k):
        self.calls += 1
        raise AssertionError("a model was called")


def _app(home, client=None, **kw):
    return create_app(home, AgentConfig(model="scripted", max_turns=30), client_factory=(lambda: client) if client
                      else (lambda: NoModel()), **kw)


def _flow_data(d, fracs=(0.3, 0.5, 0.7), seed=1, sheet=TASK):
    d.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    for i, ft in enumerate(fracs, start=1):
        x, _ = synth_sample(rng, frac_t=ft)
        write_fcs(d / f"s{i}.fcs", x)
    (d / "task.md").write_text(sheet)
    return d


def _comp_data(d):
    """Six compensated-flow samples (c1-c3, c4-c6) whose files carry a spillover matrix."""
    from benchanalyst.synth_flow_comp import make_comp_dataset
    make_comp_dataset(d, n_samples=3, seed=4)
    other = d.parent / (d.name + "-b")
    make_comp_dataset(other, n_samples=3, seed=9, task=False)
    for i in range(1, 4):
        shutil.copy(other / f"c{i}.fcs", d / f"c{i + 3}.fcs")
    return d


def _wait(c, jid, until, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = c.get(f"/api/runs/{jid}").json()
        if until(st):
            return st
        time.sleep(0.05)
    raise AssertionError(f"timed out; last status {st['status']}")


def _numbers(run):
    return {x["id"]: x["value"] for x in json.loads((Path(run) / "artifacts.json").read_text()) if x["kind"] == "number"}


def _handle_findings(c, jid, handling="noted"):
    """Say how each open finding is handled, the verifier's included (as the Finish panel asks)."""
    for _ in range(5):
        st = c.get(f"/api/manual/{jid}?check=true").json()
        if not st["open_findings"]:
            return st
        for f in st["open_findings"]:
            r = c.post(f"/api/manual/{jid}/acknowledge", json={"key": f["key"], "handling": handling})
            assert r.status_code == 200, r.text
    raise AssertionError("findings still open")


def _reproduce(run, data, tmp_path):
    rep = tmp_path / "rep"
    p = subprocess.run([sys.executable, str(Path(run) / "reproduce.py"), str(data), str(rep)], capture_output=True,
                       text=True)
    assert p.returncode == 0, p.stderr[-2000:]
    return rep


# ------------------------------------------------------------------ the registry: palette and forms
def test_palette_covers_every_step_a_scientist_can_add():
    from benchanalyst import step_meta as sm
    groups = manual.palette("flow")
    assert groups[0]["assay"] == "flow" and groups[1]["assay"] == "study"
    ops = {s["op"] for g in groups for st in g["stages"] for s in st["steps"]}
    want = {op for op in T.TOOLS if sm.meta_for(op).kind != "hidden" and op not in manual.NOT_BY_HAND}
    assert ops == want and len(ops) > 120
    for g in groups:
        for st in g["stages"]:
            for s in st["steps"]:
                assert s["name"] and "{" not in s["name"] and "_" not in s["name"], s
                assert s["help"] and len(s["help"]) <= 175 and "_" not in s["help"], s     # no code names
    flow = {s["op"]: s for st in groups[0]["stages"] for s in st["steps"]}
    assert flow["flow_gate"]["name"] == "Gate a population" and flow["flow_gate"]["kind"] == "gates"
    stages = [st["stage"] for st in groups[0]["stages"]]
    assert stages.index("load") < stages.index("analysis") < stages.index("output")


def test_forms_come_from_the_registry_with_choices_from_the_data(tmp_path):
    d = _flow_data(tmp_path / "flow")
    s = manual.Session.create(tmp_path / "run", d, title="t")
    s.add("flow_load", {})
    f = manual.form_for(s.ws, "flow_declare_panel")
    panel = next(p for p in f["params"] if p["key"] == "panel")
    assert panel["widget"] == "map" and panel["value"] == {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}
    s.add("flow_declare_panel", {"panel": panel["value"]})
    g = {p["key"]: p for p in manual.form_for(s.ws, "flow_gate")["params"]}
    assert g["rules"]["widget"] == "rules" and {c["value"] for c in g["rules"]["channels"]} >= {"CD3", "CD19", "PI"}
    assert g["parent"]["data_choices"] == ["root"] and g["name"]["required"]
    t = {p["key"]: p for p in manual.form_for(s.ws, "flow_set_transform")["params"]}
    assert t["kind"]["choices"] == ["none", "asinh", "log10"] and t["cofactor"]["min"] == 5 and t["cofactor"]["max"] == 2000
    with pytest.raises(manual.ManualError, match="between 5 and 2,000|between 5 and 2000"):
        manual.check_args(s.ws, "flow_set_transform", {"channel": "CD3", "kind": "asinh", "cofactor": 1})
    with pytest.raises(manual.ManualError, match="needed"):
        manual.check_args(s.ws, "flow_gate", {"name": "x"})
    with pytest.raises(manual.ManualError, match="no setting"):
        manual.check_args(s.ws, "flow_load", {"bogus": 1})
    # a look at the data while choosing a cut: the valley, per sample and its median, and a histogram (nothing stored)
    lk = manual.look(s.ws, "flow_gate", {"parent": "root", "rules": [{"channel": "PI"}]})
    assert lk["hints"][0]["valley"] and "Valley at" in lk["hints"][0]["text"] and lk["figures"]
    assert not any("hist" in k for k in s.ws.store.items)


# ------------------------------------------------------------------ a flow analysis by hand, no model at all
def test_flow_analysis_built_by_hand_through_the_api(tmp_path):
    data = _comp_data(tmp_path / "comp")
    nm = NoModel()
    c = TestClient(create_app(tmp_path / "home", AgentConfig(model="scripted"), client_factory=lambda: nm))
    jid = c.post("/api/manual/start", json={"data_dir": str(data), "title": "CD4 by hand"}).json()["id"]
    assert c.get(f"/api/runs/{jid}").json()["status"] == "open"
    key = c.get(f"/api/runs/{jid}/analysis").json()["key"]
    labels = {f"c{i}": {"group": "WT" if i <= 3 else "KO"} for i in range(1, 7)}
    assert c.put(f"/api/analyses/{key}/labels", json={"labels": labels}).status_code == 200   # Labels, by hand

    def step(op, args, **kw):
        r = c.post(f"/api/manual/{jid}/steps", json={"op": op, "args": args, **kw})
        assert r.status_code == 200, (op, r.text)
        return r.json()
    from benchanalyst.synth_flow_comp import LYMPH_POLYGON
    step("flow_load", {})
    step("flow_declare_panel", {"panel": {"FITC-A": "CD4 FITC", "PE-A": "CD8 PE"}})
    step("flow_compensate", {"matrix": "file"})
    step("flow_set_transform", {"channel": "FITC-A", "kind": "asinh", "cofactor": 150})
    step("flow_set_transform", {"channel": "PE-A", "kind": "asinh", "cofactor": 150})
    step("flow_gate_2d", {"name": "lymph", "parent": "root", "x": "FSC-A", "y": "SSC-A", "polygon": LYMPH_POLYGON})
    bad = c.post(f"/api/manual/{jid}/steps", json={"op": "flow_gate", "args": {
        "name": "CD4", "parent": "lymph", "rules": [{"channel": "CD4", "op": ">", "threshold": 400}]}})
    assert bad.status_code == 409 and "range" in bad.json()["detail"]          # the tool's own reason, not recorded
    step("flow_gate", {"name": "CD4", "parent": "lymph", "rules": [{"channel": "CD4", "op": ">", "threshold": 2.8}]})
    step("flow_metric", {"name": "pct_cd4_of_lymph", "numerator": "CD4", "denominator": "lymph"})
    form = c.get(f"/api/manual/{jid}/form", params={"op": "compare_groups"}).json()
    vals = {p["key"]: p["value"] for p in form["params"] if p["value"] not in (None, "", [], {})}
    assert vals["design"] == "two_group" and vals["value_id"] == "flow/metric/pct_cd4_of_lymph/{sample}"
    st = step("compare_groups", vals)
    assert [s["tool"] for s in st["steps"]][-2:] == ["record_conditions", "compare_groups"]   # groups from Labels
    st = step("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_cd4_of_lymph": "pct_cd4_of_lymph"}})
    _handle_findings(c, jid, "checked")
    run = Path(c.get(f"/api/runs/{jid}").json()["path"])
    tr = [json.loads(x) for x in (run / "trajectory.jsonl").read_text().splitlines()]
    assert all(e.get("actor") == "scientist" for e in tr) and len(revise._calls(run)) == len(tr) // 2
    bench = c.get(f"/api/runs/{jid}/bench").json()
    assert bench["manual"] and all(s["actor"] == "scientist" for s in bench["steps"])
    r = c.post(f"/api/manual/{jid}/finish", json={})
    assert r.status_code == 200, r.text
    assert c.get(f"/api/runs/{jid}").json()["status"] == "finished"
    rep = (run / "report.md").read_text()
    assert "## What was done" in rep and "Gate CD4 (the scientist)" in rep and "[[" not in rep
    body = rep.split("## Data-quality")[0]
    assert " · " not in body and "p = " in body          # no meta strings; the cited p-value keeps its "p ="
    methods = c.get(f"/api/runs/{jid}/methods").json()["markdown"]
    assert "**Who decided.**" in methods and "The scientist set the CD4 cut for CD4 at 2.8." in methods
    assert "The scientist set the lymph gate shape" in methods and "Welch's t-test" in methods
    assert "a locally served language model" not in methods and nm.calls == 0
    rec = json.loads((run / "recipe.json").read_text())
    assert rec["actors"][-1]["actor"] == "scientist" and any(a.get("decision") == "the CD4 cut for CD4 at 2.8"
                                                             for a in rec["actors"])
    assert json.loads((run / "environment.json").read_text())["decisions"] == {"scientist": 3, "ai": 0, "ai_confirmed": 0}
    p = _numbers(run)
    assert p["stats/pct_cd4_of_lymph/p"] is not None
    # reproduce.py replays it without the model
    got = _numbers(_reproduce(run, data, tmp_path))
    flow = {k: v for k, v in p.items() if k.startswith("flow/")}
    assert flow and {k: got.get(k) for k in flow} == flow
    # and it saves as a workflow that replays like any other
    from benchanalyst import workflows as wf_mod
    wf = c.post("/api/workflows", json={"run": jid, "name": "CD4 by hand"}).json()
    w = wf_mod.Workflows(tmp_path / "home").get(wf["slug"])
    meta = wf_mod.replay_flow(w, data, tmp_path / "wf-run")
    assert meta["finished"], meta
    again = _numbers(tmp_path / "wf-run")
    assert {k: again.get(k) for k in flow if "/metric/" in k} == {k: v for k, v in flow.items() if "/metric/" in k}


def test_edit_remove_reorder_undo_replay_from_the_files(tmp_path):
    d = _flow_data(tmp_path / "flow")
    s = manual.Session.create(tmp_path / "run", d, title="t")
    s.add("flow_load", {})
    s.add("flow_declare_panel", {"panel": {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}})
    s.add("flow_gate", {"name": "dead", "parent": "root", "rules": [{"channel": "PI", "op": ">", "threshold": 500}]})
    s.add("flow_combine", {"name": "live", "include": ["root"], "exclude": ["dead"]})
    t = s.add("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": 420}]})
    s.add("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})
    before = s.ws.store.get("flow/metric/pct_t_of_live/s1").value
    s.edit(t["id"], params={"cut:CD3": 600})                     # the bench's row for the cut
    after = s.ws.store.get("flow/metric/pct_t_of_live/s1").value
    assert after < before and s.steps[4]["args"]["rules"][0]["threshold"] == 600
    with pytest.raises(manual.ManualError, match="needs it"):
        s.remove(s.steps[2]["id"])                                 # live needs dead
    gone = s.remove(s.steps[2]["id"], cascade=True)                # dead, and live, T and the metric that need it
    assert len(gone) == 4 and [x["tool"] for x in s.steps] == ["flow_load", "flow_declare_panel"]
    assert "flow/metric/pct_t_of_live/s1" not in s.ws.store.items
    s.undo()
    assert len(s.steps) == 6 and s.ws.store.get("flow/metric/pct_t_of_live/s1").value == after
    s.undo()                                                       # the cut back to 420
    assert s.ws.store.get("flow/metric/pct_t_of_live/s1").value == before
    s.redo()
    assert s.ws.store.get("flow/metric/pct_t_of_live/s1").value == after
    with pytest.raises(manual.ManualError, match="would no longer run"):
        s.move(s.steps[3]["id"], -2)                               # live before dead
    s.add("flow_gate", {"name": "B", "parent": "live", "rules": [{"channel": "CD19", "op": ">", "threshold": 420}]},
          at=s.steps[5]["id"])                                    # inserted before the metric: re-run from the files
    assert [x["args"].get("name") for x in s.steps][4:] == ["T", "B", "pct_t_of_live"]
    traj = [json.loads(x) for x in (s.dir / "trajectory.jsonl").read_text().splitlines()]
    assert [e["function"]["name"] for t_ in traj if t_["event"] == "assistant" for e in t_["tool_calls"]] == \
        [x["tool"] for x in s.steps]
    # a session rebuilt after a restart replays the same steps to the same numbers
    manual.forget()
    s2 = manual.get(tmp_path / "run")
    assert s2.ws.store.get("flow/metric/pct_t_of_live/s1").value == after and len(s2.steps) == 7


# ------------------------------------------------------------------ ELISA and qPCR by hand
def test_elisa_plate_by_hand(tmp_path):
    from benchanalyst.synth_elisa import make_plate
    d = tmp_path / "elisa"
    make_plate(d, seed=7, plant=("bad_replicate",), dilution=2)
    c = TestClient(_app(tmp_path / "home"))
    jid = c.post("/api/manual/start", json={"data_dir": str(d), "title": "IL-6 by hand"}).json()["id"]
    sug = c.post(f"/api/manual/{jid}/suggest", json={}).json()           # no model: the steps' own rules
    assert sug["op"] == "elisa_analyze" and sug["via"] == "rules"
    assert {"plate_file", "layout_file", "standards_file"} <= set(sug["args"])
    r = c.post(f"/api/manual/{jid}/steps", json={"op": "elisa_analyze", "args": {
        "plate_file": "plate.csv", "layout_file": "layout.csv", "standards_file": "standards.csv", "dilution": 2,
        "name": "plate"}})
    assert r.status_code == 200, r.text
    c.post(f"/api/manual/{jid}/steps", json={"op": "write_elisa_csv", "args": {
        "filename": "concentrations.csv", "plate": "plate"}}).json()
    r = c.post(f"/api/manual/{jid}/finish", json={"force": True})       # the bad replicate: handled first
    assert r.status_code == 409 and "finding" in r.json()["detail"]
    st = _handle_findings(c, jid, "reported with its CV")
    assert any(f["code"] == "elisa.high_replicate_cv" and f["acknowledged"] for f in st["findings"])
    r = c.post(f"/api/manual/{jid}/finish", json={"force": True})
    assert r.status_code == 200, r.text
    run = Path(c.get(f"/api/runs/{jid}").json()["path"])
    methods = (run / "METHODS.md").read_text()
    assert "The scientist set the standard curve (4PL) with a sample dilution of 2." in methods
    assert "## Results" in (run / "report.md").read_text()
    a = _numbers(run)
    assert a["elisa/plate/fit/r2"] > 0.95
    b = _numbers(_reproduce(run, d, tmp_path))
    assert {k: b.get(k) for k in a if k.startswith("elisa/")} == {k: v for k, v in a.items() if k.startswith("elisa/")}


def test_qpcr_plate_by_hand(tmp_path):
    from benchanalyst.synth_qpcr import make_run
    d = tmp_path / "qpcr"
    info = make_run(d, seed=11)
    c = TestClient(_app(tmp_path / "home"))
    jid = c.post("/api/manual/start", json={"data_dir": str(d), "title": "LPS qPCR by hand"}).json()["id"]

    def step(op, args, **kw):
        r = c.post(f"/api/manual/{jid}/steps", json={"op": op, "args": args, **kw})
        assert r.status_code == 200, (op, r.text)
        return r.json()
    step("qpcr_load", {})
    step("record_conditions", {"conditions": {s: {"group": g} for s, g in info["samples"].items()}})
    form = {p["key"]: p for p in c.get(f"/api/manual/{jid}/form", params={"op": "qpcr_relative_expression"})
            .json()["params"]}
    assert {"GAPDH", "ACTB"} <= set(form["reference_genes"]["data_choices"]) and "vehicle" in form["control_group"]["data_choices"]
    step("qpcr_relative_expression", {"reference_genes": ["GAPDH", "ACTB"], "control_group": "vehicle"})
    step("qpcr_write_table", {"filename": "fold_changes.csv", "what": "fold_changes"})
    _handle_findings(c, jid)
    r = c.post(f"/api/manual/{jid}/finish", json={"force": True})
    assert r.status_code == 200, r.text
    run = Path(c.get(f"/api/runs/{jid}").json()["path"])
    methods = (run / "METHODS.md").read_text()
    assert "The scientist set reference genes GAPDH, ACTB and the control group vehicle." in methods
    a = _numbers(run)
    b = _numbers(_reproduce(run, d, tmp_path))
    q = {k: v for k, v in a.items() if k.startswith("qpcr/") and "fold_change" in k}
    assert q and {k: b.get(k) for k in q} == q


# ------------------------------------------------------------------ the AI continues, and hands back
def _manual_flow(c, data, steps):
    jid = c.post("/api/manual/start", json={"data_dir": str(data), "title": "hand-over"}).json()["id"]
    for op, args in steps:
        r = c.post(f"/api/manual/{jid}/steps", json={"op": op, "args": args})
        assert r.status_code == 200, r.text
    return jid


HAND = [("flow_load", {}), ("flow_declare_panel", {"panel": {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}}),
        ("flow_gate", {"name": "dead", "parent": "root", "rules": [{"channel": "PI", "op": ">", "threshold": 500}]}),
        ("flow_combine", {"name": "live", "include": ["root"], "exclude": ["dead"]})]


def test_ai_continues_from_the_scientists_steps_and_hands_back(tmp_path):
    data = _flow_data(tmp_path / "flow")
    ack = lambda m: [("acknowledge", {"key": f["key"], "handling": "noted"})  # noqa: E731
                     for f in json.loads(m[-1]["content"]).get("open_findings", [])] or [("list_artifacts", {})]
    script = ScriptedClient([
        [("flow_load", {})],                                                  # redoing a given step: refused
        [("flow_gate", {"name": "dead", "parent": "root", "rules": [{"channel": "PI", "op": ">", "threshold": 300}]})],
        [("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": 420}]})],
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})],
        [("verify", {})], ack,
        [("finish", {"report": "T cells: [[flow/metric/pct_t_of_live/s1]] of live cells in s1."})]])
    c = TestClient(_app(tmp_path / "home", script))
    jid = _manual_flow(c, data, HAND)
    r = c.post(f"/api/manual/{jid}/continue", json={"note": "finish the T-cell gate"})
    assert r.status_code == 200, r.text
    st = _wait(c, jid, lambda s: s["status"] not in ("running", "queued"))
    assert st["status"] == "finished", st.get("error")
    sys_prompt = script.seen[0][0]["content"]
    assert "started by the scientist by hand" in sys_prompt and "flow_gate" in sys_prompt and "finish the T-cell gate" in sys_prompt
    tool_msgs = [m["content"] for m in script.seen[2] if m["role"] == "tool"]
    assert any("it is given" in t for t in tool_msgs)                         # flow_load refused
    sess = c.get(f"/api/manual/{jid}").json()
    tools = [(s["tool"], s["actor"]) for s in sess["steps"]]
    assert tools[:4] == [(t, "scientist") for t, _ in HAND]
    assert ("flow_gate", "ai") in tools[4:] and ("flow_metric", "ai") in tools[4:]
    assert sess["steps"][2]["args"]["rules"][0]["threshold"] == 500            # the scientist's dead gate kept
    run = Path(st["path"])
    assert (run / "agent_log.jsonl").exists() and (run / "report.md").exists()
    bench = c.get(f"/api/runs/{jid}/bench").json()
    marks = {s["name"]: s["actor"] for s in bench["steps"]}
    assert marks["Gate dead"] == "scientist" and marks["Gate T"] == "ai"
    m1 = (run / "METHODS.md").read_text()
    assert "The scientist set the PI cut for dead at 500." in m1 and "The AI chose the CD3 cut for T at 420." in m1
    # the scientist takes over: changes the AI's gate (now theirs, from the AI's suggestion) and finishes by hand
    t = next(s for s in sess["steps"] if s["tool"] == "flow_gate" and s["args"]["name"] == "T")
    r = c.put(f"/api/manual/{jid}/steps/{t['id']}", json={"params": {"cut:CD3": 450}})
    assert r.status_code == 200, r.text
    assert c.get(f"/api/runs/{jid}").json()["status"] == "open" and not (run / "report.md").exists()
    t2 = next(s for s in r.json()["steps"] if s["id"] == t["id"])
    assert t2["actor"] == "scientist" and t2["from_suggestion"]
    _handle_findings(c, jid)
    assert c.post(f"/api/manual/{jid}/finish", json={"force": True}).status_code == 200
    m2 = (run / "METHODS.md").read_text()
    assert "The scientist set the CD3 cut for T at 450, changing the AI's suggestion." in m2
    assert "chosen by the scientist or by a locally served language model (scripted)" in m2


def test_take_over_while_the_ai_works(tmp_path):
    data = _flow_data(tmp_path / "flow")
    holder = {}

    def press_take_over(messages):            # the scientist presses "Take over" while the AI is at this step
        manual.get(holder["run"]).stop = True
        return [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})]
    script = ScriptedClient([
        [("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": 420}]})],
        press_take_over,
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})]])
    c = TestClient(_app(tmp_path / "home", script))
    jid = _manual_flow(c, data, HAND)
    holder["run"] = Path(c.get(f"/api/runs/{jid}").json()["path"])
    c.post(f"/api/manual/{jid}/continue", json={})
    st = _wait(c, jid, lambda s: s["status"] not in ("running", "queued"))
    assert st["status"] == "open"
    sess = c.post(f"/api/manual/{jid}/take-over").json()
    assert [s["tool"] for s in sess["steps"]][4:] == ["flow_gate", "flow_metric"]   # stopped before the table
    assert json.loads((holder["run"] / "meta.json").read_text())["ai_reason"] == "taken_over"
    r = c.post(f"/api/manual/{jid}/steps", json={"op": "write_metrics_csv", "args": {
        "filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}}})
    assert r.status_code == 200 and r.json()["steps"][-1]["actor"] == "scientist"
    _handle_findings(c, jid)
    calls = script.n
    assert c.post(f"/api/manual/{jid}/finish", json={"force": True}).status_code == 200
    assert script.critic_prompts == [] and script.n == calls          # finished by hand: no model call, no critic


def test_an_ai_run_switched_to_manual_from_a_step(tmp_path):
    data = _flow_data(tmp_path / "flow")
    ack = lambda m: [("acknowledge", {"key": f["key"], "handling": "noted"})  # noqa: E731
                     for f in json.loads(m[-1]["content"]).get("open_findings", [])] or [("list_artifacts", {})]
    steps = [[(op, a)] for op, a in HAND] + [
        [("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": 420}]})],
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})],
        [("verify", {})], ack, [("finish", {"report": "T: [[flow/metric/pct_t_of_live/s1]]."})]]
    home = tmp_path / "home"
    (home / "runs").mkdir(parents=True)
    src = home / "runs" / "20261204-000000-aaaa"
    meta = agent.analyze(data, src, AgentConfig(model="scripted", max_turns=20), client=ScriptedClient(steps))
    assert meta["finished"]
    (src / "job.json").write_text(json.dumps({"id": src.name, "title": "AI run", "status": "finished",
                                              "started": time.time(), "data_dir": str(data)}))
    revise_script = ScriptedClient(steps)
    c = TestClient(_app(home, revise_script))
    bench = c.get(f"/api/runs/{src.name}/bench").json()
    assert all(s["actor"] == "ai" for s in bench["steps"])
    upto = next(s for s in bench["steps"] if s["name"] == "Gate T")["id"]
    assert c.post(f"/api/runs/{src.name}/step-mode", json={"step": upto, "mode": "manual"}).status_code == 200
    r = c.post("/api/manual/from-run", json={"run": src.name, "upto_step": upto})
    assert r.status_code == 200, r.text
    jid = r.json()["id"]
    sess = c.get(f"/api/manual/{jid}").json()
    assert [s["tool"] for s in sess["steps"]] == [t for t, _ in HAND] + ["flow_gate"]
    assert {s["actor"] for s in sess["steps"]} == {"ai"}
    assert sess["steps"][-1]["mode"] == "manual"                      # who decides the step comes along
    # an AI that redoes the analysis (revise) asks the scientist for the step they decide, and only for it
    rv = c.post(f"/api/runs/{src.name}/revise", json={"request": "redo it"}).json()["id"]
    st = _wait(c, rv, lambda s: s["status"] not in ("queued", "running") or (s.get("review") or {}).get("kind") == "decide")
    assert st["review"]["op"] == "flow_gate" and st["review"]["title"] == "Gate T" and st["review"]["mode"] == "manual"
    form = st["review"]["form"]["params"]
    rules = next(p for p in form if p["key"] == "rules")["value"]
    c.post(f"/api/runs/{rv}/review", json={"decision": "adjust", "args": {
        "name": "T", "parent": "live", "rules": [{**rules[0], "threshold": 430}]}})
    st = _wait(c, rv, lambda s: s["status"] not in ("queued", "running") or ((s.get("review") or {}).get("kind")
                                                                            not in (None, "decide")))
    if st.get("review"):                                               # the gate review the switch still asks for
        c.post(f"/api/runs/{rv}/review", json={"decision": "approve"})
        st = _wait(c, rv, lambda s: s["status"] not in ("queued", "running"))
    ops = json.loads((Path(st["path"]) / "recipe.json").read_text())["flow"]["ops"]
    assert {o["name"]: o["rules"][0]["threshold"] for o in ops if o["op"] == "gate"} == {"dead": 500, "T": 430}
    assert json.loads((Path(st["path"]) / "decide.json").read_text())["steps"] == {"flow_gate|T": "manual"}
    assert c.get(f"/api/runs/{jid}").json()["parent"] == src.name
    r = c.post(f"/api/manual/{jid}/steps", json={"op": "flow_metric", "args": {
        "name": "pct_t_of_live", "numerator": "T", "denominator": "live"}})
    assert r.status_code == 200 and r.json()["steps"][-1]["actor"] == "scientist"


# ------------------------------------------------------------------ per-decision modes in an AI run
def test_i_decide_holds_the_gates_for_the_scientist_in_an_ai_run(tmp_path):
    data = _flow_data(tmp_path / "flow", fracs=(0.3, 0.35, 0.32, 0.6, 0.65, 0.62))
    conds = {f"s{i}": {"group": "WT" if i <= 3 else "KO"} for i in range(1, 7)}
    ack = lambda m: [("acknowledge", {"key": f["key"], "handling": "noted"})  # noqa: E731
                     for f in json.loads(m[-1]["content"]).get("open_findings", [])] or [("list_artifacts", {})]
    script = ScriptedClient([
        [("flow_load", {}), ("flow_declare_panel", {"panel": {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}})],
        [("record_conditions", {"conditions": conds})],
        "I will gate dead cells on PI at its valley.",
        [("flow_gate", {"name": "dead", "parent": "root", "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]})],
        [("flow_combine", {"name": "live", "include": ["root"], "exclude": ["dead"]})],
        [("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": "auto"}]})],
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})],
        [("compare_groups", {"name": "pct_t_of_live", "value_id": "flow/metric/pct_t_of_live/{sample}",
                             "group_field": "group", "design": "two_group"})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})],
        [("verify", {})], ack,
        [("finish", {"report": "T: [[flow/metric/pct_t_of_live/s1]]; p = [[stats/pct_t_of_live/p]]."})]])
    home = tmp_path / "home"
    c = TestClient(_app(home, script))
    r = c.put("/api/whodecides", json={"assays": {"flow": {"gates": "manual", "statistics": "assisted"}}})
    assert r.status_code == 200
    jid = c.post("/api/runs/local", json={"paths": [str(data)], "title": "AI run, I decide gates"}).json()["id"]
    seen = []
    answers = {"dead": 520, "T": 430}
    while True:
        st = _wait(c, jid, lambda s: s["status"] not in ("queued", "running") or s.get("review"))
        rv = st.get("review")
        if not rv:
            break
        assert rv["kind"] == "decide"
        seen.append((rv["op"], rv["mode"]))
        if rv["mode"] == "manual":
            rules = next(p for p in rv["form"]["params"] if p["key"] == "rules")["value"]
            assert all(r_["threshold"] is None for r_ in rules)            # the AI's cut is not shown: you decide
            name = rv["proposed"] is None and next(p for p in rv["form"]["params"] if p["key"] == "name")["value"]
            args = {"name": name, "parent": next(p for p in rv["form"]["params"] if p["key"] == "parent")["value"],
                    "rules": [{**rules[0], "threshold": answers[name]}]}
            c.post(f"/api/runs/{jid}/review", json={"decision": "adjust", "args": args})
        else:
            assert rv["proposed"]["design"] == "two_group"
            c.post(f"/api/runs/{jid}/review", json={"decision": "approve"})
    assert st["status"] == "finished", st.get("error")
    assert seen == [("flow_gate", "manual"), ("flow_gate", "manual"), ("compare_groups", "assisted")]
    run = Path(st["path"])
    ops = json.loads((run / "recipe.json").read_text())["flow"]["ops"]
    cuts = {o["name"]: o["rules"][0]["threshold"] for o in ops if o["op"] == "gate"}
    assert cuts == {"dead": 520, "T": 430}
    kinds = [r_["request"]["kind"] for r_ in json.loads((run / "reviews.json").read_text())]
    assert "gates" not in kinds                         # "I decide": no gate review on top of the scientist's cuts
    tr = [json.loads(x) for x in (run / "trajectory.jsonl").read_text().splitlines()]
    decided = [(e["name"], e.get("actor")) for e in tr if e.get("event") == "tool" and e.get("actor")]
    assert decided == [("flow_gate", "scientist"), ("flow_gate", "scientist"), ("compare_groups", "ai_confirmed")]
    methods = (run / "METHODS.md").read_text()
    assert "The scientist set the PI cut for dead at 520." in methods
    assert "The AI suggested the Welch's t-test for pct t of live and the scientist confirmed it." in methods
    # replaying the run uses the scientist's cuts (the tool event's arguments), not the AI's "auto"
    calls = revise._calls(run)
    assert [a["rules"][0]["threshold"] for n, a in calls if n == "flow_gate"] == [520, 430]


def test_assisted_gates_keep_the_review_checkpoint_and_auto_has_none(tmp_path):
    d = {"flow": {"gates": {"mode": "assisted", "source": "lab"}}}
    assert wd.legacy_settings(d) == {"flow.review_gates": True} and not wd.explicit(d)
    d = {"flow": {"gates": {"mode": "auto", "source": "assay"}}}
    assert wd.legacy_settings(d) == {"flow.review_gates": False}
    d = {"flow": {"gates": {"mode": "assisted", "source": "setting:flow.review_gates"}}}
    assert wd.legacy_settings(d) == {} and not wd.chosen(d)


# ------------------------------------------------------------------ the lab's defaults and the overrides
def test_who_decides_defaults_and_overrides(tmp_path):
    doc = {"lab": {}, "assays": {}}
    r = wd.resolve(doc, {})
    assert r["flow"]["gates"] == {"mode": "assisted", "source": "setting:flow.review_gates"}   # Confirm gates with me
    assert r["flow"]["statistics"] == {"mode": "auto", "source": "default"}
    assert r["qpcr"]["reference"]["mode"] == "assisted" and r["elisa"]["curves"]["mode"] == "auto"
    r = wd.resolve(doc, {"flow.review_gates": False})                     # the switch turned off: the AI decides
    assert r["flow"]["gates"]["mode"] == "auto"
    doc = wd.clean({"lab": {"gates": "manual", "statistics": "assisted"}, "assays": {"ihc": {"gates": "auto"}}})
    r = wd.resolve(doc, {"flow.review_gates": False})
    assert r["flow"]["gates"] == {"mode": "manual", "source": "lab"}      # the lab's choice wins over the switch
    assert r["ihc"]["gates"] == {"mode": "auto", "source": "assay"}       # and the assay's over the lab's
    assert r["elisa"]["statistics"]["mode"] == "assisted"
    r = wd.resolve(doc, {}, {"*": "auto"})                                # this analysis: the AI decides everything
    assert {v["mode"] for a in r.values() for v in a.values()} == {"auto"}
    r = wd.resolve(doc, {}, {"gates": "assisted"})
    assert r["flow"]["gates"]["source"] == "analysis" and r["flow"]["statistics"]["source"] == "lab"
    # the step's own mode wins over everything
    assert wd.mode_for(r, "flow_gate", {"name": "T"}, "flow") == ("assisted", "gates")
    assert wd.mode_for(r, "flow_gate", {"name": "T"}, "flow", steps={"flow_gate|T": "manual"}) == ("manual", "gates")
    assert wd.mode_for(r, "flow_load", {}, "flow") == ("auto", None)       # not a decision
    assert wd.mode_for(r, "compare_groups", {}, "flow")[1] == "statistics"
    with pytest.raises(wd.DecideError):
        wd.clean({"lab": {"gates": "sometimes"}})
    with pytest.raises(wd.DecideError):
        wd.clean({"assays": {"nope": {"gates": "auto"}}})
    # through the API, and per step on a finished analysis (decide.json)
    c = TestClient(_app(tmp_path / "home"))
    t = c.get("/api/whodecides").json()
    assert [k["key"] for k in t["kinds"]] == ["gates", "qc", "segmentation", "curves", "reference", "naming",
                                              "statistics"]
    assert [m["label"] for m in t["modes"]] == ["I decide", "AI suggests, I confirm", "AI decides"]
    assert c.put("/api/whodecides", json={"lab": {"gates": "bad"}}).status_code == 400
    t = c.put("/api/whodecides", json={"lab": {"qc": "manual"}, "assays": {"flow": {"qc": "auto"}}}).json()
    assert t["effective"]["flow"]["qc"]["mode"] == "auto" and t["effective"]["elisa"]["qc"]["mode"] == "manual"
    assert json.loads((tmp_path / "home" / "whodecides.json").read_text())["lab"] == {"qc": "manual"}


def test_start_sheet_who_decides_and_i_do_it_myself(tmp_path):
    data = _flow_data(tmp_path / "flow")
    script = ScriptedClient([
        [("flow_load", {}), ("flow_declare_panel", {"panel": {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}})],
        [("flow_gate", {"name": "dead", "parent": "root", "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]})],
        [("finish", {"report": "Stopped early."})]])
    c = TestClient(_app(tmp_path / "home", script))
    tok = c.post("/api/setup/stage", json={"paths": [str(data)]}).json()["token"]
    assert c.post(f"/api/setup/{tok}/start", json={"decide": {"gates": "often"}}).status_code == 400
    r = c.post(f"/api/setup/{tok}/start", json={"title": "AI, gates by hand", "decide": {"gates": "manual"},
                                               "checkpoints": False})
    jid = r.json()["id"]
    st = _wait(c, jid, lambda s: (s.get("review") or {}).get("kind") == "decide")
    run = Path(st["path"])
    assert json.loads((run / "decide.json").read_text())["analysis"] == {"gates": "manual"}
    c.post(f"/api/runs/{jid}/review", json={"decision": "reject", "comment": "not yet"})
    _wait(c, jid, lambda s: s["status"] not in ("running", "queued"))
    # "I'll do it myself": the staged files open as a manual analysis with no step and no model
    tok = c.post("/api/setup/stage", json={"paths": [str(data)]}).json()["token"]
    r = c.post(f"/api/setup/{tok}/manual", json={"title": "By hand"})
    assert r.status_code == 200 and r.json()["manual"]
    jid = r.json()["id"]
    st = c.get(f"/api/runs/{jid}").json()
    assert st["status"] == "open" and "manual.json" in st["files"] and st["title"] == "By hand"
    assert c.get(f"/api/manual/{jid}").json()["steps"] == [] and c.get(f"/api/runs/{jid}/bench").json()["steps"] == []
    pal = c.get(f"/api/manual/palette?run={jid}").json()
    assert pal["assay"] == "flow" and pal["groups"][0]["assay"] == "flow"
    assert any(r_["id"] == jid and r_["status"] == "open" for r_ in c.get("/api/runs").json()["runs"])


def test_step_mode_on_a_finished_analysis_and_in_a_manual_one(tmp_path):
    data = _flow_data(tmp_path / "flow")
    c = TestClient(_app(tmp_path / "home"))
    jid = _manual_flow(c, data, HAND)
    bench = c.get(f"/api/runs/{jid}/bench").json()
    gate = next(s for s in bench["steps"] if s["op"] == "flow_gate")
    r = c.post(f"/api/runs/{jid}/step-mode", json={"step": gate["id"], "mode": "manual"})
    assert r.status_code == 200 and r.json()["label"] == "I decide"
    bench = c.get(f"/api/runs/{jid}/bench").json()
    assert next(s for s in bench["steps"] if s["op"] == "flow_gate")["mode"] == "manual"
    sess = manual.get(Path(c.get(f"/api/runs/{jid}").json()["path"]))
    assert "flow_gate|dead" in sess.given()
    assert c.post(f"/api/runs/{jid}/step-mode", json={"step": gate["id"], "mode": "often"}).status_code == 409


# ------------------------------------------------------------------ batch runs are unchanged
def test_batch_runs_are_unchanged(flow_dir, tmp_path):
    from benchanalyst import methods as methods_mod
    steps = [
        [("flow_load", {}), ("flow_declare_panel", {"panel": {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}})],
        [("flow_gate", {"name": "dead", "parent": "root", "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]})],
        [("flow_combine", {"name": "live", "include": ["root"], "exclude": ["dead"]})],
        [("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": "auto"}]})],
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})],
        [("verify", {})],
        lambda m: [("acknowledge", {"key": f["key"], "handling": "noted"})
                   for f in json.loads(m[-1]["content"]).get("open_findings", [])] or [("list_artifacts", {})],
        [("finish", {"report": "T: [[flow/metric/pct_t_of_live/s1]]."})]]
    cfg = AgentConfig(max_turns=20)
    assert cfg.decide is None and not cfg.interactive          # the CLI and the evaluation build this config
    client = ScriptedClient(steps)
    out = tmp_path / "run"
    meta = agent.analyze(flow_dir.path, out, cfg, client=client)
    assert meta["finished"] and "decide" not in meta
    system = client.seen[0][0]["content"]
    assert system.startswith(agent.SYSTEM_PROMPT) and "by hand" not in system and "given" not in system
    offered = {t["function"]["name"] for t in T.schemas(cfg.ablate)}
    assert not any(t["fn"].__module__ in ("benchanalyst.manual", "benchanalyst.whodecides",
                                          "benchanalyst.web_manual") for t in T.TOOLS.values())
    assert "propose_plan" not in offered
    tr = [json.loads(x) for x in (out / "trajectory.jsonl").read_text().splitlines()]
    assert not any("actor" in e or ("args" in e and e.get("event") == "tool") for e in tr)
    assert "actors" not in json.loads((out / "recipe.json").read_text())
    assert "decisions" not in json.loads((out / "environment.json").read_text())
    assert not wd.has_actors(out) and wd.decisions_text(out) == ""
    m = methods_mod.methods_markdown(out)
    assert "Who decided" not in m and "a locally served language model" in m
    # a version the scientist changes without the model (regate) records that the changed gate is theirs
    v2 = tmp_path / "v2"
    revise.regate(out, v2, [{"gate": "T", "channel": "CD3", "threshold": 600}])
    acts = wd.actors(v2)
    calls = revise._calls(v2)
    who = {a.get("name"): x["actor"] for (n, a), x in zip(calls, acts) if n == "flow_gate"}
    assert who == {"dead": "ai", "T": "scientist"}
    assert "The scientist set the CD3 cut for T at 600." in (v2 / "METHODS.md").read_text()
    rec = json.loads((v2 / "recipe.json").read_text())
    assert any(a["actor"] == "scientist" and a.get("decision") == "the CD3 cut for T at 600" for a in rec["actors"])
    assert json.loads((v2 / "environment.json").read_text())["decisions"]["scientist"] == 1
