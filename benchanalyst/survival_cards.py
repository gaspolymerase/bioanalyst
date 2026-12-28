"""Finding cards (Results stage) for survival and tumour growth, built from the stored results like finding_cards.py's
own: one card per survival endpoint (medians, log-rank, hazard ratios) and one per TGI day. Every number is a citation
of a stored artifact; a median that was not reached is said in words, never as a number."""

import math
import re

from .artifacts import clean_id_part

ALPHA = 0.05


def _ok(a):
    return a is not None and a.kind == "number" and a.value is not None and math.isfinite(a.value)


def _groups(store, ep):
    out = []
    for aid, a in store.items.items():
        m = re.match(rf"^survival/{re.escape(ep)}/([^/]+)/median$", aid)
        if m:
            g = (a.label or "").split(" in ", 1)[-1] or m.group(1)
            out.append((m.group(1), g))
    return out


def _survival_cards(ctx):
    from .finding_cards import _cap, _checks_common
    store = ctx.store
    # endpoint keys: <endpoint> (an unnamed dataset) or <dataset>/<endpoint> (survival_load dataset=...)
    one = r"[^/]+(?:/[^/]+)?"
    eps = sorted({m.group(1) for aid in store.items for m in [re.match(rf"^survival/({one})/logrank/p$", aid)] if m}
                 | {m.group(1) for aid in store.items for m in [re.match(rf"^survival/({one})/[^/]+/median$", aid)] if m},
                 key=lambda e: ("/" in e, e.split("/")[0] if "/" in e else "", e.split("/")[-1] != "survival", e))
    out = []
    for ep in eps:
        groups = _groups(store, ep)
        if not groups:
            continue
        ds, ep_name = ep.split("/", 1) if "/" in ep else (None, ep)
        sent = ctx.line().t(("Median survival" if ep_name == "survival" else
                             f"Median time to {ep_name.split('_', 1)[-1]} mm³") + (f" ({ds})" if ds else "") + ": ")
        for i, (gid, g) in enumerate(groups):
            if i:
                sent.t(", ")
            sent.name(g).t(" ")
            a = store.get(f"survival/{ep}/{gid}/median")
            if _ok(a):
                sent.c(a.id)
            else:
                sent.t("not reached")
        sent.t(".")
        p = store.get(f"survival/{ep}/logrank/p")
        sig = None
        if _ok(p):
            sig = p.value < ALPHA
            sent.t(" The curves differ (log-rank " if sig else " The curves do not differ significantly (log-rank ")
            sent.c(p.id, "p").t(").")
        stats = ctx.line()
        if _ok(store.get(f"survival/{ep}/logrank/chisq")):
            stats.c(f"survival/{ep}/logrank/test").t(" χ² ").c(f"survival/{ep}/logrank/chisq", "bare", "")
            stats.t(", ").c(f"survival/{ep}/logrank/df", "int").t(" df")
        details, checks = [], []
        cox = sorted({m.group(1) for aid in store.items for m in [re.match(rf"^survival/{re.escape(ep)}/cox/([^/]+)/n$",
                                                                            aid)] if m})
        for model in cox:
            base = f"survival/{ep}/cox/{model}"
            for aid, a in sorted(store.items.items()):
                m = re.match(rf"^{re.escape(base)}/([^/]+)/hr$", aid)
                if not m or m.group(1) in ("zph",):
                    continue
                ln = ctx.line()
                label = re.sub(r"^hazard ratio \((.*)\)$", r"\1", a.label or m.group(1))
                if _ok(a):
                    ln.t("HR ").c(aid, "bare", "").t(" (95% CI ").c(f"{base}/{m.group(1)}/hr_ci_low", "bare", "")
                    ln.t("–").c(f"{base}/{m.group(1)}/hr_ci_high", "bare", "").t(", ")
                    ln.c(f"{base}/{m.group(1)}/p", "p").t(")")
                else:
                    st = store.get(f"{base}/{m.group(1)}/status")
                    ln.c(st.id) if st is not None else ln.t("not estimable")
                details.append({"label": label, "parts": ln.parts})
            zp = store.get(f"{base}/zph/global/p")
            if _ok(zp):
                checks.append(ctx.line().t("Proportional hazards (Schoenfeld residuals): global ").c(zp.id, "p")
                              .t(" (a small p means the hazard ratio changes over follow-up).").parts)
        for gid, g in groups:
            ln = ctx.line()
            n, e = store.get(f"survival/{ep}/{gid}/n"), store.get(f"survival/{ep}/{gid}/events")
            if _ok(n):
                ln.c(n.id, "int", "").t(" animals, ")
            if _ok(e):
                ln.c(e.id, "int", "").t(" events; median ")
            lo, hi = store.get(f"survival/{ep}/{gid}/median_ci_low"), store.get(f"survival/{ep}/{gid}/median_ci_high")
            med = store.get(f"survival/{ep}/{gid}/median")
            if _ok(med):
                ln.c(med.id).t(" (95% CI ")
                ln.c(lo.id, "bare", "") if _ok(lo) else ln.t("n/a")
                ln.t("–")
                ln.c(hi.id, "bare", "") if _ok(hi) else ln.t("not reached")
                ln.t(")")
            else:
                ln.t("not reached")
            details.append({"label": g, "parts": ln.parts, "sample": False})
        checks.append([{"t": "Kaplan–Meier with Greenwood log-scale CIs; animals without an event are censored at their "
                             "last observation; animals are the replicates."}])
        _checks_common(ctx, checks, [g for _, g in groups], words=("survival", "tumour"))
        if not stats:
            stats.t("Kaplan–Meier estimate; no test (one group).")
        out.append({
            "id": f"survival/{ep}", "kind": "comparison" if _ok(p) else "descriptive", "significant": sig,
            "p": p.value if _ok(p) else None, "assay": "survival", "primary": ep_name == "survival",
            "value_id": f"survival/{ep}/{{group}}/median", "groups": [g for _, g in groups],
            "sentence": _cap(sent.parts), "raw": sent.raw, "stats": stats.parts, "checks": checks, "details": details,
            "figure": ctx.figure(f"survival_km_{clean_id_part(ep)}"), "samples": [g for _, g in groups],
            "keywords": ["survival", "median", "hazard", "log-rank", "lived", "longer", "prolong", ep_name,
                         *([ds] if ds else []),
                         *[g for _, g in groups]], "covers": [],
        })
    return out


def _tgi_cards(ctx):
    from .finding_cards import _cap, _checks_common
    store = ctx.store
    days = sorted({m.group(1) for aid in store.items for m in [re.match(r"^tumour/tgi/(day[^/]+)/[^/]+/tgi$", aid)] if m})
    out = []
    for d in days:
        gids = sorted({m.group(1) for aid in store.items for m in [re.match(rf"^tumour/tgi/{d}/([^/]+)/tgi$", aid)] if m})
        if not gids:
            continue
        a0 = store.get(f"tumour/tgi/{d}/{gids[0]}/tgi")
        m = re.search(r"\) (.+) vs (.+)$", a0.label or "")
        control = m.group(2) if m else "control"
        day = d[3:].replace("p", ".")
        sent = ctx.line()
        best_p = None
        for i, gid in enumerate(gids):
            a = store.get(f"tumour/tgi/{d}/{gid}/tgi")
            mm = re.search(r"\) (.+) vs ", a.label or "")
            g = mm.group(1) if mm else gid
            if i:
                sent.t("; ")
            sent.name(g).t(" inhibited tumour growth by " if i == 0 else " by ").c(a.id)
            lo, hi = store.get(f"tumour/tgi/{d}/{gid}/tgi_ci_low"), store.get(f"tumour/tgi/{d}/{gid}/tgi_ci_high")
            if _ok(lo) and _ok(hi):
                sent.t(" (95% CI ").c(lo.id, "bare", "").t(" to ").c(hi.id).t(")")
            p = store.get(f"tumour/tgi/{d}/{gid}/p_holm") or store.get(f"tumour/tgi/{d}/{gid}/p")
            if _ok(p):
                best_p = p.value if best_p is None else min(best_p, p.value)
        sent.t(f" on day {day}, against ").name(control).t(".")
        view = store.get(f"tumour/tgi/{d}/view")
        ratio = (a0.provenance or {}).get("method") == "ratio"
        stats = ctx.line().t("TGI = 1 − T/C (mean volumes); view: " if ratio else
                             "TGI = 1 − ΔT/ΔC (volumes from baseline); view: ")
        stats.c(view.id) if view is not None else stats.t("available animals")
        details = []
        for gid in gids:
            ln = ctx.line()
            for k, lab in (("tgi_available", "available animals"), ("tgi_locf", "last observation carried forward")):
                if _ok(store.get(f"tumour/tgi/{d}/{gid}/{k}")):
                    ln.t(f"{lab} ").c(f"tumour/tgi/{d}/{gid}/{k}").t("; ")
            p = store.get(f"tumour/tgi/{d}/{gid}/p_holm") or store.get(f"tumour/tgi/{d}/{gid}/p")
            if _ok(p):
                ln.t("Welch t on log volume ").c(p.id, "p")
            details.append({"label": gid, "parts": ln.parts})
        checks = [[{"t": "Animals are the replicates; the CI is a bootstrap over animals within groups."}]]
        _checks_common(ctx, checks, gids, words=("tumour",))
        out.append({
            "id": f"tumour/tgi/{d}", "kind": "comparison" if best_p is not None else "descriptive",
            "significant": (best_p < ALPHA) if best_p is not None else None, "p": best_p, "assay": "survival",
            "primary": False, "value_id": f"tumour/tgi/{d}/{{group}}/tgi", "groups": gids,
            "sentence": _cap(sent.parts), "raw": sent.raw, "stats": stats.parts, "checks": checks, "details": details,
            "figure": ctx.figure("tumour_growth"), "samples": gids,
            "keywords": ["tgi", "tumour", "tumor", "growth", "inhibition", "slow", "volume", *gids], "covers": [],
        })
    return out


def cards(ctx):
    return _survival_cards(ctx) + _tgi_cards(ctx)
