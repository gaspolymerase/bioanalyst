"""Round-4 flow fixes: the viability cut is described, not prescribed. flow.live_cut_includes_dim (cut above the
dye-negative peak's upper edge) and its counterpart flow.live_cut_inside_peak (cut inside the peak) give % live at the
cut and at the edge and ask for a reasoned choice; flow.per_sample_thresholds flags typed per-tube cuts that differ.
All data are synthetic mixtures: a dye-negative peak, a dim shoulder (dying cells) and a bright dead population."""

import numpy as np
import pytest

from benchanalyst.assays.flow import LIVE_EDGE_SD, FlowSession, negative_peak_edge
from benchanalyst.artifacts import ArtifactStore

CH = ["FSC-A", "SSC-A", "DAPI-A", "APC-A"]


def _mix(rng, n, neg=(100, 40), dim=0.06, dim_at=1500, dead=0.08, dead_at=20000, lognormal_neg=None):
    """Raw viability-dye values and which events belong to the dye-negative population."""
    u = rng.random(n)
    x = rng.lognormal(np.log(lognormal_neg[0]), lognormal_neg[1], n) if lognormal_neg else rng.normal(*neg, n)
    x = np.where(u < dead, rng.lognormal(np.log(dead_at), 0.3, n), x)
    x = np.where((u >= dead) & (u < dead + dim), rng.lognormal(np.log(dim_at), 0.4, n), x)
    return x, u >= dead + dim


# ------------------------------------------------------------------ 1. the negative peak's upper edge
@pytest.mark.parametrize("scale", ["asinh", "linear", "log10"])
@pytest.mark.parametrize("case", [dict(neg=(100, 40)), dict(neg=(1000, 300), dim=0.2, dim_at=6000),
                                  dict(neg=(300, 150), dim=0.1, dim_at=2000, dead=0.6),
                                  dict(lognormal_neg=(800, 0.5), dead=0.3, dim=0.1, dim_at=8000)])
def test_negative_peak_edge_sits_at_the_top_of_the_dye_negative_population(scale, case):
    if scale == "linear" and "lognormal_neg" in case:
        pytest.skip("a lognormal peak on a linear scale has no Gaussian core to measure")
    rng = np.random.default_rng(3)
    x, neg = _mix(rng, 20000, **case)
    f, inv = {"asinh": (lambda a: np.arcsinh(a / 150), lambda a: 150 * np.sinh(a)),
              "linear": (lambda a: a, lambda a: a),
              "log10": (lambda a: np.log10(np.clip(a, 1, None)), lambda a: 10 ** a)}[scale]
    pk = negative_peak_edge(f(x))
    assert pk and pk["edge"] == pytest.approx(pk["mode"] + LIVE_EDGE_SD * pk["sd"])
    edge = inv(pk["edge"])
    assert 100 * (x[neg] > edge).mean() < 1.0                      # keeps (almost) the whole negative population
    assert 100 * ((x > edge) & ~neg).mean() > 100 * (~neg).mean() - 1.5   # and stops before the dim/dead events


# ------------------------------------------------------------------ 2-4. through the gate and the verifier
def _write_fcs(path, cols):
    import flowio
    x = np.column_stack([cols[c] for c in CH]).astype(np.float32)
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, x.flatten().tolist(), channel_names=CH, opt_channel_names=["", "", "DAPI", "APC"])


@pytest.fixture
def flow_dir(tmp_path):
    rng = np.random.default_rng(21)
    d = tmp_path / "fcs"
    d.mkdir()
    for name, kw in {"stained_a": {}, "stained_b": {"dim": 0.12, "dead": 0.15}, "stained_c": {"dead": 0.3},
                     "unstained": {"dim": 0, "dead": 0}}.items():
        n = 6000
        dapi, _ = _mix(rng, n, **kw)
        _write_fcs(d / f"{name}.fcs", {"FSC-A": rng.normal(80000, 8000, n), "SSC-A": rng.normal(40000, 4000, n),
                                       "DAPI-A": dapi, "APC-A": rng.normal(100, 30, n)})
    return d


def _ws(d, tmp_path):
    from benchanalyst import tools as T
    ws = T.Workspace(d, tmp_path / "out")
    T.flow_load(ws)
    ws.flow.declare_panel({"DAPI-A": "DAPI", "APC-A": "APC"})
    ws.flow.set_transform("DAPI-A", "asinh", 150)
    return ws


def _codes(ws, code):
    return [f for f in ws.findings.items if f.code == code]


def test_cut_inside_the_negative_peak_warns_and_does_not_prescribe(flow_dir, tmp_path):
    from benchanalyst import verifier
    ws = _ws(flow_dir, tmp_path)
    fs = ws.flow
    inside = float(np.arcsinh(140 / 150))         # mode + 1 SD of the negative peak (100 +- 40 raw)
    rep = fs.gate("live", "root", [{"channel": "DAPI-A", "op": "<", "threshold": inside}])
    li = fs.gates["live"]["live_inside"]
    assert set(li["flagged"]) == set(fs.samples)  # the unstained tube too: the cut halves its only peak
    a = li["samples"]["stained_a"]
    assert a["pct_inside"] == pytest.approx(a["pct_live_at_edge"] - a["pct_live_at_cut"], abs=0.02)
    assert 12 < a["pct_neg_dropped"] < 22          # a cut at mode + 1 SD drops ~16% of a Gaussian peak
    assert "live_dim" not in fs.gates["live"] and "live_inside_note" in rep
    verifier.verify(ws)
    f = _codes(ws, "flow.live_cut_inside_peak")
    assert f and f[0].severity == "warn"
    msg = f[0].message
    assert "% live depends on this choice" in msg and "control cut-off" in msg and "which you used" in msg
    assert "put it at" not in msg and "% live is" in msg
    # a cut at the peak's edge: neither finding; the re-gate resolves the warning
    edge = a["edge"]
    fs.gate("live", "root", [{"channel": "DAPI-A", "op": "<", "threshold": edge}])
    assert "live_inside" not in fs.gates["live"] and "live_dim" not in fs.gates["live"]
    verifier.verify(ws)
    assert not _codes(ws, "flow.live_cut_inside_peak") and not _codes(ws, "flow.live_cut_includes_dim")


def test_cut_above_the_edge_is_described_not_moved(flow_dir, tmp_path):
    from benchanalyst import verifier
    ws = _ws(flow_dir, tmp_path)
    fs = ws.flow
    far = float(np.arcsinh(6000 / 150))           # between the dim shoulder and the dead peak
    fs.gate("live", "root", [{"channel": "DAPI-A", "op": "<", "threshold": far}],
            samples=["stained_a", "stained_b", "stained_c"])
    ld = fs.gates["live"]["live_dim"]
    assert "stained_b" in ld["flagged"] and "stained_c" in ld["flagged"]
    assert 9 < ld["samples"]["stained_b"]["pct_dim"] < 16        # the 12% shoulder
    assert "live_inside" not in fs.gates["live"]
    verifier.verify(ws)
    f = _codes(ws, "flow.live_cut_includes_dim")
    assert f and f[0].severity == "info"
    msg = f[0].message
    assert "put it at" not in msg and "% live depends on this choice" in msg and "which you used" in msg
    assert "unstained, dye-only or FMO control" in msg and "valley before the dead population" in msg


# ------------------------------------------------------------------ 5. per-tube cuts
def test_per_tube_cuts_that_differ_are_reported(flow_dir, tmp_path):
    from benchanalyst import verifier
    ws = _ws(flow_dir, tmp_path)
    fs = ws.flow
    cuts = {"stained_a": 1.3, "stained_b": 1.6, "stained_c": 1.9, "unstained": 0.8}
    rep = fs.gate("live", "root", [{"channel": "DAPI-A", "op": "<", "threshold": cuts}])
    pc = fs.gates["live"]["per_sample_cuts"][0]
    assert pc["n_tubes"] == 3 and pc["min"] == 1.3 and pc["max"] == 1.9    # the unstained tube is left out
    assert pc["max_raw"] == pytest.approx(150 * np.sinh(1.9), rel=1e-3) and "per_sample_cuts_note" in rep
    verifier.verify(ws)
    f = _codes(ws, "flow.per_sample_thresholds")
    assert f and f[0].severity == "warn" and "One cut for all stained tubes" in f[0].message
    assert "stored scale" in f[0].message
    # stained tubes on one value (a different value for the unstained control is fine): resolved
    fs.gate("live", "root", [{"channel": "DAPI-A", "op": "<", "threshold": {**{s: 1.6 for s in cuts},
                                                                             "unstained": 1.0}}])
    assert "per_sample_cuts" not in fs.gates["live"]
    verifier.verify(ws)
    assert not _codes(ws, "flow.per_sample_thresholds")
    # a marker channel: info, typed on the stored scale
    fs.gate("pos", "live", [{"channel": "APC-A", "op": ">", "units": "raw",
                             "threshold": {"stained_a": 120, "stained_b": 150, "stained_c": 120, "unstained": 120}}])
    pc = fs.gates["pos"]["per_sample_cuts"][0]
    assert pc["units"] == "raw" and (pc["min"], pc["max"]) == (120, 150)
    verifier.verify(ws)
    assert [f.severity for f in _codes(ws, "flow.per_sample_thresholds")] == ["info"]


def test_auto_and_control_cuts_are_not_per_tube_findings(flow_dir, tmp_path):
    fs = FlowSession(ArtifactStore(tmp_path / "s"))
    fs.load(sorted(flow_dir.glob("*.fcs")))
    fs.set_transform("DAPI-A", "asinh", 150)
    fs.gate("live", "root", [{"channel": "DAPI-A", "op": "<", "threshold": "control", "control": "unstained",
                              "k": 3}])
    fs.gate("hi", "root", [{"channel": "DAPI-A", "op": ">", "threshold": "auto"}])
    assert "per_sample_cuts" not in fs.gates["live"] and "per_sample_cuts" not in fs.gates["hi"]


# ------------------------------------------------------------------ 6. prompt
def test_prompt_no_longer_prescribes_the_peak_edge():
    from benchanalyst import agent
    p = agent.SYSTEM_PROMPT
    assert "belongs at the negative peak's edge" not in p and "ends where the negative peak has fallen off" not in p
    assert "flow.live_cut_inside_peak" in p and "flow.per_sample_thresholds" in p
    assert "flow.live_cut_includes_dim" in p and "dye-only or FMO control" in p
