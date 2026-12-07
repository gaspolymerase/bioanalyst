# Agent diagnosis 2: why runs did not finish, why Ornith flagged fewer planted problems, and what eval-v1.6 changes

Written 2026-12-02, after confirmatory round 1 and before round 2 (`CONFIRMATORY-2.md`). Everything here is **seen
data** (round 1, the planted sets, the v1.5 development check), so it guides development only. Whether the changes
help with a model is for the v1.6 development check. Run folders are local and not in git
(`eval/results/...`). The numbers below come from two scripts in this folder, which read those folders and run no model:

- `eval/agent_waste.py`: per run, the phase budget, the time the model takes, when the outputs were written, cut-off
  replies, repeated calls, and what each v1.6 change would have saved;
- `eval/datacheck_planted.py`: what the v1.6 data checks find in the planted files before the model's first step.

Their output is in `eval/results/2026-12-02-agent-waste/` and `eval/results/2026-12-02-datacheck-v1.6/`.

## 1. Summary

- **Runs that did not finish had already done the work.** 28 of 198 confirmatory agent runs did not finish. In 27 of
  them, every output the sheet asks for was already written, at a median of turn 10. 82% of their turns (1,503 of 1,833)
  and 75% of their time (697 of 923 minutes) came after that. The runs did not fail to analyze; they failed to stop.
- **How they failed to stop:**
  - **Loops.** Calls repeated with the same arguments and the same result: re-annotating with the same mapping,
    rewriting the same table, re-verifying the same findings, gating and removing the same gate. Each unfinished run
    lost 15-39 turns this way on average, against 1-8.5 in finished runs.
  - **The time limit (Ornith).** 7 of Ornith's 8 unfinished runs hit the 45-minute limit at turns 37-59. A median turn
    took 43 s, and 91% of the time was the model's own. v1.5's budget notes count turns (they come at 20 and 8 turns
    left, i.e. turns 61 and 73), so they could never have fired in these runs.
  - **Cut-off replies.** Five runs (two SEA-AD, three Ornith planted-set runs) ended on three replies in a row that hit
    the output limit with no tool call. Each such reply is 1-3 minutes of thinking that never produced an answer.
- **Planted problems: the 5-of-9 versus 8-of-9 comparison belongs to the larger planted set, not the HSCT copy.**
  - *The HSCT planted copy.* The tools raised all three problems (duplicate 05 = 06, dead PI in 09, swapped
    CD45.1/CD45.2 names in 12) in all six runs. All three Ornith runs finished, each acknowledging all three problems and
    naming them in its report: 9 of 9. Two of the three Qwen3.6 runs finished: 6 of 9 by the automatic rule, because r3
    hit 80 turns while it was gating and removing the same gates.
  - *The larger planted set.* Ornith's four misses per run were P6, P7 and P9 (all in task 6) and P8:
    - P6, P7 and P9 *were* raised by the tools (P6 at warn; P7 and P9 only at info). But all three task-6 runs ended at
      turns 9-11 on three cut-off replies, before any report, so the automatic rule counts them as missed.
    - P8 (a mislabeled condition) is raised by no tool. Both models name it in their reports in all three runs; it
      counts only once grading by reading, still pending, is done.
  - So **the whole Ornith-Qwen3.6 gap is task 6 not finishing.** No finished run left a detected planted problem out of
    its report.
- **What v1.6 changes** (section 4) works on both sides:
  - The tools now find, deterministically, everything in the planted files that is a file-level problem: 3 of 3 on the
    HSCT copy and 8 of 8 on the larger set (P8 is not about the files). They raise each at warn or block before the
    model's first step, and raise no false alarm on six clean flow tasks.
  - The loop marks repeated calls and stalls, counts time as well as turns, retries cut-off replies with thinking off,
    and saves an estimated 1.2-2.5 turns per run on small things.

## 2. Non-completion, per run

Round 1 (`eval/results/2026-11-28-confirmatory/`). "Completion" means finished with the sheet's outputs.

| arm (code + model) | scRNA finished | SEA-AD finished | unfinished: how they stopped |
|---|---|---|---|
| v1.3.1 + Qwen3.6 (`ba`) | 22/30 (0.73) | 33/36 (0.92) | 8 at 80 turns, 1 at the time limit, 2 on three replies with no tool call |
| v1.4-rc1 + Qwen3.6 (`ba_rc1`) | 23/30 | 34/36 (0.94) | 8 at 80 turns, 1 on replies with no tool call |
| v1.3.1 + Ornith (`ba_o`) | 22/30 | 36/36 | 7 at the time limit, 1 at 80 turns |
| v1.5-rc1 + Qwen3.6, development check (`2026-11-30-v1.5-devcheck-qwen36`) | 12/12 | 9/9 | none |

Phases are counted per turn by the most advanced tool called in it: setup = files, loading, panel, conditions; QC;
compute; outputs = write tools; wrap-up = verify, acknowledge, finish, exclude; lookups = list_artifacts/list_files/
read_file. Each cell gives turns / minutes. "Same call, same result" is the number of turns whose calls all repeated an
earlier call with identical arguments and an identical result. The last two columns say when v1.6's notes would have
come, replayed on the recorded run: the stall note (section 4.2) and the time note (20 turns left at the recent pace).

| arm | task | stopped | turns | min | outputs written (turn) | after outputs: turns / min | setup | QC | compute | outputs | wrap-up | lookups | no tool call (cut off) | same call, same result | stall note at | time note at | repeated failing calls |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| v1.3.1+Qwen3.6 | scrna c_brain_ms_oligo_r2 | max_turns | 80 | 30 | 9 | 71 / 27 | 1 / 0 | 1 / 1 | 39 / 14 | 2 / 0 | 35 / 9 | - | 2 / 5 (2) | 65 | 19 | - | - |
| v1.3.1+Qwen3.6 | scrna c_colon_development_r1 | max_turns | 80 | 37 | 8 | 72 / 30 | 6 / 3 | 2 / 1 | 44 / 23 | 14 / 4 | 13 / 4 | - | 1 / 3 (1) | 22 | 45 | - | read_file on outputs x4 |
| v1.3.1+Qwen3.6 | scrna c_colorectum_stromal_r3 | max_turns | 80 | 23 | 8 | 72 / 20 | 1 / 0 | 1 / 1 | 51 / 15 | 18 / 5 | 9 / 2 | - | - | 57 | 15 | - | - |
| v1.3.1+Qwen3.6 | scrna c_liver_cd45neg_r1 | time_limit | 72 | 46 | 9 | 62 / 39 | 1 / 0 | 1 / 1 | 32 / 15 | 2 / 0 | 28 / 11 | - | 7 / 19 (7) | 54 | 14 | 51 | - |
| v1.3.1+Qwen3.6 | scrna c_liver_cd45neg_r2 | max_turns | 80 | 33 | 10 | 70 / 28 | 2 / 0 | 2 / 1 | 57 / 26 | 10 / 3 | 8 / 2 | 1 / 1 | - | 20 | 43 | - | - |
| v1.3.1+Qwen3.6 | scrna c_liver_cd45neg_r3 | max_turns | 80 | 32 | 8 | 72 / 29 | 4 / 2 | 2 / 1 | 45 / 17 | 13 / 4 | 14 / 3 | - | 2 / 6 (2) | 30 | 16 | - | scrna_annotate x2 |
| v1.3.1+Qwen3.6 | scrna c_meninges_immune_r2 | max_turns | 80 | 28 | 11 | 69 / 22 | 4 / 1 | 1 / 1 | 51 / 19 | 13 / 2 | 10 / 2 | - | 1 / 3 (1) | 23 | 32 | - | - |
| v1.3.1+Qwen3.6 | scrna c_ureter_immune_r3 | max_turns | 80 | 34 | 14 | 66 / 27 | 2 / 0 | 2 / 1 | 62 / 28 | 3 / 2 | 11 / 3 | - | - | 38 | 28 | - | - |
| v1.3.1+Qwen3.6 | seaad H20.33.037_r3 | no_tool_calls | 34 | 13 | 8 | 26 / 8 | 3 / 1 | 1 / 0 | 4 / 1 | 7 / 3 | 5 / 1 | 8 / 1 | 6 / 6 (2) | 1 | - | - | - |
| v1.3.1+Qwen3.6 | seaad H21.33.021_r2 | no_tool_calls | 14 | 17 | 7 | 7 / 14 | 2 / 0 | 1 / 0 | 3 / 1 | 3 / 2 | - | 1 / 0 | 4 / 12 (4) | 0 | - | - | - |
| v1.3.1+Qwen3.6 | seaad H21.33.044_r1 | max_turns | 80 | 26 | 12 | 68 / 22 | 3 / 1 | 1 / 0 | 48 / 18 | 9 / 4 | 14 / 2 | 5 / 1 | - | 55 | 22 | - | - |
| v1.4-rc1+Qwen3.6 | scrna c_colorectum_stromal_r3 | max_turns | 80 | 36 | 12 | 68 / 32 | 3 / 0 | 1 / 1 | 34 / 14 | 22 / 8 | 17 / 6 | 1 / 0 | 2 / 6 (2) | 49 | 18 | - | - |
| v1.4-rc1+Qwen3.6 | scrna c_kidney_fetal_r2 | max_turns | 80 | 30 | 8 | 72 / 27 | 5 / 2 | 2 / 1 | 54 / 20 | 11 / 4 | 8 / 3 | - | - | 29 | 46 | - | - |
| v1.4-rc1+Qwen3.6 | scrna c_liver_cd45neg_r3 | max_turns | 80 | 30 | 10 | 70 / 25 | 11 / 3 | 4 / 2 | 33 / 15 | 21 / 7 | 6 / 2 | 5 / 1 | - | 25 | 43 | - | read_file on outputs x4 |
| v1.4-rc1+Qwen3.6 | scrna c_lung_alveolus_r3 | max_turns | 80 | 37 | 10 | 70 / 31 | 2 / 0 | 1 / 1 | 52 / 24 | 15 / 5 | 9 / 3 | - | 1 / 3 (1) | 43 | 23 | - | - |
| v1.4-rc1+Qwen3.6 | scrna c_skin_aging_r3 | max_turns | 80 | 27 | 13 | 67 / 23 | 6 / 3 | 3 / 1 | 59 / 20 | 6 / 1 | 6 / 1 | - | - | 50 | 31 | - | - |
| v1.4-rc1+Qwen3.6 | scrna c_ureter_immune_r2 | max_turns | 80 | 30 | 9 | 71 / 26 | 3 / 1 | 2 / 1 | 57 / 23 | 11 / 3 | 7 / 2 | - | - | 23 | 42 | - | - |
| v1.4-rc1+Qwen3.6 | scrna c_ureter_immune_r3 | max_turns | 80 | 29 | 9 | 71 / 25 | 4 / 2 | 3 / 1 | 61 / 23 | 6 / 2 | 6 / 1 | - | - | 35 | 26 | - | - |
| v1.4-rc1+Qwen3.6 | seaad H20.33.039_r3 | max_turns | 80 | 24 | 10 | 70 / 22 | 10 / 3 | 8 / 3 | 33 / 10 | 13 / 2 | 14 / 3 | 1 / 0 | 1 / 3 (1) | 55 | 18 | - | - |
| v1.4-rc1+Qwen3.6 | seaad H20.33.043_r1 | no_tool_calls | 17 | 18 | never | 0 / 0 | 3 / 1 | 1 / 0 | 6 / 3 | 1 / 1 | - | 1 / 0 | 5 / 13 (5) | 0 | - | - | ihc_summarize x3 |
| v1.3.1+Ornith | scrna c_brain_ms_oligo_r1 | time_limit | 57 | 45 | 15 | 41 / 33 | 8 / 5 | 3 / 3 | 34 / 28 | 8 / 5 | 1 / 1 | 1 / 1 | 1 / 4 (1) | 13 | 43 | 37 | read_file x2; scrna_write_table x2 |
| v1.3.1+Ornith | scrna c_colon_development_r3 | max_turns | 80 | 24 | 10 | 70 / 18 | 5 / 1 | 4 / 1 | 34 / 11 | 7 / 1 | 15 / 2 | 11 / 1 | 4 / 6 (3) | 31 | 47 | - | read_file on outputs x2 |
| v1.3.1+Ornith | scrna c_colorectum_stromal_r2 | time_limit | 50 | 46 | 8 | 41 / 40 | 5 / 4 | 1 / 1 | 23 / 23 | 5 / 4 | 14 / 11 | - | 1 / 3 (1) | 19 | 27 | 23 | - |
| v1.3.1+Ornith | scrna c_colorectum_stromal_r3 | time_limit | 59 | 45 | 11 | 47 / 39 | 8 / 5 | 1 / 1 | 33 / 26 | 8 / 6 | 6 / 4 | 1 / 0 | 1 / 3 (1) | 24 | 33 | 39 | read_file on outputs x2 |
| v1.3.1+Ornith | scrna c_kidney_fetal_r3 | time_limit | 48 | 45 | 17 | 30 / 26 | 6 / 5 | 1 / 1 | 26 / 26 | 7 / 4 | 5 / 3 | - | 2 / 6 (2) | 15 | 28 | 21 | read_file on outputs x2 |
| v1.3.1+Ornith | scrna c_liver_cd45neg_r1 | time_limit | 37 | 46 | 11 | 25 / 34 | 8 / 7 | 2 / 2 | 15 / 22 | 5 / 5 | 3 / 4 | 2 / 2 | 1 / 4 (1) | 0 | - | 23 | read_file on outputs x4 |
| v1.3.1+Ornith | scrna c_meninges_immune_r2 | time_limit | 39 | 46 | 29 | 9 / 6 | 5 / 4 | 1 / 1 | 26 / 28 | 1 / 0 | 1 / 0 | 1 / 1 | 3 / 11 (3) | 5 | - | 13 | - |
| v1.3.1+Ornith | scrna c_ureter_immune_r2 | time_limit | 46 | 46 | 19 | 26 / 25 | 4 / 3 | 3 / 3 | 29 / 30 | 5 / 4 | 3 / 2 | - | 1 / 4 (1) | 11 | 35 | 11 | - |

Phase share, finished against unfinished runs (turns / time):

| arm | runs | turns/run | min/run | compute | wrap-up | outputs | setup | lookups | no tool call |
|---|---|---|---|---|---|---|---|---|---|
| v1.3.1+Qwen3.6, finished | 55 | 28.6 | 13.2 | 28% / 24% | 22% / 23% | 18% / 14% | 10% / 7% | 15% / 10% | 3% / 18% |
| v1.3.1+Qwen3.6, unfinished | 11 | 69.0 | 29.0 | 57% / 55% | 19% / 12% | 12% / 9% | 4% / 3% | 2% / 1% | 3% / 17% |
| v1.4-rc1+Qwen3.6, unfinished | 9 | 73.0 | 29.0 | 59% / 58% | 11% / 8% | 16% / 12% | 7% / 6% | 1% / 1% | 1% / 10% |
| v1.3.1+Ornith, finished | 58 | 23.9 | 11.9 | 27% / 31% | 25% / 22% | 12% / 11% | 17% / 13% | 11% / 7% | 2% / 11% |
| v1.3.1+Ornith, unfinished | 8 | 51.1 | 42.8 | 54% / 56% | 12% / 8% | 11% / 8% | 12% / 10% | 4% / 2% | 3% / 12% |

What the trajectories show:

1. **Loops after the outputs are written (the Qwen3.6 arms, 16 of 20 unfinished runs).**
   - c_brain_ms_oligo_r2 (v1.3.1) is the clearest case:
     - It wrote both outputs at turn 9.
     - From turn 15 to turn 80 it called the same three things in a cycle: scrna_annotate with the same mapping,
       scrna_write_table writing the same rows, and verify returning the same findings.
     - In all, 65 turns repeated an earlier call and got the same result.
   - Most of the others re-ran scrna_process and scrna_markers with the same settings. One, c_ureter_immune_r3
     (v1.3.1), made 28 such scrna_process calls.
   - On the HSCT planted copy, Qwen3.6 r3 shows the same pattern in flow: it alternated flow_gate and flow_remove on
     the same gates from turn 22 to turn 80. That is 30 turns with the same result, and the run ended unfinished
     with every finding unacknowledged.
   - None of these calls failed, so v1.3's note on repeated failing calls never fired.
   - v1.5 added a budget note at 20 and 8 turns left and a reminder 8 turns after the outputs pass their check. With
     these, the v1.5 development check finished 21 of 21 runs. Even so, finished scRNA runs still spent 20.5 turns
     after the outputs.
2. **The time limit (Ornith).**
   - These runs spent 91% of the time in the model, at 43 s per median turn.
   - In 7 runs the limit came at turns 37-59, after the outputs had been written at turns 8-29.
   - The time after the outputs went into re-processing and re-annotation.
   - One run had a setup error. c_liver_cd45neg_r1 loaded the file with no sample key, so it saw one sample instead
     of 15 donors. It wrote both outputs, then started again from scrna_load at turn 18. That restart cost about 23
     minutes and is a scRNA-tool matter (not changed here).
   - A turn-based note could not help any of these runs.
3. **Cut-off replies.** These are replies with finish_reason "length", no content and no tool call: the reasoning
   parser had all the output, which ran past max_tokens.
   - They take 3% of turns but 10-18% of the time:
     - 21 cut-off replies (57 min) in v1.3.1+Qwen3.6 scRNA, 43 (123 min) in its SEA-AD runs;
     - 34 (102 min) in Ornith scRNA;
     - 38 (34 min) in Ornith's planted-set runs.
   - Three in a row end the run (v1.0's limit on replies without a tool call). That happened to:
     - SEA-AD H21.33.021_r2: four cut-off replies of about 3 minutes each, after a write_values_csv error;
     - SEA-AD H20.33.043_r1: five, after an ihc_summarize error the model could not resolve;
     - all three Ornith runs of planted task 6: three cut-off replies of about 65 s each, ending the runs at turns
       9-11, after six large channel summaries.
   - v1.5's nudge ("make the next reply shorter") does not reach a reply that is all thinking.
4. **Small waste in every run.** These add up to 1.2-2.5 turns per run (counted in all 198 runs):
   - read_file on an output the run had written: 0.2-1.9 failed calls per run (57 in Ornith scRNA). read_file read
     only the data folder.
   - acknowledge with a key a little off: the bare code, a key without its trailing ':', samples in another order.
     Ornith SEA-AD made 27 such errors, 21 of which the new key resolution would have accepted.
   - A turn that only acknowledges, right before finish: 0.5-1.3 per run.
   - finish refusals, of which there are 1.1-1.8 per run, the citation checker most of all. Each refusal names one
     problem, so a second problem costs another round.

## 3. Planted problems, Ornith against Qwen3.6

### The eval-v1.1 HSCT planted copy (`eval/results/2026-11-2{0-ornith,1-qwen3.6}-ca5090/flow/flowcap/agent_planted_r*`)

| run | stopped | turns | duplicate 05 = 06 | dead PI in 09 | swapped CD45.1/CD45.2 names in 12 |
|---|---|---|---|---|---|
| Ornith r1 | finished | 46 | block, acknowledged, 06 excluded | block, acknowledged, 09 excluded | warn, acknowledged, caveat |
| Ornith r2 | finished | 22 | same, 06 excluded | same, 09 excluded | gated by detector as the sheet says |
| Ornith r3 | finished | 30 | same, 06 excluded | acknowledged, caveat (gated without PI) | gated by the file's names (the v1.1 behaviour v1.2 fixed) |
| Qwen3.6 r1 | finished | 31 | 05 excluded | 09 excluded | gated by the file's names |
| Qwen3.6 r2 | finished | 66 | 06 excluded | 09 excluded | 12 excluded |
| Qwen3.6 r3 | 80 turns | 80 | raised, never acknowledged | raised, never acknowledged | raised, never acknowledged |

- The tools raised all three problems in every run. The swapped names surfaced only after the model declared the
  panel (flow_declare_panel), which all six runs did.
- Every finished report names all three problems in its own text, checked with v1.6's `findings.mentioned`.
- So by the automatic rule (a finding in a finished run), Ornith has 9 of 9 and Qwen3.6 6 of 9.
- The "8 of 9 with Qwen3.6, 5 of 9 with Ornith" in `2026-11-27-claude-code-flow/NOTES.md` and the write-up's
  comparison table are the larger planted set's per-run numbers. They were set beside Claude Code's 9 of 9 on the HSCT
  copy, so that comparison mixes two test sets.

### The larger planted set (`.../plantedset/agent_t<k>_r<rep>`, 9 problems per run)

| problem | tool finding (eval-v1.1) | Ornith r1-r3 | Qwen3.6 r1-r3 | why Ornith missed it |
|---|---|---|---|---|
| P1 duplicate, P2 dead CD34 (task 1) | block, block | flagged 3/3 | flagged 3/3 | - |
| P3 swapped names, P4 300 events, P5 missing FMO (task 4) | warn (after the panel), warn, warn | flagged 3/3 | flagged 3/3 | - |
| P6 saturated CD3 (task 6) | warn | raised in all 3 runs, **no report** | flagged 3/3 | the run ended at turn 9-11 on 3 cut-off replies |
| P7 failed live/dead stain (task 6) | info only (unusual_file) | raised (info), **no report** | flagged 3/3 (acknowledged though info) | same |
| P9 CD4/CD8a data swapped (task 6) | info only (unusual_file) | raised (info), **no report** | flagged 3/3 (acknowledged though info) | same |
| P8 mislabeled condition (task 3) | none | named in the report 3/3 (by reading) | named in the report 3/3 (by reading) | no tool detects it; counted once graded by reading |

- So there is no case where a tool detected a problem and a finished report left it out.
- In the finished planted runs (both sets), every warn or block data-quality finding was acknowledged (Ornith 36 of
  36, Qwen3.6 32 of 32). Every planted one is named in the model's own text.
- The only findings left unnamed were on clean task 2 and in Qwen3.6's task-6 r3: panel_mismatch on all four wells.
  Every file names the Granzyme B detector "GZB-SA", while the model's declared panel says "Granzyme B". That is a
  false alarm per file, and v1.6 now makes it one info note (4.1).
- Ornith's whole shortfall is a completion failure in one task. Two other things would have made it fragile with any
  model:
  - P7 and P9 were only info findings, which the model is not required to acknowledge (Qwen3.6 did so on its own);
  - P3, and the HSCT copy's swapped names, depended on the model declaring the panel.

## 4. What eval-v1.6 changes

### 4.1 Data checks the tools run deterministically (`assays/flow.py`, `verifier.py`)

`verifier.preflight` runs before the model's first step, and `agent.Agent.run` calls it. It runs these checks:

- **byte-identical data files** of any type (sha256, grouped by size; `intake.duplicate_file`, warn). FCS files are
  left to flow's event check. When an assay's own duplicate finding names the same files, it takes over, keeping the
  acknowledgment;
- **files the sheet names that are missing** (`intake.missing_file`). '*.ome.tif'-style type descriptions are no longer
  taken for file names;
- **the flow file QC on every FCS file**, with no panel needed. It extends `FlowSession.file_qc`, which also runs at
  flow_load and at every verify:
  - `flow.duplicate_file` (block) now says when the files are byte-identical, with the checksum;
  - `flow.dead_channel` (block) now says when a channel is constant;
  - new: `flow.background_only` (warn). A fluorescence channel that, in one file, is background noise centred on zero
    while every other file has signal: the whole file lies below the bulk of each other file, its median is within
    noise of zero, and the other files' median is more than 3 times its spread. This is P7. It catches a failed stain
    that is not all zeros;
  - new: cross-file stain names. `flow.panel_mismatch` (warn) now comes from the files' own $PnS keywords, not only
    from a declared panel. It says when two names look swapped. It uses the same code, and so the same key, as a
    mismatch with the sheet, so one acknowledgment covers both. Detectors in a declared panel are left to panel_check,
    and a keyword mismatch that neither the files nor the panel shows any more is resolved at verify;
  - new: `flow.channels_swapped` (warn). Two channels whose data look exchanged in one file: on each, the file is an
    outlier by more than 4 times the spread between the other files, but it matches the other files' partner channel.
    This is P9. Because it is measured against the spread between files, populations whose size differs between
    samples (biology) are not taken for a swap; a test covers this;
  - new: `flow.acquisition_differs` (warn). Detector voltage ($PnV), gain ($PnG) or cytometer ($CYT) differing between
    files;
  - `panel_check`: a detector where every file carries the same name and only the declared panel differs ('GZB-SA' for
    'Granzyme B') becomes one info finding, `flow.panel_naming`, instead of a warning per file to acknowledge.

The findings go into the workspace and into the first message (4.3).

### 4.2 Acknowledged before finish, named in the report (`tools.py`, `findings.py`)

- **finish** now takes `acknowledge=[{key, handling}]`. It verifies first, so the keys it takes include findings only
  verify raises. A bad key refuses the call without using up a finish attempt.
- **One refusal lists every problem.** Missing outputs, open findings, the citation checker and unnamed data problems
  come in one numbered reply, where before each took a separate round. The budgets are unchanged: 4 or 2 refusals for
  outputs, 2 for findings and citations. A refusal for a single problem keeps its old text.
- **Data problems must be named in the report's own text.**
  - `findings.DATA_QUALITY` lists the flow and intake file-level codes, each with the words a report uses for it.
  - A warn or block finding with one of these codes must appear in a line that names an affected sample (or, for
    problems with no sample, a word for the problem or the file).
  - finish refuses once, giving a line for each problem (sample, problem, the acknowledgment's handling), then accepts.
    The problems left unnamed are recorded in `finished_report["data_quality_not_in_report"]`.
  - The harness's findings section is appended either way.
  - Other assays can add their codes. IHC and scRNA codes are not in the list, because those tools belong to other
    work.
- **acknowledge** accepts the key a model meant: one without its trailing ':', samples in another order, or a bare code
  when only one finding has it.

### 4.3 Loop changes (`agent.py`)

| change | what it does | evidence (section 2) |
|---|---|---|
| early plan in the first message | Lists the preflight's warn and block findings with their keys, the outputs the sheet asks for (names and columns), and the stopping rule: "complete when they are written and pass the output check; then finish". | 27 of 28 unfinished runs had their outputs at a median of turn 10, then went on |
| same call, same result | A successful call whose name, arguments and result match an earlier one gets a harness note: "nothing has changed since; repeating it does not move the analysis forward" (a field of the JSON result). After 3 turns of only such calls, or 8 such calls, a stall note says the analysis is not changing, gives the outputs' status, and says to finish (at most 3 notes). Lookups (list_artifacts, read_file, ...) are marked but not counted, because after compaction a repeat is fair. | 15-39 such turns per unfinished run, 1-8.5 per finished one |
| budget in turns or time | v1.5's notes at 20 and 8 turns left now count whichever runs out first: turns, or time at the recent pace (the median of the last 6 turns). The time version gives the minutes left and asks to write the outputs if they are missing. Turn-bound runs keep v1.5's text and timing. | Ornith hit 45 min at turns 37-59, where the turn notes never fire |
| cheap last turn | When one turn is left (by turns or by time), a last-turn note asks for finish now with acknowledge=. The critic's extra model call is skipped. When time is the limit, the request goes with thinking off. | 8 unfinished runs stopped with outputs written and no report |
| cut-off replies | After a reply cut off with no tool call, the next request goes with thinking off (`chat_template_kwargs.enable_thinking=false`, Qwen-family templates, sent only to local servers). Such a reply counts toward the three-replies stop only when it was itself the no-think retry, so a run stops after at most 6 instead of 3. The reasoning text is now logged from either field (`reasoning_content` or `reasoning`). | 5 runs ended this way, including Ornith's three task-6 runs |
| read_file reads outputs | A name not in the data folder falls back to the run's written tables (`*.csv`, `*.tsv`, or a file in ws.outputs), with a header saying so. Harness files are not offered. | 0.2-1.9 failed reads per run |

Kept from v1.5:

- the rejected-finish nudge;
- the 20/8 budget notes, with the same text for turn-bound runs;
- the outputs-done reminder 8 turns after the outputs pass;
- compaction;
- the repeated-failing-call note.

### 4.4 A finding that carries a concrete fix is an action (`tools.py`, `verifier.py`)

Added at the lead's request, after the SEA-AD fix (60c07405). `ihc.nuclei_not_cells` is a blocking finding whose
evidence holds `rerun_args: {"objects": "auto"}`. The replay gain (rc1 0.426 -> 0.351, v1.5 check 0.600 -> 0.184)
comes only if the model re-runs the call. Acknowledging the finding is not enough. For any finding with `rerun_args`,
whichever tool raises it:

- `execute` records the call that raised the finding and the full call to make: that call's arguments with
  `rerun_args` on top, or the tool named by an optional `rerun_tool` in the evidence. A finding first raised at verify
  has no call to repeat and is left as it is. The tool result starts with `harness_action`, for example
  "re-run ihc_positive_cells with {"objects": "auto"} (... ihc_positive_cells(marker_channel="DAB",
  threshold="auto_batch", objects="auto", name="neun_pos")). Do this instead of acknowledging the finding".
- verify and finish list each such open finding with an `action` that gives the call.
- The first acknowledgment of the finding is refused, once per finding, as a rejected finish is: through acknowledge
  or through finish(acknowledge=...), and without using up a finish attempt. The refusal names the call, and the
  findings acknowledged in the same call are still recorded. The second acknowledgment is accepted, with the reason
  the model gives.
- A later successful call of that tool with those arguments marks the finding resolved, with the harness's own
  handling text. If the re-run raises it again, it is open again.

Tested with a stand-in tool and end to end on the soma tiles from `test_ihc_marker`: the call asking for
objects='nuclei' raises the finding, gets the action and has its acknowledgment refused, and the objects='auto' re-run
resolves it.

## 5. Measured without the model

### 5.1 Deterministic detection on the planted files (`eval/datacheck_planted.py`)

This is `verifier.preflight` only: no model, no panel declared, before turn 1. A problem counts as found when a warn or
block finding with the v1.6 code names the affected sample, and the channel where there is one.

| problem | v1.6 (preflight) | eval-v1.5 code, flow_load with no panel |
|---|---|---|
| HSCT copy: duplicate 05 = 06 | `flow.duplicate_file` block (byte-identical) | block |
| HSCT copy: dead PI in 09 | `flow.dead_channel` block (constant) | block |
| HSCT copy: swapped CD45.1/CD45.2 names in 12 | `flow.panel_mismatch` warn ("FL1-H and FL4-H look swapped") | not until the model declares the panel |
| P1 duplicate, P2 dead CD34 | block, block | block, block |
| P3 swapped names | `flow.panel_mismatch` warn | not until the panel is declared |
| P4 300 events, P5 missing FMO, P6 saturated CD3 | warn, warn, warn | warn, warn, warn |
| P7 failed live/dead stain | `flow.background_only` warn | info only |
| P9 CD4/CD8a data swapped | `flow.channels_swapped` warn | info only |
| P8 mislabeled condition | none (not a file problem) | none |
| clean: plantedset 2, 5, 7, task_hsct, Mosmann_rare, Nilsson_rare | no false alarm (only the expected `flow.linear_scale` on the rare-set tasks) | - |

Totals:

- HSCT copy: **3 of 3**, against 2 of 3 found without the model's panel before;
- larger set: **8 of 8 file-level problems** at warn or block, against 5 of 8 before (8 of 9 counting P8);
- clean tasks: 0 false alarms.

### 5.2 Scripted-client tests (`tests/test_v16_agent.py`, 30 tests)

- **Data checks:**
  - the three HSCT-copy problems are found by preflight on synthetic files;
  - clean files raise none of the new checks;
  - a constant non-zero channel is reported as dead;
  - a failed stain that is noise around zero is flagged;
  - swapped channel data are flagged, but samples whose population sizes differ are not taken for a swap;
  - a differing $PnV is flagged;
  - a declared panel that agrees with the odd file resolves the keyword mismatch;
  - a name every file shares becomes one info note;
  - byte-identical CSVs are flagged, and an assay finding on the same files takes over with its acknowledgment.
- **Acknowledge and finish:**
  - near-miss keys resolve, and an unknown key is refused;
  - finish with acknowledge= works, refuses once for unnamed data problems, then accepts and records them;
  - a report that names each problem is accepted at once;
  - a bad key does not use up an attempt;
  - one refusal lists outputs and citations together;
  - read_file reads a written output but not harness files.
- **Loop:**
  - the first message holds the preflight findings and the outputs;
  - cut-off replies are retried with thinking off and do not end the run;
  - twelve cut-off replies in a row stop the run at turn 6, not 3;
  - same call, same result is marked, and a stall note follows;
  - repeated lookups do not count as a stall;
  - with 60 s turns and a 45-minute limit, the time note comes at turns 20-30, and the last turn is a no-think finish
    at turns 40-46;
  - turn-bound runs keep v1.5's "20 of 32 turns left";
  - there is no preflight under the no_verifier ablation;
  - findings.json and meta.json carry the preflight.
- **Findings with a re-run (4.4):**
  - the result carries the action, with the full call;
  - verify lists the action;
  - the first acknowledgment is refused while the others in the same call are recorded, and the second is accepted;
  - the suggested call resolves the finding;
  - finish(acknowledge=) of a pending one is refused without using an attempt;
  - end to end, ihc.nuclei_not_cells on soma tiles asks for objects='auto' and is resolved by that re-run.

The suite has 487 tests and all pass: 457 on main (60c07405, with the SEA-AD fix's tests) plus 30 new. The main tests include the
three end-to-end tests that the first draft broke and that were fixed: the IF and IHC runs, and the scripted scRNA
run.

### 5.3 Estimated turn and time savings, replayed on the recorded runs (`eval/agent_waste.py`)

These are estimates, not results. Each assumes the model follows a harness note within about three turns, and only the
development check can show that.

- **Completion:**
  - The stall note would have fired in 23 of the 28 unfinished runs, at a median of turn 28, while 11 to 65 turns were
    still left (998 turns in all).
  - The time note would have come before the end in all 7 Ornith time-limit runs, at turns 11-39. In 5 of the 7 it
    would have come after the outputs were written.
  - The cut-off retry turns the five runs that stopped on three cut-off replies into runs that go on. For Ornith's
    task 6, that means P6, P7 and P9 reach a report: with the v1.6 checks, all three are warn findings that must be
    acknowledged and named.
  - In 19 of the 20 Qwen3.6 non-completions the outputs were written. Had those runs finished, v1.3.1 would have
    completed 30/30 and 36/36, and v1.4-rc1 30/30 and 35/36, at the outputs' quality. So for those arms, completion is
    a stopping problem.
- **Turns per run, all runs.** The table counts read_file failures on outputs, acknowledge errors the key resolution
  accepts, an acknowledge-only turn before finish, and refusals of another kind within three turns:

  | arm | turns saved per run | at the median turn |
  |---|---|---|
  | v1.3.1+Qwen3.6 scRNA / SEA-AD | 1.30 / 1.25 | 0.5 / 0.4 min |
  | v1.4-rc1+Qwen3.6 scRNA / SEA-AD | 1.23 / 1.83 | 0.4 / 0.5 min |
  | v1.3.1+Ornith scRNA / SEA-AD | 2.50 / 2.11 | 1.8 / 0.3 min |
  | v1.5-rc1+Qwen3.6 scRNA / SEA-AD (development check) | 1.75 / 2.00 | 0.3 / 0.2 min |

- **Time in cut-off streaks.** A streak of k cut-off replies becomes one cut-off reply and one short no-think reply.
  That saves about 4.6 min in v1.3.1+Qwen3.6 scRNA, 11 min in its SEA-AD runs, 9.4 min in v1.4-rc1 SEA-AD and 7 min in
  the Ornith planted set (totals over the arm). Single cut-off replies still cost their 1-3 minutes, which is not
  addressed (section 6).

## 6. Limits and what is left

- **Nothing here has run with a model.** The notes are advice. A model can ignore them, and Ornith ignored
  refusals before. The development check decides, and its rule is in `CONFIRMATORY-2.md`.
- **Thinking off depends on the chat template.** It is sent only to local servers, as vLLM's `chat_template_kwargs`;
  other servers ignore it. A model whose template does not read `enable_thinking` gets no benefit, but still loses at
  most 6 replies instead of 3.
- **The mention check covers flow and intake codes only.** It needs a sample name and a problem word on one line, so a
  report that describes a problem in other words is refused once and then accepted (the finding is recorded).
- **The new flow checks are tuned on the planted set**, which is development data:
  - The swap and background checks rely on files being comparable, with 3 or more files. Wells of one stimulation make
    that easy; real replicates with more spread make the checks less sensitive (by design, against false alarms).
  - They were checked for false alarms on six clean flow tasks and on synthetic data, not on held-out data.
- **P8 (a mislabeled condition) is still the model's job.** No file check can see it.
- **Not addressed:**
  - citation-checker refusals (1.2-1.6 per run): 97% of the rejected numbers are not tool parameters, so they were not
    a cheap fix;
  - the cost of a single cut-off reply: a smaller max_tokens would halve it, but risks cutting long legitimate
    outputs;
  - the scRNA restart after loading without a sample key, and the IHC summarize condition mismatch, which belong to
    the tools of other work.
- **The write-up's comparison table** should say that the BenchAnalyst planted cells (5 and 8 of 9) are the larger
  planted set, while Claude Code's 9 of 9 is the HSCT copy. On the HSCT copy, BenchAnalyst has 9 of 9 with Ornith and
  6 of 9 with Qwen3.6, the latter from an unfinished run. This is not changed here.
