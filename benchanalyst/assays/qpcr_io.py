"""qPCR file formats: RDML and instrument exports, read into one plate structure.

    read_file(path) -> [PlateData]          (an RDML file gives one PlateData per run)

PlateData holds a results table (one row per well x target: well, sample, target, task, ct, detected,
quantity[, fluor]) and, when the file has them, amplification curves, melt curves, the instrument's melt
peaks (Tm) and per-target efficiencies. A file without a results table (a Bio-Rad CFX "Melt Curve
Derivative Results" CSV, say) gives a PlateData with only curves; the session attaches it to the plate
whose file name it shares.

Formats (recognized by content, not by file name):
- RDML 1.0-1.4 (.rdml: a zip holding rdml_data.xml, or plain XML): samples (type unkn/std/ntc/ntp/nac/nrt/pos/
  opt, quantity), targets (type ref/toi, amplificationEfficiency, meltingTemperature), every run's reactions
  (well from the run's pcrFormat; Cq; amplification points adp cyc/fluor; melt points mdp tmp/fluor; excl).
- Thermo Fisher QuantStudio / ViiA 7 / StepOne (.xlsx sheets or .txt sections "[Results]", "[Amplification
  Data]", "[Melt Curve Raw Data]"): Results (Well Position, Sample Name, Target Name, Task, CT/Cт/Cq,
  Quantity, Tm1-Tm3), Amplification Data (Well Position, Cycle, Target Name, Rn, Delta Rn), Melt Curve Raw
  Data (Well Position, Temperature, Fluorescence, Derivative).
- Bio-Rad CFX (.csv or .xlsx): "Quantification Cq Results" (Well, Fluor, Target, Content, Sample, Cq,
  Starting Quantity (SQ)), "Melt Curve Peak Results" (Well, Target, Sample, Melt Temperature, Peak Height;
  one row per peak), "Quantification Amplification Results" (Cycle + one column per well), "Melt Curve
  Derivative Results" / "Melt Curve RFU Results" (Temperature + one column per well).
- Roche LightCycler 480 text export (Include, Color, Pos, Name, Cp, Concentration, Standard, Status).
- Any CSV/TSV with a well column and a Ct/Cq column (the older reader's rule).
"""

import math
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

WELL_RE = re.compile(r"^([A-Pa-p])\s*0*(\d{1,2})$")
UNDETERMINED = {"", "undetermined", "undet", "no ct", "noct", "n/a", "na", "nan", "none", "-", "--", "no cq", "neg"}
ROWS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

# accepted header names (lower case, spaces collapsed) for each field, best first
COLUMNS = {
    "well": ["well position", "well pos", "well", "pos", "position"],
    "sample": ["sample name", "sample", "sample id", "name", "biological set name"],
    "target": ["target name", "target", "detector name", "detector", "gene", "gene name", "assay"],
    "ct": ["ct", "cт", "cq", "c t", "crt", "c(t)", "cp"],
    "task": ["task", "content", "type", "well type", "sample type"],
    "quantity": ["quantity", "starting quantity (sq)", "starting quantity", "sq", "qty", "standard", "concentration"],
    "fluor": ["fluor", "reporter", "dye"],
}
RDML_TASK = {"unkn": "unknown", "std": "standard", "ntc": "ntc", "ntp": "ntc", "nac": "nrt", "nrt": "nrt",
             "pos": "pos", "opt": "opt"}


class FormatError(ValueError):
    pass


@dataclass
class PlateData:
    name: str
    fmt: str
    wells: pd.DataFrame | None = None                       # results table
    amp: dict = field(default_factory=dict)                 # (well, target) -> (cycles, fluorescence)
    melt: dict = field(default_factory=dict)                # (well, target) -> {"temp", "fluor"|None, "deriv"|None}
    peaks: list = field(default_factory=list)               # instrument melt peaks: {well, target, tm, height}
    efficiencies: dict = field(default_factory=dict)        # target -> percent, as stored in the file
    reference_targets: list = field(default_factory=list)   # targets the file marks as reference genes
    sample_info: dict = field(default_factory=dict)         # sample -> {property: value}
    target_tm: dict = field(default_factory=dict)           # target -> expected Tm stored in the file
    units: str = ""                                         # quantity unit stored in the file (cop, ng, ...)
    notes: list = field(default_factory=list)


# ------------------------------------------------------------------ small helpers
def norm_header(h):
    return re.sub(r"\s+", " ", str(h).replace("﻿", "").strip().lower())


def norm_well(w):
    m = WELL_RE.match(str(w).strip())
    return f"{m.group(1).upper()}{int(m.group(2))}" if m else None


def parse_ct(v):
    """Ct value as float, or nan for not detected."""
    if v is None:
        return float("nan")
    s = str(v).strip()
    if s.lower() in UNDETERMINED:
        return float("nan")
    try:
        f = float(s)
    except ValueError:
        return float("nan")
    return f if math.isfinite(f) and f > 0 else float("nan")


def _float(v):
    try:
        f = float(str(v).strip())
    except (TypeError, ValueError):
        return float("nan")
    return f if math.isfinite(f) else float("nan")


def task_of(raw, sample=""):
    """Normalize a task/content/type column: unknown | standard | ntc | nrt | pos."""
    t = str(raw or "").strip().lower()
    if t in RDML_TASK:
        return RDML_TASK[t]
    if t.startswith(("std", "standard")):
        return "standard"
    if t.startswith(("ntc", "no template", "negative control", "neg ctrl", "neg control")) or t == "negative":
        return "ntc"
    if t.startswith(("nrt", "no rt", "-rt", "nac")):
        return "nrt"
    if t.startswith(("pos ctrl", "pos control", "positive")):
        return "pos"
    s = str(sample or "").strip()
    if re.match(r"^(ntc|no[\s_\-]?template([\s_\-]?control)?|h2o|water|nuclease[\s_\-]?free)\b", s, re.I):
        return "ntc"
    if re.match(r"^(nrt|no[\s_\-]?rt|minus[\s_\-]?rt|-rt|rt[\s_\-]?minus)\b", s, re.I):
        return "nrt"
    return "unknown"


def match_columns(header, body=None):
    """{field: column index} for a header row. With body rows, a candidate column that is empty in every row
    is skipped when a later candidate has values (a CFX export with an empty Target and a filled Gene column)."""
    names = [norm_header(h) for h in header]
    out = {}
    for fld, opts in COLUMNS.items():
        cands = [names.index(o) for o in opts if o in names]
        if not cands:
            continue
        pick = cands[0]
        if body is not None and len(cands) > 1:
            for j in cands:
                if any(j < len(r) and str(r[j]).strip() for r in body[:500]):
                    pick = j
                    break
        out[fld] = pick
    if "well" in out and out["well"] == out.get("sample"):
        out.pop("sample")
    return out


# ------------------------------------------------------------------ blocks of a table file
def _blocks(path):
    """[(block name, rows)]: an Excel workbook gives one block per sheet; a text file is split at
    "[Section]" lines (QuantStudio .txt), else one block."""
    path = Path(path)
    from ..tabular import TableError, _text, is_excel, rows
    if is_excel(path) and path.suffix.lower() != ".xls":
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        out = []
        try:
            for ws in wb.worksheets:
                sheet = [[_text(c) for c in r] for r in ws.iter_rows(values_only=True)]
                while sheet and not any(sheet[-1]):
                    sheet.pop()
                if sheet:
                    out.append((ws.title, sheet))
        finally:
            wb.close()
        return out
    try:
        rs = rows(path)
    except TableError as e:
        raise FormatError(str(e)) from e
    out, name, cur = [], path.stem, []
    for r in rs:
        nonempty = [c for c in r if str(c).strip()]
        if len(nonempty) == 1 and re.fullmatch(r"\[.+\]", nonempty[0].strip()):
            if cur:
                out.append((name, cur))
            name, cur = nonempty[0].strip()[1:-1], []
            continue
        cur.append(r)
    if cur:
        out.append((name, cur))
    return out


def _header(rows, need, limit=80):
    """(index, header) of the first row containing every name group in need (each a tuple of options)."""
    for i, r in enumerate(rows[:limit]):
        names = [norm_header(c) for c in r]
        if all(any(o in names for o in grp) for grp in need):
            return i, names
    return None, None


def _col(names, *opts):
    for o in opts:
        if o in names:
            return names.index(o)
    return None


def _results_from_rows(rows, name="results"):
    """The results table in a block (header with a well column and a Ct/Cq/Cp column), or None."""
    hdr_i, cols = None, None
    for i, r in enumerate(rows[:400]):
        c = match_columns(r)
        if "well" in c and "ct" in c:
            body = rows[i + 1:]
            hdr_i, cols = i, match_columns(r, body)
            break
    if hdr_i is None:
        return None, None
    names = [norm_header(h) for h in rows[hdr_i]]
    tm_cols = [j for j, n in enumerate(names) if re.fullmatch(r"tm ?\d", n)]
    recs, peaks = [], []
    for r in rows[hdr_i + 1:]:
        if not any(str(x).strip() for x in r):
            if recs:
                break      # end of the results block (a later block may hold other data)
            continue

        def get(f):
            return r[cols[f]].strip() if f in cols and cols[f] < len(r) else ""
        w = norm_well(get("well"))
        if w is None:
            continue
        ct = parse_ct(get("ct"))
        sample = get("sample")
        rec = {"well": w, "sample": sample, "target": get("target"), "task": task_of(get("task"), sample),
               "ct": ct, "detected": bool(np.isfinite(ct)), "quantity": _float(get("quantity"))}
        if "fluor" in cols:
            rec["fluor"] = get("fluor")
        recs.append(rec)
        for j in tm_cols:
            tm = _float(r[j]) if j < len(r) else float("nan")
            if np.isfinite(tm):
                peaks.append({"well": w, "target": rec["target"], "tm": tm, "height": float("nan"),
                              "rank": int(names[j][-1])})
    if not recs:
        return None, None
    return pd.DataFrame(recs), peaks


def _peak_table(rows):
    """CFX "Melt Curve Peak Results": one row per peak (Well, Target, Melt Temperature, Peak Height)."""
    i, names = _header(rows, [("well",), ("melt temperature", "tm", "melting temperature")])
    if i is None:
        return None
    jw, jt = _col(names, "well"), _col(names, "melt temperature", "melting temperature", "tm")
    jh, jg = _col(names, "peak height", "height"), _col(names, "target", "target name")
    out = []
    for r in rows[i + 1:]:
        w = norm_well(r[jw]) if jw < len(r) else None
        if w is None:
            continue
        tm = _float(r[jt]) if jt < len(r) else float("nan")
        if not np.isfinite(tm) or tm <= 0:
            continue
        out.append({"well": w, "target": r[jg].strip() if jg is not None and jg < len(r) else "", "tm": tm,
                    "height": _float(r[jh]) if jh is not None and jh < len(r) else float("nan")})
    return out


def _long_curves(rows, kind):
    """Long amplification (Well, Cycle, Rn/Delta Rn) or melt (Well, Temperature, Fluorescence/Derivative) data."""
    if kind == "amp":
        i, names = _header(rows, [("well", "well position"), ("cycle", "cycle number"),
                                  ("delta rn", "rn", "fluorescence", "rfu")])
    else:
        i, names = _header(rows, [("well", "well position"), ("temperature",),
                                  ("fluorescence", "derivative", "rfu", "-d(rfu)/dt")])
    if i is None:
        return None
    jw = _col(names, "well position", "well")
    if kind == "amp":
        jx = _col(names, "cycle", "cycle number")
        jy = _col(names, "delta rn", "rn", "fluorescence", "rfu")
        jd = None
    else:
        jx = _col(names, "temperature")
        jy = _col(names, "fluorescence", "rfu")
        jd = _col(names, "derivative", "-d(rfu)/dt")
    jg = _col(names, "target name", "target")
    acc = {}
    for r in rows[i + 1:]:
        if not any(str(c).strip() for c in r):
            if acc:
                break
            continue
        w = norm_well(r[jw]) if jw < len(r) else None
        if w is None:
            continue
        x = _float(r[jx]) if jx < len(r) else float("nan")
        y = _float(r[jy]) if jy is not None and jy < len(r) else float("nan")
        d = _float(r[jd]) if jd is not None and jd < len(r) else float("nan")
        if not np.isfinite(x):
            continue
        key = (w, r[jg].strip() if jg is not None and jg < len(r) else "")
        acc.setdefault(key, []).append((x, y, d))
    out = {}
    for k, pts in acc.items():
        a = np.asarray(pts, float)
        if kind == "amp":
            out[k] = (a[:, 0], a[:, 1])
        else:
            out[k] = {"temp": a[:, 0], "fluor": a[:, 1] if np.isfinite(a[:, 1]).any() else None,
                      "deriv": a[:, 2] if np.isfinite(a[:, 2]).any() else None}
    return out


def _wide_curves(rows, kind, block_name=""):
    """CFX wide tables: a Cycle (or Temperature) column and one column per well."""
    xname = ("cycle",) if kind == "amp" else ("temperature",)
    for i, r in enumerate(rows[:20]):
        names = [norm_header(c) for c in r]
        jx = next((j for j, n in enumerate(names) if n in xname), None)
        if jx is None:
            continue
        wells = {j: norm_well(c) for j, c in enumerate(r) if j != jx and norm_well(c)}
        if len(wells) < 1:
            continue
        cols = {j: [] for j in wells}
        xs = []
        for rr in rows[i + 1:]:
            x = _float(rr[jx]) if jx < len(rr) else float("nan")
            if not np.isfinite(x):
                if xs:
                    break
                continue
            xs.append(x)
            for j in wells:
                cols[j].append(_float(rr[j]) if j < len(rr) else float("nan"))
        if not xs:
            return None
        x = np.asarray(xs)
        out = {}
        deriv = kind == "melt" and ("deriv" in block_name.lower() or "d(rfu)" in block_name.lower())
        for j, w in wells.items():
            y = np.asarray(cols[j], float)
            if not np.isfinite(y).any():
                continue
            if kind == "amp":
                out[(w, "")] = (x, y)
            else:
                out[(w, "")] = {"temp": x, "fluor": None if deriv else y, "deriv": y if deriv else None}
        return out
    return None


def _lightcycler(rows):
    """Roche LightCycler 480 "Abs Quant/Fit Points" text export: Include, Color, Pos, Name, Cp, Concentration,
    Standard, Status (a first line 'Experiment: ... Selected Filter: ...')."""
    i, names = _header(rows, [("pos",), ("cp",)], limit=10)
    if i is None:
        return None
    df, _ = _results_from_rows(rows[i:])
    if df is None:
        return None
    js = _col(names, "standard")
    if js is not None:
        stds = []
        for r in rows[i + 1:]:
            w = norm_well(r[_col(names, "pos")]) if _col(names, "pos") < len(r) else None
            if w is not None:
                stds.append(_float(r[js]) if js < len(r) else float("nan"))
        if len(stds) == len(df):
            df["quantity"] = stds
            df.loc[np.isfinite(df["quantity"]) & (df["quantity"] > 0), "task"] = "standard"
    first = " ".join(rows[0]) if rows else ""
    m = re.search(r"Selected Filter:\s*([^\s]+(?:\s*\(\d+-\d+\))?)", first)
    if (df["target"] == "").all() and m:
        df["target"] = m.group(1).strip()
    return df


# ------------------------------------------------------------------ table files
def read_table_file(path):
    """Instrument exports (CSV/TSV/TXT/XLSX). Returns one PlateData (wells may be None for a curves-only file)."""
    path = Path(path)
    pd_ = PlateData(name=path.stem, fmt="table")
    for name, rows in _blocks(path):
        lname = name.lower()
        if not rows:
            continue
        lc = None
        if rows and rows[0] and str(rows[0][0]).startswith("Experiment:"):
            lc = _lightcycler(rows)
        if lc is not None and pd_.wells is None:
            pd_.wells, pd_.fmt = lc, "lightcycler480"
            continue
        peaks = _peak_table(rows) if ("peak" in lname or "melt" in lname or _header(rows, [("melt temperature",)])[0]
                                      is not None) else None
        if peaks:
            pd_.peaks.extend(peaks)
            pd_.fmt = "biorad_cfx" if pd_.fmt == "table" else pd_.fmt
            continue
        res, tm_peaks = _results_from_rows(rows)
        if res is not None and pd_.wells is None:
            pd_.wells = res
            if tm_peaks:
                pd_.peaks.extend(tm_peaks)
            names = {norm_header(c) for r in rows[:60] for c in r}
            pd_.fmt = ("biorad_cfx" if "content" in names or "starting quantity (sq)" in names
                       else "quantstudio" if {"well position", "target name"} & names else "table")
            continue
        amp = _long_curves(rows, "amp")
        if amp:
            pd_.amp.update(amp)
            continue
        melt = _long_curves(rows, "melt")
        if melt:
            pd_.melt.update(melt)
            continue
        kind = "melt" if ("melt" in lname or "temperature" in {norm_header(c) for r in rows[:20] for c in r}) else "amp"
        wide = _wide_curves(rows, kind, name + " " + path.name)
        if wide:
            (pd_.melt if kind == "melt" else pd_.amp).update(wide)
            pd_.fmt = "biorad_cfx" if pd_.fmt == "table" else pd_.fmt
    if pd_.wells is None and not (pd_.amp or pd_.melt or pd_.peaks):
        raise FormatError(f"{path.name}: no results table (well and Ct/Cq columns), amplification, melt or peak data")
    return pd_


# ------------------------------------------------------------------ RDML
def _strip_ns(root):
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    return root


def _txt(el, tag, default=""):
    if el is None:
        return default
    c = el.find(tag)
    return c.text.strip() if c is not None and c.text is not None else default


def rdml_xml(path):
    path = Path(path)
    if zipfile.is_zipfile(path):
        z = zipfile.ZipFile(path)
        names = z.namelist()
        name = "rdml_data.xml" if "rdml_data.xml" in names else next((n for n in names if n.endswith(".xml")
                                                                       and "manifest" not in n), None)
        if name is None:
            raise FormatError(f"{path.name}: zip without an RDML xml file")
        return z.read(name)
    return path.read_bytes()


def is_rdml(path):
    path = Path(path)
    if path.suffix.lower() == ".rdml":
        return True
    if path.suffix.lower() == ".xml":
        try:
            return b"<rdml" in path.read_bytes()[:2000]
        except OSError:
            return False
    return False


def _react_well(rid, fmt):
    rid = str(rid).strip()
    w = norm_well(rid)
    if w:
        return w
    rows_n, cols_n, row_lab = fmt
    if rid.isdigit() and cols_n:
        i = int(rid) - 1
        r, c = divmod(i, cols_n)
        if row_lab.upper().startswith("A") and r < len(ROWS):
            return f"{ROWS[r]}{c + 1}"
        return f"{r + 1}-{c + 1}"
    return rid


def read_rdml(path):
    """An RDML file (v1.0-1.4) as one PlateData per run."""
    path = Path(path)
    try:
        root = _strip_ns(ET.fromstring(rdml_xml(path)))
    except ET.ParseError as e:
        raise FormatError(f"{path.name}: not valid RDML XML ({e})") from e
    if root.tag != "rdml":
        raise FormatError(f"{path.name}: the XML root is <{root.tag}>, not <rdml>")
    version = root.get("version", "")
    samples, sample_q, sample_unit, info = {}, {}, {}, {}
    for s in root.findall("sample"):
        sid = s.get("id")
        types = s.findall("type")
        samples[sid] = {}
        for t in types:                                        # 1.3+: <type targetId="...">std</type>
            samples[sid][t.get("targetId") or ""] = (t.text or "unkn").strip()
        if not types:
            samples[sid][""] = "unkn"
        for q in s.findall("quantity"):
            v = _float(_txt(q, "value"))
            if np.isfinite(v):
                sample_q.setdefault(sid, {})[q.get("targetId") or ""] = v
                sample_unit[sid] = _txt(q, "unit")
        ann = {_txt(a, "property"): _txt(a, "value") for a in s.findall("annotation")}
        if ann:
            info[sid] = ann
    targets, ref_t, tms = {}, [], {}
    for t in root.findall("target"):
        tid = t.get("id")
        targets[tid] = _txt(t, "type", "toi")
        if targets[tid] == "ref":
            ref_t.append(tid)
        e = _float(_txt(t, "amplificationEfficiency"))
        if np.isfinite(e) and e > 0:
            from .qpcr import efficiency_pct
            targets[tid + "\0eff"] = efficiency_pct(e)
        tm = _float(_txt(t, "meltingTemperature"))
        if np.isfinite(tm) and tm > 0:
            tms[tid] = tm
    effs = {k[:-4]: v for k, v in targets.items() if k.endswith("\0eff")}
    plates = []
    runs = [(exp.get("id", ""), run) for exp in root.findall("experiment") for run in exp.findall("run")]
    for exp_id, run in runs:
        pf = run.find("pcrFormat")
        rows_n = int(_float(_txt(pf, "rows"))) if pf is not None and np.isfinite(_float(_txt(pf, "rows"))) else 0
        cols_n = int(_float(_txt(pf, "columns"))) if pf is not None and np.isfinite(_float(_txt(pf, "columns"))) else 0
        fmt = (rows_n, cols_n, _txt(pf, "rowLabel", "ABC"))
        recs, amp, melt = [], {}, {}
        for react in run.findall("react"):
            well = _react_well(react.get("id"), fmt)
            se = react.find("sample")
            sid = se.get("id") if se is not None else ""
            for d in react.findall("data"):
                te = d.find("tar")
                tar = te.get("id") if te is not None else ""
                cq = parse_ct(_txt(d, "cq"))
                typ = samples.get(sid, {}).get(tar) or samples.get(sid, {}).get("") or "unkn"
                q = _float(_txt(d.find("quantity"), "value")) if d.find("quantity") is not None else float("nan")
                if not np.isfinite(q):
                    sq = sample_q.get(sid, {})
                    q = sq.get(tar, sq.get("", float("nan")))
                excl = _txt(d, "excl")
                recs.append({"well": well, "sample": sid, "target": tar, "task": task_of(typ, sid), "ct": cq,
                             "detected": bool(np.isfinite(cq)), "quantity": q, "file_excluded": excl})
                ad = [(_float(_txt(p, "cyc")), _float(_txt(p, "fluor"))) for p in d.findall("adp")]
                if ad:
                    a = np.asarray(ad, float)
                    amp[(well, tar)] = (a[:, 0], a[:, 1])
                    # instruments write the last cycle (StepOne: 40.0) for "no Cq": not detected
                    if np.isfinite(cq) and cq >= np.nanmax(a[:, 0]):
                        recs[-1].update(ct=float("nan"), detected=False)
                md = [(_float(_txt(p, "tmp")), _float(_txt(p, "fluor"))) for p in d.findall("mdp")]
                if md:
                    a = np.asarray(md, float)
                    melt[(well, tar)] = {"temp": a[:, 0], "fluor": a[:, 1], "deriv": None}
        wells = pd.DataFrame(recs) if recs else None
        name = run.get("id") or exp_id or path.stem
        units = next(iter(sample_unit.values()), "")
        pdat = PlateData(name=name, fmt=f"rdml {version}", wells=wells, amp=amp, melt=melt, efficiencies=effs,
                         reference_targets=ref_t, sample_info=info, target_tm=tms, units=units)
        if wells is not None and "file_excluded" in wells and (wells.file_excluded != "").any():
            pdat.notes.append(f"{int((wells.file_excluded != '').sum())} reaction(s) marked excluded in the file")
        plates.append(pdat)
    if not plates or all(p.wells is None for p in plates):
        raise FormatError(f"{path.name}: RDML file without reactions")
    return [p for p in plates if p.wells is not None]


def read_file(path):
    """Every plate in a file: [PlateData]."""
    path = Path(path)
    if is_rdml(path):
        return read_rdml(path)
    return [read_table_file(path)]
