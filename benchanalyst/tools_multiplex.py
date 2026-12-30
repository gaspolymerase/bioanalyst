"""Agent tools for multiplex immunoassays (Luminex xPONENT, Bio-Plex, MSD, LEGENDplex), registered with @tool.

The session lives in ws.assays["multiplex"]. Results are stored artifacts cited as [[id]]: per plate and analyte
mplex/<plate>/<analyte>/lloq, uloq, fit/model, fit/r2, standards, curve; per sample mplex/<analyte>/<sample>/conc (in
range) or .../status (<LLOQ, >ULOQ, not quantified, excluded). Findings each tool raises go to the workspace with
their keys; the session recomputes them from its state, so an analyte excluded later drops its own findings.
"""

import json

import pandas as pd

from . import stats as stats_mod
from .artifacts import clean_id_part
from .assays.multiplex import (FORMATS, MODELS, MultiplexError, MultiplexSession, analyte_id, detect_format,
                               norm_analyte, sheet_says_legendplex)
from .tools import INTERACTIVE_TOOLS, ToolError, tool
from .study_replay import recorded  # each call kept in the recipe, replayed by reproduce.py


def _sess(ws, create=False) -> MultiplexSession:
    s = ws.assays.get("multiplex")
    if s is None:
        if not create:
            raise ToolError("call multiplex_load first")
        s = MultiplexSession(ws.store, resolve=ws.data_path)
        ws.assays["multiplex"] = s
    return s


def _sync(ws, s):
    """The workspace's multiplex findings made equal to the session's current ones; returns those not seen before."""
    now = {ws.findings.key(f): f for f in s.findings}
    before = {ws.findings.key(f): f.message for f in ws.findings.items if f.code.startswith("multiplex.")}
    ws.findings.items = [f for f in ws.findings.items if not f.code.startswith("multiplex.")
                         or ws.findings.key(f) in now]
    ws.findings.extend(s.findings)
    return [f.to_dict() | {"key": k} for k, f in now.items() if before.get(k) != f.message]


def _run(ws, fn, *a, **kw):
    s = _sess(ws)
    try:
        res = fn(*a, **kw)
    except MultiplexError as e:
        raise ToolError(str(e)) from e
    new = _sync(ws, s)
    if isinstance(res, dict):
        res["findings"] = new
    return res


def _default_files(ws):
    """Every multiplex export in the folder, or (when the sheet calls it LEGENDplex) every FCS file."""
    from .tabular import rows as read_rows
    names = ws.file_names()
    fcs = [n for n in names if n.lower().endswith(".fcs")]
    if fcs and (sheet_says_legendplex(ws.sheet_text) or not [n for n in names if not n.lower().endswith((".fcs", ".md"))]):
        return fcs
    out = []
    for n in names:
        p = ws.data_dir / n
        if p.suffix.lower() not in (".csv", ".txt", ".tsv", ".xlsx"):
            continue
        try:
            if p.suffix.lower() == ".xlsx":
                from .assays.multiplex import _sheets
                ok = any(detect_format(rs) for _, rs in _sheets(p))
            else:
                ok = detect_format(read_rows(p, limit=4000)) is not None
        except Exception:  # noqa: BLE001
            ok = False
        if ok:
            out.append(n)
    return out


@tool("Load a multiplex immunoassay plate: a Luminex xPONENT output CSV, a Bio-Plex Manager export (.xlsx/.csv), an MSD "
      "Discovery Workbench export (.txt/.csv), a long table (well, sample, analyte, MFI, bead count), or LEGENDplex FCS "
      "files (one per well). The format is recognised from the contents (format='auto'). Standards: taken from the file "
      "when it has expected concentrations (a standard whose value there is off its analyte's dilution series by a power "
      "of ten, a lost decimal point, is corrected per analyte and reported: do not override the file's standards for "
      "that); otherwise give standards_file (label,conc or label + one column per "
      "analyte), standards ({label: conc} or {analyte: {label: conc}}) or serial ({\"top\": 10000 or {analyte: top}, "
      "\"factor\": 4, \"levels\": [\"S1\", \"S2\", ...] from the highest, \"zero\": [\"S0\"]}). LEGENDplex: panel={bead "
      "ID: analyte} from the kit insert (e.g. {\"A4\": \"IL-5\", \"B2\": \"IFN-g\"}), layout_file mapping files to samples "
      "(columns file,sample); beads A/B are separated on FSC/SSC and bead IDs on the classification channel (APC), the "
      "reporter (PE) median per bead ID is the MFI. dilution: the sample dilution from the sheet (replaces the file's); "
      "analytes: the sheet's analyte names, checked against the file (multiplex.analyte_name_mismatch). Returns per plate "
      "the analytes, samples, standard levels, blank wells and bead counts, with findings (low bead counts per region).",
      {"files": {"type": "array", "items": {"type": "string"},
                 "description": "export file(s), or the FCS files for LEGENDplex (default: every multiplex export)"},
       "name": {"type": "string", "description": "plate name in artifact IDs (default: file stem)"},
       "format": {"type": "string", "enum": list(FORMATS)},
       "layout_file": {"type": "string", "description": "plate map: well,sample (or a 96-well label grid); LEGENDplex: "
                       "file,sample"},
       "standards_file": {"type": "string"}, "standards": {"type": "object"}, "serial": {"type": "object"},
       "units": {"type": "string", "description": "concentration units (default from the file, else pg/mL)"},
       "dilution": {"type": "number", "description": "dilution factor of every sample"},
       "dilutions": {"type": "object", "description": "{sample: factor}, overrides dilution"},
       "analytes": {"type": "array", "items": {"type": "string"}, "description": "the sheet's analyte names"},
       "panel": {"type": "object", "description": "LEGENDplex {bead ID: analyte}"},
       "channels": {"type": "object", "description": "LEGENDplex detector names {fsc, ssc, classify, reporter} when "
                    "they cannot be found from the file"},
       "min_beads": {"type": "number", "description": "flag wells with fewer beads per region (default 50; Luminex "
                     "practice is often 35-50)"}})
def multiplex_load(ws, files=None, name=None, format="auto", layout_file=None, standards_file=None, standards=None,
                   serial=None, units=None, dilution=None, dilutions=None, analytes=None, panel=None, channels=None,
                   min_beads=None):
    files = files or _default_files(ws)
    if not files:
        raise ToolError("no multiplex export found in the data folder; name the file(s) with files=[...]")
    s = _sess(ws, create=True)
    for f in files:
        ws.data_path(f)
    return _run(ws, s.load, files, name=name, fmt=format, layout_file=layout_file, standards_file=standards_file,
                standards=standards, serial=serial, units=units, dilution=dilution, dilutions=dilutions,
                analytes=analytes, panel=panel, channels=channels, min_beads=min_beads)


@tool("Fit every analyte's standard curve and quantify the samples (all loaded plates, or one). Per analyte: the mean "
      "blank MFI is subtracted; standards whose MFI falls between consecutive concentrations (swapped or mislabelled) "
      "refuse that analyte only (multiplex.standards_not_monotonic, block); a fall at the top standards is a hook effect "
      "(those standards are left out, multiplex.hook_effect). 4PL and 5PL are fitted with 1/y^2 weights; model='auto' "
      "takes the 5PL only when an F test says it fits better (p < 0.05, >= 6 levels) and states the rule. The "
      "quantifiable range is the longest run of standards with 70-130% recovery and replicate CV <= 20%; samples in "
      "range get conc x dilution, the others '<LLOQ'/'>ULOQ' text (never extrapolated). Stored as "
      "mplex/<plate>/<analyte>/... and mplex/<analyte>/<sample>/conc (or /status). exclude_analytes leaves analytes out "
      "(e.g. a failed bead region), models={analyte: '4pl'|'5pl'} fixes a model, exclude_wells=[\"A3\"] drops wells.",
      {"plate": {"type": "string"}, "model": {"type": "string", "enum": list(MODELS)},
       "models": {"type": "object", "description": "{analyte: model}"},
       "exclude_analytes": {"type": "array", "items": {"type": "string"}},
       "include_analytes": {"type": "array", "items": {"type": "string"}, "description": "put excluded ones back"},
       "exclude_wells": {"type": ["array", "object"], "description": "[\"A3\"] or {plate: [wells]}"},
       "min_beads": {"type": "number"}})
def multiplex_analyze(ws, plate=None, model="auto", models=None, exclude_analytes=None, include_analytes=None,
                      exclude_wells=None, min_beads=None):
    s = _sess(ws)
    return _run(ws, s.analyze, plates=[plate] if plate else None, model=model, models=models,
                exclude_analytes=exclude_analytes, include_analytes=include_analytes, exclude_wells=exclude_wells,
                min_beads=min_beads)


LONG_FIELDS = ["plate", "sample", "kind", "analyte", "conc", "status", "conc_text", "units", "dilution", "net_mfi",
               "cv_pct", "beads_min", "low_beads", "wells", "vendor_conc"]
# fields every row also offers (not written by default): well = the first of the replicate wells
ANALYTE_FIELDS = ["plate", "analyte", "status", "reason", "model", "rule", "r2_log_mfi", "lloq", "uloq", "units",
                  "blank_mfi", "n_samples", "n_in_range", "n_below_lloq", "n_above_uloq", "median_beads",
                  "low_bead_wells", "standards_out_of_spec", "hook"]
STANDARD_FIELDS = ["plate", "analyte", "label", "conc", "n", "mean_net_mfi", "cv_pct", "conc_cv_pct", "back_calc",
                   "recovery_pct", "in_range", "hook", "wells"]
ALIASES = {"concentration": "conc", "value": "conc", "mfi": "net_mfi", "beads": "beads_min", "cv": "cv_pct",
           "recovery": "recovery_pct", "name": "sample", "sample_id": "sample", "cytokine": "analyte"}
STANDARD_ALIASES = {**ALIASES, "standard": "label", "level": "label", "sample": "label", "conc_nominal": "conc",
                    "nominal": "conc", "nominal_conc": "conc", "expected": "conc", "expected_conc": "conc",
                    "back_calculated": "back_calc", "value": "back_calc", "concentration": "conc"}


@tool("Write multiplex results to a CSV. what='long' (one row per sample and analyte: conc, status, conc_text such as "
      "'<3.2', units, dilution, net_mfi, cv_pct, beads_min, low_beads), 'wide' (one row per sample, a column per "
      "analyte: the concentration, or its <LLOQ/>ULOQ text), 'analytes' (one row per analyte: model, rule, R^2, LLOQ, "
      "ULOQ, counts per status) or 'standards' (each standard: label, nominal conc, back_calc, recovery_pct). 'long' "
      "and 'standards' rows have wells ('A3;A4') and well (the first of them). columns: output columns in order, each "
      "a field (case-insensitive) or {output name: field}, with reshaping 'field|first', |last, |count, |round:N, "
      "|mul:X, |map:a=b;c=d (relabel) or "
      "{\"col\": \"const:X\"}, e.g. [\"sample\", \"analyte\", {\"concentration\": \"conc|round:2\"}, \"status\"]. "
      "Excluded samples keep their row with status 'excluded'. Controls are left out of 'long' and 'wide' unless "
      "controls=true.",
      {"filename": {"type": "string"}, "what": {"type": "string", "enum": ["long", "wide", "analytes", "standards"]},
       "plate": {"type": "string"},
       "columns": {"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "object"}]},
                   "description": "fields, {output: field} objects, 'field|first', |round:N, const:X"},
       "controls": {"type": "boolean"}}, ["filename"])
def multiplex_write_table(ws, filename, what="long", plate=None, columns=None, controls=False):
    s = _sess(ws)
    if not s.results:
        raise ToolError("run multiplex_analyze first")
    plates = [clean_id_part(plate)] if plate else list(s.results)
    if what in ("long", "wide"):
        rows = [dict(r) for pn in plates for o in s.results[pn].values() for r in o["samples"]
                if controls or r["kind"] == "sample"]
        for r in rows:
            r["well"] = str(r.get("wells") or "").split(";")[0] or None
            if r["sample"] in ws.excluded:
                r.update(conc=None, conc_text="", status="excluded", note="excluded: " + ws.excluded[r["sample"]])
        if what == "long":
            fields = LONG_FIELDS + (["note"] if any("note" in r for r in rows) else [])
            df = _columns(pd.DataFrame(rows), fields, columns)
        else:
            long = pd.DataFrame(rows)
            v = [c if st == "ok" else (txt or st) for c, st, txt in zip(long["conc"], long["status"], long["conc_text"])]
            wide = (pd.DataFrame({"plate": long["plate"], "sample": long["sample"], "analyte": long["analyte"], "v": v})
                    .groupby(["plate", "sample", "analyte"], sort=False)["v"].first().unstack("analyte"))
            wide = wide[list(dict.fromkeys(long["analyte"]))].reset_index()
            wide.columns.name = None
            if len(plates) == 1 and not (columns and any("plate" in (c if isinstance(c, str) else c.values())
                                                         for c in columns)):
                wide = wide.drop(columns="plate")
            df = _columns(wide, list(wide.columns), columns)
    elif what == "analytes":
        df = _columns(pd.DataFrame([s._analyte_row(o) for pn in plates for o in s.results[pn].values()]),
                      ANALYTE_FIELDS, columns)
    elif what == "standards":
        rows = []
        for pn in plates:
            for a, o in s.results[pn].items():
                for r in o["levels"]:
                    rows.append({"plate": pn, "analyte": a, "label": r["label"], "conc": r["conc"], "n": len(r["mfi"]),
                                 "mean_net_mfi": r["mean_net"], "cv_pct": r["cv_pct"],
                                 "conc_cv_pct": r.get("conc_cv_pct"), "back_calc": r.get("back_calc"),
                                 "recovery_pct": r.get("recovery_pct"), "in_range": r.get("in_range", False),
                                 "hook": r["hook"], "wells": ";".join(r["wells"]),
                                 "well": r["wells"][0] if r["wells"] else None})
        df = _columns(pd.DataFrame(rows), STANDARD_FIELDS, columns, STANDARD_ALIASES)
    else:
        raise ToolError("what is 'long', 'wide', 'analytes' or 'standards'")
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    head = df.head(12).astype(object).where(df.head(12).notna(), None)
    return {"wrote": p.name, "rows": len(df), "columns": list(df.columns), "rows_preview": head.to_dict("records")}


def _columns(df, fields, columns, aliases=ALIASES):
    from .tablecols import ColumnError, select_columns
    try:
        return select_columns(df, fields, columns, aliases=aliases)
    except ColumnError as e:
        raise ToolError(str(e)) from e


@tool("Compare each analyte's concentration between groups with compare_groups (after record_conditions): one test per "
      "analyte on mplex/<analyte>/{sample}/conc, stored as stats/mplex_<analyte>/... Analytes that were refused or "
      "excluded are skipped, and so are analytes with most samples outside the range (a test on the in-range samples "
      "only would be biased), unless include_out_of_range=true. Samples stored as <LLOQ/>ULOQ are handled by censored "
      "(default rank: a rank-based test with them tied at the bottom/top). The p-values are adjusted across the "
      "analytes tested (correction: bh, the default, or holm), stored as stats/mplex_<analyte>/p_adj. transform "
      "log10 (or log) is usual for concentrations.",
      {"group_field": {"type": "string"}, "design": {"type": "string", "enum": list(stats_mod.DESIGNS)},
       "analytes": {"type": "array", "items": {"type": "string"}, "description": "default: every quantified analyte"},
       "order": {"type": "array", "items": {"type": "string"}, "description": "reference group first"},
       "subject_field": {"type": "string"}, "include_out_of_range": {"type": "boolean"},
       "transform": {"type": "string", "enum": list(stats_mod.TRANSFORMS)},
       "censored": {"type": "string", "enum": list(stats_mod.CENSOR_METHODS)},
       "correction": {"type": "string", "enum": ["bh", "holm", "none"],
                      "description": "adjustment across analytes: bh (false discovery rate, default), holm "
                                     "(family-wise), none (each analyte is a separate question fixed in advance)"}},
      ["group_field", "design"])
@recorded
def multiplex_compare_groups(ws, group_field, design, analytes=None, order=None, subject_field=None,
                             include_out_of_range=False, transform=None, censored=None, correction="bh"):
    from .assays.multiplex import OUT_OF_RANGE_FRAC
    from .tools_study import compare_groups
    s = _sess(ws)
    if not s.results:
        raise ToolError("run multiplex_analyze first")
    cp = getattr(ws, "checkpoint", None)          # the test the scientist confirmed at the Plan checkpoint wins
    confirmed = ((getattr(cp, "plan", None) or {}).get("statistics") or {}).get("design") if cp is not None else None
    if confirmed:
        design, group_field = confirmed, "group"
        subject_field = "subject" if confirmed == "paired" else subject_field
    want = {norm_analyte(a) for a in analytes} if analytes else None
    done, skipped = [], []
    seen = set()
    for pn, res in s.results.items():
        for a, o in res.items():
            k = norm_analyte(a)
            if (want is not None and k not in want) or k in seen:
                continue
            seen.add(k)
            if o["status"] != "quantified":
                skipped.append({"analyte": a, "why": o["status"] + (f": {o['reason']}" if o["reason"] else "")})
                continue
            ns = o.get("n_samples") or 0
            out_n = ns - (o.get("counts") or {}).get("ok", 0)
            if ns and out_n / ns >= OUT_OF_RANGE_FRAC and not include_out_of_range:
                skipped.append({"analyte": a, "why": f"{out_n} of {ns} samples outside the quantifiable range"})
                continue
            name = f"mplex_{analyte_id(a)}"
            try:
                r = compare_groups(ws, name=name, value_id=f"mplex/{analyte_id(a)}/{{sample}}/conc",
                                   group_field=group_field, design=design, subject_field=subject_field, order=order,
                                   transform=transform, censored=censored)
            except ToolError as e:
                skipped.append({"analyte": a, "why": str(e)})
                continue
            done.append({"analyte": a, "test": r.get("test"), "p": r.get("p"), "n": r.get("n"),
                         "means": r.get("means"), "ids": {"p": f"stats/{name}/p", "test": f"stats/{name}/test"},
                         "no_value_for": r.get("no_value_for"), "findings": r.get("findings")})
    if want is not None and not done and not skipped:
        raise ToolError(f"no analyte named {analytes}; analytes: {s.analytes()}")
    out = {"tested": done, "skipped": skipped}
    fam = [d for d in done if d.get("p") is not None and ws.store.get(d["ids"]["p"]) is not None]
    if correction not in ("bh", "holm", "none"):
        raise ToolError("correction must be bh, holm or none")
    if correction != "none" and fam:
        from . import stats_audit
        method = {"bh": "Benjamini-Hochberg (false discovery rate)", "holm": "Holm (family-wise error)"}[correction]
        adj = stats_mod.p_adjust([d["p"] for d in fam], correction)
        for d, pa in zip(fam, adj):
            pid = d["ids"]["p"].rsplit("/", 1)[0] + "/p_adj"
            ws.store.number(pid, pa, "", f"{method}-adjusted p across the {len(fam)} analytes tested ({d['analyte']})",
                            {"tool": "multiplex_compare_groups", "method": correction,
                             "family": [x["ids"]["p"] for x in fam]})
            d["p_adj"], d["ids"]["p_adj"] = pa, pid
        stats_audit.mark_corrected(ws, [d["ids"]["p"] for d in fam], correction)
        out["correction"] = f"{method} across {len(fam)} analytes; cite p_adj"
    elif fam:
        out["correction"] = "none: each analyte's p is unadjusted; say why in the report"
    return out


# ------------------------------------------------------------- the scientist's review
@tool("Pause for the scientist to check the multiplex standard curves (only when someone is there to answer). Shows "
      "each analyte's standards with recovery, the fitted curve, the quantifiable range, the model and its rule, and "
      "flags (hook, low beads, high blank, standards out of order). The scientist accepts or excludes analytes and may "
      "change a curve model; the analysis is redone with their choices and the new values are returned: cite those. "
      "Call it after multiplex_analyze, before writing tables and the report.",
      {"note": {"type": "string", "description": "one or two sentences for the scientist: what to look at"}})
def review_multiplex(ws, note=None):
    from .tools_review import NO_REVIEWER, _ask
    s = _sess(ws)
    if not s.results:
        raise ToolError("nothing to review: run multiplex_analyze first")
    request = s.review_payload()
    if note:
        request["note"] = note
    request, response = _ask(ws, request)
    if response is None:
        return {"decision": None, "instruction": NO_REVIEWER}
    out = {"decision": response["decision"], "comment": response.get("comment")}
    if response["decision"] == "adjust":
        try:
            res, applied = s.apply_review(response)
        except MultiplexError as e:
            raise ToolError(f"could not apply the review: {e}") from e
        new = _sync(ws, s)
        ws.reviews[-1]["applied"] = applied
        (ws.out_dir / "reviews.json").write_text(json.dumps(ws.reviews, indent=1, default=str))
        out.update({"applied": applied, "results": res, "findings": new,
                    "instruction": ("Applied as the scientist decided: the analysis was redone and every stored number "
                                    "reflects it. Use these values; say in the report which analytes the scientist "
                                    "excluded or which models they changed." if applied else
                                    "Nothing changed (the answer matched the current analysis).")})
    elif response["decision"] == "reject":
        out["instruction"] = "Rejected: read the comment, redo what it points to, and call review_multiplex again."
    else:
        out["instruction"] = "Approved. Continue."
    return out


INTERACTIVE_TOOLS.add("review_multiplex")


# ------------------------------------------- new versions of a finished run (revise.regate, no model)
def review_changes(response):
    """A review_multiplex answer as regate changes."""
    exc = response.get("exclude_analytes") or []
    inc = response.get("include_analytes") or []
    if isinstance(exc, dict):
        exc = [a for v in exc.values() for a in v]
    if isinstance(inc, dict):
        inc = [a for v in inc.values() for a in v]
    models = {k: v for k, v in (response.get("models") or {}).items() if v in MODELS}
    if not exc and not inc and not models:
        return []
    return [{"kind": "multiplex_analytes", "exclude": sorted(exc), "include": sorted(inc), "models": models}]


def multiplex_change_hook(ws, name, args, changes):
    """revise.CHANGE_HOOKS entry: the scientist's analyte choices put into a recorded multiplex_analyze call."""
    if name != "multiplex_analyze":
        return None
    from .revise import _change_key
    mine = [c for c in changes if c.get("kind") == "multiplex_analytes"]
    if not mine:
        return None
    new = dict(args)
    exc = {norm_analyte(a): a for a in new.get("exclude_analytes") or []}
    inc = {norm_analyte(a): a for a in new.get("include_analytes") or []}
    models = dict(new.get("models") or {})
    for c in mine:
        for a in c.get("exclude") or []:
            exc[norm_analyte(a)] = a
            inc.pop(norm_analyte(a), None)
        for a in c.get("include") or []:
            inc[norm_analyte(a)] = a
            exc.pop(norm_analyte(a), None)
        models.update(c.get("models") or {})
    new["exclude_analytes"] = sorted(exc.values()) or None
    new["include_analytes"] = sorted(inc.values()) or None
    new["models"] = models or None
    return {k: v for k, v in new.items() if v is not None}, {_change_key(c) for c in mine}


def _change_line(c):
    parts = []
    if c.get("exclude"):
        parts.append("analytes excluded: " + ", ".join(c["exclude"]))
    if c.get("include"):
        parts.append("analytes put back: " + ", ".join(c["include"]))
    if c.get("models"):
        parts.append("models: " + ", ".join(f"{k} {v}" for k, v in c["models"].items()))
    return "multiplex: " + ("; ".join(parts) or "no change")


def _register_with_revise():
    """Register the change hook, its text and the review tool with revise (see tools_platereader)."""
    import sys
    rev = sys.modules.get("benchanalyst.revise")
    if rev is not None and not hasattr(rev, "CHANGE_HOOKS"):
        return False
    from . import revise as rev
    if multiplex_change_hook not in rev.CHANGE_HOOKS:
        rev.CHANGE_HOOKS.append(multiplex_change_hook)
    rev.CHANGE_TEXT["multiplex_analytes"] = _change_line
    rev.SKIP_ON_REPLAY.add("review_multiplex")
    return True


_register_with_revise()
