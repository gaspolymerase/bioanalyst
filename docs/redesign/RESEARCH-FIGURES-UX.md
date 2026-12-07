# Research: figures and UX for the BenchAnalyst redesign

Prepared 2026-11-30 to ground §3.5 (Figures), §3.2 (Labeling) and §6 (Settings) of `REDESIGN.md`.

**How sure each claim is.** Every claim has a source next to it.
- *(read)*: I read the primary page or PDF itself.
- *(snippet)*: the official page blocks automated fetching (cell.com and science.org return 403), so the value comes from that page's text as a search engine indexed it, or from the journal's own linked PDFs. Check these by hand before you encode them.
- *(3rd-party)*: a secondary source.

---

## 0. The 15 findings that matter most

1. **The app's presets are Cell Press numbers.** `figures.py` uses `JOURNAL_WIDTHS` 85/114/174 mm, a default of 8 pt and `MIN_PT` 6. Nature's are different:
   - widths 89 / 120–136 / 183 mm;
   - text 5–7 pt, so the app's 8 pt default is **over Nature's maximum**;
   - panel labels 8 pt, bold, lowercase.

   Science and Science Advances differ again: capital labels at 9–10 pt and lines ≥ 0.28 pt. The preset must therefore be per journal, not one size for all (§1.1).
2. **Nature now asks for specific flow plots.** Its reporting summary *(read)* requires:
   - contour plots with outliers, or pseudocolor plots;
   - axis labels that read "marker-fluorochrome" (e.g. CD4-FITC);
   - **tick numbers only on the bottom-left plot of a group**;
   - a number of cells or % in each gate;
   - a gating-strategy figure in the SI.

   This is a ready-made spec for the flow "gating strategy" panel (§2.1).
3. **Show every point, define every error bar, give the exact n, and name the test** (§1.2).
   - Springer Nature: "for n<5 … plot individual data points" *(read)*.
   - JBC: "simple bar graphs to report mean±SEM are not generally permitted" *(snippet)*.
   - Cell Reports: error bars and asterisks are defined in the legend, with the test named *(read)*.
4. **Per-cell imaging data needs SuperPlots.** Colour each cell by its biological replicate, overlay the replicate means, and **run the statistics on the replicate means (n = 3, not n = 300)**.
5. **Western blots** need:
   - at least one MW marker on each cropped blot;
   - the loading control on the same blot;
   - uncropped scans in the SI, now mandatory at Nature and PLOS;
   - quantification as dots, normalised to total protein (JBC's preference).
6. **IF/IHC images** follow the Nature Methods checklist (Schmied et al. 2023):
   - a scale bar, never a magnification statement;
   - channel names written in their own colour;
   - **each channel in its own greyscale panel**, then a colour-blind-safe merge;
   - an inset whose position is marked;
   - a calibration bar for any pseudocolour LUT.
7. **qPCR**: give ΔΔCq fold change on a **log2 axis** with the biological replicates as points. MIQE 2.0 (2025) also says:
   - correct for efficiency;
   - do not run tests on raw Cq;
   - report the reference genes.
8. **ELISA standard curve**: OD against log10 concentration, fitted with a 4PL (variable slope). Shade the LLOQ/ULOQ and show back-calculated recovery (80–120%). Plot samples **as concentrations**, never as OD.
9. **scRNA-seq plotting conventions:**
   - UMAP labelled on the data, without tick numbers;
   - dot plot where size is the fraction of cells expressing and colour is mean expression;
   - composition as stacked bars **per sample** (not pooled cells).

   Make the "don't read distances on UMAP" caveat visible.
10. **The default palette should stay Okabe–Ito.** Add Tol *bright*, *muted* and *high-contrast*, and use viridis or cividis for continuous data only. The app's current `"muted"` palette is seaborn's "deep", which is not a tested CVD-safe set: replace it with Tol muted (exact hex values in §3.3).
11. **Flow UX to borrow from FlowJo:**
    - one gating tree that every sample in a group shares, with per-sample overrides shown in **bold**;
    - a breadcrumb path above each plot, with ↑ (parent) and ←/→ (previous/next sample);
    - backgating as a toggle;
    - a "prototype tile × samples" batch layout.
12. **Inspector: docked, resizable side panels, not floating ones.** Figma tried floating panels in the UI3 beta and reverted them because they were cramped and slower ("Speed is a feature"). Also from Figma:
    - visible noun labels;
    - checkboxes for yes/no settings;
    - controls for non-default states that appear inline only when used.

    Prism 10's Graph Inspector shows the same live-update, five-tab pattern.
13. **Chart editor flow: data → check → visualise → export, as four explicit steps** (Datawrapper). Inside "visualise", use the tabs *Chart type / Refine / Annotate / Layout*, and let the user resize the artboard by dragging its corner.
14. **Labeling table conventions** (from Airtable, Sheets and FlowJo):
    - a fill handle that stays inside its group;
    - "fill with AI" started by selecting empty cells;
    - "only fill if empty" as the default;
    - new categorical options suggested, not invented silently.
15. **"Match this style" is feasible for style tokens, not for typography.** Use a hybrid:
    - the VLM returns structured JSON (chart type, legend position, points shown, label case);
    - classical image analysis returns the numbers (palette by k-means in CIELAB snapped to known palettes, aspect ratio, spines and grid).

    Colour is a VLM's weakest axis: GPT-4o scores 64.9 F1 on colour in ChartMimic, against 86.7 on layout. Font family and point size cannot be recovered reliably (§6).

---

## 1. Top-journal figure specifications

### 1.1 Dimensions, type and lines

| | **Nature** | **Cell Press** (2-column journals: Cell, Immunity, Cell Reports…) | **Science** (magazine) | **Science Advances** (Science family, revision guide 2026) | **PLOS ONE** |
|---|---|---|---|---|---|
| Single column | **89 mm** | **85 mm** | 5.7 cm (current page) / 5.5 cm (2022 guide) | **9 cm** (21p3) | min 6.68 cm (789 px at 300 dpi) |
| 1.5 column | 120–136 mm | 114 mm | 12.1 cm / 12.0 cm ("2 col") | ≤ 14.4 cm for any width between 1 and 2 columns | ≤ 13.2 cm to align with the PDF text column |
| Full width | **183 mm** | **174 mm** | 18.4 cm / 18.3 cm ("3 col") | **18.4 cm** (43p6) | max 19.05 cm (2250 px) |
| Max height | page 247 mm; figure ≤ 170 mm to leave room for the legend | the figure must fit on one 8.5 × 11 in page | — | page 22.75 cm; **19.9 cm recommended** so the legend fits | 22.23 cm (2625 px) |
| Font | Helvetica or Arial, the same in every figure; Courier for sequences | Arial (Avenir at Matter/Chem) | Helvetica (2022 guide) | **Myriad** (or another sans serif) | Arial, Times or Symbol only |
| Text size | **5–7 pt** (7 pt maximum) | ~6–8 pt | axis 6–9 pt, minimum 5 pt (2022 guide) | **8 pt default, 6 pt minimum**; symbols 5–8 pt | 8–12 pt |
| Panel labels | **8 pt bold, upright, lowercase a b c** | uppercase A B C | bold capitals (10 pt, 2022 guide) | **9 pt bold capitals A B C**; lowercase only for unavoidable sub-parts | (A) or (a) |
| Lines | **0.25–1 pt** at final size | 0.5–1.5 pt | — | **≥ 0.28 pt** | — |
| Colour mode | RGB recommended | RGB | RGB | **RGB, not CMYK** | RGB 8-bit, or greyscale |
| Images | ≥ 300 dpi (the figure guide also says 450) | 300 dpi colour, 500 dpi B/W, 1000 dpi line art | — | 300 dpi images, **1200 dpi line art**; files over 600 dpi are downsampled | 300–600 dpi |
| Vector | .ai / .eps / .pdf with editable text; fonts embedded as TrueType (Type 42); no outlined text | .tiff / .png / .pdf / .jpg | — | .ai or .pdf preferred; PowerPoint and Word figures rejected | TIFF or EPS only |

Sources:
- **Nature:**
  - [final-submission page](https://www.nature.com/nature/for-authors/final-submission) *(read)*: 89/183 mm, 120–136 mm, 247 mm, 5–7 pt, 8 pt labels, 0.25–1 pt, 300 dpi;
  - [figure guide: specifications](https://research-figure-guide.nature.com/figures/preparing-figures-our-specifications/) *(read)*: Wong palette, no gridlines or drop shadows, units in parentheses, scale bars on an editable layer;
  - [figure guide: building and exporting panels](https://research-figure-guide.nature.com/figures/building-and-exporting-figure-panels/) *(read)*: maximum height 170 mm, text contrast above 4.5:1, avoid coloured text (Nature recolours it), keylines in the figure.
- **Cell Press:**
  - [figure guidelines](https://www.cell.com/figureguidelines) *(snippet)*: 85/114/174 mm, Arial, ~6–8 pt, 0.5–1.5 pt, dpi tiers;
  - [Matter guidelines](https://www.cell.com/matter/figureguidelines) *(snippet)*: 112/172 mm, and 53/112/172 mm for 3-column formats;
  - [Cell Reports final file requirements, updated 2 Nov 2026](https://www.cell.com/pb-assets/journals/EM/MasterFFCs/CELREPFFC-1750868285900.pdf) *(read)*.
- **Science:**
  - [initial-manuscript instructions](https://www.science.org/content/page/instructions-preparing-initial-manuscript) *(snippet: 5.7/12.1/18.4 cm)*;
  - [2022 figure preparation guide](https://www.science.org/do/10.5555/page.2385607/full/author_figure_prep_guide_2022.pdf) *(snippet)*;
  - [Science Advances guide to preparing figures, 2026](https://www.science.org/cms/asset/76887697-528f-4a22-afea-cee904504e76/sciadv_guide_to_preparing_figures_2026.pdf) *(read)*.
- **PLOS ONE:** [figures](https://journals.plos.org/plosone/s/figures) *(read)*.

**Other house rules worth encoding** (Science Advances, *(read)*):
- sentence-case labels;
- units in parentheses, SI;
- leading zeros (0.3);
- variables and genes in italics;
- no minor ticks, no gridlines;
- axes must not extend beyond the data range;
- no repeated common axis labels; panels set close together;
- solid symbols;
- no figure titles inside the image;
- "type on top of colour should be bold";
- white type and scale bars over dark image areas.

Nature also asks for:
- axis lines and ticks;
- **no background gridlines, drop shadows, patterns**;
- keyed colours rather than colour words in the caption.

**Implication for presets.** Store the following in each preset and check them in the figure check:
- width (single, 1.5, double);
- maximum height;
- font stack;
- text minimum, default and maximum;
- panel-label size, weight and case;
- line minimum.

Suggested values:

| preset | widths mm | max h mm | font | text min/def/max pt | label | line min pt |
|---|---|---|---|---|---|---|
| Nature | 89 / 120 / 183 | 170 | Arial, Helvetica | 5 / 7 / 7 | 8 bold lowercase | 0.25 |
| Cell Press | 85 / 114 / 174 | must fit an 8.5 × 11 in page (mm value: confirm) | Arial | 6 / 7 / 8 | bold uppercase (size: confirm) | 0.5 |
| Science | 57 / 121 / 184 | confirm | Helvetica, Myriad | 5 / 7 / 9 | 9–10 bold uppercase | 0.28 |
| Sci. Adv. | 90 / ≤144 / 184 | 199 | Myriad, Arial | 6 / 8 / 8 | 9 bold uppercase | 0.28 |
| PLOS | 132 (column) / 190 | 222 | Arial | 8 / 8 / 12 | (A) | not specified (use 0.5) |

The Cell and Science rows rest on *(snippet)* values. Check them against the live pages before you ship them, as `REDESIGN.md` §3.5 already says.

### 1.2 Statistics that must appear in legends

**Springer Nature reporting summary** ([PDF](https://www.nature.com/documents/nr-reporting-summary-flat.pdf), *(read)*). Each item goes in the legend or the Methods:
- "the exact sample size (n) for each experimental group/condition, given as a discrete number and unit of measurement";
- whether measurements are from distinct samples or repeated measures of the same sample;
- the test, "AND whether they are one- or two-sided";
- covariates, assumptions and multiple-comparison corrections;
- the central tendency "AND variation";
- the test statistic, CI, effect size, degrees of freedom, and "P values as exact values whenever suitable";
- for hierarchical designs, the level the test was run at.

The [Springer Nature checklist](https://nature.com/documents/aj-checklist.pdf) *(read)* adds: "For small sample sizes (n<5) descriptive statistics are not appropriate, instead plot individual data points."

**Cell Reports** ([final file requirements, Nov 2026](https://www.cell.com/pb-assets/journals/EM/MasterFFCs/CELREPFFC-1750868285900.pdf), *(read)*):
- micrographs have scale bars, with the size stated in the legend;
- blots and gels carry at least one MW or size marker;
- "Pooled data and error bars are defined in the legend (e.g., 'Data are represented as mean ± SEM.')";
- asterisks are defined, with the name of the test;
- the STAR Methods "Quantification and statistical analysis" section says where n, what n represents and SD/SEM are reported.

**JBC** ([Collecting and presenting data](https://jbcresources.asbmb.org/?p=4964), which now redirects to ASBMB author resources; *(snippet)*):
- "Whenever possible, use scatter plots rather than bar graphs";
- "Simple bar graphs to report mean±SEM values are not generally permitted"; overlay the points and report mean ± SD;
- the [JBC checklist](https://legacyfileshare.elsevier.com/promis_misc/jbc-checklist.pdf) asks whether the points are technical or biological replicates.

**eLife** ([transparent reporting form, example](https://cdn.elifesciences.org/articles/75041/elife-75041-transrepform1-v2.pdf), *(snippet)*):
- source data for every graph in the main figures and figure supplements;
- statistical reports for every test.

**What the evidence says:**
- **Weissgerber et al. 2015** ([PLOS Biol](https://pmc.ncbi.nlm.nih.gov/articles/PMC4406565/)) reviewed 703 physiology papers. Many different distributions produce the same bar graph, so small-n studies should show the full distribution with univariate scatterplots, and paired designs should connect the pairs.
- **SuperPlots** ([Lord et al. 2020, JCB](https://pmc.ncbi.nlm.nih.gov/articles/PMC7265319/)): per-cell values in a beeswarm, coloured by biological replicate, with replicate means on top; the "P values were calculated using an n of three, not 300". Tutorials exist for Prism, R, Python and Excel; there is also the [SuperPlotsOfData](https://pmc.ncbi.nlm.nih.gov/articles/PMC8101441) web app.

**Legend template the app should generate** (from stored values):
> "**b**, CD4⁺ T cells (% of live lymphocytes). Dots, individual mice (n = 5 WT, 6 KO, from 2 independent experiments); line, mean; error bars, SD. Two-sided Welch's t-test, *t* = 4.12, d.f. = 8.7, P = 0.0028."

---

## 2. What figures each assay typically has

General reviewer asks, for every assay:
- individual points;
- exact n, with what n is (mice, donors, wells, cells);
- error bars defined;
- the test named, with exact P;
- no bar-only charts at small n;
- statistics at the right level (replicate, not cell or well).

### 2.1 Flow cytometry

| Panel | Chart form | Axis conventions | What reviewers and journals ask for |
|---|---|---|---|
| **Gating strategy** (main figure or SI) | a left-to-right sequence of biaxial plots: FSC-A/SSC-A (cells) → FSC-A/FSC-H (singlets) → viability/CD45 (live) → lineage → subset. Each plot shows the gate drawn and its name and % | biexponential/logicle on fluorescence axes, linear on scatter. Axis titles read "marker-fluorochrome" (CD4-FITC, or CD4 BV421). Scale ticks are always visible | Nature reporting summary: "All plots are contour plots with outliers or pseudocolor plots"; "Include numbers along axes only for bottom left plot of group"; "A numerical value for number of cells or percentage"; gating-strategy figure in the SI *(read)*. Cossarizza 3rd ed.: "the full gating strategy should be displayed… include the position of positive and negative controls and… the percentage of cells in the region or gate or event count. Axis legends should include the marker… and the dye… and show the scaling (log/lin)" *(read)* |
| **Representative plots per group** | a grid of pseudocolor or contour plots, with rows = conditions (WT, KO, stimulated) and columns = the same gate; quadrant % in the corners | same transform and limits in every tile; numbers only on the bottom-left tile | FMO, isotype or unstimulated controls shown next to the samples (Cossarizza: "Display of appropriate controls: FMO, positive/negative cells, stimulated/unstimulated…") |
| **Backgating** | the final population coloured on top of each ancestor plot (grey parents, coloured child) | same axes as the gating strategy | Cossarizza recommends back-gating rare antigen-specific cells to check scatter and singlet gates *(read)*. FlowJo builds it in ([Backgating](https://docs.flowjo.com/flowjo/graphical-reports/graph-options-and-annotation/le-backgate/); "Show Ancestry", "Show Backgating" preferences) |
| **Histogram overlays** | offset or stacked 1D histograms (control in grey filled, sample as a coloured line), **normalized to mode** | y = "% of max" (Normalized to Mode); x = biex | "the histograms should be normalized, i.e., the maximum values set to 100%" (Cossarizza *(read)*). FlowJo 11.2 offers unit-area, modal or manual normalization, plus offset and opacity sliders ([casrai FlowJo 11 guide](https://casrai.org/guides/flowjo-11), *(3rd-party)*) |
| **Population hierarchy** | an indented tree with counts and % parent (FlowJo, Cytobank) or a **sunburst** (Cytobank, interactive since v11.0, May 2026) | — | mostly SI or a methods aid |
| **Summary per group** | dots (one per animal or donor) + mean ± SD, or box; % of parent or absolute count (cells/µL) | y from 0 for %; log for counts if they span decades | percent *and* absolute counts where composition can mislead (Cossarizza notes that lower % without lower counts can be an artefact of expansion of another subset) |
| **MFI** | dots + median line; often normalised to control | "gMFI" or "median FI" named explicitly | say which statistic (median, geometric mean) |
| **t-SNE/UMAP + clusters** | embedding coloured by cluster, plus a **heatmap of cluster × marker** (median, scaled), plus cluster-frequency bars per group | arbitrary axes without numbers | Cossarizza: for clustering, show "fluorescence intensity distribution for each dye… and the color-coded relevant clusters with explanation which cell type it is (and frequencies)". FlowJo Cluster Explorer's set: overlay on tSNE/UMAP, bar graph of frequencies, MFI line plot, heat map |

Plot-type notes:
- **Pseudocolor is FlowJo's default.** High density shows orange-red, low density green to blue, and outliers are always drawn.
- **Dot plots** saturate in dense areas but show rare events.
- **Contour plots** use equal-probability contouring and are "much less sensitive to event number", which makes them good for rare populations.
- **Zebra plots** combine contour and density.

Sources: [FlowJo graph window](https://docs.flowjo.com/flowjo/graphs-and-gating/gw-overview/) *(read)*, [Dot vs. contour](https://flowjo.com/learn/flowjo-university/flowjo/before-flowjo/dot-vs-contour-plot), [Zebra plot](https://docs.flowjo.com/?p=11646).

Cossarizza et al., *Guidelines for the use of flow cytometry and cell sorting in immunological studies (3rd ed.)*, Eur J Immunol 51:2708 (2021), [PMC11115438](https://pmc.ncbi.nlm.nih.gov/articles/PMC11115438/), §2.3–2.5. It also says to avoid red–green population colours.

### 2.2 scRNA-seq

| Panel | Chart form | Conventions | Reviewer concerns |
|---|---|---|---|
| **UMAP by cell type** | a scatter of every cell, coloured by cluster or type, **labels placed on the data** (scanpy `legend_loc='on data'`, white outline via `legend_fontoutline`) | no tick numbers (the coordinates are arbitrary); small "UMAP1/UMAP2" arrows or plain axis titles; equal aspect. Point size scanpy default 120000/n_cells; `na_color='lightgray'` | t-SNE/UMAP distort distances: [Chari & Pachter 2023](https://pmc.ncbi.nlm.nih.gov/articles/PMC10434946) argue they are counter-productive, and [Lause, Berens & Kobak 2024](https://pmc.ncbi.nlm.nih.gov/articles/PMC11446450) show they do keep kNN and cluster structure. In practice, do not read inter-cluster distances or sizes |
| **UMAP by gene** | continuous colour (viridis or a Reds/Purples sequential), `sort_order=True` so high cells are drawn on top; clip at p99 (`vmax='p99'`) | colourbar with units (log-normalised counts) | no rainbow/jet ([Crameri 2020](https://pmc.ncbi.nlm.nih.gov/articles/PMC7595127)) |
| **Marker dot plot** | genes × clusters; **dot size = fraction of cells expressing; colour = mean expression** | scanpy: `cmap='Reds'`, titles "Fraction of cells in group (%)" and "Mean expression in group", optional `standard_scale='var'`, gene-group brackets (`var_group_labels`). Seurat: `cols=c("lightgrey","blue")`, scaled average clipped to −2.5…2.5 | genes ordered by cluster (block-diagonal); 3–5 markers per type |
| **Composition** | stacked 100% bars **per sample**, grouped by condition; or dots of the proportion per sample with a box | same colour per cell type as the UMAP | composition differences need sample-level replicates and compositional methods (e.g. scCODA), not per-cell tests ([Heumos et al. 2023, Nat Rev Genet](https://www.nature.com/articles/s41576-023-00586-w); [sc-best-practices.org](https://www.sc-best-practices.org)) |
| **Violin / stacked violin** | expression per cluster; QC violins (n_genes, total_counts, pct_mito) per sample | log-normalised scale named | QC thresholds drawn as lines |
| **Heatmap** | cells or pseudobulk × genes, z-scored per gene, diverging palette centred at 0 | cluster colour bar on top | DE on pseudobulk per sample, not per cell |

Sources: scanpy [dotplot](https://scanpy.readthedocs.io/en/stable/api/generated/scanpy.pl.dotplot.html) and [embedding](https://scanpy.readthedocs.io/en/stable/api/generated/scanpy.pl.embedding.html) *(read)*; Seurat [DotPlot](https://satijalab.org/seurat/reference/dotplot) *(snippet)*.

### 2.3 ELISA / plate reader

| Panel | Chart form | Conventions | Reviewer concerns |
|---|---|---|---|
| **Standard curve** | standards as points (mean ± SD of replicate wells) with the **4PL fit** (5PL only if the plateaus are clearly asymmetric) | x = log10 concentration (pg/mL); y = OD450 (blank-subtracted) | report back-calculated recovery, acceptable at 80–120% ([Bio-Rad](https://www.bio-rad-antibodies.com/elisa-results-quantitative-semi-qualitative.html)); R² is a weak diagnostic for 4PL ([casrai 4PL guide](https://www.casrai.org/guides/four-parameter-logistic-elisa-standard-curve-fitting), *(3rd-party)*); values below the lowest standard are unreliable. Shade the region outside LLOQ–ULOQ and flag sample points in it |
| **Sample concentrations** | dots per biological sample + mean ± SD, grouped by condition | y in concentration units, never OD; mark the LLOQ with a dashed line; values below the LLOQ drawn as open symbols at the LLOQ and stated in the legend | the legend gives technical-replicate wells vs biological n |
| **Dose–response** | points (mean ± SD) + 4PL "log(inhibitor) vs response, variable slope" curve; IC50/EC50 with 95% CI | x = log10 [drug] (M); y = % response normalised 0–100; a zero dose can't go on a log axis (GraphPad substitutes a tiny value, or draw it on a separate stub with an axis break) | report the Hill slope, top and bottom; constrain them only with justification ([GraphPad FAQ 1752](https://www.graphpad.com/support/faq/analyzing-ria-and-elisa-data/)). Prism 10.3 can print the fit parameters on the graph ([release notes](https://graphpad.com/updates/prism-10-3-0-release-notes)) |
| **Plate QC** | a 96/384-well heatmap of raw OD with the layout overlay (BioRender Graphing lists "well plate heatmaps" as a chart type) | sequential palette | edge effects, saturation |

### 2.4 qPCR

| Panel | Chart form | Conventions | Reviewer concerns |
|---|---|---|---|
| **Relative expression** | dots per biological replicate + mean (± SD), or bar + dots | **fold change on a log2 axis** (0.5×, 1×, 2× evenly spaced), or y = log2 FC with 0 at the control; ΔΔCt method (2^−ΔΔCt, [Livak & Schmittgen 2001](https://pubmed.ncbi.nlm.nih.gov/11846609/)) | MIQE 2.0 ([Bustin et al., Clin Chem 2025](https://www.gene-quantification.de/bustin-et-al-miqe-2.0-clinical-chemistry-2025.pdf)): Cq converted to efficiency-corrected quantities with prediction intervals; **do not run statistics on raw Cq**; validated reference genes (more than one); export raw data. Run the tests on ΔCq (already log scale) and plot back-transformed |
| **Multi-gene panel** | small multiples per gene with a shared y, or a heatmap of log2 FC | diverging palette centred at 0 | the same reference gene set for every gene |
| **QC** (SI) | amplification curves, melt curves, standard curves for efficiency (slope, E%, R²) | Cq vs log10 input | efficiency 90–110% is the usual lab acceptance band (a convention, not a MIQE rule); MIQE 2.0 asks for efficiency, detection limits and dynamic range per target |

### 2.5 Western blot

| Panel | Chart form | Conventions | Reviewer concerns |
|---|---|---|---|
| **Representative blot** | cropped band strips stacked by antibody; lanes labelled above (genotype/treatment), **MW markers in kDa** on the left, the loading control strip underneath | crops keep some background above and below; spliced lanes separated by a thin line and stated in the legend | Nature: loading control "must be run on the same blot"; no comparisons across gels without a statement; "cropped gels… must retain all important bands"; **unprocessed scans published in the SI** ([image integrity](https://www.nature.com/nature-portfolio/editorial-policies/image-integrity), *(read)*). Cell Reports: at least one MW marker *(read)*. PLOS: all raw images in "S1_raw_images", unused lanes marked "X", no overcropping ([PLOS](https://journals.plos.org/plosone/s/figures), *(read)*) |
| **Quantification** | dots per biological replicate + mean ± SD next to the blot | y = target / total protein (or loading control), normalised to the control mean = 1 | JBC prefers total-protein normalisation (Ponceau, Coomassie, stain-free) over housekeeping proteins unless their stability is shown; quantify within the linear range ([JBC resources](https://jbcresources.asbmb.org/?p=4964), *(snippet)*) |
| **Full blots** (SI) | uncropped membranes with the crop boxes drawn and the MW ladder visible | — | must match the main-figure crops |

### 2.6 IF / IHC imaging

| Panel | Chart form | Conventions | Reviewer concerns |
|---|---|---|---|
| **Representative images** | a grid with rows = conditions and columns = channels + merge; **single channels in greyscale**, the merge in colour | channel names written in their own colour above the columns; **scale bar on every image, or one per row with its size in the legend**; inset box drawn on the full view | [Schmied et al. 2023, Nat Methods](https://www.nature.com/articles/s41592-023-01987-9) *(read)*: "Grayscale color schemes are best for single channels"; merged channels must be "accessible to color-blind audiences"; give a calibration bar for pseudocolour LUTs and a linear version next to any gamma change; "Magnification statements should be avoided"; annotations as vector graphics; show "images of the range of the described phenotype". Nature: adjustments applied to the whole image; pseudocolour and gamma disclosed |
| **Quantification** | **SuperPlot**: per-cell dots (small, translucent) coloured by biological replicate + replicate means as large outlined markers + mean ± SD of the means | y = the measured feature with units (puncta/cell, intensity in a.u.) | statistics on replicate means; paired designs drawn with connecting lines (Lord 2020) |
| **IHC scoring** | dots per animal or patient + median; or stacked bars of score categories | H-score or % positive named | blinded scoring stated |

Colour-safe merge pairs: magenta/green (rather than red/green), or cyan/magenta/yellow for three channels. Science Advances warns against red/green **and dark-blue/yellow** pairs and asks for white type and scale bars on dark images *(read)*.

---

## 3. Modern "publication-grade by default" aesthetics

### 3.1 Concrete defaults

The numbers below are at final print size, for a 7 pt preset.

| Element | Default | Why / source |
|---|---|---|
| Spines | left + bottom only, 0.5–0.6 pt, black | the "classic" look used by ggplot2 `theme_classic`, cowplot `theme_half_open`, ggpubr `theme_pubr`; Nature asks for axis lines and ticks but no gridlines |
| Ticks | **outward**, major 2.5–3 pt long, 0.5–0.6 pt wide; no minor ticks except on log axes | Science Advances: "Do not use minor tick marks… or grid lines" *(read)*. SciencePlots' `science` style (ticks **in**, mirrored top/right, minor ticks on, serif + LaTeX) is a physics look; don't copy it for bio |
| Gridlines | none (offer light y-grid for dense line plots only) | Nature figure guide |
| Axis range | starts at 0 for bars and proportions; stops at the data range (Science Advances) | |
| Points | 3–4 pt diameter, solid fill, 0.3–0.5 pt white or darker edge; alpha 0.7–0.8 only when n > ~30 | SciencePlots `nature`: `lines.markersize: 3` *(read)*; solid symbols (Science Advances) |
| Jitter | a beeswarm or symmetric jitter (no overlap) for n ≤ 50/group; random jitter ≤ 0.15 × category spacing otherwise; never jitter on y | in a review of 206 vascular-journal papers, 46.2% of the 39 papers with dot plots had overlapping points that could not be seen; the review recommends symmetric jittering ([PMC8947810](https://pmc.ncbi.nlm.nih.gov/articles/PMC8947810)) |
| Summary marks | mean as a horizontal line about 0.5 × the category width, 0.8–1 pt; error bar 0.6 pt with 0–2 pt caps; drawn **over** the points in black or a darker shade | |
| Bars (if used) | 0.6–0.7 × category width, fill = the group colour at 30–50% lightness or white with a coloured edge, points on top | JBC and Weissgerber |
| Lines | data lines 0.75–1 pt; reference lines 0.5 pt dashed grey | Nature 0.25–1 pt |
| Type hierarchy | panel letter 8 pt bold; axis titles 7 pt; tick labels 6–7 pt; annotations and n-labels 6 pt; **no in-figure titles** (Science Advances) | |
| Legends | **direct labels** at the line end or above the group instead of a box legend; when a legend is needed: no frame, inside the plot whitespace | ggpubr puts the legend `top` by default; `legend.frameon: False` in SciencePlots and the app |
| Significance | brackets 0.5 pt with exact P (P = 0.003) by default; asterisks optional, defined in the legend; **"ns" shown only on request** (Prism 10's "One or None" style: one asterisk below α, otherwise "ns") | Nature asks for exact P |
| Whitespace | about 2 mm between panels; panel letter top-left, outside the axes; align axes across panels (shared baselines) | Science Advances: "Panels should be set close to each other" |
| Units | in parentheses: "Concentration (pg/mL)" | Nature, Science Advances |
| Text | sentence case; leading zeros; italic gene symbols; minus sign "−" | Science Advances |

The app's current `pub_rc` already matches most of this: top and right spines off, 0.6 pt axes, 2.5 pt ticks, frameless legend, TrueType (Type 42) PDF fonts, SVG text kept as text. What is missing:
- per-journal font maximum and label case;
- beeswarm instead of random jitter;
- direct labelling;
- exact-P brackets as the default.

### 3.2 Style references to imitate

- **SciencePlots v2.2.2** (June 2026, [GitHub](https://github.com/garrettj403/SciencePlots)):
  - `science`: 3.5 × 2.625 in, axes 0.5 pt, lines 1 pt, major ticks 3 pt in, minor ticks 1.5 pt, frameless legend, `savefig.bbox: tight`;
  - `nature`: 3.3 × 2.5 in, every text 7 pt sans, `lines.markersize 3`;
  - colour styles `bright`, `muted`, `high-contrast`, `vibrant`, `light`, `retro`, `discrete-rainbow-N` (Tol).
- **cowplot** ([theme docs](https://search.r-project.org/CRAN/refmans/cowplot/html/theme_cowplot.html)): `theme_cowplot()` = `theme_half_open()`, `font_size = 14`, which the vignette suits to 5–8 in wide figures. At journal size that is about twice too big; the lesson is that the theme's sizes are tied to the figure width. Also `theme_minimal_grid()`.
- **ggpubr** `theme_pubr(base_size = 12, border = FALSE, legend = "top")`; `theme_classic2` ([ref](https://rpkgs.datanovia.com/ggpubr/reference/theme_pubr.html)).
- **ggprism** (CRAN): a ggplot2 theme and palettes that copy the GraphPad Prism look, a sign of how much Prism defines the expected bio style.
- **GraphPad Prism 10**:
  - [Graph Inspector](https://www.graphpad.com/guides/prism/10/user-guide/graph_inspector.htm): live tabs Data / Axes / Legends / Shapes / Page;
  - error bars SD / SEM / 95% CI / range;
  - the scatter dot plot with a mean line is the common default;
  - GraphPad's own advice: plot mean ± SD with an unpaired t test, median + IQR with Mann–Whitney ([guide](https://www.graphpad.com/guides/prism/10/statistics/stat_graphing_results_unpaired_t.htm)).
- **BioRender Graphing** ([overview](https://help.biorender.com/hc/en-gb/articles/35919896607517), [chart types](https://help.biorender.com/hc/en-gb/articles/35920050405661)):
  - import, graph and statistics in one place;
  - charts: bar, box, mean/median line, scatter, survival, heatmap, well-plate heatmap, violin, stacked bar;
  - Graph Grid View for multi-panel layouts;
  - an AI agent in beta;
  - classic Graph retired 20 Aug 2026.
- **ggsci** v5.2.0 ([palettes](https://nanx.me/ggsci/articles/ggsci.html)): journal-inspired palettes. **NPG "nrc"** is `#E64B35 #4DBBD5 #00A087 #3C5488 #F39B7F #8491B4 #91D1C2 #DC0000 #7E6148`; that is the "Nature look" people ask for, but it is **not CVD-safe**, because red #E64B35 and teal #00A087 collapse for deuteranopes. Offer it only with a warning.

### 3.3 Palettes (hex)

| Name | Use | Colours |
|---|---|---|
| **Okabe–Ito / Wong** (default) | categorical, ≤ 8 | `#000000 #E69F00 #56B4E9 #009E73 #F0E442 #0072B2 #D55E00 #CC79A7`. Nature's figure guide lists these as its accessible palette ([Wong 2011](https://www.nature.com/articles/nmeth.1618)). Yellow #F0E442 is weak on white: keep it last |
| **Tol bright** | categorical, 7 | `#4477AA #EE6677 #228833 #CCBB44 #66CCEE #AA3377 #BBBBBB` |
| **Tol vibrant** | categorical, 7 | `#EE7733 #0077BB #33BBEE #EE3377 #CC3311 #009988 #BBBBBB` |
| **Tol muted** | categorical, 9 + bad data | `#CC6677 #332288 #DDCC77 #117733 #88CCEE #882255 #44AA99 #999933 #AA4499`, bad data `#DDDDDD` |
| **Tol high-contrast** | 3 groups, also greyscale-safe | `#004488 #DDAA33 #BB5566` |
| **Tol light** | backgrounds, fills | `#77AADD #EE8866 #EEDD88 #FFAABB #99DDFF #44BB99 #BBCC33 #AAAA00 #DDDDDD` |
| **viridis / cividis** | continuous only | cividis is tuned for red–green CVD, perceptually uniform, with brightness rising linearly ([Nuñez 2018](https://pmc.ncbi.nlm.nih.gov/articles/PMC6070163)) |
| **batlow** (Crameri) | continuous, scientific | ([Crameri 2020](https://pmc.ncbi.nlm.nih.gov/articles/PMC7595127)): the rainbow and jet maps distort data |
| **Diverging** | log2 FC, z-scores | Tol *sunset* or *BuRd*, ColorBrewer *RdBu* or *PuOr*, centred at 0, bad data white or `#FFEE99` |

Sources: [Paul Tol](https://sronpersonalpages.nl/~pault/) *(read)*; SciencePlots style files *(read)*.

Tol's notes:
- "pure red and green can be distinguished"; the risky pairs are yellow/green, blue/violet and cyan/pink/grey;
- never interpolate the discrete rainbow.

Rules to encode:
- one colour per group across every panel (already in `REDESIGN.md` §3.5);
- controls in grey or black;
- ≤ 6 hues per panel before switching to direct labels or facets;
- no coloured text except keys;
- contrast of text on fills ≥ 4.5:1.

---

## 4. FlowJo, FCS Express, Cytobank, OMIQ: UX

### 4.1 Side by side

| | **FlowJo 10/11** (BD) | **FCS Express 7** (De Novo) | **Cytobank** (Beckman) | **OMIQ** (Dotmatics) |
|---|---|---|---|---|
| Mental model | a **workspace**: groups → samples → shared gating tree; graphs open in windows; reports built separately in the Layout Editor | a **layout page** (like PowerPoint) where plots, grids and text are live objects; the analysis *is* the document (`.fey`) | a cloud **experiment** with separate editors (Gating, Illustration, Compensation, Scale) | a cloud **workflow** of tasks (templated, versioned, shared) |
| Sample list | Groups pane (Size, Role: compensation/control/test) + sample table with stats and keyword columns; group text colour inherited by populations; badges for compensated, invalid or unopened files | Data Navigator; files swapped into the same layout | file list; **Sample Tag annotator** (spreadsheet-style condition tagging, v10.5) | metadata to group, filter and sort |
| Gating tree | v11 Analysis Tree: **Group / Populations / Samples** panels; gates are group-level; **a population changed on one sample is shown in bold**; "see-all" eye toggle; copy a gate or whole hierarchy to other groups | **Gate Navigator**: drag a gate onto any plot to re-gate it; edit the hierarchy by drag-and-drop | stats beside each population (count, % parent, % total); gating groups (v10.6); Expression Builder (AND/OR/NOT); gating versions and undo/redo | AdaptiGate (ML gates adapted per file) |
| Graph | Graph Window: **breadcrumb of the gating path**; ↑ opens the parent; ←/→ previous/next sample with the same gates (Shift-click moves every open plot); per-axis **Transform** (lin/log/biex, ± decades); Options / Active Gate (% inside, "Magnetic", Tint) / Statistics menus | plots on the page; axis drop-downs per plot | Y = Counts switches to a histogram | — |
| Plot types | contour, density, zebra, pseudocolor, dot, histogram, CDF | histogram; dot, density, contour | dot, density, contour, histogram, dot overlay; summary stacked bar, box/violin, line, dot, heatmaps (v9.1) | classical + 30+ high-dimensional algorithms (FlowSOM, tSNE, UMAP) |
| Gate tools | Rectangle, Ellipse, Polygon, Pencil, Quadrant, **Curly quad**, **Spider quad**, Autogate; histograms: **Range**, **Bisector**; quads built from bisectors | Rectangle, Ellipse, Polygon, Freeform, Well | polygon, rectangle, quad (hinged, v10.3), split, range, automatic cluster | — |
| Layouts and batch | **Layout Editor**: what's on the page = a *prototype tile*; **Batch** makes one tile per sample (simple), or by keyword (iterator + discriminator); rows or columns, row- or column-major; output to a new layout, PowerPoint, PDF, web page, animation; overlays by dragging one population onto another; backgating from the right-click menu | **Batch processing**: "Change file on all objects → next file" through the layout; Stationary controls; Run / Rerun / Review; outputs PDF, PPT, Excel, Prism; tokens in file names | **Illustration Editor**: a grid of files × channels or populations; layout menu for rows, columns and tables (v8.0); concatenated plots (v10.3); custom dimensions; SVG/PDF/PNG; **Freeform Illustration** (v11.0, May 2026) | report building, Prism export |
| Stats | statistics dragged from the workspace onto the layout | **tokens** (%parent, MFI…) typed into text boxes and spreadsheets, live-updating | stain index, t-test, Mann–Whitney, ANOVA in the Illustration Editor | differential expression |
| Compensation | Compensation & Unmixing section; grid icon on compensated samples | — | **Pairwise compensation plots with sliders** (−100…100) + channel search; auto wizard with adjustable gates | compensation and unmixing |

Sources:
- FlowJo: [Graph Window](https://docs.flowjo.com/flowjo/graphs-and-gating/gw-overview/), [Workspace](https://docs.flowjo.com/flowjo/workspaces-and-samples/), [Layout iteration](https://docs.flowjo.com/flowjo/graphical-reports/le-iteration/), [Iterate by keyword](https://docs.flowjo.com/flowjo/graphical-reports/le-iteration/batch-using-iterate-by-keyword/), [Overlays](https://docs.flowjo.com/flowjo/graphical-reports/graph-options-and-annotation/le-overlays/), [Gate drawing](https://docs.flowjo.com/flowjo/graphs-and-gating/gw-gating/gw-gatedrawing/) *(read or snippet)*; v11 details from the [casrai FlowJo 11 guide](https://casrai.org/guides/flowjo-11) *(3rd-party)*.
- FCS Express: [Batch processing](https://downloads.denovosoftware.com/manual/manual_IVD/batch_processing.htm), [Gating made easy](https://denovosoftware.com/?p=1437), [casrai FCS Express guide](https://casrai.org/guides/fcs-express) *(3rd-party)*.
- Cytobank: [release notes](https://www.beckman.com/flow-cytometry/software/cytobank-premium/release-notes) *(read)*.
- OMIQ: [Dotmatics](https://www.dotmatics.com/solutions/omiq), [casrai OMIQ guide](https://casrai.org/guides/omiq). There is little public UI documentation.

### 4.2 How users see the strategy and its "direction"

- **FlowJo:** the gating path is a breadcrumb and an indented tree; parent → child goes down the tree and left to right in published figures.
- **Cytobank:** a sunburst, where the centre is the root and the rings are descendants.
- **FCS Express:** arrows or links between plots on the page.

Published gating figures nearly always run **left → right, top → bottom**, with each plot titled by its parent population and the gate leading on to the next plot.

### 4.3 What to emulate in a web app

1. **Three-column analysis view.** Left: the population tree (name, count, % parent, a colour swatch). Centre: the plot with a breadcrumb `All → Cells → Singlets → Live → CD3⁺`. Right: the inspector (plot type, axes, transform, gate stats).
2. **Gates belong to the group; overrides are visible.** A gate edited on one sample shows bold or a dot in the tree (FlowJo v11). "Apply to all" and "Revert to group" sit in the gate's context menu.
3. **Fast walking.** ↑ goes to the parent, ←/→ to the previous/next sample with the same gate, and Shift moves every open plot. Keyboard first.
4. **An auto-built gating-strategy figure.** Generate the left-to-right strip from the tree, to Nature's spec:
   - pseudocolor or contour-with-outliers;
   - "CD4-BV421" axis titles;
   - tick numbers only on the bottom-left plot;
   - gate % in the gate's corner;
   - the next plot titled with the gate's name.
5. **A backgating toggle** on any plot: the selected child in its colour, ancestors in grey (FlowJo "Show Backgating").
6. **Histogram overlays** with normalisation (mode / unit area / count) and an offset slider (FlowJo 11.2).
7. **A batch grid** = one prototype tile × samples (rows) × gates (columns), sorted by the labeling-table order, with the same transforms and limits everywhere (FlowJo Layout Editor and Cytobank Illustration Editor).
8. **Gate editing:**
   - vertices you can drag, with numeric entry in the inspector;
   - Range and Bisector gates on histograms;
   - curly quads for compensated data;
   - snapping to the FMO-derived threshold;
   - undo and redo with gate versions (Cytobank v10.6).
9. **Stats as live tokens.** Any text box can hold `{CD4.%parent}` and update when gates move (FCS Express).
10. **Compensation sliders**: pairwise mini-plots with −100…100 sliders and a channel search (Cytobank). Keep this behind Advanced.
11. **A sunburst or icicle overview** of the hierarchy for the Results stage: it shows proportions at a glance.

---

## 5. Modern app UX patterns to borrow

### 5.1 Property inspectors (Figma UI3, Prism 10, Canva)

| Pattern | Why it works | Source |
|---|---|---|
| **Docked, resizable side panels**, with "Minimize UI" for focus; toolbars float at the bottom | Figma's UI3 beta used floating panels. They cramped small screens, let the design peek out from behind them, moved the rulers away, and slowed heavy users: "Speed is a feature." Figma shipped fixed panels instead | [Figma: approach to UI3](https://www.figma.com/blog/our-approach-to-designing-ui3/) *(read)* |
| **Visible noun labels** that match the screen-reader labels ("Padding", with a "Vertical" tooltip) | minimal-label designs hurt accessibility: "a deal breaker" | same |
| **A checkbox for yes/no settings; inline controls only when a value is non-default** (the blend-mode dropdown appears once a non-default mode is set) | a dropdown added a click to "clip content", so it went back to a checkbox; the icon-only blend mode slowed users down | same |
| **Scrubbable numbers**: drag the label or icon (or Alt/Option-drag the field) to change a value; the field still takes typing | fast coarse changes plus exact typing; put the drag on the label so the input behaves normally | [Figma forum](https://forum.figma.com/questions/25774); implementation note ([dev.to](https://dev.to/graftini/how-to-change-numeric-input-by-dragging-in-react-315)) *(3rd-party)* |
| **Inspector tabs that mirror the object model**: Prism 10 has *Data* (symbols, lines), *Axes* (range, title, numbers, line), *Legends*, *Shapes*, *Page* (colour scheme, background, toggles); every change is live; click a point to select it, click again to select its group | the user acts on the thing they see; no apply-and-hope dialog | [Prism Graph Inspector](https://www.graphpad.com/guides/prism/10/user-guide/graph_inspector.htm), [Prism 10 notes](https://graphpad.com/updates/prism-1000-release-notes) *(read)* |
| **Data and style in one side panel**: Canva's chart Edit opens a panel with the data table and the chart-type switch | the user never leaves the canvas | [Canva charts](https://www.canva.com/help/charts/) *(snippet)* |

**For BenchAnalyst:**
- inspector sections in this order: *Journal* → *Show data as* → *Colours* → *Error bars* → *Axes* → *Text*;
- each section collapsible, with remembered state;
- numbers (mm, pt) scrubbable;
- non-default values get a small "reset" dot (as Lightroom's double-click reset, §5.5).

### 5.2 Chart editors (Datawrapper, Flourish, BioRender Graphing, Prism)

| Pattern | Why it works | Source |
|---|---|---|
| **Four explicit steps**: *Upload Data → Check & Describe → Visualize → Publish & Embed*; Check colour-codes the column types (dates green, numbers blue, text black) | the user checks how the data was understood before styling; this matches BenchAnalyst's Labeling checkpoint | [Datawrapper first chart](https://www.datawrapper.de/academy/how-to-create-your-first-datawrapper-chart) *(snippet)* |
| **Visualize has the sub-tabs *Chart type / Refine / Annotate / Layout*** | separates "what chart" from "fine tuning" from "words on the chart" from "size" | same |
| **Resize the artboard by dragging its corner**, with the size shown live (also typed) | the size is direct manipulation, and the chart reflows | same |
| **A Data / Preview split with themes**: Flourish keeps a Data sheet and a Preview, and a theme editor holds organisation fonts, colours and logos | a lab style = a theme the lab applies to all figures | [Flourish layout settings](https://helpcenter.flourish.studio/hc/en-us/articles/9970333238415-How-to-change-the-layout-settings-of-your-charts) |
| **Statistics and graph in one tool, with multi-panel grids and an AI agent** (BioRender Graphing: "Graph Grid View"; the agent "guides you through uploading data, creating a graph, running analyses, and editing how your graph looks"; "we never read your data, change what your graph says") | the AI may restyle, never change data. BenchAnalyst's locked data marks already follow this rule | [BioRender Graphing](https://help.biorender.com/hc/en-gb/articles/35919896607517) *(snippet)* |
| **Chart-type switcher limited to valid forms** (a Canva "Style" option shows only "if your data can be presented in multiple ways") | prevents invalid charts | Canva (above) |

**For BenchAnalyst:**
- the "Show data as" switcher offers only forms valid for the panel's data: dots + mean / box / violin / bar + dots for groups; stacked bar / dots for composition;
- it previews each option as a thumbnail;
- pie and 3D are absent, or carry a warning.

### 5.3 Settings pages (Linear, Apple, Notion, Raycast)

| Pattern | Why it works | Source |
|---|---|---|
| **A few top-level groups by scope**: Linear has *Account / Features / Administration / Your teams*, and notifications organised by channel | users find a setting by *whose* it is | [Linear changelog, 18 Dec 2024](https://linear.app/changelog/2024-12-18-personalized-sidebar) |
| **A settings "homepage" that teaches** ("we approached our settings redesign like an onboarding experience"); separate "product settings that a product needs to get right by default" from preferences of taste | sensible defaults; fewer options exposed | [Linear: settings are not a design failure](https://linear.app/blog/settings-are-not-a-design-failure) *(read)* |
| **Fewer borders**: Linear's refresh "reduce[s] visual noise with fewer separators" | groups made by spacing and headings, not boxes, which matches the user's "fewer boxes" brief | [Linear design refresh](https://linear.app/now/behind-the-latest-design-refresh) |
| **Grouped (inset-grouped) forms** with headers and footers and extra space between groups; a full-height sidebar of categories; ⌘, opens settings | Apple's System Settings (Ventura) uses "a new interface style for control-heavy forms" | [HIG lists and tables](https://developer.apple.com/design/human-interface-guidelines/lists-and-tables), [HIG settings](https://developer.apple.com/design/human-interface-guidelines/settings), [WWDC22 10074](https://developer.apple.com/videos/play/wwdc2022/10074/) |

**For BenchAnalyst's Settings:**
- a left list: *Models · Figures (journal and lab style) · Statistics defaults · Data & privacy · About*;
- each page a single column of grouped rows (label left, control right, a one-line footer explaining it);
- a search field at the top that filters rows;
- "Advanced" rows collapsed;
- every row shows its default and a reset.

### 5.4 Spreadsheet-like labeling tables (Airtable, Notion, Google Sheets, Benchling, FlowJo)

| Pattern | Why it works | Source |
|---|---|---|
| **A fill handle** (drag the corner of a cell) that **stays inside its group** when the view is grouped | fast fill-down that can't leak into the next condition | [Airtable fill handle](https://support.airtable.com/hc/en-us/articles/208330098); community note on grouped views |
| **Bulk field actions**: select several columns and act on all of them; group the grid by those fields | bulk structure edits | [Airtable bulk field actions](https://support.airtable.com/docs/updating-multiple-fields-with-bulk-field-actions) |
| **AI fill as a column action, with a guard**: Notion AI autofill on a property; "Only fill this property if it is empty"; "Generate new options" for select fields as an explicit toggle | the AI proposes and never overwrites what was typed; new categories stay visible | [Notion AI for databases](https://www.notion.com/help/autofill) |
| **Select empty cells to trigger AI fill**: Sheets' "Fill with Gemini" (April 2026), started by selecting empty cells. Smart Fill needs ≥ 3 example rows and shows an outline of the range it can predict; click to accept, ✕ to reject | the user's selection *is* the scope; examples come first; accept or reject is per suggestion | [Smart Fill with Gemini](https://support.google.com/docs/answer/14226603), [Workspace update](https://workspaceupdates.googleblog.com/2026/04/effortlessly-automate-data-entry-in-Google-Sheets-using-Fill-with-Gemini.html) |
| **Fill a plate by position**: Benchling plate layouts use position lookups ("down columns or across rows"); FlowJo has keyword "Fill Down" | plate-aware filling (row A–H, column 1–12) | [Benchling plate stamp](https://help.benchling.com/hc/en-us/articles/27924038192397) |
| **Condition tagging as a spreadsheet** (Cytobank Sample Tag annotator) | metadata entered once, used by every plot | Cytobank notes (above) |

**For BenchAnalyst:**
- the Labeling table gets multi-row select, then a bulk-edit bar (*Set group… / Replicate type… / Control role…*);
- fill-down within a group;
- group-by condition;
- a composer chip "Fill empty cells from file names", whose suggestions are shown as ghost text, accepted per row or all at once;
- painting a plate map stays.

### 5.5 Parameter + live preview (Lightroom, Photoshop, Observable)

| Pattern | Why it works | Source |
|---|---|---|
| **Solo mode**: opening one panel closes the others (right-click a panel header → Solo Mode) | long inspectors stay short; focus | [Lightroom Develop basics](https://helpx.adobe.com/lightroom-classic/desktop/process-and-develop-photos/develop-module-tools.html) |
| **Double-click a slider's label to reset it**; `\` toggles before/after | cheap experimentation | [JKost Develop tips](https://jkost.com/blog/2024/07/an-overview-of-the-develop-module-in-lightroom-classic.html) |
| **The input drives the dependents reactively**: `viewof x = Inputs.range([0,100])`, and every cell that references `x` re-runs as the slider moves | parameter → result with no "Run" button for cheap steps | [Observable Inputs](https://observablehq.com/documentation/inputs/overview), [Inputs.range](https://observablehq.com/framework/inputs/range) |
| **The control sits next to its diagnostic**: Cytobank's scale editor has a preview plot inside the pop-up | every threshold is seen on its own data | Cytobank notes |

**For BenchAnalyst:**
- step cards with an editable key parameter (threshold, gate, curve model) show the thumbnail updating live while scrubbing;
- recomputing the whole pipeline waits for release or "Apply";
- `\` shows before/after on the figure;
- double-click resets a value.

---

## 6. Feasibility: paste a figure → "match this style"

### 6.1 What can be matched, and how reliably

| Attribute | Method | Reliability |
|---|---|---|
| Chart type (bar+dots, box, violin, line, scatter, heatmap, UMAP) | VLM classification | **High.** GPT-4o has 72.8 F1 on chart type in ChartMimic Direct; local Qwen2.5-VL-7B reaches about 87 on ChartQA (third-party figure) |
| Palette (categorical hex) | **classical**: mask white and near-grey anti-aliasing pixels, run k-means (k = 2–10, choose by silhouette) in CIELAB, rank by pixel share, then **snap to the nearest known palette** (Okabe–Ito, Tol, NPG, viridis) by ΔE2000 | **High** for flat fills; medium with alpha or overlap. VLMs are weakest here (GPT-4o 64.9 F1 on colour) |
| Background, gridlines, spines (box vs L), tick direction | classical: Hough line detection, then the longest horizontal and vertical segments near the plot edges, then the short perpendicular segments on the axis (in or out); periodic faint lines = grid | High for presence; medium for tick direction |
| Aspect ratio, panel grid, panel-letter position and case | bounding boxes + OCR of single letters at the panel corners | High |
| Legend vs direct labels, legend position | VLM, plus text-role classification from box geometry ([Poco & Heer 2017](https://idl.uw.edu/papers/reverse-engineering-vis)) | High |
| Points shown, jitter or beeswarm, mean line vs bar, error-bar caps | VLM description + marker blob detection | Medium. The **meaning** (SD vs SEM) cannot be read from pixels; ask the user or take it from our own data |
| Relative type sizes (title : axis : tick) | OCR box heights, as ratios | Medium. **Absolute pt only if the printed width is known** (ask "this was 89 mm wide?") |
| Font family | serif vs sans classification only; map onto the preset's font stack | **Low.** Don't promise "Helvetica vs Arial" |
| Line widths and marker sizes | stroke-width estimate from distance transforms, relative to the figure width | Medium-low (resampling and JPEG) |
| Colour mappings for continuous scales | read the colourbar pixels and fit them to known colormaps ([Poco, Mayhua & Heer 2018](https://idl.uw.edu/papers/extracting-color-mappings)) | Medium-high when a colourbar is present |

Benchmark context:
- **ChartMimic** (ICLR 2025, [arXiv 2406.09961](https://arxiv.org/abs/2406.09961)): 4,800 figure–instruction–code triplets. GPT-4o scores 82.2 on direct mimic and 61.6 on customised mimic.
- Per-dimension numbers for GPT-4o on Direct, from a later re-evaluation ([PrismaCoder appendix](https://arxiv.org/pdf/2610.20538), *(3rd-party)*): text 81.1, layout 86.7, chart type 72.8, **colour 64.9**.
- **DePlot** ([ACL Findings 2023](https://aclanthology.org/2023.findings-acl.660)) does plot → table, which we don't need: we never take data from the pasted figure.
- Local VLM option: [Qwen2.5-VL tech report](https://arxiv.org/abs/2502.13923).

### 6.2 Recommended pipeline (local-first)

1. **Classical pass** (fast, deterministic; OpenCV + scikit-learn): palette (top-k hex + pixel share), background colour, aspect ratio, panel boxes, spines, grid and tick direction, OCR boxes with relative sizes.
2. **VLM pass** (local Qwen-VL class model) with a **strict JSON schema** of *style tokens only*:
   ```json
   {
     "chart_type": "dots_mean",
     "show_points": true,
     "summary": "mean_line",
     "error_bar": "present",
     "legend": "direct",
     "panel_label_case": "lower",
     "panel_label_bold": true,
     "gridlines": false,
     "spines": "left_bottom",
     "font_class": "sans",
     "background": "white"
   }
   ```
   Pass the classical measurements *into* the prompt as hints, so the model reconciles them rather than guessing.
3. **Map onto the app's style** (palette name or custom hex list, `show_points`, data form, legend mode, label case, relative text sizes). **Journal preset limits always win**: a 9 pt pasted style on a Nature preset is clamped to 7 pt, and the figure check says so.
4. **Show a diff card**: "Matched: palette ≈ Tol muted (ΔE 3.1) · dots + mean · no grid · direct labels · lowercase bold panel letters. Not matched: font (shown as Arial), error-bar meaning (yours: SD)." Offer *Apply* and *Apply to all panels*, with undo.
5. **Never import data, text or images** from the pasted figure. Style tokens only, which also avoids copying someone else's figure.

---

### Source index

For quick verification. All URLs were accessed 2026-11-30.

- Journal specs: [Nature final submission](https://www.nature.com/nature/for-authors/final-submission) · [Nature figure guide](https://research-figure-guide.nature.com/figures/preparing-figures-our-specifications/) · [Nature panels/export](https://research-figure-guide.nature.com/figures/building-and-exporting-figure-panels/) · [Nature image integrity](https://www.nature.com/nature-portfolio/editorial-policies/image-integrity) · [Nature reporting summary](https://www.nature.com/documents/nr-reporting-summary-flat.pdf) · [Cell Press figure guidelines](https://www.cell.com/figureguidelines) · [Cell Reports final files](https://www.cell.com/pb-assets/journals/EM/MasterFFCs/CELREPFFC-1750868285900.pdf) · [Science initial MS](https://www.science.org/content/page/instructions-preparing-initial-manuscript) · [Science Advances figure guide 2026](https://www.science.org/cms/asset/76887697-528f-4a22-afea-cee904504e76/sciadv_guide_to_preparing_figures_2026.pdf) · [PLOS ONE figures](https://journals.plos.org/plosone/s/figures)
- Data presentation: [Weissgerber 2015](https://pmc.ncbi.nlm.nih.gov/articles/PMC4406565/) · [SuperPlots](https://pmc.ncbi.nlm.nih.gov/articles/PMC7265319/) · [Cossarizza 2021](https://pmc.ncbi.nlm.nih.gov/articles/PMC11115438/) · [Schmied 2023](https://www.nature.com/articles/s41592-023-01987-9) · [MIQE 2.0](https://www.gene-quantification.de/bustin-et-al-miqe-2.0-clinical-chemistry-2025.pdf) · [Heumos 2023](https://www.nature.com/articles/s41576-023-00586-w)
- Colour: [Wong 2011](https://www.nature.com/articles/nmeth.1618) · [Paul Tol](https://sronpersonalpages.nl/~pault/) · [cividis](https://pmc.ncbi.nlm.nih.gov/articles/PMC6070163) · [Crameri 2020](https://pmc.ncbi.nlm.nih.gov/articles/PMC7595127)
