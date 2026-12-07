# scRNA annotation after confirmatory round 1: where eval-v1.4-rc1 loses ARI, what Claude Code did, why runs stopped, and the tool changes for eval-v1.6

Scope: the 10 round-1 confirmatory sets (`c_*`, `eval/CONFIRMATORY-RESULTS.md`), development data since the results
(2026-11-30), and the four sets of the v1.4/v1.5 development checks (dental pulp, hippocampus, endometrium immune, gut
epithelium). Runs: `eval/results/2026-11-28-confirmatory/{ba_rc1,cc,ba,ba_o}/scrna/` and
`eval/results/2026-11-30-v1.5-devcheck-qwen36/v15rc1/scrna/` (outside git). ARI is `eval/score_annotation.py`'s (cells the run
kept). No other data was opened. The scRNA code on main (`assays/scrna.py`, `scrna_reference.py`, `tools_scrna.py`)
is byte-identical to eval-v1.4-rc1's, so a replay on main is a replay of rc1.

## 1. Where rc1 loses ARI

For every rc1 run the stored tool calls were re-executed (section 5) and the run's own final clusters (at the moment
it wrote `cell_labels.csv`) were scored in three ways against the author labels: the clusters each named by their
majority author type (the **cluster ceiling**: the best any naming of those clusters reaches), the run's labels with
every label split by its clusters' majority author type (**collapse**: what is lost because one name covers clusters of
different author types), and the run's labels with labels of the same majority author type merged (**over-split**:
what is lost by splitting one author type over several labels). Means of 3 runs; Claude Code (cc) has no cluster
table, so only its label-level numbers are shown.

| set | author types | rc1 ARI | cc ARI | rc1 labels | cc labels | rc1 clusters | cluster ceiling | collapse | over-split | cc over-split | homogeneity / completeness rc1 | cc |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| brain_ms_oligo | 11 | 0.847 | 0.894 | 17.0 | 12.3 | 65.7 | 0.922 | 0.018 | 0.052 | 0.047 | 0.83 / 0.77 | 0.88 / 0.82 |
| colon_development | 10 | 0.301 | 0.233 | 6.3 | 8.7 | 18.7 | 0.597 | 0.147 | 0.076 | 0.258 | 0.37 / 0.46 | 0.42 / 0.40 |
| colorectum_stromal | 11 | 0.486 | 0.588 | 10.7 | 6.0 | 44.7 | 0.861 | 0.299 | 0.057 | 0.000 | 0.58 / 0.78 | 0.61 / 0.94 |
| kidney_fetal | 10 | 0.381 | 0.611 | 13.3 | 11.3 | 21.0 | 0.603 | 0.188 | 0.028 | 0.024 | 0.50 / 0.56 | 0.70 / 0.63 |
| liver_cd45neg | 8 | 0.874 | 0.972 | 6.7 | 6.7 | 21.7 | 0.968 | 0.090 | 0.001 | 0.000 | 0.78 / 0.88 | 0.90 / 0.92 |
| lung_alveolus | 9 | 0.909 | 0.550 | 16.0 | 20.7 | 57.7 | 0.973 | 0.007 | 0.018 | 0.412 | 0.92 / 0.84 | 0.94 / 0.65 |
| meninges_immune | 16 | 0.349 | 0.333 | 13.7 | 12.7 | 44.0 | 0.706 | 0.330 | 0.000 | 0.000 | 0.41 / 0.69 | 0.39 / 0.82 |
| sclc_immune | 14 | 0.536 | 0.532 | 14.3 | 15.7 | 58.0 | 0.624 | 0.051 | 0.028 | 0.066 | 0.63 / 0.67 | 0.66 / 0.65 |
| skin_aging | 10 | 0.865 | 0.937 | 14.7 | 13.3 | 42.3 | 0.955 | 0.030 | 0.055 | 0.016 | 0.88 / 0.81 | 0.92 / 0.89 |
| ureter_immune | 13 | 0.651 | 0.554 | 14.0 | 15.3 | 37.3 | 0.787 | 0.062 | 0.075 | 0.092 | 0.71 / 0.76 | 0.71 / 0.72 |
| **mean** | | **0.620** | **0.620** | 12.7 | 12.3 | 41.1 | **0.800** | **0.122** | **0.039** | 0.092 | | |

- **Clustering is not the main limit.** rc1's own clusters, well named, reach 0.80 on average (0.92-0.97 on five sets)
  against an ARI of 0.62. The ceiling is low only where the author distinguishes states that the expression clusters do
  not separate: SCLC (0.62; CD8 memory vs effector vs exhausted T cells, CD4 T vs double-negative thymocytes in ureter),
  fetal kidney and colon development (0.60; generic "kidney cell"/"kidney epithelial cell", small-intestine vs colon
  stem and transit-amplifying cells).
- **Names that collapse distinct types are the largest loss (0.12 of ARI on average)**, as in the first diagnosis
  (`eval/SCRNA-DIAGNOSIS.md`). Per set:
  - fetal kidney: the suggestion "fibroblast" covered 1,987-2,093 nephron-progenitor cells (author "mesonephric nephron
    tubule epithelial cell") whose reference score was 0.08-0.09, and the real stroma (score 0.72): accepting both merged
    two author types into one label of 4,422 cells (r1). The reference has no fetal kidney types; the best of its
    types was a poor fit, and being the best was enough to be merged.
  - liver (r2, r3): the hepatic stellate clusters (789 and 857 cells) were suggested "hepatocyte" (score 0.21, with
    "Schwann cell" 0.02 behind; hepatocyte RNA is ambient in liver) and merged with 10,000 hepatocytes (ARI 0.83 vs 0.96
    in r1, where their clusters were named fibroblast and smooth muscle cell).
  - colorectum stroma: one "endothelial cell" over the author's venule, capillary, artery, tip and colon endothelial
    cells (6,308 cells; Claude Code the same). Separately, parts of split fibroblast clusters were named plasma cell,
    innate lymphoid cell, intestinal crypt stem cell and goblet cell (fibroblasts 100% by the author). Cause: the
    canonical label check, which every suggestion must pass, scored the "OPC" marker set (PDGFRA, VCAN, CSPG4) highest in
    these PDGFRA+ fibroblasts, so "fibroblast" (reference score 0.32-0.50) counted as contradicted and the best
    non-contradicted type (0.06-0.30) was suggested instead.
  - meninges: 80% of cells under "macrophage" (author: mucosa-associated lymphoid tissue, meningeal, choroid plexus and
    perivascular macrophages, monocytes); Claude Code the same (0.333).
- **Over-splitting against the author's granularity costs 0.04**: skin (the author's one "macrophage", 2,224 cells,
  was named mature dendritic cell 51%, Langerhans cell 34%, conventional dendritic cell, macrophage; pericytes as smooth
  muscle cell and pericyte, as Claude Code), brain (the author's 156 "leukocytes" as T, CD4 T, CD8 T and plasma cells;
  microglia as microglia and macrophage), ureter.

## 2. What Claude Code did differently

Same mean ARI (0.620 vs 0.620), with large per-set differences: Claude Code is better on fetal kidney (+0.23), liver
(+0.10), colorectum (+0.10), skin (+0.07), brain (+0.05); rc1 on lung (+0.36), ureter (+0.10), colon (+0.07).

- **Method.** Plain scanpy scripts: scrublet (30/30 runs), 2,000-3,000 highly variable genes, 30-40 PCs, Leiden at
  resolution 0.5-1.5 (1.0 appears in 12 runs, 0.5 or 0.6 in 11), a table of mean expression of hand-picked canonical
  markers per cluster (29/30) next to the Wilcoxon markers (30/30), and names written per cluster. Harmony appears in
  every run (not installed in that environment), ComBat in 8, sub-clustering in 3. 9-24 tool calls (median 14),
  143-511 s, every run finished.
- **Where that won:** tissue- and stage-specific names the reference does not have (fetal kidney: nephron progenitor,
  stromal, renal vesicle, S-shaped body, ureteric bud cells; skin: basal vs suprabasal keratinocytes), so the
  nephron progenitors were never merged into fibroblasts; hepatic stellate cells were kept apart from hepatocytes; skin
  dendritic cells lumped into one "dendritic cell" (1,969 cells), close to the author's single macrophage group; fewer,
  coarser labels in colorectum (6).
- **Where it lost:** lung, where it split fibroblasts and endothelium into subtypes (19-22 labels; over-split loss 0.41
  against the author's 9 types); colon development, where its region-free names merged the same author groups as rc1.
- The two systems make the same granularity errors on immune sets (SCLC 0.536 vs 0.532, meninges 0.349 vs 0.333): the
  remaining loss there is author granularity that markers do not resolve.

## 3. Why rc1 runs did not complete

rc1 finished 23 of 30 scRNA runs; **all 7 others stopped at the 80-turn limit, none at the 45-minute limit** (longest run
2,237 s; median 783 s). Claude Code finished 30 of 30. Tools took 21% of rc1's wall time (6,717 of 32,376 s; scrublet,
`scrna_process` and `scrna_subcluster` the largest), the model 79%: the limit is turns, not compute. Every rc1 run had
written `cell_labels.csv` by turn 13; what followed decided completion.

- **Reload and re-cluster loop (5 of the 7):** the model loaded the CELLxGENE file without `sample_key` (one sample), wrote
  the outputs, saw that proportions per donor need donors, reloaded with `sample_key` (often first the wrong `donor`) and
  redid QC, clustering and annotation; with donors as samples `scrna_process` reported clusters dominated by one donor,
  and the model switched `batch_key` on and off and changed the resolution 10-35 times (kidney r2, liver r3, skin r3,
  ureter r2 and r3). 10 of 30 runs reloaded; 150 of the arm's 210 `scrna_process` calls were in those 10 runs, and 7 of
  them reached 76 turns or more.
- **Annotation loops (2 of the 7):** colorectum r3 called `scrna_annotate` 29 times, mostly with an unchanged mapping,
  against a blocking "label contradicts markers" finding (the OPC misfire above, on its fibroblast labels); lung r3
  switched one cluster between "monocyte" and "fibroblast" over 20 turns (21 annotate calls).
- Smaller costs: 11 `scrna_write_table` errors, all `format="wide"` with long-table columns (`cell_type`,
  `pct_of_cells`) or a `donor` column the table calls `sample`; 35 finish attempts refused by the citation checker
  (agent loop, not changed here).

## 4. Changes (tools only; no rule keyed to a data set or an author label)

1. **Unsupported suggestions are not merged into real types** (`scrna_reference.unsupported`,
   `ScrnaSession._suggestions`). A suggestion is unsupported when its score is below 0.2 (the reference's existing
   low-confidence score) or the best type of *another lineage group* is within 0.05 of it (a close call between two
   types of one group, CD4 vs CD8 T or conventional vs mature dendritic cell, is a subtype question and does not count).
   For such a cluster: (a) if it is a part of a split cluster (`scrna_subcluster` now records each split cluster's
   suggestion), it keeps the type of the nearest cluster it was split from whose suggestion was supported (a split
   needs markers to back it); (b) otherwise, if a supported cluster has the same suggested type, it is kept apart as
   `<type> (low confidence)`, and the suggestion text says why and asks for a name from its markers. A suggestion
   without a supported namesake is unchanged. This is the standard "unknown/low-confidence" practice of reference-based
   annotators (scType, SingleR pruning), applied only where accepting would merge cells into a type their markers do not
   support. `scrna_markers`, `scrna_annotate(accept_suggested=true)` and the stored reference table (new `note` column)
   use it; artifact IDs are unchanged.
2. **Central-nervous-system marker sets count only for brain or retina data** (or unknown tissue) in the canonical label
   check (`_canonical_scores`): outside the CNS their genes mark other cells (PDGFRA, VCAN: fibroblasts, monocytes).
   This removes the false contradictions behind the colorectum fibroblast names and the r3 block loop.
3. **A one-file dataset is split by its donor or sample column** when `scrna_load` gets no `sample_key` (`sample`,
   `sample_id`, `donor_id`, `donor`, `patient_id`, ... with at least 2 values and 10 cells per value on average). The
   result says which column; the recorded op names it (`sample_key`, `sample_key_from: auto`), so a replay does not
   depend on the detection, and the session API without the flag (older recipes) is unchanged.
4. **The dominated-by-sample finding says what earlier clusterings showed** (`process_history`): first time, try
   `batch_key` once; after batch correction, or when such clusters came out both with and without `batch_key`, it says
   another `scrna_process` will not remove them and to name them from their markers and acknowledge the finding.
5. **A repeated annotation says nothing changed**: the same labels on the same clustering as an earlier
   `scrna_annotate` call get a `repeat` note ("the outputs do not change; if the labels are final, write the tables and
   finish").
6. **`scrna_write_table` accepts the sheet's column names**: a `columns` mapping that names long-table columns switches
   a `format="wide"` proportions table to the long one, and `donor`, `donor_id`, `sample_id`, `patient`, ... are read
   from the table's `sample` column; the result notes both. All 11 round-1 errors are of these two kinds.

Tests: `tests/test_scrna_round1.py` (11 tests: unsupported rule, keep-apart and split-parent rules with controlled
suggestions, accept_suggested on real data, the split record surviving replay, donor column detection and replay,
dominated-finding advice, process history, repeat note, table names).

Considered and not done:

- *Coarsening minor lineages* (naming T, monocyte and dendritic subtypes at the lineage level when the lineage is under
  15-30% of cells): +0.004 to +0.006 mean ARI on the recorded rc1 labels (skin +0.03), costs on immune sets when the
  threshold is loose; not worth a rule about author style.
- *Relabeling unsupported clusters by their nearest supported neighbour in the kNN graph*: +0.06 on colorectum but
  -0.04 on meninges and no kidney gain (simulated on the runs' final clusters); the split-parent rule keeps the part of
  it that is defensible.
- *New reference types* (fetal kidney progenitors, hepatic stellate cell, basal/suprabasal keratinocyte): each would
  follow a round-1 author label directly; left out.
- *Default changes* (HVG, PCs, resolution): rc1 passed `n_hvg=2000` and `n_pcs=30` explicitly in all 210 `scrna_process`
  calls, the first diagnosis found resolution moves the ceiling by at most 0.07, and the runs were turn-limited, not
  time-limited.
- *Turn-budget handling, the citation checker and finish plumbing*: agent loop, outside this change.

Disclosure: while checking which label files exist, a directory listing of `benchanalyst-data/labels/` showed the
file names of the round-2 label files (`r2_*`); none was opened, and no change here (in particular no reference type)
was made for a tissue named there.

## 5. Measured without the model: replay of the stored runs

Every recorded `scrna_*` call (and `exclude_samples`, `record_conditions`, `write_values_csv`) of each run was re-executed in
order through the tool registry (`benchanalyst.tools.execute`) in a fresh workspace on the task's data, with igraph 1.0.0
(Leiden, as in the runs), and the last `cell_labels.csv` written was scored. **Before** = main (= rc1's scRNA code):
it reproduced the recorded ARI exactly in all 102 runs (rc1 30, v1.3.1 30, v1.3.1-Ornith 30, v1.5 dev check 12).
**After** = this change, with the automatic sample column (change 3) left out, because it renames the samples that the
model's later calls name (e.g. `scrna_qc_summary(samples=["c_kidney_fetal"])`) and so cannot be replayed faithfully;
**after + auto samples** includes it.

| set | rc1: recorded = replay before | rc1: after | change | rc1: after + auto samples | v1.3.1 + Qwen3.6: before -> after | v1.3.1 + Ornith: before -> after |
|---|---|---|---|---|---|---|
| brain_ms_oligo | 0.847 | 0.848 | +0.002 | 0.848 | 0.817 -> 0.817 | 0.858 -> 0.858 |
| colon_development | 0.301 | 0.301 | +0.000 | 0.313 | 0.359 -> 0.359 | 0.329 -> 0.329 |
| colorectum_stromal | 0.486 | 0.532 | +0.046 | 0.532 | 0.559 -> 0.559 | 0.495 -> 0.495 |
| kidney_fetal | 0.381 | 0.527 | +0.147 | 0.517 | 0.443 -> 0.443 | 0.393 -> 0.393 |
| liver_cd45neg | 0.874 | 0.963 | +0.089 | 0.963 | 0.802 -> 0.802 | 0.938 -> 0.938 |
| lung_alveolus | 0.909 | 0.908 | -0.000 | 0.886 | 0.632 -> 0.632 | 0.703 -> 0.703 |
| meninges_immune | 0.349 | 0.349 | -0.000 | 0.349 | 0.126 -> 0.126 | 0.176 -> 0.176 |
| sclc_immune | 0.536 | 0.536 | +0.000 | 0.536 | 0.394 -> 0.394 | 0.331 -> 0.331 |
| skin_aging | 0.865 | 0.863 | -0.002 | 0.863 | 0.736 -> 0.736 | 0.905 -> 0.905 |
| ureter_immune | 0.651 | 0.649 | -0.001 | 0.649 | 0.480 -> 0.480 | 0.406 -> 0.406 |
| **mean of 10** | **0.620** | **0.648** | **+0.028** | 0.646 | 0.535 -> 0.535 | 0.553 -> 0.553 |

| development-check set (v1.5 runs, rc1 scRNA tools) | recorded = replay before | after | change | after + auto samples |
|---|---|---|---|---|
| dental_pulp | 0.963 | 0.963 | +0.000 | 0.962 |
| hippocampus | 0.966 | 0.966 | +0.000 | 0.966 |
| endometrium_immune | 0.765 | 0.765 | +0.000 | 0.765 |
| gut_epithelium | 0.630 | 0.633 | +0.003 | 0.633 |
| **mean of 4** | **0.831** | **0.832** | **+0.001** | 0.831 |

The "after + auto samples" column is not a faithful replay: per-donor samples change scrublet's doublet calls and so the
cells and clusters, and 18 of 42 runs then had calls that failed only because the model named the old single sample or
clusters that no longer exist; ARI moved in 5 of them (lung r3 -0.068 after 22 failed calls, kidney r3 -0.032, colon r3
+0.037, dental pulp r1 -0.008 and r2 +0.003). It is shown for completeness, not as a result.

- The gain comes from accepted suggestions, so it appears only where the model accepted them: rc1 (accept_suggested in
  27 of 30 final annotations) +0.028 mean ARI; the v1.3.1 arms, whose model wrote its own mapping, are unchanged to the
  fourth decimal, as is every development-check set except gut epithelium (+0.003).
- Per set: fetal kidney +0.147 (collapse loss 0.188 -> 0.044), liver +0.089 (0.090 -> 0.001), colorectum +0.046
  (fibroblast parts back under fibroblast; over-split loss 0.057 -> 0.020; colorectum r3, the model's own mapping, is
  unchanged); skin -0.002 (in r2 a 54-cell macrophage part inherited its parent's "fibroblast", while a melanocyte part
  correctly left "keratinocyte"), ureter -0.001 and lung -0.000 (small "(low confidence)" groups); no set loses more
  than 0.002. The cluster ceiling is unchanged (0.800): no clustering change.
- What replay cannot measure: changes 3-6 act through the model's next choices (fewer reloads and re-clustering
  loops, fewer re-annotations, no table errors), and change 1 also changes what the model reads (it may rename a
  "(low confidence)" group from its markers, which is the intent). These need the development check.

A second model-free measure, the scripted run of `eval/scrna_scripted.py` (the calls a model makes that follows the
tools: load with `sample_key=donor_id`, QC with the suggested thresholds and doublet removal, default processing,
markers, `scrna_subcluster` on the clusters listed as mixed, `scrna_annotate(accept_suggested=true)`; one deterministic run
per set, Leiden), which also captures changes to what the tools list and suggest:

| set | scripted, tools before | scripted, tools after | change |
|---|---|---|---|
| brain_ms_oligo | 0.850 | 0.850 | +0.000 |
| colon_development | 0.332 | 0.332 | +0.000 |
| colorectum_stromal | 0.479 | 0.548 | +0.068 |
| kidney_fetal | 0.442 | 0.468 | +0.026 |
| liver_cd45neg | 0.974 | 0.974 | +0.000 |
| lung_alveolus | 0.898 | 0.896 | -0.001 |
| meninges_immune | 0.344 | 0.344 | +0.000 |
| sclc_immune | 0.492 | 0.493 | +0.001 |
| skin_aging | 0.858 | 0.859 | +0.001 |
| ureter_immune | 0.545 | 0.540 | -0.004 |
| **round 1, mean of 10** | **0.621** | **0.630** | **+0.009** |
| dental_pulp | 0.964 | 0.964 | +0.000 |
| hippocampus | 0.977 | 0.977 | +0.000 |
| endometrium_immune | 0.767 | 0.767 | +0.000 |
| gut_epithelium | 0.504 | 0.511 | +0.007 |
| **development check, mean of 4** | **0.803** | **0.805** | **+0.002** |

The scripted gain is smaller than the replay's on fetal kidney because its clustering put only 15% of the nephron
progenitors under a fibroblast suggestion (406 cells, now kept apart; the rest went to "mature dendritic cell" and
"erythrocyte" suggestions, wrong names but separate groups), and absent on liver because its clusters already kept the
stellate cells apart from the hepatocytes (named smooth muscle cell). The whole scripted path takes 41-127 s of tool
time per set on the laptop: compute is not what limits the agent's runs.

## 6. Limits

- In-sample: every change was found on these round-1 runs with their labels in view. The gains above are optimistic
  until round 2.
- "(low confidence)" names are not Cell Ontology terms: named accuracy drops for those cells (in the kidney and liver
  cases the reference's name was wrong anyway); ARI is the endpoint.
- The largest remaining losses are author subtypes the reference does not separate (endothelial subtypes in colorectum,
  macrophage subtypes in meninges, region-specific intestinal types) and author states the clusters do not separate
  (SCLC, fetal kidney); nothing here addresses them.
- The canonical check without CNS sets cannot question a CNS label outside the CNS (a fibroblast cluster called "OPC" in
  colon now passes unchecked, as any label without a canonical class does).
- Replays repeat the model's recorded calls; a model reading different results may call differently. The completion
  effect of changes 3-6 is a hypothesis from the 7 stopped runs, to be checked in the development check.
- Test environment: the laptop's `.venv` has no igraph (Louvain); replays and scripted runs used igraph from a copy of an
  existing environment's package on `sys.path` (Leiden, as in the evaluation runs).

## Reproduce

    # one run, with the tools of the checkout (igraph must be importable for Leiden)
    python eval/scrna_replay.py --run eval/results/2026-11-28-confirmatory/ba_rc1/scrna/agent_c_liver_cd45neg_r2 \
        --data DATA/task_scrna_c_liver_cd45neg --labels DATA/labels/c_liver_cd45neg_celltypes.csv --out /tmp/r --no-auto-sample
    # -> ari 0.9617 (recorded 0.8285); with the parent commit's tools the same replay gives 0.8285
    python eval/scrna_scripted.py --out /tmp/s --sets c_kidney_fetal,c_colorectum_stromal    # round-1 sets now allowed

The per-set tables were made with the same replay run over all 102 runs (and the parent commit for "before"); the
cluster-level decomposition of section 1 scored each run's clusters at its last `cell_labels.csv` write.
