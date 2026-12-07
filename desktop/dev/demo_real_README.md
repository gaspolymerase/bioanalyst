# BenchAnalyst on real, public data: one folder per assay

Built {{BUILT}} by `project/desktop/dev/make_demo_real.py` from the public data already downloaded under
`~/Code/cs2680-scratch/` (see `project/eval/PUBLIC-VALIDATION.md` and `PUBLIC-AGENT.md`). Rebuild:

    cd ~/Code/cs2680/project
    nice -n 19 .venv/bin/python desktop/dev/make_demo_real.py              # all folders, then the checks
    nice -n 19 .venv/bin/python desktop/dev/make_demo_real.py --only 04-qpcr-yuan2006
    nice -n 19 .venv/bin/python desktop/dev/make_demo_real.py --verify-only

Each folder holds:

- the data, as the instrument or pipeline delivered them wherever BenchAnalyst reads that format; every conversion is
  named in the folder's `SOURCE.md` (BMP to TIFF, SoftMax Pro block to a plate grid, BBBC024 pages to OME-TIFF, a
  crop of the Neurofinder movie, published Ct tables in a QuantStudio layout);
- `experiment.md`, the experiment sheet: what was done, samples and conditions, the question, what to report. It holds
  no truth labels and no published results;
- `SOURCE.md`: source, licence, citation, and what was trimmed or converted. The app can read this file too (it is in
  the data folder), so it holds no expected values either.

This README, the expected results and the truth are in `demo-real-answers/` (`<folder>/EXPECTED.md`, with truth tables
beside it), a sibling of `demo-real/`, so no analysis can read them. `verification.json` there has the no-model checks below in full (detected assay, draft sheet,
groups, suggested questions, previews).

## The folders

{{TABLE}}

"detected as" is BenchAnalyst's own folder detection (`benchanalyst/detect.py`, `detect_folder`) on the folder, with
its confidence; "ok" means it is the intended assay. Minutes are a rough guess for an interactive analysis with the
local model, including the review cards; the first image and scRNA runs take longest.

Not included, and why:

- **Tumour growth**: no openly licensed public tumour-growth table could be fetched (Dryad's CC0 xenograft records
  refuse automated downloads; the TumGrowth examples carry no licence). Survival is the R `lung` data only; the
  tumour-growth parts stay on the synthetic demo.
- **Seahorse**: a real Wave export exists (seahtrue's example, `15-seahorse-wave/`), but BenchAnalyst has no Seahorse
  module and its detection names no Seahorse assay ("detected as: none" is the expected result). It is there to try a
  custom step on a real export; the scripted custom-step demo still uses the synthetic file.

## Opening a folder in the app

Either:

1. **As a project** (all folders at once): in the sidebar, the **+** next to Projects ("Add a project folder") opens
   Projects; under **New project** give a name (e.g. "Real data demo") and the folder
   `~/Code/cs2680-scratch/demo-real` (or **Choose folder…** in the desktop app), then **Scan and create**. Every
   assay folder becomes an experiment with its detected assay; open one and start an analysis from it. The scan also
   lists only the assay folders.
2. **One analysis**: **New analysis** in the sidebar, **Choose folder…**, pick one assay folder (e.g.
   `demo-real/04-qpcr-yuan2006`), leave the sheet box empty (the folder's `experiment.md` is used), check the model
   endpoint, **Start analysis**. The start sheet shows what was detected, the groups and suggested questions.
   (The current UI has no drag-and-drop of a folder onto New analysis; files dropped onto the chat composer attach to
   a message instead.)

After the run, compare with `demo-real-answers/<folder>/EXPECTED.md`.

## Licences, in short

GPL (ks), MIT (ELISAtools), GDSC academic terms, CC BY 4.0 (Monash BCA, Zenodo luciferase, Mendeley blots, PLOS
drLumi, GelGenie, CELLxGENE), CC BY 2.0 (Yuan 2006), CC BY 3.0 (BBBC013, BBBC024), LGPL (R survival, pasilla), CC0
(PRIDE), Artistic-2.0 (seahtrue). Neurofinder states no licence: local testing only, not to be shared. Each folder's
`SOURCE.md` has the details and citations.
