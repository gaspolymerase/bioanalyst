"""Raw data previews (web_preview.py) on the demo data's kinds of file: images and gels, movies (mean image and frames),
FCS (channels and a density plot), h5ad (cells, genes, obs columns), plates (a heat map's values), count tables, sheets;
and paths outside the run's data folder refused."""

import json
import os

import numpy as np
import pytest
from fastapi.testclient import TestClient

from benchanalyst.agent import AgentConfig
from benchanalyst.web import create_app
from conftest import synth_sample, write_fcs

PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    """A data folder with one file of each kind the demo analyses have, made by the same generators."""
    import tifffile
    from benchanalyst.synth_bulkrna import make_counts
    from benchanalyst.synth_calcium import make_movie, write_movie
    from benchanalyst.synth_elisa import make_plate
    from benchanalyst.synth_gel import make_gel
    from benchanalyst.synth_multiplex import make_plate as make_multiplex
    from benchanalyst.synth_scrna import make_dataset
    from benchanalyst.synth_survival import make_survival_table
    root = tmp_path_factory.mktemp("preview")
    data = root / "data"
    data.mkdir()
    x, _ = synth_sample(np.random.default_rng(1), n=3000)
    write_fcs(data / "m1.fcs", x)
    mv, _ = make_movie(shape=(60, 48, 48), fps=10, n_cells=6, seed=2)
    write_movie(data, "wt1_fov1", mv, 10.0, 1.0)
    tifffile.imwrite(data / "stack.tif", np.random.default_rng(3).integers(0, 4000, (5, 40, 40), dtype=np.uint16),
                     metadata={"axes": "ZYX"}, ome=True)
    make_gel(root / "gel", seed=1)
    gel = next((root / "gel").glob("*.tif"))
    os.replace(gel, data / "gel1.tif")
    make_plate(root / "elisa", seed=7)
    os.replace(root / "elisa" / "plate.csv", data / "plate.csv")
    os.replace(root / "elisa" / "layout.csv", data / "layout.csv")
    make_scrna = make_dataset(root / "sc", seed=0, n_samples_per_group=1, n_cells=120, n_genes=80)
    del make_scrna
    os.replace(next((root / "sc").glob("*.h5ad")), data / "s1.h5ad")
    make_counts(root / "rna", seed=0, n_genes=300)
    counts = next(p for p in (root / "rna").iterdir() if p.suffix in (".tsv", ".txt", ".csv") and "count" in p.name.lower())
    os.replace(counts, data / counts.name)
    make_multiplex(root / "mx", seed=0, n_samples=8)
    os.replace(next((root / "mx").glob("*.csv")), data / "Plate1_xponent.csv")
    make_survival_table(root / "surv", seed=0, n_per_group=6)
    os.replace(next((root / "surv").glob("*.csv")), data / "survival.csv")
    (data / "experiment.md").write_text("# Calcium imaging\n\nSix cultures, **10 Hz**, pixel 1 µm.\n\n<script>x()</script>\n")
    (data / ".hidden.csv").write_text("a,b\n1,2\n")
    (data / "BenchAnalyst").mkdir()
    (data / "BenchAnalyst" / "old.png").write_bytes(PNG)
    (root / "secret.txt").write_text("not data")
    home = root / "home"
    app = create_app(home, AgentConfig(max_turns=5))
    jid = "20261203-130000-beef"
    rd = home / "runs" / jid
    rd.mkdir(parents=True)
    (rd / "job.json").write_text(json.dumps({"id": jid, "title": "previews", "status": "finished", "data_dir": str(data)}))
    return TestClient(app), jid, data, rd, counts.name


def _data(demo):
    return demo[2]


def info(c, jid, rel):
    r = c.get(f"/api/runs/{jid}/rawdata/info", params={"path": rel})
    assert r.status_code == 200, (rel, r.text)
    return r.json()


def image(c, jid, rel, **q):
    r = c.get(f"/api/runs/{jid}/rawdata/image", params={"path": rel, **q})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content.startswith(PNG), (rel, r.text[:200])
    return r.content


def test_listing_gives_each_file_its_preview(demo):
    c, jid, data, _, counts = demo
    got = c.get(f"/api/runs/{jid}/rawdata").json()
    assert got["online"] and got["folder"] == str(data)
    kinds = {f["name"]: f["preview"] for f in got["files"]}
    assert kinds["m1.fcs"] == "fcs" and kinds["wt1_fov1.ome.tif"] == "movie" and kinds["stack.tif"] == "stack"
    assert kinds["gel1.tif"] == "gel" and kinds["plate.csv"] == "plate" and kinds["layout.csv"] == "plate"
    assert kinds["s1.h5ad"] == "cells" and kinds[counts] == "matrix" and kinds["experiment.md"] == "text"
    assert kinds["survival.csv"] == "table" and kinds["Plate1_xponent.csv"] == "table"
    assert ".hidden.csv" not in kinds and not any(n.startswith("BenchAnalyst") for n in kinds)


def test_images_movies_and_stacks(demo):
    c, jid, _, rd, _ = demo
    mv = info(c, jid, "wt1_fov1.ome.tif")
    assert mv["type"] == "image" and mv["planes"] == 60 and mv["plane_axis"] == "T" and mv["mean"]
    assert mv["frame_rate_hz"] == 10.0 and mv["pixel_size_um"] == 1.0 and (mv["width"], mv["height"]) == (48, 48)
    mean, frame = image(c, jid, "wt1_fov1.ome.tif", size="large"), image(c, jid, "wt1_fov1.ome.tif", size="large", plane="7")
    assert mean != frame
    assert image(c, jid, "wt1_fov1.ome.tif", plane="99999")                 # clamped to the last frame
    assert c.get(f"/api/runs/{jid}/rawdata/image", params={"path": "wt1_fov1.ome.tif", "plane": "x"}).status_code == 400
    st = info(c, jid, "stack.tif")
    assert st["planes"] == 5 and st["plane_axis"] == "Z" and st["plane_word"] == "Plane"
    image(c, jid, "stack.tif", plane="2")
    gel = info(c, jid, "gel1.tif")
    assert gel["type"] == "image" and gel["planes"] == 1
    from PIL import Image
    import io
    thumb = Image.open(io.BytesIO(image(c, jid, "gel1.tif")))
    assert max(thumb.size) <= 320
    assert any((rd / ".previews").glob("*.png"))                             # cached in the run folder


def test_fcs_channels_and_density(demo):
    c, jid, _, _, _ = demo
    f = info(c, jid, "m1.fcs")
    assert f["type"] == "fcs" and f["events"] == 3000
    assert [ch["name"] for ch in f["channels"]] == ["FL1-H", "FL2-H", "FL3-H"] and f["channels"][0]["stain"]
    a = image(c, jid, "m1.fcs")
    b = image(c, jid, "m1.fcs", x="FL1-H", y="FL3-H", size="large")
    assert a != b
    assert c.get(f"/api/runs/{jid}/rawdata/image", params={"path": "m1.fcs", "x": "nope", "y": "FL1-H"}).status_code == 400


def test_cells_tables_plates_and_sheets(demo):
    c, jid, _, _, counts = demo
    sc = info(c, jid, "s1.h5ad")
    import anndata
    a = anndata.read_h5ad(_data(demo) / "s1.h5ad", backed="r")
    assert sc["type"] == "cells" and (sc["cells"], sc["genes"]) == (a.n_obs, a.n_vars) and sc["obs"] == list(a.obs.columns)
    a.file.close()
    pl = info(c, jid, "plate.csv")
    assert pl["plate"]["rows"] == list("ABCDEFGH") and pl["plate"]["cols"] == list(range(1, 13))
    assert pl["plate"]["max"] > pl["plate"]["min"] and len(pl["plate"]["values"]) == 8
    lay = info(c, jid, "layout.csv")
    assert lay["plate"]["labels"][0][0].upper().startswith("STD")
    ct = info(c, jid, counts)
    assert ct["type"] == "table" and ct["n_rows"] >= 300 and len(ct["rows"]) == 12 and ct["n_cols"] >= 4
    mx = info(c, jid, "Plate1_xponent.csv")
    assert mx.get("skipped", 0) > 0 and "Sample" in mx["header"]                 # the instrument's preamble is skipped
    sv = info(c, jid, "survival.csv")
    assert sv["n_rows"] == 12 and sv["header"]
    sheet = info(c, jid, "experiment.md")
    assert "<strong>10 Hz</strong>" in sheet["html"] and "<script>" not in sheet["html"]


@pytest.mark.parametrize("rel", ["../secret.txt", "../../home/runs", "/etc/passwd", "BenchAnalyst/old.png", ".hidden.csv",
                                 "nope.csv", "", "sub/../../secret.txt", "C:\\Windows\\win.ini", "..%2Fsecret.txt"])
def test_paths_outside_the_data_are_refused(demo, rel):
    c, jid, _, _, _ = demo
    for ep in ("info", "image"):
        assert c.get(f"/api/runs/{jid}/rawdata/{ep}", params={"path": rel}).status_code in (404, 422), (ep, rel)


def test_symlink_out_of_the_folder_is_refused(demo, tmp_path):
    c, jid, data, _, _ = demo
    link = data / "link.txt"
    if not link.exists():
        link.symlink_to(data.parent / "secret.txt")
    try:
        assert c.get(f"/api/runs/{jid}/rawdata/info", params={"path": "link.txt"}).status_code == 404
    finally:
        link.unlink()
    assert c.get("/api/runs/no-such-run/rawdata").status_code == 404
