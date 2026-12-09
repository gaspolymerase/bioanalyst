# Results bundle: where every number on the poster comes from

These are the raw measurements behind the poster (`docs/poster/poster.html`). They are small tables (about 0.8 MB),
copied from the full result folders. The full folders are 130+ GB: run folders with trajectories, model outputs and
the datasets, kept by the author and not published here. Each folder below keeps its original name, which is its date.

- **Run level:** one row per run, in each `stats/scores.csv` and in `2026-12-06-qwen4-matrix/long.csv`.
- **Task level:** one row per task and arm (the mean of its 3 runs), in `stats/tasks.csv`.
- **Tests:** the registered analysis's output, in `stats/tests.json`.
- **Paths:** absolute paths in the copied logs are replaced with `$SCRATCH` (the author's data and run folder),
  `<repo>` and `<checkout of eval-vX>`.

To check a number, regenerate it from these files (see `../REPRODUCE.md`, step 2). Every number in the tables below
was regenerated from this bundle on 2026-12-07 and matched the poster.

## Arms

| Arm code | System | Model |
|---|---|---|
| BA | BenchAnalyst (the eval tag named per round) | Qwen3.6-35B-A3B NVFP4, local (rounds 1–3); Qwen4-35B-A3B NVFP4, local (Section 6, Qwen4 check) |
| SB | Plain sandbox: the same model writing Python, any package (`baselines/ada_agent.py`) | same local model |
| BI | Biomni A1 0.0.8 on the same local model (`baselines/run_biomni.py`) | same local model |
| CC | Claude Code 2.1.331 (`eval/claude_code_suite.sh`) | `claude-opus-5-5`, cloud |

In round 3 the file's `SB` arm holds Claude Code: round 3 compared only BA and CC. In `2026-12-04-qwen4-devcheck`,
`BA` is BenchAnalyst on Qwen4 and `SB` is BenchAnalyst on Qwen3.6.

## Header

| Poster | Value | Source |
|---|---|---|
| registered tests passed on fresh data | 4 / 4 | `2026-12-03-confirmatory-r2/stats/tests.json`: `primary[*].significant` (Holm-adjusted Wilcoxon p < 0.05) |
| runs finished with every requested output | 100% | `2026-12-03-confirmatory-r2/stats/tests.json` and `2026-12-04-confirmatory-r3/stats/tests.json`: `secondary[*].completion.a` = 1.0 for BA |
| 15 assays | 15 | `benchanalyst.detect.ASSAY_LABEL` (code, not a measurement) |
| 149 tested operations | 149 | Not regenerated from a recorded definition. The tool registry at eval-v2.0 and at this snapshot has 154 tools (`len(benchanalyst.tools.TOOLS)`). 149 matches the count without the 5 tools that only read files or control the run (`ask_user`, `finish`, `list_files`, `list_artifacts`, `read_file`). |

## Section 4: round 2 (eval-v1.6), `2026-12-03-confirmatory-r2/stats/`

| Poster row | BA | other | Δ [95% CI] | Holm p | Source in `tests.json` |
|---|---|---|---|---|---|
| H1 scRNA vs sandbox | 0.678 | 0.541 | +0.137 [+0.034, +0.236] | 0.010 | `primary[0]`: `mean_a`, `mean_b`, `mean_diff`, `ci95`, `holm_p` |
| H2 scRNA vs Biomni | 0.678 | 0.494 | +0.185 [+0.065, +0.333] | 0.006 | `primary[1]` |
| H3 SEA-AD vs sandbox | 0.215 | 1.295 | −1.080 [−1.377, −0.770] | 0.001 | `primary[2]` |
| H4 SEA-AD vs Biomni | 0.215 | 0.841 | −0.626 [−0.891, −0.377] | 0.001 | `primary[3]` |

- **Finished, scRNA / SEA-AD.** BA 100 / 100%, sandbox 80 / 47%, Biomni 87 / 97%. From `secondary[*].completion`
  (`a` = BA, `b` = the other arm).
- **Run-to-run SD, SEA-AD.** BA 0.000, sandbox 0.749, Biomni 0.443. From `secondary[*].run_sd` (`a_median`,
  `b_median`): the median over tasks of each task's SD over its 3 runs.
- **BenchAnalyst better on all 12 donors.** From `primary[2].a_better_tasks` and `primary[3].a_better_tasks` = 12 of
  `n_tasks` 12.
- **Scores.**
  - scRNA: the adjusted Rand index (ARI) against the authors' labels.
  - SEA-AD: the median over cortical layers of the relative error of NeuN+ density against the HALO values. A missing
    per-layer table, or an error above 2.0, counts as 2.0.

## Section 5: against Claude Code

| Poster | Value | Source |
|---|---|---|
| imaging, round 2: non-inferior, lower error on 10 of 12 donors | −0.173 [−0.322, −0.039] | `2026-12-03-confirmatory-r2/stats/tests.json`: `vs_claude_code[1]` (`mean_diff`, `ci95`, `a_better_tasks`, `noninferior`, margin 0.10) |
| cell types, round 2 | −0.067 [−0.143, +0.013] | `vs_claude_code[0]` |
| round 3 (eval-v1.8): 0.477 vs 0.631, better on 2 of 10 sets | −0.154 [−0.289, −0.030] | `2026-12-04-confirmatory-r3/stats/tests.json`: `primary[0]` (its `b` is `SB`, which holds Claude Code) |
| v1.8 led on the 20 seen sets | 0.709 vs 0.683 | `2026-12-04-v1.8-devcheck/devpool_20.csv`: the means of columns `v1.8` and `CC` (v1.7: 0.664) |
| chart: round 3 per set, and every round's mean ARI | figure | `docs/poster/make_figures.py` → `docs/poster/fig_latest.svg`, from each round's `stats/tasks.csv` (rounds 1–3) |

## Section 6: every analysis type (Qwen4 matrix, exploratory)

| Poster | Value | Source |
|---|---|---|
| chart, one bar per analysis type and opponent | figure | `docs/poster/make_matrix.py` → `fig_matrix_poster.svg`, from `2026-12-06-qwen4-matrix/long.csv` |
| wins / ties / losses vs sandbox | 9 / 5 / 4 | the same script's printout (`make_matrix.txt`). A tie is a difference within 0.02. |
| vs Biomni | 8 / 6 / 4 | same |
| vs Claude Code | 3 / 8 / 7 | same |
| 108 runs per arm | 108 | `long.csv`: rows per `system`, without `status` = `infra` (SB has 2 and BI has 4 infrastructure rows; those runs were redone) |
| IF: closeness to the published Z′ 0.94 | 0.94 | `2026-12-05-public-agent-v18/reference.json` |

- **Columns of `long.csv`:** `assay`, `family`, `task_set`, `task`, `system`, `version`, `model`, `run`, `status`,
  `finished`, `metric`, `value`, `accuracy`, `higher_is_better`, `reference`, `source`.
- **Accuracy:** on a 0–1 scale, with the per-metric definitions given in the poster caption and `eval/QWEN4-MATRIX.md`.
  A run without the requested table counts 0.
- **Claude Code rows:** imported from its earlier runs (`cc_scores.json`). The Claude Code column did not re-run.

## Limits box

| Poster | Value | Source |
|---|---|---|
| Qwen4 alone does not close the cell-type gap | 0.489 vs Qwen3.6's 0.477; Claude Code 0.631 | `2026-12-04-qwen4-devcheck/stats_r3/tasks.csv`: the mean `score` of the `scrna` rows by `arm` (BA = Qwen4, SB = Qwen3.6, CC) |
| Seahorse: the model wrote the analysis in 9 of 9 runs | 9 / 9 | `2026-12-06-seahorse-workflow/scores.csv`: `finished`, `custom_steps` > 0 and `bad_flagged`, on every row |
| a saved workflow made reruns identical | 0.912 × 3 | `scores.csv`: the guided rows' `accuracy` (control 0.945 / 0.865 / 0.908) |
| it copied the first run's basal definition error | +25% | `runs/guided/r*/mito_params.csv` against `truth.json`, plate B: basal is +20%, +35% and +20% by group (mean +25%), and spare capacity −12% |

## Not on the poster but in the bundle

- `2026-11-28-confirmatory/`: round 1, eval-v1.3.1. It is in the "every round" panel of `fig_latest.svg` and in
  `fig_systems.svg`.
- `2026-12-04-qwen4-devcheck/stats_r{1,2}/`: Qwen4 against Qwen3.6 on the round-1 and round-2 sets (`make_extra.py`).
- `2026-12-05-public-agent-v18/`: the public-data tasks with the method named (`make_extra.py`, `make_scorecard.py`).

## Blog post: the timed by-hand baseline, `2026-12-08-byhand/`

The blog post's goals section compares the author's own analysis of the FlowCAP-I HSCT task (four mice), done in a GUI
program and timed, with the systems' runs on the same task. The author had seen BenchAnalyst's numbers for these mice
before, so it is not blind.

| Blog | Value | Source |
|---|---|---|
| by-hand time | 11 minutes | `log.md`: start 14:14, end 14:25 |
| by-hand summary error | 3.4 points (worst value 9.4) | `score.json`: `summary_mae_pp` 3.39, `summary_max_pp` 9.35, from `summary.csv` by `eval/score_byhand.py` against the FlowCAP expert labels |
| no gating F1 | | the gate positions were not recorded, so the scorer ran without a `gates.csv` |
| BenchAnalyst 0.65–1.18 points, about a minute a run | 0.65, 1.18; 62–75 s | `systems_hsct.csv`, `BA` rows (Qwen3.6, eval-v1.1). Run 1 has no summary error recorded in its score file. |
| Claude Code 0.61–0.70 points, about 3 minutes | 0.61–0.70; 168–172 s | `systems_hsct.csv`, `CC` rows |
| plain sandbox 4.9–9.2 points | 4.89–9.17 | `systems_hsct.csv`, `SB` rows (same model as BA) |

`systems_hsct.csv` is copied from the full run folders' `score.json` (`summary_mae_pp`, `mean_gating_f1`) and
`meta.json` (`wall_s`: the run's wall-clock time, model and tools, before anyone checks the result). Those folders are
not in this bundle.

