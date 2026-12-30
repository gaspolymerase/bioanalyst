"""Round 5, group M (eval/RECENT-PAPERS-EVAL.md, round-4 next plan 4-5): gel lane finding leaves the tray or cassette
border at the image side out of the lane search; DAB plaque counting takes its background reference per slide (or
image) and has a lower size floor. Every image is synthetic and built here or by benchanalyst.synth_gel."""

import json

import numpy as np
import pytest
import tifffile
from scipy import ndimage as ndi

import benchanalyst.tools_gel  # noqa: F401  (registers the gel_ tools)
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import ihc as ihc_mod
from benchanalyst.assays import ihc_objects as io
from benchanalyst.assays.gel import GelSession, find_edge_borders, replay
from benchanalyst.assays.ihc import IhcSession
from benchanalyst.synth_gel import make_gel


def _gel(tmp_path, name="g", **kw):
    d = tmp_path / name
    t = make_gel(d, **kw)
    s = GelSession(ArtifactStore(tmp_path / f"run_{name}"))
    s.figures = False
    s.load([d / t["file"]])
    return s, next(iter(s.gels)), t


def _on_truth(res, truth, pitch=34.0):
    c = [(ln["x0"] + ln["x1"]) / 2 for ln in res["lanes"]]
    return len(c) == len(truth["centers"]) and all(abs(a - b) < 0.25 * pitch for a, b in zip(c, truth["centers"]))


# ------------------------------------------------------------------ gel: tray / cassette borders
@pytest.mark.parametrize("kw", [dict(border="left"), dict(border="right"), dict(border="both"),
                                dict(border="left", border_kind="dark"), dict(border="left", border_level=0.1),
                                dict(border="right", inverted=True, bit8=True), dict(border="left", border_gap=3)])
def test_borders_are_found_at_the_image_side(tmp_path, kw):
    s, g, t = _gel(tmp_path, seed=2, **kw)
    found = find_edge_borders(s.gels[g].signal)
    assert sorted(b["side"] for b in found) == sorted(b["side"] for b in t["borders"])
    for b in found:
        tb = next(x for x in t["borders"] if x["side"] == b["side"])
        assert b["kind"] == tb["kind"]
        assert abs(b["x0"] - (0 if b["side"] == "left" else tb["x0"])) <= 2
        assert abs(b["x1"] - (tb["x1"] if b["side"] == "left" else t["width"])) <= 3


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_no_border_on_a_gel_without_one(tmp_path, seed):
    for kw in (dict(), dict(inverted=True), dict(n_samples=4), dict(kind="digest", n_samples=6)):
        s, g, _ = _gel(tmp_path, name=f"g{len(kw)}{kw.get('n_samples', 0)}", seed=seed, **kw)
        assert find_edge_borders(s.gels[g].signal) == []


def test_ladder_lane_at_the_image_edge_is_not_a_border(tmp_path):
    # a gel cropped tight: the ladder lane touches the left side (bright, but with bands and a dark floor)
    s, g, t = _gel(tmp_path, seed=4)
    sig = s.gels[g].signal
    x0 = int(t["centers"][0] - 0.4 * 34)
    tight = tmp_path / "tight.tif"
    tifffile.imwrite(tight, np.round(sig[:, x0:] / sig.max() * 65535).astype(np.uint16))
    s2 = GelSession(ArtifactStore(tmp_path / "run_tight"))
    s2.figures = False
    s2.load([tight])
    assert find_edge_borders(s2.gels["tight"].signal) == []


def test_a_background_gradient_is_not_a_border(tmp_path):
    s, g, t = _gel(tmp_path, seed=5)
    sig = s.gels[g].signal.astype(float)
    w = sig.shape[1]
    ramp = np.clip(1 - np.arange(w) / (0.15 * w), 0, None)[None, :] * 0.5 * sig.max()   # a soft glow at the left
    p = tmp_path / "glow.tif"
    tifffile.imwrite(p, np.round((sig + ramp) / (sig + ramp).max() * 65535).astype(np.uint16))
    s2 = GelSession(ArtifactStore(tmp_path / "run_glow"))
    s2.figures = False
    s2.load([p])
    assert [b for b in find_edge_borders(s2.gels["glow"].signal) if b["kind"] == "bright"] == []


@pytest.mark.parametrize("seed", [0, 3])
def test_lanes_found_beside_a_bright_border(tmp_path, seed):
    # the round-4 gel: a bright tray edge at the left was taken for the first lane, so the agent wrote a custom step
    s, g, t = _gel(tmp_path, seed=seed, border="left", n_samples=4)
    labels = [ln["label"] for ln in t["lanes"]]
    kept = s.detect_lanes(g, n_lanes=len(labels), lane_labels=labels, borders="keep")
    assert not _on_truth(kept, t)                                   # the border pulls the grid
    res = s.detect_lanes(g, n_lanes=len(labels), lane_labels=labels)
    assert _on_truth(res, t)
    assert res["borders_left_out"] == [{"side": "left", "kind": "bright", "x0": 0, "x1": res["borders_left_out"][0]["x1"]}]
    f = next(f for f in s.findings if f.code == "gel.lanes_border_excluded")
    assert f.severity == "info" and "tray or cassette edge" in f.message and "borders='keep'" in f.message
    free = s.detect_lanes(g)                                         # no lane count: the border is not a lane either
    assert len(free["lanes"]) == len(t["lanes"]) and _on_truth(free, t)
    assert not any(f.code == "gel.lane_count_mismatch" for f in s.findings)


def test_given_boundaries_on_the_border_are_flagged(tmp_path):
    s, g, t = _gel(tmp_path, seed=1, border="left", n_samples=2, two_ladders=False)
    b = t["borders"][0]
    bounds = [[int(b["x0"]) + 1, int(b["x1"]) - 1]] + [[int(c - 12), int(c + 12)] for c in t["centers"]]
    s.detect_lanes(g, lane_boundaries=bounds)
    f = next(f for f in s.findings if f.code == "gel.lane_on_border")
    assert f.severity == "warn" and f.evidence["lanes"] == [1]
    s.detect_lanes(g, lane_boundaries=bounds[1:])
    assert not any(f.code == "gel.lane_on_border" for f in s.findings)


def test_border_tool_parameter_and_replay(tmp_path):
    d = tmp_path / "data"
    t = make_gel(d, seed=3, border="right", n_samples=4)
    ws = T.Workspace(d, tmp_path / "out")
    labels = [ln["label"] for ln in t["lanes"]]
    for nm, args in (("gel_load", {}), ("gel_detect_lanes", {"gel": "gel1", "n_lanes": len(labels),
                                                             "lane_labels": labels})):
        txt, err = T.execute(ws, nm, args)
        assert not err, txt
    res = json.loads(txt)
    assert res["borders_left_out"][0]["side"] == "right" and _on_truth(res, t)
    txt, err = T.execute(ws, "gel_detect_lanes", {"gel": "gel1", "n_lanes": len(labels), "borders": "keep"})
    assert not err and "borders_left_out" not in json.loads(txt)
    txt, err = T.execute(ws, "gel_detect_lanes", {"gel": "gel1", "borders": "drop"})
    assert err and "borders" in txt
    T.execute(ws, "gel_detect_lanes", {"gel": "gel1", "n_lanes": len(labels), "lane_labels": labels})
    sess = ws.assays["gel"]
    again = replay(sess.recipe(), [d / t["file"]], ArtifactStore(tmp_path / "replay"))
    assert [ln["x0"] for ln in again.gels["gel1"].lanes] == [ln["x0"] for ln in sess.gels["gel1"].lanes]
    op = [o for o in sess.recipe()["ops"] if o["op"] == "detect_lanes"][-1]
    assert "borders" not in op                                       # the default is not recorded


# ------------------------------------------------------------------ IHC: DAB plaques, background per slide
HED = np.array([[0.65, 0.70, 0.29], [0.07, 0.99, 0.11], [0.27, 0.57, 0.78]])
HED = HED / np.linalg.norm(HED, axis=1, keepdims=True)


def _discs(shape, rng, n, r_lo, r_hi, margin=12):
    """n discs that do not touch (at least 6 px apart), right of a 50 px glass strip."""
    yy, xx = np.mgrid[:shape[0], :shape[1]]
    out = np.zeros(shape)
    placed = []
    while len(placed) < n:
        r = rng.uniform(r_lo, r_hi)
        cy, cx = rng.uniform(margin + r, shape[0] - margin - r), rng.uniform(50 + r, shape[1] - margin - r)
        if any(np.hypot(cy - y, cx - x) < r + q + 6 for y, x, q in placed):
            continue
        placed.append((cy, cx, r))
        out = np.maximum(out, np.clip(r + 0.5 - np.hypot(yy - cy, xx - cx), 0, 1))
    return out


def _tile(path, rng, n_plaques, dab_bg, plaque_od=0.35, r=(16, 22), size=300):
    """Brightfield tile at 0.5 um/px: hematoxylin tissue, a DAB background of `dab_bg` OD (stain batch / section
    thickness: the same for every tile of a slide) and `n_plaques` DAB plaques of radius r px (default 16-22 px:
    16-22 um across, 200-380 um^2), `plaque_od` above the background."""
    sh = (size, size)
    h = 0.10 + 0.4 * _discs(sh, rng, 25, 4, 6)
    d = dab_bg + ndi.gaussian_filter(rng.normal(0, 0.02, sh), 2)
    if n_plaques:
        d = d + plaque_od * ndi.gaussian_filter(_discs(sh, rng, n_plaques, *r, margin=20), 1.5)
    od = h[..., None] * HED[0] + np.clip(d, 0, None)[..., None] * HED[2]
    rgb = 240 * 10 ** (-od) + rng.normal(0, 1.5, od.shape)
    rgb[:, :40] = 242 + rng.normal(0, 1.0, (size, 40, 3))         # a glass strip: the white reference
    tifffile.imwrite(path, np.clip(np.round(rgb), 1, 255).astype(np.uint8), photometric="rgb")


@pytest.fixture(scope="module")
def two_slides(tmp_path_factory):
    """Slide A: pale DAB background, plaques; slide B: a darker DAB background, no plaques (a plaque-free donor whose
    sections took up more chromogen). One batch threshold sits between them; per slide each gets its own."""
    d = tmp_path_factory.mktemp("slides")
    rng = np.random.default_rng(11)
    for k in range(3):
        _tile(d / f"S01_L1_t{k + 1}.tif", rng, 5, 0.03)
    for k in range(3):
        _tile(d / f"S02_L1_t{k + 1}.tif", rng, 0, 0.30)
    return d


def _slides_session(d, tmp):
    s = IhcSession(ArtifactStore(tmp))
    s.figures = False
    s.load(sorted(d.glob("*.tif")), modality="brightfield", pixel_size_um=0.5)
    return s


def _counts(res):
    return {r["image"]: r["count"] for r in res["images"]}


def test_background_by_slide_regex_image_and_batch(two_slides, tmp_path):
    s = _slides_session(two_slides, tmp_path / "run")
    batch = _counts(s.count_objects("dab", object_type="plaque", background_by="batch", name="b"))
    slide = _counts(s.count_objects("dab", object_type="plaque", background_by=r"^(S\d+)_", name="s"))
    image = _counts(s.count_objects("dab", object_type="plaque", background_by="image", name="i"))
    # one reference for the batch: slide B's darker background is above it, so it is counted as stain
    assert sum(v for k, v in batch.items() if k.startswith("S02")) > 0
    for c in (slide, image):
        assert all(v == 0 for k, v in c.items() if k.startswith("S02"))
        assert all(v == 5 for k, v in c.items() if k.startswith("S01"))
    r = s.objects["s"]["images"]["S02_L1_t1"]
    assert "slide S02" in r["threshold_how"]
    op = [o for o in s.ops if o["op"] == "count_objects"][-2]
    assert op["background_by"] == r"^(S\d+)_"


def test_background_by_errors(two_slides, tmp_path):
    s = _slides_session(two_slides, tmp_path / "run")
    with pytest.raises(ihc_mod.IhcError, match="matches no slide"):
        s.count_objects("dab", object_type="plaque", background_by=r"^donor\d+")
    with pytest.raises(ihc_mod.IhcError, match="not a valid regex"):
        s.count_objects("dab", object_type="plaque", background_by="(unclosed")


def test_plaque_preset_defaults_and_small_plaques(tmp_path):
    # plaques of 9-13 um across (64-133 um^2): under the old 15 um floor, counted with the new one
    d = tmp_path / "small"
    d.mkdir()
    rng = np.random.default_rng(5)
    for k in range(2):
        _tile(d / f"S01_L1_t{k + 1}.tif", rng, 6, 0.03, plaque_od=0.4, r=(9, 13))
    s = _slides_session(d, tmp_path / "run")
    res = s.count_objects("dab", object_type="plaque")
    assert res["preset_defaults"]["min_size_um2"] == round(float(np.pi * (io.PLAQUE_MIN_DIAMETER_UM / 2) ** 2), 1)
    assert io.PLAQUE_MIN_DIAMETER_UM < 15
    assert all(v == 6 for v in _counts(res).values())
    old = _counts(s.count_objects("dab", object_type="plaque", min_size_um2=176.7, name="old"))
    assert sum(old.values()) < 12
    assert res["background_by"]["by"] == io.PLAQUE_BACKGROUND_BY


def test_count_objects_tool_takes_background_by(two_slides, tmp_path):
    import benchanalyst.tools_ihc  # noqa: F401
    ws = T.Workspace(two_slides, tmp_path / "out")
    txt, err = T.execute(ws, "ihc_load", {"modality": "brightfield", "pixel_size_um": 0.5})
    assert not err, txt
    txt, err = T.execute(ws, "ihc_count_objects", {"channel": "dab", "object_type": "plaque",
                                                   "background_by": "image"})
    assert not err, txt
    assert json.loads(txt)["background_by"] == {"by": "image", "groups": 6}


def test_three_lane_gel_beside_a_cassette_strip(tmp_path):
    # the round-4 layout (described, not the task image): a bright cassette strip at the left, 3 lanes (ladder and two
    # PCR products) and an empty gel to the right. With the sheet's 3 lanes, the grid used to start on the strip.
    from test_recent_gel_wb import _short_gel
    raw = tmp_path / "raw.tif"
    _short_gel(raw, "thermo_generuler_100bp_plus", 120)
    img = tifffile.imread(raw).astype(float)
    h = img.shape[0]
    rng = np.random.default_rng(4)
    bg = float(np.median(img))
    strip = 6.0 * bg * (1 + 0.1 * np.linspace(-1, 1, h))[:, None] + rng.normal(0, 200, (h, 26))
    left = np.hstack([np.full((h, 3), 0.5 * bg), strip, bg + rng.normal(0, 200, (h, 10))])
    right = bg + rng.normal(0, 200, (h, 60))
    p = tmp_path / "gel.tif"
    tifffile.imwrite(p, np.clip(np.hstack([left, img, right]), 0, 65535).astype(np.uint16))
    s = GelSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load([p])
    want = [39 + 5 + 34 * k + 17 for k in range(3)]
    res = s.detect_lanes("gel", n_lanes=3, lane_labels=["ladder", "WT", "mut"])
    got = [(ln["x0"] + ln["x1"]) / 2 for ln in res["lanes"]]
    assert all(abs(a - b) < 6 for a, b in zip(got, want)), (got, want)
    assert res["borders_left_out"][0]["side"] == "left" and 26 <= res["borders_left_out"][0]["x1"] <= 33
    kept = s.detect_lanes("gel", n_lanes=3, lane_labels=["ladder", "WT", "mut"], borders="keep")
    assert abs((kept["lanes"][0]["x0"] + kept["lanes"][0]["x1"]) / 2 - want[0]) > 10     # the strip was lane 1
