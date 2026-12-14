"""Calcium imaging (benchanalyst/assays/calcium.py, tools_calcium.py) against synthetic movies with known truth
(benchanalyst/synth_calcium.py): known cell masks and spike trains, known rigid shifts, planted bleaching, saturation,
neuropil, an elongated vessel, out-of-plane frames, focus drift, stimulus responders and network bursts."""

import json
import os
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import benchanalyst.tools_calcium  # noqa: F401  (registers the calcium_ tools)
from benchanalyst import agent
from benchanalyst import tools as T
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import calcium as ca
from benchanalyst.assays.calcium import CalciumError, CalciumSession, find_movies, replay
from benchanalyst.assays.ihc3d import Ihc3dError, TimeSeriesError, TimeSeriesTiff, read_stack
from benchanalyst.synth_calcium import make_movie, make_set, roi_match, write_movie
from conftest import ScriptedClient

ROOT = Path(__file__).resolve().parents[1]
STIM = [5.0, 12.0, 19.0, 26.0, 33.0, 40.0, 47.0]


def _codes(s):
    return {f.code for f in s.findings}


def _sess(d, tmp, **load):
    s = CalciumSession(ArtifactStore(tmp), d)
    s.figures = False
    s.load(find_movies(d), **load)
    return s


def _aligned_masks(truth, m):
    """True masks moved into the motion-corrected frame (the reference frame's position)."""
    ref = np.median(m.shifts + truth["shifts"], 0)           # estimated shift = -(true - true_ref)
    return np.roll(truth["masks"], (int(round(ref[0])), int(round(ref[1]))), (0, 1))


# ------------------------------------------------------------------ fixtures
@pytest.fixture(scope="module")
def main(tmp_path_factory):
    """One movie with drift and a jump, a saturated cell, a vessel and stimulus responders, fully analysed."""
    d = tmp_path_factory.mktemp("ca") / "data"
    mv, tr = make_movie(shape=(500, 112, 112), fps=10, n_cells=16, seed=3, drift_px=2.5, jump=(250, (4, -3)),
                        saturate_cell=True, vessel=True, stim_times_s=STIM, responder_frac=0.5)
    write_movie(d, "fov1", mv, 10.0, 1.0)
    s = _sess(d, tmp_path_factory.mktemp("carun"))
    s.motion_correct()
    s.detect_rois(cell_diameter_um=10)
    s.traces()
    s.events()
    s.stimulus(stim_times_s=STIM)
    s.synchrony()
    s.summarize()
    return s, tr, d


# ------------------------------------------------------------------ reading
def test_reads_ome_imagej_plain_frames_and_scanimage(tmp_path):
    mv, _ = make_movie(shape=(60, 48, 48), fps=8, n_cells=4, seed=1)
    for layout in ("ome", "imagej", "plain", "frames", "scanimage"):
        d = tmp_path / layout
        write_movie(d, "mov", mv, 8.0 if layout != "plain" else None, 1.0, layout=layout)
        s = _sess(d, tmp_path / f"o_{layout}")
        r = s.load(find_movies(d))["movies"][0]
        assert r["frames"] == 60 and (r["height"], r["width"]) == (48, 48), layout
        np.testing.assert_allclose(s.movies["mov"].work(), mv.astype(np.float32), err_msg=layout)
        if layout == "plain":
            assert r["frame_rate_hz"] is None and {"calcium.no_frame_rate", "calcium.axes_assumed"} <= _codes(s)
        elif layout == "frames":                       # one file per frame carries no rate: it comes from the sheet
            assert r["frame_rate_hz"] is None and r["files"] == 60
            r = s.load(find_movies(d), frame_rate_hz=8)["movies"][0]
            assert r["frame_rate_hz"] == 8 and r["frame_rate_source"] == "argument"
        else:
            assert r["frame_rate_hz"] == pytest.approx(8.0, rel=1e-3), layout
            assert "calcium.no_frame_rate" not in _codes(s)
    assert "OME" in TimeSeriesTiff(tmp_path / "ome" / "mov.ome.tif").frame_rate_source
    with TimeSeriesTiff(tmp_path / "scanimage" / "mov.tif") as t:
        assert t.frame_rate_source.startswith("ScanImage") and t.n_frames == 60
    with TimeSeriesTiff(tmp_path / "ome" / "mov.ome.tif") as t:
        assert t.memmapped                             # uncompressed: read memory-mapped


def test_time_axis_rules_and_zstacks_unchanged(tmp_path):
    import tifffile
    a = np.random.default_rng(0).integers(0, 4000, (6, 5, 32, 32), dtype=np.uint16)
    tifffile.imwrite(tmp_path / "vol.ome.tif", a, ome=True, metadata={"axes": "TZYX"})
    with pytest.raises(TimeSeriesError, match="volumetric"):
        TimeSeriesTiff(tmp_path / "vol.ome.tif")
    tifffile.imwrite(tmp_path / "zs.ome.tif", a[0], ome=True, metadata={"axes": "ZYX"})
    with pytest.raises(TimeSeriesError, match="z-stack"):
        TimeSeriesTiff(tmp_path / "zs.ome.tif")
    with TimeSeriesTiff(tmp_path / "zs.ome.tif", pages_are="frames") as t:       # frames saved as slices
        assert t.n_frames == 5 and t.assumed
    # the 3-D reader still refuses time series and reads z-stacks as before
    tifffile.imwrite(tmp_path / "movie.ome.tif", a[:, 0], ome=True, metadata={"axes": "TYX"})
    with pytest.raises(Ihc3dError, match="time series"):
        read_stack(tmp_path / "movie.ome.tif")
    assert read_stack(tmp_path / "zs.ome.tif")["arr"].shape == (5, 32, 32, 1)
    # two channels named 340/380: ratio mode
    mv, _ = make_movie(shape=(80, 40, 40), fps=5, n_cells=3, seed=2, ratio=True)
    write_movie(tmp_path / "fura", "f1", mv, 5.0, 1.0, channel_names=["340", "380"])
    s = _sess(tmp_path / "fura", tmp_path / "o")
    assert s.movies["f1"].ratio == ("340", "380")
    assert "ratio 340/380" in s.describe()["movies"][0]["analysis"]


def test_fura2_ratio_traces_follow_calcium(tmp_path):
    mv, tr = make_movie(shape=(300, 72, 72), fps=10, n_cells=6, seed=16, ratio=True, rate_hz=(0.1, 0.3))
    write_movie(tmp_path / "fura", "f1", mv, 10.0, 1.0, channel_names=["340", "380"])
    s = _sess(tmp_path / "fura", tmp_path / "o")
    s.motion_correct()
    s.detect_rois(method="mean", cell_diameter_um=10)
    r = s.traces(baseline_window_s=10)["movies"][0]
    assert r["mode"] == "ratio" and r["neuropil_r"] is None
    m = s.movies["f1"]
    rec, prec, pairs = roi_match(m.labels, _aligned_masks(tr, m), iou=0.3)
    assert rec >= 0.8
    cors = [np.corrcoef(m.tr["dff"][:, int(np.where(m.rois.label == j)[0][0])], tr["calcium"][:, i - 1])[0, 1]
            for i, j, _ in pairs]
    assert np.median(cors) > 0.8, cors                       # dR/R0 rises with calcium (340 up, 380 down)
    assert s.events()["movies"][0]["events"] > 0
    assert "calcium.active_uncalibrated" in _codes(s)        # no background sites in ratio mode: said so
    assert "ratio" in ca.methods_text(s.recipe())


def test_crop_frame_range_binning_and_automatic_downsampling(tmp_path, monkeypatch):
    mv, _ = make_movie(shape=(120, 64, 64), fps=20, n_cells=5, seed=4)
    write_movie(tmp_path / "d", "m", mv, 20.0, 0.5)
    s = _sess(tmp_path / "d", tmp_path / "o1", crop=[8, 56, 4, 60], frame_range=[10, 109], spatial_bin=2,
              temporal_bin=2)
    m = s.movies["m"]
    assert m.work().shape == (50, 24, 28) and m.frame_rate_hz == pytest.approx(10.0) and m.pixel_um == 1.0
    want = mv[10:110, 8:56, 4:60].astype(np.float32).reshape(50, 2, 24, 2, 28, 2).mean((1, 3, 5))
    np.testing.assert_allclose(m.work(), want, rtol=1e-5)
    monkeypatch.setattr(ca, "MAX_WORK_BYTES", 120 * 64 * 64 * 4 / 3)
    s = _sess(tmp_path / "d", tmp_path / "o2")
    m = s.movies["m"]
    assert m.temporal_bin == 3 and "calcium.downsampled" in _codes(s)


# ------------------------------------------------------------------ motion, ROIs, traces, events
def test_motion_correction_recovers_known_shifts(main):
    s, tr, _ = main
    m = s.movies["fov1"]
    err = m.shifts + tr["shifts"]
    err -= np.median(err, 0)
    assert np.abs(err).max() < 0.35, np.abs(err).max(0)
    q = m.qc["motion"]
    assert 250 in q["jump_frames"] and "calcium.large_motion" in _codes(s)
    assert s.store.get("calcium/fov1/motion/max_shift_px").value > 3


def test_rois_recover_the_true_cells(main):
    s, tr, _ = main
    m = s.movies["fov1"]
    rec, prec, pairs = roi_match(m.labels, _aligned_masks(tr, m), iou=0.3)
    assert rec >= 0.85, (rec, prec)
    kept = m.rois[m.rois["flags"] == ""]
    flagged_labels = set(m.rois.label[m.rois["flags"] != ""])
    matched = {j for _, j, _ in pairs}
    assert len(set(kept.label) & matched) / max(len(kept), 1) >= 0.9          # unflagged ROIs are true cells
    assert any("elongated" in f for f in m.rois["flags"])                     # the vessel
    assert "calcium.rois_not_cells" in _codes(s) and flagged_labels


def test_dff_events_and_kinetics_match_truth(main):
    from scipy.signal import find_peaks
    s, tr, _ = main
    m = s.movies["fov1"]
    rec, prec, pairs = roi_match(m.labels, _aligned_masks(tr, m), iou=0.3)
    cells = tr["cells"].set_index("cell")
    got, want = [], []
    for i, j, _ in pairs:
        row = m.rois[m.rois.label == j].iloc[0]
        if row["flags"] or cells.loc[i, "saturated"] or row["snr"] is None or row["snr"] < 8:
            continue
        c = tr["calcium"][:, i - 1]
        want.append(len(find_peaks(c, prominence=0.3 * cells.loc[i, "amp_dff"])[0]))
        got.append(int(row["n_events"]))
    got, want = np.array(got), np.array(want)
    assert len(got) >= 8
    assert np.median(np.abs(got - want) / np.maximum(want, 1)) <= 0.25, (got, want)
    rate = s.store.get("calcium/fov1/event_rate_per_min_mean").value
    assert rate == pytest.approx(m.rois.event_rate_per_min[s._used(m)].mean())
    tau = s.store.get("calcium/fov1/decay_tau_s_median").value
    assert 0.6 * tr["cells"].tau_s.median() <= tau <= 1.4 * tr["cells"].tau_s.median()
    assert s.store.get("calcium/fov1/rise_s_median").value < 0.3
    assert s.store.get("calcium/fov1/fraction_active_pct").value > 80
    # dF/F of a matched cell follows the true calcium (correlation)
    i, j, _ = pairs[0]
    k = int(np.where(m.rois.label == j)[0][0])
    r = np.corrcoef(m.tr["dff"][:, k], tr["calcium"][:, i - 1])[0, 1]
    assert r > 0.8


def test_saturation_stimulus_and_synchrony(main):
    s, tr, _ = main
    m = s.movies["fov1"]
    assert "calcium.saturated_rois" in _codes(s)
    f = next(x for x in s.findings if x.code == "calcium.saturated_rois")
    rec, prec, pairs = roi_match(m.labels, _aligned_masks(tr, m), iou=0.3)
    sat_cell = int(tr["cells"].cell[tr["cells"].saturated].iloc[0])
    sat_roi = next((m.rois.roi[m.rois.label == j].iloc[0] for i, j, _ in pairs if i == sat_cell), None)
    assert sat_roi in f.evidence["rois"]
    # responders: agreement with the planted responders over matched, unflagged ROIs
    cells = tr["cells"].set_index("cell")
    agree = [bool(m.rois.responder[m.rois.label == j].iloc[0]) == bool(cells.loc[i, "responder"])
             for i, j, _ in pairs if not m.rois["flags"][m.rois.label == j].iloc[0]]
    assert np.mean(agree) >= 0.85
    assert "Wilcoxon" in s.store.get("calcium/fov1/stim/test").value
    assert s.store.get("calcium/fov1/sync/corr_mean") is not None
    assert (s.store.run_dir / "calcium_traces" / "fov1.npz").exists()


def test_network_bursts_in_a_synchronous_culture(tmp_path):
    bursts = [6, 14, 22, 30, 38]
    mv, tr = make_movie(shape=(450, 96, 96), fps=10, n_cells=14, seed=8, rate_hz=(0.0, 0.03), bursts_s=bursts,
                        burst_frac=0.9)
    write_movie(tmp_path / "d", "culture", mv, 10.0, 1.0)
    s = _sess(tmp_path / "d", tmp_path / "o")
    s.motion_correct()
    s.detect_rois(cell_diameter_um=10)
    s.traces()
    s.events()
    r = s.synchrony(burst_fraction=0.5)["movies"][0]
    assert r["bursts"] == len(bursts), r
    assert r["burst_participation_pct"] > 70


def test_grid_whole_field_and_label_inputs(tmp_path):
    mv, tr = make_movie(shape=(200, 64, 64), fps=10, n_cells=6, seed=5)
    d = tmp_path / "d"
    write_movie(d, "m", mv, 10.0, 1.0)
    s = _sess(d, tmp_path / "o")
    assert s.detect_rois(method="grid", grid_px=16)["movies"][0]["rois"] == 16
    assert s.detect_rois(method="whole_field")["movies"][0]["rois"] == 1
    np.save(d / "cells_labels.npy", tr["masks"])
    r = s.detect_rois(method="labels", label_file="cells_labels.npy")["movies"][0]
    assert r["rois"] == int(tr["masks"].max())
    # an ImageJ ROI set: a rectangle and a polygon
    _write_imagej_rois(d / "RoiSet.zip", [("rect", 10, 12, 20, 22), ("poly", [(30, 30), (40, 30), (40, 42), (30, 42)])])
    lab = ca.read_labels(d / "RoiSet.zip", (64, 64))
    assert lab.max() == 2 and (lab == 1).sum() == 100 and (lab == 2).sum() > 100


def _write_imagej_rois(path, rois):
    with zipfile.ZipFile(path, "w") as z:
        for k, r in enumerate(rois):
            hdr = bytearray(64)
            hdr[0:4] = b"Iout"
            struct.pack_into(">h", hdr, 4, 227)
            if r[0] == "rect":
                _, top, left, bottom, right = r
                hdr[6] = 1
                struct.pack_into(">hhhh", hdr, 8, top, left, bottom, right)
                z.writestr(f"{k}.roi", bytes(hdr))
            else:
                pts = r[1]
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                top, left = min(ys), min(xs)
                hdr[6] = 0
                struct.pack_into(">hhhhH", hdr, 8, top, left, max(ys), max(xs), len(pts))
                body = b"".join(struct.pack(">h", x - left) for x in xs) + b"".join(struct.pack(">h", y - top) for y in ys)
                z.writestr(f"{k}.roi", bytes(hdr) + body)


# ------------------------------------------------------------------ each check
def test_bleaching_focus_drift_and_residual_motion_are_found_only_when_planted(tmp_path, main):
    s0, _, _ = main
    assert not {"calcium.photobleaching", "calcium.focus_drift", "calcium.residual_motion"} & _codes(s0)
    cases = {"bleach": dict(bleach_pct=55), "focus": dict(focus_drift_px=3.0), "zmotion": dict(z_motion_frames=(90, 91, 150))}
    want = {"bleach": "calcium.photobleaching", "focus": "calcium.focus_drift", "zmotion": "calcium.residual_motion"}
    for name, kw in cases.items():
        mv, tr = make_movie(shape=(300, 80, 80), fps=10, n_cells=10, seed=11, **kw)
        write_movie(tmp_path / name, name, mv, 10.0, 1.0)
        s = _sess(tmp_path / name, tmp_path / f"o_{name}")
        s.motion_correct()
        s.detect_rois(cell_diameter_um=10)
        s.traces()
        codes = _codes(s)
        assert want[name] in codes, (name, codes)
        assert not (set(want.values()) - {want[name]}) & codes, (name, codes)
        if name == "bleach":
            assert s.store.get(f"calcium/{name}/bleach_pct").value > 30
        if name == "zmotion":
            f = next(x for x in s.findings if x.code == "calcium.residual_motion")
            assert {90, 91, 150} <= set(f.evidence["frames"])


def test_low_snr_short_movie_and_no_frame_rate(tmp_path):
    mv, _ = make_movie(shape=(300, 72, 72), fps=10, n_cells=8, seed=12, baseline=(15, 30), read_noise=25, amp=(0.2, 0.4),
                       neuropil=0.2)
    write_movie(tmp_path / "noisy", "noisy", mv, 10.0, 1.0)
    s = _sess(tmp_path / "noisy", tmp_path / "o1")
    s.motion_correct()
    s.detect_rois(method="mean", cell_diameter_um=10)
    s.traces()
    s.events()
    assert "calcium.low_snr" in _codes(s)
    mv, _ = make_movie(shape=(150, 64, 64), fps=10, n_cells=6, seed=13)
    write_movie(tmp_path / "short", "short", mv, 10.0, 1.0)
    s = _sess(tmp_path / "short", tmp_path / "o2")
    s.detect_rois(cell_diameter_um=10)
    s.traces(baseline_window_s=30)
    assert "calcium.short_for_baseline" in _codes(s)
    s.traces(baseline_window_s=5)
    assert "calcium.short_for_baseline" not in _codes(s)
    write_movie(tmp_path / "norate", "norate", mv, None, None, layout="ome")
    s = _sess(tmp_path / "norate", tmp_path / "o3")
    s.detect_rois(cell_diameter_px=10)
    s.traces(baseline_window_frames=50)
    r = s.events()["movies"][0]
    assert "calcium.no_frame_rate" in _codes(s) and r["event_rate_per_min_mean"] is None and r["events"] > 0
    assert s.store.get("calcium/norate/event_rate_per_min_mean") is None
    assert s.store.get("calcium/norate/rise_s_median") is None
    with pytest.raises(CalciumError, match="frame rate"):
        s.stimulus(stim_times_s=[2.0])


def test_blank_frames_are_flagged_and_do_not_break_registration(tmp_path):
    mv, tr = make_movie(shape=(300, 72, 72), fps=10, n_cells=8, seed=15, drift_px=1.5)
    mv[120:140] = 0                                              # dropped frames (Neurofinder 00.00 has 61)
    write_movie(tmp_path / "d", "gap", mv, 10.0, 1.0)
    s = _sess(tmp_path / "d", tmp_path / "o")
    m = s.movies["gap"]
    assert m.blank_frames == list(range(120, 140)) and "calcium.blank_frames" in _codes(s)
    s.motion_correct()
    assert m.qc["motion"]["max_shift_px"] < 4                    # no runaway shifts from the blank frames
    s.detect_rois(cell_diameter_um=10)
    s.traces(baseline_window_s=10)
    r = s.events()["movies"][0]
    assert r["events"] > 0 and not s._used(m).sum() == 0
    assert m.good_frames() == 280
    # no event peaks in or within 2 s of the gap, and the gap does not set the baseline
    assert r["frames_excluded_from_events"] >= 20 + 2 * 20
    assert not ((m.ev.peak_frame >= 120 - 20) & (m.ev.peak_frame < 140 + 20)).any()
    assert m.tr["artifact_frames"] >= 20
    gap_free = np.r_[0:100, 160:300]
    assert np.nanmin(m.tr["F0"][gap_free]) > 0.5 * np.nanmedian(m.tr["F0"][gap_free])


def test_neuropil_contamination_flags_an_roi_on_neuropil(tmp_path):
    mv, tr = make_movie(shape=(300, 80, 80), fps=10, n_cells=8, seed=14, neuropil=0.6, neuropil_activity=0.8)
    d = tmp_path / "d"
    write_movie(d, "np", mv, 10.0, 1.0)
    lab = tr["masks"].copy()
    yy, xx = np.mgrid[0:80, 0:80]
    far = np.ones((80, 80), bool)
    for _, c in tr["cells"].iterrows():
        far &= np.hypot(yy - c.y, xx - c.x) > 14
    cy, cx = [int(v) for v in np.argwhere(far)[len(np.argwhere(far)) // 2]]
    lab[np.hypot(yy - cy, xx - cx) <= 4] = lab.max() + 1                      # a "cell" on neuropil only
    np.save(d / "rois_labels.npy", lab)
    s = _sess(d, tmp_path / "o")
    s.detect_rois(method="labels", label_file="rois_labels.npy", cell_diameter_um=10)
    s.traces()
    f = next(x for x in s.findings if x.code == "calcium.neuropil_contamination")
    fake = f"roi{int(lab.max()):03d}"
    assert fake in f.evidence["rois"] and len(f.evidence["rois"]) <= 2


def test_duplicates_and_cells_as_replicates(tmp_path, main):
    s0, _, d0 = main
    import shutil
    d = tmp_path / "dup"
    d.mkdir()
    shutil.copy(d0 / "fov1.ome.tif", d / "a.ome.tif")
    shutil.copy(d0 / "fov1.ome.tif", d / "b.ome.tif")
    s = _sess(d, tmp_path / "o")
    assert "calcium.duplicate_movie" in _codes(s)

    class WS:
        excluded = {}
        conditions = {"fov1_roi001": {"g": "a"}, "roi002": {"g": "b"}, "fov1": {"g": "a"}}
        store = s0.store
    f = [x for x in s0.verify(WS()) if x.code == "calcium.cells_as_replicates"]
    assert f and f[0].severity == "block" and set(f[0].samples) == {"fov1_roi001", "roi002"}
    WS.conditions = {"fov1": {"g": "a"}}
    assert not [x for x in s0.verify(WS()) if x.code == "calcium.cells_as_replicates"]


# ------------------------------------------------------------------ group statistics, tools, replay, agent
def test_group_comparison_uses_samples_not_cells(tmp_path):
    d = tmp_path / "set"
    make_set(d, samples=("ctrl1", "ctrl2", "ctrl3", "drug1", "drug2", "drug3"), movies_per_sample=1,
             rate_scale={"drug": 3.0}, shape=(300, 72, 72), n_cells=8, seed=21, rate_hz=(0.03, 0.12))
    ws = T.Workspace(d, tmp_path / "run")
    for name, args in (("calcium_load", {}), ("calcium_motion_correct", {}),
                       ("calcium_detect_rois", {"cell_diameter_um": 10}), ("calcium_traces", {}),
                       ("calcium_events", {}), ("calcium_summarize", {})):
        txt, err = T.execute(ws, name, args)
        assert not err, (name, txt)
    conds = {s: {"treatment": "drug" if s.startswith("drug") else "ctrl"} for s in
             ("ctrl1", "ctrl2", "ctrl3", "drug1", "drug2", "drug3")}
    txt, err = T.execute(ws, "record_conditions", {"conditions": conds})
    assert not err, txt
    txt, err = T.execute(ws, "compare_groups", {"name": "rate", "value_id": "calcium/sample/{sample}/event_rate_per_min_mean",
                                                "group_field": "treatment", "design": "two_group", "order": ["ctrl", "drug"]})
    assert not err, txt
    res = json.loads(txt)
    assert res["n"] == {"ctrl": 3, "drug": 3} and res["p"] < 0.05
    assert ws.store.get("stats/rate/mean/drug").value > 1.8 * ws.store.get("stats/rate/mean/ctrl").value
    txt, err = T.execute(ws, "calcium_write_table", {"filename": "summary.csv", "what": "samples",
                                                     "columns": {"sample": "sample", "rate": "event_rate_per_min_mean"}})
    assert not err, txt
    assert list(pd.read_csv(ws.out_dir / "summary.csv").columns) == ["sample", "rate"]
    for what in ("movies", "rois", "events"):
        txt, err = T.execute(ws, "calcium_write_table", {"filename": f"{what}.csv", "what": what})
        assert not err, (what, txt)
    txt, err = T.execute(ws, "calcium_write_table", {"filename": "dff.csv", "what": "dff", "movie": "ctrl1_fov1"})
    assert not err and "time_s" in pd.read_csv(ws.out_dir / "dff.csv").columns


def test_tools_accept_json_strings_and_remove_flagged(main, tmp_path):
    _, _, d = main
    ws = T.Workspace(d, tmp_path / "run")
    txt, err = T.execute(ws, "calcium_load", {"files": '["fov1.ome.tif"]', "frame_rate_hz": 10,
                                              "sample_map": '{"fov1.ome.tif": "mouse1"}'})
    assert not err, txt
    assert json.loads(txt)["movies"][0]["sample"] == "mouse1"
    T.execute(ws, "calcium_motion_correct", {})
    txt, err = T.execute(ws, "calcium_detect_rois", {"cell_diameter_um": 10})
    res = json.loads(txt)
    key = next(f["key"] for f in res["findings"] if f["code"] == "calcium.rois_not_cells")
    txt, err = T.execute(ws, "calcium_traces", {"remove_rois": "flagged"})
    assert not err, txt
    res = json.loads(txt)
    assert res["movies"][0]["removed"] >= 1 and key in ws.findings.acknowledged      # the suggested re-run resolves it
    txt, err = T.execute(ws, "calcium_traces", {"remove_rois": '{"fov1": ["roi001", "roi002"]}'})
    assert not err and json.loads(txt)["movies"][0]["removed"] == 2


def test_replay_reproduces_numbers(main, tmp_path):
    s, _, d = main
    r = replay(s.recipe(), d, ArtifactStore(tmp_path / "rep"))
    a = {k: v.value for k, v in s.store.items.items() if v.kind == "number"}
    b = {k: v.value for k, v in r.store.items.items() if v.kind == "number"}
    assert a and set(a) == set(b)
    assert all(a[k] == b[k] or (np.isnan(a[k]) and np.isnan(b[k])) for k in a)


def test_detection_prompt_note_and_tools_only_for_movie_folders(main, tmp_path):
    from benchanalyst.detect import detect_folder
    from benchanalyst.synth_ihc3d import make_stacks
    _, _, d = main
    r = detect_folder(d)
    assert r["assay"] == "calcium" and r["confidence"] == "high" and r["samples"] == ["fov1"]
    assert "frame rate" in r["draft_sheet"].lower()
    mv, _ = make_movie(shape=(40, 32, 32), fps=5, n_cells=2, seed=1)
    write_movie(tmp_path / "frames", "img", mv, None, None, layout="frames")
    (tmp_path / "frames" / "experiment.md").write_text("GCaMP6s calcium imaging, 5 Hz.\n")
    r = detect_folder(tmp_path / "frames")
    assert r["assay"] == "calcium" and r["samples"] == ["img"]
    zs = tmp_path / "stacks"
    make_stacks(zs, n_stacks=1, layout="ome", seed=3)
    assert detect_folder(zs)["assay"] == "ihc3d"
    assert agent.calcium_note(d) and not agent.calcium_note(zs) and not agent.zstack_note(d)

    class Spy(ScriptedClient):
        def create(self, model, messages, tools=None, **kw):
            if tools is not None:
                self.offered = sorted(t["function"]["name"] for t in tools)
            return super().create(model, messages, tools=tools, **kw)
    for folder, want in ((d, True), (zs, False)):
        c = Spy(["done"])
        agent.analyze(folder, tmp_path / f"run_{folder.name}", AgentConfig(max_turns=1, model="t"), client=c)
        assert any(n.startswith("calcium_") for n in c.offered) is want, folder.name
        assert "The data folder holds calcium-imaging movies" in c.seen[0][0]["content"] if want else True


def test_review_card_removes_rois_and_changes_parameters(main, tmp_path):
    _, _, d = main
    ws = T.Workspace(d, tmp_path / "run")
    for name, args in (("calcium_load", {}), ("calcium_motion_correct", {}),
                       ("calcium_detect_rois", {"cell_diameter_um": 10}), ("calcium_traces", {}),
                       ("calcium_events", {})):
        assert not T.execute(ws, name, args)[1]
    seen = {}

    def handler(req):
        seen.update(req)
        return {"decision": "adjust", "remove_rois": {"fov1": ["roi001", "roi003"]}, "params": {"neuropil_r": 0.5}}
    ws.review_handler = handler
    txt, err = T.execute(ws, "review_calcium", {"note": "check the vessel"})
    assert not err, txt
    res = json.loads(txt)
    m = ws.assays["calcium"].movies["fov1"]
    assert seen["kind"] == "calcium" and seen["movies"][0]["rois"][0]["contour"]
    assert (ws.out_dir / seen["movies"][0]["images"]["mean"]).exists()
    assert {"roi001", "roi003"} <= set(m.removed) and m.tr["r"] == 0.5 and res["applied"]["params"]
    ops = ws.assays["calcium"].ops
    assert next(o for o in reversed(ops) if o["op"] == "traces")["neuropil_r"] == 0.5
    # the same answer on a finished analysis ("Adjust"): change dicts applied when the steps are replayed
    from benchanalyst import revise
    ch = revise.changes_from_review("calcium", {"remove_rois": {"fov1": ["roi002"]}, "params": {"threshold_mad": 4}})
    assert {c["kind"] for c in ch} == {"calcium_rois", "calcium_params"}


def test_agent_run_methods_and_reproduce(tmp_path):
    from benchanalyst.methods import methods_markdown
    d = tmp_path / "data"
    make_set(d, samples=("wt1", "ko1"), shape=(260, 72, 72), n_cells=8, seed=31)
    (d / "experiment.md").write_text("# Spontaneous activity\n\nGCaMP6s two-photon movies at 10 Hz, 1 um pixels, "
                                     "somata ~10 um. wt1 wild type, ko1 knockout. Report the event rate per sample "
                                     "in `summary.csv`.\n")
    report = ("Event rate: wt1 [[calcium/sample/wt1/event_rate_per_min_mean]] and ko1 "
              "[[calcium/sample/ko1/event_rate_per_min_mean]] events/min; "
              "[[calcium/wt1_fov1/fraction_active_pct]]% of wt1 ROIs active.")

    def ack(messages):
        try:
            res = json.loads(messages[-1]["content"])
        except (json.JSONDecodeError, AttributeError):
            res = {}
        fs = [f for f in (res.get("open_findings") or res.get("remaining") or []) if f.get("severity", "warn") != "info"]
        return [("acknowledge", {"key": f["key"], "handling": "reported"}) for f in fs] or [("list_artifacts", {"prefix": "calcium/sample"})]
    steps = [[("calcium_load", {"frame_rate_hz": 10})], [("calcium_motion_correct", {})],
             [("calcium_detect_rois", {"cell_diameter_um": 10})], [("calcium_traces", {"remove_rois": "flagged"})],
             [("calcium_events", {})], [("calcium_summarize", {})],
             [("calcium_write_table", {"filename": "summary.csv", "what": "samples",
                                       "columns": {"sample": "sample", "event_rate_per_min": "event_rate_per_min_mean"}})],
             [("verify", {})], ack, ack, [("finish", {"report": report})]]
    run = tmp_path / "run"
    client = ScriptedClient(steps)
    meta = agent.analyze(d, run, AgentConfig(max_turns=20), client=client)
    assert meta["finished"] and meta["tool_errors"] == 0, meta
    txt = methods_markdown(run)
    assert "Calcium imaging" in txt and "phase cross-correlation" in txt and "Guizar-Sicairos" in txt
    from benchanalyst import figures
    series = figures.results_series(figures.RunData(run))         # per-sample panels for the final figures
    assert series[0][1] == "Event rate" and series[0][4] == "calcium/sample/{sample}/event_rate_per_min_mean"
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    p = subprocess.run([sys.executable, str(run / "reproduce.py"), str(d), str(tmp_path / "rep")],
                       capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    a = {x["id"]: x["value"] for x in json.loads((run / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("calcium/")}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep" / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("calcium/")}
    assert a and a == b


# ------------------------------------------------------------------ Cellpose-SAM
class _StubCellpose:
    """Stands in for cellpose's CellposeModel: returns the true cells plus one too-small and one too-large mask, and
    keeps what it was given."""

    gpu = False

    def __init__(self, masks):
        self.masks, self.calls = masks, []

    def eval(self, x, **kw):
        self.calls.append((x, kw))
        out = self.masks.copy()
        out[1:3, 1:3] = out.max() + 1                      # 4 px: under 0.25 x a 10 px disk
        out[-50:, -50:] = np.where(out[-50:, -50:] == 0, out.max() + 2, out[-50:, -50:])   # far over 4 x
        return out, None, None


def test_auto_without_cellpose_weights_uses_correlation_and_says_so(tmp_path):
    mv, _ = make_movie(shape=(200, 64, 64), fps=10, n_cells=5, seed=4)
    write_movie(tmp_path / "d", "fov1", mv, 10.0, 1.0)
    s = _sess(tmp_path / "d", tmp_path / "run")
    assert not ca.cellpose_ready()                       # conftest gives the tests an empty model folder
    s.detect_rois(cell_diameter_um=10)
    assert s.ops[-1]["method"] == "correlation"          # the method used, not 'auto', is what a replay reads
    f = next(f for f in s.findings if f.code == "calcium.no_cellpose")
    assert f.severity == "info" and ("not downloaded" in f.message or "not installed" in f.message)


def test_cellpose_rois_from_mean_and_correlation_images(tmp_path, monkeypatch):
    mv, tr = make_movie(shape=(300, 96, 96), fps=10, n_cells=8, seed=5)
    write_movie(tmp_path / "d", "fov1", mv, 10.0, 1.0)
    s = _sess(tmp_path / "d", tmp_path / "run")
    s.motion_correct()
    stub = _StubCellpose(tr["masks"])
    monkeypatch.setattr(ca, "_cellpose_model", lambda: (stub, False))
    monkeypatch.setattr(ca, "cellpose_ready", lambda: True)
    monkeypatch.setattr(ca, "record_backend", lambda *a, **k: None)
    r = s.detect_rois(cell_diameter_um=10)["movies"][0]
    m = s.movies["fov1"]
    x, kw = stub.calls[0]
    assert x.shape == m.mean_img.shape + (2,) and kw["channel_axis"] == -1
    assert np.allclose(x[..., 0][m.valid], m.mean_img[m.valid]) and np.allclose(x[..., 1][m.valid], m.corr_img[m.valid])
    assert kw["diameter"] == pytest.approx(10.0) and kw["cellprob_threshold"] == ca.CELLPOSE_CELLPROB
    assert s.ops[-1]["method"] == "cellpose" and r["method"] == "cellpose"
    assert r["rois"] == len(np.unique(tr["masks"])) - 1                     # the two wrong-sized masks are dropped
    assert not (m.labels[~m.valid]).any()
    assert "Cellpose-SAM" in ca.methods_text(s.recipe()) and "calcium.no_cellpose" not in _codes(s)
    s.traces()                                            # the rest of the analysis runs on these ROIs
    assert len(m.rois) == r["rois"]


def test_cellpose_explicit_without_the_package_is_a_clear_error(tmp_path, monkeypatch):
    mv, _ = make_movie(shape=(120, 48, 48), fps=10, n_cells=3, seed=6)
    write_movie(tmp_path / "d", "fov1", mv, 10.0, 1.0)
    s = _sess(tmp_path / "d", tmp_path / "run")
    monkeypatch.setitem(sys.modules, "cellpose", None)                     # import fails
    monkeypatch.setattr(ca, "_CELLPOSE", {})
    with pytest.raises(CalciumError, match="cellpose"):
        s.detect_rois(method="cellpose", cell_diameter_um=10)


@pytest.mark.skipif(not (Path(os.environ.get("BA_TEST_CELLPOSE_MODELS", "/nonexistent")) / "cpsam_v2").is_file(),
                    reason="the Cellpose-SAM weights are not on this computer (BA_TEST_CELLPOSE_MODELS)")
def test_cellpose_real_model_finds_the_synthetic_cells(main, monkeypatch, tmp_path):
    monkeypatch.setenv("CELLPOSE_LOCAL_MODELS_PATH", os.environ["BA_TEST_CELLPOSE_MODELS"])
    monkeypatch.setattr(ca, "_CELLPOSE", {})
    _, tr, d = main
    s = _sess(d, tmp_path / "run")
    s.motion_correct()
    s.detect_rois(cell_diameter_um=10)
    m = s.movies["fov1"]
    assert s.ops[-1]["method"] == "cellpose"
    rec, prec, _ = roi_match(m.labels, _aligned_masks(tr, m), iou=0.3)
    assert rec >= 0.8 and prec >= 0.7, (rec, prec)


def test_active_means_more_than_background_sites_reach(tmp_path, monkeypatch):
    """Silent cells (half of them) are ROIs here (as cellpose finds them); 'active' is set against soma-sized
    background sites, so the silent cells are not called active even when neuropil gives them an 'event'."""
    mv, tr = make_movie(shape=(900, 160, 160), fps=10, n_cells=14, seed=11, silent_frac=0.5, neuropil_activity=0.8)
    write_movie(tmp_path / "d", "fov1", mv, 10.0, 1.0)
    s = _sess(tmp_path / "d", tmp_path / "run")
    stub = _StubCellpose(tr["masks"])
    stub.eval = lambda x, **kw: (tr["masks"].copy(), None, None)
    monkeypatch.setattr(ca, "_cellpose_model", lambda: (stub, False))
    monkeypatch.setattr(ca, "record_backend", lambda *a, **k: None)
    s.detect_rois(method="cellpose", cell_diameter_um=10)
    s.traces()
    r = s.events()["movies"][0]
    m = s.movies["fov1"]
    assert m.tr["bg"]["n"] >= ca.BG_SITES_MIN and r["active_level_sigma"] >= 3.0
    silent = tr["cells"].set_index("cell")["silent"] if "cell" in tr["cells"] else tr["cells"]["silent"]
    act = dict(zip(m.rois.label, m.rois.active))
    firing = [i + 1 for i, sl in enumerate(np.asarray(silent, bool)) if not sl and (i + 1) in act]
    quiet = [i + 1 for i, sl in enumerate(np.asarray(silent, bool)) if sl and (i + 1) in act]
    assert len(firing) >= 4 and len(quiet) >= 4
    assert sum(act[i] for i in firing) >= len(firing) - 1
    assert sum(act[i] for i in quiet) <= 1, {i: (act[i], m.rois.set_index("label").peak_sigma[i]) for i in quiet}
    assert "calcium.active_uncalibrated" not in _codes(s)

