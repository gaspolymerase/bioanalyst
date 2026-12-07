"""Plate-reader module on GDSC2 raw screening plates, IC50s compared with the published GDSC2 fits.

Source: Genomics of Drug Sensitivity in Cancer (Wellcome Sanger Institute), release 8.5 (27 Oct 2023):
  GDSC2_public_raw_data_27Oct23.csv.zip  raw CellTiter-Glo luminescence per well, 1536-well plates
  GDSC2_fitted_dose_response_27Oct23.xlsx  the published per cell line x drug fits (LN_IC50, natural
                                           log of the IC50 in uM; MIN_CONC, MAX_CONC)
  https://cog.sanger.ac.uk/cancerrxgene/GDSC_release8.5/ ; description: GDSC_Raw_Data_Description.pdf.
  Terms: GDSC data are free for academic/research use (cancerrxgene.org; Yang et al. NAR 2013,
  Iorio et al. Cell 2016). Published IC50s come from a non-linear mixed-effects model across cell lines
  (Vis et al., Pharmacogenomics 2016), not from per-plate 4PL fits, and may be extrapolated beyond
  the highest dose.

Conversion (values never changed): each plate (SCAN_ID) becomes two files the module reads:
  <scan>_reads.csv   long table: well, luminescence (INTENSITY), well names from POSITION (row-wise,
                     48 columns: position 1 = A1, 49 = B1, ... rows A-Z, AA-AF);
  <scan>_map.csv     long table: well, role, name, conc. Roles from the GDSC tags: B -> blank,
                     NC-1 (DMSO) -> vehicle, library/reference drug wells (L*-D*-S, R*-D*-S) -> compound
                     named D<DRUG_ID> at CONC uM; NC-0 (untreated), PC-* and SC wells -> sample (kept out of
                     the normalization, as in GDSC's own: viability = (I - blank) / (DMSO - blank));
                     UN-USED wells are left out; a DMSO back-fill tag sharing a well with a drug is dropped.
Parameters fixed before comparing: inhibition, constrain auto (module default), units uM, outliers rout (default;
proposed only, nothing excluded); both IC50 definitions come from one run (relative = 4PL midpoint, absolute = 50%
viability, which is what GDSC reports) and are compared separately; plates whose
every drug was compared are the first N scans in the file (no selection by result).

Usage: PYTHONPATH=. python eval/public_validation/platereader_gdsc.py [N_SCANS]
"""

import csv
import io
import math
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import assay_dir, converted_dir, fetch, findings_list, save, task_sheet  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import platereader as pr  # noqa: E402

BASE = "https://cog.sanger.ac.uk/cancerrxgene/GDSC_release8.5/"
RAW = "GDSC2_public_raw_data_27Oct23.csv.zip"
FIT = "GDSC2_fitted_dose_response_27Oct23.xlsx"


def well_name(pos):
    r, c = divmod(int(pos) - 1, 48)
    return f"{pr.ROW_LABELS[r]}{c + 1}"


def first_scans(zpath, n, out_csv):
    if out_csv.exists():
        return pd.read_csv(out_csv)
    z = zipfile.ZipFile(zpath)
    rd = csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]), encoding="utf-8"))
    hdr = next(rd)
    seen, rows = [], []
    for r in rd:
        if r[2] not in seen:
            if len(seen) == n:
                break
            seen.append(r[2])
        rows.append(r)
    df = pd.DataFrame(rows, columns=hdr)
    df.to_csv(out_csv, index=False)
    return pd.read_csv(out_csv)


def convert(p, out):
    """One scan -> reads + map files. Returns their names and the plate's cell line / COSMIC id."""
    scan = int(p.SCAN_ID.iloc[0])
    reads, layout = {}, {}
    for r in p.itertuples():
        w = well_name(r.POSITION)
        reads[w] = r.INTENSITY
        tag = str(r.TAG)
        if tag == "UN-USED" or (tag == "DMSO" and w in layout):
            continue
        if tag.startswith(("L", "R")) and "-D" in tag:
            layout[w] = ("compound", f"D{int(r.DRUG_ID)}", r.CONC)
        elif tag == "B":
            layout[w] = ("blank", "blank", "")
        elif tag == "NC-1":
            layout[w] = ("vehicle", "DMSO", "")
        elif w not in layout:
            layout[w] = ("sample", tag, "")
    fr, fm = f"gdsc_{scan}_reads.csv", f"gdsc_{scan}_map.csv"
    pd.DataFrame({"well": list(reads), "luminescence": list(reads.values())}).to_csv(out / fr, index=False)
    pd.DataFrame([{"well": w, "role": v[0], "name": v[1], "conc": v[2]} for w, v in layout.items()]).to_csv(
        out / fm, index=False)
    return fr, fm, p.CELL_LINE_NAME.iloc[0], int(p.COSMIC_ID.iloc[0])


def compare(df, col, stcol, txtcol):
    """Agreement of one IC50 definition with the published (absolute) GDSC IC50s."""
    both = df[(df[stcol] == "ok") & df.pub_in_range]
    lr = np.log10(both[col].astype(float) / both.ic50_published)
    claims = df[df[stcol] != "no curve"]
    step_ok = []
    for r in claims.itertuples():
        t = getattr(r, txtcol)
        if getattr(r, stcol) == "step" and isinstance(t, str):
            lo, hi = (float(x) for x in t.split()[1:4:2])
            step_ok.append(lo <= r.ic50_published <= hi)
        else:
            step_ok.append(False)
    consistent = (claims.published_call == claims[stcol]) | np.array(step_ok, bool)
    return {"status_counts": df[stcol].value_counts().to_dict(), "both_in_range": int(len(both)),
            "pearson_r_log10_ic50": float(np.corrcoef(np.log10(both[col].astype(float)), np.log10(both.ic50_published))[0, 1])
            if len(both) > 2 else None,
            "median_fold": float(10 ** lr.abs().median()) if len(both) else None,
            "frac_within_2fold": float((lr.abs() < math.log10(2)).mean()) if len(both) else None,
            "frac_within_3fold": float((lr.abs() < math.log10(3)).mean()) if len(both) else None,
            "median_log10_ratio": float(lr.median()) if len(both) else None,
            "consistent_frac_of_claims": float(consistent.mean()), "n_claims": int(len(claims)),
            "module_ok_published_above_max": int(((df[stcol] == "ok") & (df.published_call == "> max dose")).sum())}


def main():
    n_scans = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    root = assay_dir("platereader")
    fetch(BASE + RAW, root / RAW)
    fetch(BASE + FIT, root / FIT)
    raw = first_scans(root / RAW, n_scans, root / f"gdsc2_first{n_scans}scans.csv")
    fit = pd.read_excel(root / FIT)
    fit = fit[fit.DATASET == "GDSC2"]
    out = converted_dir("platereader")
    rows, plates = [], {}
    for scan, p in raw.groupby("SCAN_ID", sort=False):
        fr, fm, cell, cosmic = convert(p, out)
        s = pr.PlateSession(ArtifactStore(root / "runs" / f"scan{scan}"), resolve=lambda n: out / n)
        s.load(f"scan{scan}", fm, plate_file=fr, readout="luminescence")
        qc = s.qc(f"scan{scan}")
        res = s.dose_response(f"scan{scan}", units="uM")
        plates[int(scan)] = {"cell_line": cell, "cosmic_id": cosmic, "drugset": int(p.DRUGSET_ID.iloc[0]),
                             "qc": qc, "findings": findings_list(s.verify())}
        pub = fit[fit.COSMIC_ID == cosmic].set_index("DRUG_ID")
        for c in res["compounds"]:
            did = int(c["compound"][1:])
            if did not in pub.index:
                continue
            pp = pub.loc[did]
            if isinstance(pp, pd.DataFrame):          # several published curves: keep the one on this dose range
                pp = pp.iloc[(np.log(pp.MAX_CONC) - math.log(c["max_dose"] or 1)).abs().argmin()]
            pub_ic = math.exp(pp.LN_IC50)
            rows.append({"scan": int(scan), "cell_line": cell, "drug_id": did, "drug": pp.DRUG_NAME,
                         "status": c["status"], "ic50_benchanalyst": c.get("ic50"), "ic50_text": c.get("ic50_text"),
                         "ci_low": c.get("ci_low"), "ci_high": c.get("ci_high"), "hill": c.get("hill"),
                         "r2": c.get("r2"), "top": c.get("top"), "bottom": c.get("bottom"), "fit": c.get("fit"), "min_dose": c["min_dose"], "max_dose": c["max_dose"],
                         "status_abs": c.get("status_absolute", c["status"]), "ic50_abs": c.get("ic50_absolute"),
                         "ic50_abs_text": c.get("ic50_absolute_text"), "auc": c.get("auc"),
                         "outlier_wells": ";".join(c.get("outlier_wells") or []),
                         "ic50_published": pub_ic, "pub_min_conc": pp.MIN_CONC, "pub_max_conc": pp.MAX_CONC,
                         "pub_in_range": bool(pp.MIN_CONC <= pub_ic <= pp.MAX_CONC)})
    df = pd.DataFrame(rows)
    both = df[(df.status == "ok") & df.pub_in_range]
    lr = np.log10(both.ic50_benchanalyst / both.ic50_published)
    # call agreement: inside vs above vs below the tested range
    pub_call = np.where(df.ic50_published > df.max_dose * 1.0001, "> max dose",
                        np.where(df.ic50_published < df.min_dose * 0.9999, "< min dose", "ok"))
    df["published_call"] = pub_call
    agree = pd.crosstab(df.published_call, df.status)
    # consistent calls: same range call; a module "step" (an interval between two doses) is consistent when
    # the published IC50 lies in that interval; "no curve" (no IC50 claimed) is counted separately
    step_ok = []
    for r in df.itertuples():
        if r.status == "step" and isinstance(r.ic50_text, str):
            lo, hi = (float(x) for x in r.ic50_text.split()[1:4:2])
            step_ok.append(lo <= r.ic50_published <= hi)
        else:
            step_ok.append(None)
    df["step_interval_holds_published"] = step_ok
    # the module's IC50 is the relative one (4PL midpoint); GDSC's is absolute (50% viability). A partial
    # response (fitted bottom above 50%) has a relative IC50 inside the doses but no absolute one
    df["partial_response_bottom_gt_50"] = (df.status == "ok") & (df.bottom > 50)
    claims = df[df.status != "no curve"]
    consistent = (claims.published_call == claims.status) | (claims.status == "step") & \
        claims.step_interval_holds_published.fillna(False).astype(bool)
    summ = {"n_scans": len(plates), "n_curves": int(len(df)),
            "both_in_range": int(len(both)),
            "pearson_r_log10_ic50": float(np.corrcoef(np.log10(both.ic50_benchanalyst),
                                                      np.log10(both.ic50_published))[0, 1]) if len(both) > 2 else None,
            "median_abs_log10_ratio": float(lr.abs().median()) if len(both) else None,
            "frac_within_2fold": float((lr.abs() < math.log10(2)).mean()) if len(both) else None,
            "frac_within_3fold": float((lr.abs() < math.log10(3)).mean()) if len(both) else None,
            "median_log10_ratio": float(lr.median()) if len(both) else None,
            "call_agreement": agree.to_dict(), "call_agreement_frac": float((df.published_call == df.status).mean()),
            "n_no_curve": int((df.status == "no curve").sum()),
            "ok_vs_published_above_max_partial": pd.crosstab(df[(df.status == "ok") & (df.published_call == "> max dose")].partial_response_bottom_gt_50, "n").to_dict(),
            "no_curve_published_calls": df[df.status == "no curve"].published_call.value_counts().to_dict(),
            "consistent_frac_of_claims": float(consistent.mean()), "n_claims": int(len(claims)),
            "plates": plates}
    summ["absolute"] = compare(df, "ic50_abs", "status_abs", "ic50_abs_text")
    summ["relative"] = compare(df, "ic50_benchanalyst", "status", "ic50_text")
    summ["n_outlier_wells_proposed"] = int(sum(len(x.split(";")) for x in df.outlier_wells if x))
    save("platereader_gdsc_ic50", df, summ)
    print("absolute:", summ["absolute"])
    print("relative:", summ["relative"])
    print(df.status.value_counts())
    print(agree)
    print({k: v for k, v in summ.items() if k != "plates"})
    codes = {}
    for v in plates.values():
        for f in v["findings"]:
            codes[f["code"]] = codes.get(f["code"], 0) + 1
    print("finding codes over plates:", codes)
    print("Z' per plate:", [round(v["qc"].get("zprime"), 2) if v["qc"].get("zprime") is not None else None
                            for v in plates.values()])
    task_sheet("platereader", "platereader_gdsc2", """# Plate-reader analysis task (public data: GDSC2 screening plates)

Each `gdsc_<scan>_reads.csv` is one 1536-well plate of one cancer cell line, CellTiter-Glo
luminescence read 72 h after drug addition (GDSC2 screen, Sanger). `gdsc_<scan>_map.csv` gives each
well's role: blank (medium only), vehicle (DMSO), compound (drug D<id> at a concentration in uM,
7 doses, half-log or 4-fold dilutions), sample (untreated, positive-control and seeding-control wells,
not used for normalization).

For every drug on each plate, normalize to the blank (0%) and DMSO (100%) wells, fit a
dose-response curve and report the IC50 in uM (or that it lies outside the tested doses).
Report plate quality.
""")


if __name__ == "__main__":
    main()
