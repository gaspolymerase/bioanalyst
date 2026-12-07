"""Image module additions found missing by the public-data validation (eval/PUBLIC-VALIDATION.md, IF section):
retrospective flat-field correction, the nuclear/cytoplasmic translocation readout with Z', the review_cells
checkpoint (IF markers and brightfield DAB) with its regate change kinds, the methods text and the image figure
panels. Synthetic data with known truth (benchanalyst/synth_transloc.py, synth_ihc.py)."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import benchanalyst.tools_ihc  # noqa: F401  (registers the ihc_ tools and review_cells)
from benchanalyst import agent
from benchanalyst import tools as T
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import ihc_flatfield as ff
from benchanalyst.assays.ihc import IhcSession, find_images, replay, set_marker_threshold, threshold_args
from benchanalyst.synth_ihc import make_images
from benchanalyst.synth_transloc import make_plate, vignette_field
from conftest import ScriptedClient


@pytest.fixture(scope="module")
def mixed_plate(tmp_path_factory):
    """20 wells, half the cells express GFP, shared vignetting (corners at 50% of the centre)."""
    d = tmp_path_factory.mktemp("ff") / "plate"
    return d, make_plate(d, seed=1, p_express=0.5).set_index("image")


@pytest.fixture(scope="module")
def transloc_plate(tmp_path_factory):
    """20 wells, every cell expresses GFP: 6 negative (ratio 0.6), 6 positive (3.0), 8 doses."""
    d = tmp_path_factory.mktemp("tl") / "plate"
    return d, make_plate(d, seed=2, p_express=1.0).set_index("image")


def _session(d, tmp, **load):
    s = IhcSession(ArtifactStore(tmp))
    s.figures = False
    s.load(find_images(d), **load)
    return s


def _codes(s):
    return {f.code for f in s.findings}


# ------------------------------------------------------------------ flat field
def test_flatfield_recovers_the_shared_illumination(mixed_plate, tmp_path):
    d, truth = mixed_plate
    s = _session(d, tmp_path / "run")
    s.qc()
    assert "ihc.uneven_illumination" in _codes(s)
    seg = s.segment(channel="DAPI")                    # flatfield='auto': applied here, before segmentation
    b = seg["flatfield"]["batches"][0]
    assert seg["flatfield"]["automatic"] and b["applied"] and b["images"] == 20
    v = vignette_field(256, 0.5)
    v = v / v.mean()
    for i in (0, 1):                                    # both channels
        f = next(iter(s.images.values())).flat[i]
        assert np.corrcoef(f.ravel(), v.ravel())[0, 1] > 0.85
        assert f[0, 0] / f[128, 128] == pytest.approx(0.5, abs=0.12)
    assert b["illumination_range_pct_after_median"] < 0.7 * b["illumination_range_pct_before_median"]
    assert "ihc.flatfield_applied" in _codes(s)
    assert s.store.get("ihc/flatfield/all/gfp/range_pct").value > 30
    assert s.store.get("ihc/flatfield/all/gfp/field") is not None
    # the per-image unevenness findings are downgraded to info, saying they are corrected
    fixed = [f for f in s.findings if f.code == "ihc.uneven_illumination" and f.evidence.get("corrected")]
    assert fixed and all(f.severity == "info" for f in fixed)
    # recorded: a replay applies the same correction and gives the same numbers
    s.cell_intensities()
    s.positive_combinations(["GFP"], threshold="auto_batch")
    r = replay(s.recipe(), find_images(d), ArtifactStore(tmp_path / "rep"))
    assert all(img.flat for img in r.images.values())
    n0 = next(iter(truth.index))
    assert r.store.get(f"ihc/{n0}/gfp_pos/count").value == s.store.get(f"ihc/{n0}/gfp_pos/count").value


def test_flatfield_makes_intensity_calls_position_independent(mixed_plate, tmp_path):
    """Cells in the dim corners fall below one batch threshold; after correction % positive is closer to the truth."""
    d, truth = mixed_plate
    err = {}
    for mode in ("off", "on"):
        s = _session(d, tmp_path / mode, flatfield=mode)
        s.segment(channel="DAPI")
        s.cell_intensities()
        res = s.positive_combinations(["GFP"], threshold="auto_batch")
        err[mode] = np.mean([abs(r["markers"]["gfp"]["pct_of_cells"] - truth.loc[r["image"], "pct_express"])
                             for r in res["images"]])
    assert err["on"] < err["off"], err
    assert err["on"] < 4.0


def test_flatfield_needs_enough_images_and_respects_off(mixed_plate, tmp_path):
    d, _ = mixed_plate
    files = find_images(d)[:5]
    s = IhcSession(ArtifactStore(tmp_path / "few"))
    s.figures = False
    s.load(files)
    s.qc()
    b = s.segment(channel="DAPI")["flatfield"]["batches"][0]
    assert not b["applied"] and "needs >= 8" in b["why"]
    f = next(f for f in s.findings if f.code == "ihc.flatfield_too_few_images")
    assert f.severity == "warn" and f.evidence["images_per_channel"] == 5
    assert not any(img.flat for img in s.images.values())
    # forced on: 5 images are enough (>= 3), with the unevenness still reported
    s2 = IhcSession(ArtifactStore(tmp_path / "forced"))
    s2.figures = False
    s2.load(files)
    res = s2.flatfield(apply="on")
    assert res["batches"][0]["applied"]
    # off: nothing applied, and an explicit correction after segmentation clears the stale segmentation
    s3 = _session(d, tmp_path / "off", flatfield="off")
    s3.segment(channel="DAPI")
    assert not any(img.flat for img in s3.images.values())
    res = s3.flatfield(apply="on")
    assert res["batches"][0]["cleared"] and not s3.seg


def test_flatfield_not_applied_when_unevenness_is_not_shared(tmp_path):
    """One vignetted image among evenly lit ones: a batch flat field cannot fix it, so 'auto' leaves it alone."""
    from benchanalyst.synth_if import make_if_images
    d = tmp_path / "if"
    make_if_images(d, seed=3, n_images=8, n_samples=4, plant=("uneven_illumination",), size=256, controls=False)
    s = _session(d, tmp_path / "run")
    s.qc()
    b = s.segment(nucleus_diameter_um=9)["flatfield"]["batches"][0]
    assert not b["applied"] and "did not even out" in b["why"]
    assert "ihc.uneven_illumination_not_shared" in _codes(s)


def test_flatfield_estimate_helper():
    rng = np.random.default_rng(0)
    v = vignette_field(200, 0.4)
    planes = []
    for _ in range(24):
        x = np.full((200, 200), 0.02)
        for _ in range(40):                              # bright blobs at random places
            cy, cx = rng.integers(0, 200, 2)
            x[max(0, cy - 5):cy + 5, max(0, cx - 5):cx + 5] += 0.3
        planes.append(v * x + rng.normal(0, 0.002, x.shape))
    f, info = ff.estimate(planes)
    vn = v / v.mean()
    assert abs(f.mean() - 1) < 1e-3 and info["n_images"] == 24 and info["method"] == "polynomial"
    assert np.abs(f / vn - 1).max() < 0.25 and np.corrcoef(f.ravel(), vn.ravel())[0, 1] > 0.9
    flat_bg = ff.apply(v * 0.02, f)                       # a uniform specimen comes out uniform
    assert flat_bg.max() / flat_bg.min() < 0.9 * v.max() / v.min()   # more even than before (1.67)


# ------------------------------------------------------------ translocation, Z'
def test_translocation_ratio_tracks_the_truth_and_gives_zprime(transloc_plate, tmp_path):
    d, truth = transloc_plate
    s = _session(d, tmp_path / "run")
    s.qc()
    s.segment(channel="DAPI")
    res = s.translocation("GFP")
    got = {r["image"]: r for r in res["images"]}
    meas = np.array([got[n]["ratio_median"] for n in truth.index])
    true = truth["median_cell_ratio"].to_numpy()
    assert np.corrcoef(np.log(meas), np.log(true))[0, 1] > 0.98
    neg = [got[n]["ratio_median"] for n in truth.index[truth.role == "negative"]]
    pos = [got[n]["ratio_median"] for n in truth.index[truth.role == "positive"]]
    assert max(neg) < 1.0 < 2.5 < min(pos)
    dose = truth[truth.role == "dose"].sort_values("dose")
    series = [got[n]["ratio_median"] for n in dose.index]
    assert np.all(np.diff(series) > -0.15)                 # monotone up to noise
    for n in truth.index:
        assert got[n]["cells_measured"] >= 0.7 * truth.loc[n, "n_cells"]
    n0 = truth.index[0]
    assert s.store.get(f"ihc/{n0}/translocation/gfp/ratio_median").value == pytest.approx(got[n0]["ratio_median"], abs=1e-3)
    tab = s.store.get(f"ihc/{n0}/translocation/gfp/cells")
    cells = pd.read_csv(s.store.run_dir / tab.path)
    assert {"gfp_nucleus_mean", "gfp_cytoplasm_mean", "nuc_cyto_ratio", "nuclear_fraction"} <= set(cells.columns)
    # Z' between the control wells (samples A01.. and B01..), from the images table column
    z = s.zprime("GFP", positive=["B*"], negative=["A*"])
    assert z["readout"] == "gfp_nuc_cyto_ratio" and z["n_pos"] == 6 and z["n_neg"] == 6
    assert z["zprime"] > 0.5 and s.store.get("ihc/zprime/gfp_nuc_cyto_ratio/zprime") is not None
    # per-sample values through summarize
    summ = s.summarize()
    row = next(r for r in summ["samples"] if r["sample"] == "B01")
    assert row["gfp_nuc_cyto_ratio"] == pytest.approx(got["B01_field1"]["ratio_median"], rel=1e-3)
    assert s.store.get("ihc/sample/B01/gfp/nuc_cyto_ratio") is not None


def test_zprime_low_window_and_errors(transloc_plate, tmp_path):
    d, truth = transloc_plate
    s = _session(d, tmp_path / "run", flatfield="off")
    s.segment(channel="DAPI")
    s.translocation("GFP")
    z = s.zprime("translocation", positive=["A01", "A02", "A03"], negative=["A04", "A05", "A06"])
    assert z["zprime"] < 0 and "ihc.zprime_low" in _codes(s)
    with pytest.raises(ValueError, match="match both"):
        s.zprime("GFP", positive=["A*"], negative=["A01"])
    with pytest.raises(ValueError, match="no readout"):
        s.zprime("nonsense", positive=["A*"], negative=["B*"])
    st = ff.zprime([10, 11, 9, 10], [1, 2, 1, 2])
    assert st["zprime"] == pytest.approx(1 - 3 * (np.std([10, 11, 9, 10], ddof=1) + np.std([1, 2, 1, 2], ddof=1)) / 8.5)
    assert ff.zprime([1], [2])["reason"]


def test_translocation_background_floor_is_flagged(tmp_path):
    """Subtracting the image median leaves the cytoplasm of translocated cells near zero (BBBC013): flagged."""
    d = tmp_path / "p"
    make_plate(d, seed=4, wells={f"A{i:02d}": ("positive", 8.0, None) for i in range(1, 4)}, vignette=0.0)
    s = _session(d, tmp_path / "run")
    s.segment(channel="DAPI")
    s.translocation("GFP", background="percentile")
    assert "ihc.translocation_background_floor" in _codes(s) or all(
        r["ratio_median"] > 5 for r in s.transloc["gfp"]["images"].values())


# ------------------------------------------------------------- threshold edits
def test_threshold_rewrites_for_both_marker_calls():
    pc = {"marker_channel": "DAB", "threshold": "auto_batch", "name": None}
    assert threshold_args("positive_cells", pc, "dab_pos", 0.3)["threshold"] == 0.3
    assert threshold_args("ihc_positive_cells", pc, "DAB", {"S1": 0.25})["threshold"] == {"*": "auto_batch", "S1": 0.25}
    assert threshold_args("positive_cells", pc, "GFP", 0.1) is None
    combo = {"markers": ["GFP", "RFP"], "threshold": '{"GFP": "auto", "RFP": 0.08}'}
    new = threshold_args("positive_combinations", combo, "gfp", {"W01": 0.05})
    assert new["threshold"] == {"GFP": {"*": "auto", "W01": 0.05}, "RFP": 0.08}
    ops = [{"op": "load"}, {"op": "positive_combinations", **combo}]
    ops2, hit = set_marker_threshold(ops, "RFP", 0.2)
    assert hit and ops2[1]["threshold"]["RFP"] == 0.2 and ops[1]["threshold"] == combo["threshold"]


# ------------------------------------------------------------------ review_cells
def _if_workspace(d, tmp):
    ws = T.Workspace(d, tmp)
    for name, args in (("ihc_load", {}), ("ihc_qc", {}), ("ihc_segment", {"channel": "DAPI"}),
                       ("ihc_cell_intensities", {}),
                       ("ihc_positive_combinations", {"markers": ["GFP"], "threshold": "auto_batch"})):
        out, err = T.execute(ws, name, args)
        assert not err, (name, out)
    return ws


def test_review_cells_payload_and_changes(mixed_plate, tmp_path):
    d, truth = mixed_plate
    ws = _if_workspace(d, tmp_path / "run")
    seen = {}
    imgs = list(truth.index)

    def reviewer(req):
        seen["req"] = req
        return {"decision": "adjust", "thresholds": {"gfp": {"A01": 0.02, "A02": 0.5}},
                "exclude_images": [imgs[-1]], "flatfield": False, "comment": "edge field is out of focus"}
    ws.review_handler = reviewer
    out, err = T.execute(ws, "review_cells", {"note": "check the GFP cut"})
    assert not err, out
    req = seen["req"]
    assert req["kind"] == "cells" and req["flatfield"]["applied"] is True
    m = req["markers"][0]
    assert m["marker"] == "gfp" and m["kind"] == "fluorescence" and m["hist"]["scale"] == "log10"
    assert m["hist"]["bins"] == 120 and len(m["hist"]["samples"]) == 20
    h = m["hist"]["samples"]["A01"]
    assert len(h["counts"]) == 120 and sum(h["counts"]) + h["below"] == h["n"]
    assert set(m["pct_positive"]) == set(m["cells"]) and len(m["thresholds"]["per_image"]) == 20
    assert 2 <= len(m["examples"]) <= 3
    for ex in m["examples"]:
        p = ws.out_dir / ex["png"]
        assert p.exists() and p.suffix == ".png" and ex["um_per_px"] and ex["width_px"] <= 384
    json.dumps(req)                                              # the browser gets it as JSON
    r = json.loads(out)
    assert r["applied"]["flatfield"] is False and r["applied"]["excluded_images"] == [imgs[-1]]
    s = ws.assays["ihc"]
    assert not any(img.flat for img in s.images.values())        # replayed without the correction
    assert s.store.get("ihc/A01_field1/gfp_pos/threshold").value == pytest.approx(0.02)
    assert s.store.get("ihc/A02_field1/gfp_pos/threshold").value == pytest.approx(0.5)
    a01 = next(x for x in r["now"][0]["pct_positive"].items() if x[0] == "A01")[1]
    a02 = next(x for x in r["now"][0]["pct_positive"].items() if x[0] == "A02")[1]
    assert a01 > truth.loc["A01_field1", "pct_express"] - 8 and a02 < 5     # half the cells express no GFP
    assert imgs[-1] in ws.excluded
    rec = json.loads((ws.out_dir / "recipe.json").read_text())["assays"]["ihc"]["ops"]
    assert rec[0]["flatfield"] == "off"


def test_review_cells_without_a_reviewer_and_reject(mixed_plate, tmp_path):
    d, _ = mixed_plate
    ws = _if_workspace(d, tmp_path / "run")
    out, err = T.execute(ws, "review_cells", {})
    assert not err and json.loads(out)["decision"] is None
    ws.review_handler = lambda req: {"decision": "reject", "comment": "segment on a larger diameter"}
    r = json.loads(T.execute(ws, "review_cells", {})[0])
    assert r["decision"] == "reject" and "review_cells again" in r["instruction"]
    ws.review_handler = lambda req: {"decision": "adjust", "thresholds": {"RFP": 0.1}}
    out, err = T.execute(ws, "review_cells", {})
    assert err and "no marker call" in out
    assert "review_cells" in T.INTERACTIVE_TOOLS
    assert "review_cells" not in {s["function"]["name"] for s in T.schemas()}


def test_review_cells_on_brightfield_dab(tmp_path):
    d = tmp_path / "ihc"
    make_images(d, seed=11, n_images=4)
    ws = T.Workspace(d, tmp_path / "run")
    for name, args in (("ihc_load", {}), ("ihc_segment", {}), ("ihc_positive_cells", {"threshold": "auto_batch"})):
        assert not T.execute(ws, name, args)[1]
    seen = {}

    def reviewer(req):
        seen["req"] = req
        return {"decision": "adjust", "thresholds": {"dab_pos": 0.35}}
    ws.review_handler = reviewer
    r = json.loads(T.execute(ws, "review_cells", {})[0])
    m = seen["req"]["markers"][0]
    assert m["marker"] == "dab_pos" and m["kind"] == "dab_od" and m["unit"].startswith("OD")
    assert m["examples"] and (ws.out_dir / m["examples"][0]["png"]).exists()
    s = ws.assays["ihc"]
    n = next(iter(s.images))
    assert s.store.get(f"ihc/{n}/dab_pos/threshold").value == pytest.approx(0.35)
    assert r["now"][0]["thresholds"][s.images[n].sample] == pytest.approx(0.35)


# ---------------------------------------------- agent run, regate, methods, figures
def test_agent_run_regate_methods_and_figures(transloc_plate, tmp_path):
    from benchanalyst import figures
    from benchanalyst.methods import methods_markdown
    from benchanalyst.revise import change_line, regate
    d, truth = transloc_plate
    conds = {}
    for n, t in truth.iterrows():
        w = n.split("_")[0]
        conds[w] = {"compound": "inhibitor" if t.role == "dose" else "control",
                    "dose": t.dose if t.role == "dose" else (0 if t.role == "negative" else 1000)}
    report = ("FKHR-like GFP moved to the nucleus: the nuclear/cytoplasmic ratio was [[ihc/sample/B01/gfp/nuc_cyto_ratio]] "
              "in a positive control well and [[ihc/sample/A01/gfp/nuc_cyto_ratio]] in a negative one; Z' "
              "[[ihc/zprime/gfp_nuc_cyto_ratio/zprime]]; GFP+ cells in A01 [[ihc/A01_field1/gfp_pos/pct_of_cells]].")

    import re

    def ack_all(messages):
        # 20 wells give a verify result longer than the tool-result limit: take the warn keys from the text
        keys = re.findall(r'"severity": "(?:warn|block)", "message": "(?:[^"\\]|\\.)*", "samples": \[[^\]]*\], '
                          r'"evidence": \{.*?\}, "key": "([^"]+)"', messages[-1]["content"])
        return [("acknowledge", {"key": k, "handling": "reported"}) for k in dict.fromkeys(keys)] \
            or [("list_artifacts", {"prefix": "ihc/zprime"})]

    def ack_rest(messages):
        try:
            rest = json.loads(messages[-1]["content"]).get("remaining") or []
        except (json.JSONDecodeError, AttributeError):
            rest = []
        return [("acknowledge", {"key": f["key"], "handling": "reported"}) for f in rest] \
            or [("list_artifacts", {"prefix": "ihc/sample"})]
    steps = [
        [("record_conditions", {"conditions": conds})],
        [("ihc_load", {})], [("ihc_qc", {})], [("ihc_segment", {"channel": "DAPI"})],
        [("ihc_translocation", {"channel": "GFP"})],
        [("ihc_cell_intensities", {}), ("ihc_positive_combinations", {"markers": ["GFP"], "threshold": "auto_batch"})],
        [("ihc_zprime", {"readout": "GFP", "positive": ["B*"], "negative": ["A*"]})],
        [("ihc_summarize", {})],
        [("ihc_write_table", {"filename": "wells.csv", "what": "samples"})],
        [("verify", {})], ack_all, ack_rest,
        [("finish", {"report": report})],
    ]
    run = tmp_path / "run"
    meta = agent.analyze(d, run, AgentConfig(max_turns=20), client=ScriptedClient(steps))
    assert meta["finished"] and meta["tool_errors"] == 0, meta
    txt = methods_markdown(run)
    assert "flat field was estimated from all 20 images" in txt and "Nuclear translocation of GFP" in txt
    assert "Z'-factor" in txt and "Zhang JH" in txt
    fig = figures.build(run)
    ids = {p["id"] for p in fig["panels"]}
    assert "ihc_transloc_dr_gfp" in ids and "ihc_images_gfp" in ids and "ihc_gfp_transloc" in ids
    leg = next(p for p in fig["panels"] if p["id"] == "ihc_images_gfp")["legend"]
    assert "scale bar" in leg and (run / "final_figures" / "ihc_images_gfp.png").exists()
    # a new version without the model: GFP threshold moved, an image excluded, flat field off
    changes = [{"kind": "cells_threshold", "target": "gfp", "threshold": 0.9},
               {"kind": "cells_exclude", "target": "C08_field1", "images": ["C08_field1"], "reason": "debris"},
               {"kind": "cells_flatfield", "target": "flatfield", "flatfield": False}]
    m = regate(run, tmp_path / "v2", changes)
    assert m["finished"] and not m["errors"], m
    a = json.loads((tmp_path / "v2" / "artifacts.json").read_text())
    vals = {x["id"]: x["value"] for x in a}
    assert vals["ihc/A01_field1/gfp_pos/threshold"] == pytest.approx(0.9)
    assert not any(k.startswith("ihc/flatfield/") for k in vals)
    rec = json.loads((tmp_path / "v2" / "recipe.json").read_text())
    assert "C08_field1" in rec["excluded"] and rec["assays"]["ihc"]["ops"][0]["flatfield"] == "off"
    assert change_line(changes[0]) == "gfp positive threshold -> 0.9"
    assert "New version" in (tmp_path / "v2" / "report.md").read_text()
