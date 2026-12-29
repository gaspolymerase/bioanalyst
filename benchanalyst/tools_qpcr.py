"""qPCR tools for the agent. The session lives in ws.assays["qpcr"].

Order: qpcr_load (RDML or instrument exports; melt curves are checked here when the file has them) ->
qpcr_standard_curve (when the plate has a dilution series) -> qpcr_reference_stability (when there are
candidate reference genes) -> record_conditions -> qpcr_relative_expression (or qpcr_absolute_quantification)
-> review_qpcr (when someone is there) -> qpcr_write_table. Every number in a result is stored
(qpcr/<target>/<sample>/..., qpcr/<target>/group/<group>/..., qpcr/refs/...); the `ids` field of each result
gives the patterns to cite.

The review (review_qpcr) and a new version of a finished analysis (revise.regate) apply the same changes,
dicts with a "kind":
    {"kind": "qpcr_exclude_wells", "wells": {"B3": "pipetting error"}}     (the complete set; [] restores all)
    {"kind": "qpcr_reference_genes", "genes": ["GAPDH", "ACTB"]}
    {"kind": "qpcr_calibrator", "field": "treatment", "value": "vehicle"}  or {"kind": ..., "samples": ["C01"]}
    {"kind": "qpcr_method", "method": "livak" | "pfaffl" | "qbase" | "auto"}
    {"kind": "qpcr_efficiencies", "efficiencies": {"IL6": 92.5}}
    {"kind": "qpcr_wells", "wells": {"B3": {"sample": "KO2", "ct": 24.1, "omit": "bubble"}}}   (the well table,
        the complete set of edits; qpcrtable.js)
review_changes(response) turns a review response into that list.
"""

import copy

from . import revise
from .artifacts import clean_id_part
from .assays.qpcr import METHODS, QpcrError, QpcrSession, replay_ops
from .tools import INTERACTIVE_TOOLS, ToolError, tool

EXPORT_SUFFIXES = (".csv", ".tsv", ".txt", ".xlsx", ".xls", ".rdml", ".xml")
QPCR_KINDS = ("qpcr_exclude_wells", "qpcr_reference_genes", "qpcr_calibrator", "qpcr_method", "qpcr_efficiencies",
              "qpcr_wells")
LOAD_KINDS = ("qpcr_exclude_wells", "qpcr_wells")


def _sess(ws) -> QpcrSession:
    s = ws.assays.get("qpcr")
    if s is None:
        raise ToolError("call qpcr_load first")
    return s


def _run(ws, fn, *a, **kw):
    """Run a session op; push the findings it raised to the workspace and return them with keys."""
    s = _sess(ws)
    n0 = len(s.findings)
    try:
        res = fn(*a, **kw)
    except QpcrError as e:
        raise ToolError(str(e)) from e
    new = s.findings[n0:]
    ws.findings.extend(new)
    if isinstance(res, dict):
        res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in new]
    return res


def _guess_exports(ws):
    """Data files that look like qPCR data: results exports (a well column and a Ct/Cq column), RDML files, and
    curves-only exports (melt or amplification data) that go with them."""
    from .assays.qpcr_io import FormatError, read_file
    out, any_results = [], False
    for f in ws.file_names():
        if not f.lower().endswith(EXPORT_SUFFIXES):
            continue
        try:
            plates = read_file(ws.data_path(f))
        except (FormatError, ValueError, OSError, UnicodeDecodeError, KeyError):
            continue
        out.append(f)
        any_results = any_results or any(p.wells is not None for p in plates)
    return out if any_results else []


def _groups_from(ws, control_group, group_field, s):
    if control_group is None:
        return None, None
    if not ws.conditions:
        raise ToolError("record_conditions first (each sample's group), or give control_samples")
    control_group = str(control_group)
    if group_field is None:
        fields = sorted({k for c in ws.conditions.values() for k, v in c.items() if str(v) == control_group})
        if len(fields) != 1:
            raise ToolError(f"give group_field: control_group {control_group!r} is a value of "
                            f"{fields or 'no'} recorded field(s)")
        group_field = fields[0]
    groups = {smp: str(c[group_field]) for smp, c in ws.conditions.items() if group_field in c}
    if not groups:
        raise ToolError(f"no recorded sample has a {group_field!r} field")
    missing = [x for x in s.sample_names() if x not in groups and x not in ws.excluded]
    if missing:
        raise ToolError(f"samples {missing} have no {group_field!r} in the recorded conditions; record them "
                        "or exclude them")
    return groups, group_field


@tool("Load qPCR data: RDML (.rdml, v1.0-1.4), QuantStudio/ViiA7/StepOne exports (.xlsx or .txt: Results, "
      "Amplification Data, Melt Curve Raw Data), Bio-Rad CFX exports (Quantification Cq Results, Melt Curve Peak "
      "Results, Quantification Amplification Results, Melt Curve Derivative Results; give all files of a run), "
      "LightCycler 480 text, or any CSV with well and Ct/Cq columns ('Undetermined'/blank = not detected). "
      "Default: every data file that looks like one. plate_map: sample/target/task/quantity per well (per plate and "
      "well with a plate column) when the export "
      "lacks them. NTC wells (task NTC or sample NTC/H2O/water) are no-template controls; STANDARD wells with a "
      "quantity are the dilution series. Summarizes technical replicates per sample x target (mean Ct, SD); a set "
      "with SD > rep_sd_max is a finding that proposes the replicate furthest from the median as the outlier, but "
      "nothing is removed unless exclude_wells names it (only on the scientist's word). Checks NTCs, flags Ct > 35, "
      "and checks melt curves when the file has them (peaks, Tm, primer-dimers). Stored as "
      "qpcr/<target>/<sample>/ct_mean and ct_sd.",
      {"files": {"type": "array", "items": {"type": "string"}},
       "plate_map": {"type": "string", "description": "CSV with a well column and sample/target/task/quantity; a "
                     "plate column (plate name, file name or number) maps each plate's wells separately"},
       "ntc_samples": {"type": "array", "items": {"type": "string"},
                       "description": "sample names that are no-template controls, if not marked in the export"},
       "standards": {"type": "object", "additionalProperties": {"type": "number"},
                     "description": "{sample name: input quantity} for dilution-series samples the export does "
                                    "not mark as standards (from the sheet)"},
       "exclude_wells": {"type": "object", "additionalProperties": {"type": "string"},
                         "description": "{well: reason} wells the scientist decided to leave out (with several "
                                        "plates, wells are named <plate>:<well>)"},
       "rep_sd_max": {"type": "number", "description": "technical replicate SD limit in Ct (default 0.3)"},
       "irc_samples": {"type": "array", "items": {"type": "string"},
                       "description": "inter-run calibrator samples run on every plate (multi-plate experiments)"},
       "overrides": {"type": "object",
                     "description": "the scientist's edits of the well table, {well: {sample, target, task, quantity, "
                                    "ct, omit}}; only on the scientist's word (the well table editor)"}})
def qpcr_load(ws, files=None, plate_map=None, ntc_samples=None, standards=None, exclude_wells=None, rep_sd_max=None,
              irc_samples=None, overrides=None):
    names = files or _guess_exports(ws)
    if not names:
        raise ToolError(f"no qPCR results export (RDML, or a table with well and Ct/Cq columns) in the data "
                        f"directory; files are {ws.file_names()}")
    for n in names:
        ws.data_path(n)
    if plate_map:
        ws.data_path(plate_map)
        names = [n for n in names if n != plate_map]
    s = QpcrSession(ws.store)
    ws.assays["qpcr"] = s
    return _run(ws, s.load, names, ws.data_path, plate_map=plate_map, ntc_samples=ntc_samples,
                standards=standards, exclude_wells=exclude_wells, rep_sd_max=rep_sd_max, irc_samples=irc_samples,
                overrides=overrides or None)


@tool("Re-check the melt curves with other limits (qpcr_load already checked them with the defaults): per well "
      "the number of peaks and the main Tm; a secondary peak above secondary_ratio of the main one is a "
      "primer-dimer (Tm > 3 degC lower) or nonspecific product; a main Tm more than tm_tolerance degC from the "
      "target's median is a different product; a peak in an NTC is contamination (at the target's Tm) or "
      "primer-dimer. Stored as qpcr/melt_peaks and qpcr/<target>/melt/tm_median.",
      {"secondary_ratio": {"type": "number", "description": "default 0.2 (20% of the main peak)"},
       "tm_tolerance": {"type": "number", "description": "degC, default 1.5"}})
def qpcr_melt_curves(ws, secondary_ratio=0.2, tm_tolerance=1.5):
    return _run(ws, _sess(ws).melt_curves, secondary_ratio=secondary_ratio, tm_tolerance=tm_tolerance)


@tool("Fit a standard curve per target from the dilution-series wells: Ct = slope x log10(quantity) + "
      "intercept, amplification efficiency E = 10^(-1/slope) - 1 (100% = perfect doubling, slope -3.32) and R^2. "
      "Efficiency outside 90-110% or R^2 < 0.98 is flagged; then qpcr_relative_expression switches to the "
      "Pfaffl method with the measured efficiencies. Stored as qpcr/<target>/efficiency (%), slope, intercept, r2.",
      {"targets": {"type": "array", "items": {"type": "string"}, "description": "default: every target with standards"}})
def qpcr_standard_curve(ws, targets=None):
    return _run(ws, _sess(ws).standard_curve, targets=targets)


@tool("Absolute quantification: each unknown sample's quantity (copies, ng, ...) from its target's standard curve, "
      "with the limit of detection (lowest standard with >= 95% of replicates detected), the limit of "
      "quantification (lowest standard with back-calculated CV <= loq_cv_pct) and the dynamic range. Quantities "
      "below the LOD/LOQ or outside the standards are reported with that status, not as plain numbers. Stored as "
      "qpcr/<target>/<sample>/quantity and qpcr/<target>/{lod,loq,dynamic_range_log10}.",
      {"targets": {"type": "array", "items": {"type": "string"}},
       "unit": {"type": "string", "description": "unit of the standards' quantities, e.g. copies or ng"},
       "loq_cv_pct": {"type": "number", "description": "CV limit for the LOQ in % (default 35)"}})
def qpcr_absolute_quantification(ws, targets=None, unit=None, loq_cv_pct=35.0):
    return _run(ws, _sess(ws).absolute_quantification, targets=targets, unit=unit, loq_cv_pct=loq_cv_pct)


@tool("Reference gene stability (MIQE): geNorm gene stability M (lower = more stable; < 0.5 homogeneous, < 1.0 "
      "heterogeneous samples), stepwise ranking and pairwise variation V_n/n+1 (the number of reference genes "
      "needed is the smallest n with V < v_cutoff, default 0.15), and NormFinder stability with the groups of "
      "group_field (intra- and intergroup variation) and its best pair. genes: candidates (default: the genes the "
      "file marks as references, else every target). Stored as qpcr/refs/<gene>/genorm_M and normfinder.",
      {"genes": {"type": "array", "items": {"type": "string"}},
       "group_field": {"type": "string", "description": "recorded condition field for NormFinder's groups"},
       "v_cutoff": {"type": "number", "description": "geNorm V cutoff (default 0.15)"}})
def qpcr_reference_stability(ws, genes=None, group_field=None, v_cutoff=0.15):
    s = _sess(ws)
    groups = None
    if group_field:
        groups = {smp: str(c[group_field]) for smp, c in ws.conditions.items() if group_field in c}
        if not groups:
            raise ToolError(f"no recorded sample has a {group_field!r} field; record_conditions first")
    cur = (s.expr_params or {}).get("reference_genes")
    return _run(ws, s.reference_stability, genes=genes, groups=groups, v_cutoff=v_cutoff, current=cur)


@tool("Relative expression of each target gene per biological sample, normalized to the reference gene(s) "
      "(several are combined by geometric mean) and expressed relative to the control group mean: dCt, ddCt and "
      "fold change 2^-ddCt with a propagated standard error and 95% CI per sample. method 'auto' (default) uses "
      "Livak when every measured efficiency is 90-110% or none was measured, and Pfaffl with the measured "
      "efficiencies otherwise; 'qbase' gives qbase+-style calibrated normalized relative quantities with "
      "target-specific efficiencies (standard curve, else the file's, else 100%). Groups come from the conditions "
      "recorded with record_conditions (group_field, e.g. treatment; control_group, e.g. vehicle); group "
      "statistics are run on dCt with biological samples as replicates (Welch t for two groups, ANOVA + Tukey "
      "for more) and the fold change and its 95% CI are back-transformed. Without recorded conditions give "
      "control_samples (no group test then). Checks that the reference genes are stable (group shift, geNorm M). "
      "Excluded samples are left out. Stored as qpcr/<target>/<sample>/fold_change and "
      "qpcr/<target>/group/<group>/fold_change, fc_ci_low, fc_ci_high, p.",
      {"reference_genes": {"type": "array", "items": {"type": "string"}, "description": "e.g. [\"GAPDH\", \"ACTB\"]"},
       "control_group": {"type": "string", "description": "value of group_field that is the control, e.g. vehicle"},
       "group_field": {"type": "string", "description": "recorded condition field holding the groups (default: "
                                                        "the field that has control_group as a value)"},
       "control_samples": {"type": "array", "items": {"type": "string"},
                           "description": "calibrator samples, instead of a control group"},
       "targets": {"type": "array", "items": {"type": "string"}, "description": "default: every non-reference target"},
       "method": {"type": "string", "enum": list(METHODS)},
       "efficiencies": {"type": "object", "additionalProperties": {"type": "number"},
                        "description": "{target: efficiency in %} validated elsewhere (overrides the standard curve)"}},
      ["reference_genes"])
def qpcr_relative_expression(ws, reference_genes, control_group=None, group_field=None, control_samples=None,
                             targets=None, method="auto", efficiencies=None):
    s = _sess(ws)
    if isinstance(reference_genes, str):
        reference_genes = [g.strip() for g in reference_genes.split(",") if g.strip()]
    groups, group_field = _groups_from(ws, control_group, group_field, s)
    res = _run(ws, s.relative_expression, reference_genes, groups=groups,
               control_group=str(control_group) if control_group is not None else None,
               control_samples=control_samples, targets=targets, method=method, efficiencies=efficiencies,
               excluded=dict(ws.excluded))
    if group_field:
        res["group_field"] = group_field
    return res


QPCR_COLUMN_ALIASES = {"gene": "target", "cq": "ct", "fc": "fold_change", "log2fc": "log2_fold_change",
                       "delta_delta_ct": "ddct"}
# sheet names for the delta Cq and the mean Cqs: per sample (fold_changes) or per group (groups), whichever the table has
for _k in ("delta_ct", "delta_cq", "dcq", "deltacq", "deltact"):
    QPCR_COLUMN_ALIASES[_k] = ["delta_cq", "mean_delta_cq"]
for _k in ("mean_ct", "mean_cq", "cq_target", "target_ct", "target_cq", "ct_mean_target"):
    QPCR_COLUMN_ALIASES[_k] = ["ct_target", "mean_ct_target", "ct_mean"]
for _k in ("reference_ct", "reference_cq", "ref_ct", "ref_cq", "cq_reference", "mean_ref_ct"):
    QPCR_COLUMN_ALIASES[_k] = ["ct_reference", "mean_ct_reference"]
QPCR_COLUMN_ALIASES["dct"] = ["dct", "mean_dct"]


@tool("Write a qPCR results table to a CSV: what='fold_changes' (one row per sample x target: sample, group, "
      "target, ct_target (mean target Cq), ct_reference (mean reference Cq), delta_cq (ct_target - ct_reference), "
      "dct (efficiency-weighted; = delta_cq under Livak), ddct, fold_change, log2_fold_change, log2_fold_change_se, "
      "fc_ci_low, fc_ci_high, nrq, status), 'groups' (one row per target x group: mean_ct_target, mean_ct_reference, "
      "mean_delta_cq, mean_dct, fold_change, fc_ci_low, fc_ci_high, p), "
      "'replicates' (mean Ct and SD per sample x target), 'standard_curves', 'wells', 'melt' (Tm and peaks per "
      "well), 'reference_stability' (geNorm M, NormFinder per gene) or 'absolute' (quantities). columns picks, "
      "orders and renames output columns: a list of field names (case-insensitive) and {output name: field} "
      "objects, or one {output: field} object, e.g. [\"sample\", {\"gene\": \"target\"}, \"fold_change|round:3\"]; "
      "reshaping 'field|first' (first of 'A3;A4'), |last, |count, |round:N, {\"col\": \"const:X\"}; a sheet scale "
      "from a stored value with chained |neg, |add:X, |mul:X, e.g. {\"norm_value\": \"delta_cq|neg|add:10\"} for "
      "'10 - deltaCq', \"delta_cq|neg|add:-5\" for '-5 - deltaCq'; relabel with |map:a=b;c=d. Excluded samples "
      "keep their row with empty values "
      "and the reason.",
      {"filename": {"type": "string"},
       "what": {"type": "string", "enum": ["fold_changes", "groups", "replicates", "standard_curves", "wells", "melt",
                                           "reference_stability", "absolute"]},
       "columns": {"anyOf": [{"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "object"}]}},
                             {"type": "object", "additionalProperties": {"type": "string"}}],
                   "description": "field names, {output: field} objects, 'field|first', |round:N, const:X"}},
      ["filename"])
def qpcr_write_table(ws, filename, what="fold_changes", columns=None):
    s = _sess(ws)
    try:
        df = s.table(what, excluded=ws.excluded)
    except QpcrError as e:
        raise ToolError(str(e)) from e
    if columns:
        from .tablecols import ColumnError, select_columns
        try:
            df = select_columns(df, list(df.columns), [columns] if isinstance(columns, dict) else columns,
                                aliases=QPCR_COLUMN_ALIASES, what=what)
        except ColumnError as e:
            raise ToolError(str(e)) from e
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    head = df.head(30).astype(object).where(df.head(30).notna(), None).to_dict("records")
    return {"wrote": p.name, "rows": len(df), "columns": list(df.columns), "rows_preview": head}


# ------------------------------------------------------------------ changes (review and new versions)
def review_changes(response):
    """A review_qpcr response as a list of change dicts (see the module docstring)."""
    out = []
    r = response or {}
    if r.get("exclude_wells") is not None:
        out.append({"kind": "qpcr_exclude_wells", "wells": r["exclude_wells"]})
    if r.get("reference_genes"):
        out.append({"kind": "qpcr_reference_genes", "genes": list(r["reference_genes"])})
    cal = r.get("calibrator")
    if cal:
        if isinstance(cal, dict) and cal.get("value") is not None:
            out.append({"kind": "qpcr_calibrator", "field": cal.get("field"), "value": str(cal["value"])})
        elif isinstance(cal, dict) and cal.get("samples"):
            out.append({"kind": "qpcr_calibrator", "samples": [str(x) for x in cal["samples"]]})
        elif isinstance(cal, (list, tuple)):
            out.append({"kind": "qpcr_calibrator", "samples": [str(x) for x in cal]})
        else:
            out.append({"kind": "qpcr_calibrator", "samples": [str(cal)]})
    if r.get("method"):
        out.append({"kind": "qpcr_method", "method": str(r["method"])})
    if r.get("efficiencies"):
        out.append({"kind": "qpcr_efficiencies", "efficiencies": {str(k): float(v) for k, v in r["efficiencies"].items()}})
    return out


def _wells_dict(w):
    if isinstance(w, dict):
        return {str(k): str(v or "excluded in review") for k, v in w.items()}
    return {str(x): "excluded in review" for x in (w or [])}


def _check_change(c):
    k = c.get("kind")
    if k == "qpcr_method" and c.get("method") not in METHODS:
        raise ToolError(f"method must be one of {METHODS}")
    if k == "qpcr_reference_genes" and not c.get("genes"):
        raise ToolError("reference_genes must name at least one gene")


def apply_to_load_args(args, changes):
    """qpcr_load (or the session's load op) arguments with the changes applied. Returns (args, keys applied)."""
    mine = [c for c in changes if c.get("kind") in LOAD_KINDS]
    if not mine:
        return args, set()
    args = copy.deepcopy(args)
    ex = [c for c in mine if c["kind"] == "qpcr_exclude_wells"]
    if ex:
        args["exclude_wells"] = _wells_dict(ex[-1].get("wells")) or None
    tb = [c for c in mine if c["kind"] == "qpcr_wells"]
    if tb:
        args["overrides"] = {str(k): dict(v or {}) for k, v in (tb[-1].get("wells") or {}).items()} or None
        if not args["overrides"]:
            args.pop("overrides")
    return args, {revise._change_key(c) for c in mine}


def apply_to_expression_args(args, changes, conditions=None, as_op=False):
    """qpcr_relative_expression arguments (as_op: the session's relative_expression op, which holds the groups
    themselves) with the changes applied. Returns (args, keys applied)."""
    mine = [c for c in changes if c.get("kind") in QPCR_KINDS and c["kind"] not in LOAD_KINDS]
    if not mine:
        return args, set()
    args = copy.deepcopy(args)
    for c in mine:
        _check_change(c)
        k = c["kind"]
        if k == "qpcr_reference_genes":
            args["reference_genes"] = list(c["genes"])
        elif k == "qpcr_method":
            args["method"] = c["method"]
        elif k == "qpcr_efficiencies":
            args["efficiencies"] = {**(args.get("efficiencies") or {}), **c["efficiencies"]}
        elif k == "qpcr_calibrator":
            if c.get("samples"):
                args["control_samples"] = list(c["samples"])
                args["control_group"] = None
            else:
                args["control_samples"] = None
                args["control_group"] = str(c["value"])
                if as_op:
                    field = c.get("field")
                    if field:
                        args["groups"] = {s: str(v[field]) for s, v in (conditions or {}).items() if field in v}
                    if not args.get("groups"):
                        raise ToolError(f"no recorded conditions for calibrator field {field!r}")
                elif c.get("field"):
                    args["group_field"] = c["field"]
    return args, {revise._change_key(c) for c in mine}


def qpcr_change_hook(ws, name, args, changes):
    """revise.regate hook: put qPCR changes into the recorded qpcr_load / qpcr_relative_expression calls."""
    if name == "qpcr_load":
        new, keys = apply_to_load_args(args, changes)
    elif name == "qpcr_relative_expression":
        new, keys = apply_to_expression_args(args, changes)
    else:
        return None
    return (new, keys) if keys else None


def change_text(c):
    k = c.get("kind")
    if k == "qpcr_exclude_wells":
        w = _wells_dict(c.get("wells"))
        return ("qPCR: wells excluded: " + "; ".join(f"{x} ({r})" for x, r in w.items())) if w else \
            "qPCR: no wells excluded"
    if k == "qpcr_reference_genes":
        return "qPCR: reference genes " + ", ".join(c.get("genes") or [])
    if k == "qpcr_calibrator":
        return ("qPCR: calibrator samples " + ", ".join(c["samples"]) if c.get("samples") else
                f"qPCR: calibrator {c.get('field') or 'group'} = {c.get('value')}")
    if k == "qpcr_method":
        return f"qPCR: method {c.get('method')}"
    if k == "qpcr_efficiencies":
        return "qPCR: efficiencies " + ", ".join(f"{t} {v:g}%" for t, v in (c.get("efficiencies") or {}).items())
    if k == "qpcr_wells":
        w = c.get("wells") or {}
        return f"qPCR: the well table edited ({len(w)} well{'s' if len(w) != 1 else ''})" if w else \
            "qPCR: the well table as read"
    return str(c)


revise.CHANGE_HOOKS.append(qpcr_change_hook)
for _k in QPCR_KINDS:
    revise.CHANGE_TEXT[_k] = change_text
revise.SKIP_ON_REPLAY.add("review_qpcr")


def apply_changes(ws, changes):
    """Redo the session's recorded operations with the changes applied (a fresh session replaces the old one).
    Returns the set of change keys applied."""
    s = _sess(ws)
    ops, applied = [], set()
    for op in s.ops:
        kw = {k: v for k, v in op.items() if k != "op"}
        if op["op"] == "load":
            kw, keys = apply_to_load_args(kw, changes)
        elif op["op"] == "relative_expression":
            kw, keys = apply_to_expression_args(kw, changes, ws.conditions, as_op=True)
        elif op["op"] == "reference_stability":
            genes = next((c["genes"] for c in changes if c.get("kind") == "qpcr_reference_genes"), None)
            if genes:
                kw = {**kw, "current": list(genes)}
            keys = set()
        else:
            keys = set()
        applied |= keys
        ops.append({"op": op["op"], **kw})
    try:
        new = replay_ops(ops, ws.data_path, ws.store)
    except QpcrError as e:
        raise ToolError(f"the changes could not be applied: {e}") from e
    # findings: drop the old session's, add the new one's
    old_keys = {ws.findings.key(f) for f in s.findings}
    new_keys = {ws.findings.key(f) for f in new.findings}
    ws.findings.items = [f for f in ws.findings.items if ws.findings.key(f) not in old_keys - new_keys]
    ws.findings.extend(new.findings)
    ws.assays["qpcr"] = new
    return applied


# ------------------------------------------------------------------ review

def _txt(v):
    """a table cell as text for a review card: None for a missing (NaN) value"""
    return None if v is None or (isinstance(v, float) and v != v) else v

def _f(x, nd=3):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, nd) if x == x and abs(x) != float("inf") else None


def review_payload(ws, s: QpcrSession, note=""):
    """The request review_qpcr sends (see INTEGRATION-qpcr.md for the shape)."""
    w = s.wells
    prop = {p["well"]: p for p in s.proposed}
    flags = {}
    for p in s.proposed:
        flags.setdefault(p["well"], []).append("proposed outlier" + (" (clear)" if p["clear"] else ""))
    if s.melt_table is not None:
        for r in s.melt_table.itertuples():
            if r.flag:
                flags.setdefault(r.well, []).append(r.flag)
    wells = [{"well": r.well, "plate": r.plate, "sample": r.sample, "target": r.target, "task": r.task,
              "ct": _f(r.ct), "detected": bool(r.detected), "quantity": _f(r.quantity, 6),
              "replicate_group": f"{r.sample}|{r.target}" if r.task == "unknown" else None,
              "excluded": r.excluded or None, "flags": flags.get(r.well, [])} for r in w.itertuples()]
    reps = []
    for r in s.reps.itertuples():
        g = w[(w["sample"] == r.sample) & (w.target == r.target) & (w.task == "unknown")]
        p = next((x for x in s.proposed if x["sample"] == r.sample and x["target"] == r.target), None)
        reps.append({"sample": r.sample, "target": r.target, "mean": _f(r.ct_mean), "sd": _f(r.ct_sd),
                     "n_used": int(r.n_used), "status": r.status,
                     "wells": [{"well": x.well, "ct": _f(x.ct), "excluded": x.excluded or None} for x in g.itertuples()],
                     "proposed_outlier": ({"well": p["well"], "ct": _f(p["ct"]), "sd_without": _f(p["sd_without"]),
                                           "clear": p["clear"]} if p else None)})
    melt = None
    if s.melt:
        curves = []
        mt = s.melt_table.set_index(["well", "target"]) if s.melt_table is not None else None
        for (well, t), m in s.melt.items():
            row = mt.loc[(well, t)] if mt is not None and (well, t) in mt.index else None
            c = {"well": well, "target": t, "sample": None if row is None else row["sample"],
                 "task": None if row is None else row["task"],
                 "tm": None if row is None else _f(row["tm"], 2),
                 "peaks": [{"tm": _f(p["tm"], 2), "height": _f(p["height"], 4)} for p in m["peaks"]],
                 "flag": "" if row is None else row["flag"], "source": m["source"]}
            if m["grid"] is not None:
                from .assays.qpcr import _sample_curve
                c["temperature"], c["dfdt"] = _sample_curve(m["grid"], m["deriv"], 120)
            curves.append(c)
        melt = {"params": s.melt_params, "curves": curves,
                "tm_median": {t: _f(v.value, 2) for t in s.targets()
                              if (v := s.store.get(f"qpcr/{clean_id_part(t)}/melt/tm_median")) is not None}}
    stab = None
    if s.refstab:
        gn, nf = s.refstab["genorm"], s.refstab["normfinder"]
        stab = {"genes": s.refstab["genes"], "current": list((s.expr_params or {}).get("reference_genes") or
                                                             s.refstab["current"] or []),
                "genorm": {"M": {g: _f(v, 4) for g, v in gn["M"].items()}, "ranking": gn["ranking"],
                           "V": {f"V{n}/{n + 1}": _f(v, 4) for n, v in gn["V"].items()},
                           "recommended_n": gn["recommended_n"], "cutoff": gn["cutoff"]},
                "normfinder": ({"stability": {g: _f(v, 4) for g, v in nf["stability"].items()},
                                "best_gene": nf["best_gene"], "best_pair": nf["best_pair"],
                                "best_pair_stability": _f(nf["best_pair_stability"], 4),
                                "groups": s.refstab["groups"]} if nf else None)}
    ep = s.expr_params or {}
    rel = None
    calibrator = None
    if s.expr is not None:
        last = next((o for o in reversed(s.ops) if o["op"] == "relative_expression"), {})
        if last.get("control_group") is not None:
            field = next((f for f in sorted({k for c in ws.conditions.values() for k in c})
                          if all(str(ws.conditions.get(x, {}).get(f)) == str(last["groups"].get(x))
                                 for x in (last.get("groups") or {}))), None)
            calibrator = {"field": field, "value": last["control_group"], "samples": ep.get("control")}
        else:
            calibrator = {"field": None, "value": None, "samples": ep.get("control")}
        e = s.expr[s.expr.fold_change.notna() | s.expr.status.astype(str).str.startswith("excluded")]
        # a sample outside every group (e.g. a dilution row the sheet names no group for) has group NaN, which JSON
        # cannot carry: the review card failed to open (2026-12-06, the demo kit's Yuan 2006 run)
        rel = {"per_sample": [{"sample": r["sample"], "group": _txt(r.get("group")), "target": r["target"],
                               "fold_change": _f(r.get("fold_change"), 4), "ci_low": _f(r.get("fc_ci_low"), 4),
                               "ci_high": _f(r.get("fc_ci_high"), 4), "status": _txt(r.get("status"))}
                              for r in e.to_dict("records")],
               "groups": [{"target": g["target"], "group": k, "test": g["test"], **{kk: v for kk, v in d.items()
                                                                                    if kk != "ids"}}
                          for g in s.groups_res for k, d in g["groups"].items()]}
    fields = {}
    for c in ws.conditions.values():
        for k, v in c.items():
            fields.setdefault(k, set()).add(str(v))
    return {"kind": "qpcr", "title": "Check the qPCR analysis", "note": note,
            "plates": s.plates, "formats": s.formats, "targets": s.targets(), "samples": s.sample_names(),
            "wells": wells, "replicates": reps, "rep_sd_max": s.rep_sd_max, "melt": melt,
            "reference_stability": stab, "reference_genes": ep.get("reference_genes"),
            "calibrator": calibrator, "method": ep.get("method"),
            "efficiencies": {g: {"pct": _f(v, 2), "source": (ep.get("efficiency_source") or {}).get(g)}
                             for g, v in (ep.get("efficiency_pct") or {}).items()},
            "fold_changes": rel,
            "options": {"methods": list(METHODS), "calibrator_fields": {k: sorted(v) for k, v in fields.items()}},
            "help": "Approve; or adjust: exclude wells (the complete list; proposed outliers are marked), choose the "
                    "reference genes, the calibrator (a condition field and value, or samples), the method "
                    "(livak, pfaffl, qbase) or efficiencies per target; or reject with a comment."}


@tool("Show the scientist the qPCR analysis for review: the plate layout with Cts and flags, each sample x "
      "target's replicates with the proposed outliers, melt curves with Tm and flags, the reference-gene stability "
      "table (geNorm M, NormFinder) with the current choice, the calibrator, the method and the fold changes. They "
      "may approve, exclude wells, change the reference genes, calibrator, method or efficiencies, or reject. "
      "Call it after qpcr_relative_expression (or qpcr_absolute_quantification) and before writing outputs. The "
      "harness applies their changes and recomputes everything; then rewrite outputs that depend on them. Their "
      "decision is final.",
      {"note": {"type": "string", "description": "what you want them to check, in one or two sentences"}})
def review_qpcr(ws, note=""):
    from .tools_review import NO_REVIEWER, _ask
    s = _sess(ws)
    request = review_payload(ws, s, note)
    request, response = _ask(ws, request)
    if response is None:
        return {"decision": None, "instruction": NO_REVIEWER}
    out = {"decision": response["decision"], "comment": response.get("comment")}
    changes = review_changes(response)
    if response["decision"] == "adjust" and changes:
        applied = apply_changes(ws, changes)
        from .tools_review import note_applied
        note_applied(ws, [c for c in changes if revise._change_key(c) in applied])
        s = _sess(ws)
        out["applied"] = changes
        out["applied_keys"] = sorted(applied)
        out["not_applied"] = [revise._change_key(c) for c in changes if revise._change_key(c) not in applied]
        now = review_payload(ws, s)
        out["now"] = {"excluded_wells": s.excluded_wells, "reference_genes": now["reference_genes"],
                      "method": now["method"], "calibrator": now["calibrator"], "fold_changes": now["fold_changes"],
                      "efficiencies": now["efficiencies"]}
        out["instruction"] = ("The scientist's changes are applied and every number is recomputed. Use the new "
                              "values; rewrite outputs that depend on them; mention the review in the report.")
    elif response["decision"] == "reject":
        out["instruction"] = ("The scientist rejected the analysis. Read their comment, redo what it is about, and "
                              "call review_qpcr again.")
    else:
        out["instruction"] = "Approved as it is. Continue; mention in the report that the analysis was reviewed."
    return out


INTERACTIVE_TOOLS.add("review_qpcr")
