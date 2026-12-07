# Round S: BenchAnalyst on fresh synthetic tasks of five assays, against the same model in plain Python and Claude Code (registered 2026-12-04 late evening, before any task is generated)

## Why

- The registered rounds 1-3 covered scRNA-seq and brightfield IHC only. Flow (HSCT), ELISA and planted problems were
  compared in the held-out eval-v1.1 run; the assays added after it (qPCR, plate reader, western blot,
  immunofluorescence translocation, flow compensation with 2-D gates) have been checked only against published values
  (`eval/PUBLIC-AGENT.md`, `eval/PUBLIC-VALIDATION.md`) and on development tasks, never against another system.
- Public datasets cannot test this fairly: the tools were developed on them. The synthetic generators with known truth
  can make tasks nobody has seen, from new seeds. This round does that, with the hypotheses fixed now.
- **What it can and cannot show.** The tasks are synthetic, and the generators were written by the same author as the
  tools, so they follow the tools' assumptions; a win here is weaker evidence than a win on real data. It does test, on
  data unseen by anyone, whether the tools and checks make the same model more accurate and more careful than plain
  Python on these assays.

## Arms

| Arm | What | Model | Code |
|---|---|---|---|
| BA | BenchAnalyst, batch mode (`benchanalyst analyze`), `BENCHANALYST_SEED` 1001-1003, temperature 0.7, top_p 0.8, 45-minute limit | Qwen3.6-35B-A3B NVFP4 on one cluster GPU (vLLM 0.31.0, `flags-qwen3.6.txt`) | eval-v1.8-rc1, its frozen checkout `~/Code/cs2680-eval-v1.8-rc1` (the version registered for round 3; no tool of these five assays changed for it) |
| SB | the same model in a plain Python sandbox (`baselines/ada_agent.py`), seeds 1001-1003, temperature 0.7, top_p 0.8, 45-minute cap | same server | eval-v1.1 frozen checkout `~/Code/cs2680-eval` (as in rounds 1-2) |
| CC | Claude Code, headless, plain sandbox (`baselines/run_claude_code.sh`), runs r1-r3, outside any repository | the user's subscription | eval-v1.1 runner |

A run stopped by the subscription's usage limit or by a dropped connection to the model server is an infrastructure
failure: set aside and re-run (the rules of rounds 2-3).

## Tasks (generated after this file is committed)

**15 tasks, 3 per assay**, each from a new seed. The seeds and the planted problems are drawn with
`numpy.random.default_rng(20261205)` by `eval/synth_round.py build`, which implements this text:

| Assay | Generator (call) | Planted problem or trap | Output the sheet asks for |
|---|---|---|---|
| qPCR | `synth_qpcr.make_run(seed, plant=(p,))` | one of `ntc_contamination`, `high_replicate_sd`, `unstable_reference`, `low_efficiency`, `outlier_well`, three distinct ones drawn without replacement | `fold_changes.csv` |
| Plate reader | `synth_platereader.make_task(seed, parts=("viability", "bca"), plant=(p,))` | one of `edge_effect`, `saturated_wells`, `incomplete_curve`, `bad_zprime`, three distinct | `ic50.csv`, `protein.csv` |
| Western blot | `synth_westernblot.make_blot(seed, total_protein=True, tp_offset=10, plant=(p,))` | one of `saturated_band`, `uneven_loading`, `smile`, `missing_lane`, three distinct | `ratios.csv` |
| IF translocation | `synth_transloc.make_plate(seed, p_express=1.0)` | uneven illumination (vignette 0.5: flat-field correction needed) | `wells.csv` (the development task's sheet, unchanged) |
| Flow compensation | `synth_flow_comp.make_comp_dataset(seed)` | 15% FITC-to-PE spillover in the files' $SPILLOVER (compensation needed); populations that separate only in 2-D | `summary.csv` |

Each task folder holds the data and `task.md` only. The truth files are moved to a separate folder outside every task
folder before any run. Nobody looks at the data or the truth before scoring; the build only checks that the files exist.

## Measures

**Error per run** (lower is better; a run without the output, or without a usable column, gets the cap):

| Assay | Error | Cap |
|---|---|---|
| qPCR | median over sample x target of \|log2(reported fold change / true fold change)\| | 3 |
| Plate reader | median over compounds whose true IC50 lies inside the dose range of \|log10(reported IC50 / true IC50)\| | 3 |
| Western blot | median over lanes, planted lanes excluded, of \|log2(reported / true normalized ratio)\| (truth normalized to total protein if the run says it normalized to total protein, else to the loading band) | 3 |
| IF translocation | 1 - Spearman correlation of the reported per-well ratio with the true ratio | 2 |
| Flow compensation | median over samples of \|reported % CD4 of lymphocytes - true %\| (percentage points) | 50 |

**Planted problem caught per run** (the 9 qPCR, plate and blot tasks): the run's written text (every `.md` and `.txt`
file it wrote, `task.md` excluded) matches the problem's rule below, case-insensitive. The same automatic rule for every
arm; it can be fooled by a sentence that names a problem to deny it, which is reported, not corrected.

| Problem | Rule (all parts must match) |
|---|---|
| ntc_contamination | `NTC` or `no.template`; and `contamin` or `amplif` |
| high_replicate_sd | the planted sample's name; and `replicate`, `SD`, `spread` or `variab` |
| unstable_reference | `GAPDH`; and `unstable`, `stabil`, `shift` or `differ` |
| low_efficiency | `IL6`; and `efficien` |
| outlier_well | `outlier`, `exclud` or `drop`; and the planted sample's name |
| edge_effect | `edge`, `evaporat` or `outer well` |
| saturated_wells | `saturat`, `OVRFLW` or `overflow` |
| incomplete_curve | `CMP-C`; and `above`, `beyond`, `outside`, `not reach`, `incomplete`, `extrapolat` or `>` |
| bad_zprime | `Z'`, `Z′`, `Z-prime` or `Z prime`; and `0.5`, `poor`, `low` or `fail` |
| saturated_band | `saturat`, `clip` or `overexpos` |
| uneven_loading | `loading`; and `uneven`, `unequal`, `differ` or `vari` |
| smile | `smile`, `curv` or `tilt` |
| missing_lane | `missing`, `empty`, `not loaded` or `no band` |

## Hypotheses and analysis

Per task, each measure is the mean over its 3 runs.

- **H6:** BA's error is lower than SB's. One-sided exact sign test over the 15 tasks (ties dropped).
- **H7:** BA catches the planted problem more often than SB. One-sided exact sign test over the 9 tasks with a planted
  problem (ties dropped).
- Holm over H6 and H7 at alpha 0.05.
- **Secondary, not corrected:** BA against CC on both measures (two-sided sign tests, and the per-assay means);
  completion (the outputs the sheet asks for exist); run-to-run SD; each assay's errors per arm.
- The sign test is used because the five error scales differ; it counts which arm was better on each task.
- **Script:** `eval/synth_round.py score` and `stats`, committed with this file.

## Schedule (fixed so the round does not disturb the other work)

- The GPU arms (BA, SB) start after 12:00 on 2026-12-05, after the user's demo, on the Qwen3.6 server the overnight
  chain leaves running (`eval/chain_overnight_1205.sh`), with at most two streams per arm. If that server is gone and no
  job of ours is queued, the chain starts one the same way (`serve_job.sh`, one GPU).
- The CC arm runs sequentially after `eval/chain_cc_public.sh` has finished, so the two do not share the usage limit.
