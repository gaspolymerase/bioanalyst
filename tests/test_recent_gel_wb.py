"""Fixes from the recent-papers evaluation, DNA gels and western blots (eval/RECENT-PAPERS-EVAL.md, C15/C16): the ladder
table, sizing a short run whose top ladder bands ran off (named, hinted, or unnamed ladder), re-detected lanes, overloaded
products, table writers with column reshaping, and for blots: rotate / deskew / crop before lane finding, lane counting
on faint textured membranes, and the band-row fallback in detect_bands. Every image is built here."""

import json

import numpy as np
import pandas as pd
import pytest
import tifffile
from scipy import ndimage as ndi

import benchanalyst.tools_gel  # (registers the gel_ tools)
import benchanalyst.tools_westernblot  # noqa: F401  (registers the wb_ tools)
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import gel as gm
from benchanalyst.assays import westernblot as wbm
from benchanalyst.assays.gel import GelSession
from benchanalyst.assays.westernblot import WesternBlotSession, find_lane_grid
from benchanalyst.synth_gel import row_of
from benchanalyst.synth_westernblot import _lane_shape


# ------------------------------------------------------------------ synthetic gels
def _short_gel(path, ladder_id, crop_top, samples=(482, 696), full_h=520, seed=0, ref_gain=2.0, sample_amp=0.6):
    """A gel lane set (ladder + sample lanes) on the synth_gel migration curve, cropped `crop_top` px from the top so
    the ladder's largest bands are not in the image (a short run, or a crop below the top bands). Reference bands are
    ref_gain x brighter, as the vendor makes them. Returns {size: row in the cropped image}."""
    lad = gm.ladders()[ladder_id]
    rng = np.random.default_rng(seed)
    pitch, lw = 34, 22
    w = pitch * (1 + len(samples)) + 10
    rr = np.arange(full_h, dtype=float)[:, None]
    x = np.arange(w)
    img = np.zeros((full_h, w))

    def band(k, bp, amp, sig=2.6):
        c = 5 + pitch * k + pitch / 2
        img[:] += amp * np.exp(-0.5 * ((rr - row_of(bp, full_h)) / sig) ** 2) * \
            np.clip((lw / 2 + 1 - np.abs(x - c)) / 2, 0, 1)[None, :]

    ref = set(lad.get("reference_bp") or [])
    for s in lad["sizes_bp"]:
        band(0, s, 0.35 * (ref_gain if s in ref else 1.0))
    for k, s in enumerate(samples, 1):
        band(k, s, sample_amp)
    img = (img + 0.03 + rng.normal(0, 0.004, img.shape))[crop_top:]
    tifffile.imwrite(path, np.round(65535 * np.clip(img, 0, 1)).astype(np.uint16))
    return {s: row_of(s, full_h) - crop_top for s in list(lad["sizes_bp"]) + list(samples)}


def _gel_session(tmp_path, ladder_id, crop_top, **kw):
    d = tmp_path / f"g_{ladder_id}_{crop_top}"
    d.mkdir()
    truth = _short_gel(d / "g.tif", ladder_id, crop_top, **kw)
    s = GelSession(ArtifactStore(tmp_path / f"run_{ladder_id}_{crop_top}"))
    s.figures = False
    s.load([d / "g.tif"])
    s.detect_lanes("g", n_lanes=3, lane_labels=["M", "WT", "mut"])
    return s, truth


def _sizes(s):
    bt = s.bands_table()
    return {int(r.lane): float(r.size_bp) for r in bt.itertuples() if pd.notna(pd.to_numeric(r.size_bp, errors="coerce"))}


# ------------------------------------------------------------------ the ladder table
def test_ladder_table_holds_the_common_ladders_in_order():
    lads = gm.ladders()
    for lid in ("neb_100bp", "neb_1kb", "neb_1kb_plus", "neb_50bp", "takara_dl2000", "takara_dl5000",
                "thermo_generuler_100bp", "thermo_generuler_100bp_plus", "thermo_generuler_1kb",
                "thermo_generuler_1kb_plus", "thermo_generuler_50bp", "invitrogen_1kb_plus", "invitrogen_100bp",
                "promega_100bp", "promega_1kb"):
        lad = lads[lid]
        sz = lad["sizes_bp"]
        assert sz and sz == sorted(sz, reverse=True) and len(set(sz)) == len(sz), lid
        assert set(lad["reference_bp"]) <= set(sz), lid
        assert lad["source_url"] and lad["provenance"], lid
    assert lads["neb_100bp"]["sizes_bp"] == [1517, 1200, 1000, 900, 800, 700, 600, 517, 500, 400, 300, 200, 100]
    assert lads["takara_dl2000"]["sizes_bp"] == [2000, 1000, 750, 500, 250, 100]
    assert sum(lads["takara_dl5000"]["sizes_bp"]) == 14100
    # names a sheet uses
    for name, want in {"DL2000 DNA Marker (Takara)": "takara_dl2000", "DL2,000 marker": "takara_dl2000",
                       "Takara DL5000": "takara_dl5000", "100 bp DNA Ladder (NEB, N3231)": "neb_100bp",
                       "NEB 1 kb ladder": "neb_1kb"}.items():
        lad, how, _ = gm.resolve_ladder(name)
        assert lad["id"] == want, name
        assert "check the datasheet" in how          # entered from the vendor's list, not re-read: said so


# ------------------------------------------------------------------ short runs
@pytest.mark.parametrize("ladder_id,crop_top", [("thermo_generuler_100bp", 266), ("thermo_generuler_100bp", 276),
                                                ("thermo_generuler_100bp_plus", 240)])
def test_short_run_top_bands_ran_off_named_ladder(tmp_path, ladder_id, crop_top):
    """The top ladder bands are not in the image: the top visible band must not be taken for the ladder's largest
    (that read a 482 bp product as ~680 bp); the brighter reference band places the run."""
    s, truth = _gel_session(tmp_path, ladder_id, crop_top)
    r = s.ladder("g", [1], ladder_id)
    lane = r["lanes"][0]
    assert lane["recognised"] and max(lane["range_bp"]) < max(gm.ladders()[ladder_id]["sizes_bp"])
    for b in lane["bands"]:                  # every matched band sits at its true row
        sz = float(b["bp"].split("/")[0])
        assert abs(b["row"] - truth[sz]) < 2, b
    s.detect_bands("g")
    got = _sizes(s)
    assert abs(got[2] / 482 - 1) < 0.05 and abs(got[3] / 696 - 1) < 0.05, got


def test_top_band_hint_and_equal_bands_are_ambiguous(tmp_path):
    # without brighter reference bands (all ladder bands equal) the offset along the ladder cannot be told from the
    # spacing alone: the match says so and asks for top_band_bp ...
    s, _ = _gel_session(tmp_path, "thermo_generuler_100bp", 266, ref_gain=1.0)
    s.ladder("g", [1], "thermo_generuler_100bp")
    assert "gel.ladder_ambiguous" in {f.code for f in s.findings}
    # ... which settles it (the top band in the image is 800 bp)
    s.ladder("g", [1], "thermo_generuler_100bp", top_band_bp=800)
    s.detect_bands("g")
    got = _sizes(s)
    assert abs(got[2] / 482 - 1) < 0.05, got


@pytest.mark.parametrize("ladder_id,crop_top", [("thermo_generuler_100bp", 266), ("thermo_generuler_1kb_plus", 170),
                                                ("takara_dl2000", 200), ("invitrogen_1kb_plus", 150)])
def test_unnamed_ladder_tries_every_ladder(tmp_path, ladder_id, crop_top):
    """No ladder recorded: every ladder in the table is matched, the best is used and named with the ranking.
    (round 4, deliberate) the best fit sizes the gel only when the caller opts in (ladder='best_fit'); without it the
    sizes are withheld (tests/test_round4_gel_wb_if.py)."""
    s, _ = _gel_session(tmp_path, ladder_id, crop_top)
    r = s.ladder("g", [1], "best_fit")
    f = next(f for f in s.findings if f.code == "gel.ladder_assumed")
    assert "not named" in f.message and f.evidence["candidates"][0]["ladder"] == f.evidence["ladder"]
    assert "fits best" in r["resolved_as"]
    s.detect_bands("g")
    got = _sizes(s)
    if r.get("ambiguous"):
        # (round 3, deliberate) another ladder in the table reads the lane about as well: no single size is reported;
        # the best reading (candidate A) still gives the right sizes, and gel.ladder_ambiguous blocks
        assert not got
        bt = s.bands_table()
        a = {int(x.lane): float(x.size_bp_A) for x in bt.itertuples()}
        assert abs(a[2] / 482 - 1) < 0.05 and abs(a[3] / 696 - 1) < 0.05, (r["ladder"], a)
        assert any(f.code == "gel.ladder_ambiguous" and f.severity == "block" for f in s.findings)
    else:
        assert abs(got[2] / 482 - 1) < 0.05 and abs(got[3] / 696 - 1) < 0.05, (r["ladder"], got)
    assert s.ops[-2]["op"] == "ladder" and s.ops[-2]["ladder"] == "best_fit"     # replays as a search


def test_reference_band_on_a_faint_peak_is_flagged():
    sizes = gm.ladders()["thermo_generuler_100bp"]["sizes_bp"]
    rows = [row_of(x, 520) - 266 for x in sizes if row_of(x, 520) - 266 > 5]       # 800 ... 100 bp seen
    seen = [x for x in sizes if row_of(x, 520) - 266 > 5]
    hts = [0.3 if x == 500 else 1.0 for x in seen]      # the 500 bp reference band is fainter than its neighbours
    m = gm.match_ladder(rows, hts, sizes, [500])
    assert m["ambiguous"]


# ------------------------------------------------------------------ re-detected lanes, overloaded products
def test_redetecting_lanes_clears_the_old_grid(tmp_path):
    """Lanes re-detected with another count: the ladder fit, bands and roles of the old grid go (a ladder fit then
    failed with 'no lane 4' from the stale bands)."""
    s, _ = _gel_session(tmp_path, "thermo_generuler_100bp_plus", 200)
    s.ladder("g", [1], "thermo_generuler_100bp_plus")
    s.detect_bands("g")
    s.detect_lanes("g", lane_boundaries=[[5, 39], [39, 73]])          # two lanes now: lane 3 is gone
    assert "g" not in s.bands and "g" not in s.ladders and s.roles["g"] == {}
    s.ladder("g", [1], "thermo_generuler_100bp_plus")
    s.detect_bands("g")
    assert set(_sizes(s)) == {2}


def test_overloaded_broad_product_is_kept(tmp_path):
    # a heavily loaded PCR product is broader than the ladder bands at its row; it is the lane's band, not a swell
    d = tmp_path / "ov"
    d.mkdir()
    full_h, w = 400, 3 * 34 + 10
    rr = np.arange(full_h, dtype=float)[:, None]
    x = np.arange(w)
    img = np.full((full_h, w), 0.03)

    def band(k, bp, amp, sig):
        c = 5 + 34 * k + 17
        img[:] += amp * np.exp(-0.5 * ((rr - row_of(bp, full_h)) / sig) ** 2) * \
            np.clip((12 - np.abs(x - c)) / 2, 0, 1)[None, :]

    for sz in gm.ladders()["thermo_generuler_100bp_plus"]["sizes_bp"]:
        band(0, sz, 0.3, 2.0)
    band(1, 482, 0.8, 5.5)                      # 2.75x the ladder's band width
    band(2, 696, 0.8, 2.2)
    img += np.random.default_rng(0).normal(0, 0.003, img.shape)
    tifffile.imwrite(d / "g.tif", np.round(65535 * np.clip(img, 0, 1)).astype(np.uint16))
    s = GelSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load([d / "g.tif"])
    s.detect_lanes("g", n_lanes=3)
    s.ladder("g", [1], "thermo_generuler_100bp_plus")
    s.detect_bands("g")
    got = _sizes(s)
    assert 2 in got and abs(got[2] / 482 - 1) < 0.08, got


# ------------------------------------------------------------------ table writers
def test_gel_and_wb_writers_select_rename_and_reshape(tmp_path):
    d = tmp_path / "gel"
    d.mkdir()
    _short_gel(d / "g.tif", "thermo_generuler_100bp_plus", 200)
    (d / "notes.txt").write_text("ladder: GeneRuler 100 bp Plus\n")   # (round 4) the ladder must be recorded
    ws = T.Workspace(d, tmp_path / "out")
    T.execute(ws, "gel_load", {})
    T.execute(ws, "gel_detect_lanes", {"gel": "g", "n_lanes": 3})
    T.execute(ws, "gel_ladder", {"gel": "g", "lanes": [1], "ladder": "GeneRuler 100 bp Plus"})
    T.execute(ws, "gel_detect_bands", {"gel": "g"})
    txt, err = T.execute(ws, "gel_write_table", {"filename": "bands.csv", "what": "bands",
                                                 "columns": ["lane", {"bp": "size_bp|round:0"}, {"kit": "const:x"}]})
    assert not err, txt
    df = pd.read_csv(tmp_path / "out" / "bands.csv")
    assert list(df.columns) == ["lane", "bp", "kit"] and set(df.kit) == {"x"}
    assert df.bp.notna().any() and all(float(v).is_integer() for v in df.bp.dropna())
    txt, err = T.execute(ws, "gel_write_table", {"filename": "b2.csv", "what": "bands", "columns": {"Lane": "LANE"}})
    assert not err and list(pd.read_csv(tmp_path / "out" / "b2.csv").columns) == ["Lane"]
    txt, err = T.execute(ws, "gel_write_table", {"filename": "b3.csv", "what": "bands", "columns": ["nope"]})
    assert err and "unknown fields" in txt and "Rename with" in txt

    d2 = tmp_path / "wb"
    d2.mkdir()
    img, _ = _textured_blot(1, amp=0.3, texture=0.002)
    tifffile.imwrite(d2 / "blot.tif", img)
    ws2 = T.Workspace(d2, tmp_path / "out2")
    T.execute(ws2, "wb_load", {})
    T.execute(ws2, "wb_detect_lanes", {"blot": "blot", "n_lanes": 4})
    T.execute(ws2, "wb_detect_bands", {"blot": "blot", "target": "actin", "position": 120})
    T.execute(ws2, "wb_quantify", {"blot": "blot", "target": "actin"})
    txt, err = T.execute(ws2, "wb_write_table", {"filename": "bands.csv", "what": "bands",
                                                 "columns": [{"Lane": "lane"}, "density|round:1"]})
    assert not err, txt
    df = pd.read_csv(tmp_path / "out2" / "bands.csv")
    assert list(df.columns) == ["Lane", "density"] and len(df) == 4


# ------------------------------------------------------------------ western blots
def _textured_blot(seed=0, n=4, pitch=40.0, x_first=150.0, amp=0.05, rows=(120,), w=520, h=300, tilt_deg=0.0,
                   texture=0.007):
    """A faint blot on a textured membrane: the membrane is a raised rectangle with sharp edges inside a wider scan,
    with smooth isotropic texture, specks and short scratches; n lanes of faint bands. Returns (uint16 image, lane
    centres)."""
    rng = np.random.default_rng(seed)
    yy, xs = np.arange(h)[:, None].astype(float), np.arange(w, dtype=float)
    memb = ndi.gaussian_filter(((xs > 60) & (xs < 460)).astype(float)[None, :] * ((yy > 30) & (yy < 270)), 2)
    tex = ndi.gaussian_filter(rng.standard_normal((h, w)), 2.5)
    sig = 0.05 + 0.08 * memb + texture * tex / tex.std() * memb
    centers = [x_first + pitch * k for k in range(n)]
    for r in rows:
        for c in centers:
            sig = sig + amp * rng.uniform(0.7, 1.3) * np.exp(-0.5 * ((yy - r) / 3.5) ** 2) * \
                _lane_shape(xs, c, half_width=14)[None, :]
    for _ in range(40):
        y, x = rng.integers(35, 265), rng.integers(65, 455)
        sig[y:y + 2, x:x + rng.integers(1, 4)] += rng.uniform(0.02, 0.08)
    if tilt_deg:
        sig = ndi.rotate(sig, tilt_deg, reshape=False, order=1, mode="nearest")
    sig = np.clip(sig + rng.normal(0, 0.002, sig.shape), 0, 1)
    return np.round(65535 * sig).astype(np.uint16), centers


def test_lane_count_on_faint_textured_membranes():
    """Whole-image column profiles of faint blots on textured membranes split into 9-18 'lanes'; the profile over the
    band rows, lanes as wide as lanes that carry the band, and a regular comb give the 4 lanes."""
    exact_auto = exact_n = 0
    for seed in range(4):
        img, centers = _textured_blot(seed)
        sig = img.astype(float)
        old = find_lane_grid(sig, None)                   # the gel module's whole-image profile (unchanged)
        auto = find_lane_grid(sig, None, band_rows=True)
        given = find_lane_grid(sig, 4, band_rows=True)
        assert len(old["lanes"]) >= 9
        assert 4 <= len(auto["lanes"]) <= 6, [ln["center"] for ln in auto["lanes"]]
        got = [ln["center"] for ln in auto["lanes"]]
        exact_auto += len(got) == 4 and all(abs(a - b) < 4 for a, b in zip(got, centers))
        exact_n += all(abs(ln["center"] - c) < 4 for ln, c in zip(given["lanes"], centers))
    assert exact_auto >= 2 and exact_n >= 3, (exact_auto, exact_n)


def test_band_row_with_a_bright_marker_and_two_targets_falls_back(tmp_path):
    """No rows given and two strong band rows: the band row found in most lanes is used, with a warning (it used to
    raise), and lanes are found from a band row that shows the lanes, not from the marker's bands."""
    d = tmp_path / "wb"
    d.mkdir()
    img, centers = _textured_blot(2, amp=0.25, rows=(120, 200), texture=0.003)
    tifffile.imwrite(d / "blot.tif", img)
    s = WesternBlotSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load([d / "blot.tif"])
    r = s.detect_lanes("blot")
    assert [round((ln["x0"] + ln["x1"]) / 2) for ln in s.blots["blot"].lanes] == pytest.approx(centers, abs=3)
    assert "band rows" in r["method"]
    b = s.detect_bands("blot", "x")
    assert all(ln["detected"] for ln in b["lanes"])
    f = next(f for f in s.findings if f.code == "wb.band_row_assumed")
    assert f.evidence["others"] and abs(b["lanes"][0]["row"] - 120) <= 3 or abs(b["lanes"][0]["row"] - 200) <= 3
    s.detect_bands("blot", "x", position=200, window=12)        # a row given: the warning goes
    assert "wb.band_row_assumed" not in {f.code for f in s.findings}


def test_rotate_crop_and_deskew_before_lanes_replay(tmp_path):
    d = tmp_path / "wb"
    d.mkdir()
    img, centers = _textured_blot(1, amp=0.3, rows=(110, 190), texture=0.003)
    tifffile.imwrite(d / "side.tif", np.ascontiguousarray(np.rot90(img, k=1)))   # scanned sideways (90 deg ccw)
    tilted, _ = _textured_blot(1, amp=0.3, rows=(110, 190), texture=0.003, tilt_deg=3.0)
    tifffile.imwrite(d / "tilt.tif", tilted)
    ws = T.Workspace(d, tmp_path / "out")
    txt, err = T.execute(ws, "wb_load", {"transform": {
        "side": {"rotate": 90, "crop": [100, 0, 400, 300]},
        "tilt": {"deskew": "auto"}}})
    assert not err, txt
    res = json.loads(txt)
    s = ws.assays["westernblot"]
    side, tilt = s.blots["side"], s.blots["tilt"]
    assert side.shape == (300, 300) and np.array_equal(side.raw, img[:, 100:400].astype(float))
    t = next(x for x in res["transformed"] if x["blot"] == "tilt")
    assert abs(t["deskew_deg"] - 3.0) <= 0.3
    assert "wb.transformed" in {f.code for f in s.findings}
    s.detect_lanes("side")
    assert [round(ln["center"]) for ln in side.lanes] == pytest.approx([c - 100 for c in centers], abs=3)
    s.detect_lanes("tilt", n_lanes=4)
    b = s.detect_bands("tilt", "x", position=110, window=15)
    rows = [ln["row"] for ln in b["lanes"]]
    assert max(rows) - min(rows) <= 2                   # level after the deskew (a 3 deg tilt moves them ~6 px)
    # the steps are recorded and replay to the same pixels
    ops = [o for o in s.ops if o["op"] == "transform"]
    assert {o["blot"] for o in ops} == {"side", "tilt"}
    s2 = wbm.replay({"ops": s.ops}, d, ArtifactStore(tmp_path / "replay"))
    assert np.array_equal(s2.blots["side"].raw, side.raw) and np.allclose(s2.blots["tilt"].raw, tilt.raw)
    assert "rotated 90 degrees clockwise" in wbm.methods_text({"ops": s.ops})
    # a bad angle is refused with what to do instead
    with pytest.raises(wbm.WbError, match="0, 90, 180 or 270"):
        s.transform("side", rotate=45)


def test_deskew_keeps_clipped_pixels_clipped(tmp_path):
    d = tmp_path / "wb"
    d.mkdir()
    img, _ = _textured_blot(3, amp=0.3, rows=(120,), texture=0.002, tilt_deg=2.0)
    img = img.copy()
    img[116:125, 186:215] = 65535                     # one band clipped at the ceiling
    tifffile.imwrite(d / "b.tif", img)
    s = WesternBlotSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load([d / "b.tif"])
    n0 = int(np.sum(s.blots["b"].signal >= 65535))
    s.transform("b", deskew=-2.0)
    n1 = int(np.sum(s.blots["b"].signal >= 65535))
    assert n1 >= 0.8 * n0                              # bilinear alone would leave the clipped edge pixels below it


def test_lane_count_given_with_a_bright_blob_beside_the_lanes():
    """n given, lanes in a third of the scan (pitch under width / 3n, which the comb search never tried) and a bright
    wide blob (a prestained marker smear) beside them: the comb runs through the lanes, not stretched to graze the
    blob, and the blob is reported as a clear peak off the grid."""
    img, centers = _textured_blot(1, amp=0.25, texture=0.002)
    sig = img.astype(float)
    yy, xs = np.arange(sig.shape[0])[:, None], np.arange(sig.shape[1])
    sig += 65535 * 0.6 * np.exp(-0.5 * ((yy - 120) / 12.0) ** 2) * _lane_shape(xs, 92, half_width=18)[None, :]
    g = find_lane_grid(sig, 4, rows=(100, 140), band_rows=True)
    assert [ln["center"] for ln in g["lanes"]] == pytest.approx(centers, abs=3)
    assert g["off_grid"] >= 1
