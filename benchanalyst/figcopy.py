"""Copying figures (the user's "support direct copy in the figures"): what the clipboard gets for a figure page or one
panel, and the table behind a panel for "Copy data".

The figure is the figure system's own rendering, never a new one: the editor's page exported exactly its journal width
(figures.export_page: SVG, and a PNG at 300 dpi), or a panel as it stands on that page (its cell, drawn at its width
with the edits: SVG and a 300 dpi PNG). The data are the stored values the panel draws, as tab-separated text that
pastes into Excel or Prism: the per-sample values with their group for a group comparison, else the stored table the
drawn chart type reads (the Kaplan-Meier curve, the Cox table, the growth summary, the doses ...). No number is made
here.

    copy_files(run_dir, panel=None, meta=None) -> {png, svg, width_mm, height_mm, dpi, name}   paths under the run
    panel_table(run_dir, pid, meta=None) -> (columns, rows, what) | None
    tsv(columns, rows) -> str
"""

import json
import math
import re
from pathlib import Path

from . import figures as F

DPI = 300


def _meta(run_dir, meta):
    return meta or json.loads((Path(run_dir) / F.OUT / "panels.json").read_text())


def _png_size_mm(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
            dpi = (im.info.get("dpi") or (DPI, DPI))[0] or DPI
        return round(w / dpi * 25.4, 1), round(h / dpi * 25.4, 1), round(float(dpi))
    except (OSError, ValueError):
        return None, None, DPI


def copy_files(run_dir, panel=None, meta=None):
    """The files to put on the clipboard: the whole page (panel None) or one panel as drawn on it. Paths are
    relative to the run folder. Raises ValueError when there is nothing to copy."""
    run_dir = Path(run_dir)
    meta = _meta(run_dir, meta)
    if not panel:
        r = F.export_page(run_dir, meta)
        files = r["files"]
        return {"png": f"{F.OUT}/{files['png']}", "svg": f"{F.OUT}/{files['svg']}", "dpi": DPI, "name": "figure",
                "width_mm": r["page"]["width_mm"], "height_mm": r["page"]["height_mm"], "panel": None}
    page = F.editor_page(run_dir, meta)
    cell = next((c for c in page["cells"] if c["id"] == panel), None)
    if cell is not None:                              # the panel as it stands on the page, at its own width
        rel = cell["rel"]
        png = run_dir / rel / f"{panel}.png"
        if not png.exists():
            raise ValueError(f"panel {panel} has no drawing at its page width yet")
        w, h, dpi = _png_size_mm(png)
        return {"png": f"{rel}/{panel}.png", "svg": f"{rel}/{panel}.svg", "dpi": dpi, "name": panel,
                "width_mm": cell["w_mm"], "height_mm": h, "panel": panel, "letter": cell.get("letter")}
    p = next((x for x in meta["panels"] if x["id"] == panel), None)
    if p is None or not (p.get("files") or {}).get("png"):
        raise ValueError(f"no panel {panel!r} in this analysis's figures")
    w, h, dpi = _png_size_mm(run_dir / p["files"]["png"])
    return {"png": p["files"]["png"], "svg": p["files"].get("svg"), "dpi": dpi, "name": panel, "width_mm": w,
            "height_mm": h, "panel": panel}


# ------------------------------------------------------------------ the table behind a panel
def _df(df, what):
    if df is None or df.empty:
        return None
    rows = [[None if (isinstance(v, float) and not math.isfinite(v)) else v for v in r] for r in df.itertuples(index=False)]
    return [str(c) for c in df.columns], rows, what


def panel_table(run_dir, pid, meta=None):
    """(columns, rows, what) of the stored values a panel draws, or None when it draws no table (an image, a blot)."""
    run_dir = Path(run_dir)
    meta = _meta(run_dir, meta)
    p = next((x for x in meta["panels"] if x["id"] == pid), None)
    chart = ((p or {}).get("meta") or {}).get("chart")
    rd = F.RunData(run_dir)
    style = meta.get("style") or F.load_style(run_dir)
    for spid, title, ylabel, values, vid in F.results_series(rd):          # a group comparison: one row per sample
        if spid != pid:
            continue
        gfield = F.group_field(rd, style)
        samples = [s for s in values if values[s] is not None]
        grp = F._groups(rd, samples, gfield) if gfield else {}
        rows = [[s, grp.get(s, "") if gfield else "", values[s], f"excluded: {rd.excluded[s]}" if s in rd.excluded else ""]
                for s in samples]
        return ["sample", gfield or "group", ylabel, "note"], rows, f"{title}, per sample (stored results {vid})"
    m = re.match(r"^survival_km_(.+)$", pid) or re.match(r"^survival_forest_(.+?)_([^_]+)$", pid)
    if m:
        from .figures_survival import endpoint_of
        ep = endpoint_of(rd, m.group(1))       # <endpoint>, or <dataset>/<endpoint> for a named dataset
        if chart == "forest" or pid.startswith("survival_forest_"):
            cox = sorted(a for a in rd.store.items if re.match(rf"^survival/{re.escape(ep)}/cox/[^/]+/table$", a))
            if chart in ("km", "cuminc") or not cox:
                return _df(rd.table(f"survival/{ep}/curve"), f"Kaplan–Meier curve of {ep} (stored table)")
            return _df(rd.table(cox[0]), f"Cox model of {ep} (stored table {cox[0]})")
        return _df(rd.table(f"survival/{ep}/curve"), f"Kaplan–Meier curve of {ep} (stored table survival/{ep}/curve)")
    m = re.match(r"^(tumour_growth|tumour_waterfall)(?:_(.+))?$", pid)
    if m:
        t = f"tumour/{m.group(2)}" if m.group(2) else "tumour"     # a named dataset's tables: tumour/<dataset>/...
        if chart == "waterfall" or (m.group(1) == "tumour_waterfall" and chart not in ("growth_mean", "spaghetti")):
            return _df(rd.table(f"{t}/waterfall"), f"Best response per animal (stored table {t}/waterfall)")
        if chart == "spaghetti":
            return _df(rd.table(f"{t}/growth/animals"), f"Tumour volume per animal (stored table {t}/growth/animals)")
        return _df(rd.table(f"{t}/growth/summary"), f"Tumour volume per group (stored table {t}/growth/summary)")
    m = re.match(r"^plate_(dr|drt|forest)_(.+)$", pid)
    if m:
        plate = next((x for x in sorted({a.split("/")[1] for a in rd.store.items if a.startswith("plate/")})
                      if F.clean_id_part(x) == m.group(2)), m.group(2))
        comps = sorted({a.split("/")[2] for a in rd.store.items if a.startswith(f"plate/{plate}/") and a.endswith("/doses")})
        if chart == "ic50" or (m.group(1) == "forest" and chart != "curve"):
            from .figpanels import _ic50s
            rows = [[r["compound"], r["what"], r["value"], r["lo"], r["hi"], r["unit"]] for r in _ic50s(rd, plate, comps)]
            return ["compound", "measure", "value", "ci_low", "ci_high", "unit"], rows, f"{plate}: stored IC50s with 95% CIs"
        frames = []
        for c in comps:
            t = rd.table(f"plate/{plate}/{c}/doses")
            if t is not None and not t.empty:
                frames.append(t.assign(compound=c)[["compound", *[k for k in t.columns]]])
        if frames:
            import pandas as pd
            return _df(pd.concat(frames, ignore_index=True), f"{plate}: response per dose (stored tables plate/{plate}/<compound>/doses)")
        return None
    if pid.startswith("scrna_"):
        view = chart or {"scrna_umap": "embedding", "scrna_dotplot": "dotplot", "scrna_composition": "composition"}.get(pid)
        aid = {"embedding": "scrna/annotation/umap", "dotplot": "scrna/annotation/dotplot",
               "composition": "scrna/annotation/proportions"}.get(view)
        return _df(rd.table(aid), f"stored table {aid}") if aid else None
    if pid == "qpcr_genes":
        cols, rows = ["sample", "target", "fold_change"], []
        for _p, _t, _y, vals, vid in F.results_series(rd):
            mm = re.match(r"^qpcr/([^/]+)/\{sample\}/fold_change$", vid or "")
            if mm:
                rows += [[s, mm.group(1), v] for s, v in vals.items() if v is not None]
        return (cols, rows, "fold change per sample and target (stored results qpcr/<target>/<sample>/fold_change)") if rows else None
    m = re.match(r"^elisa_curve_(.+)$", pid)
    if m:
        return _df(rd.table(f"elisa/{m.group(1)}/standards"), f"standards of {m.group(1)} (stored table)")
    if pid.startswith("flow_"):                     # gating plots: every stored % of parent per sample and population
        rows = []
        for aid, a in sorted(rd.store.items.items()):
            mm = re.match(r"^flow/([^/]+)/([^/]+)/pct_of_parent$", aid)
            if mm and a.kind == "number" and mm.group(1) != "metric":
                rows.append([mm.group(1), mm.group(2), a.value])
        return (["sample", "population", "pct_of_parent"], rows, "% of parent per sample and gate (stored results)") if rows else None
    return None


def tsv(columns, rows):
    """Tab-separated text with a header row; numbers written in full (no rounding), blanks for missing values."""
    def cell(v):
        if v is None:
            return ""
        if isinstance(v, float):
            return repr(v) if math.isfinite(v) else ""
        return str(v).replace("\t", " ").replace("\n", " ")
    return "\n".join(["\t".join(map(cell, columns))] + ["\t".join(cell(v) for v in r) for r in rows]) + "\n"
