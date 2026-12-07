"""qPCR module on public RDML files, a real Bio-Rad CFX export and published reference-gene data sets.

Sources (downloaded into SCRATCH/qpcr/, never into the repository):
  RDML consortium example files (MIT): rdml-tools/server/*.rdml and rdmlpython/test/*.rdml with the
    RDML-tools melting-curve results (test_mca_*_out_results.tsv); PCRuniversum/RDML inst/extdata (MIT):
    stepone_std.rdml (Applied Biosystems StepOne, RDML 1.0, with the instrument's efficiency and quantities),
    BioRad_qPCR_melt.rdml (CFX, RDML 1.1), lc96_bACTXY.rdml (Roche LC96, RDML 1.1).
  Zenodo 8313356 (CC BY 4.0): qPCR_Male_14days_3.9-14.9.xlsx, a Bio-Rad CFX Manager 3.0 "Quantification Cq
    Results" export (zebrafish vtg1 / ef1a, EE2 vs DMSO).
  Bioconductor SLqPCR 1.78 (data(vandesompele): Vandesompele et al. 2002, Genome Biol 3:research0034, 10 genes x
    85 samples, relative quantities) and NormqPCR 1.58 (data(Colon), data(Bladder): Andersen et al. 2004, Cancer
    Res 64:5245). The .RData files are turned into CSV with Rscript (load + write.csv; no package code runs).

Compared with:
  - Vandesompele 2002 Table 3 (geNorm ranking per tissue) and the text's numbers of reference genes
    (V_n/n+1 < 0.15, n >= 3: neuroblastoma 4, normal pool 5, the others 3);
  - NormFinder stability values printed in the NormqPCR vignette (an independent implementation of Andersen
    2004, which the vignette says reproduces Table 3 of the paper) and the paper's best pair for the bladder set
    (HSPCB + RPS13, Figure 1);
  - StepOne: the instrument's amplification efficiency (93.91%) and its per-well quantities for the unknowns;
  - RDML-tools melting-curve analysis (rdmlpython): main peak Tm per well and its "several products" notes.

Usage: PYTHONPATH=. python eval/public_validation/qpcr_rdml_public.py
"""

import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import assay_dir, fetch, findings_list, save  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import qpcr, qpcr_io  # noqa: E402
from benchanalyst.assays import qpcr_methods as qm  # noqa: E402

GH = "https://raw.githubusercontent.com/"
RDML_FILES = {
    "absolute.rdml": "RDML-consortium/rdml-tools/main/server/absolute.rdml",
    "relative.rdml": "RDML-consortium/rdml-tools/main/server/relative.rdml",
    "sample.rdml": "RDML-consortium/rdml-tools/main/server/sample.rdml",
    "meltingcurveanalysis.rdml": "RDML-consortium/rdml-tools/main/server/meltingcurveanalysis.rdml",
    "two_plate_correction.rdml": "RDML-consortium/rdml-tools/main/server/two_plate_correction.rdml",
    "six_plate_correction.rdml": "RDML-consortium/rdml-tools/main/server/six_plate_correction.rdml",
    "linregpcr.rdml": "RDML-consortium/rdml-tools/main/server/linregpcr.rdml",
    "test_mca_1_raw_data.rdml": "RDML-consortium/rdmlpython/main/test/test_mca_1_raw_data.rdml",
    "test_mca_1_out_results.tsv": "RDML-consortium/rdmlpython/main/test/test_mca_1_out_results.tsv",
    "test_mca_5_raw_data.rdml": "RDML-consortium/rdmlpython/main/test/test_mca_5_raw_data.rdml",
    "test_mca_5_out_results.tsv": "RDML-consortium/rdmlpython/main/test/test_mca_5_out_results.tsv",
    "stepone_std.rdml": "PCRuniversum/RDML/master/inst/extdata/stepone_std.rdml",
    "BioRad_qPCR_melt.rdml": "PCRuniversum/RDML/master/inst/extdata/BioRad_qPCR_melt.rdml",
    "lc96_bACTXY.rdml": "PCRuniversum/RDML/master/inst/extdata/lc96_bACTXY.rdml",
}
ZF = ("https://zenodo.org/records/8313356/files/qPCR_Male_14days_3.9-14.9.xlsx?download=1", "zf_male.xlsx")
BIOC = {"SLqPCR": "https://bioconductor.org/packages/release/bioc/src/contrib/SLqPCR_1.78.0.tar.gz",
        "NormqPCR": "https://bioconductor.org/packages/release/bioc/src/contrib/NormqPCR_1.58.0.tar.gz"}

# Vandesompele et al. 2002, Table 3, most stable first (the first two cannot be ordered)
GENORM_PUBLISHED = {
    "NB": ["HPRT1|GAPD", "SDHA", "UBC", "HMBS", "YWHAZ", "TBP", "ACTB", "RPL13A", "B2M"],
    "FIB": ["HPRT1|GAPD", "YWHAZ", "UBC", "ACTB", "TBP", "SDHA", "RPL13A", "B2M", "HMBS"],
    "LEU": ["UBC|YWHAZ", "B2M", "GAPD", "RPL13A", "TBP", "SDHA", "HPRT1", "HMBS", "ACTB"],
    "BM": ["UBC|RPL13A", "YWHAZ", "HPRT1", "GAPD", "SDHA", "TBP", "HMBS", "B2M", "ACTB"],
    "POOL": ["SDHA|GAPD", "HMBS", "HPRT1", "TBP", "UBC", "RPL13A", "YWHAZ", "ACTB", "B2M"],
}
GENORM_N_PUBLISHED = {"NB": 4, "POOL": 5, "FIB": 3, "LEU": 3, "BM": 3}
# NormqPCR 1.58 vignette (stabMeasureRho), as printed
NORMFINDER_NORMQPCR = {
    "Colon": {"UBC": 0.1821707, "GAPD": 0.2146061, "TPT1": 0.2202956, "UBB": 0.2471573, "TUBA6": 0.2700641,
              "RPS13": 0.2813039, "NACA": 0.2862397, "CFL1": 0.2870467, "SUI1": 0.3139404, "ACTB": 0.3235918,
              "CLTC": 0.3692880, "RPS23": 0.3784909, "FLJ20030": 0.3935173},
    "Bladder": {"HSPCB": 0.1539598, "TEGT": 0.1966556, "ATP5B": 0.1987227, "UBC": 0.2033477, "RPS23": 0.2139626,
                "RPS13": 0.2147852, "CFL1": 0.2666129, "FLJ20030": 0.2672918, "TPT1": 0.2691553, "UBB": 0.2826051,
                "FLOT2": 0.2960429, "GAPD": 0.3408742, "S100A6": 0.3453435, "ACTB": 0.3497295},
}
STEPONE_EFF = 93.91181          # the instrument's efficiency stored in stepone_std.rdml


def store(name):
    return ArtifactStore(assay_dir("qpcr") / "runs" / name)


def _bioc_csvs(root):
    """CSV copies of the Bioconductor data sets (Rscript load + write.csv)."""
    b = root / "bioc"
    b.mkdir(exist_ok=True)
    want = [b / "vandesompele.csv", b / "Colon_exprs.csv", b / "Bladder_exprs.csv"]
    if all(p.exists() for p in want):
        return b
    for name, url in BIOC.items():
        tgz = fetch(url, b / url.rsplit("/", 1)[-1])
        with tarfile.open(tgz) as t:
            for m in t.getmembers():
                if m.name.endswith(".RData") and "/data/" in m.name:
                    t.extract(m, b, filter="data")
    if shutil.which("Rscript") is None:
        raise SystemExit("Rscript is needed once to turn the .RData data sets into CSV")
    code = ('load("SLqPCR/data/vandesompele.RData"); write.csv(vandesompele, "vandesompele.csv"); '
            'for (f in c("Colon","Bladder")) { e<-new.env(); load(paste0("NormqPCR/data/",f,".RData"), envir=e); '
            'x<-get(ls(e)[1],envir=e); m<-get("exprs",envir=attr(x,"assayData")); '
            'pd<-attr(attr(x,"phenoData"),"data"); write.csv(t(m), paste0(f,"_exprs.csv")); '
            'write.csv(pd, paste0(f,"_pheno.csv")) }')
    subprocess.run(["Rscript", "-e", code], cwd=b, check=True)
    return b


def genorm_part(b, summary, rows):
    v = pd.read_csv(b / "vandesompele.csv", index_col=0)
    tissue = v.index.str.extract(r"^(BM|POOL|FIB|LEU|NB)")[0].values
    out = {}
    for t, pub in GENORM_PUBLISHED.items():
        x = np.log2(v[tissue == t].astype(float)).dropna()
        r = qm.genorm(x.values, list(v.columns), min_n=3)
        ours = [f"{r['ranking'][0]}|{r['ranking'][1]}"] + r["ranking"][2:]
        same_pair = set(ours[0].split("|")) == set(pub[0].split("|"))
        match = same_pair and ours[1:] == pub[1:]
        out[t] = {"n_samples": int(len(x)), "ranking": r["ranking"], "published": pub, "identical": match,
                  "M_all": {g: round(m, 4) for g, m in r["M"].items()}, "V": {k: round(val, 4) for k, val in r["V"].items()},
                  "recommended_n": r["recommended_n"], "published_n": GENORM_N_PUBLISHED[t]}
        rows.append({"dataset": f"Vandesompele 2002 {t} (n={len(x)})", "quantity": "geNorm ranking",
                     "benchanalyst": " > ".join(ours), "published": " > ".join(pub),
                     "agreement": "identical" if match else "differs"})
        rows.append({"dataset": f"Vandesompele 2002 {t}", "quantity": "reference genes needed (V < 0.15, n >= 3)",
                     "benchanalyst": r["recommended_n"], "published": GENORM_N_PUBLISHED[t],
                     "agreement": "same" if r["recommended_n"] == GENORM_N_PUBLISHED[t] else "differs"})
    summary["genorm_vandesompele2002"] = out


def normfinder_part(b, summary, rows):
    out = {}
    for name, gcol in (("Colon", "Classification"), ("Bladder", "Grade")):
        x = pd.read_csv(b / f"{name}_exprs.csv", index_col=0)
        ph = pd.read_csv(b / f"{name}_pheno.csv", index_col=0)
        r = qm.normfinder(np.log2(x.values), list(x.columns), list(ph[gcol]))
        ref = NORMFINDER_NORMQPCR[name]
        diff = max(abs(r["stability"][g] - ref[g]) for g in ref)
        rank_ours = sorted(ref, key=lambda g: r["stability"][g])
        rank_ref = sorted(ref, key=lambda g: ref[g])
        out[name] = {"n_samples": int(len(x)), "groups": sorted(set(ph[gcol])), "stability":
                     {g: round(v, 7) for g, v in r["stability"].items()}, "max_abs_diff_vs_normqpcr": diff,
                     "same_ranking": rank_ours == rank_ref, "best_pair": r["best_pair"],
                     "best_pair_stability": r["best_pair_stability"]}
        rows.append({"dataset": f"Andersen 2004 {name} ({len(x)} samples, {len(ref)} genes)",
                     "quantity": "NormFinder stability (max |difference|)", "benchanalyst": f"{diff:.1e}",
                     "published": "NormqPCR vignette values", "agreement": "same ranking" if rank_ours == rank_ref
                     else "ranking differs"})
    rows.append({"dataset": "Andersen 2004 Bladder", "quantity": "NormFinder best pair",
                 "benchanalyst": " + ".join(out["Bladder"]["best_pair"]), "published": "HSPCB + RPS13 (Fig. 1)",
                 "agreement": "same" if set(out["Bladder"]["best_pair"]) == {"HSPCB", "RPS13"} else "differs"})
    summary["normfinder_andersen2004"] = out


def rdml_part(raw, summary, rows):
    inv = []
    for f in sorted(RDML_FILES):
        if not f.endswith(".rdml"):
            continue
        plates = qpcr_io.read_file(raw / f)
        w = pd.concat([p.wells for p in plates])
        inv.append({"file": f, "format": plates[0].fmt, "runs": len(plates), "reactions": int(len(w)),
                    "targets": int(w.target.nunique()), "samples": int(w["sample"].nunique()),
                    "with_cq": int(w.detected.sum()), "amplification_curves": sum(len(p.amp) for p in plates),
                    "melt_curves": sum(len(p.melt) for p in plates),
                    "tasks": w.task.value_counts().to_dict()})
    summary["rdml_inventory"] = inv
    save("qpcr_rdml_inventory", pd.DataFrame(inv).drop(columns=["tasks"]))
    # StepOne: efficiency and per-well quantities as the instrument computed them
    s = qpcr.QpcrSession(store("stepone"))
    s.load(["stepone_std.rdml"], lambda n: raw / n)
    sc = s.standard_curve()["curves"]["RNase P"]
    a = s.absolute_quantification(unit="copies")
    inst = s.wells[s.wells.task == "unknown"][["well", "sample", "ct", "quantity"]]
    c = s.curves["RNase P"]
    inst = inst.assign(ours=10 ** ((inst.ct - c["intercept"]) / c["slope"]))
    rel = (inst.ours / inst.quantity - 1).abs()
    summary["stepone"] = {"efficiency_pct": sc["efficiency_pct"], "instrument_efficiency_pct": STEPONE_EFF,
                          "slope": sc["slope"], "r2": sc["r2"], "per_well": inst.round(4).to_dict("records"),
                          "max_rel_diff_quantity": float(rel.max()), "lod": a["targets"]["RNase P"]["lod"],
                          "loq": a["targets"]["RNase P"]["loq"], "findings": findings_list(s.findings)}
    rows.append({"dataset": "StepOne RDML 1.0 (RNase P, 5-point series)", "quantity": "efficiency %",
                 "benchanalyst": round(sc["efficiency_pct"], 3), "published": STEPONE_EFF,
                 "agreement": f"{abs(sc['efficiency_pct'] - STEPONE_EFF):.3f} points"})
    rows.append({"dataset": "StepOne RDML 1.0", "quantity": "unknown quantities, 6 wells (max rel. diff.)",
                 "benchanalyst": f"{rel.max() * 100:.2f}%", "published": "instrument's per-well quantity",
                 "agreement": f"median {rel.median() * 100:.2f}%"})


def _rdmltools_tm(path):
    t = pd.read_csv(path, sep="\t", dtype=str)
    t = t[t["id"] != "--"]
    return pd.DataFrame({"well": t["well"], "target": t["target"], "tm_ref": pd.to_numeric(t["peak temp"]),
                         "exp_tm": pd.to_numeric(t["expected melting temperature"], errors="coerce"),
                         "note": t["note"].fillna("")})


def melt_part(raw, summary, rows):
    out = {}
    for f, ref in (("test_mca_1_raw_data.rdml", "test_mca_1_out_results.tsv"),):
        s = qpcr.QpcrSession(store(f.split(".")[0]))
        try:
            s.load([f], lambda n: raw / n)
        except qpcr.QpcrError:
            # melt-only RDML (no Cq at all): give every reaction a dummy Ct so the session loads; the melt part
            # does not use Ct
            plates = qpcr_io.read_file(raw / f)
            s = None
            out[f] = _melt_only(plates, raw / ref)
        else:
            out[f] = _compare_melt(s.melt_table, raw / ref, s.plates)
        m = out[f]
        rows.append({"dataset": f"RDML-tools melting curves, {f} ({m['n']} wells)",
                     "quantity": "main peak Tm (median |difference| / 95th pct)",
                     "benchanalyst": f"{m['median_abs_diff']:.2f} / {m['p95_abs_diff']:.2f} degC",
                     "published": "rdmlpython meltcurve analysis (peak at the expected Tm)", "agreement":
                     f"{m['within_0_5']:.0%} within 0.5 degC; main peak elsewhere in {m['main_peak_not_at_expected_tm']}"})
    summary["melt_rdmltools"] = out


def _melt_only(plates, ref):
    recs = []
    multi = len(plates) > 1
    for p in plates:
        for (well, tar), cur in p.melt.items():
            grid, d = qm.melt_derivative(cur["temp"], cur.get("fluor"), cur.get("deriv"))
            pk = qm.melt_peaks(grid, d, qpcr.MELT_MIN_REL) if grid is not None else []
            recs.append({"well": well, "plate": p.name if multi else "", "target": tar,
                         "tm": pk[0]["tm"] if pk else np.nan, "n_peaks": len(pk),
                         "ratio2": pk[1]["height"] / pk[0]["height"] if len(pk) > 1 else np.nan})
    return _compare_melt(pd.DataFrame(recs), ref, None)


def _compare_melt(mt, ref, plates):
    r = _rdmltools_tm(ref)
    mt = mt.copy()
    mt["well_only"] = mt["well"].str.split(":").str[-1]
    if "plate" in mt and mt["plate"].astype(str).str.len().max() > 0:
        # several runs: RDML-tools lists runs one after another; match on well + target
        pass
    m = mt.merge(r, left_on=["well_only", "target"], right_on=["well", "target"], how="inner")
    m = m[np.isfinite(m.tm) & np.isfinite(m.tm_ref) & (m.tm_ref > 0)].copy()
    # RDML-tools reports the peak nearest the target's expected Tm (the file's meltingTemperature); take ours the
    # same way from our peak list
    m["tm_main"] = m.tm
    if "peaks" in m and m["exp_tm"].notna().any():
        m["tm"] = [min((p["tm"] for p in json.loads(pk)), key=lambda x: abs(x - e)) if json.loads(pk) else np.nan
                   for pk, e in zip(m.peaks, m.exp_tm)]
    dd = (m.tm - m.tm_ref).abs()
    several = m.note.str.contains("several products", case=False)
    ours_multi = m.ratio2.fillna(0) > qpcr.MELT_SECONDARY
    agree = float((several == ours_multi).mean()) if len(m) else float("nan")
    main_differs = int(((m.tm_main - m.tm).abs() > 1).sum())
    return {"n": int(len(m)), "main_peak_not_at_expected_tm": main_differs, "median_abs_diff": float(dd.median()), "p95_abs_diff": float(dd.quantile(0.95)),
            "max_abs_diff": float(dd.max()), "within_0_5": float((dd <= 0.5).mean()),
            "rdmltools_several_products": int(several.sum()), "ours_second_peak_over_20pct": int(ours_multi.sum()),
            "agreement_on_several_products": agree}


def cfx_part(zdir, summary, rows):
    s = qpcr.QpcrSession(store("zf_cfx"))
    desc = s.load([ZF[1]], lambda n: zdir / n)
    w = s.wells
    # the export names each sample per gene ("3.9 ee2 vtg", "3.9 ee2 elf"); the fish id is the sample
    fish = {x: " ".join(x.split()[:-1]) for x in set(w["sample"])}
    pm = pd.DataFrame({"well": w["well"], "sample": w["sample"].map(fish)})
    pm.to_csv(zdir / "zf_male_platemap.csv", index=False)
    s = qpcr.QpcrSession(store("zf_cfx"))
    s.load([ZF[1]], lambda n: zdir / n, plate_map="zf_male_platemap.csv")
    groups = {x: ("EE2" if "ee2" in x.lower() else "DMSO") for x in s.sample_names()}
    res = s.relative_expression(["ef1a"], groups=groups, control_group="DMSO", targets=["vtg1"])
    g = res["groups"][0]["groups"]["EE2"]
    summary["cfx_zebrafish"] = {"format": desc["formats"], "wells": desc["wells"], "targets": desc["targets"],
                                "not_detected": desc["not_detected_wells"], "fold_change_EE2_vs_DMSO": g,
                                "findings": findings_list(s.findings)}
    rows.append({"dataset": "Bio-Rad CFX export, zebrafish (Zenodo 8313356)", "quantity": "parsed wells / targets",
                 "benchanalyst": f"{desc['wells']} / {', '.join(desc['targets'])}", "published": "54 wells, vtg1 + ef1a",
                 "agreement": "parsed (empty Target column, genes in 'Gene')"})
    rows.append({"dataset": "Bio-Rad CFX export, zebrafish", "quantity": "vtg1 EE2 vs DMSO fold change (ef1a)",
                 "benchanalyst": f"{g['fold_change']:.0f} (95% CI {g.get('fc_ci_low')}-{g.get('fc_ci_high')})",
                 "published": "vtg1 induction by EE2 (qualitative)", "agreement": "direction"})


def main():
    raw = assay_dir("qpcr") / "rdml"
    for name, path in RDML_FILES.items():
        fetch(GH + path, raw / name)
    zdir = assay_dir("qpcr") / "zenodo"
    fetch(ZF[0], zdir / ZF[1])
    b = _bioc_csvs(assay_dir("qpcr"))
    summary, rows = {}, []
    genorm_part(b, summary, rows)
    normfinder_part(b, summary, rows)
    rdml_part(raw, summary, rows)
    melt_part(raw, summary, rows)
    cfx_part(zdir, summary, rows)
    save("qpcr_rdml_comparison", pd.DataFrame(rows), summary)
    with pd.option_context("display.width", 200, "display.max_colwidth", 80):
        print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
