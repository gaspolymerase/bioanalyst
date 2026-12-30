"""Plate-reader assays: absorbance, fluorescence and luminescence plates (96, 384 or 1536 wells).

One session holds every plate of an analysis (ws.assays["platereader"]). A plate is one or
more reads (a single absorbance read, or firefly and renilla reads of a dual-luciferase
plate) and a plate map that gives each well a role:

    blank      no cells / no protein: its mean is subtracted from every well of that read
    vehicle    negative control (DMSO, untreated): 100% viability, the fold-change reference
    positive   positive control (max kill, lysis): 0% viability; with vehicle it gives Z'
    compound   a test compound at a concentration (dose-response)
    standard   a protein standard at a known concentration
    sample     anything else (a lysate, a reporter condition)

Analyses, each storing every number it computes under plate/<plate>/...:

    dose_response   viability/cytotoxicity (MTT, CellTiter-Glo, resazurin): blank-subtract,
                    normalize to vehicle (100%) and positive control (0%), fit a 4PL per
                    compound; relative IC50 (curve midpoint) and absolute IC50 (dose giving 50%
                    viability), both stored, one chosen as the primary ic50; 95% CI, Hill slope,
                    top, bottom, R^2, AUC. Prism-style constraints (fixed top/bottom/Hill, per
                    compound or plate-wide) and shared parameters (one global fit). An IC50 outside
                    the tested doses is stored as text "> 10 uM" / "< 0.001 uM", never as an
                    extrapolated number; a curve that does not reach a plateau is flagged.
    protein_quant   any standard curve (BCA/Bradford, ELISA-like): linear, quadratic (auto: by an
                    extra-sum-of-squares F-test), 4PL or 5PL, with Prism weightings; LLOQ/ULOQ from
                    back-calculated recovery (80-120%) and CV (<= 20%); samples outside are
                    <LLOQ/>ULOQ, not extrapolated; dilution factors applied.
    reporter        luciferase or dual-luciferase (firefly/renilla per well), fold over control.
    kinetic         time series per well (load_kinetic): Vmax over a sliding or fixed window, lag
                    time, time to threshold, growth rate and doubling time on ln(signal).
    qc              Z'-factor, replicate CV, saturated wells, edge effect, high blank.

Outlier wells (ROUT Q = 1% by default, or Grubbs) are only ever PROPOSED, as the finding
plate.outlier_wells; a well leaves a calculation only through exclude_wells (or the scientist's
review, review_payload / apply_review, which re-runs the step with the change).

Readers: a CSV/TSV with a well grid (rows A-H x 1-12 or A-P x 1-24; reader metadata around
it is skipped; several grids in one file are separate reads, "file.csv#2" is the second) or a
long table with a well column (A1, A01) and one column per read.

Plate map: a long table with a `well` column and any of role/type, name (sample, compound,
label), conc (concentration, dose), dilution; or a label grid like the ELISA one, where
"CMP-A@0.3" means compound CMP-A at 0.3 and BLANK/VEH/DMSO/POS/STD1... are recognized.
"""

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats as sps
from scipy.optimize import curve_fit

from ..artifacts import ArtifactStore, clean_id_part
from ..findings import Finding

# row labels A-Z then AA-AF (1536-well plates have 32 rows)
ROWS = "ABCDEFGHIJKLMNOP"                       # 96 and 384 wells
ROW_LABELS = [chr(65 + i) for i in range(26)] + ["A" + chr(65 + i) for i in range(6)]
ROW_INDEX = {r: i for i, r in enumerate(ROW_LABELS)}
FORMATS = {96: (8, 12), 384: (16, 24), 1536: (32, 48)}
WELL_RE = re.compile(r"^([Aa][A-Fa-f]|[A-Za-z])\s*0?(\d{1,2})$")
OVERFLOW = {"OVRFLW", "OVER", "OVERFLOW", "SAT", "SATURATED", "****", "RANGE?", "HIGH"}
ROLE_WORDS = {
    "blank": ("blank", "blk", "bkg", "background", "medium", "media", "no cells", "nocells", "buffer"),
    "vehicle": ("vehicle", "veh", "dmso", "neg", "negative", "negative control", "nc", "untreated", "control",
                "ctrl", "mock", "max", "100%"),
    "positive": ("pos", "positive", "positive control", "pc", "max kill", "maxkill", "kill", "lysis", "triton",
                 "min", "0%"),
    "standard": ("standard", "std", "calibrator", "cal"),
    "compound": ("compound", "cmpd", "drug", "dose", "test", "treatment"),
    "sample": ("sample", "unknown", "unk", "lysate"),
    "empty": ("empty", "", "-", "na", "n/a", "none", "unused"),
}
NAME_ROLE_RE = [   # roles recognized from a label when the map has no role column
    ("blank", re.compile(r"^(blank|blk|bkg|background|medium|media|no[_ ]?cells?)\d*$", re.I)),
    ("vehicle", re.compile(r"^(vehicle|veh|dmso|neg(ative)?([_ ]?ctrl|[_ ]?control)?|nc|untreated|mock)\d*$", re.I)),
    ("positive", re.compile(r"^(pos(itive)?([_ ]?ctrl|[_ ]?control)?|pc|max[_ ]?kill|kill|lysis|triton)\d*$", re.I)),
    ("standard", re.compile(r"^(std|standard|cal|calibrator)[_ \-]?\d*$", re.I)),
]
# labels that look like numbered standards (s1, S 2, std3, Std-4, cal5) but, for the short "s" form, could as well be
# samples: taken as standards only when a standards table names them (load or protein_quant standards=)
STD_LIKE_RE = re.compile(r"^(s|std|standard|cal|calibrator)[_ \-]?\d+$", re.I)

# Saturation. A reader at its ceiling reports an overflow marker (OVRFLW, Range?, ...) or clips to one value, so with
# no reader_max given the ceiling is, in order: a maximum the export states ("Max OD: 4.0"), a plateau of identical
# top readings (inferred from the data), else the default below. A spread of values near 4 OD is a measurement, not
# saturation (Gen5/Epoch report up to ~4.2 OD); kept readings above ABS_HIGH_OD are flagged, not dropped.
DEFAULT_READER_MAX = {"absorbance": 5.0}   # OD: above any absorbance reader's range; fluor./lum. depend on the reader
ABS_HIGH_OD = 4.0           # kept absorbance readings above this are flagged (outside most readers' linear range)
PLATEAU_MIN_WELLS = 3       # >= 3 wells at one identical top value is a clipped ceiling ...
PLATEAU_MIN_ABS = 2.0       # ... (absorbance: only at OD >= 2; 2 wells suffice when the value is round, e.g. 4.000)
CV_WARN = 15.0              # % replicate CV
ZPRIME_WARN = 0.5           # Z' below this: marginal assay window
ZPRIME_BLOCK = 0.0          # Z' below this: controls overlap, no usable window
EDGE_DIFF_WARN = 0.10       # outer vs inner wells of one condition differ by > 10% ...
EDGE_MIN_GROUPS = 3         # ... in at least this many conditions ...
EDGE_SIGN_FRAC = 0.8        # ... nearly all in the same direction
LOW_SIGNAL_FRAC = 0.10      # groups below 10% of the signal window are too close to background for CV/edge
WINDOW_MIN = 3.0            # vehicle (or top standard) / blank below this: blank too high
PLATEAU_FRAC = 0.8          # a plateau is reached when the curve has covered 80% of its transition ...
PLATEAU_STEP = 10.0         # ... and the two outermost doses differ by under 10 percentage points
MIN_SPAN = 25.0             # a fitted response span under 25 points is no curve at all
MIN_DOSES = 4
DR_R2_WARN = 0.90
NO_CURVE_R2 = 0.50          # 4PL R^2 below this: no curve, no IC50 number
PROTEIN_R2_WARN = 0.98
F_TEST_P = 0.05             # quadratic standard curve only when it fits significantly better
LOW_NORMALIZER_FRAC = 0.10  # renilla below 10% of the plate median: transfection failed in that well


_CEIL_SRC = {"reader_max": "reader_max given", "export": "maximum stated in the export",
             "plateau": "a plateau of identical top readings", "default": "default ceiling"}


class PlateError(ValueError):
    pass


@dataclass
class WellInfo:
    role: str
    name: str
    conc: float | None = None
    dilution: float | None = None

    def key(self):
        return (self.role, self.name, self.conc)

    def label(self):
        return self.name if self.conc is None else f"{self.name}@{self.conc:g}"


# ------------------------------------------------------------------ reading
def _cells(path):
    """The file's cells, padded to a rectangle (CSV/TSV text or an Excel workbook, sheets in order)."""
    from ..tabular import TableError, padded
    try:
        return padded(path)
    except TableError as e:
        raise PlateError(str(e)) from e


def _grid_blocks(cells):
    """[(row of A, label column, n rows)] for every well grid in the file, in file order."""
    blocks, i = [], 0
    ncol = len(cells[0]) if cells else 0
    while i < len(cells):
        found = None
        for j in range(min(3, ncol)):
            if cells[i][j].upper() != "A":
                continue
            n = 0
            while i + n < len(cells) and n < 32 and cells[i + n][j].upper() == ROW_LABELS[n]:
                n += 1
            if n >= 8:
                found = (i, j, 32 if n == 32 else 16 if n >= 16 else 8)
                break
        if found:
            blocks.append(found)
            i += found[2]
        else:
            i += 1
    return blocks


def _cast(v, kind):
    if kind == "label":
        return str(v).strip()
    s = str(v).strip().replace(",", "")
    if s.upper() in OVERFLOW or s.startswith(">"):
        return float("inf")
    try:
        return float(s)
    except ValueError:
        return float("nan")


def split_spec(spec):
    """'file.csv#2' -> ('file.csv', 2); 'file.csv' -> ('file.csv', 1)."""
    m = re.match(r"^(.*)#(\d+)$", str(spec))
    return (m.group(1), int(m.group(2))) if m else (str(spec), 1)


def read_plate(path, kind="number", block=1):
    """{well: value} from a grid export or a long table. block: which grid in the file (1-based),
    or which value column after the well column for a long table."""
    path = Path(path)
    cells = _cells(path)
    if not cells:
        raise PlateError(f"{path.name} is empty")
    ncol = len(cells[0])
    # a grid (row labels A, B, C, ... down one of the first columns) wins: labels in a plate-map grid such as
    # L01 or A1 would otherwise pass for a column of well names
    blocks = _grid_blocks(cells)
    if not blocks:
        # long table: a column of well names
        for j in range(ncol):
            col = [r[j] for r in cells]
            hits = [i for i, c in enumerate(col) if WELL_RE.match(c)]
            if len(hits) < 8:
                continue
            value_cols = [k for k in range(j + 1, ncol) if any(cells[i][k] != "" for i in hits)]
            if len(value_cols) < block:
                raise PlateError(f"{path.name}: read #{block} asked for, the table has {len(value_cols)} value column(s)")
            k = value_cols[block - 1]
            out = {}
            for i in hits:
                m = WELL_RE.match(col[i])
                if cells[i][k] != "":
                    out[f"{m.group(1).upper()}{int(m.group(2))}"] = _cast(cells[i][k], kind)
            return out
        raise PlateError(f"{path.name}: no well grid (rows A-H or A-P) or well column found")
    if block > len(blocks):
        raise PlateError(f"{path.name}: read #{block} asked for, the file has {len(blocks)} grid(s)")
    i0, j0, nrow = blocks[block - 1]
    ncols = FORMATS[{8: 96, 16: 384, 32: 1536}[nrow]][1]
    header = cells[i0 - 1] if i0 > 0 else None
    colmap = {}
    if header is not None:
        for j in range(j0 + 1, ncol):
            h = header[j]
            if h.isdigit() and 1 <= int(h) <= ncols:
                colmap[j] = int(h)
    if not colmap:
        colmap = {j: j - j0 for j in range(j0 + 1, min(j0 + 1 + ncols, ncol))}
    out = {}
    for r in range(nrow):
        for j, c in colmap.items():
            v = cells[i0 + r][j]
            if v != "":
                out[f"{ROW_LABELS[r]}{c}"] = _cast(v, kind)
    return out


_CEIL_RE = re.compile(r"^\s*(max(imum)?[ _.]*(od|abs(orbance)?|value|signal|rlu|rfu|reading|range)|upper[ _]+(limit|range)"
                      r"|saturation([ _]+(value|limit|level))?|overflow([ _]+(value|limit|level))?)\s*[:=]?\s*"
                      r"(?P<v>\d+(\.\d+)?)?\s*(od|rlu|rfu)?\s*$", re.I)


def export_ceiling(path):
    """The reader maximum an export states (a cell 'Max OD: 4.0', or 'Max OD' with the number in the next cell),
    else None."""
    try:
        cells = _cells(Path(path))
    except PlateError:
        return None
    for row in cells[:400]:
        for j, c in enumerate(row):
            m = _CEIL_RE.match(str(c)) if c else None
            if not m:
                continue
            v = m.group("v")
            if v is None:
                nxt = next((x for x in row[j + 1:] if str(x).strip() != ""), None)
                v = _num_or_none(nxt) if nxt is not None else None
            v = _num_or_none(v)
            if v is not None and v > 0:
                return v
    return None


def plateau_ceiling(values, readout="absorbance"):
    """The clipped ceiling of a read, inferred from the data: its top value shared exactly by
    >= PLATEAU_MIN_WELLS wells (2 when the value is round, as 4.000 or 65535), else None. Values spread near the
    top (4.11, 4.14, 4.20) are measurements, not a plateau."""
    v = np.array([x for x in values if x is not None and np.isfinite(x)], float)
    if len(v) < 3 or len(np.unique(v)) < 3:
        return None
    top = float(v.max())
    n = int(np.sum(np.isclose(v, top, rtol=1e-9, atol=0)))
    if readout == "absorbance" and top < PLATEAU_MIN_ABS:
        return None
    return top if n >= PLATEAU_MIN_WELLS or (n >= 2 and _round_ceiling(top, readout)) else None


def _round_ceiling(top, readout):
    """A value a reader clips to: 4.0 / 3.5 OD, or a detector maximum such as 65535 or 999999 counts."""
    if readout == "absorbance":
        return abs(top * 10 - round(top * 10)) < 1e-9
    t = int(round(top))
    return top == t and t >= 1000 and ((t + 1) & t == 0 or set(str(t)) == {"9"})


def _num_or_none(v):
    try:
        f = float(str(v).strip())
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def infer_role(name, conc=None, role=None):
    if role is not None and str(role).strip() != "":
        r = str(role).strip().lower()
        for k, words in ROLE_WORDS.items():
            if r in words or r == k:
                return k
        raise PlateError(f"unknown role {role!r}; roles are blank, vehicle, positive, compound, standard, sample, empty")
    n = str(name or "").strip()
    if n.lower() in ROLE_WORDS["empty"]:
        return "empty"
    for k, rx in NAME_ROLE_RE:
        if rx.match(n):
            return k
    return "compound" if conc is not None and conc > 0 else "sample"


def _label_key(s):
    """A label compared loosely: case, spaces, '_' and '-' ignored ('Std 1' = 'std-1' = 'STD1')."""
    return re.sub(r"[\s_\-]+", "", str(s)).lower()


def read_standards_arg(standards, resolve=Path):
    """{label: conc} from a {label: conc} object or a standards table file (CSV/Excel with label and conc columns)."""
    if standards is None or standards == "" or standards == {}:
        return {}
    if isinstance(standards, str) and standards.strip().startswith("{"):
        try:
            standards = json.loads(standards)
        except ValueError:
            raise PlateError(f"standards is not valid JSON: {standards[:80]}") from None
    if isinstance(standards, (str, Path)):
        from .elisa import read_standards
        try:
            return {str(k): float(v) for k, v in read_standards(resolve(str(standards))).items()}
        except (OSError, ValueError, KeyError, IndexError) as e:
            raise PlateError(f"could not read the standards table {standards}: {e}") from None
    if not isinstance(standards, dict):
        raise PlateError("standards is {label: concentration} or a standards table file (label, conc)")
    out = {}
    for k, v in standards.items():
        c = _num_or_none(v)
        if c is None:
            raise PlateError(f"standard {k!r} has no numeric concentration ({v!r})")
        out[str(k)] = c
    return out


def apply_standards(layout, stds):
    """Wells whose label a standards table names become standards with its concentration (a plate map that labels
    them s1..s8 or by any name reads them as samples otherwise). Returns the relabelled wells."""
    if not stds:
        return []
    by_key = {_label_key(k): c for k, c in stds.items()}
    changed = []
    for w, i in list(layout.items()):
        c = stds.get(i.name, by_key.get(_label_key(i.name)))
        if c is None or i.role not in ("sample", "standard"):
            continue
        if i.role != "standard" or i.conc is None:
            layout[w] = WellInfo("standard", i.name, i.conc if i.conc is not None else c, i.dilution)
            changed.append(w)
    return changed


def read_layout(path):
    """{well: WellInfo} from a long plate map (header with a well column) or a label grid."""
    path = Path(path)
    cells = _cells(path)
    for hi, row in enumerate(cells[:30]):
        low = [c.strip().lower() for c in row]
        if not any(c in ("well", "wells", "well id", "position") for c in low):
            continue

        def col(*names):
            return next((i for i, c in enumerate(low) if c in names), None)
        cw = col("well", "wells", "well id", "position")
        cr = col("role", "type", "kind", "content", "well type")
        cn = col("name", "sample", "compound", "label", "treatment", "id", "condition")
        cc = col("conc", "concentration", "dose", "conc_um", "concentration (um)")
        cd = col("dilution", "dil", "dilution_factor", "dilution factor")
        out = {}
        for r in cells[hi + 1:]:
            m = WELL_RE.match(r[cw]) if cw < len(r) else None
            if not m:
                continue
            w = f"{m.group(1).upper()}{int(m.group(2))}"
            name = r[cn] if cn is not None else ""
            conc = _num_or_none(r[cc]) if cc is not None else None
            role = infer_role(name, conc, r[cr] if cr is not None else None)
            if role == "empty":
                continue
            name = name or role
            out[w] = WellInfo(role, name, conc, _num_or_none(r[cd]) if cd is not None else None)
        if not out:
            raise PlateError(f"{path.name}: the plate map has a well column but no labelled wells")
        return out
    labels = read_plate(path, "label")
    out = {}
    for w, lab in labels.items():
        name, conc = lab, None
        if "@" in lab:
            name, c = lab.rsplit("@", 1)
            conc = _num_or_none(c)
        role = infer_role(name, conc)
        if role != "empty":
            out[w] = WellInfo(role, name.strip(), conc)
    if not out:
        raise PlateError(f"{path.name}: no labelled wells in the plate map")
    return out


def split_well(w):
    """'B12' -> (1, 12); 'AF48' -> (31, 48)."""
    m = WELL_RE.match(w)
    return ROW_INDEX[m.group(1).upper()], int(m.group(2))


def plate_format(wells):
    rc = [split_well(w) for w in wells]
    rmax = max((r for r, _ in rc), default=0)
    cmax = max((c for _, c in rc), default=0)
    if rmax >= 16 or cmax > 24:
        return 1536
    return 384 if rmax >= 8 or cmax > 12 else 96


def is_outer(well, fmt):
    nr, nc = FORMATS[fmt]
    r, c = split_well(well)
    return r == 0 or r == nr - 1 or c == 1 or c == nc


# -------------------------------------------------------------- the 4PL model
PARAMS = ("a", "d", "logc", "h")


def logistic4(logx, a, d, logc, h):
    """a: response at low dose, d: response at high dose, logc: log10 midpoint, h > 0: steepness."""
    return d + (a - d) / (1.0 + np.power(10.0, (logx - logc) * h))


def transition(logx, logc, h):
    """Fraction of the way from the low-dose to the high-dose plateau at log dose logx."""
    return 1.0 / (1.0 + np.power(10.0, (logc - logx) * h))


def _bounds(lo, hi):
    return {"a": (-100, 250), "d": (-100, 250), "logc": (lo - 3, hi + 3), "h": (0.1, 10)}


def _full_cov(names, cov):
    full = np.zeros((4, 4))
    if cov is not None and np.all(np.isfinite(cov)):
        idx = [PARAMS.index(k) for k in names]
        full[np.ix_(idx, idx)] = cov
    else:
        full[:] = np.nan
    return full


def fit_4pl(logx, y, fixed=None):
    """Least-squares 4PL on log10 dose. fixed: {'a', 'd', 'h': value} held constant (plateaus, Hill slope).
    Returns {a, d, logc, h, se: {...}, cov (4x4 over a, d, logc, h; 0 for fixed), sse, df, fixed} or None."""
    fixed = dict(fixed or {})
    names = [k for k in PARAMS if k not in fixed]
    lo, hi = float(logx.min()), float(logx.max())
    bounds = _bounds(lo, hi)

    def f(lx, *p):
        v = dict(fixed)
        v.update(zip(names, p))
        return logistic4(lx, v["a"], v["d"], v["logc"], v["h"])

    ux = np.unique(logx)
    a0 = float(np.mean(y[logx == ux[0]]))
    d0 = float(np.mean(y[logx == ux[-1]]))
    best, best_sse, best_cov = None, np.inf, None
    for c0 in np.linspace(lo, hi, 5):
        for h0 in ((0.7, 1.5, 3.0) if "h" not in fixed else (fixed["h"],)):
            start = {"a": a0, "d": d0, "logc": c0, "h": h0}
            p0 = [min(max(start[k], bounds[k][0] + 1e-6), bounds[k][1] - 1e-6) for k in names]
            try:
                p, cov = curve_fit(f, logx, y, p0=p0, maxfev=20000,
                                   bounds=([bounds[k][0] for k in names], [bounds[k][1] for k in names]))
            except (RuntimeError, ValueError):
                continue
            sse = float(np.sum((y - f(logx, *p)) ** 2))
            if sse < best_sse - 1e-9:
                best, best_sse, best_cov = p, sse, cov
    if best is None:
        return None
    out = dict(fixed)
    out.update({k: float(v) for k, v in zip(names, best)})
    se = {}
    for i, k in enumerate(names):
        v = best_cov[i, i] if best_cov is not None and np.all(np.isfinite(best_cov)) else np.nan
        se[k] = float(np.sqrt(v)) if np.isfinite(v) and v >= 0 else float("nan")
    out.update({"se": se, "cov": _full_cov(names, best_cov), "sse": best_sse, "df": len(y) - len(names),
                "fixed": sorted(fixed)})
    return out


def fit_4pl_shared(data, fixed_list, shared):
    """One least-squares fit of several 4PL curves that share some parameters (Prism's "shared value for all
    data sets"). data: [(logx, y)] per curve; fixed_list: [{param: value}] per curve; shared: subset of
    {'a', 'd', 'h'} fitted once for all curves (a curve that fixes a shared parameter keeps its own value).
    Returns one fit dict per curve (as fit_4pl, plus 'shared'), or None if the fit failed."""
    from scipy.optimize import least_squares
    ind = [fit_4pl(lx, y, fx) for (lx, y), fx in zip(data, fixed_list)]
    slots = [(None, k) for k in PARAMS if k in shared]
    for i, fx in enumerate(fixed_list):
        slots += [(i, k) for k in PARAMS if k not in shared and k not in fx]
    x0, lo_b, hi_b = [], [], []
    for i, k in slots:
        if i is None:
            vals = [f[k] for f, fx in zip(ind, fixed_list) if f is not None and k not in fx]
            v0 = float(np.median(vals)) if vals else {"a": 100.0, "d": 0.0, "h": 1.0}[k]
            b = _bounds(0, 0)[k]
        else:
            lx = data[i][0]
            b = _bounds(float(lx.min()), float(lx.max()))[k]
            v0 = ind[i][k] if ind[i] is not None else {"a": 100.0, "d": 0.0, "logc": float(np.median(lx)), "h": 1.0}[k]
        x0.append(min(max(v0, b[0] + 1e-6), b[1] - 1e-6))
        lo_b.append(b[0])
        hi_b.append(b[1])

    def unpack(theta):
        vals = [dict(fx) for fx in fixed_list]
        for (i, k), t in zip(slots, theta):
            if i is None:
                for j, v in enumerate(vals):
                    if k not in fixed_list[j]:
                        v[k] = t
            else:
                vals[i][k] = t
        return vals

    def resid(theta):
        return np.concatenate([y - logistic4(lx, v["a"], v["d"], v["logc"], v["h"])
                               for (lx, y), v in zip(data, unpack(theta))])
    try:
        sol = least_squares(resid, x0, bounds=(lo_b, hi_b), max_nfev=20000)
    except (ValueError, RuntimeError):
        return None
    n = sum(len(y) for _, y in data)
    dof = n - len(slots)
    sse = float(np.sum(sol.fun ** 2))
    try:
        cov = np.linalg.pinv(sol.jac.T @ sol.jac) * (sse / dof if dof > 0 else np.nan)
    except np.linalg.LinAlgError:
        cov = np.full((len(slots), len(slots)), np.nan)
    out = []
    for i, v in enumerate(unpack(sol.x)):
        own = [j for j, (ci, _) in enumerate(slots) if ci is None and slots[j][1] not in fixed_list[i] or ci == i]
        names = [slots[j][1] for j in own]
        sub = cov[np.ix_(own, own)]
        lx, y = data[i]
        pred = logistic4(lx, v["a"], v["d"], v["logc"], v["h"])
        se = {k: float(np.sqrt(sub[m, m])) if np.isfinite(sub[m, m]) and sub[m, m] >= 0 else float("nan")
              for m, k in enumerate(names)}
        out.append({**{k: float(v[k]) for k in PARAMS}, "se": se, "cov": _full_cov(names, sub),
                    "sse": float(np.sum((y - pred) ** 2)), "df": dof, "fixed": sorted(fixed_list[i]),
                    "shared": sorted(k for k in shared if k not in fixed_list[i])})
    return out


def abs_log_ic50(fit, level=50.0):
    """log10 dose at which the fitted curve crosses `level` (% response): the absolute IC50/EC50. None when the
    curve never crosses it (both plateaus on one side)."""
    a, d, logc, h = fit["a"], fit["d"], fit["logc"], fit["h"]
    if (a - level) * (d - level) >= 0:
        return None
    return logc + math.log10((a - level) / (level - d)) / h


def _abs_log_se(fit, level=50.0):
    """Delta-method standard error of the absolute log IC50 from the fit's covariance."""
    cov = fit.get("cov")
    base = abs_log_ic50(fit, level)
    if cov is None or base is None or not np.all(np.isfinite(cov)):
        return float("nan")
    g = np.zeros(4)
    for i, k in enumerate(PARAMS):
        if cov[i, i] <= 0:
            continue
        eps = 1e-6 * max(1.0, abs(fit[k]))
        f2 = dict(fit)
        f2[k] = fit[k] + eps
        v = abs_log_ic50(f2, level)
        if v is None:
            return float("nan")
        g[i] = (v - base) / eps
    var = float(g @ cov @ g)
    return math.sqrt(var) if var >= 0 else float("nan")


def _ci10(logv, se, df):
    """95% CI of 10**logv from a log-scale SE and the t distribution; NaN when undefined or overflowing."""
    tq = sps.t.ppf(0.975, df) if df > 0 else float("nan")
    if not (np.isfinite(se) and np.isfinite(tq)) or abs(logv) + tq * se > 300:
        return float("nan"), float("nan")
    return 10 ** (logv - tq * se), 10 ** (logv + tq * se)


def curve_auc(fit, lxmin, lxmax):
    """Area under the fitted curve over the tested log10 dose range, as a fraction of a 100% response over the
    whole range (GDSC/Prism-style normalized AUC: 1 = no effect for an inhibitor, 0 = complete kill)."""
    g = np.linspace(lxmin, lxmax, 201)
    return float(np.trapezoid(logistic4(g, fit["a"], fit["d"], fit["logc"], fit["h"]), g) / (lxmax - lxmin) / 100) \
        if lxmax > lxmin else float("nan")


def data_auc(doses, means):
    lx = np.log10(np.asarray(doses, float))
    if len(lx) < 2 or lx.max() <= lx.min():
        return float("nan")
    return float(np.trapezoid(np.asarray(means, float), lx) / (lx.max() - lx.min()) / 100)


# ----------------------------------------------------- standard-curve models
def five_pl(x, a, b, c, d, g):
    """5PL (Gottschalk & Dunn 2005): a response at zero, d at infinite concentration, c, b slope, g asymmetry."""
    return d + (a - d) / np.power(1.0 + np.power(np.clip(x, 1e-12, None) / c, b), g)


def inverse_five_pl(y, a, b, c, d, g):
    y = np.asarray(y, dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        r = np.power((a - d) / (y - d), 1.0 / g) - 1.0
        x = c * np.power(r, 1.0 / b)
    lo, hi = min(a, d), max(a, d)
    return np.where((y > lo) & (y < hi) & (r > 0), x, np.nan)


STD_MODELS = ("auto", "linear", "quadratic", "4pl", "5pl")
WEIGHTINGS = ("none", "1/y", "1/y2", "1/x", "1/x2")
LOQ_RULES = ("recovery", "standards")


def _sigma(x, y, weighting):
    """Per-point SD implied by a Prism-style weighting (weight = 1/sigma^2), or None for unweighted."""
    if weighting in (None, "none"):
        return None
    pos_x = x[x > 0]
    xm = np.clip(x, pos_x.min() if len(pos_x) else 1e-6, None)
    ym = np.clip(np.abs(y), max(1e-6, 1e-3 * float(np.max(np.abs(y)) or 1)), None)
    return {"1/y": np.sqrt(ym), "1/y2": ym, "1/x": np.sqrt(xm), "1/x2": xm}[weighting]


class StdCurve:
    """A fitted standard curve: signal = f(concentration), with its inverse for interpolation."""

    def __init__(self, model, params, xmax):
        self.model, self.params, self.xmax = model, tuple(float(p) for p in params), float(xmax)

    @property
    def k(self):
        return {"linear": 2, "quadratic": 3, "4pl": 4, "5pl": 5}[self.model]

    def f(self, x):
        x = np.asarray(x, float)
        if self.model in ("linear", "quadratic"):
            return np.polyval(self.params, x)
        if self.model == "4pl":
            from .elisa import four_pl
            return four_pl(x, *self.params)
        return five_pl(x, *self.params)

    def inv(self, sig):
        if self.model in ("linear", "quadratic"):
            qa, qb, qc_ = self.params
            if abs(qa) < 1e-15:
                return (sig - qc_) / qb if qb else float("nan")
            disc = qb * qb - 4 * qa * (qc_ - sig)
            if disc < 0:
                return float("nan")
            roots = [(-qb + s * math.sqrt(disc)) / (2 * qa) for s in (1, -1)]
            ok = [r_ for r_ in roots if -0.05 * self.xmax <= r_ <= 1.05 * self.xmax]
            return min(ok) if ok else float("nan")
        if self.model == "4pl":
            from .elisa import inverse_four_pl
            return float(inverse_four_pl(sig, *self.params))
        return float(inverse_five_pl(sig, *self.params))

    def named(self):
        if self.model in ("linear", "quadratic"):
            return dict(zip(("quadratic", "slope", "intercept"), self.params))
        return dict(zip(("a", "b", "c", "d", "g"), self.params))


def fit_standard_curve(x, y, model, weighting="none"):
    """Least-squares standard curve (weighted as Prism: weight 1/sigma^2). model: linear, quadratic, 4pl, 5pl."""
    sigma = _sigma(x, y, weighting)
    xmax = float(np.max(x))
    if model in ("linear", "quadratic"):
        c = np.polyfit(x, y, 1 if model == "linear" else 2, w=None if sigma is None else 1.0 / sigma)
        return StdCurve(model, c if model == "quadratic" else np.array([0.0, *c]), xmax)
    from .elisa import four_pl
    a0, d0 = float(np.mean(y[x == x.min()])), float(np.mean(y[x == x.max()]))
    pos = x[x > 0]
    c0 = float(np.exp(np.mean(np.log(pos)))) if len(pos) else 1.0
    lo_c, hi_c = (pos.min() / 1e3, pos.max() * 1e3) if len(pos) else (1e-6, 1e6)
    span = float(np.ptp(y)) or 1.0
    best, best_res = None, np.inf
    for b0 in (1.0, 0.5, 2.0):
        for g0 in ((1.0,) if model == "4pl" else (1.0, 0.5, 2.0)):
            if model == "4pl":
                fn, p0 = four_pl, [a0, b0, c0, d0]
                lo_b, hi_b = [a0 - 10 * span, 0.05, lo_c, d0 - 10 * span], [a0 + 10 * span, 20, hi_c, d0 + 10 * span]
            else:
                fn, p0 = five_pl, [a0, b0, c0, d0, g0]
                lo_b = [a0 - 10 * span, 0.05, lo_c, d0 - 10 * span, 0.05]
                hi_b = [a0 + 10 * span, 20, hi_c, d0 + 10 * span, 20]
            p0 = [min(max(v, lb + 1e-9 * (abs(lb) + 1)), hb - 1e-9 * (abs(hb) + 1)) for v, lb, hb in zip(p0, lo_b, hi_b)]
            try:
                p, _ = curve_fit(fn, x, y, p0=p0, sigma=sigma, maxfev=40000, bounds=(lo_b, hi_b))
            except (RuntimeError, ValueError):
                continue
            res = float(np.sum(((y - fn(x, *p)) / (sigma if sigma is not None else 1.0)) ** 2))
            if res < best_res:
                best, best_res = p, res
    if best is None:
        raise PlateError(f"the {model.upper()} standard curve did not converge")
    return StdCurve(model, best, xmax)


# ---------------------------------------------------------------- outliers
OUTLIER_METHODS = ("rout", "grubbs", "none")
GRUBBS_ALPHA = 0.05
MIN_OUTLIER_DEV = 10.0     # a proposed outlier deviates by at least 10 points (curves) or 10% (replicates)


def grubbs_outliers(values, alpha=GRUBBS_ALPHA):
    """Iterative two-sided Grubbs test (needs n >= 3 at each step). Returns the indices of outliers, most extreme
    first, with their G statistics: [(index, G, G_critical)]."""
    v = np.asarray(values, float)
    idx = list(np.flatnonzero(np.isfinite(v)))
    out = []
    while len(idx) >= 3:
        x = v[idx]
        sd = float(np.std(x, ddof=1))
        if sd <= 0:
            break
        dev = np.abs(x - x.mean())
        j = int(np.argmax(dev))
        n = len(x)
        G = float(dev[j] / sd)
        t = sps.t.ppf(1 - alpha / (2 * n), n - 2)
        Gc = (n - 1) / math.sqrt(n) * math.sqrt(t * t / (n - 2 + t * t))
        if G <= Gc:
            break
        out.append((idx[j], G, Gc))
        idx.pop(j)
    return out


def binned_scale(resid, pred, k, edges=(33.3, 66.7), min_n=6):
    """Per-point robust residual scale for heteroscedastic curves: the RSDR of the wells whose predicted response
    falls in the same band (below 33%, 33-67%, above 67%), or the overall RSDR when a band has under min_n wells."""
    r, pr_ = np.asarray(resid, float), np.asarray(pred, float)
    n = len(r)
    if n - k < 2:
        return np.full(n, np.nan)
    glob = float(np.percentile(np.abs(r), 68.27)) * n / (n - k)
    band = np.digitize(pr_, edges)
    out = np.full(n, glob)
    for b in np.unique(band):
        m = band == b
        if m.sum() >= min_n:
            out[m] = float(np.percentile(np.abs(r[m]), 68.27)) * n / (n - k)
    return np.where(out > 0, out, glob)


def rout_outliers(resid, k, q=1.0, scale=None):
    """ROUT outlier step (Motulsky & Brown 2006) on residuals from a robust fit with k parameters: the robust SD of
    the residuals (RSDR, 68.27th percentile of |residual|, corrected for k) scales each residual to a t ratio, and
    the false discovery rate is held at Q% (Benjamini-Hochberg). Returns [(index, t, p)] of outliers."""
    r = np.asarray(resid, float)
    ok = np.flatnonzero(np.isfinite(r))
    n = len(ok)
    if n - k < 2:
        return []
    rsdr = float(np.percentile(np.abs(r[ok]), 68.27)) * n / (n - k) if scale is None else np.asarray(scale, float)[ok]
    if np.any(~(np.asarray(rsdr) > 0)):
        return []
    t = np.abs(r[ok]) / rsdr
    p = 2 * sps.t.sf(t, n - k)
    order = np.argsort(p)
    thr = (q / 100.0) * np.arange(1, n + 1) / n
    passed = np.flatnonzero(p[order] <= thr)
    if not len(passed):
        return []
    m = passed.max() + 1
    return [(int(ok[order[i]]), float(t[order[i]]), float(p[order[i]])) for i in range(m)]


def robust_4pl_resid(logx, y, fit):
    """Residuals from a robust (Cauchy-loss) refit of a 4PL started at `fit`, keeping its fixed parameters, and
    the number of fitted parameters. This is the robust curve ROUT tests the points against."""
    from scipy.optimize import least_squares
    fixed = {k: fit[k] for k in fit.get("fixed", [])}
    names = [k for k in PARAMS if k not in fixed]
    b = _bounds(float(logx.min()), float(logx.max()))

    def pred(theta):
        v = dict(fixed)
        v.update(zip(names, theta))
        return logistic4(logx, v["a"], v["d"], v["logc"], v["h"])
    r0 = y - pred([fit[k] for k in names])
    scale = max(1.4826 * float(np.median(np.abs(r0 - np.median(r0)))), 1.0)
    x0 = [min(max(fit[k], b[k][0] + 1e-6), b[k][1] - 1e-6) for k in names]
    try:
        sol = least_squares(lambda th: y - pred(th), x0, loss="cauchy", f_scale=scale,
                            bounds=([b[k][0] for k in names], [b[k][1] for k in names]), max_nfev=5000)
        return y - pred(sol.x), len(names)
    except (ValueError, RuntimeError):
        return r0, len(names)


# ------------------------------------------------------------ kinetic reads
TIME_UNITS = {"s": 1.0, "min": 60.0, "h": 3600.0}
KINETIC_WINDOW = 5          # points in the sliding Vmax window (BioTek Gen5-style "Vmax over n points")
KINETIC_R2_WARN = 0.95      # a slope window less linear than this is flagged
TIME_HEADERS = ("time", "t", "time [s]", "time (s)", "time [min]", "time (min)", "time [h]", "time (h)", "minutes",
                "min", "seconds", "sec", "s", "hours", "h", "elapsed", "kinetic read")


def _time_value(s, time_units):
    """'0:05:30' / '05:30' (h:mm:ss or mm:ss) -> time_units; '1.5' -> 1.5 (already in time_units); else NaN."""
    s = str(s).strip()
    if ":" in s:
        try:
            parts = [float(x) for x in s.split(":")]
        except ValueError:
            return float("nan")
        sec = sum(v * 60 ** i for i, v in enumerate(reversed(parts)))
        return sec / TIME_UNITS[time_units]
    return _num_or_none(s) if _num_or_none(s) is not None else float("nan")


def _header_units(h):
    h = h.lower()
    for u, keys in (("s", ("[s]", "(s)", "sec")), ("min", ("[min]", "(min)", "minute")), ("h", ("[h]", "(h)", "hour"))):
        if any(k in h for k in keys):
            return u
    return None


def read_kinetic(path, time_units="min"):
    """{well: (times, values)} from a kinetic export. Numeric times in a column/row whose header names its unit
    ('Time [s]') are converted to time_units; h:mm:ss strings always are."""
    path = Path(path)
    cells = _cells(path)
    if not cells:
        raise PlateError(f"{path.name} is empty")

    def conv(vals, header):
        hu = _header_units(header or "")
        out = []
        for s in vals:
            t = _time_value(s, time_units)
            if hu and ":" not in str(s) and np.isfinite(t):
                t = t * TIME_UNITS[hu] / TIME_UNITS[time_units]
            out.append(t)
        return np.array(out, float)
    # 1) long table: well, time, value columns
    for hi, row in enumerate(cells[:40]):
        low = [c.strip().lower() for c in row]
        if any(c in ("well", "wells", "well id", "position") for c in low):
            cw = next(i for i, c in enumerate(low) if c in ("well", "wells", "well id", "position"))
            ct = next((i for i, c in enumerate(low) if c in TIME_HEADERS or c.startswith("time")), None)
            if ct is None:
                continue
            cv = next((i for i, c in enumerate(low) if i not in (cw, ct) and c in
                       ("value", "signal", "od", "absorbance", "fluorescence", "luminescence", "rfu", "rlu", "od600")),
                      next((i for i in range(len(row)) if i not in (cw, ct) and _num_or_none(
                          cells[min(hi + 1, len(cells) - 1)][i]) is not None), None))
            if cv is None:
                raise PlateError(f"{path.name}: a well and a time column but no value column")
            series = {}
            body = [r for r in cells[hi + 1:] if WELL_RE.match(r[cw].strip() if cw < len(r) else "")]
            times = conv([r[ct] for r in body], row[ct])
            for r, t in zip(body, times):
                m = WELL_RE.match(r[cw].strip())
                series.setdefault(f"{m.group(1).upper()}{int(m.group(2))}", []).append((t, _cast(r[cv], "number")))
            return _finish_series(series, path)
    # 2) one column per well (a header row of well names) and one row per time point
    for hi, row in enumerate(cells):
        hits = [j for j, c in enumerate(row) if WELL_RE.match(c.strip())]
        if len(hits) >= 8:
            low = [c.strip().lower() for c in row]
            ct = next((j for j in range(len(row)) if j not in hits and (low[j] in TIME_HEADERS or low[j].startswith("time"))),
                      next((j for j in range(len(row)) if j not in hits), None))
            if ct is None:
                break
            body = []
            for r in cells[hi + 1:]:
                if not str(r[ct]).strip() or not np.isfinite(_time_value(r[ct], time_units)):
                    if body:
                        break
                    continue
                body.append(r)
            times = conv([r[ct] for r in body], row[ct])
            series = {}
            for j in hits:
                m = WELL_RE.match(row[j].strip())
                series[f"{m.group(1).upper()}{int(m.group(2))}"] = [(t, _cast(r[j], "number")) for r, t in zip(body, times)]
            return _finish_series(series, path)
    # 3) one row per well, with a time row above (Tecan: 'Time [s]' row, then 'A1, v1, v2, ...')
    trow = next((r for r in cells if r and r[0].strip().lower().startswith("time")), None)
    if trow is not None:
        cols = [j for j in range(1, len(trow)) if np.isfinite(_time_value(trow[j], time_units))]
        times = conv([trow[j] for j in cols], trow[0])
        series = {}
        for r in cells:
            m = WELL_RE.match(r[0].strip()) if r else None
            if m:
                series[f"{m.group(1).upper()}{int(m.group(2))}"] = [(t, _cast(r[j], "number")) for j, t in zip(cols, times)]
        if len(series) >= 1:
            return _finish_series(series, path)
    raise PlateError(f"{path.name}: no kinetic table found (a long table well,time,value; one column per well with a "
                     "time column; or one row per well with a time row)")


def _finish_series(series, path):
    out = {}
    for w, pts in series.items():
        pts = sorted((t, v) for t, v in pts if np.isfinite(t))
        if pts:
            out[w] = (np.array([t for t, _ in pts], float), np.array([v for _, v in pts], float))
    if not out:
        raise PlateError(f"{path.name}: the kinetic table has no time points")
    return out


# --------------------------------------------------------------- helpers
IC50_TYPES = ("relative", "absolute")
# ------------------------------------------------- dose-in-rows workbooks (no plate map)
DOSE_LABEL_RE = re.compile(r"^\s*(?P<d>\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?\s*(?P<rest>[a-zA-Z\u00b5\u03bc/%]+|\+.*)?\s*$")
UNIT_RE = re.compile(r"(?<![A-Za-z])(pM|nM|[u\u00b5\u03bc]M|mM|M|ng/ml|[u\u00b5\u03bc]g/ml|mg/ml|%)(?![A-Za-z])", re.I)
DOSE_TABLE_MIN_ROWS = 4     # a block is >= 4 dose rows (vehicle + 3 doses) ...
DOSE_TABLE_MIN_DOSES = 3    # ... with >= 3 distinct non-zero doses written in order (ascending or descending)


def _sheet_grids(path, sheet=None):
    """[(sheet name, padded cells)] of a workbook (each sheet separately; `sheet` = a name or 1-based number) or
    [(None, cells)] of a CSV/TSV."""
    from ..tabular import _text, is_excel
    path = Path(path)
    if not is_excel(path):
        return [(None, _cells(path))]
    try:
        sheets = pd.read_excel(path, header=None, sheet_name=None, dtype=object)
    except Exception as e:      # noqa: BLE001 - any reader failure is a user-facing file problem
        raise PlateError(f"{path.name}: cannot read the workbook ({e})") from e
    names = list(sheets)
    if sheet is not None:
        key = str(sheet).strip()
        hit = [n for n in names if str(n).strip().lower() == key.lower()]
        if not hit and key.isdigit() and 1 <= int(key) <= len(names):
            hit = [names[int(key) - 1]]
        if not hit:
            raise PlateError(f"{path.name}: no sheet {sheet!r}; sheets: {names}")
        names = hit
    out = []
    for n in names:
        rows = [[_text(None if (isinstance(c, float) and math.isnan(c)) else c) for c in r]
                for r in sheets[n].values.tolist()]
        w = max((len(r) for r in rows), default=0)
        out.append((str(n), [r + [""] * (w - len(r)) for r in rows]))
    return out


def _dose_cell(c):
    """(dose, role) for a dose-column cell: a number (with units or '+ 3' after it), or a vehicle/blank word."""
    c = str(c).strip()
    if not c:
        return None
    m = DOSE_LABEL_RE.match(c)
    if m:
        d = float(c[:m.end("d")] + (m.group(3) or ""))
        return d, ("vehicle" if d == 0 else "compound")
    for role in ("vehicle", "blank"):
        if dict(NAME_ROLE_RE)[role].match(c) or c.lower() in ("control", "ctrl", "untreated", "0 um", "no drug"):
            return 0.0, role if role == "blank" else "vehicle"
    return None


def _is_value(c):
    c = str(c).strip()
    return bool(c) and (c.upper() in OVERFLOW or c.startswith(">") or _num_or_none(c.replace(",", "")) is not None)


def _header_parts(h):
    """'CDDP (uM) + 3MA (mM)' -> ('CDDP + 3MA', 'uM')."""
    h = str(h or "").replace("\uff08", "(").replace("\uff09", ")")
    m = UNIT_RE.search(" ".join(re.findall(r"\(([^)]*)\)", h)) or "")
    units = m.group(1).replace("\u00b5", "u").replace("\u03bc", "u") if m else None
    if units and units.lower() in ("um", "nm", "pm", "mm"):
        units = units[0].lower() + "M"
    name = re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", " ", h)).strip(" :")
    return name, units


def read_dose_table(path, sheet=None):
    """Dose-response blocks of a workbook laid out with doses in rows and replicate readings in columns, no plate
    map: per block a dose column (numbers, '0 + 3', 'DMSO'/'vehicle' for 0, 'blank'), the replicate values to its
    right, a header row above (the dose column's header names the series, e.g. 'CDDP (uM)') and title rows above
    that ('5-8F', '24 hours of treatment'), side by side or stacked. Titles carry down: a title group replaces as
    many innermost titles as it has rows. Returns [{sheet, titles, header, compound, units, value_header, cells,
    rows: [(label, dose, role, [values])]}]."""
    grids = _sheet_grids(path, sheet)
    out = []
    for sname, g in grids:
        if not g:
            continue
        nr, nc = len(g), len(g[0])
        runs = []
        for j in range(nc - 1):
            i = 0
            while i < nr:
                ok = lambda r: (_dose_cell(g[r][j]) is not None and (j == 0 or not g[r][j - 1].strip())  # noqa: E731
                                and _is_value(g[r][j + 1]))
                if not ok(i):
                    i += 1
                    continue
                i0 = i
                while i < nr and ok(i):
                    i += 1
                runs.append((i0, i, j))
        blocks = []
        for i0, i1, j in runs:
            cells = [_dose_cell(g[r][j]) for r in range(i0, i1)]
            doses = [d for d, role in cells if role == "compound"]
            if i1 - i0 < DOSE_TABLE_MIN_ROWS or len(set(doses)) < DOSE_TABLE_MIN_DOSES:
                continue
            steps = np.sign(np.diff(doses))
            if not (np.all(steps >= 0) or np.all(steps <= 0)):
                continue
            jr = j + 1
            while jr + 1 < nc and any(_is_value(g[r][jr + 1]) for r in range(i0, i1)):
                jr += 1
            h = next((r for r in range(i0 - 1, max(-1, i0 - 3), -1) if any(g[r][j:jr + 1])), None)
            if h is not None and _is_value(g[h][j]):
                h = None
            blocks.append({"r0": i0, "r1": i1, "j": j, "jr": jr, "h": h})
        if not blocks:
            continue
        occupied = set()
        for b in blocks:
            occupied |= set(range(b["h"] if b["h"] is not None else b["r0"], b["r1"]))
        titles = [r for r in range(nr) if r not in occupied and any(g[r]) and not any(_is_value(c) for c in g[r])]
        for b in blocks:
            top = b["h"] if b["h"] is not None else b["r0"]
            stack, group, last = [], [], -1
            for r in [t for t in titles if t < top] + [None]:
                if r is None or (group and any(x in occupied for x in range(last + 1, r))):
                    if group:
                        stack = (stack[:-len(group)] if len(group) < len(stack) else []) + group
                    group = []
                if r is None:
                    break
                cell = next((g[r][k] for k in range(b["jr"], -1, -1) if g[r][k].strip()), None)
                if cell:
                    group.append(cell.strip())
                last = r
            hdr = g[b["h"]][b["j"]].strip() if b["h"] is not None else ""
            name, units = _header_parts(hdr)
            vh = next((g[b["h"]][k].strip() for k in range(b["j"] + 1, b["jr"] + 1) if g[b["h"]][k].strip()), "") \
                if b["h"] is not None else ""
            rows = []
            for r in range(b["r0"], b["r1"]):
                d, role = _dose_cell(g[r][b["j"]])
                vals = [_cast(g[r][k], "number") for k in range(b["j"] + 1, b["jr"] + 1)]
                rows.append((g[r][b["j"]].strip(), d, role, vals))
            col = lambda k: (chr(65 + k) if k < 26 else chr(64 + k // 26) + chr(65 + k % 26))  # noqa: E731
            out.append({"sheet": sname, "titles": stack, "header": hdr, "compound": name or "compound",
                        "units": units, "value_header": vh, "rows": rows,
                        "cells": f"{col(b['j'])}{b['r0'] + 1}:{col(b['jr'])}{b['r1']}"})
    if not out:
        raise PlateError(f"{Path(path).name}: no dose block found (a column of >= {DOSE_TABLE_MIN_ROWS} doses in "
                         "order, 0 or 'vehicle' for the control, with replicate readings in the columns to its "
                         "right and an empty cell to its left)")
    return out


def _first_number(s):
    m = re.search(r"[-+]?\d+(\.\d+)?", str(s))
    return float(m.group(0)) if m else None


RECOVERY = (80.0, 120.0)    # back-calculated standards within 80-120% define LLOQ/ULOQ ...
LOQ_CV = 20.0               # ... with a CV of the back-calculated replicates <= 20%
REVIEW_CURVE_POINTS = 60


def _jnum(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return float(f"{f:.5g}") if math.isfinite(f) else None


def _user_constraints(constraints, top, bottom, hill, compounds):
    """{compound or '*': {'top', 'bottom', 'hill': value}} from per-compound constraints and plate-wide values."""
    out = {}
    glob = {k: v for k, v in (("top", top), ("bottom", bottom), ("hill", hill)) if v is not None}
    if glob:
        out["*"] = glob
    byid = {clean_id_part(c): c for c in compounds}
    for c, d in (constraints or {}).items():
        name = c if c in compounds else byid.get(clean_id_part(c))
        if name is None:
            raise PlateError(f"constraints for unknown compound {c!r}; compounds: {compounds}")
        if not isinstance(d, dict) or set(d) - {"top", "bottom", "hill"}:
            raise PlateError("constraints are {compound: {\"top\": %, \"bottom\": %, \"hill\": slope}} (null = free)")
        out[name] = {k: (None if v is None else float(v)) for k, v in d.items()}
    for d in out.values():
        if d.get("hill") is not None and d["hill"] == 0:
            raise PlateError("a fixed Hill slope cannot be 0")
    return out


def merge_constraints(old, new):
    """Per-compound constraints with `new` laid over `old`; a null value frees that parameter."""
    out = {c: dict(v) for c, v in (old or {}).items()}
    for c, v in (new or {}).items():
        d = out.setdefault(c, {})
        for k in ("top", "bottom", "hill"):
            if k in v:
                if v[k] is None:
                    d.pop(k, None)
                else:
                    d[k] = float(v[k])
        if not d:
            out.pop(c)
    return out or None


# --------------------------------------------------------------- the session
class Plate:
    def __init__(self, name, reads, layout, readout, reader_max, files, fmt):
        self.name, self.reads, self.layout = name, reads, layout
        self.readout, self.reader_max, self.files, self.fmt = readout, reader_max, files, fmt
        self.kinetic, self.time_units = None, None     # {well: (times, values)} for a kinetic read

    def read(self, read=None):
        if read is None:
            read = next(iter(self.reads))
        if read not in self.reads:
            raise PlateError(f"plate {self.name} has no read {read!r}; reads: {list(self.reads)}")
        return read, self.reads[read]

    def ceiling(self, read):
        """(value or None, source) of the saturation ceiling of a read: reader_max, export, plateau or default."""
        return (getattr(self, "ceilings", None) or {}).get(read, (self.reader_max, "reader_max"))

    def saturated(self, read):
        vals = self.reads[read]
        top = self.ceiling(read)[0]
        return sorted((w for w in self.layout if w in vals and (vals[w] == float("inf")
                                                                or (top is not None and vals[w] >= top))),
                      key=_well_order)

    def usable(self, read, exclude=()):
        """{well: value} of mapped wells with a finite, unsaturated reading, minus excluded wells."""
        vals, sat, ex = self.reads[read], set(self.saturated(read)), set(exclude or ())
        return {w: vals[w] for w in self.layout if w in vals and w not in sat and w not in ex
                and np.isfinite(vals[w])}

    def groups(self, roles=None):
        out = {}
        for w, info in self.layout.items():
            if roles is None or info.role in roles:
                out.setdefault(info.key(), []).append(w)
        return out

    def role_wells(self, role):
        return [w for w, i in self.layout.items() if i.role == role]


def _well_order(w):
    return split_well(w)


class PlateSession:
    def __init__(self, store: ArtifactStore, resolve=None):
        self.store = store
        self.resolve = resolve or Path
        self.plates: dict[str, Plate] = {}
        self.ops: list[dict] = []
        self.findings: list[Finding] = []
        self.dose: dict[str, dict] = {}      # plate -> {compound: result}
        self.protein: dict[str, dict] = {}   # plate -> result
        self.reporter_res: dict[str, dict] = {}
        self.qc_res: dict[str, dict] = {}
        self.kinetic_res: dict[str, dict] = {}
        self.outliers: dict[str, dict] = {}  # plate -> proposed outlier wells of its latest analysis (never removed)
        self.curves: dict[str, dict] = {}    # plate -> in-memory curve data for figures and the review card
        self.dose_rows: dict[str, dict] = {}  # plate -> {compound: per-dose rows (vehicle first), % response}

    # -- bookkeeping --------------------------------------------------------
    def _flag(self, f: Finding):
        key = (f.code, tuple(sorted(map(str, f.samples))))
        self.findings = [x for x in self.findings if (x.code, tuple(sorted(map(str, x.samples)))) != key]
        self.findings.append(f)
        return f

    def _record(self, op, **kw):
        self.ops.append({"op": op, **{k: v for k, v in kw.items() if v is not None}})

    def plate(self, name) -> Plate:
        if name not in self.plates:
            raise PlateError(f"no plate {name!r}; loaded plates: {list(self.plates)}")
        return self.plates[name]

    def sample_names(self):
        names = set()
        for p in self.plates.values():
            names |= {i.name for i in p.layout.values() if i.role in ("compound", "sample", "standard")}
        return sorted(names)

    # -- load ---------------------------------------------------------------
    @staticmethod
    def _ceiling(reader_max, readout, path, values):
        """(ceiling, source) for one read: the user's reader_max, the export's stated maximum, a plateau of
        identical top readings, else the default for the readout."""
        if reader_max is not None:
            return float(reader_max), "reader_max"
        c = export_ceiling(path)
        if c is not None:
            return c, "export"
        c = plateau_ceiling(list(values), readout)
        if c is not None:
            return c, "plateau"
        return DEFAULT_READER_MAX.get(readout), "default"

    def load(self, name, layout_file, plate_file=None, reads=None, readout="absorbance", reader_max=None,
             plate_format_=None, standards=None):
        specs = dict(reads or {})
        if plate_file:
            specs = {"signal": plate_file, **specs} if "signal" not in specs else specs
        if not specs:
            raise PlateError("give plate_file or reads")
        name = clean_id_part(name)
        readout = (readout or "absorbance").lower()
        if readout not in ("absorbance", "fluorescence", "luminescence"):
            raise PlateError("readout is absorbance, fluorescence or luminescence")
        top = float(reader_max) if reader_max is not None else DEFAULT_READER_MAX.get(readout)
        vals, ceilings = {}, {}
        for rname, spec in specs.items():
            f, k = split_spec(spec)
            rid = clean_id_part(rname)
            vals[rid] = read_plate(self.resolve(f), "number", k)
            ceilings[rid] = self._ceiling(reader_max, readout, self.resolve(f), vals[rid].values())
        fl, _ = split_spec(layout_file)
        layout = read_layout(self.resolve(fl))
        relabelled = apply_standards(layout, read_standards_arg(standards, self.resolve))
        if standards and not any(i.role == "standard" for i in layout.values()):
            raise PlateError(f"no plate map label matches the standards {sorted(read_standards_arg(standards, self.resolve))[:8]}; "
                             f"labels: {sorted({i.name for i in layout.values()})[:12]}")
        fmt = int(plate_format_) if plate_format_ else plate_format(list(layout) + [w for v in vals.values() for w in v])
        if fmt not in FORMATS:
            raise PlateError("plate_format is 96, 384 or 1536")
        for rname, v in vals.items():
            missing = sorted((w for w in layout if w not in v), key=_well_order)
            if missing:
                raise PlateError(f"plate map uses wells with no reading in read {rname!r}: {missing[:12]}")
        p = Plate(name, vals, layout, readout, top, {"layout": layout_file, **specs}, fmt)
        p.ceilings = ceilings
        self.plates[name] = p
        self._record("load", name=name, layout_file=layout_file, plate_file=plate_file, reads=reads,
                     readout=readout, reader_max=reader_max, plate_format_=plate_format_, standards=standards or None)
        self.store.text(f"plate/{name}/format", f"{fmt}-well {readout}", f"plate format ({name})",
                        {"tool": "plate_load", "files": p.files})
        sat = {r: p.saturated(r) for r in vals}
        if any(sat.values()):
            n = sum(len(v) for v in sat.values())
            cs = {r: p.ceiling(r) for r in vals if sat[r]}
            how = "; ".join(f">= {c:g} ({_CEIL_SRC[src]})" for c, src in sorted(set(cs.values()), key=str)
                            if c is not None)
            self._flag(Finding(
                "plate.saturated_wells", "warn",
                f"{name}: {n} well(s) read at the reader's maximum (overflow" + (f" or {how}" if how else "")
                + "); their true signal is unknown, so they are left out of every calculation. Re-read with lower "
                "gain or dilute.",
                [name], {"wells": {r: w for r, w in sat.items() if w},
                         "ceiling": {r: {"value": c, "source": src} for r, (c, src) in cs.items()}}))
        if readout == "absorbance":
            high = {r: sorted((w for w in layout if w in v and np.isfinite(v[w]) and v[w] > ABS_HIGH_OD
                               and w not in set(sat[r])), key=_well_order) for r, v in vals.items()}
            high = {r: w for r, w in high.items() if w}
            if high:
                n = sum(len(w) for w in high.values())
                self._flag(Finding(
                    "plate.high_od", "warn",
                    f"{name}: {n} well(s) read above {ABS_HIGH_OD:g} OD with no overflow marker or clipped plateau, "
                    "so they are kept as measurements. Absorbance this high is outside most readers' linear range "
                    "(it can under-read the true signal); if these wells define 100% (vehicle) or a top standard, "
                    "say so, and re-read diluted or after a shorter incubation when possible. Give reader_max to "
                    "treat them as saturated instead.",
                    [name], {"wells": high, "max_od": max(vals[r][w] for r, ws in high.items() for w in ws)}))
        roles = {}
        for i in layout.values():
            roles[i.role] = roles.get(i.role, 0) + 1
        comps = {}
        for i in layout.values():
            if i.role == "compound":
                comps.setdefault(i.name, set()).add(i.conc)
        like = sorted({i.name for i in layout.values() if i.role == "sample" and STD_LIKE_RE.match(i.name)})
        note = {}
        if relabelled:
            note["standards_from_table"] = (f"{len(relabelled)} wells labelled as the standards table names them "
                                            "were read as standards with its concentrations")
        if len(like) >= 3:
            note["note"] = (f"the labels {like[:10]} look like numbered standards but are read as samples; if they are "
                            "standards, give standards= (a standards table file or {label: concentration}) here or to "
                            "the quantification tool")
        return {**note, "plate": name, "format": fmt, "readout": readout, "reads": list(vals),
                "reader_max": top if len({c for c, _ in ceilings.values()}) != 1 else next(iter(ceilings.values()))[0],
                "reader_max_source": sorted({_CEIL_SRC[src] for _, src in ceilings.values()}),
                "wells_by_role": roles,
                "compounds": {c: {"doses": len(v), "min": min(v), "max": max(v)} for c, v in comps.items()},
                "samples": sorted({i.name for i in layout.values() if i.role == "sample"}),
                "standards": sorted({(i.name, i.conc) for i in layout.values() if i.role == "standard"},
                                    key=lambda t: (t[1] is None, t[1] or 0)),
                "saturated_wells": {r: w for r, w in sat.items() if w}}

    # -- QC -----------------------------------------------------------------
    def qc(self, plate, read=None, exclude_wells=None, record=True, check_cv=True):
        p = self.plate(plate)
        read, _ = p.read(read)
        if record:
            self._record("qc", plate=plate, read=read, exclude_wells=exclude_wells)
        P = f"plate/{p.name}/qc" + ("" if read == next(iter(p.reads)) else f"/{read}")
        v = p.usable(read, exclude_wells)
        prov = {"tool": "plate_qc", "read": read}
        blank_w = [w for w in p.role_wells("blank") if w in v]
        blank = float(np.mean([v[w] for w in blank_w])) if blank_w else None
        veh = [v[w] for w in p.role_wells("vehicle") if w in v]
        pos = [v[w] for w in p.role_wells("positive") if w in v]
        out = {"plate": p.name, "read": read, "blank_mean": blank}
        # Z'-factor (Zhang et al. 1999): separation of the two control distributions
        if len(veh) >= 2 and len(pos) >= 2:
            sep = abs(np.mean(veh) - np.mean(pos))
            z = 1 - 3 * (np.std(veh, ddof=1) + np.std(pos, ddof=1)) / sep if sep > 0 else -np.inf
            out["zprime"] = float(z)
            self.store.number(f"{P}/zprime", z, "", f"Z'-factor ({p.name}, {read})", prov)
            if z < ZPRIME_WARN:
                sev = "block" if z < ZPRIME_BLOCK else "warn"
                self._flag(Finding(
                    "plate.low_zprime", sev,
                    f"{p.name}: Z'-factor {z:.2f} from vehicle vs positive-control wells "
                    + ("(< 0: the control distributions overlap, so the plate cannot separate active from "
                       "inactive; do not report its results without repeating it)." if sev == "block" else
                       f"(< {ZPRIME_WARN}: marginal assay window; results are less reliable)."),
                    [p.name], {"zprime": z, "vehicle_mean": float(np.mean(veh)), "positive_mean": float(np.mean(pos)),
                               "vehicle_cv_pct": _cv(veh), "positive_cv_pct": _cv(pos)}))
        # signal window over blank
        groups = p.groups()
        means = {k: float(np.mean([v[w] for w in ws if w in v])) for k, ws in groups.items()
                 if any(w in v for w in ws)}
        ref = (float(np.mean(veh)) if veh else
               max((m for k, m in means.items() if k[0] == "standard"), default=None) or
               max((m for k, m in means.items() if k[0] != "blank"), default=None))
        if blank is not None and blank > 0 and ref is not None:
            sb = ref / blank
            out["signal_to_blank"] = sb
            self.store.number(f"{P}/signal_to_blank", sb, "", f"signal-to-blank ratio ({p.name}, {read})", prov)
            if sb < WINDOW_MIN:
                self._flag(Finding(
                    "plate.high_blank", "warn",
                    f"{p.name}: the blank wells read {blank:.4g}, only {sb:.1f}x below the "
                    + ("vehicle" if veh else "top standard/signal") + f" (expected >= {WINDOW_MIN:g}x). "
                    "Background is high (contaminated medium, reagent, or read too long).",
                    [p.name], {"blank_mean": blank, "reference": ref}))
        # replicate CV per condition, ignoring groups at background
        lo_sig = (blank or 0.0) + LOW_SIGNAL_FRAC * ((ref or 0) - (blank or 0.0))
        rows, high = [], []
        for k, ws in groups.items():
            if k[0] == "blank":
                continue
            vals = [v[w] for w in ws if w in v]
            info = WellInfo(*k)
            cv = _cv(vals)
            n_out = sum(is_outer(w, p.fmt) for w in ws)
            rows.append({"role": k[0], "name": k[1], "conc": k[2], "label": info.label(), "n": len(vals),
                         "mean": float(np.mean(vals)) if vals else None, "cv_pct": cv,
                         "outer_wells": n_out, "inner_wells": len(ws) - n_out})
            if check_cv and cv is not None and cv > CV_WARN and vals and np.mean(vals) > lo_sig:
                high.append((info.label(), cv, ws))
        if high:
            self._flag(Finding(
                "plate.high_replicate_cv", "warn",
                f"{p.name}: {len(high)} condition(s) with replicate CV > {CV_WARN:g}%: "
                + ", ".join(f"{lab} ({cv:.0f}%)" for lab, cv, _ in high[:10])
                + ("..." if len(high) > 10 else "") + ". A well may be a pipetting error or an outlier.",
                [lab for lab, _, _ in high], {"cv_pct": {lab: round(cv, 1) for lab, cv, _ in high}}))
        df = pd.DataFrame(rows)
        if len(df):
            self.store.table(f"{P}/groups", df, f"replicate statistics per condition ({p.name}, {read})", prov)
        # edge effect: outer vs inner wells of the same condition
        diffs = []
        for k, ws in groups.items():
            if k[0] in ("blank",):
                continue
            o = [v[w] for w in ws if w in v and is_outer(w, p.fmt)]
            i = [v[w] for w in ws if w in v and not is_outer(w, p.fmt)]
            if o and i and np.mean(i) > lo_sig and np.mean(i) - (blank or 0) > 0:
                b = blank or 0.0
                diffs.append((WellInfo(*k).label(), (np.mean(o) - b) / (np.mean(i) - b) - 1))
        out["edge"] = {"conditions_compared": len(diffs)}
        if len(diffs) >= EDGE_MIN_GROUPS and getattr(p, "positional", True):
            d = np.array([x for _, x in diffs])
            med = float(np.median(d))
            same = float(np.mean(np.sign(d) == np.sign(med))) if med != 0 else 0.0
            out["edge"].update({"median_outer_vs_inner_pct": 100 * med, "same_direction_frac": same})
            self.store.number(f"{P}/edge_outer_vs_inner_pct", 100 * med, "%",
                              f"median difference of outer vs inner wells, same condition ({p.name})", prov)
            if abs(med) > EDGE_DIFF_WARN and same >= EDGE_SIGN_FRAC:
                self._flag(Finding(
                    "plate.edge_effect", "warn",
                    f"{p.name}: outer-row/column wells read {100 * med:+.0f}% (median) relative to inner wells of "
                    f"the same condition, in {100 * same:.0f}% of {len(diffs)} conditions compared. This is an "
                    "edge effect (evaporation or temperature gradient); results that mix outer and inner wells are "
                    "biased. Exclude the outer wells (exclude_wells) or caveat.",
                    [p.name], {"median_pct": 100 * med, "per_condition_pct": {lab: round(100 * x, 1) for lab, x in diffs},
                               "outer_wells": sorted([w for w in p.layout if is_outer(w, p.fmt)], key=_well_order)}))
        out["saturated_wells"] = p.saturated(read)
        out["high_cv_conditions"] = [lab for lab, _, _ in high]
        self.qc_res[p.name] = out
        return out

    # -- normalization ------------------------------------------------------
    def _blank(self, p, read, v, blank_subtract):
        bw = [w for w in p.role_wells("blank") if w in v]
        return (float(np.mean([v[w] for w in bw])) if (bw and blank_subtract) else 0.0), len(bw)

    # -- outliers ------------------------------------------------------------
    def _replicate_outliers(self, p, values, roles, method, q, label=None):
        """Outlier candidates among replicate wells of the same condition (never removed here).
        values: {well: value}. rout: residuals from each group's median, scaled by the group median and pooled
        per role (so a role's groups share one robust SD), tested at FDR Q%. grubbs: per group with n >= 3."""
        out = []
        if method == "none":
            return out
        groups = {}
        for w, val in values.items():
            info = p.layout.get(w)
            if info is None or info.role not in roles or not np.isfinite(val):
                continue
            groups.setdefault(info.key(), []).append(w)
        groups = {k: ws for k, ws in groups.items() if len(ws) >= 3}
        if method == "grubbs":
            for k, ws in groups.items():
                for i, G, Gc in grubbs_outliers([values[w] for w in ws]):
                    out.append({"well": ws[i], "condition": WellInfo(*k).label(), "role": k[0],
                                "value": float(values[ws[i]]), "method": "grubbs",
                                "reason": f"Grubbs G = {G:.2f} > {Gc:.2f} (alpha {GRUBBS_ALPHA:g}, n = {len(ws)})"})
            return out
        for role in roles:
            wells, res, ngroups = [], [], 0
            for k, ws in groups.items():
                if k[0] != role:
                    continue
                med = float(np.median([values[w] for w in ws]))
                if med == 0:
                    continue
                ngroups += 1
                wells += ws
                res += [(values[w] - med) / abs(med) for w in ws]
            for i, t, pv in rout_outliers(res, ngroups, q):
                if abs(res[i]) * 100 < MIN_OUTLIER_DEV:
                    continue
                w = wells[i]
                out.append({"well": w, "condition": p.layout[w].label(), "role": role, "value": float(values[w]),
                            "method": "rout", "reason": f"ROUT Q = {q:g}%: {100 * res[i]:+.0f}% from the replicate "
                                                        f"median (t = {t:.1f}, p = {pv:.2g})"})
        return out

    def _report_outliers(self, p, rows, analysis, method, q, prov):
        """Store and flag proposed outlier wells (a finding; the wells stay in until excluded explicitly)."""
        rows = sorted({r["well"]: r for r in rows}.values(), key=lambda r: _well_order(r["well"]))
        self.outliers[p.name] = {"analysis": analysis, "method": method, "q": q, "wells": [r["well"] for r in rows],
                                 "details": rows}
        if not rows:
            return
        self.store.table(f"plate/{p.name}/outliers", pd.DataFrame(rows),
                         f"proposed outlier wells ({p.name}, {analysis}; not excluded)", prov)
        how = (f"ROUT (Q = {q:g}%)" if method == "rout" else f"Grubbs (alpha {GRUBBS_ALPHA:g})")
        self._flag(Finding(
            "plate.outlier_wells", "warn",
            f"{p.name}: {how} proposes {len(rows)} outlier well(s): "
            + ", ".join(f"{r['well']} ({r['condition']})" for r in rows[:12]) + ("..." if len(rows) > 12 else "")
            + ". They were NOT removed: every number above still includes them. If a well is a technical failure, "
            "exclude it explicitly (exclude_wells, or the scientist's review) and say so in the report.",
            [p.name], {"plate": p.name, "wells": [r["well"] for r in rows], "method": method, "details": rows}))

    def _saturated_vehicle(self, p, read, exclude_wells, blank):
        """Every vehicle well saturated: degrade instead of failing. The saturated readings (or, for overflow
        markers, the ceiling) are used as 100%, which is then a lower bound, and a finding says so."""
        ex = set(exclude_wells or ())
        vals = p.reads[read]
        top = p.ceiling(read)[0]
        ws = [w for w in p.role_wells("vehicle") if w not in ex and w in vals]
        got = {w: (vals[w] if np.isfinite(vals[w]) else top) for w in ws
               if np.isfinite(vals[w]) or (top is not None and np.isfinite(top))}
        if not got:
            return []
        self._flag(Finding(
            "plate.vehicle_saturated", "warn",
            f"{p.name}: every vehicle well is saturated ({', '.join(sorted(got, key=_well_order))}); their "
            + ("readings" if all(np.isfinite(vals[w]) for w in got) else "readings (overflow wells at the ceiling)")
            + f" ({min(got.values()):.4g}-{max(got.values()):.4g}) are used as 100% anyway. The true vehicle signal "
            "is at least this high, so viability near the top is overstated and the IC50 may shift; treat the "
            "numbers as approximate. Re-read with lower gain, dilute, or shorten the incubation; give reader_max if "
            "the ceiling is wrong.",
            [p.name], {"wells": sorted(got, key=_well_order), "values": {w: float(x) for w, x in got.items()},
                       "ceiling": top}))
        return [x - blank for x in got.values()]

    # -- dose-response ------------------------------------------------------
    def dose_response(self, plate, read=None, compounds=None, direction="inhibition", units=None,
                      constrain="auto", blank_subtract=True, exclude_wells=None, ic50_type="relative",
                      top=None, bottom=None, hill=None, constraints=None, share=None, outliers="rout",
                      outlier_q=1.0):
        p = self.plate(plate)
        read, _ = p.read(read)
        units = units or getattr(p, "units", None) or "uM"
        if direction not in ("inhibition", "activation"):
            raise PlateError("direction is 'inhibition' (viability falls: IC50) or 'activation' (EC50)")
        if constrain not in ("auto", "none", "both"):
            raise PlateError("constrain is 'auto', 'none' or 'both'")
        if ic50_type not in IC50_TYPES:
            raise PlateError("ic50_type is 'relative' (curve midpoint) or 'absolute' (dose giving 50% response)")
        if outliers not in OUTLIER_METHODS:
            raise PlateError(f"outliers is one of {OUTLIER_METHODS}")
        if isinstance(share, str):          # a settings pin gives "hill" or "top,bottom"; "none" shares nothing
            share = [x.strip() for x in share.split(",") if x.strip() and x.strip().lower() != "none"]
        share = sorted({str(s).lower() for s in (share or [])})
        if set(share) - {"top", "bottom", "hill"}:
            raise PlateError("share lists parameters fitted once for all compounds: 'top', 'bottom', 'hill'")
        allc = sorted({i.name for i in p.layout.values() if i.role == "compound"})
        user = _user_constraints(constraints, top, bottom, hill, allc)
        self._record("dose_response", plate=plate, read=read, compounds=compounds, direction=direction,
                     units=units, constrain=constrain, blank_subtract=blank_subtract, exclude_wells=exclude_wells,
                     ic50_type=None if ic50_type == "relative" else ic50_type, top=top, bottom=bottom, hill=hill,
                     constraints=constraints or None, share=share or None,
                     outliers=None if outliers == "rout" else outliers,
                     outlier_q=None if outlier_q == 1.0 else outlier_q)
        self.qc(plate, read, exclude_wells, record=False)
        v = p.usable(read, exclude_wells)
        blank, nb = self._blank(p, read, v, blank_subtract)
        veh = [v[w] - blank for w in p.role_wells("vehicle") if w in v]
        pos = [v[w] - blank for w in p.role_wells("positive") if w in v]
        if not veh:
            veh = self._saturated_vehicle(p, read, exclude_wells, blank)
        if not veh:
            raise PlateError(f"{p.name}: no usable vehicle (negative control) wells; the plate map needs role "
                             "'vehicle' wells to define 100%")
        veh_m = float(np.mean(veh))
        if direction == "activation" and not pos:
            raise PlateError(f"{p.name}: activation curves need positive-control wells (100% effect)")
        pos_m = float(np.mean(pos)) if pos else 0.0
        if abs(veh_m - pos_m) <= 0:
            raise PlateError(f"{p.name}: vehicle and positive control give the same signal")
        if direction == "inhibition":
            norm = lambda s: 100 * (s - pos_m) / (veh_m - pos_m)   # noqa: E731
            ctrl = {"a": 100.0, "d": 0.0}
            what, resp = "ic50", "viability"
            pmap = {"top": "a", "bottom": "d", "hill": "h"}
        else:
            norm = lambda s: 100 * (s - veh_m) / (pos_m - veh_m)   # noqa: E731
            ctrl = {"a": 0.0, "d": 100.0}
            what, resp = "ec50", "effect"
            pmap = {"top": "d", "bottom": "a", "hill": "h"}
        zero_def = ("positive control" if pos else "blank (no positive-control wells)")
        if not allc:
            raise PlateError(f"{p.name}: no compound wells (role 'compound' with a concentration)")
        todo = [clean_id_part(c) for c in (compounds or allc)]
        unknown = [c for c in todo if c not in {clean_id_part(x) for x in allc}]
        if unknown:
            raise PlateError(f"unknown compounds {unknown}; compounds on {p.name}: {allc}")
        prov = {"tool": "plate_dose_response", "read": read, "direction": direction, "units": units}
        res, rows, incomplete, outside, poor, few, top_fixed, undetermined, partial = {}, [], [], [], [], [], [], [], []
        P = f"plate/{p.name}"
        curves = self.curves.setdefault(p.name, {}).setdefault("dose_response", {})
        out_rows = self._replicate_outliers(p, v, ("vehicle", "positive", "blank"), outliers, outlier_q)
        # pass 1: data, free fits, which parameters are fixed
        prep = {}
        for cname in allc:
            cid = clean_id_part(cname)
            if cid not in todo:
                continue
            wells = [w for w, i in p.layout.items() if i.role == "compound" and i.name == cname
                     and i.conc is not None and i.conc > 0 and w in v]
            x = np.array([p.layout[w].conc for w in wells], float)
            y = np.array([norm(v[w] - blank) for w in wells], float)
            doses = sorted(set(x.tolist()))
            dmeans = [float(y[x == c].mean()) for c in doses]
            dtab = pd.DataFrame([{"conc": c, "n": int((x == c).sum()), f"mean_{resp}_pct": m,
                                  f"sd_{resp}_pct": float(y[x == c].std(ddof=1)) if (x == c).sum() > 1 else None,
                                  "wells": ";".join(w for w, xx in zip(wells, x) if xx == c)} for c, m in zip(doses, dmeans)])
            self.store.table(f"{P}/{cid}/doses", dtab, f"{cname}: mean {resp} per dose ({p.name})", prov)
            vy = [norm(x) for x in veh]
            self.dose_rows.setdefault(p.name, {})[cname] = (
                [{"compound": "vehicle", "conc": 0.0, "n": len(vy), "mean_pct": float(np.mean(vy)),
                  "sd_pct": float(np.std(vy, ddof=1)) if len(vy) > 1 else None, "role": "vehicle",
                  "wells": ";".join(w for w in p.role_wells("vehicle") if w in v)}]
                + [{"compound": cname, "conc": r_["conc"], "n": r_["n"], "mean_pct": r_[f"mean_{resp}_pct"],
                    "sd_pct": r_[f"sd_{resp}_pct"], "role": "compound", "wells": r_["wells"]}
                   for r_ in dtab.to_dict("records")])
            r = {"compound": cname, "id": f"{P}/{cid}/{what}", "n_doses": len(doses), "n_wells": len(wells),
                 "min_dose": min(doses) if doses else None, "max_dose": max(doses) if doses else None,
                 "units": units, "ic50_type": ic50_type}
            curves[cname] = {"wells": wells, "x": x, "y": y, "fit": None, "units": units, "direction": direction,
                             "what": what, "resp": resp}
            if len(doses) >= 2:
                r["auc"] = data_auc(doses, dmeans)
                r["auc_method"] = "trapezoid over the dose means"
            if len(doses) < MIN_DOSES:
                r.update({"status": "not fitted", "reason": f"{len(doses)} usable doses (need {MIN_DOSES})"})
                few.append(cname)
                self.store.text(f"{P}/{cid}/{what}_status", "not fitted", f"{cname} {what.upper()} status", prov)
                res[cname] = r
                rows.append(r)
                continue
            lx = np.log10(x)
            lxmin, lxmax = float(lx.min()), float(lx.max())
            free = fit_4pl(lx, y)
            missing = []
            if free is None:
                missing = ["a", "d"]
            else:
                ylo = float(y[x == doses[0]].mean()), float(y[x == doses[1]].mean())
                yhi = float(y[x == doses[-1]].mean()), float(y[x == doses[-2]].mean())
                flat = abs(free["a"] - free["d"]) < MIN_SPAN
                # a plateau counts as reached only if the fitted curve has (nearly) finished its transition
                # there and the data themselves level off; otherwise a free fit can invent a plateau
                if flat or transition(lxmin, free["logc"], free["h"]) > 1 - PLATEAU_FRAC or abs(ylo[0] - ylo[1]) > PLATEAU_STEP:
                    missing.append("a")
                if flat or transition(lxmax, free["logc"], free["h"]) < PLATEAU_FRAC or abs(yhi[0] - yhi[1]) > PLATEAU_STEP:
                    missing.append("d")
            shared_keys = {pmap[s] for s in share}
            if constrain == "both":
                fixed = dict(ctrl)
            elif constrain == "auto":
                fixed = {k: ctrl[k] for k in missing if k not in shared_keys}
            else:
                fixed = {}
            mine = {**user.get("*", {}), **user.get(cname, {})}
            ufixed = {pmap[k]: (abs(val) if k == "hill" else val) for k, val in mine.items() if val is not None}
            fixed.update(ufixed)
            prep[cname] = {"cid": cid, "r": r, "x": x, "y": y, "lx": lx, "doses": doses, "free": free,
                           "missing": missing, "fixed": fixed, "user": ufixed}
        # pass 2: the fits (one shared fit when parameters are shared)
        fits = {}
        shared_keys = {pmap[s] for s in share}
        if shared_keys and len(prep) >= 2:
            names = list(prep)
            got = fit_4pl_shared([(prep[c]["lx"], prep[c]["y"]) for c in names], [prep[c]["fixed"] for c in names],
                                 shared_keys)
            if got is not None:
                fits = dict(zip(names, got))
        for cname, d_ in prep.items():
            if cname not in fits:
                fits[cname] = fit_4pl(d_["lx"], d_["y"], d_["fixed"]) if (d_["fixed"] or d_["free"] is None) else d_["free"]
        # pass 3: statuses, IC50s (relative and absolute), AUC, artifacts
        inv_pmap = {v_: k for k, v_ in pmap.items()}
        for cname, d_ in prep.items():
            cid, r, x, y, lx, doses, missing = d_["cid"], d_["r"], d_["x"], d_["y"], d_["lx"], d_["doses"], d_["missing"]
            lxmin, lxmax = float(lx.min()), float(lx.max())
            fit = fits.get(cname)
            if fit is None:
                r.update({"status": "not fitted", "reason": "the 4PL fit did not converge"})
                self.store.text(f"{P}/{cid}/{what}_status", "not fitted", f"{cname} {what.upper()} status", prov)
                res[cname] = r
                rows.append(r)
                continue
            curves[cname]["fit"] = {k: fit[k] for k in PARAMS}
            pred = logistic4(lx, fit["a"], fit["d"], fit["logc"], fit["h"])
            ss_tot = float(np.sum((y - y.mean()) ** 2)) or 1e-12
            r2 = 1 - float(np.sum((y - pred) ** 2)) / ss_tot
            # relative IC50: the curve midpoint
            if fit["logc"] > lxmax:
                st_rel = "> max dose"
            elif fit["logc"] < lxmin:
                st_rel = "< min dose"
            else:
                st_rel = "ok"
            # an IC50 inside the doses is a number only when the data hold a curve: a fit that explains
            # under NO_CURVE_R2 of the variance is noise, and a curve whose 10-90% transition is narrower than
            # the dose spacing is a step between two doses (seen on single-well GDSC titrations: inactive drugs got "IC50s" with R^2 0.1-0.4)
            min_step = float(np.min(np.diff(np.log10(doses))))
            if st_rel == "ok" and r2 < NO_CURVE_R2:
                st_rel = "no curve"
            elif st_rel == "ok" and math.log10(81) / fit["h"] < min_step:
                st_rel = "step"     # the whole 10-90% transition fits between two adjacent doses
            # absolute IC50: the dose where the fitted curve crosses 50% (of the vehicle-to-control window)
            labs = abs_log_ic50(fit)
            if st_rel == "no curve":
                st_abs = "no curve"
            elif labs is None:
                hi_end = fit["d"]       # response at the highest dose
                reached = hi_end < 50 if direction == "inhibition" else hi_end > 50
                st_abs = "< min dose" if reached else "> max dose"
            elif labs > lxmax:
                st_abs = "> max dose"
            elif labs < lxmin:
                st_abs = "< min dose"
            elif st_rel == "step" or math.log10(81) / fit["h"] < min_step:
                st_abs = "step"
            else:
                st_abs = "ok"
            if st_rel == "ok" and labs is None:
                partial.append((cname, fit["d"]))        # the high-dose plateau
            top_v, bottom_v = (fit["a"], fit["d"]) if direction == "inhibition" else (fit["d"], fit["a"])
            user_lab = {inv_pmap[k]: val for k, val in d_["user"].items()}
            fit_desc = _fit_desc(fit["fixed"], direction, zero_def, user_lab, [inv_pmap[k] for k in fit.get("shared", [])])
            auc = curve_auc(fit, lxmin, lxmax)
            r.update({"hill": fit["h"], "top": top_v, "bottom": bottom_v, "r2": r2, "fit": fit_desc, "auc": auc,
                      "auc_method": "area under the fitted 4PL over the tested log10 dose range, / (100% x range)",
                      "plateaus_missing": [{"a": "low-dose", "d": "high-dose"}[k] for k in missing],
                      "constraints": user_lab or None, "shared": [inv_pmap[k] for k in fit.get("shared", [])] or None})
            for k, val, unit in (("hill", fit["h"], ""), ("top", top_v, "%"), ("bottom", bottom_v, "%"), ("r2", r2, ""),
                                 ("min_dose", min(doses), units), ("max_dose", max(doses), units)):
                self.store.number(f"{P}/{cid}/{k}", val, unit, f"{cname} {k} ({p.name})", prov)
            self.store.number(f"{P}/{cid}/auc", auc, "", f"{cname} AUC: area under the fitted curve over the tested "
                              f"log10 dose range, as a fraction of 100% {resp} ({p.name})", prov)
            self.store.text(f"{P}/{cid}/fit", fit_desc, f"{cname} curve fit ({p.name})", prov)
            g = np.linspace(lxmin, lxmax, 61)
            self.store.table(f"{P}/{cid}/curve", pd.DataFrame({"conc": 10 ** g, f"fit_{resp}_pct": logistic4(
                g, fit["a"], fit["d"], fit["logc"], fit["h"])}), f"{cname}: fitted 4PL at 61 doses ({p.name})", prov)
            df_ = fit["df"]
            vals = {}
            for kind, st, lv, se in (("relative", st_rel, fit["logc"], fit["se"].get("logc", float("nan"))),
                                     ("absolute", st_abs, labs, _abs_log_se(fit) if labs is not None else float("nan"))):
                sfx = "_rel" if kind == "relative" else "_abs"
                defn = ("relative: 4PL midpoint" if kind == "relative" else
                        f"absolute: dose giving 50% {resp}")
                if st == "ok":
                    lo_ci, hi_ci = _ci10(lv, se, df_)
                    vals[kind] = (10 ** lv, lo_ci, hi_ci, None)
                    self.store.number(f"{P}/{cid}/{what}{sfx}", 10 ** lv, units, f"{cname} {what.upper()} ({defn}; {p.name})", prov)
                    self.store.number(f"{P}/{cid}/{what}{sfx}_ci_low", lo_ci, units, f"{cname} {what.upper()} ({kind}) 95% CI low", prov)
                    self.store.number(f"{P}/{cid}/{what}{sfx}_ci_high", hi_ci, units, f"{cname} {what.upper()} ({kind}) 95% CI high", prov)
                else:
                    if st == "step":
                        mid = 10 ** (lv if lv is not None else fit["logc"])
                        lo_d = max([d for d in doses if d <= mid], default=min(doses))
                        hi_d = min([d for d in doses if d >= mid], default=max(doses))
                        txt = f"between {lo_d:g} and {hi_d:g} {units}"
                    elif st == "no curve":
                        txt = f"not determined (4PL R^2 {r2:.2f})"
                    else:
                        bound = max(doses) if st == "> max dose" else min(doses)
                        txt = f"{'>' if st == '> max dose' else '<'} {bound:g} {units}"
                    vals[kind] = (None, None, None, txt)
                    self.store.text(f"{P}/{cid}/{what}{sfx}", txt, f"{cname} {what.upper()} ({defn}; {p.name}; no point estimate)", prov)
                self.store.text(f"{P}/{cid}/{what}{sfx}_status", st, f"{cname} {what.upper()} status ({kind}; {p.name})", prov)
                r[f"{what}_{kind}"] = vals[kind][0]
                r[f"{what}_{kind}_text"] = vals[kind][3]
                r[f"{what}_{kind}_ci"] = [vals[kind][1], vals[kind][2]] if vals[kind][0] is not None else None
                r[f"status_{kind}"] = st
            # the chosen definition is the primary IC50 (ic50, ic50_ci_low/high, ic50_status)
            status = st_rel if ic50_type == "relative" else st_abs
            val, lo_ci, hi_ci, txt = vals[ic50_type]
            r["status"] = status
            self.store.text(f"{P}/{cid}/{what}_status", status, f"{cname} {what.upper()} status ({ic50_type}; {p.name})", prov)
            self.store.text(f"{P}/{cid}/{what}_type", ic50_type, f"{cname} {what.upper()} definition ({p.name})", prov)
            defn = "relative: 4PL midpoint" if ic50_type == "relative" else f"absolute: dose giving 50% {resp}"
            if status == "ok":
                r.update({what: val, "ci_low": lo_ci, "ci_high": hi_ci})
                self.store.number(f"{P}/{cid}/{what}", val, units, f"{cname} {what.upper()} ({defn}; {p.name})", prov)
                self.store.number(f"{P}/{cid}/{what}_ci_low", lo_ci, units, f"{cname} {what.upper()} 95% CI low", prov)
                self.store.number(f"{P}/{cid}/{what}_ci_high", hi_ci, units, f"{cname} {what.upper()} 95% CI high", prov)
            else:
                r.update({what: None, f"{what}_text": txt})
                self.store.text(f"{P}/{cid}/{what}", txt, f"{cname} {what.upper()} ({defn}; {p.name}; "
                                + ("outside the tested doses)" if status in ("> max dose", "< min dose") else "no point estimate)"), prov)
                if status in ("no curve", "step"):
                    undetermined.append((cname, status, txt))
                else:
                    outside.append(cname)
            if "d" in missing and "d" not in d_["user"]:
                incomplete.append((cname, r["plateaus_missing"]))
            elif missing and not set(missing) <= set(d_["user"]):
                top_fixed.append(cname)
            # R^2 means little when the response hardly changes over the tested doses
            if r2 < DR_R2_WARN and status == "ok":
                poor.append((cname, r2))
            # outlier candidates on this curve
            if outliers == "rout":
                resid, k = robust_4pl_resid(lx, y, fit)
                # plate-reader noise depends on the signal (proportional at high viability, additive near 0%), so a
                # residual is judged against the robust SD of wells with a similar predicted response
                hits = rout_outliers(resid, k, outlier_q, scale=binned_scale(resid, y - resid, k))
                for i, t, pv in (h for h in hits if abs(resid[h[0]]) >= MIN_OUTLIER_DEV):
                    w = curves[cname]["wells"][i]
                    out_rows.append({"well": w, "condition": p.layout[w].label(), "role": "compound", "value": float(v[w]),
                                     "method": "rout", "reason": f"ROUT Q = {outlier_q:g}%: {resid[i]:+.0f} points from "
                                                                 f"the robust 4PL (t = {t:.1f}, p = {pv:.2g})"})
            elif outliers == "grubbs":
                cw = curves[cname]["wells"]
                for c in doses:
                    idx = [i for i in range(len(cw)) if x[i] == c]
                    for j, G, Gc in grubbs_outliers(y[idx]):
                        w = cw[idx[j]]
                        out_rows.append({"well": w, "condition": p.layout[w].label(), "role": "compound",
                                         "value": float(v[w]), "method": "grubbs",
                                         "reason": f"Grubbs G = {G:.2f} > {Gc:.2f} (alpha {GRUBBS_ALPHA:g}, n = {len(idx)})"})
            r["outlier_wells"] = sorted({o["well"] for o in out_rows if o["role"] == "compound"
                                         and p.layout[o["well"]].name == cname}, key=_well_order) or None
            res[cname] = r
            rows.append(r)
        self.dose.setdefault(p.name, {}).update(res)
        self._report_outliers(p, out_rows, "dose_response", outliers, outlier_q, prov)
        if incomplete:
            self._flag(Finding(
                "plate.incomplete_curve", "warn",
                f"{p.name}: dose-response curve(s) that do not reach their high-dose plateau within the tested doses: "
                + "; ".join(f"{c} (no {' or '.join(m)} plateau)" for c, m in incomplete)
                + ". Missing plateaus were " + ("fixed at the control values (vehicle 100%, "
                                                  f"{zero_def} 0%)" if constrain != "none" else "left free")
                + f"; the {what.upper()} is less certain. Extend the dose range to confirm.",
                [c for c, _ in incomplete], {"plateaus_missing": dict(incomplete)}))
        if top_fixed:
            self._flag(Finding(
                "plate.top_plateau_fixed", "info",
                f"{p.name}: the low-dose plateau of {top_fixed} was not reached within the tested doses (the "
                "lowest doses still differ); it was " + ("fixed at the vehicle value." if constrain != "none" else
                                                         "left free."),
                top_fixed, {}))
        if outside:
            self._flag(Finding(
                "plate.ic50_out_of_range", "warn",
                f"{p.name}: the {ic50_type} {what.upper()} of {outside} lies outside the tested doses"
                + (" (for an absolute IC50 this includes curves that never reach 50%)" if ic50_type == "absolute" else "")
                + "; it is reported as '> max dose' or '< min dose', not as an extrapolated number.",
                outside, {"status": {c: res[c]["status"] for c in outside}}))
        if partial:
            self._flag(Finding(
                "plate.partial_response", "info",
                f"{p.name}: {[c for c, _ in partial]} have a relative {what.upper()} (curve midpoint) inside the doses, "
                f"but the fitted curve never crosses 50% (high-dose plateau "
                + ", ".join(f"{b:.0f}%" for _, b in partial) + f"), so the absolute {what.upper()} is '> max dose'. "
                "Say which definition is reported.", [c for c, _ in partial], {"bottom": dict(partial)}))
        if undetermined:
            self._flag(Finding(
                "plate.ic50_not_determined", "warn",
                f"{p.name}: no {what.upper()} point estimate for " + "; ".join(f"{c} ({t})" for c, _, t in undetermined)
                + f". 'not determined': the 4PL explains under {NO_CURVE_R2:g} of the variance (the response does not "
                "follow a curve; often an inactive compound with noisy wells). 'between': the whole 10-90% "
                "transition lies between two adjacent doses (a step), so the doses cannot place the midpoint more "
                "precisely. Add replicate wells or intermediate doses.", [c for c, _, _ in undetermined],
                {"status": {c: s_ for c, s_, _ in undetermined}}))
        if poor:
            self._flag(Finding("plate.poor_curve_fit", "warn",
                               f"{p.name}: 4PL fit R^2 below {DR_R2_WARN}: "
                               + ", ".join(f"{c} ({r2:.2f})" for c, r2 in poor) + ".",
                               [c for c, _ in poor], {"r2": dict(poor)}))
        if few:
            self._flag(Finding("plate.too_few_doses", "warn",
                               f"{p.name}: {few} have fewer than {MIN_DOSES} usable doses; no curve was fitted.",
                               few, {}))
        cols = ("compound", "status", what, "ci_low", "ci_high", "ic50_type", f"{what}_relative", f"{what}_absolute",
                "status_relative", "status_absolute", "auc", "hill", "top", "bottom", "r2", "n_doses", "min_dose",
                "max_dose", "units", "fit")
        tab = pd.DataFrame([{k: r.get(k) for k in cols} | {f"{what}_text": r.get(f"{what}_text"),
                                                           f"{what}_relative_text": r.get(f"{what}_relative_text"),
                                                           f"{what}_absolute_text": r.get(f"{what}_absolute_text")}
                            for r in rows])
        self.store.table(f"{P}/dose_response", tab, f"dose-response summary ({p.name})", prov)
        self._dr_figure(p, read, res, what, units, resp, ic50_type)
        return {"plate": p.name, "read": read, "direction": direction,
                "normalization": {"blank_mean": blank, "blank_wells": nb, "vehicle_mean": veh_m + blank,
                                  "zero_percent": zero_def, "zero_mean": pos_m + blank},
                "ic50_definition": (f"{ic50_type}: " + ("4PL midpoint on log10 dose" if ic50_type == "relative" else
                                                         f"dose at which the fitted curve crosses 50% {resp}")
                                    + f"; both stored ({what}_rel, {what}_abs)"),
                "outlier_wells_proposed": self.outliers.get(p.name, {}).get("wells") or None,
                "compounds": [_rounded({k: val for k, val in r.items() if not isinstance(val, (list, dict)) or k in
                                        ("constraints", "shared", "outlier_wells", f"{what}_relative_ci",
                                         f"{what}_absolute_ci")}) for r in rows],
                "qc": self.qc_res.get(p.name)}

    def _dr_figure(self, p, read, res, what, units, resp, ic50_type="relative"):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(5, 3.5))
        curves = self.curves.get(p.name, {}).get("dose_response", {})
        for cname, r in res.items():
            c = curves.get(cname)
            if c is None or not len(c["x"]):
                continue
            pts = ax.scatter(c["x"], c["y"], s=10, label=f"{cname} ({r['status']})")
            if c["fit"] is not None:
                f = c["fit"]
                g = np.geomspace(c["x"].min(), c["x"].max(), 200)
                ax.plot(g, logistic4(np.log10(g), f["a"], f["d"], f["logc"], f["h"]), lw=1, color=pts.get_facecolor()[0])
        ax.set_xscale("log")
        ax.set_xlabel(f"concentration ({units})")
        ax.set_ylabel(f"{resp} (%)")
        ax.axhline(50, lw=0.5, color="grey")
        ax.set_title(f"{what.upper()}: {ic50_type}", fontsize=8)
        ax.legend(fontsize=6)
        self.store.figure(f"plate/{p.name}/fig/dose_response", fig, f"dose-response curves ({p.name})",
                          {"tool": "plate_dose_response", "read": read})
        plt.close(fig)

    # -- standard curves (protein quantification and any standard-curve assay) ------------------------
    def protein_quant(self, plate, read=None, standards=None, model="auto", units="ug/mL", dilution=None,
                      dilutions=None, blank_subtract=True, exclude_wells=None, weighting="none", loq="recovery",
                      outliers="rout", outlier_q=1.0):
        p = self.plate(plate)
        read, _ = p.read(read)
        if model not in STD_MODELS:
            raise PlateError(f"model is one of {STD_MODELS}")
        if weighting not in WEIGHTINGS:
            raise PlateError(f"weighting is one of {WEIGHTINGS}")
        if loq not in LOQ_RULES:
            raise PlateError(f"loq is one of {LOQ_RULES}")
        if outliers not in OUTLIER_METHODS:
            raise PlateError(f"outliers is one of {OUTLIER_METHODS}")
        op = {"plate": plate, "read": read, "standards": standards, "model": model, "units": units,
              "dilution": dilution, "dilutions": dilutions, "blank_subtract": blank_subtract,
              "exclude_wells": exclude_wells, "weighting": None if weighting == "none" else weighting,
              "loq": None if loq == "recovery" else loq, "outliers": None if outliers == "rout" else outliers,
              "outlier_q": None if outlier_q == 1.0 else outlier_q}
        stds = read_standards_arg(standards, self.resolve)
        relabelled = apply_standards(p.layout, stds)     # wells the standards name (s1..s8 read as samples) -> standards
        self.qc(plate, read, exclude_wells, record=False)
        v = p.usable(read, exclude_wells)
        by_key = {_label_key(k): c for k, c in stds.items()}
        sw = {}
        for w, i in p.layout.items():
            if i.role != "standard":
                continue
            c = i.conc if i.conc is not None else stds.get(i.name, by_key.get(_label_key(i.name)))
            if c is None:
                raise PlateError(f"standard {i.name} has no concentration: give it in the plate map conc column "
                                 "or as standards={label: conc}")
            sw[w] = c
        if len({c for c in sw.values() if c > 0}) < 3:
            like = sorted({i.name for i in p.layout.values() if i.role == "sample" and STD_LIKE_RE.match(i.name)})
            raise PlateError(f"{p.name}: need at least 3 non-zero standard concentrations, found "
                             f"{sorted(set(sw.values()))}"
                             + (f"; the sample labels {like[:10]} look like standards: give standards={{label: conc}} "
                                "or the standards table file" if like else ""))
        if model in ("4pl", "5pl") and len({c for c in sw.values()}) < {"4pl": 5, "5pl": 6}[model]:
            raise PlateError(f"{p.name}: a {model.upper()} needs at least {5 if model == '4pl' else 6} standard levels")
        bw = [w for w in p.role_wells("blank") if w in v]
        zero = [w for w, c in sw.items() if c == 0 and w in v]
        if blank_subtract and bw:
            blank, blank_from = float(np.mean([v[w] for w in bw])), "blank wells"
        elif blank_subtract and zero:
            blank, blank_from = float(np.mean([v[w] for w in zero])), "zero standard"
        else:
            blank, blank_from = 0.0, "none"
        swells = [w for w in sw if w in v]
        x = np.array([sw[w] for w in swells], float)
        y = np.array([v[w] - blank for w in swells], float)
        prov = {"tool": "plate_protein_quant", "read": read, "units": units}
        P = f"plate/{p.name}"
        ux = sorted(set(x.tolist()))
        means = [float(y[x == c].mean()) for c in ux]
        dirn = np.sign(means[-1] - means[0]) or 1.0
        if np.any(np.diff(means) * dirn <= 0):
            self._flag(Finding("plate.standards_not_monotonic", "block",
                               f"{p.name}: standard signals do not change monotonically with concentration (means "
                               f"{np.round(means, 3).tolist()} for {ux}); standards may be swapped or mis-pipetted.",
                               [p.name], {"conc": ux, "mean_signal": means}))
        # linear vs quadratic: extra-sum-of-squares F-test (weighted as the fit); the quadratic must also keep
        # rising over the whole standard range (otherwise one signal maps to two concentrations)
        sig = _sigma(x, y, weighting)
        wt = 1.0 / sig ** 2 if sig is not None else np.ones_like(y)
        n = len(y)
        lin, quad = fit_standard_curve(x, y, "linear", weighting), fit_standard_curve(x, y, "quadratic", weighting)
        ss1 = float(np.sum(wt * (y - lin.f(x)) ** 2))
        ss2 = float(np.sum(wt * (y - quad.f(x)) ** 2))
        F = (ss1 - ss2) / (ss2 / (n - 3)) if n > 3 and ss2 > 0 else float("inf")
        pF = float(sps.f.sf(F, 1, n - 3)) if n > 3 and np.isfinite(F) else 0.0
        xmax = max(ux)
        c2 = quad.params
        quad_monotonic = all((2 * c2[0] * xx + c2[1]) * dirn > 0 for xx in (0.0, xmax))
        if model == "auto":
            chosen = "quadratic" if (pF < F_TEST_P and quad_monotonic) else "linear"
            why = (f"quadratic: fits better than a straight line (F-test p = {pF:.2g})" if chosen == "quadratic" else
                   ("linear: the quadratic term is not significant" if pF >= F_TEST_P else
                    "linear: the quadratic fit turns over inside the standard range") + f" (F-test p = {pF:.2g})")
        elif model == "quadratic" and not quad_monotonic:
            chosen, why = "linear", "linear: the quadratic fit turns over inside the standard range"
        else:
            chosen, why = model, f"{model}: set by the user"
        if weighting != "none":
            why += f"; weighted {weighting}"
        op["_chosen_model"] = chosen
        self._record("protein_quant", **op)
        curve = {"linear": lin, "quadratic": quad}.get(chosen) or fit_standard_curve(x, y, chosen, weighting)
        pred = curve.f(x)
        r2 = 1 - float(np.sum((y - pred) ** 2)) / (float(np.sum((y - y.mean()) ** 2)) or 1e-12)
        # back-calculated standards: recovery and precision decide the quantifiable range
        srows = []
        for c in ux:
            ys = y[x == c]
            m = float(ys.mean())
            back = curve.inv(m)
            per = [curve.inv(val) for val in ys]
            per = [b for b in per if np.isfinite(b)]
            cv_conc = _cv(per) if c > 0 and len(per) == len(ys) else None
            rec = 100 * back / c if c > 0 and np.isfinite(back) else None
            ok = (c > 0 and rec is not None and RECOVERY[0] <= rec <= RECOVERY[1]
                  and (cv_conc is None or cv_conc <= LOQ_CV))
            srows.append({"conc": c, "n": int(len(ys)), "signal_mean": m, "cv_pct": _cv((ys + blank).tolist()),
                          "back_calc": back, "recovery_pct": rec, "back_calc_cv_pct": cv_conc,
                          "within_criteria": bool(ok) if c > 0 else None})
        pos_levels = [s for s in srows if s["conc"] > 0]
        narrowed = []
        if loq == "recovery":
            best, cur = [], []
            for s in pos_levels:
                cur = cur + [s] if s["within_criteria"] else []
                if len(cur) > len(best) or (len(cur) == len(best) and cur and best and cur[-1]["conc"] > best[-1]["conc"]):
                    best = list(cur)
            if best:
                lloq, uloq = best[0]["conc"], best[-1]["conc"]
                narrowed = [s["conc"] for s in pos_levels if s["conc"] < lloq or s["conc"] > uloq]
            else:
                lloq, uloq = pos_levels[0]["conc"], pos_levels[-1]["conc"]
                self._flag(Finding(
                    "plate.no_quantifiable_range", "warn",
                    f"{p.name}: no standard back-calculates within {RECOVERY[0]:g}-{RECOVERY[1]:g}% recovery with CV "
                    f"<= {LOQ_CV:g}%; the {chosen} curve does not describe the standards. The whole standard range is "
                    "used, but the concentrations are unreliable: try another model or weighting.",
                    [p.name], {"standards": [_rounded(s) for s in srows]}))
        else:
            lloq, uloq = pos_levels[0]["conc"], pos_levels[-1]["conc"]
        if narrowed:
            self._flag(Finding(
                "plate.loq_narrowed", "info",
                f"{p.name}: standard(s) {narrowed} {units} back-calculate outside {RECOVERY[0]:g}-{RECOVERY[1]:g}% "
                f"recovery or with CV > {LOQ_CV:g}%, so the quantifiable range is {lloq:g}-{uloq:g} {units} "
                "(LLOQ/ULOQ from back-calculated recovery and precision).", [p.name],
                {"standards": [_rounded(s) for s in srows if s["conc"] in narrowed]}))
        sig_lo, sig_hi = float(curve.f(lloq)), float(curve.f(uloq))
        params = curve.named()
        vals = [("r2", r2, ""), ("f_test_p", pF, ""), ("lloq", lloq, units), ("uloq", uloq, units),
                ("blank_mean", blank, "")]
        vals += [(k, val, "") for k, val in params.items()]
        if chosen in ("4pl", "5pl"):
            vals.append(("intercept", float(curve.f(0.0)), ""))
        for k, val, unit in vals:
            self.store.number(f"{P}/curve/{k}", val, unit, f"standard curve {k} ({p.name})", prov)
        self.store.text(f"{P}/curve/model", chosen, f"standard curve model ({p.name}): {why}", prov)
        self.store.text(f"{P}/curve/weighting", weighting, f"standard curve weighting ({p.name})", prov)
        self.store.text(f"{P}/curve/loq_rule", "back-calculated recovery 80-120% and CV <= 20%" if loq == "recovery"
                        else "lowest and highest non-zero standard", f"LLOQ/ULOQ rule ({p.name})", prov)
        self.store.table(f"{P}/curve/standards", pd.DataFrame(srows), f"standard curve points ({p.name})", prov)
        gx = (np.geomspace(min(c for c in ux if c > 0), xmax, 61) if chosen in ("4pl", "5pl")
              else np.linspace(0, xmax, 61))
        self.store.table(f"{P}/curve/fit", pd.DataFrame({"conc": gx, "signal": curve.f(gx)}),
                         f"fitted {chosen} standard curve at 61 concentrations ({p.name})", prov)
        if r2 < PROTEIN_R2_WARN:
            self._flag(Finding("plate.poor_standard_curve", "warn",
                               f"{p.name}: the {chosen} standard curve has R^2 = {r2:.3f} (expected >= "
                               f"{PROTEIN_R2_WARN}).", [p.name], {"r2": r2}))
        sat = set(p.saturated(read))
        dil_all = {str(k): float(d) for k, d in (dilutions or {}).items()}
        rising = sig_hi > sig_lo
        rows = []
        for (role, name, _), ws in p.groups({"sample"}).items():
            used = [w for w in ws if w in v]
            fin = np.array([v[w] - blank for w in used])
            m = float(fin.mean()) if len(fin) else float("nan")
            cv = _cv([v[w] for w in used])
            lay_d = next((p.layout[w].dilution for w in ws if p.layout[w].dilution), None)
            dil = dil_all.get(name, lay_d if lay_d is not None else (float(dilution) if dilution else 1.0))
            if any(w in sat for w in ws) and not len(fin):
                status = "saturated"
            elif any(w in sat for w in ws):
                status = ">ULOQ"          # an overflowing replicate means the signal is above the reader's range
            elif not np.isfinite(m):
                status = "no reading"
            elif (m < sig_lo) if rising else (m > sig_lo):
                status = "<LLOQ"
            elif (m > sig_hi) if rising else (m < sig_hi):
                status = ">ULOQ"
            else:
                status = "ok"
            xw = curve.inv(m) if status == "ok" else float("nan")
            if status == "ok" and not np.isfinite(xw):
                status = "outside curve"
            conc = xw * dil if status == "ok" else float("nan")
            sid = f"{P}/{clean_id_part(name)}"
            self.store.number(sid + "/signal_mean", m, "", f"mean blank-subtracted signal of {name}", {**prov, "wells": ws})
            self.store.number(sid + "/cv_pct", cv if cv is not None else float("nan"), "%", f"replicate CV of {name}", prov)
            if status == "ok":
                self.store.number(sid + "/conc", conc, units, f"concentration of {name} (dilution x{dil:g} applied)",
                                  {**prov, "dilution": dil})
            sprov = {**prov, "dilution": dil}                   # the sample's limits, for censored-value tests
            if status in ("<LLOQ", ">ULOQ"):
                sprov.update(lloq=lloq * dil, uloq=uloq * dil)
            self.store.text(sid + "/status", status, f"quantification status of {name}", sprov)
            rows.append({"sample": name, "conc": conc if status == "ok" else None, "status": status, "dilution": dil,
                         "signal_mean": m, "cv_pct": cv, "n_wells": len(used), "wells": ";".join(ws),
                         "id": sid + ("/conc" if status == "ok" else "/status")})
        out_rng = [r_["sample"] for r_ in rows if r_["status"] != "ok"]
        if out_rng:
            self._flag(Finding(
                "plate.samples_out_of_range", "warn",
                f"{p.name}: {len(out_rng)} sample(s) outside the quantifiable range {lloq:g}-{uloq:g} {units} (in the "
                "well) are reported as <LLOQ/>ULOQ, not extrapolated. Re-assay at another dilution.",
                out_rng, {"status": {r_["sample"]: r_["status"] for r_ in rows if r_["status"] != "ok"}}))
        out_rows = self._replicate_outliers(p, v, ("standard", "sample", "blank"), outliers, outlier_q)
        self._report_outliers(p, out_rows, "standard_curve", outliers, outlier_q, prov)
        df = pd.DataFrame(rows)
        self.store.table(f"{P}/protein", df, f"concentrations from the standard curve ({p.name})", prov)
        self.protein[p.name] = {"rows": rows, "model": chosen, "units": units}
        self.curves.setdefault(p.name, {})["standard_curve"] = {
            "curve": curve, "x": x, "y": y, "wells": swells, "srows": srows, "lloq": lloq, "uloq": uloq,
            "units": units, "weighting": weighting, "r2": r2, "blank": blank}
        self._curve_figure(p, x, y, curve, units, lloq, uloq)
        return {**({"standards_from_labels": sorted({p.layout[w].name for w in relabelled})} if relabelled else {}),
                "plate": p.name, "read": read, "blank": {"mean": blank, "from": blank_from},
                "curve": {"model": chosen, "why": why, "weighting": weighting, "r2": r2,
                          "params": {k: float(f"{val:.6g}") for k, val in params.items()},
                          **({"coef_c_b_a": [float(c) for c in curve.params]} if chosen in ("linear", "quadratic") else {}),
                          "f_test_p": pF, "lloq": lloq, "uloq": uloq, "units": units,
                          "loq_rule": loq, "standards_outside_criteria": narrowed or None,
                          "ids": {"model": f"{P}/curve/model", "r2": f"{P}/curve/r2", "lloq": f"{P}/curve/lloq",
                                  "uloq": f"{P}/curve/uloq"}},
                "standards": [_rounded(s) for s in srows],
                "outlier_wells_proposed": self.outliers.get(p.name, {}).get("wells") or None,
                "samples": [_rounded({k: r_[k] for k in ("sample", "conc", "status", "dilution", "cv_pct", "id")})
                            for r_ in rows]}

    def _curve_figure(self, p, x, y, curve, units, lloq, uloq):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(5, 3.5))
        ax.scatter(x, y, s=10, label="standards")
        if curve.model in ("4pl", "5pl"):
            g = np.geomspace(max(min(x[x > 0]), 1e-12), x.max(), 200)
            ax.set_xscale("log")
        else:
            g = np.linspace(0, x.max(), 200)
        ax.plot(g, curve.f(g), lw=1, label=f"{curve.model} fit")
        ax.axvspan(lloq, uloq, color="grey", alpha=0.1, label="LLOQ-ULOQ")
        ax.set_xlabel(f"concentration ({units})")
        ax.set_ylabel("signal (blank-subtracted)")
        ax.legend(fontsize=7)
        self.store.figure(f"plate/{p.name}/fig/standard_curve", fig, f"standard curve ({p.name})",
                          {"tool": "plate_protein_quant"})
        plt.close(fig)

    # -- reporter -----------------------------------------------------------
    def reporter(self, plate, read=None, normalizer=None, control=None, blank_subtract=True, exclude_wells=None,
                 outliers="rout", outlier_q=1.0, pairs=None):
        p = self.plate(plate)
        read, _ = p.read(read)
        if outliers not in OUTLIER_METHODS:
            raise PlateError(f"outliers is one of {OUTLIER_METHODS}")
        if normalizer is not None:
            normalizer = clean_id_part(normalizer)
            p.read(normalizer)
            if normalizer == read:
                raise PlateError("the normalizer read must differ from the reporter read")
        self._record("reporter", plate=plate, read=read, normalizer=normalizer, control=control, pairs=pairs,
                     blank_subtract=blank_subtract, exclude_wells=exclude_wells,
                     outliers=None if outliers == "rout" else outliers, outlier_q=None if outlier_q == 1.0 else outlier_q)
        # with a normalizer, well-to-well spread of the raw reads is expected (transfection); the ratio CV is
        # what is checked
        self.qc(plate, read, exclude_wells, record=False, check_cv=normalizer is None)
        v = p.usable(read, exclude_wells)
        b1, _ = self._blank(p, read, v, blank_subtract)
        ratio, low = {}, []
        if normalizer:
            self.qc(plate, normalizer, exclude_wells, record=False, check_cv=False)
            vn = p.usable(normalizer, exclude_wells)
            b2, _ = self._blank(p, normalizer, vn, blank_subtract)
            cells = [w for w, i in p.layout.items() if i.role not in ("blank",) and w in v and w in vn]
            med = float(np.median([vn[w] - b2 for w in cells])) if cells else 0.0
            for w in cells:
                den = vn[w] - b2
                if den <= LOW_NORMALIZER_FRAC * med:
                    low.append(w)       # a failed transfection: the ratio would be noise over noise
                    continue
                ratio[w] = (v[w] - b1) / den
        else:
            ratio = {w: v[w] - b1 for w, i in p.layout.items() if i.role != "blank" and w in v}
        if low:
            self._flag(Finding(
                "plate.low_normalizer", "warn",
                f"{p.name}: {len(low)} well(s) have {normalizer} signal below {100 * LOW_NORMALIZER_FRAC:.0f}% of the "
                "plate median (failed transfection or empty well); they are left out of the ratios.",
                [p.name], {"wells": low}))
        groups = {}
        for w, r_ in ratio.items():
            groups.setdefault(p.layout[w].key(), []).append(w)
        labels = {k: WellInfo(*k).label() for k in groups}
        if pairs:
            return self._reporter_pairs(p, read, normalizer, ratio, groups, labels, pairs, low)
        if control is None:
            ck = [k for k in groups if k[0] == "vehicle"]
            if len(ck) != 1:
                raise PlateError(f"{p.name}: give control=<condition> (vehicle conditions found: "
                                 f"{[labels[k] for k in ck]}; conditions: {sorted(labels.values())})")
            ck = ck[0]
        else:
            ck = next((k for k, lab in labels.items() if lab == control or clean_id_part(lab) == clean_id_part(control)),
                      None)
            if ck is None:
                raise PlateError(f"no condition {control!r}; conditions: {sorted(labels.values())}")
        ctrl_m = float(np.mean([ratio[w] for w in groups[ck]]))
        if ctrl_m <= 0:
            raise PlateError(f"{p.name}: the control {labels[ck]} has no signal above blank")
        prov = {"tool": "plate_reporter", "read": read, "normalizer": normalizer, "control": labels[ck]}
        P = f"plate/{p.name}"
        rows = []
        for k, ws in groups.items():
            f = np.array([ratio[w] / ctrl_m for w in ws])
            n = len(f)
            m = float(f.mean())
            if n > 1:
                se = float(f.std(ddof=1) / math.sqrt(n))
                tq = sps.t.ppf(0.975, n - 1)
                ci = (m - tq * se, m + tq * se)
            else:
                ci = (float("nan"), float("nan"))
            lab = labels[k]
            cid = f"{P}/{clean_id_part(lab)}"
            rm = float(np.mean([ratio[w] for w in ws]))
            cv = _cv([ratio[w] for w in ws])
            self.store.number(cid + "/ratio", rm, "", f"mean {read}" + (f"/{normalizer}" if normalizer else "")
                              + f" of {lab}", {**prov, "wells": ws})
            self.store.number(cid + "/fold", m, "", f"fold over {labels[ck]} of {lab}", prov)
            self.store.number(cid + "/fold_ci_low", ci[0], "", f"fold 95% CI low ({lab})", prov)
            self.store.number(cid + "/fold_ci_high", ci[1], "", f"fold 95% CI high ({lab})", prov)
            self.store.number(cid + "/ratio_cv_pct", cv if cv is not None else float("nan"), "%", f"ratio CV ({lab})", prov)
            rows.append({"condition": lab, "role": k[0], "fold": m, "fold_ci_low": ci[0], "fold_ci_high": ci[1],
                         "ratio_mean": rm, "cv_pct": cv, "n": n, "id": cid + "/fold"})
        hi_cv = [r_["condition"] for r_ in rows if r_["cv_pct"] is not None and r_["cv_pct"] > CV_WARN]
        if hi_cv:
            self._flag(Finding("plate.high_ratio_cv", "warn",
                               f"{p.name}: reporter ratio CV > {CV_WARN:g}% in {hi_cv}.", hi_cv,
                               {"cv_pct": {r_["condition"]: r_["cv_pct"] for r_ in rows if r_["condition"] in hi_cv}}))
        out_rows = self._replicate_outliers(p, ratio, ("vehicle", "positive", "sample", "compound"), outliers, outlier_q)
        for o in out_rows:
            o["reason"] = "ratio: " + o["reason"]
        self._report_outliers(p, out_rows, "reporter", outliers, outlier_q, prov)
        self.store.table(f"{P}/reporter", pd.DataFrame(rows), f"reporter fold changes ({p.name})", prov)
        self.reporter_res[p.name] = {"rows": rows, "control": labels[ck]}
        return {"plate": p.name, "read": read, "normalizer": normalizer, "control": labels[ck],
                "blank_mean": b1, "excluded_low_normalizer": low,
                "outlier_wells_proposed": self.outliers.get(p.name, {}).get("wells") or None,
                "conditions": [_rounded(r_) for r_ in rows]}

    def _reporter_pairs(self, p, read, normalizer, ratio, groups, labels, pairs, low):
        """Each test condition over its own control condition (e.g. stop-codon readthrough: a UGA construct over
        its UGG twin), as a ratio of the mean normalized signals and as a percentage. pairs: {test: control}, or
        "A=B": every condition whose name contains the token A is paired with the same name with B instead."""
        by_label = {}
        for k, lab in labels.items():
            by_label[lab] = k
            by_label.setdefault(clean_id_part(lab), k)

        def find(name):
            return by_label.get(name) or by_label.get(clean_id_part(name))
        if isinstance(pairs, str):
            if "=" not in pairs:
                raise PlateError('pairs is {test: control} or "A=B" (the token A in a test name becomes B in its control)')
            a, b = (x.strip() for x in pairs.split("=", 1))
            pairs = {lab: lab.replace(a, b) for lab in labels.values() if a in lab and lab.replace(a, b) != lab}
            if not pairs:
                raise PlateError(f"no condition name contains {a!r}; conditions: {sorted(labels.values())}")
        prov = {"tool": "plate_reporter", "read": read, "normalizer": normalizer, "pairs": pairs}
        P = f"plate/{p.name}"
        rows, missing = [], []
        for test, ctrl in pairs.items():
            kt, kc = find(test), find(ctrl)
            if kt is None or kc is None:
                missing.append(test if kt is None else ctrl)
                continue
            mt = float(np.mean([ratio[w] for w in groups[kt]]))
            mc = float(np.mean([ratio[w] for w in groups[kc]]))
            if mc <= 0:
                missing.append(f"{ctrl} (no signal)")
                continue
            val = mt / mc
            cid = f"{P}/{clean_id_part(labels[kt])}"
            self.store.number(cid + "/pair_ratio", val, "", f"{labels[kt]} over {labels[kc]}",
                              {**prov, "test_wells": groups[kt], "control_wells": groups[kc]})
            self.store.number(cid + "/pair_pct", 100 * val, "%", f"{labels[kt]} as % of {labels[kc]}", prov)
            rows.append({"condition": labels[kt], "control": labels[kc], "pair_ratio": val, "pair_pct": 100 * val,
                         "ratio_mean": mt, "control_ratio_mean": mc, "n": len(groups[kt]), "n_control": len(groups[kc]),
                         "id": cid + "/pair_pct"})
        if missing:
            raise PlateError(f"{p.name}: no condition {sorted(set(missing))}; conditions: {sorted(labels.values())}")
        self.store.table(f"{P}/reporter_pairs", pd.DataFrame(rows), f"paired reporter ratios ({p.name})", prov)
        self.reporter_res[p.name] = {"rows": rows, "control": "paired"}
        return {"plate": p.name, "read": read, "normalizer": normalizer, "pairs": len(rows),
                "excluded_low_normalizer": low, "conditions": [_rounded(r_) for r_ in rows]}

    # -- kinetic reads --------------------------------------------------------
    def load_dose_table(self, file, sheet=None, readout="absorbance", reader_max=None, units=None, prefix=None):
        """Every dose block of a dose-in-rows workbook (read_dose_table) as its own plate, ready for dose_response:
        dose 0 / 'vehicle' rows are the vehicle (100%), 'blank' rows the blank, other rows the compound (the
        block's series). Wells are numbered in reading order (A1, A2, ...): they are not plate positions, so no
        edge-effect check is made. Each plate keeps its block's titles (title_1, title_2, ..., with the first
        number of each as title_<k>_value) for the tables."""
        readout = (readout or "absorbance").lower()
        if readout not in ("absorbance", "fluorescence", "luminescence"):
            raise PlateError("readout is absorbance, fluorescence or luminescence")
        f, _ = split_spec(file)
        path = self.resolve(f)
        blocks = read_dose_table(path, sheet)
        multi_sheet = len({b["sheet"] for b in blocks}) > 1
        self._record("load_dose_table", file=file, sheet=sheet, readout=readout, reader_max=reader_max,
                     units=units, prefix=prefix)
        allvals = [v for b in blocks for r in b["rows"] for v in r[3]]
        ceiling = self._ceiling(reader_max, readout, path, allvals)
        plates, used = [], set(self.plates)
        for b in blocks:
            titles = ([b["sheet"]] if multi_sheet else []) + b["titles"]
            base = clean_id_part(" ".join([prefix or ""] + titles + [b["compound"]]).strip())
            name, k = base, 2
            while name in used:
                name, k = f"{base}_{k}", k + 1
            used.add(name)
            nwell = sum(len(r[3]) for r in b["rows"])
            fmt = 96 if nwell <= 96 else 384 if nwell <= 384 else 1536
            nrow, ncol = FORMATS[fmt]
            wells = (f"{ROW_LABELS[i // ncol]}{i % ncol + 1}" for i in range(nrow * ncol))
            layout, vals, dose_rows = {}, {}, []
            for lab, d, role, vs in b["rows"]:
                ws = []
                for v in vs:
                    if isinstance(v, float) and math.isnan(v):
                        continue
                    w = next(wells)
                    ws.append(w)
                    layout[w] = (WellInfo("compound", b["compound"], d) if role == "compound" else
                                 WellInfo(role, "vehicle" if role == "vehicle" else "blank"))
                    vals[w] = v
                dose_rows.append({"label": lab, "dose": d, "role": role, "wells": ";".join(ws)})
            p = Plate(name, {"signal": vals}, layout, readout, ceiling[0],
                      {"layout": f"{f} {b['cells']}", "signal": f"{f} {b['cells']}"}, fmt)
            p.ceilings = {"signal": ceiling}
            p.positional = False
            p.units = units or b["units"]
            p.labels = {"block": b["header"], "series": b["compound"], "cells": b["cells"],
                        **({"sheet": b["sheet"]} if b["sheet"] else {})}
            for i, t in enumerate(titles, 1):
                p.labels[f"title_{i}"] = t
                p.labels[f"title_{i}_value"] = _first_number(t)
            self.plates[name] = p
            self.store.table(f"plate/{name}/block", pd.DataFrame(dose_rows),
                             f"dose rows of block {b['cells']} ({name})", {"tool": "plate_load_dose_table", "file": f})
            sat = p.saturated("signal")
            plates.append({"plate": name, "titles": titles, "series": b["compound"], "header": b["header"],
                           "units": p.units, "cells": (f"{b['sheet']}!" if b["sheet"] else "") + b["cells"],
                           "doses": sorted({d for _, d, r, _ in b["rows"] if r == "compound"}),
                           "replicates": max(len(r[3]) for r in b["rows"]),
                           "vehicle_wells": sum(1 for i in layout.values() if i.role == "vehicle"),
                           "blank_wells": sum(1 for i in layout.values() if i.role == "blank"),
                           "saturated_wells": sat})
        sat_n = sum(len(x["saturated_wells"]) for x in plates)
        if sat_n:
            self._flag(Finding(
                "plate.saturated_wells", "warn",
                f"{Path(f).name}: {sat_n} reading(s) at the reader's maximum (overflow or >= {ceiling[0]:g}, "
                f"{_CEIL_SRC[ceiling[1]]}); their true signal is unknown, so they are left out of every calculation.",
                [x["plate"] for x in plates if x["saturated_wells"]],
                {"wells": {x["plate"]: x["saturated_wells"] for x in plates if x["saturated_wells"]},
                 "ceiling": {"value": ceiling[0], "source": ceiling[1]}}))
        if readout == "absorbance":
            high = {x["plate"]: [w for w, v in self.plates[x["plate"]].reads["signal"].items()
                                 if np.isfinite(v) and v > ABS_HIGH_OD and w not in x["saturated_wells"]]
                    for x in plates}
            high = {k: v for k, v in high.items() if v}
            if high:
                self._flag(Finding(
                    "plate.high_od", "warn",
                    f"{Path(f).name}: {sum(map(len, high.values()))} reading(s) above {ABS_HIGH_OD:g} OD with no "
                    "overflow marker or clipped plateau, kept as measurements. Absorbance this high is outside most "
                    "readers' linear range (it can under-read the true signal); if these define 100% (vehicle), say "
                    "so in the report. Give reader_max to treat them as saturated instead.",
                    list(high), {"wells": high}))
        nov = [x["plate"] for x in plates if not x["vehicle_wells"]]
        if nov:
            self._flag(Finding(
                "plate.no_vehicle_rows", "warn",
                f"{Path(f).name}: block(s) {nov} have no 0-dose or vehicle row, so dose_response has no 100% "
                "reference for them.", nov, {}))
        return {"file": Path(f).name, "plates": plates, "reader_max": ceiling[0],
                "reader_max_source": _CEIL_SRC[ceiling[1]],
                "next": "plate_dose_response(plate=...) for each plate (units default to the block header's); "
                        "plate_write_table what='ic50' / 'doses' writes all of them with their titles"}

    def load_kinetic(self, name, layout_file, kinetic_file, readout="absorbance", time_units="min", reader_max=None,
                     plate_format_=None):
        """A kinetic read (a time series per well): a long table (well, time, value), a reader export with one
        column per well and one row per time point (Gen5/SoftMax style), or one row per well with a time row
        (Tecan/Magellan style)."""
        name = clean_id_part(name)
        readout = (readout or "absorbance").lower()
        if readout not in ("absorbance", "fluorescence", "luminescence"):
            raise PlateError("readout is absorbance, fluorescence or luminescence")
        if time_units not in TIME_UNITS:
            raise PlateError(f"time_units is one of {sorted(TIME_UNITS)}")
        f, _ = split_spec(kinetic_file)
        series = read_kinetic(self.resolve(f), time_units)
        top, src = self._ceiling(reader_max, readout, self.resolve(f),
                                 [x for _, y in series.values() for x in np.asarray(y, float).tolist()])
        fl, _ = split_spec(layout_file)
        layout = read_layout(self.resolve(fl))
        missing = sorted((w for w in layout if w not in series), key=_well_order)
        if missing:
            raise PlateError(f"plate map uses wells with no kinetic trace: {missing[:12]}")
        fmt = int(plate_format_) if plate_format_ else plate_format(list(layout) + list(series))
        final = {w: float(y[np.isfinite(y)][-1]) if np.isfinite(y).any() else float("nan") for w, (t, y) in series.items()}
        p = Plate(name, {"final": final}, layout, readout, top, {"layout": layout_file, "kinetic": kinetic_file}, fmt)
        p.ceilings = {"final": (top, src)}
        p.kinetic, p.time_units = series, time_units
        self.plates[name] = p
        self._record("load_kinetic", name=name, layout_file=layout_file, kinetic_file=kinetic_file, readout=readout,
                     time_units=time_units, reader_max=reader_max, plate_format_=plate_format_)
        self.store.text(f"plate/{name}/format", f"{fmt}-well {readout}, kinetic", f"plate format ({name})",
                        {"tool": "plate_load_kinetic", "files": p.files})
        sat = sorted((w for w, (t, y) in series.items() if w in layout and
                      (np.isinf(y).any() or (top is not None and np.nanmax(np.where(np.isfinite(y), y, -np.inf)) >= top))),
                     key=_well_order)
        if sat:
            self._flag(Finding("plate.saturated_wells", "warn",
                               f"{name}: {len(sat)} well(s) reach the reader's maximum at some time point; those "
                               "points are left out of the slopes.", [name], {"wells": {"kinetic": sat}}))
        npts = sorted({len(t) for t, _ in series.values()})
        times = next(iter(series.values()))[0]
        return {"plate": name, "format": fmt, "readout": readout, "wells": len(series), "time_points": npts,
                "time_range": [float(np.nanmin(times)), float(np.nanmax(times))], "time_units": time_units,
                "wells_by_role": {r: sum(1 for i in layout.values() if i.role == r) for r in
                                  sorted({i.role for i in layout.values()})},
                "saturated_wells": sat}

    def kinetic(self, plate, window=None, fit_range=None, threshold=None, scale="linear", direction="increase",
                blank_subtract=True, exclude_wells=None, outliers="rout", outlier_q=1.0):
        """Per well: the steepest slope over `window` consecutive points (Vmax; or the slope over fit_range
        [t0, t1]), the lag time (where the tangent at Vmax crosses the starting level), the time to reach
        `threshold`, and on scale='log' (growth curves, ln of the signal) the maximum specific growth rate and
        doubling time. Per condition: mean, SD and n of the per-well values."""
        p = self.plate(plate)
        if getattr(p, "kinetic", None) is None:
            raise PlateError(f"{p.name} has no kinetic read; load it with plate_load_kinetic")
        if scale not in ("linear", "log"):
            raise PlateError("scale is 'linear' (signal) or 'log' (ln signal: growth rate, doubling time)")
        if direction not in ("increase", "decrease"):
            raise PlateError("direction is 'increase' or 'decrease'")
        if outliers not in OUTLIER_METHODS:
            raise PlateError(f"outliers is one of {OUTLIER_METHODS}")
        if fit_range is not None and (len(fit_range) != 2 or float(fit_range[0]) >= float(fit_range[1])):
            raise PlateError("fit_range is [start, end] in the time units of the read")
        win = int(window) if window else KINETIC_WINDOW
        if win < 3:
            raise PlateError("window is at least 3 time points")
        self._record("kinetic", plate=plate, window=window, fit_range=fit_range, threshold=threshold,
                     scale=None if scale == "linear" else scale, direction=None if direction == "increase" else direction,
                     blank_subtract=blank_subtract, exclude_wells=exclude_wells,
                     outliers=None if outliers == "rout" else outliers, outlier_q=None if outlier_q == 1.0 else outlier_q)
        tu = p.time_units
        ex = set(exclude_wells or ())
        top = p.reader_max

        def clean(w):
            t, y = p.kinetic[w]
            y = np.where(np.isinf(y) | ((y >= top) if top is not None else False), np.nan, y)
            return t, y
        blanks = [w for w in p.role_wells("blank") if w not in ex]
        bser = None
        if blank_subtract and blanks:
            t0 = p.kinetic[blanks[0]][0]
            bser = (t0, np.nanmean([np.interp(t0, *clean(w)) for w in blanks], axis=0))
        prov = {"tool": "plate_kinetic", "scale": scale, "window": win, "time_units": tu}
        sig_u = "ln(signal)" if scale == "log" else "signal"
        sgn = 1.0 if direction == "increase" else -1.0
        wrows, curves_rows, nonlin, short, not_reached = [], [], [], [], []
        per_well = {}
        for w, info in sorted(p.layout.items(), key=lambda t: _well_order(t[0])):
            if info.role == "blank" or w in ex:
                continue
            t, y = clean(w)
            if bser is not None:
                y = y - np.interp(t, *bser)
            ok = np.isfinite(y) & np.isfinite(t)
            z = np.log(np.where(y > 0, y, np.nan)) if scale == "log" else y
            ok &= np.isfinite(z)
            tt, zz, yy = t[ok], z[ok], y[ok]
            row = {"well": w, "condition": info.label(), "role": info.role, "n_points": int(len(tt))}
            if fit_range is not None:
                m = (tt >= float(fit_range[0])) & (tt <= float(fit_range[1]))
                cands = [np.flatnonzero(m)] if m.sum() >= 3 else []
            else:
                cands = [np.arange(i, i + win) for i in range(0, len(tt) - win + 1)]
            best = None
            for idx in cands:
                sl, ic, rv, *_ = sps.linregress(tt[idx], zz[idx])
                if best is None or sgn * sl > sgn * best[0]:
                    best = (sl, ic, rv * rv, idx)
            if best is None:
                row["status"] = "too few points"
                short.append(w)
                wrows.append(row)
                continue
            sl, ic, r2w, idx = best
            row.update({"vmax": float(sl), "window_start": float(tt[idx[0]]), "window_end": float(tt[idx[-1]]),
                        "window_r2": float(r2w), "status": "ok"})
            if r2w < KINETIC_R2_WARN:
                nonlin.append((w, r2w))
            # lag: where the tangent at the steepest point meets the starting level (Zwietering et al. 1990)
            z0 = float(np.mean(zz[:min(3, len(zz))]))
            if sl * sgn > 0:
                lag = (z0 - ic) / sl
                row["lag"] = float(max(lag, float(tt[0])))
            if scale == "log" and sl > 0:
                row["mu_max"] = float(sl)
                row["doubling_time"] = float(math.log(2) / sl)
            if threshold is not None:
                thr = float(threshold)
                hit = np.flatnonzero(sgn * (yy - thr) >= 0)
                if len(hit) and hit[0] > 0:
                    i = hit[0]
                    row["time_to_threshold"] = float(np.interp(thr * sgn, [sgn * yy[i - 1], sgn * yy[i]], [tt[i - 1], tt[i]]))
                elif len(hit):
                    row["time_to_threshold"] = float(tt[0])
                else:
                    row["time_to_threshold_text"] = f"not reached by {tt[-1]:g} {tu}"
                    not_reached.append(w)
            per_well[w] = row
            wrows.append(row)
        if not per_well:
            raise PlateError(f"{p.name}: no well has enough time points for a {win}-point window")
        P = f"plate/{p.name}"
        self.store.table(f"{P}/kinetic/wells", pd.DataFrame(wrows), f"kinetic results per well ({p.name})", prov)
        # per condition
        groups = {}
        for w, r_ in per_well.items():
            groups.setdefault(p.layout[w].label(), []).append(w)
        crow = []
        units = {"vmax": f"{sig_u}/{tu}", "lag": tu, "time_to_threshold": tu, "doubling_time": tu, "mu_max": f"1/{tu}"}
        for cond, ws in groups.items():
            cid = f"{P}/{clean_id_part(cond)}"
            out = {"condition": cond, "n": len(ws), "wells": ";".join(ws)}
            for k in ("vmax", "lag", "time_to_threshold", "doubling_time", "mu_max"):
                vals = [per_well[w][k] for w in ws if k in per_well[w]]
                if not vals:
                    continue
                m = float(np.mean(vals))
                sd = float(np.std(vals, ddof=1)) if len(vals) > 1 else float("nan")
                out[k], out[f"{k}_sd"], out[f"{k}_n"] = m, sd, len(vals)
                lab = {"vmax": f"maximum slope (Vmax, {win}-point window)" if fit_range is None else
                       f"slope over {fit_range[0]:g}-{fit_range[1]:g} {tu}", "lag": "lag time (tangent at Vmax)",
                       "time_to_threshold": f"time to reach {threshold}", "doubling_time": "doubling time",
                       "mu_max": "maximum specific growth rate"}[k]
                self.store.number(f"{cid}/{k}", m, units[k], f"{cond}: {lab}, mean of {len(vals)} well(s) ({p.name})",
                                  {**prov, "wells": ws})
                self.store.number(f"{cid}/{k}_sd", sd, units[k], f"{cond}: {lab}, SD ({p.name})", prov)
            if threshold is not None and "time_to_threshold" not in out:
                txt = f"not reached by {max(p.kinetic[w][0][-1] for w in ws):g} {tu}"
                out["time_to_threshold_text"] = txt
                self.store.text(f"{cid}/time_to_threshold", txt, f"{cond}: time to reach {threshold} ({p.name})", prov)
            crow.append(out)
            # mean trace of the condition for the figure
            t0 = p.kinetic[ws[0]][0]
            ys = []
            for w in ws:
                t, y = clean(w)
                if bser is not None:
                    y = y - np.interp(t, *bser)
                ys.append(np.interp(t0, t, y))
            ys = np.array(ys)
            for i, tv in enumerate(t0):
                curves_rows.append({"condition": cond, "time": float(tv), "mean": float(np.nanmean(ys[:, i])),
                                    "sd": float(np.nanstd(ys[:, i], ddof=1)) if len(ws) > 1 else None})
        self.store.table(f"{P}/kinetic", pd.DataFrame(crow), f"kinetic results per condition ({p.name})", prov)
        self.store.table(f"{P}/kinetic/curves", pd.DataFrame(curves_rows),
                         f"mean kinetic trace per condition ({'blank-subtracted ' if bser is not None else ''}signal; {p.name})", prov)
        self.store.text(f"{P}/kinetic/method", (f"steepest {win}-point window" if fit_range is None else
                                                f"fixed window {fit_range[0]:g}-{fit_range[1]:g} {tu}")
                        + f" on {sig_u}", f"kinetic slope method ({p.name})", prov)
        if nonlin:
            self._flag(Finding("plate.kinetic_nonlinear_window", "warn",
                               f"{p.name}: the slope window is not linear (R^2 < {KINETIC_R2_WARN}) in "
                               f"{len(nonlin)} well(s): " + ", ".join(f"{w} ({r:.2f})" for w, r in nonlin[:10])
                               + ". Use a shorter window or a fixed fit_range on the linear phase.",
                               [p.name], {"wells": dict(nonlin)}))
        if short:
            self._flag(Finding("plate.kinetic_too_few_points", "warn",
                               f"{p.name}: {short} have fewer usable time points than the window ({win}).",
                               [p.name], {"wells": short}))
        if not_reached:
            self._flag(Finding("plate.threshold_not_reached", "info",
                               f"{p.name}: {len(not_reached)} well(s) never reach the threshold {threshold}; their time "
                               "to threshold is reported as 'not reached', not extrapolated.", [p.name],
                               {"wells": not_reached}))
        out_rows = self._replicate_outliers(p, {w: r_["vmax"] for w, r_ in per_well.items()},
                                            ("vehicle", "positive", "compound", "sample", "standard"), outliers, outlier_q)
        for o in out_rows:
            o["reason"] = "Vmax: " + o["reason"]
        self._report_outliers(p, out_rows, "kinetic", outliers, outlier_q, prov)
        self.kinetic_res[p.name] = {"rows": crow, "wells": wrows}
        return {"plate": p.name, "scale": scale, "window": win if fit_range is None else None, "fit_range": fit_range,
                "time_units": tu, "blank_subtracted": bser is not None,
                "outlier_wells_proposed": self.outliers.get(p.name, {}).get("wells") or None,
                "conditions": [_rounded({k: val for k, val in r_.items() if k != "wells"}) for r_ in crow],
                "ids": {"vmax": f"{P}/<condition>/vmax", "lag": f"{P}/<condition>/lag"}}

    # -- the scientist's review ----------------------------------------------
    def _last_op(self, plate, ops=("dose_response", "protein_quant", "kinetic", "reporter")):
        for o in reversed(self.ops):
            if o["op"] in ops and clean_id_part(o.get("plate", "")) == plate:
                return o
        return None

    def review_payload(self, plates=None, n_curve=REVIEW_CURVE_POINTS):
        """What the review card shows: per plate a heatmap grid of wells and per compound / standard curve the
        points, the fitted curve sampled at n_curve doses, the IC50s or LLOQ/ULOQ, and the proposed outliers."""
        names = [clean_id_part(x) for x in (plates or [])] or [n for n in self.plates if self._last_op(n)]
        out_plates, curves, proposed = [], [], {}
        for name in names:
            p = self.plate(name)
            op = self._last_op(name) or {}
            read = op.get("read") or next(iter(p.reads))
            if read not in p.reads:
                read = next(iter(p.reads))
            excluded = sorted(op.get("exclude_wells") or [], key=_well_order)
            outl = self.outliers.get(name, {})
            reasons = {d["well"]: d["reason"] for d in outl.get("details", [])}
            sat = set(p.saturated(read))
            nr, nc = FORMATS[p.fmt]
            wells = []
            for w, val in sorted(p.reads[read].items(), key=lambda t: _well_order(t[0])):
                info = p.layout.get(w)
                r_, c_ = split_well(w)
                flags = (["saturated"] if w in sat else []) + (["excluded"] if w in excluded else []) \
                    + ([f"outlier: {reasons[w]}"] if w in reasons else [])
                wells.append({"well": w, "row": r_, "col": c_, "value": _jnum(val),
                              "role": info.role if info else "empty", "name": info.name if info else None,
                              "dose": info.conc if info else None, "flags": flags})
            out_plates.append({"plate": name, "format": p.fmt, "rows": nr, "cols": nc, "row_labels": ROW_LABELS[:nr],
                               "readout": p.readout, "read": read, "analysis": op.get("op"),
                               "excluded_wells": excluded, "proposed_outliers": outl.get("wells", []),
                               "outlier_method": outl.get("method"), "wells": wells})
            if outl.get("wells"):
                proposed[name] = outl["wells"]
            cur = self.curves.get(name, {})
            if op.get("op") == "dose_response":
                vals = p.reads[read]
                for cname, c in cur.get("dose_response", {}).items():
                    r = self.dose.get(name, {}).get(cname, {})
                    what = c["what"]
                    pts = []
                    for d in sorted(set(c["x"].tolist())):
                        idx = [i for i in range(len(c["x"])) if c["x"][i] == d]
                        ys = c["y"][idx]
                        pts.append({"dose": d, "mean": _jnum(ys.mean()), "sd": _jnum(ys.std(ddof=1)) if len(ys) > 1 else None,
                                    "n": len(ys), "wells": {c["wells"][i]: _jnum(c["y"][i]) for i in idx},
                                    "raw": {c["wells"][i]: _jnum(vals[c["wells"][i]]) for i in idx}})
                    fitc = []
                    if c["fit"] is not None and len(c["x"]):
                        f = c["fit"]
                        g = np.linspace(np.log10(c["x"].min()), np.log10(c["x"].max()), n_curve)
                        fitc = [[_jnum(10 ** a), _jnum(b)] for a, b in zip(g, logistic4(g, f["a"], f["d"], f["logc"], f["h"]))]
                    ic = {"type": r.get("ic50_type", "relative")}
                    for kind in ("relative", "absolute"):
                        ic[kind] = _jnum(r.get(f"{what}_{kind}")) if r.get(f"{what}_{kind}") is not None \
                            else r.get(f"{what}_{kind}_text")
                        ic[f"{kind}_ci"] = [_jnum(x_) for x_ in r[f"{what}_{kind}_ci"]] if r.get(f"{what}_{kind}_ci") else None
                        ic[f"{kind}_status"] = r.get(f"status_{kind}")
                    curves.append({"plate": name, "kind": "dose_response", "name": cname, "measure": what,
                                   "units": c["units"], "direction": c["direction"], "response": f"{c['resp']} (%)",
                                   "points": pts, "curve": fitc, "ic50": ic, "ci": ic.get(f"{ic['type']}_ci"),
                                   "hill": _jnum(r.get("hill")), "top": _jnum(r.get("top")), "bottom": _jnum(r.get("bottom")),
                                   "r2": _jnum(r.get("r2")), "auc": _jnum(r.get("auc")), "status": r.get("status"),
                                   "fit": r.get("fit"), "constraints": {k: (r.get("constraints") or {}).get(k)
                                                                        for k in ("top", "bottom", "hill")},
                                   "shared": r.get("shared"), "proposed_outliers": r.get("outlier_wells") or []})
            elif op.get("op") == "protein_quant" and cur.get("standard_curve"):
                sc = cur["standard_curve"]
                pts = []
                for s in sc["srows"]:
                    idx = [i for i in range(len(sc["x"])) if sc["x"][i] == s["conc"]]
                    ys = sc["y"][idx]
                    pts.append({"dose": s["conc"], "mean": _jnum(ys.mean()), "sd": _jnum(ys.std(ddof=1)) if len(ys) > 1 else None,
                                "n": len(ys), "wells": {sc["wells"][i]: _jnum(sc["y"][i]) for i in idx},
                                "recovery_pct": _jnum(s["recovery_pct"]), "within_criteria": s["within_criteria"]})
                cv_ = sc["curve"]
                pos = sc["x"][sc["x"] > 0]
                g = (np.geomspace(pos.min(), sc["x"].max(), n_curve) if cv_.model in ("4pl", "5pl")
                     else np.linspace(0, sc["x"].max(), n_curve))
                prot = self.protein.get(name, {})
                curves.append({"plate": name, "kind": "standard_curve", "name": "standard_curve", "model": cv_.model,
                               "weighting": sc["weighting"], "units": sc["units"], "response": "signal (blank-subtracted)",
                               "points": pts, "curve": [[_jnum(a), _jnum(b)] for a, b in zip(g, cv_.f(g))],
                               "params": {k: _jnum(val) for k, val in cv_.named().items()}, "r2": _jnum(sc["r2"]),
                               "lloq": sc["lloq"], "uloq": sc["uloq"],
                               "status": "ok" if sc["r2"] >= PROTEIN_R2_WARN else "poor fit",
                               "samples": [{"sample": r_["sample"], "conc": _jnum(r_["conc"]), "status": r_["status"],
                                            "dilution": r_["dilution"]} for r_ in prot.get("rows", [])],
                               "proposed_outliers": [w for w in outl.get("wells", []) if w in sc["wells"]]})
        return {"kind": "plate", "title": "Check the plate analysis",
                "plates": out_plates, "curves": curves, "proposed_outliers": proposed,
                "options": {"ic50": list(IC50_TYPES), "standard_curve_models": [m for m in STD_MODELS if m != "auto"],
                            "constraints": ["top", "bottom", "hill"], "decisions": ["approve", "adjust", "reject"]},
                "help": ("Approve; or adjust: exclude wells (the list per plate replaces the current exclusions), fix a "
                         "compound's top / bottom (% response) or Hill slope (null = free), choose the relative or "
                         "absolute IC50, or a standard-curve model; or reject with a comment.")}

    def apply_review(self, response, plates=None):
        """Re-run the affected steps with the scientist's changes. Returns {plate: new result} (the step's own
        result dict) and the list of changes applied."""
        names = [clean_id_part(x) for x in (plates or [])] or [n for n in self.plates if self._last_op(n)]
        excl = {clean_id_part(k): list(v or []) for k, v in (response.get("exclude_wells") or {}).items()}
        cons = response.get("constraints") or {}
        ic = response.get("ic50")
        if ic is not None and ic not in IC50_TYPES:
            raise PlateError(f"ic50 is one of {IC50_TYPES}")
        models = {clean_id_part(k) if k != "standard_curve" else k: v for k, v in (response.get("model") or {}).items()}
        for m in models.values():
            if m not in STD_MODELS:
                raise PlateError(f"model is one of {STD_MODELS}")
        unknown = set(excl) - set(self.plates)
        if unknown:
            raise PlateError(f"no plates {sorted(unknown)}; plates: {list(self.plates)}")
        bad = set(cons) - {i.name for n in names for i in self.plates[n].layout.values() if i.role == "compound"}
        if bad:
            raise PlateError(f"no compounds {sorted(bad)} on the reviewed plates")
        results, applied = {}, []
        for name in names:
            op = self._last_op(name)
            if op is None:
                continue
            kw = {k: v for k, v in op.items() if k != "op" and not k.startswith("_")}
            changed = False
            if name in excl:
                new = sorted(set(excl[name]), key=_well_order)
                if new != sorted(kw.get("exclude_wells") or [], key=_well_order):
                    kw["exclude_wells"] = new or None
                    changed = True
                    applied.append({"kind": "plate_wells", "plate": name, "exclude_wells": new})
            if op["op"] == "dose_response":
                comps = {i.name for i in self.plates[name].layout.values() if i.role == "compound"}
                mine = {c: v for c, v in cons.items() if c in comps}
                if mine:
                    kw["constraints"] = merge_constraints(kw.get("constraints"), mine)
                    changed = True
                    applied += [{"kind": "plate_constraints", "plate": name, "compound": c, **v} for c, v in mine.items()]
                if ic and ic != kw.get("ic50_type", "relative"):
                    kw["ic50_type"] = ic
                    changed = True
                    applied.append({"kind": "plate_ic50", "plate": name, "ic50": ic})
            if op["op"] == "protein_quant":
                m = models.get(name, models.get("standard_curve"))
                if m and m != kw.get("model", "auto"):
                    kw["model"] = m
                    changed = True
                    applied.append({"kind": "plate_model", "plate": name, "model": m})
            if changed:
                results[name] = getattr(self, op["op"])(**kw)
        return results, applied

    # -- verify / recipe ----------------------------------------------------
    def verify(self, ws=None) -> list[Finding]:
        out = list(self.findings)
        analysed = set(self.dose) | set(self.protein) | set(self.reporter_res) | set(self.kinetic_res)
        idle = [n for n in self.plates if n not in analysed]
        if idle:
            out.append(Finding("plate.not_analyzed", "info",
                               f"plate(s) {idle} were loaded but not analyzed (no dose-response, protein, reporter or "
                               "kinetic analysis).", idle, {}))
        # the guarantee the report relies on: an out-of-range IC50 never exists as a number
        for pname, comps in self.dose.items():
            for c, r in comps.items():
                for what in ("ic50", "ec50"):
                    for sfx, st in (("", r.get("status")), ("_rel", r.get("status_relative")),
                                    ("_abs", r.get("status_absolute"))):
                        a = self.store.get(f"plate/{pname}/{clean_id_part(c)}/{what}{sfx}")
                        if a is not None and a.kind == "number" and st != "ok":
                            out.append(Finding("plate.extrapolated_ic50", "block",
                                               f"{pname}/{c}: a numeric {what}{sfx} is stored for a curve with status "
                                               f"{st}.", [c], {}))
        return out

    def recipe(self):
        return {"version": 1, "ops": self.ops}


def _fit_desc(fixed, direction, zero_def, user=None, shared=None):
    user, shared = dict(user or {}), list(shared or [])
    lab = {"a": "low-dose plateau", "d": "high-dose plateau", "h": "Hill slope"}
    val = ({"a": "100% (vehicle)", "d": f"0% ({zero_def})"} if direction == "inhibition"
           else {"a": "0% (vehicle)", "d": f"100% ({zero_def})"})
    pmap = {"top": "a", "bottom": "d", "hill": "h"} if direction == "inhibition" else {"top": "d", "bottom": "a", "hill": "h"}
    by_user = {pmap[k]: v for k, v in user.items()}
    parts = []
    for k in sorted(fixed):
        if k in by_user:
            parts.append(f"{lab[k]} fixed at {by_user[k]:g}" + ("%" if k != "h" else "") + " (set by the user)")
        elif k in val:
            parts.append(f"{lab[k]} fixed at {val[k]}")
    if shared:
        parts.append(" and ".join({"top": "top", "bottom": "bottom", "hill": "Hill slope"}[s] for s in shared)
                     + " shared across compounds")
    return "4PL, " + (" and ".join(parts) if parts else "all parameters free")


def _cv(v):
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    if len(v) < 2 or np.mean(v) == 0:
        return None
    return float(100 * np.std(v, ddof=1) / abs(np.mean(v)))


def _rounded(d):
    out = {}
    for k, val in d.items():
        if isinstance(val, float):
            out[k] = None if not math.isfinite(val) else float(f"{val:.4g}")
        else:
            out[k] = val
    return out


# ------------------------------------------------------------------ replay
def replay(recipe, data_dir, store: ArtifactStore) -> PlateSession:
    """Re-run a recorded plate-reader analysis on the same files, without the model. recipe: the
    session recipe, a recipe.json path or dict (its assays.platereader part is used)."""
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "assays" in recipe:
        recipe = recipe["assays"]["platereader"]
    root = Path(data_dir)
    s = PlateSession(store, resolve=lambda n: root / n)
    for op in recipe["ops"]:
        kw = {k: v for k, v in op.items() if k != "op" and not k.startswith("_")}
        getattr(s, op["op"])(**kw)
    return s


# ----------------------------------------------------------------- methods
def _g(x):
    return f"{x:g}" if isinstance(x, (int, float)) else str(x)


def methods_text(recipe) -> str:
    """A methods paragraph written from the recorded operations; every parameter is the one used."""
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "assays" in recipe:
        recipe = (recipe.get("assays") or {}).get("platereader") or {"ops": []}
    ops = recipe.get("ops", [])
    s = []
    loads = [o for o in ops if o["op"] == "load"]
    if loads:
        parts = []
        for o in loads:
            reads = list((o.get("reads") or {}).keys()) or ["one read"]
            top = o.get("reader_max")
            parts.append(f"{o['name']} ({o.get('readout', 'absorbance')}; "
                         + (", ".join(reads) if o.get("reads") else "one read")
                         + (f"; reader maximum {_g(top)}" if top is not None else "") + ")")
        s.append(f"Plate-reader data ({len(loads)} plate{'s' * (len(loads) > 1)}: " + "; ".join(parts) + ") were "
                 "analyzed in BioAnalyst. Wells reported as overflow or at the reader maximum (given, stated in the "
                 "export, or a plateau of identical top readings) were treated as saturated and left out of all "
                 "calculations.")
    for o in [o for o in ops if o["op"] == "load_dose_table"]:
        s.append(f"Dose-response readings in {Path(str(o['file'])).name}"
                 + (f" (sheet {o['sheet']})" if o.get("sheet") else "") + " were read as laid out (doses in rows, "
                 "replicate readings in columns, one block per series): the 0-dose (vehicle) rows of each block "
                 "define 100%, and each block was analyzed as its own plate. Readings marked as overflow, at "
                 + (f"the reader maximum ({_g(o['reader_max'])})" if o.get("reader_max") is not None else
                    "a maximum stated in the export, or on a plateau of identical top readings")
                 + " were treated as saturated.")
    if any(o["op"] in ("qc", "dose_response", "protein_quant", "reporter") for o in ops):
        s.append(f"Each plate was checked for assay quality: the Z'-factor from vehicle and positive-control wells "
                 f"(Z' = 1 - 3(SD_pos + SD_neg)/|mean_pos - mean_neg|; below {ZPRIME_WARN:g} flagged, below "
                 f"{ZPRIME_BLOCK:g} blocking), replicate CV above {CV_WARN:g}%, saturated wells, an edge effect "
                 f"(outer wells differing from inner wells of the same condition by more than "
                 f"{100 * EDGE_DIFF_WARN:g}% in the same direction in at least {100 * EDGE_SIGN_FRAC:g}% of "
                 f"conditions), and a signal-to-blank ratio below {WINDOW_MIN:g}.")
    meths = {o.get("outliers", "rout") for o in ops if o["op"] in ("dose_response", "protein_quant", "reporter", "kinetic")}
    if meths - {"none"}:
        qs = sorted({o.get("outlier_q", 1.0) for o in ops if o.get("outliers", "rout") == "rout"
                     and o["op"] in ("dose_response", "protein_quant", "reporter", "kinetic")})
        parts = []
        if "rout" in meths:
            parts.append(f"the ROUT method (Motulsky and Brown 2006; Q = {', '.join(_g(q) for q in qs)}%: residuals "
                         "from a robust (Cauchy-loss) 4PL fit, scaled by the robust SD of wells with a similar predicted response, for "
                         "dose-response "
                         "wells, and from the replicate median, relative to it and pooled per well role, for replicate "
                         "wells, tested at that false discovery rate)")
        if "grubbs" in meths:
            parts.append(f"an iterative two-sided Grubbs test (alpha {GRUBBS_ALPHA:g}) within replicate groups of three "
                         "or more wells")
        s.append("Outlier wells were screened with " + " and ".join(parts) + "; candidates were reported for review "
                 "and were not removed unless excluded explicitly (as stated below).")
    for o in (o for o in ops if o["op"] == "dose_response"):
        inh = o.get("direction", "inhibition") == "inhibition"
        what = "IC50" if inh else "EC50"
        resp = "viability" if inh else "effect"
        c = o.get("constrain", "auto")
        cons = {"auto": "with all four parameters free, except that a plateau the data did not reach (the fitted "
                        f"transition under {100 * PLATEAU_FRAC:g}% complete at the outermost dose, or the two outermost "
                        f"doses differing by more than {PLATEAU_STEP:g} percentage points) was fixed at the control "
                        "value",
                "none": "with all four parameters free",
                "both": "with the plateaus fixed at the control values"}[c]
        user = []
        for k, lab in (("top", "top plateau"), ("bottom", "bottom plateau"), ("hill", "Hill slope")):
            if o.get(k) is not None:
                user.append(f"the {lab} fixed at {_g(o[k])}" + ("%" if k != "hill" else "") + " for every compound")
        for cname, d in (o.get("constraints") or {}).items():
            fx = [f"{ {'top': 'top', 'bottom': 'bottom', 'hill': 'Hill slope'}[k]} {_g(v)}" + ("%" if k != "hill" else "")
                  for k, v in d.items() if v is not None]
            if fx:
                user.append(f"{cname}: {', '.join(fx)}")
        share = o.get("share") or []
        typ = o.get("ic50_type", "relative")
        s.append(f"Dose-response data on plate {o['plate']} ({o.get('read', 'signal')} read"
                 + (f"; compounds {', '.join(o['compounds'])}" if o.get("compounds") else "") + ") "
                 + ("had the mean of the blank wells subtracted and " if o.get("blank_subtract", True) else "")
                 + ("were normalized to the vehicle (100%) and positive-control (0%) wells. " if inh else
                    "were normalized to the vehicle (0%) and positive-control (100%) wells. ")
                 + f"A four-parameter logistic model on log10 concentration ({o.get('units', 'uM')}) was fitted per "
                 f"compound by least squares {cons}"
                 + (f"; constraints set by the user: {'; '.join(user)}" if user else "")
                 + (f"; the {' and '.join(share)} {'was' if len(share) == 1 else 'were'} shared across compounds "
                    "(one global fit)" if share else "") + ". "
                 + f"Two {what}s were computed: the relative {what} (the curve midpoint) and the absolute {what} (the "
                 f"concentration at which the fitted curve crosses 50% {resp}); the {typ} {what} is the one reported, "
                 "each with a 95% confidence interval from the fit's covariance (delta method for the absolute "
                 f"{what}) and the t distribution. An {what} outside the tested concentrations, including an absolute "
                 f"{what} of a curve that never reaches 50%, is reported as greater than the highest or less than the "
                 "lowest dose, not extrapolated. No point estimate is given when the fit explains less than "
                 f"{NO_CURVE_R2:g} of the variance (reported as not determined) or when the whole 10-90% transition "
                 "lies between two adjacent doses (reported as between those doses). The area under the fitted curve "
                 "(AUC) over the tested log10 concentration range is given as a fraction of a 100% response over that "
                 "range" + (f"; wells {', '.join(o['exclude_wells'])} were excluded" if o.get("exclude_wells") else "")
                 + ".")
    for o in (o for o in ops if o["op"] == "protein_quant"):
        m = o.get("model", "auto")
        chosen = o.get("_chosen_model")
        wt = o.get("weighting") or "none"
        names = {"linear": "linear", "quadratic": "quadratic", "4pl": "four-parameter logistic",
                 "5pl": "five-parameter logistic"}
        how = (f"a linear or quadratic standard curve, chosen by an extra-sum-of-squares F-test (quadratic when "
               f"p < {F_TEST_P:g} and monotonic over the whole standard range); the {chosen} model was used"
               if m == "auto" else f"a {names.get(chosen or m, chosen or m)} standard curve (set by the user)")
        loq = ("the widest run of consecutive standards whose back-calculated concentration was within "
               f"{RECOVERY[0]:g}-{RECOVERY[1]:g}% of nominal with a CV of {LOQ_CV:g}% or less across replicates"
               if o.get("loq", "recovery") == "recovery" else "the lowest non-zero and the highest standard")
        dil = set()
        if o.get("dilution"):
            dil.add(o["dilution"])
        dil |= set((o.get("dilutions") or {}).values())
        s.append(f"Concentrations on plate {o['plate']} ({o.get('read', 'signal')} read) were interpolated from {how}"
                 + (f", fitted with {wt} weighting" if wt != "none" else ", fitted without weighting") + ", "
                 + ("after subtracting the blank (blank wells, or the zero standard), " if o.get("blank_subtract", True) else "")
                 + f"with the lower and upper limits of quantification (LLOQ, ULOQ) set by {loq}; samples outside "
                 "that range were reported as below or above it rather than extrapolated; concentrations were "
                 "multiplied by each sample's dilution factor (from the plate map"
                 + (f"; {', '.join(_g(d) for d in sorted(dil))}-fold given" if dil else "") + f") and are in "
                 f"{o.get('units', 'ug/mL')}" + (f"; wells {', '.join(o['exclude_wells'])} were excluded"
                                                  if o.get("exclude_wells") else "") + ".")
    for o in (o for o in ops if o["op"] == "load_kinetic"):
        s.append(f"Kinetic plate {o['name']} ({o.get('readout', 'absorbance')}) was read as a time series per well "
                 f"(times in {o.get('time_units', 'min')}).")
    for o in (o for o in ops if o["op"] == "kinetic"):
        tu = next((x.get("time_units", "min") for x in ops if x["op"] == "load_kinetic"
                   and clean_id_part(x["name"]) == clean_id_part(o["plate"])), "min")
        log = o.get("scale") == "log"
        win = (f"the steepest window of {o.get('window') or KINETIC_WINDOW} consecutive time points"
               if not o.get("fit_range") else f"the fixed window {_g(o['fit_range'][0])}-{_g(o['fit_range'][1])} {tu}")
        s.append(f"On plate {o['plate']}, " + ("the mean of the blank wells at each time point was subtracted, and "
                                               if o.get("blank_subtract", True) else "")
                 + f"the {'maximum specific growth rate (slope of the natural log of the signal)' if log else 'maximum rate (Vmax)'} "
                 f"of each well was the least-squares slope over {win}"
                 + ("; the doubling time is ln 2 divided by that rate" if log else "")
                 + "; the lag time is where the tangent at that slope meets the starting level (mean of the first three "
                 "points; Zwietering et al. 1990)"
                 + (f"; the time to threshold is when the signal first reaches {_g(o['threshold'])} (linear "
                    "interpolation between reads; 'not reached' when it never does)" if o.get("threshold") is not None else "")
                 + "; values are the mean and SD over the wells of each condition"
                 + (f"; wells {', '.join(o['exclude_wells'])} were excluded" if o.get("exclude_wells") else "") + ".")
    for o in (o for o in ops if o["op"] == "reporter"):
        nm = o.get("normalizer")
        s.append(f"Reporter activity on plate {o['plate']} was the {o.get('read', 'signal')} signal"
                 + (f" divided by the {nm} signal in the same well" if nm else "")
                 + (" after subtracting each read's blank-well mean" if o.get("blank_subtract", True) else "")
                 + (f"; wells with {nm} below {100 * LOW_NORMALIZER_FRAC:g}% of the plate median were excluded"
                    if nm else "")
                 + f"; fold change is relative to the mean of the {o.get('control') or 'vehicle'} wells, with a "
                 "95% t-interval over replicate wells.")
    return " ".join(s)
