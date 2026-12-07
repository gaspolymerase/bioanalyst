# Confirmatory comparison, round 2: results (2026-12-03)

## Setup

- **Registration:** `eval/CONFIRMATORY-2.md`, written 2026-12-02 before the data were drawn.
- **Analysis:** `eval/confirmatory_stats.py`, unchanged since round 1.
- **Data:** 10 new CELLxGENE scRNA sets and 12 new SEA-AD NeuN donors (`eval/CONFIRMATORY-2-DATA.md`), 3 runs per task per arm, 66 runs per arm.
- **BenchAnalyst version:** eval-v1.6 (094bc611), chosen by the registered development-check rule before any round-2 run (`PROTOCOL.md`, 2026-12-02 16:13).
- **Local arms (BA, SB, BI):** Qwen3.6-35B-A3B NVFP4 on one cluster GPU (vLLM 0.31.0), 45-minute limit per run, run 2026-12-02 16:13 to 2026-12-03 05:40.
- **Claude Code (CC):** the user's subscription, on the laptop. scRNA ran 2026-12-02 08:46-17:40; SEA-AD was re-run 2026-12-03 08:23-11:53 (deviation 4).
- **Outputs:** `eval/results/2026-12-03-confirmatory-r2/`:
  - `stats/`: run-level `scores.csv`, task-level `tasks.csv`, `tests.json`;
  - `stats.txt`: the script's printout.

## Primary result, as registered: supported (all four hypotheses)

One-sided exact Wilcoxon signed-rank on per-task means, Holm-corrected over H1-H4 at alpha 0.05, with hierarchical bootstrap 95% CIs.

| Hypothesis | BA | Baseline | BA - baseline [95% CI] | BA better in | Wilcoxon p | Holm p |
|---|---|---|---|---|---|---|
| H1 scRNA ARI: BA > sandbox | 0.678 | 0.541 | +0.137 [+0.034, +0.236] | 8 / 10 | 0.0098 | **0.0098** |
| H2 scRNA ARI: BA > Biomni | 0.678 | 0.494 | +0.185 [+0.065, +0.333] | 9 / 10 | 0.0029 | **0.0059** |
| H3 SEA-AD error: BA < sandbox | 0.215 | 1.295 | -1.080 [-1.377, -0.770] | 12 / 12 | 0.0002 | **0.0010** |
| H4 SEA-AD error: BA < Biomni | 0.215 | 0.841 | -0.626 [-0.891, -0.377] | 12 / 12 | 0.0002 | **0.0010** |

SEA-AD error is the median relative error of NeuN+ cells/mm² over five layers. Runs without the per-layer table, and errors above 2.0, count as 2.0.

**Sensitivity analyses (registered) agree.**
- Paired t: p 0.006, 0.006, < 0.001, < 0.001.
- Mixed model with task as a random effect, two-sided: p 0.0005, 0.0001, < 0.001, < 0.001.

## Per task (mean of 3 runs)

| scRNA set | BA | SB | BI | CC |
|---|---|---|---|---|
| r2_airway | 0.397 | 0.308 | 0.431 | 0.541 |
| r2_crc_epithelial | 0.658 | 0.339 | 0.331 | 0.856 |
| r2_eye_nonneuronal | 0.974 | 0.720 | 0.374 | 0.974 |
| r2_forebrain_organoid | 0.260 | 0.409 | 0.235 | 0.514 |
| r2_heart_infarct | 0.855 | 0.885 | 0.811 | 0.837 |
| r2_kidney_normal | 0.824 | 0.658 | 0.521 | 0.890 |
| r2_medulla_sensory | 0.751 | 0.535 | 0.674 | 0.758 |
| r2_muscle_vascular | 0.617 | 0.442 | 0.394 | 0.816 |
| r2_retina_adult | 0.679 | 0.541 | 0.495 | 0.666 |
| r2_tendon_hamstring | 0.768 | 0.576 | 0.670 | 0.603 |

| SEA-AD donor | BA | SB | BI | CC |
|---|---|---|---|---|
| H19.33.004 | 0.136 | 1.028 | 0.911 | 0.364 |
| H20.33.004 | 0.706 | 1.599 | 0.792 | 0.538 |
| H20.33.016 | 0.234 | 1.116 | 0.897 | 0.848 |
| H20.33.017 | 0.129 | 0.983 | 1.019 | 0.236 |
| H20.33.019 | 0.190 | 1.211 | 0.751 | 0.220 |
| H20.33.024 | 0.106 | 1.029 | 0.346 | 0.159 |
| H20.33.025 | 0.073 | 1.242 | 0.904 | 0.127 |
| H20.33.026 | 0.279 | 1.500 | 0.404 | 0.461 |
| H21.33.012 | 0.053 | 1.789 | 0.608 | 0.243 |
| H21.33.023 | 0.278 | 0.443 | 1.688 | 0.946 |
| H21.33.028 | 0.064 | 1.599 | 0.814 | 0.293 |
| H21.33.036 | 0.329 | 2.000 | 0.957 | 0.215 |

**Reading the tables:**
- On scRNA, BA loses to SB on 2 sets (organoid, heart) and to BI on 1 (airway).
- r2_forebrain_organoid (in-vitro iPSC organoids) is the hardest set for every arm.
- On SEA-AD, BA is below both baselines on every donor, and below Claude Code on 10 of 12. H20.33.004 is its worst donor, at 0.71; there and on H21.33.036 Claude Code is lower.

## Secondary (registered, no multiplicity correction)

**Completion** means the run finished with the sheet's outputs.

| | BA | SB | BI | CC |
|---|---|---|---|---|
| scRNA | 1.00 | 0.80 | 0.87 | 1.00 |
| SEA-AD | 1.00 | 0.47 | 0.97 | 1.00 |

BA vs SB on SEA-AD: p 0.002. BA vs SB on scRNA (p 0.063) and BA vs BI on both assays are not significant.

**Run-to-run consistency** is the median per-task SD over the three runs.
- **scRNA:** BA 0.024 vs SB 0.151 (p 0.020), BI 0.136 (p 0.027), CC 0.019 (n.s.).
- **SEA-AD:** BA 0.000 vs SB 0.749 (p 0.001), BI 0.443 (p 0.005), CC 0.062 (p 0.034). The three BA runs per donor give the same number: v1.6's stained-cell counting takes the same path every time.

**Against Claude Code** (two-sided estimates; non-inferiority margin 0.10):
- **scRNA ARI:** 0.678 vs 0.746, difference -0.067 [-0.143, +0.013]. CC is higher on 7 of 10 sets.
  - Non-inferiority is **not shown**: the lower bound is below -0.10.
  - The script computes the non-inferiority flag only for SEA-AD; this one is read from its CI.
- **SEA-AD error:** 0.215 vs 0.388, difference -0.173 [-0.322, -0.039]. BA is lower on 10 of 12 donors.
  - **Non-inferior at the 0.10 margin:** the upper bound, -0.039, is below +0.10.
  - The interval also excludes zero (two-sided Wilcoxon p 0.027, paired t p 0.037). That is an estimate, not a registered superiority test.
  - From the re-run of the 36 runs (deviation 4). The first printout's "2.000" came from the runs the usage limit stopped and was never a result.

## What the result does and does not show

- **This is the confirmatory claim** the project set out to make. On data drawn after the registration and unseen by anyone, BenchAnalyst (eval-v1.6) beats the same model in a plain Python sandbox and Biomni:
  - on scRNA cell-type annotation (ARI);
  - on SEA-AD NeuN density (error).
- All four comparisons hold at Holm-corrected alpha 0.05, with the CIs excluding zero.
- **It is a claim about v1.6 with this model.**
  - Round 1's registered version (eval-v1.3.1) failed the same four tests.
  - v1.6 was built after round 1, using only round-1 and development data. Round 2 is the fresh test of that version.
- **The SEA-AD gap against the sandbox is partly completion.**
  - The sandbox wrote the per-layer table in only 47% of runs; the rest count as 2.0.
  - Against Biomni (97% completion) BA is still lower on all 12 donors, so the result does not rest on completion alone.
- **Against Claude Code**, a frontier model in a plain sandbox, the picture is split.
  - It stays ahead on scRNA: -0.067, not non-inferior.
  - On SEA-AD, BenchAnalyst with the local model is non-inferior, and its error is lower (0.215 vs 0.388, better on 10 of 12 donors, with no run-to-run spread).

## Deviations (all in `PROTOCOL.md`)

1. **Order.** The round-2 tasks were drawn in parallel with the v1.6 work, before the development check, which swaps steps 2 and 3. The draw's rule and seed do not depend on the version, and no truth was looked at.
2. **Six streams.** Each local arm ran its scRNA and SEA-AD tasks side by side (round 1: one stream per arm). The registration fixes "parallel streams on one GPU", not how many. All arms shared the same server and load, but run times are not comparable with round 1's.
3. **Tunnel latency.** With six streams, the VPN/SOCKS tunnel took 20-30 s to answer /models (0.03 s on the cluster). The suites held their queues 13-28 times per arm for 30-150 s. No run failed on the connection.
4. **Claude Code usage limit.**
   - All 36 CC SEA-AD runs hit the subscription's 5-hour limit within minutes, while build agents shared the same subscription. The runs ended with HTTP 429, "You've hit your 5-hour limit".
   - The suite's limit check did not recognise that wording, so the runs were taken as finished.
   - The check now also matches it and the 429 status. All 36 runs are kept under `cc/infra_failed_limit/` and were re-run with the same runner on 2026-12-03 (08:23-11:53). No re-run hit the limit, and all 36 completed with the per-layer table.
   - The 30 CC scRNA runs were not affected (none mention the limit). Earlier CC result sets were re-checked: none affected.
5. **One BI run re-run.** `biomni_r2_crc_epithelial_r1` died in seconds with FileExistsError. The two BI streams started in the same second and both created `bi/biomni_data`, a consequence of deviation 2. It was set aside under `bi/infra_failed_race/` and re-run (finished, 976 s).
6. **Laptop load.** Agents built new BenchAnalyst features on the laptop during the runs, at the lowest CPU priority with 2 threads. The local arms run their analysis code on the laptop, so every arm shared that load.
