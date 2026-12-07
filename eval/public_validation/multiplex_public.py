"""Public-data validation of the multiplex immunoassay module (assays/multiplex.py), without the model.

Data (downloaded by hand to ~/Code/cs2680-scratch/public-multiplex/, see SOURCES.md there; override with MX_PUBLIC):
- real Luminex xPONENT output CSVs whose Result block holds xPONENT's own concentrations: the drLumi paper's plate
  (PLOS ONE 2017, S1 file; xPONENT 3.1, 30-plex), 32 CDC shinyMBA plates (xPONENT 4.2, FlexMAP 3D), 4 MAGPIX plates
  from spakowiczlab/bewell (xPONENT 4.3) and 4 xPONENT test files of SQA-Quantist (50-plex);
- Bio-Plex Manager exports from LabKey's test data (per-analyte sheets with Obs Conc);
- nCal's QIL3 standards (expected concentration, FI, bead count): standard recovery only;
- beadplexr's LEGENDplex data (K3 human growth factor 13-plex, standards C0-C7 in duplicate and one sample, as event
  tables) with beadplexr's own per-bead MFIs.

Checks:
1. reading: every file parsed, standards and their expected concentrations found, blank wells found;
2. the numbers xPONENT used: our background subtraction (Median minus the mean of the blank wells) against the file's
   Net MFI block, and xPONENT's Result recomputed from our net MFI, our dilution and xPONENT's own 5PL coefficients
   (an exact match means the reader reads what the vendor software read);
3. our analysis (our own fit, our range rule) against the vendor's concentrations: ratio on samples where both give a
   number, and how the statuses cross (vendor number or censored vs our in range, <LLOQ, >ULOQ, refused);
4. our back-calculated standard recovery;
5. LEGENDplex: our bead classification's reporter medians against beadplexr's per-bead MFIs, and standard recovery.

    PYTHONPATH=project python project/eval/public_validation/multiplex_public.py
Writes results/multiplex_public.json and results/multiplex_public_files.csv (summaries only).
"""

import json
import math
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import multiplex as M  # noqa: E402

SRC = Path(os.environ.get("MX_PUBLIC", Path.home() / "Code" / "cs2680-scratch" / "public-multiplex"))
RESULTS = HERE / "results"


# ------------------------------------------------------------------ an independent reading of the vendor's blocks
def blocks(path):
    from benchanalyst.tabular import rows
    out, cur = {}, None
    for r in rows(path):
        r = [c.strip().strip('"').strip() for c in r]
        if not any(r):
            cur = None
            continue
        if r[0].lower().rstrip(":") == "datatype":
            cur = r[1]
            out[cur] = []
            continue
        if cur is not None:
            out[cur].append(r)
    return out


def per_well(bl, name):
    rs = bl.get(name) or []
    if not rs or rs[0][0].lower() != "location":
        return {}
    hdr = rs[0]
    out = {}
    for r in rs[1:]:
        m = M.LOC_RE.match(r[0])
        if m:
            w = f"{m.group(2).upper()}{int(m.group(3))}"
            out[w] = {h: (r[j] if j < len(r) else "") for j, h in enumerate(hdr)}
    return out


def coefficients(bl):
    rs = bl.get("Analysis Coefficients") or []
    hdr = next((r for r in rs if r and r[0].lower().rstrip(":") == "analyte"), None)
    if not hdr:
        return {}
    co = {}
    for r in rs:
        if r[0].lower().startswith("coefficient"):
            k = r[0].split()[-1].upper()
            for j, a in enumerate(hdr):
                if j and a:
                    co.setdefault(a, {})[k] = M._num(r[j] if j < len(r) else "")
    return co


def vendor_inverse(c, net):
    """xPONENT: Net MFI = A + (B - A) / (1 + (x/C)^D)^F, solved for x."""
    A, B, C, D, F = (c.get(k, np.nan) for k in "ABCDF")
    with np.errstate(all="ignore"):
        r = np.power((B - A) / (net - A), 1.0 / F) - 1.0
        return C * np.power(r, 1.0 / D)


def vendor_status(cz, vc, dil, stds):
    """The vendor's answer for a sample's wells: 'number' (inside its standards), 'number, below/above the standards'
    (the vendor extrapolated), '<' / '>' (censored), 'mixed' (one well censored, another a number: a failed well)."""
    if cz and all(c == "number" for c in cz):
        x = float(np.mean(vc)) / (dil or 1.0)
        if stds and x < min(stds):
            return "number, below the standards"
        if stds and x > max(stds):
            return "number, above the standards"
        return "number"
    if "number" in cz and ("<" in cz or ">" in cz):
        return "mixed"
    return "<" if "<" in cz else (">" if ">" in cz else "none")


def censor(text):
    t = str(text).strip()
    if t.startswith("<"):
        return "<"
    if t.startswith(">"):
        return ">"
    return "number" if np.isfinite(M._num(t)) else "none"


# ------------------------------------------------------------------ xPONENT
XPONENT = {"drLumi (PLOS ONE S1)": ["plos-drlumi-s1/pone.0187901.s001.csv"],
           "CDC shinyMBA": [f"cdc-shinymba/xponent/plate {i}.csv" for i in range(1, 33)],
           "bewell (MAGPIX)": ["bewell-spakowicz/data/raw/cytokines/13-2_20211209_173456.csv",
                               "bewell-spakowicz/data/raw/cytokines/New Batch 3_20211207_210206.csv",
                               "bewell-spakowicz/data/raw/cytokines/Spakowicz_12_20211221_191508.csv",
                               "bewell-spakowicz/data/raw/cytokines/Spakowicz CRP_20220329_170324.csv"],
           "SQA-Quantist tests": [f"sqa-quantist-testdata/Test_Data/SampleQuantistFiles/{n}" for n in
                                  ("PM8800.csv", "MAGPIX data.csv", "Standard-Control-Unknown_Xponent.csv",
                                   "ss spiked linearity hep-EDTA.csv")]}


def analyse(path, model, tmp):
    s = M.MultiplexSession(ArtifactStore(tmp), resolve=lambda n: path.parent / n)
    s.figures = False
    s.load([path.name])
    s.analyze(model=model)
    return s


def xponent_file(src, rel, tmp):
    path = SRC / rel
    bl = blocks(path)
    co = coefficients(bl)
    net_file = per_well(bl, "Net MFI")
    res_file = per_well(bl, "Result")
    s = analyse(path, "auto", Path(tmp) / "auto")
    s5 = analyse(path, "5pl", Path(tmp) / "5pl")
    p = next(iter(s.plates.values()))
    df = p.df
    row = {"source": src, "file": rel.split("/")[-1], "analytes": len(p.analytes), "wells": int(df.well.nunique()),
           "blank_wells": int(df[df.kind == "blank"].well.nunique()),
           "standard_levels": int(df[df.kind == "standard"]["sample"].nunique()),
           "samples": int(df[df.kind == "sample"]["sample"].nunique())}
    # 2. the numbers xPONENT used
    net_ok = net_n = res_ok = res_n = 0
    for a in p.analytes:
        d = df[df.analyte == a]
        bl_ = d[d.kind == "blank"]["mfi"]
        blank = float(bl_.mean()) if len(bl_) else 0.0
        for _, r in d.iterrows():
            ours = r["mfi"] - blank
            f = M._num(net_file.get(r["well"], {}).get(a, ""))
            if np.isfinite(f) and np.isfinite(ours):
                net_n += 1
                net_ok += abs(ours - f) <= max(0.51, 1e-4 * abs(f))
            v = M._num(res_file.get(r["well"], {}).get(a, ""))
            if a in co and np.isfinite(v) and v > 0:
                x = float(vendor_inverse(co[a], np.array(f if np.isfinite(f) else ours))) * r["dilution"]
                res_n += 1
                res_ok += np.isfinite(x) and abs(x / v - 1) <= 1e-3
    row.update(net_mfi_match=net_ok, net_mfi_n=net_n, vendor_result_recomputed=res_ok, vendor_result_n=res_n)
    # 3. our analysis against the vendor's concentrations (samples only)
    pairs = {"auto": [], "5pl": []}
    cross = {}
    for key, sess in (("auto", s), ("5pl", s5)):
        for a, o in next(iter(sess.results.values())).items():
            stds = [r["conc"] for r in o["levels"]]
            for r in o["samples"]:
                if r["kind"] != "sample":
                    continue
                wells = r["wells"].split(";")
                vt = [res_file.get(w, {}).get(a, "") for w in wells]
                cz = [censor(t) for t in vt]
                vc = [M._num(t) for t in vt]
                vstat = vendor_status(cz, vc, r["dilution"], stds)
                if key == "auto":
                    cross[(vstat, r["status"])] = cross.get((vstat, r["status"]), 0) + 1
                if vstat.startswith("number") and r["status"] == "ok":
                    pairs[key].append(r["conc"] / float(np.mean(vc)))
    for key, q in pairs.items():
        q = np.array(q)
        row[f"{key}_pairs"] = len(q)
        row[f"{key}_median_ratio"] = round(float(np.median(q)), 4) if len(q) else None
        row[f"{key}_within_10pct"] = round(float(np.mean(np.abs(q - 1) <= 0.10)), 3) if len(q) else None
        row[f"{key}_within_20pct"] = round(float(np.mean(np.abs(q - 1) <= 0.20)), 3) if len(q) else None
    row["cross"] = {f"{a}|{b}": n for (a, b), n in sorted(cross.items())}
    res = next(iter(s.results.values()))
    row["analytes_quantified"] = sum(o["status"] == "quantified" for o in res.values())
    row["analytes_refused"] = sorted(a for a, o in res.items() if o["status"] == "refused")
    rec = [r["recovery_pct"] for o in res.values() if o["status"] == "quantified" for r in o["levels"]
           if np.isfinite(r.get("recovery_pct", np.nan))]
    row["standards_recovery_70_130"] = round(float(np.mean([(70 <= x <= 130) for x in rec])), 3) if rec else None
    inr = [r for o in res.values() if o["status"] == "quantified" for r in o["levels"] if r.get("in_range")]
    row["standards_in_range"] = len(inr)
    row["standards_fitted"] = sum(len(o["levels"]) for o in res.values() if o["status"] == "quantified")
    row["findings"] = sorted({f.code.split(".")[1] for f in s.findings})
    return row


# ------------------------------------------------------------------ Bio-Plex
BIOPLEX = ["labkey-bioplex/luminex/test/sampledata/luminex/plate 1_IgA-Biot (Standard2).xlsx",
           "labkey-bioplex/luminex/test/sampledata/luminex/pnLINCO20070302A.xlsx"]


def bioplex_file(rel, tmp):
    path = SRC / rel
    s = analyse(path, "auto", Path(tmp) / "bp")
    p = next(iter(s.plates.values()))
    vend = {(r["analyte"], r["well"]): str(r["vendor_text"]) for _, r in p.df.iterrows()}
    q, cross = [], {}
    for a, o in next(iter(s.results.values())).items():
        for r in o["samples"]:
            if r["kind"] != "sample":
                continue
            vt = [vend.get((a, w), "") for w in r["wells"].split(";")]
            cz = ["<" if t.upper().startswith("OOR <") else ">" if t.upper().startswith("OOR >") else
                  "extrapolated" if t.startswith("*") else ("number" if np.isfinite(M._num(t)) else "none") for t in vt]
            vstat = "number" if cz and all(c == "number" for c in cz) else (
                "mixed" if "number" in cz and ("<" in cz or ">" in cz) else
                next((c for c in ("<", ">", "extrapolated") if c in cz), "none"))
            cross[(vstat, r["status"])] = cross.get((vstat, r["status"]), 0) + 1
            if vstat == "number" and r["status"] == "ok":
                q.append(r["conc"] / float(np.mean([M._num(t) for t in vt])))
    q = np.array(q)
    res = next(iter(s.results.values()))
    return {"file": rel.split("/")[-1], "analytes": len(p.analytes), "quantified": sum(o["status"] == "quantified"
                                                                                       for o in res.values()),
            "pairs": len(q), "median_ratio": round(float(np.median(q)), 4) if len(q) else None,
            "within_10pct": round(float(np.mean(np.abs(q - 1) <= 0.1)), 3) if len(q) else None,
            "within_20pct": round(float(np.mean(np.abs(q - 1) <= 0.2)), 3) if len(q) else None,
            "cross": {f"{a}|{b}": n for (a, b), n in sorted(cross.items())},
            "models": sorted({o.get("model") or "-" for o in res.values()})}


# ------------------------------------------------------------------ nCal QIL3 (standards only)
def ncal(tmp):
    """nCal's IL3 standards: one standard series per assay run (assay_id), read as one plate each."""
    path = SRC / "ncal-cran-archive/exported_csv/dat.QIL3.csv"
    s = analyse(path, "auto", Path(tmp) / "ncal")
    runs = {}
    for pn, res in s.results.items():
        o = next(iter(res.values()))
        runs[pn] = {"levels": len(o["levels"]), "status": o["status"], "model": o.get("model"),
                    "lloq": o.get("lloq"), "uloq": o.get("uloq"),
                    "recovery_pct": [round(r["recovery_pct"], 1) if np.isfinite(r.get("recovery_pct", np.nan)) else None
                                     for r in o["levels"]],
                    "standards_in_range": sum(bool(r.get("in_range")) for r in o["levels"])}
    rec = [x for r in runs.values() for x in r["recovery_pct"] if x is not None]
    return {"runs": len(runs), "quantified": sum(r["status"] == "quantified" for r in runs.values()),
            "standards_recovery_70_130": round(float(np.mean([(70 <= x <= 130) for x in rec])), 3) if rec else None,
            "standards_in_range": f"{sum(r['standards_in_range'] for r in runs.values())}/"
                                  f"{sum(r['levels'] for r in runs.values())}",
            "bead_count_wells": int(sum(p.df["count"].notna().sum() for p in s.plates.values())),
            "findings": sorted({f.code for f in s.findings}), "per_run": runs}


# ------------------------------------------------------------------ LEGENDplex (beadplexr)
def _panel_from_yml(path):
    """bead ID -> analyte name and bead ID -> top standard concentration from a beadplexr panel YAML (plain text)."""
    panel, conc, cur = {}, {}, None
    for line in Path(path).read_text().splitlines():
        s = line.strip()
        import re
        m = re.match(r"^([AB]\d+):\s*$", s)
        if m:
            cur = m.group(1)
            continue
        if cur and s.startswith("name:"):
            panel[cur] = s.split(":", 1)[1].strip().strip("'\"")
        if cur and s.startswith("concentration:"):
            conc[cur] = M._num(s.split(":", 1)[1])
    return panel, conc


def legendplex(tmp):
    import flowio
    d = SRC / "beadplexr/exported_csv/lplex"
    yml = SRC / "beadplexr/beadplexr/inst/resources/legendplex_human_growth_factor_panel_13-plex.yml"
    panel, top = _panel_from_yml(yml)
    out_dir = Path(tmp) / "lp_fcs"
    out_dir.mkdir()
    files = []
    for f in sorted(d.glob("*.csv")):
        ev = pd.read_csv(f)
        stem = f.name.replace("lplex__", "").replace(".fcs.csv", "")
        x = ev[["FSC-A", "SSC-A", "FL6-H", "FL2-H"]].to_numpy(np.float32)
        with open(out_dir / f"{stem}.fcs", "wb") as fh:
            flowio.create_fcs(fh, x.flatten().tolist(), channel_names=["FSC-A", "SSC-A", "FL6-H", "FL2-H"],
                              opt_channel_names=["", "", "APC", "PE"])
        files.append(f"{stem}.fcs")
    layout = {Path(f).stem: Path(f).stem.split("-")[1] if Path(f).stem.split("-")[1].startswith(("C", "S")) else
              Path(f).stem for f in files}
    plates = M.read_legendplex([out_dir / f for f in files], panel, layout=layout,
                               channels={"fsc": "FSC-A", "ssc": "SSC-A", "classify": "FL6-H", "reporter": "FL2-H"})
    df = plates[0].df
    ref = pd.read_csv(SRC / "beadplexr/exported_csv/analyte_mfi/rds.csv")
    by_name = {v: k for k, v in panel.items()}
    q = []
    for _, r in ref.iterrows():
        a = panel.get(r["Analyte ID"])
        mine = df[(df.well == r["Sample"]) & (df.analyte == a)]["mfi"]
        if len(mine) and np.isfinite(mine.iloc[0]):
            q.append(mine.iloc[0] / r["FL2-H"])
    q = np.array(q)
    # standard recovery: C7 = top, 4-fold down to C1, C0 = zero (beadplexr's panel file and the kit insert). The
    # reporter values in beadplexr's data are on a compressed scale (C0 median 7.2, C7 13.4): curves are fitted on the
    # values as given, and again after 2^value (assuming log2, which gives plausible PE MFIs); the medians compared
    # above do not depend on the scale (a monotone transform keeps the median)
    std = {a: {f"C{7 - i}": top[b] / 4 ** i for i in range(7)} for b, a in panel.items()}
    for a in std:
        std[a]["C0"] = 0.0
    del by_name
    out = {"files": len(files), "bead_ids": len(panel), "pairs_vs_beadplexr": len(q),
           "median_ratio_to_beadplexr": round(float(np.median(q)), 4) if len(q) else None,
           "within_5pct": round(float(np.mean(np.abs(q - 1) <= 0.05)), 3) if len(q) else None,
           "within_10pct": round(float(np.mean(np.abs(q - 1) <= 0.10)), 3) if len(q) else None,
           "worst": [round(float(q.min()), 3), round(float(q.max()), 3)] if len(q) else None,
           "beads_per_id_median": float(df["count"].median())}
    for scale in ("as_given", "log2_back_transformed"):
        d2 = Path(tmp) / f"lp_{scale}"
        d2.mkdir()
        for f in files:
            src = d / f"lplex__{Path(f).stem}.fcs.csv"
            ev = pd.read_csv(src)[["FSC-A", "SSC-A", "FL6-H", "FL2-H"]]
            if scale != "as_given":
                ev[["FL6-H", "FL2-H"]] = np.power(2.0, ev[["FL6-H", "FL2-H"]])
            with open(d2 / f, "wb") as fh:
                flowio.create_fcs(fh, ev.to_numpy(np.float32).flatten().tolist(),
                                  channel_names=["FSC-A", "SSC-A", "FL6-H", "FL2-H"], opt_channel_names=["", "", "APC", "PE"])
        s = M.MultiplexSession(ArtifactStore(Path(tmp) / f"lp_run_{scale}"), resolve=lambda n, d2=d2: d2 / n)
        s.figures = False
        s.load(files, panel=panel, layout=layout, standards=std,
               channels={"fsc": "FSC-A", "ssc": "SSC-A", "classify": "FL6-H", "reporter": "FL2-H"})
        s.analyze()
        res = next(iter(s.results.values()))
        rec = [r["recovery_pct"] for o in res.values() if o.get("params") is not None for r in o["levels"]
               if np.isfinite(r.get("recovery_pct", np.nan))]
        out[scale] = {"analytes_quantified": sum(o["status"] == "quantified" for o in res.values()),
                      "refused": sorted(a for a, o in res.items() if o["status"] != "quantified"),
                      "models": sorted({o.get("model") or "-" for o in res.values()}),
                      "standards_recovery_70_130": round(float(np.mean([(70 <= x <= 130) for x in rec])), 3) if rec else None,
                      "standards_in_range": sum(bool(r.get("in_range")) for o in res.values() for r in o["levels"]),
                      "standards": sum(len(o["levels"]) for o in res.values()),
                      "sample_S1_in_range": sum(1 for o in res.values() for r in o["samples"] if r["status"] == "ok")}
    return out


def main():
    RESULTS.mkdir(exist_ok=True)
    rows, summary = [], {}
    with tempfile.TemporaryDirectory() as tmp:
        for src, rels in XPONENT.items():
            for k, rel in enumerate(rels):
                try:
                    rows.append(xponent_file(src, rel, Path(tmp) / f"{len(rows)}"))
                except Exception as e:  # noqa: BLE001 - a file that fails is counted, not hidden
                    rows.append({"source": src, "file": rel.split("/")[-1], "error": f"{type(e).__name__}: {e}"[:300]})
                print(rows[-1].get("file"), rows[-1].get("error") or (rows[-1]["auto_pairs"], rows[-1]["auto_median_ratio"],
                                                                     rows[-1]["auto_within_20pct"]), flush=True)
        summary["bioplex"] = [bioplex_file(rel, tmp) for rel in BIOPLEX]
        summary["ncal_qil3"] = ncal(tmp)
        summary["legendplex_beadplexr"] = legendplex(tmp)
    ok = [r for r in rows if "error" not in r]
    agg = {}
    for src in XPONENT:
        rs = [r for r in ok if r["source"] == src]
        if not rs:
            continue
        cross = {}
        for r in rs:
            for k, v in r["cross"].items():
                cross[k] = cross.get(k, 0) + v
        agg[src] = {"files": len(rs), "failed": sum(1 for r in rows if r["source"] == src and "error" in r),
                    "net_mfi_match": f"{sum(r['net_mfi_match'] for r in rs)}/{sum(r['net_mfi_n'] for r in rs)}",
                    "vendor_result_recomputed": f"{sum(r['vendor_result_recomputed'] for r in rs)}/"
                                                f"{sum(r['vendor_result_n'] for r in rs)}",
                    "analytes": sum(r["analytes"] for r in rs),
                    "analytes_quantified": sum(r["analytes_quantified"] for r in rs)}
        for key in ("auto", "5pl"):
            n = sum(r[f"{key}_pairs"] for r in rs)
            w20 = sum(r[f"{key}_pairs"] * (r[f"{key}_within_20pct"] or 0) for r in rs)
            w10 = sum(r[f"{key}_pairs"] * (r[f"{key}_within_10pct"] or 0) for r in rs)
            agg[src][f"{key}_pairs"] = n
            agg[src][f"{key}_within_10pct"] = round(w10 / n, 3) if n else None
            agg[src][f"{key}_within_20pct"] = round(w20 / n, 3) if n else None
            meds = [r[f"{key}_median_ratio"] for r in rs if r[f"{key}_median_ratio"]]
            agg[src][f"{key}_median_of_file_median_ratios"] = round(float(np.median(meds)), 4) if meds else None
        agg[src]["status_cross_auto"] = cross
        fitted = sum(r["standards_fitted"] for r in rs)
        agg[src]["standards_in_range"] = f"{sum(r['standards_in_range'] for r in rs)}/{fitted}"
    summary["xponent"] = agg
    flat = pd.DataFrame([{k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in r.items()} for r in rows])
    flat.to_csv(RESULTS / "multiplex_public_files.csv", index=False)
    (RESULTS / "multiplex_public.json").write_text(json.dumps(summary, indent=1, default=str))
    print(json.dumps(summary, indent=1, default=str))


if __name__ == "__main__":
    main()
