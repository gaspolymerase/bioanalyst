# BioAnalyst

BioAnalyst analyses a lab's raw data on the lab's own machine, and is part of the
[BioManager](https://github.com/gaspolymerase/biomanager) family: BioManager keeps the lab's animals, experiments and
notebook; BioAnalyst works out what the data say and sends the report back. A model decides which steps to run: by
default a local open-weight model (Qwen, 35B, 4-bit, on one 32 GB GPU), or, if the scientist chooses it in Settings,
Claude Code or Codex on this computer with their own sign-in. Whichever runs it, it may report only numbers that a
tested tool computed and stored, each with an ID that traces back to its inputs. Its page on the web is to be
[biomanager.org/bioanalyst](https://biomanager.org/bioanalyst), beside BioManager's.

- **From BioManager.** Connect to your lab's BioManager (Settings › BioManager: its address, then **Sign in with
  BioManager** and allow BioAnalyst there; or paste a token made in BioManager under Settings › AI assistant & tokens). The BioManager page lists the experiments you may see; **Analyse
  here** brings one in with its readings as measured, its animals and groups, and a sheet describing it. When the
  report is ready, **Send to BioManager** proposes it as a notebook page, which waits there until its owner approves it.
- **Assays.** 15 assays, from the raw file to the figure: flow cytometry, ELISA, plate reader, qPCR, western blot,
  DNA gels, immunofluorescence, brightfield IHC, 3-D imaging, calcium imaging, scRNA-seq, bulk RNA-seq, proteomics,
  multiplex immunoassays, and survival or tumour-growth studies.
- **By hand, without the AI.** Every step can be done or corrected by a person, on the Analysis screen:
  - flow: the **gate workbench**, with the gate large and every sample beside it with its %, the gate's cells on
    other channels, and new gates drawn as rectangles, polygons, ellipses, quadrants or ranges;
  - qPCR: the **well table**, where each well's sample, target, task, quantity and Ct are edited or the well left out,
    as a table or the plate, with paste from Excel and the noisiest replicate flagged;
  - single cell: the **notebook**, the analysis as Python cells (CodeMirror, a kernel that keeps its variables)
    to edit and run, saved as a Jupyter notebook, whose labels can go back to the analysis;
  - any assay: a **custom step** written in a code editor and tried in the sandbox before it is kept, or the AI's
    custom step edited into a new version.

  Each tool shows the effect from a dry run before anything is applied, and records the change as a step argument
  so a redo and `reproduce.py` carry it.
- **Your files, where they are.** Drop files or folders anywhere on the window: in a project folder they are analysed
  in place; loose ones (Desktop, Downloads, an instrument's export) can be put into the right experiment folder,
  copied and checked by hash first, with Undo. Network drives (SMB, AFP, NFS) are mounted from Settings › Storage
  and servers and come back at start; files a cloud drive keeps online only are named before an analysis would
  stall on them. ⌘K finds any project, analysis, experiment or sample.
- **A lab server or cluster.** Settings › Storage and servers keeps the lab's machines (your own SSH keys and
  config): borrow one's model server through a tunnel, or run the analyses themselves there. Files on a share both
  machines mount are read in place; others are sent over the same SSH connection. On a cluster's login node the
  heaviest steps (large scRNA-seq processing, Cellpose and StarDist) go to compute nodes as Slurm jobs, and the
  methods and `environment.json` say which job and node computed them.
- **Checks.** A verifier flags data problems and can refuse a sample; the scientist must acknowledge each finding. A
  citation checker rejects any number in the report that was not computed and stored.
- **Replay.** Every analysis is a version with its steps, its methods text and its package lock. `reproduce.py`
  replays it without the model.
- **Not leaving the lab.** With the local model (the default), lab data stay on this computer or the lab's own
  machines: public model endpoints are refused, and a lab server or cluster is one you reach with your own SSH
  account (each analysis records the machine it ran on). Choosing Claude Code or Codex sends the analysis to Anthropic or OpenAI, and the
  app says so beside the choice. The CLI then runs with no tools of its own (no shell, no files), only BioAnalyst's,
  which it calls over a local MCP server that lets the analysis's own loop run each one. That driver, and what the AI
  window draws, are shared with BioManager (its `packages/biofamily-ai`, here the git submodule `vendor/biomanager`). It talks only to your own BioManager, and sends it a report only when you press Send; the token stays on this computer, readable by you only. Free-form code runs only as
  a sandboxed custom step that the scientist reviews first, and its numbers are marked as not validated.
- **One look.** The interface wears BioManager's design: its teal over Apple's system greys, Geist, a glass sidebar
  over a softly tinted wallpaper, capsule buttons, light and dark (`desktop/ui/tokens.css`, the only place colours, type sizes and corners are defined; `tests/test_design.py` keeps it so).

## Where it comes from

BioAnalyst is a fork of [BenchAnalyst](https://github.com/gaspolymerase/benchanalyst), a CS 2680 (Harvard,
fall 2026) final project, with its full history. The evaluation below, the registered protocol and the results bundle
are BenchAnalyst's, measured on the evaluated tags (`versions/`); the fork changes the interface and adds the
BioManager connection, not the analysis tools. Round 4 is BioAnalyst's own, at the tag `round4-ba`. The Python package is still `benchanalyst`, and each experiment's
results still go in a `BenchAnalyst/` folder beside its data.

## BenchAnalyst's main result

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
- **Cell types against Claude Code.** Claude Code led on cell types in all four rounds:
  - **Round 3** (eval-v1.8, the local model against Claude Code on Opus 5.5): 0.477 vs 0.631.
  - **Round 4** (BioAnalyst at `round4-ba`, Claude Sonnet 5.5 in both arms): 0.615 vs 0.658, −0.043
    [−0.108, +0.016], one-sided Wilcoxon p 0.884. With the same model, BioAnalyst was not better, and
    non-inferiority (margin 0.10) was not shown.
- **Imaging against Claude Code.** On SEA-AD imaging, the local model with tools was non-inferior to Claude Code in
  round 2.

The full record:
- `PROTOCOL.md`: the registered protocol with every amendment.
- `eval/CONFIRMATORY*-RESULTS.md`: each round's results.
- `eval/QWEN4-MATRIX.md`: every analysis type, exploratory.

## Repository layout

| Path | What it holds |
|---|---|
| `benchanalyst/` | The agent, the assay tools, the verifier, the citation checker, the replay and the web app's server; `biomanager.py` and `web_biomanager.py` talk to BioManager |
| `desktop/ui/` | The app's interface (plain HTML, CSS and JS). `desktop/dev/` has demo servers, walk-throughs and the demo-data builders. |
| `baselines/` | The comparison arms: the plain sandbox (`ada_agent.py`), Biomni A1 (`run_biomni.py`) and the Claude Code runner |
| `eval/` | Task builders, scorers, suite scripts, the statistics (`confirmatory_stats.py`), and each round's registration, data and results documents |
| `results/` | The raw measurements behind the poster: per-run and per-task scores and the tests. `results/MANIFEST.md` maps every poster number to its file. |
| `versions/` | The code of each evaluated tag (eval-v1.1, v1.3.1, v1.6, v1.8-rc1, v2.0) |
| `docs/poster/` | The poster and the scripts that draw its figures from `results/` |
| `deploy/` | The model-server scripts (vLLM on a Slurm GPU node) and the client's endpoint settings |
| `tests/` | The test suite, which uses a scripted stand-in for the model |

## Install

**The app (macOS, Apple silicon).** [Download BioAnalyst](https://github.com/gaspolymerase/bioanalyst/releases/latest/download/BioAnalyst-macOS-AppleSilicon.dmg)
(about 27 MB), open it and drag BioAnalyst to Applications. The app
is not yet signed by Apple, so the first open is refused: open System Settings › Privacy & Security, press
**Open Anyway** beside BioAnalyst, and confirm. The first start then downloads Python and the analysis tools, about
1 GB, which takes a few minutes and needs the internet once; later starts take seconds and work offline. Everything
it installs is in `~/.bioanalyst` (the environment, `venv/`; Python, `python/`) and uv's cache in
`~/Library/Caches/org.biomanager.bioanalyst`. Installing a newer version brings the environment up to date on its
first start, downloading only what changed. It analyses with a local model (an open-weight model on one 32 GB GPU, on this computer or the lab's) or with
Claude Code or Codex signed in on this computer. The installer is built with `desktop/package.sh`
([`desktop/README.md`](desktop/README.md)).

**From this repository.** Clone it with `git clone --recurse-submodules` (or run `git submodule update --init` in a
clone): `vendor/biomanager` holds the AI shared with BioManager, which Claude Code, Codex and the AI window use; the
local model does not need it. The Python environment holds the analysis tools (`uv sync --frozen --all-extras`), and the
desktop app (`desktop/`, Tauri) starts and supervises the analysis server; building it and where it looks for the
environment are in [`desktop/README.md`](desktop/README.md). Without the app, `bioanalyst web` serves the same
interface in a browser. What changed in each version is in [`CHANGELOG.md`](CHANGELOG.md).

## Quick start

```sh
git submodule update --init                                              # the AI shared with BioManager
uv sync --frozen --all-extras
uv run --frozen python -m pytest -q                                      # no model needed
uv run --frozen python eval/confirmatory_stats.py --from-scores results/2026-12-03-confirmatory-r2/stats/scores.csv
uv run --frozen bioanalyst web                                   # http://127.0.0.1:8765/app/ (data in ~/.bioanalyst)
```

For the model server, one analysis and its replay, re-running the benchmark, and the hardware and software versions,
see [`REPRODUCE.md`](REPRODUCE.md). Known gaps are listed in [`TODO.md`](TODO.md).

## Licence

The code is under the MIT licence (`LICENSE`). The datasets it analyses keep their own licences; each source is
listed in `REPRODUCE.md` and the eval documents.
