# scRNA annotation for v1.8: malignant cells from copy-number signal, ambient-aware subtypes, missing tissue types

Scope: the scRNA tool changes after eval-v1.7-rc1 (`eval/SCRNA-DIAGNOSIS-3.md`), made under the round-3 registration
(`eval/CONFIRMATORY-3.md`) before any round-3 data exist, on development data only: round 1's 10 sets (`c_*`), round 2's
10 (`r2_*`) and the four development-check sets of `eval/SCRNA-DIAGNOSIS-2.md`. No other CELLxGENE dataset was opened or
listed. ARI is `eval/score_annotation.py`'s (cells the run kept). Author labels were used to score and, in the
cross-tabulations quoted below, to see which cells a name collected; no panel, marker or rule reads them. Rules were
kept or dropped by their effect on development-set ARI, which is computed from them; each names the set that motivated
it, and section 6 says where a threshold was chosen with the sets' values in view.

## Summary

- **What the v1.7 real-model runs showed** (section 1): the model takes the suggestions unchanged in most runs, so the
  suggestions decide the ARI; it lost against its own tools only on crc epithelium (normal names over the malignant
  cells, renamed by hand) and hamstring tendon (no muscle-fibre type, so myonuclei were "basal cell" and the model
  looped renaming them). QC did not cost meninges or fetal kidney their ARI (ARI is on kept cells; the losses are
  myeloid granularity and a missing nephron-progenitor type).
- **What changed** (section 2): a copy-number tool (`scrna_cnv`) and malignant-cell suggestions in tumour samples;
  subtype scores above the ambient floor; a subtype panel's clear support counts as support (no "(low confidence)" twin
  of one population); reference types the data needed (fetal nephron progenitor, renal vesicle, ureteric bud; skeletal
  fast, slow and satellite cells, cardiomyocytes; cerebellar granule and choroid plexus cells; basal and suprabasal
  keratinocytes); three refinement rules (endothelial subtypes only where some cluster expresses a subtype panel
  clearly; the complement rule; ambiguous endothelium); only lineage mixes listed for splitting; a latent v1.7 bug that
  dropped every suggestion from `scrna_markers` when an endothelial subtype fell back to its generic name; QC advice for
  count limits and the per-sample override.
- **Measured without the model** (section 3, no CellTypist): scripted runs, round 1 0.643 -> 0.666 (CC 0.620), round 2
  0.694 -> 0.743 (CC 0.746), development 0.824 -> 0.824; over the 20 seen sets 0.668 -> 0.704 (CC 0.683). Largest
  gains: crc epithelium 0.590 -> 0.860 (CC 0.856), fetal kidney 0.462 -> 0.637 (CC 0.611), airway 0.337 -> 0.441 (CC
  0.541), tendon 0.736 -> 0.801 (CC 0.603), heart 0.795 -> 0.826 (CC 0.837). Replays of the v1.7 real-model runs
  (their own mappings kept): 0.664 -> 0.695 (CC 0.683); round 1 0.642 -> 0.657 (CC 0.620), round 2 0.686 -> 0.733
  (CC 0.746). No set loses more than 0.011 in either measure.
- **Split only when the data support it** (section 4): three separability measures (silhouette, kNN agreement, coarse
  clustering) did not separate the sets whose authors split endothelium from those that lump it; the strength of the
  subtype programme does for heart (adopted: endothelial subtypes need a panel score >= 0.5 somewhere; heart scripted
  0.795 -> 0.826, replays of the v1.7 runs 0.796 -> 0.819, of the v1.6 runs 0.784 -> 0.823; CC 0.837), not for lung,
  which keeps v1.7's loss. Tendon, the other v1.6 regression, is fixed by the muscle-fibre types (0.736 -> 0.801).
- **Candidate:** the commit that adds this file (branch `worktree-agent-a6704668cc8278bf0`, merged with main), to be
  tagged `eval-v1.8-rc1`; the real-model check and its commands are in section 7.

## 1. What the v1.7 real-model runs showed

The v1.7-rc1 real-model check on the other 15 seen sets (`eval/results/2026-12-04-v1.7-devcheck/v17rc1/scrna/`) was
running while this work was done; the trajectories were read as they landed, and all 60 runs (the 20 seen sets x 3)
are in the numbers below, scored with the same rule as `eval/score_annotation.py`.

- **The suggestions decide the result.** The final labels were the accepted suggestions unchanged in 45 of 60 runs,
  accepted with 1-9 clusters renamed in 10 and the model's own mapping in 5. Real-model ARI tracks the scripted run of
  the same tools: over the 20 seen sets 0.664 (v1.7, real model, 60 runs) vs 0.668 (v1.7, scripted). So the scripted
  path (`eval/scrna_scripted.py`), which takes the suggestions, is a fair proxy, and the work went into the
  suggestions. Per set:

| set | v1.7 real (runs) | v1.7 scripted | v1.8 scripted | CC |
|---|---|---|---|---|
| c_brain_ms_oligo | 0.849 (3) | 0.850 | 0.854 | 0.894 |
| c_colon_development | 0.404 (3) | 0.433 | 0.422 | 0.233 |
| c_colorectum_stromal | 0.769 (3) | 0.762 | 0.771 | 0.588 |
| c_kidney_fetal | 0.465 (3) | 0.462 | 0.637 | 0.611 |
| c_liver_cd45neg | 0.933 (3) | 0.951 | 0.968 | 0.972 |
| c_lung_alveolus | 0.738 (3) | 0.721 | 0.727 | 0.550 |
| c_meninges_immune | 0.311 (3) | 0.318 | 0.318 | 0.333 |
| c_sclc_immune | 0.528 (3) | 0.540 | 0.546 | 0.532 |
| c_skin_aging | 0.873 (3) | 0.849 | 0.878 | 0.937 |
| c_ureter_immune | 0.550 (3) | 0.544 | 0.537 | 0.554 |
| r2_airway | 0.391 (3) | 0.337 | 0.441 | 0.541 |
| r2_crc_epithelial | 0.500 (3) | 0.590 | 0.860 | 0.856 |
| r2_eye_nonneuronal | 0.967 (3) | 0.955 | 0.955 | 0.974 |
| r2_forebrain_organoid | 0.472 (3) | 0.472 | 0.480 | 0.514 |
| r2_heart_infarct | 0.796 (3) | 0.795 | 0.826 | 0.837 |
| r2_kidney_normal | 0.861 (3) | 0.896 | 0.894 | 0.890 |
| r2_medulla_sensory | 0.743 (3) | 0.733 | 0.757 | 0.758 |
| r2_muscle_vascular | 0.810 (3) | 0.752 | 0.742 | 0.816 |
| r2_retina_adult | 0.671 (3) | 0.671 | 0.671 | 0.666 |
| r2_tendon_hamstring | 0.654 (3) | 0.736 | 0.801 | 0.603 |
| **mean of 20** | **0.664** | 0.668 | **0.704** | 0.683 |

  The real model is below the scripted path on crc (-0.09), tendon (-0.08) and kidney (-0.04: one run at 0.764) and
  above it on muscle (+0.06), airway (+0.05) and skin (+0.02), where its own resolution and batch choices did better.
- **Where the model lost against its own tools:** crc epithelium (real 0.500 vs scripted 0.590: r3 renamed every cluster
  "enterocyte" for a while and called `scrna_annotate` five times) and hamstring tendon (real 0.654 vs scripted 0.736:
  the reference had no muscle-fibre type and suggested "basal cell" for 5,000 myonuclei; the model renamed them
  "satellite cell", "basal cell" or "myofiber" over 12-13 annotate calls in two runs). Both are fixed at the source
  (sections 2.1 and 2.4).
- **QC (does it remove populations; should per-sample QC be the default?).** Meninges: the pooled suggested cutoff
  (9.19% mito) removed 17% of cells in all three runs, mostly the author's MALT macrophages (981 of 4,764 in r1), and
  `scrna.qc_removes_cluster` fired; the model kept the cutoff (r3 asked for `per_sample=true` but also passed the pooled
  thresholds, which override it: now reported, section 2.5). ARI is computed on the cells a run keeps, so this removal
  is not what costs meninges ARI: the loss there is myeloid granularity the markers do not resolve (the author's
  "monocyte" clusters are C1Q+ MRC1+ LYVE1+ FCN1- macrophage-like cells; its "metamyelocyte" are our classical
  monocytes; its MALT, meningeal, choroid plexus and perivascular macrophages share one marker profile). Fetal kidney:
  QC removed 0.4-1.0%; the loss was the missing nephron-progenitor type (section 2.4). Per-sample MAD QC as the default
  the model is steered to: the scripted comparison of `eval/SCRNA-DIAGNOSIS-3.md` (section 3.2: round 1 0.642 -> 0.642,
  development 0.824 -> 0.822, round 2 0.693 -> 0.699; SCLC -0.10, kidney +0.015, muscle +0.05) does not support it as a
  general default, so the steering is unchanged (not re-run here); the tissue ceilings and the population finding stay.
- **`scrna.cluster_dominated_by_sample`:** acknowledged in 57 of 60 runs; the model processed with ComBat (`batch_key`)
  at least once in 36. It does not help ARI on these sets: liver r1 (ComBat, then three more `scrna_process` calls)
  0.898 vs 0.951 for the two runs without; meninges r2/r3 (ComBat) 0.304/0.319 vs r1 0.308; brain r1 (ComBat, then back
  without) 0.836 vs 0.854/0.858. The finding already says to try `batch_key` once and then name the clusters; not
  changed.
- **Turn and time waste:** retina r2 (57 turns) re-filtered nine times chasing the mito cutoff for ganglion cells that
  `max_counts` removed (the finding named the criterion but gave no value; it now suggests one); the tendon runs looped
  on renaming myonuclei; finish attempts rejected by the citation checker cost 2-6 turns in long runs (agent loop, not
  changed here). `scrna_subtypes` was called in 2 runs, `scrna_celltypist` in none.
- **Vetoes:** the lineage veto text appears in 7 trajectories and blocks one final annotation (tendon r1). The forebrain
  organoid runs, where v1.6 swapped glutamatergic and GABAergic names (0.260), now take the suggestions and reach the
  scripted level (0.472 in all three runs; CC 0.514); no block was needed. One run of 60 hit the 80-turn limit (muscle
  r1, section 2.6); median 22 turns, 9.7 minutes.

## 2. Changes (tools only)

### 2.1 Malignant cells from copy-number signal (`assays/scrna_cnv.py`, tool `scrna_cnv`; motivated by round 2's crc epithelium)

Malignant cells of carcinomas carry arm-level copy-number gains and losses, which shift the expression of all genes on
an arm a little (Patel 2014, Tirosh 2016, inferCNV; Taylor 2018 for how common arm-level changes are). v1.7 named the
author's single "malignant cell" population with normal intestinal names (stem, transit-amplifying, enterocyte), which
cost 0.11 ARI against v1.6 and 0.27 against Claude Code (CC).

- **Gene positions:** `benchanalyst/assays/gene_positions_grch38.tsv.gz` (255 KB): 19,405 protein-coding genes on
  chromosomes 1-22, X, Y from Ensembl release 110 (GRCh38.p14 = GENCODE 44), Ensembl BioMart
  (jul2023.archive.ensembl.org), one row per symbol; Ensembl data are free to use without restriction. Centromere
  midpoints (UCSC hg38 `acen` bands) split arms. X and Y are left out (they differ between donors).
- **Reference (normal) cells:** clusters of immune, endothelial, mural or fibroblast lineage (lineage markers in >= 50%
  of cells), and cells from samples whose metadata say normal, in clusters made mostly of such cells (in crc, cells of a
  "normal" sample sitting in tumour clusters are not used: they carry the tumour's changes).
- **Statistic (per part = a cluster's cells from one sample, >= 20 cells; tumour clones are patient-specific):** for
  each reference group, the difference of mean log expression on the genes both detect in >= 10% of cells (a cell type's
  own programme, absent from the reference, stays out), centred on its median; per arm, the median over the arm's genes;
  the arm's value is the one closest to zero over the reference groups when all agree in sign, else 0 (inferCNV's
  reference band, per arm). An arm is changed at >= 0.04 (or 1.25 x the 95th percentile of the reference parts' largest
  arm shift, if higher); a part has a clear signal with >= 3 changed arms or one at twice the threshold; a cluster is
  called malignant when parts with a clear signal hold >= 50% of its tested cells and >= 50% of its cells come from
  samples the metadata call tumour (disease/condition/sample-type columns naming a cancer).
- **In the suggestions:** in tumour samples, clusters called malignant are suggested "malignant cell" (one name, as
  authors and CC use) and are not split into normal subtypes; `scrna_annotate` shows the call per cluster and warns
  (`scrna.malignant_named_normal`) when such a cluster gets a normal name, with the fix, and
  (`scrna.malignant_without_cnv`) when a cluster named malignant shows no change. `scrna_cnv` reports the reference,
  per-cluster changed arms (e.g. +13q, +20q, -18q), shares and calls, and stores a heatmap (`scrna/fig/cnv`); the recipe
  op `cnv_report` replays; the methods paragraph says how it was done.
- **On crc (scripted processing, 25 clusters):** 12 clusters (7,244 cells) are called malignant; all 12 are the
  author's "malignant cell" (89-100% of each); two smaller malignant clusters (291 and 50 cells) are missed (one or two
  changed arms; they keep their marker names); no normal cluster is called (its normal-sample clusters are the
  reference; tumour-donor goblet, colonocyte, tuft and enteroendocrine clusters show 0 changed arms). The changed arms
  are mostly the classic colorectal ones: +20q, +13q, +8q, +7, -18, -17p, -4.
- **How the statistic was chosen (on crc, then checked for specificity):** a first version (per-cell windowed scores
  and CNV correlation, as in Tirosh 2016) could not separate tuft and enteroendocrine cells from malignant ones in crc;
  arm means of windowed profiles called hepatocytes, proximal tubule cells and Langerhans cells (HLA genes on 6p)
  "malignant" when normal datasets were run as if tumour. The part-level median on commonly expressed genes against
  every reference group separates crc's malignant parts (3-11 changed arms, largest shift 0.05-0.33) from its normal
  parts (0 changed arms, largest 0.03). Run with the module as if every cell came from tumour tissue, ten normal
  datasets with candidate clusters (lung alveolus 9 tested clusters, kidney 13, fetal kidney 19, skin 6, liver 14,
  dental pulp 3, ureter 2, eye 12, heart 2, tendon 6) give **no malignant call**; two false calls in an earlier version
  (heart's plasma cells, which carry little CD45, and a 30-cell skin part) led to the immune sub-lineage exclusion and
  the size-scaled threshold. Airway, gut epithelium and fetal colon have no reference cells (nothing is called);
  endometrium has no candidate cluster. Round 1's tumour sets (colorectum stroma, SCLC immune) have no cluster outside
  the reference lineages, so nothing is called there.

### 2.2 Subtype scores above the ambient floor (`scrna_subtypes.ambient_corrected`; motivated by round 2's airway)

Very abundant transcripts are detected in cells that do not express them (ambient RNA). In round 2's airway set SCGB1A1
and SCGB3A1 were detected in 98-100% of every cluster (fibroblasts and multiciliated cells included) and BPIFB1 in
57-100%, so every secretory-lineage cluster scored best as "club cell" and basal cells were penalised by the club genes
of the basal panel's negative markers: 1,556 basal cells were named club cells (`eval/SCRNA-DIAGNOSIS-3.md` scripted
airway 0.337). The subtype score now uses detection above the ambient floor, `(P - floor) / (1 - floor)` with floor =
the gene's lowest detection in any cluster of >= 30 cells (an 8-cell airway cluster first set the floor and left
fibroblasts looking epithelial); genes without ambient spread have a floor near 0, so nothing changes for them. The
lineage vetoes keep raw detection (they are about presence, and ambient only makes them more lenient). Off with
`BA_SCRNA_ABLATE=no_ambient`.

### 2.3 One population, one name (`_panel_confirms`; motivated by round 2's forebrain organoid)

Since round 1, a cluster whose broad-reference score is unsupported (< 0.2, or within 0.05 of another lineage) is kept
apart as "<type> (low confidence)" when a supported cluster has the same suggestion (round 1's fetal nephron progenitors
named "fibroblast"). In the forebrain organoid this split the radial glia (author: one "radial glial cell" population,
1,214 cells) into "radial glial cell" and "radial glial cell (low confidence)": two clusters with radial-glia panel
scores of 0.60 and 0.62 (lead 0.38 and 0.55) had broad-reference scores of 0.27 and 0.19. A suggestion its own subtype
panel clearly confirms (best subtype = the suggestion, >= 0.30 with a lead of 0.08, the naming rule) now counts as
supported, when the family's lineage markers are present above the ambient floor (otherwise round 2's airway
fibroblasts, with ambient keratins and club-cell transcripts, were "confirmed" as club cells and merged into them).

### 2.4 Cell types the reference lacked (`scrna_reference.py`, `scrna_panels.json`)

The real-model runs and the scripted cross-tabulations showed populations no reference type covered, so the best of the
others was suggested at a low score:

| added | markers (sources) | motivated by | what was suggested before |
|---|---|---|---|
| nephron progenitor cell, renal vesicle cell, ureteric bud cell (kidney, fetal stage only) | SIX2, CITED1, MEOX1, TMEM100, EYA1, CRYM; LHX1, WNT4, JAG1, FGF8, PAX8; RET, WNT11, GATA3, CALB1 (Lindstrom 2018, Menon 2018, Hochane 2019) | round 1 fetal kidney | 2,400 cap-mesenchyme cells (SIX2 26-47%, CITED1 27-58%): "fibroblast (low confidence)", "epithelial cell", "erythrocyte" (ambient haemoglobin), scores < 0.1 |
| skeletal muscle fiber, fast muscle cell, slow muscle cell, skeletal muscle satellite cell (not heart); cardiac muscle cell (heart) | ACTA1, CKM, MB, TTN, NEB; MYH2, MYH1, ACTN3, TNNT3; MYH7, TNNT1, TNNI1, TNNC1; PAX7, MYF5, CALCR; TNNT2, MYH6, NPPA, MYL7 (Rubenstein 2020, De Micheli 2020, Litvinukova 2020) | round 2 hamstring tendon (v1.7 real-model runs) | myonuclei of fast and slow fibres: "basal cell"; the model renamed them "satellite cell" or "myofiber" over up to 12 annotate calls |
| cerebellar granule cell, choroid plexus epithelial cell (brain) | GABRA6, CBLN3, CBLN1, ZIC1/2, PAX6; TTR, HTR2C, KCNE2, CLIC6, OTX2, FOLR1 (Lake 2018, Aldinger 2021, Dani 2021) | round 2 medulla | granule cells inside "glutamatergic neuron"; choroid plexus cells as "ependymal cell" |
| skin keratinocyte family: basal / suprabasal keratinocyte | KRT5, KRT14, KRT15, COL17A1, TP63; KRT1, KRT10, KRTDAP, DMKN, SBSN (Reynolds 2021, Cheng 2018) | round 1 skin | one "keratinocyte" over basal and suprabasal cells (CC named both) |

Developing-tissue types need fetal or embryonic stage words in the metadata (the existing `is_developing` words).

### 2.5 QC note

`scrna_filter(per_sample=true)` together with explicit thresholds applies the given values to every sample for those
criteria (by design); the result now says so (`per_sample_overridden`). In v1.7 meninges r3 the model passed
`per_sample=true` with the pooled thresholds, so per-sample QC had no effect.

### 2.6 Other fixes

- **`scrna_markers` lost every suggestion** (`no reference suggestion (KeyError: 'sub_margin')`) when a reference
  endothelial subtype fell back to the generic name: v1.7's "unconfirmed" path, and the new ambiguous rule (found when
  the rule first ran on muscle vascular; the scripted run then skipped the subcluster step, since the mixed-cluster list
  is part of the same result). No v1.7 or v1.6 trajectory shows it, but any dataset could. The suggestion text now says
  why the generic name was given.
- **`scrna.qc_removes_cluster`** suggests a `max_counts` / `max_genes` value when an upper limit removed the population
  (large cells have many UMIs; retina r2's loop, section 1).
- **Only lineage mixes are listed for splitting** (motivated by v1.7 muscle r1, which hit the 80-turn limit after 12
  `scrna_subcluster` and 22 `scrna_process` calls chasing "mixed" lists): `scrna_markers` lists under `mixed_clusters`
  (for `scrna_subcluster`) only clusters that mix lineages and were not split before; clusters that mix subtypes of one
  family, and parts of a split cluster, go under `named_part_by_part`, and `scrna_annotate(accept_suggested=true)` names
  their parts (it did so for subtype mixes already; parts of split clusters are now included). The scripted runner
  follows the list, so its subcluster step changed with it (measured in section 3.3).
- **Complement rule** (motivated by round 1's skin): once a family's clusters are split into subtypes, a cluster left
  at the broad name takes its own best subtype when that scores >= 0.15 and leads by >= 0.16 (twice the naming margin);
  before, the basal keratinocyte clusters (basal 0.21-0.29, lead 0.2-0.4) stayed "keratinocyte" and the rule that keeps
  one population from being split into a name and one subtype then reverted the suprabasal clusters as well.
- **Endothelial subtypes need a clearly expressed panel** (motivated by round 2's heart, the regression against v1.6:
  0.855 -> 0.796 in the real-model runs): panel subtypes of the endothelial family (artery, vein, capillary, and the
  kidney ones) are named only when some cluster of >= 30 cells scores >= 0.5 for one of them; otherwise every cluster
  keeps "endothelial cell" (reference types such as lymphatic endothelium and hepatic sinusoid keep their names).
  Heart's blood endothelium reaches only 0.40 (one cluster was "artery" at 0.27 against capillary 0.24), while the sets
  whose authors name the subtypes reach 0.54-0.84 (muscle vascular, colorectum stroma, kidney) and lung 0.70 (its author
  lumps: lung keeps its loss). This is the data-support criterion that does separate heart from muscle (section 4): the
  strength of the subtype programme, not the geometric separability of the clusters. Off with
  `BA_SCRNA_ABLATE=no_family_strength`.
- **Ambiguous endothelial subtype** (motivated by round 2's muscle): a cluster that the broad reference named a subtype
  (lymphatic) but whose panel cannot tell that subtype from another (vein 0.54, lymphatic 0.52) takes "endothelial
  cell" when other clusters carry the subtype clearly, instead of merging with them.

## 3. Results without the model

Before = main's tools (eval-v1.7-rc1's scRNA code, d97dd916); after = this branch's tools (a frozen copy of 92b12994's
`benchanalyst`, identical to the candidate's; heart, muscle vascular and colorectum stroma were run on the copy just
before the rule's 30-cell size condition, which cannot change them: their largest endothelial panel scores come from
clusters of >= 30 cells). CC = Claude Code's runs on the same sets
(round 1: `2026-11-28-confirmatory/cc`; round 2: `2026-12-03-confirmatory-r2/cc`; development: endometrium and
hippocampus from `2026-11-21-claude-code`). No CellTypist anywhere in these numbers: every gain reported is without it.
CellTypist's code, model registry and training-overlap records are unchanged from v1.7, and the CellTypist-assisted
scripted runs of `eval/SCRNA-DIAGNOSIS-3.md` were not repeated (the overlap rule stands: such numbers only for sets
without training overlap).

### 3.1 Scripted runs (`eval/scrna_scripted.py`: suggested QC, default processing, subcluster the mixed clusters, accept the suggestions)

#### Round 1

| set | before (v1.7) | after (v1.8) | change | CC | removed % after | labels before / after |
|---|---|---|---|---|---|---|
| c_brain_ms_oligo | 0.850 | 0.854 | +0.004 | 0.894 | 1.39 | 17 / 17 |
| c_colon_development | 0.433 | 0.422 | -0.011 | 0.233 | 9.85 | 7 / 7 |
| c_colorectum_stromal | 0.762 | 0.771 | +0.009 | 0.588 | 10.76 | 12 / 12 |
| c_kidney_fetal | 0.462 | 0.637 | +0.175 | 0.611 | 1.03 | 18 / 17 |
| c_liver_cd45neg | 0.951 | 0.968 | +0.016 | 0.972 | 1.0 | 12 / 9 |
| c_lung_alveolus | 0.721 | 0.727 | +0.006 | 0.550 | 10.3 | 19 / 19 |
| c_meninges_immune | 0.318 | 0.318 | +0.000 | 0.333 | 16.85 | 10 / 10 |
| c_sclc_immune | 0.540 | 0.546 | +0.006 | 0.532 | 5.82 | 14 / 13 |
| c_skin_aging | 0.849 | 0.878 | +0.030 | 0.937 | 3.5 | 18 / 20 |
| c_ureter_immune | 0.544 | 0.537 | -0.007 | 0.554 | 4.89 | 16 / 17 |
| **mean of 10** | **0.643** | **0.666** | **+0.023** | 0.620 (n=10) | | |

#### Development

| set | before (v1.7) | after (v1.8) | change | CC | removed % after | labels before / after |
|---|---|---|---|---|---|---|
| dental_pulp | 0.967 | 0.969 | +0.002 |  | 19.83 | 19 / 17 |
| hippocampus | 0.977 | 0.977 | +0.000 | 0.988 | 3.76 | 11 / 11 |
| endometrium_immune | 0.773 | 0.770 | -0.003 | 0.759 | 13.76 | 17 / 18 |
| gut_epithelium | 0.580 | 0.580 | +0.000 |  | 5.64 | 8 / 8 |
| **mean of 4** | **0.824** | **0.824** | **-0.000** | 0.873 (n=2) | | |

#### Round 2

| set | before (v1.7) | after (v1.8) | change | CC | removed % after | labels before / after |
|---|---|---|---|---|---|---|
| r2_airway | 0.337 | 0.441 | +0.104 | 0.541 | 5.9 | 7 / 7 |
| r2_crc_epithelial | 0.590 | 0.860 | +0.269 | 0.856 | 0.23 | 16 / 13 |
| r2_eye_nonneuronal | 0.955 | 0.955 | +0.000 | 0.974 | 0.79 | 17 / 16 |
| r2_forebrain_organoid | 0.472 | 0.480 | +0.008 | 0.514 | 0.01 | 8 / 8 |
| r2_heart_infarct | 0.795 | 0.826 | +0.030 | 0.837 | 0.19 | 19 / 18 |
| r2_kidney_normal | 0.896 | 0.894 | -0.002 | 0.890 | 9.48 | 27 / 23 |
| r2_medulla_sensory | 0.733 | 0.757 | +0.024 | 0.758 | 1.96 | 13 / 15 |
| r2_muscle_vascular | 0.752 | 0.742 | -0.009 | 0.816 | 0.47 | 10 / 10 |
| r2_retina_adult | 0.671 | 0.671 | +0.000 | 0.666 | 9.11 | 10 / 10 |
| r2_tendon_hamstring | 0.736 | 0.801 | +0.065 | 0.603 | 0.08 | 14 / 14 |
| **mean of 10** | **0.694** | **0.743** | **+0.049** | 0.746 (n=10) | | |

20 seen sets: before 0.6683, after 0.7042, CC 0.6830; after above CC on 9 of 20 sets (before 7)

- **Round 1 +0.023 (0.643 -> 0.666; CC 0.620), round 2 +0.049 (0.694 -> 0.743; CC 0.746), development 0.824 -> 0.824;
  the 20 seen sets 0.668 -> 0.704 (CC 0.683).**
- Gains where the change was aimed: crc epithelium +0.269 (malignant cells, 0.860 vs CC 0.856), fetal kidney +0.175
  (nephron progenitors, 0.637 vs CC 0.611), airway +0.104 (ambient floor: basal cells no longer named club cells;
  0.441 vs CC 0.541), tendon +0.065 (fast and slow fibres, satellite cells; 0.801 vs CC 0.603), heart +0.030
  (endothelial subtypes only where the programme is strong: one "endothelial cell", as v1.6 and the author; 0.826 vs
  CC 0.837), skin +0.030 (basal and suprabasal keratinocytes), medulla +0.024 (granule and choroid plexus cells;
  0.757 vs CC 0.758), liver +0.016.
- Small losses: colon development -0.011, muscle vascular -0.009 and ureter -0.007 (subtype mixes now named part by
  part instead of subclustered: section 3.3), endometrium -0.003, kidney -0.002.
- No copy-number call in the tumour sets without candidate clusters (colorectum stroma's +0.009 is the ambient floor,
  SCLC's +0.006 the subclustering change); meninges, eye, retina, hippocampus and gut unchanged.
- Lung (0.727) keeps v1.7's endothelial split (section 4); CC is ahead on 11 sets, by more than 0.03 on brain (0.854
  vs 0.894), skin (0.878 vs 0.937), airway (0.441 vs 0.541), forebrain (0.480 vs 0.514) and muscle (0.742 vs 0.816):
  author granularity (T-cell and myeloid lumping in skin and brain, club vs secretory in airway, GABAergic vs
  interneuron in the organoid, arteriole vs capillary in muscle).

### 3.2 Replays of the recorded real-model runs (`eval/scrna_replay.py`)

Every recorded `scrna_*` call of each run re-executed in order with the v1.8 tools, and the last `cell_labels.csv`
scored. Replays keep the model's own mappings and thresholds, so they measure only what accepted suggestions change.
Before = the recorded ARI for the v1.7 runs (made with the v1.7 tools); for the older runs,
`eval/SCRNA-DIAGNOSIS-3.md`'s replays with the v1.7 tools (`2026-12-03-scrna-diagnosis-3/replay_after_postfix`). The
replays used the tools just before the family-strength rule (0af9762d's `benchanalyst`), except heart and tendon, the
two sets where the scripted runs show that rule acting, and brain, which were replayed with the candidate's tools.

#### v1.7-rc1 real-model runs (2026-12-04 development check; before = recorded with the v1.7 tools)

| set | runs | recorded | before | after | change | CC | collapse after | over-split after | labels after |
|---|---|---|---|---|---|---|---|---|---|
| c_brain_ms_oligo | 3 | 0.849 | 0.849 | 0.849 | +0.000 | 0.894 | 0.009 | 0.047 | 15.0 |
| c_colon_development | 3 | 0.404 | 0.404 | 0.405 | +0.001 | 0.233 | 0.057 | 0.084 | 7.3 |
| c_colorectum_stromal | 3 | 0.769 | 0.769 | 0.769 | +0.000 | 0.588 | 0.096 | -0.003 | 11.0 |
| c_kidney_fetal | 3 | 0.465 | 0.465 | 0.605 | +0.140 | 0.611 | 0.034 | 0.010 | 16.0 |
| c_liver_cd45neg | 3 | 0.933 | 0.933 | 0.933 | +0.000 | 0.972 | 0.011 | 0.005 | 11.3 |
| c_lung_alveolus | 3 | 0.738 | 0.738 | 0.738 | +0.000 | 0.550 | 0.009 | 0.197 | 18.3 |
| c_meninges_immune | 3 | 0.311 | 0.311 | 0.309 | -0.001 | 0.333 | 0.171 | 0.000 | 10.3 |
| c_sclc_immune | 3 | 0.528 | 0.528 | 0.528 | +0.000 | 0.532 | 0.042 | 0.023 | 14.0 |
| c_skin_aging | 3 | 0.873 | 0.873 | 0.879 | +0.006 | 0.937 | 0.020 | 0.047 | 16.3 |
| c_ureter_immune | 3 | 0.550 | 0.550 | 0.550 | +0.000 | 0.554 | 0.063 | 0.088 | 16.3 |
| r2_airway | 3 | 0.391 | 0.391 | 0.453 | +0.062 | 0.541 | 0.091 | 0.015 | 6.0 |
| r2_crc_epithelial | 3 | 0.500 | 0.500 | 0.796 | +0.296 | 0.856 | 0.041 | 0.072 | 12.3 |
| r2_eye_nonneuronal | 3 | 0.967 | 0.967 | 0.967 | +0.000 | 0.974 | 0.008 | 0.005 | 16.7 |
| r2_forebrain_organoid | 3 | 0.472 | 0.472 | 0.480 | +0.008 | 0.514 | 0.249 | 0.000 | 8.0 |
| r2_heart_infarct | 3 | 0.796 | 0.796 | 0.819 | +0.023 | 0.837 | 0.007 | 0.144 | 19.3 |
| r2_kidney_normal | 3 | 0.861 | 0.861 | 0.861 | -0.000 | 0.890 | 0.026 | 0.034 | 24.0 |
| r2_medulla_sensory | 3 | 0.743 | 0.743 | 0.771 | +0.028 | 0.758 | 0.029 | 0.146 | 15.0 |
| r2_muscle_vascular | 3 | 0.810 | 0.810 | 0.808 | -0.002 | 0.816 | 0.032 | 0.002 | 9.3 |
| r2_retina_adult | 3 | 0.671 | 0.671 | 0.671 | +0.000 | 0.666 | 0.012 | -0.000 | 10.7 |
| r2_tendon_hamstring | 3 | 0.654 | 0.654 | 0.703 | +0.049 | 0.603 | 0.229 | 0.007 | 13.7 |
| **mean of 20** | | 0.664 | **0.664** | **0.695** | **+0.030** | 0.683 (n=20) | | | |

Runs whose ARI the v1.8 tools change by more than 0.001: 29 of 60.

#### Round 2 (eval-v1.6 runs, 2026-12-03; before = replay with the v1.7 tools)

| set | runs | recorded | before | after | change | CC | collapse after | over-split after | labels after |
|---|---|---|---|---|---|---|---|---|---|
| r2_airway | 3 | 0.397 | 0.361 | 0.454 | +0.093 | 0.541 | 0.073 | 0.009 | 7.3 |
| r2_crc_epithelial | 3 | 0.658 | 0.549 | 0.815 | +0.266 | 0.856 | 0.043 | 0.070 | 11.0 |
| r2_eye_nonneuronal | 3 | 0.974 | 0.974 | 0.974 | +0.000 | 0.974 | 0.001 | 0.005 | 17.3 |
| r2_forebrain_organoid | 3 | 0.260 | 0.260 | 0.260 | +0.000 | 0.514 | 0.361 | 0.005 | 6.3 |
| r2_heart_infarct | 3 | 0.855 | 0.784 | 0.823 | +0.039 | 0.837 | 0.010 | 0.137 | 18.3 |
| r2_kidney_normal | 3 | 0.824 | 0.895 | 0.894 | -0.000 | 0.890 | 0.023 | 0.020 | 22.3 |
| r2_medulla_sensory | 3 | 0.751 | 0.731 | 0.770 | +0.039 | 0.758 | 0.023 | 0.166 | 14.0 |
| r2_muscle_vascular | 3 | 0.617 | 0.742 | 0.740 | -0.002 | 0.816 | 0.091 | 0.002 | 8.7 |
| r2_retina_adult | 3 | 0.679 | 0.679 | 0.679 | +0.000 | 0.666 | 0.009 | 0.000 | 11.0 |
| r2_tendon_hamstring | 3 | 0.768 | 0.768 | 0.768 | +0.000 | 0.603 | 0.094 | 0.066 | 12.3 |
| **mean of 10** | | 0.678 | **0.674** | **0.718** | **+0.044** | 0.746 (n=10) | | | |

Runs whose ARI the v1.8 tools change by more than 0.001: 15 of 30.

#### Round 1's five hardest sets (v1.6 development-check runs, 2026-12-02; before = replay with the v1.7 tools)

| set | runs | recorded | before | after | change | CC | collapse after | over-split after | labels after |
|---|---|---|---|---|---|---|---|---|---|
| c_colon_development | 3 | 0.294 | 0.370 | 0.371 | +0.001 | 0.233 | 0.061 | 0.148 | 7.0 |
| c_colorectum_stromal | 3 | 0.545 | 0.758 | 0.760 | +0.002 | 0.588 | 0.092 | 0.004 | 12.0 |
| c_kidney_fetal | 3 | 0.497 | 0.489 | 0.565 | +0.075 | 0.611 | 0.010 | 0.044 | 15.3 |
| c_meninges_immune | 1 | 0.343 | 0.343 | 0.325 | -0.018 | 0.333 | 0.359 | 0.000 | 11.0 |
| c_sclc_immune | 3 | 0.510 | 0.509 | 0.509 | +0.000 | 0.532 | 0.051 | 0.025 | 13.7 |
| **mean of 5** | | 0.437 | **0.494** | **0.506** | **+0.012** | 0.459 (n=5) | | | |

Runs whose ARI the v1.8 tools change by more than 0.001: 7 of 13.

- **v1.7's own runs: 0.664 -> 0.695 over the 20 sets (CC 0.683); round 1 0.642 -> 0.657 (CC 0.620), round 2 0.686 ->
  0.733 (CC 0.746).** crc +0.296 (all three runs accepted suggestions that now carry "malignant cell": 0.43-0.60 ->
  0.73-0.85), fetal kidney +0.140, airway +0.062, tendon +0.049 (r3 0.736 -> 0.884; r1 and r2 ended on their own
  names for the myonuclei, which a replay keeps), medulla +0.028, heart +0.023 (r1 and r3 0.796 -> 0.825 and 0.835; r2
  used its own mapping), forebrain +0.008, skin +0.006; no set loses more than 0.002. Ahead of CC on 6 of 20 sets (5
  recorded).
- **Round 2's runs (v1.6 model behaviour): 0.674 -> 0.718 (CC 0.746).** crc +0.266, airway +0.093, heart +0.039 (the
  regression against v1.6's recorded 0.855 is mostly recovered: 0.784 -> 0.823), medulla +0.039; the forebrain and
  tendon runs are unchanged because their final labels were the model's own mapping (which v1.7's vetoes and v1.8's
  muscle types address only through what the model does next); kidney, eye and retina as before.
- **Round 1's five hardest (v1.6 runs): 0.494 -> 0.506 (CC 0.459)**, fetal kidney +0.075. Two of the three meninges runs
  cannot be replayed on this machine with either version's tools (their mapping names subclusters that re-clustering
  here does not reproduce: the v1.7 tools fail the same way), so meninges has one run. That run replays at 0.325 here
  with the v1.7 tools as well (0.344 in `eval/SCRNA-DIAGNOSIS-3.md`'s replay), so its -0.018 is the machine, not the
  change; counted so, 0.490 -> 0.506.
- Replays keep the model's mappings and QC thresholds, so they understate what reaches the model through the
  suggestions it would see (and the copy-number warning when it renames malignant clusters); they are the floor of
  what the suggestions alone change in the recorded trajectories.

### 3.3 What each change gives (scripted, one change off at a time; `BA_SCRNA_ABLATE`)

The ablations were run on the tools just before the family-strength rule (0af9762d, first column; the final v1.8
column adds that rule, so its bracket is the rule's effect). Each other column switches one change off (difference to
the first column in brackets): `no_cnv` (no copy-number calls;
crc only, the one set where they act), `no_ambient` (raw detection in the subtype scores), `no_panel_support` (panel
support does not count as support), `no_complement`, `no_ambiguous`, `no_new_types` (without the added reference types
and the skin family), and "split all mixes" = the commit before the mixed-list change (every mixed cluster listed for
`scrna_subcluster`, as in v1.7). `no_ambiguous` was run on muscle vascular only, the one set where the rule acted (from
the stored reference tables), and `no_panel_support` on the 11 sets with a low-score cluster that kept its name; the
other switches on all 24 sets. Sets where no switch changes anything are left out.

| set | before family strength | no_cnv | no_ambient | no_panel_support | no_complement | no_ambiguous | no_new_types | split all mixes | v1.8 final |
|---|---|---|---|---|---|---|---|---|---|
| c_brain_ms_oligo | 0.854 |  | 0.854 (+0.000) | 0.854 (+0.000) | 0.854 (+0.000) |  | 0.854 (+0.000) | 0.850 (-0.004) | 0.854 (+0.000) |
| c_colon_development | 0.422 |  | 0.422 (+0.000) |  | 0.422 (+0.000) |  | 0.422 (+0.000) | 0.435 (+0.013) | 0.422 (+0.000) |
| c_colorectum_stromal | 0.771 |  | 0.760 (-0.011) | 0.772 (+0.001) | 0.771 (+0.000) |  | 0.771 (+0.000) | 0.769 (-0.002) | 0.771 (+0.000) |
| c_kidney_fetal | 0.637 |  | 0.637 (+0.000) | 0.637 (+0.000) | 0.637 (+0.000) |  | 0.462 (-0.175) | 0.636 (-0.001) | 0.637 (+0.000) |
| c_liver_cd45neg | 0.968 |  | 0.968 (+0.000) | 0.968 (+0.000) | 0.968 (+0.000) |  | 0.968 (+0.000) | 0.951 (-0.016) | 0.968 (+0.000) |
| c_lung_alveolus | 0.727 |  | 0.727 (+0.000) | 0.725 (-0.001) | 0.727 (+0.000) |  | 0.727 (+0.000) | 0.721 (-0.006) | 0.727 (+0.000) |
| c_sclc_immune | 0.546 |  | 0.546 (+0.000) |  | 0.546 (+0.000) |  | 0.546 (+0.000) | 0.540 (-0.006) | 0.546 (+0.000) |
| c_skin_aging | 0.878 |  | 0.878 (-0.001) |  | 0.858 (-0.021) |  | 0.856 (-0.023) | 0.872 (-0.006) | 0.878 (+0.000) |
| c_ureter_immune | 0.537 |  | 0.537 (+0.000) |  | 0.537 (+0.000) |  | 0.537 (+0.000) | 0.544 (+0.007) | 0.537 (+0.000) |
| dental_pulp | 0.969 |  | 0.969 (+0.000) |  | 0.969 (+0.000) |  | 0.969 (+0.000) | 0.967 (-0.002) | 0.969 (+0.000) |
| endometrium_immune | 0.770 |  | 0.770 (+0.000) |  | 0.770 (+0.000) |  | 0.770 (+0.000) | 0.773 (+0.003) | 0.770 (+0.000) |
| r2_airway | 0.441 |  | 0.307 (-0.134) | 0.441 (+0.000) | 0.441 (+0.000) |  | 0.441 (+0.000) | 0.476 (+0.035) | 0.441 (+0.000) |
| r2_crc_epithelial | 0.860 | 0.634 (-0.226) | 0.860 (+0.000) |  | 0.860 (+0.000) |  | 0.860 (+0.000) | 0.860 (-0.000) | 0.860 (+0.000) |
| r2_forebrain_organoid | 0.480 |  | 0.480 (+0.000) | 0.473 (-0.007) | 0.480 (+0.000) |  | 0.480 (-0.000) | 0.479 (-0.002) | 0.480 (+0.000) |
| r2_heart_infarct | 0.796 |  | 0.796 (+0.000) | 0.796 (+0.000) | 0.796 (+0.000) |  | 0.787 (-0.009) | 0.795 (-0.001) | 0.826 (+0.029) |
| r2_kidney_normal | 0.894 |  | 0.894 (+0.000) | 0.894 (+0.000) | 0.892 (-0.003) |  | 0.894 (+0.000) | 0.899 (+0.005) | 0.894 (+0.000) |
| r2_medulla_sensory | 0.757 |  | 0.757 (+0.000) |  | 0.757 (+0.000) |  | 0.733 (-0.024) | 0.745 (-0.012) | 0.757 (+0.000) |
| r2_muscle_vascular | 0.742 |  | 0.742 (+0.000) | 0.737 (-0.005) | 0.742 (+0.000) | 0.741 (-0.001) | 0.743 (+0.001) | 0.750 (+0.008) | 0.742 (+0.000) |
| r2_tendon_hamstring | 0.805 |  | 0.805 (+0.000) |  | 0.805 (+0.000) |  | 0.757 (-0.048) | 0.804 (-0.001) | 0.801 (-0.004) |

- **The copy-number calls are crc's gain** (0.860 without them 0.634; the rest of crc's +0.27 is small: v1.7 scripted
  0.590). They change no other set.
- **The endothelial family-strength rule** (last column) changes two sets: heart +0.029 (its blood endothelium, best
  panel score 0.40, keeps one name, as in v1.6 and as the author has it) and tendon -0.004 (its capillary, 0.46, and
  artery, 0.35, clusters fall back to "endothelial cell"). Muscle, colorectum stroma, both kidney sets, lung and the
  organoid do not move.
- **The new reference types** give fetal kidney +0.175, tendon +0.048, medulla +0.024, skin +0.023 (the keratinocyte
  family) and heart +0.009 (cardiomyocytes named as such); no set loses.
- **The ambient floor** is airway's gain (0.441 without it 0.307) and +0.011 on colorectum stroma; nothing else moves.
- **The complement rule** is skin's (+0.021) and kidney's (+0.003); **panel support** gives forebrain +0.007 and muscle
  +0.005 (one population, one name); **the ambiguous-endothelium rule** gives muscle +0.001 in the scripted path (its
  larger effect in an earlier measurement came with the `scrna_markers` bug of section 2.6, which skipped the
  subcluster step).
- **Listing only lineage mixes for splitting** is neutral in the scripted path on average (the "split all mixes" column
  is the first column's tools with every mix subclustered: 20-set mean 0.7034 vs 0.7029): airway (+0.035), colon
  development (+0.013), muscle (+0.008) and ureter (+0.007) do better when subtype mixes are subclustered, liver
  (-0.016), medulla (-0.012), lung, SCLC and skin (-0.006) worse. It was kept for what it does to the model's turns
  (section 2.6), which the scripted path, subclustering once, does not show.

## 4. Split only when the data support it: tested, not adopted

The aim was to name endothelial (and other) subtypes only where the sub-populations are separable in expression, so that
lung alveolus and heart (authors keep one "endothelial cell") stop losing while colorectum stroma, muscle vascular and
kidney (authors name the subtypes) keep their gains. Three separability measures were computed on the subtype groups the
refinement names, at the default clustering of each set (no labels used), and compared with what the authors did:

| set (author) | silhouette of subtype pairs (PCA, 20 PCs) | kNN agreement (random) | same cluster at a coarse clustering (Leiden 0.2) |
|---|---|---|---|
| lung alveolus (lumps) | capillary/vein 0.26, capillary/artery 0.25, vein/lymphatic 0.47 | 0.98 (0.31) | capillary + artery; vein apart; lymphatic apart |
| heart (lumps, lymphatic included) | capillary/broad 0.30, capillary/artery 0.50, artery/lymphatic 0.72 | 0.98 (0.31) | capillary + broad; artery apart; lymphatic apart |
| muscle vascular (splits) | capillary/vein 0.31, capillary/artery 0.14, vein/lymphatic 0.44 | 0.98 (0.42) | capillary + artery; vein apart; lymphatic apart |
| colorectum stroma (splits) | (coarse only) | | capillary + vein; artery apart; lymphatic apart |
| ureter (splits CD4 / CD8) | CD4/CD8 0.14 | 0.96 (0.33) | |

Muscle vascular, where the author names capillary, arteriole, artery and vein, is no more separable than lung or heart
(its capillary/artery silhouette is the lowest of all), and the coarse clustering keeps the same pairs together in sets
that split and sets that lump. The authors' granularity follows the study's focus (a vascular or stromal atlas names
vascular subtypes), not how separable the cells are, so no separability threshold gives "no loss on lung and heart"
while keeping muscle and kidney. Not adopted as such. What was adopted is a different data-support measure, the strength
of the subtype programme: endothelial subtypes are named only when some cluster's subtype panel scores >= 0.5 (section
2.6). It separates heart (best 0.40; author lumps) from muscle, colorectum and kidney (0.54-0.84; authors split), but
not lung (0.70; author lumps), so lung keeps v1.7's loss. Also adopted from this direction: one population is not split
into a name and its own "(low confidence)" twin (section 2.3), an ambiguous endothelial subtype is not merged into a
clear one, and a family split into subtypes names its remaining broad clusters by their clear best subtype.

## 5. What did not help

- **Separability-gated subtype naming** (section 4): no measure separated the sets whose authors split endothelium from
  those that lump it; not adopted.
- **Per-cell copy-number scores** (the first CNV version: windowed relative expression per cell, a cell's score as its
  mean absolute window value and its CNV correlation with its cluster-and-sample mean, as in Tirosh 2016): on crc, tuft
  and enteroendocrine clusters (normal) scored as high as small malignant clusters, and every normal-sample cell had a
  CNV correlation near 0.46, so no threshold separated them. **Arm means of the windowed profiles** separated crc well
  once normal-sample cells sitting in tumour clusters were left out of the reference, but called hepatocytes, proximal
  tubule cells and Langerhans cells (HLA class II on 6p) malignant in normal datasets run as if tumour. Both replaced by
  the part-level median statistic (section 2.1).
- **CNV calls where only immune and stromal reference cells exist** could not be tested for sensitivity on these sets:
  round 1's SCLC immune set has no tumour cells left and colorectum stroma no epithelium; crc's reference is its normal
  samples. Specificity with an immune/stromal reference was tested (section 2.1).
- **Coarser immune names** (one "T cell", one "macrophage / dendritic cell"): skin (author: one T cell, one macrophage
  label; CC 0.937) would gain, ureter and SCLC (authors split T-cell states) would lose; the same author-granularity
  problem as endothelium, not addressed.
- **Glutamatergic vs GABAergic and Cajal-Retzius in the organoid**: the author splits GABAergic cells into "GABAergic
  neuron" and "inhibitory interneuron" (no marker difference the panels know: LHX6 is 0% in all clusters) and labels a
  RELN+ cluster that also detects GAD1/GAD2 in 52-63% of cells "Cajal-Retzius cell" (the panel counts GAD1/2 against
  Cajal-Retzius, as the literature does). Not changed.
- **Airway club vs "lung secretory cell"**: mixed within every cluster (cluster ceiling 0.57); not resolvable by
  clustering at these resolutions; goblet cells (709) stay inside club-cell clusters.

## 6. Limits

- **Development data only, and in-sample.** Every set here was seen while building (round 1 and the development sets
  with labels in view, as permitted; round 2 since its results). Each rule names the set that motivated it; several are
  one set's fix (CNV: crc; muscle types: tendon; brain types: medulla; the ambiguous-endothelium rule: muscle vascular;
  the skin family and complement rule: skin; the endothelial family-strength rule: heart). The family-strength
  threshold, 0.5, is a round "clearly expressed" level (half the panel detected above the ambient floor), computed from
  expression alone, but it was chosen with the sets' panel maxima in view (heart 0.40; muscle, colorectum stroma and
  kidney 0.54-0.84) and with what their authors did known from the scores, so it is fitted to these sets as much as any
  rule here, and an unseen set near 0.5 can go either way. The specificity checks (normal sets run as if tumour; no change on the
  sets a rule was not built for) are the evidence that they do not hurt elsewhere, not that they help elsewhere.
- **No real-model run.** The scripted path takes the suggestions; the model accepted them unchanged in most v1.7 runs
  (section 1), but where it overrides them (crc r3, tendon) the replay keeps its mapping and the scripted run does not
  model it. The development check of section 7 is the test.
- **CNV calls** need tumour metadata (a disease, condition or sample-type value naming a cancer), at least 20 cells of a
  cluster from one sample, and an aneuploid tumour (several arm-level changes). Near-diploid tumours (e.g. MSI-high
  colorectal cancer), focal changes and tumours without normal reference cells in the data are missed: their clusters
  keep their marker names. Malignant immune cells (lymphoma, leukaemia) are not called (immune clusters are the
  reference). Gene positions are GRCh38; data aligned to another build keep most genes on the same arm.
- **Ambient floor** is the lowest detection over clusters of >= 30 cells; in a dataset of one lineage it also removes
  that lineage's shared markers from the subtype scores (they do not separate subtypes, so the subtype choice is
  unchanged, but scores are lower).
- **Author granularity** still decides much of what is left: endothelium in lung and heart, T-cell and myeloid states in
  skin, ureter, SCLC and meninges, club vs secretory cells in airway, generic fetal-kidney labels. The panels name
  biology; they cannot know the level an author chose.

## 7. Real-model development check (not run here)

The candidate rule of `eval/CONFIRMATORY-3.md`: the 20 seen sets, 3 runs each (60 runs), the same suite, seeds and
45-minute limit as eval-v1.7-rc1's check, scored with `eval/score_annotation.py`; the version with the higher mean ARI
over the 20 sets is chosen (ties to the earlier tag). `eval/chain_v18_devcheck.sh` does it (three streams on one GPU, as
the v1.7 run on the same sets) and writes the comparison with v1.7-rc1 and CC per round. From the main checkout,
after this branch is merged (a merge, not a squash, so the commit keeps its hash):

    # 1. tag the candidate (local, not pushed) and build its frozen environment
    git tag eval-v1.8-rc1 "$(git log -1 --format=%H --diff-filter=A -- project/eval/SCRNA-DIAGNOSIS-4.md)"   # the commit adding this file
    git show --stat --format='%h %s' eval-v1.8-rc1 | head -3
    git worktree add ~/Code/cs2680-eval-v1.8-rc1 eval-v1.8-rc1
    (cd ~/Code/cs2680-eval-v1.8-rc1/project && uv sync --frozen --all-extras && \
       .venv/bin/python -c "import igraph, leidenalg, celltypist")

    # 2. the 60 runs (cluster GPU via the tunnel, as for v1.7); three streams, about 3.5 h (v1.7's 60 took 3 h 28 min)
    cd project
    nohup caffeinate -ims bash eval/chain_v18_devcheck.sh >> eval/results/2026-12-04-v1.8-devcheck.log 2>&1 &

    # 3. the rule: mean ARI over the 20 sets = mean of the two rounds' means (10 sets each), BA (v1.8) vs SB (v1.7)
    cat eval/results/2026-12-04-v1.8-devcheck/stats_r1.txt eval/results/2026-12-04-v1.8-devcheck/stats_r2.txt

The CellTypist models need no change (same registry and files as v1.7). Nothing is downloaded during a run: the gene
positions are in the package.

What to read in the runs besides ARI: whether crc runs keep "malignant cell" (or rename it after
`scrna.malignant_named_normal`), whether the tendon runs accept the muscle-fibre names instead of renaming them,
whether heart runs keep one "endothelial cell", the forebrain runs' handling of the glutamatergic/GABAergic veto,
whether `scrna_subcluster` is called only for the listed lineage mixes, and turns. Expected from the scripted path
(section 3.1) and the replays (3.2), if the model takes the suggestions as often as in v1.7: about 0.70 over the 20
sets, against v1.7-rc1's 0.664 and CC's 0.683; round 2 stays close to CC (0.743 vs 0.746 scripted).
