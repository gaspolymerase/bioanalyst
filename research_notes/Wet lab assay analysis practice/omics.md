# Omics analysis practice in published work: scRNA-seq, bulk RNA-seq (counts), quantitative proteomics (MaxQuant / DIA-NN / Spectronaut / TMT). What real analysts do, where they disagree, documented errors, reporting, and what an analysis agent ("BenchAnalyst") needs

Scope note: compiled 2026-12-05. Facts marked "(verified this session)" were read in the primary source or its abstract during this research pass. Other citations are standard, widely cited papers given with DOIs; they were not re-opened in this pass (see Gaps at the end of each section). Years are publication years.

---

## 1. scRNA-seq: the standard workflow, its order, and which steps are standard vs judgement calls

### Takeaway
Published scRNA-seq analyses follow a stable order: ambient-RNA correction (optional) → cell QC → doublet removal → normalization → HVG → PCA → (integration) → kNN graph → Leiden clustering → markers → annotation → condition-level analyses (pseudobulk DE, composition). Normalization, HVG and PCA are now near-standard; QC thresholds, ambient correction, integration method, clustering resolution and annotation granularity are judgement calls that change results.

### Cited Findings
**Best-practice references and order of steps**
- Luecken & Theis (2019) is the canonical tutorial. It sets the order as pre-processing (QC, normalization, data correction, feature selection, dimensionality reduction), then cell-level and gene-level downstream analysis, and it recommends reporting choices at each step — [Luecken & Theis 2019, Mol Syst Biol, doi:10.15252/msb.20188746](https://doi.org/10.15252/msb.20188746)
- Heumos et al. (2023) updated this across modalities. Their companion online book (sc-best-practices.org) is the de facto community reference for the scverse/Scanpy stack — [Heumos et al. 2023, Nat Rev Genet, doi:10.1038/s41576-023-00586-w](https://doi.org/10.1038/s41576-023-00586-w)
- OSCA (Bioconductor) is the parallel R/Bioconductor reference — [Amezquita et al. 2020, Nat Methods, doi:10.1038/s41592-019-0654-x](https://doi.org/10.1038/s41592-019-0654-x)

**QC thresholds (judgement call): MAD-based vs fixed**
- pipeComp benchmarked filtering, normalization and clustering pipelines. It favoured adaptive (MAD-based) outlier filtering on several QC metrics jointly over fixed thresholds, and warned that aggressive filtering can remove whole cell types — [Germain, Sonrel & Robinson 2020, Genome Biol, doi:10.1186/s13059-020-02136-7](https://doi.org/10.1186/s13059-020-02136-7)
- Mitochondrial-fraction cut-offs depend on tissue and species. A systematic survey argued that the common 5% threshold suits mouse but is too strict for many human tissues, and proposed about 10% for human — [Osorio & Cai 2021, Bioinformatics, doi:10.1093/bioinformatics/btaa751](https://doi.org/10.1093/bioinformatics/btaa751)
- miQC fits a model jointly on mitochondrial fraction and gene count, so the threshold is learned per dataset rather than fixed — [Hippen et al. 2021, PLoS Comput Biol, doi:10.1371/journal.pcbi.1009290](https://doi.org/10.1371/journal.pcbi.1009290)

**Ambient RNA (judgement call)**
- Janssen et al. (2023) used pooled mouse subspecies to measure true background. Background was 3–35% of UMIs per cell and came mostly from ambient RNA. Of CellBender, DecontX and SoupX, CellBender estimated background most precisely and improved marker detection most. Clustering and classification were fairly robust to background noise, and removal gave only small gains that "may come at the cost of distorting fine structure" (verified this session) — [Janssen et al. 2023, Genome Biol, doi:10.1186/s13059-023-02978-x](https://doi.org/10.1186/s13059-023-02978-x)
- Methods papers:
  - SoupX — [Young & Behjati 2020, GigaScience, doi:10.1093/gigascience/giaa151](https://doi.org/10.1093/gigascience/giaa151)
  - CellBender — [Fleming et al. 2023, Nat Methods, doi:10.1038/s41592-023-01943-7](https://doi.org/10.1038/s41592-023-01943-7)
  - DecontX — [Yang et al. 2020, Genome Biol, doi:10.1186/s13059-020-1950-6](https://doi.org/10.1186/s13059-020-1950-6)

**Doublets (standard step; the method is the choice)**
- Xi & Li benchmarked 9 methods on 16 real datasets with experimentally annotated doublets and 112 synthetic datasets. DoubletFinder was most accurate and cxds most efficient, but the best mean AUPRC was only 0.537 (verified this session) — [Xi & Li 2021, Cell Systems, doi:10.1016/j.cels.2020.11.008](https://doi.org/10.1016/j.cels.2020.11.008)
- scDblFinder was not in that benchmark. Its authors report that it had the best overall performance in Xi & Li's later protocol extension. Doublet calling is run per capture or sample — [Germain et al. 2021, F1000Research, doi:10.12688/f1000research.73600.1](https://doi.org/10.12688/F1000RESEARCH.73600.1)

**Normalization and HVG (mostly settled)**
- Comparing transformations, the shifted logarithm (log1p of size-factor-scaled counts) followed by PCA did as well as or better than more sophisticated alternatives (sctransform/Pearson residuals, latent-variable models) on most benchmarks — [Ahlmann-Eltze & Huber 2023, Nat Methods, doi:10.1038/s41592-023-01814-1](https://doi.org/10.1038/s41592-023-01814-1)
- Alternatives:
  - scran pooling size factors — [Lun, Bach & Marioni 2016, Genome Biol, doi:10.1186/s13059-016-0947-7](https://doi.org/10.1186/s13059-016-0947-7)
  - sctransform — [Hafemeister & Satija 2019, Genome Biol, doi:10.1186/s13059-019-1874-1](https://doi.org/10.1186/s13059-019-1874-1)

**Integration / batch correction (judgement call; scIB)**
- scIB benchmarked 68 method-and-preprocessing combinations on 13 atlas-level tasks with more than 1.2M cells and 14 metrics. HVG selection improves integration, while scaling pushes methods toward batch removal over conserving biology. Overall, scANVI, Scanorama, scVI and scGen perform well, particularly on complex tasks — [Luecken et al. 2022, Nat Methods, doi:10.1038/s41592-021-01336-8](https://doi.org/10.1038/s41592-021-01336-8)
- An earlier benchmark recommended Harmony, LIGER and Seurat 3, with Harmony first because of its runtime — [Tran et al. 2020, Genome Biol, doi:10.1186/s13059-019-1850-9](https://doi.org/10.1186/s13059-019-1850-9)

**Clustering resolution (judgement call)**
- Unsupervised clustering has no single correct resolution. The choice depends on the biological question, and clusters at any resolution are hypotheses — [Kiselev, Andrews & Hemberg 2019, Nat Rev Genet, doi:10.1038/s41576-018-0088-9](https://doi.org/10.1038/s41576-018-0088-9)
- clustree shows how cells move between clusters as resolution increases, so analysts can find stable resolutions — [Zappia & Oshlack 2018, GigaScience, doi:10.1093/gigascience/giy083](https://doi.org/10.1093/gigascience/giy083)
- Subsampling-based robustness (chooseR) picks the resolution whose clusters are reproducible under subsampling — [Patterson-Cross et al. 2021, BMC Bioinformatics, doi:10.1186/s12859-021-03957-4](https://doi.org/10.1186/s12859-021-03957-4)
- sc-SHC tests whether clusters are statistically distinct and shows that standard pipelines over-cluster, splitting homogeneous populations — [Grabski, Street & Irizarry 2023, Nat Methods, doi:10.1038/s41592-023-01933-9](https://doi.org/10.1038/s41592-023-01933-9)
- sc-best-practices advises adjusting Leiden resolution to match observed marker patterns, since finer clustering supports finer labels (verified this session) — [sc-best-practices: Annotation](https://www.sc-best-practices.org/cellular-structure/annotation/)

**Marker detection**
- In a comparison of marker-selection methods, simple ones (Wilcoxon rank-sum, t-test, logistic regression) did well against more complex ones — [Pullin & McCarthy 2024, Genome Biol, doi:10.1186/s13059-024-03183-0](https://doi.org/10.1186/s13059-024-03183-0)

### Inferences
- **BenchAnalyst's scRNA tool chain** (QC, doublets, normalization, HVG, PCA, Leiden, ComBat, markers, annotation, pseudobulk DE, composition) matches the published order.
- **Gaps against practice:**
  - QC should be MAD-based per sample, with species- and tissue-aware mitochondrial priors.
  - There is no ambient-RNA step. It can be optional, but it matters for marker-based annotation of rare types.
  - ComBat is not among scIB's top performers on complex tasks. Harmony, scVI or scANVI are the field's defaults. Integrated embeddings should be used only for clustering and annotation, never as input to DE.
  - Clustering resolution should be chosen with a stability or sweep diagnostic, not a fixed value.
- Normalize-log-PCA is defensible as a default (Ahlmann-Eltze & Huber 2023), so effort is better spent on QC, resolution and annotation logic than on normalization variants.

### Gaps
- No single benchmark directly compares MAD multiples (3 vs 5) on downstream annotation accuracy. sc-best-practices uses permissive 5 MADs and OSCA uses 3 MADs, but I did not re-verify the exact recommendation text in this pass.
- Exact scIB rankings for ComBat and Harmony on the simple vs complex tasks were not re-read in the full text this pass.

---

## 2. scRNA-seq cell-type annotation: strategies, benchmarks, LLM accuracy, ontology-aware and hierarchical annotation, granularity

### Takeaway
Real practice is iterative and layered:
1. Cluster at a coarse resolution.
2. Get candidate labels from an automated method (reference classifier or mapping, plus marker scoring or an LLM).
3. Verify every label against known marker expression.
4. Sub-cluster within each lineage for finer labels.
5. Map names onto the Cell Ontology.
6. Flag ambiguous or low-confidence clusters instead of forcing a label.

LLMs given about 10–30 top Wilcoxon markers with tissue context now match manual labels for 75–85% of major types. They are weaker on subtypes, disease states and stromal or epithelial edge cases. The best pipelines combine an LLM proposal with database or expression verification, or with an ensemble of reference methods voting over the ontology.

### Cited Findings
**Manual and guideline practice**
- Clarke et al. (2021, Nat Protoc) give a tutorial for annotating maps by combining automated and manual methods. The workflow is automated annotation, then manual annotation with markers, then verification — [Clarke et al. 2021, Nat Protoc, doi:10.1038/s41596-021-00534-0](https://doi.org/10.1038/s41596-021-00534-0)
- sc-best-practices annotation chapter (verified this session) — [sc-best-practices: Annotation](https://www.sc-best-practices.org/cellular-structure/annotation/):
  - Annotate clusters, not single cells, to be robust to sparsity.
  - Check markers on UMAP and dotplots.
  - Protein-level literature markers often transfer poorly to RNA.
  - "sometimes markers in one dataset do not turn out to work as well in other datasets."
  - Classifiers trained on cross-dataset atlases "might give more robust" labels.
  - Inspect classifier confidence: "Low scores in 'misplaced' clusters are a strong signal that manual intervention is required." Compare coarse and fine labels, and cross-tabulate clusters against predicted labels.
  - "expression of known marker genes is still the most accepted support for a cell type annotation."
  - LLMs are "a quick first pass that must be checked against marker gene expression."
- Marker databases used in practice:
  - PanglaoDB — [Franzén et al. 2019, Database, doi:10.1093/database/baz046](https://doi.org/10.1093/database/baz046)
  - CellMarker 2.0 — [Hu et al. 2023, NAR, doi:10.1093/nar/gkac947](https://doi.org/10.1093/nar/gkac947)
  - ScType, which scores marker sets with positive and negative markers — [Ianevski et al. 2022, Nat Commun, doi:10.1038/s41467-022-28803-w](https://doi.org/10.1038/s41467-022-28803-w)

**Automated classifiers and reference mapping**
- Abdelaal et al. benchmarked 22 classifiers on 27 datasets. A general-purpose linear SVM was among the best overall. Adding prior knowledge in the form of marker genes did not improve accuracy. Accuracy fell for deep, fine-grained annotation levels and large label sets, and a rejection ("unassigned") option was important — [Abdelaal et al. 2019, Genome Biol, doi:10.1186/s13059-019-1795-z](https://doi.org/10.1186/s13059-019-1795-z)
- CellTypist is a logistic-regression classifier trained on a cross-tissue immune atlas. It ships coarse ("High") and fine ("Low") models and supports majority voting within over-clustered communities — [Domínguez Conde et al. 2022, Science, doi:10.1126/science.abl5197](https://doi.org/10.1126/science.abl5197)
- SingleR is correlation-based label transfer from bulk or single-cell references, with fine-tuning — [Aran et al. 2019, Nat Immunol, doi:10.1038/s41590-018-0276-y](https://doi.org/10.1038/s41590-018-0276-y)
- Azimuth / Seurat v4 do reference mapping with mapping scores — [Hao et al. 2021, Cell, doi:10.1016/j.cell.2021.04.048](https://doi.org/10.1016/j.cell.2021.04.048)
- scArches maps a query onto a pre-trained reference by transfer learning ("architectural surgery") — [Lotfollahi et al. 2022, Nat Biotechnol, doi:10.1038/s41587-021-01001-7](https://doi.org/10.1038/s41587-021-01001-7)
- scANVI does semi-supervised label transfer — [Xu et al. 2021, Mol Syst Biol, doi:10.15252/msb.20209620](https://doi.org/10.15252/msb.20209620)
- Symphony — [Kang et al. 2021, Nat Commun, doi:10.1038/s41467-021-25957-x](https://doi.org/10.1038/s41467-021-25957-x)
- Reference mapping requires the query's features to match the reference model. Mismatches in technology, tissue or batch degrade transfer (verified this session) — [sc-best-practices: Annotation](https://www.sc-best-practices.org/cellular-structure/annotation/)

**Ontology-aware, hierarchical and consensus annotation**
- popV ensembles several label-transfer methods (including scANVI, CellTypist, OnClass, XGBoost) with Cell Ontology-based voting. It "confidently annotates the majority of cells while highlighting cell populations that are challenging to annotate." Pre-trained Tabula Sapiens models are on Hugging Face (verified this session) — [Ergen et al. 2024, Nat Genet, doi:10.1038/s41588-024-01993-3](https://doi.org/10.1038/s41588-024-01993-3); [popV GitHub](https://github.com/canergen/PopV)
- OnClass uses the Cell Ontology graph to annotate cells, including types unseen in training — [Wang et al. 2021, Nat Commun, doi:10.1038/s41467-021-25725-x](https://doi.org/10.1038/s41467-021-25725-x)
- scHPL learns a hierarchy of cell types progressively across datasets — [Michielsen, Reinders & Mahfouz 2021, Nat Commun, doi:10.1038/s41467-021-23196-8](https://doi.org/10.1038/s41467-021-23196-8)
- CellHint harmonizes cell-type labels across datasets into a relationship graph — [Xu et al. 2023, Cell, doi:10.1016/j.cell.2023.11.026](https://doi.org/10.1016/j.cell.2023.11.026)
- Cell Ontology — [Diehl et al. 2016, J Biomed Semantics, doi:10.1186/s13326-016-0088-7](https://doi.org/10.1186/s13326-016-0088-7). HCA guidance on ontologies — [Osumi-Sutherland et al. 2021, Nat Cell Biol, doi:10.1038/s41556-021-00787-7](https://doi.org/10.1038/s41556-021-00787-7)
- Atlases decide granularity with multi-level hierarchies. The Human Lung Cell Atlas harmonized labels into a hierarchy of up to 5 levels — [Sikkema et al. 2023, Nat Med, doi:10.1038/s41591-023-02327-2](https://doi.org/10.1038/s41591-023-02327-2). Tabula Sapiens used tissue-expert annotators — [Tabula Sapiens Consortium 2022, Science, doi:10.1126/science.abl4896](https://doi.org/10.1126/science.abl4896)

**LLM-based annotation: accuracy (2024–2026)**
- **GPTCelltype (Hou & Ji 2024):** GPT-4 was tested on 10 datasets across 5 species, hundreds of tissues and cell types, normal and cancer, against GPT-3.5, CellMarker2.0, SingleR and ScType (verified this session) — [Hou & Ji 2024, Nat Methods, doi:10.1038/s41592-024-02235-4](https://doi.org/10.1038/s41592-024-02235-4); [Columbia news summary](https://www.publichealth.columbia.edu/news/gpt-4-ai-outperforms-experts-identifying-cell-types)
  - It matched manual labels fully or partially for "over 75 percent of cell types" in most studies and tissues.
  - Pure vs mixed cell types: about 93%. Known vs unknown: about 99%.
  - Identical output for the same markers about 85% of the time.
  - Caveats: GPT-4 discloses little about its training, and low agreement on some types (e.g., stromal) is not necessarily GPT-4's error.
- GPTCelltype's interface takes the top marker genes per cluster, 10 by default — [GPTCelltype GitHub](https://github.com/Winnie09/GPTCelltype)
- **AnnDictionary (Crowley & Quake, Nat Commun, Oct 2025):** benchmarked on Tabula Sapiens v2, 1,136,218 cells (more than half not public until Dec 2024, which limits leakage) (verified this session) — [Crowley & Quake 2025, Nat Commun, doi:10.1038/s41467-025-64511-x](https://doi.org/10.1038/s41467-025-64511-x); [PMC full text](https://pmc.ncbi.nlm.nih.gov/articles/PMC12569162)
  - Pipeline: per-tissue Scanpy (normalize to 1e4, log, 2,000 HVG, 50 PCs, Leiden resolution 0.5, t-test markers). The LLM saw the top 10 markers per cluster across 676 clusters, then a second pass merged synonymous labels.
  - Binary agreement with manual labels (% of cells): Claude 3.5 Sonnet 84.0, Claude 3 Opus 82.3, Llama 3.1 405B 82.0, GPT-4o 80.9, GPT-4 79.2, GPT-4o mini 76.8, Llama 3.1 70B 74, Gemini 1.5 Flash 68.8, Llama 3.1 8B 59.
  - Perfect-match rate: Claude 3.5 Sonnet 74.4%, Llama 3.1 8B 47.7%. Cohen's kappa vs manual: 0.72 for the best model, 0.44 for Llama 3.1 8B.
  - Agreement scales strongly with model size.
  - Plurality voting across LLMs (80.5% binary) and chain-of-thought with expected cell types did not beat the best single model. The simple single-list prompt with 10 markers was best.
  - Avoid over-clustering and merging, because high resolutions created artifactual clusters.
  - Failures: basal cells labelled "epithelial"; stromal clusters given sub-labels; neutrophils called macrophages; mononuclear phagocytes called macrophages. Worst tissues: ear, muscle, ovary.
  - Major cell types are more than 80–90% correct. Outputs need researcher verification.
- **Xiao et al. (Brief Bioinform, Dec 2025):** 11 LLM endpoints from 7 families on 34 human and mouse datasets (verified this session) — [Xiao et al. 2025, Brief Bioinform, doi:10.1093/bib/bbaf677](https://doi.org/10.1093/bib/bbaf677)
  - Input: top 30 Wilcoxon markers ranked by log2FC after a significance filter, with species, tissue and parent-type context. Labels had to be Cell Ontology names, scored 1 / 0.5 / 0 for perfect / partial / none.
  - Broad types, perfect match: Kimi-k2 83.5%, GPT-5 80.6%, Claude Opus 4.1 79.5%, Grok-4 79.0%.
  - Subtypes: Grok-4 86.2%. The traditional tools (SingleR, CellMarker2.0, ScType) were near baseline, with SingleR at 13.5% perfect match.
  - Ensembles were most stable for subtypes.
  - Broad labels were robust to replacing up to 60% of markers with non-HVG genes. Subtype labels degraded and were less reproducible across runs.
  - Performance dropped on disease-state cells.
  - Recommendations: Wilcoxon rather than t-test, rank by log2FC after a significance filter, use 20 or more (ideally 30) markers, include species, tissue and parent type, require Cell Ontology names, temperature 0, ensemble plus plausibility filter, expert review.
  - Possible training-data contamination is acknowledged.
- **AICellType (Brief Bioinform 2026):** benchmarked 79 LLMs on 1,130 single-cell and spatial datasets with an ontology-plus-semantic evaluation (search abstract only) — [AICellType, Brief Bioinform 2026, bbag151](https://academic.oup.com/bib/article/27/2/bbag151/8658875)
- **CellTypeAgent (arXiv May 2025):** the LLM proposes an ordered candidate list from markers plus tissue and species. Candidates are then checked against CZ CELLxGENE Discover expression (mean expression and fraction expressing) to pick the best-supported one, which reduces hallucination. Tested on 9 datasets with 303 cell types from 36 tissues, it beat GPTCelltype, CELLxGENE alone and PanglaoDB. CELLxGENE alone without the LLM was suboptimal. The open DeepSeek-R1 was close to the top models (verified this session, abstract level) — [Chen et al. 2025, arXiv:2505.08844](https://arxiv.org/abs/2505.08844); [PMC12133089](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12133089/)
- **Foundation-model embeddings:** in zero-shot settings, scGPT and Geneformer embeddings often fail to beat simple baselines (HVG plus PCA, scVI) for cell-type separation — [Kedzierska et al. 2025, Genome Biol, doi:10.1186/s13059-025-03574-x](https://doi.org/10.1186/s13059-025-03574-x). sc-best-practices likewise notes that foundation-model embeddings separate cell types less consistently than simpler approaches (verified this session) — [sc-best-practices: Annotation](https://www.sc-best-practices.org/cellular-structure/annotation/)
- **Agents on cell typing (scBench, Feb 2026):** cell typing is 118 of 394 problems. Cell-typing accuracy was Claude Opus 4.6 48.2%, Opus 4.5 45.8%, GPT-5.2 39.5%, Gemini 2.5 Pro 22.0%, cross-model mean 34.9%. The authors say "judgment-heavy steps (choosing marker genes, interpreting cluster identity, selecting statistical tests, subsetting cells)" are where models diverge (verified this session) — [Workman et al. 2026, arXiv:2602.09063](https://arxiv.org/abs/2602.09063)

### Inferences
**Why Claude Code likely beats BenchAnalyst on new tissues:** with curated panels plus CellTypist, BenchAnalyst is limited to the tissues and immune types those resources cover. CellTypist's flagship models are immune-centric, and curated panels encode protein-era markers that transfer poorly. Claude Code brings broad parametric marker knowledge and iterates (re-clusters, sub-clusters, checks dotplots). AnnDictionary shows agreement scales steeply with model size: an 8B open model is at 59% binary agreement against 84% for a frontier model. A small local model alone will not close the gap, so the fix must be structural.

**What real practice adds, concretely implementable:**
1. **Hierarchical annotation.** Coarse lineage first (immune / epithelial / endothelial / stromal / neural, etc.), then sub-cluster each lineage and annotate subtypes with lineage-restricted markers and the parent type in the prompt. Xiao et al. show parent-type context helps subtypes.
2. **Marker input as the papers use it.** Top 10–30 markers per cluster from a Wilcoxon test against all other cells, filtered by adjusted p and ranked by log2FC, plus species and tissue.
3. **A closed vocabulary.** Force labels to Cell Ontology terms (CL IDs) and score partial matches by ontology distance. This also enables fair evaluation, since AnnDictionary needed an LLM pass just to merge synonyms.
4. **Verify, don't trust.** Take the CellTypeAgent pattern: the LLM proposes candidates, then the expression of each candidate's canonical markers is checked in the cluster (dotplot fraction and mean) and, where available, against a reference atlas (CELLxGENE Census mean expression per type). Reject candidates whose canonical markers are absent.
5. **Consensus with abstention.** popV-style voting over CellTypist, marker scoring and LLM labels, aggregated on the ontology (vote for the lowest common ancestor when methods disagree). Report "unresolved / mixed" rather than forcing a label. Abdelaal et al. stress the value of a rejection option.
6. **Resolution discipline.** Annotate at a moderate resolution (Leiden about 0.5–1) and sub-cluster rather than over-cluster and merge, which AnnDictionary found harmful.
7. **Known LLM failure modes to guard against:**
   - neutrophil vs macrophage;
   - basal vs generic epithelial;
   - stromal over-splitting;
   - doublet or low-quality clusters labelled as real types (check doublet scores and mitochondrial fraction per cluster before annotating);
   - disease-state cells.
8. **Granularity rule used by authors.** Annotate only as deep as markers distinguish and cluster size supports. Report the hierarchy level of each label, as HLCA and CellTypist High/Low do.

### Gaps
- Several other LLM annotation tools and benchmarks were not verified this pass, so they are not cited: CASSIA, mLLMCelltype, LICT, scAgent (Mao et al. 2025), CellWhisperer, Cell2Sentence/C2S-Scale. They should be checked before citing.
- Hou & Ji's per-tissue full / partial / mismatch breakdown and their marker-number analysis were not retrievable (Springer and bioRxiv blocked). The "top 10 Wilcoxon markers" detail is the GPTCelltype default, not a verified figure from the paper.
- AnnDictionary's verdict that ensembles did not help conflicts with Xiao et al.'s verdict that ensembles gave the best median and stability for subtypes. The difference is plausibly in the model sets and the subtype vs broad task.
- I found no head-to-head published benchmark of LLMs vs CellTypist on non-immune new tissues.

---

## 3. scRNA-seq statistics: double dipping, pseudoreplication, composition analysis, and how results are reported

### Takeaway
The two most documented statistical errors are:
- testing DE between clusters defined on the same data ("double dipping"), which inflates p-values, so cluster-marker p-values should be treated as descriptive;
- treating cells rather than donors as replicates in condition comparisons, which gives massive false discoveries. Pseudobulk per donor × cell type with edgeR, DESeq2 or limma is the recommended default.

Composition must be tested with compositional, replicate-aware models.

### Cited Findings
**Double dipping**
- Testing for DE between clusters found on the same data violates the assumptions of standard tests and inflates type I error. The paper proposes a valid post-clustering test (the TN test) — [Zhang, Kamath & Tse 2019, Cell Systems, doi:10.1016/j.cels.2019.07.012](https://doi.org/10.1016/j.cels.2019.07.012)
- Selective inference for hierarchical clustering gives valid p-values for differences between estimated clusters — [Gao, Bien & Witten 2024, JASA, doi:10.1080/01621459.2022.2116331](https://doi.org/10.1080/01621459.2022.2116331)
- Count splitting splits Poisson counts into independent training and test sets. Clusters or pseudotime come from one, and DE is tested on the other — [Neufeld et al. 2024, Biostatistics, doi:10.1093/biostatistics/kxac047](https://doi.org/10.1093/biostatistics/kxac047)
- sc-best-practices lists this circularity explicitly: p-values from DE tests on clusters defined from the same data are inflated (verified this session) — [sc-best-practices: Annotation](https://www.sc-best-practices.org/cellular-structure/annotation/)

**Pseudoreplication (cells vs donors)**
- Squair et al. built 18 ground-truth datasets (matched bulk and single-cell) and compared 14 DE methods. Pseudobulk methods outperformed single-cell methods. Methods that ignore between-replicate variation "are biased and prone to false discoveries," and widely used single-cell methods can find hundreds of DE genes in the absence of biological differences, preferentially highly expressed genes (verified this session, abstract level) — [Squair et al. 2021, Nat Commun, doi:10.1038/s41467-021-25960-2](https://doi.org/10.1038/s41467-021-25960-2); [PMC8479118](https://pmc.ncbi.nlm.nih.gov/articles/PMC8479118/)
- Pseudoreplication inflates type I error, and mixed models with a donor random effect are a remedy — [Zimmerman, Espeland & Langefeld 2021, Nat Commun, doi:10.1038/s41467-021-21038-1](https://doi.org/10.1038/s41467-021-21038-1)
- muscat benchmarked differential-state methods for multi-sample, multi-condition data. Pseudobulk aggregation (sum counts) with edgeR, DESeq2 or limma performed well and was fast — [Crowell et al. 2020, Nat Commun, doi:10.1038/s41467-020-19894-4](https://doi.org/10.1038/s41467-020-19894-4)
- With a balanced metric, pseudobulk methods are superior and mixed models are not needed — [Murphy & Skene 2022, Nat Commun, doi:10.1038/s41467-022-35519-4](https://doi.org/10.1038/s41467-022-35519-4)
- Benchmark of differential-state methods for multi-subject data — [Junttila, Smolander & Elo 2022, Brief Bioinform, doi:10.1093/bib/bbac286](https://doi.org/10.1093/bib/bbac286)
- Benchmark of DE across batches: use batch-aware models on uncorrected data rather than DE on batch-corrected values — [Nguyen et al. 2023, Nat Commun, doi:10.1038/s41467-023-37126-3](https://doi.org/10.1038/s41467-023-37126-3)

**Composition analysis**
- scCODA is a Bayesian Dirichlet-multinomial model with a reference cell type. It addresses the compositional constraint that proportions sum to 1, so one type's change shifts the others — [Büttner et al. 2021, Nat Commun, doi:10.1038/s41467-021-27150-6](https://doi.org/10.1038/s41467-021-27150-6)
- propeller (speckle) transforms proportions (logit or arcsin-sqrt) and tests with limma across biological replicates — [Phipson et al. 2022, Bioinformatics, doi:10.1093/bioinformatics/btac582](https://doi.org/10.1093/bioinformatics/btac582)
- miloR does cluster-free differential abundance on kNN-graph neighbourhoods with an NB GLM — [Dann et al. 2022, Nat Biotechnol, doi:10.1038/s41587-021-01033-z](https://doi.org/10.1038/s41587-021-01033-z)
- sccomp uses a beta-binomial model with outlier handling — [Mangiola et al. 2023, PNAS, doi:10.1073/pnas.2203828120](https://doi.org/10.1073/pnas.2203828120)

### Inferences
- **How papers report scRNA results:**
  - UMAP coloured by annotated type;
  - dotplot or heatmap of canonical markers per type, the key annotation evidence;
  - a table of cell numbers per sample and type;
  - QC thresholds and the number of cells removed;
  - integration method;
  - clustering resolution;
  - pseudobulk DE per cell type with the donor as replicate (number of DE genes at FDR 5%, volcano plots);
  - composition changes with a replicate-aware test;
  - data deposited (GEO raw counts, CELLxGENE h5ad with author labels).
- **Choices that most often change conclusions:**
  - cells vs donors as replicates (Squair);
  - cluster-marker p-values reported as discoveries (double dipping);
  - integration over-correction removing condition signal;
  - annotation granularity, which changes composition results;
  - QC thresholds removing fragile types (e.g., neutrophils or cardiomyocytes, which have high mitochondrial fraction).
- **For BenchAnalyst:**
  - Refuse cell-level DE for condition comparisons when donors are available.
  - Require at least 2–3 donors per condition for pseudobulk DE.
  - Drop sample × type pseudobulks with very few cells.
  - Label cluster-marker statistics as descriptive.
  - Use propeller or scCODA for composition with the donor as unit.

### Gaps
- I did not find a 2024–2026 head-to-head benchmark of composition methods (scCODA vs propeller vs miloR vs sccomp) to cite.
- ClusterDE and data-thinning follow-ups to count splitting exist but were not verified this pass.

---

## 4. Bulk RNA-seq from count tables: workflow, design, filtering, shrinkage, thresholds, outliers, sample QC

### Takeaway
Published bulk DE follows:
1. Raw counts (not TPM/FPKM), with transcript-level quantification summarized by tximport.
2. Low-count filtering (filterByExpr, or DESeq2 independent filtering).
3. Normalization (TMM or median of ratios).
4. Exploratory MDS/PCA to spot outliers, batches and swaps.
5. A design matrix that includes known batch or pairing.
6. NB GLM (DESeq2 or edgeR QL) or limma-voom.
7. FDR control; optionally a fold-change threshold tested formally (TREAT / lfcThreshold), not applied post hoc.
8. Shrunken LFCs for ranking and plots.
9. Gene-set testing.

### Cited Findings
**Core workflows**
- DESeq2: median-of-ratios size factors, empirical Bayes shrinkage of dispersions and fold changes, Wald or LRT tests, automatic independent filtering, and Cook's-distance outlier handling — [Love, Huber & Anders 2014, Genome Biol, doi:10.1186/s13059-014-0550-8](https://doi.org/10.1186/s13059-014-0550-8). The step-by-step workflow (airway data) — [Love et al. 2015, F1000Research, doi:10.12688/f1000research.7035.2](https://doi.org/10.12688/f1000research.7035.2). DESeq2 vignette, which covers Cook's distance, outlier replacement with 7 or more replicates, lfcShrink and lfcThreshold — [Bioconductor DESeq2 vignette](https://bioconductor.org/packages/release/bioc/vignettes/DESeq2/inst/doc/DESeq2.html)
- edgeR:
  - original method — [Robinson, McCarthy & Smyth 2010, Bioinformatics, doi:10.1093/bioinformatics/btp616](https://doi.org/10.1093/bioinformatics/btp616)
  - TMM normalization — [Robinson & Oshlack 2010, Genome Biol, doi:10.1186/gb-2010-11-3-r25](https://doi.org/10.1186/gb-2010-11-3-r25)
  - the reads-to-pathways workflow with filterByExpr and quasi-likelihood F-tests — [Chen, Lun & Smyth 2016, F1000Research, doi:10.12688/f1000research.8987.2](https://doi.org/10.12688/f1000research.8987.2)
  - edgeR 4 — [Chen et al. 2025, NAR, doi:10.1093/nar/gkaf018](https://doi.org/10.1093/nar/gkaf018)
- limma-voom:
  - voom precision weights — [Law et al. 2014, Genome Biol, doi:10.1186/gb-2014-15-2-r29](https://doi.org/10.1186/gb-2014-15-2-r29)
  - limma — [Ritchie et al. 2015, NAR, doi:10.1093/nar/gkv007](https://doi.org/10.1093/nar/gkv007)
  - RNAseq123: counts → filterByExpr → TMM → MDS → design and contrasts → voom → lmFit/eBayes → treat → camera/roast/barcode plots — [Law et al. 2016, F1000Research, doi:10.12688/f1000research.9005.3](https://doi.org/10.12688/f1000research.9005.3)
  - sample quality weights — [Liu et al. 2015, NAR, doi:10.1093/nar/gkv412](https://doi.org/10.1093/nar/gkv412)
  - duplicateCorrelation for repeated measures or blocks — [Smyth, Michaud & Scott 2005, Bioinformatics, doi:10.1093/bioinformatics/bti270](https://doi.org/10.1093/bioinformatics/bti270)
- tximport aggregates transcript-level estimates to gene-level counts with offsets for count-based tools — [Soneson, Love & Robinson 2015, F1000Research, doi:10.12688/f1000research.7563.2](https://doi.org/10.12688/f1000research.7563.2)
- General best-practice survey — [Conesa et al. 2016, Genome Biol, doi:10.1186/s13059-016-0881-8](https://doi.org/10.1186/s13059-016-0881-8)

**Filtering and independent filtering**
- Filtering on a criterion independent of the test statistic under the null (e.g., overall mean count) increases power while keeping FDR control — [Bourgon, Gentleman & Huber 2010, PNAS, doi:10.1073/pnas.0914005107](https://doi.org/10.1073/pnas.0914005107). Filtering by group-specific expression would violate this. filterByExpr uses group sizes only to set the minimum number of samples.

**Fold-change thresholds and shrinkage**
- TREAT tests H0: |logFC| ≤ τ. Filtering DE genes by p-value and then by an ad hoc fold-change cut-off does not control FDR at the stated level — [McCarthy & Smyth 2009, Bioinformatics, doi:10.1093/bioinformatics/btp053](https://doi.org/10.1093/bioinformatics/btp053)
- apeglm shrinkage of LFCs for ranking and visualization — [Zhu, Ibrahim & Love 2019, Bioinformatics, doi:10.1093/bioinformatics/bty895](https://doi.org/10.1093/bioinformatics/bty895). ashr — [Stephens 2017, Biostatistics, doi:10.1093/biostatistics/kxw041](https://doi.org/10.1093/biostatistics/kxw041)

**Replicates and power**
- In a 48-replicate yeast experiment, with 3 replicates most tools found only 20–40% of the DE genes identified with the full set. The authors recommend at least 6 replicates, and 12 or more to find most DE genes — [Schurch et al. 2016, RNA, doi:10.1261/rna.053959.115](https://doi.org/10.1261/rna.053959.115)

**Batch, pairing and confounding**
- Batch effects are pervasive, and confounding of batch with condition is unrecoverable — [Leek et al. 2010, Nat Rev Genet, doi:10.1038/nrg2825](https://doi.org/10.1038/nrg2825)
- Removing batch effects with methods that retain group differences (e.g., ComBat with the group as covariate) and then testing on the corrected data gives exaggerated confidence. Including batch in the model is preferred — [Nygaard, Rødland & Hovig 2016, Biostatistics, doi:10.1093/biostatistics/kxv027](https://doi.org/10.1093/biostatistics/kxv027)
- Tools for unknown or unmodelled batch:
  - SVA — [Leek & Storey 2007, PLoS Genet, doi:10.1371/journal.pgen.0030161](https://doi.org/10.1371/journal.pgen.0030161)
  - RUVSeq — [Risso et al. 2014, Nat Biotechnol, doi:10.1038/nbt.2931](https://doi.org/10.1038/nbt.2931)
  - ComBat-seq, for counts — [Zhang, Parmigiani & Johnson 2020, NAR Genom Bioinform, doi:10.1093/nargab/lqaa078](https://doi.org/10.1093/nargab/lqaa078)

**Sample swaps and sex checks**
- 32 of 70 human expression studies (46%) had at least one sample whose metadata sex disagreed with expression of XIST, KDM5D and RPS4Y1. That gives a 99% lower bound of 33% for all studies. Mismatches were about 2% of samples (83 of 4,160), and another 10% of studies had samples of ambiguous sex. Same-sex swaps cannot be detected this way (verified this session) — [Toker, Feng & Pavlidis 2016, F1000Research, doi:10.12688/f1000research.9471.2](https://pmc.ncbi.nlm.nih.gov/articles/PMC5034794/)
- Genotype-based swap detection: MixupMapper — [Westra et al. 2011, Bioinformatics, doi:10.1093/bioinformatics/btr323](https://doi.org/10.1093/bioinformatics/btr323). NGSCheckMate — [Lee et al. 2017, NAR, doi:10.1093/nar/gkx193](https://doi.org/10.1093/nar/gkx193)

### Inferences
- **Mapping to BenchAnalyst's bulk tools** (filterByExpr, TMM or median of ratios, limma-voom/trend or NB GLM, designs, GSEA/ORA): the coverage is right. Practice adds five things:
  1. a mandatory exploratory step (MDS/PCA, library sizes, sex genes, sample correlation heatmap) before modelling;
  2. putting batch and pairing in the design (~ donor + condition) rather than pre-correcting;
  3. TREAT / lfcThreshold for "fold-change > X" questions instead of double filtering;
  4. lfcShrink for reported LFCs;
  5. honest handling of Cook's outliers: report them, don't silently drop samples.
- **Sex check:** an automatic XIST vs Y-gene check (RPS4Y1, DDX3Y, KDM5D, UTY, EIF1AY) costs almost nothing and catches the most common documented metadata error.

### Gaps
- No single paper quantifies how often published bulk studies omit batch from designs. The evidence is case-based (Leek 2010; Nygaard 2016).

---

## 5. Bulk RNA-seq: documented errors, gene-set testing pitfalls, and reporting

### Takeaway
Documented failure points:
- DESeq2 and edgeR FDR inflation on large, heterogeneous human population cohorts (contested);
- using TPM/FPKM for between-sample DE;
- competitive gene-set tests that ignore inter-gene correlation;
- gene-permutation GSEA where sample permutation is possible;
- ORA with the wrong background;
- uncorrected length bias.

### Cited Findings
**Large-sample FDR inflation (contested)**
- Li et al. (2022) ran permutation analysis on human population RNA-seq (e.g., an immunotherapy cohort). DESeq2 and edgeR produced exaggerated false positives, with actual FDR sometimes above 20% at a 5% target. The Wilcoxon rank-sum test controlled FDR at large n (roughly >8 per group). Violation of the NB model was the hypothesized cause — [Li et al. 2022, Genome Biol, doi:10.1186/s13059-022-02648-4](https://doi.org/10.1186/s13059-022-02648-4)
- A critique by Yang, Zhang and Chen attributed the inflation to outliers and showed that winsorization largely fixes DESeq2 and edgeR — [Yang et al. correspondence, Zenodo, doi:10.5281/zenodo.10871250](https://doi.org/10.5281/zenodo.10871250)
- The original group's 2024 response says the critiques do not overturn the main finding, and adds simulations under the NB model (verified this session, summary level) — [Ge et al. 2024, Genome Biol, doi:10.1186/s13059-024-03230-w](https://doi.org/10.1186/s13059-024-03230-w); [PMC11526515](https://pmc.ncbi.nlm.nih.gov/articles/PMC11526515)

**TPM/FPKM misuse**
- RPKM/FPKM/TPM are within-sample relative measures. Comparing them across samples or protocols is misleading, and normalized counts are preferred — [Zhao, Ye & Stanton 2020, RNA, doi:10.1261/rna.074922.120](https://doi.org/10.1261/rna.074922.120). On TPM's definition — [Wagner, Kin & Lynch 2012, Theory Biosci, doi:10.1007/s12064-012-0162-3](https://doi.org/10.1007/s12064-012-0162-3)
- Count-based DE tools require raw (or tximport-scaled) counts, not normalized values — [DESeq2 vignette](https://bioconductor.org/packages/release/bioc/vignettes/DESeq2/inst/doc/DESeq2.html)

**Gene-set testing**
- Goeman & Bühlmann distinguish competitive tests (H0: genes in the set are no more associated than other genes) from self-contained tests (H0: no gene in the set is associated). Gene-sampling (competitive) methods treat genes as independent sampling units and give misleadingly small p-values when genes are correlated. Subject-sampling (permutation of samples) is the statistically valid design — [Goeman & Bühlmann 2007, Bioinformatics, doi:10.1093/bioinformatics/btm051](https://doi.org/10.1093/bioinformatics/btm051)
- GSEA's original method permutes phenotype labels, which preserves gene-gene correlation — [Subramanian et al. 2005, PNAS, doi:10.1073/pnas.0506580102](https://doi.org/10.1073/pnas.0506580102). The GSEA user guide recommends phenotype permutation when there are enough samples (about 7 or more per group) and warns that gene-set permutation is less stringent — [GSEA User Guide](https://www.gsea-msigdb.org/gsea/doc/GSEAUserGuideFrame.html)
- camera is a competitive test that adjusts for inter-gene correlation estimated from the data — [Wu & Smyth 2012, NAR, doi:10.1093/nar/gks461](https://doi.org/10.1093/nar/gks461). roast is a self-contained rotation test — [Wu et al. 2010, Bioinformatics, doi:10.1093/bioinformatics/btq401](https://doi.org/10.1093/bioinformatics/btq401)
- fgsea, the fast preranked GSEA common in R pipelines, uses gene-level permutation — [Korotkevich et al., bioRxiv, doi:10.1101/060012](https://doi.org/10.1101/060012)
- ORA biases:
  - using the whole genome rather than the detected genes as background, and other biases, inflate enrichment — [Timmons, Szkop & Gallagher 2015, Genome Biol, doi:10.1186/s13059-015-0761-7](https://doi.org/10.1186/s13059-015-0761-7)
  - an audit of published enrichment analyses found widespread problems, most prominently unreported or inappropriate background lists and missing FDR correction — [Wijesooriya et al. 2022, PLoS Comput Biol, doi:10.1371/journal.pcbi.1009935](https://doi.org/10.1371/journal.pcbi.1009935)
- Transcript-length bias in RNA-seq DE inflates GO enrichment for long genes. goseq corrects it — [Oshlack & Wakefield 2009, Biol Direct, doi:10.1186/1745-6150-4-14](https://doi.org/10.1186/1745-6150-4-14); [Young et al. 2010, Genome Biol, doi:10.1186/gb-2010-11-2-r14](https://doi.org/10.1186/gb-2010-11-2-r14)
- Benchmark of gene-set methods — [Geistlinger et al. 2021, Brief Bioinform, doi:10.1093/bib/bbz158](https://doi.org/10.1093/bib/bbz158)

**Reporting standards**
- MINSEQE is the minimum information for sequencing experiments: raw data, processed counts, sample annotation, protocols — [FGED MINSEQE](https://www.fged.org/projects/minseqe/)

### Inferences
- **What papers report:**
  - PCA/MDS of samples;
  - the number of DE genes at FDR < 0.05, often with |log2FC| > 1;
  - volcano and MA plots;
  - a supplementary table (gene, baseMean/AveExpr, log2FC, SE, p, padj);
  - heatmaps of top genes;
  - enrichment (GO/KEGG/Hallmark) tables and plots;
  - software versions and the design formula.
- **Choices that change conclusions:**
  - batch or pairing omitted from the design;
  - method choice at large n (DESeq2/edgeR vs Wilcoxon vs limma-voom);
  - post-hoc fold-change cut-offs;
  - pre-correcting batch and then testing;
  - ORA background choice;
  - gene vs sample permutation;
  - outlier sample removal;
  - TPM-based DE.
- **For BenchAnalyst:**
  - When there are 7 or more samples per group, prefer camera/roast or phenotype-permutation GSEA. With fewer, use preranked GSEA and say it is competitive and gene-permuted.
  - ORA background = genes passing the expression filter.
  - At n > 8 per group in heterogeneous human cohorts, run a sensitivity check (limma-voom or Wilcoxon vs DESeq2) and report concordance.

### Gaps
- No independent third-party adjudication of the Li et al. vs Yang et al. dispute was found. The 2026 arXiv preprint "Tool Choice Matters: edgeR vs DESeq2" (arXiv:2601.04122) appeared in search but was not read.

---

## 6. Quantitative proteomics: workflows (MaxQuant/Perseus, DIA-NN, Spectronaut, TMT), filtering, normalization, and their benchmarks

### Takeaway
The canonical LFQ workflow:
1. Search engine output (MaxQuant proteinGroups.txt; DIA-NN report or pg_matrix; Spectronaut report).
2. Remove contaminants, reverse decoys and "only identified by site".
3. Apply protein-level q-value filters (DIA-NN/Spectronaut, 1%).
4. log2-transform the intensities (MaxLFQ or LFQ).
5. Filter by valid values (e.g., present in ≥70% or n of N in at least one group).
6. Normalize (median centring or VSN, if the engine has not already).
7. Impute (Perseus downshifted Gaussian, MinProb, QRILC, kNN) or use a missing-aware model.
8. Moderated test (limma; or Perseus t-test with permutation FDR and s0).

TMT adds ratio-compression and multi-batch (IRS / reference channel) issues. Engine settings (normalization, top-N, quantification mode) materially change variance and results.

### Cited Findings
**MaxQuant / Perseus**
- MaxQuant: [Cox & Mann 2008, Nat Biotechnol, doi:10.1038/nbt.1511](https://doi.org/10.1038/nbt.1511). Protocol: [Tyanova, Temu & Cox 2016, Nat Protoc, doi:10.1038/nprot.2016.136](https://doi.org/10.1038/nprot.2016.136)
- MaxLFQ is delayed normalization plus maximal peptide-ratio extraction — [Cox et al. 2014, Mol Cell Proteomics, doi:10.1074/mcp.M113.031591](https://doi.org/10.1074/mcp.M113.031591)
- Perseus workflow: filter contaminants, reverse and only-identified-by-site; log2-transform; valid-value filter; impute from a downshifted normal distribution; t-test or ANOVA with permutation-based FDR; volcano plots with an s0 fudge factor — [Tyanova et al. 2016, Nat Methods, doi:10.1038/nmeth.3901](https://doi.org/10.1038/nmeth.3901). SAM s0 / permutation FDR — [Tusher, Tibshirani & Chu 2001, PNAS, doi:10.1073/pnas.091062498](https://doi.org/10.1073/pnas.091062498)
- DEP (R) packages a common alternative: filter proteins seen in all replicates of at least one condition, VSN, MinProb/man/kNN imputation, then limma — [Zhang et al. 2018, Nat Protoc, doi:10.1038/nprot.2017.147](https://doi.org/10.1038/nprot.2017.147)

**DIA engines**
- DIA-NN uses neural-network scoring and interference correction. Its output carries precursor- and protein-group q-values and a MaxLFQ-based protein quantity — [Demichev et al. 2020, Nat Methods, doi:10.1038/s41592-019-0638-x](https://doi.org/10.1038/s41592-019-0638-x); [DIA-NN GitHub/README](https://github.com/vdemichev/DiaNN)
- Benchmark of DIA-NN, Spectronaut, MaxDIA and Skyline across spectral library strategies on Orbitrap and timsTOF. DIA-NN and Spectronaut each had distinct strengths, and there is no universal winner (verified this session, summary level) — [Lou et al. 2023, Nat Commun, doi:10.1038/s41467-022-35740-1](https://doi.org/10.1038/s41467-022-35740-1)
- Large patient-cohort DIA benchmark comparing software and library strategies — [Fröhlich et al. 2022, Nat Commun, doi:10.1038/s41467-022-30094-0](https://doi.org/10.1038/s41467-022-30094-0)
- Benchmark on a complex proteomic standard — [Gotti et al. 2021, J Proteome Res, doi:10.1021/acs.jproteome.1c00490](https://doi.org/10.1021/acs.jproteome.1c00490)
- A 2023 multi-dataset comparison of OpenSWATH, EncyclopeDIA, Skyline, DIA-NN and Spectronaut (verified this session, summary only) — [PMC10458344](https://pmc.ncbi.nlm.nih.gov/articles/PMC10458344)
- **Settings change variance (Brenes 2024)** (verified this session) — [Brenes 2024, J Proteome Res, doi:10.1021/acs.jproteome.4c00461](https://doi.org/10.1021/acs.jproteome.4c00461):
  - DIA-NN 1.8 "High Precision" mode gives a median CV about 45% lower than "High Accuracy".
  - Disabling Spectronaut's default Top-3 precursor filter and global normalization raises CV about 35% above the default.
  - Recommendation: report quantification settings and the CV formula.

**Navarro / LFQbench (HYE mixtures)**
- Navarro et al. ran a multicentre benchmark of SWATH/DIA software (OpenSWATH, SWATH 2.0, Skyline, Spectronaut, DIA-Umpire). Hybrid proteome samples mixed human, yeast and E. coli at known ratios (human 1:1, yeast 2:1, E. coli 1:4), with LFQbench metrics (accuracy, precision, ratio deviation). After iterative optimization with developers, the tools converged to similar performance — [Navarro et al. 2016, Nat Biotechnol, doi:10.1038/nbt.3685](https://doi.org/10.1038/nbt.3685)
- LFQbench — [Kuharev et al. 2015, Proteomics, doi:10.1002/pmic.201400396](https://doi.org/10.1002/pmic.201400396)
- Modern HYE benchmark across DDA and DIA on several instruments (PXD028735) — [Van Puyvelde et al. 2022, Sci Data, doi:10.1038/s41597-022-01216-6](https://doi.org/10.1038/s41597-022-01216-6)
- ProteoBench is a community (EuBIC-MS / EuPA) platform with LFQ DDA and DIA modules and an entrapment FDR module. Its docs say it should not be used for generalized "best workflow" claims (verified this session) — [ProteoBench preprint, bioRxiv Dec 2025](https://www.biorxiv.org/content/10.64898/2025.12.09.692895.full.pdf); [ProteoBench docs](https://proteobench.readthedocs.io/en/latest/)

**Normalization**
- Systematic evaluation of proteomics normalization methods: VSN was consistently among the best at reducing variation between technical replicates — [Välikangas, Suomi & Elo 2018, Brief Bioinform, doi:10.1093/bib/bbw095](https://doi.org/10.1093/bib/bbw095). VSN — [Huber et al. 2002, Bioinformatics, doi:10.1093/bioinformatics/18.suppl_1.S96](https://doi.org/10.1093/bioinformatics/18.suppl_1.S96)
- Median normalization assumes most proteins do not change. MaxLFQ and DIA-NN/Spectronaut already normalize, so normalizing again stacks assumptions — [Cox et al. 2014](https://doi.org/10.1074/mcp.M113.031591); [Brenes 2024](https://doi.org/10.1021/acs.jproteome.4c00461)

**TMT**
- Co-isolation interference compresses reporter-ion ratios toward 1:1. MS3 reduces it — [Ting et al. 2011, Nat Methods, doi:10.1038/nmeth.1714](https://doi.org/10.1038/nmeth.1714). SPS-MS3 — [McAlister et al. 2014, Anal Chem, doi:10.1021/ac502040v](https://doi.org/10.1021/ac502040v). Measuring and managing ratio compression — [Savitski et al. 2013, J Proteome Res, doi:10.1021/pr400098r](https://doi.org/10.1021/pr400098r)
- Multi-plex experiments need a pooled reference channel in every plex and IRS normalization. Without it, plex is the dominant batch effect — [Plubell et al. 2017, Mol Cell Proteomics, doi:10.1074/mcp.M116.065524](https://doi.org/10.1074/mcp.M116.065524)
- Multi-batch TMT shows false positives, batch effects and missing values that compound across plexes — [Brenes et al. 2019, Mol Cell Proteomics, doi:10.1074/mcp.RA119.001472](https://doi.org/10.1074/mcp.RA119.001472)
- MSstatsTMT: a mixed model with plex and channel structure — [Huang et al. 2020, Mol Cell Proteomics, doi:10.1074/mcp.RA120.002105](https://doi.org/10.1074/mcp.RA120.002105)

### Inferences
- **Mapping to BenchAnalyst's proteomics tools** (filtering, valid values, log2, normalization, explicit imputation with a sensitivity re-run, TMT, limma-trend): this matches the DEP/Perseus consensus.
- **What practice adds:**
  1. Engine-aware ingestion. Know which DIA-NN columns are already normalized (PG.MaxLFQ vs PG.Quantity); know Spectronaut's default normalization and Top-3; filter by Lib/Global PG q-value ≤ 0.01. Avoid double normalization.
  2. Removing MaxQuant contaminant, reverse and only-by-site rows before anything else.
  3. TMT: require a reference channel and IRS (or MSstatsTMT) for multi-plex designs, and report MS2 vs MS3 acquisition, since MS2 means compressed fold changes.
  4. Report CVs and engine settings.

### Gaps
- DIA-NN column semantics change across versions (1.8 vs 1.9 vs 2.x). The README was not re-read this pass, so the agent should look up column definitions per version.
- I found no peer-reviewed 2025–2026 head-to-head DIA-NN vs Spectronaut benchmark that uses entrapment-validated FDR. Only a HUPO 2024 conference abstract exists (Section 7).

---

## 7. Proteomics statistics: missing values (MNAR vs MAR), imputation, limma vs t-test, protein-level FDR, and reporting standards

### Takeaway
Missing values in LFQ are a mixture: MNAR, from left-censoring of low-abundance peptides, and MAR/MCAR. The best imputation depends on that mix.
- Left-censored imputation (downshift, MinProb, QRILC) suits MNAR-dominated data.
- kNN, SVD or random forest suit MAR.
- Imputation can create false positives, so sensitivity analysis or missing-aware models (proDA, msImpute, MSstats) are recommended.

Moderated statistics (limma, DEqMS) beat ordinary t-tests at the small n typical of proteomics. Search engines' FDR control should be validated, since entrapment studies show peptide-level FDR is not consistently controlled. Reporting follows MIAPE, MCP guidelines and ProteomeXchange deposition.

### Cited Findings
**Missing values and imputation**
- Lazar et al. (2016) argue that LFQ missingness combines MNAR (left-censored) and MCAR. Imputation performance depends on that proportion: MNAR methods work when censoring dominates, MAR methods (kNN, SVD, MLE) when random missingness dominates, and a mismatched choice biases DE — [Lazar et al. 2016, J Proteome Res, doi:10.1021/acs.jproteome.5b00981](https://doi.org/10.1021/acs.jproteome.5b00981)
- Review and evaluation of imputation for label-free proteomics — [Webb-Robertson et al. 2015, J Proteome Res, doi:10.1021/pr501138h](https://doi.org/10.1021/pr501138h)
- Seven imputation methods compared on spike-in and real LFQ data, judged by true positives and false altered-protein discovery rate (verified this session, summary) — [Jin et al. 2021, Sci Rep, doi:10.1038/s41598-021-81279-4](https://doi.org/10.1038/s41598-021-81279-4)
- Hybrid MAR plus left-censored and multiple-imputation approaches, describing MinDet, MinProb and QRILC (verified this session, summary) — [Gardner & Freitas 2021, Int J Mol Sci, PMC8431783](https://pmc.ncbi.nlm.nih.gov/articles/PMC8431783/)
- 2024 benchmark: imputation should be tailored to the data's characteristics (verified this session, summary) — [Wryk et al. 2024, Int J Mol Sci, PMC11728106](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11728106/)
- Single-value replacement (e.g., zero or minimum) generally performs poorly (verified this session, summary) — [PMC10949645](https://pmc.ncbi.nlm.nih.gov/articles/PMC10949645)
- Missingness-aware alternatives to imputation:
  - msImpute — [PMC10368900](https://pmc.ncbi.nlm.nih.gov/articles/PMC10368900)
  - proDA, a probabilistic dropout model — [Bioconductor proDA](https://bioconductor.org/packages/proDA)
  - imputeLCMD (MinProb/QRILC) — [CRAN imputeLCMD](https://cran.r-project.org/package=imputeLCMD)

**Statistical testing**
- Moderated t-statistics (limma) outperform ordinary t-tests for detecting protein abundance changes in small-sample proteomics — [Kammers et al. 2015, EuPA Open Proteomics, doi:10.1016/j.euprot.2015.02.002](https://doi.org/10.1016/j.euprot.2015.02.002)
- DEqMS extends limma by modelling variance as a function of the number of PSMs or peptides per protein — [Zhu et al. 2020, Mol Cell Proteomics, doi:10.1074/mcp.TIR119.001646](https://doi.org/10.1074/mcp.TIR119.001646)
- MSstats fits feature-level linear mixed models — [Choi et al. 2014, Bioinformatics, doi:10.1093/bioinformatics/btu305](https://doi.org/10.1093/bioinformatics/btu305)
- MSqRob does peptide-level robust ridge regression — [Goeminne et al. 2016, Mol Cell Proteomics, doi:10.1074/mcp.M115.055897](https://doi.org/10.1074/mcp.M115.055897)

**FDR control**
- Target-decoy strategy — [Elias & Gygi 2007, Nat Methods, doi:10.1038/nmeth1019](https://doi.org/10.1038/nmeth1019)
- Protein-level FDR needs its own control, because peptide-level FDR does not carry over (errors accumulate when aggregating). Picked target-decoy is one solution — [Savitski et al. 2015, Mol Cell Proteomics, doi:10.1074/mcp.M114.046995](https://doi.org/10.1074/mcp.M114.046995). For large DIA studies, experiment-wide vs run-specific error rates — [Rosenberger et al. 2017, Nat Methods, doi:10.1038/nmeth.4398](https://doi.org/10.1038/nmeth.4398)
- Entrapment study (verified this session, abstract level) — [Wen et al. 2025, Nat Methods, doi:10.1038/s41592-025-02719-x](https://doi.org/10.1038/s41592-025-02719-x); [PMC12240826](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12240826/):
  - Of three common ways to validate FDR control with entrapment, one is invalid, one gives only a lower bound, and one is valid but under-powered.
  - DIA-NN, Spectronaut and EncyclopeDIA did not consistently control peptide-level FDR across conditions.
  - The FDRBench tool builds entrapment databases.
- HUPO 2024 conference abstract: at nominal 1% precursor FDR, DIA-NN reported about 17% more precursors than Spectronaut or Chimerys but lost about 16% at 1% entrapment-estimated FDR, so accurate FDR control evened out performance. This is a conference abstract, not peer-reviewed; treat with caution (verified this session) — [HUPO 2024 abstract](https://programme.conventus.de/hupo-2024/program/program-points/60c99fd7-b4e2-4cae-adcd-fce8d1e9f203)

**Reporting standards**
- MIAPE, the Minimum Information About a Proteomics Experiment — [Taylor et al. 2007, Nat Biotechnol, doi:10.1038/nbt1329](https://doi.org/10.1038/nbt1329)
- MCP reporting guidelines for protein identification data — [Bradshaw et al. 2006, Mol Cell Proteomics, doi:10.1074/mcp.E600001-MCP200](https://doi.org/10.1074/mcp.E600001-MCP200). MCP targeted-MS guidelines — [Abbatiello et al. 2017, Mol Cell Proteomics, doi:10.1074/mcp.E117.067801](https://doi.org/10.1074/mcp.E117.067801)
- HUPO HPP MS data interpretation guidelines 3.0 — [Deutsch et al. 2019, J Proteome Res, doi:10.1021/acs.jproteome.9b00542](https://doi.org/10.1021/acs.jproteome.9b00542)
- ProteomeXchange / PRIDE deposition — [Deutsch et al. 2023, NAR, doi:10.1093/nar/gkac1040](https://doi.org/10.1093/nar/gkac1040). SDRF-Proteomics sample metadata — [Dai et al. 2021, J Proteome Res, doi:10.1021/acs.jproteome.0c00376](https://doi.org/10.1021/acs.jproteome.0c00376)

### Inferences
- **What papers report:**
  - search engine and version, FASTA and contaminant database;
  - PSM, peptide and protein FDR (1%);
  - quantification mode (LFQ / MaxLFQ / TMT with MS2 or MS3);
  - number of protein groups quantified;
  - filtering rule (valid values);
  - normalization and imputation method, with parameters such as width 0.3 and downshift 1.8;
  - the test (limma, or t-test with permutation FDR and s0);
  - volcano plot with thresholds (e.g., adj. p < 0.05 and |log2FC| > 1);
  - PXD accession.
- **Choices that change conclusions:**
  - imputation method, especially for proteins missing in one entire group ("on/off" proteins, which drive many reported hits);
  - valid-value threshold;
  - double normalization;
  - t-test vs limma at n = 3;
  - TMT MS2 compression;
  - multi-plex batch without IRS;
  - protein-group inference and razor peptides.
- **For BenchAnalyst:** keep the explicit imputation plus sensitivity re-run, which is ahead of most papers. Add:
  1. a missingness diagnostic (missingness vs mean intensity, as evidence of MNAR);
  2. reporting "on/off" proteins separately from imputed fold changes;
  3. a missing-aware model (proDA or msImpute) as an alternative arm;
  4. a check that engine-level FDR filters were applied.

### Gaps
- A single authoritative 2024–2026 benchmark that ranks imputation methods for downstream limma DE on HYE data was not found this pass. Results across benchmarks are data-dependent.
- Exact current MCP author-guideline URLs were not verified.

---

## 8. Public datasets usable as "reproduce the paper's key result" benchmark tasks

### Takeaway
Each modality has well-known public datasets with raw counts or search output and published results:
- scRNA: Kang 2018 IFN-β PBMC, Perez 2022 lupus, Tabula Sapiens, HLCA, and CELLxGENE collections with author labels.
- Bulk: airway, pasilla, the RNAseq123 / Chen et al. mammary datasets, SEQC, recount3, and GEO's NCBI-generated counts.
- Proteomics: Navarro HYE (PXD002952), Van Puyvelde HYE (PXD028735), UPS1 spike-ins, and CPTAC on the Proteomic Data Commons.

### Cited Findings
**scRNA-seq**
- Kang et al. 2018: 8 lupus patients' PBMCs, IFN-β-stimulated vs control, multiplexed with demuxlet. It is the standard multi-donor dataset for pseudobulk differential-state benchmarking, used in muscat — [Kang et al. 2018, Nat Biotechnol, doi:10.1038/nbt.4042](https://doi.org/10.1038/nbt.4042); [Crowell et al. 2020](https://doi.org/10.1038/s41467-020-19894-4)
- Perez et al. 2022: about 1.2M PBMCs from lupus cases and controls, with many donors; suits donor-level DE and composition — [Perez et al. 2022, Science, doi:10.1126/science.abf1970](https://doi.org/10.1126/science.abf1970)
- Tabula Sapiens: expert per-tissue labels, a benchmark for annotation across many tissues. AnnDictionary used v2 — [Tabula Sapiens 2022, Science, doi:10.1126/science.abl4896](https://doi.org/10.1126/science.abl4896)
- HLCA: hierarchical labels — [Sikkema et al. 2023, Nat Med, doi:10.1038/s41591-023-02327-2](https://doi.org/10.1038/s41591-023-02327-2)
- CZ CELLxGENE Discover and Census: standardized h5ad files with author cell-type labels mapped to Cell Ontology IDs — [CZI 2025, NAR, doi:10.1093/nar/gkae1142](https://doi.org/10.1093/nar/gkae1142); [cellxgene.cziscience.com](https://cellxgene.cziscience.com/)
- Squair et al.'s 18 matched bulk and single-cell ground-truth datasets for DE — [Squair et al. 2021](https://pmc.ncbi.nlm.nih.gov/articles/PMC8479118/)

**Bulk RNA-seq**
- airway (dexamethasone-treated airway smooth muscle, paired by donor; the DESeq2 workflow dataset) — [Himes et al. 2014, PLoS One, doi:10.1371/journal.pone.0099625](https://doi.org/10.1371/journal.pone.0099625); [Love et al. 2015](https://doi.org/10.12688/f1000research.7035.2)
- pasilla (Drosophila knockdown, with a library-type batch) — [Brooks et al. 2011, Genome Res, doi:10.1101/gr.108662.110](https://doi.org/10.1101/gr.108662.110)
- RNAseq123 mouse mammary data (GSE63310) — [Sheridan et al. 2015, BMC Cancer, doi:10.1186/s12885-015-1187-z](https://doi.org/10.1186/s12885-015-1187-z); [Law et al. 2016](https://doi.org/10.12688/f1000research.9005.3)
- Chen, Lun & Smyth's mammary dataset (GSE60450) — [Fu et al. 2015, Nat Cell Biol, doi:10.1038/ncb3117](https://doi.org/10.1038/ncb3117); [Chen et al. 2016](https://doi.org/10.12688/f1000research.8987.2)
- SEQC/MAQC-III titrations with known mixing ratios — [SEQC/MAQC-III Consortium 2014, Nat Biotechnol, doi:10.1038/nbt.2957](https://doi.org/10.1038/nbt.2957)
- 48-replicate yeast — [Schurch et al. 2016](https://doi.org/10.1261/rna.053959.115)
- recount3 uniformly processed counts — [Wilks et al. 2021, Genome Biol, doi:10.1186/s13059-021-02533-6](https://doi.org/10.1186/s13059-021-02533-6)
- GEO's NCBI-generated RNA-seq count matrices for human and mouse series — [NCBI GEO RNA-seq counts](https://www.ncbi.nlm.nih.gov/geo/info/rnaseqcounts.html)

**Proteomics**
- Navarro HYE SWATH data — [Navarro et al. 2016](https://doi.org/10.1038/nbt.3685)
- Van Puyvelde HYE (PXD028735) — [Van Puyvelde et al. 2022](https://doi.org/10.1038/s41597-022-01216-6)
- ProteoBench modules, which provide fixed public input files and community-submitted results — [ProteoBench](https://proteobench.readthedocs.io/en/latest/)
- CPTAC on the Proteomic Data Commons (TMT tumour cohorts with published hit lists):
  - CPTAC data portal — [Edwards et al. 2015, J Proteome Res, doi:10.1021/pr501254j](https://doi.org/10.1021/pr501254j); [PDC](https://pdc.cancer.gov/)
  - ccRCC — [Clark et al. 2019, Cell, doi:10.1016/j.cell.2019.10.007](https://doi.org/10.1016/j.cell.2019.10.007)
  - breast — [Mertins et al. 2016, Nature, doi:10.1038/nature18003](https://doi.org/10.1038/nature18003)
- PRIDE / ProteomeXchange for proteinGroups.txt and DIA-NN reports deposited with papers — [Deutsch et al. 2023](https://doi.org/10.1093/nar/gkac1040)

### Inferences
**Good "reproduce the key result" tasks:**
1. Kang 2018: number and identity of IFN-response genes per cell type, pseudobulk with donor as replicate. The trap: cell-level Wilcoxon inflates the counts.
2. A CELLxGENE dataset from a non-immune tissue, scored against the author labels with ontology-aware partial credit. This is the closest match to BenchAnalyst's weak point.
3. airway: the paired design (~ cell + dex). The trap: omitting donor.
4. HYE proteomics: recover the known 1:1, 2:1 and 1:4 ratios and the species-specific "DE" calls. The traps: imputation and normalization choices.
5. A CPTAC tumour-vs-normal TMT comparison with IRS.

Held-out data (Tabula Sapiens v2 cells released after Dec 2024, new CELLxGENE collections) reduces training-set leakage, which both AnnDictionary and Xiao et al. flag.

### Gaps
- Specific GEO accessions with published DE lists beyond the tutorial datasets, and PRIDE accessions with deposited proteinGroups plus published hit lists, need curation. I did not enumerate them this pass.
- Kang 2018 donor and condition details are cited from memory of the paper, not re-read.

---

## 9. Existing agent benchmarks in this space, and what an AI analysis agent needs to do these analyses well

### Takeaway
Agent benchmarks consistently show that procedural steps (normalization, QC) are near-solved. Judgement steps are weak: cell typing, choosing DE tests and subsets, interpreting clusters. The best frontier agents score only about 50% on scRNA tasks (scBench) and 17–21% on open-answer bioinformatics (BixBench original). Self-reflection, retrieval and planning matter most. Domain verification loops (database checks, marker re-checks) turn LLM proposals into trustworthy calls.

### Cited Findings
- **scBench (LatchBio, Feb 2026)** — [Workman et al. 2026, arXiv:2602.09063](https://arxiv.org/abs/2602.09063); [LatchBio blog](https://blog.latch.bio/p/scbench-can-ai-agents-analyze-real) (verified this session):
  - 394 deterministic pass/fail problems across 6 platforms: cell typing 30%, DE 18%, dimensionality reduction 17.5%, clustering 12.4%, normalization 11.2%, QC 9.1%, trajectory 1.8%.
  - Harness: mini-SWE-agent, 100 steps, 3 runs.
  - Overall: Claude Opus 4.6 52.8%, Opus 4.5 49.9%, GPT-5.2 45.2%, Sonnet 4.5 44.2%, GPT-5.1 37.9%, Grok-4.1 35.6%, Grok-4 33.9%, Gemini 2.5 Pro 29.2%.
  - Mean by task: normalization 70.4%, QC 55.3%, clustering 38.3%, cell typing 34.9%, DE 27.0%.
  - Platform effects (e.g., MissionBio 26.4% vs CSGenetics 59.1%) rival model effects.
  - The authors recommend platform-aware context, assay-specific tooling and self-calibration, and warn against autonomous use without verifying intermediate results.
  - The follow-up scBench-Long has 21 long-horizon evaluations; the best model-harness pair passed 16 of 63 runs (25.4%) (search summary).
- **Liu et al. (arXiv Aug 2025; Genome Biol 2026):** 50 real-world single-cell omics tasks. Grok3-beta was best among those tested. Multi-agent role division improved collaboration and efficiency, and high-quality code generation was crucial. Self-reflection had the largest impact, then RAG, then planning. Persistent problems: code generation, long context, context-aware retrieval (verified this session, abstract level) — [Liu et al., arXiv:2508.13201](https://arxiv.org/abs/2508.13201); [Genome Biol, doi:10.1186/s13059-026-03998-z](https://doi.org/10.1186/s13059-026-03998-z)
- **BixBench (FutureHouse, 2025):** 53 analytical scenarios with 296 open-answer questions over real data and notebooks. Frontier models scored about 17% open-answer in v1 and about 21% in v3 (Oct 2025). A third-party curated subset, BixBench-Verified-50, reports much higher scores (e.g., Claude Code with Opus 4.6 at 65.3%), but on a different task set (verified this session, summary level) — [Mitchener et al. 2025, arXiv:2503.00096](https://arxiv.org/abs/2503.00096); [Speak to a Protein, arXiv:2510.17826](https://arxiv.org/pdf/2510.17826)
- **BioDiscoveryAgent:** an LLM agent that designs genetic perturbation experiments (CRISPR screen gene selection) — [Roohani et al. 2024, arXiv:2405.17631](https://arxiv.org/abs/2405.17631)
- **CellAgent:** a multi-agent framework (planner, executor, evaluator) for automated scRNA analysis — [Xiao et al. 2024, arXiv:2407.09811](https://arxiv.org/abs/2407.09811)
- **CellTypeAgent:** LLM proposal plus CELLxGENE verification (Section 2) — [arXiv:2505.08844](https://arxiv.org/abs/2505.08844)
- **Biomni:** a general biomedical agent with a large tool and database environment — [Huang et al. 2025, bioRxiv, doi:10.1101/2025.05.30.656746](https://doi.org/10.1101/2025.05.30.656746)
- **LAB-Bench:** practical biology research tasks, including data analysis — [Laurent et al. 2024, arXiv:2407.10362](https://arxiv.org/abs/2407.10362)
- **scPilot (arXiv Feb 2026):** LLM reasoning for automated single-cell analysis (title only from search) — [arXiv:2602.11609](https://arxiv.org/abs/2602.11609)

### Inferences
**What an AI analysis agent needs, synthesized for BenchAnalyst:**

1. **Workflow knowledge encoded as guarded defaults, plus explicit judgement points.**
   - Defaults: normalize-log-PCA; pseudobulk DE; limma for proteomics; filterByExpr/TMM.
   - Judgement points get a diagnostic and a logged decision: QC thresholds (MAD), ambient correction, integration method, clustering resolution, annotation depth, imputation, GSEA permutation type, design formula.
2. **Hard-coded statistical guardrails against the documented errors:**
   - no cell-level condition DE when donors exist (Squair);
   - cluster-marker p-values reported as descriptive (double dipping);
   - batch and pairing in the design rather than pre-correction (Nygaard);
   - counts, not TPM, for DE;
   - TREAT, not a post-hoc fold-change filter;
   - correct ORA background;
   - phenotype vs gene permutation stated;
   - an imputation sensitivity arm;
   - no double normalization of engine-normalized proteomics output;
   - IRS for multi-plex TMT;
   - a sex and swap check for bulk.
3. **An annotation module redesigned around how experts and the best LLM pipelines work:**
   - hierarchical coarse-to-fine annotation;
   - top 10–30 Wilcoxon markers with tissue, species and parent context;
   - Cell Ontology-constrained output;
   - an expression verification loop against canonical markers in the data and a reference atlas (CELLxGENE Census);
   - an ensemble with CellTypist and marker scoring, voting on the ontology;
   - abstention on disagreement;
   - per-cluster QC (doublet and mitochondrial) checks before naming.
4. **Self-verification and reflection.** Re-plot dotplots of the claimed markers and check that the claimed DE direction matches raw pseudobulk means. Liu et al. found self-reflection the most impactful agent component, and scBench's authors call for self-calibration.
5. **Platform and engine awareness.** scBench shows 30–40-point drops on less-documented platforms. In proteomics the analogue is knowing DIA-NN, Spectronaut and MaxQuant column semantics and defaults (Brenes 2024).
6. **Reporting templates matching published conventions.** Methods text with versions, thresholds, design formula and FDR; standard figures (UMAP plus marker dotplot, MDS, volcano, enrichment); deposition-style tables.
7. **Evaluation on held-out public data with author labels or known truth** (Section 8), scored with ontology-aware partial credit for annotation and known-ratio recovery for proteomics.

### Gaps
- No public benchmark specifically evaluates agents on bulk RNA-seq count-table DE or on proteomics search-output analysis comparable to scBench. BixBench includes some bulk and other omics questions, but I did not find a proteomics-specific agent benchmark.
- CellVoyager, BioAgentBench and similar 2025–2026 systems were not verified this pass.
- Per-model results for open local models (Qwen and Llama class) on scBench were not reported in the material read. AnnDictionary's Llama 3.1 8B / 70B / 405B results (59 / 74 / 82% binary agreement) are the best available evidence on how open-model size affects annotation.
