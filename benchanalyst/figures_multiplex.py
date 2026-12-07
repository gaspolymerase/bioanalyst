"""Figure panels of a multiplex immunoassay run (figures.build calls panels()); drawn only from what the run stored.

- standard curves, one small plot per analyte and plate: each standard's mean background-subtracted MFI (filled when it
  bounds the quantifiable range, open when it fails the recovery/CV rule, a cross when left out as a hook), the stored
  4PL/5PL curve (mplex/<plate>/<analyte>/curve) and the quantifiable range shaded;
- a concentration heatmap, samples x analytes: log10 concentration scaled per analyte; <LLOQ and >ULOQ cells marked
  with < and > (never coloured as numbers), analytes not quantified or excluded hatched;
- per-analyte group plots come from figures.results_panel through tools_multiplex.figure_series (in-range values,
  with the stored test).
"""

import math

import numpy as np
import pandas as pd

from .artifacts import clean_id_part


def _analytes(rd):
    t = rd.table("mplex/analytes")
    return t if t is not None and len(t) else None


def panels(rd, style, out_dir):
    if rd.store.get("mplex/analytes") is None:
        return []
    out = []
    an = _analytes(rd)
    if an is None:
        return out
    for plate in dict.fromkeys(an["plate"]):
        p = curve_panel(rd, style, out_dir, plate, an[an["plate"] == plate])
        if p:
            out.append(p)
    p = heatmap_panel(rd, style, out_dir, an)
    if p:
        out.append(p)
    return out


def curve_panel(rd, style, out_dir, plate, an):
    from . import figures as F
    pid = f"mplex_curves_{clean_id_part(plate)}"
    if not F._want(pid):
        return None
    rows = [r for _, r in an.iterrows()]
    k = len(rows)
    if not k:
        return None
    plt = F._plt(style)
    w = F._width_in(style)
    cols = min(k, 3 if float(style["width_mm"]) < 120 else 4)
    nr = math.ceil(k / cols)
    fig, axes = plt.subplots(nr, cols, figsize=(w, w / cols * 0.92 * nr + 0.25), layout="constrained", squeeze=False)
    col = F.base_palette(style)[0]
    fs = F._pt(style, -1)
    units = ""
    notq, models = [], {}
    for i, (ax, r) in enumerate(zip(axes.flat, rows)):
        a = str(r["analyte"])
        P = f"mplex/{clean_id_part(plate)}/{_aid(a)}"
        std = rd.table(f"{P}/standards")
        cur = rd.table(f"{P}/curve")
        units = units or (str(r["units"]) if pd.notna(r.get("units")) else "")
        lo, hi = rd.store.get(f"{P}/lloq"), rd.store.get(f"{P}/uloq")
        if lo is not None and hi is not None and np.isfinite(lo.value) and np.isfinite(hi.value):
            ax.axvspan(lo.value, hi.value, color="#d9d9d9", alpha=0.6, lw=0, zorder=0)
        if std is not None and len(std):
            pos = std[std["mean_net_mfi"] > 0]
            inr = pos["in_range"].astype(str).str.lower() == "true"
            hook = pos["hook"].astype(str).str.lower() == "true"
            ax.scatter(pos["conc"][inr & ~hook], pos["mean_net_mfi"][inr & ~hook], s=9, color=col, zorder=3,
                       linewidths=0.5, edgecolors=col)
            ax.scatter(pos["conc"][~inr & ~hook], pos["mean_net_mfi"][~inr & ~hook], s=9, facecolors="white",
                       edgecolors=col, linewidths=0.7, zorder=3)
            if hook.any():
                ax.scatter(pos["conc"][hook], pos["mean_net_mfi"][hook], s=11, marker="x", color="#D55E00",
                           linewidths=0.8, zorder=3)
        if cur is not None and len(cur):
            m = cur["net_mfi"] > 0
            ax.plot(cur["conc"][m], cur["net_mfi"][m], color="black", lw=0.7, zorder=2)
        ax.set_xscale("log")
        if std is not None and (std["mean_net_mfi"] > 0).any():
            ax.set_yscale("log")
        st = str(r["status"])
        mdl = str(r["model"]) if pd.notna(r.get("model")) and r.get("model") else ""
        if mdl:
            models[a] = mdl.upper()
        tag = "" if st == "quantified" else (" (excluded)" if st == "excluded" else " (not quantified)")
        if st != "quantified":
            notq.append(f"{a}: {str(r['reason']) if pd.notna(r.get('reason')) else st}")
        ax.set_title(f"{a}{tag}", fontsize=fs, pad=2)
        ax.tick_params(labelsize=fs, length=2, pad=1)
        ax.minorticks_off()
        if i % cols == 0:
            ax.set_ylabel("MFI − blank", fontsize=fs, labelpad=1)
        if i // cols == nr - 1 or i + cols >= k:
            ax.set_xlabel(f"conc. ({F.unit_text(units, conc=True)})" if units else "concentration", fontsize=fs,
                          labelpad=1)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
    for ax in list(axes.flat)[k:]:
        ax.set_visible(False)
    files = F._save(plt, fig, out_dir, pid)
    legend = (f"Standard curves of {k} analytes on {plate}: mean background-subtracted MFI of each standard (filled: "
              "within 70-130% recovery and replicate CV <= 20%, bounding the quantifiable range; open: outside it; "
              "crosses: left out of the fit as a hook effect), the fitted curve (line; "
              + (", ".join(f"{a} {m}" for a, m in models.items()) if models else "no fit")
              + "; the 5PL only where an F test favoured it over the 4PL) and the quantifiable range (shaded). "
              "Samples outside the range are reported as below or above the limit, not extrapolated."
              + (" Not quantified: " + "; ".join(notq) + "." if notq else ""))
    return {"id": pid, "kind": "method", "title": f"{plate} standard curves", "legend": legend, "files": files}


def heatmap_panel(rd, style, out_dir, an):
    from . import figures as F
    pid = "mplex_heatmap"
    if not F._want(pid):
        return None
    t = rd.table("mplex/samples_long")
    if t is None or not len(t):
        return None
    t = t[t["kind"] == "sample"].copy()
    t = t[~t["sample"].astype(str).isin(set(rd.excluded))]
    if t.empty:
        return None
    analytes = list(dict.fromkeys(t["analyte"]))
    status_of = {(str(r["plate"]), str(r["analyte"])): str(r["status"]) for _, r in an.iterrows()}
    samples = list(dict.fromkeys(t["sample"].astype(str)))
    grp_field = F.group_field(rd, style)
    groups = {s: str((rd.conditions.get(s) or {}).get(grp_field, "")) for s in samples} if grp_field else {}
    if groups:
        order = F.group_sort(set(groups.values()))
        samples.sort(key=lambda s: (order.index(groups[s]) if groups[s] in order else len(order), s))
    M = np.full((len(samples), len(analytes)), np.nan)
    marks = {}
    for _, r in t.iterrows():
        i, j = samples.index(str(r["sample"])), analytes.index(str(r["analyte"]))
        st = str(r["status"])
        if st == "ok" and pd.notna(r["conc"]) and float(r["conc"]) > 0:
            M[i, j] = math.log10(float(r["conc"]))
        elif st in ("<LLOQ", ">ULOQ"):
            marks[(i, j)] = "<" if st == "<LLOQ" else ">"
        else:
            marks[(i, j)] = "nq"
    Z = np.full_like(M, np.nan)
    for j in range(len(analytes)):
        col = M[:, j]
        if np.isfinite(col).sum() >= 1:
            lo, hi = np.nanmin(col), np.nanmax(col)
            Z[:, j] = (col - lo) / (hi - lo) if hi > lo else 0.5
    plt = F._plt(style)
    w = F._width_in(style)
    h = min(max(0.12 * len(samples) + 0.9, 1.6), 7.5)
    fig, ax = plt.subplots(figsize=(w, h), layout="constrained")
    cmap = F.FS.PALETTES[style["continuous"]]["cmap"] if style.get("continuous") else "viridis"
    F.PANEL_META[pid] = {**F.PANEL_META.get(pid, {}), "map": "sequential"}      # the Colours section's sequential map
    im = ax.imshow(np.ma.masked_invalid(Z), aspect="auto", cmap=cmap, vmin=0, vmax=1, interpolation="nearest")
    fs = F._pt(style, -1)
    for (i, j), m in marks.items():
        if m == "nq":
            ax.add_patch(plt.Rectangle((j - 0.5, i - 0.5), 1, 1, fill=False, hatch="////", lw=0, color="#9a9a9a"))
        else:
            ax.add_patch(plt.Rectangle((j - 0.5, i - 0.5), 1, 1, color="#eeeeee" if m == "<" else "#555555", lw=0))
            ax.text(j, i, m, ha="center", va="center", fontsize=fs, color="#333333" if m == "<" else "white")
    ax.set_xticks(range(len(analytes)), analytes, rotation=45, ha="right", fontsize=fs)
    step = max(1, math.ceil(len(samples) / 40))
    ax.set_yticks(range(0, len(samples), step), [samples[i] for i in range(0, len(samples), step)], fontsize=fs)
    if groups:
        bounds = [i for i in range(1, len(samples)) if groups[samples[i]] != groups[samples[i - 1]]]
        for b in bounds:
            ax.axhline(b - 0.5, color="white", lw=1.2)
    ax.tick_params(length=0)
    cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    cb.set_ticks([0, 1], labels=["lowest", "highest"])
    cb.ax.tick_params(labelsize=fs)
    cb.set_label("log10 conc., per analyte", fontsize=fs)
    files = F._save(plt, fig, out_dir, pid)
    n_lo = sum(1 for m in marks.values() if m == "<")
    n_hi = sum(1 for m in marks.values() if m == ">")
    nq = sorted({a for (p, a), st in status_of.items() if st != "quantified"})
    legend = (f"Concentrations of {len(analytes)} analytes in {len(samples)} samples (rows"
              + (f", grouped by {grp_field}" if groups else "") + "): log10 concentration scaled from the lowest to the "
              "highest in-range value of each analyte (colours compare samples within an analyte, not analytes). "
              f"< marks a sample below the LLOQ ({n_lo}), > above the ULOQ ({n_hi}); these are not numbers and are not "
              "coloured." + (f" Hatched: not quantified or excluded ({', '.join(nq)})." if nq else ""))
    return {"id": pid, "kind": "results", "title": "Multiplex concentration heatmap", "legend": legend, "files": files}


def results_series(rd):
    """[(panel id, title, ylabel, {sample: value}, value id)] per analyte with in-range values (figures.results_series
    draws them by group with the stored test). Samples out of range have no number and are not drawn."""
    out = []
    t = rd.table("mplex/samples_long")
    if t is None or "conc" not in t:
        return out
    t = t[(t["kind"] == "sample")]
    plates_of = t.groupby(["sample", "analyte"])["plate"].nunique()
    for a in dict.fromkeys(t["analyte"]):
        sub = t[(t["analyte"] == a) & (t["status"] == "ok")]
        sub = sub[[plates_of.get((s, a), 1) == 1 for s in sub["sample"]]]
        if sub.empty:
            continue
        unit = str(sub["units"].iloc[0]) if "units" in sub and pd.notna(sub["units"].iloc[0]) else ""
        out.append((f"mplex_{_aid(a)}", f"{a} concentration", f"{a} ({unit})" if unit else f"{a}",
                    dict(zip(sub["sample"].astype(str), sub["conc"].astype(float))),
                    f"mplex/{_aid(a)}/{{sample}}/conc"))
    return out


def _aid(a):
    from .assays.multiplex import analyte_id
    return analyte_id(a)
