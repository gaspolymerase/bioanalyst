"""Plate-reader module on public dual-luciferase and BCA raw data, compared with the authors' own values.

1. Dual-luciferase (Zenodo 10.5281/zenodo.7396253, CC BY 4.0; Loughran et al., Nucleic Acids Res 2022,
   doi 10.1093/nar/gkac1180, stop-codon readthrough). Workbooks "Figure 1.xlsm" (sheets 'Figure 1a', 'Figure 1b') and
   "Figure 2.xlsm" ('Figure 2'): three biological replicates ("Rep 1-3") per sheet; per construct 4 technical wells of
   raw firefly and renilla RLU; constructs come in pairs "<X> UGA" (test stop codon) / "<X> UGG" (sense control). The
   authors' values are spreadsheet formulas: ratio = firefly / renilla per well (no background subtraction), mean
   ratio per construct, % readthrough = mean ratio(UGA) / mean ratio(UGG) x 100 per replicate, then mean and SD over
   the 3 replicates.
   Pairs are matched by column position (the workbook's header names differ between replicates, e.g. "DUS4L1").
   Conversion (values unchanged): each replicate block -> one 384-well long table (well, firefly, renilla; 4 wells per
   construct in plate order) and a plate map (role sample, name = construct). Module call per pair:
   reporter(read=firefly, normalizer=renilla, control="<X> UGG", blank_subtract=True (no blank wells, so nothing is
   subtracted)); % readthrough = 100 x fold of "<X> UGA".

2. BCA (Figshare/Monash Bridges 10.26180/32609382.v1, CC BY 4.0, Q. Chen 2026, "Centrifuge ultrafiltration and BCA
   protein assay kit"): 250822_results.xlsx, sheet 'lysozyme and pepsin' (96-well plate: Pierce BCA standards A-I =
   2, 1.5, 1, 0.75, 0.5, 0.25, 0.125, 0.025, 0 mg/mL in triplicate, samples in triplicate; read three times) and the
   author's analysis sheet 'lys and pep analysis' (per-well concentration = (ABS - 0.139) / 0.9996, an ordinary
   least-squares line over all 9 standard means including 0, no blank subtraction; AVE per sample). The plate is given
   to the module as the author's per-well mean of the three reads ('Average instrument triplicates' grid, unchanged).
   Module call: protein_quant(model='linear', blank_subtract=False, units='mg/mL') with the default LLOQ rule
   (back-calculated recovery) and with loq='standards'. The 'albumin and amylase' sheet is run the same way; its
   analysis sheet reuses the lysozyme plate's coefficients (an error in the workbook), so it is reported apart.

Usage: PYTHONPATH=. python eval/public_validation/platereader_public.py
Downloads (done once, by hand or by fetch below) live under SCRATCH/platereader/public_candidates/ (outside the repo).
"""

import math
import re
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import assay_dir, converted_dir, fetch, save  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import platereader as pr  # noqa: E402

warnings.filterwarnings("ignore", message="Unknown extension")
LUC_URL = "https://zenodo.org/records/7396253/files/{}?download=1"
LUC_FILES = {"Figure 1.xlsm": ["Figure 1a", "Figure 1b"], "Figure 2.xlsm": ["Figure 2"]}
BCA_URL = "https://figshare.com/ndownloader/files/"      # article 32609382 (Monash Bridges); fetched by hand
WELLS384 = [f"{r}{c}" for r in "ABCDEFGHIJKLMNOP" for c in range(1, 25)]


# ------------------------------------------------------------------ luciferase
def luc_blocks(v):
    """[(rep label, {construct: (firefly[4], renilla[4])}, {pair: published % readthrough})] from one sheet."""
    col0 = [str(c) if isinstance(c, str) else "" for c in v[0]]
    starts = [i for i, c in enumerate(col0) if re.match(r"^Rep \d$", c)]
    out = []
    for k, i in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(v)
        names = {j: str(v.iat[i + 1, j]).strip() for j in range(1, v.shape[1]) if isinstance(v.iat[i + 1, j], str)}
        ff = next(r for r in range(i, end) if col0[r] == "Firefly")
        rn = next(r for r in range(i, end) if col0[r] == "Renilla")
        rt = next(r for r in range(i, end) if col0[r].startswith("% Readthrough"))
        data = {}
        for j, n in names.items():
            f = [float(v.iat[r, j]) for r in range(ff, ff + 4)]
            g = [float(v.iat[r, j]) for r in range(rn, rn + 4)]
            data[n] = (f, g)
        # published % readthrough, in pair order (the header names are not always the construct names: the workbook
        # calls a pair "DUS4L1" in some replicates and "GCA" for OPRL1 in Figure 2, so pairs are matched by position)
        pub = [float(v.iat[rt, j]) for j in range(1, v.shape[1])
               if isinstance(v.iat[rt - 1, j], str) and pd.notna(v.iat[rt, j])]
        out.append((col0[i], data, pub))
    # final mean / SD over the replicates, in pair order
    mrow = max(i for i, c in enumerate(col0) if c == "Mean")
    srow = next(i for i, c in enumerate(col0) if c.startswith("Std Dev"))
    final = [(float(v.iat[mrow, j]), float(v.iat[srow, j])) for j in range(1, v.shape[1])
             if isinstance(v.iat[mrow - 1, j], str) and pd.notna(v.iat[mrow, j])]
    return out, final


def pairs_of(data):
    """[(pair name, test construct, control construct)] in column order: '<X> UGA'/'<X>_UGA' with its UGG."""
    out = []
    for n in data:
        m = re.match(r"^(.*?)[ _]UGA$", n)
        if m:
            ctrl = next((c for c in data if re.match(rf"^{re.escape(m.group(1))}[ _]UGG$", c)), None)
            if ctrl:
                out.append((m.group(1), n, ctrl))
    return out


def run_luciferase(root, out):
    rows, finals, findings = [], [], {}
    for fname, sheets in LUC_FILES.items():
        path = fetch(LUC_URL.format(fname.replace(" ", "%20")), root / "zenodo_dualluc_readthrough" / fname)
        book = pd.read_excel(path, sheet_name=None, header=None)
        for sheet in sheets:
            blocks, final = luc_blocks(book[sheet])
            per_pair = {}
            for rep, data, pub in blocks:
                tag = re.sub(r"\W+", "_", f"{sheet}_{rep}").lower()
                it = iter(WELLS384)
                lay, ff, rn, fourth = [], {}, {}, []
                for n, (f, g) in data.items():
                    for i_, (a, b) in enumerate(zip(f, g)):
                        w = next(it)
                        if i_ == 3:
                            fourth.append(w)
                        lay.append({"well": w, "role": "sample", "name": n})
                        ff[w], rn[w] = a, b
                pd.DataFrame(lay).to_csv(out / f"luc_{tag}_map.csv", index=False)
                pd.DataFrame({"well": list(ff), "firefly": list(ff.values()), "renilla": list(rn.values())}).to_csv(
                    out / f"luc_{tag}_reads.csv", index=False)
                s = pr.PlateSession(ArtifactStore(root / "runs" / f"luc_{tag}"), resolve=lambda n_: out / n_)
                s.load(tag, f"luc_{tag}_map.csv",
                       reads={"firefly": f"luc_{tag}_reads.csv#1", "renilla": f"luc_{tag}_reads.csv#2"},
                       readout="luminescence")
                for k, (pair, n, ctrl) in enumerate(pairs_of(data)):
                    res = s.reporter(tag, read="firefly", normalizer="renilla", control=ctrl)
                    fold = next(c["fold"] for c in res["conditions"] if c["condition"] == n)
                    mod = 100 * fold
                    per_pair.setdefault(k, [pair, []])[1].append(mod)
                    rows.append({"sheet": sheet, "rep": rep, "construct": pair, "readthrough_pct_benchanalyst": mod,
                                 "readthrough_pct_published": pub[k] if k < len(pub) else None,
                                 "excluded_low_normalizer": len(res["excluded_low_normalizer"]),
                                 "outlier_wells_proposed": ";".join(res.get("outlier_wells_proposed") or [])})
                    if sheet == "Figure 2":
                        # in the Figure 2 workbook some mean cells are =AVERAGE(B12:B15): ratio rows 13-15 only, the 4th
                        # well outside the range. The same 3 wells through the module (4th wells excluded explicitly):
                        r3 = s.reporter(tag, read="firefly", normalizer="renilla", control=ctrl, exclude_wells=fourth)
                        rows[-1]["readthrough_pct_benchanalyst_wells1to3"] = 100 * next(
                            c["fold"] for c in r3["conditions"] if c["condition"] == n)
                for f in s.verify():
                    findings[f.code] = findings.get(f.code, 0) + 1
            for k, (pair, vals) in per_pair.items():
                if k < len(final):
                    finals.append({"sheet": sheet, "construct": pair, "mean_benchanalyst": float(np.mean(vals)),
                                   "sd_benchanalyst": float(np.std(vals, ddof=1)), "mean_published": final[k][0],
                                   "sd_published": final[k][1]})
    df, fin = pd.DataFrame(rows), pd.DataFrame(finals)
    ok = df.dropna(subset=["readthrough_pct_published"])
    rel = (ok.readthrough_pct_benchanalyst / ok.readthrough_pct_published - 1).abs()
    frel = (fin.mean_benchanalyst / fin.mean_published - 1).abs()
    srel = (fin.sd_benchanalyst / fin.sd_published - 1).abs()
    f2 = ok[ok.sheet == "Figure 2"]
    rel3 = (f2.readthrough_pct_benchanalyst_wells1to3 / f2.readthrough_pct_published - 1).abs()
    f1 = ok[ok.sheet != "Figure 2"]
    rel1 = (f1.readthrough_pct_benchanalyst / f1.readthrough_pct_published - 1).abs()
    summ = {"n_replicate_values": int(len(ok)), "n_constructs": int(len(fin)),
            "figure1_max_rel_diff_per_replicate": float(rel1.max()), "figure1_n": int(len(f1)),
            "figure2_max_rel_diff_all_4_wells": float(((f2.readthrough_pct_benchanalyst / f2.readthrough_pct_published - 1).abs()).max()),
            "figure2_max_rel_diff_wells1to3": float(rel3.max()), "figure2_n": int(len(f2)),
            # per construct the workbook used either all 4 wells or wells 1-3 (its AVERAGE ranges differ by column)
            "figure2_n_match_4_wells": int(((f2.readthrough_pct_benchanalyst / f2.readthrough_pct_published - 1).abs() < 1e-3).sum()),
            "figure2_n_match_wells1to3": int((rel3 < 1e-3).sum()),
            "figure2_max_rel_diff_best_of_two": float(np.minimum(
                (f2.readthrough_pct_benchanalyst / f2.readthrough_pct_published - 1).abs(), rel3).max()),
            "max_rel_diff_per_replicate": float(rel.max()), "median_rel_diff_per_replicate": float(rel.median()),
            "max_rel_diff_mean": float(frel.max()), "max_rel_diff_sd": float(srel.max()),
            "pearson_r": float(np.corrcoef(ok.readthrough_pct_benchanalyst, ok.readthrough_pct_published)[0, 1]),
            "wells_excluded_low_normalizer": int(df.excluded_low_normalizer.sum()),
            "replicate_plates_with_outlier_proposals": int((df.drop_duplicates(["sheet", "rep"]).outlier_wells_proposed != "").sum()),
            "finding_codes": findings}
    save("platereader_public_luciferase", df, summ)
    save("platereader_public_luciferase_final", fin)
    return summ


# ------------------------------------------------------------------------ BCA
STD = {"A": 2.0, "B": 1.5, "C": 1.0, "D": 0.75, "E": 0.5, "F": 0.25, "G": 0.125, "H": 0.025, "I": 0.0}


def _norm(n):
    n = re.sub(r"[\s()]+", "", str(n).lower())
    return n if ("+" in n or "not" in n or n in ("v2", "h2", "i2", "l2")) else n + "filtered"


def bca_plate(v):
    """(layout {well: (role, name, conc)}, values {well: mean of the 3 reads}) from one plate sheet."""
    col0 = [str(c) if isinstance(c, str) else "" for c in v[0]]
    avg = next(i for i, c in enumerate(col0) if c.startswith("Average instrument")) + 2   # row A of the averages
    lay = {}
    for r in range(8):                              # the label grid: rows 1-8 of the sheet
        for c in range(1, 13):
            lab = v.iat[1 + r, c]
            if not isinstance(lab, str):
                continue
            lab = lab.strip()
            if r < 3 and c <= 9 and lab in STD:
                for k in range(3):                  # triplicate down rows A-C
                    lay[f"{'ABC'[k]}{c}"] = ("standard", f"STD_{lab}", STD[lab])
            elif r in (0, 3):                       # sample labels in rows A and D, triplicate down
                for k in range(3):
                    lay[f"{'ABCDEFGH'[r + k]}{c}"] = ("sample", lab, None)
            elif r == 6:                            # filter blanks in row G, triplicate across
                for k in range(3):
                    lay[f"G{c + k}"] = ("sample", lab + " blank", None)
    vals = {}
    for r in range(8):
        for c in range(1, 13):
            x = v.iat[avg + r, c]
            if pd.notna(x):
                vals[f"{'ABCDEFGH'[r]}{c}"] = float(x)
    return lay, vals


def bca_published(a):
    """{normalized sample name: (author's AVE conc, [per-well concs])} from an analysis sheet."""
    col0 = list(a[0])
    hdr = next(i for i, c in enumerate(col0) if c == "Sample")
    out, cur = {}, None
    for i in range(hdr + 1, len(a)):
        n, conc, ave = a.iat[i, 0], a.iat[i, 2], a.iat[i, 3]
        if not isinstance(n, str):
            continue
        key = _norm(n)
        if pd.notna(ave):
            cur = key
            out[key] = [float(ave), []]
        if key == cur and pd.notna(conc):
            out[key][1].append(float(conc))
    return out


def run_bca(root, out):
    path = root / "figshare_bca_32609382" / "250822_results.xlsx"
    if not path.exists():
        raise SystemExit(f"download 10.26180/32609382.v1 (250822_results.xlsx) to {path.parent}")
    book = pd.read_excel(path, sheet_name=None, header=None)
    rows, summ = [], {}
    for plate, analysis in (("lysozyme and pepsin", "lys and pep analysis"), ("albumin and amylase", "alb and amy analysis")):
        lay, vals = bca_plate(book[plate])
        tag = "bca_" + plate.split()[0][:3]
        pd.DataFrame([{"well": w, "role": r, "name": n, "conc": c if c is not None else ""}
                      for w, (r, n, c) in lay.items()]).to_csv(out / f"{tag}_map.csv", index=False)
        grid = ["," + ",".join(str(c) for c in range(1, 13))]
        grid += [r + "," + ",".join("" if f"{r}{c}" not in vals else f"{vals[f'{r}{c}']:.10g}" for c in range(1, 13))
                 for r in "ABCDEFGH"]
        (out / f"{tag}_plate.csv").write_text("\n".join(grid) + "\n")
        # wells without a reading in the averaged grid (none on these plates) would be refused by load
        pub = bca_published(book[analysis])
        res = {}
        for loq in ("recovery", "standards"):
            s = pr.PlateSession(ArtifactStore(root / "runs" / f"{tag}_{loq}"), resolve=lambda n_: out / n_)
            s.load(tag, f"{tag}_map.csv", plate_file=f"{tag}_plate.csv")
            res[loq] = s.protein_quant(tag, model="linear", blank_subtract=False, units="mg/mL", loq=loq)
        r0 = res["standards"]
        cur = r0["curve"]
        summ[plate] = {"slope": cur["params"]["slope"], "intercept": cur["params"]["intercept"], "r2": cur["r2"],
                       "lloq_recovery_rule": res["recovery"]["curve"]["lloq"], "uloq": cur["uloq"],
                       "standards_outside_80_120": res["recovery"]["curve"]["standards_outside_criteria"],
                       "outlier_wells_proposed": res["recovery"].get("outlier_wells_proposed")}
        for smp in r0["samples"]:
            key = _norm(smp["sample"])
            p_ = pub.get(key)
            rows.append({"plate": plate, "sample": smp["sample"], "conc_benchanalyst": smp["conc"],
                         "status": smp["status"],
                         "status_recovery_rule": next(x["status"] for x in res["recovery"]["samples"]
                                                      if x["sample"] == smp["sample"]),
                         "conc_published": p_[0] if p_ else None})
    df = pd.DataFrame(rows)
    for plate in summ:
        d = df[(df.plate == plate) & df.conc_published.notna() & df.conc_benchanalyst.notna()]
        rel = (d.conc_benchanalyst / d.conc_published - 1).abs()
        summ[plate].update({"n_samples_compared": int(len(d)), "max_rel_diff": float(rel.max()),
                            "median_rel_diff": float(rel.median())})
    save("platereader_public_bca", df, summ)
    return summ


def main():
    root = assay_dir("platereader") / "public_candidates"
    out = converted_dir("platereader")
    luc = run_luciferase(root, out)
    print("dual-luciferase:", luc)
    bca = run_bca(root, out)
    for k, v in bca.items():
        print("BCA", k, v)


if __name__ == "__main__":
    main()
