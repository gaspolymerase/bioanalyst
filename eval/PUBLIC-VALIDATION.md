# Public-data validation of the four new assay modules

Date: 2026-11-23. Until now the qPCR, plate-reader, western blot and immunofluorescence modules had
been tested only on synthetic data. Here each module was run directly (Python calls to its session
class; no model, no agent) on public real data, and its numbers were compared with the published
ones. The scripts are in `eval/public_validation/`. Each one downloads its data into
`~/Code/cs2680-scratch/public-validation/<assay>/` (outside the repo; set `PV_SCRATCH` to move it), writes
the converted inputs to `converted/` there, and writes small result tables to
`eval/public_validation/results/`. The experiment sheets are in `eval/public_validation/tasks/`.

    cd project && PYTHONPATH=. .venv/bin/python eval/public_validation/qpcr_public.py          # seconds
    PYTHONPATH=. .venv/bin/python eval/public_validation/qpcr_rdml_public.py                   # ~15 s (Rscript once)
    PYTHONPATH=. .venv/bin/python eval/public_validation/westernblot_public.py                 # ~1 min
    PYTHONPATH=. .venv/bin/python eval/public_validation/westernblot_tp_public.py              # ~30 s (total protein, linear range)
    PYTHONPATH=. .venv/bin/python eval/public_validation/platereader_gdsc.py 4                 # ~12 min (4 plates)
    PYTHONPATH=. .venv/bin/python eval/public_validation/platereader_public.py                 # seconds (luciferase, BCA)
    PYTHONPATH=. .venv/bin/python eval/public_validation/if_bbbc013.py                         # ~10 min
    PYTHONPATH=. .venv/bin/python eval/public_validation/if_bbbc013_v2.py                      # ~15 min (after if_bbbc013.py)
    PYTHONPATH=. .venv/bin/python eval/public_validation/if_bbbc013_flatfield_posthoc.py       # ~10 min
    PYTHONPATH=. .venv/bin/python eval/public_validation/if_cbs_coloc.py                       # ~2 min
    PYTHONPATH=. .venv/bin/python eval/public_validation/gel_gelgenie.py                       # ~2 min (DNA gels)
    PYTHONPATH=. .venv/bin/python eval/public_validation/survival_r.py                         # seconds (R survival data)
    PYTHONPATH=. .venv/bin/python eval/public_validation/bulkrna_public.py                     # seconds (pasilla, RNAseq123)
    PYTHONPATH=. .venv/bin/python eval/public_validation/proteomics_hye.py                     # ~1 min (3 HYE benchmarks)

## Summary

| assay | public data | compared with | agreement |
|---|---|---|---|
| qPCR | Livak & Schmittgen 2001 Ct tables; Yuan et al. 2006 Ct table (48 wells) | published ddCt, fold changes, CI, dCt-slope | fold change 5.64 vs 5.6 (0.7%) and 5.78 vs 5.77 (0.1%); dCt slope 0.0471 vs 0.0471; Yuan ddCt -0.6848 vs -0.6848, 95% CI within 0.3% |
| qPCR, round 2 | Vandesompele 2002 (10 genes x 85 samples); Andersen 2004 colon/bladder; StepOne RDML 1.0; RDML-tools melt test set; 12 RDML files (v1.0-1.4); a Bio-Rad CFX export | geNorm Table 3; NormFinder (NormqPCR, And04 Fig. 1); instrument efficiency and quantities; RDML-tools Tm | geNorm ranking identical in 5/5 tissues and genes needed (V < 0.15) 5/5; NormFinder within 5e-8, best bladder pair = published; StepOne efficiency 93.910 vs 93.912%, quantities within 0.006%; melt Tm 98% within 0.5 degC (median 0.29) |
| plate reader | GDSC2 raw CellTiter-Glo plates (4 plates, 327 cell line x drug curves) | GDSC2 published IC50s (NLME fits) | relative IC50, both in range (n = 62): r = 0.94 on log10 IC50, median 1.44-fold apart, 73% within 2-fold, 84% within 3-fold; range calls consistent in 87% of 317 claims. Absolute IC50 (what GDSC reports): r = 0.975, median 1.22-fold, 85% / 94% within 2- / 3-fold, 92% consistent |
| plate reader: dual-luciferase | Zenodo 7396253 (Loughran et al. NAR 2022), raw firefly/renilla RLU, 42 constructs x 3 replicates | the authors' % readthrough (spreadsheet formulas) | Figure 1: max 0.036% difference (n = 51); Figure 2: max 0.047% once the workbook's 3-well AVERAGE ranges are matched (n = 75) |
| plate reader: BCA | Figshare 10.26180/32609382 (Pierce BCA plate, 9 standards, 10 samples) | the author's linear-fit concentrations | slope/intercept 0.999623/0.139048 vs 0.9996/0.139; concentrations within 0.04% |
| western blot | LI-COR Odyssey scans of three cPARP blots (27 lanes), Mendeley vwcy56z5jh | the authors' Image Studio band signals | r = 0.998-0.9997 per blot; lane values relative to lanes 1-3: median difference 3-19% per blot (rolling ball), 1.7-5.8% with Image Studio's border-median background (now available, reproduces Image Studio's Signal exactly on the authors' shapes) |
| western blot, total protein | the same membranes' REVERT 700 scans (separate scans, lanes 7-66 px apart) | the authors' REVERT-normalized cPARP (Image Studio) | lanes registered without help (boxes 0-3 px from the authors'); normalized cPARP median difference 2.7-5.6% (automatic rows), 1.7-5.0% (the authors' row span), r 0.983-0.999 |
| immunofluorescence | BBBC013 FKHR-GFP translocation (96 wells, 18,874 cells) | published Z' (CellProfiler) 0.91 (both), 0.94, 0.90 | first run: Z' 0.64 / 0.76 / 0.52 at best. Re-run with the new translocation readout (parameters fixed before running): Z' 0.69 (both) / 0.74 (wortmannin) / 0.61 (LY294002), EC50 12.3 nM / 5.4 uM, R^2 0.98. Still below the published window; flat-field correction is not the reason (see 4b) |
| colocalization | Colocalization Benchmark Source (CBS), 30 simulated images with known colocalization 0-0.9 | the known degree of colocalization | Pearson's r within 0.015 of the truth in all 30 (mean error 0.005, slope 0.99-1.00). Manders' M1/M2 rise with it (no truth value for them) |
| 3-D nuclei (z-stacks) | BBBC024 synthetic 3-D HL60 nuclei, high SNR, 0% and 50% clustered (60 stacks, 1,200 nuclei) | ground-truth label stacks | count 600/600 and 599/600; F1 at IoU 0.5 1.000 and 0.999; mean IoU 0.87; volumes 4% small (median per stack), parameters fixed before running (section 5) |
| survival | R survival 3.8-13 bundled data: lung, veteran, aml | R's printed output (saved test output, vignettes) | 49 of 49 values agree at R's precision: lung log-rank by sex 10.33 (R 10.3), Cox coefficient -0.5310 / HR 0.5880 (R -0.531 / 0.588), all 11 printed KM medians with CIs, Greenwood table within rounding, cox.zph on lung and veteran to every printed digit, concordance, aml log-rank (section 6) |
| calcium imaging ROIs | Neurofinder 00.00 (two-photon GCaMP6s, 3,024 frames, 330 annotated cells) | manual ROI annotations | with Cellpose-SAM (method `cellpose`, the default when cellpose is installed): recall 0.58, precision 0.71, F1 0.64 (run 4, 2026-12-13; F1 0.49 at IoU 0.5); without it (`correlation`): F1 0.37 (run 3 on 2026-12-11: 0.35; first runs 0.26) (centroids within 5 px); parameters fixed before running; a first run failed on 61 blank frames, fixed with a new check, no ROI parameter changed (section 7). Dedicated tools (suite2p/CaImAn) not run |
| multiplex immunoassays | 41 public xPONENT exports (drLumi, CDC shinyMBA, bewell, SQA-Quantist), 2 Bio-Plex Manager exports, LEGENDplex FCS (beadplexr) | the vendor software's own concentrations; beadplexr's bead medians | 6,905 of 7,377 xPONENT samples (93.6%) within 20%, every vendor-censored sample also censored, our range narrower (fewer numbers, never more); Bio-Plex 502 of 502 within 10%; LEGENDplex bead medians 97.9% within 10%; LEGENDplex and MSD standard curves not validated (section 8) |
| DNA gel sizing | GelGenie quantitation ladder gels (15 gels, Invitrogen 1 Kb Plus, Zenodo 14641949) | ladder sizes of inner lanes sized against the two edge ladders | median absolute error 1.3%, 91% of 2,077 bands within 10%; not held-out (matching rules changed while looking at gels 1 and 4); genotype calls and digests on synthetic gels only (section 9) |
| bulk RNA-seq | RNAseq123 (GEO GSE63310, 9 samples, 3 cell types, 3 lanes); pasilla (7 samples) | the workflow's printed limma 4.0.0 / edgeR 5.0.0 output; the DESeq2 1.54.0 vignette's printed results | RNAseq123 identical: 16,624 genes kept by filterByExpr, all 9 TMM factors, voom span 0.401, every decideTests count of the 3 contrasts (eBayes and treat, lfc = 1) and the 2,782 shared genes. pasilla NB GLM: 1,171 vs 1,069 genes at padj < 0.1 (+9.5%), 938 vs 853 at 0.05; size factors identical, log2FC of 8 of 10 printed genes within 0.0002, SEs median -3% (lower dispersions for low-count genes) (section 10) |
| proteomics | three human/yeast/E. coli benchmarks from the engines' protein tables: SCIEX TripleTOF (LFQbench HYE124, MaxQuant/MaxDIA), timsTOF diaPASEF (MaxDIA), Exploris 480 (DIA-NN) | the known mixing ratios | median log2(A/B) within 0.04 / 0.08 of the expected 0, +1, -2 in the two MaxQuant tables; the DIA-NN table compresses (+0.85 for +1, -1.15 for -1) with human at +0.02; human proteins called at FDR 0.05: 6.8% / 23% / 12% (technical replicates make small shifts significant), 1.1-1.2% with a log2 FC cut-off of 0.5; imputation-driven hits all flagged (section 11) |

Module fixes made (each with a test that reproduces the real-data case; all 124 tests passed then, 167 after the image additions of section 4b):

1. **Plate reader: 1536-well plates** (GDSC): the module accepted only 96/384 wells (rows A-P).
   It now reads rows A-Z and AA-AF and 48 columns in long tables and grids, and edge QC knows the 1536 format.
2. **Plate reader: no IC50 number without a curve**: on single-well GDSC titrations, inactive drugs got
   in-range "IC50s" from step fits (Hill slope at its bound of 10, R^2 0.13-0.42). A fit with R^2 < 0.5 is
   now `no curve` (text "not determined"). A fit whose whole 10-90% transition falls between two adjacent
   doses is now `step`, reported as "between a and b uM". Both raise `plate.ic50_not_determined`.
3. **Western blot: lane finding next to a bright marker / off-comb wells**: a marker lane about 20x brighter
   than the sample lanes pushed weak sample lanes below the column-peak threshold. The regular lane grid then
   landed 8-15 px off the bands. With a lane count, the threshold is now also scaled to the median of the n
   strongest peaks. A lane with its own column peak within 0.35 pitch of the grid node is centred on that peak,
   and larger shifts are reported (`wb.uneven_lane_spacing`, info).
4. **Image module (IF): false QC failures on nuclear-only signal**: after translocation the FKHR-GFP signal
   sits in the nuclei, so the fluorescence "tissue" mask is little more than the nuclei. 47 of 96 wells were
   flagged `ihc.mostly_background`, 44 got `ihc.segmentation_failed` ("nuclei cover 91% of the tissue"), and
   the `failed_qc_included` warning listed them, all because of the biology. For fluorescence, the coverage
   check is now against the whole field, and a low signal fraction is `ihc.sparse_field` (info, not a QC failure).

## 1. qPCR (`qpcr.py`)

**Data.** CSV copies of published Ct tables come with the CRAN package `pcr` (Ahmed & Kim 2018, GPL-3,
github.com/MahShaaban/pcr, `inst/extdata/`):
- `ct1.csv`: Livak & Schmittgen 2001 (Methods 25:402-408). c-myc (target) and GAPDH (reference) in human
  brain and kidney, 6 wells each, in separate tubes. Published: kidney ddCt -2.50, c-myc 5.6-fold (range 5.3-6.0).
- `ct2.csv`: the same with c-myc and GAPDH multiplexed in one tube. Published: ddCt -2.53, 5.77-fold (5.23-6.37).
- Livak's validation table (average Ct of c-myc and GAPDH at 7 cDNA inputs, 1 to 0.01). Published: slope of
  dCt against log input = 0.0471. The averages were transcribed from the paper's table, as reproduced in the
  `pcr` vignette (Table 5; its last input is misprinted 0.02 for 0.01).
- `ct4_raw.tsv`: Yuan et al. 2006 (BMC Bioinformatics 7:85, CC BY 2.0), Table 1. Arabidopsis MT7 (target) and
  ubiquitin (reference) in control and treated plants: 4 cDNA dilutions x 3 wells for each gene and group.
  Published two-group t-test on dCt: ddCt -0.6848, SE 0.1303, p < 0.0001, CI (-0.955, -0.4147). The paper says
  the dilution slopes of all four gene x group series "do not differ from -1" (log2 scale).

**Data caveat found.** `ct3.csv` (the package's dilution series, 3 wells per input) is **not** the published
raw data: its per-input means differ from Livak's averages by up to 0.09 Ct, and its SDs do not match. It
looks regenerated from the table. So it was run only as a parsing check (dCt slope 0.0265), not compared
with 0.0471.

**Conversion.** Each Ct became one row of a QuantStudio-style results table (`[Results]`, Well Position,
Sample Name, Target Name, Task, CT, Quantity), with values unchanged. The papers give no plate positions,
so wells are numbered A1, A2, ... in table order. Multiplexed ct2 rows share a well. Dilution series are
task STANDARD with their quantities. The module needs at least one unknown sample beside a standards-only
plate, so one kidney well pair (or a dummy pair for Yuan's standards) is added; it does not enter any compared number.

**Parameters.** Reference GAPDH (UBQ for Yuan), control = brain (control group = control), method auto
(Livak was chosen, since no measured efficiency was out of range). Yuan: each dilution x replicate row is one
sample, as in the paper's t-test (12 vs 12); the design is two-group, so the module runs Welch's t-test on dCt.
The published values were known before running; no parameter was tuned afterwards.

**Results** (`results/qpcr_comparison.csv`)

| dataset | quantity | BenchAnalyst | published | rel. error |
|---|---|---|---|---|
| Livak ct1 | kidney ddCt / fold change | -2.495 / 5.637 | -2.50 / 5.6 | 0.2% / 0.7% |
| Livak ct1 | range 2^-(ddCt +- s) | 5.28-6.02 | 5.3-6.0 | |
| Livak ct2 (multiplex) | ddCt / fold change | -2.530 / 5.776 | -2.53 / 5.77 | 0.0% / 0.1% |
| Livak ct2 | range | 5.21-6.40 | 5.23-6.37 | |
| Livak dilution table | slope of dCt on log10 input | 0.0471 | 0.0471 | 0% |
| Livak dilution table | efficiency c-myc / GAPDH | 97.4% / 95.5% | (not reported) | |
| Yuan 2006 | ddCt, treated vs control | -0.6848 | -0.6848 | 0% |
| Yuan 2006 | 95% CI | (-0.9561, -0.4136) | (-0.955, -0.4147) | 0.1% / 0.3% (Welch vs pooled t) |
| Yuan 2006 | p | 3e-5 | < 0.0001 | agrees |
| Yuan 2006 | efficiency MT7 / UBQ, control | 94.1% / 96.0% | slope "not different from -1" | consistent (log2 slopes -1.045 / -1.030) |
| Yuan 2006 | efficiency MT7 / UBQ, treated | 104.2% / 100.4% | | consistent (log2 slopes -0.971 / -0.997) |

The range is computed from the module's replicate SDs: s = sqrt(SD_cmyc^2 + SD_GAPDH^2), as in Livak.

**QC findings and whether they make sense.**
- Livak ct1/ct2: none. That is right: replicate SDs are 0.06-0.15 Ct, there are no NTCs, and Ct is below 35.
- Yuan: `qpcr.unstable_reference` (warn). Ubiquitin mean Ct is 23.29 in control and 22.07 in treated
  samples (1.22 Ct apart), at the same nominal cDNA input. This is a real property of the dataset, not
  discussed in the paper: either the reference responds to treatment or the inputs differed. A reviewer
  would want to know it. (The group means include all dilutions, but the design is balanced across groups.)
- Yuan, control dilutions: `qpcr.standard_curve_poor_fit` for MT7 (R^2 0.979 < 0.98). This is borderline
  and correct by the rule.

**Failures/fixes.** None. Not validated in this round: a real instrument export file paired with published
results; the tables were converted, so the header and metadata parsing was exercised only on our own rendering
of the format. Section 1b adds real RDML files, a real CFX export, StepOne instrument values and absolute
quantification.

## 1b. qPCR, round 2: RDML, instrument exports, reference genes, melt curves (`qpcr.py`, `qpcr_io.py`, `qpcr_methods.py`)

Script `eval/public_validation/qpcr_rdml_public.py`; results `results/qpcr_rdml_comparison.{csv,json}` and
`results/qpcr_rdml_inventory.csv`. The module was extended first (RDML and instrument readers, melt curves,
geNorm/NormFinder, qbase-style error propagation, absolute quantification, inter-run calibration, outliers proposed
instead of dropped); then each part was run on the public data below with parameters fixed in advance.

**Data** (all downloaded into `SCRATCH/qpcr/`):
- RDML consortium example files (MIT): `rdml-tools/server/*.rdml` (absolute, relative, sample, melting-curve,
  two- and six-plate correction, LinRegPCR) and `rdmlpython/test/test_mca_{1,5}_raw_data.rdml` with RDML-tools'
  own melting-curve results (`test_mca_1_out_results.tsv`). From the R package RDML (PCRuniversum, MIT):
  `stepone_std.rdml` (Applied Biosystems StepOne, RDML 1.0), `BioRad_qPCR_melt.rdml` (CFX, 1.1),
  `lc96_bACTXY.rdml` (Roche LC96, 1.1).
- Zenodo 8313356 (CC BY 4.0), `qPCR_Male_14days_3.9-14.9.xlsx`: a real Bio-Rad CFX Manager 3.0 "Quantification Cq
  Results" export (zebrafish vtg1 and ef1a, EE2 vs DMSO; 54 wells).
- Bioconductor SLqPCR 1.78 `data(vandesompele)`: the Vandesompele et al. 2002 data set (10 candidate reference genes
  x 85 samples in 5 tissues: 34 neuroblastoma, 20 fibroblast, 13 leukocyte, 9 bone marrow, 9 normal pool), as
  relative quantities. NormqPCR 1.58 `data(Colon)`, `data(Bladder)`: the Andersen et al. 2004 data sets (13 genes x
  40 samples, normal vs cancer; 14 genes x 28 samples, 3 grades). The `.RData` files were turned into CSV with
  `Rscript` (`load` + `write.csv` only).

**Results**

| data | quantity | BenchAnalyst | reference | agreement |
|---|---|---|---|---|
| Vandesompele 2002, NB / FIB / LEU / BM / POOL | geNorm ranking of 10 genes | e.g. NB: GAPD, HPRT1 > SDHA > UBC > HMBS > YWHAZ > TBP > ACTB > RPL13A > B2M | Table 3 | identical in all 5 tissues |
| same | genes needed (first V_n/n+1 < 0.15, n >= 3) | 4 / 3 / 3 / 3 / 5 | text: NB one extra gene (4), pool two (5), others 3 | 5/5 |
| Andersen 2004 colon (2 groups) | NormFinder stability, 13 genes | UBC 0.1822 ... FLJ20030 0.3935 | NormqPCR vignette (stabMeasureRho) | max abs. difference 5.0e-8, same ranking |
| Andersen 2004 bladder (3 grades) | NormFinder stability, 14 genes | HSPCB 0.1540 ... ACTB 0.3497 | NormqPCR vignette | max abs. difference 4.0e-8, same ranking |
| Andersen 2004 bladder | NormFinder best pair | HSPCB + RPS13 (0.115) | paper Fig. 1 (as cited in NormqPCR) | same |
| StepOne RDML 1.0, RNase P, 5 standards x 3 | amplification efficiency | 93.910% (slope -3.477, R^2 0.9995) | instrument 93.912% (stored in the file) | 0.002 points |
| same | 6 unknown wells, copies | 2473-4917 | the instrument's per-well quantity | max 0.006% apart |
| RDML-tools melt test (`test_mca_1`, 40 wells with a reference Tm) | Tm of the product peak | | rdmlpython melting-curve analysis | median abs. difference 0.29 degC, 95th percentile 0.46, 98% within 0.5 degC |
| 12 RDML files, versions 1.0, 1.1, 1.2, 1.3, 1.4 | reactions, Cq, curves read | 3,756 reactions; a 1,955-reaction 6-run file; amplification and melt points | file contents | all read; see `qpcr_rdml_inventory.csv` |
| Bio-Rad CFX export (zebrafish) | parsing; vtg1 EE2 vs DMSO (ef1a) | 54 wells, 2 genes; 7,208-fold (95% CI 154-338,033), p = 0.0006 | vtg1 induction by EE2 (qualitative) | parsed; direction |

Notes on the comparisons:
- geNorm: Table 3 lists rankings, not M values, and Figure 2 shows the stepwise mean M only as a plot, so the M
  values themselves were not compared (they are in the JSON). Vandesompele et al. started V at V3/4 (they
  recommend at least three genes); the module's default starts at V2/3 as qbase+ does (`min_n=2`); with `min_n=3`
  the counts match the paper. Running the SLqPCR R code itself for a numeric M comparison was not done (the
  sandbox does not run downloaded package code).
- NormFinder: the published Table 3 of Andersen et al. could not be fetched (the journal refuses automated
  downloads), so the numbers were compared with NormqPCR's implementation, whose vignette says it reproduces
  that table. The colon best pair (CLTC + RPS23, 0.117) is not checked against a published value.
- Melt: RDML-tools reports the peak nearest the target's expected Tm (the RDML file stores 85.34 degC). These
  wells are an artifact mix: in 9 of the 40 wells the highest peak is an artifact near 79.8 degC, so the
  module's main peak (the highest) is that one, and the module flags the well (second peak above 20%, Tm shift
  from the file's expected Tm). The comparison uses the module's peak nearest the expected Tm, as RDML-tools does.
  The module's Tm is about 0.3 degC above RDML-tools' in every well (a systematic offset from the smoothing and
  derivative estimate, not investigated further). RDML-tools' "several products" notes are empty for these 40
  rows, so the module's second-peak flags (20 wells) could not be checked against them.
- StepOne: the file stores the instrument's efficiency and quantities, computed from the same Cqs; the
  agreement checks the standard-curve arithmetic and the RDML 1.0 reader (per-reaction quantities, "free format"
  well ids, Cq 40.0 = no Cq for the NTCs), not the Cq calling.
- CFX export: the Target column is empty and the genes are in a custom "Gene" column, which the reader now uses;
  the export names each sample per gene ("3.9 ee2 vtg", "3.9 ee2 elf"), so a plate map giving the fish id was
  derived from the names. The module flags 4 sets with replicate SD > 0.3 Ct (DMSO vtg1 Cts 29-37) and one
  undetected well. No published fold change exists to compare with.

**Fixes made while validating** (each covered by a test in `tests/test_qpcr_formats.py`):
1. RDML 1.0 per-reaction quantities and "free format" plates; Cq equal to the last cycle (StepOne writes 40.0)
   is not detected.
2. CFX exports with an empty Target column: the first non-empty candidate column ("Gene") is used.
3. Melt Tm reference: the target's expected Tm stored in the file (RDML `meltingTemperature`) is used instead of
   the median when present.

**Still not validated:** no public QuantStudio .xlsx/.txt export with published results was found, so the
QuantStudio multi-sheet reader (Results, Amplification Data, Melt Curve Raw Data) is tested only on synthetic
workbooks built to Thermo's layout; the same holds for the LightCycler 480 text reader and CFX "Melt Curve Peak
Results" / "Melt Curve Derivative Results" files. qbase+ CNRQ error bars were checked against the formula (tests),
not against qbase+ output. Inter-run calibration was tested on synthetic plates only (the RDML two- and six-plate
files have no published calibrated values). Absolute quantification LOD/LOQ follow the MIQE definitions with a
35% CV LOQ criterion; no public dilution series with published LOD/LOQ was compared.

## 2. Plate reader (`platereader.py`): viability dose-response

**Data.** Genomics of Drug Sensitivity in Cancer, release 8.5 (Wellcome Sanger Institute;
https://cog.sanger.ac.uk/cancerrxgene/GDSC_release8.5/; free for academic research; Iorio et al. Cell 2016).
- `GDSC2_public_raw_data_27Oct23.csv.zip`: raw CellTiter-Glo luminescence per well, 1536-well plates,
  one cell line per plate, 7 doses per drug, one well per dose.
- `GDSC2_fitted_dose_response_27Oct23.xlsx`: the published LN_IC50 per cell line x drug. These are
  fitted with a non-linear mixed-effects model across cell lines (Vis et al. 2016), as an absolute IC50
  (50% viability), and may be extrapolated beyond the highest dose.
- The first 4 plates in the file (no selection by result): PC-14, A549, A375 and DEL (scans 2945, 2947,
  2948, 2956; drug set 159), with 327 curves matched to a published fit.

**Conversion** (values unchanged). Per plate:
- A long reads table, well -> INTENSITY, with well names from POSITION (row-wise, 48 columns).
- A long plate map from the GDSC tags: `B` -> blank, `NC-1` (DMSO) -> vehicle, `L*-D*-S`/`R*-D*-S` ->
  compound `D<DRUG_ID>` at CONC uM. `NC-0`, `PC-*` and `SC` -> sample, kept out of the normalization as in
  GDSC's own (viability = (I - blank) / (DMSO - blank)). `UN-USED` wells are left out, and a `DMSO`
  back-fill tag that shares a well with a drug is dropped.

**Parameters** (fixed before comparing): inhibition, constrain = auto (default), units uM, blank-subtracted;
no positive-control role, so 0% = blank.

**Results** (`results/platereader_gdsc_ic50.csv`; `_before_fix` = the same run before fix 2)

| | before fix 2 | after fix 2 |
|---|---|---|
| curves (4 plates) | 327 | 327 |
| module: in range / > max / < min / step / no curve | 112 / 207 / 8 / - / - | 73 / 207 / 8 / 29 / 10 |
| both in range: n, Pearson r of log10 IC50 | 89, 0.908 | 62, 0.939 |
| median fold difference, within 2-fold / 3-fold | 1.43, 70% / 81% | 1.44, 73% / 84% |
| median log10(BA / GDSC) | -0.03 | -0.03 (no bias) |
| range calls consistent (claims, "step" consistent when its interval holds the published IC50) | 89% (of 327) | 87% (of 317) |

- Of the 207 module "> max dose" calls, GDSC also puts 200 above the highest dose.
- The 11 remaining "module in range, GDSC above max" cases fall into two groups. 7 are partial responses
  (fitted bottom 52-76% viability): the module reports the relative IC50 (4PL midpoint), while GDSC reports
  the absolute one, which these curves never reach. The other 4 are borderline (GDSC 1.04-1.5x the highest
  dose, e.g. camptothecin on PC-14: 0.079 vs 0.104 uM, max dose 0.1).
- Of the 10 `no curve` results, 7 are drugs GDSC calls inactive (> max). These are exactly the cases that
  produced spurious "IC50s" before fix 2 (e.g. GSK2256098C on PC-14: 0.005 vs 503 uM; nelarabine on A375:
  0.62 vs 1419 uM).
- `step` intervals contain the published IC50 in 14 of 29 cases; the median distance from the interval is
  0.016 log10 units.

**QC findings.** `plate.incomplete_curve`, `top_plateau_fixed` and `ic50_out_of_range` (expected for a
screen in which most drugs are inactive); `plate.poor_curve_fit` on every plate (single-well titrations);
`plate.high_replicate_cv` on 2 plates (DMSO/blank CV); and, after the fix, `plate.ic50_not_determined`. No
Z' was computed: Z' needs positive-control wells, and here PC-1 was deliberately not used as 0%. All of
these make sense for these plates.

**Failures and fixes.** Fixes 1 (1536 wells) and 2 (no IC50 number without a curve) above. Also noted,
not changed:
- ~~The module has no absolute-IC50 option~~: added (both definitions are stored; see the absolute-IC50 re-run
  below).
- ~~The 95% CI of a poorly determined midpoint can overflow~~: a CI that would overflow is now stored as NaN.
- About 3 min per 1536-well plate of ~100 curves: the 4PL is fitted from 15 starts twice per curve.

Z' and edge-effect QC were exercised only through the IF study below.

**Absolute IC50 re-run (2026-11-23).** GDSC reports the absolute IC50 (50% viability). The module now stores both
definitions from one fit; the same 4 plates and parameters (plus the default outlier screen, which only proposes
wells: 4 wells over 4 plates, none excluded) give:

| | relative IC50 (4PL midpoint) | absolute IC50 (50% viability) |
|---|---|---|
| module: in range / > max / < min / step / no curve | 73 / 207 / 8 / 29 / 10 (unchanged from before) | 65 / 227 / 5 / 20 / 10 |
| both in range: n, Pearson r of log10 IC50 | 62, 0.939 | 62, **0.975** |
| median fold difference, within 2-fold / 3-fold | 1.44, 73% / 84% | **1.22, 85% / 94%** |
| median log10(BA / GDSC) | -0.03 | -0.01 |
| range calls consistent (of 317 claims) | 87% | **92%** |
| module in range, GDSC above max dose | 11 | 3 |

The 7 partial responses that had a relative IC50 but no absolute one are now "> max dose", as GDSC calls them
(`plate.partial_response` names them). The remaining differences are GDSC's mixed-effects fit across cell lines and
its extrapolation beyond the highest dose, which the module does not do.

### 2b. Dual-luciferase and BCA on public raw data (added 2026-11-23, with the plate-reader extensions)

Script: `eval/public_validation/platereader_public.py` (seconds). Results: `results/platereader_public_luciferase*.csv/json`,
`results/platereader_public_bca.csv/json`. Downloads under `SCRATCH/platereader/public_candidates/` (outside the repo).

**Dual-luciferase: Zenodo 10.5281/zenodo.7396253** (CC BY 4.0; Loughran et al., *Nucleic Acids Res* 2022,
doi 10.1093/nar/gkac1180, stop-codon readthrough). Workbooks "Figure 1.xlsm" (sheets 'Figure 1a', 'Figure 1b') and
"Figure 2.xlsm": three biological replicates per sheet, per construct 4 wells of raw firefly and renilla RLU, constructs
in pairs `<X> UGA` (test) / `<X> UGG` (sense control). The authors' values are live spreadsheet formulas: ratio =
firefly/renilla per well (no background subtraction), mean ratio per construct, % readthrough = mean ratio(UGA) /
mean ratio(UGG) x 100 per replicate. Conversion (values unchanged): one 384-well long table + plate map per replicate;
`reporter(read=firefly, normalizer=renilla, control="<X> UGG")` per pair; % readthrough = 100 x fold. Pairs are matched
by column position (the workbook names one pair "DUS4L1" in two replicates and calls OPRL1 "GCA" in Figure 2's
result row).

| | n (construct x replicate) | agreement with the authors' % readthrough |
|---|---|---|
| Figure 1a + 1b | 51 | max relative difference 0.036% (r = 1.0000) |
| Figure 2, all 4 wells | 75 | max 4.4% |
| Figure 2, best of "all 4 wells" / "wells 1-3" | 75 | max 0.047% (22 match with 4 wells, 61 with wells 1-3) |

The Figure 2 differences are the workbook's: some of its mean cells are `=AVERAGE(B12:B15)` over ratio rows 13-15 only
(the 4th well, row 16, falls outside the range), others average all four. Running the module with the 4th wells
excluded explicitly reproduces those cells. No well had renilla below 10% of the median. `plate.outlier_wells` proposed
one or two wells on 6 of 9 replicate plates (ratio far from the replicate median) and `plate.high_ratio_cv` was raised
7 times; the authors kept every well, and so do the module's numbers (proposals are not exclusions).

**BCA: Figshare/Monash Bridges 10.26180/32609382.v1** (CC BY 4.0; Q. Chen 2026, "Centrifuge ultrafiltration and BCA
protein assay kit"; no paper). `250822_results.xlsx`, sheet 'lysozyme and pepsin': a 96-well plate, Pierce BSA
standards A-I (2, 1.5, 1, 0.75, 0.5, 0.25, 0.125, 0.025, 0 mg/mL) in triplicate, samples in triplicate, read three
times; the author's per-well mean of the three reads ('Average instrument triplicates') is given to the module as a
grid, unchanged. The author's concentrations ('lys and pep analysis'): `(ABS - 0.139) / 0.9996` per well, an ordinary
least-squares line through the 9 standard means including the zero standard, no blank subtraction; AVE per sample.
Module: `protein_quant(model="linear", blank_subtract=False, units="mg/mL")`.

| | module | author |
|---|---|---|
| slope, intercept | 0.999623, 0.139048 | 0.9996, 0.139 |
| sample concentrations (10 samples matched by name) | max relative difference 0.04%, median 0.01% (the remainder is the author's rounded coefficients) | |
| LLOQ (recovery rule) | 0.125 mg/mL: the 0.025 mg/mL standard back-calculates far outside 80-120% (its signal is below the line's intercept) | not computed |
| outlier proposals | B10 (V2+lys 0.774 vs 1.103/1.155), C12, E4, E5, E6 (the middle row of three pepsin triplicates reads high), G12 | none; all wells used |

All samples were inside the quantifiable range, so the recovery-based LLOQ changed no concentration. The second plate
('albumin and amylase') disagrees by 21% (median): its analysis sheet reuses the lysozyme plate's coefficients
(0.139/0.9996) instead of its own standards (own OLS: slope 0.8454, intercept 0.1258, which the module reproduces).
This is an error in the workbook, not a module difference; it is reported, not counted as agreement.

**Not found:** a public Bradford export with author concentrations (Zaguri et al., Dryad 10.5061/dryad.9ghx3ffgs,
CC0, has full BioTek BCA and Bradford raw exports but no derived concentrations), and a public kinetic-read
(enzyme rate or growth-curve) export with published rates was not searched for. Searched: Zenodo and Figshare APIs
("dual luciferase raw", "firefly renilla", "luciferase reporter assay raw data", "BCA assay raw absorbance",
"BCA standard curve", "Bradford assay", "Pierce BCA", "plate reader protein quantification"); Mendeley Data, OSF,
protocols.io, GitHub/R extdata and journal source-data files were not reached.

## 3. Western blot (`westernblot.py`)

**Data.** Pillai-Kastoori L, Schutz-Geschwender AR, Harford JA, "Data for: A systematic approach to
quantitative Western blot analysis", Mendeley Data V1, doi:10.17632/vwcy56z5jh.1, CC BY 4.0 (the data of
Anal Biochem 2020;593:113608). Each folder is an Image Studio work folder. It holds the Odyssey CLx 700/800 nm
channel TIFFs (169 um, **float16**) and `_shape.txt`, Image Studio's own quantification per shape ("Signal" =
background-corrected total intensity, with background = the median of the shape border). Used: the three
"Lot# cPARP REV norm" membranes, cleaved PARP in the 800 nm channel, 9 sample lanes each (27 lanes), in
groups of three lanes by etoposide treatment. The authors' Image Studio signals are the reference.

**Conversion.** None: the module reads the instrument TIFFs, and the reference values are parsed from `_shape.txt`.

**Parameters.** Rolling-ball background (default) and, as a second run, linear. Lane count = all lanes on
the membrane, read off the scan as the person who ran it would know it (the dataset has no loading sheet):
marker lane 1, then the 9 samples. On lots 2 and 3, one empty well separates marker and samples. The first
two lot-3 runs assumed no empty well; the module's `wb.lane_count_mismatch` and the overlay showed the gap.
A "no sheet" run with 9 lanes is kept for comparison. Band row: automatic when the image has one strong
band row (lot 2, and lot 3 without the marker). Otherwise the centre of the authors' cPARP shapes +-12 px
(the location only, not their values).

**Results** (`results/westernblot_comparison.csv`, run `sheet`, rolling ball)

| blot | Pearson r with Image Studio | median / max per-lane difference (lane / lane mean) | lane relative to lanes 1-3: median / max difference |
|---|---|---|---|
| lot 1 | 0.9996 | 2.1% / 11% | 7.9% / 11% |
| lot 2 | 0.9984 | 4.7% / 22% | 19% / 25% |
| lot 3 | 0.9997 | 0.7% / 6.6% | 2.8% / 4.5% |

The linear baseline gives the same picture (r 0.9976-0.9999). The largest differences are the three
weakest lanes of lot 2 (~50% of the mean signal). There the module, which integrates 80% of the lane pitch
with a rolling-ball background, finds 10-26% less than Image Studio's narrow box with a border-median
background. Lot 2's fold changes against lanes 1-3 therefore come out about 20% larger (e.g. 4.04 vs 3.23).
This difference is in the background model, not a reading error.

**QC findings.**
- `wb.band_skew` on lots 1 and 3: correct, the bands visibly tilt (6-7 px across the blot).
- `wb.lane_count_mismatch` and `wb.missing_band` in the "no sheet" runs: correct, a 9-lane grid on a
  membrane with a marker (and an empty lane) is wrong, and the module said so.
- `wb.lane_outside_image` (lot 2, before fix 3): correct, the marker lane is cut by the crop.
- `wb.uneven_lane_spacing` (new, info): lot 3 in the no-sheet run.
- No saturation was flagged. The float16 files carry no bit-depth ceiling, so only a flat top at the image
  maximum could be found. Image Studio also reports 0% saturated.

**Failures and fixes.** Fix 3 (lane finding). Ablation (fix switched off, same lane counts):
- lot 3: median 2.5% and max 12% per-lane difference, against 0.7% / 6.6% with the fix;
- lot 3, 9-lane "no sheet" run: median 41%, against 0.3% with the fix;
- lots 1 and 2: median difference 1.5% and 4.2% without the fix, 2.1% and 4.7% with it, so slightly
  worse but within 0.7 percentage points.

With a 10-lane count on lot 3 (before the empty well was noticed), the grid sat 8-15 px off the three
weakest bands, so sample 1 came out at 33-47% of its value. The reproducing test
(`test_lanes_found_next_to_a_bright_marker_and_off_the_comb`) is a synthetic NIR-like blot with the same
layout: a marker about 20x brighter than the weakest sample, an empty well, and one sample 7 px off the comb.
Before the fix, most sample lanes were placed 10-30 px off.

### 3b. Total protein, Image Studio's background, linear range (`westernblot_tp_public.py`)

    PYTHONPATH=. .venv/bin/python eval/public_validation/westernblot_tp_public.py      # ~30 s, after westernblot_public.py

Results: `results/westernblot_image_studio_background.csv`, `westernblot_tp_bands.csv`,
`westernblot_tp_normalization.csv/.json`, `westernblot_linear_range.csv`.

**A. Image Studio's background, reproduced.** Each work folder's `_acq.txt` records the background the authors
used: `BackgroundMethod=Median`, `BackgroundWidth=3`, and `BackgroundSegments=Right/Left` for the cPARP band shapes
but `Top/Bottom` for the REVERT whole-lane shapes. The new `border_median` background (median of a 3-px border just
outside the box, on the named sides; signal = box sum - background x area) applied to the authors' own shapes gives
Image Studio's Background and Signal **exactly** (relative difference 0.0000) for all 27 cPARP band shapes and the 8
unrotated REVERT shapes. The 19 REVERT shapes drawn with a 0.5-2.5 degree rotation differ by a median 2.7%, max
8.4%, because the module's boxes are axis-aligned.

**B. Lot 2, re-checked.** The lot-2 difference in section 3 was the background model, as suspected. With the
module's own lanes and band boxes:

| blot | rolling ball (default): median / max per-lane diff; fold vs lanes 1-3 median | border median Right/Left (the authors' setting) | border median Top/Bottom |
|---|---|---|---|
| lot 1 | 2.1% / 11%; 7.9% | 1.2% / 4.8%; 4.4% | 1.3% / 6.0%; 4.8% |
| lot 2 | 4.7% / 22%; 19% | **1.6% / 8.2%; 5.8%** | 3.0% / 8.4%; 3.4% |
| lot 3 | 0.7% / 6.6%; 2.8% | 0.9% / 5.7%; 1.7% | 0.7% / 6.9%; 3.1% |

Pearson r is 0.9995-0.9999 with either border median. Lot 2's fold changes against lanes 1-3, 19% too large
with the rolling ball, are within 6% with the authors' background. The rolling ball stays the default (no lab
setting is known in general); to match an Image Studio lab, use `background="border_median"` with its segments.

**C. Total-protein normalization against the authors' REVERT normalization.** The REVERT 700 nm images are
separate scans of the same membranes, cropped differently: the lanes sit 7, 42 and 66 px to the left of the cPARP
image's. `wb_total_protein` registered the cPARP image's sample lanes onto each REVERT image without help
(dx = -7, -42, -66 px). The REVERT lane boxes land 0-3 px from the authors' whole-lane shapes. A first version
cross-correlated the two column profiles instead and was three lanes off on lot 1 (dx -91). The marker lane and the
different crops make that profile periodic. It was replaced by "the offset that puts the most stain inside the
lanes". Reference: the authors' Image Studio numbers, cPARP Signal / REVERT Signal, relative to sample lanes 1-3
(Image Studio's lane normalization factor is lane / highest lane, the module's lane / mean; relative values are
identical).

| blot | rows | factor (lane TP / mean) vs Image Studio: median / max abs diff | normalized cPARP vs Image Studio: median / max rel diff, r |
|---|---|---|---|
| lot 1 | automatic (18-349) | 0.020 / 0.068 | 2.7% / 8.2%, 0.995 |
| lot 1 | the authors' whole lane (17-380) | 0.013 / 0.047 | 3.5% / 6.6%, 0.998 |
| lot 2 | automatic (3-334) | 0.024 / 0.062 | 2.7% / 7.5%, 0.999 |
| lot 2 | the authors' whole lane | 0.018 / 0.056 | 5.0% / 8.0%, 0.998 |
| lot 3 | automatic (3-265) | 0.044 / 0.114 | 5.6% / 10%, 0.983 |
| lot 3 | the authors' whole lane (5-299) | 0.021 / 0.030 | 1.7% / 4.0%, 0.998 |

The automatic row span (the lanes stained above the gaps between them by 2% of the maximum) stops 30-35 rows short
of the authors' shapes on lots 1 and 3. There the membrane below the lanes is stained too, so lane and gap look
alike. A first version (10% of the range) stopped 30-90 rows short and gave factor differences up to 17%. The
residual includes the rotated shapes (part A: up to 8% on single lanes). REVERT varies little across these lanes
(factors 0.9-1.1), so Pearson r on the factors themselves is not informative (0.37-0.96) and is not used.
No finding fired except the true `wb.band_skew` (lots 1, 3).

**D. Linear range (0000453_03: 40, 30, 20, 10, 5, 2.5, 1.25 ug).** The dataset has no numbers for this blot, so
this is a run on real data, not a comparison. The lanes were given by hand (read off the scan; 7 lanes 50 px
apart, an empty well after the 40 ug lane). Linear ranges found (R^2 >= 0.98, every point within 15%):

| target | linear range | outside |
|---|---|---|
| REVERT total protein | 1.25-20 ug (R^2 0.998) | 30 ug at 77% of the line |
| beta-actin | 5-30 ug (0.988) | 40 ug at 65%; 1.25 and 2.5 ug near zero |
| GAPDH | 5-30 ug (0.992) | 40 ug at 40%; 1.25-2.5 ug near zero |
| cPARP | 2.5-10 ug (0.9996) | 20-30 ug above the line, 40 ug at 21%, 1.25 ug not detected |

The 40 ug lane is visibly distorted on the scan (smeared, bent bands), and every target leaves the line there.
`wb.series_nonlinear` fired for all four targets. `wb.uneven_total_protein` also fired, which is correct for a
loading series. The pattern agrees with the paper's argument and LI-COR's guidance: the total-protein stain stays
linear over a wider low range than the housekeeping bands. The module did not check exact published ranges for
this blot because they were not available here.

**Film / chemiluminescence.** Two searches (the Pillai-Kastoori paper's figures; Figshare/Mendeley/Zenodo for
film scans with ImageJ densitometry) found no public X-ray-film blot that comes with its published band values.
The film handling is therefore tested only on synthetic film scans (`synth_westernblot.make_blot(film=True)`:
8-bit, inverted, density = 0.88 (1 - exp(-light / 0.25)), so film saturates below the scanner's ceiling). Every
film image raises `wb.film_nonlinear`, and an overexposed band is caught as `wb.flat_top` or `wb.saturated_band`.
It is not validated on real film.

**Not validated.**
- Film scans with published densitometry (none found, see above).
- Stain-free, Ponceau S and Coomassie total-protein images. Only REVERT was available. The method (whole-lane
  sum minus border median) is the same for all four.
- Image Studio's rotated shapes. The module's boxes are axis-aligned, so a tilted lane is followed only through
  the band rows (band boxes), not through the whole-lane box.

## 4. Immunofluorescence (`ihc.py` fluorescence parts, `ihc_fluor.py`)

**Data.** BBBC013v1, Broad Bioimage Benchmark Collection (Ljosa et al., Nat Methods 2012), images by Ilya Ravkin,
CC BY 3.0, https://bbbc.broadinstitute.org/BBBC013. U2OS cells expressing FKHR-EGFP (Channel1), with DRAQ5 nuclei
(Channel2); IN Cell Analyzer 3000; 640 x 640 8-bit BMP; one field per well of a 96-well plate. Wortmannin
(rows A-D) and LY294002 (rows E-H), 9-point dilutions. The controls are as in Logan & Carpenter's corrected
metadata (`BBBC013_reproduce_logan.zip`): column 1 negative and column 12 positive (150 nM wortmannin) in A-D,
and the reverse in E-H. Published Z' (BBBC013 page): 0.91 for both drugs (Carpenter et al. 2006, CellProfiler);
0.94 wortmannin and 0.90 LY294002 (Logan & Carpenter 2010). No per-cell or per-image values are published, so
% positive and colocalization themselves cannot be checked against published numbers. Z' tests whether the
per-cell measurements separate the controls as well as the published pipeline did.

**Conversion.** None for the images: the per-channel files are paired with
`channel_pattern=r"^(?P<channel>Channel\d)-(?P<image>\d+-[A-H]-\d+)$"` and channel names FKHR-GFP, DRAQ5.
The per-well readouts the module computes are written as a 96-well long table and given to the plate-reader
module, which gives Z' and the dose-response fit.

**Parameters** (chosen before the first run): segment on DRAQ5 (skimage, diameter estimated), ring = 0.5 x
diameter, background = image median (default). Readouts:
- (a) % cells with nuclear FKHR above one batch threshold (`positive_combinations`, nucleus, `auto_batch`).
- (b) mean over cells of nuclear / ring FKHR (the translocation measure; the ratio is taken from the
  module's per-cell nucleus and ring means).
- (c) Pearson r of FKHR with DRAQ5 (`colocalization`, Costes).
- (d) Post-hoc, after seeing (b): the same ratio without background subtraction.

**Results** (`results/if_bbbc013_zprime.csv`; 96 images, 18,874 cells, 127-314 per field)

| readout | Z' wortmannin | Z' LY294002 | Z' both | EC50 wortmannin | EC50 LY294002 |
|---|---|---|---|---|---|
| published (CellProfiler) | 0.94 | 0.90 | 0.91 | - | - |
| (a) % nuclear-positive | -0.60 | -0.99 | -0.86 | 8.3 nM (R^2 0.54) | no curve |
| (b) nuclear/ring ratio | 0.63 | 0.43 | 0.55 | 12.9 nM | 5.4 uM |
| (c) Pearson FKHR-DRAQ5 | 0.88 | 0.77 | 0.62 | 7.1 nM | 2.6 uM |
| (d) ratio, no background subtraction (post hoc) | 0.76 | 0.52 | 0.64 | 11.9 nM | 5.0 uM |

The controls separate clearly: ratio about 1.0-1.3 in negative wells and 6.7-9.4 in positive wells. The
dose-responses are monotonic, with clean 4PL fits (R^2 0.93-0.98). But the module's Z' stays below the
published values, because of the spread of the positive wells. Likely reasons:
1. No illumination correction. The published pipeline applied flat-field functions (`Ch1/Ch2_IllumFunction.mat`).
   The module flags this correctly in all 96 images (`ihc.uneven_illumination`: DRAQ5 brightness varies 21-51%
   across the field) but has no flat-field correction step.
2. The background subtraction ((d) vs (b)) and the simple ring cytoplasm. CellProfiler propagated the
   cytoplasm on the GFP channel.

(Later: section 4b tested reason 1 and found it wrong. Applying the published illumination functions leaves Z'
unchanged, and the "flags this correctly" above is an over-call of the QC metric. Reason 2 and the readout
definition are what moved Z'.)

Readout (a) is the wrong measure for translocation: nuclear intensity alone also tracks expression level.
The module's call is therefore not a translocation call. A nucleus/cytoplasm ratio readout, or a "ratio"
measure in `positive_combinations`, would be the feature to add.

**QC findings.**
- `ihc.uneven_illumination` (96 images): correct, see above.
- `ihc.out_of_focus` (96-H-12, a LY negative control): plausible. Excluding it raises LY Z' from 0.43 to
  0.48 (computed offline).
- `ihc.costes_failed` (info): in most control and untreated wells FKHR is cytoplasmic, so there is no positive
  correlation for Costes to find. This is expected.
- `ihc.threshold_inconsistent` (nuclear thresholds vary 3x across wells): true. It reflects the
  illumination and DRAQ5 differences.
- `ihc.no_pixel_size` and `ihc.density_unavailable`: correct; the BMPs carry no calibration.
- Before fix 4: 47 x `ihc.mostly_background` and 44 x `ihc.segmentation_failed`, all on high-dose wells. These
  were false alarms caused by translocation, as above. After the fix: 47 x `ihc.sparse_field` (info), none failed.

**Failures and fixes.** Fix 4 (fluorescence QC on nuclear-only signal), with the test
`test_nuclear_marker_in_a_sparse_culture_is_not_a_failed_image`.

**Not validated in the first run.** Colocalization coefficients against a known truth, and bleed-through
correction with single-stained controls (BBBC013 has none). Colocalization is now checked on CBS (4c). Bleed-through
is still not checked on public data.

### 4b. BBBC013 again, with flat-field correction and the nuclear/cytoplasmic ratio (`if_bbbc013_v2.py`)

The first run left two gaps. The module had no flat-field correction, and that was given as the main reason for
the low Z'. It also had no translocation readout. Both now exist: `ihc_flatfield` (retrospective, per channel, from
all images of the batch; applied automatically when QC finds uneven illumination, there are >= 8 images per channel,
and the correction makes the images more even) and `ihc_translocation` (per cell, mean nuclear over mean cytoplasmic
intensity, CellProfiler style), plus `ihc_zprime`.

**Parameters, fixed before the run** (written into the script's docstring first; the module defaults were set on
synthetic data only):
- Load, QC and segmentation as in the first run, with `flatfield='auto'` (the default).
- Primary readout: `translocation('FKHR-GFP')` with the module defaults. Nucleus shrunk by 1 px; cytoplasm ring from
  1 px outside the nucleus, 0.5 x the median nucleus diameter wide; no background subtraction. Per well: the
  median of the per-cell ratios.
- Secondary readouts, all reported: (e) the same without a flat field; (f) the per-well mean instead of the median;
  (g) the image background subtracted first.
- Z' and the 4PL dose-response through the plate-reader module, as in the first run. `ihc_zprime` gives the same
  Z' values to 4 decimals.

**Results** (`results/if_bbbc013_v2_zprime.csv`; 96 images, 18,874 cells)

| readout | Z' wortmannin | Z' LY294002 | Z' both | EC50 wortmannin | EC50 LY294002 |
|---|---|---|---|---|---|
| published (CellProfiler) | 0.94 | 0.90 | 0.91 | - | - |
| first run, best (ratio, no background subtraction; post hoc) | 0.76 | 0.52 | 0.64 | 11.9 nM | 5.0 uM |
| **primary: nuc/cyto ratio, flatfield 'auto', median per well** | **0.74** | **0.61** | **0.69** | **12.3 nM (R^2 0.98)** | **5.4 uM (R^2 0.98)** |
| (e) the same, flat field off | 0.74 | 0.61 | 0.69 | 12.3 nM | 5.4 uM |
| (f) mean per well | 0.73 | 0.47 | 0.60 | 12.3 nM | 5.1 uM |
| (g) background subtracted | 0.69 | 0.36 | 0.53 | 12.7 nM | 5.8 uM |

Control wells: ratio 0.92-1.22 in the negatives and 7.95-10.13 in the positives. The dose-responses are clean
4PL fits (Hill 3.6 and 2.9).

What this shows:
1. **The flat field was not applied.** `flatfield='auto'` estimated one from the 96 images (FKHR-GFP varies 26%
   across the field, DRAQ5 40%). It then found that the correction did not make the images more even: the median
   brightness range across the field was 48.1% before and 48.4% after. So it declined
   (`ihc.uneven_illumination_not_shared`), and the primary and (e) are the same numbers.
2. **Post hoc** (`if_bbbc013_flatfield_posthoc.py`, written after seeing point 1): forcing a flat field on does not
   help. With the module's own estimate, Z' is 0.72 / 0.59 / 0.67. With the CellProfiler illumination functions that
   come with the data (`Ch1/Ch2_IllumFunction.mat`), Z' is 0.71 / 0.65 / 0.69 (wortmannin / LY294002 / both), the
   same as without correction (0.74 / 0.61 / 0.69). The published functions are mild: corners are at 0.94 (GFP) and
   0.89 (DRAQ5) of the centre. The module's estimate has the same shape for DRAQ5 (r = 0.89 with the published one;
   corners 0.82) but not for GFP (r = 0.59).
   **The first run's explanation was wrong:** the missing flat-field correction does not account for the gap to the
   published Z'. A nuclear/cytoplasmic ratio is barely affected by smooth shading, because the shading scales nucleus
   and cytoplasm alike.
3. **The QC unevenness check over-calls on this plate.** `ihc.uneven_illumination` fired on all 96 images (a range of
   about 48%) and stayed at 48% even after the published correction. The tile-brightness metric of the nuclear stain
   measures DRAQ5 differences between nuclei and the local cell density, not only the illumination. The auto mode's
   "does it even the images out" check is what stopped a useless correction here. The QC metric itself is a
   limitation to fix: it should be measured on the background or on many images, not on the nuclei of one field.
4. **What does help is the readout.** The nuc/cyto ratio with a shrunk nucleus, a 1 px gap and the per-well median
   raises Z' over the first run's best for LY294002 (0.52 -> 0.61) and both (0.64 -> 0.69). Wortmannin stays about the
   same (0.76 -> 0.74). The remaining gap to 0.90-0.94 is most likely the cytoplasm definition and the per-well
   statistic. CellProfiler's best feature came from propagating the cell boundary on the GFP image and from choosing,
   among many features, the one with the best Z'. Choosing among our readouts by Z' here would be the same selection
   after looking, so it was not done. Background subtraction (g) hurts, as the first run found; the module now warns
   about it (`ihc.translocation_background_floor`), and the default is no subtraction.

### 4c. Colocalization with a known truth: the Colocalization Benchmark Source (`if_cbs_coloc.py`)

**Data.** Colocalization Benchmark Source, https://www.colocalization-benchmark.com (CC BY-NC-SA 4.0): sets
CBS001-010 RGM (red/green), RBM (red/blue) and GBM (green/blue). These are 30 simulated 1024 x 1024 8-bit images
made with BioSim (Zinchuk, Wu & Grossenbacher-Zinchuk, Sci Rep 2013;3:1365). Virtual molecules are placed in two
channels, and a set share of them in both, so the actual colocalization is 0, 0.1, ..., 0.9. There is no
background noise. The site serves the files only with its downloads page as referrer; the script sets that header.

**What is known.** The degree of colocalization X. For two channels built from the same kind of point sources, a
shared fraction X of the sources gives a pixel correlation of r = X, so Pearson's r should equal X. There is no truth
value for Manders' M1/M2. The paper's Table 2 has values measured with another program (CoLocalizer Pro, after its own
background correction), on its own figure set: Rr from -0.42 to 0.88 and m1 from 0.45 to 1.0. Those depend on that
program and are listed in the results file for reference only.

**Parameters, fixed before the run.** Primary: `colocalization(pair, threshold='costes', region='image',
background='none')`, because the images are noise-free and the whole field is specimen. Secondary: the module
defaults (`region='auto'`, which is the signal mask here, and `background='percentile'`).

**Results** (`results/if_cbs_coloc.csv`)

| set | Pearson's r vs truth X: mean / max abs. error | slope, intercept | M1 range (X = 0 -> 0.9) | M1 rises with X |
|---|---|---|---|---|
| RGM, primary | 0.005 / 0.015 | 0.999, -0.001 | 0.70 -> 0.97 | yes (Spearman 1.0) |
| RBM, primary | 0.005 / 0.014 | 0.994, 0.005 | 0.05 -> 0.97 | yes (1.0) |
| GBM, primary | 0.005 / 0.015 | 0.999, 0.000 | 0.69 -> 0.97 | yes (1.0; M2 dips once by 0.02) |
| any set, module defaults | 0.10 / 0.14 | 1.09, -0.14 | - | no |

- **Pearson's r is right** to within 0.015 with the primary parameters.
- **The module defaults bias r down by about 0.1 on these images.** The signal mask drops the dim pixels, which
  carry much of the variance in noise-free simulated images, and the median background is subtracted. On real images
  with noise and empty background, the mask is the usual choice. On noise-free simulations, use `region='image'`.
  The tool description says what each region does.
- **Manders' coefficients rise monotonically with X,** but at X = 0 they are not 0 (0.70 in RGM and GBM). In these
  images both channels cover about 86% of the field with blurred molecules, so even uncorrelated channels overlap.
  When r is about 0, the Costes threshold cannot be found (`ihc.costes_failed`, info), and the 3-SD noise floor is
  near 0 on noise-free images. M1/M2 measure overlap of signal, not the shared-molecule fraction, so this is the
  expected behaviour, not an error. RBM X = 0 got M1 0.05 because its Costes search stopped elsewhere.

**Still not validated.** Pearson/Manders on real (not simulated) images against published per-image values. No such
public set was found. Bleed-through measurement with single-stained controls is also not validated on public data.

### 4d. Object counts and per-object areas: BBBC005 and BBBC039 (`ihc_objects_bbbc.py`, added 2026-11-26)

**Data.** BBBC005 v1 (Broad Bioimage Benchmark Collection; SIMCEP simulated cells): the true count is in each file
name (`C<count>`). The 600 in-focus fields (F1) were used, counts 1-100, each with two stains loaded as one image:
w1, the nuclear stain (small, mostly separate objects), and w2, the cell-body stain (large, overlapping). BBBC039
(U2OS nuclei, Hoechst, 200 fields of 520 x 696, 16-bit) with instance masks; in each mask PNG, touching nuclei carry
different values (1-3), so an instance is a connected component of one value. Downloaded to
`~/Code/cs2680-scratch/public-validation/bbbc005|bbbc039/`.

**Parameters, fixed before the run, not tuned per image.** BBBC005: `ihc_count_objects(channel='w1' or 'w2',
method='threshold', threshold='auto', within='image')`, the object diameter estimated from each image; for comparison
the existing `ihc_segment(channel='w1')`. BBBC039: `ihc_segment()` then `ihc_measure_objects('nuclei')`, and
`ihc_count_objects(method='threshold', threshold='auto')`. Objects matched to truth at IoU >= 0.5. Flat-field off
(simulated / already even). One fix was made after the first run crashed, before any result was read: with fewer
than 5 objects (C1-C4 fields) the diameter estimate failed, so `ihc_count_objects` now falls back to the median size of
the thresholded components. The first run also had the two BBBC005 stains swapped in the labels (the segment
comparison ran on the cell bodies); it was rerun with the nuclear stain, parameters unchanged.

**Results** (`results/ihc_objects_bbbc005.csv`, `results/ihc_objects_bbbc039.csv`, `results/ihc_objects_bbbc.json`)

| data, tool | n images | median abs. % error of the count | mean % error | Pearson r | within 5% |
|---|---|---|---|---|---|
| BBBC005 nuclei (w1), `ihc_count_objects` | 600 | 0.0 | -0.7 | 0.9995 | 98% |
| BBBC005 nuclei (w1), `ihc_segment` | 573 (27 refused*) | 0.0 | -1.0 | 0.9989 | 95% |
| BBBC005 cell bodies (w2), `ihc_count_objects` | 600 | 35 | -35 | 0.72 | 12% |
| BBBC039 nuclei, `ihc_segment` | 197** | 12.8 | -14.5 | 0.94 | 2% |
| BBBC039 nuclei, `ihc_count_objects` | 197 | 14.3 | -16.2 | 0.92 | 3% |

\* `ihc_segment` refuses an image whose nucleus size it cannot estimate (fewer than 5 nuclei and no pixel size).
\*\* 3 fields with an empty mask left out.

| BBBC039, objects matched at IoU >= 0.5 | F1 (median over images) | IoU of matched objects | area / true area (median) |
|---|---|---|---|
| `ihc_segment` + `ihc_measure_objects('nuclei')` | 0.87 | 0.79 | 1.25 |
| `ihc_count_objects` (Otsu) + its objects | 0.89 | 0.90 | 0.96 |

- **Separate objects are counted exactly**: BBBC005 nuclei within 5% in 98% of fields up to 100 per field (median
  error 0% in every count bin; 1.1% at 76-100).
- **Overlapping cell bodies are undercounted**, increasingly with density (median error 6% at <= 25 cells, 62% at
  76-100): the cell bodies in these simulations overlap, and a distance-transform watershed cannot split objects
  whose union is one convex blob. Count cells from the nuclear stain, as the tool description says for crowded fields.
- **Real nuclei (BBBC039) are undercounted by ~15%** with both tools (clusters merged); F1 0.87-0.89 at IoU 0.5.
- **Areas**: `ihc_count_objects` (Otsu threshold) gives areas 4% under truth; `ihc_segment` outlines are 25% larger,
  because its automatic threshold sits halfway between background and Otsu to keep weakly stained nuclei. The same
  bias appeared on the synthetic nuclei. `ihc_measure_objects` on segmented nuclei now says so in its result and
  points to counting the nuclear channel for areas.

**Synthetic truth** (`tests/test_ihc_objects.py`, `synth_ihc_objects.py`): LoG spot counts within 5% (separated and
touching nuclei; e.g. 94/94, 97/95, 86/86, 83/81), puncta per nucleus exact in >= 93% of nuclei, DAB blob counts
40/40 in every image with median area error 1-3%, Otsu-counted nuclear areas within 5%, CTCF vs known integrated
intensity Spearman > 0.98 and ratio 1.00 +- 0.06, H/E/DAB planes reconstructing the RGB within the pixel noise.

**Still not validated.** Spot (LoG) counting on real images with ground truth, per-object intensities (CTCF) against
another program on real images, and brightfield object counts on real slides.

## 5. 3-D nuclei in z-stacks (`ihc3d.py`): BBBC024

**Data.** BBBC024 v1 (Svoboda, Kozubek, Stejskal, Cytometry A 2009; Broad Bioimage Benchmark Collection): synthetic
3-D HL60 nuclei made with a virtual microscope (Zeiss 63x/1.40 oil, confocal unit, CCD), 20 nuclei per stack with a
ground-truth label stack. Two high-SNR subsets, all 30 stacks each: c00 (no clustering) and c50 (50% of nuclei in
clusters). Stacks are 129 x 565 x 807 voxels. Downloaded to `~/Code/cs2680-scratch/public-validation/ihc3d_bbbc024/`.
Script `eval/public_validation/ihc3d_bbbc024.py`; per-stack table `results/ihc3d_bbbc024.csv`, summary `.json`.

**Parameters fixed before the first segmentation run** (module defaults were set on synthetic data only): voxel
size 0.123806 µm isotropic, from the `parameter scale` line of the dataset's ICS headers; nucleus diameter 9 µm
(HL60 nuclei are roughly 8-10 µm; a round number, not fitted); `segment(channel="c0", nucleus_diameter_um=9,
threshold="auto")` with every other default. Matching: one-to-one at IoU >= 0.5.

**Reading.** The TIFFs are LZW-compressed multi-page files with no axis metadata. `ihc3d_load` refuses them
("the file does not say what its 129 pages are"), which is the intended behaviour. The script reads them with
Pillow and saves plain ZYX OME-TIFFs. The voxel size is given to `ihc3d_load` as an argument.

| subset | stacks | true / found objects | images with the exact count | F1 at IoU 0.5 (pooled) | mean IoU of matches | volume error, median per stack (range) | Otsu + connected components, mean count error |
|---|---|---|---|---|---|---|---|
| c00 (0% clustered) | 30 | 600 / 600 | 30 | 1.000 (TP 600, FP 0, FN 0) | 0.873 | -4.2% (-6.1 to -2.4%) | 2.5 |
| c50 (50% clustered) | 30 | 600 / 599 | 29 | 0.999 (TP 599, FP 0, FN 1) | 0.869 | -4.1% (-5.9 to -2.4%) | 11.2 |

The one miss (c50 stack 0013: 19 objects, no false positive) is a nucleus merged into a neighbour or missed. Without the watershed, a plain Otsu threshold with connected
components miscounts by 11 nuclei per stack in the clustered set. Volumes are about 4% small in every stack. The
half-maximum boundary of a blurred object lies slightly inside the true phantom surface. This is a known, small and
uniform bias: it cancels in comparisons between groups, but not in absolute volumes. Runtime is about 33 s per
stack (59 M voxels) on the laptop CPU.

**Limits of this check.** The nuclei are simulated, isotropic and high-SNR. The low-SNR subsets, anisotropic real
confocal stacks, depth attenuation, the spot detector, positive calls and the sphericity measure are checked only
on our own synthetic stacks (`tests/test_ihc3d.py`), not on public data. The nucleus diameter came from the
literature, not from the images. A badly wrong diameter would change the smoothing, the h-maxima height and the
size filter.

### 5b. Segmentation from + / − marks (`assays/marks.py`, `ihc3d_segment_marked`): BBBC024

Added 2026-12-04. Script `eval/public_validation/ihc3d_bbbc024_marks.py`; per-stack table
`results/ihc3d_bbbc024_marks.csv`, summary and the marks themselves in `.json`.

**Protocol** (a simulated scientist; the ground truth only says where a person looking at the stack would paint):
on the first stack of each subset only, 5 + strokes through the centres of 5 nuclei drawn with a fixed seed (half a
diameter long, brush radius 1 µm) and 5 − strokes on background at least 3 µm from every nucleus (3 µm long), all on xy
planes. One classifier is trained on those 10 strokes and applied to all 30 stacks of the subset, with the step's
defaults (64 trees, random_state 0, scales 1, 2, 4 working voxels, the five feature kinds, P(object) > 0.5, edges at
each region's half-maximum) and the automatic run's two parameters (voxel size 0.123806 µm, nucleus diameter 9 µm).
The reference is the automatic segmentation's per-stack result above (same stacks, same matching).

| subset | stacks (excluding the training stack) | marks: F1 at IoU 0.5 (TP, FP, FN) | automatic: F1 (TP, FP, FN) | mean IoU of matches, marks / automatic | volume error, median per stack, marks |
|---|---|---|---|---|---|
| c00 (0% clustered) | 29 | 1.000 (580, 0, 0) | 1.000 (580, 0, 0) | 0.857 / 0.873 | +4.6% |
| c50 (50% clustered) | 29 | 0.997 (578, 1, 2) | 0.999 (579, 0, 1) | 0.838 / 0.869 | +9.8% |

On the training stacks themselves both subsets gave 20 of 20 (F1 1.000). Ten strokes on one stack reach the automatic
segmentation's F1 on the 29 others: identical in c00; in c50 one nucleus more is missed and one false object appears.
The objects come out 5-10% larger than the truth where the automatic ones are 4% smaller. The two edge rules differ in
the background they halve against: here the median outside every region the classifier found, there a shell around
each object (not tested further). About 30 s per stack (59 M voxels; the classifier runs at 4x4x4 blocks).

**One change after a trial, stated.** The first trial (stacks 0000 and 0001 of each subset) used the classifier's own
P = 0.5 contour as the edge (now `edges="probability"`). Objects came out 28-70% too large and touching nuclei fused
(F1 0.96 in c00 and 0.32 in c50 on those four stacks): multi-scale features smear the probability past an object's edge,
and background marks 3 µm away do not say where the edge is. `edges="image"` (the classifier says where objects are,
each region's edge is put at its own half-maximum, the automatic segmentation's edge rule) was then added and made the
default; the marks protocol did not change, and the table is from the full run with the default. A scientist who paints
background right up to the objects' edges, or objects whose edge is not an intensity edge, can use
`edges="probability"`.

**Limits.** The marks are simulated, placed with the ground truth's help; real marks are fewer on clean stacks and more
on hard ones. The nuclei are simulated, isotropic, high-SNR and bright on dark, the case the automatic method was built
for; the classifier's own value (textured objects, debris marked −, dim nuclei marked +) is not measured here.

## 6. Survival (`survival_stats.py`, `survival.py`): R's survival package on lung, veteran and aml

Added 2026-12-02 with the survival / tumour growth assay.

**Data.** The data sets bundled with R's `survival` package: `lung` (NCCTG advanced lung cancer, 228 patients;
status 1 = censored, 2 = dead), `veteran` (Veterans' Administration lung cancer trial, 137) and `aml` (23). Source:
the CRAN source of survival 3.8-13 (LGPL >= 2), `https://cran.r-project.org/src/contrib/survival_3.8-13.tar.gz`,
downloaded to `~/Code/cs2680-scratch/public-survival/`; `data/cancer.rda` is read with the `rdata` package (no R
installed). The three tables are small, so copies are in the repository (`tests/data/survival/*.csv`, 17 KB); the
script checks them against the `.rda` value by value. Script `eval/public_validation/survival_r.py`; table
`results/survival_r.csv`, summary `.json`. Run without the model, as the tools compute (statsmodels' `SurvfuncRight`,
`survdiff` and `PHReg` with Efron ties, plus the parts written here: log-scale CIs, R's median rule, observed and
expected events, the global tests, concordance, `cox.zph`).

**References.** R's own printed output, from the same tarball: `tests/cancer.Rout.save` (survfit by `ph.ecog`), the
package vignette `inst/doc/survival.pdf` (survfit by sex and `ph.ecog`; `coxph(~ age + sex + wt.loss)` and its
`cox.zph`; `cox.zph` on veteran with identity and log time; `survdiff` on aml), `inst/doc/concordance.pdf` (veteran
concordance) and `tests/doublecolon.Rout.save` (stratified log-rank). lung by sex is not in the package's saved
output; its values (log-rank 10.3, coefficient -0.531, HR 0.588, medians 270 and 426) are R's print as reproduced in
Zabor's "Survival analysis in R" tutorial and in the task statement. Nothing was fitted to these numbers: the code was
written first, and the first run agreed except for one bug in our own median CI (below).

| data | quantity | R | BenchAnalyst |
|---|---|---|---|
| lung | log-rank by sex: chi-square (1 df); observed / expected | 10.3; 112 / 91.6, 53 / 73.4 | 10.33 (p 0.00131); 112 / 91.58, 53 / 73.42 |
| lung | Cox ~ sex: coefficient, HR, SE, p | -0.531, 0.588, 0.1672, 0.00149 | -0.5310, 0.5880, 0.1672, 0.00149 |
| lung | KM median (95% CI), sex = 1 / 2 | 270 (212-310) / 426 (348-550) | 270 (212-310) / 426 (348-550) |
| lung | KM median (95% CI), ph.ecog = 1 / 2 | 306 (268-429) / 199 (156-288) | 306 (268-429) / 199 (156-288) |
| lung | summary(survfit) for ph.ecog 0 and 2 at 13 times: n at risk, events, survival, std.err (Greenwood), 95% CI | printed to 3-5 digits | counts identical; largest difference 0.00045 (within R's rounding) |
| lung | KM median, LCL, UCL for the 7 sex x ph.ecog groups (e.g. sex 2, ph.ecog 0: 705, 350, NA) | 7 rows | identical in all 21 values, including the NAs |
| lung | Cox ~ age + sex + wt.loss (n 214, 152 events): coefficients and SEs | 0.0200882 / 0.0096644, -0.5210319 / 0.1743541, 0.0007596 / 0.0061934 | identical to 7 digits |
| lung | the same: HR 95% CIs; LR, Wald, score chi-square; concordance | 1.0011-1.0398, 0.4220-0.8359, 0.9887-1.0130; 14.67, 13.98, 14.24; 0.612 | identical |
| lung | cox.zph(that model), default KM time: age, sex, wt.loss, global | 0.5077, 2.5489, 0.0144, 3.0051 | 0.5077, 2.5489, 0.0144, 3.0051 |
| veteran | cox.zph(coxph(~ trt + celltype + karno)), identity time: trt, celltype (3 df), karno, global (5 df) | 0.00493, 18.41391, 6.05160, 20.87086 | 0.00493, 18.41391, 6.05160, 20.87086 |
| veteran | the same, log time | 0.215, 13.586, 10.079, 21.451 | 0.215, 13.586, 10.079, 21.451 |
| veteran | concordance: karno + age + trt; + celltype; + prior; karno + age + trt stratified by celltype | 0.7119, 0.7384, 0.7359, 0.6986 | 0.7119, 0.7384, 0.7359, 0.6986 |
| aml | log-rank by maintenance: chi-square; observed / expected; (O-E)²/E | 3.4; 7 / 10.69, 11 / 7.31; 1.27, 1.86 | 3.40; 7 / 10.69, 11 / 7.31; 1.27, 1.86 |
| lung | stratified log-rank (sex, strata inst): observed events | 111, 53 | 111, 53 (chi-square 8.52; no printed R value to compare) |

49 of 49 compared values agree at R's printed precision (`results/survival_r.json`). The only disagreement in the
first run was ours: the median CI came out with its limits swapped (the lower limit is where the *lower* confidence
curve crosses 0.5); fixed before the table above, and covered by the tests. Two values have no R printout at hand
and are reported, not compared: veteran medians by treatment, 103 (59-132) and 52.5 (44-95) days (the 52.5 is R's
midpoint rule for a curve that sits exactly at 0.5), and the stratified log-rank chi-square above. The same checks run
as unit tests (`tests/test_survival_reference.py`, 17 tests), and through the session as the tools call it (lung's
1/2 status is read as R reads it, with an info finding).

**Limits of this check.** These are clinical cohorts, not animal studies; they validate the statistics (Kaplan-Meier,
Greenwood, medians, log-rank, Cox, cox.zph, concordance), not the tumour-growth parts (volumes, the two growth views,
TGI, growth rates, the mixed model, time to threshold) or the data checks. Those are checked on synthetic studies with
known truth and planted problems (`benchanalyst/synth_survival.py`, `tests/test_survival.py`: rates, TGI and the
mixed-model rate difference recovered exactly from noise-free growth; each planted problem raises its finding, and
no data problem is raised on clean data). No public tumour-growth data set with published TGI was checked.
## 7. Calcium imaging ROIs (`calcium.py`): Neurofinder 00.00

**Data.** Neurofinder training set 00.00 (CodeNeuro Neurofinder challenge; Svoboda Lab, Janelia, contributor Simon
Peron): awake mouse vS1, two-photon raster scanning, GCaMP6s, 196 µm deep, 512 x 512 px at 1.15 px/µm, 3,024 frames at
7 Hz, with 330 manually annotated regions (`regions/regions.json`). Downloaded from the challenge's S3 bucket
(`neurofinder.00.00.zip`, 1.04 GB) to `~/Code/cs2680-scratch/public-calcium/nf0000/`, converted once to one
uncompressed OME-TIFF (TYX, frame rate and pixel size in the metadata, 1.6 GB) and the zip deleted. Script
`eval/public_validation/calcium_neurofinder.py`; per-quadrant table `results/calcium_neurofinder.csv`, summary `.json`.
No other Neurofinder set was run (disk limit 3 GB and time).

**What was run.** `PYTHONPATH=. python eval/public_validation/calcium_neurofinder.py 00.00` (under `nice -n 19` with 2
threads). BenchAnalyst reads the OME-TIFF memory-mapped, one 256 x 256 quadrant at a time (`crop`), at full resolution
and all frames: `load(frame_rate_hz=7, pixel_size_um=1/1.15, crop=quadrant)`, `motion_correct()`,
`detect_rois(method=..., cell_diameter_um=12)` with every other default, then `traces()` and `events()`.
**Parameters were fixed before the first run** (module defaults set on synthetic movies only; 12 µm is the module's
default soma size, not fitted). Two arms: `method='correlation'` (default) and `method='mean'`.

**Matching.** An annotated region is scored in a quadrant when its centroid lies in the quadrant's motion-valid area
(317 of 330 regions); detected ROIs likewise. One-to-one greedy matching (a) by centroid distance <= 5 px (the
`neurofinder` package matches by centre distance; its default has no cutoff, 5 px is our choice), (b) by IoU >= 0.3
and >= 0.5.

**Two runs, both reported.** Run 1 (the module as committed in `392b796d`) failed at motion correction: 00.00 contains
61 blank (all-zero) frames (frames 2179-2240); registering them gave shifts up to 63 px, the motion-valid area shrank
and only 144 regions were scored (F1 0.30 at 5 px on what remained; `results/calcium_neurofinder_run1.*`). The module
had no check for blank frames. We added one (blank frames are found, replaced by the mean image, left out of the time
used for rates, and reported as a new finding `calcium.blank_frames`) and a guard that replaces an isolated failed
registration by the running median of the shifts. **No ROI or trace parameter changed.** Run 2 (results below):
largest shift 1.9-6.2 px per quadrant, 51-62 s per arm for the four quadrants on the laptop CPU.

| arm | annotated / found | centroid <= 5 px: TP, recall, precision, F1 | IoU >= 0.3: TP, recall, precision, F1 | IoU >= 0.5: TP, recall, precision, F1 | unflagged ROIs only (5 px): found, precision |
|---|---|---|---|---|---|
| correlation (default) | 317 / 163 | 63, 0.199, 0.387, 0.263 | 55, 0.174, 0.337, 0.229 | 35, 0.110, 0.215, 0.146 | 54, 0.556 |
| mean image | 317 / 153 | 55, 0.174, 0.359, 0.234 | 47, 0.148, 0.307, 0.200 | 29, 0.091, 0.190, 0.123 | 68, 0.294 |

**Reading the result honestly.** This is a poor ROI detector on dense in vivo data: about one annotated cell in five is
found. Only 15-35% of the annotated regions per quadrant (`true_mean_corr_above_threshold_pct` in the table) have a mean
correlation-image value above the module's seed threshold (median + 3 robust SD), so most annotated cells are not
distinct in our local correlation image (weakly active or silent during the recording, overlapping, or out of focus),
and a correlation-seeded, half-maximum method cannot find them; the mean-image arm does not do better. About half of
the ROIs found are flagged by the shape check as not cell-like; the unflagged ones are annotated cells 56% of the time
(correlation arm), so the flags carry information but the review card is needed. Dedicated tools (suite2p, CaImAn)
model overlapping sources, register non-rigidly and use activity over the whole movie, and are better at this kind of
data; we did not run them here (licences, see `docs/CAPABILITIES.md` section 2c), so no number comparison is made.
What this check does show: the reader, the cropping and memory-mapping path, motion correction on a real two-photon
movie with dropped frames (after the fix), and that trace and event steps run on 3,024-frame movies in about 15 s per
256 x 256 quadrant.

**Run 3 (2026-12-11), a new correlation detector** (`claude-fixes`; `eval/CLAUDE-CALLER-NOTES.md` item 6). Seeds are
peaks of a Laplacian of Gaussian on each pixel's partial correlation with a soma-sized disk (the surrounding ring's
signal taken out), and ROIs are cut at 0.3 of their peak. It was developed on three quadrants (first 1,800 frames,
not the benchmark's quadrant), so this run is not independent of the development data. Run 2's results are kept as
`results/calcium_neurofinder_run2.*`. The mean-image arm did not change.

| arm | annotated / found | centroid <= 5 px: TP, recall, precision, F1 | IoU >= 0.3: TP, recall, precision, F1 | IoU >= 0.5: TP, recall, precision, F1 | unflagged ROIs only (5 px): found, precision |
|---|---|---|---|---|---|
| correlation, run 3 | 317 / 213 | 93, 0.293, 0.437, 0.351 | 90, 0.284, 0.423, 0.340 | 46, 0.145, 0.216, 0.174 | 177, 0.492 |

The unflagged ROIs now find 87 annotated cells (recall 0.274, against 0.095), because half-maximum cuts no longer
leave most ROIs too small for the shape check. It is still a poor detector next to dedicated tools.

**Run 4 (2026-12-13), Cellpose-SAM** (`calcium-cellpose`; PROTOCOL.md 2026-12-13 22:30). A third arm, method
`cellpose`: cellpose 4.2.1.1 with its `cpsam_v2` weights (installed outside the lock) on a two-channel image of the mean
and correlation images at the stated 12 um, cellpose's own thresholds. Developed on the three quadrants outside the
benchmark's (first 1,800 frames); the benchmark crop was then checked once under a registered rule (`auto` keeps
cellpose only if it beats `correlation` there): 59 of 99 annotated cells found at precision 0.81, F1 0.686, against
35 of 99 and F1 0.435 for `correlation`. This run covers all four quadrants and all frames, so it is not independent
of the development data. `correlation` is now 0.371 (run 3: 0.351) because of the 0.1.1 change to its seeds. Run 3's
results are kept as `results/calcium_neurofinder_run3.*`.

| arm | annotated / found | centroid <= 5 px: TP, recall, precision, F1 | IoU >= 0.3: TP, recall, precision, F1 | IoU >= 0.5: TP, recall, precision, F1 | unflagged ROIs only (5 px): found, precision |
|---|---|---|---|---|---|
| cellpose, run 4 | 317 / 258 | 184, 0.580, 0.713, 0.640 | 181, 0.571, 0.702, 0.630 | 142, 0.448, 0.550, 0.494 | 223, 0.762 |
| correlation, run 4 | 317 / 249 | 105, 0.331, 0.422, 0.371 | 102, 0.322, 0.410, 0.360 | 55, 0.174, 0.221, 0.194 | 200, 0.475 |
| mean image, run 4 | 317 / 153 | 55, 0.174, 0.359, 0.234 | 47, 0.148, 0.307, 0.200 | 29, 0.091, 0.190, 0.123 | 68, 0.294 |

Cellpose finds silent cells too (cells that never fire in these frames, most of the annotations), so the "active"
call changed with it: it used to be "at least one event", which soma-sized disks with no cell in them passed 66-89%
of the time on the development quadrants (neuropil fluctuations after subtraction). An ROI is now active when its
largest event exceeds the 95th percentile of the largest events of background sites (soma-sized disks away from every
ROI, analysed the same way). Cross-validated on the development quadrants (the level from half the sites, tested on
the other half): 8.6% of background sites pass; 54 of 55 clearly active annotated cells are called active, 27 of 69
quiet ones. On the benchmark crop 69% of cellpose's ROIs are active (98.6% under the old rule). The whole movie had
shown 100% active in every quadrant under the old rule; with the new rule it showed how 61 dropped frames and the
seconds around them inflated every baseline, so frames with residual motion, failed registration, no signal or a
dimmed field are now left out of the baseline (filled from their neighbours) and no event may peak within 2 s of
them. Active per quadrant over all frames (cellpose): 71, 46, 21 and 56%; the benchmark quadrant's 21% over all frames
against 69% on its first 1,800 frames is not explained here (looking would mean developing on it).

**Limits of this check.** One data set, one indicator, training labels only (no test-set scoring). Event detection,
ΔF/F, neuropil correction, stimulus responses, synchrony, bleaching and the other findings are checked only on synthetic
movies with known truth (`tests/test_calcium.py`).

## 8. Multiplex immunoassays (`multiplex.py`): xPONENT and Bio-Plex exports with the vendor's own concentrations

**Data** (downloaded to `~/Code/cs2680-scratch/public-multiplex/`, sources and licences in its `SOURCES.md` and in
the table below). Real Luminex xPONENT output CSVs whose `Result` block holds xPONENT's concentrations: the drLumi
paper's plate (PLOS ONE 2017, S1 file; xPONENT 3.1, 30-plex cytokines, 16 standards), 32 CDC shinyMBA plates
(xPONENT 4.2, FlexMAP 3D, 1-3 antigens, 10 standards), 4 MAGPIX plates from spakowiczlab/bewell (xPONENT 4.3, R&D
panels of 1-13 analytes) and 4 SQA-Quantist test files (xPONENT 3.1-4.2, up to 50-plex). Two Bio-Plex Manager exports
from LabKey's test data (per-analyte sheets with Obs Conc). nCal's QIL3 standards (6 runs, no vendor answer). beadplexr's
LEGENDplex data (human growth factor 13-plex, standards C0-C7 in duplicate and one sample as event tables) with
beadplexr's own per-bead MFIs. No real MSD Discovery Workbench export with calculated concentrations was found (only
synthetic ones), so **the MSD reader is checked on synthetic files only**. Script
`eval/public_validation/multiplex_public.py`; summary `results/multiplex_public.json`, per file
`results/multiplex_public_files.csv`. Run without the model, module defaults (model 'auto', recovery 70-130%, CV
20%, 50 beads), nothing tuned on these files.

**1. Reading.** All 41 xPONENT files and both Bio-Plex files were read; standards, expected concentrations, blank wells,
dilutions and the vendor's results were found in each. Two reader fixes came from these files and are in the module:
real xPONENT files head the expected-concentration table `Reagent` (it was not read at first), and a sample run as a
dilution series in one Bio-Plex export had its wells treated as replicates (now one row per dilution).

**2. The numbers the vendor used.** Our background subtraction (Median minus the mean of the blank wells) against the
file's `Net MFI` block, and xPONENT's `Result` recomputed from our net MFI and our dilution with xPONENT's own 5PL
coefficients (`Analysis Coefficients`):

| source | files | net MFI equal to the file's | xPONENT Result reproduced (0.1%) |
|---|---|---|---|
| drLumi (PLOS ONE S1) | 1 | 2880/2880 | 2580/2580 |
| CDC shinyMBA | 32 | 7290/7296 | 6931/7090 (the misses are in plates 1, 7 and 14, where the files' own Result does not follow their coefficients) |
| bewell (MAGPIX) | 4 | 3734/3734 | 3367/3367 |
| SQA-Quantist tests | 4 | 12430/12430 | 8592/8592 |

**3. Our analysis against the vendor's concentrations** (samples only; our own fit and range; "pairs" = samples where
both give a number and the vendor's lies inside its standards):

| source | analytes quantified | pairs | within 10% | within 20% | median ratio ours/vendor (median of files) | with the 5PL forced: within 20% |
|---|---|---|---|---|---|---|
| drLumi (PLOS ONE S1) | 30/30 | 1471 | 66.5% | 88.3% | 1.026 | 88.7% |
| CDC shinyMBA | 75/77 | 2499 | 86.5% | 94.5% | 1.002 | 94.6% |
| bewell (MAGPIX) | 38/39 | 827 | 76.9% | 90.0% | 0.991 | 93.3% |
| SQA-Quantist tests | 198/198 | 2580 | 88.7% | 97.0% | 0.993 | 97.0% |
| Bio-Plex pnLINCO (13-plex, 4PL in BPM) | 13/13 | 496 | 100% | 100% | 0.998 | |
| Bio-Plex plate 1 (5 regions) | 2/5 | 6 | 100% | 100% | 0.995 | |

Over the 41 xPONENT files, about 6,905 of 7,377 pairs (93.6%) are within 20% of xPONENT. How the statuses cross:
- The vendor censored a sample ("< x"): we report `<LLOQ` in every such case (186/186 drLumi, 3/3 CDC, 12/12 bewell,
  134/134 SQA). The vendor said "> x": we report `>ULOQ` in 88 of 89 (one drLumi sample is in our range).
- The vendor gave a number below or above its own standards (xPONENT extrapolates): we report `<LLOQ`/`>ULOQ` in 652 of
  670 such cases (the other 18 are just inside a standard's edge after our own fit).
- The vendor gave a number inside its standards and we report `<LLOQ` or `>ULOQ`: 367 (drLumi), 269 (CDC), 170 (bewell),
  9 (SQA). Our range is narrower: it also requires the replicates' back-calculated concentrations to agree within 20%,
  which drops the flat ends of the curve (standards in range: 344/480 drLumi, 596/750 CDC, 212/266 bewell, 1305/1386
  SQA). This is a choice, stated in the methods; it reports fewer numbers than xPONENT, never more.
- One well of a replicate pair censored by xPONENT and the other a number (a failed well): 189 such SQA pairs are in our
  range as the mean of the two wells and carry `multiplex.high_replicate_cv`; we do not drop a well ourselves.
- Analytes refused: "antigen 3" on 2 CDC plates (plate 25: fewer than 3 standards within the range rule, with low bead
  counts; plate 31: standards out of order above the noise floor) and 1 bewell analyte (TNF-alpha on one plate: poor
  fit, low beads, most samples out of range); on Bio-Plex plate 1, two regions whose standards reach
  only 100-200 MFI with 30-50% replicate CVs, and the kit's empty "Blank" region. A first version refused "antigen 3" on
  10 CDC plates because its lowest standards (single wells at the background) wander up and down; falls are now counted
  only from standards above a noise floor (3 blank SDs or 2% of the top standard), which the module states.

**4. Standards without a vendor answer.** nCal QIL3 (6 runs of 10 standards in duplicate): 1 run quantified; 59% of
standards back-calculate within 70-130%, and the replicate MFIs differ by up to 25%, so the CV rule leaves fewer than
3 consecutive standards in the other 5 runs.

**5. LEGENDplex (beadplexr).** Our bead classification (mixtures on FSC/SSC and on the classification channel, see
CAPABILITIES §2e) gives reporter medians within 5% of beadplexr's own per-bead MFIs for 92.7% and within 10% for 97.9%
of 234 bead x file pairs (median ratio 1.004; worst 0.75 and 1.11). The reporter values in this data set are on a
compressed scale (C0 median 7.2, C7 13.4), which the medians do not depend on but curve fits do: fitted on the values
as given, 4 of 13 analytes are quantified and 64% of standards recover within 70-130%; after 2^value (assuming log2),
2 of 13 and 59%. The standards' steps are irregular in beadplexr's own MFIs too (for example 7.3, 8.7, 9.4-10.0, 12.0
for C2-C5), so this data set checks the classification, not the curves.

**Limits of this check.** The vendor's concentrations are another program's answer, not the truth; agreement shows
that the reader reads what xPONENT and Bio-Plex Manager read and that the fits agree where both report a number. No
public plate with spiked recoveries or dilution linearity was analysed; the hook effect, low-bead, swapped-standard and
high-blank checks are checked on synthetic plates only (`tests/test_multiplex.py`); MSD only on synthetic files; the
LEGENDplex curves not at all on public data with a known answer.

| data | licence / terms |
|---|---|
| drLumi plate (PLOS ONE 2017, S1 file; also drLumi `inst/extdata`) | CC BY 4.0 (PLOS); drLumi GPL (>= 2) |
| CDC shinyMBA sample xPONENT files | Apache-2.0 |
| spakowiczlab/bewell cytokine exports | PolyForm Noncommercial 1.0.0 |
| SQA-Quantist test data | no licence stated (used locally only, nothing redistributed) |
| LabKey commonAssays Bio-Plex test exports | Apache-2.0 |
| nCal `dat.QIL3` | GPL (>= 2) |
| beadplexr `lplex`, `analyte_mfi`, panel files | MIT |

## 9. DNA gel band sizing (`gel.py`): GelGenie ladder gels (added 2026-12-02)

**Data.** The 35 "quantitation ladder gels" of GelGenie (Aquilina et al., Nat Commun 2025; Zenodo 10.5281/zenodo.14641949,
CC BY 4.0): raw 1360 x 1024 grayscale imager TIFFs (UVP BioDoc-It, 1% TAE agarose), every lane loaded with one ladder
in varying amounts. Only the 15 gels with the Invitrogen 1 Kb Plus DNA Ladder (10787018; `*_Thermo.tif`) are used: its
18 band sizes are in BenchAnalyst's ladder table from Invitrogen's sheet MAN0000898. The 20 NEB gels are left out:
NEB's band list could not be read from neb.com, and BenchAnalyst holds no NEB sizes. All 15 gels are 8-bit (flagged
non-quantitative; sizing is what is tested). Downloaded to `~/Code/cs2680-scratch/public-gel/` (the TIFFs are
LZW-compressed: `read_blot` now falls back to Pillow when imagecodecs is missing). Script
`eval/public_validation/gel_gelgenie.py`; per band `results/gel_gelgenie.csv`, per gel `results/gel_gelgenie_gels.csv`
and `results/gel_gelgenie_per_gel_sizing.csv`, summary `results/gel_gelgenie.json`.

**Test.** No parameter set per gel: lanes from the column profile (no lane count given), each lane fitted alone as the
ladder (recognition), then the leftmost and rightmost recognised lanes used as the two ladders to size every band of
the lanes between them, whose true sizes are known. A band's true size is its identity in its own lane's ladder
alignment (all lanes read against the best-matched one), so the error measures the edge ladders' sizing, not a
nearest-size guess. Default fit (PCHIP), primer-dimer cutoff off.

| | result |
|---|---|
| lanes found / recognised as the ladder (alone) | 211 / 178 (the unrecognised are mostly faint, partial lanes at the gel edges) |
| bands matched per recognised lane (median per gel) | 14-18 of 18 |
| leave-one-out size error of the ladder bands, RMS (median per gel) | 2.0% (1.6-2.9%) |
| bands sized against two edge ladders (with a known identity) | 2077 |
| median absolute size error, two ladders / left ladder only | **1.3%** / 2.1% |
| within 5% / within 10% (two ladders) | 82% / 91% |
| within 10%, per gel | median 97%; 9 of 15 gels >= 95%; worst gel (12) 24% |
| median error by size (two ladders): 100-500 / 500-1500 / 1500-5000 / 5000-15000 bp | 3.5% / 0.9% / 1.1% / 1.3% |
| stated uncertainty (2u) covers the error | 72% of bands |

The two-ladder correction halves the error of the one-ladder fit on these gels, which have a visible smile. Small
fragments (100-500 bp) are sized least well: they sit where the long run compresses the bottom of the gel. The stated
uncertainty is too small for about a quarter of the bands (it comes from the ladder's own residuals and does not
include the lane-to-lane interpolation). In gel 12 (and parts of 10, 11 and 32) the ladder alignment still slips by a
band in some lanes: those errors are tens of percent, not small biases. A sheet that names the ladder lanes and a
`top_band_bp` avoid most of this in an analysis; this test gives neither.

**Honest caveat.** These are not held-out numbers. The first run on these gels exposed failures (faint edge lanes
"recognised", the strongly compressed top of a long run aligned one band off), and the matching rules (penalty for
skipped bands, extension along the local curve to the next peak only, reading lanes against the best one, dropping
lanes that do not line up) were changed while looking at gels 1 and 4. A rule that fixed a synthetic case but lowered
these numbers (91% -> 85% within 10%) was reverted. The gels hold ladders only, so **genotype calling and digests are
validated on synthetic gels only** (`tests/test_gel.py`): no public genotyping gel was found with stated genotypes,
stated allele sizes and an identified ladder under an open licence (a CC BY genotyping figure without a ladder lane,
PLOS ONE 2011 e14526, and two small public-domain PCR figures with an unnamed 100 bp ladder were found and not used).

## 10. Bulk RNA-seq (`bulkrna.py`, `omics_de.py`): pasilla and RNAseq123

Added 2026-12-02. Script `eval/public_validation/bulkrna_public.py` (seconds); summary `results/bulkrna_public.json`.
Run directly on the modules (no model, no agent). Data in `~/Code/cs2680-scratch/public-omics/` (set `OMICS_SCRATCH`).

**Data.**
- pasilla (Brooks AN et al., Genome Res 2011;21:193-202; GEO GSE18508; Bioconductor data package `pasilla` 1.42.0,
  https://bioconductor.org/packages/3.24/data/experiment/src/contrib/pasilla_1.42.0.tar.gz, LGPL; byte-identical to
  the copy DESeq2 ships in `inst/extdata`): `pasilla_gene_counts.tsv` (14,599 Drosophila genes x 7 samples: 4
  untreated, 3 pasilla knockdown) and `pasilla_sample_annotation.csv` (condition, single-read / paired-end).
- RNAseq123 (Law et al., F1000Research 2016, "RNA-seq analysis is easy as 1-2-3 with limma, Glimma and edgeR"):
  the 9 per-sample count files of GEO GSE63310 (mouse mammary basal, luminal progenitor (LP) and mature luminal
  (ML) cells, 3 each, sequenced on lanes L004/L006/L008; Sheridan JM et al., BMC Cancer 2015;15:221), from
  https://ftp.ncbi.nlm.nih.gov/geo/series/GSE63nnn/GSE63310/suppl/GSE63310_RAW.tar. Vignettes: DESeq2
  (https://bioconductor.org/packages/release/bioc/vignettes/DESeq2/inst/doc/DESeq2.html, built 2026-11-24 with
  DESeq2 1.54.0) and RNAseq123 1.38.0 (.../workflows/vignettes/RNAseq123/inst/doc/limmaWorkflow.html, run with
  limma 4.0.0 and edgeR 5.0.0; use its printed tables, its prose quotes older numbers).

**References** (printed in the vignettes, copied into the script; nothing was re-run in R).
- DESeq2 vignette, DESeq2 1.54.0: `keep <- rowSums(counts(dds) >= 10) >= 3` leaves 8,148 genes; `results(dds)` for
  design `~ condition` (treated vs untreated): padj < 0.1: 533 up, 536 down (1,069); alpha = 0.05: 416 up, 437 down
  (853); 0 outliers, 0 low counts; baseMean, log2FC, lfcSE, stat, p, padj of 10 genes; for `~ type + condition`
  log2FC, lfcSE, p, padj of 6 genes.
- RNAseq123 workflow (limma 4.0.0, edgeR 5.0.0): 27,179 genes; `filterByExpr(x, group=group)` keeps 16,624; TMM
  factors 0.894 1.025 1.046 1.046 1.016 0.922 0.996 1.086 0.984; voom's lowess span 0.401; `~ 0 + group + lane`,
  contrasts Basal-LP, Basal-ML, LP-ML; `summary(decideTests(efit))` after voom, lmFit, contrasts.fit, eBayes (BH 0.05);
  the same after `treat(vfit, lfc = 1)`; 2,782 genes DE in both basal comparisons after treat.

**Method.** RNAseq123: `omics_de.filter_by_expr`, `tmm_factors`, `build_design(group, covariates=["lane"])`, `voom`
(library size x TMM factor), `lm_fit` with the voom weights, `ebayes`, `contrast_table`, BH 0.05; treat's p-value
computed from our moderated t's SE and df as limma's `treat` does (in the script only). pasilla: the vignette's
filter, `size_factors` (median of ratios), `nb_glm` (DESeq2-style dispersions, Wald, Cook's) and
`independent_filter_padj` at alpha 0.1 and 0.05; then BenchAnalyst's own default path on the same file through
`BulkSession` (filterByExpr, TMM, limma-voom; and its NB GLM).

**RNAseq123: identical to limma/edgeR.**

| | BenchAnalyst | published (limma 4.0.0 / edgeR 5.0.0) |
|---|---|---|
| genes, kept by filterByExpr | 27,179, 16,624 | 27,179, 16,624 |
| TMM factors | 0.894 1.025 1.046 1.046 1.016 0.922 0.996 1.086 0.984 | the same |
| voom lowess span | 0.401 | 0.401 |
| Basal vs LP, down / not sig / up (BH 0.05) | 4646 / 7118 / 4860 | 4646 / 7118 / 4860 |
| Basal vs ML | 4936 / 7008 / 4680 | 4936 / 7008 / 4680 |
| LP vs ML | 3141 / 10953 / 2530 | 3141 / 10953 / 2530 |
| treat (lfc = 1): Basal vs LP / Basal vs ML / LP vs ML | 1633/12977/2014, 1777/12793/2054, 223/16211/190 | the same |
| DE in both basal comparisons (treat) | 2,782 | 2,782 |

The vignette prints voom's span 0.401, which is limma 4's `chooseLowessSpan` for 16,624 genes; `voom` was changed to
choose the span the same way (`span="auto"`) before this run. With limma's older fixed span 0.5 (run separately for
this note) the counts are within 0.2% of the published ones (Basal vs LP 4648 / 7113 / 4863, Basal vs ML
4927 / 7026 / 4671, LP vs ML 3135 / 10972 / 2517); with the adaptive span every count matches.

**pasilla: close to DESeq2, about 10% more calls.**

| | BenchAnalyst NB GLM | DESeq2 1.54.0 |
|---|---|---|
| genes after the vignette's filter | 8,148 | 8,148 |
| padj < 0.1: up / down / total | 585 / 586 / 1,171 | 533 / 536 / 1,069 |
| padj < 0.05 (alpha = 0.05) | 457 / 481 / 938 | 416 / 437 / 853 |
| Cook's outliers; genes removed by independent filtering | 0; 0 | 0; 0 |
| baseMean of the 10 printed genes | within 0.001% (same size factors) | |
| log2FC of the 10 printed genes | 8 within 0.0002; FBgn0000024 (6 reads on average) 0.202 vs 0.214 | |
| lfcSE of the 10 printed genes | ratio to DESeq2's: median -3% (-10% to +5%) | |
| p of the 10 printed genes | largest difference 0.025 | |
| `~ type + condition`, 6 printed genes | log2FC within 0.0005 for 4, 0.03 and 0.02 for the two low-count genes; lfcSE -15% to +4% | |

The fold changes agree; the standard errors are mostly a few percent smaller than DESeq2's because our final
dispersions are lower for low- and mid-count genes. The vignette prints DESeq2's dispersions of the first six genes:
they match ours for the high-count genes (FBgn0000017 0.01309 vs 0.01305, FBgn0000032 0.01658 vs 0.01655) and ours
are lower for the others (FBgn0000008 0.0257 vs 0.0308, FBgn0000018 0.0140 vs 0.0152, FBgn0000037 0.095 vs 0.130,
FBgn0000024 0.167 vs 0.240). The fitted trends differ the same way: 0.0146 + 2.10 / mean here, 0.0138 + 2.88 / mean
in DESeq2 (its `dispersionFunction`), and the variance of the log gene-wise estimates is 1.24 here vs 1.03. That is
where the ~10% more calls come from. The steps follow DESeq2's (rough moments start, group-mean means, Cox-Reid profile likelihood per gene, parametric trend, log-normal prior with
the MAD-based variance, MAP, dispersion outliers kept gene-wise, Wald test, Cook's distances with the robust
dispersion, independent filtering); why the gene-wise estimates of the low-count genes come out lower was not
traced (no R here to compare them gene by gene). Report it as: same direction and size of effects, slightly more
liberal calls than DESeq2 on this data set.

BenchAnalyst's default path on the same counts (filterByExpr keeps 7,919 genes; TMM; limma-voom): 971 genes at
FDR < 0.1, 958 of them (98.7%) also called by the NB GLM above; log2FC correlation with the NB GLM 0.988. Its NB GLM
on the filterByExpr genes calls 1,175 (1,155 shared).

**Limits.** Only the printed summaries of the vignettes were available as references (no full DESeq2/limma result
tables), so the per-gene comparison covers 10 + 6 pasilla genes; RNAseq123's agreement is on counts of genes, which
match exactly in all six cells and the overlap. SEQC/MAQC with ERCC spike-ins was not used.

## 11. Proteomics (`proteomics.py`, `omics_de.py`): mixed-proteome benchmarks (human / yeast / E. coli)

Added 2026-12-02. Script `eval/public_validation/proteomics_hye.py` (about a minute); summary
`results/proteomics_hye.json`. Run directly on the module (no model, no agent), from the search engines' protein tables
only. Data in `~/Code/cs2680-scratch/public-omics/hye/`.

**Data.** Digests of human, yeast and E. coli mixed in two proportions (condition A vs B); the human amount is the
same in A and B, so every human protein is a true null.
- **SCIEX TripleTOF 6600** (LFQbench HYE124, 64 variable SWATH windows; Navarro P et al., Nat Biotechnol
  2016;34:1130-1136, PRIDE PXD002952): MaxQuant `proteinGroups.txt` of MaxDIA's library-mode search (Sinitcyn P et
  al., Nat Biotechnol 2021, doi 10.1038/s41587-021-00968-7, PRIDE PXD022589), from
  https://ftp.pride.ebi.ac.uk/pride/data/archive/2021/07/PXD022589/SCIEX-HYE-txt_library_mode.zip (only
  `proteinGroups.txt` and `parameters.txt` taken from the zip by HTTP range requests; MaxQuant 1.6.17.0, match between
  runs off). A = runs 008, 010, 012; B = 009, 011, 013 (community SDRF of PXD002952:
  .../2016/09/PXD002952/PXD002952_community_annotated.sdrf.tsv). A = 65% human, 30% yeast, 5% E. coli; B = 65%,
  15%, 20%: expected log2(A/B) 0 / +1 / -2.
- **timsTOF Pro diaPASEF** (MaxDIA's three-species benchmark): `proteinGroups.txt` from
  .../2021/07/PXD022589/TIMS-HYE-txt_library_mode.zip; runs `A_..._4026-4028` = A, `B_..._4030-4032` = B; same
  proportions as above (MaxDIA Methods), expected 0 / +1 / -2.
- **Orbitrap Exploris 480** (Frey AM et al., J Proteome Res 2026;25:5817-5830, doi 10.1021/acs.jproteome.6c00328,
  PRIDE PXD068065): DIA-NN 1.9.2 `HYE_with_normalisation_report.pg_matrix.tsv` from
  https://ftp.pride.ebi.ac.uk/pride/data/archive/2026/11/PXD068065/ (25 runs searched together, DIA-NN's default
  cross-run normalisation). Run names give human:yeast:E. coli %; used the paper's comparison C1, 70/20/10 (A, 5 runs,
  one named `..._70_20_100_4`) vs 70/10/20 (B, 5 runs): expected 0 / +1 / -1. The other mixes were not used.

**Method (parameters fixed before the first run, module defaults).** `ProtSession.load` (MaxQuant: LFQ intensity;
DIA-NN: the pg_matrix MaxLFQ values), a sample sheet with A/B from the SDRF / run names, `filter` (contaminants,
decoys, only-by-site; >= 2 valid values in at least one group), `process` (log2; normalization 'auto' = none, the
engines' MaxLFQ values), `missingness`, `de` A vs B (limma-trend, no imputation, >= 2 observed values per group), then
`species_ratios`. Species from the UniProt entry names in the FASTA headers / Protein.Names (groups holding several
species set apart). A second run with down-shift imputation (`impute("downshift")`) gives the sensitivity check.
"Called" = BH FDR < 0.05; the second figure adds a log2 fold change beyond ±0.5 (the planted changes are 1-2 log2 units).

| data set | groups kept / tested | species: n, median log2(A/B) (expected), IQR | called at FDR 0.05 (and log2 FC beyond ±0.5) | human called (false-positive rate) | FDP of the calls (and log2 FC beyond ±0.5) | with down-shift imputation |
|---|---|---|---|---|---|---|
| SCIEX TripleTOF 6600 (MaxQuant/MaxDIA) | 3930 / 3352 | human 1724, +0.03 (+0), -0.04 to +0.09; yeast 1020, +1.04 (+1), +0.70 to +1.17; ecoli 608, -1.98 (-2), -2.28 to -1.64 | yeast 67.9% (66.8%); ecoli 79.4% (79.1%) | 6.8% (1.2%); FDR 0.01: 2.0% | 10.1% (2.8%) | 227 hits only with imputed values (ecoli 151, yeast 67, human 9) |
| timsTOF Pro diaPASEF (MaxQuant/MaxDIA) | 8736 / 7797 | human 4591, +0.02 (+0), -0.04 to +0.08; yeast 1797, +1.08 (+1), +0.91 to +1.19; ecoli 1409, -2.02 (-2), -2.29 to -1.56 | yeast 78.1% (77.1%); ecoli 78.6% (78.4%) | 23.0% (1.1%); FDR 0.01: 9.8% | 30.6% (3.4%) | 312 hits only with imputed values (ecoli 177, yeast 114, human 21) |
| Orbitrap Exploris 480 (DIA-NN) | 8327 / 7465 | human 4648, +0.02 (+0), -0.03 to +0.08; yeast 1319, +0.85 (+1), +0.76 to +0.96; ecoli 1498, -1.15 (-1), -1.23 to -1.08 | yeast 94.5% (91.7%); ecoli 98.8% (98.5%) | 12.0% (1.1%); FDR 0.01: 4.3% | 17.2% (1.9%) | 433 hits only with imputed values (yeast 213, ecoli 144, human 76) |

**What this shows.**
- Accuracy: the median measured log2 ratio is within 0.04 (SCIEX), 0.08 (timsTOF) of the expected value for every
  species in the two MaxQuant/MaxDIA sets. In the DIA-NN Exploris set (pg_matrix "with normalisation") yeast is
  compressed (0.85 for 1) and E. coli expanded (-1.15 for -1); the human proteins stay at 0.02, so this is in the
  table's values (DIA-NN's quantification/normalization of this run set), not in BenchAnalyst's processing, which left
  them as they were.
- False positives on the constant human proteome: at FDR 0.05 alone 6.8% (SCIEX), 23% (timsTOF), 12% (Exploris) of
  human proteins are called. The replicates are injections of the same two mixes, so within-group variance is tiny and
  the small systematic human shifts (IQR about -0.04 to +0.08 log2) become "significant"; the FDR controls the error
  of the test, not of the assumption that human proteins are unchanged in the measurement. With a log2 fold-change
  cut-off of ±0.5 added, 1.1-1.2% of human proteins are called and the observed false discovery proportion of the
  calls is 1.9-3.4% (this cut-off was added to the report after the first run; the processing was not changed).
- Imputation: with down-shift imputation 227 / 312 / 433 calls are significant only with imputed values. Most are
  yeast and E. coli proteins missing at low abundance in the condition where they are diluted (a real difference
  here), but 9 / 21 / 76 are human proteins (false). Imputation also lowers the share of yeast and E. coli proteins
  called among those tested (SCIEX 67.9% to 60.1% and 79.4% to 67.8%). The sensitivity rerun reports these calls
  (`proteomics.imputation_driven_hits`) so they can be shown apart.
- Checks: missing values are MNAR-like in all three (Spearman rho -0.43 to -0.46 between missing fraction and mean
  intensity). On the Exploris table the trypsin autolysis peptides (on its contaminant list, `Cont_P00760`) are
  27-43% of each run's intensity, and the first run of the check called every run contaminated. The check now
  reports the digestion enzyme apart (`proteomics.protease_high`, info) and counts skin keratins only as keratin
  contamination (KRT8/18/19, also on that list, are lysate proteins). No other finding fired.

**Limits.** Three benchmark sets of technical replicates; no biological variance, so FDR control on real biological
replicates is not tested here. The reference is the known mixing ratio, not another tool's result table. TMT, FragPipe
and Spectronaut tables were checked only on synthetic files (`tests/test_proteomics.py`).

## Things needed outside the four modules (not edited here)

- `docs/CAPABILITIES.md` should mention 1536-well plates and the new `step` / `no curve` IC50 statuses.
  `methods.py`/the methods text of the plate reader does not yet describe the two rules. The rules are
  `NO_CURVE_R2 = 0.5` and "10-90% transition narrower than the dose spacing".
- The agent's prompt or report checks may need to accept IC50 texts "between a and b uM" and "not determined".

## Data licences

| data | licence / terms |
|---|---|
| `pcr` package extdata (Livak 2001, Yuan 2006 values) | GPL-3 (package); Yuan et al. 2006 CC BY 2.0 |
| GDSC2 release 8.5 raw and fitted data | GDSC terms: free for academic/non-commercial research |
| Loughran et al. 2022 dual-luciferase source data, Zenodo 7396253 | CC BY 4.0 |
| Chen 2026 BCA plate, Figshare/Monash Bridges 10.26180/32609382 | CC BY 4.0 |
| LI-COR western blot scans, Mendeley vwcy56z5jh v1 | CC BY 4.0 |
| BBBC013v1 | CC BY 3.0 |
| BBBC024v1 (3-D HL60 nuclei, D. Svoboda) | CC BY 3.0 |
| RDML consortium example files (rdml-tools, rdmlpython); R package RDML extdata | MIT |
| Zenodo 8313356 (zebrafish CFX export) | CC BY 4.0 |
| SLqPCR / NormqPCR data sets (Vandesompele 2002; Andersen 2004) | GPL (>= 2) / LGPL-3 (packages); data from the papers |
| Colocalization Benchmark Source (CBS) image sets | CC BY-NC-SA 4.0 |
| BBBC005v1 (SIMCEP synthetic cells), BBBC039v1 (U2OS nuclei) | CC BY 3.0 (BBBC005), CC0 1.0 (BBBC039) |
| GelGenie quantitation ladder gels, Zenodo 14641949 (Aquilina et al. 2025) | CC BY 4.0 |
| R `survival` 3.8-13 data sets lung, veteran, aml (copies in `tests/data/survival/`), its saved test output and vignettes | LGPL (>= 2) (package) |
| Neurofinder 00.00 (CodeNeuro; Svoboda Lab, Janelia) | no licence stated in the challenge repository (the evaluation code, `neurofinder-python`, is MIT); data credited to the contributing lab; used for validation only, not redistributed |
| pasilla 1.42.0 (Bioconductor data package; Brooks et al. 2011) | LGPL (package) |
| GEO GSE63310 (RNAseq123 counts) | NCBI GEO public data (no restriction stated by NCBI; not re-checked: the NCBI disclaimer page was not reachable) |
| PRIDE PXD022589 (MaxDIA), PXD068065 (Frey et al. 2026) | CC0 (PRIDE) |
| PRIDE PXD002952 (LFQbench; its community SDRF) | EBI terms of use |

No downloaded data are in the repository, except the three small R survival tables (17 KB) the tests need. The
result tables hold derived numbers and published reference values only.
