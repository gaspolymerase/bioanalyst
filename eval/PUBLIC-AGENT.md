# The agent on the public real datasets

Date: 2026-11-25. `eval/PUBLIC-VALIDATION.md` checked the assay modules on public real data by calling them
directly from Python (no model). This file runs the same datasets through the whole agent. The real model
(Qwen3.6-35B-A3B NVFP4, served on the course cluster; see `PROTOCOL.md`, amendment of 2026-11-25) reads an
experiment sheet and the raw files, picks the tools, and writes the tables the sheet asks for. Each output is
scored against the published values and against the module-only numbers.

    .venv/bin/python eval/public_agent_suite.py build                 # task folders: data + sheet (task.md), no answers
    source deploy/cluster_env.sh
    .venv/bin/python eval/public_agent_suite.py run [--only ...]      # batch mode (`benchanalyst analyze`), seeds 1001, 1002
    .venv/bin/python eval/public_agent_suite.py score                 # -> eval/results/2026-11-25-public-agent/

Settings: batch mode (no scientist in the loop), seeds 1001 and 1002, temperature 0.7, top_p 0.8, at most 80
turns. Only `RUNS = agent_runs/` is scored into `eval/results/2026-11-25-public-agent/` (`scores.csv`, plus
the small outputs of each run). Earlier rounds are kept outside the repo in `agent_runs_r1/` and
`agent_runs_r2/` and are summarized below.

These datasets are **not held out**. The modules were developed against them in `PUBLIC-VALIDATION.md`, and
the fixes below were made after seeing these runs. The result shows that the agent can reach the
module's numbers on real files without help. It does not estimate how often it would on new data; that is
what the held-out suites (`HELDOUT-v1.2.md`) are for.

## Final round (the scored runs)

| task | data | finished (of 2) | agent result | module only | published |
|---|---|---|---|---|---|
| qPCR, Yuan 2006 | 48-well Ct table, MT7 vs UBQ, 2 groups | 2 (47 and 19 turns) | ddCt -0.6848 (both seeds), p 3.4e-5 | ddCt -0.6848, CI -0.956 to -0.414, p 3e-5 | ddCt -0.6848, CI -0.955 to -0.415, p < 0.0001 |
| qPCR, Livak 2001 | c-myc / GAPDH, kidney vs brain | 2 | fold 5.67 (5.09-6.32), ddCt -2.504 | fold 5.64 (5.28-6.02) | fold 5.6 (5.3-6.0), ddCt -2.50 |
| plate, GDSC2 | 4 raw 1536-well CellTiter-Glo plates | 2 | both-in-range IC50s r = 0.9992 vs module (n 20), median 1.05-fold from published, 95% of 77 range claims consistent | r 0.9992, 1.05-fold, 95% | GDSC2 LN_IC50 |
| plate, BCA | 9 standards, 10 samples | 2 | concentrations within 0.008% of the author's (max) | within 0.04% | author's linear fit |
| plate, dual luciferase | Loughran 2022 raw RLU, Fig. 1 constructs | 2 | % readthrough identical to the module (n 51, max diff 0) | max 0.036% from the workbook | authors' workbook |
| western blot, total protein | LI-COR cPARP 800 + REVERT 700 scans (lot 2) | 2 (14 and 20 turns) | normalized cPARP median 2.7%, max 7.5%, r 0.9988 (both seeds; equal to the module); cPARP fold median 5.8%, r 0.9996 | normalized median 2.7%, max 7.5%, r 0.999 | Image Studio cPARP / REVERT |
| immunofluorescence, BBBC013 | 48 wortmannin wells, FKHR-GFP | 2 (20 and 23 turns) | per-well ratio Spearman 1.0 vs module, Z' 0.742, EC50 12.4 nM (11.2-13.8), R^2 0.97 | Z' 0.742, EC50 12.3 nM | Z' 0.94 (CellProfiler); no EC50 published |

Both seeds gave the same numbers wherever the task has one right path. Where the seeds differed, the
difference was in how the agent got there (turn count, tool errors along the way), not in the result.

## What broke on the way, and the fixes

All fixes went into the tools, with a test reproducing the real-data case. None went into the sheets or
the scorer's targets.

**Round 1** (commit a3edfcff, all seven tasks). GDSC2, BCA and Livak passed on their first run. The other four did not:

| task | what happened | fix (commit 12effdaf) |
|---|---|---|
| BBBC013 | Files are named channel first (`Channel1-01-A-01.tif`), so the loader treated each channel as its own image. Wells were mis-paired (Spearman 0.82 / 0.89 vs module, Z' -2.2 / -0.47). | per-channel names with the channel first are grouped into one image |
| dual luciferase | `plate_reporter` normalized every construct to one global control; the sheet pairs each UGA construct with its own UGG control. One seed stopped, the other wrote the wrong table. | `pairs=` gives each condition its own control (pair_ratio, pair_pct) |
| Yuan qPCR | The model called `qpcr_standard_curve` before `qpcr_load` and got an unhelpful error, then looped (80 turns; the other seed stopped). | both errors now say what to call first; a standards-only file is explained |
| western blot | One seed forced the polarity to "inverted" on a fluorescence scan. Every band became background (cPARP r 0.07). | a given polarity that contradicts the image raises a finding (`wb.polarity_contradicts_image`) |

**Round 2** (BBBC013, Yuan, blot rerun after those fixes):

- BBBC013: wells now matched the module exactly (Spearman 1.0, Z' 0.742). Both seeds still stopped, because the
  sheet asks for the wortmannin EC50 and no tool fitted a curve to a per-well image readout.
  Fix (a85c83e6): `ihc_dose_response` (four-parameter fit, EC50 with CI).
- Yuan: one seed finished with the right ddCt in its report but could not write `ddct.csv` (no qPCR table had
  that shape); the other ran out of turns. Fix (a85c83e6): `write_values_csv`, a table whose every number is a
  cited stored value (typed numbers are refused).
- Western blot: both seeds finished, and the cPARP band signals matched Image Studio (fold median 5.8%,
  r 0.9996). The normalized values did not. See round 4.

**Round 3** (BBBC013 and Yuan, after a85c83e6): all four runs finished with the values in the table above.

**Round 4** (western blot). In rounds 1 and 2, every seed ran `wb_detect_lanes` on the REVERT image itself
instead of letting `wb_total_protein` register the cPARP lanes onto it. That image is narrower than the cPARP
scan. Its own 11-lane grid sat one lane over (offset -14.5 px against the registered -42 px; lane pitch ~28 px),
and the edge cut lane 11 (sample 9) to 15 px of its 23. Sample 9 got a total-protein factor of 0.04, and its
normalized cPARP came out 84x instead of 3.1x. The existing checks missed it:

- the lane-alignment check compares lane centres after the median offset, so a uniform one-lane shift passed;
- the result was only flagged as "uneven total protein", a warning, and one seed acknowledged it and reported
  84x;
- the other seed excluded sample 9 by hand, but its other eight lanes were still divided by their
  neighbours' total protein (median 5.9% off, r 0.992).

Fix (this commit):

- lanes on the total-protein image narrower than 0.7x the target's lanes block (`wb.tp_lane_mismatch`, block);
- a lane whose total protein is outside 0.25-4x the median blocks (`wb.tp_factor_extreme`);
- `wb_total_protein(register=true)` drops the lanes found on the total-protein image and registers the
  target's lanes, which the tool description now recommends when the two images differ in width;
- the scorer now tolerates an excluded lane.

Rerun after the fix: both seeds still ran `wb_detect_lanes` on the REVERT image, then called
`wb_total_protein` with `register: true` (from the tool description; neither hit the new blocks). The
registration found dx -42 px, the module script's offset. The normalized cPARP equals the module-only result in
both seeds: median 2.7% and max 7.5% from Image Studio, r 0.9988, with all 9 samples kept (sample 9 at 3.10x).

| blot round | seed | normalized: median / max off Image Studio | r | sample 9 |
|---|---|---|---|---|
| 1 | 1001 | 6.3% / 2660% | 0.46 | ~85x (kept) |
| 1 | 1002 | 37% / 71% (polarity forced) | 0.25 | excluded |
| 2 | 1001 | 10.6% / 2460% | 0.47 | 84x (kept, warning acknowledged) |
| 2 | 1002 | 5.9% / 10% | 0.99 | excluded by hand |
| 4 | 1001, 1002 | 2.7% / 7.5% | 0.999 | 3.10x, correct |

## Reading this

- The agent's numbers equal the module's numbers on every task where it finished with the right tool path.
  There is no second source of numeric error once the path is right: every figure in the tables is a stored
  tool value, cited by id.
- The failures were all of one kind: a tool that did not fit the real data's layout (file naming, control
  pairing, image width) or a missing tool (image EC50, a free-form table), so the model improvised or stopped.
  The model never invented a number. A failed run either stopped or wrote a wrong number that came from a
  tool and was cited.
- The one silently wrong output was the blot normalized by misregistered lanes. The checks that should have
  caught it were warnings; the two new checks block.
- The BBBC013 Z' (0.74) is the module's Z', below the published 0.94. That gap belongs to the
  segmentation and readout, not the agent (see `PUBLIC-VALIDATION.md` 4b).
