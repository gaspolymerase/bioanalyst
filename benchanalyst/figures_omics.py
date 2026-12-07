"""Final-figure panels for bulk RNA-seq and proteomics, drawn only from stored results (figures.py calls
omics_panels from _build):

- volcano (log2 FC vs -log10 p, hits at the stored FDR coloured, the top hits named: detail volcano_labels) and MA
  plot (mean expression vs log2 FC) per contrast, from <prefix>/de/<contrast>/table;
- PCA (PC1 vs PC2 with % variance, coloured by group) from <prefix>/qc/pca, <prefix>/qc/pc1_pct|pc2_pct and the
  design table;
- the sample-sample correlation heatmap from <prefix>/qc/correlation;
- a heatmap of the top genes/proteins (z-scored per row, columns grouped) from the DE table and the stored expression
  table (bulk/expr/logcpm, prot/expr/log2);
- per-gene/protein group plots of the top hits (one dot per sample);
- the GSEA running-score plot of the top set from <prefix>/gsea/<contrast>/<set>/running.
"""

import math
import re

import numpy as np

from . import figstyle as FS
from . import figures as F
from .artifacts import clean_id_part

ASSAYS = (("bulk", "gene", "log2 CPM", "genes"), ("prot", "protein", "log2 intensity", "proteins"))
UP, DOWN, NS = "#C0392B", "#2471A3", "#BDBDBD"
MAX_CONTRASTS = 3


def _contrasts(rd, prefix):
    out = []
    for aid in rd.store.items:
        m = re.match(rf"^{prefix}/de/([^/]+)/table$", aid)
        if m:
            out.append(m.group(1))
    return out[:MAX_CONTRASTS]


def _design(rd, prefix):
    t = rd.table(f"{prefix}/design")
    if t is None or "sample" not in t or "group" not in t:
        return {}, []
    grp = dict(zip(t["sample"].astype(str), t["group"].astype(str)))
    a = rd.store.get(f"{prefix}/design")
    levels = list((a.provenance or {}).get("levels") or []) if a is not None else []
    levels = [lv for lv in levels if lv in set(grp.values())] or F.group_sort(set(grp.values()))
    return grp, levels


def _colors(style, levels):
    pal = F.palette_of(style)
    return {g: pal[i % len(pal)] for i, g in enumerate(levels)}


def _label_col(t):
    for c in ("symbol", "label", "feature", "gene"):
        if c in t.columns:
            return c
    return t.columns[0]


def _bc(key):
    """'treated_vs_control' -> ('treated', 'control')."""
    b, _, a = key.partition("_vs_")
    return b, a


def _label_hits(ax, style, items, italic=False):
    """Name the top hits without overlaps: per side (up/down), labels stacked downwards from the highest point at
    least one line apart, placed outside the point and joined to it by a thin line when moved."""
    if not items:
        return
    fs = F._pt(style, -1)
    ax.figure.canvas.draw()
    to_disp = ax.transData.transform
    pt = 72.0 / ax.figure.dpi
    for side in (1, -1):
        rows = sorted([it for it in items if (it[1] >= 0) == (side > 0)], key=lambda it: -it[2])
        prev = None
        for name, x, y in rows:
            dy = to_disp((x, y))[1] * pt
            ty = dy if prev is None else min(dy, prev - fs * 1.25)
            prev = ty
            ax.annotate(name, (x, y), xytext=(6 * side, ty - dy), textcoords="offset points", fontsize=fs,
                        ha="left" if side > 0 else "right", va="center", style="italic" if italic else "normal",
                        arrowprops={"arrowstyle": "-", "lw": F.MIN_LW, "color": "#777777", "shrinkA": 0,
                                    "shrinkB": 2} if abs(ty - dy) > 1 else None, annotation_clip=False)


def volcano_panel(rd, style, out_dir, prefix, noun, key, pid=None, groups=None, what=None):
    """pid, groups (group_b, group_a) and what (e.g. the cell type of a pseudobulk test) for results whose key is not
    a bare <b>_vs_<a> contrast (scRNA: <contrast>/<cell type>, figures_scrna.py)."""
    t = rd.table(f"{prefix}/de/{key}/table")
    if t is None or not {"log2fc", "p", "fdr"} <= set(t.columns):
        return None
    t = t[t["p"].notna() & t["log2fc"].notna()]
    if t.empty:
        return None
    pid = pid or f"{prefix}_volcano_{clean_id_part(key)}"
    if not F._want(pid):
        return None
    a = rd.store.get(f"{prefix}/de/{key}/n_sig")
    fdr = float(re.search(r"FDR < ([\d.]+)", a.label).group(1)) if a is not None and "FDR <" in (a.label or "") else 0.05
    det = FS.details_for(F._edits(), pid)
    n_lab = int(det.get("volcano_labels") or 10)
    plt, (fig, ax) = F._fig(style, 0.85)
    y = -np.log10(np.clip(t["p"].to_numpy(float), 1e-300, 1))
    x = t["log2fc"].to_numpy(float)
    sig = t["fdr"].to_numpy(float) < fdr
    col = np.where(sig & (x > 0), UP, np.where(sig & (x < 0), DOWN, NS))
    order = np.argsort(sig)          # hits drawn last
    ax.scatter(x[order], y[order], s=4, c=col[order], linewidths=0, rasterized=len(t) > 3000)
    if sig.any():
        thr = float(np.nanmax(t.loc[sig, "p"]))
        ax.axhline(-math.log10(thr), color="#777777", lw=F.MIN_LW, ls="--")
    ax.axvline(0, color="#999999", lw=F.MIN_LW)
    lab = _label_col(t)
    top = t[sig].nsmallest(n_lab, "p") if n_lab else t.iloc[:0]
    _label_hits(ax, style, [(str(getattr(r, lab)), r.log2fc, -math.log10(max(r.p, 1e-300))) for r in top.itertuples()],
                italic=prefix in ("bulk", "scrna"))
    b, a_ = groups or _bc(key)
    ax.set_xlabel(f"log2 fold change ({b} / {a_})")
    ax.set_ylabel("−log10 p")
    F._title(ax, (style["labels"] or {}).get(pid, {}), style, f"{what}: {b} vs {a_}" if what else f"{b} vs {a_}")
    files = F._save(plt, fig, out_dir, pid)
    F.PANEL_META[pid] = {"kind": "volcano"}
    n_up, n_down = int((sig & (x > 0)).sum()), int((sig & (x < 0)).sum())
    meth = (rd.store.get(f"{prefix}/de/{key}/table").provenance or {}).get("method") or ""
    legend = (f"Volcano plot{' of ' + what if what else ''}, {b} vs {a_}: each point a {noun} ({len(t):,} tested); "
              f"red: higher in {b}, blue: lower "
              f"({n_up} up, {n_down} down at BH FDR < {fdr:g}, dashed line); the {len(top)} most significant are named. "
              f"From the stored table {prefix}/de/{key}/table" + (f" ({meth})" if meth else "") + ".")
    return {"id": pid, "kind": "results", "title": f"{what + ': ' if what else ''}{b} vs {a_} (volcano)",
            "legend": legend, "files": files}


def ma_panel(rd, style, out_dir, prefix, noun, ylab, key):
    t = rd.table(f"{prefix}/de/{key}/table")
    if t is None or not {"log2fc", "fdr", "ave_expr"} <= set(t.columns):
        return None
    t = t[t["log2fc"].notna() & t["ave_expr"].notna()]
    if t.empty:
        return None
    pid = f"{prefix}_ma_{clean_id_part(key)}"
    if not F._want(pid):
        return None
    a = rd.store.get(f"{prefix}/de/{key}/n_sig")
    fdr = float(re.search(r"FDR < ([\d.]+)", a.label).group(1)) if a is not None and "FDR <" in (a.label or "") else 0.05
    plt, (fig, ax) = F._fig(style, 0.7)
    x, yv = t["ave_expr"].to_numpy(float), t["log2fc"].to_numpy(float)
    sig = t["fdr"].to_numpy(float) < fdr
    col = np.where(sig & (yv > 0), UP, np.where(sig & (yv < 0), DOWN, NS))
    order = np.argsort(sig)
    ax.scatter(x[order], yv[order], s=4, c=col[order], linewidths=0, rasterized=len(t) > 3000)
    ax.axhline(0, color="#777777", lw=F.MIN_LW)
    b, a_ = _bc(key)
    ax.set_xlabel(f"mean {ylab}")
    ax.set_ylabel(f"log2 fold change ({b} / {a_})")
    F._title(ax, (style["labels"] or {}).get(pid, {}), style, f"{b} vs {a_}")
    files = F._save(plt, fig, out_dir, pid)
    legend = (f"MA plot, {b} vs {a_}: log2 fold change against mean {ylab} for {len(t):,} {noun}s; coloured: BH FDR < "
              f"{fdr:g} (red up, blue down). Stored table {prefix}/de/{key}/table.")
    return {"id": pid, "kind": "results", "title": f"{b} vs {a_} (MA)", "legend": legend, "files": files}


def pca_panel(rd, style, out_dir, prefix):
    t = rd.table(f"{prefix}/qc/pca")
    if t is None or not {"sample", "PC1", "PC2"} <= set(t.columns):
        return None
    pid = f"{prefix}_pca"
    if not F._want(pid):
        return None
    grp, levels = _design(rd, prefix)
    cols = _colors(style, levels)
    plt, (fig, ax) = F._fig(style, 0.8)
    t = t.copy()
    t["sample"] = t["sample"].astype(str)
    t["group"] = [grp.get(s, "not in the design") for s in t["sample"]]
    for g in levels + (["not in the design"] if (t["group"] == "not in the design").any() else []):
        sub = t[t["group"] == g]
        ax.scatter(sub["PC1"], sub["PC2"], s=22, color=cols.get(g, "#AAAAAA"), edgecolor="white",
                   linewidth=F.MIN_LW, label=g, zorder=3)
    for r in t.itertuples():
        ax.annotate(r.sample, (r.PC1, r.PC2), xytext=(3, 2), textcoords="offset points", fontsize=F._pt(style, -1),
                    color="#555555")
    p1, p2 = rd.store.get(f"{prefix}/qc/pc1_pct"), rd.store.get(f"{prefix}/qc/pc2_pct")
    ax.set_xlabel(f"PC1 ({p1.value:.0f}% of variance)" if p1 is not None else "PC1")
    ax.set_ylabel(f"PC2 ({p2.value:.0f}% of variance)" if p2 is not None else "PC2")
    if levels:
        ax.legend(loc="best", fontsize=F._pt(style, -1))
    F._title(ax, (style["labels"] or {}).get(pid, {}), style)
    files = F._save(plt, fig, out_dir, pid)
    what = "log-CPM, 500 most variable genes" if prefix == "bulk" else "log2 intensities of the proteins quantified " \
                                                                       "in every sample"
    legend = (f"Principal component analysis of the samples ({what}); colours: groups of the design"
              + (f"; excluded samples: {', '.join(rd.excluded)}" if rd.excluded else "") + f". Stored table {prefix}/qc/pca.")
    return {"id": pid, "kind": "method", "title": "Samples (PCA)", "legend": legend, "files": files}


def correlation_panel(rd, style, out_dir, prefix):
    t = rd.table(f"{prefix}/qc/correlation")
    if t is None or "sample" not in t:
        return None
    pid = f"{prefix}_correlation"
    if not F._want(pid):
        return None
    M = t.set_index(t["sample"].astype(str)).drop(columns=["sample"])
    M.columns = [str(c) for c in M.columns]
    grp, levels = _design(rd, prefix)
    order = sorted(M.index, key=lambda s: (levels.index(grp[s]) if s in grp and grp[s] in levels else len(levels), s))
    M = M.loc[order, order]
    n = len(order)
    plt, (fig, ax) = F._fig(style, 0.9)
    vmin = float(np.floor(np.nanmin(M.to_numpy()) * 100) / 100)
    im = ax.imshow(M.to_numpy(float), cmap="viridis", vmin=vmin, vmax=1.0)
    ax.set_xticks(range(n), order, rotation=90, fontsize=F._pt(style, -1))
    ax.set_yticks(range(n), order, fontsize=F._pt(style, -1))
    cols = _colors(style, levels)
    for tl in list(ax.get_xticklabels()) + list(ax.get_yticklabels()):    # sample names in their group's colour
        g = grp.get(tl.get_text())
        if g is not None:
            tl.set_color(cols.get(g, "#555555"))
            tl.set_fontweight("bold")
    ax.spines[["top", "right", "left", "bottom"]].set_visible(False)
    cb = fig.colorbar(im, ax=ax, shrink=0.7)
    cb.set_label("Pearson r", fontsize=F._pt(style, -1))
    cb.ax.tick_params(labelsize=F._pt(style, -1))
    F._title(ax, (style["labels"] or {}).get(pid, {}), style)
    files = F._save(plt, fig, out_dir, pid)
    legend = (f"Sample-sample Pearson correlation ({'log-CPM of the expressed genes' if prefix == 'bulk' else 'log2 intensities, complete proteins'}), "
              f"samples ordered by group (names in the group colours). Stored table {prefix}/qc/correlation.")
    return {"id": pid, "kind": "method", "title": "Sample correlation", "legend": legend, "files": files}


def _expr(rd, prefix):
    t = rd.table("bulk/expr/logcpm" if prefix == "bulk" else "prot/expr/log2")
    if t is None:
        return None, None
    idc = "gene" if prefix == "bulk" else "protein"
    labc = "symbol" if prefix == "bulk" else "label"
    t = t.set_index(t[idc].astype(str))
    return t.drop(columns=[c for c in (idc, labc) if c in t.columns]), t[labc].astype(str) if labc in t else None


def heatmap_panel(rd, style, out_dir, prefix, noun, ylab, key, n=30):
    t = rd.table(f"{prefix}/de/{key}/table")
    E, labels = _expr(rd, prefix)
    if t is None or E is None:
        return None
    t = t[t["p"].notna()].nsmallest(n, "p")
    feats = [f for f in t["feature"].astype(str) if f in E.index]
    if len(feats) < 2:
        return None
    pid = f"{prefix}_heatmap_{clean_id_part(key)}"
    if not F._want(pid):
        return None
    grp, levels = _design(rd, prefix)
    samples = [s for s in E.columns if s in grp] or list(E.columns)
    samples = sorted(samples, key=lambda s: (levels.index(grp[s]) if s in grp and grp[s] in levels else 99, s))
    X = E.loc[feats, samples].to_numpy(float)
    with np.errstate(all="ignore"):
        Z = (X - np.nanmean(X, 1, keepdims=True)) / np.nanstd(X, 1, ddof=1, keepdims=True)
    lab = _label_col(t)
    names = dict(zip(t["feature"].astype(str), t[lab].astype(str)))
    plt, (fig, ax) = F._fig(style, max(0.6, 0.026 * len(feats) + 0.3))
    dmap = FS.PALETTES[style.get("diverging") or "rdbu"]["cmap"]           # the editor's diverging map (Colours)
    im = ax.imshow(np.clip(Z, -2.5, 2.5), cmap=dmap, vmin=-2.5, vmax=2.5, aspect="auto")
    F.PANEL_META[pid] = {**F.PANEL_META.get(pid, {}), "map": "diverging"}
    ax.set_yticks(range(len(feats)), [names.get(f, f) for f in feats], fontsize=F.MIN_PT,
                  style="italic" if prefix == "bulk" else "normal")
    ax.set_xticks(range(len(samples)), samples, rotation=90, fontsize=F._pt(style, -1))
    cols = _colors(style, levels)
    for tl in ax.get_xticklabels():                                         # sample names in their group's colour
        g = grp.get(tl.get_text())
        if g is not None:
            tl.set_color(cols.get(g, "#555555"))
            tl.set_fontweight("bold")
    ax.set_ylim(len(feats) - 0.5, -0.5)
    ax.spines[["top", "right", "left", "bottom"]].set_visible(False)
    cb = fig.colorbar(im, ax=ax, shrink=0.5)
    cb.set_label("z-score", fontsize=F._pt(style, -1))
    cb.ax.tick_params(labelsize=F._pt(style, -1))
    b, a_ = _bc(key)
    F._title(ax, (style["labels"] or {}).get(pid, {}), style)
    files = F._save(plt, fig, out_dir, pid)
    legend = (f"The {len(feats)} most significant {noun}s of {b} vs {a_}: {ylab} z-scored per row, samples grouped "
              f"(sample names coloured by group: {', '.join(levels)}). From {prefix}/de/{key}/table and the stored expression table.")
    return {"id": pid, "kind": "results", "title": f"Top {noun}s, {b} vs {a_}", "legend": legend, "files": files}


def genes_panel(rd, style, out_dir, prefix, noun, ylab, key, n=6):
    t = rd.table(f"{prefix}/de/{key}/table")
    E, _labels = _expr(rd, prefix)
    if t is None or E is None:
        return None
    a = rd.store.get(f"{prefix}/de/{key}/n_sig")
    fdr = float(re.search(r"FDR < ([\d.]+)", a.label).group(1)) if a is not None and "FDR <" in (a.label or "") else 0.05
    t = t[(t["fdr"] < fdr) & t["feature"].astype(str).isin(E.index)].nsmallest(n, "p")
    if t.empty:
        return None
    pid = f"{prefix}_genes_{clean_id_part(key)}"
    if not F._want(pid):
        return None
    grp, levels = _design(rd, prefix)
    cols = _colors(style, levels)
    k = len(t)
    ncol = min(3, k)
    nrow = math.ceil(k / ncol)
    plt = F._plt(style)
    w = F._width_in(style)
    fig, axes = plt.subplots(nrow, ncol, figsize=(w, w * 0.36 * nrow + 0.2), layout="constrained", squeeze=False)
    lab = _label_col(t)
    rng = np.random.default_rng(0)
    for ax, r in zip(axes.ravel(), t.itertuples()):
        f = str(r.feature)
        for i, g in enumerate(levels):
            ss = [s for s in E.columns if grp.get(s) == g]
            v = E.loc[f, ss].to_numpy(float)
            v = v[np.isfinite(v)]
            ax.scatter(i + rng.uniform(-0.15, 0.15, len(v)), v, s=12, color=cols[g], edgecolor="white",
                       linewidth=F.MIN_LW, zorder=3)
            if len(v):
                ax.hlines(v.mean(), i - 0.25, i + 0.25, color="black", lw=0.8)
        ax.set_xticks(range(len(levels)), levels, fontsize=F._pt(style, -1))
        ax.set_title(str(getattr(r, lab)), fontsize=F._pt(style), style="italic" if prefix == "bulk" else "normal")
        ax.set_xlim(-0.6, len(levels) - 0.4)
    for ax in axes.ravel()[k:]:
        ax.set_visible(False)
    for ax in axes[:, 0]:
        ax.set_ylabel(ylab)
    files = F._save(plt, fig, out_dir, pid)
    b, a_ = _bc(key)
    legend = (f"The {k} most significant {noun}s of {b} vs {a_} (BH FDR < {fdr:g}): {ylab} per sample (dots) and the "
              "group mean (line); the samples are the replicates. FDR and fold changes are in the stored table "
              f"{prefix}/de/{key}/table.")
    return {"id": pid, "kind": "results", "title": f"Top {noun}s per sample", "legend": legend, "files": files}


def gsea_panel(rd, style, out_dir, prefix):
    hit = None
    for aid, a in rd.store.items.items():
        m = re.match(rf"^{prefix}/gsea/([^/]+)/([^/]+)/running$", aid)
        if m and a.kind == "table":
            hit = (m.group(1), m.group(2), a)
            break
    if hit is None:
        return None
    key, sid, a = hit
    t = rd.table(a.id)
    if t is None or "running_es" not in t:
        return None
    setname = (a.provenance or {}).get("set") or sid
    N = int((a.provenance or {}).get("n_genes") or (t["position"].max() + 1))
    curve = t[~t["hit"].astype(bool)]
    hits = t[t["hit"].astype(bool)]["position"].to_numpy()
    pid = f"{prefix}_gsea_{clean_id_part(key)}"
    if not F._want(pid):
        return None
    plt = F._plt(style)
    w = F._width_in(style)
    fig, (a1, a2, a3) = plt.subplots(3, 1, figsize=(w, w * 0.75), layout="constrained", sharex=True,
                                     gridspec_kw={"height_ratios": [3, 0.6, 1.4]})
    a1.plot(curve["position"], curve["running_es"], color="#2E7D32", lw=1.0)
    a1.axhline(0, color="#888888", lw=F.MIN_LW)
    a1.set_ylabel("running ES")
    a2.vlines(hits, 0, 1, color="black", lw=0.4)
    a2.set_yticks([])
    a2.spines[["left"]].set_visible(False)
    a3.fill_between(curve["position"], curve["metric"], 0, color="#9E9E9E", lw=0)
    a3.set_ylabel("rank metric")
    a3.set_xlabel(f"rank in the ordered list ({N:,} genes)")
    a3.set_xlim(0, N)
    nes = rd.store.get(f"{prefix}/gsea/{key}/{sid}/nes")
    fdr = rd.store.get(f"{prefix}/gsea/{key}/{sid}/fdr")
    a1.set_title(f"{setname}" + (f"  NES {nes.value:.2f}" if nes is not None else "")
                 + (f", FDR {fdr.value:.2g}" if fdr is not None else ""), fontsize=F._pt(style))
    files = F._save(plt, fig, out_dir, pid)
    b, a_ = _bc(key)
    legend = (f"GSEA running enrichment score of {setname} along the genes ranked by the moderated statistic of {b} vs "
              f"{a_} (top: running score; middle: the set's genes; bottom: the ranking metric). NES and FDR are the "
              f"stored values {prefix}/gsea/{key}/{sid}/nes and fdr.")
    return {"id": pid, "kind": "results", "title": f"GSEA: {setname}", "legend": legend, "files": files}


def omics_panels(rd, style, out_dir):
    out = []
    for prefix, noun, ylab, _plural in ASSAYS:
        if not any(aid.startswith(prefix + "/") for aid in rd.store.items):
            continue
        for maker in (pca_panel, correlation_panel):
            p = maker(rd, style, out_dir, prefix)
            if p:
                out.append(p)
        for key in _contrasts(rd, prefix):
            for p in (volcano_panel(rd, style, out_dir, prefix, noun, key),
                      ma_panel(rd, style, out_dir, prefix, noun, ylab, key),
                      heatmap_panel(rd, style, out_dir, prefix, noun, ylab, key),
                      genes_panel(rd, style, out_dir, prefix, noun, ylab, key)):
                if p:
                    out.append(p)
        p = gsea_panel(rd, style, out_dir, prefix)
        if p:
            out.append(p)
    return out
