# edger_ql vs edgeR

A check of `benchanalyst.assays.omics_de.edger_ql` against edgeR itself (`estimateDisp(robust=TRUE)` →
`glmQLFit(robust=TRUE, legacy=TRUE)` → `glmQLFTest`). The port follows edgeR's classic (legacy) QL pipeline, not the
edgeR 4 default (`legacy=FALSE`).

    # R + edgeR from bioconda (CRAN/Bioconductor need not be reachable)
    micromamba create -p ./r -c conda-forge -c bioconda r-base bioconductor-edger
    for cfg in "1 3" "2 4" "3 2"; do set -- $cfg; mkdir -p s$1
      .venv/bin/python eval/recent_papers/edger_ql_check/sim.py s$1 $1 $2      # seed, samples per group
      ./r/bin/Rscript eval/recent_papers/edger_ql_check/run.R s$1 $2
    done
    .venv/bin/python eval/recent_papers/edger_ql_check/cmp.py s1 s2 s3

Simulated negative-binomial counts: 3,000 genes, 300 changed, 20 with a group of zeros, library factors 1 (the model
is compared, not TMM).

Result (2026-12-28, edgeR 4.10.7), 2–4 samples per group:

| samples/group | genes | FDR<0.05 port / edgeR / both | max abs logFC diff | trended dispersion rel. diff, median (p95) | F rel. diff, median (p95) | Spearman of p |
|---|---|---|---|---|---|---|
| 3 | 2,889 | 202 / 202 / 202 | 0.007 | 1.2% (4.9%) | 0.34% (1.6%) | 0.99999 |
| 4 | 2,860 | 344 / 344 / 344 | 0.007 | 1.1% (5.5%) | 0.34% (1.8%) | 0.99999 |
| 2 | 2,904 | 170 / 170 / 170 | 0.004 | 1.2% (4.5%) | 0.29% (1.3%) | 0.99999 |

The largest relative F differences are at F ≈ 0 (p ≈ 0.99). The residual gap is in the dispersion trend
(estimateDisp's grid and locfit smoothing are reproduced approximately).
