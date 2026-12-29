"""Agent tools for plate-reader assays (registered with the shared @tool registry).

The session lives in ws.assays["platereader"] and holds every loaded plate. Each tool returns
compact JSON with the artifact IDs it stored (plate/<plate>/<compound>/ic50,
plate/<plate>/<sample>/conc, plate/<plate>/<condition>/fold, plate/<plate>/qc/zprime, ...), which
the report cites. Findings each tool raises go to the workspace with their keys.
"""

import copy
import json
from pathlib import Path

import pandas as pd

from .artifacts import clean_id_part
from .assays.platereader import PlateSession, merge_constraints
from .tools import INTERACTIVE_TOOLS, ToolError, tool

EXCLUDE_DOC = {"type": "array", "items": {"type": "string"},
               "description": "wells to leave out (outliers, an edge row), e.g. [\"A3\", \"H7\"]"}


def _sess(ws, create=False) -> PlateSession:
    s = ws.assays.get("platereader")
    if s is None:
        if not create:
            raise ToolError("call plate_load first")
        s = PlateSession(ws.store, resolve=ws.data_path)
        ws.assays["platereader"] = s
    return s


def _run(ws, fn, *a, **kw):
    """Run a session op; push the findings it raised to the workspace and return them with keys."""
    s = _sess(ws)
    before = {(f.code, tuple(f.samples), f.message) for f in s.findings}
    res = fn(*a, **kw)
    new = [f for f in s.findings if (f.code, tuple(f.samples), f.message) not in before]
    ws.findings.extend(new)
    if isinstance(res, dict):
        res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in new]
    return res


@tool("Load one plate-reader plate (absorbance, fluorescence or luminescence; 96, 384 or 1536 wells) and its plate map. "
      "plate_file: a reader export with a well grid or a long table with a well column. For several reads of one "
      "plate (dual-luciferase firefly + renilla) give reads={read name: file} instead; 'file.csv#2' is the second "
      "grid (or second value column) in a file. layout_file: a plate map, either a table with columns well, role "
      "(blank, vehicle, positive, compound, standard, sample), name, conc, dilution, or a label grid "
      "(BLANK, VEH/DMSO, POS, STD1, 'CMP-A@0.3' = compound CMP-A at 0.3). standards: a standards table file (label, "
      "conc) or {label: conc}; wells with those labels (e.g. s1..s8) become standards with those concentrations. "
      "Returns wells per role, compounds and "
      "their dose range, samples, standards, and saturated wells (overflow or at the reader maximum; left out of "
      "every calculation). Load each plate once with its own name; all plates stay loaded. For a workbook with doses "
      "in rows and replicate readings in columns (no plate map), use plate_load_dose_table.",
      {"plate_file": {"type": "string"}, "layout_file": {"type": "string"},
       "name": {"type": "string", "description": "plate name used in artifact IDs (default: file stem)"},
       "reads": {"type": "object", "additionalProperties": {"type": "string"},
                 "description": "{read name: file or file#k}, e.g. {\"firefly\": \"luc.csv#1\", \"renilla\": \"luc.csv#2\"}"},
       "readout": {"type": "string", "enum": ["absorbance", "fluorescence", "luminescence"]},
       "reader_max": {"type": "number", "description": "the reader's saturation value; wells at or above it are "
                      "saturated. Default: a maximum stated in the export, else a plateau of identical top readings, "
                      "else 5 OD for absorbance (none otherwise); OVRFLW-type entries always. Kept OD > 4 is flagged"},
       "plate_format": {"type": "integer", "enum": [96, 384, 1536], "description": "default: from the wells used"},
       "standards": {"type": ["string", "object"],
                     "description": "standards table file (label, conc) or {label: conc}: the plate map's wells with "
                                    "these labels are the standards"}},
      ["layout_file"])
def plate_load(ws, layout_file, plate_file=None, name=None, reads=None, readout="absorbance", reader_max=None,
               plate_format=None, standards=None):
    if not plate_file and not reads:
        raise ToolError("give plate_file, or reads for a plate with several reads")
    name = name or Path(str(plate_file or next(iter(reads.values()))).split("#")[0]).stem
    s = _sess(ws, create=True)
    return _run(ws, s.load, name, layout_file, plate_file=plate_file, reads=reads, readout=readout,
                reader_max=reader_max, plate_format_=plate_format, standards=standards)


@tool("Load a dose-response WORKBOOK laid out with doses in rows and replicate readings in columns (no plate map, no "
      "well positions): every block becomes its own plate, named from its title rows and header (e.g. "
      "'5-8F_24_hours_of_treatment_CDDP'). A block is a column of >= 4 doses in order ('0', '1.25', '0 + 3', "
      "'10 uM'; 0 / 'vehicle' / 'DMSO' rows = vehicle 100%, 'blank' rows = blank), the replicate values to its right, "
      "a header above (the dose column's header names the series and units: 'CDDP (uM)') and title rows above that "
      "('5-8F', '24 hours of treatment'); blocks may sit side by side or stacked, titles carry down. Returns each "
      "plate with its titles, doses, replicates and saturated readings; then call plate_dose_response per plate. "
      "plate_write_table adds title_1, title_2, ... (and title_<k>_value, the first number in the title) and series "
      "to every row.",
      {"file": {"type": "string"}, "sheet": {"type": "string", "description": "sheet name or number (default: all)"},
       "readout": {"type": "string", "enum": ["absorbance", "fluorescence", "luminescence"]},
       "reader_max": {"type": "number", "description": "saturation value (default as in plate_load)"},
       "units": {"type": "string", "description": "dose units (default: from the block header, else uM)"},
       "prefix": {"type": "string", "description": "prefix for the plate names"}},
      ["file"])
def plate_load_dose_table(ws, file, sheet=None, readout="absorbance", reader_max=None, units=None, prefix=None):
    s = _sess(ws, create=True)
    return _run(ws, s.load_dose_table, file, sheet=sheet, readout=readout, reader_max=reader_max, units=units,
                prefix=prefix)


def _register_step_meta():
    """The step card of plate_load_dose_table (kept here until step_meta.py lists it itself)."""
    from . import step_meta as sm
    if "plate_load_dose_table" not in sm.REGISTRY:
        sm._reg("plate_load_dose_table", "Load the dose table", "{count:plate/*/block} dose blocks", kind="load",
                assay="platereader",
                params=[sm.P("file", "Workbook", type="text", adjustable=False),
                        sm.P("sheet", "Sheet", type="text", adjustable=False),
                        sm.P("reader_max", "Reader saturation", min=0, max=1e9,
                             does="Readings at or above this are saturated.")])


_register_step_meta()


@tool("Assay quality for one plate (and read): Z'-factor from vehicle vs positive-control wells (< 0.5 warns, "
      "< 0 blocks: the controls overlap), signal-to-blank ratio (< 3: blank too high), replicate CV per condition "
      "(> 15% warns; conditions near background are skipped), saturated wells, and edge effect (outer wells of a "
      "condition reading systematically above or below its inner wells). Stored under plate/<plate>/qc/. The "
      "analysis tools run the same checks; call this to see the details.",
      {"plate": {"type": "string"}, "read": {"type": "string"}, "exclude_wells": EXCLUDE_DOC}, ["plate"])
def plate_qc(ws, plate, read=None, exclude_wells=None):
    s = _sess(ws)
    return _run(ws, s.qc, clean_id_part(plate), read, exclude_wells)


OUTLIER_DOC = {"type": "string", "enum": ["rout", "grubbs", "none"],
               "description": "outlier candidates among replicate wells, reported as a finding that PROPOSES wells "
                              "(never removed): rout (default; ROUT Q = 1%: robust-fit residuals, false discovery "
                              "rate), grubbs (alpha 0.05, replicate groups of n >= 3), none"}
OUTLIER_Q_DOC = {"type": "number", "description": "ROUT Q in % (default 1)"}


@tool("Viability / cytotoxicity dose-response (MTT, CellTiter-Glo, resazurin, ...): subtract the blank-well mean, "
      "normalize each well to vehicle (100%) and positive control (0%; blank if there is none), and fit a "
      "four-parameter logistic per compound on log10 dose. Returns per compound the IC50 with 95% CI, Hill slope, "
      "top, bottom, R^2, AUC and status. BOTH IC50 definitions are computed and stored: relative (the curve "
      "midpoint, ic50_rel) and absolute (the dose where the fitted curve crosses 50% viability, ic50_abs; GDSC and "
      "the NCATS Assay Guidance Manual's 'absolute IC50'); ic50_type picks which one is the primary ic50. An IC50 "
      "outside the tested doses is stored as text ('> 10 uM', status '> max dose' / '< min dose'), never as an "
      "extrapolated number; an absolute IC50 of a curve that never reaches 50% is '> max dose'. A plateau the data do "
      "not reach is fixed at the control value (constrain='auto') and flagged. Prism-style constraints: top / bottom "
      "(% response) and hill fix a parameter for every compound, constraints={compound: {top, bottom, hill}} for one; "
      "share=['hill'] fits one Hill slope (or top/bottom) for all compounds. AUC = area under the fitted curve over "
      "the tested log dose range as a fraction of 100% (1 = no effect). Outlier wells are PROPOSED in a finding "
      "(plate.outlier_wells) and stay in the fit until you exclude them with exclude_wells. direction='activation' "
      "fits EC50s (vehicle 0%, positive 100%). Stored as plate/<plate>/<compound>/ic50 (and ic50_ci_low, "
      "ic50_ci_high, ic50_status, ic50_type, ic50_rel, ic50_abs with their _ci_low/_ci_high/_status, auc, hill, top, "
      "bottom, r2).",
      {"plate": {"type": "string"}, "read": {"type": "string"},
       "compounds": {"type": "array", "items": {"type": "string"}, "description": "default: all"},
       "direction": {"type": "string", "enum": ["inhibition", "activation"]},
       "units": {"type": "string", "description": "concentration units of the plate map (default uM, or the "
                                                  "dose-table header's)"},
       "constrain": {"type": "string", "enum": ["auto", "none", "both"],
                     "description": "auto: fix only plateaus the data do not reach; none: all free; both: fix "
                                    "top and bottom at the controls"},
       "ic50_type": {"type": "string", "enum": ["relative", "absolute"],
                     "description": "primary IC50: relative = curve midpoint (default), absolute = 50% response"},
       "top": {"type": "number", "description": "fix the top plateau (% response) for every compound"},
       "bottom": {"type": "number", "description": "fix the bottom plateau (% response) for every compound"},
       "hill": {"type": "number", "description": "fix the Hill slope (steepness, e.g. 1) for every compound"},
       "constraints": {"type": "object", "description": "{compound: {\"top\": %, \"bottom\": %, \"hill\": slope}}; "
                                                          "null = free"},
       "share": {"type": "array", "items": {"type": "string", "enum": ["top", "bottom", "hill"]},
                 "description": "parameters fitted once for all compounds (global fit)"},
       "outliers": OUTLIER_DOC, "outlier_q": OUTLIER_Q_DOC,
       "blank_subtract": {"type": "boolean"}, "exclude_wells": EXCLUDE_DOC}, ["plate"])
def plate_dose_response(ws, plate, read=None, compounds=None, direction="inhibition", units=None, constrain="auto",
                        blank_subtract=True, exclude_wells=None, ic50_type="relative", top=None, bottom=None, hill=None,
                        constraints=None, share=None, outliers="rout", outlier_q=1.0):
    s = _sess(ws)
    return _run(ws, s.dose_response, clean_id_part(plate), read=read, compounds=compounds, direction=direction,
                units=units, constrain=constrain, blank_subtract=blank_subtract, exclude_wells=exclude_wells,
                ic50_type=ic50_type, top=top, bottom=bottom, hill=hill, constraints=constraints, share=share,
                outliers=outliers, outlier_q=outlier_q)


@tool("Standard-curve quantification: protein (BCA, Bradford, Lowry) or any assay read against standards (ELISA-like, "
      "a fluorescent dye standard). Fits the standards (blank-subtracted with blank wells or the zero standard): "
      "model='auto' (linear vs quadratic by an F-test; quadratic only when it fits significantly better and keeps "
      "rising), 'linear', 'quadratic', '4pl' or '5pl' (sigmoidal, e.g. ELISA); weighting none, 1/y, 1/y2, 1/x, 1/x2 "
      "(Prism-style). LLOQ/ULOQ: the widest run of standards that back-calculate within 80-120% recovery with CV <= "
      "20% (loq='recovery', default) or the lowest/highest non-zero standard (loq='standards'). Each sample is "
      "interpolated and multiplied by its dilution (plate map dilution column, else dilutions, else dilution); samples "
      "outside LLOQ-ULOQ are '<LLOQ'/'>ULOQ', not extrapolated. Outlier replicate wells are proposed in a finding, not "
      "removed. Stored as plate/<plate>/<sample>/conc (and status, cv_pct), plate/<plate>/curve/model, weighting, r2, "
      "lloq, uloq, standards (back-calculated recovery per level).",
      {"plate": {"type": "string"}, "read": {"type": "string"},
       "standards": {"type": ["object", "string"],
                     "description": "{standard label: concentration} or a standards table file (label, conc) when "
                                    "the plate map has no conc; wells with these labels (e.g. s1..s8) are the standards"},
       "model": {"type": "string", "enum": ["auto", "linear", "quadratic", "4pl", "5pl"]},
       "weighting": {"type": "string", "enum": ["none", "1/y", "1/y2", "1/x", "1/x2"]},
       "loq": {"type": "string", "enum": ["recovery", "standards"]},
       "units": {"type": "string", "description": "units of the standards (default ug/mL)"},
       "dilution": {"type": "number", "description": "dilution factor for samples without one in the plate map"},
       "dilutions": {"type": "object", "description": "{sample: factor}, overrides the plate map"},
       "outliers": OUTLIER_DOC, "outlier_q": OUTLIER_Q_DOC,
       "blank_subtract": {"type": "boolean"}, "exclude_wells": EXCLUDE_DOC}, ["plate"])
def plate_protein_quant(ws, plate, read=None, standards=None, model="auto", units="ug/mL", dilution=None,
                        dilutions=None, blank_subtract=True, exclude_wells=None, weighting="none", loq="recovery",
                        outliers="rout", outlier_q=1.0):
    s = _sess(ws)
    return _run(ws, s.protein_quant, clean_id_part(plate), read=read, standards=standards, model=model, units=units,
                dilution=dilution, dilutions=dilutions, blank_subtract=blank_subtract, exclude_wells=exclude_wells,
                weighting=weighting, loq=loq, outliers=outliers, outlier_q=outlier_q)


@tool("Load a KINETIC plate read (a time series per well: enzyme progress curves, bacterial/cell growth curves) and its "
      "plate map. kinetic_file: a long table with columns well, time, value; or a reader kinetic export with one "
      "column per well (A1, A2, ...) and one row per time point (BioTek Gen5 / SoftMax style; times as h:mm:ss or "
      "numbers); or one row per well with a 'Time' row (Tecan style). Numeric times are in time_units unless the "
      "header names a unit ('Time [s]'). Then call plate_kinetic.",
      {"kinetic_file": {"type": "string"}, "layout_file": {"type": "string"},
       "name": {"type": "string", "description": "plate name used in artifact IDs (default: file stem)"},
       "readout": {"type": "string", "enum": ["absorbance", "fluorescence", "luminescence"]},
       "time_units": {"type": "string", "enum": ["s", "min", "h"], "description": "default min"},
       "reader_max": {"type": "number"},
       "plate_format": {"type": "integer", "enum": [96, 384, 1536]}},
      ["kinetic_file", "layout_file"])
def plate_load_kinetic(ws, kinetic_file, layout_file, name=None, readout="absorbance", time_units="min",
                       reader_max=None, plate_format=None):
    name = name or Path(str(kinetic_file).split("#")[0]).stem
    s = _sess(ws, create=True)
    return _run(ws, s.load_kinetic, name, layout_file, kinetic_file, readout=readout, time_units=time_units,
                reader_max=reader_max, plate_format_=plate_format)


@tool("Analyze a kinetic plate (after plate_load_kinetic): per well the maximum slope (Vmax) over a sliding window of "
      "`window` consecutive points (default 5), or the slope over a fixed linear range fit_range=[t0, t1]; the lag "
      "time (where the tangent at Vmax meets the starting level); the time to reach `threshold` (blank-subtracted "
      "signal; 'not reached' if never, not extrapolated); with scale='log' (growth curves: ln of the blank-subtracted "
      "signal) the maximum specific growth rate mu_max and the doubling time ln2/mu_max. direction='decrease' for "
      "falling signals (NADH consumption). Per condition: mean and SD over wells, stored as "
      "plate/<plate>/<condition>/vmax (and vmax_sd, lag, time_to_threshold, doubling_time, mu_max); per-well table "
      "plate/<plate>/kinetic/wells.",
      {"plate": {"type": "string"}, "window": {"type": "integer", "description": "points per slope window (>= 3)"},
       "fit_range": {"type": "array", "items": {"type": "number"}, "description": "[start, end] time of the linear phase"},
       "threshold": {"type": "number"}, "scale": {"type": "string", "enum": ["linear", "log"]},
       "direction": {"type": "string", "enum": ["increase", "decrease"]},
       "blank_subtract": {"type": "boolean"}, "exclude_wells": EXCLUDE_DOC,
       "outliers": OUTLIER_DOC, "outlier_q": OUTLIER_Q_DOC}, ["plate"])
def plate_kinetic(ws, plate, window=None, fit_range=None, threshold=None, scale="linear", direction="increase",
                  blank_subtract=True, exclude_wells=None, outliers="rout", outlier_q=1.0):
    s = _sess(ws)
    return _run(ws, s.kinetic, clean_id_part(plate), window=window, fit_range=fit_range, threshold=threshold,
                scale=scale, direction=direction, blank_subtract=blank_subtract, exclude_wells=exclude_wells,
                outliers=outliers, outlier_q=outlier_q)


@tool("Reporter assay (luciferase, dual-luciferase, any reporter read): per well, the read minus its blank-well "
      "mean, divided by the normalizer read (e.g. renilla) minus its blank when given; wells whose normalizer is "
      "below 10% of the plate median are left out (failed transfection). Fold change of each condition over the "
      "control (default: the vehicle condition) with a 95% CI over replicate wells. Stored as "
      "plate/<plate>/<condition>/fold (and ratio, fold_ci_low, fold_ci_high, ratio_cv_pct); a condition at a "
      "concentration is named <name>_<conc>.",
      {"plate": {"type": "string"}, "read": {"type": "string", "description": "reporter read, e.g. firefly"},
       "normalizer": {"type": "string", "description": "normalizer read, e.g. renilla"},
       "control": {"type": "string", "description": "reference condition (default: the vehicle wells)"},
       "pairs": {"type": ["object", "string"], "description": "instead of one control, each test condition over its own "
                 "control: {test: control}, or \"A=B\" to pair every condition containing A with the same name with B "
                 "(e.g. \"UGA=UGG\" for stop-codon readthrough); stored as plate/<plate>/<condition>/pair_pct and "
                 "pair_ratio, and plate_write_table what='reporter_pairs'"},
       "blank_subtract": {"type": "boolean"}, "exclude_wells": EXCLUDE_DOC,
       "outliers": OUTLIER_DOC, "outlier_q": OUTLIER_Q_DOC}, ["plate"])
def plate_reporter(ws, plate, read=None, normalizer=None, control=None, blank_subtract=True, exclude_wells=None,
                   outliers="rout", outlier_q=1.0, pairs=None):
    s = _sess(ws)
    return _run(ws, s.reporter, clean_id_part(plate), read, normalizer, control, blank_subtract, exclude_wells,
                outliers=outliers, outlier_q=outlier_q, pairs=pairs)


# fields each table offers, and the columns written by default
TABLE_FIELDS = {
    "ic50": ["plate", "compound", "ic50", "ci_low", "ci_high", "hill", "top", "bottom", "r2", "status", "units",
             "n_doses", "min_dose", "max_dose", "fit", "ic50_type", "ic50_relative", "ic50_relative_text",
             "status_relative", "ic50_absolute", "ic50_absolute_text", "status_absolute", "auc", "ic50_text"],
    "protein": ["plate", "sample", "conc", "status", "dilution", "signal_mean", "cv_pct", "n_wells"],
    "reporter": ["plate", "condition", "fold", "fold_ci_low", "fold_ci_high", "ratio_mean", "cv_pct", "n",
                 "control", "pair_ratio", "pair_pct", "control_ratio_mean", "n_control"],
    "kinetic": ["plate", "condition", "vmax", "vmax_sd", "vmax_n", "lag", "lag_sd", "time_to_threshold",
                "time_to_threshold_sd", "time_to_threshold_text", "mu_max", "doubling_time", "doubling_time_sd", "n"],
    "doses": ["plate", "compound", "conc", "n", "mean_pct", "sd_pct", "role", "wells"],
}
# forgiving field names (sheet name -> field), passed to tablecols.select_columns
FIELD_ALIASES = {"ic50_ci_low": "ci_low", "ic50_ci_high": "ci_high", "ec50": "ic50", "ec50_ci_low": "ci_low",
                 "ec50_ci_high": "ci_high", "concentration": "conc", "fold_change": "fold", "readthrough_pct": "pair_pct",
                 "construct": "condition", "dose": "conc", "viability_pct_mean": "mean_pct",
                 "viability_pct_sd": "sd_pct", "mean": "mean_pct", "sd": "sd_pct"}
ALIASES = {"ec50": "ic50", "dose_response": "ic50", "viability": "ic50", "bca": "protein", "conc": "protein",
           "per_dose": "doses", "dose_means": "doses",
           "fold": "reporter", "luciferase": "reporter", "reporter_pairs": "reporter", "readthrough": "reporter", "vmax": "kinetic", "growth": "kinetic"}


def _rows(s, what, plate):
    out = []
    if what == "ic50":
        for pname, comps in s.dose.items():
            if plate and pname != plate:
                continue
            for c, r in comps.items():
                v = r.get("ic50", r.get("ec50"))
                r = {**r, **{k.replace("ec50", "ic50"): val for k, val in r.items() if "ec50" in k}}
                out.append({"plate": pname, "compound": c, "ic50": v, **{k: r.get(k) for k in TABLE_FIELDS["ic50"]
                                                                         if k not in ("plate", "compound", "ic50")}})
    elif what == "protein":
        for pname, res in s.protein.items():
            if not plate or pname == plate:
                out += [{"plate": pname, **{k: r.get(k) for k in TABLE_FIELDS["protein"][1:]}} for r in res["rows"]]
    elif what == "reporter":
        for pname, res in s.reporter_res.items():
            if not plate or pname == plate:
                out += [{"plate": pname, **{k: r.get(k) for k in TABLE_FIELDS["reporter"][1:]}} for r in res["rows"]]
    elif what == "kinetic":
        for pname, res in s.kinetic_res.items():
            if not plate or pname == plate:
                out += [{"plate": pname, **{k: r.get(k) for k in TABLE_FIELDS["kinetic"][1:]}} for r in res["rows"]]
    elif what == "doses":
        for pname, comps in s.dose_rows.items():
            if not plate or pname == plate:
                out += [{"plate": pname, **{k: r.get(k) for k in TABLE_FIELDS["doses"][1:]}}
                        for rows in comps.values() for r in rows]
    for r in out:       # a dose-table block's titles (title_1, title_1_value, ..., series)
        r.update(getattr(s.plates.get(r["plate"]), "labels", None) or {})
    return out


@tool("Write a plate-reader results table to a CSV. what='ic50' (one row per compound: ic50, ci_low, ci_high, hill, "
      "top, bottom, r2, status; out-of-range IC50s are empty with status '> max dose'/'< min dose'), 'protein' "
      "(one row per sample: conc, status, dilution), 'reporter' (one row per condition: fold, CI, ratio), 'kinetic' "
      "(one row per condition: vmax, lag, time_to_threshold, doubling_time) or 'doses' (one row per dose of each "
      "dose-response, vehicle first: conc, n, mean_pct, sd_pct of % viability/effect, wells). ic50 rows also carry "
      "ic50_type, ic50_relative/ic50_absolute (with _text and status_relative/status_absolute) and auc; plates from "
      "plate_load_dose_table add title_1, title_1_value, ... and series. All plates unless plate is given. columns: "
      "the output columns in order, each a field name (case-insensitive) or {output name: field}, with optional "
      "reshaping 'field|first' (first of 'A3;A4'), |last, |count, |round:N, |mul:X, |map:a=b;c=d (relabel), or "
      "{\"col\": \"const:X\"}, e.g. "
      "[\"compound\", {\"cell_line\": \"title_1\"}, {\"time_h\": \"title_2_value\"}, {\"ic50_uM\": \"ic50|round:3\"}]; "
      "default: every field. Excluded compounds/samples keep their row with empty values and status 'excluded'.",
      {"filename": {"type": "string"},
       "what": {"type": "string", "enum": ["ic50", "protein", "reporter", "kinetic", "doses"]},
       "plate": {"type": "string"},
       "columns": {"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "object"}]},
                   "description": "field names, {output: field} objects, 'field|first', |round:N, const:X"}},
      ["filename", "what"])
def plate_write_table(ws, filename, what, plate=None, columns=None):
    from .tablecols import ColumnError, select_columns
    s = _sess(ws)
    what = ALIASES.get(what, what)
    if what not in TABLE_FIELDS:
        raise ToolError("what is 'ic50', 'protein', 'reporter', 'kinetic' or 'doses'")
    plate = clean_id_part(plate) if plate else None
    rows = _rows(s, what, plate)
    if not rows:
        need = {"ic50": "plate_dose_response", "protein": "plate_protein_quant", "reporter": "plate_reporter",
                "kinetic": "plate_kinetic", "doses": "plate_dose_response"}[what]
        raise ToolError(f"no {what} results" + (f" for plate {plate}" if plate else "") + f"; run {need} first")
    key = {"ic50": "compound", "protein": "sample", "reporter": "condition", "kinetic": "condition",
           "doses": "compound"}[what]
    labels = {k for r in rows for k in (getattr(s.plates.get(r["plate"]), "labels", None) or {})}
    for r in rows:
        if r[key] in ws.excluded:
            for k in r:
                if k not in ("plate", key) and k not in labels:
                    r[k] = None
            r["status"] = "excluded"
            r["note"] = "excluded: " + ws.excluded[r[key]]
    extra = []
    for r in rows:
        extra += [k for k in r if k not in TABLE_FIELDS[what] and k not in extra and k != "note"]
    fields = TABLE_FIELDS[what] + extra + (["note"] if any("note" in r for r in rows) else [])
    table = pd.DataFrame([{f: r.get(f) for f in fields} for r in rows], columns=fields)
    try:
        df = select_columns(table, fields, columns, aliases=FIELD_ALIASES, what=what)
    except ColumnError as e:
        raise ToolError(str(e)) from e
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    return {"wrote": p.name, "rows": len(df), "columns": list(df.columns),
            "rows_preview": df.head(30).astype(object).where(df.head(30).notna(), None).to_dict("records")}


# ------------------------------------------------------------- the scientist's review
@tool("Pause for the scientist to check the plate analysis (only when someone is there to answer). Shows per plate a "
      "heatmap of the wells (value, role, sample/compound, dose, flags: saturated, excluded, proposed outlier) and per "
      "compound / standard curve the points, the fitted curve, the relative and absolute IC50 with CI (or LLOQ/ULOQ), "
      "R^2, status and the proposed outlier wells. The scientist approves, adjusts (exclude wells, fix top / bottom / "
      "Hill slope per compound, relative vs absolute IC50, standard-curve model) or rejects with a comment. Adjustments "
      "are applied by re-running the affected step; the new values are returned: cite those from here on. Call it after "
      "plate_dose_response or plate_protein_quant, before writing tables and the report.",
      {"plate": {"type": "string", "description": "one plate (default: every analyzed plate)"},
       "note": {"type": "string", "description": "one or two sentences for the scientist: what to look at"}})
def review_plate(ws, plate=None, note=None):
    from .tools_review import NO_REVIEWER, _ask
    s = _sess(ws)
    plates = [clean_id_part(plate)] if plate else None
    request = s.review_payload(plates)
    if not request["curves"] and not request["plates"]:
        raise ToolError("nothing to review: run plate_dose_response or plate_protein_quant first")
    if note:
        request["note"] = note
    request, response = _ask(ws, request)
    if response is None:
        return {"decision": None, "instruction": NO_REVIEWER}
    out = {"decision": response["decision"], "comment": response.get("comment")}
    if response["decision"] == "adjust":
        before = {(f.code, tuple(f.samples), f.message) for f in s.findings}
        try:
            results, applied = s.apply_review(response, plates)
        except ValueError as e:
            raise ToolError(f"could not apply the review: {e}") from e
        new = [f for f in s.findings if (f.code, tuple(f.samples), f.message) not in before]
        ws.findings.extend(new)
        ws.reviews[-1]["applied"] = applied
        (ws.out_dir / "reviews.json").write_text(json.dumps(ws.reviews, indent=1, default=str))
        out.update({"applied": applied, "results": results,
                    "findings": [f.to_dict() | {"key": ws.findings.key(f)} for f in new],
                    "instruction": ("Applied as the scientist decided: the steps above were re-run and every stored "
                                    "number now reflects the change. Use these values; say in the report what the "
                                    "scientist changed (excluded wells, constraints, IC50 definition, model)."
                                    if applied else "Nothing changed (the adjustment matched the current analysis).")})
    elif response["decision"] == "reject":
        out["instruction"] = ("Rejected: read the comment, redo the analysis it points to, and call review_plate "
                              "again.")
    else:
        out["instruction"] = "Approved. Continue."
    return out


INTERACTIVE_TOOLS.add("review_plate")


# ------------------------------------------- new versions of a finished run (revise.regate, no model)
PLATE_KINDS = ("plate_wells", "plate_constraints", "plate_ic50", "plate_model", "plate_review")
ANALYSIS_TOOLS = ("plate_dose_response", "plate_protein_quant", "plate_reporter", "plate_qc", "plate_kinetic")


def review_to_changes(response, plate=None):
    """A review_plate response as regate changes (one per kind and plate)."""
    out = []
    for p_, wells in (response.get("exclude_wells") or {}).items():
        out.append({"kind": "plate_wells", "plate": p_, "exclude_wells": list(wells or [])})
    for c, v in (response.get("constraints") or {}).items():
        out.append({"kind": "plate_constraints", "plate": plate, "compound": c,
                    **{k: v.get(k) for k in ("top", "bottom", "hill") if k in v}})
    if response.get("ic50"):
        out.append({"kind": "plate_ic50", "plate": plate, "ic50": response["ic50"]})
    for k, m in (response.get("model") or {}).items():
        out.append({"kind": "plate_model", "plate": plate if k == "standard_curve" else k, "model": m})
    return [{k: v for k, v in c.items() if v is not None or k in ("top", "bottom", "hill")} for c in out]


def _same_plate(change, args):
    return not change.get("plate") or \
        clean_id_part(change["plate"]).lower() == clean_id_part(args.get("plate") or "").lower()


def plate_change_hook(ws, name, args, changes):
    """revise.CHANGE_HOOKS entry: put the scientist's plate changes into a recorded plate tool call."""
    if name not in ANALYSIS_TOOLS:
        return None
    from .revise import _change_key
    todo = []
    for c in changes:
        if c.get("kind") == "plate_review":
            todo += [{**x, "key": _change_key(c)} for x in review_to_changes(c, c.get("plate"))]
        elif c.get("kind") in PLATE_KINDS:
            todo.append(c)
    new, keys = copy.deepcopy(args), set()
    for c in todo:
        if not _same_plate(c, args):
            continue
        k = c["kind"]
        if k == "plate_wells":
            new["exclude_wells"] = sorted(set(c.get("exclude_wells") or [])) or None
        elif k == "plate_constraints" and name == "plate_dose_response":
            cons = dict(c.get("constraints") or {})
            if c.get("compound"):
                cons[c["compound"]] = {x: c.get(x) for x in ("top", "bottom", "hill") if x in c}
            new["constraints"] = merge_constraints(new.get("constraints"), cons)
        elif k == "plate_ic50" and name == "plate_dose_response":
            new["ic50_type"] = c["ic50"]
        elif k == "plate_model" and name == "plate_protein_quant":
            new["model"] = c["model"]
        else:
            continue
        keys.add(_change_key(c))
    if not keys:
        return None
    return {k: v for k, v in new.items() if v is not None}, keys


def _change_line(c):
    p_ = f" on {c['plate']}" if c.get("plate") else ""
    k = c["kind"]
    if k == "plate_wells":
        return f"wells excluded{p_}: {', '.join(c.get('exclude_wells') or []) or 'none'}"
    if k == "plate_constraints":
        fx = ", ".join(f"{x} {'free' if c.get(x) is None else f'= {c[x]:g}'}" for x in ("top", "bottom", "hill") if x in c)
        return f"{c.get('compound', 'all compounds')}{p_}: {fx or 'constraints changed'}"
    if k == "plate_ic50":
        return f"IC50 reported as the {c['ic50']} IC50{p_}"
    if k == "plate_model":
        return f"standard curve{p_}: {c['model']} model"
    return f"plate review{p_}: " + "; ".join(_change_line(x) for x in review_to_changes(c, c.get("plate")))


def _register_with_revise():
    """Register the change hook, its texts and the review tool with revise. revise imports tools (which imports this
    module): if revise itself is mid-import, it is not complete yet and registration is skipped (import agent or
    tools before revise, as web.py does)."""
    import sys
    rev = sys.modules.get("benchanalyst.revise")
    if rev is not None and not hasattr(rev, "CHANGE_HOOKS"):
        return False
    from . import revise as rev
    if plate_change_hook not in rev.CHANGE_HOOKS:
        rev.CHANGE_HOOKS.append(plate_change_hook)
    for k in PLATE_KINDS:
        rev.CHANGE_TEXT[k] = _change_line
    rev.SKIP_ON_REPLAY.add("review_plate")
    return True


_register_with_revise()
