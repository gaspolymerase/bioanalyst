# BenchAnalyst

What is not done yet, as a to-do list for whoever picks it up: [`TODO.md`](TODO.md).

Raw wet-lab data analysis on the lab's own machine (CS2680 final project; proposal in
`proposal.pdf`). A local model decides what to run. The assay modules compute every number
and store it with an ID. The verifier flags data problems and can refuse. The report may only
cite stored numbers.

Status, 2026-11-03: the system is built (everything in the 75% and 100% goals except the
evaluations), and tested (51 tests, scripted stand-in for the model) and has run on a real local model
(see "First real-model results").

## What is built

| Part | Path | What it does |
| --- | --- | --- |
| Artifact store | `benchanalyst/artifacts.py` | Every number, table and figure gets a stable ID (`flow/subject_05/donor/pct_of_parent`) and provenance |
| Flow | `assays/flow.py`, `assays/density.py` | FCS QC (duplicates, dead/saturated channels, unusual files), panel-vs-file stain check, density peaks/valleys/tails as numbers, threshold gates (number, per-sample, `auto` valley), GMM clusters, metrics, per-event labels |
| ELISA | `assays/elisa.py` | Plate and plate-map parsing, 4PL fit, quantifiable range from recovery and the precision profile, `<LLOQ`/`>ULOQ` instead of extrapolation |
| scRNA-seq | `assays/scrna.py`, `tools_scrna.py` | h5ad/10x/loom loading with raw-count checks, per-sample QC, filtering, clustering, markers, annotation with confidence, pseudobulk DE (moderated t, limma-trend style), composition; cells are never replicates |
| IHC | `assays/ihc.py`, `tools_ihc.py` | H-DAB deconvolution, image QC (blur, saturation, no tissue, duplicates), watershed nuclei (Cellpose/StarDist optional), positive cells, stained area, densities only with a pixel size, per-sample summaries |
| Study | `tools_study.py`, `stats.py` | Sample conditions from the sheet; `ask_user` instead of guessing; group tests fixed by design (Welch t, ANOVA + Tukey, paired t, mixed model) with effect sizes and CIs; fewer than 3 replicates blocks |
| Verifier | `verifier.py`, `critic.py` | Rule checks over the whole session (thresholds inside a population, gates on dead channels, files the sheet names but are missing, ...); findings must be acknowledged; samples can be excluded (refusal); one LLM-critic round on the report |
| Citations | `report.py` | Report numbers are `[[artifact_id]]`; hand-written numbers that match no stored value are rejected; the harness writes the data-quality section |
| Agent | `agent.py`, `tools.py` | madsLoop-style loop over 40 tools, no code execution; refuses non-local endpoints and port 30000 (A4) |
| Knowledge base | `kb.py`, `ontology.py` | SQLite per lab: results with conditions and provenance, names matched to gene symbols, Cell Ontology and UBERON IDs, flow phenotypes rebuilt from the gates, cross-experiment conflict detection |
| Lab chat | `chat.py` | Answers from the knowledge base only; every number must cite a `[[kb:...]]` result it looked up |
| Web UI | `web.py` | `benchanalyst web`: localhost only; upload, live steps, answer the agent's questions, report and figures, per-run and lab chat, conflicts |
| Export | `tools.py` | `reproduce.py` + `recipe.json` replay flow, ELISA, scRNA and IHC without the model (tested: identical numbers) |
| Synthetic data | `synth_elisa.py`, `synth_scrna.py`, `synth_ihc.py`, `synth_flow.py` | Known-truth data and planted problems for each assay |
| No-model pipelines | `pipelines.py` | Valley thresholds on every channel (flow); the ELISA module alone |
| Evaluation | `eval/` | `run_flowcap.py`, `run_elisa.py`, `rule_policy_hsct.py`, dated `results/` |
| ca5090 runner | `deploy/` | See "Running on ca5090 without touching A4" |

## Working with a lab's data (added 2026-11-21, after the evaluation runs)

These parts are in the main code, not in the frozen `eval-v1.1` checkout the evaluation runs from, so they do not
change any reported result.

| Part | Path | What it does |
| --- | --- | --- |
| Data library | `library.py` | Registers the folders a lab already uses (this computer, a mounted server/NAS share, a Dropbox/OneDrive/Google Drive/Box folder); finds experiments in place without copying; keeps each experiment's analyses, log, settings and methods in a `BenchAnalyst/` folder next to its data (in `<home>/experiments/` when the share is read-only) |
| Review checkpoints | `tools_review.py` | In the app the agent stops after gating (`review_gates`: a density plot per gate, thresholds per sample, rename) and after annotation (`review_labels`: rename or merge cell types). The harness applies the scientist's changes by replaying the recorded steps, so populations inside a changed gate are recomputed. Never offered in batch runs |
| Questions | `tools_study.ask_user` | Unchanged; now logged, and can be turned off per experiment |
| Settings | `settings.py` | Documented, adjustable parameters per assay (scRNA QC and clustering, IHC pixel size and segmentation, flow cofactor, ELISA units/dilution, agent limits) at lab, experiment and run level; a value the user sets is put into the tool call whatever the model asked, and the report says so |
| Workflows | `workflows.py` | Save a finished analysis as a workflow (steps, settings, thresholds, sheet template); apply it to new data guided by the agent, or (flow) replay it with no model, each threshold fixed or re-found per sample |
| Workflow packages | `workflow_pkg.py`, `web_gallery.py`, `desktop/ui/gallery.js` | A workflow as one `.bawf` file (zip: manifest with ops, pinned settings, author, license, sha256 per file and validation records; the sanitized workflow; figure page; thumbnail). Export removes the run's folder and ids, the history, local paths and the run's sample names (placeholders; the mapping stays local) and previews what is shared and removed; import checks sizes, hashes, schema, format version and tool operations, warns about text aimed at the agent, lists custom code (never approved by importing), saves under a new name flagged for review, and the first run shows the steps. A Community gallery reads folders and, on request, index URLs (time and size limits); `gallery/` holds four examples (`desktop/dev/gallery_examples.py`) |
| Experiment log | `explog.py` | Append-only `log.jsonl` + `LOG.md` per experiment: data, notes, analyses (model, version, outputs), questions and answers, review decisions, settings, workflows |
| Methods | `methods.py` | A methods section and software references written from the recorded steps, settings, review decisions and installed versions (no model writes it), in each run's Methods tab and `METHODS.md` |
| Output check | `outputs_check.py` | Before `finish` is accepted, the files and columns the sheet asks for must exist (the model-choice runs showed two models finishing SEA-AD without the per-layer table) |

| Interactive gates | `tools_review.py`, `desktop/ui` | The gate review shows each gate's per-sample density with draggable cut lines and live % of parent |
| scRNA working board | `scrnaboard.py`, `desktop/ui/scrnaboard.js` | A finished scRNA analysis as a board: UMAP coloured by type, cluster, sample, condition, QC metric or any gene; dot plot of chosen genes; resolution / neighbours / PCs with a live preview of the clusters and proposed labels; labels renamed or merged; QC thresholds with cells kept; Apply makes a new version without the model |
| Public data | `connectors/`, `web_public.py`, `desktop/ui/public.js` | Search papers and public datasets (Europe PMC, PubMed, Crossref, bioRxiv, GEO, CELLxGENE, ArrayExpress, BioImage Archive, ENA, PRIDE, Expression Atlas, HCA, Zenodo, Figshare, IDR, ImmPort) and fetch a dataset into the library with SOURCE.json provenance; only search words and accessions are sent; `benchanalyst db ...` |
| Reproduce a paper | `reproduce.py`, `paper_methods.py` | From a DOI: the methods' scRNA parameters with their sentences, the data the paper points to, a run with those parameters (no model, or the agent), and a comparison with the paper (parameters, the authors' cell types, reported counts); `benchanalyst reproduce DOI` |
| New versions | `revise.py` | On a finished analysis: move thresholds (the agent's recorded steps re-run with them, no model) or ask the agent for a change in words; versions are linked, none is overwritten |
| Final figures | `figures.py` | Publication panels drawn from stored results (gating strategy, standard curves, dose-response fits, composition, results by group with the stored test), a legend each, SVG/PDF/PNG, editable style (colors, error bars, order, labels, panels) |
| qPCR | `assays/qpcr.py`, `tools_qpcr.py` | QuantStudio/ABI/Bio-Rad exports, replicate SD, standard-curve efficiency, NTC contamination (blocks), reference-gene stability, ΔΔCt (Livak) or Pfaffl, group statistics on ΔCt |
| Plate reader | `assays/platereader.py`, `tools_platereader.py` | Viability dose-response (IC50 with CI, never extrapolated outside the doses), BCA/Bradford, dual-luciferase; Z', CV, edge-effect and saturation checks |
| Western blot | `assays/westernblot.py`, `tools_westernblot.py` | Lanes, bands (row, position or ladder MW), per-lane background, saturated bands refused, loading-control normalization, blots as replicates |
| Fluorescence | `assays/ihc.py`, `assays/ihc_fluor.py` | Multichannel IF (OME, per-channel files, 12-bit), per-cell intensities, marker combinations, Pearson/Manders with Costes thresholds, saturation/bleed-through/vignetting checks |

Each new assay has a synthetic data generator with known truth and planted problems (`synth_qpcr.py`,
`synth_platereader.py`, `synth_westernblot.py`, `synth_if.py`), its own tests, settings, a methods paragraph and
figure panels. None of them has been run with a real model yet.

Tests: `tests/test_lab.py`, `tests/test_qpcr.py`, `tests/test_platereader.py`, `tests/test_westernblot.py`, `tests/test_if.py`. The interface (desktop app and `benchanalyst web` at `/app/`) has Data library and
Workflows in the sidebar, an experiment page (files, sheet, start an analysis, analyses, log, settings), the review
card in the run view, a Methods tab, Save as workflow, and lab defaults under Settings. `desktop/dev/lab_screens.py`
drives all of it in a browser against `desktop/dev/demo_server.py` (screenshots 13-20 in `desktop/screenshots/`).

## Custom analysis steps (added 2026-12-02)

A fallback for data no built-in tool covers (the evaluation showed the same model doing much worse in plain Python
than with the vetted tools: flow F1 0.48-0.71 against about 0.96). `custom_step(name, purpose, code, inputs)` runs a
short Python function body in a sandbox; what it puts in `results` (numbers, small tables, figures, texts) becomes
artifacts `custom/<name>/<key>` whose provenance holds the code, its sha256, the inputs' sha256, the package versions,
the wall time and the end of its output. A report citing them gets their values tagged † and a "Custom steps (not
validated)" section, and the finding `custom.not_validated` must be acknowledged.

| Part | Path | What it does |
| --- | --- | --- |
| Tool and policy | `custom_step.py`, `tools_custom.py` | Lab setting `agent.custom_steps` off / ask (default) / on: off is not offered; ask stops an interactive run at a review card before the first run of each step's code (Accept, Revise with words for the agent, Reject), and a batch run raises `custom.unreviewed`; recipe, reproduce.py and workflows keep the code |
| Sandbox | `custom_runner.py` | One process per run: the venv Python with `-I -B`, an environment built from nothing (no keys or tokens), inputs copied read-only, a fresh output folder, wall-clock limit (60 s, `agent.custom_step_timeout_s`), file-size and output caps, an audit hook; on macOS a `sandbox-exec` profile as well |
| Routes, UI | `web_custom.py`, `desktop/ui/customstep.js` | The review card, the "custom" badge and code view in the Analysis stage, approvals of a workflow's custom code for replay (`<home>/custom_approvals.json`, by sha256) |
| Demo | `synth_seahorse.py`, `tests/custom_scripts.py` | A Seahorse XF Mito Stress Test (no tool reads it) with one well that does not respond to FCCP |

What the sandbox guarantees, and what not (the full statement is the docstring of `custom_step.py`):
- Always: a separate process, no inherited environment, read-only input copies, the time and size limits, results
  checked again by the parent before anything is stored, and an audit hook that refuses sockets and HTTP, subprocess /
  `os.system` / exec / spawn / fork, ctypes from the step's code and native libraries from outside the Python install,
  writes outside the output folder, and reads outside the inputs, the output folder and the Python trees, each with a
  sentence the model reads. A static check refuses forbidden imports before running.
- On macOS, when `sandbox-exec` works (probed; otherwise it falls back and says so): the kernel denies all network,
  writes outside the output folder, reads under the home folder and `/Volumes` except the Python install, executing
  programs, and mapping native code from writable folders. Each layer is tested on its own (`tests/test_custom_step.py`).
- Not guaranteed: the audit hook is a tripwire, not a boundary against code written to defeat it (numpy can read and
  write raw memory); without `sandbox-exec` it is the only layer for network and files. Reads outside the home folder
  are refused by the hook only. Memory is not limited. And a contained step is not a validated one.

## Use

```sh
cd project
uv sync --frozen --all-extras         # exactly the locked versions (uv.lock), every extra; or deploy/setup_env.sh
.venv/bin/python -m pytest -q
.venv/bin/benchanalyst env            # the environment: Python, uv.lock sha256, matches the lock?, backends

# the agent, against a local OpenAI-compatible server (SGLang/vLLM/Ollama) on port 31800
.venv/bin/benchanalyst check-endpoint --base-url http://127.0.0.1:31800/v1 --model MODEL
.venv/bin/benchanalyst analyze DATA_DIR --out RUN_DIR --base-url http://127.0.0.1:31800/v1 --model MODEL
.venv/bin/benchanalyst web                      # http://127.0.0.1:8765
.venv/bin/benchanalyst kb ingest RUN_DIR ...    # file finished runs in ~/.benchanalyst/lab.db
.venv/bin/benchanalyst replay RUN_DIR DATA_DIR --out NEW_DIR [--allow-env-change]
.venv/bin/benchanalyst env --check RUN_DIR      # compare this environment with the one RUN_DIR ran in
```

For an environment outside the repository (the desktop app's `~/.benchanalyst/venv`):

```sh
UV_PROJECT_ENVIRONMENT=~/.benchanalyst/venv uv sync --frozen --all-extras --project project
```

`uv sync` is exact: it removes packages the requested extras do not list, so add one extra with
`uv sync --frozen --inexact --extra leiden`, never a bare `--extra`.

A run directory holds `report.md`, the requested CSVs, `artifacts.json` and `artifacts/`,
`findings.json`, `recipe.json`, `reproduce.py`, `sheet.md`, `critic.json`, `trajectory.jsonl`,
`meta.json` and `environment.json`.

### The environment each analysis ran in

`environment.json` records Python and the platform, the BenchAnalyst commit, the sha256 of the `uv.lock` in use and
whether the installed packages match it (with the mismatches), a sha256 over the installed `name==version` list (and
the list), the versions of the packages the run's tools used, and the backends it chose: Leiden or the Louvain
fallback for scRNA clustering, Cellpose or StarDist for segmentation, the CellTypist models it loaded (name, version,
source, sha256). `meta.json` keeps the short form. The app keeps one copy of each distinct lock under
`~/.benchanalyst/environments/<sha256>/`, and the record carries the command that rebuilds the environment:
`UV_PROJECT_ENVIRONMENT=<dir> uv sync --frozen --all-extras --project ~/.benchanalyst/environments/<sha256>`, with the
commit to check out. The methods text takes its software versions from this record, never from the live environment
(older runs say their versions are the ones installed when the text was written).

Every replay (`reproduce.py`, Adjust and new gates, workflow replays, custom steps) compares the environment first. A
package the run's tools used at another version, another clustering backend, or a missing or different CellTypist model
can change the numbers: the app asks before replaying (`reproduce.py` needs `--allow-env-change`), and the new version
records both environments. A backend the run used that is missing here (Leiden, Cellpose, StarDist) is refused with the
install command rather than replaced silently. Other differences are reported only. New analyses do not fall back
silently either: a backend pinned in the settings (`scrna.clustering`, `ihc.segment_method`) or by a workflow that is
missing here is asked about in the app and stops a batch run.

## Running on ca5090 without touching A4

`deploy/run_guarded.sh -- COMMAND` keeps all BenchAnalyst computation on the laptop and uses
ca5090 only to serve the model on its GPU (Ollama, `qwen3.5:35b-a3b` with a 32k context, as
`benchanalyst-qwen`), through a tunnel on 127.0.0.1:31800. It

- will not start while A4 shows any activity (`deploy/a4_guard.sh`): the laptop relay or
  serve/bench scripts, anything on laptop :30000, the reverse tunnel on ca5090's
  172.17.0.1:30000, A4 harness processes, SWE-bench containers, or load above 12;
- will not start unless the GPU has 26 GB free, since otherwise Ollama would run the model on
  ca5090's CPU, the resource A4's agent side uses;
- re-checks every 20 s: if A4 starts, it freezes the run (SIGSTOP) and unloads the model, and
  resumes after A4 has been idle for two checks in a row;
- unloads the model and closes the tunnel when done.

Port 30000 is refused by BenchAnalyst itself, so nothing can reach the A4 server by mistake.

## First results (2026-11-02, no model involved)

FlowCAP-I HSCT, 4 mice, scored with the same `score.py` as the Oct 28 baselines:

| System | Gating F1 | Summary error (pp) | Planted problems flagged |
| --- | --- | --- | --- |
| Claude Code (Oct 28, for reference) | 0.956-0.981 | 0.6-0.9 | 8 of 9 (3 runs) |
| No-LLM GMM / k-means, k=5 given (Oct 28) | 0.82-0.91 | n/a | - |
| **Fixed valley thresholds on every channel** (`benchanalyst fixed-flow`) | **0.953** | n/a (cannot name populations) | - |
| **Rule policy through the BenchAnalyst tools** (`eval/rule_policy_hsct.py`) | **0.975** | **0.67** | **3 of 3** (excluded 05/06 as duplicates and 09 for its dead PI channel; kept 12 with a stain-name caveat) |

Two caveats change how these numbers should be read:

1. **The rule policy is not a held-out result.** I wrote its rules (PI cut where the density
   falls below 10% of its main peak, Mac1 at the deepest valley within donor and within host)
   in the same session where I had looked at the expert populations' quantiles. It shows the
   tools can express a gating that matches the experts. It does not show that anything
   unattended would find it.
2. **HSCT cannot separate the systems.** Panel-blind valley thresholds already reach F1 0.953,
   which is above the Oct 28 no-LLM pipeline and close to Claude Code. The proposal's claim
   test ("the plain local sandbox already does as well" means the claim fails) needs harder
   panels, so the other FlowCAP-I sets (GvHD, WNV, via HDCytoData) should move up to week 2.
   On HSCT, what the model has to add is naming populations, answering the percentages, and
   handling planted problems, not gating F1.

Remaining error in the rule policy: host Mac1+ is reported at 1.0-2.0% in mice 05/06, where the
experts have 0.0-0.1%. Claude Code made the same error. Neither host population has a Mac1
valley, so any tail cut keeps a few events.

ELISA, 40 synthetic plates (24 clean or with one planted problem each; `eval/run_elisa.py --system fixed`):
median relative error of reported concentrations 3.8% (worst plate 10.3%). One sample out of
about 800 got a number while its true concentration was outside the standards. All 24 planted
problems were flagged: bad replicate 8/8, saturated wells 8/8, swapped standards 8/8 (the
swapped-standard plates were refused, not quantified). The precision-profile rule was added
after the first 20-plate pass. In that pass, a top standard on the curve's plateau let a sample
at twice the top standard read as in range.

Module tests on synthetic data (no model): IHC on 33 clean images, nucleus count error 0.3%
mean (1.1% worst), % positive 0.10 points, stained area 0.25 points; scRNA annotation ARI 1.0,
pseudobulk DE precision 0.94-1.00 at recall 1.00 (3 vs 3 samples). The synthetic data are easy;
these numbers check the code, not the claim.

## First real-model results (2026-11-03, ca5090, `qwen3.5:35b-a3b` Q4 via Ollama, 3 sampled runs)

| System | HSCT gating F1 | HSCT error (pp) | Planted problems | Finished |
| --- | --- | --- | --- | --- |
| Claude Code (Oct 28, cloud, $0.7-0.9/run) | 0.956-0.981 | 0.6-0.9 | 8/9 | 3/3 |
| **BenchAnalyst, local model** (run 3) | **0.966-0.980** | **0.65-1.18** | **9/9 flagged; duplicate and dead-PI files refused 3/3** | **6/6** |
| Same local model, plain Python sandbox | 0.470-0.517 | 32.9-47.9 | 6/9 mentioned (none acted on: numbers reported for the duplicate and the dead-PI file) | 6/6 |
| Biomni 0.0.8, same local model | 0.47-0.56 | 8.4-37.4 | 0/9 reported (2 of 3 planted runs wrote no outputs) | 6/6 |
| Fixed valley thresholds, no model | 0.953 | n/a | - | - |

ELISA (5 synthetic plates, agent): 2.75% median error, 3/3 planted problems flagged, the
swapped-standards plate refused. Per-run notes in `eval/results/2026-11-03-*`. Runs 1-2 exposed
harness bugs (fixed before run 3), so run 3 is the first clean measurement, and it is one model
on one easy panel: the proposal's targets are met on HSCT, which does not yet say anything about
harder data.

## Testing next

1. Qwen3.6-35B-A3B (the proposal's model) on SGLang on the course HPC after A4 is due (Nov 10);
   until then `bash deploy/wait_and_run.sh -- bash eval/ca5090_suite.sh OUT` on ca5090.
2. Harder flow panels (FlowCAP-I GvHD/WNV via HDCytoData), BixBench scRNA scenarios, SEA-AD
   images with HALO counts, ImmPort ELISA.
3. Knowledge base and chat: SEA-AD as a stand-in lab, about 100 questions, planted conflicts;
   NotebookLM and a Claude project on the same analyses.
4. Known gaps: western blot module (125% goal), CellTypist/scVI, Cellpose untested, the
   `mislabeled` planted problem needs a second experiment to catch, "CD14 monocytes" is filed
   under the gene CD14 rather than the monocyte cell type.
