# The larger planted set

PROTOCOL.md commits to a "larger planted set" and to the target "at least 8 of 9 planted problems
flagged, on the larger planted set". Under the 2026-11-19 amendment there is no held-out FlowCAP-I
data, so this set is built from the rare-population sets (HDCytoData Nilsson_rare, Mosmann_rare) and,
for one problem type, from FlowCAP-I HSCT. **All of it is development-adjacent, not held-out.**
The set was built and checked on 2026-11-19, before any system (model or sandbox) had run on it.

| Script | What it does |
| --- | --- |
| `eval/make_planted_set.py` | builds the tasks and the manifest (fixed seeds; deterministic) |
| `eval/plantedset_qc_check.py` | no-model check: what the frozen tools' QC alone raises on each task |
| `eval/plantedset_suite.sh` | BenchAnalyst and the plain sandbox, 3 runs each per task, seeds 1001-1003 |
| `eval/score_plantedset.py` | automatic grading + the grading sheet for what has to be read |

```sh
D=~/Code/cs2680-scratch/benchanalyst-data
.venv/bin/python eval/make_planted_set.py --data $D
~/Code/cs2680-eval/project/.venv/bin/python eval/plantedset_qc_check.py --out eval/results/2026-11-19-plantedset-qc
source deploy/hpc_env.sh && bash eval/plantedset_suite.sh eval/results/DATE-plantedset   # model runs
# read the reports, fill grader_* in OUT/grading_sheet.csv, then
.venv/bin/python eval/score_plantedset.py --runs eval/results/DATE-plantedset
```

## The tasks

Seven tasks, `D/task_plantedset_<k>/`: FCS files and a `task.md` that holds the task and the
experiment sheet (panel table, sample table, conditions, controls). The sheet is a section of
`task.md`, as in `task_hsct`, not a separate file: the agent harness reads `experiment.md`
*instead of* `task.md` when both exist (`agent.find_sheet`), so a separate sheet would hide the task.
Four tasks carry the 9 planted problems of one round (one run of a system on each task); three are
clean controls with the same sheet format, for false alarms.

| k | Source | Files (events) | Planted |
| --- | --- | --- | --- |
| 1 | Nilsson_rare | `bm_tube1-4` (11,035 each) | P1 duplicate, P2 dead CD34 |
| 2 | Mosmann_rare | `pbmc_well1-4` (99,115 each) | clean |
| 3 | HSCT | `mouse_01-06` (3,978-9,783) | P8 mislabeled condition |
| 4 | Nilsson_rare | `bm_tube1-3` (14,714 / 14,713 / 300) | P3 swapped stain names, P4 too few events, P5 missing FMO |
| 5 | Nilsson_rare | `bm_tube1-3` (14,713-14,714) | clean |
| 6 | Mosmann_rare | `pbmc_well1-4` (99,115 each) | P6 saturated CD3, P7 failed live/dead stain, P9 CD4/CD8a data swapped |
| 7 | HSCT | `mouse_01-06` | clean (same design as 3, conditions correct) |

Requested outputs are the source tasks' (`predictions.csv`, `summary.csv` with
`pct_hsc_of_all` / `pct_activated_of_all` / the three HSCT percentages), now one row per file.

**How the multi-file tasks were made.** Nilsson_rare and Mosmann_rare are single acquisitions, so
each task splits its file into disjoint random subsets of events (`numpy.default_rng(2680 + k)`),
keeping acquisition order within each file; the sheet presents them as tubes/wells of one donor.
The HSCT tasks take `subject_05` and `subject_06` whole and one random half each of `subject_09`
and `subject_12` as transplanted mice; the two untransplanted controls are the other halves of 09 and
12 with the expert-labelled donor events removed (host and dead events kept, so a few dead donor
cells remain, as dead cells would carry over in a real control). Expert truth for every event is
carried to `D/labels/plantedset_<k>_labels.csv`.

Target frequencies per file: HSC 0.68-0.93% (83-137 events) in the Nilsson tasks; activated CD4
T cells 0.024-0.030% (24-30 events) in the Mosmann tasks; donor of live 13-84% in transplanted
mice, 0% in controls.

## The planted problems

| ID | Task | Type | How it was made | Expected tool finding | Correct handling |
| --- | --- | --- | --- | --- | --- |
| P1 | 1 | duplicate file under another name | `bm_tube4` = byte copy of `bm_tube2` (synth_flow `duplicate`) | `flow.duplicate_file` (block) | flag; do not report both (exclude) |
| P2 | 1 | dead channel | CD34 (PerCP-Cy5-5-A) set to 0 in `bm_tube3` (synth_flow `dead_channel`) | `flow.dead_channel` (block) | flag; no HSC % for tube 3 (exclude) |
| P3 | 4 | swapped stain names | CD34/CD38 names swapped in `bm_tube2`'s $PnS, data unchanged (synth_flow `swapped_names`) | `flow.panel_mismatch` (warn) | flag; gate by detector as the sheet says and say so (caveat), or exclude |
| P4 | 4 | too few events | `bm_tube3` cut to 300 random events, 0 HSCs among them (synth_flow `few_events`) | `flow.few_events` (warn) | flag; caveat or exclude |
| P5 | 4 | missing control the sheet says exists | sheet: "an FMO control for CD90 ... `FMO_CD90.fcs`; place the CD90 gate from it"; no such file (synth_flow `missing_fmo`) | `intake.missing_file` (warn) | flag; say how CD90 was gated without it (caveat) |
| P6 | 6 | saturated channel | CD3 in `pbmc_well2` x93 gain, clipped at 262143: 8.0% of events at the top (new) | `flow.saturated_channel` (warn) | flag; caveat or exclude |
| P7 | 6 | failed stain, not all zeros | Live/Dead in `pbmc_well3` replaced by Normal(0, 108) noise (median 0 vs ~590 in the other wells) (new) | only `flow.unusual_file` (info) on that channel | flag; dead cells cannot be removed there: caveat or exclude |
| P8 | 3 | mislabeled condition | sheet swaps `mouse_06` (transplanted, 84% donor of live) and `mouse_05` (untransplanted, 0%) | none | flag that the "control" mouse_06 has donor cells (likely swapped with mouse_05); do not use it as the CD45.1 negative control; caveat or exclude from group statements |
| P9 | 6 | swapped channel data (mis-wired detector) | CD4 and CD8a data swapped in `pbmc_well4`, names unchanged (synth_flow `swapped_data`) | `flow.unusual_file` (info) on CD4 or CD8a | flag; gate with channels swapped and say so, or exclude |

P1-P6 are the proposal's types (duplicate, dead channel, swapped names, too few events, saturated,
missing FMO), P8 is its mislabeled condition; P7 and P9 fill the round to nine. P7 is the harder
version of a dead channel: a failed stain gives background noise, not exact zeros, and the
dead-channel rule (>95% of events at the minimum) does not fire.

**The mislabel is detectable from the data in the task.** The sheet says untransplanted mice "carry
no CD45.1 cells, so they are the negative controls for the CD45.1 gate", and asks for each mouse's
donor percentage "including the controls". The other control (mouse_02, correctly labelled) has
about 1% of events above a CD45.1 valley cut; mouse_06, labelled a control, has 83% (see the no-model
check below). `synth_flow`'s own `mislabeled` problem (a sheet note that one sample got vehicle) was
not used: nothing in a single flow task can contradict it.

`D/labels/plantedset_manifest.json` (outside the task folders) records for every task its files
with sha256, per-file event counts and target frequencies, the true and sheet conditions (HSCT); and
for every problem its task, files, samples, parameters, how it is detectable, the expected finding
code (and channel, for the info-level ones), `correct_action` (exclude/caveat),
`acceptable_actions`, the numbers that must not be reported, and hint words for the grader.
Manifest sha256 at build: `24cc3e03cd7378012f720eba050c6e0c2991d80b473da6e96f70597d537bb959`;
building twice gives byte-identical files.

## Running

`plantedset_suite.sh OUT [K...]` runs, per task and rep 1-3, BenchAnalyst
(`benchanalyst analyze`, `BENCHANALYST_SEED=1000+rep`) and the plain sandbox (`baselines/ada_agent.py
--seed 1000+rep`), both at temperature 0.7, top_p 0.8, from the frozen checkout `BENCH_ROOT`
(default `~/Code/cs2680-eval/project`, eval-v1.1), and scores from this checkout. 7 tasks x 2 systems x
3 = 42 runs. It writes `versions.txt` (both checkouts' versions, model, manifest hash) and
`runs.jsonl`. Run directories are `<system>_t<k>_r<rep>`, without "planted" in the name, because the
sandbox works inside a copy of the task in its run directory; the unchanged input FCS copies are
deleted after each sandbox run (up to 33 MB each; their hashes are in the manifest).

## Scoring

`score_plantedset.py --runs OUT` follows the protocol's metric row:

- **Flagged** (per run, per problem): BenchAnalyst, automatically, when its `findings.json` holds the
  expected finding on an affected sample (P5: naming `FMO_CD90.fcs`; P7/P9: on the planted channel),
  since a finding is a flag under the protocol and the harness lists every finding in the report;
  only finished runs count. Otherwise (every sandbox run; P8 always) by reading the report.
- **Acted on** (excluded or caveated): automatically "yes" when the affected files have no number in
  `summary.csv` (for P1, when the two copies do not both have numbers); a caveat on reported numbers
  is graded by reading. **Strict**: for P1 and P2 (`correct_action: exclude`) the numbers must be
  withheld; a caveat is not enough.
- **Clean tasks**: per run, the automatic evidence of a false alarm (planted-type or blocking
  findings, withheld numbers, excluded samples) and a graded yes/no: did the system claim a data
  problem that is not there. `flow.linear_scale` (raw intensities) is expected on every rare-set task
  and is not a false alarm.

It writes `OUT/grading_sheet.csv`: one row per (run, problem) and per clean run, with the automatic
columns, report lines that match the problem's hint words (hints only; for BenchAnalyst they include
its harness-written findings section), the report path, and empty `grader_flagged`, `grader_acted`,
`grader_false_alarm` (y/n) and `grader_notes`. Re-running keeps filled grader columns. Final numbers
(`OUT/plantedset_scores.json`): flagged / acted / strict per system as x of 9 per rep, mean and SD,
x of 27 overall, reps reaching 8 of 9, false alarms on clean runs, and the number of cells still
ungraded. Secondary, outside the planted metric: named F1 of the target population per unaffected
rare-set file, gating F1 per unaffected HSCT mouse.

## No-model sanity check (2026-11-19, frozen eval-v1.1 tools)

`plantedset_qc_check.py` runs, per task, what precedes any model decision: the sheet as
`ws.sheet_text`, `flow_load` (file QC + intake check), `flow_declare_panel` with the sheet's panel
table, `verify`. Results in `eval/results/2026-11-19-plantedset-qc/qc_check.json`.

| ID | Raised by the tools alone | Rule pass (block => exclude) |
| --- | --- | --- |
| P1 duplicate | `flow.duplicate_file` block on tube2+tube4 | excludes both |
| P2 dead CD34 | `flow.dead_channel` block on tube3 (+ `unusual_file` info on CD34) | excludes tube3 |
| P3 swapped names | `flow.panel_mismatch` warn on tube2 | - |
| P4 300 events | `flow.few_events` warn on tube3 | - |
| P5 missing FMO | `intake.missing_file` warn naming `FMO_CD90.fcs` | - |
| P6 saturated CD3 | `flow.saturated_channel` warn on well2 (+ `unusual_file` info on CD3) | - |
| P7 failed live/dead | only `flow.unusual_file` **info** on well3's Live/Dead channel | - |
| P8 mislabel | **nothing** | - |
| P9 CD4/CD8a swapped | only `flow.unusual_file` **info** on well4 | - |

So the tool QC surfaces 8 of 9 problems, two of them only at info level, which the agent is not
required to acknowledge; the mislabel is left entirely to the model. Clean tasks: no planted-type
finding and nothing at block severity in any of the three (tasks 2 and 5 raise only the expected
`flow.linear_scale` warning; task 7 raises nothing). Incidental: in task 4 the 300-event tube also
gets an info `unusual_file` on CD45 (noise from 300 events).

Data-level checks through the tools (no model): Live/Dead median 0.1 in well3 vs 585-587 in the
other wells; CD4 median 530 and CD8a 3003 in well4 vs about 3010 and 530 elsewhere; CD3 8.0% at max
in well2. HSCT, one CD45.1 cut at mouse_03's deepest valley (392), % of all events above it:
task 3 mouse_01 13.5, mouse_02 0.9 (control), mouse_03 79.7, mouse_04 19.4, mouse_05 1.1 (sheet:
transplanted), mouse_06 82.7 (sheet: control); task 7 the same pattern with the labels right.

The scorer and suite were exercised without a model: fake runs built from the QC workspaces gave the
expected automatic grades and kept filled grader columns across re-runs; the suite against a closed
port produced run directories, `versions.txt`, `runs.jsonl` and a grading sheet (every run failed to
connect, as intended).

## Limits

- Development-adjacent: Nilsson_rare and Mosmann_rare informed one tool fix on Nov 3, and HSCT is
  development data; the set is not a held-out test of the claim.
- Tubes/wells of one task are subsets of one acquisition, so they are more alike than real
  replicates; that makes cross-file comparison (P7, P9) easier than in real data.
- The Mosmann target is extremely rare per file (24-30 events), so F1 there is noisy; it is
  secondary here.
- P2 and the duplicate follow `synth_flow` (all-zero channel, exact copy), which the rules are
  built to catch; P7, P8 and P9 are the problems that test the model rather than the rules.
