# BenchAnalyst: what is not done yet (to-do for any agent picking this up)

Written 2026-12-03 from the work on the scRNA working board, the database connectors and paper reproduction.
Deadlines: poster and live demo **Dec 7**, blog post and PR **Dec 8** (`docs/CAPABILITIES.md`, section 7).
What is built and how it was checked: `docs/CAPABILITIES.md` (sections 3, 4b), `README.md`.

House rules that apply to every item (from the project's history):
- Changes to scRNA annotation or other scored behaviour are checked on **development data only**
  (`eval/scrna_scripted.py`, the dev sets), never tuned on held-out or confirmatory sets; log them in `PROTOCOL.md`.
- Result folders under `eval/results/` stay local (never `git add -f` there); commit code, tests, docs, write-ups.
- One cluster GPU at a time; check `squeue -u $USER` first (memory: project/A5 separation).
- Tests: `.venv/bin/python -m pytest -q tests/<file>.py`. Browser checks: `desktop/dev/*_walkthrough.py` against
  `desktop/dev/demo_server.py` (see each script's docstring; `uv run --no-project --with playwright`).

Each item: **what** is missing, **where** to work, **done when**.

## A. With the real model (needs a GPU day; no model was served on 2026-12-03)

1. **A person adjusting the review cards with the real model in the loop.** Every interactive real-model run so far
   (`eval/results/2026-11-25-newassays-realmodel*`) answered each card with "approve" via a stand-in; nobody moved a
   gate, a well, a threshold or a lane with the real model running. The translocation runs never called `review_cells`.
   Where: `eval/newassays_realmodel.py` (its stand-in handler), `tools_review.py`, `tools_ihc_review.py`.
   Done when: for flow, plate, qPCR, cells and blot, one interactive run where the stand-in returns an *adjust*
   answer, the agent continues, and the report's numbers equal a `revise.regate` with the same changes.
2. **Reproduce a paper in agent mode.** The "Agent (local model)" choice on the Reproduce page starts a run with the
   paper's parameters pinned (`reproduce.settings_from_spec`) and the paper's methods in the instructions
   (`reproduce.agent_instructions`); it has only been run as the no-model paper pipeline.
   Done when: the Kuppe 2022 reproduction (below) runs in agent mode, finishes, and `REPRODUCTION.md` shows every
   pinned parameter used.

## B. Reproducing papers (`reproduce.py`, `paper_methods.py`, `desktop/ui/public.js`)

3. **The marker reference mislabels heart nuclei.** Kuppe et al. 2022 (Nature, doi:10.1038/s41586-022-05060-x;
   CELLxGENE collection 8191c283-..., ischemic-zone snRNA dataset, 19,722 nuclei) reproduces at ARI 0.91, but the
   authors' cardiomyocytes are called "adipocyte" (60%) or "smooth muscle cell" (40%) and their cycling cells are split
   between other types. Where: `assays/scrna_reference.py` (cardiac muscle cell markers such as TNNT2, MYH7, RYR2,
   TTN; a cycling-cell call), checked on development data only. Done when: on a development heart set, cardiomyocyte
   nuclei are called cardiac muscle cell, and the confirmatory sets are untouched by the tuning.
4. **Parameter reading for the other assays.** Only scRNA parameters are read from methods. Flow (gating strategy,
   compensation, transforms), qPCR (reference genes, ΔΔCt vs Pfaffl, efficiencies), plate reader (curve model,
   IC50 definition), western blot (normalization), images (thresholds, segmentation) are listed as data only.
   Where: `paper_methods.py` (new extractors), `reproduce.prepare` (assay switch), a paper pipeline per assay.
   Done when: one published paper per assay (the public-data sets in `eval/PUBLIC-VALIDATION.md` are candidates:
   Livak 2001, Yuan 2006, GDSC2, LI-COR blot, BBBC013) reproduces from its DOI with the comparison in the Results.
5. **Values outside the main text.** Parameters given only in a supplement, a figure, a table or the authors' code
   (GitHub, Zenodo scripts) are not read. Europe PMC's `supplementaryFiles` streams one zip slowly (about 60 s to
   start). Done when: supplementary PDFs/DOCX/XLSX of an open-access paper are read for the same parameters, each
   quoted with its file and page.
6. **Datasets that are not .h5ad.** The paper pipeline needs an .h5ad; GEO and ArrayExpress usually give 10x folders
   (`matrix.mtx.gz`, `barcodes`, `features`) or tar archives. `scrna_load` already reads 10x folders.
   Where: `reproduce.prepare` (accept a 10x folder; derive samples from GSM names). Done when: Kang et al. 2018
   (GSE96583, 10x tar) or Wilk et al. 2020 (GSE150728) reproduces from GEO files.
7. **Run Wilk et al. 2020 (Nature Medicine, doi:10.1038/s41591-020-0944-y).** Its methods are read (1,000-15,000 UMIs,
   20% mitochondrial, 50 PCs) and its CELLxGENE collection (a72afd53-...) and GEO series are found; it uses
   SCTransform (BenchAnalyst log-normalizes) and was not run. Done when: run and its comparison added to section 4b.
8. **Compare what the paper claims, not only cell types.** The comparison covers parameters, the authors' labels (ARI,
   each type's share) and counts; it does not compare per-donor or per-condition composition, or differential
   expression the paper reports. Where: `reproduce.compare` (per-donor shares; condition contrasts with the stored
   pseudobulk/composition tests). Done when: a paper's stated condition effect (e.g. a cell type enriched in disease)
   is listed with the run's test beside it.
9. **Large datasets.** Not tried above ~20k cells in a reproduction (Kuppe's whole atlas is 191,795 nuclei, 1.9 GB).
   Done when: one >150k-cell reproduction finishes on the laptop or on ca5090, with time and memory recorded.

## C. Database connectors (`benchanalyst/connectors/`)

10. **Flow cytometry has no working public source.** FlowRepository's HTTPS certificate had expired on 2026-12-03
    (BenchAnalyst refuses invalid certificates) and its API needs a registered client key; ImmPort's downloads need
    an ImmPort login. Options: ImmPort with the scientist's own credentials (Aspera/API), FlowRepository with a key
    from Settings, or flow sets mirrored on Zenodo/Figshare. Done when: one public flow dataset fetches into the
    library and runs.
11. **A live smoke test.** All connector tests are offline fixtures (`tests/test_public.py`). Add an opt-in test
    (`pytest -m live`) that searches and lists one record per database, so API changes show up.
12. **HCA search is slow** (about 45 s the first time: Azul has no free-text search, so all 532 projects are listed and
    cached for a day; it is left out of the default "All" search). Use Azul filters (accession, organ) instead.
13. **Rate limits and flaky hosts.** NCBI allows 3 requests/s without a key (the parallel search can hit 429; `http.get`
    retries); EBI's `ftp.ebi.ac.uk` drops TLS handshakes now and then (downloads retry 3 times); Europe PMC's
    full-text service answered 500 for an open-access paper (PMC at NCBI is tried first). Watch these during the demo.
14. **GEO samples into the sheet.** A fetched GEO series keeps its files but does not turn its GSM samples and their
    characteristics into the experiment sheet's conditions. Where: `connectors/repositories.py` (GEO SOFT
    `!Sample_characteristics_ch1`), the start sheet.

## D. scRNA working board (`scrnaboard.py`, `desktop/ui/scrnaboard.js`)

15. **Add to figures.** The flow board can add any plot to the final figures; the scRNA board cannot (a gene-coloured
    UMAP, the dot plot of the chosen genes). Where: `figpanels.py`/`figures.py` (a panel kind drawn from the run's
    stored data), a board menu like `flowboard.js` `figMenu`.
16. **More of the analysis adjustable.** Batch correction (`batch_key`, ComBat) and the DE/composition contrasts
    (cell type, groups, method) are not adjustable from the board; after a QC change the labels are carried over and
    cannot be renamed in the same step.
17. **Board build time.** Rebuilding a real run takes 25-85 s (`eval/scrna_board_realruns.py`); keep the processed
    AnnData on disk next to the run, or warm it when the run is opened.

## E. Adjusting the other assays (`desktop/ui/adjust.js`, `review_cards.js`)

18. **The large single-plot layout for other assays** (the TODO in `adjust.js`): plate cut-offs and positivity
    thresholds dragged on one large plot with the effect panel, as the flow adjust sheet does.
19. **Image overlays that redraw.** In the cells card the example images (nuclei cyan, positive red) are PNGs rendered
    at the agent's threshold and do not change when the threshold is dragged. Where: a per-cell positions/values
    endpoint and client-side drawing, or a server re-render on release.
20. **Image tools without a card:** object counting (`ihc_count_objects`), colocalization, translocation and 3-D
    z-stacks (`tools_ihc3d.py`); no contrast/LUT control, ROI drawing or per-nucleus segmentation edits.
21. **Plate reader:** the card does not show kinetic plates.

## F. Before the Dec 7 demo

22. **Offline fallback for the reproduction demo.** Public data and reproduction need the internet (Europe PMC or
    NCBI, CELLxGENE). Pre-fetch the Kuppe dataset and keep the HTTP cache (`<home>/cache/http`) on the demo machine,
    or use the finished reproduction run from a demo home, in case the venue network or a database is down.
23. **Write-up, poster, blog, PR** (Dec 7-8): include section 4b's reproduction result with its loss (heart nuclei),
    and the scRNA board's real-run check.
