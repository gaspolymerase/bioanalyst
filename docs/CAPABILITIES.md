# BenchAnalyst: what it does, what can be adjusted, what it does not do yet (2026-11-23)

Goal: a wet-lab scientist gives BenchAnalyst a project folder; a local model, through tested tools, analyzes each
experiment, stops for the scientist's decisions, and produces numbers that trace to stored results, a methods
section, and publication-level figures, without the data leaving the lab.

## 1. Models and the web interface

BenchAnalyst talks to any OpenAI-compatible server (vLLM, SGLang, Ollama) on this machine or the lab's private
network; public addresses are refused (the data never leaves), and so is port 30000 (course A4). The model needs
tool calling, about 64k tokens of context (`BENCHANALYST_CONTEXT_TOKENS`, default 65,536) and up to 16k tokens of
output per turn.

**In the web interface (Settings):** the endpoint URL and model name are set and checked ("Check endpoint" asks the
model to say OK and lists what the server serves); a new analysis can also name its own endpoint. Every analysis
setting in section 3 is set in the browser at three levels: the lab's defaults (Settings), one experiment (its
Settings tab), or one run.

| model on one 32 GB GPU (RTX PRO 4500 / RTX 5090) | how to serve it | measured (v1.2 development check, ca5090, 3 runs each) |
| --- | --- | --- |
| Qwen3.6-35B-A3B NVFP4 (recommended) | vLLM 0.31, `deploy/ca5090/serve.sh` flags | HSCT F1 0.96-0.98, ~70 s per flow analysis; scRNA ARI 0.89-0.90; SEA-AD outputs 3/3 |
| Ornith-1.5-35B-A3B NVFP4 | same flags | HSCT F1 0.96-0.98, ~150 s; scRNA ARI 0.80-0.89; one run quantified a swapped-standards ELISA plate |
| Qwen3.8-27B NVFP4 (dense) | `--max-model-len 98304 --max-num-seqs 64 --language-model-only`, MTP draft | HSCT F1 0.64-0.96 (two weak runs), 12-23 min per flow analysis; SEA-AD outputs 2/3 |

- NVFP4 checkpoints need a Blackwell GPU (RTX PRO 4500, RTX 5090). An **RTX 4500 Ada (24 GB)** cannot run NVFP4; it
  needs an AWQ/GPTQ 4-bit checkpoint, which leaves little room for the KV cache with a 35B model (not tested).
- All three run with thinking on (Qwen reasoning parser, qwen3_coder tool parser).
- The course cluster's GPU may not be used for the project (one GPU at a time, held by Assignment 5).

## 2. Experiments supported

| assay | input | what is analyzed | checks that flag or refuse | output |
| --- | --- | --- | --- | --- |
| Flow cytometry | FCS 2.0/3.x (FlowIO) | panel from the sheet, spillover compensation from the files' $SPILLOVER/SPILL/$COMP, transforms (arcsinh/log), threshold gates per sample ("auto" density valleys, numbers, or a control-tube cut-off: FMO/unstained mean + k SD on the stored values, or a percentile, stored on both the gating and the stored scale as `.../control_cut` and `.../control_cut_raw`; a typed cut can be given in stored units with `"units": "raw"`, and every cut on a transformed channel is also reported on the stored scale), 2-D gates (polygon, rectangle, ellipse; per sample if needed; or a FlowCal-style density gate keeping the densest fraction, for scatter and singlet gates; a drawn singlet gate is compared with the densest-97% gate on the same channels; a cells gate on FSC vs SSC can first drop the events below the FSC valley between debris and cells, `density={"fraction": 0.99, "valley": true}`); tubes without a valley or without the parent population are skipped and reported, unions/differences, GMM clusters, frequencies, per-event labels | duplicate files, dead or saturated channels, unusual files, stain names that disagree with the sheet (gate by detector), linear-scale data, cuts in dense regions, gates on dead channels, missing files the sheet names, gating uncompensated data that carry a matrix, matrices that differ between files, overlapping dyes without a matrix, a drawn singlet gate whose kept share differs from the density gate's by more than 10 points (`flow.scatter_gate_differs`), a drawn cells gate that keeps 5% or more of its events below the FSC debris valley, with their viability-dye-positive share and the lower edge's distance from the valley (`flow.cells_gate_adds_debris`), a viability cut above the dye-negative peak's upper edge (mode + 3 SD of its upper side) or inside the peak, with % live at the cut and at the edge and no prescribed cut (`flow.live_cut_includes_dim`, info; `flow.live_cut_inside_peak`, warn), typed per-tube cuts that differ between stained tubes (`flow.per_sample_thresholds`), a typed cut that looks like another scale's number (`flow.threshold_scale_suspect`) | populations, metrics, per-event predictions |
| ELISA | 96-well grid or long table, plate map, standards (CSV or Excel) | blank subtraction, 4PL (1/y²), quantifiable range from recovery and precision, dilution | out-of-range samples reported as <LLOQ/>ULOQ (never extrapolated), replicate CV, saturation, high blank, swapped/ non-monotonic standards (refused) | concentrations with status |
| Plate reader | reader exports (96/384/1536-well grid or long table) with a plate map; dose-response workbooks; kinetic reads; several reads of one plate | blank subtraction; viability / cytotoxicity dose-response (vehicle 100%, positive control 0%, 4PL on log dose: IC50 with 95% CI, Hill, top, bottom); standard-curve quantification (BCA, Bradford, Lowry or any standards; linear vs quadratic by F-test); reporter and dual-luciferase fold changes; kinetic Vmax, lag and time to threshold | Z'-factor (< 0.5 warns, < 0 blocks), signal-to-blank, replicate CV, saturated wells, edge effect, IC50 outside the dose range (never extrapolated: '> max dose'), failed transfection (normalizer < 10% of the plate median) | IC50s, concentrations, fold changes, kinetic parameters |
| qPCR | RDML 1.0-1.4, QuantStudio / ViiA7 / StepOne, Bio-Rad CFX exports | Cq per well and replicate set, standard curves (efficiency, R²), relative expression (Livak, Pfaffl or efficiency-weighted; several reference genes by geometric mean; dCt, ddCt, fold change with propagated SE and 95% CI), reference-gene stability (geNorm M and V, NormFinder), absolute quantification with LOD / LOQ, melt curves | replicate SD above the limit and replicate outliers, efficiency outside 90-110% or R² < 0.98, primer dimers, extra peaks and Tm shifts in melt curves, amplification in no-template or no-RT controls, unstable reference genes, wells not detected or near the detection limit, quantities outside the standard range | Cq, dCt, ddCt, fold changes, quantities |
| Western blot | TIFF 8/16-bit, PNG, JPG (either polarity); several exposures, channels or a total-protein stain | lanes on a regular grid (or given boundaries), bands per protein (by row, ladder MW or the strong band), integrated density with rolling-ball, linear or border-median background, normalization to a loading-control band or total protein (pairing lane k with lane k+n across strips), linear range from a loading series, summaries per biological sample | saturated or flat-topped bands (ratios of saturated lanes marked, never used as controls; when every band is saturated, every lane is marked 'saturated', no ratios, one standard sentence `wb.all_bands_saturated`), 8-bit / JPEG / film (non-quantitative), lane count vs the sheet and uneven lane spacing, missing bands, uneven loading, inconsistent image transforms between crops, blots as replicates (`wb.blots_as_replicates`), signals outside the linear range | lane ratios, band tables, per-sample summaries |
| IHC (brightfield) | RGB TIFF/PNG/JPG | H-DAB deconvolution, nuclei on hematoxylin (watershed; Cellpose/StarDist if installed), positive cells, stained area, densities per mm², per-sample/group summaries (tiles pooled per sample with `ihc_summarize sample_pattern`/`sample_map`: objects / tissue area over all tiles, object sizes over all objects; pattern fields such as donor and layer become columns and `group_by` values) | focus, tissue coverage, saturation, segmentation failures, 'od' segmentation cross-checked against hematoxylin, nucleus size differences | counts, % positive, densities |
| Immunofluorescence | multichannel TIFF/OME, one file per channel, 12/16-bit | flat-field correction (estimated from the batch; applied only when it helps), nuclei on DAPI/Hoechst, per-cell intensities, marker calls and combinations, nuclear/cytoplasmic translocation ratio (cytoplasm as a ring or the whole cell; border-touching cells excludable), Z'/SSMD for screening plates, Pearson/Manders with Costes thresholds | saturation, low signal, uneven illumination, bleed-through from single-stained controls, channel names vs sheet | % positive, combinations, translocation, colocalization |
| IHC/IF objects and channels (2-D) | the images above | `ihc_count_objects`: objects in any channel or stain plane, spots/puncta by Laplacian-of-Gaussian at a given diameter or blobs (plaques, cells, colonies) by threshold + watershed + size filter (`object_type='plaque'`: 15-50 µm deposits split by the distance-transform watershed at a 25 µm scale, 'auto' threshold = a batch Otsu moved with each sample's tissue background, at least that background + 5 robust SD (`background_by`: batch, image, sample or a slide regex), objects under a 10 µm disc (78.5 µm²) dropped, an optional second chromogen such as a Fast Red plane; on dense 6e10 batches 'auto' counts dark plaques and misses pale diffuse ones, while `threshold='background'` also counts neurons with intracellular 6e10), in the field, the tissue or per segmented cell (objects per cell: mean, median, % with >= 1); `ihc_measure_objects`: per nucleus/cell/counted object area, perimeter, circularity, solidity, eccentricity, axes, Feret, and per channel mean, integrated intensity and CTCF (brightfield in OD); `ihc_split_channels`: channels / H, E, DAB OD planes to files with 8-bit previews | objects at the size limits (merged/fragmented), spots packed within 1.5 diameters (LoG undercounts), weak threshold split, no pixel size for densities, saturated objects | counts, densities, objects per cell, per-object tables, sample summaries |
| DNA gels (genotyping, colony PCR, digests) | gel images: TIFF 8/16-bit (LZW too), PNG, JPG; either polarity | lanes (grid or the sheet's count and labels), bands with doublets split, ladder named in the sheet matched to the vendor's sizes, local fit (PCHIP, Southern or piecewise log-linear) with leave-one-out residuals and a log-linear check, two-ladder smile correction, sizes with uncertainties, genotype calls (WT / het / KO / no amplification / unexpected) with controls, digest checks (section 2f) | ladder not recognised or a poor fit, ladder lanes that do not line up, smile/tilt, tilted lanes, saturated bands, a band in the no-template control (block), a wrong positive control (block), unexpected bands, faint lanes, primer dimers excluded, lane count vs the sheet, alleles too close, 8-bit/JPEG | sizes in bp (>max/<min never extrapolated), calls per lane and sample, digest verdicts |
| IHC/IF 3-D (z-stacks) | OME-TIFF / ImageJ hyperstacks (ZYX, ZCYX, ZYXC), or one TIFF per plane | per-plane QC and depth attenuation, max/mean/sum/EDF projections into the 2-D tools, 3-D nuclei (anisotropic smoothing, distance transform in µm, h-maxima, 3-D watershed, local half-maximum boundaries), volume/surface/sphericity/CTCF, positive calls, 3-D spots per nucleus (section 2b) | axes not stored and time series (refused), no voxel size or z step, anisotropy > 4, < 5 planes, duplicates, depth attenuation, saturated/out-of-focus planes, objects cut by the stack | counts and densities per mm³, % positive, volumes, spots per nucleus |
| Calcium imaging | TIFF movies with a time axis (OME/ImageJ TYX, TCYX), ScanImage TIFFs, plain multi-page TIFFs, one file per frame | rigid motion correction (phase correlation), ROIs by Cellpose-SAM (if installed) or from the correlation or mean image, a label image / ImageJ ROI set, or a grid; one-photon (miniscope, wide-field) or two-photon detected from the movie, with the ROI-shape checks relaxed for one-photon data; neuropil-corrected ΔF/F (Fura-2 340/380 ratio), events, rise/decay, stimulus responders, synchrony and network bursts, per-sample summaries (section 2d) | no frame rate (no rates or kinetics), blank frames, large/abrupt or residual motion, photobleaching, focus drift, saturated ROIs, low SNR, neuropil contamination, ROIs that are not cells, movie too short for the baseline, duplicates, cells as replicates (refused) | event rates, % active, amplitudes, kinetics, responders, synchrony per movie and sample |
| scRNA-seq | h5ad, 10x, loom, mtx | per-sample QC, Scrublet doublets, filtering, normalization, HVG, PCA, Leiden, ComBat batch correction, markers (Wilcoxon), annotation (mapping, marker sets or the built-in reference's suggestions; T/NK clusters are split cell by cell on CD3, CD4/CD40LG, CD8A+CD8B and NK genes; a cluster whose markers rule out every type they support is named a mixed or unresolved cluster, not the best remaining type), pseudobulk DE (limma-trend, NB GLM, Welch), composition | raw-count check, sample loss, sample-dominated clusters, low-confidence/mixed clusters, labels that contradict canonical markers (block), stale cluster mappings (refused), cells as replicates (refused) | cell labels, proportions, DE tables |
| Bulk RNA-seq (count tables) | featureCounts, STAR ReadsPerGene, Salmon quant.sf / kallisto abundance (+ tx2gene from GTF/GFF3/table), RSEM, nf-core merged tables, genes x samples matrix | filterByExpr, TMM or median of ratios, QC (library sizes, detected genes, PCA, correlations, outliers), DE through the shared core (edgeR quasi-likelihood by default for groups of 4 or fewer, checked against edgeR in `eval/recent_papers/edger_ql_check/`; limma-voom otherwise; limma-trend; NB GLM), tables from different genomes analysed as separate batches, any design from the sheet (groups, contrasts, pairs, covariates), 95% CIs, optional LFC shrinkage, GSEA/ORA on the lab's GMT (section 2g) | values that are not counts (TPM/CPM, log, non-integer), sex vs XIST/chrY, confounded or nearly confounded batch, < 3 replicates (no test), low libraries, duplicated libraries, Excel-mangled names, mixed identifiers, ambiguous STAR strandedness, an outlier that drives the result | DE tables, gene-set tables |
| Proteomics (search results) | MaxQuant proteinGroups, DIA-NN pg_matrix / report.tsv / report.parquet, FragPipe combined_protein, Spectronaut reports, proteins x samples matrix | contaminant/decoy/site filtering, valid values per group, log2, normalization (none for MaxLFQ, else median; quantile on request), missingness (MNAR vs MAR), explicit imputation (none, down-shift, kNN) with a sensitivity rerun, TMT reference channel / plex centring, limma-trend through the shared core (section 2g) | contaminant/keratin share, a sample with few identifications, missingness confounded with group, hits that depend on imputed values, already log-transformed / normalized twice, one-peptide groups, confounded batch, < 3 replicates | DE tables |
| Group statistics (all assays) | conditions from the sheet | two groups (Welch t), several (ANOVA + Tukey), paired (paired t), repeated (mixed model), rank-based (Mann-Whitney with Hodges-Lehmann shift, Wilcoxon signed-rank, Kruskal-Wallis + Dunn/Holm), effect sizes, 95% CIs; every parametric result also gets a rank/permutation sensitivity result | fewer than 3 replicates per group: no test; every test run is logged (stats_tests.json) and checked for uncorrected multiple tests (Holm/BH stored), re-testing one value other ways, exclusions after a test, pseudoreplication (cells, wells, technical replicates, several samples per animal), results that depend on assumptions or one outlier, small n, bounded or ratio scales; the report's statistics language is linted (significance claimed without a cited test or p = 0 is refused once) | stored test results cited in the report and figures |
| Choosing the test (all assays) | the experiment type, design, n per group | `stats_advice`: the unit of replication, the recommended test per design and how to run it, common mistakes, known gaps, sources (docs/STATISTICS-GUIDE.md, benchanalyst/stats_guide.py) | warns when n is too small for a test, or when a rank test cannot reach p < 0.05 (e.g. 3 vs 3) | advice only; stores nothing |
| Survival and in vivo tumour growth | CSV/XLSX: measurements per animal and day (caliper L x W or volume, body weight, status, reason) and/or one row per animal (time, event, group, covariates) | Kaplan-Meier (Greenwood CIs, medians with CIs, numbers at risk), log-rank (stratified, pairwise), Cox HRs with the proportional-hazards test; volume L x W²/2, growth curves in two views, TGI, growth rates, mixed model on log volume, time to a volume, body weight, best response, Bliss/HSA combination synergy (section 2c) | censoring coded backwards, humane-endpoint dropouts, unequal starting volumes, proportional hazards violated, too few animals or events, unequal follow-up, weight loss, duplicate ids, measurements after death, ARRIVE items missing | medians, HRs, TGI, rates; KM, forest, growth and waterfall figures |

For every analysis: each number is stored with an ID and provenance, the report may only cite stored numbers
(the citation checker rejects others), the verifier's findings must be acknowledged, the outputs the sheet asks for
must exist with their columns, a reviewer pass reads the report, and `reproduce.py` re-runs everything without the
model. A knowledge base files every finished analysis; the lab chat answers across experiments from it, citing
stored results, and conflicts between experiments are listed.

**Every output value is traced** (`trace.py`, `audit.py`): a run keeps the sha256 of its input files (`inputs.json`),
a hash-chained log of every stored result (`ledger.jsonl`) and of every file a tool wrote (`writes.jsonl`). At finish
each numeric cell of each output table is matched to a stored result (after the column's `|mul`/`|round` transforms),
to a custom step, to the input files, or marked as a label; values that match nothing refuse finish once and are
listed in the report's "Data provenance" section. `bioanalyst audit RUN [--replay]` re-checks a finished run without
trusting it: inputs unchanged, stored values unchanged since computed, output files unchanged since written, every
output value and report number traced, and with `--replay` every stored result recomputed without the model and each
output value labelled verified / traced / custom / untraced / mismatch (verdict PASS / REVIEW / FAIL, exit 0 / 1 / 2;
`AUDIT.md`). Runs made before the trace existed audit as REVIEW. At finish the ledger head is signed and recorded
outside the run folder (`anchor.py`: `~/.bioanalyst/anchors.jsonl`, HMAC key `anchor.key`), so a ledger rewritten
consistently later fails the audit; `bioanalyst audit --export-anchor RUN` prints the signed record to keep elsewhere.
`record_conditions`, `compare_groups`, `multiplex_compare_groups` and `ratio_test` calls are replayed by `reproduce.py`
(`study_replay.py`), so their statistics audit as verified.
Before the first step and at every `verify`, the input tables and images are screened for signs of copying or
invention (`forensics.py`, findings `forensics.*`, warn at most): repeated rows, columns, runs of values or plate
wells, replicates too similar, terminal-digit preference, a constant at the column minimum (substituted non-detects),
GRIM-impossible means, and duplicated, flipped or re-saved images and image regions copied within or between images.

**Writers write what the sheet asks without custom code** (`tablecols.py`): every `*_write_table` / `write_elisa_csv`
takes `columns` in order, renames (`{"sheet name": "field"}`), reshapes (`|first`, `|last`, `|count`, `|round:N`,
`const:X`) and rescales one stored value by constants with chained `|neg`, `|add:X`, `|mul:X`, `|div:X` (e.g.
`{"norm_value": "delta_cq|neg|add:10"}` for "10 - ΔCq"); transforms never combine stored values. Tables the sheets
ask for: ELISA `write_elisa_csv(what='standards')` (label, nominal, OD mean/SD/CV, back-calculated, recovery, status);
qPCR `ct_target`, `ct_reference`, `delta_cq` per sample and their group means (`qpcr/<target>/<sample>/delta_cq`,
`qpcr/<target>/group/<g>/mean_delta_cq`); bulk count batches named from a sample-sheet column, the differing part of
the file names or `bulk_load batch_names` (`bulk/batch/<name>/files`, in the methods text), and
`bulk_write_table(what='summary', fdr=, min_lfc=)` (genes tested, up, down at the sheet's cut-offs); animals per
tumour group `tumour/group/<g>/n_animals` (and an `n_animals` column of the growth tables); mean and median nucleus
volume per 3-D stack (`ihc3d/<stack>/objects/volume_um3_mean`, `volume_um3_mean` in the stacks table).

## 2b. 3-D (z-stack) images

`assays/ihc3d.py`, tools `ihc3d_load`, `ihc3d_qc`, `ihc3d_project`, `ihc3d_segment`, `ihc3d_measure`,
`ihc3d_positive`, `ihc3d_count_spots`, `ihc3d_summarize`, `ihc3d_write_table` (session `ws.assays["ihc3d"]`, artifact
IDs `ihc3d/<stack>/...`, `ihc3d/sample/<sample>/...`). Folder detection labels a folder of z-stacks "IHC/IF 3-D
(z-stacks)", and the agent gets a z-stack note in its prompt only for such folders (2-D runs keep their prompt).

- **Reading.** Axes come from OME or ImageJ metadata; a multi-page TIFF that does not say whether its pages are z
  planes, channels or time points is refused, as are time series (T > 1). One file per plane is stacked by name
  (`<image>_z01.tif`, `<image>_z01_<channel>.tif`, or a `z_pattern` regex). The voxel size (z, y, x µm) comes from
  the metadata or `voxel_size_um`; per-plane files carry no z step. Without a voxel size no volume or density is
  reported.
- **QC.** Per plane: focus (variance of the Laplacian, and an edge sharpness normalized for the amount of signal),
  saturation, mean signal, empty end planes; per channel the bright signal against depth with an exponential fit
  (% lost, decay length). Depth loss > 30% (with a fit r² ≥ 0.5) is a finding.
- **Segmentation.** Anisotropic Gaussian smoothing (diameter/12 in µm per axis), a half-maximum threshold (Otsu
  split, then halfway between the two sides' medians; per stack or for all stacks), the 3-D distance transform with
  the voxel spacing, h-maxima seeds (h = 0.08 × diameter), 3-D watershed, then each object's boundary is moved to
  its own local half-maximum (bright level inside vs the background around it), so dim nuclei (deep in an
  attenuated stack) are not undersized. Objects touching the first/last plane are counted separately and left out
  of volume statistics; densities per mm³ of the imaged volume and with a counting frame (objects on the z=0, y=0,
  x=0 faces left out). Labels are saved as `labels3d/<stack>.npz`.
- **Measurements.** Volume, marching-cubes surface area and sphericity (volume and area of the same mesh),
  equivalent diameter, centroid, extent; per channel mean, integrated and background-corrected integrated
  intensity (3-D CTCF), % saturated voxels.
- **Positive calls and spots.** Isodata thresholds shared across stacks by default, Ashman's D; 3-D spots by a
  scale-normalized anisotropic LoG (axial sigma 3 × lateral), threshold from the clean split of candidate maxima,
  assigned to objects for spots per nucleus.
- **Projections.** max / mean / sum / EDF written to `projections/` and loaded into the 2-D session for every `ihc_`
  tool; the result says that counts on projections undercount objects overlapping in z.
- **Checked against.** Synthetic stacks with known truth (`synth_ihc3d.py`, `tests/test_ihc3d.py`: counts exact,
  volumes within 4% for non-touching nuclei, positive % exact, spots per nucleus ≥ 85% exact, sphericity of spheres
  > 0.95, planted depth attenuation found) and BBBC024 (see `eval/PUBLIC-VALIDATION.md`, section 5).
- **3-D viewer** (`viewer3d.py`, `web_viewer3d.py`, `desktop/ui/viewer3d.js`). In Raw data's large preview of a
  z-stack and in the bench's Result pane for 3-D steps: orthogonal slices (XY / XZ / YZ at the voxel aspect, crosshair,
  plane sliders, full resolution), a maximum-intensity projection along z, y or x, and a volume rendering turned by
  dragging (WebGL 2 ray marching written here, brightest-voxel or translucent; no library, no remote script). Channels
  in their Okabe-Ito colours with per-channel contrast. The segmentation as outlines on the slices and as surfaces in
  3-D (marching cubes on the server, uint16 vertices); clicking an object shows its measurements. The volume is sent as
  uint8 block means, at most 256 per axis.
- **Movies** (`movie.py`, the `render_movie` step). A rotating view (orthographic maximum-intensity projection along an
  angle path: axis, start, end, tilt, easing), a z-sweep, or a time-lapse of a movie file, rendered on the server from
  the data with the viewer's channels and contrast; a scale bar in µm, the channels' names in their colours, the plane,
  angle or time, the objects' outlines when asked. Written as an H.264 MP4 (libx264, yuv420p, CRF 18) when an ffmpeg
  is found (imageio-ffmpeg's if installed, else one on the PATH) and always as a zip of PNG frames at the chosen size and
  frame rate; with no encoder the app records a WebM (MP4 where the browser can) from those frames with MediaRecorder.
  "Add to the analysis as a step" makes a new version with the settings recorded; Figures lists the movie with the step
  that made it.
- **Segmentation from + / − marks** (`assays/marks.py`, `ihc3d_segment_marked`, `ihc_segment_marked` for 2-D). The
  scientist paints + on objects and − on background or false objects (strokes or boxes, any plane). An ilastik-style
  pixel classifier (random forest, 64 trees, random_state 0) on raw, Gaussian, LoG, DoG, gradient-magnitude and
  structure-tensor features at 3 scales (physical, so anisotropic) gives P(object); the objects come from ihc3d's own
  object stage (each region's edge at its half-maximum, distance transform, h-maxima seeds, watershed). Live preview on
  the visible slices, the whole stack without saving, then "Save as a step": a new version where the steps that used
  the automatic labels (measure, positives, spots, summary, tables) run once more, after it. The marks are stored in
  the step, so Adjust, `reproduce.py` and workflows give the same labels. It can start from the automatic segmentation
  and correct it. Where marks would help is suggested from the automatic objects (merged nuclei, objects at the size
  limits); the model never paints and is never offered these steps. BBBC024: ten strokes on one stack reach the
  automatic F1 on the other 29 (`eval/PUBLIC-VALIDATION.md`, 5b).
- **Not done.** Cell bodies/membranes in 3-D, deconvolution, attenuation correction (it is measured and flagged,
  not corrected), 3-D colocalization, tracking over time, stitching of tiled stacks, Cellpose/StarDist 3-D.

## 2c. Survival and in vivo tumour growth

`assays/survival_stats.py` (the statistics), `assays/survival.py` (the session), tools `survival_load`, `survival_km`,
`survival_cox`, `tumour_growth`, `tumour_tgi`, `tumour_mixed_model`, `tumour_time_to_threshold`,
`survival_write_table` and the review `review_survival` (session `ws.assays["survival"]`, artifact IDs
`survival/<endpoint>/<group>/...`, `survival/<endpoint>/cox/<model>/...`, `tumour/...`). Folder detection labels a
folder of animal tables "Survival / tumour growth" (groups for the start sheet come from the table's group column),
and the agent gets a survival note in its prompt only for such folders.

- **Reading.** Columns by name (animal, group, day or date, length, width, volume, weight, status/event or censoring,
  reason for removal, time, death day, start date) or a `{role: column}` map. Days from dates count from each animal's
  start date, a given day 0 or the first date. Event coding: 0/1, R's 1/2, words (dead, humane endpoint ... vs alive,
  end of study ...), a censoring column or the reason alone; `invert_event`, `event_values` / `censor_values` and
  per-reason `event_reasons` / `censor_reasons` (the endpoint definition: a reason the scientist lists decides over the
  status column). Volume = L x W² / 2 (setting: π/6 x L x W², π/6 x (L x W)^1.5 or the file's volumes), the longer
  diameter taken as the length; zeros (no palpable tumour) are half the smallest volume on the log scale.
- **Several datasets** (populations, cohorts, experiments) in one session: `survival_load dataset="cps10"` loads a
  dataset beside the others (a known name, or the same files without a name, replaces it; other files without a name
  become a dataset named after the first file; `reset=true` starts over). Every other step, `survival_write_table`
  and the review take `dataset=` (default the only one; several and none named is refused with the list, except the
  review, which then shows each in turn; a list or `"all"` runs each). A single unnamed dataset keeps the IDs above;
  a named one (or a second one) has `survival/<dataset>/<endpoint>/...` and `tumour/<dataset>/...`, its own findings
  (message and samples carry the name), panels `survival_km_<dataset>_<endpoint>` / `tumour_growth_<dataset>`, cards
  and a methods sentence per dataset; the recipe names each step's dataset, so replay, reproduce and Adjust keep
  them apart. Ids repeated across files loaded as one table raise the duplicate-id finding with the advice to load
  the files as separate datasets. `survival_write_table what=tests` gives per endpoint and Cox term the log-rank p,
  HR with CI and the PH-test p; `medians` adds `surv_t<T>` for the times given to `survival_km`.
- **Survival.** Kaplan-Meier with Greenwood standard errors and log-scale 95% CIs, medians and their CIs by R's rule
  (where the curve and its confidence limits cross 0.5, the midpoint of a flat stretch at exactly 0.5), numbers at
  risk, survival at chosen times, reverse-KM median follow-up; log-rank (statsmodels `survdiff`; a generalized test
  over the groups at risk when a group never is), stratified on request, pairwise with Holm's adjustment for more than
  two groups; Cox (statsmodels `PHReg`, Efron ties) with Wald CIs, LR/Wald/score tests and concordance, any
  covariates, strata; a group with no events is reported as not estimable (left out of the model, never an HR of 0);
  R's `cox.zph` score tests per term and global (KM, identity, log or rank time) with scaled Schoenfeld residuals.
  Restricted mean survival time (`survival_rmst`) up to tau (default the shortest of the groups' longest follow-up;
  a tau past a group's follow-up is refused): per group with a Greenwood-type SE, and difference and ratio against
  the reference with CIs and z-tests, Holm across contrasts (as R's survRM2; `survival_write_table what='rmst'`).
- **Tumour growth.** Group mean ± SEM per day in two views stored side by side, `available` (the animals measured,
  with n) and `locf` (each removed animal's last volume carried forward), never one silently; relative volume;
  per-animal log-linear growth rates and doubling times (compare groups with `compare_groups` on
  `tumour/animal/{sample}/growth_rate`; animals are recorded as the samples with their group); TGI on a stated day,
  1 - ΔT/ΔC or 1 - T/C, with T/C, a bootstrap CI and Welch's t on log volume (Holm), reported in the LOCF view when
  animals were removed before that day; a mixed model on log volume (group x day, random intercept and slope per
  animal, falling back to an intercept, through `stats.mixed_model`); time to a volume threshold as a survival
  endpoint; body weight as % of the first weight; best response for a waterfall.
- **Checks.** Censoring coded backwards (most "events" at the last follow-up time, or reasons that contradict the
  coding; the finding carries the fix `invert_event`, so the harness asks for the re-load rather than an
  acknowledgment); humane-endpoint dropouts (animals removed while others of the group go on: both views, and the
  bias on the last day); unequal starting volumes (test on log volume, ratio of geometric means > 1.3); proportional
  hazards violated (p < 0.05); fewer than 5 animals or 3 events per group, fewer than 10 events per Cox coefficient;
  a group followed for less than 0.6x the others' median follow-up; weight loss beyond the limit (default 20%);
  duplicate animal ids (twice in the survival table, in two groups, two rows on one day); measurements after a
  recorded death; the ARRIVE 2.0 essential items the sheet does not state (info). The data-file findings must be
  named in the report.
- **Review card** (`review_survival`, interactive runs, right after loading): the event column with each value as
  event or censored, the reasons for removal with how they were coded (flagged where the words disagree), events per
  group and at the last follow-up time, a Kaplan-Meier preview, the volume formula and the weight-loss limit. Changes
  re-read the data and re-run every step; the same card is offered by Adjust on a finished analysis (a new version
  without the model).
- **Figures** (figure system): Kaplan-Meier step curves with censoring ticks, the CI band and a numbers-at-risk table
  (inspector: CI band, risk table on/off), a forest plot of the hazard ratios, tumour growth curves (group mean ± SEM
  with the LOCF mean dashed where animals left; inspector: group means, each animal, or both), a waterfall of best
  responses. Finding cards: medians with the log-rank test and HRs, and TGI per day. Methods paragraph and references
  (Kaplan-Meier, Greenwood, Mantel, Cox, Efron, Grambsch-Therneau, ARRIVE 2.0).
- **Checked against.** R's survival package on its bundled lung, veteran and aml data: 49 of 49 printed values agree
  (log-rank, Cox, medians with CIs, the Greenwood table, cox.zph, concordance; `eval/PUBLIC-VALIDATION.md`, section 6).
  Tumour growth and the checks: synthetic studies with known truth and planted problems (`synth_survival.py`,
  `tests/test_survival.py`).
- **Not done.** Competing risks (cumulative incidence, Fine-Gray), left truncation and time-varying covariates,
  interval-censored data; tumour-growth curves other than exponential (Gompertz),
  regrowth delay and cure fraction, mRECIST response categories; growth models with informative dropout (joint
  models); reading REDCap or colony-database exports directly; the TGI and growth parts on a public data set with
  published values.
## 2d. Calcium imaging (time-lapse movies)

`assays/calcium.py`, tools `calcium_load`, `calcium_motion_correct`, `calcium_detect_rois`, `calcium_traces`,
`calcium_events`, `calcium_stimulus`, `calcium_synchrony`, `calcium_summarize`, `calcium_write_table`, and the review
card `review_calcium` (interactive runs). Session `ws.assays["calcium"]`; IDs `calcium/<movie>/...`,
`calcium/sample/<sample>/...`. A folder of movies is detected as "Calcium imaging (time-lapse)"; the calcium tools and a
calcium note reach the model only for such folders. Synthetic movies with planted problems: `synth_calcium.py`.

- **Reading.** The time-series path added to `ihc3d.py` (z-stacks are read exactly as before, and the 3-D reader still
  refuses time series): OME-TIFF and ImageJ hyperstacks with a T axis (TYX, TCYX); ScanImage TIFFs (frame rate from
  `scanFrameRate` or the frame timestamps, channels interleaved; volumetric ScanImage movies are refused); plain
  multi-page TIFFs (pages read as frames, with a finding); an ImageJ stack whose frames were saved as slices with
  `pages_are='frames'`; one file per frame (`<movie>_t0001.tif`, `image00001.tiff`, or a `frame_pattern` regex).
  Uncompressed files are read memory-mapped, others page by page in chunks; `crop`, `frame_range`, `spatial_bin` and
  `temporal_bin` reduce a movie on the way in, and a working copy over ~1.5 GB (float32) is binned automatically, with a
  finding. The frame rate comes from the argument (or the sheet), else the metadata; without one, counts and amplitudes
  are reported but no rates, rise or decay times. Blank frames (dropped frames, a closed shutter) are found, replaced by
  the mean image and left out of the time used for rates.
- **Motion.** Rigid, subpixel phase cross-correlation (`skimage.registration.phase_cross_correlation`, Fourier domain,
  no phase normalization) against a reference averaged over the most stable segment. The frames compared have hot
  pixels removed, the vignetting divided out and the edges tapered, and are band-passed at cell scale, so low-structure
  one-photon frames register on vessels and texture rather than on the fixed frame border or vignetting. A frame with a
  weak correlation peak is registered as the mean of the 5 frames around it; if still weak it keeps its shift only when
  that agrees with its neighbours', else takes theirs and is an artifact frame; when most frames stay weak the movie is
  left uncorrected with `calcium.motion_unreliable` (warn). Strong fixed dust on the lens can still hold a very
  low-contrast movie in place (synthetic tests). Isolated
  failed registrations are replaced by the running median of the shifts; the border displaced by the shifts is left out
  of every ROI. Per-frame shifts are stored. Residual motion: frames whose fine structure (sign of a 1-4 px difference
  of Gaussians) suddenly stops agreeing with the reference's (calcium activity keeps that pattern; z motion and blur do
  not). Piecewise-rigid correction is not implemented.
- **ROIs.** `auto` (default): `cellpose` when cellpose 4 and its weights are on the computer, else `correlation` (an
  info finding says why); the method used is recorded. `cellpose`: Cellpose-SAM (Pachitariu, Rariden & Stringer 2025;
  weights `cpsam_v2`, downloaded once, about 1.2 GB) on a two-channel image of the mean and correlation images,
  rescaled to the stated diameter, cellpose's own thresholds, size filter 0.25-4 x the disk; it finds cells by their
  shape, so silent cells too; on the GPU when there is one (Apple MPS or CUDA). Cellpose is outside the lock (as for
  IHC); a replay of an analysis that used it is refused without it, and a different weights file is a warning.
  `correlation`: the local correlation image (Smith & Häusser 2010) minus its local background,
  seeds above median + 3 robust SD, watershed, each ROI cut at its own half-maximum within 0.75 cell diameters, size
  filter 0.25-2.5 x a disk of the given diameter (12 µm by default). `mean`: the same on the mean image (dye-loaded or
  silent cells). `labels`: a label image (TIFF/PNG/NPY) or an ImageJ ROI set (.roi/.zip: polygons, freehand, traced,
  rectangles, ovals). `grid` and `whole_field` for synchronous cultures. Each ROI is flagged when small, large,
  elongated (also when its seed sits on an elongated structure cut to soma size), irregular, or without a soma in the
  mean image; `remove_rois='flagged'`, a list, or the review card removes them.
- **Traces.** Mean F per ROI minus r x the neuropil ring (2 px outside the ROI to one diameter further, no ROI pixels;
  r = 0.7, a setting); ratio mode for two channels named 340/380 (background = 5th percentile of the field). F0: a
  rolling percentile (10th over 30 s by default, on block-averaged traces) or the mean over a stated baseline period;
  ΔF/F = (F − F0)/F0. Artifact frames (blank, residual motion, failed registration, the field dimmed by > 6 robust SD)
  do not set F0: they are filled in from the good frames on either side for it.
- **Events.** Noise = 1.4826 x MAD of the high-passed trace; events are peaks of the lightly smoothed ΔF/F at least 3
  noise SDs above the median and above the preceding trough, at least 0.2 s wide at half prominence (a transient on the
  decay of another counts as its own event); amplitude, prominence, 10-90% rise, decay half-time and tau (unsmoothed
  trace); per ROI rate (events/min), SNR; % active ROIs per movie. No event may peak within 2 s of an artifact frame.
  Active: the ROI's largest event exceeds the 95th percentile of the largest events of background sites (soma-sized
  disks on a grid away from every ROI, own neuropil ring, analysed the same way), because neuropil alone gives most
  empty sites an event; with fewer than 20 sites or in ratio mode, at least one event, with a finding.
- **Stimuli and synchrony.** Peri-stimulus ΔF/F per ROI; responders by a one-sided Wilcoxon signed-rank test over trials
  with Benjamini-Hochberg FDR across ROIs (6+ trials) or, with fewer trials, a trial-averaged response > 3 SD of the
  baseline; the test text is stored. Mean pairwise ΔF/F correlation (all pairs and pairs ≥ 2 diameters apart); network
  bursts (≥ 50% of ROIs in an event): count, rate, participation, inter-burst interval mean and CV.
- **Replicates.** ROIs are averaged within each movie and movies within each sample (`sample_map`, or the file name
  without its `_fov1` suffix); group tests use `calcium/sample/{sample}/<metric>`. Conditions recorded for ROIs/cells
  are a block finding (cells as replicates); group tests on movies of one sample are a warning.
- **Figures.** Mean and correlation images with ROI outlines (flagged orange, removed red), ΔF/F of example ROIs with
  event peaks, a heatmap of all ROIs with the population activity and bursts, peri-stimulus averages (responders vs
  not, per-ROI heatmap), motion shifts, and event rates per ROI, movie and sample; per-sample values feed the final
  figures (`calcium/figure_data`).
- **Review card.** The ROI image (mean or correlation) with clickable outlines to remove or keep ROIs ("remove the
  flagged ROIs" in one click) and the trace parameters (neuropil r, baseline window and percentile, event threshold,
  minimum width); the harness re-runs every step after ROI detection with the answer. The same card opens on a finished
  analysis with Adjust and makes a new version without the model.
- **Checked against.** Synthetic movies with known truth (`tests/test_calcium.py`): shifts recovered within 0.35 px,
  ROI recall ≥ 0.85 at IoU 0.3, event counts within 25% (median) of the resolvable true transients, decay tau within
  40%, responders ≥ 85% agreement, bursts counted exactly, Fura-2 ratio traces following the planted calcium (median
  r > 0.8), each planted problem found and none where not planted.
  Neurofinder 00.00 (manual ROI annotations): see `eval/PUBLIC-VALIDATION.md`, section 7. With Cellpose-SAM recall
  0.58, precision 0.71 at 5 px (F1 0.64); 59 of 99 annotated cells on the benchmark crop (F1 0.69). Without it
  (`correlation`) F1 0.37.
- **Licences.** cellpose and the Cellpose-SAM weights are BSD-3-Clause (PyPI; Hugging Face `mouseland/cellpose-sam`).
  suite2p (GPL-3) and CaImAn (GPL-2) are not used, so that BenchAnalyst can be distributed under its own
  terms; both are better than this module at dense in vivo two-photon data (non-rigid registration, source separation
  of overlapping cells, deconvolution), and their outputs could be read instead in a later version.
- **Not done.** Piecewise-rigid/non-rigid registration, spike inference/deconvolution, overlapping-ROI demixing (CNMF),
  volumetric (multi-plane) movies, vendor time series (`.nd2`/`.czi`), reading suite2p/CaImAn outputs, tracking ROIs
  across sessions, an automatic neuropil coefficient, a camera dark-level estimate (give `offset`).

## 2e. Multiplex immunoassays (Luminex xMAP / Bio-Plex, MSD, LEGENDplex)

`assays/multiplex.py`, tools `multiplex_load`, `multiplex_analyze`, `multiplex_write_table`, `multiplex_compare_groups`,
`review_multiplex` (session `ws.assays["multiplex"]`; artifact IDs `mplex/<plate>/<analyte>/...` and
`mplex/<analyte>/<sample>/conc` or `/status`). Folder detection labels such a folder "Multiplex immunoassay" from the
file contents (FCS files only when the sheet says LEGENDplex), the start sheet asks multiplex questions, and the agent
gets a multiplex note in its prompt only for such folders.

- **Reading (by content, not extension).** Luminex xPONENT output CSV (DataType blocks Median, Count, Net MFI, Units,
  Standard Expected Concentration as a Location/Sample block or an Analyte: table, Dilution Factor, and xPONENT's own
  Result block kept as the vendor's answer); Bio-Plex Manager exports (.xlsx/.csv: Type B/S#/C#/X#, Well, Description,
  FI, FI - Bkgd, Exp Conc, Obs Conc, Dilution, a bead count column when present; "IL-6 (19)" becomes IL-6, region 19);
  MSD Discovery Workbench exports (.txt/.csv: Sample, Assay, Well, Spot, Concentration, Signal, Calc. Concentration;
  several plates by Plate Name); a long table (well, sample, analyte, MFI, bead count, optional type, expected,
  dilution, plate); LEGENDplex FCS files, one per well, read with the flow module's FlowIO reader: bead groups A/B by
  a Gaussian mixture on log FSC/SSC with a debris component, bead IDs by a mixture on log APC (one component per bead
  ID of the panel, ordered by intensity), reporter (PE) median and event count per bead ID. Standards come from the
  file or from the sheet (`standards_file`, `standards`, or a serial dilution); the sheet's dilution replaces the file's.
- **Analysis per analyte.** Mean blank (or zero-standard) MFI subtracted; 4PL and 5PL weighted 1/y² (y the measured
  MFI); `model='auto'` takes the 5PL only when an extra-sum-of-squares F test favours it (p < 0.05, at least 6 levels)
  and the rule is stored with the fit (`fit/model` provenance) and written in the methods. Each standard is
  back-calculated; the quantifiable range is the longest run of standards with 70-130% recovery and a CV of the
  replicates' back-calculated concentrations ≤ 20% (one failing standard inside a run tolerated, at least 3 needed).
  Samples are interpolated and multiplied by their dilution only inside the range; otherwise `<LLOQ` / `>ULOQ` text
  (e.g. `<4.9`), never extrapolated (the verifier blocks a stored number for an out-of-range sample). Tables: long,
  wide (one row per sample), analytes, standards. `multiplex_compare_groups` runs `compare_groups` per analyte and
  skips refused analytes and analytes with most samples out of range (a test on the in-range values only is biased);
  it adjusts the p-values across analytes (BH by default, Holm option; `stats/mplex_<analyte>/p_adj`). In
  `compare_groups`, `transform` (log, log2, log10, logit) sets the test's scale and returns ratios with CIs, and
  `censored` decides how <LLOQ / >ULOQ samples enter a test (rank by default, half_lloq with a sensitivity check, or
  exclude with a warning; tobit models them as censored, also in paired and repeated designs with a random intercept
  per subject). Mixed models report t-reference p-values (Satterthwaite df by default, Kenward-Roger with
  `df_method='kenward_roger'`) with the z values as p_z.
- **Checks (findings).** `low_bead_count` (wells under `multiplex.min_beads`, default 50 beads per region; Luminex
  practice is often 35-50; "most wells" when the region itself failed), `standards_not_monotonic` (refuses that
  analyte, not the plate), `hook_effect` (the top standards fall more than 10% from the peak: left out, the range ends
  below), `curve_unusable`, `standards_out_of_spec`, `poor_fit`, `high_blank` (blank at or above the lowest standard, or
  more than twice the fitted curve's own zero signal), `high_replicate_cv` (> 20%), `most_out_of_range` (≥ 50% of
  samples), `plate_difference` (curves 2-fold apart at mid-range, or the same sample 1.5-fold apart on two plates),
  `analyte_name_mismatch` (the sheet's names against the file's, Greek letters and species prefixes normalised), and
  `no_bead_counts` when a bead export has none.
- **Review card and figures.** The card shows each analyte's standards (open: outside the rule; cross: hook), fitted
  curve and shaded range, model and rule, counts per status and flags; the scientist unticks analytes or changes a model
  and the analysis is redone; "Adjust" rebuilds it on a finished run. Figures: standard curves per analyte with the
  range shaded, a samples × analytes heatmap (log10 concentration scaled per analyte; `<`/`>` marked, refused analytes
  hatched), and per-analyte group plots with the stored test.
- **Checked against.** Synthetic plates with known truth and planted problems (`synth_multiplex.py`,
  `tests/test_multiplex.py`): the same answer from the xPONENT, Bio-Plex, MSD and long-table writers (within 2%), in-range
  concentrations within 20% of the truth for ≥ 90% of samples of clean analytes, LEGENDplex reporter medians within 3%
  (median) of the simulated ones, and each planted problem found (hook on IL-1b, low beads on IL-10, swapped standards on
  IFN-g refused, high blank on IL-8). Public data (`eval/PUBLIC-VALIDATION.md`, section 8, no model): on 41 real xPONENT
  exports the reader reproduces xPONENT's net MFI and its Result from its own coefficients exactly (except where the
  vendor files are inconsistent), and our own fits agree with xPONENT within 20% for 93.6% of 7,377 samples both
  quantify (Bio-Plex: 502 samples, all within 10%); every sample xPONENT censored is `<LLOQ`/`>ULOQ` here, and our range
  is narrower than xPONENT's (it reports fewer numbers, never more). LEGENDplex bead classification matches beadplexr's
  per-bead MFIs within 10% for 97.9%. MSD only on synthetic files (no public export with answers was found).
- **Samples at several dilutions** are one row per dilution (`S01 (1:40)`): wells are replicates only when they share
  the label and the dilution. Standards out of order are judged above a noise floor (3 blank SDs or 2% of the top
  standard), so the lowest standards of a long series wandering at the background do not refuse an analyte.
- **Not done.** Vendor binary files (xPONENT `.lxb`/LXD, Bio-Plex `.rbx`, MSD `.dat`); per-bead event data from
  Luminex; a LEGENDplex `.wsp`/gating template import; parallelism and dilution-linearity tests across sample
  dilutions; a precision profile beyond the replicate CV; outlier wells are flagged, not proposed for removal.

## 2f. DNA gels: band sizing and genotype calls

`assays/gel.py`, tools `gel_load`, `gel_detect_lanes`, `gel_ladder`, `gel_detect_bands`, `gel_genotype`, `gel_digest`,
`gel_write_table`, `review_gel` (session `ws.assays["gel"]`, artifact IDs `gel/<gel>/lane<k>/band<j>/size_bp`,
`gel/<gel>/lane<k>/genotype` (text), `gel/<gel>/count/<call>`, `gel/<gel>/ladder/lane<k>/rms_pct`,
`gel/sample/<label>/genotype`). Folder detection labels a folder "DNA gel" from the sheet (DNA gel words, sizes in bp, a
DNA ladder named) and file names, before the western-blot rule; the agent gets a gel note and the gel tools only for
such folders. The image handling (reading, polarity, the lane grid, lane profiles, the display image) is the western
blot module's.

- **Reading.** TIFF 8/16-bit (LZW/Deflate through Pillow when imagecodecs is absent), PNG, JPG; dark bands on light
  are inverted. 8-bit and JPEG images are flagged non-quantitative: sizes are unaffected, intensities approximate.
- **Lanes and bands.** Lanes on a regular grid from the column profile, or the sheet's count and labels (a label such
  as NTC or water marks a no-template control). A strip at an image side that is no lane (the tray or cassette edge:
  brighter than the gel over the full height, a sharp inner edge, no bands; or the dark area outside the gel) is left
  out of the lane search and named with its columns (`gel.lanes_border_excluded`; `borders='keep'` turns it off);
  given lane boundaries that lie on such a strip are flagged (`gel.lane_on_border`). Bands: peaks of each lane's rolling-ball-subtracted profile (5x the
  noise, 5% of the typical lane's strongest band, width close to the ladder bands' at that row); a broad peak is
  tested as a doublet (two Gaussians); wells are left out; intensity is the background-subtracted area, with each
  band's share of its lane.
- **Ladders.** Band lists from the vendors' own manuals or pages, with the source in `assays/gel_ladders.json`:
  GeneRuler 1 kb, 1 kb Plus, 100 bp, 100 bp Plus and 50 bp (Thermo); 1 Kb Plus and 100 bp (Invitrogen); 1kb and
  100bp (Promega). NEB's 1 kb, 1 kb Plus, 100 bp and 50 bp ladders and Takara's DL2000 and DL5000 carry the vendors'
  published band lists entered from knowledge (`verified: false`: neb.com refused automated access), and a run that
  uses one says to check the datasheet; NEB's Low Molecular Weight ladder is known by name only, and a run must give
  `sizes_bp` (custom ladders are accepted the same way). A ladder lane the sheet does not name is matched against the
  whole table and the best fit is named (`gel.ladder_assumed`); another that fits about as well but sizes the lane
  differently is reported as `gel.ladder_ambiguous`, which `top_band_bp` settles. A name without a vendor uses the Thermo product of that kind
  and says so (`gel.ladder_assumed`). An ambiguous ladder that neither `top_band_bp` nor a ladder name settles (another
  ladder, or the same ladder shifted by a band or more, fits about as well) gets no single size: each band is sized
  under every reading (up to four, `size_bp_candidate_<A|B|...>`, columns `size_bp_A`...), a genotype is called only
  where every reading gives the same call (otherwise "withheld (ladder ambiguous)"), digests are refused, and
  `gel.ladder_ambiguous` blocks; an interactive analysis asks the scientist which reading is right and refits with
  that top band. From the tools, a ladder name, `sizes_bp` or `top_band_bp` must be recorded in the data folder's
  text (sheet, notes, metadata, file names) or come with `ladder_source` (where the analyst got it); otherwise
  `gel.ladder_unsourced` blocks. An unnamed ladder is not sized from its best fit alone (`gel.ladder_assumed`
  blocks). Either way sizes are withheld as for an ambiguous ladder (one size per candidate reading), and an
  interactive analysis asks which ladder was loaded. A module or API caller opts into best-fit sizing with
  `ladder="best_fit"`.
- **Matching and fit.** Observed peaks are aligned with the ladder's sizes by an order-preserving matching that
  tolerates missing bands and extra peaks, penalises ladder bands skipped inside the matched run, extends past the
  ends along the local curve, and reads several ladder lanes against the best-matched one (a lane that does not line
  up is dropped: `gel.ladder_lanes_disagree`). The fit of log10(bp) against migration is local (PCHIP by default;
  Elder-Southern local reciprocal; piecewise log-linear), a global log-linear fit is the check, and leave-one-out
  errors of the ladder bands are the residuals. With two or more ladder lanes each lane's rows are interpolated
  between them (smile/tilt correction).
- **Sizing.** Each band's size with an uncertainty (half the bracketing ladder bands' leave-one-out RMS, at least 1%,
  with half a pixel of position); bands beyond the ladder are `>max` / `<min`, never extrapolated.
- **Calls.** Expected band sizes per allele from the sheet; tolerance 10% by default (setting `gel.tolerance_pct`);
  bands below `primer_dimer_max_bp` (100) never count. A no-template control with a band or a wrong positive control
  makes every call on the gel unreliable (block). Het lanes report the molar allele ratio. Digests: expected fragments
  per lane; extra bands the size of two fragments or the uncut plasmid are a partial digest.
- **Review.** The annotated gel with every lane's call; the scientist accepts or corrects calls and excludes lanes;
  corrections are recorded (status "corrected in review", the automated call kept) and replayed in new versions
  (Adjust, regate). Figures: the annotated gel, the ladder fit with its residuals, a genotype table.
- **Genotype ratios** (`ratio_test`, any assay): counts against expected ratios (1:2:1, 3:1, {category: weight}):
  chi-square when every expected count is at least 5, else the exact multinomial (binomial) test; each category's
  proportion with Wilson and Goodman simultaneous CIs and the adjusted residual (`stats/ratio/<name>/...`). Counts
  come from stored results (e.g. `gel/<gel>/count/<call>`), a table column or stored calls; typed counts are refused
  unless the sheet writes them.
- **Checked against.** Synthetic gels with known truth (`synth_gel.py`, `tests/test_gel.py`: every planted problem
  found, sizes within 3%, calls exact) and 15 public GelGenie gels (`eval/PUBLIC-VALIDATION.md`, section 9). No public
  genotyping gel with stated genotypes and an identified ladder was found, so genotype calls are validated on
  synthetic gels only.
- **Not done.** Lane boxes are vertical (tilted lanes are flagged, not straightened); no expected sizes from a
  sequence (give the fragments); no absolute DNA amounts from ladder band masses; NEB sizes re-read from the vendor; Bio-Rad `.scn`.

## 2g. Bulk RNA-seq and proteomics

`assays/bulkrna.py` and `assays/proteomics.py` share the differential-analysis core `assays/omics_de.py` (scRNA's
pseudobulk tests were moved there unchanged and are imported back: its numbers are identical). Tools `bulk_load`,
`bulk_qc`, `bulk_filter`, `bulk_normalize`, `bulk_de`, `bulk_genesets`, `bulk_write_table` (artifacts `bulk/...`) and
`prot_load`, `prot_filter`, `prot_process`, `prot_qc`, `prot_missingness`, `prot_impute`, `prot_de`, `prot_genesets`,
`prot_write_table` (`prot/...`; `tested_only=true` writes only the tested groups of a DE table, which also carries
every gene name of a group in `genes`; a table without gene names takes them from another protein table of the same
search, such as the DIA-NN pg_matrix, with `prot_load genes_from=` or automatically); `review_omics` in interactive runs. The tools and a prompt note are offered only for
folders that hold count tables or protein-search output (other runs keep their prompt).

- **Named genes and technical repeats (round 6).** `bulk_lookup` / `prot_lookup` return the stored DE row of named
  genes or proteins (by symbol, Ensembl or UniProt ID, or an HGNC alias / previous symbol from the bundled
  `assays/gene_aliases_hgnc.tsv.gz`), or why there is none (removed by the expression filter with its numbers, by
  prot_filter with the reason, too few observed values, not found), and can write them to a CSV (`omics_lookup.py`).
  `bulk_load` / `prot_load replicate_of=` (a sheet column naming each run's biological sample) sum technical
  libraries (DESeq2 collapseReplicates) or average technical injections on the log2 scale, with the methods text
  saying so; without it, run names or sheet columns that look like technical repeats give
  `*.technical_replicates_possible` (`omics_reps.py`). The DE result says how `block` and `covariates` entered
  (`design_terms`: both are additive fixed effects; block is always a factor, a numeric covariate one slope), and
  findings flag a pairing given as a numeric covariate (warn), a pairing field left out, and blocks seen in one group
  only (info; `omics_design.py`).

- **Reading (by content, `assays/omics_detect.py`).** featureCounts (comment line, Chr/Start/End/Strand/Length kept;
  samples from the BAM names), STAR ReadsPerGene (strand rule: the larger of columns 3/4 holds >= 90% of the reads ->
  that column; <= 60% -> column 2; between -> column 2 and `bulkrna.strandedness_ambiguous`), Salmon/kallisto estimated
  counts (NumReads/est_counts, never TPM) summed to genes with a tx2gene from a GTF, a GFF3 or a two-column table
  (versions stripped when the index and the annotation differ; GENCODE names carry their gene), RSEM expected counts,
  nf-core merged gene tables (a `gene_tpm` table is refused), generic matrices. Proteomics: MaxQuant (LFQ intensity by
  default, Intensity, iBAQ, TMT reporter intensities per plex; Reverse/Potential contaminant/site flags; zeros are
  missing), DIA-NN (precursors at q <= 0.01, PG.MaxLFQ, peptides from stripped sequences), FragPipe (MaxLFQ Intensity,
  else Intensity), Spectronaut (long or wide PG.Quantity, "Filtered" is missing), generic matrices.
- **Design and tests.** The design comes from the sample sheet and the recorded conditions: cell-means coding of the
  main factor, covariates (batch) and a blocking factor (pairs, donors) as fixed effects; contrasts "B - A", lists or
  all pairs; a control-like group is the reference. A rank-deficient design (batch = condition) is refused, a nearly
  confounded one is reported with its variance inflation (>= 1.8x), groups with fewer than 3 samples are not tested.
  Bulk default: **edgeR quasi-likelihood** for groups of 4 or fewer (estimateDisp trend, glmQLFit legacy with robust
  squeezeVar, QL F-tests; agrees with edgeR 4.10 to identical FDR < 0.05 calls on simulated counts,
  `eval/recent_papers/edger_ql_check/`), **limma-voom** for larger groups (precision weights for the count
  mean-variance trend and unequal libraries; any design; fast); count tables from different genomes or disjoint gene
  sets are split into batches and analysed separately (`bulkrna.disjoint_gene_sets`); options limma-trend (log-CPM, prior count 3) and the NB GLM (Cox-Reid
  dispersions shrunk toward a parametric trend as in DESeq2, Wald tests, Cook's distances with a robust dispersion,
  independent filtering of the adjusted p-values). Proteomics: limma-trend on log2 intensities, per-protein residual df
  without imputation (>= 2 observed values per compared group). BH FDR, log2 FC with 95% CIs; optional normal-prior
  LFC shrinkage (DESeq2's pre-1.16 betaPrior variance rule; not apeglm). QC outliers are left out one at a time to see
  whether they drive the result.
- **Gene sets.** ORA (hypergeometric against the genes tested) and pre-ranked GSEA (weighted running sum, 1000
  gene-set permutations, NES, BH) against GMT files in the data folder. No collection is bundled (KEGG's licence does
  not allow it); MSigDB (CC BY 4.0 for most collections), GO (CC BY 4.0) and Reactome GMTs are downloaded by the lab
  (see `assays/genesets.py`). A poor identifier match is a finding.
- **Review card** (`desktop/ui/omics_cards.js`): the samples with group, covariates, library size or identifications,
  median correlation, outlier flag and the sex check, a PCA, the contrasts with their numbers of hits, covariates and
  method; ticking a sample excludes it and the test is rerun. "Adjust" on a finished analysis rebuilds the card and
  makes a new version without the model.
- **Figures** (`figures_omics.py`): volcano (top hits named; inspector detail "Named hits") and MA per contrast, PCA
  with % variance, the sample correlation heatmap, a z-scored heatmap of the top genes/proteins, per-gene group plots,
  the GSEA running-score plot. Results cards: one per contrast, every number cited.
- **Checked against.** Synthetic data with planted problems (`synth_bulkrna.py`, `synth_proteomics.py`;
  `tests/test_bulkrna.py`, `tests/test_proteomics.py`, `tests/test_omics_de.py`), and public data
  (`eval/PUBLIC-VALIDATION.md`, sections 10 and 11): RNAseq123 (GSE63310) reproduces limma 4.0 / edgeR 5.0 exactly
  (genes kept by filterByExpr, TMM factors, every decideTests count of three contrasts with eBayes and treat); on
  pasilla the NB GLM calls 1,171 genes at padj < 0.1 where DESeq2 1.54 calls 1,069 (same size factors and fold
  changes; our dispersions are lower for low-count genes); on three human/yeast/E. coli benchmarks (MaxQuant/MaxDIA
  SCIEX and timsTOF, DIA-NN Exploris) the median log2 ratios are within 0.04-0.08 of the mixing ratios in the MaxQuant
  tables (the DIA-NN table itself compresses them), and 1.1-1.2% of the constant human proteins are called with a 0.5
  log2 fold-change cut-off (6.8-23% on FDR alone, with technical replicates).
- **Not done.** Alignment/quantification (stays on the server), tximport length offsets (estimated counts are summed),
  duplicateCorrelation random effects (blocks are fixed effects), edgeR 4's non-legacy QL fit, apeglm/ashr shrinkage,
  peptide-level proteomics models (MSstats, msqrob2), PTM site tables, DIA-NN/MaxQuant evidence-level re-quantification.

## 3. What the scientist can adjust (in the browser)

**The hands-on tools (Analysis screen; no AI needed)**
- Flow, the gate workbench (`adjust.js` full-window layout, `gatedraw.js`): the gate large and editable; every sample
  as a small plot with the gate as it would be applied and its % (estimated while dragging, exact from a dry run);
  the gate's cells (orange) among the parent's on other channel pairs; draw a new gate (rectangle, polygon, ellipse,
  quadrant as four gates, 1-D range) inside any population and add it with its % of the parent. A finished analysis
  gets a new version (change kind `add_gate`, placed before the first metric, test or table); one built by hand gets
  a step. Rectangles and ellipses keep their shape when moved; one cut of a range gate moves alone.
- qPCR, the well table (`qpcrtable.js`, `web_qpcr.py`): every well's sample, target, task, quantity and Ct, or left
  out; table or plate; paste from Excel; set a field for selected wells; reference genes, calibrator, method,
  efficiencies; fold changes from a dry run after each edit; the well furthest from the median of a replicate set
  with SD > 0.3 Ct is flagged. Recorded as `qpcr_load(overrides=...)`, each edit listed in a finding.
- Single cell, the notebook (`notebook.js`, `web_notebook.py`, `kernel.py`): the recorded steps as Python cells (they
  redo the analysis exactly), `adata`, plots to start from; CodeMirror cells, Run all, Stop, Restart; outputs,
  tables and figures under each cell; saved as `notebooks/analysis.ipynb`; Use labels gives each cluster its cells'
  majority label from a column of `adata.obs` (refused if the notebook reclustered).
- Custom steps: written by hand in an analysis built by hand (editor, inputs, Try it in the sandbox) and recorded as
  written by the scientist; an AI-written step's code edited into a new version (change kind `custom_code`).

**During an analysis**
- Answer the agent's questions when the sheet is unclear.
- Tell the agent something while it works ("t1 is the control", "exclude s3"): it reads the message before its next
  step, and the report and the experiment log list it.
- Gates (flow): drag each sample's cut on its density plot (live % of parent), type values, move all samples
  together; for 2-D gates drag the polygon's corners on a scatter plot of the parent (add or remove corners, one
  sample or all), with % of parent estimated live; rename populations; approve or reject with a comment.
- Cell-type labels (scRNA): rename or merge clusters, with each cluster's top markers shown (and, on a finished
  analysis, the scRNA working board below).
- Plate reader: a heat map of each plate (click wells to exclude; proposed outliers marked), each curve with both
  IC50s, fixed top/bottom/Hill per compound, relative or absolute IC50, the standard-curve model.
- qPCR: replicate sets with proposed outliers (click wells to exclude), melt curves, the reference-gene stability
  ranking (choose the genes), the control group, the method and efficiencies; fold changes shown.
- Cells (IF/IHC): drag each marker's positivity threshold on the per-cell histogram (or set it per sample), example
  images with outlines, exclude images, flat-field correction on or off.
- Western blot: drag lane edges and band boxes on the blot image, exclude lanes, change the background.
- DNA gels: accept or correct each lane's genotype call on the annotated gel, exclude lanes.

**After an analysis**
- Adjust gates / Adjust: the same review cards on a finished analysis of any assay; a new version is computed
  without the model, keeping the earlier review decisions.
- scRNA-seq working board (added 2026-12-02, `scrnaboard.py`, `desktop/ui/scrnaboard.js`): the UMAP coloured by cell
  type, cluster, sample, a sample field (condition, donor, ...), a QC metric or any gene (search by name); a dot plot of
  the chosen genes by cell type, cluster or sample; resolution, neighbours, PCs and highly variable genes with a
  preview of the clusters they give (each with the cell types its cells have now as the proposed label and the
  reference's suggestion), labels renamed or merged at the current or the new clustering, QC thresholds dragged on
  the genes / counts / mitochondrial-% histograms with the cells kept per sample and per cell type. "Show the effect"
  is a dry run of the report's numbers; Apply makes a new version without the model (a renamed type's DE and the
  report's citations follow the name; after a QC change each new cluster takes the type most of its cells had). The
  board rebuilds the analysis on its files and refuses when this computer would cluster differently (Leiden with
  igraph where it ran, Louvain here). Checked on five real-model runs of confirmatory round 2 (CELLxGENE data from
  published papers, `eval/scrna_board_realruns.py`): 15 new versions (new resolution with labels, stricter QC,
  rename), all finished; every preview equal to the new version.
- Public data and paper reproduction (added 2026-12-03; section 4b).
- Revise: describe a change in words; the agent redoes the analysis with it.
- Save as workflow: re-apply to new data (guided by the agent, or flow replay without the model), changing any
  recorded threshold or parameter first.
- Final figures: palette (colorblind, default, muted, grayscale), error bars (SD, SEM, 95% CI), points on/off, size
  (single 85 mm, 1.5 columns 114 mm, double 174 mm, or a custom width), font size, significance brackets (significant
  pairs, all tested pairs, none) with p-values or stars, grouping field, group order (default: the test's order),
  each panel's title and y-axis label, which panels to include; one lettered figure from the panels.
- Project figure: choose panels from several analyses of a project, in order, for one lettered figure saved next to
  the data.
- Edit the experiment sheet, correct the detected assay, add notes to the experiment log.

**Settings (92; lab, experiment or run level; a pinned value is used whatever the model chooses, and the report says
so)**

| assay | settings |
| --- | --- |
| Flow | arcsinh cofactor; apply the file's spillover matrix; confirm gates with me |
| scRNA-seq | minimum/maximum genes, maximum mitochondrial %, remove doublets, highly variable genes, principal components, clustering resolution, neighbours, batch column; confirm labels with me |
| IHC / IF | pixel size, segmentation method, nucleus diameter, positive threshold; channel names, camera bit depth, cell ring width, fluorescence background, colocalization background, marker threshold, colocalization threshold, colocalization per cell; flat-field correction, translocation background; confirm thresholds with me |
| ELISA | units, sample dilution |
| Plate reader | reader saturation value, dose units, dose-response plateaus, IC50 definition, fixed Hill/top/bottom, shared parameters, outlier screen, standard-curve model and weighting, LLOQ rule, protein units, lysate dilution, kinetic scale and window; confirm with me |
| Western blot | lanes per blot, lane width, background method, rolling-ball radius, border width and sides, imaging (film/digital), saturation limit; confirm with me |
| Calcium imaging | frame rate, cell diameter, neuropil coefficient, baseline window and percentile, event threshold; confirm ROIs with me |
| qPCR | method (auto/Livak/Pfaffl/qbase), reference genes, replicate SD limit, melt peak limit and Tm tolerance, geNorm V cutoff, LOQ precision; confirm with me |
| Bulk RNA-seq | DE method (voom, trend, NB GLM), normalization (TMM, median of ratios); confirm the design with me |
| Proteomics | imputation (none, down-shift, kNN), normalization (auto, median, none), one-peptide groups (flag, filter), minimum valid values per group; confirm the design with me |
| DNA gels | band size tolerance, primer-dimer cutoff; confirm calls with me |
| Survival / tumour growth | tumour volume formula, body-weight loss limit; confirm event coding and endpoints with me |
| Agent | ask me when unclear, step limit, temperature |

## 4. Publication output

- **Final figures** (per analysis):
  - method panels: gating strategy with final cuts (2-D gates as a density plot with the polygon), ELISA standard curve
    with the quantifiable range, dose-response curves with stored fits (out-of-range IC50 not drawn as a fit);
  - scRNA panels: UMAP by cell type, a marker dot plot, composition;
  - results by group: samples, mean, error bar, and the stored test with brackets for two groups or Tukey pairs.
    They cover flow metrics, concentrations, densities, % positive, colocalization, fold changes, blot ratios,
    protein and reporter folds.
  - Labels are readable by default ("CD4 (% of live)"); panels are drawn at the journal width.
  - Formats: SVG, PDF and PNG (300 dpi), with text editable in SVG/PDF.
  - Each panel has a legend written from the stored numbers (n per group, test, p, brackets, exclusions); LEGENDS.md;
    all as one zip.
- **Composite figures**: the panels of an analysis, or chosen panels of several analyses in a project, lettered A,
  B, C… on one page (SVG and PDF vector, PNG 300 dpi). Each panel is redrawn at the column width so text prints at its
  size, with one combined legend.
- **Methods**: a paragraph per assay from the recorded steps with every parameter used, the review decisions, the
  pinned settings, the model, software versions and references (FlowKit, Scanpy, Scrublet, Leiden, ComBat, limma,
  scikit-image, color deconvolution, Cellpose, StarDist, Livak, Pfaffl, Vandesompele, Manders, Costes).
- **Experiment log** (LOG.md) and **reproduce.py** for a methods supplement.

## 4b. Public data and reproducing a paper

- **Connectors** (`benchanalyst/connectors/`, the Public data page, `benchanalyst db search|show|fetch`): papers from
  Europe PMC (with open-access full text cut into sections), PubMed, Crossref, bioRxiv/medRxiv; data from GEO,
  CELLxGENE Discover, ArrayExpress, the BioImage Archive, ENA, PRIDE, the Single Cell Expression Atlas, the Human Cell
  Atlas Data Portal, Zenodo, Figshare and IDR; ImmPort studies are shown (their downloads need an ImmPort login);
  FlowRepository is named but not reached (its HTTPS certificate had expired on 2026-12-03 and its API needs a key).
  A fetched dataset becomes an experiment in the library (`<home>/public-data/<db>_<accession>/`) with SOURCE.json:
  the database, accession, paper, licence and every file's URL, size and checksums. Only search words and accession
  numbers are sent, as GET requests to an allowlist of public hosts; Settings or `BENCHANALYST_OFFLINE=1` switch it off.
- **Reproducing a paper** (`reproduce.py`, `paper_methods.py`, "Reproduce a paper" on the Public data page,
  `benchanalyst reproduce DOI --dataset DB:ACC`): from a DOI, PMID or link, BenchAnalyst reads the open-access methods
  for the scRNA parameters (QC thresholds, highly variable genes, PCs, resolution, neighbours, doublets), each with the
  sentence and section it came from, preferring the scRNA processing sections over sub-analyses (snATAC, spatial,
  another species, sub-clustering); lists the methods the paper names and which BenchAnalyst does differently
  (Harmony, SCTransform, Louvain, scDblFinder, ...); finds the data the paper points to (its data-availability text,
  Europe PMC's text mining, CELLxGENE collections with its DOI); and, after the scientist checks or edits the values,
  fetches the data and runs the analysis with them: the paper pipeline (the steps in order, no model) or the agent
  with the values pinned. The run's Results then compare it with the paper: every parameter (paper vs used), the
  authors' own cell types (ARI; each published type's share of cells, published vs reproduced, with what its cells
  were called) and the counts the paper reports (REPRODUCTION.md in the run folder).
- **Example** (Kuppe et al. 2022, Nature, doi:10.1038/s41586-022-05060-x; the ischemic-zone snRNA dataset of its
  CELLxGENE collection, 19,722 nuclei, 3 donors): six parameters read from its "snRNA-seq data processing" methods
  (300 genes, 500 UMIs, 5% mitochondrial, doublets removed, 3,000 variable genes, 30 PCs), all used as stated; Louvain
  and scDblFinder named as done differently. ARI 0.91 with the authors' labels; myeloid 38.4% vs 38.2%, endothelial
  20.6 vs 20.6, fibroblast 19.4 vs 20.1, lymphoid 4.2 vs 4.2. But the authors' cardiomyocytes were called adipocyte or
  smooth muscle cell by BenchAnalyst's marker reference (13.5% vs 9.2%), and their cycling cells were split between
  other types: a weakness of the reference for heart nuclei that the reproduction shows.
- **Limits**: parameter reading is rule-based and implemented for scRNA-seq only (other assays: the data and counts
  are listed, parameters are set by hand); values a paper gives only in a supplement, a figure or code are not read;
  non-open-access papers give the abstract only; whole-study counts are listed but not compared when the dataset is a
  subset; the comparison bands (ARI >= 0.7 close, 0.4-0.7 partly) are descriptive, not a test.

## 5. Not supported yet

- Flow: computing a spillover matrix from single-stain controls (the files' own matrix is applied); spreading
  estimates; an "auto" 2-D gate (the model places polygons from a numeric scatter summary; it does not see the plot);
  FlowSOM/UMAP for high-dimensional panels; FCS from spectral cytometers with unmixing; reliable rare populations
  (< 1%: the boundary test found ~0 F1).
- scRNA-seq: CellTypist/scVI reference annotation; multi-sample integration beyond ComBat; trajectory, velocity;
  spatial transcriptomics.
- Plate reader: GR50/GI50 (need a time-zero plate); Bradford and kinetic rates not checked on public data; the review
  card does not show kinetic plates.
- Images: reference/dark-frame flat fields (only estimated from the images); an expression filter for translocation;
  whole-slide images and tiling; time series other than calcium-imaging movies (section 2d; z-stacks: section 2b); membrane/cytoplasm segmentation (cells are
  expanded nuclei); spectral unmixing; region annotation (cortical layers come from file names).
- Western blot: tilted lanes (boxes are axis-aligned); stacked multi-page images; linearizing film (it is flagged).
- qPCR: per-dye curves on multiplexed CFX wells; RDML files with N0 values only; per-sample CIs ignore covariance.
- Old .xls workbooks need xlrd (.xlsx is read); group tests on reporter folds.
- Other assays: Seahorse, behaviour, histology scoring by eye (survival and tumour growth: section 2c, with what
  it does not do yet; bulk RNA-seq and proteomics: section 2g).
- Figures: journal-specific style files (fonts, exact panel heights), brackets for pairs the scientist picks that
  were not tested, editing a panel's data range by hand, arranging panels freely (composites are a grid).
- Interaction: a reply from the agent to a steering message is in its next step, not a chat thread; undo of a review
  decision within a run (make a new version instead).
- Projects: remote servers over SSH/SFTP (shares must be mounted), multi-user permissions, notifications.
- Deployment: no installer for the Python environment; the desktop app needs a built venv.

## 6. Caveats

- **Evaluated vs built.** The held-out evaluation (eval-v1.1) covers flow, ELISA, scRNA, SEA-AD IHC, rare populations,
  the planted set, ablations, lab chat, sandbox, Biomni and Claude Code. Its result: the tools clearly beat the same
  model in plain Python on flow and ELISA, but not on scRNA and IHC, and both fail rare populations.
- **v1.2 fixes** (scRNA label checks, IHC hematoxylin segmentation, swapped-stain handling, output check) were made
  after seeing held-out results; they are checked on development data only. A fair measurement needs data no system
  has seen.
- **Public real data** (run without the model, `eval/PUBLIC-VALIDATION.md`): qPCR matches Livak 2001 and Yuan 2006
  within 0.7%; plate-reader IC50s on GDSC2 raw plates r = 0.94 (log10, both in range), 73% within 2-fold, 200 of 207
  "above max dose" calls agree; western blot band signals r = 0.998-0.9997 against the authors' Image Studio values;
  immunofluorescence (BBBC013 translocation) ranks wells correctly but reaches Z' 0.64 against the published 0.91.
  Second round (standard methods): absolute IC50 vs GDSC r = 0.975 (85% within 2-fold); dual-luciferase readthrough
  within 0.05% and a BCA curve within 0.04% of the authors'; geNorm ranking identical to Vandesompele 2002 in 5/5
  tissues, NormFinder within 5e-8 of NormqPCR, StepOne efficiency 93.910 vs 93.912%; Image Studio's background
  reproduced exactly and REVERT total-protein normalization within 2.7-5.6%; BBBC013 with the nuclear/cytoplasmic
  ratio Z' 0.69/0.74/0.61 (published 0.91/0.94/0.90), and flat-field correction was not the cause of the gap;
  colocalization Pearson within 0.015 of the truth on the CBS benchmark.
  Bulk RNA-seq and proteomics (2026-12-02, sections 10-11): RNAseq123 identical to limma/edgeR; pasilla NB GLM about
  10% more calls than DESeq2; mixed-proteome ratios within 0.04-0.08 in the MaxQuant tables. Neither assay has been
  run with a real model yet (scripted stand-in only).
- **Four new assays** (qPCR, plate reader, western blot, immunofluorescence), the review cards, revisions, projects,
  detection, compensation and 2-D gates, steering and final figures are tested on synthetic data with a scripted
  stand-in for the model (221 tests and a browser walk-through, including every review card). The four new assays were
  then run with the real model (Qwen3.6 NVFP4) on 2026-11-25: their synthetic development tasks in batch and interactive
  mode, rounds 1-3 (`eval/results/2026-11-25-newassays-realmodel*`; the interactive runs answered each review card with
  "approve", so no adjustment by a scientist was made with the real model, and the translocation runs never called
  `review_cells`), and seven public datasets in batch mode (`eval/PUBLIC-AGENT.md`). Module-only public-data validation
  is in `eval/PUBLIC-VALIDATION.md`.
- **Statistics** are as good as the sheet's design: replicates must be animals/donors/wells/blots; the tools refuse
  cells and lanes as replicates but cannot know a mislabelled sample sheet.
- **Figures** show stored numbers exactly. Default labels are rewritten from the IDs ("CD4 (% of live)") and should
  still be read before publishing; the palette is for up to 8 groups (scRNA types beyond that use an extended set).
  Composite PNGs are raster; use the SVG or PDF for print.
- **Model differences** matter: on the same tools, results and speed differ by model (section 1); Qwen3.8-27B is 5-10x
  slower per analysis on one GPU.
- **Detection** of the assay is advice with a confidence; a grey image without a sheet is a guess.

## 7. Plan to the complete version (deadline: poster Dec 7, blog and PR Dec 8)

The open items, with where to work and when each is done, are in `TODO.md` (2026-12-03).

| when | what | done when |
| --- | --- | --- |
| next GPU day | Serve Qwen3.6 (recommended) on a 32 GB Blackwell GPU; run the four new assays and the interactive features with the real model on their synthetic development tasks; fix what breaks | each assay finishes 3/3 runs with correct outputs; review card, regate, revise and final figures work with real runs |
| +1-2 days | v1.2 on unseen data (prepared 2026-11-23: 4 CELLxGENE sets, 6 SEA-AD donors, `eval/HELDOUT-v1.2.md`), with eval-v1.1 on the same data as a reference arm | numbers reported next to v1.1, never replacing it |
| +1 day | Real lab-style data for the new assays (public: a published western blot with source data, an ImmPort or GEO qPCR set, a public dose-response plate, an IF image set) | one real run per assay, results compared with the published values |
| done 2026-11-23 (no GPU) | Figures (UMAP, dot plot, brackets, composites, journal widths, labels); compensation and 2-D gates with the browser editor; Excel input; steering a running agent; tests and browser walk-through | with the real model: a composite Figure 1 for the poster built in the app; a compensated panel gated in 2-D; a steering message that changes a run |
| Dec 1-6 | Write-up (results with the losses stated), poster, live demo with cached runs as fallback, user guide | poster and demo ready |
| Dec 7-8 | Blog post, repository PR | submitted |
