# Integrating the qPCR module (round 2)

What changed in `benchanalyst/assays/qpcr.py`, `qpcr_io.py` (new), `qpcr_methods.py` (new), `tools_qpcr.py`,
`synth_qpcr.py`, `figures.py` (qPCR parts), `methods.py` (references), `detect.py` (`.rdml`) and `revise.py`
(one line: an `acknowledge` of a finding that a change removed is not an error), and what the files I was not
allowed to edit (`agent.py`, `web.py`, `settings.py`, the desktop app) need.

## 1. Behaviour changes to know about

- **Outliers are proposed, never dropped.** Before, one clear outlier well in a set of 3+ was removed
  automatically (`qpcr.replicate_outlier_dropped`, info). Now a replicate set with SD > `rep_sd_max` (default
  0.3 Ct) raises `qpcr.replicate_outlier` (warn; the furthest-from-median well is a clear outlier) or
  `qpcr.high_replicate_sd` (warn; evidence `proposed_well`). Wells are left out only through `qpcr_load
  exclude_wells={well: reason}`, the review, or a `qpcr_exclude_wells` change; that raises
  `qpcr.wells_excluded` (info) and the methods text lists them. `QpcrSession.dropped` now lists the excluded
  wells (with reasons); `QpcrSession.proposed` lists the proposals.
- **Formats.** `qpcr_load` reads RDML 1.0-1.4, QuantStudio/ViiA7/StepOne .xlsx/.txt (Results, Amplification
  Data, Melt Curve Raw Data), Bio-Rad CFX files (Quantification Cq Results, Melt Curve Peak Results,
  Quantification Amplification Results, Melt Curve Derivative/RFU Results; give all files of a run, curves-only
  files attach to the results file whose name they share), LightCycler 480 text, and the old CSVs. With several
  plates (files or RDML runs) wells are named `<plate>:<well>`.
- **Melt curves are checked at load** when the file has them (findings `qpcr.melt_extra_peak`,
  `qpcr.melt_tm_shift`, `qpcr.ntc_melt_product` (warn), `qpcr.ntc_primer_dimer`, `qpcr.melt_no_peak` (info)).
- **Every relative-expression result now has a per-sample SE and 95% CI** (`log2_fold_change_se`,
  `fold_change_ci_low/high`, technical error only), and a new method `qbase`.
- `qpcr_relative_expression` also computes geNorm M for the chosen references (≥ 2) and warns
  (`qpcr.reference_genorm_unstable`) when one has M > 1.0.

## 2. System-prompt advice (for `agent.py`, replaces the qPCR line)

```
- qPCR: qpcr_load (RDML or the instrument's exports; give every file of a run: Cq results plus melt/amplification
  files). It summarizes replicates, checks NTCs and melt curves. Proposed outlier wells are findings: never exclude a
  well yourself; report the proposal, and exclude only what the scientist decides (exclude_wells on qpcr_load, or the
  review). If the plate has a dilution series, qpcr_standard_curve. With several candidate reference genes,
  qpcr_reference_stability (geNorm M, V for how many to use, NormFinder with group_field) and use the stable ones
  (MIQE: at least two validated references). record_conditions, then qpcr_relative_expression with the reference
  genes and control group (method auto; qbase when the sheet asks for qbase+/CNRQ or for efficiency-corrected
  multi-reference normalization with error bars). For copy numbers or ng from a standard curve use
  qpcr_absolute_quantification and report LOD/LOQ and the quantity status (below LOQ is not a number).
  Several plates: give irc_samples when the same calibrator sample is on every plate. Biological samples are the
  replicates, never wells; cite qpcr/... values; a contaminated NTC (block) means that target's fold changes are
  not reportable; a melt finding (second product, Tm shift, product in NTC) goes into the report. When someone is
  there, call review_qpcr after relative expression and before writing outputs.
```

## 3. New settings (for `settings.py`)

| key | assay | label | help | type | default | range | tool / arg |
|---|---|---|---|---|---|---|---|
| `qpcr.rep_sd_max` | qpcr | Replicate SD limit | Technical replicate sets with a larger Ct SD are flagged and the replicate furthest from the median is proposed as an outlier (never removed without you). | number | None (0.3) | 0.05-2, unit Ct | `qpcr_load` / `rep_sd_max` |
| `qpcr.melt_secondary_ratio` | qpcr | Second melt peak limit | A second melt peak higher than this fraction of the main peak is flagged as a primer-dimer or nonspecific product. | number | None (0.2) | 0.05-0.9 | `qpcr_melt_curves` / `secondary_ratio` |
| `qpcr.melt_tm_tolerance` | qpcr | Tm tolerance | A main melt peak further than this from the target's Tm is flagged as a different product. | number | None (1.5) | 0.2-5, unit °C | `qpcr_melt_curves` / `tm_tolerance` |
| `qpcr.genorm_v_cutoff` | qpcr | geNorm V cutoff | Number of reference genes: the smallest n whose pairwise variation V_n/n+1 is below this. | number | None (0.15) | 0.05-0.5 | `qpcr_reference_stability` / `v_cutoff` |
| `qpcr.loq_cv_pct` | qpcr | LOQ precision | The limit of quantification is the lowest standard whose back-calculated quantities have a CV at most this. | number | None (35) | 5-100, unit % | `qpcr_absolute_quantification` / `loq_cv_pct` |
| `qpcr.review` | qpcr | Confirm qPCR with me | Pause after relative expression so you can check outliers, melt curves, reference genes, calibrator and method. | boolean | True | | (agent level, like `flow.review_gates`) |

Extend the existing `qpcr.method` choices to `("auto", "livak", "pfaffl", "qbase")`.

Note: `qpcr.melt_*` pin the explicit `qpcr_melt_curves` call; the automatic check at load uses the defaults. If a
lab pins them, the prompt should tell the agent to call `qpcr_melt_curves` after `qpcr_load` (or `settings.py` can
also pin them through a future `qpcr_load` argument).

## 4. Tools

| tool | new / changed | arguments |
|---|---|---|
| `qpcr_load` | changed | `files`, `plate_map`, `ntc_samples`, `standards`, **`exclude_wells` {well: reason}**, **`rep_sd_max`**, **`irc_samples`** |
| `qpcr_melt_curves` | new | `secondary_ratio` (0.2), `tm_tolerance` (1.5) |
| `qpcr_standard_curve` | unchanged (adds `qpcr/<t>/efficiency_se`) | `targets` |
| `qpcr_reference_stability` | new | `genes`, `group_field`, `v_cutoff` (0.15) |
| `qpcr_absolute_quantification` | new | `targets`, `unit`, `loq_cv_pct` (35) |
| `qpcr_relative_expression` | changed | `method` adds `qbase` |
| `qpcr_write_table` | changed | `what` adds `melt`, `reference_stability`, `absolute` |
| `review_qpcr` | new, interactive only (`tools.INTERACTIVE_TOOLS`), skipped on replay (`revise.SKIP_ON_REPLAY`) | `note` |

New stored ids: `qpcr/<t>/<s>/{fold_change_ci_low,fold_change_ci_high,log2_fold_change_se,nrq,tm,quantity,
quantity_se,quantity_status}`, `qpcr/<t>/{efficiency_se,efficiency_in_file,lod,loq,highest,dynamic_range_log10}`,
`qpcr/<t>/melt/tm_median`, `qpcr/refs/<gene>/{genorm_M,normfinder}`, `qpcr/refs/genorm_V/<n>_<n+1>`,
`qpcr/refs/genorm_recommended_n`, `qpcr/refs/{genorm_ranking,normfinder_ranking,normfinder_best_pair}` (text),
`qpcr/irc/<plate>/<t>/delta`; tables `qpcr/melt_peaks`, `qpcr/melt_curves`, `qpcr/reference_stability`,
`qpcr/genorm_v`, `qpcr/genorm_steps`, `qpcr/absolute_quantities`.

## 5. `review_qpcr` request (what `ws.review_handler(request)` receives)

`_ask` adds `id` and `t`. All numbers are rounded; `null` where not available. `melt` is `null` when the file has
no melt data; `reference_stability` is `null` until geNorm ran (it runs automatically with ≥ 2 reference genes);
`fold_changes` and `calibrator` are `null` before `qpcr_relative_expression`. Melt curves carry at most 120
points per well (`temperature`, `dfdt` = -dF/dT, smoothed); `source` is `"curve"` or `"instrument"` (peak table
only: no curve arrays). A filled example (trimmed: 4 of 140 wells, 2 of 24 replicate sets, 1 melt curve shown with 4
of its 120 points, 2 of the per-sample and group rows):

```json
{
 "id": "r1", "t": 1795495381.2, "kind": "qpcr", "title": "Check the qPCR analysis",
 "note": "Check the IL6 outlier in T03 and the TNF melt peaks in C02.",
 "plates": ["run"], "formats": {"run.xlsx": "quantstudio"},
 "targets": ["ACTB", "GAPDH", "IL6", "TNF"], "samples": ["C01", "C02", "C03", "T01", "T02", "T03"],
 "wells": [
  {"well": "A19", "plate": "run", "sample": "C02", "target": "IL6", "task": "unknown", "ct": 27.14, "detected": true,
   "quantity": null, "replicate_group": "C02|IL6", "excluded": null, "flags": []},
  {"well": "A22", "plate": "run", "sample": "C02", "target": "TNF", "task": "unknown", "ct": 26.128, "detected": true,
   "quantity": null, "replicate_group": "C02|TNF", "excluded": null, "flags": ["extra peak at 75.0 (primer-dimer)"]},
  {"well": "C21", "plate": "run", "sample": "T03", "target": "IL6", "task": "unknown", "ct": 26.511, "detected": true,
   "quantity": null, "replicate_group": "T03|IL6", "excluded": null, "flags": ["proposed outlier (clear)"]},
  {"well": "D16", "plate": "run", "sample": "NTC", "target": "GAPDH", "task": "ntc", "ct": null, "detected": false,
   "quantity": null, "replicate_group": null, "excluded": null, "flags": []}
 ],
 "replicates": [
  {"sample": "T03", "target": "IL6", "mean": 24.783, "sd": 1.497, "n_used": 3, "status": "ok",
   "wells": [{"well": "C19", "ct": 23.869, "excluded": null}, {"well": "C20", "ct": 23.97, "excluded": null},
             {"well": "C21", "ct": 26.511, "excluded": null}],
   "proposed_outlier": {"well": "C21", "ct": 26.511, "sd_without": 0.071, "clear": true}},
  {"sample": "C01", "target": "ACTB", "mean": 19.115, "sd": 0.077, "n_used": 3, "status": "ok",
   "wells": [{"well": "A4", "ct": 19.098, "excluded": null}, {"well": "A5", "ct": 19.047, "excluded": null},
             {"well": "A6", "ct": 19.199, "excluded": null}],
   "proposed_outlier": null}
 ],
 "rep_sd_max": 0.3,
 "melt": {
  "params": {"secondary_ratio": 0.2, "tm_tolerance": 1.5, "min_rel": 0.1, "primer_dimer_delta": 3.0},
  "curves": [
   {"well": "A22", "target": "TNF", "sample": "C02", "task": "unknown", "tm": 82.95,
    "peaks": [{"tm": 82.95, "height": 0.5464}, {"tm": 75.03, "height": 0.2171}],
    "flag": "extra peak at 75.0 (primer-dimer)", "source": "curve",
    "temperature": [60.0, 68.8, 77.6, 86.5], "dfdt": [0.01217, 0.007397, 0.01108, -0.001868]}
  ],
  "tm_median": {"ACTB": 86.46, "GAPDH": 83.95, "IL6": 81.0, "TNF": 83.02}
 },
 "reference_stability": {
  "genes": ["GAPDH", "ACTB", "IL6", "TNF"], "current": ["GAPDH", "ACTB"],
  "genorm": {"M": {"GAPDH": 0.7301, "ACTB": 0.7309, "IL6": 1.7525, "TNF": 1.0667},
             "ranking": ["GAPDH", "ACTB", "TNF", "IL6"], "V": {"V2/3": 0.1834, "V3/4": 0.4375},
             "recommended_n": null, "cutoff": 0.15},
  "normfinder": {"stability": {"GAPDH": 0.2647, "ACTB": 0.244, "IL6": 1.4049, "TNF": 0.8772},
                 "best_gene": "ACTB", "best_pair": ["GAPDH", "ACTB"], "best_pair_stability": 0.2544,
                 "groups": ["LPS", "vehicle"]}
 },
 "reference_genes": ["GAPDH", "ACTB"],
 "calibrator": {"field": "treatment", "value": "vehicle", "samples": ["C01", "C02", "C03"]},
 "method": "livak",
 "efficiencies": {"GAPDH": {"pct": 100.0, "source": "100% (Livak)"}, "ACTB": {"pct": 100.0, "source": "100% (Livak)"},
                  "IL6": {"pct": 100.0, "source": "100% (Livak)"}, "TNF": {"pct": 100.0, "source": "100% (Livak)"}},
 "fold_changes": {
  "per_sample": [
   {"sample": "C01", "group": "vehicle", "target": "IL6", "fold_change": 1.0217, "ci_low": 0.9568, "ci_high": 1.0911,
    "status": "ok"},
   {"sample": "C02", "group": "vehicle", "target": "IL6", "fold_change": 0.9204, "ci_low": 0.8651, "ci_high": 0.9792,
    "status": "ok"}
  ],
  "groups": [
   {"target": "IL6", "group": "vehicle", "test": "Welch t-test", "n": 3, "mean_dct": 8.269, "fold_change": 1.0},
   {"target": "IL6", "group": "LPS", "test": "Welch t-test", "n": 3, "mean_dct": 5.555, "fold_change": 6.56,
    "fc_ci_low": 1.458, "fc_ci_high": 29.516, "p": 0.03251}
  ]
 },
 "options": {"methods": ["auto", "livak", "pfaffl", "qbase"], "calibrator_fields": {"treatment": ["LPS", "vehicle"]}},
 "help": "Approve; or adjust: exclude wells (the complete list; proposed outliers are marked), choose the reference genes, the calibrator (a condition field and value, or samples), the method (livak, pfaffl, qbase) or efficiencies per target; or reject with a comment."
}
```

Field notes for the browser:
- `wells[].task`: `unknown` (a sample), `standard`, `ntc`, `nrt`, `pos`, `irc` (inter-run calibrator), `opt`.
  `wells[].excluded` is the reason string when excluded (by the scientist or by the file), else `null`.
- `wells[].flags`: `"proposed outlier"` / `"proposed outlier (clear)"`, and the melt flags: `"extra peak at
  <Tm> (primer-dimer | nonspecific product)"`, `"Tm shift +<d>"`, `"no peak"`, `"product in NTC"`, `"primer-dimer in
  NTC"`.
- A plate grid can be drawn from `well` (`A1`-`P24`; `<plate>:<well>` with several plates, `plates` lists them).
- `calibrator.field` is `null` when calibrator samples were given (then `samples` is the list).
- `efficiencies[].source`: `standard curve`, `file` (RDML), `given`, `assumed 100%`, `100% (Livak)`.

## 6. `review_qpcr` response

```json
{"decision": "approve" | "adjust" | "reject",
 "exclude_wells": {"C21": "bubble in the well"} | ["C21"],
 "reference_genes": ["GAPDH", "ACTB"],
 "calibrator": {"field": "treatment", "value": "vehicle"} | {"samples": ["C01", "C02"]} | ["C01", "C02"] | "C01",
 "method": "livak" | "pfaffl" | "qbase" | "auto",
 "efficiencies": {"IL6": 95.0},
 "comment": ""}
```

Every key but `decision` is optional; only `adjust` applies anything. **`exclude_wells` is the complete set** of
excluded wells after the review (send the current set plus additions; `[]` or `{}` restores every well;
omit the key to leave exclusions alone). Efficiencies are percent (95), fractions (0.95) or amplification factors
(1.95). The harness turns the response into change dicts (`tools_qpcr.review_changes`), replays the session's
recorded operations with them (load, melt, standard curve, stability, relative expression, absolute
quantification) and replaces the workspace's qPCR findings. The tool's result (what the model sees):

```json
{"decision": "adjust", "comment": "drop the bubble",
 "applied": [{"kind": "qpcr_exclude_wells", "wells": {"C21": "bubble in the well"}},
             {"kind": "qpcr_reference_genes", "genes": ["GAPDH", "ACTB"]},
             {"kind": "qpcr_calibrator", "field": "treatment", "value": "vehicle"},
             {"kind": "qpcr_method", "method": "qbase"},
             {"kind": "qpcr_efficiencies", "efficiencies": {"IL6": 95.0}}],
 "applied_keys": ["qpcr_calibrator:", "qpcr_efficiencies:", "qpcr_exclude_wells:", "qpcr_method:", "qpcr_reference_genes:"],
 "not_applied": [],
 "now": {"excluded_wells": {"C21": "bubble in the well"}, "reference_genes": ["GAPDH", "ACTB"], "method": "qbase",
         "calibrator": {"field": "treatment", "value": "vehicle", "samples": ["C01", "C02", "C03"]},
         "fold_changes": {"per_sample": [{"sample": "C01", "group": "vehicle", "target": "IL6", "fold_change": 1.0194,
                                          "ci_low": 0.9562, "ci_high": 1.0868, "status": "ok"}],
                          "groups": [{"target": "IL6", "group": "LPS", "test": "Welch t-test", "n": 3, "mean_dct": 4.554,
                                      "fold_change": 7.456, "fc_ci_low": 3.966, "fc_ci_high": 14.016, "p": 0.0042}]},
         "efficiencies": {"GAPDH": {"pct": 97.85, "source": "standard curve"}, "IL6": {"pct": 95.0, "source": "given"}}},
 "instruction": "The scientist's changes are applied and every number is recomputed. ..."}
```

A bad answer (e.g. `"method": "magic"`) is a tool error ("method must be one of ...").

`tools.finish` lists review decisions under "Reviewed by the scientist" but only knows the flow/scRNA keys
(`changes`, `renames`, `labels`). To show qPCR changes there, add in `finish`:
`if req["kind"] == "qpcr": extra.append("; ".join(tools_qpcr.change_text(c) for c in tools_qpcr.review_changes(resp)))`.

## 7. CHANGE kinds (`revise.regate`, "Adjust" on a finished analysis without the model)

Registered in `tools_qpcr.py`: `revise.CHANGE_HOOKS.append(qpcr_change_hook)`, `revise.CHANGE_TEXT[kind] =
change_text` for each kind, `revise.SKIP_ON_REPLAY.add("review_qpcr")`. The hook rewrites the recorded
`qpcr_load` call (`exclude_wells`) and `qpcr_relative_expression` call (the rest). Change key (for `missing`):
`"<kind>:"`.

| kind | fields | applied to | version-note line |
|---|---|---|---|
| `qpcr_exclude_wells` | `wells`: {well: reason} or [well] (complete set) | `qpcr_load.exclude_wells` | `qPCR: wells excluded: C21 (pipetting error)` |
| `qpcr_reference_genes` | `genes`: [..] | `qpcr_relative_expression.reference_genes` | `qPCR: reference genes GAPDH` |
| `qpcr_calibrator` | `field` + `value`, or `samples` | `control_group` + `group_field`, or `control_samples` | `qPCR: calibrator treatment = vehicle` / `qPCR: calibrator samples C01` |
| `qpcr_method` | `method` | `method` | `qPCR: method qbase` |
| `qpcr_efficiencies` | `efficiencies`: {target: pct} (merged) | `efficiencies` | `qPCR: efficiencies IL6 95%` |

Example: `regate(run, out, [{"kind": "qpcr_exclude_wells", "wells": {"C21": "pipetting error"}},
{"kind": "qpcr_method", "method": "qbase"}])`. The browser can build the list from a review response with
`tools_qpcr.review_changes(response)`. For the editor of a finished run, the same request as section 5 can be
built by replaying the run (`T.Workspace(meta["data_dir"], tmp)`, then the recorded qPCR calls, then
`tools_qpcr.review_payload(ws, ws.assays["qpcr"])`).

## 8. Figures

`figures.build` now adds, for qPCR runs: `qpcr_melt_<target>` (method panel: every well's -dF/dT, NTCs dashed,
flagged wells highlighted, the median Tm), `qpcr_reference_stability` (geNorm M, NormFinder and V bars, current
references coloured) and the fold-change panels `qpcr_<target>` now draw the stored group fold change
(2^-mean ΔΔCt) with its stored 95% CI (`qpcr/<t>/group/<g>/fc_ci_low/high`) and the stored p above each group,
instead of the arithmetic mean of per-sample fold changes with an SD.

## 9. Limitations

- No public QuantStudio .xlsx/.txt or CFX melt export with published results was found; those readers are tested
  on synthetic files built to the vendors' layouts (the CFX Cq-results reader was run on one real export).
- Wide CFX curve files of a multiplexed plate (one file per fluor) are matched to wells, not fluors: a well with
  several targets gets the same curve for each. Give single-target files or RDML for multiplex melt data.
- RDML: sample-level `quantity` per target (1.2+) and `<excl>` are read; `<N0>`-only files (no Cq, e.g.
  `genorm.rdml`) give "not detected" everywhere: only Cq-based analysis is supported. Annotations are reported in
  `describe()["sample_annotations"]` but not turned into conditions automatically.
- Per-sample CIs are technical (replicate Cq SE and efficiency SE) and ignore covariance when a sample is also a
  calibrator; group CIs come from the biological-replicate test as before.
- Melt Tm runs about 0.3 °C above RDML-tools' on its test set (smoothing/derivative differences).
- geNorm needs ≥ 2 genes and ≥ 3 complete samples; NormFinder ≥ 3 genes (≥ 2 samples per group for groups).
