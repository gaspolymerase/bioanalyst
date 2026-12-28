"""Fixes from eval/RECENT-PAPERS-EVAL.md, harness group: a heuristic flag never forces data to be deleted (calcium
one-photon movies, optional re-runs), typed identifiers in write_values_csv, writers that rename/reshape columns, and
the agent prompt's rules on sheet columns and separate groups. (The provider salvage is in test_providers_claude.py.)"""

import json

import numpy as np
import pandas as pd
import pytest
from scipy import ndimage as ndi

import benchanalyst.tools_calcium  # noqa: F401  (registers the calcium_ tools)
from benchanalyst import agent, verifier
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.calcium import CalciumSession, find_movies
from benchanalyst.findings import Finding
from benchanalyst.synth_calcium import make_movie, write_movie


# ------------------------------------------------------------------ write_values_csv: labels vs results
def _ws(tmp_path, sheet=""):
    d = tmp_path / "data"
    d.mkdir(exist_ok=True)
    ws = T.Workspace(d, tmp_path / "run")
    ws.sheet_text = sheet
    ws.store.number("wb/blot1/lane2/normalized", 0.94, "", "lane 2 / control", {"tool": "test"})
    return ws


def test_typed_lane_indices_and_replicates_are_labels(tmp_path):
    ws = _ws(tmp_path)
    rows = [{"figure": "Figure8", "lane_index": 1, "replicate": "2", "value": "", "note": "control saturated"},
            {"figure": "Figure8", "lane_index": "2", "replicate": 1, "value": "[[wb/blot1/lane2/normalized]]"}]
    txt, err = T.execute(ws, "write_values_csv", {"filename": "ratios.csv", "rows": rows})
    assert not err, txt
    df = pd.read_csv(ws.out_dir / "ratios.csv")
    assert list(df.lane_index) == [1, 2] and list(df.replicate) == [2, 1] and df.value.iloc[1] == pytest.approx(0.94)


@pytest.mark.parametrize("row", [{"lane_index": 1, "value": 0.87}, {"lane": 2, "ratio": "1.3"},
                                 {"rep_mean": 3}, {"lane_index": 2.5}, {"sample": "s1", "conc": 12.5}])
def test_typed_measurements_are_still_refused(tmp_path, row):
    ws = _ws(tmp_path, "Doses 0, 1 and 10 uM.")
    txt, err = T.execute(ws, "write_values_csv", {"filename": "x.csv", "rows": [row]})
    assert err and "must come from stored results" in txt


def test_a_dose_the_sheet_names_is_a_label_but_not_one_it_does_not(tmp_path):
    ws = _ws(tmp_path, "Cells were treated with 0, 0.5 or 10 uM drug for 24 h.")
    rows = [{"dose_uM": 0.5, "time_h": 24, "ratio": "[[wb/blot1/lane2/normalized]]"}]
    txt, err = T.execute(ws, "write_values_csv", {"filename": "d.csv", "rows": rows})
    assert not err, txt
    txt, err = T.execute(ws, "write_values_csv", {"filename": "e.csv", "rows": [{"dose_uM": 3}]})
    assert err and "dose_uM=3" in txt


# ------------------------------------------------------------------ writers: rename and reshape
def test_elisa_writer_takes_the_sheets_columns(tmp_path):
    ws = _ws(tmp_path)
    plate = type("P", (), {"result": {"samples": [{"sample": "S1", "conc": 12.345, "status": "ok"},
                                                  {"sample": "S2", "conc": None, "status": "<LLOQ"}]}})()
    ws.plates["p1"] = plate
    txt, err = T.execute(ws, "write_elisa_csv", {"filename": "a.csv", "plate": "p1"})
    assert not err and list(pd.read_csv(ws.out_dir / "a.csv").columns) == ["sample", "conc", "status"]
    txt, err = T.execute(ws, "write_elisa_csv", {"filename": "b.csv", "plate": "p1", "columns": [
        {"Sample ID": "Sample"}, {"IL6_pg_ml": "concentration|round:1"}, {"analyte": "const:IL-6"}]})
    assert not err, txt
    df = pd.read_csv(ws.out_dir / "b.csv")
    assert list(df.columns) == ["Sample ID", "IL6_pg_ml", "analyte"] and df.IL6_pg_ml.iloc[0] == pytest.approx(12.3)
    txt, err = T.execute(ws, "write_elisa_csv", {"filename": "c.csv", "plate": "p1", "columns": ["od"]})
    assert err and "unknown fields ['od']" in txt and "Rename with" in txt


# ------------------------------------------------------------------ harness: data-removing re-runs are optional
def _fake_flag_tool(removes):
    def fn(ws, remove=None):
        if remove != "flagged":
            ws.findings.add(Finding("fake.rois_not_cells", "warn", "3 ROIs do not look like cells", ["m1"],
                                    {"rerun_args": {"remove": "flagged"}, "rerun_removes_data": removes}))
        return {"ok": True}
    return fn


@pytest.mark.parametrize("removes", [True, False])
def test_a_re_run_that_deletes_data_is_suggested_not_forced(tmp_path, monkeypatch, removes):
    monkeypatch.setitem(T.TOOLS, "fake_rois", {"fn": _fake_flag_tool(removes), "schema": {}})
    ws = _ws(tmp_path)
    txt, err = T.execute(ws, "fake_rois", {})
    act = json.loads(txt)["harness_action"]
    key = "fake.rois_not_cells:m1"
    item = next(f for f in verifier.readiness(ws)["open_findings"] if f["key"] == key)
    txt, err = T.execute(ws, "acknowledge", {"key": key, "handling": "the flagged ROIs are real cells (checked)"})
    if removes:
        assert "suggested" in act and "acknowledge" in act and "instead of acknowledging" not in act
        assert "or acknowledge" in item["action"]
        assert not err and key in ws.findings.acknowledged                  # acknowledged at once, with a reason
    else:
        assert "Do this instead of acknowledging" in act
        assert err and "not acknowledged" in txt                            # a concrete fix: refused once, as before


def test_the_prompt_says_heuristic_deletions_may_be_acknowledged_and_how_to_write_sheet_columns():
    p = agent.SYSTEM_PROMPT
    assert "removes data (cells," in p and "acknowledge the finding with the reason" in p
    assert "columns argument" in p and "analysed separately" in p
    assert "remove_rois only for flagged ROIs you checked" in agent.CALCIUM_NOTE
    assert "modality='one_photon'" in agent.CALCIUM_NOTE


# ------------------------------------------------------------------ calcium: one-photon movies
def _one_photon_movie(seed=7):
    """Dim cells (blurred, as through one-photon optics) on a bright, uneven out-of-focus background that fluctuates
    slowly and with the population's activity: what a miniscope or wide-field movie looks like."""
    mv, tr = make_movie(shape=(300, 96, 96), fps=10, n_cells=14, seed=seed, baseline=(40, 80), neuropil=0.0,
                        donut=False, read_noise=3.0, rate_hz=(0.2, 0.5))
    rng = np.random.default_rng(seed)
    T_, Y, X = mv.shape
    field = ndi.gaussian_filter(rng.standard_normal((Y, X)), 6)
    field = 900 + 300 * (field - field.min()) / np.ptp(field)
    t = np.arange(T_) / 10
    pop = ndi.gaussian_filter1d(tr["calcium"].mean(1), 5)
    slow = 1 + 0.08 * np.sin(2 * np.pi * t / 7) + 0.18 * pop / max(pop.max(), 1e-9)
    out = np.empty(mv.shape, np.float32)
    for k in range(T_):
        out[k] = ndi.gaussian_filter(mv[k].astype(np.float32) - 100, 1.5) + field * slow[k] + rng.normal(0, 8, (Y, X))
    return np.clip(out, 0, 4095).astype(np.uint16), tr


@pytest.fixture(scope="module")
def onep(tmp_path_factory):
    d = tmp_path_factory.mktemp("onep") / "data"
    mv, tr = _one_photon_movie()
    write_movie(d, "m", mv, 10.0, 1.0)
    return d


def _run(d, tmp, modality="auto"):
    s = CalciumSession(ArtifactStore(tmp), d)
    s.figures = False
    s.load(find_movies(d))
    s.motion_correct()
    s.detect_rois(method="correlation", cell_diameter_um=10, modality=modality)
    s.traces()
    return s, s.movies["m"]


def test_one_photon_movies_are_recognised_and_their_cells_not_flagged(onep, tmp_path):
    s, m = _run(onep, tmp_path / "a")
    assert m.modality == "one_photon" and m.modality_info["source"] == "the images"
    assert not any("no_soma_in_mean_image" in f for f in m.rois["flags"])
    codes = {f.code: f for f in s.findings}
    assert "calcium.one_photon" in codes
    assert "calcium.neuropil_contamination" not in codes or codes["calcium.neuropil_contamination"].severity == "info"
    nc = codes.get("calcium.rois_not_cells")
    assert nc is None or "rerun_args" not in nc.evidence                     # never an action to delete them
    # stated two-photon: the two-photon checks run as before, and their removal is a suggestion
    s2, m2 = _run(onep, tmp_path / "b", modality="two_photon")
    assert m2.modality == "two_photon"
    assert any("no_soma_in_mean_image" in f for f in m2.rois["flags"])
    c2 = {f.code: f for f in s2.findings}
    assert c2["calcium.neuropil_contamination"].severity == "warn"
    assert c2["calcium.rois_not_cells"].evidence["rerun_removes_data"] is True


def test_the_sheet_can_name_the_modality(onep, tmp_path):
    import shutil
    d = tmp_path / "sheet"
    shutil.copytree(onep, d)
    (d / "experiment.md").write_text("Two-photon GCaMP6s imaging of layer 2/3, 10 Hz.\n")
    s, m = _run(d, tmp_path / "c")
    assert m.modality == "two_photon" and m.modality_info["source"] == "the sheet"


def test_two_photon_movies_stay_two_photon(tmp_path):
    mv, _ = make_movie(shape=(300, 96, 96), fps=10, n_cells=12, seed=2)
    write_movie(tmp_path / "d", "m", mv, 10.0, 1.0)
    s, m = _run(tmp_path / "d", tmp_path / "r")
    assert m.modality == "two_photon" and "calcium.one_photon" not in {f.code for f in s.findings}
    with pytest.raises(ValueError, match="modality"):
        s.detect_rois(modality="confocal")


def test_calcium_writer_renames_and_reshapes(onep, tmp_path):
    ws = T.Workspace(onep, tmp_path / "run")
    for name, args in (("calcium_load", {"frame_rate_hz": 10}), ("calcium_motion_correct", {}),
                       ("calcium_detect_rois", {"cell_diameter_px": 10, "modality": "one_photon"}),
                       ("calcium_traces", {})):
        txt, err = T.execute(ws, name, args)
        assert not err, (name, txt)
    assert json.loads(txt)["movies"][0]["rois_used"] > 0
    txt, err = T.execute(ws, "calcium_write_table", {"filename": "rois.csv", "what": "rois", "columns": [
        "ROI", {"y": "Y|round:1"}, "x", {"area_px": "area_px"}]})
    assert not err, txt
    df = pd.read_csv(ws.out_dir / "rois.csv")
    assert list(df.columns)[:4] == ["ROI", "y", "x", "area_px"]
    txt, err = T.execute(ws, "calcium_write_table", {"filename": "bad.csv", "what": "rois", "columns": ["nope"]})
    assert err and "Rename with" in txt
