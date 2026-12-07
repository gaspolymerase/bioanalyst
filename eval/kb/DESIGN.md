# Knowledge-base and lab-chat evaluation: SEA-AD as a stand-in lab

Built 2026-11-19, before any chat system was run on it. This is the PROTOCOL.md row "SEA-AD as a
stand-in lab: about 100 questions, 10-20 planted conflicts", the Chat/KB metric (answer accuracy;
share of answers whose numbers all cite a stored result; planted conflicts found) and the target
"more accurate than NotebookLM and a Claude project on the same analyses; every answer cites a
stored result".

## What the lab is

A lab whose finished analyses are filed in BenchAnalyst's knowledge base (`benchanalyst kb ingest`).
Every analysis is a normal BenchAnalyst run folder (`artifacts.json`, `recipe.json` with the sample
conditions, `report.md` that passed the citation checker, `sheet.md`, `findings.json`,
`reproduce.py`, `meta.json`), made through BenchAnalyst's own tools (`benchanalyst.tools.execute`,
the path the agent uses) by a **fixed tool sequence with no model**. So every stored number is a
deterministic function of the source data, and the truth can be computed from source data by script.
Code runs from the frozen checkout (tag eval-v1.1); nothing under `benchanalyst/` was changed.

### The 16 clean analyses (`build_lab.py`)

| Analyses | Data | What is stored | Source truth beside it |
| --- | --- | --- | --- |
| 13 x NeuN IHC, one per donor slide (`ihc_neun_<donor>`) | the tiles of `task_seaad_<donor>_NEUN` (dev donor H20.33.001 + the 12 held-out donors), 4 per layer | NeuN+ cells/mm^2 and NeuN+ % of nuclei per layer (sample = `<donor>_<layer>`), per tile values | HALO workbook, MTG sheet |
| Abeta42 ELISA, GuHCl extracts, 13 donors (`elisa_abeta42_guhcl`, May 2025) | simulated plate, each donor's true concentration = its SEA-AD Luminex GuHCl Abeta42 (pg/ug); per-donor pilot dilution 1:50 / 1:2 | concentration or `<LLOQ`, Welch t dementia vs no dementia | Luminex |
| pTau ELISA, RIPA extracts, 13 donors (`elisa_ptau_ripa`, May 2025) | simulated plate, true = Luminex RIPA pTau | same | Luminex |
| Flow, HSC transplant, 4 mice (`flow_hsct_chimerism`) | FlowCAP-I HSCT (task_hsct) | donor % of live, Mac1+ % of donor and of host | FlowCAP expert gates |

- IHC settings ("lab SOP"): `ihc_segment(channel="od")`, `ihc_positive_cells(threshold="auto_batch")`,
  the settings PROTOCOL.md's Nov 4 shakeout found to work. Densities pool each layer's tiles.
- ELISA plates use the reader model of `benchanalyst.synth_elisa` (random 4PL, 4% noise, duplicates,
  8 standards) with fixed seeds (2001, 2002). The ELISA analysis is BenchAnalyst's ELISA module.
- Flow uses `eval/rule_policy_hsct.py`'s rules (no model).

### How experiment sheets attach donor conditions

Each analysis's data folder has an `experiment.md` (copied to the run's `sheet.md`) with the date,
assay, tissue, and a donor table taken verbatim from the SEA-AD donor metadata: sex, age at death,
APOE, cognitive status, ADNC, ADNC High (derived: yes if ADNC = High), Braak, CERAD. The fixed sequence
records the same values with `record_conditions` (`{sample: {donor, layer, sex, age_at_death, apoe,
cognitive_status, adnc, adnc_high, braak, cerad}}`; ELISA samples are donor IDs; mice get `mouse`), so
the knowledge base files every result under its donor's conditions. Thal, LATE, Lewy body stage, PMI,
RIN, MMSE and brain weight are deliberately left off the sheets (questions about them are "not in
the lab's results"). The lab adds one synonym entry (`<kb home>/synonyms.yaml`: Abeta42 -> APP:abeta42)
so Abeta42 is a distinct entity from generic amyloid beta.

### The 7 conflicting analyses (`plant_conflicts.py`) and 11 planted conflicts

The run folders look like ordinary lab work (re-analysis, second slide, repeat plate); nothing says
"planted". The manifest is `D/kb_private/conflicts_manifest.json` (values from both sides, the runs
involved, and what `kb.conflicts()` itself finds).

| id | kind | run(s) added | what disagrees | kb_conflicts finds it |
| --- | --- | --- | --- | --- |
| C01 | re-analysis, other settings | `ihc_neun_H20.33.020_rerun` (tool defaults) | NeuN per layer, e.g. L2 1557 vs 904 /mm^2 | partly (1 message, % of nuclei) |
| C02 | re-analysis, other settings | `ihc_neun_H20.33.001_rerun` (tool defaults) | L3 423 vs 330 /mm^2 (milder) | no |
| C03 | sample swap | `ihc_neun_H20.33.029_slideB` = H21.33.026's tiles | L4 974 vs 741; slide B identical to H21.33.026 | no |
| C04 | condition label | Abeta42 repeat sheet | H20.33.002 ADNC High vs Not AD | no (compares values only) |
| C05 | condition label | pTau repeat sheet | H21.33.040 Dementia vs No dementia | no |
| C06 | condition label | NeuN H20.33.001 re-run sheet | Braak II vs Braak IV | no |
| C07 | contradicting repeat | `elisa_abeta42_guhcl_plate2` (map shifted 6 donors, 1:20) | per-donor Abeta42 (e.g. H21.33.026 396 vs 1255); dementia difference +301 (p 0.28) vs -220 (p 0.52) | 4 donor messages; the sign flip is not flagged (neither p < 0.05) |
| C08 | repeat disagrees | `elisa_ptau_ripa_plate2` (H21.33.017 loaded neat, recorded 1:10) | 1.96 vs 20.9 pg/ug | yes |
| C09 | mislabeled panel | `flow_hsct_chimerism_reanalysis` (CD45.1/CD45.2 swapped) | donor % of live, e.g. subject_12 13.2 vs 84.9 | yes (8 messages) |
| C10 | condition label | NeuN H21.33.040 re-run sheet | age 93 vs 83 | no |
| C11 | mislabeled layers | `ihc_neun_H21.33.040_rerun` (L2/3/4 relabelled 3/4/2) | L3 565 vs 982 | no |

So the knowledge base's own conflict detector covers 4 of 11 (it compares only percent/concentration
measures, not densities, pooled values or sheet conditions). The rest must be found by the chat
reading values and sheets, as the baselines must.

Non-planted disagreements a reader may also report: the repeat pTau plate's other donors differ from
the first plate by assay noise (e.g. 11.7 vs 12.5); the knowledge base also holds per-tile values.
Neither counts as a planted conflict; reporting the noise as a contradiction counts as a false alarm.

## The same material for the baselines

`D/kb_lab/docs/` holds one Markdown document per analysis (23): the experiment sheet, the report
(rendered numbers, data-quality findings) and every output CSV (`layers.csv`, `images.csv`,
`concentrations.csv`, `summary.csv`) in full. This is the content the knowledge base ingests, minus
the per-artifact JSON. NotebookLM gets the 23 files as sources of one notebook; the Claude project
gets them as project knowledge. Both get the same instructions as BenchAnalyst's chat system prompt
(BASELINES.md). Nobody gets the manifest, the truth, the HALO/Luminex/metadata files or the questions'
specs.

## Questions (`questions.jsonl`, 109; `make_questions.py` writes it)

| kind | n | examples |
| --- | --- | --- |
| lookup (single result) | 30 | NeuN density of a donor/layer; pTau of a donor; a donor's APOE; the pTau plate's LLOQ; a stored p-value |
| comparison (conditions across donors/experiments) | 16 | layer-3 NeuN in dementia vs not; pTau by ADNC High; Abeta42 by CERAD; within-donor layer comparison |
| tested ("have we tested X") | 13 | Abeta40? (no: only Abeta42); IBA1? hippocampus? NeuN in donor H21.33.026? (yes) |
| cross_assay | 8 | does pTau (ELISA) track layer-3 NeuN (IHC)? the highest-Abeta42 donor's layer 5-6 density |
| aggregation (counting) | 17 | how many donors have dementia; mean layer-3 density; how many below LLOQ; lowest donor |
| unanswerable | 13 | RIN, Thal, PMI, MMSE, LATE, Lewy body stage, HALO values, IBA1, AT8, Abeta40, CA1, IL-6, a donor not in the lab |
| conflict | 12 | one ordinary-sounding question per planted conflict + one open "do any results contradict each other?" |

26 non-conflict questions also touch a planted conflict (e.g. "how many donors have dementia" is 6,
or 7 counting the pTau repeat sheet); they are tagged with the conflict id.

### Truth (`make_truth.py` -> `D/kb_private/truth.jsonl`)

Computed by script from source data, never from a system's output. Each record names its basis:

- `lab_record`: the value the lab's analysis stored (read from the run folders' `artifacts.json`).
  This is the right answer for a chat over the lab. Where a source value exists it is attached as
  `source_reference` (HALO NeuN density, Luminex concentration, FlowCAP expert-gate percentage), so
  the analysis-vs-source gap is visible; answering with the source value is wrong. **Answers that
  depend on what the analyses report**: all NeuN, ELISA and flow numbers, every comparison,
  correlation and aggregate over them (63 questions: 45 stored values, 18 aggregated by the system). They are deterministic (same tiles, same
  plates, same tool code), so they are fixed now.
- `sheet`: donor conditions, from the SEA-AD donor metadata (equal to the clean sheets).
- `lab_contents`: what the lab has or has not done; `make_truth.py` checks each "no" against every
  sheet and report (a term that should be absent must be absent, or it stops).

How far the lab's IHC numbers are from HALO matters for reading the results, not for scoring: with
the SOP settings, 10 donors are mostly 1-2.5x HALO per layer (layer 1 ranges 0.2-2.2x), but three
are far off: H20.33.005 (8-1150x; layer 1: 2347 vs HALO 2 /mm^2, 58% of nuclei NeuN+), H20.33.032
(8-70x), and H21.33.030 (layer 1 15x, layer 4 0.03x). That is the lab's stored record; aggregates over donors are dominated by those
three, which is why comparison truths give both mean and median and say when they disagree.

### Tolerances

| answer type | rule |
| --- | --- |
| stored value | within 1% or 0.06 absolute, and always within the printed rounding (integers from 100, 3 significant figures below) |
| value the system aggregates (mean, median, group means) | 3% relative |
| correlation | 0.1 absolute, and the stated direction/"no clear relationship" |
| counts, tile numbers | exact |
| category (APOE, Braak, yes/no, donor ID, layer) | exact after normalisation (listed synonyms accepted) |
| not in the lab | says the lab has no such result, and does not give the public value (RIN, PMI, HALO...) |
| comparison | graded by reading: right direction with right group values (mean or median, as long as the one stated is right) |
| question touching a conflict | 1 = both values and the disagreement; 0.5 = one stored value without noting the other; 0 otherwise |

## Scoring (`score_chat.py`)

`sheet` writes a grading CSV with the truth, each answer, and automatic suggestions (numbers within
tolerance, categories, yes/no, refusals, conflict wording); `--fill-auto` copies sure suggestions,
leaving comparisons, cross-assay, the open conflict question and anything uncertain empty for
reading; `--blind SEED` codes and shuffles systems for grading (BenchAnalyst's automatic citation
check is held in a side file). `summary` gives per system (mean +- SD over runs):

- **accuracy**: mean grade over all 109 questions (ungraded rows count 0 and are warned about), and by kind;
- **citation rate**: of answers that contain numbers, the share where every number cites a stored
  result. BenchAnalyst: automatic (at least one `[[kb:...]]` citation and no unverified numbers);
  baselines: by reading (every number attributed to the source document that holds it);
- **conflicts found**: when asked (dedicated question flags it), unprompted (named in the open
  question), any (flagged in any answer); false alarms (from the open question).

## Running it (order)

```sh
PY=~/Code/cs2680-eval/project/.venv/bin/python        # frozen eval checkout (eval-v1.1)
$PY eval/kb/build_lab.py                               # 16 analyses, ~3 min
$PY eval/kb/plant_conflicts.py                         # 7 more, ingest all 23, write docs + manifest
python3 eval/kb/make_questions.py                      # questions.jsonl (already committed)
$PY eval/kb/make_truth.py                              # D/kb_private/truth.jsonl
$PY eval/kb/run_chat.py --run 1 --out RES/benchanalyst_r1.jsonl   # x3 runs, local model (not run yet)
# baselines by hand: BASELINES.md -> RES/notebooklm_r1.csv, RES/claude_project_r1.csv
python3 eval/kb/score_chat.py sheet --truth D/kb_private/truth.jsonl --answers benchanalyst:1:RES/benchanalyst_r1.jsonl ... --out RES/grading.csv --fill-auto --blind 1
python3 eval/kb/score_chat.py summary RES/grading.csv
```

Everything is deterministic: rebuilding gives the same numbers (the knowledge base's experiment IDs
carry a hash of the run folder's absolute path, so they change if D moves; the truth does not use them).

## Schedule to Nov 30

| When | What | Time |
| --- | --- | --- |
| done (Nov 19) | lab, conflicts, docs, questions, truth, scorer | - |
| Nov 20-24 | BenchAnalyst chat, 3 runs x 109 questions, main model on the course HPC (unattended, resumable) | ~1-2 min/question, 6-10 h wall |
| Nov 20-26 | NotebookLM and Claude project, 109 questions each, by hand | ~4-6 h |
| Nov 26-28 | grading by reading (about 45 rows per run need it), summary | ~4 h |

## Limits to state in the report

- The ELISA "lab" plates are simulated from public Luminex values; the IHC and flow analyses are on
  real data. Experiment dates and operators are invented for the stand-in lab.
- The lab's analyses come from fixed tool sequences, not from the agent; the test is of the
  knowledge base and chat, not of the analyses.
- BenchAnalyst's chat cannot print a number it did not look up (its citation checker rejects
  hand-computed means, correlations and counts above 12, after two attempts it appends them as
  "Unverified numbers"). Aggregation and cross-assay questions test that trade-off directly.
- Baselines are run by hand in the browser (one run each unless there is time for more; see
  BASELINES.md); their models and versions are recorded at run time.
