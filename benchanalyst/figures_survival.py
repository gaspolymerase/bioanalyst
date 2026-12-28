"""Final-figure panels for survival and tumour growth (drawn by figures.build from the run's stored tables):

- survival_km_<endpoint>: Kaplan-Meier step curves per group with censoring ticks, the 95% CI band (detail km_ci) and
  a numbers-at-risk table under the axis (detail km_risk);
- survival_forest_<endpoint>_<model>: forest plot of the Cox hazard ratios with their 95% CIs (log axis);
- tumour_growth: group mean +- SEM of the tumour volume per day for the animals measured that day, the last-
  observation-carried-forward mean dashed where animals left early, and each animal's curve (detail growth_animals);
- tumour_waterfall: best response per animal (lowest % change from baseline), sorted, coloured by group.

Every value drawn is a stored result (artifact tables survival/<endpoint>/curve, censored, risk; .../cox/<model>/table;
tumour/growth/summary and animals; tumour/waterfall); the legends quote stored numbers only.

Several datasets (survival_load dataset=...): a named dataset's results are survival/<dataset>/<endpoint>/... and
tumour/<dataset>/...; its panels are survival_km_<dataset>_<endpoint>, survival_forest_<dataset>_<endpoint>_<model>,
tumour_growth_<dataset> and tumour_waterfall_<dataset>, titled with the dataset's name.
"""

import math
import re

import numpy as np

from . import figures as F
from . import figstyle as FS
from .artifacts import clean_id_part, fmt_number

# the panels' details (growth_animals, km_ci, km_risk) are in figstyle.DETAILS: the editor's inspector renders them
# through figschema.js for figures that have such a panel (PANEL_META kind growth / km)


def _colors(style, groups):
    pal = F.palette_of(style)
    return {g: pal[i % len(pal)] for i, g in enumerate(groups)}


def _order(df):
    return list(dict.fromkeys(df["group"].astype(str)))


def _val(rd, aid):
    a = rd.store.get(aid)
    return None if a is None or a.value is None or (isinstance(a.value, float) and not math.isfinite(a.value)) \
        else a.value


def _endpoints(rd):
    """Endpoint keys with a stored curve: <endpoint> (an unnamed dataset) or <dataset>/<endpoint>."""
    out = []
    for aid, a in rd.store.items.items():
        m = re.match(r"^survival/([^/]+(?:/[^/]+)?)/curve$", aid)
        if m and a.kind == "table":
            out.append(m.group(1))
    return sorted(out, key=lambda e: ("/" in e, e.split("/")[0] if "/" in e else "", e.split("/")[-1] != "survival",
                                      e))


def _pid_part(ep):
    return ep.replace("/", "_")


def endpoint_of(rd, part):
    """The endpoint key (<endpoint> or <dataset>/<endpoint>) a panel ID's part names (survival_km_<part>)."""
    return next((ep for ep in _endpoints(rd) if _pid_part(ep) == part), part)


def _split(ep):
    """(dataset or None, endpoint) of an endpoint key."""
    return tuple(ep.split("/", 1)) if "/" in ep else (None, ep)


def _cox_tables(rd, ep):
    """The stored Cox models of an endpoint: [table artifact id] (survival/<ep>/cox/<model>/table)."""
    return sorted(aid for aid, a in rd.store.items.items()
                  if a.kind == "table" and re.match(rf"^survival/{re.escape(ep)}/cox/[^/]+/table$", aid))


def _survival_chart(rd, pid, ep, default):
    """(drawn chart, its check row or None) for a survival panel of endpoint ep, with the options in PANEL_META."""
    from . import figcharts as FC
    cur = rd.table(f"survival/{ep}/curve")
    opts = FC.survival_options(cur is not None and not cur.empty, bool(_cox_tables(rd, ep)))
    drawn, asked, row = FC.resolve(F._edits(), pid, "survival", opts, default)
    return drawn, row, FC.meta("survival", opts, drawn, asked)


def km_panels(rd, style, out_dir):
    panels = []
    for ep in _endpoints(rd):
        pid = f"survival_km_{_pid_part(ep)}"
        if not F._want(pid):
            continue
        cur = rd.table(f"survival/{ep}/curve")
        if cur is None or cur.empty:
            continue
        chart, row, cmeta = _survival_chart(rd, pid, ep, "km")
        if chart == "forest":                       # the endpoint's hazard ratios drawn in this panel
            p = _forest(rd, style, out_dir, pid, _cox_tables(rd, ep)[0], cmeta, row)
            if p:
                panels.append(p)
            continue
        panels.append(_km(rd, style, out_dir, pid, ep, chart == "cuminc", cmeta, row))
    return panels


def _km(rd, style, out_dir, pid, ep, invert, cmeta, row):
    """Kaplan-Meier step curves of an endpoint per group (or 1 - KM, the cumulative incidence, when invert), with
    censor ticks, the 95% CI band and the numbers at risk, from the stored tables."""
    cur = rd.table(f"survival/{ep}/curve")
    cen = rd.table(f"survival/{ep}/censored")
    risk = rd.table(f"survival/{ep}/risk")
    det = FS.details_for(F._edits(), pid)
    groups = _order(cur)
    col = _colors(style, groups)
    show_risk = det.get("km_risk", "table") == "table" and risk is not None and not risk.empty
    plt = F._plt(style)
    w = F._width_in(style)
    h = w * 0.62 + (0.13 * len(groups) + 0.22 if show_risk else 0)
    if show_risk:
        fig, (ax, axr) = plt.subplots(2, 1, figsize=(w, h), layout="constrained", sharex=True,
                                      gridspec_kw={"height_ratios": [w * 0.62, 0.13 * len(groups) + 0.22]})
    else:
        fig, ax = plt.subplots(figsize=(w, h), layout="constrained")
        axr = None
    f = (lambda v: 1.0 - np.asarray(v, float)) if invert else (lambda v: np.asarray(v, float))
    ds, ep_name = _split(ep)
    for g in groups:
        c = cur[cur["group"].astype(str) == g].sort_values("time", kind="mergesort")
        x, y = c["time"].to_numpy(float), f(c["surv"])
        ax.step(x, y, where="post", color=col[g], lw=1.0, label=str(g))
        if det.get("km_ci", "band") == "band":
            lo, hi = f(c["upper"] if invert else c["lower"]), f(c["lower"] if invert else c["upper"])
            ok = np.isfinite(lo) & np.isfinite(hi)
            if ok.sum() > 1:
                ax.fill_between(x[ok], lo[ok], hi[ok], step="post", color=col[g], alpha=0.14, lw=0)
        if cen is not None and not cen.empty:
            cc = cen[cen["group"].astype(str) == g]
            if len(cc):
                ax.plot(cc["time"], f(cc["surv"]), ls="none", marker="|", ms=4, mew=0.8, color=col[g])
        # extend the last step to the last censoring time
        if cen is not None and len(cen[cen["group"].astype(str) == g]):
            tmax = float(cen.loc[cen["group"].astype(str) == g, "time"].max())
            if tmax > x[-1]:
                ax.plot([x[-1], tmax], [y[-1], y[-1]], color=col[g], lw=1.0)
    ax.set_ylim(-0.02, 1.04)
    if invert:
        ax.set_ylabel("Cumulative incidence (1 − KM)" if ep_name == "survival" else "Fraction above threshold")
    else:
        ax.set_ylabel("Survival probability" if ep_name == "survival" else "Fraction below threshold")
    ax.legend(loc="upper left" if invert else "lower left", frameon=False, fontsize=F._pt(style, -1),
              handlelength=1.2)
    unit = "Days"
    if axr is None:
        ax.set_xlabel(unit)
    else:
        ticks = sorted(set(risk["time"].astype(float)))
        ax.set_xticks(ticks)
        axr.set_xlim(ax.get_xlim())
        axr.set_ylim(-0.5, len(groups) - 0.5)
        axr.invert_yaxis()
        for k, g in enumerate(groups):
            rr = risk[risk["group"].astype(str) == g]
            for t, n in zip(rr["time"], rr["n_risk"]):
                axr.text(float(t), k, str(int(n)), ha="center", va="center", fontsize=F._pt(style, -1),
                         color=col[g])
        axr.set_yticks(range(len(groups)), [str(g) for g in groups])
        for lab, g in zip(axr.get_yticklabels(), groups):
            lab.set_color(col[g])
        axr.tick_params(axis="y", length=0)
        axr.spines["left"].set_visible(False)
        axr.set_xlabel(unit)
        axr.set_title("Number at risk", fontsize=F._pt(style, -1), loc="left", pad=1)
    lab = (style.get("labels") or {}).get(pid, {})
    F._title(ax, lab, style)
    F.PANEL_META[pid] = {"kind": "km", "endpoint": ep, **cmeta}
    files = F._save(plt, fig, out_dir, pid)
    meds = []
    for g in groups:
        b = f"survival/{ep}/{clean_id_part(g)}"
        m, lo, hi = _val(rd, f"{b}/median"), _val(rd, f"{b}/median_ci_low"), _val(rd, f"{b}/median_ci_high")
        n, e = _val(rd, f"{b}/n"), _val(rd, f"{b}/events")
        txt = f"{g}: n = {fmt_number(n)}, {fmt_number(e)} events, median " + \
              (f"{fmt_number(m)} days" if m is not None else "not reached")
        if m is not None:
            txt += f" (95% CI {fmt_number(lo) if lo is not None else 'n/a'}–{fmt_number(hi) if hi is not None else 'not reached'})"
        meds.append(txt)
    p = _val(rd, f"survival/{ep}/logrank/p")
    test = rd.store.get(f"survival/{ep}/logrank/test")
    what = ("Kaplan–Meier estimate of survival" if ep_name == "survival" else
            f"Kaplan–Meier estimate of the fraction of tumours below {ep_name.split('_', 1)[-1]} mm³")
    if invert:
        what = ("Cumulative incidence of death (1 − the Kaplan–Meier estimate of survival)" if ep_name == "survival"
                else f"Fraction of tumours past {ep_name.split('_', 1)[-1]} mm³ (1 − the Kaplan–Meier estimate)")
    if ds:
        what += f" in {ds}"
    legend = (what + " per group" + (", with 95% confidence intervals (Greenwood, log scale)" if
                                     det.get("km_ci", "band") == "band" else "")
              + "; ticks mark censored animals" + ("; numbers at risk under the axis" if show_risk else "")
              + ". " + "; ".join(meds) + "."
              + (f" {test.value if test is not None else 'Log-rank'} p = {p:.2g}." if p is not None else "")
              + f" Values: stored results survival/{ep}/<group>/median and survival/{ep}/logrank/p"
              + (f" and the stored curve survival/{ep}/curve (drawn as 1 − survival)." if invert else "."))
    title = "Survival" if ep_name == "survival" else f"Time to {ep_name.split('_', 1)[-1]} mm³"
    if invert:
        title = "Cumulative incidence" if ep_name == "survival" else title
    if ds:
        title += f" ({ds})"
    return {"id": pid, "kind": "method", "title": title, "legend": legend, "files": files,
            **({"checks": [row]} if row else {})}


def forest_panels(rd, style, out_dir):
    panels = []
    for aid, a in sorted(rd.store.items.items()):
        m = re.match(r"^survival/([^/]+(?:/[^/]+)?)/cox/([^/]+)/table$", aid)
        if not m or a.kind != "table":
            continue
        ep, model = m.groups()
        pid = f"survival_forest_{_pid_part(ep)}_{model}"
        if not F._want(pid):
            continue
        t = rd.table(aid)
        if t is None or t.empty:
            continue
        chart, row, cmeta = _survival_chart(rd, pid, ep, "forest")
        if chart in ("km", "cuminc"):              # the endpoint's curves drawn in this panel
            panels.append(_km(rd, style, out_dir, pid, ep, chart == "cuminc", cmeta, row))
            continue
        p = _forest(rd, style, out_dir, pid, aid, cmeta, row)
        if p:
            panels.append(p)
    return panels


def _forest(rd, style, out_dir, pid, aid, cmeta, row):
    """Hazard ratios of a stored Cox model with their 95% CIs on a log axis, and the numbers beside them."""
    m = re.match(r"^survival/([^/]+(?:/[^/]+)?)/cox/([^/]+)/table$", aid)
    ep, model = m.groups()
    t = rd.table(aid)
    if t is None or t.empty:
        return None
    plt = F._plt(style)
    w = F._width_in(style)
    h = max(0.9, 0.45 + 0.24 * len(t))
    fig, (ax, axt) = plt.subplots(1, 2, figsize=(w, h), layout="constrained",
                                  gridspec_kw={"width_ratios": [1.5, 1.0]}, sharey=True)
    ys = np.arange(len(t))
    ok = t["hr"].notna() & t["lo"].notna() & t["hi"].notna()
    pal = F.base_palette(style)
    for y, (_, r) in zip(ys, t.iterrows()):
        if not (np.isfinite(r["hr"]) and np.isfinite(r["lo"]) and np.isfinite(r["hi"])):
            continue
        ax.plot([r["lo"], r["hi"]], [y, y], color="black", lw=0.8)
        ax.plot([r["hr"]], [y], marker="s", ms=4, color=pal[0], mec="black", mew=F.MIN_LW)
    ax.axvline(1.0, color="black", lw=F.MIN_LW, ls="--")
    ax.set_xscale("log")
    vals = np.r_[t.loc[ok, "lo"].to_numpy(float), t.loc[ok, "hi"].to_numpy(float), 1.0]
    if len(vals) > 1:
        lo, hi = np.nanmin(vals), np.nanmax(vals)
        ax.set_xlim(lo / 1.6, hi * 1.6)
    F._log_axis(ax, "x")
    ax.set_yticks(ys, [str(x) for x in t["label"]])
    ax.invert_yaxis()
    ax.set_xlabel("Hazard ratio (95% CI)")
    axt.set_axis_off()
    for y, (_, r) in zip(ys, t.iterrows()):
        if np.isfinite(r["hr"]):
            s = f"{r['hr']:.2f} ({r['lo']:.2f}–{r['hi']:.2f})  p = {r['p']:.2g}"
        else:
            s = "not estimable"
        axt.text(0.0, y, s, va="center", ha="left", fontsize=F._pt(style, -1))
    axt.set_xlim(0, 1)
    lab = (style.get("labels") or {}).get(pid, {})
    F._title(ax, lab, style)
    F.PANEL_META[pid] = {"kind": "forest", "endpoint": ep, "model": model, **cmeta}
    files = F._save(plt, fig, out_dir, pid)
    base = f"survival/{ep}/cox/{model}"
    zp = _val(rd, f"{base}/zph/global/p")
    n, e = _val(rd, f"{base}/n"), _val(rd, f"{base}/events")
    legend = (f"Hazard ratios from a Cox proportional-hazards model ({' '.join(ep.split('/')[::-1])}; "
              f"{model.replace('_', ' + ')}; Efron ties), "
              f"squares with Wald 95% confidence intervals on a log axis; dashed line: HR = 1. n = {fmt_number(n)} "
              f"animals, {fmt_number(e)} events."
              + (f" Proportional-hazards test (Schoenfeld residuals), global p = {zp:.2g}." if zp is not None else "")
              + f" Values: stored results {base}/<term>/hr.")
    return {"id": pid, "kind": "method", "title": "Hazard ratios" + (f" ({_split(ep)[0]})" if "/" in ep else ""),
            "legend": legend, "files": files,
            **({"checks": [row]} if row else {})}


def _tid(ds, rest):
    """A tumour table's ID: tumour/<rest>, or tumour/<dataset>/<rest> for a named dataset."""
    return f"tumour/{ds}/{rest}" if ds else f"tumour/{rest}"


def tumour_datasets(rd):
    """None (the unnamed dataset) and/or the named datasets with stored tumour growth or waterfall tables."""
    out = [None] if (rd.store.get("tumour/growth/summary") or rd.store.get("tumour/waterfall")) else []
    return out + sorted({m.group(1) for aid in rd.store.items
                         for m in [re.match(r"^tumour/([^/]+)/(?:growth/summary|waterfall)$", aid)] if m})


def _growth_chart(rd, pid, default, ds=None):
    """(drawn chart, check row, chart meta) of a tumour panel: mean ± SEM, each animal, or the waterfall."""
    from . import figcharts as FC
    s, A, W = (rd.table(_tid(ds, "growth/summary")), rd.table(_tid(ds, "growth/animals")),
               rd.table(_tid(ds, "waterfall")))
    opts = FC.growth_options(s is not None and not s.empty, A is not None and not A.empty, W is not None and not W.empty)
    drawn, asked, row = FC.resolve(F._edits(), pid, "growth", opts, default)
    return drawn, row, FC.meta("growth", opts, drawn, asked)


def growth_panel(rd, style, out_dir, ds=None):
    pid = "tumour_growth" + (f"_{ds}" if ds else "")
    if not F._want(pid):
        return None
    s = rd.table(_tid(ds, "growth/summary"))
    if s is None or s.empty:
        return None
    det = FS.details_for(F._edits(), pid)
    chart, row, cmeta = _growth_chart(rd, pid, "spaghetti" if det.get("growth_animals") == "animals" else "growth_mean",
                                      ds)
    if chart == "waterfall":
        return _waterfall(rd, style, out_dir, pid, cmeta, row, ds)
    return _growth(rd, style, out_dir, pid, chart, cmeta, row, ds)


def _growth(rd, style, out_dir, pid, chart, cmeta, row, ds=None):
    """Tumour volume per group: the mean ± SEM per day (with each animal behind it when the detail asks), or each
    animal's curve (the spaghetti plot)."""
    s = rd.table(_tid(ds, "growth/summary"))
    A = rd.table(_tid(ds, "growth/animals"))
    det = FS.details_for(F._edits(), pid)
    show = "animals" if chart == "spaghetti" else ("both" if det.get("growth_animals") == "both" else "mean")
    groups = _order(s)
    col = _colors(style, groups)
    plt, (fig, ax) = F._fig(style, 0.72)
    dashed = []
    for g in groups:
        av = s[(s["group"].astype(str) == g) & (s["view"] == "available")].sort_values("day")
        lo = s[(s["group"].astype(str) == g) & (s["view"] == "locf")].sort_values("day")
        if show in ("animals", "both") and A is not None:
            for _, sub in A[A["group"].astype(str) == g].groupby("animal"):
                ax.plot(sub["day"], sub["volume"], color=col[g], lw=0.5, alpha=0.35 if show == "both" else 0.8)
        if show in ("mean", "both"):
            ax.errorbar(av["day"], av["volume_mean"], yerr=av["volume_sem"].fillna(0), color=col[g], lw=1.0,
                        marker="o", ms=2.8, capsize=1.5, label=str(g))
            differs = (np.abs(lo["volume_mean"].to_numpy() - av["volume_mean"].to_numpy()) >
                       1e-9 * np.maximum(1, np.abs(av["volume_mean"].to_numpy()))).any() if len(lo) == len(av) else False
            if differs:
                ax.plot(lo["day"], lo["volume_mean"], color=col[g], lw=0.8, ls="--")
                dashed.append(g)
        elif show == "animals":
            ax.plot([], [], color=col[g], lw=1.0, label=str(g))
    ax.set_xlabel("Days")
    ax.set_ylabel("Tumour volume (mm³)")
    ax.set_ylim(bottom=0)
    ax.legend(loc="upper left", frameon=False, fontsize=F._pt(style, -1), handlelength=1.4)
    lab = (style.get("labels") or {}).get(pid, {})
    F._title(ax, lab, style)
    F.PANEL_META[pid] = {"kind": "growth", "show": show, **cmeta}
    files = F._save(plt, fig, out_dir, pid)
    ns = []
    for g in groups:
        av = s[(s["group"].astype(str) == g) & (s["view"] == "available")]
        if len(av):
            ns.append(f"{g}: {int(av['n_total'].max())} animals, {int(av.iloc[-1]['n'])} measured on day "
                      f"{av.iloc[-1]['day']:g}")
    legend = ("Tumour volume per group: " + ("mean ± SEM of the animals measured each day" if show != "animals"
                                              else "each animal's curve")
              + (" (thin lines: each animal)" if show == "both" else "")
              + (f"; dashed: the mean with each removed animal's last volume carried forward ({', '.join(dashed)}), "
                 "since the solid line after removals is the mean of the remaining, smaller tumours" if dashed else "")
              + ". " + "; ".join(ns) + ". Values: stored table "
              + _tid(ds, "growth/" + ("animals" if show == "animals" else "summary")) + ".")
    return {"id": pid, "kind": "method", "title": "Tumour growth" + (f" ({ds})" if ds else ""), "legend": legend,
            "files": files,
            **({"checks": [row]} if row else {})}


def waterfall_panel(rd, style, out_dir, ds=None):
    pid = "tumour_waterfall" + (f"_{ds}" if ds else "")
    if not F._want(pid):
        return None
    W = rd.table(_tid(ds, "waterfall"))
    if W is None or W.empty:
        return None
    chart, row, cmeta = _growth_chart(rd, pid, "waterfall", ds)
    if chart in ("growth_mean", "spaghetti"):
        return _growth(rd, style, out_dir, pid, chart, cmeta, row, ds)
    return _waterfall(rd, style, out_dir, pid, cmeta, row, ds)


def _waterfall(rd, style, out_dir, pid, cmeta, row, ds=None):
    """Each animal's best response (lowest % change from baseline), sorted, coloured by group."""
    W = rd.table(_tid(ds, "waterfall"))
    s = rd.table(_tid(ds, "growth/summary"))
    groups = _order(s) if s is not None and not s.empty else _order(W)
    groups += [g for g in _order(W) if g not in groups]
    col = _colors(style, groups)
    W = W.sort_values("best_pct", ascending=False).reset_index(drop=True)
    plt, (fig, ax) = F._fig(style, 0.6)
    ax.bar(range(len(W)), W["best_pct"], color=[col[str(g)] for g in W["group"]], width=0.8, lw=0)
    ax.axhline(0, color="black", lw=F.MIN_LW)
    ax.set_xticks([])
    ax.set_xlabel("Animals (sorted by response)")
    ax.set_ylabel("Best change from baseline (%)")
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=col[g], label=str(g)) for g in groups if (W["group"].astype(str) == g).any()],
              frameon=False, fontsize=F._pt(style, -1), loc="upper right")
    lab = (style.get("labels") or {}).get(pid, {})
    F._title(ax, lab, style)
    F.PANEL_META[pid] = {"kind": "waterfall", **cmeta}
    files = F._save(plt, fig, out_dir, pid)
    reg = {g: int(((W["group"].astype(str) == g) & (W["best_pct"] < 0)).sum()) for g in groups}
    legend = ("Waterfall plot: each bar is one animal's best response, the lowest tumour volume after its first "
              "measurement as % change from that baseline, sorted and coloured by group. Animals with a regression "
              "(below 0): " + ", ".join(f"{g} {k} of {int((W['group'].astype(str) == g).sum())}" for g, k in reg.items())
              + f". Values: stored results {_tid(ds, 'animal')}/<animal>/best_response_pct.")
    return {"id": pid, "kind": "method", "title": "Best response" + (f" ({ds})" if ds else ""), "legend": legend,
            "files": files,
            **({"checks": [row]} if row else {})}


def panels(rd, style, out_dir):
    out = []
    out += km_panels(rd, style, out_dir)
    out += forest_panels(rd, style, out_dir)
    for ds in tumour_datasets(rd):
        for maker in (growth_panel, waterfall_panel):
            p = maker(rd, style, out_dir, ds)
            if p:
                out.append(p)
    return out
