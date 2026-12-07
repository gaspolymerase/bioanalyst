"""Publication movies (movie.py, render_movie, web_viewer3d.py /movie/*): checked settings, frames with their scale bar,
labels and stamp, the PNG frames zip always, an H.264 MP4 when the server has an encoder (none: the frames only, and
the app records in the browser), a time-lapse of a movie file, and the movie recorded as a step that Figures lists
with its provenance."""

import io
import json
import sys
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "desktop" / "dev"))

from benchanalyst import movie, viewer3d  # noqa: E402


def test_settings_are_checked_with_defaults():
    s = movie.check_settings({"mode": "rotate", "seconds": 2, "fps": 12, "width": 641, "height": 361}, 3, 30)
    assert (s["width"], s["height"]) == (640, 360)      # even, for H.264
    assert s["frames"] == 24 and s["path"] == {"axis": "y", "start_deg": 0.0, "end_deg": 360.0, "tilt_deg": 15.0,
                                               "ease": False}
    z = movie.check_settings({"mode": "zsweep", "z_range": [2, 9], "there_and_back": True}, 1, 30)
    assert z["frames"] == 8 + 7 and z["fps"] == 10
    t = movie.check_settings({"mode": "timelapse", "t_range": [0, 99], "step": 5}, 1, 1, frames=600)
    assert t["frames"] == 20
    for bad in ({"mode": "spin"}, {"width": 50}, {"fps": 200}, {"mode": "zsweep", "z_range": [0, 30]},
                {"mode": "rotate", "path": {"axis": "z"}}, {"scale_bar_um": "big"}):
        with pytest.raises(movie.MovieError):
            movie.check_settings(bad, 1, 30)
    assert movie.nice_length(13.7) == 10 and movie.nice_length(0.37) == 0.2 and movie.nice_length(64) == 50


def _view():
    from benchanalyst.synth_ihc3d import make_stack
    arr, truth, lab = make_stack(shape=(16, 80, 80), n_nuclei=6, touching_pairs=0, seed=4)
    return viewer3d.StackView("s1", np.moveaxis(arr, 1, -1), ["DAPI", "Ki67", "FISH"], (1.0, 0.3, 0.3), 4095,
                              "s1.ome.tif"), lab


def test_frames_carry_the_scale_bar_names_and_stamp_and_the_zip_always(tmp_path, monkeypatch):
    monkeypatch.setenv("BENCHANALYST_NO_FFMPEG", "1")
    v, lab = _view()
    s = movie.check_settings({"mode": "zsweep", "fps": 8, "width": 480, "height": 270, "overlay": True,
                              "title": "s1"}, 3, v.shape[0])
    plan = movie.channel_plan(v, None)
    rec = movie.render(movie.zsweep_frames(v, s, plan, lab), s, tmp_path, "s1_zsweep", {"source": "s1"})
    assert rec["encoder"] is None and "mp4" not in rec["files"]           # no encoder: the frames only
    with zipfile.ZipFile(tmp_path / rec["files"]["frames_zip"]) as z:
        frames = sorted(n for n in z.namelist() if n.endswith(".png"))
        meta = json.loads(z.read("movie.json"))
        from PIL import Image
        im = np.asarray(Image.open(io.BytesIO(z.read(frames[8]))).convert("RGB"))
    assert len(frames) == 16 and meta["fps"] == 8 and meta["size"] == [480, 270] and "ffmpeg" in meta["encode_hint"]
    assert im.shape == (270, 480, 3)
    # the scale bar: a white bar near the bottom left; the channel names in their colours at the top left
    bottom = im[230:262, 10:150]
    assert (bottom.min(axis=2) > 240).sum() > 60
    top = im[5:30, 5:200].astype(int)
    blue = (top[..., 2] > 180) & (top[..., 0] < 140)            # DAPI's sky blue
    assert blue.sum() > 10
    assert (tmp_path / "s1_zsweep_poster.png").exists() and json.loads((tmp_path / "s1_zsweep.json").read_text())["frames"] == 16
    # the objects' outlines in cerulean on the frames
    cer = (np.abs(im[..., 0].astype(int) - 61) < 12) & (np.abs(im[..., 1].astype(int) - 143) < 12) & \
        (np.abs(im[..., 2].astype(int) - 214) < 12)
    assert cer.sum() > 30


def test_rotation_turns_and_is_written_as_h264_when_there_is_an_encoder(tmp_path):
    if movie.ffmpeg_path() is None:
        pytest.skip("no H.264 encoder here: the PNG frames are the output (tested above)")
    v, lab = _view()
    s = movie.check_settings({"mode": "rotate", "fps": 6, "seconds": 1, "width": 320, "height": 240,
                              "quality": "draft", "path": {"tilt_deg": 0}}, 3, v.shape[0])
    plan = movie.channel_plan(v, [{"name": "DAPI", "on": True}])
    assert [p[1] for p in plan] == ["DAPI"]
    frames = list(movie.rotate_frames(v, s, plan, None))
    a0, a3 = (np.asarray(f.convert("L"), float) for f in (frames[0], frames[3]))
    assert np.abs(a0 - a3).mean() > 2                      # a quarter turn later the view differs
    rec = movie.render(iter(frames), s, tmp_path, "s1_rotate")
    mp4 = tmp_path / rec["files"]["mp4"]
    assert rec["encoder"] == "ffmpeg libx264 (H.264)" and mp4.read_bytes()[4:8] == b"ftyp" and mp4.stat().st_size > 2000


def test_a_timelapse_of_a_movie_file(tmp_path):
    from benchanalyst.synth_calcium import make_movie, write_movie
    from benchanalyst.tools_marks import make_movie as render_source
    mv, _ = make_movie(shape=(40, 48, 48), fps=10, n_cells=4, seed=1)
    write_movie(tmp_path / "data", "fov1", mv, 10.0, 1.0)
    data = tmp_path / "data"
    ws = SimpleNamespace(assays={}, out_dir=tmp_path / "run", data_path=lambda rel: data / rel)
    (tmp_path / "run").mkdir()
    rec = render_source(ws, next(p.name for p in data.iterdir() if p.suffix == ".tif" or p.name.endswith(".tif")),
                        {"mode": "timelapse", "fps": 20, "step": 2, "width": 320, "height": 240}, tmp_path / "out")
    assert rec["kind"] == "series" and rec["frames"] == 20 and rec["settings"]["mode"] == "timelapse"


@pytest.fixture(scope="module")
def run3d(tmp_path_factory):
    import demo_assays
    import demo_ihc3d
    base = tmp_path_factory.mktemp("movie")
    home, data = base / "home", base / "data"
    (home / "runs").mkdir(parents=True)
    demo_ihc3d.make_data(data / "z")
    rid, meta = demo_assays._finished(home, data / "z", demo_ihc3d.TITLE, demo_ihc3d.steps())
    assert meta.get("finished"), meta.get("reason")
    from fastapi.testclient import TestClient

    from benchanalyst.agent import AgentConfig
    from benchanalyst.web import create_app
    yield {"tc": TestClient(create_app(home, AgentConfig(model="demo-scripted"))), "rid": rid, "home": home}
    from benchanalyst import bench
    bench.forget()


def test_render_then_record_as_a_step_listed_in_figures(run3d):
    tc, rid = run3d["tc"], run3d["rid"]
    enc = tc.get(f"/api/runs/{rid}/movie/encoder").json()
    assert set(enc) == {"server_mp4", "encoder", "fallback"}
    settings = {"mode": "zsweep", "fps": 10, "width": 480, "height": 270, "overlay": True, "z_range": [5, 14],
                "channels": [{"name": "DAPI", "color": "#56B4E9", "window": [500, 3000], "on": True},
                             {"name": "Ki67", "on": False}, {"name": "FISH", "on": False}]}
    r = tc.post(f"/api/runs/{rid}/movie/render", json={"stack": "ctl1", "settings": settings}).json()
    while r.get("pending"):
        time.sleep(0.3)
        r = tc.get(f"/api/runs/{rid}/movie/render/{r['pending']}").json()
    assert r["frames"] == 10 and r["channels_shown"] == ["DAPI"]
    assert tc.get(r["urls"]["frames_zip"], params={"frame": 3}).headers["content-type"] == "image/png"
    assert tc.get(r["urls"]["frames_zip"]).status_code == 200
    # nothing saved to the analysis by a render
    assert not (run3d["home"] / "runs" / rid / "movies").exists()
    s = tc.post(f"/api/runs/{rid}/movie/save", json={"stack": "ctl1", "settings": settings}).json()
    t0 = time.time()
    while time.time() - t0 < 240:
        st = tc.get(f"/api/runs/{s['id']}").json()
        if st["status"] in ("finished", "stopped", "error"):
            break
        time.sleep(0.3)
    assert st["status"] == "finished"
    doc = tc.get(f"/api/runs/{s['id']}/bench").json()
    step = next(x for x in doc["steps"] if x["op"] == "render_movie")
    assert step["name"] == "Make a movie" and "10 frames" in step["summary"] and step["figures"]
    mv = tc.get(f"/api/runs/{s['id']}/movies").json()["movies"]
    assert len(mv) == 1 and mv[0]["step"]["id"] == step["id"] and mv[0]["settings"]["z_range"] == [5, 14]
    assert tc.get(mv[0]["urls"]["frames_zip"]).status_code == 200
    store = json.loads((run3d["home"] / "runs" / s["id"] / "artifacts.json").read_text())
    ids = {a["id"] for a in store}
    assert {"movie/ctl1_zsweep/settings", "movie/ctl1_zsweep/frames", "movie/ctl1_zsweep/fig/poster"} <= ids
