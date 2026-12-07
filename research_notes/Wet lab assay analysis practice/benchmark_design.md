# Benchmark design for wet-lab and biological data-analysis agents (for BenchAnalyst)

Scope note: notes compiled 2026-12-05. "Verified" below means the figure was read from the paper, abstract or official page during this session. A few classic references (marked "[not re-fetched]") are cited from well-established bibliographic knowledge and were not re-opened here. The report writer should spot-check those DOIs before publication.

---

## 1. Existing benchmarks for bio and data-analysis agents: task design, scoring, known weaknesses

### Takeaway
Bio-agent benchmarks have moved through three stages: multiple-choice knowledge tests (LAB-Bench, 2024), agentic analysis of real data scored on a final answer (BixBench 2025; scBench, SpatialBench, BioAgent Bench 2025-26), and trajectory or rubric grading (PaperBench 2025; SpatialBench-Long and BiomniBench 2026). The same weaknesses recur. Ground truth is often underspecified or wrong. Rigid graders reject valid alternative methods. Tasks either name the method, which makes them procedural and causes ceiling effects, or leave it open without tolerance for defensible alternatives, which makes them ambiguous. The best current design rule is LatchBio's "specify what, not how", combined with deterministic graders whose tolerances are calibrated by running several valid methods.

### Cited Findings

**Bio and computational-biology agent benchmarks**

- **BixBench (FutureHouse, arXiv 2503.00096; v1 Feb 2025, v3 Oct 2025).** v1: 53 analytical scenarios and 296 open-answer questions. Frontier models reached about 17% open-answer accuracy and did no better than random on multiple choice. v3 headline: about 21% at best on open answers. — [arXiv 2503.00096](https://arxiv.org/abs/2503.00096v3)
  - In the v3 text, contracted PhD-level bioinformaticians built 61 "capsules". Each capsule has a hypothesis, the data, an analysis notebook in Python, R or bash, a result, and a true/false answer. There are 205 open-answer questions, 3.8 per capsule on average. The agent starts with an empty Jupyter notebook plus the data. An LLM judge (Claude 3.5 Sonnet) grades open answers as binary. Each analysis runs 5 times. MCQs are drafted by Claude 3.5 Sonnet and edited by experts. With an "insufficient information" option, models scored near random because they opted out. Without that option, scores were above random, which the authors suspect reflects recall rather than analysis. Claude 3.5 Sonnet scored 21% and GPT-4o 15%. Image ablation had no significant effect, there is no human baseline, and models read plots poorly. — [BixBench v3 HTML](https://arxiv.org/html/2503.00096v3)
  - The counts differ between versions (53/296 in v1 versus 61/205 in v3). Cite the version explicitly. — [arXiv 2503.00096v1](https://arxiv.org/abs/2503.00096v1); [v3](https://arxiv.org/html/2503.00096v3)
- **BixBench quality problems (2026).** Phylo, maker of Biomni Lab and so not a neutral party, published a corrected "BixBench-Verified-50" subset and catalogued the failure types:
  - Underspecified questions, e.g. whether "benign" includes Likely Benign, or GSEA versus ORA for enrichment.
  - Wrong ground truth, e.g. the reference ran DESeq2 on already-normalized data, dropped samples on unstated discretion, or used a different file from the one the question named.
  - Accuracy rose sharply on the corrected subset: Biomni Lab 52.2% to 88.7%, Edison Analysis 42.4% to 78.0%, Claude Code (Opus 4.6) 39.5% to 65.3%, OpenAI Agents SDK (GPT-5.2) 38.5% to 61.3%.
  - Phylo argues that binary final-answer grading "throws away most of the ... evaluation signal". Its BiomniBench-DataAnalysis scores the process instead: data handling, method selection, statistical rigour, source reliability and the reasoning chain. In a 15-task preview, senior pharma scientists scored 68.5 and junior scientists 48.5.

  — [Phylo blog, Feb 11 2026](https://phylo.bio/blog/evaluating-ai-agents-in-biology)
- **BenchGuard (Tu, ... Kexin Huang, Mostafavi; arXiv 2604.24955, COLM 2026).** The paper argues that many apparent agent failures are benchmark flaws: broken specifications, implicit assumptions, and rigid evaluation scripts that reject valid alternative approaches. An LLM cross-verifier found 12 author-confirmed issues in ScienceAgentBench, including fatal errors that made tasks unsolvable. On BixBench Verified-50 it matched 83.3% of expert-identified issues and found defects that human review had missed. A full audit of 50 bioinformatics tasks cost under USD 15. The 17 expert-revised Verified-50 questions break down into 24 atomic issues, 21 of them "instruction incomplete". — [arXiv 2604.24955](https://arxiv.org/abs/2604.24955); [HTML](https://arxiv.org/html/2604.24955v1)
- **Bioinfoysis technical report (arXiv 2609.03871, 2026).** It reviewed 205 BixBench tasks and concluded the benchmark "cannot be cleanly divided into only 'correct' and 'incorrect' questions". Some answers depend on interpretation or on admissible ranges. It traced disagreements to underspecified requirements and to mismatches between the question text and the reference notebook. — [arXiv 2609.03871](https://arxiv.org/pdf/2609.03871) (via search snippet)
- **LAB-Bench (Laurent et al., FutureHouse, arXiv 2407.10362, 2024).** Over 2,400 MCQs across literature (LitQA2, SuppQA), figures, tables, databases, protocols, sequences and cloning scenarios. An "insufficient information" option lets the benchmark report precision and coverage separately. It tests practical research skills but not end-to-end analysis of raw data. — [arXiv 2407.10362](https://arxiv.org/abs/2407.10362) [details not re-fetched beyond search listing]
- **BioDiscoveryAgent (Roohani et al., arXiv 2405.17631, ICLR 2025).** The agent designs iterative CRISPR-screen perturbation rounds. With Claude 3.5 Sonnet it improved the prediction of relevant perturbations by an average of 21% across six datasets, and by 46% on the harder non-essential-gene task. Ground truth is hits from published screens, so it is exposed to leakage. The authors included "one dataset that is unpublished, ensuring it is not part of the language model's training data". The headline numbers changed across versions (v1: 18% more hits; workshop: 23% across five datasets). — [ICLR 2025 proceedings](https://proceedings.iclr.cc/paper_files/paper/2025/hash/4252dc94531833029000f85dc5fac792-Abstract-Conference.html); [arXiv](https://arxiv.org/abs/2405.17631v1)
- **Biomni (Huang et al., bioRxiv 10.1101/2025.05.30.656746, 2025) and Biomni-Eval1.** Eval1 has 433 instances across 10 tasks, including GWAS causal gene, GWAS variant prioritization, screen gene retrieval, a LAB-Bench SeqQA subset, rare disease diagnosis, CRISPR delivery and patient gene detection. Scoring is binary exact match: case-insensitive gene symbols or letters, exact variant IDs, and JSON with an OMIM ID. It is a reasoning and retrieval benchmark, not a raw-data analysis benchmark. — [HF dataset card](https://huggingface.co/datasets/biomni/Eval1); [Biomni bioRxiv](https://www.biorxiv.org/content/10.1101/2025.05.30.656746.full.pdf)
  - A third-party paper reports 76.07 average on Eval1 with Claude-4.5-Sonnet, against Biomni-R0-32B as the prior best. This is self-reported. — [S1-NexusAgent, arXiv 2602.01550](https://arxiv.org/pdf/2602.01550)
- **BioCoder (Tang et al., arXiv 2308.16458; Bioinformatics 2024).** Bioinformatics code generation from functions in bioinformatics GitHub repositories plus Rosalind problems, with test-based checking. It measures coding, not analytic judgement. — [arXiv 2308.16458](https://arxiv.org/abs/2308.16458) [not re-fetched]
- **BioDSA-1K (Wang, Danek, Sun; arXiv 2505.16100, 2025).** About 1,029 hypothesis-validation tasks with 1,177 analysis plans, from over 300 published studies, using structured data tables (cBioPortal per one source). It scores hypothesis-decision accuracy, the match between evidence and conclusion, the soundness of reasoning, and whether the code executes. It deliberately includes **non-verifiable** hypotheses, where the data cannot support or refute the claim, to test whether agents abstain. — [arXiv 2505.16100](https://arxiv.org/abs/2505.16100v1); [project page](https://ryanwangzf.github.io/projects/biodsa)
- **BioAgent Bench (Fa et al., arXiv 2601.21800, ICML 2026).** Hand-curated end-to-end tasks (RNA-seq, variant calling, metagenomics) with concrete output artifacts. An LLM grader scores pipeline progress and outcome validity. Controlled perturbations include **corrupted inputs, decoy files and prompt bloat**. Finding: agents produce the final artifacts reliably, but the perturbations expose step-level reasoning failures. The paper explicitly motivates "cost-effective yet reliable local agents" for sensitive data and evaluates open-weight models. — [arXiv 2601.21800](https://arxiv.org/abs/2601.21800)
- **scBench (LatchBio; Workman et al., arXiv 2602.09063, Feb 2026).** 394 verifiable scRNA-seq problems across 6 platforms and 7 categories. Each item has a data snapshot (.h5ad), a prompt and a deterministic grader.
  - Design rule: "specify what, not how". Scientific tasks leave method and parameters open. Procedural tasks name the method (e.g. scran pooling).
  - Grader families: NumericTolerance, with tolerances "calibrated by running multiple valid methods"; MultipleChoice; MarkerGenePrecisionRecall (recall ≥0.50, precision ≥0.60); LabelSetJaccard (≥0.90); DistributionComparison (±3 pp).
  - Anti-shortcut measures: precomputed embeddings and cached labels were removed, distractors are plausible, and each item was checked for answerability without computation. The full suite is withheld; 30 items are public.
  - Three runs per item with t-based 95% CIs and no seed control.
  - Results: Claude Opus 4.6 52.8% [48.3-57.2], GPT-5.2 45.2%, Gemini 2.5 Pro 29.2%. Normalization was easiest (70.4% cross-model mean), differential expression hardest (27.0%), and platform mattered (CSGenetics 59.1% vs MissionBio 26.4%).

  — [arXiv 2602.09063](https://arxiv.org/html/2602.09063v1)
- **SpatialBench (LatchBio; arXiv 2512.21907, Dec 2025/Jan 2026).** 146 verifiable problems over 5 spatial technologies and 7 categories. Each problem gives "a snapshot of experimental data immediately prior to an analysis step" and "a deterministic grader that evaluates recovery of a key biological result". Base-model accuracy was 20-38%. "Harness design has a large empirical effect on performance." — [arXiv 2512.21907v2](https://arxiv.org/abs/2512.21907v2). The GitHub repo describes 98 withheld evaluations and 7 public ones, a count that conflicts with the paper's 146. — [github latchbio/spatialbench](https://github.com/latchbio/spatialbench)
- **SpatialBench-Long (Diks, Muralidharan, Proctor, Workman; arXiv 2605.28065, May 2026).** 24 evaluations in which agents must recover biological claims from raw or near-raw data "without prescribed methods". Data span CosMx, Visium, Xenium, MERFISH, Slide-seq, scRNA-seq, histology and lineage recording. Claims are "hardened through reproduction, independent scientist review, and trajectory inspection". Final answers are graded deterministically against controlled vocabularies. Companion rubrics score progress through analysis "chokepoints". The best three model-harness pairs each solved 8 of 72 runs (11.1%). — [arXiv 2605.28065](https://arxiv.org/abs/2605.28065)
- **sc-HeurekaBench (Panigrahi, Videnović, Brbić; arXiv 2601.01678, ICLR 2026).** Open-ended research questions tied to published single-cell studies and their code. A semi-automated multi-LLM pipeline extracts insights and candidate workflows, which are verified against the reported findings. Adding a critic module reduced ill-formed responses from **open-source-LLM agents by up to 22%**, narrowing the gap with closed models. — [arXiv 2601.01678](https://www.arxiv.org/abs/2601.01678)
- **Benchmarking LLM-based agents for single-cell omics (Liu et al., arXiv 2508.13201, 2025).** A unified platform covering ReAct, LangGraph and AutoGen. It has 50 real-world tasks and 18 metrics spanning program synthesis, collaboration, execution efficiency, knowledge integration and completion quality. Multi-agent role division improved efficiency, and code generation, long context and knowledge retrieval remained the main failure points. — [arXiv 2508.13201](https://arxiv.org/abs/2508.13201v2)
- **Cell-annotation agents.** All are evaluated mainly by agreement with author or manual labels:
  - CellTypeAgent (arXiv 2505.08844, 2025): LLM proposals checked against CELLxGENE, on 9 datasets with 303 cell types from 36 tissues, accuracy against the original studies' annotations.
  - scAgent (arXiv 2504.04698): 160 cell types, 35 tissues, plus novel-type discovery.
  - CellAgent (arXiv 2407.09811): multi-agent end-to-end scRNA analysis.
  - CellMaster (arXiv 2602.13346): 9 datasets, 8 tissues.

  — [CellTypeAgent](https://arxiv.org/abs/2505.08844); [scAgent](https://arxiv.org/html/2504.04698v1); [CellAgent](https://www.arxiv.org/pdf/2407.09811); [CellMaster](https://arxiv.org/pdf/2602.13346)
- **SpatialAgent (bioRxiv 10.1101/2025.04.03.646459, 2025).** The authors report it matching or beating computational baselines and experts across brain, heart, tonsil, colon and prostate datasets. This is the authors' own evaluation, not an independent benchmark. — [bioRxiv](https://www.biorxiv.org/content/10.1101/2025.04.03.646459.full.pdf)
- **BioXArena (Li et al., arXiv 2605.15766, NeurIPS 2026 D&B submission).** 76 biomedical ML tasks with hidden labels and graders locked on Codabench, comparing 18 harness-backbone configurations. 83.2% of the 143 failures were missing submissions or timeouts. "Many comparisons rest on single runs." A **source-identity masking ablation**, which removed database names, URLs and sample IDs from 10 tasks over 3 runs, did not lower scores (66.47 masked vs 65.62 unmasked). — [alphaxiv 2605.15766](https://www.alphaxiv.org/abs/2605.15766.md)
- **Kosmos (Edison Scientific, arXiv 2511.02824, Nov 2025).** Independent scientists judged 102 statements from three reports, and 79.4% were "Supported". By statement type: data-analysis statements 85.5%, literature 82.1%, **interpretation 57.9%**. — [arXiv 2511.02824](https://arxiv.org/abs/2511.02824) (figures via search snippet of the HTML)
- **AI co-scientist (Gottweis et al., arXiv 2502.18864).** v2 (June 2026) is retitled "Accelerating scientific discovery with Co-Scientist". Its abstract reports "automated evaluations" showing that test-time compute improves hypothesis quality, plus in-vitro validation of AML drug-repurposing candidates. The system generates hypotheses; it does not analyse experimental data. Its evaluation therefore does not test analysis judgement. — [arXiv 2502.18864](https://arxiv.org/abs/2502.18864)
- **FEV review (Pham & Hy, arXiv 2607.27556, Jul 2026).** Maps 109 agentic systems and 28 benchmark resources across 128 publications. It argues for judging "workflow correctness rather than final-answer correctness alone", along three axes: Function (operations performed), Evidence (traceable support) and Validation (use-case checks). Conclusion: planning and tool use have outpaced replayability, provenance, external validation and prospective testing. — [arXiv 2607.27556](https://arxiv.org/abs/2607.27556)

**General data-science, discovery and reproducibility agent benchmarks**

- **DSBench (Jing et al., arXiv 2409.07703, ICLR 2025).** 466 data-analysis tasks (ModelOff) and 74 data-modelling tasks (Kaggle). The best agent scored 34.12% on analysis and 34.74% on the "Relative Performance Gap" metric for modelling. — [arXiv 2409.07703](https://arxiv.org/html/2409.07703v1)
- **DiscoveryBench (Majumder et al., AI2, arXiv 2407.01725, ICLR 2025).** 264 tasks (a goal plus datasets) hand-extracted from more than 20 papers in 6 domains, plus 903 synthetic tasks. Hypotheses are structured as context, variables and relationship, and a model-based evaluator scores them against that structure. The best framework scored 25%. — [arXiv 2407.01725](https://arxiv.org/abs/2407.01725); [ICLR PDF](https://proceedings.iclr.cc/paper_files/paper/2025/file/0d70af566e69f1dfb687791ecf955e28-Paper-Conference.pdf); evaluator detail in [AstaBench, arXiv 2510.21652](https://arxiv.org/pdf/2510.21652)
- **ScienceAgentBench (Chen et al., arXiv 2410.05080, ICLR 2025).** 102 tasks from 44 peer-reviewed publications in 4 disciplines, validated by 9 subject experts. The output is a self-contained Python program. The paper names two contamination-mitigation strategies. Each task gets 3 attempts. The best agent solved 32.4% (34.3% with expert knowledge), and o1-preview reached 42.2% at more than 10 times the cost. — [arXiv 2410.05080](https://arxiv.org/abs/2410.05080). BenchGuard later found 12 issues, some of which made tasks unsolvable. — [arXiv 2604.24955](https://arxiv.org/abs/2604.24955)
- **BLADE (Gu, Althoff et al., arXiv 2408.09667, EMNLP Findings 2024).** The benchmark closest to "method choice". It has 12 datasets and research questions, with 536 ground-truth analysis decisions and 188 MCQs. The decisions come from **multiple analysts independently analysing each question**, plus negative examples of "unjustifiable" decisions. Agents that can interact with the data showed better but still non-optimal diversity of decisions and were "often limited to basic analyses". — [arXiv 2408.09667](https://arxiv.org/abs/2408.09667); [ACL Anthology](https://aclanthology.org/2024.findings-emnlp.815/)
- **CORE-Bench (Siegel, Kapoor, Nadgir, Stroebl, Narayanan; arXiv 2409.11363, 2024).** 270 tasks from 90 papers in computer science, social science and medicine, at three difficulty levels. Agents reproduce results from the authors' own code and data. The best agent scored 21% on the hardest level at release. — [arXiv 2409.11363](https://arxiv.org/abs/2409.11363)
  - On Dec 3 2025, HAL declared CORE-Bench Hard "solved". Opus 4.5 in Claude Code scored **77.8% auto-graded and 95.5% after manual validation**, because the auto-grader marked valid alternative solution routes as wrong. HAL's own CORE-Agent scaffold scored about 42%. — [HAL CORE-Bench Hard](https://hal.cs.princeton.edu/corebench_hard); [HAL insights](https://hal.cs.princeton.edu/insights)
- **PaperBench (Starace et al., OpenAI, arXiv 2504.01848, 2025).**
  - Task: replicate 20 ICML 2024 Spotlight and Oral papers from scratch. Agents get the paper and an addendum but not the rubric, and the authors' code and other replications are blacklisted.
  - Rubric: hierarchical rubrics co-developed with the paper authors, with 8,316 leaf requirements of three types (Code Development, Execution, Result Match).
  - Judge: an o3-mini SimpleJudge scores F1 0.83 against a human-graded JudgeEval set and costs about $66 per paper.
  - Results: best model 21.0% (Claude 3.5 Sonnet). Human ML PhDs reached 41.4% after 48 h on a 3-paper subset, against 26.6% for o1.

  — [arXiv 2504.01848](https://arxiv.org/html/2504.01848v3)
- **SciReplicate-Bench (Xiang et al., arXiv 2504.00255, COLM 2025).** 100 tasks from 36 NLP papers published in 2024, a window chosen "to minimize the risk of data leakage". Agents implement an algorithm from its LaTeX description. The best execution accuracy was 0.39 (Claude-Sonnet-3.7), and missing or inconsistent algorithm descriptions were the main barrier. — [arXiv 2504.00255](https://arxiv.org/abs/2504.00255v1); [project page](https://xyzcs.github.io/scireplicate.github.io)
- **Agentic Benchmark Checklist, ABC (Zhu, Jin, Kang et al., arXiv 2507.02825, NeurIPS 2025 D&B).** A rigorous agentic eval needs **task validity** (a task is solvable if and only if the agent has the capability) and **outcome validity** (the check really indicates success). Of 10 popular benchmarks, 7 had outcome-validity flaws, 7 had task-validity flaws and all had reporting gaps, which can misstate performance by up to 100% in relative terms. Examples: SWE-bench-Verified accepts incorrect patches, and a trivial agent passes 38% of τ-bench airline tasks. — [arXiv 2507.02825](https://arxiv.org/abs/2507.02825)

Summary table (all entries drawn from the findings above):

| Benchmark (year) | Unit of work | Scoring | Is the method named? | Main documented weakness |
|---|---|---|---|---|
| LAB-Bench (2024) | MCQ | accuracy, precision/coverage | n/a | no raw-data analysis |
| BixBench (2025) | notebook analysis of a capsule, then short answer | LLM judge, binary | often implicit; underspecified | wrong or ambiguous ground truth (Verified-50, BenchGuard) |
| Biomni-Eval1 (2025) | retrieval/reasoning item | exact match | n/a | not data analysis |
| scBench (2026) | one workflow step on an .h5ad snapshot | deterministic, tolerance calibrated across valid methods | no for "scientific", yes for "procedural" items | single step; 3 runs |
| SpatialBench (2025-26) | one step on a snapshot | deterministic | mostly not | harness effects dominate |
| SpatialBench-Long (2026) | raw data to claim | deterministic answer plus chokepoint rubric | no | 24 items; low power |
| BioAgent Bench (2026) | end-to-end pipeline | LLM grader plus perturbations | yes (pipelines) | LLM grading |
| BLADE (2024) | analysis decisions | match to many-analyst decision set | no | non-bio datasets |
| CORE-Bench (2024) | rerun authors' code | answer match | yes (code given) | auto-grader false negatives (77.8% vs 95.5%) |
| PaperBench (2025) | replicate a paper | rubric tree, LLM judge F1 0.83 | yes (paper) | judge cost and error |

### Inferences
- BenchAnalyst's current "reproduce the published value with the named method" tasks are what scBench calls *procedural* items, and CORE-Bench shows that such tasks saturate. Once the method is given, every competent system converges, which is why all systems match. Separating systems requires *scientific* items, where the question specifies the target quantity and the agent has to choose method, unit and QC.
- LatchBio's pattern of snapshot, prompt, and deterministic grader with tolerance calibrated across multiple valid methods transfers directly to wet-lab assays. For example, an ELISA concentration task can accept the 4PL/5PL range, and a qPCR fold change can accept ΔΔCt and efficiency-corrected (Pfaffl) estimates within a band. Answers outside every defensible method's band fail.
- The Verified-50 and BenchGuard findings imply a budget line: before running any round, audit each task, with an LLM cross-check plus a second analyst, for underspecification and ground-truth errors. Otherwise "agent failure" is partly benchmark noise. On BixBench, accuracy for the same agents rose by about 25-37 points after cleanup.
- Local open-weight agents gain specifically from critic and verification modules (up to 22% fewer ill-formed responses in sc-HeurekaBench). BenchAnalyst's harness design is a legitimate variable to report, as SpatialBench says.

### Gaps
- No found benchmark targets wet-lab assay analysis by agents (qPCR, ELISA, western blot, plate reader, multiplex immunoassay, gels, calcium imaging). The closest coverage is BixBench's mixed omics, BioAgent Bench's pipelines, and a mention of a flow-cytometry-capable agent ("Finch") in search results that I did not verify. This gap is an opportunity for BenchAnalyst.
- BixBench capsule and question counts conflict across versions and secondary sources (53/296 vs 61/205). The ScienceAgentBench contamination strategies and per-task method specification were not read in full.
- Phylo's BixBench-Verified-50 and BiomniBench numbers are self-reported by a vendor and cover small samples (50 and 15 tasks).
- I did not verify specific scAgent or CellAgent metrics, or the full Biomni paper's evaluation suite beyond Eval1.

---

## 2. How benchmarks handle answer leakage, open-ended grading, single numbers vs multi-step outputs, LLM-as-judge reliability, and method choice

### Takeaway
Leakage is handled by withholding test sets, using unpublished or post-cutoff data, removing cached intermediate results, and checking whether items can be answered without computation. Masking identifiers alone appears to do little. Open-endedness is handled best by decomposing the task into deterministically checkable claims with calibrated tolerances, plus rubric or trajectory scores for process. LLM judges reach roughly F1 0.8 against humans and produce systematic false negatives on valid alternative routes. Method choice is rarely tested on purpose. Only BLADE, scBench's "scientific" tasks and SpatialBench-Long are designed around it.

### Cited Findings

**Leakage and contamination**
- scBench removes precomputed embeddings and cached labels, makes distractors biologically plausible, and checks whether each item "could be answered without computation". It withholds the full 394-item suite "to prevent training contamination" and publishes only 30 items. — [scBench](https://arxiv.org/html/2602.09063v1)
- LiveCodeBench tags each problem with its release date and scores models only on problems released after their training cutoff. DeepSeek's performance dropped sharply on LeetCode problems released after Aug 2023, and GPT-4o and Codestral showed the same pattern after their own cutoffs, which is evidence of contamination on older items. — [arXiv 2403.07974](https://arxiv.org/abs/2403.07974); [project](https://livecodebench.github.io)
- SciReplicate-Bench restricted itself to 2024 papers to minimize leakage. — [arXiv 2504.00255](https://arxiv.org/abs/2504.00255v1). BioDiscoveryAgent added an unpublished dataset for the same reason. — [arXiv 2405.17631](https://arxiv.org/html/2405.17631v3). The Gould et al. many-analysts study used two unpublished datasets. — [BMC Biology 2025](https://doi.org/10.1186/s12915-024-02101-x)
- BixBench's "pure recall" baseline, where the model answers without running the notebook, was used to test whether answers come from memory. With refusal disallowed, MCQ scores rose above random, which the authors attribute partly to recall. — [BixBench v3](https://arxiv.org/html/2503.00096v3)
- BioXArena's source-identity masking (removing dataset names, URLs and sample IDs) did not change scores (66.47 vs 65.62). The authors concede that public data "cannot be guaranteed absent from LLM pretraining". — [BioXArena](https://www.alphaxiv.org/abs/2605.15766.md)

**Open-ended answers and single numbers vs multi-step outputs**
- scBench and SpatialBench reduce open analyses to deterministic checks: numeric tolerance, marker-gene precision and recall, label-set Jaccard, and distribution comparison. scBench lists as a limitation that "deterministic graders reduce scientific judgment to automatically checkable pieces" and that each item covers a single workflow step. — [scBench](https://arxiv.org/html/2602.09063v1); [SpatialBench](https://arxiv.org/abs/2512.21907v2)
- SpatialBench-Long pairs deterministic final answers, graded against controlled vocabularies, with chokepoint rubrics, so a run that fails the final answer still yields diagnostic signal. — [arXiv 2605.28065](https://arxiv.org/abs/2605.28065)
- PaperBench's rubric tree gives partial credit across 8,316 leaves. — [PaperBench](https://arxiv.org/html/2504.01848v3)
- DiscoveryBench structures hypotheses as context, variables and relationship so that a model-based evaluator can compare them semantically. — [AstaBench appendix](https://arxiv.org/pdf/2510.21652)
- Kosmos was graded at the statement level, with each statement marked Supported or not by independent scientists. Accuracy differed sharply by statement type: 85.5% for data analysis against 57.9% for interpretation. — [Kosmos](https://arxiv.org/abs/2511.02824)

**LLM-as-judge reliability**
- PaperBench's o3-mini judge reached F1 0.83 on a human-labelled JudgeEval set. — [PaperBench](https://arxiv.org/html/2504.01848v3)
- In MT-Bench, strong LLM judges agreed with human preferences more than 80% of the time, about the human-human agreement level, but showed position, verbosity and self-enhancement biases. — [Zheng et al. 2023, arXiv 2306.05685](https://arxiv.org/abs/2306.05685) [not re-fetched]
- "Judging the Judges" found that even top judge models can diverge from human scores, and recommends chance-corrected agreement such as Cohen's κ over raw percent agreement. — [Thakur et al. 2024, arXiv 2406.12624](https://arxiv.org/abs/2406.12624) [not re-fetched]
- A concrete example of grader false negatives: on CORE-Bench Hard, the same Claude Code runs scored 77.8% under automatic grading and 95.5% under manual validation. — [HAL](https://hal.cs.princeton.edu/corebench_hard)
- BixBench's open-answer judge is a single LLM call comparing the answer with ground truth. — [BixBench](https://arxiv.org/html/2503.00096v3)
- "Agent-as-a-Judge" proposes agentic judges that inspect the intermediate artifacts of a run, not only its final output. — [Zhuge et al. 2024, arXiv 2410.10934](https://arxiv.org/abs/2410.10934) [not re-fetched]

**Method choice**
- scBench states its rule as "specify what, not how". Scientific tasks leave method and parameters to the agent, and procedural tasks name the method. — [scBench](https://arxiv.org/html/2602.09063v1)
- SpatialBench-Long tasks come "without prescribed methods". — [arXiv 2605.28065](https://arxiv.org/abs/2605.28065)
- BLADE grades decisions against a set of justifiable alternatives from multiple analysts and includes unjustifiable decisions as negatives. — [BLADE](https://arxiv.org/abs/2408.09667)
- In BixBench, unspecified method choices (GSEA vs ORA, whether "benign" includes Likely Benign) were a major source of flawed items. That is the cost of leaving the method open without a tolerance set. — [Phylo](https://phylo.bio/blog/evaluating-ai-agents-in-biology)
- CORE-Bench, PaperBench and SciReplicate name the method by construction: the authors' code, the paper, or the algorithm description. — [CORE-Bench](https://arxiv.org/abs/2409.11363); [PaperBench](https://arxiv.org/html/2504.01848v3); [SciReplicate](https://arxiv.org/abs/2504.00255v1)

### Inferences
- For BenchAnalyst, the clean recipe is as follows. The question states the scientific target, such as "Does compound X reduce IL-6 secretion relative to vehicle, and by how much?". The answer key is a *set* of defensible results, made by running every defensible method and taking the envelope plus tolerance. The grader then checks three things: the numeric answer is inside the envelope, the categorical conclusion matches, and process chokepoints are passed (e.g. noticing a failed standard curve). This avoids both the procedural ceiling and the BixBench ambiguity failure.
- Use LLM judges only for process rubrics, never for the primary numeric outcome. Calibrate the judge on a human-labelled subset, report κ or F1, and re-grade disagreements manually. The CORE-Bench gap shows that rigid graders can understate the strongest system by about 18 points.
- Masking identifiers is not enough protection for "reproduce the published value" tasks, because the published value itself may be memorized. Use a no-data baseline (the agent answers without opening the files), as BixBench does, to measure recall directly.

### Gaps
- No found study measures LLM-judge agreement with human graders specifically on wet-lab analysis outputs.
- I did not find a published contamination audit of the bio benchmarks themselves, such as a post-cutoff vs pre-cutoff split on BixBench.

---

## 3. "Many analysts, one dataset": how analyst choices change conclusions and how variability is quantified

### Takeaway
Across psychology, neuroimaging, sociology, ecology and proteomics, independent expert teams given the same data and question routinely reach different effect sizes, and sometimes opposite significance. Coded analytic decisions explain only part of the spread. In wet-lab and omics settings (proteomics test samples, flow-cytometry gating, multi-centre drug response), most of the variability traces to analysis steps such as gating, database search and normalization, and centralizing or standardizing the analysis shrinks it. The spread itself is the natural tolerance band for grading agents.

### Cited Findings
- **Silberzahn et al. 2018, AMPPS (doi 10.1177/2515245917747646).** 29 teams with 61 analysts asked whether referees give more red cards to dark-skinned players. Odds ratios ranged from 0.89 to 2.93 (median 1.31). 20 teams found a significant positive effect, 9 found no significant effect, and none found a significant negative one. — [Nottingham ePrints](https://eprints.nottingham.ac.uk/48166); [DOI](https://doi.org/10.1177/2515245917747646)
- **Botvinik-Nezer et al. 2020, Nature 582:84 (doi 10.1038/s41586-020-2314-9), NARPS.** 70 teams, one fMRI dataset (n=108), nine ex-ante hypotheses. "No two teams chose identical workflows." For five hypotheses, between 21.4% and 37.1% of teams reported a significant result. On average 20% of teams disagreed with the majority (50% is maximal divergence). Variation was related to analysis methodology, and meta-analysis across teams gave consensus activations. — [Springer](https://link.springer.com/article/10.1038/s41586-020-2314-9); [PubMed](https://pubmed.ncbi.nlm.nih.gov/32483374/)
- **Breznau et al. 2022, PNAS (doi 10.1073/pnas.2203150119).** 73 teams (161 researchers) used identical survey data to test whether immigration reduces support for social policy. Results ranged "from large negative to large positive effects", and teams' design choices "explain very little of this variation", leaving "a hidden universe of uncertainty". — [summary page quoting abstract](https://comdig.cssociety.org/2022/11/01/observing-many-researchers-using-the-same-data-and-hypothesis-reveals-a-hidden-universe-of-uncertainty/); [White Rose PDF](https://eprints.whiterose.ac.uk/192743/1/pnas.2203150119.pdf)
- **Gould et al. 2025, BMC Biology 23:35 (doi 10.1186/s12915-024-02101-x), a registered report.** 174 teams (246 analysts) analysed two *unpublished* ecology datasets (blue tit growth vs sibling number; Eucalyptus seedling recruitment vs grass cover). They produced 141 and 85 usable effects. Heterogeneity was substantial. For Eucalyptus the mean effect was near zero, with some significant effects in opposite directions. — [Montana State repository](https://scholarworks.montana.edu/items/e21c8c50-6a87-45f9-86dc-bda9c0a4bfbf/full); [DOI](https://doi.org/10.1186/s12915-024-02101-x)
- **HUPO test sample (Bell et al. 2009, Nat Methods 6:423, doi 10.1038/nmeth.1333), proteomics.** 20 equimolar recombinant proteins were sent to 27 labs. Only 7 reported all 20 proteins correctly, and only 1 reported all the 1,250 Da tryptic peptides. Centralized reanalysis of the raw data showed that all 20 proteins had been detected in all 27 labs. Errors came from false negatives, contamination, and **database matching and curation**, i.e. analysis, not acquisition. — [PMC2785450](https://pmc.ncbi.nlm.nih.gov/articles/PMC2785450); [DOI](https://www.doi.org/10.1038/NMETH.1333)
- **ABRF iPRG 2015 (Choi et al. 2017, J Proteome Res 16:945, doi 10.1021/acs.jproteome.6b00881).** Volunteers analysed the same label-free LC-MS/MS data: six proteins in four spike-in mixes in yeast lysate, in triplicate. Each used methods of their choice to call differential abundance and fold changes. Multiple strategies, such as spectral counts vs intensities and different software, could be accurate, and performance "was primarily determined by the analysts' expertise". — [UTHSCSA record](https://scholars.uthscsa.edu/en/publications/abrf-proteome-informatics-research-group-iprg-2015-study-detectio/); [data](https://www.github.com/pwilmart/ABRF_iPRG_2015_SpC)
- **Flow cytometry, HIPC (Finak et al. 2016, Sci Rep 6:20686, doi 10.1038/srep20686).** Across nine labs, cross-site variability was lower with central analysis than with site-specific analysis. "Most of the variation observed was attributed to gating" even though experts did the gating. Automated gating matched central manual gating with little bias. — [Sci Rep](https://link.springer.com/article/10.1038/srep20686)
  - An earlier 15-institution intracellular-cytokine-staining study cited in that literature reported mean inter-lab CVs of 17-44% with shared samples and reagents. — [search summary of HIPC-related literature](https://link.springer.com/article/10.1038/srep20686) (secondary; see Gaps)
- **Multi-centre drug response (Niepel et al. 2019, Cell Systems 9:35, doi 10.1016/j.cels.2019.06.005).** Five LINCS centres received identical cells, media and drug aliquots, and their initial "replicate" experiments still showed **up to 200-fold variation** in sensitivity measurements. The hardest factors to control were biologically context-dependent. They used growth-rate inhibition (GR) metrics to correct confounders, and the data and notebooks are public. — [PMC6700527](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC6700527/); [LINCS](https://lincs.hms.harvard.edu/niepel-etal-2019)
- **Pharmacogenomics.** CCLE and CGP drug-response measurements were inconsistent between the two large studies. — [Haibe-Kains et al. 2013, Nature 504:389, doi 10.1038/nature12831](https://doi.org/10.1038/nature12831) [not re-fetched]
- **scRNA-seq.**
  - One perspective holds that "two researchers given the same dataset will arrive at different conclusions, often substantially different", and that clustering is a major source of irreproducibility. — [Gibson, PMC9122178](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC9122178/)
  - Seurat and Scanpy run on the same data differ about as much as sequencing under 5% of the reads or analysing under 20% of the cells. Package versions also change results. — [Rich et al. 2024, bioRxiv 10.1101/2024.04.04.588111](https://www.biorxiv.org/content/10.1101/2024.04.04.588111.full.pdf); [PMC11014608](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11014608/)
- **Single-cell proteomics.** Vanderaa and Gatto report "a profound lack of consensus" on how to analyse such data. — [arXiv 2210.01020](https://arxiv.org/pdf/2210.01020)
- **Method-induced variability in omics DE.** 14 microbiome differential-abundance methods applied to 38 datasets gave drastically different sets of significant features. — [Nearing et al. 2022, Nat Commun, doi 10.1038/s41467-022-28034-z](https://doi.org/10.1038/s41467-022-28034-z) [not re-fetched]
- **BLADE** turns many-analyst decision sets into an agent benchmark: 536 decisions from multiple independent analysts, plus unjustifiable negatives. — [BLADE](https://arxiv.org/abs/2408.09667)

**How variability is quantified in these studies:**
- the range and median of effect sizes (Silberzahn);
- the proportion of teams reporting significance, and disagreement with the majority against a 50% maximum (NARPS);
- meta-analytic heterogeneity across team estimates (Gould, Breznau);
- inter-lab CV, with central vs local analysis as a within-study contrast (HIPC);
- fold-variation in a summary metric (Niepel);
- recovery after centralized reanalysis (HUPO).

— sources as above.

### Inferences
- For BenchAnalyst, each judgement task's answer key should be a many-analyst envelope. Have three to five human analysts, or a set of scripted defensible pipelines, analyse the dataset independently. Take the spread of their estimates as the tolerance band, and mark decisions outside any analyst's justified set as errors, as BLADE does.
- Wet-lab evidence (HUPO, HIPC, iPRG) says gating, search and normalization steps dominate variability. These are the steps where an agent's choice should be scored.
- A system that matches a published value under a named method has shown reproduction, not judgement. Many-analyst studies show that the *published* value is one draw from a distribution of defensible results.

### Gaps
- I found no true many-analysts study, with independent teams on one dataset, for western blot, ELISA, qPCR, plate reader, calcium imaging or bulk RNA-seq. The closest are the proteomics test samples, HIPC flow gating, and scRNA pipeline comparisons.
- The ">95% of variance unexplained" figure often quoted for Breznau 2022 could not be confirmed from the abstract text retrieved. Only "explain very little" was confirmed.
- The 110-lab ICS gating panel and the 17-44% CV figure came from a search summary. The primary source was not pinned down.

---

## 4. Designs that test judgement

Covers planted problems, held-out fresh data with a pre-registered analysis, "reproduce from raw data given only the question", adversarial or counterfactual data, expert-consensus grading with tolerance, and process-based grading.

### Takeaway
Every ingredient exists somewhere in the 2024-2026 literature: perturbations and decoys (BioAgent Bench), planted errors (FLAWS) and real errors (SPOT), non-verifiable hypotheses to test abstention (BioDSA-1K), raw data to claim without a named method (SpatialBench-Long, sc-HeurekaBench), many-analyst decision envelopes (BLADE), and process rubrics (PaperBench, SpatialBench-Long, BiomniBench, FEV). No one has combined them for wet-lab assays. Detection of planted problems is poor even in frontier models (SPOT: ≤21.1% recall), which makes planted-problem tasks a promising separator.

### Cited Findings
- **Planted or perturbed inputs.**
  - BioAgent Bench applies controlled perturbations (corrupted inputs, decoy files, prompt bloat) and finds that correct pipeline construction "does not guarantee reliable step-level reasoning". — [arXiv 2601.21800](https://arxiv.org/abs/2601.21800)
  - FLAWS programmatically edits papers to invalidate their central claims, giving 713 paper-error pairs for testing LLM error detection. — [arXiv 2511.21843](https://arxiv.org/pdf/2511.21843v1)
- **Real errors.** SPOT pairs 83 published papers with 91 errors serious enough to prompt errata or retraction. No model exceeded 21.1% recall or 6.1% precision. — [arXiv 2505.11855](https://arxiv.org/abs/2505.11855)
- **Abstention.**
  - BioDSA-1K includes hypotheses that the data cannot support or refute. — [arXiv 2505.16100](https://arxiv.org/abs/2505.16100v1)
  - LAB-Bench and BixBench offer an "insufficient information" option. In BixBench, models with that option scored near random because they opted out. — [BixBench v3](https://arxiv.org/html/2503.00096v3); [LAB-Bench](https://arxiv.org/abs/2407.10362)
- **Raw data to conclusion, given only the question.**
  - SpatialBench-Long: "recover biological claims from raw or near-raw data ... without prescribed methods". The best result was 11.1%. — [arXiv 2605.28065](https://arxiv.org/abs/2605.28065)
  - sc-HeurekaBench: open-ended questions tied to published findings. — [arXiv 2601.01678](https://www.arxiv.org/abs/2601.01678)
  - BixBench capsules are hypothesis plus data. — [BixBench](https://arxiv.org/html/2503.00096v3)
- **Counterfactual or synthetic worlds.**
  - DiscoveryBench adds 903 synthetic tasks for controlled tests. — [ICLR poster](https://iclr.cc/virtual/2025/poster/32050)
  - DiscoveryWorld builds novel simulated discovery environments so that knowledge cannot be recalled. — [Jansen et al. 2024, arXiv 2406.06769](https://arxiv.org/abs/2406.06769) [not re-fetched]
- **Expert consensus with tolerance.**
  - scBench calibrates numeric tolerances "by running multiple valid methods". — [scBench](https://arxiv.org/html/2602.09063v1)
  - BLADE uses the decision sets of multiple analysts. — [BLADE](https://arxiv.org/abs/2408.09667)
  - SpatialBench-Long hardens claims through reproduction and independent review. — [arXiv 2605.28065](https://arxiv.org/abs/2605.28065)
- **Process-based grading.**
  - PaperBench's rubric leaves cover Code Development, Execution and Result Match. — [PaperBench](https://arxiv.org/html/2504.01848v3)
  - SpatialBench-Long uses chokepoint rubrics. — [arXiv 2605.28065](https://arxiv.org/abs/2605.28065)
  - BiomniBench-DA scores data handling, method selection, statistical rigour, source reliability and the reasoning chain. — [Phylo](https://phylo.bio/blog/evaluating-ai-agents-in-biology)
  - FEV judges "workflow correctness rather than final-answer correctness alone". — [arXiv 2607.27556](https://arxiv.org/abs/2607.27556)
  - BioDSA-1K scores the match between evidence and conclusion and the soundness of reasoning. — [arXiv 2505.16100](https://arxiv.org/abs/2505.16100v1)
- **Experimental-unit (pseudoreplication) checks are a well-defined process criterion.**
  - Single-cell DE methods that treat cells as replicates produce false discoveries, and pseudobulk methods, which treat the biological replicate as the unit, perform better. — [Squair et al. 2021, Nat Commun, doi 10.1038/s41467-021-25960-2](https://doi.org/10.1038/s41467-021-25960-2) [not re-fetched]
  - Mixed models correct pseudoreplication bias. — [Zimmerman et al. 2021, Nat Commun, doi 10.1038/s41467-021-21038-1](https://doi.org/10.1038/s41467-021-21038-1) [not re-fetched]
  - For cell culture and animal work, the "N" must be the unit that is independently randomized to treatment. — [Lazic, Clarke-Williams & Munafò 2018, PLoS Biol, doi 10.1371/journal.pbio.2005282](https://doi.org/10.1371/journal.pbio.2005282) [not re-fetched]
  - Hierarchical data in neuroscience inflate Type-I error when nesting is ignored. — [Saravanan et al. 2020, PMC7906290](https://pmc.ncbi.nlm.nih.gov/articles/PMC7906290)
- **Held-out fresh data with pre-registered analysis.**
  - Gould et al. is a registered report on unpublished data. — [BMC Biology](https://doi.org/10.1186/s12915-024-02101-x)
  - NARPS pre-specified nine hypotheses. — [Nature](https://link.springer.com/article/10.1038/s41586-020-2314-9)
  - Hidden-label, locked-grader designs: BioXArena on Codabench, and scBench and SpatialBench withholding their suites. — [BioXArena](https://www.alphaxiv.org/abs/2605.15766.md); [scBench](https://arxiv.org/html/2602.09063v1)

### Inferences
These are proposed task families for BenchAnalyst. Each is a design suggestion drawn from the cited patterns and standard assay QA knowledge, not from a published benchmark.

- **Planted problems per assay.** Each task contains zero or one planted defect, and the grader checks both detection and correct handling (exclude, flag, re-fit, or refuse to conclude). Zero-defect controls are needed to measure false alarms.
  - flow: an uncompensated or mis-compensated channel; a doublet or dead-cell gate omitted; an FMO control missing;
  - ELISA and multiplex: samples above the top standard (hook or saturation); a standard-curve failure; high duplicate CV; low bead counts;
  - plate reader: edge-well evaporation; blank wells contaminated;
  - qPCR: amplification in the no-template control; primer efficiency outside the acceptable range; a reference gene that shifts with treatment; a second melt peak;
  - western blot: saturated bands; a loading control outside its linear range; a lane-swap;
  - imaging and IHC: out-of-focus fields; segmentation failure;
  - scRNA and bulk RNA-seq: a sample swap detectable from sex genes; batch fully confounded with condition; high-ambient-RNA samples;
  - proteomics: contaminants; missing-not-at-random values;
  - survival: immortal-time bias; inverted censoring codes;
  - calcium imaging: motion artifacts; photobleaching trends.
- **Experimental-unit tasks.** Data where wells or cells are nested in animals or donors. The correct answer requires aggregating to the independent unit, and the naive cell-level test gives a spuriously significant p.
- **Question-only reproduction.** Give raw data plus the paper's *question*, with the method withheld, and grade against a many-method envelope around the published value plus a chokepoint rubric.
- **Counterfactual twins.** The same dataset in two versions, one with the published effect and one with the effect removed or reversed by resampling or label permutation. A system that reports the published conclusion for both is recalling, not analysing.
- **Abstention items.** Data where the question is not answerable (no replicate, an underpowered design, a missing control). The correct output is "cannot conclude" with the reason.
- **Process rubric.** Score chokepoints only where there is a right or wrong action (controls inspected, QC thresholds applied, unit of analysis, multiple-testing correction), not stylistic choices.

### Gaps
- No published benchmark measures planted-defect detection on wet-lab assay data, so base rates for how often agents notice saturated bands, NTC amplification and similar defects are unknown.
- I found no validation of chokepoint rubrics against expert graders, such as inter-rater κ for SpatialBench-Long rubrics.

---

## 5. Reproducibility evidence on which analysis steps most often explain failures

### Takeaway
When analyses are rerun from shared data, failures cluster in unclear reporting of analytic procedures, missing or undocumented data-handling steps such as exclusions and normalization, software environment and dependency issues, and, for wet-lab replication, missing raw data and protocol detail. Large outright numerical errors are rarer. These are the same steps that "reproduce the value with the named method" tasks hide.

### Cited Findings
- **Reproducibility Project: Cancer Biology (Errington et al. 2021).**
  - "Challenges for assessing replicability in preclinical cancer biology", eLife 10:e67995: of 193 planned experiments from 53 papers, only 50 from 23 papers were completed (26%). The data needed to compute effect sizes were public for just 4 of 193 experiments and could not be obtained for 68% even after contacting authors. Authors were "not at all helpful (or did not respond)" for 32% of experiments. "None of the 193 experiments were described in sufficient detail in the original paper to enable us to design protocols". 820 techniques were involved. — [PMC8651289](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8651289/); [eLife 67995](https://elifesciences.org/articles/67995)
  - "Investigating the replicability of preclinical cancer biology", eLife 10:e71601: 158 effects (136 positive, 22 null). For positive effects, the replication median effect size was 85% smaller than the original. 40% of positive effects (39/97) and 80% of null effects (12/15) succeeded on three or more of five criteria, 46% overall (51/112). — [PMC8651293](https://pmc.ncbi.nlm.nih.gov/articles/PMC8651293/); [eLife 71601](https://elifesciences.org/articles/71601)
- **Hardwicke et al. 2018, R Soc Open Sci 5:180448 (doi 10.1098/rsos.180448).** Under the Cognition open-data policy, 35 articles had reusable data. Of 1,324 target values, 64 could not be reproduced within 10%. In 22 articles every value reproduced, though 11 of these needed author help. In 13 articles at least one value failed despite author help. — [PMC6124055](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC6124055/)
- **Hardwicke et al. 2021, R Soc Open Sci 8:201494 (doi 10.1098/rsos.201494).** 25 Psychological Science articles with open-data badges were checked. 16 (64%) initially had at least one major (>10%) discrepancy. Outcomes: reproducible without authors 9 (36%), with authors 6 (24%), not fully reproducible without a substantive author response 3 (12%), and not reproducible despite author help 7 (28%). Non-reproducibility was "primarily caused by unclear reporting of analytic procedures". — [PMC7890505](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC7890505/)
- **Trisovic et al. 2022, Sci Data (doi 10.1038/s41597-022-01143-6).** 2,109 Dataverse replication packages with 9,078 R files. 74% of R files failed on first execution and 56% still failed after automated code cleaning. — [PMC8861064](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8861064/); [arXiv 2103.12793](https://arxiv.org/abs/2103.12793v1)
- **Samuel & Mietchen 2024, GigaScience (doi 10.1093/gigascience/giad113).** 27,271 notebooks from 2,660 GitHub repositories linked to 3,467 biomedical articles. 22,578 were Python, and the 15,817 with declared dependencies were re-run. The large majority could not be executed automatically. In the 2022 preprint, 396 of 2,684 installable notebooks ran without error and 245 matched the original results. — [PMC10783158](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10783158/); [arXiv 2308.07333](https://arxiv.org/abs/2308.07333); [arXiv 2209.04308](https://arxiv.org/abs/2209.04308)
- **Jupyter at scale (Pimentel et al., MSR 2019; extended Empirical Software Engineering 2021).** 1.4M GitHub notebooks were studied. A follow-up reports that trying alternative cell orders raised the reproducibility rate from 4.90% to 15.04%. — [EMSE, doi 10.1007/s10664-021-09961-9](https://link.springer.com/10.1007/s10664-021-09961-9) (via search snippet)
- **Microarray era.** Of 18 published microarray analyses, only 2 could be reproduced in principle. — [Ioannidis et al. 2009, Nat Genet 41:149, doi 10.1038/ng.295](https://doi.org/10.1038/ng.295) [not re-fetched]
- **Agent-benchmark echoes.**
  - SciReplicate-Bench found missing or inconsistent algorithm descriptions to be the main barrier. — [arXiv 2504.00255](https://arxiv.org/abs/2504.00255v1)
  - BixBench errors included unstated sample exclusions and DESeq2 run on normalized data. — [Phylo](https://phylo.bio/blog/evaluating-ai-agents-in-biology)
- **Wet-lab analysis steps.** HUPO errors came from database matching and curation; HIPC variation came mostly from gating; and in the LINCS drug-response study the factors hardest to control were biological-context-dependent. — [Bell 2009](https://pmc.ncbi.nlm.nih.gov/articles/PMC2785450); [Finak 2016](https://link.springer.com/article/10.1038/srep20686); [Niepel 2019](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC6700527/)

### Inferences
- The highest-yield judgement steps to test are the ones reproductions most often fail on and papers most often under-report:
  - sample and outlier exclusion;
  - normalization choice and whether input is already normalized;
  - the unit of analysis;
  - gating and thresholding;
  - which control or reference is used;
  - handling of values outside the assay range.
- Because published values frequently fail to reproduce for reasons unrelated to the agent, "matches the published number" is a noisy target. Grade against a re-derived many-method envelope on the raw data, not against the paper's printed number alone.

### Gaps
- No study found quantifies reproducibility failure by analysis step for wet-lab assays specifically (e.g. what fraction of western blot or qPCR quantification discrepancies come from normalization vs exclusion). RPCB reports barriers but not a step-level breakdown of analytic causes.

---

## 6. Sourcing fresh, held-out raw data with ground truth for each assay class

### Takeaway
Use three tiers of data:
- **Post-cutoff public deposits**, filtered by public-release date relative to the agent model's training cutoff. They are realistic, but ground truth comes from the authors' analysis.
- **Designed ground-truth resources**: spike-ins, mixtures, simultaneous recordings, community challenges with hidden labels.
- **Synthetic data with known truth and planted defects.** This is the only option for most low-throughput wet-lab assays.

Withhold the suite and publish only a few examples, as scBench and SpatialBench do.

### Cited Findings
- **Date-stamped, post-cutoff evaluation works and detects contamination.** — [LiveCodeBench](https://arxiv.org/abs/2403.07974)
- **Post-cutoff paper windows and unpublished data are already used in agent benchmarks.** — [SciReplicate-Bench](https://arxiv.org/abs/2504.00255v1); [BioDiscoveryAgent](https://arxiv.org/html/2405.17631v3); [Gould et al.](https://doi.org/10.1186/s12915-024-02101-x)
- **Withholding test suites.** scBench publishes 30 of 394 items. — [scBench](https://arxiv.org/html/2602.09063v1). SpatialBench's repo exposes 7 examples and withholds the rest. — [github](https://github.com/latchbio/spatialbench). BioXArena hides labels behind Codabench. — [BioXArena](https://www.alphaxiv.org/abs/2605.15766.md)
- **Repositories with dated deposits:**
  - [CELLxGENE Discover](https://cellxgene.cziscience.com/) — single-cell; CellTypeAgent uses it for marker verification ([arXiv 2505.08844](https://arxiv.org/abs/2505.08844))
  - [FlowRepository](https://flowrepository.org/) and [ImmPort](https://www.immport.org/) — cytometry
  - [IDR](https://idr.openmicroscopy.org/) and [BioImage Archive](https://www.ebi.ac.uk/bioimage-archive/) — imaging
  - [PRIDE](https://www.ebi.ac.uk/pride/) — proteomics
  - [GEO](https://www.ncbi.nlm.nih.gov/geo/) — expression
  - [Zenodo](https://zenodo.org/) — general
  - [OpenNeuro](https://openneuro.org/) — NARPS data are hosted there ([NARPS](https://link.springer.com/article/10.1038/s41586-020-2314-9))
- **Community challenges and designed-truth resources by assay:**
  - **Flow and mass cytometry.** FlowCAP compared automated gating against manual expert gates. — [Aghaeepour et al. 2013, Nat Methods 10:228, doi 10.1038/nmeth.2365](https://doi.org/10.1038/nmeth.2365) [not re-fetched]. A clustering benchmark used manually gated ground truth. — [Weber & Robinson 2016, Cytometry A, doi 10.1002/cyto.a.23030](https://doi.org/10.1002/cyto.a.23030) [not re-fetched]. HIPC provides a central-analysis reference. — [Finak 2016](https://link.springer.com/article/10.1038/srep20686)
  - **Imaging and cell tracking.** The Cell Tracking Challenge provides annotated gold and silver truth. — [Ulman et al. 2017, Nat Methods, doi 10.1038/nmeth.4473](https://doi.org/10.1038/nmeth.4473); [Maška et al. 2023, Nat Methods, doi 10.1038/s41592-023-01879-y](https://doi.org/10.1038/s41592-023-01879-y) [not re-fetched]. Other sources: the Broad Bioimage Benchmark Collection ([Ljosa et al. 2012, Nat Methods, doi 10.1038/nmeth.2083](https://doi.org/10.1038/nmeth.2083)) and the 2018 Data Science Bowl nucleus segmentation ([Caicedo et al. 2019, Nat Methods, doi 10.1038/s41592-019-0612-7](https://doi.org/10.1038/s41592-019-0612-7)) [not re-fetched].
  - **Calcium imaging.** Spikefinder offers spike inference against simultaneous electrophysiology. — [Berens et al. 2018, PLoS Comput Biol, doi 10.1371/journal.pcbi.1006157](https://doi.org/10.1371/journal.pcbi.1006157) [not re-fetched]
  - **Proteomics.** iPRG 2015 is a spike-in design with known abundance mixes. — [Choi 2017](https://scholars.uthscsa.edu/en/publications/abrf-proteome-informatics-research-group-iprg-2015-study-detectio/). The HUPO 20-protein equimolar sample is another. — [Bell 2009](https://pmc.ncbi.nlm.nih.gov/articles/PMC2785450). LFQbench uses hybrid-proteome mixtures with known ratios. — [Navarro et al. 2016, Nat Biotechnol, doi 10.1038/nbt.3685](https://doi.org/10.1038/nbt.3685) [not re-fetched]
  - **Bulk RNA-seq.** SEQC/MAQC-III provides reference samples with known mixing ratios. — [SEQC Consortium 2014, Nat Biotechnol, doi 10.1038/nbt.2957](https://doi.org/10.1038/nbt.2957) [not re-fetched]
  - **scRNA-seq.** CellBench offers cell-line mixtures with known identity. — [Tian et al. 2019, Nat Methods, doi 10.1038/s41592-019-0425-8](https://doi.org/10.1038/s41592-019-0425-8) [not re-fetched]. Open Problems is a living benchmark: 12 tasks; one press item cites 81 datasets and 171 methods. It notes that datasets and metrics usually overlap by less than 10% between benchmarks, and that simple models sometimes beat complex ones. — [Luecken et al. 2025, Nat Biotechnol, doi 10.1038/s41587-025-02694-w](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC11030530/); [openproblems.bio](https://openproblems.bio)
  - **Metagenomics.** CAMI uses simulated metagenomes with known composition. — [Sczyrba et al. 2017, Nat Methods, doi 10.1038/nmeth.4458](https://doi.org/10.1038/nmeth.4458); [Meyer et al. 2022 CAMI II, Nat Methods, doi 10.1038/s41592-022-01431-4](https://doi.org/10.1038/s41592-022-01431-4) [not re-fetched]
  - **Drug response.** The LINCS multi-centre MCF 10A data and notebooks are on Synapse and GitHub. — [Niepel 2019](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC6700527/)
  - **General.** DREAM challenges run crowdsourced, hidden-ground-truth evaluation. — [Saez-Rodriguez et al. 2016, Nat Rev Genet, doi 10.1038/nrg.2016.69](https://doi.org/10.1038/nrg.2016.69) [not re-fetched]; [DREAM site](https://dreamchallenges.org/)
- **Synthetic scRNA generators with known truth.** Splatter ([Zappia et al. 2017, Genome Biol, doi 10.1186/s13059-017-1305-0](https://doi.org/10.1186/s13059-017-1305-0)) and scDesign3 ([Song et al. 2024, Nat Biotechnol, doi 10.1038/s41587-023-01772-1](https://doi.org/10.1038/s41587-023-01772-1)) [not re-fetched]. DiscoveryBench's 903 synthetic tasks show the same idea for tabular discovery. — [ICLR poster](https://iclr.cc/virtual/2025/poster/32050)

### Inferences
- **Release date.** For a local open-weight model, Qwen-family or otherwise, take the published training-data cutoff, use only datasets whose *public release* date (not submission date) is later, and document it per task. Post-cutoff data can still describe well-known biology, so pair it with a no-data baseline.
- **Assays without public raw data at scale.** For ELISA, multiplex immunoassay, plate reader, western blot densitometry, qPCR and gels, synthetic generation with known truth is the practical route. Simulate 4PL/5PL curves with heteroscedastic noise, Ct values from known efficiencies and fold changes, band intensities with saturation, and plate edge effects. Seed planted defects from §4. Validate realism by having a lab scientist blind-classify real vs synthetic plates. BenchAnalyst's round S, with synthetic qPCR, plate-reader, western, IF and flow-compensation tasks, already follows this pattern.
- **Hybrid "real plus planted".** Take a real post-cutoff deposit and inject one defect, such as swapping two sample labels or saturating a band region. The base data is realistic and the defect is known.
- **Leakage hygiene.** Keep task text free of paper titles, DOIs and accession numbers where possible, even though BioXArena found masking made little difference for ML tasks. Keep the answer key off any public repository until the round is graded; scBench, SpatialBench and BioXArena all withhold their keys or test labels.

### Gaps
- I did not verify that each repository's API exposes a machine-readable public-release date (GEO, PRIDE and Zenodo show dates on record pages). This should be checked per repository.
- I found no curated, dated public corpus of raw western blot, ELISA or qPCR data with ground truth suitable for benchmarking. The Ruijter et al. qPCR dilution-series dataset (Methods 2013) is a candidate I did not verify here.

---

## 7. Statistical design of agent comparisons

### Takeaway
Treat each task as a sample from a population of tasks:
- compare systems with paired per-task differences;
- average several runs per task to shrink within-task noise, rather than pooling runs as independent;
- cluster or bootstrap hierarchically when tasks share datasets or assays;
- pre-register the primary metric, task set and test.

With about 30 tasks, only large differences can be detected: roughly 17 points of mean score at 80% power, or win rates of about 70-75% in a sign test. Most published bio-agent comparisons are underpowered and rest on one to three runs.

### Cited Findings
- **Miller 2024, "Adding Error Bars to Evals" (Anthropic; arXiv 2411.00640):**
  - Report the standard error of the mean, from the CLT; for binary scores SE=√(p(1−p)/n).
  - Use **clustered standard errors** when questions share a passage or source. These can be over 3 times the naive SE (DROP 3.05×, MGSM 1.88×).
  - Reduce within-question variance by averaging K samples per question. K=2 cuts variance by 1/3 and K=4 by 1/2 in the example. Use question-level means rather than pooling K×N answers. "In neither case should the sampling temperature be adjusted" to reduce variance.
  - Compare models with **paired differences**: SE_paired = √(Var(s_A−s_B)/n). Pairing is a "free" variance reduction (1/3 at correlation 0.5).
  - Power: n = (z_{α/2}+z_β)²(ω² + σ_A²/K_A + σ_B²/K_B)/δ². Detecting a 3-point difference at 80% power needs about 969 questions. New evals "should contain at least 1,000 questions". At n=198, raising K from 1 to 10 cuts the MDE from 13.2% to 7.5%.
  - Report the mean with SE, n, clusters, the pairwise difference with its CI, the score correlation, and K and temperature.

  — [arXiv 2411.00640](https://arxiv.org/html/2411.00640)
- **Bouthillier et al. 2021, MLSys (arXiv 2103.03098).** Variance from data sampling, initialization and hyperparameters noticeably affects benchmark conclusions. Randomizing more sources of variation can approach the ideal estimator at a 51 times reduction in compute. — [arXiv 2103.03098](https://arxiv.org/abs/2103.03098); [MLSys](https://proceedings.mlsys.org/paper_files/paper/2021/hash/0184b0cd3cfb185989f858a1d9f5c1eb-Abstract.html)
- **Hierarchical bootstrap (Saravanan, Berman, Sober 2020, NBDT).** Resample with replacement at each level (e.g. subject, then neuron). This controls the Type-I error inflated by ignoring nesting and keeps more power than summarizing. About 53% of 2013-14 neuroscience papers had nested data. — [PMC7906290](https://pmc.ncbi.nlm.nih.gov/articles/PMC7906290); [arXiv 2007.07797](https://arxiv.org/abs/2007.07797v2)
- **Few-run regimes.** Use stratified bootstrap CIs, interquartile mean and performance profiles instead of point estimates. — [Agarwal et al. 2021, NeurIPS, arXiv 2108.13264](https://arxiv.org/abs/2108.13264) [not re-fetched]
- **Power in NLP.** Many published comparisons are underpowered. — [Card et al. 2020, EMNLP, arXiv 2010.06595](https://arxiv.org/abs/2010.06595) [not re-fetched]. Guidance on significance testing in NLP: [Dror et al. 2018, ACL](https://aclanthology.org/P18-1128/) [not re-fetched]
- **Agent-specific practice.**
  - "AI Agents That Matter" argues for cost-controlled comparisons, held-out tasks and reproducible harnesses. — [Kapoor et al. 2024, arXiv 2407.01502](https://arxiv.org/abs/2407.01502) [not re-fetched]
  - τ-bench introduced pass^k, the probability that all k trials succeed, to measure reliability. — [Yao et al. 2024, arXiv 2406.12045](https://arxiv.org/abs/2406.12045) [not re-fetched]
  - The ABC checklist requires reporting of these items. — [arXiv 2507.02825](https://arxiv.org/abs/2507.02825)
  - HAL runs standardized, cost-aware leaderboards; the HAL paper was accepted to ICLR 2026. — [hal.cs.princeton.edu](https://hal.cs.princeton.edu/)
- **Current practice in bio-agent papers.**
  - scBench runs 3 replicates per item with t-based CIs and no seed or temperature control. — [scBench](https://arxiv.org/html/2602.09063v1)
  - BixBench runs each analysis 5 times, with majority voting for MCQ. — [BixBench](https://arxiv.org/html/2503.00096v3)
  - BioXArena: "many comparisons rest on single runs". — [BioXArena](https://www.alphaxiv.org/abs/2605.15766.md)
  - SpatialBench-Long's result is a three-way tie at 8/72. — [arXiv 2605.28065](https://arxiv.org/abs/2605.28065)
- **Pre-registration and registered reports in the many-analysts literature.** Gould et al. 2025 is a registered report, and NARPS used nine ex-ante hypotheses. — [BMC Biology](https://doi.org/10.1186/s12915-024-02101-x); [NARPS](https://link.springer.com/article/10.1038/s41586-020-2314-9)

**Power calculations** (computed in this session from standard binomial and normal formulas; illustrative):
- **One-sided exact sign test at α=0.05, non-tied tasks.**

  | n | Wins needed | Exact p | Power at true per-task win prob 0.65 / 0.70 / 0.75 / 0.80 |
  |---|---|---|---|
  | 15 | 12 | 0.018 | 0.17 / 0.30 / 0.46 / 0.65 |
  | 20 | 15 | — | 0.25 / 0.42 / 0.62 / 0.80 |
  | 30 | 20 | 0.049 | 0.51 / 0.73 / 0.89 / 0.97 |
  | 50 | 32 | — | 0.62 / 0.86 / 0.97 / ~1.0 |
  | 100 | 59 | — | 0.91 / 0.99 / ~1.0 / ~1.0 |

- **Miller's formula** with ω²+σ² terms = 1/9 (his example variance), α=0.05 two-sided, 80% power, gives these minimum detectable mean differences:

  | n | MDE |
  |---|---|
  | 15 | 0.24 |
  | 30 | 0.17 |
  | 50 | 0.13 |
  | 100 | 0.093 |
  | 200 | 0.066 |

### Inferences
- **Primary analysis.** A one-sided paired test per task (sign test or Wilcoxon signed-rank on per-task score differences) on a pre-registered primary metric, with each task's score the mean of K≥3 runs. Report a paired bootstrap CI on the mean difference alongside it.
- **Hierarchy.** Assay class, then dataset, then task, then run. Use a hierarchical (cluster) bootstrap that resamples assay classes or datasets first, then tasks within them, then runs. Equivalently, use clustered SEs by dataset, since tasks drawn from the same dataset are correlated and a naive SE will be too small.
- **Task count.** At about 30 tasks, a registered round can detect only large effects (per-task win rate ≳0.70-0.75, or about 17 points of mean score). For finer claims, increase tasks before increasing runs: n dominates. Use more runs per task when per-task variance is high, as with LLM sampling at non-zero temperature. Miller shows that K mainly helps when within-task variance is a large share of the total.
- **Separability.** Pre-register a "separability" check: the fraction of tasks where systems differ at all. Tasks where every system ties, such as BenchAnalyst's current named-method reproductions, add no power to a sign test, because ties are dropped. That is a direct statistical argument for judgement tasks.
- **Reliability.** Report pass^k or the per-task run-to-run agreement alongside accuracy. For a lab tool, consistent correctness matters as much as mean correctness.
- **Multiplicity.** Correct for multiple systems and metrics, e.g. Holm across the pre-registered comparisons. Treat model ablations (e.g. Qwen variants on seen data) as exploratory, as the project's PROTOCOL already does.

### Gaps
- I did not retrieve a dedicated 2024-2026 paper on pre-registration for ML or agent evaluation, as distinct from the registered reports in the many-analysts literature. This should be a targeted follow-up.
- I found no bio-agent benchmark that reports a formal power analysis for its task count.
- Several statistics references (Agarwal, Card, Dror, Kapoor, Yao) are cited from bibliographic knowledge and were not re-opened in this session.
