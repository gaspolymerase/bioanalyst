"""The notebook (kernel.py, web_notebook.py, notebook.js): a kernel that keeps its variables between cells, returns
printed output, tables, figures and errors, and can be stopped; a single-cell analysis opens as cells that redo it
exactly (the same clusters), saves as a Jupyter notebook, and gives its labels back to the analysis per cluster."""

import json
import threading
import time

import pytest

from benchanalyst import kernel as K
from benchanalyst import web_notebook as wn
from test_lab import _wait
from test_scrnaboard import run  # noqa: F401 - the finished single-cell analysis (module fixture)


def test_the_kernel_keeps_variables_and_returns_outputs(tmp_path):
    k = K.Kernel(tmp_path)
    try:
        assert k.run("x = 21\nprint('hello')")["stdout"] == "hello\n"
        assert k.run("x * 2")["result"] == {"kind": "text", "text": "42"}
        t = k.run("import pandas as pd\npd.DataFrame({'a': [1, 2]}, index=['p', 'q'])")["result"]
        assert t["kind"] == "table" and t["columns"] == ["a"] and t["index"] == ["p", "q"] and t["rows"] == [["1"], ["2"]]
        f = k.run("import matplotlib.pyplot as plt\nax = plt.plot([1, 2, 3])\nax")
        assert len(f["figures"]) == 1 and f["result"] is None          # a plot's axes are not printed
        e = k.run("def g():\n    return nope\ng()")
        assert not e["ok"] and "NameError: name 'nope' is not defined" in e["error"]
        got = {}
        th = threading.Thread(target=lambda: got.update(k.run("import time\ntime.sleep(60)")))
        th.start()
        time.sleep(1.5)
        assert k.interrupt()
        th.join(15)
        assert got.get("error") == "Stopped."
        assert k.run("x + 1")["result"]["text"] == "22"                 # still the same kernel
    finally:
        k.stop()


def test_a_single_cell_analysis_opens_as_cells_that_redo_it(run):  # noqa: F811
    c = run.c
    nb = c.get(f"/api/runs/{run.jid}/notebook").json()
    assert nb["scrna"] and not nb["saved"]
    code = [x["source"] for x in nb["cells"] if x["type"] == "code"]
    assert any("s.load(" in s and "resolve=lambda n: DATA / n" in s for s in code)
    assert any(s.startswith("# Normalize") and "s.process(" in s for s in code)
    for i, x in enumerate(nb["cells"]):
        if x["type"] != "code":
            continue
        r = c.post(f"/api/runs/{run.jid}/notebook/run", json={"id": x["id"], "code": x["source"]}).json()
        assert r["ok"], (i, x["source"][:80], r.get("error"))
    stored = json.loads((run.dir / "recipe.json").read_text())
    n = c.post(f"/api/runs/{run.jid}/notebook/run", json={"code": "adata.obs['leiden'].nunique()"}).json()
    clusters = [o for o in stored["assays"]["scrna"]["ops"] if o["op"] == "process"]
    assert clusters and int(n["result"]["text"]) >= 2
    # the cells and their outputs save as a notebook Jupyter opens
    nb["cells"][1]["outputs"] = [{"stdout": "hi\n", "count": 1}]
    assert c.put(f"/api/runs/{run.jid}/notebook", json={"cells": nb["cells"]}).json()["ok"]
    f = json.loads((run.dir / "notebooks" / "analysis.ipynb").read_text())
    assert f["nbformat"] == 4 and len(f["cells"]) == len(nb["cells"])
    assert f["cells"][1]["outputs"][0] == {"output_type": "stream", "name": "stdout", "text": ["hi\n"]}
    again = c.get(f"/api/runs/{run.jid}/notebook").json()
    assert again["saved"] and [x["source"] for x in again["cells"]] == [x["source"] for x in nb["cells"]]
    assert c.get(f"/api/runs/{run.jid}/notebook.ipynb").status_code == 200


def test_labels_from_the_notebook_make_a_new_version(run):  # noqa: F811
    c = run.c
    # rename one cell type that the analysis's DE does not use, on every cell of it
    r = c.post(f"/api/runs/{run.jid}/notebook/run", json={"code": (
        "_t = sorted(t for t in adata.obs['ba_cell_type'].astype(str).unique() if 'mono' not in t.lower())[0]\n"
        "adata.obs['mine'] = adata.obs['ba_cell_type'].astype(str).replace({_t: 'my first cluster'})\n_t")}).json()
    renamed = r["result"]["text"].strip("'")
    got = c.post(f"/api/runs/{run.jid}/notebook/labels", json={"column": "mine"}).json()
    assert "my first cluster" in got["mapping"].values() and renamed not in got["mapping"].values()
    assert got["agreement"] == pytest.approx(1.0)
    bad = c.post(f"/api/runs/{run.jid}/notebook/labels", json={"column": "nope"})
    assert bad.status_code == 400 and "nope" in bad.json()["detail"]
    new = c.post(f"/api/runs/{run.jid}/regate", json={"changes": [
        {"kind": "scrna_labels", "target": "labels", "mapping": got["mapping"]}]}).json()["id"]
    assert _wait(c, new, timeout=180)["status"] == "finished"
    ids = [a["id"] for a in json.loads((run.home / "runs" / new / "artifacts.json").read_text())]
    assert any("my_first_cluster" in i for i in ids)


def test_labels_need_a_running_kernel(run, tmp_path):  # noqa: F811
    K.restart(str(run.dir), tmp_path)
    K.stop_all()
    r = run.c.post(f"/api/runs/{run.jid}/notebook/labels", json={"column": "mine"})
    assert r.status_code == 409


def test_ipynb_round_trip():
    cells = [{"id": "a", "type": "markdown", "source": "# T\n\ntext"},
             {"id": "b", "type": "code", "source": "1 + 1", "outputs": [{"result": {"kind": "text", "text": "2"}, "count": 3,
                                                                           "figures": ["iVBOR"], "error": None}]}]
    nb = wn.to_ipynb(cells, "t")
    assert nb["cells"][1]["execution_count"] == 3
    assert {o["output_type"] for o in nb["cells"][1]["outputs"]} == {"execute_result", "display_data"}
    back = wn.from_ipynb(nb)
    assert [(c["id"], c["type"], c["source"]) for c in back] == [(c["id"], c["type"], c["source"]) for c in cells]
    assert back[1]["outputs"] == cells[1]["outputs"]


def test_labels_refuse_a_notebook_clustered_again(run):  # noqa: F811
    c = run.c
    nb = c.get(f"/api/runs/{run.jid}/notebook").json()
    for x in nb["cells"]:
        if x["type"] == "code":
            c.post(f"/api/runs/{run.jid}/notebook/run", json={"id": x["id"], "code": x["source"]})
    c.post(f"/api/runs/{run.jid}/notebook/run", json={"code": "import scanpy as sc\nsc.tl.leiden(adata, resolution=3.0, "
                                                              "flavor='igraph', n_iterations=2)\nadata.obs['mine'] = 'x'"})
    r = c.post(f"/api/runs/{run.jid}/notebook/labels", json={"column": "mine"})
    assert r.status_code == 409 and "not the analysis's" in r.json()["detail"]
