"""Round 4, group C (eval/RECENT-PAPERS-EVAL.md, round-3 next plan 3-5): a gel ladder must be recorded in the data
folder or come with a source, and an unnamed ladder is not sized from a best fit alone; western-blot images of one
figure loaded with and without a transform are flagged; IF results say what makes them comparable with CellProfiler and
flag a whole-cell nuclear/cytoplasmic ratio. Every image is synthetic and built here or by the helpers it imports."""

import json

import numpy as np
import pandas as pd
import pytest
import tifffile

import benchanalyst.tools_gel  # noqa: F401  (registers the gel_ tools)
import benchanalyst.tools_westernblot  # noqa: F401  (registers the wb_ tools)
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import gel as gm
from benchanalyst.assays.gel import replay
from benchanalyst.assays.westernblot import WesternBlotSession, figure_key
from test_recent_gel_wb import _gel_session, _short_gel

LAD = "thermo_generuler_100bp_plus"


def _ws(tmp_path, name, notes=None, ask=None):
    d = tmp_path / name
    d.mkdir()
    _short_gel(d / "g.tif", LAD, 200)
    if notes:
        (d / "notes.txt").write_text(notes)
    ws = T.Workspace(d, tmp_path / f"out_{name}")
    ws.interactive, ws.ask_handler = bool(ask), ask
    for nm, args in (("gel_load", {}), ("gel_detect_lanes", {"gel": "g", "n_lanes": 3, "lane_labels": ["M", "WT", "mut"]})):
        txt, err = T.execute(ws, nm, args)
        assert not err, txt
    return ws


def _ladder(ws, **kw):
    txt, err = T.execute(ws, "gel_ladder", {"gel": "g", "lanes": [1], **kw})
    assert not err, txt
    T.execute(ws, "gel_detect_bands", {"gel": "g"})
    return json.loads(txt), ws.assays["gel"].bands_table()


def _blocks(ws):
    return {f.code for f in ws.findings.items if f.severity == "block" and f.code.startswith("gel.")}


# ------------------------------------------------------------------ 3a. a ladder the data folder does not record
def test_ladder_text_matching():
    assert gm.ladder_named_in_text("GeneRuler 100 bp Plus", "Lane 1: GeneRuler 100 bp Plus DNA Ladder (Thermo)")
    assert gm.ladder_named_in_text("thermo_generuler_100bp_plus", "marker SM0321 in lane 1")          # catalog number
    assert gm.ladder_named_in_text("GeneRuler 100 bp", "a 100 bp ladder in lane 1")                  # no vendor named
    assert not gm.ladder_named_in_text("GeneRuler 100 bp", "Lane 1: GeneRuler 100 bp Plus DNA Ladder")  # another one
    assert not gm.ladder_named_in_text("Takara DL5000", "The ladder product used was not recorded.")
    assert gm.ladder_named_in_text("Takara DL5000", "files: gel_DL5000_run2.tif")                    # a file name
    assert 3000.0 in gm._bp_numbers("the top marker band is 3 kb") and 800.0 in gm._bp_numbers("ladder top: 800")
    assert 3000.0 not in gm._bp_numbers("3000 cells per well")       # a bare number off a ladder line is not a size


def test_named_ladder_without_a_source_blocks_and_withholds_sizes(tmp_path):
    # the round-3 failure: a ladder named from memory (and a top band) that appear nowhere in the folder
    ws = _ws(tmp_path, "nosheet")
    res, bt = _ladder(ws, ladder="GeneRuler 100 bp Plus", top_band_bp=1500)
    f = next(f for f in ws.findings.items if f.code == "gel.ladder_unsourced")
    assert f.severity == "block" and "ladder_source" in f.message and "top_band_bp 1500" in f.message
    assert res["sizes_withheld"] == "unsourced" and res["unsourced"]["candidates"][0]["id"] == "A"
    assert bt["size_bp"].isna().all() and all("ladder not recorded" in t for t in bt["size"])
    a = {int(x.lane): float(x.size_bp_A) for x in bt.itertuples()}          # the reading is kept as a candidate
    assert abs(a[2] / 482 - 1) < 0.05 and abs(a[3] / 696 - 1) < 0.05
    s = ws.assays["gel"]
    assert s.store.get("gel/g/lane2/band1/size_bp") is None and s.store.get("gel/g/lane2/band1/size_bp_candidate_A")
    with pytest.raises(ValueError, match="not recorded"):
        s.digest("g", {"*": [482]})
    # ordering calls still stand: the readings agree on which product is larger
    assert a[3] > a[2]
    # the same call with a source: sized, no block
    res2, bt2 = _ladder(ws, ladder="GeneRuler 100 bp Plus", ladder_source="lab notebook, gel of 3 May")
    assert "gel.ladder_unsourced" not in _blocks(ws) and "sizes_withheld" not in res2
    sz = {int(x.lane): float(x.size_bp) for x in bt2.itertuples()}
    assert abs(sz[2] / 482 - 1) < 0.05
    assert s.ops[-2]["ladder_source"].startswith("lab notebook") and s.ops[-2]["sourced"] is True


def test_ladder_recorded_in_a_notes_file_needs_no_source(tmp_path):
    ws = _ws(tmp_path, "notes", notes="Gel run 3 May. Marker: GeneRuler 100 bp Plus (Thermo).\n")
    res, bt = _ladder(ws, ladder="GeneRuler 100 bp Plus")
    assert not _blocks(ws) and bt["size_bp"].notna().all()
    # a top band the notes do not give is not recorded either
    _ladder(ws, ladder="GeneRuler 100 bp Plus", top_band_bp=1500)
    assert "gel.ladder_unsourced" in _blocks(ws)


def test_unsourced_ladder_replays_withheld(tmp_path):
    ws = _ws(tmp_path, "rep")
    _ladder(ws, ladder="GeneRuler 100 bp Plus")
    s = ws.assays["gel"]
    new = replay({"ops": s.ops}, [ws.data_dir / "g.tif"], ArtifactStore(tmp_path / "replayed"))
    assert new.bands_table()["size_bp"].isna().all()           # the recorded verdict, not the API default
    assert "not recorded with the data" in gm.methods_text({"ops": s.ops})
    _ladder(ws, ladder="GeneRuler 100 bp Plus", ladder_source="the lab notebook")
    assert "came from the lab notebook" in gm.methods_text({"ops": s.ops})


# ------------------------------------------------------------------ 3b. an unnamed ladder
def test_unnamed_ladder_is_not_sized_from_a_best_fit(tmp_path):
    s, _ = _gel_session(tmp_path, LAD, 200)
    r = s.ladder("g", [1])
    f = next(f for f in s.findings if f.code == "gel.ladder_assumed")
    assert f.severity == "block" and "top_band_bp" in f.message and "sizes_bp" in f.message
    assert r["sizes_withheld"] == "not named" and r["unsourced"]["candidates"]
    s.detect_bands("g")
    bt = s.bands_table()
    assert bt["size_bp"].isna().all() and "size_bp_A" in bt.columns
    a = {int(x.lane): float(x.size_bp_A) for x in bt.itertuples()}
    assert a[3] > a[2]                                             # band order is kept
    # an explicit opt-in sizes from the best fit, as before (a warning names the ladder)
    r2 = s.ladder("g", [1], "best_fit")
    assert [x.severity for x in s.findings if x.code == "gel.ladder_assumed"] == ["warn"]
    assert "sizes_withheld" not in r2 and s.bands_table()["size_bp"].notna().all()


def test_best_fit_from_the_tools_needs_a_source(tmp_path):
    ws = _ws(tmp_path, "bf")
    res, bt = _ladder(ws, ladder="best_fit")
    assert "gel.ladder_unsourced" in _blocks(ws) and bt["size_bp"].isna().all()
    res, bt = _ladder(ws)                                          # unnamed: withheld, the block says what to give
    assert "gel.ladder_assumed" in _blocks(ws) and res["sizes_withheld"] == "not named"


def test_interactive_run_asks_which_ladder_was_loaded(tmp_path):
    asked = []

    def ask(q, options):
        asked.append((q, options))
        return options[0]                                          # the best reading
    ws = _ws(tmp_path, "ask", ask=ask)
    res, bt = _ladder(ws)
    assert asked and "Which ladder was loaded" in asked[0][0] and asked[0][1][-1].startswith("Not sure")
    assert res["ladder_from_scientist"]["ladder"] and "sizes_withheld" not in res
    assert not {"gel.ladder_unsourced", "gel.ladder_assumed"} & _blocks(ws) and bt["size_bp"].notna().all()
    assert ws.assays["gel"].ops[-2]["ladder_source"].startswith("the scientist")

    ws2 = _ws(tmp_path, "unsure", ask=lambda q, o: o[-1])
    res2, bt2 = _ladder(ws2, ladder="GeneRuler 100 bp Plus")
    assert res2["sizes_withheld"] == "unsourced" and bt2["size_bp"].isna().all() and ws2.questions


# ------------------------------------------------------------------ 4. western blot transforms
def _blot(path, centers, h=120, seed=0):
    """Bright bands on a dark background at the given lane centres (one band row)."""
    rng = np.random.default_rng(seed)
    w = int(max(centers)) + 30
    yy, xx = np.mgrid[0:h, 0:w]
    img = np.full((h, w), 800.0)
    for c in centers:
        img += 20000 * np.exp(-0.5 * ((yy - 60) / 3.0) ** 2) * (np.abs(xx - c) <= 8)
    tifffile.imwrite(path, (img + rng.normal(0, 30, img.shape)).clip(0, 65535).astype(np.uint16))


def test_figure_key():
    assert figure_key("Figure9_gel1_pX") == "figure 9" and figure_key("fig-2b_actin") == "figure 2"
    assert figure_key("SuppFig3_actin") == "figure 3" and figure_key("config_blot") is None


def test_transform_missing_on_one_image_of_a_figure_is_flagged(tmp_path):
    d = tmp_path / "wb"
    d.mkdir()
    # two membranes side by side in one file (a target and its total, 4 lanes each), and a loading control of 4 lanes
    _blot(d / "Fig3_target_and_total.tif", [30, 60, 90, 120, 170, 194, 218, 242])
    _blot(d / "Fig3_actin.tif", [30, 60, 90, 120], seed=1)
    ws = T.Workspace(d, tmp_path / "out")
    txt, err = T.execute(ws, "wb_load", {"transform": {"Fig3_actin": {"crop": [10, 0, 140, 120]}}})
    assert not err, txt
    res = json.loads(txt)
    f = [x for x in res["findings"] if x["code"] == "wb.transform_inconsistent"]
    assert len(f) == 1 and f[0]["severity"] == "warn" and f[0]["samples"] == ["Fig3_target_and_total"]
    assert "figure 3" in f[0]["message"] and "crop" in f[0]["message"]
    # the lane grid on the untransformed image does not fit: the mismatch points to the transform
    txt, err = T.execute(ws, "wb_detect_lanes", {"blot": "Fig3_target_and_total", "n_lanes": 4})
    assert not err, txt
    m = next(x for x in json.loads(txt)["findings"] if x["code"] == "wb.lane_count_mismatch")
    assert "loaded with a transform" in m["message"] and "Fig3_actin" in m["message"]
    # the same crop for both: consistent, nothing flagged
    ws2 = T.Workspace(d, tmp_path / "out2")
    txt, _ = T.execute(ws2, "wb_load", {"transform": {"Fig3_actin": {"crop": [10, 0, 140, 120]},
                                                      "Fig3_target_and_total": {"crop": [10, 0, 140, 120]}}})
    assert not [x for x in json.loads(txt)["findings"] if x["code"] == "wb.transform_inconsistent"]
    assert not [x for x in ws2.findings.items if x.code == "wb.transform_inconsistent"]


def test_different_rotations_in_a_figure_and_the_single_image_hint(tmp_path):
    d = tmp_path / "wb"
    d.mkdir()
    _blot(d / "fig1_a.tif", [30, 60, 90, 120])
    _blot(d / "fig1_b.tif", [30, 60, 90, 120], seed=2)
    s = WesternBlotSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load(sorted(d.glob("*.tif")))
    s.transform("fig1_a", rotate=180)
    s.transform("fig1_b", rotate=0, crop=[0, 0, 150, 120])
    f = [x for x in s.findings if x.code == "wb.transform_inconsistent"]
    assert len(f) == 1 and "different angles" in f[0].message
    # one image alone, no transform, a lane count that does not fit: the generic transform hint
    d2 = tmp_path / "one"
    d2.mkdir()
    _blot(d2 / "membrane.tif", [30, 60, 90, 120, 170, 194, 218, 242])
    s2 = WesternBlotSession(ArtifactStore(tmp_path / "run2"))
    s2.figures = False
    s2.load([d2 / "membrane.tif"])
    s2.detect_lanes("membrane", n_lanes=4)
    m = next(x for x in s2.findings if x.code == "wb.lane_count_mismatch")
    assert "was not transformed" in m.message and m.evidence["transform_hint"]


# ------------------------------------------------------------------ 5. IF: CellProfiler comparability
def test_if_results_say_what_is_comparable_with_cellprofiler(tmp_path):
    from test_recent_imaging import _if_field, _if_session
    _if_field(tmp_path / "if")
    s = _if_session(tmp_path / "if", tmp_path / "run")
    r = s.segment(channel="DAPI")
    assert "exclude_border=True" in r["comparability"] and "kept" in r["comparability"]
    r = s.segment(channel="DAPI", exclude_border=True)
    assert "dropped" in r["comparability"]
    ring = s.translocation("GFP")
    assert "CellProfiler" in ring["comparability"] and "ring" in ring["comparability"]
    assert "edge were dropped" in ring["comparability"]
    assert "ihc.whole_cell_ratio" not in {f.code for f in s.findings}
    # whole cell with a cell stain: info, with the ring's ratio on the same cells
    cell = s.translocation("GFP", cytoplasm="cell", cell_channel="AGP", gap_px=0)
    im = cell["images"][0]
    f = next(f for f in s.findings if f.code == "ihc.whole_cell_ratio")
    assert f.severity == "info" and "ring" in f.message and "Cells - Nuclei" in cell["comparability"]
    assert im["ratio_median_ring"] < im["ratio_median"]             # the ring samples the bright rim next to the nucleus
    assert s.store.get(f"ihc/{im['image']}/translocation/gfp/ratio_median_ring").value == pytest.approx(
        im["ratio_median_ring"], abs=1e-3)
    # whole cell without a cell stain: a warning
    s.translocation("GFP", cytoplasm="cell", gap_px=0)
    f = [f for f in s.findings if f.code == "ihc.whole_cell_ratio"]
    assert len(f) == 1 and f[0].severity == "warn" and "not a cell stain" in f[0].message
    # back to the ring: the whole-cell finding goes
    s.translocation("GFP")
    assert "ihc.whole_cell_ratio" not in {f.code for f in s.findings}
    assert pd.notna(ring["images"][0]["ratio_median"])
