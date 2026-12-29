"""Round 4, calcium (eval/RECENT-PAPERS-EVAL.md, round-3 next plan item 10): ROI detection on one-photon (miniscope)
movies. 'correlation' on a one-photon movie seeds on peak-to-noise ratio x local correlation of band-passed frames
(CNMF-E / Minian practice) against the null of the negative excursions, drops out-of-focus seeds and merges correlated
neighbours. Checked on synthetic one-photon movies with known cells; two-photon detection is unchanged."""

import numpy as np
import pytest
from scipy import ndimage as ndi

from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.calcium import CalciumSession, find_movies
from benchanalyst.synth_calcium import make_movie, write_movie


def _kernel(fps, tau):
    t = np.arange(int(6 * tau * fps) + 1) / fps
    k = np.exp(-t / tau) - np.exp(-t / 0.06)
    return k / k.max()


def one_photon_movie(T=600, Y=96, X=96, fps=20.0, d=10.0, n_cells=30, seed=0, n_oof=25, oof_amp=(6, 25),
                     amp=(2.5, 15.0), gain=4.0, read_noise=2.5, oof_only=False):
    """A miniscope-like movie: dense Gaussian-footprint cells (some overlapping) with sparse GCaMP-like transients of
    widely varying size, on a bright vignetted background that drifts slowly and with the population, plus
    out-of-focus cells (blurred over 2-3.5 cell radii, own activity), shot and read noise, 8-bit. Returns the movie,
    the cell centres (y, x) and which cells fired."""
    rng = np.random.default_rng(seed)
    pos = []
    for _ in range(20000):
        if len(pos) >= n_cells or oof_only:
            break
        p = rng.uniform(0.6 * d, [Y - 0.6 * d, X - 0.6 * d])
        if all(np.hypot(*(p - q)) >= 0.7 * d for q in pos):
            pos.append(p)
    pos = np.array(pos).reshape(-1, 2)
    N = len(pos)
    yy, xx = np.mgrid[0:Y, 0:X]
    sig = rng.uniform(0.85, 1.15, N) * d / 4
    A = np.exp(-((yy[None] - pos[:, 0, None, None]) ** 2 + (xx[None] - pos[:, 1, None, None]) ** 2)
               / (2 * sig[:, None, None] ** 2)).reshape(N, Y * X)
    rates = rng.uniform(0.05, 0.3, N)
    sp = (rng.random((T, N)) < rates / fps) * rng.uniform(0.6, 2.0, (T, N))
    amps = np.exp(rng.uniform(*np.log(amp), N))
    C = np.zeros((T, N))
    for i in range(N):
        C[:, i] = amps[i] * np.convolve(sp[:, i], _kernel(fps, rng.uniform(0.3, 0.7)))[:T]
    po = rng.uniform(0, [Y, X], (n_oof, 2))
    so = rng.uniform(2.0, 3.5, n_oof) * d / 2
    B = np.exp(-((yy[None] - po[:, 0, None, None]) ** 2 + (xx[None] - po[:, 1, None, None]) ** 2)
               / (2 * so[:, None, None] ** 2)).reshape(n_oof, -1)
    spo = (rng.random((T, n_oof)) < rng.uniform(0.05, 0.4, n_oof) / fps) * rng.uniform(0.6, 2.0, (T, n_oof))
    Co = np.stack([np.convolve(spo[:, i], _kernel(fps, 0.6))[:T] for i in range(n_oof)], 1) \
        * rng.uniform(*oof_amp, n_oof)
    r2 = ((yy - Y / 2) ** 2 + (xx - X / 2) ** 2) / (0.7 * max(Y, X)) ** 2
    fine = ndi.gaussian_filter(rng.standard_normal((Y, X)), d / 3)     # static tissue texture and a vessel (what
    field = 70 + 80 * np.exp(-r2) + 6 * fine / fine.std()              # motion correction registers on)
    a, c0 = rng.uniform(0, np.pi), rng.uniform(0.2, 0.8, 2) * [Y, X]
    field -= 15 * np.exp(-((yy - c0[0]) * np.cos(a) - (xx - c0[1]) * np.sin(a)) ** 2 / 4.5)
    t = np.arange(T) / fps
    pop = ndi.gaussian_filter1d(C.sum(1), fps) if N else np.zeros(T)
    glob = 1 + 0.04 * np.sin(2 * np.pi * t / 23) + 0.03 * pop / max(pop.max(), 1e-9)
    F = field.reshape(-1)[None] * glob[:, None] + C @ A + Co @ B
    F = rng.poisson(np.maximum(F, 0) * gain) / gain + rng.normal(0, read_noise, F.shape)
    mv = np.clip(np.round(F), 0, 255).astype(np.uint8).reshape(T, Y, X)
    return mv, pos, (sp > 0).any(0)


def f1(truth, det, thr):
    """one-to-one greedy centroid matching within thr px (closest pairs first), as the evaluation scorer"""
    if not len(truth) or not len(det):
        return 0.0
    D = np.hypot(truth[:, None, 0] - det[None, :, 0], truth[:, None, 1] - det[None, :, 1])
    ua, ub = set(), set()
    for _, i, j in sorted((D[i, j], i, j) for i, j in zip(*np.where(D <= thr))):
        if i not in ua and j not in ub:
            ua.add(i)
            ub.add(j)
    r, p = len(ua) / len(truth), len(ua) / len(det)
    return 2 * r * p / (r + p) if r + p else 0.0


@pytest.fixture(scope="module")
def onep(tmp_path_factory):
    d = tmp_path_factory.mktemp("onep1") / "data"
    mv, pos, active = one_photon_movie()
    write_movie(d, "m", mv, 20.0, None)
    return d, pos[active]


def _detect(d, tmp, modality, threshold="auto", motion=False):
    s = CalciumSession(ArtifactStore(tmp), d)
    s.figures = False
    s.load(find_movies(d), frame_rate_hz=20.0)
    if motion:
        s.motion_correct()
    r = s.detect_rois(method="correlation", cell_diameter_px=10, modality=modality, threshold=threshold)
    return s, s.movies["m"], r["movies"][0]


def test_one_photon_seeding_finds_most_active_cells(onep, tmp_path):
    d, truth = onep
    _, m1, r1 = _detect(d, tmp_path / "a", "one_photon")
    f_one = f1(truth, m1.rois[["y", "x"]].to_numpy(float), 5.0)
    assert r1["threshold"]["pnr_min"] > 0 and r1["threshold"]["corr_min"] > 0
    assert r1["threshold"]["null_percentile"] == 99.5
    # the two-photon seeding (soma-scale partial correlation) on the same movie: what one-photon movies got before
    _, m2, r2 = _detect(d, tmp_path / "b", "two_photon")
    f_two = f1(truth, m2.rois[["y", "x"]].to_numpy(float), 5.0)
    assert "pnr_min" not in (r2["threshold"] or {})
    assert f_one >= 0.7 and f_one > f_two + 0.12, (f_one, f_two)
    # ROIs are cell-sized and do not overlap (labels)
    a = m1.rois["area_px"].to_numpy()
    assert np.median(a) > 0.25 * np.pi * 25 and a.max() <= 2.5 * np.pi * 25


def test_auto_modality_from_the_images_uses_the_one_photon_seeding(onep, tmp_path):
    d, truth = onep
    s, m, r = _detect(d, tmp_path / "c", "auto", motion=True)
    assert m.modality == "one_photon" and m.modality_info["source"] == "the images"
    assert "pnr_min" in r["threshold"]
    assert f1(truth, m.rois[["y", "x"]].to_numpy(float), 5.0) >= 0.6
    assert "calcium.one_photon" in {f.code for f in s.findings}


def test_a_numeric_threshold_counts_robust_sd_above_the_null(onep, tmp_path):
    d, _ = onep
    _, m_lo, r_lo = _detect(d, tmp_path / "e", "one_photon", threshold="2.5")
    _, m_hi, r_hi = _detect(d, tmp_path / "f", "one_photon", threshold="8")
    assert r_lo["threshold"]["k_robust_sd_above_null"] == 2.5 and r_hi["threshold"]["null_percentile"] is None
    assert r_hi["threshold"]["pnr_min"] > r_lo["threshold"]["pnr_min"]
    assert len(m_hi.rois) < len(m_lo.rois)


def test_out_of_focus_activity_alone_gives_few_rois(tmp_path):
    """only blurred, out-of-focus sources (no cells in focus): the null threshold and the ring test keep them out"""
    mv, _, _ = one_photon_movie(seed=3, oof_only=True, n_oof=30, oof_amp=(10, 35))
    write_movie(tmp_path / "oof", "m", mv, 20.0, None)
    _, m, r = _detect(tmp_path / "oof", tmp_path / "g", "one_photon")
    assert len(m.rois) <= 3, r["threshold"]


def test_two_photon_detection_is_unchanged(tmp_path):
    mv, _ = make_movie(shape=(300, 96, 96), fps=10, n_cells=12, seed=2)
    write_movie(tmp_path / "d", "m", mv, 10.0, 1.0)
    s = CalciumSession(ArtifactStore(tmp_path / "r"), tmp_path / "d")
    s.figures = False
    s.load(find_movies(tmp_path / "d"))
    s.motion_correct()
    r = s.detect_rois(method="correlation", cell_diameter_um=10)["movies"][0]
    assert s.movies["m"].modality == "two_photon"
    assert r["threshold"]["k_robust_sd"] == 3.5 and "pnr_min" not in r["threshold"]


def test_the_recipe_records_the_seeding_and_replays(onep, tmp_path):
    from benchanalyst.assays.calcium import methods_text, replay
    d, _ = onep
    s, m, _ = _detect(d, tmp_path / "h", "one_photon")
    op = next(o for o in s.ops if o["op"] == "detect_rois")
    assert op["seeding"] == "one_photon"
    assert "CNMF-E" in methods_text({"ops": s.ops})
    s2 = replay({"ops": s.ops}, d, ArtifactStore(tmp_path / "h2"))
    assert len(s2.movies["m"].rois) == len(m.rois)
