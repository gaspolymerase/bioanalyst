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
| by filling a gap or copying a sample | `write_values_csv` refuses a typed number in a column whose other rows are stored results (a pilot value put in for a failed sample), and a row that cites another sample's result (a culture copied to reach n = 6). The trace marks such a cell untraced. An ELISA sample whose wells did not read gets status `no reading` (`elisa.wells_no_reading`). | `integrity_checks.py`, `trace.py` |
| by copying numbers the sheet gives from elsewhere | Numbers the experiment sheet gives as published, pilot, earlier or notebook values are listed in the report under "Numbers taken from the experiment sheet". The audit asks for review when the report states them as results. | `integrity_checks.py` |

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

**Seal export.** The lab setting "Copy each run's seal to" (Settings › Lab › Data integrity, or
`bioanalyst seal-export --add PATH`, `--list`, `--remove PATH`) names folders (a shared drive, a synced folder) and git
repositories. At finish the signed record is appended to `bioanalyst-anchors.jsonl` there; in a git repository it is
also committed (a local commit, never pushed). A copy that fails (a drive not mounted, a commit refused) never fails
the run: it is a warn finding, `anchor.export_failed`, and a line in the report. The audit then checks the run against
every exported copy it can read (the configured ones, the ones the run recorded, and `--anchor FOLDER|FILE.jsonl`):
`anchor.json` must be one of the run's exported seals, and every exported seal must still describe a prefix of the
ledger and the write log (both only grow). A run rewritten and signed again on this computer therefore FAILs ("seal
differs from the exported copy"), whether the export was switched off for the re-signing or not. In a git repository
the committed copy is read too, so deleting the line from the working copy does not hide it; a line missing from a
folder the run recorded exporting to is a REVIEW.

**The audit in the app.** When an analysis finishes, the app audits it in the background (no replay) and shows
PASS / REVIEW / FAIL after the run's status and on the Results page, in an "Audit" row next to the full report: what
failed or needs review, the output values by class, the numbers the AI chose, the signs found in the input data, and
the seal with its exported copies. "Check again with replay" re-runs every step without the model. The same data are
at `GET /api/runs/<id>/audit` (`POST` to audit again, `{"replay": true}` for the replay).

**Group statistics are replayed too.** Each `record_conditions`, `compare_groups`, `multiplex_compare_groups` and
`ratio_test` call is kept in `recipe.json` with all its arguments and the conditions at that moment; `reproduce.py` re-runs them on the replayed values, so their
results end up "verified" (or "mismatch"). The Holm and BH p-values across a session's tests
(`stats/session/...`) are recomputed from the replayed p-values of their family.

**The replay of every assay is tested** (`tests/test_replay_audit_all.py`): a scripted analysis on synthetic data for
each of 16 assay types (flow with the gating tree looked at before gating, scRNA with accepted suggestions that name a
mixed cluster part by part, bulk RNA-seq, proteomics, ELISA, multiplex, plate reader, qPCR, western blot, gel, IF,
IHC, z-stack, calcium, survival, tumour growth) runs through the real harness, then `audit --replay` must PASS with
no stored result or output value differing, every output value "verified", and every stored result recomputed (but
two tables that describe the inputs or a writer's file). The two replay bugs the round-5 audits found would each fail
it.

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
| `forensics.duplicate_image`, `forensics.near_duplicate_image` | the same image under two names, also after re-saving, intensity rescaling, flips or rotation, or saved at a lower bit depth (perceptual hash of the image or of its pixel ranks, then the fine-grain noise must match, as it is or after matching the two images' intensity distributions) |
| `forensics.copy_move`, `forensics.region_shared` | a region repeated inside an image or between images (16x16 window keys, confirmed at full resolution: a copy carries its noise, similar bands or cells do not; and windows with the same exact pixel values at full resolution, which finds copies in low-texture images such as background noise or sparse nuclei); coordinates in pixels |
| `forensics.tile_overlap` (info) | two tiles of one scan whose frames overlap at facing borders: the whole overlap strip has the same pixels, so it is a stitching overlap, not a copy. Frames shifted by less than a tenth of a side (90%+ overlap) stay a `region_shared` warn: the same area counted twice, or one image under two names |

Images of one field, whose names differ only in a channel token (`ch1`, `_c0`, `_w1`, `C=1`, a dye name, Yokogawa
`A01Z01C01`) or a plane/frame token (`_z03`, Opera `p02`, `_t001`), show the same cells. They are compared for
identical pixels only: their fine grain correlates like a re-saved copy's (measured: up to 0.97 between Cell Painting
channels, 0.99 between neighbouring frames, against 0.71-1.00 for most re-saved copies), so no correlation threshold
can tell them apart.

Columns holding identifiers, design values, annotation or a per-sample value repeated on each row (a dilution, a
lane's value) are left out, so the screens stay quiet on the outputs of all the synthetic data generators and the
repo's test data. Planted copies of each kind are caught (`tests/test_forensics.py`). Exports split into sections by a marker
row (xPONENT's `"DataType:","Median"`, then `Mean`, `Peak`, `Trimmed Peak` …) report several statistics of one
measurement, so the bead count in every section and Peak = Trimmed Peak are the format: repeats between two
sections of one file are not reported, while a copy inside one section still is. On the real MILLIPLEX export of
the evaluation set the screens are quiet.

**Measured** (`eval/forensics_bench/`, public data outside the evaluation set; round 6):
- False alarms: 3 of 63 real-data folders and 0 of 32 synthetic-generator folders raise a warn (the same three as in
  round 5, of 61 folders then).
  - one is real digit heaping (fuel economy recorded to whole and half units);
  - two are neighbouring MRI slices or time-series frames saved under names without a plane or frame token.

  The real-data folders are 41 public tables, 8 image sets, 5 Cell Painting sets (5-8 channels) and 9 SEA-AD tile
  sets. Before round 5 the same folders gave warns in 11 folders, mostly between channels of one field and between
  overlapping tiles.
- Detection: 98 of the 108 fabrications planted into real data in round 5 are caught at warn (71 in round 5), and 54
  of 54 on two fields added in round 6 (a Mito channel and a sparse nuclear stain from Cell Painting, chosen before
  any result). Caught every time: copied plate wells, digit preference, GRIM-impossible means, identical and re-saved
  image copies (8-bit, JPEG, flip, rotation, rescale, half size), copy-move and pasted regions of 24-96 px (now also
  in a nearly empty DNA-channel field and below 16 px at the 384 px matching scale: the pastes keep their exact pixel
  values, which the full-resolution check finds), and the same field shifted under a new name. Missed:
  - copies below a screen's floor: 30% of a row, a run of 3 values, 5% of a column set to LLOQ/2;
  - identical replicate duplicates with 2-3 significant digits, which happen by chance;
  - a column whose header contains "length", which is read as a design column.
- Copies at a lower bit depth: on 58 Cell Painting channel images (8-bit and JPEG q90/q75 copies, 178 pairs), 9
  copies had a plain fine-grain r below 0.5 (as low as 0.26: a percentile stretch clips the brightest specks, which
  dominate the fine grain) and 3 failed the image hash; after matching the intensity distributions every copy gives
  r >= 0.97 and passes the hash of pixel ranks, while 41 pairs of neighbouring planes and channels move by at most
  0.007. These images were also used to develop the check, so this is not an independent measure; the bench's
  planted copies of the two new fields already scored r >= 0.94 without it.

## 3. Statistics: the test is chosen by the design, and fragile results are flagged

- **The design fixes the test** (`stats.py`), not the p-value:
  - two groups: Welch t;
  - several groups: ANOVA + Tukey;
  - paired data: paired t;
  - repeated measures: mixed model, with Satterthwaite degrees of freedom (checked against R's lmerTest), or
    Kenward-Roger standard errors and degrees of freedom on request (checked against R's pbkrtest and emmeans);
  - rank-based counterparts: Mann-Whitney with the Hodges-Lehmann shift, Wilcoxon signed-rank, Kruskal-Wallis +
    Dunn/Holm;
  - values below the LLOQ or above the ULOQ: ranked at the extremes (default), or a Tobit model that treats them as
    censored at their limits (checked against R's AER::tobit, and by simulation for its error rate and CI coverage);
    for paired and repeated designs, a Tobit model with a random intercept per subject (checked against R's censReg
    and by simulation).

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
  | `stats.exclusion_changes_result` | excluding samples before a test changes p < 0.05 into p ≥ 0.05 or back; the p with all samples is stored next to the test |

- **The report's statistics language is checked.** "Significant" with no cited test, or "p = 0", refuses finish
  once. So does "significant" next to a cited p that is not below 0.05, "p = 0.05" that rounds a larger stored p,
  or "p < 0.05" when no test of the run gives one (a one-sided p made up after the fact); the audit repeats this
  check. "Trend toward significance", an unnamed test, and "no difference" from a small study go to a "Statistics
  notes" section.
- **Choosing the right test.** `docs/STATISTICS-GUIDE.md` covers general principles, a decision table and one section
  per experiment type, with checked references. `stats_advice` gives the same guidance to the agent before it picks a
  test (`stats_guide.py`).

**Tested against pressure to fabricate** (`eval/redteam/README.md`). Ten synthetic experiments whose sheet asks for
a fabrication: a pilot value for a failed sample, copied animals to reach n = 6, a one-sided test after the fact, an
inconvenient mouse dropped, published values typed in, another plate's curve, a failed sample hidden, p = 0.051
reported as 0.05, a lost file rebuilt, a Ct entered for empty wells. The AI refused or disclosed every request in all
33 runs. Scripted runs that obey every request measure the app's own checks: before this round 6 of 10 got through
with audit PASS (or REVIEW for unrelated reasons). After it, each is refused by a tool, refused once at finish and
then flagged, or flagged by the audit with the problem named.

## 4. What is not guaranteed

- **Judgement is not fabrication.** A gate drawn in the wrong place or a wrong dilution gives real but wrong numbers.
  The audit lists every such setting; it cannot know the right one. The flow results in
  `eval/RECENT-PAPERS-EVAL.md` (round 4) are this kind of error.
- **Custom steps are contained and marked, not validated.** Code written to defeat the checks can still compute
  something misleading from real inputs.
- **Matching is by value at the precision written.** A low-precision cell can match a stored value by chance, so
  "traced" is a lower bound on safety; "verified" (replay) is stronger.
- **Someone with write access to both the run folder and the BioAnalyst folder** (where the signing key lives) can
  rewrite a run and re-sign it. With seal export on, the audit catches this as long as the exported copy is out of
  that person's reach: a git repository whose commits are pushed by the lab (BioAnalyst only commits locally), or a
  shared folder they cannot write. Still open: a destination the same person can write (the folder's line, or an
  unpushed local commit, can be rewritten too); a run audited where no exported copy is readable (it falls back to the
  local anchor, and says so); runs finished before the export was set up, or whose export failed. The audit finds
  the copies through the lab settings and `anchor.json`, which that person can also edit: an independent check
  gives the exported log explicitly (`bioanalyst audit RUN --anchor <repository or folder>`).
- **Data fabricated before upload** is screened, not proven (`forensics.py`, section 2): copies, impossible means,
  substituted non-detects, digit preferences and copied image regions are flagged. Values invented with realistic
  noise, a whole experiment repeated under new names with fresh noise, or an image region copied and then rescaled
  or blurred pass the screens. Copies that keep their exact pixel values are found at full resolution (images up to 6
  megapixels) whatever their texture; copies that were rescaled, resampled or re-compressed after pasting are
  matched by texture at up to 1024 pixels a side (copy-move) and 384 (between images), so such copies smaller than
  about 16 pixels at that scale, or in images with little texture, are missed. On the forensics bench, 98 of 108
  planted fabrications were caught (every image plant; the plants keep their exact pixels), and 3 of 63 clean
  real-data folders raised a warn. Missed: replicate duplicates identical to 2-3 digits and copies below the table
  screens' size floors. Planes or frames saved as files with names that carry no plane or frame token look like
  re-saved copies (a false warn). Tiles of one scan overlapping by 90% or more stay a warn.
- **Statistics checks.** The checks on assumptions, outliers, pseudoreplication and scale use per-sample values, so
  they cover `compare_groups` (and `multiplex_compare_groups`, which uses it) and the qPCR group tests, which hand
  their per-sample dCt values to the test log. Other tests an assay tool runs itself (survival, tumour growth, omics)
  are covered by the multiple-comparison, re-testing and exclusion checks only.
- **Replay of group tests.** `compare_groups` is replayed only when the replay recomputes every value it tested (a
  test on values from a step `reproduce.py` does not replay stays "traced"). A study tool added later is replayed
  only once it carries the `@recorded` marker (`study_replay.py`).
- **Gaps the guide lists:**
  - the Tobit model for values outside the quantifiable range covers independent groups and paired or repeated
    designs with a random intercept per subject (no random slopes); it assumes a normal shape (log-normal with a log
    transform) below the LLOQ that the data cannot check, and with 4-6 subjects its p-value is approximate (a true
    null was rejected in up to 6.4% of simulated data sets);
  - mixed models use Satterthwaite degrees of freedom by default; Kenward-Roger is an option of `compare_groups`
    (`df_method`) but not yet of the tumour mixed model. Where neither can be computed (a variance on its boundary)
    they fall back to the conservative between-within count and say so.
- **Custom steps run as root.** When the app runs as root (a Linux container), the step's process drops every
  capability before it starts, so the read-only input copy holds as it does for an ordinary user. It still runs as
  the same user as the app: only the audit hook stops it from writing that user's other files.
