# Microscopy image analysis in published practice: IF/high-content, brightfield IHC, 3-D z-stacks, calcium imaging

Notes for BenchAnalyst (open-source local-LLM wet-lab analysis agent). Compiled 2026-12-05.

Each citation has a DOI or URL. Most were opened or confirmed by search in this session. Citations marked **†** come from background knowledge. Their DOIs are believed correct but were not re-opened in this session, so check them before they go into a paper.

---

## 1. IF and high-content screening: the published workflow, its order, and the segmentation tools and benchmarks

### Takeaway
A published IF or HCS analysis runs in this order: illumination correction → segmentation (nuclei first, then cells) → per-cell features → cell-level QC → aggregation to the well, then normalisation against plate controls → statistics on wells or replicates, not cells. Deep-learning generalist segmenters (Cellpose family, StarDist) are now the norm. The 2018 Data Science Bowl showed that they beat an untuned classical CellProfiler pipeline. Performance still drops sharply on under-represented image types such as tissue and large nuclei.

### Cited Findings

**Workflow order (the canonical profiling and HCS pipeline)**
- Caicedo et al. 2017 set out the image-based profiling steps in order: illumination correction, segmentation, feature extraction, image- and cell-level quality control, preprocessing and normalisation of features, dimensionality reduction or feature selection, aggregation into per-well profiles, and similarity/hit measurement — [Caicedo et al. 2017, Nat Methods "Data-analysis strategies for image-based cell profiling" †](https://doi.org/10.1038/nmeth.4397)
- Retrospective (multi-image) illumination correction is a standard first step. CellProfiler builds an illumination function from all images of a plate and channel, and a dedicated pipeline paper covers it — [Singh et al. 2014, J Microsc †](https://doi.org/10.1111/jmi.12178); BaSiC is a widely used alternative for shading and background correction — [Peng et al. 2017, Nat Commun †](https://doi.org/10.1038/ncomms14836)
- CellProfiler (2006) introduced modular, reproducible pipelines (identify primary objects such as nuclei, then secondary objects such as cells, then measure). Its translocation example on BBBC013 reached Z′ of 0.91 (wortmannin), 0.86 (LY294002) and 0.84 combined — [BBBC013 page](https://bbbc.broadinstitute.org/BBBC013) citing [Carpenter et al. 2006, Genome Biol †](https://doi.org/10.1186/gb-2006-7-10-r100)
- Quantitative-microscopy guides for biologists cover sample preparation → acquisition (linear detector range, no saturation, fixed settings across conditions) → analysis → interpretation, with "key questions" at each stage — [Senft et al. 2023, PLoS Biol](https://doi.org/10.1371/journal.pbio.3002167); see also [Jost & Waters 2019, J Cell Biol "Designing a rigorous microscopy experiment: validating methods and avoiding bias" †](https://doi.org/10.1083/jcb.201812109) and [Waters 2009, J Cell Biol "Accuracy and precision in quantitative fluorescence microscopy" †](https://doi.org/10.1083/jcb.200903097)

**Segmentation tools**
- Cellpose (2021) is a generalist cell and nucleus segmenter that predicts flow fields. It was trained on a highly varied dataset (>70,000 segmented objects) — [Stringer et al. 2021, Nat Methods †](https://doi.org/10.1038/s41592-020-01018-x)
- Cellpose 2.0 (2022) added a human-in-the-loop fine-tuning workflow. Custom models trained on a few hundred to ~1,000 user-corrected ROIs approach models trained on full datasets — [Pachitariu & Stringer 2022, Nat Methods †](https://doi.org/10.1038/s41592-022-01663-4)
- Cellpose3 (2025) added "one-click" image restoration (denoise, deblur, upsample) trained to improve downstream segmentation — [Stringer & Pachitariu 2025, Nat Methods †](https://doi.org/10.1038/s41592-025-02595-5)
- Cellpose-SAM (2025 preprint; Pachitariu, Rariden, Stringer) puts the pretrained SAM transformer backbone inside the Cellpose framework. It claims to "substantially outperform inter-human agreement" and to approach the human-consensus bound on the Cellpose test set. It is diameter-invariant, and it adapts faster to new data, including 3-D. It was not peer reviewed at the time of the search. The Cellpose repository notes that its models are trained on CC-BY-NC data — [bioRxiv 10.1101/2025.04.28.651001](https://www.biorxiv.org/content/10.1101/2025.04.28.651001.full.pdf); [Janelia record](https://www.janelia.org/publication/cellpose-sam-superhuman-generalization-for-cellular-segmentation); [Cellpose GitHub](https://github.com/mouseland/cellpose)
- StarDist describes nuclei as star-convex polygons, which works well for crowded, round-ish nuclei — [Schmidt et al. 2018, MICCAI †](https://doi.org/10.1007/978-3-030-00934-2_30)

**The 2018 Data Science Bowl benchmark (Caicedo et al. 2019, Nat Methods)**
- 841 2-D images, 37,333 manually annotated nuclei, >30 experiments, 22 cell types, 15 resolutions, 5 visual image groups. 3,891 teams entered. In stage 2, competitors could not tune per image — [Caicedo et al. 2019, PMC6919559](https://pmc.ncbi.nlm.nih.gov/articles/PMC6919559); [DOI 10.1038/s41592-019-0612-7](https://doi.org/10.1038/s41592-019-0612-7)
- The competition score was TP/(TP+FP+FN) averaged over a range of IoU thresholds in steps of 0.05; F1 was also reported at IoU 0.5 and 0.7. The fetched PMC text gave the range as 0.10–0.95, while the Kaggle DSB metric is usually described as 0.50–0.95, so check the exact range in the paper. The top entry (an ensemble of 32 U-Net/FPN models) scored 0.6316 and recalled 77.6% at IoU 0.7 with 14.6% extra objects. An untuned CellProfiler reference scored 0.5281, recalled 59.4%, and produced 39.6% extra objects. At IoU 0.5 the F1 values were 0.889 vs 0.819 — [PMC6919559](https://pmc.ncbi.nlm.nih.gov/articles/PMC6919559)
- Weak spots: on grayscale tissue and large fluorescent nuclei, most submissions did worse than the classical reference because training examples were few. Per-group F1 at IoU 0.7 was about 0.90 for the largest image group and about 0.55 for the smallest. Brightfield (unstained), phase, DIC, EM and 3-D were excluded — [PMC6919559](https://pmc.ncbi.nlm.nih.gov/articles/PMC6919559)
- Annotation: one expert annotated each object and the others reviewed it. A second annotator showed real inter-observer variability, and the top model agreed with each annotator on boundaries more often than the annotators agreed with each other — [PMC6919559](https://pmc.ncbi.nlm.nih.gov/articles/PMC6919559)
- Segmentation metrics should be chosen to fit the problem (instance vs semantic, object size, boundary vs detection). The Metrics Reloaded consensus gives a decision framework — [Maier-Hein et al. 2024, Nat Methods †](https://doi.org/10.1038/s41592-023-02151-z)

**Standard step vs judgement call (IF/HCS)**
- Standard: retrospective illumination correction; nuclear segmentation as the primary object; per-cell intensity (mean or integrated) and morphology features; aggregation to well medians; normalisation to negative controls on each plate — [Caicedo et al. 2017 †](https://doi.org/10.1038/nmeth.4397)
- Judgement: which segmentation model and diameter to use; whether to fine-tune; how to define the cytoplasm (ring width vs whole-cell mask) for translocation; cell-level QC filters (size, intensity, out-of-focus, debris); positivity thresholds (Section 2); and the normalisation scheme (Section 3).

### Inferences
- An agent should treat segmentation choice as a validated step, not a default. That means a quick visual overlay check, object-count sanity checks against expected density, and, for an unfamiliar modality, a few human-corrected images used either to fine-tune (Cellpose 2.0 style) or at least to score F1 at IoU 0.5/0.7.
- DSB 2018 shows that untuned classical pipelines produce many extra objects (~40% at IoU 0.7). If BenchAnalyst uses a classical nuclei segmenter, it should report over- and under-segmentation rates and offer a DL generalist (Cellpose-SAM or StarDist) as the default for 2-D fluorescence nuclei.
- Cellpose-SAM's "superhuman" claim was a preprint at the time of the search. BenchAnalyst should keep a validation path rather than rely on that claim.

### Gaps
- No head-to-head peer-reviewed benchmark of Cellpose-SAM vs StarDist vs Cellpose3 on a common held-out IF set was found.
- Exact default ring widths and cytoplasm definitions used for nuclear/cytoplasmic translocation ratios vary by paper. No consensus standard was found.

---

## 2. IF: positivity thresholds and controls, and the pitfalls of colocalization analysis

### Takeaway
Marker positivity is usually set from negative-control populations: secondary-only, unstained/autofluorescence, untreated or knockdown cells, or negative-control wells. Single-label controls are the imaging analogue of flow FMO controls for bleed-through. No published universal percentile rule exists. Colocalization is one of the most error-prone analyses: PCC versus Manders answer different questions (correlation versus co-occurrence), thresholds and background choices dominate the result, and pixel-level significance tests are invalid without randomisation that preserves spatial autocorrelation.

### Cited Findings

**Controls and thresholds**
- Labelling-control conventions for high-content analysis: a secondary-only control detects non-specific secondary binding (often inadequate blocking), and an unlabelled control measures autofluorescence/background — [LabOnline "Keep your HCA under control" (trade article)](https://www.labonline.com.au/content/life-science-clinical-diagnostics-instruments/article/keep-your-hca-under-control-360741307)
- The Histochemical Society's standards of practice for IHC and immunocytochemistry assays call for positive and negative tissue controls and negative reagent controls (primary omitted, or isotype/non-immune serum) — [Hewitt et al. 2014, J Histochem Cytochem †](https://doi.org/10.1369/0022155414545224); antibody validation pillars (genetic knockout/knockdown, orthogonal methods, independent antibodies, tagged proteins) — [Uhlen et al. 2016, Nat Methods †](https://doi.org/10.1038/nmeth.3995)
- HCS assay guidance uses positive and negative control wells to quantify assay window (Z′-type statistics from control means and SDs). It warns that plate edge effects cause over- or under-estimation when normalising to control wells, and it recommends spatially alternating positive and negative controls — [Bray & Carpenter, NCBI Assay Guidance Manual "Advanced assay development guidelines for image-based HCS" (NBK126174)](https://ncbi.nlm.nih.gov/books/NBK126174/pdf/Bookshelf_NBK126174.pdf)
- Z′ factor definition: Z′ = 1 − 3(σp+σn)/|μp−μn|, with Z′ ≥ 0.5 conventionally an "excellent" assay — [Zhang, Chung & Oldenburg 1999, J Biomol Screen †](https://doi.org/10.1177/108705719900400206); SSMD as an alternative for RNAi screen QC and hit selection — [Zhang 2007, Genomics †](https://doi.org/10.1016/j.ygeno.2006.12.014)
- Bleed-through check: colocalization analysis assumes no bleed-through between channels, so verify it by imaging singly labelled samples with the same settings. Acquire in the detector's linear range (dim structures visible, bright ones unsaturated) — [Dunn, Kamocka & McDonald 2011, Am J Physiol Cell Physiol](https://pmc.ncbi.nlm.nih.gov/articles/PMC3074624) ([DOI](https://doi.org/10.1152/ajpcell.00462.2010))

**Colocalization pitfalls**
- Colocalization metrics fall into two families with different meanings: co-occurrence (Manders M1/M2: what fraction of A's signal overlaps B) and correlation (PCC/Spearman: do intensities co-vary). Which one fits depends on the biology. Pixel colocalization reaches its limits under super-resolution — [Aaron, Taylor & Chew 2018, J Cell Sci "Image co-localization – co-occurrence versus correlation"](https://doi.org/10.1242/jcs.211847); the same authors argue that PCC is not universally superior — [Janelia record](https://janelia.org/publication/the-pearsons-correlation-coefficient-is-not-a-universally-superior-colocalization-metric). This disputes [Adler & Parmryd 2010, Cytometry A †](https://doi.org/10.1002/cyto.a.20896), which argued that PCC is superior to the Manders overlap coefficient
- Dunn et al. 2011 practical guide:
  - Measure PCC per cell, because empty background or nuclei inflate it.
  - Inspect scatterplots, because PCC assumes a single linear relationship.
  - Manders coefficients are "very sensitive to the value chosen for the threshold", so apply thresholds consistently and "always check visually".
  - The Costes automatic threshold is robust and automatable but can set thresholds too low for dim images, which inflates overlap.
  - The Manders Overlap Coefficient is "a truly troubled metric" and is not recommended.
  - Pixel data give "enormous statistical power", so trivial correlations (for example from uneven illumination) reach significance. Spatial autocorrelation makes standard tests too liberal.
  - Randomisation must use blocks at least as large as the objects, or frame translation; pixel scrambling underestimates the null.
  - Show positive and negative controls (rotating one channel 90° is one negative control).
  - Light-microscopy colocalization does not show molecular interaction; use FRET or EM for that.
  - Source: [PMC3074624](https://pmc.ncbi.nlm.nih.gov/articles/PMC3074624)
- Earlier standard references: [Bolte & Cordelières 2006, J Microsc "A guided tour into subcellular colocalization analysis in light microscopy" (JACoP) †](https://doi.org/10.1111/j.1365-2818.2006.01706.x); the Costes randomisation test and automatic threshold — [Costes et al. 2004, Biophys J †](https://doi.org/10.1529/biophysj.103.038422); Manders coefficients — [Manders et al. 1993, J Microsc †](https://doi.org/10.1111/j.1365-2818.1993.tb03313.x)
- Chromatic aberration and channel misregistration are classic colocalization confounds. Standard practice is to image multicolour beads and register channels before analysis — [Bolte & Cordelières 2006 †](https://doi.org/10.1111/j.1365-2818.2006.01706.x)

### Inferences
- BenchAnalyst's current "Pearson/Manders with Costes" tool needs guardrails:
  1. compute per cell or per ROI, never per field including background;
  2. require a bleed-through check from single-label controls and a bead-registration offset;
  3. show the 2-D intensity scatterplot;
  4. use block-scrambled or translation-based Costes randomisation, with block size at least the object size;
  5. report M1 and M2 separately with the threshold value;
  6. compare conditions on per-cell coefficients aggregated to replicates (Section 3), not on pixel p-values;
  7. never report MOC as the primary metric.
- For marker calls, the agent should derive thresholds from an explicit negative-control population on the same plate and batch (for example the 95th/99th percentile of secondary-only or negative-control-well cells), state the percentile, and show how sensitive the % positive is to the threshold. Fitting a mixture model to a bimodal distribution is a reasonable alternative when no negative control exists, but it must be flagged as a judgement call.

### Gaps
- No authoritative source prescribing a specific percentile (95th vs 99th) of secondary-only or negative-control intensity for IF positivity was found. Practice is lab-specific.
- Object-based colocalization (centroid distance, overlap of segmented puncta) and its statistical treatment were not researched in depth here.

---

## 3. IF: pseudoreplication (cells versus wells or animals), plate and batch effects, and Cell Painting

### Takeaway
Treating thousands of cells as n inflates significance. The unit of inference is the independent replicate: a well/plate run for cultures, or an animal for tissue. SuperPlots and mixed-effects models are the accepted fixes. In screens, positional (edge/row/column) and batch effects are pervasive. Robust per-plate normalisation, scattered controls and spatial-trend correction are standard. For multi-site Cell Painting, scRNA-seq-style batch correction (Harmony performed well) has been benchmarked on JUMP.

### Cited Findings
- SuperPlots: when n is the number of cells, P values and error bars are misleadingly small. Plot all cells, colour-coded by biological replicate, overlay the replicate means, and compute P values from replicate means. Cell-level n is legitimate only for questions about cell-to-cell variability within a sample. Tutorials exist for Prism, R, Python and Excel — [Lord et al. 2020, J Cell Biol](https://doi.org/10.1083/jcb.202001064) ([PMC7265319](https://pmc.ncbi.nlm.nih.gov/articles/PMC7265319))
- Pseudoreplication is defined as treating non-independent observations as independent — [Lazic 2010, BMC Neurosci](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC2817684/) ([DOI](https://doi.org/10.1186/1471-2202-11-5)); mixed-effects models as the general fix — [Yu et al. 2022, Neuron](https://doi.org/10.1016/j.neuron.2021.10.030); multilevel analysis for nested data — [Aarts et al. 2014, Nat Neurosci †](https://doi.org/10.1038/nn.3648)
- Positional effects: the B-score (two-way median polish) is widely used but assumes a low hit rate and mis-normalises high-hit-rate plates. Robust z-scores (median/MAD) are preferred to mean/SD z-scores. A scattered control layout plus a polynomial or Loess fit reduces row, column and edge effects in high-hit-rate screens — [Mpindi et al. 2015, Bioinformatics](https://doi.org/10.1093/bioinformatics/btv455); B-score origin — [Brideau et al. 2003, J Biomol Screen †](https://doi.org/10.1177/1087057103258285); statistical practice in HTS — [Malo et al. 2006, Nat Biotechnol †](https://doi.org/10.1038/nbt1186); RNAi-screen statistics — [Birmingham et al. 2009, Nat Methods †](https://doi.org/10.1038/nmeth.1351)
- Edge effects come partly from evaporation and thermal gradients during plating and incubation. Pre-incubating plates at room temperature after seeding is a documented mitigation — [Lundholt et al. 2003, J Biomol Screen †](https://doi.org/10.1177/1087057103256465)
- Cell Painting: six dyes label eight cellular components imaged in five channels. Morphological profiles come from CellProfiler features — [Bray et al. 2016, Nat Protoc †](https://doi.org/10.1038/nprot.2016.105)
- Batch correction for image-based profiling: 10 scRNA-seq batch-correction methods were benchmarked on the multi-site JUMP Cell Painting data, mainly on well-level profiles, using a replicate-retrieval task across batches and labs. Batch effects "severely limit" cross-lab integration. In the preprint, Harmony consistently performed best — [Arevalo et al. 2024, Nat Commun](https://doi.org/10.1038/s41467-024-50613-5) ([PMC11297288](https://pmc.ncbi.nlm.nih.gov/articles/PMC11297288); [preprint](https://www.biorxiv.org/content/10.1101/2023.09.15.558001.full.pdf))
- JUMP Cell Painting dataset: ~136,000 chemical and genetic perturbations across 12 sites — [Chandrasekaran et al. 2023, bioRxiv †](https://doi.org/10.1101/2023.03.23.534023)

### Inferences
- BenchAnalyst's per-cell intensity and marker tools should by default output (a) per-cell tables, (b) per-well aggregates (median), and (c) per-replicate summaries. Statistical tests should run at the replicate level or in a mixed model (random intercept for well/plate/animal). A SuperPlot should be the default figure.
- Z′/SSMD are already present. The missing pieces are plate-map-aware normalisation (robust z per plate, Loess or median-polish spatial correction), edge-effect diagnostics (heatmap of control values by well position), and batch-effect checks (controls by plate/date).
- For Cell Painting-type profiling, the agent would need feature extraction at scale, per-plate robust normalisation, feature selection, and replicate-retrieval metrics (mAP), with Harmony as a validated correction option.

### Gaps
- No direct head-to-head benchmark of positional-correction methods on high-content imaging data (as opposed to HTS numeric data) was found.

---

## 4. Reporting standards for microscopy images and analyses (REMBI, QUAREP-LiMi, community checklists)

### Takeaway
Three complementary standards now exist. REMBI covers metadata for archiving and reuse. The QUAREP-LiMi checklists (Schmied et al., Nat Methods 2024) cover figure preparation and image-analysis reporting at three levels. Laine et al. 2021 covers deep-learning validation and reporting. For IHC biomarkers, domain guidelines (IKWG for Ki67, ASCO/CAP for ER/HER2) set scoring and reporting rules.

### Cited Findings
- REMBI (Recommended Metadata for Biological Images) is a set of draft metadata guidelines for light and electron microscopy, from a 2019 Hinxton workshop. It separates metadata requirements from data models and is meant to enable archiving and reuse (for example in BioImage Archive/IDR) — [Sarkans et al. 2021, Nat Methods](https://doi.org/10.1038/s41592-021-01166-8) ([PMC8606015](https://pmc.ncbi.nlm.nih.gov/articles/PMC8606015))
- QUAREP-LiMi Image Analysis and Visualization working group checklists. They cover image formatting and annotation, colour selection, data availability and image-analysis workflow reporting. There are three levels (minimal, recommended, "ideal"), and they follow FAIR. They explicitly exclude experimental design and image manipulation — [Schmied et al. 2024, Nat Methods 21:170–181](https://doi.org/10.1038/s41592-023-01987-9) ([PMC10922596](https://pmc.ncbi.nlm.nih.gov/articles/PMC10922596); [arXiv 2302.07005](https://arxiv.org/abs/2302.07005v2))
- Deep-learning bioimage analysis reporting and validation: an inadequate training set produces errors that are hard to spot without close inspection of the output. The authors list what should be reported (model, training data, validation, parameters) so that DL restoration and segmentation can be reproduced — [Laine et al. 2021, Nat Methods](https://doi.org/10.1038/s41592-021-01284-3) ([PMC7611896](https://pmc.ncbi.nlm.nih.gov/articles/PMC7611896))
- The IDR (Image Data Resource) publishes reference image datasets together with study-level and phenotype annotations — [Williams et al. 2017, Nat Methods †](https://doi.org/10.1038/nmeth.4326)

### Inferences
- BenchAnalyst can auto-generate a "methods + checklist" block for each analysis:
  - acquisition metadata read from the file (objective, NA, pixel and voxel size, exposure, bit depth, saturation fraction);
  - every processing step with parameters and software versions;
  - segmentation model name, version and weights, plus validation (F1 on N annotated images);
  - thresholds and how they were derived;
  - unit of replication and statistical test;
  - scale bars and colour-blind-safe LUTs in figures;
  - data and code availability.
- This maps directly onto the Schmied minimal and recommended items and the REMBI fields.

### Gaps
- The itemised contents of the Schmied checklist tables and the REMBI field list were not extracted in this session. Read the PMC full texts to map individual items.

---

## 5. Brightfield IHC: scoring systems, digital pathology tools, and agreement with pathologists

### Takeaway
Published IHC quantification reports % positive cells (Ki67, ER/PR), the H-score (0–300 = 1×%weak + 2×%moderate + 3×%strong), the Allred score (proportion 0–5 + intensity 0–3 = 0–8), or densities (cells/mm²). Digital image analysis platforms (QuPath, HALO, Visiopharm, QuantCenter) agree closely with each other and with reference counts when one operator protocol and scanner are used (ICC ~0.93–0.99). Agreement falls across scanners and sites (ICC ~0.83). For Ki67 the IKWG still calls automated scoring "investigational".

### Cited Findings

**Scoring systems**
- H-score = (1 × % weak) + (2 × % moderate) + (3 × % strong) within the target region, range 0–300. An IARC eSlides help page gives a nonstandard 2/3/4-weighted variant (0–400), which looks like an error or a local variant — [summary of sources in search, incl. PMC10396076](https://pmc.ncbi.nlm.nih.gov/articles/PMC10396076); [IARC eSlides page](https://eslides.iarc.who.int/Help/eSM/H-Score_Formula.htm)
- The Allred score has a limited dynamic range (0–8) because it sums a proportion score (0–5) and an intensity score (0–3). This comes from a search snippet; the source is one of [AJCP 138:796 PDF](https://academic.oup.com/ajcp/article-pdf/138/6/796/24993498/ajcpath138-0796.pdf) / [PMC10396076](https://pmc.ncbi.nlm.nih.gov/articles/PMC10396076), and the exact attribution was not confirmed
- ASCO/CAP ER/PgR guideline: ER ≥1% positive nuclei is positive, and 1–10% is reported as "ER Low Positive" — [Allison et al. 2020, J Clin Oncol †](https://doi.org/10.1200/JCO.19.02309)
- "Pixelwise H-score" is a DIA variant that bins pixel-level DAB OD into intensity categories. In QuPath and HALO it was comparable or superior to other DIA endpoints when checked against mRNA — [bioRxiv 2021.01.06.425539](https://www.biorxiv.org/content/10.1101/2021.01.06.425539.full.pdf)
- Deep-learning H-score models trained on mostly strongly stained tumours can ignore weakly stained cells and inflate the H-score, and the reverse — [Deep-learning H-score, PubMed 38043788](https://pubmed.ncbi.nlm.nih.gov/38043788/)

**Ki67 (IKWG; Nielsen et al. 2021 JNCI)**
- Recommended method: the standardised visual "global" method. Estimate the % area with negligible, low, medium or high Ki67, score 100 invasive tumour nuclei per field type with the IKWG app, and report the "weighted global score". Do not interpret intensity; any nuclear staining is positive. Complete online calibration before first use. Median ~9 minutes per case — [Nielsen et al. 2021, JNCI](https://doi.org/10.1093/jnci/djaa201) ([PMC8487652](https://pmc.ncbi.nlm.nih.gov/articles/PMC8487652))
- Reproducibility history:
  - Phase 1 (no standardised method): intra-observer ICC 0.94, inter-observer on centrally stained slides 0.71, inter-laboratory 0.59.
  - Phase 2 (standardised method on TMAs): ICC 0.92.
  - Phase 3 global method on core biopsies: ICC 0.87. Hot-spot method: 0.84 (core) and 0.83 (excision).
  - Kappa was ~0.6 in the clinically critical 10–20% range.
  - Source: [PMC8487652](https://pmc.ncbi.nlm.nih.gov/articles/PMC8487652)
- Automated scoring:
  - 10 platforms and 7 scanners gave ICC 0.83.
  - 8 sites on one scanner gave ICC 0.89, against 0.87 for optimised pathologists.
  - A QuPath 10-site pilot gave ICC ~0.95. In a 17-site follow-up only 6 sites finished without central help, and those reached ICC ~0.9.
  - "No inter-platform standardization exists yet." Automated scoring is "still investigational".
  - Source: [PMC8487652](https://pmc.ncbi.nlm.nih.gov/articles/PMC8487652)
- Pre-analytics and analytics:
  - Fixation: 6–72 h in neutral buffered formalin. Ki67 falls with ≥16 h cold ischaemia, with very short or very long fixation, and with non-NBF fixatives. Ethanol-fixed or decalcified tissue should not be used.
  - Antibody: MIB1 is the most validated clone.
  - All negative nuclei must be counterstained, or the index is falsely high.
  - Run IHC within 5 years of embedding.
  - Use on-slide and batch controls.
  - Cutpoints: ≤5% or ≥30% is usable for prognosis only in T1–2, N0–1, ER+/HER2− disease. The 5–30% range should not drive treatment decisions.
  - Source: [PMC8487652](https://pmc.ncbi.nlm.nih.gov/articles/PMC8487652)
- Earlier IKWG recommendations — [Dowsett et al. 2011, JNCI †](https://doi.org/10.1093/jnci/djr393); international reproducibility study — [Polley et al. 2013, JNCI †](https://doi.org/10.1093/jnci/djt306); multicenter automated-scoring study — [Rimm et al. 2019, Mod Pathol †](https://doi.org/10.1038/s41379-018-0109-4)

**Digital pathology tool agreement**
- Acs et al. 2019 compared HALO, QuantCenter and QuPath with supervised classifiers on the same Ki67 slides:
  - between platforms, ICC 0.933 (0.879–0.966);
  - each platform against the Spectrum Webscope reference, excellent agreement (QuPath ICC 0.970);
  - within platform, QuPath 0.992;
  - between operators, ICC 0.962–0.995;
  - prognostic value essentially interchangeable.
  - Visiopharm was not tested.
  - Source: [Acs et al. 2019, Lab Invest](https://www.nature.com/articles/s41374-018-0123-7)
- Visiopharm vs HALO: inter-platform Spearman 0.96 for Ki67 on whole sections with virtual dual staining — [PMC5882622](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC5882622/)
- QuPath (open-source whole-slide analysis: tissue detection, cell detection, cell classification, positive-cell detection, TMA dearraying, scripting) — [Bankhead et al. 2017, Sci Rep †](https://doi.org/10.1038/s41598-017-17204-5)
- QuPath scores were concordant with a pathologist's manual scores (κ ~0.6 overall, κ 0.86 for ER, PR and HER2) in one study. In a three-software comparison, QuPath had the highest correlation with manual scores. This comes from a search snippet; the attribution among [PMC11141889](https://pmc.ncbi.nlm.nih.gov/articles/PMC11141889), [PMC9577037](https://pmc.ncbi.nlm.nih.gov/articles/PMC9577037) and [PMC9930147](https://pmc.ncbi.nlm.nih.gov/articles/PMC9930147) was not confirmed

### Inferences
- BenchAnalyst's IHC tools (H-DAB deconvolution, nuclei, positive cells, stained area, densities) lack several things practice relies on:
  - tumour vs stroma vs other cell classification, so that % positive uses invasive tumour cells only;
  - tissue and artifact masks (folds, necrosis, edges, pen marks);
  - three DAB intensity bins with documented OD thresholds (for H-score and Allred);
  - the IKWG global weighted Ki67 procedure;
  - explicit reporting of the region scored (whole slide vs hot spot vs fields).
- Because DIA agreement depends on the scanner, platform and operator, every output should carry its stain vectors, thresholds, scanner and objective, and region definitions. A pathologist-review step (overlay of positive/negative calls) is expected in published work.

### Gaps
- The original H-score reference (McCarty et al. 1985/1986) and the original Allred paper (Allred et al. 1998, Mod Pathol) were not opened this session.
- No 2024–2026 Visiopharm vs QuPath ICC values were retrieved. A 2024 Breast Cancer Res Treat study exists ([link](https://link.springer.com/10.1007/s10549-024-07352-4)) but was not read.

---

## 6. IHC: colour-deconvolution limits, stain normalisation, region-selection bias, inter-observer variability, and stereology versus 2-D counts

### Takeaway
DAB quantification via colour deconvolution is an approximation. DAB scatters rather than absorbs, its spectrum changes with density, RGB cameras are polychromatic, and antigen–antibody staining is not stoichiometric. Stain vectors must be estimated per batch, and intensity results should be framed as semi-quantitative. Stain normalisation (Macenko, Vahadane, Reinhard) was developed for H&E and is not validated for DAB IHC. Region selection (hot spot vs global) and 2-D profile counting are major sources of bias. Design-based stereology (optical fractionator) is the standard for total cell number in tissue, although it too can be biased in practice.

### Cited Findings

**Colour deconvolution and DAB**
- Colour deconvolution (Ruifrok & Johnston) separates H and DAB via optical-density stain vectors under Beer–Lambert assumptions — [Ruifrok & Johnston 2001, Anal Quant Cytol Histol (PMID 11531144) †](https://pubmed.ncbi.nlm.nih.gov/11531144/)
- A model-based survey found linear deconvolution consistent with Beer–Lambert only under monochromatic light. Polychromatic illumination produced about 10× the deconvolution error of sequential monochromatic LED illumination — [Haub & Meckel 2015, Sci Rep](https://doi.org/10.1038/srep12096) ([PMC4519787](https://pmc.ncbi.nlm.nih.gov/articles/PMC4519787))
- "The brown DAB reaction product is not a true absorber of light, but a scatterer of light, and has a very broad, featureless spectrum… DAB does not follow the Beer–Lambert law." This is widely quoted from van der Loos 2008 (J Histochem Cytochem) and appears in a computational pathology review — [Fuchs & Buhmann review, arXiv 1601.00027](https://arxiv.org/pdf/1601.00027). Darkly and lightly stained DAB have different spectral shapes, so one stain vector does not fit all densities — [Nottingham DAB thesis](https://nottingham-repository.worktribe.com/OutputFile/799639)
- With more than three chromogens, RGB unmixing is underdetermined — [search summary of multiplex IHC sources; see PMC4519787](https://pmc.ncbi.nlm.nih.gov/articles/PMC4519787)

**Stain normalisation**
- Macenko (OD-space SVD of stain vectors) — [Macenko et al. 2009, ISBI †](https://doi.org/10.1109/ISBI.2009.5193250); Reinhard (lαβ colour transfer); Vahadane (sparse NMF, structure-preserving) — [Vahadane et al. 2016, IEEE TMI †](https://doi.org/10.1109/TMI.2016.2529665)
- In H&E classification comparisons, gains from normalisation were small (for example 93.1% Macenko vs 92.9% Reinhard vs 91.9% unnormalised accuracy in one study). A 2025 multicenter benchmark compared eight methods. No DAB- or IHC-specific evaluation was found — [PMC8052174 table](https://pmc.ncbi.nlm.nih.gov/articles/PMC8052174/table/tab5); [arXiv 2506.19106](https://arxiv.org/abs/2506.19106v1)

**Region selection and inter-observer variability**
- Ki67 global vs hot-spot scoring: global ICC 0.87 vs hot-spot 0.83–0.84. The IKWG recommends global scoring. Inter-laboratory ICC without standardisation was 0.59 — [Nielsen et al. 2021, PMC8487652](https://pmc.ncbi.nlm.nih.gov/articles/PMC8487652)
- DIA scores differ across scanners and platforms (10 platforms × 7 scanners, ICC 0.83) — [PMC8487652](https://pmc.ncbi.nlm.nih.gov/articles/PMC8487652)

**Stereology vs 2-D counts**
- The optical fractionator combines the optical disector with systematic uniform random sampling of a known fraction of the region, giving total number without assumptions about shape, size or orientation — [West, Slomianka & Gundersen 1991, Anat Rec †](https://doi.org/10.1002/ar.1092310411)
- Profile (2-D) counts are not accurate estimates of cell number, because converting profiles to cells needs assumptions about particle shape, size and orientation. Density estimates are sensitive to tissue shrinkage, while the fractionator is largely insensitive to it — [Brown 2017, J Toxicol Pathol "Bias in image analysis and its solution: unbiased stereology"](https://pmc.ncbi.nlm.nih.gov/articles/PMC5545670)
- Caveat: even an optical disector used "correctly" can have substantial systematic bias (z-axis shrinkage, lost caps), and major discrepancies between optical-disector studies have been reported — [PMC3729402](https://pmc.ncbi.nlm.nih.gov/articles/PMC3729402); the isotropic fractionator is a non-stereological alternative — [Herculano-Houzel et al. 2015, PMC4380666](https://pmc.ncbi.nlm.nih.gov/articles/PMC4380666)

### Inferences
- BenchAnalyst should:
  1. estimate H and DAB stain vectors per slide or batch from representative regions (QuPath-style) and report them;
  2. call DAB OD values "semi-quantitative", with positivity bins calibrated on control tissue;
  3. flag darkly stained regions where DAB/hematoxylin separation breaks down;
  4. not apply H&E normalisers to DAB without validation.
- For densities, the agent should state that 2-D profile densities (cells/mm² of section) are not cell numbers per volume. Where a paper's claim is about total neuron number, the agent should note that stereology (optical fractionator) is the accepted method and that 2-D counts can be biased by shape, size and shrinkage.
- A hot-spot finder must have a documented rule (field size, number of fields, how the hot spot was chosen) or it is a bias source.

### Gaps
- The often-quoted "2-D profile counting overestimated substantia nigra neuron number by ~30–40%" appeared in search snippets, but the primary paper was not identified, so it is not used here.
- A search snippet said a mouse spiral-ganglion study found the Abercrombie correction "notably underestimates" cell populations compared with design-based estimates. The source paper was not pinned down. A candidate is [Frontiers in Aging Neuroscience 2015](https://www.frontiersin.org/journals/aging-neuroscience/articles/10.3389/fnagi.2015.00196/pdf), unverified.
- No validation study of Macenko or Vahadane normalisation for DAB-based quantitative scoring was found.

---

## 7. 3-D z-stacks: segmentation tools, anisotropy, split/merge errors, benchmarks, edge effects and reporting

### Takeaway
Real 3-D practice begins at acquisition: Nyquist z-sampling and refractive-index matching. RI mismatch elongates or compresses z and biases volumes, and the lost information cannot be recovered afterwards. Analysis then handles anisotropy explicitly: rescale z, or use anisotropy-aware models (StarDist-3D, Cellpose 3D with the `anisotropy` setting, PlantSeg for membrane-stained tissue). Slice-wise 2-D-then-stitch approaches create split and merge errors along z. Validation should include orthogonal-view inspection and depth-dependent accuracy. Benchmarks include the Cell Tracking Challenge (segmentation-only benchmark since 2023), BBBC024/027/046/050, and the Kar et al. 2022 confocal benchmark.

### Cited Findings

**Acquisition and anisotropy**
- Sample-induced spherical aberration from RI mismatch makes images axially elongated (immersion RI higher than sample) or compressed (immersion RI lower). This distorts quantitative 3-D measurements and changes the optimal z-sampling. Lost axial information cannot be recovered after acquisition. A Fiji tool corrects the axial scaling — [Diel, Lichtman & Richardson 2020, Nat Protoc](https://www.nature.com/articles/s41596-020-0360-2.pdf) ([DOI 10.1038/s41596-020-0360-2](https://doi.org/10.1038/s41596-020-0360-2))
- StarDist-3D (star-convex polyhedra): anisotropic voxels "squeeze nuclei along the axial direction", and adapting the representation to the anisotropy "was critical". It beat watershed and U-Net baselines on two datasets — [Weigert et al. 2020, WACV / arXiv 1908.03636](https://arxiv.org/abs/1908.03636) ([DOI †](https://doi.org/10.1109/WACV45572.2020.9093435))
- Cellpose 3-D handling, from the docs:
  - Default 2.5-D mode computes flows on YX, ZY and ZX slices, averages them, then runs 3-D dynamics.
  - `anisotropy` (for example 2.0 when z is sampled half as densely) upsamples z.
  - `stitch_threshold` links per-slice 2-D masks by IoU when 3-D fails, but `min_size` then applies per slice.
  - 3-D ignores `flow_threshold`.
  - `flow3D_smooth` helps with fragmented or ring artifacts.
  - The docs warn that YZ/XZ slices may differ enough to break 3-D segmentation, and advise checking orthoviews.
  - Source: [Cellpose docs, 3D segmentation](https://cellpose.readthedocs.io/en/latest/do3d.html)
- Stitching 2-D masks layer by layer can mis-segment along the non-stitching dimension, and projection-based reconstruction suffers under anisotropy. An optimal-transport stitching method (CellStitch) improved results on anisotropic data — [CellStitch, BMC Bioinformatics 2023](https://bmcbioinformatics.biomedcentral.com/counter/pdf/10.1186/s12859-023-05608-2%20.pdf)
- PlantSeg (boundary prediction by 3-D U-Net + graph partitioning) for cells with membrane stain in dense tissue — [Wolny et al. 2020, eLife †](https://doi.org/10.7554/eLife.57613); ilastik (interactive random-forest pixel classification plus object classification, carving and tracking) — [Berg et al. 2019, Nat Methods †](https://doi.org/10.1038/s41592-019-0582-9)

**Benchmarks and error types**
- Kar et al. 2022 benchmarked 4 DL pipelines and the non-DL MARS on 3-D confocal plant tissue with a common protocol. Performance differed by architecture and pipeline components. End-to-end 3-D pipelines designed for boundary detection performed best and adapted well to unseen data — [Kar et al. 2022, PLoS Comput Biol](https://doi.org/10.1371/journal.pcbi.1009879) ([PMC9009699](https://pmc.ncbi.nlm.nih.gov/articles/PMC9009699))
- Cell Tracking Challenge, 10-year update: a new segmentation-only benchmark (CSB) beside the tracking benchmark (CTB). U-Net variants were among the best, but optimal solutions remain dataset-specific. Methods struggle with low-SNR data and complex shapes — [Maška et al. 2023, Nat Methods](https://doi.org/10.1038/s41592-023-01879-y) ([PMC10333123](https://pmc.ncbi.nlm.nih.gov/articles/PMC10333123)); original CTC — [Ulman et al. 2017, Nat Methods †](https://doi.org/10.1038/nmeth.4473)
- 3-D BBBC sets with ground truth: BBBC024 (synthetic 3-D HL60 nuclei; foreground + counts), BBBC027 (synthetic 3-D colon tissue), BBBC046 (FiloData3D synthetic filopodia), BBBC050 (mouse embryo nuclei; counts + foreground), BBBC032 (blastocyst) — [BBBC image sets](https://bbbc.broadinstitute.org/image_sets). BBBC024 phantoms come from the CytoPacq simulator — [Svoboda, Kozubek & Stejskal 2009, Cytometry A †](https://doi.org/10.1002/cyto.a.20714)
- Systematic errors from axial anisotropy and depth-dependent signal loss propagate into downstream quantification, whereas random locally cancelling errors are tolerated. Good practice is to report F1 as a function of depth and to compare against 2-D annotations in XZ/YZ to detect anisotropy bias — [Tapenade organoid pipeline, eLife 2025 reviewed preprint](https://elifesciences.org/articles/107154); [Bio-protocol e5823](https://bio-protocol.org/e5823)
- Slice-by-slice fusion ignores 3-D anisotropy. 3-D U-Net + watershed (NISNet3D) separates touching nuclei better — [PMC10261124](https://pmc.ncbi.nlm.nih.gov/articles/PMC10261124)
- Self-supervised 3-D segmentation (CellSeg3D/WNet3D) was benchmarked against Cellpose and StarDist. Reviewers disputed the baseline numbers, noting that good Cellpose and StarDist models could be trained — [CellSeg3D, eLife](https://elifesciences.org/articles/99848/peer-reviews)

**3-D spot counting**
- RS-FISH: 3-D radial-symmetry spot detection adapted to axis-aligned ellipsoids (anisotropic PSF) without rescaling. Its detection is on par with the best of FISH-quant, Big-FISH, AIRLOCALIZE, Starfish and deepBlink, and it runs 3.8–7.1× faster. It scales to light-sheet, cleared and expanded volumes — [Bahry et al. 2022, Nat Methods](https://doi.org/10.1038/s41592-022-01669-y) ([PMC9718671](https://pmc.ncbi.nlm.nih.gov/articles/PMC9718671)); Big-FISH — [Imbert et al. 2022, RNA †](https://doi.org/10.1261/rna.079073.121); FISH-quant — [Mueller et al. 2013, Nat Methods †](https://doi.org/10.1038/nmeth.2406); smFISH method — [Raj et al. 2008, Nat Methods †](https://doi.org/10.1038/nmeth.1253)

### Inferences
- Steps BenchAnalyst's 3-D toolset (per-plane QC, projections, 3-D nuclei, volumes, 3-D spots, RF pixel classifier) should add:
  1. read and use calibrated voxel sizes, and warn when z-step exceeds Nyquist for the objective;
  2. an RI-mismatch axial scaling correction (or at least a warning) before reporting volumes;
  3. depth-dependent intensity attenuation correction, with QC plots of intensity and object count by z;
  4. anisotropy-aware segmentation (StarDist-3D or Cellpose with `anisotropy`), with orthoview overlays for QC;
  5. split/merge diagnostics (volume distribution outliers, objects spanning one or two planes);
  6. edge handling: exclude or flag objects touching the XY border or the first and last planes, which give truncated volumes, or use guard zones and counting frames for counts;
  7. spot detection with an anisotropic PSF model and assignment of spots to 3-D nuclei or cells;
  8. report F1 by depth when ground truth exists.
- Maximum-intensity projections distort counts and colocalization (objects overlap in z). The agent should warn when a 3-D question is answered from a projection.

### Gaps
- No peer-reviewed quantitative study of volume and count bias from objects truncated at stack edges was found in this session. The rationale for edge exclusion comes from stereology (unbiased counting frames, guard zones) rather than a 3-D microscopy-specific benchmark.
- No direct Cellpose-3D vs StarDist-3D head-to-head on the same nuclei data was found.

---

## 8. Calcium imaging: pipelines (Suite2p, CaImAn, EXTRACT) and their benchmarks

### Takeaway
Standard order: motion correction (rigid, then piecewise non-rigid) → ROI/cell detection (Suite2p, CNMF/CaImAn, EXTRACT; CNMF-E for one-photon) → curation or classification of ROIs → neuropil correction/demixing → ΔF/F → deconvolution or event detection → trial-wise responsiveness and tuning → statistics. Benchmarks rest on human annotations (CaImAn consensus labels, Neurofinder), which are subjective and incomplete. Annotators disagree substantially.

### Cited Findings
- Suite2p: a fast pipeline with registration, cell detection, neuropil subtraction and deconvolution — [Pachitariu et al. 2017, bioRxiv †](https://doi.org/10.1101/061507). Defaults include `neucoeff = 0.7`, `inner_neuropil_radius = 2`, `min_neuropil_pixels = 350`, `allow_overlap = False` (overlapping pixels discarded), `baseline = "maximin"` with `win_baseline = 60` s and `sig_baseline = 10`, optional `prctile_baseline = 8`, non-rigid `block_size = [128,128]`, `tau = 1.0` — [Suite2p default_ops.py](https://raw.githubusercontent.com/MouseLand/suite2p/main/suite2p/default_ops.py)
- CaImAn: manual annotations from 3–4 labelers per dataset on 9 mouse 2-photon datasets, merged into consensus labels. Individual labelers showed "unexpected" variability in precision, recall and F1. CaImAn batch and online reached near-human accuracy. CaImAn batch beat Suite2p (with or without its classifier) on all test datasets against consensus. Reviewers questioned whether split cells inflated metrics and why precision far exceeded recall — [Giovannucci et al. 2019, eLife](https://elifesciences.org/articles/38173) ([PMC6342523](https://pmc.ncbi.nlm.nih.gov/articles/PMC6342523); [peer reviews](https://elifesciences.org/articles/38173/peer-reviews))
- CNMF (constrained NMF) for simultaneous denoising, deconvolution and demixing — [Pnevmatikakis et al. 2016, Neuron †](https://doi.org/10.1016/j.neuron.2015.11.037); CNMF-E for one-photon microendoscopy — [Zhou et al. 2018, eLife †](https://doi.org/10.7554/eLife.28728); NoRMCorre piecewise-rigid motion correction — [Pnevmatikakis & Giovannucci 2017, J Neurosci Methods †](https://doi.org/10.1016/j.jneumeth.2017.07.031)
- EXTRACT: robust-statistics cell extraction on GPUs, up to 10× faster than imaging duration, for 1-photon and 2-photon. A later version reports processing 199 Allen datasets (~12 TB) in a day. It was found as a bioRxiv preprint plus a 2024 technical report, and no Nature Methods version was confirmed — [Inan et al. bioRxiv 10.1101/2021.03.24.436279](https://www.biorxiv.org/content/10.1101/2021.03.24.436279v2.full-text); [Dinç et al. 2024 report](https://web.stanford.edu/group/schnitzerlab/publications/Dinc%20bioRxiv%20preprint%202024.pdf); [GitHub](https://github.com/schnitzer-lab/EXTRACT-public)
- The Allen Brain Observatory pipeline is a fully documented industrial example:
  - rigid phase-correlation motion correction in 400-frame blocks;
  - adaptive-threshold segmentation with morphology and a classifier for ROI filtering;
  - duplicates (>70% overlap) and unions removed;
  - neuropil model F_M = F_C + r·F_N, with r chosen per cell by 4-fold cross-validation;
  - least-squares demixing of overlapping ROIs, removing ~1% with zero or negative traces;
  - ΔF/F baseline from a 180 s (5,401-sample) median filter, floored at the noise SD;
  - L0-regularised event detection with γ from joint ephys/imaging and a noise SD of 1.4826×MAD;
  - a responsive cell is one where ≥25% of preferred-condition trials differ significantly from spontaneous activity (p<0.05);
  - QC exclusion of sessions with z-drift >10 µm, >1000 saturated pixels, or >20% baseline loss, and of mice with interictal-like events.
  - Source: [de Vries et al. 2020, Nat Neurosci](https://doi.org/10.1038/s41593-019-0550-9) ([PMC6948932](https://pmc.ncbi.nlm.nih.gov/articles/PMC6948932))
- Neurofinder: 19 training and 9 test datasets from 4 labs, with test labels hidden. Ground truth is subjective and probably incomplete (not all neurons labelled), and the datasets are heterogeneous — [Spectral Embedding Norm paper, arXiv 1810.10695](https://arxiv.org/pdf/1810.10695); [HNCcorr, PMC6498417](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC6498417/); [Berens et al. 2018](https://pmc.ncbi.nlm.nih.gov/articles/PMC5997358)

### Inferences
- BenchAnalyst's calcium tools cover the core pipeline. To match published practice they need:
  - non-rigid motion correction with a quality metric (frame-to-reference correlation, z-drift estimate);
  - ROI curation (a classifier, or user review of borderline ROIs);
  - overlap and demixing handling;
  - cross-session ROI matching;
  - documented QC exclusion rules (saturation, baseline loss, z-drift, epileptiform events).
- Treat ROI detection F1 against human labels as noisy. When validating, compare against consensus or multiple annotators, not a single annotator.

### Gaps
- Exact per-dataset F1 numbers from CaImAn Table 1 were not extracted.
- No independent (non-developer) 2023–2026 benchmark comparing Suite2p, CaImAn and EXTRACT head-to-head was found in this session.

---

## 9. Calcium imaging: neuropil coefficients, ΔF/F baselines, spike inference, choices that change conclusions, and statistics across cells versus animals

### Takeaway
A fixed neuropil coefficient (r = 0.7, from Chen et al. 2013, the Suite2p default) is common but contested. Per-cell estimation (Allen) or model-based demixing (FISSA, CNMF) are the alternatives, and contamination-driven false transients affect 10–20% of transients. The ΔF/F baseline and event-threshold choices can change event frequency up to 50-fold and can flip the sign of experimental effects. Spike inference is best benchmarked on simultaneous ephys and imaging ground truth (spikefinder; the CASCADE database). Comparisons with electrophysiology show that imaging reports fewer responsive and more selective neurons. Pooling neurons across animals inflates false positives (>45% in simulation). Hierarchical models or bootstrap are required.

### Cited Findings

**Neuropil**
- The GCaMP6 paper subtracted neuropil as F_true = F_measured − r·F_neuropil with r = 0.7 — [Chen et al. 2013, Nature †](https://doi.org/10.1038/nature12354). Suite2p's default `neucoeff = 0.7` follows that convention — [Suite2p default_ops.py](https://raw.githubusercontent.com/MouseLand/suite2p/main/suite2p/default_ops.py)
- The Allen pipeline instead estimates r per ROI by cross-validated fitting of F_M = F_C + r·F_N with a smoothness penalty — [de Vries et al. 2020, PMC6948932](https://pmc.ncbi.nlm.nih.gov/articles/PMC6948932)
- Subtraction can yield negative signals when neuropil is larger than somatic signal, or under-correct in other cases. FISSA (ICA-based separation) performed similarly to subtraction and CNMF on simulated data (0.984 vs 0.977 vs 0.981) — [Keemink et al. 2018, Sci Rep](https://doi.org/10.1038/s41598-018-21640-2). Contamination depends on objective NA, so no single coefficient holds across setups — [search summary citing review](https://arxiv.org/pdf/1102.5528)
- False transients: popular trace-estimation algorithms misattribute about 10–20% of transients because overlapping cells and processes are poorly defined. In a hippocampal dataset, correcting this cut place cells by 15% and shifted 19% of place fields by >10 cm. The preprint's expert review found 13% of 33,090 transients false and 66% of sources with at least one false transient — [Gauthier et al. 2022, Nat Methods](https://doi.org/10.1038/s41592-022-01422-5) ([Princeton record](https://collaborate.princeton.edu/en/publications/detecting-and-correcting-false-transients-in-calcium-imaging/); [preprint](https://www.biorxiv.org/content/10.1101/473470.full.pdf))

**ΔF/F baseline and event detection**
- Neugornet et al. 2021 compared three F0 definitions (initial window mean, minimal-variance sliding window, smoothed 8th-percentile sliding window) × four thresholds (2.5 SD of baseline or of the whole trace; z-test on baseline or trace), 12 ΔF/F methods in all, against wavelet ridge-walking:
  - event frequency differed by up to 50-fold across methods, and by up to 15-fold between thresholds with the same F0;
  - methods disagreed on whether cocaine raised or lowered neuronal transient amplitude;
  - network modularity moved in opposite directions depending on F0;
  - "Both quantification and interpretation of the effects of experimental manipulations are strongly sensitive to such decisions."
  - Source: [Neugornet, O'Donovan & Ortinski 2021, Front Neurosci](https://doi.org/10.3389/fnins.2021.620869)
- Tool defaults differ: CaImAn uses an 8th-percentile baseline over a 500-frame window, Suite2p uses maximin (60 s window), and Allen uses a 180 s median filter. ΔF/F traces from different tools are therefore not directly comparable — [MBO utilities docs](https://millerbrainobservatory.github.io/mbo_utilities/dff.html); [Suite2p default_ops.py](https://raw.githubusercontent.com/MouseLand/suite2p/main/suite2p/default_ops.py); [PMC6948932](https://pmc.ncbi.nlm.nih.gov/articles/PMC6948932)
- Running-percentile baseline for ΔF/F in in vivo two-photon protocols — [Jia et al. 2011, Nat Protoc †](https://doi.org/10.1038/nprot.2010.169)

**Spike inference**
- Spikefinder: 37 submissions on 5 datasets (92 recordings, 73 neurons, mouse V1 and retina) with simultaneous ephys. Scored by Pearson correlation at 25 Hz (40 ms bins). Ten algorithms beat earlier methods, and the top methods (deep networks and generative models) were highly correlated with each other — [Berens et al. 2018, PLoS Comput Biol](https://doi.org/10.1371/journal.pcbi.1006157) ([PMC5997358](https://pmc.ncbi.nlm.nih.gov/articles/PMC5997358))
- CASCADE: a ground-truth database (>35 h, 298 neurons) and supervised deep networks that infer absolute spike rates. Models are retrained on ground truth resampled to the target dataset's frame rate and noise level, and the paper defines a standardised noise metric (%·Hz^-1/2) — [Rupprecht et al. 2021, Nat Neurosci](https://doi.org/10.1038/s41593-021-00895-5) ([PMC7611618](https://pmc.ncbi.nlm.nih.gov/articles/PMC7611618))
- OASIS fast non-negative deconvolution (AR models) — [Friedrich, Zhou & Paninski 2017, PLoS Comput Biol †](https://doi.org/10.1371/journal.pcbi.1005423); MLspike — [Deneux et al. 2016, Nat Commun †](https://doi.org/10.1038/ncomms12190); simple non-negative deconvolution was reported to be as good as or better than more complex methods on ground truth — [Pachitariu, Stringer & Harris 2018, J Neurosci †](https://doi.org/10.1523/JNEUROSCI.3339-17.2018)

**Choices that change conclusions; imaging vs ephys**
- Allen two-photon vs Neuropixels under matched stimuli: ephys showed a larger fraction of responsive neurons and imaging showed higher selectivity. A spikes-to-calcium forward model applied to ephys partly reconciled selectivity, but responsiveness only after restricting to low-contamination units above a minimum event rate. The authors favour ephys sampling bias and spike-sorting merges over event-detection flaws. A reviewer noted that GCaMP6f misses single spikes, so results may differ with GCaMP6s — [Siegle et al. 2021, eLife](https://doi.org/10.7554/eLife.69068) ([PMC8285106](https://pmc.ncbi.nlm.nih.gov/articles/PMC8285106); [peer reviews](https://elifesciences.org/articles/69068/peer-reviews))
- Population-dynamics conclusions differ between calcium imaging and ephys, and depend on the deconvolution and processing steps used — [Wei et al. 2020, PLoS Comput Biol †](https://doi.org/10.1371/journal.pcbi.1008198)
- Contamination correction changed place-cell counts by 15% (see Gauthier above) — [Gauthier et al. 2022](https://doi.org/10.1038/s41592-022-01422-5)

**Statistics across cells vs animals**
- Neurons pooled across animals as independent (example cited: "paired t-test, n=1597 neurons from 11 animals, d.f.=1596") give very high type I error. Linear and generalised mixed-effects models handle the dependence — [Yu et al. 2022, Neuron](https://doi.org/10.1016/j.neuron.2021.10.030) ([PMC8763600](https://pmc.ncbi.nlm.nih.gov/articles/PMC8763600))
- In simulation, conventional tests on nested data gave false-positive rates >45% at α = 0.05. Averaging to independent units fixes the error rate but costs power. A hierarchical bootstrap keeps type I error nominal with more power. About 53% of 314 surveyed neuroscience papers (2013–14) had nested data — [Saravanan, Berman & Sober 2020, NBDT](https://pmc.ncbi.nlm.nih.gov/articles/PMC7906290)
- Even the Allen survey ran most tuning tests per neuron (59,610 neurons, 432 experiments, 243 mice), with no explicit account of mouse-level dependence in the visible text — [PMC6948932](https://pmc.ncbi.nlm.nih.gov/articles/PMC6948932)

### Inferences
- BenchAnalyst's neuropil and ΔF/F tools should:
  1. offer per-ROI r estimation (Allen-style cross-validation) beside fixed 0.7, and report the r distribution;
  2. flag ROIs whose corrected trace goes strongly negative;
  3. run a sensitivity analysis that repeats the key result under two or three baseline definitions (sliding percentile, maximin, median filter) and two thresholds, reporting whether the conclusion holds;
  4. report the noise level (CASCADE metric) and frame rate with any spike inference;
  5. offer a false-transient check (overlap or neighbour-correlation diagnostics);
  6. by default, run statistics at the animal level, with mixed models or hierarchical bootstrap and "n neurons / n FOVs / n animals" always reported.

### Gaps
- Kerlin et al. 2010 and other early neuropil-coefficient choices were not verified this session. The range of values used in the literature (about 0.5–0.9) appeared only in a non-peer-reviewed guide.
- No systematic meta-analysis was found of how often published calcium-imaging papers use animal-level vs cell-level statistics.

---

## 10. Public datasets for "reproduce the paper's key result" benchmark tasks

### Takeaway
Each imaging type has public raw data with published results or ground truth suited to agent benchmark tasks:
- IF/HCS: BBBC013/014 translocation (Z′ values published), BBBC021 MoA, BBBC038/039 nuclei, JUMP and IDR Cell Painting.
- IHC: ACROBAT, IHC4BC, HER2 challenge, Human Protein Atlas.
- 3-D: BBBC024/050, the Cell Tracking Challenge, PlantSeg data, Allen Cell hiPSC.
- Calcium: the Allen Brain Observatory (77% responsive), spikefinder and CASCADE ground truth, Neurofinder.

### Cited Findings

**IF / high-content**
- BBBC013 (U2OS FKHR-EGFP cytoplasm→nucleus translocation; wortmannin and LY294002, nine 2-fold dilutions, 96-well, plate map as ground truth). The published Z′ values are reproducible: 0.91/0.86/0.84 (Carpenter 2006) and 0.94/0.90 (Logan & Carpenter 2010), and CellProfiler pipelines are provided — [BBBC013](https://bbbc.broadinstitute.org/BBBC013)
- BBBC014 (MCF7/A549 NF-κB translocation), BBBC015/016 (transfluor), BBBC021 (MCF7 compound MoA), BBBC022/036/047 (Cell Painting compounds), BBBC025 (RNAi Cell Painting), BBBC037 (gene overexpression), BBBC038 (DSB 2018), BBBC039 (U2OS nuclei with outlines and counts) — [BBBC image sets](https://bbbc.broadinstitute.org/image_sets); BBBC collection paper — [Ljosa, Sokolnicki & Carpenter 2012, Nat Methods †](https://doi.org/10.1038/nmeth.2083); BBBC021 MoA comparison — [Ljosa et al. 2013, J Biomol Screen †](https://doi.org/10.1177/1087057113503553); BBBC039 DL nucleus evaluation — [Caicedo et al. 2019, Cytometry A †](https://doi.org/10.1002/cyto.a.23863)
- IDR hosts studies with published phenotypes (for example the MitoCheck genome-wide mitotic screen — [Neumann et al. 2010, Nature †](https://doi.org/10.1038/nature08869); Cell Painting gene-function profiling — [Rohban et al. 2017, eLife †](https://doi.org/10.7554/eLife.24060)) — [IDR, Williams et al. 2017 †](https://doi.org/10.1038/nmeth.4326)
- JUMP Cell Painting (batch-correction benchmark tasks with replicate retrieval) — [Arevalo et al. 2024](https://doi.org/10.1038/s41467-024-50613-5)
- Human Protein Atlas subcellular atlas (IF, curated localisation labels) — [Thul et al. 2017, Science †](https://doi.org/10.1126/science.aal3321)

**Brightfield IHC**
- ACROBAT: per patient, one H&E plus up to four routine IHC WSIs (ER, PGR, HER2, KI67) from diagnostics. It was built because no large public matched IHC+H&E set existed — [Weitz et al. 2023, Sci Data](https://doi.org/10.1038/s41597-023-02422-6) ([arXiv 2211.13621](https://arxiv.org/pdf/2211.13621))
- IHC4BC: ~185,538 mirrored H&E/IHC images. Ki67, ER and PR labels are image-analysis H-scores; HER2 is binary 0 vs 1+ — [arXiv 2308.01982 (search summary)](https://web3.arxiv.org/pdf/2308.01982)
- HER2 scoring contest on WSIs (Warwick) — [Qaiser et al. 2018, Histopathology †](https://doi.org/10.1111/his.13333); HER2-IHC-40x (images only, no structured metadata) — [PMC12545830](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12545830/); HEROHE is H&E-only HER2 status (360 training, 150 test) — [search summary](https://arxiv.org/pdf/2306.01546)
- Human Protein Atlas tissue atlas: IHC images with annotated staining intensity and quantity across normal tissues and cancers — [Uhlén et al. 2015, Science †](https://doi.org/10.1126/science.1260419)
- DeepLIIF: Ki67 IHC with co-registered multiplex IF ground truth — [Ghahremani et al. 2022, Nat Mach Intell †](https://doi.org/10.1038/s42256-022-00471-x)
- The Ki67 Acs et al. 2019 TMA and IKWG phase studies give published ICC targets (0.87–0.93), but their images are not confirmed public — [Acs 2019](https://www.nature.com/articles/s41374-018-0123-7); [Nielsen 2021](https://pmc.ncbi.nlm.nih.gov/articles/PMC8487652)

**3-D**
- BBBC024 (synthetic HL60 3-D nuclei with ground truth), BBBC027 (synthetic 3-D colon tissue), BBBC046, BBBC050 (mouse embryo nuclei) — [BBBC image sets](https://bbbc.broadinstitute.org/image_sets)
- Cell Tracking Challenge 3-D datasets (Fluo-N3DH-*, etc.) with the segmentation benchmark — [Maška et al. 2023](https://doi.org/10.1038/s41592-023-01879-y)
- Kar et al. 2022 3-D confocal benchmark data and protocol — [PMC9009699](https://pmc.ncbi.nlm.nih.gov/articles/PMC9009699); PlantSeg datasets — [Wolny et al. 2020 †](https://doi.org/10.7554/eLife.57613)
- RS-FISH simulated and real smFISH volumes for 3-D spot counting — [Bahry et al. 2022](https://doi.org/10.1038/s41592-022-01669-y)
- Allen Cell hiPSC 3-D images with segmentations — [Viana et al. 2023, Nature †](https://doi.org/10.1038/s41586-022-05563-7)

**Calcium**
- Allen Brain Observatory Visual Coding 2P: ~60,000 neurons, 6 areas, 4 layers, 12 Cre lines, 243 mice. Headline result: 77% of neurons respond to at least one stimulus. The pipeline is fully documented (Section 8), so it suits a "reproduce % responsive / orientation selectivity" task — [de Vries et al. 2020](https://doi.org/10.1038/s41593-019-0550-9)
- Spikefinder ground truth (5 datasets, 73 neurons) — [Berens et al. 2018](https://doi.org/10.1371/journal.pcbi.1006157); CASCADE ground-truth database (298 neurons) — [Rupprecht et al. 2021](https://doi.org/10.1038/s41593-021-00895-5)
- Neurofinder (19 train / 9 test, manual ROIs) — [arXiv 1810.10695](https://arxiv.org/pdf/1810.10695); CaImAn consensus-annotated datasets — [Giovannucci et al. 2019](https://elifesciences.org/articles/38173)
- Allen 2P vs Neuropixels comparison (responsiveness and selectivity task) — [Siegle et al. 2021](https://doi.org/10.7554/eLife.69068)

### Inferences
Concrete benchmark task candidates for BenchAnalyst:
1. BBBC013: reproduce Z′ ≥0.84 and the wortmannin dose–response from raw images.
2. BBBC039/038: nuclei F1 at IoU 0.5/0.7 against the DSB numbers.
3. BBBC021: MoA nearest-neighbour accuracy (not-same-compound).
4. ACROBAT or IHC4BC: Ki67 % or ER H-score versus the provided labels.
5. BBBC024 or a CTC 3-D set: 3-D nuclei count and volume error.
6. Allen Visual Coding: % responsive cells and OSI distributions for one Cre line and area from the NWB files, starting from raw movies or from ROI traces.
7. Spikefinder: correlation with ground-truth spikes at 25 Hz.
8. Gauthier-style robustness: does the place-cell count change after contamination correction?

### Gaps
- Licences, download sizes and access terms for ACROBAT, IHC4BC, HER2-IHC-40x and Allen NWB files were not checked.
- No public brightfield IHC set with stereology-based ground truth for densities was found.

---

## 11. What an AI analysis agent (BenchAnalyst) needs beyond its current tools

### Takeaway
Published practice adds three layers on top of BenchAnalyst's core operations:
1. **Validation and QC** at every step (segmentation F1 against a few human-corrected images; orthoview, overlay and saturation checks; control-based thresholds; bleed-through and registration checks).
2. **Correct units of inference and normalisation** (well, replicate or animal-level stats; plate-position and batch correction; SuperPlots and mixed models).
3. **Sensitivity analysis and reporting** for judgement calls (thresholds, baselines, neuropil r, region selection), with QUAREP-LiMi/REMBI-style method reports.

LLM bioimage agents already exist (Omega, BioImage.IO Chatbot). They show that the open problem is no longer tool calling but trustworthy validation.

### Cited Findings
- DL bioimage errors are hard to spot without inspecting outputs, so validation on representative annotated data and full reporting are needed — [Laine et al. 2021](https://doi.org/10.1038/s41592-021-01284-3)
- Human-in-the-loop correction of a few hundred ROIs gives near-full-dataset performance for custom segmentation — [Pachitariu & Stringer 2022 †](https://doi.org/10.1038/s41592-022-01663-4)
- Omega is an LLM agent in napari (LangChain-based) that executes Python, controls the viewer and queries documentation — [Omega preprint, Zenodo](https://zenodo.org/records/8240289); BioImage.IO Chatbot is an LLM assistant with a community knowledge base and tool integration (BioImage Model Zoo) — [Lei et al., arXiv 2310.18351](https://arxiv.org/pdf/2310.18351). A peer-reviewed Nature Methods version of Omega was not confirmed in this search.
- Choices that change conclusions are documented:
  - ΔF/F baseline/threshold: 50-fold event-frequency range, sign flips — [Neugornet 2021](https://doi.org/10.3389/fnins.2021.620869);
  - contamination: place cells −15% — [Gauthier 2022](https://doi.org/10.1038/s41592-022-01422-5);
  - Ki67 hot-spot vs global and inter-lab ICC 0.59 without standardisation — [Nielsen 2021](https://pmc.ncbi.nlm.nih.gov/articles/PMC8487652);
  - pseudoreplication: >45% false positives — [Saravanan 2020](https://pmc.ncbi.nlm.nih.gov/articles/PMC7906290);
  - colocalization threshold sensitivity — [Dunn 2011](https://pmc.ncbi.nlm.nih.gov/articles/PMC3074624).

### Inferences
Gap list against BenchAnalyst's current tools, by priority:

**IF / high-content**
- Add: saturation and dynamic-range check on raw images; background estimation (per-image and local); DL generalist segmentation option (Cellpose-SAM or StarDist) with an F1 check on 3–5 user-corrected images; segmentation QC overlays.
- Thresholds from named negative controls (secondary-only, negative wells, knockdown) per plate, with a threshold-sensitivity curve. Single-label bleed-through check and bead-based channel registration.
- Translocation: define nuclear and cytoplasmic compartments (ring width), report per-cell ratio distributions and well medians.
- Colocalization: per-cell ROIs, scatterplots, Costes with block-scrambling or translation, M1/M2 with thresholds, controls (90° rotation), no MOC.
- Statistics: well and replicate aggregation, mixed-effects/SuperPlot output, plate heatmaps for edge effects, robust z/Loess positional correction, batch diagnostics. For profiling, add feature normalisation, Harmony-style batch correction and mAP replicate retrieval.

**Brightfield IHC**
- Add: tissue and artifact detection; annotation-aware regions (tumour vs stroma, invasive front); cell classification (tumour vs non-tumour); per-slide stain-vector estimation with reported vectors.
- Three-tier DAB intensity bins with calibrated thresholds → H-score and Allred; IKWG global weighted Ki67 workflow; densities per mm² of the annotated area.
- Warnings that DAB is semi-quantitative and that 2-D densities are not stereological counts; scanner and platform metadata; a pathologist-review overlay step.

**3-D**
- Add: voxel-size awareness and a Nyquist check; RI-mismatch axial-scaling correction; depth-attenuation correction; anisotropy-aware 3-D segmentation (StarDist-3D, or Cellpose with `anisotropy`/`do_3D`); orthoview QC.
- Split/merge diagnostics; edge-object exclusion or guard zones; anisotropic-PSF spot detection with spot-to-cell assignment; F1-by-depth when ground truth exists; warnings against answering 3-D questions from MIPs.

**Calcium**
- Add: non-rigid registration with QC metrics (z-drift, frame correlation); ROI curation/classifier; overlap demixing; per-ROI neuropil r estimation and negative-trace flags.
- Baseline/threshold sensitivity sweep; noise-level reporting and ground-truth-calibrated spike inference (CASCADE-style); false-transient diagnostics.
- Trial-based responsiveness criteria (for example Allen's ≥25% of preferred-condition trials at p<0.05); cross-session ROI matching; animal-level statistics (mixed models or hierarchical bootstrap); QC exclusion rules.

**Cross-cutting**
- Every judgement call should be logged with its value and rationale, and alternatives run when cheap (a "robustness table").
- Auto-generate a methods section that follows the Schmied checklist and REMBI fields.
- Always report n at each level (cells / fields / wells / plates or animals / independent experiments).

### Gaps
- No published evaluation of LLM agents on reproducing microscopy-paper results end to end was found. Existing agent papers (Omega, BioImage.IO Chatbot) are demonstrations rather than accuracy benchmarks.
- No found study quantifies how often published IF papers use cell-level n. SuperPlots argues it is common but gives no prevalence statistic in the retrieved text.
