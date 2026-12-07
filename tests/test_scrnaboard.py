"""The scRNA working board (scrnaboard.py): the board payload from a finished run, genes on the cells and as a dot
plot, the re-clustering preview (at the recorded parameters it is the analysis's own clustering; elsewhere its
clusters are the ones the new version gets), QC previews equal to what scrna_filter keeps, and Apply as a new version
without the model: a new resolution with the scientist's labels, a renamed cell type (its DE and the report's
citations follow), and new QC thresholds (cell types carried over to the new clusters)."""

import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from benchanalyst import scrnaboard as sb
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.synth_scrna import CELL_TYPES, make_dataset
from benchanalyst.web import create_app
from conftest import ScriptedClient
from test_lab import _wait

MARKERS = {t: v["markers"] for t, v in CELL_TYPES.items()}
MONO = "CD14 monocyte"
REPORT = ("CD14 monocytes were [[scrna/s1/CD14_monocyte/pct_of_cells]] of s1 and [[scrna/s4/CD14_monocyte/pct_of_cells]] "
          "of s4; pseudobulk DE in CD14 monocytes found [[scrna/de/treated_vs_control/CD14_monocyte/n_sig]] genes; "
          "[[scrna/qc/n_cells_after_filter]] cells passed QC.")


def _steps():
    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "noted"})
                for f in res["open_findings"]] or [("list_artifacts", {"prefix": "scrna/qc"})]
    return [
        [("scrna_load", {"sample_sheet": "samples.csv"})],
        [("scrna_qc_summary", {"doublets": False})],
        [("scrna_filter", {"min_genes": 50, "max_pct_mito": 30})],
        [("scrna_process", {"n_hvg": 500, "n_pcs": 20, "resolution": 0.5})],
        [("scrna_markers", {"n": 5})],
        [("scrna_annotate", {"marker_sets": MARKERS})],
        [("scrna_pseudobulk_de", {"cell_type": MONO, "group_key": "condition", "group_a": "control",
                                  "group_b": "treated"})],
        [("scrna_write_table", {"filename": "cell_labels.csv", "what": "cell_labels"}),
         ("scrna_write_table", {"filename": "proportions.csv", "what": "proportions"}),
         ("scrna_write_table", {"filename": "de_monocyte.csv", "what": "de"})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": REPORT})],
    ]


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("scrnaboard")
    data = tmp / "pbmc"
    make_dataset(data, seed=6, n_cells=300)
    client = ScriptedClient(_steps())
    home = tmp / "home"
    c = TestClient(create_app(home, AgentConfig(max_turns=30), client_factory=lambda: client))
    jid = c.post("/api/runs/local", json={"paths": [str(data)], "title": "PBMC"}).json()["id"]
    st = _wait(c, jid, timeout=120)
    assert st["status"] == "finished", st
    return type("Run", (), {"c": c, "jid": jid, "dir": home / "runs" / jid, "home": home})


def _stored(run_dir, aid):
    a = ArtifactStore.load(run_dir).get(aid)
    return None if a is None else a.value


def _new_version(run, response, timeout=180):
    r = run.c.post(f"/api/runs/{run.jid}/adjust", json={"responses": [{"kind": "scrna", **response}]})
    assert r.status_code == 200, r.text
    st = _wait(run.c, r.json()["id"], timeout=timeout)
    return st, run.home / "runs" / r.json()["id"], r.json()["changes"]


# ------------------------------------------------------------------ the board
def test_board_is_the_analysis(run):
    b = run.c.get(f"/api/runs/{run.jid}/scrna-board").json()
    assert b["annotated"] and b["params"]["resolution"] == 0.5 and b["params"]["n_pcs"] == 20
    for cl in b["clusters"]:
        assert cl["n_cells"] == _stored(run.dir, f"scrna/clusters/{cl['id']}/n_cells")
        assert cl["label"] in {t["name"] for t in b["cell_types"]} and cl["top_markers"]
    assert {t["name"] for t in b["cell_types"]} >= {MONO, "B cell", "T cell"}
    assert sum(t["n_cells"] for t in b["cell_types"]) == b["n_cells"] == _stored(run.dir, "scrna/qc/n_cells_after_filter")
    assert "condition" in b["fields"] and b["group_field"] == "condition"
    assert {m["key"] for m in b["qc"]["metrics"]} == {"n_genes", "total_counts", "pct_mito"}
    assert b["qc"]["thresholds"] == {"min_genes": 50, "max_pct_mito": 30, "max_genes": None, "min_counts": None,
                                     "max_counts": None, "remove_doublets": False}
    cells = run.c.get(f"/api/runs/{run.jid}/scrna-board/cells").json()
    assert cells["n_shown"] == len(cells["x"]) == len(cells["type"]) == b["n_cells"]
    # each cell's type, as sent, adds up to the stored proportions
    n_mono = sum(1 for t in cells["type"] if cells["types"][t] == MONO)
    assert n_mono == next(t["n_cells"] for t in b["cell_types"] if t["name"] == MONO)


def test_genes_and_search(run):
    c, jid = run.c, run.jid
    assert "CD3D" in c.get(f"/api/runs/{jid}/scrna-board/search", params={"q": "cd3"}).json()["genes"]
    g = c.post(f"/api/runs/{jid}/scrna-board/genes", json={"genes": ["cd14", "MS4A1", "NOPE1"]}).json()
    assert g["genes"] == ["CD14", "MS4A1"] and g["missing"] == ["NOPE1"]
    dot = g["dot"]["cell_type"]
    best = dot["groups"][int(np.argmax(dot["mean"]["CD14"]))]
    assert best == MONO
    assert dot["groups"][int(np.argmax(dot["pct"]["MS4A1"]))] == "B cell"
    assert len(g["values"]["CD14"]) == c.get(f"/api/runs/{jid}/scrna-board").json()["n_shown"]
    assert set(g["dot"]) == {"cell_type", "cluster", "sample"}


# ------------------------------------------------------------------ previews
def test_recluster_at_the_recorded_parameters_is_the_analysis(run):
    p = run.c.post(f"/api/runs/{run.jid}/scrna-board/recluster", json={"resolution": 0.5}).json()
    assert p["same_as_now"] and p["ari_vs_clusters"] == 1.0 and p["pct_cells_keep_type"] == 100.0


def test_recluster_preview_and_qc_preview(run):
    c, jid = run.c, run.jid
    lo = c.post(f"/api/runs/{jid}/scrna-board/recluster", json={"resolution": 0.2}).json()
    hi = c.post(f"/api/runs/{jid}/scrna-board/recluster", json={"resolution": 2.0}).json()
    assert lo["n_clusters"] < hi["n_clusters"] and hi["n_clusters"] > hi["n_clusters_now"]
    for r in hi["clusters"]:
        assert r["proposed"] and r["made_of"][0]["label"] == r["proposed"]
    nb = c.post(f"/api/runs/{jid}/scrna-board/recluster", json={"resolution": 0.5, "n_neighbors": 30}).json()
    assert "neighbours" in nb["how"]
    pc = c.post(f"/api/runs/{jid}/scrna-board/recluster", json={"resolution": 0.5, "n_pcs": 10}).json()
    assert "scrna.process" in pc["how"]
    assert c.post(f"/api/runs/{jid}/scrna-board/recluster", json={"resolution": 50}).status_code == 409
    q = c.post(f"/api/runs/{jid}/scrna-board/qc", json={"thresholds": {"min_genes": 50, "max_pct_mito": 30}}).json()
    assert q["removed"] == 0 and q["added"] == 0 and all(s["now"] == s["after"] for s in q["samples"])
    q2 = c.post(f"/api/runs/{jid}/scrna-board/qc", json={"thresholds": {"min_genes": 400, "max_pct_mito": 30}}).json()
    assert q2["removed"] > 0 and q2["kept"] < q["kept"] and sum(t["removed"] for t in q2["types"]) == q2["removed"]


# ------------------------------------------------------------------ Apply: new versions without the model
def test_new_resolution_with_labels_is_the_preview(run):
    p = run.c.post(f"/api/runs/{run.jid}/scrna-board/recluster", json={"resolution": 1.5}).json()
    labels = {r["id"]: r["proposed"] for r in p["clusters"]}
    before = run.c.post(f"/api/runs/{run.jid}/adjust/preview",
                        json={"responses": [{"kind": "scrna", "process": {"resolution": 1.5}, "labels": labels}]}).json()
    assert not before["errors"] and before["rows"]
    st, nd, changes = _new_version(run, {"process": {"resolution": 1.5}, "labels": labels})
    assert st["status"] == "finished", st
    assert {c["kind"] for c in changes} == {"scrna_process", "scrna_labels"}
    assert _stored(nd, "scrna/clusters/n_clusters") == p["n_clusters"]
    for r in p["clusters"]:
        assert _stored(nd, f"scrna/clusters/{r['id']}/n_cells") == r["n_cells"], r["id"]
    rec = json.loads((nd / "recipe.json").read_text())["assays"]["scrna"]["ops"]
    proc = [o for o in rec if o["op"] == "process"][-1]
    ann = [o for o in rec if o["op"] == "annotate"][-1]
    assert proc["resolution"] == 1.5 and ann["mapping"] == labels and not ann.get("marker_sets")
    # the dry run showed the numbers the new version has
    for row in before["rows"]:
        if isinstance(row["after"], float):
            assert row["after"] == pytest.approx(_stored(nd, row["id"]), rel=1e-8), row["id"]
    assert "clustering resolution 1.5" in (nd / "report.md").read_text()


def test_renamed_cell_type_follows_into_de_and_report(run):
    b = run.c.get(f"/api/runs/{run.jid}/scrna-board").json()
    labels = {cl["id"]: ("classical monocyte" if cl["label"] == MONO else cl["label"]) for cl in b["clusters"]}
    st, nd, _ = _new_version(run, {"labels": labels})
    assert st["status"] == "finished", st
    assert _stored(nd, "scrna/de/treated_vs_control/classical_monocyte/n_sig") == \
        _stored(run.dir, "scrna/de/treated_vs_control/CD14_monocyte/n_sig")
    rep = (nd / "report.md").read_text()
    assert "CD14_monocyte" not in rep and "classical monocyte" in (nd / "cell_labels.csv").read_text()


def test_new_resolution_and_a_rename_together(run):
    # the walk-through's case: re-clustered and CD14 monocytes renamed in the same version
    p = run.c.post(f"/api/runs/{run.jid}/scrna-board/recluster", json={"resolution": 1.5}).json()
    labels = {r["id"]: ("classical monocyte" if r["proposed"] == MONO else r["proposed"]) for r in p["clusters"]}
    assert "classical monocyte" in labels.values()
    st, nd, _ = _new_version(run, {"process": {"resolution": 1.5}, "labels": labels})
    assert st["status"] == "finished", st
    assert _stored(nd, "scrna/de/treated_vs_control/classical_monocyte/n_sig") is not None
    assert "CD14_monocyte" not in (nd / "report.md").read_text()


def test_new_qc_thresholds_carry_the_cell_types_over(run):
    q = run.c.post(f"/api/runs/{run.jid}/scrna-board/qc", json={"thresholds": {"min_genes": 400, "max_pct_mito": 30}}).json()
    st, nd, changes = _new_version(run, {"filter": {"min_genes": 400, "max_pct_mito": 30}})
    assert st["status"] == "finished", st
    assert any(c.get("transfer") for c in changes)
    for s in q["samples"]:
        assert _stored(nd, f"scrna/qc/{s['sample']}/n_cells_after_filter") == s["after"]
    old = sb.session(run.dir)
    new = sb.session(nd)
    common = new.a.obs_names.intersection(old.a.obs_names)
    agree = np.mean(new.a.obs.loc[common, "ba_cell_type"].astype(str).values ==
                    old.a.obs.loc[common, "ba_cell_type"].astype(str).values)
    assert agree > 0.95


def test_not_a_scrna_run(tmp_path):
    (tmp_path / "recipe.json").write_text(json.dumps({"flow": {"ops": []}}))
    with pytest.raises(sb.BoardError):
        sb.Board(tmp_path)
