"""Image-module fixes from the recent-papers evaluation (eval/RECENT-PAPERS-EVAL.md, items B4, C11, C17, C18, P1-9):
compressed TIFFs, DAB plaque counting that can return zero, IF border nuclei and propagated cytoplasm, 3-D splitting
of touching anisotropic nuclei, and the reshaping table writers. Small synthetic data built here."""

import numpy as np
import pytest
import tifffile

from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import ihc as ihc_mod
from benchanalyst.assays.ihc import IhcSession
from benchanalyst.assays.ihc3d import Ihc3dSession, read_stack


# ------------------------------------------------------------------ B4: compressed TIFFs
def _lzw_images(d, n=2, size=96):
    """n 2-channel 16-bit fluorescence images saved LZW-compressed, one file per channel (Phenix-style)."""
    rng = np.random.default_rng(0)
    yy, xx = np.mgrid[:size, :size]
    d.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        dna = np.full((size, size), 200.0)
        for cy, cx in ((25, 25), (25, 70), (70, 30), (68, 72)):
            dna[(yy - cy) ** 2 + (xx - cx) ** 2 < 64] = 3000
        gfp = dna * 0.3 + 100
        for name, a in (("DAPI", dna), ("GFP", gfp)):
            a = (a + rng.normal(0, 20, a.shape)).clip(0, 65535).astype(np.uint16)
            tifffile.imwrite(d / f"img{i}_{name}.tif", a, compression="lzw")
    return d


def _no_codec(monkeypatch):
    """tifffile as it behaves without imagecodecs: every compressed read raises its 'requires imagecodecs' error."""
    def wrap(orig, page):
        def f(self, *a, **k):
            if page(self).compression.name != "NONE":
                raise ValueError(f"<COMPRESSION.{page(self).compression.name}: 5> requires the 'imagecodecs' package")
            return orig(self, *a, **k)
        return f
    monkeypatch.setattr(tifffile.TiffFile, "asarray", wrap(tifffile.TiffFile.asarray, lambda t: t.pages[0]))
    monkeypatch.setattr(tifffile.TiffPageSeries, "asarray",
                        wrap(tifffile.TiffPageSeries.asarray, lambda s: s.keyframe))


def test_lzw_tiffs_load_and_segment(tmp_path):
    d = _lzw_images(tmp_path / "img")
    with tifffile.TiffFile(d / "img0_DAPI.tif") as t:
        assert t.pages[0].compression.name == "LZW"
    s = IhcSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load(sorted(d.glob("*.tif")), channel_names=["DAPI", "GFP"], modality="fluorescence", pixel_size_um=0.5)
    assert len(s.images) == 2 and not [f for f in s.findings if f.code == "ihc.unreadable_file"]
    seg = s.segment(channel="DAPI")
    assert [r["count"] for r in seg["images"]] == [4, 4]


def test_lzw_tiff_loads_with_pillow_when_imagecodecs_is_missing(tmp_path, monkeypatch):
    d = _lzw_images(tmp_path / "img", n=1)
    want = tifffile.imread(d / "img0_DAPI.tif")
    _no_codec(monkeypatch)
    arr = ihc_mod.read_image_meta(d / "img0_DAPI.tif")["arr"]
    assert arr.dtype == np.uint16 and np.array_equal(arr, want)
    s = IhcSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load(sorted(d.glob("*.tif")), channel_names=["DAPI", "GFP"], modality="fluorescence", pixel_size_um=0.5)
    assert len(s.images) == 1


def test_lzw_zstack_loads_with_pillow_when_imagecodecs_is_missing(tmp_path, monkeypatch):
    st = (np.arange(5 * 32 * 40) % 4000).reshape(5, 32, 40).astype(np.uint16)
    p = tmp_path / "stack.tif"
    tifffile.imwrite(p, st, imagej=True, metadata={"axes": "ZYX", "spacing": 1.0, "unit": "um"},
                     resolution=(1 / 0.3, 1 / 0.3), compression="lzw")
    assert read_stack(p)["arr"][..., 0].tolist() == st.tolist()          # with imagecodecs
    _no_codec(monkeypatch)
    r = read_stack(p)
    assert r["arr"].shape == (5, 32, 40, 1) and np.array_equal(r["arr"][..., 0], st)


def test_undecodable_tiff_gives_a_clear_finding(tmp_path, monkeypatch):
    d = _lzw_images(tmp_path / "img", n=1)
    (d / "img0_GFP.tif").unlink()
    good = d / "ok.tif"
    tifffile.imwrite(good, np.full((64, 64), 500, np.uint16))            # uncompressed: still loads
    _no_codec(monkeypatch)
    import PIL.Image

    def no_pillow(*a, **k):
        raise OSError("decoder not available")
    monkeypatch.setattr(PIL.Image, "open", no_pillow)
    s = IhcSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load([d / "img0_DAPI.tif", good], modality="fluorescence", pixel_size_um=0.5)
    f = next(f for f in s.findings if f.code == "ihc.unreadable_file")
    assert "imagecodecs" in f.message and "img0_DAPI.tif" in f.message
    assert "imagecodecs" in f.evidence["errors"][0]["error"]


# ------------------------------------------------------------------ C11: DAB plaques, zero on plaque-free tissue
HED = np.array([[0.65, 0.70, 0.29], [0.07, 0.99, 0.11], [0.27, 0.57, 0.78]])
HED = HED / np.linalg.norm(HED, axis=1, keepdims=True)
BLUE = np.array([0.76, 0.57, 0.29]) / np.linalg.norm([0.76, 0.57, 0.29])


def _discs(shape, rng, n, r_lo, r_hi, margin=10):
    yy, xx = np.mgrid[:shape[0], :shape[1]]
    out = np.zeros(shape)
    for _ in range(n):
        r = rng.uniform(r_lo, r_hi)
        cy, cx = rng.uniform(margin + r, shape[0] - margin - r), rng.uniform(60 + r, shape[1] - margin - r)
        out = np.maximum(out, np.clip(r + 0.5 - np.hypot(yy - cy, xx - cx), 0, 1))
    return out


def _dab_tile(path, rng, plaques, size=400):
    """Duplex brightfield tile (0.5 um/px): hematoxylin tissue and nuclei, faint DAB background, small DAB specks
    (3 um, intracellular APP-like), very dark blue-chromogen cells (clipped in the scan, so they leak into the
    deconvolved DAB plane), and `plaques` DAB plaques of 24-40 um. A glass strip on the left."""
    from scipy import ndimage as ndi
    sh = (size, size)
    h = 0.08 + 0.5 * _discs(sh, rng, 30, 4, 6)
    d = 0.04 + ndi.gaussian_filter(rng.normal(0, 0.03, sh), 3) + 0.35 * _discs(sh, rng, 15, 2.5, 3.5)
    blue = 5.0 * _discs(sh, rng, 4, 16, 18)
    if plaques:
        pl = np.zeros(sh)
        while pl.max() == 0 or len(np.unique(ndi.label(pl > 0)[0])) - 1 < plaques:
            pl = _discs(sh, rng, plaques, 24, 40, margin=45)
        d = d + 0.8 * ndi.gaussian_filter(pl, 2)
    od = h[..., None] * HED[0] + np.clip(d, 0, None)[..., None] * HED[2] + blue[..., None] * BLUE
    rgb = 240 * 10 ** (-od) + rng.normal(0, 1.5, od.shape)
    rgb[:, :50] = 242 + rng.normal(0, 1.0, (size, 50, 3))
    tifffile.imwrite(path, np.clip(np.round(rgb), 1, 255).astype(np.uint8), photometric="rgb")


@pytest.fixture(scope="module")
def dab_tiles(tmp_path_factory):
    d = tmp_path_factory.mktemp("dab")
    rng = np.random.default_rng(3)
    for k in range(2):
        _dab_tile(d / f"free_{k}.tif", rng, 0)
    for k in range(2):
        _dab_tile(d / f"plaque_{k}.tif", rng, 4)
    return d


def _dab_session(d, tmp):
    s = IhcSession(ArtifactStore(tmp))
    s.figures = False
    s.load(sorted(d.glob("*.tif")), modality="brightfield", pixel_size_um=0.5)
    return s


def _counts(res):
    return {r["image"]: r["count"] for r in res["images"]}


def test_default_dab_counting_counts_specks_on_plaque_free_tissue(dab_tiles, tmp_path):
    s = _dab_session(dab_tiles, tmp_path / "run")
    c = _counts(s.count_objects("dab"))                 # per-image Otsu always splits something (unchanged default)
    assert c["free_0"] > 0 and c["free_1"] > 0


def test_plaque_preset_gives_zero_on_plaque_free_tiles(dab_tiles, tmp_path):
    s = _dab_session(dab_tiles, tmp_path / "run")
    res = s.count_objects("dab", object_type="plaque", second_chromogen="blue", within="tissue")
    c = _counts(res)
    assert c["free_0"] == 0 and c["free_1"] == 0
    assert c["plaque_0"] == 4 and c["plaque_1"] == 4
    assert res["preset_defaults"] == {"diameter_um": 25.0, "min_size_um2": 78.5}         # a 10 um disc (round 5)
    r = next(r for r in res["images"] if r["image"] == "plaque_0")
    assert "plaque preset" in r["threshold_how"] and "blue" in r["threshold_how"]
    f = next(f for f in s.findings if f.code == "ihc.objects_none_found")
    assert f.severity == "info" and set(f.samples) == {"free_0", "free_1"}
    # the recipe replays with the new arguments
    op = s.ops[-1]
    assert op["object_type"] == "plaque" and op["second_chromogen"] == "blue"


def test_second_chromogen_keeps_the_blue_stain_out_of_the_dab_count(dab_tiles, tmp_path):
    s = _dab_session(dab_tiles, tmp_path / "run")
    c = _counts(s.count_objects("dab", object_type="plaque", threshold="background", name="nogate"))
    assert c["free_0"] + c["free_1"] > 0               # the clipped blue cells leak into the DAB plane ...
    c = _counts(s.count_objects("dab", object_type="plaque", threshold="background", second_chromogen="blue"))
    assert c["free_0"] + c["free_1"] == 0              # ... and are not counted when the second chromogen is named
    assert c["plaque_0"] == 4 and c["plaque_1"] == 4


def test_background_threshold_returns_zero_on_an_all_plaque_free_batch(dab_tiles, tmp_path):
    s = IhcSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load(sorted(dab_tiles.glob("free_*.tif")), modality="brightfield", pixel_size_um=0.5)
    c = _counts(s.count_objects("dab", object_type="deposit", second_chromogen="blue"))
    assert c == {"free_0": 0, "free_1": 0}


def test_count_objects_argument_errors(dab_tiles, tmp_path):
    s = _dab_session(dab_tiles, tmp_path / "run")
    with pytest.raises(ihc_mod.IhcError, match="object_type"):
        s.count_objects("dab", object_type="vesicle")
    with pytest.raises(ihc_mod.IhcError, match="second_chromogen"):
        s.count_objects("dab", second_chromogen="purple")
    with pytest.raises(ihc_mod.IhcError, match="threshold"):
        s.count_objects("dab", object_type="plaque", method="log", diameter_um=20)


# ------------------------------------------------------------------ C18: IF border nuclei, propagated cytoplasm
def _if_field(d, size=290, step=80, r_nuc=10, r_cell=30):
    """Cells on a grid, some cut by the right/bottom edge. DAPI nuclei; AGP fills each cell (cell-outline stain);
    GFP 1000 in the nucleus and, in the cytoplasm, 600 at the nuclear edge falling linearly to 200 at the cell edge
    (whole-cytoplasm mean 366.7, so the true nuclear/cytoplasmic ratio is 2.727; a ring next to the nucleus reads
    brighter cytoplasm)."""
    d.mkdir(parents=True, exist_ok=True)
    yy, xx = np.mgrid[:size, :size].astype(float)
    dapi = np.full((size, size), 60.0)
    agp = np.full((size, size), 60.0)
    gfp = np.full((size, size), 50.0)
    centres = [(cy, cx) for cy in range(45, size + 20, step) for cx in range(45, size + 20, step)]
    whole = 0
    for cy, cx in centres:
        r = np.hypot(yy - cy, xx - cx)
        nuc, cyto = r <= r_nuc, (r > r_nuc) & (r <= r_cell)
        dapi[nuc] = 2000
        agp[r <= r_cell] = 800
        gfp[nuc] = 1000
        gfp[cyto] = 600 - 400 * (r[cyto] - r_nuc) / (r_cell - r_nuc)
        whole += (cy + r_nuc < size - 1) and (cx + r_nuc < size - 1)
    rng = np.random.default_rng(1)
    for name, a in (("DAPI", dapi), ("AGP", agp), ("GFP", gfp)):
        tifffile.imwrite(d / f"f1_{name}.tif", (a + rng.normal(0, 5, a.shape)).clip(0, 4095).astype(np.uint16))
    return len(centres), whole


def _if_session(d, tmp):
    s = IhcSession(ArtifactStore(tmp))
    s.figures = False
    s.load(sorted(d.glob("*.tif")), channel_names=["DAPI", "AGP", "GFP"], modality="fluorescence",
           pixel_size_um=0.5, flatfield="off")
    return s


def test_segment_can_exclude_border_nuclei(tmp_path):
    n_all, n_whole = _if_field(tmp_path / "if")
    assert n_whole < n_all
    s = _if_session(tmp_path / "if", tmp_path / "run")
    assert s.segment(channel="DAPI")["images"][0]["count"] == n_all               # default unchanged: all kept
    r = s.segment(channel="DAPI", exclude_border=True)["images"][0]
    assert r["count"] == n_whole and r["border_nuclei_excluded"] == n_all - n_whole
    assert s.ops[-1]["exclude_border"] is True


def test_translocation_whole_cell_cytoplasm(tmp_path):
    _if_field(tmp_path / "if")
    s = _if_session(tmp_path / "if", tmp_path / "run")
    s.segment(channel="DAPI", exclude_border=True)
    ring = s.translocation("GFP")["images"][0]
    cell = s.translocation("GFP", cytoplasm="cell", cell_channel="AGP", gap_px=0)["images"][0]
    auto = s.translocation("GFP", cytoplasm="cell", gap_px=0)["images"][0]       # mean of the non-nuclear channels
    truth = 1000 / 366.67
    # segmented nuclei run ~1 px wide of the drawn edge (ihc_segment's threshold), taking the brightest rim of the
    # cytoplasm with them: within 8%
    assert abs(cell["ratio_median"] / truth - 1) < 0.08
    assert abs(auto["ratio_median"] / truth - 1) < 0.08
    assert ring["ratio_median"] < 0.85 * truth                                    # the ring sees the bright rim
    assert cell["cytoplasm"] == "cell" and "agp" in cell["cell_mask"].lower()
    with pytest.raises(ihc_mod.IhcError, match="cytoplasm"):
        s.translocation("GFP", cytoplasm="shell")


# ------------------------------------------------------------------ C17: flat touching nuclei in 3-D
def _flat_nuclei_stack(path, voxel=(0.5, 0.25, 0.25)):
    """9 oblate nuclei (10 um wide, 5 um tall) in a 20 x 176 x 200 stack: in each of 3 rows a pair whose centres are
    8 um apart (pressed together, the contact face wide) and a single one."""
    from scipy import ndimage as ndi
    Z, Y, X = 20, 176, 200
    zz, yy, xx = np.meshgrid(np.arange(Z) * voxel[0], np.arange(Y) * voxel[1], np.arange(X) * voxel[2], indexing="ij")
    vol = np.zeros((Z, Y, X))
    n = 0
    for cy in (8.0, 22.0, 36.0):
        for cx in (7.0, 15.0, 33.0):
            vol[((zz - 5.0) / 2.5) ** 2 + ((yy - cy) / 5.0) ** 2 + ((xx - cx) / 5.0) ** 2 <= 1] = 1000
            n += 1
    vol = ndi.gaussian_filter(vol, [0.3 / v for v in voxel]) + 100
    vol = vol + np.random.default_rng(0).normal(0, 10, vol.shape)
    tifffile.imwrite(path, vol.clip(0, 4095).astype(np.uint16), imagej=True, metadata={"axes": "ZYX"})
    return n


def test_flat_touching_nuclei_are_split(tmp_path, monkeypatch):
    from benchanalyst.assays import ihc3d
    p = tmp_path / "flat.tif"
    n = _flat_nuclei_stack(p)

    def run(tag):
        s = Ihc3dSession(ArtifactStore(tmp_path / tag))
        s.figures = False
        s.load([p], voxel_size_um=[0.5, 0.25, 0.25])
        return s.segment(nucleus_diameter_um=10)["stacks"][0]
    r = run("new")
    assert r["count"] == n and 1.6 <= r["seed_z_scale"] <= 2.4        # nuclei twice as wide as tall
    monkeypatch.setattr(ihc3d, "ASPECT_MIN", 99.0)                    # the old seeds: voxel anisotropy only
    old = run("old")
    assert old["count"] < n and old["seed_z_scale"] == 1.0


# ------------------------------------------------------------------ P1-9: writers reshape with tablecols
def test_ihc_write_tables_rename_round_and_const(dab_tiles, tmp_path):
    import json

    import pandas as pd

    import benchanalyst.tools_ihc
    import benchanalyst.tools_ihc3d  # noqa: F401
    from benchanalyst import tools as T
    ws = T.Workspace(dab_tiles, tmp_path / "run")
    assert not T.execute(ws, "ihc_load", {"modality": "brightfield", "pixel_size_um": 0.5})[1]
    txt, err = T.execute(ws, "ihc_count_objects", {"channel": "dab", "object_type": "plaque",
                                                   "second_chromogen": "blue"})
    assert not err, txt
    txt, err = T.execute(ws, "ihc_write_table", {
        "filename": "plaques.csv", "what": "images",
        "columns": json.dumps([{"tile": "IMAGE"}, {"plaques": "dab_objects_count"},
                               "dab_objects_threshold|round:2", {"stain": "const:6E10-DAB"}])})
    assert not err, txt
    df = pd.read_csv(ws.out_dir / "plaques.csv")
    assert list(df.columns) == ["tile", "plaques", "dab_objects_threshold", "stain"]
    assert dict(zip(df.tile, df.plaques)) == {"free_0": 0, "free_1": 0, "plaque_0": 4, "plaque_1": 4}
    assert (df.stain == "6E10-DAB").all() and df.dab_objects_threshold.round(2).equals(df.dab_objects_threshold)
    txt, err = T.execute(ws, "ihc_write_table", {"filename": "x.csv", "columns": ["no_such_column"]})
    assert err and "unknown fields" in txt and "Rename with" in txt


def test_ihc3d_write_table_uses_tablecols(tmp_path):
    import pandas as pd

    import benchanalyst.tools_ihc3d  # noqa: F401
    from benchanalyst import tools as T
    d = tmp_path / "st"
    d.mkdir()
    _flat_nuclei_stack(d / "flat.tif")
    ws = T.Workspace(d, tmp_path / "run")
    assert not T.execute(ws, "ihc3d_load", {"voxel_size_um": [0.5, 0.25, 0.25]})[1]
    assert not T.execute(ws, "ihc3d_segment", {"nucleus_diameter_um": 10})[1]
    txt, err = T.execute(ws, "ihc3d_write_table", {"filename": "n.csv", "what": "objects",
                                                   "columns": [{"Nucleus": "LABEL"}, "volume_um3|round:0"]})
    assert not err, txt
    df = pd.read_csv(ws.out_dir / "n.csv")
    assert list(df.columns) == ["Nucleus", "volume_um3"] and len(df) == 9
    assert (df.volume_um3 == df.volume_um3.round(0)).all()
