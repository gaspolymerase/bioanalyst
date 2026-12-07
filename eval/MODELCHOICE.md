# Choosing the local model on ca5090 (fixed 2026-11-19, before any candidate ran)

## Why

From Nov 19 the project no longer uses the course cluster (the course allows one cluster GPU at a time, and that GPU is
Assignment 5's). The model now runs on the lab-style machine itself: ca5090's RTX 5090 (32 GB). Since the model has to
be served again anyway, the choice of model is re-opened, as the proposal's ablations already plan ("a smaller and a
larger local model").

No public biology benchmark (BixBench, LAB-Bench, LABBench2) reports scores for any open model that fits one 32 GB GPU
(searched Nov 19), so the choice is made on this project's own development tasks.

## Candidates (4-bit NVFP4 checkpoints, the revisions Assignment 5 pinned)

| model | type | checkpoint |
| --- | --- | --- |
| Qwen3.6-35B-A3B | MoE, 3B active (the proposal's model; all main-model results so far) | nvidia/Qwen3.6-35B-A3B-NVFP4@1355db6a052410cfd62085d94b58866fd0f2c3c5 |
| Ornith-1.5-35B-A3B | MoE, 3B active, same architecture; vendor Terminal-Bench 2.1 67.8 vs Qwen3.6-35B-A3B 52.5 | ornith-ai/Ornith-1.5-35B-A3B-NVFP4@94e431d9cc47 |
| Qwen3.8-27B | dense 27B; vendor Terminal-Bench 2.1 73.0; ~2-4x slower per token | nvidia/Qwen3.8-27B-NVFP4@482ca0f38322 |

Larger models do not fit at 4 bits with room for a 64k-token context; Nanbeige4.3-33B was dropped in Assignment 5 for
its KV cache (~48k tokens in all on 32 GB).

## Serving (the same for every candidate)

vLLM 0.31.0 (`vllm/vllm-openai:v0.31.0`, the version used on the course nodes) on the RTX 5090, one model at a time,
`deploy/ca5090/serve.sh`: max-model-len 131072, FP8 KV cache, bf16 mamba state, prefix caching, Qwen reasoning parser
(thinking on, as in the main-model runs) and the qwen3_coder tool parser. Sampling as in every main-model run: T 0.7,
top-p 0.8, seed 1000+rep. BenchAnalyst from the frozen `eval-v1.1` checkout, unchanged.

## Tasks (development data only: nothing held out is used to choose)

`eval/model_choice_suite.sh`, BenchAnalyst only, 3 runs each:

1. Flow: FlowCAP-I HSCT (gating F1, summary error pp).
2. Planted HSCT copy (3 planted problems: flagged and acted on).
3. ELISA: 5 synthetic plates, seeds as `eval/run_elisa.py --plates 5` (median relative error, planted problems flagged).
4. scRNA: CELLxGENE dental pulp, the development set (ARI, named accuracy).
5. IHC: SEA-AD donor H20.33.001, the development donor (NeuN density per layer vs HALO: `eval/score_seaad.py`).

## Decision rule

- A candidate is out if any run fails to finish with its required outputs (the "finishes every time" target), unless the
  failure is infrastructure (server down), which is re-run.
- Otherwise, for each of the 5 tasks, rank the candidates by the task's main metric averaged over 3 runs (flow F1;
  planted: problems flagged; ELISA median error; scRNA ARI; IHC mean absolute log10 error), and pick the best mean rank.
- Ties, or a mean-rank gap under 0.5: the faster candidate (median wall time per run) wins, since a lab machine runs one
  analysis at a time.
- The result, with every number, goes in this file before the main runs start. The chosen model then re-runs the whole
  main suite on ca5090. The Nov 10-19 cluster results stay in the report as an earlier, separate setting (Qwen3.6 on
  SGLang, RTX PRO 4500) and are not mixed with the ca5090 numbers.

## Result (2026-11-19, 19:04-22:45 ET; `eval/results/2026-11-19-modelchoice-ca5090/`)

3 runs per task per model, BenchAnalyst eval-v1.1, development tasks only.

| task | Qwen3.6-35B-A3B | Ornith-1.5-35B-A3B | Qwen3.8-27B (+MTP) |
| --- | --- | --- | --- |
| HSCT gating F1 | 0.946, 0.966, 0.970 (mean 0.961) | 0.965, 0.962, 0.942 (0.956) | 0.957, 0.802, 0.969 (0.909) |
| HSCT summary error (pp) | 0.73, 0.81, 1.02 | 0.88, 0.58, 0.96 | 0.95, 2.65, 0.87 |
| Planted: problems flagged (duplicate, dead PI, swapped names) | 3/3, 3/3, 3/3 | 3/3, 3/3, 3/3 | 3/3, 3/3, 3/3 |
| Planted: duplicate and dead-PI file excluded | 3/3 runs | 3/3 runs | 3/3 runs |
| Planted: F1 / error (pp) on the files kept | 0.69-0.70 / 15.2-15.3 | 0.85-0.86 / 0.74, 10.9, 1.05 | 0.86-0.87 / 0.57-1.37 |
| ELISA median relative error (5 plates) | 2.75% | 2.75% | 2.8% |
| ELISA planted problems flagged | 3/3 | 3/3 | 3/3, but the swapped-standards plate was quantified (91% of samples) instead of refused |
| scRNA dental pulp ARI | 0.726, 0.723, 0.722 (0.724) | 0.778, 0.604, 0.357 (0.580) | 0.890, 0.600, 0.566 (0.685) |
| scRNA named accuracy | 0.19-0.20 | 0.09-0.17 | 0.18-0.19 |
| SEA-AD H20.33.001: required `summary.csv` per layer | **1 of 3** (r1 no layer columns; r3 wrote `per_image_results.csv`) | 3 of 3 | **0 of 3** (no layer columns) |
| SEA-AD mean abs log10 error | 0.53 (r2 only) | 0.64, 0.64, 0.70 | - |
| Median wall time per run (HSCT / scRNA) | 72 s / 164 s | 158 s / 168 s | 323 s / 452 s |

No run of any model ended for an infrastructure reason.

**Decision, by the rule above:** Qwen3.6-35B-A3B and Qwen3.8-27B are out, each having finished SEA-AD runs without the
required per-layer table (2 of 3 and 3 of 3). **Ornith-1.5-35B-A3B is the only candidate with every required output, so
it is the model for the main runs on ca5090.**

What the rule hides, stated so the report does not:
- Without the SEA-AD failures Qwen3.6 would have won on mean rank (best HSCT F1 and scRNA ARI, ELISA tied, planted
  tied) and is twice as fast as Ornith. Its weakness here is following the task's output format, not the analysis.
- Ornith's scRNA ARI varies a lot between runs (0.36-0.78), and its SEA-AD layer-1 density is far from HALO
  (2,297-3,151 vs 54 per mm2; Qwen3.6's one scored run had 1,435).
- Qwen3.8-27B's slowest HSCT run took 20 min (160k completion tokens); on one GPU it is 2-4x slower than the MoE models.

## After the main runs (added 2026-11-21; the choice above stands as made)

The rule picked Ornith on one output-format failure (the SEA-AD per-layer table). The Qwen3.6 ablation arm on the
same GPU then showed, inside BenchAnalyst, about the same analysis quality (scRNA mean ARI 0.525 vs 0.522; HSCT F1
0.97 vs 0.95-0.96; planted set flagged automatically 8/9 vs 5/9 per run; SEA-AD output complete for 6-7 vs 9-10 of 12
donors) at twice the speed, and in the plain sandbox Qwen3.6 finished its runs where Ornith almost never did. The
format failure that decided the choice is now caught by the harness (v1.2 output check, `outputs_check.py`), so a
re-run of this choice under v1.2 would most likely pick Qwen3.6. The report gives both models side by side and does not
pool them.
