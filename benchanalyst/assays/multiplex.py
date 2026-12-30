"""Multiplex bead immunoassays: Luminex xMAP (xPONENT), Bio-Plex Manager, MSD Discovery Workbench and LEGENDplex.

Several analytes are measured in each well (one bead region, or one MSD spot, per analyte). The analysis is the ELISA
one (assays/elisa.py) done per analyte, with the checks a bead assay needs:

- reading: the instrument's export, recognised by its content (read_any): an xPONENT output CSV (DataType blocks
  Median, Net MFI, Count, Units, Standard Expected Concentration, Dilution Factor, Location/Sample), a Bio-Plex
  Manager export (.xlsx/.csv: Type, Well, Description, FI, FI - Bkgd, Exp Conc ...), an MSD Discovery Workbench
  export (.txt/.csv: Sample, Assay, Well, Spot, Concentration, Signal ...), a generic long table (well, sample,
  analyte, MFI, bead count), or LEGENDplex FCS files (one per well; bead groups A/B on FSC/SSC, bead IDs on the
  classification channel (APC), the reporter (PE) median per bead ID; read with the flow module's FlowIO reader);
- per analyte: background subtraction (mean of the blank wells, or of the zero standard), 4PL and 5PL fits weighted
  1/y^2 with the model chosen by a stated rule (5PL only when an extra-sum-of-squares F test says it fits better,
  p < 0.05, with at least 6 standard levels), back-calculated recovery of each standard, the quantifiable range (the
  longest run of standards with recovery 70-130% and replicate CV <= 20%), and each sample's concentration times its
  dilution with a status: in range, <LLOQ or >ULOQ (never extrapolated);
- checks: low bead counts per region (a setting, default < 50 beads), standards that do not rise steadily
  (refuses that analyte, not the plate), a hook effect (the top standards' signal drops), a high blank, replicate CV,
  an analyte where most samples are out of range, plate-to-plate differences, and analyte names that differ between
  the sheet and the file.

Artifact IDs: mplex/<plate>/<analyte>/... per plate (fit/model, fit/r2, lloq, uloq, standards, curve,
<sample>/conc, <sample>/status), and mplex/<analyte>/<sample>/conc (status) for a sample measured on one plate, which
is what group statistics use. Tables: mplex/samples_long, mplex/samples_wide, mplex/analytes.
"""

import json
import math
import re
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as sps
from scipy.optimize import curve_fit

from ..artifacts import ArtifactStore, clean_id_part
from ..findings import DATA_QUALITY, Finding

# ------------------------------------------------------------------ rules (each one is stated in the methods text)
MIN_BEADS = 50            # beads per region per well; Luminex practice is often 35-50 (a setting: multiplex.min_beads)
RECOVERY = (70.0, 130.0)  # % back-calculated / expected for a standard to bound the quantifiable range
CV_MAX = 20.0             # % replicate CV (standards: part of the range rule; samples: flagged)
MIN_RANGE_LEVELS = 3      # consecutive good standards needed to quantify an analyte
HOOK_DROP = 0.10          # the top standard(s) reading this fraction below the peak standard: a hook effect
MONO_TOL = 0.10           # a fall between consecutive standards larger than this fraction is not noise ...
MONO_FLOOR = 0.02         # ... when the standard it falls from reads above 2% of the top standard (and 3 blank SDs)
R2_WARN = 0.95            # R^2 of log10 MFI
F_ALPHA = 0.05            # 5PL over 4PL only when the F test's p is below this
MIN_5PL_LEVELS = 6
HIGH_BLANK_FRAC = 1.0     # blank MFI at or above the lowest standard's MFI (times this) ...
HIGH_BLANK_ZERO = 0.5     # ... or the fitted curve's zero-concentration MFI below this fraction of the blank
OUT_OF_RANGE_FRAC = 0.5   # an analyte with at least this fraction of samples out of range is flagged
PLATE_SIGNAL_FOLD = 2.0   # the same standard concentration reading this many fold apart on two plates
BRIDGE_FOLD = 1.5         # the same sample's concentration this many fold apart on two plates
WEIGHT_FLOOR = 0.01       # 1/y^2 weights: |y| floored at this fraction of the largest standard signal
MODELS = ("auto", "4pl", "5pl")
FORMATS = ("auto", "xponent", "bioplex", "msd", "long", "legendplex")
FORMAT_NAMES = {"xponent": "Luminex xPONENT output CSV", "bioplex": "Bio-Plex Manager export",
                "msd": "MSD Discovery Workbench export", "long": "long table (well, sample, analyte, MFI, beads)",
                "legendplex": "LEGENDplex FCS files"}

BLANK_RE = re.compile(r"^(background|blank|blk|bkg|bkgd|bg|zero|diluent|assay[\s_]?buffer|buffer)[\s_\-]*0*\d*$", re.I)
STD_RE = re.compile(r"^(standard|stnd|std|cal|calibrator)[\s_\-]*0*(\d+)$", re.I)
CONTROL_RE = re.compile(r"^(control|ctrl|ctl|qc)[\s_\-]*\w*$", re.I)
WELL_RE = re.compile(r"^([A-Pa-p])\s*0?(\d{1,2})$")
LOC_RE = re.compile(r"^\s*\d+\s*\(\s*(\d+)\s*,\s*([A-Pa-p])\s*0?(\d{1,2})")
NON_ANALYTE = {"total events", "notes", "dilution factor", "sampling errors", "location", "sample", "well",
               "description", "type", ""}
GREEK = {"α": "a", "β": "b", "γ": "g", "δ": "d", "κ": "k", "λ": "l", "µ": "u", "μ": "u"}

# data-quality findings a report must name (findings.DATA_QUALITY): the code and the words a report uses for it
DATA_QUALITY.setdefault("multiplex.low_bead_count", ("bead", "count", "region"))
DATA_QUALITY.setdefault("multiplex.analyte_name_mismatch", ("name", "mismatch", "differ", "not in the file",
                                                            "not found", "spelling", "label"))


class MultiplexError(ValueError):
    pass


# ------------------------------------------------------------------ curve models
def four_pl(x, a, b, c, d):
    """a: signal at zero concentration, d: at infinite concentration, c: inflection, b: slope."""
    with np.errstate(over="ignore", invalid="ignore"):
        return d + (a - d) / (1.0 + (np.clip(x, 1e-12, None) / c) ** b)


def five_pl(x, a, b, c, d, g):
    """5PL (Gottschalk & Dunn 2005): the 4PL with an asymmetry g (g = 1 is the 4PL)."""
    with np.errstate(over="ignore", invalid="ignore"):
        return d + (a - d) / np.power(1.0 + np.power(np.clip(x, 1e-12, None) / c, b), g)


def curve_f(model, params, x):
    x = np.asarray(x, float)
    return four_pl(x, *params) if model == "4pl" else five_pl(x, *params)


def curve_inv(model, params, y):
    """Concentration for signal y, or NaN outside the curve's asymptotes (never extrapolated past them)."""
    y = np.asarray(y, float)
    a, d = params[0], params[3]
    g = 1.0 if model == "4pl" else params[4]
    b, c = params[1], params[2]
    with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
        r = np.power((a - d) / (y - d), 1.0 / g) - 1.0
        x = c * np.power(r, 1.0 / b)
    lo, hi = min(a, d), max(a, d)
    return np.where((y > lo) & (y < hi) & (r > 0), x, np.nan)


def _fit_one(model, x, y, sigma):
    a0, d0 = float(np.mean(y[x == x.min()])), float(np.mean(y[x == x.max()]))
    pos = x[x > 0]
    c0 = float(np.exp(np.mean(np.log(pos))))
    span = float(np.ptp(y)) or 1.0
    lo_c, hi_c = pos.min() / 1e3, pos.max() * 1e3
    best, best_res = None, np.inf
    for b0 in (1.0, 0.6, 1.8):
        for g0 in ((1.0,) if model == "4pl" else (1.0, 0.4, 2.5)):
            if model == "4pl":
                fn, p0 = four_pl, [a0, b0, c0, d0]
                lb, ub = [a0 - 10 * span, 0.05, lo_c, d0 - 10 * span], [a0 + 10 * span, 20, hi_c, d0 + 10 * span]
            else:
                fn, p0 = five_pl, [a0, b0, c0, d0, g0]
                lb = [a0 - 10 * span, 0.05, lo_c, d0 - 10 * span, 0.05]
                ub = [a0 + 10 * span, 20, hi_c, d0 + 10 * span, 20]
            p0 = [min(max(v, l_ + 1e-9 * (abs(l_) + 1)), u_ - 1e-9 * (abs(u_) + 1)) for v, l_, u_ in zip(p0, lb, ub)]
            try:
                p, _ = curve_fit(fn, x, y, p0=p0, sigma=sigma, maxfev=40000, bounds=(lb, ub))
            except (RuntimeError, ValueError):
                continue
            res = float(np.sum(((y - fn(x, *p)) / sigma) ** 2))
            if res < best_res:
                best, best_res = p, res
    if best is None:
        return None, np.inf
    return tuple(float(v) for v in best), best_res


def fit_curve(x, y, model="auto", raw=None):
    """Weighted (1/y^2) least squares of signal on concentration. model 'auto': the 4PL unless the 5PL fits
    significantly better (extra-sum-of-squares F test, p < F_ALPHA) and there are >= MIN_5PL_LEVELS levels.
    raw: the measured signals the weights come from (MFI before background subtraction, whose noise is roughly
    proportional to it); default y. Returns {model, params, rss, f_p, rule, n} or raises MultiplexError."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    w = np.asarray(raw, float) if raw is not None else y
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(w) & (x > 0)
    x, y, w = x[ok], y[ok], w[ok]
    levels = len(np.unique(x))
    if levels < 4:
        raise MultiplexError(f"{levels} standard levels with a signal: a curve needs at least 4")
    sigma = np.clip(np.abs(w), max(WEIGHT_FLOOR * float(np.max(np.abs(w))), 1e-6), None)
    p4, r4 = _fit_one("4pl", x, y, sigma)
    p5, r5 = (None, np.inf)
    if model in ("auto", "5pl") and levels >= (5 if model == "5pl" else MIN_5PL_LEVELS):
        p5, r5 = _fit_one("5pl", x, y, sigma)
    n = len(x)
    f_p = None
    if p4 is not None and p5 is not None and n - 5 > 0 and r5 < r4:
        F = (r4 - r5) / (r5 / (n - 5)) if r5 > 0 else np.inf
        f_p = float(sps.f.sf(F, 1, n - 5)) if np.isfinite(F) else 0.0
    if model == "4pl":
        chosen, rule = "4pl", "4PL (chosen by the user)"
    elif model == "5pl":
        chosen, rule = ("5pl", "5PL (chosen by the user)") if p5 is not None else ("4pl", "4PL: the 5PL did not converge")
    elif p5 is not None and f_p is not None and f_p < F_ALPHA:
        chosen, rule = "5pl", f"5PL: fits better than the 4PL (F test p = {f_p:.2g} < {F_ALPHA:g})"
    elif levels < MIN_5PL_LEVELS:
        chosen, rule = "4pl", f"4PL: {levels} standard levels, the 5PL needs >= {MIN_5PL_LEVELS}"
    else:
        chosen, rule = "4pl", ("4PL: the 5PL does not fit significantly better (F test p = "
                               f"{f_p:.2g} >= {F_ALPHA:g})" if f_p is not None else "4PL: the 5PL fits no better")
    if chosen == "4pl" and p4 is None:
        if p5 is None:
            raise MultiplexError("neither the 4PL nor the 5PL fit converged")
        chosen, rule = "5pl", "5PL: the 4PL did not converge"
    params = p4 if chosen == "4pl" else p5
    return {"model": chosen, "params": params, "rss": r4 if chosen == "4pl" else r5, "f_p": f_p, "rule": rule,
            "n": n, "levels": levels}


def _r2_log(y, f):
    ok = (y > 0) & (f > 0)
    if ok.sum() < 3:
        return float("nan")
    ly, lf = np.log10(y[ok]), np.log10(f[ok])
    tot = float(np.sum((ly - ly.mean()) ** 2)) or 1e-12
    return 1.0 - float(np.sum((ly - lf) ** 2)) / tot


# ------------------------------------------------------------------ names
def analyte_id(name):
    s = str(name)
    for k, v in GREEK.items():
        s = s.replace(k, v)
    return clean_id_part(s)


def norm_analyte(name):
    """A name for matching analytes between the sheet and the file: lower case, Greek letters spelled as Latin, no
    bead region in parentheses, no species prefix, letters and digits only."""
    s = str(name).lower()
    for k, v in GREEK.items():
        s = s.replace(k, v)
    s = re.sub(r"\(.*?\)", "", s)
    s = re.sub(r"\b(alpha)\b", "a", s)
    s = re.sub(r"\b(beta)\b", "b", s)
    s = re.sub(r"\b(gamma)\b", "g", s)
    s = re.sub(r"^(human|mouse|rat|hu|mu|h|m)[\s_\-.]+", "", s.strip())
    s = re.sub(r"[^a-z0-9]", "", s)
    s = s.replace("alpha", "a").replace("beta", "b").replace("gamma", "g")
    return s


def _num(v):
    try:
        f = float(str(v).replace(",", "").strip())
        return f if math.isfinite(f) else float("nan")
    except (TypeError, ValueError):
        return float("nan")


def _well(v):
    m = WELL_RE.match(str(v).strip())
    return f"{m.group(1).upper()}{int(m.group(2))}" if m else None


def _std_level(label):
    m = STD_RE.match(str(label).strip())
    return int(m.group(2)) if m else None


def classify(label):
    """blank, standard, control or sample, from a label alone (used when the file has no type column)."""
    s = str(label).strip()
    if BLANK_RE.match(s):
        return "blank"
    if STD_RE.match(s):
        return "standard"
    if CONTROL_RE.match(s):
        return "control"
    return "sample"


def _label_range(labels):
    return ", ".join(labels) if len(labels) <= 4 else f"{labels[0]} ... {labels[-1]} ({len(labels)} levels)"


def _standards_needing_conc(df):
    """{"standards_without_conc": {labels, wells, analytes}} for standard wells (by kind or by name, Standard1,
    Std2, ...) that have no expected concentration for some analyte; {} when every standard has one."""
    st = df[df["kind"] == "standard"]
    miss = st[~np.isfinite(st["expected"].astype(float))]
    if not len(miss):
        return {}
    labels = sorted(set(miss["sample"].astype(str)), key=lambda x: (_std_level(x) is None, _std_level(x) or 0, x))
    analytes = sorted(set(miss["analyte"].astype(str)))
    every = set(analytes) == set(df["analyte"].astype(str))
    return {"standards_without_conc": {
        "labels": labels, "wells": int(miss["well"].nunique()),
        "analytes": "all" if every else analytes,
        "how": "give standards_file (analyte, standard, conc), standards={analyte: {label: conc}} or serial"}}


# ------------------------------------------------------------------ reading
COLS = ["plate", "well", "sample", "kind", "analyte", "mfi", "count", "expected", "dilution", "vendor_conc",
        "vendor_text"]                    # vendor_*: the instrument software's own concentration, when the file has it


class PlateData:
    """One plate as read: a long table (one row per well and analyte) and what the file says about it."""

    def __init__(self, name, fmt, df, units=None, files=(), meta=None):
        self.name, self.fmt = clean_id_part(name), fmt
        for c in COLS:
            if c not in df:
                df[c] = np.nan if c in ("mfi", "count", "expected", "dilution", "vendor_conc") else ""
        df["plate"] = self.name
        self.df = df[COLS].reset_index(drop=True)
        self.units = dict(units or {})
        self.files = list(files)
        self.meta = dict(meta or {})

    @property
    def analytes(self):
        return list(dict.fromkeys(self.df["analyte"]))

    def has_counts(self):
        return bool(self.df["count"].notna().any())


def _sheets(path):
    """[(sheet name, rows)] of a workbook, or [("", rows)] of a text table."""
    from ..tabular import is_excel, rows
    path = Path(path)
    if not is_excel(path) or path.suffix.lower() == ".xls":
        return [("", rows(path))]
    import openpyxl
    from ..tabular import _text
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out = []
    try:
        for ws in wb.worksheets:
            rs = [[_text(c) for c in r] for r in ws.iter_rows(values_only=True)]
            while rs and not any(rs[-1]):
                rs.pop()
            if rs:
                out.append((ws.title, rs))
    finally:
        wb.close()
    return out


def detect_format(rows):
    """The export a table's rows come from, by content: 'xponent', 'bioplex', 'msd', 'long', or None."""
    head = [[c.strip().strip('"').strip() for c in r] for r in rows[:4000]]
    for r in head[:60]:
        if r and r[0].lower() == "program" and any("xponent" in c.lower() for c in r[1:]):
            return "xponent"
    if any(r and r[0].lower().rstrip(":") == "datatype" for r in head):
        return "xponent"
    for r in head[:200]:
        low = {c.lower() for c in r if c}
        if {"type", "well"} <= low and ({"fi", "fi - bkgd", "fi-bkgd"} & low):
            return "bioplex"
        if "sample" in low and "signal" in low and ("assay" in low or "spot" in low) and "well" in low:
            return "msd"
        if low and _long_columns(r):
            return "long"
    return None


def _long_columns(header):
    """Column indices of a generic long table, or None: well, analyte and a signal column are required."""
    low = [c.strip().lower() for c in header]

    def pick(*names, contains=()):
        for n in names:
            if n in low:
                return low.index(n)
        for j, c in enumerate(low):
            if any(k in c for k in contains):
                return j
        return None
    cols = {"well": pick("well", "location", "position"),
            "analyte": pick("analyte", "analyte name", "bead", "target", "assay", "cytokine"),
            "mfi": pick("mfi", "median mfi", "median", "median fi", "signal", "fi", "raw mfi", "mfi (median)",
                        contains=("median",)),
            "count": pick("count", "bead count", "beads", "bead_count", "n beads", "beadct",
                          contains=("bead count", "beads")),
            "sample": pick("sample", "sample id", "sample_id", "description", "name", "sample name"),
            "kind": pick("type", "kind", "role", "sample type", "well_role"),
            "expected": pick("expected", "expected conc", "expected concentration", "exp conc", "standard conc",
                             "expected_conc", "conc", "concentration"),
            "dilution": pick("dilution", "dilution factor", "dil"),
            "plate": pick("plate", "plate name", "plate id", "assay_id")}      # assay_id: nCal's run column
    if cols["well"] is None or cols["analyte"] is None or cols["mfi"] is None:
        return None
    if cols["mfi"] in (cols["analyte"], cols["well"]):
        return None
    return cols


def read_xponent(path, name=None):
    from ..tabular import rows as read_rows
    rows = [[c.strip().strip('"').strip() for c in r] for r in read_rows(path)]
    meta, blocks, cur = {}, {}, None
    for r in rows:
        if not any(r):
            cur = None
            continue
        if r[0].lower().rstrip(":") == "datatype":
            cur = r[1] if len(r) > 1 else ""
            blocks[cur] = []
            continue
        if cur is None:
            if r[0] and len(r) > 1 and r[0] not in meta:
                meta[r[0]] = [c for c in r[1:] if c]
            continue
        blocks[cur].append(r)
    if "Median" not in blocks:
        raise MultiplexError(f"{Path(path).name}: an xPONENT file without a Median block "
                             f"(blocks: {list(blocks)})")

    def per_well(block):
        """{(well, sample): {column: text}} and the analyte columns of a Location/Sample block."""
        rs = blocks.get(block) or []
        if not rs or rs[0][0].lower() != "location":
            return {}, []
        hdr = rs[0]
        cols = [c for c in hdr[2:] if c.strip().lower() not in NON_ANALYTE]
        out = {}
        for r in rs[1:]:
            m = LOC_RE.match(r[0])
            if not m:
                continue
            well = f"{m.group(2).upper()}{int(m.group(3))}"
            out[(well, r[1] if len(r) > 1 else "")] = {h: (r[j] if j < len(r) else "") for j, h in enumerate(hdr)}
        return out, cols
    med, analytes = per_well("Median")
    cnt, _ = per_well("Count")
    dil, _ = per_well("Dilution Factor")
    res, _ = per_well("Result")
    units = {}
    ub = blocks.get("Units") or []
    hdr = next((r for r in ub if r and r[0].lower().rstrip(":") == "analyte"), None)
    urow = next((r for r in ub if r and r[0].lower().rstrip(":") == "units"), None)
    if hdr and urow:
        units = {a: (urow[j] if j < len(urow) else "") for j, a in enumerate(hdr) if j and a}
    # expected concentrations of the standards: a Location/Sample block, or an Analyte: header with one row per label
    exp_name = next((b for b in blocks if "expected" in b.lower() and "conc" in b.lower()), None)
    exp_well, exp_label = {}, {}
    if exp_name:
        eb = blocks[exp_name]
        if eb and eb[0][0].lower() == "location":
            exp_well, _ = per_well(exp_name)
        else:                                  # real files head this table "Reagent" (xPONENT 3.1 and 4.x)
            hdr = next((r for r in eb if r and r[0].lower().rstrip(":") in ("analyte", "sample", "reagent")), None)
            if hdr:
                for r in eb:
                    if r is hdr or not r[0]:
                        continue
                    exp_label[r[0]] = {a: (r[j] if j < len(r) else "") for j, a in enumerate(hdr) if j and a}
    recs = []
    for (well, sample), row in med.items():
        for a in analytes:
            e = exp_well.get((well, sample), {}).get(a, exp_label.get(sample, {}).get(a, ""))
            recs.append({"well": well, "sample": sample, "kind": "", "analyte": a, "mfi": _num(row.get(a)),
                         "count": _num(cnt.get((well, sample), {}).get(a)),
                         "expected": _num(e), "dilution": _num(dil.get((well, sample), {}).get("Dilution Factor")),
                         "vendor_conc": _num(res.get((well, sample), {}).get(a)),
                         "vendor_text": str(res.get((well, sample), {}).get(a, ""))})
    df = pd.DataFrame(recs)
    info = {"program": " ".join(meta.get("Program", [])), "build": " ".join(meta.get("Build", [])),
            "blocks": list(blocks), "min_events": " ".join(meta.get("Samples", [])[1:3])}
    return [PlateData(name or Path(path).stem, "xponent", df, units, [Path(path).name], info)]


def _bioplex_kind(t):
    t = str(t).strip().upper()
    if t in ("B", "BLANK", "BKGD") or re.fullmatch(r"B\d*", t):
        return "blank"
    if re.fullmatch(r"S\d+", t) or t.startswith("STD"):
        return "standard"
    if re.fullmatch(r"C\d+", t) or t.startswith("CTRL"):
        return "control"
    return "sample"


def read_bioplex(path, name=None):
    recs, plate_meta = [], {}
    for sheet, rows in _sheets(path):
        rows = [[c.strip() for c in r] for r in rows]
        analyte = None
        i = 0
        while i < len(rows):
            r = rows[i]
            low = [c.lower() for c in r]
            if r and low and low[0].rstrip(":") == "analyte" and len(r) > 1 and r[1]:
                analyte = r[1]
            hdr_ok = "type" in low and "well" in low and ({"fi", "fi - bkgd", "fi-bkgd"} & set(low))
            if not hdr_ok:
                i += 1
                continue
            col = {c: j for j, c in enumerate(low) if c}
            ja = col.get("analyte")
            this = analyte
            if this is None and ja is None:
                # a single-cell line above the header ("IL-6 (19)") or the sheet's own name
                above = next((x for x in reversed(rows[max(0, i - 3):i]) if sum(bool(c) for c in x) == 1), None)
                this = next(c for c in above if c) if above else (sheet or None)
            if this is None and ja is None:
                raise MultiplexError(f"{Path(path).name}: a Bio-Plex table without an analyte name")
            jcount = next((col[k] for k in ("bead count", "beads", "count", "bead_count") if k in col), None)
            i += 1
            while i < len(rows) and any(rows[i]):
                rr = rows[i]
                g = lambda k: rr[col[k]] if k in col and col[k] < len(rr) else ""   # noqa: E731
                t = g("type")
                if not t or t.lower() == "type":
                    break
                kind = _bioplex_kind(t)
                desc = g("description")
                label = t if kind in ("standard", "blank", "control") or not desc else desc
                fi = _num(g("fi")) if "fi" in col else float("nan")
                net = _num(g("fi - bkgd") or g("fi-bkgd"))
                recs.append({"well": _well(g("well")) or g("well"), "sample": label, "kind": kind,
                             "analyte": rr[ja] if ja is not None and ja < len(rr) else this,
                             "mfi": fi if np.isfinite(fi) else net, "net_given": not np.isfinite(fi),
                             "count": _num(rr[jcount]) if jcount is not None and jcount < len(rr) else float("nan"),
                             "expected": _num(g("exp conc")), "dilution": _num(g("dilution")),
                             "vendor_conc": _num(g("obs conc").lstrip("*")), "vendor_text": g("obs conc")})
                i += 1
    if not recs:
        raise MultiplexError(f"{Path(path).name}: no Bio-Plex result table (Type, Well, FI columns) found")
    df = pd.DataFrame(recs)
    plate_meta["net_given"] = bool(df.pop("net_given").any())
    # Bio-Plex names carry the bead region: "IL-6 (19)" -> "IL-6", region 19 kept in the plate's notes
    regions = {}
    for a in dict.fromkeys(df["analyte"]):
        m = re.match(r"^(.*?)\s*\((\d+)\)\s*$", str(a))
        if m:
            regions[m.group(1)] = int(m.group(2))
    df["analyte"] = [re.sub(r"\s*\(\d+\)\s*$", "", str(a)) for a in df["analyte"]]
    plate_meta["bead_regions"] = regions
    return [PlateData(name or Path(path).stem, "bioplex", df, {}, [Path(path).name], plate_meta)]


def read_msd(path, name=None):
    from ..tabular import rows as read_rows
    rows = [[c.strip() for c in r] for r in read_rows(path)]
    hi = next(i for i, r in enumerate(rows) if {"sample", "signal", "well"} <= {c.lower() for c in r})
    hdr = [c.lower() for c in rows[hi]]
    col = {c: j for j, c in enumerate(hdr) if c}

    def g(r, *ks):
        for k in ks:
            if k in col and col[k] < len(r):
                return r[col[k]]
        return ""
    recs = []
    for r in rows[hi + 1:]:
        if not any(r):
            continue
        smp = g(r, "sample")
        if not smp:
            continue
        exp = _num(g(r, "concentration", "expected concentration"))
        kind = "blank" if BLANK_RE.match(smp) else ("standard" if np.isfinite(exp) else classify(smp))
        recs.append({"plate": g(r, "plate name", "plate"), "well": _well(g(r, "well")) or g(r, "well"), "sample": smp,
                     "kind": kind, "analyte": g(r, "assay", "analyte") or f"spot {g(r, 'spot')}",
                     "mfi": _num(g(r, "signal")), "count": float("nan"), "expected": exp,
                     "dilution": _num(g(r, "dilution")),
                     "vendor_conc": _num(g(r, "calc. concentration", "calc. conc.", "calculated concentration"))})
    if not recs:
        raise MultiplexError(f"{Path(path).name}: no MSD rows under the header")
    df = pd.DataFrame(recs)
    out = []
    plates = [p for p in dict.fromkeys(df["plate"]) if p] or [""]
    for p in plates:
        sub = df[df["plate"] == p].copy() if p else df.copy()
        nm = name or Path(path).stem
        out.append(PlateData(f"{nm}_{p}" if p and len(plates) > 1 else nm, "msd", sub, {}, [Path(path).name],
                             {"plate_name": p}))
    return out


def read_long(path, name=None):
    from ..tabular import rows as read_rows
    rows = [[c.strip() for c in r] for r in read_rows(path)]
    hi = next(i for i, r in enumerate(rows) if _long_columns(r))
    cols = _long_columns(rows[hi])
    recs = []
    for r in rows[hi + 1:]:
        if not any(r):
            continue
        g = lambda k: r[cols[k]] if cols[k] is not None and cols[k] < len(r) else ""   # noqa: E731
        well = _well(g("well")) or g("well")
        if not well or not g("analyte"):
            continue
        smp = g("sample") or well
        k = g("kind").lower()
        kind = ({"standard": "standard", "std": "standard", "s": "standard", "blank": "blank", "b": "blank",
                 "background": "blank", "control": "control", "c": "control", "qc": "control", "sample": "sample",
                 "unknown": "sample", "x": "sample", "u": "sample"}.get(k, "") if k else "")
        recs.append({"plate": g("plate"), "well": well, "sample": smp, "kind": kind, "analyte": g("analyte"),
                     "mfi": _num(g("mfi")), "count": _num(g("count")), "expected": _num(g("expected")),
                     "dilution": _num(g("dilution")), "vendor_conc": float("nan")})
    df = pd.DataFrame(recs)
    out = []
    plates = [p for p in dict.fromkeys(df["plate"]) if p] or [""]
    for p in plates:
        sub = df[df["plate"] == p].copy() if p else df.copy()
        nm = name or Path(path).stem
        out.append(PlateData(f"{nm}_{p}" if p and len(plates) > 1 else (p or nm), "long", sub, {}, [Path(path).name], {}))
    return out


# ---- LEGENDplex: FCS files, one per well
def _find_channel(pnn, pns, want):
    keys = {"fsc": (r"^fsc(-a|-h)?$", r"^fs\b", r"fsc"), "ssc": (r"^ssc(-a|-h)?$", r"^ss\b", r"ssc"),
            "classify": (r"apc(?!-?cy|-?h7|-?fire|-?r700|-?vio)", r"^fl-?4", r"^rl-?1", r"r660", r"670"),
            "reporter": (r"(^|[^a-z])pe(-a|-h|$|[^a-z-])", r"^pe$", r"^fl-?2", r"^yl-?1", r"b585", r"575")}[want]
    for pat in keys:
        hits = [i for i, (n, s) in enumerate(zip(pnn, pns))
                if re.search(pat, n.lower()) or (s and re.search(pat, s.lower()))]
        hits = [i for i in hits if not re.search(r"cy5|cy7|percp|texas|-w$", pnn[i].lower())] or hits
        if len(hits) == 1 or (hits and want in ("fsc", "ssc")):
            return hits[0]
    return None


def _bead_order(bead_id):
    m = re.match(r"^([A-Za-z]+)\s*0*(\d+)$", str(bead_id).strip())
    if not m:
        raise MultiplexError(f"LEGENDplex bead IDs look like A4, B13 (group letter + number), not {bead_id!r}")
    return m.group(1).upper(), int(m.group(2))


def legendplex_events(paths, channels=None):
    """{file stem: (fsc, ssc, classification, reporter) event arrays} and the channel names used."""
    from .flow import FlowSample
    out, used = {}, None
    for p in sorted(map(Path, paths)):
        s = FlowSample(p)
        if channels:
            idx = {k: s.pnn.index(channels[k]) if channels[k] in s.pnn else
                   next((i for i, x in enumerate(s.pns) if x == channels[k]), None) for k in ("fsc", "ssc", "classify", "reporter")}
        else:
            idx = {k: _find_channel(s.pnn, s.pns, k) for k in ("fsc", "ssc", "classify", "reporter")}
        miss = [k for k, v in idx.items() if v is None]
        if miss:
            raise MultiplexError(f"{p.name}: could not find the {', '.join(miss)} channel(s) among {s.pnn}; give "
                                 "channels={fsc, ssc, classify, reporter} (detector names)")
        names = {k: s.pnn[v] for k, v in idx.items()}
        used = used or names
        ev = s.raw_events
        out[s.name] = tuple(ev[:, idx[k]] for k in ("fsc", "ssc", "classify", "reporter"))
    return out, used


def read_legendplex(paths, panel, name="legendplex", layout=None, channels=None, min_posterior=0.9, seed=0):
    """Classify LEGENDplex beads and take the reporter median per bead ID per file.

    Beads A and B are two sizes: a Gaussian mixture on log10 FSC and SSC with one component per size group plus one
    for debris and doublets, fitted on events pooled over the files; the size groups are the two heaviest components
    (A = the smaller). Within each size group the bead IDs differ in the classification channel: a Gaussian mixture
    on log10 APC with one component per bead ID of that group in the panel, ordered by intensity and assigned to the
    IDs in the order of their numbers (A4 < A5 < ... as the kit numbers them). An event is kept when its posterior is
    at least min_posterior and it lies within 3.5 SD of its component (in both steps). Each file is a well; panel maps
    bead IDs to analytes."""
    from sklearn.mixture import GaussianMixture
    if not panel:
        raise MultiplexError("LEGENDplex needs panel={bead ID: analyte} from the kit insert (e.g. {\"A4\": \"IL-5\"})")
    groups = {}
    for bid in panel:
        g, k = _bead_order(bid)
        groups.setdefault(g, []).append((k, bid))
    for g in groups:
        groups[g].sort()
    ev, used = legendplex_events(paths, channels)
    rng = np.random.default_rng(seed)

    def lg(v):
        return np.log10(np.clip(v, 1.0, None))
    pooled = []
    for f, (fs, ss, cl, rp) in ev.items():
        n = len(fs)
        take = rng.choice(n, size=min(n, 3000), replace=False) if n else np.array([], int)
        pooled.append(np.column_stack([lg(fs[take]), lg(ss[take]), lg(cl[take])]))
    P = np.vstack(pooled)
    gnames = sorted(groups)
    size = GaussianMixture(len(gnames) + 1, random_state=seed, n_init=3).fit(P[:, :2])
    heavy = sorted(np.argsort(size.weights_)[::-1][:len(gnames)], key=lambda c: size.means_[c, 0])
    comp_of_group = {g: int(heavy[i]) for i, g in enumerate(gnames)}      # smaller FSC first: A, then B

    def in_size(X, g):
        c = comp_of_group[g]
        post = size.predict_proba(X)[:, c]
        diff = X - size.means_[c]
        md = np.sqrt(np.einsum("ij,jk,ik->i", diff, np.linalg.inv(size.covariances_[c]), diff))
        return (post >= min_posterior) & (md <= 3.5)
    gm = {}
    for g in gnames:
        sel = P[in_size(P[:, :2], g)]
        k = len(groups[g])
        if len(sel) < 10 * k:
            raise MultiplexError(f"LEGENDplex: too few bead {g} events to classify {k} bead IDs")
        m = GaussianMixture(k, random_state=seed, n_init=3).fit(sel[:, 2:3])
        gm[g] = (m, np.argsort(m.means_[:, 0]))
    recs, beads = [], []
    lay = dict(layout or {})
    for f, (fs, ss, cl, rp) in ev.items():
        X = np.column_stack([lg(fs), lg(ss)])
        gsel = {g: in_size(X, g) for g in gnames}
        for g in gnames:
            m, order = gm[g]
            mask = gsel[g]
            lc = lg(cl[mask])
            pr = m.predict_proba(lc[:, None]) if mask.any() else np.zeros((0, len(order)))
            for rank, (num, bid) in enumerate(groups[g]):
                comp = order[rank]
                if len(pr):
                    z = np.abs(lc - m.means_[comp, 0]) / np.sqrt(m.covariances_[comp].ravel()[0])
                    inside = (pr[:, comp] >= min_posterior) & (z <= 3.5)
                else:
                    inside = np.zeros(0, bool)
                vals = rp[mask][inside]
                recs.append({"well": f, "sample": lay.get(f, f), "kind": "", "analyte": panel[bid],
                             "mfi": float(np.median(vals)) if len(vals) else float("nan"), "count": float(len(vals)),
                             "expected": float("nan"), "dilution": float("nan"), "vendor_conc": float("nan")})
                beads.append({"file": f, "bead": bid, "analyte": panel[bid], "events": int(len(vals))})
    centers = []
    for g in gnames:
        m, order = gm[g]
        for rank, (num, bid) in enumerate(groups[g]):
            centers.append({"bead": bid, "analyte": panel[bid], "group": g,
                            "log10_classification_center": round(float(m.means_[order[rank], 0]), 3)})
    df = pd.DataFrame(recs)
    return [PlateData(name, "legendplex", df, {}, [Path(p).name for p in paths],
                      {"channels": used, "bead_centers": centers, "beads": beads, "min_posterior": min_posterior})]


def read_any(path, fmt="auto", name=None):
    """Read one export (not LEGENDplex: see read_legendplex). Returns [PlateData]."""
    from ..tabular import TableError, rows as read_rows
    path = Path(path)
    if fmt == "auto":
        try:
            if path.suffix.lower() in (".xlsx", ".xlsm", ".xls"):
                fmt = next((f for f in (detect_format(rs) for _, rs in _sheets(path)) if f), None)
            else:
                fmt = detect_format(read_rows(path))
        except TableError as e:
            raise MultiplexError(str(e)) from e
        if fmt is None:
            raise MultiplexError(f"{path.name}: not a multiplex export this reader knows (xPONENT CSV, Bio-Plex "
                                 "export, MSD Discovery Workbench export, or a long table with well, analyte and "
                                 "MFI/signal columns)")
    reader = {"xponent": read_xponent, "bioplex": read_bioplex, "msd": read_msd, "long": read_long}.get(fmt)
    if reader is None:
        raise MultiplexError(f"format must be one of {FORMATS}")
    return reader(path, name)


def sniff(path):
    """For folder detection: {"assay": "multiplex", "format", "why", "analytes", "samples"} or None."""
    try:
        plates = read_any(path)
    except Exception:  # noqa: BLE001 - not a multiplex export
        return None
    p = plates[0]
    an = p.analytes
    smp = sorted({s for s, k in zip(p.df["sample"], p.df["kind"]) if k in ("", "sample", "control")
                  and classify(s) in ("sample", "control")})
    return {"assay": "multiplex", "format": p.fmt, "analytes": an[:40], "samples": smp[:200],
            "why": f"{FORMAT_NAMES[p.fmt]}: {len(an)} analytes, {p.df['well'].nunique()} wells"
                   + ("" if p.has_counts() or p.fmt == "msd" else "; no bead counts")}


LEGENDPLEX_WORDS = ("legendplex", "legend plex", "bead-based immunoassay", "bead based immunoassay", "cytometric bead")


def sheet_says_legendplex(text):
    t = (text or "").lower()
    return any(w in t for w in LEGENDPLEX_WORDS)


def folder_is_multiplex(data_dir):
    """Does the folder hold a multiplex export, or FCS files that the sheet calls LEGENDplex?"""
    d = Path(data_dir)
    try:
        files = [p for p in d.iterdir() if p.is_file() and not p.name.startswith(".")]
    except OSError:
        return False
    sheet = next((p for p in files if p.name.lower() in ("experiment.md", "task.md", "sheet.md", "readme.md")), None)
    text = sheet.read_text(errors="replace") if sheet else ""
    if any(p.suffix.lower() == ".fcs" for p in files) and sheet_says_legendplex(text):
        return True
    for p in files:
        if p.suffix.lower() in (".csv", ".txt", ".tsv", ".xlsx") and p.stat().st_size < 50_000_000:
            try:
                from ..tabular import rows as read_rows
                if p.suffix.lower() == ".xlsx":
                    if any(detect_format(rs) for _, rs in _sheets(p)):
                        return True
                elif detect_format(read_rows(p, limit=4000)) in ("xponent", "bioplex", "msd", "long"):
                    return True
            except Exception:  # noqa: BLE001
                continue
    return False


# ------------------------------------------------------------------ standards from the sheet
def read_standards_table(path):
    """A standards table: label + conc (every analyte), label + one column per analyte, or label, analyte, conc rows.
    Returns {label: conc} or {analyte: {label: conc}}."""
    from ..tabular import dataframe
    df = dataframe(path)
    df.columns = [c.strip() for c in df.columns]
    low = {c.lower(): c for c in df.columns}
    lab = next((low[k] for k in ("label", "standard", "level", "name", "sample", "id") if k in low), df.columns[0])
    if "analyte" in low:
        conc = next(low[k] for k in low if "conc" in k or k in ("value", "amount"))
        out = {}
        for _, r in df.iterrows():
            out.setdefault(str(r[low["analyte"]]).strip(), {})[str(r[lab]).strip()] = _num(r[conc])
        return out
    concs = [c for c in df.columns if c != lab and ("conc" in c.lower() or c.lower() in ("value", "amount"))]
    if len(concs) == 1 and len(df.columns) == 2:
        return {str(r[lab]).strip(): _num(r[concs[0]]) for _, r in df.iterrows()}
    out = {}
    for c in df.columns:
        if c == lab:
            continue
        out[c] = {str(r[lab]).strip(): _num(r[c]) for _, r in df.iterrows()}
    return out


def decimal_slips(df):
    """Standards whose expected concentration in the export is off by a power of ten from the rest of their analyte's
    dilution series (a lost decimal point: drLumi's xPONENT export reads 215625 for 215.625 pg/mL in several standards
    of several analytes). Per analyte, log10(expected) is a straight line in the standard's number (Standard1, 2, ...);
    the line is fitted robustly (median slope of neighbours, median offset), and a standard 1-4 decades off it, within
    0.12 decade, is a slip. Returns {(analyte, label): (as read, corrected)}."""
    out = {}
    st = df[(df["kind"] == "standard") & np.isfinite(df["expected"]) & (df["expected"] > 0)]
    for a, g in st.groupby("analyte"):
        lab = {}
        for label, e in zip(g["sample"], g["expected"]):
            m = re.search(r"(\d+)\s*$", str(label))
            if m:
                lab.setdefault(str(label), (int(m.group(1)), float(e)))
        if len(lab) < 5:
            continue
        items = sorted(lab.items(), key=lambda kv: kv[1][0])
        idx = np.array([v[0] for _, v in items], float)
        y = np.log10([v[1] for _, v in items])
        if len(set(idx)) != len(idx):
            continue
        b = float(np.median(np.diff(y) / np.diff(idx)))
        a0 = float(np.median(y - b * idx))
        for (label, (_i, e)), ri in zip(items, y - (a0 + b * idx)):
            k = int(round(ri))
            if 1 <= abs(k) <= 4 and abs(ri - k) < 0.12:
                out[(a, label)] = (e, e / 10 ** k)
    return out


def serial_standards(serial):
    """{"top": 10000 or {analyte: top}, "factor": 4, "levels": ["S1", "S2", ...] from the highest}: the expected
    concentrations of a serial dilution. Returns {label: conc} or {analyte: {label: conc}}."""
    top, factor, levels = serial.get("top"), float(serial.get("factor", 4)), list(serial.get("levels") or [])
    if top is None or not levels:
        raise MultiplexError("serial needs top, factor and levels (labels from the highest standard down)")
    if isinstance(top, dict):
        return {a: {lv: float(t) / factor ** i for i, lv in enumerate(levels)} for a, t in top.items()}
    out = {lv: float(top) / factor ** i for i, lv in enumerate(levels)}
    for z in serial.get("zero") or []:
        out[z] = 0.0
    return out


# ------------------------------------------------------------------ the session
@contextmanager
def _batched(store):
    """Write artifacts.json once after many small artifacts (each store write rewrites it)."""
    orig = store.__dict__.get("save")
    store.save = lambda: None
    try:
        yield
    finally:
        if orig is None:
            del store.save
        else:
            store.save = orig
        store.save()


def _cv(v):
    v = np.asarray(v, float)
    v = v[np.isfinite(v)]
    if len(v) < 2 or np.mean(v) == 0:
        return None
    return float(100 * np.std(v, ddof=1) / abs(np.mean(v)))


def _r(v, k=4):
    if v is None:
        return None
    if isinstance(v, (float, np.floating)):
        return None if not math.isfinite(float(v)) else float(f"{float(v):.{k}g}")
    return v


class MultiplexSession:
    def __init__(self, store: ArtifactStore, resolve=None):
        self.store = store
        self.resolve = resolve or Path
        self.plates: dict[str, PlateData] = {}
        self.ops: list[dict] = []
        self.findings: list[Finding] = []
        self.results: dict[str, dict] = {}       # plate -> analyte -> result
        self.settings = {"min_beads": MIN_BEADS, "recovery": list(RECOVERY), "cv_max": CV_MAX}
        self.excluded_analytes: set[str] = set()
        self.exclude_wells: dict[str, list] = {}
        self.models: dict[str, str] = {}
        self.sheet_analytes: list[str] = []
        self.dilution_notes: list[str] = []
        self.figures = True

    # -- bookkeeping --------------------------------------------------------
    def _record(self, op, **kw):
        self.ops.append({"op": op, **{k: v for k, v in kw.items() if v is not None}})

    def sample_names(self):
        """The experimental samples (not standards, blanks or QC controls): what conditions and labels are about."""
        out = []
        for p in self.plates.values():
            out += [s for s, k in zip(p.df["sample"], p.df["kind"]) if k == "sample"]
        return sorted(set(out))

    def plate(self, name) -> PlateData:
        n = clean_id_part(name)
        if n not in self.plates:
            raise MultiplexError(f"no plate {name!r}; loaded plates: {list(self.plates)}")
        return self.plates[n]

    def analytes(self):
        return list(dict.fromkeys(a for p in self.plates.values() for a in p.analytes))

    # -- load ---------------------------------------------------------------
    def load(self, files, name=None, fmt="auto", layout_file=None, layout=None, standards_file=None, standards=None,
             serial=None, units=None, dilution=None, dilutions=None, analytes=None, panel=None, channels=None,
             min_beads=None):
        files = [files] if isinstance(files, str) else list(files or [])
        if not files:
            raise MultiplexError("give the export file(s) (for LEGENDplex: the FCS files)")
        paths = [self.resolve(f) for f in files]
        lay_map = dict(layout or {})
        if layout_file:
            lay_map.update(_read_layout(self.resolve(layout_file)))
        if fmt == "legendplex" or all(str(f).lower().endswith(".fcs") for f in files):
            plates = read_legendplex(paths, panel, name=name or "legendplex", layout=lay_map, channels=channels)
        else:
            plates = []
            for p in paths:
                got = read_any(p, fmt, name if len(paths) == 1 else None)
                plates += got
        if min_beads is not None:
            self.settings["min_beads"] = float(min_beads)
        exp_tab = None
        if standards_file:
            exp_tab = read_standards_table(self.resolve(standards_file))
        if standards:
            exp_tab = standards
        if serial:
            exp_tab = serial_standards(serial)
        loaded = []
        for p in plates:
            df = p.df
            if lay_map and p.fmt != "legendplex":
                df["sample"] = [lay_map.get(w, s) for w, s in zip(df["well"], df["sample"])]
            if serial and not isinstance(serial.get("top"), dict):
                # one series for every analyte: refused when the file has its own, different ones (it would give
                # every analyte the first analyte's concentrations; the Qwen4 and Claude runs, eval/claude_matrix.py)
                first = (list(serial.get("levels") or []) or [None])[0]
                tops = {a: e for a, smp, e in zip(df["analyte"], df["sample"], df["expected"])
                        if str(smp) == str(first) and np.isfinite(e) and e > 0}
                if len({round(v, 6) for v in tops.values()}) > 1:
                    ex = ", ".join(f"{a} {_r(v)}" for a, v in list(tops.items())[:4])
                    raise MultiplexError(
                        f"{p.name} has its own expected concentrations for each analyte ({first}: {ex}, ...); one "
                        "serial top would give every analyte the same series. Leave serial out: the file's values are "
                        "used, and a standard whose value lost its decimal point is corrected per analyte and "
                        "reported. Or give top per analyte ({analyte: top}).")
            if exp_tab:
                df["expected"] = [self._expected(exp_tab, a, s, e) for a, s, e in
                                  zip(df["analyte"], df["sample"], df["expected"])]
            kinds = []
            for s, k, e in zip(df["sample"], df["kind"], df["expected"]):
                if k:
                    kinds.append("blank" if k == "standard" and e == 0 else k)
                elif np.isfinite(e) and e == 0:
                    kinds.append("blank")
                elif np.isfinite(e):
                    kinds.append("standard")
                else:
                    kinds.append(classify(s))     # a 'standard' label without a value is left out of the fit
            df["kind"] = kinds
            # the file's own expected concentrations: a standard off its series by a power of ten is corrected
            p.decimal_fixes = []
            if not (exp_tab or standards_file):
                for (a, label), (was, now) in sorted(decimal_slips(df).items()):
                    m = (df["analyte"] == a) & (df["sample"].astype(str) == label) & (df["kind"] == "standard")
                    df.loc[m, "expected"] = now
                    p.decimal_fixes.append({"analyte": a, "standard": label, "as_read": _r(was), "corrected": _r(now)})
            # dilution: the call's value replaces the file's
            fdil = df["dilution"].copy()
            if dilutions or dilution is not None:
                dd = {str(k): float(v) for k, v in (dilutions or {}).items()}
                new = [dd.get(s, float(dilution) if dilution is not None else d) if k in ("sample", "control") else d
                       for s, k, d in zip(df["sample"], df["kind"], df["dilution"])]
                diff = sorted({s for s, a, b in zip(df["sample"], fdil, new)
                               if np.isfinite(a) and np.isfinite(b) and a != 1 and abs(a - b) > 1e-9})
                if diff:
                    self.dilution_notes.append(f"{p.name}: the file's dilution factors for {diff[:8]} were replaced "
                                               "by the ones given")
                df["dilution"] = new
            df["dilution"] = [d if np.isfinite(d) and d > 0 else 1.0 for d in df["dilution"]]
            if units:
                p.units = {a: units for a in p.analytes}
            p.df = df
            if p.name in self.plates:
                raise MultiplexError(f"plate {p.name!r} is loaded already; give another name")
            self.plates[p.name] = p
            loaded.append(p.name)
        if analytes:
            self.sheet_analytes = [str(a) for a in analytes]
        self._record("load", _formats=sorted({p.fmt for p in plates}), files=[str(f) for f in files], name=name,
                     fmt=fmt, layout_file=layout_file,
                     layout=layout, standards_file=standards_file, standards=standards, serial=serial, units=units,
                     dilution=dilution, dilutions=dilutions, analytes=analytes, panel=panel, channels=channels,
                     min_beads=min_beads)
        self._rebuild_findings()
        return self.describe(loaded)

    @staticmethod
    def _expected(tab, analyte, sample, old):
        if not isinstance(tab, dict):
            return old
        vals = list(tab.values())
        if vals and all(isinstance(v, dict) for v in vals):        # {analyte: {label: conc}}
            hit = tab.get(analyte)
            if hit is None:
                na = norm_analyte(analyte)
                hit = next((v for k, v in tab.items() if norm_analyte(k) == na), None)
            if hit is None:
                return old
            v = hit.get(str(sample))
            return float(v) if v is not None and np.isfinite(_num(v)) else old
        v = tab.get(str(sample))
        return float(_num(v)) if v is not None and np.isfinite(_num(v)) else old

    def describe(self, names=None):
        out = []
        for n in names or list(self.plates):
            p = self.plates[n]
            df = p.df
            std = df[df.kind == "standard"]
            levels = std.groupby("sample")["expected"].first().sort_values(ascending=False)
            cnt = df["count"].dropna()
            out.append({"plate": n, "format": FORMAT_NAMES.get(p.fmt, p.fmt), "files": p.files,
                        "analytes": p.analytes, "wells": int(df["well"].nunique()),
                        "samples": sorted({s for s, k in zip(df["sample"], df["kind"]) if k == "sample"})[:60],
                        "controls": sorted({s for s, k in zip(df["sample"], df["kind"]) if k == "control"}),
                        "blank_wells": sorted(df[df.kind == "blank"]["well"].unique().tolist()),
                        "standard_levels": {k: _r(v) for k, v in levels.items()} if levels.notna().any() else
                        "none: give standards_file, standards or serial",
                        **_standards_needing_conc(df),
                        "units": sorted(set(p.units.values())) or None,
                        "bead_counts": ({"median": _r(float(cnt.median())), "min": _r(float(cnt.min())),
                                         f"wells_below_{self.settings['min_beads']:g}": int(
                                             (cnt < self.settings["min_beads"]).sum())}
                                        if len(cnt) else "not in this file"),
                        "dilutions": sorted({_r(d) for d, k in zip(df["dilution"], df["kind"]) if k == "sample"}),
                        **({"channels": p.meta.get("channels"), "bead_centers": p.meta.get("bead_centers")}
                           if p.fmt == "legendplex" else {})})
        return {"plates": out, "notes": self.dilution_notes or None,
                "findings_so_far": [f.to_dict() for f in self.findings if f.severity != "info"]}

    # -- analysis ------------------------------------------------------------
    def analyze(self, plates=None, model="auto", models=None, exclude_analytes=None, include_analytes=None,
                exclude_wells=None, recovery=None, cv_max=None, min_beads=None):
        if not self.plates:
            raise MultiplexError("call multiplex_load first")
        if model not in MODELS:
            raise MultiplexError(f"model must be one of {MODELS}")
        if recovery is not None:
            lo, hi = (recovery if isinstance(recovery, (list, tuple)) else (100 - recovery, 100 + recovery))
            self.settings["recovery"] = [float(lo), float(hi)]
        if cv_max is not None:
            self.settings["cv_max"] = float(cv_max)
        if min_beads is not None:
            self.settings["min_beads"] = float(min_beads)
        self.excluded_analytes |= {norm_analyte(a) for a in (exclude_analytes or [])}
        self.excluded_analytes -= {norm_analyte(a) for a in (include_analytes or [])}
        if exclude_wells is not None:
            self.exclude_wells = ({clean_id_part(k): list(v) for k, v in exclude_wells.items()}
                                  if isinstance(exclude_wells, dict) else {"*": list(exclude_wells)})
        for k, v in (models or {}).items():
            if v not in MODELS:
                raise MultiplexError(f"models: {k} -> {v!r}; use one of {MODELS}")
            self.models[norm_analyte(k)] = v
        self.default_model = model
        names = [clean_id_part(p) for p in (plates or list(self.plates))]
        with _batched(self.store):
            self._clear(names)
            for n in names:
                p = self.plate(n)
                self.results[n] = {a: self._analyte(p, a) for a in p.analytes}
            self._store_tables()
        self._record("analyze", plates=plates, model=model, models=dict(self.models) or None,
                     exclude_analytes=sorted(self.excluded_analytes) or None, exclude_wells=exclude_wells,
                     recovery=self.settings["recovery"], cv_max=self.settings["cv_max"],
                     min_beads=self.settings["min_beads"])
        self._rebuild_findings()
        if self.figures:
            self._figure()
        return self.summary(names)

    def _clear(self, names):
        """Forget the stored results of the plates about to be analysed again (an analyte excluded now must not keep
        the concentrations of the previous analysis) and the plate-free IDs, which are rebuilt for every plate."""
        keep = tuple(f"mplex/{pn}/" for pn in self.results if pn not in names)
        for k in [k for k in self.store.items if k.startswith("mplex/") and not (keep and k.startswith(keep))]:
            del self.store.items[k]

    def _wells_out(self, plate):
        return set(self.exclude_wells.get("*", [])) | set(self.exclude_wells.get(plate, []))

    def _analyte(self, p: PlateData, analyte):
        """Fit one analyte on one plate and quantify its samples; stores every number it reports."""
        P = f"mplex/{p.name}/{analyte_id(analyte)}"
        # the file's units (blank when the file leaves them blank: not made up); pg/mL only for files with no units
        units = p.units[analyte] if analyte in p.units else ("" if p.units else "pg/mL")
        drop = self._wells_out(p.name)
        d = p.df[(p.df.analyte == analyte) & ~p.df.well.isin(drop)]
        out = {"plate": p.name, "analyte": analyte, "units": units, "id": P, "flags": [], "samples": [],
               "levels": [], "status": "quantified", "reason": ""}
        min_b = self.settings["min_beads"]
        low = d[d["count"] < min_b]
        out["low_bead_wells"] = sorted(low["well"].tolist())
        out["wells_with_counts"] = int(d["count"].notna().sum())
        out["median_beads"] = _r(float(d["count"].median())) if d["count"].notna().any() else None
        blanks = d[d.kind == "blank"]["mfi"].astype(float)
        blanks = blanks[np.isfinite(blanks)]
        blank = float(blanks.mean()) if len(blanks) else 0.0
        out["blank"] = blank
        out["blank_sd"] = float(blanks.std(ddof=1)) if len(blanks) > 1 else None
        out["blank_source"] = ("blank wells " + ", ".join(sorted(d[d.kind == "blank"]["well"]))) if len(blanks) \
            else "none (no blank or zero-standard wells; no background subtracted)"
        std = d[(d.kind == "standard") & np.isfinite(d["expected"]) & (d["expected"] > 0)]
        levels = []
        for conc, g in std.groupby("expected"):
            raw = g["mfi"].astype(float).to_numpy()
            fin = raw[np.isfinite(raw)]
            levels.append({"label": str(g["sample"].iloc[0]), "conc": float(conc), "wells": g["well"].tolist(),
                           "mfi": fin.tolist(), "mean_net": float(np.mean(fin - blank)) if len(fin) else np.nan,
                           "sd_net": float(np.std(fin, ddof=1)) if len(fin) > 1 else None, "cv_pct": _cv(fin),
                           "hook": False})
        levels.sort(key=lambda r: r["conc"])
        out["levels"] = levels
        excluded = norm_analyte(analyte) in self.excluded_analytes
        means = np.array([r["mean_net"] for r in levels])
        top = float(np.nanmax(means)) if len(means) and np.isfinite(means).any() else 0.0
        noise = max(2 * (out["blank_sd"] or 0.0), 0.01 * top)
        # standards at the background (a long series' lowest levels, often single wells) wander up and down by noise:
        # a fall counts only when the standard it falls from is above this floor (real CDC plates, 10 standards)
        floor = max(3 * (out["blank_sd"] or 0.0), MONO_FLOOR * top)
        # standards: steady rise, a hook at the top, or neither (refused)
        mono_bad, hook_from = [], None
        if len(levels) >= 3 and np.isfinite(means).all():
            k = int(np.argmax(means))
            for i in range(1, k + 1):
                drop_ = means[i - 1] - means[i]
                if drop_ > MONO_TOL * max(abs(means[i - 1]), 1e-9) and drop_ > noise and means[i - 1] > floor:
                    mono_bad.append((levels[i - 1]["label"], levels[i]["label"]))
            if not mono_bad and k < len(levels) - 1:
                fall = (means[k] - means[-1]) / max(means[k], 1e-9)
                if fall > HOOK_DROP and means[k] - means[-1] > noise:
                    hook_from = k + 1
                    for r in levels[k + 1:]:
                        r["hook"] = True
                    out["hook"] = {"peak": levels[k]["label"], "peak_conc": levels[k]["conc"],
                                   "dropped": [r["label"] for r in levels[k + 1:]], "fall_pct": round(100 * fall, 1)}
                elif k < len(levels) - 1:
                    # a plateau that dips a little: later levels after the peak that fall more than noise are a
                    # non-monotonic top; a small dip is plateau noise and stays in the fit
                    pass
        out["blank_vs_lowest"] = (blank / float(np.mean(levels[0]["mfi"])) if levels and levels[0]["mfi"]
                                  and np.mean(levels[0]["mfi"]) > 0 and len(blanks) else None)
        self._store_fit_meta(P, out, units, excluded)
        if excluded:
            out["status"], out["reason"] = "excluded", "excluded by the user (scientist or sheet)"
        elif not levels:
            out["status"], out["reason"] = "refused", "no standards with expected concentrations for this analyte"
        elif mono_bad:
            out["status"] = "refused"
            out["reason"] = ("standard MFIs do not rise steadily with concentration (falls between "
                             + ", ".join(f"{a} and {b}" for a, b in mono_bad[:4])
                             + "): standards swapped, mislabelled or mis-diluted")
            out["mono_bad"] = mono_bad
        if out["status"] == "quantified":
            fit_lv = [r for r in levels if not r["hook"]]
            x = np.concatenate([[r["conc"]] * len(r["mfi"]) for r in fit_lv]) if fit_lv else np.array([])
            raw = np.concatenate([np.asarray(r["mfi"]) for r in fit_lv]) if fit_lv else np.array([])
            y = raw - blank
            want = self.models.get(norm_analyte(analyte), getattr(self, "default_model", "auto"))
            try:
                fit = fit_curve(x, y, want, raw=raw)
            except MultiplexError as e:
                out["status"], out["reason"] = "refused", f"the curve could not be fitted: {e}"
                fit = None
            if fit:
                out.update(model=fit["model"], params=fit["params"], rule=fit["rule"], f_p=fit["f_p"])
                pred = curve_f(fit["model"], fit["params"], x)
                out["r2_log"] = _r2_log(y, pred)
                self._range(out)
        self._store_analyte(P, out, units)
        self._quantify(p, d, out, units)
        return out

    def _range(self, out):
        lo, hi = self.settings["recovery"]
        cvmax = self.settings["cv_max"]
        for r in out["levels"]:
            back = float(curve_inv(out["model"], out["params"], r["mean_net"])) if np.isfinite(r["mean_net"]) else np.nan
            r["back_calc"] = back
            r["recovery_pct"] = 100 * back / r["conc"] if np.isfinite(back) else np.nan
            # replicate CV of the back-calculated concentrations (the MFI CV hides the imprecision of the flat low end,
            # where a few MFI of noise is a large error in concentration); a replicate off the curve fails the level
            if len(r["mfi"]) > 1:
                reps = curve_inv(out["model"], out["params"], np.asarray(r["mfi"]) - out["blank"])
                r["conc_cv_pct"] = _cv(reps) if np.isfinite(reps).all() else float("inf")
            else:
                r["conc_cv_pct"] = None
            r["in_spec"] = bool(not r["hook"] and np.isfinite(r["recovery_pct"]) and lo <= r["recovery_pct"] <= hi
                                and (r["conc_cv_pct"] is None or r["conc_cv_pct"] <= cvmax))
        best = []
        lv = out["levels"]
        for i in range(len(lv)):
            if not lv[i]["in_spec"]:
                continue
            run, gap = [], 0
            for r in lv[i:]:
                if r["in_spec"]:
                    run.append(r)
                    gap = 0
                else:
                    gap += 1
                    if gap > 1:
                        break
            if len(run) > len(best):
                best = run
        for r in lv:
            r["in_range"] = bool(best) and best[0]["conc"] <= r["conc"] <= best[-1]["conc"] and r["in_spec"]
        out["bad_levels"] = [r["label"] for r in lv if not r["in_spec"]]
        if len(best) < MIN_RANGE_LEVELS:
            out["status"] = "refused"
            out["reason"] = (f"fewer than {MIN_RANGE_LEVELS} consecutive standards back-calculate within "
                             f"{lo:g}-{hi:g}% of expected with replicate CV <= {cvmax:g}% ("
                             + ", ".join(f"{r['label']} {_fmt_pct(r['recovery_pct'])}" for r in lv) + ")")
            return
        out["lloq"], out["uloq"] = best[0]["conc"], best[-1]["conc"]
        f = curve_f(out["model"], out["params"], np.array([out["lloq"], out["uloq"]]))
        out["mfi_lloq"], out["mfi_uloq"] = float(f[0]), float(f[1])

    def _quantify(self, p, d, out, units):
        """Each sample (and control): mean net MFI over its wells, status against the range, concentration x dilution
        only when in range."""
        P = out["id"]
        a_id = analyte_id(out["analyte"])
        blank = out["blank"]
        min_b = self.settings["min_beads"]
        dd = d[d.kind.isin(("sample", "control"))]
        # replicates are wells with the same label AND dilution: a sample run as a dilution series (Bio-Plex exports
        # do this) is one row per dilution, named "<sample> (1:<dilution>)"
        series = {s for s, n in dd.groupby("sample")["dilution"].nunique().items() if n > 1}
        for (label, kind, dil), g in dd.groupby(["sample", "kind", "dilution"], sort=False):
            smp = f"{label} (1:{dil:g})" if label in series else label
            raw = g["mfi"].astype(float).to_numpy()
            fin = raw[np.isfinite(raw)]
            net = float(np.mean(fin - blank)) if len(fin) else float("nan")
            cv = _cv(fin)
            dil = float(dil)
            beads = g["count"].astype(float)
            row = {"plate": p.name, "sample": smp, "kind": kind, "analyte": out["analyte"], "wells": ";".join(g["well"]),
                   "net_mfi": _r(net, 6), "cv_pct": _r(cv, 3), "beads_min": _r(float(beads.min())) if beads.notna().any()
                   else None, "low_beads": bool((beads < min_b).any()), "dilution": dil, "conc": None,
                   "conc_text": "", "status": "", "units": units,
                   "vendor_conc": _r(float(g["vendor_conc"].mean())) if g["vendor_conc"].notna().any() else None}
            st = out["status"]
            if st == "excluded":
                row["status"] = "excluded"
            elif st != "quantified":
                row["status"] = "not quantified"
            elif not np.isfinite(net):
                row["status"] = "no reading"
            else:
                rising = out["mfi_uloq"] > out["mfi_lloq"]
                below = net < out["mfi_lloq"] if rising else net > out["mfi_lloq"]
                above = net > out["mfi_uloq"] if rising else net < out["mfi_uloq"]
                if below:
                    row["status"] = "<LLOQ"
                    row["conc_text"] = f"<{out['lloq'] * dil:.4g}"
                elif above:
                    row["status"] = ">ULOQ"
                    row["conc_text"] = f">{out['uloq'] * dil:.4g}"
                else:
                    x = float(curve_inv(out["model"], out["params"], net))
                    if np.isfinite(x):
                        row["status"], row["conc"] = "ok", x * dil
                        row["conc_text"] = f"{x * dil:.4g}"
                    else:
                        row["status"] = "outside curve"
            sid = clean_id_part(smp)
            prov = {"tool": "multiplex_analyze", "wells": g["well"].tolist(), "dilution": dil}
            sprov = dict(prov)          # the sample's limits (dilution applied) for tests that use censored values
            if row["status"] in ("<LLOQ", ">ULOQ") and out.get("lloq") is not None:
                sprov.update(lloq=out["lloq"] * dil, uloq=out["uloq"] * dil)
            self.store.number(f"{P}/{sid}/net_mfi", net, "MFI", f"mean background-subtracted MFI of {smp} "
                              f"({out['analyte']}, {p.name})", prov)
            if cv is not None:
                self.store.number(f"{P}/{sid}/cv_pct", cv, "%", f"replicate MFI CV of {smp} ({out['analyte']})", prov)
            self.store.text(f"{P}/{sid}/status", row["status"], f"quantification status of {smp} ({out['analyte']}, "
                            f"{p.name})", sprov)
            if row["status"] == "ok":
                self.store.number(f"{P}/{sid}/conc", row["conc"], units, f"{out['analyte']} in {smp} (dilution "
                                  f"x{dil:g} applied; {p.name})", prov)
            row["id"] = f"{P}/{sid}/" + ("conc" if row["status"] == "ok" else "status")
            out["samples"].append(row)
        n = {k: sum(1 for r in out["samples"] if r["status"] == k and r["kind"] == "sample")
             for k in ("ok", "<LLOQ", ">ULOQ")}
        out["counts"] = n
        out["n_samples"] = sum(1 for r in out["samples"] if r["kind"] == "sample")
        names = {"ok": "n_in_range", "<LLOQ": "n_below_lloq", ">ULOQ": "n_above_uloq"}
        for k, v in n.items():
            self.store.number(f"{P}/{names[k]}", v, "samples", f"{out['analyte']} samples {k} ({p.name})",
                              {"tool": "multiplex_analyze"})
        out["a_id"] = a_id

    def _store_fit_meta(self, P, out, units, excluded):
        self.store.number(f"{P}/blank_mfi", out["blank"], "MFI", f"mean blank MFI ({out['analyte']}, {out['plate']})",
                          {"tool": "multiplex_analyze", "source": out["blank_source"]})
        if out.get("median_beads") is not None:
            self.store.number(f"{P}/median_beads", out["median_beads"], "beads",
                              f"median beads per well ({out['analyte']}, {out['plate']})", {"tool": "multiplex_load"})

    def _store_analyte(self, P, out, units):
        prov = {"tool": "multiplex_analyze"}
        self.store.text(f"{P}/status", out["status"] + (f": {out['reason']}" if out["reason"] else ""),
                        f"{out['analyte']} on {out['plate']}", prov)
        if out.get("params") is not None:
            self.store.text(f"{P}/fit/model", out["model"], f"{out['analyte']} curve model", {**prov, "rule": out["rule"]})
            for k, v in zip("abcdg", out["params"]):
                self.store.number(f"{P}/fit/{k}", v, "", f"{out['model'].upper()} {k} ({out['analyte']})", prov)
            if np.isfinite(out.get("r2_log", np.nan)):
                self.store.number(f"{P}/fit/r2", out["r2_log"], "", f"R^2 of log10 MFI ({out['analyte']})", prov)
            if out.get("f_p") is not None:
                self.store.number(f"{P}/fit/f_test_p", out["f_p"], "", f"5PL vs 4PL F test p ({out['analyte']})", prov)
            g = np.geomspace(min(r["conc"] for r in out["levels"]) / 2, max(r["conc"] for r in out["levels"]) * 2, 80)
            self.store.table(f"{P}/curve", pd.DataFrame({"conc": g, "net_mfi": curve_f(out["model"], out["params"], g)}),
                             f"fitted curve ({out['analyte']}, {out['plate']})", prov)
        if out.get("lloq") is not None:
            self.store.number(f"{P}/lloq", out["lloq"], units, f"{out['analyte']} LLOQ in the well ({out['plate']})", prov)
            self.store.number(f"{P}/uloq", out["uloq"], units, f"{out['analyte']} ULOQ in the well ({out['plate']})", prov)
        if out["levels"]:
            self.store.table(f"{P}/standards", pd.DataFrame([{
                "label": r["label"], "conc": r["conc"], "n": len(r["mfi"]), "mean_net_mfi": r["mean_net"],
                "sd_mfi": r["sd_net"], "cv_pct": r["cv_pct"], "conc_cv_pct": r.get("conc_cv_pct"),
                "back_calc": r.get("back_calc"),
                "recovery_pct": r.get("recovery_pct"), "in_range": r.get("in_range", False), "hook": r["hook"],
                "wells": ";".join(r["wells"])} for r in out["levels"]]), f"standards ({out['analyte']}, {out['plate']})",
                prov)

    def _store_tables(self):
        rows = [r for res in self.results.values() for o in res.values() for r in o["samples"]]
        long = pd.DataFrame(rows)
        self.store.table("mplex/samples_long", long, "multiplex results, one row per sample and analyte")
        # plate-free IDs for samples measured on one plate (what group statistics use)
        plates_of = {}
        for r in rows:
            plates_of.setdefault((r["sample"], r["analyte"]), set()).add(r["plate"])
        lims = {(o.get("plate"), o.get("analyte")): (o.get("lloq"), o.get("uloq"))
                for res in self.results.values() for o in res.values()}
        for r in rows:
            if r["kind"] != "sample":
                continue
            base = f"mplex/{analyte_id(r['analyte'])}/{clean_id_part(r['sample'])}"
            if len(plates_of[(r["sample"], r["analyte"])]) > 1:
                self.store.text(f"{base}/status", "on several plates: see mplex/<plate>/...")
                continue
            sprov = {"tool": "multiplex_analyze", "plate": r["plate"], "dilution": r["dilution"]}
            lim = lims.get((r["plate"], r["analyte"]))
            if r["status"] in ("<LLOQ", ">ULOQ") and lim and lim[0] is not None:
                sprov.update(lloq=lim[0] * r["dilution"], uloq=lim[1] * r["dilution"])
            self.store.text(f"{base}/status", r["status"], f"{r['analyte']} status of {r['sample']}", sprov)
            if r["status"] == "ok":
                self.store.number(f"{base}/conc", r["conc"], r["units"], f"{r['analyte']} in {r['sample']} "
                                  f"(dilution x{r['dilution']:g} applied)", {"tool": "multiplex_analyze",
                                                                             "plate": r["plate"]})
        if len(long) and (long.kind == "sample").any():
            sub = long[long.kind == "sample"]
            v = [c if s == "ok" else (txt or s) for c, s, txt in zip(sub["conc"], sub["status"], sub["conc_text"])]
            wide = (pd.DataFrame({"plate": sub["plate"], "sample": sub["sample"], "analyte": sub["analyte"], "v": v})
                    .groupby(["plate", "sample", "analyte"], sort=False)["v"].first().unstack("analyte"))
            wide = wide[list(dict.fromkeys(sub["analyte"]))].reset_index()
            wide.columns.name = None
            self.store.table("mplex/samples_wide", wide, "multiplex concentrations, one row per sample (text where out "
                             "of range)")
        summ = []
        for pn, res in self.results.items():
            for a, o in res.items():
                summ.append(self._analyte_row(o))
        self.store.table("mplex/analytes", pd.DataFrame(summ), "multiplex analytes: model, range, sample counts")

    def _analyte_row(self, o):
        return {"plate": o["plate"], "analyte": o["analyte"], "status": o["status"], "reason": o["reason"],
                "model": o.get("model"), "rule": o.get("rule"), "r2_log_mfi": _r(o.get("r2_log")),
                "lloq": _r(o.get("lloq")), "uloq": _r(o.get("uloq")), "units": o["units"],
                "blank_mfi": _r(o["blank"]), "n_samples": o.get("n_samples"),
                "n_in_range": (o.get("counts") or {}).get("ok"), "n_below_lloq": (o.get("counts") or {}).get("<LLOQ"),
                "n_above_uloq": (o.get("counts") or {}).get(">ULOQ"), "median_beads": o.get("median_beads"),
                "low_bead_wells": len(o.get("low_bead_wells") or []),
                "standards_out_of_spec": ";".join(o.get("bad_levels") or []),
                "hook": ";".join((o.get("hook") or {}).get("dropped") or [])}

    # -- findings -------------------------------------------------------------
    def _rebuild_findings(self):
        """Every finding from the current state (loaded plates and the latest analysis), merged across plates."""
        fs: dict[tuple, Finding] = {}
        min_b = self.settings["min_beads"]
        lo, hi = self.settings["recovery"]
        cvmax = self.settings["cv_max"]

        def add(code, sev, analyte, msg, ev):
            key = (code, analyte)
            if key in fs:
                old = fs[key]
                old.message += " " + msg
                old.evidence.setdefault("plates", []).extend(ev.get("plates", []))
                if ["info", "warn", "block"].index(sev) > ["info", "warn", "block"].index(old.severity):
                    old.severity = sev
                return
            fs[key] = Finding(code, sev, msg, [analyte] if analyte else [], ev)
        multi = len(self.plates) > 1
        for pn, p in self.plates.items():
            fixes = getattr(p, "decimal_fixes", None) or []
            if fixes:
                add("multiplex.standard_decimal", "warn", None,
                    f"{len(fixes)} standard concentration(s) in {pn} were off their analyte's dilution series by a "
                    "power of ten (a lost decimal point in the export) and were corrected: "
                    + "; ".join(f"{x['analyte']} {x['standard']} {x['as_read']} -> {x['corrected']}" for x in fixes[:12])
                    + ("; ..." if len(fixes) > 12 else "") + ". Say so in the report.",
                    {"plates": [pn], "fixes": fixes})
        for pn, p in self.plates.items():
            where = f" on {pn}" if multi else ""
            df = p.df[~p.df.well.isin(self._wells_out(pn))]
            if not p.has_counts():
                if p.fmt != "msd":
                    add("multiplex.no_bead_counts", "info", None,
                        f"{pn}: the file has no bead counts, so low bead counts could not be checked.", {"plates": [pn]})
            for a in p.analytes:
                if norm_analyte(a) in self.excluded_analytes:
                    continue
                d = df[df.analyte == a]
                c = d["count"].astype(float)
                lowc = d[c < min_b]
                if len(lowc):
                    frac = len(lowc) / max(int(c.notna().sum()), 1)
                    add("multiplex.low_bead_count", "warn", a,
                        f"{a}{where}: {len(lowc)} of {int(c.notna().sum())} wells have fewer than {min_b:g} beads in "
                        f"its region (median {float(c.median()):.0f}, lowest {float(c.min()):.0f})"
                        + ("; most wells, so the bead region itself failed or was under-loaded: its MFIs are medians "
                           "of few beads and imprecise; exclude the analyte or re-run" if frac >= 0.5 else
                           f"; wells {', '.join(sorted(lowc['well'])[:12])}: their MFIs are imprecise")
                        + f". The threshold is the setting multiplex.min_beads ({min_b:g}; Luminex practice is often "
                        "35-50 beads per region).",
                        {"plates": [pn], "wells": sorted(lowc["well"].tolist())[:96], "fraction": round(frac, 3),
                         "min_beads": min_b})
            has_exp = (df.kind == "standard") & np.isfinite(df["expected"].astype(float))
            if not has_exp.any():
                need = _standards_needing_conc(df).get("standards_without_conc")
                add("multiplex.no_standards", "block", None,
                    f"{pn}: no standard wells with expected concentrations"
                    + (f"; the wells named {_label_range(need['labels'])} ({need['wells']} wells) are standards by "
                       "name but the export gives no concentrations for them" if need else "")
                    + ". Give each standard's concentration per analyte to multiplex_load (standards_file with "
                    "analyte, standard, conc; standards={analyte: {Standard1: conc, ...}}; or serial={top, factor, levels} "
                    "for a dilution series), e.g. from the kit's lot-specific certificate.",
                    {"plates": [pn], **({"standards_without_conc": need} if need else {})})
        # analyte names: the sheet's against the file's
        if self.sheet_analytes:
            have = {norm_analyte(a): a for a in self.analytes()}
            miss = [a for a in self.sheet_analytes if norm_analyte(a) not in have]
            extra = [a for k, a in have.items() if k not in {norm_analyte(x) for x in self.sheet_analytes}]
            if miss:
                close = {m: _closest(m, list(have.values())) for m in miss}
                add("multiplex.analyte_name_mismatch", "warn", None,
                    f"The sheet names analytes the file does not have: {miss}"
                    + "".join(f" ({m!r} may be the file's {c!r})" for m, c in close.items() if c)
                    + f". The file's analytes: {list(have.values())}. Check the panel and the spelling; results are "
                    "reported under the file's names.", {"sheet_only": miss, "file_only": extra, "closest": close})
            elif extra:
                add("multiplex.analyte_name_mismatch", "info", None,
                    f"The file has analytes the sheet does not name: {extra}.", {"file_only": extra})
        for pn, res in self.results.items():
            where = f" on {pn}" if multi else ""
            for a, o in res.items():
                if o["status"] == "excluded":
                    continue
                if o.get("mono_bad"):
                    add("multiplex.standards_not_monotonic", "block", a,
                        f"{a}{where}: the standards' MFIs do not rise steadily with their expected concentrations "
                        f"(falls between {', '.join(f'{x} and {y}' for x, y in o['mono_bad'][:4])}). The standards "
                        "for this analyte may be swapped or mislabelled; this analyte is not quantified (the other "
                        "analytes on the plate are).", {"plates": [pn], "falls": o["mono_bad"]})
                elif o["status"] == "refused":
                    add("multiplex.curve_unusable", "block", a,
                        f"{a}{where}: not quantified: {o['reason']}.", {"plates": [pn]})
                if o.get("hook"):
                    h = o["hook"]
                    add("multiplex.hook_effect", "warn", a,
                        f"{a}{where}: hook effect: the signal falls {h['fall_pct']:g}% from standard {h['peak']} "
                        f"({h['peak_conc']:g}) to the top standard ({', '.join(h['dropped'])} left out of the fit). "
                        "The quantifiable range ends at or below the peak; a sample with very high analyte can read "
                        "falsely low, so re-run high samples at a larger dilution to check.",
                        {"plates": [pn], **h})
                if o["status"] == "quantified":
                    bad = [b for b in o.get("bad_levels") or [] if not any(r["hook"] and r["label"] == b
                                                                             for r in o["levels"])]
                    if bad:
                        add("multiplex.standards_out_of_spec", "info" if len(bad) <= 2 else "warn", a,
                            f"{a}{where}: standards {bad} back-calculate outside {lo:g}-{hi:g}% of expected or "
                            f"have replicate CV > {cvmax:g}%, so they do not bound the quantifiable range.",
                            {"plates": [pn], "standards": bad})
                    if np.isfinite(o.get("r2_log", np.nan)) and o["r2_log"] < R2_WARN:
                        add("multiplex.poor_fit", "warn", a, f"{a}{where}: the {o['model'].upper()} fit explains "
                            f"R^2 = {o['r2_log']:.3f} of log10 MFI (expected >= {R2_WARN}).", {"plates": [pn]})
                    ns = o.get("n_samples") or 0
                    out_n = ns - (o.get("counts") or {}).get("ok", 0)
                    if ns and out_n / ns >= OUT_OF_RANGE_FRAC:
                        c = o["counts"]
                        add("multiplex.most_out_of_range", "warn", a,
                            f"{a}{where}: {out_n} of {ns} samples are outside the quantifiable range "
                            f"{o['lloq']:g}-{o['uloq']:g} {o['units']} ({c['<LLOQ']} <LLOQ, {c['>ULOQ']} >ULOQ); they are "
                            "reported as text, not numbers, and a group comparison on the rest would be biased. "
                            + ("Re-run at a lower dilution or with a more sensitive kit." if c["<LLOQ"] >= c[">ULOQ"]
                               else "Re-run at a higher dilution."), {"plates": [pn], **c})
                    hc = [r["sample"] for r in o["samples"] if r["kind"] == "sample" and r["cv_pct"] is not None
                          and r["cv_pct"] > cvmax and r["status"] == "ok"]
                    if hc:
                        add("multiplex.high_replicate_cv", "warn", a,
                            f"{a}{where}: replicate MFI CV above {cvmax:g}% in {len(hc)} sample(s) ({', '.join(hc[:10])}"
                            f"{'...' if len(hc) > 10 else ''}); a well may be a pipetting error or have few beads.",
                            {"plates": [pn], "samples": hc})
                if _high_blank(o):
                    bvl = o.get("blank_vs_lowest")
                    low_mfi = float(np.mean(o["levels"][0]["mfi"]))
                    zero = (o["blank"] + o["params"][0]) if o.get("params") is not None else None
                    add("multiplex.high_blank", "warn", a,
                        f"{a}{where}: the blank wells read {o['blank']:.0f} MFI, {bvl:.1f}x the lowest standard "
                        f"({o['levels'][0]['label']}, {low_mfi:.0f} MFI)"
                        + (f" and above the curve's own zero-concentration signal ({zero:.0f} MFI)" if zero is not None
                           and zero < o["blank"] else "")
                        + ": high background, or blank wells that are not background (contaminated buffer, carry-over, "
                        "a mislabelled well). Concentrations come from the fitted curve, whose bottom is fitted, but "
                        "samples near the blank cannot be told from background; check the blank wells.",
                        {"plates": [pn], "blank_mfi": o["blank"], "blank_vs_lowest": round(bvl, 3),
                         "curve_zero_mfi": zero})
        for f in self._plate_differences():
            fs[(f.code, tuple(f.samples))] = f
        for n in self.dilution_notes:
            add("multiplex.dilution_replaced", "info", None, n + ".", {})
        self.findings = list(fs.values())
        return self.findings

    def _plate_differences(self):
        out = []
        if len(self.results) < 2:
            return out
        by_a = {}
        for pn, res in self.results.items():
            for a, o in res.items():
                if o["status"] == "quantified":
                    by_a.setdefault(norm_analyte(a), []).append(o)
        for _, os_ in by_a.items():
            if len(os_) < 2:
                continue
            a = os_[0]["analyte"]
            lo = max(o["lloq"] for o in os_)
            hi = min(o["uloq"] for o in os_)
            msgs, ev = [], {"plates": [o["plate"] for o in os_]}
            if hi > lo:
                x = math.sqrt(lo * hi)
                sig = {o["plate"]: float(curve_f(o["model"], o["params"], np.array([x]))[0]) for o in os_}
                pos = [v for v in sig.values() if v > 0]
                if len(pos) >= 2 and max(pos) / min(pos) >= PLATE_SIGNAL_FOLD:
                    msgs.append(f"at {x:.3g} {os_[0]['units']} its standard curves read {max(pos) / min(pos):.1f}-fold "
                                f"apart in MFI ({', '.join(f'{k} {v:.0f}' for k, v in sig.items())}); each plate's "
                                "own curve corrects for this, but check reagent lots and instrument calibration")
                    ev["mfi_at_mid"] = sig
            shared = {}
            for o in os_:
                for r in o["samples"]:
                    if r["status"] == "ok":
                        shared.setdefault(r["sample"], {})[o["plate"]] = r["conc"]
            bridge = {s: v for s, v in shared.items() if len(v) > 1 and max(v.values()) / max(min(v.values()), 1e-12)
                      >= BRIDGE_FOLD}
            if bridge:
                msgs.append("the same sample reads differently on different plates: " + "; ".join(
                    f"{s} " + ", ".join(f"{k} {v:.3g}" for k, v in vv.items()) for s, vv in list(bridge.items())[:6]))
                ev["bridge"] = bridge
            if msgs:
                out.append(Finding("multiplex.plate_difference", "warn",
                                   f"{a}: plate-to-plate difference: " + "; ".join(msgs) + ".", [a], ev))
        return out

    # -- results for the model --------------------------------------------------
    def summary(self, names=None):
        rows = []
        for pn in names or list(self.results):
            for a, o in self.results[pn].items():
                r = self._analyte_row(o)
                r["ids"] = {"lloq": f"{o['id']}/lloq", "uloq": f"{o['id']}/uloq", "model": f"{o['id']}/fit/model",
                            "r2": f"{o['id']}/fit/r2", "status": f"{o['id']}/status",
                            "per_sample": f"mplex/{analyte_id(a)}/<sample>/conc (or /status)"} \
                    if o["status"] == "quantified" else {"status": f"{o['id']}/status"}
                rows.append({k: v for k, v in r.items() if v not in (None, "", [])})
        return {"analytes": rows,
                "rules": {"model": "4PL unless the 5PL fits better (F test p < 0.05, >= 6 levels); 1/y^2 weights",
                          "range": f"longest run of standards with recovery {self.settings['recovery'][0]:g}-"
                                   f"{self.settings['recovery'][1]:g}% and replicate CV <= {self.settings['cv_max']:g}%",
                          "status": "in range: conc x dilution; outside: <LLOQ / >ULOQ text, never extrapolated"},
                "tables": ["mplex/samples_long", "mplex/samples_wide", "mplex/analytes"],
                "how_to_cite": "per sample: mplex/<analyte>/<sample>/conc (number, in range) or /status (text); "
                               "per plate: mplex/<plate>/<analyte>/lloq, uloq, fit/model, fit/r2",
                "excluded_analytes": sorted(self.excluded_analytes) or None}

    # -- review card ------------------------------------------------------------
    def review_payload(self, plates=None):
        cards = []
        for pn in plates or list(self.results):
            for a, o in self.results.get(pn, {}).items():
                curve = []
                if o.get("params") is not None:
                    g = np.geomspace(min(r["conc"] for r in o["levels"]) / 2, max(r["conc"] for r in o["levels"]) * 2, 50)
                    curve = [[_r(float(x)), _r(float(y))] for x, y in zip(g, curve_f(o["model"], o["params"], g))]
                flags = []
                if o.get("hook"):
                    flags.append("hook effect")
                if o.get("mono_bad"):
                    flags.append("standards out of order")
                if o.get("low_bead_wells"):
                    n = len(o["low_bead_wells"])
                    flags.append(f"{n} well{'s' if n > 1 else ''} < {self.settings['min_beads']:g} beads")
                if _high_blank(o):
                    flags.append("high blank")
                ns = o.get("n_samples") or 0
                if o["status"] == "quantified" and ns and (ns - o["counts"]["ok"]) / ns >= OUT_OF_RANGE_FRAC:
                    flags.append("most samples out of range")
                cards.append({"plate": pn, "analyte": a, "status": o["status"], "reason": o["reason"],
                              "model": o.get("model"), "rule": o.get("rule"), "r2": _r(o.get("r2_log")),
                              "lloq": _r(o.get("lloq")), "uloq": _r(o.get("uloq")), "units": o["units"],
                              "blank": _r(o["blank"]), "median_beads": o.get("median_beads"),
                              "chosen_model": self.models.get(norm_analyte(a), "auto"),
                              "counts": o.get("counts"), "n_samples": o.get("n_samples"), "flags": flags,
                              "points": [{"label": r["label"], "conc": _r(r["conc"]), "mfi": _r(r["mean_net"]),
                                          "sd": _r(r["sd_net"]), "recovery_pct": _r(r.get("recovery_pct")),
                                          "cv_pct": _r(r["cv_pct"]), "conc_cv_pct": _r(r.get("conc_cv_pct")),
                                          "in_range": bool(r.get("in_range")),
                                          "hook": r["hook"]} for r in o["levels"]],
                              "curve": curve,
                              "samples": [{"sample": r["sample"], "mfi": r["net_mfi"], "status": r["status"]}
                                          for r in o["samples"] if r["kind"] == "sample"][:96]})
        return {"kind": "multiplex", "title": "Multiplex standard curves",
                "help": "Each analyte's standards (hollow: outside the recovery/CV rule; crosses: left out as a hook) with "
                        "the fitted curve and its quantifiable range (shaded). Untick an analyte to exclude it from the "
                        "results; change a model if the fit looks wrong. The analysis is redone with your choices.",
                "min_beads": self.settings["min_beads"], "recovery": self.settings["recovery"],
                "cv_max": self.settings["cv_max"], "analytes": cards}

    def apply_review(self, response):
        """Exclude / include analytes and change models as the scientist decided; returns (summary, applied)."""
        exc = response.get("exclude_analytes") or []
        inc = response.get("include_analytes") or []
        if isinstance(exc, dict):
            exc = [a for v in exc.values() for a in v]
        if isinstance(inc, dict):
            inc = [a for v in inc.values() for a in v]
        models = {k: v for k, v in (response.get("models") or {}).items() if v in MODELS}
        now = {norm_analyte(a) for a in exc} - self.excluded_analytes
        back = {norm_analyte(a) for a in inc} & self.excluded_analytes
        mchg = {k: v for k, v in models.items() if self.models.get(norm_analyte(k), "auto") != v}
        if not now and not back and not mchg:
            return None, []
        res = self.analyze(exclude_analytes=list(exc), include_analytes=list(inc), models=mchg or None,
                           model=getattr(self, "default_model", "auto"))
        applied = [{"kind": "multiplex_analytes", "exclude": sorted(exc), "include": sorted(inc), "models": mchg}]
        return res, applied

    # -- verify / recipe ---------------------------------------------------------
    def verify(self, ws=None):
        out = list(self._rebuild_findings())
        if self.plates and not self.results:
            out.append(Finding("multiplex.not_analyzed", "info", "plates were loaded but not analyzed "
                               "(multiplex_analyze).", [], {}))
        if not self.sheet_analytes and ws is not None:
            names = sheet_analytes(getattr(ws, "sheet_text", "") or "")
            if names:                          # the sheet's 'Analytes:' line, when the model did not pass them
                self.sheet_analytes = names
                out = list(self._rebuild_findings()) + [f for f in out if f.code == "multiplex.not_analyzed"]
        # the guarantee the report relies on: no number for a sample outside the range
        for pn, res in self.results.items():
            for a, o in res.items():
                for r in o["samples"]:
                    x = self.store.get(f"{o['id']}/{clean_id_part(r['sample'])}/conc")
                    if x is not None and x.kind == "number" and r["status"] != "ok":
                        out.append(Finding("multiplex.extrapolated", "block", f"{a}/{r['sample']}: a number is stored "
                                           f"for a sample with status {r['status']}.", [a], {}))
        return out

    def recipe(self):
        return {"version": 1, "ops": self.ops}

    # -- figure for the step card -----------------------------------------------
    def _figure(self):
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
        except Exception:  # noqa: BLE001
            return
        for pn, res in self.results.items():
            items = list(res.values())
            k = len(items)
            if not k:
                continue
            fig = None
            try:
                # matplotlib's own defaults: a process that drew the final figures has changed the global rcParams
                with plt.style.context("default"):
                    cols = min(4, k)
                    rows_ = math.ceil(k / cols)
                    fig, axes = plt.subplots(rows_, cols, figsize=(2.3 * cols, 1.9 * rows_), squeeze=False)
                    for ax, o in zip(axes.flat, items):
                        _draw_curve(ax, o)
                    for ax in list(axes.flat)[k:]:
                        ax.set_visible(False)
                    fig.tight_layout()
                    self.store.figure(f"mplex/{pn}/fig/curves", fig, f"standard curves ({pn})")
            except Exception:  # noqa: BLE001 - the step card's picture never fails the analysis
                pass
            finally:
                if fig is not None:
                    plt.close(fig)


def _draw_curve(ax, o, fs=7, color="#0072B2"):
    lv = o["levels"]
    ok = [r for r in lv if r["mean_net"] > 0]
    if o.get("lloq") is not None:
        ax.axvspan(o["lloq"], o["uloq"], color="#cccccc", alpha=0.35, lw=0)
    for r in ok:
        if r["hook"]:
            ax.scatter([r["conc"]], [r["mean_net"]], marker="x", s=14, color="#D55E00", zorder=3)
        else:
            ax.scatter([r["conc"]], [r["mean_net"]], s=12, zorder=3, color=color if r.get("in_range") else "white",
                       edgecolors=color, linewidths=0.8)
    if o.get("params") is not None and lv:
        g = np.geomspace(lv[0]["conc"] / 2, lv[-1]["conc"] * 2, 120)
        yy = curve_f(o["model"], o["params"], g)
        m = yy > 0
        ax.plot(g[m], yy[m], color="black", lw=0.7)
    ax.set_xscale("log")
    if ok:
        ax.set_yscale("log")
    st = "" if o["status"] == "quantified" else (" (excluded)" if o["status"] == "excluded" else " (not quantified)")
    ax.set_title(f"{o['analyte']}{st}", fontsize=fs)
    ax.tick_params(labelsize=fs - 1)


def _high_blank(o):
    """The blank reads at or above the lowest standard, or the fitted curve's own signal at zero concentration (the
    blank plus the fitted bottom) is below half the blank and more than 3 blank SDs under it."""
    bvl = o.get("blank_vs_lowest")
    if bvl is None:
        return False
    if bvl >= HIGH_BLANK_FRAC:
        return True
    if o.get("params") is not None:
        zero = o["blank"] + o["params"][0]
        gap = o["blank"] - zero
        return zero < HIGH_BLANK_ZERO * o["blank"] and gap > 3 * (o.get("blank_sd") or 0.0)
    return False


def _fmt_pct(v):
    return f"{v:.0f}%" if v is not None and np.isfinite(v) else "n/a"


def _closest(name, options):
    import difflib
    n = norm_analyte(name)
    got = difflib.get_close_matches(n, [norm_analyte(o) for o in options], n=1, cutoff=0.6)
    if not got:
        return None
    return next(o for o in options if norm_analyte(o) == got[0])


def sheet_analytes(text):
    """Analytes the sheet lists on an 'Analytes:' / 'Panel:' line (comma or semicolon separated), or []."""
    m = re.search(r"^\s*[-*]?\s*(?:analytes?|panel|cytokines?|targets?)\s*(?:\([^)]*\))?\s*[:=]\s*(.+)$", text or "",
                  re.I | re.M)
    if not m:
        return []
    items = [re.sub(r"[`*_.]+$", "", x.strip(" .`*")) for x in re.split(r"[,;]| and ", m.group(1))]
    return [x for x in items if x and len(x) <= 30 and not re.match(r"^\d", x)]


def _read_layout(path):
    """A plate map: well -> label (a 96-well grid or a well,label table), or file -> label for LEGENDplex."""
    from ..tabular import dataframe
    df = dataframe(path)
    low = {c.lower().strip(): c for c in df.columns}
    if "file" in low:
        lab = next((low[k] for k in ("sample", "label", "name") if k in low), df.columns[-1])
        return {Path(str(f)).stem: str(v).strip() for f, v in zip(df[low["file"]], df[lab])}
    from .elisa import ElisaError, read_grid_or_long
    try:
        got = read_grid_or_long(path, "label")
    except ElisaError as e:
        raise MultiplexError(str(e)) from e
    return {w: v for w, v in got.items() if v}


# ------------------------------------------------------------------ replay
def replay(recipe, data_dir, store: ArtifactStore, figures=False) -> MultiplexSession:
    """Re-run a recorded multiplex analysis on the same files, without the model."""
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "assays" in recipe:
        recipe = recipe["assays"]["multiplex"]
    root = Path(data_dir)
    s = MultiplexSession(store, resolve=lambda n: root / n)
    s.figures = figures
    for op in recipe["ops"]:
        kw = {k: v for k, v in op.items() if k != "op" and not k.startswith("_")}
        if op["op"] == "load":
            s.load(**kw)
        elif op["op"] == "analyze":
            exc = kw.pop("exclude_analytes", None)
            s.excluded_analytes = set(exc or [])
            s.analyze(**kw)
    return s


# ------------------------------------------------------------------ methods
def methods_text(recipe):
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "assays" in recipe:
        recipe = (recipe.get("assays") or {}).get("multiplex") or {"ops": []}
    ops = recipe.get("ops", [])
    loads = [o for o in ops if o["op"] == "load"]
    an = [o for o in ops if o["op"] == "analyze"]
    if not loads:
        return ""
    s = []
    fmts = sorted({FORMAT_NAMES.get(f, f) for o in loads for f in (o.get("_formats") or [o.get("fmt", "auto")])})
    s.append(f"Multiplex immunoassay data ({', '.join(fmts)}; files {', '.join(f for o in loads for f in o['files'][:6])}"
             f"{' ...' if sum(len(o['files']) for o in loads) > 6 else ''}) were analyzed per analyte in BioAnalyst.")
    if any(o.get("panel") for o in loads):
        s.append("LEGENDplex beads were classified from the FCS files (read with FlowIO): bead groups A and B by a "
                 "Gaussian mixture on log10 forward and side scatter with one component per bead group and one for "
                 "debris and doublets (the two heaviest components taken as A and B, A the smaller), and bead IDs "
                 "within each group by a Gaussian mixture on the log10 classification (APC) channel with one component "
                 "per bead ID, ordered by intensity; both mixtures were fitted on events pooled across files (scikit-"
                 "learn), and an event was kept when its posterior was at least 0.9 and it lay within 3.5 SD of its "
                 "component. The reporter (PE) median of each bead ID in each file was used as its MFI, and its event "
                 "count as the bead count.")
    stds = []
    for o in loads:
        if o.get("serial"):
            sr = o["serial"]
            stds.append(f"a {sr.get('factor', 4):g}-fold serial dilution from {sr.get('top')} ({', '.join(sr['levels'])})")
        elif o.get("standards_file") or o.get("standards"):
            stds.append("the concentrations given in the experiment's standards table")
    s.append("Standard concentrations were taken from " + ("; ".join(stds) if stds else "the export file") + ".")
    if an:
        o = an[-1]
        lo, hi = o.get("recovery") or RECOVERY
        cv = o.get("cv_max", CV_MAX)
        mb = o.get("min_beads", MIN_BEADS)
        mdl = o.get("model", "auto")
        s.append("For each analyte, the mean MFI of the blank wells (or of the zero standard) was subtracted from every "
                 "well. Standards whose MFI fell by more than "
                 f"{100 * MONO_TOL:g}% between consecutive concentrations below the peak standard, from a standard "
                 f"reading above the noise floor (3 blank SDs or {100 * MONO_FLOOR:g}% of the top standard's signal), "
                 "were taken as out of order (swapped or mislabelled) and the analyte was not quantified; a fall of more than "
                 f"{100 * HOOK_DROP:g}% from the peak standard to the top standard was taken as a hook effect and the "
                 "standards above the peak were left out of the fit. "
                 + ("Four- and five-parameter logistic curves (4PL; 5PL, Gottschalk and Dunn 2005) were fitted to the "
                    "background-subtracted replicate wells by least squares with 1/y^2 weights, y the measured MFI "
                    f"(floored at {100 * WEIGHT_FLOOR:g}% of the largest standard MFI); the 5PL was used only when an "
                    f"extra-sum-of-squares F test favoured it (p < {F_ALPHA:g}) with at least {MIN_5PL_LEVELS} standard "
                    "levels, otherwise the 4PL" if mdl == "auto" else
                    f"A {mdl.upper()} curve was fitted to the replicate wells by least squares with 1/y^2 weights")
                 + (f" (models set per analyte: {', '.join(f'{k} {v}' for k, v in o['models'].items())})"
                    if o.get("models") else "") + ". "
                 f"Each standard was back-calculated from its mean MFI; the quantifiable range was the longest run of "
                 f"consecutive standards with {lo:g}-{hi:g}% recovery and a CV of the replicates' back-calculated "
                 f"concentrations of at most {cv:g}% (one "
                 f"failing standard inside a run was tolerated), and at least {MIN_RANGE_LEVELS} such standards were "
                 "required to quantify an analyte. Samples were interpolated from their mean background-subtracted MFI "
                 "and multiplied by their dilution factor; samples outside the range were reported as below the lower "
                 "or above the upper limit of quantification (<LLOQ, >ULOQ), never extrapolated. "
                 f"Wells with fewer than {mb:g} beads in an analyte's region, sample replicate MFI CV above {cv:g}%, a "
                 "blank at or above the lowest standard's MFI or more than twice the fitted curve's own signal at "
                 "zero concentration, analytes with at least "
                 f"{100 * OUT_OF_RANGE_FRAC:g}% of samples out of range, and, across plates, standard curves "
                 f"{PLATE_SIGNAL_FOLD:g}-fold apart or the same sample {BRIDGE_FOLD:g}-fold apart were flagged.")
        if o.get("exclude_analytes"):
            s.append("Analytes excluded from the results: " + ", ".join(o["exclude_analytes"]) + ".")
        if o.get("exclude_wells"):
            s.append(f"Wells excluded: {o['exclude_wells']}.")
    return " ".join(s)


REFERENCES = {
    "gottschalk": "Gottschalk PG, Dunn JR. The five-parameter logistic: a characterization and comparison with the "
                  "four-parameter logistic. Anal Biochem. 2005;343(1):54-65.",
    "findlay": "Findlay JWA, Dillard RF. Appropriate calibration curve fitting in ligand binding assays. AAPS J. "
               "2007;9(2):E260-E267.",
}


# ------------------------------------------------------------------ the agent's prompt note
PROMPT_NOTE = """

The data folder holds a multiplex immunoassay (Luminex xPONENT / Bio-Plex / MSD export, or LEGENDplex FCS files):
- Use the multiplex_ tools, not elisa_analyze or flow_ tools. multiplex_load the export (format from the contents;
  LEGENDplex: the FCS files with panel={bead ID: analyte} from the kit insert, and layout_file mapping files to
  samples), with the standards when the file lacks them (standards_file, standards, or serial={top, factor, levels from
  the highest}), the sample dilution from the sheet, and analytes= the sheet's analyte names (checked against the
  file). Then multiplex_analyze (model 'auto' chooses 4PL or 5PL by a stated rule; it refuses analytes whose standards
  are out of order, not the plate). Cite mplex/<analyte>/<sample>/conc (in range) or .../status (<LLOQ, >ULOQ: text,
  never a number), and mplex/<plate>/<analyte>/lloq, uloq, fit/model per analyte.
- Bead counts below the setting (multiplex.low_bead_count), a hook effect, a high blank and most samples out of range
  are data problems: name each in the report with the analyte and how it was handled. A refused analyte has no
  concentrations: say so, do not report its numbers.
- multiplex_write_table writes the long (one row per sample and analyte) or wide table (one row per sample); group
  statistics with multiplex_compare_groups (after record_conditions), which skips analytes with most samples out of
  range. With someone present, call review_multiplex after multiplex_analyze and before writing tables.
"""


def prompt_note(data_dir):
    try:
        return PROMPT_NOTE if folder_is_multiplex(data_dir) else ""
    except Exception:  # noqa: BLE001 - a hint for the prompt; never fail a run over it
        return ""
