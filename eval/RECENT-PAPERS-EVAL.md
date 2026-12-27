# BioAnalyst on recent papers: every assay type, module and agent (exploratory, 2026-12-27)

## What was done

For each of the 15 assay types BioAnalyst covers, we looked for a recent paper (2023-2026; 14 of 16 tasks are from
2024-2026) whose raw or near-raw data are public and reachable from the evaluation sandbox. For each paper we built an
analysis task like those in `eval/public_agent_suite2.py`: a folder with the data as a lab would hand it over, plus a
`task.md` that names the exact output files and contains no expected values. We then compared BioAnalyst's numbers
with the paper's numbers. Survival and tumour growth get one task each, so 15 types give 16 tasks.

Three arms, all scored by the same per-task scorer:

| arm | what | runs |
|---|---|---|
| **module** | the assay module called directly, no model, with parameters fixed from the paper's methods before comparing | 1 per task |
| **agent (shipped)** | `bioanalyst analyze --provider claude --model claude-sonnet-5-5`, batch mode, code at e966ece, `uv sync --frozen --all-extras` | 2 per task (r1, r2) |
| **agent (patched)**, exploratory | the same, with two fixes applied *outside* the product: the Claude provider salvages native tool calls in every mode (`eval/recent_papers/agent_patched.py`), and `imagecodecs` is installed | 1 per task |

Each task has one 0-1 accuracy, as in `eval/QWEN4-MATRIX.md`; each script's docstring gives its formula. A run
without the scored output gets 0.

## Results

| family | assay type | task | paper (data) | module | agent r1 | agent r2 | agent mean | patched |
|---|---|---|---|---|---|---|---|---|
| cytometry & omics | flow cytometry | `flow_schorling2026` | Schörling et al., *npj Parkinson's Dis* 2026, 10.1038/s41531-026-01467-9 (14 FACSDiva FCS, GitHub kirkebylab/Benchmarking) | 1.00 ¹ | 0.82 | 0.82 | 0.82 | 0.82 |
| | scRNA-seq | `scrna_binvignat2024` | Binvignat et al., *JCI Insight* 2024 (RA PBMC, CELLxGENE d18736c3, 20k cells) | 0.33 | 0.34 | 0.34 | 0.34 | 0.35 |
| | bulk RNA-seq | `bulk_cosi2025` | Cosi et al., *mBio* 2025, 10.1128/mbio.00524-25 (featureCounts, 2 strains, 12 contrasts) | 0.80 | 0.61 | 0.61 | 0.61 | 0.61 |
| | proteomics | `prot_morenojusticia2025` | Moreno-Justicia et al., *Nat Commun* 2025, 10.1038/s41467-025-56896-6 (DIA-NN pg_matrix) | 1.00 ² | 1.00 | 1.00 | 1.00 | 1.00 |
| plate assays | ELISA | `elisa_softmaxpro` | **fallback:** ELISAtools (Feng et al. 2019) real SoftMax Pro export | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| | multiplex | `multiplex_milliplex2025` | MILLIPLEX 15-plex on INTELLIFLEX, 2025 (lab data repo, not a paper; reference = Belysa) | 0.98 | 0.98 ³ | 0.98 | 0.98 | 0.98 |
| | plate reader (IC50) | `platereader_zhou2025` | Zhou et al., *PLoS One* 2025, 10.1371/journal.pone.0329272 (CCK-8 OD, PMC OA S3) | 0.50 | 0.25 | 0.42 | 0.33 | 0.33 |
| molecular | qPCR | `qpcr_nugent2025` | Nugent et al., *Nat Methods* 2025, 10.1038/s41592-025-02702-6 (Bio-Rad CFX exports + source data) | 1.00 | 0.60 | 0.40 | 0.50 | 0.95 |
| | western blot | `westernblot_arora2026` | Arora et al., *Cells* 2026 resubmission (raw TIFs; reference densitometry withdrawn by the authors) | 0.22 | 0.00 | 0.06 | 0.03 | 0.06 |
| | DNA gel | `gel_hua2024` | Hua et al., *eLife* 2024, 10.7554/eLife.98238 (raw genotyping gel, ladder not named) | 0.00 | 0.33 | 0.67 | 0.50 | 0.33 |
| imaging | immunofluorescence | `if_jump_cpjump1_2024` | Chandrasekaran et al., *Nat Methods* 2024, 10.1038/s41592-024-02241-6 (CPJUMP1 Phenix TIFFs; ref. CellProfiler) | 0.94 | **0.00** ⁴ | **0.00** ⁴ | 0.00 | 0.92 |
| | brightfield IHC | `ihc_seaad_6e10_2024` | Gabitto et al., *Nat Neurosci* 2024, 10.1038/s41593-024-01774-5 (SEA-AD 6e10 DAB; ref. HALO) | 0.00 | 0.00 | 0.41 | 0.20 | 0.57 |
| | 3-D nuclei | `zstack_allen_hipsc2023` | Viana et al., *Nature* 2023, 10.1038/s41586-022-05563-7 (Allen hiPSC; ref. authors' 3-D seg.) | 0.85 | 0.85 | 0.85 | 0.85 | 0.85 |
| | calcium imaging | `calcium_zaki2024` | Zaki et al., *Nature* 2025, 10.1038/s41586-024-08168-4 (DANDI:000718 miniscope; ref. Minian ROIs) | 0.54 | 0.54 | 0.54 | 0.54 | 0.30 |
| in vivo | survival | `survival_keynote689` | Uppaluri et al., *NEJM* 2025, 10.1056/NEJMoa2415434 (KEYNOTE-689, reconstructed IPD) | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| | tumour growth | `tumour_romerobecerra2025` | Romero-Becerra et al., *Nat Commun* 2025, 10.1038/s41467-025-65218-9 (PDX volumes) | 1.00 ⁵ | 1.00 | 1.00 | 1.00 | 1.00 |
| | **mean of 16** | | | **0.70** | 0.58 | 0.63 | **0.61** | **0.69** |

¹ The module run used the authors' scatter-gate coordinates. Without them the module's own gates score 0.59, and
`bioanalyst fixed-flow` scores 0.41.
² The 12 reference log2FCs were read from the authors' volcano figure and the tolerance is generous, so this is weak
evidence.
³ Strictly 0.00: the agent wrote `A3;A4` where the sheet asked for the first well. The scorer now takes the first well
of such a list; both scores are kept (`..._r1-strict.json`).
⁴ The LZW-compressed TIFFs cannot be read: `imagecodecs` is not in the `ihc` extra.
⁵ The tolerance is 2 reference SEs; 6 of 9 groups are within 1 SE.

Run health: **shipped, 29 of 36 runs finished; 14 of 36 trajectories contain "No such tool available".**
**Patched, 18 of 18 finished; 0 contain that refusal.** The shipped qPCR count includes each panel separately.

### What the numbers say
- **Where the tools are right, the agent is right.** Survival (22 of 22 KEYNOTE-689 quantities: HRs, CIs, 36-month
  rates, medians), tumour growth, proteomics, ELISA, multiplex, 3-D nuclei: module = agent in every run.
- **The biggest agent-side loss was plumbing, not science.** The patched arm lifts qPCR from 0.50 to 0.95, IF from
  0.00 to 0.92, and IHC from 0.20 to 0.57. Over all tasks the agent mean rises from 0.61 to 0.69, level with the
  module (0.70).
- **The biggest module-side gaps:**
  - scRNA annotation on PBMC: ARI 0.33;
  - DAB object counting: it cannot return "no plaques" (0.00 with defaults);
  - DNA gel sizing with an unnamed ladder on a short run;
  - a plate reader saturation ceiling that drops modern-reader data;
  - one-photon calcium ROI detection.

## Findings, by cause

### A. The agent harness (affects every assay)
1. **The Claude provider loses the model's native tool calls when web search is off** (the default)
   (`benchanalyst/providers.py`, `claude_command` / `_run_cli`, about lines 303-339).
   - The CLI is run with `--output-format json`, so only the final result comes back. When the model calls
     `custom_step`, `finish`, `qpcr_relative_expression`, … natively instead of in the JSON envelope, the CLI answers
     "No such tool available" and the call is lost.
   - The salvage in `CLIChatClient.create` works only on the stream-json path (web on).
   - The model then tells the scientist that the tools are missing and stops (`reason: no_tool_calls`).
   - Shipped runs that died this way: IHC r1, western blot r1, qPCR s5d in r1 and r2. Others (plate reader r1,
     calcium, survival…) lost turns.
   - Fix as tested: always use stream-json and parse it with `_stream_result` (`agent_patched.py`). After the fix, 18 of
     18 runs finished.
2. **A harness action removes real cells.** `calcium.rois_not_cells` carries a `harness_action` ("re-run calcium_traces
   with remove_rois=flagged … Do this instead of acknowledging the finding").
   - On one-photon miniscope data the shape checks (`no_soma_in_mean_image`, neuropil) flag ROIs that are mostly real
     cells: 31 of 35 flagged ROIs are authors' cells (module analysis).
   - In both arms the agent removed 51 of 92 ROIs. The patched run then wrote out only the kept ROIs, and its recall
     fell from 0.38 to 0.18.
3. **Write-table tools cannot reshape.** `multiplex_write_table` has no "first well" option; the bulk, western and
   multiplex writers refuse the sheet's column names until renamed.
   - Agents fall back to unvalidated `custom_step` code (plate reader, bulk, qPCR) or write a format the sheet did not
     ask for (multiplex `A3;A4`).
   - Typed lane indices are refused as "hand-written numbers" (western blot r1).

### B. Environment / input formats
4. **Compressed TIFFs.** `imagecodecs` is not a dependency (`pyproject.toml` `ihc` extra), so LZW TIFFs fail in
   `ihc.py` / `ihc3d.py`. Phenix, many Opera / ImageXpress exports and OME-TIFFs are LZW-compressed. `westernblot.py`
   already has a Pillow fallback; the image loaders do not.
5. **Count tables from different genomes are merged silently.** `bulkrna.py:505` outer-joins the featureCounts tables
   and fills missing values with 0.
   - The agent then fitted one NB GLM over both strains (36 samples, pooled dispersion), although the sheet said to
     analyse the strains separately.
   - Result: 1,492 "up" genes where the paper reports 16. Needed: a finding when gene sets are disjoint between files,
     and per-batch DE.
6. **Plate layouts.** No plate tool reads the common Excel layout with doses in rows and OD replicates in columns
   (no plate map), so the agent wrote its own 4PL in a custom step.
7. **Multi-plate qPCR plate maps** are keyed by the bare well (`qpcr.py` about line 364), so plate 4 A01 and plate 7
   A01 collide.
8. **Bare MILLIPLEX / Belysa xPONENT exports** with no expected-concentration block classify no well as a standard
   until per-analyte standards are passed; `Standard\d+`, `Background0`, `Control\d+` names are not used.
9. **Survival input names:** `efs_months`, `pfs`, `*_months` are not time aliases (`survival.py:87`). Units are
   hard-coded as days and animals (`survival.py` about lines 936 and 1124). "SOC" / "standard of care" is not
   recognised as the control arm (`survival.py:61`).

### C. Analysis methods
10. **scRNA annotation (PBMC):** ARI 0.33 against the authors' 15 types.
    - 1,234 B / T cells were called "skeletal muscle fiber" / "slow muscle cell". `tissue_tags('blood')` is empty
      (`scrna_reference.py` TISSUE_WORDS), so muscle types are allowed in blood.
    - An unsupported suggestion is accepted under its plain name when no supported cluster shares it
      (`scrna.py` about lines 1765-1768).
    - There are no T-memory, dendritic-cell or CD8 subsets. CD8 T came out at 1.7% vs 6.6%, and the paper's CD4
      effector-memory effect cannot be tested.
11. **DAB object counting** (`ihc_objects.py` about line 424): per-image Otsu, a 0.1 OD floor and an 8 µm default
    diameter.
    - On plaque-free tissue the module counts about 5,200 specks/mm² (HALO: 0). Plaque sizes chosen post hoc gave
      0.34.
    - The patched agent chose a batch threshold (0.46 OD) and a 200 µm² floor itself, correctly found zero plaques in
      the 2 plaque-free donors, and reached 0.57.
12. **Mixed models report a converged fit as failed** (`stats.py:251`).
    - statsmodels warns "failed to converge … Retrying with lbfgs" and then converges, but any warning containing
      "converge" marks the fit as failed.
    - `tumour_mixed_model` then falls back to a random intercept only, with p-values that are too small
      (Fulv_Trast × day: p 0.004 instead of 0.020). Reproduced here on the task data.
13. **Plate reader saturation.** `DEFAULT_READER_MAX["absorbance"] = 3.5` (`platereader.py:85`) drops every 48-h well
    of a BioTek EPOCH dataset (OD 4.1-4.2).
    - When every vehicle well is gone, `dose_response` raises "no usable vehicle" (`platereader.py` about line 1208)
      instead of warning. With reader max 4.5 the module scores 0.83.
14. **Bulk DE method.** There is no edgeR quasi-likelihood F-test (`bulkrna.py:56`, `DE_METHODS`).
    - The NB Wald test calls extra genes on low-count data (FNV strain F1 about 0.6).
    - Genes with an all-zero group get log2FC ±15-17 instead of a prior-count shrunk value.
15. **Gel sizing.**
    - An unnamed ladder on a short run is anchored with the top visible band as the ladder's largest size, which
      inflates sizes 1.5-1.7×. The conservative findings (`gel.ladder_ambiguous`, `non_quantitative`) are good.
    - The ladder list has gaps: `neb_100bp` has no sizes, and there is no Takara DL2000.
16. **Western blot:**
    - no rotate or crop step (film scans rotated 90° cannot be used);
    - automatic lane counts over-segment faint membranes (10-25 lanes on 4-lane blots).

    The saturation guard flagged exactly the membranes whose densitometry the authors later withdrew; that is a
    correct refusal, though it scores low.
17. **3-D nuclei:** touching nuclei in dense colonies merge (fov_3 F1 0.73), and volumes are 13% larger than the
    authors'.
18. **IF:** nuclei counts are +6% (border nuclei kept). The nuclear/cytoplasmic ratio is 9% low, because the
    cytoplasm is a ring rather than a propagated whole cell.
19. **Flow:**
    - no cut-off taken from an FMO / control tube (mean + k·SD);
    - no density-fraction scatter gate;
    - `auto` gating fails every sample when one tube has no valley;
    - `fixed-flow` looks for valleys on the linear scale (`pipelines.py` about lines 33-39).

    With its own scatter gates the agent's % live is 4-7 points high.
20. **ELISA:** a 4PL top asymptote of 14 OD (maximum observed 2.4) is not flagged. Unknowns come out about 22% above
    SoftMax Pro's on an unsaturated top standard.

## Improvement plan (in priority order; each item: where, and done when)

**P0: the agent's reliability (small changes, largest effect)**
1. **Native-call salvage in every provider mode.** `providers.py`: use stream-json and `_stream_result` whether or not
   the web is on, and add a test with a recorded refused native call. *Done when:* this suite's shipped arm finishes
   ≥ 35 of 36 runs, with no "No such tool available" in any trajectory. Tested here: 18 of 18, mean 0.61 → 0.69.
2. **`imagecodecs` in the `ihc` extra** (and `uv.lock`), plus a Pillow fallback in `ihc.py` / `ihc3d.py` like the one
   in `westernblot.py`. *Done when:* `if_jump_cpjump1_2024` loads in the shipped app; a test reads an LZW TIFF.
3. **Mixed-model convergence.** `stats.mixed_model`: trust `fit.converged`, treat "Retrying … lbfgs" as a note,
   record the random structure used, and warn on fallback. *Done when:* the SynergyLMM data keep the random slope and
   Fulv_Trast × day gives p ≈ 0.020.
4. **Harness actions must not delete data on a heuristic.** Turn `calcium.rois_not_cells` into a warning when the
   recording looks one-photon (or always ask), and relax the soma and neuropil checks for one-photon movies.
   *Done when:* `calcium_zaki2024` keeps ≥ 90% of the authors' cells that the module found.

**P1: wrong numbers in common lab situations**
5. **Bulk RNA-seq.**
   - A finding when count files have disjoint gene sets; DE per strain / batch by default.
   - An edgeR-QL method.
   - Prior-count log2FC for all-zero groups.

   *Done when:* the agent's `bulk_cosi2025` ≥ 0.8 and FNV F1 ≥ 0.85.
6. **scRNA for blood.**
   - A blood/PBMC tissue tag that excludes solid-tissue types.
   - Never accept an unsupported suggestion under its plain name.
   - PBMC subset panels: CD4/CD8 naive/CM/EM/TEMRA, MAIT, γδ, cDC1/cDC2/pDC, CD56bright/dim.

   *Done when:* ARI ≥ 0.6 on `scrna_binvignat2024` and no muscle labels, checked on development data only, with the
   confirmatory sets untouched (house rule, TODO.md).
7. **Plate reader.**
   - Reader-specific maximum (or inferred from the data) instead of 3.5 OD.
   - A warning, not an abort, when vehicle wells are saturated.
   - A reader for dose-in-rows Excel layouts.

   *Done when:* `platereader_zhou2025` module ≥ 0.8 and the agent uses `plate_dose_response`, not a custom step.
8. **DAB object counting.**
   - A deposit/plaque preset (15-50 µm).
   - A batch or background-referenced threshold that can return zero.
   - Second-chromogen handling.

   *Done when:* `ihc_seaad_6e10_2024` module ≥ 0.6, with plaque-free donors < 10/mm².
9. **Table writers that reshape.** Rename / select columns and "first of a replicate list" in every `*_write_table`,
   so agents stop writing custom steps to format output.

**P2: features and robustness**
10. **Flow.** A cut-off from a control tube, a density-fraction gate, `auto` that skips tubes without a valley, and an
    asinh transform in `fixed-flow`. *Done when:* the module without author coordinates ≥ 0.9 on `flow_schorling2026`.
11. **qPCR, multiplex and survival inputs.**
    - qPCR: plate maps keyed by (plate, well).
    - Multiplex: classify `Standard\d+` / `Background0` / `Control\d+` names in xPONENT exports.
    - Survival: time aliases (`*_months`, `efs`, `pfs`), units from the data, more control-arm names, "patients" for
      clinical data.
12. **Gel.** Fill the ladder table (`neb_100bp`, Takara DL2000); try several candidate ladders or use `top_band_bp`
    rather than anchoring the top visible band.
13. **Western blot:** rotate/crop before lane finding, and lane counting that holds on faint membranes.
    **3-D:** better splitting of touching anisotropic nuclei.
    **IF:** a border-nucleus option and a propagated-cell cytoplasm.
14. **ELISA:** a finding when the fitted top asymptote ≫ the maximum OD or EC50 > the top standard.
15. **In vivo synergy** (Bliss/HSA on growth rates), with the SynergyLMM data as its test.

**Evaluation itself**
16. Rerun this suite after P0: 3 runs per task, shipped code, so the agent column has error bars. Add Opus and the
    local Qwen model as arms.
17. Upgrade the weak references:
    - ELISA: a recent paper with a concentration table, on Zenodo/figshare (blocked here);
    - multiplex: compare with a paper, not Belysa;
    - proteomics: a mixed-species benchmark with known ratios;
    - western blot: a published, not withdrawn, densitometry.
18. **A small `pmc-oa-opendata` S3 helper** in `eval/`. PMC open-access packages, including supplementary source
    data, are reachable on S3 even where Zenodo, figshare and GEO are not. The plate reader and gel tasks came from
    there.

## Caveats
- **Exploratory, not registered.** One paper per assay type, 2 shipped runs and 1 patched run per task. A difference
  of a few points between arms is within run-to-run variation (gel: 0.33 vs 0.67 between repeats).
- **Several references are another program's output, not a number printed in the paper:**
  - CellProfiler (IF), HALO (IHC), Minian (calcium), Belysa (multiplex);
  - the authors' FlowCal notebook (flow) and edgeR tables (bulk);
  - reconstructed KM data (KEYNOTE-689);
  - figure-read values (proteomics);
  - withdrawn densitometry (western blot).
- **Two references are not recent:** ELISA is a 2019 fallback, and the hiPSC 3-D set is 2023. No recent ELISA with raw
  ODs was reachable.
- **Not held out.** The task builders saw the papers' numbers before running. Parameters were fixed from methods text
  before comparison and not tuned. Post-hoc variants (`*_module_readermax`, `*_posthoc`, `*_module_plus`,
  `*_module_auto`) are kept apart from the module column.
- **Lenient scorer fixes after the first runs, applied to every arm:**
  - multiplex accepts `A3;A4`;
  - western blot normalises `Figure8` / `pCAD/totalCAD` spellings.

  Module scores were unchanged by both.
- **Network.** The sandbox could not reach Zenodo, figshare, GEO, EBI/PRIDE, Mendeley, CRAN or Bioconductor. Better
  candidates on those hosts are listed in each script's notes. Data came from GitHub, public S3 (CELLxGENE census,
  cellpainting-gallery, DANDI, Allen, SEA-AD, PMC OA) and PyPI.
- **Model.** The patched arm also had `imagecodecs`. Its gains on IF come from that; its gains on qPCR and IHC come
  from the provider fix.

## Reproduce

    RP_SCRATCH=/path/to/scratch            # downloads, task folders, runs (outside the repo)
    for t in eval/recent_papers/*_20??.py eval/recent_papers/elisa_softmaxpro.py; do
      PYTHONPATH=. .venv/bin/python $t fetch && PYTHONPATH=. .venv/bin/python $t build && PYTHONPATH=. .venv/bin/python $t module
    done
    .venv/bin/python eval/recent_papers/run_agent.py run --reps 2 --jobs 2           # shipped agent arm
    .venv/bin/python eval/recent_papers/run_agent.py run --patched --jobs 2          # exploratory arm (install imagecodecs first)
    .venv/bin/python eval/recent_papers/summarize.py                                 # the table above; results/summary.csv

qPCR has three sub-panels (`$RP_SCRATCH/tasks/qpcr_nugent2025/{s4a,s5c,s5d}`). Each is run with `bioanalyst analyze`.
The three `qpcr_groups.csv` files are stacked into one folder (with a `panel` column), and that folder is scored with
`qpcr_nugent2025.py score`. Per-run JSONs, with every quantity, reference, value and source, are in
`eval/recent_papers/results/`.
