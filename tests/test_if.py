"""Immunofluorescence (multichannel) analysis in the image module: loading, per-cell intensities,
marker combinations, colocalization, fluorescence QC, and a scripted agent run with replay."""

import json

import numpy as np
import pandas as pd
import pytest

import benchanalyst.tools_ihc  # noqa: F401  (registers the ihc_ tools)
from benchanalyst import agent
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import ihc_fluor as fl
from benchanalyst.assays.ihc import IhcError, IhcSession, find_images, fluorescence_methods_text, replay
from benchanalyst.synth_if import TRUTH_EPS, make_if_images, truth_path
from conftest import ScriptedClient

CONTROLS = ["ctrl_GFP_only", "ctrl_RFP_only"]


@pytest.fixture(scope="module")
def clean_if(tmp_path_factory):
    d = tmp_path_factory.mktemp("if") / "clean"
    truth = make_if_images(d, seed=7, n_images=6)
    return d, truth.set_index("image")


@pytest.fixture(scope="module")
def planted_if(tmp_path_factory):
    d = tmp_path_factory.mktemp("if") / "planted"
    truth = make_if_images(d, seed=8, n_images=6,
                           plant=("saturated_channel", "bleed_through", "uneven_illumination", "blur"))
    return d, truth.set_index("image")


def _session(d, tmp, **load):
    s = IhcSession(ArtifactStore(tmp))
    s.figures = False
    s.load(find_images(d), **load)
    return s


def _fields(truth):
    return [n for n in truth.index if n not in CONTROLS]


def _found(findings):
    out = {}
    for f in findings:
        for n in f.samples:
            out.setdefault(n, set()).add(f.code)
    return out


def test_counts_combinations_and_colocalization_match_truth(clean_if, tmp_path):
    d, truth = clean_if
    fields = _fields(truth)
    s = _session(d, tmp_path / "run")
    desc = {r["image"]: r for r in s.describe()["images"]}
    assert set(desc) == set(truth.index)
    assert desc[fields[0]]["channels"] == ["dapi", "gfp", "rfp", "sum"]
    assert desc[fields[0]]["channel_source"] == "file" and desc[fields[0]]["bit_depth"] == 16
    assert desc[fields[0]]["pixel_size_um"] == pytest.approx(0.65)
    assert desc["ctrl_GFP_only"]["single_stain_control_for"] == "gfp"
    s.qc()
    seg = {r["image"]: r for r in s.segment(nucleus_diameter_um=9)["images"]}
    assert all(r["channel"] == "dapi" for r in seg.values())          # the nuclear stain by default
    ci = s.cell_intensities(ring_um=4, images=fields)
    assert all(r["ring_px"] == 6 for r in ci["images"])
    res = s.positive_combinations(["GFP", "RFP"], threshold="auto_batch", images=fields)
    co = {r["image"]: r for r in s.colocalization("GFP", "RFP", per_cell=True, images=fields)["images"]}
    co_fixed = {r["image"]: r for r in s.colocalization("GFP", "RFP", threshold=TRUTH_EPS, images=fields)["images"]}
    for r in res["images"]:
        n, t = r["image"], truth.loc[r["image"]]
        assert abs(seg[n]["count"] / t.n_cells - 1) < 0.03, (n, seg[n]["count"], t.n_cells)
        assert abs(r["markers"]["gfp"]["pct_of_cells"] - t.pct_gfp_pos) < 3, (n, r["markers"]["gfp"], t.pct_gfp_pos)
        assert abs(r["markers"]["rfp"]["pct_of_cells"] - t.pct_rfp_pos) < 3
        dp = r["combinations"]["gfp_pos_rfp_pos"]
        assert abs(dp["count"] - t.n_gfp_pos_rfp_pos) <= max(3, 0.05 * t.n_gfp_pos_rfp_pos), (n, dp, t.n_gfp_pos_rfp_pos)
        assert abs(r["combinations"]["gfp_pos_rfp_neg"]["count"] - t.n_gfp_pos_rfp_neg) <= max(3, 0.05 * t.n_gfp_pos_rfp_neg)
        assert abs(r["markers"]["gfp"]["density_per_mm2"] / t.gfp_pos_per_mm2 - 1) < 0.05
        # four combinations partition the cells
        assert sum(c["count"] for c in r["combinations"].values()) == r["cells"]
        assert s.store.get(f"ihc/{n}/gfp_pos_rfp_pos/pct_of_cells").value == pytest.approx(dp["pct_of_cells"], abs=0.01)
        assert s.store.get(f"ihc/{n}/gfp_pos_rfp_pos/pct_of_gfp_pos") is not None
        # colocalization: Pearson does not depend on thresholds; Manders does
        assert abs(co[n]["pearson"] - t.pearson_gfp_rfp) < 0.05, (n, co[n], t.pearson_gfp_rfp)
        assert abs(co[n]["manders_m1"] - t.manders_m1) < 0.08, (n, co[n], t.manders_m1)
        assert abs(co[n]["manders_m2"] - t.manders_m2) < 0.08, (n, co[n], t.manders_m2)
        assert abs(co_fixed[n]["manders_m1"] - t.manders_m1) < 0.05
        assert abs(co_fixed[n]["manders_m2"] - t.manders_m2) < 0.05
        assert co[n]["threshold_a"] > 0 and co[n]["saturated_pct_excluded"] < 0.5
        assert s.store.get(f"ihc/{n}/coloc/gfp_rfp/pearson").value == pytest.approx(co_fixed[n]["pearson"], abs=1e-4)
        assert co[n]["per_cell"]["cells"] == r["cells"]
        assert s.store.get(f"ihc/{n}/intensity/gfp/background").value > 0
    codes = {f.code for f in s.verify()}
    assert not codes & {"ihc.channel_saturated", "ihc.bleed_through", "ihc.uneven_illumination", "ihc.out_of_focus",
                        "ihc.low_signal", "ihc.segmentation_failed", "ihc.threshold_inconsistent",
                        "ihc.control_in_results", "ihc.channel_name_mismatch"}, codes
    assert "ihc.single_stain_controls" in codes
    # per-cell table: intensities per compartment and the calls
    cells = s.cells_table()
    assert {"gfp_cell_mean", "gfp_nucleus_integrated", "rfp_ring_mean", "gfp_pos", "phenotype"} <= set(cells.columns)
    # per sample, pooled and averaged
    s.summarize(excluded={c: "control" for c in CONTROLS})
    for smp, g in truth.loc[fields].groupby("sample"):
        pooled = s.store.get(f"ihc/sample/{smp}/gfp_pos_rfp_pos/pct_of_cells_pooled").value
        assert abs(pooled - 100 * g.n_gfp_pos_rfp_pos.sum() / g.n_cells.sum()) < 2
        assert s.store.get(f"ihc/sample/{smp}/coloc/gfp_rfp/pearson") is not None
    # a methods paragraph from the recipe
    txt = fluorescence_methods_text(s.recipe()["ops"])
    assert "Costes" in txt and "Manders" in txt and "percentile" in txt and "double-positive" in txt


def test_planted_fluorescence_problems_are_flagged(planted_if, tmp_path):
    d, truth = planted_if
    s = _session(d, tmp_path / "run")
    q = s.qc()
    s.segment(nucleus_diameter_um=9)
    s.cell_intensities(ring_um=4)
    s.positive_combinations(["GFP", "RFP"])
    s.colocalization("GFP", "RFP")
    found = _found(s.verify())
    by = {p: truth.index[truth.planted == p][0] for p in ("saturated_channel", "uneven_illumination", "blur")}
    assert "ihc.channel_saturated" in found[by["saturated_channel"]]
    assert "ihc.coloc_saturation" in found[by["saturated_channel"]]
    assert "ihc.uneven_illumination" in found[by["uneven_illumination"]]
    assert "ihc.out_of_focus" in found[by["blur"]]
    assert "ihc.bleed_through" in found["ctrl_GFP_only"]
    bleed = {(b["stained"], b["into"]): b for b in q["bleed_through"]}
    assert bleed[("gfp", "rfp")]["ratio"] == pytest.approx(0.35, abs=0.05)
    assert bleed[("rfp", "gfp")]["ratio"] < 0.05                     # no leak the other way
    assert "ihc.control_in_results" in found["ctrl_GFP_only"]
    clean = [n for n in _fields(truth) if not truth.loc[n, "planted"]]
    for n in clean:
        assert not found.get(n, set()) & {"ihc.channel_saturated", "ihc.uneven_illumination", "ihc.out_of_focus"}, \
            (n, found[n])


def test_without_controls_bleed_through_is_only_suspected(tmp_path):
    import tifffile
    # 35% bleed on top of real co-expression: without single-stained controls it cannot be told apart
    d = tmp_path / "noctrl"
    make_if_images(d, seed=9, n_images=3, n_samples=3, plant=("bleed_through",), controls=False)
    s = _session(d, tmp_path / "run")
    s.qc()
    assert not {"ihc.bleed_through", "ihc.bleed_through_suspected"} & {f.code for f in s.findings}
    # an RFP channel that is a copy of GFP is suspicious (info: it could still be true colocalization)
    e = tmp_path / "copy"
    e.mkdir()
    for k, src in enumerate(sorted(d.glob("*.ome.tif"))):
        a = tifffile.imread(src).astype(float)
        a[2] = 0.6 * a[1] + 0.4 * a[2].mean()
        tifffile.imwrite(e / f"F{k}.ome.tif", a.astype(np.uint16), photometric="minisblack",
                         metadata={"axes": "CYX", "Channel": {"Name": ["DAPI", "GFP", "RFP"]}})
    s2 = _session(e, tmp_path / "run2")
    s2.qc()
    f = [x for x in s2.findings if x.code == "ihc.bleed_through_suspected"]
    assert f and f[0].severity == "info" and "gfp->rfp" in f[0].evidence["pearson_r"]


def test_per_channel_files_low_signal_and_methods(tmp_path):
    d = tmp_path / "perch"
    truth = make_if_images(d, seed=4, n_images=3, n_samples=3, plant=("low_signal",), layout="per_channel",
                           controls=False).set_index("image")
    assert len(find_images(d)) == 9                         # three files per field
    s = _session(d, tmp_path / "run", sheet_text=(d / "task.md").read_text())
    desc = {r["image"]: r for r in s.describe()["images"]}
    assert set(desc) == set(truth.index)                    # stacked back into one image per field
    n0 = truth.index[0]
    assert desc[n0]["files"] == [f"{n0}_DAPI.tif", f"{n0}_GFP.tif", f"{n0}_RFP.tif"]
    assert desc[n0]["channels"][:3] == ["dapi", "gfp", "rfp"]
    assert desc[n0]["pixel_size_um"] == pytest.approx(0.65)
    s.qc()
    low = truth.index[truth.planted == "low_signal"][0]
    f = [x for x in s.findings if x.code == "ihc.low_signal"]
    assert f and f[0].samples == [low] and "rfp" in f[0].evidence["signal_to_background"]
    assert not [x for x in s.findings if x.code.startswith("ihc.channel_")]
    s.segment(nucleus_diameter_um=9)
    ci = s.cell_intensities(ring_um=4, background="rolling_ball")
    assert "rolling ball" in ci["images"][0]["background"]["method"]
    r = s.positive_combinations(["GFP", "RFP"], combinations=["GFP+ RFP+", "GFP+ RFP-"],
                                threshold='{"GFP": "auto_batch", "RFP": "auto"}')
    for x in r["images"]:
        assert set(x["combinations"]) == {"gfp_pos_rfp_pos", "gfp_pos_rfp_neg"}
        assert x["cells"] == truth.loc[x["image"], "n_cells"]
        assert x["markers"]["gfp"]["threshold_how"] == "isodata over all images"
        assert abs(x["markers"]["gfp"]["pct_of_cells"] - truth.loc[x["image"], "pct_gfp_pos"]) < 3
    txt = fluorescence_methods_text(s.recipe()["ops"])
    assert "rolling ball" in txt and "set once for all images" not in txt   # mixed per-marker thresholds
    assert "GFP: auto_batch" in txt


def test_twelve_bit_channels_last_and_channel_name_checks(tmp_path):
    d = tmp_path / "c12"
    truth = make_if_images(d, seed=2, n_images=3, n_samples=3, plant=("saturated_channel",), bits=12,
                           layout="channels_last", controls=False).set_index("image")
    sheet = (d / "task.md").read_text()
    s = _session(d, tmp_path / "r1", sheet_text=sheet)
    desc = s.describe()["images"][0]
    assert desc["bit_depth"] == 12 and "inferred" in desc["bit_depth_source"]
    assert desc["channels"][:3] == ["c0", "c1", "c2"]
    assert "ihc.channel_names_generic" in {f.code for f in s.findings}
    s.qc()
    sat = truth.index[truth.planted == "saturated_channel"][0]
    f = [x for x in s.findings if x.code == "ihc.channel_saturated"]
    assert f and f[0].samples == [sat] and "c1" in f[0].evidence["saturated_pct_of_signal"]

    s2 = _session(d, tmp_path / "r2", channel_names=["DAPI", "GFP", "RFP"], pixel_size_um=0.65, sheet_text=sheet)
    assert {f.code for f in s2.findings}.isdisjoint({"ihc.channel_names_generic", "ihc.channel_not_in_sheet",
                                                     "ihc.channel_name_mismatch"})
    s2.segment(nucleus_diameter_um=9)
    s2.cell_intensities(ring_um=4)
    r = s2.positive_combinations(["GFP", "RFP"])
    for x in r["images"]:
        assert abs(x["markers"]["gfp"]["pct_of_cells"] - truth.loc[x["image"], "pct_gfp_pos"]) < 3

    o = tmp_path / "ome"
    make_if_images(o, seed=2, n_images=2, n_samples=2, controls=False)
    s3 = _session(o, tmp_path / "r3", channel_names=["DAPI", "RFP", "GFP"])
    assert "ihc.channel_name_mismatch" in {f.code for f in s3.findings}
    s4 = _session(o, tmp_path / "r4", sheet_text="Channels: DAPI, GFP and Cy5 (Alexa Fluor 647).")
    f = [x for x in s4.findings if x.code == "ihc.channel_not_in_sheet"]
    assert f and "rfp" in next(iter(f[0].evidence["not_in_sheet"].values()))


def test_brightfield_untouched_by_fluorescence_tools(tmp_path):
    from benchanalyst.synth_ihc import make_images
    d = tmp_path / "bf"
    make_images(d, seed=3, n_images=2, n_samples=2)
    s = _session(d, tmp_path / "run")
    q = s.qc()
    assert all("channels" not in r for r in q["images"]) and "bleed_through" not in q
    assert all("bit_depth" not in r for r in s.describe()["images"])
    s.segment(nucleus_diameter_um=7.5)
    assert {r["channel"] for r in s.segment(nucleus_diameter_um=7.5)["images"]} == {"hematoxylin"}
    for call in (lambda: s.cell_intensities(), lambda: s.colocalization("hematoxylin", "dab"),
                 lambda: s.positive_combinations(["dab"])):
        with pytest.raises(IhcError, match="fluorescence"):
            call()
    load = next(o for o in s.recipe()["ops"] if o["op"] == "load")
    assert fluorescence_methods_text(s.recipe()["ops"]) == "" and load["modality"] == "auto"


def test_colocalization_helpers():
    rng = np.random.default_rng(0)
    a = np.r_[rng.normal(0, 0.01, 5000), rng.uniform(0.2, 0.6, 2000)]
    b = np.r_[rng.normal(0, 0.01, 5000), 0.8 * a[5000:] + rng.normal(0, 0.02, 2000)]
    ta, tb, info = fl.costes_threshold(a, b)
    # the highest threshold whose pixels below stop correlating: just under the signal (0.2)
    assert 0.03 < ta <= 0.21 and 0.03 < tb <= 0.21, info
    m1, m2 = fl.manders(a, b, 0.05, 0.05)
    assert m1 > 0.99 and m2 > 0.99
    assert fl.costes_threshold(a, -b)[0] is None              # anti-correlated: Costes does not apply
    assert fl.spectral_neighbours(["dapi", "gfp", "rfp", "cy5"]) == [("dapi", "gfp"), ("gfp", "rfp"), ("rfp", "cy5")]
    assert fl.split_channel_stem("img01_DAPI") == ("img01", "DAPI")
    assert fl.split_channel_stem("D01_roi1") is None
    assert fl.norm_channel("Alexa Fluor 488") == "af488"


def test_folder_modality_guess(clean_if, tmp_path):
    from benchanalyst.synth_ihc import make_images
    d, _ = clean_if
    assert fl.guess_image_modality(find_images(d)) == "fluorescence"
    b = tmp_path / "bf"
    make_images(b, seed=1, n_images=2, n_samples=2)
    assert fl.guess_image_modality(find_images(b)) == "brightfield"
    p = tmp_path / "perch"
    make_if_images(p, seed=1, n_images=1, n_samples=1, layout="per_channel", controls=False)
    assert fl.guess_image_modality(find_images(p)) == "fluorescence"


def test_agent_run_end_to_end_and_replay(tmp_path):
    d = tmp_path / "task"
    truth = make_if_images(d, seed=12, n_images=4, n_samples=2,
                           plant=("saturated_channel", "uneven_illumination")).set_index("image")
    sat = truth.index[truth.planted == "saturated_channel"][0]
    drop = CONTROLS + [sat]
    good = [n for n in _fields(truth) if n not in drop]
    smp = truth.loc[good[0], "sample"]

    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "image excluded or reported with a caveat"})
                for f in res["open_findings"]] or [("list_artifacts", {"prefix": "ihc/sample"})]

    cols = {"image": "image", "sample": "sample", "cells": "cells_count", "gfp_pos_pct": "gfp_pos_pct_of_cells",
            "rfp_pos_pct": "rfp_pos_pct_of_cells", "double_pos_count": "gfp_pos_rfp_pos_count",
            "double_pos_pct": "gfp_pos_rfp_pos_pct_of_cells", "pearson_r": "coloc_gfp_rfp_pearson",
            "manders_m1": "coloc_gfp_rfp_manders_m1", "manders_m2": "coloc_gfp_rfp_manders_m2"}
    report = (f"Nuclei were segmented on DAPI and cells defined as nuclei expanded by 4 um. In {good[0]}, "
              f"[[ihc/{good[0]}/gfp_pos_rfp_pos/count]] of [[ihc/{good[0]}/cells/count]] cells were GFP+ RFP+ "
              f"([[ihc/{good[0]}/gfp_pos_rfp_pos/pct_of_cells]]); GFP and RFP colocalized with Pearson's r "
              f"[[ihc/{good[0]}/coloc/gfp_rfp/pearson]] and Manders' M1 [[ihc/{good[0]}/coloc/gfp_rfp/manders_m1]]. "
              f"Well {smp}: [[ihc/sample/{smp}/gfp_pos_rfp_pos/pct_of_cells_pooled]] double-positive.")
    steps = [
        [("read_file", {"name": "task.md"})],
        [("ihc_load", {})],
        [("ihc_qc", {})],
        [("ihc_segment", {"nucleus_diameter_um": 9})],
        [("ihc_cell_intensities", {"ring_um": 4})],
        [("ihc_positive_combinations", {"markers": ["GFP", "RFP"], "threshold": "auto"}),
         ("ihc_colocalization", {"channel_a": "GFP", "channel_b": "RFP", "per_cell": True})],
        [("exclude_samples", {"samples": drop, "reason": "single-stained controls / saturated GFP"})],
        [("ihc_summarize", {})],
        [("ihc_write_table", {"filename": "if_fields.csv", "what": "images", "columns": cols}),
         ("ihc_write_table", {"filename": "if_cells.csv", "what": "cells"})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": report})],
    ]
    out = tmp_path / "run"
    meta = agent.analyze(d, out, AgentConfig(max_turns=20), client=ScriptedClient(steps))
    assert meta["finished"], meta
    assert meta["tool_errors"] == 0
    df = pd.read_csv(out / "if_fields.csv").set_index("image")
    assert list(df.columns[:9]) == list(cols)[1:]
    for n in good:
        t = truth.loc[n]
        assert df.loc[n, "cells"] == pytest.approx(t.n_cells, rel=0.03)
        assert abs(df.loc[n, "double_pos_pct"] - 100 * t.n_gfp_pos_rfp_pos / t.n_cells) < 3
        assert abs(df.loc[n, "pearson_r"] - t.pearson_gfp_rfp) < 0.05
    assert df.loc[drop, "cells"].isna().all()
    cells = pd.read_csv(out / "if_cells.csv")
    assert set(cells["image"]) == set(good) and "phenotype" in cells
    rep = (out / "report.md").read_text()
    assert "[[" not in rep and "ihc.channel_saturated" in rep and "ihc.uneven_illumination" in rep

    # replay the recorded recipe without the model: the same numbers
    recipe = json.loads((out / "recipe.json").read_text())["assays"]["ihc"]
    replay(recipe, find_images(d), ArtifactStore(tmp_path / "rep"))
    a = {x["id"]: x["value"] for x in json.loads((out / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("ihc/")}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep" / "artifacts.json").read_text())
         if x["kind"] == "number"}
    assert a == b
    assert any(k.endswith("/coloc/gfp_rfp/manders_m2") for k in a)
    assert truth_path(d).exists() and not (d / truth_path(d).name).exists()


def test_nuclear_marker_in_a_sparse_culture_is_not_a_failed_image(tmp_path):
    """BBBC013 (FKHR-GFP translocation, public): after a PI3K inhibitor the marker sits in the nuclei, so the
    signal mask is little more than the nuclei of a sparse culture. That is neither 'mostly glass' tissue nor
    a segmentation covering the tissue; it was flagged as both, and the images counted as failed QC."""
    import tifffile
    rng = np.random.default_rng(0)
    h = w = 256
    yy, xx = np.mgrid[:h, :w]
    dna, gfp = np.full((h, w), 0.02), np.full((h, w), 0.02)
    for cy in range(24, h, 52):
        for cx in range(24, w, 52):
            disk = (yy - cy - rng.integers(-4, 5)) ** 2 + (xx - cx - rng.integers(-4, 5)) ** 2 < 9 ** 2
            dna[disk] += 0.5
            gfp[disk] += 0.4                     # translocated: all of the marker in the nucleus
    for name, a in (("DAPI", dna), ("GFP", gfp)):
        a = np.clip(a + rng.normal(0, 0.005, a.shape), 0, 1)
        tifffile.imwrite(tmp_path / f"well01_{name}.tif", np.round(a * 65535).astype(np.uint16))
    s = IhcSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load([tmp_path / "well01_DAPI.tif", tmp_path / "well01_GFP.tif"])
    s.qc()
    seg = s.segment(channel="DAPI")
    assert seg["images"][0]["count"] == 25
    codes = {f.code for f in s.verify()}
    assert not codes & {"ihc.mostly_background", "ihc.segmentation_failed", "ihc.failed_qc_included"}, codes
    assert "ihc.sparse_field" in codes
