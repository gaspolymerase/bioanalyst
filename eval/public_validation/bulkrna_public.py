"""Bulk RNA-seq on public counts with published reference analyses (no model, no agent):

1. pasilla (Brooks et al. 2011; Bioconductor package pasilla, also shipped in DESeq2's extdata): the DESeq2 vignette
   (DESeq2 1.54.0) prints the numbers of genes at padj < 0.1 and < 0.05 for design ~ condition after keeping genes
   with >= 10 reads in >= 3 samples, and LFC / lfcSE / stat / p / padj for 10 genes (and 6 genes for ~ type +
   condition). Our NB GLM (omics_de.nb_glm, median-of-ratios size factors, Cook's distances, independent filtering)
   is compared with those, and BenchAnalyst's default pipeline (BulkSession: filterByExpr, TMM, limma-voom) is run
   on the same file for the cross-method agreement.
2. RNAseq123 (Law et al. 2016, F1000Research; GEO GSE63310, 9 mouse mammary samples, 3 cell types, 3 lanes): the
   workflow (limma 4.0.0, edgeR 5.0.0) prints the genes kept by filterByExpr, the TMM factors and the numbers of
   genes up/down per contrast after voom + lmFit + contrasts.fit + eBayes (BH 0.05) and after treat(lfc = 1), for
   design ~ 0 + group + lane. The same steps with omics_de.

    cd project && PYTHONPATH=. .venv/bin/python eval/public_validation/bulkrna_public.py

Data: OMICS_SCRATCH (default ~/Code/cs2680-scratch/public-omics), downloaded when missing:
pasilla/pasilla_gene_counts.tsv and pasilla_sample_annotation.csv (Bioconductor pasilla, LGPL), rnaseq123/GSM*.txt
(GEO GSE63310_RAW.tar, public). Writes results/bulkrna_public.json.
"""

import json
import math
import os
import sys
import tarfile
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import fetch, save  # noqa: E402

from benchanalyst.artifacts import ArtifactStore  # noqa: E402
from benchanalyst.assays import bulkrna  # noqa: E402
from benchanalyst.assays import omics_de as ode  # noqa: E402

SCRATCH = Path(os.environ.get("OMICS_SCRATCH", Path.home() / "Code" / "cs2680-scratch" / "public-omics"))
PASILLA_TAR = "https://bioconductor.org/packages/3.24/data/experiment/src/contrib/pasilla_1.42.0.tar.gz"
GEO_TAR = "https://www.ncbi.nlm.nih.gov/geo/download/?acc=GSE63310&format=file"
RNASEQ123_FILES = ["GSM1545535_10_6_5_11.txt", "GSM1545536_9_6_5_11.txt", "GSM1545538_purep53.txt",
                   "GSM1545539_JMS8-2.txt", "GSM1545540_JMS8-3.txt", "GSM1545541_JMS8-4.txt",
                   "GSM1545542_JMS8-5.txt", "GSM1545544_JMS9-P7c.txt", "GSM1545545_JMS9-P8c.txt"]

# the vignette's printed outputs (DESeq2 1.54.0, pasilla), design ~ condition
DESEQ2 = {"n_genes": 8148, "padj01_up": 533, "padj01_down": 536, "padj01": 1069, "padj005_up": 416,
          "padj005_down": 437, "padj005": 853, "outliers": 0, "low_counts": 0}
DESEQ2_GENES = {   # gene: (baseMean, log2FoldChange, lfcSE, stat, pvalue, padj)
    "FBgn0000008": (95.28865, 0.00399148, 0.225010, 0.0177391, 0.9858470, 0.996699),
    "FBgn0000017": (4359.09632, -0.23842494, 0.127094, -1.8759764, 0.0606585, 0.289604),
    "FBgn0000018": (419.06811, -0.10185506, 0.146568, -0.6949338, 0.4870968, 0.822681),
    "FBgn0000024": (6.41105, 0.21429657, 0.691557, 0.3098756, 0.7566555, 0.939146),
    "FBgn0000032": (990.79225, -0.08896298, 0.146253, -0.6082822, 0.5430003, 0.848881),
    "FBgn0261564": (1160.028, -0.0857255, 0.108354, -0.7911643, 0.4288481, 0.789246),
    "FBgn0261565": (620.388, -0.2943294, 0.140496, -2.0949303, 0.0361772, 0.206423),
    "FBgn0261570": (3212.969, 0.2971841, 0.126742, 2.3447877, 0.0190379, 0.133380),
    "FBgn0261573": (2243.936, 0.0146611, 0.111365, 0.1316493, 0.8952617, 0.977565),
    "FBgn0261574": (4863.807, 0.0179729, 0.194137, 0.0925784, 0.9262385, 0.986726)}
DESEQ2_MF = {  # ~ type + condition: gene: (log2FoldChange, lfcSE, pvalue, padj)
    "FBgn0000008": (-0.0390130, 0.218997, 0.8586100, 0.947833), "FBgn0000017": (-0.2548984, 0.113535, 0.0247617, 0.131475),
    "FBgn0000018": (-0.0625571, 0.129956, 0.6302523, 0.852180), "FBgn0000024": (0.3097331, 0.750231, 0.6797164, 0.877741),
    "FBgn0000032": (-0.0465134, 0.120215, 0.6988171, 0.886082), "FBgn0000037": (0.4541562, 0.523436, 0.3855893, 0.691941)}
DESEQ2_DISP = {"FBgn0000008": 0.03082228, "FBgn0000017": 0.01305447, "FBgn0000018": 0.01518649,   # dispersions(dds)
               "FBgn0000024": 0.23983770, "FBgn0000032": 0.01654718, "FBgn0000037": 0.12963629}
DESEQ2_TREND = {"asymptDisp": 0.01377513, "extraPois": 2.88413302, "varLogDispEsts": 1.025797, "dispPriorVar": 0.5354389}
# RNAseq123 (limma 4.0.0, edgeR 5.0.0)
LIMMA = {"n_raw": 27179, "n_kept": 16624,
         "norm_factors": [0.894, 1.025, 1.046, 1.046, 1.016, 0.922, 0.996, 1.086, 0.984],
         "efit": {"BasalvsLP": (4646, 7118, 4860), "BasalvsML": (4936, 7008, 4680), "LPvsML": (3141, 10953, 2530)},
         "treat": {"BasalvsLP": (1633, 12977, 2014), "BasalvsML": (1777, 12793, 2054), "LPvsML": (223, 16211, 190)},
         "de_common_treat": 2782}


def data():
    pas = SCRATCH / "pasilla"
    want = ("pasilla_gene_counts.tsv", "pasilla_sample_annotation.csv")
    if not all((pas / f).exists() for f in want):
        tar = fetch(PASILLA_TAR, pas / "_tarball" / "pasilla_1.42.0.tar.gz")
        with tarfile.open(tar) as t:
            for f in want:
                m = t.getmember(f"pasilla/inst/extdata/{f}")
                (pas / f).write_bytes(t.extractfile(m).read())
    r = SCRATCH / "rnaseq123"
    if not all((r / f).exists() for f in RNASEQ123_FILES):
        tar = fetch(GEO_TAR, r / "_tar" / "GSE63310_RAW.tar")
        with tarfile.open(tar) as t:
            for m in t.getmembers():
                base = m.name[:-3] if m.name.endswith(".gz") else m.name
                if base in RNASEQ123_FILES:
                    t.extract(m, r, filter="data")
                    if m.name.endswith(".gz"):
                        import gzip
                        (r / base).write_bytes(gzip.open(r / m.name).read())
    return pas, r


def pasilla(pas):
    C = pd.read_csv(pas / "pasilla_gene_counts.tsv", sep="\t", index_col="gene_id")
    ann = pd.read_csv(pas / "pasilla_sample_annotation.csv", index_col=0)
    ann.index = [i.removesuffix("fb") for i in ann.index]
    ann = ann.loc[C.columns]
    keep = (C >= 10).sum(axis=1) >= 3                       # the vignette's pre-filter
    Ck = C[keep]
    out = {"n_genes": int(keep.sum())}
    info = pd.DataFrame({"condition": ann["condition"], "type": ann["type"].str.replace("-.*", "", regex=True)},
                        index=C.columns)
    sf = ode.size_factors(Ck.to_numpy(float))
    res = {}
    for name, cov in (("condition", ()), ("type_condition", ("type",))):
        d = ode.build_design(info, "condition", levels=["untreated", "treated"], covariates=cov)
        X = d.X[[d.samples.index(s) for s in C.columns]]
        tabs, inf = ode.nb_glm(Ck.to_numpy(float), X, np.log(sf), {"tc": d.contrast("treated", "untreated")},
                               size_factors=sf)
        t = tabs["tc"]
        t.index = Ck.index
        for alpha in (0.1, 0.05):
            padj, thr, theta = ode.independent_filter_padj(t["p"].to_numpy(), t["base_mean"].to_numpy(), alpha=alpha)
            t[f"padj_{alpha}"] = padj
        res[name] = (t, inf)
    t, inf = res["condition"]
    for alpha, key in ((0.1, "padj01"), (0.05, "padj005")):
        sig = t[f"padj_{alpha}"] < alpha
        out[f"{key}_up"] = int((sig & (t["log2fc"] > 0)).sum())
        out[f"{key}_down"] = int((sig & (t["log2fc"] < 0)).sum())
        out[key] = int(sig.sum())
    out["outliers"] = int(t["cooks_outlier"].sum())
    out["low_counts"] = int((t["padj_0.1"].isna() & t["p"].notna()).sum())    # removed by independent filtering
    out["dispersion"] = {k: v for k, v in inf.items() if k != "cooks_cutoff"}
    genes = []
    for g, (bm, lfc, se, st, p, q) in DESEQ2_GENES.items():
        r = t.loc[g]
        genes.append({"gene": g, "baseMean": [round(r.base_mean, 4), bm], "log2FC": [round(r.log2fc, 5), lfc],
                      "lfcSE": [round(r.se, 5), se], "p": [float(f"{r.p:.4g}"), p], "padj": [float(f"{r['padj_0.1']:.4g}"), q]})
    out["genes"] = genes
    out["dispersions_first6"] = [{"gene": g, "ours": round(float(t.loc[g, "dispersion"]), 5), "deseq2": v}
                                 for g, v in DESEQ2_DISP.items()]
    out["dispersion_trend_deseq2"] = DESEQ2_TREND
    a = np.array([[x["log2FC"][0], x["log2FC"][1], x["lfcSE"][0], x["lfcSE"][1], x["p"][0], x["p"][1]] for x in genes])
    out["genes_summary"] = {"max_abs_lfc_diff": round(float(np.max(np.abs(a[:, 0] - a[:, 1]))), 4),
                            "median_rel_se_diff": round(float(np.median(np.abs(a[:, 2] / a[:, 3] - 1))), 4),
                            "max_abs_p_diff": round(float(np.max(np.abs(a[:, 4] - a[:, 5]))), 4),
                            "basemean_max_rel_diff": round(float(max(abs(x["baseMean"][0] / x["baseMean"][1] - 1)
                                                                     for x in genes)), 6)}
    tm, _ = res["type_condition"]
    mf = []
    for g, (lfc, se, p, q) in DESEQ2_MF.items():
        r = tm.loc[g]
        mf.append({"gene": g, "log2FC": [round(r.log2fc, 5), lfc], "lfcSE": [round(r.se, 5), se],
                   "p": [float(f"{r.p:.4g}"), p], "padj": [float(f"{r['padj_0.1']:.4g}"), q]})
    out["type_condition_genes"] = mf
    sig_mf = tm["padj_0.1"] < 0.1
    out["type_condition_padj01"] = int(sig_mf.sum())
    # BenchAnalyst's default pipeline on the same file (filterByExpr, TMM, limma-voom), through the session
    tmp = SCRATCH / "pasilla" / "_run"
    s = bulkrna.BulkSession(ArtifactStore(tmp))
    sheet = info.assign(sample=info.index)[["sample", "condition", "type"]]
    sheet.to_csv(pas / "_sheet.csv", index=False)
    s.load(["pasilla_gene_counts.tsv"], resolve=lambda n: pas / n, sample_sheet="_sheet.csv", organism="other")
    s.filter(group_field="condition")
    s.normalize()
    voom_out = {}
    for meth in ("voom", "nb_glm"):
        r = s.de("condition", method=meth, levels=["untreated"])
        k = r["contrasts"][0]["key"]
        tv = s.de_runs[k]["table"].set_index("feature")
        sig_v = set(tv.index[tv["fdr"] < 0.1])
        sig_d = set(t.index[t["padj_0.1"] < 0.1])
        both = tv.index.intersection(t.index)
        voom_out[meth] = {"genes_tested": int(tv["p"].notna().sum()), "fdr01": len(sig_v),
                          "overlap_with_nb_glm_on_vignette_filter": len(sig_v & sig_d),
                          "lfc_correlation": round(float(np.corrcoef(tv.loc[both, "log2fc"].fillna(0),
                                                                      t.loc[both, "log2fc"].fillna(0))[0, 1]), 4)}
    out["benchanalyst_default"] = voom_out
    return out


def rnaseq123(r):
    cols = []
    for f in RNASEQ123_FILES:
        d = pd.read_csv(r / f, sep="\t", index_col=0)["Count"]
        cols.append(d.rename(f[11:-4]))
    C = pd.concat(cols, axis=1)
    out = {"n_raw": int(C.shape[0])}
    group = ["LP", "ML", "Basal", "Basal", "ML", "LP", "Basal", "ML", "LP"]
    lane = ["L004"] * 3 + ["L006"] * 4 + ["L008"] * 2
    keep, fi = ode.filter_by_expr(C.to_numpy(float), group=group)
    Ck = C[keep].to_numpy(float)
    out["n_kept"] = int(keep.sum())
    f = ode.tmm_factors(Ck)
    out["norm_factors"] = [round(float(x), 3) for x in f]
    info = pd.DataFrame({"group": group, "lane": lane}, index=C.columns)
    d = ode.build_design(info, "group", levels=["Basal", "LP", "ML"], covariates=["lane"])
    lib = Ck.sum(0) * f
    y, w, vi = ode.voom(Ck, d.X, lib)
    out["voom_span"] = round(float(vi["span"]), 3)
    fit = ode.lm_fit(y, d.X, w)
    eb = ode.ebayes(fit)
    out["prior_df"] = round(float(eb.df_prior), 3)
    efit, treat = {}, {}
    sig_treat = {}
    for name, (b, a) in {"BasalvsLP": ("Basal", "LP"), "BasalvsML": ("Basal", "ML"), "LPvsML": ("LP", "ML")}.items():
        res = ode.contrast_table(fit, eb, d.contrast(b, a))
        sig = res["fdr"] < 0.05
        efit[name] = (int((sig & (res["log2fc"] < 0)).sum()), int((~sig).sum()), int((sig & (res["log2fc"] > 0)).sum()))
        # limma's treat(lfc = 1): p-value for |log2FC| > 1
        ac = res["log2fc"].abs()
        tr, tl = (ac - 1) / res["se"], (ac + 1) / res["se"]
        p = stats.t.sf(tr, res["df"]) + stats.t.sf(tl, res["df"])
        padj = ode.bh(np.asarray(p, float))
        st = padj < 0.05
        treat[name] = (int((st & (res["log2fc"] < 0)).sum()), int((~st).sum()), int((st & (res["log2fc"] > 0)).sum()))
        sig_treat[name] = np.sign(res["log2fc"].to_numpy()) * st
    out["efit"] = efit
    out["treat"] = treat
    out["de_common_treat"] = int(((sig_treat["BasalvsLP"] != 0) & (sig_treat["BasalvsML"] != 0)).sum())
    return out


def main():
    pas, r = data()
    p = pasilla(pas)
    q = rnaseq123(r)
    report = {"pasilla": {"ours": p, "deseq2_vignette": DESEQ2}, "rnaseq123": {"ours": q, "published": LIMMA}}
    save("bulkrna_public", obj=report)
    print(json.dumps({"pasilla": {k: (p[k], DESEQ2[k]) for k in DESEQ2}, "pasilla_genes": p["genes_summary"],
                      "pasilla_default": p["benchanalyst_default"], "type_condition_padj01": p["type_condition_padj01"],
                      "rnaseq123": {k: (q[k], LIMMA[k]) for k in LIMMA}, "voom_span": q["voom_span"]}, indent=1,
                     default=str))


if __name__ == "__main__":
    main()
