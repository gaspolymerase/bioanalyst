"""Reproducing a paper (reproduce.py, web_public.py), offline: a CELLxGENE-like dataset with the authors' cell types
(synthetic PBMC with known truth) stands in for the download. The paper's parameters (with their sentences) go into
the experiment, the paper pipeline runs them without a model as an ordinary run, and the comparison reports the
parameters used, the agreement with the authors' labels and each type's share, through the app's routes too."""

import json
import shutil

import anndata as ad
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from benchanalyst import connectors as C
from benchanalyst import reproduce as R
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.synth_scrna import make_dataset, truth_dir
from benchanalyst.web import create_app
from test_lab import _wait

METHODS = [{"title": "Methods / scRNA-seq analysis", "kind": "methods", "text":
            "Single-cell data were analyzed with Scanpy. Cells with fewer than 300 genes or more than 12% mitochondrial "
            "reads were removed. The top 500 highly variable genes were used and the first 20 principal components; "
            "Leiden clustering at a resolution of 0.5. Batches were integrated with Harmony."},
           {"title": "Results", "kind": "results", "text": "We profiled 2,400 cells from 6 donors and found 6 cell types."}]


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("repro")
    src = tmp / "synth"
    make_dataset(src, seed=6, n_cells=400, layout="single")
    a = ad.read_h5ad(src / "cells.h5ad")
    truth = pd.read_csv(truth_dir(src) / "cells.csv").set_index("cell_id")
    a.obs["donor_id"] = a.obs["sample"].astype(str)
    a.obs["cell_type"] = truth.loc[a.obs_names, "cell_type"].values        # the authors' labels
    a.obs["tissue"] = "blood"
    del a.obs["sample"]
    f = tmp / "pbmc.h5ad"
    a.write_h5ad(f)
    return f


def _dossier():
    from benchanalyst import paper_methods as PM
    paper = {"db": "europepmc", "accession": "PMC0000001", "kind": "paper", "title": "A synthetic PBMC atlas",
             "journal": "Test Journal", "date": "2026", "doi": "10.9999/synthetic.1", "authors": "Doe J",
             "extra": {"open_access": True}}
    return {"paper": paper, "full_text": True, "assay": "scrna", "notes": [], "data_availability": "",
            "parameters": PM.scrna_parameters(METHODS), "methods": PM.scrna_methods(METHODS),
            "claims": PM.claims(METHODS), "datasets": []}


def _fake_fetch(h5):
    def fetch(db, accession, root, names=None, max_bytes=None, progress=None, extract=True):
        folder = __import__("pathlib").Path(root) / f"{db}_{accession}"
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy(h5, folder / "pbmc.h5ad")
        if progress:
            progress({"file": "pbmc.h5ad", "bytes": h5.stat().st_size, "total": h5.stat().st_size})
        return {"folder": str(folder), "files": [{"name": "pbmc.h5ad", "path": str(folder / "pbmc.h5ad")}],
                "source": {"url": "https://cellxgene.cziscience.com/collections/x"}, "assays": ["scrna"]}
    return fetch


def test_prepare_run_and_compare(dataset, tmp_path, monkeypatch):
    monkeypatch.setattr(C, "fetch", _fake_fetch(dataset))
    d = _dossier()
    assert {p["key"] for p in d["parameters"]} >= {"min_genes", "max_pct_mito", "n_hvg", "n_pcs", "resolution"}
    prep = R.prepare(d, "cellxgene", "x", tmp_path / "public", params={"n_pcs": 15})
    spec = prep["spec"]
    assert spec["data"]["label_column"] == "cell_type" and spec["data"]["donor_column"] == "donor_id"
    assert next(p for p in spec["parameters"] if p["key"] == "n_pcs")["edited"] is True
    sheet = (tmp_path / "public" / "cellxgene_x" / "experiment.md").read_text()
    assert "fewer than 300 genes" in sheet and "Harmony" in sheet          # the quotes and the method that differs
    assert R.settings_from_spec(spec)["scrna.resolution"] == 0.5
    out = tmp_path / "run"
    meta = R.run_pipeline(prep["folder"], out)
    assert meta["finished"], meta
    rec = json.loads((out / "recipe.json").read_text())["assays"]["scrna"]["ops"]
    proc = [o for o in rec if o["op"] == "process"][-1]
    filt = [o for o in rec if o["op"] == "filter"][-1]
    assert proc["n_pcs"] == 15 and proc["resolution"] == 0.5 and proc["n_hvg"] == 500
    assert filt["min_genes"] == 300 and filt["max_pct_mito"] == 12
    r = json.loads((out / R.RESULT).read_text())
    lab = next(t for t in r["targets"] if t["what"] == "author_labels")
    assert lab["ari"] > 0.8 and lab["verdict"] == "close" and lab["n_published_types"] == 6
    mono = next(x for x in lab["types"] if x["type"] == "CD14 monocyte")
    assert abs(mono["published_pct"] - mono["reproduced_pct"]) < 3
    assert all(p["same"] for p in r["parameters"])
    assert any(m["value"] == "Harmony" for m in r["methods_differ"])
    cells = next(t for t in r["targets"] if t["what"] == "cells")
    assert cells["published"] == 2400 and cells["reproduced"] == ArtifactStore.load(out).get("scrna/qc/n_cells_after_filter").value
    md = (out / "REPRODUCTION.md").read_text()
    assert "ARI" in md and "fewer than 300 genes" in md


def test_through_the_app(dataset, tmp_path, monkeypatch):
    monkeypatch.setattr(C, "fetch", _fake_fetch(dataset))
    monkeypatch.setattr(R, "dossier", lambda ident: _dossier())
    home = tmp_path / "home"
    c = TestClient(create_app(home, AgentConfig(max_turns=30)))
    dbs = c.get("/api/public/databases").json()
    assert dbs["enabled"] and any(x["name"] == "cellxgene" for x in dbs["databases"])
    t = c.post("/api/reproduce/dossier", json={"id": "10.9999/synthetic.1"}).json()
    for _ in range(100):
        t = c.get(f"/api/tasks/{t['id']}").json()
        if t["status"] != "running":
            break
        __import__("time").sleep(0.1)
    assert t["status"] == "done" and t["result"]["parameters"]
    s = c.post("/api/reproduce/start", json={"task": t["id"], "db": "cellxgene", "accession": "x", "mode": "pipeline"}).json()
    for _ in range(300):
        s = c.get(f"/api/tasks/{s['id']}").json()
        if s["status"] != "running":
            break
        __import__("time").sleep(0.1)
    assert s["status"] == "done", s
    jid = s["result"]["run"]
    st = _wait(c, jid, timeout=180)
    assert st["status"] == "finished", st
    r = c.get(f"/api/runs/{jid}/reproduction").json()
    assert next(x for x in r["targets"] if x["what"] == "author_labels")["ari"] > 0.8
    assert (home / "public-data" / "cellxgene_x" / R.SPEC).exists()
    # an ordinary analysis is not a reproduction
    assert c.put("/api/public/settings", json={"enabled": False}).json()["enabled"] is False
    assert c.get("/api/public/search", params={"q": "heart"}).status_code == 409
