# scRNA annotation after confirmatory round 2: lineage vetoes, subtype panels, CellTypist as evidence, tissue-aware QC

Scope: why eval-v1.6 loses ARI to Claude Code (CC) on round 2 (`eval/CONFIRMATORY-2-RESULTS.md`: 0.678 vs 0.746, CC
higher on 7 of 10 sets), the tool changes made for it, and their effect measured without the model. Data: round-1
confirmatory sets (`c_*`), the four development-check sets of `eval/SCRNA-DIAGNOSIS-2.md` (dental pulp, hippocampus,
endometrium immune, gut epithelium) and round 2 (`r2_*`). No new data. ARI is `eval/score_annotation.py`'s (cells the run
kept).

Design and tuning used round 1 and the development sets; round 2 is reported separately as the less-biased check.
**Disclosure:** the round-2 error kinds (wrong-lineage names in muscle and organoid, coarse names, heavy QC) were
described in the task before this work started. While building I re-ran three round-2 runs (muscle_vascular r1 and
forebrain_organoid r1, the two cases the task asked about, and kidney_normal r1 to check the QC finding); one rule
(family consolidation, section 2.2) came from the muscle r1 replay. All round-2 numbers in sections 3.1-3.4 come from
one pass with the measured tools, after the last tuning change. Two fixes made after reading that pass are measured
separately (section 3.5).

Code (branch `worktree-agent-a30c0d3fc7b61c153`): tools in 12af55c9, 9305e2dd, cdb205a9 (the measured version),
f934bfa3 (post-check fixes) and ffeb2679 (result size); tests in 5a5bafe9 and 58e3fc50; the replay decomposition in
fffb0bed; merged with main in 4b4be4dd and efb5cb58. Run outputs stay out of git (summaries copied to
`eval/results/2026-12-03-scrna-diagnosis-3/` in the main checkout).

## Summary

- **Why the v1.6 check let the named cases through** (section 1): in muscle it created them. Suggestions were replaced
  whenever a z-score check of canonical markers called them contradicted, and those z-scores depend on what else is in
  the dataset: in a vascular set with no immune cells, ambient S100A8/9 made "myeloid" the top score of a smooth-muscle
  cluster (-> "classical monocyte") and "fibroblast" that of lymphatic endothelium. In the organoid, the model's own
  mapping swapped glutamatergic and GABAergic names, and the check had a single "neuron" type, so nothing flagged it.
- **What changed** (section 2): lineage vetoes on marker detection (immune names need PTPRC, epithelial / endothelial /
  mural / neuronal names their lineage's markers, glutamatergic vs GABAergic must agree), applied to suggestions and as
  a blocking finding with the fix; nine subtype families from curated panels with sources, applied to the suggestions
  (and to subtype-mixed clusters part by part on accept) and shown by a new `scrna_subtypes` tool; `scrna_celltypist`
  as evidence with local models and their training sources in provenance; per-sample MAD QC, tissue mitochondrial
  ceilings and a finding when QC removes most of one population.
- **Measured without the model** (section 3): replays of the recorded runs, round 1 0.648 -> 0.650 (CC 0.620), round 1's
  five hardest sets in the v1.6 development-check runs 0.438 -> 0.494 (CC 0.459), development sets 0.832 -> 0.845; round
  2 **0.678 -> 0.674** (CC 0.746). Scripted runs: round 1 0.630 -> 0.642, development 0.805 -> 0.824, round 2 0.696 ->
  0.693. Clear round-2 wins: kidney 0.824 -> 0.895 (CC 0.890) and muscle vascular 0.617 -> 0.742 (CC 0.816); losses
  where authors keep one label (crc malignant cells -0.110, heart endothelium -0.071). The round-2 goal of matching CC
  is not met without the model; the vetoes (which now block all three organoid runs' swapped mappings with the fix) and
  the QC finding act through the model, and need the real-model check (section 8).
- **CellTypist** (section 4): 2 of 24 x 17 set-model pairs overlap (c_liver_cd45neg x Healthy_Human_Liver,
  r2_muscle_vascular x Adult_Human_Vascular), none unknown. On sets without overlap, CellTypist-assisted scripted runs add
  +0.005 (round 1) and +0.007 (round 2).
- **QC**: on round 2's kidney runs, the new finding names the tubule populations a 15-20% mito cutoff removed (33-38% of
  cells); the per-sample tissue-aware suggestion removes 5%. Scripted kidney removal 29.3% -> 9.5% (pooled) or 5.1%
  (per sample).

## 1. Why the v1.6 label check let the two round-2 cases through

Both cases were found by re-running the recorded tool calls of round-2 run 1 (`agent_r2_muscle_vascular_r1`,
`agent_r2_forebrain_organoid_r1`) and reading the reference scores at the final clustering.

**Muscle vascular (accepted suggestions).** The check did not miss the wrong names: it made them. Since round 1 a
suggestion "never fails the label check": when the canonical-marker check calls it contradicted, the best-scoring type
it does not contradict is suggested instead. That check compares z-scores of canonical marker sets, computed across all
cells. Its values depend on the dataset's composition, and this set (author types: endothelium, smooth muscle,
pericytes; no immune cells, no fibroblasts) is the worst case:

| cluster (cells) | top markers | reference best | canonical z-scores | suggested by v1.6 | author |
|---|---|---|---|---|---|
| 8 (95) | ACTA1, CKM, DES, MB, TCAP | smooth muscle cell 0.40 | myeloid +1.61, mural +0.20 | classical monocyte (0.24) | 62% smooth muscle |
| 3 (279) | TFF3, CCL21, MMRN1, TFPI | lymphatic endothelium 0.70 | fibroblast +0.74, endothelial +0.17 | fibroblast (0.22) | lymphatic endothelium (214 of the 221) |
| 13 (453) | IL32, AIF1L, HOMER3 | lymphatic endothelium 0.30 | T cell +0.66, endothelial -0.27 | macrophage (0.19) | 99% blood vessel endothelial cell |

With almost no myeloid cells, a few ambient S100A8/S100A9/LYZ reads give a large myeloid z-score; with most cells
endothelial, endothelial genes have a high mean, so endothelial cells score near zero. The "contradicted" name was
replaced, and the replacement passed the same z-score check at `scrna_annotate`. The pericytes and mural cells named
"fibroblast" (clusters 12, 18: C1S, C1R, BGN, CXCL6) were the reference's own best type, a fibroblast-vs-mural question
the reference had no panel for.

**Forebrain organoid (the model's own mapping).** The final labels were the model's mapping, which named clusters the tool
suggested as GABAergic "Forebrain glutamatergic neuron" and one glutamatergic cluster "Forebrain GABAergic neuron". The
canonical check has a single "neuron" type, and `_same_type` (behind the "label differs from the reference" warning)
used the same word classes, so a glutamatergic/GABAergic swap was neither blocked nor warned about. The run went on to
80 turns (31 `scrna_annotate` calls, mostly with this mapping).

**Fix.** Lineage vetoes on detection, not z-scores (section 2.1), used both for suggestions and for labels;
glutamatergic and GABAergic are different types everywhere.

## 2. What changed (tools only; `assays/scrna.py`, `scrna_subtypes.py`, `scrna_celltypist.py`, `tools_scrna.py`; data files `scrna_panels.json`, `celltypist_models.json`)

Panels and thresholds come from the literature and marker databases; every marker set in `scrna_panels.json` names its
sources (PanglaoDB, CellMarker 2.0, HPA, Tabula Sapiens; Kalucka 2020 and Schupp 2021 for endothelium; Vanlandewijck
2018 and Muhl 2020 for mural cells and fibroblasts; Hao 2021 and Villani 2017 for blood immune subsets; Hodge 2019,
Nowakowski 2017 and Polioudakis 2019 for neurons and progenitors; Lake 2023 for kidney; Montoro 2018, Plasschaert 2018,
Travaglini 2020 and Deprez 2020 for airway; Haber 2017, Smillie 2019 and Elmentaite 2021 for intestine). No panel or
threshold was taken from an author label; truth was used only to score.

### 2.1 Lineage vetoes (`scrna_subtypes.veto`, `ScrnaSession._label_check`)

A lineage is present in a cluster when its two best-detected markers are detected in at least 20% of the cluster's cells
(share of cells, so it does not depend on what else is in the dataset).
- An immune name needs PTPRC (CD45) in >= 20% of the cells and its sub-lineage's markers (T: CD3D/E/G, CD2, TRAC;
  B: MS4A1, CD79A/B; myeloid: TYROBP, FCER1G, LYZ, CD68, CSF1R, ...; NK, ILC, mast, neutrophil, pDC). Plasma cells and
  microglia, which carry CD45 low, need their own markers instead.
- Epithelial, endothelial, mural and neuronal names need their lineage's markers (the epithelial panel includes PAX8,
  CDH16, HNF4A, HNF1B for kidney tubule and hepatocyte nuclei; the endothelial panel leaves out PECAM1, which leukocytes
  carry).
- A glutamatergic (excitatory, pyramidal) name is vetoed where GABAergic markers (GAD1/2, SLC32A1, DLX1/2/5/6, LHX6) are
  detected in >= 40% of the cells and glutamatergic ones (SLC17A7/6, NEUROD2/6, TBR1, SATB2) in < 25%, and the reverse
  ("interneuron" and "inhibitory" count as GABAergic). (In the measured version such a name was also vetoed when its own
  panel was not detected; f934bfa3 drops that, section 3.5.)
- A reference type whose own markers clearly score (>= 0.25 for tissue types, 0.4 for immune types) is not vetoed for a
  missing generic panel (hepatocyte nuclei detect ALB and APOA1 but few keratin transcripts); a glutamatergic/GABAergic
  contradiction always counts.
- The round-1 z-score check stays behind the vetoes: it still vetoes a name whose own lineage markers are weak (below
  50% presence, or below 0.6 x another lineage's), and it is the only check for names without a lineage panel (OPC,
  astrocyte, erythrocyte, fibroblast, ...). Where the name's lineage is clearly expressed, z-scores no longer overrule it.

Suggestions obey the vetoes (a vetoed suggestion is replaced by the best type that is not vetoed), and a vetoed label in
`scrna_annotate` is the blocking finding `scrna.label_contradicts_markers`, now with the reason, the lineage the markers
show and a concrete fix (`mapping {'8': 'smooth muscle cell'}`, the reference suggestion). `_same_type` treats
glutamatergic and GABAergic as different, so a swap also gets the "label differs from the reference" warning.

### 2.2 Subtype refinement (`ScrnaSession._refine`, `_mixed_detail`, tool `scrna_subtypes`)

Nine families: endothelial (artery, vein, capillary, lymphatic; glomerular capillary and vasa recta in kidney), stromal
(pericyte, vascular and visceral smooth muscle, fibroblast; mesangial cell in kidney), lymphoid (CD4, CD8, Treg,
gamma-delta T, NK, ILC), myeloid (classical and non-classical monocyte, macrophage, conventional and mature DC), B lineage
(B, plasma), neural (glutamatergic, GABAergic; Cajal-Retzius, radial glia and intermediate progenitors in developing
tissue: fetal stage words, or EOMES+ / cycling SOX2+PAX6+ groups in the data), kidney nephron (proximal tubule, thin
descending and thick ascending limb, DCT, connecting tubule, principal, alpha and beta intercalated, podocyte, parietal
epithelium), airway epithelium (basal, suprabasal, club, goblet, multiciliated, deuterosomal, ionocyte, neuroendocrine,
tuft) and intestinal epithelium (stem, TA, colonocyte, enterocyte, goblet, tuft, EEC, BEST4, Paneth).

- After the broad reference call, every cluster whose suggestion is a family's broad name or one of its subtypes is
  scored on the family's panels over all clusters suggested into that family. Score of a subtype: mean over its four
  best markers of (half the share of cells detecting the marker + half its detection above the family's median
  cluster), minus half the detection of its negative markers. The best subtype is named at >= 0.30 with a lead of 0.08;
  otherwise the broad name stays (not when the family's lineage markers are absent, nor when the subtype is vetoed).
- One population, one name: a cluster left at a broad name whose best subtype (>= 0.15) is one the family's other
  clusters were named takes that name; a reference endothelial subtype its panel does not confirm falls back to
  "endothelial cell".
- `scrna_annotate(accept_suggested=true)` names the parts of clusters that mix subtypes of one family (within-cluster
  Leiden, parts of >= 20 cells and 15% with a subtype lead of >= 0.12), cell by cell; the cluster IDs do not change, so
  later calls that name clusters still work. Clusters that mix lineages stay whole (listed for `scrna_subcluster`). A
  mapping entry keeps a cluster whole and named as given.
- `scrna_subtypes` shows the scores per cluster (top subtypes with marker detection, why no subtype, lineage presence,
  mixed parts); the names stay the model's choice.
- Labels that differ only in case, punctuation or plural are written as one.

### 2.3 CellTypist as evidence (tool `scrna_celltypist`)

- `scrna_celltypist(model='auto'|name, majority_voting=true)` labels every cell with a CellTypist model (CellTypist's
  own best-match rule, computed in chunks) and stores per-cell labels and confidences (`scrna/celltypist/cells`) and a
  vote per cluster (`scrna/celltypist/clusters`, `scrna/celltypist/<cluster>/top_pct`). Majority voting is over the
  session's clusters.
- `auto` picks by tissue (heart, lung/airway, gut, liver, adult skin, developing or adult brain, hippocampus, developing
  retina, pancreas, endometrium, skeletal muscle -> vascular model, fetal -> pan-fetal); other tissues (kidney, adult
  retina, tendon, ...) get the immune model, whose votes are shown only for immune clusters (scope: immune / vascular /
  all).
- The vote appears in `scrna_markers`' suggestions and in `scrna_annotate`'s rows; `scrna.celltypist_disagrees` (warn)
  says when CellTypist puts a cluster in another lineage than its label. It never changes a suggestion or a label, and
  never overrides a marker veto.
- Models are read from the folders `environment.celltypist_dirs` lists (`$BENCHANALYST_CELLTYPIST_MODELS`, then
  `$CELLTYPIST_FOLDER` or `~/.celltypist`, `data/models`); nothing is downloaded during an analysis. A missing model is a
  tool error with the download command. The provenance of the stored results (with the training studies and the file's
  sha256), the recipe op (`run_celltypist`, replayable), the methods paragraph (with the training studies) and
  `environment.record_backend("celltypist.model", ...)` (environment.json) name the model and its version.

### 2.4 Tissue-aware QC

- `scrna_qc_summary` suggests thresholds per sample as well as pooled (median +/- 5 MAD of log genes and counts, median
  + 3 MAD of % mito, at least 5%); `scrna_filter(per_sample=true)` applies them (the per-sample values are recorded in
  the recipe).
- The % mito suggestion is at least the tissue's ceiling: kidney 50, liver 50, heart 30, skeletal muscle 30
  (Osorio & Cai 2021: a fixed 5-10% cutoff removes healthy cells in high-energy tissues).
- `scrna.qc_removes_cluster` (warn): a quick pre-QC clustering of all cells (log CP10k, 2,000 HVG, 20 PCs, Leiden 0.5)
  shows which populations the suggested (`scrna_qc_summary`) or applied (`scrna_filter`) thresholds would remove > 50% of,
  with their top genes, the criterion and the mito level, and suggests a cutoff.

## 3. Results without the model

### 3.1 Replays of the recorded runs

Every recorded `scrna_*` call (and `exclude_samples`, `record_conditions`, `write_values_csv`) of each run was re-executed in
order through the tool registry on the task's data (`eval/scrna_replay.py`; Leiden via igraph 1.0.0, as in the runs), and
the last `cell_labels.csv` written was scored, with the cluster-level decomposition of `eval/SCRNA-DIAGNOSIS-2.md`
section 1 (cluster ceiling: the run's final clusters named by their majority author type; collapse: ARI gained by
splitting each label by its clusters' majority author type; over-split: ARI gained by merging labels of the same
majority author type). **Before** = main's tools (eval-v1.6's scRNA tools; for the rc1 and v1.5 runs, whose tools were
older, this is SCRNA-DIAGNOSIS-2's "after" column, without the automatic sample column, as there). **After** = the
measured tools (cdb205a9). CC = Claude Code's runs on the same sets (round 1: `2026-11-28-confirmatory/cc`; round 2:
`2026-12-03-confirmatory-r2/cc`; development: `2026-11-21-claude-code`, which has only endometrium and hippocampus);
CC has no cluster table, so only its label-level over-split is shown. Means of 3 runs.

#### Round 1 (rc1 runs, 2026-11-28)

| set | runs | recorded | before | after | change | CC | cluster ceiling b/a | collapse b/a | over-split b/a | CC over-split | labels b/a |
|---|---|---|---|---|---|---|---|---|---|---|---|
| c_brain_ms_oligo | 3 | 0.847 | 0.848 | 0.848 | +0.000 | 0.894 | 0.922 / 0.922 | 0.016 / 0.016 | 0.053 / 0.053 | 0.047 | 16.7 / 17.7 |
| c_colon_development | 3 | 0.301 | 0.301 | 0.382 | +0.081 | 0.233 | 0.597 / 0.597 | 0.147 / 0.073 | 0.076 / 0.096 | 0.258 | 6.3 / 7.0 |
| c_colorectum_stromal | 3 | 0.486 | 0.532 | 0.682 | +0.150 | 0.588 | 0.861 / 0.861 | 0.303 / 0.154 | 0.020 / 0.019 | 0.000 | 10.0 / 12.0 |
| c_kidney_fetal | 3 | 0.381 | 0.527 | 0.529 | +0.001 | 0.611 | 0.603 / 0.603 | 0.044 / 0.044 | 0.034 / 0.033 | 0.024 | 14.7 / 15.0 |
| c_liver_cd45neg | 3 | 0.874 | 0.963 | 0.964 | +0.000 | 0.972 | 0.968 / 0.968 | 0.001 / 0.001 | 0.003 / 0.003 | -0.000 | 7.3 / 9.0 |
| c_lung_alveolus | 3 | 0.909 | 0.908 | 0.733 | -0.175 | 0.550 | 0.973 / 0.973 | 0.007 / 0.006 | 0.019 / 0.201 | 0.412 | 16.3 / 19.0 |
| c_meninges_immune | 3 | 0.349 | 0.349 | 0.319 | -0.030 | 0.333 | 0.706 / 0.706 | 0.330 / 0.385 | 0.000 / 0.000 | 0.000 | 12.7 / 11.0 |
| c_sclc_immune | 3 | 0.536 | 0.536 | 0.532 | -0.004 | 0.532 | 0.624 / 0.624 | 0.051 / 0.050 | 0.028 / 0.032 | 0.066 | 14.3 / 15.0 |
| c_skin_aging | 3 | 0.865 | 0.863 | 0.857 | -0.005 | 0.937 | 0.955 / 0.955 | 0.032 / 0.032 | 0.054 / 0.060 | 0.016 | 14.7 / 15.7 |
| c_ureter_immune | 3 | 0.651 | 0.649 | 0.649 | -0.000 | 0.554 | 0.787 / 0.787 | 0.062 / 0.063 | 0.077 / 0.075 | 0.092 | 14.3 / 14.3 |
| **mean of 10** | | 0.620 | **0.648** | **0.650** | **+0.002** | 0.620 (n=10) | 0.800 / 0.800 | 0.099 / 0.082 | 0.036 / 0.057 | | 12.7 / 13.6 |

Replay before = recorded in 16 of 30 runs; ARI changed by more than 0.001 in 19; failed calls (the model's own errors, replayed) 18 before, 18 after; final annotations with the blocking label check 6 before, 6 after; BA after above CC on 4 of 10 sets.

#### Round-1 sets, v1.6 development check (2026-12-02)

| set | runs | recorded | before | after | change | CC | cluster ceiling b/a | collapse b/a | over-split b/a | CC over-split | labels b/a |
|---|---|---|---|---|---|---|---|---|---|---|---|
| c_colon_development | 3 | 0.294 | 0.294 | 0.370 | +0.076 | 0.233 | 0.675 / 0.675 | 0.135 / 0.061 | 0.107 / 0.141 | 0.258 | 6.0 / 7.0 |
| c_colorectum_stromal | 3 | 0.545 | 0.545 | 0.758 | +0.214 | 0.588 | 0.868 / 0.868 | 0.316 / 0.091 | -0.001 / 0.006 | 0.000 | 10.0 / 14.0 |
| c_kidney_fetal | 3 | 0.497 | 0.497 | 0.490 | -0.007 | 0.611 | 0.625 / 0.625 | 0.031 / 0.031 | 0.090 / 0.094 | 0.024 | 15.7 / 15.7 |
| c_meninges_immune | 3 | 0.344 | 0.344 | 0.344 | +0.000 | 0.333 | 0.685 / 0.685 | 0.318 / 0.318 | 0.000 / 0.000 | 0.000 | 12.0 / 12.0 |
| c_sclc_immune | 3 | 0.510 | 0.510 | 0.509 | -0.000 | 0.532 | 0.592 / 0.592 | 0.051 / 0.051 | 0.025 / 0.025 | 0.066 | 13.7 / 13.7 |
| **mean of 5** | | 0.438 | **0.438** | **0.494** | **+0.056** | 0.459 (n=5) | 0.689 / 0.689 | 0.170 / 0.110 | 0.044 / 0.053 | | 11.5 / 12.5 |

Replay before = recorded in 15 of 15 runs; ARI changed by more than 0.001 in 8; failed calls (the model's own errors, replayed) 23 before, 23 after; final annotations with the blocking label check 2 before, 1 after; BA after above CC on 3 of 5 sets.

#### Development-check sets (v1.5 runs, 2026-11-30)

| set | runs | recorded | before | after | change | CC | cluster ceiling b/a | collapse b/a | over-split b/a | CC over-split | labels b/a |
|---|---|---|---|---|---|---|---|---|---|---|---|
| dental_pulp | 3 | 0.963 | 0.963 | 0.965 | +0.001 |  | 0.969 / 0.969 | 0.002 / 0.002 | 0.004 / 0.005 |  | 16.7 / 17.7 |
| endometrium_immune | 3 | 0.765 | 0.765 | 0.765 | +0.000 | 0.759 | 0.884 / 0.884 | 0.025 / 0.025 | 0.093 / 0.093 | 0.102 | 18.0 / 18.0 |
| gut_epithelium | 3 | 0.630 | 0.633 | 0.683 | +0.050 |  | 0.795 / 0.795 | 0.133 / 0.080 | 0.000 / 0.000 |  | 8.0 / 9.0 |
| hippocampus | 3 | 0.966 | 0.966 | 0.966 | +0.000 | 0.988 | 0.976 / 0.976 | 0.001 / 0.001 | 0.005 / 0.005 | 0.004 | 10.0 / 10.0 |
| **mean of 4** | | 0.831 | **0.832** | **0.845** | **+0.013** | 0.873 (n=2) | 0.906 / 0.906 | 0.040 / 0.027 | 0.026 / 0.026 | | 13.2 / 13.7 |

Replay before = recorded in 9 of 12 runs; ARI changed by more than 0.001 in 5; failed calls (the model's own errors, replayed) 8 before, 8 after; final annotations with the blocking label check 1 before, 1 after; BA after above CC on 1 of 2 sets.

#### Round 2 (eval-v1.6 runs, 2026-12-03)

| set | runs | recorded | before | after | change | CC | cluster ceiling b/a | collapse b/a | over-split b/a | CC over-split | labels b/a |
|---|---|---|---|---|---|---|---|---|---|---|---|
| r2_airway | 3 | 0.397 | 0.397 | 0.361 | -0.036 | 0.541 | 0.565 / 0.565 | 0.100 / 0.118 | 0.032 / 0.023 | 0.024 | 6.7 / 7.0 |
| r2_crc_epithelial | 3 | 0.658 | 0.658 | 0.549 | -0.110 | 0.856 | 0.937 / 0.937 | 0.057 / 0.053 | 0.218 / 0.254 | 0.002 | 11.7 / 13.0 |
| r2_eye_nonneuronal | 3 | 0.974 | 0.974 | 0.974 | +0.000 | 0.974 | 0.981 / 0.981 | 0.001 / 0.001 | 0.005 / 0.005 | 0.004 | 17.3 / 17.3 |
| r2_forebrain_organoid | 3 | 0.260 | 0.260 | 0.260 | +0.000 | 0.514 | 0.763 / 0.763 | 0.361 / 0.361 | 0.005 / 0.005 | 0.005 | 6.3 / 6.3 |
| r2_heart_infarct | 3 | 0.855 | 0.855 | 0.784 | -0.071 | 0.837 | 0.972 / 0.972 | 0.012 / 0.010 | 0.096 / 0.175 | 0.128 | 16.3 / 18.7 |
| r2_kidney_normal | 3 | 0.824 | 0.824 | 0.895 | +0.071 | 0.890 | 0.953 / 0.953 | 0.114 / 0.022 | 0.012 / 0.021 | 0.019 | 17.3 / 22.7 |
| r2_medulla_sensory | 3 | 0.751 | 0.751 | 0.725 | -0.026 | 0.758 | 0.979 / 0.979 | 0.044 / 0.043 | 0.089 / 0.083 | 0.203 | 13.0 / 13.0 |
| r2_muscle_vascular | 3 | 0.617 | 0.617 | 0.742 | +0.124 | 0.816 | 0.867 / 0.867 | 0.201 / 0.090 | 0.003 / 0.002 | 0.000 | 8.0 / 8.7 |
| r2_retina_adult | 3 | 0.679 | 0.679 | 0.679 | +0.000 | 0.666 | 0.689 / 0.689 | 0.009 / 0.009 | 0.000 / 0.000 | 0.001 | 10.0 / 10.0 |
| r2_tendon_hamstring | 3 | 0.768 | 0.768 | 0.768 | +0.000 | 0.603 | 0.942 / 0.942 | 0.094 / 0.094 | 0.066 / 0.066 | 0.200 | 12.3 / 12.3 |
| **mean of 10** | | 0.678 | **0.678** | **0.674** | **-0.005** | 0.746 (n=10) | 0.865 / 0.865 | 0.099 / 0.080 | 0.053 / 0.063 | | 11.9 / 12.9 |

Replay before = recorded in 30 of 30 runs; ARI changed by more than 0.001 in 17; failed calls (the model's own errors, replayed) 14 before, 14 after; final annotations with the blocking label check 0 before, 10 after; BA after above CC on 3 of 10 sets.

Reading the tables:
- **Round 1 and development data: +0.002 (round-1 rc1 runs), +0.056 (the v1.6 development-check runs on round 1's five
  hardest sets), +0.013 (development sets).** Gains where authors name subtypes or lineages the old names merged:
  colorectum stroma +0.150 / +0.214 (endothelial subtypes; collapse 0.30 -> 0.15 / 0.32 -> 0.09), colon development
  +0.081 / +0.076 and gut epithelium +0.050 (intestinal epithelial subtypes). Losses: lung alveolus -0.175 (the author's
  single "endothelial cell" now split into capillary, venous and arterial; over-split 0.02 -> 0.20) and meninges -0.030
  (myeloid subtypes re-assigned within an author granularity the markers do not resolve).
- **Round 2 (the less-biased check): -0.005 (0.678 -> 0.674; CC 0.746).** Kidney +0.071 (0.824 -> 0.895, CC 0.890:
  nephron segments and endothelial subtypes; collapse 0.11 -> 0.02) and muscle vascular +0.124 (0.617 -> 0.742, CC 0.816:
  the wrong-lineage names gone, endothelial subtypes named; collapse 0.20 -> 0.09) gain. Colorectal-cancer epithelium
  loses 0.110 (stem, transit-amplifying and enterocyte names spread over the author's single "malignant cell"), heart
  0.071 (the author's single "cardiac endothelial cell" split into subtypes, as in lung), airway 0.036 and medulla
  0.026 (glutamatergic cerebellar granule cells vetoed to "neuron": a check that went beyond the task's rule; fixed after
  this pass, section 3.5). Forebrain organoid and tendon are unchanged because their final labels were the model's own
  mapping, which a replay keeps; eye and retina because no panel family covers their accepted types.
- **The vetoes act through the model.** In the replays, the final annotation now carries the blocking
  `scrna.label_contradicts_markers` in 10 round-2 runs (0 before): all three forebrain runs (for example cluster 3,
  "Forebrain glutamatergic neuron": GABAergic markers in 91% of its cells, glutamatergic in 22%; cluster 0, "Interneuron":
  glutamatergic markers in 93%), muscle r3 (two "macrophage" clusters with PTPRC in 2-3% of cells), tendon r1/r3, heart
  r3 and retina r1-r3. The retina cases were accepted suggestions that a split part had inherited; that is a tool bug,
  fixed after this pass (section 3.5). In a real run the model gets the reason and the fix; a replay keeps the recorded
  labels.
- The cluster ceiling does not change (no clustering change); the gain is collapse, the loss over-split.

### 3.2 Scripted runs

`eval/scrna_scripted.py` (one deterministic run per set: load with donors as samples, QC with the suggested thresholds and
doublet removal, default processing, markers, `scrna_subcluster` on the clusters listed as mixed, `scrna_annotate(
accept_suggested=true)`), before (main) and after (cdb205a9), plus two options: `--celltypist` (runs
`scrna_celltypist(model='auto')` and names a cluster by CellTypist's vote where the marker suggestion is low confidence or
kept apart and >= 60% of its cells get the same CellTypist label inside the model's scope, dropping any such name the
lineage check blocks) and `--per-sample-qc` (`scrna_filter(per_sample=true)`).

| set | before | after | after + CellTypist | after + per-sample QC |
|---|---|---|---|---|
| c_colon_development | 0.332 | 0.433 | 0.433 | 0.451 |
| c_brain_ms_oligo | 0.850 | 0.850 | 0.849 | 0.839 |
| c_kidney_fetal | 0.468 | 0.462 | 0.514 | 0.469 |
| c_colorectum_stromal | 0.547 | 0.762 | 0.766 | 0.773 |
| c_liver_cd45neg | 0.974 | 0.951 | 0.951 | 0.971 |
| c_lung_alveolus | 0.896 | 0.721 | 0.721 | 0.741 |
| c_meninges_immune | 0.344 | 0.308 | 0.306 | 0.316 |
| c_sclc_immune | 0.493 | 0.540 | 0.539 | 0.438 |
| c_skin_aging | 0.859 | 0.849 | 0.848 | 0.855 |
| c_ureter_immune | 0.540 | 0.544 | 0.544 | 0.564 |
| dental_pulp | 0.964 | 0.967 | 0.966 | 0.968 |
| hippocampus | 0.977 | 0.977 | 0.977 | 0.984 |
| endometrium_immune | 0.767 | 0.773 | 0.769 | 0.762 |
| gut_epithelium | 0.511 | 0.580 | 0.580 | 0.574 |
| r2_airway | 0.363 | 0.337 | 0.401 | 0.322 |
| r2_crc_epithelial | 0.708 | 0.590 | 0.590 | 0.584 |
| r2_eye_nonneuronal | 0.956 | 0.955 | 0.955 | 0.956 |
| r2_forebrain_organoid | 0.511 | 0.472 | 0.472 | 0.476 |
| r2_heart_infarct | 0.852 | 0.795 | 0.795 | 0.796 |
| r2_kidney_normal | 0.815 | 0.896 | 0.896 | 0.911 |
| r2_medulla_sensory | 0.754 | 0.727 | 0.727 | 0.734 |
| r2_muscle_vascular | 0.596 | 0.752 | 0.752 | 0.803 |
| r2_retina_adult | 0.671 | 0.671 | 0.671 | 0.677 |
| r2_tendon_hamstring | 0.738 | 0.736 | 0.736 | 0.736 |
| **round 1 mean (10)** | **0.630** | **0.642** | **0.647** | **0.642** |
| **dev mean (4)** | **0.805** | **0.824** | **0.823** | **0.822** |
| **round 2 mean (10)** | **0.696** | **0.693** | **0.699** | **0.699** |

- **Without CellTypist (panels, vetoes, QC): round 1 +0.012 (0.630 -> 0.642), development +0.019, round 2 -0.003
  (0.696 -> 0.693).** The scripted path shows the same pattern as the replays: kidney +0.081 and muscle +0.156 on round 2,
  crc epithelium -0.118, heart -0.057, forebrain -0.039 (progenitors split between "radial glial cell" and its
  "(low confidence)" twin; the glutamatergic/GABAergic split itself is right: 2,891 of 2,965 "glutamatergic neuron"
  cells are the author's "cerebral cortex neuron"), lung -0.176 on round 1.
- **CellTypist-assisted** (sets with no training overlap with the model chosen; c_liver_cd45neg and r2_muscle_vascular
  left out, see section 4): round 1 (9 sets) 0.608 -> 0.613, development 0.824 -> 0.823, round 2 (9 sets) 0.687 ->
  0.694. It helps where a model fits the tissue and markers are unsure (fetal kidney +0.052 with the pan-fetal model,
  airway +0.064 with the HLCA model) and does nothing elsewhere; it overrode 0-7 low-confidence clusters per set, none
  of which the lineage check blocked.
- **Per-sample QC**: round 2 removes 2.4% of cells (2.8% with the pooled tissue-aware suggestion, 5.6% before): kidney
  29.3% -> 9.5% (pooled, kidney ceiling) -> 5.1% (per sample), muscle 8.4% -> 0.5-0.8%, with ARI kidney 0.896 -> 0.911,
  muscle 0.752 -> 0.803. On round 1 it costs on SCLC (0.540 -> 0.438) and helps colon development and ureter.

### 3.3 What each change gives (scripted ablations on round 1 and development; round-2 replay without refinement)

`BA_SCRNA_ABLATE` switches one change off (evaluation only): `no_refine` (no subtype refinement), `no_split` (no
part-by-part naming of subtype mixes), `no_veto` (the round-1 z-score check instead of the lineage vetoes),
`split_all` (also name the parts of clusters that mix lineages).

| set | before | after | no refinement | no subtype split | no vetoes | split mixed lineages too |
|---|---|---|---|---|---|---|
| c_colon_development | 0.332 | 0.433 | 0.332 | 0.433 | 0.433 | 0.433 |
| c_brain_ms_oligo | 0.850 | 0.850 | 0.850 | 0.850 | 0.850 | 0.854 |
| c_kidney_fetal | 0.468 | 0.462 | 0.462 | 0.462 | 0.435 | 0.462 |
| c_colorectum_stromal | 0.547 | 0.762 | 0.547 | 0.762 | 0.762 | 0.760 |
| c_liver_cd45neg | 0.974 | 0.951 | 0.968 | 0.951 | 0.951 | 0.951 |
| c_lung_alveolus | 0.896 | 0.721 | 0.899 | 0.720 | 0.721 | 0.730 |
| c_meninges_immune | 0.344 | 0.308 | 0.308 | 0.308 | 0.338 | 0.308 |
| c_sclc_immune | 0.493 | 0.540 | 0.540 | 0.543 | 0.541 | 0.540 |
| c_skin_aging | 0.859 | 0.849 | 0.859 | 0.849 | 0.849 | 0.856 |
| c_ureter_immune | 0.540 | 0.544 | 0.541 | 0.545 | 0.540 | 0.544 |
| dental_pulp | 0.964 | 0.967 | 0.964 | 0.967 | 0.967 | 0.967 |
| hippocampus | 0.977 | 0.977 | 0.977 | 0.977 | 0.977 | 0.977 |
| endometrium_immune | 0.767 | 0.773 | 0.773 | 0.767 | 0.773 | 0.773 |
| gut_epithelium | 0.511 | 0.580 | 0.518 | 0.580 | 0.580 | 0.580 |
| **round 1 mean (10)** | **0.630** | **0.642** | **0.631** | **0.642** | **0.642** | **0.644** |
| **dev mean (4)** | **0.805** | **0.824** | **0.808** | **0.823** | **0.824** | **0.824** |

- **Subtype refinement is almost all of the ARI change**: without it, round 1 is at the old level (0.631 vs 0.630) and
  development 0.808 vs 0.805. The vetoes matter for two sets in opposite directions (fetal kidney +0.027 with them,
  meninges -0.030); naming subtype mixes part by part and splitting mixed-lineage clusters add nothing in the scripted
  path, which already splits the clusters scrna_markers lists as mixed (in real runs the model often did not; not
  measured separately).
- **Replays without refinement** (vetoes, QC, split only): round 2 0.676 (before 0.678, with refinement 0.674); the
  round-1 sets' v1.6 development-check runs 0.436 (before 0.438, with refinement 0.494). Without the model in the loop,
  the vetoes change little: their effect is the fixes a model makes after a block.

### 3.4 QC

The replays keep the model's own thresholds, so their removal is unchanged. Re-applying each high-removal round-2 run's
last `scrna_filter` call with the new tools:

| run | its thresholds | removed | new finding | per-sample suggestion removes |
|---|---|---|---|---|
| kidney_normal r1 | max_pct_mito 15 | 38.2% | `scrna.qc_removes_cluster`: 5 pre-QC populations, 53-94% removed; four of them tubule populations removed mostly by max_pct_mito (top genes DEFB1/ATP1B1, UMOD/SLC12A1, TMEM213/SLC4A1, GPX3/ALDOB: distal, thick ascending limb, intercalated and proximal tubule cells) | 5.1% |
| kidney_normal r2 | max_pct_mito 20 | 33.1% | the same, 3 populations | 4.9% |
| crc_epithelial r2, r3 | max_pct_mito 25 | 31.8%, 29.2% | colonocytes (SLC26A3, FABP1, PIGR; median 26% mito), 56% removed | 1.3% |

(The suggested pooled ceiling was 50% for both: kidney, and the liver metastasis samples of the crc set. Claude Code's
runs used 50% for kidney and 30-35% for crc, and removed 11% and 7%.) In the scripted runs the tissue ceiling cut
removal on kidney from 29.3% to 9.5% and on fetal kidney from 9.3% to 1.0%.

### 3.5 Fixes made after reading the round-2 replays (f934bfa3), measured separately

Two checks in the measured tools were wrong in ways the round-2 replays showed; both are fixed, and these numbers are not
a clean test any more:
- a part of a split cluster inherited its parent's type even when its own markers ruled that type out (retina r1-r3:
  an accepted suggestion then drew a block);
- a glutamatergic name was vetoed when the glutamatergic panel was not detected, which goes beyond the task's rule (a
  contradiction between the classes); cerebellar granule cells in the medulla set lost their name.

Replays (mean ARI; runs whose final annotation is blocked by the label check):

| runs | before | measured | after fixes | blocked: measured / after fixes |
|---|---|---|---|---|
| round 1 (rc1 runs) (10 sets) | 0.648 | 0.650 | 0.650 | 6 / 3 |
| round-1 sets, v1.6 dev-check runs (5 sets) | 0.438 | 0.494 | 0.494 | 1 / 1 |
| development sets (v1.5 runs) (4 sets) | 0.832 | 0.845 | 0.845 | 1 / 0 |
| round 2 (10 sets) | 0.678 | 0.674 | 0.674 | 10 / 7 |

Round 2 per set (replay mean of 3; scripted):

| set | replay before | measured | after fixes | scripted before | measured | after fixes | CC |
|---|---|---|---|---|---|---|---|
| r2_airway | 0.397 | 0.361 | 0.361 | 0.363 | 0.337 | 0.337 | 0.541 |
| r2_crc_epithelial | 0.658 | 0.549 | 0.549 | 0.708 | 0.590 | 0.590 | 0.856 |
| r2_eye_nonneuronal | 0.974 | 0.974 | 0.974 | 0.956 | 0.955 | 0.955 | 0.974 |
| r2_forebrain_organoid | 0.260 | 0.260 | 0.260 | 0.511 | 0.472 | 0.472 | 0.514 |
| r2_heart_infarct | 0.855 | 0.784 | 0.784 | 0.852 | 0.795 | 0.795 | 0.837 |
| r2_kidney_normal | 0.824 | 0.895 | 0.895 | 0.815 | 0.896 | 0.896 | 0.890 |
| r2_medulla_sensory | 0.751 | 0.725 | 0.731 | 0.754 | 0.727 | 0.733 | 0.758 |
| r2_muscle_vascular | 0.617 | 0.742 | 0.742 | 0.596 | 0.752 | 0.752 | 0.816 |
| r2_retina_adult | 0.679 | 0.679 | 0.679 | 0.671 | 0.671 | 0.671 | 0.666 |
| r2_tendon_hamstring | 0.768 | 0.768 | 0.768 | 0.738 | 0.736 | 0.736 | 0.603 |
| **mean** | **0.678** | **0.674** | **0.674** | **0.696** | **0.693** | **0.694** | **0.746** |

Scripted round 1 (10 sets): before 0.630, measured 0.642, after fixes 0.642

Scripted development (4 sets): before 0.805, measured 0.824, after fixes 0.824

Replays whose ARI the fixes change: 4 of 87: agent_c_skin_aging_r2 0.843 -> 0.850, agent_r2_medulla_sensory_r1 0.719 -> 0.726, agent_r2_medulla_sensory_r2 0.719 -> 0.726, agent_r2_medulla_sensory_r3 0.737 -> 0.741

The fixes change four of the 87 replays (medulla +0.004 to +0.007 per run, one skin run +0.007) and remove the blocks
on accepted suggestions (round 1: 6 -> 3 final annotations blocked; round 2: 10 -> 7); the round-2 blocks left are on
the model's own labels (the three forebrain mappings, muscle r3's "macrophage" endothelium, tendon r1/r3, heart r3).
Round 2 stays at 0.674 (replay) and 0.694 (scripted).

## 4. CellTypist: models, licences, training overlap

**Models.** The registered models (`benchanalyst/assays/celltypist_models.json`) are CellTypist's own files, read from
`~/.celltypist/data/models` on the laptop (already downloaded there on 2026-12-03; none is in git, nothing is downloaded
during an analysis). Versions and dates are those of CellTypist's `models.json`.

| model | version (date) | trained on | `auto` for |
|---|---|---|---|
| Immune_All_Low / Immune_All_High | v2 (2022-07-16) | Dominguez Conde 2022: 19 reference studies (20 tissues) plus its own 16-tissue data | tissues without a model (immune clusters only): kidney, ureter, dental pulp, adult retina, tendon |
| Human_Lung_Atlas | v2 (2023-05-17) | HLCA core (Sikkema 2023): 11 published + 3 unpublished datasets | lung, airway |
| Cells_Intestinal_Tract | v1 (2021-12-17) | Elmentaite 2021 (+ Elmentaite 2020) | gut |
| Healthy_Human_Liver | v1 (2023-09-14) | Guilliams 2022 | liver |
| Adult_Human_Skin | v1 (2023-09-22) | Reynolds 2021 | adult skin |
| Developing_Human_Brain | v1 (2022-10-29) | Braun 2023 | developing brain |
| Adult_Human_MTG | v1 (2024-09-05) | Allen Institute MTG 10x (SEA-AD) reference (inferred from its 127 types) | adult brain |
| Human_AdultAged_Hippocampus | v1 (2023-07-16) | Zhou 2022 | hippocampus |
| Human_Endometrium_Atlas | v1 (2025-01-09) | Mareckova 2024 + 6 public datasets | endometrium |
| Healthy_Adult_Heart | v1 (2023-02-27) | Kanemaru 2023 + Litvinukova 2020 | heart |
| Adult_Human_Vascular | v1 (2024-12-19) | Barnett 2024 + 12 public datasets (incl. Kedlian 2024 muscle) | skeletal muscle (vascular cells) |
| Pan_Fetal_Human | v2 (2022-04-23) | Suo 2022 + 6 fetal atlases | fetal tissue without an organ model |
| Fetal_Human_Retina, Adult_Human_PancreaticIslet, Cells_Lung_Airway, Human_Colorectal_Cancer, Adult_Human_PrefrontalCortex | | single studies (see the registry) | developing retina, pancreas; by name |

There is no adult kidney model: kidney relies on the panels (and the immune model for its immune cells).

**Licences.** celltypist code: MIT. The model files: no licence is stated (celltypist.org/models links only the Wellcome
Sanger Institute's general terms and asks users to cite Dominguez Conde 2022 and Xu 2023); each training dataset has its
own terms. The registry records this per model.

**Training overlap with the evaluation sets** (`eval/celltypist_overlap.json`: every set's CELLxGENE dataset and
collection ids and publication, every model's training studies, all 24 x 17 pairs). Two pairs overlap, the rest do not;
none is unknown:
- c_liver_cd45neg x Healthy_Human_Liver: the set is the CD45-negative part of Guilliams 2022, the model's only training
  source;
- r2_muscle_vascular x Adult_Human_Vascular: the set is part of Kedlian 2024's muscle atlas, one of the vascular model's
  training datasets.
Both are the `auto` choice for their set, so CellTypist-assisted numbers are not reported for those two sets. Weaker
points of the table (they do not change a status): the Immune_All count (18 studies in models.json, 19 in the paper),
the vascular model's list taken from its data-availability statement, Adult_Human_MTG's source inferred from its type
count, and r2_medulla_sensory's Allen donors, which may also be MTG reference donors (no shared cells or region).
For a later registered round, the registry's `training_sources` let the draw exclude datasets a model has seen.

## 5. What Claude Code did differently on these sets

From its cell-label tables and trajectories on round 2 (its method is described in `eval/SCRNA-DIAGNOSIS-2.md` section 2:
plain scanpy, hand-picked canonical markers per cluster, names written per cluster):
- **Muscle vascular (0.816):** capillary, arterial (artery + arteriole), venous and lymphatic endothelium named
  separately; pericytes and part of the smooth muscle lumped as "pericyte"; no immune names. The panels now give the
  same endothelial split (BA replay 0.742, scripted 0.752; 0.803 with per-sample QC).
- **Kidney (0.890):** nephron segments, intercalated and principal cells, one "endothelial cell", mito cutoff 50%
  (11% removed). BA now 0.895 (replay) / 0.896 (scripted).
- **Forebrain organoid (0.514):** five labels: excitatory neuron, inhibitory neuron (GABAergic, interneurons and
  Cajal-Retzius together), neural progenitor, radial glia. The tool's own suggestions do about as well in the scripted
  run (0.511 before, 0.472 after); the BA runs lost it with the model's swapped glutamatergic/GABAergic mapping (0.260),
  which the vetoes now block with the fix.
- **CRC epithelium (0.856):** one label for the malignant cells; QC at 30-35% mito (7% removed). The intestinal panels
  spread malignant cells over stem / transit-amplifying / enterocyte names (BA after 0.549 replay, 0.590 scripted).
- **Heart (0.837) and lung (round 1, 0.550):** CC split endothelium too in lung and lost (over-split 0.41); in heart it
  named endocardial, other blood and lymphatic endothelium (three labels where the panels give capillary, arterial,
  broad and lymphatic) and cardiomyocytes, which the reference has no type for (the panels' smooth-muscle family calls
  them "visceral smooth muscle cell", kept apart from the vascular smooth muscle).

## 6. What did not help, or was changed while building

- **The z-score check as the gatekeeper of suggestions** (round 1's design) was the cause of the muscle errors
  (section 1). It is kept only behind the detection vetoes, for names whose own lineage markers are weak.
- **An epithelial veto without the name's own markers** turned round-1 liver r1's 1,310-cell hepatocyte cluster into
  "adipocyte" (hepatocyte nuclei detect few keratin transcripts; ARI 0.96 -> 0.75 in that replay). Fixed by adding
  HNF4A/HNF1B to the epithelial panel and by letting a reference type whose own markers score >= 0.25 keep its name.
  An earlier commit message (9305e2dd) blamed cluster splitting for this; that was wrong (corrected in cdb205a9).
- **PECAM1 in the endothelial veto panel**: leukocytes carry it, so a T-cell cluster could pass as endothelial; removed.
- **Pan-endothelial genes (CLDN5, GJA5) in the descending vasa recta panel** named kidney arteries "vasa recta"
  (synthetic test); removed.
- **Subtype refinement without consolidation** split one smooth-muscle population into "smooth muscle cell" and
  "vascular associated smooth muscle cell" (round-2 muscle r1 replay 0.671 -> 0.590; found while checking that named
  case, see the disclosure), and one into "smooth muscle cell" and "visceral smooth muscle cell" (round-1 lung). The
  consolidation and the single-subtype rule fix both.
- **Endothelial subtypes cost ARI where the author keeps one "endothelial cell"**: round-1 lung alveolus (author: one
  blood "endothelial cell" of 5,874 cells) loses about 0.18 (replay r1 0.907 -> 0.73; scripted 0.896 -> 0.72), the same
  kind of loss Claude Code has there (its over-split loss 0.41). It was kept because it is the largest gain where the
  authors name the subtypes (colorectum stroma, muscle vascular). There is no marker-based way to know an author's
  granularity.
- **Naming the parts of clusters that mix lineages on accept_suggested** was not kept as the default (a precaution: the
  model's `scrna_subcluster` decides those); the `split_all` ablation measures it (+0.002, section 3.3).
- **The intestinal panels on tumour epithelium** (round 2, crc): stem, transit-amplifying (a proliferation program) and
  enterocyte names spread over the author's one "malignant cell" (-0.11). The panels name normal epithelial types; a
  cancer set needs the model to call malignant cells (copy-number or tumour markers), which no panel here does.
- **Endothelial subtypes in heart** (round 2): -0.07, the lung pattern again.
- **Two checks that were too strict or inconsistent** (found in the round-2 replays, fixed in f934bfa3, section 3.5): a
  split part inheriting a type its own markers rule out, and a glutamatergic name vetoed for its own panel missing.
- **CellTypist** gives little on these sets in the scripted path (+0.005 round 1, +0.007 round 2 on non-overlapping
  sets): where a fitting model exists the marker suggestions are usually already confident.
- **QC changes do not move replay ARI**: a replay re-applies the model's own thresholds. The tissue ceiling and the
  per-sample thresholds act through what the model chooses next (the new finding names the cutoff), or in the scripted
  runs. Keeping cells the old cutoff removed can lower ARI (removed cells are not scored).

## 7. Limits

- **In-sample design.** Everything was designed and tuned on round 1 and the development sets with their labels in
  view (as permitted). The round-2 error kinds were described to me in the task before I started; I also re-ran three
  round-2 runs while building (muscle_vascular r1 and forebrain_organoid r1, the two cases the task named, and
  kidney_normal r1, to check the new QC finding), and the consolidation rule came from the muscle r1 replay. Round 2 is
  therefore the less-biased check, not an untouched one. The full round-2 replay and scripted runs were made once, with
  the measured tools (frozen copy of cdb205a9's), after all tuning; two fixes made after reading those results
  (f934bfa3) are measured separately (section 3.5) and are not a clean test.
- **The round-2 check did not show a gain**: -0.005 (replay) and -0.003 (scripted); the goal of matching Claude Code
  (0.746) on round 2 is not met. The wins (kidney, muscle) are real and of the kind the task described; the losses come
  from author granularity (one endothelial or malignant label) that panels cannot read.
- **Replays measure only what accepted suggestions change.** Vetoes, CellTypist votes, the QC finding and the subtype
  tool act through the model's next choices. Forebrain organoid's replay is unchanged (the labels are the model's
  mapping); its scripted run shows what the tool's suggestions give. A real-model run is needed (section 8).
- **Author granularity decides much of the remaining ARI** (endothelial subtypes, macrophage subtypes in meninges, T-cell
  states in SCLC). The panels name biology; they cannot know which level an author chose.
- **Thresholds** (20% presence, PTPRC 20%, subtype 0.30 / lead 0.08, consolidation 0.15, own support 0.25 / 0.4,
  mito ceilings) were set from the literature and practice and checked, not fitted, on the development data.
- **Developing tissue** is detected from stage words or from EOMES+ / cycling SOX2+PAX6+ groups; organoids without such
  groups get no progenitor subtypes.
- **CellTypist** is evidence only; its value depends on the model fitting the tissue. Its votes are shown for immune or
  vascular clusters only when the model is an immune or vascular one. Two set x model pairs overlap; the table's weaker
  points are listed in section 4.
- **Tissue mito ceilings** (50% kidney/liver, 30% heart/muscle) are conservative upper bounds; a sample of dying cells
  in those tissues is still caught by the per-sample MAD rule and the high-mito-sample finding, but less strictly.

## 8. Real-model check (not run here: it needs the cluster GPU)

The same design as the v1.6 development check (`eval/chain_v16_devcheck.sh`): the candidate on round 1's five hardest
scRNA sets (now development data), 3 runs each with Qwen3.6, compared with eval-v1.6-rc1's runs on the same sets
(`eval/results/2026-12-02-v1.6-devcheck/v16rc1`, mean ARI 0.438). The analysis code runs on the laptop, so the
CellTypist models only need to be in `~/.celltypist/data/models` there (they are).

    # 1. a frozen checkout of the branch head (after merging to main), with its own environment, as for eval-v1.6-rc1
    git worktree add ~/Code/cs2680-eval-v1.7-rc1 <commit>
    cd ~/Code/cs2680-eval-v1.7-rc1/project && uv sync --frozen --all-extras && cd -
    ~/Code/cs2680-eval-v1.7-rc1/project/.venv/bin/python -c "import igraph, leidenalg, celltypist"

    # 2. the GPU job and tunnel, as in eval/chain_v16_devcheck.sh (sbatch serve_job.sh; deploy/cluster/tunnel.sh NODE)
    source deploy/cluster_env.sh
    OUT=eval/results/2026-12-04-v1.7-devcheck; mkdir -p $OUT
    SCRNA="c_colon_development c_meninges_immune c_kidney_fetal c_sclc_immune c_colorectum_stromal" \
      BENCH_ROOT=$HOME/Code/cs2680-eval-v1.7-rc1/project SYSTEMS=agent \
      nohup caffeinate -ims bash eval/heldout_v12_suite.sh $OUT/v17rc1 scrna >> $OUT/scrna.log 2>&1 &

    # 3. compare with v1.6-rc1 on the same sets (BA = candidate, SB slot = v1.6-rc1)
    .venv/bin/python eval/confirmatory_stats.py --arm BA=$OUT/v17rc1:agent \
      --arm SB=eval/results/2026-12-02-v1.6-devcheck/v16rc1:agent \
      --scrna c_colon_development,c_meninges_immune,c_kidney_fetal,c_sclc_immune,c_colorectum_stromal \
      --out $OUT/stats > $OUT/stats.txt

    # optional, if GPU time allows: the four development-check sets of SCRNA-DIAGNOSIS-2 (v1.5 runs as the reference)
    SCRNA="dental_pulp hippocampus endometrium_immune gut_epithelium" BENCH_ROOT=... SYSTEMS=agent \
      bash eval/heldout_v12_suite.sh $OUT/v17rc1_dev scrna

What to read in the runs besides ARI: how often the model calls `scrna_subtypes` and `scrna_celltypist`, whether a
`scrna.label_contradicts_markers` block leads to the suggested fix (forebrain-like swaps), the share of cells removed
in kidney-like data after `scrna.qc_removes_cluster`, and turns to finish.

## Reproduce

    # one replay with the tools of the checkout (prints ari, ari_recorded, ceiling, collapse, over_split)
    python eval/scrna_replay.py --run eval/results/2026-12-03-confirmatory-r2/ba/scrna/agent_r2_kidney_normal_r1 \
        --data DATA/task_scrna_r2_kidney_normal --labels DATA/labels/r2_kidney_normal_celltypes.csv --out /tmp/r
    # rc1 (2026-11-28) and v1.5 runs: add --no-auto-sample, as in SCRNA-DIAGNOSIS-2
    # scripted runs (round 2 now allowed); options --celltypist, --per-sample-qc
    python eval/scrna_scripted.py --out /tmp/s --sets c_colorectum_stromal,r2_kidney_normal --per-sample-qc
    # one change off (evaluation only): BA_SCRNA_ABLATE=no_refine|no_split|no_veto|split_all|no_tissue_qc

The tables were made by running the replay over all 87 runs (rc1 30, v1.5 development check 12, v1.6 development check
15, round 2 30) with main's tools ("before"; recorded = replay in every run made with v1.6-era tools) and with a frozen
copy of cdb205a9's tools ("after"), 3-4 runs at a time at the lowest priority on the laptop, and the scripted runs once
per set and option.

## Real-model development check (added 2026-12-04)

eval-v1.7-rc1 (28ae5dca) was run with the real model (Qwen3.6, cluster GPU, the round-2 suite, seeds and 45-minute limit)
on round 1's five hardest sets, 3 runs each (`eval/results/2026-12-04-v1.7-devcheck/`, `eval/chain_v17_devcheck.sh`).
All 15 runs finished (median 6.6 min, 19 turns).

| set | v1.7-rc1 | v1.6-rc1 | Claude Code |
|---|---|---|---|
| colon development | 0.404 | 0.294 | 0.233 |
| colorectum stromal | 0.769 | 0.545 | 0.588 |
| kidney fetal | 0.465 | 0.497 | 0.611 |
| meninges immune | 0.311 | 0.344 | 0.333 |
| SCLC immune | 0.528 | 0.510 | 0.532 |
| **mean** | **0.495** | **0.438** | **0.459** |

What the model met in these runs:
- `scrna.qc_removes_cluster` fired in 7 runs and was handled.
- The lineage veto appears in 7 trajectories, and `scrna.label_contradicts_markers` once.
- `scrna.filter_removed_most_cells` fired in all three meninges runs and in colon development: over-filtering remains,
  on a set where v1.7 trails Claude Code.

The real model gains more than the replays showed (+0.058 against v1.6 here; the replays of the same v1.6 runs gave
+0.056). That is five sets of development data, and the interval against Claude Code spans zero (+0.036 [-0.071,
+0.144]). The other 15 seen sets are being run for the round-3 version rule (`eval/CONFIRMATORY-3.md`).
