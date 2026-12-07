"""3-D (z-stack) image tools (benchanalyst/assays/ihc3d.py, tools_ihc3d.py) against synthetic stacks with known
truth (benchanalyst/synth_ihc3d.py): ellipsoid nuclei with known volumes (some touching, some cut by the stack),
a marker with a known positive subset, known spots per nucleus, anisotropic voxels (1.0 x 0.3 x 0.3 um)."""

import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import benchanalyst.tools_ihc3d  # noqa: F401  (registers the ihc3d_ tools)
from benchanalyst import agent
from benchanalyst import tools as T
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays.ihc3d import Ihc3dError, Ihc3dSession, find_stacks, read_stack, replay
from benchanalyst.synth_ihc3d import make_stack, make_stacks, write_stack
from conftest import ScriptedClient

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def ome(tmp_path_factory):
    d = tmp_path_factory.mktemp("z3") / "stacks"
    truth = make_stacks(d, n_stacks=3, layout="ome", cut=2, touching_pairs=2, keep_labels=True, seed=0)
    return d, truth


@pytest.fixture(scope="module")
def analysed(ome, tmp_path_factory):
    d, truth = ome
    s = Ihc3dSession(ArtifactStore(tmp_path_factory.mktemp("z3run")))
    s.figures = False
    s.load(find_stacks(d))
    s.qc()
    s.segment("DAPI", nucleus_diameter_um=6.5)
    s.measure()
    s.positive("Ki67")
    s.count_spots("FISH", 0.5, within="objects")
    return s, truth


def _codes(s):
    return {f.code for f in s.findings}


def _match(s, truth, n):
    """{truth nucleus: segmented label with the largest overlap}."""
    lab, tl = s.seg[n]["labels"], truth.attrs["labels"][n]
    out = {}
    for k in truth[truth["stack"] == n]["nucleus"]:
        ids, c = np.unique(lab[tl == k], return_counts=True)
        c, ids = c[ids > 0], ids[ids > 0]
        out[k] = int(ids[np.argmax(c)]) if len(ids) else None
    return out


# ------------------------------------------------------------------ load
def test_load_ome_reads_axes_voxel_size_and_channels(ome, tmp_path):
    d, _ = ome
    s = Ihc3dSession(ArtifactStore(tmp_path))
    r = s.load(find_stacks(d))
    st = r["stacks"][0]
    assert r["n_stacks"] == 3 and st["shape_zyx"] == [30, 160, 160] and st["channels"] == ["dapi", "ki67", "fish"]
    assert st["voxel_size_um_zyx"] == [1.0, 0.3, 0.3] and st["voxel_source"]["z"] == "OME metadata"
    assert st["axes_source"] == "OME metadata" and st["bit_depth"] == 12 and st["anisotropy"] == pytest.approx(3.33, 0.01)
    assert "ihc3d.no_voxel_size" not in _codes(s) and "ihc3d.anisotropic" not in _codes(s)
    assert s.store.get("ihc3d/stack01/voxel_z_um").value == 1.0


def test_load_imagej_hyperstack_and_per_plane_files(tmp_path):
    arr, _, _ = make_stack(shape=(8, 64, 64), n_nuclei=3, touching_pairs=0, radius_um=(1.5, 2.0), seed=4)
    write_stack(tmp_path / "ij", "ij1", arr, (1.0, 0.3, 0.3), layout="imagej")
    s = Ihc3dSession(ArtifactStore(tmp_path / "o1"))
    st = s.load(find_stacks(tmp_path / "ij"))["stacks"][0]
    assert st["axes_source"] == "ImageJ metadata" and st["voxel_size_um_zyx"] == [1.0, 0.3, 0.3]
    assert st["channels"] == ["dapi", "ki67", "fish"] and st["planes"] == 8
    np.testing.assert_array_equal(s.stacks["ij1"].arr, np.moveaxis(arr, 1, -1))
    # one file per plane and channel: xy pixel size from each file, no z step (a finding until it is given)
    write_stack(tmp_path / "pl", "fieldA", arr, (1.0, 0.3, 0.3), layout="planes")
    s = Ihc3dSession(ArtifactStore(tmp_path / "o2"))
    st = s.load(find_stacks(tmp_path / "pl"))["stacks"][0]
    assert st["stack"] == "fieldA" and st["files"] == 24 and st["planes"] == 8
    assert st["voxel_size_um_zyx"] == [None, 0.3, 0.3] and "ihc3d.z_step_missing" in _codes(s)
    assert sorted(st["channels"]) == ["dapi", "fish", "ki67"]
    z = s.stacks["fieldA"]
    np.testing.assert_array_equal(z.raw("dapi"), arr[:, 0])
    s = Ihc3dSession(ArtifactStore(tmp_path / "o3"))
    st = s.load(find_stacks(tmp_path / "pl"), voxel_size_um=[1.0, 0.3, 0.3])["stacks"][0]
    assert st["voxel_size_um_zyx"] == [1.0, 0.3, 0.3] and st["voxel_source"]["z"] == "argument"
    assert "ihc3d.z_step_missing" not in _codes(s)
    # a custom plane pattern
    for p in sorted((tmp_path / "pl").glob("*.tif")):
        stem = p.stem.replace("_z", "_plane")
        p.rename(p.with_name(stem + ".tif"))
    s = Ihc3dSession(ArtifactStore(tmp_path / "o4"))
    st = s.load(find_stacks(tmp_path / "pl"), voxel_size_um={"z": 1.0, "xy": 0.3},
                z_pattern=r"(?P<image>.+)_plane(?P<z>\d+)_(?P<channel>\w+)")["stacks"][0]
    assert st["planes"] == 8 and st["voxel_size_um_zyx"] == [1.0, 0.3, 0.3]


def test_load_refuses_time_series_unknown_axes_and_flags_problems(tmp_path):
    import tifffile
    d = tmp_path / "bad"
    d.mkdir()
    a = np.random.default_rng(0).integers(0, 4000, (2, 6, 32, 32), dtype=np.uint16)
    tifffile.imwrite(d / "movie.ome.tif", a, ome=True, metadata={"axes": "TZYX", "PhysicalSizeX": 0.3})
    with pytest.raises(Ihc3dError, match="time series"):
        read_stack(d / "movie.ome.tif")
    tifffile.imwrite(d / "plain.tif", a[0], metadata=None)            # pages without axes
    with pytest.raises(Ihc3dError, match="does not say what its 6 pages are"):
        read_stack(d / "plain.tif")
    # anisotropic, few planes, no voxel size, a duplicate
    arr, _, _ = make_stack(shape=(4, 48, 48), voxel=(2.0, 0.3, 0.3), n_nuclei=2, touching_pairs=0, radius_um=(1.5, 2.0), seed=1)
    write_stack(d, "thin", arr, (2.0, 0.3, 0.3))
    write_stack(d, "thin_copy", arr, (2.0, 0.3, 0.3))
    write_stack(d, "nocal", arr, (2.0, 0.3, 0.3), voxel_in_file=False)
    s = Ihc3dSession(ArtifactStore(tmp_path / "o"))
    s.load(find_stacks(d))
    assert set(s.stacks) == {"thin", "thin_copy", "nocal"}
    codes = _codes(s)
    assert {"ihc3d.unreadable_file", "ihc3d.anisotropic", "ihc3d.few_planes", "ihc3d.duplicate_stack",
            "ihc3d.no_voxel_size"} <= codes
    bad = next(f for f in s.findings if f.code == "ihc3d.unreadable_file")
    assert set(bad.samples) == {"movie.ome.tif", "plain.tif"}
    with pytest.raises(Ihc3dError, match="one number"):
        s.load(find_stacks(d), voxel_size_um=0.3)


# ------------------------------------------------------------ segmentation
def test_segmentation_counts_and_volumes_match_truth(analysed):
    s, truth = analysed
    for n in s.stacks:
        t = truth[truth["stack"] == n]
        obj = s.seg[n]["objects"]
        assert abs(len(obj) - len(t)) <= 0.05 * len(t) + 1e-9, (n, len(obj), len(t))
        assert int(obj["touches_top_bottom"].sum()) == int(t["cut"].sum())
        m = _match(s, truth, n)
        cnt = Counter(m.values())
        assert all(v == 1 for k, v in cnt.items() if k is not None), "touching nuclei merged"
        for _, row in t[~t.touching & ~t.cut].iterrows():
            v = float(obj.set_index("label").loc[m[row.nucleus], "volume_um3"])
            assert abs(v / row.volume_um3 - 1) < 0.10, (n, row.nucleus, v, row.volume_um3)
    r = s.store.get("ihc3d/stack01/objects/density_per_mm3").value
    assert r == pytest.approx(20 / (30 * 160 * 160 * 0.09 * 1e-9), rel=0.06)
    assert "ihc3d.objects_cut_by_stack" in _codes(s)
    assert (s.store.run_dir / "labels3d" / "stack01.npz").exists()


def test_measure_positive_and_spots_match_truth(analysed):
    s, truth = analysed
    for n in s.stacks:
        t = truth[truth["stack"] == n].set_index("nucleus")
        m = _match(s, truth, n)
        # positive %
        r = s.pos["ki67_pos"]["stacks"][n]
        assert abs(r["pct_positive"] - 100 * t.positive.mean()) <= 5.0
        assert r["ashman_d"] > 2
        calls = pd.read_csv(s.store.run_dir / s.store.get(f"ihc3d/{n}/ki67_pos/objects").path).set_index("label")
        assert all(bool(calls.loc[m[k], "positive"]) == bool(t.loc[k, "positive"]) for k in t.index)
        # spots per nucleus
        po = s.spots["fish"]["stacks"][n]["per_object"].set_index("label")
        got = np.array([po.loc[m[k], "spots"] for k in t.index if not t.loc[k, "cut"]])
        want = t[~t.cut].n_spots.to_numpy()
        assert (got == want).mean() >= 0.85 and abs(got.mean() - want.mean()) <= 0.3, (got, want)
        # measurements of complete objects
        meas = s.meas[n].set_index("label")
        comp = meas[~meas.cut_top_bottom]
        assert comp["sphericity"].between(0.85, 1.02).all()
        assert (comp["dapi_ctcf"] < comp["dapi_integrated"]).all()
    assert s.store.get("ihc3d/stack01/measure/sphericity_median").value > 0.9


def test_spheres_have_sphericity_near_one(tmp_path):
    arr, truth, _ = make_stack(shape=(36, 128, 128), voxel=(0.5, 0.25, 0.25), n_nuclei=8, touching_pairs=0,
                               radius_um=(3.0, 3.5), spheres=True, seed=7)
    write_stack(tmp_path / "sph", "sph", arr, (0.5, 0.25, 0.25))
    s = Ihc3dSession(ArtifactStore(tmp_path / "o"))
    s.figures = False
    s.load(find_stacks(tmp_path / "sph"))
    s.segment("DAPI", nucleus_diameter_um=6.5)
    r = s.measure(channels=["DAPI"])["stacks"][0]
    assert r["medians_complete_objects"]["sphericity"] > 0.95
    assert abs(r["medians_complete_objects"]["eq_diameter_um"] / (2 * truth.a_x_um.median()) - 1) < 0.08


def test_depth_attenuation_finding_fires_only_when_planted(tmp_path, analysed):
    s0, _ = analysed
    assert "ihc3d.depth_attenuation" not in _codes(s0)
    d = tmp_path / "att"
    truth = make_stacks(d, n_stacks=2, attenuation=[0.6, 0.0], seed=5, keep_labels=True)
    s = Ihc3dSession(ArtifactStore(tmp_path / "o"))
    s.load(find_stacks(d))
    r = s.qc()
    f = [x for x in s.findings if x.code == "ihc3d.depth_attenuation"]
    assert len(f) == 1 and f[0].samples == ["stack01"]
    loss = r["stacks"][0]["channels"]["dapi"]["depth_attenuation"]["loss_pct"]
    assert 40 <= loss <= 70
    assert (s.store.run_dir / "artifacts" / "ihc3d__stack01__fig__depth.png").exists()
    # the local half-maximum keeps volumes right in the dim planes too
    s.segment("DAPI", nucleus_diameter_um=6.5)
    t = truth[(truth["stack"] == "stack01") & ~truth.touching & ~truth.cut]
    m = _match(s, truth, "stack01")
    obj = s.seg["stack01"]["objects"].set_index("label")
    err = [obj.loc[m[k], "volume_um3"] / v - 1 for k, v in zip(t.nucleus, t.volume_um3)]
    assert np.max(np.abs(err)) < 0.12
    assert any(x.code == "ihc3d.attenuated_stacks_in_results" for x in s.verify())


def test_out_of_focus_and_saturated_planes_are_flagged(tmp_path):
    from scipy import ndimage as ndi
    arr, _, _ = make_stack(shape=(24, 128, 128), n_nuclei=14, seed=9, saturate=True)
    blur = arr.astype(np.float32)
    for z in (11, 12):
        for c in range(arr.shape[1]):
            blur[z, c] = ndi.gaussian_filter(blur[z, c], 6)
    write_stack(tmp_path / "f", "fz", blur.astype(np.uint16), (1.0, 0.3, 0.3))
    s = Ihc3dSession(ArtifactStore(tmp_path / "o"))
    s.figures = False
    s.load(find_stacks(tmp_path / "f"))
    r = s.qc()["stacks"][0]
    assert {11, 12} <= set(r["channels"]["dapi"]["out_of_focus_planes"])
    assert {"ihc3d.out_of_focus_planes", "ihc3d.saturated_planes"} <= _codes(s)


# ------------------------------------------------------------ tools / agent
def _ws(d, tmp):
    ws = T.Workspace(d, tmp)
    return ws


def test_project_loads_into_the_2d_session_and_ihc_segment_runs(ome, tmp_path):
    d, truth = ome
    ws = _ws(d, tmp_path / "run")
    txt, err = T.execute(ws, "ihc3d_load", {})
    assert not err, txt
    txt, err = T.execute(ws, "ihc3d_project", {"method": "max", "channels": ["DAPI", "Ki67"]})
    assert not err, txt
    res = json.loads(txt)
    assert "undercount" in res["note"] and res["ihc_session"]["images"] == ["stack01_max", "stack02_max", "stack03_max"]
    s2 = ws.assays["ihc"]
    img = s2.images["stack01_max"]
    assert img.pixel_size_um == pytest.approx(0.3) and img.channels == ["dapi", "ki67"] and img.shape == (160, 160)
    assert img.modality == "fluorescence"
    txt, err = T.execute(ws, "ihc_segment", {"channel": "DAPI", "nucleus_diameter_um": 6.5})
    assert not err, txt
    n2d = json.loads(txt)["images"][0]["count"]
    n3d = int((truth["stack"] == "stack01").sum())
    assert 0.6 * n3d <= n2d <= n3d            # overlapping nuclei merge in the projection
    # a second projection keeps the first
    txt, err = T.execute(ws, "ihc3d_project", {"method": "edf", "images": ["stack01"]})
    assert not err, txt
    assert set(ws.assays["ihc"].images) == {"stack01_max", "stack02_max", "stack03_max", "stack01_edf"}
    assert (ws.out_dir / "projections" / "stack01_edf.ome.tif").exists()


def test_tools_accept_json_string_arguments(ome, tmp_path):
    d, _ = ome
    ws = _ws(d, tmp_path / "run")
    txt, err = T.execute(ws, "ihc3d_load", {"files": '["stack01.ome.tif", "stack02.ome.tif"]',
                                            "voxel_size_um": "[1.0, 0.3, 0.3]",
                                            "channel_names": '["DAPI", "Ki67", "FISH"]',
                                            "sample_map": '{"stack01.ome.tif": "mouse1", "stack02.ome.tif": "mouse1"}'})
    assert not err, txt
    assert [s["sample"] for s in json.loads(txt)["stacks"]] == ["mouse1", "mouse1"]
    txt, err = T.execute(ws, "ihc3d_segment", {"channel": "DAPI", "nucleus_diameter_um": 6.5,
                                               "images": '["stack01"]', "threshold": "auto_batch"})
    assert not err, txt
    assert [r["stack"] for r in json.loads(txt)["stacks"]] == ["stack01"]
    txt, err = T.execute(ws, "ihc3d_segment", {"channel": "DAPI", "nucleus_diameter_um": 6.5})
    assert not err, txt
    txt, err = T.execute(ws, "ihc3d_measure", {"channels": '["DAPI", "Ki67"]'})
    assert not err, txt
    txt, err = T.execute(ws, "ihc3d_positive", {"marker_channel": "Ki67", "threshold": '{"stack01": 0.3, "*": "auto_batch"}'})
    assert not err, txt
    assert json.loads(txt)["stacks"][0]["threshold_how"] == "given"
    txt, err = T.execute(ws, "ihc3d_count_spots", {"channel": "FISH", "spot_diameter_um": 0.5, "within": "objects"})
    assert not err, txt
    txt, err = T.execute(ws, "ihc3d_summarize", {})
    assert not err, txt
    smp = json.loads(txt)["samples"]
    assert len(smp) == 1 and smp[0]["n_stacks"] == 2
    txt, err = T.execute(ws, "ihc3d_write_table", {"filename": "nuclei.csv", "what": "objects",
                                                   "columns": '{"stack": "stack", "volume": "volume_um3", "ki67": "ki67_pos", "spots": "fish_spots"}'})
    assert not err, txt
    df = pd.read_csv(ws.out_dir / "nuclei.csv")
    assert list(df.columns) == ["stack", "volume", "ki67", "spots"] and len(df) >= 38
    for what in ("stacks", "samples", "spots"):
        txt, err = T.execute(ws, "ihc3d_write_table", {"filename": f"{what}.csv", "what": what})
        assert not err, txt


def test_replay_reproduces_numbers(analysed, ome, tmp_path):
    s, _ = analysed
    d, _ = ome
    s.summarize()
    r = replay(s.recipe(), d, ArtifactStore(tmp_path / "rep"))
    a = {k: v.value for k, v in s.store.items.items() if v.kind == "number"}
    b = {k: v.value for k, v in r.store.items.items() if v.kind == "number"}
    assert a and set(a) == set(b)
    assert all(a[k] == b[k] or (np.isnan(a[k]) and np.isnan(b[k])) for k in a)


def test_detection_sends_zstacks_to_the_3d_tools(ome, tmp_path):
    import tifffile
    from benchanalyst.detect import detect_folder
    d, _ = ome
    r = detect_folder(d)
    assert r["assay"] == "ihc3d" and r["confidence"] == "high" and r["samples"] == ["stack01", "stack02", "stack03"]
    assert "voxel size" in r["draft_sheet"].lower()
    arr, _, _ = make_stack(shape=(6, 48, 48), n_nuclei=2, touching_pairs=0, radius_um=(1.5, 2.0), seed=2)
    write_stack(tmp_path / "pl", "fieldA", arr, (1.0, 0.3, 0.3), layout="planes")
    r = detect_folder(tmp_path / "pl")
    assert r["assay"] == "ihc3d" and r["samples"] == ["fieldA"]
    # 2-D multichannel images are still immunofluorescence
    d2 = tmp_path / "flat"
    d2.mkdir()
    for i in range(2):
        tifffile.imwrite(d2 / f"img{i}.ome.tif", arr[3], ome=True, metadata={"axes": "CYX"})
    assert detect_folder(d2)["assay"] == "if"
    assert agent.zstack_note(d) and not agent.zstack_note(d2)


def test_agent_run_with_3d_tools_methods_and_reproduce(tmp_path):
    from benchanalyst.methods import methods_markdown
    d = tmp_path / "data"
    make_stacks(d, n_stacks=2, shape=(16, 96, 96), n_nuclei=8, touching_pairs=1, seed=11)
    (d / "experiment.md").write_text("# Ki67 in organoids\n\nZ-stacks, DAPI / Ki67 / FISH, voxel 1.0 x 0.3 x 0.3 um. "
                                     "Nuclei about 6.5 um. Report nuclei per mm3 and % Ki67+ per stack.\n")
    report = ("Nuclei in stack01: [[ihc3d/stack01/objects/count]] ([[ihc3d/stack01/objects/density_per_mm3]] per "
              "mm3); Ki67+ [[ihc3d/stack01/ki67_pos/pct_of_objects]]%.")

    def ack_all(messages):
        try:
            fs = [f for f in json.loads(messages[-1]["content"]).get("findings") or []
                  if f["severity"] in ("warn", "block") and not f.get("acknowledged")]
        except (json.JSONDecodeError, AttributeError):
            fs = []
        return [("acknowledge", {"key": f["key"], "handling": "reported"}) for f in fs] \
            or [("list_artifacts", {"prefix": "ihc3d/stack01"})]

    def ack_rest(messages):
        try:
            rest = json.loads(messages[-1]["content"]).get("remaining") or []
        except (json.JSONDecodeError, AttributeError):
            rest = []
        return [("acknowledge", {"key": f["key"], "handling": "reported"}) for f in rest] \
            or [("list_artifacts", {"prefix": "ihc3d/stack02"})]
    steps = [
        [("ihc3d_load", {})], [("ihc3d_qc", {})],
        [("ihc3d_segment", {"channel": "DAPI", "nucleus_diameter_um": 6.5})],
        [("ihc3d_positive", {"marker_channel": "Ki67"})],
        [("ihc3d_project", {"method": "max", "channels": ["DAPI"]})],
        [("ihc_segment", {"channel": "DAPI", "nucleus_diameter_um": 6.5})],
        [("ihc3d_summarize", {})],
        [("ihc3d_write_table", {"filename": "summary.csv", "what": "stacks"})],
        [("verify", {})], ack_all, ack_rest,
        [("finish", {"report": report})],
    ]
    run = tmp_path / "run"
    client = ScriptedClient(steps)
    meta = agent.analyze(d, run, AgentConfig(max_turns=20), client=client)
    assert meta["finished"] and meta["tool_errors"] == 0, meta
    assert "ihc3d_load" in client.seen[0][0]["content"] and "The data folder holds z-stacks" in client.seen[0][0]["content"]
    txt = methods_markdown(run)
    assert "3-D image analysis" in txt and "3-D watershed" in txt and "undercount" in txt
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    p = subprocess.run([sys.executable, str(run / "reproduce.py"), str(d), str(tmp_path / "rep")],
                       capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    a = {x["id"]: x["value"] for x in json.loads((run / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith(("ihc3d/", "ihc/stack"))}
    b = {x["id"]: x["value"] for x in json.loads((tmp_path / "rep" / "artifacts.json").read_text())
         if x["kind"] == "number" and x["id"].startswith(("ihc3d/", "ihc/stack"))}
    assert any(k.startswith("ihc/stack01_max/") for k in a)
    assert a and a == b


def test_3d_tools_offered_only_for_zstack_folders(tmp_path):
    """The ihc3d_ tool schemas reach the model only when the data folder holds z-stacks (2-D runs keep their tools)."""
    from benchanalyst import agent
    from benchanalyst.agent import AgentConfig
    from benchanalyst.synth_ihc import make_images

    class Spy(ScriptedClient):
        def create(self, model, messages, tools=None, **kw):
            if tools is not None:
                self.offered = sorted(t["function"]["name"] for t in tools)
            return super().create(model, messages, tools=tools, **kw)

    stacks = tmp_path / "stacks"
    make_stacks(stacks, n_stacks=1, layout="ome", seed=3)
    flat = tmp_path / "flat"
    make_images(flat, seed=1, n_images=2, size=128)
    for d, want in ((stacks, True), (flat, False)):
        c = Spy(["done"])
        agent.analyze(d, tmp_path / f"run_{d.name}", AgentConfig(max_turns=1, model="t"), client=c)
        assert any(n.startswith("ihc3d_") for n in c.offered) is want, d.name
        assert "ihc_load" in c.offered
