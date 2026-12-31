"""The statistics guide as data: which test fits which experiment, the unit of replication, common mistakes, and
the sources. The long form, with the reasoning and the full reference list, is docs/STATISTICS-GUIDE.md; the two are
kept in step (tests/test_stats_guide.py checks that every reference here is in the document with the same DOI).

    GUIDE[assay] = {"name", "section", "unit", "default_design", "designs": {design: {"test", "when",
                    "alternatives", "bioanalyst"}}, "pitfalls": [...], "today": "...", "gaps": [...], "refs": [...]}
    advice(assay, design=None, n=None, paired=None, groups=None, question=None) -> dict with a "sentence"
    resolve(assay) -> the GUIDE key for an assay name or alias ("wb" -> "westernblot")
    min_rank_p(design, n1, n2=None) -> the smallest two-sided p a rank test can reach with these n (no ties)

Every assay can also compare one value per biological replicate with compare_groups, so the compare_groups designs
(COMPARE_DESIGNS) are offered for every assay, after the assay's own.
"""

import math
import re

GUIDE_DOC = "docs/STATISTICS-GUIDE.md"
SMALL_N = 5            # 3-5 per group: tests run but are weak (stats.MIN_REPLICATES is 3)

COMPARE_DESIGNS = {
    "two_group": {
        "test": "Welch's t-test; difference of means with 95% CI and Hedges g",
        "when": "two independent groups, one value per biological replicate, roughly symmetric values",
        "alternatives": "two_group_rank for skewed or outlier-prone values (n >= 4 per group); a permutation test "
                        "for small n; log the values first for ratios and concentrations",
        "bioanalyst": "compare_groups(design='two_group')"},
    "two_group_rank": {
        "test": "Mann-Whitney U (Hodges-Lehmann shift)",
        "when": "two independent groups with skewed or ordinal values; needs >= 4 per group to reach p < 0.05",
        "alternatives": "two_group on log values when the skew is multiplicative",
        "bioanalyst": "compare_groups(design='two_group_rank')"},
    "paired": {
        "test": "paired t-test on the within-subject differences; mean difference with 95% CI and d_z",
        "when": "each subject (donor, animal, culture, experiment day) measured under both conditions",
        "alternatives": "paired_rank for skewed differences (>= 6 pairs); repeated for more than two conditions",
        "bioanalyst": "compare_groups(design='paired', subject_field=...)"},
    "paired_rank": {
        "test": "Wilcoxon signed-rank test",
        "when": "paired data with skewed differences; needs >= 6 pairs to reach p < 0.05",
        "alternatives": "paired on log values",
        "bioanalyst": "compare_groups(design='paired_rank', subject_field=...)"},
    "multi_group": {
        "test": "one-way ANOVA, then Tukey HSD for all pairs (Dunnett, for each group vs one control, is not built in)",
        "when": "three or more independent groups, one value per biological replicate",
        "alternatives": "multi_group_rank for skewed values; a linear model with the interaction for two factors",
        "bioanalyst": "compare_groups(design='multi_group')"},
    "multi_group_rank": {
        "test": "Kruskal-Wallis, then Dunn's comparisons with Holm",
        "when": "three or more groups with skewed or ordinal values",
        "alternatives": "multi_group on log values",
        "bioanalyst": "compare_groups(design='multi_group_rank')"},
    "repeated": {
        "test": "linear mixed model with a random intercept per subject (t reference with Satterthwaite df; "
                "Kenward-Roger with df_method='kenward_roger')",
        "when": "several measurements per subject (time points, conditions, or cells/fields nested in animals)",
        "alternatives": "one summary per subject (mean, slope, area under the curve) and a two-group or multi-group "
                        "test; with few subjects and unbalanced or missing data, df_method='kenward_roger' (also "
                        "usually widens the standard errors)",
        "bioanalyst": "compare_groups(design='repeated', subject_field=...)"},
}

# general topics a question can match (stats_advice(question=...)): keywords are regexes over the question
TOPICS = {
    "unit": {"keywords": r"\bn\b|unit|replicat|pseudo|cells? as|per cell|nested|technical|biological",
             "advice": "The n is the independent unit (animal, donor, independent culture), not cells, wells, fields "
                       "or events. Average to the unit, or fit a mixed model with the unit as a random effect.",
             "refs": ["Lazic 2018", "Aarts 2014", "Lord 2020"]},
    "power": {"keywords": r"power|sample size|how many|small n|n ?= ?[1-5]\b",
              "advice": "Choose n before the experiment from the smallest effect that matters. With 3-5 per group "
                        "report effect sizes with CIs and do not claim 'no difference'.",
              "refs": ["Button 2013", "Altman 1995", "Percie du Sert 2020"]},
    "paired": {"keywords": r"pair|same (donor|animal|mouse|subject|patient)|before.{0,10}after|block|matched",
               "advice": "If each subject gives a value under every condition, use the paired design (or the subject "
                         "as a block or random effect); it removes between-subject variation.",
               "refs": ["Festing 2002"]},
    "nonparametric": {"keywords": r"non.?parametric|rank|mann|wilcoxon|kruskal|normal|gaussian|shapiro|skew",
                      "advice": "Choose the test from the design and the scale before seeing the data; do not pick "
                                "it from a normality test. Rank tests compare distributions, need >= 4 per group "
                                "(>= 6 pairs) to reach p < 0.05, and lose power with few values.",
                      "refs": ["Rochon 2012", "Fay 2010", "Delacre 2017"]},
    "transform": {"keywords": r"log|ratio|fold|percent|%|fraction|proportion|count|concentration|transform|"
                              r"dd?c[tq]|2\^",
                  "advice": "Ratios, fold changes and concentrations on the log scale; percentages from counts on "
                            "the logit scale or with a binomial model; counts with a Poisson / negative-binomial "
                            "model; qPCR on dCq.",
                  "refs": ["Keene 1995", "Warton 2011", "O'Hara 2010"]},
    "multiple": {"keywords": r"multiple|several tests|correct|bonferroni|holm|fdr|false discovery|many (genes|"
                             r"analytes|populations|comparisons)|adjust",
                 "advice": "Adjust within the family of tests behind one conclusion: Holm for a few planned "
                           "comparisons, Benjamini-Hochberg FDR for screens and omics. Test an interaction instead of "
                           "comparing 'significant here, not there'.",
                 "refs": ["Holm 1979", "Benjamini 1995", "Bender 2001", "Nieuwenhuis 2011"]},
    "effect": {"keywords": r"effect size|confidence|\bci\b|p.?value|significan|no difference|equivalen",
               "advice": "Report the effect (difference, ratio, HR, log2 FC) with its 95% CI. A non-significant "
                         "result is not evidence of no difference; claim equivalence only with an equivalence test.",
               "refs": ["Nakagawa 2007", "Wasserstein 2016", "Lakens 2017"]},
    "error_bars": {"keywords": r"\bsem?\b|\bsd\b|standard (error|deviation)|error bar",
                   "advice": "SD describes the data, SEM the precision of the mean, a 95% CI is for comparisons. "
                             "Say which, give n, and show the points when n < 10.",
                   "refs": ["Cumming 2007", "Altman 2005"]},
    "outliers": {"keywords": r"outlier|exclu|remove|drop|grubbs|rout|mad\b",
                 "advice": "Decide exclusion rules in advance. Flag candidates with median +- 3 MAD (or ROUT for curve "
                           "fits); remove only for a documented reason and show the result with and without.",
                 "refs": ["Leys 2013", "Motulsky 2006", "Percie du Sert 2020"]},
    "forking": {"keywords": r"which test|switch|try|re.?test|subset|significant after|p.?hack|best",
                "advice": "Fix the test, the outcome and the samples before seeing the results; if several analyses "
                          "were run, report all of them, not the one with the smallest p.",
                "refs": ["Simmons 2011", "Gelman 2014"]},
    "censored": {"keywords": r"lloq|uloq|detection limit|below (the )?(limit|range)|nondetect|out of range|lod\b",
                 "advice": "Values below a detection limit are censored: never drop them silently, and substitute "
                           "LLOQ/2 only with a sensitivity check. Count them per group; use a rank test or a censored "
                           "model (compare_groups censored='rank', the default when any are censored, or "
                           "censored='tobit' for a censored normal model of two or more independent groups, or of "
                           "paired / repeated designs with a random intercept per subject, on the log "
                           "scale with transform='log').",
                 "refs": ["Helsel 2006", "Lubin 2004", "Tobin 1958"]},
    "plots": {"keywords": r"plot|graph|figure|bar chart|superplot|show",
              "advice": "Show individual points; for nested data, SuperPlots (cells light, one point per animal).",
              "refs": ["Weissgerber 2015", "Lord 2020"]},
}

_LOG = "Concentrations and ratios: log the values first."


def _assay(name, section, unit, default, designs, pitfalls, today, gaps, refs):
    return {"name": name, "section": section, "unit": unit, "default_design": default, "designs": designs,
            "pitfalls": pitfalls, "today": today, "gaps": gaps, "refs": refs}


GUIDE = {
    "general": _assay(
        "General principles", "1-2",
        "the independent unit (animal, donor, independently prepared culture), never cells, wells or events",
        "two_group", {},
        ["n = cells, wells, fields, events or technical repeats (pseudoreplication)",
         "choosing the test after a normality test or after seeing which test gives p < 0.05",
         "paired data analysed as independent groups",
         "ratios, percentages and counts tested on the raw scale",
         "many tests without correction; 'significant in A, not in B' read as a difference",
         "'no difference' claimed from a small non-significant test",
         "samples excluded after seeing the result"],
        "compare_groups fixes the test by the design; fewer than 3 replicates per group blocks the test.",
        ["no two-factor (interaction) model built in"],
        ["Lazic 2018", "Aarts 2014", "Delacre 2017", "Holm 1979", "Benjamini 1995", "Nakagawa 2007", "Cumming 2007",
         "Lord 2020", "Percie du Sert 2020"]),
    "flow": _assay(
        "Flow cytometry", "3.1",
        "the biological sample (donor, animal, independently treated culture); events are measurements",
        "two_group", {},
        ["n = events", "gates moved per group after seeing the result", "MFI tested on the raw scale (use log)",
         "many populations tested without correction (use BH or name one primary population)",
         "frequencies near 0% or 100% tested on the raw scale (use logit)",
         "frequencies from a handful of events reported without the event count"],
        "Gates and transforms are recorded and replayed; flow_metric stores one value per sample; compare_groups "
        "tests per-sample values.",
        ["MIFlowCyt items are not checked"],
        ["Cossarizza 2019", "Roederer 2008", "Lee 2008", "Warton 2011"]),
    "scrna": _assay(
        "Single-cell RNA-seq", "3.2",
        "the sample (donor, animal); cells are measurements", "pseudobulk_de",
        {"pseudobulk_de": {
            "test": "pseudobulk (counts summed per sample and cell type), moderated t / edgeR / DESeq2, BH across "
                    "genes",
            "when": "a condition effect within a cell type, >= 2 samples per group (more for useful power)",
            "alternatives": "a mixed model with the sample as a random effect",
            "bioanalyst": "scrna_pseudobulk_de"},
         "composition": {
             "test": "per-sample cell-type proportions, propeller-style test on transformed proportions, BH across "
                     "cell types",
             "when": "a change in cell-type abundance between conditions",
             "alternatives": "a binomial / Dirichlet-multinomial model of the counts",
             "bioanalyst": "scrna_composition"},
         "markers": {
             "test": "per-cell marker tests (ranking only)",
             "when": "naming clusters; the clusters were found in the same data, so these p-values are not evidence "
                     "of a difference between conditions",
             "alternatives": "pseudobulk_de for condition effects",
             "bioanalyst": "scrna_markers"}},
        ["Wilcoxon on cells between conditions", "one sample per condition (no test possible)",
         "marker p-values used as evidence", "sample confounded with batch"],
        "scrna_pseudobulk_de (pseudobulk, limma-trend moderated t; >= 2 samples per group or a block finding); "
        "scrna_composition (Welch on arcsine-sqrt proportions, BH).",
        ["two-group contrasts only in the pseudobulk tool (no covariates or pairing)",
         "with 2 samples per group the power is very low; say so"],
        ["Squair 2021", "Zimmerman 2021", "Crowell 2020", "Heumos 2023", "Phipson 2022"]),
    "bulkrna": _assay(
        "Bulk RNA-seq", "3.3",
        "the biological sample (animal, donor, independent culture); lanes of one library are summed", "de",
        {"de": {
            "test": "edgeR quasi-likelihood F-test (<= 4 per group) or limma-voom; DESeq2-style NB GLM on request; "
                    "BH FDR",
            "when": "differential expression between conditions; pairs, donors and batches go into the design",
            "alternatives": "permutation checks of FDR for population-scale data",
            "bioanalyst": "bulk_de"},
         "blocked": {
            "test": "the same models with the pairing unit (donor, mouse, passage, plate) as a blocking factor: "
                    "~ block + condition, an additive fixed effect, so each block's samples are compared within it",
            "when": "every block (or most) holds samples of the compared groups: paired or batched designs; a "
                    "pairing written as numbers (passage 3, 4, 5) is still a factor, never a numeric covariate "
                    "(that is one straight-line slope and leaves the pairing in the error)",
            "alternatives": "a random block effect (limma duplicateCorrelation) when many blocks hold one group "
                            "only; numeric covariates for quantities whose linear effect is meant (age, RIN)",
            "bioanalyst": "bulk_de(block=...); covariates=[...] for numeric quantities"}},
        ["TPM / FPKM tested as counts", "t-tests per gene", "batch confounded with condition",
         "raw p-values or fold-change cut-offs without an FDR", "3 replicates per group (finds mainly large changes)",
         "a pairing or batch factor (passage, donor) entered as a numeric covariate, or left out of the design",
         "technical repeats (lanes, re-sequenced libraries) counted as replicates: sum them per sample"],
        "bulk_de: edgeR QL with <= 4 per group, otherwise limma-voom; TMM; filterByExpr; BH; log2 FC with CI; "
        "confounded designs refused; block = an additive factor (findings flag a pairing given as a numeric "
        "covariate, a pairing field left out, blocks seen in one group only); bulk_load replicate_of sums "
        "technical libraries; bulk_lookup reads named genes (or why they were not tested).",
        ["FDR checks by permutation are not automated",
         "no random block effect (limma duplicateCorrelation): blocks seen in one group only add nothing"],
        ["Robinson 2010", "Lund 2012", "Chen 2016", "Law 2014", "Ritchie 2015", "Love 2014", "Schurch 2016",
         "Leek 2010", "Li 2022"]),
    "proteomics": _assay(
        "Proteomics (DIA / LFQ / TMT)", "3.4",
        "the biological sample; technical injections are averaged", "de",
        {"de": {
            "test": "moderated t (limma) on log2 intensities, BH FDR",
            "when": "differential abundance; test observed values, impute only with a sensitivity check",
            "alternatives": "within-plex reference ratios for TMT",
            "bioanalyst": "prot_de"},
         "blocked": {
            "test": "moderated t with the pairing unit (donor, mouse, culture) as a blocking factor (additive fixed "
                    "effect)",
            "when": "each donor/culture measured in the compared groups; a pairing written as numbers is still a "
                    "factor, not a numeric covariate",
            "alternatives": "a random block effect (limma duplicateCorrelation) when many blocks hold one group only",
            "bioanalyst": "prot_de(block=...)"}},
        ["normalising engine-normalised values again (MaxLFQ, DIA-NN)",
         "imputed values treated as measured", "plain t-tests at n = 3",
         "missing-not-at-random values ignored",
         "repeated injections of one sample counted as replicates, or grouped into cultures by run order",
         "a pairing factor entered as a numeric covariate"],
        "prot_de (limma-trend, BH); prot_missingness; imputation only on request, with DE re-run without it and "
        "imputation-dependent hits flagged; prot_load replicate_of averages technical runs (log2) per biological "
        "sample; block = an additive factor (a pairing given as a numeric covariate is flagged); prot_lookup reads "
        "named proteins (or why they were not tested).",
        ["no model that uses the missing-value pattern itself",
         "no random block effect (limma duplicateCorrelation)"],
        ["Kammers 2015", "Smyth 2004", "Lazar 2016", "Cox 2014", "Demichev 2020", "Valikangas 2018",
         "Tyanova 2016"]),
    "elisa": _assay(
        "ELISA", "3.5",
        "the biological sample; replicate wells are technical (use their mean)", "two_group",
        {"standard_curve": {
            "test": "weighted 4PL (5PL when clearly asymmetric); LLOQ-ULOQ from back-calculated recovery and CV",
            "when": "always; samples outside the quantifiable range are <LLOQ / >ULOQ, never extrapolated",
            "alternatives": "",
            "bioanalyst": "elisa_analyze"}},
        ["extrapolating beyond the standards", "linear fits on sigmoid curves", "wells as replicates",
         "<LLOQ samples replaced by LLOQ/2 or dropped silently", "concentrations tested on the raw scale"],
        "elisa_analyze fits a 4PL and stores <LLOQ / >ULOQ as text; compare_groups tests concentrations (transform "
        "log10 for the log scale) and handles <LLOQ / >ULOQ samples with censored (rank by default, tobit for a "
        "censored normal model with a likelihood-ratio p and Wald CIs, half_lloq with a sensitivity check, or exclude "
        "with a warning). " + _LOG,
        ["the Tobit model (independent groups, or paired / repeated designs with a random intercept per subject) "
         "assumes normal values (on the log scale with a log transform) below the LLOQ, which the data cannot check; "
         "no random slopes or crossed random effects with censored values"],
        ["Findlay 2007", "Gottschalk 2005", "ICH M10", "Helsel 2006", "Lubin 2004", "Tobin 1958"]),
    "multiplex": _assay(
        "Multiplex bead assays (Luminex, MSD, LEGENDplex)", "3.6",
        "the biological sample; per analyte as for ELISA", "two_group",
        {"per_analyte": {
            "test": "per analyte on log concentration (Welch / ANOVA / paired), BH across analytes",
            "when": "group differences per analyte; plate as a block or random effect when samples span plates",
            "alternatives": "MFI with a mixed model that adjusts for plate",
            "bioanalyst": "multiplex_compare_groups"}},
        ["20-40 analytes tested at 0.05 without correction", "extrapolated concentrations", "low bead counts ignored",
         "plate confounded with group"],
        "multiplex_analyze (4PL / 5PL by F-test, quantifiable range, bead-count / hook / blank checks); "
        "multiplex_compare_groups runs compare_groups per analyte (any design, transform, censored values ranked by "
        "default or modelled with censored='tobit') and adjusts p across analytes (BH by default, Holm option), "
        "stored as p_adj.",
        ["no plate block or random effect when samples span plates"],
        ["Breen 2015", "Findlay 2007", "Benjamini 1995", "Helsel 2006"]),
    "platereader": _assay(
        "Plate reader (absorbance, fluorescence, luminescence)", "3.7-3.8",
        "the independent experiment (separate plating, transfection or day); wells are technical", "paired",
        {"dose_response": {
            "test": "4PL on log concentration; IC50 / EC50 with CI on the log scale; relative vs absolute IC50 stated",
            "when": "concentration-response; compare compounds by log IC50 from independent experiments",
            "alternatives": "shared-parameter fit with an F-test within one experiment (within-plate noise only)",
            "bioanalyst": "plate_dose_response"},
         "assay_quality": {
             "test": "Z' from positive and negative controls (>= 0.5 excellent)",
             "when": "screens and any assay with both controls",
             "alternatives": "robust Z' (median, MAD)",
             "bioanalyst": "plate_qc"}},
        ["n = wells", "each plate normalised to its control, then tested against exactly 100%",
         "IC50 from a curve with no plateau", "IC50s averaged on the linear scale", "edge effects"],
        "plate_qc, plate_reporter, plate_protein_quant (no extrapolation), plate_dose_response (4PL, relative and "
        "absolute IC50 with CI, out-of-range IC50 as text), plate_kinetic; outlier wells only proposed.",
        ["no built-in comparison of experiments as blocks: use compare_groups design 'paired' with the experiment as "
         "subject", "no built-in test of IC50 differences across experiments"],
        ["Zhang 1999", "Malo 2006", "Motulsky 2006", "Sebaugh 2011", "Ritz 2015"]),
    "qpcr": _assay(
        "qPCR", "3.9",
        "the biological sample (animal, donor, independent culture); technical wells are averaged", "two_group",
        {"relative_expression": {
            "test": "test dCq (efficiency-scaled, log2 scale); report 2^-ddCq with a CI back-transformed from the "
                    "dCq difference",
            "when": "relative expression with validated reference genes (geometric mean of several stable genes)",
            "alternatives": "Pfaffl when efficiencies are outside 90-110%; paired test on dCq for paired designs",
            "bioanalyst": "qpcr_relative_expression; paired: compare_groups(value_id='qpcr/<target>/{sample}/dct', "
                          "design='paired')"}},
        ["t-tests on 2^-ddCq (skewed; control fixed at 1)", "wells as replicates",
         "one unvalidated reference gene that changes with treatment", "NTC amplification ignored"],
        "qpcr_relative_expression (Livak / Pfaffl / qbase, error propagation, group test on dCq), "
        "qpcr_reference_stability (geNorm, NormFinder), melt, NTC and standard-curve checks.",
        ["the qPCR tool's own group test is unpaired"],
        ["Bustin 2009", "Bustin 2025", "Livak 2001", "Pfaffl 2001", "Yuan 2006", "Vandesompele 2002",
         "Andersen 2004", "Hellemans 2007", "Taylor 2019"]),
    "westernblot": _assay(
        "Western blot", "3.10",
        "the biological sample (an independent lysate); the same lysate on another blot is technical", "two_group",
        {"normalized_ratio": {
            "test": "log ratio (target / total protein or loading control, relative to control); one-sample test of "
                    "the log ratio against 0 when the control is fixed at 1, or a mixed model with blot as a random "
                    "effect",
            "when": "bands inside the linear range, no saturation",
            "alternatives": "normalise replicates by the sum across lanes instead of a fixed control lane",
            "bioanalyst": "wb_normalize, wb_summarize, then compare_groups"}},
        ["saturated bands", "housekeeping proteins that change with treatment", "n = lanes",
         "ratios to a control fixed at 1 tested with a two-sample t-test"],
        "wb_quantify (saturation blocks), wb_linear_range, wb_total_protein, wb_normalize (relative to control "
        "lanes), wb_summarize (per sample across blots; replicate= averages each biological replicate's lanes and "
        "blots first and counts biological replicates; wb.blots_as_replicates warns when technical repeats are "
        "counted as replicates).",
        ["no log-ratio one-sample or mixed-model test is built in"],
        ["Taylor 2013", "Pillai-Kastoori 2020", "Aldridge 2008", "Degasperi 2014"]),
    "gel": _assay(
        "DNA gel", "3.11",
        "the animal or sample (genotypes); the independent sample for band intensities", "genotype_ratio",
        {"genotype_ratio": {
            "test": "chi-square goodness of fit against Mendelian ratios; exact multinomial / binomial for small "
                    "numbers",
            "when": "genotype counts from a cross",
            "alternatives": "",
            "bioanalyst": "gel_genotype (counts), then ratio_test (chi-square or exact multinomial, Wilson and "
                          "Goodman CIs)"}},
        ["genotypes called from an assumed ladder", "8-bit / JPEG intensities used quantitatively",
         "spliced or duplicated lanes"],
        "gel_detect_lanes, gel_detect_bands, gel_ladder (sourced ladders), gel_genotype, gel_digest; 8-bit images "
        "flagged as non-quantitative.",
        ["band intensities from gels are not tested"],
        ["Rossner 2004", "Bik 2016", "Cochran 1954", "Wilson 1927", "Goodman 1965"]),
    "ihc": _assay(
        "IF / IHC image quantification", "3.12",
        "the animal or donor; cells are nested in fields, fields in sections, sections in animals", "two_group",
        {},
        ["n = cells or fields", "'representative' fields chosen by eye", "thresholds set per group",
         "saturated pixels", "border objects over-counted"],
        "ihc_summarize gives one value per sample and pools tiles per animal (group_by); counting-frame densities; "
        "per-image QC; compare_groups on per-animal values.",
        ["no cell-level mixed model"],
        ["Aarts 2014", "Galbraith 2010", "Eisner 2021", "Gundersen 1977", "Dunn 2011", "Lee 2018", "Senft 2023",
         "Lord 2020"]),
    "ihc3d": _assay(
        "3-D image stacks", "3.13",
        "the animal (or independent sample); objects are nested in stacks, stacks in animals", "two_group", {},
        ["objects cut by the stack border counted", "volumes without the z step", "objects as replicates"],
        "ihc3d_segment, ihc3d_measure, ihc3d_count_spots, ihc3d_summarize; counting-frame density; border objects "
        "counted separately.",
        ["no object-level mixed model"],
        ["Sterio 1984", "Gundersen 1977", "Aarts 2014"]),
    "calcium": _assay(
        "Calcium imaging", "3.14",
        "the animal (in vivo) or the independently prepared slice / culture; ROIs are nested in fields and sessions",
        "two_group",
        {"responders": {
            "test": "per-ROI responder tests (Wilcoxon over trials, FDR across ROIs)",
            "when": "describing which cells respond; not a group comparison",
            "alternatives": "the fraction of responders per animal as a proportion (logit / binomial model)",
            "bioanalyst": "calcium_stimulus"}},
        ["n = ROIs", "ROIs from all animals pooled into one distribution (e.g. Kolmogorov-Smirnov)",
         "kinetics reported without a frame rate"],
        "calcium_events, calcium_stimulus (responders, FDR across ROIs), calcium_summarize per sample; compare_groups "
        "on calcium/sample/{sample}/<metric>.",
        ["no ROI-level mixed model"],
        ["Yu 2022", "Aarts 2014", "Galbraith 2010"]),
    "survival": _assay(
        "Survival", "3.15",
        "the animal or patient (randomise across cages)", "km_logrank",
        {"km_logrank": {
            "test": "Kaplan-Meier with CIs and numbers at risk; log-rank (stratified if needed; Holm pairwise)",
            "when": "comparing survival curves",
            "alternatives": "restricted mean survival time when hazards are not proportional",
            "bioanalyst": "survival_km"},
         "rmst": {
             "test": "restricted mean survival time up to tau (area under the KM curve), difference and ratio with CIs",
             "when": "hazards not proportional, curves cross, or an absolute effect in time units is wanted; fix tau "
                     "in advance",
             "alternatives": "the curves and survival at fixed times",
             "bioanalyst": "survival_rmst"},
         "cox": {
             "test": "Cox proportional hazards (HR with CI) and a proportional-hazards test on Schoenfeld residuals",
             "when": "hazard ratios, covariates; about 10 events per covariate (5-9 often acceptable)",
             "alternatives": "RMST or the curves when PH is violated",
             "bioanalyst": "survival_cox"}},
        ["censoring coded backwards", "censored animals dropped", "t-tests on survival times",
         "survival compared at one chosen time point", "one HR reported when hazards cross"],
        "survival_km (KM, log CIs, medians, numbers at risk, log-rank, stratified, Holm pairwise), survival_cox (Efron "
        "ties, HR, PH test), event-coding checks, reverse-KM follow-up, survival_rmst (RMST difference and ratio).",
        ["no flexible parametric (Royston-Parmar) models", "RMST has no small-sample correction"],
        ["Kaplan 1958", "Bland 2004", "Cox 1972", "Grambsch 1994", "Uno 2014", "Royston 2013", "Vittinghoff 2007",
         "Clark 2003", "Schemper 1996"]),
    "tumour": _assay(
        "Tumour growth", "3.16",
        "the animal; volumes over time are repeated measures", "mixed_model",
        {"mixed_model": {
            "test": "mixed model on log volume (group x day, random intercept and slope per animal)",
            "when": "growth over time; uses every measurement",
            "alternatives": "per-animal growth rates compared between groups; time to a volume threshold",
            "bioanalyst": "tumour_mixed_model"},
         "growth_rate": {
             "test": "per-animal log-linear growth rate, compared with a two-group or multi-group test",
             "when": "a simple, robust summary per animal (rate-based T/C needs fewer animals)",
             "alternatives": "",
             "bioanalyst": "tumour_growth, then compare_groups(value_id='tumour/animal/{sample}/growth_rate')"},
         "tgi": {
             "test": "TGI at a pre-stated day with a bootstrap CI",
             "when": "a single end point named in the protocol",
             "alternatives": "",
             "bioanalyst": "tumour_tgi"}},
        ["a t-test at every day", "late means after humane-endpoint dropouts", "unequal starting volumes",
         "no randomisation by starting volume"],
        "tumour_growth (available and locf views, growth rates, dropouts), tumour_tgi (bootstrap CI, Welch on log "
        "volume with Holm), tumour_mixed_model, tumour_time_to_threshold.",
        ["tumour_mixed_model's t reference uses Satterthwaite degrees of freedom (between-within where they cannot "
         "be computed, e.g. a variance on its boundary); Kenward-Roger is available for compare_groups "
         "(df_method='kenward_roger') but not yet for tumour_mixed_model; the synergy contrasts reuse the "
         "combination term's df"],
        ["Laajala 2012", "Hather 2014", "Workman 2010", "Bates 2015", "Satterthwaite 1946", "Kuznetsova 2017",
         "Kenward 1997"]),
}

ALIASES = {
    "bulk": "bulkrna", "rnaseq": "bulkrna", "rna-seq": "bulkrna", "bulk_rna": "bulkrna",
    "prot": "proteomics", "proteins": "proteomics", "mass_spec": "proteomics", "ms": "proteomics",
    "plate": "platereader", "plate_reader": "platereader", "dose_response": "platereader", "luciferase": "platereader",
    "viability": "platereader",
    "wb": "westernblot", "western": "westernblot", "western_blot": "westernblot", "blot": "westernblot",
    "dna_gel": "gel", "agarose": "gel", "genotyping": "gel",
    "if": "ihc", "immunofluorescence": "ihc", "histology": "ihc", "imaging": "ihc", "images": "ihc",
    "ihc_3d": "ihc3d", "3d": "ihc3d", "zstack": "ihc3d", "z-stack": "ihc3d",
    "calcium_imaging": "calcium", "gcamp": "calcium",
    "kaplan_meier": "survival", "km": "survival", "cox": "survival",
    "tumor": "tumour", "tumor_growth": "tumour", "tumour_growth": "tumour", "xenograft": "tumour",
    "scrnaseq": "scrna", "single_cell": "scrna", "sc": "scrna",
    "luminex": "multiplex", "msd": "multiplex", "legendplex": "multiplex", "cytokines": "multiplex",
    "facs": "flow", "cytometry": "flow", "flow_cytometry": "flow",
    "pcr": "qpcr", "rt-qpcr": "qpcr", "rtqpcr": "qpcr",
    "stats": "general", "study": "general", "": "general",
}

DESIGN_ALIASES = {
    "t": "two_group", "ttest": "two_group", "t-test": "two_group", "welch": "two_group", "two": "two_group",
    "unpaired": "two_group", "mann-whitney": "two_group_rank", "mannwhitney": "two_group_rank",
    "wilcoxon": "paired_rank", "signed_rank": "paired_rank", "anova": "multi_group", "kruskal": "multi_group_rank",
    "kruskal-wallis": "multi_group_rank", "mixed": "repeated", "mixed_model_compare": "repeated",
    "repeated_measures": "repeated", "log-rank": "km_logrank", "logrank": "km_logrank", "km": "km_logrank",
}


def _norm(s):
    return re.sub(r"[\s/]+", "_", str(s or "").strip().lower())


def resolve(assay):
    """The GUIDE key for an assay name, a tool prefix or an alias; ValueError for anything else."""
    a = _norm(assay)
    if a in GUIDE:
        return a
    if a in ALIASES:
        return ALIASES[a]
    head = a.split("_")[0]                    # a tool name: "wb_normalize" -> wb, "bulk_de" -> bulk
    if head in GUIDE:
        return head
    if head in ALIASES:
        return ALIASES[head]
    raise ValueError(f"no statistics guide for {assay!r}; assays are {sorted(GUIDE)}")


def ref(key):
    """'citation. doi:...' (or the citation alone when the source has no DOI)."""
    cite, doi = REFS[key]
    return f"{cite}. doi:{doi}" if doi else cite


def min_rank_p(design, n1, n2=None):
    """The smallest two-sided p a rank test can give with these sample sizes (no ties), or None if not a rank test.
    Mann-Whitney: 2 / C(n1 + n2, n1); Wilcoxon signed-rank with n pairs: 2 / 2^n (capped at 1)."""
    if design == "two_group_rank":
        n2 = n1 if n2 is None else n2
        return min(1.0, 2 / math.comb(int(n1) + int(n2), int(n1)))
    if design == "paired_rank":
        return min(1.0, 2 / 2 ** int(n1))
    return None


def _designs(key):
    return {**GUIDE[key]["designs"], **{k: v for k, v in COMPARE_DESIGNS.items() if k not in GUIDE[key]["designs"]}}


def _pick_design(key, design, paired, groups):
    designs = _designs(key)
    if design:
        d = _norm(design)
        d = DESIGN_ALIASES.get(d, d)
        if d not in designs:
            raise ValueError(f"no design {design!r} for {key}; designs are {sorted(designs)}")
        return d
    if paired:
        return "paired"
    if groups and int(groups) > 2:
        return "multi_group"
    return GUIDE[key]["default_design"]


def _n_warnings(key, design, n, groups):
    out = []
    if n is None:
        return out
    n = int(n)
    unit = "pairs" if design in ("paired", "paired_rank") else "per group"
    if design in COMPARE_DESIGNS:
        if n < 3:
            out.append(f"{n} {unit}: fewer than 3 biological replicates, so no test (BioAnalyst blocks it); show "
                       "the values and call the result preliminary.")
        elif n <= SMALL_N:
            out.append(f"{n} {unit} is small: report the effect with its 95% CI, do not claim 'no difference', "
                       "and do not rely on a normality test.")
        p = min_rank_p(design, n)
        if p is not None and p >= 0.05:
            what = f"{n} vs {n}" if design == "two_group_rank" else f"{n} pairs"
            out.append(f"A rank test with {what} cannot reach p < 0.05 (smallest possible p = {p:.3g}); use the "
                       "parametric design or a permutation test, or more replicates.")
    elif key in ("bulkrna", "proteomics", "scrna"):
        if n < 2:
            out.append("fewer than 2 samples per group: no differential test is possible.")
        elif n < 6:
            out.append(f"{n} per group: the test runs, but mainly large fold changes will be found; at least 6 per "
                       "group is recommended for bulk RNA-seq (Schurch 2016).")
        if key == "bulkrna" and n <= 4:
            out.append("With <= 4 per group BioAnalyst uses edgeR's quasi-likelihood F-test, which keeps the FDR with "
                       "few replicates.")
    elif key == "survival" and n < 10:
        out.append(f"{n} animals per group: few events; a Cox model supports about one covariate per 10 events "
                   "(Vittinghoff 2007).")
    return out


def _topics(question):
    q = str(question or "").lower()
    return [(name, t) for name, t in TOPICS.items() if q and re.search(t["keywords"], q)]


def advice(assay, design=None, n=None, paired=None, groups=None, question=None):
    """The recommendation for an assay (and optionally a design, n per group, pairing, number of groups and a question
    in words) as a dict; "sentence" says it in one paragraph. ValueError for an unknown assay or design."""
    key = resolve(assay)
    g = GUIDE[key]
    d = _pick_design(key, design, paired, groups)
    spec = _designs(key)[d]
    warnings = _n_warnings(key, d, n, groups)
    if paired and d in ("two_group", "two_group_rank", "multi_group", "multi_group_rank"):
        warnings.append("The data are paired: an unpaired design ignores the pairing and loses power; use 'paired' "
                        "(or 'repeated' for more than two conditions).")
    if groups and int(groups) > 2 and d in ("two_group", "two_group_rank", "paired", "paired_rank"):
        warnings.append(f"{groups} groups: a two-group test per pair inflates false positives; use 'multi_group' (or "
                        "'repeated' for paired data), or adjust with Holm.")
    notes = [{"topic": name, "advice": t["advice"], "refs": [ref(r) for r in t["refs"]]}
             for name, t in _topics(question)]
    refs = list(dict.fromkeys(g["refs"] + [r for _, t in _topics(question) for r in t["refs"]]))
    sentence = (f"{g['name']}: the unit of replication is {g['unit']}. Design '{d}': {spec['test']} "
                f"({spec['when']}). In BioAnalyst: {spec['bioanalyst']}."
                + (f" Alternatives: {spec['alternatives']}." if spec.get("alternatives") else "")
                + (" " + " ".join(warnings) if warnings else ""))
    return {"assay": key, "name": g["name"], "unit": g["unit"], "design": d, "test": spec["test"],
            "when": spec["when"], "alternatives": spec.get("alternatives", ""), "bioanalyst": spec["bioanalyst"],
            "designs": sorted(_designs(key)), "warnings": warnings, "notes": notes, "pitfalls": g["pitfalls"],
            "today": g["today"], "gaps": g["gaps"], "refs": [ref(r) for r in refs],
            "guide": f"{GUIDE_DOC} section {g['section']}", "sentence": sentence}


# Sources: the reference list of docs/STATISTICS-GUIDE.md (checked for authors, year, journal and DOI).
REFS = {
    'Aarts 2014': (
        'Aarts E, Verhage M, Veenvliet JV, Dolan CV, van der Sluis S. A solution to dependency: using multilevel '
        'analysis to accommodate nested data. Nat Neurosci 17:491-496',
        '10.1038/nn.3648'),
    'Aarts 2015': (
        'Aarts E, Dolan CV, Verhage M, van der Sluis S. Multilevel analysis quantifies variation in the '
        'experimental effect while optimizing power and preventing false positives. BMC Neurosci 16:94',
        '10.1186/s12868-015-0228-5'),
    'Al-Marzouki 2005': (
        'Al-Marzouki S, Evans S, Marshall T, Roberts I. Are these data real? Statistical methods for the '
        'detection of data fabrication in clinical trials. BMJ 331:267-270',
        '10.1136/bmj.331.7511.267'),
    'Aldridge 2008': (
        'Aldridge GM, Podrebarac DM, Greenough WT, Weiler IJ. The use of total protein stains as loading '
        'controls: an alternative to high-abundance single-protein controls in semi-quantitative immunoblotting. '
        'J Neurosci Methods 172:250-254',
        '10.1016/j.jneumeth.2008.05.003'),
    'Altman 1995': (
        'Altman DG, Bland JM. Absence of evidence is not evidence of absence. BMJ 311:485',
        '10.1136/bmj.311.7003.485'),
    'Altman 2005': (
        'Altman DG, Bland JM. Standard deviations and standard errors. BMJ 331:903',
        '10.1136/bmj.331.7521.903'),
    'Andersen 2004': (
        'Andersen CL, Jensen JL, Orntoft TF. Normalization of real-time quantitative reverse transcription-PCR '
        'data: a model-based variance estimation approach to identify genes suited for normalization, applied to '
        'bladder and colon cancer data sets. Cancer Res 64:5245-5250',
        '10.1158/0008-5472.CAN-04-0496'),
    'Bates 2015': (
        'Bates D, Machler M, Bolker B, Walker S. Fitting linear mixed-effects models using lme4. J Stat Softw '
        '67(1):1-48',
        '10.18637/jss.v067.i01'),
    'Bender 2001': (
        'Bender R, Lange S. Adjusting for multiple testing - when and how? J Clin Epidemiol 54:343-349',
        '10.1016/S0895-4356(00)00314-0'),
    'Benjamini 1995': (
        'Benjamini Y, Hochberg Y. Controlling the false discovery rate: a practical and powerful approach to '
        'multiple testing. J R Stat Soc B 57:289-300',
        '10.1111/j.2517-6161.1995.tb02031.x'),
    'Bik 2016': (
        'Bik EM, Casadevall A, Fang FC. The prevalence of inappropriate image duplication in biomedical research '
        'publications. mBio 7(3):e00809-16',
        '10.1128/mBio.00809-16'),
    'Bland 2004': (
        'Bland JM, Altman DG. The logrank test. BMJ 328:1073',
        '10.1136/bmj.328.7447.1073'),
    'Breen 2015': (
        'Breen EJ, Polaskova V, Khan A. Bead-based multiplex immuno-assays for cytokines, chemokines, growth '
        'factors and other analytes: median fluorescence intensities versus their derived absolute concentration '
        'values for statistical analysis. Cytokine 71:188-198',
        '10.1016/j.cyto.2014.10.030'),
    'Brown 2017': (
        'Brown NJL, Heathers JAJ. The GRIM test: a simple technique detects numerous anomalies in the reporting '
        'of results in psychology. Soc Psychol Personal Sci 8:363-369',
        '10.1177/1948550616673876'),
    'Bustin 2009': (
        'Bustin SA, Benes V, Garson JA, Hellemans J, Huggett J, et al. The MIQE guidelines: minimum information '
        'for publication of quantitative real-time PCR experiments. Clin Chem 55:611-622',
        '10.1373/clinchem.2008.112797'),
    'Bustin 2025': (
        'Bustin SA, et al. MIQE 2.0: revision of the minimum information for publication of quantitative '
        'real-time PCR experiments guidelines. Clin Chem 71:634-651',
        '10.1093/clinchem/hvaf043'),
    'Button 2013': (
        'Button KS, Ioannidis JPA, Mokrysz C, Nosek BA, Flint J, Robinson ESJ, Munafo MR. Power failure: why '
        'small sample size undermines the reliability of neuroscience. Nat Rev Neurosci 14:365-376',
        '10.1038/nrn3475'),
    'Carlisle 2017': (
        'Carlisle JB. Data fabrication and other reasons for non-random sampling in 5087 randomised, controlled '
        'trials in anaesthetic and general medical journals. Anaesthesia 72:944-952',
        '10.1111/anae.13938'),
    'Chen 2016': (
        'Chen Y, Lun ATL, Smyth GK. From reads to genes to pathways: differential expression analysis of RNA-Seq '
        'experiments using Rsubread and the edgeR quasi-likelihood pipeline. F1000Research 5:1438',
        '10.12688/f1000research.8987.2'),
    'Clark 2003': (
        'Clark TG, Bradburn MJ, Love SB, Altman DG. Survival analysis part I: basic concepts and first analyses. '
        'Br J Cancer 89:232-238',
        '10.1038/sj.bjc.6601118'),
    'Cossarizza 2019': (
        'Cossarizza A, Chang HD, Radbruch A, et al. Guidelines for the use of flow cytometry and cell sorting in '
        'immunological studies (second edition). Eur J Immunol 49:1457-1973',
        '10.1002/eji.201970107'),
    'Cox 1972': (
        'Cox DR. Regression models and life-tables. J R Stat Soc B 34:187-220',
        '10.1111/j.2517-6161.1972.tb00899.x'),
    'Cox 2014': (
        'Cox J, Hein MY, Luber CA, Paron I, Nagaraj N, Mann M. Accurate proteome-wide label-free quantification '
        'by delayed normalization and maximal peptide ratio extraction, termed MaxLFQ. Mol Cell Proteomics '
        '13:2513-2526',
        '10.1074/mcp.M113.031591'),
    'Crowell 2020': (
        'Crowell HL, Soneson C, Germain PL, Calini D, Collin L, Raposo C, Malhotra D, Robinson MD. muscat detects '
        'subpopulation-specific state transitions from multi-sample multi-condition single-cell transcriptomics '
        'data. Nat Commun 11:6077',
        '10.1038/s41467-020-19894-4'),
    'Cumming 2007': (
        'Cumming G, Fidler F, Vaux DL. Error bars in experimental biology. J Cell Biol 177:7-11',
        '10.1083/jcb.200611141'),
    'Cochran 1954': (
        'Cochran WG. Some methods for strengthening the common chi-square tests. Biometrics 10:417-451',
        '10.2307/3001616'),
    'Degasperi 2014': (
        'Degasperi A, Birtwistle MR, Volinsky N, Rauch J, Kolch W, Kholodenko BN. Evaluating strategies to '
        'normalise biological replicates of Western blot data. PLoS One 9:e87293',
        '10.1371/journal.pone.0087293'),
    'Delacre 2017': (
        "Delacre M, Lakens D, Leys C. Why psychologists should by default use Welch's t-test instead of Student's "
        't-test. Int Rev Soc Psychol 30:92-101',
        '10.5334/irsp.82'),
    'Demichev 2020': (
        'Demichev V, Messner CB, Vernardis SI, Lilley KS, Ralser M. DIA-NN: neural networks and interference '
        'correction enable deep proteome coverage in high throughput. Nat Methods 17:41-44',
        '10.1038/s41592-019-0638-x'),
    'Dunn 1964': (
        'Dunn OJ. Multiple comparisons using rank sums. Technometrics 6:241-252',
        '10.1080/00401706.1964.10490181'),
    'Dunn 2011': (
        'Dunn KW, Kamocka MM, McDonald JH. A practical guide to evaluating colocalization in biological '
        'microscopy. Am J Physiol Cell Physiol 300:C723-C742',
        '10.1152/ajpcell.00462.2010'),
    'Eisner 2021': (
        'Eisner DA. Pseudoreplication in physiology: more means less. J Gen Physiol 153:e202012826',
        '10.1085/jgp.202012826'),
    'Ernst 2004': (
        'Ernst MD. Permutation methods: a basis for exact inference. Stat Sci 19:676-685',
        '10.1214/088342304000000396'),
    'Fay 2010': (
        'Fay MP, Proschan MA. Wilcoxon-Mann-Whitney or t-test? On assumptions for hypothesis tests and multiple '
        'interpretations of decision rules. Stat Surv 4:1-39',
        '10.1214/09-SS051'),
    'Festing 2002': (
        'Festing MFW, Altman DG. Guidelines for the design and statistical analysis of experiments using '
        'laboratory animals. ILAR J 43:244-258',
        '10.1093/ilar.43.4.244'),
    'Findlay 2007': (
        'Findlay JWA, Dillard RF. Appropriate calibration curve fitting in ligand binding assays. AAPS J '
        '9:E260-E267',
        '10.1208/aapsj0902029'),
    'Galbraith 2010': (
        'Galbraith S, Daniel JA, Vissel B. A study of clustered data and approaches to its analysis. J Neurosci '
        '30:10601-10608',
        '10.1523/JNEUROSCI.0362-10.2010'),
    'Gelman 2014': (
        'Gelman A, Loken E. The statistical crisis in science. Am Sci 102:460',
        '10.1511/2014.111.460'),
    'Goodman 1965': (
        'Goodman LA. On simultaneous confidence intervals for multinomial proportions. Technometrics 7:247-254',
        '10.2307/1266673'),
    'Gottschalk 2005': (
        'Gottschalk PG, Dunn JR. The five-parameter logistic: a characterization and comparison with the '
        'four-parameter logistic. Anal Biochem 343:54-65',
        '10.1016/j.ab.2005.04.035'),
    'Grambsch 1994': (
        'Grambsch PM, Therneau TM. Proportional hazards tests and diagnostics based on weighted residuals. '
        'Biometrika 81:515-526',
        '10.1093/biomet/81.3.515'),
    'Gundersen 1977': (
        'Gundersen HJG. Notes on the estimation of the numerical density of arbitrary profiles: the edge effect. '
        'J Microsc 111:219-223',
        '10.1111/j.1365-2818.1977.tb00062.x'),
    'Hather 2014': (
        'Hather G, Liu R, Bandi S, Mettetal J, Manfredi M, Shyu WC, Donelan J, Chakravarty A. Growth rate '
        'analysis and efficient experimental design for tumor xenograft studies. Cancer Inform 13(Suppl 4):65-72',
        '10.4137/CIN.S13974'),
    'Hellemans 2007': (
        'Hellemans J, Mortier G, De Paepe A, Speleman F, Vandesompele J. qBase relative quantification framework '
        'and software for management and automated analysis of real-time quantitative PCR data. Genome Biol 8:R19',
        '10.1186/gb-2007-8-2-r19'),
    'Helsel 2006': (
        'Helsel DR. Fabricating data: how substituting values for nondetects can ruin results, and what can be '
        'done about it. Chemosphere 65:2434-2439',
        '10.1016/j.chemosphere.2006.04.051'),
    'Heumos 2023': (
        'Heumos L, Schaar AC, et al. Best practices for single-cell analysis across modalities. Nat Rev Genet '
        '24:550-572',
        '10.1038/s41576-023-00586-w'),
    'Holm 1979': (
        'Holm S. A simple sequentially rejective multiple test procedure. Scand J Stat 6:65-70. JSTOR 4615733 (no '
        'DOI)',
        ''),
    'Hurlbert 1984': (
        'Hurlbert SH. Pseudoreplication and the design of ecological field experiments. Ecol Monogr 54:187-211',
        '10.2307/1942661'),
    'ICH M10': (
        'International Council for Harmonisation. M10: Bioanalytical method validation and study sample analysis. '
        'Step 4, 24 May 2022 (a guideline; no DOI)',
        ''),
    'Kammers 2015': (
        'Kammers K, Cole RN, Tiengwe C, Ruczinski I. Detecting significant changes in protein abundance. EuPA '
        'Open Proteom 7:11-19',
        '10.1016/j.euprot.2015.02.002'),
    'Kaplan 1958': (
        'Kaplan EL, Meier P. Nonparametric estimation from incomplete observations. J Am Stat Assoc 53:457-481',
        '10.1080/01621459.1958.10501452'),
    'Keene 1995': (
        'Keene ON. The log transformation is special. Stat Med 14:811-819',
        '10.1002/sim.4780140810'),
    'Kenward 1997': (
        'Kenward MG, Roger JH. Small sample inference for fixed effects from restricted maximum likelihood. '
        'Biometrics 53:983-997',
        '10.2307/2533558'),
    'Kuznetsova 2017': (
        'Kuznetsova A, Brockhoff PB, Christensen RHB. lmerTest package: tests in linear mixed effects models. J Stat '
        'Softw 82(13):1-26',
        '10.18637/jss.v082.i13'),
    'Laajala 2012': (
        'Laajala TD, Corander J, Saarinen NM, et al. Improved statistical modeling of tumor growth and treatment '
        'effect in preclinical animal studies with highly heterogeneous responses in vivo. Clin Cancer Res '
        '18:4385-4396',
        '10.1158/1078-0432.CCR-11-3215'),
    'Lakens 2017': (
        'Lakens D. Equivalence tests: a practical primer for t tests, correlations, and meta-analyses. Soc '
        'Psychol Personal Sci 8:355-362',
        '10.1177/1948550617697177'),
    'Law 2014': (
        'Law CW, Chen Y, Shi W, Smyth GK. voom: precision weights unlock linear model analysis tools for RNA-seq '
        'read counts. Genome Biol 15:R29',
        '10.1186/gb-2014-15-2-r29'),
    'Lazar 2016': (
        'Lazar C, Gatto L, Ferro M, Bruley C, Burger T. Accounting for the multiple natures of missing values in '
        'label-free quantitative proteomics data sets to compare imputation strategies. J Proteome Res '
        '15:1116-1125',
        '10.1021/acs.jproteome.5b00981'),
    'Lazic 2010': (
        'Lazic SE. The problem of pseudoreplication in neuroscientific studies: is it affecting your analysis? '
        'BMC Neurosci 11:5',
        '10.1186/1471-2202-11-5'),
    'Lazic 2018': (
        "Lazic SE, Clarke-Williams CJ, Munafo MR. What exactly is 'N' in cell culture and animal experiments? "
        'PLoS Biol 16:e2005282',
        '10.1371/journal.pbio.2005282'),
    'Lee 2008': (
        'Lee JA, Spidlen J, Boyce K, et al. MIFlowCyt: the minimum information about a flow cytometry experiment. '
        'Cytometry A 73:926-930',
        '10.1002/cyto.a.20623'),
    'Lee 2018': (
        "Lee JY, Kitaoka M. A beginner's guide to rigor and reproducibility in fluorescence imaging experiments. "
        'Mol Biol Cell 29:1519-1525',
        '10.1091/mbc.E17-05-0276'),
    'Leek 2010': (
        'Leek JT, Scharpf RB, Bravo HC, et al. Tackling the widespread and critical impact of batch effects in '
        'high-throughput data. Nat Rev Genet 11:733-739',
        '10.1038/nrg2825'),
    'Leys 2013': (
        'Leys C, Ley C, Klein O, Bernard P, Licata L. Detecting outliers: do not use standard deviation around '
        'the mean, use absolute deviation around the median. J Exp Soc Psychol 49:764-766',
        '10.1016/j.jesp.2013.03.013'),
    'Li 2022': (
        'Li Y, Ge X, Peng F, Li W, Li JJ. Exaggerated false positives by popular differential expression methods '
        'when analyzing human population samples. Genome Biol 23:79',
        '10.1186/s13059-022-02648-4'),
    'Livak 2001': (
        'Livak KJ, Schmittgen TD. Analysis of relative gene expression data using real-time quantitative PCR and '
        'the 2^-ΔΔCT method. Methods 25:402-408',
        '10.1006/meth.2001.1262'),
    'Lord 2020': (
        'Lord SJ, Velle KB, Mullins RD, Fritz-Laylin LK. SuperPlots: communicating reproducibility and '
        'variability in cell biology. J Cell Biol 219:e202001064',
        '10.1083/jcb.202001064'),
    'Love 2014': (
        'Love MI, Huber W, Anders S. Moderated estimation of fold change and dispersion for RNA-seq data with '
        'DESeq2. Genome Biol 15:550',
        '10.1186/s13059-014-0550-8'),
    'Lubin 2004': (
        'Lubin JH, Colt JS, Camann D, et al. Epidemiologic evaluation of measurement data in the presence of '
        'detection limits. Environ Health Perspect 112:1691-1696',
        '10.1289/ehp.7199'),
    'Lund 2012': (
        'Lund SP, Nettleton D, McCarthy DJ, Smyth GK. Detecting differential expression in RNA-sequence data '
        'using quasi-likelihood with shrunken dispersion estimates. Stat Appl Genet Mol Biol 11(5):8',
        '10.1515/1544-6115.1826'),
    'Macleod 2021': (
        'Macleod M, Collings AM, Graf C, Kiermer V, Mellor D, Swaminathan S, Sweet D, Vinson V. The MDAR '
        '(Materials Design Analysis Reporting) Framework for transparent reporting in the life sciences. Proc '
        'Natl Acad Sci USA 118:e2103238118',
        '10.1073/pnas.2103238118'),
    'Makin 2019': (
        'Makin TR, Orban de Xivry JJ. Ten common statistical mistakes to watch out for when writing or reviewing '
        'a manuscript. eLife 8:e48175',
        '10.7554/eLife.48175'),
    'Malo 2006': (
        'Malo N, Hanley JA, Cerquozzi S, Pelletier J, Nadon R. Statistical practice in high-throughput screening '
        'data analysis. Nat Biotechnol 24:167-175',
        '10.1038/nbt1186'),
    'Motulsky 2006': (
        'Motulsky HJ, Brown RE. Detecting outliers when fitting data with nonlinear regression - a new method '
        'based on robust nonlinear regression and the false discovery rate. BMC Bioinformatics 7:123',
        '10.1186/1471-2105-7-123'),
    'Nakagawa 2007': (
        'Nakagawa S, Cuthill IC. Effect size, confidence interval and statistical significance: a practical guide '
        'for biologists. Biol Rev 82:591-605',
        '10.1111/j.1469-185X.2007.00027.x'),
    'Nieuwenhuis 2011': (
        'Nieuwenhuis S, Forstmann BU, Wagenmakers EJ. Erroneous analyses of interactions in neuroscience: a '
        'problem of significance. Nat Neurosci 14:1105-1107',
        '10.1038/nn.2886'),
    "O'Hara 2010": (
        "O'Hara RB, Kotze DJ. Do not log-transform count data. Methods Ecol Evol 1:118-122",
        '10.1111/j.2041-210X.2010.00021.x'),
    'Percie du Sert 2020': (
        'Percie du Sert N, Hurst V, Ahluwalia A, et al. The ARRIVE guidelines 2.0: updated guidelines for '
        'reporting animal research. PLoS Biol 18:e3000410',
        '10.1371/journal.pbio.3000410'),
    'Pfaffl 2001': (
        'Pfaffl MW. A new mathematical model for relative quantification in real-time RT-PCR. Nucleic Acids Res '
        '29:e45',
        '10.1093/nar/29.9.e45'),
    'Phipson 2022': (
        'Phipson B, Sim CB, Porrello ER, Hewitt AW, Powell J, Oshlack A. propeller: testing for differences in '
        'cell type proportions in single cell data. Bioinformatics 38:4720-4726',
        '10.1093/bioinformatics/btac582'),
    'Pillai-Kastoori 2020': (
        'Pillai-Kastoori L, Schutz-Geschwender AR, Harford JA. A systematic approach to quantitative Western blot '
        'analysis. Anal Biochem 593:113608',
        '10.1016/j.ab.2020.113608'),
    'Ritchie 2015': (
        'Ritchie ME, Phipson B, Wu D, Hu Y, Law CW, Shi W, Smyth GK. limma powers differential expression '
        'analyses for RNA-sequencing and microarray studies. Nucleic Acids Res 43:e47',
        '10.1093/nar/gkv007'),
    'Ritz 2015': (
        'Ritz C, Baty F, Streibig JC, Gerhard D. Dose-response analysis using R. PLoS One 10:e0146021',
        '10.1371/journal.pone.0146021'),
    'Robinson 2010': (
        'Robinson MD, McCarthy DJ, Smyth GK. edgeR: a Bioconductor package for differential expression analysis '
        'of digital gene expression data. Bioinformatics 26:139-140',
        '10.1093/bioinformatics/btp616'),
    'Rochon 2012': (
        'Rochon J, Gondan M, Kieser M. To test or not to test: preliminary assessment of normality when comparing '
        'two independent samples. BMC Med Res Methodol 12:81',
        '10.1186/1471-2288-12-81'),
    'Roederer 2008': (
        'Roederer M. How many events is enough? Are you positive? Cytometry A 73:384-385',
        '10.1002/cyto.a.20549'),
    'Rossner 2004': (
        "Rossner M, Yamada KM. What's in a picture? The temptation of image manipulation. J Cell Biol 166:11-15",
        '10.1083/jcb.200406019'),
    'Royston 2013': (
        'Royston P, Parmar MKB. Restricted mean survival time: an alternative to the hazard ratio for the design and '
        'analysis of randomized trials with a time-to-event outcome. BMC Med Res Methodol 13:152',
        '10.1186/1471-2288-13-152'),
    'Ruxton 2006': (
        "Ruxton GD. The unequal variance t-test is an underused alternative to Student's t-test and the "
        'Mann-Whitney U test. Behav Ecol 17:688-690',
        '10.1093/beheco/ark016'),
    'Schemper 1996': (
        'Schemper M, Smith TL. A note on quantifying follow-up in studies of failure time. Control Clin Trials '
        '17:343-346',
        '10.1016/0197-2456(96)00075-X'),
    'Schurch 2016': (
        'Schurch NJ, et al. How many biological replicates are needed in an RNA-seq experiment and which '
        'differential expression tool should you use? RNA 22:839-851',
        '10.1261/rna.053959.115'),
    'Sebaugh 2011': (
        'Sebaugh JL. Guidelines for accurate EC50/IC50 estimation. Pharm Stat 10:128-134',
        '10.1002/pst.426'),
    'Satterthwaite 1946': (
        'Satterthwaite FE. An approximate distribution of estimates of variance components. Biometrics Bulletin '
        '2:110-114',
        '10.2307/3002019'),
    'Senft 2023': (
        "Senft RA, et al. A biologist's guide to planning and performing quantitative bioimaging experiments. "
        'PLoS Biol 21:e3002167',
        '10.1371/journal.pbio.3002167'),
    'Simmons 2011': (
        'Simmons JP, Nelson LD, Simonsohn U. False-positive psychology: undisclosed flexibility in data '
        'collection and analysis allows presenting anything as significant. Psychol Sci 22:1359-1366',
        '10.1177/0956797611417632'),
    'Smyth 2004': (
        'Smyth GK. Linear models and empirical Bayes methods for assessing differential expression in microarray '
        'experiments. Stat Appl Genet Mol Biol 3:Article3',
        '10.2202/1544-6115.1027'),
    'Squair 2021': (
        'Squair JW, Gautier M, Kathe C, et al. Confronting false discoveries in single-cell differential '
        'expression. Nat Commun 12:5692',
        '10.1038/s41467-021-25960-2'),
    'Sterio 1984': (
        'Sterio DC. The unbiased estimation of number and sizes of arbitrary particles using the disector. J '
        'Microsc 134:127-136',
        '10.1111/j.1365-2818.1984.tb02501.x'),
    'Taylor 2013': (
        'Taylor SC, Berkelman T, Yadav G, Hammond M. A defined methodology for reliable quantification of Western '
        'blot data. Mol Biotechnol 55:217-226',
        '10.1007/s12033-013-9672-6'),
    'Taylor 2019': (
        'Taylor SC, Nadeau K, Abbasi M, Lachance C, Nguyen M, Fenrich J. The ultimate qPCR experiment: producing '
        'publication quality, reproducible data the first time. Trends Biotechnol 37:761-774',
        '10.1016/j.tibtech.2018.12.002'),
    'Tobin 1958': (
        'Tobin J. Estimation of relationships for limited dependent variables. Econometrica 26:24-36',
        '10.2307/1907382'),
    'Tyanova 2016': (
        'Tyanova S, Temu T, Sinitcyn P, et al. The Perseus computational platform for comprehensive analysis of '
        '(prote)omics data. Nat Methods 13:731-740',
        '10.1038/nmeth.3901'),
    'Uno 2014': (
        'Uno H, Claggett B, Tian L, et al. Moving beyond the hazard ratio in quantifying the between-group '
        'difference in survival analysis. J Clin Oncol 32:2380-2385',
        '10.1200/JCO.2014.55.2208'),
    'Valikangas 2018': (
        'Valikangas T, Suomi T, Elo LL. A systematic evaluation of normalization methods in quantitative '
        'label-free proteomics. Brief Bioinform 19:1-11',
        '10.1093/bib/bbw095'),
    'Vandesompele 2002': (
        'Vandesompele J, De Preter K, Pattyn F, Poppe B, Van Roy N, De Paepe A, Speleman F. Accurate '
        'normalization of real-time quantitative RT-PCR data by geometric averaging of multiple internal control '
        'genes. Genome Biol 3:research0034',
        '10.1186/gb-2002-3-7-research0034'),
    'Vittinghoff 2007': (
        'Vittinghoff E, McCulloch CE. Relaxing the rule of ten events per variable in logistic and Cox '
        'regression. Am J Epidemiol 165:710-718',
        '10.1093/aje/kwk052'),
    'Warton 2011': (
        'Warton DI, Hui FKC. The arcsine is asinine: the analysis of proportions in ecology. Ecology 92:3-10',
        '10.1890/10-0340.1'),
    'Wasserstein 2016': (
        "Wasserstein RL, Lazar NA. The ASA's statement on p-values: context, process, and purpose. Am Stat "
        '70:129-133',
        '10.1080/00031305.2016.1154108'),
    'Weissgerber 2015': (
        'Weissgerber TL, Milic NM, Winham SJ, Garovic VD. Beyond bar and line graphs: time for a new data '
        'presentation paradigm. PLoS Biol 13:e1002128',
        '10.1371/journal.pbio.1002128'),
    'Wilson 1927': (
        'Wilson EB. Probable inference, the law of succession, and statistical inference. J Am Stat Assoc '
        '22:209-212',
        '10.1080/01621459.1927.10502953'),
    'Workman 2010': (
        'Workman P, Aboagye EO, Balkwill F, et al. Guidelines for the welfare and use of animals in cancer '
        'research. Br J Cancer 102:1555-1577',
        '10.1038/sj.bjc.6605642'),
    'Yu 2022': (
        'Yu Z, Guindani M, Grieco SF, Chen L, Holmes TC, Xu X. Beyond t test and ANOVA: applications of '
        'mixed-effects models for more rigorous statistical analysis in neuroscience research. Neuron 110:21-35',
        '10.1016/j.neuron.2021.10.030'),
    'Yuan 2006': (
        'Yuan JS, Reed A, Chen F, Stewart CN. Statistical analysis of real-time PCR data. BMC Bioinformatics 7:85',
        '10.1186/1471-2105-7-85'),
    'Zhang 1999': (
        'Zhang JH, Chung TDY, Oldenburg KR. A simple statistical parameter for use in evaluation and validation '
        'of high throughput screening assays. J Biomol Screen 4:67-73',
        '10.1177/108705719900400206'),
    'Zimmerman 2021': (
        'Zimmerman KD, Espeland MA, Langefeld CD. A practical solution to pseudoreplication bias in single-cell '
        'studies. Nat Commun 12:738',
        '10.1038/s41467-021-21038-1'),
}
