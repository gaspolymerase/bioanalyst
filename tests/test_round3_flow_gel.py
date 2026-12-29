"""Round-3 fixes from the recent-paper evaluation: flow cut-offs on the stored scale (control_cut_raw, rule
"units": "raw"), the drawn-singlet-gate check against the density gate (flow.scatter_gate_differs), the viability
cut above the dye-negative peak (flow.live_cut_includes_dim), typed cuts from another scale, and the gel's
ambiguous unnamed ladder (candidate sizes, no single size, genotype calls only where every candidate agrees)."""

import json

import numpy as np
import pytest

from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.flow import FlowError, FlowSession, replay

CH = ["FSC-A", "FSC-H", "SSC-H", "SSC-W", "DAPI-A", "APC-A"]


def _write_fcs(path, cols):
    import flowio
    x = np.column_stack([cols[c] for c in CH]).astype(np.float32)
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, x.flatten().tolist(), channel_names=CH, opt_channel_names=["", "", "", "", "DAPI", "APC"])


def _tube(rng, n=4000, pos=0.0, dead=0.08, dim=0.06, dapi=True, apc=True):
    """Cells on a tight SSC-H/SSC-W cluster (10% diffuse outliers); DAPI: a negative peak at ~100, a dim shoulder
    (dying cells, ~1,500) and a bright dead peak (~20,000); APC bright on the positive fraction."""
    k_out = int(0.1 * n)
    fsc = rng.normal(80000, 8000, n)
    ssch = np.r_[rng.normal(40000, 2500, n - k_out), rng.uniform(5000, 120000, k_out)]
    sscw = np.r_[rng.normal(60000, 2500, n - k_out), rng.uniform(20000, 150000, k_out)]
    u = rng.random(n)
    dap = rng.normal(100, 40, n)
    if dapi:
        dap = dap + np.where(u < dead, rng.lognormal(np.log(20000), 0.3, n), 0) \
            + np.where((u >= dead) & (u < dead + dim), rng.lognormal(np.log(1500), 0.3, n), 0)
    is_pos = rng.random(n) < pos
    ap = rng.normal(100, 30, n) + (np.where(is_pos, rng.normal(4000, 600, n), 0) if apc else 0)
    fsc[:40] = rng.uniform(200, 20000, 40)           # a little debris, and a few bright events in every tube
    dap[-4:], ap[-4:] = 30000, 30000
    return {"FSC-A": fsc, "FSC-H": fsc * 0.9 + rng.normal(0, 1500, n), "SSC-H": ssch, "SSC-W": sscw,
            "DAPI-A": dap, "APC-A": ap}


@pytest.fixture
def flow_dir(tmp_path):
    rng = np.random.default_rng(11)
    d = tmp_path / "fcs"
    d.mkdir()
    for name, kw in {"stained_a": {"pos": 0.3}, "stained_b": {"pos": 0.6}, "fmo_apc": {"apc": False},
                     "unstained": {"apc": False, "dapi": False}}.items():
        _write_fcs(d / f"{name}.fcs", _tube(rng, **kw))
    return d


def _fs(d, tmp_path, sub="store"):
    fs = FlowSession(ArtifactStore(tmp_path / sub))
    fs.load(sorted(d.glob("*.fcs")))
    return fs


# ------------------------------------------------------------------ 1. control cut-off on the stored scale
def test_control_cut_on_a_transformed_channel_is_stored_on_both_scales(flow_dir, tmp_path):
    fs = _fs(flow_dir, tmp_path)
    fs.set_transform("APC-A", "asinh", 150)
    fs.gate("cells", "root", [{"channel": "FSC-A", "op": ">", "threshold": 25000}])
    rep = fs.gate("pos", "cells", [{"channel": "APC-A", "op": ">", "threshold": "control", "control": "fmo", "k": 3}])
    c = rep["control_cut"][0]
    raw = fs.samples["fmo_apc"].events[fs.pops["fmo_apc"]["cells"], fs.channel_index("APC-A")].astype(float)
    want_raw = float(raw.mean() + 3 * raw.std())                 # the lab's "mean + 3 SD of the APC-A signal"
    assert c["value_raw"] == pytest.approx(want_raw, rel=1e-9) and c["stats_on"] == "as stored"
    assert c["value"] == pytest.approx(float(np.arcsinh(want_raw / 150)), rel=1e-9)
    assert fs.store.get("flow/gate/pos/APC-A/control_cut").value == pytest.approx(c["value"])
    assert fs.store.get("flow/gate/pos/APC-A/control_cut_raw").value == pytest.approx(want_raw)
    assert c["ids"]["raw"] == "flow/gate/pos/APC-A/control_cut_raw"
    for s in ("stained_a", "stained_b"):     # per-sample thresholds also reported on the stored scale
        assert rep["samples"][s]["thresholds_raw"]["APC-A"] == pytest.approx(want_raw, rel=1e-3)
        assert fs.store.get(f"flow/{s}/gate/pos/APC-A_raw").value == pytest.approx(want_raw, rel=1e-3)
    # the statistics on the transformed values: a different number (the old behaviour), raw = its inverse
    rep2 = fs.gate("pos_g", "cells", [{"channel": "APC-A", "op": ">", "threshold": "control", "control": "fmo",
                                       "k": 3, "stat_scale": "gating"}])
    c2 = rep2["control_cut"][0]
    v = np.arcsinh(raw / 150)
    assert c2["value"] == pytest.approx(float(v.mean() + 3 * v.std())) and c2["stats_on"] == "asinh scale"
    assert c2["value_raw"] == pytest.approx(150 * np.sinh(c2["value"]))
    assert abs(c2["value_raw"] - want_raw) > 1e-3
    # without a transform both values are the same number (the published module runs)
    fs.set_transform("APC-A", "none")
    c3 = fs.gate("pos_l", "cells", [{"channel": "APC-A", "op": ">", "threshold": "control", "control": "fmo"}])
    assert c3["control_cut"][0]["value"] == pytest.approx(want_raw) == c3["control_cut"][0]["value_raw"]
    with pytest.raises(FlowError, match="units"):
        fs.gate("bad", "cells", [{"channel": "APC-A", "op": ">", "threshold": "control", "control": "fmo",
                                  "stat_scale": "lin-ish"}])


# ------------------------------------------------------------------ 2. typed cuts in raw units
def test_raw_units_threshold_is_converted_with_the_channel_transform(flow_dir, tmp_path):
    fs = _fs(flow_dir, tmp_path)
    fs.set_transform("DAPI-A", "asinh", 150)
    rep = fs.gate("live", "root", [{"channel": "DAPI-A", "op": "<", "threshold": 400, "units": "raw"}])
    want = float(np.arcsinh(400 / 150))
    assert rep["typed_raw_thresholds"][0]["gating_value"] == pytest.approx(want)
    for s in ("stained_a", "stained_b"):
        assert rep["samples"][s]["thresholds"]["DAPI-A"] == round(want, 2)
        assert rep["samples"][s]["thresholds_raw"]["DAPI-A"] == pytest.approx(400, rel=1e-3)
        dap = fs.samples[s].events[:, fs.channel_index("DAPI-A")]
        assert (fs.pops[s]["live"] == (dap <= 400)).all()
    # a {sample: number} map in raw units
    m = fs.gate("live_m", "root", [{"channel": "DAPI-A", "op": "<", "units": "raw",
                                    "threshold": {s: 300 for s in fs.samples}}])
    assert m["samples"]["stained_a"]["thresholds_raw"]["DAPI-A"] == pytest.approx(300, rel=1e-3)
    # the stored-scale number without units is refused with the hint
    with pytest.raises(FlowError, match='"units": "raw"'):
        fs.gate("bad", "root", [{"channel": "DAPI-A", "op": "<", "threshold": 400}])
    with pytest.raises(FlowError, match="not 'auto'"):
        fs.gate("bad", "root", [{"channel": "DAPI-A", "op": "<", "threshold": "auto", "units": "raw"}])
    with pytest.raises(FlowError, match="units must be"):
        fs.gate("bad", "root", [{"channel": "DAPI-A", "op": "<", "threshold": 2, "units": "volts"}])
    again = replay(fs.recipe(), sorted(flow_dir.glob("*.fcs")), ArtifactStore(tmp_path / "replay"))
    assert all((again.pops[s]["live"] == fs.pops[s]["live"]).all() for s in fs.samples)


def test_typed_cut_that_looks_like_another_scale_is_a_finding(flow_dir, tmp_path):
    from benchanalyst import verifier
    ws = _ws(flow_dir, tmp_path)
    fs = ws.flow
    fs.gate("pos", "root", [{"channel": "APC-A", "op": ">", "threshold": 10}])     # an asinh number, no transform
    assert fs.gates["pos"]["scale_suspect"]["stained_a"]["threshold"] == 10
    verifier.verify(ws)
    f = [x for x in ws.findings.items if x.code == "flow.threshold_scale_suspect"]
    assert f and f[0].severity == "warn" and "flow_set_transform" in f[0].message
    fs.remove("pos")
    fs.gate("pos", "root", [{"channel": "APC-A", "op": ">", "threshold": 1000}])
    verifier.verify(ws)
    assert not [x for x in ws.findings.items if x.code == "flow.threshold_scale_suspect"]   # resolved


def _ws(d, tmp_path):
    """A real workspace with the tubes loaded through the tool (the verifier reads it)."""
    from benchanalyst import tools as T
    ws = T.Workspace(d, tmp_path / "out")
    T.flow_load(ws)
    return ws


# ------------------------------------------------------------------ 3. drawn singlet gate vs density gate
def test_drawn_singlet_gate_far_from_the_density_gate_is_flagged(flow_dir, tmp_path):
    from benchanalyst import verifier
    ws = _ws(flow_dir, tmp_path)
    fs = ws.flow
    # a tight rectangle on the singlet cluster keeps ~60% where the densest 97% is the reference
    fs.gate_2d("singlets", "root", "SSC-H", "SSC-W", rectangle=[[37500, 57500], [42500, 62500]])
    dc = fs.gates["singlets"]["density_check"]
    assert set(dc["flagged"]) == set(fs.samples)
    s = dc["samples"]["stained_a"]
    assert s["density_kept_pct"] == pytest.approx(97, abs=1) and s["kept_pct"] < 80
    verifier.verify(ws)
    f = [x for x in ws.findings.items if x.code == "flow.scatter_gate_differs"]
    assert f and f[0].severity == "warn" and "density=0.97" in f[0].message
    # a generous drawn gate around the cluster is close to the density gate: not flagged, finding resolved
    fs.gate_2d("singlets", "root", "SSC-H", "SSC-W", rectangle=[[30000, 52000], [50000, 68000]])
    assert fs.gates["singlets"]["density_check"]["flagged"] == []
    verifier.verify(ws)
    assert not [x for x in ws.findings.items if x.code == "flow.scatter_gate_differs"]
    # density gates and debris gates (FSC vs SSC) are not checked
    fs.gate_2d("dens", "root", "SSC-H", "SSC-W", density=0.97)
    fs.gate_2d("cells", "root", "FSC-A", "SSC-H", rectangle=[[50000, 30000], [110000, 50000]])
    assert "density_check" not in fs.gates["dens"] and "density_check" not in fs.gates["cells"]


# ------------------------------------------------------------------ 4. viability cut above the negative peak
def test_live_cut_in_the_far_valley_reports_the_dim_events(flow_dir, tmp_path):
    from benchanalyst import verifier
    ws = _ws(flow_dir, tmp_path)
    fs = ws.flow
    fs.declare_panel({"DAPI-A": "DAPI", "APC-A": "APC"})
    fs.set_transform("DAPI-A", "asinh", 150)
    far = float(np.arcsinh(6000 / 150))          # between the dim shoulder and the dead peak
    rep = fs.gate("live", "root", [{"channel": "DAPI-A", "op": "<", "threshold": far}])
    ld = fs.gates["live"]["live_dim"]
    a = ld["samples"]["stained_a"]
    assert "stained_a" in ld["flagged"] and "unstained" not in ld["flagged"]
    assert a["pct_dim"] == pytest.approx(a["pct_live_at_cut"] - a["pct_live_at_edge"], abs=0.02)
    assert 4 < a["pct_dim"] < 9                   # the 6% dim shoulder (plus a little of the negative tail)
    assert a["edge_raw"] < 600 and "live_dim_note" in rep
    verifier.verify(ws)
    f = [x for x in ws.findings.items if x.code == "flow.live_cut_includes_dim"]
    assert f and f[0].severity == "info" and "which you used" in f[0].message
    # a cut at the negative peak's edge: nothing to report
    edge = a["edge"]
    fs.gate("live", "root", [{"channel": "DAPI-A", "op": "<", "threshold": edge}])
    assert "live_dim" not in fs.gates["live"]
    verifier.verify(ws)
    assert not [x for x in ws.findings.items if x.code == "flow.live_cut_includes_dim"]
    # a '>' gate (dead cells) and a non-viability channel are not checked
    fs.gate("dead", "root", [{"channel": "DAPI-A", "op": ">", "threshold": far}])
    fs.gate("neg", "root", [{"channel": "APC-A", "op": "<", "threshold": 1500}])
    assert "live_dim" not in fs.gates["dead"] and "live_dim" not in fs.gates["neg"]


# ------------------------------------------------------------------ 5. methods, tools, prompt
def test_methods_text_gives_the_control_cut_on_the_stored_scale(flow_dir, tmp_path):
    from benchanalyst import methods
    fs = _fs(flow_dir, tmp_path)
    fs.set_transform("APC-A", "asinh", 150)
    fs.set_transform("DAPI-A", "asinh", 150)
    fs.gate("live", "root", [{"channel": "DAPI-A", "op": "<", "threshold": 400, "units": "raw"}])
    rep = fs.gate("pos", "live", [{"channel": "APC-A", "op": ">", "threshold": "control", "control": "fmo_apc",
                                   "k": 3}])
    run = tmp_path / "run"
    run.mkdir()
    (run / "recipe.json").write_text(json.dumps({"flow": fs.recipe()}))
    arts = [{"id": aid, "kind": a.kind, "value": a.value} for aid, a in fs.store.items.items()]
    (run / "artifacts.json").write_text(json.dumps(arts))
    txt = methods.methods_markdown(run)
    raw = rep["control_cut"][0]["value_raw"]
    assert "mean + 3 SD of APC-A (on the stored values) in fmo_apc" in txt
    assert f"{raw:.4g} on the stored scale" in txt and "asinh (cofactor 150) scale" in txt
    assert "400 (stored scale, converted to the asinh (cofactor 150) scale)" in txt


def test_flow_tools_and_prompt_describe_raw_units_density_singlets():
    from benchanalyst import agent
    from benchanalyst import tools as T
    g = T.TOOLS["flow_gate"]["schema"]["function"]["description"]
    g2 = T.TOOLS["flow_gate_2d"]["schema"]["function"]["description"]
    assert '"units": "raw"' in g and "control_cut_raw" in g and "stat_scale" in g
    assert "flow.scatter_gate_differs" in g2
    p = agent.SYSTEM_PROMPT
    assert "density=0.97" in p and "control_cut_raw" in p and '"units": "raw"' in p
    assert "flow.live_cut_includes_dim" in p


def test_bench_shows_a_raw_unit_cut_on_the_gating_scale():
    from benchanalyst import bench

    class _Store(dict):
        pass

    class _A:
        kind, value = "number", 1.71
    store = _Store({"flow/s1/gate/live/DAPI-A": _A()})
    rows = bench._flow_gate_params(None, {"name": "live", "rules": [{"channel": "DAPI-A", "op": "<",
                                                                       "threshold": 400, "units": "raw"}]},
                                   store, lambda c: c)
    assert rows[0]["value"] == pytest.approx(1.71)


# ------------------------------------------------------------------ 6. gel: an ambiguous ladder is not sized
def _equal_band_gel(tmp_path):
    """A short run of GeneRuler 100 bp with every ladder band equally bright (no brighter reference band): the offset
    along the ladder cannot be told from the spacing alone (the top band in the image is 800 bp)."""
    from test_recent_gel_wb import _gel_session
    return _gel_session(tmp_path, "thermo_generuler_100bp", 266, ref_gain=1.0)


def test_ambiguous_ladder_reports_each_reading_and_withholds_calls(tmp_path):
    from benchanalyst.assays.gel import GelError
    s, _ = _equal_band_gel(tmp_path)
    r = s.ladder("g", [1], "thermo_generuler_100bp")
    cands = r["ambiguous"]["candidates"]
    assert len(cands) >= 2 and [c["id"] for c in cands][:2] == ["A", "B"]
    assert 800 in [c["top_band_bp"] for c in cands]                 # the true reading is among them
    f = [x for x in s.findings if x.code == "gel.ladder_ambiguous"]
    assert len(f) == 1 and f[0].severity == "block" and "No single size" in f[0].message
    assert "ladder's name" not in f[0].message                       # a named ladder: only top_band_bp settles it
    s.detect_bands("g")
    bt = s.bands_table()
    assert bt["size_bp"].isna().all() and all("ladder ambiguous" in t for t in bt["size"])
    true_id = next(c["id"] for c in cands if c["top_band_bp"] == 800)
    got = {int(x.lane): float(getattr(x, f"size_bp_{true_id}")) for x in bt.itertuples()}
    assert abs(got[2] / 482 - 1) < 0.05 and abs(got[3] / 696 - 1) < 0.05
    assert s.store.get("gel/g/lane2/band1/size_bp") is None
    assert s.store.get(f"gel/g/lane2/band1/size_bp_candidate_{true_id}").value == pytest.approx(got[2], rel=1e-3)
    # genotypes: withheld where the readings disagree ...
    g = s.genotype("g", {"WT": [482], "KO": [696]})
    lanes = {x["lane"]: x for x in g["lanes"]}
    assert lanes[2]["call"] == "withheld (ladder ambiguous)" and lanes[2]["status"].startswith("withheld")
    assert s.store.get("gel/g/count/WT").value == 0 and s.store.get("gel/g/count/KO").value == 0
    # ... and called where every reading gives the same call (no allele near any reading's sizes)
    g2 = s.genotype("g", {"WT": [3000], "KO": [4000]})
    assert all(x["call"] == "unexpected" and x["status"] == "ok" for x in g2["lanes"])
    assert "same call under every reading" in s.calls["g"]["lanes"][2]["flags"][0]
    with pytest.raises(GelError, match="ambiguous"):
        s.digest("g", {"*": [482]})
    # top_band_bp settles it as before: one size, no block (a remaining match note stays a warning, as before)
    s.ladder("g", [1], "thermo_generuler_100bp", top_band_bp=800)
    assert not [x for x in s.findings if x.code == "gel.ladder_ambiguous" and x.severity == "block"]
    assert "candidates" not in s.ladders["g"]
    bt = s.bands_table()
    sz = {int(x.lane): float(x.size_bp) for x in bt.itertuples()}
    assert abs(sz[2] / 482 - 1) < 0.05 and "size_bp_A" not in bt.columns


def _gel_ws(tmp_path, ask=None):
    from test_recent_gel_wb import _short_gel

    import benchanalyst.tools_gel  # noqa: F401  (registers the gel_ tools)
    from benchanalyst import tools as T
    d = tmp_path / ("ask" if ask else "batch")
    d.mkdir()
    _short_gel(d / "g.tif", "thermo_generuler_100bp", 266, ref_gain=1.0)
    # (round 4, deliberate) the ladder the call names must be recorded in the data folder (gel.ladder_unsourced)
    (d / "experiment.md").write_text("Lane 1: GeneRuler 100 bp DNA Ladder.\n")
    ws = T.Workspace(d, tmp_path / ("out_ask" if ask else "out_batch"))
    ws.interactive, ws.ask_handler = bool(ask), ask
    T.execute(ws, "gel_load", {})
    T.execute(ws, "gel_detect_lanes", {"gel": "g", "n_lanes": 3, "lane_labels": ["M", "WT", "mut"]})
    txt, err = T.execute(ws, "gel_ladder", {"gel": "g", "lanes": [1], "ladder": "GeneRuler 100 bp"})
    assert not err, txt
    return ws, json.loads(txt)


def test_ambiguous_ladder_asks_the_scientist_in_an_interactive_run(tmp_path):
    asked = []

    def ask(q, options):
        asked.append((q, options))
        return next(o for o in options if "top ladder band 800 bp" in o)
    ws, res = _gel_ws(tmp_path, ask)
    assert asked and "Which is right" in asked[0][0] and asked[0][1][-1].startswith("Not sure")
    assert res["settled_by_scientist"] == {"top_band_bp": 800} and "ambiguous" not in res
    assert ws.questions and ws.questions[0]["answer"].startswith(("A", "B", "C", "D"))
    assert not [f for f in ws.findings.items if f.code == "gel.ladder_ambiguous" and f.severity == "block"]
    assert ws.assays["gel"].ops[-1]["top_band_bp"] == 800          # replays settled
    # batch: nobody to ask, the gel stays unsized and the finding blocks
    ws2, res2 = _gel_ws(tmp_path, None)
    assert res2["ambiguous"] and not ws2.questions
    assert [f.severity for f in ws2.findings.items if f.code == "gel.ladder_ambiguous"] == ["block"]
