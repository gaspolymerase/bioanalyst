# scRNA cell-type annotation: why BenchAnalyst's ARI trails Claude Code's, and what changed

Scope: the seen scRNA sets only (development `dental_pulp`; eval-v1.1 `ts_skin`, `ts_pancreas`, `kidney_immune`,
`endometrium_immune`, `hippocampus`; v1.2 `bal_lung`, `retina_fovea`, `liver`, `gut_epithelium`). ARI is
`eval/score_annotation.py`'s: agreement of the run's `cell_labels.csv` with the author `cell_type` on the cells the
run kept. The v1.2 sets were used only for the diagnosis of past runs below and for one final check; no tool
change was tuned on them.

## 1. Where the ARI is lost: naming, not clustering or QC

For every past BenchAnalyst run (Qwen3.6 and Ornith, eval-v1.1 / v1.2 code) we scored the labels, and also the
run's *own* clustering with each cluster given its majority author type (the best any naming of those clusters
could do):

| set | author types | Claude Code ARI | BA ARI (mean of runs) | BA's own clusters, best naming | BA labels per run |
|---|---|---|---|---|---|
| hippocampus | 10 | 0.99 | 0.19 (0.08-0.34) | 0.97 | 4-6 |
| endometrium_immune | 26 | 0.76 | 0.38 (0.23-0.50) | 0.81 | 10-22 |
| kidney_immune | 12 | 0.73 | 0.59 (0.42-0.67) | 0.72 | 8-17 |
| ts_pancreas | 23 | 0.88 | 0.73 (0.66-0.88) | 0.91 | 11-14 |
| ts_skin | 25 | 0.75 | 0.72 (0.71-0.74) | 0.84 | 12-16 |
| bal_lung (v1.2) | 10 | - | 0.52 | 0.76 | 14-17 |
| gut_epithelium (v1.2) | 17 | - | 0.45 | 0.76 | 6-8 |

The clusterings were good enough (ceilings 0.72-0.97, at or above Claude Code's ARI); the labels put on them were
not. Clustering resolution is not the limit either: re-clustering our development data at Leiden resolution
0.5, 1, 2, 3 and 5 moves the best-naming ceiling by at most 0.07 (kidney 0.73-0.75, endometrium 0.80-0.87,
pancreas 0.89-0.93, skin 0.83-0.84, hippocampus 0.98, dental pulp 0.96-0.98). QC is not it: removed cells are
not scored, and runs removing 3% and 31% of cells reach similar ARI.

## 2. What went wrong in the names (confusion with the author labels)

- **Wrong lineage for whole clusters** (the costliest error). hippocampus: the model labeled the oligodendrocyte,
  microglia and OPC clusters "Excitatory neuron" (5,508 cells; 4,561 in the Ornith run), merging four author types
  into one label (ARI 0.08-0.34). endometrium: "B cells" and "Dendritic cells" on macrophage clusters, "Epithelial
  cells" on innate lymphoid cells (81%), "Stromal cells" on CD4/CD8 T cells. ts_skin: "Keratinocyte" on neutrophils
  and macrophages. bal_lung: "NK cells" on plasmacytoid DCs (96%), "Monocytes"/"Macrophages" on conventional DCs.
  gut: "Mast cell" on tuft cells, "Macrophage" on small-intestine epithelial cells, "Paneth cell" on crypt stem
  cells. ts_pancreas: an acinar cluster labeled "ductal" (41% of acinar cells).
- **Why**: the model named clusters from `scrna_markers`, the top Wilcoxon genes. On nuclei and tissue data those
  rarely name the type: hippocampus oligodendrocytes came out as ANK3, CADM2, LAMA2, SIK3; microglia as APBB1IP,
  DOCK8, SRGAP2; OPCs as LHFPL3, TNR, PCDH15. Claude Code instead tabulated canonical markers per cluster (MBP,
  PLP1, P2RY12, PDGFRA, ...) and named from that. The tools had no marker reference the model could use; the v1.2
  check knew 16 broad types only, and blocked contradictions but proposed nothing.
- **Granularity**: author granularity varies by set (CD4/CD8/Treg in kidney and endometrium, one "T cell" in most
  of skin; classical vs non-classical monocytes in kidney; region-specific enterocytes in gut). The model lumped
  where authors split (kidney: one "T cells" label for 81% CD4 + 14% CD8; monocytes merged; NK and NKT merged; gut:
  one "Enterocyte" over small-intestine and colon enterocytes, 7 labels for 17 author types) and split where
  authors lumped (endometrium NK cells under three labels, macrophages under five; skin macrophages as "Dendritic
  cell" and "Macrophage"). Claude Code ran Leiden at resolution 1.0 (20-30 clusters), named each cluster at the
  major-type level (CD4 and CD8 T cells, NK, classical and non-classical monocytes, macrophage, cDC, pDC, mast,
  ...), merged clusters of the same type, and sub-clustered the mixed ones (hippocampus: the immune cluster into T
  cells and perivascular macrophages, the vascular one) - 10-20 labels per set.
- **The model ignored or never got tool guidance**: no tool output suggested names, so there was nothing to
  ignore; in v1.2 the canonical check fired as designed, but a word-matching bug read "Mast cells" as a "t cell"
  label and raised a false block (bal_lung r1, acknowledged by the model as a false positive), and
  "Intraepithelial lymphocytes" matched "epithelial".
- **Smaller tool problems found on the way**: scrublet failed on kidney_immune for every donor because one of 13
  donors had fewer cells than scrublet's 30 principal components (no doublet calls at all); `scrna_annotate`
  results for 30+ clusters were cut at the 12,000-character tool-result limit (endometrium, pancreas), so the model
  saw half the clusters; a refused `scrna_annotate` call was still written to the recipe (replay then fails).

What remains is author granularity that markers cannot recover: endometrium "macrophage" includes FCN1+ VCAN+
S100A8+ C1Q- classical monocytes (Claude Code also splits them); skin "macrophage" includes LAMP3+ CCR7+ mature
DCs; kidney "mature NK T cell" looks like CD8 T cells (Claude Code: 93% to CD8); gut splits enterocytes, stem and
transit-amplifying cells by intestinal region.

## 3. Changes (tools only; no rule keyed to a data set, no author labels used)

1. **Built-in marker reference** (`benchanalyst/assays/scrna_reference.py`): 77 major cell types across tissues,
   Cell Ontology names, 4-10 canonical positive markers each and negative markers where a close type shares them,
   curated from PanglaoDB, CellMarker 2.0, the HPA single-cell type atlas, Tabula Sapiens, Azimuth and tissue atlases
   (sources in the module docstring). Cross-tissue types (immune, vascular, stromal, generic epithelial) always;
   tissue epithelia and neural types only when the obs `tissue` column (or a `tissue` argument) names that tissue.
   Score per cluster and type = mean over the type's markers of (half the excess detection over the other cells,
   half the mean expression relative to the gene's best cluster), minus half the negative markers'. A subtype (CD4
   T under T cell, acinar under epithelial cell, ...) replaces its parent when its own markers are up; a cluster where
   most cells carry PTPRC gets an immune type unless a non-immune type is clearly better; a suggestion is never one
   the v1.2 canonical check would block.
2. **`scrna_markers` suggests a cell type per cluster** with the % of cells expressing its top markers, flags low
   confidence and cycling, says how many cell types the clusters make, and lists **mixed clusters** (re-clustered
   within themselves, their parts score for different types); stored as `scrna/reference/leiden/<c>/label|score`.
3. **`scrna_annotate(accept_suggested=true)`** applies the suggestions (a `mapping` overrides some clusters); the
   recorded op holds the full mapping, so replay does not depend on the reference. Labels the reference disagrees
   with raise `scrna.label_differs_from_reference` (warn, naming the suggestion); the v1.2 checks stay (mapping
   must match the current clustering and its markers; canonical contradictions block). The result says how many
   clusters were merged into each type.
4. **`scrna_subcluster(clusters=[...])`** splits mixed clusters (Leiden on the cluster's own kNN graph; c -> c.0,
   c.1, ...), recomputes markers and suggestions; recorded and replayed.
5. Fixes: canonical label words match at word starts ("mast cells" is not a T cell), pDC is its own broad type in
   the canonical check (its JCHAIN/MZB1 no longer read as plasma cell); scrublet falls back to scoring each sample
   with >= 100 cells; QC, process, markers and annotate results shrink to stay under the tool-result limit (with
   36 donors, bal_lung's QC and process results reached it once the new notes were added); refused annotate
   calls are not recorded; the system prompt's scRNA line points to the suggestions.

## 4. Measured without the model (`eval/scrna_scripted.py`)

The script makes the calls a sensible model makes and takes the tools' own suggestions: `scrna_load`
(sample_key=donor_id), `scrna_qc_summary`, `scrna_filter` with the suggested thresholds (and remove_doublets when
doublets were scored), `scrna_process` (defaults: 2,000 HVGs, 30 PCs, Leiden resolution 1.0), `scrna_markers`,
then `scrna_subcluster` on the clusters listed as mixed (once) and `scrna_annotate(accept_suggested=true)`. For
the tools before this change (main at 9cd2f3df) the closest equivalent is `scrna_annotate(marker_sets=...)` with
the tools' own canonical marker sets (the only marker knowledge they had; the model never used it). Same data,
QC and clustering code path; Leiden from igraph as on ca5090. Results: `eval/results/2026-11-27-scrna-scripted/`
(`before_*` from 9cd2f3df, `after_*` from 725e94d6; one run per set, the pipeline is deterministic).

Development sets (eval-v1.1 five + dental pulp), where the changes were developed:

| set | author types | model, past runs (mean, range) | scripted, tools before | scripted, tools after | Claude Code |
|---|---|---|---|---|---|
| hippocampus | 10 | 0.19 (0.08-0.34) | 0.971 | **0.977** | 0.99 |
| endometrium_immune | 26 | 0.38 (0.23-0.50) | 0.704 | **0.767** | 0.76 |
| kidney_immune | 12 | 0.59 (0.42-0.67) | 0.602 | **0.690** | 0.73 |
| ts_pancreas | 23 | 0.73 (0.66-0.88) | 0.789 | **0.802** | 0.88 |
| ts_skin | 25 | 0.72 (0.71-0.74) | 0.710 | **0.762** | 0.75 |
| dental_pulp | 13 | 0.87 (0.80-0.90)* | 0.661 | **0.964** | - |
| mean of the five eval-v1.1 sets | | 0.52 | 0.755 | **0.800** | 0.82 |

\* v1.2 development check (Qwen3.6 and Ornith, 3 runs each); the other model rows are the eval-v1.1 runs
(Qwen3.6 and Ornith, 3 runs each).

v1.2 sets, checked once with the final code (no change was tuned on them):

| set | author types | model, past runs (mean, range) | scripted, tools before | scripted, tools after |
|---|---|---|---|---|
| bal_lung | 10 | 0.52 (0.41-0.57) | 0.559 | **0.572** |
| retina_fovea | 18 | 0.74 (0.57-0.91) | 0.788 | **0.941** |
| liver | 13 | 0.87 (0.86-0.90) | 0.585 | 0.859 |
| gut_epithelium | 17 | 0.45 (0.36-0.58) | 0.148 | **0.504** |

All ten sets improved over the scripted run with the old tools. Against the model's past runs the scripted run
with the new tools is higher on nine sets and not on liver (0.859 against a past mean of 0.871, inside the
model's range). Remaining losses on the v1.2 sets: bal_lung's author "conventional dendritic cell" and "monocyte"
groups are split over cDC, macrophage and both monocyte types; in gut the crypt-stem-cell type took a large mixed
group (colon enterocytes, transit-amplifying and stem cells of both regions, 4,449 cells), and region (small
intestine vs colon) is resolved only for enterocytes; in liver gamma-delta T cells fall under NK and plasma-cell
labels and the two sinusoid endothelial types are not split.

### How far the scripted run is from the model

Scripted (tools after) minus the model's past mean: hippocampus +0.78, endometrium +0.39, kidney +0.10, pancreas
+0.07, skin +0.04, dental pulp +0.09; bal_lung +0.05, retina +0.21, liver -0.01, gut +0.06. With the old tools the
scripted run was already above the model on most sets (hippocampus +0.78, endometrium +0.33) - the model's own
names were the loss - but below it on dental pulp (-0.21), liver (-0.29) and gut (-0.30), where the old canonical
sets lacked the tissue's types. The model will not reach the scripted numbers if it rewrites the suggestions; the
tool results now tell it to accept them and say which ones the markers support, and a label that contradicts the
reference raises a warning naming the suggestion.

## 5. Risks

- The reference is a fixed list. A tissue whose main types are missing (muscle, heart, testis, breast and prostate
  epithelia ...) gets cross-tissue types only: its epithelium becomes "epithelial cell" or "basal cell", and
  distinct epithelial clusters with the same broad label are merged. The suggestion then says "broad type: name
  the specific type if the markers show one", and the model can still map those clusters itself.
- Tissue words decide which tissue types are offered (obs `tissue`, or `tissue=` from the model). A wrong or
  missing tissue text removes or adds whole groups of types.
- Author granularity differs between data sets (monocytes vs macrophages, T-cell subsets, region-specific
  epithelium). The reference sits at one granularity, so some sets lose on splits and others on merges.
- Leiden vs Louvain: the laptop and the test environment have no igraph and cluster with Louvain; the numbers above
  use Leiden (igraph), as the evaluation machine does. With Louvain the scripted run (tools after) gives
  hippocampus 0.977, dental pulp 0.967, kidney 0.708, endometrium 0.752, pancreas 0.858, skin 0.761 (eval-v1.1
  mean 0.811 vs 0.800): the clustering alone moves a set by up to 0.06, so differences of that size between
  arms are within noise (`after_dev_louvain.jsonl`).
- The scripted numbers are what the tools give a model that follows them; the model's ARI depends on whether it
  does. It has not been measured with the model here (no GPU run was part of this change).

## Reproduce

    .venv/bin/python eval/scrna_scripted.py --out /tmp/scripted --sets dental_pulp,ts_skin,ts_pancreas,kidney_immune,endometrium_immune,hippocampus
    # the old tools: run the same script against a checkout of 9cd2f3df

`eval/scrna_scripted.py` refuses any set outside the ten listed above and never lists the data folder.
