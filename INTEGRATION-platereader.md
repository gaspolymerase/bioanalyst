# Plate reader: integration notes

What the plate-reader module now does and what the other parts (agent prompt, settings, web/desktop review card,
"Adjust" on a finished analysis) need in order to use it. Nothing here has been wired into `agent.py`, `web.py`,
`settings.py`, `library.py` or `desktop/`; this file says how.

Module: `benchanalyst/assays/platereader.py`. Tools: `benchanalyst/tools_platereader.py`. Tests:
`tests/test_platereader.py` (existing, unchanged) and `tests/test_platereader_ext.py` (new).

## 1. System-prompt advice (replace the plate-reader bullet in `agent.py`)

```
- Plate-reader assays: plate_load each plate with its own name (reads={...} for dual-luciferase), then
  plate_dose_response / plate_protein_quant / plate_reporter; kinetic reads (a time series per well: enzyme rates,
  growth curves) with plate_load_kinetic then plate_kinetic. Cite plate/... IDs. Both IC50s are always stored:
  ic50_rel (curve midpoint) and ic50_abs (dose giving 50% viability); ic50 is the one ic50_type chose (relative by
  default). Use ic50_type="absolute" when the sheet asks for "absolute IC50", "GI50-style 50% viability", or compares
  with GDSC; say in the report which one is reported (plate/<p>/<c>/ic50_type). An IC50 stored as text ("> 10 uM",
  "between 0.1 and 0.3 uM", "not determined") is not a number: report the text. Fix top/bottom/Hill only when the
  sheet or the scientist says so (top, bottom, hill, constraints={compound: {...}}); share=["hill"] when the sheet
  asks for one slope for all compounds. AUC (plate/<p>/<c>/auc) is a 0-1 fraction of the dose range. For standard
  curves use model="4pl"/"5pl" for ELISA-like sigmoidal standards (with weighting="1/y2" if the sheet says so),
  auto for BCA/Bradford; LLOQ/ULOQ come from back-calculated recovery, samples outside are text. plate.outlier_wells
  only PROPOSES wells: never drop them yourself; exclude a well (exclude_wells) only when the sheet or the scientist
  says it failed, and say so in the report. In an interactive run, call review_plate after dose-response or
  standard-curve steps and before writing tables, and cite the values it returns. Z' < 0 means the plate cannot be
  reported without a caveat or exclusion.
```

## 2. New settings (add to `settings.SCHEMA`)

Every row is `Setting(key, "platereader", label, help, type, None, min, max, choices, tool=..., arg=...)`.

| key | label | help | type (choices / range) | tool / arg |
|---|---|---|---|---|
| `platereader.ic50_type` | IC50 definition | Relative: the curve midpoint (Prism's IC50). Absolute: the dose giving 50% viability (GDSC, NCATS "absolute IC50"). Both are always stored; this picks the reported one. | choice (`relative`, `absolute`) | `plate_dose_response` / `ic50_type` |
| `platereader.hill` | Fixed Hill slope | Fix the Hill slope of every curve (e.g. 1); empty = fitted. | number, 0.1-10 | `plate_dose_response` / `hill` |
| `platereader.top` | Fixed top plateau | Fix the top plateau (% response) of every curve, e.g. 100; empty = fitted (or fixed only when not reached, see "Dose-response plateaus"). | number, -100-250 | `plate_dose_response` / `top` |
| `platereader.bottom` | Fixed bottom plateau | Fix the bottom plateau (% response), e.g. 0. | number, -100-250 | `plate_dose_response` / `bottom` |
| `platereader.share` | Shared parameters | Fit these once for all compounds (global fit): none, hill, or top,bottom,hill. | choice (`none`, `hill`, `top,bottom`, `top,bottom,hill`) | `plate_dose_response` / `share` (a comma string is accepted) |
| `platereader.outliers` | Outlier screen | ROUT (Q = 1%) or Grubbs on replicate wells; outliers are only proposed, never removed. | choice (`rout`, `grubbs`, `none`) | `plate_dose_response`, `plate_protein_quant`, `plate_reporter`, `plate_kinetic` / `outliers` (one Setting per tool, or extend PINS to several tools) |
| `platereader.outlier_q` | ROUT Q (%) | False discovery rate of the ROUT screen. | number, 0.1-10 | same tools / `outlier_q` |
| `platereader.protein_model` (exists: extend choices) | Standard curve model | auto (linear vs quadratic by F-test), linear, quadratic, 4PL or 5PL (ELISA-like). | choice (`auto`, `linear`, `quadratic`, `4pl`, `5pl`) | `plate_protein_quant` / `model` |
| `platereader.curve_weighting` | Standard curve weighting | Prism-style weighting of the standard-curve fit. | choice (`none`, `1/y`, `1/y2`, `1/x`, `1/x2`) | `plate_protein_quant` / `weighting` |
| `platereader.loq_rule` | LLOQ/ULOQ rule | recovery: the standards back-calculating within 80-120% with CV <= 20%; standards: the lowest and highest non-zero standard. | choice (`recovery`, `standards`) | `plate_protein_quant` / `loq` |
| `platereader.kinetic_window` | Kinetic slope window | Points in the sliding window for Vmax / growth rate. | integer, 3-50 | `plate_kinetic` / `window` |
| `platereader.kinetic_threshold` | Kinetic threshold | Signal level for time-to-threshold (blank-subtracted). | number | `plate_kinetic` / `threshold` |
| `platereader.kinetic_scale` | Kinetic scale | linear: rate of signal (enzyme Vmax); log: ln signal (growth rate, doubling time). | choice (`linear`, `log`) | `plate_kinetic` / `scale` |
| `platereader.time_units` | Kinetic time units | Units of numeric times in kinetic exports (h:mm:ss is always read). | choice (`s`, `min`, `h`) | `plate_load_kinetic` / `time_units` |

`settings.PINS` maps one (tool, arg) to one setting, so `platereader.outliers` either needs one Setting per tool
(`platereader.outliers` for dose-response, `platereader.protein_outliers`, ...) or a small change so a setting can
pin several tools.

## 3. Review card (`review_plate`)

`review_plate` is in `tools.INTERACTIVE_TOOLS` (offered only when someone can answer) and in
`revise.SKIP_ON_REPLAY`. It sends one request through `ws.review_handler(request)` (via `tools_review._ask`, so it
gets `id`, `t`, is kept in `ws.reviews` / `reviews.json` and goes to the experiment log as `review` with
`kind_="plate"`). Tool arguments: `plate` (optional, default every analyzed plate), `note` (optional).

### Request

```jsonc
{
  "id": "r1", "t": 1795495322.3,
  "kind": "plate",
  "title": "Check the plate analysis",
  "note": "CMP-C does not reach its bottom plateau.",          // only if the agent gave one
  "plates": [                                                  // one heatmap per plate (its latest analysis)
    {"plate": "viability", "format": 96, "rows": 8, "cols": 12,
     "row_labels": ["A","B","C","D","E","F","G","H"],          // 1536-well plates: A..Z, AA..AF
     "readout": "luminescence", "read": "signal",
     "analysis": "dose_response",                              // dose_response | protein_quant | reporter | kinetic
     "excluded_wells": [],                                     // the step's current exclude_wells
     "proposed_outliers": [],                                  // wells plate.outlier_wells proposes
     "outlier_method": "rout",
     "wells": [                                                // every well with a reading (row 0-based, col 1-based)
       {"well": "A1", "row": 0, "col": 1, "value": 60639.0, "role": "vehicle", "name": "vehicle", "dose": null, "flags": []},
       {"well": "A2", "row": 0, "col": 2, "value": 1128.0, "role": "compound", "name": "CMP-A", "dose": 10.0, "flags": []},
       {"well": "A12", "row": 0, "col": 12, "value": 292.0, "role": "blank", "name": "blank", "dose": null,
        "flags": ["outlier: ROUT Q = 1%: +41% from the replicate median (t = 9.1, p = 2e-05)"]}
     ]},                                                       // flags: "saturated", "excluded", "outlier: <reason>"
    {"plate": "bca", "...": "same shape, analysis protein_quant"}
  ],
  "curves": [
    {"plate": "viability", "kind": "dose_response", "name": "CMP-A", "measure": "ic50",   // ec50 for activation
     "units": "uM", "direction": "inhibition", "response": "viability (%)",
     "points": [                                               // per dose: normalized % per well, and raw signal
       {"dose": 0.00152416, "mean": 97.465, "sd": 1.8946, "n": 3,
        "wells": {"A10": 98.409, "B10": 98.703, "C10": 95.284},
        "raw": {"A10": 58727.0, "B10": 58900.0, "C10": 56893.0}}
     ],
     "curve": [[0.0015242, 98.416], [0.001769, 98.062]],       // 60 [dose, % response] points over the tested range
     "ic50": {"type": "relative",
              "relative": 0.054476, "relative_ci": [0.04822, 0.061544], "relative_status": "ok",
              "absolute": 0.055479, "absolute_ci": [0.051045, 0.060298], "absolute_status": "ok"},
              // a value is a number, or text ("> 10 uM", "between 0.1 and 0.3 uM", "not determined (4PL R^2 0.31)")
              // with ci null; statuses: ok, > max dose, < min dose, step, no curve, not fitted
     "ci": [0.04822, 0.061544],                                // CI of the reported type
     "hill": 1.0765, "top": 100.5, "bottom": 0.48121, "r2": 0.9961, "auc": 0.41364,
     "status": "ok", "fit": "4PL, all parameters free",
     "constraints": {"top": null, "bottom": null, "hill": null},   // values the user fixed (null = free)
     "shared": null,                                           // e.g. ["hill"] after a global fit
     "proposed_outliers": []},
    {"plate": "bca", "kind": "standard_curve", "name": "standard_curve", "model": "quadratic", "weighting": "none",
     "units": "ug/mL", "response": "signal (blank-subtracted)",
     "points": [
       {"dose": 25.0, "mean": 0.031, "sd": 0.0024042, "n": 2, "wells": {"C1": 0.0293, "D1": 0.0327},
        "recovery_pct": 118.95, "within_criteria": true}       // back-calculated recovery; null for the zero standard
     ],
     "curve": [[0.0, -0.00013882], [33.898, 0.03534]],         // 60 points (log-spaced for 4pl/5pl)
     "params": {"quadratic": -1.1208e-07, "slope": 0.0010504, "intercept": -0.00013882},   // 4pl/5pl: a, b, c, d(, g)
     "r2": 0.99963, "lloq": 25.0, "uloq": 2000.0, "status": "ok",          // "poor fit" when R^2 < 0.98
     "samples": [{"sample": "L03", "conc": null, "status": ">ULOQ", "dilution": 10.0}],
     "proposed_outliers": []}
  ],
  "proposed_outliers": {"viability": ["A12"]},                 // plate -> wells, all plates together
  "options": {"ic50": ["relative", "absolute"], "standard_curve_models": ["linear", "quadratic", "4pl", "5pl"],
              "constraints": ["top", "bottom", "hill"], "decisions": ["approve", "adjust", "reject"]},
  "help": "Approve; or adjust: exclude wells (the list per plate replaces the current exclusions), fix a compound's top / bottom (% response) or Hill slope (null = free), choose the relative or absolute IC50, or a standard-curve model; or reject with a comment."
}
```

Card layout suggestion: one heatmap per plate (color = value, outline = role, a red dot = proposed outlier, a cross =
excluded; clicking a well toggles it in `exclude_wells`), and one small plot per curve (points with error bars,
the 60-point curve, a dotted line at 50% and markers at both IC50s; for a standard curve the LLOQ-ULOQ band and the
points outside 80-120% recovery hollow), with three number boxes (top, bottom, Hill; empty = free), the IC50 toggle
(relative / absolute) once per card, and a model dropdown per standard curve.

### Response

```json
{
  "decision": "adjust",
  "exclude_wells": {"viability": ["A12", "C10"]},
  "constraints": {"CMP-C": {"top": 100, "bottom": 0, "hill": null}},
  "ic50": "absolute",
  "model": {"standard_curve": "4pl"},
  "comment": "C10 was a bubble; GDSC-style absolute IC50s please."
}
```

- `decision`: `approve` | `adjust` | `reject` (anything else is an error).
- `exclude_wells`: per plate, the FULL list of wells to leave out (it replaces the step's current exclusions, which
  the request gives as `excluded_wells`; send `[]` to put every well back). Plates not named keep their exclusions.
- `constraints`: per compound, `top` / `bottom` in % response and `hill` (> 0); `null` frees a parameter that was
  fixed. Merged into the step's earlier constraints. Unknown compounds are an error.
- `ic50`: `relative` | `absolute` (optional; applies to every reviewed dose-response plate).
- `model`: `{"standard_curve": m}` for every reviewed standard-curve plate, or `{<plate>: m}`; m in
  `linear`, `quadratic`, `4pl`, `5pl`, `auto`.
- All keys but `decision` are optional.

On `adjust` the tool re-runs each affected step (the plate's latest `dose_response` / `protein_quant`, with the merged
arguments) and returns to the model:

```json
{"decision": "adjust", "comment": "...",
 "applied": [{"kind": "plate_wells", "plate": "viability", "exclude_wells": ["A12", "C10"]},
             {"kind": "plate_constraints", "plate": "viability", "compound": "CMP-C", "top": 100, "bottom": 0, "hill": null},
             {"kind": "plate_ic50", "plate": "viability", "ic50": "absolute"},
             {"kind": "plate_model", "plate": "bca", "model": "4pl"}],
 "results": {"viability": {"...": "the plate_dose_response result"}, "bca": {"...": "the plate_protein_quant result"}},
 "findings": [], "instruction": "Applied as the scientist decided: ..."}
```

`applied` is also stored on the review (`ws.reviews[-1]["applied"]`, `reviews.json`) and has exactly the regate
change shape below, so the browser can turn a past review into a new version.

## 4. CHANGE kinds for `revise.regate` ("Adjust" on a finished analysis, no model)

`tools_platereader` registers `plate_change_hook` in `revise.CHANGE_HOOKS`, a line per kind in `revise.CHANGE_TEXT`,
and adds `review_plate` to `revise.SKIP_ON_REPLAY`. The hook edits the recorded calls of `plate_dose_response`,
`plate_protein_quant`, `plate_reporter`, `plate_qc` and `plate_kinetic` (matched on `plate`, case-insensitive; a change
without `plate` applies to every plate). The key reported for each applied change is `kind:plate` (or the change's
own `key`); a change that matches no recorded call is listed in `meta["errors"]` as "no recorded gate named
['plate_ic50:nope'] to change".

| kind | fields | edits | version-note line |
|---|---|---|---|
| `plate_wells` | `plate`, `exclude_wells: [..]` (full list; `[]` clears) | `exclude_wells` of every analysis call on that plate | `wells excluded on viability: A12, C10` |
| `plate_constraints` | `plate`, `compound`, any of `top`, `bottom`, `hill` (null frees); or `constraints: {compound: {...}}` | `constraints` of `plate_dose_response` (merged) | `CMP-C on viability: top = 100, bottom = 0, hill free` |
| `plate_ic50` | `plate` (optional), `ic50: relative|absolute` | `ic50_type` of `plate_dose_response` | `IC50 reported as the absolute IC50 on viability` |
| `plate_model` | `plate`, `model: linear|quadratic|4pl|5pl|auto` | `model` of `plate_protein_quant` | `standard curve on bca: 4pl model` |
| `plate_review` | `plate`, plus a review response's `exclude_wells` / `constraints` / `ic50` / `model` | expanded into the four above | `plate review on viability: ...` |

Example: `revise.regate(run_dir, out_dir, [{"kind": "plate_ic50", "plate": "viability", "ic50": "absolute"},
{"kind": "plate_wells", "plate": "viability", "exclude_wells": ["B2"]}, {"kind": "plate_model", "plate": "bca",
"model": "4pl"}])` (tested in `test_regate_finished_run_with_plate_changes`).

Note for `web.py`: a regate replays the run's recorded tool calls and skips `review_plate`, so changes the scientist
made in a review during the run are NOT in the replay unless they are passed as changes. Pass the `applied` list of
each plate review in `reviews.json` (in order) before the new changes, or use `tools_platereader.review_to_changes`.

`revise.py` change: `SKIP_ON_REPLAY`, `CHANGE_HOOKS` and `CHANGE_TEXT` are now defined before `revise` imports
`tools`, so the registration also works when `revise` is the first module imported (it imports `tools`, which imports
the assay tool modules that register there). Pure reordering; other assays' hooks benefit too.

## 5. New tools, arguments and stored IDs

- `plate_dose_response`: new `ic50_type`, `top`, `bottom`, `hill`, `constraints`, `share`, `outliers`, `outlier_q`.
  New IDs per compound: `ic50_rel`, `ic50_abs` (+ `_ci_low`, `_ci_high`, `_status`), `ic50_type`, `auc`, `curve`
  (table, 61 points). `ic50`/`ic50_ci_*`/`ic50_status` are the chosen type.
- `plate_protein_quant`: `model` adds `4pl`, `5pl`; new `weighting`, `loq`, `outliers`, `outlier_q`. New IDs:
  `curve/weighting`, `curve/loq_rule`, `curve/fit` (table), `curve/a..g` for sigmoids; `curve/standards` adds
  `back_calc_cv_pct`, `within_criteria`.
- `plate_reporter`: new `outliers`, `outlier_q`.
- `plate_load_kinetic` (new): `kinetic_file`, `layout_file`, `name`, `readout`, `time_units`, `reader_max`,
  `plate_format`.
- `plate_kinetic` (new): `window`, `fit_range`, `threshold`, `scale`, `direction`, `blank_subtract`, `exclude_wells`,
  `outliers`, `outlier_q`. IDs: `plate/<p>/<condition>/vmax` (`_sd`), `lag`, `time_to_threshold` (text "not reached
  by 40 min" when never), `mu_max`, `doubling_time`; tables `plate/<p>/kinetic`, `plate/<p>/kinetic/wells`,
  `plate/<p>/kinetic/curves`.
- `plate_write_table`: `what="kinetic"`; ic50 rows carry `ic50_type`, `ic50_relative(_text)`, `ic50_absolute(_text)`,
  `status_relative`, `status_absolute`, `auc`.
- `review_plate` (new, interactive).
- New findings: `plate.outlier_wells` (warn), `plate.partial_response` (info), `plate.loq_narrowed` (info),
  `plate.no_quantifiable_range` (warn), `plate.kinetic_nonlinear_window` (warn), `plate.kinetic_too_few_points` (warn),
  `plate.threshold_not_reached` (info). The report/critic should accept IC50 texts "between a and b uM" and
  "not determined", and kinetic text "not reached by ...".
- Figures (`figures.platereader_panels`): new panels `plate_std_<plate>` (standard curve with the LLOQ-ULOQ band) and
  `plate_kin_<plate>` (mean traces per condition with rates in the legend); the dose-response legend states the
  reported IC50 definition, the other definition's value and the AUC. Style label keys: `plate_std_<p>`,
  `plate_kin_<p>`.
