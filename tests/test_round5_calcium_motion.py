"""Motion correction on low-structure one-photon movies (round 5): the registration image (vignetting divided out,
tapered edges, cell-scale band-pass, fixed pattern removed) and the weak-peak check."""

import numpy as np
import pytest

from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import calcium as ca
from benchanalyst.assays.calcium import CalciumSession, find_movies
from benchanalyst.synth_calcium import make_1p_motion_movie, write_movie


def _correct(tmp_path, mv, fps=20.0):
    d = tmp_path / "data"
    write_movie(d, "fov", mv, fps, None)
    s = CalciumSession(ArtifactStore(tmp_path / "run"), d)
    s.figures = False
    s.load(find_movies(d))
    r = s.motion_correct()["movies"][0]
    return s, s.movies["fov"], r


def _err(est, true):
    e = est + true
    e -= np.median(e, 0)
    return np.hypot(*e.T)


def test_low_structure_one_photon_movie_is_registered_despite_vignetting_and_sensor_pattern(tmp_path):
    mv, sh = make_1p_motion_movie(T=160, Y=96, X=96, n_cells=25, seed=0, dust=0, jumps=((80, (5, -4)),))
    s, m, r = _correct(tmp_path, mv)
    e = _err(m.shifts, sh)
    # vignetting, a column pattern and hot pixels stay in place while faint tissue moves
    assert np.percentile(e, 95) < 1.0, (np.sqrt((e ** 2).mean()), e.max())
    assert np.abs(sh).max() > 4
    reg = r["registration"]
    assert not reg["unreliable"]
    assert m.qc["motion"]["peak_strength_median"] > ca.MOTION_PEAK_MIN


def test_a_movie_without_structure_is_reported_not_corrected_at_random(tmp_path):
    rng = np.random.default_rng(1)
    mv = np.clip(rng.poisson(60, (120, 64, 64)), 0, 255).astype(np.uint8)       # shot noise only: nothing to lock on
    s, m, r = _correct(tmp_path, mv)
    codes = {f.code for f in s.findings}
    assert "calcium.motion_unreliable" in codes
    assert r["registration"]["unreliable"]
    assert np.abs(m.shifts).max() == 0                  # left uncorrected, not moved at random
    assert not m.qc["motion"]["failed_frames"]          # not every frame turned into an artifact frame


def test_weak_single_frames_are_registered_as_a_mean_or_interpolated(tmp_path):
    mv, sh = make_1p_motion_movie(T=160, Y=96, X=96, n_cells=25, seed=2, dust=0, jumps=())
    mv = mv.copy()
    rng = np.random.default_rng(3)
    for t in (40, 41, 100):                             # three frames lose their structure (a dropped/blank frame)
        mv[t] = np.clip(rng.poisson(float(mv[t].mean()), mv[t].shape), 0, 255)
    s, m, r = _correct(tmp_path, mv)
    e = _err(m.shifts, sh)
    good = np.setdiff1d(np.arange(160), [40, 41, 100])
    assert np.percentile(e[good], 95) < 1.0
    q = m.qc["motion"]
    assert {40, 41, 100} <= set(q["weak_frames"]) | set(q["averaged_frames"]) | set(q["failed_frames"])
    assert e[[40, 41, 100]].max() < 2.5                  # interpolated from the neighbours, not a random peak


@pytest.mark.parametrize("seed", [3])
def test_two_photon_registration_still_subpixel(tmp_path, seed):
    from benchanalyst.synth_calcium import make_movie
    mv, tr = make_movie(shape=(200, 96, 96), fps=10, n_cells=12, seed=seed, drift_px=2.5, jump=(100, (4, -3)))
    s, m, r = _correct(tmp_path, mv, fps=10.0)
    e = _err(m.shifts, tr["shifts"])
    assert e.max() < 0.35
