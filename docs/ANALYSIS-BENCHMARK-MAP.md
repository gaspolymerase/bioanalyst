# What BenchAnalyst analyses, which parts are standard processing, and what can be benchmarked (2026-12-04)

## Kinds of step, and evidence levels

**Two kinds of step in every analysis:**
- **Standard processing:** a defined method gives one right answer once its inputs are fixed (compensation, a 4PL fit, ΔΔCt, Kaplan-Meier). A benchmark checks correctness against a reference implementation or published values. It builds trust, but it barely separates good systems from bad ones.
- **Judgement steps:** choices where analysts, and agents, differ (where to gate, which threshold, which reference genes, how to name clusters, which wells to exclude). This is where BenchAnalyst's tools, checks and reviews matter, and where a benchmark against ground truth separates systems.

**Evidence levels (the poster's three rows):**
1. Compared with other systems, with the real model.
2. Real model, checked against published results.
3. Tools only, checked against published or vendor values.

## The map

| Experiment | Analyses supported | Standard processing | Judgement steps | Evidence now | Benchmark that can be made (data, truth, metric) |
|---|---|---|---|---|---|
| Flow cytometry | panel, compensation, arcsinh/log, threshold and 2-D gates, unions, GMM clusters, frequencies, per-event labels | compensation, transforms, frequencies from gates | gate placement (thresholds, polygons), population definitions, spotting swapped stains | 1 (HSCT FlowRepository, planted set; vs sandbox, Biomni, CC) | done: gating F1 vs manual gates. Possible: rare populations (< 1%, weak now) |
| ELISA | blank, 4PL (1/y²), quantifiable range, dilution, <LLOQ/>ULOQ | blank, 4PL fit, back-calculation | range and LLOQ rule, replicate outliers, refusing swapped standards | 1 (5 plates, planted problems; vs CC, Biomni) | done: concentration error and planted-problem detection |
| Plate reader | dose-response (IC50/EC50, relative/absolute), BCA/Bradford, dual-luciferase, kinetics (Vmax, lag, growth rate, doubling time), Z' | normalization, 4PL fit, standard-curve back-calculation, Vmax | plateaus and fixed parameters, outlier wells, which IC50 definition, kinetic window | 2 (GDSC2 IC50 r 0.975 absolute; dual-luciferase; BCA) | **head-to-head vs CC on GDSC2 plates (IC50 vs GDSC)** |
| qPCR | QC, efficiencies, Livak / Pfaffl / qbase, geNorm reference choice, melt checks, LOQ | ΔΔCt, Pfaffl, efficiency from standards | reference genes, outlier replicates, melt-curve rejection | 2 (Livak 2001, Yuan 2006 within 0.7%; Vandesompele) | **head-to-head vs CC (fold change vs published)** |
| Western blot | lanes, background (rolling ball / border), band integration, loading or total-protein normalization, linear range, saturation | background subtraction, integration, normalization arithmetic | lane and box placement, linear range, saturated or film data | 2 (LI-COR cPARP blots and total protein) | **head-to-head vs CC (ratios vs the published or vendor values)** |
| Immunofluorescence | flat-field, nuclei, per-cell intensities, marker calls, translocation ratio, Z'/SSMD, Pearson/Manders with Costes | intensities, ratios, correlation coefficients | segmentation, positivity thresholds, flat-field use | 2 (BBBC013 translocation, CBS colocalization) | **head-to-head vs CC (BBBC013 Z', CBS Pearson vs truth)** |
| Brightfield IHC | H-DAB deconvolution, nuclei, positive cells, stained area, densities | colour deconvolution, area and density arithmetic | stained cells vs nuclei, threshold, tiles and regions | 1 (SEA-AD NeuN vs HALO; round 2: BA better than sandbox, Biomni and CC) | done |
| 3-D z-stacks | per-plane QC, projections, 3-D nuclei, volumes, positive calls, 3-D spots | projections, volume and surface measures | segmentation parameters, anisotropy handling | 3 (BBBC024: 600/600 nuclei, F1 1.0) | **real-model runs on BBBC024 (count, F1)** |
| scRNA-seq | QC, doublets, normalization, HVG, PCA, Leiden, ComBat, markers, annotation (+ subtypes, CNV malignancy, CellTypist evidence), pseudobulk DE, composition | QC metrics, normalization, PCA, clustering, DE arithmetic | QC thresholds, resolution, **naming the cell types** (the deciding step) | 1 (3 registered rounds; beats sandbox and Biomni; CC leads on naming) | done; next: Qwen4 (30 seen sets, tonight) |
| Bulk RNA-seq | filterByExpr, TMM / median of ratios, QC, limma-voom / limma-trend / NB GLM, any design, CIs, GSEA/ORA | the pipeline once the design is fixed | design and contrasts from the sheet, outlier samples, spotting TPM given as counts | 3 (RNAseq123 identical to limma/edgeR; pasilla close to DESeq2) | **real-model runs (DE gene counts vs the published workflow)** |
| Proteomics | filtering, valid values, log2, normalization, missingness, explicit imputation with sensitivity rerun, TMT, limma-trend | filtering, log, limma arithmetic | imputation choice, filters, normalization when already normalized | 3 (mixed-proteome ratios recovered) | **real-model runs (log-ratios per species vs the known mix)** |
| Multiplex immunoassay | readers (xPONENT, Bio-Plex, MSD, LEGENDplex), 4PL/5PL per analyte, range from recovery and CV, never extrapolated | curve fit, back-calculation | model choice per analyte, range, excluding analytes (low beads, hook) | 3 (93.6% of 7,377 xPONENT samples within 20% of the vendor) | **real-model runs (concentrations vs the vendor's)** |
| DNA gels | lanes, bands, ladder matching and fit, smile correction, sizes with uncertainty, genotype calls, digests | ladder fit and sizing | lane and band detection, ladder alignment, genotype calls | 3 (GelGenie, 1.3% median error; not held-out) | **real-model runs (sizes vs ladder truth)**; genotype calls need a public set with stated genotypes (none found) |
| Survival / tumour growth | KM, log-rank, Cox with PH test; volumes, two growth views, TGI, mixed model, time to volume | KM, log-rank, Cox, volume formula | event/censor coding, endpoints, dropout handling, TGI day | 3 (49/49 values match R `survival`) | **real-model runs (lung: log-rank 10.3, HR 0.588)** |
| Calcium imaging | motion correction, ROIs, neuropil, ΔF/F, events, stimulus, synchrony | ΔF/F, event arithmetic | ROI detection (weak), thresholds | 3, weak (Neurofinder recall 0.20) | real-model run possible; the ROI method is the limit, not the agent |
| Group statistics | Welch t, ANOVA + Tukey, paired t, mixed model, effect sizes, CIs | all of it | the test from the design (pairing, repeats) | covered inside every assay | (no separate benchmark) |

## What can be done before the Monday 2026-12-07 9:00 reprint

1. **Move the six tools-only assays to level 2** (3-D, survival, multiplex, DNA gels, bulk RNA-seq, proteomics), plus calcium for completeness.
   - **How:** the real model runs on the public data already gathered for the hands-on demo (`~/Code/cs2680-scratch/demo-real/`, answers kept apart), 3 runs each, scored against the published or vendor values.
   - **Cost:** about 2-3 GPU hours after tonight's Qwen4 run frees the GPU.
   - **Feasibility:** high, on Saturday 2026-12-05.
2. **Exploratory head-to-head with Claude Code** on level-2 assays (qPCR, plate reader, western blot, immunofluorescence) and on the new assays, using the same public tasks.
   - **Cost:** about 30-40 CC runs (5-10 min each now), 4-6 hours of the subscription.
   - **Feasibility:** Saturday or Sunday.
   - **Caveat:** these public sets were used to develop and fix BenchAnalyst's modules, and some published results (e.g. Livak 2001) may be known to a frontier model. This is development data for both sides, labelled exploratory, not a registered result.
3. **Not before Monday:** fresh held-out data for the new assays (needs new public sets with truth that were never used in development), the vision test, and a round 4.

Generated from `docs/CAPABILITIES.md`, `eval/PUBLIC-VALIDATION.md`, `eval/PUBLIC-AGENT.md` and the confirmatory results.
