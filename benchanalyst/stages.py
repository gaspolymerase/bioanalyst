"""What the five stages of the analysis page show, read from a run folder (REDESIGN §3.1-3.4). No model is involved:
every number comes from the run's stored results, every step from its recorded operations.

    results_summary(run_dir, labels=None) -> key finding, per-sample cards (sample colours), statistics, callouts
    step_cards(run_dir) -> the analysis as step cards: title, key parameter (and how to edit it), thumbnail
    preview(data_dir, files) -> a preview that fits the assay: plate map, Ct table
    plate_map(data_dir) -> {rows, cols, wells: {A1: {name, role}}}
"""

import csv
import io
import json
import re
from pathlib import Path

from .artifacts import ArtifactStore, clean_id_part, fmt_number


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError):
        return default


SUP = {"+": "⁺", "-": "⁻"}


# ------------------------------------------------------------------ Results (§3.4)
def _fmt(v, unit):
    s = fmt_number(v, unit)
    return s


def _finding_sentence(series, store, n, lo, hi, unit):
    """The key-finding sentence in parts: (before, strong, after)."""
    m = re.match(r"^flow/metric/pct_(.+)_of_(.+)/\{sample\}$", series["key"])
    rng = f"{_num(lo, unit)}–{_num(hi, unit)}{'%' if unit in ('%', 'percent') else (' ' + unit if unit else '')}" \
        if abs(hi - lo) > 1e-12 else f"{_num(lo, unit)}{'%' if unit in ('%', 'percent') else (' ' + unit if unit else '')}"
    across = f" across the {n} sample{'s' if n != 1 else ''}." if n > 1 else " in the one sample."
    if m:
        from .figures import _words
        pop, par = _words(m.group(1)), _words(m.group(2))
        return (f"{pop} cells were " if not pop.lower().endswith("cells") else f"{pop} were ",
                rng, f" of {par}{across}")
    label = series["label"]
    return (f"{label[0].upper() + label[1:]} was ", rng, across)


def _num(v, unit):
    if unit in ("%", "percent"):
        return f"{v:.0f}" if abs(v - round(v)) < 0.05 else f"{v:.1f}"
    return fmt_number(v, "")


def results_summary(run_dir, labels=None, style=None):
    from . import figspec, figures as fig, stats as stats_mod
    run_dir = Path(run_dir)
    if not (run_dir / "artifacts.json").exists():
        return {"ready": False}
    store = ArtifactStore.load(run_dir)
    rd = fig.RunData(run_dir)
    cat = [c for c in figspec.catalog(run_dir) if c.get("reported")]
    colors = figspec.sample_colors(run_dir, style)
    out = {"ready": True, "series": cat, "colors": colors, "cards": [], "key_finding": None, "statistics": None,
           "callouts": []}
    primary = cat[0] if cat else None
    if primary:
        cards = []
        for s in primary["samples"]:
            if s in rd.excluded:
                continue
            a = store.get(primary["key"].replace("{sample}", clean_id_part(s)))
            if a is None or a.kind != "number" or a.value != a.value:
                continue
            unit = a.unit or primary.get("unit") or ""
            cards.append({"sample": s, "group": colors["groups"].get(s), "color": colors["colors"].get(s, "#0072B2"),
                          "value": a.value, "unit": unit, "number": _num(a.value, unit) if unit in ("%", "percent")
                          else fmt_number(a.value, ""), "key": a.id, "label": a.label})
        out["cards"] = cards
        out["metric"] = {"label": primary["label"], "key": primary["key"], "ylabel": primary.get("ylabel")}
        test = next((t for t in rd.stats() if t["value_id"] == primary["key"]), None)
        if cards:
            vals = [c["value"] for c in cards]
            unit = cards[0]["unit"]
            if test and test.get("p") is not None:
                name = test["name"]
                center = "mean"
                means = {g: store.get(f"stats/{name}/mean/{clean_id_part(g)}") for g in test["groups"]}
                if not all(means.values()):      # a rank test on censored values stores medians instead
                    center = "median"
                    means = {g: store.get(f"stats/{name}/median/{clean_id_part(g)}") for g in test["groups"]}
                parts = [f"{g} {_num(m.value, unit)}{'%' if unit in ('%', 'percent') else ''}" for g, m in means.items() if m]
                p = test["p"]
                ptxt = "p < 0.001" if p < 0.001 else f"p = {p:.2g}"
                out["key_finding"] = {"before": f"{primary['label']}, {center} per group: ", "strong": " vs ".join(parts),
                                      "after": f" ({test['test']}, {ptxt}).", "keys": [m.id for m in means.values() if m]
                                      + [test["p_id"]]}
            else:
                b, st, a = _finding_sentence(primary, store, len(cards), min(vals), max(vals), unit)
                out["key_finding"] = {"before": b, "strong": st, "after": a, "keys": [c["key"] for c in cards]}
        if test:
            choice = stats_mod.choose_design(labels or {}) if labels else None
            design = {"Welch t-test": "two_group", "one-way ANOVA + Tukey HSD": "multi_group",
                      "paired t-test": "paired"}.get(test["test"])
            reason = (choice or {}).get("sentence") if choice and choice.get("design") == design else {
                "two_group": "Two groups of independent samples, so Welch's t-test.",
                "multi_group": "More than two groups, so a one-way ANOVA with Tukey's test for each pair.",
                "paired": "Samples are paired by subject, so a paired t-test."}.get(design, "")
            out["statistics"] = {"test": test["test"], "p": test["p"], "p_key": test["p_id"], "reason": reason,
                                 "pairs": [{"a": a_, "b": b_, "p": p_, "key": k_} for b_, a_, p_, k_ in test["pairs"]],
                                 "groups": test["groups"], "value_key": test["value_id"]}
    if primary and not out["statistics"]:
        m = re.match(r"^qpcr/([^/]+)/\{sample\}/fold_change$", primary["key"])
        if m:                               # qPCR: the module's own test on ΔCt per group, against the control group
            pat = re.compile(r"^qpcr/" + re.escape(m.group(1)) + r"/group/([^/]+)/p$")
            ps = [(pat.match(a.id).group(1), a) for a in store.items.values() if a.kind == "number" and pat.match(a.id)]
            if ps:
                out["statistics"] = {"test": "t-test on ΔCt against the control group (qPCR)", "p": ps[0][1].value,
                                     "p_key": ps[0][1].id, "reason": "Fold changes are compared on the ΔCt scale, "
                                     "where replicate variation is symmetric, each group against the control.",
                                     "pairs": [{"a": "control", "b": g, "p": a.value, "key": a.id} for g, a in ps],
                                     "groups": [g for g, _ in ps], "value_key": primary["key"]}
    has_groups = bool(colors.get("group_field")) or any((lb or {}).get("group") for lb in (labels or {}).values())
    if primary and not out["statistics"]:
        if not has_groups:
            out["callouts"].append({"text": "No groups labeled, so no statistical test was run.",
                                    "action": {"label": "Label groups", "stage": "label"}})
        else:
            small = [f for f in _read(run_dir / "findings.json", []) or [] if f.get("code") == "stats.too_few_replicates"]
            out["callouts"].append({"text": small[0]["message"] if small else
                                    "Groups are labeled but no test was run on these results.",
                                    "action": {"label": "Choose the test", "stage": "analysis"}})
    for f in _read(run_dir / "findings.json", []) or []:
        if f.get("severity") == "block" and not f.get("acknowledged") and f.get("code") != "stats.too_few_replicates":
            out["callouts"].append({"text": f["message"], "action": {"label": "See the data checks", "stage": "raw"}})
    if rd.excluded:
        out["left_out"] = rd.excluded
    if not primary:
        out["callouts"].append({"text": "This analysis stored no per-sample results to summarize.",
                                "action": {"label": "See the steps", "stage": "analysis"}})
    return out


# ------------------------------------------------------------------ Analysis step cards (§3.3)
def _thr_text(v):
    if isinstance(v, (int, float)):
        return f"{v:g}" if abs(v) < 1e5 else f"{v:.3g}"
    return str(v)


def step_cards(run_dir):
    run_dir = Path(run_dir)
    rec = _read(run_dir / "recipe.json", {}) or {}
    store = ArtifactStore.load(run_dir) if (run_dir / "artifacts.json").exists() else None
    figs = [a for a in (store.items.values() if store else []) if a.kind == "figure" and a.path]
    by_id = {a.id: a for a in figs}
    used = set()
    cards = []

    def thumb(aid):
        a = by_id.get(aid)
        if a:
            used.add(aid)
            return a.path
        return None

    flow = rec.get("flow") or {}
    panel = {}
    for o in flow.get("ops") or []:
        if o.get("op") == "declare_panel":
            panel.update(o.get("panel") or {})

    def detector(ch):
        if ch in panel:
            return ch
        for det, stain in panel.items():
            if str(stain).split()[0].lower() == str(ch).lower() or str(stain).lower() == str(ch).lower():
                return det
        return ch
    for o in flow.get("ops") or []:
        op = o.get("op")
        if op == "compensate":
            cards.append({"title": "Compensation", "param": "each file's spillover matrix" if o.get("matrix", "file") == "file"
                          else "the experiment's matrix", "icon": "blend", "tool": "flow_compensate", "edit": None})
        elif op == "gate":
            rules = o.get("rules") or []
            parts, edit = [], None
            for r in rules:
                th = r.get("threshold", "auto")
                det = detector(r["channel"])
                if th == "auto" or isinstance(th, dict):
                    got = {s: store.get(f"flow/{clean_id_part(s)}/gate/{clean_id_part(o['name'])}/{clean_id_part(det)}").value
                           for s in (o.get("samples") or []) if store and store.get(
                               f"flow/{clean_id_part(s)}/gate/{clean_id_part(o['name'])}/{clean_id_part(det)}")}
                    uniq = sorted({round(v, 6) for v in got.values()})
                    th = uniq[0] if len(uniq) == 1 else (got or th)
                if isinstance(th, dict):
                    parts.append(f"{r['channel']} {r.get('op', '>')} per sample")
                else:
                    parts.append(f"{r['channel']} {r.get('op', '>')} {_thr_text(th)}")
                if len(rules) == 1:
                    edit = {"kind": "threshold", "gate": o["name"], "channel": r["channel"], "op": r.get("op", ">"),
                            "value": th if isinstance(th, (int, float)) else None,
                            "per_sample": th if isinstance(th, dict) else None}
            cards.append({"title": o["name"], "subtitle": f"inside {o.get('parent', 'root') if o.get('parent') != 'root' else 'all events'}",
                          "param": " and ".join(parts), "icon": "chart-scatter", "tool": "flow_gate", "edit": edit,
                          "thumb": thumb(f"flow/fig/hist/{detector(rules[0]['channel'])}/{o.get('parent', 'root')}")
                          if rules else None})
        elif op == "gate_2d":
            cards.append({"title": o["name"], "subtitle": f"inside {o.get('parent') if o.get('parent') != 'root' else 'all events'}",
                          "param": f"{o['x']} vs {o['y']}", "icon": "scan", "tool": "flow_gate_2d",
                          "edit": {"kind": "polygon", "gate": o["name"]},
                          "thumb": thumb(f"flow/fig/scatter/{o['x']}_vs_{o['y']}/{o.get('parent', 'root')}")})
        elif op == "combine":
            cards.append({"title": o["name"], "param": " + ".join(o.get("include") or [])
                          + (f" − {' − '.join(o['exclude'])}" if o.get("exclude") else ""), "icon": "layers",
                          "tool": "flow_combine", "edit": None})
        elif op == "metric":
            num = o["numerator"] if isinstance(o["numerator"], str) else " + ".join(o["numerator"])
            den = o["denominator"] if isinstance(o["denominator"], str) else " + ".join(o["denominator"])
            cards.append({"title": f"% of {den}", "param": f"{num} as % of {den}", "icon": "percent",
                          "tool": "flow_metric", "edit": None})
    for name, p in (rec.get("plates") or {}).items():
        dil = p.get("dilution")
        if isinstance(dil, dict):
            u = sorted({v for k, v in dil.items() if not str(k).upper().startswith(("STD", "BLANK"))})
            dil = u[0] if len(u) == 1 else "per sample"
        cards.append({"title": "Standard curve", "subtitle": f"plate {name}",
                      "param": f"4PL fit · dilution {dil:g}" if isinstance(dil, (int, float)) else f"4PL fit · dilution {dil}", "icon": "spline", "tool": "elisa_analyze",
                      "edit": None, "thumb": thumb(f"elisa/{clean_id_part(name)}/fig/curve")})
    adjustable = {"platereader", "qpcr", "ihc", "westernblot", "calcium"}
    for assay, rr in (rec.get("assays") or {}).items():
        afigs = [a.id for a in figs if a.id.split("/")[0] in (assay, {"platereader": "plate", "westernblot": "wb"}.get(assay, assay))]
        for o in rr.get("ops") or []:
            args = {k: v for k, v in o.items() if k not in ("op", "files", "images", "samples", "groups") and v not in (None, [], {}, "")}
            key = next((f"{k} {v}" for k, v in args.items() if isinstance(v, (str, int, float)) and k not in ("version",)), "")
            if isinstance(args.get("reference_genes"), list):
                key = "reference " + ", ".join(args["reference_genes"])
            free = next((f for f in afigs if f not in used), None)
            cards.append({"title": o["op"].replace("_", " ").capitalize(), "subtitle": assay, "param": str(key)[:60],
                          "icon": {"qpcr": "dna", "platereader": "grid-3x3", "westernblot": "scan-line",
                                   "ihc": "microscope", "scrna": "blend"}.get(assay, "flask-conical"), "tool": o["op"],
                          "edit": {"kind": "adjust"} if assay in adjustable else None,
                          "thumb": thumb(free) if free and o["op"] not in ("load",) else None})
    for s in rec.get("custom_steps") or []:          # custom steps (custom_step.py): a "custom" badge and their code
        outs = s.get("outputs") or []
        fig = next((o for o in outs if store and store.get(o) is not None and store.get(o).kind == "figure"), None)
        n_val = sum(1 for o in outs if store and store.get(o) is not None and store.get(o).kind == "number")
        short = re.split(r"\s\(|:\s|\.\s", s.get("purpose") or "", maxsplit=1)[0]
        cards.append({"title": s.get("name"), "subtitle": "custom step",
                      "param": short if len(short) <= 60 else short[:57].rsplit(" ", 1)[0] + "…",
                      "icon": "code", "tool": "custom_step", "edit": None, "thumb": thumb(fig) if fig else None,
                      "custom": {"name": s.get("name"), "sha256": (s.get("custom") or {}).get("sha256"),
                                 "reviewed": s.get("reviewed"), "outputs": len(outs), "values": n_val}})
    for st in (store and _stats_cards(store)) or []:
        cards.append(st)
    for i, c in enumerate(cards, 1):
        c["n"] = i
        c.setdefault("thumb", None)
        c.setdefault("subtitle", "")
    if store is not None:
        _step_summaries(run_dir, rec, store, cards)
    return cards


def _step_summaries(run_dir, rec, store, cards):
    """A small summary of what a step found, for steps that drew no figure (a combined population, a metric, the
    test): the stored per-sample values in the samples' figure colours, or the p-value."""
    from . import figspec
    try:
        colors = figspec.sample_colors(run_dir)["colors"]
    except Exception:  # noqa: BLE001 - an older run: the summary goes without colours
        colors = {}
    excluded = set(rec.get("excluded") or {})

    def values(pattern):
        rx = re.compile(pattern)
        out = []
        for a in store.items.values():
            m = rx.match(a.id)
            if m and a.kind == "number" and a.value == a.value and m.group(1) not in excluded:
                out.append({"sample": m.group(1), "value": float(a.value), "color": colors.get(m.group(1))})
        return sorted(out, key=lambda x: x["sample"])
    for c in cards:
        if c.get("thumb"):
            continue
        tool = c.get("tool")
        got, label = [], ""
        if tool in ("flow_combine", "flow_gate", "flow_gate_2d"):
            got = values(rf"^flow/([^/]+)/{re.escape(clean_id_part(c['title']))}/pct_of_parent$")
            op = next((o for o in ((rec.get("flow") or {}).get("ops") or []) if o.get("name") == c["title"]), {})
            parent = op.get("parent")
            if parent is None and len(op.get("include") or []) == 1:
                parent = op["include"][0]
            label = f"{c['title']} · % of {'all events' if parent == 'root' else (parent or 'parent')}"
        elif tool == "flow_metric":
            name = next((o.get("name") for o in ((rec.get("flow") or {}).get("ops") or [])
                         if o.get("op") == "metric" and f"% of {o.get('denominator')}" == c["title"]), None)
            if name:
                got = values(rf"^flow/metric/{re.escape(clean_id_part(name))}/([^/]+)$")
                label = c.get("param") or c["title"]
        elif tool == "compare_groups":
            p = store.get(f"stats/{c.get('subtitle')}/p")
            if p is not None and p.kind == "number" and p.value == p.value:
                c["summary"] = {"kind": "p", "text": "p < 0.001" if p.value < 0.001 else f"p = {p.value:.2g}",
                                "label": str(c.get("param") or "")}
            continue
        if got:
            lo, hi = min(x["value"] for x in got), max(x["value"] for x in got)
            c["summary"] = {"kind": "values", "unit": "%", "label": label, "values": got, "lo": lo, "hi": hi,
                            "text": f"{lo:.0f}%" if round(lo) == round(hi) else f"{lo:.0f}–{hi:.0f}%"}


def _stats_cards(store):
    out = []
    for a in store.items.values():
        m = re.match(r"^stats/([^/]+)/test$", a.id)
        if a.kind == "text" and m:
            out.append({"title": "Statistics", "subtitle": m.group(1), "param": str(a.value), "icon": "sigma",
                        "tool": "compare_groups", "edit": {"kind": "statistics"}})
    return out


# ------------------------------------------------------------------ Raw data previews (§3.1)
ROWS = "ABCDEFGHIJKLMNOP"


def raw_files(data_dir, exclude=(), limit=500):
    """The files of the Raw data stage: the data folder's own files (datafiles.data_files: no earlier analyses'
    outputs, no hidden or nested experiment folders), named by their path in the folder, with what each looks like."""
    from .datafiles import data_files
    from .detect import sniff
    d = Path(data_dir)
    out = []
    for f in data_files(d, exclude=exclude)[:limit]:
        s = sniff(f) or {}
        out.append({"name": str(f.relative_to(d)), "bytes": f.stat().st_size, "assay": s.get("assay"),
                    "kind": s.get("kind"), "why": s.get("why"), "issue": s.get("issue"),
                    **{k: s[k] for k in ("events", "channels", "stains", "cells", "samples", "panel", "timeseries", "zstack",
                                         "format", "shape") if k in s}})
    return out


def plate_map(data_dir):
    """The plate layout from the data folder: a grid file (row letters down, column numbers across) or a long file
    (well, role, name)."""
    d = Path(data_dir)
    cands = sorted([p for p in d.glob("*.csv") if "layout" in p.name.lower() or "map" in p.name.lower()])
    for p in cands:
        try:
            rows = list(csv.reader(io.StringIO(p.read_text(errors="replace"))))
        except OSError:
            continue
        if not rows:
            continue
        head = [h.strip().lower() for h in rows[0]]
        wells = {}
        if "well" in head:
            iw = head.index("well")
            iname = next((head.index(k) for k in ("name", "sample", "compound", "content") if k in head), None)
            irole = head.index("role") if "role" in head else None
            for r in rows[1:]:
                if len(r) > iw and re.match(r"^[A-P]\d{1,2}$", r[iw].strip()):
                    w = r[iw].strip()
                    wells[w] = {"name": (r[iname].strip() if iname is not None and len(r) > iname else ""),
                                "role": (r[irole].strip() if irole is not None and len(r) > irole else "")}
        elif len(rows) > 1 and rows[1] and rows[1][0].strip()[:1] in ROWS:
            cols = [c.strip() for c in rows[0][1:]]
            for r in rows[1:]:
                if not r or not r[0].strip():
                    continue
                for c, v in zip(cols, r[1:]):
                    if v.strip():
                        wells[f"{r[0].strip()}{c}"] = {"name": v.strip(), "role": _role(v.strip())}
        if wells:
            nr = max(ROWS.index(w[0]) for w in wells) + 1
            nc = max(int(w[1:]) for w in wells)
            nr, nc = (16, 24) if nr > 8 or nc > 12 else (8, 12)
            return {"rows": list(ROWS[:nr]), "cols": list(range(1, nc + 1)), "wells": wells, "source": p.name}
    return None


def _role(name):
    n = name.upper()
    if n.startswith("STD"):
        return "standard"
    if n.startswith("BLANK") or n == "BLK":
        return "blank"
    if n.startswith("NTC"):
        return "ntc"
    return "sample"


def ct_table(data_dir, limit=24):
    """The first rows of a qPCR results export (sample, target, Ct)."""
    for p in sorted(Path(data_dir).iterdir()):
        if p.suffix.lower() not in (".csv", ".txt", ".tsv") or p.name.startswith("."):
            continue
        lines = [ln for ln in p.read_text(errors="replace").splitlines() if ln.strip() and not ln.startswith(("*", "["))]
        if not lines:
            continue
        delim = "\t" if lines[0].count("\t") > lines[0].count(",") else ","
        rows = list(csv.reader(lines, delimiter=delim))
        head = [h.strip().lower() for h in rows[0]]
        ict = next((i for i, h in enumerate(head) if h in ("ct", "cq", "cт", "c_t", "crt", "ct mean") or h == "cq mean"), None)
        isam = next((i for i, h in enumerate(head) if h in ("sample name", "sample", "sample_name")), None)
        itar = next((i for i, h in enumerate(head) if h in ("target name", "target", "gene", "detector")), None)
        iwell = next((head.index(k) for k in ("well position", "pos", "well") if k in head), None)
        if ict is None or isam is None:
            continue
        out = []
        for r in rows[1:limit + 1]:
            get = lambda i: (r[i].strip() if i is not None and len(r) > i else "")  # noqa: E731
            out.append({"well": get(iwell), "sample": get(isam), "target": get(itar), "ct": get(ict)})
        return {"file": p.name, "rows": out, "n_rows": len(rows) - 1}
    return None


def preview(data_dir, assay):
    if not data_dir or not Path(data_dir).is_dir():
        return {"kind": None}
    if assay in ("elisa", "platereader", "plate"):
        pm = plate_map(data_dir)
        if pm:
            return {"kind": "plate", "plate": pm}
    if assay == "qpcr":
        ct = ct_table(data_dir)
        if ct:
            return {"kind": "ct", "ct": ct}
    if assay == "flow":
        return {"kind": "flow"}
    return {"kind": None}
