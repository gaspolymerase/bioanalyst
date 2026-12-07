# The Qwen4 matrix: every analysis type, one BenchAnalyst version, one local model (exploratory; written 2026-12-06 before any of its runs)

## Why

The scorecard (`docs/poster/fig_scorecard.svg`) mixes BenchAnalyst versions (v1.1 to v1.8) and models (Ornith,
Qwen3.6, Qwen4), and leaves "not run" cells: the plain sandbox and Biomni A1 were never run on the public tasks or
round 3. This matrix reruns, on one model, every analysis type that has Claude Code runs, so each comparison
is the same tasks, the same local model and one BenchAnalyst version. It is exploratory. Every task here has been
seen during development (public tasks, round 3, the eval-v1.1 held-out tasks, round 2's donors), so it is not a
registered test.

## Arms

| Arm | What | Model | Code |
|---|---|---|---|
| BA | BenchAnalyst, batch mode (`benchanalyst analyze`), seeds 1001-1003, temperature 0.7, top_p 0.8, its 45-minute limit | Qwen4-35B-A3B (RadixArk NVFP4 7d83fac3, nightly vLLM 0.35.0rc1.dev271) on one cluster GPU | **eval-v2.0** = main at c6006563 (the final version), frozen checkout `~/Code/cs2680-eval-v2.0` built with `uv sync --frozen --all-extras` |
| SB | the same model in a plain Python sandbox (`baselines/ada_agent.py`), seeds 1001-1003, temperature 0.7, top_p 0.8, 45-minute cap | same server | eval-v1.1 frozen checkout `~/Code/cs2680-eval` (identical `ada_agent.py` to the eval-v1.2 copy used in round 2) |
| BI | Biomni A1 0.0.8 (`baselines/run_biomni.py`; no seed control), 45-minute cap | same server | eval-v1.1 runner, `~/Code/cs2680-scratch/venv-biomni-full` (as in rounds 1-2) |
| CC | Claude Code, headless, plain sandbox | the user's subscription | its existing runs on the same task folders; no new runs |

BenchAnalyst's earlier runs (v1.8 on Qwen4, older rounds) are not reused, so the figure shows one version.

## Tasks (one task set per analysis type that has Claude Code runs; fixed before any run)

Run in this order, 3 runs per task and arm (`eval/qwen4_matrix.py`, `eval/chain_qwen4_matrix.sh`):

1. **Public tasks** (`eval/public_agent_suite2.py`, scorers unchanged): the 14 tasks, each its own analysis type. The
   outer limit is 100 minutes for every arm, as in that suite. CC's runs: `public-agent-v18/runs/cc`.
2. **scRNA-seq:** round 3's 10 CELLxGENE sets (CC: round 3's runs).
3. **Flow cytometry:** the eval-v1.1 HSCT task (CC: `2026-11-27-claude-code-flow`). **ELISA:** the 5 eval-v1.1
   plates (CC: `2026-11-21-claude-code`).
4. **Brightfield IHC (SEA-AD NeuN):** the first 6 of round 2's donors, if time allows (CC: round 2's runs).

No run starts after 22:00 on 2026-12-06, so everything is scored before the poster's 09:00 reprint on 2026-12-07.
Amended at 11:20 on 2026-12-06, at the user's request to complete the cells the cutoff would leave not run.
After the main chain ends, `eval/chain_qwen4_matrix_complete.sh` runs the remaining runs (mainly SEA-AD) with
nothing started after 06:30 on 2026-12-07. It uses GPU job 29963, queued to start when 29811 ends. The 22:00 state
is kept as `long_at_cutoff.csv` (see PROTOCOL.md).

- **Scheduling:** 5 runs at a time, at most 4 of them CPU-heavy (scRNA, SEA-AD, 3-D, calcium). The cap was 2 at
  the first start (01:01). At 01:11 the queue was restarted with 4, because with 2 the SEA-AD set would not finish
  by 22:00. The 5 runs then in progress (about 9 minutes in, unscored) restarted from scratch.
- **Infrastructure failures:** a run that dies on the connection to the model server is set aside and re-run, up to 3
  attempts (rounds 2-3's rule).
- **Pre-flight:** if an arm's first run ends within 60 s without output, that arm is stopped and the log says why.
  That is a plumbing check, not a result.

Dropped (the user's scope, 2026-12-06 ~00:55):
- round S (it keeps its own registration);
- the planted-problem sets;
- rare populations;
- other rounds' scRNA sets.

## Measure: accuracy on one 0-1 scale (1 = matches the reference)

Each run gets one accuracy, so different metrics share an axis:

| Analysis type | Raw value (scorer) | Accuracy |
|---|---|---|
| scRNA-seq | ARI vs the authors' labels | ARI |
| Flow (HSCT) | mean gating F1 vs manual gates | F1 |
| ELISA | median relative error of the concentrations | 1 - e |
| Brightfield IHC | median relative error of NeuN+ density per layer vs HALO (a run missing a layer has no value) | 1 - e |
| qPCR, Yuan | ddCt; reference -0.6848 | 1 - (2^\|ddCt + 0.6848\| - 1) (log2 error) |
| qPCR, Livak | fold change; reference 5.6 | 1 - \|fc - 5.6\| / 5.6 |
| Dose-response (GDSC2) | Pearson r with published log IC50 | r |
| BCA | max relative error vs the author | 1 - e |
| Dual luciferase | constructs within 1% of the published ratio (0 if any compared construct is off by 1% or more) | n / 51 |
| Western blot | median relative error vs Image Studio | 1 - e |
| IF translocation | Z' | 1 - \|Z' - 0.94\| / 0.94 (published 0.94, from other software; a weak reference, stated in the figure) |
| Survival | values matching R | n / 16 |
| Multiplex | fraction of analytes within 20% of xPONENT | as is |
| DNA gel | fraction of bands within 10% of the true size | as is |
| Bulk RNA-seq | genes at FDR 0.1; reference 1,069 (DESeq2 vignette) | 1 - \|n - 1069\| / 1069 |
| Proteomics | worst species median log2 error | 1 - (2^e - 1) |
| 3-D nuclei | F1 at IoU 0.5 | as is |
| Calcium imaging | recall of annotated cells | as is |

- **Clipping:** every accuracy is clipped to [0, 1].
- **Intention to treat:** a run without the scored output gets accuracy 0. `long.csv` holds every attempted run with
  a status:
  - ok: the output was scored, however the run ended (whether it finished is a separate column);
  - failed: no output, ended on its own;
  - timeout: no output, stopped by the cap;
  - infra: set aside, not counted.
- **Per type:** a task's accuracy is the mean of its 3 runs. A type with several tasks (scRNA, ELISA, IHC) takes the
  mean over its tasks.

## Figure (`docs/poster/make_matrix.py`, reads only `long.csv`)

- **Layout:** three panels (BenchAnalyst vs the plain sandbox, vs Biomni A1, vs Claude Code) with one row per
  analysis type, grouped by family:
  - cytometry & omics;
  - plate assays;
  - molecular biology;
  - imaging & in vivo.
- **Bars:** each bar is BenchAnalyst's accuracy minus the other system's, in points. Right means BenchAnalyst is
  better; a bar to the left takes the other system's colour.
- **Ties:** within 2 points is a tie (a hollow grey circle).
- **Header:** each panel's header counts better / tie / worse.
- **Incomplete cells:** a cell where either system has fewer than 3 scored runs is marked with its count (e.g.
  "2/3").
- **Scorecard:** `docs/poster/make_scorecard.py` shows the same means as a table.

## Triage

`eval/results/2026-12-06-qwen4-matrix/triage.csv` gets one row whenever a BenchAnalyst run fails, or scores more than
2 points below the best other system on that task so far. Claude Code's runs always count; the sandbox's and Biomni's
count as they finish. Each row holds the run folder plus the last error or the analysis step that wrote the scored
output. It is for finding where BenchAnalyst loses; the frozen code under test is not changed during the run.

## Amendment 3 (2026-12-06, 15:36): SEA-AD runs once

At the user's request for a shorter run, SEA-AD runs once per donor and arm (rep 1, seed 1001): 18 runs instead of 54.
The other cells keep 3 runs. `eval/trim_seaad.py` holds the running driver to that through its live CPU-heavy cap, then
ends it so the completion chain collects. In the figure, the SEA-AD cells are marked 1/3. The GPU is saturated, so this
is the only way to finish sooner (`eval/QWEN4-MATRIX-NOTES.md`, 14:30).

Outcome: the trim did not take effect (a race in `eval/trim_seaad.py`, since fixed; PROTOCOL.md), so all 54 SEA-AD runs
ran. The matrix finished at 20:08 on 2026-12-06 with every cell at 3 runs, and the figures use all of them.
