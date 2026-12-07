# How published studies analyse flow cytometry, ELISA and multiplex immunoassay data (for the BenchAnalyst agent)

Scope note. Researched 2026-12-05. Sources are primary methods papers, guidelines, benchmark studies, and a few vendor documents (marked as vendor). Facts come from abstracts or full text fetched in this session. Where only a search-engine summary was available, the bullet says so. BenchAnalyst baseline at the time of writing:
- flow: compensation, transforms, threshold and 2-D gating, GMM clustering, frequencies;
- ELISA: blank, 4PL with 1/y² weighting, quantifiable range, dilution;
- multiplex: 4PL/5PL per analyte, with ranges from recovery and CV.

The "Inferences" sections say what real practice adds beyond that baseline.

---

## Q1. Flow cytometry: the analysis sequence in published work (QC, compensation/unmixing, transforms, gating, controls, reporting units)

### Takeaway
Published flow analyses follow a broadly shared order:
1. acquisition QC (flow-rate/time anomalies);
2. compensation or spectral unmixing (including autofluorescence);
3. a display/analysis transform (logicle/biexponential or arcsinh with a platform-specific cofactor);
4. a hierarchical gating strategy: scatter/debris, singlets, live cells, lineage, then subsets;
5. gate placement set from controls (FMO and unstimulated controls, not isotype controls);
6. reporting as % of parent, % of live/CD45+, or absolute counts.

The step that most drives disagreement between analysts is gate placement, especially for dim, rare or continuous populations. Compensation error and transform choice also change results, and automated pipelines are sensitive to them.

### Cited Findings
**Acquisition QC**
- Erroneous events such as clogs, speed changes and slow sample uptake can influence downstream analysis and even cause false discoveries, and they are hard to detect by eye. PeacoQC (2022) removes them per channel using density peaks plus isolation-tree and MAD distances. It was compared against flowAI, flowClean and flowCut. It filtered all anomaly types in flow, mass and spectral data, where the other tools each struggled with at least one type, and it had the highest median balanced accuracy. Its default parameters worked on 15 of 16 public datasets. — [Emmaneel et al. 2022, Cytometry A 101:325–338](https://doi.org/10.1002/cyto.a.24501)
- Earlier automated QC tools: flowAI — [Monaco et al. 2016, Bioinformatics 32:2473–2480](https://doi.org/10.1093/bioinformatics/btw191); flowClean — [Fletez-Brant et al. 2016, Cytometry A 89:461–471](https://doi.org/10.1002/cyto.a.22837)

**Compensation and spectral unmixing**
- Compensation artefacts are unavoidable. Photon-counting statistics add a nonlinear error to compensated parameters, and measurement and log-binning errors add linear errors. These errors are worst for red/far-red fluorochromes and large spillover, cause events to pile up on the axis and apparent "undercompensation", and "can easily lead to incorrect conclusions." — [Roederer 2001, Cytometry (PubMed 11746088)](https://pubmed.ncbi.nlm.nih.gov/11746088/)
- AutoSpill (2021): the way spillover coefficients are computed from single-colour controls had "remained essentially unchanged since its inception." AutoSpill automatically gates the single-stain controls, fits robust linear regression and refines iteratively. It can treat autofluorescence as an endogenous dye using an unstained control, and spectral cytometry still needs unmixing. — [Roca et al. 2021, Nat Commun 12](https://doi.org/10.1038/s41467-021-23126-8)
- Spectral (full-spectrum) cytometry uses unmixing with non-square matrices. — [Novo, Grégori & Rajwa 2013, Cytometry A 83:508–520](https://doi.org/10.1002/cyto.a.22272)
- Extracting autofluorescence during full-spectrum unmixing is critical for unmasking dim signals and low-abundance markers. Cell-subset-specific autofluorescence profiles can be isolated. — [Jameson et al. 2022, Cytometry A 101:922–941](https://doi.org/10.1002/cyto.a.24555) (PubMed 35349225; [PMC9519814](https://pmc.ncbi.nlm.nih.gov/articles/PMC9519814/))
- Example of a 40-colour full-spectrum panel (a typical modern OMIP): [Park, Lannigan & Jaimes 2020, OMIP-069, Cytometry A 97:1044–1051](https://doi.org/10.1002/cyto.a.24213)

**Transforms**
- The logicle display avoids the deceptive effects of log scaling for low signals and compensated (negative) data. — [Parks, Roederer & Moore 2006, Cytometry A 69:541–551](https://doi.org/10.1002/cyto.a.20258)
- The choice of transform (arcsinh, biexponential, linlog, Box-Cox) "can influence the output of automated gating." Its parameters have non-intuitive effects, and the best choice is data-specific. Finak et al. proposed maximum-likelihood optimisation of the parameters. — [Finak et al. 2010, BMC Bioinformatics 11](https://pmc.ncbi.nlm.nih.gov/articles/PMC3243046/)
- Conventional arcsinh cofactors are 5 for mass cytometry and 150 for fluorescence flow cytometry (HDCytoData vignette). — [HDCytoData vignette, Bioconductor](https://bioconductor.org/packages/release/data/experiment/vignettes/HDCytoData/inst/doc/HDCytoData_package.html). CATALYST also defaults to cofactor 5 for CyTOF. — [CATALYST preprocessing vignette](https://bioconductor.org/packages/release/bioc/vignettes/CATALYST/inst/doc/preprocessing.html)

**Controls and gate placement**
- Controls fall into classes: instrument setup, staining/gating controls (FMO, isotype, unstained), and biological controls. Which to use "is a matter of some debate." — [Maecker & Trotter 2006, Cytometry A 69:1037–1042](https://doi.org/10.1002/cyto.a.20333)
- Isotype controls have long been argued against for setting positivity, e.g. "Isotype controls in the analysis of lymphocytes and CD34+ stem and progenitor cells by flow cytometry—time to let go!" — [Keeney et al. 1998, Cytometry (PubMed 9879645)](https://pubmed.ncbi.nlm.nih.gov/9879645/). Background-fluorescence controls for clinical flow are reviewed in [Hulspas et al. 2009, Cytometry B 76:355–364](https://doi.org/10.1002/cyto.b.20485)
- In a 110-lab intracellular cytokine staining (ICS) proficiency panel, placement of the cytokine-positive gate was the most influential analysis step:
  - The recommended gate excludes negatives, includes high and low positives, and starts just outside the negative "halo".
  - Gates set too far out gave false positives in 64% of labs, against 11% with adequate gates.
  - Gates set too close raised the median CD4 background to 0.08%, against 0.03%.
  - Other recommendations: include dim CD3/CD4/CD8 events (in central review only 44–51% of labs did, though 74–76% said they did); handle CD4+CD8+ double positives explicitly; use one gate set for all samples of a donor; avoid biexponential settings that push populations against the axis.
  - The panel's files had no FMO, doublet-exclusion or dead-cell controls. Singlet gating is named as a false-positive source.
  — [McNeil et al. 2013, Cytometry A 83:728–738 (PMC4443815)](https://pmc.ncbi.nlm.nih.gov/articles/PMC4443815/)

**Reporting units**
- Absolute counts come from either dual-platform methods (cytometer % multiplied by a haematology-analyser count, traditionally the reference despite "many conceptual and technical limitations") or single-platform bead-based methods. Single-platform methods have fewer sources of variability and better multicentre CVs, so they are candidates for the new gold standard. Precise reverse pipetting matters. — [Brando et al. 2000, Cytometry (PubMed 11135287)](https://pubmed.ncbi.nlm.nih.gov/11135287/)

**Guidelines**
- Comprehensive community guidelines with tips, pitfalls and human/mouse phenotype tables: second edition [Cossarizza et al. 2019, Eur J Immunol 49:1457–1973](https://doi.org/10.1002/eji.201970107); third edition [Cossarizza et al. 2021, Eur J Immunol 51:2708–3145](https://doi.org/10.1002/eji.202170126). Not read in full in this session.
- Overview reviews: [Saeys, Van Gassen & Lambrecht 2016, Nat Rev Immunol 16:449–462](https://doi.org/10.1038/nri.2016.56); [Liechti et al. 2021, Nat Immunol 22:1190–1197](https://doi.org/10.1038/s41590-021-01006-z); [Lugli, Roederer & Cossarizza 2010, Cytometry A 77:705–713](https://doi.org/10.1002/cyto.a.20901)
- Event counts: Roederer's editorial "How many events is enough? Are you positive?" — [Roederer 2008, Cytometry A 73:384–385](https://doi.org/10.1002/cyto.a.20549). An ICS quality-assurance programme found that the number of collected events was a key source of inter-lab variability, along with gating strategy and instrument setup. — [Jaimes et al. 2011, J Immunol Methods 363:143–157 (PMC3003767)](https://pmc.ncbi.nlm.nih.gov/articles/PMC3003767/)

### Inferences
- Beyond threshold/2-D gates and GMM, the agent needs:
  - acquisition-QC filtering (time/flow-rate anomaly removal in the PeacoQC/flowAI style);
  - explicit singlet (FSC-A vs FSC-H) and viability gates as standard first steps;
  - single-stain-control-driven spillover estimation (AutoSpill-style robust regression), not only applying a given matrix;
  - for spectral data, unmixing with an autofluorescence channel.
- Transforms should be platform-aware (cofactor about 150 for fluorescence, 5 for CyTOF, or logicle with fitted width), and the agent should record the parameters, because they change automated gate positions.
- Gate placement should be anchored to FMO/unstimulated controls and held constant across samples from the same donor or experiment (McNeil's rules). The agent should flag when a gate sits on the edge of a continuous distribution, when populations pile up on an axis, or when dim cells are excluded.
- Every reported frequency should carry its denominator (% of parent, % of live, % of CD45+) and, when beads or cell counts exist, an absolute count. Absolute counts need bead-count metadata, which is a separate input type.
- Each reported population should carry its event count. Below a few hundred events the Poisson CV of a frequency becomes large. That is the standard counting-statistics argument; no specific threshold was verified here.

### Gaps
- Margin-event (off-scale) handling and the time gate are standard steps but I found no primary paper quantifying their effect. The Cossarizza guidelines cover them but were not read in full.
- I did not verify a primary source for the "150" arcsinh cofactor beyond the HDCytoData vignette (Bendall et al. 2011 Science was not fetched).
- Specific rules for backgating were not found in a citable primary source.

---

## Q2. Flow cytometry: automated gating and clustering methods and their benchmarks (FlowCAP-I/II/IV and later)

### Takeaway
FlowCAP showed that by 2013 automated methods could reproduce expert gates well (best single method mean F ≈ 0.89; an ensemble ≈ 0.92). Sample classification was easy for strong signals such as AML but hard for subtle ones. Predicting clinical outcome (FlowCAP-IV) was much harder: only 2 of 7 approaches were significant.

In high-dimensional data, FlowSOM, PhenoGraph and X-shift repeatedly rank near the top, with FlowSOM the fastest. Supervised auto-gating works when populations are pre-defined. Clinical uptake of automation is still limited.

### Cited Findings
**FlowCAP-I (population identification)**
- Design: 5 datasets (GvHD, DLBCL, WNV, ND, HSCT); 14 groups; 36 results; F-measure against manual gating.
- Best single method: ADICyt, mean F 0.89 (Challenges 1–2) and 0.95 when the population count was given. Manual tuning did not raise the top mean. Supplying training gates helped supervised methods.
- An ensemble of all methods reached mean F 0.92 (Challenge 1) and 0.93 (Challenge 4), beating individual algorithms.
- Eight analysts from five institutions re-gated two datasets, and their gates "varied widely, especially for small populations." The ensemble fell within the range of the manual results.

— [Aghaeepour et al. 2013, Nat Methods 10:228–238 (PMC3906045)](https://pmc.ncbi.nlm.nih.gov/articles/PMC3906045/); [DOI](https://doi.org/10.1038/nmeth.2365)

**FlowCAP-II (sample classification)**
- AML: 12 of 25 algorithms classified all 359 samples perfectly.
- HVTN: several methods reached F = 1.0.
- HEU vs UE: no algorithm performed well, possibly because those samples are not classifiable with the markers used. — same source.

**FlowCAP-IV (clinical outcome)**
- Seven groups predicted time to AIDS progression in 384 HIV+ subjects from antigen-stimulated PBMC with a 14-colour panel. Only two approaches (FlowReMi.1 and flowDensity–flowType–RchyOptimyx) had significant predictive value on the blinded test set. — [Aghaeepour et al. 2016, Cytometry A 89:16–21 (PubMed 26447924)](https://pubmed.ncbi.nlm.nih.gov/26447924/); [DOI](https://doi.org/10.1002/cyto.a.22732)

**High-dimensional clustering benchmarks**
- Weber & Robinson 2016: FlowSOM, X-shift, PhenoGraph, Rclusterpp and flowMeans performed well against expert manual gates. FlowSOM had "extremely fast runtimes." Preprocessed data are in FlowRepository FR-FCM-ZZPH and code is on GitHub. — [Weber & Robinson 2016, Cytometry A 89:1084–1096](https://doi.org/10.1002/cyto.a.23030)
- Liu et al. 2019 compared 9 methods on 6 CyTOF datasets:
  - LDA (supervised) reproduced manual labels most precisely.
  - PhenoGraph and FlowSOM were the best unsupervised methods for precision, coherence and stability.
  - PhenoGraph and X-shift found refined sub-clusters, while FlowSOM and DEPECHE merge similar clusters.
  - FlowSOM is stable as sample size grows.
  — [Liu et al. 2019, Genome Biol 20](https://doi.org/10.1186/s13059-019-1917-7)
- Liu et al. 2024 compared 23 unsupervised and 4 supervised methods on 6 datasets:
  - Unsupervised: no method dominated. PAC-MAN, CCAST, FlowSOM, flowClust and DEPECHE were strong.
  - Supervised: DeepCyTOF and CyTOF Linear Classifier were best.
  - Five human raters gated the same data, with pairwise Cohen's κ of about 0.42–0.86. Agreement was lower at the second gating layer. Raters differed in subpopulation granularity (one defined 39 subsets, another 24) and in which markers they split on.
  - The authors advise against auto-gating for tissue samples such as placental villi.
  — [Liu et al. 2024, Brief Bioinform 26:bbae633 (PMC11630031)](https://pmc.ncbi.nlm.nih.gov/articles/PMC11630031/)

**Method papers**
- FlowSOM — [Van Gassen et al. 2015, Cytometry A 87:636–645](https://doi.org/10.1002/cyto.a.22625)
- PhenoGraph — [Levine et al. 2015, Cell 162:184–197](https://doi.org/10.1016/j.cell.2015.05.047)
- CITRUS (stratifying signatures linked to outcome) — [Bruggner et al. 2014, PNAS 111:E2770](https://doi.org/10.1073/pnas.1408792111)
- flowDensity (reproducing manual gates with density-based thresholds) — [Malek et al. 2015, Bioinformatics 31:606–607](https://doi.org/10.1093/bioinformatics/btu677)
- OpenCyto (gating-template pipelines) — [Finak et al. 2014, PLoS Comput Biol 10:e1003806](https://doi.org/10.1371/journal.pcbi.1003806)

**Uptake**
- In a literature survey of automated tools, t-SNE/viSNE, PhenoGraph, SPADE, FlowSOM and Citrus were the most cited. In a UK NEQAS survey, 53% of clinical labs had not adopted automated population identification, and Infinicyt was the most-used tool among those that had. — [Cheung et al. 2021, Cytometry A 99:1007–1021](https://doi.org/10.1002/cyto.a.24320)
- A preprint (GateNet, 2023) claims human-level automated gating from about 10 annotated samples. Not peer-reviewed. — [arXiv 2312.07316](https://arxiv.org/abs/2312.07316)

**Workflows in published high-dimensional studies**
- A typical published workflow is FlowSOM clustering, then optional reproducible manual merging of clusters, then UMAP/t-SNE plus heatmaps, then regression-based differential tests (GLMM for abundance, LMM for marker expression) that can model batch and paired designs. — [Nowicka et al. 2017, F1000Research 6:748](https://doi.org/10.12688/f1000research.11622.3)

### Inferences
- The baseline GMM clustering should be complemented by FlowSOM with metaclustering, the method most published high-dimensional papers actually use, plus a UMAP view for the human-in-the-loop "merge clusters" step.
- For "reproduce the paper" tasks, the target is usually agreement with the authors' manual gates (F-measure/ARI per population) or the authors' reported population frequencies. Benchmarks should score frequency agreement per population with a tolerance tied to the documented inter-analyst spread (see Q3).
- Supervised auto-gating, i.e. learning from a few manually gated files, is a credible feature when a lab's gating template exists. Unsupervised clustering is the fallback when it does not.

### Gaps
- I did not retrieve per-population F-measures for FlowCAP-IV, or a 2025–2026 peer-reviewed head-to-head of deep-learning gating against manual gating in clinical data. A 2026 preprint (FLAG-X) exists but was not evaluated.

---

## Q3. Inter-lab and inter-analyst variability of manual gating (FlowCAP, HIPC, ICS proficiency)

### Takeaway
Gating is one of the largest sources of between-lab variance in flow cytometry. Inter-lab CVs for ICS run about 17–44%, and about 35% for responses above 0.2%. A common gating template or centralised gating cuts this substantially: in one panel the SD was 2.5–25× larger without harmonisation, and within-site CVs ran 43–94% below between-site CVs. Automated gating can match central manual gating with little bias. Rare, dim and multi-gate populations vary most.

### Cited Findings
- Maecker et al. 2005 (ICS across HIV-vaccine labs):
  - Mean inter-lab CV was 17–44% depending on sample type and analysis method.
  - Cryopreserved PBMC gave lower CVs than whole blood.
  - Central analysis with a dynamic gating template cut inter-lab CV by 5–20%.
  - CV was lowest (18–24%) when the mean response was >0.5% IFN-γ+ T cells.
  — [Maecker et al. 2005, BMC Immunol 6:13](https://doi.org/10.1186/1471-2172-6-13)
- Jaimes et al. 2011 (16 labs, 7 proficiency rounds): for responses above 0.2%, inter-lab %CV averaged 35%, with no difference between 4- and 7-colour cocktails. Pass/fail criteria for ICS were then defined. — [Jaimes et al. 2011, J Immunol Methods (PMC3003767)](https://pmc.ncbi.nlm.nih.gov/articles/PMC3003767/)
- McNeil et al. 2013 (110 labs, same 9 FCS files, own strategy then a harmonised strategy):
  - Phase I produced 110 different gating approaches, and reported responses for the same donor ranged from 0 to 1%.
  - The SD was 2.5–25× larger before harmonisation.
  - Mean background fell from 0.07% to 0.02% (CD4) and from 0.13% to 0.05% (CD8).
  - Labs detecting 5–6 true responses rose from 73% to 92%.
  - Labs reporting ≥2 false positives fell from 23% to 9%.
  — [McNeil et al. 2013, Cytometry A 83:728–738 (PMC4443815)](https://pmc.ncbi.nlm.nih.gov/articles/PMC4443815/)
- Finak et al. 2016 (HIPC lyophilised 8-colour panels, 9 sites, CytoTrol plus cryopreserved PBMC):
  - Within-site CVs were 43–94% lower than between-site CVs (mean 73%).
  - Central manual gating reduced cross-centre CVs for nearly all populations.
  - Automated gating (OpenCyto, flowDensity) matched central manual gating with little to no bias.
  - Rare or poorly resolved populations (CD8 activated, IgD+ memory B cells) varied most. In the DC/Mono/NK panel, technical variation overwhelmed biological variation.
  - Lyophilisation degraded IgD staining.
  - The authors recommend centralised or automated gating with one unified strategy.
  - Data and gating templates are on ImmuneSpace.
  — [Finak et al. 2016, Sci Rep 6:20686 (PMC4748244)](https://pmc.ncbi.nlm.nih.gov/articles/PMC4748244/); [DOI](https://doi.org/10.1038/srep20686); [ImmuneSpace Lyoplate project](https://www.immunespace.org/project/HIPC/Lyoplate/begin.view)
- Background: standardised panels for the Human Immunology Project — [Maecker, McCoy & Nussenblatt 2012, Nat Rev Immunol 12:191–200](https://doi.org/10.1038/nri3158); a central laboratory as a harmonisation model for clinical trials — [Maecker, McCoy et al. 2010, Nat Immunol 11:975–978](https://doi.org/10.1038/ni1110-975); EuroFlow standardised clinical panels — [van Dongen et al. 2012, Leukemia 26:1908–1975](https://doi.org/10.1038/leu.2012.120)
- FlowCAP-I's eight-analyst re-gating found wide variation, especially for small populations. — [Aghaeepour et al. 2013 (PMC3906045)](https://pmc.ncbi.nlm.nih.gov/articles/PMC3906045/)

### Inferences
- Scoring tolerance: when an agent reproduces a published frequency from the same FCS files, a disagreement of 20–40% (relative) for small populations is within documented human spread. Major populations (CD3, CD4, CD8 of lymphocytes) should agree much more tightly.
- The agent should treat "same template applied to all files" as a hard requirement. It should not tune gates per sample unless the protocol says so, which is the main lesson of McNeil and Finak.
- The agent should record its gating strategy in machine-readable form (Gating-ML; see Q4) so that variability can be audited.

### Gaps
- No primary 2023–2026 multi-site study of manual gating variability for spectral (30–40-colour) panels was found.

---

## Q4. Reporting standards and how papers report flow results (MIFlowCyt, OMIP, FCS/Gating-ML, repositories)

### Takeaway
MIFlowCyt (2008) defines the minimum metadata. OMIPs publish validated multicolour panels with their gating strategies. FCS 3.2 and Gating-ML 2.0 are the data and gate exchange standards. FlowRepository was the MIFlowCyt-annotated repository tied to publications, but in December 2026 its site shows a "Temporary Suspension of New Experiment Creation" banner. Journal enforcement of reporting standards is weak.

### Cited Findings
- MIFlowCyt, the minimum information about a flow cytometry experiment, is accepted by ISAC and several journals. — [Lee et al. 2008, Cytometry A 73:926–930](https://doi.org/10.1002/cyto.a.20623)
- OMIPs (Optimized Multicolor Immunofluorescence Panels) were introduced as a Cytometry A article type. — [Roederer & Tárnok 2010, Cytometry A 77:811–812](https://doi.org/10.1002/cyto.a.20959). Example: [OMIP-069](https://doi.org/10.1002/cyto.a.24213)
- FCS 3.2 data file standard — [Spidlen et al. 2021 (online 2020), Cytometry A 99:100–102](https://doi.org/10.1002/cyto.a.24225). Gating-ML 2.0 encodes gates so that analyses can be exchanged and reproduced, with open reference implementations — [Spidlen et al. 2015, Cytometry A 87:683–687 (PMC4874733)](https://pmc.ncbi.nlm.nih.gov/articles/PMC4874733/)
- FlowRepository, a repository of MIFlowCyt-annotated datasets tied to publications — [Spidlen et al. 2012, Cytometry A 81:727–731](https://doi.org/10.1002/cyto.a.22106). Status in December 2026: pages carry a "Temporary Suspension of New Experiment Creation" banner, and public experiment pages remain listed. On 2026-12-05 the site returned an expired-certificate error to direct fetch. — [flowrepository.org](https://flowrepository.org/). One core facility advises depositing elsewhere (e.g. Zenodo) — [Univ. Fribourg CAF MIFlowCyt guideline](https://www.unifr.ch/scimed/rcf/en/assets/public/files/CA/CAF-guideline-MIFlowCyt_V1.pdf). Cytometry A recommends FlowRepository but allows alternatives — [ECU Flow Core](https://medicine.ecu.edu/flow-core/data-repositories/)
- MiSet RFC (2019/2020) proposes a universal minimum set of standards for research flow cytometry. Per a search summary of the paper, it notes that few journals endorse documentation of compliance. — [Lucas et al., Cytometry A 97:148–155](https://doi.org/10.1002/cyto.a.23940)
- Automated analysis is promoted as a route to rigour and reproducibility in flow-based clinical research. — [Brinkman 2020, Cytometry A (PMC8043840)](https://pmc.ncbi.nlm.nih.gov/articles/PMC8043840/)
- ImmPort stores FCS-derived results in an `fcs_analyzed_result` table. The table holds population cell number, gating definitions and statistics, with "reported" (as-submitted) and "preferred" (standardised) population names. — [ImmPort data model: fcs_analyzed_result](https://docs.immport.org/datamodel/fcs_analyzed_result/); [FCM derived data template](https://docs.immport.org/datasubmission/templatedocumentation/templates/fcm_derived_data); [Bhattacharya et al. 2014, Immunol Res 58:234–239](https://doi.org/10.1007/s12026-014-8516-1)
- How multi-function results are displayed and tested: pie/bar charts of polyfunctional subsets need thresholding and background handling. SPICE defines a nonparametric permutation test for comparing multi-component distributions between groups. — [Roederer, Nozzi & Nason 2011, Cytometry A 79:167–174 (PMC3072288)](https://pmc.ncbi.nlm.nih.gov/articles/PMC3072288/)

### Inferences
- Typical published flow figures are:
  1. a gating-strategy figure with representative bivariate plots and the hierarchy;
  2. per-sample dot plots of % of parent (or counts per µL) by group, with nonparametric or regression tests;
  3. for high-dimensional data, UMAP/t-SNE coloured by cluster plus a marker-by-cluster heatmap and abundance boxplots.

  An agent's report should produce all three, plus a methods paragraph covering the MIFlowCyt items: instrument and channels, compensation method, transform and parameters, gate definitions, event counts.
- Exporting gates as Gating-ML would make BenchAnalyst outputs interoperable with FlowJo, OpenCyto and similar tools.

### Gaps
- No quantitative meta-research on MIFlowCyt compliance rates in the published literature was found.
- The current OMIP author requirements (e.g. whether data deposition is mandatory) were not retrieved.
- The reason for and timeline of the FlowRepository suspension are unknown.

---

## Q5. Common statistical errors in flow analyses (pseudoreplication, % of parent as independent, multiple comparisons)

### Takeaway
The sample (donor/animal), not the cell or event, is the unit of replication. Published best practice aggregates to per-sample counts or proportions and uses regression or mixed models that respect the design (GLMM for counts, LMM for markers). Frequencies are compositional (they sum to 100% within a parent), so parallel per-population tests are correlated. Testing many populations requires FDR control. Pseudoreplication is common across biology.

### Cited Findings
- In a survey of published animal experiments, only 22% replicated the correct entity–intervention pair, 46% showed pseudoreplication and 32% gave insufficient information. Pseudoreplication inflates N and produces false positives. — [Lazic, Clarke-Williams & Munafò 2018, PLoS Biol](https://doi.org/10.1371/journal.pbio.2005282); see also [Lazic 2010, BMC Neurosci 11:5](https://doi.org/10.1186/1471-2202-11-5)
- SuperPlots show cell-level data with replicate-level summaries, so that the statistic is computed on biological replicates. — [Lord et al. 2020, J Cell Biol 219:e202001064](https://doi.org/10.1083/jcb.202001064)
- Differential abundance in cytometry is best modelled with GLMMs (with overdispersion) on per-sample cluster counts, and marker expression with LMMs. These handle batch and paired designs. — [Nowicka et al. 2017, F1000Research](https://doi.org/10.12688/f1000research.11622.3); diffcyt (high-resolution clustering plus edgeR/limma/GLMM, with FDR) — [Weber et al. 2019, Commun Biol 2](https://doi.org/10.1038/s42003-019-0415-5); cydar (hypersphere testing with spatial FDR control) — [Lun, Richard & Marioni 2017, Nat Methods 14:707–709 (PMC6155493)](https://pmc.ncbi.nlm.nih.gov/articles/PMC6155493/)
- Immune cell fractions are compositional: each part is positive and all sum to a constant, so standard methods "do not appropriately handle correlations between the compositional elements." Log-ratio regression and Dirichlet regression are recommended. — [Yoo et al. 2022, Commun Stat Appl Methods (PMC12176406)](https://pmc.ncbi.nlm.nih.gov/articles/PMC12176406/)
- sccomp models cell-group counts as compositional with group-specific variability. — [sccomp, PNAS 2023 (PMC10438834)](https://pmc.ncbi.nlm.nih.gov/articles/PMC10438834/). A 2026 preprint argues that edgeR/TMM-style tools borrowed from RNA-seq do not handle the constraint and that ANCOM-BC2 or CLR+limma fit flow data better. Not peer-reviewed. — [arXiv 2608.28760](https://arxiv.org/pdf/2608.28760)
- Pooling cells across experiments ignores replicate-to-replicate heterogeneity and may lead to incorrect analysis (Bayesian treatment of pseudoreplication). — [PMC7012913](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC7012913/)
- Batch effects matter. The Krieg anti-PD-1 CyTOF dataset, as packaged in HDCytoData, has a strong batch effect from acquisition on two days, which analyses must model. Per the HDCytoData documentation in search results. — [HDCytoData Krieg_Anti_PD_1 docs (rdrr)](https://rdrr.io/github/lmweber/HDCytoData/man/Krieg_Anti_PD_1_SE.html)

### Inferences
- The agent must never run a t-test or Mann-Whitney across cells or events, and must not treat technical replicate tubes as independent biological replicates. It should aggregate to per-sample values first and refuse or warn if N equals the number of cells.
- When it tests k populations, it should apply BH-FDR and report the number of tests. When the populations are siblings under one parent, it should warn that their changes are not independent (an increase in one forces a decrease in others) and offer CLR/log-ratio or GLMM-based tests.
- It should check balance of acquisition day and batch against groups and include batch as a covariate. This is a concrete failure mode in a well-known public dataset.

### Gaps
- I found no flow-specific meta-research quantifying how often published flow papers commit cell-level pseudoreplication or skip multiple-comparison correction.

---

## Q6. ELISA: standard-curve model, weighting, LLOQ/ULOQ definitions, regulatory acceptance criteria, and below-LOQ handling

### Takeaway
The reference model for ligand-binding assays (LBAs) is 4PL, with 5PL for asymmetric curves, usually weighted. ICH M10 (2022) sets the regulatory bar:
- ≥6 non-zero calibrators plus a blank, optional anchor points;
- back-calculated calibrators within ±20% (±25% at LLOQ/ULOQ), with ≥75% of calibrators passing;
- QC accuracy and precision 20/25%, total error ≤30% (40% at LLOQ/ULOQ);
- ≥2/3 of QCs, and ≥50% at each level, within ±20% for run acceptance.

LLOQ/ULOQ are the lowest and highest calibrators that meet these criteria, not blank + 3 SD. For values below the LOQ, the statistics literature consistently finds substitution (LOD/2, LOD/√2) biased once more than about 5–10% of values are censored, and recommends Tobit, multiple imputation or Kaplan–Meier methods. Applied papers mostly still substitute.

### Cited Findings
**Curve models and weighting**
- "The currently accepted reference model … is the 4-parameter logistic (4-PL) model." Weighting "generally results in improved calibration curve performance." 5PL may improve fit for asymmetric curves. Alternative models (e.g. linear or log-log) should be used "with caution," especially at the curve ends. Calibrator placement and plate layout matter, and fit should be judged by back-calculated agreement for calibrators. — [Findlay & Dillard 2007, AAPS J 9:E260–E267 (PMC2751416)](https://doi.org/10.1208/aapsj0902029)
- 5PL "can dramatically improve the accuracy of asymmetric assays" over 4PL. Some calibrator designs make the regression ill-conditioned. — [Gottschalk & Dunn 2005, Anal Biochem 343:54–65](https://doi.org/10.1016/j.ab.2005.04.035)

**ICH M10 (final guideline, 24 May 2022; section 4 = LBA)** — [ICH M10 Step 4 PDF](https://database.ich.org/sites/default/files/M10_Guideline_Step4_2022_0524.pdf)
- Calibration:
  - ≥6 concentration levels including LLOQ and ULOQ, plus a blank that is excluded from the fit.
  - Optional anchor points below the LLOQ and above the ULOQ, which need not meet criteria.
  - The curve is "most often fitted by a 4- or 5-parameter logistic model"; other models must be justified.
  - Calibrators should be in the same matrix as samples (a surrogate matrix must be justified).
  - Back-calculated calibrators within ±25% at LLOQ/ULOQ and ±20% elsewhere; ≥75% of calibrators (excluding anchors) and ≥6 levels must pass.
  - In study runs, a failing calibrator is dropped and the curve refitted. If the dropped calibrator is the LLOQ or ULOQ, the range shrinks to the next acceptable calibrator and out-of-range samples are re-analysed.
- QCs: at LLOQ, low (≤3× LLOQ), medium (about the geometric mean of the range), high (≥75% of ULOQ) and ULOQ; ≥3 replicates per run in ≥6 runs over ≥2 days. Within- and between-run accuracy within ±20% (±25% at LLOQ/ULOQ); precision ≤20% (≤25%). Total error (|%bias| + %CV) ≤30% (≤40% at LLOQ/ULOQ).
- Selectivity: ≥10 individual matrix sources, spiked at LLOQ and high QC. Blank response < LLOQ in ≥80% of sources; accuracy within ±25% (LLOQ) and ±20% (high) in ≥80% of sources. Also lipaemic and haemolysed samples, and ≥5 patients from relevant disease populations. Interferents include heterophilic antibodies and rheumatoid factor.
- Dilution linearity and hook effect: a dilution QC above the ULOQ is analysed undiluted (for hook) and at ≥3 dilution factors, with ≥3 independent series each. Mean within ±20% after correction and precision ≤20%. Dilution factors used in the study must lie within the validated range.
- Parallelism (section 7.2): a high study sample diluted to ≥3 concentrations; CV of back-calculated concentrations across the series ≤30%. Trends should still be watched even when the criterion passes, and a reporting procedure for non-parallel samples must be defined a priori.
- Run structure: blank, ≥6 calibrator levels, ≥3 QC levels in two sets (or ≥5% of samples). QCs bracket samples, and every plate carries QCs; each plate with its own calibrators is assessed on its own. Run acceptance: calibrators as above, and ≥2/3 of QCs plus ≥50% at each level within ±20%.
- Incurred sample reanalysis: for LBAs, ≥2/3 of repeats within ±30% of the mean (±20% for chromatography).
- Carry-over is generally not an issue for LBAs.

**FDA and EMA**
- FDA has issued M10 as guidance; an HHS copy is dated "Jan 2025 update." — [HHS/FDA M10 guidance](https://www.hhs.gov/guidance/sites/default/files/hhs-guidance-documents/FDA/50093493fnl_M10-Bioanalytical-Method-Validation-and-Study-Sample-Analysis_Jan-2025-update.pdf). Earlier EMA guideline — [EMA 2011 bioanalytical method validation](https://EMA.europa.eu/en/documents/scientific-guideline/guideline-bioanalytical-method-validation_en.pdf)
- Earlier LBA and biomarker frameworks: [DeSilva et al. 2003, Pharm Res 20:1885–1900](https://doi.org/10.1023/B:PHAM.0000003390.51761.3d); fit-for-purpose biomarker validation — [Lee et al. 2006, Pharm Res 23:312–328](https://doi.org/10.1007/s11095-005-9045-3)

**Research-lab practice (Andreasson et al. 2015 SOPs)**
- Signal-based LLOQ: 16 blanks, LLOQ = concentration at blank mean + 10 SD.
- Concentration-based LLOQ/ULOQ: the range over which %CV <20% for most samples.
- Spike recovery "usually 80–120%".
- Parallelism acceptance in the literature varies: %CV ≤30%, <20%, or 75–125% of neat. The authors do not choose one.
- Precision design: 5 replicates × 5 days.

— [Andreasson et al. 2015, Front Neurol 6:179 (PMC4541289)](https://pmc.ncbi.nlm.nih.gov/articles/PMC4541289/)

**Detection limits**
- CLSI-style definitions: LoB = mean(blank) + 1.645·SD(blank); LoD = LoB + 1.645·SD(low-concentration sample); LoQ is the lowest level meeting predefined bias and imprecision goals, and may equal the LoD or be much higher. — [Armbruster & Pry 2008, Clin Biochem Rev 29 Suppl 1:S49–52 (PMC2556583)](https://pmc.ncbi.nlm.nih.gov/articles/PMC2556583/)

**Handling values below the LOQ**
- Lubin et al. 2004: substituting half the detection limit "can be biased unless the percentage of measurements below detection limits is small (5–10%)." Random fill-in can bias variances when ≥30% are censored. Tobit regression and multiple imputation are unbiased. Use MI when individual values are needed downstream. — [Lubin et al. 2004, Environ Health Perspect 112:1691–1696](https://doi.org/10.1289/ehp.7199)
- Helsel 2006: "Substituting values for nondetects should be used rarely, and should generally be considered unacceptable in scientific research." Substitution can create or hide significant differences. — [Helsel 2006, Chemosphere 65:2434–2439](https://doi.org/10.1016/j.chemosphere.2006.04.051)
- Uh et al. 2008, immunology-specific comparison of six methods:
  - Deletion and regression-on-order-statistics extrapolation were biased.
  - Single substitution underestimated variance.
  - Logistic regression lost power.
  - Tobit regression performed well when <30% of values were nondetects.
  - Multiple imputation performed best overall.
  — [Uh et al. 2008, BMC Immunol 9:59 (PMC2592244)](https://pmc.ncbi.nlm.nih.gov/articles/PMC2592244/)
- Common substitution practice in exposure science traces to [Hornung & Reed 1990, Appl Occup Environ Hyg 5:46–51](https://doi.org/10.1080/1047322X.1990.10389587) (widely cited for L/√2 and L/2; full text not read here).
- Clinical-trial statistical analysis plans commonly log10-transform serum cytokines and replace values below the LLOQ with 0.5×LLOQ, per a search summary of trial SAPs. — e.g. [NCT05458102 SAP](https://cdn.clinicaltrials.gov/large-docs/02/NCT05458102/SAP_001.pdf)

### Inferences
- The BenchAnalyst ELISA pipeline should add, in M10 terms:
  1. back-calculation of every calibrator with pass/fail at ±20% (±25% at the ends) and the ≥75% rule;
  2. a "drop failing calibrator, refit, and shrink LLOQ/ULOQ if an end calibrator fails" loop;
  3. anchor-point support, i.e. fitted but not judged;
  4. 4PL versus 5PL selection, by AIC or by back-calculation error, with the 5PL used only when asymmetry is evident;
  5. QC-based run acceptance (the 2/3 and 50%-per-level rule) and total-error computation;
  6. per-plate assessment.
- "Quantifiable range" should be defined by calibrator back-calculation and precision criteria. Blank-based LoB/LoD should be computed separately and labelled.
- Values outside the range should be output as censored (`<LLOQ`, `>ULOQ`) with the limit. Downstream statistics should default to censoring-aware methods (Tobit or MI when <30% censored; KM or generalized-Wilcoxon-type tests otherwise). Substitution should be allowed only as an explicitly labelled sensitivity analysis.
- The 1/y² weighting the agent already uses is a reasonable default, but it should be reported. Findlay & Dillard support weighting in general rather than a specific weight.

### Gaps
- I did not retrieve the FDA 2018 BMV guidance text to compare its LBA numbers with M10; the M10 numbers above are from the primary ICH text.
- No primary source was found that prescribes a specific weighting function (1/y vs 1/y² vs variance-function fits) for ELISA.
- Hornung & Reed (1990) was not read in full.

---

## Q7. ELISA: dilution linearity, parallelism, spike recovery, hook effect, plate and edge effects, replicate CV criteria

### Takeaway
Validation-grade ELISA work checks four things:
- dilution linearity (±20% across ≥3 dilutions);
- hook effect (undiluted vs diluted high samples);
- parallelism of real samples (CV ≤30% across a dilution series);
- spike recovery (usually 80–120%).

It also controls plate position effects. Corner and edge wells read differently, and block-randomised layouts reduce bias. Duplicate-CV cut-offs of about 15–20% are common in practice, but I found no single authoritative source for them.

### Cited Findings
- ICH M10 criteria for dilution linearity, hook, parallelism, and QC placement on every plate: see Q6. — [ICH M10](https://database.ich.org/sites/default/files/M10_Guideline_Step4_2022_0524.pdf)
- Andreasson et al. 2015 procedures:
  - Dilution linearity: spike at about 100–1000× ULOQ, serially dilute to below the LLOQ in duplicate, and plot signal against dilution factor to detect a hook effect.
  - Parallelism: 4 samples with high endogenous levels, ≥3 two-fold dilutions.
  - Spike recovery: 5 samples × 3 spike levels, recovery = (spiked − neat) / theoretical × 100.
  — [Andreasson et al. 2015 (PMC4541289)](https://pmc.ncbi.nlm.nih.gov/articles/PMC4541289/)
- Matrix effects. In multiplex cytokine assays, serum and plasma both inhibit readout (spike recovery below nominal), with donor-to-donor variability. Serum has higher nonspecific background. Dilution "is nonlinear and differentially affects various cytokines," so "all comparisons need to be made among similarly diluted samples." The authors conclude that calculating absolute concentrations in serum or plasma is "inherently inaccurate." — [Rosenberg-Hasson et al. 2014, Immunol Res 58:224–233 (PMC4332596)](https://pmc.ncbi.nlm.nih.gov/articles/PMC4332596/)
- Plate position effects. A block-randomised plate layout in a vaccine-release sandwich ELISA cut mean relative-potency bias from 6.3% to 1.1%, per a search summary of the paper. — [Roselle et al. 2016, Anal Bioanal Chem 408:3969–3979](https://doi.org/10.1007/s00216-016-9469-0)
- In a vendor (Thermo Fisher) application note, edge effects arose from temperature and illumination differences. Corner well A1 read up to 118% of central wells in a stacked-plate 37 °C incubation. Vendor source. — [Thermo Fisher application note D19554](https://assets.thermofisher.com/TFS-Assets/LSG/Application-Notes/D19554.pdf)
- Interference. Heterophilic antibodies cause false results in immunometric (sandwich) assays. — [Bolstad, Warren & Nustad 2013, Best Pract Res Clin Endocrinol Metab 27:647–661](https://doi.org/10.1016/j.beem.2013.05.011). ICH M10 lists heterophilic antibodies and rheumatoid factor as selectivity threats. — [ICH M10](https://database.ich.org/sites/default/files/M10_Guideline_Step4_2022_0524.pdf)
- Kit-lot standard-curve shifts. Feng et al. tracked 5 kit lots over 10 months across 65 plates. Shifts in the standard curve dropped one biomarker's control values. Modelling a reference curve and a per-plate shift factor S (lot means −0.086 to 0.735) cut control inter-assay variability from 62.4% to <9% (R package ELISAtools). — [Feng et al. 2019, PLoS One 14:e0209060 (PMC6469750)](https://pmc.ncbi.nlm.nih.gov/articles/PMC6469750/)

### Inferences
- Beyond the existing "dilution" tool, the agent should have:
  - a hook-effect detector (flag when a higher-dilution replicate back-calculates to more, after correction, than a lower dilution, or when the undiluted signal is below the diluted one);
  - a parallelism check (CV of dilution-corrected concentrations across ≥3 dilutions, flag >30% and monotonic trends);
  - a spike-recovery calculator with an 80–120% default window;
  - a plate-map heatmap of residuals and blank or QC wells by row and column, to flag edge and gradient effects.
- For multi-plate or multi-lot studies, the agent should compare standard-curve parameters across plates and offer a reference-curve shift correction (ELISAtools-style) as a flagged option. It should note when samples were not randomised across plates.
- Per-sample replicate CV should be flagged, with a configurable cut-off (15% or 20% are common lab conventions; no authoritative source was found) and a recommendation to re-run.

### Gaps
- No peer-reviewed primary source was found for a specific duplicate-CV acceptance threshold for research ELISA (15% vs 20%). M10 uses QC precision ≤20% (≤25% at the ends), not per-sample duplicate CV.
- No controlled peer-reviewed study quantifying ELISA edge effects was retrieved; the evidence here is a vendor note and one ABC paper read only through a search summary.

---

## Q8. ELISA: statistics applied afterwards, how results are reported, and documented reproducibility problems with kits

### Takeaway
Cytokine and biomarker concentrations are right-skewed, roughly log-normal. Papers typically log-transform and use parametric tests, or use nonparametric tests (Mann-Whitney/Wilcoxon), and handle values below the LOQ by substitution. Censored-data methods are recommended but less used.

Commercial research ELISA kits have well-documented specificity and reproducibility failures:
- a CUZD1 kit that actually measured CA125;
- irisin kits whose polyclonal antibodies cross-react;
- BDNF kits with inter-assay CVs of 5–20%, higher than claimed;
- large lot-to-lot shifts.

### Cited Findings
- Cytokine measurements are often positively skewed and close to log-normal, so log transformation is common before parametric analysis. — [Uh et al. 2008, BMC Immunol (PMC2592244)](https://pmc.ncbi.nlm.nih.gov/articles/PMC2592244/). In contrast, log transformation "is often not successful" for cytokine data, so Ballenberger et al. use Kaplan–Meier summaries, the generalized Wilcoxon test, and "Tobit regression on ranks" for covariate adjustment. — [Ballenberger et al. 2012, PLoS One (PMC3482200)](https://pmc.ncbi.nlm.nih.gov/articles/PMC3482200/)
- CUZD1: a commercial ELISA marketed for CUZD1 recognised CA125, a nonhomologous cancer antigen, which produced a false pancreatic-cancer biomarker. — [Prassas et al. 2014, Clin Chem 60:381–388](https://doi.org/10.1373/clinchem.2013.215236); warning editorial: [Prassas & Diamandis 2014, Clin Chem Lab Med 52](https://doi.org/10.1515/cclm-2013-1078)
- Irisin: four commercial polyclonal antibodies used in irisin ELISAs cross-reacted with non-specific serum proteins and found no band of the expected size. The authors write that this "call[s] into question all previous data obtained with commercial ELISA kits for irisin." — [Albrecht et al. 2015, Sci Rep 5:8889](https://doi.org/10.1038/srep08889)
- BDNF: five ELISA kits and one multiplex were compared on 40 sera. Inter-assay variation ran from 5% to 20%, higher than manufacturers declared for all but one kit. Two kits were selective for mature BDNF, while the others also detected pro-BDNF. — [Polacchini et al. 2015, Sci Rep 5:17989](https://doi.org/10.1038/srep17989)
- Antibody validation as a general reproducibility problem — [Baker 2015, Nature 521:274–276](https://doi.org/10.1038/521274a)
- Lot-to-lot standard-curve shifts — [Feng et al. 2019 (PMC6469750)](https://pmc.ncbi.nlm.nih.gov/articles/PMC6469750/)
- ELISA vs multiplex limitations and standardisation issues — [Tighe et al. 2015, Proteomics Clin Appl 9:406–422 (PMC6680274)](https://doi.org/10.1002/prca.201400130)

### Inferences
- Reporting conventions an agent should follow:
  - concentrations in mass/volume (pg/mL or ng/mL), corrected for dilution;
  - group summaries as median (IQR) or geometric mean (95% CI) on a log axis;
  - per-group counts of samples below LLOQ or above ULOQ;
  - the stated LLOQ/ULOQ and curve model.
- Because kit specificity failures are documented, the agent's report should state kit, lot and antibody format. It should flag when a kit uses polyclonal capture or detection antibodies for a contested analyte (e.g. irisin), and when a result rests on values near the LLOQ.
- The default test should be chosen by distribution, with log transform plus t-test or regression versus a rank-based test, and the agent should record which one it used. With censoring, it should use censoring-aware tests (Q6).

### Gaps
- I found no systematic survey of which statistics ELISA-based papers actually use (e.g. the share using Mann-Whitney vs log-t-test vs half-LOD substitution); the claims above are from methods papers and trial SAPs.
- No published "minimum information" reporting standard specific to ELISA was found.

---

## Q9. Multiplex immunoassays (Luminex/xMAP, Bio-Plex, MSD, LEGENDplex): per-analyte fitting, bead counts, OOR/censoring, matrix effects

### Takeaway
Each analyte gets its own 5PL (or 4PL) curve on log-MFI or log-signal, often per plate, with per-plate LOQs derived from CV or recovery. Bead counts below about 35 per region destabilise MFI; vendors recommend ≥50. Software flags out-of-range (OOR) values and extrapolations, and removing outlying standards ("Optimize") can widen the range. That makes the choices about blanks, outliers and extrapolation the main judgement calls.

Matrix effects are large: serum vs plasma differ, dilution is nonlinear, and spike recovery is incomplete. Absolute concentrations are therefore not comparable across matrices, platforms or kits.

### Cited Findings
**drLumi (open-source xMAP pipeline)** — [Sanz et al. 2017, PLoS One 12:e0187901 (PMC5685631)](https://pmc.ncbi.nlm.nih.gov/articles/PMC5685631/)
- Imports xPONENT CSV exports to bead-level and well-level MFI.
- Four blank strategies: Subtract (which "may oftentimes result in poor fitness"), Ignore, Include as a point, or Constrain the lower asymptote to background.
- Fits 5PL, then 4PL, then exponential as fallbacks, on the log10 scale.
- Flags standards with |standardised residual| > 2 as outliers and excludes them from the fit while keeping them on plots.
- LOQs are computed per plate by three methods: derivative-based, prediction/confidence-interval-based, and CV-based via the delta method (default 20%; 30% in the example).

**Bead counts (vendor guidance)** — [Merck/MilliporeSigma MILLIPLEX equipment settings & data analysis](https://sigmaaldrich.com/technical-documents/product-supporting/milliplex/equipment-settings-data-analysis-milliplex-multiplex-assays)
- At least 35 beads per region are needed, because fewer can shift MFI. MFI does not change at ≥35.
- Counting 50 beads is recommended.
- High %CVs can come from low bead counts.

Diasorin's MAGPIX bead-loading guidance targets ≥50 per region. — [Diasorin MAGPIX bead loading](https://us.diasorin.com/sites/default/files/products-documentation-tool/FL137353.MAGPIX.BeadLoading.0822.WR.pdf)

**Bio-Rad Bio-Plex (vendor guidance)**
- "OOR" marks back-calculated concentrations outside the regression model's range.
- Back-calculated standard recoveries of 70–130% are treated as acceptable.
- Removing outlier standards ("Optimize" in Bio-Plex Manager 6.0+) "may result in an extended assay working range and allow quantitation of samples that might otherwise be considered out of range."

Sources: [Bio-Rad Tech Bulletin 2900](https://geiselmed.dartmouth.edu/dartlab/wp-content/uploads/sites/22/2017/05/BioRadTechBulletin2900_selection_of_stds.pdf); [Bio-Rad assay manual, data-analysis page](https://www.manualsdir.com/manuals/600327/bio-rad-apoptosis-assays.html?page=27). Per a search summary of these vendor documents.

**Extrapolation and censoring (Breen et al. 2015, 2016)**
- Extrapolated values are estimates beyond the standards but within the fitted curve's asymptotes. Signals below the blank cannot be given concentrations without imputation, but can still be used in differential analysis.
- In 169 patients and 37 analytes, censoring of concentration data caused problems for low-abundance analytes. Mapping MFI through a 5PL curve, combined with censoring, changed the observed concentrations. With normally distributed MFI, t-tests on MFI had more power than t-tests on concentration, and MFI needs neither censoring nor background correction for differential analysis.

— [Breen, Tan & Khan 2016, Sci Rep 6:26996 (PMC4886638)](https://pmc.ncbi.nlm.nih.gov/articles/PMC4886638/)
- In 177 patients, 14 analytes, 6 kits and 60 plates (4,965 MFI values):
  - subtracting analyte blanks produced 15% negative MFI;
  - a new background-subtraction procedure halved out-of-range values;
  - mixed models on MFI gave similar significance to concentrations.

  The authors argue that MFI is generally the better choice for analysis and, controversially, that standards are not required on every plate if the curve and its MFI range are known. — [Breen, Polaskova & Khan 2015, Cytokine 71:188–198](https://doi.org/10.1016/j.cyto.2014.10.030)

**Matrix effects**
- Serum has higher nonspecific background than plasma. Both matrices inhibit readout, more so serum, and vendor diluents partly reverse the inhibition. Dilution is nonlinear and analyte-specific. — [Rosenberg-Hasson et al. 2014 (PMC4332596)](https://pmc.ncbi.nlm.nih.gov/articles/PMC4332596/)
- Nonspecific-binding correction: spiked-in control beads (e.g. AssayChex) measure nonspecific binding per specimen. An R utility log-transforms MFI, removes plate/batch/lot artefacts (with covariates, even when designs are unbalanced), and then corrects for nonspecific binding with cross-validated local polynomial regression. Applied to 62 cytokines in systemic sclerosis and to multiple lots of a 51-plex panel. — [Maecker et al. 2020, J Immunol (PMC7891557)](https://pmc.ncbi.nlm.nih.gov/articles/PMC7891557/)

**Platform notes**
- LEGENDplex is a bead-based multiplex read on a standard flow cytometer. — [Lehmann et al. 2019, Methods Enzymol, pp. 151–176 (PubMed 31727238)](https://pubmed.ncbi.nlm.nih.gov/31727238/)
- Multiplex challenges include cross-interference between antibodies, proteins and diluents, calibration, and incompatible LOQs across analytes. QC materials and algorithms for multiplex QC are underdeveloped. — [Ellington et al. 2010, Clin Chem 56:186–193 (PMC2901849)](https://doi.org/10.1373/clinchem.2009.127514)

### Inferences
- BenchAnalyst's multiplex module should add:
  1. a bead-count QC flag per well and analyte (<35 fail, <50 warn), from the xPONENT or Bio-Plex export bead-count columns;
  2. explicit blank-handling options (subtract, ignore, constrain asymptote) recorded in the report;
  3. outlier-standard detection with a residual rule, and a log of any standards removed, because removal changes the quantifiable range;
  4. separate flags for "extrapolated" (beyond standards but inside asymptotes) and OOR< / OOR> (beyond asymptotes);
  5. an option to run statistics on log-MFI, the Breen approach, alongside concentrations;
  6. per-plate LOQs;
  7. a matrix warning when standards are in buffer but samples are serum or plasma, or when samples were diluted differently.
- When nonspecific-binding control beads are present, the agent should support NSB correction, the HIMC practice.

### Gaps
- No peer-reviewed source sets a universal bead-count pass/fail threshold; the 35/50 figures are vendor guidance.
- The asterisk convention for extrapolated values in Bio-Plex Manager was not verified.
- MSD Discovery Workbench and the LEGENDplex software's specific defaults (curve model, weighting, LOD definitions) were not retrieved.

---

## Q10. Multiplex: plate/batch normalisation (bridging samples) and statistics on LOD-censored data

### Takeaway
Plate, batch and lot artefacts are significant in essentially every multiplex kit. Practice uses:
- bridging or reference samples on every plate, with normalisation by median paired differences (the Olink approach) or a reference-curve shift;
- statistical correction of log-MFI with plate as a covariate or random effect, ideally with balanced plate design;
- reference-free MA-normalisation for bead arrays.

For censored values, Tobit (when <30% censored) and multiple imputation outperform half-LOD substitution. Analysing MFI sidesteps censoring altogether.

### Cited Findings
- Breen et al. 2011: every cytokine on every kit showed at least one significant lab and/or lot effect (P < 0.001 for all kits). The authors recommend one testing lab, one kit lot or control specimens, and an analysis that accounts for lot. — [Breen et al. 2011, Clin Vaccine Immunol 18:1229–1242 (PMC3147360)](https://pmc.ncbi.nlm.nih.gov/articles/PMC3147360/)
- Maecker et al. 2020: plate/batch/lot correction of log-MFI with covariates, done carefully so as not to remove the experimental factor. — [Maecker et al. 2020 (PMC7891557)](https://pmc.ncbi.nlm.nih.gov/articles/PMC7891557/)
- Stanford immunologists' tips: normalise to a shared control or globally (e.g. z-score of log MFI), and balance plates by group, because even shared controls do not rescue confounded designs. — [Multiplex tips (Dartmouth-hosted PDF)](https://geiselmed.dartmouth.edu/dartlab/wp-content/uploads/sites/22/2019/04/Immunologists-Share-Top-Tips-for-Multiplex-Assay-Success.pdf). Stanford HIMC guidance: include plate as a covariate in group tests. — [HIMC General Guidance on Single Well Designs](https://iti.stanford.edu:443/content/dam/sm/iti/documents/himc/Statisticalconsultation/General-Guidance-on-Single-Well-Designs.pdf)
- Multi-MA and MA-loess normalisation remove plate effects in suspension bead arrays without external reference samples. Plate clusters disappeared in PCA, and inflated correlations between antibodies were reduced. — [Hong et al. 2016, J Proteome Res 15:3473–3480](https://doi.org/10.1021/acs.jproteome.5b01131)
- Olink bridging (OlinkAnalyze):
  - Bridge samples are chosen for quality, coverage of the range and detectability (`sampleMissingFreq` = 0.10, i.e. ≤10% below LOD per sample, as a starting point).
  - Normalisation uses the median of paired differences, or quantile smoothing for cross-product bridging.
  - Recommended bridge counts are e.g. 8–16 for Target 96 within a product, and 24–64 between products.
  - Vignette versions disagree on which cross-product bridges are supported.
  — [OlinkAnalyze bridging introduction](https://cran.r-project.org/web/packages/OlinkAnalyzeVignettes/vignettes/bridging_introduction.html); [cross-product bridging](https://cran.r-project.org/web/packages/OlinkAnalyzeVignettes/vignettes/bridging_cross-product.html)
- Reference-curve shift correction for ELISA lots (ELISAtools) — [Feng et al. 2019 (PMC6469750)](https://pmc.ncbi.nlm.nih.gov/articles/PMC6469750/)
- Censored-data statistics: Tobit works well when <30% of values are nondetects and multiple imputation is best overall — [Uh et al. 2008](https://pmc.ncbi.nlm.nih.gov/articles/PMC2592244/). Half-DL substitution is biased beyond 5–10% censored, while Tobit and MI are unbiased — [Lubin et al. 2004](https://doi.org/10.1289/ehp.7199). Substitution is "generally … unacceptable" — [Helsel 2006](https://doi.org/10.1016/j.chemosphere.2006.04.051). MFI-based analysis avoids censoring — [Breen et al. 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4886638/)

### Inferences
- The agent should:
  - detect plate–group confounding from the plate map and sample metadata before any normalisation;
  - when bridging samples exist, compute per-plate, per-analyte offsets on the log scale (median paired difference) and report the bridge CV before and after;
  - otherwise fit plate as a fixed or random effect.
- For each analyte it should report % below LOD per group. That number should drive the method choice: no special handling below about 5%, Tobit or MI up to about 30%, and above that a binary detect/non-detect analysis or exclusion of the analyte, stated explicitly.
- FDR correction across analytes is needed, because multiplex panels mean tens of tests.

### Gaps
- No head-to-head study was found comparing bridging-sample normalisation with statistical (covariate) normalisation for Luminex data.
- How OlinkAnalyze treats values below LOD inside the normalisation step was not found.

---

## Q11. Multiplex: cross-platform comparability and reproducibility studies (Luminex vs MSD vs CBA vs Olink vs ELISA)

### Takeaway
Across two decades of comparisons, platforms and kits agree on relative patterns, i.e. rank correlations for abundant analytes, but not on absolute concentrations. Correlation is poor for low-abundance cytokines (IL-1β, IL-2, IL-4, IL-10, IL-12, TNF-α in healthy serum). Detectability differs, typically MSD/S-plex/Alamar/Olink above Luminex/CBA, and detectability differences change which analytes come out as differentially expressed.

### Cited Findings
- Khan et al. 2004: four manufacturers' Luminex kits gave similar patterns, but absolute concentrations differed. Use the same supplier when absolute values matter. — [Khan et al. 2004, Cytometry B 61:35–39](https://doi.org/10.1002/cyto.b.20021)
- Breen et al. 2011 (6 labs, 3 Luminex kits plus MSD):
  - Only 17 of 44 cytokine assays (39%) were detectable in most samples under strict LLOQs.
  - Correlations of IL-6 with ELISA ranged from 0.13 to 0.72 in serum, and the kit ranking reversed in plasma.
  - The assays "may not be sufficiently reproducible" for multi-lab or long-term studies, but "may be useful for longitudinal studies in which relative … changes … are important."
  — [Breen et al. 2011 (PMC3147360)](https://pmc.ncbi.nlm.nih.gov/articles/PMC3147360/)
- Chowdhury et al. 2009: Luminex had better precision and MSD greater sensitivity. Recovery was within ±25% at high concentrations for most cytokines. Quantitative differences were found, but relative differences were comparable. — [Chowdhury et al. 2009, J Immunol Methods 340:55–64](https://doi.org/10.1016/j.jim.2008.10.002)
- Fu et al. 2010: of five platforms, MSD MULTI-ARRAY and Bio-Plex were the most suitable for biomarker quantification. — [Fu, Zhu & Van Eyk 2010, Clin Chem 56:314–318 (PMC2905867)](https://doi.org/10.1373/clinchem.2009.135087)
- Dabitao et al. 2011: MSD quantified endogenous IL-12p70, TNF-α and IL-10 in serum where CBA could not, and recovered spikes better. Neither platform measured IL-1β accurately. — [Dabitao et al. 2011, J Immunol Methods 372:71–77 (PMC3170504)](https://doi.org/10.1016/j.jim.2011.06.033)
- Dossus et al. 2009: multiplex vs ELISA correlated r > 0.80 for IL-1Ra, CRP and sCD40L but r < 0.40 for IL-6, TNF-α and IL-1β in healthy subjects. Multiplex is valid mainly for analytes present at ng/mL. — [Dossus et al. 2009, J Immunol Methods (PubMed 19748508)](https://pubmed.ncbi.nlm.nih.gov/19748508/)
- Günther et al. 2020 (62 plasma samples):
  - MSD had lower calibration LLoQs for 14 of 16 shared cytokines, yet many more plasma cytokines were undetected by MSD than by Luminex.
  - Luminex had higher ULoQs for 13 of 16.
  - Bland–Altman showed MSD reading lower for 13 of 16.
  - Kit QC inter-assay CVs were 1.9–18.2% for Luminex and 2.4–13.9% for MSD.
  — [Günther et al. 2020, Front Immunol 11:572634 (PMC7546899)](https://pmc.ncbi.nlm.nih.gov/articles/PMC7546899/)
- McKinski et al. 2025: sensitivity ranked MSD S-plex > Olink Target 48 > Quanterix SP-X > MSD V-plex. Concentrations differed greatly for some cytokines but all platforms correlated strongly. Fit-for-purpose assessment per analyte is advised. — [McKinski et al. 2025, Bioanalysis (PMC11749433)](https://pmc.ncbi.nlm.nih.gov/articles/PMC11749433/)
- Abe et al. 2024 (COVID-19 IMPACC sera): detectability ranked Alamar NULISAseq > Olink > Luminex. Alamar and Olink correlated better with each other than either did with Luminex. Detectability differences translated into different differential-expression findings. — [Abe et al. 2024, J Immunol (PMC10948291)](https://pmc.ncbi.nlm.nih.gov/articles/PMC10948291/)
- Other evaluations: [Djoba Siawaya et al. 2008, PLoS One 3:e2535](https://doi.org/10.1371/journal.pone.0002535) (commercial Luminex cytokine kits; not read in detail here).

### Inferences
- A "reproduce the paper" benchmark on multiplex data should score rank-based agreement (Spearman, direction and significance of group differences), not absolute pg/mL, unless the same kit and lot are used.
- When a user compares their numbers with a literature value from another platform or kit, the agent should warn that absolute concentrations are not transferable.

### Gaps
- No head-to-head Olink vs Luminex vs MSD study on the same plasma samples, with all three platforms in one design, was retrieved; the evidence is pairwise or trio studies with different platform sets.

---

## Q12. Judgement steps that make analyses differ between groups, and what an AI analysis agent needs (cross-assay synthesis)

### Takeaway
The documented sources of between-analyst divergence are:
- flow: gate placement (especially positive-gate distance from negatives, dim-cell inclusion, double positives), gating granularity, compensation quality, transform parameters, cluster resolution and merging;
- ELISA and multiplex: curve model and weighting, blank handling, outlier-standard removal, extrapolation vs censoring, below-LOQ substitution, MFI vs concentration, normalisation across plates and lots;
- everywhere: unit of replication and multiple-testing control.

An agent that matches real practice must make each of these choices explicit, set defaults from guidelines, and log them.

### Cited Findings
- Flow gating judgement calls and their quantified impact: positive-gate placement (false positives in 64% of labs with distant gates vs 11%), exclusion of dim cells, handling of double positives, and per-sample non-uniform gates. — [McNeil et al. 2013 (PMC4443815)](https://pmc.ncbi.nlm.nih.gov/articles/PMC4443815/)
- Raters disagree on gating granularity and split markers; Cohen's κ about 0.42–0.86. — [Liu et al. 2024 (PMC11630031)](https://pmc.ncbi.nlm.nih.gov/articles/PMC11630031/)
- The transform affects automated gating — [Finak et al. 2010](https://pmc.ncbi.nlm.nih.gov/articles/PMC3243046/). Compensation errors cause visual artefacts and wrong conclusions — [Roederer 2001](https://pubmed.ncbi.nlm.nih.gov/11746088/)
- Central or automated gating reduces variability — [Finak et al. 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4748244/); [Maecker et al. 2005](https://doi.org/10.1186/1471-2172-6-13)
- Multiplex blank handling (four options), curve fallback, outlier rule and LOQ method all change outputs — [Sanz et al. 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC5685631/). Blank subtraction creates negative MFI (15%), and the background method changes the OOR count by about 50% — [Breen et al. 2015](https://doi.org/10.1016/j.cyto.2014.10.030). Removing outlier standards extends the reportable range — [Bio-Rad Tech Bulletin 2900 / manual](https://geiselmed.dartmouth.edu/dartlab/wp-content/uploads/sites/22/2017/05/BioRadTechBulletin2900_selection_of_stds.pdf)
- Below-LOQ handling changes conclusions — [Helsel 2006](https://doi.org/10.1016/j.chemosphere.2006.04.051); [Lubin et al. 2004](https://doi.org/10.1289/ehp.7199)
- Regulatory decision rules that remove some judgement (calibrator exclusion and range shrinkage, QC run acceptance, parallelism and dilution criteria) — [ICH M10](https://database.ich.org/sites/default/files/M10_Guideline_Step4_2022_0524.pdf)

### Inferences
Concrete capability list for BenchAnalyst, beyond what it has now.

**Flow**
1. Time and flow-rate anomaly QC (PeacoQC-like), margin-event removal, singlet and viability gates as default first steps.
2. Spillover-matrix estimation from single-stain controls (robust regression), with a check for compensation artefacts (e.g. negative skew or diagonal populations in N×N plots). For spectral data: unmixing with autofluorescence extraction.
3. Platform-aware transforms (logicle; arcsinh cofactor 150 for flow, 5 for CyTOF), with parameters logged.
4. FMO- or unstimulated-control-anchored gate placement; one template applied uniformly; checks on dim-cell inclusion; double-positive handling; background subtraction against unstimulated controls for ICS.
5. Event-count sufficiency flags per population.
6. FlowSOM with metaclustering and UMAP, and optionally supervised auto-gating from a few hand-gated files.
7. Per-sample aggregation; GLMM/LMM or CLR-based tests; BH-FDR across populations; batch and day covariates.
8. Exports: gating hierarchy (Gating-ML), % of parent, % of live, absolute counts (with bead data), and a MIFlowCyt-style methods paragraph.

**ELISA**
1. 4PL vs 5PL selection with weighting reported.
2. Per-calibrator back-calculation with the M10 ±20/25% and ≥75% rules, calibrator dropping and range shrinkage, anchor points.
3. QC run acceptance and total error.
4. LoB/LoD (CLSI) reported separately from LLOQ/ULOQ.
5. Duplicate-CV flags.
6. Hook-effect detection, a parallelism CV check (≤30%), spike recovery (80–120%).
7. Plate-map residual heatmaps for edge effects, and cross-plate or cross-lot curve-shift diagnostics.
8. Censored outputs with censoring-aware statistics; log-scale summaries.

**Multiplex**
1. Bead-count QC (≥35/≥50).
2. Blank-handling choice.
3. Outlier-standard log.
4. Extrapolated vs OOR flags.
5. Per-plate LOQs.
6. A log-MFI analysis path.
7. NSB-bead correction.
8. Plate-confounding detection and bridging or covariate normalisation.
9. % below LOD per analyte driving the method choice.
10. FDR across analytes.
11. Cross-platform comparisons by rank only.

**Cross-cutting**: every judgement call becomes a named, logged parameter with a guideline-derived default, so that two runs, or two labs, can be diffed. That is the main thing human-to-human comparisons (FlowCAP, HIPC, McNeil, Breen 2011) show is missing.

### Gaps
- I did not search for existing LLM-agent systems for cytometry or immunoassay analysis, or for evaluations of them, so I cannot say how other agents handle these steps.

---

## Q13. Public datasets with raw files plus published results usable as "reproduce the paper's key result" tasks

### Takeaway
Flow and mass cytometry have good candidates: FlowCAP datasets with manual gates, the Weber & Robinson benchmark set FR-FCM-ZZPH, the Krieg anti-PD-1 and Bodenmiller BCR-XL data via HDCytoData, the HIPC Lyoplate data via ImmuneSpace, and ImmPort studies with FCS files plus gated frequencies (FluPRINT/HIMC).

Raw multiplex (xPONENT) exports tied to a paper's headline result are scarce. Most available raw files are package examples or synthetic. Raw ELISA plate ODs tied to published concentrations are scarcer still. ImmPort and 10KIP provide processed values.

FlowRepository has stopped taking new experiments; existing data appear browsable.

### Cited Findings
**Flow and mass cytometry**
- FlowCAP-I/II datasets (MIFlowCyt-annotated, with manual gates; F-measure tasks):
  - GvHD FR-FCM-ZZY2;
  - DLBCL FR-FCM-ZZYY;
  - WNV FR-FCM-ZZY3;
  - HSCT FR-FCM-ZZY6;
  - ND FR-FCM-ZZYZ;
  - AML FR-FCM-ZZYA (359 samples; 12 of 25 algorithms were perfect);
  - HVTN FR-FCM-ZZZV;
  - HEUvsUE FR-FCM-ZZZU.

  — [Aghaeepour et al. 2013 (PMC3906045)](https://pmc.ncbi.nlm.nih.gov/articles/PMC3906045/)
- Weber & Robinson clustering benchmark: preprocessed datasets on FlowRepository FR-FCM-ZZPH, with scripts on GitHub. — [Weber & Robinson 2016](https://doi.org/10.1002/cyto.a.23030). The same data are packaged with metadata in HDCytoData (Bioconductor ExperimentHub): Levine_32dim (CyTOF, 32 markers, 14 manually gated populations, 2 healthy bone-marrow donors), Levine_13dim, Samusik_01/all, Nilsson_rare, Mosmann_rare, Bodenmiller_BCR_XL (8 patients × BCR-XL/reference, 172,791 cells, 35 channels), Krieg_Anti_PD_1, and simulated sets. — [Weber & Soneson 2019, F1000Research 8:1459](https://doi.org/10.12688/f1000research.20210.2); [HDCytoData vignette](https://bioconductor.org/packages/release/data/experiment/vignettes/HDCytoData/inst/doc/HDCytoData_package.html)
- Krieg et al. 2018. Key result: the baseline frequency of CD14+CD16−HLA-DRhi monocytes predicted progression-free and overall survival on anti-PD-1, and this was confirmed by conventional flow in a blinded validation cohort. The analysis is reproduced in the CyTOF workflow and diffcyt. — [Krieg et al. 2018, Nat Med 24:144–153](https://doi.org/10.1038/nm.4466); [Nowicka et al. 2017](https://doi.org/10.12688/f1000research.11622.3)
- Bodenmiller et al. 2012: BCR-XL stimulation CyTOF data, a standard differential-state benchmark. — [Bodenmiller et al. 2012, Nat Biotechnol 30:858–867](https://doi.org/10.1038/nbt.2317)
- HIPC Lyoplate (Finak et al. 2016): raw FCS files, gating templates, code and results on ImmuneSpace. Task: reproduce the central-vs-automated gating frequencies and CVs. — [ImmuneSpace Lyoplate](https://www.immunespace.org/project/HIPC/Lyoplate/begin.view); [Finak et al. 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4748244/)
- FlowCAP-IV (HIV progression, 384 subjects, 14-colour) — [Aghaeepour et al. 2016](https://pubmed.ncbi.nlm.nih.gov/26447924/) (accession not retrieved).
- FluPRINT integrates 8 Stanford HIMC clinical studies (2007–2015) on ImmPort: CyTOF, flow, phospho-flow, multiplex cytokine assays, serology, more than 3,000 parameters. — [Tomic et al. 2019, Sci Data 6 (PMC6803714)](https://pmc.ncbi.nlm.nih.gov/articles/PMC6803714/). A bioRxiv supplementary table lists SDY311 (2010 H1N1/TIV study) and SDY420 ("Immunobiology of Aging") among the source studies; column alignment in the extracted table was unclear. — [bioRxiv supplement](https://www.biorxiv.org/highwire/filestream/62242/field_highwire_adjunct_files/9/130948-8.pdf)
- ImmPort `fcs_analyzed_result` stores submitter-gated population counts and definitions alongside FCS files, so author-reported frequencies can serve as targets. — [ImmPort data model](https://docs.immport.org/datamodel/fcs_analyzed_result/)
- Liu et al. 2024 gating benchmark: human and rhesus PBMC on Cytobank (public), with code on GitHub and Zenodo record 13851548. — [Liu et al. 2024 (PMC11630031)](https://pmc.ncbi.nlm.nih.gov/articles/PMC11630031/)
- FlowRepository status: "Temporary Suspension of New Experiment Creation" banner; public experiments (e.g. FR-FCM-ZZPH) remain listed. — [flowrepository.org](https://flowrepository.org/)

**Multiplex**
- 10,000 Immunomes Project: harmonised, batch-corrected subject-level data from ImmPort, including serum cytokines (multiplex) and cytometry, downloadable at 10kimmunomes.org. Per search summaries: 10,344 subjects, 83 studies. Processed and normalised, not raw MFI. — [Zalocusky et al. 2018, Cell Rep 25:513–522 (PMC6263160)](https://doi.org/10.1016/j.celrep.2018.09.021); [UCSF news](https://www.ucsf.edu/news/2018/10/411976/10000-immunomes-database-opens-window-healthy-immunity)
- ImmPort documents MBAA_Result and Standard_Curve templates (multiplex bead array results and curves), but their contents were not retrieved. — [ImmPort template documentation](https://docs.immport.org/datasubmission/templatedocumentation/templates/fcm_derived_data)
- Raw xPONENT example files:
  - drLumi `inst/extdata`: a toy 4PL simulation based on an RTS,S malaria-vaccine study, plus a 30-analyte QA report — [Sanz et al. 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC5685631/);
  - SerolyzeR example xPONENT files — [SerolyzeR docs](https://www.rdocumentation.org/packages/SerolyzeR/versions/1.5.0);
  - shinyMBA: 32 synthetic xPONENT files — [Matson et al. 2024, Sci Rep 14](https://doi.org/10.1038/s41598-024-57652-4).

  None of these is tied to a published biological headline result.

**ELISA**
- A Dryad dataset accompanies a study showing that single-dilution normalised OD predicts SARS-CoV-2 anti-spike IgG titre changes (98.1% agreement, κ 95.8%, per search summary). — [Dryad doi:10.5061/dryad.69p8cz94q](https://doi.org/10.5061/dryad.69p8cz94q); paper: [PMC9428330](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC9428330/)
- The SARS-CoV-2 serology ELISA standardisation paper (dual-antigen ELISA). Public availability of raw OD data not confirmed. — [Klumpp-Thomas et al. 2021, Nat Commun 12:113](https://doi.org/10.1038/s41467-020-20383-x)
- Generic raw-absorbance datasets (e.g. HRP-conjugate stability) exist on Mendeley Data but are not tied to a biomarker headline result. — [Mendeley Data](https://data.mendeley.com/datasets/snnpgdyfny/1)

### Inferences
Best "reproduce the key result" tasks, roughly from most to least feasible:
1. **Krieg 2018** (HDCytoData): recover the baseline CD14+CD16−HLA-DRhi monocyte frequency difference between responders and non-responders, modelling the two-day batch.
2. **Bodenmiller BCR-XL**: recover a known stimulation effect on signalling markers in B cells, paired by patient.
3. **FlowCAP-I**: per-population F-measure against the provided manual gates.
4. **FlowCAP-II AML**: sample classification.
5. **HIPC Lyoplate**: reproduce centrally gated frequencies and the finding that between-site CV is above within-site CV.
6. **ImmPort/FluPRINT studies**: reproduce author-reported gated frequencies from FCS files.

For multiplex and ELISA, the realistic route is semi-synthetic tasks built from real raw exports (drLumi/SerolyzeR examples, plate-reader ODs), with planted problems such as hook, low bead counts, edge effects or lot shifts. Alternatively, use processed ImmPort/10KIP values with the published comparisons as targets.

### Gaps
- I could not confirm a public Luminex xPONENT raw export tied to a specific published biological result, or a public ELISA raw-plate dataset with standard curves tied to published concentrations; these are the scarcest benchmark resources.
- FlowRepository accession numbers for the Krieg data are inconsistent across sources. HDCytoData documentation, per search results, lists FR-FCM-ZY34 and FR-FCM-ZYL8; FR-FCM-ZYKP could not be confirmed. Verify before use.
- The ImmPort study IDs holding HIPC Lyoplate files, and the OMIP-069 data deposition, were not retrieved.
- ImmPort MBAA_Result/Standard_Curve template contents (whether raw MFI and standards are included) were not verified.
