"""Round 5 (group L, round-4 next plan 2): western blot. Images loaded one by one (separate wb_load calls) stay in
one session, so the transform check compares them; when no control lane is usable (saturated), the unsaturated
pairs' ratios are reported with the saturated lanes marked instead of an empty table; two strips of one scan are
paired lane k with lane k+n (wb_normalize lane_offset). All blots are synthetic (synth_westernblot)."""

import json

import numpy as np
import pytest

import benchanalyst.tools_westernblot  # noqa: F401  (registers the wb_ tools)
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.westernblot import WbError, WesternBlotSession, find_images, methods_text, replay
from benchanalyst.synth_westernblot import kda_row, make_blot
from test_round4_gel_wb_if import _blot


def _session(d, tmp):
    s = WesternBlotSession(ArtifactStore(tmp))
    s.figures = False
    s.load(find_images(d))
    return s


# ------------------------------------------------------------------ 1. wb_load calls add to one session
def test_crops_loaded_one_by_one_are_compared(tmp_path):
    d = tmp_path / "wb"
    d.mkdir()
    _blot(d / "Fig3_target_and_total.tif", [30, 60, 90, 120, 170, 194, 218, 242])
    _blot(d / "Fig3_actin.tif", [30, 60, 90, 120], seed=1)
    ws = T.Workspace(d, tmp_path / "out")
    txt, err = T.execute(ws, "wb_load", {"files": ["Fig3_actin.tif"],
                                         "transform": {"Fig3_actin": {"crop": [10, 0, 140, 120]}}})
    assert not err, txt
    txt, err = T.execute(ws, "wb_load", {"files": ["Fig3_target_and_total.tif"]})
    assert not err, txt
    res = json.loads(txt)
    assert res["loaded_before"] == ["Fig3_actin"]
    assert set(ws.assays["westernblot"].blots) == {"Fig3_actin", "Fig3_target_and_total"}
    f = [x for x in res["findings"] if x["code"] == "wb.transform_inconsistent"]
    assert len(f) == 1 and f[0]["samples"] == ["Fig3_target_and_total"] and "crop" in f[0]["message"]
    assert [x for x in ws.findings.items if x.code == "wb.transform_inconsistent"]
    # loading it again with the same crop resolves it, and the session keeps one copy of each blot
    txt, err = T.execute(ws, "wb_load", {"files": ["Fig3_target_and_total.tif"],
                                         "transform": {"Fig3_target_and_total": {"crop": [10, 0, 140, 120]}}})
    assert not err, txt
    assert not [x for x in ws.findings.items if x.code == "wb.transform_inconsistent"]
    assert len(ws.assays["westernblot"].blots) == 2
    # the recipe replays the three loads into one session with the same blots
    s = ws.assays["westernblot"]
    r = replay(s.recipe(), sorted(d.glob("*.tif")), ArtifactStore(tmp_path / "replay"))
    assert {k: b.shape for k, b in r.blots.items()} == {k: b.shape for k, b in s.blots.items()}


def test_reloading_a_blot_clears_its_results_only(tmp_path):
    d = tmp_path / "blot"
    make_blot(d, seed=0)
    s = _session(d, tmp_path / "run")
    s.detect_lanes("blot1_GAPDH", n_lanes=8)
    s.detect_lanes("blot1_pAKT", lanes_from="blot1_GAPDH")
    s.detect_bands("blot1_GAPDH", "GAPDH")
    s.detect_bands("blot1_pAKT", "pAKT")
    s.load([d / "blot1_pAKT.tif"])
    assert ("blot1_GAPDH", "gapdh") in s.bands and ("blot1_pakt", "pakt") not in s.bands
    assert not [k for k in s.bands if k[0] == "blot1_pAKT"] and s.blots["blot1_GAPDH"].lanes
    assert not s.blots["blot1_pAKT"].lanes


# ------------------------------------------------------------------ 2. no usable control lane
def test_saturated_control_lane_keeps_the_unsaturated_ratios(tmp_path):
    d = tmp_path / "blot"
    truth = make_blot(d, seed=3, plant=("saturated_control",))
    s = _session(d, tmp_path / "run")
    s.detect_lanes("blot1_GAPDH", n_lanes=8)
    s.detect_lanes("blot1_pAKT", lanes_from="blot1_GAPDH")
    s.detect_bands("blot1_GAPDH", "GAPDH")
    s.detect_bands("blot1_pAKT", "pAKT")
    s.quantify("blot1_GAPDH", "GAPDH")
    s.quantify("blot1_pAKT", "pAKT")
    norm = s.normalize("blot1_pAKT", "pAKT", "blot1_GAPDH", "GAPDH", control_lanes=[1])
    lanes = {x["lane"]: x for x in norm["lanes"]}
    assert "saturated" in lanes[1]["status"] and lanes[1]["ratio"] is None
    assert all(x["normalized"] is None for x in lanes.values()) and "note" in norm
    raw = truth.set_index("lane")["target_over_loading_raw"]
    ok = [k for k, x in lanes.items() if x["ratio"] is not None]
    assert len(ok) == 7
    # the ratios are target / loading densities: proportional to the true amplitude ratios (one common factor)
    got = np.array([lanes[k]["ratio"] for k in ok]) / np.array([raw[k] for k in ok])
    assert np.std(got) / np.mean(got) < 0.1
    for k in ok:
        assert s.store.get(lanes[k]["ratio_id"]).value == pytest.approx(lanes[k]["ratio"], rel=1e-3)
        assert s.store.get(f"wb/blot1_pAKT/lane{k}/pakt/normalized") is None
    f = [x for x in s.findings if x.code == "wb.no_usable_control"]
    assert f and f[0].severity == "warn" and "never fill in" in f[0].message and f[0].evidence["saturated"] == [1]
    tab = s.lanes_table()
    assert tab["ratio_raw"].notna().sum() == 7 and tab["target_over_loading"].isna().all()
    assert "saturated" in tab.set_index("lane").loc[1, "status"]
    # an unsaturated control lane: normalized again, the finding is withdrawn
    norm2 = s.normalize("blot1_pAKT", "pAKT", "blot1_GAPDH", "GAPDH", control_lanes=[2])
    assert {x["lane"]: x["normalized"] for x in norm2["lanes"]}[2] == pytest.approx(1.0)
    assert not [x for x in s.findings if x.code == "wb.no_usable_control"]


# ------------------------------------------------------------------ 3. two strips of one scan
@pytest.mark.parametrize("seed", [0, 5])
def test_two_strips_pair_lane_k_with_lane_k_plus_n(seed, tmp_path):
    d = tmp_path / "strips"
    truth = make_blot(d, seed=seed, n_lanes=4, layout="strips")
    s = _session(d, tmp_path / "run")
    # lanes at the generator's centres (lane finding is not what this test is about): the target strip, then the
    # loading strip one strip width (4 lanes x 36 px) to the right
    cx = list(truth["center_x"]) + [c + 4 * 36 for c in truth["center_x"]]
    s.detect_lanes("blot1", lane_boundaries=[[int(c - 13), int(c + 13)] for c in cx])
    s.detect_bands("blot1", "pAKT", position=int(kda_row(60)), window=15, lanes=[1, 2, 3, 4])
    s.detect_bands("blot1", "GAPDH", position=int(kda_row(37)), window=15, lanes=[5, 6, 7, 8])
    s.quantify("blot1", "pAKT")
    s.quantify("blot1", "GAPDH")
    with pytest.raises(WbError):          # without the offset no lane has both bands
        s.normalize("blot1", "pAKT", "blot1", "GAPDH")
    norm = s.normalize("blot1", "pAKT", "blot1", "GAPDH", control_lanes=[1], lane_offset=4)
    tr = truth.set_index("lane")["target_over_loading"]
    lanes = {x["lane"]: x for x in norm["lanes"]}
    assert sorted(lanes) == [1, 2, 3, 4] and [lanes[k]["loading_lane"] for k in range(1, 5)] == [5, 6, 7, 8]
    err = [abs(lanes[k]["normalized"] / tr[k] - 1) for k in (2, 3, 4)]
    assert max(err) < 0.15, err
    assert list(s.lanes_table()["loading_lane"]) == [5, 6, 7, 8]
    assert "lane k +4" in methods_text(s.recipe())
    r = replay(s.recipe(), sorted(d.glob("*.tif")), ArtifactStore(tmp_path / "replay"))
    assert r.norm[("blot1", "pakt")]["lanes"][3]["normalized"] == pytest.approx(lanes[3]["normalized"], rel=1e-3)
    with pytest.raises(WbError, match="whole number"):
        s.normalize("blot1", "pAKT", "blot1", "GAPDH", lane_offset="four")


def test_wb_normalize_tool_takes_lane_offset():
    from benchanalyst import step_meta as sm
    props = T.TOOLS["wb_normalize"]["schema"]["function"]["parameters"]["properties"]
    assert "lane_offset" in props
    assert "lane_offset" in [p.key for p in sm.meta_for("wb_normalize").params]
