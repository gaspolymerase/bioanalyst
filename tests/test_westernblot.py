import json

import numpy as np
import pandas as pd
import pytest

import benchanalyst.tools_westernblot  # noqa: F401  (registers the wb_ tools)
from benchanalyst import agent
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.westernblot import WbError, WesternBlotSession, find_images, methods_text, replay
from benchanalyst.synth_westernblot import kda_row, make_blot, truth_path
from conftest import ScriptedClient

PLANTS = ("saturated_band", "uneven_loading", "smile", "missing_lane")


def _session(d, tmp, figures=False, **load):
    s = WesternBlotSession(ArtifactStore(tmp))
    s.figures = figures
    s.load(find_images(d), **load)
    return s


def _run_separate(s, n_lanes=8, background="rolling_ball"):
    """Lanes on the loading control (strong, even bands), copied to the target image of the same membrane."""
    s.detect_lanes("blot1_GAPDH", n_lanes=n_lanes)
    s.detect_lanes("blot1_pAKT", lanes_from="blot1_GAPDH")
    s.detect_bands("blot1_GAPDH", "GAPDH")
    s.detect_bands("blot1_pAKT", "pAKT")
    s.quantify("blot1_GAPDH", "GAPDH", background=background)
    q = s.quantify("blot1_pAKT", "pAKT", background=background)
    return q, s.normalize("blot1_pAKT", "pAKT", "blot1_GAPDH", "GAPDH", control_lanes=[1])


def _errors(norm, truth):
    tr = truth.set_index("lane")["target_over_loading"]
    return {x["lane"]: abs(x["normalized"] / tr[x["lane"]] - 1) for x in norm["lanes"]
            if x["normalized"] is not None and x["lane"] != 1 and np.isfinite(tr[x["lane"]])}


PLANTED_CODES = {"wb.saturated_band", "wb.uneven_loading", "wb.band_skew", "wb.missing_band", "wb.empty_lane",
                 "wb.lane_count_mismatch"}


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_normalized_ratios_recovered_separate_images(seed, tmp_path):
    d = tmp_path / "blot"
    truth = make_blot(d, seed=seed)
    s = _session(d, tmp_path / "run")
    assert not any(b.inverted for b in s.blots.values())
    assert s.blots["blot1_pAKT"].ceiling == 65535
    _, norm = _run_separate(s)
    err = _errors(norm, truth)
    assert len(err) == 7
    # the errors come from background blotches under the weaker bands, and from the control lane, which
    # every lane is divided by (over 20 seeds: median 3.9% per lane, 90th percentile 7.4%)
    assert np.median(list(err.values())) < 0.08, err
    assert max(err.values()) < 0.2, err
    for k in range(1, 9):
        assert s.store.get(f"wb/blot1_pAKT/lane{k}/pakt/density").value > 0
        assert s.store.get(f"wb/blot1_GAPDH/lane{k}/gapdh/density").value > 0
        assert s.store.get(f"wb/blot1_pAKT/lane{k}/pakt/normalized") is not None
    assert s.store.get("wb/blot1_pAKT/lane1/pakt/normalized").value == pytest.approx(1.0)
    codes = {f.code for f in s.verify()}
    assert not codes & PLANTED_CODES, codes


def test_single_image_and_inverted_film(tmp_path):
    # target and loading control in one image, two row windows
    d = tmp_path / "single"
    truth = make_blot(d, seed=4, layout="single")
    s = _session(d, tmp_path / "r1")
    s.detect_lanes("blot1", n_lanes=8)
    s.detect_bands("blot1", "pAKT", position=int(kda_row(60)), window=15)
    s.detect_bands("blot1", "GAPDH", position=int(kda_row(37)), window=15)
    s.quantify("blot1", "pAKT")
    s.quantify("blot1", "GAPDH")
    err = _errors(s.normalize("blot1", "pAKT", "blot1", "GAPDH"), truth)
    assert np.median(list(err.values())) < 0.05, err
    # without a window the image has two strong band rows: the row found in most lanes is used, with a warning that
    # names the other row (it used to refuse)
    r = s.detect_bands("blot1", "other")
    f = next(f for f in s.findings if f.code == "wb.band_row_assumed")
    assert f.severity == "warn" and "most lanes" in r["window_source"] and f.evidence["others"]
    assert min(abs((r["window"][0] + r["window"][1]) // 2 - int(kda_row(k))) for k in (60, 37)) < 10

    # a scanned film: 8-bit PNG, dark bands on a light background, inverted on load
    d2 = tmp_path / "film"
    truth2 = make_blot(d2, seed=5, inverted=True)
    s2 = _session(d2, tmp_path / "r2")
    assert all(b.inverted and b.ceiling == 255 for b in s2.blots.values())
    _, norm = _run_separate(s2)
    err = _errors(norm, truth2)
    assert np.median(list(err.values())) < 0.06, err
    assert "background brighter" in s2.describe()["blots"][0]["inverted_source"]


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_planted_problems_flagged_and_saturated_band_refused(seed, tmp_path):
    d = tmp_path / "blot"
    truth = make_blot(d, seed=seed, plant=PLANTS)
    sat = int(truth.lane[truth.planted == "saturated_band"].iloc[0])
    miss = int(truth.lane[truth.planted == "missing_lane"].iloc[0])
    s = _session(d, tmp_path / "run")
    q, norm = _run_separate(s)
    found = {}
    for f in s.verify():
        for smp in f.samples:
            found.setdefault(smp, set()).add((f.code, f.severity))
    # saturated band: blocked, no density, its lane not normalized
    assert ("wb.saturated_band", "block") in found[f"blot1_pAKT/lane{sat}/pakt"]
    assert f"lane{sat}" in q["refused"]
    assert s.store.get(f"wb/blot1_pAKT/lane{sat}/pakt/density") is None
    assert s.store.get(f"wb/blot1_pAKT/lane{sat}/pakt/normalized") is None
    assert s.store.get(f"wb/blot1_pAKT/lane{sat}/pakt/saturated_pct").value > 1
    st = {x["lane"]: x["status"] for x in norm["lanes"]}
    assert st[sat].startswith("refused: saturated")
    # missing lane: no band for either protein, flagged as an empty lane, not normalized
    assert ("wb.missing_band", "warn") in found[f"blot1_pAKT/lane{miss}/pakt"]
    assert ("wb.missing_band", "warn") in found[f"blot1_GAPDH/lane{miss}/gapdh"]
    assert ("wb.empty_lane", "warn") in found[f"lane{miss}"]
    assert s.store.get(f"wb/blot1_pAKT/lane{miss}/pakt/normalized") is None
    # uneven loading and the smile
    assert ("wb.uneven_loading", "warn") in found["blot1_GAPDH/gapdh"]
    assert any(("wb.band_skew", "warn") in v for k, v in found.items() if k.startswith("blot1_"))
    # only the planted lanes lose their bands; the rest are still recovered despite the smile
    missing = {smp for smp, v in found.items() for c, _ in v if c == "wb.missing_band"}
    assert missing == {f"blot1_pAKT/lane{miss}/pakt", f"blot1_GAPDH/lane{miss}/gapdh"}
    err = _errors(norm, truth)
    assert set(err) == set(range(2, 9)) - {sat, miss}
    assert np.median(list(err.values())) < 0.1, err


def test_flat_top_below_the_ceiling_is_saturation(tmp_path):
    """A band clipped below the bit-depth ceiling (an export that rescaled, a scanner limit) still shows as
    many pixels sharing the image maximum."""
    import tifffile
    d = tmp_path / "blot"
    truth = make_blot(d, seed=3)
    img = tifffile.imread(d / "blot1_pAKT.tif")
    strongest = int(truth.lane[truth.target_amplitude.idxmax()])
    cap = int(np.percentile(img, 99.7))          # clips the top of the strongest band(s) only
    tifffile.imwrite(d / "blot1_pAKT.tif", np.minimum(img, cap).astype(np.uint16))
    s = _session(d, tmp_path / "run")
    q, _ = _run_separate(s)
    assert f"lane{strongest}" in q["refused"]
    f = [x for x in s.findings if x.code == "wb.saturated_band"]
    assert f and "image maximum" in f[0].message
    # a saturated control lane: the unsaturated lanes' ratios are kept (not relative to it), saturated lanes marked
    norm = s.normalize("blot1_pAKT", "pAKT", "blot1_GAPDH", "GAPDH", control_lanes=[strongest])
    assert all(x["normalized"] is None for x in norm["lanes"]) and "no usable control lane" in norm["note"]
    assert [x for x in s.findings if x.code == "wb.no_usable_control"]


def test_ladder_molecular_weight_labels_and_replicate_blots(tmp_path):
    d = tmp_path / "ladder"
    truth = make_blot(d, seed=6, layout="single", ladder=True)
    s = _session(d, tmp_path / "r1")
    s.detect_lanes("blot1", n_lanes=9)
    lad = s.ladder("blot1", 1, [250, 150, 100, 75, 50, 37, 25, 20, 15, 10])
    assert lad["r2"] > 0.995
    assert abs(s.row_for_kda("blot1", 60) - truth.target_row.iloc[0]) < 3
    r = s.detect_bands("blot1", "pAKT", mw_kda=60, window=15)
    assert [x["lane"] for x in r["lanes"]] == list(range(2, 10))      # the ladder lane is left out
    s.detect_bands("blot1", "GAPDH", mw_kda=37, window=15)
    s.quantify("blot1", "pAKT")
    s.quantify("blot1", "GAPDH")
    err = _errors(s.normalize("blot1", "pAKT", "blot1", "GAPDH", control_lanes=[2]), truth.assign(lane=truth.lane))
    assert np.median(list(err.values())) < 0.05

    # two blots of the same samples = two replicates per sample; given lane boundaries and labels
    labels = ["ctrl", "A", "A", "B", "B", "C", "C", "D"]
    sess = WesternBlotSession(ArtifactStore(tmp_path / "r2"))
    sess.figures = False
    truths = []
    for i, seed in enumerate((7, 8), 1):
        di = tmp_path / f"rep{i}"
        truths.append(make_blot(di, seed=seed, blot=f"blot{i}"))
    sess.load(find_images(tmp_path / "rep1") + find_images(tmp_path / "rep2"))
    for i in (1, 2):
        bounds = [[c - 14, c + 14] for c in truths[i - 1].center_x]
        sess.detect_lanes(f"blot{i}_GAPDH", lane_boundaries=bounds, lane_labels=labels)
        sess.detect_lanes(f"blot{i}_pAKT", lanes_from=f"blot{i}_GAPDH")
        sess.detect_bands(f"blot{i}_GAPDH", "GAPDH")
        sess.detect_bands(f"blot{i}_pAKT", "pAKT")
        sess.quantify(f"blot{i}_GAPDH", "GAPDH", background="linear")
        sess.quantify(f"blot{i}_pAKT", "pAKT", background="linear")
        sess.normalize(f"blot{i}_pAKT", "pAKT", f"blot{i}_GAPDH", "GAPDH")
    summ = {r["label"]: r for r in sess.summarize("pAKT")["samples"]}
    assert summ["A"]["n_blots"] == 2 and summ["ctrl"]["normalized_mean"] == pytest.approx(1.0)
    # lanes 2 and 3 (both "A") are averaged within each blot first, then across the two blots
    want = np.mean([(t.set_index("lane").target_over_loading[2] + t.set_index("lane").target_over_loading[3]) / 2
                    for t in truths])
    assert abs(summ["A"]["normalized_mean"] / want - 1) < 0.1
    assert sess.store.get("wb/sample/A/pakt/n_blots").value == 2
    assert "wb.single_blot" not in {f.code for f in sess.findings}
    text = methods_text(sess.recipe())
    for want_txt in ("straight baseline", "loading-control", "control lane(s) 1", "set by hand", "blots as replicates"):
        assert want_txt in text, (want_txt, text)


def test_agent_run_end_to_end_and_replay(tmp_path):
    d = tmp_path / "blot"
    truth = make_blot(d, seed=1, plant=PLANTS)
    sat = int(truth.lane[truth.planted == "saturated_band"].iloc[0])
    miss = int(truth.lane[truth.planted == "missing_lane"].iloc[0])
    good = next(k for k in range(2, 9) if k not in (sat, miss))
    labels = list(truth.label)

    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "lane not reported, or reported with a caveat"})
                for f in res["open_findings"]] or [("list_artifacts", {"prefix": "wb/"})]

    report = (f"pAKT was normalized to GAPDH in each lane and expressed relative to the control lane. Lane {good}: "
              f"[[wb/blot1_pAKT/lane{good}/pakt/normalized]] (pAKT density "
              f"[[wb/blot1_pAKT/lane{good}/pakt/density]], GAPDH [[wb/blot1_GAPDH/lane{good}/gapdh/density]]). Lane "
              f"{sat} is saturated and not quantified; lane {miss} is empty. GAPDH varied "
              f"[[wb/blot1_GAPDH/gapdh/loading_max_over_min]]-fold across lanes. "
              "[[wb/blot1_pAKT/fig/overlay]]")
    steps = [
        [("read_file", {"name": "task.md"})],
        [("wb_load", {})],
        [("wb_detect_lanes", {"blot": "blot1_GAPDH", "n_lanes": 8, "lane_labels": labels})],
        [("wb_detect_lanes", {"blot": "blot1_pAKT", "lanes_from": "blot1_GAPDH"})],
        [("wb_detect_bands", {"blot": "blot1_GAPDH", "target": "GAPDH"}),
         ("wb_detect_bands", {"blot": "blot1_pAKT", "target": "pAKT"})],
        [("wb_quantify", {"blot": "blot1_GAPDH", "target": "GAPDH"}),
         ("wb_quantify", {"blot": "blot1_pAKT", "target": "pAKT"})],
        [("wb_normalize", {"target_blot": "blot1_pAKT", "target": "pAKT", "loading_blot": "blot1_GAPDH",
                           "loading": "GAPDH", "control_lanes": [1]})],
        [("wb_write_table", {"filename": "ratios.csv", "what": "lanes"})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": report})],
    ]
    out = tmp_path / "run"
    meta = agent.analyze(d, out, AgentConfig(max_turns=20), client=ScriptedClient(steps))
    assert meta["finished"], meta
    assert meta["tool_errors"] == 0
    df = pd.read_csv(out / "ratios.csv").set_index("lane")
    assert {"target_over_loading", "label", "status"} <= set(df.columns)
    tr = truth.set_index("lane").target_over_loading
    ok = df.index[df.target_over_loading.notna()]
    assert set(ok) == set(range(1, 9)) - {sat, miss}
    assert np.median([abs(df.target_over_loading[k] / tr[k] - 1) for k in ok if k != 1]) < 0.1
    assert df.status[sat].startswith("refused") and df.status[miss].startswith("refused")
    rep = (out / "report.md").read_text()
    assert "[[" not in rep and "wb.saturated_band" in rep and "wb.uneven_loading" in rep
    figs = [x["id"] for x in json.loads((out / "artifacts.json").read_text()) if x["kind"] == "figure"]
    assert "wb/blot1_pAKT/fig/overlay" in figs and "wb/blot1_GAPDH/fig/overlay" in figs
    assert truth_path(d).exists() and not (d / truth_path(d).name).exists()

    # replay the recorded recipe without the model: the same numbers
    recipe = json.loads((out / "recipe.json").read_text())["assays"]["westernblot"]
    replay(recipe, d, ArtifactStore(tmp_path / "rep"))
    a = {x["id"]: x["value"] for x in json.loads((out / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith("wb/")}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep" / "artifacts.json").read_text())
         if x["kind"] == "number"}
    assert a == b and len(a) > 50
    text = methods_text(json.loads((out / "recipe.json").read_text()))
    assert "8 lanes on a regular grid" in text and "taken from blot1_GAPDH" in text
    assert "rolling-ball" in text and "1% of their pixels" in text and "control lane(s) 1" in text


def test_tool_errors_are_readable(tmp_path):
    from benchanalyst import tools as T
    d = tmp_path / "blot"
    make_blot(d, seed=0)
    ws = T.Workspace(d, tmp_path / "out")
    txt, err = T.execute(ws, "wb_detect_lanes", {"blot": "x"})
    assert err and "wb_load" in txt
    T.execute(ws, "wb_load", {})
    txt, err = T.execute(ws, "wb_quantify", {"blot": "blot1_pAKT", "target": "pAKT"})
    assert err and "wb_detect_bands" in txt
    txt, err = T.execute(ws, "wb_detect_bands", {"blot": "blot1_pAKT", "target": "pAKT"})
    assert err and "detect lanes" in txt
    txt, err = T.execute(ws, "wb_detect_lanes", {"blot": "nope", "n_lanes": 8})
    assert err and "blot1_GAPDH" in txt


def test_blot_folder_told_from_ihc_by_its_sheet(tmp_path):
    from benchanalyst.assays.westernblot import is_blot_folder
    from benchanalyst.synth_ihc import make_images
    make_blot(tmp_path / "blot", seed=0)
    make_images(tmp_path / "ihc", seed=1, n_images=2, n_samples=1, size=128)
    assert is_blot_folder(tmp_path / "blot")
    assert not is_blot_folder(tmp_path / "ihc")


def _irregular_blot(path, seed=0):
    """The layout of a real NIR scan (LI-COR cPARP, Mendeley vwcy56z5jh, lot 3): flat dark background, a
    bright marker lane set apart from the samples (an empty well between), weak sample bands, one sample
    well off the regular comb. Returns the sample-lane centres and band amplitudes."""
    import tifffile
    from benchanalyst.synth_westernblot import LADDER_KDA, _lane_shape
    rng = np.random.default_rng(seed)
    pitch, marker = 36.0, 30.0
    centers = [marker + pitch * (k + 2) for k in range(7)]       # lane 2 left empty
    centers[2] += 7.0                                            # one sample loaded off-centre
    amps = [0.03, 0.035, 0.03, 0.06, 0.065, 0.1, 0.11]
    bands = [(kda_row(m), marker, 0.6) for m in LADDER_KDA]      # 10 marker bands, each ~20x the weakest sample
    bands += [(kda_row(60), c, a) for c, a in zip(centers, amps)]
    h, w = 310, int(centers[-1] + 40)
    yy, xs = np.arange(h)[:, None].astype(float), np.arange(w, dtype=float)
    sig = np.full((h, w), 0.01)
    for row, cx, a in bands:
        sig = sig + a * np.exp(-0.5 * ((yy - row) / 3.0) ** 2) * _lane_shape(xs, cx, half_width=10.0)[None, :]
    sig = np.clip(sig + rng.normal(0, 0.0005, (h, w)), 0, 1)
    tifffile.imwrite(path, np.round(65535 * sig).astype(np.uint16))
    return centers, amps


def test_lanes_found_next_to_a_bright_marker_and_off_the_comb(tmp_path):
    d = tmp_path / "irr"
    d.mkdir()
    centers, amps = _irregular_blot(d / "blot.tif")
    s = _session(d, tmp_path / "run")
    lanes = s.detect_lanes("blot", n_lanes=9)
    got = {ln["lane"]: (ln["x0"] + ln["x1"]) / 2 for ln in lanes["lanes"]}
    for k, c in enumerate(centers, 3):
        assert abs(got[k] - c) < 3, (k, got[k], c)
    assert "wb.uneven_lane_spacing" in {f.code for f in s.findings}
    s.detect_bands("blot", "pAKT", position=int(round(kda_row(60))), window=15, lanes=list(range(3, 10)))
    q = s.quantify("blot", "pAKT")
    dens = np.array([x["density"] for x in q["lanes"]], float)
    rel = (dens / dens.sum()) / (np.array(amps) / sum(amps))
    assert np.all(np.abs(rel - 1) < 0.15), rel
