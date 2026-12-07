# Confirmatory comparison: BenchAnalyst vs the plain sandbox, Biomni and Claude Code

Registered 2026-11-27, before the confirmatory data are drawn and before any confirmatory run (`PROTOCOL.md`,
amendment of 2026-11-27, "confirmatory study"). Everything below is fixed now; anything changed later is reported as a
deviation with its reason.

## Question

Does a local 35B model inside BenchAnalyst analyse wet-lab data better than (a) the same model with a plain Python
sandbox, (b) the same model inside Biomni (A1), and how does it compare with (c) a frontier model (Claude Code) with a
plain sandbox? The earlier held-out rounds (eval-v1.1, v1.2, v1.3) each had 4-5 scRNA sets and 6-12 SEA-AD donors per
version: enough to see direction, not enough for tests across tasks. This study fixes the sample size in advance.

## Systems (arms)

| Arm | What | Model | Code |
|---|---|---|---|
| BA | BenchAnalyst, batch mode | Qwen3.6-35B-A3B NVFP4 (cluster, vLLM 0.31.0, `flags-qwen3.6.txt`) | the frozen final tag, named in `PROTOCOL.md` before the first confirmatory run (eval-v1.4 if the scRNA work below is ready by the freeze, else eval-v1.3.1) |
| SB | plain Python sandbox (`baselines/ada_agent.py`) | same | eval-v1.2 (the sandbox is unchanged since) |
| BI | Biomni A1 0.0.8 | same | eval-v1.1 runner, `~/Code/cs2680-scratch/venv-biomni-full` (Biomni + the same analysis stack as BA) |
| CC | Claude Code, headless, plain sandbox (`baselines/run_claude_code.sh`) | the user's Claude Code subscription (frontier model) | eval-v1.1 runner |
| BA-O (secondary) | BenchAnalyst | Ornith-1.5-35B-A3B (the protocol's main model) | same tag as BA |

Qwen3.6 is the primary model for the three local arms because all three run properly with it (Ornith rarely finished
in the plain sandbox, 0/15 scRNA and 0/36 SEA-AD in eval-v1.1, which would make SB a format test, not an analysis
test). Every local arm gets the same 45-minute wall-clock limit per run; sampling temperature 0.7, top_p 0.8 where the
system lets the caller set it (BA, SB); seeds 1001-1003.

## Tasks

- **scRNA, 10 new CELLxGENE datasets** (`eval/draw_confirmatory.py scrna`): Homo sapiens; every assay 10x 3';
  5,000-20,000 cells; >= 3 donors; 8-30 cell types (`cell_type`); collection not used by any set so far (the 14
  datasets of the 2026-11-04, v1.2 and v1.3 sets and the development set); at most one dataset per collection (the
  one with most types, ties more donors); then 10 drawn with `numpy.random.default_rng(20261127)` without replacement
  from the passing list sorted by dataset id. Built with the frozen eval-v1.1 builder. Truth: author `cell_type`.
- **SEA-AD, 12 new NeuN donors** (`eval/draw_confirmatory.py seaad`): the v1.2 order (`default_rng(1)` permutation of
  the remaining donors), continued after the v1.3 donors: the next 12 with all five layers having a NeuN value and a
  NeuN slide on the public bucket. Built with the frozen builder; truth (HALO) never looked at before scoring.
- 3 runs per task per arm: 10 x 3 + 12 x 3 = 66 runs per arm.

Secondary tasks (seen before, so exploratory for BA): HSCT flow and its planted copy (3 runs each), the 5 ELISA plates
(3 runs each), and the 7 public real datasets of `eval/PUBLIC-AGENT.md` (2 runs each).

## Endpoints

- scRNA: ARI against the author labels (`eval/score_annotation.py`); a run without a usable `cell_labels.csv` scores 0.
- SEA-AD: median relative error of NeuN+ cells/mm^2 over the 5 layers on the NeuN column (`eval/score_seaad_neun.py`,
  strict); a run without the per-layer table, and any error above 2.0, count as 2.0 (200%). Secondary: the
  `--layer-from-values` reading, and the frozen scorer.
- Completion: the run finished and wrote the outputs the sheet asks for (file and columns).
- Consistency: per task, the SD of the score over the 3 runs.

## Hypotheses and tests

Unit of analysis: the task (dataset or donor); a task's score is the mean over its 3 runs. Comparisons are paired by
task.

Primary (one-sided, BA better), Holm-corrected together at family-wise alpha 0.05:
1. scRNA ARI: BA > SB.
2. scRNA ARI: BA > BI.
3. SEA-AD error: BA < SB.
4. SEA-AD error: BA < BI.

Test: exact Wilcoxon signed-rank on the per-task differences. Reported with each: mean difference with a 95% bootstrap
CI (10,000 resamples of tasks, and of runs within each task), the paired t-test, and the number of tasks where BA is
better. Sensitivity: linear mixed model `score ~ arm + (1 | task)` on run-level scores.

Against Claude Code (two-sided, estimates with 95% CIs, no claim of superiority planned): scRNA ARI difference; SEA-AD
error with a non-inferiority margin of 0.10 (BA non-inferior if the upper 95% bound of BA - CC is below 0.10).

Secondary, reported without multiplicity correction: completion (per task fraction of runs completed, Wilcoxon) and
consistency (per-task SD, Wilcoxon) for BA vs each arm; flow F1, ELISA error and the public datasets by arm.

## Sample size

From the v1.2 held-out sets (Qwen3.6): per-dataset ARI differences BA - SB of +0.08, +0.18, +0.03, +0.05 (mean 0.085,
SD 0.067; standardized effect about 1.3). With 10 datasets a one-sided paired t-test at the strictest Holm level
(0.0125) has power 0.88 for that effect (0.75 with 8, 0.95 with 12; the SD comes from only 4 datasets, so this is a
rough guide), and the exact Wilcoxon reaches p = 0.001 when BA is better on all 10.
SEA-AD differences (BA vs SB, per donor) were larger relative to their spread; 12 donors give similar or higher power.
No pilot exists for Biomni beyond flow; its comparison has the same sample.

## Freeze and order

1. Draw and build the confirmatory sets (this file committed first).
2. BenchAnalyst development may continue on development and already-seen data only, until 2026-11-29 12:00 ET; the
   final tag is named in `PROTOCOL.md` before any confirmatory run.
   Choice of the final tag (added 2026-11-27, before the check runs): candidate eval-v1.4-rc1 (main with the SEA-AD
   marker detection and the scRNA marker reference) against eval-v1.3.1, both BenchAnalyst with Qwen3.6 on seen data
   only, 3 runs each (seeds 1001-1003): scRNA dental_pulp, hippocampus, endometrium_immune, gut_epithelium; SEA-AD
   H20.33.001, H21.33.009, H20.33.031. eval-v1.4 (= rc1, or rc1 plus fixes for failures this check shows, re-checked)
   is chosen if its mean scRNA ARI is not lower, its mean SEA-AD error (NeuN column, strict, capped at 2.0) not
   higher, and its completion not lower than v1.3.1's; otherwise eval-v1.3.1 is the final tag. No arm's code changes after its first
   confirmatory run.
3. Runs: cluster (one GPU at a time): BA, SB, BI with Qwen3.6, then BA-O with Ornith; Claude Code on the laptop.
   Infrastructure failures (server down, usage limit) are re-run and logged; model failures are results.
4. Analysis with `eval/confirmatory_stats.py`, written before the first confirmatory run and committed.

## The drawn sets (2026-11-27, after this file was committed; `eval/draw_confirmatory.py`)

scRNA: the index had 2,299 datasets; 24 passed the filters, 21 after one per collection; 10 drawn:

| Name | Dataset version | Title | Cells / types / donors | Tissue | Assay |
|---|---|---|---|---|---|
| c_liver_cd45neg | b3773f9d-db5e-420d-a27e-479edd2d43b3 | CD45 negative cells from human liver dataset | 15,481 / 8 / 15 | liver | 10x 3' v2, 10x 3' v3 |
| c_kidney_fetal | 4ba08d3c-0f35-49cc-8958-698576ca052d | Cells of the human fetal kidney | 12,275 / 10 / 5 | kidney | 10x 3' v2 |
| c_colorectum_stromal | 3e97852a-0caf-4e9b-9355-9d5f408b4fcb | Stromal cells | 15,438 / 11 / 62 | colorectum | 10x 3' v2, 10x 3' v3 |
| c_brain_ms_oligo | 8bbea7c5-c742-4c27-a597-0f1e1383bb48 | Oligodendrocytes in MS | 17,799 / 11 / 9 | brain | 10x 3' v2 |
| c_skin_aging | 1a6bbe2b-4eed-477a-97c9-f7a74d4874d7 | Single-cell transcriptomes of the human skin reveal age-related loss of fibroblast priming | 15,457 / 10 / 5 | zone of skin | 10x 3' v2 |
| c_sclc_immune | 3d400eb9-7e4a-4ac4-8dc2-3bc9f2a59a17 | SCLC immune cells | 16,475 / 14 / 19 | adrenal gland | 10x 3' v2, 10x 3' v3 |
| c_ureter_immune | 23486660-38ab-4732-9acf-80954b067a9f | Adult ureter immune subset | 12,162 / 13 / 10 | ureter | 10x 3' v3 |
| c_meninges_immune | c7e2ddd9-d367-47b6-ad6d-7720cb04993c | Immune | 8,461 / 16 / 13 | brain meninx | 10x 3' v3 |
| c_lung_alveolus | 0579fd6e-2991-4359-8b95-c1af2f874a17 | non-immune cells | 18,386 / 9 / 6 | alveolus of lung | 10x 3' v3 |
| c_colon_development | 9c8cf5c7-6528-4bf0-b482-7ef38e55fe27 | Spatiotemporal analysis of human intestinal development at single-cell resolution: Epithelium | 17,622 / 10 / 17 | colon | 10x 3' v3 |

SEA-AD: H21.33.044, H20.33.037, H20.33.012, H21.33.029, H21.33.006, H20.33.043, H21.33.011, H20.33.039, H21.33.021, H21.33.004, H20.33.034, H21.33.031 (slides H21.33.044-A07-NEUN, H20.33.037-A06-NEUN, H20.33.012-A06-NEUN, H21.33.029-A07-NEUN, H21.33.006-A06-NEUN, H20.33.043-A07-NEUN, H21.33.011-A07-NEUN, H20.33.039-A07-NEUN, H21.33.021-A07-NEUN, H21.33.004-A06-NEUN, H20.33.034-A07-NEUN, H21.33.031-A07-NEUN).
Continued after H21.33.018; skipped (no NeuN slide on the bucket): [('H21.33.015', 'no NeuN slide'), ('H21.33.002', 'no NeuN slide'), ('H21.33.016', 'no NeuN slide'), ('H21.33.032', 'no NeuN slide'), ('H20.33.027', 'no NeuN slide'), ('H21.33.039', 'no NeuN slide'), ('H20.33.040', 'no NeuN slide'), ('H20.33.018', 'no NeuN slide'), ('H20.33.044', 'no NeuN slide')]

Tasks are built with the frozen builders into `task_scrna_c_*` and `task_seaad_<donor>_NEUN`.
