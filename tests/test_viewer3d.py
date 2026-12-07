"""The 3-D viewer's payloads and routes (viewer3d.py, web_viewer3d.py): downsampling with the voxel aspect kept,
full-resolution slices, label planes, marching-cubes meshes that lie on the objects, and the routes on a finished
3-D analysis (safe paths, the run's own stacks, where marks would help)."""

import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop" / "dev"))

from benchanalyst import viewer3d as V  # noqa: E402


def unpack(b):
    n = struct.unpack("<I", b[:4])[0]
    return json.loads(b[4:4 + n]), b[4 + n:]


def _view(shape=(40, 300, 520), spacing=(1.0, 0.25, 0.25), channels=("DAPI", "GFP")):
    rng = np.random.default_rng(0)
    arr = rng.integers(90, 120, size=shape + (len(channels),), dtype=np.uint16)
    arr[10:20, 100:140, 200:260, 0] = 3000          # a bright block in the nuclear channel
    return V.StackView("s1", arr, list(channels), spacing, 65535, "s1.ome.tif")


def test_volume_is_block_averaged_per_axis_and_keeps_the_voxel_aspect():
    v = _view()
    h, data = unpack(V.volume_payload(v, 256))
    assert h["factors"] == [1, 2, 3]                    # ceil(300 / 256), ceil(520 / 256); z untouched
    assert h["dshape"] == [40, 150, 174]
    assert h["spacing_um"] == [1.0, 0.25, 0.25] and h["ds_spacing_um"] == [1.0, 0.5, 0.75]
    n = 40 * 150 * 174
    assert len(data) == 2 * n                           # uint8, one block per channel
    dapi = np.frombuffer(data[:n], np.uint8).reshape(40, 150, 174)
    assert dapi[15, 60, 75] > 200 and dapi[2, 10, 10] < 60      # the block is bright, the background dark
    c0 = h["channels"][0]
    assert c0["name"] == "DAPI" and c0["color"] == V.NUCLEAR_COLOR and c0["range"][0] <= c0["window"][0] < c0["window"][1]
    assert len(c0["hist"]) == 64
    # at most max_side per axis, whatever is asked
    h2, _ = unpack(V.volume_payload(v, 64))
    assert max(h2["dshape"]) <= 64 and h2["factors"] == [1, 5, 9]


def test_slices_are_full_resolution_in_the_files_values():
    v = _view(shape=(12, 30, 50))
    for axis, shp in (("z", [30, 50]), ("y", [12, 50]), ("x", [12, 30])):
        h, data = unpack(V.slice_payload(v, axis, 7))
        assert h["shape"] == shp and h["dtype"] == "uint16" and h["channels"] == 2
        got = np.frombuffer(data[:2 * shp[0] * shp[1]], np.uint16).reshape(shp)
        want = np.take(v.arr[..., 0], 7, axis={"z": 0, "y": 1, "x": 2}[axis])
        assert np.array_equal(got, want)
    with pytest.raises(V.ViewerError):
        V.slice_payload(v, "z", 12)


def _spheres(shape=(24, 80, 80), spacing=(1.0, 0.3, 0.3)):
    zz, yy, xx = np.indices(shape)
    lab = np.zeros(shape, np.int32)
    centres = {1: (8.0, 7.0, 7.0), 2: (14.0, 15.0, 16.0)}       # um
    radius = 3.5
    for k, (cz, cy, cx) in centres.items():
        d = np.sqrt(((zz + 0.5) * spacing[0] - cz) ** 2 + ((yy + 0.5) * spacing[1] - cy) ** 2
                    + ((xx + 0.5) * spacing[2] - cx) ** 2)
        lab[d <= radius] = k
    return lab, centres, radius


def test_meshes_lie_on_the_objects_in_um():
    lab, centres, radius = _spheres()
    h, data = unpack(V.mesh_payload(lab, (1.0, 0.3, 0.3), {1: {"volume_um3": 180.0}}))
    assert [o["label"] for o in h["objects"]] == [1, 2]
    assert h["objects"][0]["m"] == {"volume_um3": 180.0}
    nv, nt = h["n_vertices"], h["n_triangles"]
    verts = np.frombuffer(data[:nv * 6], np.uint16).reshape(-1, 3).astype(float) * np.array(h["scale_um"])
    faces = np.frombuffer(data[nv * 6:nv * 6 + nt * 12], np.uint32).reshape(-1, 3)
    assert faces.max() < nv and len(data) == nv * 6 + nt * 12
    for o in h["objects"]:
        v = verts[o["v0"]:o["v0"] + o["nv"]]
        c = np.array(centres[o["label"]])
        assert np.allclose(v.mean(0), c, atol=0.35), (v.mean(0), c)
        r = np.linalg.norm(v - c, axis=1)
        assert abs(r.mean() - radius) / radius < 0.12 and r.std() / r.mean() < 0.12
    assert h["extent_um"] == [24.0, 24.0, 24.0]


def test_labels_planes_carry_the_probability_when_there_is_one(tmp_path):
    lab, _, _ = _spheres()
    np.savez_compressed(tmp_path / "s.npz", labels=lab, spacing_um=np.array([1.0, 0.3, 0.3]))
    np.savez_compressed(tmp_path / "s_probability.npz", probability=(lab > 0).astype(np.uint8) * 255)
    rec = V.load_labels(tmp_path / "s.npz")
    h, data = unpack(V.labels_slice_payload(rec, "y", 50))
    assert h["shape"] == [24, 80] and h["probability"] and h["objects"] == 2
    plane = np.frombuffer(data[:24 * 80 * 2], np.uint16).reshape(24, 80)
    prob = np.frombuffer(data[24 * 80 * 2:], np.uint8).reshape(24, 80)
    assert np.array_equal(plane, lab[:, 50, :]) and np.array_equal(prob > 0, lab[:, 50, :] > 0)


@pytest.fixture(scope="module")
def run3d(tmp_path_factory):
    import demo_assays
    import demo_ihc3d
    base = tmp_path_factory.mktemp("v3d")
    home, data = base / "home", base / "data"
    (home / "runs").mkdir(parents=True)
    demo_ihc3d.make_data(data / "z")
    rid, meta = demo_assays._finished(home, data / "z", demo_ihc3d.TITLE, demo_ihc3d.steps())
    assert meta.get("finished"), meta.get("reason")
    from fastapi.testclient import TestClient

    from benchanalyst.agent import AgentConfig
    from benchanalyst.web import create_app
    tc = TestClient(create_app(home, AgentConfig(model="demo-scripted")))
    return {"tc": tc, "rid": rid, "home": home}


def test_routes_on_a_finished_3d_analysis(run3d):
    tc, rid = run3d["tc"], run3d["rid"]
    src = tc.get(f"/api/runs/{rid}/v3d/sources").json()
    assert [s["name"] for s in src["stacks"]] == ["ctl1", "ctl2", "trt1", "trt2"]
    s0 = src["stacks"][0]
    assert s0["spacing_um"] == [1.0, 0.3, 0.3] and s0["has_labels"] and s0["file"] == "ctl1.ome.tif"
    assert set(src["files"]) == {"ctl1.ome.tif", "ctl2.ome.tif", "trt1.ome.tif", "trt2.ome.tif"}
    assert src["segment"]["nucleus_diameter_um"] == 6.5
    h, data = unpack(tc.get(f"/api/runs/{rid}/v3d/volume", params={"stack": "ctl1"}).content)
    assert h["shape"] == [30, 176, 176] and h["labels"]["run"] and [c["name"] for c in h["channels"]] == ["DAPI", "Ki67", "FISH"]
    hf, _ = unpack(tc.get(f"/api/runs/{rid}/v3d/volume", params={"file": "ctl1.ome.tif"}).content)
    assert hf["dshape"] == h["dshape"]
    hs, _ = unpack(tc.get(f"/api/runs/{rid}/v3d/slice", params={"stack": "ctl1", "axis": "x", "index": 40}).content)
    assert hs["shape"] == [30, 176]
    hl, _ = unpack(tc.get(f"/api/runs/{rid}/v3d/labels", params={"stack": "ctl1", "axis": "z", "index": 15}).content)
    store = json.loads((run3d["home"] / "runs" / rid / "artifacts.json").read_text())
    count = next(a["value"] for a in store if a["id"] == "ihc3d/ctl1/objects/count")
    assert hl["objects"] == count
    hm, _ = unpack(tc.get(f"/api/runs/{rid}/v3d/mesh", params={"stack": "ctl1"}).content)
    assert len(hm["objects"]) == count and all("volume_um3" in o["m"] for o in hm["objects"])
    # the second call is served from the run's mesh cache
    assert tc.get(f"/api/runs/{rid}/v3d/mesh", params={"stack": "ctl1"}).content[:4]
    # safe paths only
    for bad in ("../z/ctl1.ome.tif", "/etc/passwd", ".hidden.tif"):
        assert tc.get(f"/api/runs/{rid}/v3d/volume", params={"file": bad}).status_code == 404
    assert tc.get(f"/api/runs/{rid}/v3d/volume", params={"stack": "nope"}).status_code == 409
    # where marks would help: from the automatic objects (the touching pairs read as merged), nothing painted
    sug = tc.get(f"/api/runs/{rid}/marks/suggest", params={"stack": "ctl1"}).json()
    assert all({"label", "z", "y", "x", "reason", "mark"} <= set(s) for s in sug["suggestions"])
    assert "you decide" in sug["note"]
