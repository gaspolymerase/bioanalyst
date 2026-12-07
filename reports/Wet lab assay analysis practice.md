# Judgement calls decide wet-lab assay results

Published wet-lab analysis is a small standard core of curve fits, normalisation arithmetic, segmentation and count models, wrapped in judgement calls. Those judgement calls, not the fits, decide whether results reproduce. Documented cases put numbers on this:

- One western blot quantified by different common densitometry procedures gave p-values from 0.000013 to 0.76 ([Gassmann et al. 2009](https://doi.org/10.1002/elps.200800720)).
- 110 laboratories gated the same nine flow files and reported responses for one donor anywhere from 0 to 1% ([McNeil et al. 2013](https://pmc.ncbi.nlm.nih.gov/articles/PMC4443815/)).
- Twelve ΔF/F baseline-and-threshold rules changed calcium event frequency up to 50-fold and disagreed on the direction of a drug effect ([Neugornet et al. 2021](https://doi.org/10.3389/fnins.2021.620869)).
- Five drug-screening centres given identical cells, drugs and protocol first disagreed up to 200-fold on drug sensitivity ([Niepel et al. 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6700527/)).

Across all fifteen assay families that BenchAnalyst supports, the same five errors recur:

1. Counting cells, wells, lanes or tumours as independent replicates.
2. Normalising to a control that the treatment itself moves.
3. Mishandling values outside the measurable range.
4. Making judgement calls silently.
5. Reporting too little for anyone to reproduce the analysis.

An analysis agent's gap is therefore mostly a decision layer around fits it already has, not new fitting methods. That layer has five parts: QC detectors, a model of the experimental unit, statistics that handle censored values, thresholds anchored to controls, and sensitivity analysis over the contested choices.

For evaluation, tasks that name the method measure only whether the agent can follow a procedure. They saturate, and they produce ties that add no power to a paired comparison. On CORE-Bench Hard an automatic grader scored the same agent runs at 77.8%, against 95.5% under manual review, because it rejected valid alternative routes ([HAL](https://hal.cs.princeton.edu/corebench_hard)). Benchmarks should instead:

- state only the scientific question;
- grade against the spread of results from several defensible methods;
- plant defects next to clean twin datasets that contain none;
- include questions the data cannot answer;
- draw on data released after the model's training cutoff, or on data with designed ground truth.

Public raw data tied to published results are plentiful for cytometry, imaging, omics and dose-response. They are scarce for ELISA, multiplex, luciferase, BCA protein assays and genotyping gels, so synthetic tasks with planted defects remain the practical route for those.

## Five errors recur in every assay family

**Inflating the unit of analysis is the most pervasive error.** Lazic showed that with 10 observations per group and an intraclass correlation of 0.30, treating nested observations as independent gives a false-positive rate of 37% rather than 5%. In his worked example, counting 20 measurements from two rats as n = 20 turned p = 0.287 into p = 2.7×10⁻⁷ ([Lazic 2010](https://doi.org/10.1186/1471-2202-11-5)). Other surveys agree:

- Nested designs appeared in 53% of 314 neuroscience papers, and ignoring the nesting pushes false-positive rates up to 80% ([Aarts et al. 2014](https://doi.org/10.1038/nn.3648)).
- Of 200 studies that treated parents and measured offspring, only 22% replicated the correct entity, and 46% pseudoreplicated ([Lazic et al. 2018](https://doi.org/10.1371/journal.pbio.2005282)).
- Counting each cell as n "can easily result in false-positive rates of >50%" ([Lord et al. 2020](https://doi.org/10.1083/jcb.202001064)).

The error takes a different form in each assay: cells in flow and imaging, technical wells in plate assays and qPCR, lanes and repeat blots in westerns, cells instead of donors in scRNA-seq, and bilateral tumours in xenografts. In calcium imaging it is neurons pooled across mice, where simulated tests on nested data gave false-positive rates above 45% ([Saravanan et al. 2020](https://pmc.ncbi.nlm.nih.gov/articles/PMC7906290)).

**Normalising to a control the treatment moves is the second.** Nearly every assay divides by an internal reference and assumes the treatment leaves it alone. Documented failures:

- Co-expressed GATA-4 or GATA-6 raised Renilla control-reporter expression 2–8-fold ([Ho & Strauss 2004](https://pmc.ncbi.nlm.nih.gov/articles/PMC416485)).
- GAPDH varied more than 30-fold across blood samples used as a qPCR reference ([Dheda et al. 2004](https://www.tandfonline.com/doi/10.2144/04371RR03)).
- β-actin fell 19.3% in mouse spinal cord from a model of spinal muscular atrophy (SMA), while total protein changed by 1.8% ([Eaton et al. 2013](https://doi.org/10.1371/journal.pone.0072457)).
- A threefold change in cell division time moved an IC50 100-fold, while the proliferation-corrected GR50 barely changed ([Hafner et al. 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4887336/)).

A statistical variant sets every control to 100% and tests treated values against a group with zero variance. PLOS ONE editors retracted a western-blot paper in 2025 for this, combined with counting repeat lanes and blots as independent ([PLOS ONE Editors 2025](https://doi.org/10.1371/journal.pone.0328649)).

**The other three errors concern out-of-range values, silent choices and thin reporting.** Values beyond the measurable range are routinely extrapolated or replaced by a fixed value. Examples are IC50s that the tested concentrations never bracket, concentrations below the lowest calibrator, saturated bands, OD above the linear regime, and tumours below caliper resolution. Substituting half the detection limit is biased once more than 5–10% of values are censored ([Lubin et al. 2004](https://doi.org/10.1289/ehp.7199)), and Helsel calls substitution "generally... unacceptable in scientific research" ([Helsel 2006](https://doi.org/10.1016/j.chemosphere.2006.04.051)).

Each of the opening examples (densitometry, gating, ΔF/F baselines, multi-centre screening) is the effect of one undisclosed choice. A related logical error is concluding that two effects differ because one is significant and the other is not: 79 of 157 relevant neuroscience articles did so ([Nieuwenhuis et al. 2011](https://doi.org/10.1038/nn.2886)).

Reporting is too thin to audit:

- 95% of papers that used ANOVA did not say which ANOVA they ran ([Weissgerber et al. 2018](https://doi.org/10.7554/eLife.36163)).
- The data needed to compute effect sizes were public for 4 of 193 cancer-biology experiments selected for replication ([Errington et al. 2021b](https://doi.org/10.7554/eLife.67995)).
- An audit of 551 papers had to drop western-blot replicate reporting from its questions because reporting "was too poor to obtain reliable data" ([Kroon et al. 2022](https://doi.org/10.1371/journal.pbio.3001783)).

These five errors make a natural backbone for both agent guardrails and benchmark defects. The per-assay sections below show what each looks like in practice.

## Cytometry and immunoassays turn on gates, curves and censored values

### Flow cytometry: gate placement drives most between-lab variance

**Workflow and judgement.** Published flow analyses share an order:

1. Remove acquisition anomalies such as clogs and flow-rate changes.
2. Compensate or spectrally unmix.
3. Apply a display transform.
4. Gate hierarchically: debris, singlets, live cells, lineage, then subsets.
5. Place positivity gates from fluorescence-minus-one (FMO) or unstimulated controls.
6. Report frequencies with an explicit denominator, or as absolute counts.

Several of these steps now have standard tools or settled advice:

- **Acquisition QC.** PeacoQC filtered every anomaly type across flow, mass and spectral data, where flowAI, flowClean and flowCut each failed on at least one ([Emmaneel et al. 2022](https://doi.org/10.1002/cyto.a.24501)).
- **Spillover estimation.** How spillover is estimated from single-stain controls "had remained essentially unchanged since its inception" until AutoSpill introduced robust regression. AutoSpill can also treat autofluorescence as an extra dye ([Roca et al. 2021](https://doi.org/10.1038/s41467-021-23126-8)).
- **Transforms.** Transforms are a quiet judgement call. Conventional arcsinh cofactors are 150 for fluorescence and 5 for mass cytometry ([HDCytoData vignette](https://bioconductor.org/packages/release/data/experiment/vignettes/HDCytoData/inst/doc/HDCytoData_package.html)), and the transform choice changes where automated gates land ([Finak et al. 2010](https://pmc.ncbi.nlm.nih.gov/articles/PMC3243046/)).
- **Controls.** Isotype controls for setting positivity have been argued against since 1998 ([Keeney et al. 1998](https://pubmed.ncbi.nlm.nih.gov/9879645/)), although which controls to use is still "a matter of some debate" ([Maecker & Trotter 2006](https://doi.org/10.1002/cyto.a.20333)).
- **High-dimensional workflow.** High-dimensional studies run FlowSOM clustering, optional manual merging, UMAP plots and heatmaps. They then test abundance with generalised linear mixed models (GLMMs) on per-sample cluster counts and marker expression with linear mixed models (LMMs) ([Nowicka et al. 2017](https://doi.org/10.12688/f1000research.11622.3)). FlowSOM, PhenoGraph and X-shift repeatedly rank near the top against manual gates ([Weber & Robinson 2016](https://doi.org/10.1002/cyto.a.23030)).

Gate placement is where analysts diverge most:

- In the 110-lab intracellular cytokine staining (ICS) panel, gates set too far from the negative population produced false positives in 64% of labs, against 11% with adequate gates. Harmonising the gating strategy shrank the between-lab SD 2.5–25-fold and cut the share of labs reporting two or more false positives from 23% to 9% ([McNeil et al. 2013](https://pmc.ncbi.nlm.nih.gov/articles/PMC4443815/)).
- Across nine Human Immunology Project Consortium (HIPC) sites, within-site CVs were 43–94% lower than between-site CVs. Central manual gating reduced cross-site CV for nearly all populations, and automated gating matched central manual gating with little bias ([Finak et al. 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4748244/)).
- Five human raters gating the same mass cytometry (CyTOF) data agreed with pairwise Cohen's κ of only 0.42–0.86. One defined 39 subsets and another 24 ([Liu et al. 2024](https://pmc.ncbi.nlm.nih.gov/articles/PMC11630031/)).

**Documented errors.** Compensation errors are unavoidable and are worst for red and far-red dyes with large spillover. They pile events up against the axis, look like undercompensation, and "can easily lead to incorrect conclusions" ([Roederer 2001](https://pubmed.ncbi.nlm.nih.gov/11746088/)). The number of collected events was a key source of between-lab variability in an ICS quality-assurance programme ([Jaimes et al. 2011](https://pmc.ncbi.nlm.nih.gov/articles/PMC3003767/)).

Three statistical errors recur:

- **Wrong unit.** The donor or animal is the unit of replication, not the event.
- **Compositional frequencies.** Frequencies within a parent sum to a constant, so sibling populations cannot change independently. Standard tests mishandle the correlation that this creates ([Yoo et al. 2022](https://pmc.ncbi.nlm.nih.gov/articles/PMC12176406/)).
- **Uncorrected multiplicity.** Testing dozens of populations needs false-discovery-rate control, which diffcyt and cydar build in ([Weber et al. 2019](https://doi.org/10.1038/s42003-019-0415-5); [Lun et al. 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC6155493/)).

Batch effects can decide a result. The widely reused Krieg anti-PD-1 CyTOF data were acquired on two days, with a strong batch effect that any analysis must model ([HDCytoData documentation](https://rdrr.io/github/lmweber/HDCytoData/man/Krieg_Anti_PD_1_SE.html)).

**Reporting.** MIFlowCyt defines minimum metadata ([Lee et al. 2008](https://doi.org/10.1002/cyto.a.20623)). OMIP articles (Optimized Multicolor Immunofluorescence Panels) publish validated panels with their gating strategies ([Roederer & Tárnok 2010](https://doi.org/10.1002/cyto.a.20959)). FCS 3.2 and Gating-ML 2.0 standardise data and gate exchange ([Spidlen et al. 2015](https://pmc.ncbi.nlm.nih.gov/articles/PMC4874733/)).

Papers typically show:

- a gating-strategy figure;
- per-sample dot plots of % of parent, or counts per µL, by group;
- for high-dimensional data, UMAPs coloured by cluster with marker-by-cluster heatmaps.

FlowRepository, the MIFlowCyt-annotated repository tied to publications, showed a banner suspending creation of new experiments in December 2026 ([FlowRepository](https://flowrepository.org/)).

**Agent gaps and benchmarks.** BenchAnalyst has compensation, transforms, threshold and 2-D gates, Gaussian-mixture clustering and frequencies. It still lacks:

- acquisition QC;
- default singlet and viability gates;
- spillover estimation from single-stain controls;
- platform-aware transform parameters that are logged;
- gates anchored to controls and applied identically to every file from a donor;
- flags for insufficient event counts;
- FlowSOM metaclustering;
- per-sample GLMM or log-ratio tests with FDR control and batch covariates;
- Gating-ML export.

Three tasks are strong candidates for question-only benchmarks:

- **Krieg data.** Recover from the Krieg data that the baseline frequency of CD14+CD16−HLA-DRhi monocytes predicts anti-PD-1 response, a finding the original confirmed in a blinded cohort ([Krieg et al. 2018](https://doi.org/10.1038/nm.4466)). The two-day batch is the trap.
- **FlowCAP-I.** Reproduce FlowCAP-I manual gates. The best single method reached mean F 0.89 and an ensemble 0.92, while eight human analysts "varied widely, especially for small populations" ([Aghaeepour et al. 2013](https://pmc.ncbi.nlm.nih.gov/articles/PMC3906045/)).
- **HIPC.** Recompute HIPC central-gating frequencies from the ImmuneSpace files ([ImmuneSpace Lyoplate](https://www.immunespace.org/project/HIPC/Lyoplate/begin.view)).

The grading tolerance should follow the documented human spread. Inter-lab CVs of 17–44% for ICS ([Maecker et al. 2005](https://doi.org/10.1186/1471-2172-6-13)) make 20–40% relative disagreement on small populations defensible. Major lineages such as CD3, CD4 and CD8 should agree much more tightly.

### ELISA: ICH M10 already turns half the judgement calls into rules

**Workflow and judgement.** Ligand-binding assays fit a standard curve. The "currently accepted reference model" is a weighted four-parameter logistic (4PL) ([Findlay & Dillard 2007](https://doi.org/10.1208/aapsj0902029)), and a 5PL "can dramatically improve the accuracy of asymmetric assays" ([Gottschalk & Dunn 2005](https://doi.org/10.1016/j.ab.2005.04.035)).

The ICH M10 guideline converts much of the remaining judgement into rules ([ICH M10](https://database.ich.org/sites/default/files/M10_Guideline_Step4_2022_0524.pdf)):

- **Calibrators.** At least six non-zero calibrators, plus a blank that is excluded from the fit.
- **Back-calculation.** Calibrators must back-calculate within ±20% (±25% at the lower and upper limits of quantification, LLOQ and ULOQ), and at least 75% must pass.
- **Failing calibrators.** A failing calibrator is dropped and the curve refitted. If it is an end calibrator, the range shrinks and affected samples are re-assayed.
- **QCs.** Every plate carries QC samples. At least two-thirds overall, and at least half at each level, must fall within ±20%.
- **Dilution.** Dilution linearity must hold within ±20% across at least three dilutions, with an undiluted hook-effect check.
- **Parallelism.** CV across at least three dilutions of a real sample must be at most 30%.

Under M10, the LLOQ and ULOQ are the extreme calibrators that pass these criteria, not the blank mean plus 3 SD. Blank-based limits are a separate CLSI concept: limit of blank (LoB) = mean blank + 1.645 SD, and limit of detection (LoD) adds 1.645 SD of a low sample ([Armbruster & Pry 2008](https://pmc.ncbi.nlm.nih.gov/articles/PMC2556583/)).

Still contested:

- **Weighting function.** No primary source prescribes 1/y over 1/y².
- **Duplicate-CV cut-offs.** 15% and 20% are lab conventions with no authoritative source.
- **Spike-recovery windows.** Usually 80–120% ([Andreasson et al. 2015](https://pmc.ncbi.nlm.nih.gov/articles/PMC4541289/)).
- **Values below the LLOQ.** Above all, what to do with them.

**Documented errors.** How values below the LOQ are handled changes conclusions. Substituting LOD/2 is biased unless censoring stays under 5–10% ([Lubin et al. 2004](https://doi.org/10.1289/ehp.7199)). Uh et al. compared six methods on immunology data ([Uh et al. 2008](https://pmc.ncbi.nlm.nih.gov/articles/PMC2592244/)):

- deletion and extrapolation were biased;
- single substitution underestimated variance;
- Tobit regression worked when fewer than 30% of values were non-detects;
- multiple imputation performed best overall.

Even so, clinical-trial analysis plans still commonly replace sub-LLOQ cytokines with 0.5×LLOQ, as in this example ([NCT05458102 SAP](https://cdn.clinicaltrials.gov/large-docs/02/NCT05458102/SAP_001.pdf)).

Kits themselves fail:

- A commercial "CUZD1" ELISA actually measured CA125 and produced a false pancreatic-cancer biomarker ([Prassas et al. 2014](https://doi.org/10.1373/clinchem.2013.215236)).
- Polyclonal antibodies in irisin kits cross-reacted with non-specific serum proteins ([Albrecht et al. 2015](https://doi.org/10.1038/srep08889)).
- Five BDNF kits showed inter-assay variation of 5–20%, above the manufacturers' claims for all but one, and differed in whether they also detected pro-BDNF ([Polacchini et al. 2015](https://doi.org/10.1038/srep17989)).

Lot shifts across 65 plates over 10 months were corrected with a reference curve plus per-plate shift factors, which cut control inter-assay variability from 62.4% to under 9% ([Feng et al. 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6469750/)). Matrix effects make absolute serum or plasma cytokine concentrations "inherently inaccurate", with nonlinear, analyte-specific dilution behaviour ([Rosenberg-Hasson et al. 2014](https://pmc.ncbi.nlm.nih.gov/articles/PMC4332596/)). Heterophilic antibodies cause false results in sandwich assays ([Bolstad et al. 2013](https://doi.org/10.1016/j.beem.2013.05.011)). Plate-position effects are documented mainly in vendor notes, so their typical size is uncertain.

**Reporting.** Papers report dilution-corrected pg/mL or ng/mL. Because cytokine distributions are right-skewed, they usually log-transform or use rank tests ([Uh et al. 2008](https://pmc.ncbi.nlm.nih.gov/articles/PMC2592244/)). Other groups find log transformation "often not successful" and use Kaplan–Meier summaries and Tobit regression on ranks instead ([Ballenberger et al. 2012](https://pmc.ncbi.nlm.nih.gov/articles/PMC3482200/)).

No minimum-information standard specific to ELISA was found. Good practice reports:

- the curve model and weighting;
- the LLOQ and ULOQ;
- per-group counts below and above range;
- kit, lot and antibody format.

**Agent gaps and benchmarks.** BenchAnalyst runs a blank-subtracted 4PL with 1/y² weighting. Beyond that it needs:

- the M10 loop: back-calculate, refit, shrink the range when an end calibrator fails;
- anchor points;
- QC run acceptance and total error;
- LoB and LoD reported separately from the quantifiable range;
- censored outputs (`<LLOQ`, `>ULOQ`) that feed Tobit or multiple imputation by default, with substitution allowed only as a labelled sensitivity analysis;
- hook-effect and parallelism detectors;
- spike recovery;
- plate-map residual heatmaps and cross-plate curve-shift diagnostics;
- specificity caveats for contested analytes.

Raw plate ODs tied to published concentrations are the scarcest resource in this survey. One candidate is a Dryad SARS-CoV-2 anti-spike IgG dataset ([Dryad](https://doi.org/10.5061/dryad.69p8cz94q)). Realistic tasks are therefore synthetic plates with planted defects: a hook-effect sample, an end calibrator that fails back-calculation, 25% of one group below LLOQ, a lot shift, an edge gradient.

The question should ask whether a treatment changes the cytokine, and by how much. The grader should accept the range of answers spanned by 4PL and 5PL fits, defensible weightings, and Tobit or multiple imputation. It should fail conclusions that only hold under substitution.

### Multiplex immunoassays: patterns transfer across platforms, concentrations do not

**Workflow and judgement.** Each analyte gets its own curve, usually a 5PL on log signal, often fitted per plate. The open-source drLumi pipeline shows how many forks this hides ([Sanz et al. 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC5685631/)):

- four blank strategies: subtract (which "may oftentimes result in poor fitness"), ignore, include as a point, or constrain the lower asymptote;
- a fallback from 5PL to 4PL to an exponential model;
- exclusion of standards with standardised residual above 2;
- three methods for computing LOQ per plate.

Bead counts below 35 per region shift the median fluorescence intensity (MFI), and the vendor recommends 50 ([MilliporeSigma](https://sigmaaldrich.com/technical-documents/product-supporting/milliplex/equipment-settings-data-analysis-milliplex-multiplex-assays)), though no peer-reviewed threshold exists. Removing outlier standards in Bio-Plex Manager "may result in an extended assay working range" ([Bio-Rad Tech Bulletin 2900](https://geiselmed.dartmouth.edu/dartlab/wp-content/uploads/sites/22/2017/05/BioRadTechBulletin2900_selection_of_stds.pdf)), so dropping standards directly changes how many samples count as measurable.

A deeper fork is whether to analyse concentrations at all. With normally distributed MFI, t-tests on MFI had more power than t-tests on concentrations mapped through a 5PL, and MFI needs neither censoring nor background correction ([Breen et al. 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4886638/)).

**Documented errors.** In one dataset of 4,965 MFI values, subtracting analyte blanks made 15% of MFI values negative, and a different background procedure halved the number of out-of-range values ([Breen et al. 2015](https://doi.org/10.1016/j.cyto.2014.10.030)). A six-lab study found ([Breen et al. 2011](https://pmc.ncbi.nlm.nih.gov/articles/PMC3147360/)):

- a significant lab or lot effect for every cytokine on every kit;
- only 17 of 44 assays detectable in most samples;
- IL-6 correlation with ELISA ranging from 0.13 to 0.72.

Platforms agree on patterns, not on absolute values:

- Multiplex and ELISA correlated above 0.80 for abundant analytes, but below 0.40 for IL-6, TNF-α and IL-1β in healthy subjects ([Dossus et al. 2009](https://pubmed.ncbi.nlm.nih.gov/19748508/)).
- MSD read lower than Luminex for 13 of 16 shared cytokines ([Günther et al. 2020](https://pmc.ncbi.nlm.nih.gov/articles/PMC7546899/)).
- In COVID-19 sera, differences in detectability between Alamar, Olink and Luminex changed which analytes came out as differentially expressed ([Abe et al. 2024](https://pmc.ncbi.nlm.nih.gov/articles/PMC10948291/)).

If plates are confounded with groups, even shared controls cannot rescue the design. Stanford HIMC guidance is to balance plates by group and include plate as a covariate in group tests ([Stanford HIMC guidance](https://iti.stanford.edu:443/content/dam/sm/iti/documents/himc/Statisticalconsultation/General-Guidance-on-Single-Well-Designs.pdf)).

**Reporting and normalisation.** Papers report per-analyte concentrations with LOQs, ideally with % below LOD per group. Cross-plate correction takes one of three forms:

- bridging samples normalised by median paired differences ([OlinkAnalyze](https://cran.r-project.org/web/packages/OlinkAnalyzeVignettes/vignettes/bridging_introduction.html));
- plate as a covariate on log-MFI ([Maecker et al. 2020](https://pmc.ncbi.nlm.nih.gov/articles/PMC7891557/));
- reference-free MA normalisation ([Hong et al. 2016](https://doi.org/10.1021/acs.jproteome.5b01131)).

FDR correction across tens of analytes is required.

**Agent gaps and benchmarks.** BenchAnalyst currently fits 4PL or 5PL curves per analyte. It needs:

- bead-count QC;
- an explicit, logged blank strategy;
- a log of removed outlier standards;
- separate flags for extrapolated values (beyond the standards but inside the asymptotes) and true out-of-range values;
- per-plate LOQs;
- a log-MFI analysis arm;
- correction with nonspecific-binding (NSB) control beads;
- detection of plate–group confounding before any normalisation;
- a rule that the share of values below LOD drives the method: no special handling below about 5%, Tobit or multiple imputation up to about 30%, detect versus non-detect above that.

Unless the same kit and lot are used, multiplex benchmarks should score rank agreement, direction and significance, not pg/mL. No public xPONENT export tied to a published headline result was found. Processed subject-level cytokine data from the 10,000 Immunomes Project support comparison tasks ([Zalocusky et al. 2018](https://doi.org/10.1016/j.celrep.2018.09.021)). Semi-synthetic plates built on real example exports support planted-defect tasks: low bead counts, plate–group confounding, a hook effect.

## Plate readers and qPCR need a decision layer around the fit

### Plate-reader assays: knowing when not to report an IC50 matters more than the fit

**Dose-response workflow and judgement.** Real screens normalise to blank and vehicle and fit 3- or 4-parameter logistic curves. Two-parameter fits are not acceptable, although top and bottom may be fixed "under appropriate conditions". The NIH Assay Guidance Manual then applies rules about what may be reported ([NIH Assay Guidance Manual](https://ncbi.nlm.nih.gov/books/NBK91994)):

- The IC50 must lie inside the tested range, with data on both sides.
- The fitting error should not exceed 100% of the IC50.
- The relative IC50 (halfway between the fitted plateaus) is recommended over the absolute IC50, although papers rarely say which they report.

An absolute IC50 does not exist if the response never falls below 50% ([GraphPad](https://www.graphpad.com/support/faq/relative-vs-absolute-ic50/)). GR metrics add rules that transfer directly ([Hafner et al. 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4887336/)):

- an F-test against a flat line decides whether a curve is flat;
- the Hill slope is bounded between 0.1 and 5;
- GR50 is set to +∞ when GRinf exceeds 0.5;
- any GR50 more than tenfold above the top dose is discarded.

The Genomics of Drug Sensitivity in Cancer (GDSC) screen fits all curves jointly with a nonlinear mixed-effects model and excludes curves with RMSE above 0.3 ([GDSC documentation](https://depmap.sanger.ac.uk/documentation/datasets/drug-sensitivity/)). The judgement calls are:

- the summary metric: IC50, GR50, AUC or activity area;
- the extrapolation policy for inactive compounds;
- the viability readout.

**Dose-response errors.** IC50 and Emax are confounded by division rate. In RPE-1 cells, a threefold change in division time moved the etoposide IC50 100-fold while GR50 barely changed. A reanalysis of 2,956 IC50s found a correlation with division rate (p < 10⁻⁶⁶) that vanished when GR50 was used ([Hafner et al. 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4887336/)).

The readout itself biases results. CellTiter-Glo and direct cell counts gave GRmax values that differed by 0.61 for etoposide and 0.57 for palbociclib, and some GR50s could not be determined from ATP data at all ([Niepel et al. 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6700527/)).

Metric and extrapolation choices made two flagship screens disagree. Across 15 shared drugs and 471 cell lines, the Cancer Cell Line Encyclopedia (CCLE) and the Cancer Genome Project (CGP) agreed with a median Spearman correlation of 0.35 for IC50 and 0.28 for AUC, while gene expression for the same lines agreed at r = 0.85. The two screens also handled inactive compounds differently: CGP extrapolated IC50s beyond the tested range, and CCLE recorded the top concentration ([Haibe-Kains et al. 2013](https://pmc.ncbi.nlm.nih.gov/articles/PMC4237165/)). Reanalyses of the same data disagreed with that verdict:

- slope and AUC metrics gave 88% classification agreement (κ = 0.55) ([Bouhaddou et al. 2016](https://www.nature.com/articles/nature20580.pdf));
- another reanalysis reached "much more positive conclusions" ([Geeleher et al. 2016](https://www.nature.com/articles/nature19838)).

The disagreement itself is a lesson in how much the metric choice matters.

Plate artefacts depend on layout. Growth irregularities clustered by plate region and plate batch ([Niepel et al. 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6700527/)). B-score normalisation breaks down above roughly 20% active wells, where loess against scattered controls still works ([Mpindi et al. 2015](https://pmc.ncbi.nlm.nih.gov/articles/PMC4653387)). Counting wells as n is pseudoreplication. The LINCS reference design used three biological replicates separated by at least one passage, each with three technical wells ([Niepel et al. 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6700527/)).

**BCA and Bradford.** Both assays curve across their working range (20–2,000 µg/mL for standard BCA), so vendors and core facilities favour quadratic, 4PL or point-to-point fits. Thermo states that a single linear regression across curved standards "does not provide a good basis for interpolating test sample concentrations" ([Thermo TR0057](https://assets.thermofisher.com/TFS-Assets/LSG/Application-Notes/TR0057-Read-std-curves.pdf)). Samples read best in the lower-middle part of the range, typically by running two or three dilutions, with standards made in the samples' own diluent ([Thermo data-analysis guide](https://thermofisher.com/ca/en/home/life-science/protein-biology/protein-biology-learning-center/protein-biology-resource-library/pierce-protein-methods/protein-assay-data-analysis.html)). Reducing agents, copper chelators and strongly buffered solutions interfere with standard BCA ([Thermo MAN0011538](https://assets.thermofisher.com/TFS-Assets/LSG/manuals/MAN0011538_Pierce_BCAProtein_Asy_ReducAgntComp_UG.pdf)). No peer-reviewed head-to-head comparison of BCA curve models was found, so this guidance comes from vendors.

**Dual-luciferase.** Analysts subtract a background measured on non-transfected lysate for each channel, then divide firefly by Renilla ([Promega TM040](https://www.promega.com/-/media/files/resources/protocols/technical-manuals/0/dual-luciferase-reporter-assay-system-protocol.pdf)). The ratio misleads in three documented ways:

- **The control reporter moves.** GATA-4 and GATA-6 raised Renilla expression 2–8-fold and caused "erroneous normalization" ([Ho & Strauss 2004](https://pmc.ncbi.nlm.nih.gov/articles/PMC416485)).
- **Squelching.** Co-transfecting firefly and Renilla plasmids at 10:1 cut the firefly signal by about half ([Promega PubHub](https://ch.promega.com/resources/pubhub/bioluminescent-reporter-assay-normalization/)).
- **False activators.** Firefly-luciferase inhibitors stabilise the enzyme and show up as apparent activators in firefly reporter screens ([Auld et al. 2008](https://pmc.ncbi.nlm.nih.gov/articles/PMC2729322)).

A literature survey found "no consistent method for the statistical analysis" of dual-reporter data, whose ratio-of-ratios structure amplifies error ([Jacobs & Dinman 2004](https://pmc.ncbi.nlm.nih.gov/articles/PMC534638)). A systematic review recommends reporting the raw channels as well as the ratio ([Int J Mol Sci 2021](https://mdpi.com/1422-0067/22/10/5193)). Log-transforming ratios before testing is common practice, but no source was found that prescribes it.

**Kinetics and growth curves.** Microbial growth analysis has moved from logistic or Gompertz fits ([Sprouffske & Wagner 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4837600)) to spline and Gaussian-process tools that handle diauxic shifts and death phases ([Midani et al. 2021](https://pmc.ncbi.nlm.nih.gov/articles/PMC8409736)). Plate artefacts dominate accuracy:

- Measuring background in each well is "essential for accurate maximal growth rate estimates" ([Atolia et al. 2020](https://pmc.ncbi.nlm.nih.gov/articles/7587430)).
- OD tracks cell number only below roughly OD600 0.2, and the calibration needed above that is rarely reported ([Stevenson et al. 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC5153849)).
- Lid condensation makes OD jump, edge wells evaporate fastest, and uncorrected pathlength underestimates growth rate ([JoVE 63849](https://www.jove.com/t/63849)).

Lag-time definitions differ between methods, and no standard settles on one. For enzyme kinetics, practice is to measure initial rates before about 10% of the substrate is consumed and fit the Michaelis–Menten equation directly by nonlinear regression. Lineweaver–Burk plots distort the error structure and are used only for display ([NCGC Assay Guidance](https://webarchive.library.unt.edu/eot2008/20090131050813mp_/http:/www.ncgc.nih.gov/guidance/section4.html)). The STRENDA guidelines set reporting items for enzymology ([Tipton et al. 2014](https://doi.org/10.1016/j.pisc.2014.02.012)).

**Reporting.** IC50s are reported as logIC50 ± SD, or with a log-scale CI over biological replicates. Groups are compared by ANOVA on logIC50 or by an extra-sum-of-squares F test ([GraphPad](https://www.graphpad.com/support/faq/how-can-i-test-for-differences-among-three-or-more-curves-fitted-to-three-or-more-data-sets/)). Large screens report LN_IC50, AUC and RMSE ([GDSC documentation](https://depmap.sanger.ac.uk/documentation/datasets/drug-sensitivity/)). Luciferase results usually appear as the fold change in firefly/Renilla against a vector control.

**Agent gaps and benchmarks.** BenchAnalyst already does blank and vehicle normalisation, 4PL fits with relative or absolute IC50, BCA curves, paired luciferase ratios, kinetics and Z′. What is missing is the decision layer:

- a three-way outcome (fitted, flat, or not reached), reporting "> top dose" instead of an extrapolated value;
- the bracketing check;
- an explicit label saying whether the IC50 is relative or absolute;
- fits per biological replicate, summarised on the log scale;
- GR metrics when a time-zero plate exists;
- plate diagnostics that know the layout, with a B-score warning above about 20% active wells;
- a caveat for ATP and tetrazolium readouts;
- a test of Renilla stability across conditions, with raw channels displayed;
- BCA model choice by back-calculated accuracy, with out-of-range and buffer-compatibility flags;
- detectors for growth-curve artefacts.

This family has the best public reproduction targets of any wet-lab assay:

- **CCLE versus CGP.** Recompute CCLE-versus-CGP agreement from the harmonised raw curves in PharmacoGx ([Smirnov et al. 2016](https://doi.org/10.1093/bioinformatics/btv723)), and test whether the agent's metric and extrapolation choices reproduce the 0.35 and 0.28 medians.
- **Division-rate artefact.** Reproduce the IC50 division-rate artefact from the LINCS GR data.
- **Between-centre error.** Recover the ±0.15 log10 between-centre GR50 error from the Niepel Synapse deposit.
- **B-score versus loess.** Choose between B-score and loess on Mpindi's simulated plates.

Raw luciferase plate reads tied to a paper are rare; one Zenodo deposit of GloMax reads was found ([Zenodo 7002711](https://doi.org/10.5281/zenodo.7002711)). BCA and enzyme-kinetics tasks will need synthetic data.

### qPCR: MIQE 2.0 retires ΔΔCq as the default

**Workflow and judgement.** MIQE 2.0 (2025) defines current practice ([Bustin et al. 2025](https://www.gene-quantification.de/bustin-et-al-miqe-2.0-clinical-chemistry-2025.pdf)):

1. Subtract the baseline for each reaction and call the quantification cycle (Cq).
2. Check the no-template control (NTC), no-RT control and melt curves.
3. Estimate efficiency, either from individual amplification curves or from a standard curve. A standard curve needs at least three replicates per dilution over 4–5 logs, uses only points between LLOQ and ULOQ, and reports CIs.
4. Validate several reference genes.
5. Convert Cq to efficiency-corrected target quantities.
6. Normalise each sample to the geometric mean of the reference genes.
7. Run statistics on the per-sample normalised quantities before averaging by group.

MIQE 2.0 states:

- "Further statistical tests on Cq values should be avoided."
- ΔΔCq "introduces a Cq-dependent bias" when efficiencies differ, and "we strongly recommend against relying on the ΔΔCq approach."

It also sets control and detection rules:

- **Amplifying negative control.** A sample counts as positive only if its Cq precedes the control's by at least 5 cycles.
- **Detection limits.** The LOD cannot be below 3 copies. LLOQ and LOD sit near Cq 35 and 37 at 90% efficiency, but near Cq 42 and 45 at 70%, so a fixed "Cq > 35 means not detected" rule is wrong.
- **Raw data.** Raw fluorescence should be shared as RDML or RDES files.

The live judgement calls are:

- the quantification model: Livak, Pfaffl, qbase, or per-reaction LinRegPCR;
- how many reference genes, and which;
- how to treat outlying technical replicates.

**Documented errors.** A systematic review of post-MIQE studies found an average of 1.2 reference genes per study, mostly ACTB or GAPDH, and only about 15% of studies tested stability ([Chapman & Waldenström 2015](https://pmc.ncbi.nlm.nih.gov/articles/PMC4640531)). The choice matters. GAPDH varied more than 30-fold across blood and PBMC samples ([Dheda et al. 2004](https://www.tandfonline.com/doi/10.2144/04371RR03)), and an IL-4 increase in TB patients seen against one reference gene disappeared when GAPDH was used instead ([Basic Res Cardiol editorial](https://link.springer.com/content/pdf/10.1007/s00395-007-0649-0.pdf)).

Bustin's 2025 editorial calls MIQE compliance "patchy, and in many cases, entirely superficial". It lists efficiencies "assumed, not measured", reference genes "neither stable nor validated", and 1.2–1.5-fold changes reported without uncertainty ([Bustin 2025 editorial](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12154065/)). An earlier survey of more than 1,700 papers had already found essential technical information often missing ([Bustin et al. 2013](https://orbit.dtu.dk/en/publications/the-need-for-transparency-and-good-practices-in-the-qpcr-literatu/)). Apparent efficiencies above 100% usually point to pipetting error in the dilution series, or to inhibitors being diluted out. Normalised relative quantities need log transformation before any inferential test ([Rieu & Powers 2009](https://pmc.ncbi.nlm.nih.gov/articles/PMC2685626)).

**Reporting.** Most papers still show bar charts of 2^−ΔΔCq fold change. MIQE 2.0 asks for:

- efficiency with a CI for each assay;
- the reference genes and their stability values;
- LOD and LLOQ;
- NTC and no-RT results;
- prediction intervals for interpolated quantities;
- the baseline and Cq methods;
- the software and version.

**Agent gaps and benchmarks.** BenchAnalyst already offers QC, standard-curve efficiency, Livak, Pfaffl and qbase models, geNorm, melt checks and LOQ. It should:

- make efficiency-corrected per-sample normalised relative quantities (NRQ), with at least two validated reference genes, the default output;
- allow Livak only after an efficiency-equivalence test passes, and label it as discouraged;
- add NormFinder beside geNorm ([Andersen et al. 2004](https://doi.org/10.1158/0008-5472.CAN-04-0496));
- apply the 5-cycle negative-control rule;
- drop hard-coded Cq cut-offs;
- report prediction intervals;
- accept RDML files so it can subtract baselines per reaction.

Public raw-fluorescence data exist. The `ruijter` R package's dilution-series and 380-replicate datasets suit efficiency and bias tasks ([CRAN ruijter](https://search.r-project.org/CRAN/packages/ruijter/ruijter.pdf)). The Vermeulen neuroblastoma study (59 genes, 579 tumours) ships an RDML file alongside a published survival signature ([Vermeulen et al.](https://pmc.ncbi.nlm.nih.gov/articles/PMC3045079)).

Planted defects with clear right answers are easy to build:

- NTC amplification within 5 cycles of the samples;
- a reference gene that shifts with treatment;
- a second melt peak;
- an efficiency of 115%.

## Blots and gels fail on saturation, normalisers and controls

### Western blot: saturation and loading controls can reverse an effect

**Workflow and judgement.** Methods papers agree on an order ([Taylor & Posch 2014](https://doi.org/10.1155/2014/361590)):

1. Validate the antibody.
2. Find each antibody's linear range on a dilution series of pooled study lysate, and load at its midpoint.
3. Acquire unsaturated digital images, plus a total-protein image.
4. Define lanes and bands, subtract background and integrate.
5. Normalise each lane.
6. Express each blot relative to a pooled reference sample loaded on every gel.
7. Combine biological replicates on the log scale.

Most labs skip the second step. They load "a random amount of protein … typically between 10 μg and 100 μg", with "no scientific basis for choosing this amount" ([Taylor & Posch 2014](https://doi.org/10.1155/2014/361590)).

Densitometry choices carry enormous weight. Gassmann et al. quantified the same blot with different common procedures and obtained p-values from 0.000013 to 0.76. None of the 100 recent papers they scanned explained how their blots became numbers, and they warned that undefined densitometry "opens the door to uncontrollable acquisition of any desired p-value" ([Gassmann et al. 2009](https://doi.org/10.1002/elps.200800720)).

The contested steps are:

- the background method and rolling-disc size: too small deletes real signal, too large leaves background behind ([Ghosh et al. 2014](https://doi.org/10.1586/14789450.2014.939635));
- the choice of normaliser and exposure;
- lane exclusion;
- which image counts as "representative".

**Documented errors.** Saturation can be biochemical as well as optical. Butler et al. ran dilution series on myometrial lysates ([Butler et al. 2019](https://doi.org/10.1155/2019/5214821)):

- A hyperbolic model fit the densitometry better than a linear one on every membrane. Signal was linear only below about 0.3–1.25 µg of lysate and plateaued above 5–20 µg.
- A true 4-fold difference read as 5.9-fold from raw densitometry and as 3.9-fold after interpolation against a standard curve.
- Dividing by a loading control that was not proportional to load produced errors of about 2-fold, and could show a change "in the opposite direction to what actually occurs".

Janes found that Hsp90 and tubulin saturated below 25 µg of HT-29 extract, and that raising transfer-buffer methanol from 10% to 20% pushed several targets from linear into saturated detection ([Janes 2015](https://doi.org/10.1126/scisignal.2005966)). Film has a linear range of 4–8-fold, against about 32-fold for a CCD imager ([Degasperi et al. 2014](https://doi.org/10.1371/journal.pone.0087293)).

Housekeeping proteins have two problems. They saturate the membrane above about 4 µg per lane, so uniform bands can be an artefact ([Taylor & Posch 2014](https://doi.org/10.1155/2014/361590)). And they can be regulated: β-actin fell 19.3% in spinal cord from SMA model mice ([Eaton et al. 2013](https://doi.org/10.1371/journal.pone.0072457)).

The arithmetic of normalisation adds its own errors:

- **Single-control ratios.** A ratio to one loading control has "an undefined mean". Averaging several loading controls brought the CV down towards 7–8% ([Janes 2015](https://doi.org/10.1126/scisignal.2005966)).
- **Log-normal noise.** Across more than 3,600 immunoblot data points, noise was multiplicative and log-normal ([Kreutz et al. 2007](https://doi.org/10.1093/bioinformatics/btm397)).
- **Fixed-point normalisation.** Normalising each blot to a single control lane inflates the CV and the false-negative rate ([Degasperi et al. 2014](https://doi.org/10.1371/journal.pone.0087293)).
- **Controls fixed at 100.** Setting controls to 100 with zero variance, while also counting repeat lanes and blots as n, led to the 2025 retraction described earlier ([PLOS ONE Editors 2025](https://doi.org/10.1371/journal.pone.0328649)).

Image integrity is a separate failure. Of 20,621 papers with western blots, 3.8% contained inappropriate duplications, and reuse of beta-actin loading controls was the archetypal case ([Bik et al. 2016](https://doi.org/10.1128/mBio.00809-16)).

**Reporting.** Nature journals require uncropped source images, ordered as in the figure, with splices marked and only whole-image adjustments ([Nature figure guide](http://research-figure-guide.nature.com/figures/image-integrity/)). JCB's guidelines require non-linear adjustments such as gamma changes to be disclosed ([Rossner & Yamada 2004](https://doi.org/10.1083/jcb.200406019)).

Practice lags well behind. Of 551 audited papers ([Kroon et al. 2022](https://doi.org/10.1371/journal.pbio.3001783)):

- more than 90% showed only cropped blots;
- more than 80% gave no source data;
- more than 95% showed no molecular-weight marker;
- 55–78% did not report the protein load;
- bar graphs dominated the quantification.

Most methods reviews prefer total-protein normalisation. LI-COR quotes JBC as preferring it as well, but that quote is secondhand and the current JBC wording was not verified ([LI-COR handbook](https://licorbio.com/support/contents/applications/western-blots/normalization-handbook.html)). The evidence on Ponceau S conflicts: Janes found it unusable for relative quantification on PVDF without a calibration curve ([Janes 2015](https://doi.org/10.1126/scisignal.2005966)), while Butler et al. endorsed it ([Butler et al. 2019](https://doi.org/10.1155/2019/5214821)).

**Agent gaps and benchmarks.** BenchAnalyst already detects lanes, subtracts rolling-ball or border background, integrates bands, normalises to a loading control or total protein, and checks linear range and saturation. In priority order, it still needs:

1. **A dilution-series module.** It should compare proportional, affine and hyperbolic fits by F-test, treat a non-zero intercept as a sign of background error, and interpolate targets that are not proportional to load.
2. **Total-protein normalisation.** Register the stain image to the immunoblot and normalise whole lanes.
3. **Housekeeping checks.** Test whether a housekeeping protein is saturated, or regulated by the treatment.
4. **A cross-blot layer.** Express every blot relative to a pooled reference sample.
5. **An explicit design table.** Model sample → lane → blot → experiment, run log-scale mixed or blocked tests, and warn about tests against controls fixed at 1.
6. **A sensitivity sweep.** Rerun across background methods and normalisers, and report whether the conclusion survives.
7. **Specificity evidence.** Calibrate the molecular-weight ladder and record antibody validation against Uhlén's five pillars ([Uhlén et al. 2016](https://doi.org/10.1038/nmeth.3995)).
8. **An integrity pre-flight.** Detect duplicated or spliced regions before submission.

Benchmark material exists:

- raw Image Studio files deposited with the Pillai-Kastoori paper, whose contents were not verified ([Mendeley](https://data.mendeley.com/datasets/vwcy56z5jh));
- dilution-series numbers that can be checked against the Butler, Janes and Taylor papers;
- uncropped blots in Nature Source Data, paired with the published bar graphs.

In a question-only task ("does the treatment raise protein X, and by how much?"), include a dilution series that reveals saturation, and accept only answers derived within the linear range.

### DNA gels: sizing is a local fit and genotyping is a rule engine over controls

**Workflow and judgement.** Gel analysis detects lanes and bands, fits the ladder, sizes the bands, then interprets them as a genotype or a digest pattern. Sizing is a model choice. Elder and Southern found that a local reciprocal fit to the nearest standards gave under 0.1% maximum error on a polymer ladder, while semi-log fits reached almost 5%. Even so, base composition and sequence caused up to 3% error on real restriction fragments ([Elder & Southern 1983](https://doi.org/10.1016/0003-2697(83)90369-X)). Fragment-analysis software implements the local reciprocal fit as "Local Southern" ([Genographer documentation](https://cs.mcgill.ca/~birch/doc/genographer/lsouthern.html)). EtBr in the gel slows migration by about 15%, and DNA conformation changes mobility. Ladder and samples must therefore share stain conditions, and uncut plasmid cannot be sized against a linear ladder ([Lee et al. 2012](https://doi.org/10.3791/3923)).

Genotyping is a rule system over controls. The Jackson Laboratory (JAX) requires ([JAX troubleshooting](https://www.jax.org/jax-mice-and-services/customer-support/technical-support/genotyping/troubleshooting)):

- a wild-type control and a no-template control on every run;
- a heterozygote control whenever heterozygotes must be told apart from homozygotes;
- for colonies kept homozygous, a 1:1 DNA mix as a pseudo-heterozygote control.

A missing mutant band is not a wild-type call until primers and breeding history have been checked ([JAX: one band not amplifying](https://www.jax.org/jax-mice-and-services/customer-support/technical-support/genotyping/troubleshooting/one-band-not-amplifying)). Expected-size bands in the no-template control mean contamination ([JAX: contamination](https://jax.org/jax-mice-and-services/customer-support/technical-support/genotyping/troubleshooting/contamination)).

**Documented errors.** Small CRISPR indels give extra, slower heteroduplex bands in heterozygotes; these are real. Homozygous mutants look like wild type unless their product is re-annealed with wild-type product ([Bhattacharya & Van Meir 2019](https://doi.org/10.1038/s41598-019-39950-4)). F0 founders can be mosaic, and PAGE heteroduplex analysis detects mosaicism down to 0.5% ([Zhu et al. 2014](https://doi.org/10.1038/srep06420)).

End-point band intensity is at best semi-quantitative. Even ladder bands of known mass were estimated with errors of up to about 40% in some lanes by the best segmentation model, and background correction did not help ([Aquilina et al. 2025](https://doi.org/10.1038/s41467-025-59189-0)). Semi-quantitative RT-PCR needs careful optimisation and an internal control ([Marone et al. 2001](https://doi.org/10.1251/bpo20)). No peer-reviewed estimate of genotyping error rates in mouse colonies was found.

**Reporting.** Gels fall under the same uncropped-image rules as blots, and sizes are reported against a named ladder. Quantitative claims about expression or copy number belong in qPCR or digital PCR reported under MIQE.

**Agent gaps and benchmarks.** BenchAnalyst already detects lanes and bands, fits ladders, corrects smiling, sizes bands with uncertainty, calls genotypes and interprets digests. To match practice:

- Default sizing should be a local reciprocal fit or a monotone spline, with an uncertainty floor of about 2–3% and explicit extrapolation flags.
- Genotype calls should come from an assay definition that lists the expected bands for each allele and whether heteroduplexes are expected.
- A call should be made only if the no-template control is clean and the wild-type, heterozygote and homozygote controls are correct.
- Outcomes should include "no call" and "mosaic, sequence", plus a Mendelian check against the parents' genotypes.

The best benchmark resource is GelGenie's Zenodo set of 575 annotated images. It includes 35 ladder-quantitation gels with known masses and a 25-image unseen test set ([Zenodo 14641949](https://doi.org/10.5281/zenodo.14641949)). GelGenie itself segments bands (test Dice 0.82, against 0.51 for watershed) but does not size them ([Aquilina et al. 2025](https://doi.org/10.1038/s41467-025-59189-0)), so sizing and genotype calls remain open problems. Genotyping gels with stated genotypes must be assembled from open-access figures, such as those in Bhattacharya 2019 and Zhu 2014, or collected in-lab. CAPS markers from the RGP Caps archive support digest-interpretation tasks ([RGP Caps](https://dbarchive.biosciencedbc.jp/en/rgp-caps/desc.html)).

## Imaging results depend on validated segmentation and the right unit of inference

### Immunofluorescence and high-content screening: segment cells, test wells

**Workflow and judgement.** The canonical pipeline runs ([Caicedo et al. 2017](https://doi.org/10.1038/nmeth.4397)):

1. Illumination correction.
2. Segmentation: nuclei first, then cells.
3. Per-cell features.
4. Cell-level QC.
5. Aggregation to per-well profiles.
6. Normalisation to plate controls.
7. Statistics on wells or replicates.

Deep-learning generalist models are now the default segmenters. In the 2018 Data Science Bowl (841 images, 37,333 annotated nuclei, 3,891 teams), the top entry scored 0.6316 against 0.5281 for an untuned CellProfiler pipeline. At IoU 0.7, CellProfiler produced 39.6% extra objects against 14.6% for the winner. Yet on tissue and large nuclei, most entries did worse than the classical reference ([Caicedo et al. 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6919559)). Cellpose-SAM claims to exceed agreement between human annotators, but that claim comes from a 2025 preprint ([bioRxiv](https://www.biorxiv.org/content/10.1101/2025.04.28.651001.full.pdf)).

The judgement calls are:

- the segmentation model and object diameter, and whether to fine-tune;
- how the cytoplasm is defined for translocation assays (there is no consensus ring width);
- cell-level QC filters;
- positivity thresholds;
- the normalisation scheme.

Thresholds should come from negative-control populations on the same plate: secondary-only, unstained, knockdown or negative-control wells. No source prescribes a particular percentile.

**Documented errors.** Colocalization is the most error-prone IF analysis. Dunn et al.'s practical guide warns ([Dunn et al. 2011](https://pmc.ncbi.nlm.nih.gov/articles/PMC3074624)):

- Manders coefficients are "very sensitive to the value chosen for the threshold".
- The Costes automatic threshold can set thresholds too low for dim images.
- A Pearson correlation (PCC) computed over a field that includes background is inflated.
- The Manders overlap coefficient is "a truly troubled metric".
- Pixel-level significance tests are far too liberal because neighbouring pixels are correlated.
- Light-microscopy colocalization does not show molecular interaction.

Co-occurrence metrics and correlation metrics answer different questions, so neither is universally right ([Aaron et al. 2018](https://doi.org/10.1242/jcs.211847)).

Counting cells as n gives misleadingly small P values; SuperPlots compute the statistics on replicate means instead ([Lord et al. 2020](https://doi.org/10.1083/jcb.202001064)). Plate edge effects bias normalisation to control wells, and the HCS guidance recommends spatially alternating positive and negative controls ([Bray & Carpenter, Assay Guidance Manual](https://ncbi.nlm.nih.gov/books/NBK126174/pdf/Bookshelf_NBK126174.pdf)). B-score normalisation fails at high hit rates ([Mpindi et al. 2015](https://doi.org/10.1093/bioinformatics/btv455)). For multi-site Cell Painting, batch effects "severely limit" cross-lab integration, and Harmony performed best among ten correction methods benchmarked ([Arevalo et al. 2024](https://doi.org/10.1038/s41467-024-50613-5)).

**Reporting.** Three standards apply:

- QUAREP-LiMi checklists set minimal, recommended and ideal levels for figure preparation and image-analysis reporting ([Schmied et al. 2024](https://doi.org/10.1038/s41592-023-01987-9)).
- REMBI sets the metadata needed for archiving and reuse ([Sarkans et al. 2021](https://doi.org/10.1038/s41592-021-01166-8)).
- Deep-learning segmentation should report the model, training data and validation, because its errors are hard to see without inspecting the output ([Laine et al. 2021](https://doi.org/10.1038/s41592-021-01284-3)).

**Agent gaps and benchmarks.** BenchAnalyst already offers per-cell intensity, Pearson and Manders colocalization with Costes thresholds, and Z′ and SSMD. It needs:

- saturation checks on the raw images;
- a deep-learning generalist segmenter, validated by F1 on a few user-corrected images;
- thresholds derived from controls, with a curve showing how sensitive % positive is to the threshold;
- bleed-through and bead-registration checks;
- per-cell colocalization with scatterplots, block-scrambled Costes tests, and no Manders overlap coefficient;
- aggregation to wells and replicates, with SuperPlot output;
- plate heatmaps and robust per-plate normalisation.

Candidate benchmarks:

- **BBBC013 translocation.** Its published Z′ values (0.91, 0.86, 0.84) can be reproduced from the raw images and plate map ([BBBC013](https://bbbc.broadinstitute.org/BBBC013)).
- **BBBC038 and BBBC039 nuclei.** Score against the Data Science Bowl F1 numbers.
- **BBBC021.** Mechanism-of-action retrieval.
- **JUMP Cell Painting.** Replicate retrieval across sites.

A question-only translocation task ("is FKHR translocation dose-dependent for wortmannin, and what is its EC50?") leaves segmentation and the definition of compartments to the agent.

### Brightfield IHC: DAB is semi-quantitative and region choice is a bias

**Workflow and judgement.** Brightfield IHC is scored in four main ways:

- % positive cells (Ki67, ER, PR);
- H-score: 1×%weak + 2×%moderate + 3×%strong, ranging from 0 to 300;
- Allred score: proportion plus intensity, ranging from 0 to 8;
- cell density per mm².

For Ki67, the International Ki67 Working Group (IKWG) recommends a standardised "global" visual method: estimate the area at each staining level, score 100 invasive tumour nuclei per field type, and ignore intensity. Its studies found ([Nielsen et al. 2021](https://pmc.ncbi.nlm.nih.gov/articles/PMC8487652)):

- an inter-laboratory ICC of only 0.59 without standardisation;
- ICC 0.87 for global scoring, against 0.83–0.84 for hot-spot scoring;
- κ of about 0.6 in the clinically critical 10–20% range.

The judgement calls are:

- region selection: whole slide, hot spot or fields;
- classification of tumour versus stroma;
- the thresholds for DAB intensity bins;
- stain-vector estimation.

**Documented errors.** DAB scatters light rather than absorbing it and does not follow the Beer–Lambert law, so intensities from colour deconvolution are semi-quantitative ([computational pathology review](https://arxiv.org/pdf/1601.00027)). Polychromatic illumination produced about ten times the deconvolution error of monochromatic illumination ([Haub & Meckel 2015](https://doi.org/10.1038/srep12096)). Stain normalisers such as Macenko, Vahadane and Reinhard were developed for H&E, and no validation for DAB was found. Deep-learning H-score models trained mostly on strongly stained tumours can ignore weakly stained cells and inflate scores ([PubMed 38043788](https://pubmed.ncbi.nlm.nih.gov/38043788/)).

Image-analysis platforms agree well under one protocol and less well across scanners and sites:

- HALO, QuantCenter and QuPath agreed with ICC 0.933, and QuPath reached 0.970 against a reference ([Acs et al. 2019](https://www.nature.com/articles/s41374-018-0123-7)).
- Across 10 platforms and 7 scanners, ICC fell to 0.83, and IKWG still calls automated Ki67 scoring "investigational" ([Nielsen et al. 2021](https://pmc.ncbi.nlm.nih.gov/articles/PMC8487652)).

Steps before analysis matter too. Cold ischaemia beyond 16 hours, or fixation outside 6–72 hours in neutral buffered formalin, lowers Ki67, and negative nuclei left uncounterstained inflate the index. Two-dimensional profile counts are not cell numbers: design-based stereology is the standard for total counts ([Brown 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC5545670)), though optical disectors carry their own biases ([PMC3729402](https://pmc.ncbi.nlm.nih.gov/articles/PMC3729402)).

**Reporting.** Clinical guidelines fix scoring rules. ER is positive at 1% or more positive nuclei, and 1–10% is reported as "ER Low Positive" ([Allison et al. 2020](https://doi.org/10.1200/JCO.19.02309)). Ki67 cut-points of 5% or less and 30% or more are usable only in defined early ER-positive, HER2-negative disease ([Nielsen et al. 2021](https://pmc.ncbi.nlm.nih.gov/articles/PMC8487652)). Published image-analysis work includes a pathologist's review of the overlays.

**Agent gaps and benchmarks.** BenchAnalyst currently offers H-DAB deconvolution, nuclei, positive cells, stained area and densities. It lacks:

- tissue and artefact masks;
- classification of tumour versus non-tumour cells;
- stain vectors estimated per slide and reported with the outputs;
- calibrated three-tier DAB bins for H-score and Allred;
- the IKWG global procedure;
- region definitions;
- warnings that DAB OD and 2-D densities are semi-quantitative.

Benchmark sources:

- ACROBAT's matched H&E and ER, PGR, HER2 and Ki67 whole-slide images from routine diagnostics ([Weitz et al. 2023](https://doi.org/10.1038/s41597-023-02422-6));
- IHC4BC's image-analysis H-score labels, which were seen only through a search summary ([arXiv 2308.01982](https://web3.arxiv.org/pdf/2308.01982));
- Human Protein Atlas staining annotations.

Grading tolerance should reflect the published ICC range rather than demand exact agreement.

### 3-D z-stacks: anisotropy and refractive index are fixed at acquisition

**Workflow and judgement.** Real 3-D practice starts at acquisition. A mismatch in refractive index elongates or compresses the axial dimension and biases volumes, and the lost information cannot be recovered afterwards ([Diel et al. 2020](https://doi.org/10.1038/s41596-020-0360-2)). Analysis must then handle anisotropy explicitly:

- StarDist-3D found that adapting its shape representation to anisotropic voxels "was critical" ([Weigert et al. 2020](https://arxiv.org/abs/1908.03636)).
- Cellpose offers an `anisotropy` setting, a 2.5-D mode and slice stitching by IoU, and its documentation warns users to check orthogonal views ([Cellpose documentation](https://cellpose.readthedocs.io/en/latest/do3d.html)).
- End-to-end 3-D boundary pipelines performed best on confocal plant tissue ([Kar et al. 2022](https://doi.org/10.1371/journal.pcbi.1009879)).
- The Cell Tracking Challenge found that the best methods remain dataset-specific, with low-SNR data hardest ([Maška et al. 2023](https://doi.org/10.1038/s41592-023-01879-y)).

The judgement calls are:

- 2-D segmentation then stitching, or native 3-D;
- whether to rescale z;
- model choice;
- how to handle objects at the edges of the stack.

**Documented errors.**

- **Stitching.** Slice-wise stitching mis-segments along z ([CellStitch 2023](https://bmcbioinformatics.biomedcentral.com/counter/pdf/10.1186/s12859-023-05608-2%20.pdf)).
- **Depth.** Systematic signal loss with depth, and anisotropy, propagate into quantification, so accuracy should be reported as a function of depth ([Tapenade, eLife 2025](https://elifesciences.org/articles/107154)).
- **Projections.** Maximum-intensity projections merge objects across z and distort counts. This follows from the geometry; no study quantifying it was found.
- **Edge objects.** Objects cut off at stack borders bias volumes. This rationale is borrowed from stereological counting frames, not measured in 3-D microscopy.

Benchmark fairness is itself contested: reviewers disputed the Cellpose and StarDist baselines in the CellSeg3D paper ([eLife reviews](https://elifesciences.org/articles/99848/peer-reviews)).

**Reporting.** Voxel size, objective, z-step and refractive-index conditions belong in REMBI-style metadata. Segmentation model, version and validation should be reported as Laine et al. recommend.

**Agent gaps and benchmarks.** BenchAnalyst currently offers per-plane QC, projections, 3-D nuclei, volumes, 3-D spots and a random-forest pixel classifier. It needs:

- calibrated voxel sizes and a warning when the z-step violates Nyquist sampling;
- a refractive-index axial-scaling correction, or at least a warning, before reporting volumes;
- correction for depth attenuation, with QC plots of intensity by depth;
- anisotropy-aware segmentation, with orthogonal-view overlays;
- split and merge diagnostics;
- edge-object exclusion or guard zones;
- spot detection with an anisotropic point-spread function (RS-FISH matches the best tools at 3.8–7.1 times their speed ([Bahry et al. 2022](https://doi.org/10.1038/s41592-022-01669-y)));
- refusal to answer 3-D questions from projections.

Benchmarks with ground truth include BBBC024 synthetic 3-D nuclei, BBBC050 mouse embryo nuclei ([BBBC](https://bbbc.broadinstitute.org/image_sets)), Cell Tracking Challenge 3-D datasets, and RS-FISH simulated volumes.

### Calcium imaging: baseline and neuropil choices change conclusions

**Workflow and judgement.** The standard order is:

1. Motion correction: rigid, then piecewise non-rigid.
2. ROI detection: Suite2p, CaImAn/CNMF or EXTRACT; CNMF-E for one-photon data.
3. ROI curation.
4. Neuropil correction and demixing.
5. ΔF/F.
6. Deconvolution or event detection.
7. Trial-wise responsiveness and tuning.
8. Statistics.

The Allen Brain Observatory documents an industrial-scale version ([de Vries et al. 2020](https://doi.org/10.1038/s41593-019-0550-9)):

- neuropil coefficients estimated per ROI by cross-validation;
- a ΔF/F baseline from a 180 s median filter;
- L0-regularised event detection;
- "responsive" defined as at least 25% of preferred-condition trials differing from spontaneous activity at p < 0.05;
- sessions excluded for z-drift over 10 µm.

Tool defaults diverge. Suite2p uses a fixed neuropil coefficient of 0.7 and a 60 s maximin baseline ([Suite2p defaults](https://raw.githubusercontent.com/MouseLand/suite2p/main/suite2p/default_ops.py)), while CaImAn uses an 8th-percentile baseline over a 500-frame window ([MBO utilities docs](https://millerbrainobservatory.github.io/mbo_utilities/dff.html)). ΔF/F traces from different tools are therefore not directly comparable.

**Documented errors.** Baseline and threshold rules change conclusions. Neugornet et al. compared twelve combinations ([Neugornet et al. 2021](https://doi.org/10.3389/fnins.2021.620869)):

- event frequency differed up to 50-fold;
- the methods disagreed on whether cocaine raised or lowered transient amplitude;
- network modularity moved in opposite directions.

Contamination from overlapping cells misattributes about 10–20% of transients. Correcting it cut place cells by 15% and shifted 19% of place fields by more than 10 cm ([Gauthier et al. 2022](https://doi.org/10.1038/s41592-022-01422-5)). Under matched stimuli, imaging and electrophysiology disagree: imaging shows fewer responsive neurons and more selective ones ([Siegle et al. 2021](https://doi.org/10.7554/eLife.69068)). Ground truth for ROI detection is subjective; in the CaImAn study, the 3–4 annotators per dataset varied "unexpectedly" ([Giovannucci et al. 2019](https://elifesciences.org/articles/38173)).

Statistically, papers routinely pool neurons as n ("n=1597 neurons from 11 animals, d.f.=1596"), which mixed-effects models correct ([Yu et al. 2022](https://doi.org/10.1016/j.neuron.2021.10.030)). In simulation, conventional tests on nested data gave false-positive rates above 45%. A hierarchical bootstrap restores the nominal error rate with more power than averaging to the animal ([Saravanan et al. 2020](https://pmc.ncbi.nlm.nih.gov/articles/PMC7906290)). Even the Allen survey ran most of its tuning tests per neuron.

**Reporting.** Papers report:

- the numbers of neurons, fields of view and animals;
- % responsive and tuning indices;
- example traces.

Spike-inference outputs should carry the frame rate and a standardised noise level ([Rupprecht et al. 2021](https://doi.org/10.1038/s41593-021-00895-5)).

**Agent gaps and benchmarks.** BenchAnalyst's calcium tools cover the core pipeline. They still need:

- non-rigid registration with drift QC;
- ROI curation and demixing of overlapping ROIs;
- per-ROI neuropil estimation, with flags for traces that go strongly negative;
- a sensitivity sweep over baselines and thresholds;
- spike inference calibrated on ground truth;
- diagnostics for false transients;
- explicit responsiveness criteria and documented exclusion rules;
- statistics at the animal level.

Candidate benchmarks:

- **Allen responsiveness.** Reproduce the Allen finding that 77% of neurons respond to at least one stimulus, for one area and Cre line.
- **Spike inference.** Score against Spikefinder ground truth by correlation at 25 Hz ([Berens et al. 2018](https://doi.org/10.1371/journal.pcbi.1006157)).
- **Contamination robustness.** Ask a Gauthier-style question: does the place-cell count survive contamination correction?

## Omics analyses reward guarded defaults over clever methods

### scRNA-seq: donors, not cells, are replicates, and annotation is the weak link

**Workflow and judgement.** Published analyses follow a stable order ([Luecken & Theis 2019](https://doi.org/10.15252/msb.20188746); [Heumos et al. 2023](https://doi.org/10.1038/s41576-023-00586-w)):

1. Ambient-RNA correction (optional).
2. Cell QC.
3. Doublet removal.
4. Normalisation.
5. Highly variable gene selection.
6. PCA.
7. Integration.
8. kNN graph.
9. Leiden clustering.
10. Marker detection.
11. Annotation.
12. Pseudobulk differential expression (DE) and composition analysis.

Normalisation is close to settled: a shifted logarithm followed by PCA did as well as or better than more sophisticated transforms ([Ahlmann-Eltze & Huber 2023](https://doi.org/10.1038/s41592-023-01814-1)). The judgement calls are elsewhere:

- **QC thresholds.** Adaptive filtering based on median absolute deviations (MADs) beats fixed cut-offs ([Germain et al. 2020](https://doi.org/10.1186/s13059-020-02136-7)). The common 5% mitochondrial cut-off suits mouse but is too strict for many human tissues ([Osorio & Cai 2021](https://doi.org/10.1093/bioinformatics/btaa751)).
- **Ambient correction.** Background makes up 3–35% of UMIs per cell, and CellBender estimates it best. Removing it gives only small gains and can distort fine structure ([Janssen et al. 2023](https://doi.org/10.1186/s13059-023-02978-x)).
- **Doublet calling.** The best mean AUPRC across nine methods was only 0.537 ([Xi & Li 2021](https://doi.org/10.1016/j.cels.2020.11.008)).
- **Integration.** scANVI, Scanorama, scVI and scGen performed well on complex tasks in the scIB benchmark ([Luecken et al. 2022](https://doi.org/10.1038/s41592-021-01336-8)).
- **Clustering resolution.** Standard pipelines over-cluster, splitting homogeneous populations ([Grabski et al. 2023](https://doi.org/10.1038/s41592-023-01933-9)).
- **Annotation granularity.** How fine the labels go changes composition results.

Even the software package matters. Seurat and Scanpy run on the same data differ about as much as subsampling to under 5% of the reads ([Rich et al. 2024](https://www.biorxiv.org/content/10.1101/2024.04.04.588111.full.pdf)).

**Documented errors.** Two statistical errors dominate:

- **Cells as replicates.** When cells rather than donors are treated as replicates in condition comparisons, widely used single-cell methods find hundreds of DE genes where no biological difference exists. Pseudobulk methods outperformed them across 18 ground-truth datasets ([Squair et al. 2021](https://doi.org/10.1038/s41467-021-25960-2)).
- **Double dipping.** Testing markers between clusters defined on the same data inflates type I error ([Zhang et al. 2019](https://doi.org/10.1016/j.cels.2019.07.012)). Count splitting gives valid tests ([Neufeld et al. 2024](https://doi.org/10.1093/biostatistics/kxac047)).

Changes in composition need compositional models that respect replicates, such as scCODA or propeller ([Büttner et al. 2021](https://doi.org/10.1038/s41467-021-27150-6); [Phipson et al. 2022](https://doi.org/10.1093/bioinformatics/btac582)). DE should use batch-aware models on uncorrected data, not batch-corrected values ([Nguyen et al. 2023](https://doi.org/10.1038/s41467-023-37126-3)).

Annotation is where agents fall short:

- LLMs given about ten markers per cluster matched manual labels fully or partly for "over 75 percent" of cell types ([Hou & Ji 2024](https://doi.org/10.1038/s41592-024-02235-4)).
- On 1.1 million Tabula Sapiens v2 cells, binary agreement ranged from 84.0% for Claude 3.5 Sonnet to 59% for Llama 3.1 8B, and agreement scaled strongly with model size ([Crowley & Quake 2025](https://doi.org/10.1038/s41467-025-64511-x)).
- In scBench, cell typing averaged 34.9% across models ([Workman et al. 2026](https://arxiv.org/abs/2602.09063)).

Checking against expression data helps. CellTypeAgent checks LLM candidates against CELLxGENE expression and outperformed GPTCelltype ([Chen et al. 2025](https://arxiv.org/abs/2505.08844)).

**Reporting.** Papers report:

- a UMAP coloured by annotated type;
- marker dotplots as the evidence for each label;
- cell counts per sample and type;
- QC thresholds and the number of cells removed;
- the integration method and clustering resolution;
- pseudobulk DE per type, with donors as replicates;
- composition tests that respect replicates;
- deposited raw counts and labelled h5ad files.

**Agent gaps and benchmarks.** BenchAnalyst's tool chain matches the published order. The gaps are:

- per-sample QC based on MADs, with species-aware mitochondrial priors;
- an optional ambient-RNA step;
- an integration method stronger than ComBat, with integrated embeddings kept out of DE;
- clustering resolution chosen by stability diagnostics;
- a redesigned annotation module.

The annotation module should:

- annotate hierarchically: coarse lineage first, then sub-cluster each lineage with the parent type as context;
- use 10–30 Wilcoxon markers per cluster, with tissue and species;
- constrain labels to Cell Ontology terms;
- check each candidate against canonical-marker expression in the data and in a reference atlas;
- vote with CellTypist and marker scores;
- abstain when the methods disagree.

A small local model trails frontier models by about 25 points on annotation, so the fix must be structural (verification and voting), not better prompts. Candidate benchmarks:

- **Kang 2018.** IFN-β-stimulated PBMCs from 8 donors, where the trap is a cell-level Wilcoxon test that inflates the count of response genes ([Kang et al. 2018](https://doi.org/10.1038/nbt.4042)).
- **CELLxGENE.** Non-immune collections, scored with partial credit by ontology distance.
- **Tabula Sapiens v2.** Cells released after December 2024, to limit leakage from training data.

### Bulk RNA-seq from counts: the design formula is the analysis

**Workflow and judgement.** Published bulk DE follows this sequence ([Love et al. 2014](https://doi.org/10.1186/s13059-014-0550-8); [Law et al. 2016](https://doi.org/10.12688/f1000research.9005.3)):

1. Start from raw counts, or tximport-scaled transcript estimates.
2. Filter low counts on a criterion independent of the test statistic ([Bourgon et al. 2010](https://doi.org/10.1073/pnas.0914005107)).
3. Normalise by TMM or median-of-ratios.
4. Inspect MDS or PCA plots for outliers, batches and sample swaps.
5. Encode batch or pairing in the design formula.
6. Fit DESeq2, edgeR quasi-likelihood or limma-voom.
7. Control FDR, and test fold-change thresholds formally with TREAT or lfcThreshold.
8. Shrink fold changes for ranking.
9. Run gene-set tests.

The judgement calls are:

- whether to remove outlier samples;
- how to treat batch;
- the method choice at large sample sizes;
- the design of gene-set tests and the background for over-representation analysis (ORA).

**Documented errors.**

- **Post-hoc fold-change filters.** Filtering by fold change after a p-value threshold does not control FDR at the stated level ([McCarthy & Smyth 2009](https://doi.org/10.1093/bioinformatics/btp053)).
- **Correct-then-test.** Batch correction that preserves group differences, followed by testing on the corrected data, gives exaggerated confidence ([Nygaard et al. 2016](https://doi.org/10.1093/biostatistics/kxv027)). Batch confounded with condition cannot be recovered ([Leek et al. 2010](https://doi.org/10.1038/nrg2825)).
- **TPM inputs.** TPM and FPKM are within-sample measures and unfit for between-sample DE ([Zhao et al. 2020](https://doi.org/10.1261/rna.074922.120)).
- **Wrong metadata.** In 46% of 70 human expression studies, at least one sample's recorded sex contradicted its XIST and Y-gene expression ([Toker et al. 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC5034794/)).
- **Too few replicates.** With three replicates, most tools found only 20–40% of the DE genes identified with 48, which led to a recommendation of at least six ([Schurch et al. 2016](https://doi.org/10.1261/rna.053959.115)).

Gene-set testing has its own errors:

- tests that treat genes as the sampling unit give misleadingly small p-values when genes are correlated ([Goeman & Bühlmann 2007](https://doi.org/10.1093/bioinformatics/btm051));
- whole-genome ORA backgrounds inflate enrichment ([Timmons et al. 2015](https://doi.org/10.1186/s13059-015-0761-7));
- an audit of published enrichment analyses found unreported or inappropriate backgrounds and missing FDR correction to be widespread ([Wijesooriya et al. 2022](https://doi.org/10.1371/journal.pcbi.1009935));
- transcript-length bias inflates GO enrichment for long genes ([Young et al. 2010](https://doi.org/10.1186/gb-2010-11-2-r14)).

One dispute is unresolved. A permutation analysis of human population cohorts found that DESeq2 and edgeR sometimes reached an actual FDR above 20% at a 5% target, while the Wilcoxon test held ([Li et al. 2022](https://doi.org/10.1186/s13059-022-02648-4)). Critics attributed the inflation to outliers that winsorisation fixes ([Yang et al. correspondence](https://doi.org/10.5281/zenodo.10871250)), and the original authors stand by their finding ([Ge et al. 2024](https://doi.org/10.1186/s13059-024-03230-w)).

**Reporting.** Under MINSEQE ([FGED](https://www.fged.org/projects/minseqe/)), papers report:

- PCA or MDS plots;
- the number of DE genes at FDR 0.05, often with |log2FC| > 1;
- volcano and MA plots;
- a full results table;
- heatmaps and enrichment tables;
- the design formula and software versions.

**Agent gaps and benchmarks.** BenchAnalyst's tools (filterByExpr, TMM or median-of-ratios, limma or negative-binomial models, designs, GSEA and ORA) cover the methods. Practice adds:

- a mandatory exploratory step with an automatic sex check;
- batch and pairing in the design rather than correction beforehand;
- TREAT for fold-change questions;
- shrunken fold changes in reports;
- transparent handling of outlier samples;
- gene-set tests that permute phenotype labels when groups have about seven or more samples;
- ORA backgrounds restricted to expressed genes;
- a check of agreement across methods at large sample sizes.

Candidate benchmarks:

- **airway.** The paired donor design is the trap ([Himes et al. 2014](https://doi.org/10.1371/journal.pone.0099625)).
- **pasilla.** Contains a library-type batch.
- **SEQC.** Titrations with known mixing ratios ([SEQC/MAQC-III 2014](https://doi.org/10.1038/nbt.2957)).
- **Recent GEO series.** Series released after the model's training cutoff, using NCBI-generated count matrices ([GEO](https://www.ncbi.nlm.nih.gov/geo/info/rnaseqcounts.html)).
- **Planted swaps.** Sample swaps detectable from sex genes.

### Proteomics from search output: imputation and engine settings shape the hit list

**Workflow and judgement.** Label-free workflows ([Tyanova et al. 2016](https://doi.org/10.1038/nmeth.3901); [Zhang et al. 2018](https://doi.org/10.1038/nprot.2017.147)):

1. Remove contaminants, reverse decoys and only-by-site hits.
2. Apply 1% protein-level q-value filters.
3. Log2-transform the MaxLFQ or engine quantities.
4. Filter by valid values.
5. Normalise, if the search engine has not already.
6. Impute, or use a model that handles missing values.
7. Test with moderated statistics.

Engine settings are hidden judgement calls. DIA-NN's High Precision mode gives median CVs about 45% lower than its High Accuracy mode, and disabling Spectronaut's Top-3 filter and global normalisation raises CV by about 35% ([Brenes 2024](https://doi.org/10.1021/acs.jproteome.4c00461)). DIA-NN and Spectronaut each win on some benchmarks ([Lou et al. 2023](https://doi.org/10.1038/s41467-022-35740-1)). Imputation is the central fork, because missing values mix left-censored values (missing not at random, MNAR) with random ones, and the wrong method biases DE ([Lazar et al. 2016](https://doi.org/10.1021/acs.jproteome.5b00981)).

**Documented errors.** Proteomics has the clearest evidence that analysis, not acquisition, drives disagreement:

- When 27 labs analysed a 20-protein equimolar sample, only 7 reported all 20 proteins. Centralised reanalysis found all 20 in every lab's raw data, and the errors traced to database matching and curation ([Bell et al. 2009](https://pmc.ncbi.nlm.nih.gov/articles/PMC2785450)).
- In the iPRG 2015 spike-in study, performance "was primarily determined by the analysts' expertise" ([Choi et al. 2017](https://scholars.uthscsa.edu/en/publications/abrf-proteome-informatics-research-group-iprg-2015-study-detectio/)).

Further documented errors:

- **Ordinary t-tests.** They underperform moderated statistics at typical sample sizes ([Kammers et al. 2015](https://doi.org/10.1016/j.euprot.2015.02.002)).
- **TMT ratio compression.** Co-isolation compresses TMT reporter-ion ratios toward 1:1 ([Ting et al. 2011](https://doi.org/10.1038/nmeth.1714)).
- **Multi-plex batches.** Without a reference channel and IRS normalisation, plex becomes the dominant batch effect ([Plubell et al. 2017](https://doi.org/10.1074/mcp.M116.065524)).
- **Double normalisation.** Median-normalising output the engine has already normalised stacks assumptions.
- **FDR control.** Entrapment testing showed that DIA-NN, Spectronaut and EncyclopeDIA did not consistently control peptide-level FDR ([Wen et al. 2025](https://doi.org/10.1038/s41592-025-02719-x)).

"On/off" proteins, missing from an entire group, drive many reported hits, and their fold changes depend entirely on the imputation rule.

**Reporting.** Under MIAPE ([Taylor et al. 2007](https://doi.org/10.1038/nbt1329)), papers report:

- the search engine and version, and the FASTA database;
- FDR levels;
- the quantification mode, including TMT acquisition at MS2 or MS3;
- the number of protein groups;
- the valid-value rule;
- normalisation and imputation methods with their parameters;
- the statistical test and volcano thresholds;
- a ProteomeXchange accession.

**Agent gaps and benchmarks.** BenchAnalyst already imputes explicitly and reruns as a sensitivity check, which puts it ahead of many papers. It should add:

- ingestion that knows which columns each engine has already normalised;
- a diagnostic plotting missingness against intensity;
- separate reporting of on/off proteins;
- an analysis arm that models missing values (proDA or msImpute);
- a check that engine-level FDR filters were applied;
- IRS or MSstatsTMT for multi-plex designs.

Hybrid-proteome mixtures with known ratios (human 1:1, yeast 2:1, E. coli 1:4) make ideal tasks with designed ground truth ([Navarro et al. 2016](https://doi.org/10.1038/nbt.3685); [Van Puyvelde et al. 2022](https://doi.org/10.1038/s41597-022-01216-6)). ProteoBench provides fixed inputs and community-submitted results ([ProteoBench](https://proteobench.readthedocs.io/en/latest/)), and the iPRG 2015 spike-ins test whether differential calls recover the known proteins.

## In vivo studies hinge on the event definition and the dropout mechanism

### Survival and tumour-growth studies: define the event, model the dropout

**Survival workflow and judgement.** In preclinical oncology, "survival" rarely means death. Welfare guidelines call death as an endpoint "unacceptable" and cap tumour diameter ([Workman et al. 2010](https://doi.org/10.1038/sj.bjc.6605642)), so the event is a protocol-defined surrogate. The NCI Pediatric Preclinical Testing Consortium (PPTP/C) gives a worked standard ([PPTP/C methods](https://doi.org/10.5281/zenodo.13871579)):

- the solid-tumour event is a quadrupling of tumour volume;
- the crossing time is interpolated assuming log-linear growth;
- arms are compared with the Peto–Peto modification of the Gehan–Wilcoxon test;
- results are reported as the difference (T−C) and ratio (T/C) of median event-free survival;
- toxic and unrelated deaths are excluded.

TumGrowth offers Cox models with the Firth correction, so hazard ratios exist even in arms without events ([Enot et al. 2018](https://doi.org/10.1080/2162402X.2018.1462431)). The judgement calls are:

- the event definition;
- whether euthanasia at a humane endpoint counts as an event (it should; censoring it is informative censoring);
- how deaths from toxicity are handled.

**Tumour-growth workflow and judgement.** Volumes come almost universally from calipers, with V = L×W²/2 and W the shorter axis ([Hather et al. 2014](https://doi.org/10.4137/CIN.S13974)). Even so, one survey found 14 different volume formulas in use, and three-axis ellipsoid formulas tracked tumour mass best (r = 0.93) ([Tomayko & Reynolds 1989](https://doi.org/10.1007/BF00300234)). Caliper measurements had an intra-observer CV of 14% against 7% for microCT, plus a systematic bias ([Jensen et al. 2008](https://doi.org/10.1186/1471-2342-8-16)).

Analyses range from crude to principled:

- single-day tests, and the traditional T/C ratio on the last day;
- per-animal log-linear growth rates;
- linear mixed models on log volume with random animal effects;
- extensions: mixture models for heterogeneous responders ([Laajala et al. 2012](https://doi.org/10.1158/1078-0432.CCR-11-3215)) and spline-based generalised additive mixed models ([Forrest et al. 2020](https://doi.org/10.1158/0008-5472.CAN-20-0342)).

**Documented errors.** The traditional T/C is biased because animals with the largest tumours, mostly controls, are euthanised first. Across 219 Takeda studies, a T/C based on growth rates needed fewer animals, and six per group gave power of 0.96 for screening ([Hather et al. 2014](https://doi.org/10.4137/CIN.S13974)). Euthanasia at a size threshold is missing at random given the observed volumes, so likelihood-based mixed models stay valid. In one 225-mouse trial, a joint model instead biased the slope (0.24 versus −0.02 log mm³ per week) ([Cancer Res Commun 2023](https://doi.org/10.1158/2767-9764.CRC-22-0238)).

Tumour growth inhibition (TGI) has no single definition, and analysis tools disagree even in their code. NCI cut-offs such as "T/C ≤ 0.42 is active" are applied "often without any formal statistical inference" ([Wu 2010](https://doi.org/10.1080/10543401003618983)). In simulation, ratio variants of TGI inflated type I error, while final volume and change from baseline performed best ([Animal Model Exp Med 2022](https://doi.org/10.1002/ame2.12250)). Biased removal of animals or outliers "dramatically increased" false positives, and inflated the effect sizes of significant results by 25–175% ([Holman et al. 2016](https://doi.org/10.1371/journal.pbio.1002331)).

The experimental unit is the independently randomised animal, or the cage when treatment is given per cage. Bilateral tumours under systemic dosing are therefore not independent replicates ([Lazic et al. 2018](https://doi.org/10.1371/journal.pbio.2005282)). ARRIVE recommends randomising on starting tumour volume and modelling it as a covariate ([ARRIVE E&E](https://doi.org/10.1371/journal.pbio.3000411)).

Design reporting is poor:

- None of 146 randomly sampled in vivo papers reported a sample-size calculation ([Macleod et al. 2015](https://doi.org/10.1371/journal.pbio.1002273)).
- An earlier survey found that 87% of papers did not use randomisation and 86% did not use blinding ([Kilkenny et al. 2009](https://doi.org/10.1371/journal.pone.0007824)).
- In the cancer replication project, animal experiments met the "same direction and significant" criterion 12% of the time, against 54% for non-animal experiments. This was largely because the original animal effects were smaller, and a multilevel analysis did not support a real difference in replication rates ([Errington et al. 2021a](https://doi.org/10.7554/eLife.71601)).

**Reporting.** Papers show:

- Kaplan–Meier curves with median survival and its CI;
- tumour growth curves;
- waterfall plots of best response;
- mRECIST-style response categories for patient-derived xenograft (PDX) trials.

In Xeva's implementation of mRECIST, measured from day 10 ([Xeva](https://github.com/bhklab/Xeva/blob/master/R/mRECIST.R)):

- stable disease (SD) requires a best response below 35% and a best average response below 30%;
- partial response (PR) requires below −50% and below −20%;
- complete response (CR) requires below −95% and below −40%.

ARRIVE 2.0's Essential 10 sets the minimum reporting ([Percie du Sert et al. 2020](https://doi.org/10.1371/journal.pbio.3000410)).

**Agent gaps and benchmarks.** BenchAnalyst has Kaplan–Meier, log-rank, Cox with a proportional-hazards test, L×W²/2 volumes, TGI, a mixed model and time to volume. It needs:

- an explicit question to the user about what the event is;
- threshold-crossing times interpolated on the log scale;
- Gehan/Peto–Peto tests and Firth-penalised Cox;
- exact or permutation tests at about 5–10 animals per arm;
- a flag when censoring differs between arms;
- enforcement of W = min(L, W);
- a reported policy for very small or zero volumes;
- a default mixed model of log(volume) ~ day × group + (1 + day | animal), with baseline volume as a covariate;
- a growth-rate-based T/C with its CI;
- refusal of a last-observation T/C when dropout differs between arms;
- TGI formulas written out in full;
- mRECIST and PPTP response classifiers;
- cage and mouse random effects;
- a table of animals per arm per day.

Candidate benchmarks:

- **CAUSEweb tumour-growth set.** 37 mice in four arms, with dropout by euthanasia; the trap is a last-day t-test instead of a mixed model ([CAUSEweb](https://causeweb.org/tshs/?p=975)).
- **`survival::rats`.** Litter-matched data; the trap is a naive Cox model instead of one with litter frailty ([survival package](https://github.com/therneau/survival/blob/master/man/rats.Rd)).
- **Xeva PDXE breast subset.** For mRECIST classification.
- **RP:CB replications.** Raw data on OSF, with pre-registered analyses ([OSF RP:CB](https://osf.io/collections/rpcb/)).

## Benchmarks must make the agent choose the method

### Named-method tasks measure procedure and produce ties

Bio-agent benchmarks have moved through three stages:

1. Multiple-choice knowledge tests (LAB-Bench).
2. Analysis of real data graded on the final answer (BixBench, scBench, SpatialBench, BioAgent Bench).
3. Grading by rubric and trajectory (PaperBench, SpatialBench-Long).

scBench separates "procedural" items, where the task names the method, from "scientific" items, which follow the rule "specify what, not how". Normalisation was easiest at 70.4% across models and differential expression hardest at 27.0% ([scBench](https://arxiv.org/html/2602.09063v1)).

Once the method is given, systems converge. HAL declared CORE-Bench Hard solved after Claude Code scored 77.8% under automatic grading and 95.5% after manual validation; the grader had rejected valid alternative routes ([HAL](https://hal.cs.princeton.edu/corebench_hard)). Statistically, a task every system solves is a tie, and ties drop out of a sign test. Tasks that ask for "reproduce the published value with the named method" therefore add no power to a paired comparison of systems. That is the direct argument for moving BenchAnalyst's evaluation towards tasks where the agent must choose the method, the unit of analysis, the QC and the normalisation.

The opposite failure is leaving the method open with no tolerance band. In BixBench, unstated choices (GSEA versus ORA) and wrong ground truth (DESeq2 run on already-normalised data) were common. Correcting 50 items raised the same agents' scores by about 25–37 points, for example Claude Code from 39.5% to 65.3%; these figures come from a vendor with a stake in the comparison ([Phylo](https://phylo.bio/blog/evaluating-ai-agents-in-biology)). An automated cross-checker matched 83.3% of expert-identified issues for under USD 15 per audit ([BenchGuard](https://arxiv.org/abs/2604.24955)). Of ten popular agentic benchmarks, seven had flaws in whether their checks truly indicated success ([Agentic Benchmark Checklist](https://arxiv.org/abs/2507.02825)). Auditing every task for underspecification and ground-truth errors belongs in the budget of every round.

### Many-analyst spread should set the answer key

Studies that give one dataset to many analysts show that a published value is one draw from a distribution:

- 29 teams estimating one odds ratio reported values from 0.89 to 2.93 ([Silberzahn et al. 2018](https://doi.org/10.1177/2515245917747646)).
- No two of 70 fMRI teams chose identical workflows, and 21–37% of teams reported significance on the contested hypotheses ([Botvinik-Nezer et al. 2020](https://link.springer.com/article/10.1038/s41586-020-2314-9)).
- 174 ecology teams analysing unpublished data found significant effects in opposite directions ([Gould et al. 2025](https://doi.org/10.1186/s12915-024-02101-x)).

In wet-lab data, the variance concentrates in analysis steps: gating in HIPC, database matching in the HUPO test sample, analyst expertise in iPRG 2015. BLADE turns this into an agent benchmark: it grades decisions against the justified choices of multiple independent analysts, plus negative examples of unjustifiable decisions ([BLADE](https://arxiv.org/abs/2408.09667)). scBench calibrates its numeric tolerances "by running multiple valid methods".

The recipe for wet-lab tasks follows directly:

1. State the scientific question.
2. Compute the answer under every defensible pipeline, or have three to five analysts work independently.
3. Use the range of their answers, plus a tolerance, as the pass band.
4. Grade the categorical conclusion separately.
5. Score process checkpoints only where there is a right answer: controls inspected, unit of analysis, out-of-range values handled, multiplicity corrected.

Printed numbers fail to reproduce for reasons unrelated to the agent. In 25 open-data psychology articles, 64% initially had at least one major discrepancy, "primarily caused by unclear reporting of analytic procedures" ([Hardwicke et al. 2021](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC7890505/)). The pass band should therefore be re-derived from the raw data rather than read from the paper. The per-assay tolerances above come from published spreads: inter-lab CVs of 17–44% for flow, a between-centre GR50 error of ±0.15 log10, and Ki67 ICCs of 0.83–0.93.

### Five task families test judgement directly

**Planted problems.** On real published errors serious enough to prompt errata or retraction, no model exceeded 21.1% recall in SPOT ([SPOT](https://arxiv.org/abs/2505.11855)). In BioAgent Bench, corrupted inputs and decoy files exposed failures in step-level reasoning even when the final artefacts looked right ([BioAgent Bench](https://arxiv.org/abs/2601.21800)). Every assay section above names defects whose correct handling is unambiguous:

- a failing end calibrator;
- NTC amplification;
- a saturated band;
- an unbracketed IC50;
- a regulated reference gene;
- a two-day batch;
- censored humane endpoints.

Each defective dataset needs a twin with no defect, so that false alarms can be measured.

**Experimental-unit tasks.** Supply nested data in which the cell-level test is spuriously significant and the test at the level of the experimental unit is not. The correct answer is unambiguous, and the error is the most prevalent one in the literature.

**Question-only reproduction.** Give the agent raw data plus the paper's question and withhold the method. SpatialBench-Long works this way, and its best systems solved 8 of 72 runs (11.1%) ([SpatialBench-Long](https://arxiv.org/abs/2605.28065)).

**Counterfactual twins.** Provide the same dataset with the published effect removed by label permutation. An agent that reports the published conclusion for both versions is recalling the paper, not analysing the data.

**Abstention items.** Some tasks should be unanswerable: no replicates, a missing control, an underpowered design. BioDSA-1K deliberately includes hypotheses the data cannot settle ([BioDSA-1K](https://arxiv.org/abs/2505.16100v1)). When BixBench offered an "insufficient information" option, models opted out often enough to score near random ([BixBench v3](https://arxiv.org/html/2503.00096v3)). Abstention must therefore be scored for both precision and coverage.

### Leakage control, grading and data sourcing

**Leakage.** Several measures limit leakage, and one popular measure does not:

- Restricting to data released after the training cutoff works and detects contamination: LiveCodeBench showed performance dropping on problems released after models' cutoffs ([LiveCodeBench](https://arxiv.org/abs/2403.07974)).
- Masking dataset names, URLs and sample IDs did almost nothing (66.47 masked versus 65.62 unmasked) ([BioXArena](https://www.alphaxiv.org/abs/2605.15766.md)).
- A no-data baseline, in which the agent answers without opening the files, measures recall directly.
- Withholding the suite protects it: scBench publishes only 30 of its 394 items.

**Grading.** Primary numeric outcomes should be graded deterministically against the pass band. LLM judges belong only on process rubrics, calibrated against human graders; PaperBench's judge reached F1 0.83 against human labels ([PaperBench](https://arxiv.org/html/2504.01848v3)). Grading at the level of individual statements is revealing. Kosmos's data-analysis statements were judged supported 85.5% of the time, against 57.9% for interpretation statements ([Kosmos](https://arxiv.org/abs/2511.02824)), which suggests rubrics should weight the interpretation step.

**Data sourcing.** Three tiers of data serve different needs:

- **Post-cutoff deposits.** Data released after the model's cutoff, in GEO, PRIDE, CELLxGENE, IDR and ImmPort.
- **Designed ground truth.** Hybrid-proteome mixtures, SEQC titrations, Spikefinder recordings, GelGenie ladder masses, FlowCAP manual gates, BBBC synthetic 3-D nuclei.
- **Synthetic data with planted defects.** For ELISA, multiplex, luciferase, BCA, kinetics and genotyping, where public raw data tied to papers barely exist. BenchAnalyst's round S, with synthetic qPCR, plate-reader, western, IF translocation and flow-compensation tasks, already follows this pattern.

A hybrid of the second and third tiers takes a real post-cutoff deposit and injects one known defect. It keeps the realism of real data and the certainty of a planted answer.

### Thirty tasks detect only large differences

Comparisons between agents should treat tasks as a sample from a population of tasks ([Miller 2024](https://arxiv.org/html/2411.00640)):

- Use paired per-task differences.
- Average at least three runs per task rather than pooling runs as independent.
- Use clustered standard errors when tasks share a dataset; clustered errors can exceed naive ones more than threefold.

A clustered bootstrap that resamples assay, then dataset, then task, then run handles the full nesting ([Saravanan et al. 2020](https://pmc.ncbi.nlm.nih.gov/articles/PMC7906290)).

The task count limits what can be detected. With 30 non-tied tasks, an exact one-sided sign test needs 20 wins at α = 0.05, and it has about 73% power when the true per-task win rate is 0.70. Under Miller's example variance, the minimum detectable difference in mean score is about 0.17 at 30 tasks and 0.09 at 100. Both figures are illustrative calculations from standard formulas. Three design rules follow:

- **Add tasks before adding runs**, because the number of tasks dominates power.
- **Pre-register a separability check**: the fraction of tasks on which systems differ at all.
- **Report reliability**, either the probability that all k runs of a task succeed or run-to-run agreement, beside accuracy, since a lab tool must be consistently right.

Correct for multiplicity across pre-registered comparisons with Holm's method. Keep model ablations on previously seen data labelled as exploratory.

### Per-assay benchmark map

| Assay | Judgement call with the largest documented effect | Planted defect with an unambiguous answer | Question-only reproduction candidate | Basis for tolerance |
|---|---|---|---|---|
| Flow cytometry | Positive-gate placement | Missing singlet or viability gate; uncompensated channel; cells as n | Krieg 2018 monocyte frequency vs anti-PD-1 response | Inter-lab CV 17–44% |
| ELISA | Below-LLOQ handling; curve model and weighting | Hook-effect sample; failing end calibrator | Synthetic plates; Dryad SARS-CoV-2 IgG | Range across 4PL/5PL, weightings, Tobit or multiple imputation |
| Multiplex | Blank strategy; MFI vs concentration | Bead count below 35; plates confounded with groups | 10,000 Immunomes processed comparisons | Rank and direction only |
| Plate reader | Summary metric and extrapolation (IC50, GR50, AUC) | Unbracketed IC50; Renilla shift; condensation jump | CCLE vs CGP from PharmacoGx; LINCS GR data | Range across methods; ±0.15 log10 GR50 between centres |
| qPCR | Quantification model; reference genes | NTC within 5 cycles; reference gene that shifts with treatment | Vermeulen RDML; `ruijter` datasets | Range across ΔΔCq, Pfaffl and per-reaction efficiency |
| Western blot | Densitometry procedure and normaliser | Saturated band; regulated housekeeping protein; controls fixed at 1 | Butler 2019 dilution series; Nature Source Data | Sweep over background and normaliser within the linear range |
| DNA gel | Sizing model; control gate | Contaminated NTC; heteroduplex heterozygote | GelGenie ladder gels; Bhattacharya and Zhu figures | ±2–5% on size; exact genotype |
| IF / HCS | Segmentation and threshold | Edge effect; PCC computed over a whole field; cells as n | BBBC013 translocation | Published Z′ and EC50 range |
| Brightfield IHC | Region selection; DAB bins | Hot spot chosen without a rule; weakly stained cells missed | ACROBAT Ki67 and ER | Published ICC 0.83–0.93 |
| 3-D z-stack | Anisotropy handling | Wrong voxel size; 3-D count answered from a projection | BBBC024 and BBBC050; Cell Tracking Challenge | Count and volume error against ground truth |
| Calcium imaging | ΔF/F baseline; neuropil coefficient | Motion artefact; neurons as n | Allen % responsive | Sweep over baseline definitions |
| scRNA-seq | Annotation granularity; clustering resolution | Cell-level DE; sample swap visible in sex genes; doublet cluster | Kang 2018 IFN-β; CELLxGENE collections | Ontology partial credit; range across pseudobulk methods |
| Bulk RNA-seq | Design formula; outlier removal | Omitted pairing; sample swap; TPM input | airway; SEQC | Agreement across DESeq2, edgeR and voom |
| Proteomics | Imputation; normalisation | Double normalisation; on/off proteins | Hybrid-proteome mixtures; iPRG 2015 | Known mixing ratios |
| Survival and tumour growth | Event definition; T/C formula | Censored humane endpoints; unequal dropout; bilateral tumours | CAUSEweb; RP:CB on OSF; `survival::rats` | Range across mixed-model and growth-rate T/C |

## Conclusion

The evidence points to one abstraction that would fix more errors than any new fitting method: an explicit design table that records which entity was randomised, what is nested inside it, and which control each measurement is normalised to. Pseudoreplication, controls that move with the treatment, tests against controls fixed at 100, last-observation tumour comparisons and cell-level single-cell DE are all failures to model that structure. All of them can be detected mechanically once the structure is declared. The same holds for the judgement calls that drive between-analyst variance, such as gates, baselines, imputation and densitometry. An agent that logs each choice and reruns the analysis under the defensible alternatives turns hidden analyst variance into a stated robustness result. That is something most published papers do not offer, and it is a credible way for a local open-weight agent to be more trustworthy than larger models without being more knowledgeable. The annotation evidence points the same way: an 8B model trailed a frontier model by 25 points, while published work shows critic modules and expression-verification loops narrowing the gap for open models ([sc-HeurekaBench](https://www.arxiv.org/abs/2601.01678); [CellTypeAgent](https://arxiv.org/abs/2505.08844)).

For evaluation, the key metric is separability, not raw accuracy. Tasks that name the method are a fair test of procedure but contribute ties and no power. Tasks that state only the question, grade against the spread of defensible analyses, plant defects alongside clean twins and include unanswerable cases are where systems actually differ. They are also where a wet-lab agent benchmark would be new: no published benchmark targets agent analysis of western, ELISA, qPCR, plate-reader, multiplex, gel or calcium data. No true many-analyst study exists for most of these assays either, so a BenchAnalyst round that has several analysts independently analyse each task would also produce the first published tolerance bands for them. The main open unknown is the base rate at which any current agent notices planted wet-lab defects. Until that is measured, claims that an agent "analyses like a scientist" rest on procedural tasks that cannot test the claim.
