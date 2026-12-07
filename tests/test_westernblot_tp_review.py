"""Western blot: total-protein normalization, linear range, film scans, Image Studio's border-median background,
the interactive review (review_blot), new versions without the model (revise.regate) and the blot figure panel."""

import json

import numpy as np
import pandas as pd
import pytest

import benchanalyst.tools_westernblot  # noqa: F401  (registers the wb_ tools and the regate hook)
from benchanalyst import agent
from benchanalyst import tools as T
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import westernblot as wbm
from benchanalyst.assays.westernblot import WbError, WesternBlotSession, find_images, methods_text, replay
from benchanalyst.synth_westernblot import _lane_shape, make_blot
from conftest import ScriptedClient


def _session(d, tmp, figures=False, **load):
    s = WesternBlotSession(ArtifactStore(tmp))
    s.figures = figures
    s.load(find_images(d), **load)
    return s


def _bands(s, background="rolling_ball"):
    s.detect_lanes("blot1_GAPDH", n_lanes=8)
    s.detect_lanes("blot1_pAKT", lanes_from="blot1_GAPDH")
    s.detect_bands("blot1_GAPDH", "GAPDH")
    s.detect_bands("blot1_pAKT", "pAKT")
    s.quantify("blot1_GAPDH", "GAPDH", background=background)
    return s.quantify("blot1_pAKT", "pAKT", background=background)


# ------------------------------------------------------------------ background
def test_border_median_is_image_studios_median_background():
    rng = np.random.default_rng(0)
    img = rng.normal(10, 1, (60, 50))
    img[20:30, 10:30] += 100                       # the band
    img[17:20, 10:30] = 5.0                        # top border
    img[30:33, 10:30] = 7.0                        # bottom border
    img[20:30, 7:10] = 50.0                        # left border
    img[20:30, 30:33] = 50.0                       # right border
    assert wbm.border_median(img, 10, 30, 20, 30, 3, "top_bottom") == (6.0, 120)
    assert wbm.border_median(img, 10, 30, 20, 30, 3, "left_right") == (50.0, 60)
    lvl, n = wbm.border_median(img, 10, 30, 20, 30, 3, "all")
    assert n == 180 and lvl == pytest.approx(7.0)
    # a box at the image edge keeps the sides it has
    assert wbm.border_median(img, 0, 10, 0, 10, 3, "top_bottom")[1] == 30


def test_quantify_border_median_matches_box_sum_minus_background(tmp_path):
    d = tmp_path / "blot"
    make_blot(d, seed=2)
    s = _session(d, tmp_path / "run")
    q = _bands(s, background="border_median")
    b = s.blots["blot1_pAKT"]
    for ln in q["lanes"][:3]:
        r = s.bands[("blot1_pAKT", "pakt")]["lanes"][ln["lane"]]
        x0, x1, y0, y1 = r["x0"], r["x1"], r["top"], r["bottom"] + 1
        bg, _ = wbm.border_median(b.signal, x0, x1, y0, y1, 3, "top_bottom")
        want = b.signal[y0:y1, x0:x1].sum() - bg * (y1 - y0) * (x1 - x0)
        assert ln["density"] == pytest.approx(want, rel=1e-6)
    q2 = s.quantify("blot1_pAKT", "pAKT", background="border_median", border_segments="left_right", border_px=2)
    assert q2["border_segments"] == "left_right" and q2["border_px"] == 2
    with pytest.raises(WbError, match="border_segments"):
        s.quantify("blot1_pAKT", "pAKT", background="border_median", border_segments="sides")
    txt = methods_text(s.recipe())
    assert "3-px border outside the band box" in txt and "left/right segments" in txt


# ------------------------------------------------------------------ total protein
@pytest.mark.parametrize("seed,offset", [(0, 13), (1, -9), (3, 0)])
def test_total_protein_normalization_recovers_truth(seed, offset, tmp_path):
    d = tmp_path / "blot"
    truth = make_blot(d, seed=seed, total_protein=True, tp_offset=offset).set_index("lane")
    s = _session(d, tmp_path / "run")
    _bands(s)
    tp = s.total_protein("blot1_TP", target_blot="blot1_pAKT")
    assert abs(tp["registration"]["dx"] - offset) <= 2, tp["registration"]
    fac = {x["lane"]: x["factor"] for x in tp["lanes"]}
    for k, f in fac.items():
        assert f == pytest.approx(truth.tp_factor[k], rel=0.06), (k, f, truth.tp_factor[k])
    n = s.normalize("blot1_pAKT", "pAKT", "blot1_TP", "total_protein", control_lanes=[1])
    err = [abs(x["normalized"] / truth.target_over_tp[x["lane"]] - 1) for x in n["lanes"] if x["lane"] != 1]
    assert np.median(err) < 0.08 and max(err) < 0.2, err
    assert s.store.get("wb/blot1_pAKT/lane1/pakt/normalized").value == pytest.approx(1.0)
    assert s.store.get("wb/blot1_TP/lane3/total_protein/factor") is not None
    assert s.store.get("wb/blot1_pAKT/lane3/pakt/tp_normalized_signal") is not None
    lt = s.lanes_table()
    assert "tp_factor" in lt.columns and set(lt.loading) == {"total_protein"}
    codes = {f.code for f in s.verify()}
    assert not codes & {"wb.uneven_total_protein", "wb.tp_lane_mismatch", "wb.tp_saturated"}, codes
    txt = methods_text(s.recipe())
    assert "Total protein on blot1_TP was measured per whole lane" in txt
    assert "total-protein normalization factor" in txt
    # the replayed recipe gives the same numbers
    r = replay(s.recipe(), d, ArtifactStore(tmp_path / "rep"))
    assert r.store.get("wb/blot1_pAKT/lane4/pakt/normalized").value == pytest.approx(
        s.store.get("wb/blot1_pAKT/lane4/pakt/normalized").value)


def test_total_protein_uneven_loading_offsets_and_mismatch(tmp_path):
    d = tmp_path / "blot"
    truth = make_blot(d, seed=4, total_protein=True, tp_offset=11, plant=["uneven_loading"]).set_index("lane")
    s = _session(d, tmp_path / "run")
    _bands(s)
    # a given offset
    tp = s.total_protein("blot1_TP", target_blot="blot1_pAKT", offset_px=11)
    assert tp["registration"]["source"] == "given"
    f = next(x for x in s.findings if x.code == "wb.uneven_total_protein")
    lo = int(truth.loading.idxmin())
    assert lo in f.evidence["factors"] and f.evidence["factors"][lo] < 0.67
    n = s.normalize("blot1_pAKT", "pAKT", "blot1_TP", "total_protein")
    err = [abs(x["normalized"] / truth.target_over_tp[x["lane"]] - 1) for x in n["lanes"] if x["lane"] != 1]
    assert np.median(err) < 0.1, err            # total protein corrects the uneven loading
    # lanes detected on the stain itself with a wrong count: the mismatch is reported
    s.detect_lanes("blot1_TP", n_lanes=9)
    s.total_protein("blot1_TP", target_blot="blot1_pAKT")
    assert "wb.tp_lane_mismatch" in {x.code for x in s.findings}
    s.detect_lanes("blot1_TP", n_lanes=8)
    tp = s.total_protein("blot1_TP", target_blot="blot1_pAKT")
    assert tp["registration"]["source"] == "lanes found on both images"
    assert abs(tp["registration"]["dx"] - 11) < 3
    assert "wb.tp_lane_mismatch" not in {x.code for x in s.findings}
    with pytest.raises(WbError, match="wb_total_protein"):
        s.normalize("blot1_pAKT", "pAKT", "blot1_GAPDH", "total_protein")


def test_saturated_total_protein_lane_blocks_its_normalization(tmp_path):
    import tifffile
    d = tmp_path / "blot"
    make_blot(d, seed=5, total_protein=True, tp_offset=6)
    img = tifffile.imread(d / "blot1_TP.tif").astype(float)
    img[60:200, 30 + 6 + 36 * 2 + 4:30 + 6 + 36 * 3 - 4] = 65535          # lane 3 clipped
    tifffile.imwrite(d / "blot1_TP.tif", img.astype(np.uint16))
    s = _session(d, tmp_path / "run")
    _bands(s)
    tp = s.total_protein("blot1_TP", target_blot="blot1_pAKT")
    assert {x["lane"]: x["status"] for x in tp["lanes"]}[3] == "saturated"
    assert ("wb.tp_saturated", "block") in {(f.code, f.severity) for f in s.findings}
    n = s.normalize("blot1_pAKT", "pAKT", "blot1_TP", "total_protein")
    st = {x["lane"]: x["status"] for x in n["lanes"]}
    assert st[3] == "refused: saturated total protein"
    assert s.store.get("wb/blot1_pAKT/lane3/pakt/normalized") is None


# ------------------------------------------------------------------ linear range
def _series_blot(path, loads, samples, seed=0):
    """A loading series (lanes 1..len(loads)) then sample lanes with given loads; band signal saturates with
    load: A = 0.6 (1 - exp(-load / 25)) (linear within ~10% up to ~5-10 ug)."""
    import tifffile
    rng = np.random.default_rng(seed)
    allloads = list(loads) + list(samples)
    pitch, margin = 36.0, 30.0
    centers = [margin + pitch * (k + 0.5) for k in range(len(allloads))]
    h, w = 200, int(2 * margin + len(allloads) * pitch)
    yy, xs = np.arange(h)[:, None].astype(float), np.arange(w, dtype=float)
    sig = np.full((h, w), 0.03)
    for c, ld in zip(centers, allloads):
        a = 0.6 * (1 - np.exp(-ld / 25.0))
        sig = sig + a * np.exp(-0.5 * ((yy - 100) / 4.0) ** 2) * _lane_shape(xs, c)[None, :]
    sig = np.clip(sig + rng.normal(0, 0.001, (h, w)), 0, 1)
    tifffile.imwrite(path, np.round(65535 * sig).astype(np.uint16))


def test_linear_range_from_a_loading_series_flags_bands_outside(tmp_path):
    d = tmp_path / "series"
    d.mkdir()
    loads = [1.25, 2.5, 5, 10, 20, 40, 60]
    _series_blot(d / "blot.tif", loads, samples=[4, 55])
    s = _session(d, tmp_path / "run", figures=True)
    s.detect_lanes("blot", n_lanes=9)
    s.detect_bands("blot", "actin", position=100, window=15)
    s.quantify("blot", "actin")
    r = s.linear_range("blot", "actin", {str(i + 1): v for i, v in enumerate(loads)}, unit="ug")
    lr = r["linear_range"]
    assert lr["min_load"] == 1.25 and 5 <= lr["max_load"] <= 20 and lr["r2"] >= 0.98, r
    assert r["outside"] == {"blot/lane9/actin": "above"}       # the 55 ug sample; the 4 ug sample is inside
    codes = {f.code for f in s.findings}
    assert "wb.outside_linear_range" in codes and "wb.series_nonlinear" in codes
    assert s.store.get("wb/blot/actin/linear_range/max_load").value == lr["max_load"]
    assert s.store.get("wb/blot/actin/fig/linear_range") is not None
    assert "linear range of actin on blot was taken from a loading series" in methods_text(s.recipe())
    with pytest.raises(WbError, match="at least 3"):
        s.linear_range("blot", "actin", {"1": 1, "2": 2})


def test_linear_window_rejects_a_curve():
    x = np.array([1, 2, 4, 8, 16, 32.0])
    assert wbm.linear_window(x, 3 * x + 1)[:2] == (0, 5)
    sat = 1 - np.exp(-x / 4)
    i, j, *_ = wbm.linear_window(x, sat)
    assert j <= 3
    assert wbm.linear_window(x, np.array([5, 1, 7, 2, 9, 1.0])) is None


# ------------------------------------------------------------------ film
def test_film_scan_flagged_and_flat_top_found(tmp_path):
    d = tmp_path / "film"
    truth = make_blot(d, seed=6, film=True, plant=["saturated_band"])
    sat = int(truth.lane[truth.planted == "saturated_band"].iloc[0])
    s = _session(d, tmp_path / "run")
    desc = s.describe()["blots"]
    assert all(b["film_like"] and b["inverted"] and b["dtype"] == "uint8" for b in desc)
    _bands(s)
    by = {}
    for f in s.verify():
        for smp in f.samples:
            by.setdefault(smp, set()).add(f.code)
    assert "wb.film_nonlinear" in by["blot1_pAKT"]
    # the film saturates below the scanner's ceiling: found as a flat top (or a flat maximum), never quantified as ok
    assert by.get(f"blot1_pAKT/lane{sat}/pakt", set()) & {"wb.flat_top", "wb.saturated_band"}
    # a digital 16-bit scan is not flagged
    d2 = tmp_path / "ccd"
    make_blot(d2, seed=6)
    s2 = _session(d2, tmp_path / "r2")
    assert not {f.code for f in s2.findings} & {"wb.film_nonlinear", "wb.eight_bit"}
    # imaging='film' forces it
    s3 = _session(d2, tmp_path / "r3", imaging="film")
    assert "wb.film_nonlinear" in {f.code for f in s3.findings}
    assert "film scan" in methods_text(s3.recipe())


# ------------------------------------------------------------------ review payload and changes
def test_review_payload_shapes(tmp_path):
    d = tmp_path / "blot"
    make_blot(d, seed=1, plant=["saturated_band", "smile"], total_protein=True, tp_offset=8)
    s = _session(d, tmp_path / "run", figures=True)
    _bands(s)
    s.total_protein("blot1_TP", target_blot="blot1_pAKT")
    s.normalize("blot1_pAKT", "pAKT", "blot1_TP", "total_protein")
    pl = {e["blot"]: e for e in s.review_payload()}
    e = pl["blot1_pAKT"]
    assert (tmp_path / "run" / e["image"]["path"]).exists() and e["image"]["scale"] == 1.0
    assert e["width_px"] == s.blots["blot1_pAKT"].shape[1] and len(e["lanes"]) == 8
    assert all(set(ln) >= {"lane", "label", "x0", "x1", "role", "excluded"} for ln in e["lanes"])
    t = e["targets"]["pakt"]
    assert t["background"]["method"] == "rolling_ball" and len(t["bands"]) == 8
    b = next(v for v in t["bands"].values() if v["status"] == "ok")
    assert len(b["box"]) == 4 and b["box"][0] < b["box"][2] and b["box"][1] < b["box"][3]
    assert b["raw"] == pytest.approx(b["background"] + b["net"], rel=1e-3)
    assert any("saturated" in v["flags"] for v in t["bands"].values())
    assert any("tilted" in v["flags"] for v in t["bands"].values())
    tpp = pl["blot1_TP"]["total_protein"]
    assert tpp["target_blot"] == "blot1_pAKT" and len(tpp["lanes"]) == 8 and len(tpp["lanes"]["1"]["box"]) == 4
    json.dumps(pl)


def test_changes_from_response_and_rewrite_ops():
    resp = {"decision": "adjust", "lanes": {"b": [[1, 10], [12, 20]]},
            "bands": {"b": {"pAKT": {"2": [12, 40, 20, 50]}}}, "exclude_lanes": {"b": [3]},
            "background": {"method": "border_median", "border_px": 3, "border_segments": "top_bottom"},
            "comment": "bubble in lane 3"}
    ch = wbm.changes_from_response(resp)
    assert [c["kind"] for c in ch] == ["blot_lanes", "blot_bands", "blot_exclude", "blot_background"]
    assert ch[2]["reason"] == "bubble in lane 3" and ch[3]["blot"] == "*"
    ops = [{"op": "load", "files": ["b.tif"]},
           {"op": "detect_lanes", "blot": "b", "n_lanes": 2, "rows": [0, 5]},
           {"op": "detect_bands", "blot": "b", "target": "pAKT", "position": 45, "_window": [30, 60]},
           {"op": "quantify", "blot": "b", "target": "pAKT", "background": "rolling_ball"}]
    new, keys = wbm.rewrite_ops(ops, ch)
    assert keys == {c["key"] for c in ch}
    assert new[1] == {"op": "detect_lanes", "blot": "b", "lane_boundaries": [[1.0, 10.0], [12.0, 20.0]],
                      "exclude_lanes": [3], "exclude_reason": "bubble in lane 3"}
    assert new[2]["boxes"] == {"2": [12.0, 40.0, 20.0, 50.0]} and "_window" not in new[2]
    assert new[3]["background"] == "border_median" and new[3]["border_segments"] == "top_bottom"
    assert ops[1]["n_lanes"] == 2                      # the originals are untouched
    assert "lanes set by hand (2 lanes)" in wbm.change_text(ch[0])
    assert "border 3 px top_bottom" in wbm.change_text(ch[3])
    with pytest.raises(WbError, match="background method"):
        wbm.changes_from_response({"background": {"b": {"method": "magic"}}})


def _ws_with_bands(tmp_path, seed=3):
    d = tmp_path / "blot"
    truth = make_blot(d, seed=seed)
    ws = T.Workspace(d, tmp_path / "out")
    T.execute(ws, "wb_load", {})
    for name, args in (("wb_detect_lanes", {"blot": "blot1_GAPDH", "n_lanes": 8}),
                       ("wb_detect_lanes", {"blot": "blot1_pAKT", "lanes_from": "blot1_GAPDH"}),
                       ("wb_detect_bands", {"blot": "blot1_GAPDH", "target": "GAPDH"}),
                       ("wb_detect_bands", {"blot": "blot1_pAKT", "target": "pAKT"}),
                       ("wb_quantify", {"blot": "blot1_GAPDH", "target": "GAPDH"}),
                       ("wb_quantify", {"blot": "blot1_pAKT", "target": "pAKT"}),
                       ("wb_normalize", {"target_blot": "blot1_pAKT", "target": "pAKT", "loading_blot": "blot1_GAPDH",
                                         "loading": "GAPDH"})):
        txt, err = T.execute(ws, name, args)
        assert not err, txt
    return d, truth, ws


def test_review_blot_applies_lanes_boxes_exclusion_and_background(tmp_path):
    d, truth, ws = _ws_with_bands(tmp_path)
    s0 = ws.assays["westernblot"]
    old5 = s0.store.get("wb/blot1_pAKT/lane5/pakt/density").value
    r4 = s0.bands[("blot1_pAKT", "pakt")]["lanes"][4]
    box4 = [r4["x0"] + 2, r4["top"] - 3, r4["x1"] - 2, r4["bottom"] + 4]
    lanes_g = [[ln["x0"] - 1, ln["x1"] + 1] for ln in s0.blots["blot1_GAPDH"].lanes]
    seen = []

    def handler(req):
        seen.append(req)
        return {"decision": "adjust", "lanes": {"blot1_GAPDH": lanes_g},
                "bands": {"blot1_pAKT": {"pakt": {"4": box4}}},
                "exclude_lanes": {"blot1_pAKT": [6]},
                "background": {"blot1_pAKT": {"method": "border_median", "border_px": 3,
                                              "border_segments": "left_right"}},
                "comment": "lane 6 has a bubble"}

    ws.review_handler = handler
    txt, err = T.execute(ws, "review_blot", {"note": "check lane 6"})
    assert not err, txt
    res = json.loads(txt)
    req = seen[0]
    assert req["kind"] == "blot" and {e["blot"] for e in req["blots"]} == {"blot1_GAPDH", "blot1_pAKT"}
    assert req["response_format"]["decision"].startswith("approve") and req["normalized"]
    assert len(res["applied"]) == 4 and not res.get("not_applied")
    s = ws.assays["westernblot"]
    assert s is not s0
    # lanes of GAPDH moved; pAKT copies them (lanes_from), so both are 2 px wider
    assert [[ln["x0"], ln["x1"]] for ln in s.blots["blot1_pAKT"].lanes] == lanes_g
    # the hand-set box is quantified as given, with Image Studio's left/right border median
    b = s.blots["blot1_pAKT"]
    x0, y0, x1, y1 = box4
    bg, _ = wbm.border_median(b.signal, x0, x1, y0, y1, 3, "left_right")
    assert s.store.get("wb/blot1_pAKT/lane4/pakt/density").value == pytest.approx(
        b.signal[y0:y1, x0:x1].sum() - bg * (y1 - y0) * (x1 - x0), rel=1e-6)
    assert s.store.get("wb/blot1_pAKT/lane5/pakt/density").value != pytest.approx(old5, rel=1e-9)
    # the excluded lane: no density, no normalized value, its row says why
    assert s.store.get("wb/blot1_pAKT/lane6/pakt/density") is None
    assert s.store.get("wb/blot1_pAKT/lane6/pakt/normalized") is None
    st = {r["lane"]: r["status"] for r in s.lanes_table().to_dict("records")}
    assert st[6] == "excluded: lane 6 has a bubble"
    assert res["now"]["normalized"][0]["lanes"]["6"]["status"].startswith("excluded")
    assert "set_by_hand" in res["now"]["bands"]["blot1_pAKT"]["pakt"]["4"]["flags"]
    assert {c["kind"] for c in res["changes"]} == set(wbm.CHANGE_KINDS)
    assert json.loads((tmp_path / "out" / "reviews.json").read_text())[0]["response"]["decision"] == "adjust"
    txt = methods_text(s.recipe())
    assert "set by hand on review" in txt and "Lane(s) 6 of blot1_pAKT were excluded" in txt


def test_review_blot_approve_no_reviewer_and_bad_change_restores(tmp_path):
    d, truth, ws = _ws_with_bands(tmp_path, seed=4)
    txt, err = T.execute(ws, "review_blot", {})
    assert not err and json.loads(txt)["decision"] is None and "Nobody answered" in txt
    ws.review_handler = lambda req: {"decision": "approve"}
    assert json.loads(T.execute(ws, "review_blot", {})[0])["decision"] == "approve"
    before = ws.store.get("wb/blot1_pAKT/lane3/pakt/normalized").value
    # excluding the control lane makes normalization impossible: refused, the analysis stays as it was
    ws.review_handler = lambda req: {"decision": "adjust", "exclude_lanes": {"blot1_pAKT": [1]}}
    txt, err = T.execute(ws, "review_blot", {})
    assert err and "could not be applied" in txt
    assert ws.store.get("wb/blot1_pAKT/lane3/pakt/normalized").value == pytest.approx(before)
    assert "review_blot" in T.INTERACTIVE_TOOLS
    assert "review_blot" not in {sc["function"]["name"] for sc in T.schemas()}


# ------------------------------------------------------------------ agent run, regate, figure
def _steps(truth):
    labels = list(truth.label)
    report = ("pAKT normalized to total protein, lane 3: [[wb/blot1_pAKT/lane3/pakt/normalized]] (factor "
              "[[wb/blot1_TP/lane3/total_protein/factor]]). [[wb/blot1_pAKT/fig/overlay]]")

    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "noted"}) for f in res["open_findings"]] \
            or [("list_artifacts", {"prefix": "wb/"})]

    return [
        [("wb_load", {})],
        [("wb_detect_lanes", {"blot": "blot1_GAPDH", "n_lanes": 8, "lane_labels": labels})],
        [("wb_detect_lanes", {"blot": "blot1_pAKT", "lanes_from": "blot1_GAPDH"})],
        [("wb_detect_bands", {"blot": "blot1_pAKT", "target": "pAKT"})],
        [("wb_quantify", {"blot": "blot1_pAKT", "target": "pAKT"})],
        [("wb_total_protein", {"blot": "blot1_TP", "target_blot": "blot1_pAKT"})],
        [("wb_normalize", {"target_blot": "blot1_pAKT", "target": "pAKT", "loading_blot": "blot1_TP",
                           "loading": "total_protein", "control_lanes": [1]})],
        [("wb_write_table", {"filename": "ratios.csv", "what": "lanes"})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": report})],
    ]


def test_agent_run_total_protein_regate_and_figure(tmp_path):
    from benchanalyst.figures import build
    from benchanalyst.revise import regate
    d = tmp_path / "blot"
    truth = make_blot(d, seed=2, total_protein=True, tp_offset=10)
    run = tmp_path / "run"
    meta = agent.analyze(d, run, AgentConfig(max_turns=20), client=ScriptedClient(_steps(truth)))
    assert meta["finished"] and meta["tool_errors"] == 0, meta
    df = pd.read_csv(run / "ratios.csv").set_index("lane")
    tr = truth.set_index("lane").target_over_tp
    assert np.median([abs(df.target_over_loading[k] / tr[k] - 1) for k in range(2, 9)]) < 0.08
    # the figure: a representative-blot panel next to the normalized values
    m = build(run)
    p = next(p for p in m["panels"] if p["id"] == "wb_blot_blot1_pAKT_pakt")
    assert (run / p["files"]["png"]).stat().st_size > 5000 and "total-protein lanes" in p["legend"]
    # the editor's view of the finished run
    from benchanalyst.tools_westernblot import blot_review_for_run
    ed = blot_review_for_run(run, tmp_path / "edit")
    e = next(x for x in ed["blots"] if x["blot"] == "blot1_pAKT")
    assert (tmp_path / "edit" / e["image"]["path"]).exists() and "pakt" in e["targets"]
    assert ed["normalized"][0]["loading"] == "blot1_TP:total_protein"
    # a new version without the model: lane 5 excluded, a band box, Image Studio background
    r = json.loads((run / "artifacts.json").read_text())
    boxes = pd.read_csv(run / next(x["path"] for x in r if x["id"] == "wb/blot1_pAKT/pakt/bands"))
    b3 = boxes.set_index("lane").loc[3]
    changes = [{"kind": "blot_exclude", "blot": "blot1_pAKT", "lanes": [5], "reason": "smear"},
               {"kind": "blot_bands", "blot": "blot1_pAKT", "target": "pakt",
                "boxes": {"3": [int(b3.x0), int(b3.top) - 2, int(b3.x1), int(b3.bottom) + 3]}},
               {"kind": "blot_background", "blot": "blot1_pAKT", "method": "border_median",
                "border_segments": "top_bottom"}]
    m2 = regate(run, tmp_path / "v2", changes)
    assert m2["finished"] and not m2["errors"], m2
    st2 = ArtifactStore.load(tmp_path / "v2")
    assert st2.get("wb/blot1_pAKT/lane5/pakt/normalized") is None
    assert st2.get("wb/blot1_pAKT/lane3/pakt/density").provenance["background"] == "border_median"
    note = (tmp_path / "v2" / "report.md").read_text()
    assert "lane(s) 5 excluded (smear)" in note and "band boxes set by hand in lane(s) 3" in note
    # a change naming a blot that was never analyzed is reported, not silently dropped
    m3 = regate(run, tmp_path / "v3", [{"kind": "blot_exclude", "blot": "nope", "lanes": [2]}])
    assert any("blot_exclude:nope" in e for e in m3["errors"])


def test_total_protein_lane_cut_at_edge_blocks_and_register_fixes(tmp_path):
    """Lanes found on a narrower total-protein image are cut by its edge: block, and register=True re-registers."""
    d = tmp_path / "blot"
    truth = make_blot(d, seed=4, total_protein=True, tp_offset=11).set_index("lane")
    s = _session(d, tmp_path / "run")
    _bands(s)
    b = s.blots["blot1_TP"]
    s.detect_lanes("blot1_TP", n_lanes=8)
    last = b.lanes[-1]
    last["x1"] = last["x0"] + max(2, int(0.4 * (last["x1"] - last["x0"])))   # cut off as at an image edge
    s.total_protein("blot1_TP", target_blot="blot1_pAKT")
    f = next(x for x in s.findings if x.code == "wb.tp_lane_mismatch")
    assert f.severity == "block" and last["lane"] in f.evidence["lanes_cut"]
    tp = s.total_protein("blot1_TP", target_blot="blot1_pAKT", register=True)
    assert tp["registration"]["source"].startswith("lane registration")
    assert abs(tp["registration"]["dx"] - 11) < 3
    codes = {x.code for x in s.findings}
    assert not codes & {"wb.tp_lane_mismatch", "wb.tp_factor_extreme"}, codes
    n = s.normalize("blot1_pAKT", "pAKT", "blot1_TP", "total_protein")
    err = [abs(x["normalized"] / truth.target_over_tp[x["lane"]] - 1) for x in n["lanes"] if x["lane"] != 1]
    assert np.median(err) < 0.1, err
