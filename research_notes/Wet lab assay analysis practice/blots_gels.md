# How published studies analyse western blots and DNA agarose gels: practice, errors, reporting, and what BenchAnalyst would need (notes compiled 2026-12-05)

Scope: chemiluminescent and fluorescent/NIR western blots (WB); DNA agarose gels (band sizing, PCR genotyping, restriction digests). The notes compare real practice with BenchAnalyst's current tools. **WB tools:** lane detection, rolling-ball/border background, band integration, normalization to a loading control or total protein, linear-range and saturation checks. **Gel tools:** lane and band detection, ladder matching and fit, smile correction, sizes with uncertainty, genotype calls, digests.

Source-quality notes:
- Every DOI below was resolved against Europe PMC or the publisher during this session.
- Where a claim comes from a search-engine summary rather than a page I read in full, the bullet says so.
- Several key WB methods papers are vendor-affiliated, and the relevant bullets say so: Pillai-Kastoori et al. are LI-COR employees; Taylor and Posch are Bio-Rad.

---

## 1. Western blot: what analysts do with the raw images, and in what order (standard steps vs judgement calls)

### Takeaway
Best-practice papers agree on an order: validate first, then acquire, quantify, normalize, aggregate replicates and report.
1. Validate the antibody and the linear range on a dilution series before the experiment.
2. Acquire images that are not saturated, plus a total-protein image.
3. Define lanes, identify bands by molecular-weight (MW) marker, subtract background, integrate volume.
4. Normalize per lane.
5. Normalize across blots to a common reference sample.
6. Aggregate independent replicates and run statistics on log-scale data.
7. Report uncropped source images and individual data points.

Most steps after acquisition involve judgement: background method and radius, band boundaries, choice of normalizer, which exposure to use, and which blot counts as "representative". These choices can swing the statistical conclusion dramatically.

### Cited Findings

**Validation before the experiment**
- Taylor & Posch (2014) give an explicit workflow:
  - validate antibodies for specificity;
  - determine each antibody's linear dynamic range (LDR) with a ½ dilution series of a pooled sample from all study lysates (starting at 100 µg, over at least 12 dilutions);
  - load at the middle of each antibody's LDR, which may mean diluting samples differently for each antibody;
  - choose the normalization reference;
  - quantify with rolling-disc background and a lane profile;
  - compute normalized density to the loading control (NDL) and fold difference (FD) relative to a pooled control sample in lane 1 of every blot;
  - run stats on the FDs of the biological replicates.
  — [Taylor & Posch 2014, BioMed Res Int, doi:10.1155/2014/361590](https://doi.org/10.1155/2014/361590)
- Most labs load "a random amount of protein … typically between 10 μg and 100 μg … there is typically no scientific basis for choosing this amount." — [Taylor & Posch 2014](https://doi.org/10.1155/2014/361590)
- Once conditions are set, the same paper says not to change "sample load, transfer method, transfer time, antibody dilution, antibody incubation time, or temperature" in later experiments. — [Taylor & Posch 2014](https://doi.org/10.1155/2014/361590)
- Taylor et al. (2013) recommend a 12-dilution, two-fold series from about 80 µg of pooled lysate and a standard curve for each primary antibody, with samples diluted to the curve midpoint. — [Taylor et al. 2013, Mol Biotechnol 55:217–226, doi:10.1007/s12033-013-9672-6](https://doi.org/10.1007/s12033-013-9672-6)
- Pillai-Kastoori, Schutz-Geschwender & Harford (2020, LI-COR authors) frame quantitative WB as a "systematic approach … that incorporates critical validation steps to identify and minimize sources of error and variability throughout the Western blot process." Their scope covers ratiometric analysis, normalization, validation of controls and antibodies, and the combined linear range of target and control.
  - Only the abstract was accessible.
  - — [Pillai-Kastoori et al. 2020, Anal Biochem 593:113608, doi:10.1016/j.ab.2020.113608](https://doi.org/10.1016/j.ab.2020.113608)
- The companion LI-COR handbook gives the operational steps:
  - an "8-12 point, two-fold serial dilution" covering loads above and below the expected sample load;
  - plot signal against load for both target and loading control, and drop high and low points until the linear fit meets a correlation criterion;
  - choose the working load near the median of the *combined* linear range.
  — [LI-COR Normalization Handbook](https://licorbio.com/support/contents/applications/western-blots/normalization-handbook.html)
- McDonough et al. (2015) give a four-point checklist for quantitative immunoblots:
  - sample integrity and handling;
  - antibody specificity shown with clear images, MW markers, positive and negative controls and vendor details;
  - "convincing evidence for linearity of the detection system by assessing signal density as a function of sample loaded";
  - the recognition that "loading control proteins are rarely in the same linear range of detection as the protein of interest", so protein staining of the gel or blot should be considered.
  — [McDonough et al. 2015, Am J Physiol Cell Physiol 308:C426, doi:10.1152/ajpcell.00400.2014](https://doi.org/10.1152/ajpcell.00400.2014)

**Upstream factors that image analysis cannot fix**
- Janes (2015) showed that sample preparation and protocol details change quantitative behaviour:
  - Lysis buffer determined whether cleaved caspase-8 was detected at all (only in Laemmli buffer).
  - Raising transfer-buffer methanol from 10% to 20% shifted several targets from linear detection into hyperbolic saturation.
  — [Janes 2015, Sci Signal 8:rs2, doi:10.1126/scisignal.2005966](https://doi.org/10.1126/scisignal.2005966)

**Ideal signal model and what departures from it mean**
- After background subtraction, quantitative blots should aim for zero-intercept linearity, y = bx.
  - A nonzero intercept indicates a background-subtraction error.
  - Nonlinearity indicates sensitivity or saturation problems.
  - Either one skews fold changes.
  — [Janes 2015](https://doi.org/10.1126/scisignal.2005966)

**Densitometry choices are judgement calls with large effects**
- Gassmann et al. (2009) applied different common densitometry procedures to the *same* blot (correlating Western-blot erythropoietin with RIA values).
  - The resulting p-values ranged from 0.000013 to 0.76.
  - None of 100 recent papers they scanned gave enough information on how blots became statistical values.
  - "the current lack of any definitions in densitometry opens the door to uncontrollable acquisition of any desired p-value."
  — [Gassmann et al. 2009, Electrophoresis 30:1845, doi:10.1002/elps.200800720](https://doi.org/10.1002/elps.200800720)
- Butler et al. (2019) note that background-region choice in Image Studio (top/bottom, left/right or whole border) was changed per protein to avoid counting neighbouring-lane signal or bands 5–10 kDa away as background. The chosen setting was then "kept consistent across all repeats analysing the same protein." — [Butler et al. 2019, BioMed Res Int, doi:10.1155/2019/5214821](https://doi.org/10.1155/2019/5214821)

### Inferences
- **Standard (automatable) steps:**
  - lane finding;
  - band integration;
  - per-lane normalization arithmetic (NDL, then FD to a pooled reference);
  - fitting a dilution series and flagging lanes outside its range;
  - pixel-saturation flags.
- **Judgement steps that an agent should expose and test for sensitivity, not hide:**
  - background method and radius;
  - band boundaries for doublets and smears;
  - which exposure to use;
  - normalizer choice;
  - lane exclusion;
  - choice of "representative" image.
  - Running the analysis under several reasonable settings and reporting whether the conclusion survives is a direct answer to Gassmann et al.
- BenchAnalyst covers the core image steps. Missing are the pre-experiment validation layer (dilution series and antibody evidence), the cross-blot reference layer, and the replicate and statistics layer (sections 2, 5, 6).

### Gaps
- I could not access the full Pillai-Kastoori 2020 text (Elsevier). Its specific recommendations are inferred from the abstract and the LI-COR handbook written by the same group.

---

## 2. Western blot: linear dynamic range, its validation, and saturation (film vs digital imagers; chemiluminescence vs NIR fluorescence)

### Takeaway
Two kinds of saturation matter.
- **Detector (pixel) saturation:** the imager flags it.
- **Biochemical saturation:** membrane binding, epitope crowding, HRP substrate depletion or quenching. It produces a hyperbolic signal-versus-load curve even when no pixel is saturated, and it often starts at only about 1–25 µg of lysate for abundant proteins.

A per-pixel saturation check is necessary but not sufficient. Only a dilution series shows the usable range. Film has the narrowest dynamic range; NIR fluorescence is generally the most linear.

### Cited Findings

**Biochemical saturation in dilution series**
- Butler et al. (2019) ran dilution series on human myometrial lysates:
  - Densitometry fit hyperbolic better than linear models on all membranes.
  - The linear region lay below about 0.3–1.25 µg of lysate, and the signal plateaued above about 5–20 µg.
  - The same protein (ROCK1, cofilin, GAPDH) fit linear on one membrane and hyperbolic on another, so linearity can differ between repeat membranes.
  - Model choice used the extra-sum-of-squares F-test (p = 0.05).
  — [Butler et al. 2019](https://doi.org/10.1155/2019/5214821)
- Butler et al. also showed that standard-curve interpolation fixes a non-proportional (y = mx + b) target:
  - Two samples had a true 4-fold difference in spiked Fam3a.
  - Raw densitometry gave 5.9-fold.
  - Interpolation against a standard curve gave 3.9-fold.
  - For ENPP1, which fit a proportional line (y = 702615x, R² = 0.993), raw data gave 3.4-fold.
  — [Butler et al. 2019](https://doi.org/10.1155/2019/5214821)
- Butler et al.: "In extreme cases, Western blot data can become saturated (independent of saturation of the detection system)". The proposed causes include saturated membrane binding sites, limited accessibility of antibodies or antigens, antibody concentration, local HRP-substrate limits, HRP oxidation and proximity quenching of IR fluorescence. — [Butler et al. 2019](https://doi.org/10.1155/2019/5214821)
- Janes (2015) ran a two-fold series from 200 µg down to 100 ng of HT-29 extract:
  - Actin and p38 were linear up to 50 µg.
  - Hsp90 and tubulin showed hyperbolic saturation below 25 µg.
  - Saturation "can result from steric crowding of antibody epitopes, quenching of fluorescently labeled secondary antibodies, or oxidation of enzyme-conjugated secondary antibodies".
  — [Janes 2015](https://doi.org/10.1126/scisignal.2005966)
- Ghosh et al. (2014) cite that calsequestrin-1 and AMPK β1 were linear up to 70 µg and 150 µg of *purified* protein, yet saturated with only about 12 µg of tissue sample loaded. So "loading 20 μg of total protein for quantification of either of these proteins will result in incorrect results." — [Ghosh et al. 2014, Expert Rev Proteomics 11:549, doi:10.1586/14789450.2014.939635](https://doi.org/10.1586/14789450.2014.939635)

**Film vs digital imagers**
- Taylor et al. (2013), for spiked ADH:
  - The ChemiDoc imager was linear over 7 dilutions (128-fold, 0.04–2.5 ng).
  - Film was linear over 4 dilutions (16-fold, 0.04–0.31 ng).
  - At higher loads the plateau reflected protein saturation in the gel and membrane, not the detector.
  — [Taylor et al. 2013](https://doi.org/10.1007/s12033-013-9672-6)
- Degasperi et al. (2014) cite a linear range of about 32-fold for ECL on a CCD imager versus about 4–8-fold for ECL on X-ray film. — [Degasperi et al. 2014, PLoS One 9:e87293, doi:10.1371/journal.pone.0087293](https://doi.org/10.1371/journal.pone.0087293)
- Ghosh et al. (2014): digital imagers "have a 3-fold increase in linear dynamic range when compared to film". Film also makes saturation hard to determine, whereas imagers allow "easier detection of saturated bands". — [Ghosh et al. 2014](https://doi.org/10.1586/14789450.2014.939635)
- Janes (2015) avoided film entirely: "the dynamic range of film is so small that quantitative analysis is virtually impossible". Film "can make small differences in abundance appear as large differences" and, when saturated, "hide sample-to-sample variations in high-abundance proteins such as loading controls." — [Janes 2015](https://doi.org/10.1126/scisignal.2005966)

**Chemiluminescence vs NIR fluorescence**
- Janes (2015) compared IRDye secondaries with HRP/ECL:
  - Chemiluminescence gave stronger bands, but its "linear dynamic range was very limited, and signals often decreased at high protein inputs."
  - His lab therefore favours fluorescence "whenever possible."
  — [Janes 2015](https://doi.org/10.1126/scisignal.2005966)
- Eaton et al. (2013) argue that fluorescent detection has "a greater quantifiable linear range, sensitivity and stability in comparison to conventional ECL", whereas ECL is called semi-quantitative "due to the lack of cumulative luminescence linearity". — [Eaton et al. 2013, PLoS One 8:e72457, doi:10.1371/journal.pone.0072457](https://doi.org/10.1371/journal.pone.0072457)
- Butler et al. (2019) found nonlinearity and normalization errors "similar in pattern and magnitude between membranes detected with chemiluminescence or infrared fluorescence". So NIR does not remove biochemical saturation. — [Butler et al. 2019](https://doi.org/10.1155/2019/5214821)

**Journal and vendor statements**
- JBC's data-presentation guidance, per a search-engine summary of jbcresources.asbmb.org (the page itself returned 403 to me):
  - "Make sure that any quantification method used, including densitometric quantification of images, is within the linear range afforded by that method";
  - "Some detection methods (e.g., ECL) have a very limited linear range."
  — [JBC "Collecting and presenting data" resource page](https://jbcresources.asbmb.org/?p=4964)
- The LI-COR handbook states that saturated bands cannot be quantified, that normalization cannot correct for signal or membrane saturation, and that normalization factors and standard curves "cannot be reused between blots". — [LI-COR Normalization Handbook](https://licorbio.com/support/contents/applications/western-blots/normalization-handbook.html)

### Inferences
- BenchAnalyst's "linear-range and saturation checks" should be split into three checks:
  - **pixel saturation:** clipped pixels at the bit-depth maximum, read from the raw 16-bit image, never a JPEG;
  - **biochemical saturation:** when a dilution series is on the blot, fit proportional, affine and hyperbolic models and compare them with an extra-sum-of-squares F-test;
  - **intercept check:** a nonzero intercept means a background error.
- When the target is non-proportional but not plateaued, interpolate against the on-blot standard curve, as Butler et al. did, instead of dividing raw ratios.
- With no dilution series on the blot, the agent should say that linearity is unverified, not imply it.
- When film scans are detected (8-bit, nonlinear tone curve, grain), quantification should carry a strong caveat.

### Gaps
- No single source gives a universal saturation threshold for chemiluminescent CCD imagers versus NIR scanners. Vendors handle it with software flags, which differ by instrument.
- I did not find a systematic comparison of how often published quantified blots include a dilution series.

---

## 3. Western blot: housekeeping proteins vs total-protein normalization (stain-free, REVERT, Ponceau, Coomassie)

### Takeaway
The evidence consistently shows two problems with GAPDH, β-actin and α/β-tubulin as normalizers:
- They are often saturated at the loads used for low-abundance targets.
- They can be biologically regulated by disease, cell density or treatment.

Total-protein normalization (TPN) is linear over a much wider load range and is preferred by JBC (per LI-COR's quotation) and by most methods reviews. Stain choice matters for fluorescence, where one source conflicts with the others on Ponceau.

### Cited Findings

**Housekeeping proteins saturate early**
- Aldridge et al. (2008): at the concentrations normally used for low-abundance targets, "frequently used single-protein loading controls, such as GAPDH and β-actin, do not accurately reflect differences in protein concentration". SYPRO Ruby and Amido Black total-protein stains were "acceptable alternatives", and "the burden of proof should lie with the researcher to demonstrate that their loading control is reflective of quantitative differences in protein concentration." — [Aldridge et al. 2008, J Neurosci Methods 172:250, doi:10.1016/j.jneumeth.2008.05.003](https://doi.org/10.1016/j.jneumeth.2008.05.003)
- Taylor et al. (2013): "GAPDH levels were reaching a plateau above 0.5 μg of HeLa lysate." An expected 0.03-fold ratio (0.34 vs 11 µg) was measured as about 0.20–0.26-fold by GAPDH. — [Taylor et al. 2013](https://doi.org/10.1007/s12033-013-9672-6)
- Taylor & Posch (2014):
  - Housekeeping proteins "have typically saturated the membrane for samples loaded in excess of about 4 μg per lane". This gives uniform bands "as an 'artifact' of membrane saturation".
  - Normalizing to a single housekeeping protein "relies only on one data point".
  - Stain-free total protein has an LDR of about 10–80 µg of typical lysate.
  — [Taylor & Posch 2014](https://doi.org/10.1155/2014/361590)
- Butler et al. (2019): signal is "commonly nonlinear and often plateaued when high abundance proteins (often housekeeping proteins such as GAPDH, α-Tubulin, and β-Actin) were detected above 1-10 μg of lysate", while total-protein labelling "often remain[s] linear at lysate loads greater than 5-10 μg". — [Butler et al. 2019](https://doi.org/10.1155/2019/5214821)

**Housekeeping proteins are regulated**
- Eaton et al. (2013), fluorescent quantitative WB on SMA mouse spinal cord:
  - β-actin was down 19.3 ± 2% and β-tubulin down 7.3 ± 0.5%, while total protein differed by only 1.8 ± 0.4% (n = 6).
  - "normalising QWB data to β-actin in these circumstances could result in 'skewing' of all data by ∼20%".
  - Total protein analysis with Coomassie or InstantBlue was more robust.
  — [Eaton et al. 2013](https://doi.org/10.1371/journal.pone.0072457)
- Ghosh et al. (2014) list three reasons housekeeping proteins are poor controls: poor-quality antibodies, high abundance (overloading), and regulation under experimental conditions. They note that "levels of GAPDH and α-tubulin have also been shown to change with the density of cultured cells". — [Ghosh et al. 2014](https://doi.org/10.1586/14789450.2014.939635), citing [Greer et al. 2010, J Immunol Methods 355:76, doi:10.1016/j.jim.2010.02.006](https://doi.org/10.1016/j.jim.2010.02.006)
- Further primary papers whose titles carry the finding (abstracts not reviewed here):
  - "Beta-actin is not a reliable loading control in Western blot analysis" — [Dittmer & Dittmer 2006, Electrophoresis, doi:10.1002/elps.200500785](https://doi.org/10.1002/elps.200500785)
  - "Housekeeping proteins: a preliminary study illustrating some limitations…" — [Ferguson et al. 2005, Proteomics, doi:10.1002/pmic.200400941](https://doi.org/10.1002/pmic.200400941)
  - "Stain-Free total protein staining is a superior loading control to β-actin" — [Gilda & Gomes 2013, Anal Biochem, doi:10.1016/j.ab.2013.05.027](https://doi.org/10.1016/j.ab.2013.05.027)
  - "Reversible Ponceau staining as a loading control alternative to actin" — [Romero-Calvo et al. 2010, Anal Biochem, doi:10.1016/j.ab.2010.02.036](https://doi.org/10.1016/j.ab.2010.02.036)

**Dividing by a loading control is only valid in the proportional regime**
- Butler et al. (2019): "this normalisation strategy is only valid when O.D. data fit directly proportional models".
  - When it is not, ratios "systematically differed across each dilution series".
  - Normalization error of about 2-fold appeared in a spiked experiment.
  - At worst, normalization can suggest a change "in the opposite direction to what actually occurs".
  - They recommend that every membrane be labelled for total protein and that these data be presented, even when antibody loading controls are also used.
  — [Butler et al. 2019](https://doi.org/10.1155/2019/5214821)
- Janes (2015): dividing one unknown by a single loading control "creates a number with very poor statistical properties, including an undefined mean".
  - Normalizing a p-Smad2 signal to GAPDH cut the coefficient of variation from 21% to 9%; normalizing to tubulin did nothing.
  - Averaging several loading controls (all 32 combinations of 5 controls tested) brought the CV towards 7–8%.
  - He recommends aggregating several loading controls, or using total protein.
  — [Janes 2015](https://doi.org/10.1126/scisignal.2005966)

**Disagreement over Ponceau S**
- Janes (2015) concluded that "Ponceau S cannot be used for relative protein quantification" on PVDF without a lysate calibration curve. He also found MemCode staining raised 700-channel background, making it unsuitable for two-colour fluorescence. — [Janes 2015](https://doi.org/10.1126/scisignal.2005966)
- This contrasts with the Ponceau endorsements of [Romero-Calvo et al. 2010](https://doi.org/10.1016/j.ab.2010.02.036) and [Butler et al. 2019](https://doi.org/10.1155/2019/5214821).

**Stain-specific numbers and practice**
- REVERT 700 total protein stain: "A linear range of 1 - 60 µg of lysate has been measured … on Odyssey Imaging Systems". LI-COR recommends the 800 nm channel for low-abundance targets because of 700 nm background. — [LI-COR Normalization Handbook](https://licorbio.com/support/contents/applications/western-blots/normalization-handbook.html)
- For stain-free total-lane normalization, Taylor & Posch set the rolling disc low (1–5) so that the whole background-subtracted lane density is captured. — [Taylor & Posch 2014](https://doi.org/10.1155/2014/361590)
- Stain-free gels contain trihalo compounds that modify tryptophans under UV, giving signal proportional to total protein, and let the user check separation and transfer before immunodetection. — [Ghosh et al. 2014](https://doi.org/10.1586/14789450.2014.939635)

**Journal positions (secondhand)**
- LI-COR quotes JBC's instructions (2016 version) as saying the journal would "prefer that signal intensities are normalized to total protein by staining membranes with Coomassie Blue, Ponceau S, or other protein stains". It also quotes "'House-keeping' proteins should not be used for normalization without evidence" and "Signals obtained using antibodies specific for phosphorylated epitopes should be normalized".
  - These are secondhand; I could not retrieve the current JBC wording.
  — [LI-COR blog](https://licor.com/bio/blog/gold-standard-for-western-blot-normalization-total-protein-staining); [LI-COR Normalization Handbook](https://licorbio.com/support/contents/applications/western-blots/normalization-handbook.html)

**Phospho-proteins and stripping**
- For modification states, Janes (2015) adds a second control: the total protein of the same target, measured after stripping or by multiplexing.
  - Stripping must be shown to be complete.
  - Harsh stripping (SDS + β-mercaptoethanol, 50 °C) removed membrane protein, and total ERK1/2 still showed an artefactual increase.
  — [Janes 2015](https://doi.org/10.1126/scisignal.2005966)

### Inferences
- BenchAnalyst should treat a total-protein image as a first-class input:
  - register it to the immunoblot image;
  - integrate the whole lane at low rolling radius;
  - compute a lane normalization factor.
- It should warn when a housekeeping band is in the saturated or plateau regime, using the dilution-series fit, or the coefficient of variation across lanes when loads are known.
- For phospho/total pairs it should require that both come from the same lane, and flag stripped-and-reprobed data.
- Where only housekeeping proteins are available, averaging several of them (Janes) is better than relying on one.

### Gaps
- No source I found quantifies the share of current (2024–2026) papers that use TPN versus housekeeping proteins.
- I did not verify the current text of JBC's or other journals' normalization requirements directly; the JBC site returned 403.

---

## 4. Western blot: background subtraction methods and their effect

### Takeaway
The three common families are:
- a box or border placed near the band (median or mean of adjacent pixels);
- a rolling ball or disc applied along a lane profile;
- a lane-profile baseline drawn by the user or the software.

Methods reviews prefer rolling-disc-plus-lane-profile over boxed volume analysis for chemiluminescent blots. The disc size is a critical parameter: too small deletes real signal, too large leaves background. Background choice alone can change conclusions, which makes it a judgement call that should be reported and stress-tested.

### Cited Findings
- Taylor & Posch (2014): "Background subtraction is a common reason to obtain variable or incorrect data from western blots."
  - With boxed volume analysis, background is not taken from the same box as the band.
  - Box contamination matters most for faint bands.
  - They recommend a rolling disc with a lane profile.
  — [Taylor & Posch 2014](https://doi.org/10.1155/2014/361590)
- Taylor et al. (2013) used rolling disc = 1 for total-protein (stain-free) images. For film and chemiluminescence images they used a rolling disc of 10–25, applied uniformly so that peaks are cut at a consistent level (examples: 18 and 25). — [Taylor et al. 2013](https://doi.org/10.1007/s12033-013-9672-6)
- Ghosh et al. (2014) on box methods:
  - The most common method takes a same-size area above or below the band, or their average.
  - On some blots background "varies considerably", and adjacent regions are often occupied by other bands.
  — [Ghosh et al. 2014](https://doi.org/10.1586/14789450.2014.939635)
- Ghosh et al. (2014) on rolling discs:
  - "A larger disc size than necessary leads to only partial removal of the background while a smaller disc size than needed will result in the deletion of the actual target protein signal"; ≤10 mm is "usually considered optimum".
  - Use small discs for immunodetection, Coomassie, silver or SYPRO, where the reagent adds uneven background.
  - Use large discs, i.e. global subtraction, for stain-free.
  — [Ghosh et al. 2014](https://doi.org/10.1586/14789450.2014.939635)
- Butler et al. (2019) used three software packages with different defaults:
  - MultiGauge: automatic horizontal or polygonal baseline, H ratio 10%, V ratio 70%.
  - ImageQuant TL: rolling ball, radius 50 px.
  - Image Studio: median local background, border width 1, with border sides chosen to avoid neighbouring lanes and bands.
  — [Butler et al. 2019](https://doi.org/10.1155/2019/5214821)
- The same blot analysed by different densitometry procedures gave p-values from 0.000013 to 0.76. — [Gassmann et al. 2009](https://doi.org/10.1002/elps.200800720)
- A nonzero intercept on a dilution series indicates a background-subtraction error. — [Janes 2015](https://doi.org/10.1126/scisignal.2005966)
- On DNA gels, GelGenie tested three background corrections on ladder quantitation: ImageJ rolling ball (r = 50), a global user-selected patch, and a local ring around each band. None improved accuracy. GelAnalyzer, by contrast, matched GelGenie on the NEB ladder only *with* background correction. — [Aquilina et al. 2025, Nat Commun 16:4087, doi:10.1038/s41467-025-59189-0](https://doi.org/10.1038/s41467-025-59189-0)

### Inferences
- BenchAnalyst already offers rolling-ball and border background. Three additions would follow from these sources:
  - **Lane-profile view:** expose the 1-D lane profile with the fitted baseline, the way Image Lab users judge disc size.
  - **Parameter sweep:** sweep the radius, or compare rolling-ball, border-median and profile-baseline, and report how sensitive the fold changes are.
  - **Intercept test:** when a dilution series exists, use its intercept as an objective check on the background.
- Radius should scale with band width in pixels (and so with image resolution), not be a fixed number.

### Gaps
- I found no head-to-head benchmark of background algorithms against known ground truth (spiked standards) for WB. Butler et al. used several packages but did not rank them.

---

## 5. Western blot: normalization across blots and gels, replicate structure, and statistics on ratios

### Takeaway
To compare across blots, studies load a common reference on every blot: a pooled sample from all study lysates, aliquoted, often in lane 1. Each blot's values are expressed relative to it. Biological replicates (independent samples or experiments) are the unit of n; technical lanes and repeat blots are not. WB noise is multiplicative and log-normal, so analyses should log-transform.

Normalizing each blot to a single control lane inflates variance and false negatives. Setting the control to exactly 1 and running a one-sample t-test against 1 is common but discards the control's variance; I found no primary methods source endorsing it. Reporting of replicates in published papers is too poor even to audit.

### Cited Findings

**Common reference sample across blots**
- Taylor & Posch (2014):
  - Multiply each target's background-subtracted density by the ratio of the loading-control density of the control sample in lane 1 to that lane's loading control, giving NDL.
  - Divide each lane's NDL by the NDL of the lane-1 control, giving FD.
  - "The control sample is typically a pooled homogenate from all of the samples in a given study aliquoted into multiple tubes to permit the loading of a fresh control sample in lane 1 of each study blot."
  - Then average FDs over biological replicates and test.
  - Their worked example uses n = 3 per time point, one-way ANOVA and Tukey contrasts.
  — [Taylor & Posch 2014](https://doi.org/10.1155/2014/361590)
- Bass et al. (2017), on gel-to-gel comparison:
  - "a single quality control sample (typically pooled from multiple controls) is loaded on each gel, providing a control sample across all gels."
  - In human studies, each individual's basal sample can serve as the reference for fold change.
  - Replicates from all groups should be on the same blot where possible; if not, blots must be clearly distinguished.
  — [Bass et al. 2017, Scand J Med Sci Sports 27:4, doi:10.1111/sms.12702](https://doi.org/10.1111/sms.12702)

**Which normalization strategy for replicate blots**
- Degasperi et al. (2014) compared three strategies for normalizing biological replicates measured on separate blots:
  - **Fixed point (one control condition):** increases mean CV (0.20 → 0.25 in simulation) and "reduces the percentage of false positives, but greatly increases the percentage of false negatives".
  - **Sum of all points:** gave mean CV 0.196.
  - **Optimal alignment (least squares):** gave mean CV 0.206; sum and alignment "can introduce false positives" for high-intensity points.
  - Normalizing to a low-intensity point gives high CV; "the most appropriate normalisation points are data points with medium intensity measurements."
  — [Degasperi et al. 2014](https://doi.org/10.1371/journal.pone.0087293)

**Error model and statistics**
- Kreutz et al. (2007) analysed more than 3,600 immunoblot/IP data points. "the main sources of biological variability and experimental noise are multiplicative and log-normally distributed. Therefore, we suggest a log-transformation of the data to obtain additive normally distributed noise." — [Kreutz et al. 2007, Bioinformatics 23:2747, doi:10.1093/bioinformatics/btm397](https://doi.org/10.1093/bioinformatics/btm397)
- Ratios to a single loading control have "an undefined mean"; Janes ran biological quadruplicates to assess reproducibility. — [Janes 2015](https://doi.org/10.1126/scisignal.2005966)
- On pseudoreplication: observations that "are not statistically independent, but treated as if they are" undermine inference. The experimental unit is "the smallest entity that can be randomly assigned to a different treatment condition". Reporting the sample size, degrees of freedom, test statistic and exact p would make pseudoreplication easier to detect. — [Lazic 2010, BMC Neurosci 11:5, doi:10.1186/1471-2202-11-5](https://doi.org/10.1186/1471-2202-11-5)
- EMBO Reports' statistics primer distinguishes non-independent "replicates" from independent "repeats". Only the latter support inferential statistics about the biology. — [Vaux, Fidler & Cumming 2012, EMBO Rep 13:291, doi:10.1038/embor.2012.36](https://doi.org/10.1038/embor.2012.36)

**How replicates are reported in practice**
- Kroon et al. (2022) planned to audit replicate reporting in 551 papers but dropped the question because "reporting quality was too poor to obtain reliable data". They found:
  - "Scientists often show 1 representative blot without specifying whether that result was replicated."
  - A typical statement is "All experiments were independently repeated 3 or more times", from which "the reader cannot determine the number of replicates for individual experiments, nor what constitutes a replicate."
  - They recommend describing exactly what was repeated instead of using the terms "biological" or "technical replicate".
  — [Kroon et al. 2022, PLoS Biol 20:e3001783, doi:10.1371/journal.pbio.3001783](https://doi.org/10.1371/journal.pbio.3001783)

### Inferences
- **Unit of n:** BenchAnalyst should model replicate structure explicitly (sample → lane → blot → experiment) and refuse to treat lanes on the same blot from the same lysate as independent n.
- **Default statistics:**
  - log-transform normalized intensities;
  - compare groups with a two-sample or mixed model, with blot as a random or blocking effect;
  - back-transform to a fold change with a confidence interval.
- **Control-as-1 analyses:** when a user's workflow sets each blot's control to 1 and tests against 1, the agent should flag that the control's variance has been discarded. The alternative is to normalize to the pooled reference lane or the control-group mean, then compare on the log scale.
- **Normalization point:** prefer a pooled reference sample, or sum normalization, over a single control lane, especially if that lane is faint (Degasperi).
- **n = 3:** this appears to be the de facto minimum in practice (Taylor & Posch's worked example; the "3 or more times" statement Kroon et al. quote). At n = 3 the agent should report exact p values and plot individual points, given the low power.

### Gaps
- I found no peer-reviewed methods paper specifically analysing the one-sample t-test against 1 on control-normalized WB ratios. The criticism above is my inference, supported by Degasperi (fixed-point normalization), Kreutz (log-normal noise) and Lazic (independence).
- No source quantified how often published WB statistics use n = 3.

---

## 6. Western blot: journal requirements and how papers report quantification

### Takeaway
Nature Portfolio requires unprocessed or uncropped gel and blot images, ordered and labelled to match the figure, with spliced lanes marked by dividing lines. Adjustments must apply to the whole image and equally to controls, and no masking or editing is allowed.

JBC asks for quantification within the linear range, disclosure of how loading was normalized, and replicate numbers with statistics. EMBO Press screens figures manually, classifies problems into three levels, and relies on source data.

In practice, a 2022 audit of 551 papers found:
- more than 90% show only cropped blots;
- more than 80% give no uncropped source data;
- more than 95% show no MW marker;
- quantification is mostly shown as bar graphs;
- methods often omit the load and antibody identifiers.

### Cited Findings

**Nature Portfolio**
- Nature research figure guide (image integrity):
  - "Please provide original uncropped data for all of the gels used in your final figures"; "Contrast, exposure, and dimensions in these should match the gels in your figure as closely as possible."
  - "Please order the raw gels in the same way that they appear in the figure"; "More than one raw gel image can be provided to show varying exposures."
  - "If lanes of a gel are spliced together vertically this must be clearly marked with separation or a line"; "Avoid horizontal splicing within a single gel panel".
  - "Do not mask any elements within your gel or use any tools to remove or add data"; "Adjustments, such as changes to contrast, should be applied to the entire image, and applied equally to controls".
  - "Do not adjust contrast in a way that removes any bands or information"; "Do not increase contrast on your gel images so that background details are lost"; gels "could be checked for any signs of improper manipulation or duplication across figures."
  — [Nature research figure guide: image integrity](http://research-figure-guide.nature.com/figures/image-integrity/)
- Nature Portfolio's editorial policy requires unprocessed images of gels and blots with the final accepted version, published in the Supplementary Information. This is per a search-engine summary; the page redirected to a login when I fetched it. — [Nature Portfolio image integrity policy](https://www.nature.com/nature-portfolio/editorial-policies/image-integrity)

**JBC** (per the search-engine summary of the JBC resource page)
- When quantifying, make sure "the exposure used leads to a signal that is within the linear range".
- "If blots are quantitatively analyzed, record how data were obtained, whether signal intensity was linear with antigen loading, and how protein loading was normalized."
- "Criteria for image selection and analysis should be clearly explained, and data should include numbers of replicates and appropriate statistical analyses".
- "Blots should show full tonal range."
— [JBC "Collecting and presenting data"](https://jbcresources.asbmb.org/?p=4964)

**JCB and the Rossner & Yamada guidelines**
- Grouping images from different parts of a gel, different gels or different exposures "must be made explicit by the arrangement of the figure (e.g., using dividing lines) and in the text of the figure legend".
- Brightness and contrast changes are acceptable only if applied to the whole image without obscuring information.
- "Nonlinear adjustments (e.g., changes to gamma settings) must be disclosed in the figure legend."
— [Rossner & Yamada 2004, J Cell Biol 166:11, doi:10.1083/jcb.200406019](https://doi.org/10.1083/jcb.200406019)

**EMBO Press** (2019 interview with its data-integrity analyst)
- Figures of revised manuscripts are checked manually, with Photoshop filters.
- Problems are graded:
  - Level 1: cosmetic, resolvable with source data.
  - Level 2: "beautification" or undeclared manipulation.
  - Level 3: unexplained manipulation without compelling source data; reported to the institution and the paper not pursued.
- The most common findings are duplications and splice sites in WBs, including undeclared reuse of controls. Splicing must be marked.
— [EMBO, "The data detective", 29 Mar 2019](https://www.embo.org/?p=12420)
- I did not find a standalone document titled "EMBO Western blot guidelines". A Bio-Rad summary says EMBO Press disallows over-processing, requires the full tonal range, requires originals on request, and asks for antibody source and dilution (secondary source). — [Bio-Radiations summary of journal policies](https://www.bioradiations.com/?p=13046)

**Cell Press**
- Secondary sources say Cell Press has no WB-specific guideline beyond general image-integrity rules (minimal, uniform processing). I could not verify this against cell.com. — [Thermo Fisher 2024 guide](https://www.thermofisher.com/blog/life-in-the-lab/2023-guide-to-quantitative-western-blot-publication/)

**Reporting practice: the Kroon et al. 2022 audit** (551 papers in top-quartile neuroscience (n = 151) and cell biology (n = 400) journals) — [Kroon et al. 2022](https://doi.org/10.1371/journal.pbio.3001783)
- Images and source data:
  - More than 90% had only cropped blots (93% neuroscience, 91% cell biology).
  - More than 80% gave no unprocessed source data for any cropped blot.
  - Only 7% and 2% provided full-length source blots.
- MW markers:
  - More than 95% showed no MW marker.
  - About a third showed blots with no MW labels.
  - Single MW labels were often placed directly at the protein of interest.
- Quantification graphs:
  - These appeared in 86% of neuroscience and 54% of cell-biology papers.
  - Bar graphs were most common (44% / 30%), then dot plots (40% / 22%).
  - Box, violin and histogram plots were about 1%.
- Methods:
  - Protein load was unreported in about 55% (neuroscience) and 78% (cell biology) of papers.
  - Primary-antibody catalogue numbers were missing in 32% and 20%; secondary in 75% and 66%.
  - Lot numbers were given in about 1%.
  - RRIDs were rare.
- Recommendation: show full-length blots with MW markers labelled above and below the protein of interest.
- Bar graphs hide small-n data distributions; dot plots or other plots that show individual values are recommended. — [Weissgerber et al. 2015, PLoS Biol 13:e1002128, doi:10.1371/journal.pbio.1002128](https://doi.org/10.1371/journal.pbio.1002128); [Kroon et al. 2022](https://doi.org/10.1371/journal.pbio.3001783)
- McDonough et al. (2015) ask for clear images, MW markers, positive and negative controls and vendor details as evidence of specificity. — [McDonough et al. 2015](https://doi.org/10.1152/ajpcell.00400.2014)

### Inferences
- An agent's report should emit, by default:
  1. An uncropped, annotated source image: lane labels, MW-marker positions with kDa labels, ROIs and background regions drawn.
  2. A per-lane table: raw volume, background, normalization factor, normalized value, saturation and linearity flags.
  3. A dot-plot figure with individual replicates.
  4. A methods paragraph: load, stain, imager and exposure, software, background method and parameters, normalization, n definition, statistical test, and antibody identifiers or RRIDs when supplied.
- Any crop or splice should be generated with explicit dividing lines and recorded in the legend.

### Gaps
- I did not retrieve the current text of the JBC Instructions for Authors, the EMBO Press author guidelines or the Cell Press STAR Methods guidance directly; those pages were blocked or redirected. The bullets marked secondhand should be checked before they are quoted in a paper.

---

## 7. Western blot: documented errors, image-integrity problems, and antibody validation

### Takeaway
Image problems are common:
- About 4% of papers with WB images contain inappropriate duplications (Bik 2016), and beta-actin control reuse is the archetypal case.
- Undisclosed splicing, over-contrasting, band deletion or cloning, and single-band adjustment are the classic forms of manipulation.
- Journals now use AI screening tools (Science adopted Proofig in 2024). Generic AI-image detectors are poor at telling generated blots from real ones.

The most consequential analytical errors are saturation, the wrong normalizer, and non-specific antibodies. Uhlén's five pillars are the reference framework for antibody validation.

### Cited Findings

**Image duplication**
- Bik, Casadevall & Fang (2016) screened 20,621 papers containing "Western blot" in 40 journals, 1995–2014:
  - 782 (3.8%) had inappropriate duplications, "with at least half exhibiting features suggestive of deliberate manipulation".
  - Categories: simple duplication 29.4%; duplication with repositioning 45.5%; duplication with alteration 25.1%. Alteration includes "stamping" and "patching".
  - The most common simple duplication was "beta-actin loading controls that were used multiple times to represent different experiments".
  - Prevalence was below 2% from 1995 to 2002, jumped to 3.6% in 2003 and stayed near or above 4%.
  - By journal it ranged from 0.3% (J Cell Biol) to 12.4% (Int J Oncol), and correlated negatively with impact factor (P = 0.019).
  - "Cuts" (abrupt vertical background changes between adjacent lanes, implying lanes were not adjacent) were *not* scored, but were noted as questionable practice that JCB would not accept.
  — [Bik, Casadevall & Fang 2016, mBio 7:e00809-16, doi:10.1128/mBio.00809-16](https://doi.org/10.1128/mBio.00809-16)

**Manipulation catalogue**
- Rossner & Yamada (2004) list:
  - deleting a band, even "an irrelevant background band";
  - adding or duplicating a band;
  - adjusting a single band's intensity;
  - over-contrasting until the background drops out, which "should raise suspicions … that other information (especially faint bands) may have dropped out";
  - cutting a strip with adjusted contrast to give a clean result;
  - clone or rubber-stamp cleanup of background.
  - "No specific feature within an image may be enhanced, obscured, moved, removed, or introduced."
  — [Rossner & Yamada 2004](https://doi.org/10.1083/jcb.200406019)
- EMBO Press: the most common problems found are duplications and splice sites in WB; dropping single bands in is rarer but more serious. — [EMBO 2019](https://www.embo.org/?p=12420)

**Screening tools and AI-generated blots**
- Science adopted Proofig, an AI image-analysis tool, across all six Science journals in 2024 to detect altered images, including WBs. — [Thorp 2024, Science 383:7, doi:10.1126/science.adn7530](https://doi.org/10.1126/science.adn7530)
- Gosselin (2024, arXiv preprint, not peer-reviewed) tested free AI-image detectors on 48 ChatGPT-4/DALL·E-3-generated blots and 48 authentic blots:
  - Sensitivity: 0.96, 0.71 and 0.19 for Is It AI, Illuminarty and Hive.
  - Specificity: 0.54, 0.42 and 0.88.
  - Positive predictive value at 10% prevalence was only about 0.12–0.19.
  - Conclusion: such detectors should not be used to identify fake scientific images.
  — [Gosselin 2024, arXiv:2407.10308](https://arxiv.org/abs/2407.10308)

**Antibody specificity and validation**
- Uhlén et al. (2016) propose five pillars:
  - genetic strategies (knockout or knockdown);
  - orthogonal strategies (antibody-independent quantification);
  - independent antibodies to different epitopes;
  - tagged-protein expression, at endogenous levels because "overexpression of the target protein might mask the detection of off-target binding";
  - immunocapture followed by mass spectrometry.
  - At least one pillar is the minimum for calling an antibody validated *for a specific application*.
  — [Uhlén et al. 2016, Nat Methods 13:823, doi:10.1038/nmeth.3995](https://doi.org/10.1038/nmeth.3995)
- "many commercially available antibodies … do not detect the target protein … resulting in what can only be described as expensive buffer". Off-target bands can be tolerated only if they are well separated in MW from the target. — [Ghosh et al. 2014](https://doi.org/10.1586/14789450.2014.939635)
- Kroon et al. cite that only 44% of antibodies in a sample of biomedical papers could be uniquely identified. Nonspecific antibodies are "a well-documented cause of irreproducible or incorrect western blot results." — [Kroon et al. 2022](https://doi.org/10.1371/journal.pbio.3001783)

**Analytical errors**
- Saturated data hide real differences and lead to false negatives. Dividing by a non-proportional loading control can reverse the direction of an effect. — [Butler et al. 2019](https://doi.org/10.1155/2019/5214821)
- Total-protein images "best show artefacts such as degraded samples, smeared bands due to protein precipitation in the gel, and transfer errors such as air bubbles". — [Butler et al. 2019](https://doi.org/10.1155/2019/5214821)

### Inferences
- An integrity module for BenchAnalyst could flag, for the user's own figures before submission:
  - duplicated or near-duplicate lanes and panels within and across figures, including flips, rotations and shifts (Bik categories);
  - abrupt vertical background discontinuities, i.e. undeclared splices;
  - clipped-to-zero background, i.e. over-contrasting;
  - blocky cloned regions;
  - a mismatch between the figure crop and the uncropped source.
- The agent must never beautify images. All adjustments should be whole-image and logged.
- Antibody evidence (pillar used, expected MW, extra bands seen on the full-length blot) should be a structured input, and missing evidence should be flagged.

### Gaps
- A September 2026 arXiv preprint "GAN-Blot" (a WB-forensics benchmark, arXiv 2609.06619) appeared in search results, but I did not open or verify it.
- I found no 2024–2026 update of Bik-style prevalence estimates.

---

## 8. DNA gels: ladder-based sizing models and their accuracy

### Takeaway
Fragment length is a non-linear function of mobility. The four model families are:
- **Semi-log** (log length linear in distance): the textbook default and the least accurate, up to about 5% error even locally.
- **Southern's reciprocal relationship**, applied locally to the nearest standards: the most accurate, under 0.1% error on a uniform polymer ladder. This is the basis of "Local Southern" in fragment-analysis software.
- **Cubic spline:** also used in practice.
- **Other least-squares fits** (Schaffer & Sederoff): better than 1% under good conditions.

Real-world error on restriction fragments is a few percent, because base composition and sequence alter mobility. Sizing outside the ladder's range is extrapolation.

### Cited Findings
- Southern (1979) introduced measuring DNA length from mobility using a reciprocal relationship between length and mobility. — [Southern 1979, Anal Biochem 100:319, doi:10.1016/0003-2697(79)90235-5](https://doi.org/10.1016/0003-2697(79)90235-5)
- Elder & Southern (1983) estimated the lengths of known DNA polymer fragments from other fragments in the series:
  - Global estimates used 10 standards; local estimates used the two nearest standards on either side.
  - "All the relationships gave more accurate local than global estimates."
  - The reciprocal relationship was best (maximum local error <0.1%); semi-log was worst (maximum local error almost 5%).
  - With polymer standards used to size λ restriction fragments, errors were up to 3%, "indicating the influence of base composition and sequence on electrophoretic mobility."
  — [Elder & Southern 1983, Anal Biochem 128:227, doi:10.1016/0003-2697(83)90369-X](https://doi.org/10.1016/0003-2697(83)90369-X)
- Companion paper: mobility measurement accuracy improved with digital microdensitometry and computer processing. — [Elder, Amos, Southern & Shippey 1983, Anal Biochem 128:223, doi:10.1016/0003-2697(83)90368-8](https://doi.org/10.1016/0003-2697(83)90368-8)
- Schaffer & Sederoff (1981) used a more consistent set of λ fragment sizes and predicted pBR322 fragments of known sequence with better than 1% accuracy. This comes from a search-engine summary of the abstract. — [Schaffer & Sederoff 1981, Anal Biochem 115:113, doi:10.1016/0003-2697(81)90533-9](https://doi.org/10.1016/0003-2697(81)90533-9)
- An early computer program for sizing restriction fragments: [Duggleby, Kinns & Rood 1981, Anal Biochem 110:49, doi:10.1016/0003-2697(81)90110-X](https://doi.org/10.1016/0003-2697(81)90110-X)
- The Local Southern implementation in fragment-analysis software (Genographer documentation) fits L = c/(m − M₀) + L₀ using sets of three neighbouring standards, with straight-line fallback near the ends of the ladder. — [Genographer "Local Southern" documentation, McGill](https://cs.mcgill.ca/~birch/doc/genographer/lsouthern.html)
- In forensic allele sizing, reciprocal-method results differed depending on whether a local or global approach was used, and cubic-spline and second-order fits gave significantly different results when a particular ladder fragment (695) was included. This is per a search-engine summary of ISFG proceedings; I did not read the chapter. — [ISFG Advances in Forensic Haemogenetics chapter](https://isfg.org/downloads/AFH/978-3-642-77324-2_048.pdf)
- EtBr in the gel reduces DNA migration rate by about 15%. Migration also depends on agarose concentration, DNA conformation, voltage (1–5 V/cm is typical), agarose type and buffer. — [Lee et al. 2012, J Vis Exp 62:3923, doi:10.3791/3923](https://doi.org/10.3791/3923)
- GelGenie does not implement MW or size estimation; the paper suggests migration distance could be estimated downstream. — [Aquilina et al. 2025](https://doi.org/10.1038/s41467-025-59189-0)

### Inferences
- BenchAnalyst's ladder fit should:
  - default to local reciprocal (Local Southern), or a monotone cubic spline, rather than global semi-log;
  - report sizing uncertainty that combines the fit residual, a sequence-dependent floor of about 2–3% (Elder & Southern's λ result) and migration-distance measurement error;
  - flag any size outside the ladder's span, or in the ladder's compressed high-MW region, as extrapolated or low-confidence.
- Ladder and samples must be run under identical stain conditions. Pre-staining one but not the other shifts migration by about 15% (Lee et al.).
- Supercoiled, nicked and linear plasmid forms migrate differently from linear ladders (conformation is listed as a factor by Lee et al.). An uncut-plasmid band therefore should not be sized against a linear ladder.

### Gaps
- I did not find a modern (post-2010) benchmark of sizing models on agarose slab gels with digital imaging. The best quantitative comparison remains Elder & Southern (1983).
- The Schaffer & Sederoff accuracy figure is from a summary; the full text was not accessible.

---

## 9. DNA gels: non-idealities (smiling, uneven migration, overloading, stain effects) and how software handles them

### Takeaway
Migration varies across the gel. Smiling and lane curvature come from uneven heating or field; there are also lane-to-lane offsets, overloaded smeared bands and stain-dependent mobility shifts. Practitioners handle this in three ways:
- ladders on both sides of the gel, or reference bands;
- lane-tracking and warping algorithms: correlation-based, dynamic time warping, background-band alignment;
- Rf-based distortion correction in commercial tools.

Strong distortion still defeats these methods, and modern deep-learning segmenters still fail on warped or intertwined bands.

### Cited Findings
- Factors controlling migration rate: DNA size, agarose %, DNA conformation, voltage, EtBr presence, agarose type and buffer. EtBr slows migration by about 15%. — [Lee et al. 2012](https://doi.org/10.3791/3923)
- GelBuddy (Zerr & Henikoff 2005) uses *background* banding patterns for lane calling and size calibration in electrophoretic gel images. — [Zerr & Henikoff 2005, Nucleic Acids Res 33:2806, doi:10.1093/nar/gki580](https://doi.org/10.1093/nar/gki580)
- In gel-image processing, nonlinear signal migration such as "smile" distortion can be adjusted by dynamic time warping. Band detection, band matching and quantification and comparison are listed as the three basic processing steps. This is per a search-engine snippet; I did not read the full text. — [BMC Genomics 2015, 16(Suppl 12):S15](https://doi.org/10.1186/1471-2164-16-S12-S15)
- GelAnalyzer 26.1.1 (2026) offers automatic lane and band detection, automatic profile background correction, and "Gel run distortion correction via Rf calibration". Core features are free; it has no formal paper. — [GelAnalyzer website](http://www.gelanalyzer.com/)
- ImageJ's Analyze › Gels workflow:
  - rectangular lane selections (vertical lanes assumed);
  - *Plot Lanes* to get profiles;
  - straight-line baselines or drop lines drawn by hand to close each peak;
  - wand-tool measurement of the area;
  - *Label Peaks* gives each peak as a percent of the total measured.
  - Background handling is manual (the user-drawn baseline).
  — [ImageJ docs, Analyze menu › Gels](https://imagej.net/ij/docs/menus/analyze.html)
- GelGenie's U-Net struggled with "complex, warped, or intertwined bands" and with blurry, very faint or highly diffuse bands. Fine-tuning fixed missed sharp bands at the cost of more false positives at gel edges and wells. — [Aquilina et al. 2025](https://doi.org/10.1038/s41467-025-59189-0)
- JAX genotyping guidance includes "not overloading gels". This is from a search-engine summary of JAX's "General PCR reminders" page. — [JAX general PCR reminders](https://www.jax.org/jax-mice-and-services/customer-support/technical-support/genotyping-resources/general-pcr-reminders-dos-and-donts)

### Inferences
- BenchAnalyst's smile correction should be validated where ladders flank the gel: correct with one ladder, predict the other ladder's sizes, and report the residual.
- With a single ladder, the agent should widen the size uncertainty in proportion to lane distance from the ladder and the measured curvature of the dye front or wells.
- Overloaded lanes (flat-topped or saturated profiles, broad smears) should be flagged. Their band centroid shifts, which biases sizing.

### Gaps
- I found no quantitative study of how much sizing error typical smiling introduces on modern agarose minigels, or of the accuracy gained by different correction methods.

---

## 10. DNA gels: genotyping-PCR interpretation rules, required controls, and common errors in mouse colonies

### Takeaway
Genotype calls are only valid relative to controls on the same run. JAX requires:
- a wild-type or non-carrier control and a no-template control (NTC) every time;
- a heterozygote control when distinguishing het from homozygote;
- a homozygote control where homozygotes exist (a 1:1 DNA mix can stand in as a pseudo-heterozygote).

Interpretation rules:
- A missing mutant band is not a wild-type call until primers, multiplex competition and pedigree are checked.
- Bands in the NTC mean contamination; neo-cassette contamination is a classic false-positive source.
- Small CRISPR indels in heterozygotes give extra slow heteroduplex bands, which are real, not nonspecific. Homozygous mutants look like wild type unless they are re-annealed with wild-type DNA.
- F0 founders may be mosaic, with three or more bands.

### Cited Findings

**Controls (JAX genotyping troubleshooting)**
- Homozygous wild-type/non-carrier: required every time.
- No-template (water): required every time; it "tests for contamination."
- Heterozygote/hemizygote: needed when distinguishing homozygotes from heterozygotes or hemizygotes.
- Homozygous mutant: needed when required; not needed if homozygotes are never produced (e.g. embryonic lethal).
- If a colony is kept homozygous, "create a pseudo heterozygote/hemizygote control by mixing DNA for a homozygote and a wild type" (1:1).
- "If you are not using the appropriate controls, go back and re-genotype with the appropriate controls."
- Common problems listed: no bands; one band not amplifying; artifact band; contamination.
— [JAX genotyping troubleshooting](https://www.jax.org/jax-mice-and-services/customer-support/technical-support/genotyping/troubleshooting)

**Other JAX guidance** (from search-engine summaries of JAX subpages)
- If one band fails to amplify, do not read a missing mutant band as wild type until primers, primer dilution and the parents' breeding history are checked. Running the alleles in separate reactions helps when multiplexing suppresses one band. — [JAX: one band not amplifying](https://www.jax.org/jax-mice-and-services/customer-support/technical-support/genotyping/troubleshooting/one-band-not-amplifying)
- Expected-size bands in the NTC indicate contamination. Neo contamination is common and gives false positives with neo-specific primers, so mutation-specific primers are preferable. Use filter tips and avoid running PCR in ventilated hoods. — [JAX: contamination](https://jax.org/jax-mice-and-services/customer-support/technical-support/genotyping/troubleshooting/contamination); [JAX general PCR reminders](https://www.jax.org/jax-mice-and-services/customer-support/technical-support/genotyping-resources/general-pcr-reminders-dos-and-donts)

**Protocol and quality-control literature**
- Jacquot et al. (2019) give mouse genotyping protocols covering tissue sampling, *sample verification* and DNA lysis, design of a robust genotyping strategy, and high-throughput automation, with recommendations "for enhancing reproducibility and reducing the occurrence of inconclusive genotyping." — [Jacquot et al. 2019, Curr Protoc Mouse Biol, doi:10.1002/cpmo.65](https://doi.org/10.1002/cpmo.65)
- Unintended changes during genetic modification "may result in misassigned gene-phenotype relationships". Lintott & Nutter (2023) give best practice for screening and QC of chimeras, founders and progeny. — [Lintott & Nutter 2023, Methods Mol Biol, doi:10.1007/978-1-0716-2990-1_3](https://doi.org/10.1007/978-1-0716-2990-1_3)
- Transfers between labs are a sensitive point for loss of animal integrity "and/or their documentation". Genetic quality should be confirmed on import. — [Birling et al. 2022, Mamm Genome, doi:10.1007/s00335-021-09908-x](https://doi.org/10.1007/s00335-021-09908-x)

**Heteroduplexes and small indels**
- Small CRISPR indels cannot be resolved by size on regular agarose. In 4–6% agarose, wild-type/mutant heteroduplexes migrate more slowly:
  - Heterozygotes give two distinct bands; homozygous wild type and homozygous mutant each give one.
  - To tell homozygous mutant from wild type, mix the product with wild-type product, denature and re-anneal once: homozygous mutants then give two bands.
  - The method detects indels >2 bp.
  — [Bhattacharya & Van Meir 2019, Sci Rep, doi:10.1038/s41598-019-39950-4](https://doi.org/10.1038/s41598-019-39950-4)
- A PAGE-based heteroduplex genotyping method was applied from F0 to F2 across 6 CRISPR mouse strains, with mosaic DNA detectable down to 0.5%. — [Zhu et al. 2014, Sci Rep 4:6420, doi:10.1038/srep06420](https://doi.org/10.1038/srep06420)

### Inferences
**Rule-based genotype calls.** BenchAnalyst's caller should run from an assay definition, not ad hoc band reading. Each assay specifies:
- the expected product size for each allele;
- primer architecture (common primer with WT and mutant primers, or separate reactions);
- whether heteroduplexes are expected.

**Control gate.** A call is made only if all of these pass; otherwise output "no call / re-run":
- NTC clean;
- WT control shows only WT bands;
- het control shows both;
- homozygous control is correct where it exists.

**Size window.** Each observed band is matched to an expected size within a tolerance derived from the ladder fit (section 8).
- Bands below about 100 bp near the dye front are treated as possible primer-dimer and excluded.
- Unexpected bands are flagged, not ignored.

**Missing band logic.**
- A missing mutant band in a lane where the internal positive control or WT band is weak means "uncertain", not wild type.
- A lane with no bands at all means DNA or PCR failure.

**Heteroduplex awareness.** For indel assays, a slow extra band in a heterozygote is expected. A single band is ambiguous between homozygous wild type and homozygous mutant unless the mix-and-re-anneal step was done.

**Mosaicism.** F0 samples with three or more bands should be called "mosaic / sequence".

**Colony-level checks.** Cross-check calls against parents' genotypes (Mendelian compatibility) and flag impossible offspring. This follows the JAX advice to consult breeding history.

**Densitometric genotyping.** Inferring het vs homozygous transgene copy number from band intensity on agarose is unreliable; the agent should refuse or caveat it (see section 11).

### Gaps
- I found no peer-reviewed estimate of genotyping error rates in mouse colonies; the evidence is protocol and vendor guidance plus quality-control reviews.
- Primer-dimer size conventions (e.g. "<100 bp") are common lab knowledge. I did not find a citable primary source.
- I did not obtain the full texts of Jacquot 2019 or Lintott & Nutter 2023.

---

## 11. DNA gels: densitometry for semi-quantitative PCR and its limits

### Takeaway
End-point band intensity on agarose is at best semi-quantitative:
- PCR efficiency varies, and products plateau.
- Stain response and background treatment add error.
- Even ladder bands of known mass are estimated with up to about 40% error in individual lanes by modern segmentation.

Quantitative claims about transcript or copy number should use qPCR or digital PCR, reported to MIQE. Semi-quantitative RT-PCR needs careful optimization and internal controls.

### Cited Findings
- GelGenie ladder-mass quantitation:
  - The authors held out 5 ladder bands per lane and predicted their masses from a linear regression of volume on mass (80 repeats per lane, at least 100 lanes per ladder).
  - Segmentation was statistically no different from background-corrected GelAnalyzer, but "some lanes showed errors up to about 40%".
  - Background correction did not improve GelGenie's accuracy.
  - "experimental error dominates quantitation variance", and segmentation "cannot be relied upon to correct experimental issues."
  — [Aquilina et al. 2025](https://doi.org/10.1038/s41467-025-59189-0)
- Marone et al. (2001): semi-quantitative RT-PCR "as for all quantitative techniques, great care must be taken in all optimization steps". It needs an internal control (aldolase A in their protocol) to correct for RNA input and reaction efficiency, and yields only a "rough quantitative (semi-quantitative) analysis". — [Marone et al. 2001, Biol Proced Online, doi:10.1251/bpo20](https://doi.org/10.1251/bpo20)
- Quantitative RT-PCR requires "correction for experimental variations in individual RT and PCR efficiencies". Freeman et al. review competitive, non-competitive and kinetic (real-time) strategies. — [Freeman, Walker & Vrana 1999, BioTechniques 26:112, doi:10.2144/99261rv01](https://doi.org/10.2144/99261rv01)
- MIQE (2009) and its 2025 revision, MIQE 2.0, define minimum reporting for quantitative real-time PCR. — [Bustin et al. 2009, Clin Chem 55:611, doi:10.1373/clinchem.2008.112797](https://doi.org/10.1373/clinchem.2008.112797); [Bustin et al. 2025, Clin Chem, doi:10.1093/clinchem/hvaf043](https://doi.org/10.1093/clinchem/hvaf043)

### Inferences
- BenchAnalyst should label any band-intensity comparison on an agarose gel as semi-quantitative.
- It should require evidence that the product was not plateaued (a cycle titration or template dilution series) before reporting ratios.
- It should report ratios only against an internal control in the same lane or tube.
- Where the user wants copy number or expression, the agent should recommend qPCR or ddPCR.
- For checking DNA mass or yield, mass estimation against ladder bands can give rough values; the per-lane error of up to about 40% should be propagated into the report.

### Gaps
- I did not find a recent quantitative study of the linear range of SYBR Safe, GelRed or EtBr densitometry on modern imagers.

---

## 12. DNA gels: automated tools and benchmarks (GelGenie, GelAnalyzer, ImageJ; capillary electrophoresis vs agarose)

### Takeaway
GelGenie (Nature Communications, May 2025) is the current open benchmark for band segmentation:
- U-Net trained on about 500 hand-labelled images; test Dice 0.82 vs 0.51 for watershed.
- It reproduced published band volumes from three external studies.
- It does not size bands.

GelAnalyzer (free core, version 26.1.1 in 2026) and ImageJ's Gels tool are the incumbents for lane profiles and volumes. Capillary systems (Bioanalyzer, Fragment Analyzer) are vendor-rated at about ±10% and ±5% sizing accuracy, and resolve close sizes better than slab gels.

### Cited Findings
- **GelGenie dataset:**
  - 524 images in the main split (420 train / 50 validation / 54 test).
  - Mostly agarose (438) with 20 PAGE; mixed 8-bit (195) and 16-bit (263).
  - Imagers: BioDoc-It 409, Bio-Rad 47, Fujifilm FLA-5100 2.
  - Stains: GelRed 367, SYBR Safe 78, dual 11, EtBr 2.
  - 66 images come from the public RGP Caps archive.
  - Masks were hand-painted in QuPath, about 100 fully manual and the rest model-assisted.
  — [Aquilina et al. 2025](https://doi.org/10.1038/s41467-025-59189-0)
- **GelGenie models and performance:**
  - Models: U-Net with a ResNet-18 encoder (about 57 MB); nnU-Net v2 as an upper bound.
  - Test Dice: U-Net 0.82, nnU-Net 0.83, watershed 0.51.
  - Per-band segmentation accuracy (2,622 bands): 74%, 78% and 27%.
  - A lane-level comparison against GelAnalyzer is shown in the figures; counts are not in the text.
  - Fine-tuning on 20 DNA-origami gels fixed missed sharp bands.
  - An external set of 25 images from five researchers, including protein PAGE absent from training, reached Dice >0.8 after percentile normalization.
  — [Aquilina et al. 2025](https://doi.org/10.1038/s41467-025-59189-0)
- **GelGenie "reproduce the published result" checks:**
  - An in-house biomarker assay (8 gels): "very similar" band volumes.
  - A DNA strand-displacement study (4 gels): volumes "closely matched" the authors' ImageJ results.
  - A nanoswitch biomarker assay: matched "in the majority of cases" after fine-tuning; very faint bands were painted by hand.
  - No formal agreement statistics (correlation or Bland–Altman) were reported.
  — [Aquilina et al. 2025](https://doi.org/10.1038/s41467-025-59189-0)
- **GelGenie software:** a QuPath 0.5.1 extension plus a Python framework, with models on HuggingFace and BioImage.io.
  - Code: [github.com/mattaq31/GelGenie](https://github.com/mattaq31/GelGenie)
  - Preprint: [bioRxiv 2024, doi:10.1101/2024.09.06.611479](https://doi.org/10.1101/2024.09.06.611479)
- **GelAnalyzer** has automatic lanes and bands, profile background correction, Rf-based distortion correction and a band volume ratio. Its authors ask for citation by name, version, website and authors. — [GelAnalyzer](http://www.gelanalyzer.com/)
- **ImageJ Gels** is manual peak-area measurement on lane profiles with user-drawn baselines. — [ImageJ docs](https://imagej.net/ij/docs/menus/analyze.html)
- **PyElph** is a software tool for gel image analysis and phylogenetics. — [Pavel & Vasile 2012, BMC Bioinformatics 13:9, doi:10.1186/1471-2105-13-9](https://doi.org/10.1186/1471-2105-13-9)
- **GelBuddy** does automated band mapping using background information. — [Zerr & Henikoff 2005](https://doi.org/10.1093/nar/gki580)
- **Capillary vs agarose:**
  - Agilent's technical overview rates Bioanalyzer DNA 1000 sizing at ±10% and the Fragment Analyzer Small Fragment kit at ±5% or better. These are vendor figures, per a search-engine summary. — [Agilent technical overview 5994-5024EN](https://www.agilent.com/cs/library/technicaloverviews/public/technical-overview-comparison-small-dna-fragment-analysis-5994-5024en-agilent.pdf)
  - An independent evaluation of Bioanalyzer DNA sizing and quantification exists: [Panaro et al. 2000, Clin Chem 46:1851, doi:10.1093/clinchem/46.11.1851](https://doi.org/10.1093/clinchem/46.11.1851). I verified its metadata only, not its numbers.

### Inferences
- GelGenie solves segmentation, not sizing or genotyping. BenchAnalyst's ladder fit, sizing uncertainty and genotype calls are complementary.
- A sensible architecture would use GelGenie, or a similar U-Net, for band masks, then BenchAnalyst's sizing and rule engine.
- GelGenie's literature reproductions (volumes vs the original authors' ImageJ values) are a ready template for "reproduce the result" tasks (section 13).
- Against capillary electrophoresis, agarose sizing with a good local fit can approach a few percent error. BenchAnalyst should not report agarose sizes with tighter precision than about ±2–5% unless calibration evidence supports it.

### Gaps
- I did not find a peer-reviewed head-to-head of agarose versus capillary sizing accuracy on the same fragments in recent literature. Panaro et al. 2000 is the likely candidate, but its numbers were not retrieved.
- GelGenie's precision, recall and Hausdorff values are in supplementary tables I did not read.

---

## 13. Public data usable as "reproduce the published result" benchmark tasks

### Takeaway
Raw blots paired with published densitometry exist but are scattered. The best concrete candidates:
- **Pillai-Kastoori et al. 2020:** raw Image Studio files on Mendeley Data, CC BY 4.0, paired with the published analysis.
- **Open-access methods papers** (Butler 2019, Taylor 2013, Janes 2015) whose figures and supplements report dilution-series numbers that can be checked.
- **Uncropped-blot deposits** on Mendeley Data and Figshare.
- **Nature-family Source Data**, which policy requires to include unprocessed blots.

For DNA gels, the GelGenie Zenodo set is the standout:
- 575 images with masks, including 35 ladder-quantitation gels with known masses and a 25-image external test set.
- The three published studies GelGenie re-quantified.

Genotyping gels with stated genotypes are best taken from open-access CRISPR genotyping method papers. I found no curated dataset.

### Cited Findings

**Western blots**
- Mendeley Data, "Data for: A systematic approach to quantitative Western blot analysis":
  - L. Pillai, J. Harford, A. Schutz-Geschwender; 5 Feb 2020; doi:10.17632/vwcy56z5jh.1; CC BY 4.0.
  - Described as "Raw Image files to be opened with ImageStudio software". The file list did not render, so the contents are unverified.
  — [Mendeley dataset vwcy56z5jh](https://data.mendeley.com/datasets/vwcy56z5jh); paired paper [Pillai-Kastoori et al. 2020](https://doi.org/10.1016/j.ab.2020.113608)
- Butler et al. (2019, open access) report concrete checkable values: the Fam3a raw 5.9-fold vs interpolated 3.9-fold vs true 4-fold; ENPP1 3.4-fold with fit y = 702615x (R² = 0.993); Fam3a fit y = 318398x − 1411334 (R² = 0.996). Supplementary tables S2, S7–S9 are referenced. — [Butler et al. 2019](https://doi.org/10.1155/2019/5214821)
- Taylor et al. (2013, open access): ADH and GAPDH dilution series on film vs imager, with specific linear ranges and Pearson p-values. Examples: stain-free total protein p = 0.0398; GAPDH on imager p = 0.155. — [Taylor et al. 2013](https://doi.org/10.1007/s12033-013-9672-6)
- Janes (2015, PMC open): dilution series for seven targets at two methanol concentrations, and p-Smad2 normalization CVs (21% → 9% with GAPDH; 7–8% with combined controls), with supplementary files S1–S3 referenced. — [Janes 2015](https://doi.org/10.1126/scisignal.2005966)
- Kreutz et al. (2007) state that their immunoblot data set (>3,600 points) "can be downloaded from our website www.fdm.uni-freiburg.de/~ckreutz/data". Current availability is unverified. — [Kreutz et al. 2007](https://doi.org/10.1093/bioinformatics/btm397)
- Uncropped or raw blot deposits:
  - "Full-length Western blot images for Vishy et al., 2024": [doi:10.17632/8t4y3f8zs8.1](https://data.mendeley.com/datasets/8t4y3f8zs8)
  - "Supplemental Dataset – Uncropped images from western blots": [Mendeley ddp37jn9z5](https://data.mendeley.com/datasets/ddp37jn9z5)
  - A 2025 Mendeley deposit of original WB images: [doi:10.17632/d8gst4jbh9.1](https://data.mendeley.com/datasets/d8gst4jbh9)
  - PLOS ONE Figshare "Raw images of blots gel", including gels used for densitometry: [plos.figshare 27768118](https://plos.figshare.com/articles/journal_contribution/Raw_images_of_blots_gel_/27768118)
  - These were found by search; I did not inspect their files.
- Nature Portfolio policy requires unprocessed gel and blot images published with accepted papers, ordered to match the figures. This makes Nature-family Source Data a systematic source of raw-image plus published-figure pairs. — [Nature figure guide](http://research-figure-guide.nature.com/figures/image-integrity/)
- AI-generated vs authentic blot images, for integrity tasks: 48 + 48 images deposited on Figshare by Gosselin (2024). — [arXiv:2407.10308](https://arxiv.org/abs/2407.10308)

**DNA gels**
- GelGenie Zenodo dataset, "Segmented Gel Electrophoresis Images used for Training GelGenie Models" (v3, 13 Jan 2025; doi:10.5281/zenodo.14641949; CC BY 4.0; 957 MB):
  - 575 images with 8-bit masks (0 = background, 1 = band).
  - Folders: matthew_gels 301, matthew_gels_2 85, nathan_gels 37, quantitation_ladder_gels 35, stella_gels_for_finetuning 26, external_gels 25 (unseen test set), lsdb_gels 66 (masks only; images from RGP Caps).
  - quantitation_ladder_gels generated the paper's Fig. 1 ladder-quantitation data.
  — [Zenodo 14641949](https://doi.org/10.5281/zenodo.14641949)
- RGP Caps (Rice Genome Research Program; NIAS; CC BY-SA; doi:10.18908/lsdba.nbdc00318-05-000):
  - 332 PCR markers (161 STS, 171 CAPS) for Nipponbare vs Kasalath polymorphism.
  - For each marker: primer sequences, Nipponbare amplicon size and restriction enzyme.
  - GelGenie drew 66 agarose images from it.
  - CAPS markers are PCR plus restriction-digest genotyping, so they combine expected sizes with digests. The description page did not confirm per-lane genotype calls.
  — [RGP Caps description](https://dbarchive.biosciencedbc.jp/en/rgp-caps/desc.html); [Aquilina et al. 2025](https://doi.org/10.1038/s41467-025-59189-0)
- Genotyping gels with stated genotypes, in open-access figures:
  - Heteroduplex agarose genotyping of CRISPR mice: [Bhattacharya & Van Meir 2019 (PMC6418129)](https://doi.org/10.1038/s41598-019-39950-4)
  - PAGE heteroduplex genotyping of 6 CRISPR strains, F0–F2, with mosaics: [Zhu et al. 2014 (PMC4168274)](https://doi.org/10.1038/srep06420)
- The three external studies GelGenie re-quantified (the paper's refs 39–41) supply published band volumes to reproduce. — [Aquilina et al. 2025](https://doi.org/10.1038/s41467-025-59189-0)

### Inferences
**Candidate WB benchmark tasks:**
1. Given the raw Pillai-Kastoori Image Studio files, recover the paper's normalized values.
2. Given a Butler-style dilution series, detect hyperbolic saturation and recover the true 4-fold difference by interpolation.
3. Given a Nature Source Data uncropped blot plus the published bar graph, reproduce the fold changes and detect any crop or splice.

**Candidate gel benchmark tasks:**
1. Ladder mass prediction on GelGenie's quantitation_ladder_gels, with error compared against GelGenie and GelAnalyzer.
2. Sizing of held-out ladder bands (leave-one-out) across the 575 images.
3. Genotype calls on figure gels from Bhattacharya 2019 and Zhu 2014, scored against the stated genotypes.
4. CAPS-digest interpretation using RGP Caps marker definitions.

**Licensing:** check each deposit's licence. Figures in non-OA papers should not be redistributed; the GAN-Blot preprint reportedly withheld publication crops for this reason.

### Gaps
- I found no LI-COR-published "example dataset" for quantification. The Pillai-Kastoori Mendeley deposit, by LI-COR authors, is the closest. LI-COR's Image Studio sample files were not located.
- I found no curated public dataset of mouse genotyping gels with ground-truth genotypes. A benchmark would have to be assembled from open-access figures or collected in-lab.
- I did not open any of the listed deposits' files to confirm content, image bit-depth or presence of quantification tables.

---

## 14. What an AI analysis agent needs to do this well (beyond BenchAnalyst's current tools)

### Takeaway
BenchAnalyst's current image steps match the core of published practice. The gaps are mostly:
- **upstream:** validation evidence such as dilution series and antibody pillars;
- **across blots and replicates:** pooled-reference normalization, explicit n, log-scale statistics;
- **sensitivity analysis:** background and normalizer choices;
- **integrity and reporting:** uncropped annotated outputs, splice and duplication checks, methods text;
- **domain-rule engines:** genotype calls gated on controls, heteroduplex logic, digest pattern matching.

### Cited Findings
- **Western blots:**
  - Quantitation requires an LDR established per antibody on a pooled-sample dilution series, with load at the LDR midpoint. — [Taylor & Posch 2014](https://doi.org/10.1155/2014/361590); [LI-COR handbook](https://licorbio.com/support/contents/applications/western-blots/normalization-handbook.html)
  - Biochemical saturation and non-proportionality must be tested (linear vs hyperbolic, F-test) and handled by standard-curve interpolation. — [Butler et al. 2019](https://doi.org/10.1155/2019/5214821)
  - The zero-intercept check catches background errors. — [Janes 2015](https://doi.org/10.1126/scisignal.2005966)
  - Total-protein normalization is preferred, and housekeeping proteins need evidence. — [Aldridge et al. 2008](https://doi.org/10.1016/j.jneumeth.2008.05.003); [Eaton et al. 2013](https://doi.org/10.1371/journal.pone.0072457); [LI-COR quoting JBC](https://licorbio.com/support/contents/applications/western-blots/normalization-handbook.html)
  - Single loading-control ratios behave poorly statistically; aggregate several controls. — [Janes 2015](https://doi.org/10.1126/scisignal.2005966)
  - Across blots, use a pooled reference in every blot, and avoid faint single-point normalization. — [Taylor & Posch 2014](https://doi.org/10.1155/2014/361590); [Degasperi et al. 2014](https://doi.org/10.1371/journal.pone.0087293)
  - Analyse on the log scale. — [Kreutz et al. 2007](https://doi.org/10.1093/bioinformatics/btm397)
  - Make n the independent experimental unit. — [Lazic 2010](https://doi.org/10.1186/1471-2202-11-5); [Vaux et al. 2012](https://doi.org/10.1038/embor.2012.36)
  - Densitometry choices can flip conclusions and must be documented. — [Gassmann et al. 2009](https://doi.org/10.1002/elps.200800720)
  - Reporting norms: uncropped images, MW markers, dot plots, load and antibody identifiers. — [Kroon et al. 2022](https://doi.org/10.1371/journal.pbio.3001783); [Nature figure guide](http://research-figure-guide.nature.com/figures/image-integrity/)
  - Integrity: duplication and splice detection, no selective adjustment. — [Bik et al. 2016](https://doi.org/10.1128/mBio.00809-16); [Rossner & Yamada 2004](https://doi.org/10.1083/jcb.200406019)
  - Antibody validation pillars. — [Uhlén et al. 2016](https://doi.org/10.1038/nmeth.3995)
- **DNA gels:**
  - Local reciprocal sizing beats semi-log, with sequence effects of about 3%. — [Elder & Southern 1983](https://doi.org/10.1016/0003-2697(83)90369-X)
  - Stain and conformation alter migration. — [Lee et al. 2012](https://doi.org/10.3791/3923)
  - Genotyping controls and rules. — [JAX](https://www.jax.org/jax-mice-and-services/customer-support/technical-support/genotyping/troubleshooting)
  - Heteroduplex and mosaic logic. — [Bhattacharya & Van Meir 2019](https://doi.org/10.1038/s41598-019-39950-4); [Zhu et al. 2014](https://doi.org/10.1038/srep06420)
  - Band-volume quantitation error up to about 40%; segmentation by U-Net. — [Aquilina et al. 2025](https://doi.org/10.1038/s41467-025-59189-0)

### Inferences
**Western blot additions, in priority order:**
1. **Dilution-series module.** Detect standard-curve lanes, fit proportional, affine and hyperbolic models, run the F-test and intercept check, compute the combined linear range of target and normalizer, and interpolate unknowns when the target is non-proportional.
2. **Total-protein lane normalization.** Register the stain-free, REVERT, Ponceau or Coomassie image to the immunoblot. Integrate whole lanes at low rolling radius, compute the lane normalization factor, and flag lanes with anomalous profiles (degradation, bubbles, smears).
3. **Housekeeping sanity checks.** Report housekeeping saturation and plateau. Report housekeeping variation versus total protein; a treatment-correlated housekeeping protein means it is regulated. Offer averaging of several housekeeping proteins.
4. **Cross-blot layer.** Identify the pooled reference lane per blot and express everything relative to it. Never reuse normalization factors across blots. Warn if group comparisons span blots without a reference.
5. **Replicate and statistics layer.** Build an explicit design table (sample → lane → blot → experiment). Log-transform; use a mixed model or a blot-blocked test. Show fold change with a CI and individual points. Warn on pseudoreplication and on control-fixed-at-1 tests. Report exact n, test and p.
6. **Sensitivity report.** Re-run with alternative backgrounds (radius sweep, border-median, profile-baseline) and normalizers, and state whether the conclusion holds.
7. **Specificity and identity.** Calibrate the protein MW ladder (log MW vs Rf) and compare the band to the expected MW. List extra bands on the full-length blot. Ingest antibody metadata (RRID, catalogue number, validation pillar) as structured input.
8. **Phospho/total.** Pair modification-specific and total-protein signals per lane. Flag stripping and reprobing without a completeness check.
9. **Integrity pre-flight.** Detect duplicated regions (including flips and shifts), splice discontinuities, clipped backgrounds and cloned patches. Compare figure crops with source images. Never alter images except whole-image linear adjustments, and log them.
10. **Reporting.** Produce an uncropped annotated image, a per-lane table, a dot plot and a methods paragraph covering the JBC/Nature/Kroon items.

**DNA gel additions:**
1. **Sizing.** Default to local reciprocal (Local Southern) or a monotone spline. Estimate uncertainty from leave-one-out ladder residuals plus a sequence-effect floor. Flag extrapolation. Use dual-ladder smile validation. Check that ladder and sample stain conditions match.
2. **Genotyping rule engine.** Driven by assay definitions (allele → expected bands, heteroduplex expected or not). Gate calls on NTC, WT, het and hom controls. Exclude primer-dimer and dye-front bands. Use "uncertain" or "no call" outcomes. Check Mendelian consistency against parents. Handle mosaic F0 samples. Apply mix-and-re-anneal logic for homozygous indels.
3. **Digest interpreter.** Run an in-silico digest from sequence and enzyme. Match observed fragments within the sizing tolerance. Model co-migrating fragments (a doublet shows about twice the expected intensity per bp) and fragments below the resolution or detection limit. Flag partial digests (bands summing to more than the parent) and uncut supercoiled forms. These rules are standard molecular biology; I found no primary source for them in this session.
4. **Quantitation caveats.** Label band-intensity comparisons as semi-quantitative, propagate the roughly 40% per-lane mass error, and recommend qPCR or ddPCR for expression or copy number.
5. **Segmentation.** Consider GelGenie U-Net masks (BioImage.io models) as a front end, with BenchAnalyst's lane, ladder and rule logic downstream. Validate on GelGenie's external_gels set.

### Gaps
- No published end-to-end benchmark evaluates an automated agent on WB quantification against ground truth. Task design (section 13) would be novel.
- The digest-interpretation rules (doublets, partial digests, supercoiled forms) are textbook practice, but I did not retrieve a citable primary source this session.
