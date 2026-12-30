"""qPCR: read instrument exports or RDML, summarize technical replicates, check melt curves, NTCs and
reference genes, fit standard curves, and compute relative expression (Livak, Pfaffl, qbase+-style calibrated
normalized relative quantities with error propagation) or absolute quantities. Follows MIQE (Bustin et al.
2009) for what is checked and reported.

Input (qpcr_io): RDML 1.0-1.4; QuantStudio / ViiA 7 / StepOne exports (.xlsx sheets or .txt sections:
Results, Amplification Data, Melt Curve Raw Data); Bio-Rad CFX exports (Quantification Cq Results, Melt
Curve Peak Results, Quantification Amplification Results, Melt Curve Derivative/RFU Results); LightCycler 480
text; any CSV with a well and a Ct/Cq column. "Undetermined", "No Ct", "N/A", blank and NaN Ct mean not
detected. An optional plate map fills in sample, target, task and quantity.

Rules (constants below; the replicate SD, melt and reference-gene limits are tool arguments, so lab
settings can pin them):
- technical replicates (wells of one sample x target) are summarized as mean Ct and SD. A set whose SD is
  above rep_sd_max (default 0.3 Ct) is a finding that names the well furthest from the median as the
  proposed outlier (qpcr.replicate_outlier when it is a clear outlier: the others agree and it is > 1 Ct and
  > 4 SDs away; qpcr.high_replicate_sd otherwise). Nothing is removed automatically: wells are left out only
  when the scientist excludes them (qpcr_load exclude_wells, or the review). Technical replicates are never
  statistical replicates.
- melt curves (from raw or derivative melt data, or the instrument's peak table): peaks with a height of at
  least 10% of the highest; a secondary peak above secondary_ratio (default 20%) of the main one is a
  primer-dimer (Tm more than 3 degC below the main peak) or nonspecific product; a main Tm more than
  tm_tolerance (default 1.5 degC) from the target's median is a Tm shift; an NTC with a peak is a product in
  the NTC (contamination when its Tm is the target's, primer-dimer otherwise).
- standard curves: Ct = slope * log10(quantity) + intercept; efficiency E = 10^(-1/slope) - 1; outside
  90-110% or R^2 < 0.98 is a warning. LOD (lowest standard with >= 95% of replicates detected), LOQ (lowest
  standard at or above the LOD whose back-calculated quantities have CV <= 35%) and the dynamic range.
- NTC wells that amplify with Ct < 35, or within 5 Ct of the samples: a block finding for that target.
- a sample whose mean Ct is above 35 is near the detection limit: its fold change carries a caveat.
- reference genes: several are combined by the geometric mean of their relative quantities. Their stability
  is measured with geNorm M (and pairwise variation V for the number of genes) and NormFinder; a reference
  whose mean Ct differs between groups by more than 1 Ct, or whose geNorm M is above 1.0, is a warning.
- relative expression: Livak (2^-ddCt) when every measured efficiency is in 90-110% or none was measured;
  Pfaffl with measured efficiencies otherwise; qbase (Hellemans et al. 2007) on request. All three go through
  the efficiency-scaled dCt
      dCt = log2(E_t) * Ct_t - mean_r(log2(E_r) * Ct_r)
  (E = amplification factor, 2 for 100%), so fold change = 2^-(dCt - mean dCt of the calibrator samples) =
  the calibrated normalized relative quantity (CNRQ). Its standard error is propagated from the standard
  errors of the replicate mean Cts (and of the efficiencies when a standard curve measured them), in log2
  units. Group statistics run on dCt with the stats module; the difference and its 95% CI are
  back-transformed to a fold change.
- several plates: wells are kept apart per plate; inter-run calibrators (irc_samples) shift every plate's
  Cts for a target by the difference between that plate's IRC mean Ct and the mean over plates.
"""

import json
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd

from .. import stats as stats_mod
from ..artifacts import ArtifactStore, clean_id_part
from ..findings import Finding
from . import qpcr_io
from . import qpcr_methods as qm
from .qpcr_io import COLUMNS, WELL_RE, parse_ct  # noqa: F401  (re-exported)

REP_SD_WARN = 0.3            # Ct, technical replicate SD (default of rep_sd_max)
OUTLIER_MIN_DIFF = 1.0       # Ct, a well this far from the mean of the others (and ...)
OUTLIER_SD_FACTOR = 4.0      # ... this many SDs of the others) is a clear outlier
CT_LIMIT = 35.0              # Ct above this: near the detection limit
NTC_MARGIN = 5.0             # Ct, NTC within this of the samples counts as contamination
EFF_OK = (90.0, 110.0)       # % amplification efficiency
R2_MIN = 0.98
REF_SHIFT_WARN = 1.0         # Ct, reference gene group-mean difference
MIN_STD_POINTS = 3           # distinct quantities for a standard curve
MELT_SECONDARY = 0.2         # secondary melt peak / main peak height
MELT_TM_TOL = 1.5            # degC from the target's median Tm
MELT_MIN_REL = 0.1           # peaks below this fraction of the highest are noise
PRIMER_DIMER_DELTA = 3.0     # degC below the main peak: a secondary peak this much lower is a primer-dimer
LOQ_CV = 35.0                # % CV of back-calculated quantities at the LOQ
MELT_CODES = {"qpcr.melt_extra_peak", "qpcr.melt_tm_shift", "qpcr.ntc_melt_product", "qpcr.ntc_primer_dimer",
              "qpcr.melt_no_peak"}
METHODS = ("auto", "livak", "pfaffl", "qbase")

NTC_RE = re.compile(r"^(ntc|no[\s_\-]?template([\s_\-]?control)?|h2o|water|nuclease[\s_\-]?free)\b", re.I)
NRT_RE = re.compile(r"^(nrt|no[\s_\-]?rt|minus[\s_\-]?rt|-rt|rt[\s_\-]?minus)\b", re.I)
UNDETERMINED = qpcr_io.UNDETERMINED
ROWS384 = "ABCDEFGHIJKLMNOP"


class QpcrError(ValueError):
    pass


# ------------------------------------------------------------------ reading
def _norm_header(h):
    return qpcr_io.norm_header(h)


def _match_columns(header, body=None):
    return qpcr_io.match_columns(header, body)


def _norm_well(w):
    return qpcr_io.norm_well(w)


def _task(raw, sample):
    return qpcr_io.task_of(raw, sample)


def _rows_of(path):
    from ..tabular import TableError, rows
    try:
        return rows(path)
    except TableError as e:
        raise QpcrError(str(e)) from e


def read_plates(path):
    try:
        return qpcr_io.read_file(path)
    except qpcr_io.FormatError as e:
        raise QpcrError(str(e)) from e


def read_export(path):
    """The results table of a qPCR export (any supported format) as a DataFrame with columns
    well, sample, target, task, ct, detected, quantity (missing fields empty)."""
    plates = [p for p in read_plates(path) if p.wells is not None]
    if not plates:
        raise QpcrError(f"{Path(path).name}: no results table with a well column and a Ct/Cq column "
                        f"(recognized names: well {COLUMNS['well']}, Ct {COLUMNS['ct']})")
    if len(plates) == 1:
        return plates[0].wells.copy()
    parts = []
    for p in plates:
        w = p.wells.copy()
        w["well"] = clean_id_part(p.name) + ":" + w["well"]
        parts.append(w)
    return pd.concat(parts, ignore_index=True)


# a plate-map column naming the plate (run, file) of each well, so one map covers several plates
PLATE_MAP_PLATE_COLS = ("plate", "plate name", "plate id", "plate_id", "plate no", "plate number", "run", "run name",
                        "file", "file name", "plate file")


def _pnorm(x):
    return clean_id_part(str(x)).lower()


def _match_map_plates(values, aliases):
    """{map plate value: loaded plate label} for a plate map's plate column. aliases: {label: names it goes by
    (file name and stem, sheet/run name)}. Exact names first, then names equal without punctuation
    ('Plate 4' = plate4.xlsx), then a bare number matching the only plate whose name holds that number."""
    out = {}
    squash = lambda x: re.sub(r"[^a-z0-9]", "", _pnorm(x))  # noqa: E731
    for v in sorted({str(x).strip() for x in values if str(x).strip()}):
        hit = [lab for lab, al in aliases.items() if _pnorm(v) in {_pnorm(a) for a in al}]
        if len(hit) != 1:
            hit = [lab for lab, al in aliases.items() if squash(v) in {squash(a) for a in al}]
        if len(hit) != 1 and re.fullmatch(r"(plate|run|p)?[\s_#-]*\d+", v, re.I):
            n = int(re.findall(r"\d+", v)[0])
            hit = [lab for lab, al in aliases.items() if any(n in map(int, re.findall(r"\d+", str(a))) for a in al)]
        if len(hit) == 1:
            out[v] = hit[0]
    return out


def read_plate_map(path):
    """A plate map: a long table (well + any of sample/target/task/quantity columns) or a grid
    (rows A-H or A-P, numbered columns) of sample names. Returns a DataFrame keyed by well."""
    rows = _rows_of(path)
    for i, r in enumerate(rows[:50]):
        c = _match_columns(r)
        if "well" in c and len(c) >= 2:
            names = [qpcr_io.norm_header(h) for h in r]
            pc = next((names.index(o) for o in PLATE_MAP_PLATE_COLS if o in names), None)
            if pc is not None and pc not in c.values():
                c["plate"] = pc
            recs = []
            for rr in rows[i + 1:]:
                get = lambda f: rr[c[f]].strip() if f in c and c[f] < len(rr) else ""  # noqa: E731
                w = _norm_well(get("well"))
                if w is None:
                    continue
                d = {"well": w}
                for f in ("plate", "sample", "target", "task", "quantity"):
                    if f in c:
                        d[f] = get(f)
                recs.append(d)
            return pd.DataFrame(recs)
    # grid of sample names
    first = [str(r[0]).strip().upper() if r else "" for r in rows]
    for i in range(len(first)):
        if first[i] == "A" and i + 1 < len(first) and first[i + 1] == "B":
            header = rows[i - 1] if i > 0 else []
            colnum = {j: int(h) for j, h in enumerate(header) if str(h).strip().isdigit()}
            recs = []
            k = i
            while k < len(rows) and first[k] and first[k] in ROWS384:
                for j in range(1, len(rows[k])):
                    v = str(rows[k][j]).strip()
                    if v:
                        recs.append({"well": f"{first[k]}{colnum.get(j, j)}", "sample": v})
                k += 1
            return pd.DataFrame(recs)
    raise QpcrError(f"{Path(path).name}: no well column or plate grid found in the plate map")


# ------------------------------------------------------------------ helpers
def _num(x):
    return None if x is None or not np.isfinite(x) else float(x)


def _r(x, nd=3):
    try:
        return None if x is None or not np.isfinite(x) else round(float(x), nd)
    except TypeError:
        return None


def efficiency_pct(v):
    """An efficiency given as percent (95), fraction (0.95) or amplification factor (1.95), as percent."""
    v = float(v)
    if v > 2.5:
        return v
    if v > 1.2:
        return (v - 1) * 100
    return v * 100


def fit_standard_curve(quantities, cts):
    """Least squares Ct = slope * log10(q) + intercept. Returns dict or None."""
    q = np.asarray(quantities, float)
    c = np.asarray(cts, float)
    ok = np.isfinite(q) & np.isfinite(c) & (q > 0)
    q, c = q[ok], c[ok]
    if len(np.unique(q)) < MIN_STD_POINTS:
        return None
    x = np.log10(q)
    slope, intercept = np.polyfit(x, c, 1)
    pred = slope * x + intercept
    ss_res = float(np.sum((c - pred) ** 2))
    ss_tot = float(np.sum((c - c.mean()) ** 2)) or 1e-12
    amp = 10 ** (-1.0 / slope) if slope < 0 else float("nan")
    n = len(c)
    sxx = float(np.sum((x - x.mean()) ** 2)) or 1e-12
    slope_se = math.sqrt(ss_res / (n - 2) / sxx) if n > 2 else float("nan")
    # delta method: dA/dslope = A ln(10) / slope^2
    amp_se = amp * math.log(10) / slope ** 2 * slope_se if np.isfinite(amp) and np.isfinite(slope_se) else float("nan")
    return {"slope": float(slope), "intercept": float(intercept), "r2": 1 - ss_res / ss_tot,
            "amplification_factor": float(amp), "efficiency_pct": float(100 * (amp - 1)),
            "slope_se": float(slope_se), "efficiency_se_pct": float(100 * amp_se),
            "n_wells": int(n), "n_points": int(len(np.unique(q))),
            "range": [float(q.min()), float(q.max())]}


def _plate_label(name):
    return clean_id_part(Path(str(name)).stem) or "plate"


def _common_prefix(a, b):
    n = 0
    for x, y in zip(a.lower(), b.lower()):
        if x != y:
            break
        n += 1
    return n


def _sample_curve(x, y, n=120):
    """At most n points of a curve, evenly spaced, rounded (for review payloads and stored tables)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) > n:
        idx = np.linspace(0, len(x) - 1, n).round().astype(int)
        x, y = x[idx], y[idx]
    return [round(float(v), 2) for v in x], [float(f"{v:.4g}") for v in y]


# ------------------------------------------------------------------ session
class QpcrSession:
    def __init__(self, store: ArtifactStore):
        self.store = store
        self.wells: pd.DataFrame | None = None
        self.files: list[str] = []
        self.formats: dict[str, str] = {}
        self.plates: list[str] = []
        self.reps: pd.DataFrame | None = None       # one row per sample x target (unknowns)
        self.curves: dict[str, dict] = {}           # target -> standard curve
        self.expr: pd.DataFrame | None = None       # relative expression, one row per sample x target
        self.groups_res: list[dict] = []
        self.expr_params: dict = {}
        self.findings: list[Finding] = []
        self.ops: list[dict] = []
        self.dropped: list[dict] = []               # wells the scientist excluded: {well, sample, target, ct, reason}
        self.proposed: list[dict] = []              # proposed replicate outliers (never removed automatically)
        self.excluded_wells: dict[str, str] = {}
        self.rep_sd_max = REP_SD_WARN
        self.amp: dict = {}                         # (well, target) -> (cycles, fluorescence)
        self.melt_raw: dict = {}                    # (well, target) -> {"temp", "fluor", "deriv"}
        self.instrument_peaks: list[dict] = []
        self.file_efficiencies: dict[str, float] = {}
        self.file_refs: list[str] = []
        self.sample_info: dict = {}
        self.target_tm: dict = {}                   # target -> expected Tm stored in the file (RDML)
        self.units = ""
        self.melt: dict = {}                        # (well, target) -> melt result
        self.melt_params: dict = {}
        self.refstab: dict | None = None
        self.absq: dict = {}
        self.irc: dict = {}
        self.melt_table: pd.DataFrame | None = None
        self.abs_table: pd.DataFrame | None = None

    def _record(self, op, **kw):
        self.ops.append({"op": op, **kw})

    def recipe(self):
        return {"version": 1, "ops": self.ops}

    def sample_names(self):
        if self.wells is None:
            return []
        w = self.wells
        return sorted(set(w.loc[w.task == "unknown", "sample"]) - {""})

    def targets(self):
        return sorted(set(self.wells["target"]) - {""}) if self.wells is not None else []

    def _add(self, f):
        self.findings.append(f)
        return f

    # -------------------------------------------------------------- load
    def load(self, files, resolve=Path, plate_map=None, ntc_samples=None, standards=None, exclude_wells=None,
             rep_sd_max=None, irc_samples=None, melt_data=None, overrides=None):
        """files: export names; resolve(name) -> path. plate_map: name of a plate map file.
        ntc_samples: sample names that are no-template controls. standards: {sample: quantity}
        for dilution-series samples the export does not mark. exclude_wells: wells the scientist leaves out
        ([well] or {well: reason}). rep_sd_max: replicate SD limit (Ct). irc_samples: inter-run calibrator
        samples (same sample on every plate). melt_data: recorded for the methods text (ignored).
        overrides: the scientist's well table edits, {well: {sample, target, task, quantity, ct, omit}} (any of
        them; ct None = not detected; omit true or a reason = left out), applied after the plate map."""
        self._record("load", files=list(files), plate_map=plate_map, ntc_samples=ntc_samples,
                     standards=standards, exclude_wells=exclude_wells, rep_sd_max=rep_sd_max,
                     irc_samples=irc_samples, **({"overrides": overrides} if overrides else {}))
        self.rep_sd_max = float(rep_sd_max) if rep_sd_max is not None else REP_SD_WARN
        self.files = [Path(f).name for f in files]
        results, aux = [], []
        for f in files:
            for p in read_plates(resolve(f)):
                (results if p.wells is not None else aux).append((Path(f).name, p))
                self.formats[Path(f).name] = p.fmt
        if not results:
            raise QpcrError(f"none of {self.files} holds a results table (well and Ct/Cq columns); curves-only "
                            "files (melt or amplification data) need the results export too")
        # curves-only files go with the results file whose name they share most
        for fname, p in aux:
            best = max(results, key=lambda r: _common_prefix(r[0], fname))
            for k in ("amp", "melt"):
                getattr(best[1], k).update(getattr(p, k))
            best[1].peaks.extend(p.peaks)
        multi_file = len({f for f, _ in results}) > 1
        multi = len(results) > 1
        parts = []
        aliases = {}
        for fname, p in results:
            label = (_plate_label(fname) if multi_file else "") + \
                    ((":" if multi_file else "") + clean_id_part(p.name) if len([r for r in results if r[0] == fname]) > 1 else "")
            label = label or _plate_label(fname)
            aliases[label] = {label, fname, Path(fname).stem, p.name}
            w = p.wells.copy()
            w["file"] = fname
            w["plate"] = label
            pre = (label + ":") if multi else ""
            if pre:
                w["well"] = pre + w["well"]
            for (well, tar), v in p.amp.items():
                self.amp[(pre + well, tar)] = v
            for (well, tar), v in p.melt.items():
                self.melt_raw[(pre + well, tar)] = v
            for pk in p.peaks:
                self.instrument_peaks.append({**pk, "well": pre + pk["well"]})
            for t, e in p.efficiencies.items():
                self.file_efficiencies.setdefault(t, e)
            self.file_refs += [t for t in p.reference_targets if t not in self.file_refs]
            for s, info in p.sample_info.items():
                self.sample_info.setdefault(s, info)
            for t, tm in p.target_tm.items():
                self.target_tm.setdefault(t, tm)
            self.units = self.units or p.units
            self.plates.append(label)
            parts.append(w)
        w = pd.concat(parts, ignore_index=True)
        for c in ("fluor", "file_excluded"):
            if c not in w:
                w[c] = ""
        w["fluor"] = w["fluor"].fillna("").astype(str)
        w["file_excluded"] = w["file_excluded"].fillna("").astype(str)
        if plate_map:
            pm = read_plate_map(resolve(plate_map))
            key = w["well"].str.split(":").str[-1]
            if "plate" in pm.columns and (pm["plate"].astype(str).str.strip() != "").any():
                # one map for several plates: rows keyed by (plate, well), so A1 of plate 4 and plate 7 differ
                pmap = _match_map_plates(pm["plate"], aliases)
                pm["plate"] = pm["plate"].astype(str).str.strip()
                lost = sorted({v for v in pm["plate"] if v and v not in pmap})
                if len(results) == 1 and not pmap:
                    pmap = {v: next(iter(aliases)) for v in pm["plate"].unique()} if pm["plate"].nunique() == 1 else {}
                    lost = [] if pmap else lost
                if not pmap:
                    raise QpcrError(f"the plate map's plate column names {lost[:8]}, none of which matches a loaded "
                                    f"plate {self.plates or list(aliases)} (file names {self.files})")
                if lost:
                    self._add(Finding("qpcr.plate_map_plates_unmatched", "info",
                                      f"Plate-map rows for plate(s) {lost[:8]} match no loaded plate "
                                      f"({list(aliases)}) and were not used.", [], {"unmatched": lost}))
                pm = pm.assign(plate=pm["plate"].map(pmap)).dropna(subset=["plate"])
                pm = pm.drop_duplicates(["plate", "well"]).set_index(["plate", "well"])
                idx = pd.MultiIndex.from_arrays([w["plate"], key])
                lookup = lambda f: pd.Series(pm[f].reindex(idx).values, index=w.index)  # noqa: E731
            else:
                dup = pm[pm.duplicated("well", keep=False)]
                if len(dup) and len(dup.drop_duplicates()) > dup["well"].nunique():
                    self._add(Finding("qpcr.plate_map_duplicate_wells", "warn",
                                      f"The plate map lists {dup['well'].nunique()} well(s) more than once with "
                                      f"different contents (e.g. {sorted(set(dup['well']))[:6]}); only the first "
                                      "row of each was used. For several plates, add a plate column (plate name, "
                                      "file name or number) so each plate's wells are mapped separately.", [],
                                      {"wells": sorted(set(dup["well"]))[:40]}))
                pm = pm.drop_duplicates("well").set_index("well")
                lookup = lambda f: key.map(pm[f])  # noqa: E731
            for f in ("sample", "target", "task", "quantity"):
                if f in pm.columns:
                    new = lookup(f)
                    has = new.notna() & (new.astype(str).str.strip() != "")
                    if f == "quantity":
                        w.loc[has, f] = pd.to_numeric(new[has], errors="coerce")
                    elif f == "task":
                        w.loc[has, f] = [_task(t, s) for t, s in zip(new[has], w.loc[has, "sample"])]
                    else:
                        w.loc[has, f] = new[has].astype(str).str.strip()
            # tasks implied by the sample names the map supplied
            w["task"] = [t if t != "unknown" else _task("", s) for t, s in zip(w["task"], w["sample"])]
        if ntc_samples:
            w.loc[w["sample"].isin([str(s) for s in ntc_samples]), "task"] = "ntc"
        if standards:
            q = {str(k): float(v) for k, v in standards.items()}
            m = w["sample"].isin(q)
            w.loc[m, "task"] = "standard"
            w.loc[m, "quantity"] = w.loc[m, "sample"].map(q)
        omitted = {}
        if overrides:
            w, omitted = self._apply_overrides(w, overrides)
        w["sample"] = w["sample"].fillna("").astype(str)
        w["target"] = w["target"].fillna("").astype(str)
        if (w["target"] == "").all():
            w["target"] = "target"
            self.amp = {(k[0], "target"): v for k, v in self.amp.items()}
            self.melt_raw = {(k[0], "target"): v for k, v in self.melt_raw.items()}
        unnamed = w[(w.task == "unknown") & (w["sample"] == "")]
        if len(unnamed):
            self._add(Finding("qpcr.unnamed_wells", "info",
                              f"{len(unnamed)} well(s) have no sample name and were left out (give a plate "
                              "map if they hold samples).", [], {"wells": unnamed["well"].tolist()[:40]}))
            w = w[~((w.task == "unknown") & (w["sample"] == ""))]
        w = w.reset_index(drop=True)
        self._resolve_curve_targets(w)
        # exclusions: the scientist's, and reactions the file itself marks excluded
        excl = exclude_wells or {}
        if isinstance(excl, (list, tuple)):
            excl = {str(x): "excluded by the scientist" for x in excl}
        excl = {str(k): str(v or "excluded by the scientist") for k, v in excl.items()}
        excl = {**omitted, **excl}
        known = set(w["well"])
        bad = [x for x in excl if x not in known]
        if bad:
            raise QpcrError(f"wells {bad} to exclude are not on the plate; wells look like {sorted(known)[:6]}")
        w["excluded"] = [excl.get(x, "") for x in w["well"]]
        fe = (w["file_excluded"] != "") & (w["excluded"] == "")
        w.loc[fe, "excluded"] = "excluded in the file: " + w.loc[fe, "file_excluded"]
        self.excluded_wells = {r.well: r.excluded for r in w.itertuples() if r.excluded}
        self.dropped = [{"well": r.well, "sample": r.sample, "target": r.target, "ct": _r(r.ct, 3),
                         "reason": r.excluded} for r in w.itertuples() if r.excluded]
        if self.dropped:
            self._add(Finding("qpcr.wells_excluded", "info",
                              f"{len(self.dropped)} well(s) were left out as the scientist (or the file) asked: "
                              + "; ".join(f"{d['well']} ({d['sample']}/{d['target']}, Ct {d['ct']}): {d['reason']}"
                                          for d in self.dropped[:12]) + ".",
                              sorted({d["sample"] for d in self.dropped if d["sample"]}), {"wells": self.dropped}))
        w["ct_raw"] = w["ct"]
        self.wells = w
        if irc_samples:
            self._inter_run_calibration([str(s) for s in irc_samples])
        elif len(self.plates) > 1:
            shared = [t for t, g in w[w.task == "unknown"].groupby("target") if g["plate"].nunique() > 1]
            if shared:
                self._add(Finding("qpcr.multi_plate_no_irc", "info",
                                  f"Targets {shared} were measured on more than one plate ({self.plates}) without "
                                  "inter-run calibrators; run-to-run differences go into the comparison. Give "
                                  "irc_samples when the same sample was run on every plate.", shared,
                                  {"plates": self.plates, "targets": shared}))
        self.store.table("qpcr/wells", self.wells, "qPCR wells as read (Ct NaN = not detected; excluded wells "
                         "kept with the reason)", {"tool": "qpcr_load", "files": self.files})
        self._replicates()
        self._ntc_check()
        if self.melt_raw or self.instrument_peaks:
            self._melt_analysis(MELT_SECONDARY, MELT_TM_TOL)
            self.ops[-1]["melt_data"] = True
        return self.describe()

    def _apply_overrides(self, w, overrides):
        """The scientist's well table: each edited field replaces the file's (and the plate map's) value, and a
        finding lists every edit with the value it replaced. Returns (wells, {well: reason} to leave out)."""
        known = set(w["well"].astype(str))
        bad = [str(k) for k in overrides if str(k) not in known]
        if bad:
            raise QpcrError(f"wells {bad} in the edited table are not on the plate; wells look like {sorted(known)[:6]}")
        w = w.copy()
        omitted, edits = {}, []
        for well, ch in overrides.items():
            ch = ch or {}
            m = w["well"].astype(str) == str(well)
            i = w.index[m][0]
            before = {f: w.at[i, f] for f in ("sample", "target", "task", "quantity", "ct")}
            for f in ("sample", "target"):
                if ch.get(f) is not None and str(ch[f]).strip() != str(before[f] if before[f] == before[f] else ""):
                    w.loc[m, f] = str(ch[f]).strip()
                    edits.append(f"{well} {f} {before[f]} -> {str(ch[f]).strip()}")
            if ch.get("task"):
                t = _task(ch["task"], str(ch.get("sample") or w.at[i, "sample"]))
                if t != before["task"]:
                    w.loc[m, "task"] = t
                    edits.append(f"{well} task {before['task']} -> {t}")
            if "quantity" in ch:
                q = pd.to_numeric(pd.Series([ch["quantity"]]), errors="coerce").iloc[0]
                w.loc[m, "quantity"] = q
                edits.append(f"{well} quantity {before['quantity']} -> {q}")
            if "ct" in ch:
                v = ch["ct"]
                ct = np.nan if v is None or str(v).strip().lower() in ("", "undetermined", "nan", "n/a") else float(v)
                old_ct = before["ct"]
                if not (np.isnan(ct) and old_ct != old_ct) and ct != old_ct:
                    w.loc[m, "ct"] = ct
                    w.loc[m, "detected"] = not np.isnan(ct)
                    edits.append(f"{well} Ct {_r(old_ct, 3) if old_ct == old_ct else 'not detected'} -> "
                                 f"{_r(ct, 3) if ct == ct else 'not detected'}")
            if ch.get("omit"):
                omitted[str(well)] = ch["omit"] if isinstance(ch["omit"], str) else "left out in the well table"
        if edits:
            self._add(Finding("qpcr.wells_edited", "info",
                              f"The scientist edited the well table ({len(edits)} change(s)): " + "; ".join(edits[:20])
                              + ("; …" if len(edits) > 20 else "") + ".", [], {"edits": edits}))
        return w, omitted

    def _resolve_curve_targets(self, w):
        """Curves read without a target (CFX wide tables, melt sheets) get the well's target."""
        by_well = w.groupby("well")["target"].apply(list).to_dict()
        fluor = {(r.well, r.fluor.lower()): r.target for r in w.itertuples() if r.fluor}
        for store in (self.amp, self.melt_raw):
            for (well, tar) in list(store):
                if tar:
                    continue
                v = store.pop((well, tar))
                ts = by_well.get(well) or []
                if len(ts) == 1:
                    store[(well, ts[0])] = v
                elif ts:
                    for t in ts:
                        store.setdefault((well, t), v)
        for pk in self.instrument_peaks:
            if not pk.get("target"):
                ts = by_well.get(pk["well"]) or []
                pk["target"] = ts[0] if len(ts) == 1 else ""
        del fluor          # (multiplexed wide curves are matched on the first target; see INTEGRATION-qpcr.md)

    def _inter_run_calibration(self, irc):
        w = self.wells
        is_irc = w["sample"].isin(irc) & (w.task == "unknown")
        if not is_irc.any():
            raise QpcrError(f"inter-run calibrators {irc} are not samples on the plates")
        w.loc[is_irc, "task"] = "irc"
        missing, deltas = [], {}
        for t in sorted(set(w.target)):
            means = {}
            for p in self.plates:
                g = w[is_irc & (w.target == t) & (w.plate == p) & w.detected & (w.excluded == "")]
                if len(g):
                    means[p] = float(g.ct.mean())
                elif ((w.target == t) & (w.plate == p)).any():
                    missing.append(f"{p}/{t}")
            if len(means) < 2:
                continue
            grand = float(np.mean(list(means.values())))
            for p, m in means.items():
                d = m - grand
                deltas[f"{p}/{t}"] = d
                sel = (w.target == t) & (w.plate == p)
                w.loc[sel, "ct"] = w.loc[sel, "ct_raw"] - d
                self.store.number(f"qpcr/irc/{clean_id_part(p)}/{clean_id_part(t)}/delta", d, "Ct",
                                  f"inter-run calibration shift of plate {p} for {t} (IRC mean - mean over plates)",
                                  {"tool": "qpcr_load", "irc": irc})
        self.irc = {"samples": irc, "deltas": deltas, "missing": missing}
        if deltas:
            self._add(Finding("qpcr.irc_applied", "info",
                              f"Inter-run calibration with {irc}: plate shifts "
                              + ", ".join(f"{k} {v:+.2f} Ct" for k, v in deltas.items()) + ".", [],
                              {"deltas": deltas}))
        if missing:
            self._add(Finding("qpcr.irc_missing", "warn",
                              f"No inter-run calibrator wells for {missing}; those plates' Cts for that target "
                              "could not be calibrated and are compared as measured.", [], {"missing": missing}))

    def describe(self):
        w = self.wells
        reps = self.reps
        stds = w[w.task == "standard"]
        out = {
            "files": self.files, "formats": self.formats, "plates": self.plates, "wells": int(len(w)),
            "samples": self.sample_names(), "targets": self.targets(),
            "wells_by_task": {k: int(v) for k, v in w["task"].value_counts().items()},
            "not_detected_wells": int((~w.detected).sum()),
            "standards": {t: sorted({float(q) for q in g["quantity"] if np.isfinite(q)})
                          for t, g in stds.groupby("target")},
            "excluded_wells": self.excluded_wells,
            "proposed_outliers": [{k: p[k] for k in ("sample", "target", "well", "ct", "sd", "sd_without")}
                                  for p in self.proposed],
            "replicates_preview": [{k: (_r(v) if isinstance(v, float) else v) for k, v in r.items()
                                    if k in ("sample", "target", "ct_mean", "ct_sd", "n_wells", "n_detected",
                                             "status")}
                                   for r in reps.head(60).to_dict("records")],
            "ids": {"ct_mean": "qpcr/<target>/<sample>/ct_mean", "ct_sd": "qpcr/<target>/<sample>/ct_sd",
                    "replicate table": "qpcr/replicates"},
        }
        if self.amp:
            out["amplification_curves"] = len(self.amp)
        if self.melt_raw or self.instrument_peaks:
            out["melt"] = {"curves": len(self.melt_raw), "instrument_peaks": len(self.instrument_peaks),
                           "ids": "qpcr/melt_peaks (table), qpcr/<target>/melt/tm_median"}
        if self.file_refs:
            out["reference_genes_in_file"] = self.file_refs
        if self.file_efficiencies:
            out["efficiencies_in_file_pct"] = {t: round(e, 1) for t, e in self.file_efficiencies.items()}
        if self.sample_info:
            out["sample_annotations"] = dict(list(self.sample_info.items())[:40])
        if self.units:
            out["quantity_unit_in_file"] = self.units
        return out

    # -------------------------------------------------------- replicates
    def _replicates(self):
        w = self.wells
        rows = []
        unk = w[(w.task == "unknown") & (w.excluded == "")]
        high_sd, partial, near, nd = [], [], [], []
        self.proposed = []
        lim = self.rep_sd_max
        for (s, t), g in unk.groupby(["sample", "target"], sort=True):
            cts = g.loc[g.detected, "ct"].to_numpy(float)
            wells = g.loc[g.detected, "well"].tolist()
            sd = float(np.std(cts, ddof=1)) if len(cts) > 1 else float("nan")
            prop = None
            if len(cts) >= 3 and sd > lim:
                med = np.median(cts)
                i = int(np.argmax(np.abs(cts - med)))
                others = np.delete(cts, i)
                sd_o = float(np.std(others, ddof=1)) if len(others) > 1 else 0.0
                dev = abs(cts[i] - others.mean())
                clear = bool(dev > max(OUTLIER_MIN_DIFF, OUTLIER_SD_FACTOR * sd_o) and sd_o <= lim)
                prop = {"sample": s, "target": t, "well": wells[i], "ct": float(cts[i]), "sd": sd,
                        "sd_without": sd_o, "others_mean": float(others.mean()), "median": float(med),
                        "clear": clear}
                self.proposed.append(prop)
            n_wells, n_det = int(len(g)), int(g.detected.sum())
            mean = float(np.mean(cts)) if len(cts) else float("nan")
            status = "ok"
            if n_det == 0:
                status = "not detected"
                nd.append(f"{s}/{t}")
            elif mean > CT_LIMIT:
                status = "near detection limit"
                near.append(f"{s}/{t}")
            if n_det and n_det < n_wells:
                partial.append(f"{s}/{t}")
            if np.isfinite(sd) and sd > lim and not (prop and prop["clear"]):
                high_sd.append((s, t, sd, prop))
            rows.append({"sample": s, "target": t, "ct_mean": mean, "ct_sd": sd,
                         "ct_se": sd / math.sqrt(len(cts)) if len(cts) > 1 else float("nan"),
                         "n_wells": n_wells, "n_detected": n_det, "n_used": int(len(cts)),
                         "wells_used": ";".join(wells), "proposed_outlier": prop["well"] if prop else "",
                         "status": status})
            P = f"qpcr/{clean_id_part(t)}/{clean_id_part(s)}"
            prov = {"tool": "qpcr_load", "wells": wells}
            self.store.number(P + "/ct_mean", mean, "Ct", f"mean Ct of {s} for {t}", prov)
            self.store.number(P + "/ct_sd", sd, "Ct", f"technical replicate SD of {s} for {t}", prov)
            self.store.number(P + "/n_wells", len(cts), "wells", f"wells used for {s} / {t}", prov)
        self.reps = pd.DataFrame(rows)
        if not len(self.reps):
            raise QpcrError("no sample wells (task unknown) in the export; check the task column or plate map. If a "
                            "file holds only a dilution series (task STANDARD), load it together with the results file "
                            "in one qpcr_load call (files=[results, standards, ...]); its wells are then named "
                            "<file>:<well>")
        self.store.table("qpcr/replicates", self.reps, "technical replicate summary per sample x target",
                         {"tool": "qpcr_load"})
        how = ("Not removed: exclude it with qpcr_load exclude_wells (or in the review) if the scientist agrees.")
        for p in self.proposed:
            if not p["clear"]:
                continue
            self._add(Finding("qpcr.replicate_outlier", "warn",
                              f"{p['sample']} / {p['target']}: replicate SD {p['sd']:.2f} Ct (> {lim:g}); well "
                              f"{p['well']} (Ct {p['ct']:.2f}) is the replicate furthest from the median and a clear "
                              f"outlier (the others average {p['others_mean']:.2f}, SD {p['sd_without']:.2f} without "
                              f"it). Proposed for exclusion. {how}", [p["sample"]],
                              {k: p[k] for k in ("target", "well", "ct", "sd", "sd_without", "others_mean")}))
        for s, t, sd, p in high_sd:
            extra = (f" The replicate furthest from the median is well {p['well']} (Ct {p['ct']:.2f}; SD without it "
                     f"{p['sd_without']:.2f}), proposed for exclusion only if a pipetting error is known. {how}"
                     if p else "")
            self._add(Finding("qpcr.high_replicate_sd", "warn",
                              f"{s} / {t}: technical replicate SD {sd:.2f} Ct (> {lim:g} Ct) with no single "
                              "clear outlier; pipetting or template problems make this mean Ct imprecise." + extra,
                              [s], {"target": t, "ct_sd": sd, "proposed_well": p["well"] if p else None}))
        if partial:
            self._add(Finding("qpcr.inconsistent_detection", "warn",
                              f"Some but not all replicate wells amplified for {partial}; the mean uses only the "
                              "wells that amplified, which overestimates expression near the detection limit.",
                              sorted({p.split('/')[0] for p in partial}), {"sample_targets": partial}))
        if near:
            self._add(Finding("qpcr.near_detection_limit", "warn",
                              f"Mean Ct above {CT_LIMIT:g} for {near}: near the detection limit, where Ct is "
                              "imprecise; fold changes involving them are reported with a caveat.",
                              sorted({p.split('/')[0] for p in near}), {"sample_targets": near}))
        if nd:
            self._add(Finding("qpcr.not_detected", "warn",
                              f"No replicate well amplified for {nd}; no fold change can be computed for them "
                              "(report as not detected).", sorted({p.split('/')[0] for p in nd}),
                              {"sample_targets": nd}))

    # -------------------------------------------------------------- NTC
    def _ntc_check(self):
        w = self.wells[self.wells.excluded == ""]
        for task, code in (("ntc", "qpcr.ntc_contamination"), ("nrt", "qpcr.nrt_amplification")):
            ctl = w[w.task == task]
            for t, g in ctl.groupby("target"):
                amp = g[g.detected]
                if amp.empty:
                    continue
                smp = self.reps[(self.reps.target == t) & self.reps.ct_mean.notna()]
                latest = float(smp.ct_mean.max()) if len(smp) else float("nan")
                ntc_min = float(amp.ct.min())
                close = np.isfinite(latest) and ntc_min - latest < NTC_MARGIN
                ev = {"target": t, "wells": amp["well"].tolist(), "cts": amp["ct"].round(2).tolist(),
                      "latest_sample_ct": _r(latest, 2)}
                if task == "ntc" and (ntc_min < CT_LIMIT or close):
                    self._add(Finding(code, "block",
                                      f"{t}: no-template control well(s) {ev['wells']} amplified (Ct "
                                      f"{ntc_min:.1f}; the latest sample is at Ct {latest:.1f}). The {t} "
                                      "reagents or plate are contaminated, so every Ct for this target includes "
                                      "contaminating template. Repeat the run; do not report its fold changes as "
                                      "results.", [t], ev))
                elif task == "ntc":
                    self._add(Finding("qpcr.ntc_late_amplification", "info",
                                      f"{t}: NTC well(s) amplified late (Ct {ntc_min:.1f}, more than "
                                      f"{NTC_MARGIN:g} Ct after the samples), typical of primer dimers; check the "
                                      "melt curve.", [t], ev))
                elif close:
                    self._add(Finding(code, "warn",
                                      f"{t}: no-RT control amplified within {NTC_MARGIN:g} Ct of the samples (Ct "
                                      f"{ntc_min:.1f}); genomic DNA contributes to this target's signal.", [t], ev))

    # -------------------------------------------------------------- melt
    def melt_curves(self, secondary_ratio=MELT_SECONDARY, tm_tolerance=MELT_TM_TOL):
        """Melt-curve analysis with these limits (it runs with the defaults at load when melt data exist)."""
        if not (self.melt_raw or self.instrument_peaks):
            raise QpcrError("no melt data: the export has no melt curve or melt peak data (QuantStudio 'Melt Curve "
                            "Raw Data', CFX 'Melt Curve Derivative Results' or 'Melt Curve Peak Results', RDML mdp)")
        self._record("melt_curves", secondary_ratio=secondary_ratio, tm_tolerance=tm_tolerance)  # after the check:
        # a refused call is not replayed (reproduce.py stopped at it, and the audit could not replay the run)
        return self._melt_analysis(float(secondary_ratio), float(tm_tolerance))

    def _melt_analysis(self, secondary_ratio, tm_tolerance):
        self.findings = [f for f in self.findings if f.code not in MELT_CODES]
        self.melt_params = {"secondary_ratio": secondary_ratio, "tm_tolerance": tm_tolerance,
                            "min_rel": MELT_MIN_REL, "primer_dimer_delta": PRIMER_DIMER_DELTA}
        w = self.wells.set_index(["well", "target"])
        res = {}
        for key, cur in self.melt_raw.items():
            if key not in w.index:
                continue
            grid, d = qm.melt_derivative(cur["temp"], cur.get("fluor"), cur.get("deriv"))
            peaks = qm.melt_peaks(grid, d, MELT_MIN_REL) if grid is not None else []
            res[key] = {"grid": grid, "deriv": d, "peaks": peaks, "source": "curve"}
        by_key = {}
        for pk in self.instrument_peaks:
            by_key.setdefault((pk["well"], pk["target"]), []).append(pk)
        for key, pks in by_key.items():
            if key in res or key not in w.index:
                if key in res:
                    res[key]["instrument_tm"] = [p["tm"] for p in pks]
                continue
            hs = [p["height"] for p in pks]
            if all(np.isfinite(h) for h in hs):
                pk = sorted(({"tm": p["tm"], "height": p["height"]} for p in pks), key=lambda p: -p["height"])
            else:
                pk = [{"tm": p["tm"], "height": float("nan")} for p in sorted(pks, key=lambda p: p.get("rank", 0))]
            res[key] = {"grid": None, "deriv": None, "peaks": pk, "source": "instrument", "instrument_tm":
                        [p["tm"] for p in pks]}
        self.melt = res
        rows = []
        for (well, t), r in res.items():
            rec = w.loc[(well, t)]
            rec = rec.iloc[0] if isinstance(rec, pd.DataFrame) else rec
            pk = r["peaks"]
            main = pk[0] if pk else None
            rows.append({"well": well, "target": t, "sample": rec["sample"], "task": rec["task"],
                         "ct": rec["ct"], "excluded": rec["excluded"], "n_peaks": len(pk),
                         "tm": main["tm"] if main else float("nan"),
                         "height": main["height"] if main else float("nan"),
                         "tm2": pk[1]["tm"] if len(pk) > 1 else float("nan"),
                         "ratio2": (pk[1]["height"] / main["height"] if len(pk) > 1 and main["height"] else float("nan")),
                         "peaks": json.dumps([{"tm": round(p["tm"], 2), "height": _r(p["height"], 4)} for p in pk]),
                         "source": r["source"], "flag": ""})
        df = pd.DataFrame(rows)
        if df.empty:
            return {"wells": 0}
        sample_like = df.task.isin(["unknown", "standard", "pos", "irc"]) & (df.excluded == "")
        extra, shift, ntc_prod, ntc_pd, nopeak = {}, {}, {}, {}, {}
        tm_med = {}
        for t, g in df[sample_like & df.tm.notna()].groupby("target"):
            # the reference Tm: the product's Tm stored in the file (RDML meltingTemperature), else the median
            tm_med[t] = float(self.target_tm.get(t, g.tm.median()))
            hmed = float(g.height.median()) if g.height.notna().any() else float("nan")
            self.store.number(f"qpcr/{clean_id_part(t)}/melt/tm_median", float(g.tm.median()), "degC",
                              f"median melting temperature of the {t} product (sample wells)",
                              {"tool": "qpcr_load", "wells": g.well.tolist()})
            tm_med[t + "\0h"] = hmed
        for i, r in df.iterrows():
            t = r.target
            med = tm_med.get(t)
            flags = []
            if r.task in ("ntc", "nrt"):
                if r.n_peaks and med is not None:
                    hmed = tm_med.get(t + "\0h", float("nan"))
                    big = (not np.isfinite(r.height) or not np.isfinite(hmed) or r.height >= secondary_ratio * hmed)
                    if big:
                        if abs(r.tm - med) <= tm_tolerance:
                            ntc_prod.setdefault(t, []).append(r)
                            flags.append("product in NTC")
                        else:
                            ntc_pd.setdefault(t, []).append(r)
                            flags.append("primer-dimer in NTC")
                df.at[i, "flag"] = "; ".join(flags)
                continue
            if r.excluded:
                continue
            if r.n_peaks == 0:
                if np.isfinite(r.ct):
                    nopeak.setdefault(t, []).append(r)
                    flags.append("no peak")
            else:
                pk = json.loads(r.peaks)
                for p2 in pk[1:]:
                    rat = (p2["height"] / r.height) if (p2["height"] is not None and np.isfinite(r.height)
                                                        and r.height) else float("nan")
                    if not np.isfinite(rat) or rat > secondary_ratio:
                        kind = "primer-dimer" if p2["tm"] < r.tm - PRIMER_DIMER_DELTA else "nonspecific product"
                        extra.setdefault(t, []).append({"well": r.well, "sample": r["sample"], "tm": round(r.tm, 2),
                                                        "tm2": p2["tm"], "ratio": _r(rat, 3), "kind": kind})
                        flags.append(f"extra peak at {p2['tm']:.1f} ({kind})")
                        break
                if med is not None and abs(r.tm - med) > tm_tolerance:
                    shift.setdefault(t, []).append({"well": r.well, "sample": r["sample"], "tm": round(r.tm, 2),
                                                    "median": round(med, 2)})
                    flags.append(f"Tm shift {r.tm - med:+.1f}")
            df.at[i, "flag"] = "; ".join(flags)
        self.melt_table = df
        self.store.table("qpcr/melt_peaks", df, "melt peaks per well (Tm, height, flags)",
                         {"tool": "qpcr_load", **self.melt_params})
        # sampled curves for figures and the review
        cur_rows = []
        for (well, t), r in res.items():
            if r["grid"] is None:
                continue
            xs, ys = _sample_curve(r["grid"], r["deriv"], 150)
            cur_rows += [{"well": well, "target": t, "temperature": x, "dfdt": y} for x, y in zip(xs, ys)]
        if cur_rows:
            self.store.table("qpcr/melt_curves", pd.DataFrame(cur_rows), "melt curves (-dF/dT), sampled",
                             {"tool": "qpcr_load"})
        # per sample x target mean Tm
        for (s, t), g in df[sample_like & df.tm.notna() & (df.task == "unknown")].groupby(["sample", "target"]):
            self.store.number(f"qpcr/{clean_id_part(t)}/{clean_id_part(s)}/tm", float(g.tm.mean()), "degC",
                              f"melting temperature of {s} for {t} (main peak, mean of wells)", {"tool": "qpcr_load"})
        lim = f"{secondary_ratio * 100:g}%"
        for t, items in extra.items():
            kinds = sorted({x["kind"] for x in items})
            self._add(Finding("qpcr.melt_extra_peak", "warn",
                              f"{t}: {len(items)} well(s) have a second melt peak above {lim} of the main one "
                              f"({', '.join(kinds)}): {', '.join(x['well'] for x in items[:12])}. The Ct of these "
                              "wells includes signal from a second product; check primer specificity (SYBR assays) "
                              "and consider excluding them.", sorted({x["sample"] for x in items}),
                              {"target": t, "wells": items}))
        for t, items in shift.items():
            self._add(Finding("qpcr.melt_tm_shift", "warn",
                              f"{t}: main melt peak more than {tm_tolerance:g} degC from the target's "
                              f"{'expected (file)' if t in self.target_tm else 'median'} Tm "
                              f"({tm_med[t]:.1f}) in {', '.join(x['well'] for x in items[:12])}: a different product "
                              "was amplified in these wells.", sorted({x["sample"] for x in items}),
                              {"target": t, "median_tm": tm_med[t], "wells": items}))
        for t, items in ntc_prod.items():
            self._add(Finding("qpcr.ntc_melt_product", "warn",
                              f"{t}: no-template control well(s) {[r.well for r in items]} show a melt peak at the "
                              f"target's Tm ({', '.join(f'{r.tm:.1f}' for r in items)} vs {tm_med[t]:.1f}): the specific "
                              "product is in the NTC, so the reagents are contaminated.", [t],
                              {"target": t, "wells": [r.well for r in items], "tms": [round(r.tm, 2) for r in items]}))
        for t, items in ntc_pd.items():
            self._add(Finding("qpcr.ntc_primer_dimer", "info",
                              f"{t}: NTC well(s) {[r.well for r in items]} show a melt peak away from the target's Tm "
                              f"({', '.join(f'{r.tm:.1f}' for r in items)} vs {tm_med[t]:.1f}): primer-dimer, not "
                              "contamination.", [t],
                              {"target": t, "wells": [r.well for r in items], "tms": [round(r.tm, 2) for r in items]}))
        for t, items in nopeak.items():
            self._add(Finding("qpcr.melt_no_peak", "info",
                              f"{t}: amplified well(s) {[r.well for r in items][:12]} have no melt peak.",
                              sorted({r["sample"] for r in items}), {"target": t, "wells": [r.well for r in items]}))
        return {"wells": int(len(df)), "tm_median": {t: round(v, 2) for t, v in tm_med.items() if "\0" not in t},
                "flagged": df[df.flag != ""][["well", "sample", "target", "tm", "flag"]].head(40)
                .assign(tm=lambda x: x.tm.round(2)).to_dict("records"),
                "params": self.melt_params,
                "ids": {"table": "qpcr/melt_peaks", "tm": "qpcr/<target>/melt/tm_median, qpcr/<target>/<sample>/tm"}}

    # ---------------------------------------------------- standard curve
    def standard_curve(self, targets=None):
        """Fit a standard curve per target from the standard wells (task standard with a quantity)."""
        self._record("standard_curve", targets=targets)
        return self._standard_curve(targets)

    def _standard_curve(self, targets=None):
        w = self.wells
        if w is None:
            raise QpcrError("nothing is loaded: call qpcr_load first (with every file of the run, the dilution series "
                            "included)")
        std = w[(w.task == "standard") & w.quantity.notna() & (w.excluded == "")]
        if std.empty:
            raise QpcrError("no standard wells with quantities; mark the dilution series with qpcr_load "
                            "standards={sample: quantity} or a plate map with a quantity column")
        want = targets or sorted(set(std.target))
        out = {}
        for t in want:
            g = std[std.target == t]
            res = fit_standard_curve(g.quantity, g.ct)
            if res is None:
                out[t] = {"fitted": False, "reason": f"fewer than {MIN_STD_POINTS} dilution points amplified"}
                self._add(Finding("qpcr.standard_curve_too_few_points", "warn",
                                  f"{t}: fewer than {MIN_STD_POINTS} dilution points amplified; no efficiency "
                                  "could be measured.", [t], {"target": t}))
                continue
            nd = g[~g.detected]
            res["not_detected_points"] = sorted({float(q) for q in nd.quantity})
            self.curves[t] = res
            P = f"qpcr/{clean_id_part(t)}"
            prov = {"tool": "qpcr_standard_curve", "wells": g["well"].tolist()}
            self.store.number(P + "/slope", res["slope"], "Ct/log10", f"standard curve slope ({t})", prov)
            self.store.number(P + "/intercept", res["intercept"], "Ct", f"standard curve intercept ({t})", prov)
            self.store.number(P + "/r2", res["r2"], "", f"standard curve R^2 ({t})", prov)
            self.store.number(P + "/efficiency", res["efficiency_pct"], "%", f"amplification efficiency ({t})", prov)
            self.store.number(P + "/efficiency_se", res["efficiency_se_pct"], "%",
                              f"standard error of the amplification efficiency ({t})", prov)
            self.store.number(P + "/amplification_factor", res["amplification_factor"], "",
                              f"amplification factor per cycle, 1 + E ({t})", prov)
            if t in self.file_efficiencies:
                self.store.number(P + "/efficiency_in_file", self.file_efficiencies[t], "%",
                                  f"amplification efficiency stored in the input file ({t})", {"tool": "qpcr_load"})
            e, r2 = res["efficiency_pct"], res["r2"]
            if not (EFF_OK[0] <= e <= EFF_OK[1]):
                self._add(Finding("qpcr.efficiency_out_of_range", "warn",
                                  f"{t}: amplification efficiency {e:.0f}% (slope {res['slope']:.2f}) is outside "
                                  f"{EFF_OK[0]:g}-{EFF_OK[1]:g}%; 2^-ddCt would be biased, so relative expression "
                                  "uses the Pfaffl method with the measured efficiency.", [t],
                                  {"target": t, "efficiency_pct": e, "slope": res["slope"]}))
            if r2 < R2_MIN:
                self._add(Finding("qpcr.standard_curve_poor_fit", "warn",
                                  f"{t}: standard curve R^2 = {r2:.3f} (< {R2_MIN}); the dilution series is not "
                                  "linear, so the efficiency is uncertain.", [t], {"target": t, "r2": r2}))
            out[t] = {"fitted": True, **{k: (_r(v, 4) if isinstance(v, float) else v) for k, v in res.items()},
                      "ids": {k: f"{P}/{k}" for k in ("slope", "intercept", "r2", "efficiency",
                                                       "amplification_factor")}}
        if self.curves:
            df = pd.DataFrame([{"target": t, **{k: v for k, v in c.items() if not isinstance(v, list)}}
                               for t, c in self.curves.items()])
            self.store.table("qpcr/standard_curves", df, "standard curves per target", {"tool": "qpcr_standard_curve"})
            self._figure(std)
        return {"curves": out}

    def _figure(self, std):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(5, 3.5))
        for t, c in self.curves.items():
            g = std[(std.target == t) & std.detected]
            ax.scatter(np.log10(g.quantity), g.ct, s=10, label=f"{t} (E {c['efficiency_pct']:.0f}%)")
            x = np.linspace(np.log10(c["range"][0]), np.log10(c["range"][1]), 10)
            ax.plot(x, c["slope"] * x + c["intercept"], lw=1)
        ax.set_xlabel("log10 quantity")
        ax.set_ylabel("Ct")
        ax.legend(fontsize=7)
        self.store.figure("qpcr/fig/standard_curves", fig, "qPCR standard curves")
        plt.close(fig)

    # ------------------------------------------------ absolute quantification
    def absolute_quantification(self, targets=None, unit=None, loq_cv_pct=LOQ_CV):
        """Quantity of each unknown sample from its target's standard curve, with LOD, LOQ and the dynamic range
        from the dilution series."""
        self._record("absolute_quantification", targets=targets, unit=unit, loq_cv_pct=loq_cv_pct)
        w = self.wells
        std = w[(w.task == "standard") & w.quantity.notna() & (w.excluded == "")]
        if std.empty:
            raise QpcrError("absolute quantification needs a dilution series with known quantities (task STANDARD "
                            "with a quantity, or qpcr_load standards={sample: quantity})")
        want = targets or sorted(set(std.target))
        missing = [t for t in want if t not in self.curves]
        if missing:
            self._standard_curve(missing)
        unit = unit or {"cop": "copies", "fold": "fold", "dil": "dilution", "ng": "ng", "nMol": "nmol",
                        "other": "units"}.get(self.units, self.units or "units")
        rows, out = [], {}
        for t in want:
            c = self.curves.get(t)
            if c is None:
                out[t] = {"quantified": False, "reason": "no standard curve could be fitted"}
                continue
            g = std[std.target == t]
            pts = [{"quantity": float(q), "n": int(len(gg)), "n_detected": int(gg.detected.sum()),
                    "cts": gg.ct.tolist()} for q, gg in g.groupby("quantity")]
            lim = qm.dilution_limits(pts, c, float(loq_cv_pct))
            T = clean_id_part(t)
            prov = {"tool": "qpcr_absolute_quantification", "unit": unit}
            for k in ("lod", "loq", "highest", "dynamic_range_log10"):
                if lim[k] is not None:
                    self.store.number(f"qpcr/{T}/{k}", lim[k], "log10" if k == "dynamic_range_log10" else unit,
                                      {"lod": f"limit of detection ({t}, lowest standard with >= 95% detected)",
                                       "loq": f"limit of quantification ({t}, CV <= {loq_cv_pct:g}%)",
                                       "highest": f"highest standard ({t})",
                                       "dynamic_range_log10": f"dynamic range LOQ to highest standard ({t})"}[k], prov)
            if lim["lod"] is None or lim["loq"] is None:
                self._add(Finding("qpcr.loq_not_determined", "warn",
                                  f"{t}: no standard meets the {'detection' if lim['lod'] is None else 'precision'} "
                                  f"criterion (>= 95% replicates detected; CV <= {loq_cv_pct:g}%), so the "
                                  f"{'LOD and LOQ are' if lim['lod'] is None else 'LOQ is'} not determined; "
                                  "quantities are reported without a quantifiable range.", [t], {"target": t}))
            reps = self.reps[self.reps.target == t]
            for r in reps.itertuples():
                if not np.isfinite(r.ct_mean):
                    q, status = float("nan"), "not detected"
                else:
                    q = 10 ** ((r.ct_mean - c["intercept"]) / c["slope"])
                    if lim["lod"] is not None and q < lim["lod"]:
                        status = "below LOD"
                    elif lim["loq"] is not None and q < lim["loq"]:
                        status = "below LOQ"
                    elif q > c["range"][1] * 1.0001:
                        status = "above the standard range (extrapolated)"
                    elif q < c["range"][0] * 0.9999:
                        status = "below the standard range (extrapolated)"
                    else:
                        status = "ok"
                se = r.ct_se if np.isfinite(r.ct_se) else float("nan")
                q_se = q * math.log(10) / abs(c["slope"]) * se if np.isfinite(se) and np.isfinite(q) else float("nan")
                P = f"qpcr/{T}/{clean_id_part(r.sample)}"
                self.store.number(P + "/quantity", q, unit, f"quantity of {t} in {r.sample} (standard curve)",
                                  {**prov, "status": status})
                self.store.number(P + "/quantity_se", q_se, unit, f"standard error of the {t} quantity in {r.sample}",
                                  prov)
                self.store.text(P + "/quantity_status", status, f"status of the {t} quantity of {r.sample}")
                rows.append({"sample": r.sample, "target": t, "ct_mean": r.ct_mean, "quantity": q, "quantity_se": q_se,
                             "unit": unit, "status": status})
            out[t] = {"quantified": True, "lod": lim["lod"], "loq": lim["loq"], "highest": lim["highest"],
                      "dynamic_range_log10": _r(lim["dynamic_range_log10"], 2), "unit": unit,
                      "points": [{k: (_r(v, 4) if isinstance(v, float) else v) for k, v in p.items()}
                                 for p in lim["points"]]}
            self.absq[t] = {**out[t], "points": lim["points"]}
        df = pd.DataFrame(rows)
        self.abs_table = df
        if len(df):
            self.store.table("qpcr/absolute_quantities", df, f"absolute quantities ({unit})",
                             {"tool": "qpcr_absolute_quantification"})
            below = df[df.status.str.startswith(("below", "above"))]
            if len(below):
                self._add(Finding("qpcr.quantity_outside_range", "warn",
                                  f"{len(below)} sample/target quantities are outside the quantifiable range "
                                  f"({', '.join(sorted(set(below.status)))}); report them as such, not as numbers.",
                                  sorted(set(below["sample"])), {"rows": below[["sample", "target", "status"]]
                                                                  .to_dict("records")[:40]}))
        return {"unit": unit, "targets": out,
                "samples": [{k: (_r(v, 4) if isinstance(v, float) else v) for k, v in r.items()}
                            for r in rows[:80]],
                "ids": {"per sample": "qpcr/<target>/<sample>/{quantity,quantity_se,quantity_status}",
                        "limits": "qpcr/<target>/{lod,loq,highest,dynamic_range_log10}",
                        "table": "qpcr/absolute_quantities"}}

    # ------------------------------------------------ reference gene stability
    def reference_stability(self, genes=None, groups=None, v_cutoff=qm.GENORM_V_CUTOFF, current=None):
        """geNorm M / pairwise V and NormFinder on candidate reference genes (default: the genes the file marks as
        references, else every target)."""
        self._record("reference_stability", genes=genes, groups=groups, v_cutoff=v_cutoff, current=current)
        return self._stability(genes, groups, float(v_cutoff), current)

    def _efficiency_map(self, genes, efficiencies=None):
        """{gene: percent} and {gene: source}: the file's value, overridden by a standard curve, overridden by a
        value given now."""
        eff, src, se = {}, {}, {}
        for t, e in self.file_efficiencies.items():
            eff[t], src[t] = e, "file"
        for t, c in self.curves.items():
            eff[t], src[t] = c["efficiency_pct"], "standard curve"
            se[t] = c.get("efficiency_se_pct", float("nan"))
        for t, v in (efficiencies or {}).items():
            eff[str(t)], src[str(t)] = efficiency_pct(v), "given"
            se.pop(str(t), None)
        return ({g: eff[g] for g in genes if g in eff}, {g: src[g] for g in genes if g in src},
                {g: se[g] for g in genes if g in se})

    def _stability(self, genes, groups, v_cutoff, current=None, quiet=False):
        known = self.targets()
        genes = [str(g) for g in (genes or (self.file_refs if len(self.file_refs) >= 2 else known))]
        bad = [g for g in genes if g not in known]
        if bad:
            raise QpcrError(f"genes {bad} are not targets on the plate; targets: {known}")
        if len(genes) < 2:
            raise QpcrError("reference-gene stability needs at least two candidate genes")
        eff, _, _ = self._efficiency_map(genes)
        R = self.reps.pivot_table(index="sample", columns="target", values="ct_mean")
        R = R.reindex(columns=genes)
        dropped = R.index[R.isna().any(axis=1)].tolist()
        R = R.dropna()
        if len(R) < 3:
            raise QpcrError(f"fewer than three samples have a Ct for every candidate gene {genes}")
        L = np.column_stack([-math.log2(1 + eff.get(g, 100.0) / 100) * R[g].to_numpy(float) for g in genes])
        gn = qm.genorm(L, genes, v_cutoff)
        grp = None
        if groups:
            groups = {str(k): str(v) for k, v in groups.items()}
            lab = [groups.get(s) for s in R.index]
            if all(x is not None for x in lab) and len(set(lab)) >= 2 and \
                    min(lab.count(x) for x in set(lab)) >= 2:
                grp = lab
        nf = qm.normfinder(L, genes, grp) if len(genes) >= 3 else None
        rank_nf = sorted(genes, key=lambda g: nf["stability"][g]) if nf else []
        rows = []
        for g in genes:
            rows.append({"gene": g, "genorm_M": gn["M"][g], "genorm_rank": gn["ranking"].index(g) + 1,
                         "normfinder": nf["stability"][g] if nf else float("nan"),
                         "normfinder_rank": rank_nf.index(g) + 1 if nf else None,
                         "efficiency_pct": eff.get(g, 100.0), "current": bool(current and g in current)})
        df = pd.DataFrame(rows).sort_values("genorm_rank")
        prov = {"tool": "qpcr_reference_stability", "genes": genes, "samples": R.index.tolist(),
                "normfinder_groups": sorted(set(grp)) if grp else None}
        self.store.table("qpcr/reference_stability", df, "reference gene stability (geNorm M, NormFinder)", prov)
        vt = pd.DataFrame([{"pair": f"V{n}/{n + 1}", "n": n, "V": v} for n, v in gn["V"].items()])
        if len(vt):
            self.store.table("qpcr/genorm_v", vt, "geNorm pairwise variation V_n/n+1", prov)
        st = pd.DataFrame([{"step": i + 1, "n_genes": len(s["genes"]), "mean_M": s["mean_M"]}
                           for i, s in enumerate(gn["steps"])])
        self.store.table("qpcr/genorm_steps", st, "geNorm average M during stepwise exclusion", prov)
        for g in genes:
            G = clean_id_part(g)
            self.store.number(f"qpcr/refs/{G}/genorm_M", gn["M"][g], "", f"geNorm M of {g} (all candidates)", prov)
            if nf:
                self.store.number(f"qpcr/refs/{G}/normfinder", nf["stability"][g], "", f"NormFinder stability of {g}",
                                  prov)
        for n, v in gn["V"].items():
            self.store.number(f"qpcr/refs/genorm_V/{n}_{n + 1}", v, "", f"geNorm pairwise variation V{n}/{n + 1}", prov)
        if gn["recommended_n"] is not None:
            self.store.number("qpcr/refs/genorm_recommended_n", gn["recommended_n"], "genes",
                              f"reference genes needed (smallest n with V_n/n+1 < {v_cutoff:g})", prov)
        self.store.text("qpcr/refs/genorm_ranking", ", ".join(gn["ranking"]), "geNorm ranking, most stable first")
        if nf:
            self.store.text("qpcr/refs/normfinder_ranking", ", ".join(rank_nf), "NormFinder ranking, most stable first")
            self.store.text("qpcr/refs/normfinder_best_pair", " + ".join(nf["best_pair"]), "NormFinder best pair")
            self.store.number("qpcr/refs/normfinder_best_pair_stability", nf["best_pair_stability"], "",
                              "NormFinder stability of the best pair", prov)
        self.refstab = {"genes": genes, "genorm": gn, "normfinder": nf, "table": df, "current": current or [],
                        "samples_dropped": dropped, "groups": sorted(set(grp)) if grp else None}
        if not quiet:
            if dropped:
                self._add(Finding("qpcr.stability_samples_dropped", "info",
                                  f"Samples {dropped[:12]} lack a Ct for some candidate gene and were left out of the "
                                  "stability analysis.", dropped[:40], {"samples": dropped}))
        cur = [g for g in (current or []) if g in genes]
        unstable = [g for g in cur if gn["M"][g] > qm.GENORM_M_HETEROGENEOUS]
        if unstable:
            self._add(Finding("qpcr.reference_genorm_unstable", "warn",
                              f"Reference gene(s) {unstable}: geNorm M "
                              + ", ".join(f"{gn['M'][g]:.2f}" for g in unstable)
                              + f" (> {qm.GENORM_M_HETEROGENEOUS:g}; acceptable values are below 0.5 in homogeneous "
                              "and below 1.0 in heterogeneous samples). Normalization to them adds variation; "
                              f"geNorm ranks {gn['ranking'][:3]} most stable.", unstable,
                              {"M": {g: gn["M"][g] for g in unstable}, "ranking": gn["ranking"]}))
        if cur and gn["recommended_n"] is not None and len(cur) < gn["recommended_n"]:
            self._add(Finding("qpcr.reference_count", "info",
                              f"geNorm pairwise variation suggests {gn['recommended_n']} reference genes (V"
                              f"{gn['recommended_n']}/{gn['recommended_n'] + 1} < {v_cutoff:g}); {len(cur)} were used.",
                              cur, {"recommended_n": gn["recommended_n"], "used": cur, "V": gn["V"]}))
        return {"genes": genes, "samples_used": int(len(R)),
                "genorm": {"M": {g: round(v, 4) for g, v in gn["M"].items()}, "ranking": gn["ranking"],
                           "V": {f"V{n}/{n + 1}": round(v, 4) for n, v in gn["V"].items()},
                           "recommended_n": gn["recommended_n"], "v_cutoff": v_cutoff,
                           "mean_M_per_step": [round(s["mean_M"], 4) for s in gn["steps"]]},
                "normfinder": ({"stability": {g: round(v, 4) for g, v in nf["stability"].items()},
                                "ranking": rank_nf, "best_gene": nf["best_gene"], "best_pair": nf["best_pair"],
                                "best_pair_stability": _r(nf["best_pair_stability"], 4),
                                "groups": sorted(set(grp)) if grp else None}
                               if nf else "needs at least three candidate genes"),
                "current": current or [],
                "ids": {"per gene": "qpcr/refs/<gene>/{genorm_M,normfinder}", "V": "qpcr/refs/genorm_V/<n>_<n+1>",
                        "table": "qpcr/reference_stability"}}

    # ------------------------------------------------ relative expression
    def relative_expression(self, reference_genes, groups=None, control_group=None, control_samples=None,
                            targets=None, method="auto", efficiencies=None, excluded=None, design=None):
        """reference_genes: target names; groups: {sample: group} (from the recorded conditions);
        control_group: the reference group; control_samples: or the calibrator samples themselves.
        method: auto | livak | pfaffl | qbase. efficiencies: {target: percent} known from elsewhere
        (override measured ones). excluded: {sample: reason}, left out."""
        self._record("relative_expression", reference_genes=list(reference_genes), groups=groups,
                     control_group=control_group, control_samples=control_samples, targets=targets,
                     method=method, efficiencies=efficiencies, excluded=excluded, design=design)
        if method not in METHODS:
            raise QpcrError(f"method is one of {METHODS}")
        excluded = excluded or {}
        refs = [str(r) for r in reference_genes]
        known = self.targets()
        bad = [r for r in refs if r not in known]
        if not refs or bad:
            raise QpcrError(f"reference genes {bad or refs} are not targets on the plate; targets: {known}")
        tg = [t for t in (targets or known) if t not in refs]
        unknown_t = [t for t in tg if t not in known]
        if unknown_t:
            raise QpcrError(f"targets {unknown_t} are not on the plate; targets: {known}")
        if not tg:
            raise QpcrError("no target genes left besides the reference genes")
        samples = [s for s in self.sample_names() if s not in excluded]
        groups = {str(k): str(v) for k, v in (groups or {}).items()}
        if control_samples:
            ctrl = [str(s) for s in control_samples if str(s) in samples]
            missing = [s for s in control_samples if str(s) not in self.sample_names()]
            if missing:
                raise QpcrError(f"control samples {missing} are not samples on the plate: {self.sample_names()}")
        elif control_group is not None:
            ctrl = [s for s in samples if groups.get(s) == str(control_group)]
            if not ctrl:
                raise QpcrError(f"no samples in control group {control_group!r}; groups: "
                                f"{sorted(set(groups.values()))}")
        else:
            raise QpcrError("give control_group (with groups from the recorded conditions) or control_samples")
        if not ctrl:
            raise QpcrError("every control sample is excluded")

        genes = refs + tg
        measured, source, eff_se = self._efficiency_map(genes, efficiencies)
        out_of_range = {g: e for g, e in measured.items() if not (EFF_OK[0] <= e <= EFF_OK[1])}
        requested = method
        if method == "auto":
            method = "pfaffl" if out_of_range else "livak"
        amp, amp_se = {}, {}
        assumed = []
        for g in genes:
            if method == "livak":
                amp[g] = 2.0
            elif g in measured:
                amp[g] = 1 + measured[g] / 100.0
                if np.isfinite(eff_se.get(g, float("nan"))):
                    amp_se[g] = eff_se[g] / 100.0
            else:
                amp[g] = 2.0
                assumed.append(g)
        if assumed:
            self._add(Finding("qpcr.efficiency_assumed", "info",
                              f"No measured efficiency for {assumed}; 100% was assumed for them in the "
                              f"{'qbase' if method == 'qbase' else 'Pfaffl'} calculation.", assumed, {"genes": assumed}))
        lg = {g: math.log2(a) for g, a in amp.items()}
        lg_se = {g: amp_se[g] / (amp[g] * math.log(2)) for g in amp_se}
        self.expr_params = {"method": method, "reference_genes": refs, "control": ctrl,
                            "control_group": control_group, "efficiency_pct": {g: (amp[g] - 1) * 100 for g in genes},
                            "efficiency_measured": {g: g in measured for g in genes},
                            "efficiency_source": {g: (source.get(g, "assumed 100%") if method != "livak" else
                                                      "100% (Livak)") for g in genes}}

        R = self.reps.set_index(["sample", "target"])
        mean_ct = {g: float(self.reps[(self.reps.target == g) & self.reps["sample"].isin(samples)].ct_mean.mean())
                   for g in genes}

        def ct(s, g):
            if (s, g) not in R.index:
                return float("nan"), "no wells", float("nan")
            r = R.loc[(s, g)]
            return float(r.ct_mean), r.status, float(r.ct_se) if np.isfinite(r.ct_se) else 0.0

        def var_log2rq(s, g):
            """variance of log2 RQ = lg (m - Ct) from the Ct standard error and the efficiency standard error."""
            c, _, se = ct(s, g)
            v = (lg[g] * se) ** 2
            if g in lg_se and np.isfinite(mean_ct[g]):
                v += ((mean_ct[g] - c) * lg_se[g]) ** 2
            return v

        # reference: mean of efficiency-scaled Cts (= geometric mean of relative quantities)
        ref_val, ref_status, ref_var = {}, {}, {}
        for s in samples:
            vals, sts = [], []
            for r in refs:
                c, st, _ = ct(s, r)
                vals.append(lg[r] * c)
                sts.append(st)
            ref_val[s] = float(np.mean(vals)) if all(np.isfinite(vals)) else float("nan")
            ref_var[s] = sum(var_log2rq(s, r) for r in refs) / len(refs) ** 2
            ref_status[s] = "ok" if all(st == "ok" for st in sts) else \
                ("reference not detected" if not np.isfinite(ref_val[s]) else "reference near detection limit")

        rows = []
        mprov = {"tool": "qpcr_relative_expression", "method": method, "reference_genes": refs,
                 "control": ctrl}
        z = 1.959964
        for t in tg:
            dct, dvar = {}, {}
            for s in samples:
                c, st, _ = ct(s, t)
                dct[s] = lg[t] * c - ref_val[s] if np.isfinite(c) and np.isfinite(ref_val[s]) else float("nan")
                dvar[s] = var_log2rq(s, t) + ref_var[s]
            cvals = [dct[s] for s in ctrl if np.isfinite(dct[s])]
            cmean = float(np.mean(cvals)) if cvals else float("nan")
            cvar = sum(dvar[s] for s in ctrl if np.isfinite(dct[s])) / len(cvals) ** 2 if cvals else float("nan")
            T = clean_id_part(t)
            self.store.number(f"qpcr/{T}/control_mean_dct", cmean, "", f"mean dCt of the control samples ({t})", mprov)
            for s in samples:
                c, st, _ = ct(s, t)
                status = st if st != "ok" else ref_status[s]
                d = dct[s]
                dd = d - cmean if np.isfinite(d) else float("nan")
                fc = 2 ** (-dd) if np.isfinite(dd) else float("nan")
                se = math.sqrt(dvar[s] + cvar) if np.isfinite(dd) and np.isfinite(cvar) else float("nan")
                lo, hi = (2 ** (-dd - z * se), 2 ** (-dd + z * se)) if np.isfinite(se) else (float("nan"),) * 2
                nrq = 2 ** (-(d - (lg[t] * mean_ct[t] - np.mean([lg[r] * mean_ct[r] for r in refs])))) \
                    if np.isfinite(d) else float("nan")
                if not np.isfinite(cmean):
                    status = "control not quantifiable"
                c_ref = float(np.mean([ct(s, r)[0] for r in refs]))
                dcq = c - c_ref if np.isfinite(c) and np.isfinite(c_ref) else float("nan")
                rows.append({"sample": s, "group": groups.get(s, "control" if s in ctrl else ""), "target": t,
                             "ct_target": c, "ct_reference": c_ref, "delta_cq": dcq,
                             "dct": d, "ddct": dd, "fold_change": fc, "log2_fold_change": -dd,
                             "log2_fold_change_se": se, "fc_ci_low": lo, "fc_ci_high": hi, "nrq": nrq,
                             "status": status, "method": method})
                P = f"qpcr/{T}/{clean_id_part(s)}"
                self.store.number(P + "/dct", d, "", f"dCt of {s} ({t} vs {'+'.join(refs)})", mprov)
                self.store.number(P + "/ct_target", c, "Ct", f"mean technical-replicate Cq of {t} in {s}", mprov)
                self.store.number(P + "/ct_reference", c_ref, "Ct", f"mean Cq of the reference gene(s) "
                                  f"{'+'.join(refs)} in {s}", mprov)
                self.store.number(P + "/delta_cq", dcq, "Ct", f"delta Cq of {s}: Cq {t} - Cq {'+'.join(refs)} "
                                  "(no efficiency weighting)", mprov)
                self.store.number(P + "/ddct", dd, "", f"ddCt of {s} ({t}, vs control mean)", mprov)
                self.store.number(P + "/fold_change", fc, "fold", f"fold change of {s} ({t}, {method})",
                                  {**mprov, "status": status})
                self.store.number(P + "/log2_fold_change_se", se, "log2",
                                  f"standard error of log2 fold change of {s} ({t}, propagated)", mprov)
                self.store.number(P + "/fold_change_ci_low", lo, "fold", f"95% CI low of the {t} fold change of {s} "
                                  "(technical error only)", mprov)
                self.store.number(P + "/fold_change_ci_high", hi, "fold", f"95% CI high of the {t} fold change of {s} "
                                  "(technical error only)", mprov)
                self.store.number(P + "/nrq", nrq, "", f"normalized relative quantity of {s} ({t}, vs the mean of "
                                  "all samples, uncalibrated)", mprov)
                self.store.text(P + "/status", status, f"status of the {t} fold change of {s}")
        self.expr = pd.DataFrame(rows)
        for s, r in excluded.items():
            if s in self.sample_names():
                for t in tg:
                    self.expr.loc[len(self.expr), ["sample", "target", "status"]] = [s, t, f"excluded: {r}"]
        self.store.table("qpcr/relative_expression", self.expr, f"relative expression per sample ({method})", mprov)

        if len(refs) >= 2 or self.refstab:
            # keep the candidate set of an earlier qpcr_reference_stability when it holds the chosen genes
            cand = self.refstab["genes"] if self.refstab and set(refs) <= set(self.refstab["genes"]) else refs
            if len(cand) >= 2:
                try:
                    self._stability(cand, groups or None, qm.GENORM_V_CUTOFF, current=refs, quiet=True)
                except QpcrError:
                    pass
        if groups:
            self._reference_stability(refs, samples, groups)
            self.groups_res = self._group_stats(tg, samples, groups, control_group, design, mprov)
        else:
            self.groups_res = []
        caveat = self.expr[self.expr.status.str.contains("near detection", na=False)]
        res = {
            "method": method,
            "why": ("measured efficiencies outside %g-%g%%: %s" % (EFF_OK[0], EFF_OK[1],
                                                                 {g: round(e, 1) for g, e in out_of_range.items()})
                    if method == "pfaffl" and requested == "auto" else
                    "efficiencies within %g-%g%% or not measured" % EFF_OK if method == "livak" and requested == "auto"
                    else "requested"),
            "efficiency_pct_used": {g: round((a - 1) * 100, 1) for g, a in amp.items()},
            "efficiency_source": self.expr_params["efficiency_source"],
            "reference_genes": refs, "control_samples": ctrl,
            "samples": [{k: (_r(v) if isinstance(v, float) else v) for k, v in r.items()
                         if k in ("sample", "group", "target", "dct", "ddct", "fold_change", "fc_ci_low",
                                  "fc_ci_high", "status")}
                        for r in self.expr.head(80).to_dict("records")],
            "groups": self.groups_res,
            "caveats": caveat[["sample", "target", "status"]].to_dict("records") if len(caveat) else [],
            "ids": {"per sample": "qpcr/<target>/<sample>/{ct_target,ct_reference,delta_cq,dct,ddct,fold_change,"
                                  "fold_change_ci_low,"
                                  "fold_change_ci_high,log2_fold_change_se,nrq,status}",
                    "per group": "qpcr/<target>/group/<group>/{fold_change,fc_ci_low,fc_ci_high,p,n,mean_ct_target,"
                                 "mean_ct_reference,mean_delta_cq}",
                    "table": "qpcr/relative_expression"},
        }
        if self.refstab and len(refs) >= 2:
            res["reference_stability"] = {"genorm_M": {g: round(self.refstab["genorm"]["M"][g], 3) for g in refs}}
        return res

    def _reference_stability(self, refs, samples, groups):
        found = []
        R = self.reps.set_index(["sample", "target"])
        for r in refs:
            by = {}
            for s in samples:
                if (s, r) in R.index and np.isfinite(R.loc[(s, r)].ct_mean) and s in groups:
                    by.setdefault(groups[s], []).append(float(R.loc[(s, r)].ct_mean))
            means = {g: float(np.mean(v)) for g, v in by.items() if v}
            for g, m in means.items():
                self.store.number(f"qpcr/{clean_id_part(r)}/group/{clean_id_part(g)}/ct_mean", m, "Ct",
                                  f"mean Ct of reference {r} in {g}", {"tool": "qpcr_relative_expression"})
            if len(means) >= 2 and max(means.values()) - min(means.values()) > REF_SHIFT_WARN:
                spread = max(means.values()) - min(means.values())
                f = Finding("qpcr.unstable_reference", "warn",
                            f"Reference gene {r}: mean Ct differs between groups by {spread:.2f} Ct (> "
                            f"{REF_SHIFT_WARN:g}; {({g: round(m, 2) for g, m in means.items()})}). It is not stable "
                            "under this treatment, so normalizing to it shifts every fold change; use a stable "
                            "reference (or drop it from reference_genes) or caveat the results.", [r],
                            {"reference": r, "group_means": means, "spread": spread})
                self._add(f)
                found.append(f)
        return found

    def _group_stats(self, tg, samples, groups, control_group, design, prov):
        out = []
        levels = sorted({groups[s] for s in samples if s in groups})
        if control_group is None or str(control_group) not in levels or len(levels) < 2:
            return out
        order = [str(control_group)] + [g for g in levels if g != str(control_group)]
        design = design or ("two_group" if len(order) == 2 else "multi_group")
        rows = []
        for t in tg:
            e = self.expr[(self.expr.target == t) & self.expr.dct.notna()]
            vals = {s: float(v) for s, v in zip(e["sample"], e["dct"]) if s in groups}
            res, found = stats_mod.compare(vals, {s: groups[s] for s in vals}, design, None, order)
            for f in found:
                self._add(Finding(f.code, f.severity, f"{t}: {f.message}", [t] + list(f.samples), f.evidence))
            T = clean_id_part(t)
            if res.get("tested"):     # the per-sample values go with the test log (assumption and outlier checks)
                from ..stats_audit import register_assay_test
                for g in order[1:]:
                    register_assay_test(self.store, f"qpcr/{T}/group/{clean_id_part(g)}/p", vals,
                                        {s: groups[s] for s in vals}, design, res,
                                        sample_value_id=f"qpcr/{T}/{{sample}}/dct", check_key=f"qpcr/{T}/dct")
            gp = {**prov, "test": res.get("test", "not tested"), "design": design, "value": "dCt"}
            cm = res["means"].get(order[0])
            # ci_level_pct puts the 95 in the tool output, so "95% CI" in a report is a seen number
            entry = {"target": t, "test": res.get("test", "not tested"), "on": "dCt", "ci_level_pct": 95,
                     "groups": {}}
            for g in order:
                G = f"qpcr/{T}/group/{clean_id_part(g)}"
                n, m = res["n"].get(g, 0), res["means"].get(g)
                self.store.number(G + "/n", n, "samples", f"biological replicates in {g} ({t})", gp)
                if m is None:
                    continue
                fc = 2 ** (-(m - cm)) if cm is not None else float("nan")
                self.store.number(G + "/mean_dct", m, "", f"mean dCt in {g} ({t})", gp)
                eg = e[e["sample"].map(lambda x: groups.get(x) == g)]
                cq_means = {k: float(eg[k].mean()) if len(eg) else float("nan")
                            for k in ("ct_target", "ct_reference", "delta_cq")}
                for k, lab in (("ct_target", f"mean Cq of {t}"), ("ct_reference", "mean reference Cq"),
                               ("delta_cq", f"mean delta Cq ({t} - reference)")):
                    self.store.number(f"{G}/mean_{k}", cq_means[k], "Ct", f"{lab} in {g}", gp)
                self.store.number(G + "/fold_change", fc, "fold", f"fold change of {g} vs {order[0]} ({t}), "
                                  "2^-(mean ddCt)", gp)
                d = {"n": n, "mean_dct": _r(m), "fold_change": _r(fc), "ids": {"fold_change": G + "/fold_change"}}
                if (res.get("normality") or {}).get(g) is not None:
                    self.store.number(G + "/normality_p", res["normality"][g], "", f"Shapiro-Wilk normality p of dCt "
                                      f"in {g} ({t})", gp)
                if g != order[0] and res.get("tested"):
                    if design == "two_group":
                        eff = res["effect"]
                        diff, lo, hi, p = eff["difference"], eff["ci_low"], eff["ci_high"], res["p"]
                    else:
                        pr = next(x for x in res.get("pairwise", []) if x["contrast"] == f"{g} - {order[0]}")
                        diff, lo, hi, p = pr["difference"], pr["ci_low"], pr["ci_high"], pr["p_adj"]
                    # a higher dCt is lower expression: the CI flips when back-transformed
                    fc_lo, fc_hi = 2 ** (-hi), 2 ** (-lo)
                    self.store.number(G + "/fc_ci_low", fc_lo, "fold", f"95% CI low of the {g} fold change ({t})", gp)
                    self.store.number(G + "/fc_ci_high", fc_hi, "fold", f"95% CI high of the {g} fold change ({t})", gp)
                    self.store.number(G + "/p", p, "", f"p-value, {g} vs {order[0]} ({t}, {res['test']} on dCt)", gp)
                    self.store.number(G + "/ddct_difference", diff, "", f"difference in mean dCt, {g} - {order[0]} "
                                      f"({t})", gp)
                    d.update(fc_ci_low=_r(fc_lo), fc_ci_high=_r(fc_hi), p=_r(p, 5),
                             ids={k: f"{G}/{k}" for k in ("fold_change", "fc_ci_low", "fc_ci_high", "p")})
                entry["groups"][g] = d
                rows.append({"target": t, "group": g, "n": n, "mean_ct_target": cq_means["ct_target"],
                             "mean_ct_reference": cq_means["ct_reference"], "mean_delta_cq": cq_means["delta_cq"],
                             "mean_dct": m, "fold_change": fc,
                             "fc_ci_low": d.get("fc_ci_low"), "fc_ci_high": d.get("fc_ci_high"), "p": d.get("p"),
                             "test": entry["test"], "reference_group": order[0]})
            self.store.text(f"qpcr/{T}/group_test", entry["test"], f"group test for {t}", gp)
            out.append(entry)
        if rows:
            self.store.table("qpcr/group_stats", pd.DataFrame(rows), "group fold changes (tests on dCt)", prov)
        return out

    # -------------------------------------------------------------- tables
    def table(self, what="fold_changes", excluded=None):
        excluded = excluded or {}
        if what == "fold_changes":
            if self.expr is None:
                raise QpcrError("call qpcr_relative_expression first")
            df = self.expr.copy()
            ex = df["sample"].isin(list(excluded))
            for c in ("ct_target", "ct_reference", "delta_cq", "dct", "ddct", "fold_change", "log2_fold_change",
                      "log2_fold_change_se", "fc_ci_low", "fc_ci_high", "nrq"):
                if c in df:
                    df[c] = df[c].astype(object)
                    df.loc[ex, c] = None
            df.loc[ex, "status"] = ["excluded: " + excluded[s] for s in df.loc[ex, "sample"]]
            return df
        if what == "groups":
            if not self.groups_res:
                raise QpcrError("no group statistics: call qpcr_relative_expression with control_group and "
                                "recorded conditions")
            a = self.store.get("qpcr/group_stats")
            return pd.read_csv(self.store.run_dir / a.path)
        if what == "replicates":
            return self.reps.copy()
        if what == "wells":
            return self.wells.copy()
        if what == "standard_curves":
            if not self.curves:
                raise QpcrError("call qpcr_standard_curve first")
            return pd.DataFrame([{"target": t, **{k: v for k, v in c.items() if not isinstance(v, list)}}
                                 for t, c in self.curves.items()])
        if what == "melt":
            if not self.melt:
                raise QpcrError("no melt data in this run")
            return self.melt_table.copy()
        if what == "reference_stability":
            if not self.refstab:
                raise QpcrError("call qpcr_reference_stability first")
            return self.refstab["table"].copy()
        if what == "absolute":
            if not self.absq:
                raise QpcrError("call qpcr_absolute_quantification first")
            return self.abs_table.copy()
        raise QpcrError("what is 'fold_changes', 'groups', 'replicates', 'wells', 'standard_curves', 'melt', "
                        "'reference_stability' or 'absolute'")

    # -------------------------------------------------------------- verify
    def verify(self, ws=None):
        out = list(self.findings)
        if self.wells is None:
            return out
        std_targets = set(self.wells.loc[(self.wells.task == "standard") & self.wells.quantity.notna(), "target"])
        if std_targets and not self.curves and self.expr is not None:
            out.append(Finding("qpcr.standard_curve_not_fitted", "warn",
                               f"The plate has a dilution series for {sorted(std_targets)} but no standard curve "
                               "was fitted, so efficiencies were not checked before computing 2^-ddCt. Call "
                               "qpcr_standard_curve, then qpcr_relative_expression again.", [],
                               {"targets": sorted(std_targets)}))
        if self.expr is not None:
            excluded = getattr(ws, "excluded", {}) if ws is not None else {}
            used = [s for s in self.expr_params.get("control", []) if s in excluded]
            if used:
                out.append(Finding("qpcr.excluded_sample_used", "warn",
                                   f"Samples {used} were excluded after relative expression was computed with them "
                                   "as controls; call qpcr_relative_expression again.", used, {}))
        return out


# ------------------------------------------------------------------ replay
def replay(recipe, data_paths, store: ArtifactStore) -> QpcrSession:
    """Re-run a recorded qPCR analysis without the model. recipe: the session recipe, or a
    recipe.json path or dict (its assays.qpcr part is used); data_paths: the data directory or
    {file name: path}."""
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if "assays" in recipe:
        recipe = recipe["assays"]["qpcr"]
    if isinstance(data_paths, dict):
        paths = {k: Path(v) for k, v in data_paths.items()}

        def resolve(n):
            if n not in paths:
                raise QpcrError(f"no path given for {n}")
            return paths[n]
    else:
        root = Path(data_paths)

        def resolve(n):
            return root / n
    return replay_ops(recipe["ops"], resolve, store)


def replay_ops(ops, resolve, store) -> QpcrSession:
    s = QpcrSession(store)
    for op in ops:
        kw = {k: v for k, v in op.items() if k != "op"}
        if op["op"] == "load":
            s = QpcrSession(store)
            s.load(resolve=resolve, **kw)
        else:
            getattr(s, op["op"])(**kw)
    return s


# ------------------------------------------------------------------ methods
def methods_text(recipe) -> str:
    """A methods paragraph from a qPCR recipe (the session recipe, or a whole recipe.json dict)."""
    if isinstance(recipe, (str, Path)):
        recipe = json.loads(Path(recipe).read_text())
    if recipe and "assays" in recipe:
        recipe = recipe["assays"].get("qpcr") or {}
    ops = (recipe or {}).get("ops", [])
    if not ops:
        return ""
    s = []
    load = next((o for o in reversed(ops) if o["op"] == "load"), None)
    if load:
        files = ", ".join(Path(f).name for f in load.get("files", []))
        rdml = any(str(f).lower().endswith(".rdml") for f in load.get("files", []))
        s.append(f"Quantitative PCR results ({files}"
                 + (f", with plate map {Path(load['plate_map']).name}" if load.get("plate_map") else "")
                 + (", RDML format" if rdml else "")
                 + ") were analyzed in BioAnalyst following the MIQE guidelines; wells reported as undetermined "
                   "were treated as not detected.")
        if load.get("ntc_samples"):
            s.append(f"Samples {', '.join(map(str, load['ntc_samples']))} were treated as no-template controls.")
        lim = float(load.get("rep_sd_max") or REP_SD_WARN)
        s.append(f"Technical replicate wells were averaged per sample and target; replicate sets with an SD above "
                 f"{lim:g} Ct were flagged and the replicate furthest from the median was proposed as an outlier "
                 f"(a clear outlier when it differed from the mean of the others by more than {OUTLIER_MIN_DIFF:g} Ct "
                 f"and {OUTLIER_SD_FACTOR:g} times their SD); wells were removed only on the investigator's decision. "
                 f"No-template controls amplifying below Ct {CT_LIMIT:g} or within {NTC_MARGIN:g} Ct of the samples "
                 f"were treated as contamination of that assay, and mean Ct values above {CT_LIMIT:g} as near the "
                 "detection limit.")
        ex = load.get("exclude_wells")
        if ex:
            items = ex.items() if isinstance(ex, dict) else ((w, "excluded by the investigator") for w in ex)
            s.append("Excluded wells: " + "; ".join(f"{w} ({r})" for w, r in items) + ".")
        if load.get("irc_samples"):
            s.append(f"Plates were calibrated with inter-run calibrator sample(s) {', '.join(map(str, load['irc_samples']))}"
                     ": each plate's Ct values for a target were shifted by the difference between its calibrator mean "
                     "Ct and the mean over plates (Hellemans et al. 2007).")
    mc = next((o for o in reversed(ops) if o["op"] == "melt_curves"), None)
    if mc or (load or {}).get("melt_data"):
        sec = float((mc or {}).get("secondary_ratio") or MELT_SECONDARY)
        tol = float((mc or {}).get("tm_tolerance") or MELT_TM_TOL)
        s.append(f"Melt curves (-dF/dT after Savitzky-Golay smoothing, or the instrument's melt peaks) were checked "
                 f"per well: secondary peaks above {sec * 100:g}% of the main peak were flagged as primer-dimers or "
                 f"nonspecific products, main-peak Tm values more than {tol:g} °C from the target's median as a "
                 "different product, and peaks in no-template controls as contamination (target Tm) or primer-dimer.")
    sc = next((o for o in reversed(ops) if o["op"] == "standard_curve"), None)
    if sc:
        std = (load or {}).get("standards")
        s.append("Amplification efficiency was estimated from a dilution series"
                 + (f" ({len(std)} points)" if std else "")
                 + (f" for {', '.join(sc['targets'])}" if sc.get("targets") else "")
                 + " by linear regression of Ct on log10 input (E = 10^(-1/slope) - 1); efficiencies outside "
                 f"{EFF_OK[0]:g}-{EFF_OK[1]:g}% or R² below {R2_MIN:g} were flagged.")
    aq = next((o for o in reversed(ops) if o["op"] == "absolute_quantification"), None)
    if aq:
        s.append("Absolute quantities were interpolated from the standard curve of each target; the limit of "
                 "detection was the lowest standard at which at least 95% of replicates amplified and the limit of "
                 f"quantification the lowest standard (at or above it) whose back-calculated quantities had a CV of at "
                 f"most {float(aq.get('loq_cv_pct') or LOQ_CV):g}%; quantities outside that range are reported as "
                 "such.")
    rs = next((o for o in reversed(ops) if o["op"] == "reference_stability"), None)
    re_ = next((o for o in reversed(ops) if o["op"] == "relative_expression"), None)
    if rs or (re_ and len(re_.get("reference_genes") or []) > 1):
        s.append("Reference gene stability was assessed with geNorm (gene stability M and pairwise variation V, "
                 f"V cutoff {float((rs or {}).get('v_cutoff') or qm.GENORM_V_CUTOFF):g}; Vandesompele et al. 2002) "
                 "and NormFinder (Andersen et al. 2004)"
                 + (f" on {', '.join(rs['genes'])}" if rs and rs.get("genes") else "") + ".")
    if re_:
        refs = re_.get("reference_genes") or []
        how = {"livak": "the 2^-ΔΔCt method (Livak and Schmittgen)",
               "pfaffl": "the efficiency-corrected method of Pfaffl with the measured efficiencies",
               "qbase": "calibrated normalized relative quantities with target-specific efficiencies and error "
                        "propagation as in qbase+ (Hellemans et al. 2007)",
               "auto": "the 2^-ΔΔCt method (Livak and Schmittgen) when all efficiencies were within "
                       f"{EFF_OK[0]:g}-{EFF_OK[1]:g}% or unmeasured, and otherwise the efficiency-corrected method "
                       "of Pfaffl"}[re_.get("method", "auto")]
        ctrl = (f"the mean of the {re_['control_group']} group" if re_.get("control_group") is not None else
                f"the mean of control samples {', '.join(map(str, re_.get('control_samples') or []))}")
        s.append("Relative expression was calculated with " + how + ", normalized to "
                 + (f"the geometric mean of {', '.join(refs[:-1])} and {refs[-1]}" if len(refs) > 1 else
                    f"{refs[0] if refs else 'the reference gene'}")
                 + f" and expressed relative to {ctrl}. Per-sample standard errors were propagated from the "
                   "standard errors of the replicate mean Ct values (and of the efficiencies when measured).")
        if re_.get("efficiencies"):
            s.append("Efficiencies supplied by the investigator were used for "
                     + ", ".join(f"{k} ({float(v):g})" for k, v in re_["efficiencies"].items()) + ".")
        if len(refs) and re_.get("groups"):
            s.append(f"Reference genes whose mean Ct differed between groups by more than {REF_SHIFT_WARN:g} Ct were "
                     "flagged as unstable.")
        if re_.get("groups") and re_.get("control_group") is not None:
            n_lv = len(set(re_["groups"].values()))
            design = re_.get("design") or ("two_group" if n_lv == 2 else "multi_group")
            test = {"two_group": "Welch's t-test", "multi_group": "one-way ANOVA with Tukey's HSD"}.get(design, design)
            s.append(f"Groups were compared on ΔCt values with {test}, using biological samples (not technical "
                     "replicate wells) as replicates; fold changes and their 95% confidence intervals were "
                     "back-transformed from the ΔCt differences.")
        if re_.get("excluded"):
            s.append("Excluded samples: " + "; ".join(f"{k} ({v})" for k, v in re_["excluded"].items()) + ".")
    return " ".join(s)
