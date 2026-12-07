# Confirmatory comparison: results (2026-11-30)

Registered in `eval/CONFIRMATORY.md` (2026-11-27) before the data were drawn; analysis by `eval/confirmatory_stats.py`
(written before the first run). Data: 10 new CELLxGENE scRNA sets and 12 new SEA-AD NeuN donors, 3 runs per task per
arm (66 runs per arm, 330 runs). Local arms on one RTX PRO 4500 with Qwen3.6-35B-A3B NVFP4 (vLLM 0.31.0), 45-minute
limit per run; Claude Code on the user's subscription. Outputs: `eval/results/2026-11-28-confirmatory/` (`stats/`,
`stats_exploratory_rc1/`: run-level `scores.csv`, task-level `tasks.csv`, `tests.json`).

## Primary result, as registered: not supported

BenchAnalyst = eval-v1.3.1 (chosen by the registered rule, see `PROTOCOL.md` 2026-11-29). One-sided exact Wilcoxon on
per-task means, Holm-corrected over the four hypotheses.

| Hypothesis | BA | Baseline | BA - baseline [95% bootstrap CI] | BA better in | Wilcoxon p | Holm p |
|---|---|---|---|---|---|---|
| scRNA ARI: BA > sandbox | 0.535 | 0.483 | +0.052 [-0.051, +0.163] | 7 / 10 | 0.097 | 0.39 |
| scRNA ARI: BA > Biomni | 0.535 | 0.540 | -0.005 [-0.065, +0.052] | 6 / 10 | 0.42 | 1.0 |
| SEA-AD error: BA < sandbox | 1.258 | 1.019 | +0.239 [-0.105, +0.585] | 2 / 12 | 0.97 | 1.0 |
| SEA-AD error: BA < Biomni | 1.258 | 0.758 | +0.500 [+0.194, +0.788] | 2 / 12 | 0.998 | 1.0 |

None of the four holds. On SEA-AD the registered version is worse than both same-model baselines (its nucleus-based
NeuN counting overcounts, the failure the later marker detection was built to fix; median relative error, capped at
2.0, 1.26 against 1.02 and 0.76).

Against Claude Code (estimates, two-sided): scRNA ARI 0.535 vs 0.620, difference -0.086 [-0.154, -0.009]; SEA-AD error
1.258 vs 0.355, difference +0.903 [+0.642, +1.144]: not non-inferior (margin 0.10).

Secondary (registered, not corrected for multiplicity): completion (run finished with the sheet's outputs) on SEA-AD
0.92 vs sandbox 0.50 (p 0.002), Biomni 0.92, Claude Code 1.00; on scRNA 0.73 vs 0.87 / 0.90 / 1.00 (n.s. vs sandbox and
Biomni; p 0.031 vs Claude Code). Run-to-run consistency on scRNA: median per-task SD 0.069 vs sandbox 0.183 (p 0.014).

## Exploratory: BenchAnalyst eval-v1.4-rc1 (the version with the marker reference and marker detection)

Added after seeing the v1.4 development check and before any BenchAnalyst confirmatory run (`PROTOCOL.md`
2026-11-29), on the same data and server, as a fourth parallel stream; outside the registered hypotheses, so these
p-values are descriptive (the same tests and Holm correction, for comparison only).

| Comparison | rc1 | Baseline | rc1 - baseline [95% CI] | rc1 better in | p (Holm over 4) |
|---|---|---|---|---|---|
| scRNA ARI vs sandbox | 0.620 | 0.483 | +0.137 [+0.025, +0.265] | 9 / 10 | 0.020 |
| scRNA ARI vs Biomni | 0.620 | 0.540 | +0.080 [-0.006, +0.165] | 7 / 10 | 0.065 |
| SEA-AD error vs sandbox | 0.426 | 1.019 | -0.593 [-0.909, -0.277] | 10 / 12 | 0.005 |
| SEA-AD error vs Biomni | 0.426 | 0.758 | -0.332 [-0.587, -0.082] | 11 / 12 | 0.007 |
| scRNA ARI vs Claude Code | 0.620 | 0.620 | -0.001 [-0.088, +0.099] | | |
| SEA-AD error vs Claude Code | 0.426 | 0.355 | +0.071 [-0.122, +0.286] | | (not non-inferior at 0.10) |

rc1 is also the most consistent arm on scRNA (median per-task SD 0.019 vs sandbox 0.183, p 0.002) and on SEA-AD (0.117
vs 0.841, p 0.021), and completes 94% of SEA-AD runs (sandbox 50%).

## Secondary arm, registered: BA-O = eval-v1.3.1 with Ornith-1.5-35B-A3B

The registered secondary arm (`CONFIRMATORY.md`, Systems): the same frozen BenchAnalyst code as the primary arm, with
the protocol's main model, Ornith-1.5-35B-A3B NVFP4 (vLLM 0.31.0, `flags-qwen3.6.txt`, cluster job 24210), on the same
tasks, seeds and 45-minute limit; 66 runs (25 scRNA runs that died on a 2-minute tunnel drop were re-run, `PROTOCOL.md`
2026-11-30). The baselines it is compared with ran on Qwen3.6 (registered: Ornith rarely finishes in the plain
sandbox), so these comparisons are system plus model; secondary, the same tests with Holm over this arm's four
comparisons, reported without a confirmatory claim (`stats_secondary_bao/`).

| Comparison | BA-O | Baseline | BA-O - baseline [95% CI] | BA-O better in | p | Holm p |
|---|---|---|---|---|---|---|
| scRNA ARI vs sandbox | 0.553 | 0.483 | +0.070 [-0.037, +0.194] | 7 / 10 | 0.080 | 0.16 |
| scRNA ARI vs Biomni | 0.553 | 0.540 | +0.014 [-0.044, +0.075] | 5 / 10 | 0.42 | 0.42 |
| SEA-AD error vs sandbox | 0.506 | 1.019 | -0.513 [-0.821, -0.189] | 11 / 12 | 0.002 | 0.010 |
| SEA-AD error vs Biomni | 0.506 | 0.758 | -0.252 [-0.518, +0.011] | 8 / 12 | 0.032 | 0.096 |
| scRNA ARI vs Claude Code | 0.553 | 0.620 | -0.067 [-0.138, +0.009] | | | |
| SEA-AD error vs Claude Code | 0.506 | 0.355 | +0.150 [-0.045, +0.342] | | | (not non-inferior at 0.10) |

Completion: SEA-AD 1.00 (sandbox 0.50, p 0.001; Biomni 0.92; Claude Code 1.00); scRNA 0.73 (sandbox 0.87, Biomni 0.90,
Claude Code 1.00, p 0.016). Run-to-run consistency on SEA-AD: median per-task SD 0.112 vs sandbox 0.841 (p 0.001) and
Biomni 0.436 (p 0.021).

**The model matters for the same code** (exploratory, `stats_bao_vs_ba/`): eval-v1.3.1 with Ornith against the same
version with Qwen3.6 (the primary arm): SEA-AD error 0.506 vs 1.258, difference -0.752 [-1.062, -0.441], better on 11
of 12 donors (p 0.0005); scRNA ARI 0.553 vs 0.535 (+0.019, n.s.). Not yet diagnosed: both models made the same NeuN
counting call (automatic mode, one batch threshold, hematoxylin nuclei); they differ in the nucleus size they set
(Ornith 6-10 um with the scikit-image method, Qwen3.6 mostly the default) and in how the per-layer table was written
(the table tool in 20 of 36 Ornith runs, 4 of 36 Qwen3.6 runs).

## Per task (mean of 3 runs)

scRNA ARI (higher is better):

| Set | BA v1.3.1 | BA rc1 | BA-O | Sandbox | Biomni | Claude Code |
|---|---|---|---|---|---|---|
| c_brain_ms_oligo | 0.817 | 0.847 | 0.858 | 0.828 | 0.790 | 0.894 |
| c_colon_development | 0.359 | 0.301 | 0.328 | 0.283 | 0.296 | 0.233 |
| c_colorectum_stromal | 0.559 | 0.486 | 0.495 | 0.361 | 0.594 | 0.588 |
| c_kidney_fetal | 0.443 | 0.381 | 0.393 | 0.507 | 0.448 | 0.611 |
| c_liver_cd45neg | 0.802 | 0.874 | 0.938 | 0.670 | 0.941 | 0.972 |
| c_lung_alveolus | 0.632 | 0.909 | 0.703 | 0.499 | 0.759 | 0.550 |
| c_meninges_immune | 0.126 | 0.349 | 0.176 | 0.348 | 0.118 | 0.333 |
| c_sclc_immune | 0.394 | 0.536 | 0.331 | 0.336 | 0.341 | 0.532 |
| c_skin_aging | 0.736 | 0.865 | 0.905 | 0.664 | 0.707 | 0.937 |
| c_ureter_immune | 0.480 | 0.651 | 0.406 | 0.331 | 0.403 | 0.554 |

SEA-AD median relative error of NeuN+ cells/mm^2 over 5 layers (lower is better; capped at 2.0):

| Donor | BA v1.3.1 | BA rc1 | BA-O | Sandbox | Biomni | Claude Code |
|---|---|---|---|---|---|---|
| H20.33.012 | 1.054 | 0.285 | 0.723 | 0.245 | 0.549 | 0.222 |
| H20.33.034 | 1.337 | 0.403 | 0.766 | 1.050 | 0.567 | 0.290 |
| H20.33.037 | 0.981 | 0.544 | 1.033 | 1.466 | 0.957 | 0.503 |
| H20.33.039 | 1.102 | 0.282 | 0.753 | 0.966 | 0.393 | 0.155 |
| H20.33.043 | 1.412 | 0.701 | 0.226 | 1.002 | 0.497 | 0.127 |
| H21.33.004 | 2.000 | 0.385 | 0.412 | 1.020 | 1.121 | 0.657 |
| H21.33.006 | 0.710 | 0.618 | 0.241 | 0.504 | 0.759 | 0.299 |
| H21.33.011 | 0.900 | 0.318 | 0.225 | 0.829 | 0.391 | 0.093 |
| H21.33.021 | 1.378 | 0.275 | 0.350 | 0.909 | 0.618 | 0.859 |
| H21.33.029 | 1.325 | 0.183 | 0.266 | 1.178 | 0.646 | 0.240 |
| H21.33.031 | 1.576 | 0.684 | 0.475 | 1.525 | 1.217 | 0.402 |
| H21.33.044 | 1.321 | 0.437 | 0.599 | 1.535 | 1.381 | 0.417 |

## Reading this honestly

- The registered claim (the tools let a local model beat the same model in a plain sandbox and in Biomni) is **not
  shown** for the version frozen as registered. That version's SEA-AD counting was the known weak point, and the
  registered tag rule kept it because rc1 completed one development run fewer.
- The version with the tools rebuilt after the earlier held-out rounds (rc1) beats both same-model baselines on SEA-AD
  and the sandbox on scRNA, ties Claude Code on scRNA ARI and comes close on SEA-AD, on data no one had seen. This is
  exploratory: the arm was added after seeing its development check, so it needs confirmation on another fresh set
  before it can be claimed.
- The registered secondary arm (the same frozen code with Ornith) beats the sandbox on SEA-AD (Holm 0.010) and
  completes every SEA-AD run, so the primary arm's SEA-AD failure was partly the model (Qwen3.6), not only the tools.
  It is still a secondary arm against baselines on a different model.
- Claude Code (a frontier model) remains the best or tied-best system on both assays and completes every run.
- What BenchAnalyst adds that no baseline has is unchanged by these numbers: a local model, every reported number
  traceable to a stored computation, data problems raised as findings that must be acknowledged, and replay without the
  model.

## Deviations and corrections (all in `PROTOCOL.md`)

- BenchAnalyst was frozen two days early, after the developer saw the Claude Code arm's scRNA scores (2026-11-27).
- eval-v1.3.1's environment was given igraph/leidenalg (Leiden, as designed and as v1.2) for this study.
- The plain sandbox was given the same 45-minute limit as the others (`SANDBOX_CAP_S`; it had none before).
- A job renewal set aside two capped sandbox runs by mistake; they were restored and their re-runs discarded unscored.
- The analysis script read Claude Code's completion as 0 (its meta.json holds only the wall time); corrected to read the
  run's final result before reporting. Primary tests (scores) were unaffected.
- The secondary arm BA-O (eval-v1.3.1 with Ornith) is running and is reported separately when done.
