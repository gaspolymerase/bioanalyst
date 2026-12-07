"""ihc_split_channels, ihc_count_objects and ihc_measure_objects on synthetic images with known objects
(benchanalyst/synth_ihc_objects.py): counts, objects per cell, areas, CTCF ranking, the exported channel files,
replay, the tool wrappers (JSON-text arguments), the summary/table/methods integration and the findings."""

import json

import numpy as np
import pandas as pd
import pytest
import tifffile
from scipy.spatial import cKDTree
from scipy.stats import spearmanr

import benchanalyst.tools_ihc  # noqa: F401  (registers the ihc_ tools)
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.ihc import IhcError, IhcSession, find_images, replay
from benchanalyst.assays.ihc_objects import objects_methods_text
from benchanalyst.synth_ihc_objects import make_bf_blobs, make_fluor_puncta


@pytest.fixture(scope="module", params=[False, True], ids=["separated", "touching"])
def fluor(request, tmp_path_factory):
    d = tmp_path_factory.mktemp("fl") / "imgs"
    return d, make_fluor_puncta(d, seed=1, n_images=2, touching=request.param)


@pytest.fixture(scope="module", params=[False, True], ids=["separated", "touching"])
def blobs(request, tmp_path_factory):
    d = tmp_path_factory.mktemp("bf") / "imgs"
    return d, make_bf_blobs(d, seed=2, n_images=2, touching=request.param)


def _session(d, tmp, figures=False, **load):
    s = IhcSession(ArtifactStore(tmp))
    s.figures = figures
    s.load(find_images(d), **load)
    return s


def _match(df, truth, tol):
    """Indices of measured objects matched to the nearest true object within tol px, and the matched truth rows."""
    dd, ii = cKDTree(truth[["cy", "cx"]].to_numpy()).query(df[["y", "x"]].to_numpy())
    ok = dd < tol
    return ok, truth.iloc[ii[ok]].reset_index(drop=True)


# ------------------------------------------------------------------ counting
def test_log_counts_spots_and_spots_per_cell(fluor, tmp_path):
    d, t = fluor
    s = _session(d, tmp_path / "run")
    seg = s.segment(channel="DAPI")
    ti = t["images"].set_index("image")
    for r in seg["images"]:
        assert r["count"] == ti.loc[r["image"], "n_nuclei"]
    res = s.count_objects("SPOTS", method="log", diameter_px=3.4)
    for r in res["images"]:
        truth = ti.loc[r["image"], "n_puncta_total"]
        assert abs(r["count"] - truth) <= 0.05 * truth, (r["count"], truth)
        assert s.store.get(f"ihc/{r['image']}/spots_spots/count").value == r["count"]
        assert r["density_per_mm2"] == pytest.approx(r["count"] / (512 * 512 * 0.325 ** 2 / 1e6), rel=1e-3)
    res = s.count_objects("SPOTS", method="log", diameter_px=3.4, within="cells", name="puncta")
    for r in res["images"]:
        n = r["image"]
        to = t["objects"][t["objects"].image == n]
        assert abs(r["count"] - ti.loc[n, "n_puncta_in_nuclei"]) <= 0.05 * ti.loc[n, "n_puncta_in_nuclei"]
        assert r["objects_outside_cells"] >= ti.loc[n, "n_puncta_outside"] - 2
        assert r["per_cell"]["mean"] == pytest.approx(to.n_puncta.mean(), rel=0.05)
        assert r["per_cell"]["pct_with_any"] == pytest.approx(100 * (to.n_puncta > 0).mean(), abs=7)
        # per nucleus: the nucleus under each true centre has the true number of puncta
        per = pd.read_csv(s.store.run_dir / s.store.get(f"ihc/{n}/puncta/per_cell").path).set_index("label")
        lab = s.seg[n]["labels"]
        got = np.array([per.n_objects.get(lb, -1) for lb in lab[to.cy.round().astype(int), to.cx.round().astype(int)]])
        assert np.mean(got == to.n_puncta.to_numpy()) >= 0.9
        assert s.store.get(f"ihc/{n}/puncta/per_cell_mean").value == pytest.approx(r["per_cell"]["mean"])


def test_threshold_counts_dab_blobs_and_their_areas(blobs, tmp_path):
    d, t = blobs
    s = _session(d, tmp_path / "run")
    res = s.count_objects("dab")                     # method 'threshold', auto (Otsu) threshold, auto diameter
    ti = t["images"].set_index("image")
    for r in res["images"]:
        truth = ti.loc[r["image"], "n_blobs"]
        assert abs(r["count"] - truth) <= 0.05 * truth
        assert r["size_um2_p10_p50_p90"][1] == pytest.approx(ti.loc[r["image"], "median_area_px"] * 0.25, rel=0.05)
    m = s.measure_objects("dab_objects")
    for n in s.images:
        df = s.measured["dab_objects"]["images"][n]["df"]
        ok, tm = _match(df, t["objects"][t["objects"].image == n], 3)
        assert ok.mean() >= 0.95
        err = df.area_um2.to_numpy()[ok] / tm.area_um2.to_numpy() - 1
        assert abs(np.median(err)) < 0.05
        assert np.median(df.circularity) > 0.85 and np.median(df.solidity) > 0.9
        # Feret ~ the disc diameter
        assert np.median(df.feret_max_um.to_numpy()[ok] / (2 * tm.radius_px.to_numpy() * 0.5)) == pytest.approx(1, abs=0.1)
    r0 = m["images"][0]
    assert r0["intensity_units"].startswith("optical density")
    assert set(r0["intensity"]) == {"hematoxylin", "eosin", "dab"}
    assert r0["intensity"]["dab"]["mean"]["p50"] > 0.3   # blobs were drawn at 0.5-0.8 OD


def test_nucleus_areas_and_ctcf_ranks_the_known_intensities(fluor, tmp_path):
    d, t = fluor
    s = _session(d, tmp_path / "run")
    s.count_objects("DAPI", method="threshold", name="dapi_blobs")
    s.measure_objects("dapi_blobs", channels='["MARKER"]')       # JSON text accepted
    for n in s.images:
        df = s.measured["dapi_blobs"]["images"][n]["df"]
        ok, tm = _match(df, t["objects"][t["objects"].image == n], 5)
        assert ok.mean() >= 0.95
        err = df.area_px.to_numpy()[ok] / tm.area_px.to_numpy() - 1
        assert abs(np.median(err)) < 0.05
        ctcf = df.MARKER_ctcf.to_numpy()[ok] if "MARKER_ctcf" in df else df.marker_ctcf.to_numpy()[ok]
        assert spearmanr(ctcf, tm.marker_integrated)[0] > 0.98
        assert np.median(ctcf / tm.marker_integrated) == pytest.approx(1, abs=0.06)
        assert "dapi_ctcf" not in df                  # only the channel asked for
    # segmented nuclei: CTCF still ranks the levels; background is stated; nothing saturated
    s.segment(channel="DAPI")
    m = s.measure_objects("nuclei", background="ring")
    for n in s.images:
        df = s.measured["nuclei"]["images"][n]["df"]
        ok, tm = _match(df, t["objects"][t["objects"].image == n], 5)
        assert spearmanr(df.marker_ctcf.to_numpy()[ok], tm.marker_integrated)[0] > 0.98
        assert not df.saturated.any()
    assert m["images"][0]["intensity_units"] == "raw camera counts"
    assert "ring" in m["images"][0]["background_how"]


# ------------------------------------------------------------------ split channels
def test_split_channels_fluorescence_writes_raw_planes(fluor, tmp_path):
    d, _ = fluor
    s = _session(d, tmp_path / "run")
    res = s.split_channels()
    df = pd.read_csv(s.store.run_dir / s.store.get("ihc/channels/files").path)
    assert res["files_written"] == len(df) == 2 * 3 * 2          # 2 images x 3 channels x (raw + preview)
    for n, img in s.images.items():
        for i, ch in enumerate(img.channels):
            row = df[(df.image == n) & (df.channel == ch) & (df.kind == "raw")].iloc[0]
            a = tifffile.imread(s.store.run_dir / row.path)
            assert a.dtype == np.uint16 and np.array_equal(a, img.arr[..., i])
            assert row["max"] == a.max()
            pv = df[(df.image == n) & (df.channel == ch) & (df.kind == "preview")].iloc[0]
            assert pv["dtype"] == "uint8" and "percentile" in pv["stretch"]
    assert s.recipe()["ops"][-1]["op"] == "split_channels"


def test_split_channels_brightfield_stain_planes_reconstruct_the_rgb(blobs, tmp_path):
    from skimage.io import imread
    d, _ = blobs
    s = _session(d, tmp_path / "run")
    s.split_channels(images=json.dumps([next(iter(s.images))]))
    df = pd.read_csv(s.store.run_dir / s.store.get("ihc/channels/files").path)
    n = df.image.iloc[0]
    img = s.images[n]
    od = {st: tifffile.imread(s.store.run_dir / df[(df.channel == st) & (df.kind == "od")].path.iloc[0])
          for st in ("hematoxylin", "eosin", "dab")}
    assert all(a.dtype == np.float32 for a in od.values())
    st = np.stack([od[k] for k in s.stain_names], -1)
    rgb = img.background[None, None, :] * 10 ** -(st @ s.stain_m)
    # exact up to the clipping of negative concentrations (noise along an absent stain, e.g. eosin here, and
    # pixels brighter than the glass), which is of the order of the pixel noise (~4 grey levels)
    diff = rgb - img.arr.astype(float)
    assert np.median(np.abs(diff)) < 1.5 and np.quantile(np.abs(diff), 0.95) < 8 and abs(diff.mean()) < 1.5
    assert np.corrcoef(rgb.ravel(), img.arr.ravel())[0, 1] > 0.99
    prev = imread(s.store.run_dir / df[(df.channel == "dab") & (df.kind == "preview")].path.iloc[0])
    assert prev.shape == img.arr.shape and prev.dtype == np.uint8
    # DAB alone: brown, i.e. blue absorbed most (lowest blue where DAB is strong)
    strong = od["dab"] > 0.5
    assert prev[strong][:, 2].mean() < prev[strong][:, 0].mean()


def test_split_channels_refuses_grayscale(tmp_path):
    d = tmp_path / "g"
    d.mkdir()
    rng = np.random.default_rng(0)
    tifffile.imwrite(d / "g1.tif", np.clip(rng.normal(220, 5, (64, 64)), 0, 255).astype(np.uint8))
    s = _session(d, tmp_path / "run")
    assert s.images["g1"].modality == "grayscale"
    with pytest.raises(IhcError, match="grayscale"):
        s.split_channels()


# ------------------------------------------------------------------ findings and refusals
def test_findings_and_refusals(blobs, tmp_path):
    d, _ = blobs
    s = _session(d, tmp_path / "run")
    with pytest.raises(IhcError, match="diameter"):
        s.count_objects("dab", method="log")
    with pytest.raises(IhcError, match="ihc_segment"):
        s.count_objects("dab", within="cells")
    with pytest.raises(IhcError, match="reserved"):
        s.count_objects("dab", name="nuclei")
    with pytest.raises(IhcError, match="unknown objects"):
        s.measure_objects("plaques")
    # a max size below most blobs: they are removed / at the limit -> finding, carried by verify()
    s.count_objects("dab", max_size_um2=40, name="small_dab")
    assert "ihc.objects_at_size_limit" in {f.code for f in s.verify()}
    # no pixel size: counts, no density, a finding
    nd = tmp_path / "nops"
    nd.mkdir()
    p = next(iter(s.images.values())).path
    tifffile.imwrite(nd / p.name, tifffile.imread(p), photometric="rgb")
    s2 = _session(nd, tmp_path / "run2")
    r = s2.count_objects("dab", diameter_px=20)["images"][0]
    assert r["density_per_mm2"] is None and r["count"] > 30 and "size_px2_p10_p50_p90" in r
    assert "ihc.objects_no_pixel_size" in {f.code for f in s2.findings}


def test_dense_spots_are_flagged(tmp_path):
    d = tmp_path / "dense"
    make_fluor_puncta(d, seed=3, n_images=1, max_puncta=24, dense=True)
    s = _session(d, tmp_path / "run")
    s.count_objects("SPOTS", method="log", diameter_px=3.4)
    assert "ihc.objects_dense" in {f.code for f in s.findings}


# ------------------------------------------------------------------ replay, summary, tools, methods
def test_replay_reproduces_counts_and_measurements(fluor, tmp_path):
    d, _ = fluor
    s = _session(d, tmp_path / "run")
    s.segment(channel="DAPI")
    s.cell_intensities()
    s.count_objects("SPOTS", method="log", diameter_px=3.4, within="cells", name="puncta", threshold="auto_batch")
    s.measure_objects("cells", channels=["MARKER"])
    s.split_channels(previews=False)
    r = replay(s.recipe(), find_images(d), ArtifactStore(tmp_path / "rep"))
    for n in s.images:
        for aid in (f"ihc/{n}/puncta/count", f"ihc/{n}/puncta/per_cell_mean", f"ihc/{n}/cells/measure/count",
                    f"ihc/{n}/cells/measure/MARKER/ctcf_median".replace("MARKER", "marker")):
            assert r.store.get(aid).value == pytest.approx(s.store.get(aid).value), aid
    assert r.store.get("ihc/channels/files") is not None


def test_tools_accept_json_text_and_feed_summary_tables_and_methods(fluor, tmp_path):
    d, t = fluor
    ws = T.Workspace(d, tmp_path / "run")
    names = sorted(t["images"].image)

    def run(name, args):
        out, err = T.execute(ws, name, args)
        assert not err, out
        return json.loads(out)

    run("ihc_load", {})
    ws.assays["ihc"].figures = False
    run("ihc_segment", {"channel": "DAPI"})
    run("ihc_split_channels", {"images": json.dumps(names[:1]), "previews": False})
    r = run("ihc_count_objects", {"channel": "SPOTS", "method": "log", "diameter_px": "3.4", "within": "cells",
                                  "name": "puncta", "images": json.dumps(names)})
    assert len(r["images"]) == 2 and "findings" in r
    r = run("ihc_measure_objects", {"objects": "nuclei", "channels": '["MARKER", "DAPI"]'})
    assert r["images"][0]["intensity"].keys() == {"marker", "dapi"}
    summ = run("ihc_summarize", {})
    smp = summ["samples"][0]
    for col in ("puncta_count", "puncta_density_per_mm2", "puncta_per_cell_mean", "puncta_pct_cells_with_any",
                "nuclei_area_um2_median", "nuclei_marker_ctcf_median"):
        assert col in smp, col
    s0 = smp["sample"]
    assert ws.store.get(f"ihc/sample/{s0}/puncta/per_cell_mean").value == pytest.approx(smp["puncta_per_cell_mean"])
    assert ws.store.get(f"ihc/sample/{s0}/nuclei/measure/marker/ctcf_median") is not None
    out = run("ihc_write_table", {"filename": "nuclei.csv", "what": "objects",
                                  "columns": json.dumps({"nucleus": "label", "area": "area_um2",
                                                         "ctcf_marker": "marker_ctcf"})})
    df = pd.read_csv(ws.out_dir / "nuclei.csv")
    assert list(df.columns) == ["nucleus", "area", "ctcf_marker"] and out["rows"] == 60
    out = run("ihc_write_table", {"filename": "puncta.csv", "what": "objects", "objects": "puncta"})
    assert "cell" in out["columns"] and out["rows"] == sum(
        ws.store.get(f"ihc/{n}/puncta/count").value for n in names)
    imgs = run("ihc_write_table", {"filename": "images.csv", "what": "images"})
    assert "puncta_per_cell_mean" in imgs["columns"]
    txt = objects_methods_text(ws.assays["ihc"].recipe()["ops"])
    assert "Laplacian-of-Gaussian" in txt and "CTCF" in txt and "exported" in txt


def test_existing_objects_table_unchanged_without_new_ops(blobs, tmp_path):
    d, _ = blobs
    s = _session(d, tmp_path / "run")
    s.segment()
    s.positive_cells()
    df = s.objects_table()
    assert "population" in df.columns and "positive" in df.columns
    assert "objects" not in df.columns
