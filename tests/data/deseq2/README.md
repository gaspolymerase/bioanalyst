`sim_counts.csv`: 1,500 genes x 7 samples (c0-c3 control, t0-t2 treated) drawn from a negative binomial with
dispersion 0.03 + 1.5 / mean, 12% of genes changed (numpy `default_rng(2026)`; see `tests/test_claude_fixes.py`).
`sim_deseq2_*.csv`: DESeq2 1.52.0 on it (`~ group`, genes with at least 10 reads in total, default `DESeq()` and
`results()`), the reference that `omics_de.nb_glm` is checked against.
