# In vivo statistics: survival and tumour-growth analysis in preclinical studies, plus cross-assay statistical errors in wet-lab biology

Scope note. These notes serve BenchAnalyst, a local-LLM wet-lab analysis agent. Its current tools are:
- **Survival:** Kaplan-Meier, log-rank, Cox with a proportional-hazards test.
- **Tumour growth:** L×W²/2 volumes, two growth views, TGI, a mixed model, time to volume.
- **Group statistics:** Welch t-test, ANOVA + Tukey, paired t-test, mixed model, effect sizes and CIs.

Every factual claim below carries a source link. Most primary sources were read in full text through Europe PMC; a few were read only as abstracts. "Inferences" are my own synthesis. Compiled 2026-12-05.

Two corrections to the brief:
- **Laajala et al. 2012:** the DOI is 10.1158/1078-0432.CCR-11-3215, not CCR-12-0486.
- **"Weissgerber et al. 2019 eLife on statistics reporting":** the eLife paper on t-test/ANOVA reporting is dated 2018 (eLife 7:e36163). It is used below as the likely intended paper.

---

## Part 1, Q1. How are animal survival experiments analysed, and how are humane endpoints and informative censoring handled?

### Takeaway
In preclinical oncology, "survival" almost never means spontaneous death. Death as an endpoint is considered unacceptable, so the event is usually a protocol-defined surrogate: a tumour-volume threshold such as 4× baseline, moribundity, neurological signs, or ≥20% weight loss. Standard programmes therefore:
- treat humane-endpoint euthanasia as the **event**;
- interpolate the time at which a volume threshold was crossed;
- compare groups with log-rank or Gehan-type tests;
- report median time-to-event and its ratio or difference (EFS T/C, T−C).

Deaths from toxicity or from unrelated causes are handled separately. That separate handling (exclusion or censoring) is where informative censoring and attrition bias enter.

### Cited Findings
- **Welfare guidelines ban death as an endpoint and set size limits.** The UK NCRI guidelines (Workman et al. 2010) state: "The intentional use of death as an endpoint is unacceptable and animals should not be allowed to become moribund." For a single tumour, mean diameter "should not normally exceed 1.2 cm in mice or 2.5 cm in rats, or 1.5 and 2.8 cm, respectively, for therapeutic studies." Scoring of ulceration, distension and cachexia should be built into the endpoints. — [Workman et al. 2010, Br J Cancer, doi:10.1038/sj.bjc.6605642](https://doi.org/10.1038/sj.bjc.6605642)
- **ARRIVE 2.0 E&E ties exclusions to humane endpoints.** "in cancer studies, an animal might be dropped from the study and euthanised before the predetermined time point if the size of a subcutaneous tumour exceeds a specific volume". It asks authors to report the criteria used to exclude animals or data points, and recommends pre-specifying exclusion and outlier criteria in a preregistered protocol. — [Percie du Sert et al. 2020, ARRIVE E&E, PLoS Biol, doi:10.1371/journal.pbio.3000411](https://doi.org/10.1371/journal.pbio.3000411)
- **A worked standard: the NCI Pediatric Preclinical Testing Program/Consortium (PPTP/C) statistical methods (2024 Zenodo release).** Event definitions:
  - **Solid tumours:** the event is "a quadrupling of tumor volume from day 0".
  - **ALL models:** the event is human CD45+ cells exceeding 25%.
  - **Orthotopic brain models:** the event is "an animal becoming moribund or developing severe neurologic deficit".
  - **Event timing:** "The exact time-to-event was estimated by interpolating between the measurements directly preceding and following the event, assuming log-linear growth."
  - **Test:** EFS is compared with "the Peto and Peto modification of the Gehan-Wilcoxon test (α = 0.05, two-sided)".
  - **Summary statistics:** KM median time-to-event, "EFS T − C" (difference in medians) and "EFS T / C" (ratio of medians).
  - **Weight-loss endpoint:** "Animals with weight loss 20% or greater were euthanized."
  - Source: [PPTP/C Statistical Methods, Zenodo, doi:10.5281/zenodo.13871579](https://doi.org/10.5281/zenodo.13871579)
- **PPTP/C excludes rather than censors toxic and unrelated deaths.** Mice are categorised as:
  - **Nd:** "possibly treatment-related death (i.e., drug toxicity)";
  - **Nx:** "failed engraftment or which unexpectedly die for reasons unrelated to treatment".

  Both "were excluded from statistical analyses of time-to-event, minimum tumor volume, and objective response". "Experiments with a high percentage of excluded mice were either repeated or subject to additional toxicity/tolerability testing." — [PPTP/C Statistical Methods, Zenodo](https://doi.org/10.5281/zenodo.13871579)
- **TumGrowth (Enot et al. 2018) handles time-to-endpoint flexibly.** It draws Kaplan-Meier plots and compares groups "by means of the Cox regression model, likelihood ratios, Wald and score tests". The censoring cut-off is user-defined ("time of apparition of the tumor, maximum tumor size, survival of the animal, length of the experiment etc."). "Estimation of hazard ratios is always possible, even in the absence of events, by means of the Firth correction." — [Enot et al. 2018, OncoImmunology, doi:10.1080/2162402X.2018.1462431](https://doi.org/10.1080/2162402X.2018.1462431)
- **Validated humane endpoints can preserve lifespan data.** In aged AKR/J, C57BL/6J and BALB/cByJ mice, hypothermia and weight loss preceded spontaneous death. A temperature × weight composite score was informative across all three strains. The authors argue such markers "can allow the use of endpoints that reduce terminal distress, do not significantly affect longevity or survival data". — [Trammell, Cox & Toth 2012, Comp Med 62(3):172–178, PMC3364702](https://pmc.ncbi.nlm.nih.gov/articles/PMC3364702)
- **Attrition is a documented bias source (Holman et al. 2016).**
  - Simulation: "random loss of samples decreased statistical power, but biased removal, including that of outliers, dramatically increased probability of false positive results".
  - Effect sizes among significant experiments can be inflated "by 25% to 175%".
  - In cancer and stroke papers, "Most papers did not adequately report attrition". More attrition occurred in treatment groups than in controls.
  - Source: [Holman et al. 2016, PLoS Biol, doi:10.1371/journal.pbio.1002331](https://doi.org/10.1371/journal.pbio.1002331)
- **RP:CB example where survival failed to replicate.** I-BET151 in a disseminated MLL-leukaemia xenograft: "We did not find a statistically significant difference in survival", whereas the original reported increased survival. The replication notes differences in conditioning regimens and doses. — [RP:CB Replication Study, eLife 2017, doi:10.7554/eLife.25306](https://doi.org/10.7554/eLife.25306)
- **RP:CB example of a baseline that differed drastically.** PREX2 tumour-free survival: "median tumor-free survival was 1 week in this replication attempt, while 70% of the control mice were reported to be tumor-free after 9 weeks in the original study". — [RP:CB Replication Study, eLife 2017, doi:10.7554/eLife.21634](https://doi.org/10.7554/eLife.21634)
- **RP:CB example of differential early death blocking a pre-specified comparison.** In the JQ1 myeloma replication, overall survival improved with (+)-JQ1. The tumour-burden difference was not significant because "The opportunity to detect a statistically significant difference was limited though, due to the higher rate of early death in the control group". — [RP:CB Replication Study, eLife 2017, doi:10.7554/eLife.21253](https://doi.org/10.7554/eLife.21253)

### Inferences
- **The agent must ask what the event is.** Typical answers: volume threshold, moribund or humane endpoint, spontaneous death, or tumour appearance (tumour-free survival).
- **Recommended default: humane-endpoint euthanasia is an event.** It is triggered by a surrogate of imminent death or by a volume threshold. Censoring it would be informative censoring and would overstate survival in the arm reaching endpoints fastest.
- **Censor only for administrative or unrelated reasons.** Examples: end of study, accidental death, failed engraftment.
- **Treatment-related toxic deaths need an explicit, reported choice.** Options are exclusion as in PPTP, an event, or a competing risk. Recommend a sensitivity analysis: toxic deaths as events vs excluded/censored.
- **Volume-threshold events need interpolated crossing times.** The agent's time-to-volume tool should interpolate on the log scale between bracketing measurements, as PPTP does. It should not use the next measurement day.
- **Small-n survival gaps in the toolset:**
  - Gehan/Peto-Peto test (weights early differences) as an alternative to log-rank;
  - Firth-penalised Cox for zero-event arms (common when a treated arm never reaches endpoint);
  - exact or permutation log-rank for n ≈ 5–10 per arm;
  - reporting of median survival with CI, T/C and T−C of medians, and the number censored per arm and why.
- **A guard-rail check worth adding:** flag when censoring proportions differ markedly between arms. Also flag when censoring reasons correlate with tumour size (informative censoring).

### Gaps
- I found no single authoritative statistical paper prescribing event vs censor for humane endpoints in tumour-bearing mice. The guidance is implicit in programme SOPs (PPTP) and welfare guidelines.
- I did not verify a source for the historical NCI "%ILS" (increase in life span) definition and its activity cut-off, so it is omitted.
- I did not find a primary source quantifying how often published mouse survival papers censor humane-endpoint euthanasias.

---

## Part 1, Q2. How are tumour volumes measured, which formulas are used, and how large is caliper error?

### Takeaway
The near-universal practice is two-dimensional calipers with V = L×W²/2, where W is the shorter axis. Tomayko & Reynolds (1989) found 14 different volume formulas in the xenograft literature. Three-axis ellipsoid formulas track tumour mass best. Calipers carry a systematic positive bias and roughly twice the measurement CV of imaging. Ultrasound or microCT reduce error and can reduce animals needed. Calipers are also unblinded unless deliberately arranged otherwise.

### Cited Findings
- **Formula survey and validation.** A literature survey "revealed the use of 19 different formulas for determining the size of subcutaneous tumors... (2 for determining tumor area, 3 for tumor diameter, and 14 for calculating tumor volume)". Against actual weights of 50 xenografts (0.46–22 g), "The ellipsoid volume formulas (pi/6 x L x W x H and 1/2 x L x W x H) were best for estimating tumor mass (r = 0.93)". Diameter correlated poorly (r < 0.66), and area correlated poorly for large tumours (r = 0.41). — [Tomayko & Reynolds 1989, Cancer Chemother Pharmacol, doi:10.1007/BF00300234](https://doi.org/10.1007/BF00300234)
- **Large-pharma practice (Takeda, 219 studies).** "The volumes were estimated using the formula: volume = (width)² × (length)/2, where the width is the smaller of the two dimensions". Measurements were "typically twice weekly" with digital calipers. — [Hather et al. 2014, Cancer Inform, doi:10.4137/CIN.S13974](https://doi.org/10.4137/CIN.S13974)
- **JAX PDX Resource convention.** Volume (mm³) = (l × w²)/2, with w the smaller of the two perpendicular axes. — [JAX Mouse Tumor Biology Database help page](https://tumor.informatics.jax.org/mtbwi/live/www/html/SOCHelp.html) (via search snippet)
- **Caliper vs microCT (Jensen et al. 2008).** Caliper and PET "had systematic bias compared to reference volume", while microCT had no significant bias. Intra-observer CV was "7% and 14% for microCT and caliper measurements, respectively". Inter-observer regression coefficients were 0.97 (microCT) vs 0.91 (caliper). — [Jensen et al. 2008, BMC Med Imaging, doi:10.1186/1471-2342-8-16](https://doi.org/10.1186/1471-2342-8-16)
- **Caliper vs ultrasound (Ayers et al. 2010).** "The average deviation from the true volume and inter-rater differences were significantly lower for ultrasound volumes compared with caliper volumes (P = .0005 and .001, respectively)". The authors concluded that ultrasound-based studies need up to 30% fewer animals; the 30% figure comes from the abstract as surfaced by search. — [Ayers et al. 2010, J Ultrasound Med, doi:10.7863/jum.2010.29.6.891](https://doi.org/10.7863/jum.2010.29.6.891)
- **Caliper vs MRI (2024).** Calipers showed a marked positive bias, for example from including skin and surrounding tissue, and ultrasound was more accurate. — [Roth et al. 2024, PLoS ONE, PMC11271909](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11271909/) (via search snippet)
- **Large caliper dataset (AstraZeneca/Fuel3D).** Delgado-SanMartin et al. reviewed "2,500 tumour volume measurements from 1,600 mice by multiple operators across 6 mouse strains and 20 tumour models". They call caliper spheroid estimation "subjective, insufficiently traceable, and... subject to error... as tumours are frequently irregular". The underlying scan archive is on Dryad. — [Delgado-SanMartin et al. 2019, PLoS ONE, doi:10.1371/journal.pone.0216690](https://doi.org/10.1371/journal.pone.0216690); [Dryad doi:10.5061/dryad.hqbzkh1bb](https://doi.org/10.5061/dryad.hqbzkh1bb)
- **Small-volume floor.** Hather et al. note that "log transformation can make low volume measurements become extreme; so to prevent this problem, tumor volumes below 50 mm³ were truncated to 50 mm³". — [Hather et al. 2014](https://doi.org/10.4137/CIN.S13974)
- **Zero volumes in Xeva.** Xeva's mRECIST implementation adds 1 to all volumes when the initial volume is 0. — [Xeva source, R/mRECIST.R, GitHub bhklab/Xeva](https://github.com/bhklab/Xeva/blob/master/R/mRECIST.R)

### Inferences
- **The L×W²/2 tool should:**
  - enforce W = min(L, W) (swapped axes are a common data-entry error);
  - record the formula used and support π/6·L·W·H when three axes exist;
  - warn that results are not comparable across studies using different formulas (π/6 ≈ 0.524 vs 0.5).
- **Calipers are noisiest at small volumes, and zero or near-zero volumes break log models.** The agent needs an explicit, reported policy: floor/truncation (e.g. 50 mm³ in Hather), log(V+1), or treating complete regressions categorically. It should flag analyses whose conclusions depend on that choice.
- **Measurement error is non-trivial (caliper CV ≈ 14%).** Single-day comparisons of small differences are fragile, which favours longitudinal models (Q3).
- **Blinding of the caliper operator matters (ARRIVE item 5).** The agent should ask whether the person measuring knew the group allocation.

### Gaps
- I did not find a meta-research estimate of how many published xenograft papers report which formula they used.

---

## Part 1, Q3. How is tumour growth modelled (linear mixed models on log volume, growth rates, TumGrowth, Laajala, GAMM), and how is dropout handled?

### Takeaway
Analyses run from crude to principled:
- **Crude:** single-day t-tests or Mann-Whitney on volume, and the traditional T/C at the last day.
- **Better:** per-animal log-linear growth rates (rate-based T/C).
- **Principled:** linear mixed-effects models on log volume with random animal effects. These extend to piecewise, polynomial, spline (GAMM) and mixture models for heterogeneous responders.

Because animals leave the study when tumours reach size limits, dropout is informative for any last-day comparison. Under the usual mechanism, euthanasia at a pre-set size, the dropout is missing-at-random given observed volumes, so likelihood-based mixed models remain valid.

### Cited Findings
- **Hather et al. 2014: the traditional T/C is biased, and a rate-based T/C is more efficient.**
  - Traditional T/C = mean treated volume / mean control volume "at the final day of treatment". It "is biased because animals are usually sacrificed when the tumor volume exceeds 10% of the body weight or exceeds 2 cm in diameter". A second bias arises when control tumours slow down from nutrient or oxygen limits.
  - The proposed per-animal model is "log10(tumor volume) = a + b × time + error". Rate-based T/C = 10^((μT − μC) × 21 days). Growth rates were estimated "for any animal with at least two unique measurement times".
  - Across 219 studies (36 cell-line xenograft models, 1103 control-vs-treatment comparisons; 78% used 10 animals/group), "the rate-based T/C requires fewer animals to achieve the same power as the traditional T/C". "14-day studies are more cost efficient" than 21-day studies, and "six animals per group, with a power of 0.96, is reasonable for routine compound screening".
  - Mixed-effects models offer "the ability to model missing data, mouse-to-mouse variability in the growth rates, and a correlated noise structure".
  - Source: [Hather et al. 2014, Cancer Inform, doi:10.4137/CIN.S13974](https://doi.org/10.4137/CIN.S13974)
- **TumGrowth (Enot et al. 2018) offers three analysis families.**
  - **Longitudinal:** whole curves or segments, with automatic breakpoint detection and outlier detection "on the basis of Bonferroni-corrected p-values calculated from the residuals". Curves are then tested by "type II ANOVA and pairwise comparisons", with model diagnostic plots.
  - **Cross-sectional:** a single user-chosen day, using "Wilcoxon rank sum test that can be adjusted by the Holm method".
  - **Time-to-endpoint:** Kaplan-Meier with Cox and Firth correction.
  - It also auto-generates Materials and Methods text and statistical reports.
  - Source: [Enot et al. 2018, OncoImmunology, doi:10.1080/2162402X.2018.1462431](https://doi.org/10.1080/2162402X.2018.1462431)
- **Laajala et al. 2012: mixture mixed models for heterogeneous responders.** Preclinical experiments "often result in heterogeneous datasets that include growing, regressing, or stable growth profiles". Growing and poorly growing tumours are detected by "an expectation-maximization algorithm coupled within a mixed-effects modeling framework" (an R package). The method improves detection of subtle effects and reveals hidden subgroups, such as ERβ in MCF-7. "Model-based testing of treatment effect on the tumor growth rate (or slope) was shown as particularly informative." — [Laajala et al. 2012, Clin Cancer Res, doi:10.1158/1078-0432.CCR-11-3215](https://doi.org/10.1158/1078-0432.CCR-11-3215)
- **Forrest et al. 2020 (Genentech): GAMM on log volume.** Longitudinal data "can feature mid-study dropouts and complex nonlinear temporal response patterns". Exponential growth models are "too rigid". Group trends for log tumour volume are estimated "as regression splines in a generalized additive mixed model". The summary statistic "reduces to the log-linear growth rate for data well described by exponential growth", and the approach improves power over the simple exponential model. — [Forrest et al. 2020, Cancer Res, doi:10.1158/0008-5472.CAN-20-0342](https://doi.org/10.1158/0008-5472.CAN-20-0342)
- **Ovarian PDX case study (2021).** "Linear mixed effects regression models applied to the natural log scale were shown to describe the observed data well". Some models needed quadratic or cubic time terms for delayed regression or regrowth. Spatial(power), spatial(power)+RE and RE covariance structures were reasonable. LMMs "use all available data, and allow estimation of tumor doubling time". — [Sci Rep 2021, doi:10.1038/s41598-021-87470-x](https://doi.org/10.1038/s41598-021-87470-x)
- **Mixed vs joint models under size-based euthanasia (2023).** In a mouse clinical trial with 225 mice, "of 103 deaths, 97 mice were sacrificed when reaching a predetermined tumor size (MAR data)". Slope estimates were 0.24 log(mm³)/week (mixed) vs −0.02 (joint). Simulation "confirmed the bias in the slope estimate from the joint model". The authors conclude "mixed models are more robust than joint models" and recommend choosing the model "according to nature of mice deaths". — [Cancer Res Commun 2023, doi:10.1158/2767-9764.CRC-22-0238](https://doi.org/10.1158/2767-9764.CRC-22-0238)
- **Tan et al. 2002: informative censoring and truncation in xenograft data.** "a mouse may die before the end of a study or may be sacrificed when its tumor volume quadruples". Missingness is also "caused by drastic tumor shrinkage (<0.01 cm³)". With small samples, "asymptotic inferences are usually not appropriate". The authors propose EM-based and Bayesian tests "accounting for informative censoring". — [Tan et al. 2002, Biometrics, doi:10.1111/j.0006-341X.2002.00612.x](https://doi.org/10.1111/j.0006-341X.2002.00612.x)
- **Heitjan 2011 review.** Statistical modelling advances improve inference from xenograft experiments. Open challenges include "modeling of intertumor heterogeneity" and robust biologically grounded models. — [Heitjan 2011, Clin Cancer Res, doi:10.1158/1078-0432.CCR-10-3279](https://doi.org/10.1158/1078-0432.CCR-10-3279)
- **Xeva's LMM in code.** `lme(log(volume) ~ time * exp.type, random = ~ 1 | model.id)`. The treatment effect is the time × arm interaction, so it uses random intercepts only. — [Xeva R/lmm.R, GitHub](https://github.com/bhklab/Xeva/blob/master/R/lmm.R)
- **ARRIVE 2.0 E&E on covariates.** Factors affecting variability should be handled "as a blocking factor... or as a covariate (e.g., starting tumour size at point of randomisation)". — [ARRIVE E&E 2020](https://doi.org/10.1371/journal.pbio.3000411)

### Inferences
- **Default analysis for BenchAnalyst's mixed-model tool:**
  - log(volume) ~ day × group + (1 + day | animal);
  - test the day × group interaction, i.e. the growth-rate difference;
  - report the rate-based T/C with a CI, since it is interpretable to biologists;
  - include baseline (randomisation-day) volume as a covariate or model it as the intercept.
- **Check for non-linearity** (regression then regrowth, plateau) with residual plots. Offer piecewise or spline terms, or restrict to the treatment window as Hather did.
- **Make the dropout mechanism explicit.** Euthanasia at a size threshold is MAR given observed volumes, so likelihood-based LMMs are valid and complete-case or last-day analyses are biased. Death from toxicity or unobserved causes may be MNAR: flag it, and run sensitivity analyses.
- **Guard against the analyst degrees of freedom TumGrowth makes easy.** Choosing a single "best" day after looking at the plot, and residual-based outlier removal, both inflate false positives. Cross-sectional days should be pre-specified.

### Gaps
- The TumGrowth paper does not state the exact transformation and model family of its longitudinal module. It appears to be a linear model with type II ANOVA, and I did not verify whether log or cubic-root volume is used by default. The kroemerlab/TumGrowth GitHub documentation would settle it.
- Heitjan 2011's full text was not retrievable (abstract only).

---

## Part 1, Q4. How are TGI and %T/C defined, on which day, and why are "last observation" comparisons biased?

### Takeaway
There is no single TGI definition. "T/C" may be computed:
- on raw final volumes;
- on relative tumour volume (V/V0);
- on change from baseline (ΔT/ΔC);
- from fitted growth rates.

It may also be computed with means or medians, on the "final day of treatment" or another day. Tools disagree even in code. Classification cut-offs descend from NCI conventions (T/C ≤ 0.42 active, ≤ 0.10 highly active) and are applied without inference. Last-day comparisons are biased because the largest tumours (mostly controls) are removed first. Simulations show some per-mouse TGI variants inflate type I error.

### Cited Findings
- **Traditional T/C and its bias (Hather et al. 2014).** Defined as mean treated volume over mean control volume "at the final day of treatment", it is "the most commonly used summary of antitumor activity". It is biased by size-based sacrifice and by control-tumour growth slowing. — [Hather et al. 2014](https://doi.org/10.4137/CIN.S13974)
- **Three T/C variants and NCI cut-offs (JAX PDX, PeerJ 2019).**
  - The three variants are traditional T/C (VT/VC), relative-tumour-volume T/C ((Vx/V0)T / (Vx/V0)C), and rate-based T/C.
  - Classification: "highly responsive" (ratio < 0.1), "responsive" (0.1–0.42), "nonresponsive" (> 0.42), "adapted from the Drug Evaluation Branch of Cancer Treatment, NCI, which defines a T/C ≤ 0.42 as an active drug and T/C ≤ 0.10 as a highly active drug".
  - Data: 70 PDX models, 10 cancer types, cisplatin, cohorts of 3–10 mice, up to 28 days. Control growth rate influenced classification more than initial volume. "A cohort size of seven is required to achieve high statistical power"; 21 days sufficed, unlike Hather's 14-day optimum in cell-line xenografts. The mean gave more reproducible classification than the median "if no major outliers exist".
  - Source: [Malcolm et al. 2019, PeerJ, doi:10.7717/peerj.6586](https://doi.org/10.7717/peerj.6586)
- **Wu 2010: T/C cut-offs used without inference.** "The T/C ratio is converted to an antitumor activity rating using an arbitrary cutoff point and often without any formal statistical inference." Wu proposes bootstrap and small-sample likelihood-ratio CIs and tests. — [Wu 2010, J Biopharm Stat, doi:10.1080/10543401003618983](https://doi.org/10.1080/10543401003618983)
- **Outcome simulation (2022).** 18 outcomes were compared over 10,000 iterations. "final tumor volume and change in tumor volume from baseline" performed best. "novel variations of the tumor growth inhibition index (TGII)... perform poorly in several scenarios with inflated type-1 error rates and a relatively large bias". TGII (group-level) is defined as Δt/Δc, where Δ = final − start volume. — [Animal Model Exp Med 2022, doi:10.1002/ame2.12250](https://doi.org/10.1002/ame2.12250)
- **Tool disagreement: Xeva's `TGI()`.** It computes (VC_end − VT_end)/(VC_0 − VT_0), described in comments as using median curves. This differs from the change-from-baseline ratios above; the denominator approaches 0 when arms start balanced. — [Xeva R/tgi.R, GitHub](https://github.com/bhklab/Xeva/blob/master/R/tgi.R)
- **RP:CB example of an end-of-study comparison failing.** Anti-CD47 orthotopic breast tumours: "The weight of tumors after 30 days... were not found to be statistically different... However, our efforts to replicate this experiment were confounded because spontaneous regression of tumors occurred in several of the mice." — [RP:CB Replication Study, eLife 2017, doi:10.7554/eLife.18173](https://doi.org/10.7554/eLife.18173)
- **RP:CB example: same direction, not significant.** Cimetidine A549 xenograft: "decreased tumor volume... in the same direction as the original study... it was not statistically significant". A random-effects meta-analysis of original plus replication was significant. — [RP:CB Replication Study, eLife 2017, doi:10.7554/eLife.17044](https://doi.org/10.7554/eLife.17044)

### Inferences
- **The TGI tool must state its exact formula.** Write it out, e.g. %TGI = 100 × (1 − ΔT/ΔC) with Δ = mean(V_day) − mean(V_0). Also state the day, the mean vs median choice, and how many animals were still on study in each arm that day.
- **Refuse or warn on a "last observation" T/C.** If arms have lost animals unequally before the analysis day (typically controls hitting size limits), a last-observation-carried-forward or complete-case T/C is biased. Prefer the LMM growth-rate T/C, or report T/C on the last day with all animals still present.
- **Never present a T/C class (≤ 0.42 "active") as a statistical conclusion.** Attach a bootstrap or model-based CI.
- **Pre-specify the comparison day.** Choosing the day of maximal separation after viewing curves is a forking-paths problem.

### Gaps
- I did not retrieve a primary NCI document (e.g. Geran et al. 1972) to quote the original T/C conventions. They are cited secondarily in the PeerJ paper.
- No meta-research quantifies how often published papers mis-define TGI.

---

## Part 1, Q5. What response criteria are used (mRECIST-like for PDX, PPTP objective response)?

### Takeaway
PDX "mouse clinical trials" classify each animal or model with RECIST-inspired volume criteria:
- **Gao et al. 2015 mRECIST:** best response and best average response computed from day 10 onwards.
- **PPTP/C categories:** PD1/PD2/SD/PR/CR/MCR, built on regression depth and time-to-event.

Both are threshold rules on noisy caliper data. The group call is typically the median animal category.

### Cited Findings
- **Gao et al. 2015 PDX clinical trial design.** About 1,000 PDX models were established, and "in vivo compound screens using a 1 × 1 × 1 experimental design (PDX clinical trial or PCT)" assessed "population responses to 62 treatments across six indications". — [Gao et al. 2015, Nat Med, doi:10.1038/nm.3954](https://doi.org/10.1038/nm.3954)
- **mRECIST thresholds as implemented in Xeva (citing Gao 2015).**
  - ΔVol_t = 100 × (V_t − V_0)/V_0.
  - Average response = running mean of ΔVol.
  - BestResponse and BestAvgResponse are the minima from `min.time = 10` days onwards.
  - Classification, applied in order:
    - **PD:** default;
    - **SD:** BestResponse < 35 and BestAvgResponse < 30;
    - **PR:** BestResponse < −50 and BestAvgResponse < −20;
    - **CR:** BestResponse < −95 and BestAvgResponse < −40.
  - Source: [Xeva R/mRECIST.R, GitHub bhklab/Xeva](https://github.com/bhklab/Xeva/blob/master/R/mRECIST.R); Xeva paper: [Mer et al. 2019, Cancer Res, doi:10.1158/0008-5472.CAN-19-0349](https://doi.org/10.1158/0008-5472.CAN-19-0349)
- **PPTP/C solid-tumour categories (per animal).**
  - **PD:** "< 50% tumor regression throughout the study and > 25% tumor growth at end of study".
  - **PD1 / PD2:** PD with time-to-event ≤ / > 200% of control median.
  - **SD:** "< 50% regression... and ≤ 25% tumor growth".
  - **PR:** "≥ 50% tumor regression at any point... and measurable tumor volume throughout".
  - **CR:** "disappearance of measurable tumor volume".
  - **MCR:** "no measurable tumor volume for at least 3 consecutive weekly readings at any time after treatment was completed".
  - **Group response:** the median of per-mouse scores (PD1=0, PD2=2, SD=4, PR=6, CR=8, MCR=10). Halfway medians are assigned to the lower category.
  - **Other statistics:** minRTV is compared by Wilcoxon rank-sum, and V0 balance is checked by Wilcoxon.
  - Source: [PPTP/C Statistical Methods, Zenodo](https://doi.org/10.5281/zenodo.13871579)
- **20 years of PPTP/C results.** Across 3,382 model-testing experiments, the objective response rate was 21% (15% solid, 37% ALL). This runs "Contrary to the perception... that most agents tested preclinically show activity". Conventional cohorts were "8–10 mice/treatment group". Single-mouse trials (SMT) are discussed as an alternative for covering genetic diversity. — [Smith et al. 2024, Pharmacol Ther, doi:10.1016/j.pharmthera.2024.108742](https://doi.org/10.1016/j.pharmthera.2024.108742)
- **Standard PPTP graphics.** KM EFS curves, tumour volume growth curves and RTV curves. For SMT designs, swimmer plots (censoring marked "+") and waterfall plots of minRTV−1. — [PPTP/C Statistical Methods, Zenodo](https://doi.org/10.5281/zenodo.13871579)

### Inferences
- **Add an mRECIST/PPTP classifier to BenchAnalyst.** It should output per-animal categories plus a waterfall plot. It must declare the start day (day 10 for mRECIST), the baseline definition and the zero-volume handling.
- **Response categories are not significance tests.** In 1×1×1 designs there is no within-model replication. Inference is across models (population response), not within a model.

### Gaps
- I could not access the Gao 2015 Methods text directly (paywalled). The thresholds above are from Xeva's open-source implementation, which cites Gao 2015, and should be confirmed against the original Supplementary Methods.

---

## Part 1, Q6. What do sample size and power look like in tumour and animal studies?

### Takeaway
Typical cohorts are 8–10 mice per arm, and formal sample-size calculations are almost never reported. The original RP:CB animal experiments had a median n of about 22 animals per experiment. Using all longitudinal data (growth rates or LMMs) buys substantial power over single-day comparisons. Published estimates of adequate n range from 6 (cell-line xenografts, rate-based) to 7 (PDX, T/C classification).

### Cited Findings
- **Hather et al. 2014.** 78% of 219 Takeda studies used 10 animals per group. Rate-based T/C needs fewer animals, and six per group gives power 0.96 for routine screening. — [Hather et al. 2014](https://doi.org/10.4137/CIN.S13974)
- **JAX PDX (Malcolm et al. 2019).** "A cohort size of seven is required to achieve high statistical power" (bootstrap from N=3 to 7 vs all). — [Malcolm et al. 2019, PeerJ](https://doi.org/10.7717/peerj.6586)
- **Laajala et al. 2012.** The framework provides "guidance on the selection of sufficient sample sizes and most informative treatment periods". Without it, differences "would have gone undetected or had required considerably higher number of animals". — [Laajala et al. 2012](https://doi.org/10.1158/1078-0432.CCR-11-3215)
- **Sample-size calculations are almost never reported.**
  - Macleod et al. 2015: "none of the 146 reported a sample size calculation" in a random PubMed sample, and 0.7% (20/2,671) did in systematic-review datasets.
  - RP:CB: of the 36 animal effects across 15 experiments, "none reported determining sample size a priori".
  - Sources: [Macleod et al. 2015, PLoS Biol, doi:10.1371/journal.pbio.1002273](https://doi.org/10.1371/journal.pbio.1002273); [Errington et al. 2021a, eLife, doi:10.7554/eLife.71601](https://doi.org/10.7554/eLife.71601)
- **RP:CB replications needed larger n.** Replication protocols for animal experiments averaged 30 animals (median 26) vs 24 in the originals (median 22): "25% higher". — [Errington et al. 2021b, eLife, doi:10.7554/eLife.67995](https://doi.org/10.7554/eLife.67995)
- **Small-n effect inflation (Holman et al. 2016).** With n=8+8 and a true d = 0.875, the mean estimated effect among significant trials was d = 1.52, "an inflation of 175%". — [Holman et al. 2016](https://doi.org/10.1371/journal.pbio.1002331)
- **Festing & Altman 2002.** The guidelines urge "estimating the size of the experiment using power and sample size calculations" and choosing the experimental unit, randomisation and formal designs (completely randomised, randomised block). — [Festing & Altman 2002, ILAR J, doi:10.1093/ilar.43.4.244](https://doi.org/10.1093/ilar.43.4.244)
- **ARRIVE E&E on one-sided tests.** One-sided tests require justification, and "Two-sided tests... are much more common". — [ARRIVE E&E 2020](https://doi.org/10.1371/journal.pbio.3000411)

### Inferences
- **Add a power tool for longitudinal designs.** It should simulate from pilot or historical growth-rate SDs, as Hather did with historical datasets. The agent should report achieved precision (CI width) rather than post-hoc power.
- **Flag "significant at n = 3–5" results as likely inflated** (winner's curse). Present effect sizes with CIs.

### Gaps
- No cross-literature survey of tumour-study group sizes was found beyond single-company (Takeda) and single-resource (JAX) datasets.

---

## Part 1, Q7. What does practice say about randomisation, blinding, the experimental unit, cages, and multiple tumours per mouse (ARRIVE 2.0)?

### Takeaway
ARRIVE 2.0's Essential 10 makes the following minimum reporting:
- study design and experimental unit;
- sample size;
- inclusion/exclusion;
- randomisation;
- blinding;
- outcome measures;
- statistical methods;
- animals, procedures and results.

For tumour studies, ARRIVE explicitly recommends stratified or block randomisation on starting tumour volume, and modelling baseline volume as a covariate. The experimental unit is the entity independently randomised to treatment. With systemic dosing that is the mouse (or the cage, if treatment is given per cage, e.g. in diet or water). So multiple tumours per mouse are observational units, not independent replicates. Cage effects, for example via microbiota, can confound treatment.

### Cited Findings
- **The Essential 10.**
  - The "ARRIVE Essential 10... constitutes the minimum requirement". Item 1 asks for "The experimental unit (e.g., a single animal, litter, or cage of animals)". Item 3 asks authors to "report any animals, experimental units, or data points not included in the analysis and explain why".
  - Motivating figures: randomisation "reported in only 30%–40% of publications", blinding "approximately 20%", sample size justification "less than 10%".
  - Source: [Percie du Sert et al. 2020, PLoS Biol, doi:10.1371/journal.pbio.3000410](https://doi.org/10.1371/journal.pbio.3000410)
- **ARRIVE E&E on randomising on tumour size.** "Stratified randomisation uses the same principle as randomisation within blocks, only the strata tend to be traits of the animal that are likely to be associated with the response (e.g., weight class or tumour size class)... This approach works well for a continuous nuisance variable such as body weight or starting tumour volume." Listed nuisance variables include "Litter, cage, or fish tank" and "initial tumour volume". — [ARRIVE E&E 2020](https://doi.org/10.1371/journal.pbio.3000411)
- **ARRIVE E&E on cages and blinding of the analyst.**
  - Cages: "in a study investigating diet using cages of animals housed in pairs, the number of animals is double the number of experimental units".
  - Analyst blinding "is often neglected but is important, as the analyst makes many semisubjective decisions such as applying data transformation... handling missing data, and handling outliers".
  - Source: [ARRIVE E&E 2020](https://doi.org/10.1371/journal.pbio.3000411)
- **Lazic et al. 2018: three criteria for genuine replication.** The experimental unit is "the entity that is randomly and independently assigned to experimental conditions". To count as replicates, EUs must:
  1. "be independently randomised to the treatment conditions";
  2. receive the treatment "independently applied to each EU and must not affect or spillover to adjacent EUs";
  3. "not influence each other".

  The EU "can correspond to parts of a BU; for example, individual eyes, patches of skin... as long as these parts can be randomly and independently assigned to different conditions". — [Lazic, Clarke-Williams & Munafò 2018, PLoS Biol, doi:10.1371/journal.pbio.2005282](https://doi.org/10.1371/journal.pbio.2005282)
- **Bilateral transplantation is a recognised design.** Workman et al. list "Facilitates the use of bilateral transplantation after pilot studies" as an advantage of s.c. models. They also note that genetically engineered or carcinogen models develop multiple tumours, for which similar size limits apply. — [Workman et al. 2010](https://doi.org/10.1038/sj.bjc.6605642)
- **Cage effects on the microbiome.** Co-housing and maternal effects are expected to shape microbiomes "and have the potential to confound other manipulated factors". A littermate-controlled experiment detected cage (social group) and maternal effects but no genotype difference. — [Sci Rep 2021, doi:10.1038/s41598-021-89185-5](https://doi.org/10.1038/s41598-021-89185-5)
- **Kilkenny et al. 2009 on the experimental unit.** The experimental unit "was not clearly identified in 13% of the 48 studies assessed in more detail". — [Kilkenny et al. 2009, PLoS ONE, doi:10.1371/journal.pone.0007824](https://doi.org/10.1371/journal.pone.0007824)

### Inferences
- **Two tumours per mouse with systemic drug:** n = mice, not tumours. Analyse with a random mouse effect (tumours nested in mouse, repeated over time). Alternatively, average tumours within mouse.
- **Within-mouse designs are different.** If one flank is treated (e.g. intratumoural injection or local radiation) and the other is the control, the tumour can be the EU, but contralateral (abscopal/systemic) spillover violates criterion 2.
- **Cages:** if all treated mice share cages, treatment is confounded with cage. The agent should request cage IDs and fit cage as a random effect or block. Cage is the EU when the treatment is cage-level (diet, water, co-housing).
- **Randomisation on baseline volume should be checked.** The agent should test V0 balance (PPTP does this by Wilcoxon) and include V0 as a covariate or intercept. Many labs "randomise" by sorting tumour sizes into balanced groups; that is acceptable if reported, and the analysis should account for it.

### Gaps
- No methodological paper was found that specifically quantifies the prevalence or consequence of analysing bilateral tumours as independent. The recommendation above is an inference from the Lazic 2018 criteria.

---

## Part 1, Q8. What reporting failures are documented in animal studies (Kilkenny 2009, Macleod 2015, and later)?

### Takeaway
Across surveys of thousands of in vivo papers:
- randomisation, blinding and sample-size justification are rarely reported;
- animal numbers are often missing or inconsistent;
- attrition is rarely explained.

Reporting of randomisation was negatively associated with journal impact factor. Journal checklists (Nature's 2013 policy) produced measurable but partial improvement.

### Cited Findings
- **Kilkenny et al. 2009: survey of 271 publications (mice, rats, primates).**
  - "Most of the papers surveyed did not use randomisation (87%) or blinding (86%)".
  - "Only 70% of the publications that used statistical methods described their methods and presented the results with a measure of error or variability".
  - Of studies reporting randomisation, "9% (3/33) provided details of the method".
  - Blinding was reported in 14% (5/35) of papers using qualitative scores (mouse papers: 0/9).
  - In 4% of papers animal numbers were never reported. In "35% (69/198)... the number of animals was either not reported in the results section, was unclear, or was different from that reported in the methods".
  - Only 59% reported hypothesis, three animal characteristics and animal numbers together.
  - Source: [Kilkenny et al. 2009, PLoS ONE, doi:10.1371/journal.pone.0007824](https://doi.org/10.1371/journal.pone.0007824)
- **Macleod et al. 2015: risk-of-bias reporting.**
  - **Random PubMed sample:** randomisation 20% (27/134 where appropriate), blinded outcome assessment 3% (4/146), conflict-of-interest statement 10%, sample-size calculation 0/146.
  - **Systematic-review datasets (2,671 papers):** randomisation 24.8%, blinding 29.5%, sample-size calculation 0.7%.
  - **Impact factor:** median impact factor was "0.4 lower in studies reporting randomisation". Over 1992–2011 this reversed from +0.3 to −0.8.
  - **Five leading UK institutions (1,173 publications):** randomisation reporting was lowest (17.3%).
  - Source: [Macleod et al. 2015, PLoS Biol, doi:10.1371/journal.pbio.1002273](https://doi.org/10.1371/journal.pbio.1002273)
- **Holman et al. 2016.** In cancer and stroke studies, attrition was rarely reported. Verifiable attrition "was impossible to judge in roughly 50% and 75% of 'Unclear' experiments in cancer and stroke", and attrition was higher in treatment groups. — [Holman et al. 2016](https://doi.org/10.1371/journal.pbio.1002331)
- **NPQIP 2019: effect of Nature's checklist.** Nature in vivo articles meeting all "Landis 4" items (randomisation, blinding, sample size calculation, exclusions) rose "from 0/203 prior to May 2013 to 31/181 (16.4%) after" the mandatory checklist. — [NPQIP Collaborative Group 2019, BMJ Open Science, doi:10.1136/bmjos-2017-000035](https://doi.org/10.1136/bmjos-2017-000035)
- **RP:CB animal experiments.** For the 36 animal effects (15 experiments), "none of the original experiments reported blinding, one experiment (for two effects) reported randomization, and none reported determining sample size a priori". — [Errington et al. 2021a](https://doi.org/10.7554/eLife.71601)

### Inferences
- **BenchAnalyst should emit an ARRIVE-style checklist with every in vivo analysis.** Items: EU, n per group at each stage (allocated, analysed, excluded with reasons), randomisation method, blinding of measurer and analyst, pre-specified endpoints, humane endpoints. It should refuse to silently drop animals.
- **Track animal counts automatically.** A "CONSORT-like" table of animals per arm per day is cheap to produce from a tumour table. It directly addresses the Kilkenny and Holman failure modes.

### Gaps
- I did not find a 2023–2026 survey quantifying ARRIVE 2.0 compliance in oncology journals specifically.

---

## Part 2, Q9. What do pseudoreplication and the experimental unit look like in practice (Lazic 2010/2018, Aarts 2014, SuperPlots, Vaux 2012)?

### Takeaway
Treating cells, fields, technical wells, tumours, litter-mates or repeated blots as independent n is the most pervasive cross-assay error. Surveys found the following prevalence:
- Lazic 2010 (one Nature Neuroscience issue): 12% confirmed plus 36% suspected.
- Aarts 2014 (neuroscience): 53% of papers had nested data.
- Lazic 2018 (prenatal-intervention/offspring studies): 46% pseudoreplicated, 32% unclear, 22% correct.

False-positive rates can reach 37–80% or more. The remedies are to analyse at the level of the experimental unit (average, or mixed models) and to show replicate-level structure (SuperPlots).

### Cited Findings
- **Lazic 2010.**
  - Prevalence: in one issue of Nature Neuroscience, "12% of papers had pseudoreplication and a further 36% were suspected".
  - False-positive rate: with n=10/group and an intraclass correlation of 0.30, "α... of 0.37; in other words, 37% of the time (and not 5%) the null hypotheses would be (erroneously) rejected".
  - Worked example: treating 20 measurements from 2 rats as n=20 gives t₁₉ = −7.75, p = 2.7×10⁻⁷. The correct analysis gives t₁ = −2.07, p = 0.287.
  - Source: [Lazic 2010, BMC Neurosci, doi:10.1186/1471-2202-11-5](https://doi.org/10.1186/1471-2202-11-5)
- **Lazic et al. 2018.** The sample was 200 papers where treatment was applied to parents and outcomes measured in offspring. "only 22% of studies (95% CI = 17%–29%) replicated the correct entity–intervention pair". "Nearly half of the studies (46%...) had pseudoreplication while 32%... provided insufficient information". "Pseudoreplication artificially inflates the sample size, and thus the evidence for a scientific claim, resulting in false positives." — [Lazic et al. 2018, PLoS Biol, doi:10.1371/journal.pbio.2005282](https://doi.org/10.1371/journal.pbio.2005282)
- **Aarts et al. 2014.** "53% of 314 reviewed papers from five renowned journals" had nested designs. Ignoring dependency gives a false-positive probability "far higher (up to 80%) than the nominal α level". Optimisation "nearly always concerns collection of more truly independent observations". — [Aarts et al. 2014, Nat Neurosci, doi:10.1038/nn.3648](https://doi.org/10.1038/nn.3648)
- **Lord et al. 2020 (SuperPlots).**
  - "counting each cell as a separate n can easily result in false-positive rates of >50%".
  - "P values and standard error of the mean should be calculated using biological replicates—independent measurements of a population of interest, typically from independent samples or separate experiments".
  - SuperPlots "display the distribution of the entire dataset, and report statistics (such as means, error bars, and P values) that address the reproducibility". In practice: cell-level points colour-coded by replicate, replicate means overlaid, and tests on replicate means, paired by experiment where appropriate.
  - Source: [Lord et al. 2020, J Cell Biol, doi:10.1083/jcb.202001064](https://doi.org/10.1083/jcb.202001064)
- **Vaux, Fidler & Cumming 2012 (EMBO Rep).** Distinguishes replicates from independent repeats and their implications for statistics. — [Vaux et al. 2012, EMBO Rep, doi:10.1038/embor.2012.36](https://doi.org/10.1038/embor.2012.36) (full text not retrieved; cited by title and topic only)
- **Makin & Orban de Xivry 2019, mistake no. 3: "Inflating the units of analysis".** "The experimental unit is the smallest observation that can be randomly and independently assigned". — [Makin & Orban de Xivry 2019, eLife, doi:10.7554/eLife.48175](https://doi.org/10.7554/eLife.48175)
- **A 2025 retraction showing pseudoreplication plus normalisation errors together (PLOS ONE).** Each control lane on a blot "was compared individually to each treatment condition within a blot, without averaging", and "all replicate blot results with the same samples were used" in the statistics. The statistical reviewer said repeat controls within a blot "should be averaged". The editors re-analysed with one-way ANOVA "with averaging of the control lanes and technical blot replicates". — [PLOS ONE Editors 2025, Retraction, doi:10.1371/journal.pone.0328649](https://doi.org/10.1371/journal.pone.0328649)

### Inferences
- **BenchAnalyst must ask for (or infer) a hierarchy before any test.** Typical levels: experiment/batch → animal/culture → technical replicate → cell/field.
- **Default to tests on EU-level summaries, or mixed models with random effects.** Refuse cell-level t-tests unless the user explicitly overrides with a stated justification.
- **Biological replicate = independent experiment for cell lines.** For cultures, pairing by experiment day (paired t-test or a block in ANOVA) is usually the correct and more powerful analysis (cf. Lord 2020).

### Gaps
- None material. Note that Lazic 2018's 46% figure applies to developmental (litter) studies, not all biology.

---

## Part 2, Q10. What do audits show about data presentation and statistics reporting (Weissgerber 2015 and 2018)?

### Takeaway
Bar graphs of mean ± SEM dominate small-n continuous data and hide distributions, outliers and pairing. Methods sections routinely fail to state:
- which ANOVA was run;
- whether t-tests were paired;
- what post-hoc test was used.

Multi-factor designs are often squeezed into one-way ANOVAs.

### Cited Findings
- **Weissgerber et al. 2015 (703 papers, top-quartile physiology journals, Q1 2014).**
  - "85.6% of papers included at least one bar graph".
  - Univariate scatterplots appeared in 13.4%, box plots in 5.3%, histograms in 8.0%.
  - The median minimum group n per figure was 4 (IQR 3–6), and "In 75% of the papers... the minimum sample size for any group shown in a figure was between two and six".
  - 78.1% used only parametric tests.
  - "Bar graphs of paired data erroneously suggest that the groups being compared are independent".
  - Source: [Weissgerber et al. 2015, PLoS Biol, doi:10.1371/journal.pbio.1002128](https://doi.org/10.1371/journal.pbio.1002128)
- **Weissgerber et al. 2018, eLife (328 papers, June 2017).**
  - 84.5% used a t-test or ANOVA.
  - "213 papers (95% of the papers that used ANOVA) did not contain the information needed to determine what type of ANOVA was performed".
  - "26.7% of papers did not specify what post-hoc test was performed".
  - "60.9% (67/110) used a one-way ANOVA for an analysis where the study design included two or more factors", e.g. WT/KO × vehicle/drug as four groups.
  - Among repeated-measures ANOVAs, 63.4% did not specify between vs within factors.
  - "Over half of the papers (53%; 95/179) did not specify whether any t-tests were paired or unpaired".
  - Source: [Weissgerber et al. 2018, eLife 7:e36163, doi:10.7554/eLife.36163](https://doi.org/10.7554/eLife.36163)

### Inferences
- **Default plotting:** dot/strip plots with means and CIs, paired lines for paired data, and SuperPlots for nested data.
- **Default reporting:** test name, paired or unpaired, equal or unequal variance (Welch), test statistic, df, exact p, effect size and CI, and n defined.
- **Detect factorial designs.** For 2×2 genotype × treatment, recommend two-way ANOVA or a regression with an interaction term, not one-way ANOVA plus Tukey across four groups.

### Gaps
- I did not locate a 2019 eLife paper by Weissgerber on statistics reporting. The brief probably meant the 2018 eLife paper above. A related 2019 visualisation paper (Circulation, "Reveal, don't conceal") was not verified here.

---

## Part 2, Q11. What errors arise with normalised data (ratios, % of control, testing against 100% with SD = 0)?

### Takeaway
Normalising each replicate to its own control and then testing treated values against a fixed 100% does two things. It discards the control group's variance (by construction SD = 0). It also changes the error structure. Editors and statistical reviewers treat this as invalid. Normalisation strategy measurably shifts false-positive and false-negative rates.

### Cited Findings
- **The 2025 PLOS ONE retraction on SD = 0 controls.**
  - "In the underlying data, all individual values for the control groups in all western blot experiments... were equal to 100 (% of control)".
  - The statistical reviewer said "non-zero variance is needed for all groups to conduct the unpaired t test", and "a statistical test accounting for multiple comparisons should have been conducted" instead of multiple unpaired t-tests.
  - The editors re-analysed "using one-way ANOVA for the densitometry values without normalization to the control group".
  - The sAPPα densitometry was also "not normalized to a loading control".
  - Source: [PLOS ONE Editors 2025, doi:10.1371/journal.pone.0328649](https://doi.org/10.1371/journal.pone.0328649)
- **Degasperi et al. 2014: normalisation choices change test results.** Three western blot normalisation strategies were compared: fixed point/control, sum of replicate, optimal alignment. "Normalisation by fixed point tends to increase the mean CV of normalised data in a manner that naturally depends on the choice of the normalisation point... normalisation by fixed point reduces false positives and increases false negatives". "choosing normalisation points with low quantified intensities results in a high normalised data CV and should thus be avoided." — [Degasperi et al. 2014, PLoS ONE, doi:10.1371/journal.pone.0087293](https://doi.org/10.1371/journal.pone.0087293)
- **Tumour-specific ratio statistics are biased (2022).** Ratio-type tumour metrics (TGII = Δt/Δc variants) showed "inflated type-1 error rates and a relatively large bias", whereas final volume or change from baseline performed best. — [Animal Model Exp Med 2022](https://doi.org/10.1002/ame2.12250)

### Inferences
- **Correct options for "% of control" data:**
  1. Analyse raw values with experiment as a block or random effect (paired/blocked design).
  2. Analyse log-ratios (treated/control within each experiment) with a one-sample t-test of log-ratio = 0. This is legitimate because the variance of the ratio is estimated across experiments, but the control's own spread must be reported.
  3. Fit a mixed model on log(raw).
- **Flag control columns with zero variance** whenever a test compares against them.
- **Ratios should be log-transformed before averaging or testing.** Ratios are asymmetric: a 2-fold up is +100% and a 2-fold down is −50%.
- **Loading-control normalisation assumes linearity and proportionality.** The agent should ask whether signals were in the linear range.

### Gaps
- I found no peer-reviewed meta-research quantifying how common "test against 100% with control SD = 0" is across journals. Evidence here is case-based (retraction notices) plus methods papers.
- The "Misleading Westerns" review (PMC6360618) surfaced in search but was not read.

---

## Part 2, Q12. Which errors recur around multiple comparisons, interactions, paired vs unpaired designs, n = 3, and p-hacking?

### Takeaway
Recurrent errors include:
- concluding that two effects differ because one is significant and the other is not (half of interaction claims in top neuroscience journals);
- uncorrected multiplicity;
- unpaired tests on paired data, or vice versa;
- very small n with parametric summaries;
- flexible analysis (p-hacking).

All inflate false positives or effect sizes.

### Cited Findings
- **Nieuwenhuis et al. 2011.** In 513 behavioural, systems and cognitive neuroscience articles in Science, Nature, Nature Neuroscience, Neuron and J Neurosci, "78 used the correct procedure and 79 used the incorrect procedure" when comparing two effects. "incorrect analyses of interactions are even more common in cellular and molecular neuroscience". — [Nieuwenhuis, Forstmann & Wagenmakers 2011, Nat Neurosci, doi:10.1038/nn.2886](https://doi.org/10.1038/nn.2886)
- **The underlying statistical point:** "The difference between 'significant' and 'not significant' is not itself statistically significant". — [Gelman & Stern 2006, Am Stat, doi:10.1198/000313006X152649](https://doi.org/10.1198/000313006X152649)
- **Makin & Orban de Xivry 2019, ten mistakes:**
  1. absence of an adequate control condition/group;
  2. interpreting comparisons between two effects without directly comparing them;
  3. inflating the units of analysis;
  4. spurious correlations;
  5. use of small samples;
  6. circular analysis;
  7. flexibility of analysis (p-hacking);
  8. failing to correct for multiple comparisons;
  9. over-interpreting non-significant results;
  10. correlation and causation.

  Source: [Makin & Orban de Xivry 2019, eLife, doi:10.7554/eLife.48175](https://doi.org/10.7554/eLife.48175)
- **Paired vs unpaired (Weissgerber et al. 2018).** 53% of t-test papers did not say whether tests were paired. "if authors use an unpaired t-test when a paired t-test is needed, the failure to account for repeated measurements on the same subject will lead to an incorrect p-value". — [Weissgerber et al. 2018](https://doi.org/10.7554/eLife.36163)
- **Multiple unpaired t-tests vs control instead of a multiple-comparison procedure** were judged inappropriate in the 2025 retraction. — [PLOS ONE Editors 2025](https://doi.org/10.1371/journal.pone.0328649)
- **Small n.**
  - Weissgerber 2015: the median minimum n per group was 4, and for 75% of papers 2–6. — [Weissgerber et al. 2015](https://doi.org/10.1371/journal.pbio.1002128)
  - Holman 2016: n=8+8 inflates significant effect sizes by up to 175%. — [Holman et al. 2016](https://doi.org/10.1371/journal.pbio.1002331)
- **Biased exclusion acts like p-hacking.** Biased removal of animals or outliers "dramatically increased probability of false positive results". — [Holman et al. 2016](https://doi.org/10.1371/journal.pbio.1002331)
- **TumGrowth's residual-based outlier removal** is an optional step ("Bonferroni-corrected p-values calculated from the residuals (if required)"). — [Enot et al. 2018](https://doi.org/10.1080/2162402X.2018.1462431)
- **ARRIVE E&E on outlier tests.** "Explicitly state when built-in models in statistics packages have been used to remove outliers (e.g., GraphPad Prism's outlier test)". — [ARRIVE E&E 2020](https://doi.org/10.1371/journal.pbio.3000411)

### Inferences
- **"Effect in KO but not WT"** requires an interaction test (two-way ANOVA or regression), which BenchAnalyst should run automatically. Separate within-genotype tests are not enough.
- **Multiplicity.** Use Dunnett for many-vs-control, Tukey for all pairs, Holm or BH for families of endpoints or time points. Report the family definition.
- **n = 3.** Show all points. Avoid normality-dependent claims. Present CIs, consider exact or permutation tests, and never pool technical replicates into n.
- **Log every analysis choice** (exclusions, transformations, chosen day) so that p-hacking-by-default is auditable.

### Gaps
- Head et al. 2015 (PLoS Biol, p-hacking via text-mined p-curves) and Button et al. 2013 (power failure) were not re-read in this session, so no figures from them are given.

---

## Part 2, Q13. What did the Reproducibility Project: Cancer Biology (Errington et al. 2021) find, and which analysis issues did it identify in the originals?

### Takeaway
RP:CB planned 193 experiments from 53 high-impact papers but completed only 50 experiments from 23 papers. For positive effects, replication effect sizes had a median 85% smaller than the originals, and 40% of replications succeeded on ≥3 of 5 criteria (46% overall, including nulls). Animal experiments replicated worst on the significance criterion (12% vs 54%), largely because their original effect sizes were smaller. The originals mostly lacked the data and statistics needed to compute effect sizes:
- only 2% had open data;
- 27% gave only representative images;
- 21% reported p-values without naming the test.

### Cited Findings
- **Headline results (Errington et al. 2021a).**
  - "A total of 50 experiments from 23 papers were repeated, generating data about the replicability of a total of 158 effects". Of these, 136 were positive, 22 null, and 41 were reported only as representative images.
  - "for positive effects, the median effect size in the replications was 85% smaller than the median effect size in the original experiments, and 92% of replication effect sizes were smaller than the original".
  - "For positive effects, 40% of replications (39/97) succeeded according to three or more of these five methods, and for null effects 80% of replications (12/15)... combining positive and null effects, the success rate was 46% (51/112)".
  - Source: [Errington et al. 2021a, eLife 10:e71601, doi:10.7554/eLife.71601](https://doi.org/10.7554/eLife.71601)
- **Animal vs non-animal (positive effects).**
  - Same direction and significant: "12% ... for animal experiments, compared with 54% for non-animal experiments".
  - Within the 95% prediction interval: 44% vs 63%. Replication ES ≥ original ES: 0/25 animal.
  - Median original ES was 1.61 for animal vs 3.65 for non-animal, and "original findings with smaller effect sizes were less likely to replicate".
  - "The multi-level analysis does not support the conclusion that there is a meaningful difference in the replication rates of animal and non-animal experiments."
  - Replication sample sizes were larger than the originals (median 12.0 vs 8.9 for positive effects).
  - Source: [Errington et al. 2021a](https://doi.org/10.7554/eLife.71601)
- **Barriers to replication (Errington et al. 2021b).**
  - "the data needed to compute effect sizes and conduct power analyses was publicly accessible for just 4 of 193 experiments".
  - After contacting authors, raw data were obtained for 16% and summary data for 14%; "nothing was shared for 131 experiments (68%)".
  - "Statistical analyses were reported for 78 of the 193 experiments (40%)", and "it was unclear what statistical test was used in 16 of the 78 experiments (21%)".
  - "27% of experiments just presenting representative images". Analysis code was shared for 13%, and was openly available for 1 experiment.
  - "none of the 193 experiments were described in sufficient detail".
  - "67% of the peer-reviewed protocols required modifications... just 41% of those modifications could be implemented".
  - Authors were "extremely or very helpful for 41%", and not helpful or unresponsive for 32%.
  - When data were missing, the team estimated "bar heights and error bars from graphs".
  - Source: [Errington et al. 2021b, eLife 10:e67995, doi:10.7554/eLife.67995](https://doi.org/10.7554/eLife.67995)
- **In vivo-specific replication outcomes:**
  - MLL leukaemia survival not replicated: [doi:10.7554/eLife.25306](https://doi.org/10.7554/eLife.25306)
  - PREX2 tumour-free survival not replicated, with a radically different control baseline: [doi:10.7554/eLife.21634](https://doi.org/10.7554/eLife.21634)
  - Anti-CD47 tumour weight not significant, confounded by spontaneous regressions: [doi:10.7554/eLife.18173](https://doi.org/10.7554/eLife.18173)
  - Cimetidine xenograft in the same direction but not significant, with the meta-analysis significant: [doi:10.7554/eLife.17044](https://doi.org/10.7554/eLife.17044)
  - JQ1 survival replicated, but tumour burden was not testable because of early control deaths: [doi:10.7554/eLife.21253](https://doi.org/10.7554/eLife.21253)
- **Open materials.** "All experimental details (e.g., additional protocol details, data, analysis files) of the individual replications and data, code, and materials for the overall project are openly available at https://osf.io/collections/rpcb/". Meta-analytic outcomes are at https://osf.io/e5nvr/. — [Errington et al. 2021a](https://doi.org/10.7554/eLife.71601)

### Inferences
- **Lessons for an agent:**
  1. Always report n, the test, an effect size with CI, and the data, so that a result can be meta-analysed.
  2. Treat a single small in vivo effect (d ≈ 1.6 with n ≈ 8–10) as provisional.
  3. Watch for control-arm baseline drift (PREX2) and differential early death (JQ1), both of which can break pre-specified endpoints.

### Gaps
- The OSF API and collection page could not be fetched in this session (network or JS restrictions), so per-study file inventories (which replications include per-animal tumour or survival CSVs) were not verified.

---

## Part 2, Q14. Which statistical review checklists exist (ARRIVE 2.0, MDAR, Nature reporting summary, Cell Press STAR Methods)?

### Takeaway
- **ARRIVE 2.0 (2020):** the in vivo standard (Essential 10 plus Recommended Set).
- **MDAR (2021):** a cross-journal minimum framework across Materials, Design, Analysis and Reporting, with a checklist and elaboration document.
- **Journal instruments:** Nature's reporting summary (since 2013 as a checklist) and Cell Press STAR Methods (introduced 2016) operationalise these. Nature's checklist measurably improved risk-of-bias reporting.

### Cited Findings
- **ARRIVE 2.0** splits items into the "ARRIVE Essential 10" (minimum) and the "Recommended Set" (context). New items include inclusion/exclusion criteria, protocol registration and data access. — [Percie du Sert et al. 2020, PLoS Biol, doi:10.1371/journal.pbio.3000410](https://doi.org/10.1371/journal.pbio.3000410); E&E: [doi:10.1371/journal.pbio.3000411](https://doi.org/10.1371/journal.pbio.3000411)
- **MDAR framework, checklist and pilot.**
  - "The Framework sets out minimum requirements and best-practice recommendations across four core areas of Materials (including data and code), Design, Analysis, Reporting (MDAR)".
  - Framework: https://osf.io/xfpn4/. Checklist: https://osf.io/bj3mu/.
  - Pilot: "Participating journal teams screened 289 manuscripts"; "Eighty percent of 211 corresponding authors... and 84% of 33 editorial staff, found the checklist 'very' or 'somewhat' helpful". Editorial checking took a mean of 24 min (median 15).
  - Pilot journals included eLife, EMBO journals, Molecular Cancer Therapeutics, PLOS Biology, PNAS, Science and Scientific Reports.
  - Source: [Macleod et al. 2021, PNAS, doi:10.1073/pnas.2103238118](https://doi.org/10.1073/pnas.2103238118)
- **Nature reporting summary.** Nature's mandatory checklist (from May 2013) raised full Landis-4 compliance in in vivo papers from 0% to 16.4%. — [NPQIP 2019, doi:10.1136/bmjos-2017-000035](https://doi.org/10.1136/bmjos-2017-000035). The current form: [Nature Portfolio Reporting Summary PDF](https://www.nature.com/documents/nr-reporting-summary-flat.pdf)
- **Cell Press STAR Methods.** Introduced in the editorial "A STAR Is Born". — [Marcus et al. 2016, Cell, doi:10.1016/j.cell.2016.08.021](https://doi.org/10.1016/j.cell.2016.08.021); author guide: [cell.com/star-authors-guide](https://www.cell.com/star-authors-guide)
- **SYRCLE risk-of-bias tool for animal studies.** [Hooijmans et al. 2014, BMC Med Res Methodol, doi:10.1186/1471-2288-14-43](https://doi.org/10.1186/1471-2288-14-43) (not re-read here; cited as an existing instrument)
- **The "Landis 4" core items** (randomisation, blinding, sample-size estimation, data handling/exclusions) come from [Landis et al. 2012, Nature 490:187, doi:10.1038/nature11556](https://doi.org/10.1038/nature11556), as referenced in MDAR and NPQIP.

### Inferences
- **BenchAnalyst's report generator should fill a merged checklist.** ARRIVE Essential 10, the MDAR "Analysis" items and the Nature "Statistics" items overlap heavily:
  - exact n per group and what n is;
  - whether measures are independent or repeated;
  - test and sidedness;
  - multiplicity handling;
  - assumptions checked;
  - centre and dispersion definitions (SD vs SEM vs CI);
  - effect sizes with CIs;
  - exact p-values;
  - exclusions;
  - randomisation and blinding.

### Gaps
- I could not extract the text of the Nature Reporting Summary PDF (font-encoded) or the Cell Press STAR Methods guide (HTTP 403). Their exact item wording is not verified here. Both are widely described as requiring exact n, a definition of n, the tests used, and centre and dispersion definitions, but confirm against the documents before quoting.

---

## Part 3, Q15. Which public datasets offer raw per-animal data plus published results, as "reproduce the paper" benchmark tasks?

### Takeaway
The best candidates combine per-animal longitudinal data, or individual time-to-event data, with a published analysis:
- **PDX Encyclopedia / Gao 2015:** via Xeva's packaged PDXE subset.
- **RP:CB replications on OSF:** registered reports with pre-specified analyses and in vivo tumour and survival experiments.
- **Teaching datasets:** the CAUSEweb tumour growth set (37 mice, 4 arms, dropout by euthanasia) and the R `survival::rats` litter-matched carcinogenesis data (a clustering/frailty test).
- **Human survival tables:** the TCGA-CDR, a curated pan-cancer resource with endpoint recommendations.
- **PPTP/C Zenodo:** group-level summaries only, but with a fully specified analysis protocol (useful for "apply this SOP" tasks).

### Cited Findings
- **PDX Encyclopedia (Gao et al. 2015).** About 1,000 PDXs and 62 treatments in a 1×1×1 PCT design. — [Gao et al. 2015, Nat Med, doi:10.1038/nm.3954](https://doi.org/10.1038/nm.3954). The Xeva R package ships `brca`, "A Xeva object containing only breast cancer PDXs from the PDXE dataset" (source cited as Gao 2015), with functions for mRECIST, TGI, slopes, AUC and LMM. — [Xeva R/data.R](https://github.com/bhklab/Xeva/blob/master/R/data.R); [Mer et al. 2019, Cancer Res, doi:10.1158/0008-5472.CAN-19-0349](https://doi.org/10.1158/0008-5472.CAN-19-0349)
- **Xeva's remote dataset index is dead.** `downloadXevaSet()` points at https://www.pmgenomics.ca/bhklab/sites/default/files/downloads/XevaSets/XevaSet.csv, which returned HTTP 404 when checked on 2026-12-05 (verified by curl in this session). — [Xeva R/downloadXevaSet.R](https://github.com/bhklab/Xeva/blob/master/R/downloadXevaSet.R)
- **RP:CB on OSF.** Data, code and protocols for each replication are in the [OSF RP:CB collection](https://osf.io/collections/rpcb/), with meta-analysis outcomes at [osf.io/e5nvr](https://osf.io/e5nvr/). Replications with in vivo tumour or survival endpoints include:
  - MLL leukaemia survival: [doi:10.7554/eLife.25306](https://doi.org/10.7554/eLife.25306)
  - PREX2 tumour-free survival: [doi:10.7554/eLife.21634](https://doi.org/10.7554/eLife.21634)
  - CD47 tumour weight: [doi:10.7554/eLife.18173](https://doi.org/10.7554/eLife.18173)
  - Cimetidine xenograft volumes: [doi:10.7554/eLife.17044](https://doi.org/10.7554/eLife.17044)
  - JQ1 survival and bioluminescence: [doi:10.7554/eLife.21253](https://doi.org/10.7554/eLife.21253)
  - Tumour-penetrating peptide: [doi:10.7554/eLife.17584](https://doi.org/10.7554/eLife.17584)
  - Melanoma exosomes / metastasis: [doi:10.7554/eLife.39944](https://doi.org/10.7554/eLife.39944)
  - miR-34a prostate metastasis: [doi:10.7554/eLife.43511](https://doi.org/10.7554/eLife.43511)
  - Caveolin-1: [doi:10.7554/eLife.45120](https://doi.org/10.7554/eLife.45120)
  - Microbiota / inflammation: [doi:10.7554/eLife.34364](https://doi.org/10.7554/eLife.34364)
  - (List from a Europe PMC search of eLife "Replication Study" papers mentioning mice, xenograft, survival or tumour growth.)
- **CAUSEweb "Tumor Growth" teaching dataset.** n = 37 mice, baseline volumes 40–60 mm³. Arms: control (8), drug (10), radiation (10), drug + radiation (9). Measured "typically on workdays, for up to four weeks"; 574 observations. "the number of repeated measurements is variable because some animals had to be euthanized". Intended for linear mixed models. Formats: R, SAS, Stata, SPSS, Excel. The page attributes the source to Varna et al. 2014 (J Anal Oncol). — [CAUSEweb TSHS](https://causeweb.org/tshs/?p=975)
- **R `survival::rats`.** "Three rats were chosen from each of 100 litters, one of which was treated with a drug, and then all followed for tumor incidence". Variables: litter, rx, time, status, sex. Data from Mantel et al. — [survival package man/rats.Rd](https://github.com/therneau/survival/blob/master/man/rats.Rd)
- **Other `survival` package sets.** Human trials, useful for KM, log-rank and Cox unit tests:
  - `veteran`: VA lung cancer randomised trial;
  - `lung`: NCCTG advanced lung cancer;
  - `ovarian`: 26 patients, two arms;
  - `colon`: adjuvant levamisole/5-FU with recurrence and death records.
  - Source: [survival package man/ pages](https://github.com/therneau/survival/tree/master/man)
- **TCGA Pan-Cancer Clinical Data Resource (TCGA-CDR).** Over 11,000 tumours, 33 cancer types, "four major clinical outcome endpoints", with "endpoint usage recommendations for each cancer type". — [Liu et al. 2018, Cell, doi:10.1016/j.cell.2018.02.052](https://doi.org/10.1016/j.cell.2018.02.052)
- **PPTP/C Zenodo (2024).** "Preclinical Pediatric In Vivo Testing Data Summaries": an xlsx of summaries plus a statistical methods docx. Columns include KM median EFS, EFS T−C, T/C, p-values, V0, minRTV, objective response counts and weight loss. These are group-level summaries, not per-mouse curves. — [Zenodo doi:10.5281/zenodo.13871579](https://doi.org/10.5281/zenodo.13871579)
- **AstraZeneca/Fuel3D caliper study.** The Dryad archive is a 3.29 GB `Scans.7z` of 3D scans. The paper analyses 2,500 caliper measurements from 1,600 mice, but the Dryad page does not show whether per-mouse caliper tables are included. — [Dryad doi:10.5061/dryad.hqbzkh1bb](https://doi.org/10.5061/dryad.hqbzkh1bb); [paper doi:10.1371/journal.pone.0216690](https://doi.org/10.1371/journal.pone.0216690)
- **Interventions Testing Program lifespan data.** The Mouse Phenome Database hosts ITP projects (e.g. ITP2020, MPD:1222) with lifespan files and survival analyses per compound. Search snippets indicate MPD stores individual-animal data, but I did not confirm a per-mouse download. — [MPD ITP centre page](https://phenome.jax.org/centers/ITP); [ITP2020 project](https://phenome.jax.org/projects/ITP2020)
- **PDXNet portal.** Hosts tumour volume data organised by study, with automatically computed RECIST categories per arm. It also offers a PDX Volumetric Analyzer for importing custom volume data. — [PDXNet PVA](https://www.pdxnetwork.org/pva) (via search snippet)
- **Mendeley xenograft response dataset.** 1,173 xenograft cases extracted from 159 publications, at the summary-response level rather than per-mouse curves. — [Mendeley Data dxpsghw7b4](https://data.mendeley.com/datasets/dxpsghw7b4/1) (via search snippet)

### Inferences
- **Concrete benchmark task ideas:**
  1. **PDXE (Xeva `brca`):** recompute mRECIST per model–drug and the best-average-response waterfall. Check against Xeva's stored sensitivity values.
  2. **CAUSEweb tumour growth:** fit an LMM on log volume with drug × radiation × time. The trap: last-day t-test vs LMM under euthanasia dropout.
  3. **`survival::rats`:** compare naive Cox vs Cox with litter frailty or strata. The trap: ignoring clustering.
  4. **RP:CB replications:** reproduce each Replication Study's pre-registered test from the OSF raw data (e.g. the cimetidine volumes or the I-BET151 survival) and the reported effect size and meta-analysis.
  5. **ITP lifespan:** KM, log-rank and Cox by sex and site, matching the published survival analyses.
  6. **PPTP SOP:** given simulated per-mouse volumes, apply the PPTP event definition (4× V0 with log-linear interpolation), Gehan-Wilcoxon and response scoring.
- **Planted-error variants of these datasets would test the guard-rails above:**
  - duplicate tumours per mouse;
  - control normalised to 100;
  - unequal dropout before the analysis day;
  - censoring of humane-endpoint deaths.

### Gaps
- I could not verify the exact supplementary file name or content of Gao 2015's raw PCT data (Nature Medicine supplement, paywalled), nor a currently working full-PDXE download (the Xeva index URL is 404).
- I could not enumerate which RP:CB OSF projects contain per-animal CSVs (OSF not reachable from this session).
- The Dryad "tumour growth" search found no clearly per-mouse xenograft growth-curve dataset tied to a high-profile paper. Figshare and Zenodo were not systematically searched; journal source-data files (e.g. Nature "Source Data" for figures) are a likely further source but were not surveyed.
