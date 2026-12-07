# Integrating the image-module additions (flat field, translocation, Z', review_cells)

What was added to the image module (`benchanalyst/assays/ihc.py`, `ihc_flatfield.py`, `tools_ihc.py`,
`tools_ihc_review.py`) and what the parts I was not allowed to edit (`agent.py`, `web.py`, `settings.py`,
`library.py`, `desktop/`) need to do to use it. Nothing below is wired into those files yet.

## New tools

| tool | what | interactive |
|---|---|---|
| `ihc_load(..., flatfield="auto"\|"on"\|"off")` | new argument: illumination correction mode for the session | no |
| `ihc_flatfield(apply, dark, sigma_frac, method, images)` | estimate/apply (or remove) the flat field explicitly | no |
| `ihc_translocation(channel, ring_px, ring_um, gap_px, nucleus_shrink_px, background, images)` | per-cell nuclear/cytoplasmic ratio; per image median | no |
| `ihc_zprime(readout, positive, negative, per)` | Z', robust Z', SSMD between control wells | no |
| `review_cells(note)` | pause for the scientist to check positivity thresholds (IF markers and brightfield DAB) | **yes** (in `tools.INTERACTIVE_TOOLS`, in `revise.SKIP_ON_REPLAY`) |

`flatfield="auto"` (the default) applies the correction at `ihc_segment` when QC (or a quick check at segmentation
time) finds uneven illumination **and** the batch has >= 8 images per channel **and** the correction actually
evens the images out (median brightness range across the field drops); otherwise it says why not
(`ihc.flatfield_too_few_images`, `ihc.uneven_illumination_not_shared`). `"on"` forces it (>= 3 images; warns with
`ihc.flatfield_not_helping` if it does not even the images out); `"off"` never. The result of `ihc_segment` carries a
`flatfield` block saying what was done. A correction requested after segmentation clears the segmentation (segment
again).

## System-prompt advice (for `agent.py`)

Suggested text for the image part of the system prompt:

> Images: run ihc_qc before ihc_segment. Flat-field (illumination) correction is applied automatically at
> segmentation when QC finds uneven illumination and there are at least 8 images per channel; read the `flatfield`
> block of the ihc_segment result and say in the report whether it was applied (cite
> ihc/flatfield/<batch>/<channel>/range_pct) or why not. With fewer images, report uneven illumination as a caveat.
> For a translocation assay (a marker moving between cytoplasm and nucleus: FOXO/FKHR, NF-kB p65, NFAT, YAP, TFEB),
> measure it with ihc_translocation (nuclear/cytoplasmic ratio), not with % nuclear-positive cells: nuclear intensity
> alone also follows expression level. On a screening plate with positive and negative control wells, report Z' with
> ihc_zprime for the readout you report (Z' >= 0.5 excellent, 0-0.5 marginal, < 0 no window). When someone can
> answer (interactive runs), call review_cells after ihc_positive_cells / ihc_positive_combinations and before
> ihc_summarize; their changes are final, re-run ihc_summarize and outputs afterwards.

## Settings (for `settings.py`)

Proposed `Setting` entries (key, tool, arg):

```python
Setting("ihc.flatfield", "ihc", "Illumination (flat-field) correction",
        "Correct uneven illumination with a flat field estimated from all images of the batch. Auto: when QC finds "
        "uneven illumination and there are at least 8 images per channel. On: always. Off: never.",
        "choice", None, choices=("auto", "on", "off"), tool="ihc_load", arg="flatfield"),
Setting("ihc.translocation_background", "ihc", "Translocation background",
        "Background subtracted before the nuclear/cytoplasmic ratio: none (standard on flat-field corrected images) "
        "or a percentile of the pixels outside cells.", "choice", None, choices=("none", "percentile"),
        tool="ihc_translocation", arg="background"),
Setting("ihc.review_cells", "ihc", "Confirm positive-cell thresholds with me",
        "Pause after marker calling so you can check each marker's threshold on the per-cell histogram and example "
        "images before anything is reported.", "boolean", True),
```

`ihc.review_cells` is an agent-level switch like `flow.review_gates`: when it is off (or the run is batch), do not
offer `review_cells` (it is already hidden from non-interactive runs by `INTERACTIVE_TOOLS`).

## review_cells: request (sent to `ws.review_handler`)

Field meanings:

- `markers[]`: one entry per marker call. `marker` is the key to use in the response (`"gfp"` for an IF marker, the
  population name such as `"dab_pos"` for brightfield `ihc_positive_cells`). `kind`: `"fluorescence"`, `"dab_od"`
  (brightfield optical density) or `"intensity"`. `unit` is the threshold's unit.
- `thresholds.per_image` {image: value}; `thresholds.per_sample` {sample: value, or a list when the sample's images
  have different thresholds}. `threshold_rule` is the rule in force (`"auto"`, `"auto_batch"`, a number, or a
  per-sample map with `"*"` for the rest).
- `hist`: per sample, counts of the per-cell values in `bins` (120) equal bins of **log10(value)** from `lo` to
  `hi`; bin i covers `[10^(lo + i*(hi-lo)/bins), 10^(lo + (i+1)*(hi-lo)/bins))`. `below` = cells at or below
  `10^lo` (zero and negative background-subtracted values included), `above` = cells above `10^hi`;
  `sum(counts) + below + above == n` (cells with a value; `cells` counts all cells).
  To draw the cut, use `log10(threshold)`; to recompute % positive while dragging, count bins above the cut
  (approximate within one bin) or ask for the exact value after applying.
- `pct_positive` {sample: % of the sample's cells positive, pooled over its images}; `cells` {sample: n}.
- `examples[]`: 2-3 images (lowest, middle, highest % positive). `png` is a path **relative to the run directory**
  (`<run>/artifacts/review__cells__<marker>__<image>.png`), `width_px`/`height_px` its size, `um_per_px` the PNG's
  pixel size (image pixel size x downsampling step; `null` without a pixel size). Nucleus outlines cyan, positive
  cells tinted and outlined red; fluorescence shows the marker channel stretched to its 99.5th percentile.
- `images[]`: every image with its sample and current exclusion reason (`""` = included).
- `flatfield`: `mode`, whether a correction is `applied`, and per batch `why` (not applied) and the median
  brightness range across the field before/after.

Filled example (synthetic three-well plate; histogram counts cut after 6 of 120 bins):

```json
{
 "id": "r1", "t": 1795495209.7, "kind": "cells", "title": "Check the positive-cell thresholds",
 "note": "Is the GFP cut between the two peaks?",
 "markers": [
  {
   "marker": "gfp", "kind": "fluorescence", "population": "gfp_pos", "channel": "gfp",
   "compartment": "cell", "measure": "mean",
   "unit": "fraction of the camera range (background-subtracted)",
   "threshold_rule": "auto_batch",
   "thresholds": {"per_image": {"A01_field1": 0.0737, "A02_field1": 0.0737, "B01_field1": 0.0737},
                  "per_sample": {"A01": 0.0737, "A02": 0.0737, "B01": 0.0737}},
   "pct_positive": {"A01": 58.11, "A02": 45.21, "B01": 48.65},
   "cells": {"A01": 74, "A02": 73, "B01": 74},
   "hist": {"scale": "log10", "bins": 120, "lo": -3.5035, "hi": -0.5305,
            "note": "edges = 10^(lo + i (hi - lo) / bins); 'below' holds values <= 10^lo (zero and negative included), 'above' values > 10^hi",
            "samples": {"A01": {"counts": [2, 0, 1, 0, 0, 0, "... 120 in all"], "below": 1, "above": 0, "n": 74},
                        "A02": {"counts": [1, 0, 0, 0, 0, 0, "..."], "below": 1, "above": 0, "n": 73},
                        "B01": {"counts": [0, 0, 0, 0, 0, 0, "..."], "below": 0, "above": 1, "n": 74}}},
   "examples": [
    {"image": "A02_field1", "sample": "A02", "pct_positive": 45.21, "threshold": 0.0737,
     "png": "artifacts/review__cells__gfp__A02_field1.png", "artifact": "review/cells/gfp/A02_field1",
     "width_px": 256, "height_px": 256, "um_per_px": 0.65},
    {"image": "B01_field1", "sample": "B01", "pct_positive": 48.65, "threshold": 0.0737,
     "png": "artifacts/review__cells__gfp__B01_field1.png", "artifact": "review/cells/gfp/B01_field1",
     "width_px": 256, "height_px": 256, "um_per_px": 0.65},
    {"image": "A01_field1", "sample": "A01", "pct_positive": 58.11, "threshold": 0.0737,
     "png": "artifacts/review__cells__gfp__A01_field1.png", "artifact": "review/cells/gfp/A01_field1",
     "width_px": 256, "height_px": 256, "um_per_px": 0.65}
   ]
  }
 ],
 "images": [{"image": "A01_field1", "sample": "A01", "excluded": ""},
            {"image": "A02_field1", "sample": "A02", "excluded": ""},
            {"image": "B01_field1", "sample": "B01", "excluded": ""}],
 "flatfield": {"mode": "auto", "applied": false,
               "batches": [{"batch": "all", "images": 3, "applied": false,
                            "why": "only 3 image(s) per channel; a retrospective flat field needs >= 8 so the cells average out",
                            "illumination_range_pct_before_median": 36.0,
                            "illumination_range_pct_after_median": null}]},
 "help": "Approve, or move a marker's threshold (one number for all images, or one per sample), exclude images, turn the flat-field correction on or off, or reject with a comment."
}
```

A brightfield DAB request has the same shape with `"marker": "dab_pos"`, `"kind": "dab_od"`,
`"unit": "OD (log10)"`, `"compartment": "nucleus"` (or `"nucleus + 3 px ring"`), and RGB overlays.

## review_cells: response (returned by `ws.review_handler`)

```json
{
 "decision": "approve" | "adjust" | "reject",
 "thresholds": {"<marker>": 0.05, "<other marker>": {"<sample>": 0.08, "<sample>": 0.11}},
 "exclude_images": ["<image>", "..."],
 "flatfield": true | false,
 "comment": "free text"
}
```

- Only `decision` is required. `thresholds`, `exclude_images` and `flatfield` act only with `"adjust"`.
- A threshold is one number (every image of that marker) or `{sample: number}` (only those samples; the others keep
  the rule they had, e.g. `auto_batch`). Image names are accepted as keys too.
- `flatfield` is applied only when it differs from the current state (`request.flatfield.applied`).
- `exclude_images` adds `{image: "excluded at review: <comment>"}` to the run's exclusions.
- `"reject"`: the agent is told to redo the steps the comment names and call `review_cells` again.

Filled example and what the tool returns to the model:

```json
{"decision": "adjust", "thresholds": {"gfp": {"A01": 0.05}}, "exclude_images": ["B01_field1"],
 "flatfield": true, "comment": "B01 is out of focus"}
```

```json
{"decision": "adjust", "comment": "B01 is out of focus",
 "applied": {"thresholds": {"gfp": {"A01": 0.05}}, "flatfield": true, "excluded_images": ["B01_field1"]},
 "now": [{"marker": "gfp", "population": "gfp_pos", "thresholds": {"A01": 0.05, "A02": 0.0745},
          "pct_positive": {"A01": 59.46, "A02": 44.59}, "cells": {"A01": 74, "A02": 74}}],
 "flatfield": {"mode": "on", "applied": true,
               "batches": [{"batch": "all", "images": 3, "applied": true, "why": null,
                            "illumination_range_pct_before_median": 36.0,
                            "illumination_range_pct_after_median": 19.0}]},
 "instruction": "The scientist's changes are applied and every marker call, count and % is recomputed. ..."}
```

How it is applied: the session's recorded operations are rewritten (threshold of the last call of that marker;
`flatfield` on the `load` op and any `flatfield` op) and replayed into a fresh session from the same files
(`tools_ihc_review.replay_ihc`), so everything downstream is recomputed. Every request/response goes to
`ws.reviews` / `reviews.json` and the experiment log (through `tools_review._ask`); `finish` lists the thresholds,
excluded images and flat-field switch under "Reviewed by the scientist" (small edit in `tools.py`), and the methods
text says what was reviewed and changed.

## The same changes on a finished analysis (`revise.regate`, no model)

`CHANGE_HOOKS` / `CHANGE_TEXT` are registered by `tools_ihc_review.py`. Change dicts:

```json
{"kind": "cells_threshold", "target": "gfp", "threshold": 0.9}
{"kind": "cells_threshold", "target": "dab_pos", "threshold": {"S01": 0.3}}
{"kind": "cells_exclude", "target": "C08_field1", "images": ["C08_field1"], "reason": "debris"}
{"kind": "cells_flatfield", "target": "flatfield", "flatfield": false}
```

- `cells_threshold` edits every recorded `ihc_positive_cells` / `ihc_positive_combinations` call of that marker
  (`target` = marker channel or population name; `marker` is accepted as an alias of `target`).
- `cells_exclude` adds the images to the exclusions when `ihc_load` is replayed (so `ihc_summarize` and the tables
  leave them out).
- `cells_flatfield` sets `flatfield` on `ihc_load` (and `apply` on explicit `ihc_flatfield` calls).
- Version-note lines (`revise.change_line`): `"gfp positive threshold -> 0.9"`, `"excluded image(s) C08_field1"`,
  `"flat-field correction off"`.
- `tools_ihc_review.response_to_changes(response)` turns a `review_cells` response into this list, so the browser's
  "Adjust" on a finished image analysis can reuse the review editor. To build the editor for a finished run,
  replay its recipe (`ihc.replay(recipe["assays"]["ihc"], paths, store)`) and call
  `session.review_markers(excluded=recipe["excluded"])`: that returns the `markers` list of the request above.

## Figures and methods

- `figures.build` adds `ihc_transloc_dr_<channel>` (per-well ratio vs the dose in the sample conditions, one series
  per compound, zero-dose band, stored Z'), `ihc_images_<marker>` (representative images, lowest/middle/highest %
  positive, scale bar from the overlay's `um_per_px`; overlays are stored by `ihc_summarize` as
  `ihc/fig/representative/<marker>/<image>`), and per-sample `ihc_<channel>_transloc` results panels.
  The dose field is any condition key starting with `dose`/`conc`; the compound is `compound`/`drug`/`treatment`.
- `methods.py` (small edit): the flat-field sentence (only when one was applied; read from the
  `ihc/flatfield/...` artifacts), the translocation measurement, Z' with the Zhang 1999 reference, and the
  review outcome.

## Limitations to keep in mind for the UI

- The flat field is retrospective (estimated from the images). It needs many fields with cells spread over them
  (>= 8 per channel; 20+ is better). With few or very crowded fields it can learn the specimen instead of the
  illumination; the "evens the images out" check catches the clear cases only. No prospective reference image
  (uniform slide) input yet; no dark-frame image input (only a scalar `dark`).
- The fluorescence QC unevenness metric (`ihc.uneven_illumination`, the brightness of nuclear-stain pixels across a
  4x4 grid of tiles) also responds to stain and cell-density differences. On BBBC013 it fired on all 96 images, and
  the brightness range stayed at 48% even after the published flat field was applied. The auto mode's "does it even
  the images out" check is what keeps this from triggering useless corrections; the metric itself is not fixed yet.
- Division by the flat field does not remove an additive camera offset; give `dark` when the offset is large.
- The translocation ratio counts every segmented cell; non-expressing cells (ratio ~1 from autofluorescence) pull the
  median toward 1 when many cells do not express the reporter. There is no expression filter yet.
- The histogram is of per-cell values pooled per sample; % positive while dragging is approximate to one bin.
