"""The scRNA-seq working board: a finished scRNA analysis as data the app draws, live previews of a different
clustering or QC, gene views, and the change hook that turns the scientist's choices into a new version.

How it works (and why). The board rebuilds the analysis's final session from its recipe (the recorded scrna ops, on
the same files, as reproduce.py does; the tests are left out because their numbers are already stored) and keeps it
in memory. The app gets a fixed random subsample of the cells once (UMAP position, cluster, cell type, sample and QC
metrics) and draws every view on a canvas from it, so colouring by cell type, cluster, sample, a sample field, a QC
metric or a gene redraws at once. Gene values and dot-plot statistics (mean log-normalized expression, % of cells
expressing, over all cells) come from the server.

The previews compute what the new version would compute, with the same code:
- resolution: Leiden on the analysis's own kNN graph with the recorded seed (scrna.process clusters this graph);
- neighbours: the kNN graph again on the same PCA coordinates, then Leiden;
- PCs or highly variable genes: scrna.process itself, run on the filtered cells in a scratch session.
Each new cluster gets a proposed label (the cell type most of its cells have now) and the built-in reference's
suggestion; the scientist edits the labels before Apply. The UMAP stays the analysis's layout (a view, not a
result). QC thresholds are previewed as cells kept per sample and per current cell type.

Apply makes a new version without the model (revise.regate, through POST /api/runs/{jid}/adjust with a response of
kind "scrna"): the agent's recorded calls are run again with the changed arguments of its last scrna_filter,
scrna_process and scrna_annotate calls (scrna_change_hook). After a new clustering the agent's subclusterings are
left out (their clusters no longer exist) and the labels are the scientist's, or, when QC changed and the new clusters
are not known in advance, each new cluster takes the cell type most of its cells had in the source analysis.

    board(run_dir) -> clusters, cell types, samples, sample fields, parameters, QC histograms, suggested genes
    cells(run_dir) -> the shown cells: UMAP, cluster, cell type, sample, QC metrics
    genes(run_dir, names) -> expression on the shown cells and dot-plot statistics by cell type, cluster, sample
    search(run_dir, q) -> gene names that match
    recluster(run_dir, resolution, n_neighbors, n_pcs, n_hvg) -> the clusters a new clustering would give
    qc_preview(run_dir, thresholds) -> cells kept per sample and per cell type with these thresholds
    changes_from_response(response) -> change dicts for revise.regate (kinds scrna_filter, scrna_process, scrna_labels)
    register(app, job_or_404=...) -> the /api/runs/{jid}/scrna-board routes
"""

import copy
import json
import math
import shutil
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import sparse

from . import environment as env_mod
from .artifacts import ArtifactStore, clean_id_part
from .assays import scrna as S

CELLS_MAX = 20000            # cells sent to the app (a fixed random subsample when the analysis has more)
CACHE_MAX = 2                # rebuilt sessions kept in memory (they hold the whole AnnData)
PREVIEW_CACHE_MAX = 24
GENES_MAX = 12               # genes asked for at once
SEARCH_MAX = 15
HIST_BINS = 60
REPLAY_SKIP_OPS = {"pseudobulk_de", "composition"}     # the board needs the labels; the tests' numbers are stored
FILTER_KEYS = ("min_genes", "max_genes", "min_counts", "max_counts", "max_pct_mito", "remove_doublets")
PROCESS_KEYS = ("resolution", "n_neighbors", "n_pcs", "n_hvg")
QC_METRICS = (("n_genes", "Genes per cell", "log"), ("total_counts", "Counts per cell", "log"),
              ("pct_mito", "Mitochondrial %", "linear"))
KINDS = ("scrna_filter", "scrna_process", "scrna_labels")
MIXED_SHARE = 0.6            # a new cluster whose cells' current types agree less than this is shown as mixed


class BoardError(ValueError):
    """The board cannot be built or answer for this run; the message says why."""


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def _sig(v, d=4):
    v = float(v)
    return float(f"{v:.{d}g}") if math.isfinite(v) else None


def _natural(s):
    return S._natural(s)


def _dense(X):
    return X.toarray() if sparse.issparse(X) else np.asarray(X)


def _quick_markers(a, labels, n=6, min_pct=25.0):
    """Each group's top genes by mean log-expression in the group minus outside it, among genes expressed in at least
    min_pct % of the group's cells (fast; for the board's tables, not stored)."""
    labels = np.asarray(labels).astype(str)
    groups = sorted(set(labels), key=_natural)
    X = a.X if sparse.issparse(a.X) else sparse.csr_matrix(np.asarray(a.X))
    X = X.tocsr()
    names = np.asarray(a.var_names).astype(str)
    bad = pd.Series(names).str.match(S.UNINFORMATIVE_GENES).values
    pos = {g: k for k, g in enumerate(groups)}
    rows = np.fromiter((pos[x] for x in labels), dtype=np.int64, count=len(labels))
    ind = sparse.csr_matrix((np.ones(len(labels)), (rows, np.arange(len(labels)))), shape=(len(groups), len(labels)))
    n_g = np.asarray(ind.sum(1)).ravel()
    sums = np.asarray((ind @ X).todense())
    det = np.asarray((ind @ (X > 0).astype(np.float32)).todense())
    total, total_det = sums.sum(0), det.sum(0)
    out = {}
    for k, g in enumerate(groups):
        rest = max(len(labels) - n_g[k], 1)
        mean_in = sums[k] / max(n_g[k], 1)
        mean_out = (total - sums[k]) / rest
        pct_in = 100 * det[k] / max(n_g[k], 1)
        score = np.where((pct_in >= min_pct) & ~bad, mean_in - mean_out, -np.inf)
        top = np.argsort(-score)[:n]
        out[g] = [str(names[j]) for j in top if np.isfinite(score[j]) and score[j] > 0]
    return out


def local_method():
    """The clustering scrna.process uses on this computer (its _cluster: Leiden with igraph, else Louvain)."""
    try:
        import igraph  # noqa: F401
        return "leiden (igraph)"
    except ImportError:
        return "louvain (networkx; igraph/leidenalg not installed)"


# ------------------------------------------------------------------ the rebuilt session
class Board:
    """A finished run's scRNA session rebuilt from its recipe on its files, with the run's stored numbers beside it."""

    def __init__(self, run_dir):
        self.dir = Path(run_dir)
        self.meta = _read(self.dir / "meta.json", {}) or {}
        self.job = _read(self.dir / "job.json", {}) or {}
        self.recipe = _read(self.dir / "recipe.json", {}) or {}
        rec = (self.recipe.get("assays") or {}).get("scrna") or self.recipe.get("scrna") or {}
        self.ops = rec.get("ops") or []
        if not any(o.get("op") == "process" for o in self.ops):
            raise BoardError("this analysis has no clustering (no scrna_process step)")
        data = self.meta.get("data_dir") or self.job.get("data_dir")
        if not data or not Path(data).is_dir():
            raise BoardError(f"the data folder is not reachable: {data}")
        self.data_dir = Path(data)
        self.store = ArtifactStore.load(self.dir) if (self.dir / "artifacts.json").exists() else None
        # the clusters are rebuilt here: with another clustering library they would be other clusters
        ran = ((self.store.get("scrna/process/n_pcs") if self.store else None) or object())
        ran = (getattr(ran, "provenance", None) or {}).get("method")
        here = local_method()
        if ran and here and ran.split(" ")[0] != here.split(" ")[0]:
            raise BoardError(f"this analysis clustered with {ran}; this computer has {here}, so rebuilding it here "
                             "would give other clusters. Install the Leiden extra ("
                             + env_mod.sync_command(extras=["leiden"], inexact=True) + ") or "
                             "open the analysis where it ran.")
        t0 = time.time()
        tmp = Path(tempfile.mkdtemp(prefix="ba-scrna-board-"))
        try:
            self.s = S.replay({"ops": [o for o in self.ops if o.get("op") not in REPLAY_SKIP_OPS]}, self.data_dir,
                              ArtifactStore(tmp))
        except S.ScrnaError as e:
            raise BoardError(f"rebuilding the analysis on its files failed: {e}") from None
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        a = self.s.proc
        if a is None:
            raise BoardError("the recipe does not end with clustered cells")
        if self.store is not None:
            got = a.obs[S.CLUSTER].astype(str).value_counts()
            bad = [c for c, n in got.items() if (self.store.get(f"scrna/clusters/{c}/n_cells") is None
                                                 or int(self.store.get(f"scrna/clusters/{c}/n_cells").value) != int(n))]
            if bad:
                raise BoardError(f"rebuilt here, clusters {', '.join(sorted(bad, key=_natural)[:6])} differ from the stored "
                                 f"ones (the clustering library or its version differs from where the analysis ran: {ran or 'unknown'}; "
                                 f"here {here})")
        if "X_umap" not in a.obsm:
            sc = S._sc()
            with S._quiet():
                sc.tl.umap(a, random_state=0)
        self.a = a
        self.build_s = round(time.time() - t0, 1)
        self.excluded = dict(self.recipe.get("excluded") or {})
        self.process_op = [o for o in self.ops if o.get("op") == "process"][-1]
        self.filter_op = ([o for o in self.ops if o.get("op") == "filter"] or [None])[-1]
        n = a.n_obs
        rng = np.random.default_rng(0)
        self.idx = np.sort(rng.choice(n, CELLS_MAX, replace=False)) if n > CELLS_MAX else np.arange(n)
        self.order = rng.permutation(len(self.idx))                  # drawing order, so no group sits on top
        self.clusters = a.obs[S.CLUSTER].astype(str).values
        self.types = a.obs[S.CELL_TYPE].astype(str).values if S.CELL_TYPE in a.obs else None
        self.upper = {}
        for g in map(str, a.var_names):
            self.upper.setdefault(g.upper(), g)
        self.lock = threading.Lock()
        self.graphs = {}                                              # n_neighbors -> (connectivities, distances)
        self.procs = {}                                               # (n_pcs, n_hvg, n_neighbors) -> AnnData

    # -- what the analysis has now --------------------------------------------
    def cluster_order(self):
        return sorted(set(self.clusters), key=_natural)

    def type_order(self):
        if self.types is None:
            return []
        vc = pd.Series(self.types).value_counts()
        return list(vc.index.astype(str))

    def mapping(self):
        """Each current cluster's cell type (the type most of its cells have) and that type's share."""
        if self.types is None:
            return {}
        df = pd.DataFrame({"c": self.clusters, "t": self.types})
        out = {}
        for c, sub in df.groupby("c", sort=False):
            vc = sub["t"].value_counts(normalize=True)
            out[str(c)] = (str(vc.index[0]), float(vc.iloc[0]))
        return out

    def sample_fields(self):
        """obs columns that are one value per sample (condition, donor, sex, ...): {field: {sample: value}}."""
        o = self.a.obs
        out = {}
        for col in o.columns:
            if col in (S.SAMPLE, S.CLUSTER, S.CELL_TYPE) or col.startswith("_"):
                continue
            ser = o[col]
            if not (isinstance(ser.dtype, pd.CategoricalDtype) or ser.dtype == object or ser.dtype == bool):
                continue
            if ser.nunique(dropna=True) < 2 or ser.nunique(dropna=True) > 24:
                continue
            per = ser.astype(str).groupby(o[S.SAMPLE].astype(str), observed=True).nunique()
            if (per <= 1).all():
                first = ser.astype(str).groupby(o[S.SAMPLE].astype(str), observed=True).first()
                out[str(col)] = {str(k): str(v) for k, v in first.items()}
        return out

    def gene(self, name):
        return self.upper.get(str(name).strip().upper())


_CACHE: "OrderedDict[tuple, Board]" = OrderedDict()
_PREVIEWS: "OrderedDict[tuple, dict]" = OrderedDict()
_LOCK = threading.Lock()
_BUILDING: dict = {}


def _stamp(run_dir):
    p = Path(run_dir) / "recipe.json"
    return p.stat().st_mtime if p.exists() else 0


def session(run_dir) -> Board:
    """The rebuilt board of a run, cached (one build at a time per run: concurrent requests wait for it)."""
    key = (str(Path(run_dir).resolve()), _stamp(run_dir))
    with _LOCK:
        b = _CACHE.get(key)
        if b is not None:
            _CACHE.move_to_end(key)
            return b
        lk = _BUILDING.setdefault(key, threading.Lock())
    with lk:
        with _LOCK:
            b = _CACHE.get(key)
        if b is not None:
            return b
        b = Board(run_dir)
        with _LOCK:
            _CACHE[key] = b
            while len(_CACHE) > CACHE_MAX:
                _CACHE.popitem(last=False)
            _BUILDING.pop(key, None)
    return b


# ------------------------------------------------------------------ the board payload
def _hist(vals, lo, hi, log):
    v = np.asarray(vals, float)
    v = v[np.isfinite(v)]
    if log:
        v = np.log10(np.maximum(v, 1))
    c, _ = np.histogram(np.clip(v, lo, hi), bins=HIST_BINS, range=(lo, hi))
    return c.astype(int).tolist()


def _qc(b):
    """Per QC metric: the histogram of every loaded cell (pooled and per sample), and the thresholds used."""
    lo_obs = b.s.loaded.obs
    th = {k: v for k, v in (b.filter_op or {}).items() if k in FILTER_KEYS}
    out = {"thresholds": th, "doublets": "predicted_doublet" in lo_obs,
           "dropped": list((b.filter_op or {}).get("drop_samples") or []), "metrics": []}
    samples = list(lo_obs[S.SAMPLE].astype(str).unique())
    for key, label, scale in QC_METRICS:
        if key not in lo_obs:
            continue
        v = lo_obs[key].astype(float).values
        if key == "pct_mito" and not np.nanmax(np.nan_to_num(v)) > 0:
            continue
        log = scale == "log"
        vv = np.log10(np.maximum(v, 1)) if log else v
        lo, hi = float(np.nanpercentile(vv, 0.1)), float(np.nanpercentile(vv, 99.9))
        if log:
            lo, hi = math.floor(lo * 10) / 10, math.ceil(hi * 10) / 10
        else:
            lo, hi = 0.0, max(1.0, math.ceil(hi))
        per = {}
        if len(samples) <= 12:
            sv = lo_obs[S.SAMPLE].astype(str).values
            per = {s: _hist(v[sv == s], lo, hi, log) for s in samples}
        out["metrics"].append({"key": key, "label": label, "scale": scale, "lo": lo, "hi": hi,
                               "pooled": _hist(v, lo, hi, log), "samples": per,
                               "min_key": {"n_genes": "min_genes", "total_counts": "min_counts"}.get(key),
                               "max_key": {"n_genes": "max_genes", "total_counts": "max_counts",
                                           "pct_mito": "max_pct_mito"}[key]})
    return out


def board(run_dir):
    b = session(run_dir)
    a, s = b.a, b.s
    n = a.n_obs
    mp = b.mapping()
    ann = s.annotation or {}
    rows = {str(r.get("cluster")): r for r in (ann.get("clusters") or [])} if ann.get("groupby") == S.CLUSTER else {}
    quick = None
    clusters = []
    for c in b.cluster_order():
        m = b.clusters == c
        r = rows.get(c, {})
        tops = r.get("top_markers")
        if not tops:
            if quick is None:
                quick = _quick_markers(a, b.clusters)
            tops = quick.get(c, [])
        lab, share = mp.get(c, (None, None))
        clusters.append({"id": c, "n_cells": int(m.sum()), "pct": round(100 * float(m.mean()), 2), "label": lab,
                         "label_share": round(100 * share, 1) if share is not None else None,
                         "suggested": r.get("suggested") or r.get("best_type"), "flags": r.get("flags") or [],
                         "top_markers": list(tops)[:8]})
    types = []
    if b.types is not None:
        for t in b.type_order():
            m = b.types == t
            types.append({"name": t, "n_cells": int(m.sum()), "pct": round(100 * float(m.mean()), 2),
                          "clusters": sorted({c for c, (lab, _) in mp.items() if lab == t}, key=_natural)})
    smp = a.obs[S.SAMPLE].astype(str)
    loaded = b.s.loaded.obs[S.SAMPLE].astype(str).value_counts()
    fields = b.sample_fields()
    samples = [{"name": x, "n_cells": int((smp == x).sum()), "n_loaded": int(loaded.get(x, 0)),
                "excluded": b.excluded.get(x), **{"fields": {f: v.get(x) for f, v in fields.items()}}}
               for x in sorted(set(loaded.index.astype(str)), key=_natural)]
    # a few genes worth looking at: each cell type's top markers
    suggest = []
    for t in types:
        for c in t["clusters"]:
            for g in next((x["top_markers"] for x in clusters if x["id"] == c), [])[:2]:
                if g not in suggest:
                    suggest.append(g)
            break
    po = b.process_op
    params = {k: po.get(k) for k in ("n_hvg", "n_pcs", "resolution", "n_neighbors", "batch_key", "seed")}
    params["seed"] = params.get("seed") or 0
    params["clustering"] = (s.process_info or {}).get("clustering")
    params["n_pcs_used"] = int(a.obsm["X_pca"].shape[1]) if "X_pca" in a.obsm else None
    return {
        "run": b.dir.name, "title": b.job.get("title"), "n_cells": int(n), "n_shown": int(len(b.idx)),
        "n_genes": int(a.n_vars), "build_s": b.build_s, "params": params,
        "annotated": b.types is not None, "annotation_source": ann.get("source"),
        "clusters": clusters, "cell_types": types, "samples": samples, "fields": sorted(fields),
        "group_field": next((f for f in ("condition", "group", "treatment", "genotype", "disease") if f in fields),
                            sorted(fields)[0] if fields else None),
        "qc": _qc(b), "suggested_genes": suggest[:12], "cells_max": CELLS_MAX,
        "subclustered": any(o.get("op") == "subcluster" for o in b.ops),
    }


def cells(run_dir):
    """The shown cells: UMAP position, cluster, cell type, sample (as indexes into the lists sent along) and the QC
    metrics, in drawing order."""
    b = session(run_dir)
    a = b.a
    idx = b.idx[b.order]
    um = np.asarray(a.obsm["X_umap"])[idx]
    cl = b.cluster_order()
    cpos = {c: i for i, c in enumerate(cl)}
    ty = b.type_order()
    tpos = {t: i for i, t in enumerate(ty)}
    smp = a.obs[S.SAMPLE].astype(str).values[idx]
    sl = sorted(set(smp), key=_natural)
    spos = {x: i for i, x in enumerate(sl)}
    qc = {}
    for key, _, _ in QC_METRICS:
        if key in a.obs:
            qc[key] = [_sig(v, 3) for v in a.obs[key].astype(float).values[idx]]
    return {"n_total": int(a.n_obs), "n_shown": int(len(idx)),
            "x": [_sig(v) for v in um[:, 0]], "y": [_sig(v) for v in um[:, 1]],
            "clusters": cl, "cluster": [cpos[c] for c in b.clusters[idx]],
            "types": ty, "type": [tpos[t] for t in b.types[idx]] if b.types is not None else [],
            "samples": sl, "sample": [spos[x] for x in smp], "qc": qc}


def search(run_dir, q, limit=SEARCH_MAX):
    b = session(run_dir)
    q = str(q or "").strip().upper()
    if not q:
        return {"genes": []}
    keys = list(b.upper)
    pre = sorted((k for k in keys if k.startswith(q)), key=lambda k: (len(k), k))
    con = sorted((k for k in keys if q in k and not k.startswith(q)), key=lambda k: (len(k), k))
    return {"genes": [b.upper[k] for k in (pre + con)[:limit]]}


def genes(run_dir, names):
    """Expression of the named genes (log-normalized, as clustered) on the shown cells, and per cell type, cluster and
    sample the mean expression and % of cells expressing (over all cells)."""
    b = session(run_dir)
    a = b.a
    want = [x for x in dict.fromkeys(str(n).strip() for n in names or []) if x][:GENES_MAX]
    found, missing = [], []
    for w in want:
        g = b.gene(w)
        if g is None:
            missing.append(w)
        elif g not in found:
            found.append(g)
    if not found:
        return {"genes": [], "missing": missing, "values": {}, "max": {}, "dot": {}}
    X = _dense(a[:, found].X).astype(np.float32)
    idx = b.idx[b.order]
    vals, vmax = {}, {}
    for j, g in enumerate(found):
        col = X[:, j]
        vals[g] = [round(float(v), 3) for v in col[idx]]
        nz = col[col > 0]
        vmax[g] = _sig(np.percentile(nz, 99) if len(nz) else 1.0, 3) or 1.0
    dot = {}
    by = {"cell_type": b.types, "cluster": b.clusters, "sample": a.obs[S.SAMPLE].astype(str).values}
    for key, lab in by.items():
        if lab is None:
            continue
        df = pd.DataFrame(X, columns=found)
        df["_g"] = lab
        mean = df.groupby("_g").mean()
        pct = (df[found] > 0).groupby(df["_g"]).mean() * 100
        order = b.type_order() if key == "cell_type" else sorted(mean.index.astype(str), key=_natural)
        dot[key] = {"groups": order,
                    "mean": {g: [_sig(mean.loc[grp, g], 3) for grp in order] for g in found},
                    "pct": {g: [_sig(pct.loc[grp, g], 3) for grp in order] for g in found}}
    return {"genes": found, "missing": missing, "values": vals, "max": vmax, "dot": dot}


# ------------------------------------------------------------------ previews
def _graph(b, n_neighbors, seed):
    """The kNN graph scrna.process would build with n_neighbors on the same PCA coordinates."""
    import anndata as ad
    if int(n_neighbors) == int(b.process_op.get("n_neighbors") or 15):
        return b.a
    key = int(n_neighbors)
    if key not in b.graphs:
        sc = S._sc()
        g = ad.AnnData(obs=pd.DataFrame(index=b.a.obs_names), obsm={"X_pca": np.asarray(b.a.obsm["X_pca"])})
        with S._quiet():
            sc.pp.neighbors(g, n_neighbors=key, use_rep="X_pca", random_state=seed)
        if len(b.graphs) >= 3:
            b.graphs.pop(next(iter(b.graphs)))
        b.graphs[key] = g
    return b.graphs[key]


def _reprocess(b, params):
    """scrna.process itself on the analysis's filtered cells, in a scratch session (PCs or genes changed)."""
    key = tuple(params.get(k) for k in ("n_hvg", "n_pcs", "n_neighbors", "resolution", "batch_key"))
    if key not in b.procs:
        tmp = Path(tempfile.mkdtemp(prefix="ba-scrna-preview-"))
        try:
            t = S.ScrnaSession(ArtifactStore(tmp))
            t.loaded, t.adata, t.counts_ok, t.tissue = b.s.loaded, b.s.adata, b.s.counts_ok, b.s.tissue
            t.process(**params)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if len(b.procs) >= 2:
            b.procs.pop(next(iter(b.procs)))
        b.procs[key] = (t.proc.obs[S.CLUSTER].astype(str).values, (t.process_info or {}).get("clustering"))
    return b.procs[key]


def recluster(run_dir, resolution=None, n_neighbors=None, n_pcs=None, n_hvg=None):
    """The clusters a new version with these clustering parameters would have, each with the cell types its cells
    have now (the proposed label), the reference's suggestion and its top genes."""
    b = session(run_dir)
    po = b.process_op
    seed = int(po.get("seed") or 0)
    p = {"n_hvg": int(n_hvg if n_hvg is not None else po.get("n_hvg") or 2000),
         "n_pcs": int(n_pcs if n_pcs is not None else po.get("n_pcs") or 30),
         "resolution": float(resolution if resolution is not None else po.get("resolution") or 1.0),
         "n_neighbors": int(n_neighbors if n_neighbors is not None else po.get("n_neighbors") or 15),
         "batch_key": po.get("batch_key"), "seed": seed}
    if not 0.01 <= p["resolution"] <= 10:
        raise BoardError("resolution must be between 0.01 and 10")
    if not 2 <= p["n_neighbors"] <= 200:
        raise BoardError("neighbours must be between 2 and 200")
    if not 2 <= p["n_pcs"] <= 200 or not 50 <= p["n_hvg"] <= 20000:
        raise BoardError("PCs must be 2-200 and highly variable genes 50-20000")
    key = (str(b.dir.resolve()), _stamp(b.dir), json.dumps(p, sort_keys=True))
    with _LOCK:
        if key in _PREVIEWS:
            _PREVIEWS.move_to_end(key)
            return copy.deepcopy(_PREVIEWS[key])
    t0 = time.time()
    with b.lock:
        same_pca = p["n_pcs"] == int(po.get("n_pcs") or 30) and p["n_hvg"] == int(po.get("n_hvg") or 2000)
        if same_pca:
            g = _graph(b, p["n_neighbors"], seed)
            with S._quiet():
                lab, method = S._cluster(g, p["resolution"], seed)
            how = "Leiden on the analysis's kNN graph" if g is b.a else f"kNN graph with {p['n_neighbors']} neighbours, then Leiden"
        else:
            lab, method = _reprocess(b, p)
            how = "highly variable genes, PCA, kNN graph and clustering redone (scrna.process)"
        lab = np.asarray(lab).astype(str)
        order = sorted(set(lab), key=_natural)
        mk = _quick_markers(b.a, lab)
        try:
            sug = b.s._reference(S.CLUSTER, groups=lab)["suggested"]
        except Exception:  # noqa: BLE001 - without the reference the proposal stands on the current labels
            sug = {}
    from sklearn.metrics import adjusted_rand_score
    cur = b.types if b.types is not None else b.clusters
    rows, keep = [], 0
    for c in order:
        m = lab == c
        vc = pd.Series(cur[m]).value_counts()
        top = str(vc.index[0])
        share = float(vc.iloc[0]) / int(m.sum())
        keep += int(vc.iloc[0])
        made_of = [{"label": str(k), "pct": round(100 * float(v) / int(m.sum()), 1)} for k, v in vc.head(3).items()]
        cl_vc = pd.Series(b.clusters[m]).value_counts()
        s_ = sug.get(c) or {}
        rows.append({"id": c, "n_cells": int(m.sum()), "pct": round(100 * float(m.mean()), 2),
                     "proposed": top if b.types is not None else (s_.get("label") or f"cluster {c}"),
                     "share": round(100 * share, 1), "mixed": share < MIXED_SHARE, "made_of": made_of,
                     "from_clusters": [{"cluster": str(k), "pct": round(100 * float(v) / int(m.sum()), 1)}
                                       for k, v in cl_vc.head(3).items()],
                     "suggested": s_.get("label"), "top_markers": mk.get(c, [])})
    cpos = {c: i for i, c in enumerate(order)}
    out = {"params": p, "how": how, "method": method, "n_clusters": len(order),
           "n_clusters_now": len(b.cluster_order()), "clusters": rows,
           "cluster": [cpos[c] for c in lab[b.idx[b.order]]],
           "ari_vs_clusters": round(float(adjusted_rand_score(b.clusters, lab)), 3),
           "same_as_now": bool(np.array_equal(pd.factorize(b.clusters)[0], pd.factorize(lab)[0])),
           "pct_cells_keep_type": round(100 * keep / len(lab), 1) if b.types is not None else None,
           "elapsed_s": round(time.time() - t0, 2)}
    with _LOCK:
        _PREVIEWS[key] = copy.deepcopy(out)
        while len(_PREVIEWS) > PREVIEW_CACHE_MAX:
            _PREVIEWS.popitem(last=False)
    return out


def _keep_mask(obs, th, drop=()):
    keep = np.ones(len(obs), bool)
    for k, col, op in (("min_genes", "n_genes", "<"), ("max_genes", "n_genes", ">"), ("min_counts", "total_counts", "<"),
                       ("max_counts", "total_counts", ">"), ("max_pct_mito", "pct_mito", ">")):
        v = th.get(k)
        if v is None or v == "":
            continue
        x = obs[col].astype(float).values
        keep &= ~(x < float(v)) if op == "<" else ~(x > float(v))
    if th.get("remove_doublets") and "predicted_doublet" in obs:
        keep &= ~obs["predicted_doublet"].values.astype(bool)
    if drop:
        keep &= ~obs[S.SAMPLE].astype(str).isin(list(drop)).values
    return keep


def qc_preview(run_dir, thresholds):
    """Cells kept per sample with these QC thresholds (exactly as scrna_filter keeps them), and the share of each
    current cell type's cells the change would remove."""
    b = session(run_dir)
    th = {k: thresholds.get(k) for k in FILTER_KEYS if k in (thresholds or {})}
    for k, v in list(th.items()):
        if k != "remove_doublets" and v not in (None, ""):
            th[k] = float(v)
    obs = b.s.loaded.obs
    drop = (b.filter_op or {}).get("drop_samples") or []
    keep = _keep_mask(obs, th, drop)
    now = obs.index.isin(b.a.obs_names)
    smp = obs[S.SAMPLE].astype(str).values
    per = []
    for x in sorted(set(smp), key=_natural):
        m = smp == x
        per.append({"sample": x, "loaded": int(m.sum()), "now": int((now & m).sum()), "after": int((keep & m).sum()),
                    "dropped": x in drop})
    types = []
    if b.types is not None:
        kept_now = pd.Series(keep, index=obs.index).reindex(b.a.obs_names).fillna(False).values.astype(bool)
        for t in b.type_order():
            m = b.types == t
            types.append({"type": t, "now": int(m.sum()), "removed": int((m & ~kept_now).sum()),
                          "pct_removed": round(100 * float((m & ~kept_now).sum()) / max(int(m.sum()), 1), 1)})
    return {"thresholds": th, "samples": per, "types": types, "kept": int(keep.sum()), "now": int(now.sum()),
            "added": int((keep & ~now).sum()), "removed": int((now & ~keep).sum())}


# ------------------------------------------------------------------ changes and the replay hook
def changes_from_response(response):
    """The board's answer ({"filter": {...}, "process": {...}, "labels": {cluster: label}}) as change dicts."""
    r = response or {}
    out = []
    filt = {k: r["filter"][k] for k in FILTER_KEYS if k in (r.get("filter") or {})}
    proc = {k: r["process"][k] for k in PROCESS_KEYS if (r.get("process") or {}).get(k) is not None}
    for k, v in list(filt.items()):
        if k == "remove_doublets":
            filt[k] = bool(v)
        elif v not in (None, ""):
            filt[k] = float(v)
            if k in ("min_genes", "max_genes", "min_counts", "max_counts"):
                filt[k] = int(round(filt[k]))
        else:
            filt[k] = None
    for k in ("n_neighbors", "n_pcs", "n_hvg"):
        if k in proc:
            proc[k] = int(proc[k])
    if "resolution" in proc:
        proc["resolution"] = float(proc["resolution"])
    if filt:
        out.append({"kind": "scrna_filter", "target": "filter", "filter": filt})
    if proc:
        out.append({"kind": "scrna_process", "target": "clustering", "process": proc})
    labels = {str(k): str(v).strip() for k, v in (r.get("labels") or {}).items() if str(v).strip()}
    if labels:
        out.append({"kind": "scrna_labels", "target": "labels", "mapping": labels,
                    "clustering": "new" if (filt or proc) else "current"})
    elif filt or proc:
        out.append({"kind": "scrna_labels", "target": "labels", "transfer": True})
    return out


def _text(c):
    k = c["kind"]
    if k == "scrna_filter":
        return "QC thresholds " + ", ".join(f"{a} {'off' if v is None else v}" for a, v in c["filter"].items())
    if k == "scrna_process":
        return "clustering " + ", ".join(f"{a} {v}" for a, v in c["process"].items())
    if c.get("transfer"):
        return ("cell types carried over to the new clusters (each new cluster takes the type most of its cells had)")
    return f"cell-type labels set by the scientist for {len(c.get('mapping') or {})} clusters"


def _last(calls, name):
    js = [j for j, (n, _) in enumerate(calls) if n == name]
    return js[-1] if js else None


def _transfer(sess, src):
    """Each cluster of the replayed session takes the cell type most of its cells had in the source analysis."""
    old = session(src)
    if old.types is None:
        raise BoardError("the source analysis has no cell types to carry over")
    prev = pd.Series(old.types, index=old.a.obs_names)
    cl = sess.proc.obs[S.CLUSTER].astype(str)
    lab = prev.reindex(cl.index)
    out = {}
    for c in sorted(cl.unique(), key=_natural):
        vc = lab[(cl == c).values].dropna().value_counts()
        out[str(c)] = str(vc.index[0]) if len(vc) else "unknown"
    return out


def scrna_change_hook(ws, name, args, changes):
    """revise.CHANGE_HOOKS entry: the scientist's QC, clustering and label changes in the last scrna_filter,
    scrna_process and scrna_annotate calls; subclusterings of the old clusters are left out after a new clustering
    (returned as (None, keys): revise skips the call); pseudobulk DE on a renamed cell type follows the rename."""
    mine = [c for c in changes if c.get("kind") in KINDS]
    calls, i = getattr(ws, "replay_calls", None), getattr(ws, "replay_index", None)
    if not mine or not name.startswith("scrna_") or calls is None or i is None:
        return None
    from .revise import _change_key
    filt = next((c for c in reversed(mine) if c["kind"] == "scrna_filter"), None)
    proc = next((c for c in reversed(mine) if c["kind"] == "scrna_process"), None)
    lab = next((c for c in reversed(mine) if c["kind"] == "scrna_labels"), None)
    new_clusters = bool(filt or proc)
    last_proc = _last(calls, "scrna_process")
    if name == "scrna_filter" and filt and i == _last(calls, name):
        new = copy.deepcopy(args)
        for k, v in filt["filter"].items():
            if v is None or v is False:
                new.pop(k, None)
            else:
                new[k] = v
        return new, {_change_key(filt)}
    if name == "scrna_process" and proc and i == last_proc:
        new = copy.deepcopy(args)
        new.update(proc["process"])
        return new, {_change_key(proc)}
    if name == "scrna_subcluster" and new_clusters and last_proc is not None and i > last_proc:
        return None, set()
    if name == "scrna_annotate" and lab and i == _last(calls, name):
        sess = ws.assays.get("scrna")
        if lab.get("transfer"):
            mapping = _transfer(sess, ws.replay_src)
        else:
            mapping = dict(lab["mapping"])
        new = {"mapping": mapping, "groupby": S.CLUSTER}
        if args.get("tissue"):
            new["tissue"] = args["tissue"]
        if not lab.get("transfer"):
            # a renamed type: every cluster whose cells were mostly type T now has one new name M, and T is gone
            # (with or without a new clustering). Its pseudobulk DE and the report's citations follow the new name.
            try:
                major = _transfer(sess, ws.replay_src)
                ren = {}
                for c, t in major.items():
                    if c in mapping:
                        ren.setdefault(t, set()).add(mapping[c])
                still = set(mapping.values())
                renames = {t: next(iter(v)) for t, v in ren.items()
                           if len(v) == 1 and next(iter(v)) != t and t not in still}
            except Exception:  # noqa: BLE001 - without the source session nothing is renamed
                renames = {}
            ws.scrna_renames = renames
            ids = getattr(ws, "replay_id_renames", None)
            if ids is None:
                ids = ws.replay_id_renames = {}
            ids.update({clean_id_part(a_): clean_id_part(b_) for a_, b_ in renames.items()})
        return new, {_change_key(lab)}
    if name == "scrna_pseudobulk_de" and getattr(ws, "scrna_renames", None):
        ct = args.get("cell_type")
        if ct in ws.scrna_renames:
            return {**args, "cell_type": ws.scrna_renames[ct]}, set()
    return None


def _register_hook():
    from . import revise
    if scrna_change_hook not in revise.CHANGE_HOOKS:
        revise.CHANGE_HOOKS.append(scrna_change_hook)
    for k in KINDS:
        revise.CHANGE_TEXT[k] = _text


# ------------------------------------------------------------------ routes
def register(app, *, job_or_404):
    """The board's routes, beside the run routes of web.py."""
    from fastapi import HTTPException, Query
    from pydantic import BaseModel

    class GenesBody(BaseModel):
        genes: list[str]

    class ReclusterBody(BaseModel):
        resolution: float | None = None
        n_neighbors: int | None = None
        n_pcs: int | None = None
        n_hvg: int | None = None

    class QcBody(BaseModel):
        thresholds: dict

    def out_of(jid):
        return job_or_404(jid).out_dir

    def guard(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except (BoardError, S.ScrnaError) as e:
            raise HTTPException(409, str(e)) from None
        except (FileNotFoundError, KeyError, ValueError) as e:
            raise HTTPException(409, f"{type(e).__name__}: {e}") from None

    @app.get("/api/runs/{jid}/scrna-board")
    def scrna_board(jid: str):
        """The scRNA working board of a finished analysis: clusters with labels and markers, cell types, samples,
        clustering parameters, QC histograms."""
        return guard(board, out_of(jid))

    @app.get("/api/runs/{jid}/scrna-board/cells")
    def scrna_cells(jid: str):
        return guard(cells, out_of(jid))

    @app.get("/api/runs/{jid}/scrna-board/search")
    def scrna_search(jid: str, q: str = Query("", max_length=40)):
        return guard(search, out_of(jid), q)

    @app.post("/api/runs/{jid}/scrna-board/genes")
    def scrna_genes(jid: str, body: GenesBody):
        return guard(genes, out_of(jid), body.genes)

    @app.post("/api/runs/{jid}/scrna-board/recluster")
    def scrna_recluster(jid: str, body: ReclusterBody):
        """The clusters a new clustering would give (no version, nothing written to the run)."""
        return guard(recluster, out_of(jid), body.resolution, body.n_neighbors, body.n_pcs, body.n_hvg)

    @app.post("/api/runs/{jid}/scrna-board/qc")
    def scrna_qc(jid: str, body: QcBody):
        """Cells kept per sample and cell type with these QC thresholds (no version)."""
        return guard(qc_preview, out_of(jid), body.thresholds)


_register_hook()
