# Confirmatory comparison, round 2 (registered 2026-12-02, before the data are drawn)

## Why

Round 1 (`eval/CONFIRMATORY.md`, results in `eval/CONFIRMATORY-RESULTS.md`) did not support the registered hypotheses
for the version frozen then (eval-v1.3.1). The version with the rebuilt tools (eval-v1.4-rc1, run as an exploratory
arm) beat both same-model baselines on SEA-AD and the plain sandbox on scRNA, and tied Claude Code on scRNA ARI. An
exploratory result needs fresh data before it can be claimed. Round 2 tests the current BenchAnalyst on data no one
has seen, with the same analysis, so the claim is made (or not) on a new draw.

## Systems (arms)

| Arm | What | Model | Code |
|---|---|---|---|
| BA | BenchAnalyst, batch mode | Qwen3.6-35B-A3B NVFP4 (cluster, vLLM 0.31.0, `flags-qwen3.6.txt`) | eval-v1.6 if its development check passes the rule below, else eval-v1.5; named in `PROTOCOL.md` before the first round-2 run |
| SB | plain Python sandbox (`baselines/ada_agent.py`) | same | eval-v1.2 (unchanged since) |
| BI | Biomni A1 0.0.8 | same | eval-v1.1 runner, `~/Code/cs2680-scratch/venv-biomni-full` |
| CC | Claude Code, headless, plain sandbox (`baselines/run_claude_code.sh`), run outside any repository | the user's Claude Code subscription | eval-v1.1 runner |

Every local arm: 45-minute wall-clock limit per run, temperature 0.7 and top_p 0.8 where the system lets the caller set
them (BA, SB), seeds 1001-1003, the same server for all three local arms.

## Tasks (drawn after this file is committed)

- **scRNA, 10 new CELLxGENE datasets:** the round-1 rule (Homo sapiens; every assay 10x 3'; 5,000-20,000 cells; >= 3
  donors; 8-30 author `cell_type`s; at most one dataset per collection, the one with most types, ties more donors),
  excluding every collection used so far (the 14 earlier sets, the development set and round 1's 10), then 10 drawn
  with `numpy.random.default_rng(20261202)` without replacement from the passing list sorted by dataset id. Built with
  the frozen eval-v1.1 builder. Truth: author `cell_type`.
- **SEA-AD, 12 new NeuN donors:** the next 12 donors in the v1.2 order after round 1's donors, with all five layers
  having a NeuN value and a NeuN slide on the public bucket. Built with the frozen builder; truth (HALO) never looked
  at before scoring.
- 3 runs per task per arm: 66 runs per arm.

## Hypotheses and analysis (unchanged from round 1)

H1 BA > SB on scRNA ARI; H2 BA > BI on scRNA ARI; H3 BA < SB on SEA-AD error; H4 BA < BI on SEA-AD error. SEA-AD error:
median relative error of NeuN+ cells/mm^2 over the five layers, NeuN column (`eval/score_seaad_neun.py`), a run without
the per-layer table and any error above 2.0 counted as 2.0. One-sided exact Wilcoxon signed-rank test on per-task means
(10 scRNA sets, 12 donors), Holm correction over H1-H4 at alpha 0.05; estimates with hierarchical bootstrap 95% CIs;
paired t and a mixed model as sensitivity analyses. Secondary, without multiplicity correction: completion (run
finished with the sheet's outputs), run-to-run consistency, and non-inferiority of BA to CC with a margin of 0.10 (ARI
and error). `eval/confirmatory_stats.py`, unchanged.

## Choosing the BenchAnalyst version (rule fixed now)

eval-v1.6-rc1 (main after this round's improvements) is checked on development data before the freeze: the round-1
tasks where eval-v1.4-rc1 scored worst (now seen, so development data): scRNA c_colon_development, c_meninges_immune,
c_kidney_fetal, c_sclc_immune, c_colorectum_stromal; SEA-AD H20.33.043, H21.33.031, H21.33.006, H20.33.037,
H21.33.044, H20.33.034. 3 runs each on Qwen3.6, compared with eval-v1.4-rc1's round-1 runs on the same tasks (same
model, seeds, limit). **eval-v1.6 = eval-v1.6-rc1 if** its mean ARI over the 5 sets is at least rc1's minus 0.02, its
mean SEA-AD error over the 6 donors is at most rc1's plus 0.05, and its completion over the 33 runs is at least rc1's;
**otherwise BA uses eval-v1.5** (the demo version, `PROTOCOL.md` 2026-11-30). No code change after the check.

## Order

1. This file committed (before the draw).
2. Development check of v1.6-rc1; the version named in `PROTOCOL.md`; tag.
3. Draw and build the round-2 tasks (`eval/draw_confirmatory.py` with the round-2 rule).
4. Runs: BA, SB, BI in parallel streams on one cluster GPU; CC on the laptop.
5. Analysis with the unchanged script; results written up whatever they show, with every deviation in `PROTOCOL.md`.
