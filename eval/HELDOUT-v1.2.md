# Held-out data for v1.2 (prepared 2026-11-23)

The scRNA and SEA-AD held-out sets of 2026-11-04 have been seen (runs on eval-v1 and eval-v1.1, and the failure
reading that led to v1.2 in `eval/PLAN-2026-11-21.md`). A v1.2 score on them is not a held-out result. These new sets
are data that no system, and no developer, has looked at: they were chosen from metadata only (index entries, donor
IDs, file listings), built with the unmodified eval-v1.1 builders, and checked for completeness only. Nobody has looked
at their expression, cell-type proportions, images or HALO values, and no model or BenchAnalyst analysis has run on them.

Data live outside the repository (`~/Code/cs2680-scratch/benchanalyst-data`, `D` below). Provenance, hashes and checks:
`eval/env/data-sources-scrna.md` (section "v1.2 held-out sets") and `eval/env/data-sources-nonscrna.md` (section
"3b"), copies of `D/SOURCES.md` and `D/SOURCES-nonscrna.md`.

## Rule of use

- These sets measure **v1.2 and later versions only**, each version **once** per model (3 BenchAnalyst runs and 3
  plain-sandbox runs per task, seeds 1001-1003, as for every other suite). They are not used to develop, tune or
  debug anything. A run that fails for an infrastructure reason is re-run and logged (PROTOCOL.md run rules); nothing
  is re-run to get a better number.
- Any fix made after seeing these results needs a new tagged version, and its score on these sets is no longer
  held-out; both are reported. Reading the run outputs to explain failures is allowed only after the version's
  measurement is complete.
- v1.2 numbers are reported next to v1.1's on the 2026-11-04 sets, never pooled with them and never in their place.
- eval-v1.1 is not run on these sets under this rule. If a same-data v1.1 reference is wanted, that is a protocol
  decision to record as an amendment before any run on them.

## scRNA: 4 CELLxGENE datasets

Rule, applied to the CELLxGENE curation index (https://api.cellxgene.cziscience.com/curation/v1/datasets, 2,299
datasets, queried 2026-11-23): Homo sapiens only; every assay 10x 3'; 5,000-20,000 cells (the builder does no
subsampling, so this is the dataset's own count, as for the 2026-11-04 sets); at least 3 donors; 8-30 author cell
types; not in a collection used before (Tabula Sapiens, the kidney, uterus, reward-circuitry brain and dental pulp
collections). 34 datasets pass. Target tissues were lung (immune), retina, blood/PBMC and gut epithelium; within each,
the passing dataset with the most author cell types (ties: more donors).

| Name | Dataset (version) | Collection | Cells / types / donors | Assay | Why |
| --- | --- | --- | --- | --- | --- |
| bal_lung | 2dc198e1-e0a6-4e88-b7a3-4b66be7e4a4a (19d50d93-ffdd-4122-bfbd-25e0c6dd6531) | Pediatric bronchoalveolar lavage (CF and non-CF) | 13,687 / 10 / 36 | 10x 3' v3 | lung: most types among lung sets (vs T/NK-only BAL 9, airway 8, alveolus non-immune 9); immune + epithelial airway cells, many donors, includes a disease (cystic fibrosis) |
| retina_fovea | babbf9f3-f482-45a5-ba76-c41f4c2f503e (6fb40509-2cc3-420a-af01-7b744dd98a67) | Cell Types of the Human Retina and Its Organoids | 19,768 / 18 / 3 | 10x 3' v2 | retina: 18 types (vs 9 for the two other retina sets); neural tissue unlike any test set except hippocampus |
| gut_epithelium | 019c7af2-c827-4454-9970-44d5e39ce068 (06a6bde8-f541-4c04-9302-fd26fb995675) | Proximal-to-distal survey of adult small intestine and colon epithelium | 12,590 / 17 / 3 | 10x 3' v3 | gut epithelium: 17 types, healthy adults, six intestinal regions |
| liver | a43aa46b-bd16-47fe-bc3e-19a052624e79 (9681a962-f2d0-4d53-8127-7ac87f2bd799) | Human liver, intrahepatic macrophage populations | 8,444 / 13 / 5 | 10x 3' v2 | replaces blood (below): adult, healthy, whole-tissue set of a tissue not yet used, with standard cell types |

Blood/PBMC: no dataset passes. The human blood sets in the index that are 10x 3' are either outside 5,000-20,000
cells, single-donor, or have 4-5 cell types (Human Immune Health Atlas subsets); the multi-type blood sets in range
are 10x 5' (an HIV/leishmaniasis study). The fourth set was therefore chosen by judgment from the passing list, on
metadata only: liver, as an adult, normal, whole-tissue set of an unused tissue. The other candidates were skipped for
these reasons: palate and salivary gland (18 and 16 types) come from one oral atlas with specialised labels; the
meninges sets are embryonic; ureter immune, and kidney and skin from new collections, repeat tissues or compartments
already in the test.

Notes: bal_lung and liver are partly or wholly `is_primary_data = False` in CELLxGENE (their cells also appear in
another dataset); within each file every cell appears once. bal_lung's `disease` column (kept, as for every set)
names cystic fibrosis and normal.

## SEA-AD NeuN IHC: 6 donors

Rule (script `eval/draw_seaad_v12_donors.py`, which reads only donor IDs and which layer rows exist): the pool is the
84 donors of the quantification workbook's MTG sheet with a NeuN density. Removing H20.33.001 (development) and the
12 held-out donors of 2026-11-04 (the script reproduces that draw, `default_rng(0).choice(pool, 12)`) leaves 71. These
are ordered with `numpy.random.default_rng(1).permutation`; the set is the first 6 in that order that have all five
layer rows and whose NeuN slide (`.svs` and `.annotations`) is on the public bucket. The first 6 qualified:

| Donor | Slide | .svs bytes | Tiles L1/L2/L3/L4/L5-6 |
| --- | --- | --- | --- |
| H20.33.031 | H20.33.031-A06-NEUN | 760,244,735 | 4/4/4/4/4 (20) |
| H21.33.022 | H21.33.022-A06-NEUN | 758,635,341 | 4/4/4/4/4 (20) |
| H21.33.009 | H21.33.009-A6-NEUN | 589,860,419 | 4/1/4/4/4 (17) |
| H20.33.028 | H20.33.028-A07-NEUN | 807,971,833 | 4/4/4/4/4 (20) |
| H21.33.041 | H21.33.041-A6-NEUN | 1,305,928,911 | 4/4/4/4/4 (20) |
| H20.33.015 | H20.33.015-A6-NEUN | 847,971,243 | 1/4/4/2/4 (15) |

Fewer than 4 tiles means the builder's 5,000 tries per tile size found fewer fully-inside positions in a thin
layer (as for H20.33.011 and H21.33.001 in 2026-11-04's set, 1 tile in layer 4). Every truth file has all five layers.

Same stain (NeuN), same truth (the June 2026 workbook `raw_seaad/quant.xlsx`, sheet MTG, unchanged sha256), same
download route (the public S3 bucket, which still works) and the same builder defaults (4 tiles per layer, 1024 px
with fallback to 512/256 for thin layers, seed 0) as the 2026-11-04 donors. None of these donors is in the knowledge-
base stand-in lab (`eval/kb/`), which uses only the 13 earlier donors.

## Exact commands

Run on the laptop, 2026-11-23. `D=~/Code/cs2680-scratch/benchanalyst-data`; the builders run from the frozen
checkout `~/Code/cs2680-eval/project` (tag eval-v1.1; `make_cellxgene_task.py` and `make_seaad_task.py` are
byte-identical to this repository's) with its own `.venv`, as the 2026-11-04 sets were rebuilt on 2026-11-19.

```
# scRNA: download (Discover, by dataset version id) and build
mkdir -p $D/cellxgene_v12
for p in bal_lung:19d50d93-ffdd-4122-bfbd-25e0c6dd6531 retina_fovea:6fb40509-2cc3-420a-af01-7b744dd98a67 \
         liver:9681a962-f2d0-4d53-8127-7ac87f2bd799 gut_epithelium:06a6bde8-f541-4c04-9302-fd26fb995675; do
  curl -sS --fail -o $D/cellxgene_v12/${p%%:*}.h5ad https://datasets.cellxgene.cziscience.com/${p#*:}.h5ad
done
cd ~/Code/cs2680-eval/project
.venv/bin/python eval/make_cellxgene_task.py --src $D/cellxgene_v12 --out $D

# SEA-AD: donor draw (from this repository), download, build
PYTHONPATH=~/Code/cs2680-scratch/pyextra .venv/bin/python <repo>/project/eval/draw_seaad_v12_donors.py $D/raw_seaad/quant.xlsx
B=https://sea-ad-quantitative-neuropathology.s3.us-west-2.amazonaws.com/middle-temporal-gyrus
for s in H20.33.031-A06-NEUN H21.33.022-A06-NEUN H21.33.009-A6-NEUN H20.33.028-A07-NEUN H21.33.041-A6-NEUN H20.33.015-A6-NEUN; do
  mkdir -p $D/raw_seaad/heldout_v12/$s
  for ext in annotations svs; do curl -sS --fail -C - -o $D/raw_seaad/heldout_v12/$s/$s.$ext $B/${s%%-*}/$s/$s.$ext; done
done
export PYTHONPATH=~/Code/cs2680-scratch/pyextra
for s in $D/raw_seaad/heldout_v12/*-NEUN; do
  .venv/bin/python eval/make_seaad_task.py --slide $s --quant $D/raw_seaad/quant.xlsx --out $D | sed 's/ \[.*//'
done
```

(The builder's last printed field is the truth per layer; it was cut off so that no HALO value was seen.)

## Running the measurement (run 2026-11-25; results below)

`eval/heldout_v12_suite.sh` runs BenchAnalyst x3 and the plain sandbox x3 on every new task from the checkout given
as `BENCH_ROOT` (tag eval-v1.2 or later, with its own `.venv`), with the sampling settings and seeds of
`scrna_suite.sh`/`seaad_suite.sh`, and scores with this checkout's `eval/score_annotation.py` (no `--cl`, as
`scrna_suite.sh`) and `eval/score_seaad.py` (pooled per system and repeat), both unchanged since eval-v1.1. It records
the checkout's commit and the model name, skips runs already done (for infrastructure re-runs), and writes
`OUT/scrna/results.jsonl` and `OUT/seaad/results_<system>_r<rep>.jsonl`.

```
git worktree add ~/Code/cs2680-eval-v1.2 eval-v1.2          # once the tag exists; then build its .venv
source deploy/ca5090_env.sh                                  # model endpoint (tunnel up)
BENCH_ROOT=~/Code/cs2680-eval-v1.2/project nohup caffeinate -ims \
  bash eval/heldout_v12_suite.sh eval/results/2026-11-2x-<model>-v1.2-heldout >> <same OUT>/suite.log 2>&1 &
```

Cost: 24 scRNA runs and 36 SEA-AD runs per model.

## Results (2026-11-25)

Served on the course cluster (one RTX PRO 4500, Qwen3.6-35B-A3B NVFP4, stock vLLM 0.31.0; `PROTOCOL.md` amendments
of 2026-11-25). v1.2 = tag eval-v1.2; v1.1 reference = the frozen eval-v1.1 checkout on the same data and server. The
plain sandbox runs once (same model and code under both tags). Folders: `eval/results/2026-11-25-heldout-v1.2/`,
`eval/results/2026-11-25-heldout-v1.1ref/`.

### scRNA (4 sets x 3 runs, ARI against the author labels)

| system | scored | mean ARI | per set (bal_lung, retina_fovea, liver, gut_epithelium; 3 runs each) |
|---|---|---|---|
| BenchAnalyst v1.2 | 12 of 12 | **0.638** | 0.55 0.55 0.41 / 0.68 0.71 0.83 / 0.86 0.86 0.87 / 0.44 0.47 0.44 |
| BenchAnalyst v1.1 (reference) | 12 of 12 | 0.607 | 0.56 0.55 0.44 / 0.59 0.74 0.65 / 0.85 0.88 0.88 / 0.47 0.36 0.32 |
| plain sandbox | 10 of 12 | 0.662 over scored runs, **0.552** counting the 2 unscored as 0 | - 0.64 0.62 / 0.85 0.66 0.56 / 0.76 0.88 0.84 / 0.38 0.42 - |

v1.2 is above v1.1 by 0.03 on the same data, a much smaller step than the development check (0.72 to 0.89-0.90).
Against the sandbox, v1.2 is level on the runs both finished and ahead once the sandbox's unfinished runs count.

### SEA-AD NeuN (6 donors x 3 runs, NeuN+ cells/mm^2 per layer against HALO)

**Scorer fault found in these results.** `eval/score_seaad.py` (frozen) scores the first `summary.csv` column whose
name contains `per_mm2` or `density`. The sheet asks for `layer,neun_pos_per_mm2`. BenchAnalyst writes the
wider `ihc_summarize` table, in which `nuclei_density_per_mm2` (all hematoxylin nuclei) comes before
`neun_pos_density_per_mm2`. So every BenchAnalyst SEA-AD run, in every results folder since the model choice, was
scored on total nuclei density. The sandbox and Claude Code runs wrote one density column and are unaffected.
`eval/score_seaad_neun.py` changes only the column choice (the sheet's name, else a NeuN density column, else the
frozen rule). `seaad_column_audit.jsonl` rescores every SEA-AD folder both ways. The frozen numbers are the
registered ones and are kept (`results_<system>_r<rep>.jsonl`); the corrected ones are in
`results_neun_<system>_r<rep>.jsonl` (`PROTOCOL.md`, amendment of 2026-11-25, after the runs).

| system | donors with the table (r1/r2/r3) | frozen scorer: r / median rel. error | **NeuN column: r / median rel. error** |
|---|---|---|---|
| BenchAnalyst v1.2 | 6 / 4 / 4 | 0.04, 0.02, -0.11 / 8.1x, 7.6x, 3.1x | **0.18, 0.73, 0.56 / 0.77, 0.51, 0.49** |
| BenchAnalyst v1.1 (reference) | 3 / 1 / 3 | -0.64, -0.68, -0.42 / 23x, 10x, 6.1x | -0.48, 0.84 (1 donor), -0.12 / 14x, 1.7x, 1.9x |
| plain sandbox | 6 / 5 / 5 | -0.58, -0.61, -0.28 / 0.58, 1.06, 0.93 | same (one column) |

- Donor H20.33.028's HALO truth is near zero (2-18 NeuN+/mm^2 in every layer, against 130-580 for the others).
  Every system reports hundreds to thousands there, so it dominates the pooled r and the relative error of
  whichever reps include it (the v1.2 agent's r1, all sandbox reps).
- v1.1's overcount is real: thousands per mm^2 even in the NeuN column, the 'od' segmentation fault that v1.2 fixed.
- v1.2 writes the table more often than v1.1 (14 against 7 of 18 donor runs). The sandbox wrote it in 16 of 18.
- With the NeuN column, v1.2 is closer to HALO than the sandbox in every rep (median 0.49-0.77 against 0.58-1.06)
  and correlates positively where the sandbox correlates negatively.

### Extra model arm: Qwen3.8-27B NVFP4-QAD (2026-11-25/26)

BenchAnalyst v1.2 only, same sets, seeds, sampling and suite, on the same cluster GPU (vLLM 0.31.0,
`deploy/cluster/flags-qwen3.8.txt`, 131,072 tokens; `PROTOCOL.md`, amendments of 2026-11-25). Folder:
`eval/results/2026-11-25-heldout-v1.2-qwen38qad/`. The dense 27B decodes about 32 tokens/s for one request (MTP on),
so most runs hit the agent's 45-minute wall-clock limit, which the frozen agent applies to every model.

| | scRNA: finished / mean ARI (12 runs) | SEA-AD: finished / donor tables scored (18 runs) | SEA-AD NeuN column: median rel. error of scored donors |
|---|---|---|---|
| Qwen3.6-35B-A3B (main arm) | 12 / 0.638 | 15 / 14 | 0.49-0.77 pooled per rep |
| Qwen3.8-27B QAD | **1** / 0.634 | **1** / 4 | 0.40, 0.77, 0.30 (and 10.8 on H20.33.028, the near-zero truth) |

- scRNA: the labels Qwen3.8 had written when the time ran out score the same ARI as Qwen3.6's finished runs (0.634
  against 0.638); per set 0.59 0.58 0.63 / 0.56 0.67 0.82 / 0.86 0.86 0.89 / 0.51 0.21 0.44.
- SEA-AD: 15 of 18 runs stopped at the time limit; 16 left a `summary.csv` but only 4 had the per-layer table (the others
  were per-sample tables written before the layer step). One run crashed on a v1.2 tool-argument bug (a JSON string
  where a mapping was expected; later versions decode such arguments).
- So with this agent's time limit the dense model does not pay: it is about as accurate per step and much slower. A
  faster engine (or a longer limit, which would be a protocol change) is what it would need.

### Extra model arm: Ornith-1.5-35B-A3B (2026-11-26)

BenchAnalyst v1.2 only, the protocol's main model (same revision as the eval-v1.1 main runs), vLLM 0.31.0 with
`deploy/cluster/flags-qwen3.6.txt` on the same cluster GPU (`PROTOCOL.md`, 2026-11-26). Folder:
`eval/results/2026-11-26-heldout-v1.2-ornith/`. 160 tokens/s for one request; 27 of 30 runs finished, the other 3 (scRNA
bal_lung r3, gut_epithelium r2, liver r3) stopped when a prompt reached 114,689 tokens against the 131,072-token window
(the agent compacts by the previous prompt's size, so one large tool result can overrun even the full window; their
labels written by then are scored).

| | scRNA: finished / mean ARI | SEA-AD: finished / tables scored (strict) | SEA-AD NeuN column, strict: pooled r / median rel. error per rep |
|---|---|---|---|
| Qwen3.6 | 12 / 0.638 | 15 / 14 | 0.18, 0.73, 0.56 / 0.77, 0.51, 0.49 |
| Qwen3.8 QAD | 1 / 0.634 | 1 / 4 | 0.77 (r1, 2 donors) / 3.9, 0.77, 0.30 |
| **Ornith** | 9 / **0.650** | 18 / 9 | 0.37, 0.95 (2 donors), -0.01 / 0.40, 3.4, 1.65 |

scRNA per set (3 runs): bal_lung 0.57 0.54 0.52, retina_fovea 0.57 0.71 0.91, liver 0.87 0.87 0.90, gut_epithelium
0.36 0.58 0.39.

Nine Ornith SEA-AD runs finished with the per-layer numbers under a column named `sample` (values Layer1 ... Layer5-6)
instead of `layer`; the sheet's format makes them unscored (strict, above). The same happened in the other arms. As a
secondary reading only, `score_seaad_neun.py --layer-from-values` (added after this arm) takes such a column as the
layer (`results_neun_lfv_<system>_r<rep>.jsonl`):

| --layer-from-values | donors scored (r1/r2/r3) | median rel. error per donor, H20.33.028 left out (r1/r2/r3) |
|---|---|---|
| BenchAnalyst v1.2, Qwen3.6 | 6 / 5 / 5 | 0.74 / 0.30 / 0.49 |
| BenchAnalyst v1.2, Qwen3.8 QAD | 5 / 6 / 5 | 0.46 / 0.30 / 0.30 |
| BenchAnalyst v1.2, Ornith | 6 / 6 / 6 | 0.40 / 0.36 / 0.40 |
| BenchAnalyst v1.1, Qwen3.6 | 3 / 1 / 3 | 13.1 / 1.7 / 0.83 |
| plain sandbox, Qwen3.6 | 6 / 5 / 5 | 0.54 / 1.40 / 0.61 |

Read this way, every v1.2 arm computes the NeuN density per layer about as well or better than the sandbox, and the
agent's main SEA-AD loss is the output format (the column name), which the v1.2 output check does not catch because
`summary.csv` exists.

### Qwen3.8-27B on Basalt: failed the quality check, not run on the held-out sets (2026-11-27)

Basalt v0.5.7, one slot, its Qwen3.8-27B QUASAR NVFP4 pack, served as `cs2680-model` (`PROTOCOL.md`, 2026-11-26).
Quality check on development data, eval-v1.2 code, seeds 1001-1003 (`eval/results/2026-11-26-heldout-v1.2-qwen38basalt/devcheck/`,
`gate.json`). Rule fixed before the runs: at least 5 of 6 finish, scRNA mean ARI >= 0.60, at least 2 of 3 SEA-AD tables.

| run | outcome | score |
|---|---|---|
| scRNA dental pulp r1-r3 | stopped at turn 58: prompt 119,482 + 16,384 output tokens > 131,072 | ARI 0.896 (labels written by then) |
| SEA-AD H20.33.001 r1-r3 | 45-minute time limit | per-layer table written; NeuN column median rel. error 0.78 |

0 of 6 finished, so the arm stopped as the rule says (ARI and tables passed). Two findings:
- The three runs of each task are identical to the token (same prompt sizes, turn of failure and scores). The cause is
  the check's chain (`eval/chain_basalt_arm.sh`), not Basalt: unlike the held-out suite it did not set the suite's
  sampling (temperature 0.7, top_p 0.8), so the agent ran at its default, greedy decoding, and the seed changed
  nothing. (An earlier version of this note said Basalt ignores the seed; that was wrong.) The check therefore measured
  one greedy trajectory per task, three times.
- The scRNA stop is the agent's context overflow that also ended 3 of Ornith's held-out runs on vLLM (compaction is
  decided by the previous prompt's size); on SEA-AD the dense model is still too slow for the 45-minute limit
  (Qwen3.6 runs took ~15 min), even at Basalt's single-request speed.

## Proposed amendment (for the integrator to append to PROTOCOL.md)

**2026-11-23, new held-out data for v1.2 (before any run on it):**
- The 2026-11-04 scRNA and SEA-AD held-out sets have been seen, so v1.2 is measured on new data that no system or
  developer has looked at (`eval/HELDOUT-v1.2.md`), chosen from metadata only and built with the unmodified eval-v1.1
  builders; only completeness was checked.
- scRNA: four CELLxGENE datasets by rule (human, all 10x 3', 5,000-20,000 cells, >= 3 donors, 8-30 author types, new
  collections; per target tissue the one with most types): bronchoalveolar lavage (13,687 cells, 10 types, 36
  donors), fovea (19,768, 18, 3), small intestine and colon epithelium (12,590, 17, 3), and, because no blood set met
  the rule, liver (8,444, 13, 5), chosen by judgment from the passing list. Scored by `eval/score_annotation.py`.
- SEA-AD: six further NeuN donors by rule (the 71 MTG donors with NeuN truth not used so far, ordered by numpy
  `default_rng(1)`, first six with all five layers and a NeuN slide on the bucket): H20.33.031, H21.33.022,
  H21.33.009, H20.33.028, H21.33.041, H20.33.015. Same stain, truth workbook, tiling and scorer (`eval/score_seaad.py`).
- These sets are for v1.2 and later versions only, measured once per version and model (`eval/heldout_v12_suite.sh`,
  3 BenchAnalyst + 3 sandbox runs per task). v1.2's results on them are reported next to v1.1's on the 2026-11-04 sets,
  never pooled; a fix made after seeing them needs a new tag, and its score here is no longer held-out.
