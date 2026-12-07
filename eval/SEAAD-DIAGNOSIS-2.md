# SEA-AD NeuN, round 1: where the error came from, and what changed for eval-v1.6 (2026-12-02)

Task and metric as registered: NeuN+ cells/mm² per cortical layer from 20x DAB tiles, against the Allen Institute's
HALO quantification; per run the median relative error over the 5 layers (`eval/score_seaad_neun.py`), a missing
table or layer counted as 2.0 and errors capped at 2.0 (`eval/confirmatory_stats.py`).

Data used (all seen, development data now): the round-1 confirmatory run folders
(`eval/results/2026-11-28-confirmatory/{ba_rc1,ba,ba_o,cc}/seaad/`, 12 donors x 3 runs), the v1.4 and v1.5
development checks (H20.33.001, H20.33.031, H21.33.009, 3 runs each), those 15 donors' task folders and truth. No
other donor was opened. Replays, per-tile tables and the scripts that made the tables below:
`eval/results/2026-12-02-seaad-replay/` (local, not committed). The replay harness is `eval/seaad_replay.py`.

## Summary

- **rc1's error (0.426) is mostly model choices the tools allowed without a word, not the counting.** Replaying
  every rc1 run's own tool calls reproduces all 36 scores exactly. If each run had used the tools' default
  (`objects='auto'`, which detects the stained cells in the DAB plane) and finished, the arm would score about
  **0.30** (marker path 0.283 on the 12 donors with all tiles, model-free); Claude Code scored 0.355.
- **The costly choice is `objects='nuclei'`:** 20 of the 54 runs on rc1-code tools (10 of 36 round-1 runs, 5 of 9 in
  the v1.4 check, 5 of 9 in the v1.5 check) asked for a per-nucleus call, 17 at their first call and 3 after
  switching. On these slides the hematoxylin nuclei do not represent the stained cells (10-65% of stained cells hold
  exactly one segmented nucleus on all 15 seen donors; 'auto' needs 70%), so a per-nucleus count is not a cell
  count: 0.19x to 2.08x the stained-cell count in those 20 runs, in both directions, and moving with the
  segmentation diameter. Model-free on the 15 seen donors: per-nucleus error 1.21 (estimated diameter) or 0.54
  (10 µm) against 0.26 for the stained cells.
- **All three switches came from reading `pct_of_nuclei > 100%` as impossible** (rc1 H20.33.012 r2 and H20.33.039
  r2, v1.5 H20.33.001 r2). Each had given a nucleus diameter (10, 10, 12 µm), which segments too few nuclei (with
  10 µm, 47 of 293 tiles have more stained cells than nuclei); the stained-cell count, which does not use the
  nuclei, was right (0.115, 0.116 and 0.109-0.119 before the switch; 0.624, 0.614 and 0.741 after).
- **One run wrote no table (H20.33.043 r1, scored 2.0):** conditions were recorded under image names while the
  samples had other names, and `ihc_summarize(group_by='layer')` failed three times with a self-contradictory error
  ("no sample has a 'layer' condition; known fields: ['layer']").
- **v1.5's H21.33.009 failure was not a per-image threshold.** All three v1.5 runs called
  `ihc_positive_cells(objects='nuclei', threshold='auto_batch')` (one batch threshold, 0.160 OD); `PROTOCOL.md`
  2026-11-30 says "a per-image threshold". The overcount (Layer 2 1,264/mm² vs truth 457, 3.95x the stained-cell
  count of 320) is the per-nucleus call on a weakly stained slide. None of the 54 runs on rc1-code tools used a
  per-image threshold (one v1.3.1 run did at first, then re-ran with 'auto_batch').
- **What remains after those choices** is in the marker path itself: Layer 1 overcounted where truth is 4-38/mm²
  (we find 46-221/mm²), slide-level offsets of 0.4-1.6x on some donors, and H20.33.037, where the rc1 marker path
  and Claude Code agree with each other and disagree with the truth in the same way. None of these was changed (no
  generic fix found that would not be tuned to these donors' truth).

## 1. rc1 and Claude Code per donor

rc1 = eval-v1.4-rc1 + Qwen3.6 (same IHC code as main); CC = Claude Code. "objects" is the rc1 run's
`ihc_positive_cells` choice that made `summary.csv` (marker = `objects='auto'`/'marker', which detected stained
cells; nuclei = requested per-nucleus call); d10 = the run gave `nucleus_diameter_um=10`.

| Donor | rc1 r1 | rc1 r2 | rc1 r3 | rc1 mean | CC mean (range) |
|---|---|---|---|---|---|
| H20.33.012 | 0.115 marker | 0.624 marker -> nuclei, d10 | 0.115 marker, d10 | 0.285 | 0.222 (0.18-0.26) |
| H20.33.034 | 0.403 marker | 0.403 marker | 0.403 marker | 0.403 | 0.290 (0.17-0.37) |
| H20.33.037 | 0.544 marker | 0.544 marker, d10 | 0.544 marker | 0.544 | 0.503 (0.47-0.52) |
| H20.33.039 | 0.116 marker | 0.614 marker -> nuclei, d10 | 0.116 marker (80 turns) | 0.282 | 0.155 (0.06-0.26) |
| H20.33.043 | **2.000 no table** | 0.052 marker, d10 | 0.052 marker, d10 | **0.701** | 0.127 (0.05-0.18) |
| H21.33.004 | 0.385 marker | 0.385 marker | 0.385 marker | 0.385 | 0.657 (0.52-0.79) |
| H21.33.006 | **1.449 nuclei** | 0.132 marker | 0.273 marker, d10 | **0.618** | 0.299 (0.21-0.47) |
| H21.33.011 | 0.275 marker | 0.339 nuclei, d10 | 0.339 nuclei, d10 | 0.318 | 0.093 (0.05-0.13) |
| H21.33.021 | 0.191 nuclei, d10 | 0.444 marker | 0.191 nuclei, d10 | 0.275 | 0.859 (0.78-0.92) |
| H21.33.029 | 0.183 marker | 0.183 marker | 0.183 marker, d10 | 0.183 | 0.240 (0.07-0.34) |
| H21.33.031 | 0.316 marker | **1.421 nuclei** | 0.316 marker, d10 | **0.684** | 0.402 (0.28-0.60) |
| H21.33.044 | 0.538 marker, d10 | 0.400 nuclei, d10 | 0.374 nuclei, d10 | 0.437 | 0.417 (0.24-0.56) |
| **mean** | | | | **0.426** | **0.355** |

Other arguments: every rc1 `ihc_positive_cells` call used one batch threshold ('auto_batch', or 'auto' in marker
mode, which is one batch threshold); 16 of 36 runs gave a nucleus diameter (all 10 µm); 84 of 86 `summary.csv`
writes cited the pooled per-layer density (`ihc/group/layer/<layer>/neun_pos/density_per_mm2_pooled`), as the sheet
asks; layers came from the file names in every run that wrote a table; tissue fractions were 0.39-1.00 per tile
with no glass-only or failed tissue mask. Exclusions: all six runs of H20.33.039 and H21.33.044 excluded one
out-of-focus tile (Layer3_t1, Layer3_t4), and one run excluded H21.33.006 Layer4_t3 because its *nuclei*
segmentation failed (the marker count does not use the nuclei; that exclusion moved the run from 0.132 to 0.273 by
shifting the median layer).

## 2. The worst donors

- **H20.33.043 (0.701).** r2 and r3 detected stained cells and scored 0.052 (layers 0.95-1.26x truth). r1 loaded
  with a `sample_map` naming the samples `Layer1_t1`..., then recorded the layers under the image names
  (`H20.33.043_Layer1_t1`...). `ihc_summarize(group_by='layer')` looked the conditions up by sample name only and
  failed at turns 7, 10 and 11 with "no sample has a 'layer' condition; known fields: ['layer']"; the model then
  cited per-sample ids that never existed (`ihc/sample/H20.33.043_Layer1_t1/...`), and its last three turns hit the
  completion-length limit with no output (`no_tool_calls`, turn 17). A tool-plumbing failure, not a counting one.
- **H21.33.031 (0.684).** r1 and r3: stained cells, 0.316 (Layer 1 3.5x where truth is 38/mm²; Layers 2-6
  0.68-1.68x). r2 requested `objects='nuclei'` at its first call: per-nucleus 891/mm² against 446/mm² stained cells
  over the batch (2.0x), layers 4.17, 1.24, 2.42, 1.87, 2.53x truth: 1.421. 48% of stained cells hold exactly one
  segmented nucleus (820 none, 1,075 several): DAB-filled somata are split into several hematoxylin "nuclei".
- **H21.33.006 (0.618).** r1 requested nuclei: 496/mm² against 238/mm² (2.08x), layers 2.45, 1.24, 1.31, 3.09,
  2.45x: 1.449. r2 (stained cells) 0.132; r3 0.273 (the nuclei-based exclusion above).

## 3. Why a per-nucleus count fails here (model-free, same images, main's code)

`ihc_segment(channel='hematoxylin')`, then `ihc_positive_cells` in each mode on all tiles; mean over the 15 donors of
the per-donor error (`eval/results/2026-12-02-seaad-replay/diag_main*.csv`):

| | stained cells (marker) | per-nucleus, batch threshold | per-nucleus, per-image threshold |
|---|---|---|---|
| estimated nucleus diameter, 15 seen donors | **0.264** | 1.206 | 1.341 |
| `nucleus_diameter_um=10`, 15 seen donors | **0.264** | 0.536 | 0.508 |

- Stained cells holding exactly one segmented nucleus: 14.7-59.0% (estimated diameter), 10.1-64.7% (10 µm), on all
  15 donors: below the 70% at which 'auto' keeps the per-nucleus call.
- The per-nucleus count moves with the segmentation and in either direction on the same slide: H21.33.009, estimated
  diameter (v1.5 runs) 2.2-2.8x truth in Layers 1-3; `nucleus_diameter_um=8` (v1.4 r3) 0.33x in Layer 2. In the 20
  rc1-code runs that requested nuclei, per-nucleus / stained-cell density over the batch was 0.19-2.08.
- The per-nucleus path beats the stained cells on 1 of the 15 donors at each setting: H20.33.001 with the estimated
  diameter (0.104 vs 0.109, a tie) and H21.33.021 with 10 µm (0.19 vs 0.445), which is why two rc1 runs scored
  better on that donor with it (section 7).
- A per-image threshold is not worse than the batch one here (1.34 vs 1.21; 0.51 vs 0.54): the split itself is not
  what failed on these slides.

## 4. What Claude Code did differently

Claude Code wrote its own script per run (`cc/seaad/*/segment_neun.py.txt`): DAB from `rgb2hed`, Gaussian 1.5 px,
local background by a median filter of a coarse grid, hysteresis threshold (about 0.12 high / 0.06 low above the
background), opening (disk 2), holes filled, objects >= 30 µm², distance-transform watershed, objects touching the
bottom/right edge dropped, density per mm² of a tissue mask. It never counted nuclei. That is the same design as
rc1's `objects='marker'` (DAB above the local tissue level, opening, watershed, >= 25 µm², counting frame), with
thresholds tuned by eye per run, so its runs vary more (per-donor range up to 0.32) and it overcounts most layers
by 1.1-1.3x (median per-layer ratios 1.25, 1.12, 1.31, 1.25, 1.14); it also finished every run. Where it beat rc1
it was because rc1's run chose nuclei or failed to write (H20.33.043, H21.33.006, H21.33.031, H20.33.012,
H20.33.039) or because its thresholds suited the slide (H21.33.011 0.09 vs 0.27, H20.33.034 0.29 vs 0.40, and
narrowly H20.33.037 0.50 vs 0.54). rc1's stained-cell runs beat Claude Code's mean on 8 donors (H20.33.012,
H20.33.039, H20.33.043, H21.33.004 0.385 vs 0.657, H21.33.006, H21.33.021 0.444 vs 0.859, H21.33.029, H21.33.031);
H21.33.044 depends on whether its out-of-focus tile is excluded (0.538 with, 0.371 without, CC 0.417).

## 5. What remains in the stained-cell path (not changed)

Per-layer ratio (ours / HALO) with all tiles, model-free, main's code, and the batch threshold:

| Donor | threshold (peak OD) | L1 | L2 | L3 | L4 | L5-6 | error |
|---|---|---|---|---|---|---|---|
| H20.33.012 | 0.587 | 1.06 | 1.03 | 0.89 | 1.19 | 0.75 | 0.114 |
| H20.33.034 | 0.528 | 1.60 | 1.59 | 1.40 | 1.23 | 1.02 | 0.404 |
| H20.33.037 | 0.364 | 0.00 | 0.52 | 1.56 | 0.46 | 0.73 | 0.544 |
| H20.33.039 | 0.648 | 0.82 | 1.06 | 0.80 | 1.27 | 1.12 | 0.180 |
| H20.33.043 | 0.818 | 1.26 | 1.01 | 1.06 | 0.97 | 0.95 | 0.052 |
| H21.33.004 | 0.412 | 7.10 | 1.38 | 1.25 | 1.38 | 1.44 | 0.384 |
| H21.33.006 | 0.537 | 1.44 | 0.91 | 0.62 | 1.13 | 1.13 | 0.133 |
| H21.33.011 | 0.632 | 1.53 | 0.81 | 0.73 | 0.69 | 0.90 | 0.274 |
| H21.33.021 | 0.440 | 6.56 | 1.30 | 0.95 | 1.58 | 1.45 | 0.445 |
| H21.33.029 | 0.521 | 2.08 | 0.73 | 0.87 | 1.18 | 1.12 | 0.183 |
| H21.33.031 | 0.596 | 3.50 | 1.68 | 0.99 | 0.68 | 0.91 | 0.317 |
| H21.33.044 | 0.288 | 14.2 | 0.41 | 1.21 | 0.65 | 0.63 | 0.371 |
| **mean (12)** | | | | | | | **0.283** |

- **Layer 1:** where truth is below ~40/mm² (H21.33.004, H21.33.021, H21.33.044, H21.33.031, H21.33.029; H20.33.031
  in the dev check) we find 46-221/mm²; Claude Code overcounts the same tiles (H21.33.044 15.8-23x). One layer of
  five rarely sets the median.
- **Slide-level offsets:** H20.33.034, H21.33.004, H21.33.021 read 1.25-1.6x in most layers; H21.33.044 and
  H21.33.009 (dev) 0.4-0.7x in the dense Layers 2 and 4, both weakly stained (thresholds 0.29, 0.28). The offsets do
  not follow the batch threshold in one direction, so no stain-intensity rule explains them; HALO's fixed cohort
  threshold (`SEAAD-DIAGNOSIS.md` 7) is the likely source. A local-level estimate that excludes the cells might
  help the dense layers of weak slides, but choosing it on these 15 donors' truth would be tuning; left for a later
  version with its own check.
- **H20.33.037:** both methods give Layer 1 ~0, Layer 2 ~0.5, Layer 3 ~1.6, Layer 4 ~0.5 (Claude Code 0.47-0.52):
  the tiles and the truth's layer assignment disagree; not recoverable from the tiles.
- Excluding an out-of-focus tile moved H21.33.044 from 0.371 to 0.538 and H20.33.039 from 0.180 to 0.116 (the
  median layer shifts); the system prompt's "exclude QC failures" is kept.

## 6. Changes (generic; no donor rules, no HALO value in the tools)

All in `benchanalyst/assays/ihc.py` and `benchanalyst/tools_ihc.py`; stored artifact ids unchanged; tests in
`tests/test_ihc_choices.py`.

1. **A requested per-nucleus call is checked the way 'auto' checks it.** `ihc_positive_cells(objects='nuclei')` on
   brightfield DAB with a pixel size, hematoxylin nuclei, `measure='mean'` and no ring (the cases where 'auto' runs
   its one-to-one check) now runs that check. When fewer than 70% of the stained cells hold exactly one segmented
   nucleus, the call still returns the per-nucleus result as asked, plus `cross_check` (per-nucleus and stained-cell
   densities pooled over the batch, their ratio, the stained-cell threshold, `rerun_args {"objects": "auto"}`) at the
   top of the result, and raises a **blocking** finding `ihc.nuclei_not_cells` that names both densities and says to
   re-run with `objects='auto'` or acknowledge why a per-nucleus call is right. It fires on exactly the 20 runs that
   requested nuclei and on no other replayed run. A ring/max/median call (a per-nucleus measure 'auto' also keeps)
   and a nuclear stain whose nuclei match the cells (the synthetic sets, 94%) are not flagged.
2. **`pct_of_nuclei > 100%` in marker mode is explained where the model reads it.** When stained cells outnumber
   segmented nuclei in an image, `ihc_positive_cells` adds `pct_of_nuclei_note` and an info finding
   `ihc.stained_cells_exceed_nuclei` (the nuclei are undercounted, e.g. because `nucleus_diameter_um=10` was given;
   the stained-cell counts do not use the nuclei; a per-nucleus call would count at most the segmented nuclei), and
   `ihc_summarize` puts the same note ahead of its tables. Info, so it adds nothing to acknowledge.
3. **`ihc_summarize` finds conditions recorded under image names.** A sample without its own condition takes the
   value recorded under its images' names (image, file or file stem) when they agree, and says so
   (`conditions_note`); when nothing matches, the error now lists the recorded keys and the sample names.
4. **IHC findings come before the per-image list** in every IHC tool result (`tools_ihc._run`), so a result longer
   than the model's 12,000-character limit (a 19-tile per-nucleus result with the cross-check is about 12,000) keeps
   its findings; before, they were the last key and were cut first.
5. **'auto' on several brightfield images is one batch threshold in nuclei mode too** (as it already was in marker
   mode); `'auto_image'` asks for one per image; the recipe records the `'auto_batch'` that ran, so the methods text
   says "set once for all images". Requested by the v1.5 follow-up; no stored run used a per-image threshold, so it
   changes no replayed number (it changes the synthetic per-nucleus defaults only, whose tests still pass).

Not done: a plausibility finding for "positive fraction near 100% with poor separation" (in the model-free tables,
15 donors at both diameters, no tile exceeded 91% per-nucleus positive), and any change to tissue area, layer
pooling or the stained-cell detection (section 1: no systematic problem in the first two; section 5 for the third).
Positive density above the segmented-nuclei density is covered by change 2 (in marker mode it means the nuclei are
undercounted; in nuclei mode it cannot happen).

## 7. Replay without the model

`eval/seaad_replay.py` re-executes each stored run's tool calls, in order and with the recorded arguments, through
`benchanalyst.tools.execute` in a fresh workspace (calls that only read or talk are skipped), then scores the
`summary.csv` the replayed write produced. *before* = main's code (identical to eval-v1.4-rc1 for IHC), *after* =
this change; *after + follow* additionally repeats an `ihc_positive_cells` call at once with the `rerun_args` of a
blocking finding it raised (what the finding tells the model to do). The v1.3.1 arms' calls never set `objects`,
so under main's code (and this one) they already detect stained cells: their *before* differs from their original
score because the tools changed after v1.3.1, not because of this change.

Mean over donors (12 round-1 donors; 3 dev-check donors):

| Arm (stored runs) | original | before (main) | after | after + follow |
|---|---|---|---|---|
| BA rc1, round 1 (36) | 0.426 | 0.426 | 0.426 | **0.351** |
| BA v1.3.1 + Qwen3.6, round 1 (36) | 1.258 | 0.308 | 0.308 | 0.308 |
| BA v1.3.1 + Ornith, round 1 (36) | 0.506 | 0.295 | 0.295 | 0.295 |
| v1.4 check, rc1 (9) | 0.443 | 0.443 | 0.443 | **0.183** |
| v1.5 check, v1.5-rc1 (9) | 0.600 | 0.600 | 0.600 | **0.184** |

Per donor (mean of 3 runs):

| Donor | rc1 orig | rc1 before | rc1 after | rc1 after+follow | v1.3.1-Qwen orig | v1.3.1-Qwen replay* | v1.3.1-Ornith orig | v1.3.1-Ornith replay* |
|---|---|---|---|---|---|---|---|---|
| H20.33.012 | 0.285 | 0.285 | 0.285 | 0.115 | 1.054 | 0.115 | 0.723 | 0.115 |
| H20.33.034 | 0.403 | 0.403 | 0.403 | 0.403 | 1.337 | 0.392 | 0.766 | 0.403 |
| H20.33.037 | 0.544 | 0.544 | 0.544 | 0.544 | 0.981 | 0.556 | 1.033 | 0.556 |
| H20.33.039 | 0.282 | 0.282 | 0.282 | 0.116 | 1.102 | 0.148 | 0.753 | 0.124 |
| H20.33.043 | 0.701 | 0.701 | 0.701 | 0.701 | 1.412 | 0.052 | 0.226 | 0.052 |
| H21.33.004 | 0.385 | 0.385 | 0.385 | 0.385 | 2.000 | 0.385 | 0.412 | 0.405 |
| H21.33.006 | 0.618 | 0.618 | 0.618 | 0.179 | 0.710 | 0.130 | 0.241 | 0.132 |
| H21.33.011 | 0.318 | 0.318 | 0.318 | 0.275 | 0.900 | 0.275 | 0.225 | 0.275 |
| H21.33.021 | 0.275 | 0.275 | 0.275 | **0.444** | 1.378 | 0.473 | 0.350 | 0.444 |
| H21.33.029 | 0.183 | 0.183 | 0.183 | 0.183 | 1.325 | 0.184 | 0.266 | 0.184 |
| H21.33.031 | 0.684 | 0.684 | 0.684 | 0.316 | 1.576 | 0.462 | 0.475 | 0.316 |
| H21.33.044 | 0.437 | 0.437 | 0.437 | **0.550** | 1.321 | 0.520 | 0.599 | 0.538 |

\* before = after = after + follow for both v1.3.1 arms, run by run.

| Dev-check donor | v1.4 orig / after / follow | v1.5 orig / after / follow |
|---|---|---|
| H20.33.001 | 0.658 / 0.658 / 0.109 | 0.503 / 0.503 / 0.112 |
| H20.33.031 | 0.244 / 0.244 / 0.135 | 0.135 / 0.135 / 0.135 |
| H21.33.009 | 0.426 / 0.426 / 0.306 | 1.163 / 1.163 / 0.306 |

- With the same calls, no score changes in any arm (126 runs): the changes add information and findings, they do
  not change a number behind the model's back.
- If the model follows the blocking finding: rc1 0.426 -> 0.351 (better on 5 donors, worse on 2, same on 5); v1.4
  check 0.443 -> 0.183, v1.5 check 0.600 -> 0.184 (H21.33.009 1.163 -> 0.306 in all three v1.5 runs). The v1.3.1
  arms are unchanged (they never ask for nuclei).
- **The two donors that get worse** (H21.33.021 0.275 -> 0.444, H21.33.044 0.437 -> 0.550) are the cases where a
  per-nucleus count with `nucleus_diameter_um=10` happened to land nearer the truth. Kept, because the same
  per-nucleus path is worse on 14 of the 15 seen donors model-free at either diameter (section 3), its error
  depends on a free segmentation setting, and across the 20 runs that asked for it the follow-up helps 16, hurts 4
  (net -0.075 on rc1's mean, -0.26 and -0.42 on the checks).
- **H20.33.043 r1 stays 2.0 in replay:** with the change its `ihc_summarize(group_by='layer')` succeeds at turn 7
  (it failed at turns 7, 10 and 11 before), but the recorded later write cites ids that never existed, so a replay
  cannot show what the model would have done next. Its two sibling runs, which reached the layer table, scored
  0.052. If r1 had too, rc1 after+follow would be 0.297.
- On the six donors of the round-2 version rule (`CONFIRMATORY-2.md`: H20.33.043, H21.33.031, H21.33.006,
  H20.33.037, H21.33.044, H20.33.034), rc1's runs average 0.565; after + follow 0.449, or 0.341 if H20.33.043 r1
  completes. The rule allows v1.6-rc1 up to 0.615.

## 8. Limits

- Every gain above depends on the model reacting to a finding or a note; the plain replay shows the floor (no
  change) and "after + follow" the ceiling for change 1. Whether Qwen3.6 re-runs with `objects='auto'` when
  `ihc.nuclei_not_cells` blocks, or acknowledges it and keeps the per-nucleus numbers, whether it still switches
  after reading `pct_of_nuclei_note`, and whether H20.33.043-like runs now finish, can only be seen in the
  development check. An extra blocking finding could also cost turns in runs that ask for nuclei.
- The improvements were developed and measured on the same seen donors; the model-free tables use main's code and
  all tiles, so they differ slightly from runs that excluded tiles.
- The remaining stained-cell errors (Layer 1, slide-level offsets, H20.33.037) are untouched; round 2's donors will
  show them again.
- The per-image threshold change has no measured effect on SEA-AD (no stored run used it).
