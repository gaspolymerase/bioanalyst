"""Chart types: which plots suit a panel's stored data, and why the others do not (the Figures editor's Format >
Chart type). A chart type is kept in the edit set's "show_as" (figedits.py), the same field the "Show data as" forms
always used: {"*": form for every group panel, panel id: chart type for that panel}. Each panel maker asks resolve()
which chart to draw, draws it from the stored values only (no new numbers), and reports the options with their
reasons in PANEL_META (figures.py), so the editor greys out what does not fit and says why.

    KINDS                       the data kinds and their chart types, in the order the editor shows them
    CHARTS                      every chart type: {key: {kind, label, hint}} (group forms come from figstyle.FORMS)
    survival_options(...) ...   [{key, label, hint, ok, why, warn}] for one panel's data
    resolve(edits, pid, kind, options, default) -> (drawn key, asked key, check row or None)
"""

from . import figstyle as FS

KINDS = {
    "group": {"name": "Group comparison", "charts": FS.GROUP_CHARTS},
    "survival": {"name": "Survival", "charts": ["km", "cuminc", "forest", "survival_hist", "survival_bar"]},
    "growth": {"name": "Tumour growth", "charts": ["growth_mean", "spaghetti", "waterfall", "growth_final_bar"]},
    "dose": {"name": "Dose-response", "charts": ["curve", "ic50", "dose_bars"]},
    "flow": {"name": "Flow cytometry", "charts": ["flow_density", "flow_dot", "flow_contour", "flow_hist"]},
    "qpcr_genes": {"name": "qPCR gene panel", "charts": ["fc_dots", "fc_bars"]},
    "scrna": {"name": "Single-cell RNA-seq", "charts": ["embedding", "dotplot", "composition"]},
}

CHARTS = {k: {"kind": "group", **FS.FORMS[k]} for k in FS.GROUP_CHARTS}
CHARTS.update({
    # survival
    "km": {"kind": "survival", "label": "Kaplan–Meier",
           "hint": "step curves with censor ticks, 95% CI bands and the numbers at risk"},
    "cuminc": {"kind": "survival", "label": "Cumulative incidence",
               "hint": "1 − Kaplan–Meier: the fraction with the event by each day, with the same CIs and ticks"},
    "forest": {"kind": "survival", "label": "Hazard ratios (forest)",
               "hint": "the stored Cox hazard ratios with their 95% CIs on a log axis"},
    "survival_hist": {"kind": "survival", "label": "Histogram of times", "hint": ""},
    "survival_bar": {"kind": "survival", "label": "Bars of survival time", "hint": ""},
    # tumour growth
    "growth_mean": {"kind": "growth", "label": "Mean ± SEM",
                    "hint": "each group's mean volume per day, ± SEM of the animals measured that day"},
    "spaghetti": {"kind": "growth", "label": "Each animal", "hint": "one line per animal (a spaghetti plot)"},
    "waterfall": {"kind": "growth", "label": "Waterfall of best response",
                  "hint": "each animal's best % change from baseline, sorted, coloured by group"},
    "growth_final_bar": {"kind": "growth", "label": "Bars of the last day", "hint": ""},
    # dose-response
    "curve": {"kind": "dose", "label": "Curve with points",
              "hint": "mean ± SD per dose and the stored four-parameter fit, on a log dose axis"},
    "ic50": {"kind": "dose", "label": "IC50 with 95% CI",
             "hint": "each compound's stored IC50 (or EC50) and its 95% CI on a log axis"},
    "dose_bars": {"kind": "dose", "label": "Bars per dose", "hint": ""},
    # flow cytometry
    "flow_density": {"kind": "flow", "label": "Density", "hint": "events coloured by how many share their place "
                                                                 "(pseudocolour), the gates on top"},
    "flow_dot": {"kind": "flow", "label": "Dot plot", "hint": "every event as a dot"},
    "flow_contour": {"kind": "flow", "label": "Contour", "hint": "contour lines of the event density (log steps), "
                                                                 "outliers as dots"},
    "flow_hist": {"kind": "flow", "label": "Histogram", "hint": "one channel: event counts per bin, the cut drawn"},
    # qPCR gene panel
    "fc_dots": {"kind": "qpcr_genes", "label": "Dots + fold change", "hint": "each sample's fold change, the group "
                                                                             "fold change and its 95% CI"},
    "fc_bars": {"kind": "qpcr_genes", "label": "Bars from 1", "hint": "each group's fold change as a bar from 1 (no "
                                                                      "change) on the log2 axis, points on top"},
    # single-cell RNA-seq
    "embedding": {"kind": "scrna", "label": "Embedding by cell type", "hint": "the UMAP of every cell, coloured and "
                                                                              "labelled by its stored cell type"},
    "dotplot": {"kind": "scrna", "label": "Marker dot plot", "hint": "each type's markers: size the % expressing, "
                                                                     "colour the scaled mean"},
    "composition": {"kind": "scrna", "label": "Composition, stacked bars",
                    "hint": "each sample's cell types as % of its cells"},
})
NO_SURVIVAL_HIST = ("Survival times with censoring need a survival curve; a histogram would drop the censored "
                    "animals.")
NO_SURVIVAL_BAR = ("A censored animal's time is not its survival time: bars of times would count it as a death. "
                   "The survival curve keeps it.")
NO_FINAL_BAR = ("Animals removed before the last day would be left out, so bars of the last day would show only the "
                "smaller tumours that remained.")
NO_DOSE_BARS = ("Doses lie on a continuous (log) axis: bars per dose would hide the stored fit and the IC50 it "
                "gives.")


def _opt(key, ok=True, why="", warn=""):
    c = CHARTS[key]
    return {"key": key, "label": c["label"], "hint": c["hint"], "ok": bool(ok) and not why, "why": why, "warn": warn,
            "short": why[:1].upper() + why[1:] if why else ""}


def survival_options(has_curve, has_cox):
    """A survival endpoint: Kaplan-Meier and 1 - KM need the stored curve; the forest needs a stored Cox model.
    Histograms or bars of the times are never drawn (censoring)."""
    nc = "" if has_curve else "no Kaplan–Meier curve is stored for this endpoint"
    return [_opt("km", why=nc), _opt("cuminc", why=nc),
            _opt("forest", why="" if has_cox else "no Cox model is stored for this endpoint: run the Cox step to get "
                                                  "hazard ratios"),
            _opt("survival_hist", why=NO_SURVIVAL_HIST), _opt("survival_bar", why=NO_SURVIVAL_BAR)]


def growth_options(has_summary, has_animals, has_waterfall):
    return [_opt("growth_mean", why="" if has_summary else "no per-day group summary is stored"),
            _opt("spaghetti", why="" if has_animals else "no per-animal volumes are stored"),
            _opt("waterfall", why="" if has_waterfall else "no best response per animal is stored (run the waterfall "
                                                            "step)"),
            _opt("growth_final_bar", why=NO_FINAL_BAR)]


def dose_options(has_curves, n_ci):
    return [_opt("curve", why="" if has_curves else "no dose-response means are stored"),
            _opt("ic50", why="" if n_ci else "no compound has a stored IC50 with a 95% CI (outside the tested doses, "
                                             "or not fitted)"),
            _opt("dose_bars", why=NO_DOSE_BARS)]


def flow_options(n_2d, n_1d, one_gate=False):
    """The gating plots: dots and contours need a two-channel gate; a histogram needs a one-channel (threshold)
    gate. one_gate: the panel shows one gate (representatives), so a histogram needs that gate to be a cut."""
    two = "" if n_2d else ("dot plots and contours need two channels: every gate here is a threshold on one channel"
                           " (its density and histogram show it)")
    hist = "" if n_1d else ("this gate is drawn on two channels: a histogram shows one" if one_gate else
                            "every gate here is drawn on two channels: a histogram shows one")
    return [_opt("flow_density"), _opt("flow_dot", why=two), _opt("flow_contour", why=two), _opt("flow_hist", why=hist)]


def qpcr_genes_options():
    return [_opt("fc_dots"), _opt("fc_bars")]


def scrna_options(has_umap, has_dotplot, has_comp):
    return [_opt("embedding", why="" if has_umap else "no UMAP with cell types is stored"),
            _opt("dotplot", why="" if has_dotplot else "no marker table is stored"),
            _opt("composition", why="" if has_comp else "no cell-type proportions per sample are stored")]


def resolve(edits, pid, kind, options, default):
    """(drawn, asked, check row | None): the chart the edit set asks for this panel (its own, else the figure's
    "*" when that is a chart of this kind), drawn when its data allow it; else the default, with a figure-check row
    that says why."""
    sa = (edits or {}).get("show_as") or {}
    keys = set(KINDS[kind]["charts"])
    asked = sa.get(pid) if sa.get(pid) in keys else (sa.get("*") if sa.get("*") in keys else "auto")
    ok = {o["key"] for o in options if o["ok"]}
    if asked == "auto":
        return (default if default in ok else next(iter(o["key"] for o in options if o["ok"]), default)), asked, None
    if asked in ok:
        return asked, asked, None
    o = next((x for x in options if x["key"] == asked), None)
    drawn = default if default in ok else next(iter(o_["key"] for o_ in options if o_["ok"]), default)
    row = {"ok": False, "warn": True, "key": "chart",
           "text": f"{CHARTS[asked]['label'].lower()} asked for, but {(o or {}).get('why') or 'the data do not allow it'}"
                   f": drawn as {CHARTS[drawn]['label'].lower()}"}
    return drawn, asked, row


def meta(kind, options, drawn, asked):
    """What a panel reports about its chart types (PANEL_META)."""
    return {"chart_kind": kind, "charts": options, "chart": drawn, "chart_asked": asked}


def public():
    """The registry as the editor reads it: kinds in order, each chart's label and hint."""
    return {"kinds": {k: {"name": v["name"], "charts": list(v["charts"])} for k, v in KINDS.items()},
            "charts": {k: {"kind": v["kind"], "label": v["label"], "hint": v["hint"]} for k, v in CHARTS.items()}}


def label(key):
    return (CHARTS.get(key) or {}).get("label")
