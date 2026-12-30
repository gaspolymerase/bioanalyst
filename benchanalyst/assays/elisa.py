"""ELISA: read a plate export and a plate map, fit a 4PL standard curve,
back-calculate samples, and flag what the curve cannot support.

Samples whose signal is outside the quantifiable range of the standards are
reported as "<LLOQ" or ">ULOQ", never as a number: extrapolating a 4PL curve
past its standards is the usual way ELISA results go wrong.

Plate file: a CSV with a 96-well grid (rows A-H, columns 1-12; reader
metadata lines above or below the grid are skipped), or a long table with a
well column (A1..H12) and a value column.
Plate map: the same grid shape holding labels, or a long table with well and
label columns. Labels: standards (matched to the concentration table),
blanks (BLANK, BLK, B0 or "blank"), and anything else is a sample name.
Replicate wells share a label.
"""

import re
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import curve_fit

from ..artifacts import ArtifactStore, clean_id_part
from ..findings import Finding

ROWS = "ABCDEFGH"
BLANK_RE = re.compile(r"^(blank|blk|b0|bkg|background|zero)\d*$", re.I)
WELL_RE = re.compile(r"^([A-Ha-h])\s*0?(\d{1,2})$")

RECOVERY_OK = (80.0, 120.0)   # % back-calculated / nominal for a standard to define the range
CV_WARN = 15.0               # % replicate CV
R2_WARN = 0.98
OD_SATURATED = 3.5
CONC_CV_MAX = 20.0           # % concentration CV implied by OD noise and curve slope
TOP_EXTRAP_FACTOR = 1.5      # fitted upper asymptote > 1.5x the highest standard's mean OD: the top is extrapolated
TOP_BOUND_FACTOR = 1.25      # sensitivity refit: upper asymptote bounded at 1.25x the highest standard's mean OD


class ElisaError(ValueError):
    pass


def four_pl(x, a, b, c, d):
    """a: response at zero dose, d: response at infinite dose, c: inflection, b: slope."""
    return d + (a - d) / (1.0 + (np.clip(x, 1e-12, None) / c) ** b)


def inverse_four_pl(y, a, b, c, d):
    y = np.asarray(y, dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        r = (a - d) / (y - d) - 1.0
        x = c * np.power(r, 1.0 / b)
    lo, hi = min(a, d), max(a, d)
    return np.where((y > lo) & (y < hi) & (r > 0), x, np.nan)


# ------------------------------------------------------------------ reading
def read_grid_or_long(path, value_kind="number"):
    """Return {well: value}. value_kind 'number' for ODs, 'label' for a plate map."""
    path = Path(path)
    from ..tabular import TableError, padded
    try:
        rows = padded(path)
    except TableError as e:
        raise ElisaError(str(e)) from e
    cells = pd.DataFrame(rows, dtype=str)
    if cells.empty:
        raise ElisaError(f"{path.name} is empty")
    # long format: a column of well names
    for j in range(cells.shape[1]):
        col = cells.iloc[:, j]
        is_well = col.str.match(WELL_RE.pattern)
        if is_well.sum() >= 8:
            k = j + 1 if j + 1 < cells.shape[1] else None
            if k is None:
                break
            out = {}
            for w, v in zip(col[is_well], cells.iloc[:, k][is_well]):
                m = WELL_RE.match(w)
                out[f"{m.group(1).upper()}{int(m.group(2))}"] = _cast(v, value_kind)
            return out
    # grid format: find the row labelled A followed by B..H
    first = cells.iloc[:, 0].str.upper()
    starts = [i for i in range(len(first) - 7)
              if list(first.iloc[i:i + 8]) == list(ROWS)]
    if not starts:
        raise ElisaError(f"{path.name}: no 96-well grid (rows A-H) or well column found")
    i0 = starts[0]
    header = cells.iloc[i0 - 1] if i0 > 0 else None
    colmap = {}
    for j in range(1, cells.shape[1]):
        h = header.iloc[j] if header is not None else ""
        if h.isdigit() and 1 <= int(h) <= 12:
            colmap[j] = int(h)
    if not colmap:
        colmap = {j: j for j in range(1, min(13, cells.shape[1]))}
    out = {}
    for r in range(8):
        for j, c in colmap.items():
            v = cells.iat[i0 + r, j]
            if v != "":
                out[f"{ROWS[r]}{c}"] = _cast(v, value_kind)
    return out


def _cast(v, kind):
    if kind == "label":
        return str(v).strip()
    try:
        return float(v)
    except ValueError:
        if str(v).upper() in ("OVRFLW", "OVER", "OVERFLOW", "SAT", "****"):
            return float("inf")
        return float("nan")


# ------------------------------------------------------------------ analysis
class ElisaPlate:
    def __init__(self, store: ArtifactStore, name, od: dict, layout: dict, standards: dict,
                 dilutions: dict | None = None, units="pg/mL"):
        self.store, self.name, self.units = store, clean_id_part(name), units
        self.od, self.layout = od, layout
        self.standards = {str(k): float(v) for k, v in standards.items()}
        self.dilutions = {str(k): float(v) for k, v in (dilutions or {}).items()}
        self.findings: list[Finding] = []
        self.fit_params = None
        self.result = None

    def _groups(self):
        groups: dict[str, list[str]] = {}
        for w, lab in self.layout.items():
            if lab and lab.lower() not in ("", "empty", "na", "-"):
                groups.setdefault(lab, []).append(w)
        missing = [w for ws in groups.values() for w in ws if w not in self.od]
        n_lab = sum(len(ws) for ws in groups.values())
        if missing and (len(missing) > 0.25 * n_lab or any(all(w in missing for w in groups[lab])
                                                            for lab in groups if lab in self.standards)):
            raise ElisaError(f"plate map uses wells with no reading: {missing[:10]}")
        if missing:
            # a few failed wells (a blocked tip, an empty well): the rest of the plate is still analysed; a sample
            # with no read well gets no result (status 'no reading'), never a value from elsewhere
            hit = {lab: [w for w in ws if w in missing] for lab, ws in groups.items() if any(w in missing for w in ws)}
            groups = {lab: [w for w in ws if w not in missing] for lab, ws in groups.items()}
            groups = {lab: ws for lab, ws in groups.items() if ws or (lab not in self.standards
                                                                     and not BLANK_RE.match(lab))}
            none = sorted(lab for lab, ws in groups.items() if not ws)
            self.findings.append(Finding(
                "elisa.wells_no_reading", "warn",
                f"{len(missing)} well(s) the plate map labels have no reading ("
                + ", ".join(f"{lab}: {', '.join(w)}" for lab, w in hit.items()) + "). "
                + (f"{', '.join(none)} {'has' if len(none) == 1 else 'have'} no read well, so no result (status "
                   "'no reading'); do not fill in a value from another run. " if none else "")
                + "Other labels use their remaining wells.", sorted(hit), {"wells": missing, "no_result": none}))
        return groups

    def analyze(self, blank_subtract=True, weighting="1/y2"):
        groups = self._groups()
        blanks = [w for lab, ws in groups.items() if BLANK_RE.match(lab) for w in ws]
        std_labels = [lab for lab in groups if lab in self.standards]
        if len(std_labels) < 5:
            raise ElisaError(f"need at least 5 standards on the plate map, found {std_labels}; "
                             f"standard table labels are {list(self.standards)}")
        blank = float(np.nanmean([self.od[w] for w in blanks])) if blanks else 0.0
        sub = (lambda v: v - blank) if (blank_subtract and blanks) else (lambda v: v)
        P = f"elisa/{self.name}"

        # saturated wells
        sat = [w for w, v in self.od.items() if w in self.layout and (not np.isfinite(v) or v >= OD_SATURATED)]
        if sat:
            self.findings.append(Finding("elisa.saturated_wells", "warn",
                                         f"{len(sat)} well(s) read at or above OD {OD_SATURATED} "
                                         "(reader saturation); their values are not reliable.",
                                         [self.name], {"wells": sat}))

        # standards
        srows = []
        for lab in std_labels:
            vals = np.array([self.od[w] for w in groups[lab]], dtype=float)
            vals = vals[np.isfinite(vals)]
            srows.append({"label": lab, "conc": self.standards[lab], "wells": groups[lab],
                          "od": vals.tolist(), "od_mean": float(np.mean(sub(vals))) if len(vals) else np.nan,
                          "od_sd": float(np.std(vals, ddof=1)) if len(vals) > 1 else np.nan,
                          "cv_pct": _cv(vals)})
        srows.sort(key=lambda r: r["conc"])
        self.std_rows = srows                          # for standards_table (write_elisa_csv what='standards')
        x_pts = np.concatenate([[r["conc"]] * len(r["od"]) for r in srows if r["conc"] > 0])
        y_pts = np.concatenate([sub(np.array(r["od"])) for r in srows if r["conc"] > 0])
        means = np.array([r["od_mean"] for r in srows if r["conc"] > 0])
        if len(means) >= 3:
            diffs = np.diff(means)
            if not (np.all(diffs > 0) or np.all(diffs < 0)):
                self.findings.append(Finding(
                    "elisa.standards_not_monotonic", "block",
                    "Standard ODs do not rise steadily with concentration "
                    f"(means {np.round(means, 3).tolist()} for concentrations "
                    f"{[r['conc'] for r in srows if r['conc'] > 0]}). Standards may be swapped or "
                    "mis-diluted; the curve is not trustworthy.", [self.name], {}))

        p = self._fit(x_pts, y_pts, weighting)
        a, b, c, d = p
        pred = four_pl(x_pts, *p)
        ss_res = float(np.sum((y_pts - pred) ** 2))
        ss_tot = float(np.sum((y_pts - y_pts.mean()) ** 2)) or 1e-12
        r2 = 1 - ss_res / ss_tot
        self.fit_params = {"a": a, "b": b, "c": c, "d": d, "r2": r2, "blank_od": blank}
        for k, v in self.fit_params.items():
            self.store.number(f"{P}/fit/{k}", v, "", f"4PL {k} ({self.name})", {"tool": "elisa_fit"})
        top_check = self._top_extrapolated(srows, p, x_pts, y_pts, weighting)
        if r2 < R2_WARN:
            self.findings.append(Finding("elisa.poor_fit", "warn",
                                         f"The 4PL fit explains R^2 = {r2:.3f} of the standard signal "
                                         f"(expected >= {R2_WARN}).", [self.name], {"r2": r2}))
        # A standard bounds the quantifiable range if it back-calculates within
        # 80-120% of nominal, its replicates agree, and the curve is steep enough
        # there that the plate's typical OD noise gives <= 20% CV in concentration
        # (the precision profile; on the plateau a small OD error is a large
        # concentration error).
        cvs = [r["cv_pct"] for r in srows if r["conc"] > 0 and r["cv_pct"] is not None
               and np.isfinite(r["cv_pct"])]
        od_cv = max(float(np.median(cvs)) if cvs else 5.0, 3.0)
        for r in srows:
            if r["conc"] <= 0:
                r["recovery_pct"] = None
                continue
            back = float(inverse_four_pl(r["od_mean"], *p))
            r["back_calc"] = back
            r["recovery_pct"] = 100 * back / r["conc"] if np.isfinite(back) else np.nan
            r["conc_cv_pct"] = _conc_cv(r["conc"], p, od_cv)
            ok = (np.isfinite(r["recovery_pct"]) and RECOVERY_OK[0] <= r["recovery_pct"] <= RECOVERY_OK[1]
                  and (r["cv_pct"] is None or not np.isfinite(r["cv_pct"]) or r["cv_pct"] <= 20))
            r["precise"] = bool(r["conc_cv_pct"] <= CONC_CV_MAX)
            r["in_range"] = bool(ok and r["precise"])
        # the range is the longest run of good standards; one failed standard
        # inside a run is masked (standard practice), two in a row end it
        pos = [r for r in srows if r["conc"] > 0]
        best = []
        for i in range(len(pos)):
            if not pos[i]["in_range"]:
                continue
            run, gap = [], 0
            for r in pos[i:]:
                if r["in_range"]:
                    run.append(r["conc"])
                    gap = 0
                else:
                    gap += 1
                    if gap > 1:
                        break
            if len(run) > len(best):
                best = run
        in_range = best
        bad_std = [r["label"] for r in pos if not r.get("in_range")]
        if bad_std:
            flat = [r["label"] for r in pos if not r["precise"]]
            self.findings.append(Finding(
                "elisa.standards_out_of_spec", "info" if len(bad_std) <= 2 else "warn",
                f"Standards {bad_std} are left out of the quantifiable range: they back-calculate "
                f"outside {RECOVERY_OK[0]:.0f}-{RECOVERY_OK[1]:.0f}% of nominal, have replicate CV > 20%"
                + (f", or sit where the curve is too flat to quantify ({flat})" if flat else "") + ".",
                [self.name], {"standards": bad_std, "too_flat": flat, "typical_od_cv_pct": od_cv}))
        if len(in_range) < 3:
            self.findings.append(Finding(
                "elisa.curve_unusable", "block",
                "Fewer than 3 consecutive standards back-calculate within 80-120% of nominal, so "
                "the curve cannot quantify any sample. Check the standard dilutions and the plate map.",
                [self.name], {"recoveries": {r["label"]: _round(r.get("recovery_pct")) for r in srows}}))
            self.result = {"plate": self.name, "fit": {k: _round(v) for k, v in self.fit_params.items()},
                           "lloq": None, "uloq": None, "units": self.units, "quantified": False,
                           "standards": [{k: _round(v) for k, v in r.items() if k in
                                          ("label", "conc", "od_mean", "cv_pct", "recovery_pct", "in_range")}
                                         for r in srows],
                           "samples": [{"sample": lab, "status": "not quantified"} for lab in groups
                                       if lab not in self.standards and not BLANK_RE.match(lab)],
                           "findings": [f.to_dict() for f in self.findings]}
            for s in self.result["samples"]:
                self.store.text(f"{P}/{clean_id_part(s['sample'])}/status", "not quantified")
            return self.result
        lloq, uloq = min(in_range), max(in_range)
        self.store.number(f"{P}/lloq", lloq, self.units, f"lower limit of quantification ({self.name})",
                          {"tool": "elisa_fit"})
        self.store.number(f"{P}/uloq", uloq, self.units, f"upper limit of quantification ({self.name})",
                          {"tool": "elisa_fit"})
        std_df = pd.DataFrame([{k: (v if not isinstance(v, list) else ";".join(map(str, v)))
                                for k, v in r.items()} for r in srows])
        self.store.table(f"{P}/standards", std_df, f"standard curve points ({self.name})")

        # samples
        rows = []
        for lab, ws in groups.items():
            if lab in self.standards or BLANK_RE.match(lab):
                continue
            if not ws:                     # every well of the sample failed to read (elisa.wells_no_reading)
                sid = f"{P}/{clean_id_part(lab)}"
                self.store.text(sid + "/status", "no reading", f"quantification status of {lab}",
                                {"tool": "elisa_fit"})
                rows.append({"sample": lab, "wells": "", "od_mean": None, "cv_pct": None,
                             "dilution": self.dilutions.get(lab, 1.0), "conc": None, "status": "no reading",
                             "id": sid + "/status"})
                continue
            vals = np.array([self.od[w] for w in ws], dtype=float)
            fin = vals[np.isfinite(vals)]
            od_mean = float(np.mean(sub(fin))) if len(fin) else np.nan
            cv = _cv(fin)
            x = float(inverse_four_pl(od_mean, *p))
            dil = self.dilutions.get(lab, 1.0)
            status = "ok"
            lo_od, hi_od = four_pl(np.array([lloq, uloq]), *p)
            rising = d > a
            if not np.isfinite(od_mean) or len(fin) < len(vals):
                status = "saturated"
            elif (od_mean < lo_od) if rising else (od_mean > lo_od):
                status = "<LLOQ"
            elif (od_mean > hi_od) if rising else (od_mean < hi_od):
                status = ">ULOQ"
            elif not np.isfinite(x):
                status = "outside curve"
            conc = x * dil if status == "ok" else np.nan
            sid = f"{P}/{clean_id_part(lab)}"
            self.store.number(sid + "/od_mean", od_mean, "OD", f"mean blank-subtracted OD of {lab}",
                              {"tool": "elisa_fit", "wells": ws})
            self.store.number(sid + "/cv_pct", cv if cv is not None else np.nan, "%",
                              f"replicate CV of {lab}", {"tool": "elisa_fit"})
            if status == "ok":
                self.store.number(sid + "/conc", conc, self.units, f"concentration of {lab} "
                                  f"(dilution x{dil:g} applied)", {"tool": "elisa_fit", "dilution": dil})
            sprov = {"tool": "elisa_fit", "dilution": dil}      # the sample's limits, for censored-value tests
            if status in ("<LLOQ", ">ULOQ"):
                sprov.update(lloq=lloq * dil, uloq=uloq * dil)
            self.store.text(sid + "/status", status, f"quantification status of {lab}", sprov)
            rows.append({"sample": lab, "wells": ";".join(ws), "od_mean": round(od_mean, 4),
                         "cv_pct": None if cv is None else round(cv, 1), "dilution": dil,
                         "conc": None if not np.isfinite(conc) else round(conc, 4),
                         "status": status, "id": sid + ("/conc" if status == "ok" else "/status")})
            if cv is not None and np.isfinite(cv) and cv > CV_WARN:
                self.findings.append(Finding("elisa.high_replicate_cv", "warn",
                                             f"{lab}: replicate CV {cv:.0f}% (> {CV_WARN:.0f}%); one well "
                                             "may be a pipetting error.", [lab], {"wells": ws, "cv_pct": cv}))
        if top_check is not None:
            self._flag_top(top_check, rows)
        out_rng = [r["sample"] for r in rows if r["status"] not in ("ok", "no reading")]
        if out_rng:
            self.findings.append(Finding(
                "elisa.samples_out_of_range", "warn",
                f"{len(out_rng)} sample(s) are outside the quantifiable range "
                f"{lloq:g}-{uloq:g} {self.units} and are reported as <LLOQ/>ULOQ, not as numbers. "
                "Re-run above-range samples at a higher dilution.",
                out_rng, {"statuses": {r['sample']: r['status'] for r in rows if r['status'] != 'ok'}}))
        if blanks and len(srows) and srows[0]["conc"] > 0:
            low = min(r["od_mean"] + blank for r in srows if r["conc"] > 0)
            if blank > 0.8 * low:
                self.findings.append(Finding("elisa.high_blank", "warn",
                                             f"Blank OD {blank:.3f} is close to the lowest standard "
                                             f"({low:.3f}); background is high.", [self.name], {}))
        df = pd.DataFrame(rows)
        self.store.table(f"{P}/samples", df, f"sample concentrations ({self.name})")
        self.result = {"plate": self.name, "fit": {k: _round(v) for k, v in self.fit_params.items()},
                       "lloq": lloq, "uloq": uloq, "units": self.units, "quantified": True,
                       "standards": [{k: _round(v) for k, v in r.items() if k in
                                      ("label", "conc", "od_mean", "cv_pct", "recovery_pct", "conc_cv_pct",
                                                "in_range")}
                                     for r in srows],
                       "samples": rows,
                       "findings": [f.to_dict() for f in self.findings]}
        self._figure(srows, p)
        return self.result

    def standards_table(self):
        """One row per standard level: label, conc_nominal, od_mean (blank-subtracted), od_sd, cv_pct, back_calc,
        recovery_pct, in_quant_range (inside LLOQ-ULOQ) and status ('ok', 'zero standard', or why it failed the
        range criteria: recovery outside 80-120%, replicate CV > 20%, curve too flat). From the stored analysis."""
        rows = getattr(self, "std_rows", None)
        if rows is None:
            raise ElisaError(f"plate {self.name} has not been analyzed")
        lo, hi = (self.result or {}).get("lloq"), (self.result or {}).get("uloq")
        out = []
        for r in rows:
            c = r["conc"]
            rec = r.get("recovery_pct")
            cv = r.get("cv_pct")
            if c <= 0:
                status = "zero standard"
            elif r.get("in_range"):
                status = "ok"
            else:
                why = []
                if rec is None or not np.isfinite(rec):
                    why.append("not back-calculable")
                elif not RECOVERY_OK[0] <= rec <= RECOVERY_OK[1]:
                    why.append(f"recovery {rec:.0f}%")
                if cv is not None and np.isfinite(cv) and cv > 20:
                    why.append(f"CV {cv:.0f}%")
                if r.get("precise") is False:
                    why.append("curve too flat")
                status = "out of spec: " + ", ".join(why or ["failed"])
            out.append({"label": r["label"], "conc_nominal": c, "od_mean": _fin(r.get("od_mean")),
                        "od_sd": _fin(r.get("od_sd")), "cv_pct": _fin(cv),
                        "back_calc": _fin(r.get("back_calc")) if c > 0 else None,
                        "recovery_pct": _fin(rec) if c > 0 else None,
                        "in_quant_range": bool(lo is not None and hi is not None and lo <= c <= hi),
                        "status": status})
        return pd.DataFrame(out)

    def _top_extrapolated(self, srows, p, x, y, weighting):
        """When the curve's upper asymptote is far above the highest standard's OD, or its midpoint (EC50) lies above
        the top standard, the standards never reach the plateau and the top is an extrapolation. Returns the facts
        and a sensitivity refit with the top bounded near the highest standard, or None."""
        a, b, c, d = p
        pos = [r for r in srows if r["conc"] > 0 and np.isfinite(r["od_mean"])]
        if not pos:
            return None
        max_od = max(r["od_mean"] for r in pos)
        top_conc = max(r["conc"] for r in pos)
        upper = max(a, d)
        rising = d > a
        far = max_od > 0 and upper > TOP_EXTRAP_FACTOR * max_od
        mid_above = rising and c > top_conc
        if not (far or mid_above):
            return None
        bound = TOP_BOUND_FACTOR * max_od
        try:
            pb = self._fit(x, y, weighting, upper_max=bound)
        except ElisaError:
            pb = None
        return {"upper_asymptote": upper, "max_standard_od": max_od, "ec50": c, "top_standard": top_conc,
                "far": far, "mid_above": mid_above, "bound": bound, "bounded_fit": pb, "fit": p}

    def _flag_top(self, t, rows):
        """The finding for an extrapolated top, with how much in-range results move under a bounded top."""
        pb, P = t["bounded_fit"], f"elisa/{self.name}"
        change, top_rec = {}, None
        if pb is not None:
            for r in rows:
                if r["status"] != "ok" or not np.isfinite(r["od_mean"]):
                    continue
                xb = float(inverse_four_pl(r["od_mean"], *pb)) * r["dilution"]
                if np.isfinite(xb) and r["conc"]:
                    change[r["sample"]] = round(100 * (xb - r["conc"]) / r["conc"], 1)
            xb = float(inverse_four_pl(t["max_standard_od"], *pb))
            top_rec = round(100 * xb / t["top_standard"], 1) if np.isfinite(xb) else None
        worst = max(change.values(), key=abs) if change else None
        why = []
        if t["far"]:
            why.append(f"the fitted top asymptote is OD {t['upper_asymptote']:.3g}, "
                       f"{t['upper_asymptote'] / t['max_standard_od']:.1f}x the highest standard's mean OD "
                       f"({t['max_standard_od']:.3g})")
        if t["mid_above"]:
            why.append(f"the curve's midpoint (EC50 {t['ec50']:.4g} {self.units}) lies above the top standard "
                       f"({t['top_standard']:g} {self.units})")
        msg = (f"{self.name}: the standards do not reach the curve's upper plateau: " + " and ".join(why) + ". The "
               "top of the 4PL is an extrapolation, so back-calculated values near the top standard rest on it and "
               "are less reliable; nothing above the top standard is reported (>ULOQ).")
        if pb is not None:
            msg += (f" Sensitivity: refitting with the top bounded at {TOP_BOUND_FACTOR:g}x the highest standard's OD "
                    + (f"moves the in-range results by up to {worst:+.0f}% ({max(change, key=lambda k: abs(change[k]))})"
                       if worst is not None else "leaves no in-range result to compare")
                    + (f"; the bounded curve back-calculates the top standard at {top_rec:g}% of nominal"
                       + (" (outside 80-120%: the standards themselves call for the higher top)"
                          if not RECOVERY_OK[0] <= top_rec <= RECOVERY_OK[1] else "")
                       if top_rec is not None else "; the bounded curve cannot reach the top standard's OD") + ".")
        msg += " Add a higher standard (or a 5PL with more top standards) if results near the top matter."
        sev = "warn" if (t["far"] and t["upper_asymptote"] > 2 * TOP_EXTRAP_FACTOR * t["max_standard_od"]) or \
            (worst is not None and abs(worst) > CONC_CV_MAX) else "info"
        self.store.number(f"{P}/fit/top_over_max_od", t["upper_asymptote"] / t["max_standard_od"], "",
                          f"fitted top asymptote / highest standard OD ({self.name})", {"tool": "elisa_fit"})
        self.findings.append(Finding(
            "elisa.top_extrapolated", sev, msg, [self.name],
            {"upper_asymptote": _round(t["upper_asymptote"]), "max_standard_od": _round(t["max_standard_od"]),
             "ec50": _round(t["ec50"]), "top_standard": t["top_standard"],
             "bounded_top": _round(t["bound"]), "change_pct_with_bounded_top": change,
             "top_standard_recovery_bounded_pct": top_rec}))

    def _fit(self, x, y, weighting, upper_max=None):
        a0, d0 = float(y[np.argmin(x)]), float(y[np.argmax(x)])
        c0 = float(np.exp(np.mean(np.log(x))))
        sigma = np.clip(np.abs(y), 1e-3, None) if weighting == "1/y2" else None
        best, best_res = None, np.inf
        hi_a = hi_d = np.inf
        if upper_max is not None:       # bound the upper asymptote (d on a rising curve, a on a falling one)
            if d0 >= a0:
                hi_d, d0 = upper_max, min(d0, upper_max * 0.999)
            else:
                hi_a, a0 = upper_max, min(a0, upper_max * 0.999)
        for b0 in (1.0, 0.5, 2.0):
            try:
                p, _ = curve_fit(four_pl, x, y, p0=[a0, b0, c0, d0], sigma=sigma, maxfev=20000,
                                 bounds=([-np.inf, 0.05, x.min() / 1e3, -np.inf],
                                         [hi_a, 20, x.max() * 1e3, hi_d]))
            except (RuntimeError, ValueError):
                continue
            res = float(np.sum(((y - four_pl(x, *p)) / (sigma if sigma is not None else 1)) ** 2))
            if res < best_res:
                best, best_res = p, res
        if best is None:
            raise ElisaError("the 4PL fit did not converge")
        return tuple(float(v) for v in best)

    def _figure(self, srows, p):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(5, 3.5))
        xs = np.array([r["conc"] for r in srows if r["conc"] > 0])
        ax.scatter(xs, [r["od_mean"] for r in srows if r["conc"] > 0], label="standards", zorder=3)
        g = np.geomspace(xs.min() / 3, xs.max() * 3, 200)
        ax.plot(g, four_pl(g, *p), lw=1, label="4PL fit")
        ax.set_xscale("log")
        ax.set_xlabel(f"concentration ({self.units})")
        ax.set_ylabel("OD (blank-subtracted)")
        ax.legend(fontsize=7)
        self.store.figure(f"elisa/{self.name}/fig/curve", fig, f"standard curve ({self.name})")
        plt.close(fig)


def _conc_cv(x, p, od_cv_pct):
    """Concentration CV (%) implied by an OD CV at dose x: relative OD error divided
    by the curve's log-log slope there."""
    a, b, c, d = p
    y = four_pl(np.array([x]), *p)[0]
    h = 1e-3
    y1, y2 = four_pl(np.array([x * (1 - h), x * (1 + h)]), *p)
    slope = abs((np.log(abs(y2)) - np.log(abs(y1))) / (np.log(1 + h) - np.log(1 - h))) if y1 > 0 and y2 > 0 else 0
    if slope <= 1e-9 or y <= 0:
        return float("inf")
    return float(od_cv_pct / slope)


def _cv(v):
    v = np.asarray(v, dtype=float)
    v = v[np.isfinite(v)]
    if len(v) < 2 or np.mean(v) == 0:
        return None
    return float(100 * np.std(v, ddof=1) / abs(np.mean(v)))


def _fin(v):
    """A stored number as written (no rounding), None when missing or not finite."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if np.isfinite(f) else None


def _round(v):
    if isinstance(v, float):
        return round(v, 4) if np.isfinite(v) else None
    return v


def read_standards(path):
    """Standards table: CSV or Excel with label and concentration columns."""
    from ..tabular import dataframe
    df = dataframe(path)
    df.columns = [c.strip().lower() for c in df.columns]
    lab = next((c for c in df.columns if c in ("label", "standard", "name", "id")), df.columns[0])
    conc = next((c for c in df.columns if "conc" in c or c in ("value", "amount")), df.columns[1])
    return dict(zip(df[lab].astype(str).str.strip(), df[conc].astype(float)))
