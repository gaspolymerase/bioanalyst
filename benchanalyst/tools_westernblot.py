"""Agent tools for western blots (registered with the shared @tool registry).

The session lives in ws.assays["westernblot"]; every number a tool returns is stored as an artifact
(wb/<blot>/lane<k>/<target>/density, .../normalized, wb/sample/<label>/<target>/...) that the report
cites. Tools return compact JSON a text-only model can judge: lane positions and column signal, band
rows, heights against noise, saturation and findings, never pixels.

review_blot (interactive only, tools.INTERACTIVE_TOOLS) shows the scientist each blot with its lanes and
band boxes; their changes (lanes, band boxes, excluded lanes, background) are applied by rewriting the
session's recorded operations and replaying them. The same changes, as {"kind": "blot_lanes" | "blot_bands"
| "blot_exclude" | "blot_background", ...}, make a new version of a finished run without the model
(revise.regate, through the hook registered at the bottom of this file).
"""

import json

from .assays import westernblot as wbm
from .assays.westernblot import WbError, WesternBlotSession, find_images
from .tablecols import ColumnError, select_columns
from .tools import INTERACTIVE_TOOLS, ToolError, tool

LANES_DOC = {"type": "array", "items": {"type": "integer"}, "description": "lane numbers (default: all sample lanes)"}


def _sess(ws) -> WesternBlotSession:
    s = ws.assays.get("westernblot")
    if s is None:
        raise ToolError("call wb_load first")
    return s


def _run(ws, fn, *a, **kw):
    """Run a session op; push the findings it raised (or changed) to the workspace, return them with keys."""
    s = _sess(ws)
    before = {(f.code, tuple(f.samples), f.message) for f in s.findings}
    res = fn(*a, **kw)
    new = [f for f in s.findings if (f.code, tuple(f.samples), f.message) not in before]
    # findings the session withdrew (a band now detected, a lane re-fitted) leave the workspace too
    cur = {(f.code, tuple(f.samples)) for f in s.findings}
    ws.findings.items = [f for f in ws.findings.items
                         if not f.code.startswith("wb.") or (f.code, tuple(f.samples)) in cur]
    ws.findings.extend(new)
    if isinstance(res, dict):
        res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in new]
    return res


@tool("Load western blot images (TIFF 8/16-bit, PNG, JPG; all image files if none are named). Each image is one "
      "blot (or one exposure/channel of a membrane, or a total-protein stain image). Images with dark bands on a "
      "light background are detected and inverted so that more protein = larger value. Reports size, bit depth and "
      "its ceiling (for the saturation check), whether it was inverted, whether it looks like film, and the "
      "strongest band rows of each image. transform turns (90/180/270), deskews or crops a blot before lanes are "
      "found. A later call adds its images to those already loaded (an image loaded again under the same name "
      "replaces the earlier one and its results).",
      {"files": {"type": "array", "items": {"type": "string"}},
       "names": {"type": "object", "additionalProperties": {"type": "string"},
                 "description": "{file: blot name} (default: the file name without extension)"},
       "inverted": {"type": "string", "enum": ["auto", "true", "false"],
                    "description": "'auto' (default), 'true' (dark bands on light) or 'false'"},
       "channel": {"type": "string", "description": "for colour/multichannel files: 0-based channel number or "
                   "red/green/blue (e.g. one colour of a two-colour fluorescent scan)"},
       "imaging": {"type": "string", "enum": ["auto", "film", "digital"],
                   "description": "'film' for X-ray film scans (nonlinear response: flagged as semi-quantitative, "
                   "flat-topped bands reported), 'digital' for CCD/CMOS imagers and laser scanners; 'auto' (default) "
                   "treats 8-bit images with dark bands on a light background as film"},
       "transform": {"type": "object", "additionalProperties": {"type": "object"},
                     "description": "{blot: {\"rotate\": 90|180|270 (clockwise), \"deskew\": \"auto\" or degrees "
                     "clockwise, \"crop\": [x0, y0, x1, y1] px of the turned image}}: turn a film scanned sideways, "
                     "level tilted bands, cut out one membrane or strip; applied after loading, before lanes"}})
def wb_load(ws, files=None, names=None, inverted="auto", channel=None, imaging="auto", transform=None):
    if files:
        paths = [ws.data_path(f) for f in files]
    else:
        paths = find_images(ws.data_dir)
    if not paths:
        raise ToolError("no image files (.tif .tiff .png .jpg .jpeg .bmp) in the data directory")
    if isinstance(inverted, str) and inverted.lower() in ("true", "false"):
        inverted = inverted.lower() == "true"
    # a later wb_load call adds to the blots already loaded (one session, as the recipe replays it), so images of one
    # figure loaded one by one are compared (wb.transform_inconsistent); a blot loaded again under its name replaces
    # the earlier one and its results
    s = ws.assays.get("westernblot")
    earlier = list(s.blots) if s is not None else []
    if s is None:
        s = WesternBlotSession(ws.store)
        ws.assays["westernblot"] = s
    res = _run(ws, s.load, paths, names=names, inverted=inverted, channel=channel, imaging=imaging)
    if earlier:
        res["loaded_before"] = earlier
    if transform:
        if isinstance(transform, str):
            try:
                transform = json.loads(transform)
            except ValueError:
                raise ToolError("transform is {blot: {rotate, deskew, crop}}") from None
        done = []
        for blot, t in transform.items():
            if not isinstance(t, dict) or set(t) - {"rotate", "deskew", "crop"}:
                raise ToolError(f"transform for {blot!r} is {{rotate, deskew, crop}}; got {t!r}")
            r = _run(ws, s.transform, blot, **t)
            res["findings"] += r.pop("findings", [])
            done.append(r)
        res["transformed"] = done
        res["blots"] = s.describe()["blots"]
        cur = {(f.code, tuple(f.samples), f.message) for f in s.findings}     # a set checked after every transform
        res["findings"] = [f for f in res["findings"] if (f["code"], tuple(f["samples"]), f["message"]) in cur]
    return res


@tool("Find the lanes of a blot from its column intensity profile, fitted to a regular lane grid. Give n_lanes "
      "(count every lane, ladder included) when the sheet states it: an empty lane then keeps its place. Or give "
      "lane_boundaries [[x0, x1], ...] in pixels, or lanes_from=<other blot> for another image of the same membrane "
      "and size (a reprobe or the loading-control channel: detect lanes on the image with the strongest, most even "
      "bands, usually the loading control, and copy them). Without rows the profile is taken over the image's band "
      "rows (the row showing the most lanes), and without n_lanes the lanes are the regular comb that explains the "
      "clear peaks. lane_labels names the lanes left to right (sample names). "
      "exclude_lanes keeps lanes in place but leaves them out of quantification. Returns each lane's columns and its "
      "column signal relative to the median lane (near 0 = empty lane), and the image's band rows.",
      {"blot": {"type": "string"}, "n_lanes": {"type": "integer"},
       "lane_boundaries": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
       "lanes_from": {"type": "string"},
       "rows": {"type": "array", "items": {"type": "integer"}, "description": "[top, bottom] rows to build the "
                "column profile from (default: the band rows)"},
       "lane_labels": {"type": "array", "items": {"type": "string"}},
       "width_frac": {"type": "number", "description": "fraction of the lane spacing integrated (default 0.8)"},
       "exclude_lanes": {"type": "array", "items": {"type": "integer"},
                         "description": "lanes not quantified (torn lane, bubble, wrong sample)"},
       "exclude_reason": {"type": "string"}},
      ["blot"])
def wb_detect_lanes(ws, blot, n_lanes=None, lane_boundaries=None, lanes_from=None, rows=None, lane_labels=None,
                    width_frac=0.8, exclude_lanes=None, exclude_reason=None):
    return _run(ws, _sess(ws).detect_lanes, blot, n_lanes=n_lanes, lane_boundaries=lane_boundaries,
                lanes_from=lanes_from, rows=rows, lane_labels=lane_labels, width_frac=width_frac,
                exclude_lanes=exclude_lanes, exclude_reason=exclude_reason)


@tool("Calibrate molecular weight from a ladder lane: the ladder's bands are matched to sizes_kda (largest first, top "
      "of the gel) and log10(MW) is fitted against the row. Then wb_detect_bands can take mw_kda. The ladder lane "
      "is left out of quantification.",
      {"blot": {"type": "string"}, "lane": {"type": "integer"},
       "sizes_kda": {"type": "array", "items": {"type": "number"}},
       "rows": {"type": "array", "items": {"type": "integer"}}}, ["blot", "lane", "sizes_kda"])
def wb_ladder(ws, blot, lane, sizes_kda, rows=None):
    return _run(ws, _sess(ws).ladder, blot, lane, sizes_kda, rows=rows)


@tool("Locate one protein's band in every lane: within rows=[top, bottom], around position (a row) +- window px, at "
      "mw_kda (after wb_ladder), or, with none of these, around the image's single strong band row (else the band "
      "row found in most lanes, a warning finding). The band is "
      "followed lane by lane (smiling gels). Reports per lane whether a band is present (height over noise), its "
      "row and the rows integrated. Findings: missing band, empty lane, smiling/skewed bands.",
      {"blot": {"type": "string"}, "target": {"type": "string", "description": "protein name, e.g. pAKT or GAPDH"},
       "rows": {"type": "array", "items": {"type": "integer"}},
       "position": {"type": "integer"}, "window": {"type": "integer", "description": "half-window in px (default 20)"},
       "mw_kda": {"type": "number"}, "lanes": LANES_DOC,
       "boxes": {"type": "object", "additionalProperties": {"type": "array", "items": {"type": "number"}},
                 "description": "band boxes set by hand {lane: [x0, y0, x1, y1]} in image px (x1, y1 exclusive); "
                 "normally they come from the scientist's review"}}, ["blot", "target"])
def wb_detect_bands(ws, blot, target, rows=None, position=None, window=None, mw_kda=None, lanes=None, boxes=None):
    return _run(ws, _sess(ws).detect_bands, blot, target, rows=rows, position=position, window=window,
                mw_kda=mw_kda, lanes=lanes, boxes=boxes)


@tool("Integrated density of a target's bands: background subtracted per lane, then the band's pixels summed. "
      "background: 'rolling_ball' (default; radius_px defaults to 1.5 x the band FWHM), 'linear' baseline under the "
      "band, 'border_median' (LI-COR Image Studio's median background: the median of a border_px-wide border, "
      "default 3, outside the band box on its top/bottom, left/right = lane edges, or all sides; use it to match "
      "Image Studio, with the segments the lab uses) or 'none'. Bands with more than max_saturated_pct of their "
      "pixels at the bit-depth ceiling or the image maximum are refused (saturated: block finding, no density). "
      "Stored as wb/<blot>/lane<k>/<target>/density.",
      {"blot": {"type": "string"}, "target": {"type": "string"},
       "background": {"type": "string", "enum": ["rolling_ball", "linear", "border_median", "none"]},
       "radius_px": {"type": "integer"}, "max_saturated_pct": {"type": "number"},
       "border_px": {"type": "integer", "description": "border_median: border width in px (default 3)"},
       "border_segments": {"type": "string", "enum": ["top_bottom", "left_right", "all"],
                           "description": "border_median: which sides of the box (default top_bottom)"}},
      ["blot", "target"])
def wb_quantify(ws, blot, target, background="rolling_ball", radius_px=None, max_saturated_pct=1.0, border_px=3,
                border_segments="top_bottom"):
    return _run(ws, _sess(ws).quantify, blot, target, background=background, radius_px=radius_px,
                max_saturated_pct=max_saturated_pct, border_px=border_px, border_segments=border_segments)


@tool("Total-protein normalization, step 1: measure a total-protein image of the same membrane (REVERT 700, "
      "stain-free, Ponceau S, Coomassie) per whole lane. Give target_blot (the image whose lanes and bands you "
      "quantified): its lanes are registered onto this image (the offset that puts the most stain inside them; two "
      "scans usually sit some px apart), or give offset_px, or detect lanes on this image first (then lanes are "
      "matched by number and checked). The lane box spans the stained rows (or rows=[top, bottom]); its background "
      "is the median of a 3-px border on top/bottom (Image Studio's whole-lane setting). Factor = lane total protein "
      "/ mean over the lanes measured (default: the lanes the target has bands in). Then call wb_normalize with "
      "loading_blot=<this image>, loading='total_protein'. Findings: uneven total protein, saturated stain, lanes "
      "that do not line up or are cut off, a lane far off the median (wb.tp_factor_extreme). register=true drops "
      "lanes detected on this image and registers the target's lanes instead (prefer it when the two images differ "
      "in width).",
      {"blot": {"type": "string", "description": "the total-protein image"},
       "target_blot": {"type": "string"},
       "offset_px": {"type": "number", "description": "total-protein column = target column + offset_px"},
       "rows": {"type": "array", "items": {"type": "integer"}},
       "lanes": LANES_DOC,
       "background": {"type": "string", "enum": ["border_median", "none"]},
       "border_px": {"type": "integer"},
       "border_segments": {"type": "string", "enum": ["top_bottom", "left_right", "all"]},
       "lane_boundaries": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
       "exclude_lanes": {"type": "array", "items": {"type": "integer"}},
       "exclude_reason": {"type": "string"},
       "register": {"type": "boolean", "description": "register target_blot's lanes onto this image, ignoring lanes "
                                                      "detected on it"}}, ["blot"])
def wb_total_protein(ws, blot, target_blot=None, offset_px=None, rows=None, lanes=None, background="border_median",
                     border_px=3, border_segments="top_bottom", lane_boundaries=None, exclude_lanes=None,
                     exclude_reason=None, register=False):
    if isinstance(register, str):
        register = register.strip().lower() in ("true", "1", "yes")
    return _run(ws, _sess(ws).total_protein, blot, target_blot=target_blot, offset_px=offset_px, rows=rows,
                lanes=lanes, background=background, border_px=border_px, border_segments=border_segments,
                lane_boundaries=lane_boundaries, exclude_lanes=exclude_lanes, exclude_reason=exclude_reason,
                register=register)


@tool("Linear range from a loading (dilution) series on a blot: give loads {lane: amount loaded} for the series "
      "lanes (at least 3) of a quantified target (or target='total_protein' after wb_total_protein). Fits signal vs "
      "load; the linear range is the widest run of consecutive loads with R^2 >= 0.98 and every point within 15% of "
      "the line. Bands of that target on this blot (and on apply_to blots of the same exposure) above or below the "
      "signal of the range are flagged (wb.outside_linear_range). Stored as wb/<blot>/<target>/linear_range/...",
      {"blot": {"type": "string"}, "target": {"type": "string"},
       "loads": {"type": "object", "additionalProperties": {"type": "number"}},
       "unit": {"type": "string", "description": "default ug"},
       "apply_to": {"type": "array", "items": {"type": "string"}}}, ["blot", "target", "loads"])
def wb_linear_range(ws, blot, target, loads, unit="ug", apply_to=None):
    return _run(ws, _sess(ws).linear_range, blot, target, loads, unit=unit, apply_to=apply_to)


@tool("Normalize a target lane by lane to its loading control (a band: target density / loading-control density; "
      "or loading='total_protein' with loading_blot = the total-protein image after wb_total_protein: target density "
      "/ lane total protein) and express it relative to the control lane(s) (control = 1). Target and loading "
      "control may be on one image or two images of the same membrane (lanes matched by number). Lanes with a "
      "saturated or missing band are not normalized; when no control lane is usable, the unsaturated lanes' ratios "
      "are still stored (wb/<blot>/lane<k>/<target>/ratio, not relative to a control) with the saturated lanes "
      "marked (wb.no_usable_control). When every lane has a saturated band, every lane gets status 'saturated', no "
      "ratio is stored and one finding (wb.all_bands_saturated) states why: report that sentence, no ratios. "
      "Stored as wb/<target_blot>/lane<k>/<target>/normalized. "
      "Finding: uneven loading (loading control varies more than 2x).",
      {"target_blot": {"type": "string"}, "target": {"type": "string"},
       "loading_blot": {"type": "string"}, "loading": {"type": "string", "description": "loading-control name, or "
                                                       "'total_protein'"},
       "control_lanes": {"type": "array", "items": {"type": "integer"}, "description": "default [1]"},
       "lanes": LANES_DOC,
       "lane_offset": {"type": "integer", "description": "pair target lane k with loading lane k + lane_offset (two "
                       "strips of one scan with lanes found across both, e.g. target strip lanes 1-4 and loading "
                       "strip lanes 5-8: 4); default 0"}}, ["target_blot", "target", "loading_blot", "loading"])
def wb_normalize(ws, target_blot, target, loading_blot, loading, control_lanes=None, lanes=None, lane_offset=0):
    return _run(ws, _sess(ws).normalize, target_blot, target, loading_blot, loading,
                control_lanes=control_lanes or [1], lanes=lanes, lane_offset=lane_offset)


@tool("Summarize normalized values per sample (lane label) across blots. The unit of replication is the biological "
      "sample (an independent lysate); lanes and blots that re-run one lysate are technical. Without replicate: a "
      "blot is one replicate; lanes of one sample on the same blot are averaged first. With replicate (a condition "
      "field naming each label's biological replicate, e.g. 'subject', or {\"<blot>/lane<k>\" | label | "
      "\"lane<k>\": replicate}): each replicate's lanes, then its blots, are averaged first and the label's mean, SD "
      "and n are over biological replicates. Stored as wb/sample/<label>/<target>/normalized, n_blots, sd (n_bio "
      "with replicate) and per replicate wb/bio/<replicate>/<target>/normalized. Finding wb.blots_as_replicates: "
      "blots or lanes of one biological sample counted as replicates.",
      {"target": {"type": "string"},
       "replicate": {"description": "a condition field (e.g. 'subject') or {lane or label: biological replicate}"}})
def wb_summarize(ws, target=None, replicate=None):
    s = _sess(ws)
    reps = _replicate_map(ws, s, replicate)
    res = _run(ws, s.summarize, target=target, excluded=ws.excluded, replicates=reps)
    before = {(f.code, tuple(f.samples), f.message) for f in s.findings}
    s.check_replicate_unit(ws.conditions, ws.__dict__.get("stats_tests"))
    new = [f for f in s.findings if (f.code, tuple(f.samples), f.message) not in before]
    ws.findings.items = [f for f in ws.findings.items if f.code != "wb.blots_as_replicates"
                         or any(g.code == f.code and g.samples == f.samples for g in s.findings)]
    ws.findings.extend(new)
    res.setdefault("findings", []).extend(f.to_dict() | {"key": ws.findings.key(f)} for f in new)
    return res


def _replicate_map(ws, s, replicate):
    """The replicate argument as {lane key or label: biological replicate}: a dict as given, or a condition field
    looked up for each lane label (conditions keyed by label or <blot>/lane<k>)."""
    if replicate in (None, "", {}):
        return None
    if isinstance(replicate, str) and replicate.strip().startswith("{"):
        replicate = json.loads(replicate)
    if isinstance(replicate, dict):
        return {str(k): str(v) for k, v in replicate.items()}
    field = str(replicate).strip()
    out = {}
    for key, c in (ws.conditions or {}).items():
        v = next((v for k, v in c.items() if k.lower() == field.lower()), None)
        if v not in (None, ""):
            out[str(key)] = str(v)
    labels = {lab for b in s.blots.values() for lab in b.labels.values() if lab}
    if not out or not (set(out) & (labels | {f"{b}/lane{k}" for b, bl in s.blots.items() for k in bl.labels})):
        raise ToolError(f"no recorded condition gives {field!r} for the lane labels ({sorted(labels)[:10]}); record "
                        "it with record_conditions (keyed by lane label) or give {lane or label: replicate}")
    return out


COLUMNS_SCHEMA = {"anyOf": [{"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "object"}]}},
                             {"type": "object", "additionalProperties": {"type": "string"}}],
                  "description": 'output columns in order: table columns, or {"output name": "column"}; '
                                 '"col|first", "col|round:N", {"col": "const:X"}'}


def column_spec(columns):
    """The columns argument as tablecols takes it: a list of names / {out: field} dicts (a dict alone, a JSON string or
    a comma-separated string are accepted too)."""
    if isinstance(columns, str):
        t = columns.strip()
        if t[:1] in "{[":
            try:
                columns = json.loads(t)
            except ValueError:
                raise ToolError(f"columns is not valid JSON: {t[:80]}") from None
        else:
            columns = [c.strip() for c in t.split(",") if c.strip()]
    if isinstance(columns, dict):
        return [columns]
    return list(columns or [])


@tool("Write a results table to a CSV: what='lanes' (one row per normalized lane: blot, lane, label, target, "
      "loading, target_density, loading_density, ratio_raw, target_over_loading (relative to control), status; "
      "tp_factor with total-protein normalization), 'bands' (every band found, normalized or not), 'samples' "
      "(after wb_summarize) or 'replicates' (one row per biological replicate, after wb_summarize replicate=). "
      "columns: the output columns in order, each a table column (case-insensitive), "
      '{"output name": "column"} to rename (e.g. {"relative_pakt": "target_over_loading"}), or a reshape: '
      '"col|first" / |last / |count, "col|round:N", |mul:X, |map:a=b;c=d (relabel), {"col": "const:X"}. '
      'Excluded lanes (exclude_samples with '
      "'lane3' or '<blot>/lane3') keep their row with empty values.",
      {"filename": {"type": "string"}, "what": {"type": "string", "enum": ["lanes", "bands", "samples", "replicates"]},
       "target": {"type": "string"}, "columns": COLUMNS_SCHEMA}, ["filename"])
def wb_write_table(ws, filename, what="lanes", target=None, columns=None):
    s = _sess(ws)
    if what == "lanes":
        df = s.lanes_table(target, ws.excluded)
    elif what == "bands":
        df = s.bands_table()
    elif what == "samples":
        if s.summary is None:
            raise ToolError("call wb_summarize first")
        df = s.summary
    elif what == "replicates":
        if getattr(s, "replicates", None) is None:
            raise ToolError("call wb_summarize with replicate= first")
        df = s.replicates
    else:
        raise ToolError("what is 'lanes', 'bands', 'samples' or 'replicates'")
    try:
        df = select_columns(df, list(df.columns), column_spec(columns), what=f"the {what} table")
    except ColumnError as e:
        raise ToolError(str(e)) from None
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    head = df.head(30).astype(object).where(df.head(30).notna(), None).to_dict("records")
    return {"wrote": p.name, "rows": len(df), "columns": list(df.columns), "rows_preview": head}


# ------------------------------------------------------------------ review
REVIEW_HELP = ("Approve, or drag lane edges, move or resize band boxes, exclude lanes, or choose another background "
               "(rolling ball, linear, border median with its width and sides), or reject with a comment. "
               "Coordinates are image pixels (x1, y1 exclusive); the PNG is scaled by image.scale.")
RESPONSE_FORMAT = {"decision": "approve | adjust | reject",
                   "lanes": {"<blot>": [[0, 0]]},
                   "bands": {"<blot>": {"<target>": {"<lane>": [0, 0, 0, 0]}}},
                   "background": {"<blot>": {"method": "rolling_ball | linear | border_median | none",
                                             "target": "(optional)", "radius_px": None, "border_px": 3,
                                             "border_segments": "top_bottom | left_right | all"}},
                   "exclude_lanes": {"<blot>": [0]},
                   "comment": ""}


def apply_review_changes(ws, changes):
    """Rewrite the session's operations with the changes and replay them into a fresh session (same store).
    Returns (new session, keys applied). On failure the old analysis is restored and a ToolError raised."""
    s = _sess(ws)
    ops, applied = wbm.rewrite_ops(s.ops, changes)
    paths = [b.path for b in s.blots.values()]
    old_ops = [dict(o) for o in s.ops]

    def _replay(op_list):
        for aid in [a for a in ws.store.items if a.startswith("wb/")]:
            ws.store.items.pop(aid)
        ws.store.save()
        return wbm.replay({"ops": op_list}, paths, ws.store, figures=True)

    try:
        new = _replay(ops)
    except (WbError, ValueError, KeyError) as e:
        restored = _replay([{k: v for k, v in o.items() if not k.startswith("_")} for o in old_ops])
        ws.assays["westernblot"] = restored
        raise ToolError(f"the review's changes could not be applied ({e}); the analysis is unchanged") from None
    ws.assays["westernblot"] = new
    ws.findings.items = [f for f in ws.findings.items if not f.code.startswith("wb.")]
    ws.findings.extend(list(new.findings))
    return new, applied


@tool("Show the scientist each blot for review (western blot): the image with the lanes and band boxes drawn, "
      "per band the raw, background and net values and flags (saturated, tilted, missing, weak), the background "
      "method and the normalized values. They may approve, move lane edges or band boxes, exclude lanes, change the "
      "background, or reject. Call it after quantifying (and normalizing), before writing tables or the report. The "
      "harness applies their changes and re-quantifies everything downstream; use the new values. Their decision "
      "is final: do not undo it.",
      {"note": {"type": "string", "description": "what you want them to check, in one or two sentences"},
       "blots": {"type": "array", "items": {"type": "string"}, "description": "default: every blot"}})
def review_blot(ws, note="", blots=None):
    from .tools_review import NO_REVIEWER, _ask
    s = _sess(ws)
    if not s.bands:
        raise ToolError("no bands to review yet (wb_detect_bands, wb_quantify first)")
    names = [s.blot(b).name for b in blots] if blots else None
    request = {"kind": "blot", "title": "Check the blots", "note": note, "blots": s.review_payload(names),
               "normalized": s.normalized_summary(), "help": REVIEW_HELP, "response_format": RESPONSE_FORMAT}
    request, response = _ask(ws, request)
    if response is None:
        return {"decision": None, "instruction": NO_REVIEWER}
    out = {"decision": response["decision"], "comment": response.get("comment")}
    if response["decision"] == "adjust":
        try:
            changes = wbm.changes_from_response(response)
        except WbError as e:
            raise ToolError(str(e)) from None
        if not changes:
            out["instruction"] = "No change was given; treat it as approved. Continue."
            return out
        new, applied = apply_review_changes(ws, changes)
        from .tools_review import note_applied
        note_applied(ws, [c for c in changes if wbm.change_key(c) in applied])
        missing = [wbm.change_key(c) for c in changes if wbm.change_key(c) not in applied]
        out["changes"] = changes
        out["applied"] = [wbm.change_text(c) for c in changes if wbm.change_key(c) in applied]
        if missing:
            out["not_applied"] = missing
        payload = new.review_payload(names)
        out["now"] = {"normalized": new.normalized_summary(),
                      "bands": {e["blot"]: {t: {k: {"net": v["net"], "status": v["status"], "flags": v["flags"]}
                                                for k, v in tv["bands"].items()}
                                            for t, tv in e["targets"].items()} for e in payload}}
        out["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in new.findings]
        out["instruction"] = ("The scientist's changes are applied and every band, normalization and summary after them "
                              "is recomputed (artifact IDs are the same, values are new). Rewrite tables and the report "
                              "from the new values; mention the review in the report.")
    elif response["decision"] == "reject":
        out["instruction"] = ("The scientist rejected the blot analysis. Read their comment, redo the steps it is about "
                              "(lanes, bands, background), and call review_blot again.")
    else:
        out["instruction"] = "Approved as it is. Continue; mention in the report that the blots were reviewed."
    return out


INTERACTIVE_TOOLS.add("review_blot")


def blot_review_for_run(run_dir, tmp_dir):
    """The review payload of a finished run (for the editor on 'Adjust'): its recorded western blot operations
    replayed on its files into tmp_dir. Image paths in the payload are relative to tmp_dir (returned as "root")."""
    import json
    from pathlib import Path
    from .artifacts import ArtifactStore
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "meta.json").read_text())
    rec = json.loads((run_dir / "recipe.json").read_text())
    wb_rec = (rec.get("assays") or {}).get("westernblot")
    if not wb_rec or not wb_rec.get("ops"):
        raise ValueError("this analysis has no western blot steps")
    s = wbm.replay(wb_rec, meta["data_dir"], ArtifactStore(tmp_dir), figures=True)
    return {"root": str(tmp_dir), "blots": s.review_payload(), "normalized": s.normalized_summary(),
            "response_format": RESPONSE_FORMAT}


# ------------------------------------------------------------------ new versions without the model (revise.regate)
def _regate_hook(ws, name, args, changes):
    if not name.startswith("wb_"):
        return None
    return wbm.apply_changes_to_call(name, args, changes)


def _register_revise():
    from . import revise
    revise.SKIP_ON_REPLAY.add("review_blot")
    if _regate_hook not in revise.CHANGE_HOOKS:
        revise.CHANGE_HOOKS.append(_regate_hook)
    for k in wbm.CHANGE_KINDS:
        revise.CHANGE_TEXT[k] = wbm.change_text


_register_revise()
