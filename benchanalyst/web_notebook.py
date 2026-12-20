"""Routes of the notebook (desktop/ui/notebook.js): an analysis's steps as Python cells the scientist edits and runs in
a kernel (kernel.py), saved as <run>/notebooks/analysis.ipynb (nbformat 4, opens in Jupyter). A single-cell analysis
starts from its recorded operations (recipe.json's assays.scrna.ops, one ScrnaSession call per cell, which replay the
analysis exactly), then the processed cells as `adata` and plots to start from. Registered from web.py's create_app.

    GET  /api/runs/{jid}/notebook                the cells (saved, or prefilled from the analysis) and the kernel
    PUT  /api/runs/{jid}/notebook                {cells}: save
    POST /api/runs/{jid}/notebook/run            {id, code}: run one cell -> stdout, stderr, result, figures, error
    POST /api/runs/{jid}/notebook/interrupt      stop the running cell
    POST /api/runs/{jid}/notebook/restart        a fresh kernel (every variable gone)
    GET  /api/runs/{jid}/notebook.ipynb          the notebook file
    POST /api/runs/{jid}/notebook/labels         {column, variable}: the labels of adata.obs[column] per cluster of the
                                                 analysis (each cluster's majority) -> {mapping, agreement}
    POST /api/manual/{jid}/scrna-labels          {mapping}: an analysis built by hand takes them (its annotate step)
A finished AI analysis takes the mapping through POST /api/runs/{jid}/regate ({"kind": "scrna_labels", ...}).
"""

import json
import re
import time
import uuid
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import kernel as K

NB_DIR, NB_FILE, WORK = "notebooks", "analysis.ipynb", "work"


class CellsBody(BaseModel):
    cells: list[dict] = []


class RunBody(BaseModel):
    id: str | None = None
    code: str = ""


class LabelsBody(BaseModel):
    column: str
    variable: str = "adata"


class MappingBody(BaseModel):
    mapping: dict


def _cell(kind, source, **extra):
    return {"id": uuid.uuid4().hex[:10], "type": kind, "source": source, **extra}


def _call(name, kw, first=""):
    args = ([first] if first else []) + [f"{k}={v!r}" for k, v in kw.items()]
    one = f"s.{name}({', '.join(args)})"
    if len(one) <= 100:
        return one
    return f"s.{name}(\n" + "".join(f"    {a},\n" for a in args) + ")"


OP_WORDS = {"load": "Read the counts", "qc_summary": "QC metrics", "filter": "Filter cells and genes",
            "process": "Normalize, variable genes, PCA, neighbours, Leiden clusters, UMAP",
            "markers": "Marker genes per cluster", "subcluster": "Subcluster", "annotate": "Name the clusters",
            "pseudobulk_de": "Differential expression (pseudobulk)", "composition": "Composition between groups"}


def prefill(run_dir, title=None):
    """Cells that redo a single-cell analysis step by step, then start the scientist off with its cells as adata."""
    run = Path(run_dir)
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}
    rec = json.loads((run / "recipe.json").read_text()) if (run / "recipe.json").exists() else {}
    ops = ((rec.get("assays") or {}).get("scrna") or {}).get("ops") or []
    data = meta.get("data_dir") or ""
    cells = [_cell("markdown", f"# {title or meta.get('title') or run.name}: the analysis as code\n\n"
                               "Each cell below is one step of this analysis, with the values it used: run them in order "
                               "(Shift-Enter) and you have its cells in `adata`. Change any value and run again, or write "
                               "your own scanpy code below. Nothing here changes the analysis until you press **Use "
                               "labels** (or copy what you need into a custom step).")]
    cells.append(_cell("code", "from pathlib import Path\nimport numpy as np\nimport pandas as pd\nimport matplotlib.pyplot as plt\n"
                               "import scanpy as sc\nfrom benchanalyst.artifacts import ArtifactStore\n"
                               "from benchanalyst.assays.scrna import ScrnaSession\n\n"
                               f"DATA = Path({data!r})          # the analysis's data folder\n"
                               "s = ScrnaSession(ArtifactStore(Path('outputs')))   # what the steps store goes to ./outputs"))
    if not ops:
        cells.append(_cell("markdown", "This analysis has no recorded single-cell steps; the session above is empty. "
                                       "Load data with `s.load(files=[...], resolve=lambda n: DATA / n)` or read your own."))
        return cells
    processed = False
    for op in ops:
        name = op.get("op")
        kw = {k: v for k, v in op.items() if k != "op"}
        words = OP_WORDS.get(name, name.replace("_", " ").capitalize())
        if name == "load":
            src = _call("load", kw, first="resolve=lambda n: DATA / n")
        else:
            src = _call(name, kw)
        cells.append(_cell("code", f"# {words}\n{src}"))
        if name == "process" and not processed:
            processed = True
            cells.append(_cell("code", "# The processed cells: log-normalized X, raw counts in layers['counts'], clusters in "
                                       "obs['leiden']\nadata = s.proc\nadata"))
    if processed:
        cells.append(_cell("code", "# The clusters (and the cell types, once named) on the UMAP\n"
                                   "if 'X_umap' not in adata.obsm:\n    sc.tl.umap(adata)\n"
                                   "sc.pl.umap(adata, color=[c for c in ('ba_cell_type', 'leiden') if c in adata.obs], "
                                   "ncols=2, wspace=0.55, show=False)"))
        cells.append(_cell("code", "# Genes you want to see per cluster: change the list\n"
                                   "genes = ['CD3E', 'MS4A1', 'LYZ', 'NKG7', 'PPBP']\n"
                                   "sc.pl.dotplot(adata, [g for g in genes if g in adata.var_names], groupby='leiden', "
                                   "show=False)"))
        cells.append(_cell("markdown", "## Your own labels\n\nPut a label on each cell in a column of `adata.obs`, e.g.\n\n"
                                       "```python\nadata.obs['my_labels'] = adata.obs['leiden'].map({'0': 'T cell', "
                                       "'1': 'B cell'})\n```\n\nthen **Use labels**: each cluster of the analysis "
                                       "takes the label most of its cells have, as a new version."))
        cells.append(_cell("code", "adata.obs['my_labels'] = adata.obs['ba_cell_type'] if 'ba_cell_type' in adata.obs "
                                   "else adata.obs['leiden']\nadata.obs['my_labels'].value_counts()"))
    return cells


# ------------------------------------------------------------------ nbformat 4, both ways
def _lines(s):
    s = str(s or "")
    return [ln for ln in s.splitlines(keepends=True)] or [""]


def to_ipynb(cells, title=""):
    out = []
    for c in cells:
        src = c.get("source") or ""
        meta = {"ba_id": c.get("id")}
        if c.get("type") == "markdown":
            out.append({"cell_type": "markdown", "metadata": meta, "source": _lines(src)})
            continue
        outs = []
        for o in c.get("outputs") or []:
            if o.get("stdout"):
                outs.append({"output_type": "stream", "name": "stdout", "text": _lines(o["stdout"])})
            if o.get("stderr"):
                outs.append({"output_type": "stream", "name": "stderr", "text": _lines(o["stderr"])})
            r = o.get("result")
            if r:
                text = r.get("text") if r.get("kind") == "text" else "\n".join(
                    ["\t".join([""] + r.get("columns", []))] + ["\t".join([i] + row) for i, row in
                                                                 zip(r.get("index", []), r.get("rows", []))])
                outs.append({"output_type": "execute_result", "execution_count": o.get("count"), "metadata": {},
                             "data": {"text/plain": _lines(text)}})
            for f in o.get("figures") or []:
                outs.append({"output_type": "display_data", "metadata": {}, "data": {"image/png": f}})
            if o.get("error"):
                outs.append({"output_type": "error", "ename": "Error", "evalue": o["error"].strip().splitlines()[-1][:200],
                             "traceback": o["error"].splitlines()})
        meta["ba_outputs"] = c.get("outputs") or []
        out.append({"cell_type": "code", "metadata": meta, "source": _lines(src), "outputs": outs,
                    "execution_count": (c.get("outputs") or [{}])[-1].get("count") if c.get("outputs") else None})
    return {"cells": out, "nbformat": 4, "nbformat_minor": 5,
            "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"},
                         "language_info": {"name": "python"}, "bioanalyst": {"title": title}}}


def from_ipynb(nb):
    cells = []
    for c in nb.get("cells") or []:
        src = c.get("source") or ""
        src = "".join(src) if isinstance(src, list) else str(src)
        meta = c.get("metadata") or {}
        cells.append({"id": meta.get("ba_id") or uuid.uuid4().hex[:10], "type": "markdown" if c.get("cell_type") ==
                      "markdown" else "code", "source": src, "outputs": meta.get("ba_outputs") or []})
    return cells


def label_mapping_code(variable, column):
    """Kernel code: each cluster's majority label in adata.obs[column], and how many cells agree."""
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", variable):
        raise HTTPException(400, "the variable must be a Python name, like adata")
    return (f"import json as _j\n_a = {variable}\n_c = {column!r}\n"
            "if _c not in _a.obs: raise KeyError(f'no column {_c!r} in adata.obs; it has ' + ', '.join(map(str, _a.obs.columns)))\n"
            "if 'leiden' not in _a.obs: raise KeyError('adata has no leiden clusters (run the process step)')\n"
            "_t = _a.obs[['leiden', _c]].astype(str).value_counts().rename('n').reset_index()\n"
            "_top = _t.sort_values('n', ascending=False).drop_duplicates('leiden')\n"
            "_map = dict(zip(_top['leiden'], _top[_c]))\n"
            "_agree = int(_top['n'].sum()) / max(1, int(_a.n_obs))\n"
            "_sizes = {str(k): int(v) for k, v in _a.obs['leiden'].astype(str).value_counts().items()}\n"
            "print(_j.dumps({'mapping': _map, 'agreement': _agree, 'n_clusters': len(_map), 'sizes': _sizes}))")


def run_cluster_sizes(run_dir):
    """{cluster: cells} of the analysis as stored (scrna/clusters/<k>/n_cells)."""
    from .artifacts import ArtifactStore
    run = Path(run_dir)
    if not (run / "artifacts.json").exists():
        return {}
    out = {}
    for aid, a in ArtifactStore.load(run).items.items():
        m = re.match(r"^scrna/clusters/([^/]+)/n_cells$", aid)
        if m and a.value is not None:
            out[m.group(1)] = int(a.value)
    return out


def register(app, *, job_or_404):
    def paths(jid):
        j = job_or_404(jid)
        run = Path(j.out_dir)
        return j, run, run / NB_DIR / NB_FILE, run / NB_DIR / WORK

    @app.on_event("shutdown")
    def _stop_kernels():
        K.stop_all()

    @app.get("/api/runs/{jid}/notebook")
    def notebook_get(jid: str):
        j, run, nb, work = paths(jid)
        cells = from_ipynb(json.loads(nb.read_text())) if nb.exists() else prefill(run, getattr(j, "title", None))
        k = K._KERNELS.get(str(run))
        rec = json.loads((run / "recipe.json").read_text()) if (run / "recipe.json").exists() else {}
        return {"cells": cells, "saved": nb.exists(), "title": j.title if hasattr(j, "title") else run.name,
                "scrna": bool(((rec.get("assays") or {}).get("scrna") or {}).get("ops")),
                "kernel": {"alive": bool(k and k.alive()), "count": k.count if k else 0}}

    @app.put("/api/runs/{jid}/notebook")
    def notebook_put(jid: str, body: CellsBody):
        j, run, nb, work = paths(jid)
        nb.parent.mkdir(parents=True, exist_ok=True)
        nb.write_text(json.dumps(to_ipynb(body.cells, title=getattr(j, "title", "")), indent=1))
        return {"ok": True, "saved": time.time()}

    @app.post("/api/runs/{jid}/notebook/run")
    def notebook_run(jid: str, body: RunBody):
        j, run, nb, work = paths(jid)
        try:
            return K.kernel_for(str(run), work).run(body.code, body.id)
        except K.KernelError as e:
            raise HTTPException(409, str(e)) from None

    @app.post("/api/runs/{jid}/notebook/interrupt")
    def notebook_interrupt(jid: str):
        j, run, nb, work = paths(jid)
        k = K._KERNELS.get(str(run))
        return {"ok": bool(k and k.interrupt())}

    @app.post("/api/runs/{jid}/notebook/restart")
    def notebook_restart(jid: str):
        j, run, nb, work = paths(jid)
        K.restart(str(run), work)
        return {"ok": True}

    @app.get("/api/runs/{jid}/notebook.ipynb")
    def notebook_file(jid: str):
        j, run, nb, work = paths(jid)
        if not nb.exists():
            raise HTTPException(404, "save the notebook first")
        return FileResponse(nb, media_type="application/x-ipynb+json", filename=f"{run.name}-analysis.ipynb")

    @app.post("/api/runs/{jid}/notebook/labels")
    def notebook_labels(jid: str, body: LabelsBody):
        j, run, nb, work = paths(jid)
        k = K._KERNELS.get(str(run))
        if not (k and k.alive()):
            raise HTTPException(409, "run the notebook first: the labels are read from the kernel's adata")
        got = k.run(label_mapping_code(body.variable, body.column))
        if not got.get("ok"):
            raise HTTPException(400, (got.get("error") or "").strip().splitlines()[-1] if got.get("error") else "failed")
        res = json.loads(got["stdout"].strip().splitlines()[-1])
        stored = run_cluster_sizes(run)
        if stored and res.pop("sizes", None) != stored:
            raise HTTPException(409, "the notebook's clusters are not the analysis's (it was clustered again with other "
                                     "values): each label goes on one of the analysis's clusters, so rerun the cells "
                                     "with the analysis's values, or recluster the analysis itself (the scRNA board)")
        return res

    @app.post("/api/manual/{jid}/scrna-labels")
    def manual_scrna_labels(jid: str, body: MappingBody):
        from . import manual
        j = job_or_404(jid)
        try:
            s = manual.get(j.out_dir)
        except manual.ManualError as e:
            raise HTTPException(409, str(e)) from None
        st = next((x for x in reversed(s.steps) if x["tool"] == "scrna_annotate"), None)
        if st is None:
            raise HTTPException(409, "this analysis has no step that names the clusters yet")
        args = {**st["args"], "mapping": {**(st["args"].get("mapping") or {}),
                                          **{str(k): str(v) for k, v in body.mapping.items()}}}
        try:
            s.edit(st["id"], args=args)
        except manual.ManualError as e:
            raise HTTPException(400, str(e)) from None
        j.set(status="open")
        return {"ok": True}
