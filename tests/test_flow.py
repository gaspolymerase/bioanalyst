import json
import shutil

import numpy as np
import pytest

from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import density
from benchanalyst.assays.flow import FlowError, FlowSession, replay
from conftest import write_fcs, STAINS


def test_density_finds_valley_between_two_peaks():
    rng = np.random.default_rng(0)
    v = np.r_[rng.normal(200, 30, 3000), rng.normal(700, 30, 1000)]
    d = density.describe(v)
    assert len(d["peaks"]) == 2
    (val,) = d["valleys"]
    assert 350 < val["at"] < 550 and val["depth"] < 0.05
    assert abs(val["pct_events_above"] - 25) < 1


def test_density_unimodal_reports_tail_not_valley():
    v = np.random.default_rng(0).normal(200, 50, 5000)
    d = density.describe(v)
    assert d["valleys"] == [] and "unimodal" in d["note"]
    t = d["right_tail_of_main_peak"]
    assert t["falls_below_25pct"]["at"] < t["falls_below_10pct"]["at"] < t["falls_below_2pct"]["at"]


def test_density_ignores_pileup_at_minimum():
    rng = np.random.default_rng(0)
    v = np.r_[np.zeros(3000), rng.normal(500, 40, 2000)]
    d = density.describe(v)
    assert d["pct_at_min"] == 60.0
    assert len(d["peaks"]) == 1


def _session(flow_dir, tmp_path):
    fs = FlowSession(ArtifactStore(tmp_path / "run"))
    fs.load(sorted(flow_dir.path.glob("*.fcs")))
    return fs


def test_gating_recovers_truth(flow_dir, tmp_path):
    fs = _session(flow_dir, tmp_path)
    assert fs.file_qc() == []
    fs.declare_panel(dict(zip(["FL1-H", "FL2-H", "FL3-H"], STAINS)))
    fs.gate("dead", "root", [{"channel": "PI", "op": ">", "threshold": "auto"}])
    fs.combine("live", ["root"], ["dead"])
    r = fs.gate("T", "live", [{"channel": "CD3", "op": ">", "threshold": "auto"}])
    for s in fs.samples:
        assert 380 < r["samples"][s]["thresholds"]["FL1-H"] < 480
    m = fs.metric("pct_t", "T", "live")
    for s, lab in flow_dir.truth.items():
        live = lab != "dead"
        want = 100 * (lab[live] == "T").mean()
        assert abs(m["samples"][s]["value"] - want) < 1.0
    a = fs.store.get(f"flow/metric/pct_t/s1")
    assert a.unit == "%" and abs(a.value - m["samples"]["s1"]["value"]) < 0.01


def test_threshold_maps_and_errors(flow_dir, tmp_path):
    fs = _session(flow_dir, tmp_path)
    with pytest.raises(FlowError):
        fs.gate("x", "nope", [{"channel": "FL1-H", "op": ">", "threshold": 1}])
    with pytest.raises(FlowError, match="no channel"):
        fs.gate("x", "root", [{"channel": "CD8", "op": ">", "threshold": 1}])
    r = fs.gate("hi", "root", [{"channel": "FL1-H", "op": ">", "threshold": {"s1": 400, "s2": 500, "s3": 600}}])
    assert r["samples"]["s2"]["thresholds"]["FL1-H"] == 500


def test_cut_density_is_high_inside_a_population(flow_dir, tmp_path):
    fs = _session(flow_dir, tmp_path)
    r = fs.gate("bad", "root", [{"channel": "FL2-H", "op": ">", "threshold": 150}])
    assert r["samples"]["s1"]["density_at_cut"]["FL2-H"] > 0.8
    r = fs.gate("good", "root", [{"channel": "FL2-H", "op": ">", "threshold": 430}])
    assert r["samples"]["s1"]["density_at_cut"]["FL2-H"] < 0.1


def test_file_qc_finds_planted_problems(flow_dir, tmp_path):
    d = tmp_path / "planted"
    d.mkdir()
    shutil.copy(flow_dir.path / "s1.fcs", d / "s1.fcs")
    shutil.copy(flow_dir.path / "s1.fcs", d / "s2.fcs")           # duplicate
    fs0 = _session(flow_dir, tmp_path)
    x3 = fs0.samples["s3"].events.copy()
    x3[:, 2] = 0                                                   # dead PI channel
    write_fcs(d / "s3.fcs", x3)
    shutil.copy(flow_dir.path / "s2.fcs", d / "s4.fcs")
    x5 = fs0.samples["s2"].events.copy()
    write_fcs(d / "s5.fcs", x5, ["CD19 PE", "CD3 FITC", "PI"])     # swapped names
    fs = FlowSession(ArtifactStore(tmp_path / "r2"))
    fs.load(sorted(d.glob("*.fcs")))
    codes = {(f.code, tuple(f.samples)) for f in fs.file_qc()}
    assert ("flow.duplicate_file", ("s1", "s2")) in codes
    assert ("flow.dead_channel", ("s3",)) in codes
    mism = fs.declare_panel(dict(zip(["FL1-H", "FL2-H", "FL3-H"], STAINS)))
    assert [f.samples for f in mism] == [["s5"]]


def test_replay_reproduces_counts(flow_dir, tmp_path):
    fs = _session(flow_dir, tmp_path)
    fs.gate("dead", "root", [{"channel": "PI", "op": ">", "threshold": "auto"}])
    fs.combine("live", ["root"], ["dead"])
    fs.gate("T", "live", [{"channel": "FL1-H", "op": ">", "threshold": 420}])
    fs.metric("pct_t", "T", "live")
    fs2 = replay(fs.recipe(), sorted(flow_dir.path.glob("*.fcs")), ArtifactStore(tmp_path / "rep"))
    for s in fs.samples:
        assert (fs.pops[s]["T"] == fs2.pops[s]["T"]).all()


def test_assignments_and_cluster(flow_dir, tmp_path):
    fs = _session(flow_dir, tmp_path)
    fs.gate("dead", "root", [{"channel": "PI", "op": ">", "threshold": "auto"}])
    fs.combine("live", ["root"], ["dead"])
    c = fs.cluster("live", ["FL1-H", "FL2-H"], 2)
    meds = [x["medians"]["FL1-H"] for x in c["clusters"]["s1"]]
    assert meds[0] < 300 < meds[1]
    df, info = fs.assignments(["dead", "live.c0", "live.c1"])
    assert info["unassigned_events"]["s1"] == 0 and info["overlapping_events"]["s1"] == 0
    assert set(df.population) == {"dead", "live.c0", "live.c1"}


def test_linear_scale_is_flagged_until_transformed(tmp_path):
    import flowio
    rng = np.random.default_rng(0)
    x = np.column_stack([rng.normal(80000, 10000, 3000),            # FSC: ignored
                         np.r_[rng.normal(0, 150, 2000), rng.lognormal(9, 0.6, 1000)]])
    p = tmp_path / "lin.fcs"
    with open(p, "wb") as fh:
        flowio.create_fcs(fh, x.astype(np.float32).flatten().tolist(), channel_names=["FSC-A", "FL1-A"],
                          opt_channel_names=["", "CD4"])
    fs = FlowSession(ArtifactStore(tmp_path / "r"))
    fs.load([p])
    (f,) = [f for f in fs.file_qc() if f.code == "flow.linear_scale"]
    assert f.evidence["channels"] == ["FL1-A"]
    fs.set_transform("CD4", "asinh", 150)
    assert not [f for f in fs.file_qc() if f.code == "flow.linear_scale"]


def test_threshold_outside_channel_range_is_rejected(flow_dir, tmp_path):
    fs = _session(flow_dir, tmp_path)
    fs.set_transform("CD3", "asinh", 150)
    with pytest.raises(FlowError, match="outside its range on asinh scale"):
        fs.gate("T", "root", [{"channel": "CD3", "op": ">", "threshold": 400}])
    r = fs.gate("T", "root", [{"channel": "CD3", "op": ">", "threshold": 1.8}])
    assert r["samples"]["s1"]["events"] > 0


def test_gate_notes_files_whose_stain_names_disagree(tmp_path):
    """From the planted HSCT runs: models swapped detectors for the file with swapped stain names."""
    import numpy as np
    from benchanalyst import tools as T
    from conftest import STAINS, synth_sample, write_fcs
    rng = np.random.default_rng(3)
    for i in (1, 2):
        x, _ = synth_sample(rng)
        write_fcs(tmp_path / f"s{i}.fcs", x, stains=STAINS if i == 1 else [STAINS[1], STAINS[0], STAINS[2]])
    ws = T.Workspace(tmp_path, tmp_path / "run")
    T.execute(ws, "flow_load", {})
    T.execute(ws, "flow_declare_panel", {"panel": {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}})
    assert any(f.code == "flow.panel_mismatch" and "by detector" in f.message for f in ws.findings.items)
    out, err = T.execute(ws, "flow_gate", {"name": "T", "parent": "root",
                                           "rules": [{"channel": "CD3", "op": ">", "threshold": 400}]})
    notes = json.loads(out)["panel_notes"]
    assert not err and len(notes) == 1 and notes[0].startswith("s2:") and "FL1-H" in notes[0]
