# Qwen4 matrix: check-in notes

These notes come from watching the Qwen4 matrix (`eval/QWEN4-MATRIX.md`; exploratory) while it runs. For each BenchAnalyst loss or failure, they give the cause, the evidence and a proposed fix. Problems with the scorer or the benchmark design are listed separately.

The code under test is frozen as eval-v2.0 (`~/Code/cs2680-eval-v2.0`). Fixes go on a branch and are tested on development data. They then become a new version, measured separately, and are never mixed into the eval-v2.0 cells.

## Check-in 1: Sunday 2026-12-06, 02:25

### Progress and infrastructure

- **Runs scored:** 20 of 324, all from the public tasks' first run. The GPU job 29811 on cr-7 and the tunnel are up. The server answers `/v1/models` in 0.1–0.3 s.
- **Throughput below plan:** the run-1 wall times average about 900 s for BA, 360 s for SB and 1,300 s for BI. With 5 slots, the public phase would have ended about 07:15 instead of 04:30, and SEA-AD would have missed the 22:00 cutoff.
- **Why more slots are safe:** the server was running 5 requests, with 0 waiting and 55% of the KV cache in use.
- **Restart at 02:28:** I stopped the chain, the driver and the 5 runs in progress by PID, then restarted them with `MATRIX_SLOTS=7`, keeping the CPU-heavy cap at 4. Those runs were unscored, 1–37 minutes in, and restart from scratch. The restart is logged in `runs.log`.
- **Health-check holds:** the driver's 8-second health check reported the endpoint down 6 times in the first 75 minutes, for 30–450 s each and about 14 minutes in all. Runs already in progress carried on; only new starts waited. The likely cause is VPN or tunnel blips, since the server itself answers quickly. This costs throughput, not scores.

### BenchAnalyst losses and failures

None so far. `triage.csv` has not been created, because no BA run has failed or scored more than 2 points below the best other system.

| task | BA eval-v2.0, run 1 | SB, run 1 | BI, run 1 | CC, mean of 3 runs |
|---|---|---|---|---|
| qPCR ddCt (Yuan 2006) | 1.000 | 1.000 | 1.000 | 1.000 |
| qPCR fold change (Livak 2001) | 0.993 | 0.993 | 0.993 | 0.993 |
| Dose-response IC50 (GDSC2) | 0.999 | 0.992 | 0.994 | 0.999 |
| BCA protein | 1.000 | 1.000 | 1.000 | 1.000 |
| Dual luciferase | 1.000 | 0.902 | 1.000 | 0.928 |
| Western blot (LI-COR) | 0.917 | running | running | 0.644 (one run 0, see below) |
| IF translocation (Z′) | 0.790 | 0.781 | running | 0.747 |
| Survival (R lung) | 1.000 | 0.750 | running | 1.000 |

To follow up once runs 2 and 3 are in:

- **Dual luciferase:** BA eval-v2.0 scored 1.000. The v1.8 runs on Qwen4 had 31 of 51 constructs within 1%. If runs 2 and 3 hold, find the change in `eval-v1.8-rc1..eval-v2.0` responsible and record it. If they don't, the first run was luck.
- **Western blot:** BA scored 0.917 against Claude Code's 0.95 and 0.98 on its two runs that delivered. The cause is still to find. The suspected cause is the lane-alignment problem already listed (hand-typed lane boundaries on the total-protein scan). The planned guard is a check that the cPARP and total-protein lanes line up, with a test.

### Scorer and benchmark design

1. **Ceiling on the method-named public tasks.** The plain sandbox, with the same model and no BenchAnalyst tools, scores 0.99–1.00 on both qPCR tasks, BCA and IC50. Biomni does the same. These tasks name the method in the sheet, so they test execution, not choosing a method, and every system ties on them.
   - **Proposal:** keep them in the figure to show breadth, with the note "method named in the sheet; near ceiling for every system".
   - The differences between systems come from scRNA, flow, ELISA and SEA-AD. A future question-only version of the public tasks would test choosing the method (`reports/Wet lab assay analysis practice.md`).
2. **A Claude Code deliverable outside its run folder.** In `~/Code/cs2680-scratch/public-agent-v18/runs/cc/wb_licor_cparp_lot2/r3`, Claude Code worked in `/tmp/wb` and wrote `ratios.csv` there. Its final message says "I wrote `ratios.csv`", but the run folder has no table, so the run scores 0 under intention-to-treat. Its own table (in the final message, and in `/tmp/wb/ratios.csv`) would have scored close to its other two runs.
   - **Proposal:** keep intention-to-treat. A missing deliverable is a failure for a user too, and the rule applies to every arm. The figure already marks the cell as Claude Code 2/3.
   - For the next Claude Code runs, the runner's prompt should say to write outputs in the working folder. The reused runs are not changed.
3. **Time limits differ on the public tasks.** BenchAnalyst stops itself at 45 minutes (`max_wall_s`, eval-v2.0 `agent.py:429`), and its 3,000 s outer limit only leaves time to write the report. On the non-public tasks, SB and BI are killed at 2,700 s, as in the registered rounds, so the limits match there.
   - On the public tasks, the outer limit is 6,000 s for every arm. BenchAnalyst still stops at 45 minutes, while SB and BI may run 100 minutes. BI's IC50 run took 3,181 s, longer than BenchAnalyst could have.
   - This works against BenchAnalyst. **Proposal:** state it in QWEN4-MATRIX.md and the figure note. Count how many SB/BI public runs pass 2,700 s, and report the result both with and without those runs.
4. **Biomni's sampling settings.** The Biomni runner passes no temperature, top_p or seed, as in rounds 1–2. Biomni therefore samples with its own defaults, while BA and SB use 0.7 / 0.8 with seeds 1001–1003. This matches the registered rounds; it should be stated in QWEN4-MATRIX.md.

## Check-in 2: Sunday 2026-12-06, 04:02–04:20

### Progress and infrastructure

- **Runs scored:** 40 of 324 by 04:16, all on the public tasks. Only 18 runs finished in the 94 minutes after the 7-slot restart. The laptop's load average was 1.3, the GPU server had 7 requests running with 0 waiting and 59% KV cache in use, and the disk has 44 GB free.
- **Cause: the tunnel had collapsed.** The model server answered `/v1/models` in 0.19 s from the cluster login node, while the laptop's uncompressed ssh tunnel took 4–15 s.
  - The tunnel runs through the course VPN's ocproxy. A 168 KB chat request through it did not finish in 50 s (3 KB/s), and a 2.7 MB upload ran at 247 KB/s, then at 44 KB/s.
  - A fresh tunnel opened with ssh compression (`-C`) sent the same 168 KB request in 0.6 s.
  - Agent requests resend the whole conversation as JSON. The plain sandbox's western blot run sent 1.1 M prompt tokens, so 7 concurrent runs are upload-heavy.
- **Fix at 04:12:**
  - `deploy/cluster/tunnel.sh` now opens the tunnel with `ssh -C`, and the tunnel was restarted.
  - `eval/tunnel_watchdog.sh` times `/v1/models` every 60 s and restarts the tunnel after 3 checks in a row that fail or take over 5 s. It logs to `tunnel_watch.log`.
  - Biomni does not retry a dropped connection, so 3 of its runs in flight were set aside as infrastructure failures and re-run, as the rule says.
- **A connection failure scored as a real failure:**
  - **What happened:** SB calcium r1 died with `openai.APIConnectionError` at the restart. The driver's `conn_failed` read only `meta.json` and `report.md`, and the sandbox writes neither when it crashes, so the run was scored 0.
  - **Fixed in the harness:** `eval/qwen4_matrix.py` `conn_failed` now also reads the end of the run's log. The running driver keeps the old rule; the fix applies to manual re-runs and to the next start.
  - **Handled:** the run was set aside by hand and is being re-run alongside the queue. Re-checking every failed run with the new rule finds no other connection failures.
- **Runs kept from 02:28–04:12.** The 18 runs scored in that window are kept, because their outcomes do not depend on the network:
  - **The 3 failures** are SB's 40-turn limit on western blot and gel (`finished: false`, `turns: 40`) and a Biomni error in its own code on multiplex (`TypeError` in `ctrlcheck.py`).
  - **Wall times** in that window are inflated by the slow tunnel, so they are not used for the time-limit count below.

### BenchAnalyst losses and failures (`triage.csv`: 3 rows)

**1. Multiplex (xPONENT 30-plex): BA 0.126 against Claude Code 0.97.** This is a tool design gap: a standards override replaced every analyte's series.

- **Run:** `~/Code/cs2680-scratch/qwen4-matrix/runs/ba/public/multiplex_drlumi/r1`.
- **The export has lost decimal points.** Each analyte has its own standard series: FGF's tops at 3450, IL1B's at 8150 and G-CSF's at 58730. Some levels have lost their decimal point: Standard5 is 215625 for FGF (should be 215.625) and 509375 for IL1B, and Standard6 is 340625 for IL13 (`plate_1_xponent.csv` lines 1048–1064).
- **What BenchAnalyst did:**
  - It noticed the 1000× error and asked about it (no one answered, as in batch mode).
  - It reloaded the plate with one hand-typed `standards` dict, FGF's halving series from 3450, which `multiplex_load` applied to all 30 analytes (trajectory events 21 and 23, recipe op 3).
  - It wrote `cytokines.csv` from that plate.
  - The result: the median ratio to xPONENT is 0.32, and only 12.6% of samples are within 20%.
- **Its first fit was better.** It kept the per-analyte series and only dropped the broken level, and it was never written out.
- **Proposed fix (new version):**
  - `multiplex_load` should check each analyte's expected levels against its own dilution series. A level off by exactly 10^k gets a finding that names the analytes and levels, and an op that rescales only those levels, recorded in the recipe.
  - A `standards` override on an export whose analytes have different series should be refused. The error would name the analytes' different tops and offer a per-analyte dict or `apply_to_all: true`.
  - The loader's summary should show each analyte's top standard, not one `standard_levels` dict, which is what the model misread.
  - Test on this export: concentrations within 20% of xPONENT for most analytes.

**2. Bulk RNA-seq (pasilla): BA 0.659 against Claude Code and Biomni 0.756.** This is mainly a scorer problem (see design item 6); the method choice is defensible.

- **Run:** `.../ba/public/bulkrna_pasilla/r1`.
- **What BenchAnalyst did:** a count filter (min 10), TMM and voom with `type` as a covariate, which found 1,434 genes at FDR 0.1. The others found SB 1,368, BI 1,330 and CC 1,330; the reference is DESeq2's 1,069.
- **By overlap, BenchAnalyst is best.** The Jaccard overlap with the reference NB-GLM gene set is BA 0.758, SB 0.751 and BI 0.744. pasilla itself is down at log2FC −1.86, and BA's fold changes on the genes DESeq2 prints differ from DESeq2's by a median of 0.023.
- **Possible fix (new version):** default to the negative-binomial GLM (DESeq2-like) for raw counts with n ≤ 4 per group, where voom's mean-variance trend is poorly estimated. Report voom as the sensitivity check.

**3. Calcium imaging (Neurofinder): BA recall 0.222 against Claude Code 0.34.** This is a method problem, and the "active %" it reported is circular.

- **Run:** `.../ba/public/calcium_neurofinder/r1`.
- **What BenchAnalyst did:**
  - `calcium_detect_rois` with `method: correlation` found 51 ROIs; 99 cells are annotated, and 22 were matched within 5 px.
  - The `calcium.rois_not_cells` check then flagged 31 of the 51 as "small", and they were removed. At 0.87 µm/px a 12 µm soma is about 110–150 px², so 79 px ROIs are not clearly small.
  - The summary therefore covers 19 ROIs, all reported "active" (100%). Correlation-image detection finds only active cells, so the active fraction is near 100% by construction.
- **Proposed fix (new version):**
  - Detect somata from the mean/max image (blob detection at the given soma diameter), merged with the correlation ROIs, when the question is "find the cells".
  - When ROIs come from activity alone and the summary reports an active fraction, add a finding that the fraction is biased.
  - Base the "small" threshold on the stated soma size (for example, below 0.4× the expected area).
  - Test on this movie: recall against the 99 annotated cells.

### Open items followed up

**Dual luciferase (BA 1.000, against 31 of 51 for v1.8 on Qwen4).** Not a change in the code: the difference is in what the runs used and how far they got.

- **v1.8:** in `~/Code/cs2680-scratch/public-agent-v18/runs/ba_q4/plate_dualluc`, s1001 and s1003 hit the 80-turn limit, and s1001 and s1002 wrote only 21 of 51 constructs. Those runs used `custom_step` read-through code that failed in the sandbox (3 errors each) and spent up to 87 `read_file` calls. The constructs they did write were exact.
- **v2.0 r1:** used the built-in `plate_reporter` tool (10 calls) and `plate_write_table`, and finished all 51, exact, in 44 turns. `plate_reporter` exists in both versions, so this is the model's choice of tool, not a code change.
- **Still open:** whether runs 2 and 3 repeat it.
- **Efficiency fix (new version):** r1 spent 96 of its tool calls on `list_artifacts` to find ids for `write_values_csv`. `list_artifacts` should take a filter (an id prefix or name), or the tool should accept a glob of ids.

**Western blot (BA 0.917, against Claude Code 0.95 and 0.98).** Lanes were misregistered, on both scans.

- **Run:** `.../ba/public/wb_licor_cparp_lot2/r1`.
- **cPARP (800 nm):** BenchAnalyst fitted an 11-lane grid. Samples 1–7 match Claude Code's cPARP values within 1–3% (for example, sample 7: 4714 against 4740). Samples 8 and 9 landed on a "smear" and an "empty" lane, where Claude Code measured strong bands (4903 and 4840).
- **Total protein (REVERT, 700 nm):** this scan is narrower. The lanes "could not be registered automatically" and were mapped with a fixed 31 px offset (report line 10). The result is sample 7's total-protein factor at 0.32 of the mean (normalized 10.2, against about 3.2), and samples 8 and 9 with no total-protein lane.
- **Proposed fix (new version), the lane-alignment guard already listed:**
  - Register the 700 scan to the 800 scan by cross-correlating the lane profiles, not with a fixed offset.
  - Refuse to report when the lanes found differ from the sheet's sample, marker and empty count. A sample beside strong neighbours that reads "no band" should prompt a refit of the grid.
  - Flag any total-protein factor outside 0.5–2× the median as a misregistration, and do not report it as a value.
  - Test on this blot, with the two scans of different width.

**SB and BI public runs that pass 2,700 s.** Two so far, both Biomni: IC50 r1 took 3,181 s and scored 0.994, and multiplex r1 took 4,702 s and failed. The 02:28–04:12 wall times are inflated by the tunnel, so recount on the runs after 04:12.

### Scorer and benchmark design

5. **The western blot scorer is lenient.** Its accuracy is 1 − median relative error over the lanes scored, so missing lanes (BA's samples 8 and 9) and a 203% outlier (sample 7) barely count; BA's 0.917 hides 3 of 9 lanes being wrong or missing.
   - **Proposal:** for the next version of the benchmark, score all 9 lanes, with a missing lane as 100% error, and report the median and the worst lane.
   - Don't change it for this matrix after seeing the results, but state it in the figure note.
6. **The bulk RNA-seq headline penalises a valid method.** "1 − |n − 1069| / 1069" scores how close the number of genes at FDR 0.1 is to DESeq2's. voom, edgeR and DESeq2 are all valid and give different counts, so BA (voom) loses while having the highest overlap with DESeq2's gene set.
   - **Proposal:** for the next version of the benchmark, use the Jaccard overlap with the reference set plus the fold-change agreement, both of which `extra` already holds.
   - For this matrix, keep the registered headline and add the overlap in the figure note.
7. **Connection failures must be told apart from analysis failures** for every arm, from every place a run can report them (fixed in the harness, above).

## Check-in 3: Sunday 2026-12-06, 05:52

### Progress, pace and infrastructure

- **Alive:** the GPU job 29811, the compressed tunnel (38482) and the watchdog (38552). `tunnel_watch.log` shows 4 single slow checks of 5–8 s between 04:15 and 05:10, never 3 in a row, so there was no restart.
- **Runs scored:** 62 of 324. Since the 04:12 fix, 22 runs started and finished in 100 minutes, about 13 per hour.
- **Median wall time per run since the fix:** BA 646 s, SB 300 s, BI 1,507 s. Biomni takes most of the slot time; 3 of its 8 runs since the fix passed 2,700 s.
- **The server is now the limit, not the tunnel.**
  - 7 requests are running with 0 waiting, but the KV cache is 92% full, with 168 preemptions so far and only a 57% prefix-cache hit rate.
  - Biomni's and the sandbox's long contexts fill the cache, and preempted requests must recompute their prompts.
  - At 5 slots the KV cache was 55% full. If a restart is ever needed, 6 slots is probably the most this server can take without preempting.
- **heavy_slots raised from 4 to 5 at 05:55** (no restart). Memory is 78% free and the load average is about 4 on 12 cores. The scRNA phase is bound by the heavy slots.
- **Disk:** 34 GB free, down from 44 GB at 04:02. The matrix's own files are 0.8 GB. The rest is hourly Time Machine local snapshots (5 since 01:40) holding the intermediates that `prune` deleted. macOS frees these when space runs low; check again if free space drops below 15 GB.
- **SB calcium r1, the manual re-run:** finished at 04:30, 808 s, `failed`. It ran without any connection error, so the failure is real and counts 0.

**Projection** (remaining runs × each arm's mean time per phase; phase-a means as measured; scRNA, flow/ELISA and SEA-AD estimated from the registered rounds' run times):

| phase | runs left | slot-hours | ends about |
|---|---|---|---|
| a. public | 64 | 24 | 09:30 |
| b. scRNA (heavy, 5 slots) | 90 | 50 | 19:30–20:00 |
| c. flow + ELISA (light, beside scRNA) | 54 | 17.5 | before scRNA ends |
| d. SEA-AD (heavy) | 54 | 39 | about 01:00 Monday |

**SEA-AD cannot fit before the 22:00 cutoff.** At the current pace the queue reaches it around 20:00, so only a few donors' runs would start before 22:00. This is the plan's "only if time allows" case. Dropping it or extending the run is the user's decision; the queue is unchanged.

### BenchAnalyst losses and failures (`triage.csv` rows 4–5, plus two follow-ups)

**4. Dual luciferase r2: BA 0.784 (40 of 51 constructs) against Biomni 1.0.** A tool bug: the sheet's output check reads a file pattern as a required output.

- **Run:** `.../ba/public/plate_dualluc/r2`. It reached the 80-turn limit.
- **What went wrong:** the sheet says "Write `readthrough.csv` with columns … (…; plate = the file prefix without `luc_` and `_reads.csv`, …)". `outputs_check.required_outputs` (eval-v2.0 `benchanalyst/outputs_check.py:19`) counts every backticked `.csv` within 160 characters after an output verb in the same sentence. So `_reads.csv` became a required output.
- **The cost:** `finish` was refused twice ("the experiment sheet asks for outputs that are missing … `_reads.csv`"), and the run spent its turns there and on 121 `list_artifacts` calls, before writing 40 of 51 constructs. The values it wrote are exact.
- **The same error in v1.8:** s1002 had 4 `finish` errors with `output.missing:_reads.csv`. That explains most of the "31 of 51". Run 1's single `finish` refusal was recovered.
- **Proposed fix (new version):** in `required_outputs`, skip backticked names that start with `_`, `*` or `<`, or that are a suffix of an input file's name (`luc_figure_1a_rep_1_reads.csv` ends with `_reads.csv`). Unit test on this sheet: `{"readthrough.csv": ["plate", "construct", "readthrough_pct"]}`. Together with the `list_artifacts` filter (check-in 2), this should make the dual-luciferase runs finish.

**5. IF translocation r2: BA 0.790 against the sandbox's 0.814 (mean of its two runs).** A scorer problem (design item 8); BA's measurement matches the reference implementation exactly.

- **Run:** `.../ba/public/if_bbbc013_wortmannin/r2`.
- **BA:** Z′ 0.742 in both runs. Its per-well ratios match the reference module exactly (Spearman 1.0, median relative difference 0.0, EC50 within 0.03%).
- **The sandbox:** Z′ 0.796, but its per-well ratios differ from the module's by a median of 30% (Spearman 0.957).
- **Why BA loses:** the headline is closeness to the published Z′ of 0.94, which came from other software (CellProfiler) with another segmentation. A higher Z′ from a noisier measurement scores better.

**Western blot r2: BA 0.866 (not in `triage.csv`).** The best other arm under intention-to-treat is Claude Code at 0.644, but its two delivered runs are 0.95 and 0.98.

- **Run:** `.../ba/public/wb_licor_cparp_lot2/r2`.
- **cPARP is right:** all 9 lanes were found this time (in r1, samples 8–9 were lost), and the cPARP values are within 1–3% of Claude Code's.
- **Total protein is the error:** the total-protein factors differ from the reference by a median of 12%, in both runs.
- **The cause:** the `total_protein` op used `lane_boundaries` typed by the model, a contiguous 22-px grid from 0 to 278 px (`[[0, 28], [28, 50], …, [248, 278]]`, recipe op 7). This was used instead of the lanes `detect_lanes` had just found on the same 700 nm image, so each box takes in the gap between lanes and the edges of the neighbouring lanes.
- This is the hand-typed boundary problem already on the list.
- **Proposed fix (new version):**
  - `total_protein` uses the detected lanes of its own blot by default.
  - Hand-typed `lane_boundaries` are refused when they tile the image edge to edge with no gap, or when they differ from the detected lane edges by more than a quarter of the lane pitch, unless the call gives a reason.
  - A finding is raised when the total-protein factors' CV is above 15% while the stain looks even.

**Multiplex, bulk RNA-seq, calcium r2/r3:** not run yet. The public phase's run 2 has reached multiplex (BA r2 in progress), so these come at the next check-in.

### Time limits after the fix

3 of the 8 Biomni runs started after 04:12 passed 2,700 s: gel r1 (3,169 s, failed), IC50 r2 (4,736 s, scored 0.999) and calcium r1 (5,996 s, hit the 6,000 s limit, failed). No sandbox run passed 2,700 s.

BenchAnalyst stops itself at 45 minutes, so on the public tasks Biomni has more than twice BenchAnalyst's time. With a 45-minute cap for every arm, Biomni's IC50 r2 would have been a timeout.

### Scorer and benchmark design

8. **The IF headline measures agreement with other software's Z′, not correctness.** BA reproduces the reference module's per-well values exactly and scores lower than a sandbox run that is 30% off per well.
   - **Proposal:** for the next version of the benchmark, use the per-well agreement with the reference module (Spearman and median relative difference) and the EC50, which `extra` already holds. Keep Z′ as a secondary value, not the headline.
   - For this matrix, footnote it; the figure already marks IF as the weakest reference.
9. **Wall-clock limits on a shared, saturated server measure the server as much as the system.** With the KV cache 92% full and preemptions, a run's wall time depends on what else is running.
   - The registered rounds' 45-minute rule is kept for comparability.
   - **Proposal:** for future benchmarks, cap turns or tokens instead of wall time (or as well). Record each run's prompt and completion tokens, which the sandbox and BenchAnalyst already log, so speed can be reported apart from infrastructure.
10. **The sheet parser bug (item 4) is also a benchmark lesson.** Sheets written for humans mention file-name patterns in output sentences. Any system that checks its outputs against the sheet needs a test set of real sheets, not only the synthetic ones `outputs_check` was built on.

## Check-in 4: Sunday 2026-12-06, 07:31

### Progress, pace and infrastructure

- **Alive:** the GPU job, the compressed tunnel and the watchdog. The watchdog saw 2 single slow checks (5.2–5.7 s) and made no restart.
- **Runs scored:** 92 of 324, and 30 runs in the 98 minutes since check-in 3 (about 18 per hour, up from 13).
- **Mean wall time per public run since the 04:12 fix:** BA 868 s, SB 1,017 s, BI 2,231 s.
- **Server:** 6 requests running, KV cache 83% full, preemptions 302 (168 at 05:52), prefix-cache hit rate 53%.
- **Disk:** 28.9 GB free (27 GB by `df`), down about 7 GB since 05:52. The matrix's own folder is 0.95 GB. The rest is 16 local Time Machine snapshots holding the temporary files the runs write and delete.
  - The scRNA phase churns far more data: intermediate AnnData files of hundreds of MB per run.
  - macOS frees local snapshots when space runs low, but if free space drops below about 10 GB, a run's write could fail and score 0.
  - Deleting snapshots (`tmutil thinlocalsnapshots`) is the user's decision; asked.
- **A crashed job, scored by hand:**
  - **What happened:** BI western blot r2 reached its 6,000 s limit at 06:40. The driver's `os.killpg` raised `PermissionError` (macOS answers EPERM when the group's only remaining members are zombies), the worker logged an ERROR, and the job was left without a score.
  - **Fixed in the harness:** `eval/qwen4_matrix.py` `attempt()` now treats EPERM as ended. The running driver keeps the old code, so the fix applies to the next start.
  - **Handled:** scored by hand at 07:32 as the driver would have: rc `timeout`, 6,000 s, with the `ratios.csv` it wrote at 06:32. Accuracy 0.784.

**Projection** (remaining runs × the measured public means; other phases estimated):

| phase | runs left | slot-hours | ends about |
|---|---|---|---|
| a. public | 34 | 14 | 09:30 (its Biomni tail later) |
| b. scRNA (5 heavy slots) | 90 | 50 | 19:00–19:30 |
| c. flow + ELISA (the 2 light slots, beside scRNA) | 54 | 17.5 | 18:00–19:00 |
| d. SEA-AD (heavy) | 54 | 39 | not before 22:00 |

The queue starts every task once, for every arm, before any task a second time. So, without any change, the heavy slots freed after about 19:00 should start run 1 for most or all of the 6 donors × 3 arms before 22:00. That is about 13 of the 39 slot-hours, finishing by about 22:50. SEA-AD would then have 1 run per donor and system, unless the user chooses otherwise.

### BenchAnalyst losses and failures (`triage.csv` rows 6–9)

**Run 2 repeats run 1 exactly on three tasks**, so the causes are deterministic tool behaviour and the proposed fixes should hold for every run:
- **Multiplex r2:** 0.1261, the same as r1, with a median ratio of 0.316 to xPONENT. The plate was loaded 5 times, and the one analysed and written (`plate_1e`) again carries one hand-typed 16-level dict with FGF's 3450 top for all 30 analytes.
- **Bulk RNA-seq r2:** 0.6586, the same voom pipeline and 1,434 genes.
- **Calcium r2:** 0.2222, `detect_rois` `method: correlation` again, the same 51 ROIs and 22 matched.

**6. Proteomics r2: BA failed (0) against Biomni 0.969.** The wrong identifier column was written.

- **Run:** `.../ba/public/proteomics_hye/r2`.
- **What went wrong:** the sheet says `protein` is "the group's `Protein IDs` as in the table". `proteins_de.csv` holds gene names (`adhE`, `aceA`, …) in `protein`, so the scorer mapped only 0.9% of the groups to a species and scored the run as failed. Run 1 wrote the Protein IDs (`P0A9Q7`, …) and scored 0.963.
- **The rest of the run was good:** 26 turns, 723 s. Its critic caught a false statement before finishing (the report said no species was shifted, while yeast's median log2FC is +1.05 and E. coli's −1.96), and the report was corrected.
- **Proposed fix (new version):**
  - The proteomics table writer puts the input's identifier column (`Protein IDs` / `Protein.Group`) in `protein` by default, and gene names in their own column.
  - `outputs_check` should also check content where the sheet defines it ("protein = the group's `Protein IDs`"): a sample of the column's values must come from the input column it names.

### Follow-ups

- **Dual luciferase r3:** BA r3 hasn't run yet (SB r3: 1.000). Next check-in.
- **scRNA:** not started yet. The public phase's run 3 is in progress.
- **Time limits:** since check-in 3, the sandbox's western blot r2 (4,987 s) and gel r2 (4,493 s) passed 2,700 s, both failed (rc 1). So did Biomni's calcium r2 (2,438 s, failed) and western blot r2 (6,000 s, timeout). Most runs that pass 45 minutes on the public tasks fail anyway.

### Scorer and benchmark design

11. **Output checks should test content as well as column names.** Proteomics r2 passed `outputs_check` (the columns were right) and still delivered an unusable table. Where the sheet defines a column ("protein = the group's `Protein IDs` as in the table"), a benchmark (and BenchAnalyst's own check) can verify that the values come from that input column.

## Check-in 5: Sunday 2026-12-06, 09:06

### Progress, pace and infrastructure

- **Runs scored:** 122 of 324, 30 in the 95 minutes since check-in 4 (about 19 per hour). The public phase is done except 3 Biomni run-3s in progress (gel, 3-D, calcium).
- **Phases started:** scRNA (BA small intestine r1, SB and BI lung tip r1) and flow (BA HSCT r1 scored).
- **Health:** the GPU job, the tunnel and the watchdog are alive. The watchdog saw single slow checks only (one 10 s timeout at 08:24) and made no restart.
- **Server:** KV cache 51% full, 6 running, preemptions 382.
- **Disk: 16.0 GB free at 09:06, down 12.9 GB in 95 minutes.** Little of it is the matrix: its folder is under 1 GB, and the scRNA run folders are 7–129 MB.
  - Files written since 07:30 include OneDrive's sync database (584 MB, rewritten in place), the session archive (308 MB, rewritten at every commit) and another job's build caches in `~/Code/.daily-inspect` (4.3 GB folder).
  - With 16 hourly local Time Machine snapshots, every rewrite stays on disk for a day.
  - **Guard added:** `eval/disk_guard.sh` (PID 59855, `disk_guard.log`) reads APFS free space every 2 minutes. Below 12 GB it allows at most 2 heavy runs, below 8 GB none, and it restores the cap of 5 at 15 GB. Runs in progress are never touched and snapshots are never deleted.
  - Thinning snapshots is the user's decision; asked at check-in 4, no answer yet.
- **A second EPERM crash, scored by hand:** BI gel r2 reached its 6,000 s limit at 07:41, and the driver's kill raised `PermissionError`, as BI western blot r2 did at 06:40. The running driver still has the old code (fixed in the file for the next start). No orphan process was left: the alive Biomni runs are gel r3, 3-D r3, calcium r3 and scRNA lung tip r1. Scored at 09:10 as a timeout, with no output: 0.

**Public phase, mean accuracy so far** (3 runs each unless shown; intention-to-treat; CC = its existing runs, the same scorer):

| task | BA eval-v2.0 | SB | BI | CC |
|---|---|---|---|---|
| qPCR ddCt (Yuan) | 1.000 | 1.000 | 1.000 | 1.000 |
| qPCR fold change (Livak) | 0.993 | 0.993 | 0.993 | 0.993 |
| IC50 (GDSC2) | 0.999 | 0.979 | 0.995 | 0.999 |
| BCA | 1.000 | 1.000 | 1.000 | 1.000 |
| Dual luciferase | 0.928 | 0.935 | 1.000 | 0.928 |
| Western blot | 0.908 | 0.324 | 0.788 (2 runs) | 0.644 |
| IF translocation | 0.790 | 0.692 | 0.829 | 0.747 |
| Survival | 1.000 | 0.750 | 1.000 | 1.000 |
| Multiplex | 0.378 | 0.404 | 0.000 | 0.971 |
| DNA gel | 0.979 | 0.000 | 0.000 (2 runs) | 0.976 |
| Bulk RNA-seq | 0.659 | 0.476 | 0.801 | 0.756 |
| Proteomics | 0.642 | 0.955 | 0.968 | 0.967 |
| 3-D nuclei | 1.000 | 1.000 | 1.000 (2 runs) | 1.000 |
| Calcium | 0.222 | 0.000 | 0.000 (2 runs) | 0.337 |

### BenchAnalyst losses and failures (`triage.csv` rows 10–14)

**Multiplex r3: BA 0.883.** The loader's defaults work; the override is what breaks.

- **Run:** `.../ba/public/multiplex_drlumi/r3`. It loaded the plate once with no `standards` and no `dilution` argument. The loader took each analyte's own series and each well's dilution factor from the export.
- **Result:** median ratio 1.026 to xPONENT, 66% of samples within 10% and 88% within 20%.
- **This confirms check-in 2's cause.** The 0.126 of r1 and r2 comes from the hand-typed override that applies one series to all analytes (and passes `dilution: 2` over the export's own factors).
- **The remaining gap to Claude Code (0.97)** is the levels with lost decimals, which r3 fitted as given.
- **The proposed fix stands:** detect a ×10^k level per analyte, refuse a one-series override on a per-analyte export, and show each analyte's top standard. Add: refuse a `dilution` argument that would replace per-well dilution factors read from the file, unless the call says why.

**Bulk RNA-seq r3 (0.6586) and calcium r3 (0.2222)** are the same as r1 and r2, with the same pipelines. **IF r3:** 0.790, Z′ 0.742 again; the scorer item (8) applies.

**12. HSCT flow r1: BA 0.934 against Claude Code 0.972.** BenchAnalyst v1.1 scored 0.966–0.970 on this task.

- **Run:** `.../ba/flow/hsct/r1`, 236 s.
- **Per subject** (`baselines/score.py`): gating F1 0.919, 0.919, 0.94…
- **Mac1+ host:** in subjects 05 and 06, BA gives 3.1% and 3.85%; the manual gates give 0.1% and 0.0%. The host compartment is small there, and BA used one Ly65/Mac1 threshold (450, "the deepest valley", from the donor cells) in both parents "for consistency" (report step 4). In host cells with no Mac1+ population, that threshold counts the PE tail.
- **Expert population 0:** F1 0.45–0.50 in those subjects.
- **Proposed fix (new version):**
  - Find the Mac1 split per parent.
  - When a parent's distribution has no valley (unimodal), report that the population is absent or below detection instead of counting the tail above another parent's threshold.
  - Test against v1.1's gates on the same files.
- To be confirmed with r2 and r3.

### Follow-ups

- **Dual luciferase r3:** 1.000 (51 of 51, rc 1). The `_reads.csv` refusal did not stop this run. Runs 1 and 3 finished all 51; run 2 lost its turns to it.
- **Proteomics r3:** 0.963, with Protein IDs in `protein`. Only r2 wrote gene names.
- **Western blot r3:** 0.941, BA's best of the three (0.917, 0.866, 0.941). The total-protein boxes are still the error.
- **scRNA:** no set scored yet. Next check-in.

### Scorer and benchmark design

12. **One public task at ceiling for all, one at zero for most.** All four systems score 1.000 or 0.993 on four tasks (qPCR ×2, BCA, 3-D), confirming item 1. Gel and calcium are 0 for the sandbox and Biomni in every run so far; these failures are deliverables, not near misses. Those rows will show BenchAnalyst's lead over the same-model systems mostly as "finished with a usable table".

## Check-in 6: Sunday 2026-12-06, 10:44

### Progress, pace and infrastructure

- **Runs scored:** 146 of 324, 24 since check-in 5 in 98 minutes. The public phase is complete. scRNA, flow and ELISA are running.
- **Server:** the KV cache is 97% full and preemptions are at 532, so the server is the bound.
- **Mean run times since 09:00:**

  | | BA | SB | BI |
  |---|---|---|---|
  | scRNA | 794 s | 1,159 s | 1,688 s (and timeouts at 2,700 s) |
  | ELISA | 204 s | 122 s | 1,724 s |

- **Health:** the watchdog saw single slow checks only and made no restart.
- **Disk: 34.3 GB free.** macOS purged local snapshots by itself between 09:06 (16.0 GB) and 10:43. The disk guard never had to act, and the user has not answered on thinning snapshots.
- **EPERM crashes, now handled automatically.** Each Biomni run that reaches its time limit crashes the running driver's job on `PermissionError` from `killpg`. There are 6 so far:

  | run | crashed at |
  |---|---|
  | western blot r1 | 04:09 |
  | western blot r2 | 06:40 |
  | gel r2 | 07:41 |
  | gel r3 | 09:52 |
  | calcium r3 | 10:29 |
  | scRNA liver r1 | 10:39 |

  - **Rescue loop:** `eval/rescue_eperm.py` (PID 68464, `rescue.log`) reads runs.log every 2 minutes and scores each lost job as the driver would have: rc `timeout` at the job's limit, with whatever output the run wrote, plus prune and triage. It started at 10:44.
  - **Scored at 10:44:** gel r3 (timeout, 0), calcium r3 (0.131, from the ROIs it wrote), liver r1 (timeout, 0) and western blot r1 (0).
- **Biomni western blot r1 set aside and re-run.** It started at 02:29 and timed out at 04:09, inside the tunnel collapse (fixed at 04:12), so the timeout comes from the infrastructure. Under the rule, it is set aside (`runs/infra_failed_conn/.../r1.timeout_in_tunnel_collapse.*`) and re-run alongside the queue.
- **BA scRNA tonsil r1: an unexplained crash, kept as a failure (conservative).**
  - **What happened:** exit code 120 after 65 s, with an empty log, during `scrna_qc_summary`. Its QC artefacts were written, and the trajectory ends at that call.
  - **Not reproducible:** `scrna_load` and `scrna_qc_summary` called directly from eval-v2.0 on the same data both succeed.
  - **Likely environmental:** Python exits 120 when it cannot flush stdout or stderr at shutdown, which points to I/O, perhaps during the snapshot purge. No other run of any arm exited this way.
  - It counts 0. If it were treated as infrastructure, the re-run would help BenchAnalyst only, so it stays.

**Projection** (remaining runs × measured means; Biomni's scRNA runs taken at 2,200 s with their timeouts):

| phase | runs left | slot-hours | ends about |
|---|---|---|---|
| b. scRNA (5 heavy slots) | 74 | 29 | 16:30 |
| c. flow + ELISA (2 light slots) | 43 | 10 | 15:40 |
| d. SEA-AD (heavy) | 54 | 39 | about 31 slot-hours started by 22:00 |

**SEA-AD outlook, better than at check-in 3:** most donors' run 1 and run 2, and part of run 3, should start before 22:00 and finish by about 22:50.

- Once flow and ELISA end (about 15:40), the 2 light slots fall idle. heavy_slots can go to 7 then (no restart) if memory allows, which would add about 2 slot-hours an hour to SEA-AD.

### scRNA, run 1 so far (ARI vs the authors' cell types)

| set | BA eval-v2.0 r1 | BA v1.8 (round 3, mean of 3) | SB r1 | BI r1 | CC (round 3, mean of 3) |
|---|---|---|---|---|---|
| lung tip organoid | 0.071 | 0.062 | 0.326 | 0 (failed) | 0.587 |
| small intestine fetal | 0.442 | 0.425 | 0.549 | 0 (failed) | 0.320 |
| skin psoriasis | 0.549 | 0.559 | 0.532 | 0 (failed) | 0.589 |
| liver immune | 0.555 | 0.552 | 0 (failed) | 0 (timeout) | 0.515 |
| tonsil | 0 (exit 120) | 0.236 | 0.490 | running | 0.688 |
| kidney cortex | 0.875 | 0.891 | | | 0.906 |
| prostate | 0.531 | 0.448 | | | 0.837 |

- **Versions:** eval-v2.0 reproduces v1.8 on round 3 within ±0.02 on 5 of 6 sets (prostate +0.08). The scRNA code did not change between them.
- **The other systems:** Biomni has not delivered a scRNA table yet (4 failures). The sandbox beats BA on lung tip, small intestine and tonsil, and fails on liver.

**Lung tip (BA 0.071 against CC 0.587) is the authors' granularity, as in round 3.**

- **Run:** `.../ba/scrna/r3_lung_tip_organoid/r1`.
- **BA labelled 15,018 cells "type II pneumocyte".** The authors split them into "epithelial cell of lung" (7,559), "pulmonary alveolar type 2 cell" (5,881), "fetal pre-type II pulmonary alveolar epithelial cell" (2,216) and "cycling pulmonary alveolar type 2 cell" (1,968).
- **1,627 cells are labelled "removed"** (QC), which ARI counts as one more class.
- eval-v1.9-rc1 tried splitting states and lost on other sets (PROTOCOL, 2026-12-05 07:01), so this is the known trade-off, not a new bug.
- **Proposed approach (new version, to test on development sets only):**
  - Split a dominant label only on the conventional axes reference atlases use: cycling (MKI67/TOP2A high, labelled "cycling <type>") and a developmental-stage marker program the cluster's markers support.
  - Give cells removed in QC no label rather than a class of their own, if the scoring convention allows. Check how `confirmatory_stats.score_scrna` treats them before changing anything.

### Follow-ups

- **HSCT flow r2/r3:** not run yet (BA r1 only; SB r1 0.568, BI r1 0.794, CC 0.972).
- **ELISA, first plates:** BA 0.974, 0.957, 0.972 (plates 00–02). SB 0.967, 0.958, 0.958. BI 0.967 (plate 00). CC 0.90 over its 15 runs, with 14 that wrote output.

### Scorer and benchmark design

13. **Timeouts in an infrastructure fault.** A run that times out while the infrastructure is faulty (here, inside the tunnel collapse) should count as an infrastructure failure, like a dropped connection. The harness should record each run's model-request latency (or the tunnel's health) so this can be decided from data rather than from the clock.

## 2026-12-06 14:30: trying to shorten the run (the user asked)

A second driver (`MATRIX_HEAVY_ONLY=1`, `MATRIX_TOTAL`, `MATRIX_HEAVY_FILE`) took the scRNA and SEA-AD runs alongside the main
driver, which brought the in-flight runs from 7 to 11. It did not help. The server is the limit: it generated 164
tokens/s with 11 runs in flight against 179 with 7, the KV cache stood at 95%, and 4 requests were waiting. More runs at
once only add waiting, and with it timeouts that are not the systems' fault. The change was reverted after 5 minutes.
The second driver started only 4 runs (BA, SB and BI lung tip r3 and BA small intestine r3), which ran at the heavier
load. It was stopped once they finished, and the main driver got its cap of 6 back. On one GPU, the remaining time can
only come down by running fewer runs.
