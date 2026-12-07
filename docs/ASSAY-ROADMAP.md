# Analyses worth adding, and the files biology experiments produce (2026-12-02)

BenchAnalyst covers these assays today (`docs/CAPABILITIES.md`):
- flow cytometry;
- ELISA;
- plate reader: dose-response, protein assays, dual luciferase, and kinetics with Vmax, lag, growth rate and doubling time;
- qPCR;
- western blot;
- IHC/IF, in 2-D and 3-D;
- scRNA-seq;
- group statistics.

This file ranks what to add next, and lists the files each kind of experiment produces.

**Built since (2026-12-02/03):** multiplex immunoassays, survival and tumour growth, DNA gel sizing, bulk RNA-seq, proteomics and calcium imaging are now built-in assays (`docs/CAPABILITIES.md` 2c-2g; validation in `eval/PUBLIC-VALIDATION.md` sections 6-11). Seahorse XF runs as the custom-step demo, not yet as a vetted tool.

## How the list is ranked

1. **How many wet labs run it.**
2. **What it reuses.** For example: plate maps, curve fits, object counting, group statistics and mixed models, scRNA's pseudobulk DE.
3. **Whether public data with a known answer exist to validate it.** Nothing is called validated without such data, as for the current assays (`eval/PUBLIC-VALIDATION.md`).
4. **What can go wrong silently that a check can catch.** These checks are BenchAnalyst's value over a script. If an analysis has no such failure modes, a plain script does just as well.

### The path for a new analysis

A new analysis follows four steps:
1. It starts as a **custom step**: sandboxed code the scientist reviews, labelled "not validated" in the report.
2. It is shared as a **workflow** (`.bawf`).
3. When labs use it often, it becomes a **built-in tool**. Built-in tools get checks, a review card, a methods paragraph and a public-data validation.
4. The demand signal is which custom steps people keep and share.

## 1. Analyses worth adding

Size: S is a few days, M one to three weeks, L more.

### Next: mostly reuse of existing tools

| # | Analysis | Who runs it | Reuses | Checks that matter | How to validate | Size |
|---|---|---|---|---|---|---|
| 1 | **Multiplex immunoassays**: Luminex xMAP / Bio-Plex, MSD, LEGENDplex beads read on a flow cytometer | immunology, clinical samples, cytokines | ELISA 4PL/5PL fits, quantifiable range and plate map; LEGENDplex adds FCS reading and gating | low bead counts per region; each analyte's standard-curve recovery; hook effect at high concentrations; values outside the range reported as <LLOQ / >ULOQ, never extrapolated | recovery on kit standards, dilution linearity; agreement with the vendor software's concentrations on its example files | S–M |
| 2 | **Survival and in vivo tumour growth**: Kaplan–Meier, log-rank, Cox; tumour volume (L×W²/2), tumour growth inhibition, per-animal growth by mixed model | cancer biology, any animal study | group statistics, mixed model, figure system | censoring coded backwards; animals removed at a humane endpoint silently dropped, which inflates late group means; unequal starting volumes; proportional hazards violated (Schoenfeld residuals); too few animals per group; ARRIVE items missing | numerical agreement with R `survival` on its bundled data sets (`lung`, `veteran`); Python library: lifelines (MIT) | S |
| 3 | **Seahorse XF**: Mito Stress Test, Glycolytic Rate, ATP rate | metabolism, immunometabolism | plate map, outlier screen, group statistics (the custom-step demo prototypes it) | background wells; no response to oligomycin or FCCP (failed injection); negative or drifting baselines; missing normalisation (cells or protein); edge wells | agreement with Agilent's report generator on its example files | S |
| 4 | **Sanger verification and CRISPR edit calling** | every molecular biology lab: plasmids, clones, knockouts | little, but small | low-quality ends (Phred); reference on the wrong strand; mixed peaks (a mixed clone or population); for edits, decomposition of mixed traces into indels (TIDE/ICE-style) with the fit's R² | plasmids of known sequence; for edits, published examples with amplicon-sequencing truth; reader: Biopython (`.ab1`, GenBank, SnapGene `.dna`) | S–M |
| 5 | **DNA gel band sizing**: PCR genotyping, colony PCR, digests | mouse colonies, cloning | western lane detection and lane profiles; adds a ladder fit (log bp against migration) and genotype calls from expected band sizes | ladder not recognised; smiling lanes; saturated bands; a band in the no-template control; an unexpected band size | gels with known genotypes | S |
| 6 | **Colony formation / clonogenic survival** | radiation and drug response | `ihc_count_objects` (blobs); adds plating efficiency, surviving fraction, linear-quadratic fit | merged colonies; colony size cutoff (≥ 50 cells); colonies at the plate edge; plating efficiency of controls | counts against hand counts on public colony images | S |
| 7 | **Vendor microscopy files**: a reader, not an analysis, but the largest gap in imaging | every imaging lab: people hold `.czi`/`.nd2`/`.lif`, not TIFF | every image tool | pixel size and channel names read from the file instead of typed by hand; bit depth kept | open the same images as TIFF and as vendor files, and compare results | S (readers); M (whole-slide tiling) |

Small additions to existing tools:
- **Michaelis–Menten** (Km, Vmax across substrate concentrations, from the per-well rates the kinetic tool already makes).
- **IncuCyte metric exports** (confluence or object count per well over time) into the kinetic tool.
- **FlowJo workspace import** (FlowKit reads FlowJo 10 `.wsp`), to compare BenchAnalyst's gates with the scientist's own.

### Then: high value, new domains (weeks each)

| # | Analysis | Reuses | Checks that matter | How to validate | Size |
|---|---|---|---|---|---|
| 8 | **Bulk RNA-seq from counts**: alignment stays on a server, e.g. nf-core/rnaseq | scRNA's pseudobulk DE (limma-trend, NB GLM), sample sheet, group machinery; adds transcript-to-gene aggregation (Salmon, kallisto), DE with shrinkage (pydeseq2), GSEA/ORA | TPM or normalised values given as counts; sex mismatch with the sheet (XIST vs chrY genes); batch confounded with condition; fewer than 3 replicates; low depth; duplicated samples (correlation ≈ 1); gene names mangled by Excel (SEPT2, MARCH1 turned into dates); gene-set licences (KEGG is restricted) | SEQC/MAQC samples A and B with ERCC spike-ins at known ratios; agreement with DESeq2/edgeR | M |
| 9 | **Proteomics from search results**: MaxQuant, DIA-NN, FragPipe, Spectronaut | group statistics; adds contaminant and decoy filtering, missing-value handling (MNAR vs MAR imputation, with a sensitivity check), normalisation, moderated tests, volcano plots | contaminant and keratin fraction; missingness confounded with group; one sample with few identifications; hits driven by imputed values | mixed-species benchmarks (human/yeast/E. coli at known ratios, LFQbench-style) on PRIDE | M |
| 10 | **Spatial transcriptomics**: Visium and Xenium first | scRNA QC, clustering and annotation; adds spatial neighbours, domains, spot deconvolution | spots off the tissue; image misaligned with spots; domains that follow the capture area's edges | the 12 DLPFC Visium sections with manual cortical-layer annotations (spatialLIBD); links to the SEA-AD layer work | L |
| 11 | **Pooled CRISPR screens** | sample sheet, group statistics; adds guide counting, normalisation, gene scores (RRA/MLE-style) | Gini index (skewed libraries); zero-count guides; poor separation of core-essential genes as a QC gate; too little coverage per guide | published screens with reference essential and non-essential gene sets (Hart et al.) | M |
| 12 | **Patch-clamp electrophysiology** | figure system, group statistics; adds passive properties, AP features, rheobase, f–I and I–V curves | series resistance changing > 20%; unstable holding current; wrong units or gain; liquid-junction correction not stated | Allen Cell Types Database NWB files and their computed features; readers: pyABF (MIT), pynwb | M |
| 13 | **Calcium imaging** | image loading, 3-D/time handling; adds motion correction, ROIs, ΔF/F, event rates | bleaching; motion; neuropil contamination; ROIs that are not cells | Neurofinder labelled data. Licences: suite2p is GPL-3 and CaImAn GPL-2, which matters for distribution | L |

### Later or niche

- **Flow cytometry:**
  - spillover from single-stain controls;
  - spectral unmixing (Cytek, Sony);
  - FlowSOM/UMAP for high-dimensional and mass cytometry panels;
  - rare populations below 1%.
- **ATAC / ChIP / CUT&RUN**, starting from peaks and bigWig: FRiP, replicate peak overlap, differential binding.
- **Metabolomics / lipidomics** feature tables.
- **Behaviour**: DeepLabCut pose files, EthoVision / ANY-maze exports; open field, elevated plus maze, water maze.
- **Nucleic-acid QC**: Bioanalyzer / TapeStation (RIN/DIN) from their CSV exports.
- **Whole-slide histology scoring**: H-score, tiling, region annotation.
- **Wound healing and live-cell image time series**: these need time-series image loading. Only z-stacks are supported today.

## 2. The files biology experiments produce

The rule for scientists: **give BenchAnalyst the instrument's data export, not a picture or a summary of it.**

Most wrong analyses start with a lossy file:
- an 8-bit JPEG or a screenshot of a blot or gel;
- a FlowJo statistics table instead of the FCS files;
- TPM given as counts;
- a spreadsheet that has turned gene names into dates.

Each of these can be detected, and BenchAnalyst should say so rather than analyse it.

Columns:
- **Native**: what the instrument or software saves.
- **Export to ask for**: what to give BenchAnalyst.
- **Open standard**: the vendor-neutral format and reporting standard.
- **Read today**: whether BenchAnalyst reads it now.

Licences are noted where they affect shipping a reader.

| Experiment | Native (instrument / software) | Export to ask for | Open standard | Read today | Python readers |
|---|---|---|---|---|---|
| Flow / spectral / mass cytometry | FCS from the cytometer; FlowJo `.wsp` workspaces; CyTOF also writes `.imd` raw | FCS 3.0/3.1 files, one per sample, with $SPILLOVER; spectral: the raw and the unmixed FCS | FCS (ISAC), Gating-ML 2.0, MIFlowCyt | FCS yes; `.wsp` no | FlowIO, FlowKit (BSD-3; reads FlowJo 10 `.wsp` and Gating-ML) |
| Plate readers (absorbance, fluorescence, luminescence, kinetics) | BioTek Gen5 experiments (`.xpt`), SoftMax Pro documents (`.sda`), Tecan Magellan / SparkControl, BMG MARS, PerkinElmer EnVision | `.xlsx`/`.txt`/`.csv` plate grids or long tables, with the plate map | none in common use | yes (grid, long, Gen5/SoftMax/Magellan layouts; `.xls` needs xlrd) | pandas, openpyxl |
| qPCR | QuantStudio `.eds`, Bio-Rad CFX `.pcrd`, Roche LightCycler `.ixo`, Qiagen Rotor-Gene `.rex` | RDML, or the results export (QuantStudio `.xlsx`/`.txt`, CFX `.csv`/`.xlsx`, LC480 text) with amplification and melt data | RDML (MIQE) | yes for RDML and the exports; vendor project files no | built-in reader (`assays/qpcr_io.py`) |
| ELISA | plate reader files | as plate readers | none | yes | — |
| Multiplex immunoassays | Luminex xPONENT, Bio-Plex Manager, MSD Discovery Workbench; LEGENDplex as FCS | xPONENT output CSV (median MFI and bead count per region); Bio-Plex `.xlsx`; MSD `.txt`/`.csv`; LEGENDplex FCS | none | yes: xPONENT CSV, Bio-Plex, MSD, long tables, LEGENDplex FCS (`docs/CAPABILITIES.md` 2e); vendor binaries (`.lxb`, `.rbx`, MSD `.dat`) no | pandas; FlowIO for LEGENDplex |
| Seahorse XF | Agilent Wave `.asyr` | Wave's Excel export (rates per well and measurement, plus the group layout) | none | no | pandas, openpyxl |
| Western blot | Bio-Rad Image Lab `.scn`, LI-COR Image Studio, Cytiva ImageQuant / Typhoon `.gel`, Azure | **16-bit uncompressed TIFF** of the raw scan, not the annotated export. A Typhoon `.gel` stores square-root-encoded values that must be linearised | none | TIFF/PNG yes (8-bit and film are flagged) | tifffile (BSD) |
| DNA / RNA gels | gel documentation systems (Bio-Rad Gel Doc `.scn`, others TIFF) | 16-bit TIFF, ladder included | none | yes: sizing and genotype calls (`docs/CAPABILITIES.md` 2f); Bio-Rad `.scn` no | tifffile |
| Microscopy (widefield, confocal, high-content) | Zeiss `.czi`, Nikon `.nd2`, Leica `.lif`/`.lof`, Evident/Olympus `.oir`/`.vsi`, Imaris `.ims`, MetaMorph `.stk`; Opera/Operetta (Harmony: TIFF + `Index.xml`), ImageXpress (TIFF + `.HTD`) | OME-TIFF with pixel size and channel names, or the vendor file once readers exist | OME-TIFF, OME-Zarr (NGFF), REMBI | TIFF/OME-TIFF/PNG/JPG and z-stacks yes; vendor files no | tifffile, bioio and plugins, nd2 (BSD-3); Bio-Formats (Java, GPL) covers about 160 formats |
| Whole-slide pathology | Aperio `.svs`, Hamamatsu `.ndpi`, 3DHISTECH `.mrxs`, Leica `.scn` (same extension as Image Lab, a different format), Philips `.isyntax`, Roche `.bif` | the scanner file | DICOM WSI, OME-TIFF pyramids | detected; not read (no tiling yet) | OpenSlide (LGPL-2.1), tiffslide (BSD-3) |
| Live-cell imaging (IncuCyte) | IncuCyte archive | metric export per well over time (`.txt`/`.csv`); images as TIFF | none | no (fits the kinetic tool once read) | pandas |
| scRNA-seq | FASTQ, then Cell Ranger outputs | `filtered_feature_bc_matrix/` (`.mtx` + `.tsv.gz`) or `.h5`; `.h5ad`; `.loom`; Seurat `.rds` converted to `.h5ad` | AnnData `.h5ad`, MuData `.h5mu` | `.h5ad`, 10x `.mtx`/`.h5`, `.loom` yes; `.rds` no (needs R) | scanpy, anndata (BSD-3) |
| Spatial transcriptomics | Space Ranger outputs (Visium), Xenium outputs, CosMx, MERSCOPE | Visium: `filtered_feature_bc_matrix.h5` + `spatial/` (tissue positions, `scalefactors_json.json`, images); Xenium: `transcripts.parquet`, `cells.parquet`, `cell_feature_matrix.h5`, `morphology.ome.tif` | SpatialData (`.zarr`) | no | squidpy (BSD-3), spatialdata |
| Bulk RNA-seq | FASTQ, then BAM | gene counts: featureCounts `.txt`, STAR `ReadsPerGene.out.tab`, Salmon `quant.sf`, kallisto `abundance.tsv`/`.h5`, RSEM `.genes.results`, nf-core/rnaseq count tables; plus the GTF that was used | MINSEQE (GEO) | yes: featureCounts, STAR, Salmon, kallisto, RSEM, nf-core tables, matrices (`docs/CAPABILITIES.md` 2g); FASTQ/BAM no | pandas, pydeseq2 (MIT) |
| Genomics / epigenomics | FASTQ, BAM/CRAM | VCF/BCF (variants), BED/narrowPeak (peaks), bigWig/bedGraph (tracks) | SAM/BAM/CRAM, VCF, BED (GA4GH, UCSC) | no | pysam (MIT), pyBigWig (MIT) |
| Sanger sequencing and plasmids | sequencer `.ab1` (also `.scf`) | `.ab1` traces plus the reference as GenBank `.gb`, SnapGene `.dna` or FASTA | FASTA, GenBank | no | Biopython |
| Pooled CRISPR screens | FASTQ | guide count tables (MAGeCK `count.txt` style) plus the library file | none | no | pandas |
| Proteomics | Thermo `.raw`, Bruker `.d` folders, Sciex `.wiff`/`.wiff2` | search results: MaxQuant `proteinGroups.txt`/`evidence.txt`, DIA-NN report (`.tsv`, `.parquet` in recent versions) and `pg_matrix`, FragPipe `combined_protein.tsv`, Spectronaut reports | mzML, mzTab (MIAPE, ProteomeXchange) | yes: MaxQuant, DIA-NN, FragPipe, Spectronaut protein tables (`docs/CAPABILITIES.md` 2g); raw files and mzML no | pyteomics, pymzml |
| Metabolomics / lipidomics | vendor raw; Bruker NMR folders | feature tables from MS-DIAL / MZmine / Compound Discoverer (`.csv`); raw as mzML; NMR as JCAMP-DX | mzML, JCAMP-DX (MetaboLights) | no | pyteomics, nmrglue |
| Electrophysiology | Axon `.abf`, HEKA `.dat`, Intan `.rhd`/`.rhs`, Spike2 `.smr`/`.smrx`, Open Ephys | the native files with units and gains, or NWB | NWB | no | pyABF (MIT), pynwb, Neo (BSD-3) |
| Calcium imaging | ScanImage TIFF, `.nd2`/`.czi` time series | TIFF stacks with frame rate; or suite2p outputs | NWB, OME-TIFF | yes for OME/ImageJ TIFF movies, ScanImage TIFFs, plain multi-page TIFFs and one file per frame (`docs/CAPABILITIES.md` 2d); `.nd2`/`.czi`, NWB and suite2p outputs no | tifffile; suite2p (GPL-3) |
| Behaviour | video (`.mp4`/`.avi`) | DeepLabCut `.h5`/`.csv` pose; EthoVision / ANY-maze `.xlsx`/`.csv` exports | NWB (behaviour) | no | pandas |
| Nucleic-acid QC | Bioanalyzer, TapeStation | exported CSV tables (sizes, RIN/DIN), not the PDF report | none | no | pandas |
| Survival / in vivo measurements / clinical | lab spreadsheets, REDCap, colony databases | one row per animal (or subject) and time point: id, group, date, measurement, event, censoring | ARRIVE (animals), CDISC (clinical) | yes (CSV/XLSX; survival and tumour growth, `docs/CAPABILITIES.md` 2c) | pandas, statsmodels (BSD-3), lifelines (MIT) |
| Sample metadata (all experiments) | lab sheets, LIMS | the start sheet (`.csv`/`.xlsx`): sample, condition, replicate, batch, file | ISA-Tab | yes (start sheet) | — |
