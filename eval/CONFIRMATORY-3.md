# Confirmatory comparison, round 3: BenchAnalyst vs Claude Code on scRNA annotation (registered 2026-12-04, before any round-3 data are drawn)

## Why

- **Round 2** (`eval/CONFIRMATORY-2-RESULTS.md`): BenchAnalyst (eval-v1.6) beat the same-model sandbox and Biomni on both assays, and had a lower SEA-AD error than Claude Code (CC). CC still led on scRNA cell-type annotation: ARI 0.746 vs 0.678, and BA was not non-inferior.
- **The scRNA changes since** (`eval/SCRNA-DIAGNOSIS-3.md`, eval-v1.7-rc1) are lineage vetoes, subtype refinement, CellTypist as evidence and tissue-aware QC. With the real model on round 1's five hardest sets (development data) they gave ARI 0.495, against v1.6's 0.438 and CC's 0.459 on the same sets (`eval/results/2026-12-04-v1.7-devcheck/`).
- That is development data. A claim that BenchAnalyst beats CC on scRNA needs fresh data, so this round tests exactly that, with one hypothesis.

## Arms

| Arm | What | Model | Code |
|---|---|---|---|
| BA | BenchAnalyst, batch mode | Qwen3.6-35B-A3B NVFP4 (cluster, vLLM 0.31.0, `flags-qwen3.6.txt`), temperature 0.7, top_p 0.8, seeds 1001-1003, 45-minute limit | the version chosen by the rule below, named in `PROTOCOL.md` and tagged before the draw; its environment built with `uv sync --frozen --all-extras` from its own `uv.lock` |
| CC | Claude Code, headless, plain sandbox (`baselines/run_claude_code.sh`, eval-v1.1 runner), run outside any repository | the user's Claude Code subscription | eval-v1.1 runner |

- The sandbox and Biomni arms are not repeated: round 2 settled them.
- CC runs sequentially on the laptop. A run stopped by the subscription's usage limit is an infrastructure failure. The suite's `limited` check detects it (fixed 2026-12-03: wording and HTTP 429), and the run is re-run; such runs are kept under `infra_failed_limit/`.

## Tasks (drawn after this file and the version are committed)

**scRNA, 10 new CELLxGENE datasets, by this rule** (`eval/draw_confirmatory.py --round 3`, which implements this text):
- Homo sapiens.
- Every assay is 10x 3' or 10x 5'.
- 3,000 to 40,000 cells.
- At least 3 donors.
- 8 to 30 author `cell_type`s.
- At most one dataset per collection: the one with the most types, then more donors, then the lower dataset id.

**Excluded:**
- every collection used so far: the 14 earlier sets, the development set, round 1's 10 and round 2's 10;
- every dataset whose collection's publication DOI is a training source of a CellTypist model BenchAnalyst may load (`benchanalyst/assays/celltypist_models.json` at the chosen version);
- every dataset whose collection's publication matches, by first author and year, a training study there whose DOI is not resolved. The match list is written out and committed before the draw.

**The draw:** 10 datasets with `numpy.random.default_rng(20261204)`, without replacement, from the passing list sorted by dataset id.

**Building:** with the frozen eval-v1.1 builder. Truth is the author `cell_type`, never looked at before scoring.

**Runs:** 3 per task per arm, 30 per arm.

A count on 2026-12-04, from the index's metadata only, found about 50 passing collections before the round-2 and CellTypist exclusions. Enough remains for a later round.

## Hypothesis and analysis

**H5:** BA's scRNA ARI is higher than CC's.

- **Test:** one-sided exact Wilcoxon signed-rank on per-task mean ARI over the 10 sets, alpha 0.05, a single hypothesis.
- **Estimate:** the difference with a hierarchical bootstrap 95% CI.
- **Sensitivity analyses:** paired t, and a mixed model with task as a random effect.
- **Secondary, uncorrected:** completion and run-to-run SD.
- **Script:** `eval/confirmatory_stats.py`, unchanged, with CC passed as the comparison arm in the place of SB:

      --arm BA=...:agent --arm SB=<cc>:claude

  Its primary scRNA row is then the one-sided BA > comparison test. With no SEA-AD rows, Holm over one test leaves p unchanged.
- **ARI:** as scored by `eval/score_annotation.py` (cells the run kept).

## Choosing the BenchAnalyst version (rule fixed now)

- **Candidates** are versions tagged `eval-v1.x-rc*` before the draw: eval-v1.7-rc1, and any later candidate built on development data.
- **Development check for each candidate,** with the real model: the 20 seen sets (round 1's 10 and round 2's 10), 3 runs each, with the same suite, seeds and limit, scored with `eval/score_annotation.py`.
- **BA** is the candidate with the highest mean ARI over those 20 sets. Ties go to the earlier tag. It is named in `PROTOCOL.md` with every candidate's numbers, and frozen, before the draw.
- **CC's existing runs** on the same 20 sets (rounds 1 and 2, 3 runs each) are reported beside them as a reference. They do not enter the choice.
- **No code change after the draw.**

## Order

1. This file committed (before any refinement is measured against it and before the draw).
2. Development work and checks on development data only (rounds 1 and 2, the development sets). Every candidate is tagged and logged.
3. The version chosen by the rule, logged and tagged.
4. Draw and build the round-3 tasks; the exclusion lists are committed first.
5. Runs: BA on one cluster GPU; CC on the laptop.
6. Analysis with the unchanged script. The results are written up whatever they show, with every deviation in `PROTOCOL.md`.

- **If H5 is not supported:** a round 4 may be registered later with a new seed, drawing from the remaining pool. Every round is reported, and none is dropped.
- **Target:** the draw by 2026-12-05 and results that day for the 2026-12-07 poster. If they are not ready, they go into the 2026-12-08 write-up.
