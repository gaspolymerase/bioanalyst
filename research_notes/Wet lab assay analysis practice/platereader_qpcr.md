# How published studies analyse plate-reader assays and qPCR: practice, judgement calls, errors and benchmark data (for BenchAnalyst)

Scope: dose-response (CellTiter-Glo, MTT, resazurin), BCA/Bradford, dual-luciferase, kinetics and growth curves, and qPCR. Notes compiled 2026-12-05.

Citation key: most sources were opened or searched in this session. A dagger (†) marks a citation given from prior knowledge whose DOI or content was not re-opened in this session. These are standard references and the DOIs are believed correct, but the report writer should spot-check them before final use.

BenchAnalyst's current tools, for reference:
- **Plate reader:** blank and vehicle normalization, 4PL with relative or absolute IC50, BCA standard curves, dual-luciferase ratios with paired controls, kinetics (Vmax, lag, growth rate, doubling time) and Z'.
- **qPCR:** QC, efficiency from standard curves, Livak/Pfaffl/qbase, geNorm, melt checks and LOQ.

---

## Q1. Dose-response, IC50/EC50 and GR metrics from viability assays: what analysts do, judgement calls, errors, reproducibility and reporting

### Takeaway
Real practice goes well beyond "fit a 4PL and read off the IC50". Published screens and methods papers:
- define relative vs absolute IC50 explicitly, and only report IC50s that the tested range brackets;
- treat flat and partial curves with explicit rules (F-test against a flat model; GR50 = +∞ when the curve never crosses 0.5; no extrapolation more than about 10× past the top dose);
- increasingly report proliferation-corrected GR metrics and area-type metrics alongside, or instead of, IC50;
- model plate effects with layout-aware methods (B-score fails when many wells are active);
- treat the viability readout itself (ATP vs cell count) as a source of bias.

The CCLE–GDSC dispute showed that assay, concentration range and summary-metric choices can make two large screens disagree, even when the same cell lines agree on genomics.

### Cited Findings

**Relative vs absolute IC50, and curve-fit rules (NIH Assay Guidance Manual, AGM)**
- **Definitions.** The fitted IC50 parameter is the *relative* IC50: the concentration giving a response halfway between the fitted top and bottom. The *absolute* IC50 is the concentration giving exactly a 50% response. The AGM recommends the relative IC50 for most assays and notes that both are usually just called "IC50", without saying which one was used. An older NCGC version says use of the absolute IC50 is "discouraged". — [AGM, Assay Operations for SAR Support (NBK91994)](https://ncbi.nlm.nih.gov/books/NBK91994); [AGM PDF NBK91993](https://ncbi.nlm.nih.gov/books/NBK91993/pdf/Bookshelf_NBK91993.pdf); [archived NCGC manual](https://webarchive.library.unt.edu/eot2008/20090131052550/http://www.ncgc.nih.gov/guidance/section11.html)
- **Allowed models.**
  - 3- or 4-parameter logistic fits are acceptable. A 2-parameter fit is not, although Top may be fixed at 100 and Bottom at 0 "under appropriate conditions".
  - Cubic spline fits are not recommended unless a statistician supports them.
  - The IC50's fitting error should not exceed 100% of the IC50. An older NCGC version set the limit at less than 40%. — [AGM NBK91994](https://ncbi.nlm.nih.gov/books/NBK91994); [archived NCGC section 11](https://webarchive.library.unt.edu/eot2008/20090116203335/http://www.ncgc.nih.gov/guidance/section11.html)
- **Bracketing rule.** The reported IC50 must lie inside the tested concentration range, with at least one data point on each side. To derive a Ki from an IC50, the response data must span 50%. — [AGM NBK91994](https://ncbi.nlm.nih.gov/books/NBK91994)
- **Absolute IC50 needs the curve to cross 50%.** The absolute IC50 exists only if the inhibitor brings the response below 50%. — [GraphPad FAQ #1566, relative vs absolute IC50](https://www.graphpad.com/support/faq/relative-vs-absolute-ic50/)
- **Guidance on design for accurate IC50 estimation.** †[Sebaugh 2011, Pharm Stat 10:128, "Guidelines for accurate EC50/IC50 estimation"](https://doi.org/10.1002/pst.426) covers the number and placement of concentrations, and how many must fall on each asymptote.

**GR metrics (Hafner et al. 2016, Nature Methods 13:521–527)**
- **Why IC50 and Emax are confounded.** Both depend on how many cell divisions happen during the assay. This creates artefactual genotype–sensitivity correlations. — [Hafner et al. 2016, PMC4887336](https://pmc.ncbi.nlm.nih.gov/articles/PMC4887336/); [LINCS summary](https://lincs.hms.harvard.edu/hafner-natmethods-2016/index.html)
- **The GR value.** GR(c,t) = 2^(k(c,t)/k(0)) − 1, where k is the growth rate. GR lies between 0 and 1 for partial inhibition, equals 0 at cytostasis, and lies between 0 and −1 for cell killing. Computing it requires the cell count at the time of treatment (time zero), in addition to the treated and control end-point counts. — [Hafner 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4887336/); [GRmetrics vignette](https://bioconductor.statistik.tu-dortmund.de/packages/3.6/bioc/vignettes/GRmetrics/inst/doc/GRmetrics-vignette.html)
- **Fitting rules (directly adoptable):**
  - Model: GR(c) = GRinf + (1 − GRinf)/(1 + (c/GEC50)^hGR).
  - Bounds: hGR between 0.1 and 5; GRinf between −1 and 1; GEC50 allowed up to two orders of magnitude outside the tested range.
  - Flat-curve test: an F-test (p = 0.05) of the sigmoid against a flat line. If the sigmoid is not significantly better, the response is called flat.
  - If GRinf > 0.5, "the GR50 value is not defined and is therefore set to +∞".
  - Discard any GR50 more than an order of magnitude above the highest tested concentration.
  - GRAOC (area over the GR curve) is the most reliable metric when the curve does not plateau. — [Hafner 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4887336/)
- **Size of the confound.**
  - In RPE-1 cells with BRAF(V600E), division time rose about 3-fold, the etoposide IC50 rose 100-fold and Emax went from 0.25 to 0.6. GR50 and GRmax barely changed.
  - IC50 and Emax converge only after about 3 divisions (~60 h). GR metrics stabilize after the first division.
  - Reanalysis of Heiser et al.: IC50 correlated with division rate for cell-cycle inhibitors (Spearman p < 10⁻⁶⁶, N = 2956). The correlation disappeared when GR50 was used. — [Hafner 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4887336/)
- **Tools.** The GR calculator and browser are at grcalculator.org; code is at github.com/sorgerlab/gr50_tools; there is a Bioconductor GRmetrics package. — [Hafner 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4887336/); [LINCS summary](https://lincs.hms.harvard.edu/hafner-natmethods-2016/index.html)
- **Earlier argument.** †[Fallahi-Sichani et al. 2013, Nat Chem Biol 9:708](https://doi.org/10.1038/nchembio.1337) argued that potency (IC50) misses variation in Emax and slope across cell lines, and that "metrics other than potency" should be reported.
- **Other area- and score-type metrics:**
  - CCLE's "activity area" (area above the response curve): †[Barretina et al. 2012, Nature 483:603](https://doi.org/10.1038/nature11003).
  - The drug sensitivity score (DSS): †[Yadav et al. 2014, Sci Rep 4:5193](https://doi.org/10.1038/srep05193).
  - GDSC reports AUC "as a fraction of the total area between the highest and lowest screening concentrations". — [GDSC/DepMap Sanger docs](https://depmap.sanger.ac.uk/documentation/datasets/drug-sensitivity/)

**Multi-centre reproducibility (Niepel et al. 2019, Cell Systems 9:35)**
- **Size of disagreement.** Five LINCS centres received the same cells, drugs, media and SOP. GR50 values still initially differed by up to about 200-fold. After harmonization, the mean between-centre error in log10 GR50 was ±0.15 (about 1.4-fold), with 90% of values within about 2.5-fold. Within one centre, the error was 1.17-fold. — [Niepel 2019, PMC6700527](https://pmc.ncbi.nlm.nih.gov/articles/PMC6700527/); [PubMed 31302153](https://pubmed.ncbi.nlm.nih.gov/31302153/)
- **Readout effect.**
  - CellTiter-Glo (ATP) and direct cell counting gave GRmax values that differed by 0.61 for etoposide and 0.57 for palbociclib, but only 0.03 for neratinib.
  - For some drugs, GR50 could not be determined at all from CellTiter-Glo data.
  - The authors attribute this to drugs that change cell size or ATP metabolism, and they recommend direct counting. — [Niepel 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6700527/)
- **Plate and layout effects.**
  - Growth irregularities clustered in specific plate regions and varied with the plate batch, even from a single vendor.
  - Randomized compound dispensing turns this systematic error into random error that is easier to model.
  - Image-analysis algorithms that counted dead or multinucleated cells produced spurious positive GRmax values. — [Niepel 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6700527/)
- **Replicate design and dose range.** The reference design was 3 biological replicates × 3 technical replicates (3 wells on each of 3 plates), with biological replicates separated by at least one passage. Doses were 8 points in a √10-fold series over 4 logs. The dose range had to be drug-specific. — [Niepel 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6700527/)
- **Exposure time matters for some drugs.** Neratinib GR values ranged from 0 to 1 over 50 h; etoposide values stayed nearly constant. — [Niepel 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6700527/)

**HTS plate statistics: Z', B-score, edge effects and normalization**
- **Z'-factor.** Defined by †[Zhang, Chung & Oldenburg 1999, J Biomol Screen 4:67](https://doi.org/10.1177/108705719900400206) as Z' = 1 − 3(σp + σn)/|μp − μn|.
- **Statistical practice in HTS.** Reviewed by †[Malo et al. 2006, Nat Biotechnol 24:167](https://doi.org/10.1038/nbt1186): normalization, robust Z-scores, positional effects and replicate-based hit calling.
- **B-score.** Median-polish removal of row and column effects followed by MAD scaling: †[Brideau et al. 2003, J Biomol Screen 8:634](https://doi.org/10.1177/1087057103258285).
- **Edge effects.** Mitigated by letting plates rest at room temperature before incubation: †[Lundholt et al. 2003, J Biomol Screen 8:566](https://doi.org/10.1177/1087057103256465).
- **B-score breaks at high hit rates (Mpindi et al. 2015, Bioinformatics 31:3815).**
  - The B-score normalized high-hit-rate plates incorrectly because it depends on median polish.
  - Performance degraded beyond about 20% active wells (77/384).
  - The authors recommend scattered (not edge-only) control placement plus a polynomial least-squares or loess fit for dose-response plates. — [Mpindi 2015, PMC4653387](https://pmc.ncbi.nlm.nih.gov/articles/PMC4653387); [PubMed 26254433](https://www.pubmed.gov/26254433/)

**Large pharmacogenomic screens: how they process raw data**
- **GDSC1** (2009–2015): Syto60 or resazurin read at 72 h; 96/384-well plates; doses 9 points 2-fold or 5 points 4-fold (256-fold range); negative control is medium alone; positive control is blank wells with no cells. — [GDSC docs](https://depmap.sanger.ac.uk/documentation/datasets/drug-sensitivity/)
- **GDSC2**: CellTiter-Glo at 72 h; 1536-well plates; Echo acoustic dispensing; 7 doses (1000- or 1024-fold range); DMSO-treated negative controls. — [GDSC docs](https://depmap.sanger.ac.uk/documentation/datasets/drug-sensitivity/)
- **GDSC curve fitting.**
  - All curves are fitted simultaneously with the nonlinear mixed-effects model of Vis et al. (gdscIC50 R package). The shape parameter varies by cell line; the position parameter varies by cell line and compound.
  - Outputs are LN_IC50 (natural log), AUC and RMSE. Curves with RMSE > 0.3 are excluded. — [GDSC docs](https://depmap.sanger.ac.uk/documentation/datasets/drug-sensitivity/)
- **Why a multilevel model.** Vis et al. 2016 (Pharmacogenomics 17:691) found it gave estimates concordant with the earlier Bayesian model on well-behaved data, was "clearly superior" otherwise, reduced extreme IC50 estimates and ran orders of magnitude faster. — [TU Delft record](https://repository.tudelft.nl/record/uuid:16a195b7-ab7b-4b3f-aa58-c4ce9fe1a7d4)
- **Handling of inactive compounds differed between screens.** CGP (GDSC) extrapolated IC50s beyond the tested range with a Bayesian sigmoid model. CCLE reported the maximum tested concentration as a placeholder for inactive compounds. — [Haibe-Kains 2013, PMC4237165](https://pmc.ncbi.nlm.nih.gov/articles/PMC4237165/)

**The CCLE vs GDSC (CGP) controversy**
- **Haibe-Kains et al. 2013 (Nature 504:389; †[doi:10.1038/nature12831](https://doi.org/10.1038/nature12831)):**
  - The two screens shared 15 drugs and 471 cell lines.
  - Median Spearman correlation of drug response across studies was 0.35 for IC50 and 0.28 for AUC. Only 17-AAG (IC50 rs = 0.61) and PD0325901 (0.53) reached fair or moderate agreement; most drugs had rs < 0.5.
  - Gene expression for the same lines agreed well (median r = 0.85).
  - Even the control drug camptothecin, screened at two CGP sites with the same protocol, gave rs = 0.58.
  - The authors concluded that "standardization of response measurement protocols ... is essential". — [PMC4237165](https://pmc.ncbi.nlm.nih.gov/articles/PMC4237165/)
- **The investigators' reply.** The CCLE and GDSC teams argued for reasonable agreement after accounting for drugs with little variation in response: †[CCLE & GDSC investigators 2015, Nature 528:84, "Pharmacogenomic agreement between two cancer cell line data sets"](https://doi.org/10.1038/nature15736).
- **Geeleher et al. 2016 (Nature 540:E1).** On careful reanalysis of the same data they reached "much more positive conclusions". They called the original conclusions unsubstantiated and argued for methods that model the sources of variation. — [nature19838](https://www.nature.com/articles/nature19838)
- **Bouhaddou et al. 2016 (Nature 540:E9).** Using slope and AUC metrics they found "reasonable and statistically significant consistency". Cross-classification gave 88% agreement (κ = 0.55). Three drugs accounted for 48% of the inconsistent pairs. — [nature20580](https://www.nature.com/articles/nature20580.pdf)
- **Mpindi et al. 2016.** "Consistency in drug response profiling" (Nature 540, doi:10.1038/nature20171); content not retrieved in this session. — [Safikhani reply listing](https://www.nature.com/articles/nature20172)
- **Safikhani et al. 2016 (F1000Research), "Revisiting inconsistency".** They confirmed poor Spearman consistency for the targeted drugs. With new statistics they found moderate-to-good consistency for 2 broad-effect drugs and 3 targeted drugs, but no single metric worked for all targeted drugs. — [PMC5580432](https://pmc.ncbi.nlm.nih.gov/articles/PMC5580432)
- **A related F1000 paper** pointed to the intrinsic technical and biological noise of pharmacological assays as a likely major cause. — [DOAJ record, "Assessment of pharmacogenomic agreement"](https://doaj.org/article/4ff889a58ef74aa58f2a2faddabae771)
- **Genentech gCSI panel.** Haverty et al. 2016 (Nature 533:333) built this third panel and reanalysed the disagreement. — [doi:10.1038/nature17987](https://www.doi.org/10.1038/NATURE17987)
- **Hafner, Niepel & Sorger 2017 (Nat Biotechnol).** A correspondence arguing that alternative sensitivity metrics improve pharmacogenomics. Full text not retrieved (paywall). — [nbt.3882](https://www.nature.com/articles/nbt.3882)

**Comparing and reporting IC50s**
- **Comparing fitted curves.** GraphPad Prism offers two methods: the extra sum-of-squares F test (conventional, "totally arbitrary" p = 0.05 cutoff; Bonferroni-divide for multiple pairs) and AICc model comparison, which is not a hypothesis test. — [GraphPad: comparing fits](https://www.graphpad.com/guides/prism/latest/curve-fitting/reg_comparing_fits_with_anova.htm); [GraphPad FAQ #144](https://www.graphpad.com/support/faqid/144)
- **Comparing several groups.** Prism's ANOVA workflow takes each best-fit logIC50, its SE and the fit's degrees of freedom. IC50s are compared on the log scale. — [GraphPad FAQ #144](https://www.graphpad.com/support/faq/how-can-i-test-for-differences-among-three-or-more-curves-fitted-to-three-or-more-data-sets/)
- **Outliers.** ROUT robust nonlinear regression is the standard outlier method in Prism: †[Motulsky & Brown 2006, BMC Bioinformatics 7:123](https://doi.org/10.1186/1471-2105-7-123).
- **R implementation.** The `drc` package is the standard R tool for log-logistic fitting, model comparison and EC50 comparisons: †[Ritz et al. 2015, PLoS One 10:e0146021](https://doi.org/10.1371/journal.pone.0146021).

### Inferences
- **Fit outcomes BenchAnalyst should add:**
  - An explicit three-way result per curve: fitted, flat (F-test against a constant), or not reached. "Not reached" should be reported as "> max tested concentration" or "+∞", never an extrapolated number more than about 10× past the top dose.
  - The AGM bracketing check, so no IC50 is reported without data points on both sides.
- **Metrics and fit settings to add:** GR metrics (needs a time-zero plate), AUC/AOC normalized to the log-concentration range, and Hill-slope bounds (0.1–5) as defaults. Report which IC50 definition (relative or absolute) was used.
- **Replicates and comparisons.**
  - Fit each biological replicate separately and summarize logIC50 as mean ± SD or a 95% CI on the log scale. On the linear scale this gives asymmetric intervals.
  - Compare conditions with a t-test or ANOVA on per-replicate logIC50, or a global-fit F test with shared or unshared IC50.
  - Never treat technical wells as independent n. That is pseudoreplication, inferred from the Niepel 3 × 3 design.
- **Plate QC.** Add layout-aware plate diagnostics: edge and row/column heatmaps and a per-plate Z'. Warn when B-score is requested on plates with more than about 20% active wells, and offer loess against scattered controls instead.
- **Readout caveats.** Warn that ATP- and tetrazolium/resazurin-based readouts can diverge from cell counts for drugs that alter metabolism or cell size.
- **Reproduction tasks.** The CCLE/GDSC case is a natural agent benchmark. Recompute Spearman agreement for the 15 shared drugs from the raw dose-response data, varying IC50 vs AUC vs extrapolation rules, and test whether the agent reproduces the reported medians (0.35 and 0.28).

### Gaps
- Assay-specific interference for MTT, resazurin and CellTiter-Glo (reducing compounds, coloured compounds, incubation-time effects) is covered in the AGM "Cell Viability Assays" chapter (Riss et al., NBK144065). The NCBI page returned a CAPTCHA, so its specific cautions are not cited here.
- No authoritative source was retrieved on conventions for reporting IC50 confidence intervals (log-scale CI vs SE) in journals. GraphPad documentation is the main practical reference found.
- The content of Mpindi et al. 2016 and Hafner et al. 2017 (Nat Biotechnol) was not retrieved.
- The Haverty 2016 gCSI conclusions were not re-read in this session.
- Larsson et al. 2020 (Sci Rep, optimizing viability assays: DMSO, evaporation, edge effects) is believed relevant but was not verified.

---

## Q2. Protein quantification by BCA and Bradford: standard-curve model, working range, interferents and dilution into range

### Takeaway
Both assays are nonlinear over their full range. Vendors and methods notes favour a curvilinear (quadratic or 4PL) or point-to-point fit over a single straight line. Standards should be in the sample's own diluent, every sample read in the lower-middle part of the range (usually by running 2–3 dilutions), and interfering substances checked against the vendor's compatibility table. Reducing agents, copper chelators and strong buffers interfere with BCA.

### Cited Findings
- **Working ranges (Thermo Pierce BCA):**
  - Standard protocol (37 °C, or room temperature): 20–2,000 µg/mL.
  - Enhanced protocol (60 °C, 30 min): 5–250 µg/mL.
  - Using 10 µL of sample (1:20 sample-to-reagent) limits the range to 125–2,000 µg/mL.
  - The reducing-agent-compatible kit: 125–2,000 µg/mL. — [Thermo MAN0011430 BCA user guide](https://assets.thermofisher.com/TFS-Assets/LSG/manuals/MAN0011430_Pierce_BCA_Protein_Asy_UG.pdf); [Thermo MAN0011538, reducing-agent-compatible kit](https://assets.thermofisher.com/TFS-Assets/LSG/manuals/MAN0011538_Pierce_BCAProtein_Asy_ReducAgntComp_UG.pdf)
- **Standard curve procedure.** Plot blank-corrected A562 against BSA concentration and interpolate unknowns. Run a fresh standard curve with every assay, in duplicate for tubes and triplicate for plates. — [Thermo MAN0011430](https://www.thermofisher.com/TFS-Assets/LSG/manuals/MAN0011430_Pierce_BCA_Protein_Asy_UG.pdf)
- **Interferents.**
  - Reducing agents, copper chelators and solutions with very high buffering capacity interfere with BCA.
  - The standard kit is not compatible with thiols or reducing agents. For those samples Thermo suggests Bradford-type or 660 nm assays, or the reducing-agent-compatible kit (up to 5 mM DTT, 35 mM 2-mercaptoethanol or 10 mM TCEP).
  - Some substances, such as ascorbic acid, interfere even at very low concentrations.
  - The 1:20 tube protocol tolerates interferents better than the 1:8 microplate protocol. — [Thermo MAN0011538](https://assets.thermofisher.com/TFS-Assets/LSG/manuals/MAN0011538_Pierce_BCAProtein_Asy_ReducAgntComp_UG.pdf); [Thermo MAN0011614 microplate](https://assets.thermofisher.com/TFS-Assets%2FLSG%2Fmanuals%2FMAN0011614_Pierce_MicroplateBCAProteinAsy_ReducAgntComp_UG.pdf)
- **Thermo guidance on fitting and data analysis:**
  - "An assay does not need to be linear to be accurate" if an appropriate fitting algorithm is used.
  - Point-to-point fitting "will usually be more accurate than a linear fit" across the full range.
  - Subtract the zero-standard absorbance from all readings.
  - Run standards in triplicate, report SD and CV, and drop obvious outliers.
  - Prepare standards "preferably" in the same diluent as the samples.
  - Different proteins give different colour yields ("protein uniformity").
  - Results are best when samples fall in the lower-middle part of the range, so testing 2–3 dilutions is common.
  - The upper limit is where the curve's slope approaches zero. Dilution factors must be applied when back-calculating. — [Thermo: Protein assay data analysis](https://thermofisher.com/ca/en/home/life-science/protein-biology/protein-biology-learning-center/protein-biology-resource-library/pierce-protein-methods/protein-assay-data-analysis.html)
- **Linear regression over all standards is inadequate.** Thermo's tech note says a single linear regression across all standards on curved data "does not provide a good basis for interpolating test sample concentrations". — [Thermo TR0057, Reading standard curves](https://assets.thermofisher.com/TFS-Assets/LSG/Application-Notes/TR0057-Read-std-curves.pdf)
- **Quadratic fits in practice.** An Agilent application study fitted the BCA calibration with a quadratic, "as specified by the kit manufacturer", and found that a linear fit was inadequate. — [Agilent 5994-2618EN](https://www.agilent.com/cs/library/applications/analytical-performance-protein-quantification-5994-2618EN-agilent.pdf)
- **4PL fits in core-facility protocols.** A university core-facility BCA protocol tells users to switch plate-reader software to a four-parameter fit because it is more accurate than a linear fit. — [U. Guelph BCA protocol](https://www.uoguelph.ca/aac/system/files/Protocol_BCA_assay_Protein_Concentration.pdf)
- **Bradford linearization.** Bradford's nonlinearity can be linearized by using the A590/A450 ratio, which also increases sensitivity. — [Zor & Selinger 1996, Anal Biochem, PubMed 8660509](https://pubmed.ncbi.nlm.nih.gov/8660509/)
- **Original methods.** †[Smith et al. 1985, Anal Biochem 150:76 (BCA)](https://doi.org/10.1016/0003-2697(85)90442-7); †[Bradford 1976, Anal Biochem 72:248](https://doi.org/10.1016/0003-2697(76)90527-3).
- **BCA on luciferase lysates.** When measuring protein in Passive Lysis Buffer lysates, Promega says to dilute lysates in water or a detergent- and reducing-agent-free buffer, and to generate the BSA standard curve "in parallel under the same buffer conditions". — [Promega TM040 Dual-Luciferase manual](https://www.promega.com/-/media/files/resources/protocols/technical-manuals/0/dual-luciferase-reporter-assay-system-protocol.pdf)

### Inferences
- **Curve models.** BenchAnalyst's BCA tool should offer linear (restricted range), quadratic, 4PL and point-to-point models. Choose by back-calculated accuracy of the standards (% of nominal), not by R².
- **Range flags.** Flag any sample outside the lowest and highest non-blank standard as "out of range", and suggest a dilution to bring it into the lower-middle of the curve. Propagate the dilution factor automatically.
- **Replicate dilutions.** When a sample is measured at several dilutions, check that the dilution-corrected concentrations agree (parallelism). Non-agreement is a classic sign of interference.
- **Interferent check.** Ask for or record the sample buffer, and check it against a compatibility table (DTT, 2-ME, EDTA, detergents, high buffering capacity) before trusting a BCA result.
- **Standard protein.** Note that BSA and BGG standards give different absolute answers for the same sample, because colour yield varies by protein.

### Gaps
- No peer-reviewed head-to-head benchmark of quadratic vs 4PL vs linear BCA fits was found. Guidance comes mainly from vendors and core facilities.
- No public dataset was found with raw BCA or Bradford plate reads tied to a published result. This family may need synthetic or self-generated benchmark tasks.

---

## Q3. Dual-luciferase reporter assays: background, normalization pitfalls, ratio statistics and reporting

### Takeaway
Analysts subtract a background measured on non-transfected lysate for each luciferase, then normalize firefly to Renilla. Published artefacts show this ratio can mislead:
- the "control" Renilla plasmid can be transactivated or repressed by the treatment or co-transfected factor (2–9-fold effects documented);
- co-transfection ratios cause promoter squelching;
- firefly luciferase inhibitors paradoxically raise FLuc signal by stabilizing the enzyme.

Because the result is a ratio of ratios, best practice reports both raw channels as well as the normalized fold change, and does statistics on log-transformed ratios.

### Cited Findings
- **Purpose of the second reporter.** Normalizing the experimental reporter to the co-transfected control "minimizes experimental variability caused by differences in cell viability or transfection efficiency", and also pipetting and lysis differences. — [Promega TM040](https://www.promega.com/-/media/files/resources/protocols/technical-manuals/0/dual-luciferase-reporter-assay-system-protocol.pdf)
- **Trans effects and co-transfection ratio.**
  - Promega warns that "trans effects between promoters on cotransfected plasmids can potentially affect reporter gene expression", especially with strong promoters or enhancers. The size of the effect depends on the vector ratio and the cell type.
  - It recommends preliminary experiments to optimize the vector amounts and the experimental:control ratio. High ratios of experimental to control vector help suppress trans effects. Text extraction garbled the digits; the manual's stated range appears to be 10:1 to 50:1 or greater.
  - Measurement settings: integrate light over a defined window rather than peak flash, with a short pre-read delay followed by a 10 s measurement. — [Promega TM040](https://www.promega.com/-/media/files/resources/protocols/technical-manuals/0/dual-luciferase-reporter-assay-system-protocol.pdf)
- **Background determination.**
  - Background comes from the instrument, tube or plate, and from coelenterazine autoluminescence. Measure it with Passive Lysis Buffer lysate of non-transfected cells taken through both reagents. This constant background can be subtracted from all readings.
  - Residual firefly light after quenching (more than 100,000-fold) matters only if the Renilla signal is about 1,000-fold lower than the firefly signal. Incomplete mixing can cause inadequate quenching.
  - Linear ranges: at least 7 orders of magnitude for firefly and about 6 for Renilla. — [Promega TM040](https://www.promega.com/-/media/files/resources/protocols/technical-manuals/0/dual-luciferase-reporter-assay-system-protocol.pdf)
- **Renilla control affected by experimental factors (Ho & Strauss 2004, BMC Biotechnol 4:10).**
  - Co-expressed GATA-4 or GATA-6 raised Renilla expression from pRL-TK and pRL-SV40 by 2–8-fold. This caused "erroneous normalization of transfection efficiency and misinterpretation of results".
  - The assumption that the control plasmid is unaffected by co-transfected plasmids or treatment "is not always justified". — [PMC416485](https://pmc.ncbi.nlm.nih.gov/articles/PMC416485); [doi:10.1186/1472-6750-4-10](https://link.springer.com/doi/10.1186/1472-6750-4-10)
- **A second report.** The transcription factor skNAC affected pRL-TK by nearly 9-fold, so normalizing to it made skNAC falsely appear to repress the reporter. — [BioTechniques 2003, doi:10.2144/03345bm07](https://www.tandfonline.com/doi/pdf/10.2144/03345bm07) (identified via search summary; full text not opened)
- **Promega on normalization options.**
  - Over-transfecting the control can squelch the experimental reporter: a 10:1 firefly:Renilla co-transfection reduced the firefly signal by about 50%.
  - Viability counter-assays help when compound toxicity lowers reporter activity.
  - NanoLuc gives robust control signal at low co-transfection amounts. — [Promega PubHub: Normalization options](https://ch.promega.com/resources/pubhub/bioluminescent-reporter-assay-normalization/)
- **Firefly luciferase inhibitors increase FLuc signal.**
  - Inhibitors stabilize FLuc inside cells (its half-life is about 3–4 h), so the signal rises even though the compound inhibits the enzyme. FLuc inhibitors are enriched among apparent "activators" in FLuc reporter screens but not in screens using other reporters: [Auld et al. 2008, PMC2729322](https://pmc.ncbi.nlm.nih.gov/articles/PMC2729322).
  - PTC124 (ataluren) is the clearest example: [PMC2841876](https://pmc.ncbi.nlm.nih.gov/articles/PMC2841876).
  - Thorne et al. 2012 profiled 151 FLuc inhibitors: [RCSB 4E5D entry](https://www.rcsb.org/structure/4e5d).
  - Bortezomib and ixazomib protect FLuc from proteasomal degradation and mimic transcriptional activation: [Heidelberg record](https://heibib.ub.uni-heidelberg.de/search/Record/1566741424/Details).
- **Statistics on ratios (Jacobs & Dinman 2004, NAR 32:e160).**
  - A literature survey found "no consistent method for the statistical analysis" of dual-reporter data.
  - Each data point is a firefly/Renilla ratio, and the final readout is a "ratio of ratios" that is "inherently sensitive to propagation of the error" from each component.
  - The authors supply spreadsheet templates. — [PMC534638](https://pmc.ncbi.nlm.nih.gov/articles/PMC534638)
- **Reporting practice varies.** A 2021 systematic review of bicistronic and IRES reporter use found wide variation, and recommends reporting both the individual cistron (raw channel) data and the ratio. — [Int J Mol Sci 22:5193](https://mdpi.com/1422-0067/22/10/5193)
- **Typical vendor workflow.** Divide firefly RLU by Renilla RLU per well. The control signal does not need to be higher or lower than the experimental signal. — [Molecular Devices app note](https://www.moleculardevices.com/en/assets/app-note/br/measure-dual-luciferase-reporter-gene-activity-with-the-spectramax-mini-multi-mode-microplate-reader); [Promega PubHub](https://be.promega.com/resources/pubhub/bioluminescent-reporter-assay-normalization)

### Inferences
- **Renilla check per condition.** BenchAnalyst should test whether Renilla RLU differs across treatment groups (for example, an ANOVA on log Renilla). If it does, warn that the ratio may be biased and show un-normalized firefly alongside.
- **Signal floor.** Flag wells where either channel is within a few-fold of the non-transfected background.
- **Statistics on the log scale.** Run statistics on log(FLuc/RLuc), with biological replicates (independent transfections) as n. Express fold change vs the vehicle or empty-vector control as a back-transformed difference of log means, with asymmetric CIs. Ratio data are bounded below and right-skewed. This is an inference: no retrieved source states the log-transform rule explicitly for luciferase.
- **Compound screens.** When compounds are tested, add a cytotoxicity counter-screen flag and an "FLuc-inhibitor activator" caveat. Activation seen only in the FLuc channel should be flagged.
- **Paired normalization.** "Paired controls" in the current tool should also cover reporter vs empty-vector normalization: the promoter construct relative to pGL-basic under the same treatment. This is standard in promoter studies.

### Gaps
- No published quantitative survey of how often papers check Renilla stability was found.
- No guideline or paper was retrieved that explicitly prescribes log-transforming luciferase ratios. This is common practice, but in these notes it is an inference.
- Public raw luciferase plate data tied to papers are scarce (see Q6).

---

## Q4. Kinetic and growth-curve assays: growth models, lag and doubling time, Michaelis–Menten fitting, blank and pathlength corrections, condensation and evaporation

### Takeaway
For microbial growth, the field moved from parametric models to model-free tools:
- parametric: modified Gompertz or logistic (Zwietering 1990; growthcurver);
- smoothing-spline (QurvE) and Gaussian-process (AMiGA) tools that handle diauxie and death phases.

Plate-reader-specific artefacts dominate accuracy:
- per-well background is essential for correct maximum growth rates;
- OD is linear in cell density only at low OD (about 0.2 or below) and needs per-instrument and per-organism calibration;
- pathlength differs from 1 cm and depends on volume;
- lid condensation causes jumps, and edge-well evaporation causes drift.

For enzyme kinetics, standard practice is initial rates (less than about 10% substrate conversion) fitted directly to Michaelis–Menten by nonlinear regression. Lineweaver–Burk distorts the error structure and is used only for display.

### Cited Findings

**Growth models and tools**
- **Growthcurver (Sprouffske & Wagner 2016, BMC Bioinformatics 17:172).**
  - Fits the logistic equation with N0, K (carrying capacity) and r (growth rate).
  - Reports maximum growth rate, the fastest doubling time (when the population is far from K), carrying capacity, time to inflection, and two AUCs: the integral of the fitted logistic and an empirical trapezoid AUC.
  - The paper promotes AUC as a single summary that combines N0, r and K. — [PMC4837600](https://pmc.ncbi.nlm.nih.gov/articles/PMC4837600); [CRAN growthcurver](https://cran.r-project.org/web/packages/growthcurver/index.html)
- **QurvE (Wirth et al. 2023, Nature Protocols 18:2401).** R/Shiny tool for growth and fluorescence curves. It offers linear-regression, smoothing-spline and parametric fits, plus a biphasic option for a second growth phase. It reads raw plate-reader and bioreactor exports and includes dose-response analysis. — [Nature Protocols s41596-023-00850-7](https://www.nature.com/articles/s41596-023-00850-7); [CRAN QurvE](https://cran.r-project.org/web/packages/QurvE/refman/QurvE.html)
- **AMiGA (Midani, Collins & Britton 2021, mSystems 6:e00508-21).** Gaussian-process regression "without any assumptions about their shapes". It quantifies death phases and diauxic shifts, pools replicates, and infers maximum specific growth rate, lag, carrying capacity and AUC. It is especially suited to Biolog Phenotype Microarray plates. — [PMC8409736](https://pmc.ncbi.nlm.nih.gov/articles/PMC8409736); [GitHub](https://github.com/firasmidani/amiga)
- **Classic parametric models.** The modified Gompertz, logistic and related models with lag (λ), maximum specific rate (µm) and asymptote (A) as parameters: †[Zwietering et al. 1990, Appl Environ Microbiol 56:1875](https://doi.org/10.1128/aem.56.6.1875-1881.1990). †[grofit, Kahm et al. 2010, J Stat Softw 33(7)](https://doi.org/10.18637/jss.v033.i07) is a predecessor of QurvE.

**Plate-reader artefacts and corrections**
- **Per-well background and growth history (Atolia et al. 2020, mBio 11:e01378-20).**
  - Measuring background absorbance in each well is "essential for accurate maximal growth rate estimates".
  - Maximum growth rate depends on initial cell density.
  - Growth history (for example, glycerol pre-culture of B. subtilis) affects later growth. The authors propose a multi-passage protocol. — [PMC7587430](https://pmc.ncbi.nlm.nih.gov/articles/7587430); [NSF PAR](https://par.nsf.gov/servlets/purl/10272382)
- **OD nonlinearity (Stevenson et al. 2016, Sci Rep 6:38828).**
  - OD is proportional to cell number only in the single-scattering regime, roughly OD600 ≲ 0.2. Above that, an empirical calibration is needed, typically a second-order polynomial whose shape depends strongly on cell size, for example filamentous cells.
  - Calibration is rarely reported even though it affects growth-rate and yield estimates. — [PMC5153849](https://pmc.ncbi.nlm.nih.gov/articles/PMC5153849); [Nature srep38828](https://www.nature.com/articles/srep38828)
- **Follow-up calibration work.** Mira, Yeh & Hall (bioRxiv 2021) found that cells/mL per OD unit depends on cell size, and that each instrument model must be calibrated per species. — [bioRxiv 2021.12.22.473948](https://www.biorxiv.org/content/10.1101/2021.12.22.473948v2.full.pdf)
- **Condensation, evaporation and pathlength (JoVE 63849 and The Scientist).**
  - Lid condensation changed each well's effective pathlength and produced "irregular jumps in OD readings"; heavy build-up was seen after 24 h without lid warming. Warming the lid fixed it. Anti-fog lid treatment is another option.
  - Edge wells evaporate fastest. Fill them with water, or for multi-day runs with agarose between wells.
  - The JoVE protocol derived a pathlength factor of 0.54 for its 200 µL volume, plate and lid to convert to 1 cm cuvette OD. Uncorrected plate data underestimate maximum growth rate and OD.
  - The Scientist guide notes that water-peak pathlength correction is skewed by light scattering in cell suspensions, so volume-based correction should be used for OD600.
  - Bacterial aggregates add variability; well scanning helps. — [JoVE 63849](https://www.jove.com/t/63849); [The Scientist, Optimizing OD600 measurements](https://www.the-scientist.com/how-to-optimize-od-600-measurements-72154)

**Enzyme kinetics**
- **Initial velocity window.** Initial velocity is the early linear phase before about 10% of substrate is depleted. Follow-up experiments should stay in that linear range so that product inhibition and substrate depletion have little effect.
- **Substrate concentration for inhibitor work.** Competitive-inhibitor assays should run substrate at or below Km. — [archived NCGC Assay Guidance Manual, Enzymatic assays](https://webarchive.library.unt.edu/eot2008/20090131050813mp_/http:/www.ncgc.nih.gov/guidance/section4.html); [section 12](https://webarchive.library.unt.edu/eot2008/20090131052744/http://www.ncgc.nih.gov/guidance/section12.html)
- **Nonlinear regression is standard.** Direct fitting of the Michaelis–Menten equation is the current standard for Km and Vmax, giving standard errors for each parameter. — [ChemBioChem 2025 e202500660 (Krylov lab PDF)](https://www.yorku.ca/skrylov/Publications/ChemBioChem_2025_v26_e202500660.pdf)
- **Lineweaver–Burk distorts errors.** Uniform errors in v become wildly non-uniform in 1/v. Weighted nonlinear regression is "significantly more accurate". The classic comparison of linear transformations is Dowd & Riggs 1965 (J Biol Chem 240:863). — [Wikipedia: Lineweaver–Burk plot](https://en.wikipedia.org/wiki/Lineweaver%E2%80%93Burk_plot) (secondary source); [PubMed search for Dowd & Riggs 1965](https://pubmed.ncbi.nlm.nih.gov/?term=Dowd+Riggs+1965+Michaelis-Menten)
- **Curved progress curves.** When progress curves bend, initial velocity can be estimated by fitting the integrated Michaelis–Menten equation by nonlinear regression. — [Biochem J 1985, PMC1144952](https://pmc.ncbi.nlm.nih.gov/articles/PMC1144952)
- **Reporting standards.** The STRENDA guidelines set reporting standards for enzymology data: assay conditions, temperature, pH, enzyme concentration, and how initial rates were determined. †[Tipton et al. 2014, Perspectives in Science 1:131](https://doi.org/10.1016/j.pisc.2014.02.012).

### Inferences
- **Growth-curve pipeline.** BenchAnalyst's kinetics tool should:
  - subtract a per-well (time-zero or medium-only) blank;
  - apply an optional OD calibration and pathlength correction;
  - fit growth rate on log(OD) only within the OD range below about 0.2–0.3, unless a calibration is supplied;
  - detect artefacts: sudden jumps or non-monotonic steps (condensation), monotonic drift in medium-only wells (evaporation), edge-vs-interior bias;
  - offer a model-free option (spline or GP) alongside logistic and Gompertz fits, with explicit flags for diauxie, death phase and no growth.
- **Reporting growth parameters.** Report lag time with its definition, because definitions differ between tangent-intercept, Gompertz λ and threshold-based methods. Report doubling time as ln2/µmax with a CI from replicate wells.
- **Enzyme-kinetics pipeline.** Check rate linearity (less than 10% conversion, or R² of the early window) before computing Vmax. Fit Michaelis–Menten by nonlinear regression with SEs. Draw Lineweaver–Burk only as a diagnostic plot, never for estimation. Ask for the information STRENDA requires.

### Gaps
- No quantitative study was found comparing evaporation-induced OD drift across plate types or seals.
- No primary paper on lid-condensation artefacts was opened; the JoVE protocol is paywalled beyond its abstract and excerpts.
- The Dowd & Riggs 1965 paper was not opened, so its numerical findings are not cited.
- No standard was found that defines a single lag-time definition.

---

## Q5. qPCR: MIQE and MIQE 2.0, efficiency, ΔΔCq assumptions, reference genes, controls and LOD, replicates and statistics, documented reporting failures, and how results are reported

### Takeaway
MIQE 2.0 (Bustin et al., Clin Chem 2025) shifts the field away from bare Cq, ΔCq and ΔΔCq toward efficiency-corrected target quantities:
- it "strongly recommend[s] against relying on the ΔΔCq approach";
- it requires reporting CIs and prediction intervals on standard curves, LLOQ and LOD;
- it requires multiple validated reference genes combined by geometric mean;
- it requires statistics on per-sample normalized quantities before group averaging;
- it asks for raw fluorescence export (RDML or RDES).

Surveys show that most published studies fall short: more than 1,700 papers audited in 2013, an average of 1.2 reference genes per study with only about 15% validating stability, and efficiencies assumed rather than measured.

### Cited Findings

**MIQE 2.0 (Bustin, Huggett, Vandesompele, Wittwer et al., Clin Chem 2025;71(6):634–651, doi:10.1093/clinchem/hvaf043)**
Quotations below are taken from the full-text PDF ([gene-quantification mirror](https://www.gene-quantification.de/bustin-et-al-miqe-2.0-clinical-chemistry-2025.pdf); [Heidelberg record](https://heibib.ub.uni-heidelberg.de/search/Record/1945727349)).
- **Cq values are not results.**
  - "Further statistical tests on Cq values should be avoided because these values are not efficiency-corrected and are not normalized. Consequently, Cq values should be converted to target quantities before analysis."
  - "the arithmetic average of Cq values reflects the geometric mean of the target quantities, not the arithmetic mean."
- **ΔΔCq.**
  - Assuming 100% efficiency "introduces a Cq-dependent bias" when target and reference efficiencies differ.
  - Livak and Schmittgen's efficiency-similarity test "is generally overlooked".
  - "we discourage the use of the ΔΔCq approach". An efficiency-corrected version (Pfaffl) mitigates the bias, but ΔΔCq still has problems with technical replicates and multiple reference genes, and "obscures biological variation".
  - "we strongly recommend against relying on the ΔΔCq approach in quantitative analysis."
- **Recommended calculation.**
  - Compute per-sample expression ratios from per-reaction target quantities, using the geometric mean of multiple reference genes.
  - Compute fold difference as mean(GOI/RG) in treated over mean(GOI/RG) in control.
  - "statistical analysis should be performed with the normalized data per sample before averaging per group."
- **Reference genes.** "it is crucial to carefully justify the selection and number of reference genes. This requires demonstrating the stability of their expression levels". The geometric mean "ensures that each gene contributes proportionally to the normalization."
- **Efficiency from standard curves.**
  - %E = 100 × (−1 + 10^(−1/slope)).
  - Use a minimum of 3 technical replicates per dilution step, prepared from separate reaction mixes and run in separate wells, covering 4–5 orders of magnitude.
  - Report only data points within the linear range, between LLOQ and ULOQ.
  - Report CIs for efficiency.
  - Pipetting calibration errors in the dilution series can produce slopes below −3.32, i.e. apparent efficiency above 100%.
  - Diluting a sample also dilutes inhibitors, which inflates dilution-series efficiency.
- **Efficiency from individual curves (LinRegPCR-type).**
  - The slope of the exponential phase gives per-reaction efficiency.
  - "For standardized laboratory experiments, the mean efficiency extracted from individual curves, using a common quantification threshold ... provides the most sensitive and precise efficiency-corrected target quantification."
  - Per-reaction efficiency can be preferable for clinical samples with variable inhibition.
- **Uncertainty on standard curves.** "it is necessary to report both confidence intervals and prediction intervals of the Cq vs log concentration plots". The prediction interval is "the correct measure for the precision of the reported target quantity."
- **LOD and LLOQ.**
  - LLOQ and LOD should be determined and reported. The LOD is detection with typically 95% certainty.
  - Poisson sampling means the LOD cannot be below 3 copies, and variability rises below about 10 copies (the LLOQ of a good assay).
  - At 90% efficiency the LLOQ is about Cq 35 and the LOD about Cq 37. At 70% efficiency they are about Cq 42 and 45.
  - LLOQ and LOD "should not be used as cutoffs for reporting negative findings in qualitative assays". A positive reaction in a validated assay "should be reported, irrespective of the Cq value".
- **Controls.**
  - Indispensable controls are positive, negative, no-template (NTC) and no-RT.
  - "When a negative control shows amplification, an unknown sample should be considered positive only if its Cq precedes that of the negative control by at least 5 cycles."
  - In dye-based assays, NTC artefacts are distinguished by melt curves. In probe-based diagnostic assays, NTC amplification means the run should not be reported.
  - No-RT is essential when RNA is first extracted. Once the sample is shown to be DNA-free, it becomes "desirable, but no longer essential".
- **Melt curves.** For dye-based assays, "performing a melting curve analysis after amplification is essential to identify nonspecific products".
- **Raw data and baseline.**
  - Raw fluorescence should be exported as RDES or RDML; instrument makers should implement export. Until then, investigators should provide data as accessible supplementary files.
  - Baseline "must be subtracted from each reaction individually". Sloping baselines distort Cq and efficiency.
  - The checklist's Data Analysis section asks for: raw fluorescence data in RDES or RDML; baseline and Cq method; software and version; efficiency method; quantity-calculation method; frequency and Cq of negative controls.
- **Status.** MIQE underpins ISO 20395:2019. The 2.0 reporting requirements are "clarified and streamlined".

**Commentary on MIQE 2.0.** Bustin's 2025 IJMS editorial describes compliance as "patchy, and in many cases, entirely superficial". It lists recurring failures:
- efficiencies "assumed, not measured";
- reference genes "neither stable nor validated";
- 1.2–1.5-fold changes reported as meaningful without uncertainty;
- nucleic acid quality not assessed. — [PMC12154065](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12154065/)

**Original MIQE and the classic analysis methods**
- **MIQE 2009.** The minimum-information checklist for publishing qPCR experiments: †[Bustin et al. 2009, Clin Chem 55:611](https://doi.org/10.1373/clinchem.2008.112797).
- **2^−ΔΔCt (Livak & Schmittgen 2001, Methods 25:402).** Assumes near-100% and equal efficiencies, and proposes a validation that ΔCt is constant across a dilution series. It is cited in MIQE 2.0 as ref. 96. †[doi:10.1006/meth.2001.1262](https://doi.org/10.1006/meth.2001.1262); †[Schmittgen & Livak 2008, Nat Protoc 3:1101](https://doi.org/10.1038/nprot.2008.73).
- **Pfaffl 2001 (NAR 29:e45).** Efficiency-corrected ratio model; MIQE 2.0 ref. 97. †[doi:10.1093/nar/29.9.e45](https://doi.org/10.1093/nar/29.9.e45).
- **qBase (Hellemans et al. 2007, Genome Biol 8:R19).** Normalized relative quantities using multiple reference genes and gene-specific efficiencies; MIQE 2.0 ref. 89. †[doi:10.1186/gb-2007-8-2-r19](https://doi.org/10.1186/gb-2007-8-2-r19).
- **LinRegPCR (Ruijter et al. 2009, NAR 37:e45).** Per-reaction baseline correction and efficiency from the exponential phase ("Amplification efficiency: linking baseline and bias"); MIQE 2.0 ref. 69. †[doi:10.1093/nar/gkp045](https://doi.org/10.1093/nar/gkp045).
- **Web LinRegPCR / RDML-Tools.** Untergasser et al. 2021 (BMC Bioinformatics 22:398) is free web software for RDML amplification and melt analysis; MIQE 2.0 ref. 86. †[doi:10.1186/s12859-021-04306-1](https://doi.org/10.1186/s12859-021-04306-1).
- **Benchmark of curve-analysis methods (Ruijter et al. 2013, Methods 59:32).**
  - Compares curve-analysis methods for bias, resolution and precision.
  - Uses a large clinical neuroblastoma dataset to assess the effect on biomarker identification, expression level, significance and patient-classification accuracy.
  - The data and results were posted as a benchmark (qPCRDataMethods.hfrc.nl). — [PubMed 22975077](https://pubmed.ncbi.nlm.nih.gov/22975077/)
- **Efficiency correction is required.** Ruijter et al. 2021 (Clin Chem 67:829–842), "Efficiency correction is required for accurate quantitative PCR analysis and reporting"; MIQE 2.0 ref. 30.
- **Misuse of Cq.** Ruiz-Villalba et al. 2021 (Life 11:496), "Use and misuse of Cq in qPCR data analysis and reporting"; MIQE 2.0 ref. 33. — both cited in the [MIQE 2.0 reference list](https://www.gene-quantification.de/bustin-et-al-miqe-2.0-clinical-chemistry-2025.pdf)

**Reference-gene validation and the harm of unvalidated single reference genes**
- **geNorm (Vandesompele et al. 2002, Genome Biol 3:research0034).** Introduced the M stability value and pairwise variation V for choosing the number of genes (V < 0.15 cutoff). Normalizes to the geometric mean of the most stable genes. Showed that single-gene normalization causes large errors in a significant fraction of samples. †[doi:10.1186/gb-2002-3-7-research0034](https://doi.org/10.1186/gb-2002-3-7-research0034)
- **NormFinder (Andersen et al. 2004, Cancer Res 64:5245).** Model-based stability that accounts for intra- and inter-group variation; less sensitive to co-regulated candidates than geNorm. †[doi:10.1158/0008-5472.CAN-04-0496](https://doi.org/10.1158/0008-5472.CAN-04-0496)
- **BestKeeper.** †[Pfaffl et al. 2004, Biotechnol Lett 26:509](https://doi.org/10.1023/B:BILE.0000019559.84305.47)
- **Chapman & Waldenström 2015 (PLoS One 10:e0141853).** A PRISMA systematic review of post-MIQE studies: on average 1.2 reference genes per study, despite guidelines calling for at least 2 validated genes. Most studies used a single gene (ACTB and/or GAPDH), and only about 15% tested a candidate panel for stability. Where stability was tested, ACTB and GAPDH were rarely the best. — [PMC4640531](https://pmc.ncbi.nlm.nih.gov/articles/PMC4640531)
- **Dheda et al. 2004 (BioTechniques 37:112).** Of 13 housekeeping genes in blood and PBMC cultures (healthy donors vs TB patients), GAPDH varied more than 30-fold, and "invariant" T-cell genes varied by more than 34-fold. — [gov.uk record](https://www.gov.uk/research-for-development-outputs/validation-of-housekeeping-genes-for-normalizing-rna-expression-in-real-time-pcr); [doi:10.2144/04371RR03](https://www.tandfonline.com/doi/10.2144/04371RR03)
- **Downstream consequence.** A later editorial describes an IL-4 increase in TB patients that was seen when normalized to HuPO and disappeared when normalized to GAPDH. — [Basic Res Cardiol editorial, s00395-007-0649-0](https://link.springer.com/content/pdf/10.1007/s00395-007-0649-0.pdf)

**Reporting-quality surveys**
- **Bustin et al. 2013 (Nat Methods 10:1063).** A survey of more than 1,700 qPCR publications found essential technical information often missing. Reporting was better in papers citing MIQE, but those were "vastly outnumbered". — [ORBIT DTU record](https://orbit.dtu.dk/en/publications/the-need-for-transparency-and-good-practices-in-the-qpcr-literatu/); [ARU figshare](https://aru.figshare.com/articles/journal_contribution/The_need_for_transparency_and_good_practices_in_the_qPCR_literature/23773857)
- **2017 follow-up.** A small dental/bone-research survey (15 papers) found "little improvement" since 2013. — [PMC5496741](https://pmc.ncbi.nlm.nih.gov/articles/PMC5496741)
- **Taylor et al. 2019 (Trends Biotechnol 37:761).** A stepwise workflow for reproducible, publication-quality qPCR framed on MIQE. It separates random from systematic error (calibration and software) and includes guidance on choosing qPCR vs digital PCR. — [PubMed 30654913](https://www.pubmed.gov/30654913/)

**Replicates and statistics**
- **Rieu & Powers 2009 (Plant Cell 21:1031).**
  - Check the variation among technical replicate Cqs, then use their mean downstream.
  - Normalized relative quantities need transformation (log) before inferential statistics. Means and SEs on untransformed relative quantities are for presentation only. — [PMC2685626](https://pmc.ncbi.nlm.nih.gov/articles/PMC2685626); [doi:10.1105/tpc.109.066001](https://zendy.io/title/10.1105/tpc.109.066001)
- **Technical replicates and Poisson noise.** MIQE 2.0 notes that at low copy number, technical variability is dominated by Poisson sampling. It is reduced by more technical replicates, concentrating samples or larger volumes. Biological variability must be handled by design: more individuals and appropriate statistics. — [MIQE 2.0](https://www.gene-quantification.de/bustin-et-al-miqe-2.0-clinical-chemistry-2025.pdf)
- **Statistical approaches for ΔCt data.** †[Yuan et al. 2006, BMC Bioinformatics 7:85](https://doi.org/10.1186/1471-2105-7-85) describes t-test, ANCOVA and linear-model approaches on ΔCt and ΔΔCt.

### Inferences
- **The headline change for BenchAnalyst.** Make efficiency-corrected per-sample normalized quantities (qbase or Pfaffl style) the default output, with Livak available only after an efficiency-equivalence check passes, and explicitly labelled as "discouraged by MIQE 2.0".
- **Statistics.** Run statistics on per-sample log2(NRQ), equivalently efficiency-weighted ΔCq, with biological replicates as n. Average technical replicates first. Report group fold change as a back-transformed difference of means with an asymmetric 95% CI. Never run a t-test on raw Cq, or on fold changes on the linear scale.
- **Efficiency and standard curves.**
  - Report the efficiency CI.
  - Flag efficiency above 100% (slope steeper than −3.32) as a likely dilution or inhibition artefact.
  - Use only standard points within LLOQ–ULOQ.
  - Report prediction intervals for interpolated quantities.
  - Offer per-reaction efficiency (LinRegPCR-style) from raw fluorescence when RDML is provided.
- **Control logic.**
  - NTC/no-RT: a sample is positive only if its Cq is at least 5 cycles earlier than the negative control.
  - NTC amplification with a different melt peak means primer-dimer, not contamination.
  - Do not use LOD or LLOQ as a negativity cutoff in qualitative calls.
- **Reference genes.** Require at least 2 validated genes. Compute geNorm M and V and NormFinder stability (NormFinder is missing from the current toolset). Warn loudly when a single unvalidated ACTB or GAPDH is used, citing Chapman 2015 and Dheda 2004.
- **Cq cutoffs.** Do not hard-code Cq > 35 as "not detected". MIQE 2.0 ties the LLOQ and LOD Cq to efficiency (35/37 at 90%, 42/45 at 70%).
- **Inputs and baseline.** Accept RDML and RDES, and do per-reaction baseline correction from raw fluorescence when it is available.

### Gaps
- The MIQE 2.0 checklist table was only partly extracted, so essential vs desirable flags for every item were not captured.
- No 2024–2026 large-scale survey of MIQE 2.0 compliance was found.
- Vandesompele 2002's exact error magnitudes for single-gene normalization were not re-verified in this session.
- No source was retrieved quantifying the prevalence of pseudoreplication (technical wells used as n) in qPCR papers. †Lazic 2010 (BMC Neurosci 11:5) discusses pseudoreplication in neuroscience generally.

---

## Q6. Public data for "reproduce the paper's key result" benchmark tasks

### Takeaway
Dose-response is richly served: GDSC, CCLE, CTRP, PRISM and gCSI, harmonized in PharmacoGx/PharmacoDB, plus HMS LINCS and Synapse for GR and multi-centre data. Several concrete published numbers can be targeted, for example Haibe-Kains's median Spearman correlations and Hafner's IC50 vs division-rate artefact.

qPCR has some raw-fluorescence benchmark sets (the Ruijter 2013 technical sets in the `ruijter` R package; the Vermeulen neuroblastoma RDML). Luciferase, BCA and enzyme-kinetics raw plate data tied to papers are scarce: only one Zenodo luciferase dataset with raw GloMax reads was found.

### Cited Findings

**Dose-response and viability**
- **GDSC1/GDSC2** (Sanger; 970/969 cell lines and 403/297 compounds). Fitted LN_IC50, AUC and RMSE produced by gdscIC50 from raw viability readouts. — [GDSC docs](https://depmap.sanger.ac.uk/documentation/datasets/drug-sensitivity/)
  - Bulk downloads are at cancerrxgene.org; raw per-well data files are believed to be posted there (see Gaps).
  - Primary papers: †[Garnett et al. 2012, Nature 483:570](https://doi.org/10.1038/nature11005); †[Iorio et al. 2016, Cell 166:740](https://doi.org/10.1016/j.cell.2016.06.017).
- **CCLE pharmacology.** 24 drugs × about 500 cell lines, with dose-response points in the supplement and on the portal: †[Barretina et al. 2012](https://doi.org/10.1038/nature11003).
- **Reproduction target: the Haibe-Kains comparison.** Uses the CCLE/CGP overlap of 15 drugs × 471 lines; median IC50 rs = 0.35, AUC rs = 0.28. — [PMC4237165](https://pmc.ncbi.nlm.nih.gov/articles/PMC4237165/)
- **Rebuttal analyses on the same data.** Safikhani 2016 [PMC5580432](https://pmc.ncbi.nlm.nih.gov/articles/PMC5580432) and Bouhaddou 2016 [nature20580](https://www.nature.com/articles/nature20580.pdf) give second targets, for example 88% classification agreement with κ = 0.55.
- **Harmonized raw dose-response data across CCLE, GDSC, CTRP, gCSI and others.** †[PharmacoGx, Smirnov et al. 2016, Bioinformatics 32:1244](https://doi.org/10.1093/bioinformatics/btv723); †[PharmacoDB, Smirnov et al. 2018, NAR 46:D994](https://doi.org/10.1093/nar/gkx911).
- **CTRP.** †[Seashore-Ludlow et al. 2015, Cancer Discov 5:1210](https://doi.org/10.1158/2159-8290.CD-15-0235).
- **PRISM pooled barcoded screens.** †[Yu et al. 2016, Nat Biotechnol 34:419](https://doi.org/10.1038/nbt.3460); †[Corsello et al. 2020, Nat Cancer 1:235](https://doi.org/10.1038/s43018-019-0018-6) (Repurposing data at depmap.org/repurposing).
- **gCSI.** [Haverty et al. 2016](https://www.doi.org/10.1038/NATURE17987).
- **HMS LINCS / GR data.**
  - Hafner 2016 datasets are at lincs.hms.harvard.edu. The GR calculator includes example datasets. — [Hafner 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4887336/); [LINCS](https://lincs.hms.harvard.edu/hafner-natmethods-2016/index.html)
  - Reproduction targets: the etoposide IC50 shift of about 100-fold with a 3-fold division-time change while GR50 stays stable, and paclitaxel IC50 varying about 100-fold while GR50 stays near 10 nM. — [Hafner 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4887336/)
- **Niepel 2019 multi-centre data.**
  - Synapse syn18456348 (all data), syn18478968 (mean GR values and metrics), syn18475380 (GR values by centre and scientist), syn18478971 (time-course data).
  - LINCS datasets 20343 and 20344; code at github.com/labsyspharm/MCF10A_DR_reproducibility.
  - Reproduction target: between-centre log10 GR50 error of ±0.15, and CellTiter-Glo vs count GRmax gaps (0.61 for etoposide). — [PMC6700527](https://pmc.ncbi.nlm.nih.gov/articles/PMC6700527/); [LINCS summary](https://lincs.hms.harvard.edu/niepel-etal-2019)
- **Mpindi 2015.** Simulated 384-well plate datasets and R code with 5–42% hit rates are supplied with the article. They suit a "B-score vs loess" normalization task. — [PMC4653387](https://pmc.ncbi.nlm.nih.gov/articles/PMC4653387)

**qPCR**
- **The `ruijter` R package.** Tidy versions of the Ruijter 2013 technical datasets: ds_94_4 (dilution-series replicate set), ds_380 (380 replicates, with cycling and dissociation-curve conditions documented) and ds_competimer. Suitable for "estimate efficiency and Cq bias with method X" tasks. — [CRAN ruijter manual](https://search.r-project.org/CRAN/packages/ruijter/ruijter.pdf); [README](https://search.r-project.org/CRAN/packages/ruijter/readme/README.html)
- **Ruijter 2013 benchmark.** The full benchmark of curve-analysis methods on a large clinical neuroblastoma dataset was posted at qPCRDataMethods.hfrc.nl. — [PubMed 22975077](https://pubmed.ncbi.nlm.nih.gov/22975077/)
- **Vermeulen neuroblastoma study.** 59 genes profiled by RT-qPCR in 579 tumours (30 training, 313 test and 236 blind validation samples), with a supplemental Vermeulen.rdml file. Reproduction target: the multigene survival signature. — [PMC3045079](https://pmc.ncbi.nlm.nih.gov/articles/PMC3045079)
- **RDML format.** The format for exchanging raw amplification and melt data: [Lefever et al. 2009, NAR 37:2065](https://doi.org/10.1093/nar/gkp056)†, cited as MIQE 2.0 ref. 85. RDML-Tools/web LinRegPCR reads RDML; MIQE 2.0 ref. 86.

**Luciferase**
- **Zenodo 10.5281/zenodo.7002711 (2022).** "Variable allelic expression of imprinted genes at the Peg13, Trappc9, Ago2 cluster in single neural cells". Includes GloMax luminometer reads (zip archives) for the pGL luciferase reporter experiments in Figure 6 of the associated study. — [Zenodo API search results](https://zenodo.org/api/records?q=%22dual%20luciferase%22%20renilla&size=25&sort=mostviewed); [record](https://doi.org/10.5281/zenodo.7002711)
- **Other Zenodo dual-luciferase records** (ALK2/ALK5 inhibitor IC50s, 10.5281/zenodo.1412725; BRE/CAGA reporter titrations, 10.5281/zenodo.1168360) appear to contain only summary PDFs, not raw reads. — [Zenodo API search](https://zenodo.org/api/records?q=%22dual%20luciferase%22%20renilla&size=25&sort=mostviewed)

**Growth curves and calibration**
- **Stevenson 2016.** Supplementary information has OD calibration curves for several instruments and media. — [Swain lab SI](https://swainlab.bio.ed.ac.uk/papers/srep16sup.pdf)
- **AMiGA** documentation and examples, including Biolog PM data: [GitHub](https://github.com/firasmidani/amiga); [docs](https://firasmidani.github.io/amiga).

### Inferences
- **Highest-value, lowest-effort benchmark tasks:**
  1. Recompute CCLE vs GDSC agreement for the 15 shared drugs from PharmacoGx raw curves, testing whether the agent's IC50 or AUC choices and extrapolation handling reproduce the published medians.
  2. Recompute GR50 and GRmax from the Niepel or Hafner LINCS data and reproduce the IC50 division-rate artefact.
  3. Rerun B-score vs loess on the Mpindi simulated plates.
  4. Estimate efficiency and quantities from the `ruijter` replicate datasets and compare with the published bias tables.
  5. Reanalyse Vermeulen.rdml with efficiency-corrected normalization.
- **Synthetic tasks for the scarce families.** For luciferase, BCA and enzyme kinetics, BenchAnalyst will likely need synthetic tasks with planted problems, which the project's "round S" design already does. Examples: a Renilla shift with treatment, a BCA sample out of range, a reducing-agent buffer, Lineweaver–Burk vs nonlinear-regression discrepancies, condensation jumps.

### Gaps
- It was not confirmed in this session that GDSC's bulk-download page currently hosts raw per-well intensity files (historically "GDSC1/2 public raw data"). Check cancerrxgene.org/downloads directly.
- No public BCA/Bradford or Michaelis–Menten raw plate datasets tied to a paper's key result were found.
- Figshare was not searched with its API.
- The qPCRDataMethods.hfrc.nl site was not checked for current availability.
- The exact contents of Vermeulen.rdml (raw curves vs Cq only) were not verified.

---

## Q7. What an AI analysis agent needs to do this well: real practice beyond BenchAnalyst's current tools

### Takeaway
Most of the gap is not new curve models. It is decision rules, QC flags and reporting conventions that published practice applies around the fits:
- when not to report an IC50;
- which normalization is valid when a control is affected by treatment;
- which statistical unit is the replicate;
- which uncertainty interval to show;
- how to detect plate artefacts.

Each item below is backed by a source in Q1–Q6.

### Cited Findings
- **Dose-response:**
  - **IC50 reporting rules.** Bracketing rule, relative vs absolute definition, fitting-error cap: [AGM NBK91994](https://ncbi.nlm.nih.gov/books/NBK91994).
  - **Flat-curve test and parameter bounds.** F-test against a flat model, hGR bounds 0.1–5, GR50 = ∞ when GRinf > 0.5, discard more than 10× extrapolation: [Hafner 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4887336/).
  - **Normalization and replicate design.** Loess normalization with scattered controls, and B-score failure above 20% hits: [Mpindi 2015](https://pmc.ncbi.nlm.nih.gov/articles/PMC4653387). Randomized layouts, ATP vs count divergence and the 3 × 3 replicate design: [Niepel 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6700527/).
- **BCA.** Curvilinear or point-to-point fits, matched diluent, 2–3 dilutions, lower-middle range: [Thermo data analysis](https://thermofisher.com/ca/en/home/life-science/protein-biology/protein-biology-learning-center/protein-biology-resource-library/pierce-protein-methods/protein-assay-data-analysis.html). Interferent tables: [Thermo MAN0011538](https://assets.thermofisher.com/TFS-Assets/LSG/manuals/MAN0011538_Pierce_BCAProtein_Asy_ReducAgntComp_UG.pdf).
- **Luciferase.** Non-transfected background: [Promega TM040](https://www.promega.com/-/media/files/resources/protocols/technical-manuals/0/dual-luciferase-reporter-assay-system-protocol.pdf). Renilla transactivation: [Ho & Strauss 2004](https://pmc.ncbi.nlm.nih.gov/articles/PMC416485). FLuc-inhibitor stabilization: [Auld 2008](https://pmc.ncbi.nlm.nih.gov/articles/PMC2729322). Ratio-of-ratios error: [Jacobs & Dinman 2004](https://pmc.ncbi.nlm.nih.gov/articles/PMC534638).
- **Growth and kinetics.** Per-well blank: [Atolia 2020](https://pmc.ncbi.nlm.nih.gov/articles/7587430). OD calibration and its linear limit: [Stevenson 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC5153849). Condensation and pathlength: [JoVE 63849](https://www.jove.com/t/63849). Model-free fits: [AMiGA](https://pmc.ncbi.nlm.nih.gov/articles/PMC8409736). Initial-rate window: [NCGC AGM archived](https://webarchive.library.unt.edu/eot2008/20090131050813mp_/http:/www.ncgc.nih.gov/guidance/section4.html).
- **qPCR.** Efficiency-corrected quantities, no ΔΔCq, prediction intervals, LOD/LLOQ, the 5-cycle negative-control rule, geometric mean of validated reference genes, statistics per sample before averaging, RDML: [MIQE 2.0](https://www.gene-quantification.de/bustin-et-al-miqe-2.0-clinical-chemistry-2025.pdf). Reference-gene misuse prevalence: [Chapman 2015](https://pmc.ncbi.nlm.nih.gov/articles/PMC4640531).

### Inferences
Prioritized additions for BenchAnalyst. P1 means likely to change conclusions on real data.

**P1 additions**
- **qPCR default output.**
  - Switch the default to efficiency-corrected NRQ with a geometric mean of at least 2 validated reference genes, and statistics on log NRQ per biological sample.
  - Gate 2^−ΔΔCq behind an efficiency-equivalence check and label it "discouraged by MIQE 2.0".
  - Add NormFinder.
  - Add the 5-cycle NTC rule and prediction intervals on standard-curve interpolation.
- **Dose-response decision layer.**
  - Three-way flat / fitted / not-reached classification by F-test.
  - The bracketing rule and a no-extrapolation rule beyond 10× the top dose.
  - An explicit relative vs absolute IC50 label.
  - Per-biological-replicate fits summarized on the log scale.
  - Group comparison by t-test or ANOVA on logIC50, or a global extra sum-of-squares F test.
- **Dual-luciferase.**
  - Non-transfected background subtraction.
  - A Renilla-stability check across conditions, with raw channels shown.
  - Log-ratio statistics.
  - FLuc-only "activator" and cytotoxicity warnings.

**P2 additions**
- **GR metrics.** Needs a t0 plate; output GR50, GRmax and GRAOC.
- **Plate diagnostics.** Edge, row and column heatmaps, and B-score vs loess with a warning above 20% active wells.
- **BCA model choice.** Choose among quadratic, 4PL and point-to-point by back-calculation accuracy. Add out-of-range dilution advice, a parallelism check across dilutions, and a buffer-compatibility check.
- **Growth curves.**
  - Per-well blank, OD-linearity limit or calibration, and pathlength correction.
  - Condensation-jump and evaporation-drift detectors.
  - A spline or GP fit option, with diauxie and death flags.

**P3 additions**
- **Enzyme kinetics.** A linearity window check (less than 10% conversion), Michaelis–Menten nonlinear regression with SEs, a STRENDA-style metadata prompt, and an integrated-MM option for curved progress curves.
- **Raw-data provenance.** RDML/RDES import with per-reaction baseline and LinRegPCR-style per-reaction efficiency.

**Reporting templates to emit**
- IC50: definition used (relative or absolute), logIC50 ± SD across n biological replicates, back-transformed 95% CI, fit constraints, and "not reached" counts.
- qPCR: efficiency ± CI per assay, reference genes and their stability values, LOD/LLOQ, NTC and no-RT Cq, and the statistical unit.
- Luciferase: raw FLuc and RLuc, background, and fold change vs control with CI.

### Gaps
- No published evaluation of LLM or agent performance on these specific assay-analysis decisions was searched for or found. That falls outside this scope and may be covered by other researchers.
- Effect sizes for how much each "P1" rule changes conclusions on real datasets are not quantified in the literature retrieved, beyond the cases cited: Hafner's 100-fold IC50 shift, the Dheda/IL-4 reversal, Ho & Strauss's 2–8-fold Renilla shift, and Niepel's 200-fold pre-harmonization spread.
