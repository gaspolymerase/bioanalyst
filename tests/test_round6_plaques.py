"""Round 6 (group R, round-5 next plan 4): the plaque preset's 'auto' threshold is the batch Otsu moved with each
sample's tissue background. A slide that took up more chromogen (a darker DAB background, pale stained cell bodies,
as in a plaque-free donor) no longer keeps the batch threshold and counts its cell bodies; plaques are still counted
on every slide. Synthetic duplex tiles (the helpers of test_round5_gel_ihc)."""

import re

import numpy as np
import pytest
import tifffile
from scipy import ndimage as ndi

from benchanalyst.assays import ihc_objects as io
from test_round5_gel_ihc import HED, _counts, _discs, _slides_session


def _tile(path, rng, n_plaques, n_cells, dab_bg, cell_od=0.21, size=300):
    """0.5 um/px: plaques 16-22 um across at 0.6 OD over the background; 'cells' 11-14 um across (above the 10 um
    size floor) at cell_od over the background."""
    sh = (size, size)
    h = 0.10 + 0.4 * _discs(sh, rng, 25, 4, 6)
    d = dab_bg + ndi.gaussian_filter(rng.normal(0, 0.02, sh), 2)
    if n_plaques:
        d = d + 0.6 * ndi.gaussian_filter(_discs(sh, rng, n_plaques, 16, 22, margin=20), 1.5)
    if n_cells:
        d = d + cell_od * ndi.gaussian_filter(_discs(sh, rng, n_cells, 11, 14, margin=20), 1.0)
    od = h[..., None] * HED[0] + np.clip(d, 0, None)[..., None] * HED[2]
    rgb = 240 * 10 ** (-od) + rng.normal(0, 1.5, od.shape)
    rgb[:, :40] = 242 + rng.normal(0, 1.0, (size, 40, 3))
    tifffile.imwrite(path, np.clip(np.round(rgb), 1, 255).astype(np.uint8), photometric="rgb")


@pytest.fixture(scope="module")
def batch(tmp_path_factory):
    """Slide S01: five dense tiles, pale background; slide S02: a darker background with 2 plaques and 5 pale cell
    bodies whose stain is above the batch Otsu threshold but not that far above their own background."""
    d = tmp_path_factory.mktemp("plaques6")
    rng = np.random.default_rng(3)
    for k in range(5):
        _tile(d / f"S01_L1_t{k + 1}.tif", rng, 9, 0, 0.03)
    _tile(d / "S02_L1_t1.tif", rng, 2, 5, 0.15)
    return d


def test_threshold_moves_with_the_sample_background(batch, tmp_path):
    s = _slides_session(batch, tmp_path / "run")
    res = s.count_objects("dab", object_type="plaque")
    c = _counts(res)
    assert all(c[f"S01_L1_t{k}"] == 9 for k in range(1, 6))
    assert c["S02_L1_t1"] == 2                                  # the plaques, not the pale cell bodies
    how = {r["image"]: r["threshold_how"] for r in res["images"]}
    assert "moved with the tissue background" in how["S02_L1_t1"]
    pooled = float(re.search(r"pooled \(([0-9.]+)\)", how["S01_L1_t1"]).group(1))
    thr = {r["image"]: r["threshold"] for r in res["images"]}
    assert thr["S02_L1_t1"] > pooled > thr["S01_L1_t1"]
    # the step between the slides' thresholds is the step between their backgrounds
    bg = {n: float(re.search(r"background of sample \S+ \(([0-9.]+);", h).group(1)) for n, h in how.items()}
    assert thr["S02_L1_t1"] - thr["S01_L1_t1"] == pytest.approx(bg["S02_L1_t1"] - bg["S01_L1_t1"], abs=0.005)
    # the rule before round 6 (the higher of the batch Otsu and the sample's background reference) counted them
    old = _counts(s.count_objects("dab", object_type="plaque", name="old",
                                  threshold={"S02_L1_t1": max(pooled, bg["S02_L1_t1"] + io.POS_FLOOR_OD),
                                             "*": pooled}))
    assert old["S02_L1_t1"] >= 5


def test_methods_text_describes_the_moved_threshold(batch, tmp_path):
    s = _slides_session(batch, tmp_path / "run")
    s.count_objects("dab", object_type="plaque")
    txt = io.objects_methods_text(s.ops)
    assert "moved with each sample's tissue background" in txt and f"{io.PLAQUE_OTSU_HEIGHT:g} x" in txt
