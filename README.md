# BenchAnalyst

BenchAnalyst analyses raw wet-lab data on the lab's own machine. A local open-weight model (Qwen, 35B, 4-bit, on one
32 GB GPU) decides which steps to run. It may report only numbers that a tested tool computed and stored, each with an
ID that traces back to its inputs.

- **Assays.** 15 assays, from the raw file to the figure: flow cytometry, ELISA, plate reader, qPCR, western blot,
  DNA gels, immunofluorescence, brightfield IHC, 3-D imaging, calcium imaging, scRNA-seq, bulk RNA-seq, proteomics,
  multiplex immunoassays, and survival or tumour-growth studies.
- **Checks.** A verifier flags data problems and can refuse a sample; the scientist must acknowledge each finding. A
  citation checker rejects any number in the report that was not computed and stored.
- **Replay.** Every analysis is a version with its steps, its methods text and its package lock. `reproduce.py`
  replays it without the model.
- **Not leaving the lab.** Public model endpoints are refused. Free-form code runs only as a sandboxed custom step that
  the scientist reviews first, and its numbers are marked as not validated.

This was a CS 2680 (Harvard, fall 2026) final project.

## Main result

In a pre-registered comparison on fresh public data (round 2, eval-v1.6, 10 CELLxGENE scRNA sets and 12 SEA-AD donors,
3 runs per task), BenchAnalyst beat the same local model in two other harnesses, a plain Python sandbox and Biomni A1:

| Hypothesis | BenchAnalyst | other | Δ [95% CI] | Holm p |
|---|---|---|---|---|
| H1 scRNA ARI vs sandbox | 0.678 | 0.541 | +0.137 [+0.034, +0.236] | 0.010 |
| H2 scRNA ARI vs Biomni | 0.678 | 0.494 | +0.185 [+0.065, +0.333] | 0.006 |
| H3 SEA-AD error vs sandbox | 0.215 | 1.295 | −1.080 [−1.377, −0.770] | 0.001 |
| H4 SEA-AD error vs Biomni | 0.215 | 0.841 | −0.626 [−0.891, −0.377] | 0.001 |

Results that went against it:
- **Round 1** (eval-v1.3.1) did not support the hypotheses.
- **Cell types against Claude Code.** Claude Code on a frontier model led on cell types in all three rounds. Round 3
  (eval-v1.8): 0.477 vs 0.631.
- **Imaging against Claude Code.** On SEA-AD imaging, the local model with tools was non-inferior to Claude Code in
  round 2.

The full record:
- `PROTOCOL.md`: the registered protocol with every amendment.
- `eval/CONFIRMATORY*-RESULTS.md`: each round's results.
- `eval/QWEN4-MATRIX.md`: every analysis type, exploratory.

## Repository layout

| Path | What it holds |
|---|---|
| `benchanalyst/` | The agent, the assay tools, the verifier, the citation checker, the replay and the web app's server |
| `desktop/ui/` | The app's interface (plain HTML, CSS and JS). `desktop/dev/` has demo servers, walk-throughs and the demo-data builders. |
| `baselines/` | The comparison arms: the plain sandbox (`ada_agent.py`), Biomni A1 (`run_biomni.py`) and the Claude Code runner |
| `eval/` | Task builders, scorers, suite scripts, the statistics (`confirmatory_stats.py`), and each round's registration, data and results documents |
| `results/` | The raw measurements behind the poster: per-run and per-task scores and the tests. `results/MANIFEST.md` maps every poster number to its file. |
| `versions/` | The code of each evaluated tag (eval-v1.1, v1.3.1, v1.6, v1.8-rc1, v2.0) |
| `docs/poster/` | The poster and the scripts that draw its figures from `results/` |
| `deploy/` | The model-server scripts (vLLM on a Slurm GPU node) and the client's endpoint settings |
| `tests/` | The test suite, which uses a scripted stand-in for the model |

## Quick start

```sh
uv sync --frozen --all-extras
uv run --frozen python -m pytest -q                                      # no model needed
uv run --frozen python eval/confirmatory_stats.py --from-scores results/2026-12-03-confirmatory-r2/stats/scores.csv
uv run --frozen benchanalyst web                                         # http://127.0.0.1:8765/app/
```

For the model server, one analysis and its replay, re-running the benchmark, and the hardware and software versions,
see [`REPRODUCE.md`](REPRODUCE.md). Known gaps are listed in [`TODO.md`](TODO.md).

## Licence

The code is under the MIT licence (`LICENSE`). The datasets it analyses keep their own licences; each source is
listed in `REPRODUCE.md` and the eval documents.
