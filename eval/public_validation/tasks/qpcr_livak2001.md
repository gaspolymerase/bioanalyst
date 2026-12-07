# qPCR analysis task (public data: Livak & Schmittgen 2001)

`livak_ct1_results.csv` is a results table of one TaqMan run: total RNA from human brain and
kidney, c-myc (target) and GAPDH (reference) amplified in separate wells, six wells per tissue
and gene (technical replicates of one RNA per tissue). `livak_ct2_results.csv` is the same
experiment with c-myc and GAPDH multiplexed in one well. `livak_ct3_results.csv` holds a
dilution series of the same cDNA (1 to 0.01, triplicate wells, task STANDARD).

Report c-myc expression in kidney relative to brain, normalized to GAPDH, and say whether the
target and reference amplify with similar efficiency.
