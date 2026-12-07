"""Final-figure panels for single-cell RNA-seq beyond the cell-type UMAP, the marker dot plot and the composition bars
(figures.py draws those): each analysis step's own result, drawn only from what the run stored. figures.py calls
panels() from _build, so they appear in the Figures and Results stages, and the bench shows them as the result of the
step that made them (step_meta: panels).

- scrna_qc                          per-sample QC distributions: violins from the stored per-cell table scrna/qc/cells,
                                    else boxes from the stored quantiles scrna/qc/summary; the thresholds drawn (the
                                    filter's, from the recorded step, else the suggested ones)
- scrna_markers                     the top marker genes of each cluster (stored table scrna/markers/<groupby>), with
                                    the cluster's cell type when the clusters were named
- scrna_umap_cluster, scrna_umap_sample   the UMAP by cluster and by sample (scrna/annotation/umap's cluster and
                                    sample columns; optional: hidden in Figures until placed)
- scrna_composition_test_<contrast> each sample's % of every cell type by group, the group means and the stored BH FDR
                                    of the composition test (scrna/composition/<contrast>/table)
- scrna_volcano_<contrast>__<type>  a volcano per population's pseudobulk DE (figures_omics.volcano_panel); the first
                                    two shown, the others optional
- scrna_de_summary_<contrast>       genes up and down at the stored FDR in every population tested

    panels(rd, style, out_dir) -> [panel]
    volcano_id(contrast, cell_type) / composition_id(contrast) / summary_id(contrast) -> panel ids
"""

import math
import re

import numpy as np
import pandas as pd

from . import figures as F
from .artifacts import clean_id_part

UP, DOWN = "#C0392B", "#2471A3"
QC_METRICS = (("n_genes", "Genes per cell", True), ("total_counts", "UMIs per cell", True),
              ("pct_mito", "% mitochondrial", False))
QC_LIMITS = {"n_genes": ("min_genes", "max_genes"), "total_counts": ("min_counts", "max_counts"),
             "pct_mito": (None, "max_pct_mito")}
SHOWN_VOLCANOES = 2
WRAP = 28                       # long ontology names (e.g. "multiciliated columnar cell of tracheobronchial tree")


def _wrap(names):
    import textwrap
    return [textwrap.fill(str(n), WRAP) for n in names]
MAX_MARKER_GENES = 40


def volcano_id(contrast, cell_type):
    return f"scrna_volcano_{clean_id_part(contrast)}__{clean_id_part(cell_type)}"


def composition_id(contrast):
    return f"scrna_composition_test_{clean_id_part(contrast)}"


def summary_id(contrast):
    return f"scrna_de_summary_{clean_id_part(contrast)}"


def panels(rd, style, out_dir):
    out = []
    for maker in (qc_panel, markers_panel, umap_by_panels, composition_test_panels, de_panels):
        try:
            got = maker(rd, style, out_dir)
        except Exception as e:  # noqa: BLE001 - one panel must not take the figures down
            F.FIT_PROBLEMS[f"_{maker.__name__}"] = {"error": f"{type(e).__name__}: {e}"[:200]}
            continue
        out += [p for p in ([got] if isinstance(got, dict) else (got or [])) if p]
    return out


# ------------------------------------------------------------------ shared
def _scrna_ops(rd, op):
    return [o for o in ((rd.recipe.get("assays") or {}).get("scrna") or {}).get("ops") or [] if o.get("op") == op]


def _sample_order(rd, samples, style=None):
    """Samples grouped by their recorded group (controls first), then by name."""
    try:
        gf = F.group_field(rd, style or {})
    except Exception:  # noqa: BLE001 - no group field: the samples by name
        gf = None
    gf = gf if gf and any(gf in c for c in rd.conditions.values()) else None
    grp = {s: str((rd.conditions.get(s) or {}).get(gf, "")) for s in samples} if gf else {}
    order = F.group_sort(set(grp.values())) if grp else []
    rank = {g: i for i, g in enumerate(order)}
    return sorted(samples, key=lambda s: (rank.get(grp.get(s, ""), 0), str(s))), grp


def _thresholds(rd):
    """{sample or "*": {threshold: value}} and where they come from: the filter's (recorded step), else the
    suggested ones (stored by scrna_qc_summary)."""
    flt = _scrna_ops(rd, "filter")
    if flt:
        o = flt[-1]
        glob = {k: o.get(k) for k in ("min_genes", "max_genes", "min_counts", "max_counts", "max_pct_mito")
                if o.get(k) is not None}
        per = {str(s): {k: v for k, v in (th or {}).items() if v is not None}
               for s, th in (o.get("per_sample_thresholds") or {}).items()}
        out = {s: {**th, **glob} for s, th in per.items()}
        out["*"] = glob
        return out, "the filter's thresholds"
    t = rd.table("scrna/qc/suggested_per_sample")
    if t is not None and "sample" in t.columns:
        out = {str(r["sample"]): {k: r[k] for k in t.columns if k != "sample" and pd.notna(r[k])}
               for _, r in t.iterrows()}
        out["*"] = {}
        return out, "the suggested thresholds (median ± MAD per sample)"
    glob = {}
    for k in ("min_genes", "max_genes", "min_counts", "max_counts", "max_pct_mito"):
        a = rd.store.get(f"scrna/qc/suggested/{k}")
        if a is not None and a.kind == "number" and a.value is not None:
            glob[k] = float(a.value)
    return {"*": glob}, "the suggested thresholds (median ± MAD)" if glob else ""


# ------------------------------------------------------------------ QC
def qc_panel(rd, style, out_dir):
    pid = "scrna_qc"
    if not F._want(pid):
        return None
    cells = rd.table("scrna/qc/cells")
    summ = rd.table("scrna/qc/summary")
    if (cells is None or cells.empty) and (summ is None or summ.empty):
        return None
    samples = list(dict.fromkeys((cells if cells is not None and not cells.empty else summ)["sample"].astype(str)))
    samples, grp = _sample_order(rd, samples, style)
    th, th_src = _thresholds(rd)
    plt = F._plt(style)
    w = F._width_in(style)
    fig, axs = plt.subplots(3, 1, figsize=(w, w * 1.15), sharex=True, layout="constrained")
    x = np.arange(len(samples))
    pal = F.palette_of(style)
    gcol = {g: pal[i % len(pal)] for i, g in enumerate(F.group_sort(set(grp.values())))} if grp else {}
    for ax, (m, label, logy) in zip(axs, QC_METRICS):
        if cells is not None and not cells.empty and m in cells.columns:
            data = [cells.loc[cells["sample"].astype(str) == s, m].to_numpy(float) for s in samples]
            data = [d[np.isfinite(d)] for d in data]
            if logy:
                data = [np.log10(np.clip(d, 1, None)) for d in data]
            keep = [i for i, d in enumerate(data) if len(d) > 1 and np.ptp(d) > 0]
            if keep:
                vp = ax.violinplot([data[i] for i in keep], positions=[x[i] for i in keep], widths=0.8,
                                   showextrema=False, showmedians=True)
                for i, b in zip(keep, vp["bodies"]):
                    b.set_facecolor(gcol.get(grp.get(samples[i]), "#9DB4CC"))
                    b.set_edgecolor("none")
                    b.set_alpha(0.75)
                vp["cmedians"].set_color("#333333")
                vp["cmedians"].set_linewidth(F.MIN_LW)
        else:
            sub = summ.set_index(summ["sample"].astype(str))
            for i, s in enumerate(samples):
                if s not in sub.index or f"{m}_p50" not in sub.columns:
                    continue
                q = {k: float(sub.loc[s, f"{m}_{k}"]) for k in ("p5", "p25", "p50", "p75", "p95")}
                if logy:
                    q = {k: math.log10(max(v, 1)) for k, v in q.items()}
                c = gcol.get(grp.get(s), "#9DB4CC")
                ax.plot([i, i], [q["p5"], q["p95"]], color=c, lw=F.MIN_LW)
                ax.add_patch(plt.Rectangle((i - 0.3, q["p25"]), 0.6, q["p75"] - q["p25"], facecolor=c,
                                           edgecolor="none", alpha=0.45))
                ax.plot([i - 0.3, i + 0.3], [q["p50"], q["p50"]], color="#333333", lw=F.MIN_LW)
        for which in QC_LIMITS[m]:
            if which is None:
                continue
            g = (th.get("*") or {}).get(which)
            if g is not None and not any(which in v for s, v in th.items() if s != "*" and v is not None
                                         and v.get(which) != g):
                y = math.log10(max(float(g), 1)) if logy else float(g)
                ax.axhline(y, color="#B42318", lw=F.MIN_LW, ls="--")
                continue
            for i, s in enumerate(samples):
                v = (th.get(s) or {}).get(which)
                if v is None:
                    continue
                y = math.log10(max(float(v), 1)) if logy else float(v)
                ax.plot([i - 0.42, i + 0.42], [y, y], color="#B42318", lw=F.MIN_LW * 1.6)
        ax.set_ylabel(label + (" (log10)" if logy else ""))
    F._xlabels(axs[-1], x, samples, style)
    axs[-1].set_xlim(-0.6, len(samples) - 0.4)
    F._title(axs[0], (style["labels"] or {}).get(pid, {}), style)
    files = F._save(plt, fig, out_dir, pid)
    src = ("violins of the stored per-cell QC table scrna/qc/cells" if cells is not None and not cells.empty else
           "boxes of the stored quantiles scrna/qc/summary (5th, 25th, 50th, 75th and 95th percentiles)")
    legend = (f"Cell quality per sample ({len(samples)} samples): genes and UMIs per cell (log10) and % mitochondrial "
              f"reads, as {src}" + (", coloured by group" if gcol else "") + "."
              + (f" Red lines: {th_src} (dashed: one value for every sample)." if th_src else "")
              + " Cells outside the lines were removed by the filter.")
    return {"id": pid, "kind": "method", "title": "Cell quality per sample", "legend": legend, "files": files}


# ------------------------------------------------------------------ markers per cluster
def _marker_table(rd):
    ids = sorted(a for a, art in rd.store.items.items() if art.kind == "table" and re.match(r"^scrna/markers/[^/]+$", a))
    pick = "scrna/markers/leiden" if "scrna/markers/leiden" in ids else (ids[-1] if ids else None)
    return (rd.table(pick), pick) if pick else (None, None)


def markers_panel(rd, style, out_dir, per_group=3):
    pid = "scrna_markers"
    if not F._want(pid):
        return None
    t, tid = _marker_table(rd)
    if t is None or not {"group", "gene", "log2fc", "pct_in"} <= set(t.columns) or t.empty:
        return None
    t = t.copy()
    t["group"] = t["group"].astype(str)
    score = "scores" if "scores" in t.columns else "log2fc"
    order = sorted(t["group"].unique(), key=lambda g: (0, float(g)) if re.fullmatch(r"\d+(\.\d+)?", g) else (1, g))
    genes = []
    for g in order:
        for gene in t[t["group"] == g].sort_values(score, ascending=False)["gene"].astype(str).head(per_group):
            if gene not in genes:
                genes.append(gene)
    genes = genes[:MAX_MARKER_GENES]
    lab = {}
    ann = rd.table("scrna/annotation/clusters")
    if ann is not None and {"cluster", "label"} <= set(ann.columns):
        lab = dict(zip(ann["cluster"].astype(str), ann["label"].astype(str)))
    rows = [f"{g} {lab[g]}" if g in lab else str(g) for g in order]
    lfc = t.pivot_table(index="group", columns="gene", values="log2fc", aggfunc="max").reindex(index=order,
                                                                                               columns=genes)
    pin = t.pivot_table(index="group", columns="gene", values="pct_in", aggfunc="max").reindex(index=order,
                                                                                              columns=genes)
    plt, (fig, ax) = F._fig(style, max(0.62, 0.05 * len(order) + 0.45))
    yy, xx = np.meshgrid(range(len(order)), range(len(genes)), indexing="ij")
    v, sz = lfc.values.ravel(), pin.values.ravel()
    ok = np.isfinite(v) & np.isfinite(sz)
    hi = float(np.nanpercentile(v[ok], 95)) if ok.any() else 1.0
    sc = ax.scatter(xx.ravel()[ok], yy.ravel()[ok], s=sz[ok] / 100 * 36 + 0.5, c=np.clip(v[ok], 0, hi), cmap="Reds",
                    vmin=0, vmax=max(hi, 1e-6), edgecolors="#777777", linewidths=F.MIN_LW)
    slot = (F._width_in(style) - 1.0) * 72 / max(len(genes), 1)
    ax.set_xticks(range(len(genes)), genes, rotation=90, style="italic",
                  fontsize=F.MIN_PT if slot < F._pt(style, -1) * 1.25 else F._pt(style, -1))
    ax.set_yticks(range(len(order)), rows, fontsize=F._pt(style, -1))
    ax.set_xlim(-0.6, len(genes) - 0.4)
    ax.set_ylim(len(order) - 0.5, -0.5)
    cb = fig.colorbar(sc, ax=ax, location="bottom", shrink=0.32, aspect=10, pad=0.02, anchor=(0.9, 1.0))
    cb.set_label("log2 fold change vs other cells", fontsize=F._pt(style, -1))
    cb.ax.tick_params(labelsize=F._pt(style, -1))
    F._title(ax, (style["labels"] or {}).get(pid, {}), style)
    files = F._save(plt, fig, out_dir, pid)
    legend = (f"The top {per_group} marker genes of each of the {len(order)} clusters (Wilcoxon rank test, each cluster "
              "against all other cells): dot size is the % of the cluster's cells with the gene detected, colour the "
              "log2 fold change; no dot where the gene is not among that cluster's stored top markers. Stored table "
              f"{tid}" + ("; cluster names from the stored annotation" if lab else "") + ".")
    return {"id": pid, "kind": "method", "title": "Marker genes per cluster", "legend": legend, "files": files}


# ------------------------------------------------------------------ UMAP by cluster / sample
def umap_by_panels(rd, style, out_dir):
    t = rd.table("scrna/annotation/umap")
    if t is None or not {"umap1", "umap2"} <= set(t.columns):
        return []
    out = []
    for col, pid, what in (("cluster", "scrna_umap_cluster", "cluster"), ("sample", "scrna_umap_sample", "sample")):
        if col not in t.columns or not F._want(pid):
            continue
        cats = sorted(t[col].astype(str).unique(),
                      key=lambda g: (0, float(g)) if re.fullmatch(r"\d+(\.\d+)?", g) else (1, g))
        import matplotlib
        cmap = [matplotlib.colors.to_hex(matplotlib.cm.tab20(i % 20)) for i in range(len(cats))]
        plt, (fig, ax) = F._fig(style, 0.85)
        size = max(0.3, min(4.0, 3000 / max(1, len(t))))
        for i, c in enumerate(cats):
            m = t[col].astype(str) == c
            ax.scatter(t.loc[m, "umap1"], t.loc[m, "umap2"], s=size, color=cmap[i], linewidths=0, rasterized=True)
        if col == "cluster" or len(cats) <= 12:
            for i, c in enumerate(cats):
                m = t[col].astype(str) == c
                if m.sum() >= max(20, 0.005 * len(t)):
                    ax.text(t.loc[m, "umap1"].median(), t.loc[m, "umap2"].median(), c, fontsize=F._pt(style, -1),
                            ha="center", va="center", weight="bold",
                            bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": "none", "alpha": 0.6})
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_xlabel("UMAP 1")
        ax.set_ylabel("UMAP 2")
        F._title(ax, (style["labels"] or {}).get(pid, {}), style)
        files = F._save(plt, fig, out_dir, pid)
        legend = (f"UMAP of {len(t):,} cells coloured by {what} ({len(cats)} {what}s), from the stored table "
                  "scrna/annotation/umap. A 2-D view of the neighbour graph; distances are not quantitative.")
        out.append({"id": pid, "kind": "method", "title": f"Cells by {what} (UMAP)", "legend": legend,
                    "files": files, "optional": True})
    return out


# ------------------------------------------------------------------ composition test by group
def _contrasts(rd, kind):
    out = []
    for aid, a in rd.store.items.items():
        m = re.match(rf"^scrna/{kind}/([^/]+)/table$", aid) if kind == "composition" else \
            re.match(r"^scrna/de/([^/]+)/([^/]+)/table$", aid)
        if m and a.kind == "table":
            out.append(m.groups())
    return sorted(set(out))


def composition_groups(rd, contrast):
    """{sample: group} of a composition test: its stored samples table, else the recorded step's groups, else the
    recorded conditions of the field it compared."""
    t = rd.table(f"scrna/composition/{contrast}/samples")
    if t is not None and {"sample", "group"} <= set(t.columns):
        return dict(zip(t["sample"].astype(str), t["group"].astype(str)))
    for o in reversed(_scrna_ops(rd, "composition")):
        name = clean_id_part(o.get("name") or f"{o.get('group_b')}_vs_{o.get('group_a')}")
        if name != contrast:
            continue
        keep = {str(o.get("group_a")), str(o.get("group_b"))}
        if o.get("groups"):
            return {clean_id_part(s): str(g) for s, g in o["groups"].items() if str(g) in keep}
        gk = o.get("group_key")
        got = {clean_id_part(s): str(c[gk]) for s, c in rd.conditions.items() if gk and gk in c and str(c[gk]) in keep}
        if got:
            return got
    return {}


def composition_test_panels(rd, style, out_dir):
    prop = rd.table("scrna/annotation/proportions")
    if prop is None or not {"sample", "cell_type", "pct_of_cells"} <= set(prop.columns):
        return []
    out = []
    for (contrast,) in _contrasts(rd, "composition"):
        pid = composition_id(contrast)
        if not F._want(pid):
            continue
        res = rd.table(f"scrna/composition/{contrast}/table")
        grp = composition_groups(rd, contrast)
        if res is None or res.empty or not grp:
            continue
        a_art = rd.store.get(f"scrna/composition/{contrast}/table")
        mt = re.search(r", (.+) vs (.+)$", (a_art.label if a_art is not None else "") or "")
        gb, ga = (mt.group(1), mt.group(2)) if mt else (None, None)
        levels = [g for g in (ga, gb) if g in set(grp.values())] or F.group_sort(set(grp.values()))
        res = res.sort_values("p", na_position="last")
        types = list(res["cell_type"].astype(str))
        p = prop[prop["sample"].astype(str).isin(grp) & ~prop["sample"].astype(str).isin(rd.excluded)].copy()
        p["group"] = p["sample"].astype(str).map(grp)
        pal = F.palette_of(style)
        col = {g: pal[i % len(pal)] for i, g in enumerate(levels)}
        plt = F._plt(style)
        w = F._width_in(style)
        fig, ax = plt.subplots(figsize=(w, max(1.6, 0.24 * len(types) + 0.7)), layout="constrained")
        rng = np.random.default_rng(0)
        off = {g: (k - (len(levels) - 1) / 2) * 0.32 for k, g in enumerate(levels)}
        for i, ct in enumerate(types):
            for g in levels:
                v = p.loc[(p["cell_type"].astype(str) == ct) & (p["group"] == g), "pct_of_cells"].to_numpy(float)
                if not len(v):
                    continue
                y = i + off[g] + rng.uniform(-0.08, 0.08, len(v))
                ax.scatter(v, y, s=5, color=col[g], alpha=0.75, linewidths=0, label=g if i == 0 else None)
                ax.plot([v.mean(), v.mean()], [i + off[g] - 0.15, i + off[g] + 0.15], color="#222222", lw=1.0)
        fdr = dict(zip(res["cell_type"].astype(str), res["fdr"]))
        for i, ct in enumerate(types):
            f = fdr.get(ct)
            ax.annotate("FDR " + ("n/a" if f is None or not np.isfinite(f) else F._fmt_p(f).replace("p ", "").replace("P ", "")),
                        (1.0, i), xycoords=("axes fraction", "data"), xytext=(4, 0), textcoords="offset points",
                        va="center", ha="left", fontsize=F._pt(style, -1), annotation_clip=False)
        ax.set_yticks(range(len(types)), _wrap(types), fontsize=F._pt(style, -1))
        ax.set_ylim(len(types) - 0.5, -0.5)
        ax.set_xlabel("% of the sample's cells")
        ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=len(levels), markerscale=2,
                  fontsize=F._pt(style, -1))
        F._title(ax, (style["labels"] or {}).get(pid, {}), style)
        files = F._save(plt, fig, out_dir, pid)
        meth = "Welch t on arcsine-square-root proportions per cell type, BH FDR across cell types"
        legend = (f"Cell-type composition by group{', ' + gb + ' vs ' + ga if gb else ''}: each dot one sample's % of "
                  f"its QC-passed cells ({', '.join(f'{g}: {sum(1 for x in grp.values() if x == g)}' for g in levels)} "
                  f"samples), black ticks the group means; right, the stored BH FDR of the test ({meth}; stored table "
                  f"scrna/composition/{contrast}/table). Cell types ordered by p.")
        out.append({"id": pid, "kind": "results", "title": "Composition by group", "legend": legend, "files": files})
    return out


# ------------------------------------------------------------------ pseudobulk DE
def _de_groups(rd, key):
    a = rd.store.get(f"scrna/de/{key}/table")
    mt = re.search(r", (.+) vs (.+)$", (a.label if a is not None else "") or "")
    return (mt.group(1), mt.group(2)) if mt else None


def de_panels(rd, style, out_dir):
    from . import figures_omics as FO
    out = []
    keys = _contrasts(rd, "de")
    shown = 0
    by_contrast = {}
    for contrast, ct in keys:
        by_contrast.setdefault(contrast, []).append(ct)
        a = rd.store.get(f"scrna/de/{contrast}/{ct}/table")
        what = ((a.provenance or {}).get("cell_type") if a is not None else None) or ct.replace("_", " ")
        p = FO.volcano_panel(rd, style, out_dir, "scrna", "gene", f"{contrast}/{ct}", pid=volcano_id(contrast, ct),
                             groups=_de_groups(rd, f"{contrast}/{ct}"), what=what)
        if p:
            if shown >= SHOWN_VOLCANOES:
                p["optional"] = True
            shown += 1
            out.append(p)
    for contrast, cts in by_contrast.items():
        p = de_summary_panel(rd, style, out_dir, contrast, cts)
        if p:
            out.append(p)
    return out


def de_summary_panel(rd, style, out_dir, contrast, tested):
    pid = summary_id(contrast)
    if not F._want(pid):
        return None
    rows = []
    for aid, a in rd.store.items.items():
        m = re.match(rf"^scrna/de/{re.escape(contrast)}/([^/]+)/status$", aid)
        if not m or a.kind != "text":
            continue
        ct = m.group(1)
        up = rd.store.get(f"scrna/de/{contrast}/{ct}/n_up")
        dn = rd.store.get(f"scrna/de/{contrast}/{ct}/n_down")
        tab = rd.store.get(f"scrna/de/{contrast}/{ct}/table")
        name = ((tab.provenance or {}).get("cell_type") if tab is not None else None) or ct.replace("_", " ")
        rows.append({"ct": ct, "name": name, "status": str(a.value or ""),
                     "up": float(up.value) if up is not None and up.value is not None else None,
                     "down": float(dn.value) if dn is not None and dn.value is not None else None})
    if not rows:
        return None
    rows.sort(key=lambda r: (r["up"] is None, -((r["up"] or 0) + (r["down"] or 0)), r["name"]))
    groups = next((_de_groups(rd, f"{contrast}/{r['ct']}") for r in rows if r["up"] is not None), None)
    n_sig = rd.store.get(f"scrna/de/{contrast}/{next((r['ct'] for r in rows if r['up'] is not None), '')}/n_sig")
    fdr = float(re.search(r"FDR < ([\d.]+)", n_sig.label).group(1)) if n_sig is not None and "FDR <" in (n_sig.label or "") else 0.05
    plt = F._plt(style)
    w = F._width_in(style)
    fig, ax = plt.subplots(figsize=(w, max(1.4, 0.22 * len(rows) + 0.7)), layout="constrained")
    y = np.arange(len(rows))
    ups = np.array([r["up"] or 0 for r in rows])
    downs = np.array([r["down"] or 0 for r in rows])
    ax.barh(y, ups, color=UP, height=0.6, label=f"higher in {groups[0]}" if groups else "up")
    ax.barh(y, -downs, color=DOWN, height=0.6, label=f"lower in {groups[0]}" if groups else "down")
    lim = max(1.0, float(max(ups.max(), downs.max())))
    for i, r in enumerate(rows):
        if r["up"] is None:
            ax.text(0, i, "not tested", ha="center", va="center", fontsize=F._pt(style, -1), color="#666666")
        else:
            ax.text(r["up"] + lim * 0.02, i, f"{int(r['up'])}", va="center", fontsize=F._pt(style, -1))
            ax.text(-r["down"] - lim * 0.02, i, f"{int(r['down'])}", va="center", ha="right",
                    fontsize=F._pt(style, -1))
    ax.axvline(0, color="#999999", lw=F.MIN_LW)
    ax.set_xlim(-lim * 1.25, lim * 1.25)
    ax.set_yticks(y, _wrap([r["name"] for r in rows]), fontsize=F._pt(style, -1))
    ax.set_ylim(len(rows) - 0.5, -0.5)
    ax.set_xlabel(f"genes at BH FDR < {fdr:g}")
    from matplotlib.ticker import FuncFormatter
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{abs(v):g}"))
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, fontsize=F._pt(style, -1))
    F._title(ax, (style["labels"] or {}).get(pid, {}), style)
    files = F._save(plt, fig, out_dir, pid)
    tested_n = sum(1 for r in rows if r["up"] is not None)
    legend = (f"Pseudobulk differential expression in each cell type{', ' + groups[0] + ' vs ' + groups[1] if groups else ''}"
              f": genes higher (red, right) and lower (blue, left) at BH FDR < {fdr:g}, per population tested "
              f"({tested_n} of {len(rows)}; 'not tested': too few samples per group with enough cells). Counts are the "
              f"stored results scrna/de/{contrast}/<cell type>/n_up and n_down; samples are the replicates.")
    return {"id": pid, "kind": "results", "title": "Differential expression per population", "legend": legend,
            "files": files}
