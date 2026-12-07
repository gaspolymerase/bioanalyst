"""The layouts' own panels (REDESIGN §3.5; research §2): figures a layout template places that the default figure
does not draw. Each is drawn only from what the analysis stored, hidden until a layout (or the scientist) puts it on
the page ("optional" in panels.json), and carries its figure-check rows ("checks").

    flow_strategy           the gating strategy strip to Nature's reporting summary: pseudocolor plots left to
                            right from all events to the reported population, "CD3-FITC" axis titles, tick numbers
                            only on the bottom-left plot, the stored % in every gate
    flow_representatives    one representative sample per group (nearest the group median) at the reported gate
    flow_histogram          the reported gate's channel per group, normalised to mode (% of max)
    flow_composition_<pop>  stacked bars per sample of the stored % of <pop>'s gated children
    plate_drt_<plate>       dose-response with the stored IC50 table beside it
    plate_forest_<plate>    stored IC50 and 95% CI per compound on a log axis
    qpcr_genes              every target's fold change on one shared log2 axis
    wb_strip_<blot>_<t>     the cropped band strips with MW marks, lane labels and the loading control
    ihc_channels            a field per group: each channel in greyscale, then a colour-blind-safe merge
    ihc_objects             the nucleus channel and the stored segmentation overlay of a representative field
    ihc_nuclei_density      nuclei per mm² per sample by group (stored table ihc/samples)

    extra_panels(rd, style, out_dir, gfield) -> [panel]
"""

import json
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd

from . import figstyle as FS
from . import figures as F
from .artifacts import ArtifactStore, clean_id_part


def extra_panels(rd, style, out_dir, gfield):
    out = []
    makers = [flow_strategy_panel, flow_representatives_panel, flow_histogram_panel, flow_composition_panel,
              plate_extra_panels, qpcr_genes_panel, wb_strip_panels, ihc_channels_panel, ihc_objects_panel,
              ihc_density_panel]
    for mk in makers:
        try:
            got = mk(rd, style, out_dir, gfield)
        except Exception as e:  # noqa: BLE001 - one optional panel must not stop the others
            F.FIT_PROBLEMS[f"_{mk.__name__}"] = {"error": f"{type(e).__name__}: {e}"[:200]}
            continue
        for p in ([got] if isinstance(got, dict) else (got or [])):
            p["optional"] = True
            out.append(p)
    return out


def _meta(pid, **kw):
    F.PANEL_META[pid] = {**F.PANEL_META.get(pid, {}), **kw}


# ------------------------------------------------------------------ flow: shared helpers
def _flow(rd, out_dir):
    """The analysis replayed on its FCS files (cached for this drawing), or None."""
    cache = F._CTX.setdefault("cache", {})
    if "flow" in cache:
        return cache["flow"]
    cache["flow"] = None
    ops = (rd.recipe.get("flow") or {}).get("ops", [])
    data = Path(rd.meta.get("data_dir") or "")
    fcs = sorted(data.glob("*.fcs")) if ops and data.is_dir() else []
    if not fcs:
        return None
    from .assays.flow import replay
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="ba-flowfig-"))
    try:
        cache["flow"] = replay({"ops": ops}, fcs, ArtifactStore(tmp))
    except Exception:  # noqa: BLE001 - no figure rather than a failed view
        cache["flow"] = None
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    return cache["flow"]


def _metric_target(rd):
    """(metric name, numerator population, denominator population) of the reported flow metric, else None."""
    for o in (rd.recipe.get("flow") or {}).get("ops", []):
        if isinstance(o, dict) and o.get("op") == "metric" and o.get("numerator"):
            return o.get("name"), o["numerator"], o.get("denominator")
    return None


def _chain(fs, target):
    """[(parent, child)] from all events to the target population."""
    out, cur, seen = [], target, set()
    while cur in fs.gates and cur not in seen:
        seen.add(cur)
        par = fs.gates[cur]["parent"]
        out.append((par, cur))
        cur = par
    return out[::-1]


def _mf(fs, idx):
    """'marker-fluorochrome' axis title (Nature): 'CD3 FITC' -> 'CD3-FITC'; scatter channels as named."""
    first = next(iter(fs.samples.values()))
    pnn = first.pnn[idx]
    stain = (fs.panel.get(pnn) or (first.pns[idx] if idx < len(first.pns) else "") or "").strip()
    if not stain:
        return pnn
    parts = stain.split()
    return "-".join(parts[:2]) if len(parts) >= 2 else parts[0]


def _rule_idx(fs, rule):
    try:
        return fs.channel_index(rule["channel"])
    except Exception:  # noqa: BLE001
        return None


def _other_channel(fs, x_idx, prefer=None):
    """A y channel for a threshold gate's plot: the next gate's channel, else a scatter channel, else another."""
    if prefer is not None and prefer != x_idx:
        return prefer
    chans = list(fs.channels)
    for i, n in enumerate(chans):
        if i != x_idx and re.match(r"^SSC", n, re.I):
            return i
    for i, n in enumerate(chans):
        if i != x_idx and re.match(r"^FSC", n, re.I):
            return i
    for i, n in enumerate(chans):
        if i != x_idx and not re.match(r"^time", n, re.I):
            return i
    return None


def _pct(rd, sample, pop):
    a = rd.store.get(f"flow/{clean_id_part(sample)}/{pop}/pct_of_parent")
    return float(a.value) if a is not None and a.kind == "number" and a.value is not None else None


def _rep_samples(rd, fs, style, gfield, per_group=1):
    """Representative samples per group: nearest the group's median of the reported metric (else the median-sized
    sample). Returns [(group, [samples])]."""
    tgt = _metric_target(rd)
    vals = {}
    if tgt:
        for s in fs.samples:
            a = rd.store.get(f"flow/metric/{tgt[0]}/{clean_id_part(s)}")
            if a is not None and a.kind == "number":
                vals[s] = float(a.value)
    samples = [s for s in fs.samples if s not in rd.excluded]
    grp = F._groups(rd, samples, gfield) if gfield else {s: "all" for s in samples}
    order, _, _ = F.series_order(rd, style) if gfield else (["all"], None, None)
    out = []
    for g in order:
        ss = [s for s in samples if grp.get(s) == g]
        if not ss:
            continue
        if vals and all(s in vals for s in ss):
            med = float(np.median([vals[s] for s in ss]))
            ss = sorted(ss, key=lambda s: (abs(vals[s] - med), s))
        out.append((g, ss[:per_group]))
    return out


def _density_scatter(ax, x, y, style, size=0.8):
    """A pseudocolor plot: every event coloured by its local density (outliers kept), densest drawn last."""
    if len(x) < 2:
        return
    H, xe, ye = np.histogram2d(x, y, bins=64)
    ix = np.clip(np.searchsorted(xe, x) - 1, 0, H.shape[0] - 1)
    iy = np.clip(np.searchsorted(ye, y) - 1, 0, H.shape[1] - 1)
    d = H[ix, iy]
    o = np.argsort(d)
    cmap = FS.PALETTES[style.get("continuous") or "viridis"]["cmap"]
    ax.scatter(np.asarray(x)[o], np.asarray(y)[o], c=np.log1p(d[o]), s=size, cmap=cmap, linewidths=0,
               rasterized=True)


def _limits(v, cuts=()):
    lo, hi = np.percentile(v, [0.3, 99.7]) if len(v) > 1 else (0.0, 1.0)
    for c in cuts:
        if c is not None:
            lo, hi = min(lo, c), max(hi, c)
    pad = 0.05 * ((hi - lo) or 1.0)
    return lo - pad, hi + pad


def _gate_view(fs, rd, parent, child, nxt_idx=None):
    """How to draw the step parent -> child: {x, y, regions: [(label pop, kind, geometry)]} or None."""
    g = fs.gates.get(child) or {}
    if g.get("kind") == "2d":
        return {"x": fs.channel_index(g["x"]), "y": fs.channel_index(g["y"]), "gates": [("poly", child, g)]}
    if g.get("rules"):
        xi = _rule_idx(fs, g["rules"][0])
        if xi is None:
            return None
        sib = [n for n, s in fs.gates.items() if n != child and s.get("parent") == parent and s.get("rules")
               and _rule_idx(fs, s["rules"][0]) == xi]
        return {"x": xi, "y": _other_channel(fs, xi, nxt_idx), "gates": [("cut", child, g)] +
                [("cut", n, fs.gates[n]) for n in sib]}
    comb = g.get("combine") or {}
    if comb.get("exclude") and comb.get("include") in ([parent], ["root"]):
        ex = fs.gates.get(comb["exclude"][0]) or {}
        if ex.get("rules"):
            xi = _rule_idx(fs, ex["rules"][0])
            if xi is not None:
                return {"x": xi, "y": _other_channel(fs, xi, nxt_idx), "gates": [("not", child, ex)]}
    return None


def _draw_gate(ax, rd, fs, sample, kind, pop, g, style, xi, show_pct=True):
    """Draw one gate on a plot of its parent, with its stored % (of the parent) in its corner. Returns the % or
    None when it is not stored."""
    lo_x, hi_x = ax.get_xlim()
    lo_y, hi_y = ax.get_ylim()
    pct = _pct(rd, sample, pop)
    fsz = F._pt(style, -1)
    if kind == "poly":
        poly = np.asarray(g["polygons"].get(sample) or next(iter(g["polygons"].values()), []), float)
        if len(poly):
            ax.plot(np.r_[poly[:, 0], poly[:1, 0]], np.r_[poly[:, 1], poly[:1, 1]], color="black", lw=0.7)
            tx, ty = poly[:, 0].min(), poly[:, 1].max()
            if show_pct and pct is not None:
                ax.text(tx, ty, f"{pct:.1f}", ha="left", va="bottom", fontsize=fsz, weight="bold")
        return pct
    rule = g["rules"][0]
    th = (g.get("thresholds") or {}).get(sample, {}).get(rule["channel"])
    if th is None:
        return pct
    above = rule["op"] in (">", ">=")
    if kind == "not":                                # live = all minus dead: the region on the other side
        above = not above
    x0, x1 = (th, hi_x) if above else (lo_x, th)
    from matplotlib.patches import Rectangle
    ax.add_patch(Rectangle((x0, lo_y), x1 - x0, hi_y - lo_y, fill=False, edgecolor="black", lw=0.7, clip_on=True))
    if show_pct and pct is not None:
        ax.text(x0 + 0.03 * (hi_x - lo_x) if above else x1 - 0.03 * (hi_x - lo_x), hi_y - 0.04 * (hi_y - lo_y),
                f"{pct:.1f}", ha="left" if above else "right", va="top", fontsize=fsz, weight="bold",
                bbox={"boxstyle": "square,pad=0.1", "fc": "white", "ec": "none", "alpha": 0.75})
    return pct


def _square_grid(plt, w, rows, cols, max_cell=1.2, extra_h=0.5, extra_w=0.3):
    """Square plots of at most max_cell inches, left to right from the left edge (the rest of the width stays
    empty instead of stretching the plots). Returns (fig, axes[rows][cols])."""
    cell = max(0.55, min((w - extra_w) / cols, max_cell))
    spare = max(0.0, w - extra_w - cell * cols)
    ratios = [1.0] * cols + ([spare / cell] if spare > 0.08 else [])
    fig = plt.figure(figsize=(w, cell * rows + extra_h), layout="constrained")
    fig.get_layout_engine().set(w_pad=0.02, h_pad=0.02, wspace=0.06, hspace=0.06)
    gs = fig.add_gridspec(rows, len(ratios), width_ratios=ratios)
    axes = [[fig.add_subplot(gs[r, c]) for c in range(cols)] for r in range(rows)]
    for row in axes:
        for ax in row:
            ax.set_box_aspect(1)
    return fig, axes


def _ticks(ax, numbers):
    from matplotlib.ticker import MaxNLocator
    ax.xaxis.set_major_locator(MaxNLocator(nbins=3))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=3))
    if not numbers:
        ax.tick_params(labelbottom=False, labelleft=False)


# ------------------------------------------------------------------ flow: gating strategy strip (flow A)
def flow_strategy_panel(rd, style, out_dir, gfield):
    pid = "flow_strategy"
    if not F._want(pid):
        return None
    fs = _flow(rd, out_dir)
    tgt = _metric_target(rd)
    if fs is None or not tgt or tgt[1] not in fs.gates:
        return None
    steps = _chain(fs, tgt[1])
    reps = _rep_samples(rd, fs, style, gfield)
    rep = reps[0][1][0] if reps else next(iter(fs.samples))
    views = []
    for k, (par, child) in enumerate(steps):
        nxt = None
        if k + 1 < len(steps):
            ng = fs.gates.get(steps[k + 1][1]) or {}
            if ng.get("rules"):
                nxt = _rule_idx(fs, ng["rules"][0])
        v = _gate_view(fs, rd, par, child, nxt)
        if v and v["y"] is not None and par in fs.pops[rep]:
            views.append((par, child, v))
    if not views:
        return None
    plt = F._plt(style)
    w = F._width_in(style)
    n = len(views)
    fig, axes = _square_grid(plt, w, 1, n, max_cell=1.2, extra_h=0.5)
    pcts, missing = [], []
    for k, (par, child, v) in enumerate(views):
        ax = axes[0][k]
        x, y = fs._values(rep, v["x"], par), fs._values(rep, v["y"], par)
        cuts = [(gg.get("thresholds") or {}).get(rep, {}).get(gg["rules"][0]["channel"]) for kind, _, gg in v["gates"]
                if kind != "poly" and gg.get("rules")]
        polys = [np.asarray(gg["polygons"].get(rep) or [], float) for kind, _, gg in v["gates"] if kind == "poly"]
        ax.set_xlim(*_limits(x, cuts + [p[:, 0].min() for p in polys if len(p)] + [p[:, 0].max() for p in polys if len(p)]))
        ax.set_ylim(*_limits(y, [p[:, 1].min() for p in polys if len(p)] + [p[:, 1].max() for p in polys if len(p)]))
        _density_scatter(ax, x, y, style)
        for kind, pop, gg in v["gates"]:
            got = _draw_gate(ax, rd, fs, rep, kind, pop, gg, style, v["x"])
            (pcts if got is not None else missing).append(pop)
        ax.set_xlabel(_mf(fs, v["x"]), fontsize=F._pt(style, -1), labelpad=1)
        ax.set_ylabel(_mf(fs, v["y"]), fontsize=F._pt(style, -1), labelpad=1)
        ax.set_title("All events" if par == "root" else par, fontsize=F._pt(style, -1), pad=3)
        _ticks(ax, numbers=(k == 0))
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(True)
        ax.tick_params(labelsize=F._pt(style, -1), length=2)
    from matplotlib.patches import ConnectionPatch
    for k in range(n - 1):                          # the next plot is the population inside this gate
        con = ConnectionPatch(xyA=(1.0, 1.06), coordsA=axes[0][k].transAxes, xyB=(0.0, 1.06),
                              coordsB=axes[0][k + 1].transAxes, arrowstyle="-|>", lw=0.6, color="#555555",
                              mutation_scale=6)
        con.set_in_layout(False)
        fig.add_artist(con)
    files = F._save(plt, fig, out_dir, pid)
    path = " → ".join(["all events"] + [c for _, c, _ in views])
    tr = {fs.panel.get(p, p): t["kind"] for p, t in fs.transforms.items()}
    legend = (f"Gating strategy ({rep}, the sample nearest its group's median {F.pretty(tgt[0])}): {path}. Pseudocolor "
              "plots (colour = local event density, every event drawn), each titled by the population it shows; the "
              "boxed region is the next gate, with its stored % of the parent"
              + (f" (stored results flow/{rep}/<population>/pct_of_parent)" if pcts else "") + ". Tick numbers on the "
              "first plot only; axes are marker-fluorochrome"
              + (f"; transformed channels: {', '.join(f'{k} ({v})' for k, v in tr.items())}" if tr else "") + ".")
    checks = [{"key": "flow", "ok": True, "text": "gating strategy: tick numbers only on the bottom-left plot, "
               "marker-fluorochrome axis titles"},
              {"key": "flow", "ok": not missing, "text": "a % in every gate" if not missing else
               f"no stored % for {', '.join(missing)}"}]
    _meta(pid, kind="strategy", checks=checks, steps=len(views), sample=rep)
    return {"id": pid, "kind": "method", "title": "Gating strategy", "legend": legend, "files": files,
            "checks": checks, "layout_role": "strategy"}


# ------------------------------------------------------------------ flow: representatives per group (flow B)
def flow_representatives_panel(rd, style, out_dir, gfield):
    pid = "flow_representatives"
    if not F._want(pid) or not gfield:
        return None
    fs = _flow(rd, out_dir)
    tgt = _metric_target(rd)
    if fs is None or not tgt or tgt[1] not in fs.gates:
        return None
    par = fs.gates[tgt[1]]["parent"]
    v = _gate_view(fs, rd, par, tgt[1])
    if not v or v["y"] is None:
        return None
    reps = [(g, ss) for g, ss in _rep_samples(rd, fs, style, gfield, per_group=2) if ss]
    if not reps:
        return None
    from . import figcharts as FC
    cut = all(kind in ("cut", "not") for kind, _p, _g in v["gates"])
    opts = FC.flow_options(1, 1 if cut else 0, one_gate=True)
    mode, asked, row = FC.resolve(F._edits(), pid, "flow", opts, "flow_density")
    pal = F.palette_of(style)
    order = F.series_order(rd, style)[0]
    ncol = max(len(ss) for _, ss in reps)
    plt = F._plt(style)
    w = F._width_in(style)
    fig, axes = _square_grid(plt, w, len(reps), ncol, max_cell=1.1, extra_h=0.45, extra_w=0.45)
    # the same axis limits in every tile, from all shown samples together
    allx = np.concatenate([fs._values(s, v["x"], par) for _, ss in reps for s in ss])
    ally = np.concatenate([fs._values(s, v["y"], par) for _, ss in reps for s in ss])
    xl, yl = _limits(allx), _limits(ally)
    for r, (g, ss) in enumerate(reps):
        for c in range(ncol):
            ax = axes[r][c]
            if c >= len(ss):
                ax.axis("off")
                continue
            s = ss[c]
            ax.set_xlim(*xl)
            ax.set_ylim(*yl)
            if mode == "flow_hist":                  # the gated channel alone: events per bin as % of the tallest
                hv, he = np.histogram(fs._values(s, v["x"], par), bins=64, range=xl)
                ax.step(he[:-1], hv / max(hv.max(), 1) * 100.0, where="post", color="#2E2E2E", lw=0.8)
                ax.set_ylim(0, 108)
            elif mode in ("flow_dot", "flow_contour"):
                F.flow_events(ax, fs._values(s, v["x"], par), fs._values(s, v["y"], par), mode)
            else:
                _density_scatter(ax, fs._values(s, v["x"], par), fs._values(s, v["y"], par), style)
            for kind, pop, gg in v["gates"]:
                _draw_gate(ax, rd, fs, s, kind, pop, gg, style, v["x"])
            bottom_left = r == len(reps) - 1 and c == 0
            _ticks(ax, numbers=bottom_left)
            ax.tick_params(labelsize=F._pt(style, -1), length=2)
            for sp in ("top", "right"):
                ax.spines[sp].set_visible(True)
            ax.set_title(s, fontsize=F._pt(style, -1), pad=2)
            if r == len(reps) - 1:
                ax.set_xlabel(_mf(fs, v["x"]), fontsize=F._pt(style, -1), labelpad=1)
            if c == 0:
                ax.set_ylabel(f"{g}\n{'% of max' if mode == 'flow_hist' else _mf(fs, v['y'])}", fontsize=F._pt(style, -1),
                              labelpad=1)
                ax.yaxis.label.set_color(pal[order.index(g) % len(pal)] if g in order else "black")
    files = F._save(plt, fig, out_dir, pid)
    legend = (f"Representative samples per {gfield}: the {'two samples' if ncol > 1 else 'sample'} nearest each "
              f"group's median {F.pretty(tgt[0])}, gated on {par} with the {tgt[1]} gate and its stored % of {par}. Same "
              "axes and limits in every tile; tick numbers on the bottom-left tile only. Samples shown: "
              + "; ".join(f"{g}: {', '.join(ss)}" for g, ss in reps) + ".")
    legend += {"flow_dot": " Every event is drawn as a dot.",
               "flow_contour": " Contour lines of the event density (log-spaced levels); events outside the lowest "
                               "level as dots.",
               "flow_hist": " Each tile is a histogram of the gated channel (events per bin as % of the tallest bin) "
                            "with the cut."}.get(mode, " Events coloured by their local density (pseudocolour).")
    checks = [{"key": "flow", "ok": True, "text": "representatives: tick numbers only on the bottom-left tile"}]
    if row:
        checks.append(row)
    _meta(pid, kind="representatives", checks=checks, map="sequential" if mode == "flow_density" else None,
          **FC.meta("flow", opts, mode, asked))
    return {"id": pid, "kind": "method", "title": "Representative samples", "legend": legend, "files": files,
            "checks": checks, "layout_role": "representatives"}


# ------------------------------------------------------------------ flow: histogram overlay (flow D)
def flow_histogram_panel(rd, style, out_dir, gfield):
    pid = "flow_histogram"
    if not F._want(pid):
        return None
    fs = _flow(rd, out_dir)
    tgt = _metric_target(rd)
    if fs is None or not tgt or tgt[1] not in fs.gates or not (fs.gates[tgt[1]].get("rules")):
        return None
    g = fs.gates[tgt[1]]
    par = g["parent"]
    xi = _rule_idx(fs, g["rules"][0])
    if xi is None:
        return None
    reps = _rep_samples(rd, fs, style, gfield)
    pal = F.palette_of(style)
    order = F.series_order(rd, style)[0] if gfield else ["all"]
    from scipy.ndimage import gaussian_filter1d
    allv = np.concatenate([fs._values(ss[0], xi, par) for _, ss in reps if ss])
    lo, hi = _limits(allv)
    det = FS.details_for(F._edits(), pid)
    if det["hist_layout"] == "stacked" and len(reps) >= 2:
        return _histogram_stack(rd, fs, g, tgt, par, xi, reps, pal, order, style, out_dir, pid, det, lo, hi, gfield)
    plt, (fig, ax) = F._fig(style, 0.62)
    ends = []
    for grp, ss in reps:
        s = ss[0]
        v = fs._values(s, xi, par)
        h, e = np.histogram(v, bins=120, range=(lo, hi))
        h = gaussian_filter1d(h.astype(float), 1.5)
        y = 100 * h / h.max() if h.max() > 0 else h
        xc = (e[:-1] + e[1:]) / 2
        c = pal[order.index(grp) % len(pal)] if grp in order else pal[0]
        ax.plot(xc, y, color=c, lw=0.9)
        k = int(np.argmax(y))
        ends.append((f"{grp if gfield else s}", float(xc[k]), float(y[k]), c))
        th = (g.get("thresholds") or {}).get(s, {}).get(g["rules"][0]["channel"])
        if th is not None:
            ax.axvline(th, color=c, lw=F.MIN_LW, ls=(0, (3, 2)))
    ax.set_xlim(lo, hi)
    ax.set_ylim(0, 112)
    ax.set_xlabel(_mf(fs, xi))
    ax.set_ylabel("% of max")
    for lab, x, y, c in ends:
        ax.annotate(lab, (x, y), xytext=(3, 2), textcoords="offset points", fontsize=F._pt(style, -1), color=c,
                    ha="left", va="bottom")
    files = F._save(plt, fig, out_dir, pid)
    legend = (f"{_mf(fs, xi)} within {par}, one representative sample per {'group' if gfield else 'analysis'} "
              f"({'; '.join(f'{g}: {ss[0]}' for g, ss in reps)}), each normalised to its mode (100% = the highest bin); "
              f"dashed: that sample's {tgt[1]} cut. No FMO or isotype control was recorded.")
    _meta(pid, kind="histogram")
    return {"id": pid, "kind": "method", "title": f"{_mf(fs, xi)} histograms", "legend": legend, "files": files,
            "layout_role": "histogram"}


def _histogram_stack(rd, fs, g, tgt, par, xi, reps, pal, order, style, out_dir, pid, det, lo, hi, gfield):
    """The histograms as offset rows (the example figures' stacked look): one row per group from the top, the first
    group (the reference) as a grey-toned line over a light fill, the others filled in their colours, the last row
    in the palette's highlight colour when asked, each row's name inside it at the left, a box around the plot."""
    from scipy.ndimage import gaussian_filter1d
    roles = FS.palette_roles(style.get("palette"), pal)
    n = len(reps)
    plt, (fig, ax) = F._fig(style, min(0.42 + 0.14 * n, 1.0))
    for k, (grp, ss) in enumerate(reps):
        s = ss[0]
        v = fs._values(s, xi, par)
        h, e = np.histogram(v, bins=120, range=(lo, hi))
        h = gaussian_filter1d(h.astype(float), 1.5)
        y = h / h.max() if h.max() > 0 else h
        xc = (e[:-1] + e[1:]) / 2
        slot = order.index(grp) if grp in order else k
        r = roles[slot % len(roles)]
        if det["hist_highlight"] == "last" and k == n - 1 and k > 0:
            r = roles[-1] if len(roles) > 1 else r       # the palette's last colour marks the highlighted row
        base = float(n - 1 - k)
        ax.fill_between(xc, base, base + 0.86 * y, color=r["fill"], linewidth=0, zorder=1)
        ax.plot(xc, base + 0.86 * y, color=r["edge"], lw=0.8, zorder=2)
        if k < n - 1:
            ax.axhline(base, color="#A6A6A6", lw=F.MIN_LW, zorder=3)
        ax.text(lo + 0.02 * (hi - lo), base + 0.62, grp if gfield else s, ha="left", va="center",
                fontsize=F._pt(style, -1), zorder=4)
        th = (g.get("thresholds") or {}).get(s, {}).get(g["rules"][0]["channel"])
        if th is not None:
            ax.vlines(th, base, base + 0.95, color=r["edge"], lw=F.MIN_LW, linestyles=[(0, (3, 2))], zorder=2)
    ax.set_xlim(lo, hi)
    ax.set_ylim(0, n)
    ax.set_yticks([])
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(True)
    ax.set_xlabel(_mf(fs, xi))
    files = F._save(plt, fig, out_dir, pid)
    legend = (f"{_mf(fs, xi)} within {par}, one representative sample per {'group' if gfield else 'analysis'} "
              f"({'; '.join(f'{gg}: {ss[0]}' for gg, ss in reps)}), stacked as offset rows from the top, each "
              f"normalised to its mode (row height = the highest bin); dashed: that sample's {tgt[1]} cut."
              + (" The last row is highlighted." if det["hist_highlight"] == "last" else "")
              + " No FMO or isotype control was recorded.")
    _meta(pid, kind="histogram", stacked=True)
    return {"id": pid, "kind": "method", "title": f"{_mf(fs, xi)} histograms", "legend": legend, "files": files,
            "layout_role": "histogram"}


# ------------------------------------------------------------------ flow: composition per sample (flow F)
def flow_composition_panel(rd, style, out_dir, gfield):
    tgt = _metric_target(rd)
    ops = (rd.recipe.get("flow") or {}).get("ops", [])
    parents = {o.get("name"): o.get("parent") for o in ops if isinstance(o, dict) and o.get("name") and o.get("parent")}
    if not tgt or tgt[1] not in parents:
        return None
    par = parents[tgt[1]]
    kids = [n for n, p in parents.items() if p == par]
    pid = f"flow_composition_{clean_id_part(par)}"
    if not F._want(pid) or len(kids) < 2:
        return None
    samples = sorted({aid.split("/")[1] for aid in rd.store.items if aid.startswith("flow/") and
                      aid.endswith(f"/{kids[0]}/pct_of_parent")} - set(rd.excluded))
    vals = {k: {s: _pct(rd, s, k) for s in samples} for k in kids}
    if not samples or any(v is None for k in kids for v in vals[k].values()):
        return None
    grp = F._groups(rd, samples, gfield) if gfield else {s: "" for s in samples}
    order = F.series_order(rd, style)[0] if gfield else [""]
    samples.sort(key=lambda s: (order.index(grp[s]) if grp[s] in order else 99, s))
    pal = F.base_palette(style)
    gpal = F.palette_of(style)
    plt, (fig, ax) = F._fig(style, 0.62)
    bottom = np.zeros(len(samples))
    ends = []
    for i, k in enumerate(kids):
        v = np.array([vals[k][s] for s in samples])
        c = pal[(i + 1) % len(pal)]                  # cell populations, not groups: the palette after the first
        ax.bar(range(len(samples)), v, bottom=bottom, color=c, width=0.7, edgecolor="white", linewidth=F.MIN_LW)
        ends.append((k, len(samples) - 1 + 0.4, float(bottom[-1] + v[-1] / 2), c))
        bottom += v
    F._xlabels(ax, range(len(samples)), samples, style)
    if gfield:
        for t, s in zip(ax.get_xticklabels(), samples):
            t.set_color(gpal[order.index(grp[s]) % len(gpal)] if grp[s] in order else "black")
    ax.set_ylim(0, 100)
    ax.set_ylabel(f"% of {par}")
    ax.set_xlim(-0.6, len(samples) - 0.4)
    F._direct_labels(ax, ends, style)
    files = F._save(plt, fig, out_dir, pid)
    legend = (f"Composition of {par} per sample: the stored % of {par} of each gated population ({', '.join(kids)}; "
              f"stored results flow/<sample>/<population>/pct_of_parent), stacked; one bar per sample, not pooled"
              + (f", ordered by {gfield} (sample names in the group colours)" if gfield else "") + ". The rest of each "
              "bar up to 100% is not gated into these populations.")
    _meta(pid, kind="composition")
    return {"id": pid, "kind": "results", "title": f"Composition of {par}", "legend": legend, "files": files,
            "layout_role": "composition"}


# ------------------------------------------------------------------ plate reader: IC50 table and forest (C, D)
def _ic50s(rd, p, comps):
    out = []
    for c in comps:
        what = "ic50" if rd.store.get(f"plate/{p}/{c}/ic50") is not None else "ec50"
        a = rd.store.get(f"plate/{p}/{c}/{what}")
        lo, hi = rd.store.get(f"plate/{p}/{c}/{what}_ci_low"), rd.store.get(f"plate/{p}/{c}/{what}_ci_high")
        out.append({"compound": c, "what": what.upper(), "value": a.value if a is not None else None,
                    "number": a is not None and a.kind == "number",
                    "lo": lo.value if lo is not None and lo.kind == "number" else None,
                    "hi": hi.value if hi is not None and hi.kind == "number" else None,
                    "unit": F.unit_text(a.unit, conc=True) if a is not None else "", "id": a.id if a is not None else None})
    return out


def _dr_axes(ax, rd, p, comps, style, pal, labels=True):
    for i, c in enumerate(comps):
        t = rd.table(f"plate/{p}/{c}/doses")
        if t is None or t.empty:
            continue
        ycol = next((k for k in t.columns if k.startswith("mean_")), None)
        scol = next((k for k in t.columns if k.startswith("sd_")), None)
        col = pal[i % len(pal)]
        ax.errorbar(t["conc"], t[ycol], yerr=t[scol] if scol else None, fmt="o", ms=2.6, color=col, capsize=1.5,
                    lw=0.6)
        ct = rd.table(f"plate/{p}/{c}/curve")
        if ct is not None and not ct.empty:
            ax.plot(ct["conc"], ct[ct.columns[1]], color=col, lw=0.8)
    ax.set_xscale("log")
    F._log_axis(ax, "x")
    ax.axhline(50, lw=F.MIN_LW, color="#999999", ls=":")
    md = next((rd.store.get(f"plate/{p}/{c}/max_dose") for c in comps if rd.store.get(f"plate/{p}/{c}/max_dose")), None)
    du = F.unit_text(md.unit, conc=True) if md is not None else ""
    ax.set_xlabel(f"Dose ({du}, log)" if du else "Dose (log)")
    ax.set_ylabel("Response (% of vehicle)")
    return du


def dose_chart(rd, pid, p, comps, default):
    """(drawn chart, check row, chart meta) of a dose-response panel: the curves with their points, or each
    compound's stored IC50 with its 95% CI."""
    from . import figcharts as FC
    rows = _ic50s(rd, p, comps)
    n_ci = len([r for r in rows if r["number"] and r["lo"] is not None and r["hi"] is not None])
    opts = FC.dose_options(bool(comps), n_ci)
    drawn, asked, row = FC.resolve(F._edits(), pid, "dose", opts, default)
    return drawn, row, FC.meta("dose", opts, drawn, asked)


def ic50_forest(rd, style, out_dir, pid, p, comps, cmeta=None, row=None):
    """Each compound's stored IC50 (or EC50) and its 95% CI on a log axis, in the plate's compound order."""
    pal = F.palette_of(style)
    num = [r for r in _ic50s(rd, p, comps) if r["number"] and r["lo"] is not None and r["hi"] is not None]
    if not num:
        return None
    plt, (fig, ax) = F._fig(style, max(0.32, 0.09 * len(num) + 0.18))
    for k, r in enumerate(num):
        c = pal[comps.index(r["compound"]) % len(pal)]
        ax.plot([r["lo"], r["hi"]], [k, k], color=c, lw=0.9)
        ax.scatter([r["value"]], [k], s=18, color=c, zorder=3, edgecolors="white", linewidths=F.MIN_LW)
    ax.set_yticks(range(len(num)), [r["compound"] for r in num])
    ax.invert_yaxis()
    ax.set_xscale("log")
    F._log_axis(ax, "x")
    ax.set_xlabel(f"{num[0]['what']} ({num[0]['unit']}) with 95% CI")
    ax.margins(y=0.25)
    lab = (style.get("labels") or {}).get(pid, {})
    F._title(ax, lab, style)
    files = F._save(plt, fig, out_dir, pid)
    legend = (f"{p}: each compound's stored {num[0]['what']} (dot) and 95% confidence interval (line) on a log "
              f"axis, in the plate's compound order (stored results plate/{p}/<compound>/"
              f"{num[0]['what'].lower()}, _ci_low, _ci_high).")
    _meta(pid, kind="forest", **(cmeta or {}))
    return {"id": pid, "kind": "results", "title": f"{p} {num[0]['what']} comparison", "legend": legend,
            "files": files, "layout_role": "forest", **({"checks": [row]} if row else {})}


def plate_extra_panels(rd, style, out_dir, gfield):
    out = []
    plates = sorted({a.id.split("/")[1] for a in rd.store.items.values() if a.id.startswith("plate/")})
    pal = F.palette_of(style)
    for p in plates:
        comps = sorted({a.id.split("/")[2] for a in rd.store.items.values()
                        if a.id.startswith(f"plate/{p}/") and a.id.endswith("/doses")})
        if not comps:
            continue
        rows = _ic50s(rd, p, comps)
        pid = f"plate_drt_{clean_id_part(p)}"
        if F._want(pid):
            chart, row, cmeta = dose_chart(rd, pid, p, comps, "curve")
            got = ic50_forest(rd, style, out_dir, pid, p, comps, cmeta, row) if chart == "ic50" else None
            if got:
                got["layout_role"] = "dose_table"
                out.append(got)
            else:
                plt = F._plt(style)
                w = F._width_in(style)
                fig = plt.figure(figsize=(w, min(w * 0.42, 2.4)), layout="constrained")
                gs = fig.add_gridspec(1, 2, width_ratios=[1.35, 1])
                ax = fig.add_subplot(gs[0])
                _dr_axes(ax, rd, p, comps, style, pal)
                tx = fig.add_subplot(gs[1])
                tx.axis("off")
                what = rows[0]["what"] if rows else "IC50"
                fsz = F._pt(style, -1)
                tx.text(0.0, 0.95, f"{what} (95% CI)", fontsize=fsz, weight="bold", va="top", transform=tx.transAxes)
                for k, r in enumerate(rows):
                    y = 0.80 - k * 0.13
                    tx.scatter([0.02], [y - 0.02], s=12, color=pal[k % len(pal)], transform=tx.transAxes, clip_on=False)
                    tx.text(0.07, y, r["compound"], fontsize=fsz, va="top", transform=tx.transAxes, color=pal[k % len(pal)])
                    val = (f"{r['value']:.3g} {r['unit']}" + (f" [{r['lo']:.3g}, {r['hi']:.3g}]" if r["lo"] is not None else "")
                           ) if r["number"] else str(r["value"])
                    tx.text(0.48, y, val, fontsize=fsz, va="top", transform=tx.transAxes)
                files = F._save(plt, fig, out_dir, pid)
                legend = (f"{p}: response (% of vehicle, mean ± SD of replicate wells per dose) with the stored four-"
                          f"parameter logistic fits; the table gives each stored {what} with its 95% confidence interval "
                          f"(stored results plate/{p}/<compound>/{what.lower()}, {what.lower()}_ci_low, "
                          f"{what.lower()}_ci_high). Hill slopes and plateaus are in the Methods table.")
                _meta(pid, kind="dose_table", **cmeta)
                out.append({"id": pid, "kind": "results", "title": f"{p} dose-response and {what}", "legend": legend,
                            "files": files, "layout_role": "dose_table", **({"checks": [row]} if row else {})})
        pid = f"plate_forest_{clean_id_part(p)}"
        num = [r for r in rows if r["number"] and r["lo"] is not None and r["hi"] is not None]
        if F._want(pid) and len(num) >= 2:
            chart, row, cmeta = dose_chart(rd, pid, p, comps, "ic50")
            if chart == "curve":                      # the curves with their points, drawn in this panel
                plt, (fig, ax) = F._fig(style, 0.75)
                _dr_axes(ax, rd, p, comps, style, pal)
                ax.set_xlabel("dose")
                ax.set_ylabel("% of vehicle")
                ax.legend([c for c in comps], fontsize=F._pt(style, -1), loc="best")
                files = F._save(plt, fig, out_dir, pid)
                _meta(pid, kind="forest", **cmeta)
                out.append({"id": pid, "kind": "results", "title": f"{p} dose-response",
                            "legend": (f"{p}: response (% of vehicle, mean ± SD of replicate wells per dose) with the "
                                       "stored four-parameter logistic fits on a log dose axis; dotted line, 50%."),
                            "files": files, "layout_role": "forest", **({"checks": [row]} if row else {})})
                continue
            got = ic50_forest(rd, style, out_dir, pid, p, comps, cmeta, row)
            if got:
                out.append(got)
    return out


# ------------------------------------------------------------------ qPCR: gene panel on one log2 axis (qPCR B)
def qpcr_genes_panel(rd, style, out_dir, gfield):
    pid = "qpcr_genes"
    if not F._want(pid) or not gfield:
        return None
    series = [(t, vals, vid) for _pid, t, _y, vals, vid in F.results_series(rd)
              if vid and re.match(r"^qpcr/[^/]+/\{sample\}/fold_change$", vid)]
    if len(series) < 2:
        return None
    order = F.series_order(rd, style)[0]
    from . import figcharts as FC
    opts = FC.qpcr_genes_options()
    chart, asked, row = FC.resolve(F._edits(), pid, "qpcr_genes", opts, "fc_dots")
    pal = F.palette_of(style)
    plt = F._plt(style)
    w = F._width_in(style)
    n = len(series)
    fig, axes = plt.subplots(1, n, figsize=(w, 1.75), squeeze=False, sharey=True, layout="constrained")
    allv = []
    for k, (title, vals, vid) in enumerate(series):
        ax = axes[0][k]
        target = vid.split("/")[1]
        ss = [s for s in vals if s not in rd.excluded and vals[s] and np.isfinite(vals[s])]
        grp = F._groups(rd, ss, gfield)
        qci = F.qpcr_group_ci(rd, vid, order) or {}
        for i, g in enumerate(order):
            v = [vals[s] for s in ss if grp[s] == g]
            if not v:
                continue
            c = pal[i % len(pal)]
            offs = FS.beeswarm([math.log2(x) * 30 for x in v], 3.0, 9.0)
            ax.scatter([i + o / 30 for o in offs], v, s=9, color=c, edgecolors="white", linewidths=F.MIN_LW, zorder=3)
            allv += v
            if g in qci:
                m, lo, hi, p = qci[g]
                if chart == "fc_bars":               # the group fold change as a bar from 1 (no change)
                    ax.bar(i, m - 1.0, bottom=1.0, width=0.6, color=c, alpha=0.35, edgecolor=c, linewidth=0.8,
                           zorder=1)
                else:
                    ax.hlines(m, i - 0.22, i + 0.22, color="black", lw=0.9, zorder=4)
                if lo is not None and hi is not None:
                    ax.errorbar(i, m, yerr=[[m - lo], [hi - m]], fmt="none", ecolor="black", elinewidth=0.6, capsize=1.5,
                                zorder=4)
                    allv += [lo, hi]
                if p is not None:
                    ax.text(i, max(v + [hi or m]) * 1.25, F._fmt_p(p), ha="center", va="bottom", fontsize=F._pt(style, -1))
        ax.set_title(target, fontsize=F._pt(style, -1), style="italic", pad=2)    # gene symbols in italics
        if k:                                        # 1× (the control) marked in every small multiple
            ax.axhline(1.0, color="#999999", lw=F.MIN_LW, ls=(0, (3, 2)), zorder=1)
        F._xlabels(ax, range(len(order)), order, style, fig_w_in=w / n)
        ax.set_xlim(-0.6, len(order) - 0.4)
    F._log2_axis(axes[0][0], min(allv), max(allv) * 1.6)
    axes[0][0].set_ylabel("Fold change (log2 axis)")     # Arial has no subscript-two glyph
    files = F._save(plt, fig, out_dir, pid)
    refs = []
    for o in ((rd.recipe.get("assays") or {}).get("qpcr") or {}).get("ops") or []:
        if isinstance(o, dict) and o.get("reference_genes"):
            refs = o["reference_genes"]
    legend = ("Relative expression of " + ", ".join(t.split()[0] for t, _, _ in series) + " on one shared log2 axis "
              "(0.5×, 1×, 2× evenly spaced). Dots, individual samples' fold change (2^−ΔΔCt); "
              + ("bar, the stored group fold change drawn from 1 (no change)" if chart == "fc_bars" else
                 "line, the stored group fold change")
              + "; error bars, its stored 95% CI (from the test on ΔCt, back-transformed); P, the stored test "
              "per group" + (f". Reference genes: {', '.join(refs)}" if refs else "") + ". Stored results "
              "qpcr/<target>/group/<group>/fold_change, fc_ci_low, fc_ci_high, p.")
    _meta(pid, kind="genes", log2=True, **FC.meta("qpcr_genes", opts, chart, asked))
    return {"id": pid, "kind": "results", "title": "Gene panel", "legend": legend, "files": files,
            "layout_role": "genes", **({"checks": [row]} if row else {})}


# ------------------------------------------------------------------ western blot: the strip alone (blot A, C)
def wb_strip_panels(rd, style, out_dir, gfield):
    out = []
    ops = ((rd.recipe.get("assays") or {}).get("westernblot") or {}).get("ops") or []
    for o in [x for x in ops if isinstance(x, dict) and x.get("op") == "normalize"]:
        blot, tname = o["target_blot"], clean_id_part(str(o["target"]).lower())
        pid = f"wb_strip_{clean_id_part(blot)}_{tname}"
        if not F._want(pid):
            continue
        bt, lt = rd.table(f"wb/{blot}/{tname}/bands"), rd.table(f"wb/{blot}/lanes")
        nt = rd.table(f"wb/{blot}/{tname}/normalized")
        if bt is None or lt is None or nt is None or "top" not in bt:
            continue
        lad, lad_lane = rd.table(f"wb/{blot}/ladder"), lt[lt.role == "ladder"]
        lanes = lt[lt.lane.isin(nt.lane)]
        show = pd.concat([lad_lane, lanes]) if lad is not None and len(lad_lane) else lanes
        hbox = float((bt["bottom"] - bt["top"]).median())
        pad = max(6.0, 0.5 * hbox)
        strip_t = F._wb_strip(rd, blot, (bt["top"].min() - pad, bt["bottom"].max() + pad), show)
        if strip_t is None:
            continue
        loading = clean_id_part(str(o["loading"]).lower())
        tp = loading in F.TOTAL_PROTEIN
        lblot = o["loading_blot"]
        strip_l, lname = None, ("Total protein" if tp else str(o["loading"]))
        if tp:
            tpt, llt = rd.table(f"wb/{lblot}/total_protein"), rd.table(f"wb/{lblot}/lanes")
            if tpt is not None and len(tpt):
                ll = llt[llt.lane.isin(show.lane)] if llt is not None and "x0" in llt else None
                strip_l = F._wb_strip(rd, lblot, (tpt["y0"].min(), tpt["y1"].max()),
                                      ll if ll is not None and len(ll) == len(show) else tpt)
        else:
            lbt, llt = rd.table(f"wb/{lblot}/{loading}/bands"), rd.table(f"wb/{lblot}/lanes")
            if lbt is not None and llt is not None and "top" in lbt:
                lpad = max(6.0, 0.5 * float((lbt["bottom"] - lbt["top"]).median()))
                strip_l = F._wb_strip(rd, lblot, (lbt["top"].min() - lpad, lbt["bottom"].max() + lpad),
                                      llt[llt.lane.isin(show.lane)])
        plt = F._plt(style)
        w = F._width_in(style)
        hr = [0.36] + ([0.42 if tp else 0.26] if strip_l else [])
        fig = plt.figure(figsize=(w, sum(hr) + 0.42), layout="constrained")
        gs = fig.add_gridspec(len(hr), 1, height_ratios=hr)
        small = F._pt(style, -1)
        crop, (x0, x1, y0, y1), _ = strip_t
        ax = fig.add_subplot(gs[0])
        ax.imshow(crop, cmap="gray", vmin=0, vmax=255, extent=(x0, x1, y1, y0), aspect="auto")
        centers = [(r.x0 + r.x1) / 2 for r in show.itertuples()]
        labels = [("MW" if r.role == "ladder" else (str(r.label) if isinstance(r.label, str) and r.label else str(r.lane)))
                  for r in show.itertuples()]
        ax.set_xticks(centers)
        ax.xaxis.tick_top()
        ax.set_xticklabels(labels, fontsize=small, rotation=0 if max(len(x) for x in labels) * small * 0.56 <=
                           w * 72 * 0.7 / len(labels) else 45, ha="center")
        ax.tick_params(length=0)
        has_mw = lad is not None and len(lad) > 0
        if has_mw:
            vis = lad[(lad.row >= y0) & (lad.row <= y1)]
            has_mw = len(vis) > 0
            ax.set_yticks(list(vis.row), [f"{k:g}" for k in vis.kda], fontsize=small)
            ax.set_ylabel("kDa", fontsize=small, rotation=0, ha="right", va="center")
        else:
            ax.set_yticks([])
        ax.text(1.01, 0.5, str(o["target"]), transform=ax.transAxes, fontsize=small, va="center", ha="left")
        for sp in ax.spines.values():
            sp.set_visible(True)
            sp.set_linewidth(F.MIN_LW)
        if strip_l:
            ax2 = fig.add_subplot(gs[1])
            c2, (lx0, lx1, ly0, ly1), _ = strip_l
            ax2.imshow(c2, cmap="gray", vmin=0, vmax=255, extent=(lx0, lx1, ly1, ly0), aspect="auto")
            ax2.set_xticks([])
            ax2.set_yticks([])
            ax2.text(1.01, 0.5, lname, transform=ax2.transAxes, fontsize=small, va="center", ha="left")
            for sp in ax2.spines.values():
                sp.set_visible(True)
                sp.set_linewidth(F.MIN_LW)
        files = F._save(plt, fig, out_dir, pid, fit_height=True)
        checks = [{"key": "blot", "ok": bool(has_mw), "text": "MW marker (kDa) on the crop" if has_mw else
                   "no MW marker on the crop: add a ladder lane"}]
        legend = (f"Representative blot ({blot}): {o['target']} cropped from the analyzed image with "
                  + ("the total-protein lanes of the same membrane" if tp else f"{lname} bands") +
                  (f" ({lblot})" if lblot != blot else "") + " below"
                  + ("; molecular weights from the ladder lane (kDa)" if has_mw else "") +
                  "; display contrast only (quantification used the raw pixels). Uncropped scans: see the analysis's "
                  "stored blot images.")
        _meta(pid, kind="blot_strip", checks=checks)
        out.append({"id": pid, "kind": "method", "title": f"{o['target']} blot", "legend": legend, "files": files,
                    "checks": checks, "layout_role": "blot_strip", "total_protein": tp})
    return out


# ------------------------------------------------------------------ imaging: channel grid and objects (A, C)
MERGE = {2: ["#FF00FF", "#00FF00"], 3: ["#00FFFF", "#FF00FF", "#FFFF00"]}


def _ihc_images(rd):
    it = rd.table("ihc/images")
    if it is None or not {"image", "sample", "file"} <= set(it.columns):
        return None
    if "excluded" in it:
        it = it[it["excluded"].fillna("").astype(str) == ""]
    return it


def _read_field(rd, fname):
    """The raw image of a field: (array C×Y×X float, channel names), or None."""
    p = Path(rd.meta.get("data_dir") or "") / str(fname)
    if not p.exists():
        return None
    try:
        import tifffile
        with tifffile.TiffFile(p) as t:
            im = t.asarray()
            names = re.findall(r'Channel[^>]*Name="([^"]+)"', t.ome_metadata or "")
    except Exception:  # noqa: BLE001
        return None
    im = np.asarray(im, float)
    if im.ndim == 2:
        im = im[None]
    if im.ndim > 3:
        im = im.reshape(-1, *im.shape[-2:])
    if im.shape[0] > 6 and im.shape[-1] <= 6:
        im = np.moveaxis(im, -1, 0)
    return im, (names if len(names) == im.shape[0] else [f"channel {i + 1}" for i in range(im.shape[0])])


def _rep_fields(rd, it, value_col, gfield, style):
    """[(group, image row)] the field nearest each group's median of the reported value."""
    order = F.series_order(rd, style)[0] if gfield else ["all"]
    out = []
    for g in order:
        rows = it[it["sample"].astype(str).map(lambda s: str((rd.conditions.get(s) or {}).get(gfield, "all"))
                                                if gfield else "all") == g]
        if rows.empty:
            continue
        if value_col and value_col in rows:
            v = pd.to_numeric(rows[value_col], errors="coerce")
            med = v.median()
            rows = rows.assign(_d=(v - med).abs()).sort_values(["_d", "image"])
        out.append((g, rows.iloc[0]))
    return out[:3]


def _scale_bar(ax, im_w_px, um_per_px, img_w_in):
    if not um_per_px:
        return None
    L = F._nice_bar(im_w_px * um_per_px)
    px = L / um_per_px
    H = ax.get_ylim()[0]
    W = im_w_px
    per_pt = W / (img_w_in * 72)
    y = H - 4 * per_pt
    ax.plot([W - 3 * per_pt - px, W - 3 * per_pt], [y, y], color="white", lw=1.6, solid_capstyle="butt")
    return L


def ihc_channels_panel(rd, style, out_dir, gfield):
    pid = "ihc_channels"
    if not F._want(pid):
        return None
    it = _ihc_images(rd)
    if it is None or it.empty:
        return None
    col = next((c for c in it.columns if c.endswith("_nuc_cyto_ratio")), None) or \
        next((c for c in it.columns if c.endswith("_pct_of_cells")), None)
    reps = _rep_fields(rd, it, col, gfield, style)
    fields = [(g, r, _read_field(rd, r["file"])) for g, r in reps]
    fields = [(g, r, f) for g, r, f in fields if f is not None]
    if not fields:
        return None
    nch = fields[0][2][0].shape[0]
    names = fields[0][2][1]
    if nch > 3:
        return None
    lims = []
    for c in range(nch):                             # one display range per channel across every shown field
        allv = np.concatenate([f[0][c].ravel() for _, _, f in fields])
        lims.append(np.percentile(allv, [0.5, 99.7]))
    merge = MERGE.get(nch, ["#FFFFFF"])
    plt = F._plt(style)
    w = F._width_in(style)
    ncol = nch + 1
    cell = min((w - 0.45) / ncol, 1.05)
    fig, axes = plt.subplots(len(fields), ncol, figsize=(w, cell * len(fields) + 0.3), squeeze=False,
                             layout="constrained")
    fig.get_layout_engine().set(w_pad=0.01, h_pad=0.01, wspace=0.02, hspace=0.02)
    import matplotlib.colors as mc
    pal = F.palette_of(style)
    order = F.series_order(rd, style)[0] if gfield else ["all"]
    bars = []
    for r, (g, row, (im, _)) in enumerate(fields):
        norm = [np.clip((im[c] - lims[c][0]) / max(lims[c][1] - lims[c][0], 1e-9), 0, 1) for c in range(nch)]
        for c in range(ncol):
            ax = axes[r][c]
            if c < nch:
                ax.imshow(norm[c], cmap="gray", vmin=0, vmax=1)
            else:
                rgb = np.zeros((*norm[0].shape, 3))
                for k in range(nch):
                    rgb += norm[k][..., None] * np.array(mc.to_rgb(merge[k]))[None, None, :]
                ax.imshow(np.clip(rgb, 0, 1))
                ump = float(row.get("pixel_size_um") or 0) if "pixel_size_um" in row else 0
                b = _scale_bar(ax, im.shape[-1], ump, cell)
                if b:
                    bars.append(b)
            ax.set_xticks([])
            ax.set_yticks([])
            for sp in ax.spines.values():
                sp.set_visible(False)
            if r == 0:
                ax.set_title(names[c] if c < nch else "Merge", fontsize=F._pt(style, -1), pad=2,
                             color=(merge[c] if c < nch and merge[c] != "#FFFF00" else "black") if c < nch else "black",
                             weight="bold")
            if c == 0:                               # the group, as written (a key: in its colour)
                ax.text(-0.06, 0.5, str(g), transform=ax.transAxes, rotation=90, ha="right", va="center",
                        fontsize=F._pt(style, -1), color=pal[order.index(g) % len(pal)] if g in order and gfield
                        else "black")
    files = F._save(plt, fig, out_dir, pid, fit_height=True)
    checks = [{"key": "images", "ok": bool(bars), "text": "a scale bar on every merge" if bars else
               "no pixel size, so no scale bar: set the pixel size"}]
    legend = (f"Representative fields per {gfield or 'analysis'} (the field nearest each group's median "
              f"{col.replace('_', ' ') if col else 'value'}): "
              + "; ".join(f"{g}: {row['image']}" for g, row, _ in fields) + ". Each channel in greyscale ("
              + ", ".join(names) + "), the same display range in every row; merge "
              + " / ".join(f"{n} {['magenta', 'green'][k] if nch == 2 else ['cyan', 'magenta', 'yellow'][k]}"
                           for k, n in enumerate(names))
              + " (colour-blind safe)" + (f"; scale bars {', '.join(f'{b:g}' for b in sorted(set(bars)))} µm"
                                          if bars else "") + ". Display contrast only; quantification used the raw "
              "pixels.")
    _meta(pid, kind="channels", checks=checks)
    return {"id": pid, "kind": "method", "title": "Channels", "legend": legend, "files": files, "checks": checks,
            "layout_role": "channels"}


def ihc_objects_panel(rd, style, out_dir, gfield):
    pid = "ihc_objects"
    if not F._want(pid):
        return None
    it = _ihc_images(rd)
    if it is None or it.empty:
        return None
    reps = _rep_fields(rd, it, "nuclei_density_per_mm2" if "nuclei_density_per_mm2" in it else None, None, style)
    if not reps:
        return None
    row = reps[0][1]
    img = str(row["image"])
    ov = rd.store.get(f"ihc/{img}/fig/nuclei")
    raw = _read_field(rd, row["file"])
    if ov is None or not (rd.dir / ov.path).exists() or raw is None:
        return None
    plt = F._plt(style)
    w = F._width_in(style)
    fig, axes = plt.subplots(1, 2, figsize=(w, w / 2 * 0.86 + 0.3), squeeze=False, layout="constrained")
    im, names = raw
    k = next((i for i, n in enumerate(names) if re.search(r"dapi|hoechst|nuc", n, re.I)), 0)
    lo, hi = np.percentile(im[k], [0.5, 99.7])
    axes[0][0].imshow(np.clip((im[k] - lo) / max(hi - lo, 1e-9), 0, 1), cmap="gray", vmin=0, vmax=1)
    over = plt.imread(rd.dir / ov.path)
    axes[0][1].imshow(over)
    ump = float(row.get("pixel_size_um") or 0) if "pixel_size_um" in row else 0
    b = _scale_bar(axes[0][0], im.shape[-1], ump, w / 2)
    cnt = rd.store.get(f"ihc/{img}/nuclei/count")
    for ax, t in ((axes[0][0], names[k]), (axes[0][1], "Detected objects")):
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_title(t, fontsize=F._pt(style, -1), pad=2)
        for sp in ax.spines.values():
            sp.set_visible(False)
    if cnt is not None:
        axes[0][1].set_xlabel(f"{cnt.value:.0f} objects", fontsize=F._pt(style, -1), labelpad=2)
    files = F._save(plt, fig, out_dir, pid, fit_height=True)
    checks = [{"key": "images", "ok": bool(b), "text": "scale bar on the image" if b else
               "no pixel size, so no scale bar"}]
    legend = (f"Object counting in {img}: the {names[k]} channel (left; display contrast only) and the stored "
              f"segmentation overlay (right, stored figure {ov.id})"
              + (f"; {cnt.value:.0f} objects (stored result {cnt.id})" if cnt is not None else "")
              + (f"; scale bar {b:g} µm" if b else "") + ".")
    _meta(pid, kind="objects", checks=checks)
    return {"id": pid, "kind": "method", "title": "Detected objects", "legend": legend, "files": files,
            "checks": checks, "layout_role": "objects"}


def ihc_density_panel(rd, style, out_dir, gfield):
    pid = "ihc_nuclei_density"
    if not F._want(pid):
        return None
    t = rd.table("ihc/samples")
    if t is None or "nuclei_density_per_mm2" not in t or "sample" not in t:
        return None
    vals = dict(zip(t["sample"].astype(str), pd.to_numeric(t["nuclei_density_per_mm2"], errors="coerce")))
    vals = {s: float(v) for s, v in vals.items() if v == v}
    if len(vals) < 2:
        return None
    p = F.results_panel(rd, style, pid, "Nuclei density", "Density (nuclei/mm²)", vals,
                        "table:ihc/samples#nuclei_density_per_mm2", out_dir, gfield)
    if p:
        p["legend"] = p["legend"].replace("stored results table:ihc/samples#nuclei_density_per_mm2",
                                          "stored table ihc/samples, column nuclei_density_per_mm2")
        p["layout_role"] = "density"
    return p
