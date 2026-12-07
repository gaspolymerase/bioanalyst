"""Segmentation from + / − marks (assays/marks.py, ihc3d_segment_marked, ihc_segment_marked): the marks are rasterized
in physical units, the classifier is deterministic and replays exactly (the session's own replay, reproduce.py's
recipe, and a new version made from the recorded steps), the marked labels feed measure / positive / spots, the step is
never offered to the model, and saving it from the app makes a version that Adjust replays."""

import json
import sys
import time
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop" / "dev"))

from benchanalyst import tools as T  # noqa: E402
from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import ihc3d  # noqa: E402
from benchanalyst.assays import marks as M  # noqa: E402
from benchanalyst.synth_ihc3d import make_stacks  # noqa: E402


def test_marks_are_rasterized_in_um_and_the_later_mark_wins():
    sp = (1.0, 0.25, 0.25)
    shape = (10, 40, 40)
    marks = M.parse_marks([
        {"label": "+", "plane": "xy", "index": 4, "points": [[20, 20]], "radius_um": 1.0},
        {"label": "-", "kind": "box", "plane": "xz", "index": 20, "points": [[0, 0], [9.6, 2.4]]},
        {"label": "minus", "plane": "xy", "index": 4, "points": [[20, 20]], "radius_um": 0.3},
    ])
    r = M.rasterize(marks, shape, sp)
    pos, neg = r["+"], r["-"]
    # the + disc: centres within 1 um of (20.5 * 0.25 ...): about pi * 4^2 voxels at 0.25 um, on plane z = 4
    assert set(pos[:, 0]) == {4} and 40 <= len(pos) <= 60
    d = np.hypot((pos[:, 1] + 0.5 - 20) * 0.25, (pos[:, 2] + 0.5 - 20) * 0.25)
    assert d.max() <= 1.0
    # the box: x 0..9, z 0..2 on plane y = 20
    box = neg[neg[:, 0] != 4]
    assert set(box[:, 0]) == {0, 1, 2} and set(box[:, 1]) == {20} and box[:, 2].min() == 0 and box[:, 2].max() == 9
    # the later − mark took the voxels under it from the + mark
    centre = neg[neg[:, 0] == 4]
    assert len(centre) >= 1 and not any((p == c).all() for p in pos for c in centre)
    with pytest.raises(M.MarksError):
        M.parse_marks([{"label": "?", "points": [[1, 1]]}])
    with pytest.raises(M.MarksError):
        M.parse_marks([{"label": "+", "plane": "xz", "points": [[1, 1]]}], ndim=2)


def test_working_grid_block_means_and_interpolation():
    a = np.arange(5 * 7 * 9, dtype=np.float32).reshape(5, 7, 9)
    b = M.block_mean(a, (1, 2, 4))
    assert b.shape == (5, 4, 3)
    assert b[0, 0, 0] == pytest.approx(a[0, :2, :4].mean()) and b[0, 3, 2] == pytest.approx(a[0, 6:, 8:].mean())
    up = M.upsample(b, (1, 2, 4), a.shape)
    assert up.shape == a.shape and abs(float(up.mean()) - float(a.mean())) < 2.0
    # an object 73 px across (BBBC024 at 0.124 um) is worked at 4x: ~18 voxels per diameter
    assert M.working_factors((129, 565, 807), (0.124, 0.124, 0.124), 9.0) == (4, 4, 4)
    assert M.working_factors((30, 160, 160), (1.0, 0.3, 0.3), 6.5) == (1, 1, 1)


def _stacks(tmp_path, n=2, seed=3):
    truth = make_stacks(tmp_path / "data", n_stacks=n, keep_labels=True, seed=seed, n_nuclei=10, shape=(20, 96, 96),
                        touching_pairs=1)
    return truth, sorted((tmp_path / "data").glob("*.tif"))


def _marks(truth, stack="stack01", n=3):
    tr = truth[truth["stack"] == stack]
    lab = truth.attrs["labels"][stack]
    out = []
    for _, r in tr[~tr["cut"]].head(n).iterrows():
        z, y, x = int(r.z_um), r.y_um / 0.3, r.x_um / 0.3
        out.append({"label": "+", "plane": "xy", "index": z, "points": [[x - 3, y], [x + 3, y]], "radius_um": 0.6,
                    "stack": stack})
    bg = np.argwhere(lab == 0)
    for zz, yy, xx in bg[np.random.default_rng(0).choice(len(bg), n, replace=False)]:
        out.append({"label": "-", "plane": "xz", "index": int(yy), "points": [[float(xx), float(zz)],
                                                                              [float(xx) + 3, float(zz)]],
                    "radius_um": 0.6, "stack": stack})
    return out


def test_marked_segmentation_is_deterministic_replays_exactly_and_feeds_measure(tmp_path):
    truth, paths = _stacks(tmp_path)
    s = ihc3d.Ihc3dSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load(paths)
    marks = _marks(truth)
    r = s.segment_marked(marks, nucleus_diameter_um=6.6)
    first = {n: s.seg[n]["labels"].copy() for n in s.seg}
    # trained on stack01's marks, applied to both stacks; the counts are the truth's (a touching pair may merge)
    counts = {x["stack"]: x["count"] for x in r["stacks"]}
    want = truth.groupby(truth["stack"]).size().to_dict()
    assert set(counts) == set(want) and all(abs(counts[k] - want[k]) <= 1 for k in want), (counts, want)
    assert r["classifier"]["trained_on"] == ["stack01"] and r["classifier"]["random_state"] == 0
    assert r["classifier"]["marked_voxels"]["+"] > 20 and r["classifier"]["marked_voxels"]["-"] > 20
    # again: the same labels, voxel for voxel
    s.segment_marked(marks, nucleus_diameter_um=6.6)
    assert all(np.array_equal(first[n], s.seg[n]["labels"]) for n in first)
    # the labels replace the automatic ones everywhere downstream
    lp = tmp_path / "run" / "labels3d" / "stack01.npz"
    with np.load(lp) as z:
        assert np.array_equal(z["labels"], first["stack01"])
    assert (tmp_path / "run" / "labels3d" / "stack01_probability.npz").exists()
    m = s.measure()
    assert [x["objects"] for x in m["stacks"]] == [counts["stack01"], counts["stack02"]]
    pos = s.positive("Ki67")
    assert all(x["positive"] <= x.get("objects", 1e9) for x in pos["stacks"])
    sp = s.count_spots("FISH", 0.5, within="objects")
    assert all("spots" in x for x in sp["stacks"])
    prov = s.store.get("ihc3d/stack01/objects/count").provenance
    assert prov["tool"] == "ihc3d_segment_marked"
    # reproduce.py's path: the recorded ops on the files give the same labels
    s2 = ihc3d.replay(s.recipe(), paths, ArtifactStore(tmp_path / "replay"))
    assert all(np.array_equal(first[n], s2.seg[n]["labels"]) for n in first)
    assert "marks painted by the scientist" in ihc3d.methods_text(s.recipe())


def test_correcting_the_automatic_segmentation_and_refusals(tmp_path):
    truth, paths = _stacks(tmp_path, n=1, seed=5)
    s = ihc3d.Ihc3dSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load(paths)
    marks = _marks(truth, n=2)
    with pytest.raises(M.MarksError, match="automatic segmentation"):
        s.segment_marked(marks, nucleus_diameter_um=6.6, start_from="automatic")
    s.segment(nucleus_diameter_um=6.6)
    r = s.segment_marked(marks, nucleus_diameter_um=6.6, start_from="automatic")
    assert r["classifier"]["start_from"] == "automatic"
    assert r["stacks"][0]["count"] == len(truth)
    with pytest.raises(M.MarksError, match="both kinds"):
        s.segment_marked([m for m in marks if m["label"] == "+"], nucleus_diameter_um=6.6)
    with pytest.raises(M.MarksError, match="not loaded"):
        s.segment_marked([{**m, "stack": "elsewhere"} for m in marks], nucleus_diameter_um=6.6)
    with pytest.raises(M.MarksError, match="probability_threshold"):
        s.segment_marked(marks, nucleus_diameter_um=6.6, probability_threshold=1.5)
    # very few marks: a finding, not a silent result
    tiny = [{"label": "+", "plane": "xy", "index": 5, "points": [[40, 40]], "radius_um": 0.1, "stack": "stack01"},
            {"label": "-", "plane": "xy", "index": 0, "points": [[2, 2]], "radius_um": 0.1, "stack": "stack01"}]
    s.segment_marked(tiny, nucleus_diameter_um=6.6)
    assert any(f.code == "ihc3d.marks_few" for f in s.findings)


def test_the_2d_version(tmp_path):
    from benchanalyst.assays import ihc
    from benchanalyst.synth_if import make_if_images
    make_if_images(tmp_path / "img", seed=2, n_images=2, n_samples=2, size=192, controls=False)
    paths = ihc.find_images(tmp_path / "img")
    s = ihc.IhcSession(ArtifactStore(tmp_path / "run"))
    s.figures = False
    s.load(paths, channel_names=["DAPI", "GFP", "RFP"])
    s.segment(channel="DAPI")
    name = list(s.images)[0]
    lab = s.seg[name]["labels"]
    ids = [i for i in np.unique(lab) if i][:3]
    marks = []
    for i in ids:
        y, x = np.argwhere(lab == i).mean(0)
        marks.append({"label": "+", "points": [[x - 2, y], [x + 2, y]], "radius_um": 1.0, "image": name})
    bg = np.argwhere(np.pad(lab == 0, 0))
    for y, x in bg[np.random.default_rng(1).choice(len(bg), 3, replace=False)]:
        marks.append({"label": "-", "points": [[float(x), float(y)]], "radius_um": 2.0, "image": name})
    r = s.segment_marked(marks, channel="DAPI")
    a = {n: s.seg[n]["labels"].copy() for n in s.images}
    auto = {n: int(lab.max()) for n in s.images}
    assert all(abs(x["count"] - auto[name]) <= max(3, 0.2 * auto[name]) for x in r["images"][:1]), (r["images"], auto)
    s.segment_marked(marks, channel="DAPI")
    assert all(np.array_equal(a[n], s.seg[n]["labels"]) for n in a)
    s2 = ihc.replay(s.recipe(), paths, ArtifactStore(tmp_path / "replay"))
    assert all(np.array_equal(a[n], s2.seg[n]["labels"]) for n in a)
    assert s.store.get(f"ihc/{name}/nuclei/count").provenance["tool"] == "ihc_segment_marked"


def test_the_steps_are_the_scientists_never_offered_to_the_model():
    names = {t["function"]["name"] for t in T.schemas()}
    names_i = {t["function"]["name"] for t in T.schemas(interactive=True, checkpoints=True)}
    for op in ("ihc3d_segment_marked", "ihc_segment_marked", "render_movie"):
        assert op in T.TOOLS and op not in names and op not in names_i


def test_where_marks_would_help_is_suggested_not_painted():
    import pandas as pd
    df = pd.DataFrame({"label": [1, 2, 3, 4, 5], "volume_um3": [100, 105, 230, 98, 30.0], "z": [1, 2, 3, 4, 5],
                       "y": [10] * 5, "x": [20] * 5})
    s = M.suggest_marks(df, 6.0, min_volume_um3 if (min_volume_um3 := 25) else None)
    labels = [x["label"] for x in s]
    assert labels[:2] == [5, 3] or set(labels[:2]) == {3, 5}
    assert all(x["mark"] for x in s)


@pytest.fixture(scope="module")
def run3d(tmp_path_factory):
    import demo_assays
    import demo_ihc3d
    base = tmp_path_factory.mktemp("marks")
    home, data = base / "home", base / "data"
    (home / "runs").mkdir(parents=True)
    demo_ihc3d.make_data(data / "z")
    rid, meta = demo_assays._finished(home, data / "z", demo_ihc3d.TITLE, demo_ihc3d.steps())
    assert meta.get("finished"), meta.get("reason")
    from fastapi.testclient import TestClient

    from benchanalyst.agent import AgentConfig
    from benchanalyst.web import create_app
    tc = TestClient(create_app(home, AgentConfig(model="demo-scripted")))
    yield {"tc": tc, "rid": rid, "home": home}
    from benchanalyst import bench
    bench.forget()


def _wait(tc, jid, timeout=240):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = tc.get(f"/api/runs/{jid}").json()
        if st["status"] in ("finished", "stopped", "error"):
            return st
        time.sleep(0.3)
    raise AssertionError("the version did not finish")


def _app_marks(tc, rid):
    """Three + on nuclei and three − on background on ctl1's middle plane, from the run's own labels."""
    import struct
    b = tc.get(f"/api/runs/{rid}/v3d/labels", params={"stack": "ctl1", "axis": "z", "index": 15}).content
    n = struct.unpack("<I", b[:4])[0]
    h = json.loads(b[4:4 + n])
    lab = np.frombuffer(b[4 + n:4 + n + h["shape"][0] * h["shape"][1] * 2], np.uint16).reshape(h["shape"])
    out = []
    for i in [int(v) for v in np.unique(lab) if v][:3]:
        y, x = np.argwhere(lab == i).mean(0)
        out.append({"label": "+", "plane": "xy", "index": 15, "points": [[x - 2, y], [x + 2, y]], "radius_um": 0.5,
                    "stack": "ctl1"})
    from scipy import ndimage as ndi
    far = np.argwhere(ndi.distance_transform_edt(lab == 0) > 8)
    for y, x in far[np.random.default_rng(0).choice(len(far), 3, replace=False)]:
        out.append({"label": "-", "plane": "xy", "index": 15, "points": [[float(x) - 3, float(y)],
                                                                         [float(x) + 3, float(y)]],
                    "radius_um": 0.6, "stack": "ctl1"})
    return out


def test_preview_run_and_save_as_a_step_that_adjust_replays(run3d):
    tc, rid = run3d["tc"], run3d["rid"]
    marks = _app_marks(tc, rid)
    # the live preview: P(object) on the visible planes, nothing saved
    pv = tc.post(f"/api/runs/{rid}/marks/preview", json={"stack": "ctl1", "marks": marks,
                                                         "planes": {"z": 15, "y": 80, "x": 80}}).json()
    assert set(pv["planes"]) == {"z", "y", "x"} and pv["planes"]["y"]["shape"] == [30, 176]
    import base64
    p = np.frombuffer(base64.b64decode(pv["planes"]["z"]["probability"]), np.uint8).reshape(176, 176)
    y, x = (int(round(c)) for c in marks[0]["points"][0][::-1])
    assert p[y, x + 2] > 180                              # high under a + mark
    # the whole stack, as the step would make it (nothing saved to the run)
    before = (run3d["home"] / "runs" / rid / "labels3d" / "ctl1.npz").stat().st_mtime_ns
    r = tc.post(f"/api/runs/{rid}/marks/run", json={"stack": "ctl1", "marks": marks}).json()
    while r.get("pending"):
        time.sleep(0.3)
        r = tc.get(f"/api/runs/{rid}/marks/run/{r['pending']}").json()
    assert r["count"] >= 15 and r["labels"].startswith("scratch:")
    assert (run3d["home"] / "runs" / rid / "labels3d" / "ctl1.npz").stat().st_mtime_ns == before
    assert tc.get(f"/api/runs/{rid}/v3d/mesh", params={"stack": "ctl1", "labels": r["labels"]}).status_code == 200
    # save as a step: a new version made from the recorded steps; measuring and the rest move after it
    s = tc.post(f"/api/runs/{rid}/marks/save", json={"stack": "ctl1", "marks": marks}).json()
    assert s["calls"][0] == "ihc3d_segment_marked" and "ihc3d_measure" in s["calls"]
    st = _wait(tc, s["id"])
    assert st["status"] == "finished" and not (st.get("meta") or {}).get("errors")
    doc = tc.get(f"/api/runs/{s['id']}/bench").json()
    ops = [x["op"] for x in doc["steps"]]
    assert ops.count("ihc3d_segment_marked") == 1 and ops.count("ihc3d_measure") == 1
    assert ops.index("ihc3d_segment_marked") < ops.index("ihc3d_measure")
    seg = next(x for x in doc["steps"] if x["op"] == "ihc3d_segment_marked")
    assert seg["name"] == "Find the nuclei from your marks" and "from your marks" in seg["summary"]
    params = {p["key"]: p for p in seg["params"]}
    assert params["probability_threshold"]["adjustable"] and not params["marks"]["adjustable"]
    nd = run3d["home"] / "runs" / s["id"]
    count1 = json.loads((nd / "artifacts.json").read_text())
    c1 = next(a["value"] for a in count1 if a["id"] == "ihc3d/ctl1/objects/count")
    assert c1 == r["count"]                               # the saved step made what the whole-stack run showed
    # Adjust: a dry run with the object probability changed, then a new version that replays the marks
    pv = tc.post(f"/api/runs/{s['id']}/bench/preview", json={"step": seg["id"], "params": {"probability_threshold": 0.7},
                                                             "wait_s": 20}).json()
    while pv.get("pending"):
        time.sleep(0.4)
        pv = tc.get(f"/api/runs/{s['id']}/bench/preview/{pv['pending']}").json()
    assert not pv["errors"] and pv["key_numbers"]
    ap = tc.post(f"/api/runs/{s['id']}/bench/apply", json={"step": seg["id"], "params": {"probability_threshold": 0.7}}).json()
    st2 = _wait(tc, ap["id"])
    assert st2["status"] == "finished"
    doc2 = tc.get(f"/api/runs/{ap['id']}/bench").json()
    seg2 = next(x for x in doc2["steps"] if x["op"] == "ihc3d_segment_marked")
    assert seg2["args"]["probability_threshold"] == 0.7 and seg2["args"]["marks"] == seg["args"]["marks"]
    # the same marks and settings replayed give the same labels as the version they came from
    tc2 = tc.post(f"/api/runs/{s['id']}/bench/apply", json={"step": seg["id"], "params": {"probability_threshold": 0.5,
                                                                                         "n_trees": 64}})
    assert tc2.status_code == 409                          # nothing changed: refused, no new version
