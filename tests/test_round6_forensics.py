"""Round-6 input screens (forensics.py): a lower-bit-depth copy of a dim 16-bit image is a near-duplicate once the
intensity distributions are matched, and regions copied with their exact pixel values are found inside an image and
between images whatever the texture (the noise of a nearly empty field, sparse nuclei), while flat or speckled
background does not match by chance."""

import io

import numpy as np
import pytest
import tifffile
from PIL import Image

from benchanalyst import forensics


def _codes(d):
    return {f.code: f for f in forensics.scan(d)}


def _to8(a):
    lo, hi = np.percentile(a, [0.1, 99.9])
    return np.clip((a.astype(float) - lo) / max(hi - lo, 1e-9) * 255, 0, 255).astype(np.uint8)


def _dim_field(seed, n_debris=12, size=512):
    """A dim 16-bit fluorescence field: faint cells, camera noise, and a few saturated specks of debris that a
    percentile stretch to 8 bits clips (as in a Cell Painting Mito field: plain fine-grain r 0.35 for its copy)."""
    from scipy.ndimage import gaussian_filter
    rng = np.random.default_rng(seed)
    base = gaussian_filter(rng.random((size, size)), 12)
    base = 3000 + 900 * (base - base.min()) / (np.ptp(base) + 1e-9)
    img = gaussian_filter(base + rng.normal(0, 40, base.shape), 0.7)
    for y, x in rng.integers(4, size - 4, (n_debris, 2)):
        img[y - 1:y + 2, x - 1:x + 2] = 65535
    return np.clip(img, 0, 65535).astype(np.uint16)


def test_lower_bit_depth_copy_of_a_dim_field_is_a_near_duplicate(tmp_path):
    a = _dim_field(1)
    b = _to8(a)
    fa, fb = a.astype(np.float32), b.astype(np.float32)
    plain = forensics._corr(forensics._resid(forensics._thumb(fa, 256)), forensics._resid(forensics._thumb(fb, 256)))
    assert plain < forensics.NEAR_DUP_RESID_R             # the plain fine-grain test misses this copy
    assert forensics._matched_fine_grain_r(fa, fb) > 0.9
    tifffile.imwrite(tmp_path / "field_A.tif", a)
    buf = io.BytesIO()
    Image.fromarray(b).save(buf, "JPEG", quality=85)
    (tmp_path / "copy_for_figure.jpg").write_bytes(buf.getvalue())
    tifffile.imwrite(tmp_path / "field_B.tif", _dim_field(2))
    f = _codes(tmp_path)["forensics.near_duplicate_image"]
    assert f.severity == "warn" and set(f.samples) == {"field_A.tif", "copy_for_figure.jpg"}
    assert f.evidence["intensities_matched"] and "intensity distributions are matched" in f.message


def test_neighbouring_planes_stay_apart_after_matching():
    """Two planes of one specimen: the same structure, their own noise. Matching the distributions does not make them
    a copy (here one of them saved at 8 bits)."""
    from scipy.ndimage import gaussian_filter
    rng = np.random.default_rng(4)
    s = gaussian_filter(rng.random((384, 384)), 6)
    s = 2000 + 4000 * (s - s.min()) / np.ptp(s)
    p1 = (s + rng.normal(0, 150, s.shape)).astype(np.float32)
    p2 = (s + rng.normal(0, 150, s.shape)).astype(np.float32)
    plain = forensics._corr(forensics._resid(forensics._thumb(p1, 256)), forensics._resid(forensics._thumb(p2, 256)))
    matched = forensics._matched_fine_grain_r(p1, _to8(p2).astype(np.float32))
    assert matched < forensics.NEAR_DUP_RESID_R and abs(matched - plain) < 0.05


def _flat_field(seed, size=600):
    """A nearly empty field: vignetting and camera noise, no texture the window keys could use."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:size, :size] / size - 0.5
    return np.clip(500 - 200 * (yy ** 2 + xx ** 2) + rng.normal(0, 12, (size, size)), 0, 65535).astype(np.uint16)


@pytest.mark.parametrize("p", [24, 60])
def test_background_cloned_inside_a_nearly_empty_field(tmp_path, p):
    a = _flat_field(1)
    tifffile.imwrite(tmp_path / "clean.tif", a)
    tifffile.imwrite(tmp_path / "other.tif", _flat_field(2))
    assert not {c for c in _codes(tmp_path) if c in ("forensics.copy_move", "forensics.region_shared")}
    b = a.copy()
    b[400:400 + p, 333:333 + p] = a[37:37 + p, 101:101 + p]      # background pasted over something
    tifffile.imwrite(tmp_path / "clean.tif", b)
    f = _codes(tmp_path)["forensics.copy_move"]
    assert f.severity == "warn" and f.evidence["exact"] and f.samples == ["clean.tif"]
    ba, bb = f.evidence["box_a"], f.evidence["box_b"]
    assert {(ba[0], ba[1]), (bb[0], bb[1])} == {(101, 37), (333, 400)}


def test_exact_region_pasted_from_another_image(tmp_path):
    a, c = _flat_field(3), _flat_field(4)
    c[200:230, 50:80] = a[310:340, 420:450]
    tifffile.imwrite(tmp_path / "well1.tif", a)
    tifffile.imwrite(tmp_path / "well2.tif", c)
    f = _codes(tmp_path)["forensics.region_shared"]
    assert f.evidence["exact"] and set(f.samples) == {"well1.tif", "well2.tif"}


def test_sparse_nuclei_copied_nucleus(tmp_path):
    """A sparse nuclear stain (8-bit, black background clipped to 0): a nucleus copied to an empty place is found; the
    clipped background, identical everywhere, is not a copy."""
    from scipy.ndimage import gaussian_filter
    rng = np.random.default_rng(5)
    img = np.zeros((512, 512))
    for _ in range(25):
        y, x = rng.integers(20, 492, 2)
        yy, xx = np.mgrid[:512, :512]
        img += 180 * np.exp(-(((yy - y) / 7.0) ** 2 + ((xx - x) / 9.0) ** 2))
    img = np.clip(gaussian_filter(img, 1) + rng.normal(-6, 5, img.shape), 0, 255).astype(np.uint8)
    tifffile.imwrite(tmp_path / "dapi.tif", img)
    assert "forensics.copy_move" not in _codes(tmp_path)
    ys, xs = np.unravel_index(np.argmax(gaussian_filter(img.astype(float), 8)), img.shape)
    y0, x0 = int(min(max(ys - 16, 0), 480)), int(min(max(xs - 16, 0), 480))
    b = img.copy()
    b[440:472, 20:52] = img[y0:y0 + 32, x0:x0 + 32]
    tifffile.imwrite(tmp_path / "dapi.tif", b)
    assert _codes(tmp_path)["forensics.copy_move"].severity == "warn"


def test_flat_and_speckled_windows_never_match_exactly():
    """Windows whose pixels rarely change (blank, saturated, a few identical specks on black) are not informative."""
    g = np.zeros((200, 200), np.float32)
    g[::25, ::25] = 255                                    # the same speck pattern everywhere
    hh = forensics._exact_window_hashes(g)
    assert hh is not None and not hh[1].any()
    assert forensics._exact_copy_move("specks.tif", g, deadline=1e18) == []
