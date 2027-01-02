"""Final figures: publication panels for a finished analysis, with a legend for each, editable from the app.

Everything is drawn from what the run stored (artifacts, tables, recipe), so a figure shows exactly the reported
numbers. Two kinds of panel:

- results panels: each reported per-sample value (flow metrics, ELISA concentrations, IHC densities, scRNA cell-type
  proportions, and any assay that registers a results table) by group, as individual samples with the group mean and
  an error bar, and the stored test (compare_groups) printed on the panel;
- method panels: the flow gating strategy with the final cuts, the ELISA standard curve with its quantifiable range,
  scRNA composition per sample, IHC density per group.

A style (final_figures/style.json) holds what the scientist changed in the app: palette, group order, titles and axis
labels per panel, which panels to include, error bar (sd, sem, ci95), points on/off, width and font size. Each panel
is written as SVG, PDF and PNG under final_figures/, with panels.json (titles, legends, files) and LEGENDS.md.

The Figures editor's edits (figedits.py, final_figures/figure_edits.json) are applied to every panel as it is saved:
texts and sizes, annotations, series colours, the panel order and letters. Each text and data mark gets a stable id
(its SVG id), listed per panel in panels.json ("elements"), with a fingerprint of the plotted numbers ("data_sig")
that no edit can change.

    build(run_dir, style=None) -> {"panels": [...], "style": {...}, "groups": {...}}
"""

import hashlib
import json
import math
import re
import threading
from pathlib import Path

import numpy as np
import pandas as pd

from . import figstyle as FS
from . import palettes as PL
from .artifacts import ArtifactStore, clean_id_part

# categorical palettes (figstyle.PALETTES): grey control and soft accents ("journal", the default), Okabe-Ito ("colorblind"), Tol bright / vibrant / muted ("muted"
# is now Tol muted, not seaborn's) / high-contrast, grey + one accent, greyscale, and NPG (flagged: not CVD-safe)
PALETTES = {k: list(v["colors"]) for k, v in FS.PALETTES.items() if v["kind"] == "categorical"}
PALETTES["default"] = list(FS.PALETTES["colorblind"]["colors"])     # a key earlier versions saved
DEFAULT_STYLE = {"palette": "journal", "group_order": [], "labels": {}, "exclude_panels": [], "error": "sd",
                 "show_points": True, "width_mm": 85, "font_size": None, "group_field": None, "journal": "single",
                 "brackets": "all", "p_format": "p", "composite_cols": 2, "preset": None, "show_ns": False}
# journal column widths (mm): a panel is drawn at its final printed size, so fonts print at the size chosen
JOURNAL_WIDTHS = {"single": 85, "onehalf": 114, "double": 174, "custom": None}
JOURNAL_NAMES = {"single": "single column (85 mm)", "onehalf": "1.5 columns (114 mm)", "double": "double column "
                 "(174 mm)", "custom": "custom width"}
BRACKETS = ("significant", "all", "none")
ERROR_NAMES = {"sd": "SD", "sem": "SEM", "ci95": "95% CI"}
OUT = "final_figures"
# type: Arial where installed, else the metric-compatible Helvetica / Liberation Sans, else matplotlib's DejaVu Sans;
# text stays text (SVG) and TrueType (PDF) so a journal or an editor can restyle it
FONT_FAMILY = ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"]
MIN_PT = 6.0                    # smallest text at the printed size (Cell Press 6 pt; Nature 5-7 pt)
MIN_LW = 0.5                    # thinnest line (pt)
TOTAL_PROTEIN = ("total_protein", "totalprotein", "tp", "revert")
SUP = 0.7                       # matplotlib's mathtext superscript size relative to its text
MAKERS = 2                      # the panel makers' version: panels drawn by an older one are redrawn (web.py)


def _read_json(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def load_style(run_dir):
    """The saved style with its journal preset resolved: preset (style.json, else the lab's figures.journal setting,
    else Cell Press), the panel width from the preset's column and the font size from the preset's default text."""
    st = dict(DEFAULT_STYLE)
    saved = _read_json(Path(run_dir) / OUT / "style.json", {}) or {}
    st.update(saved)
    lab = FS.lab_settings(run_dir)
    if "show_ns" not in saved:                      # the lab's figures.show_ns setting, unless the figure says
        st["show_ns"] = bool(lab.get("figures.show_ns", False))
    for k in ("palette", "error"):                  # the lab's figures.palette / figures.error, unless the figure says
        if k not in saved and lab.get(f"figures.{k}"):
            st[k] = lab[f"figures.{k}"]
    st["show_as_default"] = lab.get("figures.show_as") if lab.get("figures.show_as") in FS.FORMS else None
    return resolve_preset(st, st.get("preset") or FS.default_preset(run_dir))


def resolve_preset(st, key):
    """The style drawn under a journal preset: its column width, its text size (the style's own, kept within the
    preset's minimum and maximum) and its smallest text."""
    p = FS.preset(key)
    lo, de, hi = FS.text_limits(p)
    st = dict(st)
    st["preset"] = p["key"]
    if st.get("journal") in FS.COLUMN_KEYS:
        st["width_mm"] = FS.column_width(p, st["journal"])
    asked = st.get("font_size")
    fs = float(asked) if asked else de
    st["font_size_asked"] = fs
    st["font_size"] = min(max(fs, lo), hi)
    st["text_min"] = max(lo, MIN_PT)                 # never under the app's 6 pt, nor under the journal's minimum
    st["letter_case"] = p["letter"].get("case")
    return st


def palette_of(style):
    """The colours series are drawn in: the style's palette, with the editor's colour changes in their slots."""
    return list(style.get("palette_colors") or FS.palette_colors(style.get("palette")))


def base_palette(style):
    """The style's palette without the editor's series colours: for colours that do not stand for a group or a sample
    (cell types, reference genes, standards, band bars)."""
    return FS.palette_colors(style.get("palette"))


def save_style(run_dir, style):
    st = dict(DEFAULT_STYLE)
    for k, v in (style or {}).items():
        if k in DEFAULT_STYLE:
            st[k] = v
    if st["palette"] not in PALETTES:
        raise ValueError(f"palette must be one of {sorted(PALETTES)}")
    if st["error"] not in ERROR_NAMES:
        raise ValueError("error must be sd, sem or ci95")
    if st["journal"] not in JOURNAL_WIDTHS:
        raise ValueError(f"journal must be one of {sorted(JOURNAL_WIDTHS)}")
    if st.get("preset") not in (None, *FS.JOURNALS):
        raise ValueError(f"preset must be one of {', '.join(FS.JOURNAL_ORDER)}")
    if "width_mm" in (style or {}) and "journal" not in (style or {}):
        st["journal"] = "custom"           # a width typed by hand is a custom width
    if JOURNAL_WIDTHS[st["journal"]]:
        st["width_mm"] = FS.column_width(FS.preset(st.get("preset") or FS.default_preset(run_dir)), st["journal"])
    if st["brackets"] not in BRACKETS:
        raise ValueError(f"brackets must be one of {BRACKETS}")
    if st["p_format"] not in ("p", "stars"):
        raise ValueError("p_format must be p or stars")
    st["composite_cols"] = int(min(max(int(st["composite_cols"]), 1), 4))
    st["width_mm"] = float(min(max(float(st["width_mm"]), 40), 300))
    st["font_size"] = None if st.get("font_size") in (None, "") else float(min(max(float(st["font_size"]), MIN_PT), 24))
    st["show_ns"] = bool(st.get("show_ns"))
    d = Path(run_dir) / OUT
    d.mkdir(parents=True, exist_ok=True)
    (d / "style.json").write_text(json.dumps(st, indent=1))
    return st


# ------------------------------------------------------------------ data from the run
class RunData:
    def __init__(self, run_dir):
        self.dir = Path(run_dir)
        self.store = ArtifactStore.load(self.dir)
        self.recipe = _read_json(self.dir / "recipe.json", {}) or {}
        self.meta = _read_json(self.dir / "meta.json", {}) or {}
        self.excluded = self.recipe.get("excluded") or {}
        self.conditions = {s: c for s, c in (self.recipe.get("conditions") or {}).items()}

    def table(self, aid):
        a = self.store.get(aid)
        if a is None or a.kind != "table" or not a.path or not (self.dir / a.path).exists():
            return None
        return pd.read_csv(self.dir / a.path)

    def numbers(self, prefix):
        return {a.id: a for a in self.store.items.values() if a.kind == "number" and a.id.startswith(prefix)}

    def stats(self):
        """compare_groups results: [{name, value_id, test, p, group_field}]."""
        out = []
        for a in self.store.items.values():
            m = re.match(r"^stats/([^/]+)/test$", a.id)
            if a.kind == "text" and m:
                prov = a.provenance or {}
                p = self.store.get(f"stats/{m.group(1)}/p")
                out.append({"name": m.group(1), "value_id": prov.get("value_id"), "test": a.value,
                            "design": prov.get("design"), "subject_field": prov.get("subject_field"),
                            "p": p.value if p is not None else None, "group_field": prov.get("group_field"),
                            "p_id": f"stats/{m.group(1)}/p", "pairs": self._pairs(m.group(1), p),
                            "groups": [x.label[5:] for x in self.store.items.values()       # the test's order
                                       if x.id.startswith(f"stats/{m.group(1)}/n/") and x.label.startswith("n in ")]})
        return out

    def _pairs(self, name, p):
        """Two-group comparisons a bracket can show: [(group_b, group_a, p, p_id)]: the two-group or paired test
        itself, or each Tukey pairwise comparison (adjusted p) after an ANOVA."""
        base = f"stats/{name}"
        out = []
        diff = self.store.get(f"{base}/difference")
        if diff is not None and p is not None:
            m = re.search(r"\((.+) - (.+)\)$", diff.label or "")
            if m:
                out.append((m.group(1), m.group(2), p.value, f"{base}/p"))
        for a in self.store.items.values():
            if a.kind == "number" and a.id.startswith(f"{base}/pairwise/") and a.id.endswith("/p_adj"):
                m = re.search(r"\((.+) - (.+)\)$", a.label or "")
                if m:
                    out.append((m.group(1), m.group(2), a.value, a.id))
        return out


def group_field(rd, style):
    if style.get("group_field"):
        return style["group_field"]
    for st in rd.stats():
        if st.get("group_field"):
            return st["group_field"]
    fields = {}
    for c in rd.conditions.values():
        for k, v in c.items():
            if k in ("subject", "sample", "animal", "donor"):
                continue
            fields.setdefault(k, set()).add(str(v))
    for k, vals in fields.items():
        if 1 < len(vals) < max(2, len(rd.conditions)):
            return k
    return None


def _groups(rd, samples, field):
    if not field:
        return {s: s for s in samples}
    return {s: str((rd.conditions.get(s) or {}).get(field, "unassigned")) for s in samples}


CONTROL_WORDS = re.compile(r"^(wt|wild[ -]?type|control|ctrl|ctl|vehicle|veh|untreated|mock|naive|sham|baseline|pbs|"
                           r"dmso|scrambled|si-?ctrl|si-?control|nt|non-?targeting)$", re.I)


def group_sort(groups):
    """Groups in the order a figure shows them when nobody set one: controls first (so they get Okabe-Ito's black,
    research §3.3 "controls in grey or black"), then the rest by name."""
    return sorted(groups, key=lambda g: (not CONTROL_WORDS.match(str(g).strip()), str(g)))


def series_order(rd, style):
    """The series that own a palette colour, in palette order, as results_panel colours them: the groups (the
    scientist's order, then the test's, then the rest sorted) when groups are recorded, else the samples by name.
    Returns (order, {sample: group}, group field)."""
    series = results_series(rd)
    samples = sorted({s for _, _, _, vals, _ in series for s in vals if s not in rd.excluded}) or sorted(rd.conditions)
    gfield = group_field(rd, style)
    grp = _groups(rd, samples, gfield)
    vid = series[0][4] if series else None
    test = next((t for t in rd.stats() if vid and t["value_id"] == vid), None)
    # the scientist's order; else the test's groups with controls first (so a control keeps the palette's first colour,
    # black or grey, whatever order the test listed them in)
    pref = list(style.get("group_order") or []) or (group_sort(test["groups"]) if test else [])
    order = [g for g in pref if g in set(grp.values())] + group_sort(set(grp.values()) - set(pref))
    return order, grp, gfield


def edited_palette(rd, style, edits):
    """The style's palette (or the editor's palette preset) with the editor's colour changes ({series name: hex}) put
    in those series' slots."""
    pal = FS.palette_colors((edits or {}).get("palette") or style.get("palette"))
    colors = (edits or {}).get("colors") or {}
    if not colors:
        return pal, None
    order = series_order(rd, style)[0]
    for name, c in colors.items():
        if name in order:
            pal[order.index(name) % len(pal)] = c
    return pal, order


# ------------------------------------------------------------------ readable names
def pretty(name, known=()):
    """A stored metric name as a person would write it: pct_cd4_of_live -> 'CD4 (% of live)'. known: names as
    the analysis wrote them (gates, populations), whose case is kept (pct_t_of_live with a gate 'T' -> 'T')."""
    global _KNOWN
    _KNOWN = {k.lower(): k for k in known}
    n = str(name)
    m = re.match(r"^pct_(.+)_of_(.+)$", n)
    if m:
        return f"{_words(m.group(1))} (% of {_words(m.group(2))})"
    m = re.match(r"^(mfi|median|mean|count|density|ratio)_(.+)$", n, re.I)
    if m:
        head = {"mfi": "MFI", "count": "count", "density": "density", "ratio": "ratio", "median": "median",
                "mean": "mean"}[m.group(1).lower()]
        return f"{_words(m.group(2))} {head}" if head in ("MFI", "count", "density") else f"{head} {_words(m.group(2))}"
    m = re.match(r"^(.+)_pct$", n)
    if m:
        return f"{_words(m.group(1))} (%)"
    return _words(n)


_KNOWN = {}


def _words(s):
    """Underscores to spaces; marker-like tokens (cd4, il6, fitc, gapdh) upper-cased; plus/minus kept."""
    out = []
    if str(s).lower() in _KNOWN:
        return _KNOWN[str(s).lower()]
    for w in re.split(r"[_\s]+", str(s)):
        if not w:
            continue
        if w.lower() in _KNOWN:
            out.append(_KNOWN[w.lower()])
        elif re.fullmatch(r"(cd|il|ifn|tnf|hla|ki|foxp|ccr|cxcr|pd)\d*[a-z]?\d*[+-]?", w, re.I) or \
                re.fullmatch(r"[a-z]{2,5}\d{1,3}[a-z]?[+-]?", w, re.I) and any(ch.isdigit() for ch in w):
            w = w.upper().replace("IFNG", "IFNγ")
            out.append("Ki" + w[2:] if w.startswith("KI") else w)
        elif w.lower() in ("fitc", "pe", "apc", "bv421", "dapi", "gfp", "rfp", "mfi", "od", "ic50", "ec50", "elisa"):
            out.append(w.upper())
        elif w.lower() in ("pos", "positive"):
            out.append("+")
        elif w.lower() in ("neg", "negative"):
            out.append("−")
        else:
            out.append(w)
    s = " ".join(out)
    return re.sub(r" ([+−])(?= |$)", r"\1", s)


_CONC = {"m": "M", "mm": "mM", "um": "µM", "μm": "µM", "µm": "µM", "nm": "nM", "pm": "pM", "fm": "fM"}


def unit_text(u, conc=False):
    """A unit as printed: uM -> µM, ug/ml -> µg/mL, ul -> µL, um2 -> µm². conc: a dose or concentration, where a
    lower-case molar unit ('nm', 'um') means nM / µM rather than nanometres / micrometres."""
    if u is None:
        return ""
    s = str(u).strip()
    if not s:
        return ""
    if conc and s.lower() in _CONC:
        return _CONC[s.lower()]
    s = re.sub(r"(?<![A-Za-z])[uμ](?=(M|g|L|l|m|mol|s)(?![a-z]))", "µ", s)    # micro sign (U+00B5)
    s = re.sub(r"(?<![A-Za-z])([µnmpfk]?)l(?![a-z])", r"\1L", s)           # litres: mL, µL, L
    s = re.sub(r"(?<=[µnmc]m)\^?2(?!\d)", "²", s)
    s = re.sub(r"(?<=[µnmc]m)\^?3(?!\d)", "³", s)
    return s.replace("deg C", "°C").replace("degC", "°C")


def _known_names(rd):
    """{lower-case name: name as the analysis wrote it} for channels, markers, blot targets and gates recorded in
    the recipe, so ids stored in lower case ('gfp', 'pakt') are printed as loaded ('GFP', 'pAKT')."""
    out = {}

    def add(v):
        if isinstance(v, str) and v.strip() and not v.strip().isdigit() and len(v) <= 40:
            out.setdefault(v.strip().lower(), v.strip())
        elif isinstance(v, (list, tuple)):
            for x in v:
                add(x)
        elif isinstance(v, dict):
            for x in v.values():
                add(x)
    for assay in (rd.recipe.get("assays") or {}).values():
        for o in (assay or {}).get("ops") or []:
            if isinstance(o, dict):
                for k in ("channel", "channels", "markers", "marker", "readout", "target", "loading", "channel_names",
                          "stains"):
                    add(o.get(k))
    flow = rd.recipe.get("flow") or {}
    add(list((flow.get("gates") or {})))
    add([o.get("name") for o in (flow.get("ops") or []) if isinstance(o, dict)])
    return out


def _disp(rd, name):
    """A channel, marker or target as loaded ('gfp' -> 'GFP'); readable words when the recipe does not name it."""
    known = _known_names(rd)
    s = str(name)
    return known.get(s.lower()) or pretty(s, list(known.values()))


# ------------------------------------------------------------------ panels: what to draw
def results_series(rd):
    """[(panel_id, title, ylabel, {sample: value}, value_id_pattern)] for every reported per-sample value."""
    out = []
    # flow metrics
    mets = {}
    for aid, a in rd.numbers("flow/metric/").items():
        _, _, name, sample = aid.split("/", 3)
        mets.setdefault(name, {})[sample] = a
    for name, vals in sorted(mets.items()):
        unit = next(iter(vals.values())).unit
        known = [g for g in ((rd.recipe.get("flow") or {}).get("gates") or {})] + \
            [o.get("name") for o in ((rd.recipe.get("flow") or {}).get("ops") or []) if isinstance(o, dict) and o.get("name")]
        nice = pretty(name, known)
        ylab = nice if unit in ("%", "percent") and name.startswith("pct_") else f"{nice}{f' ({unit_text(unit)})' if unit else ''}"
        out.append((f"flow_{name}", nice, ylab,
                    {s: a.value for s, a in vals.items()}, f"flow/metric/{name}/{{sample}}"))
    # ELISA concentrations per plate
    for name in sorted((rd.recipe.get("plates") or {})):
        t = rd.table(f"elisa/{clean_id_part(name)}/samples")
        if t is not None and "conc" in t:
            t = t[pd.to_numeric(t["conc"], errors="coerce").notna()]
            units = unit_text((rd.recipe["plates"][name] or {}).get("units", ""), conc=True)
            out.append((f"elisa_{name}", f"{name} concentration", f"concentration ({units})" if units else "concentration",
                        dict(zip(t["sample"].astype(str), t["conc"].astype(float))), f"elisa/{clean_id_part(name)}/{{sample}}/conc"))
    # IHC per-sample densities
    t = rd.table("ihc/samples")
    if t is not None and "sample" in t:
        known = list(_known_names(rd).values())
        for col in t.columns:
            if col.endswith("_density_per_mm2") and not col.startswith(("nuclei", "cells")) and t[col].notna().any() \
                    and f"{col[:-len('_density_per_mm2')]}_pct_of_cells" not in t.columns:   # fluorescence: % of cells instead
                pop = col[:-len("_density_per_mm2")]
                nice = pretty(pop, known)
                out.append((f"ihc_{pop}", f"{nice} density", f"{nice} density (cells/mm²)",
                            dict(zip(t["sample"].astype(str), t[col].astype(float))), f"ihc/sample/{{sample}}/{pop}/density_per_mm2"))
            elif col.endswith("_pct_of_cells") and t[col].notna().any():
                pop = col[:-len("_pct_of_cells")]
                nice = pretty(pop, known)
                out.append((f"ihc_{pop}_pct", f"{nice} (% of cells)", f"{nice} (% of cells)",
                            dict(zip(t["sample"].astype(str), t[col].astype(float))), f"ihc/sample/{{sample}}/{pop}/pct_of_cells"))
            elif col.endswith("_nuc_cyto_ratio") and t[col].notna().any():
                ch = col[:-len("_nuc_cyto_ratio")]
                nice = _disp(rd, ch)
                out.append((f"ihc_{clean_id_part(ch)}_transloc", f"{nice} nuclear/cytoplasmic ratio",
                            f"{nice} nuclear / cytoplasmic ratio", dict(zip(t["sample"].astype(str), t[col].astype(float))),
                            f"ihc/sample/{{sample}}/{ch}/nuc_cyto_ratio"))
    # fluorescence colocalization per sample
    co = {}
    for aid, a in rd.numbers("ihc/sample/").items():
        m = re.match(r"^ihc/sample/([^/]+)/coloc/([^/]+)/pearson$", aid)
        if m:
            co.setdefault(m.group(2), {})[m.group(1)] = a.value
    for pair, vals in sorted(co.items()):
        out.append((f"ihc_coloc_{clean_id_part(pair)}", f"{pair.replace('_', ' / ')} colocalization",
                    "Pearson's r", vals, f"ihc/sample/{{sample}}/coloc/{pair}/pearson"))
    # scRNA: the most abundant cell types, % of cells per sample
    t = rd.table("scrna/annotation/proportions")
    if t is not None and {"sample", "cell_type", "pct_of_cells"} <= set(t.columns):
        top = t.groupby("cell_type")["pct_of_cells"].mean().sort_values(ascending=False).index[:4]
        for ct in top:
            sub = t[t.cell_type == ct]
            out.append((f"scrna_{clean_id_part(ct)}", f"{ct}", f"{ct} (% of cells)",
                        dict(zip(sub["sample"].astype(str), sub["pct_of_cells"].astype(float))),
                        f"scrna/{{sample}}/{clean_id_part(ct)}/pct_of_cells"))
    # western blot: target / loading control per lane, relative to the control lanes, one series per blot and target
    wb = {}
    for aid, a in rd.numbers("wb/").items():
        parts = aid.split("/")
        if len(parts) == 5 and parts[4] == "normalized":
            wb.setdefault((parts[1], parts[3]), {})[parts[2]] = a.value
    loading = {}
    for o in ((rd.recipe.get("assays") or {}).get("westernblot") or {}).get("ops") or []:
        if isinstance(o, dict) and o.get("op") == "normalize":
            lo = str(o.get("loading", ""))
            loading[(str(o.get("target_blot")), clean_id_part(str(o.get("target", "")).lower()))] = \
                "total protein" if clean_id_part(lo.lower()) in TOTAL_PROTEIN else lo
    for (blot, target), vals in sorted(wb.items()):
        nice = _disp(rd, target)
        out.append((f"wb_{clean_id_part(blot)}_{clean_id_part(target)}", f"{nice} ({blot})",
                    f"{nice} / {loading.get((blot, target)) or 'loading control'} (relative to control)", vals,
                    f"wb/{blot}/{{sample}}/{target}/normalized"))
    # qPCR fold changes per target
    fcs = {}
    for aid, a in rd.numbers("qpcr/").items():
        m = re.match(r"^qpcr/([^/]+)/([^/]+)/fold_change$", aid)
        if m and m.group(2) != "group":
            fcs.setdefault(m.group(1), {})[m.group(2)] = a.value
    for target, vals in sorted(fcs.items()):
        out.append((f"qpcr_{clean_id_part(target)}", f"{target} expression", f"{target} fold change (2^−ΔΔCt)",
                    vals, f"qpcr/{target}/{{sample}}/fold_change"))
    # multiplex immunoassays: each analyte's in-range concentrations (figures_multiplex.results_series)
    if rd.store.get("mplex/samples_long") is not None:
        from .figures_multiplex import results_series as mx_series
        out += mx_series(rd)
    # other assays: a module may store a long table <assay>/figure_data with sample, measure, value[, unit, value_id]
    # (value_id: the per-sample artifact pattern with {sample}, so the series is cited and can be tested; the measures
    # keep the table's order, the first being the assay's main result)
    for a in rd.store.items.values():
        if a.kind == "table" and a.id.endswith("/figure_data"):
            fd = rd.table(a.id)
            if fd is None or not {"sample", "measure", "value"} <= set(fd.columns):
                continue
            for meas, sub in fd.groupby("measure", sort=False):
                unit = unit_text(sub["unit"].iloc[0]) if "unit" in sub and pd.notna(sub["unit"].iloc[0]) else ""
                vid = str(sub["value_id"].iloc[0]) if "value_id" in sub and pd.notna(sub["value_id"].iloc[0]) else None
                out.append((f"{a.id.split('/')[0]}_{clean_id_part(meas)}", str(meas), f"{meas}{f' ({unit})' if unit else ''}",
                            dict(zip(sub["sample"].astype(str), sub["value"].astype(float))), vid))
    return out


def _err(vals, kind):
    v = np.asarray(vals, float)
    if len(v) < 2:
        return 0.0
    sd = float(np.std(v, ddof=1))
    if kind == "sd":
        return sd
    if kind == "sem":
        return sd / math.sqrt(len(v))
    from scipy import stats as ss
    return float(ss.t.ppf(0.975, len(v) - 1) * sd / math.sqrt(len(v)))


def _fmt_p(p):
    """Exact P, as journals ask (P = 0.0028; P < 0.0001)."""
    return FS.fmt_p(p)


def _stars(p):
    return FS.fmt_p(p, stars=True)


STAR_KEY = FS.STAR_KEY


def _brackets(ax, pairs, order, top, style):
    """Draw a bracket with its exact P (or stars) over each pair of groups; returns the pairs drawn. brackets 'all'
    (the default) draws every tested pair with its P; with stars, a pair over 0.05 is drawn ("ns") only when show_ns
    asks for it."""
    pos = {g: i for i, g in enumerate(order)}
    stars = style.get("p_format") == "stars"
    keep = [(b, a, p, pid) for b, a, p, pid in pairs if a in pos and b in pos and p is not None and np.isfinite(p)
            and (p < 0.05 or (style["brackets"] == "all" and (not stars or style.get("show_ns"))))]
    keep.sort(key=lambda x: (abs(pos[x[0]] - pos[x[1]]), min(pos[x[0]], pos[x[1]])))
    if not keep:
        return []
    log = ax.get_yscale() == "log"
    f, finv = (np.log2, lambda v: 2.0 ** v) if log else ((lambda v: v), (lambda v: v))
    lo, hi = ax.get_ylim()
    lo_t, top_t = f(lo), f(top)
    span = (max(f(hi), top_t) - lo_t) or 1.0
    step, h = 0.09 * span, 0.025 * span
    levels = []                                     # bracket levels: [(x0, x1)] already used on that level
    for b, a, p, pid in keep:
        x0, x1 = sorted((pos[a], pos[b]))
        lvl = next((k for k, used in enumerate(levels) if all(x1 < u0 or x0 > u1 for u0, u1 in used)), len(levels))
        if lvl == len(levels):
            levels.append([])
        levels[lvl].append((x0 + 0.08, x1 - 0.08))
        y = top_t + step * (lvl + 0.6)
        if style.get("bracket_ends") == "none":      # a plain line over the pair (the example figures' look)
            ax.plot([x0 + 0.08, x1 - 0.08], [finv(y + h), finv(y + h)], color="black", linewidth=0.75)
        else:
            ax.plot([x0 + 0.08, x0 + 0.08, x1 - 0.08, x1 - 0.08], [finv(y), finv(y + h), finv(y + h), finv(y)],
                    color="black", linewidth=MIN_LW)
        lab = _stars(p) if stars else _fmt_p(p)
        if lab == "ns":
            lab = style.get("ns_text") or "ns"
        ax.text((x0 + x1) / 2, finv(y + h * 1.2), lab, ha="center", va="bottom", fontsize=_pt(style, -1))
    ax.set_ylim(lo, finv(top_t + step * (len(levels) + 0.9)))
    return keep


# ------------------------------------------------------------------ drawing
def _pt(style, d=0):
    """A text size d points from the style's font size, never under MIN_PT (nor the journal preset's minimum) at the
    printed size."""
    return max(float(style.get("text_min") or MIN_PT), float(style.get("font_size") or 7.0) + d)


def _sup_pt(style, d=0):
    """The size of a label holding a mathtext superscript, so the superscript itself prints at MIN_PT or more."""
    return max(_pt(style, d), math.ceil(MIN_PT / SUP * 10) / 10)


def pub_rc(style):
    """The rcParams of every final figure: the font, text sizes, line widths, vector text."""
    fs = float(style.get("font_size") or 7.0)
    return {"font.family": "sans-serif", "font.sans-serif": FONT_FAMILY, "font.size": fs,
            "axes.titlesize": fs, "axes.labelsize": fs, "figure.titlesize": fs,
            "xtick.labelsize": _pt(style, -1), "ytick.labelsize": _pt(style, -1), "legend.fontsize": _pt(style, -1),
            "legend.title_fontsize": _pt(style, -1), "legend.frameon": False, "legend.handlelength": 1.6,
            "mathtext.fontset": "custom", "mathtext.rm": "sans", "mathtext.it": "sans:italic",
            "mathtext.bf": "sans:bold", "mathtext.sf": "sans", "axes.unicode_minus": True,
            "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 0.6, "axes.titlepad": 4,
            "xtick.major.width": 0.6, "ytick.major.width": 0.6, "xtick.minor.width": MIN_LW,
            "ytick.minor.width": MIN_LW, "xtick.major.size": 2.5, "ytick.major.size": 2.5, "xtick.minor.size": 1.5,
            "ytick.minor.size": 1.5, "xtick.major.pad": 2, "ytick.major.pad": 2, "axes.labelpad": 2.5,
            "lines.linewidth": 0.8, "patch.linewidth": MIN_LW, "hatch.linewidth": MIN_LW,
            "errorbar.capsize": 2, "lines.markersize": 3.5, "lines.markeredgewidth": MIN_LW,
            "svg.fonttype": "none", "pdf.fonttype": 42, "ps.fonttype": 42, "savefig.dpi": 300,
            "figure.constrained_layout.h_pad": 0.03, "figure.constrained_layout.w_pad": 0.03}


def _plt(style):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update(pub_rc(style))
    register_maps()
    return plt


def _width_in(style):
    return float(style["width_mm"]) / 25.4


def _fig(style, h_ratio=0.8):
    plt = _plt(style)
    w = _width_in(style)
    return plt, plt.subplots(figsize=(w, w * h_ratio), layout="constrained")


FIT_PROBLEMS = {}               # panel id -> text that would not fit at the journal width (empty when all fits)
ELEMENTS = {}                   # panel id -> its texts and data marks with their ids (the editor's catalogue)
DATA_SIG = {}                   # panel id -> fingerprint of the plotted numbers (no edit changes it)
_CTX = {"edits": None, "only": None, "cache": {}}   # the edit set build() applies; the panels wanted (None: all)
_BUILD_LOCK = threading.RLock()  # one drawing at a time: pyplot and the tables above are shared
PANEL_META = {}                 # panel id -> what a maker reports about its own panel (figure-check rows, forms)


def _want(pid):
    """Is this panel wanted in the drawing being made (editor cells draw only the panels on the page)?"""
    only = _CTX.get("only")
    return only is None or pid in only


def _edits():
    return _CTX.get("edits") or {}


def _legend_names(leg, prefix, j, out):
    taken = set()
    from .figedits import slug
    for t in leg.get_texts():
        if t.get_text():
            s = slug(t.get_text(), taken)
            taken.add(s)
            out[f"{prefix}-legend{j}-{s}"] = t
    tt = leg.get_title()
    if tt is not None and tt.get_text():
        out[f"{prefix}-legendtitle{j}"] = tt


def _named_texts(fig):
    """{element id: Text} for a panel's titles, axis labels, legend entries and labels, named by role (and legend
    entries by their own words), so the same element gets the same id whenever the panel is drawn."""
    out = {}
    for k, ax in enumerate(fig.axes):
        a = f"ba-ax{k}"
        if not ax.get_visible():
            continue
        for t, sfx in ((ax.title, "title"), (getattr(ax, "_left_title", None), "title-l"),
                       (getattr(ax, "_right_title", None), "title-r")):
            if t is not None and t.get_text():
                out[f"{a}-{sfx}"] = t
        for axis, nm in ((ax.xaxis, "xlabel"), (ax.yaxis, "ylabel")):
            if ax.axison and axis.get_visible() and axis.label.get_text():
                out[f"{a}-{nm}"] = axis.label
        leg = ax.get_legend()
        if leg is not None:
            _legend_names(leg, a, "", out)
        for i, t in enumerate(ax.texts):
            if t.get_text():
                out[f"{a}-text{i}"] = t
    sup = getattr(fig, "_suptitle", None)
    if sup is not None and sup.get_text():
        out["ba-fig-suptitle"] = sup
    for j, leg in enumerate(fig.legends):
        _legend_names(leg, "ba-fig", str(j), out)
    for i, t in enumerate(fig.texts):
        if t.get_text() and not str(t.get_gid() or "").startswith("ba-ann-"):
            out[f"ba-fig-text{i}"] = t
    return out


def _apply_edits(fig, pid):
    """The editor's text, size and annotation edits for this panel, before it is laid out and saved. Data marks
    are never touched: an edit names a text by its id, and the ids of data marks are refused (figedits.validate)."""
    from matplotlib.transforms import ScaledTranslation

    from .figedits import role_of
    names = _named_texts(fig)
    for eid, t in names.items():                     # sentence case for axis titles and titles (research §3.1)
        if re.search(r"-(xlabel|ylabel|title(-[lr])?|suptitle)$", eid):
            t.set_text(FS.sentence(t.get_text()))
    fig._ba_names = names
    fig._ba_orig = {eid: t.get_text() for eid, t in names.items()}
    ed = _CTX.get("edits") or {}
    det = FS.details_for(ed, pid)
    plotted = (PANEL_META.get(pid) or {}).get("kind") in ("results", "genes", "composition", "forest")
    if plotted and (det["spines"] == "box" or det["grid"] == "y"):   # a matched or chosen look on value plots
        for ax in fig.axes:
            if not (ax.get_visible() and ax.axison and ax.spines["left"].get_visible() and ax.get_yticks().size):
                continue
            if det["spines"] == "box":
                for sp in ("top", "right"):
                    ax.spines[sp].set_visible(True)
                    ax.spines[sp].set_linewidth(ax.spines["left"].get_linewidth())
            if det["grid"] == "y":
                ax.yaxis.grid(True, color="#D9D9D9", linewidth=MIN_LW)
                ax.set_axisbelow(True)
    for eid, ch in ((ed.get("text") or {}).get(pid) or {}).items():
        t = names.get(eid)
        if t is not None and (ch.get("dx") or ch.get("dy")):        # moved by hand: an offset in points
            t.set_transform(t.get_transform() + ScaledTranslation(float(ch.get("dx") or 0) / 72,
                                                                  -float(ch.get("dy") or 0) / 72, fig.dpi_scale_trans))
        if t is not None and ch.get("color"):
            t.set_color(ch["color"])
        m = re.match(r"^ba-ax(\d+)-([xy])ticks$", eid)
        if m:
            k = int(m.group(1))
            if k < len(fig.axes) and ch.get("size"):
                fig.axes[k].tick_params(axis=m.group(2), which="both", labelsize=max(MIN_PT, float(ch["size"])))
            continue
        t, r = names.get(eid), role_of(eid)
        if t is None or r is None or r[0] == "data":
            continue
        if ch.get("text") is not None and r[1]:
            t.set_text(str(ch["text"]).replace("$", r"\$"))
        if ch.get("size"):
            t.set_fontsize(max(MIN_PT, float(ch["size"])))
    for a in (ed.get("annotations") or {}).get(pid) or []:
        fig.text(float(a["x"]), 1 - float(a["y"]), str(a["text"]).replace("$", r"\$"),
                 fontsize=max(MIN_PT, float(a["size"])), ha="left", va="top", gid=f"ba-ann-{a['id']}")


def _data_marks(ax):
    return list(ax.patches) + list(ax.collections) + list(ax.lines) + list(ax.images)


def _data_arrays(art):
    """The numbers a data mark plots, in its own data coordinates (not where the layout put it on the page)."""
    from matplotlib.image import AxesImage
    from matplotlib.patches import Patch
    if isinstance(art, AxesImage):
        a = np.asarray(art.get_array(), float)
        return [np.array(a.shape, float), np.array([np.nanmean(a) if a.size else 0.0]), np.array(art.get_extent(), float)]
    if isinstance(art, Patch):
        return [art.get_patch_transform().transform(art.get_path().vertices)]
    if hasattr(art, "get_xydata"):
        return [art.get_xydata()]
    out = []
    if hasattr(art, "get_offsets"):
        out.append(np.asarray(art.get_offsets(), float))
    if hasattr(art, "get_segments"):
        out += [np.asarray(s, float) for s in art.get_segments()]
    elif hasattr(art, "get_paths"):
        out += [np.asarray(p.vertices, float) for p in art.get_paths()]
    return out


def data_signature(fig):
    """A fingerprint of every data mark's plotted numbers (bars, points, curves, error bars, images)."""
    h = hashlib.sha1()
    for ax in fig.axes:
        for art in _data_marks(ax):
            h.update(type(art).__name__.encode())
            for arr in _data_arrays(art):
                a = np.nan_to_num(np.round(np.asarray(arr, float).ravel(), 6), nan=1e300) + 0.0
                h.update(a.tobytes())
    return h.hexdigest()[:16]


def _tag(fig, pid):
    """Give every text and data mark its element id (written as its SVG id) and list them for the editor. Called
    right after _save's last fit (a draw), so the tick labels exist; no extra draw, which would move the layout."""
    from .figedits import role_of
    names = getattr(fig, "_ba_names", None) or _named_texts(fig)
    orig = getattr(fig, "_ba_orig", {}) or {}
    els = []
    for eid, t in names.items():
        if not t.get_visible() or not t.get_text():
            continue
        t.set_gid(eid)
        r = role_of(eid)
        els.append({"id": eid, "role": r[0], "text": t.get_text(), "orig": orig.get(eid, t.get_text()),
                    "size": round(float(t.get_fontsize()), 2), "edit_text": r[1], "edit_size": r[2]})
    for k, ax in enumerate(fig.axes):
        for axis, nm in ((ax.xaxis, "x"), (ax.yaxis, "y")):
            if not (ax.get_visible() and ax.axison and axis.get_visible()):
                continue
            labels = [t for t in axis.get_ticklabels() if t.get_visible() and t.get_text()]
            for i, t in enumerate(labels):
                t.set_gid(f"ba-ax{k}-{nm}ticks-{i}")
            if labels:
                words = ", ".join(t.get_text() for t in labels[:6]) + (" …" if len(labels) > 6 else "")
                els.append({"id": f"ba-ax{k}-{nm}ticks", "role": "ticks", "text": words, "orig": words,
                            "size": round(float(labels[0].get_fontsize()), 2), "edit_text": False, "edit_size": True})
        for i, art in enumerate(_data_marks(ax)):
            art.set_gid(f"ba-ax{k}-data{i}")
    for t in fig.texts:
        gid = str(t.get_gid() or "")
        if gid.startswith("ba-ann-") and t.get_text():
            els.append({"id": gid, "role": "annotation", "text": t.get_text(), "orig": t.get_text(),
                        "size": round(float(t.get_fontsize()), 2), "edit_text": True, "edit_size": True})
    ELEMENTS[pid] = els
    DATA_SIG[pid] = data_signature(fig)


def _overflow(fig):
    """How far the drawn artists reach past the figure's edges (points): {side: pt}."""
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    bb = fig.get_tightbbox(r)           # inches
    W, H = fig.get_size_inches()
    out = {"left": -bb.x0, "right": bb.x1 - W, "bottom": -bb.y0, "top": bb.y1 - H}
    return {k: round(float(v) * 72, 1) for k, v in out.items() if v * 72 > 0.5}



TEXT_CONTRAST = 3.0     # the least contrast on white for text drawn in a group's colour (labels, numbers at risk)


def _readable_text(fig):
    """Text drawn in a pale colour (a light palette's grey or sky blue) is darkened in its own hue until it reaches
    TEXT_CONTRAST on white; the marks keep the palette's colour. White text, text on a box of its own and text over
    images (which sits on a dark ground) are left alone."""
    from matplotlib.colors import to_hex
    from matplotlib.text import Text
    for t in fig.findobj(Text):
        if not t.get_text() or t.get_bbox_patch() is not None or (t.axes is not None and t.axes.images):
            continue
        try:
            c = to_hex(t.get_color(), keep_alpha=False)
        except ValueError:
            continue
        if PL.contrast(c) >= TEXT_CONTRAST:
            continue
        L, C, h = PL.oklch(c)
        if L >= 0.93:
            continue
        while L > 0.2 and PL.contrast(c) < TEXT_CONTRAST:
            L -= 0.02
            c = PL.from_oklch(L, C, h)
        t.set_color(c)


def _save(plt, fig, out_dir, pid, fit_height=False):
    """Write SVG, PDF and PNG (300 dpi) at the figure's own size: the journal width, never cropped to the ink.
    Text reaching past the top or bottom grows the height; what still does not fit is kept in FIT_PROBLEMS.
    fit_height: shrink the height to the drawing (image rows, whose height is set by the width). The editor's edits
    for this panel are applied first, so the fit and all three files include them."""
    _apply_edits(fig, pid)
    if fit_height:
        for _ in range(2):
            fig.canvas.draw()
            bb = fig.get_tightbbox(fig.canvas.get_renderer())
            w, h = fig.get_size_inches()
            if bb.height < h - 0.03:
                fig.set_size_inches(w, bb.height + 0.04)
    over = _overflow(fig)
    for _ in range(3):
        grow = over.get("top", 0) + over.get("bottom", 0)
        if not grow:
            break
        w, h = fig.get_size_inches()
        fig.set_size_inches(w, h + grow / 72 + 0.02)
        over = _overflow(fig)
    FIT_PROBLEMS[pid] = over
    _readable_text(fig)
    _tag(fig, pid)
    files = {}
    for ext in ("svg", "pdf", "png"):
        p = out_dir / f"{pid}.{ext}"
        fig.savefig(p, dpi=300 if ext == "png" else None, metadata={"Date": None} if ext == "svg" else None)
        files[ext] = f"{OUT}/{pid}.{ext}"
    plt.close(fig)
    return files


def _title(ax, lab, style, text=None, **kw):
    """An in-panel title only when the scientist wrote one (style labels) or it says something the axes do not;
    panel letters and legends carry the rest."""
    t = lab.get("title") or text
    if t:
        ax.set_title(t, fontsize=_pt(style), **kw)


def _direct_labels(ax, ends, style, max_series=6):
    """Label each line at its right end in its own colour instead of a legend box (research §3.1), nudged apart so
    no two labels overlap. ends: [(label, x, y, colour)]. Returns False (draw a legend instead) for many series."""
    ends = [e for e in ends if e[1] is not None and e[2] is not None and np.isfinite(e[1]) and np.isfinite(e[2])]
    if not ends or len(ends) > max_series:
        return False
    fs = _pt(style, -1)
    lo, hi = ax.get_ylim()
    log = ax.get_yscale() == "log"
    tf = (lambda v: math.log10(max(v, 1e-300))) if log else (lambda v: v)
    h_pt = ax.figure.get_size_inches()[1] * 72 * 0.68
    span = (tf(hi) - tf(lo)) or 1.0
    ys = sorted(((tf(y) - tf(lo)) / span * h_pt, i) for i, (_, _, y, _) in enumerate(ends))
    placed = []
    for y, i in ys:
        y = max(y, placed[-1][0] + fs * 1.15) if placed else y
        placed.append((y, i))
    shift = max(0.0, placed[-1][0] - h_pt)
    for y, i in placed:
        lab, x, y0, c = ends[i]
        dy = (y - shift) - (tf(y0) - tf(lo)) / span * h_pt
        ax.annotate(str(lab), (x, y0), xytext=(4, dy), textcoords="offset points", va="center", ha="left",
                    color=c, fontsize=fs, annotation_clip=False)
    return True


def _log_axis(ax, which="x"):
    """Log ticks written as plain numbers (0.01, 1, 100) instead of 10^k, whose small exponents print under 6 pt;
    10^k only for values a plain number cannot hold (labels then large enough for the exponent)."""
    from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter
    axis = ax.xaxis if which == "x" else ax.yaxis
    lo, hi = sorted(ax.get_xlim() if which == "x" else ax.get_ylim())
    lo, hi = max(lo, 1e-300), max(hi, 1e-300)
    decades = math.log10(hi) - math.log10(lo)
    axis.set_major_locator(LogLocator(base=10, numticks=7 if decades <= 7 else 5))
    plain = 1e-4 <= lo and hi < 1e6

    def fmt(v, _pos):
        if v <= 0:
            return ""
        if plain or 1e-4 <= v < 1e6:
            return f"{v:.6g}"
        return f"$10^{{{int(round(math.log10(v)))}}}$"
    axis.set_major_formatter(FuncFormatter(fmt))
    axis.set_minor_formatter(NullFormatter())
    if not plain:
        size = max(float(axis.get_ticklabels()[0].get_fontsize()) if axis.get_ticklabels() else MIN_PT, MIN_PT / SUP)
        ax.tick_params(axis=which, which="major", labelsize=math.ceil(size * 10) / 10)


def _xlabels(ax, pos, labels, style, fig_w_in=None):
    """Category labels on the x axis: level when they fit, else 45 degrees right-aligned, else vertical."""
    labels = [str(x) for x in labels]
    size = _pt(style, -1)
    ax.set_xticks(pos, labels)
    if not labels:
        return
    avail = (fig_w_in or ax.figure.get_size_inches()[0]) * 72 * 0.8 / max(len(labels), 1)
    longest = max(len(x) for x in labels) * size * 0.56
    if longest <= avail * 0.92:
        return
    if size * 1.55 <= avail:
        ax.set_xticklabels(labels, rotation=45, ha="right", rotation_mode="anchor")
    else:
        ax.set_xticklabels(labels, rotation=90, ha="center")


DDCT = re.compile(r"2\^(?:\([−-]ΔΔCt\)|[−-]ΔΔCt)")


def _ylabel(ax, text, style, **kw):
    """The y label; 2^-ΔΔCt typeset with a real superscript and minus (the label sized so the superscript prints
    at MIN_PT or more)."""
    if DDCT.search(text):
        kw["fontsize"] = max(float(kw.get("fontsize") or 0), _sup_pt(style))
        ax.set_ylabel(DDCT.sub(r"$2^{-\\Delta\\Delta \\mathrm{Ct}}$", text.replace("$", r"\$")), **kw)
    else:
        ax.set_ylabel(text, **kw)


def _sample_names(rd, vid):
    """Display names of a series' samples where the stored id is not what a reader knows them by: blot lanes
    ('lane3') by their lane labels ('S3')."""
    m = re.match(r"^wb/([^/]+)/\{sample\}/", vid or "")
    if not m:
        return {}
    lt = rd.table(f"wb/{m.group(1)}/lanes")
    if lt is None or "label" not in lt or "lane" not in lt:
        return {}
    return {f"lane{int(r.lane)}": str(r.label) for r in lt.itertuples()
            if isinstance(r.label, str) and r.label.strip() and r.role != "ladder"} if "role" in lt else \
        {f"lane{int(r.lane)}": str(r.label) for r in lt.itertuples() if isinstance(r.label, str) and r.label.strip()}


def _darker(c, k=0.55):
    import matplotlib.colors as mc
    r, g, b = mc.to_rgb(c)
    return mc.to_hex((r * k, g * k, b * k))


def register_maps():
    """The app's own continuous maps (figstyle CONTINUOUS with a 'ba_' cmap, e.g. white → red) registered with
    matplotlib by name, so every panel that takes figstyle's cmap name can draw them."""
    import matplotlib
    from matplotlib.colors import LinearSegmentedColormap
    for k in FS.CONTINUOUS:
        info = FS.PALETTES[k]
        if info["cmap"].startswith("ba_") and info["cmap"] not in matplotlib.colormaps:
            matplotlib.colormaps.register(LinearSegmentedColormap.from_list(info["cmap"], info["colors"]))


SUBJECT_FIELDS = ("subject", "subject_id", "pair", "pair_id", "mouse", "mouse_id", "animal", "animal_id", "donor",
                  "donor_id", "patient", "patient_id", "individual", "participant")


def subject_field(rd, samples, grp):
    """The condition column that records which samples come from the same subject (mouse, donor, pair...): the first
    of SUBJECT_FIELDS whose value repeats across groups, or None."""
    keys = {k for s in samples for k in (rd.conditions.get(s) or {})}
    for f in SUBJECT_FIELDS:
        hit = next((k for k in keys if k.lower() == f), None)
        if not hit:
            continue
        seen = {}
        for s in samples:
            v = (rd.conditions.get(s) or {}).get(hit)
            if v not in (None, ""):
                seen.setdefault(str(v), set()).add(grp[s])
        if any(len(g) >= 2 for g in seen.values()):
            return hit
    return None


def _violin_width_at(body, i, y):
    """The half-width of a drawn violin body at height y (from its outline), 0 outside it."""
    v = body.get_paths()[0].vertices
    right = v[v[:, 0] >= i - 1e-9]
    if not len(right):
        return 0.0
    o = np.argsort(right[:, 1])
    ys, xs = right[o, 1], right[o, 0] - i
    if y < ys[0] or y > ys[-1]:
        return 0.0
    return float(np.interp(y, ys, xs))


def nested_values(rd, vid, samples):
    """Per-cell values within each sample for a per-sample series that has them stored (the per-cell tables an image
    analysis writes): {sample: [values]}, else None. A SuperPlot draws these, coloured by sample (the replicate)."""
    m = re.match(r"^ihc/sample/\{sample\}/(.+)/nuc_cyto_ratio$", vid or "")
    if not m:
        return None
    ch = m.group(1)
    it = rd.table("ihc/images")
    if it is None or not {"image", "sample"} <= set(it.columns):
        return None
    if "excluded" in it:
        it = it[it["excluded"].fillna("").astype(str) == ""]
    out = {}
    for r in it.itertuples():
        if str(r.sample) not in samples:
            continue
        t = rd.table(f"ihc/{r.image}/translocation/{clean_id_part(ch)}/cells")
        if t is None or "nuc_cyto_ratio" not in t:
            continue
        v = pd.to_numeric(t["nuc_cyto_ratio"], errors="coerce")
        if "measured" in t:
            v = v[t["measured"].astype(str).str.lower() == "true"]
        out.setdefault(str(r.sample), []).extend(float(x) for x in v.dropna())
    return out if len(out) >= 2 and all(len(v) >= 3 for v in out.values()) else None


def _pairs_by_subject(rd, samples, grp, test):
    """{subject: {group: sample}} when the samples are paired (a paired test, or a subject recorded in two groups)."""
    field = (test or {}).get("subject_field") or ("subject" if (test or {}).get("design") == "paired" else None)
    if not field:
        return None
    out = {}
    for s in samples:
        sub = (rd.conditions.get(s) or {}).get(field)
        if sub is not None:
            out.setdefault(str(sub), {})[grp[s]] = s
    out = {k: v for k, v in out.items() if len(v) >= 2}
    return out or None


def _log2_axis(ax, lo, hi):
    """A log2 axis for fold change: 0.25, 0.5, 1, 2, 4 evenly spaced, written as plain numbers."""
    from matplotlib.ticker import FixedLocator, FuncFormatter, NullFormatter, NullLocator
    ax.set_yscale("log", base=2)
    lo2, hi2 = math.floor(math.log2(max(lo, 1e-9))), math.ceil(math.log2(max(hi, 1e-9)))
    if hi2 - lo2 < 2:
        lo2, hi2 = lo2 - 1, hi2 + 1
    step = max(1, math.ceil((hi2 - lo2) / 6))
    ticks = [2.0 ** k for k in range(lo2, hi2 + 1, step)]
    ax.set_ylim(2.0 ** lo2, 2.0 ** hi2)
    ax.yaxis.set_major_locator(FixedLocator(ticks))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: f"{v:g}"))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.yaxis.set_minor_formatter(NullFormatter())
    ax.axhline(1.0, color="#999999", lw=MIN_LW, ls=(0, (3, 2)), zorder=1)


def _stored_difference(rd, test, order):
    """(difference, why): the stored difference between two groups and its 95% CI (compare_groups writes
    stats/<name>/difference, ci_low, ci_high; the label says which minus which), or None and why there is none."""
    if test is None:
        return None, "no group test is stored for this value, so no difference with a 95% CI (run the group test)"
    base = f"stats/{test['name']}"
    d, lo, hi = (rd.store.get(f"{base}/{k}") for k in ("difference", "ci_low", "ci_high"))
    m = re.search(r"\((.+) - (.+)\)$", (d.label or "") if d is not None else "")
    vals = [x.value if x is not None else None for x in (d, lo, hi)]
    if not m or any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in vals):
        return None, "no difference with a 95% CI is stored for this test"
    b, a = m.group(1), m.group(2)
    if a not in order or b not in order:
        return None, f"the stored difference ({b} − {a}) is not between this panel's groups"
    return {"a": a, "b": b, "diff": float(vals[0]), "lo": float(vals[1]), "hi": float(vals[2]), "base": base}, ""


def _test_sentence(test):
    if test is None:
        return ""
    t = FS.two_sided(test["test"])
    return f" {t[:1].upper() + t[1:]}, {_fmt_p(test['p'])} (stored result {test['p_id']})."


def _distribution_panel(rd, style, pid, title, ylabel, values, vid, out_dir, order, by_g, test, form, lab, checks,
                        est, unit_noun):
    """A group comparison drawn with the value on its own axis: histograms per group on shared bins, an ECDF per
    group, or an estimation plot (both groups' points, and the stored difference with its 95% CI on a floating axis
    whose zero is the reference group's mean). Every number drawn is stored: the per-sample values and the test's
    difference and CI."""
    pal = palette_of(style)
    det = FS.details_for(_edits(), pid)
    y_text = lab.get("ylabel") or ylabel
    the_title = lab.get("title") or title
    ns_txt = ", ".join(f"{len(by_g[g])} {g}" for g in order)
    w_mm = float(style["width_mm"])
    h_ratio = float(det["aspect"]) if det.get("aspect") else min(max(0.6 * w_mm, 40.0), 62.0) / w_mm
    values_txt = f" Values: stored results {vid.replace('{sample}', '<sample>')}." if vid else ""
    if form == "estimation":
        a, b = est["a"], est["b"]
        plt = _plt(style)
        w = _width_in(style)
        fig, (ax, ax2) = plt.subplots(1, 2, figsize=(w, w * h_ratio), layout="constrained",
                                      gridspec_kw={"width_ratios": [2.0, 1.0]})
        H_pt = w * h_ratio * 72 * 0.7
        allv = [values[s] for g in (a, b) for s in by_g[g]]
        span = (max(allv) - min(allv)) or 1.0
        d_pt = float(det["point_size"])
        means = {}
        for i, g in enumerate((a, b)):
            ys = [values[s] for s in by_g[g]]
            offs = FS.beeswarm([(y - min(allv)) / span * H_pt for y in ys], d_pt, 0.3 * w * 72 * 0.5)
            c = pal[order.index(g) % len(pal)]
            ax.scatter([i + o / (w * 72 * 0.5) for o in offs], ys, s=d_pt ** 2, color=c, edgecolors="white",
                       linewidths=MIN_LW, zorder=3)
            means[g] = float(np.mean(ys))
            ax.hlines(means[g], i - 0.25, i + 0.25, color="black", linewidth=float(det["mean_lw"]), zorder=4)
        _xlabels(ax, [0, 1], [a, b], style)
        ax.set_xlim(-0.6, 1.6)
        _ylabel(ax, y_text, style)
        lo0, hi0 = ax.get_ylim()
        ma = means[a]
        pad = 0.06 * (hi0 - lo0)
        lo1, hi1 = min(lo0, ma + est["lo"] - pad), max(hi0, ma + est["hi"] + pad)
        ax.set_ylim(lo1, hi1)
        for g in (a, b):                            # the means carried over to the difference axis
            ax.plot([(0 if g == a else 1) + 0.25, 1.6], [means[g], means[g]], color="#9A9A9A",
                    lw=MIN_LW, ls=(0, (2, 2)), zorder=1, clip_on=False)
        ax2.errorbar([0], [est["diff"]], yerr=[[est["diff"] - est["lo"]], [est["hi"] - est["diff"]]], fmt="o",
                     ms=4.5, color="black", ecolor="black", elinewidth=0.9, capsize=0, zorder=4)
        ax2.axhline(0, color="#9A9A9A", lw=MIN_LW, ls=(0, (2, 2)))
        ax2.set_ylim(lo1 - ma, hi1 - ma)
        ax2.set_xlim(-0.6, 0.6)
        _xlabels(ax2, [0], [f"{b} − {a}"], style)
        ax2.yaxis.tick_right()
        ax2.yaxis.set_label_position("right")
        ax2.spines["left"].set_visible(False)
        ax2.spines["right"].set_visible(True)
        ax2.set_ylabel("Difference (95% CI)")
        _title(ax, lab, style)
        if test is not None:
            ax.set_title(f"{FS.two_sided(test['test'])}, {_fmt_p(test['p'])}", loc="left", fontsize=_pt(style, -1))
        files = _save(plt, fig, out_dir, pid)
        legend = (f"{the_title}. Estimation plot. Left: individual {unit_noun} (n = {ns_txt}); lines, group means. "
                  f"Right: the difference {b} − {a}, {est['diff']:.3g} (95% CI {est['lo']:.3g} to {est['hi']:.3g}), on a "
                  f"floating axis whose zero is the {a} mean (stored results {est['base']}/difference, ci_low, "
                  f"ci_high).{_test_sentence(test)}{values_txt}")
        return {"id": pid, "kind": "results", "title": the_title, "legend": legend, "files": files, "checks": checks}
    plt, (fig, ax) = _fig(style, h_ratio)
    allv = np.asarray([values[s] for g in order for s in by_g[g]], float)
    if form == "histogram":
        q75, q25 = np.percentile(allv, [75, 25])
        width = 2 * (q75 - q25) / len(allv) ** (1 / 3) if q75 > q25 else 0.0    # Freedman-Diaconis
        lo, hi = float(allv.min()), float(allv.max())
        nb = int(np.clip(math.ceil((hi - lo) / width) if width > 0 else math.sqrt(len(allv)), 6, 40))
        edges = np.linspace(lo, hi, nb + 1) if hi > lo else np.linspace(lo - 0.5, hi + 0.5, 7)
        for i, g in enumerate(order):
            v = [values[s] for s in by_g[g]]
            c = pal[i % len(pal)]
            ax.hist(v, bins=edges, histtype="stepfilled", color=c, alpha=0.16, linewidth=0, zorder=1)
            ax.hist(v, bins=edges, histtype="step", color=c, linewidth=1.0, label=str(g), zorder=2)
        ax.set_ylabel("Count")
        what = (f"Histograms of individual {unit_noun} per group (n = {ns_txt}) on shared bins "
                f"{edges[1] - edges[0]:.3g} wide, outlined in the group colours")
    else:
        for i, g in enumerate(order):
            v = np.sort(np.asarray([values[s] for s in by_g[g]], float))
            yv = np.arange(1, len(v) + 1) / len(v)
            ax.step(np.r_[v[0], v], np.r_[0.0, yv], where="post", color=pal[i % len(pal)], linewidth=1.0,
                    label=str(g))
        ax.set_ylim(0, 1.03)
        ax.set_ylabel("Fraction of group")
        what = (f"Empirical cumulative distribution of individual {unit_noun} per group (n = {ns_txt}): the fraction "
                "of each group at or below each value")
    ax.set_xlabel(y_text)
    ax.legend(loc="upper left" if form == "ecdf" else "upper right", fontsize=_pt(style, -1), handlelength=1.2)
    _title(ax, lab, style)
    if test is not None:
        ax.set_title(f"{FS.two_sided(test['test'])}, {_fmt_p(test['p'])}", loc="left", fontsize=_pt(style, -1))
    files = _save(plt, fig, out_dir, pid)
    legend = f"{the_title}. {what}.{_test_sentence(test)}{values_txt}"
    exc = [s for s in values if s in rd.excluded]
    if exc:
        legend += " Excluded: " + "; ".join(f"{s} ({rd.excluded[s]})" for s in exc) + "."
    return {"id": pid, "kind": "results", "title": the_title, "legend": legend, "files": files, "checks": checks}


def results_panel(rd, style, pid, title, ylabel, values, vid, out_dir, gfield):
    """A per-sample value by group in the publication baseline (research §3.1): every point as a beeswarm, the mean and
    its error bar drawn over the points (or a box, violin, bar or SuperPlot, as the editor's "Show data as" asks and
    the data allow), exact-P brackets from the stored test, group names under the columns, no title."""
    if not _want(pid):
        return None
    samples = [s for s in values if s not in rd.excluded and values[s] is not None and np.isfinite(values[s])]
    if not samples:
        return None
    grp = _groups(rd, samples, gfield)
    test = next((t for t in rd.stats() if vid and t["value_id"] == vid), None)
    pref = list(style["group_order"]) or (group_sort(test["groups"]) if test else [])   # the scientist's, else the test's (controls first)
    order = [g for g in pref if g in set(grp.values())] + group_sort(set(grp.values()) - set(pref))
    if test is not None and test.get("p") is None:  # compare_groups ran but could not test (too few per group)
        test = None
    pal = palette_of(style)
    lab = (style["labels"] or {}).get(pid, {})
    ed = _edits()
    det = FS.details_for(ed, pid, base={"error": style["error"], "brackets": style["brackets"],
                                        "p_format": style["p_format"], "show_ns": style.get("show_ns", False)})
    sty = {**style, "brackets": det["brackets"], "p_format": det["p_format"], "show_ns": det["show_ns"],
           "ns_text": det["ns_text"], "bracket_ends": det["bracket_ends"]}
    grouped = bool(gfield)
    qci = qpcr_group_ci(rd, vid, order) if gfield else None     # qPCR: the stored group fold change and its CI
    is_fc = bool(re.match(r"^qpcr/[^/]+/\{sample\}/fold_change$", vid or ""))
    vals_all = [values[s] for s in samples]
    log2 = (det["log2"] == "on" or (det["log2"] == "auto" and is_fc)) and min(vals_all) > 0
    by_g = {g: [s for s in samples if grp[s] == g] for g in order}
    ns = [len(by_g[g]) for g in order] if grouped else [1 for _ in samples]
    nested = nested_values(rd, vid, samples) if grouped else None
    est, diff_why = _stored_difference(rd, test, order) if grouped else (None, None)
    opts = FS.form_options(ns, nonneg=min(vals_all) >= 0, nested=nested is not None, log_axis=log2, grouped=grouped,
                           is_fc=is_fc, diff=diff_why)
    asked = FS.show_as_for(ed, pid)
    if asked not in FS.FORMS:                      # a chart type of another kind of panel: this one's default
        asked = "auto"
    if asked == "auto" and style.get("show_as_default"):     # the lab's figures.show_as setting
        asked = style["show_as_default"]
    ok ={o["key"] for o in opts if o["ok"]}
    form = asked if asked in ok else FS.auto_form(ns, grouped)
    if form not in ok:
        form = "dots"
    checks = []                                    # this panel's figure-check rows
    if form == "violin" and grouped and FS.violin_note(ns):
        checks.append({"ok": False, "warn": True, "key": "violin", "text": FS.violin_note(ns)})
    elif asked == "violin" and grouped and form != "violin":
        why = next((o["why"] for o in opts if o["key"] == "violin"), "")
        checks.append({"ok": False, "warn": True, "key": "violin",
                       "text": f"violin asked for, but {why}: drawn as {FS.FORMS[form]['label'].lower()}"})
    elif asked in FS.FORMS and asked != form and asked != style.get("show_as_default"):
        why = next((o["why"] for o in opts if o["key"] == asked), "")
        checks.append({"ok": False, "warn": True, "key": "chart",
                       "text": f"{FS.FORMS[asked]['label'].lower()} asked for, but {why}: drawn as "
                               f"{FS.FORMS[form]['label'].lower()}"})
    err_kind = det["error"]
    if qci is not None:
        err_kind = "ci95"                          # qPCR: only the stored CI of the group fold change exists
    PANEL_META[pid] = {"forms": opts, "form": form, "asked": asked, "log2": log2, "is_fc": is_fc,
                       "errors": ["ci95"] if qci is not None else ["sd", "sem", "ci95"], "error": err_kind,
                       "ns": dict(zip(order, ns)) if grouped else {}, "grouped": grouped, "kind": "results",
                       "nested": nested is not None,
                       "charts": opts, "chart": form, "chart_kind": "group", "chart_asked": asked}
    if form in ("histogram", "ecdf", "estimation"):              # the value on its own axis: drawn apart (below)
        return _distribution_panel(rd, style, pid, title, ylabel, values, vid, out_dir, order, by_g, test, form, lab,
                                   checks, est, FS.sample_unit(_sheet_text(rd), vid))
    w_mm = float(style["width_mm"])
    h_ratio = float(det["aspect"]) if det.get("aspect") else min(max(0.6 * w_mm, 40.0), 62.0) / w_mm
    plt, (fig, ax) = _fig(style, h_ratio)          # about 48 mm tall at any width, unless an aspect is chosen
    W_pt, H_pt = (x * 72 for x in fig.get_size_inches())
    ncat = max(len(order), 1)
    cat_pt = W_pt * 0.78 / ncat                    # one category on the page (points), deterministic
    ax_h = H_pt * 0.70
    ylo_est = 0.0 if min(vals_all) >= 0 and not log2 else min(vals_all)
    tops = [values[s] for s in samples]
    if qci:
        tops += [hi for _, _, hi, _ in qci.values() if hi is not None]
    yhi_est = max(tops) * (1.3 if test else 1.08) if max(tops) > 0 else max(tops) + 1
    tf = (lambda v: math.log2(max(v, 1e-9))) if log2 else (lambda v: v)
    span_t = (tf(yhi_est) - tf(max(ylo_est, 1e-9) if log2 else ylo_est)) or 1.0
    y_pt = lambda v: tf(v) / span_t * ax_h                                        # noqa: E731
    d_pt = float(det["point_size"])
    alpha = float(det["point_alpha"])
    if alpha >= 0.999 and max(ns) > 30:
        alpha = 0.75                               # many points: translucent so the overlaps show
    edge = {"white": "white", "dark": None, "none": "none"}[det["point_edge"]]
    pairs = _pairs_by_subject(rd, samples, grp, test) if grouped else None
    pair_field = (test or {}).get("subject_field") if pairs else None
    if grouped and det["pairs"] == "lines" and not pairs:          # join by a recorded subject column
        pair_field = subject_field(rd, samples, grp)
        pairs = _pairs_by_subject(rd, samples, grp, {"subject_field": pair_field}) if pair_field else None
        if not pairs:
            checks.append({"ok": False, "warn": True, "key": "pairs",
                           "text": "paired lines asked for, but no subject or pair column (the same mouse or donor in "
                                   "each group) is recorded: points drawn unpaired"})
        elif test is not None and test.get("design") != "paired" and "paired" not in str(test.get("test")).lower():
            checks.append({"ok": False, "warn": True, "key": "pairs",
                           "text": f"lines join samples of the same {pair_field}, but the stored test is unpaired "
                                   f"({test['test']}): a paired test may suit these data"})
    PANEL_META[pid]["paired"] = bool(pairs)
    roles = FS.palette_roles(style.get("palette"), pal)
    shape = det["shape_fill"]
    opened = det["point_fill"] == "open"
    xpos, spread = {}, {}

    def points(i, ss, c, size=None, a=None, z=3):
        ys = [values[s] for s in ss]
        if pairs:                                  # paired: no spread, a line joins each pair
            offs = [0.0] * len(ss)
        else:
            offs = FS.beeswarm([y_pt(y) for y in ys], size or d_pt, float(det["jitter"]) * cat_pt)
        xs = [i + o / cat_pt for o in offs]
        for s, x in zip(ss, xs):
            xpos[s] = x
        spread[i] = max([abs(o) for o in offs] + [spread.get(i, 0.0)]) / cat_pt
        if c == pal[i % len(pal)]:                 # a palette's own point colour (the example palettes give one)
            c = roles[i % len(roles)]["mark"]
        if opened:                                 # open circles: white fill, an edge in the group's colour
            ax.scatter(xs, ys, s=(size or d_pt) ** 2, facecolors="white", edgecolors=c,
                       linewidths=max(MIN_LW, 0.17 * (size or d_pt)), alpha=a if a is not None else alpha, zorder=z)
            return
        ec = _darker(c) if edge is None else edge
        ax.scatter(xs, ys, s=(size or d_pt) ** 2, color=c, edgecolors=ec,
                   linewidths=0 if ec == "none" else MIN_LW, alpha=a if a is not None else alpha, zorder=z)

    def shape_colors(i, c):
        """(face, alpha, edge) of a violin, box or bar: see-through (the default), a tint under an edge of the
        group's colour, or white under that edge."""
        r = roles[i % len(roles)]
        if shape == "tint":
            return r["fill"], 1.0, r["edge"]
        if shape == "white":
            return "white", 1.0, r["edge"]
        return c, None, _darker(c)

    def mean_err(i, m, lo, hi):
        if det["summary"] == "none" or form == "strip":   # no mean or error bar drawn (the legend says so)
            return
        lw = float(det["mean_lw"])
        if lo is not None and hi is not None and (hi - lo) > 0:
            ax.errorbar(i, m, yerr=[[m - lo], [hi - m]], fmt="none", ecolor="black", elinewidth=0.6, capsize=2,
                        capthick=0.6, zorder=5)
        half = min(0.25, max(0.1, spread.get(i, 0.0) + 0.06), max(0.1, 16 / cat_pt))   # about the swarm's width
        ax.hlines(m, i - half, i + half, color="black", linewidth=lw, zorder=5)

    for i, g in enumerate(order):
        ss = by_g[g]
        v = [values[s] for s in ss]
        c = pal[i % len(pal)]
        m = float(np.mean(v))
        e = _err(v, err_kind) if len(v) > 1 else 0.0
        lo, hi = (m - e, m + e) if len(v) > 1 else (None, None)
        if qci is not None and g in qci:
            m, lo, hi, _ = qci[g]
        if not grouped:                            # one value per sample: a bar (or a dot) per sample
            if form == "bar":
                ax.bar(i, m, width=0.62, color=c, alpha=float(det["bar_alpha"]), edgecolor=c, linewidth=0.8)
            if style["show_points"] or form != "bar":
                points(i, ss, c)
            continue
        if form == "superplot" and nested:
            reps = ss
            cells_y, cells_c = [], []
            rep_pal = base_palette(style)
            for k, s in enumerate(reps):                 # every cell of the group in one swarm, coloured by replicate
                cv = nested.get(s) or []
                cells_y += cv
                cells_c += [rep_pal[k % len(rep_pal)]] * len(cv)
            offs = FS.beeswarm([y_pt(y) for y in cells_y], 1.6, float(det["jitter"]) * cat_pt)
            ax.scatter([i + o / cat_pt for o in offs], cells_y, s=1.6 ** 2, c=cells_c, linewidths=0, alpha=0.45,
                       zorder=2, rasterized=True)
            moffs = FS.beeswarm([y_pt(values[s]) for s in reps], 5.0, 0.18 * cat_pt)
            for k, s in enumerate(reps):                 # each replicate's stored value, large, on top
                ax.scatter([i + moffs[k] / cat_pt], [values[s]], s=5.0 ** 2, color=rep_pal[k % len(rep_pal)],
                           edgecolors="black", linewidths=0.6, zorder=4)
            mean_err(i, m, lo, hi)
            continue
        face, fa, ec = shape_colors(i, c)
        if form == "box" and len(v) >= FS.BOX_MIN_N:
            bp = ax.boxplot([v], positions=[i], widths=0.5, whis=1.5, showfliers=False, patch_artist=True,
                            manage_ticks=False, zorder=2)
            for b in bp["boxes"]:
                b.set_facecolor(face)
                b.set_alpha(0.25 if fa is None else fa)
                b.set_edgecolor(ec)
                b.set_linewidth(0.6 if fa is None else 0.8)
            for k in ("whiskers", "caps"):
                for ln in bp[k]:
                    ln.set_color(ec)
                    ln.set_linewidth(0.6)
            for ln in bp["medians"]:
                ln.set_color("black")
                ln.set_linewidth(float(det["mean_lw"]))
            if style["show_points"]:
                points(i, ss, c, z=3)
            continue
        if form == "violin" and float(np.std(v)) > 0:
            # the body's width follows its height on the page (a violin is cut at the data range, so tightly grouped
            # values make a short body; at the full category width it would lie flat): at most 0.7 of the category,
            # at least 0.22, and about as wide as 1.1 x its printed height
            h_pt = abs(y_pt(max(v)) - y_pt(min(v)))
            vw = min(0.7 if fa is None else 0.8, max(0.22, 1.1 * h_pt / max(cat_pt, 1e-9)))
            parts = ax.violinplot([v], positions=[i], widths=vw, showextrema=False)
            for b in parts["bodies"]:
                b.set_facecolor(face)
                b.set_alpha(0.3 if fa is None else fa)
                b.set_edgecolor(ec)
                b.set_linewidth(0.6 if fa is None else 0.8)
                b.set_zorder(1)
                if det["violin_lines"] != "none":       # median (dashed) and quartiles (dotted) inside the body
                    q1, med, q3 = (float(x) for x in np.percentile(v, [25, 50, 75]))
                    lines = [(med, (0, (3.5, 1.8)))] + ([(q1, (0, (1.2, 1.4))), (q3, (0, (1.2, 1.4)))]
                                                         if det["violin_lines"] == "quartiles" else [])
                    for yq, ls in lines:
                        hw = _violin_width_at(b, i, yq)
                        if hw > 0:
                            ax.hlines(yq, i - hw, i + hw, color=ec, linewidth=0.7, linestyles=[ls], zorder=2)
        if form == "bar":
            base = 1.0 if log2 else 0.0            # a fold change on its log2 axis: the bar starts at 1 (no change)
            if fa is None:
                ax.bar(i, m - base, bottom=base, width=0.62, color=c, alpha=float(det["bar_alpha"]), edgecolor=c,
                       linewidth=0.8, zorder=1)
            else:
                ax.bar(i, m - base, bottom=base, width=0.62, color=face, edgecolor=ec, linewidth=0.9, zorder=1)
        if style["show_points"]:
            points(i, ss, c)
        mean_err(i, m, lo, hi)
    if pairs and len(order) >= 2:                  # a line joins each subject's samples
        for sub, gs in pairs.items():
            pts = [(xpos[gs[g]], values[gs[g]]) for g in order if g in gs and gs[g] in xpos]
            if len(pts) >= 2:
                if det["pair_color"] == "group":   # the colour of the group the line starts from
                    first = next(k for k, g in enumerate(order) if g in gs and gs[g] in xpos)
                    ax.plot([p[0] for p in pts], [p[1] for p in pts], color=roles[first % len(roles)]["mark"],
                            lw=0.8, zorder=2)
                else:
                    ax.plot([p[0] for p in pts], [p[1] for p in pts], color="#9A9A9A", lw=MIN_LW, zorder=2)
    names = _sample_names(rd, vid) if not gfield else {}
    pos = list(range(len(order))) if grouped else list(range(len(samples)))
    _xlabels(ax, pos, [names.get(g, g) for g in order], style)
    ax.set_xlim(-0.6, len(order) - 0.4)
    if det["label_colors"] == "match" and grouped:
        for t, i in zip(ax.get_xticklabels(), range(len(order))):
            t.set_color(pal[i % len(pal)])
    y_text = lab.get("ylabel") or (f"{vid.split('/')[1]} fold change" if is_fc else ylabel)
    _ylabel(ax, y_text, style)
    _title(ax, lab, style)
    if log2:
        lo_v = min(vals_all + [x for q in (qci or {}).values() for x in q[1:3] if x is not None])
        hi_v = max(vals_all + [x for q in (qci or {}).values() for x in q[1:3] if x is not None])
        _log2_axis(ax, lo_v, hi_v)
    else:
        zero = det["y_zero"] == "zero" or (det["y_zero"] == "auto" and min(vals_all) >= 0)
        if zero:
            ax.set_ylim(bottom=0)
        if det.get("ticks"):
            from matplotlib.ticker import MaxNLocator
            ax.yaxis.set_major_locator(MaxNLocator(nbins=int(det["ticks"]) - 1, min_n_ticks=2))
    if det.get("y_min") is not None or det.get("y_max") is not None:
        lo0, hi0 = ax.get_ylim()
        ax.set_ylim(det["y_min"] if det.get("y_min") is not None else lo0,
                    det["y_max"] if det.get("y_max") is not None else hi0)
    if qci is not None and test is None:
        top = max([hi for _, _, hi, _ in qci.values() if hi is not None] + [values[s] for s in samples])
        for i, g in enumerate(order):
            if g in qci and qci[g][3] is not None:
                ax.text(i, top * (1.15 if log2 else 1.04), _fmt_p(qci[g][3]), ha="center", va="bottom",
                        fontsize=_pt(style, -1))
        lo0 = ax.get_ylim()[0]
        ax.set_ylim(lo0, top * (2.0 if log2 else 1.18))
    drawn = []
    if test is not None and gfield and len(order) > 1:
        top = max(float(np.mean([values[s] for s in by_g[g]])) + _err([values[s] for s in by_g[g]], err_kind)
                  for g in order)
        top = max(top, max(values[s] for s in samples))
        if qci:
            top = max([top] + [hi for _, _, hi, _ in qci.values() if hi is not None])
        if sty["brackets"] != "none":
            drawn = _brackets(ax, test["pairs"], order, top, sty)
        if not drawn:                            # no bracket: the test above the plot, clear of the data
            ax.set_title(f"{FS.two_sided(test['test'])}, {_fmt_p(test['p'])}", loc="left", fontsize=_pt(style, -1))
        elif len(order) > 2:                     # brackets are the pairwise tests; the omnibus test above them
            ax.set_title(f"{test['test'].split(' + ')[0]}, {_fmt_p(test['p'])}", loc="left", fontsize=_pt(style, -1))
    files = _save(plt, fig, out_dir, pid)
    unit = FS.sample_unit(_sheet_text(rd), vid)
    the_title = lab.get("title") or title
    if gfield and qci is not None:
        ns_txt = ", ".join(f"{g} n = {len(by_g[g])}" for g in order)
        ref = next((g for g in order if g in qci and qci[g][1] is None and abs(qci[g][0] - 1) < 1e-9), order[0])
        what = "bar, the group fold change from 1 (no change)" if form == "bar" else "line, the group fold change"
        legend = (f"{the_title}. Dots, individual {unit}' fold change (2^−ΔΔCt), on a "
                  f"{'log2' if log2 else 'linear'} axis"
                  + (f"; {what} (2^−mean ΔΔCt, relative to {ref}); error bars, its 95% confidence interval, "
                     "back-transformed from the test on ΔCt" if form != "strip" else "")
                  + f" (stored results {vid.split('/{sample}')[0]}/group/<group>/fold_change, fc_ci_low, fc_ci_high, "
                  f"p; {ns_txt}).")
        legend = legend.replace(f"{unit}' fold", f"{unit[:-1] if unit.endswith('s') else unit}'s fold")
    elif gfield:
        tinfo = None
        if test is not None:
            tinfo = {"name": test["test"], "p": test["p"]}
            diff = rd.store.get(f"stats/{test['name']}/difference")
            lo_, hi_ = rd.store.get(f"stats/{test['name']}/ci_low"), rd.store.get(f"stats/{test['name']}/ci_high")
            if diff is not None and lo_ is not None and hi_ is not None:
                tinfo.update(diff=diff.value, lo=lo_.value, hi=hi_.value)
            if drawn:
                tinfo["pairs"] = [(b, a, p) for b, a, p, _ in drawn]
                tinfo["adjusted"] = any("/pairwise/" in d[3] for d in drawn)
        nest = {"unit": "cells", "rep_word": "replicate"} if form == "superplot" else None
        legend = FS.group_legend(the_title, unit, [(g, len(by_g[g])) for g in order],
                                 "dots" if form == "strip" else form, err_kind, tinfo, nested=nest,
                                 summary=(det["summary"] != "none" and form != "strip") or form == "superplot",
                                 violin_lines=det["violin_lines"] if form == "violin" else "none",
                                 open_points=opened and form != "superplot")
        if pairs:
            legend += (f" Lines join the samples of the same {pair_field} (the recorded “{pair_field}” column)."
                       if pair_field and pair_field.lower() != "subject" else " Lines join the samples of the same subject.")
        if test is not None:
            legend += f" (Stored result {test['p_id']}.)"
            if drawn and len(order) == 2 and sty["brackets"] == "significant":
                legend += " Pairs with P ≥ 0.05 are not drawn."
            if drawn and sty["p_format"] == "stars":
                legend += f" {STAR_KEY}" + (f"; {sty['ns_text']}, not significant." if sty.get("show_ns") else ".")
        elif len(order) > 1:
            small = min(len(by_g[g]) for g in order)
            legend += (f" No test: fewer than 3 {unit} in a group (n = {small})." if small < 3 else
                       " No statistical test was stored for this value.")
    else:
        legend = (f"{the_title}, one {'bar' if form == 'bar' else 'dot'} per sample ({len(samples)} samples; no groups "
                  "were recorded, so no group statistics).")
    if test is not None and gfield and qci is not None:
        legend += f" {FS.two_sided(test['test'])}, {_fmt_p(test['p'])} (stored result {test['p_id']})."
    exc = [s for s in values if s in rd.excluded]
    if exc:
        legend += " Excluded: " + "; ".join(f"{s} ({rd.excluded[s]})" for s in exc) + "."
    if vid:
        legend += f" Values: stored results {vid.replace('{sample}', '<sample>')}."
    return {"id": pid, "kind": "results", "title": the_title, "legend": legend, "files": files, "checks": checks}


def _sheet_text(rd):
    """The experiment sheet as written (what a sample is: mice, donors, wells)."""
    for name in ("sheet.md", "experiment.md"):
        for base in (rd.dir, Path(rd.meta.get("data_dir") or "")):
            try:
                return (base / name).read_text(errors="replace")[:20000]
            except OSError:
                continue
    return ""


def flow_gating_panel(rd, style, out_dir):
    """The gating hierarchy with the final cuts, one small density plot per threshold gate (all samples overlaid)
    and one hexbin density of the parent with the gate outline per 2-D gate (a representative sample)."""
    ops = (rd.recipe.get("flow") or {}).get("ops", [])
    if not ops:
        return None
    data = Path(rd.meta.get("data_dir") or "")
    fcs = sorted(data.glob("*.fcs")) if data.is_dir() else []
    if not fcs:
        return None
    from .assays.flow import replay
    tmp = out_dir / ".replay"
    try:
        fs = replay({"ops": ops}, fcs, ArtifactStore(tmp))
    except Exception:  # noqa: BLE001 - a figure must not fail the run view
        return None
    gates = [(n, g) for n, g in fs.gates.items() if g.get("rules") or g.get("kind") == "2d"]
    if not gates:
        return None
    from . import figcharts as FC
    n2 = sum(1 for _, g in gates if g.get("kind") == "2d")
    opts = FC.flow_options(n2, len(gates) - n2)
    mode, asked, row = FC.resolve(_edits(), "flow_gating", "flow", opts, "flow_density")
    PANEL_META["flow_gating"] = {"kind": "gating", **FC.meta("flow", opts, mode, asked)}
    pal = palette_of(style)
    from matplotlib.ticker import MaxNLocator
    plt = _plt(style)
    samples = [s for s in fs.samples if s not in rd.excluded]
    has_1d = any(g.get("kind") != "2d" for _, g in gates)
    show_key = has_1d and len(samples) <= 8
    cols = min(3 if style["width_mm"] >= 110 else 2, len(gates) + int(show_key))
    rows = math.ceil(len(gates) / cols)
    key_cell = show_key and len(gates) < rows * cols         # an empty cell holds the sample key
    w = _width_in(style)
    cell_h = min(w / cols * 0.8, 1.6)
    fig, axes = plt.subplots(rows, cols, figsize=(w, cell_h * rows + (0 if key_cell or not show_key else 0.3)),
                             squeeze=False, layout="constrained")
    shown_2d = {}
    handles = []
    for k, (name, g) in enumerate(gates):
        ax = axes[k // cols][k % cols]
        if g.get("kind") == "2d":
            shown_2d[name] = _gate_2d_axes(ax, fs, name, g, samples, pal, style, mode)
            continue
        r = g["rules"][0]
        idx = fs.channel_index(r["channel"])
        ymax = 0.0
        for i, s in enumerate(samples):
            if name not in fs.pops[s] or g["parent"] not in fs.pops[s]:
                continue
            v = fs._values(s, idx, g["parent"])
            if len(v) < 2:
                continue
            lo, hi = np.percentile(v, [0.5, 99.5])
            c = pal[i % len(pal)]
            if mode == "flow_hist":                  # events per bin, normalised to the tallest bin (% of max)
                h, e = np.histogram(v, bins=64, range=(lo, hi))
                h = h / max(h.max(), 1) * 100.0
                ln, = ax.step(e[:-1], h, where="post", lw=0.8, color=c, label=s)
            else:
                h, e = np.histogram(v, bins=100, range=(lo, hi), density=True)
                ln, = ax.plot((e[:-1] + e[1:]) / 2, h, lw=0.8, color=c, label=s)
            if len(handles) < len(samples) and s not in [x.get_label() for x in handles]:
                handles.append(ln)
            ymax = max(ymax, float(np.max(h[3:])) if len(h) > 3 else float(np.max(h)))   # ignore a pile-up at the floor
            th = g["thresholds"].get(s, {}).get(r["channel"])
            if th is not None:
                ax.axvline(th, color=c, ls="--", lw=0.7)
        if ymax > 0:
            ax.set_ylim(0, ymax * 1.15)
        ax.set_title(_gate_words(fs, name, g, r), fontsize=_pt(style, -1), loc="left")
        ax.set_xlabel(_flow_axis(fs, idx), fontsize=_pt(style, -1))
        ax.set_ylabel("% of max" if mode == "flow_hist" else "density", fontsize=_pt(style, -1))
        if mode == "flow_hist":
            ax.set_ylim(0, 105)
            ax.set_yticks([0, 50, 100])
        else:
            ax.set_yticks([])
        ax.xaxis.set_major_locator(MaxNLocator(nbins=4))
    for k in range(len(gates), rows * cols):
        axes[k // cols][k % cols].axis("off")
    if show_key and handles:
        order = {s: i for i, s in enumerate(samples)}
        handles.sort(key=lambda x: order.get(x.get_label(), 0))
        if key_cell:
            kax = axes[(rows * cols - 1) // cols][(rows * cols - 1) % cols]
            kax.legend(handles=handles, title="sample", loc="center left", fontsize=_pt(style, -1),
                       title_fontsize=_pt(style, -1), alignment="left")
        else:
            fig.legend(handles=handles, loc="outside lower center", ncol=min(len(handles), 6), fontsize=_pt(style, -1))
    files = _save(plt, fig, out_dir, "flow_gating")
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    th_txt, txt_2d = [], []
    for name, g in gates:
        if g.get("kind") == "2d":
            txt_2d.append(_gate_2d_legend(fs, name, g, samples, shown_2d.get(name)))
            continue
        r = g["rules"][0]
        vals = [g["thresholds"].get(s, {}).get(r["channel"]) for s in samples]
        vals = [v for v in vals if v is not None]
        if vals:
            th_txt.append(f"{name} {r['op']} {min(vals):.3g}" + (f"-{max(vals):.3g}" if max(vals) != min(vals) else ""))
    legend = "Gating strategy."
    if th_txt:
        legend += ((" Threshold panels show a histogram of the gated channel inside the parent population (events "
                    "per bin as % of the tallest bin), one line per sample," if mode == "flow_hist" else
                    " Threshold panels show the density of the gated channel inside the parent population, one "
                    "line per sample,") + " with that sample's final cut (dashed): " + "; ".join(th_txt) + ".")
    if txt_2d:
        how = {"flow_dot": "every event of the parent population as a dot",
               "flow_contour": "contour lines of the parent population's event density (log-spaced levels; events "
                               "outside the lowest level as dots)"}.get(mode, "the density of the parent population "
                                                                             "(hexagonal bins, log scale)")
        legend += f" Two-dimensional panels show {how} for one representative sample with the gate outline: " + \
            " ".join(txt_2d)
    rv = _read_json(rd.dir / "reviews.json", []) or []
    if any(r["request"]["kind"] == "gates" and r.get("response") for r in rv):
        legend += " Gates were reviewed by the investigator."
    return {"id": "flow_gating", "kind": "method", "title": "Gating strategy", "legend": legend, "files": files,
            **({"checks": [row]} if row else {})}


def _poly_txt(p):
    return "[" + ", ".join(f"({x:.3g}, {y:.3g})" for x, y in p) + "]"


def _flow_axis(fs, idx):
    """A flow channel as an axis label: its stain (or detector) and the scale the values are on, e.g. 'CD3 FITC
    (asinh)' or 'PI (linear)'."""
    first = next(iter(fs.samples.values()))
    pnn = first.pnn[idx]
    t = fs.transforms.get(pnn)
    if t:
        scale = t["kind"]
    else:
        amp = str(first.text.get(f"p{idx + 1}e", "0,0")).split(",")[0].strip()
        scale = "log, as stored" if amp not in ("", "0", "0.0") else "linear"
    return f"{fs.panel.get(pnn) or pnn} ({scale})"


def _gate_words(fs, name, g, r):
    """A threshold gate's header in words: 'T: CD3 above cut' and, under it, 'within live'."""
    pnn = r["channel"]
    try:
        pnn = next(iter(fs.samples.values())).pnn[fs.channel_index(r["channel"])]
    except Exception:  # noqa: BLE001 - a header is not worth failing a figure
        pass
    stain = fs.panel.get(pnn) or str(r["channel"])
    marker = stain.split()[0] if stain.split() else stain
    side = "above" if r["op"] in (">", ">=") else "below"
    more = f" (+{len(g['rules']) - 1} rule{'s' if len(g['rules']) > 2 else ''})" if len(g.get("rules") or []) > 1 else ""
    head = f"{name}: {marker} {side} cut{more}"
    return head if g["parent"] == "root" else f"{head}\nwithin {g['parent']}"


def flow_events(ax, vx, vy, mode="flow_density"):
    """The events of a two-channel plot as the chart type asks: density (hexagonal bins, log scale; the default),
    every event as a dot, or contour lines of the density with the events outside the lowest level as dots."""
    vx, vy = np.asarray(vx, float), np.asarray(vy, float)
    if len(vx) < 2:
        return
    if mode == "flow_dot":
        ax.scatter(vx, vy, s=0.5, color="#3A3A3A", alpha=0.45, linewidths=0, rasterized=True)
        return
    if mode == "flow_contour":
        H, xe, ye = np.histogram2d(vx, vy, bins=48)
        top = H.max()
        if top >= 4:
            levels = np.geomspace(max(1.0, top / 256), top, 6)[:-1]
            ix = np.clip(np.searchsorted(xe, vx) - 1, 0, H.shape[0] - 1)
            iy = np.clip(np.searchsorted(ye, vy) - 1, 0, H.shape[1] - 1)
            out = H[ix, iy] < levels[0]
            ax.scatter(vx[out], vy[out], s=0.4, color="#9A9A9A", linewidths=0, rasterized=True)
            ax.contour((xe[:-1] + xe[1:]) / 2, (ye[:-1] + ye[1:]) / 2, H.T, levels=levels, colors="#2E2E2E",
                       linewidths=MIN_LW)
            return
    ax.hexbin(vx, vy, gridsize=60, bins="log", mincnt=1, cmap="Greys", linewidths=0)


def _gate_2d_axes(ax, fs, name, g, samples, pal, style, mode="flow_density"):
    """One 2-D gate: the parent's events for a representative sample (the median-sized one) as density, dots or
    contours (flow_events), its outline solid, other samples' different outlines dashed. Returns the sample shown."""
    have = [s for s in samples if name in fs.pops[s] and g["parent"] in fs.pops[s]]
    if not have:
        ax.axis("off")
        return None
    sizes = sorted(have, key=lambda s: int(fs.pops[s][g["parent"]].sum()))
    rep = sizes[len(sizes) // 2]
    ix, iy = fs.channel_index(g["x"]), fs.channel_index(g["y"])
    vx, vy = fs._values(rep, ix, g["parent"]), fs._values(rep, iy, g["parent"])
    flow_events(ax, vx, vy, mode)
    polys = {s: g["polygons"].get(s) for s in have if g["polygons"].get(s)}

    def outline(p, **kw):
        p = np.asarray(p, float)
        ax.plot(np.r_[p[:, 0], p[:1, 0]], np.r_[p[:, 1], p[:1, 1]], **kw)
    for i, s in enumerate(have):
        if s != rep and s in polys and polys[s] != polys.get(rep):
            outline(polys[s], color=pal[i % len(pal)], lw=0.6, ls="--")
    if rep in polys:
        outline(polys[rep], color=pal[0], lw=1.2)
    if len(vx) > 1:
        lo_x, hi_x = np.percentile(vx, [0.2, 99.8])
        lo_y, hi_y = np.percentile(vy, [0.2, 99.8])
        P = np.asarray([v for p in polys.values() for v in p], float) if polys else np.zeros((0, 2))
        if len(P):
            lo_x, hi_x = min(lo_x, P[:, 0].min()), max(hi_x, P[:, 0].max())
            lo_y, hi_y = min(lo_y, P[:, 1].min()), max(hi_y, P[:, 1].max())
        px, py = 0.04 * (hi_x - lo_x), 0.04 * (hi_y - lo_y)
        ax.set_xlim(lo_x - px, hi_x + px)
        ax.set_ylim(lo_y - py, hi_y + py)
    from matplotlib.ticker import MaxNLocator
    parent = "all events" if g["parent"] == "root" else g["parent"]
    ax.set_xlabel(_flow_axis(fs, ix), fontsize=_pt(style, -1))
    ax.set_ylabel(_flow_axis(fs, iy), fontsize=_pt(style, -1))
    ax.set_title(f"{name}: {g['shape']} gate\nwithin {parent} ({rep})", fontsize=_pt(style, -1), loc="left")
    ax.tick_params(labelsize=_pt(style, -1))
    ax.xaxis.set_major_locator(MaxNLocator(nbins=4))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=4))
    return rep


def _gate_2d_legend(fs, name, g, samples, rep):
    have = [s for s in samples if g["polygons"].get(s)]
    x, y = fs.panel.get(g["x"], g["x"]), fs.panel.get(g["y"], g["y"])
    txt = f"{name}: {g['shape']} on {x} vs {y}" + (f" (shown: {rep})" if rep else "")
    distinct = {json.dumps(g["polygons"][s]) for s in have}
    if len(distinct) > 1:
        txt += "; per-sample gates (vertices, gating scale): " + "; ".join(
            f"{s} {_poly_txt(g['polygons'][s])}" for s in have) + "."
    elif have:
        geo = g.get("geometry", {}).get(have[0])
        if g["shape"] == "ellipse" and geo:
            txt += (f"; the same ellipse in every sample (centre ({geo['center'][0]:.3g}, {geo['center'][1]:.3g}), "
                    f"half-axes {geo['axes'][0]:.3g} and {geo['axes'][1]:.3g}, angle {geo['angle']:.3g} deg).")
        else:
            txt += f"; the same {g['shape']} in every sample, vertices {_poly_txt(g['polygons'][have[0]])}."
    return txt


def elisa_curve_panels(rd, style, out_dir):
    out = []
    for name in sorted((rd.recipe.get("plates") or {})):
        cn = clean_id_part(name)
        std = rd.table(f"elisa/{cn}/standards")
        par = {k: rd.store.get(f"elisa/{cn}/fit/{k}") for k in "abcd"}
        if std is None or any(v is None for v in par.values()):
            continue
        a, b, c, d = (par[k].value for k in "abcd")
        lloq, uloq = rd.store.get(f"elisa/{cn}/lloq"), rd.store.get(f"elisa/{cn}/uloq")
        plt, (fig, ax) = _fig(style, 0.75)
        x = std["conc"].astype(float)
        y = std["od_mean"].astype(float) if "od_mean" in std else std.iloc[:, 2].astype(float)
        ok = x > 0
        ax.scatter(x[ok], y[ok], s=14, color=base_palette(style)[0], zorder=3, label="standards")
        xs = np.logspace(np.log10(x[ok].min() / 2), np.log10(x[ok].max() * 2), 200)
        ax.plot(xs, d + (a - d) / (1 + (xs / c) ** b), color="black", lw=0.8, label="4PL fit")
        if lloq is not None and uloq is not None and np.isfinite(lloq.value) and np.isfinite(uloq.value):
            ax.axvspan(lloq.value, uloq.value, color="#cccccc", alpha=0.3, lw=0, label="quantifiable range")
        units = unit_text((rd.recipe["plates"][name] or {}).get("units", ""), conc=True)
        ax.set_xscale("log")
        _log_axis(ax, "x")
        lab = (style["labels"] or {}).get(f"elisa_curve_{name}", {})
        ax.set_xlabel(lab.get("xlabel") or (f"concentration ({units})" if units else "concentration"))
        ax.set_ylabel(lab.get("ylabel") or "OD (blank-subtracted)")
        _title(ax, lab, style)
        ax.legend(loc="upper left")
        files = _save(plt, fig, out_dir, f"elisa_curve_{cn}")
        r2 = rd.store.get(f"elisa/{cn}/fit/r2")
        legend = (f"{name} standard curve: mean blank-subtracted OD of each standard (dots) and the four-parameter "
                  f"logistic fit (line){f', R² = {r2.value:.3f}' if r2 is not None else ''}. Shaded: the quantifiable range"
                  + (f" ({lloq.value:.3g}-{uloq.value:.3g} {units})" if lloq is not None and uloq is not None else "")
                  + "; samples outside it are reported as below or above the limit, not extrapolated.")
        out.append({"id": f"elisa_curve_{cn}", "kind": "method", "title": f"{name} standard curve", "legend": legend,
                    "files": files})
    return out


def _scrna_composition(rd, style, out_dir, pid="scrna_composition"):
    t = rd.table("scrna/annotation/proportions")
    if t is None or not {"sample", "cell_type", "pct_of_cells"} <= set(t.columns):
        return None
    t = t[~t["sample"].astype(str).isin(rd.excluded)]
    wide = t.pivot_table(index="sample", columns="cell_type", values="pct_of_cells", fill_value=0)
    wide = wide[wide.mean().sort_values(ascending=False).index]
    plt, (fig, ax) = _fig(style, 0.8)
    pal = base_palette(style)                    # cell types, not groups
    bottom = np.zeros(len(wide))
    for i, ct in enumerate(wide.columns):
        ax.bar(range(len(wide)), wide[ct].values, bottom=bottom, color=pal[i % len(pal)] if i < len(pal) else "#bbbbbb",
               label=ct if i < 10 else None, width=0.7, edgecolor="white", linewidth=MIN_LW)
        bottom += wide[ct].values
    _xlabels(ax, range(len(wide)), list(wide.index), style)
    lab = (style["labels"] or {}).get(pid, {})
    ax.set_ylabel(lab.get("ylabel") or "% of cells")
    _title(ax, lab, style)
    ax.legend(bbox_to_anchor=(1.02, 1), loc="upper left")
    files = _save(plt, fig, out_dir, pid)
    legend = ("Cell-type composition per sample (% of each sample's cells that passed QC), from the stored annotation"
              + (f"; excluded samples: {', '.join(rd.excluded)}" if rd.excluded else "") + ". Samples are the replicates.")
    return {"id": pid, "kind": "method", "title": "Cell-type composition", "legend": legend, "files": files}


def _type_colors(types, style):
    """A color per cell type: the palette for the first ones, then a tab20-like extension, gray for unknown."""
    import matplotlib
    pal = base_palette(style) + [matplotlib.colors.to_hex(matplotlib.cm.tab20(i)) for i in range(20)]
    out, k = {}, 0
    for ct in types:
        if str(ct).lower() in ("unknown", "unassigned", "nan"):
            out[ct] = "#c8c8c8"
        else:
            out[ct] = pal[k % len(pal)]
            k += 1
    return out


def _scrna_umap(rd, style, out_dir, pid="scrna_umap"):
    t = rd.table("scrna/annotation/umap")
    if t is None or not {"umap1", "umap2", "cell_type"} <= set(t.columns):
        return None
    order = t["cell_type"].value_counts().index.tolist()
    col = _type_colors(order, style)
    plt, (fig, ax) = _fig(style, 0.85)
    size = max(0.3, min(4.0, 3000 / max(1, len(t))))
    for ct in reversed(order):                         # the largest types drawn first, small ones on top
        m = t["cell_type"] == ct
        ax.scatter(t.loc[m, "umap1"], t.loc[m, "umap2"], s=size, color=col[ct], linewidths=0, rasterized=True)
    for ct in order:                                   # label each type at its median position
        m = t["cell_type"] == ct
        if m.sum() >= max(20, 0.005 * len(t)):
            ax.text(t.loc[m, "umap1"].median(), t.loc[m, "umap2"].median(), ct, fontsize=_pt(style, -1),
                    ha="center", va="center", weight="bold",
                    bbox={"boxstyle": "round,pad=0.15", "fc": "white", "ec": "none", "alpha": 0.6})
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_xlabel("UMAP 1")
    ax.set_ylabel("UMAP 2")
    ax.spines[["left", "bottom"]].set_visible(True)
    lab = (style["labels"] or {}).get(pid, {})
    _title(ax, lab, style)
    files = _save(plt, fig, out_dir, pid)
    a = rd.store.get("scrna/annotation/umap")
    legend = (f"UMAP of {len(t):,} cells colored by the stored cell-type labels ({len(order)} types); "
              + (a.label if a is not None and a.label else "") + ". Coordinates are a 2-D view of the neighbour graph "
              "used for clustering; distances between groups are not quantitative.")
    return {"id": pid, "kind": "method", "title": "Cell types (UMAP)", "legend": legend, "files": files}


def _scrna_dotplot(rd, style, out_dir, pid="scrna_dotplot"):
    t = rd.table("scrna/annotation/dotplot")
    if t is None or not {"cell_type", "gene", "mean_expr", "pct_expr"} <= set(t.columns) or t.empty:
        return None
    genes = list(dict.fromkeys(t["gene"].astype(str)))
    types = list(t.drop_duplicates("cell_type").sort_values("n_cells", ascending=False)["cell_type"].astype(str)) \
        if "n_cells" in t else sorted(t["cell_type"].astype(str).unique())
    plt, (fig, ax) = _fig(style, max(0.62, 0.06 * len(types) + 0.42))
    w = t.pivot_table(index="cell_type", columns="gene", values="mean_expr").reindex(index=types, columns=genes)
    scaled = (w - w.min()) / (w.max() - w.min()).replace(0, 1)          # each gene scaled 0-1 across types
    pct = t.pivot_table(index="cell_type", columns="gene", values="pct_expr").reindex(index=types, columns=genes)
    yy, xx = np.meshgrid(range(len(types)), range(len(genes)), indexing="ij")
    sc = ax.scatter(xx.ravel(), yy.ravel(), s=(pct.values.ravel() / 100) * 40 + 0.5, c=scaled.values.ravel(),
                    cmap=FS.PALETTES[style["continuous"]]["cmap"] if style.get("continuous") else "Blues", vmin=0,
                    vmax=1, edgecolors="#777777", linewidths=MIN_LW)
    # gene names get the full width (one per column, never overlapping); the keys go underneath
    slot = (_width_in(style) - 1.0) * 72 / max(len(genes), 1)
    ax.set_xticks(range(len(genes)), genes, rotation=90, fontsize=MIN_PT if slot < _pt(style, -1) * 1.25 else
                  _pt(style, -1), style="italic")
    ax.set_yticks(range(len(types)), types, fontsize=_pt(style, -1))
    ax.set_xlim(-0.6, len(genes) - 0.4)
    ax.set_ylim(len(types) - 0.5, -0.5)
    ax.spines[["top", "right"]].set_visible(False)
    cb = fig.colorbar(sc, ax=ax, location="bottom", shrink=0.32, aspect=10, pad=0.02, anchor=(0.9, 1.0))
    cb.set_label("scaled mean expression", fontsize=_pt(style, -1))
    cb.ax.tick_params(labelsize=_pt(style, -1))
    cb.set_ticks([0, 0.5, 1])
    from matplotlib.lines import Line2D
    sizes = [Line2D([], [], ls="none", marker="o", color="#888888", ms=math.sqrt(v / 100 * 40 + 0.5), label=f"{v}%")
             for v in (25, 50, 100)]
    cb.ax.legend(handles=sizes, title="% expressing", loc="center right", bbox_to_anchor=(-0.35, 0.0), ncol=3,
                 fontsize=_pt(style, -1), title_fontsize=_pt(style, -1), handletextpad=0.2, columnspacing=0.8)
    lab = (style["labels"] or {}).get(pid, {})
    _title(ax, lab, style)
    files = _save(plt, fig, out_dir, pid)
    legend = (f"Top cluster markers ({len(genes)} genes) across the {len(types)} cell types: dot size is the % of the "
              "type's cells with the gene detected, color the mean log-normalized expression scaled 0-1 per gene "
              "(stored table scrna/annotation/dotplot).")
    PANEL_META[pid] = {**PANEL_META.get(pid, {}), "map": "sequential"}       # the Colours section's sequential map
    return {"id": pid, "kind": "method", "title": "Marker genes", "legend": legend, "files": files}


# the scRNA panels: each can be drawn as any of the three views its stored tables allow (Format > Chart type)
SCRNA_NATURAL = {"scrna_umap": "embedding", "scrna_dotplot": "dotplot", "scrna_composition": "composition"}


def _scrna_has(rd):
    um, dp, pr = (rd.table(f"scrna/annotation/{k}") for k in ("umap", "dotplot", "proportions"))
    return {"embedding": um is not None and {"umap1", "umap2", "cell_type"} <= set(um.columns),
            "dotplot": dp is not None and not dp.empty and {"cell_type", "gene", "mean_expr", "pct_expr"} <= set(dp.columns),
            "composition": pr is not None and {"sample", "cell_type", "pct_of_cells"} <= set(pr.columns)}


def _scrna_panel(rd, style, out_dir, pid):
    from . import figcharts as FC
    if not _want(pid):
        return None
    has = _scrna_has(rd)
    natural = SCRNA_NATURAL[pid]
    if not has[natural]:                            # the panel exists when its own table does, as before
        return None
    opts = FC.scrna_options(has["embedding"], has["dotplot"], has["composition"])
    chart, asked, row = FC.resolve(_edits(), pid, "scrna", opts, natural)
    p = {"embedding": _scrna_umap, "dotplot": _scrna_dotplot, "composition": _scrna_composition}[chart](
        rd, style, out_dir, pid)
    if p:
        PANEL_META[pid] = {**PANEL_META.get(pid, {}), **FC.meta("scrna", opts, chart, asked)}
        if row:
            p["checks"] = [row]
    return p


def scrna_umap_panel(rd, style, out_dir):
    return _scrna_panel(rd, style, out_dir, "scrna_umap")


def scrna_dotplot_panel(rd, style, out_dir):
    return _scrna_panel(rd, style, out_dir, "scrna_dotplot")


def scrna_composition_panel(rd, style, out_dir):
    return _scrna_panel(rd, style, out_dir, "scrna_composition")


def _wb_strip(rd, blot, rows_px, lanes_df, pad_x=4):
    """The stored display image of a blot cropped to image rows rows_px=(top, bottom) and the given lanes:
    (crop array, (x0, x1, y0, y1) in image px, scale)."""
    from skimage.io import imread
    img_a = rd.store.get(f"wb/{blot}/image")
    if img_a is None or not (rd.dir / img_a.path).exists():
        return None
    sc = float((img_a.provenance or {}).get("scale") or 1.0)
    im = imread(rd.dir / img_a.path)
    if im.ndim == 3:
        im = im[..., 0]
    W = int((img_a.provenance or {}).get("width_px") or im.shape[1] / sc)
    H = int((img_a.provenance or {}).get("height_px") or im.shape[0] / sc)
    x0 = max(0, int(lanes_df["x0"].min()) - pad_x)
    x1 = min(W, int(lanes_df["x1"].max()) + pad_x)
    y0, y1 = max(0, int(rows_px[0])), min(H, int(rows_px[1]))
    crop = im[int(y0 * sc):max(int(y1 * sc), int(y0 * sc) + 1), int(x0 * sc):max(int(x1 * sc), int(x0 * sc) + 1)]
    return crop, (x0, x1, y0, y1), sc


def westernblot_panels(rd, style, out_dir):
    """A representative-blot panel per normalized target: the target's band strip (and its loading control's, or
    the total-protein lanes) cropped from the stored blot image, lane labels on top and molecular-weight marks
    from the ladder on the left, next to the stored normalized values per lane."""
    out = []
    ops = ((rd.recipe.get("assays") or {}).get("westernblot") or {}).get("ops") or []
    norms = {}
    for o in ops:
        if o.get("op") == "normalize":
            norms[(o["target_blot"], clean_id_part(str(o["target"]).lower()))] = o
    for (blot, tname), o in sorted(norms.items()):
        nt = rd.table(f"wb/{blot}/{tname}/normalized")
        bt = rd.table(f"wb/{blot}/{tname}/bands")
        lt = rd.table(f"wb/{blot}/lanes")
        if nt is None or bt is None or lt is None or "top" not in bt:
            continue
        lanes_used = lt[lt.lane.isin(nt.lane)]
        lad = rd.table(f"wb/{blot}/ladder")
        lad_lane = lt[lt.role == "ladder"]
        show_lanes = pd.concat([lad_lane, lanes_used]) if lad is not None and len(lad_lane) else lanes_used
        tdisp = str(o["target"])
        hbox = float((bt["bottom"] - bt["top"]).median())
        pad = max(6.0, 0.5 * hbox)
        t_rows = (bt["top"].min() - pad, bt["bottom"].max() + pad)
        strip_t = _wb_strip(rd, blot, t_rows, show_lanes)
        if strip_t is None:
            continue
        loading = clean_id_part(str(o["loading"]).lower())
        tp = loading in TOTAL_PROTEIN
        lblot = o["loading_blot"]
        strip_l, lname = None, ("total protein" if tp else str(o["loading"]))
        if tp:
            tpt = rd.table(f"wb/{lblot}/total_protein")
            if tpt is not None and len(tpt):
                llt = rd.table(f"wb/{lblot}/lanes")      # the same lanes as the target strip, so the strips line up
                ll = llt[llt.lane.isin(show_lanes.lane)] if llt is not None and "x0" in llt else None
                strip_l = _wb_strip(rd, lblot, (tpt["y0"].min(), tpt["y1"].max()),
                                    ll if ll is not None and len(ll) == len(show_lanes) else tpt)
        else:
            lbt = rd.table(f"wb/{lblot}/{loading}/bands")
            llt = rd.table(f"wb/{lblot}/lanes")
            if lbt is not None and llt is not None and "top" in lbt:
                lpad = max(6.0, 0.5 * float((lbt["bottom"] - lbt["top"]).median()))
                ll = llt[llt.lane.isin(show_lanes.lane)]
                strip_l = _wb_strip(rd, lblot, (lbt["top"].min() - lpad, lbt["bottom"].max() + lpad), ll)
        # one column: the band strip with the lane labels once above it, the loading strip, and under them the
        # normalized value of each lane as a bar at that lane's position
        plt = _plt(style)
        crop, (x0, x1, y0, y1), sc = strip_t
        w = _width_in(style)
        h_t, h_l, h_b = 0.42, ((0.42 if tp else 0.3) if strip_l else 0.0), 1.15
        hr = [h_t] + ([h_l] if strip_l else []) + [h_b]
        fig = plt.figure(figsize=(w, sum(hr) + 0.75), layout="constrained")
        gs = fig.add_gridspec(len(hr), 1, height_ratios=hr)
        small = _pt(style, -1)
        ax_t = fig.add_subplot(gs[0])
        ax_t.imshow(crop, cmap="gray", vmin=0, vmax=255, extent=(x0, x1, y1, y0), aspect="auto")
        centers = {int(r.lane): (r.x0 + r.x1) / 2 for r in show_lanes.itertuples()}
        ax_t.set_xticks(list(centers.values()))
        labels = [("MW" if r.role == "ladder" else (str(r.label) if isinstance(r.label, str) and r.label else str(r.lane)))
                  for r in show_lanes.itertuples()]
        ax_t.xaxis.tick_top()
        slot = w * 72 * 0.78 / max(len(labels), 1)                   # points per lane
        if max(len(x) for x in labels) * small * 0.56 <= slot * 0.92:
            ax_t.set_xticklabels(labels, fontsize=small)
        else:
            ax_t.set_xticklabels(labels, rotation=45, ha="left", va="bottom", rotation_mode="anchor", fontsize=small)
        ax_t.tick_params(length=0)
        if lad is not None and len(lad):
            vis = lad[(lad.row >= y0) & (lad.row <= y1)]
            ax_t.set_yticks(list(vis.row))
            ax_t.set_yticklabels([f"{k:g}" for k in vis.kda], fontsize=small)
            ax_t.set_ylabel(f"{tdisp}\n(kDa)", fontsize=small, rotation=0, ha="right", va="center")
        else:
            ax_t.set_yticks([])
            ax_t.set_ylabel(tdisp, fontsize=small, rotation=0, ha="right", va="center")
        for sp in ax_t.spines.values():
            sp.set_visible(True)
            sp.set_linewidth(MIN_LW)
        if strip_l:
            ax_l = fig.add_subplot(gs[1])
            crop, (lx0, lx1, ly0, ly1), _ = strip_l
            ax_l.imshow(crop, cmap="gray", vmin=0, vmax=255, extent=(lx0, lx1, ly1, ly0), aspect="auto")
            ax_l.set_xticks([])
            ax_l.set_yticks([])
            ax_l.set_ylabel(lname.replace("total protein", "total\nprotein"), fontsize=small, rotation=0, ha="right",
                            va="center")
            for sp in ax_l.spines.values():
                sp.set_visible(True)
                sp.set_linewidth(MIN_LW)
        ax_b = fig.add_subplot(gs[-1])
        names = [(str(r.label) if isinstance(r.label, str) and r.label else f"lane {r.lane}") for r in nt.itertuples()]
        vals = [float(v) if pd.notna(v) else 0.0 for v in pd.to_numeric(nt["normalized"], errors="coerce")]
        pal = base_palette(style)
        lane_w = float(np.median(show_lanes.x1 - show_lanes.x0)) if len(show_lanes) else 1.0
        xs = [centers.get(int(r.lane), np.nan) for r in nt.itertuples()]
        ax_b.bar(xs, vals, width=0.7 * lane_w, color=pal[0], alpha=0.6, edgecolor=pal[0], linewidth=MIN_LW)
        for xi, r in zip(xs, nt.itertuples()):
            if pd.isna(pd.to_numeric(r.normalized, errors="coerce")):
                ax_b.text(xi, 0.02, "n/q", ha="center", va="bottom", fontsize=small, rotation=90)
        ax_b.axhline(1.0, color="black", lw=MIN_LW, ls=":")
        ax_b.set_xlim(x0, x1)
        ax_b.set_xticks([])
        ax_b.set_ylim(bottom=0)
        lab = (style["labels"] or {}).get(f"wb_blot_{clean_id_part(blot)}_{tname}", {})
        _ylabel(ax_b, lab.get("ylabel") or f"{tdisp} / {lname}\n(relative to control)", style, fontsize=small)
        pid = f"wb_blot_{clean_id_part(blot)}_{clean_id_part(tname)}"
        title = lab.get("title") or f"{tdisp} ({blot})"
        _title(ax_t, lab, style)
        fig.align_ylabels([ax_b])
        files = _save(plt, fig, out_dir, pid)
        nq = [n for n, r in zip(names, nt.itertuples()) if pd.isna(pd.to_numeric(r.normalized, errors="coerce"))]
        legend = (f"{title}. Top: the {tdisp} band strip cropped from the analyzed image ({blot}), with the "
                  + ("total-protein lanes of the same membrane" if tp else f"{pretty(lname)} bands")
                  + (f" ({lblot})" if lblot != blot else "") + " below"
                  + (" and molecular weights from the ladder lane (kDa)" if lad is not None and len(lad) else "")
                  + "; display contrast only, quantification used the raw pixels. Bars, under their lanes: "
                  + f"{tdisp} normalized to {lname} in each lane, relative to control lane(s) "
                  + f"{', '.join(map(str, o.get('control_lanes') or [1]))} (dotted line = 1); stored results "
                  + f"wb/{blot}/lane<k>/{tname}/normalized."
                  + (f" Not quantified (saturated, missing or excluded): {', '.join(nq)}." if nq else ""))
        out.append({"id": pid, "kind": "results", "title": title, "legend": legend, "files": files})
    return out


def qpcr_group_ci(rd, vid, order):
    """{group: (fold change, ci low, ci high, p)} stored by qpcr_relative_expression for a per-sample fold-change
    series (vid qpcr/<target>/{sample}/fold_change), or None when it is not one or nothing is stored."""
    m = re.match(r"^qpcr/([^/]+)/\{sample\}/fold_change$", vid or "")
    if not m:
        return None
    out = {}
    for g in order:
        G = f"qpcr/{m.group(1)}/group/{clean_id_part(g)}"
        fc = rd.store.get(G + "/fold_change")
        if fc is None or fc.value is None or not np.isfinite(fc.value):
            continue
        get = lambda k: (lambda a: a.value if a is not None and a.value is not None and np.isfinite(a.value)  # noqa: E731
                         else None)(rd.store.get(f"{G}/{k}"))
        out[g] = (float(fc.value), get("fc_ci_low"), get("fc_ci_high"), get("p"))
    return out or None


def qpcr_melt_panels(rd, style, out_dir):
    """One panel per target: -dF/dT of every well (samples, standards, NTCs), the reference Tm, flagged wells."""
    cur, pk = rd.table("qpcr/melt_curves"), rd.table("qpcr/melt_peaks")
    if cur is None or pk is None or cur.empty:
        return []
    pal = palette_of(style)
    out = []
    info = pk.set_index(["well", "target"])
    for t, g in cur.groupby("target"):
        tid = f"qpcr_melt_{clean_id_part(t)}"
        lab = (style["labels"] or {}).get(tid, {})
        plt, (fig, ax) = _fig(style, 0.7)
        n_flag, n_ntc, n = 0, 0, 0
        for well, gw in g.groupby("well"):
            r = info.loc[(well, t)] if (well, t) in info.index else None
            task = r["task"] if r is not None else "unknown"
            flag = str(r["flag"]) if r is not None and isinstance(r["flag"], str) else ""
            if r is not None and isinstance(r.get("excluded"), str) and r.get("excluded"):
                continue
            if task in ("ntc", "nrt"):
                color, ls, lw, z = pal[5 % len(pal)], "--", 0.8, 2
                n_ntc += 1
            elif flag:
                color, ls, lw, z = pal[1 % len(pal)], "-", 0.9, 3
                n_flag += 1
            else:
                color, ls, lw, z = "#9a9a9a", "-", 0.5, 1
            n += 1
            ax.plot(gw["temperature"], gw["dfdt"], color=color, ls=ls, lw=lw, zorder=z)
        tm = rd.store.get(f"qpcr/{clean_id_part(t)}/melt/tm_median")
        if tm is not None and tm.value is not None:
            ax.axvline(tm.value, color="black", lw=0.6, ls=":")
        ax.set_xlabel(lab.get("xlabel") or "temperature (°C)")
        ax.set_ylabel(lab.get("ylabel") or "−dF/dT")
        _title(ax, lab, style, str(t), loc="left")           # the target: the one thing the axes do not say
        from matplotlib.lines import Line2D
        handles = [Line2D([], [], color="#9a9a9a", lw=0.8, label="wells")]
        if n_flag:
            handles.append(Line2D([], [], color=pal[1 % len(pal)], lw=0.9, label="flagged"))
        if n_ntc:
            handles.append(Line2D([], [], color=pal[5 % len(pal)], lw=0.8, ls="--", label="NTC / no-RT"))
        ax.legend(handles=handles)
        files = _save(plt, fig, out_dir, tid)
        flagged = pk[(pk.target == t) & pk.flag.fillna("").astype(bool)]
        legend = (f"{t} melt curves: the negative first derivative of fluorescence against temperature for {n} wells"
                  + (f" ({n_ntc} no-template or no-RT control{'s' if n_ntc != 1 else ''}, dashed)" if n_ntc else "")
                  + (f"; median product Tm {tm.value:.1f} °C (dotted line, stored result qpcr/{t}/melt/tm_median)"
                     if tm is not None and tm.value is not None else "")
                  + ". " + ("Flagged wells (orange): " + "; ".join(f"{r.well} {r.flag}" for r in flagged.head(10).itertuples())
                            + ("; ..." if len(flagged) > 10 else "") + "." if len(flagged) else
                            "No well has a second product or a Tm shift.")
                  + " Values: stored table qpcr/melt_peaks.")
        out.append({"id": tid, "kind": "method", "title": f"{t} melt curves", "legend": legend, "files": files})
    return out


def qpcr_stability_panel(rd, style, out_dir):
    """Reference-gene stability: geNorm M and NormFinder per candidate gene, and geNorm pairwise variation V."""
    t = rd.table("qpcr/reference_stability")
    if t is None or t.empty:
        return None
    v = rd.table("qpcr/genorm_v")
    has_nf = "normfinder" in t and t["normfinder"].notna().any()
    k = 1 + int(has_nf) + int(v is not None and not v.empty)
    pid = "qpcr_reference_stability"
    lab = (style["labels"] or {}).get(pid, {})
    plt = _plt(style)
    w = _width_in(style)
    has_v = v is not None and not v.empty
    # height from the number of genes, not the width: two genes need a short strip, not a mostly empty square
    h = max(0.95, 0.42 + 0.17 * len(t)) + (0.45 if has_v else 0.0)
    fig, axes = plt.subplots(1, k, figsize=(w, h), squeeze=False, layout="constrained")
    axes = axes[0]
    pal = base_palette(style)
    small = _pt(style, -1)
    tt = t.sort_values("genorm_M")
    cur = set(tt.loc[tt["current"].astype(str).str.lower() == "true", "gene"]) if "current" in tt else set()

    def bars(ax, tab, col, label):
        vals = pd.to_numeric(tab[col], errors="coerce")
        ax.barh(range(len(tab)), vals, height=0.62, color=[pal[0] if g in cur else "#9a9a9a" for g in tab["gene"]])
        ax.set_yticks(range(len(tab)), tab["gene"])
        ax.invert_yaxis()
        top = float(np.nanmax(vals)) if vals.notna().any() else 1.0
        for j, x in enumerate(vals):
            if np.isfinite(x):
                ax.annotate(f"{x:.3g}", (x, j), xytext=(2, 0), textcoords="offset points", va="center", ha="left",
                            fontsize=small, zorder=4, bbox={"boxstyle": "square,pad=0.1", "fc": "white", "ec": "none"})
        ax.set_xlabel(label)
        from matplotlib.ticker import MaxNLocator
        ax.xaxis.set_major_locator(MaxNLocator(nbins=4))
        ax.margins(y=0.15)
        return top
    ax = axes[0]
    top = bars(ax, tt, "genorm_M", "geNorm M")
    hi = max(top * 1.3, 0.6 if top < 0.5 else 1.1)            # room for the values and the 0.5 limit, no more
    ax.set_xlim(0, hi)
    lines = []
    for x, ls, name in ((0.5, ":", "dotted 0.5"), (1.0, "--", "dashed 1.0")):
        if x <= hi:
            ax.axvline(x, color="black", lw=MIN_LW, ls=ls)
            lines.append(name)
    i = 1
    if has_nf:
        tn = t.sort_values("normfinder")
        ax = axes[i]
        top_nf = bars(ax, tn, "normfinder", "NormFinder stability")
        ax.set_xlim(0, top_nf * 1.35 if top_nf > 0 else 1)
        i += 1
    if has_v:
        ax = axes[i]
        ax.bar(range(len(v)), v["V"], color="#9a9a9a")
        _xlabels(ax, range(len(v)), list(v["pair"]), style, fig_w_in=w / k)
        ax.axhline(0.15, color="black", lw=0.6, ls="--")
        ax.set_ylabel("pairwise variation V")
    _title(axes[0], lab, style)
    files = _save(plt, fig, out_dir, pid)
    rank = rd.store.get("qpcr/refs/genorm_ranking")
    nrec = rd.store.get("qpcr/refs/genorm_recommended_n")
    pair = rd.store.get("qpcr/refs/normfinder_best_pair")
    legend = ("Reference gene stability. geNorm gene stability M, the value at each bar (lower is more stable"
              + (f"; {' and '.join(lines)} line{'s' if len(lines) > 1 else ''}: the usual limit"
                 f"{'s' if len(lines) > 1 else ''} for homogeneous" + (" and heterogeneous" if len(lines) > 1 else "")
                 + " samples" if lines else "") + ")"
              + ("; NormFinder stability value (intra- and intergroup variation)" if has_nf else "")
              + ("; geNorm pairwise variation V_n/n+1 between normalization factors of n and n+1 genes (dashed: "
                 "0.15)" if v is not None and not v.empty else "")
              + ". " + (f"Reference genes used: {', '.join(sorted(cur))} (coloured). " if cur else "")
              + (f"geNorm ranking: {rank.value}. " if rank is not None else "")
              + (f"Genes needed (V < 0.15): {int(nrec.value)}. " if nrec is not None else "")
              + (f"NormFinder best pair: {pair.value}. " if pair is not None else "")
              + "Values: stored results qpcr/refs/<gene>/genorm_M and normfinder.")
    return {"id": pid, "kind": "method", "title": "Reference gene stability", "legend": legend, "files": files}


def platereader_panels(rd, style, out_dir):
    """Dose-response curves (stored 4PL fits over the measured means, relative or absolute IC50 stated, AUC), the
    standard curve with its LLOQ-ULOQ range, kinetic traces with their rates, protein concentrations, reporter folds."""
    out = []
    plates = sorted({a.id.split("/")[1] for a in rd.store.items.values() if a.id.startswith("plate/")})
    pal = palette_of(style)

    def val(aid):
        a = rd.store.get(aid)
        return a if a is not None else None
    for p in plates:
        comps = sorted({a.id.split("/")[2] for a in rd.store.items.values()
                        if a.id.startswith(f"plate/{p}/") and a.id.endswith("/doses")})
        got = dr_row = None
        if comps:                                  # Format > Chart type: the curves, or the stored IC50s with CIs
            from . import figpanels as FP
            dr_pid = f"plate_dr_{clean_id_part(p)}"
            chart, dr_row, dr_meta = FP.dose_chart(rd, dr_pid, p, comps, "curve")
            got = FP.ic50_forest(rd, style, out_dir, dr_pid, p, comps, dr_meta, dr_row) if chart == "ic50" else None
            if got:
                got.pop("layout_role", None)
                out.append(got)
            else:
                PANEL_META[dr_pid] = {**PANEL_META.get(dr_pid, {}), "kind": "dose", **dr_meta}
        if comps and not got:
            plt, (fig, ax) = _fig(style, 0.75)
            bits, types, ends = [], set(), []
            for i, c in enumerate(comps):
                t = rd.table(f"plate/{p}/{c}/doses")
                if t is None or t.empty:
                    continue
                ycol = next((k for k in t.columns if k.startswith("mean_")), None)
                scol = next((k for k in t.columns if k.startswith("sd_")), None)
                col = pal[i % len(pal)]
                ax.errorbar(t["conc"], t[ycol], yerr=t[scol] if scol else None, fmt="o", ms=3, color=col, capsize=2,
                            lw=0.7, label=c)
                ends.append([c, float(t["conc"].iloc[-1]), float(t[ycol].iloc[-1]), col])
                what = "ic50" if rd.store.get(f"plate/{p}/{c}/ic50") is not None or \
                    rd.store.get(f"plate/{p}/{c}/ic50_status") is not None else "ec50"
                W = what.upper()
                typ_a = val(f"plate/{p}/{c}/{what}_type")
                typ = typ_a.value if typ_a is not None else "relative"
                types.add(typ)
                ct = rd.table(f"plate/{p}/{c}/curve")
                g = {k: rd.store.get(f"plate/{p}/{c}/{k}") for k in ("top", "bottom", "hill", "ic50", "ec50")}
                mid = g["ic50"] or g["ec50"]
                if ct is not None and not ct.empty:
                    ax.plot(ct["conc"], ct[ct.columns[1]], color=col, lw=0.8)
                    ends[-1][1:3] = [float(ct["conc"].iloc[-1]), float(ct[ct.columns[1]].iloc[-1])]
                elif all(g[k] is not None and g[k].kind == "number" for k in ("top", "bottom", "hill")) and \
                        mid is not None and mid.kind == "number" and typ == "relative":
                    xs = np.logspace(np.log10(t["conc"].min()), np.log10(t["conc"].max()), 200)
                    top, bot, h = g["top"].value, g["bottom"].value, g["hill"].value
                    sign = 1 if what == "ic50" else -1
                    ax.plot(xs, bot + (top - bot) / (1 + (xs / mid.value) ** (sign * h)), color=col, lw=0.8)
                auc = val(f"plate/{p}/{c}/auc")
                auc_s = f", AUC {auc.value:.2f}" if auc is not None and auc.kind == "number" else ""
                if mid is not None:
                    if mid.kind == "number":
                        bits.append(f"{c} {typ} {W} {mid.value:.3g} {unit_text(mid.unit, conc=True)}{auc_s}")
                    else:
                        v = str(mid.value)
                        bits.append(f"{c} {typ} {W} {v} (outside the tested doses, not extrapolated){auc_s}" if v[:1] in "<>"
                                    else f"{c} {typ} {W} {v} (no point estimate: the data do not hold a curve that places it){auc_s}")
                    other = val(f"plate/{p}/{c}/{what}_{'abs' if typ == 'relative' else 'rel'}")
                    if other is not None:
                        ov = f"{other.value:.3g} {unit_text(other.unit, conc=True)}" if other.kind == "number" \
                            else str(other.value)
                        bits[-1] += f" ({'absolute' if typ == 'relative' else 'relative'} {W} {ov})"
            ax.set_xscale("log")
            _log_axis(ax, "x")
            ax.axhline(50, lw=MIN_LW, color="#999999", ls=":")
            lab = (style["labels"] or {}).get(f"plate_dr_{p}", {})
            md = next((rd.store.get(f"plate/{p}/{c}/max_dose") for c in comps if rd.store.get(f"plate/{p}/{c}/max_dose")), None)
            du = unit_text(md.unit, conc=True) if md is not None else ""
            ax.set_xlabel(lab.get("xlabel") or (f"dose ({du})" if du else "dose"))
            ax.set_ylabel(lab.get("ylabel") or "% of vehicle")
            _title(ax, lab, style)
            if not _direct_labels(ax, ends, style):
                ax.legend()
            defs = ("relative IC50 = the curve midpoint; absolute IC50 = the dose where the fitted curve crosses 50% "
                    f"(dotted line). Reported definition: {', '.join(sorted(types))}. ")
            out.append({"id": f"plate_dr_{clean_id_part(p)}", "kind": "results", "title": f"{p} dose-response",
                        "files": _save(plt, fig, out_dir, f"plate_dr_{clean_id_part(p)}"),
                        "legend": (f"{p}: response normalized to vehicle (100%) and positive control (0%), mean ± SD of "
                                   "replicate wells per dose, with the stored four-parameter logistic fit. " + defs
                                   + "AUC = area under the fitted curve over the tested log10 dose range as a fraction "
                                   "of 100% (1 = no effect). " + "; ".join(bits) + "."),
                        **({"checks": [dr_row]} if dr_row else {})})
        # standard curve with its quantifiable range
        st = rd.table(f"plate/{p}/curve/standards")
        fit = rd.table(f"plate/{p}/curve/fit")
        if st is not None and not st.empty and fit is not None and not fit.empty:
            plt, (fig, ax) = _fig(style, 0.75)
            model = val(f"plate/{p}/curve/model")
            lloq, uloq, r2 = val(f"plate/{p}/curve/lloq"), val(f"plate/{p}/curve/uloq"), val(f"plate/{p}/curve/r2")
            wt = val(f"plate/{p}/curve/weighting")
            sig = model is not None and str(model.value) in ("4pl", "5pl")
            pts = st[st["conc"] > 0] if sig else st
            ok = pts["within_criteria"].fillna(True).astype(bool) if "within_criteria" in pts else np.ones(len(pts), bool)
            ax.scatter(pts["conc"][ok], pts["signal_mean"][ok], s=12, color=pal[0], label="standards", zorder=3)
            if (~ok).any():
                ax.scatter(pts["conc"][~ok], pts["signal_mean"][~ok], s=12, facecolors="none", edgecolors=pal[5 % len(pal)],
                           label="outside 80-120% recovery / CV", zorder=3)
            ax.plot(fit["conc"], fit["signal"], color=pal[0], lw=0.8)
            if lloq is not None and uloq is not None:
                ax.axvspan(lloq.value, uloq.value, color="#888888", alpha=0.12, lw=0)
            if sig:
                ax.set_xscale("log")
                _log_axis(ax, "x")
            unit = unit_text(lloq.unit, conc=True) if lloq is not None else ""
            lab = (style["labels"] or {}).get(f"plate_std_{p}", {})
            ax.set_xlabel(lab.get("xlabel") or (f"concentration ({unit})" if unit else "concentration"))
            ax.set_ylabel(lab.get("ylabel") or "signal (blank-subtracted)")
            _title(ax, lab, style)
            ax.legend()
            pid = f"plate_std_{clean_id_part(p)}"
            out.append({"id": pid, "kind": "method", "title": f"{p} standard curve", "files": _save(plt, fig, out_dir, pid),
                        "legend": (f"{p}: mean signal of each standard and the stored {model.value if model else ''} fit"
                                   + (f" ({wt.value} weighting)" if wt is not None and wt.value != "none" else "")
                                   + (f", R² {r2.value:.4f}" if r2 is not None else "") + ". Shaded: the quantifiable "
                                   + (f"range LLOQ {lloq.value:g} to ULOQ {uloq.value:g} {unit}" if lloq and uloq else "range")
                                   + " (standards back-calculating within 80-120% with CV ≤ 20%, or the standard range "
                                   "when so set); samples outside it are reported as <LLOQ/>ULOQ, not extrapolated.")})
        # kinetic traces
        kc = rd.table(f"plate/{p}/kinetic/curves")
        if kc is not None and not kc.empty:
            plt, (fig, ax) = _fig(style, 0.75)
            conds = list(dict.fromkeys(kc["condition"]))
            bits, ends = [], []
            for i, c in enumerate(conds):
                t = kc[kc["condition"] == c]
                col = pal[i % len(pal)]
                ax.plot(t["time"], t["mean"], color=col, lw=0.9, label=c)
                ends.append((c, float(t["time"].iloc[-1]), float(t["mean"].iloc[-1]), col))
                if "sd" in t and t["sd"].notna().any():
                    ax.fill_between(t["time"], t["mean"] - t["sd"], t["mean"] + t["sd"], color=col, alpha=0.15, lw=0)
                for k, name in (("vmax", "Vmax"), ("doubling_time", "doubling time"), ("lag", "lag"),
                                ("time_to_threshold", "time to threshold")):
                    a = val(f"plate/{p}/{clean_id_part(c)}/{k}")
                    if a is not None:
                        bits.append(f"{c} {name} {a.value:.3g} {a.unit}" if a.kind == "number" else f"{c} {name} {a.value}")
            method = val(f"plate/{p}/kinetic/method")
            lab = (style["labels"] or {}).get(f"plate_kin_{p}", {})
            tu = next((a.unit for a in rd.store.items.values() if a.id.startswith(f"plate/{p}/") and a.id.endswith("/lag")
                       and a.unit), "")
            ax.set_xlabel(lab.get("xlabel") or (f"time ({unit_text(tu)})" if tu else "time"))
            ax.set_ylabel(lab.get("ylabel") or "signal")
            _title(ax, lab, style)
            if not _direct_labels(ax, ends, style):
                ax.legend()
            pid = f"plate_kin_{clean_id_part(p)}"
            out.append({"id": pid, "kind": "results", "title": f"{p} kinetics", "files": _save(plt, fig, out_dir, pid),
                        "legend": (f"{p}: mean trace per condition (± SD over wells, blank-subtracted when blank wells "
                                   "exist). Rates are per-well slopes over " + (str(method.value) if method else "a window")
                                   + ", averaged per condition: " + "; ".join(bits[:24]) + ".")})
        # protein concentrations and reporter folds: one bar per sample / condition, stored values only
        for kind, suffix, ylabel, ci in (("protein", "conc", "protein concentration", False),
                                         ("reporter", "fold", "fold over control", True)):
            vals = {}
            for a in rd.store.items.values():
                parts = a.id.split("/")
                if a.kind == "number" and len(parts) == 4 and parts[1] == p and parts[3] == suffix:
                    vals[parts[2]] = a
            if not vals:
                continue
            names = sorted(vals)
            plt, (fig, ax) = _fig(style, 0.75)
            y = [vals[n].value for n in names]
            err = None
            if ci:
                lo = [rd.store.get(f"plate/{p}/{n}/fold_ci_low") for n in names]
                hi = [rd.store.get(f"plate/{p}/{n}/fold_ci_high") for n in names]
                if all(x is not None for x in lo + hi):
                    err = [[v - l.value for v, l in zip(y, lo)], [h.value - v for v, h in zip(y, hi)]]
            ax.bar(range(len(names)), y, color=pal[0], alpha=0.6, yerr=err, capsize=3, error_kw={"lw": 0.8})
            _xlabels(ax, range(len(names)), names, style)
            unit = unit_text(next(iter(vals.values())).unit, conc=kind == "protein")
            lab = (style["labels"] or {}).get(f"plate_{kind}_{p}", {})
            ax.set_ylabel(lab.get("ylabel") or f"{ylabel}{f' ({unit})' if unit else ''}")
            _title(ax, lab, style)
            pid = f"plate_{kind}_{clean_id_part(p)}"
            out.append({"id": pid, "kind": "results", "title": f"{p} {ylabel}", "files": _save(plt, fig, out_dir, pid),
                        "legend": (f"{p}: {ylabel} per {'sample' if kind == 'protein' else 'condition'} from the stored "
                                   f"results plate/{p}/<name>/{suffix}"
                                   + ("; error bars are the stored 95% confidence intervals over replicate wells."
                                      if err is not None else "; samples outside the quantifiable range (LLOQ-ULOQ) are "
                                      "not shown (reported as below or above the limit, not extrapolated)."))})
    return out


# ------------------------------------------------------------------ images (IHC / IF)
DOSE_FIELDS = ("dose", "conc", "concentration", "dose_nm", "dose_um", "conc_nm", "conc_um")
COMPOUND_FIELDS = ("compound", "drug", "treatment", "inhibitor")
UNIT_FIELDS = ("dose_unit", "dose_units", "unit", "units", "conc_unit", "conc_units", "concentration_unit")
_DOSE_VALUE = re.compile(r"^\s*([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*([A-Za-zµμ][A-Za-zµμ/]*)\s*$")
_CONC_UNIT = re.compile(r"(?<![A-Za-z])(nM|µM|μM|uM|mM|pM|fM|ng/mL|ng/ml|µg/mL|ug/mL|ug/ml|mg/mL|mg/ml|pg/mL|pg/ml)"
                        r"(?![A-Za-z])")


def _dose_of(cond):
    for k, v in (cond or {}).items():
        if str(k).lower() in UNIT_FIELDS:
            continue
        if str(k).lower() in DOSE_FIELDS or str(k).lower().startswith(("dose", "conc")):
            try:
                return float(v), str(k)
            except (TypeError, ValueError):
                m = _DOSE_VALUE.match(str(v))          # '10 nM': the number (its unit is read by _dose_unit)
                return (float(m.group(1)) if m else None), str(k)
    return None, None


def _dose_unit(rd, dfield=None, readout_key=None):
    """The unit of the doses, '' when nothing says: the unit stored with ihc_dose_response, else the conditions (a
    unit field, a unit in the dose field's name such as dose_nm, or in its values such as '10 nM'), else the sheet
    when the lines about doses name one concentration unit."""
    cands = [rd.store.get(f"ihc/dose_response/{readout_key}/ec50")] if readout_key else \
        [a for a in rd.store.items.values() if re.match(r"^ihc/dose_response/[^/]+/ec50$", a.id)]
    for a in cands:
        if a is not None and (a.unit or (a.provenance or {}).get("units")):
            return unit_text(a.unit or a.provenance["units"], conc=True)
    for c in rd.conditions.values():
        for k, v in (c or {}).items():
            if str(k).lower() in UNIT_FIELDS and str(v).strip():
                return unit_text(v, conc=True)
    m = re.search(r"_(nm|um|µm|mm|pm|fm)$", str(dfield or "").lower())
    if m:
        return unit_text(m.group(1), conc=True)
    for c in rd.conditions.values():
        _, k = _dose_of(c)
        mv = _DOSE_VALUE.match(str((c or {}).get(k, ""))) if k else None
        if mv:
            return unit_text(mv.group(2), conc=True)
    try:
        sheet = (rd.dir / "sheet.md").read_text(errors="replace")
    except OSError:
        sheet = ""
    found = {unit_text(u, conc=True) for line in sheet.splitlines() if re.search(r"dose|conc|concentration", line, re.I)
             for u in _CONC_UNIT.findall(line)}
    return found.pop() if len(found) == 1 else ""


def _stored_fit(rd, key):
    """The four-parameter fit ihc_dose_response stored for a readout: {ec50, bottom, top, hill, ...} or None."""
    got = {}
    for k in ("ec50", "bottom", "top", "hill", "r2", "ec50_ci_low", "ec50_ci_high"):
        a = rd.store.get(f"ihc/dose_response/{key}/{k}")
        if a is not None and a.kind == "number" and a.value is not None and np.isfinite(a.value):
            got[k] = float(a.value)
    return got if {"ec50", "bottom", "top", "hill"} <= set(got) else None


def ihc_translocation_panels(rd, style, out_dir):
    """Per-well translocation dose-response: the stored per-image nuclear/cytoplasmic ratio, averaged per well
    (sample), against the dose in the sample's conditions. Each dose series (a compound tested at 4 or more doses)
    is drawn as mean ± SD of its wells per dose with a four-parameter logistic curve and its EC50 marked: the fit
    ihc_dose_response stored for the readout when there is one, else a fit made for the figure the same way
    (platereader.fit_4pl on log10 dose, said so in the legend). Controls (no-drug wells, compounds at fewer doses)
    are separate markers at the side, not joined; the stored Z' when one was computed for this readout."""
    from .assays.platereader import fit_4pl, logistic4
    t = rd.table("ihc/images")
    if t is None or "sample" not in t:
        return []
    out = []
    pal = palette_of(style)
    if "excluded" in t:
        t = t[t["excluded"].fillna("").astype(str) == ""]
    for col in [c for c in t.columns if c.endswith("_nuc_cyto_ratio")]:
        ch = col[:-len("_nuc_cyto_ratio")]
        chd = _disp(rd, ch)
        key = clean_id_part(col)
        per = t.groupby("sample")[col].mean()
        rows = []
        for s, v in per.items():
            if s in rd.excluded or not np.isfinite(v):
                continue
            c = rd.conditions.get(str(s)) or {}
            dose, dfield = _dose_of(c)
            comp = next((str(c[k]) for k in c if str(k).lower() in COMPOUND_FIELDS), "")
            rows.append((str(s), dose, comp, float(v), dfield))
        if not any(r[1] is not None and r[1] > 0 for r in rows):
            continue
        dfield = next(r[4] for r in rows if r[4])
        unit = _dose_unit(rd, dfield, key)
        stored = _stored_fit(rd, key)
        dr_wells = rd.table(f"ihc/dose_response/{key}/wells") if stored else None
        # the dose series: the wells the stored fit used, and every compound tested at >= 4 doses above 0
        series = []                                  # (label, [(well, dose, value)], fit or None, source)
        used = set()
        if stored and dr_wells is not None and {"well", "dose", "value"} <= set(dr_wells.columns):
            pts = [(str(r.well), float(r.dose), float(r.value)) for r in dr_wells.itertuples() if float(r.dose) > 0]
            comps = {next((r[2] for r in rows if r[0] == w), "") for w, _, _ in pts}
            series.append((comps.pop() if len(comps) == 1 else chd, pts, stored, "stored"))
            used |= {w for w, _, _ in pts}
        by_comp = {}
        for s, dose, comp, v, _ in rows:
            if dose is not None and dose > 0 and s not in used:
                by_comp.setdefault(comp, []).append((s, dose, v))
        for comp, pts in sorted(by_comp.items()):
            if len({d for _, d, _ in pts}) < 4:
                continue
            lx = np.log10([d for _, d, _ in pts])
            f = fit_4pl(lx, np.array([v for _, _, v in pts]))
            fit = {"ec50": 10 ** f["logc"], "bottom": f["a"], "top": f["d"], "hill": f["h"]} if f is not None else None
            series.append((comp or chd, pts, fit, "figure" if fit else None))
            used |= {s for s, _, _ in pts}
        ctrl = {}                                    # (compound, dose) -> values, wells not in a dose series
        for s, dose, comp, v, _ in rows:
            if s not in used and dose is not None:
                ctrl.setdefault((comp, dose), []).append((s, v))
        z = rd.store.get(f"ihc/zprime/{key}/zprime")
        zw = rd.table(f"ihc/zprime/{key}/wells")
        roles = dict(zip(zw["well"].astype(str), zw["control"].fillna("").astype(str))) \
            if zw is not None and {"well", "control"} <= set(zw.columns) else {}

        def ctrl_label(comp, dose, wells):
            name = "no drug" if dose == 0 else f"{comp or 'control'} {dose:g} {unit}".strip()
            r = {roles.get(w, "") for w in wells}
            return name + (f" ({r.pop()[:3]}.)" if len(r) == 1 and "" not in r else "")
        cgroups = sorted(ctrl.items(), key=lambda kv: (kv[0][1], kv[0][0]))
        plt = _plt(style)
        w = _width_in(style)
        pid = f"ihc_transloc_dr_{clean_id_part(ch)}"
        lab = (style["labels"] or {}).get(pid, {})
        small = _pt(style, -1)
        if cgroups:                                  # a narrow strip at the side; the key names each marker
            side = min(max(0.45, 0.18 * len(cgroups) + 0.15), 0.3 * w)
            fig, (ax_c, ax) = plt.subplots(1, 2, figsize=(w, w * 0.72), sharey=True, layout="constrained",
                                           gridspec_kw={"width_ratios": [side, w - side - 0.7], "wspace": 0.02})
        else:
            fig, ax = plt.subplots(figsize=(w, w * 0.72), layout="constrained")
            ax_c = None
        legend_bits, ec50_txt = [], []
        handles = []
        lo_d = min(d for _, pts, _, _ in series for _, d, _ in pts) if series else None
        hi_d = max(d for _, pts, _, _ in series for _, d, _ in pts) if series else None
        for i, (name, pts, fit, src) in enumerate(series):
            c = pal[i % len(pal)]
            doses = sorted({d for _, d, _ in pts})
            m = [float(np.mean([v for _, d, v in pts if d == x])) for x in doses]
            n = [sum(1 for _, d, _ in pts if d == x) for x in doses]
            sd = [float(np.std([v for _, d, v in pts if d == x], ddof=1)) if k > 1 else 0.0 for x, k in zip(doses, n)]
            h = ax.errorbar(doses, m, yerr=sd if any(k > 1 for k in n) else None, fmt="o", ms=3.5, color=c, ls="none",
                            capsize=2, elinewidth=0.7, mec="black", mew=MIN_LW, label=name, zorder=3)
            if any(k > 1 for k in n):                  # replicate wells: each one, faint, behind its mean
                ax.scatter([d for _, d, _ in pts], [v for _, _, v in pts], s=5, facecolors="none", edgecolors=c,
                           linewidths=MIN_LW, alpha=0.6, zorder=2)
            handles.append(h)
            reps = sorted(set(n))
            legend_bits.append(f"{name}: {len(doses)} doses, " + (f"{reps[0]} well{'s' if reps[0] > 1 else ''} per dose"
                                                                   if len(reps) == 1 else f"{min(n)}-{max(n)} wells per dose"))
            if fit:
                xs = np.logspace(np.log10(doses[0]), np.log10(doses[-1]), 200)
                ys = logistic4(np.log10(xs), fit["bottom"], fit["top"], np.log10(fit["ec50"]), fit["hill"])
                ax.plot(xs, ys, color=c, lw=0.9, zorder=2)
                e = fit["ec50"]
                if doses[0] <= e <= doses[-1]:
                    ye = float(logistic4(np.log10(e), fit["bottom"], fit["top"], np.log10(e), fit["hill"]))
                    ax.plot([e, e], [0, ye], color=c, lw=MIN_LW, ls=":", zorder=1)
                    ax.plot([e], [ye], marker="D", ms=4, mfc="white", mec=c, mew=0.8, ls="none", zorder=4)
                    txt = f"EC50 {e:.3g} {unit}".strip() if src == "stored" else "EC50"
                    ax.annotate(txt, (e, ye), xytext=(4, -2), textcoords="offset points", ha="left", va="top",
                                fontsize=small, color="black")
                if src == "stored":
                    ci = (f", 95% CI {fit['ec50_ci_low']:.3g}-{fit['ec50_ci_high']:.3g} {unit}".rstrip()
                          if "ec50_ci_low" in fit and "ec50_ci_high" in fit else "")
                    ec50_txt.append(f"{name}: the stored four-parameter logistic fit (ihc_dose_response; EC50 "
                                    f"{e:.3g} {unit}{ci}".rstrip() + (f", R² {fit['r2']:.3f}" if "r2" in fit else "")
                                    + f"; stored results ihc/dose_response/{key}/ec50, bottom, top, hill)")
                else:
                    ec50_txt.append(f"{name}: a four-parameter logistic fitted for this figure to the per-well values "
                                    f"(log10 dose, as ihc_dose_response fits it; not a stored result, EC50 ≈ {e:.3g} "
                                    f"{unit}".rstrip() + "; run ihc_dose_response to store the EC50 with its CI)")
            else:
                ec50_txt.append(f"{name}: no four-parameter fit converged, so no curve")
        ax.set_xscale("log")
        if lo_d and hi_d:
            ax.set_xlim(lo_d / 1.8, hi_d * 1.8)
        _log_axis(ax, "x")
        ax.set_xlabel(lab.get("xlabel") or (f"dose ({unit})" if unit else "dose"))
        ylab = lab.get("ylabel") or f"{chd} nuclear / cytoplasmic ratio"
        cdesc = []
        if ax_c is not None:
            shapes = ["s", "^", "v", "D", "P", "X", "h", "*"]
            rng = np.random.default_rng(0)
            for j, ((comp, dose), vals) in enumerate(cgroups):
                v = [x for _, x in vals]
                sd = float(np.std(v, ddof=1)) if len(v) > 1 else 0.0
                if len(v) > 1:                         # each control well, faint, beside the group's mean ± SD
                    ax_c.scatter(j + 0.22 + rng.uniform(-0.07, 0.07, len(v)), v, s=5, facecolors="none",
                                 edgecolors="#606060", linewidths=MIN_LW, zorder=2)
                name = f"{ctrl_label(comp, dose, [s for s, _ in vals])}, n = {len(v)}"
                hc = ax_c.errorbar([j], [float(np.mean(v))], yerr=[sd] if len(v) > 1 else None, fmt=shapes[j % 8],
                                   ms=4, color="#606060", mec="black", mew=MIN_LW, capsize=2, elinewidth=0.7, ls="none",
                                   label=name)
                handles.append(hc)
                cdesc.append(name)
            ax_c.set_xticks([])
            ax_c.set_xlim(-0.6, len(cgroups) - 0.4)
            ax_c.set_ylabel(ylab)
            ax_c.set_xlabel("controls", fontsize=small)
            ax.tick_params(axis="y", labelleft=False)
            ax.spines["left"].set_visible(True)
        else:
            ax.set_ylabel(ylab)
        ax.set_ylim(bottom=0)
        if z is not None and z.value is not None and np.isfinite(z.value):
            (ax_c or ax).set_title(f"Z' = {z.value:.2f}", loc="left", fontsize=small)
        if handles and ax_c is not None:              # under the plot: the series and what each control marker is
            fig.legend(handles=handles, loc="outside lower center", ncol=2 if len(handles) > 1 else 1,
                       columnspacing=1.2, handletextpad=0.4)
        elif handles:
            ax.legend(handles=handles, loc="best")
        _title(ax, lab, style)
        legend = (f"{chd} nuclear/cytoplasmic intensity ratio per well (median over its cells, mean over the well's images; "
                  f"stored results ihc/<image>/translocation/{clean_id_part(ch)}/ratio_median) against "
                  + (f"dose ({unit})" if unit else f"{dfield.replace('_', ' ')} (no dose unit was recorded)")
                  + ". Dose series, mean ± SD of the wells at each dose (replicate wells as faint circles): " + "; ".join(legend_bits) + ". Curves: "
                  + "; ".join(ec50_txt) + "; the EC50 is marked (diamond, dotted line)."
                  + (" Controls, left (mean ± SD, each well as a faint circle beside it; not part of the curve): " + "; ".join(cdesc)
                     + ("; neg./pos.: the negative and positive control wells of the Z' calculation" if roles else "")
                     + "." if cdesc else "")
                  + (f" Z' between the control wells {z.value:.2f} (stored result {z.id})." if z is not None and
                     z.value is not None and np.isfinite(z.value) else ""))
        out.append({"id": pid, "kind": "results", "title": f"{chd} translocation dose-response",
                    "files": _save(plt, fig, out_dir, pid), "legend": legend})
    return out


def _nice_bar(um_width):
    """A scale-bar length (um) of about a quarter of the image width, rounded to 1, 2 or 5 x 10^k."""
    target = um_width / 4
    k = 10 ** math.floor(math.log10(target)) if target > 0 else 1
    return max((m * k for m in (1, 2, 5, 10) if m * k <= target), default=k)


def _condition_words(rd, sample, unit=""):
    """A sample's recorded conditions in words for an image label: 'inhibitor, 30 nM'; '' when none."""
    c = rd.conditions.get(str(sample)) or {}
    dose, dfield = _dose_of(c)
    parts = []
    for k, v in c.items():
        kl = str(k).lower()
        if kl in ("subject", "sample", "animal", "donor", "well") or kl in UNIT_FIELDS or k == dfield:
            continue
        parts.append(str(v))
    if dose is not None and dose > 0:
        parts.append(f"{dose:g} {unit}".strip())
    return ", ".join(p for p in parts if p)


def ihc_representative_panel(rd, style, out_dir):
    """Representative images (lowest, middle and highest % positive) from the stored overlays, labelled above in
    black with the sample, its conditions and % positive, with a scale bar on a dark backing when the pixel size
    is known."""
    arts = [a for a in rd.store.items.values() if a.kind == "figure" and a.id.startswith("ihc/fig/representative/")]
    if not arts:
        arts = [a for a in rd.store.items.values() if a.kind == "figure" and a.id.startswith("review/cells/")]
    if not arts:
        return None
    marker = arts[0].id.split("/")[-2]
    arts = [a for a in arts if a.id.split("/")[-2] == marker and (rd.dir / a.path).exists()][:3]
    if not arts:
        return None
    from matplotlib.patches import Rectangle
    plt = _plt(style)
    md = _disp(rd, re.sub(r"_pos$", "", marker))
    it = rd.table("ihc/images")
    sample_of = dict(zip(it["image"].astype(str), it["sample"].astype(str))) \
        if it is not None and {"image", "sample"} <= set(it.columns) else {}
    unit = _dose_unit(rd)
    small = _pt(style, -1)
    w = _width_in(style)
    n = len(arts)
    ims = [plt.imread(rd.dir / a.path) for a in arts]
    rows = []
    for a in arts:
        name = (a.provenance or {}).get("image") or a.id.split("/")[-1]
        s = sample_of.get(name, name)
        pct = rd.store.get(f"ihc/{name}/{marker}_pos/pct_of_cells") or rd.store.get(f"ihc/{name}/{marker}/pct_of_nuclei")
        rows.append((name, s, _condition_words(rd, s, unit),
                     f"{pct.value:.0f}% {md}+" if pct is not None and pct.value is not None else ""))
    fit_chars = (w / n * 72) / (small * 0.52)
    one_line = all(len(f"{s}: {c}") <= fit_chars for _, s, c, _ in rows if c)    # the same layout for every image
    labels = [(name, s, "\n".join(x for x in ([f"{s}: {c}" if c else s] if one_line else [s, c]) + [p] if x))
              for name, s, c, p in rows]
    n_lines = max(x[2].count("\n") + 1 for x in labels)
    aspect = max(im.shape[0] / im.shape[1] for im in ims)
    img_w = (w - 0.04 * (n - 1) - 0.06) / n
    fig, axes = plt.subplots(1, n, figsize=(w, img_w * aspect + n_lines * small * 1.25 / 72 + 0.12), squeeze=False,
                             layout="constrained")
    fig.get_layout_engine().set(w_pad=0.01, h_pad=0.01, wspace=0.02)
    bars = []
    for ax, a, im, (name, s, text) in zip(axes[0], arts, ims, labels):
        ax.imshow(im)
        ax.set_xticks([])
        ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.set_title(text, fontsize=small, color="black", pad=3)
        ump = (a.provenance or {}).get("um_per_px")
        if ump:
            L = _nice_bar(im.shape[1] * ump)
            px = L / ump
            H, W = im.shape[0], im.shape[1]
            per_pt = W / (img_w * 72)                  # image pixels per printed point
            txt = f"{L:g} µm"
            box_w = max(px, len(txt) * MIN_PT * 0.58 * per_pt) + 6 * per_pt
            box_h = (MIN_PT * 1.25 + 7) * per_pt
            bx, by = W - 2 * per_pt - box_w, H - 2 * per_pt - box_h         # backing: bar and label on a dark box
            ax.add_patch(Rectangle((bx, by), box_w, box_h, facecolor="black", alpha=0.65, edgecolor="none", zorder=3))
            cx, y_bar = bx + box_w / 2, by + box_h - 3 * per_pt
            ax.plot([cx - px / 2, cx + px / 2], [y_bar, y_bar], color="white", lw=2.0, solid_capstyle="butt", zorder=4)
            ax.text(cx, y_bar - 1.8 * per_pt, txt, color="white", ha="center", va="bottom", fontsize=MIN_PT, zorder=4)
            bars.append(L)
    pid = f"ihc_images_{clean_id_part(marker)}"
    legend = (f"Representative images for {md}: the fields with the lowest, middle and highest % positive, labelled "
              "with the sample, its recorded conditions and % positive. Nucleus outlines cyan; cells called positive "
              "filled and outlined red"
              + (f"; scale bars {', '.join(f'{b:g}' for b in sorted(set(bars)))} µm" if bars else
                 "; no pixel size, so no scale bar") + ". Images (sample: image): "
              + ", ".join(f"{s}: {name}" for name, s, _ in labels)
              + "; stored overlays " + ", ".join(a.id for a in arts) + ".")
    return {"id": pid, "kind": "method", "title": f"{md} representative images",
            "files": _save(plt, fig, out_dir, pid, fit_height=True), "legend": legend}


# ------------------------------------------------------------------ build
def build(run_dir, style=None, draw_to=None, edits=None, only=None):
    """Draw every panel. draw_to: draw into that folder with the saved style plus `style` (not saved), e.g. the
    panels of a composite figure at their cell width. edits: the editor's edit set to apply (default: the run's
    final_figures/figure_edits.json). only: draw just these panel ids (the editor's cells at another width)."""
    from . import figedits
    with _BUILD_LOCK:
        ed = figedits.normalize(edits) if edits is not None else figedits.load(run_dir)
        prev = dict(_CTX)
        _CTX.update(edits=ed, only=set(only) if only else None, cache={})
        try:
            return _build(run_dir, style, draw_to, ed)
        finally:
            _CTX.clear()
            _CTX.update(prev)


def draw_style(run_dir, st, ed):
    """The style panels are drawn with: the saved style under the journal preset (the editor's, else the style's,
    else the lab default), with the editor's palette, text size and series colours."""
    key = ed.get("preset") or st.get("preset") or FS.default_preset(run_dir)
    base = dict(st)
    if ed.get("text_size"):
        base["font_size"] = ed["text_size"]
    draw = resolve_preset(base, key)
    if ed.get("palette"):
        draw["palette"] = FS.palette_key(ed["palette"])
    if ed.get("continuous"):
        draw["continuous"] = FS.palette_key(ed["continuous"], "continuous")
    if ed.get("diverging"):
        draw["diverging"] = FS.palette_key(ed["diverging"], "diverging")
    return draw


def _build(run_dir, style, draw_to, ed):
    from .figedits import stamp
    rd = RunData(run_dir)
    if draw_to is not None:
        st = load_style(run_dir)
        st.update(style or {})
        out_dir = Path(draw_to)
    else:
        st = save_style(run_dir, style) if style is not None else load_style(run_dir)
        out_dir = Path(run_dir) / OUT
    out_dir.mkdir(parents=True, exist_ok=True)
    custom_w = st.get("journal") == "custom"
    draw = draw_style(run_dir, st, ed)
    if custom_w:                                   # a width given for this drawing (editor cells, composites)
        draw["width_mm"] = float(st["width_mm"])
    st = {**st, **{k: draw[k] for k in ("preset", "width_mm", "font_size", "font_size_asked", "text_min",
                                        "letter_case")}, "palette": draw.get("palette", st.get("palette"))}
    gfield = group_field(rd, draw)
    if ed.get("colors"):
        draw["palette_colors"] = edited_palette(rd, draw, ed)[0]
    FIT_PROBLEMS.clear()
    ELEMENTS.clear()
    DATA_SIG.clear()
    PANEL_META.clear()
    panels = []
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    with plt.rc_context(pub_rc(draw)):             # the final-figure style, set once, restored afterwards
        for maker in (flow_gating_panel, scrna_umap_panel, scrna_dotplot_panel, scrna_composition_panel):
            p = maker(rd, draw, out_dir)
            if p:
                panels.append(p)
        if (rd.recipe.get("assays") or {}).get("scrna"):    # each scRNA step's own result (figures_scrna.py)
            from . import figures_scrna
            panels += figures_scrna.panels(rd, draw, out_dir)
        if (rd.recipe.get("flow") or {}).get("ops"):     # plots added from the flow working board (flowboard.py)
            from .flowboard import figure_panels
            panels += figure_panels(rd, draw, out_dir)
        panels += elisa_curve_panels(rd, draw, out_dir)
        panels += platereader_panels(rd, draw, out_dir)
        panels += westernblot_panels(rd, draw, out_dir)
        if rd.store.get("mplex/analytes") is not None:     # multiplex immunoassays (figures_multiplex.py)
            from . import figures_multiplex
            panels += figures_multiplex.panels(rd, draw, out_dir)
        panels += qpcr_melt_panels(rd, draw, out_dir)
        p = qpcr_stability_panel(rd, draw, out_dir)
        if p:
            panels.append(p)
        panels += ihc_translocation_panels(rd, draw, out_dir)
        p = ihc_representative_panel(rd, draw, out_dir)
        if p:
            panels.append(p)
        if any(a.startswith(("bulk/", "prot/")) for a in rd.store.items):   # bulk RNA-seq / proteomics panels
            from .figures_omics import omics_panels
            panels += omics_panels(rd, draw, out_dir)
        if (rd.recipe.get("assays") or {}).get("survival"):      # survival / tumour growth (figures_survival.py)
            from . import figures_survival
            panels += figures_survival.panels(rd, draw, out_dir)
        for pid, title, ylabel, values, vid in results_series(rd):
            p = results_panel(rd, draw, pid, title, ylabel, values, vid, out_dir, gfield)
            if p:
                p["value_id"] = vid               # the bench shows it as the result of the test on this value
                panels.append(p)
        try:                                       # the layouts' own panels (figpanels.py), hidden until placed
            from . import figpanels
            panels += figpanels.extra_panels(rd, draw, out_dir, gfield)
        except Exception as e:  # noqa: BLE001 - an optional panel must not take the figures down
            FIT_PROBLEMS["_extra"] = {"error": str(e)[:200]}
    if _CTX.get("only") is not None:
        panels = [p for p in panels if p["id"] in _CTX["only"]]
    for p in panels:
        if FIT_PROBLEMS.get(p["id"]):                # text past the journal width: said, not silently cropped
            p["overflow_pt"] = FIT_PROBLEMS[p["id"]]
        p["elements"] = ELEMENTS.get(p["id"], [])
        p["data_sig"] = DATA_SIG.get(p["id"])
        if PANEL_META.get(p["id"]):
            p["meta"] = PANEL_META[p["id"]]
        have = {e["id"] for e in p["elements"]}
        lost = [eid for eid in (ed.get("text") or {}).get(p["id"], {}) if eid not in have]
        if lost:                                     # edits kept, but nothing in this drawing has that id now
            p["orphan_edits"] = lost
    placed = [c["id"] for c in ((ed.get("layout") or {}).get("panels") or [])]
    hidden = set(st["exclude_panels"]) | set(ed.get("hidden") or [])
    hidden |= {p["id"] for p in panels if p.get("optional") and p["id"] not in placed
               and p["id"] not in set(ed.get("shown_extra") or [])}
    shown = [p for p in panels if p["id"] not in hidden]
    if placed:                                       # the editor's page order is the letter order
        rank = {pid: i for i, pid in enumerate(placed)}
        shown.sort(key=lambda p: (rank.get(p["id"], len(rank)), panels.index(p)))
    names = (ed.get("letters") or {}).get("text") or {}
    pre = FS.preset(draw["preset"])
    for i, p in enumerate(shown):
        p["letter"] = FS.letter_text(i, pre, names.get(p["id"]))
    all_groups = sorted({str(c.get(gfield)) for c in rd.conditions.values() if gfield and c.get(gfield) is not None})
    fields = sorted({k for c in rd.conditions.values() for k in c})
    meta = {"panels": panels, "shown": [p["id"] for p in shown], "style": st, "group_field": gfield,
            "groups": all_groups, "group_fields": fields, "palettes": sorted(PALETTES),
            "edits_stamp": stamp(run_dir), "preset": draw["preset"], "makers": MAKERS}
    (out_dir / "panels.json").write_text(json.dumps(meta, indent=1))
    (out_dir / "LEGENDS.md").write_text("# Figure legends\n\n" + "\n\n".join(
        f"**{p['letter']}. {p['title']}.** {p['legend']}" for p in shown) + "\n")
    return meta


# ------------------------------------------------------------------ composite figure
def svg_font_sizes(svg_text):
    """Every font size (pt; matplotlib's SVG user unit is the point) set on text in an SVG."""
    return [float(x) for x in re.findall(r"font-size:\s*([\d.]+)px", svg_text)] + \
        [float(x) for x in re.findall(r"\bfont:\s*(?:[a-z]+\s+)*([\d.]+)px", svg_text)] + \
        [float(x) for x in re.findall(r'font-size="([\d.]+)"', svg_text)]


def _svg_parts(path):
    """(width_pt, height_pt, inner svg text) of a matplotlib SVG."""
    t = Path(path).read_text()
    m = re.search(r"<svg\b[^>]*>", t)
    head = m.group(0)
    w = float(re.search(r'width="([\d.]+)pt"', head).group(1))
    h = float(re.search(r'height="([\d.]+)pt"', head).group(1))
    inner = t[m.end():t.rindex("</svg>")]
    return w, h, inner


def _xml(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _prefix_ids(svg, px):
    svg = re.sub(r'\bid="([^"]+)"', lambda m: f'id="{px}{m.group(1)}"', svg)
    svg = re.sub(r"url\(#([^)]+)\)", lambda m: f"url(#{px}{m.group(1)})", svg)
    return re.sub(r'(xlink:href|href)="#([^"]+)"', lambda m: f'{m.group(1)}="#{px}{m.group(2)}"', svg)


def compose(items, out_dir, name="figure", cols=2, width_mm=174, font_size=8, title=None, layout=None,
            letter_size=None, letter_weight="bold"):
    """One multi-panel figure from panels already drawn (this run's or several analyses'), lettered A, B, C...
    items: [{"dir": run_dir, "id": panel_id, "legend": str, "title": str, "source": str}]. Writes <name>.svg
    (vector), <name>.pdf (vector, the panels' own PDFs placed on one page), <name>.png (300 dpi) and
    <name>_legend.md. Panels are scaled to the column width; the scale is reported so the printed font size is
    known (draw the panels at width_mm / cols to print them at their own size).
    layout: the editor's page instead of the grid: one {x_mm, y_mm, w_mm} per item (the top left of its cell, the
    letter above the drawing); items may carry "letter". The page is exactly width_mm wide."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cols = max(1, min(int(cols), 4))
    total = float(width_mm) / 25.4 * 72                        # points
    lsize = float(letter_size or font_size + 2)
    gap, lead = 6.0, lsize + 4.0                                # space between cells, room for the letter
    cell_w = (total - gap * (cols - 1)) / cols
    cells = []
    for k, it in enumerate(items):
        svg = Path(it.get("files_dir") or Path(it["dir"]) / OUT) / f"{it['id']}.svg"
        if not svg.exists():
            raise ValueError(f"panel {it['id']} is not drawn (open the analysis's final figures first)")
        w, h, inner = _svg_parts(svg)
        if layout is not None:
            s = float(layout[k]["w_mm"]) / 25.4 * 72 / w        # drawn at that width: 1, so fonts print at size
        else:
            s = min(cell_w / w, 1.0)                  # never enlarged: fonts print at their size or smaller
        sizes = svg_font_sizes(inner)
        cells.append({**it, "w": w, "h": h, "inner": inner, "scale": s,
                      "letter": it.get("letter") or (chr(65 + k) if k < 26 else str(k + 1)),
                      "min_font": min(sizes) if sizes else font_size})
    places = []
    if layout is not None:
        mm = 72 / 25.4
        for c, L in zip(cells, layout):
            places.append((c, float(L["x_mm"]) * mm, float(L["y_mm"]) * mm + lead))
        H = max([yy + c["h"] * c["scale"] for c, _, yy in places] or [lead])
    else:
        rows = [cells[i:i + cols] for i in range(0, len(cells), cols)]
        y = 0.0
        for r in rows:
            rh = max(c["h"] * c["scale"] for c in r)
            for j, c in enumerate(r):
                places.append((c, j * (cell_w + gap), y + lead))
            y += lead + rh + gap
        H = y - gap
    # SVG: the panels' own vector drawings, ids prefixed so they cannot collide
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" version="1.1" '
             f'width="{total:.1f}pt" height="{H:.1f}pt" viewBox="0 0 {total:.1f} {H:.1f}">',
             f'<rect width="{total:.1f}" height="{H:.1f}" fill="white"/>']
    for k, (c, x, yy) in enumerate(places):
        parts.append(f'<svg x="{x:.2f}" y="{yy:.2f}" width="{c["w"] * c["scale"]:.2f}" height="{c["h"] * c["scale"]:.2f}" '
                     f'viewBox="0 0 {c["w"]} {c["h"]}">{_prefix_ids(c["inner"], f"p{k}_")}</svg>')
        parts.append(f'<text x="{x + 1:.2f}" y="{yy - 3:.2f}" font-family="Arial, Helvetica, Liberation Sans, sans-serif" '
                     f'font-weight="{letter_weight}" font-size="{lsize:g}">{_xml(c["letter"])}</text>')
    parts.append("</svg>")
    (out_dir / f"{name}.svg").write_text("\n".join(parts))
    files = {"svg": f"{name}.svg"}
    # PDF: a page with the letters, the panels' PDFs placed on it (vector)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    with plt.rc_context(pub_rc({"font_size": font_size})):          # the letters in the panels' font
        fig = plt.figure(figsize=(total / 72, H / 72))
        for c, x, yy in places:
            fig.text(x / total, 1 - (yy - 3) / H, c["letter"].replace("$", r"\$"), fontsize=lsize, fontweight=letter_weight,
                     ha="left", va="baseline", family="sans-serif")
        base_pdf = out_dir / f".{name}_letters.pdf"
        fig.savefig(base_pdf)
        plt.close(fig)
    try:
        from pypdf import PdfReader, PdfWriter, Transformation
        wtr = PdfWriter(clone_from=base_pdf)
        page = wtr.pages[0]
        for c, x, yy in places:
            src = PdfReader(Path(c.get("files_dir") or Path(c["dir"]) / OUT) / f"{c['id']}.pdf").pages[0]
            sw, sh = float(src.mediabox.width), float(src.mediabox.height)
            s = c["w"] * c["scale"] / sw
            page.merge_transformed_page(src, Transformation().scale(s, s).translate(x, H - yy - sh * s))
        with open(out_dir / f"{name}.pdf", "wb") as f:
            wtr.write(f)
        files["pdf"] = f"{name}.pdf"
    except ImportError:
        pass                                                   # no pypdf: SVG and PNG only
    finally:
        base_pdf.unlink(missing_ok=True)
    # PNG at 300 dpi from the panels' PNGs
    from PIL import Image, ImageDraw, ImageFont
    k = 300 / 72
    img = Image.new("RGB", (int(total * k), int(H * k)), "white")
    drw = ImageDraw.Draw(img)
    try:                                                       # bold Arial (or its stand-in), as in the SVG and PDF
        from matplotlib import font_manager
        fnt = ImageFont.truetype(font_manager.findfont(font_manager.FontProperties(family=FONT_FAMILY, weight=letter_weight)),
                                 int(lsize * k))
    except Exception:  # noqa: BLE001 - no TrueType font: the default one
        try:
            fnt = ImageFont.load_default(size=int(lsize * k))
        except TypeError:
            fnt = ImageFont.load_default()
    for c, x, yy in places:
        im = Image.open(Path(c.get("files_dir") or Path(c["dir"]) / OUT) / f"{c['id']}.png").convert("RGB")
        tw = int(c["w"] * c["scale"] * k)
        im = im.resize((tw, max(1, int(im.height * tw / im.width))), Image.LANCZOS)
        img.paste(im, (int(x * k), int(yy * k)))
        drw.text((int((x + 1) * k), int((yy - 3) * k)), c["letter"], fill="black", font=fnt, anchor="ls")
    img.save(out_dir / f"{name}.png", dpi=(300, 300))
    files["png"] = f"{name}.png"
    def one(c):
        head, leg = c.get("title") or c["id"], (c.get("legend") or "").strip()
        src = f" [{c['source']}]" if c.get("source") else ""
        if leg.startswith(head + "."):                 # panel legends begin with their title: do not say it twice
            leg = leg[len(head) + 1:].lstrip()
        elif leg.startswith(head):                     # "Title, one bar per sample...": the legend reads on its own
            return f"**({c['letter']})** {leg}{src}"
        return f"**({c['letter']})** {head}{src}. {leg}"
    legend = (f"**{title}.** " if title else "") + " ".join(one(c) for c in cells)
    (out_dir / f"{name}_legend.md").write_text(legend.strip() + "\n")
    files["legend"] = f"{name}_legend.md"
    smallest = min(c["scale"] * c["min_font"] for c in cells) if cells else font_size
    return {"files": files, "width_mm": round(float(width_mm), 1), "height_mm": round(H / 72 * 25.4, 1), "cols": cols,
            "panels": [{"letter": c["letter"], "id": c["id"], "source": c.get("source"), "scale": round(c["scale"], 3)}
                       for c in cells],
            "legend": legend.strip(), "smallest_font_pt": round(smallest, 1),
            "note": (f"panels are scaled to {min(c['scale'] for c in cells):.2f}x; the smallest text prints at about "
                     f"{smallest:.1f} pt (journals usually ask for at least 5-6 pt)") if cells else ""}


def cell_width_mm(width_mm, cols):
    """The width a panel is drawn at so it prints at its own size in a composite of `cols` columns."""
    gap_mm = 6.0 / 72 * 25.4
    return (float(width_mm) - gap_mm * (cols - 1)) / cols


def draw_for_composite(run_dir, to_dir, width_mm, cols):
    """Redraw a run's panels at the composite's cell width (the run's own style otherwise), into to_dir."""
    return build(run_dir, {"width_mm": cell_width_mm(width_mm, cols), "journal": "custom"}, draw_to=to_dir)


def compose_run(run_dir, panel_ids=None, cols=None, journal=None):
    """The run's composite figure (final_figures/figure.*) from its shown panels (or the ones named), each panel
    redrawn at the column width so its text prints at the chosen font size."""
    meta = json.loads((Path(run_dir) / OUT / "panels.json").read_text()) if (Path(run_dir) / OUT / "panels.json").exists() \
        else build(run_dir)
    st = meta["style"]
    by = {p["id"]: p for p in meta["panels"]}
    ids = panel_ids or meta["shown"]
    bad = [i for i in ids if i not in by]
    if bad:
        raise ValueError(f"no panel {bad}")
    width = JOURNAL_WIDTHS.get(journal or "double") or 174
    cols = max(1, min(int(cols or st.get("composite_cols", 2)), 4))
    cells = Path(run_dir) / OUT / ".composite_panels"
    draw_for_composite(run_dir, cells, width, cols)
    return compose([{"dir": run_dir, "files_dir": cells, "id": i, "title": by[i]["title"], "legend": by[i]["legend"]}
                    for i in ids], Path(run_dir) / OUT, "figure", cols, width, st["font_size"])


# ------------------------------------------------------------------ the editor's figure page
CELLS = ".cells"                # final_figures/.cells/w<mm>/: panels redrawn at a width the editor gave them
MISSING_H_MM = 30.0             # the note a layout slot shows when the analysis cannot fill it


def _svg_size_mm(path):
    head = Path(path).read_text()[:4000]
    w = float(re.search(r'width="([\d.]+)pt"', head).group(1))
    h = float(re.search(r'height="([\d.]+)pt"', head).group(1))
    return w / 72 * 25.4, h / 72 * 25.4


def _cells_dir(run_dir, width_mm, need=None):
    """Panels drawn width_mm wide with the current style and edits (redrawn when either, or the results, change).
    need: the panel ids the page wants at this width (only these are drawn, not every panel of the analysis)."""
    from .figedits import stamp
    run_dir = Path(run_dir)
    d = run_dir / OUT / CELLS / f"w{width_mm:.2f}"
    st, arts = run_dir / OUT / "style.json", run_dir / "artifacts.json"
    key = {"edits": stamp(run_dir), "style": round(st.stat().st_mtime, 3) if st.exists() else 0,
           "arts": round(arts.stat().st_mtime, 3) if arts.exists() else 0}
    old = _read_json(d / "stamp.json") or {}
    have = set(old.get("panels") or [])
    want = set(need or [])
    fresh = {k: old.get(k) for k in key} == key and (d / "panels.json").exists()
    if not fresh or not want <= have or (need is None and old.get("panels") is not None):
        draw = sorted(want | (have if fresh else set())) if need is not None else None
        build(run_dir, {"width_mm": width_mm, "journal": "custom"}, draw_to=d, only=draw)
        (d / "stamp.json").write_text(json.dumps({**key, "panels": draw}))
    return d


def page_width_mm(journal, layout, pre):
    """The page width: a column of the journal preset, or the width the artboard was dragged to."""
    if journal == "custom":
        return float(min(max(float((layout or {}).get("width_mm") or FS.column_width(pre, "double")), 40.0), 300.0))
    return FS.column_width(pre, journal)


def editor_page(run_dir, meta=None, edits=None):
    """The figure page the editor shows and exports: each shown panel's place on the page (mm, top left of its cell,
    the letter above the drawing), the width it is drawn at and the folder holding that drawing. A panel at the
    style's width uses final_figures/; any other width is drawn for it (so its text prints at its own size). With
    no saved layout the panels flow in reading order, as many per row as fit. The page is a column of the journal
    preset (single, 1.5, double) or a width the artboard was dragged to."""
    from . import figedits as FE
    run_dir = Path(run_dir)
    ed = FE.normalize(edits) if edits is not None else FE.load(run_dir)
    meta = meta or (json.loads((run_dir / OUT / "panels.json").read_text()) if (run_dir / OUT / "panels.json").exists()
                    else build(run_dir))
    st = meta["style"]
    pre = FS.preset(ed.get("preset") or meta.get("preset") or st.get("preset"))
    by = {p["id"]: p for p in meta["panels"]}
    shown = [i for i in meta["shown"] if i in by]
    L = ed.get("layout") or {}
    journal = L.get("journal") or ("double" if len(shown) > 1 or st.get("journal") not in FS.COLUMN_KEYS
                                   else st["journal"])
    W = page_width_mm(journal, L, pre)
    style_w = float(st["width_mm"])
    letter_size = float((ed.get("letters") or {}).get("size") or FS.letter_size(pre))
    lead_mm = (letter_size + 4) / 72 * 25.4
    placed = {c["id"]: c for c in (L.get("panels") or []) if c["id"] in by}
    w0 = min(style_w, W)
    want = {pid: (float(placed[pid]["w_mm"]) if pid in placed else w0) for pid in shown}
    by_w = {}
    for pid, w in want.items():
        by_w.setdefault(round(w, 2), set()).add(pid)
    dirs = {w: (run_dir / OUT if abs(w - style_w) < 0.05 else _cells_dir(run_dir, w, pids)) for w, pids in by_w.items()}

    def folder(w):
        w = round(float(w), 2)
        return dirs.get(w) or (run_dir / OUT if abs(w - style_w) < 0.05 else _cells_dir(run_dir, w))

    def height(pid, w):
        return _svg_size_mm(folder(w) / f"{pid}.svg")[1]
    missing = [dict(m) for m in (L.get("missing") or [])]
    if not placed:
        cells = FE.default_layout(shown, W, w0, {pid: height(pid, w0) for pid in shown}, lead_mm)
    else:
        cells = [dict(placed[pid]) for pid in shown if pid in placed]
        if any(c.get("row") is not None for c in cells) or missing:   # a layout's rows: heights from the drawings
            y = 0.0
            rowed = [c for c in cells if c.get("row") is not None]     # cells moved by hand keep their own place
            for k in sorted({c["row"] for c in rowed} | {m.get("row") or 0 for m in missing}):
                row = [c for c in rowed if c["row"] == k]
                hs = [height(c["id"], c["w_mm"]) for c in row] or [MISSING_H_MM]
                for c in row:
                    c["y_mm"] = round(y, 2)
                for m in missing:
                    if (m.get("row") or 0) == k:
                        m["y_mm"] = round(y, 2)
                        m["h_mm"] = round(max(hs) if row else MISSING_H_MM, 2)
                y += lead_mm + max(hs) + FE.GAP_MM
        bottom = max([c["y_mm"] + lead_mm + height(c["id"], c["w_mm"]) for c in cells] or [0.0])
        rest = [pid for pid in shown if pid not in placed]
        if rest:                                     # panels the saved page does not have yet go below it
            more = FE.default_layout(rest, W, w0, {pid: height(pid, w0) for pid in rest}, lead_mm)
            for c in more:
                c["y_mm"] = round(c["y_mm"] + bottom + FE.GAP_MM, 2)
            cells += more
    out = []
    for c in cells:
        d = folder(float(c["w_mm"]))
        wd, hd = _svg_size_mm(d / f"{c['id']}.svg")
        p = by[c["id"]]
        out.append({"id": c["id"], "letter": p.get("letter"), "title": p.get("title"), "kind": p.get("kind"),
                    "x_mm": c["x_mm"], "y_mm": c["y_mm"], "w_mm": c["w_mm"], "h_mm": round(hd, 2),
                    "drawn_mm": round(wd, 2), "dir": str(d), "rel": str(d.relative_to(run_dir)),
                    "legend": p.get("legend")})
    H = max([c["y_mm"] + lead_mm + c["h_mm"] for c in out] + [m.get("y_mm", 0) + lead_mm + m.get("h_mm", 0)
                                                               for m in missing] or [lead_mm])
    cols = {k: FS.column_width(pre, k) for k in FS.COLUMN_KEYS if pre["widths"].get(k)}
    name = (f"{pre['name']} · {FE.JOURNAL_NAMES.get(journal, journal)}" if journal in FS.COLUMN_KEYS
            else f"{pre['name']} · custom width")
    return {"journal": journal, "journal_name": name, "width_mm": W, "preset": pre["key"], "columns": cols,
            "height_mm": round(H, 2), "lead_mm": round(lead_mm, 3), "letter_size": letter_size, "auto": not placed,
            "letter_weight": pre["letter"].get("weight") or "bold", "max_height_mm": pre.get("max_height_mm"),
            "cells": out, "snap_widths": FE.column_widths(W), "gap_mm": FE.GAP_MM, "min_panel_mm": FE.MIN_PANEL_MM,
            "missing": missing, "template": L.get("template")}


def export_page(run_dir, meta=None, name="figure"):
    """The editor's figure page as one file of each kind (final_figures/figure.svg, .pdf, .png, legend), exactly the
    page width wide, every panel drawn at its own width with the edits."""
    meta = meta or json.loads((Path(run_dir) / OUT / "panels.json").read_text())
    page = editor_page(run_dir, meta)
    if not page["cells"]:
        raise ValueError("no panels are shown on the page")
    items = [{"dir": run_dir, "files_dir": c["dir"], "id": c["id"], "title": c["title"], "legend": c["legend"],
              "letter": c["letter"]} for c in page["cells"]]
    r = compose(items, Path(run_dir) / OUT, name, 2, page["width_mm"], meta["style"]["font_size"],
                layout=page["cells"], letter_size=page["letter_size"], letter_weight=page.get("letter_weight", "bold"))
    r["page"] = {k: page[k] for k in ("journal", "journal_name", "width_mm", "height_mm")}
    return r
