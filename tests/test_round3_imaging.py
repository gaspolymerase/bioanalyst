"""Round-3 image-module fixes from the recent-papers evaluation (eval/RECENT-PAPERS-EVAL.md, next plan items 6 and 8):
pooling tiles per sample in ihc_summarize (sample_pattern / sample_map: all objects over all tissue, not a mean of tile
densities) and the DAB plaque preset (touching deposits resolved by its watershed; dark vs pale plaques under its two
threshold rules). Small synthetic brightfield tiles built here, with known counts."""

import json

import numpy as np
import pandas as pd
import pytest
import tifffile
from scipy import ndimage as ndi

from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import ihc as ihc_mod
from benchanalyst.assays.ihc import IhcSession

HED = np.array([[0.65, 0.70, 0.29], [0.07, 0.99, 0.11], [0.27, 0.57, 0.78]])
HED = HED / np.linalg.norm(HED, axis=1, keepdims=True)


def _disc(sh, cy, cx, r):
    yy, xx = np.mgrid[:sh[0], :sh[1]]
    return np.clip(r + 0.5 - np.hypot(yy - cy, xx - cx), 0, 1)


def _write_rgb(path, rng, h, d, glass=50):
    """Hematoxylin + DAB optical densities -> an 8-bit RGB brightfield tile (0.5 um/px) with a glass strip."""
    od = h[..., None] * HED[0] + np.clip(d, 0, None)[..., None] * HED[2]
    rgb = 240 * 10 ** (-od) + rng.normal(0, 1.5, od.shape)
    rgb[:, :glass] = 242 + rng.normal(0, 1.0, (od.shape[0], glass, 3))
    tifffile.imwrite(path, np.clip(np.round(rgb), 1, 255).astype(np.uint8), photometric="rgb")


def _tissue(sh, rng):
    h = 0.08 + sum(0.5 * _disc(sh, *rng.uniform(10, sh[0] - 10, 2), rng.uniform(4, 6)) for _ in range(30))
    d = 0.04 + ndi.gaussian_filter(rng.normal(0, 0.03, sh), 3)
    for _ in range(15):                              # 3 um DAB specks (intracellular APP-like): never plaques
        d = d + 0.35 * _disc(sh, *rng.uniform(10, sh[0] - 10, 2), rng.uniform(2.5, 3.5))
    return h, d


def _plaque_tile(path, rng, dark=0, pale=0, small=0, size=480):
    """dark: compact dark plaques (OD +0.7, 22-32 um); pale: diffuse pale plaques (OD +0.25, 22-32 um); small: small
    deposits of 11-13 um. One per cell of a 5 x 5 grid, so the true count is dark + pale + small."""
    sh = (size, size)
    h, d = _tissue(sh, rng)
    grid = [(55 + 92 * i, 100 + 92 * j) for i in range(5) for j in range(5)]
    rng.shuffle(grid)
    for k in range(dark + pale + small):
        cy, cx = grid[k]
        if k < dark:
            d = d + 0.7 * ndi.gaussian_filter(_disc(sh, cy, cx, rng.uniform(22, 32)), 2)
        elif k < dark + pale:
            d = d + 0.25 * ndi.gaussian_filter(_disc(sh, cy, cx, rng.uniform(22, 32)), 2)
        else:
            d = d + 0.6 * ndi.gaussian_filter(_disc(sh, cy, cx, rng.uniform(11, 13)), 1)
    _write_rgb(path, rng, h, d)


@pytest.fixture(scope="module")
def plaque_batch(tmp_path_factory):
    d = tmp_path_factory.mktemp("plaques3")
    rng = np.random.default_rng(5)
    for k in range(2):
        _plaque_tile(d / f"free_{k}.tif", rng)
        _plaque_tile(d / f"dense_{k}.tif", rng, dark=12, pale=12)
        _plaque_tile(d / f"sparse_{k}.tif", rng, small=2)
    return d


def _session(files, tmp):
    s = IhcSession(ArtifactStore(tmp))
    s.figures = False
    s.load(sorted(files), modality="brightfield", pixel_size_um=0.5)
    return s


def _counts(res):
    return {r["image"]: r["count"] for r in res["images"]}


# ------------------------------------------------------------------ P1.8: plaque preset on dense batches
def test_plaque_preset_auto_counts_dark_plaques_background_counts_pale_ones(plaque_batch, tmp_path):
    """The preset's 'auto' (the higher of a batch Otsu and the background threshold) splits dark compact plaques from
    pale diffuse ones in a plaque-dense batch and counts only the dark half; threshold='background' counts both. Both
    keep plaque-free tissue at zero. On SEA-AD 6e10 neither rule is right for every donor: the background threshold
    also picks up neurons with intracellular 6e10 (APP) staining (eval/RECENT-PAPERS-EVAL.md, P1.8)."""
    s = _session(plaque_batch.glob("*.tif"), tmp_path / "run")
    c = _counts(s.count_objects("dab", object_type="plaque", within="tissue"))
    assert c["dense_0"] == 12 and c["dense_1"] == 12          # dark plaques only
    assert c["free_0"] == 0 and c["free_1"] == 0
    c = _counts(s.count_objects("dab", object_type="plaque", threshold="background", within="tissue", name="bg"))
    assert c["dense_0"] == 24 and c["dense_1"] == 24          # dark and pale
    assert c["free_0"] == 0 and c["free_1"] == 0


def _chain_tile(path, rng, groups, size=640):
    """Rows of touching DAB plaques: each group is a chain of g discs 20-30 um across whose centres are 0.85 x the
    sum of their radii apart (always more than the preset's 10 um minimum diameter); singles are g = 1."""
    sh = (size, size)
    h, d = _tissue(sh, rng)
    pl = np.zeros(sh)
    cy, cx = 70, 110
    for g in groups:
        x, rp = cx, None
        for _ in range(g):
            r = rng.uniform(20, 30)
            if rp is not None:
                x += 0.85 * (r + rp)
            pl = np.maximum(pl, _disc(sh, cy, x, r))
            rp = r
        cy += 125
        if cy > size - 60:
            cy, cx = 70, cx + 260
    _write_rgb(path, rng, h, d + 0.6 * ndi.gaussian_filter(pl, 2), glass=40)
    return sum(groups)


def test_plaque_preset_resolves_touching_deposits(tmp_path):
    rng = np.random.default_rng(1)
    truth = {}
    for k, groups in enumerate([[1, 2, 3, 1, 2], [2, 2, 4, 1, 3], [3, 3, 2, 2, 1]]):
        truth[f"chain_{k}"] = _chain_tile(tmp_path / f"chain_{k}.tif", rng, groups)
    s = _session(tmp_path.glob("chain_*.tif"), tmp_path / "run")
    assert _counts(s.count_objects("dab", object_type="plaque")) == truth


# ------------------------------------------------------------------ P0.6: pooling tiles per sample
def _tile_set(d):
    """Tiles <donor>_<layer>_t<k>: per tile a known number of plaques and a known glass strip (so tissue areas
    differ between the tiles of one layer and a mean of tile densities differs from the pooled density)."""
    rng = np.random.default_rng(9)
    spec = {("H1", "Layer1"): [(3, 50), (1, 200)], ("H1", "Layer3"): [(4, 50), (2, 50)],
            ("H2", "Layer1"): [(0, 50), (0, 120)], ("H2", "Layer3"): [(2, 50)]}
    truth = {}
    for (donor, layer), tiles in spec.items():
        for k, (n, glass) in enumerate(tiles, 1):
            sh = (400, 400)
            h, dd = _tissue(sh, rng)
            grid = [(70 + 130 * i, 60 + glass + 80 * j) for i in range(3) for j in range(2)]
            for cy, cx in grid[:n]:
                dd = dd + 0.6 * ndi.gaussian_filter(_disc(sh, cy, cx, rng.uniform(22, 28)), 2)
            _write_rgb(d / f"{donor}_{layer}_t{k}.tif", rng, h, dd, glass=glass)
            truth[f"{donor}_{layer}_t{k}"] = n
    return truth


PATTERN = r"(?P<donor>H\d+)_(?P<layer>Layer[0-9-]+)_t\d+"


def test_summarize_pools_tiles_per_donor_and_layer(tmp_path):
    d = tmp_path / "tiles"
    d.mkdir()
    truth = _tile_set(d)
    s = _session(d.glob("*.tif"), tmp_path / "run")
    res = s.count_objects("dab", object_type="plaque", within="tissue", name="plaques")
    per = {r["image"]: r for r in res["images"]}
    assert {n: r["count"] for n, r in per.items()} == truth
    out = s.summarize(sample_pattern=PATTERN)
    assert out["sample_assignment"]["images_by_pattern"] == 7 and out["sample_assignment"]["samples"] == 4
    sdf = s.summary["samples"].set_index("sample")
    assert set(sdf.index) == {"H1_Layer1", "H1_Layer3", "H2_Layer1", "H2_Layer3"}
    assert sdf.loc["H1_Layer1", "donor"] == "H1" and sdf.loc["H1_Layer1", "layer"] == "Layer1"
    tiles = ["H1_Layer1_t1", "H1_Layer1_t2"]
    area = sum(per[n]["area_mm2"] for n in tiles)
    assert sdf.loc["H1_Layer1", "plaques_count_pooled"] == 4
    assert sdf.loc["H1_Layer1", "plaques_area_mm2_pooled"] == pytest.approx(area, rel=1e-4)
    assert sdf.loc["H1_Layer1", "plaques_density_per_mm2_pooled"] == pytest.approx(4 / area, rel=1e-4)
    mean_of_tiles = np.mean([per[n]["density_per_mm2"] for n in tiles])
    assert abs(sdf.loc["H1_Layer1", "plaques_density_per_mm2_pooled"] - mean_of_tiles) > 0.05 * mean_of_tiles
    sizes = np.concatenate([s.objects["plaques"]["tables"][n]["area_um2"].to_numpy() for n in tiles])
    assert sdf.loc["H1_Layer1", "plaques_size_um2_median_pooled"] == pytest.approx(np.median(sizes))
    assert sdf.loc["H1_Layer1", "plaques_size_um2_mean_pooled"] == pytest.approx(np.mean(sizes))
    assert sdf.loc["H2_Layer1", "plaques_count_pooled"] == 0 and sdf.loc["H2_Layer1", "plaques_density_per_mm2_pooled"] == 0
    a = s.store.get("ihc/sample/H1_Layer1/plaques/density_per_mm2_pooled")
    assert a is not None and a.value == pytest.approx(4 / area, rel=1e-4)
    # group_by a field of the pattern pools all of a donor's tiles
    s.summarize(group_by="donor")
    g = s.summary["groups"].set_index("donor")
    h1 = [n for n in per if n.startswith("H1_")]
    assert g.loc["H1", "plaques_count_pooled"] == 10
    assert g.loc["H1", "plaques_density_per_mm2_pooled"] == pytest.approx(
        10 / sum(per[n]["area_mm2"] for n in h1), rel=1e-4)
    assert s.store.get("ihc/group/donor/H1/plaques/density_per_mm2_pooled") is not None
    # the recipe replays the assignment
    op = next(o for o in s.ops if o["op"] == "summarize" and o.get("sample_pattern"))
    assert op["sample_pattern"] == PATTERN
    new = ihc_mod.replay({"ops": s.ops}, sorted(d.glob("*.tif")), ArtifactStore(tmp_path / "replay"))
    assert new.summary["groups"].set_index("donor").loc["H1", "plaques_count_pooled"] == 10


def test_summarize_sample_map_and_pattern_errors(tmp_path):
    d = tmp_path / "tiles"
    d.mkdir()
    _tile_set(d)
    s = _session(d.glob("*.tif"), tmp_path / "run")
    s.count_objects("dab", object_type="plaque", within="tissue")
    s.summarize(sample_map={"H1_Layer1_t1.tif": "A", "H1_Layer1_t2": "A", "H1_Layer3_t1": "B"})
    sdf = s.summary["samples"].set_index("sample")
    assert sdf.loc["A", "n_images"] == 2 and sdf.loc["A", "dab_objects_count_pooled"] == 4
    assert sdf.loc["B", "dab_objects_count_pooled"] == 4          # one tile; the others keep their own sample
    with pytest.raises(ihc_mod.IhcError, match="matches none"):
        s.summarize(sample_pattern=r"(?P<donor>X\d+)_")
    with pytest.raises(ihc_mod.IhcError, match="not a valid regular expression"):
        s.summarize(sample_pattern="(?P<donor")
    with pytest.raises(ihc_mod.IhcError, match="not loaded"):
        s.summarize(sample_map={"nope.tif": "A"})
    # a partial pattern: unmatched images keep their sample, with a finding
    s.summarize(sample_pattern=r"(?P<donor>H1)_(?P<layer>Layer1)_t\d+")
    f = next(f for f in s.findings if f.code == "ihc.sample_pattern_unmatched")
    assert "H2_Layer1_t1" in f.samples


def test_tools_pool_tiles_and_write_the_task_tables(tmp_path):
    import benchanalyst.tools_ihc  # noqa: F401
    from benchanalyst import tools as T
    d = tmp_path / "tiles"
    d.mkdir()
    truth = _tile_set(d)
    ws = T.Workspace(d, tmp_path / "run")
    assert not T.execute(ws, "ihc_load", {"modality": "brightfield", "pixel_size_um": 0.5})[1]
    txt, err = T.execute(ws, "ihc_count_objects", {"channel": "dab", "object_type": "plaque", "within": "tissue",
                                                   "name": "plaque"})
    assert not err, txt
    txt, err = T.execute(ws, "ihc_summarize", {"sample_pattern": PATTERN})
    assert not err, txt
    assert "pooled_note" in json.loads(txt)
    txt, err = T.execute(ws, "ihc_write_table", {"filename": "layers.csv", "what": "samples", "columns": json.dumps(
        [{"donor": "donor"}, {"layer": "layer"}, {"objects": "plaque_count_pooled"},
         {"tissue_mm2": "plaque_area_mm2_pooled"}, {"objects_per_mm2": "plaque_density_per_mm2_pooled"},
         {"median_object_area_um2": "plaque_size_um2_median_pooled"}])})
    assert not err, txt
    lay = pd.read_csv(ws.out_dir / "layers.csv")
    assert list(lay.columns) == ["donor", "layer", "objects", "tissue_mm2", "objects_per_mm2",
                                 "median_object_area_um2"]
    assert len(lay) == 4
    got = {(r.donor, r.layer): r.objects for r in lay.itertuples()}
    assert got[("H1", "Layer1")] == truth["H1_Layer1_t1"] + truth["H1_Layer1_t2"]
    assert got[("H2", "Layer1")] == 0
    txt, err = T.execute(ws, "ihc_summarize", {"group_by": "donor"})
    assert not err, txt
    txt, err = T.execute(ws, "ihc_write_table", {"filename": "donors.csv", "what": "groups", "columns": json.dumps(
        [{"donor": "donor"}, {"objects_per_mm2": "plaque_density_per_mm2_pooled"}])})
    assert not err, txt
    don = pd.read_csv(ws.out_dir / "donors.csv").set_index("donor")
    assert set(don.index) == {"H1", "H2"}
    s = ws.assays["ihc"]
    for donor in ("H1", "H2"):
        tiles = [n for n in truth if n.startswith(donor + "_")]
        recs = s.objects["plaque"]["images"]
        assert don.loc[donor, "objects_per_mm2"] == pytest.approx(
            sum(truth[n] for n in tiles) / sum(recs[n]["area_mm2"] for n in tiles), rel=1e-4)
