# Confirmatory comparison, round 3: results (2026-12-04)

## Setup

- **Registration:** `eval/CONFIRMATORY-3.md` (2026-12-04 00:30, pushed before the draw).
- **Data:** `eval/CONFIRMATORY-3-DATA.md`, 10 new CELLxGENE scRNA sets drawn at 08:35 from a 34-collection pool, with used collections and CellTypist training sources excluded.
- **BenchAnalyst (BA):** eval-v1.8-rc1, chosen by the registered rule (the best real-model mean ARI over the 20 seen sets: 0.709 vs eval-v1.7-rc1's 0.664). Qwen3.6-35B-A3B NVFP4 on one cluster GPU, 08:50-11:00.
- **Claude Code (CC):** the eval-v1.1 runner on the laptop, 08:40-11:54.
- **Runs:** 3 per set per arm, 60 in all. All finished. No run was stopped by the usage limit, and none was re-run.
- **Outputs:** `eval/results/2026-12-04-confirmatory-r3/` (`stats/`, `stats.txt`).

## Registered result: H5 not supported

H5: BA's scRNA ARI is higher than CC's. One-sided exact Wilcoxon on per-task means over the 10 sets.

| | BA (eval-v1.8-rc1) | Claude Code | BA - CC [95% CI] | BA better in | Wilcoxon p (one-sided) |
|---|---|---|---|---|---|
| scRNA ARI | **0.477** | **0.631** | **-0.154 [-0.289, -0.030]** | 2 / 10 | 0.968 |

- **BA is not better than CC on fresh data. CC is better:** the interval excludes zero on the side of CC.
- **Sensitivity analyses agree:** paired t (one-sided) p 0.973; mixed model coefficient -0.154 (two-sided p < 0.001).

| set | BA | CC | BA - CC |
|---|---|---|---|
| lung tip organoid | 0.062 | 0.587 | -0.525 |
| tonsil | 0.236 | 0.688 | -0.452 |
| prostate | 0.448 | 0.837 | -0.389 |
| ovary | 0.523 | 0.673 | -0.149 |
| orbitofrontal cortex (nuclei) | 0.599 | 0.693 | -0.093 |
| breast (immune) | 0.471 | 0.503 | -0.032 |
| skin (psoriasis) | 0.559 | 0.589 | -0.029 |
| kidney cortex | 0.891 | 0.906 | -0.015 |
| liver (immune) | 0.552 | 0.515 | +0.037 |
| fetal small intestine | 0.425 | 0.320 | +0.105 |

**Secondary (uncorrected):**
- **Completion:** 1.00 for both arms.
- **Run-to-run SD:** median per set, 0.020 (BA) vs 0.022 (CC), not different.
- **Runtime:** BA median 9.6 min per run; CC 6.2 min.

## Why: post-hoc reading of run 1 on the three worst sets (after the result; not part of the test)

- **Lung tip organoid** (fetal lung epithelial organoid): BA named the cells with adult lung and airway types ("type II pneumocyte" for 13,615 cells mixing tip progenitors and AT2 cells; "respiratory basal", "club" and "goblet" for progenitors). CC named lung tip progenitors, cycling progenitors and neuroendocrine progenitors.
- **Tonsil:** BA kept one "B cell" label (19,464 cells: germinal-centre, naive and memory B cells) and one CD4 T label. CC separated germinal-centre, naive and memory B cells and T follicular helper cells.
- **Prostate:** BA named most epithelium "basal cell" (22,570 cells, including secretory, luminal and urethral cells). CC found the hillock and luminal populations.

In all three, the clusters were not the problem. BA's names come from its curated marker panels and reference types, and these tissues have states the panels do not hold (fetal lung tip progenitors, B-cell maturation states, prostate hillock and club cells). CC supplies them from the frontier model's own knowledge.

The v1.8 changes added exactly the types that were missing in the 20 seen sets. That raised the seen-set mean from 0.664 to 0.709 but did not carry over to new tissues. This is the overfitting the registration warned the version rule would carry ("the 20-set lead is optimistic").

## What the three rounds say together

| Round | Data | BA scRNA ARI | CC scRNA ARI |
|---|---|---|---|
| 1 | 10 fresh sets | 0.535 (eval-v1.3.1); 0.620 (v1.4-rc1, exploratory) | 0.620 |
| 2 | 10 fresh sets | 0.678 (eval-v1.6) | 0.746 |
| 3 | 10 fresh sets | 0.477 (eval-v1.8-rc1) | 0.631 |

- **On fresh data, Claude Code has led BenchAnalyst on scRNA annotation in every round.**
- **BenchAnalyst's confirmed wins are elsewhere:**
  - over the same model in a plain sandbox and over Biomni, on both assays (round 2);
  - SEA-AD NeuN density against Claude Code (round 2: 0.215 vs 0.388, non-inferior and lower on 10 of 12 donors).
- **Open-ended cell-type naming depends on knowledge that a local 35B model with curated panels does not have.** Adding panels for the sets one has seen does not transfer.

## Deviations

None from the registration. Run times were not limited by the usage limit this time, and CC's runs were shorter than in round 2.
