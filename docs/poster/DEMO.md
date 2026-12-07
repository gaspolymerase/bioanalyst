# Poster session, Dec 7: what to demo

The poster is `docs/poster/poster.html` (build: `uv run --no-project --with playwright python docs/poster/build.py`,
which writes `poster.pdf` for printing at A0 landscape, as course staff asked, and `poster-preview.png`). Its numbers come from
`eval/CONFIRMATORY-2-RESULTS.md`, `docs/WRITEUP-draft.md`, `eval/CONFIRMATORY-3.md` and `docs/CAPABILITIES.md`;
the chart is drawn from `eval/results/2026-12-03-confirmatory-r2/stats/tasks.csv` by `make_figures.py`.

The demo has one job: make the poster's claim visible. **The model chooses the steps, the tools compute every
number, and you can see where each number came from and change a step without the model.**

## Two ways to run it (decide on Dec 6)

| | Live model | Fallback, no model |
| --- | --- | --- |
| What | Qwen3.6-35B-A3B on a 32 GB GPU, through the tunnel on 127.0.0.1:31800 | `desktop/dev/demo_server.py` (scripted stand-in for the model, real tools, verifier and citation checker) |
| Shows | the agent choosing steps live (~70 s per flow analysis), the review checkpoint, steering | every screen, instantly; the numbers are real tool outputs |
| Risks | VPN/Duo session expiry, the venue network, round-3 runs holding the GPU | none beyond the laptop |

Do both: start the live model if a GPU is free, keep the demo server's home ready in a second window, and switch
without apology if the network drops. Say which one is running ("this is the scripted stand-in; the tools and
numbers are real").

```sh
.venv/bin/python desktop/dev/demo_server.py --home ~/ba-demo --port 8790   # fallback, then open http://127.0.0.1:8790/app/
```

## The 3-minute walk (most visitors)

1. **Claim (15 s).** Point at the header: a local model, and it may report only stored numbers.
2. **Run (60 s).** New analysis on the flow folder (Ifng KO cohort, panel in the sheet). Steps stream in the Analysis
   stage: load, panel, transforms, gates. The verifier flags the planted duplicate files (m1, m2) and excludes them;
   point out that the model cannot skip the finding.
3. **Trace a number (30 s).** In Results, click a highlighted number: the stored value, the tool and its inputs.
   "If it is not in the store, the report cannot say it."
4. **Change a step (45 s).** In the Analysis bench, drag the CD3 cut. The Effect panel dry-runs it: every reported
   number and the KO-vs-WT test, before → after. Apply makes a new version, with no model.
5. **Results (30 s).** Two parts of the poster. Section 5: round 2 (eval-v1.6), four registered hypotheses against
   the same model in plain Python and Biomni, all supported on fresh data. Section 4, the chart: the latest version
   (eval-v1.8) against Claude Code in round 3, not supported (0.477 vs 0.631); on naming cell types Claude Code led in
   all three rounds, and the chart shows where (lung tip organoid, tonsil, prostate).

## The 8-minute version (instructors, people who stay)

Add, in this order, as time allows:

- **The review checkpoint:** a run that stops at Labels for the scientist to check a gate or rename cell types; the
  steps re-run with the change.
- **scRNA board:** UMAP by type, gene or sample; change resolution with a live preview; rename or merge labels.
- **Another assay on the bench:** calcium imaging (event threshold dry run) or a genotyping gel; shows the same
  Steps / Result / Adjust pattern beyond flow.
- **Figures:** a composite figure at a journal width, exported as PDF; data marks come from stored results.
- **Custom step:** the Seahorse plate that no tool reads; the review card shows the model's code before it runs,
  and its numbers carry † in the report.
- **Reproduce a paper:** Kuppe 2022 from its DOI: the six parameters with their sentences, ARI 0.91, and the loss
  (cardiomyocytes misnamed). Needs the network: use the finished run in the demo home if the venue network fails
  (`TODO.md` item 22).
- **Lab chat:** a question across experiments, answered with `[[kb:...]]` citations; the Conflicts page.

## Questions to expect, and straight answers

- *Why not just use Claude Code?* On naming scRNA cell types it is better, in every round (round 3: 0.631 vs 0.477,
  registered, fresh data). But the lab's data go to the cloud, its numbers are not traceable to stored computations,
  and on SEA-AD imaging the local model with tools had lower error (0.215 vs 0.388, 10 of 12 donors).
- *Why did round 3 fail?* Reading the runs after the result: the clusters were fine, the names were not. BenchAnalyst
  names cells from curated marker panels, and the new tissues had states the panels lack (fetal lung tip progenitors,
  B-cell maturation states, prostate hillock cells). Panels added for the 20 seen sets raised their mean (0.664 to
  0.709) and did not transfer. The registration warned that the version rule would make the seen-set lead optimistic.
- *Round 1 failed. Isn't round 2 a second try until it worked?* Yes, and the poster says so. v1.6 was built from
  round-1 and development data only, then tested once on data drawn after registration. Round 1's failure stays
  reported.
- *Is it the tools or the model?* The same model in a plain Python sandbox: flow F1 0.48-0.71 vs 0.95-0.97 with the
  tools; scRNA 0.541 vs 0.678; SEA-AD error 1.295 vs 0.215.
- *"Local" but the evaluation ran on a cluster?* The model ran on one GPU we control (course cluster or a lab 5090);
  BenchAnalyst refuses public endpoints. The analysis code ran on the laptop.
- *Does the model see the images or the plots?* No. It sees numeric summaries (densities, peaks, cluster markers).
  That is a stated limit (2-D gates are placed from numbers).
- *Rare populations?* F1 0-0.11 for every system: the boundary result, reported, not tuned away.
- *What about an assay you don't support?* A sandboxed custom step, reviewed before it runs, marked not validated.

## Checklist

- **Dec 5, poster to print.** Rebuild and open `poster.pdf` (round 3 is in: not supported, 0.477 vs 0.631).
  Check print lead time and size (A0 landscape, 1189 × 841 mm; staff said landscape, the size is our assumption) with the print shop.
- **Dec 6, dry run.** One full 3-minute walk on the live model and one on the fallback; time the live flow run; note the
  VPN session's expiry; pre-run every analysis the 8-minute version opens; cache the Kuppe reproduction.
- **Dec 6, GPU.** Round 3 is finished, so the cluster GPU is free for the live demo; book it for the session and
  check the VPN login lasts the whole slot. One GPU at a time.
- **Dec 7.** Laptop charged, power cable, display sleep off, notifications off, browser zoom set for a standing crowd,
  the demo server's home copied so a mistake can be reset.
