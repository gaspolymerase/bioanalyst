# A workflow for an assay with no tool: Seahorse XF on Qwen4 (2026-12-06, exploratory)

**Question (the user's).** Can BenchAnalyst, on the real local model, work out an analysis for an assay it has no tool
for, save it as a workflow, and reuse it on new data? The automated tests (`tests/test_custom_step.py`) cover this path
only with a scripted model.

**Design.** `eval/seahorse_workflow.py`, launched by `eval/run_seahorse_workflow.sh`:

- **Data:** synthetic Seahorse XF Mito Stress plates (`synth_seahorse.py`), each with one well that does not respond
  to FCCP. Plate A uses seed 0 with B05 as the bad well; plate B uses seed 7 with C04.
- **Sheet:** the generator's sheet, plus one sentence that names the two tables to write.
- **Model and settings:** Qwen4-35B-A3B NVFP4 on one cluster GPU (job 30466, released after the runs), with seeds
  1001–1003, temperature 0.7, top_p 0.8 and the project's main checkout.
- **Mode:** batch, with the custom-step policy "ask", so each step runs and is flagged unreviewed.
- **Arms:**
  - discover on plate A;
  - control on plate B with no workflow;
  - guided on plate B, following the workflow saved from the first discover run that finished with both tables
    (discover r1, chosen before scoring).
- **Accuracy:** the mean over 3 groups × 6 parameters of 1 − relative error, against Agilent's definitions computed
  on each well's measurements. A group's value is the mean of its responding wells.

## Results

| arm | runs finished | accuracy (per run) | bad well flagged | false flags | custom steps | wall (s) |
|---|---|---|---|---|---|---|
| discover, plate A | 3/3 | 0.910, 0.911, 0.826 | 3/3 | 0 | 7, 6, 16 | 373, 304, 460 |
| control, plate B | 3/3 | 0.945, 0.865, 0.908 | 3/3 | 0 | 1, 1, 1 | 239, 323, 359 |
| guided, plate B | 3/3 | 0.912, 0.912, 0.912 | 3/3 | 0 | 8, 8, 7 | 240, 375, 251 |

- **The model built the analysis itself.** In all 9 runs, with no Seahorse tool, it wrote custom steps that read
  the Wave table, computed the parameters, wrote both tables and flagged the non-responding well, with no false flag.
- **The workflow made reruns identical, not more accurate.** All 3 guided runs reused the workflow's code unchanged
  and gave the same numbers (spread 0, against 0.865–0.945 without it). Their mean accuracy, 0.912, is about the
  control's 0.906.
- **The workflow copied its first run's definitions, mistakes included.**
  - Discover r1's code defines basal as the mean baseline OCR without subtracting non-mitochondrial OCR, and maximal
    as the mean after FCCP, also without subtracting it. Agilent subtracts non-mitochondrial OCR from both and uses
    the last, lowest or highest rate.
  - So basal is 25% high and spare capacity 12% low in every guided run.
  - Control r1, which subtracted non-mitochondrial OCR, scored best (0.945).
  - A saved workflow repeats whatever its first run did. This is why the app stops at a review card before a custom
    step's code is used, and why its numbers stay marked "not validated".
- **What it does not show.** One synthetic assay, 3 runs per arm, development code. There was no scientist reviewing
  the code, whereas the app's interactive mode would.
