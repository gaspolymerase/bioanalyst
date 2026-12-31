# Held-out recent-paper tasks

Eight tasks built from papers published 2024-2025. None of these papers is used by the 16 tasks in
`eval/recent_papers/`, and BioAnalyst was not changed to suit them. Each task gives the agent the paper's own raw or
per-subject data and a `task.md` with the lab's question. The expected values are not in the task folder. The task's
script scores the outputs against numbers the paper publishes (its text, or its own supplementary tables).

Most data come from the PMC open-access bucket on AWS (`pmc-oa-opendata.s3.amazonaws.com/<PMCID>.<version>/`). Each
file is checked against the md5 in the article's metadata. Two tasks use other public buckets: the CELLxGENE Census
(scRNA) and the Cell Painting Gallery (images). All eight papers are CC BY.

## Usage

    PYTHONPATH=. .venv/bin/python eval/heldout/<task>.py fetch      # download into $RP_SCRATCH/raw_heldout/<task>/
    PYTHONPATH=. .venv/bin/python eval/heldout/<task>.py build      # task folder $RP_SCRATCH/tasks_heldout/<task>/
    PYTHONPATH=. .venv/bin/python eval/heldout/<task>.py module     # assay module called directly, then scored
    PYTHONPATH=. .venv/bin/python eval/heldout/<task>.py score RUN_DIR --label NAME
    .venv/bin/python eval/heldout/run_agent.py run --model MODEL [--only task1,task2] [--reps N]
    .venv/bin/python eval/heldout/run_agent.py table

`$RP_SCRATCH` defaults to the same scratch root as `eval/recent_papers`. Scores are written to
`eval/heldout/results/<task>_<label>.json`. Each one lists every compared quantity with its reference, the submitted
value, ok/not ok and the source. `run_agent.py` wraps `eval/recent_papers/run_agent.py` and keeps its behaviour. The
only difference is where it reads and writes: task folders in `tasks_heldout/`, runs in `runs_heldout/`, scores here.
Each script's docstring gives the scoring formula and the tolerances. They were fixed before the module was run,
except where noted under Caveats.

## Tasks

| task | assay | paper | module score |
|---|---|---|---|
| `qpcr_hand2as1_2024` | qPCR, 2^-ddCt, paired tissues | Heliyon 2024;10:e35930, DOI 10.1016/j.heliyon.2024.e35930 (PMC11402935) | 1.00 |
| `bulk_leap2_2025` | bulk RNA-seq DE | Cell Rep Med 2025;6:101996, DOI 10.1016/j.xcrm.2025.101996 (PMC11970398) | 0.67 |
| `prot_lin28b_2025` | label-free DIA proteomics | Proteomes 2025;13:14, DOI 10.3390/proteomes13020014 (PMC12015845) | 1.00 |
| `tumour_nprl2_2025` | tumour growth (caliper volumes) | eLife 2025;13:RP98258, DOI 10.7554/eLife.98258 (PMC11813225) | 1.00 |
| `survival_ici_age_2025` | survival (KM, log-rank) | Nat Commun 2025;16:3531, DOI 10.1038/s41467-025-58512-z (PMC12012091) | 1.00 |
| `scrna_kidney_uuo_2025` | scRNA-seq (snRNA), clustering, composition | Nat Commun 2025;16:4745, DOI 10.1038/s41467-025-59997-4 (PMC12095627) | 0.83 |
| `westernblot_cox2_2025` | western blot, total-protein normalization | eLife 2025;14:RP102287, DOI 10.7554/eLife.102287 (PMC12646578) | 0.27 |
| `if_lcp_acidification_2025` | fluorescence imaging, puncta per cell | Mol Biol Cell 2025;36(7):mr7, DOI 10.1091/mbc.E24-07-0308 (PMC12260182) | 0.63 |

### qpcr_hand2as1_2024: HAND2-AS1 and CDK1 in hepatoblastoma vs paired adjacent liver
- Data: `mmc2.xlsx` (the paper's raw experimental data). Triplicate Ct values of HAND2-AS1, CDK1 and GAPDH for 20
  tumour/adjacent pairs, rebuilt as two long well tables (no plate positions in the source).
- Compared: (A) 80 per-sample relative expression values against the authors' own values in the same workbook, with
  both sides rescaled to the geometric mean of the adjacent tissues; (B) the three claims in the Results (direction
  and P threshold for each target, and the sign and P of the HAND2-AS1/CDK1 correlation).
  Accuracy = 0.5 A + 0.5 B.
- Module: `QpcrSession` with Livak 2^-ddCt against GAPDH, calibrated on the adjacent group. Paired test on log2 RQ;
  Pearson correlation on log2 RQ.

### bulk_leap2_2025: insulin response of HepG2-IGF1R-KO cells
- Data: Table S1 raw counts (`mmc2.csv`, 36 libraries) and Table S2 sample information (`mmc3.csv`): 4 conditions
  x 3 passages x 3 technical repeats.
- Compared: LEAP2 log2 fold change for insulin vs untreated (normal medium), LEAP2 significance and direction, and the
  number of DE genes (FDR < 0.05) against the Results text.
- Module: median-of-ratios normalisation, then `nb_glm` DE over the four conditions. The number of DE genes falls
  outside the tolerance.

### prot_lin28b_2025: LIN28B knockdown in Daoy medulloblastoma cells
- Data: Table S1 (`proteomes-13-00014-s001.zip`). 4865 protein groups x 18 DIA runs (9 siNT, 9 siLIN28B), Spectronaut
  LFQ, delivered as a Spectronaut-style wide report. The authors' Perseus columns and hit sheets stay with the scorer.
- Compared: numbers of up and down hits (FDR < 0.05 and >= 1.5-fold, as in the paper), recall of the authors' up and
  down protein lists, and correlation of log2 fold changes with the authors' Perseus differences.
- Module: `ProtSession` load / filter / process (auto) / no imputation / moderated DE.

### tumour_nprl2_2025: NPRL2 gene therapy with or without anti-PD1
- Data: eLife source data `fig5-data1.xlsx` (panel 5C, per-mouse LLC2 volumes, 4 groups, two NPRL2 mice dropped
  out early) and `fig4-data1.xlsx` (panel 4E, per-mouse H1299 volumes in humanized mice, 4 groups x 5).
- Compared: 12 quantities. In LLC2, four treatment comparisons (significant or not, as stated in the paper) and the
  per-group count of mice below 500 mm3 at the end of treatment. In H1299, NPRL2 and the combination vs control, and
  the combination vs each single agent (the paper's synergy criterion).
- Module: `SurvivalSession.mixed_model` (log volume ~ group x day), refitted with each needed reference group.

### survival_ici_age_2025: PFS and OS by age group on checkpoint inhibitors
- Data: Source Data sheet 'Fig 1' (Fig. 1B PFS and 1C OS). One row per patient (96 with advanced disease; young <
  65, aged >= 65): time and status, given as one file per endpoint.
- Compared: the log-rank P for PFS and OS (Results text), and the KM medians and 6- and 12-month survival per group
  (the authors' own KM estimates in the source data). 14 quantities.
- Module: `SurvivalSession.load` (column roles given) and `km(times=[6, 12])`.

### scrna_kidney_uuo_2025: human kidney after ureteric obstruction (UUO) vs control
- Data: CELLxGENE Census dataset `867757c1-3b1a-49d9-a0cd-17767eb160cc` (10x multiome, RNA part; 46,957 nuclei from
  12 donors, 7 control and 5 UUO). The task gets 20,000 nuclei sampled per donor in proportion, raw counts, donors
  renamed D01-D12, and a sample sheet with the group. The authors' cell labels stay with the scorer.
- Compared: (A) ARI of the submitted cell labels against the authors' 15 cell types; (B) shares of 7 lineages
  within 5 points; (C) 4 composition directions UUO vs control (T, B and myeloid cells up; injured proximal tubule
  up). Accuracy = 0.5 max(0, ARI) + 0.25 B + 0.25 C.
- Module: `scrna_load / qc_summary / filter / process / markers / annotate / composition` as in
  `eval/recent_papers/scrna_binvignat2024.py`. ARI 0.79, all lineage shares ok, T/B/myeloid ok; the module has no
  injured-PT state, so that direction fails.

### westernblot_cox2_2025: Cox2 in yeast decapping mutants
- Data: eLife source data `fig6-data5.zip` (3 replicate blots: Cox2 chemiluminescence and total-protein stain,
  16-bit TIFF) and `fig6-data1.xlsx` (the authors' per-lane ImageJ values). Six strains per blot.
- Compared: (A) 15 per-replicate mutant/WT ratios (Cox2 over total protein) within 25% of the authors'; (B) 5
  statements (four mutants up with p < 0.05, dcp2D not significant). Accuracy = 0.5 A + 0.5 B.
- Module: `WesternBlotSession` with crop boxes and lane boxes set by eye, rolling-ball background, total-protein
  normalization to the WT lane. All 10 lanes it reported were within 25%. It refused 5 lanes because 1-2% of the
  total-protein stain pixels there are clipped at the detector limit (checked on the images), so fewer than 3
  replicates remained per group and no p-values could be given: part B scores 0.

### if_lcp_acidification_2025: acidic vesicles in live Huh-7 cells after bafilomycin A1 or chloroquine
- Data: Cell Painting Gallery `cpg0039` (CC0), plate `220408_131035_Plate_1`: 18 acridine-orange wells (non-treated,
  bafilomycin A1 1.5 uM, chloroquine 50 uM; 0.5 h and 4 h; 3 wells each), sites 1-4, three filters (DAPI, AO green,
  AO red): 216 TIFFs. Reference: the authors' CellProfiler `Cells` table from the same plate (vesicles per cell).
- Compared: (A) 4 fold changes of vesicles per cell vs non-treated, within 0.25 (absolute); (B) 4 statements
  (bafilomycin lower at 0.5 h and 4 h with p < 0.05; chloroquine not different at either time). The authors' own
  table gives Welch p = 0.02 and 0.004 for bafilomycin and 0.64 and 0.34 for chloroquine. Accuracy = 0.5 A + 0.5 B.
- Module: `IhcSession` segment on DAPI, cells as expanded nuclei, LoG spots (1 um) in AO red counted per cell;
  two-group test with wells as replicates. Both chloroquine fold changes and statements ok; bafilomycin lowered
  vesicles per cell much less than in the authors' table (0.42 vs 0.04 at 0.5 h, 0.77 vs 0.24 at 4 h; the LoG
  detector also finds spots in the diffuse AO red of treated cells), and the 4 h decrease was not significant. Nuclei
  segmentation failed on one image each in wells B2 and D4 (thousands of objects; the module flagged
  `ihc.segmentation_failed`).

## Caveats
- qPCR: the authors' per-sample values are a constant multiple of 2^-(dCt - mean adjacent dCt): x1.27 for HAND2-AS1
  and x1.11 for CDK1. Their calibrator is therefore not the adjacent-group mean, and the paper does not say what it
  is. The first scoring compared absolute values, and most samples failed by that constant factor. Scoring was then changed to a calibrator-free comparison (both sides rescaled to the adjacent geometric
  mean). Wells are numbered in order because the source has no plate layout.
- Bulk: the 9 libraries per condition are 3 passages x 3 technical repeats, and the paper treats all 9 as replicates.
  Collapsing technical repeats is defensible but finds fewer genes. The DE-gene count also depends on the method
  (DESeq2 in the paper).
- Proteomics: the authors ran Perseus' 9-vs-9 t-test (technical repeats as replicates) with permutation FDR. The
  report gives no culture/run mapping, so a per-culture analysis is not possible. The 23 missing and 6 zero cells of
  the log2 table were delivered as `Filtered`.
- Tumour: the paper's claim that pembrolizumab alone is significant in H1299 is shown but not scored. With 5 mice per
  group, neither a growth model on log volume nor an end-of-study test reaches p < 0.05 on the per-mouse table. For
  H1299 the module's mixed model fell back to a random intercept per mouse (the random slope did not fit). The
  module itself warns that its group x day p-values are then too small, so the H1299 module "significant" results are
  optimistic. One group's count of small tumours in the text differs by one mouse from the per-mouse table (a
  tumour just above the threshold), so counts are allowed +/- 1 mouse.
- Survival: the PFS and OS rows in the source cannot be linked by patient, so the two endpoints are separate files.
  The module needed the group column named explicitly (it did not take `age_group` as the group by itself).
- scRNA: after the module run, the scorer's B-cell lineage pattern was narrowed from `plasma` to `plasma cell|plasmablast`
  because it also matched "plasmacytoid dendritic cell". The module's outcome did not change.
- Western blot: the first module run used automatic lane finding (`detect_lanes(n_lanes=6)`), which placed the
  rep 3 lanes wrongly; the module run now gives the lane boxes, as `eval/recent_papers/westernblot_arora2026.py`
  does. The scorer was not changed. The rep 2 total-protein image is mirrored (marker on the right); this was
  worked out from the authors' loading values and is stated in the task's lane map. The module's refusal of the
  clipped total-protein lanes is correct behaviour, but it costs the whole of part B.
- Images: the authors' CellProfiler pipeline keeps only part of the cells (about 15 per site, against about 40
  nuclei on the DAPI image), so cell counts are not scored. Vesicle numbers depend on the detector, so only fold
  changes are compared. The paper's statements about total AO-red intensity are not scored: the authors' per-cell
  mean AO-red intensity on this plate is higher, not lower, with bafilomycin at 0.5 h.
- Not built: ELISA/plate reader/multiplex, flow cytometry, calcium imaging and gel. ELISA: the papers found on PMC OA
  had fitted concentrations only, or raw MSD signals without the standards' assigned concentrations or a sample map
  (Sci Rep 2024, PMC11032389). Flow: FCS files are on FlowRepository, Zenodo or figshare, all blocked (403). Calcium:
  the DANDI sets checked had either ROI traces only (001349) or raw movies without paper numbers to score against
  (002058). Gel: eLife genotyping gels were found but not examined in time. Earlier western blot candidates were
  dropped (eLife 96161: exported PNG with a saturation overlay; eLife 107947: lane sets could not be matched).
