# Integrating the western blot additions

This branch adds total-protein normalization, the linear range, film handling, Image Studio's background and an
interactive blot review to the western blot module. This file lists what exists now and what the integrator
still has to add in the files this branch did not touch (`agent.py`, `web.py`, `settings.py`, `library.py`,
`desktop/`). `revise.py` and `tools_review.py` are unchanged too: the western blot code registers itself with them.

## What exists now

- `assays/westernblot.py`
  - Background `border_median` in `quantify(..., background="border_median", border_px=3,
    border_segments="top_bottom" | "left_right" | "all")`. This is LI-COR Image Studio's "Median" background:
    the median of a border just outside the box, subtracted from every box pixel. On the public LI-COR data it
    reproduces Image Studio's Signal exactly. `left_right` is the lane-edge median (the gaps between lanes).
    Module function: `border_median(img, x0, x1, y0, y1, width, segments)`.
  - `total_protein(blot, target_blot=None, offset_px=None, rows=None, lanes=None, background="border_median",
    border_px=3, border_segments="top_bottom", lane_boundaries=None, exclude_lanes=None, exclude_reason=None)`
    measures the whole-lane total-protein signal per lane, from the box sum minus the border median. Lanes come
    from one of four sources:
    1. `lane_boundaries`;
    2. the target's lanes moved by `offset_px`;
    3. the target's lanes registered onto the stain image (`register_lanes`: the offset with the most stain inside
       the lanes);
    4. lanes already detected on the stain image, matched by number and checked.

    Factor = lane signal / mean over the lanes measured. `normalize(..., loading_blot=<tp image>,
    loading="total_protein")` then divides target density by lane total protein and expresses it relative to the
    control lanes. Stored IDs: `wb/<tp>/lane<k>/total_protein/{signal,factor,saturated_pct}`,
    `wb/<tp>/total_protein` (table), `wb/<tp>/total_protein/max_over_min`,
    `wb/<target>/lane<k>/<t>/tp_normalized_signal`, and the usual `.../ratio` and `.../normalized`. Findings:
    `wb.uneven_total_protein` (warn, factor outside 0.67-1.5), `wb.tp_saturated` (block, that lane is not
    normalized), `wb.tp_lane_mismatch` (warn: lane count or positions disagree, or the registration is ambiguous).
  - `linear_range(blot, target, loads={lane: amount}, unit="ug", r2_min=0.98, max_dev=0.15, apply_to=None)` fits
    signal against load. `target` can be a band target or `"total_protein"`. The range is the widest run of
    consecutive loads with R^2 >= 0.98 and every point within 15% of the line. Stored:
    `wb/<blot>/<t>/linear_range/{r2,min_load,max_load,slope,min_signal,max_signal}` and the figure
    `wb/<blot>/<t>/fig/linear_range`. Findings: `wb.outside_linear_range` (warn, per band above or below the
    range, on this blot and the `apply_to` blots), `wb.series_nonlinear` (info), `wb.no_linear_range` (warn).
  - Film handling: `load(..., imaging="auto" | "film" | "digital")`. An 8-bit image with dark bands on a light
    background is film-like and raises `wb.film_nonlinear` (warn). On film blots `quantify` reports flat-topped
    bands as `wb.flat_top` (warn). Other 8-bit images get `wb.eight_bit` (info).
  - Review support:
    - `load` stores a display copy of every blot as `wb/<blot>/image` (grey PNG, bands dark, at most 1600 px on
      the long side; provenance holds `scale`, `width_px`, `height_px`).
    - `detect_lanes` takes `exclude_lanes` and `exclude_reason`. Excluded lanes keep their place, are not
      quantified, and show as `excluded: <reason>` in the lanes table.
    - `detect_bands` takes `boxes={lane: [x0, y0, x1, y1]}` (hand-set boxes).
    - `review_payload()`, `normalized_summary()`, `changes_from_response()`, `apply_changes_to_call()`,
      `rewrite_ops()`, `change_text()` and `CHANGE_KINDS` build the review and apply its changes.
    - New tables for the figure and the browser: `wb/<blot>/lanes` and `wb/<blot>/ladder`. The
      `wb/<blot>/<t>/bands` table gains `top, bottom, x0, x1, raw, background_total, set_by_hand`.
  - `methods_text` describes all of the above.
- `tools_westernblot.py`
  - New tools: `wb_total_protein` and `wb_linear_range`.
  - New arguments: `imaging` on `wb_load`; `exclude_lanes` and `exclude_reason` on `wb_detect_lanes`; `boxes` on
    `wb_detect_bands`; `border_px` and `border_segments` on `wb_quantify`.
  - The interactive tool `review_blot`, added to `tools.INTERACTIVE_TOOLS` and `revise.SKIP_ON_REPLAY`.
  - Regate support registered on import: a `revise.CHANGE_HOOKS` hook and `revise.CHANGE_TEXT` entries.
  - `blot_review_for_run(run_dir, tmp_dir)`: the review payload of a finished run, for the editor.
- `figures.westernblot_panels`: one panel per normalized target, id `wb_blot_<blot>_<target>`. Left: the band
  strip cropped from the stored image, with lane labels on top, kDa marks from the ladder, and the
  loading-control strip or the total-protein lanes below. Right: normalized values per lane (dotted line at 1).
  Added to `build()`.
- `synth_westernblot.make_blot(..., total_protein=True, tp_offset=N, film=True)` adds a separately scanned
  REVERT-like image and a film response. Tests: `tests/test_westernblot_tp_review.py` (15 tests).
- Public validation: `eval/public_validation/westernblot_tp_public.py`; results in `eval/PUBLIC-VALIDATION.md`
  section 3b.

## The review: request and response (for the browser)

Coordinates are always **image pixels of the analyzed image**. `x1` and `y1` are exclusive (pixel edges): lane
`[x0, x1]` covers columns `x0 .. x1-1`, and a band box `[x0, y0, x1, y1]` covers rows `y0 .. y1-1`. The PNG at
`image.path` (relative to the run directory) is the display copy, scaled by `image.scale`
(display px = image px x scale; 1.0 unless the image is over 1600 px). The browser should draw lanes and boxes
over the PNG, let the scientist drag lane edges, move or resize boxes, tick lanes to exclude, and pick the
background method, then send the response.

### Request (`ws.review_handler(request)`, `kind: "blot"`)

Filled example from a synthetic run (`make_blot(seed=1, plant=["saturated_band"], total_protein=True,
tp_offset=8)`), trimmed to 3 lanes / 3 bands:

```json
{
 "id": "r1", "t": 1795495158.7, "kind": "blot", "title": "Check the blots",
 "note": "lane 4 looks saturated",
 "blots": [
  {
   "blot": "blot1_pAKT", "file": "blot1_pAKT.tif", "width_px": 348, "height_px": 310,
   "image": {"path": "artifacts/wb__blot1_pAKT__image.png", "scale": 1.0,
             "display_width_px": 348, "display_height_px": 310},
   "inverted": false, "film_like": false,
   "lanes": [
    {"lane": 1, "label": "control", "x0": 34, "x1": 63, "role": "sample", "excluded": null},
    {"lane": 2, "label": "S1", "x0": 70, "x1": 98, "role": "sample", "excluded": null},
    {"lane": 3, "label": "S2", "x0": 106, "x1": 134, "role": "sample", "excluded": null}
   ],
   "ladder": null,
   "targets": {
    "pakt": {
     "window": [105, 177],
     "background": {"method": "rolling_ball", "radius_px": 16, "border_px": null, "border_segments": null},
     "bands": {
      "1": {"box": [34, 126, 63, 157], "row": 141, "detected": true, "status": "ok",
            "raw": 6380515.0, "background": 3926222.59, "net": 2454292.41, "saturated_pct": 0.0,
            "density_id": "wb/blot1_pAKT/lane1/pakt/density", "flags": []},
      "2": {"box": [70, 126, 98, 157], "row": 141, "detected": true, "status": "saturated",
            "raw": 23686486.0, "background": 3968793.37, "net": null, "saturated_pct": 19.355,
            "density_id": null, "flags": ["saturated"]},
      "3": {"box": [106, 126, 134, 157], "row": 141, "detected": true, "status": "ok",
            "raw": 8714713.0, "background": 3891128.87, "net": 4823584.13, "saturated_pct": 0.0,
            "density_id": "wb/blot1_pAKT/lane3/pakt/density", "flags": []}
     },
     "flags": []
    }
   },
   "total_protein": null,
   "flags": ["wb.uneven_lane_spacing"]
  },
  {
   "blot": "blot1_TP", "file": "blot1_TP.tif", "width_px": 376, "height_px": 310,
   "image": {"path": "artifacts/wb__blot1_TP__image.png", "scale": 1.0,
             "display_width_px": 376, "display_height_px": 310},
   "inverted": false, "film_like": false,
   "lanes": [{"lane": 1, "label": "control", "x0": 42, "x1": 71, "role": "sample", "excluded": null}],
   "ladder": null, "targets": {},
   "total_protein": {
    "target_blot": "blot1_pAKT",
    "registration": {"source": "lane registration (whole-lane signal)", "dx": 8.0, "ambiguity": 0.884, "r": null},
    "rows": [35, 301],
    "background": {"method": "border_median", "border_px": 3, "border_segments": "top_bottom"},
    "lanes": {
     "1": {"box": [42, 35, 71, 301], "raw": 86486336.0, "background": 34689858.0, "net": 51796478.0,
           "factor": 1.0272, "status": "ok", "flags": []}
    }
   },
   "flags": []
  }
 ],
 "normalized": [
  {"target": "blot1_pAKT:pakt", "loading": "blot1_TP:total_protein",
   "lanes": {"1": {"normalized": 1.0, "status": "ok"},
             "2": {"normalized": null, "status": "refused: saturated target"},
             "3": {"normalized": 2.3579, "status": "ok"}}}
 ],
 "help": "Approve, or drag lane edges, move or resize band boxes, exclude lanes, ...",
 "response_format": {"decision": "approve | adjust | reject", "lanes": {"<blot>": [[0, 0]]}, "...": "..."}
}
```

Field notes:
- `raw` = box sum, `background` = background summed over the box (raw - net), `net` = the stored density (null
  when the band is refused).
- `flags` per band, a subset of `saturated`, `missing` (not detected), `tilted` (part of a smile/skew, more than
  3 px off the median row), `low_signal`, `flat_top` (film), `outside_linear_range` and `set_by_hand`. Per total-protein lane: `saturated`, `uneven`.
- `ladder` (when fitted): `{"lane": 1, "bands": [{"row": 37, "kda": 250}, ...]}`, for drawing MW marks.
- Blot-level `flags` and target-level `flags` are finding codes on that blot or target.

### Response

```json
{
 "decision": "adjust",
 "lanes":  {"blot1_GAPDH": [[33, 64], [69, 99], [105, 135], [141, 171], [177, 207], [213, 243], [249, 279], [285, 315]]},
 "bands":  {"blot1_pAKT": {"pakt": {"3": [104, 135, 129, 150]}}},
 "background": {"blot1_pAKT": {"method": "border_median", "border_px": 3, "border_segments": "top_bottom"}},
 "exclude_lanes": {"blot1_pAKT": [6]},
 "comment": "bubble over lane 6"
}
```

- Every key except `decision` is optional. `decision` is `approve`, `adjust` or `reject`.
- `lanes` lists **all** lanes of that blot, left to right. Changing the lanes of a blot also changes the blots
  that copied them (`lanes_from`). For a total-protein image whose lanes were registered, it replaces the
  registration.
- `bands` targets may be written as typed (`"pAKT"`) or cleaned (`"pakt"`). Lanes not named keep their detected
  box. A hand-set box counts as a detected band.
- `background` is either per blot (`{blot: {...}}`, with an optional `"target"` to change one target only;
  `"target": "total_protein"` changes the whole-lane background) or one dict with `"method"` that applies to
  every blot. `radius_px` applies to the rolling ball; `border_px` and `border_segments` to the border median.
- `exclude_lanes` uses `comment` as the reason. Excluding a control lane makes normalization impossible: the
  tool returns an error and restores the previous analysis.

### Tool result to the model (after `adjust`)

```json
{
 "decision": "adjust", "comment": "bubble over lane 6",
 "changes": [
  {"kind": "blot_bands", "blot": "blot1_pAKT", "target": "pakt", "boxes": {"3": [104.0, 135.0, 129.0, 150.0]},
   "key": "blot_bands:blot1_pAKT/pakt"},
  {"kind": "blot_exclude", "blot": "blot1_pAKT", "lanes": [6], "reason": "bubble over lane 6",
   "key": "blot_exclude:blot1_pAKT"},
  {"kind": "blot_background", "blot": "blot1_pAKT", "method": "border_median", "border_px": 3,
   "border_segments": "top_bottom", "key": "blot_background:blot1_pAKT"}
 ],
 "applied": ["blot1_pAKT pakt: band boxes set by hand in lane(s) 3",
             "blot1_pAKT: lane(s) 6 excluded (bubble over lane 6)",
             "blot1_pAKT: background border_median, border 3 px top_bottom"],
 "now": {"normalized": [{"target": "blot1_pAKT:pakt", "loading": "blot1_TP:total_protein",
                         "lanes": {"5": {"normalized": 2.171, "status": "ok"},
                                   "6": {"normalized": null, "status": "excluded: bubble over lane 6"}}}],
         "bands": {"blot1_pAKT": {"pakt": {"3": {"net": 3419290.0, "status": "ok", "flags": ["set_by_hand"]}}}}},
 "findings": ["... every wb finding now open, with keys ..."],
 "instruction": "The scientist's changes are applied and every band, normalization and summary after them is recomputed ..."
}
```

How changes are applied: the session's recorded operations are rewritten (`rewrite_ops`) and replayed into a fresh
session on the same files and the same store. All `wb/` artifacts are dropped first, so nothing stale (such as
an excluded lane's density) survives. Artifact IDs stay the same.

## CHANGE kinds (`revise.regate`, "Adjust" on a finished run)

`review_blot` returns the scientist's edits as `changes`. The same dicts can be sent to `revise.regate(src_run,
out_dir, changes)` (the web's `POST /api/runs/{id}/regate` with `{"changes": [...]}`). They are applied to the
agent's recorded `wb_*` tool calls by the hook registered in `tools_westernblot.py`.

| kind | fields | applied to |
|---|---|---|
| `blot_lanes` | `blot`, `lanes: [[x0, x1], ...]` | every `wb_detect_lanes` / `wb_total_protein` call for that blot: sets `lane_boundaries` (drops `n_lanes`, `rows`, `offset_px`; keeps `lane_labels` and `lanes_from` for labels) |
| `blot_bands` | `blot`, `target`, `boxes: {lane: [x0, y0, x1, y1]}` | every `wb_detect_bands` call for that blot and target: merges into `boxes` |
| `blot_exclude` | `blot`, `lanes: [k, ...]`, `reason` | every `wb_detect_lanes` / `wb_total_protein` call for that blot: adds to `exclude_lanes` |
| `blot_background` | `blot` (or `"*"`), optional `target`, `method`, `radius_px`, `border_px`, `border_segments` | every `wb_quantify` call for that blot (and target), and `wb_total_protein` when `method` is `border_median`/`none` and `target` is unset or `total_protein` |

`key` is optional. Without it, regate's rule (`kind:target-or-blot`) is used. A change that matches no recorded
call is reported in `meta["errors"]` (`no recorded gate named ['blot_exclude:nope'] to change`; the wording is
regate's). `CHANGE_TEXT` gives the version-note line (`change_text`). **The web side must keep the review's
`changes`.** `review_blot` is skipped on replay (as `review_gates` is), so a regate of a run that had a review
loses those edits unless the web passes them again with the new ones. For the editor of a finished run, call
`tools_westernblot.blot_review_for_run(run_dir, tmp_dir)`. It returns `{"root": tmp_dir, "blots": [...],
"normalized": [...], "response_format": {...}}` in the request format above. Image paths are relative to `root`.

## What the integrator should add

### agent.py (system-prompt advice for western blots)

Suggested text:

> Western blots: when the sheet or the files include a total-protein image (REVERT, stain-free, Ponceau S,
> Coomassie; often a separate scan of the same membrane), normalize to total protein: quantify the target, then
> `wb_total_protein(blot=<stain image>, target_blot=<target image>)` (it registers the lanes; check
> `registration.dx` and any `wb.tp_lane_mismatch`), then `wb_normalize(..., loading_blot=<stain image>,
> loading="total_protein")`. Prefer total protein over a housekeeping band when both exist. If the sheet names
> loads for a dilution or loading series, call `wb_linear_range` with `{lane: amount}` and report bands outside
> the range. If the lab quantifies in Image Studio, or the sheet asks to match it, use
> `background="border_median"` with the lab's segments (Image Studio's default band setting is width 3; lanes
> use top/bottom). Film scans (`film_like` true, `wb.film_nonlinear`) are semi-quantitative: say so in the report
> and do not over-interpret fold changes above ~3x. With someone present, call `review_blot` after quantifying and
> normalizing and before writing tables or the report; use the values it returns.

### settings.py (pins)

| key | assay | label | type | tool / arg | notes |
|---|---|---|---|---|---|
| `wb.background` | westernblot | Background subtraction | choice `rolling_ball, linear, border_median, none` | `wb_quantify` / `background` | **update the existing choices** (add `border_median`) |
| `wb.border_px` | westernblot | Border width (median background) | integer 1-20, unit px | `wb_quantify` / `border_px` | Image Studio default 3 |
| `wb.border_segments` | westernblot | Border sides (median background) | choice `top_bottom, left_right, all` | `wb_quantify` / `border_segments` | |
| `wb.tp_border_segments` | westernblot | Total-protein border sides | choice `top_bottom, left_right, all` | `wb_total_protein` / `border_segments` | LI-COR whole-lane default top_bottom |
| `wb.imaging` | westernblot | Imaging | choice `auto, film, digital` | `wb_load` / `imaging` | |
| `wb.linear_range_unit` | westernblot | Loading unit | text | `wb_linear_range` / `unit` | default ug |

### web.py / desktop (browser)

- Render `kind == "blot"` review requests: each blot's PNG with lane rectangles (dashed grey for excluded,
  green for the ladder), band boxes per target (red = `saturated`, orange = `missing`, dotted = `set_by_hand`),
  total-protein lane boxes (purple), a table of raw / background / net per band, a background selector, and
  lane-exclusion ticks. Send the response format above.
- Keep the review's `changes` for later regates, and use `blot_review_for_run` for "Adjust" on a finished run.
- The final-figure editor gets the new panel id `wb_blot_<blot>_<target>`. Its labels (`title`, `ylabel`) are
  editable like other panels.

### library.py / workflows.py

No change needed. `workflows.WB_KEYS` could add `border_px`, `border_segments` and `imaging` if workflows should
carry them.

## Limitations

- **Boxes are axis-aligned.** A tilted lane is followed per band (each lane's band row), but the whole-lane
  total-protein box is a straight rectangle. Image Studio's rotated whole-lane shapes therefore differ by up to
  8% on single lanes (public data).
- **Automatic whole-lane rows can stop short.** The row span (lanes above the gaps by 2% of the maximum) stopped
  30-35 rows short of the authors' shapes where the membrane below the lanes is stained. Give `rows` when the
  scientist draws whole lanes from well to dye front.
- **Registration needs an extra stained lane, or the image edge, to break the periodicity.** Registration takes the
  offset that puts the most stain inside the lanes. A blot whose stain image has more equally loaded lanes than
  the target, with no extra lane, can be ambiguous; then `wb.tp_lane_mismatch` (ambiguity > 0.97) asks for
  `offset_px`. It is not tested on stain-free gels (UV-activated whole gel images), Ponceau or Coomassie: no
  public paired data was found.
- **Film handling is detection and warning, not correction.** There is no H&D-curve linearization, and the film
  checks are tested only on synthetic film. No public film blot with published densitometry was found.
- **The linear-range fit is plain.** It has no weighting and needs at least 3 loads; on the public series the
  module's ranges are reported, not compared (no published values for that blot).
- **Band boxes in the review cover one target at a time.** A box moved off its lane's columns is quantified there
  as given. The border median then uses the border around the moved box.
