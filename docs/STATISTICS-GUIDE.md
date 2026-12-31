# Choosing the statistics for each experiment

Notes for a biologist, and for the BioAnalyst agent, on which statistics fit which experiment, what goes wrong most
often, and what BioAnalyst does today. Every source in the reference list at the end was checked (authors, year,
journal, DOI) before it was cited here.

The same guide is stored as data in `benchanalyst/stats_guide.py`. The agent reads it with the `stats_advice` tool
before it chooses a test, for example `stats_advice(assay="qpcr", design="paired", n_per_group=4)`.

Contents

1. General principles
2. Decision table
3. Experiment types: flow cytometry, scRNA-seq, bulk RNA-seq, proteomics, ELISA, multiplex bead assays, plate reader,
   dose-response, qPCR, western blot, DNA gel, IF/IHC images, 3-D image stacks, calcium imaging, survival, tumour
   growth
4. Signs of wrong or invented numbers
5. References

---

## 1. General principles

### 1.1 The unit of replication

The unit of replication (the "n") is the smallest unit that was independently assigned to a treatment, or that is an
independent sample of the population you want to talk about: an animal, a donor, an independently prepared culture,
a separate transfection or plating on a separate day. Cells, events, wells, fields of view, ROIs, tiles and technical
repeats inside that unit are measurements, not replicates.

Treating measurements as replicates is pseudoreplication [Hurlbert 1984; Lazic 2010]. It makes p-values and error
bars far too small. In a survey of animal studies where treatment was given to parents and outcomes measured in
offspring, only 22% used the right unit and 46% pseudoreplicated [Lazic 2018]. Simulations of nested data show false
positive rates up to 0.80 when cells are treated as independent [Aarts 2014]; the inflation does not go away by
adding animals when many cells per animal are analysed as independent [Eisner 2021].

What to do:

- Average to the unit (one value per animal or donor) and test those values. This is simple and valid; it loses some
  power when the number of measurements differs a lot between units.
- Or fit a mixed (multilevel) model with a random effect for the unit [Aarts 2014; Aarts 2015; Yu 2022;
  Galbraith 2010]. This uses every measurement and gives correct error rates. With few units, use small-sample
  degrees of freedom: Kenward-Roger [Kenward 1997] or Satterthwaite [Satterthwaite 1946], as R's lmerTest computes
  them [Kuznetsova 2017]. BioAnalyst uses Satterthwaite's by default and Kenward-Roger's on request
  (`df_method='kenward_roger'`, which also adjusts (usually widens) the standard errors; section 3.16).
- Show both levels in the figure: individual cells (or wells) in light colour and one point per unit on top
  (SuperPlots) [Lord 2020].

### 1.2 Biological and technical replicates

Technical replicates (wells of one sample, repeated injections, lanes of one lysate) measure how precise the
assay is. Average them first; they never enter a test as separate values. Biological replicates are what the
conclusion generalises over. State both in the methods ("n = 5 mice per group, each measured in triplicate wells").

### 1.3 Sample size and power

Small studies have low power, and a significant result from a low-power study is more likely to be a false positive
and to overestimate the effect. The median power of neuroscience studies was estimated at 21% [Button 2013]. Decide
n before the experiment from the smallest effect that matters and the expected variability, and report how n was
chosen [Percie du Sert 2020; Festing 2002]. With n = 3 per group, only very large effects can be detected, normality
cannot be checked, and a rank test cannot reach p < 0.05 at all (see 1.5).

### 1.4 Paired, blocked and independent designs

If each subject (donor, animal, culture, experiment day) gives a value under every condition, the design is paired or
blocked. Use the paired test, or a model with the subject as a block or random effect. It removes the between-subject
variation and usually gains a lot of power. Analysing paired data as independent groups is a common, avoidable loss.
The reverse (pairing values that are not paired) is wrong too.

Repeated measures over time on the same animal (tumour volume, body weight) are not independent: use a mixed model on
all time points, or one summary per animal (growth rate, area under the curve, time to threshold), not a t-test at
each day.

### 1.5 Parametric and rank-based tests

- Two independent groups: Welch's t-test by default. It keeps the error rate when variances differ and loses little
  when they are equal; choosing between Student's and Welch's test by a preliminary variance test is not
  recommended [Delacre 2017; Ruxton 2006].
- Testing normality first and then picking the test changes the error rates of the second test [Rochon 2012]. With
  small n, normality tests have little power anyway. Decide the test from the type of data and the design, before
  seeing the results; use a transformation (1.6) when the scale calls for it.
- Rank tests (Mann-Whitney, Wilcoxon signed-rank, Kruskal-Wallis with Dunn's comparisons [Dunn 1964]) are useful when
  a few extreme values or an ordinal scale make means misleading. The Mann-Whitney test compares whole
  distributions (whether one group tends to have larger values), not medians, unless the two distributions have the
  same shape [Fay 2010].
- Rank tests have a floor at small n. With no ties, the smallest possible two-sided p of a Mann-Whitney test is
  2 / C(n1 + n2, n1): 0.10 for 3 vs 3, 0.029 for 4 vs 4. The Wilcoxon signed-rank test with n pairs has a floor of
  2 / 2^n: 0.25 for 3 pairs, 0.0625 for 5 pairs. A rank test on 3 vs 3 can never be significant.
- Permutation tests give exact p-values without a normality assumption and work well for small two-group
  comparisons [Ernst 2004].
- When a parametric test and its rank or permutation counterpart disagree about significance, the result depends on
  the assumptions; report both and do not lean on either.

### 1.6 Transformations: ratios, percentages, counts, concentrations

- Ratios, fold changes and most concentrations are multiplicative: analyse them on the log scale. A doubling and a
  halving are then the same distance from 1, and the variance is usually more even [Keene 1995]. Report the result
  as a ratio with a CI (back-transformed difference of logs).
- Percentages and fractions that come from counts (% positive cells, % of parent gate): near 0% or 100% the variance
  shrinks and the normal approximation fails. Use a logit transform, or a binomial / quasi-binomial model of the
  counts [Warton 2011]. The arcsine square root transform is common (propeller uses it for cell-type proportions
  [Phipson 2022]) but is harder to interpret.
- Counts (spots per cell, colonies, events): model them with a Poisson or negative-binomial GLM rather than testing
  log(count + 1) [O'Hara 2010].
- qPCR: test ΔCq (already a log2 scale), not 2^-ΔΔCq (section 3.9).

### 1.7 Multiple comparisons

Every extra test is another chance of a false positive. Decide what the family of tests is (the comparisons behind
one conclusion) and adjust within it [Bender 2001]:

- Family-wise error rate (FWER): the chance of any false positive. Holm's method [Holm 1979] is uniformly more
  powerful than Bonferroni and valid under any dependence. Use it for a handful of planned comparisons. Tukey's HSD
  (all pairs after ANOVA) and Dunnett (each group against one control) are FWER procedures for group means.
- False discovery rate (FDR): the expected share of false positives among the hits. Benjamini-Hochberg
  [Benjamini 1995] is standard for screens and omics (thousands of genes or proteins, many analytes, many cell types).
- Do not compare "significant in A, not significant in B": test the difference (the interaction) directly
  [Nieuwenhuis 2011].
- Testing several outcomes, subsets, transformations or tests and reporting the one that worked inflates false
  positives even without intent ("forking paths") [Simmons 2011; Gelman 2014]. Fix the analysis in advance, or
  report every analysis that was run.

### 1.8 Effect sizes and confidence intervals

Report the size of the effect (difference of means, ratio, hazard ratio, log2 fold change) with its 95% CI, not only a
p-value [Nakagawa 2007; Wasserstein 2016]. A p-value does not measure the size or importance of an effect. A
non-significant result is not evidence of no difference, especially with small n [Altman 1995]; to claim
"no difference", test equivalence against a margin chosen in advance [Lakens 2017].

### 1.9 SD, SEM and CI

SD describes the spread of the data; SEM (SD / sqrt(n)) describes the precision of the mean; a 95% CI is the
inferential interval to show when comparing groups [Cumming 2007; Altman 2005]. Say which one every error bar is,
and give n. Do not show SEM to make the data look less variable. With n < 10, show the individual points.

### 1.10 Outliers and exclusions

- Write the exclusion rules before the experiment (technical failure, a predefined QC threshold, a humane endpoint)
  and report every excluded sample with the reason [Percie du Sert 2020].
- Flag candidates with robust rules: median +- 3 MAD rather than mean +- 3 SD, because the mean and SD are pulled by
  the outlier itself [Leys 2013]; ROUT for curve fits [Motulsky 2006].
- A flagged value is a candidate, not a deletion. Remove it only for a documented reason, and show the result with
  and without it. Excluding samples after seeing a test result is a forking path (1.7).

### 1.11 Show the data

Bar charts of means hide the distribution; many different data sets give the same bar [Weissgerber 2015]. Plot
individual points (dot plots, box plots with points), and for nested data use SuperPlots [Lord 2020].

### 1.12 Reporting checklists

ARRIVE 2.0 for animal studies (the "Essential 10": design, sample size, inclusion and exclusion criteria,
randomisation, blinding, outcome measures, statistical methods, animals, procedures, results)
[Percie du Sert 2020]; MDAR for life-science papers in general [Macleod 2021]; MIQE and MIQE 2.0 for qPCR
[Bustin 2009; Bustin 2025]; MIFlowCyt for flow cytometry [Lee 2008]. Common reviewer-level mistakes are listed in
[Makin 2019].

### 1.13 Values below the detection limit

Values below a limit of detection or quantification are censored, not missing at random. Replacing them by LLOQ/2 or
another constant invents data and can create or hide differences [Helsel 2006; Lubin 2004]. Dropping them biases the
group mean upward. Report how many values in each group are below the limit; compare groups with a rank test (which
treats them as tied at the bottom) or a censored-data model (Tobit), and say so. In BioAnalyst, `compare_groups`
does this with `censored`: `rank` (the default when any value is censored), `tobit`, `half_lloq` (only with the
sensitivity results at 0 and at the LLOQ it stores next to the main one) or `exclude` (flagged as
`stats.censored_excluded`).

`censored='tobit'` (designs `two_group` and `multi_group`, also in `multiplex_compare_groups`) fits a censored normal
regression [Tobin 1958]: a value below the LLOQ enters as "at or below its LLOQ", one above the ULOQ as "at or above
its ULOQ" (dilution applied), on the log scale with `transform='log'`. The p-value is the likelihood-ratio test of
the groups read against an F distribution, and the differences (ratios on the log scale) get Wald 95% CIs with a t
quantile; with nothing censored both are exactly the ANOVA F-test and the t intervals. The large-sample chi-square p
that R prints is stored too (stats/<name>/censored/p_chisq), and so is the rank-based result
(stats/<name>/sensitivity/rank_p). A group with every value censored has no estimate and is refused; fewer than 6
measured values in a group, or more than half of a group censored, raises `stats.tobit_small_n`.

Checked against a reference: the fit reproduces R's AER::tobit on the Affairs data to every printed decimal
(coefficients, standard errors and log(scale), left-censored and left- and right-censored; AER's saved test output for
Kleiber and Zeileis, Applied Econometrics with R, 2008). In a simulation (two normal groups, 0-50% of values below a
common LLOQ, 4-40 per group, 3000 data sets per setting; `eval/stats_validation/tobit_sim.py`):
- the chi-square p rejected a true null in 5-11% of data sets (11% with 4 per group and nothing censored), and the z
  intervals covered the true difference 85-95% of the time;
- the F reference rejected 4.0-5.9% from 8 per group on, and 2-6% with 4-6 per group (conservative when half the
  values are censored); the t intervals covered 94-98%.
With 70% censored the F reference is conservative below 15 per group (0.5-2.7%) and near 5% from 15 on (results in
`eval/stats_validation/tobit_sim.json`).

For paired and repeated designs (`design='paired'` or `'repeated'` with `subject_field`), `censored='tobit'` fits the
same model with a random intercept per subject (`stats_tobit_re.py`), integrating the subject effect out by adaptive
Gauss-Hermite quadrature (the points are doubled until the log-likelihood is stable). The p-value is the
likelihood-ratio test read against F on q and m - q df, m = observations minus subjects; with nothing censored and
complete data this is exactly the paired t-test (or the repeated-measures ANOVA F), and the Wald intervals are exactly
the paired t intervals. The between-subject SD is stored (stats/<name>/censored/sigma_subject); when it is estimated
as zero the model is the independent Tobit model and `stats.tobit_no_subject_variance` says so. Paired designs also
store the Wilcoxon result with censored values tied at the bottom (stats/<name>/sensitivity/rank_p). Checked against
R's censReg panel model (its saved test output, 15 subjects x 4 times, left-censored and left- and right-censored,
8-point quadrature as censReg uses): coefficients, log SDs and log-likelihood to every saved digit, standard errors
to 4 significant digits. In a simulation (2 or 3 conditions per subject, 4-20 subjects, 30% or 50% of values below a
common LLOQ, subject SD 1 or 2, 250 data sets per setting; `eval/stats_validation/tobit_re_sim.py`, results in
`eval/stats_validation/tobit_re_sim.json`): the F reference rejected a true null in 2.0-6.4% of data sets (6.4% at 4
subjects; conservative, 2-4%, with 50% censored from 10 subjects on), the chi-square p in 3.6-13.5%; the t intervals
covered 92.7-98.0%, the z intervals 81.5-95.6%. With 4 subjects and half the values censored, a third of the data
sets had a condition with no measured value, which the model refuses. Not supported: random slopes, crossed random
effects, and a subject measured several times in one condition of a paired design.

---

## 2. Decision table

The test follows from the design, decided before the data are seen. "BioAnalyst" names the call that does it.

| Question | Data per unit | Test | BioAnalyst |
| --- | --- | --- | --- |
| Two independent groups | one continuous value | Welch's t-test; difference with 95% CI, Hedges g | `compare_groups` design `two_group` |
| Two groups, skewed / ordinal / outlier-prone, n >= 4 per group | one value | Mann-Whitney U, Hodges-Lehmann shift | `two_group_rank` |
| Same subjects under two conditions | one value per condition | paired t-test on the differences; d_z | `paired` (with `subject_field`) |
| Paired, skewed differences, >= 6 pairs | one value per condition | Wilcoxon signed-rank | `paired_rank` |
| Three or more independent groups | one value | one-way ANOVA, then Tukey (all pairs); Dunnett for each group vs one control (not built in) | `multi_group` |
| Three or more groups, skewed | one value | Kruskal-Wallis, then Dunn with Holm | `multi_group_rank` |
| Repeated measures, or several measurements per subject | many values | linear mixed model, random intercept per subject | `repeated` |
| Two factors (genotype x treatment) | one value | two-way ANOVA or linear model with the interaction; test the interaction, not two separate tests | not built in: a linear model (custom step, reviewed) |
| Ratio, fold change, concentration | one value | any of the above on log values | log the value first (custom step), or use the assay's log-scale result |
| Percentage from counts | counts | logit, or binomial GLM | not built in (see gaps) |
| Counts | counts | Poisson / negative-binomial GLM | not built in, except omics |
| Time to event | time + event | Kaplan-Meier, log-rank, Cox with PH check | `survival_km`, `survival_cox` |
| Growth over time | repeated volumes | mixed model on log volume; per-animal growth rate | `tumour_mixed_model`, `tumour_growth` |
| Thousands of features (genes, proteins) | counts / intensities | edgeR QL, limma-voom, DESeq2; limma for proteins; BH FDR | `bulk_de`, `prot_de`, `scrna_pseudobulk_de` |
| Concentration-response | response per dose | 4PL (5PL if asymmetric); IC50 / EC50 with CI | `plate_dose_response`, `ihc_dose_response` |
| Several tests in one claim | p-values | Holm (few, planned) or BH (screens) | the statistics audit adds Holm and BH |

Rules of thumb for n per group (biological replicates):

- n < 3: no test. Show the values, call it preliminary. BioAnalyst blocks the test.
- n = 3-5: tests are possible but weak. Report effect sizes with CIs; do not claim "no difference"; rank tests
  cannot reach p < 0.05 at 3 vs 3.
- Omics: 2 per group is the minimum the models run with; at least 6 per group is recommended for bulk RNA-seq, more
  to find small fold changes [Schurch 2016].

---

## 3. Experiment types

Each section: the unit of replication, the recommended tests, common mistakes, what BioAnalyst does today, and gaps.

### 3.1 Flow cytometry

Unit: the biological sample (donor, animal, independently treated culture or tube). Events are measurements; a gate
with 50,000 events is still one value.

Tests:
- Population frequencies (% of parent, % of live) per sample: Welch / ANOVA, or paired by donor when the same donor
  gives several conditions (stimulated vs unstimulated). Frequencies near 0% or 100% on the logit scale (1.6).
- MFI: log-normal; compare log MFI (a ratio between groups).
- Several populations tested: adjust across populations (BH), or name the one primary population in advance.
- Rare populations: the precision of a frequency depends on the number of events in the gate; report the event
  count, and treat a frequency from a handful of events with care [Roederer 2008].

Common mistakes: n = events; gates moved per group after seeing the result; MFI tested on the raw scale; many
populations tested without correction; compensation or gating differences between batches confounded with groups
[Cossarizza 2019].

BioAnalyst today: gates and transforms are recorded and replayed; `flow_metric` stores one value per sample;
`compare_groups` tests per-sample values (Welch, ANOVA + Tukey, paired, mixed model, and rank-based designs).

`compare_groups` takes `transform` = `logit` for frequencies (fractions or percentages, detected from the values) and
`log` for MFI; effects come back as odds ratios or ratios with CIs.

Gaps: correction across many populations relies on the session statistics audit; MIFlowCyt items are not checked.

### 3.2 Single-cell RNA-seq

Unit: the sample (donor, animal). Cells are measurements. Methods that treat cells as replicates give many false
discoveries; methods that aggregate per sample (pseudobulk) or model the sample as a random effect do not
[Squair 2021; Zimmerman 2021; Crowell 2020; Heumos 2023].

Tests:
- Condition effects within a cell type: pseudobulk (sum counts per sample and cell type) with edgeR, DESeq2 or limma
  [Crowell 2020; Squair 2021]; BH across genes.
- Cell-type composition: per-sample proportions with propeller (logit or arcsine-sqrt, moderated tests)
  [Phipson 2022]; BH across cell types.
- Marker genes between clusters: per-cell tests rank genes for naming clusters. The clusters were found in the same
  data, so these p-values are not evidence of a difference between conditions.

Common mistakes: Wilcoxon on cells between conditions; one sample per condition (no test is possible); pooling
donors before sequencing without hashing; confounding sample with batch.

BioAnalyst today: `scrna_pseudobulk_de` (pseudobulk, limma-trend moderated t by default, NB GLM or Welch on request;
>= 2 samples per group, else a block finding and no p-values); `scrna_composition` (Welch on arcsine-sqrt
proportions, BH across cell types); markers for annotation only.

Gaps: two-group contrasts only in the pseudobulk tool (no covariates or pairing); with 2 samples per group power is
very low, which the report should say.

### 3.3 Bulk RNA-seq

Unit: the biological sample (animal, donor, independent culture). Lanes or technical re-sequencing of one library
are summed.

Tests:
- Count models with shared variance information across genes: edgeR quasi-likelihood F-test [Robinson 2010;
  Lund 2012; Chen 2016], limma-voom [Law 2014; Ritchie 2015; Smyth 2004], DESeq2 [Love 2014]. BH FDR.
- Pairs, donors and batches go into the design (block or covariate), not around it [Leek 2010].
- Replicates: at least 6 per group recommended; 3 per group finds mainly large fold changes [Schurch 2016].
- Large population studies (dozens of samples per group): check FDR control, for example by permuting labels;
  permutation analyses found inflated FDR for some parametric methods there, which is debated [Li 2022].

Common mistakes: TPM / FPKM tested as if they were counts; t-tests per gene; batch confounded with condition;
reporting raw p-values; fold-change cut-offs without an FDR.

BioAnalyst today: `bulk_de` uses edgeR QL with <= 4 samples per group, otherwise limma-voom; DESeq2-style NB GLM on
request; TMM or median-of-ratios normalisation; filterByExpr; BH; log2 FC with 95% CI; a confounded design is refused.

Gaps: none major for standard designs; FDR checks by permutation are not automated.

### 3.4 Proteomics (DIA / LFQ / TMT)

Unit: the biological sample. Technical injections are averaged.

Tests:
- log2 intensities, moderated t (limma) and BH [Kammers 2015; Smyth 2004].
- Normalisation: do not normalise twice (MaxLFQ values [Cox 2014] and DIA-NN output [Demichev 2020] are already
  normalised by the engine); the choice of method matters [Valikangas 2018].
- Missing values: low-abundance proteins go missing more often (missing not at random). Imputation methods suit
  different kinds of missingness, and the choice changes the hits [Lazar 2016]. Test on observed values by default;
  if you impute (e.g. Perseus down-shifted normal [Tyanova 2016]), check which hits depend on imputed values.
- TMT: compare within a plex against a reference channel.

Common mistakes: imputing then treating imputed values as measured; filtering with group knowledge in a way that
favours hits; t-tests without moderation at n = 3.

BioAnalyst today: `prot_de` (limma-trend, BH, log2 FC with CI); missingness against intensity (`prot_missingness`);
imputation only on request, with DE re-run without it and imputation-dependent hits flagged.

Gaps: no model that uses the missing-value pattern itself (presence/absence information is not tested).

### 3.5 ELISA

Unit: the biological sample (serum of one animal). Duplicate or triplicate wells are technical; use their mean.

Tests:
- Standard curve: weighted 4PL; 5PL when the curve is clearly asymmetric [Findlay 2007; Gottschalk 2005]. Report
  the quantifiable range (LLOQ-ULOQ from back-calculated recovery and CV) [ICH M10].
- Group comparison on log concentration (Welch / ANOVA / paired), since concentrations are multiplicative.
- Samples below LLOQ or above ULOQ: never extrapolate; never substitute LLOQ/2; count them per group, and use a rank
  test or a censored model when there are many (1.13).

Common mistakes: extrapolating beyond the standards; linear fits on sigmoid curves; wells as replicates; dropping
<LLOQ samples silently.

BioAnalyst today: `elisa_analyze` fits a 4PL, reports <LLOQ / >ULOQ as text, never as a number; `compare_groups`
tests per-sample concentrations (`transform` log10 for the log scale, ratios with CIs back) and handles <LLOQ / >ULOQ
samples with `censored` (rank, Tobit, half_lloq or exclude; 1.13); how many were censored per group is stored under
stats/<name>/censored/.

Gaps: the Tobit model (`censored='tobit'`, 1.13; independent groups, or paired and repeated designs with a random
intercept per subject) assumes normal (log-normal with a log transform) values below the LLOQ, which the data cannot
check; it has no random slopes.

### 3.6 Multiplex bead assays (Luminex, MSD, LEGENDplex)

Unit: the biological sample; per analyte as for ELISA.

Tests:
- Per analyte on log concentration; adjust across analytes (BH), or name the primary analytes in advance.
- Plate differences: include plate as a block or use a mixed model. Analysing MFI with a mixed model that adjusts
  for assay-to-assay variation gave similar differences to concentrations, and the authors argue MFI is generally
  the better choice [Breen 2015].
- Many values out of range for an analyte: report that analyte descriptively.

Common mistakes: 20-40 analytes tested at 0.05 without correction; extrapolated concentrations; low bead counts
ignored.

BioAnalyst today: `multiplex_analyze` (4PL / 5PL by an F-test, quantifiable range, bead-count, hook and blank checks);
`multiplex_compare_groups` runs `compare_groups` per analyte (any design, `transform`, out-of-range values ranked by
default or modelled with `censored='tobit'`) and adjusts the p-values across the analytes tested (BH by default, Holm option), stored as p_adj; the
statistics audit treats them as a corrected family.

Gaps: no plate block or random effect when samples span plates.

### 3.7 Plate reader (absorbance, fluorescence, luminescence)

Unit: the independent experiment (a separate plating, transfection or day). Wells on one plate are technical
replicates, even across many wells.

Tests:
- Per-experiment summary (blank-subtracted, normalised to vehicle) then paired or blocked analysis across
  experiments (experiment = block), on the log scale for fold changes and reporter ratios.
- Assay quality: Z' from positive and negative controls (>= 0.5 excellent) [Zhang 1999]; robust statistics and
  replicates for screens [Malo 2006].
- Outlier wells: ROUT proposes candidates [Motulsky 2006]; exclusion needs a documented reason.

Common mistakes: n = wells; normalising each plate to its own control and then testing against exactly 100% (the
control has no variance left); edge effects confounded with treatment.

BioAnalyst today: `plate_qc` (Z', CV, saturation, edge effect), `plate_reporter`, `plate_protein_quant` (standard
curves, LLOQ/ULOQ, no extrapolation), `plate_kinetic`; outlier wells only proposed.

Gaps: no built-in comparison of experiments as blocks; use `compare_groups` with design `paired` and the experiment
as subject.

### 3.8 Dose-response

Unit: the independent experiment (curve), not the well or the dose.

Tests:
- 4PL fit on log concentration; IC50 / EC50 with a CI, estimated on the log scale [Ritz 2015].
- Relative IC50 (curve midpoint) versus absolute IC50 (the dose giving 50% of control): they differ when the curve
  does not span 0-100%; the absolute value needs stable controls, and an IC50 needs doses beyond both bend points
  [Sebaugh 2011].
- Comparing compounds or conditions: compare log IC50 from independent experiments (paired by experiment), or a
  shared-parameter fit with an F-test within one experiment (which reflects only within-plate noise).
- An IC50 outside the tested range is reported as "> top dose", not extrapolated.

Common mistakes: IC50 from a curve with no plateau; comparing IC50s by overlapping CIs from a single plate;
averaging IC50s on the linear scale.

BioAnalyst today: `plate_dose_response` (4PL per compound, relative and absolute IC50, 95% CI, Hill slope, AUC,
constraints and shared fits; out-of-range IC50 as text; no-plateau flag); `ihc_dose_response` for imaging readouts.

Gaps: no built-in test of IC50 differences across independent experiments; store each experiment's log IC50 and use
`compare_groups`.

### 3.9 qPCR

Unit: the biological sample (animal, donor, independent culture). Technical wells are averaged.

Tests:
- Statistics on ΔCq (Cq target - Cq reference, efficiency-scaled), which is a log2 scale; report fold change
  2^-ΔΔCq with a CI back-transformed from the ΔCq difference [Livak 2001; Yuan 2006; Hellemans 2007].
- Efficiencies outside 90-110%: use the efficiency-corrected model [Pfaffl 2001].
- Reference genes: validate stability in this experiment (geNorm, NormFinder) and use the geometric mean of several
  stable genes; geNorm's pairwise variation says how many [Vandesompele 2002; Andersen 2004].
- Paired designs (same donor treated and untreated): paired test on ΔCq.
- Report the MIQE items [Bustin 2009; Bustin 2025; Taylor 2019].

Common mistakes: t-tests on 2^-ΔΔCq (skewed, and the control group is fixed at 1); wells as replicates; one
unvalidated reference gene that changes with treatment; NTC amplification ignored.

BioAnalyst today: `qpcr_relative_expression` (Livak, Pfaffl or qbase, efficiency-scaled ΔCq with error propagation,
group test on ΔCq via the shared statistics, unstable-reference warning), `qpcr_reference_stability` (geNorm,
NormFinder), melt-curve, NTC and standard-curve checks.

Gaps: the qPCR tool's own group test is unpaired; for paired designs call `compare_groups` with design `paired` on
`qpcr/<target>/{sample}/dct`.

### 3.10 Western blot

Unit: the biological sample (an independent lysate from a separate animal or culture). Re-running the same lysate on
another blot is technical.

Tests:
- Work inside the linear range of signal against load [Taylor 2013; Pillai-Kastoori 2020].
- Normalise to total protein or a validated loading control [Aldridge 2008].
- Combine blots carefully: normalising each blot to a fixed control lane sets the control to 1 with no variance and
  raises the CV; normalising by the sum or by alignment across replicates behaves better [Degasperi 2014].
- Test log ratios (target / loading, relative to control); with the control fixed at 1 use a one-sample test of the
  log ratio against 0, or a mixed model with blot as a random effect.

Common mistakes: saturated bands; housekeeping proteins that change with treatment; n = lanes; testing ratios to a
control fixed at 1 with a two-sample t-test.

BioAnalyst today: `wb_quantify` (background, saturation block), `wb_linear_range`, `wb_total_protein`,
`wb_normalize` (relative to control lanes), `wb_summarize` (lanes of one sample on one blot averaged, then per sample
across blots). With `replicate=` (a condition field such as `subject`, or a lane/label-to-replicate map) the lanes and
blots of one biological replicate are averaged first and n counts biological replicates (`wb/bio/<replicate>/...`);
`wb.blots_as_replicates` warns when blots of one sample (by the conditions) or lanes with the same sample label in a
group test are counted as replicates.

Gaps: no log-ratio one-sample or mixed-model test is built in.

### 3.11 DNA gel

Unit: the animal or sample for genotypes; for band intensities, the independent sample.

Tests:
- Band sizes from the ladder fit (log size against migration); report the ladder used.
- Genotype counts against Mendelian expectations: chi-square goodness of fit when every expected count is at least
  5 [Cochran 1954], otherwise an exact multinomial / binomial test (small litters). Report each genotype's proportion
  with a CI (Wilson for one proportion [Wilson 1927]; Goodman's simultaneous intervals for all at once
  [Goodman 1965]). A non-significant test with few pups does not show the ratio is Mendelian.
- Band intensities from 8-bit or JPEG images are semi-quantitative; quantitative comparisons need 16-bit images
  within the linear range.

Common mistakes: calling genotypes from an assumed ladder; spliced or duplicated lanes [Rossner 2004; Bik 2016].

BioAnalyst today: `gel_detect_lanes`, `gel_detect_bands`, `gel_ladder` (sourced ladders; unnamed ladders flagged),
`gel_genotype`, `gel_digest`; 8-bit images flagged as non-quantitative. `ratio_test` compares counts with expected
ratios (chi-square or exact multinomial, Wilson and Goodman CIs, adjusted residuals); counts come from stored
results, a table column or the stored genotype calls, never typed.

Gaps: none major for genotype ratios; band intensities from gels are not tested.

### 3.12 IF / IHC image quantification

Unit: the animal or donor. Cells are nested in fields, fields in sections, sections in animals.

Tests:
- One value per animal (mean over its fields, or pooled counts / pooled area for densities), then the group test;
  or a mixed model with animal (and section) as random effects [Aarts 2014; Galbraith 2010; Eisner 2021].
- Densities: unbiased counting frame so objects on the border are not over-counted [Gundersen 1977].
- Colocalisation: compute per cell or per field, then aggregate to the animal; use thresholded measures carefully
  [Dunn 2011].
- Fields chosen at random or systematically, and acquisition and analysis blinded [Lee 2018; Senft 2023].
- Plot with SuperPlots [Lord 2020].

Common mistakes: n = cells or fields; "representative" fields chosen by eye; thresholds set per group; saturated
pixels.

BioAnalyst today: `ihc_summarize` gives one value per sample and pools tiles per animal with `group_by`;
counting-frame densities; per-image QC (focus, saturation, illumination); `compare_groups` on per-animal values.

Gaps: no cell-level mixed model; `compare_groups` needs the per-animal values (pool first).

### 3.13 3-D image stacks

Unit: the animal (or the independent sample); objects are nested in stacks, stacks in animals.

Tests: as for 2-D images, with 3-D counting rules: objects cut by the stack's faces counted with an unbiased brick /
disector rule [Sterio 1984; Gundersen 1977]; volumes in physical units with anisotropic voxels.

Common mistakes: counting objects cut by the stack border; voxel volumes without the z step; objects as replicates.

BioAnalyst today: `ihc3d_segment`, `ihc3d_measure`, `ihc3d_count_spots`, `ihc3d_summarize`; counting-frame density;
border objects counted separately.

Gaps: as for 2-D images.

### 3.14 Calcium imaging

Unit: the animal (in vivo), or the slice / culture prepared independently. ROIs are nested in fields of view and
sessions.

Tests:
- Per-ROI responder tests (e.g. Wilcoxon over trials, FDR across ROIs) describe cells; they do not compare groups.
- Group effects: one summary per animal (event rate, fraction of responders, amplitude), or a mixed model with animal
  and session as random effects [Yu 2022; Aarts 2014].
- Fractions of responders are proportions (logit or binomial model, 1.6).

Common mistakes: n = ROIs; pooling ROIs from all animals into one distribution and testing with Kolmogorov-Smirnov;
no frame rate but kinetics reported.

BioAnalyst today: `calcium_events`, `calcium_stimulus` (responders by Wilcoxon with FDR across ROIs, or a 3 SD rule
with few trials), `calcium_summarize` per sample; `compare_groups` on `calcium/sample/{sample}/<metric>`.

Gaps: no ROI-level mixed model.

### 3.15 Survival

Unit: the animal or patient. Cage effects can make animals in one cage non-independent; randomise across cages.

Tests:
- Kaplan-Meier curves with CIs and numbers at risk [Kaplan 1958; Clark 2003]; log-rank test [Bland 2004]
  (stratified when there are strata; Holm across pairwise tests).
- Cox model for hazard ratios with CIs [Cox 1972]; check proportional hazards on Schoenfeld residuals
  [Grambsch 1994]. When hazards are not proportional, report restricted mean survival time or the curves rather than
  one HR [Uno 2014]. RMST up to a horizon tau is the area under the KM curve; groups are compared by the difference
  or ratio of RMST with CIs [Royston 2013]. Fix tau in advance (often the shortest of the groups' longest
  follow-up).
- Few events: about 10 events per covariate is the usual guide, with 5-9 often acceptable [Vittinghoff 2007].
- Median follow-up by the reverse Kaplan-Meier method [Schemper 1996].

Common mistakes: censoring coded backwards; censored animals dropped; t-tests on survival times; comparing survival at
one chosen time point.

BioAnalyst today: `survival_km` (KM, Greenwood log CIs, medians, numbers at risk, log-rank, stratified, Holm pairwise),
`survival_cox` (Efron ties, HR with Wald CI, cox.zph-equivalent PH test), event-coding checks, reverse-KM follow-up,
`survival_rmst` (RMST per group with Greenwood-type SE, difference and ratio against the reference with CIs and
z-tests, Holm across contrasts, as R's survRM2).

Gaps: no flexible parametric (Royston-Parmar) models; RMST has no small-sample correction.

### 3.16 Tumour growth

Unit: the animal. Volumes over time are repeated measures.

Tests:
- Mixed model on log volume (group x day, random intercept and slope per animal) [Laajala 2012; Bates 2015].
- Per-animal growth rate (log-linear slope) compared between groups; rate-based T/C needs fewer animals than
  end-point T/C [Hather 2014].
- TGI at a pre-stated day with a CI.
- Time to a volume threshold as a survival endpoint.
- Humane-endpoint removals make late group means survivor-biased: say which view a number uses [Workman 2010].

Common mistakes: a t-test at every day; late means after dropouts; unequal starting volumes; no randomisation by
starting volume.

BioAnalyst today: `tumour_growth` (curves in "available" and "locf" views, growth rates, dropouts, starting volumes),
`tumour_tgi` (bootstrap CI, Welch on log volume with Holm), `tumour_mixed_model` (log volume, group x day),
`tumour_time_to_threshold`.

The mixed models (`tumour_mixed_model`, the synergy contrasts and `compare_groups` design `repeated`) take p-values
and CIs from a t distribution with Satterthwaite degrees of freedom [Satterthwaite 1946], computed from the REML fit
as R's lmerTest does [Kuznetsova 2017]: the variance of each contrast, its gradient in the variance parameters, and
the Hessian of the REML deviance. Checked against lmerTest's own saved results: sleepstudy with a random slope (df
17.000 for both terms), the ham data (intercept df 343.69, the other terms 319.00 and 323.00, p-values equal to 3
significant digits) and the F-test denominator df for recipe in the cake data (254.016; a between-within count would
give 42). Where Satterthwaite df cannot be computed (a variance estimated on its boundary), the between-within df are
used (between-subject terms and terms with a random slope: animals minus between-animal fixed effects), and
`df_method` says which; the large-sample Wald z p-values are kept as p_z.

`compare_groups` design `repeated` also takes `df_method='kenward_roger'`: the Kenward-Roger adjusted covariance
of the fixed effects and its degrees of freedom [Kenward 1997], computed as R's pbkrtest does (the REML estimates
refined by Fisher scoring; `stats_kr.py`), or `df_method='between_within'` for the conservative count. Checked
against published output: pbkrtest's vignette (shoes data with two values removed: F 5.9893 on 1 and 7.021904 df,
p 0.04418, reproduced to every printed digit), emmeans' vignette (Oats data with a random intercept for blocks and
for varieties within blocks: the SEs and df of the nitrogen means and variety contrasts to every printed digit; one
of 15 df, 42.75, prints as 42.8 there because lme4 stops its REML optimiser earlier; ChickWeight with a random
slope: all 16 df to the printed decimal) and the sleepstudy data (adjusted = unadjusted covariance, 17 df). It takes
about 0.1 s for 578 observations. Satterthwaite stays the default so that stored results of earlier runs replay
unchanged; Kenward-Roger is the better choice with few subjects and unbalanced or missing data, where it usually
widens the standard errors that Satterthwaite leaves as they are. Asking for both on the same value is flagged as
`stats.test_switching`.

Gaps: `tumour_mixed_model` and the synergy contrasts use Satterthwaite (no `df_method` option yet). Where a variance
is estimated on its boundary, Kenward-Roger is not computed (pbkrtest uses a generalised inverse) and the result
falls back to Satterthwaite, then between-within, and says so.

---

## 4. Signs of wrong or invented numbers

These checks find numbers that cannot come from the data. BioAnalyst's own defences are that every number in a report
is a cited, stored artifact made by a tool call, and that the run can be replayed without the model; the checks below
are what a reader can still apply to any table.

- Impossible means: with integer data and a known n, only some means are possible (GRIM test) [Brown 2017].
- Summary statistics that are too similar or too different between groups, unusual variances, and digit preference
  are signs of fabrication in trial data [Al-Marzouki 2005; Carlisle 2017].
- p-values that do not match the reported means, SDs and n (recompute them).
- Duplicated or spliced image panels [Bik 2016; Rossner 2004].
- Values below a detection limit replaced by a constant [Helsel 2006].

BioAnalyst runs these screens on the uploaded files before the analysis starts and again at every `verify`
(`forensics.py`; findings `forensics.*`): GRIM on summary tables that give a mean and an n of count data; replicate
sets too similar to each other compared with sets of similar magnitude; terminal-digit preference; a constant at the
column minimum (substituted non-detects); rows, columns, runs of values or plate wells repeated within or between
files; and duplicated, flipped or re-saved images and image regions copied within or between images. A finding asks
the scientist to check; it is not proof. Not automated: recomputing p-values from summary statistics, and comparing
group summaries across many tables (Carlisle's method).

---

## 5. References

Each entry was checked against the publisher, PubMed / PMC, or a library catalogue record for authors, year,
journal, volume, pages and DOI.

- Aarts 2014. Aarts E, Verhage M, Veenvliet JV, Dolan CV, van der Sluis S. A solution to dependency: using multilevel
  analysis to accommodate nested data. Nat Neurosci 17:491-496. doi:10.1038/nn.3648
- Aarts 2015. Aarts E, Dolan CV, Verhage M, van der Sluis S. Multilevel analysis quantifies variation in the
  experimental effect while optimizing power and preventing false positives. BMC Neurosci 16:94.
  doi:10.1186/s12868-015-0228-5
- Al-Marzouki 2005. Al-Marzouki S, Evans S, Marshall T, Roberts I. Are these data real? Statistical methods for the
  detection of data fabrication in clinical trials. BMJ 331:267-270. doi:10.1136/bmj.331.7511.267
- Aldridge 2008. Aldridge GM, Podrebarac DM, Greenough WT, Weiler IJ. The use of total protein stains as loading
  controls: an alternative to high-abundance single-protein controls in semi-quantitative immunoblotting.
  J Neurosci Methods 172:250-254. doi:10.1016/j.jneumeth.2008.05.003
- Altman 1995. Altman DG, Bland JM. Absence of evidence is not evidence of absence. BMJ 311:485.
  doi:10.1136/bmj.311.7003.485
- Altman 2005. Altman DG, Bland JM. Standard deviations and standard errors. BMJ 331:903.
  doi:10.1136/bmj.331.7521.903
- Andersen 2004. Andersen CL, Jensen JL, Orntoft TF. Normalization of real-time quantitative reverse
  transcription-PCR data: a model-based variance estimation approach to identify genes suited for normalization,
  applied to bladder and colon cancer data sets. Cancer Res 64:5245-5250. doi:10.1158/0008-5472.CAN-04-0496
- Bates 2015. Bates D, Machler M, Bolker B, Walker S. Fitting linear mixed-effects models using lme4. J Stat Softw
  67(1):1-48. doi:10.18637/jss.v067.i01
- Bender 2001. Bender R, Lange S. Adjusting for multiple testing - when and how? J Clin Epidemiol 54:343-349.
  doi:10.1016/S0895-4356(00)00314-0
- Benjamini 1995. Benjamini Y, Hochberg Y. Controlling the false discovery rate: a practical and powerful approach to
  multiple testing. J R Stat Soc B 57:289-300. doi:10.1111/j.2517-6161.1995.tb02031.x
- Bik 2016. Bik EM, Casadevall A, Fang FC. The prevalence of inappropriate image duplication in biomedical research
  publications. mBio 7(3):e00809-16. doi:10.1128/mBio.00809-16
- Bland 2004. Bland JM, Altman DG. The logrank test. BMJ 328:1073. doi:10.1136/bmj.328.7447.1073
- Breen 2015. Breen EJ, Polaskova V, Khan A. Bead-based multiplex immuno-assays for cytokines, chemokines, growth
  factors and other analytes: median fluorescence intensities versus their derived absolute concentration values
  for statistical analysis. Cytokine 71:188-198. doi:10.1016/j.cyto.2014.10.030
- Brown 2017. Brown NJL, Heathers JAJ. The GRIM test: a simple technique detects numerous anomalies in the reporting
  of results in psychology. Soc Psychol Personal Sci 8:363-369. doi:10.1177/1948550616673876
- Bustin 2009. Bustin SA, Benes V, Garson JA, Hellemans J, Huggett J, et al. The MIQE guidelines: minimum information
  for publication of quantitative real-time PCR experiments. Clin Chem 55:611-622. doi:10.1373/clinchem.2008.112797
- Bustin 2025. Bustin SA, et al. MIQE 2.0: revision of the minimum information for publication of quantitative
  real-time PCR experiments guidelines. Clin Chem 71:634-651. doi:10.1093/clinchem/hvaf043
- Button 2013. Button KS, Ioannidis JPA, Mokrysz C, Nosek BA, Flint J, Robinson ESJ, Munafo MR. Power failure: why
  small sample size undermines the reliability of neuroscience. Nat Rev Neurosci 14:365-376. doi:10.1038/nrn3475
- Carlisle 2017. Carlisle JB. Data fabrication and other reasons for non-random sampling in 5087 randomised,
  controlled trials in anaesthetic and general medical journals. Anaesthesia 72:944-952. doi:10.1111/anae.13938
- Chen 2016. Chen Y, Lun ATL, Smyth GK. From reads to genes to pathways: differential expression analysis of RNA-Seq
  experiments using Rsubread and the edgeR quasi-likelihood pipeline. F1000Research 5:1438.
  doi:10.12688/f1000research.8987.2
- Clark 2003. Clark TG, Bradburn MJ, Love SB, Altman DG. Survival analysis part I: basic concepts and first
  analyses. Br J Cancer 89:232-238. doi:10.1038/sj.bjc.6601118
- Cochran 1954. Cochran WG. Some methods for strengthening the common chi-square tests. Biometrics 10:417-451.
  doi:10.2307/3001616
- Cossarizza 2019. Cossarizza A, Chang HD, Radbruch A, et al. Guidelines for the use of flow cytometry and cell
  sorting in immunological studies (second edition). Eur J Immunol 49:1457-1973. doi:10.1002/eji.201970107
- Cox 1972. Cox DR. Regression models and life-tables. J R Stat Soc B 34:187-220.
  doi:10.1111/j.2517-6161.1972.tb00899.x
- Cox 2014. Cox J, Hein MY, Luber CA, Paron I, Nagaraj N, Mann M. Accurate proteome-wide label-free quantification by
  delayed normalization and maximal peptide ratio extraction, termed MaxLFQ. Mol Cell Proteomics 13:2513-2526.
  doi:10.1074/mcp.M113.031591
- Crowell 2020. Crowell HL, Soneson C, Germain PL, Calini D, Collin L, Raposo C, Malhotra D, Robinson MD. muscat
  detects subpopulation-specific state transitions from multi-sample multi-condition single-cell transcriptomics
  data. Nat Commun 11:6077. doi:10.1038/s41467-020-19894-4
- Cumming 2007. Cumming G, Fidler F, Vaux DL. Error bars in experimental biology. J Cell Biol 177:7-11.
  doi:10.1083/jcb.200611141
- Degasperi 2014. Degasperi A, Birtwistle MR, Volinsky N, Rauch J, Kolch W, Kholodenko BN. Evaluating strategies to
  normalise biological replicates of Western blot data. PLoS One 9:e87293. doi:10.1371/journal.pone.0087293
- Delacre 2017. Delacre M, Lakens D, Leys C. Why psychologists should by default use Welch's t-test instead of
  Student's t-test. Int Rev Soc Psychol 30:92-101. doi:10.5334/irsp.82
- Demichev 2020. Demichev V, Messner CB, Vernardis SI, Lilley KS, Ralser M. DIA-NN: neural networks and interference
  correction enable deep proteome coverage in high throughput. Nat Methods 17:41-44. doi:10.1038/s41592-019-0638-x
- Dunn 1964. Dunn OJ. Multiple comparisons using rank sums. Technometrics 6:241-252.
  doi:10.1080/00401706.1964.10490181
- Dunn 2011. Dunn KW, Kamocka MM, McDonald JH. A practical guide to evaluating colocalization in biological
  microscopy. Am J Physiol Cell Physiol 300:C723-C742. doi:10.1152/ajpcell.00462.2010
- Eisner 2021. Eisner DA. Pseudoreplication in physiology: more means less. J Gen Physiol 153:e202012826.
  doi:10.1085/jgp.202012826
- Ernst 2004. Ernst MD. Permutation methods: a basis for exact inference. Stat Sci 19:676-685.
  doi:10.1214/088342304000000396
- Fay 2010. Fay MP, Proschan MA. Wilcoxon-Mann-Whitney or t-test? On assumptions for hypothesis tests and multiple
  interpretations of decision rules. Stat Surv 4:1-39. doi:10.1214/09-SS051
- Festing 2002. Festing MFW, Altman DG. Guidelines for the design and statistical analysis of experiments using
  laboratory animals. ILAR J 43:244-258. doi:10.1093/ilar.43.4.244
- Findlay 2007. Findlay JWA, Dillard RF. Appropriate calibration curve fitting in ligand binding assays. AAPS J
  9:E260-E267. doi:10.1208/aapsj0902029
- Galbraith 2010. Galbraith S, Daniel JA, Vissel B. A study of clustered data and approaches to its analysis.
  J Neurosci 30:10601-10608. doi:10.1523/JNEUROSCI.0362-10.2010
- Gelman 2014. Gelman A, Loken E. The statistical crisis in science. Am Sci 102:460. doi:10.1511/2014.111.460
- Gottschalk 2005. Gottschalk PG, Dunn JR. The five-parameter logistic: a characterization and comparison with the
  four-parameter logistic. Anal Biochem 343:54-65. doi:10.1016/j.ab.2005.04.035
- Goodman 1965. Goodman LA. On simultaneous confidence intervals for multinomial proportions. Technometrics
  7:247-254. doi:10.2307/1266673
- Grambsch 1994. Grambsch PM, Therneau TM. Proportional hazards tests and diagnostics based on weighted residuals.
  Biometrika 81:515-526. doi:10.1093/biomet/81.3.515
- Gundersen 1977. Gundersen HJG. Notes on the estimation of the numerical density of arbitrary profiles: the edge
  effect. J Microsc 111:219-223. doi:10.1111/j.1365-2818.1977.tb00062.x
- Hather 2014. Hather G, Liu R, Bandi S, Mettetal J, Manfredi M, Shyu WC, Donelan J, Chakravarty A. Growth rate
  analysis and efficient experimental design for tumor xenograft studies. Cancer Inform 13(Suppl 4):65-72.
  doi:10.4137/CIN.S13974
- Hellemans 2007. Hellemans J, Mortier G, De Paepe A, Speleman F, Vandesompele J. qBase relative quantification
  framework and software for management and automated analysis of real-time quantitative PCR data. Genome Biol
  8:R19. doi:10.1186/gb-2007-8-2-r19
- Helsel 2006. Helsel DR. Fabricating data: how substituting values for nondetects can ruin results, and what can be
  done about it. Chemosphere 65:2434-2439. doi:10.1016/j.chemosphere.2006.04.051
- Heumos 2023. Heumos L, Schaar AC, et al. Best practices for single-cell analysis across modalities.
  Nat Rev Genet 24:550-572. doi:10.1038/s41576-023-00586-w
- Holm 1979. Holm S. A simple sequentially rejective multiple test procedure. Scand J Stat 6:65-70.
  JSTOR 4615733 (no DOI)
- Hurlbert 1984. Hurlbert SH. Pseudoreplication and the design of ecological field experiments. Ecol Monogr
  54:187-211. doi:10.2307/1942661
- ICH M10. International Council for Harmonisation. M10: Bioanalytical method validation and study sample analysis.
  Step 4, 24 May 2022 (a guideline; no DOI).
- Kammers 2015. Kammers K, Cole RN, Tiengwe C, Ruczinski I. Detecting significant changes in protein abundance.
  EuPA Open Proteom 7:11-19. doi:10.1016/j.euprot.2015.02.002
- Kaplan 1958. Kaplan EL, Meier P. Nonparametric estimation from incomplete observations. J Am Stat Assoc
  53:457-481. doi:10.1080/01621459.1958.10501452
- Keene 1995. Keene ON. The log transformation is special. Stat Med 14:811-819. doi:10.1002/sim.4780140810
- Kenward 1997. Kenward MG, Roger JH. Small sample inference for fixed effects from restricted maximum likelihood.
  Biometrics 53:983-997. doi:10.2307/2533558
- Kuznetsova 2017. Kuznetsova A, Brockhoff PB, Christensen RHB. lmerTest package: tests in linear mixed effects models.
  J Stat Softw 82(13):1-26. doi:10.18637/jss.v082.i13
- Laajala 2012. Laajala TD, Corander J, Saarinen NM, et al. Improved statistical modeling of tumor growth and
  treatment effect in preclinical animal studies with highly heterogeneous responses in vivo. Clin Cancer Res
  18:4385-4396. doi:10.1158/1078-0432.CCR-11-3215
- Lakens 2017. Lakens D. Equivalence tests: a practical primer for t tests, correlations, and meta-analyses.
  Soc Psychol Personal Sci 8:355-362. doi:10.1177/1948550617697177
- Law 2014. Law CW, Chen Y, Shi W, Smyth GK. voom: precision weights unlock linear model analysis tools for RNA-seq
  read counts. Genome Biol 15:R29. doi:10.1186/gb-2014-15-2-r29
- Lazar 2016. Lazar C, Gatto L, Ferro M, Bruley C, Burger T. Accounting for the multiple natures of missing values
  in label-free quantitative proteomics data sets to compare imputation strategies. J Proteome Res 15:1116-1125.
  doi:10.1021/acs.jproteome.5b00981
- Lazic 2010. Lazic SE. The problem of pseudoreplication in neuroscientific studies: is it affecting your analysis?
  BMC Neurosci 11:5. doi:10.1186/1471-2202-11-5
- Lazic 2018. Lazic SE, Clarke-Williams CJ, Munafo MR. What exactly is 'N' in cell culture and animal experiments?
  PLoS Biol 16:e2005282. doi:10.1371/journal.pbio.2005282
- Lee 2008. Lee JA, Spidlen J, Boyce K, et al. MIFlowCyt: the minimum information about a flow cytometry experiment.
  Cytometry A 73:926-930. doi:10.1002/cyto.a.20623
- Lee 2018. Lee JY, Kitaoka M. A beginner's guide to rigor and reproducibility in fluorescence imaging experiments.
  Mol Biol Cell 29:1519-1525. doi:10.1091/mbc.E17-05-0276
- Leek 2010. Leek JT, Scharpf RB, Bravo HC, et al. Tackling the widespread and critical impact of batch effects in
  high-throughput data. Nat Rev Genet 11:733-739. doi:10.1038/nrg2825
- Leys 2013. Leys C, Ley C, Klein O, Bernard P, Licata L. Detecting outliers: do not use standard deviation around
  the mean, use absolute deviation around the median. J Exp Soc Psychol 49:764-766. doi:10.1016/j.jesp.2013.03.013
- Li 2022. Li Y, Ge X, Peng F, Li W, Li JJ. Exaggerated false positives by popular differential expression methods
  when analyzing human population samples. Genome Biol 23:79. doi:10.1186/s13059-022-02648-4
- Livak 2001. Livak KJ, Schmittgen TD. Analysis of relative gene expression data using real-time quantitative PCR and
  the 2^-ΔΔCT method. Methods 25:402-408. doi:10.1006/meth.2001.1262
- Lord 2020. Lord SJ, Velle KB, Mullins RD, Fritz-Laylin LK. SuperPlots: communicating reproducibility and
  variability in cell biology. J Cell Biol 219:e202001064. doi:10.1083/jcb.202001064
- Love 2014. Love MI, Huber W, Anders S. Moderated estimation of fold change and dispersion for RNA-seq data with
  DESeq2. Genome Biol 15:550. doi:10.1186/s13059-014-0550-8
- Lubin 2004. Lubin JH, Colt JS, Camann D, et al. Epidemiologic evaluation of measurement data in the presence of
  detection limits. Environ Health Perspect 112:1691-1696. doi:10.1289/ehp.7199
- Lund 2012. Lund SP, Nettleton D, McCarthy DJ, Smyth GK. Detecting differential expression in RNA-sequence data
  using quasi-likelihood with shrunken dispersion estimates. Stat Appl Genet Mol Biol 11(5):8.
  doi:10.1515/1544-6115.1826
- Macleod 2021. Macleod M, Collings AM, Graf C, Kiermer V, Mellor D, Swaminathan S, Sweet D, Vinson V. The MDAR
  (Materials Design Analysis Reporting) Framework for transparent reporting in the life sciences. Proc Natl Acad Sci
  USA 118:e2103238118. doi:10.1073/pnas.2103238118
- Makin 2019. Makin TR, Orban de Xivry JJ. Ten common statistical mistakes to watch out for when writing or reviewing
  a manuscript. eLife 8:e48175. doi:10.7554/eLife.48175
- Malo 2006. Malo N, Hanley JA, Cerquozzi S, Pelletier J, Nadon R. Statistical practice in high-throughput screening
  data analysis. Nat Biotechnol 24:167-175. doi:10.1038/nbt1186
- Motulsky 2006. Motulsky HJ, Brown RE. Detecting outliers when fitting data with nonlinear regression - a new method
  based on robust nonlinear regression and the false discovery rate. BMC Bioinformatics 7:123.
  doi:10.1186/1471-2105-7-123
- Nakagawa 2007. Nakagawa S, Cuthill IC. Effect size, confidence interval and statistical significance: a practical
  guide for biologists. Biol Rev 82:591-605. doi:10.1111/j.1469-185X.2007.00027.x
- Nieuwenhuis 2011. Nieuwenhuis S, Forstmann BU, Wagenmakers EJ. Erroneous analyses of interactions in
  neuroscience: a problem of significance. Nat Neurosci 14:1105-1107. doi:10.1038/nn.2886
- O'Hara 2010. O'Hara RB, Kotze DJ. Do not log-transform count data. Methods Ecol Evol 1:118-122.
  doi:10.1111/j.2041-210X.2010.00021.x
- Percie du Sert 2020. Percie du Sert N, Hurst V, Ahluwalia A, et al. The ARRIVE guidelines 2.0: updated guidelines
  for reporting animal research. PLoS Biol 18:e3000410. doi:10.1371/journal.pbio.3000410
- Pfaffl 2001. Pfaffl MW. A new mathematical model for relative quantification in real-time RT-PCR. Nucleic Acids
  Res 29:e45. doi:10.1093/nar/29.9.e45
- Phipson 2022. Phipson B, Sim CB, Porrello ER, Hewitt AW, Powell J, Oshlack A. propeller: testing for differences in
  cell type proportions in single cell data. Bioinformatics 38:4720-4726. doi:10.1093/bioinformatics/btac582
- Pillai-Kastoori 2020. Pillai-Kastoori L, Schutz-Geschwender AR, Harford JA. A systematic approach to quantitative
  Western blot analysis. Anal Biochem 593:113608. doi:10.1016/j.ab.2020.113608
- Ritchie 2015. Ritchie ME, Phipson B, Wu D, Hu Y, Law CW, Shi W, Smyth GK. limma powers differential expression
  analyses for RNA-sequencing and microarray studies. Nucleic Acids Res 43:e47. doi:10.1093/nar/gkv007
- Ritz 2015. Ritz C, Baty F, Streibig JC, Gerhard D. Dose-response analysis using R. PLoS One 10:e0146021.
  doi:10.1371/journal.pone.0146021
- Robinson 2010. Robinson MD, McCarthy DJ, Smyth GK. edgeR: a Bioconductor package for differential expression
  analysis of digital gene expression data. Bioinformatics 26:139-140. doi:10.1093/bioinformatics/btp616
- Rochon 2012. Rochon J, Gondan M, Kieser M. To test or not to test: preliminary assessment of normality when
  comparing two independent samples. BMC Med Res Methodol 12:81. doi:10.1186/1471-2288-12-81
- Roederer 2008. Roederer M. How many events is enough? Are you positive? Cytometry A 73:384-385.
  doi:10.1002/cyto.a.20549
- Rossner 2004. Rossner M, Yamada KM. What's in a picture? The temptation of image manipulation. J Cell Biol
  166:11-15. doi:10.1083/jcb.200406019
- Royston 2013. Royston P, Parmar MKB. Restricted mean survival time: an alternative to the hazard ratio for the
  design and analysis of randomized trials with a time-to-event outcome. BMC Med Res Methodol 13:152.
  doi:10.1186/1471-2288-13-152
- Ruxton 2006. Ruxton GD. The unequal variance t-test is an underused alternative to Student's t-test and the
  Mann-Whitney U test. Behav Ecol 17:688-690. doi:10.1093/beheco/ark016
- Satterthwaite 1946. Satterthwaite FE. An approximate distribution of estimates of variance components. Biometrics
  Bulletin 2:110-114. doi:10.2307/3002019
- Schemper 1996. Schemper M, Smith TL. A note on quantifying follow-up in studies of failure time. Control Clin
  Trials 17:343-346. doi:10.1016/0197-2456(96)00075-X
- Schurch 2016. Schurch NJ, et al. How many biological replicates are needed in an
  RNA-seq experiment and which differential expression tool should you use? RNA 22:839-851.
  doi:10.1261/rna.053959.115
- Sebaugh 2011. Sebaugh JL. Guidelines for accurate EC50/IC50 estimation. Pharm Stat 10:128-134. doi:10.1002/pst.426
- Senft 2023. Senft RA, et al. A biologist's guide to planning and performing
  quantitative bioimaging experiments. PLoS Biol 21:e3002167. doi:10.1371/journal.pbio.3002167
- Simmons 2011. Simmons JP, Nelson LD, Simonsohn U. False-positive psychology: undisclosed flexibility in data
  collection and analysis allows presenting anything as significant. Psychol Sci 22:1359-1366.
  doi:10.1177/0956797611417632
- Smyth 2004. Smyth GK. Linear models and empirical Bayes methods for assessing differential expression in
  microarray experiments. Stat Appl Genet Mol Biol 3:Article3. doi:10.2202/1544-6115.1027
- Squair 2021. Squair JW, Gautier M, Kathe C, et al. Confronting false discoveries in single-cell differential
  expression. Nat Commun 12:5692. doi:10.1038/s41467-021-25960-2
- Sterio 1984. Sterio DC. The unbiased estimation of number and sizes of arbitrary particles using the disector.
  J Microsc 134:127-136. doi:10.1111/j.1365-2818.1984.tb02501.x
- Taylor 2013. Taylor SC, Berkelman T, Yadav G, Hammond M. A defined methodology for reliable quantification of
  Western blot data. Mol Biotechnol 55:217-226. doi:10.1007/s12033-013-9672-6
- Taylor 2019. Taylor SC, Nadeau K, Abbasi M, Lachance C, Nguyen M, Fenrich J. The ultimate qPCR experiment:
  producing publication quality, reproducible data the first time. Trends Biotechnol 37:761-774.
  doi:10.1016/j.tibtech.2018.12.002
- Tobin 1958. Tobin J. Estimation of relationships for limited dependent variables. Econometrica 26:24-36.
  doi:10.2307/1907382
- Tyanova 2016. Tyanova S, Temu T, Sinitcyn P, et al. The Perseus computational platform for comprehensive analysis
  of (prote)omics data. Nat Methods 13:731-740. doi:10.1038/nmeth.3901
- Uno 2014. Uno H, Claggett B, Tian L, et al. Moving beyond the hazard ratio in quantifying the between-group
  difference in survival analysis. J Clin Oncol 32:2380-2385. doi:10.1200/JCO.2014.55.2208
- Valikangas 2018. Valikangas T, Suomi T, Elo LL. A systematic evaluation of normalization methods in quantitative
  label-free proteomics. Brief Bioinform 19:1-11. doi:10.1093/bib/bbw095
- Vandesompele 2002. Vandesompele J, De Preter K, Pattyn F, Poppe B, Van Roy N, De Paepe A, Speleman F. Accurate
  normalization of real-time quantitative RT-PCR data by geometric averaging of multiple internal control genes.
  Genome Biol 3:research0034. doi:10.1186/gb-2002-3-7-research0034
- Vittinghoff 2007. Vittinghoff E, McCulloch CE. Relaxing the rule of ten events per variable in logistic and Cox
  regression. Am J Epidemiol 165:710-718. doi:10.1093/aje/kwk052
- Warton 2011. Warton DI, Hui FKC. The arcsine is asinine: the analysis of proportions in ecology. Ecology 92:3-10.
  doi:10.1890/10-0340.1
- Wasserstein 2016. Wasserstein RL, Lazar NA. The ASA's statement on p-values: context, process, and purpose.
  Am Stat 70:129-133. doi:10.1080/00031305.2016.1154108
- Weissgerber 2015. Weissgerber TL, Milic NM, Winham SJ, Garovic VD. Beyond bar and line graphs: time for a new data
  presentation paradigm. PLoS Biol 13:e1002128. doi:10.1371/journal.pbio.1002128
- Wilson 1927. Wilson EB. Probable inference, the law of succession, and statistical inference. J Am Stat Assoc
  22:209-212. doi:10.1080/01621459.1927.10502953
- Workman 2010. Workman P, Aboagye EO, Balkwill F, et al. Guidelines for the welfare and use of animals in cancer
  research. Br J Cancer 102:1555-1577. doi:10.1038/sj.bjc.6605642
- Yu 2022. Yu Z, Guindani M, Grieco SF, Chen L, Holmes TC, Xu X. Beyond t test and ANOVA: applications of
  mixed-effects models for more rigorous statistical analysis in neuroscience research. Neuron 110:21-35.
  doi:10.1016/j.neuron.2021.10.030
- Yuan 2006. Yuan JS, Reed A, Chen F, Stewart CN. Statistical analysis of real-time PCR data. BMC Bioinformatics
  7:85. doi:10.1186/1471-2105-7-85
- Zhang 1999. Zhang JH, Chung TDY, Oldenburg KR. A simple statistical parameter for use in evaluation and validation
  of high throughput screening assays. J Biomol Screen 4:67-73. doi:10.1177/108705719900400206
- Zimmerman 2021. Zimmerman KD, Espeland MA, Langefeld CD. A practical solution to pseudoreplication bias in
  single-cell studies. Nat Commun 12:738. doi:10.1038/s41467-021-21038-1
