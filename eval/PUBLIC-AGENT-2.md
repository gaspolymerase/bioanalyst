# The agent on public real data, second suite (planned 2026-12-04, runs overnight to 2026-12-05)

`eval/PUBLIC-AGENT.md` ran the real model on the 7 tier-2 public tasks (qPCR, plate reader, western blot,
immunofluorescence). Seven more assays had module-only evidence, checked without the model in
`eval/PUBLIC-VALIDATION.md`: survival, multiplex immunoassays, DNA gels, bulk RNA-seq, proteomics, 3-D z-stacks and
calcium imaging. This suite runs all 14 through the whole agent, in two parts:

- **Item 1:** BenchAnalyst with the real model. Running the seven new tasks this way moves those assays from
  "tools only" (tier 3) to "real model, checked against published values" (tier 2).
- **Item 2:** Claude Code on the same task folders, scored by the same scorers, as an exploratory head-to-head.

    .venv/bin/python eval/public_agent_suite2.py build        # SCR/tasks/<task>/: data + task.md (no answers)
    .venv/bin/python eval/public_agent_suite2.py selfcheck    # module-only fake runs of the 7 new tasks, scored
    BENCH_ROOT=~/Code/cs2680-eval-v1.8-rc1/project .venv/bin/python eval/public_agent_suite2.py run   # item 1
    bash eval/chain_cc_public.sh                              # item 2 (sequential; started by hand)
    .venv/bin/python eval/public_agent_suite2.py score        # both arms -> eval/results/2026-12-05-public-agent-v18/

Here SCR is `~/Code/cs2680-scratch/public-agent-v18`. Item 1 runs in `eval/chain_overnight_1205.sh`, after the Qwen4
ablation releases the GPU.

## Settings

| | BenchAnalyst (item 1) | Claude Code (item 2) |
|---|---|---|
| code | frozen eval-v1.8-rc1 (`~/Code/cs2680-eval-v1.8-rc1`; its `benchanalyst/` is identical to main's on 2026-12-04) | the eval-v1.1 runner (`baselines/run_claude_code.sh`), outside any repository |
| model | Qwen3.6-35B-A3B NVFP4 on one cluster GPU (the model of every registered result) | the user's Claude Code subscription |
| runs | batch mode (`benchanalyst analyze`), seeds 1001-1003, temperature 0.7, top_p 0.8, 100-minute limit, 3 at a time; connection failures set aside and re-run | 3 per task, sequential; the prompt is `task.md`; a usage-limited run is moved to `infra_failed_limit/` and re-run |
| Python | its own frozen environment | the frozen eval-v1.1 venv (numpy, scipy, pandas, scikit-image, statsmodels, scikit-learn, tifffile, scanpy); package downloads are blocked during the runs (`PIP_NO_INDEX`, `UV_OFFLINE`), so that environment is not changed |

## Tasks, outputs and scoring

**The tier-2 tasks** (`qpcr_yuan2006`, `qpcr_livak2001`, `plate_gdsc2_del`, `plate_bca`, `plate_dualluc`,
`wb_licor_cparp_lot2`, `if_bbbc013_wortmannin`) reuse `public_agent_suite.py`'s sheets and scorers unchanged.

**The new tasks.** The data are taken from `~/Code/cs2680-scratch/demo-real/` (data files only: never the sibling `demo-real-answers/`,
`experiment.md` or `SOURCE.md`). Each sheet names its output files and columns and holds no expected values.

| task | data | output files | scored against | module-only, same scorer (self-check) |
|---|---|---|---|---|
| `survival_lung` | R `survival` `lung`, 228 patients | `medians.csv` (sex, n, events, median, CI), `tests.csv` (log-rank, Cox HR women vs men with CI and p, PH test p) | R's printed values (16 checked: medians and CIs, n, events, chi-sq 10.33, p 0.00131, HR 0.588 (0.424-0.816), Cox p 0.0011-0.0015) | 16 / 16 |
| `multiplex_drlumi` | drLumi xPONENT 3.1 export, 30-plex | `cytokines.csv` (sample, analyte, conc, status), `analytes.csv` | xPONENT's own concentrations (Result block): ratio on pairs where the vendor gives a number and the run says `ok`; vendor-censored values called `<LLOQ`. The sheet asks for own fits, not copies of xPONENT's numbers | 1,471 pairs, 88.3% within 20%, median ratio 1.026; censored 186 / 186 (as PUBLIC-VALIDATION section 8) |
| `gel_gelgenie` | GelGenie gel 0_Thermo (8-bit) | `bands.csv` (lane, band, migration_px, size_bp, uncertainty_bp) | the band's true size: every lane holds the 1 Kb Plus ladder, so each band's identity comes from its lane's own ladder alignment (matched by lane and row within 2 px; the lane numbering offset that matches most bands is chosen). Secondary: nearest ladder size, which needs no position but caps the error at half a ladder step. The sheet names the edge ladder lanes and does not say the samples are ladder | 174 bands, 98.3% within 10%, median error 1.04% (as section 9) |
| `bulkrna_pasilla` | pasilla counts + sample sheet | `de_results.csv` (gene, log2fc, p, FDR), `summary.csv` | DESeq2 vignette counts (1,069 at padj < 0.1, 853 at < 0.05); the knocked-down gene's FDR and rank; Jaccard with the module's NB GLM and limma-voom calls; log2FC of the 10 genes the vignette prints | default limma-voom: 971 at FDR < 0.1 (-9% vs DESeq2), Jaccard 0.81 with the NB GLM, pasilla log2FC -1.89 |
| `proteomics_hye` | MaxDIA SCIEX HYE `proteinGroups.txt` | `proteins_de.csv` (protein, log2fc, p, FDR, imputed), `summary.csv` | the known mix: log2(A/B) human 0, yeast +1, E. coli -2 (species from the table's protein IDs); share called at FDR 0.05; observed false discovery proportion (human calls + wrong direction) | medians +0.031 / +1.042 / -1.982; called 6.8 / 67.9 / 79.4%; FDP 0.10 (as section 11) |
| `zstack_bbbc024` | 6 BBBC024 stacks (3 dispersed, 3 clustered), OME-TIFF | `summary.csv` (stack, nuclei, mean volume), `labels3d/<stack>.npz` | truth label stacks: count error (20 per stack), F1 at IoU 0.5 (one-to-one), mean volume vs truth | 6 / 6 exact counts, F1 1.0, volumes -4% (as section 5) |
| `calcium_neurofinder` | Neurofinder 00.00 crop (256 x 256 px, 1,800 frames) | `rois.csv` (roi, y, x, area), `summary.csv` | the 99 annotated regions with their centroid in the crop: one-to-one centroid match within 5 px (Neurofinder's rule): recall, precision | 51 ROIs, 22 matched: recall 0.22, precision 0.43 (all 3,024 frames in section 7: 26 of 95, 0.27 / 0.54) |

All seven scorers reproduce the module-only numbers of `PUBLIC-VALIDATION.md` when given the module's own outputs
(`SCR/ref/selfcheck.json`). The Claude Code adapter's smoke run on `survival_lung` (54 s) matched all 16 R values.

## Caveats

- **Not held out.** These datasets were used to develop and fix the modules (`PUBLIC-VALIDATION.md`). Item 1 shows
  whether the agent reaches the module's numbers on real files without help. It does not estimate how often it would
  on new data.
- **Item 2 is exploratory development data for both sides,** not a registered comparison. Some published results
  (R's `lung` output, the DESeq2 vignette, Livak 2001) are widely reproduced, and a frontier model may know them.
- **The sheets set the analysis plan where the lab would** (e.g. the comparison, the control group). Where several
  methods are defensible (limma-voom or an NB GLM for pasilla; the imputation choice in proteomics), the scorers
  report agreement with each rather than one "right" number.
