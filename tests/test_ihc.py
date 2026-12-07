import json

import numpy as np
import pandas as pd
import pytest

import benchanalyst.tools_ihc  # noqa: F401  (registers the ihc_ tools)
from benchanalyst import agent
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.ihc import IhcError, IhcSession, find_images, replay
from benchanalyst.synth_ihc import make_images, truth_path
from conftest import ScriptedClient


@pytest.fixture(scope="module")
def clean_set(tmp_path_factory):
    d = tmp_path_factory.mktemp("ihc") / "clean"
    truth = make_images(d, seed=11, n_images=6)
    return d, truth.set_index("image")


@pytest.fixture(scope="module")
def planted_set(tmp_path_factory):
    d = tmp_path_factory.mktemp("ihc") / "planted"
    truth = make_images(d, seed=5, n_images=6, plant=("blur", "duplicate", "saturate", "no_tissue"))
    return d, truth.set_index("image")


def _session(d, tmp, figures=False, **load):
    s = IhcSession(ArtifactStore(tmp))
    s.figures = figures
    s.load(find_images(d), **load)
    return s


def test_counts_positives_and_area_match_truth(clean_set, tmp_path):
    d, truth = clean_set
    s = _session(d, tmp_path / "run")
    q = s.qc()
    assert all(r["tissue_fraction"] > 0.5 for r in q["images"])
    seg = {r["image"]: r for r in s.segment(nucleus_diameter_um=7.5)["images"]}
    pos = {r["image"]: r for r in s.positive_cells(marker_channel="DAB")["images"]}
    area = {r["image"]: r for r in s.stained_area(channel="DAB")["images"]}
    for img, t in truth.iterrows():
        assert abs(seg[img]["count"] / t.n_nuclei - 1) < 0.10, (img, seg[img]["count"], t.n_nuclei)
        assert abs(pos[img]["pct_positive"] - t.pct_positive) < 5, (img, pos[img], t.pct_positive)
        assert abs(area[img]["area_pct"] - t.dab_area_pct) < 2.0, (img, area[img]["area_pct"], t.dab_area_pct)
        assert abs(pos[img]["density_per_mm2"] / t.positive_per_mm2 - 1) < 0.10
        assert s.store.get(f"ihc/{img}/dab_pos/pct_of_nuclei").value == pytest.approx(pos[img]["pct_positive"], abs=0.01)
        assert s.store.get(f"ihc/{img}/dab/area_pct") is not None
    codes = {f.code for f in s.verify()}
    assert not codes & {"ihc.out_of_focus", "ihc.saturated", "ihc.mostly_background", "ihc.duplicate_image",
                        "ihc.segmentation_failed", "ihc.threshold_inconsistent"}, codes
    res = s.summarize()
    assert {r["sample"] for r in res["samples"]} == set(truth["sample"])
    for smp, g in truth.groupby("sample"):
        a = s.store.get(f"ihc/sample/{smp}/dab_pos/pct_of_nuclei").value
        assert abs(a - g.pct_positive.mean()) < 5
        assert s.store.get(f"ihc/sample/{smp}/n_images").value == len(g)
        assert s.store.get(f"ihc/sample/{smp}/dab_pos/density_per_mm2") is not None


def test_planted_problems_are_flagged(planted_set, tmp_path):
    d, truth = planted_set
    s = _session(d, tmp_path / "run")
    s.qc()
    s.segment()
    s.positive_cells()
    found = {}
    for f in s.verify():
        for n in f.samples:
            found.setdefault(n, set()).add(f.code)
    by = {p: list(truth.index[truth.planted == p]) for p in ("blur", "saturate", "no_tissue", "duplicate")}
    assert "ihc.out_of_focus" in found[by["blur"][0]]
    assert "ihc.saturated" in found[by["saturate"][0]]
    assert "ihc.mostly_background" in found[by["no_tissue"][0]]
    dup, src = by["duplicate"][0], truth.loc[by["duplicate"][0], "duplicate_of"]
    assert "ihc.duplicate_image" in found[dup] and "ihc.duplicate_image" in found[src]
    assert "ihc.failed_qc_included" in found[by["blur"][0]]
    clean = [n for n in truth.index if not truth.loc[n, "planted"] and n != src]
    for n in clean:
        assert not found.get(n, set()) & {"ihc.out_of_focus", "ihc.saturated", "ihc.mostly_background"}, (n, found[n])


def test_pixel_size_magnification_and_density(tmp_path):
    d = tmp_path / "nops"
    make_images(d, seed=3, n_images=3, n_samples=3, plant=("no_pixel_size",))
    s = _session(d, tmp_path / "r1")
    s.segment(nucleus_diameter_px=15)
    s.positive_cells()
    codes = {f.code for f in s.verify()}
    assert {"ihc.no_pixel_size", "ihc.density_unavailable", "ihc.single_image_sample"} <= codes
    assert not [a for a in s.store.items if a.endswith("density_per_mm2")]
    with pytest.raises(IhcError, match="pixel size"):
        s.segment(nucleus_diameter_um=7.5)
    s2 = _session(d, tmp_path / "r2", pixel_size_um=0.5)
    s2.segment(nucleus_diameter_um=7.5)
    r = s2.positive_cells()
    assert all(x["density_per_mm2"] > 0 for x in r["images"])
    assert "ihc.density_unavailable" not in {f.code for f in s2.verify()}

    m = tmp_path / "mag"
    make_images(m, seed=4, n_images=3, plant=("magnification",))
    s3 = _session(m, tmp_path / "r3")
    assert "ihc.magnification_mismatch" in {f.code for f in s3.findings}


def test_inconsistent_thresholds_unreadable_grayscale_and_channels(clean_set, tmp_path):
    import shutil
    from skimage.io import imsave
    d0, truth = clean_set
    d = tmp_path / "mixed"
    shutil.copytree(d0, d)
    names = list(truth.index)
    rgb = __import__("tifffile").imread(d / f"{names[0]}.tif")
    imsave(d / "gray_slide.png", rgb.mean(axis=-1).astype(np.uint8), check_contrast=False)
    (d / "broken.tif").write_bytes(b"not a tiff at all")
    s = _session(d, tmp_path / "run", sample_map={"gray_slide.png": "G"})
    codes = {f.code: f for f in s.findings}
    assert "broken.tif" in codes["ihc.unreadable_file"].samples
    assert codes["ihc.grayscale_image"].samples == ["gray_slide"]
    with pytest.raises(IhcError, match="grayscale"):
        s.segment(channel="hematoxylin", images=["gray_slide"])
    with pytest.raises(IhcError, match="channels are"):
        s.positive_cells(marker_channel="GFP", images=names[:1])
    s.segment(images=names[:2], nucleus_diameter_um=7.5)
    s.positive_cells(threshold=0.12, images=names[:1])
    s.positive_cells(threshold=0.45, images=names[1:2])
    f = [x for x in s.verify() if x.code == "ihc.threshold_inconsistent"]
    assert f and f[0].evidence["what"] == "dab_pos"


def test_fluorescence_two_channel(tmp_path):
    import tifffile
    rng = np.random.default_rng(0)
    d = tmp_path / "fluo"
    d.mkdir()
    yy, xx = np.mgrid[0:256, 0:256]
    truth = []
    for k in range(2):
        dapi = np.zeros((256, 256))
        mark = np.zeros((256, 256))
        centers = []
        while len(centers) < 60:
            c = rng.uniform(10, 246, 2)
            if all(np.hypot(*(c - o)) > 18 for o in centers):
                centers.append(c)
        pos = rng.random(60) < (0.3 if k == 0 else 0.6)
        for c, p in zip(centers, pos):
            disk = np.hypot(yy - c[0], xx - c[1]) < 6
            dapi[disk] = 0.6
            if p:
                mark[disk] = 0.5
        img = np.stack([dapi, mark]) + rng.normal(0.03, 0.01, (2, 256, 256))
        tifffile.imwrite(d / f"F{k}_roi1.tif", (np.clip(img, 0, 1) * 65535).astype(np.uint16),
                         imagej=True, resolution=(2.0, 2.0), metadata={"unit": "um", "axes": "CYX"})
        truth.append(int(pos.sum()))
    s = _session(d, tmp_path / "run", channel_names=["DAPI", "NeuN"])
    desc = s.describe()
    assert {r["modality"] for r in desc["images"]} == {"fluorescence"}
    assert desc["images"][0]["pixel_size_um"] == pytest.approx(0.5)
    seg = s.segment(channel="DAPI", nucleus_diameter_um=6)
    assert [r["count"] for r in seg["images"]] == [60, 60]
    r = s.positive_cells(marker_channel="NeuN")
    assert [x["positive"] for x in r["images"]] == truth
    assert r["population"] == "neun_pos"


def test_agent_run_end_to_end_and_replay(planted_set, tmp_path):
    d, truth = planted_set
    blur = truth.index[truth.planted == "blur"][0]
    sat = truth.index[truth.planted == "saturate"][0]
    notis = truth.index[truth.planted == "no_tissue"][0]
    dup = truth.index[truth.planted == "duplicate"][0]
    drop = [blur, sat, notis, dup]
    good = [n for n in truth.index if n not in drop]
    smp = truth.loc[good[0], "sample"]

    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "image excluded or reported with a caveat"})
                for f in res["open_findings"]] or [("list_artifacts", {"prefix": "ihc/sample"})]

    report = (f"Nuclei were segmented on hematoxylin and called NeuN-positive on DAB. Donor {smp} had "
              f"[[ihc/sample/{smp}/dab_pos/pct_of_nuclei]] positive nuclei, "
              f"[[ihc/sample/{smp}/dab_pos/density_per_mm2]] positive cells, and DAB covered "
              f"[[ihc/sample/{smp}/dab/area_pct]] of the tissue. Image {good[0]}: "
              f"[[ihc/{good[0]}/nuclei/count]] nuclei, [[ihc/{good[0]}/dab_pos/count]] positive.")
    steps = [
        [("read_file", {"name": "task.md"})],
        [("ihc_load", {})],
        [("ihc_qc", {})],
        [("ihc_segment", {"nucleus_diameter_um": 7.5})],
        [("ihc_positive_cells", {"marker_channel": "DAB", "threshold": "auto"}),
         ("ihc_stained_area", {"channel": "DAB"})],
        [("exclude_samples", {"samples": drop, "reason": "failed image QC or duplicate"})],
        [("ihc_summarize", {})],
        [("ihc_write_table", {"filename": "ihc_images.csv", "what": "images"}),
         ("ihc_write_table", {"filename": "ihc_samples.csv", "what": "samples"})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": report})],
    ]
    out = tmp_path / "run"
    meta = agent.analyze(d, out, AgentConfig(max_turns=20), client=ScriptedClient(steps))
    assert meta["finished"], meta
    assert meta["tool_errors"] == 0
    imgs = pd.read_csv(out / "ihc_images.csv").set_index("image")
    for n in good:
        assert abs(imgs.loc[n, "nuclei_count"] / truth.loc[n, "n_nuclei"] - 1) < 0.10
        assert abs(imgs.loc[n, "dab_pos_pct_of_nuclei"] - truth.loc[n, "pct_positive"]) < 5
    assert imgs.loc[drop, "nuclei_count"].isna().all()
    samples = pd.read_csv(out / "ihc_samples.csv").set_index("sample")
    assert samples.loc[smp, "n_images"] == sum(truth.loc[good, "sample"] == smp)
    rep = (out / "report.md").read_text()
    assert "[[" not in rep and "ihc.duplicate_image" in rep and "ihc.out_of_focus" in rep
    figs = [x for x in json.loads((out / "artifacts.json").read_text()) if x["kind"] == "figure"]
    assert any(x["id"] == f"ihc/{good[0]}/fig/dab_pos" for x in figs)

    # replay the recorded recipe without the model: same numbers
    recipe = json.loads((out / "recipe.json").read_text())["assays"]["ihc"]
    rs = replay(recipe, find_images(d), ArtifactStore(tmp_path / "rep"))
    a = {x["id"]: x["value"] for x in json.loads((out / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("ihc/")}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep" / "artifacts.json").read_text())
         if x["kind"] == "number"}
    assert a == b
    assert rs.store.get(f"ihc/{good[0]}/nuclei/count").value == imgs.loc[good[0], "nuclei_count"]
    assert truth_path(d).exists() and not (d / truth_path(d).name).exists()

    # and through the exported reproduce.py, as a user would run it
    import subprocess
    import sys
    r = subprocess.run([sys.executable, str(out / "reproduce.py"), str(d), str(tmp_path / "rep2")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    c = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep2" / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("ihc/")}
    assert c == a
