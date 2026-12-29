"""Round 4, group D: DAB deposits vs stained cell bodies (classify='shape' in ihc_count_objects; opt-in: development
tiles did not support making it the plaque preset's default). Synthetic duplex tiles: compact, sharp-edged, smooth
'neurons' with an unstained nucleus vs diffuse, irregular, granular plaques with a fading halo."""

import numpy as np
import pandas as pd
import pytest
import tifffile
from scipy import ndimage as ndi

from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import ihc as ihc_mod
from benchanalyst.assays import ihc_objects
from benchanalyst.assays.ihc import IhcSession

HED = np.array([[0.65, 0.70, 0.29], [0.07, 0.99, 0.11], [0.27, 0.57, 0.78]])
HED = HED / np.linalg.norm(HED, axis=1, keepdims=True)
PS = 0.5


def _neuron(sh, cy, cx, rng):
    """an 18 x 13 um soma (uniform cytoplasmic stain, sharp edge) with a 7 um unstained nucleus"""
    yy, xx = np.mgrid[:sh[0], :sh[1]]
    a, b, th = 18 / PS, 13 / PS, rng.uniform(0, np.pi)
    u = ((xx - cx) * np.cos(th) + (yy - cy) * np.sin(th)) / (a / 2)
    v = (-(xx - cx) * np.sin(th) + (yy - cy) * np.cos(th)) / (b / 2)
    soma = (u ** 2 + v ** 2 <= 1).astype(float)
    nuc = np.hypot(yy - cy, xx - cx) <= 3.5 / PS
    d = ndi.gaussian_filter(soma * (~nuc), 0.4 / PS) * 0.55
    return d, ndi.gaussian_filter(nuc.astype(float), 0.4 / PS)


def _plaque(sh, cy, cx, rng):
    """a diffuse, irregular, granular deposit ~40 um across whose stain fades out over several um"""
    yy, xx = np.mgrid[:sh[0], :sh[1]]
    env = np.zeros(sh)
    for _ in range(4):
        oy, ox = rng.normal(0, 6 / PS, 2)
        env = np.maximum(env, np.exp(-((yy - cy - oy) ** 2 + (xx - cx - ox) ** 2) / (2 * (9 / PS) ** 2)))
    gran = ndi.gaussian_filter(rng.random(sh), 0.6 / PS)
    gran = (gran - gran.mean()) / gran.std()
    return np.clip(env * (0.55 + 0.25 * gran), 0, None)


def _tile(path, rng, n_neurons, n_plaques, size=640):
    sh = (size, size)
    h = 0.15 + 0.02 * ndi.gaussian_filter(rng.normal(0, 1, sh), 2)
    d = 0.04 + ndi.gaussian_filter(rng.normal(0, 0.02, sh), 3)
    grid = [(y, x) for y in range(80, size - 60, 120) for x in range(130, size - 60, 120)]
    order = rng.permutation(len(grid))
    k = 0
    for _ in range(n_neurons):
        cy, cx = grid[order[k]]
        k += 1
        dn, nuc = _neuron(sh, cy, cx, rng)
        d += dn
        h += 0.35 * nuc
    for _ in range(n_plaques):
        cy, cx = grid[order[k]]
        k += 1
        d += _plaque(sh, cy, cx, rng)
    od = h[..., None] * HED[0] + np.clip(d, 0, None)[..., None] * HED[2]
    rgb = 240 * 10 ** (-od) + rng.normal(0, 1.5, od.shape)
    rgb[:, :50] = 242 + rng.normal(0, 1.0, (size, 50, 3))          # a glass strip (background reference)
    tifffile.imwrite(path, np.clip(np.round(rgb), 1, 255).astype(np.uint8), photometric="rgb")


@pytest.fixture(scope="module")
def tiles(tmp_path_factory):
    d = tmp_path_factory.mktemp("plaq")
    rng = np.random.default_rng(7)
    _tile(d / "mixed_0.tif", rng, 6, 4)
    _tile(d / "mixed_1.tif", rng, 6, 4)
    _tile(d / "neurons_only.tif", rng, 8, 0)
    _tile(d / "plaques_only.tif", rng, 0, 5)
    return d


def _session(d, tmp):
    s = IhcSession(ArtifactStore(tmp))
    s.figures = False
    s.load(sorted(d.glob("*.tif")), modality="brightfield", pixel_size_um=PS)
    return s


def _counts(res):
    return {r["image"]: r["count"] for r in res["images"]}


def test_classify_shape_drops_cell_like_objects(tiles, tmp_path):
    s = _session(tiles, tmp_path / "run")
    res = s.count_objects("dab", object_type="plaque", within="tissue", classify="shape")
    c = _counts(res)
    assert c["mixed_0"] == 4 and c["mixed_1"] == 4 and c["neurons_only"] == 0
    assert c["plaques_only"] >= 5                      # (an irregular deposit may be split by the watershed)
    exc = {r["image"]: r["classify"]["excluded_cell_like"] for r in res["images"]}
    assert exc == {"mixed_0": 6, "mixed_1": 6, "neurons_only": 8, "plaques_only": 0}
    assert res["classify"]["method"] == "shape" and res["classify"]["excluded_cell_like"] == 20
    assert "solidity" in res["classify"]["rule"]
    # per-object class artifact: every candidate with its features and class
    r = next(r for r in res["images"] if r["image"] == "mixed_0")
    tab = pd.read_csv(s.store.run_dir / s.store.get(r["ids"]["object_classes"]).path)
    assert sorted(tab["class"].value_counts().items()) == [("cell_like", 6), ("deposit", 4)]
    for col in ("area_um2", "solidity", "edge_sharpness", "halo", "granularity", "contrast"):
        assert col in tab.columns
    # deposits are larger, softer-edged and more granular than the cell bodies
    g = tab.groupby("class")[["area_um2", "edge_sharpness", "granularity"]].median()
    assert g.loc["deposit", "area_um2"] > g.loc["cell_like", "area_um2"]
    assert g.loc["deposit", "edge_sharpness"] < g.loc["cell_like", "edge_sharpness"]
    assert g.loc["deposit", "granularity"] > g.loc["cell_like", "granularity"]
    # a finding names the images where many objects were excluded
    f = next(f for f in s.findings if f.code == "ihc.objects_cell_like_excluded")
    assert f.severity == "warn" and set(f.samples) == {"mixed_0", "mixed_1", "neurons_only"}
    assert s.ops[-1]["classify"] == "shape" and s.objects["dab_objects"]["params"]["classify"] == "shape"


@pytest.mark.parametrize("kw", [{}, {"classify": "none"}])
def test_plaque_preset_default_and_classify_none_count_cell_bodies_too(tiles, tmp_path, kw):
    s = _session(tiles, tmp_path / "run")
    res = s.count_objects("dab", object_type="plaque", within="tissue", **kw)
    c = _counts(res)
    assert c["neurons_only"] == 8 and c["mixed_0"] == 10 and c["plaques_only"] >= 5
    assert "classify" not in res and not any(f.code == "ihc.objects_cell_like_excluded" for f in s.findings)
    assert "object_classes" not in res["images"][0]["ids"]


def test_classify_works_without_the_plaque_preset(tiles, tmp_path):
    s = _session(tiles, tmp_path / "run")
    res = s.count_objects("dab", threshold="background", diameter_um=25, min_size_um2=150)
    assert "classify" not in res
    res = s.count_objects("dab", threshold="background", diameter_um=25, min_size_um2=150, classify="shape",
                          name="dab_deposits")
    assert _counts(res)["neurons_only"] == 0 and res["classify"]["excluded_cell_like"] >= 8


def test_classify_argument_errors(tiles, tmp_path):
    s = _session(tiles, tmp_path / "run")
    with pytest.raises(ihc_mod.IhcError, match="classify"):
        s.count_objects("dab", object_type="plaque", classify="texture")
    with pytest.raises(ihc_mod.IhcError, match="classify='shape'"):
        s.count_objects("dab", method="log", diameter_um=3, classify="shape")


def test_classify_rule_on_features():
    f = pd.DataFrame({"area_um2": [250, 250, 900, 250, 250], "solidity": [0.9, 0.9, 0.9, 0.6, 0.9],
                      "edge_sharpness": [0.3, 0.1, 0.3, 0.3, 0.3], "halo": [0.0, 0.0, 0.0, 0.0, 0.6]})
    # compact small sharp no-halo = cell-like; soft edge, large, irregular, or haloed = deposit
    assert ihc_objects.classify_cell_like(f).tolist() == [True, False, False, False, False]
    assert ihc_objects.classify_cell_like(f.iloc[:0]).tolist() == []


def test_methods_text_mentions_the_shape_classes():
    txt = ihc_objects.objects_methods_text([{"op": "count_objects", "channel": "dab", "method": "threshold",
                                             "threshold": "auto", "object_type": "plaque", "classify": "shape"}])
    assert "cell-like" in txt and "solidity" in txt
    for extra in ({}, {"classify": "none"}):
        txt = ihc_objects.objects_methods_text([{"op": "count_objects", "channel": "dab", "method": "threshold",
                                                 "threshold": "auto", "object_type": "plaque", **extra}])
        assert "cell-like" not in txt
