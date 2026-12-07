"""Marker-first positive cells, glass reference, pale-tissue mask and pooled group densities (2026-11-27, SEA-AD NeuN).

The synthetic tiles imitate the SEA-AD NeuN slides: DAB fills the soma of every neuron (with a paler nucleus), the
neuropil carries granular DAB, glial nuclei are hematoxylin only, the hematoxylin counterstain is faint, and most
tiles lie wholly inside tissue (no glass). Weak and strong versions differ only in stain intensity.
"""

import json
import re

import numpy as np
import pandas as pd
import pytest
import tifffile
from scipy import ndimage as ndi

import benchanalyst.tools_ihc  # noqa: F401  (registers the ihc_ tools)
import benchanalyst.tools_study  # noqa: F401
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import ihc_marker as mk
from benchanalyst.assays.ihc import IhcError, IhcSession, find_images, replay
from benchanalyst.outputs_check import suggest_columns
from benchanalyst.tools import TOOLS, Workspace

PS = 0.5
H_VEC = np.array([0.65, 0.70, 0.29]) / np.linalg.norm([0.65, 0.70, 0.29])
D_VEC = np.array([0.27, 0.57, 0.78]) / np.linalg.norm([0.27, 0.57, 0.78])


def _smooth(rng, shape, s):
    z = ndi.gaussian_filter(rng.standard_normal(shape), s)
    return z / (z.std() + 1e-12)


def soma_tile(rng, n_neurons, strength=1.0, size=512, glass_frac=0.0, n_glia=60, granules=400):
    """RGB tile (uint8), the number of neuron somata whose centre lies in the tile's tissue, and the tissue fraction.
    Somata are centred anywhere within 20 px of the tile too, as in a tile cut from a slide."""
    shape = (size, size)
    yy, xx = np.mgrid[0:size, 0:size]
    H = 0.03 * (1 + 0.3 * _smooth(rng, shape, 3))
    D = strength * 0.06 * (1 + 0.5 * _smooth(rng, shape, 1.0)).clip(0.2)
    for _ in range(granules):                                   # DAB granules in the neuropil
        cy, cx = rng.integers(0, size, 2)
        r = rng.uniform(0.8, 1.8)
        D += strength * rng.uniform(0.15, 0.35) * (np.hypot(yy - cy, xx - cx) < r)
    centres = []
    while len(centres) < n_neurons:
        cy, cx = rng.uniform(-20, size + 20, 2)
        if all(np.hypot(cy - a, cx - b) > 30 for a, b in centres):
            centres.append((cy, cx))
    for cy, cx in centres:                                      # DAB-filled somata with a paler nucleus
        a, b = rng.uniform(13, 18), rng.uniform(9, 13)
        th = rng.uniform(0, np.pi)
        u = ((xx - cx) * np.cos(th) + (yy - cy) * np.sin(th)) / a
        v = (-(xx - cx) * np.sin(th) + (yy - cy) * np.cos(th)) / b
        rho = np.hypot(u, v)
        prof = np.clip((1 - rho) / 0.25, 0, 1)
        D = np.maximum(D, strength * rng.uniform(0.55, 0.9) * prof)
        nuc = np.hypot(yy - cy, xx - cx) < 6
        D[nuc] *= 0.75
        H[nuc] = np.maximum(H[nuc], 0.12)
    for _ in range(n_glia):                                     # glial nuclei: hematoxylin only
        cy, cx = rng.uniform(0, size, 2)
        H = np.maximum(H, rng.uniform(0.4, 0.7) * np.clip((6 - np.hypot(yy - cy, xx - cx)) / 1.5, 0, 1))
    tissue = np.ones(shape, bool)
    if glass_frac:
        tissue = xx >= glass_frac * size
        H, D = np.where(tissue, H, 0), np.where(tissue, D, 0)
    od = H[..., None] * H_VEC + D[..., None] * D_VEC
    rgb = 243 * 10 ** (-od) + rng.normal(0, 1.5, od.shape)
    inside = sum(1 for cy, cx in centres if 0 <= cy < size and 0 <= cx < size and tissue[int(cy), int(cx)])
    return np.clip(np.round(rgb), 0, 255).astype(np.uint8), inside, float(tissue.mean())


def write_set(d, rng, strength, n_per=(16, 24, 32), glass_first=True):
    d.mkdir(parents=True, exist_ok=True)
    truth = {}
    for i, n in enumerate(n_per):
        img, inside, tf = soma_tile(rng, n, strength, glass_frac=0.3 if (glass_first and i == 0) else 0.0)
        name = f"S{i + 1}_t1"
        tifffile.imwrite(d / f"{name}.tif", img, photometric="rgb", resolution=(1e4 / PS, 1e4 / PS),
                         resolutionunit="CENTIMETER")
        truth[name] = {"neurons": inside, "tissue_fraction": tf,
                       "density": inside / (img.shape[0] * img.shape[1] * tf * PS ** 2 / 1e6)}
    return truth


@pytest.fixture(scope="module")
def sets(tmp_path_factory):
    root = tmp_path_factory.mktemp("soma")
    return {s: (root / s, write_set(root / s, np.random.default_rng(7), st)) for s, st in
            (("strong", 1.0), ("weak", 0.45))}


def _session(d, tmp):
    s = IhcSession(ArtifactStore(tmp))
    s.figures = False
    s.load(find_images(d))
    return s


def test_auto_detects_stained_cells_and_counts_them(sets, tmp_path):
    d, truth = sets["strong"]
    s = _session(d, tmp_path / "r")
    s.qc()
    s.segment(channel="hematoxylin")
    res = s.positive_cells(marker_channel="DAB", threshold="auto_batch", name="neun_pos")
    assert res["objects"] == "marker", res.get("objects_why")
    assert "one segmented nucleus" in res["objects_why"]
    rec = res["recommended_threshold"]
    assert rec["value"] == pytest.approx(res["images"][0]["threshold"], abs=1e-3)
    assert rec["n_candidates"] >= 0.8 * sum(t["neurons"] for t in truth.values())
    for r in res["images"]:
        t = truth[r["image"]]
        assert abs(r["density_per_mm2"] / t["density"] - 1) < 0.25, (r, t)
        assert s.store.get(f"ihc/{r['image']}/neun_pos/density_per_mm2").value == pytest.approx(r["density_per_mm2"],
                                                                                                 rel=1e-3)
    tot = sum(t["neurons"] for t in truth.values())
    assert abs(sum(r["positive"] for r in res["images"]) / tot - 1) < 0.2
    # the per-nucleus call on the same images is far off (that is why auto switched)
    nuc = s.positive_cells(marker_channel="DAB", threshold="auto_batch", objects="nuclei", name="per_nucleus")
    assert nuc["objects"] == "nuclei"
    obj = pd.read_csv(s.store.run_dir / s.store.get("ihc/S2_t1/neun_pos/objects").path)
    assert {"dab_max", "dab_mean", "local_level", "edge_counting", "positive", "counted"} <= set(obj.columns)


def test_weak_and_strong_slides_read_alike(sets, tmp_path):
    dens = {}
    for k in ("strong", "weak"):
        d, truth = sets[k]
        s = _session(d, tmp_path / k)
        res = s.positive_cells(marker_channel="DAB")            # no segmentation: marker mode, batch threshold
        assert res["objects"] == "marker" and "no nuclei" in res["objects_why"]
        assert all(r["pct_positive"] is None for r in res["images"])
        dens[k] = res["batch"]["density_per_mm2_pooled"]
        tot = sum(t["neurons"] / (t["density"] or 1) for t in truth.values())
        want = sum(t["neurons"] for t in truth.values()) / tot
        assert abs(dens[k] / want - 1) < 0.25, (k, dens[k], want)
        weak = [f for f in s.findings if f.code == "ihc.marker_weak_stain"]
        assert bool(weak) == (k == "weak"), (k, res["recommended_threshold"])
    assert abs(dens["weak"] / dens["strong"] - 1) < 0.2


def test_explicit_threshold_and_counting_frame(sets, tmp_path):
    d, _ = sets["strong"]
    s = _session(d, tmp_path / "r")
    lo = s.positive_cells(marker_channel="DAB", objects="marker", threshold="0.05", name="lo")
    hi = s.positive_cells(marker_channel="DAB", objects="marker", threshold="5", name="hi")
    assert sum(r["positive"] for r in hi["images"]) == 0
    assert lo["threshold_how"].startswith("given")
    assert s.pos["lo"]["images"]["S1_t1"]["threshold_how"].startswith("given")
    # 0.05 is below every candidate, but the contrast rule (peak >= 4x the tissue level) still applies
    assert sum(r["positive"] for r in lo["images"]) <= sum(r["candidates"] for r in lo["images"])
    for r in lo["images"]:
        assert r["positive"] <= r["positive_incl_edge"]
    # counting frame: a cell cut by the bottom or right edge is left out, one cut by the top or left edge is counted
    yy, xx = np.mgrid[0:200, 0:200]
    plane = np.full((200, 200), 0.05, np.float32)
    for cy, cx in ((195, 60), (60, 197), (4, 120), (120, 3), (100, 100)):
        plane[np.hypot(yy - cy, xx - cx) < 10] = 0.8
    lab, tab = mk.detect(plane, np.ones((200, 200), bool), 0.5)
    assert len(tab) == 5
    left_out = {(round(r.y / 50), round(r.x / 50)) for r in tab.itertuples() if r.edge_counting}
    assert left_out == {(4, 1), (1, 4)}, tab[["y", "x", "edge_counting"]]
    assert tab["edge"].sum() == 4
    lab0, tab0 = mk.detect(np.zeros((20, 20), np.float32), np.ones((20, 20), bool), 0.5)
    assert len(tab0) == 0 and lab0.max() == 0
    with pytest.raises(IhcError, match="objects is one of"):
        s.positive_cells(objects="blobs")


def test_fluorescence_and_ring_stay_per_nucleus(sets, tmp_path):
    d, _ = sets["strong"]
    s = _session(d, tmp_path / "r")
    s.segment(channel="hematoxylin")
    r = s.positive_cells(marker_channel="DAB", ring_px=3, name="ring")
    assert r["objects"] == "nuclei" and "ring" in r["objects_why"]
    r2 = s.positive_cells(marker_channel="DAB", measure="max", name="mx")
    assert r2["objects"] == "nuclei"


def test_auto_keeps_nuclei_for_a_nuclear_stain_and_switches_on_marker_segmentation(sets, tmp_path):
    from benchanalyst.synth_ihc import make_images
    d = tmp_path / "nuclear"
    make_images(d, seed=11, n_images=2)
    s = _session(d, tmp_path / "r")
    s.segment(nucleus_diameter_um=7.5)
    r = s.positive_cells(marker_channel="DAB")
    assert r["objects"] == "nuclei" and r["stained_cells_vs_nuclei"]["pct_with_1_nucleus"] >= 70
    d2, _ = sets["strong"]
    s2 = _session(d2, tmp_path / "r2")
    s2.segment(channel="od")
    r2 = s2.positive_cells(marker_channel="DAB")
    assert r2["objects"] == "marker" and "circular" in r2["objects_why"]


def test_marker_recipe_replays_and_methods_text(sets, tmp_path):
    from benchanalyst import methods
    d, _ = sets["strong"]
    s = _session(d, tmp_path / "r")
    s.segment(channel="hematoxylin")
    res = s.positive_cells(marker_channel="DAB", threshold="auto_batch", name="neun_pos")
    op = [o for o in s.ops if o["op"] == "positive_cells"][-1]
    assert op["objects"] == "marker"
    s2 = replay(s.recipe(), find_images(d), ArtifactStore(tmp_path / "replay"))
    for r in res["images"]:
        assert s2.pos["neun_pos"]["images"][r["image"]]["positive"] == r["positive"]
    text = methods.ihc_text(s.recipe(), [], {})
    assert "detected directly in the DAB image" in text and "counting frame" in text


def test_glass_reference_and_pale_tissue(tmp_path):
    rng = np.random.default_rng(3)
    d = tmp_path / "pale"
    d.mkdir()
    # glass tile (left 40% glass at 243, the rest pale tinted tissue ~0.02 OD), and a tile wholly inside darker tissue
    a, _, _ = soma_tile(rng, 3, 0.35, glass_frac=0.4, granules=50)
    b, _, _ = soma_tile(rng, 3, 1.6, granules=900)
    # vignetting: a glass-only tile dimmed by 4% towards one corner must stay glass
    yy, xx = np.mgrid[0:512, 0:512] / 512
    c = np.clip(243 * (1 - 0.04 * (xx + yy) / 2)[..., None] + rng.normal(0, 4, (512, 512, 3)), 0, 255).astype(np.uint8)
    for name, img in (("A_t1", a), ("B_t1", b), ("C_t1", c)):
        tifffile.imwrite(d / f"{name}.tif", img, photometric="rgb", resolution=(1e4 / PS, 1e4 / PS),
                         resolutionunit="CENTIMETER")
    s = _session(d, tmp_path / "r")
    q = {r["image"]: r for r in s.qc()["images"]}
    assert "glass in the image" in q["A_t1"]["background_source"]
    assert abs(q["A_t1"]["background_rgb"][0] - 243) <= 2           # unbiased by camera noise
    assert q["B_t1"]["background_source"].startswith("glass of the batch")
    assert q["B_t1"]["background_rgb"] == q["A_t1"]["background_rgb"] or \
        abs(q["B_t1"]["background_rgb"][0] - 243) <= 2
    assert 0.5 < q["A_t1"]["tissue_fraction"] < 0.7                   # the pale tissue counts, the glass does not
    assert q["B_t1"]["tissue_fraction"] > 0.98
    assert q["C_t1"]["tissue_fraction"] < 0.05
    assert "ihc.mostly_background" in {f.code for f in s.findings if f.samples == ["C_t1"]}
    r = s.positive_cells(images=["C_t1"], objects="marker", name="glass")["images"][0]
    assert r["candidates"] == 0 and r["positive"] == 0


def test_pale_batch_is_not_out_of_focus(sets, tmp_path):
    """The absolute sharpness floor applies only where the batch cannot judge (a pale slide is soft everywhere)."""
    d, _ = sets["weak"]
    s = _session(d, tmp_path / "r")
    sharp = {"S1_t1": 1.6, "S2_t1": 2.2, "S3_t1": 2.3}
    s._qc_one = lambda img: {"image": img.name, "sharpness": sharp[img.name]}
    s.qc()
    assert not [f for f in s.findings if f.code == "ihc.out_of_focus"]
    sharp["S1_t1"] = 0.5                                          # far below the batch: out of focus
    s.qc()
    assert [f.samples for f in s.findings if f.code == "ihc.out_of_focus"] == [["S1_t1"]]
    s2 = _session(d, tmp_path / "r2")
    s2._qc_one = lambda img: {"image": img.name, "sharpness": 1.5}
    s2.qc(images=["S1_t1"])                                       # no batch to compare with: the floor applies
    assert [f.samples for f in s2.findings if f.code == "ihc.out_of_focus"] == [["S1_t1"]]


def test_summarize_pools_groups_and_write_table(sets, tmp_path):
    d, truth = sets["strong"]
    ws = Workspace(d, tmp_path / "out")
    ws.sheet_text = "Write summary.csv with columns region,neun_pos_per_mm2 (pooling each region's tiles)."
    TOOLS["ihc_load"]["fn"](ws)
    ws.assays["ihc"].figures = False
    TOOLS["ihc_segment"]["fn"](ws, channel="hematoxylin")
    TOOLS["ihc_positive_cells"]["fn"](ws, threshold="auto_batch", name="neun_pos")
    TOOLS["record_conditions"]["fn"](ws, {n: {"region": "A" if n != "S3_t1" else "B"}
                                          for n in ws.assays["ihc"].images})
    res = TOOLS["ihc_summarize"]["fn"](ws, group_by="region")
    assert "density_per_mm2_pooled" in res["groups_note"]
    g = {r["region"]: r for r in res["groups"]}
    s = ws.assays["ihc"]
    imgs = s.image_table()
    a = imgs[imgs.image.isin(["S1_t1", "S2_t1"])]
    want = a["neun_pos_count"].sum() / a["tissue_area_mm2"].sum()
    assert g["A"]["neun_pos_density_per_mm2_pooled"] == pytest.approx(want, rel=1e-6)
    # S1 is 30% glass: the pooled value weighs it by its tissue, the mean of the two images does not
    assert g["A"]["neun_pos_density_per_mm2"] != pytest.approx(want, rel=1e-3)
    assert s.store.get("ihc/group/region/A/neun_pos/density_per_mm2_pooled").value == pytest.approx(want)
    out = TOOLS["ihc_write_table"]["fn"](ws, "summary.csv", what="groups",
                                         columns={"region": "region", "neun_pos_per_mm2": "neun_pos_density_per_mm2_pooled"})
    assert out["rows"] == 2
    TOOLS["ihc_write_table"]["fn"](ws, "wide.csv", what="groups")
    p = ws.out_dir / "wide.csv"
    assert suggest_columns(p, ["neun_pos_per_mm2"], prefer_pooled=True) == {
        "neun_pos_per_mm2": "neun_pos_density_per_mm2_pooled"}
    assert suggest_columns(p, ["neun_pos_per_mm2"]) == {"neun_pos_per_mm2": "neun_pos_density_per_mm2"}


def test_tool_schema_and_text_steer_the_model():
    sch = TOOLS["ihc_positive_cells"]["schema"]["function"]
    props = sch["parameters"]["properties"]
    assert props["objects"]["enum"] == ["auto", "nuclei", "marker"]
    assert "min_area_um2" in props and "NeuN" in sch["description"]
    from benchanalyst.agent import SYSTEM_PROMPT
    assert "density_per_mm2_pooled" in SYSTEM_PROMPT
    assert re.search(r"objects 'auto'", SYSTEM_PROMPT)
    assert json.dumps(props)
