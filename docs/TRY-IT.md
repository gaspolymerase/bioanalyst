# Trying BenchAnalyst on real data (Saturday 2026-12-05)

**Open:** http://127.0.0.1:8820/app/ on the laptop.

- The app runs on main with your normal home (`~/.benchanalyst`).
- The model is Qwen4-35B-A3B on the cluster GPU (job `ba-qwen4`, until about 21:45), reached through the tunnel.
- **Keep the VPN on and the laptop awake**; the tunnel needs both.
- The two older servers on ports 8790 and 8811 are the scripted demos, with no model; ignore them.

**Checked this morning:** `09-survival-lung` ran end to end with the real model in 12 turns. It stopped once at the
event-coding card, as it should. Its medians (270 and 426 days) and HR 0.588 (0.424-0.816) match R.

## Starting

- **One analysis:** sidebar **New analysis**, then **Choose folder…**, and pick one folder in
  `~/Code/cs2680-scratch/demo-real/`. Leave the sheet box empty (the folder's `experiment.md` is used) and start. The
  start sheet shows the detected assay, the groups and a few questions; pick one, or write your own.
- **All at once:** the **+** next to Projects. Give it a name and the folder `~/Code/cs2680-scratch/demo-real`, then
  **Scan and create**. Each assay folder becomes an experiment.
- **Review cards** (gates, curves, lanes, labels) pause the run until you approve or adjust.
- **Expected results:** in `~/Code/cs2680-scratch/demo-real-answers/`: `README.md` (table) and `<folder>/EXPECTED.md`.
  That folder sits beside `demo-real/`, never inside it, so no analysis can read it.

## Suggested order (quick first; minutes are rough)

| folder | try | expect |
|---|---|---|
| 09-survival-lung | KM, log-rank, Cox | log-rank 10.3, HR 0.588, medians 270 / 426 days |
| 03b-platereader-bca | protein from the standard curve | the author's concentrations (within 0.04%) |
| 04-qpcr-yuan2006 | ΔΔCt with a test | -0.6848 (CI -0.955 to -0.415) |
| 02-elisa-softmax | 4PL, quantifiable range | P1-P5 <LLOQ; P6-P15 478-903 pg/mL |
| 11-multiplex-drlumi | 30 analytes, LLOQ/ULOQ | about 88% of samples within 20% of xPONENT |
| 01-flow-hsct | gating, % donor of live | 81.3 / 84.4 / 19.4 / 13.5% |
| 12-gel-gelgenie | sizing against the edge ladders | the 1 Kb Plus ladder sizes, median error about 1% |
| 13-bulkrna-pasilla | DE with the sample sheet | about 1,000 genes at FDR 0.1; pasilla strongly down |
| 14-proteomics-hye | MaxQuant table, species | log2(A/B): human 0, yeast +1, E. coli -2 |
| 06-if-bbbc013 | translocation, Z', EC50 | Z' about 0.74, EC50 about 12 nM |
| 07-zstack-bbbc024 | 3-D nuclei | 20 per stack |
| 08-scrna-bal-lung | clusters, cell types | 10 author types (the slowest, and naming is the weak point) |
| 05-westernblot-licor | cPARP / total protein | sample 9 = 3.10x. **Check the lane boxes on the REVERT scan in the lane card**: in 2 of 3 overnight runs the model typed its own boxes and they sat one lane off |
| 03c-platereader-dualluc | % readthrough | can run long (2 of 3 overnight runs hit the turn limit) |
| 10-calcium-neurofinder | ROIs, ΔF/F | recall only about 0.2-0.3: the ROI finder is the limit |
| 15-seahorse-wave | a custom step | detected wrongly as ELISA: no Seahorse module yet |

## New since Thursday

- **By hand:** on the start sheet, **I'll do it myself**. Then, in the Analysis bench:
  - **Add a step** opens the palette; the form is filled from your data, with a look at the data while you set a cut.
  - **Suggest the next step**, **Let the AI continue** and **Take over** hand the analysis between you and the AI.
  - **Who decides** per kind of decision is in Settings › Advanced, and on each step's small control.
  - The methods say who decided each step.
- **3-D:** open a stack of `07-zstack-bbbc024` in Raw data (or a 3-D step in the bench).
  - **Slices / Projection / 3-D** switch the view; **Objects** shows outlines and surfaces; click a nucleus for its
    measurements.
  - **Make a movie** writes an MP4 and a PNG-frame zip.
  - **Object / Background** brushes paint + / − marks: preview, then **Run on the whole stack**, then
    **Save as a step**.

## Stopping

- Close the tab when done.
- The app: `kill $(lsof -ti tcp:8820)`.
- Tell me when you are finished and I will release the GPU job (otherwise it ends by itself at about 21:45).
- If the model stops answering (VPN dropped, laptop slept), tell me and I will restart the tunnel.
