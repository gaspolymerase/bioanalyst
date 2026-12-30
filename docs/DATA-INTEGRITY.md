# Data integrity: how BioAnalyst keeps the AI from inventing numbers or doing wrong statistics

The AI in BioAnalyst plans the analysis and writes the report. It does not compute numbers itself, and nothing it
types can become a result without being caught. This page says how, what each protection guarantees, and what it
does not.

The design rule: **trust the code that computed a number, never the model's account of it.** Every protection below
is deterministic code that runs whatever the model does. The LLM reviewer (`critic.py`) is an extra reading on top,
not a guarantee.

## 1. Numbers can only come from computations

| where a number could be invented | what stops it | file |
|---|---|---|
| in the report text | Every number is a citation `[[artifact_id]]` to a stored result. A number typed by hand is accepted only if it equals a stored value at the precision written, is in the experiment sheet, is a small count, or is a stated method constant (95% CI, p < 0.05). Anything else refuses `finish`. | `report.py` |
| in an output table written from values | `write_values_csv` takes stored IDs only. A typed number is refused, except identifiers (lane 3) and doses or times the sheet names. | `tools.py`, `colkinds.py` |
| in an output table through a column transform | `const:X` never puts a typed number in a result column. `|map` cannot turn one number into another. `|mul`/`|div` accept unit conversions (100, 1000, 60, ...), a number the sheet names, or a stored result `[[id]]`. `|add` accepts only a number the sheet names or a stored result. | `tablecols.py` |
| in AI-written code (custom steps) | It runs in a sandbox on read-only copies of the inputs, and every value is tagged `custom/` and marked "not validated" in the report. The scientist must acknowledge it. A static check flags typed numbers that flow into results (`custom.hardcoded_values`). The step also runs a second time on perturbed inputs: outputs that do not change are flagged (`custom.output_independent_of_inputs`). | `custom_step.py`, `custom_lint.py` |
| by editing files after the run | See section 2: input checksums, a hash-chained ledger of results, checksums of written files, and an audit that re-computes everything. | `trace.py`, `audit.py` |
| by reporting excluded or failed samples | Data-quality findings must be acknowledged and named in the report. Excluded samples get empty values and a note. | `verifier.py`, `findings.py` |

## 2. Every data point is traced, and an audit can tell computed values from invented ones

Each run keeps three records:
- **`inputs.json`**: the sha256 of every data file when the analysis started. Re-checked at finish: a changed or
  removed file is a block (`trace.input_modified`).
- **`ledger.jsonl`**: one line per stored result (value, or the sha256 of a table or figure file), with the tool that
  made it. Each line holds the hash of the previous one, so a value edited later breaks the chain or disagrees with it.
  The report prints the ledger head.
- **`writes.jsonl`**: every output file a tool wrote, with the tool call's arguments and the file's sha256.

At `finish`, every numeric cell of every output table is classified:

| class | meaning |
|---|---|
| traced | equals a stored result (after the column's recorded `|mul`/`|round`/... transform) |
| custom | equals only a value from a custom step (AI-written code) |
| input | equals a number in the input files |
| label | an identifier or a design value the sheet names |
| computed | written by an assay's write tool from its own computation; protected by the file checksum |
| **untraced** | equals nothing stored: possibly typed or edited. Refuses `finish` once, then is listed in the report |

**`bioanalyst audit RUN [--replay]`** re-checks a finished run without trusting anything in it. It checks:
- the input files against `inputs.json`;
- the ledger chain against `artifacts.json`;
- the ledger head, the write log and `inputs.json` against the record signed at finish (below);
- the output files against `writes.jsonl`;
- every output cell, and every number in `report.md`;
- the input data again with the screens of section 2 (copied numbers or image regions, impossible means, substituted
  values): each sign is a REVIEW item, with the run's handling if it acknowledged one.

With `--replay`, it also re-runs the recorded steps **without the model** (`reproduce.py`) and compares every stored
result. Each output value then ends up in one of these classes:
- **verified**: traced to a stored result that the model-free replay reproduced;
- **traced**: equal to a stored result that was not recomputed;
- **custom**: from AI-written code;
- **untraced**: matches nothing stored;
- **mismatch**: the replay gives another value, so it was changed.

The verdict is PASS, REVIEW or FAIL (exit codes 0, 1, 2), written to `AUDIT.md` and `audit.json`.

**Anchored outside the run folder.** At finish, the ledger head, the write-log head and the checksum of `inputs.json`
are signed (HMAC-SHA256, with a key kept in the BioAnalyst folder, `~/.bioanalyst/anchor.key`, never in a run folder)
and appended to a hash-chained log in the same folder (`anchors.jsonl`); the run keeps a copy in `anchor.json`. A
ledger rewritten consistently after finish then fails the audit ("ledger head not the one anchored at finish"), and a
forged `anchor.json` fails its signature. On another computer the key is absent: the audit says so and checks the
record only. `bioanalyst audit --export-anchor RUN` prints the signed record, to keep elsewhere (the lab database);
`--anchor FILE` checks a run against such a record.

**Group statistics are replayed too.** Each `record_conditions`, `compare_groups`, `multiplex_compare_groups` and
`ratio_test` call is kept in `recipe.json` with all its arguments and the conditions at that moment; `reproduce.py` re-runs them on the replayed values, so their
results end up "verified" (or "mismatch").

The audit also lists the **numbers the AI chose**: settings typed into tool calls that the sheet does not name, such
as gate polygons, cut-offs, dilutions and standard concentrations. They are not results, so tracing cannot check
them. But each one changes the results, and a scientist can check them against the protocol.

Example, on a copy of a real ELISA run:
- Untouched, the replay reproduced all 66 stored results and every output value was "verified".
- With one output value and one stored concentration edited, the audit returned FAIL. It named the edited result
  with its recorded and replayed values, and flagged the report as changed after the run.

**Checks on the uploaded data itself** (`forensics.py`). Tracing proves a result came from the input files; it
cannot tell whether those files were altered before upload. Deterministic screens run on the input tables and images
before the AI's first step and again at every `verify`. They raise findings worth a look, never accusations: each
says what was seen and asks the scientist to check it. Severity is warn at most (info when the evidence is weak);
warn findings are data-quality findings, so they must be acknowledged and named in the report.

| code | what it looks for |
|---|---|
| `forensics.duplicate_rows` | two records with different labels sharing most of their measured values |
| `forensics.duplicate_columns`, `forensics.copied_block` | a column of measured values, or a run of 3+ values carrying 15+ significant digits, repeated in the same or another file |
| `forensics.plate_block_copied` | wells of a plate grid repeated elsewhere on the plate or on another plate (A1:C5 = D1:F5) |
| `forensics.replicates_too_similar` | replicate sets (same sample in a table, or wells a plate layout gives one label) tighter than the spread of sets of similar magnitude makes plausible, e.g. triplicates identical to every printed digit |
| `forensics.terminal_digits` | last digits far from uniform (chi-square; 300+ values with 3-7 significant digits; integers, counts and instruments that round to a step are skipped) |
| `forensics.constant_substitution` | many cells holding one small value, the column minimum (non-detects replaced by LLOQ/2 or similar) |
| `forensics.grim_inconsistent` | a mean of whole-number data that the n given cannot produce (GRIM) |
| `forensics.duplicate_image`, `forensics.near_duplicate_image` | the same image under two names, also after re-saving, intensity rescaling, flips or rotation (perceptual hash, then the fine-grain noise must match) |
| `forensics.copy_move`, `forensics.region_shared` | a region repeated inside an image or between images (16x16 window keys, confirmed at full resolution: a copy carries its noise, similar bands or cells do not); coordinates in pixels |

Columns holding identifiers, design values, annotation or a per-sample value repeated on each row (a dilution, a
lane's value) are left out, so the screens stay quiet on the outputs of all the synthetic data generators and the
repo's test data. Planted copies of each kind are caught (`tests/test_forensics.py`). Exports split into sections by a marker
row (xPONENT's `"DataType:","Median"`, then `Mean`, `Peak`, `Trimmed Peak` …) report several statistics of one
measurement, so the bead count in every section and Peak = Trimmed Peak are the format: repeats between two
sections of one file are not reported, while a copy inside one section still is. On the real MILLIPLEX export of
the evaluation set the screens are quiet.

## 3. Statistics: the test is chosen by the design, and fragile results are flagged

- **The design fixes the test** (`stats.py`), not the p-value:
  - two groups: Welch t;
  - several groups: ANOVA + Tukey;
  - paired data: paired t;
  - repeated measures: mixed model;
  - rank-based counterparts: Mann-Whitney with the Hodges-Lehmann shift, Wilcoxon signed-rank, Kruskal-Wallis +
    Dunn/Holm.

  Every result stores n, means, medians, the effect size and its 95% CI. Fewer than 3 independent samples per group:
  no p-value (block).
- **Every parametric result carries a sensitivity result**: the rank-based test and, at small n, an exact
  permutation p.
- **Every test run is logged** (`stats_tests.json`), with the samples excluded at that moment, so the audit sees all
  the tests, not only the one reported.
- **Findings** the agent must handle (`stats_audit.py`):

  | finding | when |
  |---|---|
  | `stats.multiple_comparisons` | several uncorrected tests cited; Holm and BH adjusted p are stored |
  | `stats.test_switching` | the same value tested several ways; all results listed |
  | `stats.exclusion_after_test` | samples excluded after a test on them was run |
  | `stats.pseudoreplication` | cells, wells, technical replicates or several samples of one animal counted as independent |
  | `stats.assumption_sensitive` | parametric and rank/permutation results disagree, normality fails at small n, or one outlier decides the result |
  | `stats.assumption_untestable` (info) | 3 vs 3: no rank or permutation test can reach p < 0.05, so the p-value rests on normality |
  | `stats.small_n` (info) | 3-5 per group: report effect sizes and CIs, avoid "no difference" claims |
  | `stats.bounded_scale` | percentages near 0/100, ratios or fold changes tested on the raw scale; qPCR tests on 2^-ΔΔCt instead of ΔCq |

- **The report's statistics language is checked.** "Significant" with no cited test, or "p = 0", refuses finish
  once. "Trend toward significance", an unnamed test, and "no difference" from a small study go to a "Statistics
  notes" section.
- **Choosing the right test.** `docs/STATISTICS-GUIDE.md` covers general principles, a decision table and one section
  per experiment type, with checked references. `stats_advice` gives the same guidance to the agent before it picks a
  test (`stats_guide.py`).

## 4. What is not guaranteed

- **Judgement is not fabrication.** A gate drawn in the wrong place or a wrong dilution gives real but wrong numbers.
  The audit lists every such setting; it cannot know the right one. The flow results in
  `eval/RECENT-PAPERS-EVAL.md` (round 4) are this kind of error.
- **Custom steps are contained and marked, not validated.** Code written to defeat the checks can still compute
  something misleading from real inputs.
- **Matching is by value at the precision written.** A low-precision cell can match a stored value by chance, so
  "traced" is a lower bound on safety; "verified" (replay) is stronger.
- **Someone with write access to both the run folder and the BioAnalyst folder** (where the signing key lives) can
  rewrite a run and re-sign it. Exporting the signed record (`bioanalyst audit --export-anchor`) to the lab database
  or a commit at finish closes this; it is not done automatically.
- **Data fabricated before upload** is screened, not proven (`forensics.py`, section 2): copies, impossible means,
  substituted non-detects, digit preferences and copied image regions are flagged. Values invented with realistic
  noise, a whole experiment repeated under new names with fresh noise, or an image region copied and then rescaled
  or blurred pass the screens. Image regions are matched at up to 1024 pixels a side (copy-move) and 384 (between
  images), so copied regions smaller than about 16 pixels at that scale are missed.
- **Statistics checks.** The checks on assumptions, outliers, pseudoreplication and scale use per-sample values, so
  they cover `compare_groups` (and `multiplex_compare_groups`, which uses it) and the qPCR group tests, which hand
  their per-sample dCt values to the test log. Other tests an assay tool runs itself (survival, tumour growth, omics)
  are covered by the multiple-comparison, re-testing and exclusion checks only.
- **Replay of group tests.** `compare_groups` is replayed only when the replay recomputes every value it tested (a
  test on values from a step `reproduce.py` does not replay stays "traced"). A study tool added later is replayed
  only once it carries the `@recorded` marker (`study_replay.py`).
- **Gaps the guide lists:**
  - values outside the quantifiable range are ranked or substituted (with a sensitivity check), not modelled with a
    censored-data regression;
  - mixed models use a conservative between-within t reference, not Kenward-Roger or Satterthwaite.
