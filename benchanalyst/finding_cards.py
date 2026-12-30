"""Finding cards for the Results stage (redesign option 7A): one conclusion per card, built from the run's stored
results with no model involved.

    build(run_dir, panels=None) -> {ready, question, findings, notes, excluded}

A finding is one sentence with its number(s), the figure panel that shows it, a statistics line read from the stored
test (test, n per group, effect with its CI, p, adjusted p, effect size where stored) and what was checked
(normality where stored, the design's assumption, exclusions, the data-quality notes it touches).

Every number in a sentence or statistics line is a citation of a stored artifact: a part {"cite": id, "t": display}.
Text parts carry no numbers of their own (sample and group names are separate {"t", "name": True} parts). `raw` is
the same sentence with [[id]] citations, the form `report.check` validates and a model may reword (`reword`).

Where a statistic was not stored (no CI, no test), it is left out, never computed here.

Order: the answer to the run's focus question (when the run has one and a finding matches it), then the other
significant comparisons, then descriptive results (and comparisons too small to test), then the non-significant
comparisons; the data-quality notes come separately.
"""

import json
import math
import re
from pathlib import Path

from .artifacts import ArtifactStore, clean_id_part, fmt_number

ALPHA = 0.05
PCT_UNITS = ("%", "pct", "percent")
# group names that read as the reference of a comparison (the other group is the sentence's subject)
CONTROL = re.compile(r"^\s*(wt|wild[ _-]?type|control|ctrl|ctl|vehicle|veh|untreated|mock|sham|placebo|naive|baseline|"
                     r"dmso|saline|pbs|scrambled?|isotype|unstimulated|day[ _-]?0|non[ _-]?targeting|.*\bcontrols?\b)\s*$",
                     re.I)
# where another part of the app may record what the scientist wants to learn (the start sheet); job.json's
# "question" is the agent's open ask_user question, so it is not one of them
FOCUS_FILES = ("focus.json", "start.json", "intent.json", "job.json", "meta.json", "plan.json")
FOCUS_KEYS = ("focus_question", "focus", "goal", "aim", "research_question", "what_to_learn", "learn")
FOCUS_SHEET = re.compile(r"^\s*(?:#+\s*)?(?:\*\*)?(?:focus question|question|focus|aim|goal|what (?:i|we) want to "
                         r"(?:learn|know))(?:\*\*)?\s*:\s*(.+?)\s*$", re.I | re.M)
STOP = set("a an the and or of in on at to for with by from is are was were be been do does did than then vs versus "
           "between differ different difference differs whether what which how much many any there this that these "
           "those it its my our we i you their per each all".split())


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError, ValueError):
        return default


def _ok(a):
    return a is not None and a.kind == "number" and a.value is not None and math.isfinite(a.value)


def _unit_text(u):
    from .figures import unit_text
    u = str(u or "").strip()
    if u in ("x control", "x_control"):
        return "× control"
    if u in ("fold", "samples", "events", "wells"):
        return ""
    return unit_text(u, conc=True)


def show(a, how="num", unit=None):
    """How a cited stored value is displayed. how: num (with its unit), bare (no unit), p, signed, int."""
    if a is None:
        return "n/a"
    if a.kind == "text":
        return str(a.value)
    v = a.value
    if v is None or not math.isfinite(v):
        return "n/a"
    u = a.unit if unit is None else unit
    if how == "p":
        return "p < 0.001" if v < 0.001 else f"p = {v:.2g}"
    if how == "int":
        return str(int(round(v)))
    if how == "signed":
        s = fmt_number(abs(v), "%" if u in PCT_UNITS else "").rstrip("%")
        return ("+" if v > 0 else "−" if v < 0 else "") + s
    if u in PCT_UNITS:
        return f"{v:.1f}%".replace("-", "−")
    s = fmt_number(v, "").replace("-", "−")             # a minus sign, as in the signed differences
    ut = _unit_text(u) if how == "num" else ""
    return s + (f" {ut}" if ut else "")


def raw_of(parts):
    """A sentence's parts as text with [[artifact_id]] citations (what report.check reads)."""
    return "".join(f"[[{p['cite']}]]" if "cite" in p else p["t"] for p in parts)


class Line:
    """A sentence (or a statistics line) as parts: text, names and citations."""

    def __init__(self, store):
        self.store = store
        self.parts = []

    def t(self, s):
        if s:
            if self.parts and set(self.parts[-1]) == {"t"}:
                self.parts[-1]["t"] += s
            else:
                self.parts.append({"t": s})
        return self

    def name(self, s):
        self.parts.append({"t": str(s), "name": True})
        return self

    def quote(self, s):
        """Words the agent or the scientist wrote (an exclusion reason), shown as written."""
        self.parts.append({"t": str(s), "quote": True})
        return self

    def c(self, aid, how="num", unit=None, title=None):
        a = self.store.get(aid)
        p = {"cite": aid, "t": show(a, how, unit)}
        if title:
            p["title"] = title
        self.parts.append(p)
        return self

    def names(self, items, conj="and"):
        items = list(items)
        for i, s in enumerate(items):
            if i:
                self.t(", " if i < len(items) - 1 else f" {conj} ")
            self.name(s)
        return self

    @property
    def raw(self):
        return raw_of(self.parts)

    @property
    def text(self):
        return "".join(p["t"] for p in self.parts)

    def __bool__(self):
        return bool(self.parts)


def _cap(parts):
    """Capitalize the sentence, unless it starts with a name or a word written in mixed case (pAKT, mTOR)."""
    for p in parts:
        if p.get("t"):
            first = p["t"].split(" ", 1)[0]
            if not p.get("name") and first == first.lower():
                p["t"] = p["t"][:1].upper() + p["t"][1:]
            break
    return parts


# ------------------------------------------------------------------ what the run is about
def focus_question(run_dir):
    """The question the scientist asked of this run, if one was recorded: {text, source, value_id?, groups?}."""
    run_dir = Path(run_dir)
    for f in FOCUS_FILES:
        d = _read(run_dir / f, None)
        if not isinstance(d, dict):
            continue
        keys = FOCUS_KEYS + (("question",) if f in ("focus.json", "start.json", "intent.json") else ())
        for k in keys:
            v = d.get(k)
            if isinstance(v, str) and v.strip():
                return {"text": v.strip(), "source": f"{f}:{k}"}
            if isinstance(v, dict):
                text = v.get("text") or v.get("question")
                if isinstance(text, str) and text.strip():
                    out = {"text": text.strip(), "source": f"{f}:{k}"}
                    for h in ("value_id", "metric", "groups", "compare"):
                        if v.get(h):
                            out[h] = v[h]
                    return out
    meta = _read(run_dir / "meta.json", {}) or {}
    sheets = [run_dir / "sheet.md"]
    if meta.get("data_dir"):
        sheets += [Path(meta["data_dir"]) / n for n in ("experiment.md", "sheet.md", "task.md")]
    for p in sheets:
        try:
            m = FOCUS_SHEET.search(p.read_text(errors="replace"))
        except OSError:
            continue
        if m:
            return {"text": m.group(1).strip(), "source": p.name}
    return None


def _tokens(s):
    out = set()
    for w in re.split(r"[^0-9A-Za-zα-ωΑ-Ω⁺+]+", str(s).lower()):
        w = w.strip("+⁺")
        if not w or w in STOP:
            continue
        out.add(w[:-1] if len(w) > 3 and w.endswith("s") else w)
    return out


def _match_focus(cards, focus):
    """The card that answers the focus question: an explicit value_id, else the most words in common (group names,
    the metric, the target), comparisons before descriptions."""
    if not focus or not cards:
        return None
    vid = focus.get("value_id") or focus.get("metric")
    if vid:
        hit = next((c for c in cards if c.get("value_id") == vid or (c.get("value_id") or "").startswith(str(vid))), None)
        if hit:
            return hit
    q = _tokens(focus.get("text", "")) | _tokens(" ".join(map(str, focus.get("groups") or [])))
    best, score = None, 0
    for c in cards:
        kw = set()
        for k in c.get("keywords") or []:
            kw |= _tokens(k)
        s = len(q & kw) + (0.5 if c["kind"] == "comparison" else 0) * bool(q & kw)
        if s > score:
            best, score = c, s
    return best if score >= 1 else None


# ------------------------------------------------------------------ context shared by the card builders
class _Ctx:
    def __init__(self, run_dir, panels):
        from . import figures as fig
        self.dir = Path(run_dir)
        self.rd = fig.RunData(run_dir)
        self.store = self.rd.store
        self.excluded = self.rd.excluded
        self.findings = _read(self.dir / "findings.json", []) or []
        self.series = []
        try:
            self.series = fig.results_series(self.rd)
        except Exception:  # noqa: BLE001 - an older run: cards go without series
            self.series = []
        self.by_vid = {vid: (pid, title, ylabel, vals) for pid, title, ylabel, vals, vid in self.series if vid}
        self.primary_vid = next((vid for *_, vid in self.series if vid), None)
        self.panels = {}
        if panels:
            shown = set(panels.get("shown") or [])
            for p in panels.get("panels") or []:
                if (p.get("files") or {}).get("svg"):
                    self.panels[p["id"]] = {**p, "shown": p["id"] in shown}
        try:
            self.known = list(fig._known_names(self.rd).values())
        except Exception:  # noqa: BLE001
            self.known = []

    def line(self):
        return Line(self.store)

    def figure(self, pid):
        p = self.panels.get(pid) if pid else None
        if not p:
            return None
        return {"panel": pid, "letter": p.get("letter") if p.get("shown") else None, "title": p.get("title"),
                "legend": p.get("legend"), "file": p["files"]["svg"], "png": (p.get("files") or {}).get("png")}

    def unit_of(self, vid, samples=None):
        for s in samples or (self.by_vid.get(vid, (None, None, None, {}))[3] or {}):
            a = self.store.get(vid.replace("{sample}", clean_id_part(s)))
            if a is not None and a.kind == "number":
                return a.unit or ""
        return ""

    def metric_words(self, vid, title=None):
        """(subject, after): 'T cells' and ' of live cells' for a flow % metric; the series title otherwise."""
        from .figures import _words
        m = re.match(r"^flow/metric/pct_(.+)_of_(.+)/\{sample\}$", vid or "")
        if m:
            from .figures import pretty
            pretty("x", self.known)                      # sets the known names _words keeps the case of
            pop, par = _words(m.group(1)), _words(m.group(2))
            subj = pop if pop.lower().endswith(("cells", "cytes")) else f"{pop} cells"
            after = par if par.lower().endswith(("cells", "cytes", "events")) else f"{par} cells"
            return subj, f" of {after}"
        m = re.match(r"^elisa/([^/]+)/\{sample\}/conc$", vid or "")
        if m:
            return "Concentration", ""
        if (vid or "").startswith("wb/") and vid in self.by_vid:     # 'pAKT / total protein', relative to control
            return re.sub(r"\s*\(relative to control\)$", "", self.by_vid[vid][2] or title or ""), ""
        if title:
            return title[:1].upper() + title[1:], ""
        from .figures import pretty
        rest = [p for p in (vid or "").split("/")[1:] if p and p != "{sample}"]
        if rest:                                  # no reported series: the stored value's own name
            w = pretty(rest[-1], self.known)
            return w[:1].upper() + w[1:], ""
        return "The value", ""

    def related_notes(self, samples=(), words=()):
        """Data-quality findings that concern these samples (or name one of these words in their samples)."""
        ss = {str(s) for s in samples} | {str(w).lower() for w in words}
        out = []
        for f in self.findings:
            fs = {str(x) for x in f.get("samples") or []} | {str(x).lower() for x in f.get("samples") or []}
            if f.get("severity") in ("warn", "block") and fs & ss:
                out.append(f)
        return out


def _verb(subj):
    return "were" if subj.lower().endswith(("cells", "cytes", "s")) and not subj.lower().endswith("ss") else "was"


def _checks_common(ctx, line_list, samples, words=()):
    """Exclusions and the data-quality notes that touch these samples. Reasons and handling are quoted as the agent or
    the scientist wrote them ({"quote": True} parts), not numbers of this card."""
    by = {}
    for s, r in ctx.excluded.items():
        by.setdefault(str(r), []).append(s)
    if by:
        ln = ctx.line().t("Excluded: ")
        for i, (r, ss) in enumerate(by.items()):
            if i:
                ln.t("; ")
            ln.names(ss).t(" (").quote(r).t(")")
        line_list.append(ln.parts)
    for f in ctx.related_notes(samples, words):
        how = f.get("acknowledged")
        what = str(f.get("code", "")).split(".", 1)[-1].replace("_", " ")
        ln = ctx.line().t("Handled in the report: " if how else "Not handled yet: ").quote(what)
        if how:
            ln.t(" (").quote(how).t(")")
        line_list.append(ln.parts)


# ------------------------------------------------------------------ compare_groups (stats/<name>/...)
DESIGN_REASON = {
    "Welch t-test": "Welch's t-test: two independent groups; it does not assume equal variances.",
    "one-way ANOVA + Tukey HSD": "One-way ANOVA, then Tukey's test for each pair (adjusted for the number of pairs).",
    "paired t-test": "Paired t-test: the samples are paired by subject; it tests the differences within pairs.",
}


def _stats_cards(ctx):
    store = ctx.store
    out = []
    for t in ctx.rd.stats():
        name, vid = t["name"], t.get("value_id")
        base = f"stats/{name}"
        groups = t["groups"]
        if len(groups) < 2:
            continue
        G = {g: clean_id_part(g) for g in groups}
        # the centre the test compares: group means, or medians when a rank test ran on substituted (censored)
        # values and no mean was stored
        center = "mean"
        means = {g: store.get(f"{base}/mean/{G[g]}") for g in groups}
        if not all(_ok(m) for m in means.values()):
            center = "median"
            means = {g: store.get(f"{base}/median/{G[g]}") for g in groups}
        ns = {g: store.get(f"{base}/n/{G[g]}") for g in groups}
        if not all(_ok(m) for m in means.values()):
            continue
        pid, title, _yl, vals = ctx.by_vid.get(vid, (None, None, None, {}))
        unit = ctx.unit_of(vid) if vid else ""
        subj, after = ctx.metric_words(vid, title)
        pct = unit in PCT_UNITS
        stored_p = store.get(f"{base}/p")
        tested = _ok(stored_p)                       # a NaN p (values that do not vary) counts as not tested
        p = stored_p.value if tested else None
        ta = store.get(f"{base}/test")
        test_name = str(ta.value) if ta is not None else ""
        sent = ctx.line()
        stats = ctx.line()
        details = []
        diff = store.get(f"{base}/difference")
        two = len(groups) == 2
        a_, b_ = groups[0], groups[1] if two else None
        if diff is not None:
            mm = re.search(r"\((.+) - (.+)\)$", diff.label or "")
            if mm and mm.group(1) in G and mm.group(2) in G:
                b_, a_ = mm.group(1), mm.group(2)

        def mean_part(ln, g, with_unit):
            ln.c(f"{base}/{center}/{G[g]}", "num" if with_unit else "bare", unit if (with_unit or pct) else "")

        sig = None
        if not tested:
            kind = "untested"
            sent.t(f"{subj}: ")
            for i, g in enumerate(groups):
                if i:
                    sent.t(" vs ")
                sent.name(g).t(" ")
                mean_part(sent, g, pct or i == len(groups) - 1)
            sent.t(f"{after} (group {center}s; " + ("no p-value could be computed)." if stored_p is not None
                                                 else "not tested: too few samples per group)."))
        elif two:
            kind = "comparison"
            sig = p < ALPHA
            # the sentence is about the group that is not the control (KO against WT), whichever way the test's
            # contrast runs; the stored difference is quoted only when it runs that way too (its sign as stored)
            flip = bool(CONTROL.match(b_)) and not CONTROL.match(a_)
            x, y = (a_, b_) if flip else (b_, a_)
            d = means[x].value - means[y].value
            if sig:
                sent.t(f"{subj} {_verb(subj)} {'higher' if d > 0 else 'lower'} in ").name(x).t(" than in ").name(y)
                sent.t(": ")
            else:
                sent.t(f"{subj} did not differ significantly between ").name(x).t(" and ").name(y).t(": ")
            mean_part(sent, x, pct)
            sent.t(" vs ")
            mean_part(sent, y, True)
            sent.t(after)
            if sig and _ok(diff) and not flip:
                sent.t(" (").c(f"{base}/difference", "signed", "%" if pct else "")
                sent.t(" points)." if pct else ").")
            elif sig:
                sent.t(".")
            else:
                sent.t(" (").c(f"{base}/p", "p").t(").")
        else:
            kind = "comparison"
            sig = p < ALPHA
            hi = max(groups, key=lambda g: means[g].value)
            lo = min(groups, key=lambda g: means[g].value)
            if sig:
                sent.t(f"{subj} differed between ").names(groups).t(": highest in ").name(hi).t(" (")
                mean_part(sent, hi, True)
                sent.t("), lowest in ").name(lo).t(" (")
                mean_part(sent, lo, True)
                sent.t(f"){after}.")
            else:
                sent.t(f"{subj} did not differ significantly between ").names(groups).t(": from ")
                mean_part(sent, lo, True)
                sent.t(" (").name(lo).t(") to ")
                mean_part(sent, hi, True)
                sent.t(" (").name(hi).t(f"){after} (").c(f"{base}/p", "p").t(").")
        # the statistics line, from what the test stored
        stats.c(f"{base}/test")
        if all(_ok(n) for n in ns.values()):
            stats.t(" · n = ")
            order = [b_, a_] if two and b_ else groups
            for i, g in enumerate(order):
                if i:
                    stats.t(" vs " if two else ", ")
                stats.c(f"{base}/n/{G[g]}", "int")
        if tested:
            if _ok(diff):
                stats.t(" · difference")
                if two and b_ and a_:
                    stats.t(" (").name(b_).t(" − ").name(a_).t(")")
                stats.t(" ").c(f"{base}/difference", "signed", "%" if pct else "")
                if _ok(store.get(f"{base}/ci_low")) and _ok(store.get(f"{base}/ci_high")):
                    stats.t(" [").c(f"{base}/ci_low", "bare", "", "95% CI low").t(", ")
                    stats.c(f"{base}/ci_high", "bare", "", "95% CI high").t("]")
                if pct:
                    stats.t(" points")
            stats.t(" · ").c(f"{base}/p", "p")
            for k, lab in (("hedges_g", "Hedges' g"), ("d_z", "d_z"), ("eta_squared", "η²")):
                if _ok(store.get(f"{base}/{k}")):
                    stats.t(f" · {lab} ").c(f"{base}/{k}", "bare", "")
            # mixed model terms
            for a in store.items.values():
                mt = re.match(rf"^{re.escape(base)}/([^/]+)/coef$", a.id)
                if mt and _ok(a):
                    term = mt.group(1)
                    stats.t(f" · {term} ").c(a.id, "bare", "")
                    if _ok(store.get(f"{base}/{term}/ci_low")):
                        stats.t(" [").c(f"{base}/{term}/ci_low", "bare", "").t(", ").c(f"{base}/{term}/ci_high", "bare", "")
                        stats.t("]")
        # pairwise (Tukey) in the details
        pairs = []
        for a in store.items.values():
            mp = re.match(rf"^{re.escape(base)}/pairwise/([^/]+)/difference$", a.id)
            if mp and _ok(a):
                c = mp.group(1)
                lab = re.search(r"\((.+)\)$", a.label or "")
                ln = ctx.line().name(lab.group(1) if lab else c.replace("_vs_", " − ")).t(": ")
                ln.c(a.id, "signed", "%" if pct else "")
                if _ok(store.get(f"{base}/pairwise/{c}/ci_low")):
                    ln.t(" [").c(f"{base}/pairwise/{c}/ci_low", "bare", "").t(", ")
                    ln.c(f"{base}/pairwise/{c}/ci_high", "bare", "").t("]")
                if _ok(store.get(f"{base}/pairwise/{c}/p_adj")):
                    ln.t(", adjusted ").c(f"{base}/pairwise/{c}/p_adj", "p")
                pairs.append({"label": "Tukey pair", "parts": ln.parts})
        details += pairs
        for g in groups:
            ln = ctx.line().t(f"{center} ")
            mean_part(ln, g, True)
            if _ok(ns[g]):
                ln.t(", n = ").c(f"{base}/n/{G[g]}", "int")
            details.append({"label": g, "parts": ln.parts})
        samples = sorted(s for s in (vals or {}) if s not in ctx.excluded) if vals else []
        checks = []
        norm = [(g, store.get(f"{base}/normality_p/{G[g]}")) for g in groups] + \
            [("paired differences", store.get(f"{base}/normality_p/differences"))]
        if any(_ok(a) for _, a in norm):
            ln = ctx.line().t("Normality (Shapiro–Wilk): ")
            first = True
            for g, a in norm:
                if _ok(a):
                    if not first:
                        ln.t("; ")
                    ln.name(g).t(" ").c(a.id, "p")
                    first = False
            if any(_ok(a) and a.value < ALPHA for _, a in norm):
                ln.t(" (normality doubtful)")
            checks.append(ln.parts)
        reason = DESIGN_REASON.get(test_name)
        if reason:
            checks.append([{"t": reason}])
        if not tested:
            small = [f for f in ctx.findings if f.get("code") == "stats.too_few_replicates"]
            if small:
                checks.append([{"t": "No p-value: a group has too few independent samples."}])
        _checks_common(ctx, checks, samples)
        if vid:
            for s in samples:
                aid = vid.replace("{sample}", clean_id_part(s))
                if _ok(store.get(aid)):
                    details.append({"label": s, "parts": ctx.line().c(aid, "num", unit).parts, "sample": True})
        out.append({
            "id": base, "kind": kind, "significant": sig, "p": p, "assay": vid.split("/")[0] if vid else None,
            "primary": bool(vid and vid == ctx.primary_vid), "value_id": vid, "groups": groups,
            "sentence": _cap(sent.parts), "raw": sent.raw, "stats": stats.parts, "checks": checks,
            "details": details, "figure": ctx.figure(pid), "samples": samples,
            "keywords": [subj, after, title or "", name, *groups, vid or ""],
            "covers": [vid] if vid else [],
        })
    return out


# ------------------------------------------------------------------ qPCR group fold changes (qpcr/<T>/group/<G>/...)
def _qpcr_cards(ctx):
    store = ctx.store
    out = []
    targets = sorted({m.group(1) for a in store.items.values()
                      for m in [re.match(r"^qpcr/([^/]+)/group_test$", a.id)] if m and a.kind == "text"})
    for T in targets:
        grp = {}
        for a in store.items.values():
            m = re.match(rf"^qpcr/{re.escape(T)}/group/([^/]+)/(n|fold_change|p|fc_ci_low|fc_ci_high|mean_dct|"
                         r"ddct_difference|normality_p)$", a.id)
            if m:
                grp.setdefault(m.group(1), {})[m.group(2)] = a
        ref = next((g for g, d in grp.items() if "p" not in d and _ok(d.get("fold_change"))
                    and abs(d["fold_change"].value - 1) < 1e-9), None)
        if ref is None:
            continue
        test_name = str(store.get(f"qpcr/{T}/group_test").value)
        vid = f"qpcr/{T}/{{sample}}/fold_change"
        pid = ctx.by_vid.get(vid, (f"qpcr_{clean_id_part(T)}",))[0]
        multi = "Tukey" in test_name
        refname = (store.get(f"qpcr/{T}/group/{ref}/n").label or "").split(" in ")[-1].split(" (")[0] or ref
        for g, d in grp.items():
            if g == ref or not _ok(d.get("fold_change")):
                continue
            gname = (d.get("n").label if d.get("n") else "").split(" in ")[-1].split(" (")[0] or g
            G = f"qpcr/{T}/group/{g}"
            R = f"qpcr/{T}/group/{ref}"
            fc = d["fold_change"].value
            tested = _ok(d.get("p"))
            p = d["p"].value if tested else None
            sig = (p < ALPHA) if tested else None
            sent = ctx.line()
            has_ci = _ok(d.get("fc_ci_low")) and _ok(d.get("fc_ci_high"))
            if tested and sig:
                sent.t(f"{T} expression was {'higher' if fc > 1 else 'lower'} in ").name(gname).t(" than in ")
                sent.name(refname).t(": ").c(f"{G}/fold_change", "bare").t("-fold")
            elif tested:
                sent.t(f"{T} expression did not differ significantly between ").name(gname).t(" and ").name(refname)
                sent.t(": ").c(f"{G}/fold_change", "bare").t("-fold")
            else:
                sent.t(f"{T} expression in ").name(gname).t(" relative to ").name(refname).t(": ")
                sent.c(f"{G}/fold_change", "bare").t("-fold (not tested: too few samples per group)")
            if has_ci:
                sent.t(" (CI ").c(f"{G}/fc_ci_low", "bare", "", "95% CI low").t("–")
                sent.c(f"{G}/fc_ci_high", "bare", "", "95% CI high").t(")")
            elif tested:
                sent.t(" (").c(f"{G}/p", "p").t(")")
            sent.t(".")
            stats = ctx.line().c(f"qpcr/{T}/group_test").t(" on ΔCt")
            if _ok(d.get("n")) and _ok(store.get(f"{R}/n")):
                stats.t(" · n = ").c(f"{G}/n", "int").t(" vs ").c(f"{R}/n", "int")
            stats.t(" · fold change ").c(f"{G}/fold_change", "bare")
            if has_ci:
                stats.t(" [").c(f"{G}/fc_ci_low", "bare", "", "95% CI low").t(", ")
                stats.c(f"{G}/fc_ci_high", "bare", "", "95% CI high").t("]")
            if tested:
                stats.t(" · adjusted " if multi else " · ").c(f"{G}/p", "p")
            details = []
            if _ok(d.get("ddct_difference")):
                details.append({"label": "ΔCt difference", "parts": ctx.line().c(f"{G}/ddct_difference", "signed", "")
                                .t(" cycles").parts})
            for gg, dd in ((gname, d), (refname, grp[ref])):
                if _ok(dd.get("mean_dct")):
                    details.append({"label": f"{gg} mean ΔCt", "parts": ctx.line().c(dd["mean_dct"].id, "bare", "")
                                    .parts})
            samples = sorted(s for s in (ctx.by_vid.get(vid, (None, None, None, {}))[3] or {}) if s not in ctx.excluded)
            for s in samples:
                aid = vid.replace("{sample}", clean_id_part(s))
                if _ok(store.get(aid)):
                    details.append({"label": s, "parts": ctx.line().c(aid, "bare").t("-fold").parts, "sample": True})
            checks = []
            norm = [(nm, dd.get("normality_p")) for nm, dd in ((gname, d), (refname, grp[ref]))]
            if any(_ok(a) for _, a in norm):
                ln = ctx.line().t("Normality of ΔCt (Shapiro–Wilk): ")
                first = True
                for nm, a in norm:
                    if _ok(a):
                        if not first:
                            ln.t("; ")
                        ln.name(nm).t(" ").c(a.id, "p")
                        first = False
                checks.append(ln.parts)
            checks.append([{"t": "Fold changes are tested on the ΔCt scale, where replicate variation is symmetric"
                                 + ("; p adjusted for the pairs compared (Tukey)." if multi else ".")}])
            rank = store.get("qpcr/refs/genorm_ranking")
            if rank is not None and rank.kind == "text":
                checks.append(ctx.line().t("Reference genes (most stable first): ").c(rank.id).parts)
            _checks_common(ctx, checks, samples, words=[T])
            out.append({
                "id": G, "kind": "comparison" if tested else "untested", "significant": sig, "p": p, "assay": "qpcr",
                "primary": vid == ctx.primary_vid, "value_id": vid, "groups": [refname, gname],
                "sentence": _cap(sent.parts), "raw": sent.raw, "stats": stats.parts, "checks": checks,
                "details": details, "figure": ctx.figure(pid), "samples": samples,
                "keywords": [T, "expression", "fold", gname, refname, vid], "covers": [vid],
            })
    return out


# ------------------------------------------------------------------ plate reader: IC50 per compound
def _plate_cards(ctx):
    store = ctx.store
    out = []
    plates = {}
    for a in store.items.values():
        m = re.match(r"^plate/([^/]+)/([^/]+)/ic50$", a.id)
        if m and a.kind == "number":
            plates.setdefault(m.group(1), []).append(m.group(2))
    for P, comps in sorted(plates.items()):
        def ok_status(c):
            st = store.get(f"plate/{P}/{c}/ic50_status")
            return (st is None or str(st.value) == "ok") and _ok(store.get(f"plate/{P}/{c}/ic50"))
        good = sorted([c for c in comps if ok_status(c)], key=lambda c: store.get(f"plate/{P}/{c}/ic50").value)
        other = [c for c in comps if c not in good]
        if not good:
            continue
        top = good[0]
        B = f"plate/{P}/{top}"
        sent = ctx.line()

        def ic(ln, c, ci=True):
            ln.c(f"plate/{P}/{c}/ic50")
            if ci and _ok(store.get(f"plate/{P}/{c}/ic50_ci_low")) and _ok(store.get(f"plate/{P}/{c}/ic50_ci_high")):
                ln.t(" (CI ").c(f"plate/{P}/{c}/ic50_ci_low", "bare", None, "95% CI low").t("–")
                ln.c(f"plate/{P}/{c}/ic50_ci_high", "bare", None, "95% CI high").t(")")
        if len(good) == 1:
            sent.name(top).t(" had an IC50 of ")
            ic(sent, top)
        else:
            sent.name(top).t(" was the most potent compound: IC50 ")
            ic(sent, top)
            rest = good[1:] if len(good) <= 3 else [good[-1]]
            sent.t(", against " if len(good) <= 3 else "; the least potent was ")
            for i, c in enumerate(rest):
                if i:
                    sent.t(" and " if i == len(rest) - 1 else ", ")
                if len(good) <= 3:
                    ic(sent, c, ci=False)
                    sent.t(" for ").name(c)
                else:
                    sent.name(c).t(" (")
                    ic(sent, c, ci=False)
                    sent.t(")")
        sent.t(".")
        for c in other:
            st = store.get(f"plate/{P}/{c}/ic50_status")
            if st is not None:
                sent.t(" ").name(c).t(": ").c(st.id).t(".")
        stats = ctx.line()
        fit = store.get(f"{B}/fit")
        stats.c(f"{B}/fit") if fit is not None else stats.t("4PL fit")
        if _ok(store.get(f"{B}/r2")):
            stats.t(" · R² ").c(f"{B}/r2", "bare", "")
        if _ok(store.get(f"{B}/hill")):
            stats.t(" · Hill ").c(f"{B}/hill", "bare", "")
        typ = store.get(f"{B}/ic50_type")
        if typ is not None:
            stats.t(" · IC50 definition: ").c(typ.id)
        details = []
        for c in comps:
            ln = ctx.line()
            ic(ln, c)
            for k, lab in (("hill", "Hill"), ("r2", "R²"), ("auc", "AUC")):
                if _ok(store.get(f"plate/{P}/{c}/{k}")):
                    ln.t(f", {lab} ").c(f"plate/{P}/{c}/{k}", "bare", "")
            st = store.get(f"plate/{P}/{c}/ic50_status")
            if st is not None and str(st.value) != "ok":
                ln.t(", ").c(st.id)
            details.append({"label": c, "parts": ln.parts})
        checks = []
        if _ok(store.get(f"plate/{P}/qc/zprime")):
            checks.append(ctx.line().t("Assay window: Z′ ").c(f"plate/{P}/qc/zprime", "bare", "").parts)
        checks.append([{"t": "Each IC50 is the fitted curve's value with its interval from the fit; plateaus the data "
                             "do not reach are fixed at the controls."}])
        _checks_common(ctx, checks, comps)
        out.append({
            "id": f"plate/{P}/ic50", "kind": "descriptive", "significant": None, "p": None, "assay": "platereader",
            "primary": True, "value_id": f"plate/{P}/{{compound}}/ic50", "groups": comps,
            "sentence": _cap(sent.parts), "raw": sent.raw, "stats": stats.parts, "checks": checks,
            "details": details, "figure": ctx.figure(f"plate_dr_{clean_id_part(P)}") or ctx.figure(f"plate_dr_{P}"),
            "samples": comps, "keywords": ["ic50", "potency", "potent", "dose", "viability", P, *comps], "covers": [],
        })
    return out


# ------------------------------------------------------------------ ELISA: concentrations within the range
def _elisa_cards(ctx):
    store = ctx.store
    out = []
    for name in sorted((ctx.rd.recipe.get("plates") or {})):
        P = f"elisa/{clean_id_part(name)}"
        vid = f"{P}/{{sample}}/conc"
        conc = {}
        below, above = [], []
        for a in store.items.values():
            m = re.match(rf"^{re.escape(P)}/([^/]+)/(conc|status)$", a.id)
            if not m or m.group(1) in ("fit",):
                continue
            s = m.group(1)
            if s in ctx.excluded:
                continue
            if m.group(2) == "conc" and _ok(a):
                conc[s] = a
            elif m.group(2) == "status" and a.kind == "text":
                v = str(a.value)
                if v.startswith("<"):
                    below.append(s)
                elif v.startswith(">"):
                    above.append(s)
        if not conc:
            continue
        lo = min(conc, key=lambda s: conc[s].value)
        hi = max(conc, key=lambda s: conc[s].value)
        sent = ctx.line()
        analyte = str(((ctx.rd.recipe.get("plates") or {}).get(name) or {}).get("analyte") or "").strip()
        sent.t(f"{analyte + ' c' if analyte else 'C'}oncentrations ranged from ").c(conc[lo].id, "bare").t(" (")
        sent.name(lo).t(") to ")
        sent.c(conc[hi].id).t(" (").name(hi).t(") in the samples within the quantifiable range.")
        note = ctx.line()                            # who fell outside the range, under the sentence
        for lst, word in ((below, "below"), (above, "above")):
            if lst:
                shown = sorted(lst)[:3]
                note.t(" " if note else "").names(shown + (["others"] if len(lst) > 3 else []))
                note.t(f" {'was' if len(lst) == 1 else 'were'} {word} the range.")
        stats = ctx.line().t("4PL standard curve")
        if _ok(store.get(f"{P}/fit/r2")):
            stats.t(" · R² ").c(f"{P}/fit/r2", "bare", "")
        if _ok(store.get(f"{P}/lloq")):
            stats.t(" · LLOQ ").c(f"{P}/lloq", "bare").t(" to ULOQ ").c(f"{P}/uloq").t(" in the well")
        details = [{"label": s, "parts": ctx.line().c(conc[s].id).parts, "sample": True} for s in sorted(conc)]
        for s in sorted(below + above):
            details.append({"label": s, "parts": ctx.line().c(f"{P}/{s}/status").parts, "sample": True})
        checks = [[{"t": "Samples outside the quantifiable range are reported as below or above it, not extrapolated; "
                         "concentrations include each sample's dilution, the limits are in the well."}]]
        _checks_common(ctx, checks, list(conc) + below + above)
        pid = ctx.by_vid.get(vid, (f"elisa_{name}",))[0]
        out.append({
            "id": P, "kind": "descriptive", "significant": None, "p": None, "assay": "elisa",
            "primary": vid == ctx.primary_vid, "value_id": vid, "groups": [],
            "sentence": _cap(sent.parts), "raw": sent.raw, "note": note.parts, "stats": stats.parts, "checks": checks,
            "details": details, "figure": ctx.figure(pid) or ctx.figure(f"elisa_curve_{name}"),
            "samples": sorted(conc), "keywords": ["concentration", "elisa", name], "covers": [vid],
        })
    return out


# ------------------------------------------------------------------ images: assay window (Z') and dose-response
def _ihc_cards(ctx):
    store = ctx.store
    out = []
    from .figures import _disp
    for a in list(store.items.values()):
        m = re.match(r"^ihc/zprime/([^/]+)/zprime$", a.id)
        if not (m and _ok(a)):
            continue
        key = m.group(1)
        B = f"ihc/zprime/{key}"
        mt = re.match(r"^(.+)_nuc_cyto_ratio$", key)
        what = f"{_disp(ctx.rd, mt.group(1))} nuclear/cytoplasmic ratio" if mt else _disp(ctx.rd, key)
        vid = f"ihc/sample/{{sample}}/{mt.group(1)}/nuc_cyto_ratio" if mt else None
        pid = ctx.by_vid.get(vid, (None,))[0] if vid else None
        sent = ctx.line().t(f"The {what} separated positive from negative controls: ")
        if _ok(store.get(f"{B}/mean_pos")) and _ok(store.get(f"{B}/mean_neg")):
            sent.c(f"{B}/mean_pos", "bare", "").t(" vs ").c(f"{B}/mean_neg", "bare", "").t(" (Z′ ")
            sent.c(a.id, "bare", "").t(").")
        else:
            sent.t("Z′ ").c(a.id, "bare", "").t(".")
        if a.value < 0.5:
            sent.parts[0]["t"] = f"The {what} gave a marginal assay window: "
            if a.value < 0:
                sent.parts[0]["t"] = f"The {what} did not separate positive from negative controls: "
        stats = ctx.line().t("Z′ ").c(a.id, "bare", "")
        if _ok(store.get(f"{B}/n_pos")) and _ok(store.get(f"{B}/n_neg")):
            stats.t(" · n = ").c(f"{B}/n_pos", "int").t(" vs ").c(f"{B}/n_neg", "int").t(" control wells")
        for k, lab in (("robust_zprime", "robust Z′"), ("ssmd", "SSMD"), ("signal_to_background", "S/B")):
            if _ok(store.get(f"{B}/{k}")):
                stats.t(f" · {lab} ").c(f"{B}/{k}", "bare", "")
        details = []
        for k, lab in (("sd_pos", "SD positive"), ("sd_neg", "SD negative")):
            if _ok(store.get(f"{B}/{k}")):
                details.append({"label": lab, "parts": ctx.line().c(f"{B}/{k}", "bare", "").parts})
        checks = [[{"t": "Z′ = 1 − 3(SD positive + SD negative) / |mean positive − mean negative|; at least 0.5 is an "
                         "excellent window."}]]
        _checks_common(ctx, checks, [key])
        out.append({
            "id": B, "kind": "descriptive", "significant": None, "p": None, "assay": "ihc", "primary": True,
            "value_id": vid, "groups": ["positive", "negative"], "sentence": _cap(sent.parts), "raw": sent.raw,
            "stats": stats.parts, "checks": checks, "details": details, "figure": ctx.figure(pid),
            "samples": [], "keywords": [what, "control", "window", "zprime", "translocation", key],
            "covers": [vid] if vid else [],
        })
    for a in list(store.items.values()):
        m = re.match(r"^ihc/dose_response/([^/]+)/ec50$", a.id)
        if not (m and _ok(a)):
            continue
        key = m.group(1)
        B = f"ihc/dose_response/{key}"
        mt = re.match(r"^(.+)_nuc_cyto_ratio$", key)
        what = f"{_disp(ctx.rd, mt.group(1))} nuclear/cytoplasmic ratio" if mt else _disp(ctx.rd, key)
        sent = ctx.line().t(f"The {what} responded to dose with an EC50 of ").c(a.id)
        if _ok(store.get(f"{B}/ec50_ci_low")) and _ok(store.get(f"{B}/ec50_ci_high")):
            sent.t(" (CI ").c(f"{B}/ec50_ci_low", "bare", None, "95% CI low").t("–")
            sent.c(f"{B}/ec50_ci_high", "bare", None, "95% CI high").t(")")
        sent.t(".")
        stats = ctx.line().t("4PL fit")
        for k, lab in (("r2", "R²"), ("hill", "Hill"), ("bottom", "bottom"), ("top", "top")):
            if _ok(store.get(f"{B}/{k}")):
                stats.t(f" · {lab} ").c(f"{B}/{k}", "bare", "")
        checks = []
        _checks_common(ctx, checks, [key])
        pid = f"ihc_transloc_dr_{clean_id_part(mt.group(1))}" if mt else None
        out.append({
            "id": B, "kind": "descriptive", "significant": None, "p": None, "assay": "ihc", "primary": False,
            "value_id": None, "groups": [], "sentence": _cap(sent.parts), "raw": sent.raw, "stats": stats.parts,
            "checks": checks, "details": [], "figure": ctx.figure(pid), "samples": [],
            "keywords": [what, "dose", "ec50", key], "covers": [],
        })
    return out


# ------------------------------------------------------------------ any other reported per-sample series
def _series_cards(ctx, covered):
    out = []
    from .figures import _sample_names
    for pid, title, _ylabel, vals, vid in ctx.series:
        if not vid or vid in covered:
            continue
        unit = ctx.unit_of(vid, vals)
        cites = {}
        for s in vals:
            if s in ctx.excluded:
                continue
            aid = vid.replace("{sample}", clean_id_part(s))
            if _ok(ctx.store.get(aid)):
                cites[s] = aid
        if not cites:
            continue
        names = _sample_names(ctx.rd, vid)
        subj, after = ctx.metric_words(vid, title)
        sent = ctx.line()
        lo = min(cites, key=lambda s: ctx.store.get(cites[s]).value)
        hi = max(cites, key=lambda s: ctx.store.get(cites[s]).value)
        bare = "num" if unit in PCT_UNITS else "bare"
        if len(cites) == 1 or lo == hi:
            sent.t(f"{subj} {_verb(subj)} ").c(cites[lo], "num", unit).t(after).t(" in ").name(names.get(lo, lo))
            sent.t(".")
        else:
            sent.t(f"{subj} ranged from ").c(cites[lo], bare, unit).t(" (").name(names.get(lo, lo)).t(") to ")
            sent.c(cites[hi], "num", unit).t(" (").name(names.get(hi, hi)).t(f"){after}.")
        stats = ctx.line().t("Per-sample values; no groups were compared.")
        details = [{"label": names.get(s, s), "parts": ctx.line().c(cites[s], "num", unit).parts, "sample": True}
                   for s in sorted(cites)]
        checks = []
        _checks_common(ctx, checks, list(cites))
        out.append({
            "id": f"series/{vid}", "kind": "descriptive", "significant": None, "p": None, "assay": vid.split("/")[0],
            "primary": vid == ctx.primary_vid, "value_id": vid, "groups": [], "sentence": _cap(sent.parts),
            "raw": sent.raw, "stats": stats.parts, "checks": checks, "details": details, "figure": ctx.figure(pid),
            "samples": sorted(cites), "keywords": [subj, after, title, vid], "covers": [vid],
        })
    return out


# ------------------------------------------------------------------ data-quality notes
SEV_ORDER = {"block": 0, "warn": 1, "info": 2}


def _notes(ctx):
    out = []
    for f in sorted(ctx.findings, key=lambda f: SEV_ORDER.get(f.get("severity"), 3)):
        out.append({"code": f.get("code"), "severity": f.get("severity"), "message": f.get("message"),
                    "samples": f.get("samples") or [], "acknowledged": f.get("acknowledged")})
    return out


# ------------------------------------------------------------------ the whole list
def _rank(c, answer):
    if c is answer:
        return 0
    if c["kind"] == "comparison" and c["significant"]:
        return 1
    if c["kind"] in ("descriptive", "untested"):
        return 2
    return 3


def order_cards(cards, focus=None):
    """Sort in place by the order rules and mark the answer to the focus question. Returns the list."""
    answer = _match_focus(cards, focus)
    for c in cards:
        c["answers_question"] = c is answer
    idx = {id(c): i for i, c in enumerate(cards)}
    cards.sort(key=lambda c: (_rank(c, answer), not c.get("primary"),
                              c["p"] if c.get("p") is not None else 1.0, idx[id(c)]))
    for c in cards:
        c["section"] = {0: "answer", 1: "significant", 2: "result", 3: "not_significant"}[_rank(c, answer)]
    return cards


def build(run_dir, panels=None, focus=None):
    run_dir = Path(run_dir)
    if not (run_dir / "artifacts.json").exists():
        return {"ready": False, "findings": [], "notes": [], "question": None}
    ctx = _Ctx(run_dir, panels)
    if focus is None:
        focus = focus_question(run_dir)
    cards = []
    cards += _stats_cards(ctx)
    cards += _qpcr_cards(ctx)
    cards += _plate_cards(ctx)
    cards += _elisa_cards(ctx)
    cards += _ihc_cards(ctx)
    try:                                   # bulk RNA-seq / proteomics: one card per tested contrast (omics_cards.py)
        from .omics_cards import omics_cards
        cards += omics_cards(ctx)
    except Exception:  # noqa: BLE001 - an optional card must not take the Results stage down
        pass
    from .survival_cards import cards as survival_cards        # survival / tumour growth
    cards += survival_cards(ctx)
    covered ={v for c in cards for v in c.get("covers") or []}
    cards += _series_cards(ctx, covered)
    order_cards(cards, focus)
    for c in cards:
        c.pop("covers", None)
    return {"ready": True, "question": focus, "findings": cards, "notes": _notes(ctx),
            "excluded": ctx.excluded, "n_findings": len(cards)}


# ------------------------------------------------------------------ optional: a model rewords the sentences
REWORD_PROMPT = (
    "Reword each finding sentence so it reads naturally for a lab scientist. Keep every citation exactly as written "
    "(the [[...]] markers stand for stored numbers): do not add, drop, change or move numbers out of citations, and "
    "write no other numbers. Keep the meaning, including significant or not. Answer with JSON only: "
    '{"sentences": {"<id>": "<reworded sentence>"}}.\n\n')


def parts_from_raw(raw, cards_parts):
    """Turn a reworded raw sentence back into parts, each citation displayed as the original card displayed it."""
    from .report import CITE_RE
    disp = {p["cite"]: p for p in cards_parts if "cite" in p}
    out, pos = [], 0
    for m in CITE_RE.finditer(raw):
        if m.start() > pos:
            out.append({"t": raw[pos:m.start()]})
        aid = m.group(1).strip()
        out.append(dict(disp[aid]) if aid in disp else {"cite": aid, "t": aid})
        pos = m.end()
    if pos < len(raw):
        out.append({"t": raw[pos:]})
    return out


def check_reworded(new_raw, card, store):
    """A reworded sentence is accepted only when it cites exactly the card's stored values and writes no other
    number (report.check finds nothing unsupported)."""
    from .report import CITE_RE, NUM_RE, check
    want = sorted(p["cite"] for p in card["sentence"] if "cite" in p)
    got = sorted(m.group(1).strip() for m in CITE_RE.finditer(new_raw or ""))
    if got != want:
        return False, "the citations changed"
    res = check(new_raw, store)
    if res["missing"] or res["unsupported"]:
        return False, "it wrote a number that is not a stored value"
    names = [p["t"] for p in card["sentence"] if p.get("name")]
    bare = CITE_RE.sub(" ", new_raw)
    for n in names:
        bare = bare.replace(n, " ")
    if NUM_RE.search(bare):
        return False, "it wrote a number outside the citations"
    return True, ""


def reword(result, store, complete):
    """Ask a model (complete: prompt -> text) to reword every sentence; keep each one only if check_reworded passes.
    Returns (result with reworded sentences, {id: why kept}), never raising for a bad answer."""
    cards = result.get("findings") or []
    if not cards:
        return result, {}
    prompt = REWORD_PROMPT + "\n".join(f"{c['id']}: {c['raw']}" for c in cards)
    kept = {}
    try:
        text = complete(prompt) or ""
        m = re.search(r"\{.*\}", text, re.S)
        got = (json.loads(m.group(0)) if m else {}).get("sentences") or {}
    except Exception as e:  # noqa: BLE001 - the computed wording stays
        return result, {c["id"]: f"the model did not answer ({type(e).__name__})" for c in cards}
    for c in cards:
        new = got.get(c["id"])
        if not isinstance(new, str) or not new.strip():
            kept[c["id"]] = "no reworded sentence"
            continue
        ok, why = check_reworded(new, c, store)
        if not ok:
            kept[c["id"]] = why
            continue
        c["computed_sentence"] = c["sentence"]
        c["sentence"] = parts_from_raw(new.strip(), c["sentence"])
        c["raw"] = new.strip()
        c["reworded"] = True
    return result, kept


def load_store(run_dir):
    return ArtifactStore.load(run_dir)
