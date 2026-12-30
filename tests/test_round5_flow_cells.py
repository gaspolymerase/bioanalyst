"""Round 5 (group L, round-4 next plan 1): the cells (debris) gate on FSC-A vs SSC-A. A drawn gate is checked
against the FSC density valley between debris and cells (flow.cells_gate_adds_debris: the events it keeps below the
valley and their viability-dye-positive share), and flow_gate_2d density={"fraction", "valley": true} drops the
events below that valley before keeping the densest fraction. All data are synthetic tubes built here."""

import json

import numpy as np
import pytest

from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.flow import CELLS_ADDED_PCT, FlowError, FlowSession, replay, scatter_valley

CH = ["FSC-A", "SSC-A", "DAPI-A", "APC-A"]


def _tube(rng, n=6000, debris=0.25, debris_dapi=0.6, dead=0.1):
    """Debris at low FSC/SSC (debris_dapi of it DAPI-positive), cells on FSC ~80,000 / SSC ~40,000 (dead of them
    DAPI-bright)."""
    k = int(debris * n)
    fsc = np.r_[rng.lognormal(np.log(8000), 0.45, k), rng.normal(80000, 10000, n - k)]
    ssc = np.r_[rng.lognormal(np.log(9000), 0.5, k), rng.normal(40000, 8000, n - k)]
    is_dead = np.r_[rng.random(k) < debris_dapi, rng.random(n - k) < dead]
    dapi = rng.normal(100, 40, n) + np.where(is_dead, rng.lognormal(np.log(15000), 0.4, n), 0)
    apc = rng.normal(100, 30, n)
    return {"FSC-A": fsc, "SSC-A": ssc, "DAPI-A": dapi, "APC-A": apc}


def _write_fcs(path, cols):
    import flowio
    x = np.column_stack([cols[c] for c in CH]).astype(np.float32)
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, x.flatten().tolist(), channel_names=CH, opt_channel_names=["", "", "DAPI", "APC"])


@pytest.fixture
def flow_dir(tmp_path):
    rng = np.random.default_rng(5)
    d = tmp_path / "fcs"
    d.mkdir()
    for name, kw in {"tube_a": {}, "tube_b": {"debris": 0.35}, "tube_c": {"debris": 0.15, "debris_dapi": 0.8}}.items():
        _write_fcs(d / f"{name}.fcs", _tube(rng, **kw))
    return d


def _fs(d, tmp_path):
    fs = FlowSession(ArtifactStore(tmp_path / "store"))
    fs.load(sorted(d.glob("*.fcs")))
    fs.declare_panel({"DAPI-A": "DAPI", "APC-A": "APC"})
    return fs


def test_scatter_valley_finds_the_debris_valley_and_not_a_valley_between_cell_populations():
    rng = np.random.default_rng(1)
    v = np.r_[rng.lognormal(np.log(8000), 0.45, 2000), rng.normal(80000, 10000, 6000)]
    val = scatter_valley(v)
    assert val and 15000 < val["at"] < 60000 and val["pct_below"] == pytest.approx(25, abs=4)
    # lymphocytes and monocytes (FSC ratio ~0.6) are two cell populations, not debris and cells
    w = np.r_[rng.normal(45000, 5000, 6000), rng.normal(75000, 6000, 3000)]
    assert scatter_valley(w) is None
    assert scatter_valley(rng.normal(80000, 10000, 5000)) is None          # no debris peak


def test_drawn_cells_gate_from_low_fsc_is_flagged_with_the_dapi_share(flow_dir, tmp_path):
    from benchanalyst import tools as T
    from benchanalyst import verifier
    ws = T.Workspace(flow_dir, tmp_path / "out")
    T.flow_load(ws)
    fs = ws.flow
    fs.declare_panel({"DAPI-A": "DAPI", "APC-A": "APC"})
    rep = fs.gate_2d("cells", "root", "FSC-A", "SSC-A", rectangle=[[5000, 0], [200000, 200000]])
    cc = fs.gates["cells"]["cells_check"]
    assert set(cc["flagged"]) == set(fs.samples)
    a = cc["samples"]["tube_a"]
    assert a["below_valley_pct_of_gate"] > 10 and a["drawn_lower_edge"] < a["valley"]
    assert a["edge_minus_valley"] == pytest.approx(a["drawn_lower_edge"] - a["valley"], rel=0.02)
    assert a["viability_channel"] == "DAPI-A"
    assert a["below_valley_viability_pos_pct"] > 40 > a["above_valley_viability_pos_pct"]
    assert "note" in rep["cells_check"] and "valley" in rep["cells_check"]["note"]
    verifier.verify(ws)
    f = [x for x in ws.findings.items if x.code == "flow.cells_gate_adds_debris"]
    assert f and f[0].severity == "warn" and '"valley": true' in f[0].message and "DAPI-A-positive" in f[0].message
    # redrawn from the valley: not flagged, the finding is resolved
    lo = max(r["valley"] for r in cc["samples"].values())
    fs.gate_2d("cells", "root", "FSC-A", "SSC-A", rectangle=[[lo, 0], [200000, 200000]])
    assert fs.gates["cells"]["cells_check"]["flagged"] == []
    verifier.verify(ws)
    assert not [x for x in ws.findings.items if x.code == "flow.cells_gate_adds_debris"]


def test_a_small_overlap_below_the_valley_is_not_flagged(flow_dir, tmp_path):
    fs = _fs(flow_dir, tmp_path)
    fs.gate_2d("probe", "root", "FSC-A", "SSC-A", rectangle=[[0, 0], [200000, 200000]])
    val = {s: r["valley"] for s, r in fs.gates["probe"]["cells_check"]["samples"].items()}
    # a lower edge a little below the valley keeps under CELLS_ADDED_PCT % of the gate there
    lo = {s: 0.93 * v for s, v in val.items()}
    fs.gate_2d("cells", "root", "FSC-A", "SSC-A", rectangle={s: [[lo[s], 0], [200000, 200000]] for s in lo})
    cc = fs.gates["cells"]["cells_check"]
    assert cc["flagged"] == [] and all(r["below_valley_pct_of_gate"] < CELLS_ADDED_PCT for r in cc["samples"].values())


def test_singlet_and_non_scatter_gates_get_no_cells_check(flow_dir, tmp_path):
    fs = _fs(flow_dir, tmp_path)
    fs.gate_2d("x", "root", "DAPI-A", "APC-A", rectangle=[[0, 0], [1000, 1000]])
    assert "cells_check" not in fs.gates["x"]


def test_density_gate_with_valley_drops_the_debris_and_replays(flow_dir, tmp_path):
    fs = _fs(flow_dir, tmp_path)
    plain = fs.gate_2d("dens", "root", "FSC-A", "SSC-A", density=0.99)
    rep = fs.gate_2d("cells", "root", "FSC-A", "SSC-A", density={"fraction": 0.99, "valley": True})
    for s, smp in fs.samples.items():
        f = smp.events[:, 0]
        vi = rep["samples"][s]["density"]["valley"]
        kept = fs.pops[s]["cells"]
        assert vi["channel"] == "FSC-A" and (f[kept] >= vi["valley"] - 1e-6).all()
        assert (f[fs.pops[s]["dens"]] < 20000).mean() > 0.1         # a plain density gate keeps the dense debris
        assert (f[kept] < 20000).mean() == 0
        assert fs.store.get(rep["samples"][s]["ids"]["valley"]).value == pytest.approx(vi["valley"])
    assert plain["samples"]["tube_a"]["pct_of_parent"] > rep["samples"]["tube_a"]["pct_of_parent"]
    # a density cells gate is not checked against itself
    assert "cells_check" not in fs.gates["cells"]
    # replay from the recipe gives the same populations
    rec = json.loads(json.dumps(fs.recipe()))
    fs2 = replay(rec, sorted(flow_dir.glob("*.fcs")), ArtifactStore(tmp_path / "replay"))
    for s in fs.samples:
        assert (fs2.pops[s]["cells"] == fs.pops[s]["cells"]).all()
    with pytest.raises(FlowError, match="forward-scatter"):
        fs.gate_2d("bad", "root", "DAPI-A", "APC-A", density={"fraction": 0.9, "valley": True})


def test_methods_prompt_and_tool_describe_the_cells_gate(flow_dir, tmp_path):
    from benchanalyst import agent, methods
    from benchanalyst import tools as T
    assert "valley" in methods._density_text({"fraction": 0.99, "valley": True})
    assert "valley" not in methods._density_text({"fraction": 0.97})
    assert '"valley": true' in agent.SYSTEM_PROMPT and "flow.cells_gate_adds_debris" in agent.SYSTEM_PROMPT
    g2 = T.TOOLS["flow_gate_2d"]["schema"]["function"]["description"]
    assert "flow.cells_gate_adds_debris" in g2
