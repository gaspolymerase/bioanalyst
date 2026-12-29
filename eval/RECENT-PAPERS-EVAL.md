# BioAnalyst on recent papers: every assay type, module and agent (exploratory, 2026-12-27; fix round and round 3 2026-12-28)

## What was done

For each of the 15 assay types BioAnalyst covers, we looked for a recent paper (2023-2026; 14 of 16 tasks are from
2024-2026) whose raw or near-raw data are public and reachable from the evaluation sandbox. For each paper we built an
analysis task like those in `eval/public_agent_suite2.py`: a folder with the data as a lab would hand it over, plus a
`task.md` that names the exact output files and contains no expected values. We then compared BioAnalyst's numbers
with the paper's numbers. Survival and tumour growth get one task each, so 15 types give 16 tasks.

Three arms, all scored by the same per-task scorer:

| arm | what | runs |
|---|---|---|
| **module** | the assay module called directly, no model, with parameters fixed from the paper's methods before comparing | 1 per task |
| **agent (shipped)** | `bioanalyst analyze --provider claude --model claude-sonnet-5-5`, batch mode, code at e966ece, `uv sync --frozen --all-extras` | 2 per task (r1, r2) |
| **agent (patched)**, exploratory | the same, with two fixes applied *outside* the product: the Claude provider salvages native tool calls in every mode (`eval/recent_papers/agent_patched.py`), and `imagecodecs` is installed | 1 per task |

Each task has one 0-1 accuracy, as in `eval/QWEN4-MATRIX.md`; each script's docstring gives its formula. A run
without the scored output gets 0.

## Round 3 (2026-12-28): the "Next plan" items, then rerun with three Sonnet runs and an Opus arm

Round 3 worked on the fix round's "Next plan" (P0 1-6, P1 7-10, eval 11-13; commit 75051b6, 43 files, new tests in
`tests/test_round3_*.py`). Then every task was run again on that code:

| arm | what | runs |
|---|---|---|
| **module v3** | every task's `module` on the round-3 code (`results/*_module_v3.json`) | 1 per task |
| **Sonnet round 3** | `bioanalyst analyze --provider claude --model claude-sonnet-5-5`, plain, round-3 code (`*_claude-sonnet-5-5-round3-r<k>.json`) | 3 per task |
| **Opus round 3** | the same with `--model claude-opus-5-5` (`*_claude-opus-5-5-round3-r<k>.json`) | 2 per task |

| task | module v2 | **module v3** | fixed mean (2) | Sonnet r1 | Sonnet r2 | Sonnet r3 | **Sonnet mean (3)** | Opus r1 | Opus r2 | **Opus mean (2)** |
|---|---|---|---|---|---|---|---|---|---|---|
| `flow_schorling2026` | 1.00 | 1.00 | 0.82 | 1.00 | 0.71 | 1.00 | 0.90 | 0.53 | 0.53 | 0.53 |
| `scrna_binvignat2024` | 0.32 | 0.32 | 0.34 | 0.34 | 0.33 | 0.32 | 0.33 | 0.34 | 0.33 | 0.33 |
| `bulk_cosi2025` | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| `prot_morenojusticia2025` | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| `elisa_softmaxpro` | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| `multiplex_milliplex2025` | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 |
| `platereader_zhou2025` | 0.83 | 0.83 | 0.83 | 0.83 | 0.83 | 0.83 | 0.83 | 0.83 | 0.83 | 0.83 |
| `qpcr_nugent2025` | 1.00 | 1.00 | 0.90 | 0.95 | 0.95 | 0.95 | 0.95 | 0.95 | 0.98 | 0.96 |
| `westernblot_arora2026` | 0.22 | 0.22 | 0.22 | 0.22 | 0.00 | 0.22 | 0.15 | 0.22 | 0.22 | 0.22 |
| `gel_hua2024` | 0.00 | 0.00 | 0.33 | 0.33 | 0.00 | 0.00 | 0.11 | 0.33 | 0.00 | 0.17 |
| `if_jump_cpjump1_2024` | 0.94 | 0.94 | 0.94 | 0.80 | 0.95 | 0.94 | 0.90 | 0.84 | 0.84 | 0.84 |
| `ihc_seaad_6e10_2024` | 0.48 | 0.48 | 0.48 | 0.48 | 0.48 | 0.48 | 0.48 | 0.48 | 0.48 | 0.48 |
| `zstack_allen_hipsc2023` | 0.90 | 0.90 | 0.90 | 0.90 | 0.90 | 0.90 | 0.90 | 0.90 | 0.90 | 0.90 |
| `calcium_zaki2024` | 0.54 | 0.54 | 0.54 | 0.54 | 0.54 | 0.54 | 0.54 | 0.54 | 0.54 | 0.54 |
| `survival_keynote689` | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| `tumour_romerobecerra2025` | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| **mean of 16** | 0.76 | 0.76 | 0.77 | 0.77 | 0.73 | 0.76 | 0.75 | 0.75 | 0.73 | 0.74 |
| tasks ≥ 0.8 | 11 | 11 | 11 | 11 | 10 | 11 | 11 | 10 | 10 | 10 |

Run health: **all 90 runs finished** (Sonnet 54 and Opus 36, counting each qPCR panel run). "No such tool available"
(the Claude CLI refusing a native tool call, which the provider salvages) appears in 3 Sonnet trajectories (ELISA r2 and
r3, western blot r2) and no Opus trajectory; the fixed arm had 1. The runs were interrupted twice by the Claude CLI's
5-hour usage limit (06:51 and 13:39 UTC): the runs that failed on it were deleted unscored and run again after the
reset.

**What the numbers say.**
- **Round 3 did not move the scores, and was not meant to.** Its P0 items replaced hand-written steps with tools.
  The module mean is unchanged (0.76; every task's module v3 score equals its v2 score), and the agent means
  (Sonnet 0.75, Opus 0.74) are within run-to-run variation of the fixed arm (0.77).
- **Custom steps nearly gone.** Runs with at least one `custom_step` call: fixed arm 19 of 36; round 3 2 of 54
  (Sonnet) and 2 of 36 (Opus). The fixed-arm custom steps were in bulk, ELISA, flow, IHC (9 in one run), qPCR (all
  six panel runs), survival, tumour and 3-D runs. Three of the four remaining ones are in survival. Two relabel values
  (`all_data` → `all`, `pembrolizumab + standard care` → `pembrolizumab`) to match the sheet, which no writer can do
  (next plan item 1). One (Opus r1) rescales the 36-month EFS to percent, which `survival_write_table` already does
  with `surv_t36|mul:100` (Opus r2 used that). The fourth (Sonnet ELISA r3) followed a refused native call: the model
  decided `elisa_analyze`
  was unavailable, `plate_protein_quant` then found no standards (`plate_load` did not take `s1`-`s8` as standard
  labels), and it wrote its own 4PL fit next to `elisa_analyze`; the written tables came from `elisa_analyze`.
- **Larger run-to-run spread on four tasks**, all from choices the agent makes that the sheet leaves open:
  - flow 0.71-1.00: Sonnet r1 and r3 cut DAPI at one value (asinh 2, ≈ 540 raw; authors 400 raw) and score 1.00; r2 used
    a
    control cut-off (`"threshold": "control"`) and % live is 3.5-5.3 points off in either direction (0.71);
  - western blot 0.00-0.22: r2 loaded the images without the rotate/crop transform, its lane grid did not match
    (`wb.lane_count_mismatch`), and the ratios came out about 3× low;
  - gel 0.00-0.33: see P1.10. A withheld size scores 0, a wrong size with the right order 0.33;
  - IF 0.80-0.95: r1 did not pass `exclude_border` (CellProfiler drops border nuclei), so nuclei counts are 8-15% high;
    the Opus runs used `cytoplasm='cell'`.
- **Opus vs Sonnet.** Opus equals Sonnet on 12 of 16 tasks (within 0.01). It is lower on flow (0.53 in both runs vs
  Sonnet's 0.90 mean; see P1.9) and IF (0.84 vs 0.90: both Opus runs chose `cytoplasm='cell'`, which puts the
  nucleus/cytoplasm RNA ratio at 1.04 vs the reference 1.73), and one run higher on western blot and gel, where single
  Sonnet runs scored 0. With two Opus runs per
  task the only clear difference is flow, and it comes from a round-3 message the model followed (P1.9).

### Plan items: done, and whether the target was met

| item | what was done | target | result |
|---|---|---|---|
| P0.1 ELISA standards | `write_elisa_csv what='standards'` (label, nominal, OD mean, back-calculated, recovery) | no custom step | **met**: no ELISA run used one |
| P0.2 bulk batches | `bulk_load batch_names`, automatic names from the file stem, sample-sheet matching by BAM name; `bulk_write_table what='summary'` with `fdr`, `min_lfc` | no custom step | **met**: none in bulk; 1.00 in every run |
| P0.3 qPCR ΔCq | `delta_cq`, `mean_ct_target`, `mean_ct_reference`, `mean_delta_cq` columns and per-sample artifacts; `tablecols` arithmetic (`|neg`, `|add:X`, `|mul:X`, `|div:X`, chainable) so "offset − ΔCq" is `delta_cq|neg|add:offset` | no custom step, no sign error | **met**: none in 15 panel runs; qPCR 0.95 in every run (S4a's scale right in all) |
| P0.4 survival populations | several datasets per session (`survival_load dataset=`, `reset=`; `dataset=` or `"all"` on KM, Cox, write and tumour tools), `survival/<ds>/...` IDs, `write_table what='tests'`, `surv_t<T>` medians | no re-implemented KM/Cox | **met**: no run re-implements statistics; module 1.00 with three datasets. A value relabel is still hand-coded (above) |
| P0.5 flow / tumour / 3-D | flow control cut-off stored raw (`control_cut_raw`, `thresholds_raw`), `"units": "raw"` and `"stat_scale"` rule keys; `tumour/group/<g>/n_animals`; `ihc3d/<stack>/objects/volume_um3_mean` | no custom step | **met** |
| P0.6 IHC pooling | `ihc_summarize sample_map` / `sample_pattern` pooling per donor and layer: pooled counts, area, density, size; `ihc.sample_pattern_unmatched` | no custom step | **met**: every IHC run pools with `sample_pattern`; none uses a custom step (fixed arm: 9 in one run). See the prompt caveat below |
| P1.7 scRNA PBMC | three PBMC development sets (`pbmc_chip`, `pbmc_hao`, `pbmc_covid`; `PROTOCOL.md` 2026-12-28); per-cell T/NK and CD4/CD8 marker gates; other-lineage parts kept apart at 5%; "mixed cluster" / "unresolved cluster" names | ARI ≥ 0.6 | **not met**: development ARIs unchanged or up (kidney 0.620 → 0.631) except endometrium (0.770 → 0.762). The evaluation task, run once after development, gave 0.321 (was 0.330): the 1,234 mixed B/T cells are now "unresolved" instead of a muscle/platelet name, but the CD8 share is unchanged (1.7% vs the authors' 6.6%). The CD8 gates did not transfer |
| P1.8 DAB plaques | investigated; the preset already splits with a watershed | module ≥ 0.6 | **not met** (0.48). Merging is not the cause. In dense donors Otsu (0.39 OD) sits above the background threshold (0.17), and pale plaques cannot be told from APP+ neurons by intensity. One threshold change fixed before scoring gave 0.00 and was reverted; the preset is unchanged |
| P1.9 flow agent | cause found: not the scatter polygons but the viability cut. The fix-round agents cut DAPI at asinh 4 (≈ 4,100 raw, the valley before the dead peak); the authors cut at 400 raw. New findings `flow.scatter_gate_differs`, `flow.live_cut_includes_dim` (info), `flow.threshold_scale_suspect`; the prompt says a viability cut belongs at the negative peak's edge; the control cut-off is computed on stored values (76.65; ref 74.99; was 77.63) | agent ≥ 0.9 | **not met, and a regression for Opus**: Sonnet 1.00, 0.71, 1.00; Opus 0.53 in both runs (fixed arm 0.82). Both Opus runs first cut each tube where its DAPI-negative peak falls below 2% of its height. The new `flow.live_cut_includes_dim` message then told them to move the cut to the peak's edge (10% of its height, `LIVE_EDGE_FRAC`), which on these data is tighter than the authors' cut (200-490 raw vs 400), and % live dropped 8-30 points. The message prescribes a cut; it should only describe the choice (next plan item 2) |
| P1.10 gel ambiguity | an ambiguous ladder leaves `size_bp` empty, stores each reading as `size_bp_candidate_<id>`, makes `gel.ladder_ambiguous` a block; calls are withheld unless all readings agree; interactive runs ask | no silent wrong size | **partly**: when the check fires, sizes are withheld (Sonnet r2: 0.00, the scorer counts no size as wrong). But two runs still sized: Sonnet r1 named a ladder the paper never names ("Takara DL5000", top band 3,000 bp) and Opus r1's own lane boundaries gave a ladder profile that fits GeneRuler 100 bp Plus clearly enough to pass the check (`gel.ladder_assumed` warn only); both reported wrong sizes (769/1,094 and 924/1,272 vs 482/696 bp) |
| eval 11 | three runs per arm, an Opus arm | 3 runs, Opus and Qwen | **partly**: Sonnet 3, Opus 2; no Qwen arm (no local model server in this sandbox). The first attempt hit the Claude CLI's 5-hour usage limit at 06:51 UTC; 74 failed runs were deleted, not scored, and the arms resumed at 12:31 UTC |
| eval 12 | ladder sizes against vendor datasheets | verified sizes | **not done**: once www.neb.com and www.takarabio.com were allowed in the environment, both answered automated requests with a Cloudflare bot challenge (HTTP 403, `cf-mitigated: challenge`); the ladders stay `verified: false` and need checking by hand |
| eval 13 | PMC-OA helper; better references | — | **helper done** (`eval/pmc_oa.py`: `info`, `ls`, `get` by PMCID from the public `pmc-oa-opendata` S3 bucket, licence filter, md5 check, `source.json`; tried on PMC12321125 and PMC11424096). No reference was replaced |

**Behaviour changes a user will notice.**
- Flow `"threshold": "control"` cut-offs are computed on stored (compensated, untransformed) values by default
  (`"stat_scale": "gating"` restores the old behaviour); the raw cut-off is stored next to the transformed one.
- Gel: when the ladder is not named and two ladders fit, `size_bp` is empty and `gel.ladder_ambiguous` is a block
  (was a warning with the larger alignment reported); `gel_write_table` writes a header even with no bands.
- Survival: one unnamed dataset keeps today's artifact IDs; named datasets use `survival/<ds>/...`, and reserved names
  are refused.
- Bulk: batches without names are named from the file stem; sample sheets can match by BAM name.
- scRNA: a cluster whose markers fit no type is named "mixed cluster (A + B markers)" or "unresolved cluster", never
  the best remaining low-confidence type.

**Tests.** Full suite on the round-3 tree: 1,164 passed, 14 skipped, 2 failed (the same two `test_custom_step`
sandbox tests as in the fix round; root user in this container). 41 new tests pass.

**Caveats added by this round.**
- The agent prompt's `ihc_summarize` example regex, `'(?P<donor>[^_]+)_(?P<layer>Layer[0-9-]+)_t\d+'`, has the shape
  of this IHC task's file names. It was written with the task in view and was not changed while the runs were going;
  the IHC agents' pooling (not their score, which equals the module's) may owe something to it. After the runs it was
  replaced in `agent.py` and `tools_ihc.py` by a generic `'(?P<animal>[^_]+)_(?P<region>[^_]+)_tile\d+'`; IHC has
  not been rerun with it (next plan item 11).
- Round 3 was again developed with these tasks in view; scores remain development numbers.

**Correction to the fix round.** "What still limits the scores" said the flow agents' % live was 4-7 points high
because they drew their own scatter polygons. Rechecking (`flow.scatter_gate_differs` and a re-gating script) showed
the polygons are not the cause: the viability cut was (asinh 4 ≈ 4,100 raw vs the authors' 400 raw).

## Next plan (from the round-3 runs)

**P0: the agent's open choices** (the four tasks with the largest run-to-run spread) **and the last custom steps**
1. Value maps in writers: `tablecols` `|map:a=b;c=d` (or a `values` argument) so labels can match a sheet without a
   custom step (the survival relabels, two of the four remaining custom steps).
2. Flow viability cut (the round-3 regression): `flow.live_cut_includes_dim` must describe, not prescribe. Report
   % live at the cut and at the edge and ask the analyst to choose (or take the cut from the unstained/DAPI control),
   instead of "put it at that edge". Add the counterpart for a cut inside the negative peak (a live gate that drops a
   large share of the negative population), and prefer one cut for all tubes unless the sheet says otherwise (both
   Opus runs cut per tube). Check on FlowCAP and other flow sets, not on this task.
3. Gel: a ladder named by the agent but not in the data or the sheet raises `gel.ladder_unsourced` (block); and an
   unnamed ladder in batch mode is not sized from a best fit alone, however clear the margin (`ladder_assumed` →
   withheld unless the sheet gives the ladder or `top_band_bp`).
4. Western blot: warn when images of one figure are loaded without the same `transform` (Sonnet r2 skipped the
   rotate/crop and its lane grid did not match: `wb.lane_count_mismatch`).
5. IF: say in `ihc_segment`/`ihc_translocation` results which options make the numbers comparable with CellProfiler's
   defaults (`exclude_border`, ring cytoplasm), and flag `cytoplasm='cell'` without a cell stain fit.
6. Provider: the CLI's native-call refusal still occurs (3 of 54 Sonnet trajectories). After a salvaged call the
   model should be told that the tool exists and ran, so it does not conclude the tool is unavailable (ELISA r3).
7. `plate_load`: take `s1`..`sN` / `std1`.. labels in a plate map as standards when a standards table names them, so
   `plate_protein_quant` finds them.

**P1: methods**
8. DAB plaques vs APP+ neurons: a shape/texture split (plaques are diffuse and irregular, neurons compact with a
   nucleus-sized hole), developed on SEA-AD tiles other than the task's donors.
9. scRNA CD8 T cells on PBMC: the CD8 gates work on development sets but not here, where most CD8 cells sit in NK and
   CD4 clusters. Next: check CD8 detection depth in the evaluation-like development set (`pbmc_chip` is closest) and
   a sub-clustering of NK/T clusters before the gates, on development data only.
10. Calcium: ROI detection on one-photon miniscope movies (F1 0.54 in every arm).

**Evaluation**
11. Rerun IHC with the generic prompt example (replaced after these runs; see caveats).
12. Verify NEB/Takara ladder sizes when the vendor pages are reachable.
13. A third Opus run and a Qwen arm when a local model server is available.
14. New, held-out papers (all scores here are development numbers).

## Fix round (2026-12-28): every plan item worked on, then rerun

Every finding below (A1–C20) and plan item P0–P2 was worked on in the code (60 files; new tests in
`tests/test_recent_*.py` and `tests/test_tablecols.py`). Then the suite was rerun on the changed code with two new
arms:

| arm | what | runs |
|---|---|---|
| **module v2** | every task's `module` again on the changed code (`results/*_module_v2.json`; the v1 `module` JSONs are kept) | 1 per task |
| **agent (fixed)** | `bioanalyst analyze --provider claude --model claude-sonnet-5-5`, plain, on the changed code: no patch, `uv sync --frozen --all-extras` | 2 per task (r1, r2) |

| task | module v1 | **module v2** | agent shipped (mean of 2) | patched | fixed r1 | fixed r2 | **fixed mean** |
|---|---|---|---|---|---|---|---|
| `flow_schorling2026` | 1.00 | 1.00 | 0.82 | 0.82 | 0.82 | 0.82 | 0.82 |
| `scrna_binvignat2024` | 0.33 | 0.32 | 0.34 | 0.35 | 0.35 | 0.33 | 0.34 |
| `bulk_cosi2025` | 0.80 | **1.00** | 0.61 | 0.61 | 1.00 | 1.00 | **1.00** |
| `prot_morenojusticia2025` | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| `elisa_softmaxpro` | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| `multiplex_milliplex2025` | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 |
| `platereader_zhou2025` | 0.50 | **0.83** | 0.33 | 0.33 | 0.83 | 0.83 | **0.83** |
| `qpcr_nugent2025` | 1.00 | 1.00 | 0.50 | 0.95 | 0.86 | 0.95 | **0.90** |
| `westernblot_arora2026` | 0.22 | 0.22 | 0.03 | 0.06 | 0.22 | 0.22 | **0.22** |
| `gel_hua2024` | 0.00 | 0.00 | 0.50 | 0.33 | 0.33 | 0.33 | 0.33 |
| `if_jump_cpjump1_2024` | 0.94 | 0.94 | 0.00 | 0.92 | 0.92 | 0.95 | **0.94** |
| `ihc_seaad_6e10_2024` | 0.00 | **0.48** | 0.20 | 0.57 | 0.49 | 0.48 | **0.48** |
| `zstack_allen_hipsc2023` | 0.85 | **0.90** | 0.85 | 0.85 | 0.90 | 0.90 | **0.90** |
| `calcium_zaki2024` | 0.54 | 0.54 | 0.54 | 0.30 | 0.54 | 0.54 | 0.54 |
| `survival_keynote689` | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| `tumour_romerobecerra2025` | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| **mean of 16** | 0.70 | **0.76** | 0.61 | 0.69 | 0.77 | 0.77 | **0.77** |
| tasks ≥ 0.8 | 10 | 11 | 7 | 9 | 11 | 11 | 11 |

Run health, fixed arm: **36 of 36 runs finished** (shipped: 29 of 36). One trajectory (survival r2) has a model
message that mentions "No such tool available"; the model sent the call again in the same turn and the run finished.
No run was lost to it (shipped: 5 runs died, 14 trajectories had the refusal).

**What changed.** The agent now matches the module: its mean went from 0.61 to 0.77, and the module's from 0.70 to
0.76. The two fixed runs agree within 0.03 on 15 of 16 tasks (qPCR: 0.86 vs 0.95); the shipped runs differed by up
to 0.33. The gains, by cause:
- **Plumbing** (provider salvage, `imagecodecs`): IF 0.00 → 0.94, qPCR 0.50 → 0.90, no lost runs.
- **Methods:**
  - bulk 0.61 → 1.00: disjoint-genome batches and edgeR-QL;
  - plate reader 0.33 → 0.83: reader ceiling and the dose-table reader;
  - IHC module 0.00 → 0.48: plaque preset with a background-referenced threshold;
  - 3-D 0.85 → 0.90: seed z-scale;
  - western blot 0.03 → 0.22: rotate/deskew/crop and the lane grid. The agent now equals the module, which correctly
    refuses the saturated membranes.
- **No harness-forced data loss:** calcium is detected as one-photon in both fixed runs, and all 92 ROIs are kept
  (the patched run deleted 51 and fell to 0.30).

### Plan items: done, and whether the target was met

| item | what was done | target | result |
|---|---|---|---|
| P0.1 provider | stream-json and native-call salvage in every mode (`providers.py`), test with a refused native call | ≥ 35/36 finished, no refusal | **met**: 36/36; one recovered mention |
| P0.2 compressed TIFF | `imagecodecs` in the `ihc` extra (`uv.lock`), Pillow fallback in `ihc.py` | IF loads in the shipped app | **met**: IF agent 0.94 |
| P0.3 mixed models | `stats._mixed_fit_health`: trusts `fit.converged`, a converged L-BFGS retry is a note, a boundary covariance is a problem; tumour records the random structure and `tumour.mixed_random_fallback` | slope kept, p ≈ 0.020 | **met**: Fulv_Trast × day p = 0.0199, slope kept |
| P0.4 harness actions | a re-run that removes data on a heuristic is only suggested (`rerun_removes_data`); calcium `modality` auto/one_photon/two_photon, ROI-shape checks relaxed for one-photon | keep ≥ 90% of authors' cells | **met**: module keeps 96% (was 60%); agents keep 92/92 ROIs. F1 unchanged (0.54): detection, not removal, limits it |
| P1.5 bulk | `bulkrna.disjoint_gene_sets` and per-batch DE; `edger_ql` (default for groups ≤ 4); prior-count log2FC for zero groups | agent ≥ 0.8, FNV F1 ≥ 0.85 | **met**: 1.00 in module and both runs. edgeR-QL agrees with edgeR 4.10.7 (`eval/recent_papers/edger_ql_check/`: identical FDR<0.05 calls in 3 simulations, F within 0.3% median) |
| P1.6 scRNA blood | blood/lymphoid tissue tags with a haematopoietic restriction; an unsupported label alone is never given its plain name; level-2 PBMC panels | ARI ≥ 0.6, no muscle labels | **partly**: muscle labels 1,234 → 0; **ARI 0.32-0.35, not met** (see below) |
| P1.7 plate reader | reader ceiling from overflow markers / a stated maximum / a clipped plateau (5.0 OD default), `plate.high_od`; saturated vehicle warns; `plate_load_dose_table` | module ≥ 0.8, agent without custom step | **met**: 0.83 module and both runs; no custom step |
| P1.8 DAB objects | `object_type='plaque'` (15-50 µm, no watershed), `threshold='background'`, `second_chromogen` | module ≥ 0.6, plaque-free < 10/mm² | **partly**: plaque-free donor 0/mm² in every layer; **0.48, not met**: dense donors undercounted about 2× |
| P1.9 writers | `benchanalyst/tablecols.py`: every `*_write_table` takes columns in order, renames, `|first`, `|round:N`, `const:` | agents stop formatting in custom steps | **partly**: plate reader, IF and western blot runs no longer use custom steps; ELISA, bulk and qPCR runs still do (see next plan) |
| P2.10 flow | control-tube cut-off (`"threshold": "control"`, mean + k SD or percentile), FlowCal-style density gate, `auto` skips tubes without a valley, gates skip tubes without the parent | module without author coordinates ≥ 0.9 | **met**: `module_auto` 0.59 → 0.94. The `fixed-flow` asinh change was tried and **reverted**: it lowered this task 0.41 → 0.29, and `fixed-flow` is the FlowCAP baseline (0.953 in `docs/DEVELOPMENT-README.md`) that cannot be rechecked here |
| P2.11 inputs | qPCR maps keyed by (plate, well); multiplex `no_standards` on unconcentrated standards; survival time aliases, units from the data, patients vs animals, standard-of-care control names | — | **done**: KEYNOTE-689 module needs no column or reference workarounds (1.00) |
| P2.12 gel | NEB 1 kb / 1 kb Plus / 100 bp / 50 bp and Takara DL2000 / DL5000 sizes, unnamed-ladder choice over the table, reference-band and kink terms | — | **done, score unchanged** (module 0.00, agent 0.33): `gel.ladder_ambiguous` is raised, but without `top_band_bp` the larger alignment is still reported (822 vs 482 bp). The new ladder sizes were entered from knowledge (`verified: false`, runs say so); NEB LMW still has none |
| P2.13 WB / 3-D / IF | `wb_load transform` (rotate/deskew/crop), band-row lane profile, `wb.band_row_assumed`; 3-D seeds scaled by voxel aspect; IF `exclude_border`, `cytoplasm='cell'` | — | **done**: WB agent 0.03 → 0.22, 3-D 0.85 → 0.90, IF 0.95 with `exclude_border` (module) |
| P2.14 ELISA | `elisa.top_extrapolated` (top asymptote ≫ max OD) | — | **done** (score already 1.00) |
| P2.15 synergy | `SurvivalSession.synergy`: Bliss and HSA on growth rates (`tumour_mixed_model synergy=`) | — | **done**, tested on synthetic data; not on SynergyLMM data (Zenodo blocked) |
| eval 16 | rerun on the fixed code | 3 runs, Opus and Qwen arms | **partly**: 2 runs, Sonnet only |
| eval 17-18 | better references; a PMC-OA helper | — | **not done** |

**Corrections to round 1.**
- Finding 18 said the IF cytoplasm ring makes the ratio 9% low. The ring stays the default: it takes in the same
  background as CellProfiler's ring. The whole-cell option is there, but it is not closer to the reference.
- In finding 15 the NEB ladders had no sizes. They have recalled sizes now, which still need checking against the
  vendor datasheets.

**Behaviour changes a user will notice.**
- Bulk DE defaults to edgeR-QL when every group has 4 or fewer samples (previously the NB Wald GLM).
- `wb_write_table columns` writes only the listed columns. It used to rename and keep all of them.
- `wb_detect_bands` with two strong band rows no longer refuses. It takes the row seen in most lanes and raises
  `wb.band_row_assumed`, a warning that must be acknowledged.
- `flow_gate` (no `samples`) gates every tube where the parent exists and reports the others. `auto` skips tubes
  without a valley (`if_no_valley="error"` restores the old refusal).
- `write_values_csv` keeps typed whole numbers in identifier columns (lane, replicate, well, ...) and doses or times
  the sheet names. Every other typed number is still refused.

**Tests.** Full suite on the changed tree: 1,123 passed, 14 skipped, 2 failed. The 2 failures are the
`test_custom_step` sandbox tests, which fail the same way on the unchanged code in this container (root user,
`/proc/self/maps`). The unchanged code had 7 failures here: 5 `test_environment` failures came from a virtualenv that
had drifted from `uv.lock`, and they pass after `uv sync`.

### What still limits the scores
- **scRNA (0.34).** The confusion table on the module run:
  - most CD8 T cells (about 1,400) are labelled NK or CD4 T;
  - 830 myeloid DCs fall inside a CD4 T cluster;
  - two mixed B/T clusters (1,210 cells) get "platelet (low confidence)", because no panel fits a mixed cluster and
    the low-confidence fallback names the best remaining type.

  These are clustering-resolution and subset-panel problems. By the house rule they must be fixed on development
  data, not tuned on this task.
- **DAB plaques (0.48).** Without a watershed, touching deposits in dense donors merge, which halves the counts
  (H21.33.029: 123-246 vs 369-497/mm²). Sparse donors' few small deposits are missed (H21.33.012 Layer 1-3).
- **Flow agent (0.82).** Both runs drew their own scatter polygons instead of the density gate. % live is then
  4-7 points high on the three KL samples. The FMO cut-off itself is right in both runs (77.6 vs 75.0).
  *Corrected in round 3:* the polygons are not the cause; the viability cut at asinh 4 (≈ 4,100 raw vs the authors'
  400) is.
- **Gel (0.00 module).** The ladder is unnamed in the paper; the module flags the ambiguity but cannot settle it.
- **Calcium (0.54).** ROI detection on the miniscope movie, not removal, now limits F1.
- **qPCR r1 (0.86).** The S4a panel's "offset − ΔCq" scale was computed in a custom step with the sign reversed.
  No writer offers that scale.

## Next plan (from the fix-round runs; worked on in round 3, above)

**P0: remove the remaining custom steps** (each one is unvalidated code in a run; 19 of 36 fixed-arm
trajectories still had one)
1. `write_elisa_csv what='standards'` (label, nominal, OD mean, back-calculated, recovery): both ELISA runs reshaped
   the standards table by hand.
2. Bulk batch names from the sheet or a `batch_names` map. Both bulk runs relabelled `counttable_fnn23` → `FNN23` by
   hand.
3. qPCR: ΔCq and "offset − ΔCq" columns in `qpcr_write_table`. All six panel runs computed them by hand, and one got
   the sign wrong.
4. Survival: several populations (`efs_cps10`, `efs_cps1`, `efs_all`) in one session. Both runs re-implemented
   KM / log-rank / Cox in a custom step for the second and third populations.
5. Flow: store the control cut-off on the raw scale as well as the transformed one. Both runs converted it by hand.
   Tumour: n per group as an artifact. 3-D: mean volume per stack in the stacks table.
6. IHC: pool tiles per donor and layer in `ihc_summarize` (sample map with tissue area). One run used 9 custom steps
   for this.

**P1: methods**
7. scRNA on PBMC, developed on development data:
   - clustering resolution high enough to split CD8 from NK and DCs from T cells;
   - CD8 / NK separation markers (CD8A/CD8B vs NCAM1/KLRF1);
   - a "mixed cluster" outcome instead of the best remaining low-confidence name.
8. DAB plaques: a size-aware split of merged deposits (distance-transform seeds at the plaque scale), checked on
   synthetic touching blobs and then on this task.
9. Flow agent: prompt the density gate for scatter and singlet gates when the sheet gives no coordinates, and check
   the agent's scatter gate against the density gate (`flow.scatter_gate_differs`).
10. Gel: when `gel.ladder_ambiguous` is raised, ask for `top_band_bp` (interactive) or refuse to size (batch), rather
    than report the larger alignment.

**Evaluation**
11. Three runs per arm, and Opus and the local Qwen model as arms.
12. Verify the NEB/Takara ladder sizes against the vendors' datasheets.
13. Better references (ELISA, multiplex, proteomics, western blot) and a PMC-OA S3 helper (round-1 items 17-18).

The sections below are the round-1 record (2026-12-27): the shipped code before the fixes.

## Results (round 1, shipped code)

| family | assay type | task | paper (data) | module | agent r1 | agent r2 | agent mean | patched |
|---|---|---|---|---|---|---|---|---|
| cytometry & omics | flow cytometry | `flow_schorling2026` | Schörling et al., *npj Parkinson's Dis* 2026, 10.1038/s41531-026-01467-9 (14 FACSDiva FCS, GitHub kirkebylab/Benchmarking) | 1.00 ¹ | 0.82 | 0.82 | 0.82 | 0.82 |
| | scRNA-seq | `scrna_binvignat2024` | Binvignat et al., *JCI Insight* 2024 (RA PBMC, CELLxGENE d18736c3, 20k cells) | 0.33 | 0.34 | 0.34 | 0.34 | 0.35 |
| | bulk RNA-seq | `bulk_cosi2025` | Cosi et al., *mBio* 2025, 10.1128/mbio.00524-25 (featureCounts, 2 strains, 12 contrasts) | 0.80 | 0.61 | 0.61 | 0.61 | 0.61 |
| | proteomics | `prot_morenojusticia2025` | Moreno-Justicia et al., *Nat Commun* 2025, 10.1038/s41467-025-56896-6 (DIA-NN pg_matrix) | 1.00 ² | 1.00 | 1.00 | 1.00 | 1.00 |
| plate assays | ELISA | `elisa_softmaxpro` | **fallback:** ELISAtools (Feng et al. 2019) real SoftMax Pro export | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| | multiplex | `multiplex_milliplex2025` | MILLIPLEX 15-plex on INTELLIFLEX, 2025 (lab data repo, not a paper; reference = Belysa) | 0.98 | 0.98 ³ | 0.98 | 0.98 | 0.98 |
| | plate reader (IC50) | `platereader_zhou2025` | Zhou et al., *PLoS One* 2025, 10.1371/journal.pone.0329272 (CCK-8 OD, PMC OA S3) | 0.50 | 0.25 | 0.42 | 0.33 | 0.33 |
| molecular | qPCR | `qpcr_nugent2025` | Nugent et al., *Nat Methods* 2025, 10.1038/s41592-025-02702-6 (Bio-Rad CFX exports + source data) | 1.00 | 0.60 | 0.40 | 0.50 | 0.95 |
| | western blot | `westernblot_arora2026` | Arora et al., *Cells* 2026 resubmission (raw TIFs; reference densitometry withdrawn by the authors) | 0.22 | 0.00 | 0.06 | 0.03 | 0.06 |
| | DNA gel | `gel_hua2024` | Hua et al., *eLife* 2024, 10.7554/eLife.98238 (raw genotyping gel, ladder not named) | 0.00 | 0.33 | 0.67 | 0.50 | 0.33 |
| imaging | immunofluorescence | `if_jump_cpjump1_2024` | Chandrasekaran et al., *Nat Methods* 2024, 10.1038/s41592-024-02241-6 (CPJUMP1 Phenix TIFFs; ref. CellProfiler) | 0.94 | **0.00** ⁴ | **0.00** ⁴ | 0.00 | 0.92 |
| | brightfield IHC | `ihc_seaad_6e10_2024` | Gabitto et al., *Nat Neurosci* 2024, 10.1038/s41593-024-01774-5 (SEA-AD 6e10 DAB; ref. HALO) | 0.00 | 0.00 | 0.41 | 0.20 | 0.57 |
| | 3-D nuclei | `zstack_allen_hipsc2023` | Viana et al., *Nature* 2023, 10.1038/s41586-022-05563-7 (Allen hiPSC; ref. authors' 3-D seg.) | 0.85 | 0.85 | 0.85 | 0.85 | 0.85 |
| | calcium imaging | `calcium_zaki2024` | Zaki et al., *Nature* 2025, 10.1038/s41586-024-08168-4 (DANDI:000718 miniscope; ref. Minian ROIs) | 0.54 | 0.54 | 0.54 | 0.54 | 0.30 |
| in vivo | survival | `survival_keynote689` | Uppaluri et al., *NEJM* 2025, 10.1056/NEJMoa2415434 (KEYNOTE-689, reconstructed IPD) | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| | tumour growth | `tumour_romerobecerra2025` | Romero-Becerra et al., *Nat Commun* 2025, 10.1038/s41467-025-65218-9 (PDX volumes) | 1.00 ⁵ | 1.00 | 1.00 | 1.00 | 1.00 |
| | **mean of 16** | | | **0.70** | 0.58 | 0.63 | **0.61** | **0.69** |

¹ The module run used the authors' scatter-gate coordinates. Without them the module's own gates score 0.59, and
`bioanalyst fixed-flow` scores 0.41.
² The 12 reference log2FCs were read from the authors' volcano figure and the tolerance is generous, so this is weak
evidence.
³ Strictly 0.00: the agent wrote `A3;A4` where the sheet asked for the first well. The scorer now takes the first well
of such a list; both scores are kept (`..._r1-strict.json`).
⁴ The LZW-compressed TIFFs cannot be read: `imagecodecs` is not in the `ihc` extra.
⁵ The tolerance is 2 reference SEs; 6 of 9 groups are within 1 SE.

Run health: **shipped, 29 of 36 runs finished; 14 of 36 trajectories contain "No such tool available".**
**Patched, 18 of 18 finished; 0 contain that refusal.** The shipped qPCR count includes each panel separately.

### What the numbers say
- **Where the tools are right, the agent is right.** Survival (22 of 22 KEYNOTE-689 quantities: HRs, CIs, 36-month
  rates, medians), tumour growth, proteomics, ELISA, multiplex, 3-D nuclei: module = agent in every run.
- **The biggest agent-side loss was plumbing, not science.** The patched arm lifts qPCR from 0.50 to 0.95, IF from
  0.00 to 0.92, and IHC from 0.20 to 0.57. Over all tasks the agent mean rises from 0.61 to 0.69, level with the
  module (0.70).
- **The biggest module-side gaps:**
  - scRNA annotation on PBMC: ARI 0.33;
  - DAB object counting: it cannot return "no plaques" (0.00 with defaults);
  - DNA gel sizing with an unnamed ladder on a short run;
  - a plate reader saturation ceiling that drops modern-reader data;
  - one-photon calcium ROI detection.

## Findings, by cause

### A. The agent harness (affects every assay)
1. **The Claude provider loses the model's native tool calls when web search is off** (the default)
   (`benchanalyst/providers.py`, `claude_command` / `_run_cli`, about lines 303-339).
   - The CLI is run with `--output-format json`, so only the final result comes back. When the model calls
     `custom_step`, `finish`, `qpcr_relative_expression`, … natively instead of in the JSON envelope, the CLI answers
     "No such tool available" and the call is lost.
   - The salvage in `CLIChatClient.create` works only on the stream-json path (web on).
   - The model then tells the scientist that the tools are missing and stops (`reason: no_tool_calls`).
   - Shipped runs that died this way: IHC r1, western blot r1, qPCR s5d in r1 and r2. Others (plate reader r1,
     calcium, survival…) lost turns.
   - Fix as tested: always use stream-json and parse it with `_stream_result` (`agent_patched.py`). After the fix, 18 of
     18 runs finished.
2. **A harness action removes real cells.** `calcium.rois_not_cells` carries a `harness_action` ("re-run calcium_traces
   with remove_rois=flagged … Do this instead of acknowledging the finding").
   - On one-photon miniscope data the shape checks (`no_soma_in_mean_image`, neuropil) flag ROIs that are mostly real
     cells: 31 of 35 flagged ROIs are authors' cells (module analysis).
   - In both arms the agent removed 51 of 92 ROIs. The patched run then wrote out only the kept ROIs, and its recall
     fell from 0.38 to 0.18.
3. **Write-table tools cannot reshape.** `multiplex_write_table` has no "first well" option; the bulk, western and
   multiplex writers refuse the sheet's column names until renamed.
   - Agents fall back to unvalidated `custom_step` code (plate reader, bulk, qPCR) or write a format the sheet did not
     ask for (multiplex `A3;A4`).
   - Typed lane indices are refused as "hand-written numbers" (western blot r1).

### B. Environment / input formats
4. **Compressed TIFFs.** `imagecodecs` is not a dependency (`pyproject.toml` `ihc` extra), so LZW TIFFs fail in
   `ihc.py` / `ihc3d.py`. Phenix, many Opera / ImageXpress exports and OME-TIFFs are LZW-compressed. `westernblot.py`
   already has a Pillow fallback; the image loaders do not.
5. **Count tables from different genomes are merged silently.** `bulkrna.py:505` outer-joins the featureCounts tables
   and fills missing values with 0.
   - The agent then fitted one NB GLM over both strains (36 samples, pooled dispersion), although the sheet said to
     analyse the strains separately.
   - Result: 1,492 "up" genes where the paper reports 16. Needed: a finding when gene sets are disjoint between files,
     and per-batch DE.
6. **Plate layouts.** No plate tool reads the common Excel layout with doses in rows and OD replicates in columns
   (no plate map), so the agent wrote its own 4PL in a custom step.
7. **Multi-plate qPCR plate maps** are keyed by the bare well (`qpcr.py` about line 364), so plate 4 A01 and plate 7
   A01 collide.
8. **Bare MILLIPLEX / Belysa xPONENT exports** with no expected-concentration block classify no well as a standard
   until per-analyte standards are passed; `Standard\d+`, `Background0`, `Control\d+` names are not used.
9. **Survival input names:** `efs_months`, `pfs`, `*_months` are not time aliases (`survival.py:87`). Units are
   hard-coded as days and animals (`survival.py` about lines 936 and 1124). "SOC" / "standard of care" is not
   recognised as the control arm (`survival.py:61`).

### C. Analysis methods
10. **scRNA annotation (PBMC):** ARI 0.33 against the authors' 15 types.
    - 1,234 B / T cells were called "skeletal muscle fiber" / "slow muscle cell". `tissue_tags('blood')` is empty
      (`scrna_reference.py` TISSUE_WORDS), so muscle types are allowed in blood.
    - An unsupported suggestion is accepted under its plain name when no supported cluster shares it
      (`scrna.py` about lines 1765-1768).
    - There are no T-memory, dendritic-cell or CD8 subsets. CD8 T came out at 1.7% vs 6.6%, and the paper's CD4
      effector-memory effect cannot be tested.
11. **DAB object counting** (`ihc_objects.py` about line 424): per-image Otsu, a 0.1 OD floor and an 8 µm default
    diameter.
    - On plaque-free tissue the module counts about 5,200 specks/mm² (HALO: 0). Plaque sizes chosen post hoc gave
      0.34.
    - The patched agent chose a batch threshold (0.46 OD) and a 200 µm² floor itself, correctly found zero plaques in
      the 2 plaque-free donors, and reached 0.57.
12. **Mixed models report a converged fit as failed** (`stats.py:251`).
    - statsmodels warns "failed to converge … Retrying with lbfgs" and then converges, but any warning containing
      "converge" marks the fit as failed.
    - `tumour_mixed_model` then falls back to a random intercept only, with p-values that are too small
      (Fulv_Trast × day: p 0.004 instead of 0.020). Reproduced here on the task data.
13. **Plate reader saturation.** `DEFAULT_READER_MAX["absorbance"] = 3.5` (`platereader.py:85`) drops every 48-h well
    of a BioTek EPOCH dataset (OD 4.1-4.2).
    - When every vehicle well is gone, `dose_response` raises "no usable vehicle" (`platereader.py` about line 1208)
      instead of warning. With reader max 4.5 the module scores 0.83.
14. **Bulk DE method.** There is no edgeR quasi-likelihood F-test (`bulkrna.py:56`, `DE_METHODS`).
    - The NB Wald test calls extra genes on low-count data (FNV strain F1 about 0.6).
    - Genes with an all-zero group get log2FC ±15-17 instead of a prior-count shrunk value.
15. **Gel sizing.**
    - An unnamed ladder on a short run is anchored with the top visible band as the ladder's largest size, which
      inflates sizes 1.5-1.7×. The conservative findings (`gel.ladder_ambiguous`, `non_quantitative`) are good.
    - The ladder list has gaps: `neb_100bp` has no sizes, and there is no Takara DL2000.
16. **Western blot:**
    - no rotate or crop step (film scans rotated 90° cannot be used);
    - automatic lane counts over-segment faint membranes (10-25 lanes on 4-lane blots).

    The saturation guard flagged exactly the membranes whose densitometry the authors later withdrew; that is a
    correct refusal, though it scores low.
17. **3-D nuclei:** touching nuclei in dense colonies merge (fov_3 F1 0.73), and volumes are 13% larger than the
    authors'.
18. **IF:** nuclei counts are +6% (border nuclei kept). The nuclear/cytoplasmic ratio is 9% low, because the
    cytoplasm is a ring rather than a propagated whole cell.
19. **Flow:**
    - no cut-off taken from an FMO / control tube (mean + k·SD);
    - no density-fraction scatter gate;
    - `auto` gating fails every sample when one tube has no valley;
    - `fixed-flow` looks for valleys on the linear scale (`pipelines.py` about lines 33-39).

    With its own scatter gates the agent's % live is 4-7 points high.
20. **ELISA:** a 4PL top asymptote of 14 OD (maximum observed 2.4) is not flagged. Unknowns come out about 22% above
    SoftMax Pro's on an unsaturated top standard.

## Improvement plan, round 1 (in priority order; each item: where, and done when; status in the fix-round section above)

**P0: the agent's reliability (small changes, largest effect)**
1. **Native-call salvage in every provider mode.** `providers.py`: use stream-json and `_stream_result` whether or not
   the web is on, and add a test with a recorded refused native call. *Done when:* this suite's shipped arm finishes
   ≥ 35 of 36 runs, with no "No such tool available" in any trajectory. Tested here: 18 of 18, mean 0.61 → 0.69.
2. **`imagecodecs` in the `ihc` extra** (and `uv.lock`), plus a Pillow fallback in `ihc.py` / `ihc3d.py` like the one
   in `westernblot.py`. *Done when:* `if_jump_cpjump1_2024` loads in the shipped app; a test reads an LZW TIFF.
3. **Mixed-model convergence.** `stats.mixed_model`: trust `fit.converged`, treat "Retrying … lbfgs" as a note,
   record the random structure used, and warn on fallback. *Done when:* the SynergyLMM data keep the random slope and
   Fulv_Trast × day gives p ≈ 0.020.
4. **Harness actions must not delete data on a heuristic.** Turn `calcium.rois_not_cells` into a warning when the
   recording looks one-photon (or always ask), and relax the soma and neuropil checks for one-photon movies.
   *Done when:* `calcium_zaki2024` keeps ≥ 90% of the authors' cells that the module found.

**P1: wrong numbers in common lab situations**
5. **Bulk RNA-seq.**
   - A finding when count files have disjoint gene sets; DE per strain / batch by default.
   - An edgeR-QL method.
   - Prior-count log2FC for all-zero groups.

   *Done when:* the agent's `bulk_cosi2025` ≥ 0.8 and FNV F1 ≥ 0.85.
6. **scRNA for blood.**
   - A blood/PBMC tissue tag that excludes solid-tissue types.
   - Never accept an unsupported suggestion under its plain name.
   - PBMC subset panels: CD4/CD8 naive/CM/EM/TEMRA, MAIT, γδ, cDC1/cDC2/pDC, CD56bright/dim.

   *Done when:* ARI ≥ 0.6 on `scrna_binvignat2024` and no muscle labels, checked on development data only, with the
   confirmatory sets untouched (house rule, TODO.md).
7. **Plate reader.**
   - Reader-specific maximum (or inferred from the data) instead of 3.5 OD.
   - A warning, not an abort, when vehicle wells are saturated.
   - A reader for dose-in-rows Excel layouts.

   *Done when:* `platereader_zhou2025` module ≥ 0.8 and the agent uses `plate_dose_response`, not a custom step.
8. **DAB object counting.**
   - A deposit/plaque preset (15-50 µm).
   - A batch or background-referenced threshold that can return zero.
   - Second-chromogen handling.

   *Done when:* `ihc_seaad_6e10_2024` module ≥ 0.6, with plaque-free donors < 10/mm².
9. **Table writers that reshape.** Rename / select columns and "first of a replicate list" in every `*_write_table`,
   so agents stop writing custom steps to format output.

**P2: features and robustness**
10. **Flow.** A cut-off from a control tube, a density-fraction gate, `auto` that skips tubes without a valley, and an
    asinh transform in `fixed-flow`. *Done when:* the module without author coordinates ≥ 0.9 on `flow_schorling2026`.
11. **qPCR, multiplex and survival inputs.**
    - qPCR: plate maps keyed by (plate, well).
    - Multiplex: classify `Standard\d+` / `Background0` / `Control\d+` names in xPONENT exports.
    - Survival: time aliases (`*_months`, `efs`, `pfs`), units from the data, more control-arm names, "patients" for
      clinical data.
12. **Gel.** Fill the ladder table (`neb_100bp`, Takara DL2000); try several candidate ladders or use `top_band_bp`
    rather than anchoring the top visible band.
13. **Western blot:** rotate/crop before lane finding, and lane counting that holds on faint membranes.
    **3-D:** better splitting of touching anisotropic nuclei.
    **IF:** a border-nucleus option and a propagated-cell cytoplasm.
14. **ELISA:** a finding when the fitted top asymptote ≫ the maximum OD or EC50 > the top standard.
15. **In vivo synergy** (Bliss/HSA on growth rates), with the SynergyLMM data as its test.

**Evaluation itself**
16. Rerun this suite after P0: 3 runs per task, shipped code, so the agent column has error bars. Add Opus and the
    local Qwen model as arms.
17. Upgrade the weak references:
    - ELISA: a recent paper with a concentration table, on Zenodo/figshare (blocked here);
    - multiplex: compare with a paper, not Belysa;
    - proteomics: a mixed-species benchmark with known ratios;
    - western blot: a published, not withdrawn, densitometry.
18. **A small `pmc-oa-opendata` S3 helper** in `eval/`. PMC open-access packages, including supplementary source
    data, are reachable on S3 even where Zenodo, figshare and GEO are not. The plate reader and gel tasks came from
    there.

## Caveats
- **Exploratory, not registered.** One paper per assay type, 2 shipped runs and 1 patched run per task. A difference
  of a few points between arms is within run-to-run variation (gel: 0.33 vs 0.67 between repeats).
- **Several references are another program's output, not a number printed in the paper:**
  - CellProfiler (IF), HALO (IHC), Minian (calcium), Belysa (multiplex);
  - the authors' FlowCal notebook (flow) and edgeR tables (bulk);
  - reconstructed KM data (KEYNOTE-689);
  - figure-read values (proteomics);
  - withdrawn densitometry (western blot).
- **Two references are not recent:** ELISA is a 2019 fallback, and the hiPSC 3-D set is 2023. No recent ELISA with raw
  ODs was reachable.
- **Not held out.** The task builders saw the papers' numbers before running. Parameters were fixed from methods text
  before comparison and not tuned. Post-hoc variants (`*_module_readermax`, `*_posthoc`, `*_module_plus`,
  `*_module_auto`) are kept apart from the module column.
- **The fix round was made with these tasks in view.** The fixes target general failure modes (no parameters were
  fitted to a paper's numbers, and scorers were not changed), but the fix-round scores are development numbers, not
  held-out ones. The IHC module now uses the plaque options the task sheet names (`object_type='plaque'`,
  `second_chromogen='blue'`, per tissue area); the round-1 module run had no such options. A held-out check needs new
  papers.
- **Lenient scorer fixes after the first runs, applied to every arm:**
  - multiplex accepts `A3;A4`;
  - western blot normalises `Figure8` / `pCAD/totalCAD` spellings.

  Module scores were unchanged by both.
- **Network.** The sandbox could not reach Zenodo, figshare, GEO, EBI/PRIDE, Mendeley, CRAN or Bioconductor. Better
  candidates on those hosts are listed in each script's notes. Data came from GitHub, public S3 (CELLxGENE census,
  cellpainting-gallery, DANDI, Allen, SEA-AD, PMC OA) and PyPI.
- **Model.** The patched arm also had `imagecodecs`. Its gains on IF come from that; its gains on qPCR and IHC come
  from the provider fix.

## Reproduce

    RP_SCRATCH=/path/to/scratch            # downloads, task folders, runs (outside the repo)
    for t in eval/recent_papers/*_20??.py eval/recent_papers/elisa_softmaxpro.py; do
      PYTHONPATH=. .venv/bin/python $t fetch && PYTHONPATH=. .venv/bin/python $t build && PYTHONPATH=. .venv/bin/python $t module
    done
    .venv/bin/python eval/recent_papers/run_agent.py run --reps 2 --jobs 2           # shipped agent arm
    .venv/bin/python eval/recent_papers/run_agent.py run --patched --jobs 2          # round-1 exploratory arm (redundant now)
    .venv/bin/python eval/recent_papers/run_agent.py run --tag fixed --reps 2 --jobs 2   # fix-round arm (changed code)
    .venv/bin/python eval/recent_papers/run_agent.py run --tag round3 --reps 3 --jobs 2   # round-3 Sonnet arm
    .venv/bin/python eval/recent_papers/run_agent.py run --model claude-opus-5-5 --tag round3 --reps 2 --jobs 2   # Opus arm
    .venv/bin/python eval/recent_papers/summarize.py                                 # the tables above; results/summary.csv

Module v2 and v3: each task's `module` was rerun on the changed code and its JSONs were saved as `*_module_v2.json` /
`*_module_v3.json` (the `module` subcommands write `*_module.json`; rename after running). edgeR check: `eval/recent_papers/edger_ql_check/`.

qPCR has three sub-panels (`$RP_SCRATCH/tasks/qpcr_nugent2025/{s4a,s5c,s5d}`). Each is run with `bioanalyst analyze`.
The three `qpcr_groups.csv` files are stacked into one folder (with a `panel` column), and that folder is scored with
`qpcr_nugent2025.py score`. Per-run JSONs, with every quantity, reference, value and source, are in
`eval/recent_papers/results/`.
