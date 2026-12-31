"""Round 6 (group R, round-5 next plan 6): when every band of a protein on a blot is saturated, every lane carries
status 'saturated', no ratio is stored, and one standard finding (wb.all_bands_saturated) gives the report the same
sentence in every run; when some pairs are unsaturated the marked-ratio behaviour of round 5 stays. Synthetic blots
(synth_westernblot, plant 'saturated_target')."""

import json

import pytest

import benchanalyst.tools_westernblot  # noqa: F401  (registers the wb_ tools)
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.westernblot import WbError, WesternBlotSession, all_saturated_sentence, find_images, replay
from benchanalyst.synth_westernblot import make_blot


def _quantified(d, tmp, plant):
    make_blot(d, seed=2, plant=plant)
    s = WesternBlotSession(ArtifactStore(tmp))
    s.figures = False
    s.load(find_images(d))
    s.detect_lanes("blot1_GAPDH", n_lanes=8)
    s.detect_lanes("blot1_pAKT", lanes_from="blot1_GAPDH")
    s.detect_bands("blot1_GAPDH", "GAPDH")
    s.detect_bands("blot1_pAKT", "pAKT")
    s.quantify("blot1_GAPDH", "GAPDH")
    q = s.quantify("blot1_pAKT", "pAKT")
    return s, q


def test_every_band_saturated_declines_uniformly(tmp_path):
    s, q = _quantified(tmp_path / "blot", tmp_path / "run", ("saturated_target",))
    assert all(x["status"] == "saturated" and x["density"] is None for x in q["lanes"])
    # one finding for the protein instead of one per lane, with the standard sentence
    allf = [f for f in s.findings if f.code == "wb.all_bands_saturated"]
    assert len(allf) == 1 and allf[0].severity == "block" and allf[0].samples == ["blot1_pAKT/pakt"]
    assert allf[0].message == all_saturated_sentence("blot1_pAKT pakt", 8, 1.0)
    assert "no band densities or ratios were computed" in allf[0].message
    assert not [f for f in s.findings if f.code == "wb.saturated_band"]
    norm = s.normalize("blot1_pAKT", "pAKT", "blot1_GAPDH", "GAPDH", control_lanes=[1])
    assert all(x["status"] == "saturated" and x["ratio"] is None and x["normalized"] is None for x in norm["lanes"])
    assert norm["note"] == allf[0].message
    # the lanes table carries 'saturated' in every lane; no ratio or normalized value is stored
    tab = s.lanes_table()
    assert (tab["status"] == "saturated").all() and tab["ratio_raw"].isna().all()
    for k in range(1, 9):
        assert s.store.get(f"wb/blot1_pAKT/lane{k}/pakt/ratio") is None
        assert s.store.get(f"wb/blot1_pAKT/lane{k}/pakt/normalized") is None
    # no second finding for the pair (the protein's finding covers it), and no 'no usable control' warning
    assert len([f for f in s.findings if f.code == "wb.all_bands_saturated"]) == 1
    assert not [f for f in s.findings if f.code == "wb.no_usable_control"]
    with pytest.raises(WbError, match="saturated"):
        s.summarize()
    # the replay reproduces the decline
    r = replay(s.recipe(), sorted((tmp_path / "blot").glob("*.tif")), ArtifactStore(tmp_path / "replay"))
    assert all(v["status"] == "saturated" for v in r.norm[("blot1_pAKT", "pakt")]["lanes"].values())


def test_same_sentence_on_another_blot(tmp_path):
    """Two blots that decline give the same sentence apart from the names (uniform across runs)."""
    s1, _ = _quantified(tmp_path / "a", tmp_path / "ra", ("saturated_target",))
    s2, _ = _quantified(tmp_path / "b", tmp_path / "rb", ("saturated_target",))
    m1 = [f.message for f in s1.findings if f.code == "wb.all_bands_saturated"]
    m2 = [f.message for f in s2.findings if f.code == "wb.all_bands_saturated"]
    assert m1 == m2 and len(m1) == 1


def test_one_saturated_band_keeps_the_marked_ratios(tmp_path):
    s, q = _quantified(tmp_path / "blot", tmp_path / "run", ("saturated_band",))
    assert sum(x["status"] == "saturated" for x in q["lanes"]) == 1
    assert not [f for f in s.findings if f.code == "wb.all_bands_saturated"]
    assert [f for f in s.findings if f.code == "wb.saturated_band"]
    norm = s.normalize("blot1_pAKT", "pAKT", "blot1_GAPDH", "GAPDH", control_lanes=[1])
    st = [x["status"] for x in norm["lanes"]]
    assert sum("refused: saturated" in x for x in st) == 1 and st.count("ok") == 7
    assert "note" not in norm


def test_every_pair_saturated_across_target_and_control(tmp_path):
    """Each lane has a saturated band in either the target or the loading control (neither alone is all
    saturated): no ratio can be computed, so the pair gets the standard finding."""
    s, _ = _quantified(tmp_path / "blot", tmp_path / "run", ())
    for k, v in s.bands[("blot1_pAKT", "pakt")]["quant"]["lanes"].items():
        if k <= 4:
            v["status"], v["density"] = "saturated", None
    for k, v in s.bands[("blot1_GAPDH", "gapdh")]["quant"]["lanes"].items():
        if k > 4:
            v["status"], v["density"] = "saturated", None
    norm = s.normalize("blot1_pAKT", "pAKT", "blot1_GAPDH", "GAPDH", control_lanes=[1])
    assert all(x["status"] == "saturated" for x in norm["lanes"])
    f = [x for x in s.findings if x.code == "wb.all_bands_saturated"]
    assert len(f) == 1 and f[0].samples == ["blot1_pAKT/pakt/over_gapdh"] and "lane pairs" in f[0].message
    assert norm["note"] == f[0].message


def test_tool_path_and_report_section(tmp_path):
    d = tmp_path / "blot"
    make_blot(d, seed=4, plant=("saturated_target",))
    ws = T.Workspace(d, tmp_path / "out")
    for name, args in [("wb_load", {}), ("wb_detect_lanes", {"blot": "blot1_GAPDH", "n_lanes": 8}),
                       ("wb_detect_lanes", {"blot": "blot1_pAKT", "lanes_from": "blot1_GAPDH"}),
                       ("wb_detect_bands", {"blot": "blot1_GAPDH", "target": "GAPDH"}),
                       ("wb_detect_bands", {"blot": "blot1_pAKT", "target": "pAKT"}),
                       ("wb_quantify", {"blot": "blot1_GAPDH", "target": "GAPDH"}),
                       ("wb_quantify", {"blot": "blot1_pAKT", "target": "pAKT"}),
                       ("wb_normalize", {"target_blot": "blot1_pAKT", "target": "pAKT", "loading_blot": "blot1_GAPDH",
                                         "loading": "GAPDH", "control_lanes": [1]})]:
        txt, err = T.execute(ws, name, args)
        assert not err, (name, txt)
    res = json.loads(txt)
    assert all(x["status"] == "saturated" for x in res["lanes"])
    from benchanalyst import report as R
    from benchanalyst import verifier
    verifier.verify(ws)
    sec = R.findings_section(ws)
    assert sec.count("wb.all_bands_saturated") == 1 and "no band densities or ratios were computed" in sec
