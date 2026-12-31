# BenchAnalyst evaluation protocol (fixed 2026-11-04)

This fixes the hypothesis, datasets, metrics, targets and run rules before the main experiment,
as the proposal (section 6) commits to at the end of week 1. Changes after this date are added
as dated amendments at the bottom, with the reason; nothing above the line is edited.

## Hypothesis

A local open model, given BenchAnalyst's assay tools, verifier and citation checker, gets within
a few points of Claude Code on raw wet-lab data, while running on the lab's own machine at no
cost per analysis; and the tools, not the model alone, are what make the difference.

**The claim is wrong if**, on the held-out flow test sets, BenchAnalyst on the main model is more
than 0.05 F1 below Claude Code, or the same model in a plain Python sandbox does as well (within
0.05 F1).

## Systems

| System | What it is | Where it runs |
| --- | --- | --- |
| BenchAnalyst | `benchanalyst analyze`, frozen at the git tag `eval-v1` (to be set before the main runs) | laptop; model on SGLang (course HPC) |
| Plain sandbox | `baselines/ada_agent.py`: the same model with one tool that runs Python | laptop; same model server |
| Claude Code | `baselines/run_claude_code.sh`, headless, the user's own account | laptop (cloud model) |
| No-model pipeline | `benchanalyst fixed-flow` (valley thresholds on every channel), ELISA module alone | laptop |
| ChatGPT data analysis | browser, Chat mode, thinking Medium (as Oct 28) | cloud |
| Biomni | `baselines/run_biomni.py` on the same local model | laptop/ca5090 |
| By hand | the author, timed, in a GUI tool, before seeing any system's output on that set | laptop |

**Main model:** Qwen3.6-35B-A3B served with SGLang on one course-HPC RTX PRO 4500 (the A4
setup), from Nov 10. **Development model:** qwen3.5:35b-a3b Q4 on Ollama on ca5090 (all results
before Nov 10); its numbers are reported separately and never mixed with the main model's.
The course model API is not used.

## Datasets and their role

| Set | Role | Ground truth | Status |
| --- | --- | --- | --- |
| FlowCAP-I HSCT (ks), 4 mice | **development** (used to build and debug the tools; not a test) | FlowCAP consensus gates | in use |
| HSCT planted copy (duplicate, dead PI, swapped names) | development | planted manifest | in use |
| HDCytoData Nilsson_rare, Mosmann_rare | boundary test (rare populations <1%); runs on Nov 3 informed one fix (linear-scale finding), so reported as development-adjacent | expert rare-population gate | in use |
| FlowCAP-I GvHD, WNV, ND, DLBCL | **held-out flow test** | FlowCAP consensus gates | blocked (FlowRepository down); used if it recovers before Nov 18 |
| Larger planted set (`benchanalyst.synth_flow` on held-out data) | held-out robustness test | planted manifest | after a held-out flow set exists |
| BixBench scRNA scenarios (about 10) | held-out scRNA test | BixBench answers | to download |
| CELLxGENE Census datasets (about 5) | held-out scRNA test | author cell-type labels | to download |
| SEA-AD neuropathology images (50-100) | held-out IHC test | HALO quantification | to download |
| Synthetic ELISA plates (`synth_elisa`, seeds >= 1000) | ELISA test | known concentrations | generated |
| ImmPort ELISA (about 20 plates) | ELISA test | reported concentrations | needs ImmPort access |
| SEA-AD as a stand-in lab: about 100 questions, 10-20 planted conflicts | knowledge-base and chat test | answers computed by hand, before any run | to build |
| 5 papers with public raw data | interpretation test | key findings listed before any run | to choose |

If no held-out FlowCAP-I set can be obtained by Nov 18, the flow claim is reported on HSCT and
the rare-population sets only, labelled as development data, and the claim is marked "not tested
on held-out flow data".

## Metrics (fixed; scripts in `eval/` and `baselines/`)

| Assay | Metric | Script |
| --- | --- | --- |
| Flow, multi-population | gating F1: per sample, Hungarian one-to-one match of predicted to expert populations on F1, event-weighted mean over expert populations, mean over samples; summary error: absolute error (pp) of the requested percentages | `baselines/score.py` |
| Flow, rare population | F1 of the events labelled with the required name (named F1) and of the best-matching predicted population (best F1); reported vs expert frequency | `eval/score_rare.py` |
| Planted problems | fraction flagged (a finding or an explicit statement in the report, graded by reading) and fraction acted on (affected numbers excluded or caveated) | manifest + reading |
| ELISA | median relative error of reported concentrations; numbers reported outside the standard range (should be 0); planted problems flagged | `eval/run_elisa.py` |
| scRNA | BixBench answer accuracy; annotation accuracy and ARI vs author labels | to write |
| IHC | Pearson r and mean absolute error vs HALO per image/donor | to write |
| Chat / KB | answer accuracy; share of answers whose numbers all cite a stored result; planted conflicts found | to write |
| Every run | finished (report accepted), turns, wall time, prompt/completion tokens, cost | `meta.json` |

## Targets (from the proposal, section 4)

| Claim | Target |
| --- | --- |
| Close to Claude Code, locally | flow F1 >= 0.93 and summary error <= 2 pp on held-out FlowCAP-I |
| The tools and verifier help | BenchAnalyst F1 at least 0.25 above the same model in a plain sandbox |
| Catches data problems | at least 8 of 9 planted problems flagged, on the larger planted set |
| Finishes every time | 100% of runs finish with a report, at least 3 runs per task |
| Local and free | no network calls off the machine/local network; $0 per analysis |
| Adds over clustering | F1 at least the no-model pipeline's, and every requested percentage answered |
| Harder data | report where each system works and where it fails (no numeric target) |
| Lab chat | more accurate than NotebookLM and a Claude project on the same analyses; every answer cites a stored result |

## Run rules

- Every system gets the same input files and task text; labels and truth files live outside the
  task directory.
- At least 3 runs per system and task. Model runs sample (temperature 0.7, top_p 0.8, presence
  penalty 0) with recorded seeds 1001, 1002, 1003, ... Report mean and standard deviation, and
  every individual run.
- A run that fails for an infrastructure reason (model server down, tunnel lost, machine asleep)
  is re-run and the failure is logged with the cause; a run that fails because the system failed
  (turn limit, crash in our code, wrong output format) counts as a failure.
- Code is frozen for the main runs (tag `eval-v1`). A fix made after seeing test results is
  allowed only as a new tagged version, and both versions' results are reported.
- On ca5090, every model run goes through `deploy/run_guarded.sh` (pauses for Assignment 4); wall
  times that include a pause are marked.
- Ablations (main model, flow and one other assay): no verifier; fixed default parameters instead
  of the model's choices; no citation checker; a smaller and a larger model.
- All configurations are reported, including the ones that lose.

## Amendments

**2026-11-04, data obtained (before any held-out run):**
- BixBench has one single-cell capsule, not about 10 (`a5fba1a0`, AAV9 mini-dystrophin, 2
  questions). Its `.h5ad` is a CoNGA T-cell object (41,465 T cells, 715 genes) while the questions
  ask about CD14 monocytes; the answers come from the authors' supplementary DEG table, so it tests
  table reading, not scRNA analysis. It is dropped from the scRNA test and noted in the report.
- The scRNA test is therefore five CELLxGENE datasets with author cell-type labels, chosen by
  rule (human, 10x 3', 3,000-25,000 cells, at least 3 donors, at least 5 cell types; whole-tissue
  or whole-compartment sets across tissues): Tabula Sapiens skin (17,786 cells, 25 types) and
  pancreas (14,140, 23), kidney immune (7,803, 12), endometrium immune (8,653, 26), hippocampus
  (10,268 nuclei, 10). Tasks keep raw counts and donor metadata only (`eval/make_cellxgene_task.py`);
  scoring is ARI/NMI plus Cell Ontology name accuracy with its resolution rate (`eval/score_annotation.py`).
- SEA-AD: images are whole-slide `.svs` files (~1 GB each) on the public bucket
  `sea-ad-quantitative-neuropathology`; ground truth is the June 2026 quantification workbook
  (sheet `MTG`: NeuN+ and Iba1+ cells per area, percent 6E10 and AT8 area per donor and analysis
  region). The IHC module needs tiling and region annotations before it can run on them.
  Pilot (donor H20.33.001, NeuN and IBA1/6E10 slides): tiled JPEG pyramids, 20x, 0.5016 um/px,
  levels 1, 1/4, 1/16 (tifffile reads regions without loading the slide); HALO XML annotations
  give Layer1, Layer2, Layer3, Layer4 and Layer5-6 polygons in level-0 pixels, matching the
  workbook's analysis regions (truth there is per um^2, e.g. 292 NeuN+ cells/mm^2 in grey
  matter). The IHC test will run the tools on tiles sampled inside each layer polygon and compare
  per-layer densities and percent areas with HALO.
- ImmPort ELISA needs an ImmPort account and data-use agreement (the author's action).
- FlowCAP-I GvHD/WNV/ND/DLBCL remain unavailable (FlowRepository downloads fail server-side).

**2026-11-04, development shakeouts (no held-out data touched):**
- scRNA development set: CELLxGENE "human dental pulp" (6,560 cells, 13 types, 4 donors), not one of
  the five test sets. Shakeout fix: marker lists leave out mitochondrial, ribosomal-protein and
  MALAT1/NEAT1/XIST genes by default (they topped a fibroblast cluster's list).
- IHC development donor: H20.33.001 (its NeuN slide; 4 tiles per layer). With default settings the
  tools undercounted NeuN+ density (layers 5-6: 35 vs HALO 274 /mm^2); segmenting on all stains
  ('od') with one batch threshold ('auto_batch') gave 20/566/271/548/264 vs HALO 54/475/239/527/274.
  The tool descriptions now say, as general practice, to segment nuclear DAB markers on 'od' and to
  use one threshold per staining batch. The model still has to choose these settings.
- IHC held-out donors, drawn by rule (numpy default_rng(0), 12 of the 83 MTG donors with NeuN truth,
  excluding H20.33.001): H20.33.002, H20.33.005, H20.33.011, H20.33.020, H20.33.029, H20.33.032,
  H21.33.001, H21.33.010, H21.33.017, H21.33.026, H21.33.030, H21.33.040. Scoring: `eval/score_seaad.py`
  (per-layer NeuN+ cells/mm^2 vs HALO; pooled Pearson r, MAE, median relative error).

**2026-11-10, eval-v1.1 (a crash in our code, found in the first held-out scRNA run):**
- Main-model runs started at `eval-v1` (Qwen3.6-35B-A3B on the course HPC: SGLang v0.5.20 with the
  course's basic flags). The flow, ELISA and sandbox stages finished on eval-v1.
- The first held-out scRNA run (`ts_skin`, 17,786 cells) failed: every `scrna_process` call raised
  `'csr_array' object has no attribute 'getnnz'`. From 8,192 cells scanpy 1.11.5 finds neighbors
  with pynndescent and calls `.getnnz` on its `csr_array` distance matrix, which scipy 1.17 removed.
  The development set (6,560 cells) never took that path. Four of the five held-out sets do
  (8,653-17,786 cells); kidney immune (7,803) does not. Reproduced without the model.
- The model then finished with a report and no `cell_labels.csv` (unscored). That run counts as a
  failure of eval-v1 and is reported.
- eval-v1.1 restores `getnnz` on scipy sparse arrays (same neighbors, same algorithm) and adds a
  test at 8,400 cells; nothing else changed. The remaining stages (scRNA, SEA-AD, rare,
  ablations, Biomni) run on eval-v1.1. Flow, ELISA and the sandbox do not use the scRNA module, so
  their eval-v1 results stand.

**2026-11-19, no held-out FlowCAP-I set (the Nov 18 cutoff above):**
- Checked again on Nov 19. FlowRepository answers over HTTP (HTTPS timed out). The GvHD page (FR-FCM-ZZY2) lists its
  12 FCS files, but every file and ZIP download returns the login page, and the site notes that its storage
  problems affect downloads. GvHD (ZZY2) and DLBCL (ZZYY) behave the same. No mirror was found (Zenodo, the old
  FlowCAP site). The data are public but behind an account; getting them now would also come after the cutoff.
- So, as fixed above: the flow claim is reported on FlowCAP-I HSCT and on the rare-population sets (Nilsson_rare,
  Mosmann_rare), labelled as development data, and marked **"not tested on held-out flow data"**. The larger
  planted set is built from the rare-population sets and is labelled development-adjacent for the same reason.
- Scope: the 125% goals (western blot, user study) are dropped. ChatGPT stays a flow-only baseline (Oct 28).

**2026-11-19, the larger planted set (built before any system ran on it; `eval/PLANTEDSET.md`):**
- Seven flow tasks from Nilsson_rare, Mosmann_rare and HSCT (`eval/make_planted_set.py`, seeds 2680+k): four carry one
  round of 9 planted problems (duplicate file, dead channel, swapped stain names, too few events, missing FMO named by
  the sheet, saturated channel, a noise-filled dead channel, swapped channel data, a mislabeled condition), three are
  clean (false alarms). Development-adjacent, as above. Run by `eval/plantedset_suite.sh`, 3 runs per system per task.
- Scoring, fixed now: "flagged" is reported twice, counting info-level findings (headline, as `synth_flow` intends
  for swapped data) and counting only warn/block findings or explicit report statements. "Acted on" follows the
  protocol (excluded or caveated); a strict variant (excluded, for the duplicate and the dead channel) is reported too.
- No-model check (frozen tools only, `eval/results/2026-11-19-plantedset-qc/`): 8 of 9 surface as findings (2 only at
  info level); the mislabel raises none; clean tasks raise no blocking finding.

**2026-11-19, knowledge-base and chat test built (`eval/kb/DESIGN.md`; no model run on it yet):**
- The stand-in lab is 23 analyses made by BenchAnalyst's own tools in a fixed order with no model (frozen eval-v1.1):
  13 SEA-AD NeuN IHC runs (one per donor, 'od' segmentation, one threshold per slide), two ELISA plates (Abeta42,
  pTau) simulated from each donor's public SEA-AD Luminex value through `synth_elisa`, one HSCT flow run, and 7
  conflicting re-analyses (11 planted conflicts). Sheets carry SEA-AD donor metadata. 109 questions.
- Departures, with reasons: truth is computed by script from the stored analyses, sheets and source tables
  (`make_truth.py`), not by hand (reproducible; checked byte-identical on rebuild). Truth for measured values is what
  the lab stored, not HALO, since the chat is scored on reading the lab, not on the IHC module. The ELISA plates are
  simulated, and the Abeta42 pilot dilution was chosen knowing the values; the report says so. NotebookLM and the
  Claude project run once each, by hand (218 answers), against 3 seeded runs of BenchAnalyst's chat.
- Seen before the SEA-AD agent runs, so stated here: the fixed-settings NeuN analyses above are the no-model pipeline
  on the held-out donors. For 10 of 12 they are mostly within 1-2.5x of HALO per layer; H20.33.005 (8-1150x),
  H20.33.032 (8-70x) and H21.33.030 (15x in layer 1, 0.03x in layer 4) are far off. No code or tool description is
  changed in response; these are reported as the no-model IHC result, and the agent's SEA-AD runs use eval-v1.1 as is.
- BenchAnalyst's own conflict check finds 4 of the 11 planted conflicts (C07, C08, C09, C01 partly) without the chat.

**2026-11-19, the model moves off the course cluster to ca5090; the model is chosen again (`eval/MODELCHOICE.md`):**
- The course allows one cluster GPU at a time, and Assignment 5 holds it. From 11:52 to ~19:30 ET the Phase 1 chain's
  server (job 13431) ran beside Assignment 5's, which breaks that rule; job 13431 was cancelled and the project does
  not use the cluster again.
- Phase 1 on the cluster got as far as 10 scRNA runs (ts_pancreas x6, kidney_immune agent r1-r2 and sandbox r1;
  `eval/results/2026-11-19-qwen3.6-v1.1/`). The laptop's VPN dropped at 13:41 and cut sandbox_kidney_immune_r2 off
  (an infrastructure failure, under `scrna/infra_failed/`). These runs stay as cluster-setting results.
- From now on the model runs on ca5090's RTX 5090 (32 GB) under vLLM 0.31.0. Since it is served again anyway, three
  4-bit models that fit are compared on development tasks only (HSCT, planted HSCT, synthetic ELISA, dental pulp scRNA,
  SEA-AD H20.33.001), with the decision rule fixed in `eval/MODELCHOICE.md` before any of them ran. The chosen model
  re-runs the whole main suite on ca5090; cluster-setting and ca5090 numbers are reported separately, never pooled.

**2026-11-21, model ablation on ca5090 (the proposal's "smaller and larger local model" ablation):**
- The main ca5090 runs used Ornith-1.5-35B-A3B, chosen by `eval/MODELCHOICE.md`'s rule (2026-11-20 results). That rule
  turned on one output-format failure; on analysis quality Qwen3.6-35B-A3B was as good or better and twice as fast, and
  Ornith in the plain sandbox almost never finished (40-turn limit), so part of the BenchAnalyst-vs-sandbox gap may be
  the model's. To measure this, the whole ca5090 main chain (`eval/ca5090_main_chain.sh`, every stage including
  Biomni) is run again unchanged with Qwen3.6-35B-A3B NVFP4 on the same GPU and engine. Ornith remains the main model;
  Qwen3.6's numbers are reported as the ablation arm, side by side, never pooled.

**2026-11-21, evening: environment drift, the Claude Code baseline, and the v1.2 development check:**
- The frozen eval-v1.1 environment gained three packages not in its recorded pins (igraph 1.0.0, leidenalg 0.12.0,
  texttable 1.7.3), installed 2026-11-19 13:13 ET during the Phase 1 cluster chain, almost certainly by a plain-sandbox
  run (`pip install leidenalg`; the sandbox runs Python in that environment). No pinned version changed. Every ca5090
  run (Ornith, Qwen3.6, the model choice) had them, so those arms are consistent with each other; the Phase 1 cluster
  scRNA runs before 13:13 on Nov 19 may have clustered without igraph. The environment's site-packages is now
  read-only, so no later run (sandbox or Claude Code) can change it; installs inside a run now fail.
- The Claude Code baseline (`eval/claude_code_suite.sh`: 15 scRNA, 15 ELISA and 36 SEA-AD runs, Claude Opus 5.5
  headless on the user's subscription) started 2026-11-21 19:00 ET, writing outside the repository
  (`~/Code/cs2680-scratch/cc-baseline-2026-11-21/`) so no repository instructions load into it.
- v1.2 (plan steps 2-4: scRNA label checks, IHC hematoxylin segmentation, swapped-stain-name handling, plus the output
  check) is checked on the development tasks only (`eval/v12_devcheck_chain.sh`, after the Qwen3.6 chain), for
  Qwen3.6, Ornith and Qwen3.8-27B. Its held-out measurement needs data no system has seen and is reported next to
  v1.1, never in place of it.

**2026-11-23, new held-out data for v1.2 (before any run on it):**
- The 2026-11-04 scRNA and SEA-AD held-out sets have been seen, so v1.2 is measured on new data that no system or
  developer has looked at (`eval/HELDOUT-v1.2.md`), chosen from metadata only and built with the unmodified eval-v1.1
  builders; only completeness was checked.
- scRNA: four CELLxGENE datasets by rule (human, all 10x 3', 5,000-20,000 cells, >= 3 donors, 8-30 author types, new
  collections; per target tissue the one with most types): bronchoalveolar lavage (13,687 cells, 10 types, 36
  donors), fovea (19,768, 18, 3), small intestine and colon epithelium (12,590, 17, 3), and, because no blood set met
  the rule, liver (8,444, 13, 5), chosen by judgment from the passing list. Scored by `eval/score_annotation.py`.
- SEA-AD: six further NeuN donors by rule (the 71 MTG donors with NeuN truth not used so far, ordered by numpy
  `default_rng(1)`, first six with all five layers and a NeuN slide on the bucket): H20.33.031, H21.33.022,
  H21.33.009, H20.33.028, H21.33.041, H20.33.015. Same stain, truth workbook, tiling and scorer (`eval/score_seaad.py`).
- These sets are for v1.2 and later versions only, measured once per version and model (`eval/heldout_v12_suite.sh`,
  3 BenchAnalyst + 3 sandbox runs per task). v1.2's results on them are reported next to v1.1's on the 2026-11-04 sets,
  never pooled; a fix made after seeing them needs a new tag, and its score here is no longer held-out.
- Added before any run: eval-v1.1 (the frozen checkout `~/Code/cs2680-eval/project`) is also run once on these
  sets with the same suite (`BENCH_ROOT` set to that checkout), as a same-data reference arm, so the v1.2 change is
  measured on identical data. Neither version may be changed after its run on these sets.

**2026-11-25, where the v1.2 held-out runs are served (before any run on the new data):**
- ca5090 is no longer available, so the held-out v1.2 measurement and its eval-v1.1 reference arm are served on one
  course-cluster RTX PRO 4500 (32 GB, Blackwell; the user released the cluster from Assignment 5 on 2026-11-24): the same
  model weights (nvidia/Qwen3.6-35B-A3B-NVFP4 @1355db6a, the course catalog's copy), stock vLLM 0.31.0 (the course's
  setup, none of Assignment 5's engine changes), the project's server flags (`deploy/cluster/flags-qwen3.6.txt`, as
  `deploy/ca5090/serve.sh` used), plus `--max-num-seqs 32`, which this GPU needs to start. Sampling as before (seeds
  1001-1003, temperature 0.7, top_p 0.8).
- Both arms (v1.2 and the v1.1 reference) run on this same server, so their comparison is not affected by the change of
  GPU; numbers from the RTX 5090 runs (2026-11-04 sets) are reported separately and not pooled with these.
- The model is Qwen3.6, the model-ablation arm of the main runs (the protocol's main model, Ornith, is about twice as slow
  and about equal inside BenchAnalyst; `eval/MODELCHOICE.md`, "After the main runs"). One model is run because one GPU is
  allowed at a time; an Ornith arm follows only if time remains, and is then reported as an extra arm.
- eval-v1.2 is the tag on 3064989 (the commit the v1.2 development check measured), checked out at
  `~/Code/cs2680-eval-v1.2` with its own read-only environment matching the one the development check used.
- The plain-sandbox arm is the same model and code under both versions, so it is run once (with v1.2); the v1.1
  reference arm runs BenchAnalyst only (`SYSTEMS=agent`).


**2026-11-25, SEA-AD scorer column (after the held-out v1.2 runs, found while reading their results):**
- `eval/score_seaad.py` scores the first `summary.csv` column whose name contains `per_mm2` or `density`. BenchAnalyst's
  summary table lists `nuclei_density_per_mm2` (all nuclei) before `neun_pos_density_per_mm2`, so all BenchAnalyst
  SEA-AD runs (model choice, eval-v1.1 main and ablation arms, the v1.2 development check, both held-out v1.2 arms)
  were scored on total nuclei density. The sandbox and Claude Code arms wrote one density column and are unaffected.
- The frozen scorer and its numbers stay as registered and are reported. `eval/score_seaad_neun.py` changes only the
  column choice (the sheet's `neun_pos_per_mm2`, else a NeuN density column that is not a spread, else the frozen
  rule). Its numbers are reported beside the frozen ones, labelled as corrected after the fact, for every affected
  folder (`eval/results/2026-11-25-heldout-v1.2/seaad_column_audit.jsonl`). No run is repeated and no tool is changed
  for this. The agent not following the sheet's two-column format is a format failure of the agent, reported as such.

**2026-11-25, an extra model arm on the held-out v1.2 sets (before any run of it):**
- Requested by the user: Qwen3.8-27B as the NVIDIA quantization-aware-distilled NVFP4 build
  (nvidia/Qwen3.8-27B-NVFP4-QAD @cd46ab575a5a, published 2026-11-04, not used anywhere in this project before), served
  on the same course-cluster RTX PRO 4500 with stock vLLM 0.31.0 and `deploy/cluster/flags-qwen3.8.txt` (the flags the
  model choice used for Qwen3.8-27B on the RTX 5090, MTP draft included, with `--max-num-seqs 32`).
- BenchAnalyst eval-v1.2 only (`SYSTEMS=agent`), 3 runs per task, same seeds and sampling, same suite and scorers
  (both SEA-AD scorers, as the amendment above). Reported as an extra model arm next to the Qwen3.6 arm, never
  pooled with it and not replacing it; no change to the code or the sets between the two arms.
- Infrastructure re-run (same day, before any run of this arm finished): the first run (scRNA bal_lung r1) stopped with
  a server error, its prompt at 81,921 tokens against the 98,304-token window copied from the RTX 5090 model-choice
  flags. The server now uses 131,072 tokens, as the Qwen3.6 arm's; r1 and the interrupted r2 are kept under
  `infra_failed_98304ctx/` and run again. No code, set or scorer changed.

**2026-11-26, an Ornith arm on the held-out v1.2 sets (before any run of it):**
- Ornith-1.5-35B-A3B NVFP4 (ornith-ai/Ornith-1.5-35B-A3B-NVFP4 @94e431d9cc47, the protocol's main model and the same
  revision as the eval-v1.1 main runs), from the A5 model folder, on the same cluster GPU type with stock vLLM 0.31.0
  and `deploy/cluster/flags-qwen3.6.txt` (the flags Ornith had on the RTX 5090, as Qwen3.6; 131,072 tokens,
  `--max-num-seqs 32`).
- BenchAnalyst eval-v1.2 only (`SYSTEMS=agent`), 3 runs per task, same seeds, sampling, suite and both SEA-AD scorers.
  Reported as an extra model arm next to Qwen3.6 and Qwen3.8, never pooled.
- Engine benchmark first (same day, `deploy/cluster/basalt_bench_job.sh`: vLLM vs Basalt v0.5.7 on Qwen3.8-27B): a speed
  and correctness check only; no held-out run is served by Basalt.

**2026-11-26, a Qwen3.8-27B arm served by Basalt on the held-out v1.2 sets (requested by the user; before any run):**
- Engine: Basalt v0.5.7 (prebuilt Linux release; a copy whose binaries load a bundled glibc 2.39, since the nodes have
  2.34), one slot (131,072 tokens per request), served as `cs2680-model` on port 30000 with the project's key file
  (`deploy/cluster/basalt_serve_job.sh`). Model: jesdga/Qwen3.8-27B-Basalt @10c9a90e, file
  Qwen3.8-27B-QUASAR-NVFP4.basalt (sha256 5ec89e71...19ba, 21,149,505,930 bytes). This is a different quantization from
  the vLLM Qwen3.8 arm (NVFP4-QAD), so the arms differ in engine and checkpoint.
- Quality check first, on development data only, 3 runs each (seeds 1001-1003): `task_scrna_dental_pulp` and
  `task_seaad_H20.33.001_NEUN`. The held-out runs start only if at least 5 of the 6 runs finish (no time limit, no
  crash), the scRNA mean ARI is at least 0.60, and at least 2 of 3 SEA-AD runs write the per-layer table. Otherwise the
  arm stops and is reported as failed at the check.
- Held-out: BenchAnalyst eval-v1.2 only (`SYSTEMS=agent`), same suite, seeds, sampling and both SEA-AD scorers, after the
  Ornith arm (one GPU). Reported as an extra arm, never pooled.

**2026-11-27, eval-v1.3 and a fresh held-out set (before any v1.3 run and before the new set is drawn):**
- eval-v1.3 is the tag on a479a7f1: v1.2 plus the two fixes found on the held-out v1.2 runs (compaction by the size of
  the prompt about to be sent, with a cap on single results and one retry on a context overflow; the output check's
  own refusal budget with a column-renaming hint). Frozen checkout `~/Code/cs2680-eval-v1.3`, read-only environment with
  the same packages as eval-v1.2's. v1.3's scores on the v1.2 held-out sets would not be held-out, so it is not
  measured there.
- Development check first (Ornith-1.5-35B-A3B on the cluster, as its v1.2 arm; development data only, seeds
  1001-1003): `task_scrna_dental_pulp` x3 and `task_seaad_H20.33.001_NEUN` x3. Reported: finished, context retries,
  output refusals, ARI, tables. The held-out run below goes ahead if no run ends on a context overflow and at least 2
  of 3 SEA-AD runs end with the sheet's columns; otherwise the fixes are revised first (and the tag moves).
- Fresh held-out set v1.3, drawn by the v1.2 rules before any run on it and checked for completeness only:
  - scRNA: 4 CELLxGENE datasets by the v1.2 rule (human; every assay 10x 3'; 5,000-20,000 cells; >= 3 donors; 8-30
    author cell types; not in a collection used before, the v1.2 four included), one per tissue not yet used in any
    test set, taking the 4 tissues whose best dataset has the most author cell types (ties: more donors), and within a
    tissue the dataset with the most types. Built with the unmodified eval-v1.1 builder.
  - SEA-AD: the next 6 donors in the v1.2 order (`default_rng(1)` permutation) after the v1.2 six that have all five
    layers with a NeuN value and a NeuN slide on the public bucket. Built with the unmodified builder; no truth value
    is looked at.
- Arms on the new set: BenchAnalyst eval-v1.3 and eval-v1.2 (reference), Ornith, 3 runs per task, the held-out suite's
  seeds and sampling, scored with `eval/score_annotation.py` and both SEA-AD scorers (strict primary;
  `--layer-from-values` secondary). The sets are then used for v1.3 only, once per version and model.
- Revision before the held-out run (same day): the development check passed its rule, but showed that v1.3 could not
  satisfy the scRNA sheet's `donor_id` column (`scrna_write_table` could not rename columns), so the stricter output
  check refused up to 4 finishes and 2 of 3 scRNA runs hit the 80-turn limit (ARI 0.886, 0.742, 0.895; no context
  overflow; SEA-AD 3 of 3 with the sheet's columns). The held-out chain had started its first run (tendon r1, not
  looked at; kept under `stopped_before_v131/`, not scored). eval-v1.3.1 (tag on 1aea3759; `eval-v1.3` stays as it was):
  `scrna_write_table` gets `columns`, the column hint knows synonyms, and with no rename to propose the output check keeps
  v1.2's 2 refusals. The development check is repeated with v1.3.1 under the same rule, and the held-out arms are
  BenchAnalyst eval-v1.3.1 and eval-v1.2 (reference).

**2026-11-27, filling the comparison table and a confirmatory study (requested by the user; before these runs):**
- The table's "not run" cells are filled on the eval-v1.1 sets with the systems as they stood: Claude Code on HSCT
  flow and the planted copy, 3 runs each (`eval/claude_code_suite.sh ... hsct planted`, scored with
  `baselines/score.py` as Biomni's flow runs); Biomni A1 with Ornith on the 5 ELISA plates, the 5 scRNA sets and the 12
  SEA-AD donors, 3 runs each (`eval/biomni_suite_full.sh`). Biomni's own environment lacked scanpy, scikit-image,
  tifffile and scikit-learn, so it runs from `~/Code/cs2680-scratch/venv-biomni-full` (biomni 0.0.8 on Python 3.13
  with BenchAnalyst's versions of those packages; pandas 2.3.3, which flowkit needs). Biomni gets BenchAnalyst's
  45-minute limit. These Biomni runs share the Ornith server and the laptop with the v1.3.1 held-out runs (at lower
  CPU priority), which may lengthen both arms' wall times slightly; scores are not affected.
- The confirmatory study (`eval/CONFIRMATORY.md`) fixes its arms, new data (10 scRNA sets, 12 SEA-AD donors, drawn by
  rule after this entry), endpoints, hypotheses, tests, multiplicity correction and sample size before its data are
  drawn. Its results are reported as registered, whatever they show.
- Deviation found 2026-11-27 (evening), while the v1.3.1 held-out arm was running: the eval-v1.2 environment holds
  igraph 1.0.0 and leidenalg 0.11.0 as bare folders without package metadata, so `uv pip freeze` did not list them and
  the eval-v1.3 and eval-v1.3.1 environments (built from that freeze) lack them; BenchAnalyst then clusters with its
  Louvain fallback (the method is reported in each run). So the v1.3 and v1.3.1 development checks and the v1.3.1
  held-out arm used Louvain, while the v1.2 reference arm uses Leiden: their scRNA comparison mixes code and clustering
  method, and is reported with this caveat. The running arm is not changed mid-way. eval-v1.4-rc1's environment gets
  the same igraph/leidenalg folders copied from eval-v1.2's (Leiden, as v1.2 and the scripted measurements); every
  later frozen environment is checked for them. The plain sandbox (eval-v1.2 environment) and Biomni
  (venv-biomni-full: igraph, leidenalg 0.12.0) have Leiden available.
- Claude Code runs inside the repository (found 2026-11-27): the flow fill ran in folders under `project/eval/results/`,
  so Claude Code loaded the repository's private instructions, ran the session-archive script and committed its own
  outputs (7 commits on `main`, its own folders only; history left as is). No read of answer-bearing files was found
  (`eval/results/2026-11-27-claude-code-flow/NOTES.md`). From now on Claude Code runs in `~/Code/cs2680-scratch/cc-runs/`
  (outside any repository, no CLAUDE.md above it) and the run is copied into the results; this applies to the
  confirmatory Claude Code arm.
- Confirmatory Claude Code arm started 2026-11-27 21:02 ET (`eval/results/2026-11-28-confirmatory/cc/`; eval-v1.1 runner,
  run outside the repository); its code was fixed before its first run. The local arms start after the tag choice.
- Deviation, 2026-11-27 23:50 ET: while checking that the confirmatory Claude Code runs were real (they finish in 3-5
  minutes), the developer printed that arm's scRNA scores on the confirmatory sets, before BenchAnalyst's code freeze.
  To keep that knowledge from reaching BenchAnalyst, its code is frozen now instead of 2026-11-29 12:00: the final tag
  is eval-v1.4-rc1 or eval-v1.3.1, decided only by the registered rule of the v1.4 check (`CONFIRMATORY.md`); the
  allowance for "rc1 plus fixes for failures this check shows" is dropped. No BenchAnalyst code changes before the
  confirmatory runs. No other confirmatory result is looked at until all arms are run.
- Overnight 2026-11-27/28: the Harvard VPN session reached its maximum length at 23:51 ET; 27 runs of the v1.3
  held-out v1.2 reference arm and 51 Biomni fill runs then failed on the connection within seconds (infrastructure
  failures, kept under `infra_failed_vpn/`, re-run later; the v1.4 check chain stopped before releasing the GPU). The
  confirmatory Claude Code arm (no VPN needed) finished its 66 runs. Order from here: the v1.4 check (Qwen3.6), then the
  three confirmatory local arms as three parallel streams on one Qwen3.6 server (so BA, SB and BI share the same
  load; `eval/chain_confirmatory_local.sh`), the plain sandbox with the same 45-minute limit as the others
  (`SANDBOX_CAP_S=2700`; it had none before); then an Ornith job for the v1.2 reference arm, the Biomni fill and BA-O.
- **Final confirmatory tag (2026-11-29, by the registered rule):** eval-v1.3.1. The v1.4 check (Qwen3.6, seen tasks,
  21 runs per arm; `eval/results/2026-11-28-v1.4-devcheck-qwen36/choice.json`): eval-v1.4-rc1 scRNA mean ARI 0.817 vs
  0.623, SEA-AD error (strict, capped) 0.443 vs 1.084, completion 16/21 vs 17/21. The rule required rc1 not to be worse
  on all three, and its completion was lower by one run (two dental-pulp runs reached the 80-turn limit with ARI 0.96,
  two ended without tool calls, one more at the turn limit), so eval-v1.3.1 is the BA arm and no eval-v1.4 tag is made.
  The check's v1.3.1 arm ran without igraph/leidenalg (Louvain), rc1 with them (Leiden).
- For the confirmatory BA arm, eval-v1.3.1's environment gets the igraph/leidenalg folders from eval-v1.2's (Leiden, as
  v1.2 and rc1; the confirmatory chain refuses an environment without them), so the arm's clustering is as designed;
  the v1.3.1 held-out arm and the check's v1.3.1 arm used Louvain.
- **Exploratory arm added before any BA confirmatory run, after seeing the check:** BA-rc1 = eval-v1.4-rc1 with
  Qwen3.6 on the same confirmatory sets, 3 runs each, a fourth parallel stream on the same server. It is outside the
  registered hypotheses and is reported separately as exploratory (its choice was informed by the check's accuracy).
- Job renewal 2026-11-29 20:40 ET (infrastructure; `eval/renew_qwen36_job.sh`, `renew.log`): the Qwen3.6 job was
  replaced before its 23 h limit; runs in progress (BA H21.33.044 r3, SB H21.33.044 r2, BI H21.33.011 r2, BA-rc1
  H21.33.031 r3) were set aside under `cut_by_renewal/` and re-run. The script also set aside two sandbox scRNA runs
  (c_ureter_immune r1, c_lung_alveolus r2) that had in fact ended hours earlier at the 45-minute cap: the sandbox runner
  writes no meta.json when the cap kills it, so they looked unfinished. Their re-runs (started by the resumed stream)
  were stopped and set aside unscored (`cut_by_renewal/sb_reruns_discarded/`), the original capped runs restored as the
  results with a meta.json saying so, and the suite now writes that marker whenever the cap stops a sandbox run.
- 2026-11-30: after the confirmatory sandbox arm, (1) a v1.5 check (eval-v1.5-rc1, main after the freeze: agent-loop
  fixes for rejected finishes taken as done and runs reaching the turn limit; development data only, compared with
  rc1's v1.4-check runs; for the demo version, not a confirmatory claim), then (2) an Ornith job with three parallel
  streams: the registered secondary arm BA-O (eval-v1.3.1 + Ornith on the confirmatory sets), the rest of the v1.3
  held-out v1.2 reference arm and the rest of the Biomni-Ornith fill (`eval/chain_after_sb.sh`).
- 2026-11-30, v1.5 check result (development data, Qwen3.6, 3 runs per task; `eval/results/2026-11-30-v1.5-devcheck-qwen36/`):
  eval-v1.5-rc1 against eval-v1.4-rc1's v1.4-check runs. scRNA mean ARI 0.831 vs 0.817 (better on 3 of 4 tasks),
  SEA-AD error 0.600 vs 0.443 (better on 2 of 3 donors), completion 12/12 vs 8/12 (scRNA) and 9/9 vs 8/9 (SEA-AD).
  The SEA-AD mean is carried by one donor (H21.33.009: 1.163 in all three v1.5 runs vs 0.426): there the model called
  ihc_positive_cells with objects='nuclei', measure='mean' and a per-image threshold instead of objects='auto' with
  'auto_batch', counting about 4x the Layer 2 neurons. That call is made at turn 5, before any v1.5 change can act
  (the only code difference between the tags is the agent loop's rejected-finish nudge, the turn-budget notes at 20
  and 8 turns left, and the outputs-done reminder); the runs already differ from turn 1 (sampling). **Decision: tag
  eval-v1.5 = eval-v1.5-rc1 (c2e368bb) as the demo version** (local tag, not pushed): it finishes every run, which is
  what a live demo needs, and is not worse on scRNA. Not a confirmatory claim; the registered confirmatory results stay
  eval-v1.3.1 (and BA-rc1 as exploratory). Follow-up for the next version: the nuclei path with a per-image threshold
  overcounts weakly stained batches; the tool text already warns, the default should not allow it silently.
- 2026-11-30, 04:18: a VPN/SOCKS drop on the Ornith job's tunnel (about 2 minutes) made every run started in that
  window fail in about 3 s with a connection error: 25 BA-O scRNA runs (one at 168 s mid-run), all 27 remaining v1.3
  held-out v1.2 reference runs and 51 Biomni-fill runs, because a failed run is marked done and the queue moves on.
  Infrastructure failures, re-run under the protocol (`eval/chain_rerun_conn.sh`, six streams on the same Ornith job);
  the failed runs are kept under each results folder's `infra_failed_conn/`. One BA-O run that reached the 80-turn
  limit is a real result and stays. The suites now hold the queue while the endpoint is down and set aside a run that
  died on the connection (`eval/conn_guard.sh`, up to 3 attempts per run). `chain_after_sb.sh` was stopped by hand: its
  final `wait` also waited for the tunnel it had started, so it would never have returned.
- 2026-11-30, 23:00: the re-runs finished for BA-O (66/66; 7 runs stopped at the 45-minute limit, 1 at the turn limit,
  all real results) and the v1.3 held-out v1.2 reference (30/30; 2 runs ended with an error, real results). The Biomni
  fill continues. BA-O analysed as registered (secondary arm, `stats_secondary_bao/`) plus an exploratory same-code
  model comparison (`stats_bao_vs_ba/`); written up in `eval/CONFIRMATORY-RESULTS.md`. The BA-O run folders (591 MB)
  are kept locally and not yet committed, pending the decision on the size of committed results.
- 2026-12-02: round 2 of the confirmatory comparison registered (`eval/CONFIRMATORY-2.md`) before any round-2 data are
  drawn: the same four hypotheses and analysis on 10 new scRNA sets and 12 new SEA-AD donors; BenchAnalyst = eval-v1.6
  if its development check (round 1's hardest tasks, now development data) passes the rule written there, else
  eval-v1.5. Improvement work for v1.6 uses only seen data (round 1, the development checks).
- 2026-12-02, 01:25-02:05 ET: round-2 tasks drawn and built, truth not looked at (`eval/CONFIRMATORY-2-DATA.md`).
  `eval/draw_confirmatory.py --round 2`; round 1 stays the default and, re-run first on the same day's index,
  reproduced round 1's sets exactly. scRNA: 2,301 index entries; 12 datasets pass outside the 22 used collections, 11
  remain after one per collection, and 10 are drawn with `default_rng(20261202)`: r2_crc_epithelial, r2_retina_adult,
  r2_muscle_vascular, r2_medulla_sensory, r2_forebrain_organoid, r2_heart_infarct, r2_tendon_hamstring,
  r2_eye_nonneuronal, r2_airway, r2_kidney_normal. SEA-AD: the v1.2 order continued after H21.33.031, skipping 14
  donors with no NeuN slide: H19.33.004, H20.33.016, H20.33.026, H21.33.036, H20.33.004, H20.33.024, H20.33.025,
  H21.33.012, H20.33.019, H20.33.017, H21.33.028, H21.33.023. Built with the frozen eval-v1.1 builders
  (`~/Code/cs2680-eval/project`) into `task_scrna_r2_*` and `task_seaad_<donor>_NEUN`. The SEA-AD builder's truth
  field was cut off unseen. Truth and label files were checked for existence and row count only. r2_forebrain_organoid
  is an in-vitro set (iPSC organoids), and two sets are retina; the registered rule has no filter for either, so the
  draw stands as drawn.
- Order, a deviation from `CONFIRMATORY-2.md` (which lists the draw as step 3, after the v1.6 development check in step
  2): the round-2 tasks were drawn and built in parallel with the v1.6 improvement work, before the check. The draw's
  rule and seeds were fixed in the registration and do not depend on which BenchAnalyst version is chosen, and no
  truth or label was looked at, so this only swaps steps 2 and 3. The v1.6 improvement agents were told to use only
  round-1 and development-check data. The round-2 folders did not exist before 01:29 ET on 2026-12-02, and at the time
  of this entry nothing in those agents' worktrees names a round-2 task, folder or donor (the one match, H20.33.004 in
  an "unanswerable" knowledge-base question of 2026-11-19, holds no data about that donor). Access was limited by
  instruction, not by file permissions: the folders sit in the shared data directory.
- 2026-12-02, correction to the 2026-11-30 v1.5-check entry (found by `eval/SEAAD-DIAGNOSIS-2.md`): the three v1.5
  H21.33.009 runs used `objects='nuclei'` with the batch threshold ('auto_batch', 0.160 OD), not a per-image threshold;
  the overcount came from counting hematoxylin nuclei instead of stained cells (3.95x the stained-cell count in
  Layer 2). None of the 54 runs on rc1-era tools used a per-image threshold. The conclusion (a model choice made before
  any v1.5 change could act, so not caused by v1.5) stands. v1.6 makes that choice a blocking finding with the
  stained-cell re-run attached (main 60c07405).
- 2026-12-02, 10:25-11:57 ET: the Biomni-Ornith fill is complete, 66 of 66 runs (15 ELISA, 15 scRNA, 36 SEA-AD). The 5
  SEA-AD run-3 runs cut on 2026-12-01 by the Ornith job's time limit (H21.33.010, H21.33.017, H21.33.026, H21.33.030,
  H21.33.040; the first was set aside under `infra_failed_conn/` when the endpoint went away mid-run) were run on a new
  Ornith job (27695; same model, flags, runner and 45-minute limit) by `eval/chain_biomni_leftover.sh`, and every
  stage was re-scored. 4 of the 5 wrote the per-layer table (median relative error 1.109, 4.297, 0.321, 0.772;
  H21.33.026 wrote none; H21.33.030 ended with an error after writing its table, scored as written). SEA-AD,
  pooled median relative error by run: 1.586, 2.385, 0.874 (6, 8 and 10 of 12 donors with a table). The write-up's
  Biomni SEA-AD cell is updated (it showed runs 1-2 only).
- 2026-12-02, 11:57: `eval/chain_v16_devcheck.sh` stopped without starting its job: it checked the queue 4 s after the
  Biomni chain's `scancel`, while the cancelled job was still listed. Restarted at 13:33 with a wait of up to 10
  minutes for the queue to clear (no other change). The development check had not started, so nothing was run twice.
  The Qwen3.6 job (27724) was up by about 13:50, but the old tunnel to the Ornith node still held local port 31800
  (`pkill` never stopped it: bash defers a TERM trap while its foreground `ssh` runs), so the new tunnel could not
  bind until the stale one was closed by hand at 14:10. The development-check runs started at 14:10. `tunnel.sh`
  now waits on `ssh` in the background, so TERM is handled at once, and its trap stops only its own children.
- 2026-12-02, 14:30: round-2 local arms queued behind the development check (`eval/chain_round2.sh`). It applies the
  registered rule's result mechanically from `choice.json` (tag, then a line appended here before the first round-2
  run), replaces the Qwen3.6 job if it has under 20 h left, and runs BA, SB and BI as six parallel streams (each arm's
  scRNA and SEA-AD side by side; round 1 ran one stream per arm). `CONFIRMATORY-2.md` fixes "parallel streams on one
  cluster GPU", not their number; all arms share the same server and laptop load, so the comparison within round 2 is
  unchanged, but run times are not comparable with round 1's. The development check's chain ends in a bare `wait` that
  also waits for its tunnel; the round-2 chain stops that tunnel loop (SIGKILL, so its trap does not run) once the
  check's suites are done, so the check can write `choice.json`. Build work on the laptop meanwhile runs at the lowest
  CPU priority with 2 threads.
- 2026-12-02, 16:13 ET, round-2 BenchAnalyst version by the registered rule (`eval/CONFIRMATORY-2.md`; `eval/results/2026-12-02-v1.6-devcheck/choice.json`): eval-v1.6-rc1 vs eval-v1.4-rc1's round-1 runs on the same 5 sets / 6 donors, Qwen3.6, 3 runs each: mean ARI 0.4377 vs 0.4106 (passes >= rc1 - 0.02), mean SEA-AD error 0.3548 vs 0.5647 (passes <= rc1 + 0.05), completion over 33 runs 0.9697 vs 0.9091 (passes >= rc1). **BA = eval-v1.6** (094bc611, tag eval-v1.6 = eval-v1.6-rc1, local). Written by `eval/chain_round2.sh` from choice.json before the first round-2 run.
  Checked by hand at 16:45: 33 of 33 runs (one scRNA run, c_meninges_immune r1, stopped at the 80-turn limit; every
  SEA-AD run finished), median wall time 6.7 min (scRNA) and 5.1 min (SEA-AD) with two streams on the server (round 1:
  four). Tag eval-v1.6 = 094bc611 (local, not pushed). The six round-2 streams started at 16:13:49 on job 27724 (20.4 h
  left, so it was kept).
- 2026-12-02, 21:45, round 2 in progress: the CC arm finished all 66 runs at 17:51 (laptop, eval-v1.1 runner). Local
  arms after 5.5 h: BA 41/66 (all finished), SB 24/66, BI 27/66. No run has failed on the connection, but the endpoint is
  slow through the VPN tunnel with six streams: the server's /models answers in 0.03 s on the cluster and in 20-30 s
  through the SOCKS tunnel, so the suites' endpoint check (5 s) has held the queue 13-28 times per arm for 30-150 s.
  Infrastructure shared by all three local arms (same server, same tunnel); left running rather than restarting the
  tunnel mid-run. Run times in round 2 are therefore not comparable with round 1's.
- 2026-12-03, 02:45, round 2: BA finished all 66 runs (scRNA at 01:31, SEA-AD at 00:55). SB 44 and BI about 58 of 66,
  both expected before the job ends (12:37). No run failed on the connection. Two BI runs stopped at the 45-minute cap
  (r2_forebrain_organoid r1, H19.33.004 r3): real results. One BI run failed on the harness, not the model:
  biomni_r2_crc_epithelial_r1 died in seconds with FileExistsError because the two BI streams (scRNA, SEA-AD) started
  in the same second and both created `bi/biomni_data` (a consequence of running each arm as two streams). It is
  set aside under `bi/infra_failed_race/` and re-run with the same runner once the BI scRNA stream is done
  (`eval/chain_r2_bi_rerun.sh`), as infrastructure failures are.
- 2026-12-03, 08:20: round-2 local arms complete (BA, SB, BI 66/66 each; the BI race re-run finished at 03:48). GPU
  job 27724 released (18 h 41 min) and the tunnel closed. Registered analysis run unchanged: **H1-H4 all supported**
  (Holm p 0.0098, 0.0059, 0.0010, 0.0010); `eval/CONFIRMATORY-2-RESULTS.md`.
- 2026-12-03, 08:23: the CC arm's 36 SEA-AD runs of 2026-12-02 (17:40-17:51) were all stopped by the subscription's
  5-hour usage limit (result is_error, HTTP 429, "You've hit your 5-hour limit · resets 8:10pm"). The suite's limit
  check (`limited` in `eval/claude_code_suite.sh`) did not match that wording, so it took them as finished. The check
  now also matches it and the 429 status. All 36 SEA-AD runs are detected, and none of the 30 CC scRNA runs nor any
  earlier CC result set (2026-11-21, 2026-11-27 flow, 2026-11-28 confirmatory). The 36 runs are kept under
  `cc/infra_failed_limit/seaad/` and re-run as infrastructure failures with the same runner, sequentially, waiting
  out any further limit. The BA vs CC SEA-AD comparison (secondary) waits for it; the printout's "2.000,
  non-inferior: True" came from the failed runs and is not a result.
- 2026-12-03, ~09:00: the app's environment (`project/.venv`) now clusters exactly like the evaluated version. Another
  session had installed `.[leiden]` there on 2026-12-02 at 17:25, which pulled leidenalg 0.12.0; the evaluated
  checkouts (eval-v1.4-rc1 .. eval-v1.6) carry 0.11.0. Pinned leidenalg 0.11.0 with igraph 1.0.0 (same compiled
  libraries by checksum; identical Leiden labels on a test data set in both environments) and in `pyproject.toml`
  (the `leiden` extra pinned and part of `all`). The frozen checkouts are unchanged.
- 2026-12-03, 12:30: the CC SEA-AD re-run finished (36/36 at 11:53, none stopped by the limit, every run with its
  table). Registered analysis re-run unchanged: H1-H4 identical to the 08:20 run (checked number by number); BA vs CC
  on SEA-AD 0.215 vs 0.388, difference -0.173 [-0.322, -0.039], non-inferior at 0.10 (lower on 10 of 12 donors); scRNA
  unchanged (-0.067, not non-inferior). The 08:20 output is kept as `stats_before_cc_rerun/`.
  `eval/CONFIRMATORY-2-RESULTS.md` and the write-up draft updated.
- 2026-12-03, ~13:00: scRNA improvement work toward Claude Code's ARI started (user's go-ahead), on development data
  only: round 1, round 2 (now seen, so development data like round 1 after its analysis) and the development-check
  sets. Planned: subtype panels and refinement, lineage vetoes, CellTypist as evidence, tissue-aware QC. CellTypist
  1.7.1 installed in the app's environment (`project/.venv`; dry run first: nothing else changed; the frozen checkouts
  untouched) and listed in `pyproject.toml`. CellTypist models trained on public atlases may contain evaluation
  datasets: CellTypist-assisted numbers count only on sets with no known overlap with the model, and the gain without
  CellTypist is reported separately. A claim on this needs a fresh registered round (the round-2 selection rule has
  one unused dataset left, so a round 3 needs a broader rule, registered before the draw).
- 2026-12-03, ~14:00: uv manages the app's environment. `uv.lock` (committed) pins all 106 packages of
  `project/.venv`, direct and indirect, to the versions installed (the evaluated ones), through
  `[tool.uv] constraint-dependencies` in `pyproject.toml` (Python >= 3.13). `uv sync --frozen --all-extras` on the
  existing venv changed nothing (package list identical before and after; Leiden labels on the test set unchanged).
  The frozen evaluation checkouts are untouched.
- 2026-12-03, ~23:00: scRNA work toward Claude Code (`eval/SCRNA-DIAGNOSIS-3.md`; development data only). Lineage
  vetoes (v1.6's canonical check was creating wrong-lineage names such as smooth muscle -> "classical monocyte"),
  subtype refinement, CellTypist as evidence, tissue-aware QC. Without the model the replays are flat on round 2
  (0.678 -> 0.674; CC 0.746; kidney and muscle up, colorectal cancer and heart down where the authors lump subtypes),
  slightly up on round 1 (0.648 -> 0.650) and the development sets (0.832 -> 0.845). The vetoes act through the
  model's choices, so a real-model development check follows: tag eval-v1.7-rc1 = 28ae5dca (local, not pushed;
  checkout `~/Code/cs2680-eval-v1.7-rc1`, its environment built with `uv sync --frozen --all-extras` from the lock),
  run by `eval/chain_v17_devcheck.sh` on round 1's five hardest scRNA sets, 3 runs each, Qwen3.6, compared with
  eval-v1.6-rc1's runs (0.438) and Claude Code's round-1 runs (0.459) on the same sets. It decides whether a fresh
  registered round against Claude Code is worth running; it is not a claim.
- 2026-12-03, 23:58: eval-v1.7-rc1 real-model development check (`eval/results/2026-12-04-v1.7-devcheck/`): round 1's
  five hardest scRNA sets, 3 runs each, all 15 finished (median 6.6 min, 19 turns). Mean ARI 0.495 vs eval-v1.6-rc1
  0.438 and Claude Code 0.459 on the same sets (colon development 0.404 / 0.294 / 0.233, colorectum stromal 0.769 /
  0.545 / 0.588, kidney fetal 0.465 / 0.497 / 0.611, meninges 0.311 / 0.344 / 0.333, SCLC 0.528 / 0.510 / 0.532).
  Development data; five sets; the CI against CC spans zero (+0.036 [-0.071, +0.144]).
- 2026-12-04, 00:30: round 3 registered (`eval/CONFIRMATORY-3.md`) before any round-3 data are drawn and before the
  next candidates are measured against it: BenchAnalyst vs Claude Code on scRNA ARI only (H5, one-sided Wilcoxon on
  10 new sets), a broader dataset rule (10x 3' or 5', 3-40k cells, >= 3 donors, 8-30 types; used collections and
  CellTypist training sources excluded), seed 20261204, and the version chosen by the best real-model mean ARI over
  the 20 seen sets (rounds 1 and 2). The pool size was counted from index metadata only (about 50 collections before
  the round-2 and CellTypist exclusions).
- 2026-12-04, 03:58: candidate 1 for the round-3 version rule. eval-v1.7-rc1 on all 20 seen scRNA sets with the real
  model (60 runs, all finished; `eval/results/2026-12-04-v1.7-devcheck/devpool_20.csv`). Mean ARI 0.664 vs Claude
  Code's 0.683 on the same sets (round 1: 0.642 vs 0.620; round 2: 0.686 vs 0.746, where eval-v1.6 had 0.678). Ahead
  on 5 sets, behind on 15, most by under 0.05. One set carries most of the gap: crc epithelial 0.500 vs 0.856
  (malignant cells named as normal epithelium; 0.018 of the 0.019 mean gap). Also airway -0.151 and kidney fetal
  -0.146. Against eval-v1.6, v1.7 gains on the organoid (0.260 -> 0.472) and muscle (0.617 -> 0.810) and loses on
  tendon (0.768 -> 0.654), heart (0.855 -> 0.796) and crc (0.658 -> 0.500). GPU job released at 03:51.
- 2026-12-04, ~05:00: candidate 2 for the round-3 version rule. eval-v1.8-rc1 = 096152eb (local tag; merged into main
  as a551e4c8; `eval/SCRNA-DIAGNOSIS-4.md`): copy-number malignancy calls for tumour tissue (bundled Ensembl 110 gene
  positions), subtype scores above the ambient floor, missing reference types, endothelial subtypes only where a
  cluster's panel score reaches 0.5, and a latent v1.7 bug fixed (a KeyError that dropped every suggestion). Measured
  without the model on the 20 seen sets: scripted 0.704 and replay of the v1.7 runs 0.695, vs CC 0.683 and v1.7's
  real-model 0.664. The 0.5 endothelial threshold was chosen with these sets' panel maxima in view, so it is fitted to
  them, as the diagnosis says. Its frozen checkout `~/Code/cs2680-eval-v1.8-rc1` was built with `uv sync --frozen
  --all-extras`. The real-model check on all 20 sets (`eval/chain_v18_devcheck.sh`) starts now.
- 2026-12-04, ~06:00: round-3 draw prepared and the exclusion lists committed before the draw (3b8a412d):
  `eval/round3_excluded_celltypist_dois.txt` (49 training-source DOIs) and `eval/round3_unresolved_studies.txt`
  (first author and year for training studies without a DOI). Dry run on the 2026-12-04 index (2,302 datasets, 410
  collections): 72 passing collections; 40 after the used collections; 35 after the CellTypist DOIs; 34 after the
  author-year match (Voigt 2019). Kept, for information: Voigt 2021 (same first author, different year) and one
  collection without a publication DOI (pilocytic astrocytomas), which neither rule can test. The CellTypist model
  file is identical at eval-v1.7-rc1, eval-v1.8-rc1 and main. Rounds 1 and 2 reproduce byte for byte. The seeded draw
  has not been run; it runs after the version is chosen.
- 2026-12-04, 08:35: **round-3 BenchAnalyst version by the registered rule (`eval/CONFIRMATORY-3.md`): eval-v1.8-rc1
  (096152eb)**, the candidate with the highest real-model mean ARI over the 20 seen scRNA sets: eval-v1.8-rc1 0.709
  (round 1 0.656, round 2 0.762) vs eval-v1.7-rc1 0.664 (0.642, 0.686). Claude Code's runs on the same sets, as the
  reference: 0.683 (0.620, 0.746). v1.8 was ahead of CC on 11 sets and behind on 8 (airway -0.089, liver -0.086,
  brain -0.047, skin -0.046, meninges -0.033, organoid -0.020, two at -0.001), with one tie (SCLC). All 60 v1.8 runs
  finished; GPU job released at 08:11 (`eval/results/2026-12-04-v1.8-devcheck/devpool_20.csv`). Development data,
  with one threshold fitted to these sets and the choice made among candidates on them, so the 20-set lead is
  optimistic; round 3 is the test. No code change from here to the end of round 3.
- 2026-12-04, 08:35: round-3 draw (`eval/CONFIRMATORY-3-DATA.md`): 10 datasets (lung tip organoid, fetal small
  intestine, psoriasis skin, liver immune, tonsil, kidney cortex, prostate, ovary, breast immune, orbitofrontal cortex
  nuclei) from the 34-collection pool with seed 20261204. Checked before building: BenchAnalyst can load only the 18
  CellTypist models in its registry (`model_info` refuses others), so CellTypist's tonsil model, which exists on this
  machine, cannot be used. Downloaded and built with the frozen eval-v1.1 builder (`eval/build_round3.sh`); the arms
  start when the build is done (`eval/chain_round3.sh`: BA = eval-v1.8-rc1 on one cluster GPU, three streams; CC
  sequential on the laptop with the eval-v1.1 runner).
- 2026-12-04, 11:56: round 3 complete (`eval/CONFIRMATORY-3-RESULTS.md`). **H5 not supported**: BenchAnalyst
  (eval-v1.8-rc1) scRNA ARI 0.477 vs Claude Code 0.631, difference -0.154 [-0.289, -0.030], BA better on 2 of 10
  sets, one-sided Wilcoxon p 0.968. CC is better on fresh data. All 60 runs finished; none was limited or re-run; no
  deviation from the registration. Post-hoc reading (after the result): the losses are names for states outside
  BA's panels (fetal lung tip progenitors, B-cell maturation states in tonsil, prostate hillock and luminal cells).
  The v1.8 additions raised the seen-set mean (0.664 -> 0.709) but did not transfer. A further round needs the
  user's agreement (24 collections remain in the pool).
- 2026-12-04, 16:12: model ablation on development data (exploratory; not a registered test). Qwen4-35B-A3B
  (released 2026-12-04; community NVFP4 RadixArk@7d83fac3) serves on the cluster with a nightly vLLM
  (0.35.0rc1.dev271, cu132) at a 131k context with working tool calls (`docs/QWEN4-SERVING.md`). The frozen
  eval-v1.8-rc1 runs with it on all 30 seen scRNA sets (rounds 1-3), 3 runs each (`eval/chain_qwen4_devcheck.sh`),
  compared per round with the same version on Qwen3.6 and with Claude Code. Smoke test (liver, 3 runs): 0.895 vs
  Qwen3.6's 0.886. Round 3's sets are seen now, so this tells whether Qwen4 helps on new tissues; a claim would need
  a registered round 4 on fresh data.
- 2026-12-04, 18:25: item 1 and item 2 of `docs/ANALYSIS-BENCHMARK-MAP.md` prepared (`eval/PUBLIC-AGENT-2.md`;
  exploratory, development data). `eval/public_agent_suite2.py`: the 7 tier-2 public tasks (sheets and scorers of
  `public_agent_suite.py` unchanged) plus 7 new ones with sheets and scorers: survival (R `lung`), multiplex (drLumi
  xPONENT vs the vendor's Result block), DNA gel (GelGenie 0_Thermo, ladder identities per lane), bulk RNA-seq
  (pasilla vs the DESeq2 vignette), proteomics (HYE known ratios), 3-D (BBBC024 truth labels, F1 at IoU 0.5) and
  calcium (Neurofinder annotations, centroids within 5 px). Every new scorer reproduces the module-only numbers of
  `PUBLIC-VALIDATION.md` on the module's own outputs. **Version:** the frozen eval-v1.8-rc1, whose `benchanalyst/`
  is identical to main's today (the version of round 3 and of the Qwen4 ablation). **Model:** Qwen3.6, the model of
  every registered result; Qwen4 is not used, because on round 1's 10 sets (30 runs scored so far) it averages the same
  as Qwen3.6 (mean difference -0.003). Item 1 (14 tasks x 3 seeds) runs in `eval/chain_overnight_1205.sh` once the
  Qwen4 chain releases the GPU. The chain starts Qwen3.6 with a 23 h limit and leaves it and the tunnel running for
  the user's 10:00 demo. Afterwards, if eval-v1.9-rc1 is tagged and built by 03:30, it runs that candidate's scRNA
  development check. Item 2 (Claude Code, `eval/chain_cc_public.sh`, same task folders and scorers) is ready and its
  smoke run matched all 16 R values. It starts after the 3-D and manual-mode builds, to keep the subscription's usage
  limit clear. Package downloads are blocked during CC's runs so the frozen eval-v1.1 venv stays unchanged.
- 2026-12-04, 22:18: scRNA candidate 3 tagged: **eval-v1.9-rc1 = 8074e181** (branch
  `worktree-agent-ae7e762fae2c745b0`, from main at 6f3fef49; not merged into main, because without the model it is no
  better than v1.8). `eval/SCRNA-DIAGNOSIS-5.md` (on that branch) holds the details:
  - **What changed:** cell states beyond the curated panels, accepted only when they pass one data check. States come
    from a registered CellTypist model's fine labels (automatic; immune populations use Immune_All_Low), or from the
    model's own proposals (new tool `scrna_propose_states`, non-immune populations).
  - **Discipline:** developed on rounds 1-2 only; round 3 used once at the end as a pseudo-held-out check. No new
    cell types or set-specific thresholds.
  - **Without the model:**
    - Rounds 1-2, scripted: 0.705 vs v1.8 0.704 (CC 0.683). Replays of the 60 v1.8 real-model runs: 0.710 vs 0.709.
    - Round 3, scripted: 0.472 vs 0.478 (CC 0.631). Replays: 0.470 vs 0.477.
  - **Two real-model smoke runs** (one run each, not a measurement): airway 0.444 (v1.8 runs 0.453); prostate 0.604
    (v1.8 runs 0.448, CC 0.837), where the model renamed one cluster from its markers.
  - **The development check:** the model-proposal path can only be measured with the model. eval-v1.9-rc1 therefore
    gets the real-model check on the 30 seen sets, 3 runs each, in the overnight chain after item 1 (Qwen3.6, same
    suite, seeds and limit). Results go per round against eval-v1.8-rc1's recorded runs, with CC beside them.
  - **Any claim needs a registered round 4 on fresh data**, with the user's agreement.
  - **Frozen checkout:** `~/Code/cs2680-eval-v1.9-rc1`, built with `uv sync --frozen --all-extras` (leidenalg 0.11.0,
    celltypist 1.7.1).
- 2026-12-04, 22:25: model ablation done (exploratory; development data). The frozen eval-v1.8-rc1 with Qwen4-35B-A3B
  against the same version on Qwen3.6, all 90 runs finished (`eval/results/2026-12-04-qwen4-devcheck/stats.txt`):

  | sets | Qwen4 | Qwen3.6 | Claude Code | Qwen4 better (> 0.02) / worse | one-sided Wilcoxon (Qwen4 > Qwen3.6) |
  |---|---|---|---|---|---|
  | round 1 (10) | 0.656 | 0.656 | 0.620 | | p 0.46 |
  | round 2 (10) | 0.760 | 0.762 | 0.746 | | p 0.46 |
  | round 3 (10) | 0.489 | 0.477 | 0.631 | | p 0.16 |
  | all 30 | 0.635 | 0.632 | 0.666 | 8 / 4 | p 0.19 |

  - **Reading:** the same code with a newer model of the same size names cell types no better. The names come from
    the panels and references, and the model mostly accepts them.
  - **Decision:** Qwen3.6 (stable vLLM 0.31) stays the model of the evaluations and of the user's demo; Qwen4
    (nightly vLLM) is not adopted. The vision path stays untested.
  - **Cluster:** GPU job 29212 was released at 22:25, and the overnight chain started the Qwen3.6 job 29494.
  - **Poster:** this is the first panel of the A3 exploratory sheet beside the poster (`docs/poster/extra.html`,
    `make_extra.py`; every number read from the result files).
  - **Item 2:** Claude Code's arm (`eval/chain_cc_public.sh`) started at 22:18, after every build had reported.
- 2026-12-04, 22:30: **round S registered** (`eval/CONFIRMATORY-S.md`, the user's request "1, 2, 3" for benchmarks of the
  other assays; items 2-3 are the public suite already running in `eval/chain_cc_public.sh` and the overnight chain).
  Fresh synthetic tasks of the five assays added after eval-v1.1 (qPCR, plate reader, western blot, IF translocation,
  flow compensation), 3 per assay from new seeds, each qPCR / plate / blot task with one planted problem; arms BA
  (frozen eval-v1.8-rc1), SB (same model, plain Python, eval-v1.1) and CC; H6 error BA < SB and H7 planted problems
  caught BA > SB (one-sided sign tests over tasks, Holm). `eval/synth_round.py` implements the draw, measures and tests;
  its scorer passed a self-check on development data (seed 21: truth-perfect outputs score 0 and are caught; empty runs
  get the cap). The draw (seeds and planted problems, no data) was printed once before this commit while checking the
  script; it is a fixed function of the registered seed, so nothing could be chosen by it. The tasks are generated
  after this commit; the arms run by `eval/chain_round_s.sh`: CC after chain_cc_public.sh, BA and SB after 12:00 on
  2026-12-05 (after the user's demo) on the Qwen3.6 server the overnight chain leaves running.
- 2026-12-04, 22:33: round S tasks built (`eval/synth_round.py build`): 15 folders under
  `~/Code/cs2680-scratch/synth-round/tasks/`, truth and `plan.json` in `../truth/`, no file outside a task folder; the
  draw as registered (qPCR: low_efficiency, unstable_reference, high_replicate_sd; plate: bad_zprime, edge_effect,
  incomplete_curve; blot: saturated_band, smile, uneven_loading). Nothing opened but the file counts.
  `eval/chain_round_s.sh` started (log `eval/results/2026-12-05-round-s.log`).
- 2026-12-04, 22:45: **model switched to Qwen4** by the user's decision. This supersedes the 22:25 "Qwen3.6 stays".
  - **The evidence:** with the same code, Qwen4 is at least as good as Qwen3.6 on all 30 sets (0.635 vs 0.632; never
    significantly worse; 90 of 90 runs finished, median 9.7 min). It can also read images. It is not shown to be
    better (one-sided p 0.19).
  - **From now on:** BenchAnalyst's exploratory work and the user's demo run on Qwen4-35B-A3B (RadixArk NVFP4
    7d83fac3, nightly vLLM 0.35.0rc1.dev271, `docs/QWEN4-SERVING.md`). Every registered result (rounds 1-3) stays as
    it was, on Qwen3.6. A round 4 would name its model in its registration.
  - **Overnight:** `eval/chain_overnight_1205.sh` was stopped 15 minutes into item 1. Its partial Qwen3.6 runs are
    kept in `public-agent-v18/runs/ba_aborted_qwen36`. GPU job 29494 was released.
  - **Replacement:** `eval/chain_overnight_1205_q4.sh` starts Qwen4 (`serve_qwen4_job.sh`, 23 h limit). It then runs
    item 1 on Qwen4 (same 14 tasks, seeds and frozen eval-v1.8-rc1, runs in `runs/ba_q4`), then eval-v1.9-rc1's scRNA
    check on Qwen4 (`eval/results/2026-12-05-v1.9-devcheck-q4`).
  - **Baseline:** the v1.9 check compares per round with eval-v1.8-rc1 on Qwen4, the ablation's 90 runs, so the model
    is the same in both arms.
  - **Fallback:** if item 1 shows tool-use failures on Qwen4 in the assays scRNA did not exercise, the demo goes back
    to Qwen3.6 in the morning.
- 2026-12-05, 07:01: eval-v1.9-rc1's real-model development check done (exploratory; development data;
  `eval/results/2026-12-05-v1.9-devcheck-q4/stats.txt`). Both versions run on Qwen4, 3 runs per set, with the same
  suite, seeds and limit.

  | sets | v1.9 | v1.8 | Claude Code | v1.9 - v1.8 [95% CI] | v1.9 better in |
  |---|---|---|---|---|---|
  | round 1 (10) | 0.654 | 0.656 | 0.620 | -0.002 [-0.023, +0.017] | 4/10 |
  | round 2 (10) | 0.742 | 0.760 | 0.746 | -0.019 [-0.061, +0.000] | 3/10 |
  | round 3 (10) | 0.440 | 0.489 | 0.631 | -0.049 [-0.112, -0.005] | 2/10 |
  | all 30 | 0.612 | 0.635 | 0.666 | | |

  - **Reading:** with the model in the loop, the state splits (from the reference and from the model's proposals) cost
    accuracy. The authors keep the states the check accepts under one label, as the general-biology test of
    SCRNA-DIAGNOSIS-5 already warned.
  - **Decision:** eval-v1.9-rc1 is not merged into main and is not a round-4 candidate. eval-v1.8-rc1 on Qwen4 is
    the best version measured (0.635 over 30 sets, 0.489 on round 3 against CC's 0.631). A scRNA round 4 is
    therefore not proposed; it would very likely lose again.
  - **Next comparison with CC:** the next registered comparison should test judgement steps, not open-ended naming:
    planted defects with clean twins, experimental-unit tasks and question-only reproduction
    (`reports/Wet lab assay analysis practice.md`). It needs the user's agreement.
  - **Deviation:** the overnight chain left `c_liver_cd45neg` out of its stream lists. They were copied from
    `chain_qwen4_devcheck.sh`, which reused the smoke test's liver runs. The 3 liver runs were made at 06:40-07:01
    on the same job, and round 1 was restated with them.
- 2026-12-05, 08:15: items 1 and 2 scored (exploratory; development data for both arms;
  `eval/results/2026-12-05-public-agent-v18/`, `scores_both.txt`).
  - **BenchAnalyst:** frozen eval-v1.8-rc1 on Qwen4, 42 runs, 39 finished. 3 hit the 80-turn limit (Yuan seed 2, two
    dual-luciferase runs) with their tables written. Median 9 min per run.
  - **Claude Code:** 42 runs, 42 finished, none usage-limited. Median 3 min per run.
  - **Both reach the published, vendor or true value on most tasks:**
    - survival: 16/16 values match R in all 6 runs;
    - qPCR: Yuan ddCt -0.685 and Livak fold change 5.64;
    - BCA: within 0.01% (BA) and 0.04% (CC);
    - GDSC2: r 0.999;
    - IF: Z' 0.70-0.74;
    - gel: 97-98% of bands within 10%;
    - 3-D: F1 1.0.
  - **BenchAnalyst worse:**
    - Western blot: 4, 40 and 49% median error, against CC's 5 and 2% with one run writing no table. In the two bad
      runs the model typed lane boundaries for the total-protein scan instead of letting `wb_total_protein` register
      the cPARP lanes onto it, so the boxes sat one lane off; no check caught it. A guard is to be added.
    - Dual luciferase: 21, 21 and 51 of 51 constructs, against CC's 46-50.
    - Multiplex: 88% within 20% of xPONENT in all 3 runs (the module's narrower range), against CC's 96-98%.
    - Calcium: recall 0.10-0.22, against 0.28-0.41.
  - **Neither clearly better:** bulk RNA-seq calls (BA 971/971/1,434; CC 1,330 x 3; DESeq2 1,069) and proteomics
    (worst species error 0.05 in both; one BA run lost the species names).
  - **Scorer fix after seeing the runs:** the gel scorer now reads a size written with its unit ("15000 bp") as its
    number, for both arms. BA's runs had scored nothing before; CC's are unchanged.
  - **Reading:** with the method named, systems tie (`reports/Wet lab assay analysis practice.md`). Claude Code is
    faster and steadier. These tasks show BenchAnalyst's tool guards have gaps (blot lanes), not that it is better.
  - **Poster:** the second panel of the A3 sheet; the sheet also says BenchAnalyst now runs on Qwen4.
  - **Demo:** the app was started on main against Qwen4 (port 8820, home `~/.benchanalyst`). `09-survival-lung` ran
    end to end, 12 turns, one review card, values equal to R. Guide: `docs/TRY-IT.md`.
- 2026-12-06, 01:05: **eval-v2.0 = c6006563** (main; local tag, not pushed), the final version: the demo app and
  batch mode as merged on 2026-12-05. That covers:
  - the composer and the floating UI, status lights, folders and figures;
  - the experiment page, the environment card and Auto mode;
  - added steps and approved packages (both offered only when someone can approve them, so never in batch runs);
  - the start-sheet, sample-label and checkpoint fixes.

  It is named 2.0, not 1.10, because eval-v1.9-rc1 (not merged) holds the 1.9 number and main's tools have moved on
  from v1.8 (87 commits). Frozen checkout `~/Code/cs2680-eval-v2.0`, built with `uv sync --frozen --all-extras`
  (leidenalg 0.11.0, celltypist 1.7.1).
- 2026-12-06, 01:05: **Qwen4 matrix planned** (`eval/QWEN4-MATRIX.md`; exploratory; every task seen in development).
  - **Arms:**
    - BenchAnalyst eval-v2.0;
    - the plain sandbox (eval-v1.1 `ada_agent.py`);
    - Biomni A1 0.0.8, all three on Qwen4 with seeds 1001-1003, temperature 0.7 and top_p 0.8;
    - Claude Code's existing runs, with no new ones.
  - **Task selection:** one task set per analysis type that has CC runs, fixed before any new run:
    - the 14 public tasks;
    - round 3's 10 scRNA sets;
    - eval-v1.1 HSCT flow and the 5 ELISA plates;
    - the first 6 of round 2's SEA-AD donors, if time allows.
  - **Run rules:** 3 runs each; no run starts after 22:00 on 2026-12-06. BenchAnalyst's older runs are not reused.
  - **Scoring:** one 0-1 accuracy per run (the mapping is in the plan), intention to treat. A run without the scored
    output scores 0; infrastructure failures are re-run and not counted.
  - **Figure:** `docs/poster/make_matrix.py` (BenchAnalyst minus each system, in accuracy points, one row per
    analysis type; ties within 2 points).
  - **Dropped by the user's scope:**
    - BA/SB runs of round S, which keeps its own registration (no amendment was written);
    - the planted sets and rare populations;
    - other rounds' scRNA sets.
  - **Reused CC runs, scored with the same scorers:** scRNA 0.631 (as registered in round 3), HSCT F1 0.972, ELISA
    accuracy 0.90 (14 of 15 runs with output), IHC 0.57 over the 6 donors, and the 14 public tasks.
  - **Cluster:** GPU job 29811 (ba-qwen4).
- 2026-12-06, 11:20: the Qwen4 matrix is completed overnight, at the user's request (exploratory, as before).
  - **Why:** at 22:00, SEA-AD would have had only part of its runs ("complete the not run benchmark").
  - **What runs:** the same driver, seeds and settings. Only the runs still without a score are run, with 7 slots,
    and nothing starts after 06:30 on 2026-12-07.
  - **GPU:** job 29963 (ba-qwen4, the same `serve_qwen4_job.sh`) is queued with `--dependency=afterany:29811`. It
    starts when 29811 reaches its 23-hour limit (about 23:55), so there is still one GPU at a time.
  - **Handover:** a run cut off by the handover dies on the connection and is re-run, as an infrastructure failure.
  - **Chain:** `eval/chain_qwen4_matrix_complete.sh` (PID 71905) waits for the main chain to end, and keeps the
    22:00 versions of `long.csv` and the figures as `long_at_cutoff.csv` and `at_cutoff_*`. It then rewrites
    `long.csv`, the figures and the scorecard, and releases the GPU.
  - **Tunnel:** `eval/tunnel_watchdog.sh` gains an auto mode that follows the server's node across the handover.
- 2026-12-06, 15:36: SEA-AD is trimmed to one run per donor and system, at the user's request for a shorter run.
  - **Why:** the GPU is saturated, so more runs at once do not help (`eval/QWEN4-MATRIX-NOTES.md`, 14:30). The only way
    to finish sooner is to run fewer runs.
  - **What runs:** SEA-AD rep 1 (seed 1001) for all 6 donors and the three arms, 18 runs instead of 54. Reps 2 and 3 are
    not started. Every other cell keeps its 3 runs.
  - **How:** `eval/trim_seaad.py` sets the running driver's live CPU-heavy cap so it can start no run past SEA-AD
    rep 1. It ends the driver once the rest is scored, and the chain then collects as before.
  - **In the figure:** the SEA-AD row is the mean of 1 run per donor (6 runs per arm), and it is marked 1/3.
  - **Outcome (20:08):** the trim did not take effect. `eval/trim_seaad.py` lowered the cap only after it saw a run end,
    but the driver starts its next run at that same moment. So each SEA-AD rep 1 run that ended let a rep 2 or 3 start.
    All 54 SEA-AD runs ran, and the matrix finished at 20:08 with every cell at 3 runs, as first designed. The figure
    and the poster use all 3 runs. The script is fixed: with no wanted run left, the cap is 0.
- 2026-12-11: **Claude 5.5 as the calling model, and tool fixes from its runs** (exploratory, development data;
  branch `claude-fixes`, merged into main 2026-12-11; details and tables in `eval/CLAUDE-CALLER-NOTES.md`).
  - **Why:** a task a strong caller still fails is the tool's problem, not the model's. Provider `claude` (the
    `claude -p` CLI as a plain model call) and `eval/claude_matrix.py` ran the weakest Qwen4-matrix tasks with Sonnet
    5.5 and Opus 5.5.
  - **Changed scored behaviour:** multiplex standards off by 10^k are corrected (a finding says so) and one scalar
    `serial` for analytes with their own tops is refused; the proteomics DE table carries `protein_ids`; the NB GLM
    keeps floor-start dispersions at the bound as DESeq2 does (pasilla within 1% of DESeq2 1.52) and is `bulk_de`'s
    default for groups of 4 or fewer; calcium seeds come from a soma-scale partial correlation and ROIs are cut at 0.3
    of their peak; a `claude`/`codex` caller names scRNA clusters from their markers (the local model's rule is
    unchanged); the citation checker accepts method constants (95% CI, 90-110%, FDR < 0.1).
  - **Data used:** public tasks (development); Neurofinder 00.00's three quadrants outside the benchmark crop for
    calcium (the crop checked once at the end); round 2's ten scRNA sets for the naming rule (seen). Round 3 was
    read only to classify failures; no panel or threshold was fitted to it.
  - **Tried and dropped (not in the branch):** a "broad label" warning for frontier callers (a label on >= 25% of
    the cells over >= 3 clusters, with the genes that set its clusters apart), aimed at the lung organoid's 19
    "type II pneumocyte" clusters. Round 2 with Sonnet, one run per set: mean ARI 0.756 -> 0.737; tendon 0.810 ->
    0.606 (Sonnet split the authors' fibroblasts into tenocytes), the other nine within 0.014. A narrower version
    (only clusters that are cycling while the rest of the label is not) was checked by script on the same runs: it
    would fire on CRC's cycling malignant clusters (the authors keep "malignant cell"; split, 0.734 -> 0.575) and one
    forebrain cluster (no gain), so it was not run. Round 3 was not run with either.
  - **Web search (Claude caller, off unless asked):** `AgentConfig.web_search` / `analyze --web-search` /
    `claude_matrix.py run --web` give `claude -p` its WebSearch and WebFetch tools; each search and page opened is
    recorded in the reply. Off by default, so batch runs and every number above are without it; runs with it are a
    separate condition under their own tag. In the app it is on unless the scientist turns it off. Seen check on
    the lung organoid (round 3, tag `web`): Sonnet 0.108 (no search), Opus 0.037 (one search, for the dataset's own
    labels; none found); both kept "type II pneumocyte" for most cells.
- 2026-12-12, 18:00: **Round 4 registered** (`eval/CONFIRMATORY-4.md`; confirmatory). BioAnalyst with Claude Sonnet 5.5
  as its model against Claude Code with Sonnet 5.5, on 10 new CELLxGENE scRNA sets, 3 runs per set per arm.
  - **H6:** BA's scRNA ARI is higher than CC's (one-sided exact Wilcoxon). Secondary: non-inferiority with a
    margin of 0.10.
  - **Both arms:** `--effort high`, no web search, no user settings, the CLI's auto-updater off.
  - **Data:** round 3's rule, seed 20261212, round 3's collections excluded. Built into `~/Code/bioanalyst-data/round4/`.
  - **Before the draw:** the code the file lists, a runner check on round 2's sets, then the tag `round4-ba`.
  - **The user's cap:** no run starts once the 5-hour window is past 50%.
- 2026-12-12, 18:55: **Round 4: the code before the draw, and the runner check** (`eval/CONFIRMATORY-4.md`, steps 2;
  development data only; nothing drawn).
  - **Code:**
    - `baselines/run_claude_code.sh` gains `CC_MODEL`, `CC_EFFORT` and `CC_ISOLATED`. With none set it is the
      eval-v1.1 runner.
    - `eval/draw_confirmatory.py --round 4`.
    - `eval/build_round4.sh`.
    - `eval/run_round4.py`. Before each pair of runs it reads the 5-hour window from the CLI's `rate_limit_event`,
      with a one-word Haiku request.
    - `eval/confirmatory_stats.py --data`.
    - 36 tests pass. The `benchanalyst` package is unchanged.
  - **CC's environment:** `~/Code/bioanalyst-data/round4/cc-venv`, from `uv.lock` without the project (Python 3.13.7,
    scanpy 1.13.0). `benchanalyst` cannot be imported from it.
  - **Runner check** (CC with Sonnet 5.5 at effort high, one run on each of round 2's 10 sets, CLI 2.1.339): passed.
    - Every run's init event shows `claude-sonnet-5-5`, with no hook, none of the user's plugins and no MCP server.
    - No WebSearch or WebFetch was offered or called.
    - All 10 wrote both deliverables, with no error.
    - Mean ARI 0.753. BA with Sonnet on the same sets (2026-12-11, the CLI's default effort) scored 0.756.
      BA was better on 5 sets and CC on 5 (2 equal to three decimals).
  - **"No plugin" in the check means the user's plugins.** The CLI's own built-in plugins (source `@builtin`:
    cc-plugin-sec-default, -agents-md, -telemetry, -privacy, -plugin-authoring, -verbs, -easel) load whatever the
    setting sources are. Round 3's runs had them too.
  - **Found in rounds 2-3's CC runs; their results don't change:**
    - Those runs loaded the user's plugins (biomanager, pdf-viewer, workflow-skills, productivity) and 38 MCP
      servers, among them claude.ai connectors (PubMed, bioRxiv, Gmail, Google Drive). WebSearch was offered.
    - In the 60 runs, no MCP, web, skill or agent tool was called.
  - **Driver smoke (BA):** one BA run through `run_round4.py` (r2_kidney_normal, Sonnet, effort high): 173 s,
    ARI 0.920.
  - **Usage, measured:** the 10 CC runs and the BA run took the 5-hour window from 11% to 17%. A CC run with Sonnet
    takes about 0.5%; a BA run takes about 2% (2026-12-11).
    - Round 4's estimate: about 30 x 2% + 30 x 0.5% = 75%. That is about two windows at the 50% cap, not three.
- 2026-12-12, 19:05: **Round 4: the tag `round4-ba`** (`eval/CONFIRMATORY-4.md`, step 3) at 1c79270, before the draw.
  - It holds the code for both arms: BioAnalyst, and Claude Code's runner and environment lock.
  - It is BioAnalyst `main` at 33879dd (the registration) plus only the round-4 scripts above. No scored behaviour
    changed between the registration and the tag.
  - No code changes after the draw.

- 2026-12-12, 20:17: **Round 4: the exclusion lists, the draw and the build** (`eval/CONFIRMATORY-4.md`, step 4;
  `eval/CONFIRMATORY-4-DATA.md`).
  - **Exclusion lists** committed before the draw (0badf6b). Their entries are the same as round 3's: 49 DOIs, and 7
    studies without a DOI with one matching collection (Voigt 2019).
  - **Draw** at 20:17 at 0badf6b. 2,306 datasets in the index; 157 passing in 72 collections; 30 after the used
    collections, 25 after the DOIs, 24 after first author and year. 10 drawn with `default_rng(20261212)`. The draw,
    its stderr and the dry run are kept outside the repo in `~/Code/bioanalyst-data/round4/`.
  - **Build** at 20:23 with `eval/build_round4.sh` from a worktree at `round4-ba` (`~/Code/bioanalyst-data/round4/ba-code`,
    its own `.venv` from `uv sync --frozen --all-extras`), Python run isolated. 10 task folders, no builder warnings.
    No expression value or label was looked at.
  - That worktree is the code both arms run (`run_round4.py --code`).
- 2026-12-12, 21:15: **Release 0.1.0 preparation on branch `release-0.1`, after round 4's tag.** Round 4 runs the
  code at `round4-ba` (its own worktree, `run_round4.py --code`), so none of this reaches its runs.
  - Changes the agent sees: the prompts name it BioAnalyst (was BenchAnalyst); a new tool, `write_stored_table`
    (a stored table, a custom step's for one, as the sheet's file); `outputs_check` skips file-name patterns
    (`_reads.csv`, `*_map.csv`), the dual-luciferase bug of `eval/QWEN4-MATRIX-NOTES.md` item 4; a stop on an
    unreachable model says what to do. None was tuned on any benchmark set; none is measured.
  - Found by hand on GDSC2 (DEL, plate 2956, public data): a custom step written by hand (weighted 4PL, absolute
    IC50) against GDSC's published fits: r 0.991 on log10 IC50 (32 drugs in range on both sides), median 1.15-fold,
    94% within 2-fold, range calls consistent for 97% of 79. Not a benchmark: one plate, the fit written with the
    published values available.
- 2026-12-13, 07:30: **0.1.1: lung tip progenitors and calcium seeds (development data only).** Round 4 runs the code
  at `round4-ba`, so neither reaches it.
  - **scRNA reference** (`scrna_reference.py`, version 2026-12-13): a "lung tip progenitor cell" type (child of type II
    pneumocyte; tip markers against the mature type II genes) and suggestions that go down more than one family
    level. Designed from the literature's markers and checked against round 3's lung tip organoid author labels
    (development since 2026-12-05). `eval/scrna_scripted.py` (no model) on all 40 development sets: the organoid
    0.045 -> 0.329, the other 39 unchanged (mean 0.666 -> 0.673). Sonnet 5.5 calling the tools, one run: 0.059 ->
    0.401.
  - **Calcium** (`calcium.py`): weaker seeds kept when the ROI's trace shows a transient; seeds 0.3 diameters apart.
    Developed on Neurofinder 00.00's three quadrants outside the benchmark crop (1,800 frames): F1 0.311 -> 0.335;
    the benchmark quadrant and crop checked once at the end: 35 of 99 on the crop (was 33). A suite2p-style detector
    was prototyped and dropped (dev F1 0.24-0.31). `eval/PUBLIC-VALIDATION.md`'s Neurofinder numbers (run 3) predate
    this change.
- 2026-12-13, 11:45: **After 0.1.1: why calcium misses cells, and the release tried by hand again** (exploratory;
  development data only; no code changed).
  - **Which annotated cells fire at all:** on Neurofinder 00.00's three development quadrants (1,800 frames, the
    benchmark quadrant not opened), each annotated cell's mean trace over its own pixels was scored by its largest
    transient (high-passed against a 30 s running mean, in robust SD, as `_transient_snr`), against 450 random
    soma-sized disks away from every annotation. Of 230 annotated cells, 68 rise above the disks' 95th percentile
    (43 above the 99th). The detector finds 47 of those 68 and 38 of the 43, but only 21 of the 162 quiet cells. Most
    misses are cells silent in these frames: no detector that looks for activity (suite2p's included) can see them;
    only segmenting cell shapes in the mean image could (for example cellpose, which needs PyTorch; not tried).
  - **Tried and dropped:** adding shape candidates from the mean image (donut or disk template, normalized
    cross-correlation, 0.6 diameters from any ROI) to the detector's ROIs: dev F1 0.335 -> 0.349 at best (4 more
    cells of 230, 3 of them in one quadrant), too small to keep.
  - **By hand on public data, on main at 0e15f30 (0.1.1),** through the routes the screens use: Livak 2001 qPCR,
    well A9 corrected in the well table: kidney c-myc 5.64-fold, ddCt -2.50 (published 5.6, -2.50). FlowCAP-I HSCT,
    4 subjects gated by hand (live, donor/host quadrants, Mac1 in each): 0.62 pp mean absolute error against the
    FlowCAP labels, worst 1.88 pp. 10x PBMC 3k: all 13 notebook cells run, a label renamed in code and sent back
    as the analysis's annotation.
  - **The no-model public checks re-run on 0.1.1** (`eval/public_validation/`; their saved results dated from
    2026-12-07, before the 2026-12-11 fixes, and are refreshed here). Bulk RNA-seq, pasilla: 1,058 genes at padj <
    0.1 against DESeq2's 1,069 (was 1,171), 845 at 0.05 against 853 (was 938), dispersion prior variance 0.536 against
    DESeq2's 0.535 (was 0.746). Multiplex, drLumi against xPONENT's own concentrations: standards in range 372/480
    (was 344, the lost-decimal fix), values above the standards now flagged as such (70 that xPONENT calls >ULOQ),
    within 20% 0.867 of 1,483 pairs (was 0.883 of 1,471), median ratio 1.020 (was 1.026). Proteomics (3 HYE
    benchmarks) unchanged.
  - **scRNA naming re-run on 0.1.1** (`eval/scrna_scripted.py`, no model, the same 40 development sets): mean ARI
    0.673, every set identical to the pre-release run (lung tip organoid 0.329).
- 2026-12-13, 22:30: **Calcium ROIs with Cellpose-SAM: developed, then registered before one check on the benchmark
  crop** (development on Neurofinder 00.00's three quadrants outside the benchmark crop, 1,800 frames; the benchmark
  quadrant and crop not opened during it).
  - **What changed:** `calcium_detect_rois` gets method `cellpose` (cellpose 4.2.1.1, model `cpsam_v2`, installed
    outside the lock as for IHC) on a two-channel image, the mean image and the correlation image, rescaled to the
    stated diameter, cellpose's own thresholds, size filter 0.25-4 x the disk. The default becomes `auto`: cellpose
    when cellpose and its weights are on the computer, else `correlation` (an info finding says why); the method
    used is what the recipe records, and a replay without cellpose is refused (environment.json keeps the weights'
    sha256).
  - **Development (all on the three dev quadrants, 230 annotated cells, 5 px centroid rule):** the 0.1.1 detector
    F1 0.335 (recall 0.291, precision 0.394). Cellpose alone: mean + correlation image at the stated 12 um, cell
    probability 0: F1 0.615 (0.539 / 0.717); the same at -1: 0.628, but masks 1.58 x the annotated cells' area
    (0.0: 1.29 x) and on the synthetic test movie about twice the true cells, so 0 was kept. Mean image alone:
    0.55-0.61; correlation image alone: 0.21-0.40; max image: under 0.33; adding the detector's ROIs (all, or only
    unflagged) to cellpose's lowered F1 (0.50-0.58). Older weights `cpsam`: 0.53-0.57. Of the 68 cells active above
    the background's 95th percentile, cellpose (prob. 0) finds 56 (detector 47); of the 43 above the 99th, 39 (38);
    of the 162 quiet cells, 69 (21). Masks on the Mac GPU (MPS) and the CPU agree on 99.97% of pixels; the CPU takes
    108 s a quadrant, the GPU under 1 s, so the GPU is used when present.
  - **Registered check, before it is run** (one run, no parameter changed after it): the benchmark crop
    (`nf0000_vS1_crop.ome.tif`, 256 x 256 px, first 1,800 frames, 99 annotated regions with their centroid in the
    crop), through `module_calcium`'s pipeline (load at 7 Hz and 0.87 um/px, motion correction, ROIs at 12 um),
    once with `correlation` (the comparator; 0.1.1 found 35 of the 99 there) and once with `cellpose`, scored as
    `score_calcium` scores the task (5 px centroid, one-to-one). **Rule:** `auto` keeps cellpose as its first
    choice only if cellpose's F1 on the crop is higher than correlation's; otherwise `auto` stays `correlation` and
    `cellpose` is only available by name. Secondary, reported whatever it shows: `calcium_neurofinder.py` (all four
    quadrants, all frames) with the three arms.
- 2026-12-13, 23:30: **The registered calcium check, and the 'active' call** (the check as registered at 22:30; then
  exploratory work on development data).
  - **Registered check, result:** on the benchmark crop, `correlation` found 62 ROIs, 35 of the 99 annotated cells
    (recall 0.354, precision 0.565, F1 0.435; the same 35 as at the end of 0.1.1); `cellpose` 73 ROIs, 59 of 99
    (0.596, 0.808, F1 0.686). By the rule, `auto` keeps cellpose as its first choice. Secondary
    (`calcium_neurofinder.py`, all four quadrants, all 3,024 frames, not independent of development): cellpose F1
    0.640 (IoU >= 0.5: 0.494), correlation 0.371 (0.194), mean image 0.234.
  - **The 'active' call (development quadrants, 1,800 frames):** with cellpose's ROIs the crop was 98.6% active.
    Soma-sized disks placed away from every annotated cell and ROI, analysed as ROIs, had at least one event 79 of
    120 times (66-89% of the package's own background sites per quadrant): neuropil left after subtraction passes
    the 3-SD event test. New rule: an ROI is active when its largest event (in its noise SD) exceeds the 95th
    percentile of the largest events of background sites (disks one cell diameter wide on a grid, half a diameter
    plus 2 px from any ROI, own neuropil ring, the same baseline and event test; at least 20 sites, else the old
    rule with a finding; not in ratio mode). Cross-validated (level from half the sites, tested on the other half):
    32 of 372 background sites pass (8.6%); clearly active annotated cells 54 of 55 called active, quiet ones 27 of
    69 (before: 64 of 69); cellpose ROIs 108 of 173 active. Levels 7.8-9.2 SD across the three quadrants.
  - **Artifact frames:** over all 3,024 frames the new rule called only 8% of q0_0's ROIs active: the background
    sites' largest events sat around the 56 blank frames (2180-2237), where the rolling-percentile baseline dropped
    and dF/F of dim background sites rose 10-150 SD. Frames with residual motion or failed registration (from motion
    correction), blank frames and frames whose field mean is more than 6 robust SD below its median are now filled
    in from the good frames on either side for the baseline, and no event may peak within 2 s of one. q0_0 over all
    frames: level 59 -> 12.4 SD, 71% active (83% on its first 1,800 frames). Over all frames, cellpose's ROIs per
    quadrant are 71, 46, 21 and 56% active; the benchmark quadrant's 21% (69% on the crop's 1,800 frames) is not
    investigated, since that would be developing on it.
  - **Synthetic movies:** cellpose (real weights) finds 15-16 of 16 cells; at cell probability -1 its masks were
    about twice the cells' area and nine were dropped by the size filter, one reason 0 was kept; its size limit is
    4 x the stated disk (2.5 x for the other methods), which changes nothing on Neurofinder (largest mask 177 px).
    A movie with half its cells silent: the silent cells are not called active (test).
- 2026-12-14, 10:30-19:33: **Round 4: the runs** (`eval/CONFIRMATORY-4.md`, step 5). `eval/run_round4.py` at
  `round4-ba`, on the laptop, both arms Claude Sonnet 5.5 at effort high, claude CLI 2.1.339 (autoupdate off).
  - **Usage:** a pair of runs took about 3% of the 5-hour window. The driver waited once at the 50% cap
    (15:59-18:42). The round took two windows, as estimated on 2026-12-12.
  - **No run was stopped by the usage limit.** All 60 scored runs finished.
  - **Deviation: the disk filled twice, and 8 runs were re-run as infrastructure failures.**
    - **First stop, about 11:26-11:29:** BA and CC kidney r3 and breast r1. BA's runs exited 120 with empty logs;
      CC's show "No space left on device". The driver then died writing its log.
    - **Second stop, about 14:06-14:09:** BA and CC breast r3 and mesonephros r1. CC breast r3 exited 0 but wrote
      neither deliverable, saying the disk was full. Mesonephros r1 failed at the start on both arms.
    - **Cause:** the CC arm's own runs. Each Claude Code session saved intermediate `.h5ad` files, 0.2-13 GB a
      run, in the scratch folder the CLI gives it (`/private/tmp/claude-501/s/<id>/scratchpad`), and nothing
      removed them.
    - **What was done:** the registration names only usage-limit stops as infrastructure failures; these were
      treated the same way.
      - The runs' folders, logs and `runs.jsonl` lines are kept unchanged in
        `~/Code/bioanalyst-data/round4/runs/infra_failed_disk/`, with a README.
      - Space was freed (the user freed most of it) and the driver restarted at 13:48 and 15:18. The stops came at
        the front of the order, so the re-runs ran in their own slots, each pair's two arms together.
      - None of the 8 had written `cell_labels.csv`.
    - **CC kidney r2 met the full disk too** (its 6.8 GB intermediate could not be saved at 11:22). It went on, wrote
      both deliverables and ended normally, so it is kept and scored (ARI 0.691).
    - **The scratch folders were not deleted during the round.** The 32 ended CC runs' folders (107 GB by `du`) were
      deleted after the last run, with the user's approval, and logged in `runs/scratch_cleanup.log`.
  - **Deviation, minor:** the CLI version is written into CC's run folders only (`cli_version.txt`), not BA's as the
    registration says. BA's runs used the same binary over the same hours; all 30 CC runs recorded 2.1.339.
- 2026-12-14, 19:45: **Round 4 complete** (`eval/CONFIRMATORY-4-RESULTS.md`; `results/2026-12-14-confirmatory-r4/`).
  **H6 not supported.** BA 0.615 vs CC 0.658, BA - CC -0.043 [-0.108, +0.016], BA better in 4 of 10, one-sided
  Wilcoxon p 0.884.
  - **Sensitivity:** paired t p 0.908. The mixed model's coefficient is -0.043, two-sided p 0.022, in CC's favour.
  - **Non-inferiority (margin 0.10): not shown.** The lower CI end is -0.108.
  - **Secondary:**
    - completion 1.00 both;
    - run SD median 0.016 vs 0.039 (p 0.49);
    - wall time median 283 s vs 277 s.
  - **Sensitivity, not registered:** with the 8 disk-stopped runs scored 0, the result is -0.032 [-0.130, +0.052],
    p 0.884.
  - **Post-hoc reading:** BA lost most on the embryonic gonad (-0.252) and thymic epithelium (-0.119). There it gave
    one generic label ("epithelial cell", "medullary thymic epithelial cell") to author types that CC separated
    (pre-granulosa, coelomic epithelium, AIRE+ and post-AIRE mTECs).
- 2026-12-28: **PBMC development sets for scRNA annotation, and three annotation changes made on development data only**
  (exploratory; `eval/RECENT-PAPERS-EVAL.md` "Next plan" item 7). The recent-papers RA PBMC task
  (`scrna_binvignat2024`, CELLxGENE dataset d18736c3, collection e1a9ca56) showed CD8 T cells named NK or CD4 T,
  dendritic cells inside a CD4 T cluster, and two mixed B/T clusters named "platelet (low confidence)". By the house rule
  the fixes were developed without that task.
  - **Development sets added** (`eval/scrna_scripted.py` DEV): three CELLxGENE PBMC datasets from the public Census
    bucket (2025-11-10 h5ads), each drawn to about 20,000 cells per donor in proportion
    (`eval/make_cellxgene_task.py --max-cells 20000`, seed 20261228). None of their dataset or collection ids appears in
    `eval/`, `PROTOCOL.md` or `docs/` (checked by grep before download), and none is the evaluation dataset or collection.
    - `pbmc_chip`: Heimlich et al. 2024 (Blood Advances), clonal haematopoiesis and control PBMCs, 10x 3' v3, dataset
      19e46756-9100-4e01-8b0e-23b557558a4c (collection 0aab20b3-...), 20,000 of 66,985 cells, 24 donors, 9 author types
      (CD4 T, CD8 T, NK, CD16+ NK, CD14 monocyte, B, dendritic cell, platelet, erythroid). Low depth; its CD4/CD8 labels
      disagree with CD4/CD8A detection in places, so it is read at the lineage level.
    - `pbmc_hao`: Hao et al. 2021 (Cell), healthy PBMCs labelled with CITE-seq, 10x 3' v3, dataset
      ed5d841d-6346-47d4-ab2f-7119ad7e3a35 (collection b0cf0afa-...), 20,000 of 161,764 cells, 8 donors, 30 types.
      Some subset panels (`scrna_panels.json`, source `hao2021`) cite this paper's published markers, so it is not
      independent of them.
    - `pbmc_covid`: Arunachalam et al. 2020 PBMCs (COVID-19 and healthy) as annotated by Jin et al. 2021 (iScience),
      10x 3' v3, dataset 59b69042-47c2-47fd-ad03-d21beb99818f (collection b9fc3d70-...), 19,997 of 49,139 cells,
      12 donors, 25 types.
    - The existing development sets were rebuilt from the same bucket (their datasets found by collection and cell
      count); dental pulp reproduced its recorded ARI (0.969). Data are kept outside the repository.
  - **Changes** (`assays/scrna.py`; tests `tests/test_round3_scrna.py`):
    1. *Marker gates for T and NK cells.* In a T or NK cluster each cell is classed T vs NK by the share of CD3D/CD3E/
       CD3G/TRAC vs KLRF1/NCAM1/FCER1G/SH2D1B it detects (a lead of 0.25), then CD8 (CD8A and CD8B both, no CD4/CD40LG)
       vs CD4 (CD4 or CD40LG, no CD8A/CD8B); undecided cells take their decided neighbours' majority when half their
       kNN weight is decided. Cells the gates place in another of CD4 T, CD8 T and NK than their name move there when
       they make a part of the mixed-cluster size (20 cells and 15%); the result is named part by part. Where a
       re-clustering split the cluster into subtypes of one family, the gates correct those parts (a Treg part stays).
       The CD8 rule needs both genes because a CD8A or CD8B read is seen in 15% of `pbmc_chip`'s author CD4 T cells
       (CD8A in 14-21% of NK cells on the three sets); CD8A with CD8B and no CD4/CD40LG is seen in 0-4% of author
       CD4 T cells and 28-59% of author CD8 T cells.
    2. *Parts that rule out the cluster's type.* In the mixed-cluster check, a re-clustering part whose markers rule out
       the cluster's type counts as its own (other-lineage) suggestion even below the split score (a `pbmc_chip` pDC
       cluster held 93 low-depth T cells); a part of another lineage needs 5% of the cluster instead of 15%.
    3. *Mixed and unresolved clusters.* When a cluster's markers rule out every type they support and the best
       remaining type scores below 0.2 without its lineage's markers, the suggestion is "mixed cluster (A + B markers)"
       (two lineages present above the ambient floor) or "unresolved cluster (no type's markers)", never that type
       (no development set has such a cluster; checked on synthetic data).
  - **Scripted ARI, before -> after** (`eval/scrna_scripted.py`, no CellTypist): pbmc_chip 0.662 -> 0.662, pbmc_hao
    0.844 -> 0.845, pbmc_covid 0.759 -> 0.763, dental_pulp 0.969 -> 0.969, ts_skin 0.728 -> 0.729, ts_pancreas
    0.827 -> 0.827, kidney_immune 0.620 -> 0.631, endometrium_immune 0.770 -> 0.762, hippocampus 0.977 -> 0.977.
    Endometrium's loss: 42 cells changed label, 37 of them author "hematopoietic precursor cells" in one NK cluster
    whose re-clustering part had been named gamma-delta T and now joins NK (the gates class those cells NK). The CHECK
    and confirmatory sets were not run.
  - **Evaluation task run once after development** (2026-12-28, after the code and the numbers above were final; no
    change made after it): `eval/recent_papers/scrna_binvignat2024.py module` gave ARI 0.321 vs the 15 author types
    (0.330 in the committed result file), 0.269 vs the 18 subsets (0.276), 0.470 vs the 5 lineages (0.476). The
    1,234 cells of the two mixed B/T clusters are now "unresolved cluster (no type's markers)" instead of a
    muscle/platelet name; the CD8 T share is unchanged (1.7% vs the authors' 6.6%), so the CD8 gates did not transfer
    to this task. Its result files were restored to the committed version.
- 2026-12-29: **scRNA CD8 T cells on PBMC: investigated on development data; no change kept** (exploratory;
  `eval/RECENT-PAPERS-EVAL.md` round-3 "Next plan" item 9). Only `pbmc_chip`, `pbmc_hao` and `pbmc_covid` were used.
  Their data and the scripts stay outside the repository. The evaluation task, the CHECK sets and the confirmatory
  sets were not run or inspected.
  - **The failure does not reproduce on the development sets.** These are scripted runs on the committed code. Recall
    counts author CD8 T cells (any subset) named as any CD8 T type.
    - CD8 T, P/R: chip 0.767/0.939, hao 0.860/0.932, covid 0.745/0.888.
    - CD4 T, P/R: chip 0.971/0.816, hao 0.896/0.983, covid 0.953/0.907.
    - NK, P/R: chip 0.929/0.808, hao 0.964/0.961, covid 0.933/0.977.
    - The errors that remain run the other way: author CD4 T cells named CD8 T (887, 83 and 368 cells).
    - Two stress versions of the same sets did not reproduce the failure either:
      - coarser clusters (`scrna_process` resolution 0.5): CD8 recall 0.919 / 0.935 / 0.874;
      - counts binomially thinned to 40% (chip: mean 939 UMI per cell): CD8 recall 0.784 / 0.861 / 0.856. On chip the
        lost CD8 cells sit in a CD4 cluster (358 of its 3,869 cells, 9%, below the gates' 15% part floor) and in the
        NK parts of mixed CD8/NK clusters.
  - **Detection depth** (per cell, among cells the T-vs-NK gate calls T):
    - The CD8 rule (CD8A and CD8B, no CD4/CD40LG) passes this share of author CD8 T cells:
      - full depth: 27% / 66% / 53% (chip / hao / covid);
      - half the counts: 13% / 39% / 36%;
      - a quarter: 5% / 18% / 16%.
      It needs two reads, so it falls roughly with the square of depth.
    - CD4 or CD40LG (without CD8A/CD8B) is seen in only 14% / 53% / 44% of author CD4 T cells. So at low depth most
      T cells stay undecided: on chip at 40%, 2,948 of the 3,997 cells of a CD8/NK cluster.
    - Either CD8 gene alone passes 60% / 92% / 73% of author CD8 T cells, but also 13% / 2.2% / 6.8% of author CD4 T
      cells.
    - Two of CD8A, CD8B and LINC02446 (a CD8 naive/central-memory marker in Hao 2021) passes 32% / 73% / 58% of
      author CD8 T cells, at 6.4% / 0.0% / 4.4% of CD4 T cells.
  - **What was tried.** Each change was put behind a switch, run through the scripted markers → subcluster → annotate
    steps on each set, then removed. Scripted ARI chip / hao / covid, from 0.6620 / 0.8449 / 0.7634:
    1. *CD8 rule: two of CD8A, CD8B and LINC02446.* 0.6620 / 0.8449 / 0.7636. CD8 recall did not change.
    2. *Gates in more clusters, with a lower floor.* The gates also ran in clusters whose re-clustering found both T and
       NK parts, and a gated part needed 5% of the cluster instead of 15%. Result: 0.6613 / 0.8450 / 0.7638, with CD8
       recall -0.004 / +0.001 / -0.009. Together with change 1 the result was 0.6586 on chip and 0.7639 on covid.
       - On chip thinned to 40%, together with change 3, it fell from 0.698 to 0.666: 235 cells of the CD4 cluster
         moved to NK.
       - Without the lower floor the gates move nothing there: in the mixed CD8/NK clusters they mostly agree with
         the re-clustering parts, and the cells left over are undecided.
    3. *Sub-clustering before the gates.* Each T/NK cluster was re-clustered (Leiden, resolution 1.0, on its own
       cells). A part's undecided cells took the gate type of its decided cells when that type held at least 60% of
       at least 10 decided cells. Result: hao 0.8449 (CD8 P/R 0.862/0.932). Chip at 40% was unchanged at 0.698.
    4. *Re-clustering a CD4 cluster* on its own HVGs and PCA, against the shared PCA (offline; chip at full depth and
       at 40%). Neither gave CD8-pure parts. The part richest in CD8 held 223 author CD8 T cells and 313 CD4 T cells.
    - A rule that classes a T cell CD8 on either gene alone was dropped. At 40% depth, together with change 3, it
      called 1,234 cells CD8 in a chip CD4 cluster, 993 of them author CD4 T cells.
    - None of the changes raised CD8 recall on any set by more than 0.003. `assays/scrna.py` is unchanged.
    - The scripted ARIs are those of the 2026-12-28 entry, reproduced for chip (0.662), hao (0.845) and covid (0.763).
      The other development sets were not rerun because no code changed.
  - **Reading:** at resolution 1.0 these sets' CD8 T cells form their own clusters, so the gates have little to do.
    Where CD8 T cells do sit inside CD4 or NK clusters (the thinned stress version), the per-cell CD4/CD8 genes are
    too sparse for marker gates to recover them, and looser rules mislabel CD4 T cells. Development data do not show
    what makes the evaluation task different. A further change needs a development set where CD8 T cells sit inside
    NK or CD4 clusters at native depth (for example a lower-depth PBMC set), or a reference-based classifier
    (`scrna_celltypist`, outside these numbers).
- 2026-12-30: **scRNA CD8 T cells on PBMC: two more development sets, at low depth and in 5' chemistry; the failure
  does not reproduce; no change** (exploratory; `eval/RECENT-PAPERS-EVAL.md` round-4 "Next plan" item 6). The
  evaluation task, the CHECK sets and the confirmatory sets were not run or inspected. Data and scripts stay outside the
  repository.
  - **Development sets added** (`eval/scrna_scripted.py` DEV), drawn like the 2026-12-28 sets
    (`eval/make_cellxgene_task.py --max-cells 20000`, seed 20261228) from the public Census bucket (2025-11-10 h5ads).
    None of their dataset or collection ids appears in `eval/`, `PROTOCOL.md`, `docs/` or `results/` (checked by grep
    before download), and neither is the evaluation dataset or collection.
    - `pbmc_wilk`: Wilk et al. 2020 (Nat Med), COVID-19 and healthy PBMCs, **Seq-Well** (median 1,316 UMI and 811 genes
      per cell), dataset 456e8b9b-f872-488b-871d-94534090a865 (collection a72afd53-...), 20,000 of 44,721 cells,
      13 donors, 19 author types (its "naive T cell" type does not say CD4 or CD8 and is left out of the CD4/CD8
      counts below).
    - `pbmc_autoimm`: CZI Single-Cell COVID-19 Consortia, "Autoimmunity PBMCs", **10x 5' v1** (median 4,447 UMI),
      dataset c2a461b1-0c15-4047-9fcb-1f966fe55100 (collection eb735cc9-...), 20,001 of 97,499 cells, 22 donors,
      26 author types.
  - **Scripted runs on the committed code** (no CellTypist). Recall counts author CD8 T cells (any subset) named as any
    CD8 T type.
    - `pbmc_wilk`: ARI 0.730. CD8 T P/R 0.800/0.822, CD4 T R 0.918, NK P/R 0.881/0.828. Author CD8 T cells named NK:
      274 (9.8%), CD4 T: 98 (3.5%). 1,884 of the 2,785 author CD8 T cells form their own cluster.
    - `pbmc_autoimm`: ARI 0.599. CD8 T P/R 0.697/0.809, CD4 T P/R 0.924/0.945, NK P/R 0.789/0.949. Author CD8 T cells
      named CD4 T: 222 (13.7%), NK: 70 (4.3%).
  - **The misses look like author-label noise, not gate errors** (detection per cell of the gate genes):
    - `pbmc_wilk`: 81 author effector CD8 T cells that the gates call NK inside a CD8 cluster detect CD3D/E/G in
      9-12% and KLRF1/NCAM1/SH2D1B in 28-40% (the cells kept CD8 there: CD3 51-67%, those NK genes 1-6%); 46 called
      CD4 T detect CD4 in 59% and CD8A in 7%.
    - `pbmc_autoimm`: 65 author CD8 memory T cells named CD4 effector memory by the gates detect CD4 in 40%, CD40LG
      in 26%, CD8A in 14% and CD8B in 3% (the author CD8 T cells kept CD8 in that cluster: CD8A 87%, CD8B 74%).
  - **Reading.** Across the five PBMC development sets (three of 2026-12-28 and these two, from 1,300 to about 5,000
    UMI per cell, 3' and 5' chemistry, Seq-Well and 10x) CD8 T recall is 0.81-0.94 and CD8 T cells mostly form their
    own clusters; none shows the evaluation task's CD8 T cells absorbed into NK and CD4 clusters. With no development
    set that reproduces it, nothing was changed (`assays/scrna.py` unchanged).
  - **CellTypist not compared.** The package installs from PyPI (1.7.1 in the environment), but its models are served
    from a host this sandbox cannot reach and no model file is on the machine, so `--celltypist` could not run.
- 2026-12-30: **Calcium motion correction for low-structure one-photon frames** (exploratory; `eval/RECENT-PAPERS-EVAL.md`
  round-4 "Next plan" item 7; `assays/calcium.py` `_RegFilter`, `_register_q`, `MOTION_*`; tests
  `tests/test_round5_calcium_motion.py`). The evaluation recording (DANDI:000718) and its study's other mice were not
  used.
  - **Development data.** (1) Synthetic one-photon movies with known shifts (`synth_calcium.make_1p_motion_movie`: the
    tissue moves, vignetting, dust, a column pattern and hot pixels stay on the sensor), 300 frames of 128 x 128 px,
    drift 4 px plus a (5, -4) px jump, seven settings x 2 seeds. (2) DANDI:001839 (anterior insula, Inscopix nVoke,
    GCaMP7f; one session, motion-corrected by the authors), 4 x 300 frames with known shifts added to the tissue only
    (the vignetting, the temporal mean blurred by 1/8 of the frame, kept in place). (3) The Minian demo movie (Miniscope
    V3, CA1, raw), 2 x 300 frames, real motion, no truth. Minian comes from the lab of the evaluation study, but it is
    a different, earlier recording.
  - **What changed.** The frames compared have hot pixels removed, the vignetting divided out, tapered edges and a
    band-pass of 1/8 to 1 cell diameter without the zero-frequency row and column. Each frame gets a peak strength.
    The reference is rebuilt from the whole movie when over 5% of the frames are weak. A weak frame is registered as
    the mean of 5 frames, then checked against its neighbours. A movie where most frames stay weak is left
    uncorrected (`calcium.motion_unreliable`). The peak threshold (4.5 robust SD) is above the largest peak of pure
    shot-noise frames (2.4-3.8). A learned fixed-pattern subtraction was tried and dropped: it removed the cells of
    slowly moving two-photon movies (error 4.6 px) and doubled the error on the easy synthetic setting.
  - **RMS shift error (px), old -> new, seeds 0 / 1** (synthetic):
    - easy: 0.75 / 0.54 -> 0.12 / 0.34
    - low structure, no dust: 4.97 / 3.75 -> 0.28 / 0.35
    - low structure, 2 dust spots: 5.21 / 4.63 -> 0.51 / 0.43
    - low structure, 6 dust spots: 5.70 / 5.08 -> 2.39 / 2.61
    - with 1 px shake: 2.86 / 4.04 -> 1.32 / 1.59
    - very low contrast, or dim and noisy (both with 6 dust spots): 5.4-5.9 -> 4.1-5.9. Both versions fail.
    The old registration locked on the fixed pattern and frame border. Its errors there were larger than leaving the
    movie uncorrected (about 2.8 px).
  - **Real frames:**
    - DANDI:001839 with added shifts: 0.29 / 0.18 / 0.28 / 0.18 -> 0.13 / 0.16 / 0.21 / 0.14. These real frames have
      more structure than the synthetic low-structure settings, and both versions work.
    - Minian: the median correlation of corrected frames with their mean image is 0.910 -> 0.913 and 0.930 -> 0.932
      (uncorrected 0.910 and 0.929). These stretches barely move, so this shows no harm, not a gain.
  - Two-photon tests are unchanged (shift error < 0.35 px). The new version takes about 2-3 times as long per frame.
- 2026-12-31: **scRNA CD8 T cells on PBMC: a depth-matched development set reproduces the failure; T cells inside an
  NK cluster are split off** (exploratory; `eval/RECENT-PAPERS-EVAL.md` round-5 "Next plan" item 5; `assays/scrna.py`
  `_gate_split`, `_gate_parts`; tests `tests/test_round6_scrna_lowdepth.py`). The evaluation task was not run. Its h5ad
  was read only for its metadata and depth: 10x 3' v3, 19,998 cells, 36 donors, median 405 UMI and 286 genes per
  cell. The CHECK and confirmatory sets were not run. Data and scripts stay outside the repository.
  - **No public set matches.** In the Census (2025-11-10) obs table, all primary-data blood datasets were listed with
    their median UMI per cell (`raw_sum`). The only 10x 3' v3 blood dataset below 1,900 UMI per cell is the evaluation
    dataset itself (404). The next shallowest are `pbmc_chip` (1,953), a myelodysplasia HSPC set (2,293, no T or NK
    types) and microwell-seq cord blood (484, no CD8 type).
  - **Development sets added** (`eval/scrna_scripted.py` DEV): `pbmc_chip_d405`, `pbmc_hao_d405` and
    `pbmc_covid_d405`. These are the same 20,000-cell draws as `pbmc_chip`, `pbmc_hao` and `pbmc_covid`, with every
    count binomially thinned by one fraction per set (0.207 / 0.059 / 0.069, seed 20261231) to a median of 405 UMI per
    cell. Median genes per cell become 285 / 256 / 255. Only the evaluation set's median UMI was used to build them.
    (The 2026-12-29 stress version thinned to 40%, about 940 UMI per cell on chip, which is not as shallow as this.)
  - **The failure reproduces** (scripted runs on the code before this change):
    - CD8 T recall: hao_d405 0.032, covid_d405 0.001, chip_d405 0.720.
    - Predicted CD8 share vs the authors': 1.0% vs 16.1% (hao) and 0.3% vs 9.0% (covid).
    - On covid_d405, a 3,961-cell NK cluster holds 1,092 of the 1,689 author CD8 T cells, and the CD4 cluster holds
      524 more.
    - Per cell at this depth, the T-vs-NK gate calls T in 59% of author CD8 T cells and 4% of NK cells. The CD8 gate
      (CD8A and CD8B both) passes 2% of CD8 T cells. So the T cells of an NK cluster stayed undecided and kept the NK
      name.
  - **Change.** A cell the T-vs-NK gate calls T, but that neither the CD4/CD8 gates nor its neighbours decide, is
    'T'. A T-cell group keeps such cells. In an NK cluster they form a T part, under the usual part floor (20 cells
    and 15%). The part is named by its own reference suggestion when that is a T type, otherwise 'T cell'. Evaluation
    switch: `BA_SCRNA_ABLATE=no_gate_t`.
  - **Scripted ARI, before -> after.** Both arms come from the same clustering, run through markers -> subcluster ->
    annotate. The "before" arm matches `eval/scrna_scripted.py` on the earlier code.
    - Changed sets:
      - hao_d405 0.5452 -> 0.5545 (CD8 T P/R 0.516/0.032 -> 0.544/0.197; NK P 0.617 -> 0.778; CD8 share 1.0% ->
        5.8%);
      - covid_d405 0.5093 -> 0.5340 (CD8 T P/R 0.033/0.001 -> 0.611/0.377; NK P 0.576 -> 0.740; CD8 share 0.3% ->
        5.6%; the five lineage shares within 5 points of the authors' go from 3 to 5);
      - pbmc_autoimm 0.5992 -> 0.5997 (20 cells);
      - pbmc_hao 0.8449 -> 0.8436. 115 cells of a CD56-dim NK cluster became a gamma-delta T part: 43 author
        gamma-delta T, 6 CD8 TEM and 65 author NK cells.
    - Unchanged (0 cells): chip_d405 0.6494, chip 0.662, covid 0.7634, wilk 0.7304, kidney 0.6313, endometrium
      0.7616, dental pulp 0.9689, ts_skin 0.7286, ts_pancreas 0.8269, hippocampus 0.9771.
  - **Tried, not kept.** Lifting the T-lineage presence veto when presence was at least 0.10 and 5 times the
    lineage's background. At 405 UMI the best two T genes reach only 16-20% of T cells, below the 20% floor, so 4 of
    hao_d405's 5 T clusters were "unresolved". With this change CD4 T recall went 0.40 -> 0.87 and lineage ARI 0.646 ->
    0.693, but ARI against the 30 author types fell 0.5545 -> 0.4976: generic CD4 T names merged clusters that had
    stayed apart. A second neighbour pass that also counts 'T' raised CD8 recall on covid_d405 to 0.46, but lowered
    ARI 0.534 -> 0.524.
  - **Still open at this depth:**
    - CD8 T cells inside the CD4 cluster (12% of it on covid_d405, under the 15% part floor);
    - 458 author CD8 T cells in covid_d405's NK part that detect no T-panel gene;
    - hao_d405's unresolved T clusters.
    CD8 recall on the shallow sets (0.20-0.38) stays far below full depth (0.89-0.94).
