# Reproducing BenchAnalyst's results

Four levels, from minutes on a laptop to GPU days:

1. **Install** and run the tests: about 20 minutes, no GPU.
2. **Regenerate** every poster figure and statistic from the bundled measurements (`results/`): a few minutes, no GPU.
3. **Run one analysis** with the model, and replay it without the model: one 32 GB GPU.
4. **Re-run the benchmark** from the public datasets: about 1–2 GPU days per round.

The main result is round 2 of the pre-registered comparison (poster Section 4, `eval/CONFIRMATORY-2-RESULTS.md`).
Every number on the poster is mapped to its file and column in `results/MANIFEST.md`.

## 1. Install and test

You need macOS or Linux, and [uv](https://docs.astral.sh/uv/) (tested with 0.8.14). uv installs Python 3.13 itself.

```sh
uv sync --frozen --all-extras          # the exact environment in uv.lock (sha256 413370588049838b...df737)
uv run --frozen python -m pytest -q    # 945 passed, 2 skipped on the author's laptop (about 15 minutes)
```

- **Pinned packages.** `uv.lock` pins every package, direct and indirect, to the environment the evaluated versions
  ran in (frozen on 2026-12-03). Indirect packages such as numba and pynndescent change scanpy's neighbour graph, and so
  the clusters.
- **Tests and the model.** The tests use a scripted stand-in for the model, so no model server is needed.
- **The app.** `uv run --frozen benchanalyst web` starts the local web app on `http://127.0.0.1:8765/app/`.
  Finished analyses, figures, tracing and gating all work without a model.

## 2. Regenerate the poster's numbers and figures (no GPU)

```sh
# the registered statistics (one-sided exact Wilcoxon on per-task means, Holm over H1-H4, hierarchical bootstrap CIs)
uv run --frozen python eval/confirmatory_stats.py --from-scores results/2026-12-03-confirmatory-r2/stats/scores.csv
uv run --frozen python eval/confirmatory_stats.py --from-scores results/2026-12-04-confirmatory-r3/stats/scores.csv
uv run --frozen python eval/confirmatory_stats.py --from-scores results/2026-11-28-confirmatory/stats/scores.csv

# the figures (SVG, written into docs/poster/)
uv run --frozen python docs/poster/make_figures.py     # fig_latest.svg (Section 5), fig_round2.svg
uv run --frozen python docs/poster/make_matrix.py      # fig_matrix_poster.svg (Section 6), fig_matrix.svg; prints the table
uv run --frozen python docs/poster/make_extra.py       # extra_values.json, fig_extra_model.svg (Qwen4 vs Qwen3.6)
uv run --frozen python docs/poster/make_systems.py     # fig_systems.svg
uv run --frozen python docs/poster/make_scorecard.py   # fig_scorecard.svg
# the blog post's figures (the poster's own, and the labelled main window), into a folder of your choice;
# needs a headless Chromium: uv run --no-project --with playwright playwright install chromium
uv run --no-project --with playwright --with pillow python docs/blog/make_figures.py --out <folder>

# the Seahorse workflow test (poster "Limits"), from each run's tables in results/.../runs/
uv run --frozen python eval/seahorse_workflow.py score
```

**What was checked on 2026-12-07:**
- **Statistics:** `confirmatory_stats.py --from-scores` rewrites `tests.json` for rounds 1–3 and for the three Qwen4
  check rounds. Every value matched the stored file exactly.
- **Figures:** every SVG matched the committed copy, apart from matplotlib's timestamp and its random clip-path ids.
- **Seahorse:** `seahorse_workflow.py score` gave the stored `scores.csv`.

**Options:**
- `BA_RESULTS=<dir>` points the figure scripts at another bundle.
- `MATRIX_LONG` and `EXTRA_Q4` override one input each.

**Rendering the poster** (A0 landscape; it needs Playwright's Chromium):

```sh
uv run --no-project --with playwright --with pillow python docs/poster/build.py
```

**One file is not regenerated here.** `docs/poster/pubfig.png`, the publication-figure example, is drawn by the app
from synthetic demo data: `uv run --frozen python docs/poster/make_pubfig.py`.

## 3. One analysis with the model, and the replay without it

**The model.** Qwen4-35B-A3B, NVFP4 checkpoint `RadixArk/Qwen4-35B-A3B-NVFP4@7d83fac3c8f038eebf69d6373e332853fb5001a7`.
It is served by vLLM nightly `0.35.0rc1.dev271+gd865a269a` on one 32 GB Blackwell GPU (RTX PRO 4500, SM 12.0):

```sh
PYTORCH_ALLOC_CONF=pinned_max_round_threshold_mb:1024 VLLM_API_KEY=<a key you choose> \
vllm serve <checkpoint dir> --served-model-name cs2680-model --host 0.0.0.0 --port 30000 \
  --trust-remote-code --language-model-only \
  --max-model-len 131072 --max-num-seqs 8 --gpu-memory-utilization 0.92 \
  --kv-cache-dtype fp8 --enable-prefix-caching \
  --enable-auto-tool-choice --tool-call-parser qwen4 --reasoning-parser qwen4
```

- **Docs.** `docs/QWEN4-SERVING.md` has the full setup: the venv and FlashInfer kernel scripts, the Slurm job, why
  each flag is there, and the measured memory.
- **Rounds 1–3 used a different model:** Qwen3.6-35B-A3B NVFP4 (`nvidia/Qwen3.6-35B-A3B-NVFP4@1355db6a`) on vLLM
  0.31.0. Its flags are in `deploy/cluster/flags-qwen3.6.txt` and its job script is `deploy/cluster/serve_job.sh`.

**Point BenchAnalyst at any OpenAI-compatible endpoint.** It refuses public endpoints unless you pass `--allow-remote`:

```sh
export BENCHANALYST_BASE_URL=http://127.0.0.1:30000/v1 BENCHANALYST_MODEL=cs2680-model BENCHANALYST_API_KEY=<the key>
uv run --frozen benchanalyst check-endpoint
```

**A first analysis.** `synth-elisa` writes an ELISA plate with known concentrations (`plate.csv`), its layout, the
standards and a sheet (`task.md`), so this needs no download:

```sh
uv run --frozen benchanalyst synth-elisa --out ~/ba-data/elisa --seed 1
uv run --frozen benchanalyst analyze ~/ba-data/elisa --out ~/ba-runs/elisa-r1
```

**Real public data.** The public validation sets are listed in `eval/PUBLIC-VALIDATION.md` and
`eval/PUBLIC-AGENT.md`, with their sources, licences, parameters and published values. For example, the Yuan et al.
2006 qPCR table: ΔΔCt −0.6848. `desktop/dev/make_demo_real.py` turns those downloads into one folder per assay, each
with a sheet and a `SOURCE.md`. It expects the downloads already in place; it fetches only two small R packages
itself.

**The replay.** Every finished analysis folder holds `recipe.json` (its steps) and `reproduce.py`. It also records
its environment: the uv.lock hash, the installed set and the backends. To replay without the model:

```sh
uv run --frozen benchanalyst replay ~/ba-runs/elisa-r1 ~/ba-data/elisa --out ~/ba-runs/elisa-replay
uv run --frozen benchanalyst env --check ~/ba-runs/elisa-r1     # this environment against the run's
```

- The replay recomputes every cited number from the recorded steps.
- It refuses to run when packages that affect the result differ, unless you pass `--allow-env-change`.

## 4. Re-running the benchmark

The registered protocol is in `PROTOCOL.md`: dated amendments, every deviation, and the version-choice rules. Each
round has three files:
- the registration, written before its data were drawn (`eval/CONFIRMATORY.md`, `-2.md`, `-3.md`);
- the drawn data with the exact download and build commands (`eval/CONFIRMATORY-2-DATA.md`, `-3-DATA.md`);
- the results (`eval/CONFIRMATORY-RESULTS.md`, `-2-RESULTS.md`, `-3-RESULTS.md`).

**Data.** All public. By default the scripts read `~/Code/cs2680-scratch/benchanalyst-data`, so put the data there or
link that folder to wherever you keep it.
- **scRNA:** 10 CELLxGENE datasets per round, downloaded by dataset version id from
  `https://datasets.cellxgene.cziscience.com/<id>.h5ad`. The ids and the seeded draw are in the `-DATA.md` files
  (`eval/draw_confirmatory.py scrna --round N`). Build each task with `eval/make_cellxgene_task.py`.
- **SEA-AD NeuN IHC:** 12 donors per round, from the Allen Institute's public bucket
  `sea-ad-quantitative-neuropathology.s3.us-west-2.amazonaws.com/middle-temporal-gyrus`. The HALO quantification
  table is `quant.xlsx` in the SEA-AD release. Build each task with `eval/make_seaad_task.py` (needs openpyxl and
  imagecodecs).
- **Section 6 tasks:** public validation sets (FlowCAP-I, GDSC2, Yuan 2006, Livak 2001, the LI-COR blot, BBBC013,
  BBBC024, Neurofinder, pasilla, the HYE proteomics mix, GelGenie, and others). Their sources, licences and expected
  values are in `eval/PUBLIC-VALIDATION.md` and `eval/PUBLIC-AGENT.md`. `desktop/dev/make_demo_real.py` rebuilds most
  of them.

**Code versions.** Each round ran a tagged version. These tags are commits of the author's development repository,
whose history is not part of this release, so `versions/` holds each tag's code, archived from the git tags (`benchanalyst/`, `baselines/`,
`eval/`, `pyproject.toml`, and `uv.lock` from eval-v1.8-rc1 on). The full commit ids are in `versions/commits.txt`.

| Round | Date | BenchAnalyst | Baselines | Model (local arms) | Result |
|---|---|---|---|---|---|
| 1 | 2026-11-28 | eval-v1.3.1 | SB, CC runners at eval-v1.1; Biomni A1 0.0.8 | Qwen3.6-35B-A3B NVFP4, vLLM 0.31.0 | `eval/CONFIRMATORY-RESULTS.md` (not supported) |
| 2 | 2026-12-02/03 | eval-v1.6 | same | same | `eval/CONFIRMATORY-2-RESULTS.md` (H1–H4 supported) |
| 3 | 2026-12-04 | eval-v1.8-rc1 | CC only | same | `eval/CONFIRMATORY-3-RESULTS.md` (not supported) |
| 4 | 2026-12-14 | BioAnalyst `round4-ba` | CC only, runner at `round4-ba` | Claude Sonnet 5.5 in both arms (claude CLI 2.1.339) | `eval/CONFIRMATORY-4-RESULTS.md` (not supported) |
| Section 6 | 2026-12-06 | eval-v2.0 | SB eval-v1.1, Biomni 0.0.8 (CC imported) | Qwen4-35B-A3B NVFP4, vLLM 0.35.0rc1 nightly | `eval/QWEN4-MATRIX.md` (exploratory) |

Rounds 1 and 2 predate `uv.lock`, which was added on 2026-12-03. It was frozen from the environment those versions
ran in, so use it with them.

**Commands.** These are the suite scripts the result documents name:

```sh
# BenchAnalyst on the held-out sets, and the sandbox baseline
eval/heldout_v12_suite.sh
eval/biomni_suite_full.sh
eval/claude_code_suite.sh       # needs a Claude Code login
# then the registered analysis over the run folders (the -DATA.md files list SCRNA and DONORS for each round)
uv run --frozen python eval/confirmatory_stats.py --arm BA=<dir>:agent --arm SB=<dir>:sandbox --arm BI=<dir>:biomni \
    --arm CC=<dir>:claude --scrna <comma list> --donors <comma list> --out <dir>/stats
# Section 6 (every analysis type)
uv run --frozen python eval/qwen4_matrix.py      # see its docstring and eval/QWEN4-MATRIX.md
```

**The flow baseline (FlowCAP-I HSCT).** The systems are scored with `baselines/score.py`: summary error in
percentage points against the FlowCAP expert labels, and gating F1.
- **By-hand baseline** (the proposal's timed by-hand workflow, in the blog post's goals section): the author's own
  analysis of the same task in a GUI program, in `results/2026-12-08-byhand/` (11 minutes, 3.4 points summary error).
  `eval/score_byhand.py` scores it the same way, reading the labels from a path given on the command line:
  `uv run --frozen python eval/score_byhand.py --dir results/2026-12-08-byhand --labels <hsct_labels.csv> --fcs <task_hsct folder>`

**GPU time, one GPU at 3 runs per task per arm.**
- Round 2's three local arms: about 13.5 h (2026-12-02 16:13 to 2026-12-03 05:40).
- Round 3's BenchAnalyst arm: about 2.2 h.
- Section 6: about 19 h, at 5 runs at a time.
- Claude Code runs on the vendor's servers.
- Expect the per-run numbers to vary between sampled runs: that is why each task has 3 runs and the tests use task
  means.

## 5. Hardware and software used

| | |
|---|---|
| Model server | One NVIDIA RTX PRO 4500 Blackwell (32 GB, SM 12.0) on the course cluster's `gpu-g7-reserved` Slurm partition (the Qwen4 job: 8 CPU cores, 30 GB host memory); driver 580.126.20 |
| Serving | vLLM 0.31.0 (Qwen3.6, rounds 1–3); vLLM nightly 0.35.0rc1.dev271+gd865a269a with torch 2.14.0+cu132, transformers 5.25.1 and FlashInfer 0.7.6.post1 (Qwen4); Python 3.12.14 on the server |
| Models | `nvidia/Qwen3.6-35B-A3B-NVFP4@1355db6a`; `RadixArk/Qwen4-35B-A3B-NVFP4@7d83fac3`. Sampling: temperature 0.7, top_p 0.8, presence penalty 0.0; each run's settings are in its `meta.json` |
| Agent and tools | Mac Studio (Mac14,13), Apple M2 Max, 64 GB, macOS 27; Python 3.13.7; the packages in `uv.lock` |
| Baselines | Biomni A1 0.0.8 on the same local model; Claude Code 2.1.331 with `claude-opus-5-5` |
| Earlier development | An RTX 5090 (32 GB) workstation, used before 2026-11-24. Its numbers are reported separately in `PROTOCOL.md` and are not used on the poster. |
