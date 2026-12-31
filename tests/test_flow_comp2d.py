"""Compensation (spillover matrix from the FCS keywords) and 2-D gates (polygon, rectangle, ellipse), through the
session, the tools, review/regate, the final figure, the methods text and a scripted agent run."""

import json

import numpy as np
import pandas as pd
import pytest

from benchanalyst import agent
from benchanalyst import tools as T
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.flow import FlowError, FlowSession, parse_spillover, replay
from benchanalyst.synth_flow_comp import LYMPH_POLYGON, MONO_POLYGON, SPILL, make_comp_dataset
from conftest import ScriptedClient

PANEL = {"FITC-A": "CD4 FITC", "PE-A": "CD8 PE"}
LYMPH = ("CD4", "CD8", "DN")


@pytest.fixture
def comp_dir(tmp_path):
    d = tmp_path / "comp"
    truth = make_comp_dataset(d, n_samples=3, seed=0)
    return d, truth


def _session(d, tmp_path, name="run"):
    fs = FlowSession(ArtifactStore(tmp_path / name))
    fs.load(sorted(d.glob("*.fcs")))
    return fs


def _gated(fs, compensate=True):
    if compensate:
        fs.compensate("file")
    fs.set_transform("FITC-A", "asinh", 150)
    fs.set_transform("PE-A", "asinh", 150)
    fs.gate_2d("lymph", "root", "FSC-A", "SSC-A", polygon=LYMPH_POLYGON)
    fs.gate("CD4", "lymph", [{"channel": "CD4", "op": ">", "threshold": 2.8}])
    fs.gate("CD8", "lymph", [{"channel": "PE-A", "op": ">", "threshold": 2.8}, {"channel": "FITC-A", "op": "<", "threshold": 2.8}])
    return fs


# ------------------------------------------------------------------ compensation
def test_spillover_keyword_is_parsed():
    m = parse_spillover({"spillover": "2,FITC-A,PE-A,1,0.02,0.15,1"})
    assert m["channels"] == ["FITC-A", "PE-A"] and m["values"] == [[1, 0.02], [0.15, 1]] and m["keyword"] == "$SPILLOVER"
    assert parse_spillover({"spill": "2,A,B,1,0,0,1"})["keyword"] == "$SPILL"
    assert parse_spillover({"comp": "2,A,B,1,0.1,0,1"})["values"][0][1] == 0.1
    assert parse_spillover({"spillover": "2,1,0,0,1"}) is None          # no channel names
    assert parse_spillover({"spillover": "3,A,B,1,0"}) is None           # truncated
    assert parse_spillover({}) is None


def test_compensation_recovers_the_truth(comp_dir, tmp_path):
    d, truth = comp_dir
    fs = _session(d, tmp_path)
    s = fs.samples["c1"]
    assert s.spillover["channels"] == ["FITC-A", "PE-A"]
    assert np.allclose(s.spillover["values"], SPILL)
    lab, true = truth["c1"]["labels"], truth["c1"]["true"]
    cd4 = lab == "CD4"
    before = np.corrcoef(s.events[cd4, 2], s.events[cd4, 3])[0, 1]
    rep = fs.compensate("file")
    assert rep["compensated"]["c1"]["source"] == "file keyword $SPILLOVER"
    after = np.corrcoef(s.events[cd4, 2], s.events[cd4, 3])[0, 1]
    assert before > 0.8 and abs(after) < 0.1
    cd8 = lab == "CD8"
    assert abs(np.corrcoef(s.events[cd8, 2], s.events[cd8, 3])[0, 1]) < 0.1
    assert np.allclose(s.events[:, 2:], true[:, 2:], atol=0.05)          # float32 storage
    assert (s.events[:, :2] == s.raw_events[:, :2]).all()                  # scatter untouched
    tab = fs.store.get("flow/compensation/c1")
    assert tab.kind == "table"
    df = pd.read_csv(tmp_path / "run" / tab.path)
    assert df.set_index("dye_in").loc["FITC-A", "PE-A"] == pytest.approx(0.15)
    # calling it again starts from the stored values (no double compensation)
    fs.compensate("file")
    assert np.allclose(s.events[:, 2:], true[:, 2:], atol=0.05)
    # replay reproduces it
    fs2 = replay(fs.recipe(), sorted(d.glob("*.fcs")), ArtifactStore(tmp_path / "rep"))
    assert np.array_equal(fs2.samples["c2"].events, fs.samples["c2"].events)
    assert fs.recipe()["ops"][0] == {"op": "compensate", "matrix": "file", "samples": ["c1", "c2", "c3"]}


def test_compensation_matters_for_gating(comp_dir, tmp_path):
    d, truth = comp_dir
    raw = _gated(_session(d, tmp_path, "a"), compensate=False)
    comp = _gated(_session(d, tmp_path, "b"))
    lab = truth["c1"]["labels"]
    n8 = int((lab == "CD8").sum())
    assert abs(int(comp.pops["c1"]["CD8"].sum()) - n8) <= 0.01 * n8
    # uncompensated, FITC spills into PE (asinh(0.15 * 8000 / 150) ~ 2.8): CD4 cells look PE-positive
    for fs in (raw, comp):
        fs.gate("PEpos", "lymph", [{"channel": "PE-A", "op": ">", "threshold": 2.8}])
    assert abs(int(comp.pops["c1"]["PEpos"].sum()) - n8) <= 0.01 * n8
    assert int(raw.pops["c1"]["PEpos"].sum()) - n8 > 0.2 * (lab == "CD4").sum()


def test_compensation_errors_and_given_matrix(comp_dir, tmp_path):
    d, truth = comp_dir
    fs = _session(d, tmp_path)
    fs.gate_2d("lymph", "root", "FSC-A", "SSC-A", polygon=LYMPH_POLYGON)
    with pytest.raises(FlowError, match="compensate before gating"):
        fs.compensate("file")
    nd = tmp_path / "nomatrix"
    make_comp_dataset(nd, n_samples=2, spills=[None, None], task=False)
    fs = _session(nd, tmp_path, "r2")
    with pytest.raises(FlowError, match="no spillover matrix"):
        fs.compensate("file")
    with pytest.raises(FlowError, match="scatter"):
        fs.compensate({"channels": ["FSC-A", "PE-A"], "values": [[1, 0.1], [0, 1]]})
    with pytest.raises(FlowError, match="diagonal"):
        fs.compensate({"channels": ["FITC-A", "PE-A"], "values": [[0.5, 0.1], [0, 1]]})
    rep = fs.compensate({"channels": ["CD4 FITC", "PE-A"], "values": [[100, 15], [2, 100]]})   # stain name, percent
    assert rep["compensated"]["c1"]["source"] == "given"
    cd4 = make_comp_dataset(tmp_path / "x", n_samples=1, task=False)["c1"]["labels"] == "CD4"
    ev = fs.samples["c1"].events
    assert abs(np.corrcoef(ev[cd4, 2], ev[cd4, 3])[0, 1]) < 0.1
    fs2 = replay(fs.recipe(), sorted(nd.glob("*.fcs")), ArtifactStore(tmp_path / "rep2"))
    assert np.array_equal(fs2.samples["c1"].events, ev)


def test_compensation_findings(comp_dir, tmp_path):
    d, _ = comp_dir
    fs = _session(d, tmp_path)
    assert fs.compensation_findings() == []
    fs.set_transform("FITC-A", "asinh", 150)
    r = fs.gate("CD4", "root", [{"channel": "FITC-A", "op": ">", "threshold": 2.8}])
    assert "flow_compensate" in r["compensation_warning"]
    (f,) = fs.compensation_findings()
    assert f.code == "flow.uncompensated_gating" and f.severity == "warn" and f.samples == ["c1", "c2", "c3"]
    # the verifier raises it too (hook)
    ws = T.Workspace(d, tmp_path / "ws")
    T.execute(ws, "flow_load", {})
    out, err = T.execute(ws, "flow_gate_2d", {"name": "dp", "parent": "root", "x": "FITC-A", "y": "PE-A",
                                              "rectangle": [[1000, 1000], [50000, 50000]]})
    assert not err and json.loads(out)["findings"][0]["code"] == "flow.uncompensated_gating"
    T.execute(ws, "verify", {})
    assert any(f.code == "flow.uncompensated_gating" for f in ws.findings.items)
    # different matrices between files: warn
    dd = tmp_path / "differ"
    make_comp_dataset(dd, n_samples=3, spills=[SPILL, SPILL, [[1, 0.2], [0.02, 1]]], task=False)
    fs = _session(dd, tmp_path, "r3")
    (f,) = fs.compensation_findings()
    assert f.code == "flow.spillover_differs" and f.severity == "warn" and len(f.evidence["groups"]) == 2
    # no matrix anywhere, but FITC and PE overlap: info
    nd = tmp_path / "nomatrix"
    make_comp_dataset(nd, n_samples=1, spills=[None], task=False)
    fs = _session(nd, tmp_path, "r4")
    (f,) = fs.compensation_findings()
    assert f.code == "flow.no_spillover_matrix" and f.severity == "info" and ("FITC", "PE") in f.evidence["pairs"]
    fs.declare_panel({"FITC-A": "CD4 FITC", "PE-A": "CD8 BV421"})
    assert fs.compensation_findings() == []


# ------------------------------------------------------------------ 2-D gates
def test_polygon_rectangle_ellipse_counts_match_truth(comp_dir, tmp_path):
    d, truth = comp_dir
    fs = _session(d, tmp_path)
    fs.compensate("file")
    r = fs.gate_2d("lymph", "root", "FSC-A", "SSC-A", polygon=LYMPH_POLYGON)
    m = fs.gate_2d("mono", "root", "FSC", "SSC", rectangle=[[140000, 20000], [20000, 110000]])  # corners in any order
    for s, t in truth.items():
        n_l = int(np.isin(t["labels"], LYMPH).sum())
        assert abs(r["samples"][s]["events"] - n_l) <= 0.005 * n_l
        # the rectangle also holds lymphocytes from the lower half: a box cannot separate diagonal populations
        assert m["samples"][s]["events"] > (t["labels"] == "mono").sum() + 0.1 * n_l
    g = fs.gates["lymph"]
    assert g["kind"] == "2d" and g["x"] == "FSC-A" and g["y"] == "SSC-A" and g["shape"] == "polygon"
    assert g["polygons"]["c1"] == LYMPH_POLYGON and r["samples"]["c1"]["ids"]["polygon"] == "flow/c1/lymph/polygon"
    assert fs.store.get("flow/c1/lymph/polygon").kind == "table"
    assert fs.store.get("flow/c1/lymph/pct_of_parent").value == pytest.approx(r["samples"]["c1"]["pct_of_parent"], abs=0.01)
    e = fs.gate_2d("mono_e", "root", "FSC-A", "SSC-A",
                   ellipse={"center": [68000, 52000], "axes": [45000, 8000], "angle": 45})
    n_m = int((truth["c2"]["labels"] == "mono").sum())
    assert abs(e["samples"]["c2"]["events"] - n_m) <= 0.03 * n_m
    assert len(fs.gates["mono_e"]["polygons"]["c2"]) == 48
    # 1-D on either scatter channel alone cannot separate them: the best cut still misclassifies many
    fsc = fs.samples["c1"].events[:, 0]
    lab = truth["c1"]["labels"]
    best = min(np.sum((fsc > c) != (lab == "mono")) for c in np.linspace(40000, 80000, 81))
    assert best > 0.1 * len(lab)
    with pytest.raises(FlowError, match="exactly one shape"):
        fs.gate_2d("x", "root", "FSC-A", "SSC-A")
    with pytest.raises(FlowError, match="outside its range"):
        fs.gate_2d("x", "root", "FSC-A", "SSC-A", polygon=[[1e7, 1e7], [2e7, 1e7], [2e7, 2e7]])
    with pytest.raises(FlowError, match="at least 3"):
        fs.gate_2d("x", "root", "FSC-A", "SSC-A", polygon=[[1, 1], [2, 2]])
    with pytest.raises(FlowError, match="two different"):
        fs.gate_2d("x", "root", "FSC-A", "FSC-A", polygon=LYMPH_POLYGON)


def test_per_sample_polygons_and_transformed_scale(comp_dir, tmp_path):
    d, truth = comp_dir
    fs = _gated(_session(d, tmp_path))
    shifted = [[x + 5000, y + 5000] for x, y in LYMPH_POLYGON]
    r = fs.gate_2d("lymph_ps", "root", "FSC-A", "SSC-A", polygon={"c1": shifted, "*": LYMPH_POLYGON})
    assert fs.gates["lymph_ps"]["polygons"]["c1"] == shifted and fs.gates["lymph_ps"]["polygons"]["c2"] == LYMPH_POLYGON
    assert r["samples"]["c2"]["events"] == int(fs.pops["c2"]["lymph"].sum())
    assert "lymph_ps: polygon on FSC-A vs SSC-A (per sample)" in fs.tree()
    with pytest.raises(FlowError, match="no shape for"):
        fs.gate_2d("y", "root", "FSC-A", "SSC-A", polygon={"c1": shifted})
    # on transformed channels: CD4 vs CD8 quadrant-like polygon on the asinh scale
    q = fs.gate_2d("CD4_2d", "lymph", "FITC-A", "PE-A", polygon=[[2.8, -3], [8, -3], [8, 2.8], [2.8, 2.8]])
    for s in fs.samples:
        assert q["samples"][s]["events"] == int(fs.pops[s]["CD4"].sum())
    assert q["samples"]["c1"]["medians_inside"]["FITC-A"] > 4
    with pytest.raises(FlowError, match="asinh scale"):
        fs.gate_2d("bad", "lymph", "FITC-A", "PE-A", polygon=[[2000, 2000], [9000, 2000], [9000, 9000]])


def test_combine_metric_assignments_remove_with_2d_gates(comp_dir, tmp_path):
    d, truth = comp_dir
    fs = _gated(_session(d, tmp_path))
    fs.gate_2d("mono", "root", "FSC-A", "SSC-A", polygon=MONO_POLYGON)
    c = fs.combine("cells", ["lymph", "mono"])
    fs.combine("non_cd4", ["lymph"], ["CD4"])
    m = fs.metric("pct_cd4", "CD4", "lymph")
    for s, t in truth.items():
        lab = t["labels"]
        want = 100 * (lab == "CD4").sum() / np.isin(lab, LYMPH).sum()
        assert abs(m["samples"][s]["value"] - want) < 0.5
        assert c["samples"][s]["events"] == int((fs.pops[s]["lymph"] | fs.pops[s]["mono"]).sum())
    df, info = fs.assignments(["CD4", "CD8", "lymph", "mono"])
    assert info["overlapping_events"]["c1"] > 0          # CD4 is inside lymph: listed first, so it wins
    lab1 = df[df.subject == "c1"].population.to_numpy()
    assert (lab1 == "mono").sum() == pytest.approx((truth["c1"]["labels"] == "mono").sum(), rel=0.03)
    tree = fs.tree()
    assert "- lymph: polygon on FSC-A vs SSC-A" in tree and "  - CD4: FITC-A > 2.8" in tree
    pt = fs.population_table()
    assert set(pt.population) >= {"lymph", "mono", "cells", "CD4"}
    with pytest.raises(FlowError, match="children"):
        fs.remove("lymph")
    ws = T.Workspace(d, tmp_path / "ws")
    ws.flow = fs
    out, err = T.execute(ws, "flow_remove", {"name": "lymph"})
    assert not err and "lymph" in json.loads(out)["removed"] and "lymph" not in fs.gates
    fs2 = replay(fs.recipe(), sorted(d.glob("*.fcs")), ArtifactStore(tmp_path / "rep"))
    assert set(fs2.gates) == set(fs.gates)
    assert (fs2.pops["c3"]["mono"] == fs.pops["c3"]["mono"]).all()


def test_scatter_summary_tool(comp_dir, tmp_path):
    d, _ = comp_dir
    ws = T.Workspace(d, tmp_path / "run")
    T.execute(ws, "flow_load", {})
    out, err = T.execute(ws, "flow_scatter_summary", {"x": "FSC-A", "y": "SSC-A", "grid": 6})
    assert not err
    r = json.loads(out)
    s = r["samples"]["c1"]
    assert len(s["grid_pct"]) == 6 and len(s["grid_pct"][0]) == 6 and len(r["x_edges"]) == 7
    assert 95 < sum(map(sum, s["grid_pct"])) <= 100.5
    assert len(s["peaks"]) >= 2 and s["peaks"][0]["relative_height"] == 1.0
    top = s["peaks"][0]["center"]
    assert 40000 < top[0] < 65000 and 55000 < top[1] < 80000            # the lymphocytes (largest population)


# ------------------------------------------------------------------ review, regate
def test_gate_summary_scatter_payload(comp_dir, tmp_path):
    from benchanalyst.tools_review import SCATTER_MAX, gate_summary
    d, truth = comp_dir
    make_comp_dataset(d, n_samples=3, seed=0, n=8000)
    ws = T.Workspace(d, tmp_path / "run")
    T.execute(ws, "flow_load", {})
    ws.flow = _gated(ws.flow)
    gates = {g["name"]: g for g in gate_summary(ws, ws.flow)}
    g = gates["lymph"]
    assert g["kind"] == "2d" and g["x"] == "FSC-A" and g["y"] == "SSC-A" and g["shape"] == "polygon" and g["rules"] == []
    sc = g["scatter"]
    p = sc["samples"]["c1"]
    assert p["n_parent"] == 8000 and p["n_shown"] == len(p["x"]) == len(p["y"]) == len(p["inside"]) == SCATTER_MAX
    assert p["polygon"] == LYMPH_POLYGON and g["samples"]["c1"]["polygon"] == LYMPH_POLYGON
    assert all(float(f"{v:.3g}") == v for v in p["x"][:200] + p["y"][:200])
    assert abs(np.mean(p["inside"]) - p["n_inside"] / p["n_parent"]) < 0.03
    assert sc["x_range"][0] < 20000 and sc["x_range"][1] >= 110000 and sc["x_label"] == "FSC-A"
    assert len(json.dumps(sc)) < 3 * 3000 * 3 * 9          # ~ 3 samples x 3000 points x (x, y, inside)
    assert (tmp_path / "run" / g["figures"][0]).exists()
    # 1-D gates inside it keep their histograms
    assert gates["CD4"]["rules"][0]["hist"]["samples"]["c1"]["n"] == int(ws.flow.pops["c1"]["lymph"].sum())
    # the CD4 vs CD8 gate on the asinh scale is reported on that scale
    ws.flow.gate_2d("CD4_2d", "lymph", "FITC-A", "PE-A", polygon=[[2.8, -3], [8, -3], [8, 2.8], [2.8, 2.8]])
    sc2 = next(x for x in gate_summary(ws, ws.flow) if x["name"] == "CD4_2d")["scatter"]
    assert sc2["x_scale"]["kind"] == "asinh" and max(sc2["samples"]["c2"]["x"]) < 10


def test_rewrite_ops_polygon_change_recomputes_children(comp_dir, tmp_path):
    from benchanalyst.tools_review import replay_flow, rewrite_ops
    d, truth = comp_dir
    ws = T.Workspace(d, tmp_path / "run")
    T.execute(ws, "flow_load", {})
    fs = _gated(ws.flow)
    fs.gate_2d("mono", "root", "FSC-A", "SSC-A", rectangle=[[20000, 20000], [140000, 110000]])
    n_cd4 = {s: int(fs.pops[s]["CD4"].sum()) for s in fs.samples}
    # move the lymphocyte gate onto the monocytes: CD4 (inside lymph) must follow
    ops = rewrite_ops(fs.ops, [{"gate": "lymph", "polygon": MONO_POLYGON},
                               {"gate": "CD4", "channel": "FITC-A", "threshold": 2.0}], resolve=fs.channel_index)
    assert next(o for o in ops if o.get("name") == "lymph")["polygon"] == MONO_POLYGON
    assert next(o for o in fs.ops if o.get("name") == "lymph")["polygon"] == LYMPH_POLYGON   # original untouched
    fs2 = replay_flow(ws, ops)
    for s, t in truth.items():
        lab = t["labels"]
        assert abs(int(fs2.pops[s]["lymph"].sum()) - (lab == "mono").sum()) <= 0.01 * (lab == "mono").sum()
        assert int(fs2.pops[s]["CD4"].sum()) != n_cd4[s]
        assert int(fs2.pops[s]["CD4"].sum()) > 0.9 * (lab == "mono").sum()     # monocytes are CD4 dim (> 2.0)
    # per-sample change: only c2 moves, the others keep the original polygon ("*")
    ops = rewrite_ops(fs.ops, [{"gate": "lymph", "polygon": {"c2": MONO_POLYGON}}])
    lp = next(o for o in ops if o.get("name") == "lymph")["polygon"]
    assert lp == {"*": LYMPH_POLYGON, "c2": MONO_POLYGON}
    fs3 = replay_flow(ws, ops)
    assert (fs3.pops["c1"]["lymph"] == fs.pops["c1"]["lymph"]).all()
    assert not (fs3.pops["c2"]["lymph"] == fs.pops["c2"]["lymph"]).all()
    # a rectangle becomes a polygon for the samples not named
    ops = rewrite_ops(fs3.ops, [{"gate": "mono", "polygon": {"c1": MONO_POLYGON}}])
    mo = next(o for o in reversed(ops) if o.get("name") == "mono")
    assert "rectangle" not in mo and mo["polygon"]["*"] == [[20000, 20000], [140000, 20000], [140000, 110000], [20000, 110000]]
    fs4 = replay_flow(ws, ops)
    assert (fs4.pops["c3"]["mono"] == fs3.pops["c3"]["mono"]).all()
    with pytest.raises(T.ToolError, match="no 2-D gate"):
        rewrite_ops(fs.ops, [{"gate": "CD4", "polygon": MONO_POLYGON}])


def test_review_gates_moves_a_polygon(comp_dir, tmp_path):
    d, truth = comp_dir
    seen = {}

    def reviewer(req):
        seen["req"] = req
        return {"decision": "adjust", "changes": [{"gate": "lymph", "polygon": {"c1": MONO_POLYGON}}]}
    ws = T.Workspace(d, tmp_path / "run")
    ws.review_handler = reviewer
    T.execute(ws, "flow_load", {})
    ws.flow = _gated(ws.flow)
    out, err = T.execute(ws, "review_gates", {"note": "check the scatter gate"})
    assert not err, out
    r = json.loads(out)
    lymph = next(g for g in seen["req"]["gates"] if g["name"] == "lymph")
    assert lymph["scatter"]["samples"]["c1"]["polygon"] == LYMPH_POLYGON
    assert r["applied"]["polygon_changes"][0]["gate"] == "lymph"
    assert {g["name"] for g in r["now"]} >= {"lymph", "CD4", "CD8"}
    n_mono = int((truth["c1"]["labels"] == "mono").sum())
    assert abs(int(ws.flow.pops["c1"]["lymph"].sum()) - n_mono) <= 0.01 * n_mono
    from benchanalyst.tools_review import change_text
    assert change_text(ws.reviews[-1]["response"]["changes"][0]) == "lymph: new polygon for c1"   # text for finish()


# ------------------------------------------------------------------ scripted agent run, figure, methods, regate
def _steps():
    return [
        [("flow_load", {}), ("flow_declare_panel", {"panel": PANEL})],
        [("flow_compensate", {"matrix": "file"})],
        [("flow_set_transform", {"channel": "FITC-A", "kind": "asinh", "cofactor": 150}),
         ("flow_set_transform", {"channel": "PE-A", "kind": "asinh", "cofactor": 150})],
        [("flow_scatter_summary", {"x": "FSC-A", "y": "SSC-A"})],
        [("flow_gate_2d", {"name": "lymph", "parent": "root", "x": "FSC-A", "y": "SSC-A", "polygon": LYMPH_POLYGON})],
        [("flow_gate", {"name": "CD4", "parent": "lymph", "rules": [{"channel": "CD4", "op": ">", "threshold": 2.8}]})],
        [("flow_metric", {"name": "pct_cd4_of_lymph", "numerator": "CD4", "denominator": "lymph"})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_cd4_of_lymph": "pct_cd4_of_lymph"}})],
        [("verify", {})],
        lambda m: [("acknowledge", {"key": f["key"], "handling": "noted"})
                   for f in json.loads(m[-1]["content"]).get("open_findings", [])] or [("flow_tree", {})],
        [("finish", {"report": "CD4+ of lymphocytes: [[flow/metric/pct_cd4_of_lymph/c1]], "
                               "[[flow/metric/pct_cd4_of_lymph/c2]] and [[flow/metric/pct_cd4_of_lymph/c3]]."})],
    ]


def test_scripted_run_with_compensation_and_2d_gate(comp_dir, tmp_path):
    from benchanalyst.figures import build
    from benchanalyst.methods import methods_markdown
    from benchanalyst.revise import gate_summary_for_run, regate
    d, truth = comp_dir
    run = tmp_path / "run"
    meta = agent.analyze(d, run, AgentConfig(max_turns=20), client=ScriptedClient(_steps()))
    assert meta["finished"], meta
    tr = (run / "trajectory.jsonl").read_text()
    assert '"flow_compensate"' in tr and '"flow_gate_2d"' in tr
    got = pd.read_csv(run / "summary.csv").set_index("subject")["pct_cd4_of_lymph"]
    for s, t in truth.items():
        lab = t["labels"]
        assert abs(got[s] - 100 * (lab == "CD4").sum() / np.isin(lab, LYMPH).sum()) < 0.5
    ops = json.loads((run / "recipe.json").read_text())["flow"]["ops"]
    assert [o["op"] for o in ops][:2] == ["declare_panel", "compensate"] and any(o["op"] == "gate_2d" for o in ops)
    assert not any(f["code"] == "flow.uncompensated_gating" for f in json.loads((run / "findings.json").read_text()))
    # methods
    txt = methods_markdown(run)
    assert "spillover matrix stored in each FCS file" in txt and "4-vertex polygon on FSC-A versus SSC-A" in txt
    # final figure: a 2-D panel
    m = build(run)
    p = next(p for p in m["panels"] if p["id"] == "flow_gating")
    assert "Two-dimensional panels" in p["legend"] and "lymph: polygon on FSC-A vs SSC-A" in p["legend"]
    assert "CD4 > 2.8" in p["legend"]                                      # the threshold panel is still there
    assert (run / p["files"]["png"]).stat().st_size > 5000
    # the editor's view of the finished run, and a new version with a moved polygon (no model)
    gates = gate_summary_for_run(run, tmp_path / "tmp")
    lg = next(g for g in gates if g["name"] == "lymph")
    assert lg["scatter"]["samples"]["c1"]["polygon"] == LYMPH_POLYGON and "figures" not in lg
    shrunk = [[20000, 20000], [60000, 60000], [60000, 140000], [20000, 140000]]
    m2 = regate(run, tmp_path / "v2", [{"gate": "lymph", "polygon": shrunk}])
    assert m2["finished"] and not m2["errors"], m2
    ops2 = json.loads((tmp_path / "v2" / "recipe.json").read_text())["flow"]["ops"]
    assert next(o for o in ops2 if o["op"] == "gate_2d")["polygon"] == shrunk
    assert "lymph: new polygon (4 vertices)" in (tmp_path / "v2" / "report.md").read_text()
    store = ArtifactStore.load(tmp_path / "v2")
    assert store.get("flow/c1/lymph/count").value < 0.8 * ArtifactStore.load(run).get("flow/c1/lymph/count").value
    # mixed changes: a per-sample polygon and a threshold
    m3 = regate(run, tmp_path / "v3", [{"gate": "lymph", "polygon": {"c2": shrunk}},
                                       {"gate": "CD4", "channel": "FITC-A", "threshold": 3.5}])
    assert m3["finished"] and not m3["errors"], m3


def test_gating_figure_with_per_sample_polygons(comp_dir, tmp_path):
    from benchanalyst.figures import build
    d, _ = comp_dir
    steps = _steps()
    shifted = [[x + 4000, y + 4000] for x, y in LYMPH_POLYGON]
    steps[4] = [("flow_gate_2d", {"name": "lymph", "parent": "root", "x": "FSC-A", "y": "SSC-A",
                                  "polygon": {"c3": shifted, "*": LYMPH_POLYGON}})]
    run = tmp_path / "run"
    meta = agent.analyze(d, run, AgentConfig(max_turns=20), client=ScriptedClient(steps))
    assert meta["finished"], meta
    p = next(p for p in build(run)["panels"] if p["id"] == "flow_gating")
    assert "per-sample gates" in p["legend"] and "c3 [(2.4e+04, 2.4e+04)" in p["legend"]


def test_integration_steps_settings_and_workflow_shapes():
    from benchanalyst import settings as sett
    from benchanalyst.workflows import flow_ops
    wf = {"recipe": {"flow": {"ops": [
        {"op": "compensate", "matrix": "file"},
        {"op": "gate_2d", "name": "lymph", "parent": "root", "x": "FSC-A", "y": "SSC-A",
         "polygon": {"c1": [[0, 0], [1, 0], [1, 1]], "c2": [[0, 0], [2, 0], [2, 2]]}}]}}, "parameters": []}
    ops = flow_ops(wf)
    assert ops[1]["polygon"] == [[0, 0], [1, 0], [1, 1]]
    assert "spillover matrices" in sett.prompt_section({"flow.compensate": True})
    assert "already compensated" in sett.prompt_section({"flow.compensate": False})


def test_population_table_stored_from_the_final_gates(comp_dir, tmp_path):
    """flow_tree before any gate stored an empty table that later gates never refreshed, so the replay (which builds
    the table from the final gates) differed and the audit reported a mismatch: finish stores it again."""
    d, _ = comp_dir
    ws = T.Workspace(d, tmp_path / "ws")
    T.execute(ws, "flow_load", {})
    T.execute(ws, "flow_tree", {})
    assert ws.store.get("flow/populations") is not None
    T.execute(ws, "flow_gate_2d", {"name": "lymph", "parent": "root", "x": "FSC-A", "y": "SSC-A",
                                   "polygon": LYMPH_POLYGON})
    T._refresh_final_tables(ws)
    import pandas as pd
    df = pd.read_csv(ws.store.run_dir / ws.store.get("flow/populations").path)
    assert set(df["population"]) == {"lymph"} and len(df) == 3
