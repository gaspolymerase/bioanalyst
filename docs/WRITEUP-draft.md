# BenchAnalyst: write-up draft (2026-11-23)

Draft for the poster (Dec 7) and the blog post (Dec 8). Numbers are copied from the committed result notes:
`eval/PLAN-2026-11-21.md`, `eval/results/2026-11-20-ornith-ca5090/NOTES.md`, `eval/MODELCHOICE.md`, and the commit
records of `eval/results/2026-11-21-claude-code` and `eval/results/2026-11-22-v1.2-devcheck`. Each must be checked
against the result files before it is published. Grading by reading is not done yet (planted sets, lab chat), so
those rows are lower bounds and are marked as such.

## 1. Question

Can a local, open-weight model (35B MoE, 4-bit, one 32 GB GPU) analyse raw wet-lab data well enough to be trusted,
when it may only report numbers that a tool computed and stored, and a verifier, a citation checker and a reviewer pass
check its work? And are the tools the reason, or would the same model do as well with plain Python?

## 2. What was built

- An agent harness: about 90 assay tools that compute and store every number with an ID and provenance; a verifier
  whose findings must be acknowledged; a citation checker that rejects any number not stored; a check of the outputs
  the sheet asks for; a reviewer pass; `reproduce.py` that replays the analysis without the model.
- Assays: flow cytometry (now with spillover compensation and 2-D gates), ELISA, scRNA-seq, brightfield IHC, and
  four added after the evaluation was frozen: qPCR, plate reader, western blot, immunofluorescence.
- A desktop and web app for a lab:
  - projects scanned from the lab's own folders, with each experiment's assay detected from the files;
  - review cards that pause the agent (drag gate cuts and polygon corners, rename cell types);
  - messages to a running agent;
  - new versions without the model (regate) or with it (revise);
  - workflows; an experiment log; methods text; settings at lab, experiment or run level;
  - publication figures: journal widths, significance brackets from the stored tests, lettered composite figures
    across analyses.

## 3. Results (held-out, eval-v1.1, frozen before the runs)

Models served with vLLM on an RTX 5090. Ornith-1.5-35B-A3B was the main model, chosen by a rule fixed before any
candidate ran. Qwen3.6-35B-A3B was run as a model ablation.

| task | BenchAnalyst (Ornith) | BenchAnalyst (Qwen3.6) | same model, plain Python sandbox (Qwen3.6) | Claude Code (Opus, plain sandbox) | Biomni A1 (Ornith) |
| --- | --- | --- | --- | --- | --- |
| HSCT flow, gating F1 / error (pp) | 0.947-0.964 / 0.85-0.96 | 0.966-0.970 / 0.65-1.18 | 0.48-0.71 / 4.9-53.6 | **0.962-0.981 / 0.61-0.70** | 0.50-0.62 / 1.2-31.9 |
| ELISA, 5 plates, median relative error | 2.75%, planted problems 3/3 flagged | 2.75%, 3/3 flagged | - | 2.4-4.8% | 3.1-22.2% (median 4.2%; 14 of 15 runs), planted 0 of 9 flagged by the keyword check† |
| scRNA, 5 sets x 3, mean ARI | 0.522 | 0.525 | **0.636** (12/15 scored) | **0.821** (15/15) | 0.467 over the 3 of 15 runs that wrote labels (0.093 counting the rest as 0) |
| SEA-AD NeuN IHC, donors scored per run / r / median error (NeuN column)* | 9-10 of 12 / r 0.56-0.92 / **20-33%** | 6-7 of 12 / r 0.53-0.84 / 38-49% | **12 of 12** / r -0.30-0.16 / 58-88% | **12 of 12 / r 0.80-0.91 / 21-24%** | 6-10 of 12 / r -0.20-0.01 / 87-239% (6, 8 and 10 donors scored in runs 1-3) |
| Rare populations (< 1%), F1 | 0-0.11 | 0-0.03 | ~0 (2/6 finished) | - | - |
| Planted problems, HSCT planted copy (3 problems x 3 runs; BenchAnalyst automatically, Claude Code graded by reading) | **9 of 9** | 6 of 9 (run 3 stopped at the 80-turn limit) | - | **9 of 9** (planted F1 0.852-0.867) | - |
| Planted problems, larger planted set (of 9 per run, automatic) | 5, 5, 5 (task 6 ended on cut-off replies before a report) | **8, 8, 8** | 0 | not run | - |

\* Corrected after the fact. The frozen scorer read BenchAnalyst's all-nuclei column (`nuclei_density_per_mm2`) instead
of the NeuN-positive one, and gave 1.0-2.2x (Ornith) and 2.0-3.3x (Qwen3.6). Those numbers stay registered;
`PROTOCOL.md`, amendment of 2026-11-25, and `eval/score_seaad_neun.py`. BenchAnalyst also wrote a wider table than
the sheet's two columns, which is its own format failure.

† Biomni's ELISA reports were checked with the same keyword scorer as the others; reading them may find problems described in other words (grading by reading pending). The Claude Code and Biomni cells were filled on 2026-11-27 to 2026-12-02 (Biomni: all 66 runs; the last 5, SEA-AD run 3, re-run on 2026-12-02 after a GPU job's time limit cut them) (`eval/results/2026-11-27-claude-code-flow/NOTES.md`, `eval/results/2026-11-27-biomni-ornith-fill/`).

Grading by reading is pending, so the planted-set and lab-chat figures are lower bounds. The Ornith plain sandbox
almost never finished within 40 turns (scRNA 0/15, SEA-AD 0/36), so the comparison of tools against plain Python
uses Qwen3.6.

### What this shows, losses included

1. **Flow and ELISA: the tools are the difference.** Inside BenchAnalyst the same model reaches 0.95-0.97 F1. In plain
   Python it reaches 0.48-0.71, with errors up to 54 pp. Planted data problems are flagged (8 of 9 with Qwen3.6);
   plain Python flagged none.
2. **scRNA: the claim fails in eval-v1.1. IHC: it holds once scored on the right column.**
   - scRNA: with Qwen3.6 the plain sandbox matches or beats BenchAnalyst, and Claude Code is far better (ARI 0.82).
   - SEA-AD, NeuN column: BenchAnalyst is closer to HALO than the plain sandbox (median error 20-49% against 58-88%,
     r 0.53-0.92 against -0.30-0.16) and, with Ornith, about level with Claude Code (20-33% against 21-24%). But it
     produced the per-layer table for only 6-10 of 12 donors, where the sandbox and Claude Code produced all 12.
   - Two harness faults, both found by reading the runs (the scRNA one explains most of that loss):
     - scRNA: labels were accepted without checking them against markers, and stale cluster mappings were re-applied.
     - IHC: a tool description advised segmenting nuclear DAB markers on 'od', which overcounts nuclei by up to 377x.
3. **Rare populations fail for every system.** This is reported as the boundary result the protocol anticipated, not
   tuned away.
4. **Model choice matters less than the harness.** Ornith and Qwen3.6 score about the same inside BenchAnalyst, and
   Qwen3.6 is about twice as fast. Qwen3.8-27B (dense) is 5-10x slower per analysis on one GPU.

### v1.2 (fixes made after seeing held-out results; development data only so far)

- Fixes:
  - scRNA labels must match the current clustering and its canonical markers; a contradiction blocks the analysis.
  - IHC nuclei are segmented on hematoxylin, and 'od' is cross-checked against it.
  - Files whose stain names are swapped are gated by detector.
  - The outputs the sheet asks for must exist.
- Development check with Qwen3.6:
  - scRNA ARI 0.72 to 0.89-0.90;
  - planted swapped-stain error 15 pp to 0.2-1.2 pp;
  - SEA-AD outputs complete 1/3 to 3/3.
  - Ornith improved similarly.
- **Held-out v1.2** (`eval/HELDOUT-v1.2.md`, run 2026-11-25 on the course cluster, Qwen3.6). New data: 4 CELLxGENE
  sets and 6 SEA-AD donors. eval-v1.1 was run on the same data as a reference arm:
  - scRNA mean ARI: v1.2 0.638 (12/12), v1.1 0.607 (12/12), sandbox 0.552 (10/12 scored; 0.662 over the scored).
    The step on new data (+0.03) is far smaller than on development data.
  - SEA-AD, NeuN column: v1.2 median error 49-77% and r 0.18-0.73, with 14 of 18 tables; v1.1 1.7-14x, 7 of 18;
    sandbox 58-106% and r -0.61 to -0.28, 16 of 18. One donor's HALO truth is near zero (2-18/mm^2), which
    dominates the pooled r.

### Confirmatory rounds (registered before the data were drawn; `eval/CONFIRMATORY*.md`)

- **Round 1** (`eval/CONFIRMATORY-RESULTS.md`): the registered version, eval-v1.3.1, failed all four hypotheses (BA
  vs same-model sandbox and vs Biomni, on scRNA ARI and SEA-AD error). The rebuilt tools (eval-v1.4-rc1) did well as
  an exploratory arm, which needed fresh data to be claimed.
- **Round 2** (`eval/CONFIRMATORY-2-RESULTS.md`, 2026-12-03): eval-v1.6, chosen by the registered rule, on 10 new
  scRNA sets and 12 new SEA-AD donors, 3 runs each, Qwen3.6. **All four hypotheses supported** (one-sided Wilcoxon on
  per-task means, Holm):
  - scRNA ARI 0.678 vs sandbox 0.541 (+0.137 [+0.034, +0.236], Holm p 0.010) and vs Biomni 0.494 (+0.185, p 0.006);
  - SEA-AD error 0.215 vs sandbox 1.295 (-1.080, p 0.001) and vs Biomni 0.841 (-0.626, p 0.001; better on 12 of 12
    donors against both).
  - Completion 100% on both assays (sandbox 80% / 47%, Biomni 87% / 97%); run-to-run SD far lower.
  - Against Claude Code (secondary): scRNA 0.678 vs 0.746 (-0.067 [-0.143, +0.013], not non-inferior at 0.10);
    SEA-AD error 0.215 vs 0.388 (-0.173 [-0.322, -0.039]): non-inferior, and lower on 10 of 12 donors (re-run after
    its first 36 runs hit the subscription's usage limit).

- **Round 3** (`eval/CONFIRMATORY-3-RESULTS.md`, 2026-12-04): BenchAnalyst vs Claude Code on scRNA only, with
  eval-v1.8-rc1 chosen by a registered rule on the 20 seen sets (where it led CC 0.709 vs 0.683). On 10 fresh sets
  the hypothesis that BenchAnalyst is better was **not supported**: 0.477 vs 0.631 (-0.154 [-0.289, -0.030]),
  better on 2 of 10. The gains made on seen sets (panels for the types they lacked) did not transfer to new tissues
  (fetal lung tip organoid, tonsil B-cell states, prostate hillock cells), which a frontier model names from its own
  knowledge.

## 4. Claude Code comparison (how to say it)

- Claude Code is a frontier model in a plain sandbox with no BenchAnalyst tools. It shows what model strength alone
  buys:
  - on scRNA it beats every local configuration;
  - on ELISA it is about equal to BenchAnalyst (2.4-4.8% vs 2.75%).
- What it does not have, and what BenchAnalyst's harness gives a local model:
  - every reported number traceable to a stored computation;
  - findings that must be acknowledged;
  - a replay without the model;
  - data that never leave the lab.
- Fair statement: "On the assays with the most domain structure (flow, ELISA), tools let a local 35B model match or beat
  plain-Python analysis by far stronger setups; on open-ended assays (scRNA, IHC) eval-v1.1's tools were a handicap,
  and the frontier model in a sandbox is the best system we measured."
- Across three fresh rounds Claude Code leads on scRNA cell-type naming every time (0.620, 0.746, 0.631 vs
  BenchAnalyst's best 0.620, 0.678, 0.477); tuning panels on seen sets did not transfer (round 3).
- Round 2 (eval-v1.6, fresh data): Claude Code still leads on scRNA ARI (0.746 vs 0.678), but on SEA-AD NeuN density
  BenchAnalyst with the local 35B model has the lower error (0.215 vs 0.388, 10 of 12 donors) and gives the same
  number on every run. Say: "with tools built for the assay, a local model can match or beat a frontier model on a
  quantitative imaging task, while open-ended annotation still favours model strength."
- One ELISA Claude Code run reported '>500' in its concentration column. The frozen scorer fails on it, so that run
  was scored with the column coerced, and this is noted.

## 5. Poster outline (A0 portrait, 3 columns)

1. **Title, one-line claim, QR to the repo and the demo video.**
2. **Problem** (left column): wet-lab analysis is manual, irreproducible, and cannot send data to cloud models. One
   picture: raw files leading to a cited report.
3. **System** (left): the loop diagram (model, tools, artifact store, verifier, citation checker, reviewer, finish
   gate) and the app (projects, review card with a dragged gate, final figure editor). Screenshots 24, 29 and 26 from
   `desktop/dev/lab_screens.py`.
4. **Evaluation design** (middle): the held-out sets; the arms (BenchAnalyst, same-model sandbox, Biomni, Claude Code);
   the protocol frozen before the runs; amendments listed.
5. **Results** (middle): lead with the round-2 confirmatory table (four registered hypotheses, all supported), then
   round 3 (BenchAnalyst vs Claude Code on scRNA, not supported: 0.477 vs 0.631) as the honest limit, and a
   dot plot per task (each run a dot, system by color); round 1's failure and the held-out tables beside it, losses in
   the same style as wins.
6. **Why it lost on scRNA/IHC, and v1.2** (right): the two trajectory excerpts (stale mapping; 'od' overcount), the
   fix, the development numbers, and the held-out v1.2 numbers when run.
7. **Lab features** (right): review, regate and revise, steering, workflows, methods text, composite figure (a
   figure made in the app).
8. **Limits and next steps**: rare populations; real-lab data for the four new assays (public-data validation done without the model,
   `eval/PUBLIC-VALIDATION.md`); no image input for the model; one GPU.

## 6. Still to do for the write-up

- Grading by reading: the two planted-set sheets and lab chat for both models; NotebookLM and Claude-project
  baselines for the lab chat (by hand).
- Held-out v1.2 and the v1.1 reference arm on the new data (GPU).
- Real-model runs of the four new assays and of the interactive features (GPU).
- Make the results dot plot from the result files (script, no GPU) once the numbers are final.
