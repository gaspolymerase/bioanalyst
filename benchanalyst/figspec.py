"""Figure specs: charts made from chat may only use stored results (REDESIGN §4.5).

A figure spec is data, not code. Each chart panel names the stored result keys it draws (a key pattern with
{sample}, as the run's artifact IDs are written) and never carries numbers of its own:

    {"style": {...figures.py style...},
     "panels": [{"id": "c", "chart": "pie", "title": "CD4+ vs CD4- within lymphocytes",
                 "series": [{"label": "CD4+", "key": "flow/metric/pct_cd4_of_lymph/{sample}"},
                            {"label": "CD4-", "key": "flow/metric/pct_cd4neg_of_lymph/{sample}"}],
                 "samples": ["c1", "c2", "c3"]}]}

validate(spec, store) refuses a panel that references a key the run did not store (NotStored, with the missing
keys, so the agent can propose an Analysis step that computes them) and any panel field that could smuggle in a
number (values, data, y, ...). render_panel() reads every value from the store, so a chart drawn from chat shows
exactly the stored numbers and redraws when they change.

    sample_colors(run_dir, style) -> {"by": "group" | "sample", "colors": {sample: hex}, "groups": {sample: group}}
    catalog(run_dir) -> the stored per-sample series a request can be matched against
"""

import json
import re
from pathlib import Path

import numpy as np

from .artifacts import ArtifactStore, clean_id_part

CHARTS = ("bar", "dots", "pie", "stacked", "box")
PANEL_FIELDS = {"id", "chart", "title", "series", "samples", "letter", "from_turn", "note", "ylabel"}
SERIES_FIELDS = {"label", "key", "unit"}
# fields that would carry numbers instead of keys: a spec with any of them is refused outright
FORBIDDEN = {"values", "value", "data", "y", "numbers", "points", "rows"}


class NotStored(ValueError):
    """A figure spec references results the analysis has not stored."""

    def __init__(self, missing, panel=None):
        self.missing = sorted(set(missing))
        self.panel = panel
        super().__init__(f"not stored in this analysis: {', '.join(self.missing[:8])}"
                         + (" …" if len(self.missing) > 8 else ""))


class BadSpec(ValueError):
    pass


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def panel_samples(panel, store, excluded=()):
    """The samples a panel draws: its own list, else every sample with a stored value for its first series."""
    if panel.get("samples"):
        return [s for s in panel["samples"] if s not in excluded]
    key = panel["series"][0]["key"]
    pat = re.compile("^" + re.escape(key).replace(re.escape("{sample}"), "([^/]+)") + "$")
    out = []
    for aid in store.items:
        m = pat.match(aid)
        if m and m.group(1) not in excluded:
            out.append(m.group(1))
    return sorted(out)


def panel_keys(panel, store, excluded=()):
    """Every stored result key the panel needs: [(series label, sample, key)]."""
    out = []
    for se in panel.get("series") or []:
        for s in panel_samples(panel, store, excluded):
            out.append((se["label"], s, se["key"].replace("{sample}", clean_id_part(s))))
    return out


def validate_panel(panel, store, excluded=()):
    if not isinstance(panel, dict):
        raise BadSpec("a panel must be an object")
    bad = set(panel) & FORBIDDEN
    if bad:
        raise BadSpec(f"a panel may not carry numbers ({', '.join(sorted(bad))}): it names stored result keys only")
    unknown = set(panel) - PANEL_FIELDS
    if unknown:
        raise BadSpec(f"unknown panel fields {sorted(unknown)}")
    if panel.get("chart") not in CHARTS:
        raise BadSpec(f"chart must be one of {CHARTS}")
    series = panel.get("series") or []
    if not series:
        raise BadSpec("a panel needs at least one series of stored results")
    for se in series:
        if not isinstance(se, dict) or not isinstance(se.get("key"), str) or set(se) - SERIES_FIELDS:
            raise BadSpec("each series is {label, key}: a stored result key with {sample}")
        if set(se) & FORBIDDEN:
            raise BadSpec("a series may not carry numbers")
        if "{sample}" not in se["key"]:
            raise BadSpec(f"series key {se['key']!r} must contain {{sample}}")
    keys = panel_keys(panel, store, excluded)
    if not keys:
        raise NotStored([se["key"] for se in series], panel.get("id"))
    missing = [k for _, _, k in keys if (store.get(k) is None or store.get(k).kind != "number")]
    if missing:
        raise NotStored(missing, panel.get("id"))
    return keys


# flow board panels (flowboard.py): a plot of stored events with the stored gates, named, never given numbers
FLOW_PANEL_KINDS = ("flow_plot", "flow_strategy")
FLOW_PANEL_FIELDS = {"kind", "type", "population", "sample", "x", "y", "scale", "overlay", "highlight", "title"}


def validate_flow_panel(panel, store, populations=(), samples=()):
    """A board panel names a population, a sample, channels, a plot type and a scale; it may not carry numbers and
    its population must have stored % of parent for the sample. Returns the clean spec (strings only)."""
    if not isinstance(panel, dict):
        raise BadSpec("a panel must be an object")
    bad = set(panel) & (FORBIDDEN - {"y"})      # "y" is the y channel's name here; every field must be a string
    if bad:
        raise BadSpec(f"a panel may not carry numbers ({', '.join(sorted(bad))}): it names stored results only")
    unknown = set(panel) - FLOW_PANEL_FIELDS - {"id"}
    if unknown:
        raise BadSpec(f"unknown panel fields {sorted(unknown)}")
    if panel.get("kind") not in FLOW_PANEL_KINDS:
        raise BadSpec(f"kind must be one of {FLOW_PANEL_KINDS}")
    clean = {}
    for k in FLOW_PANEL_FIELDS:
        v = panel.get(k)
        if v is None or v == "":
            continue
        if not isinstance(v, str):
            raise BadSpec(f"{k} must be a name, not {type(v).__name__}")
        clean[k] = v[:200]
    pop, smp = clean.get("population"), clean.get("sample")
    if not pop or pop not in populations:
        raise BadSpec(f"population must be one of {sorted(populations)}")
    if not smp or smp not in samples:
        raise BadSpec(f"sample must be one of {sorted(samples)}")
    for k in ("overlay", "highlight"):
        if clean.get(k) and clean[k] not in (samples if k == "overlay" else populations) \
                and not (k == "overlay" and clean[k] in ("all", "groups")):
            raise BadSpec(f"unknown {k} {clean[k]!r}")
    key = f"flow/{clean_id_part(smp)}/{clean_id_part(pop)}/pct_of_parent"
    if store is None or store.get(key) is None or store.get(key).kind != "number":
        raise NotStored([key], panel.get("id"))
    return clean


def validate(spec, store, excluded=()):
    """Raise BadSpec or NotStored unless every chart panel draws only stored results."""
    if not isinstance(spec, dict):
        raise BadSpec("a figure spec is an object")
    for p in spec.get("panels") or []:
        validate_panel(p, store, excluded)
    return True


# ------------------------------------------------------------------ colours shared by figures and Results cards
def sample_colors(run_dir, style=None):
    """Each sample's colour, the way figures.results_panel colours it: by group when groups are recorded (the
    scientist's group order, then the test's, then the rest sorted), else one colour per sample in name order."""
    from . import figedits
    from . import figures as fig
    rd = fig.RunData(run_dir)
    st = fig.load_style(run_dir)
    st.update(style or {})
    pal = fig.edited_palette(rd, st, figedits.load(run_dir))[0]       # with the Figures editor's colour changes
    order, grp, gfield = fig.series_order(rd, st)
    gcol = {g: pal[i % len(pal)] for i, g in enumerate(order)}
    return {"by": "group" if gfield else "sample", "group_field": gfield, "order": order,
            "colors": {s: gcol[g] for s, g in grp.items()}, "groups": grp if gfield else {}, "palette": st.get("palette"),
            "series": {g: gcol[g] for g in order}}


# ------------------------------------------------------------------ what can be charted
def catalog(run_dir):
    """Stored per-sample series: [{label, key, unit, samples, words}] from the reported results (figures.py) and,
    for flow, every population's % of its parent."""
    from . import figures as fig
    rd = fig.RunData(run_dir)
    out, seen = [], set()
    for _pid, title, ylabel, vals, vid in fig.results_series(rd):
        if vid and vid not in seen:
            seen.add(vid)
            a = next((rd.store.get(vid.replace("{sample}", clean_id_part(s))) for s in vals), None)
            out.append({"label": title, "key": vid, "unit": (a.unit if a else ""), "samples": sorted(vals),
                        "ylabel": ylabel, "reported": True})
    pops = {}
    for aid, a in rd.store.items.items():
        m = re.match(r"^flow/([^/]+)/([^/]+)/pct_of_parent$", aid)
        if m and a.kind == "number":
            pops.setdefault(m.group(2), set()).add(m.group(1))
    parents = {o.get("name"): o.get("parent") for o in ((rd.recipe.get("flow") or {}).get("ops") or [])
               if isinstance(o, dict) and o.get("name")}
    for pop, ss in sorted(pops.items()):
        key = f"flow/{{sample}}/{pop}/pct_of_parent"
        if key not in seen:
            par = parents.get(pop) or "parent"
            out.append({"label": f"{pop} (% of {'all events' if par == 'root' else par})", "key": key, "unit": "%",
                        "samples": sorted(ss), "ylabel": f"{pop} (% of {par})", "reported": False, "population": pop,
                        "parent": par})
    return out


# ------------------------------------------------------------------ drawing
def stored_values(panel, store, excluded=()):
    """{series label: {sample: value}} read from the store (after validate)."""
    out = {}
    for label, s, k in validate_panel(panel, store, excluded):
        out.setdefault(label, {})[s] = float(store.get(k).value)
    return out


def render_panel(panel, run_dir, out_dir, style=None, colors=None):
    """Draw one chat panel from stored results into out_dir (<id>.svg and .png). Returns {files, legend}."""
    from . import figures as fig
    run_dir, out_dir = Path(run_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    store = ArtifactStore.load(run_dir)
    rec = _read(run_dir / "recipe.json", {}) or {}
    excluded = set((rec.get("excluded") or {}))
    vals = stored_values(panel, store, excluded)
    st = fig.load_style(run_dir)
    st.update(style or {})
    colors = colors or sample_colors(run_dir, st)["colors"]
    pal = fig.PALETTES.get(st.get("palette"), fig.PALETTES["colorblind"])
    samples = panel_samples(panel, store, excluded)
    labels = [se["label"] for se in panel["series"]]
    chart = panel["chart"]
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fs = float(st.get("font_size", 8))
    w_in = float(st.get("width_mm", 85)) / 25.4
    plt.rcParams.update(fig.pub_rc({**st, "font_size": fs}))      # the final figures' font, sizes and lines
    grey = "#D0D0D4"
    if chart == "pie":
        fig_, axes = plt.subplots(1, len(samples), figsize=(w_in, w_in / max(len(samples), 1) * 1.05 + 0.3))
        axes = np.atleast_1d(axes)
        for ax, s in zip(axes, samples):
            v = [vals[lb].get(s, 0.0) for lb in labels]
            cols = [colors.get(s, pal[0])] + [grey] * (len(v) - 1) if len(v) <= 2 else pal[:len(v)]
            ax.pie(v, colors=cols, startangle=90, counterclock=False, wedgeprops={"width": 0.38, "linewidth": 0})
            parts_of_100 = abs(sum(v) - 100) < 1.5          # shares of one whole: label the first as a percentage
            ax.text(0, 0, f"{v[0]:.0f}%" if parts_of_100 else f"{v[0]:.3g}",
                    ha="center", va="center", fontsize=fs, fontweight="bold")
            ax.set_xlabel(s)
            ax.set_aspect("equal")
    else:
        fig_, ax = plt.subplots(figsize=(w_in, w_in * 0.7))
        x = np.arange(len(samples))
        if chart == "stacked":
            bottom = np.zeros(len(samples))
            for i, lb in enumerate(labels):
                v = np.array([vals[lb].get(s, 0.0) for s in samples])
                cols = [colors.get(s, pal[0]) for s in samples] if i == 0 else [grey] * len(samples)
                ax.bar(x, v, bottom=bottom, color=cols, width=0.62, edgecolor="white", linewidth=0.5, label=lb)
                bottom += v
        else:
            for i, lb in enumerate(labels):
                v = np.array([vals[lb].get(s, np.nan) for s in samples])
                off = (i - (len(labels) - 1) / 2) * (0.7 / len(labels))
                cols = [colors.get(s, pal[0]) for s in samples]
                if chart == "bar":
                    ax.bar(x + off, v, width=0.62 / len(labels), color=cols, alpha=0.35 if i == 0 else 0.2,
                           edgecolor=cols, linewidth=0.8)
                ax.scatter(x + off, v, s=16, color=cols, edgecolor="black", linewidth=fig.MIN_LW, zorder=3)
                if chart in ("dots", "box"):
                    for xi, vi in zip(x + off, v):
                        ax.hlines(vi, xi - 0.18, xi + 0.18, color="black", linewidth=0.8)
        ax.set_xticks(x, samples)
        ax.set_ylim(bottom=0)
        ax.set_ylabel(panel.get("ylabel") or (labels[0] if len(labels) == 1 else ""))
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        if len(labels) > 1:
            ax.legend(frameon=False, fontsize=fs - 1)
    fig_.suptitle(panel.get("title") or "", fontsize=fs + 1, x=0.02, ha="left")
    fig_.tight_layout()
    pid = clean_id_part(panel["id"])
    files = {}
    for ext in ("svg", "png"):
        p = out_dir / f"{pid}.{ext}"
        fig_.savefig(p, dpi=200 if ext == "png" else None, bbox_inches="tight")
        files[ext] = p.name
    plt.close(fig_)
    keys = sorted({se["key"].replace("{sample}", "<sample>") for se in panel["series"]})
    kind = {"pie": "Donuts, one per sample", "stacked": "Stacked bars, one per sample", "bar": "One bar per sample",
            "dots": "One dot per sample with its value marked", "box": "One dot per sample"}[chart]
    legend = (f"{panel.get('title') or ''}. {kind} ({len(samples)} samples), drawn from the stored results "
              f"{', '.join(keys)}; colours match the other panels.").lstrip(". ")
    return {"files": files, "legend": legend, "samples": samples}
