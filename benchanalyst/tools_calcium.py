"""Agent tools for calcium imaging (registered with the shared @tool registry).

The session lives in ws.assays["calcium"]; every number a tool returns is stored as an artifact (calcium/<movie>/...,
calcium/sample/<sample>/...) that the report cites. review_calcium (interactive runs only) shows the scientist the ROI
image to accept or remove ROIs and to confirm the trace parameters; the harness applies the answer by re-running the
steps after ROI detection with the changed arguments, and the same changes on a finished analysis ("Adjust",
revise.regate, no model) are dicts with a kind:

    {"kind": "calcium_rois",   "target": "<movie>", "remove": ["roi003", ...], "restore": ["roi007", ...]}
    {"kind": "calcium_params", "target": "params", "params": {"neuropil_r": 0.8, "baseline_window_s": 60, ...}}
"""

import re

import pandas as pd

from . import tools as T          # before revise: tools pulls in the assay tool modules that register with revise
from . import revise
from .assays.calcium import CalciumError, CalciumSession, find_movies
from .tools import INTERACTIVE_TOOLS, ToolError, tool

MAX_DETAIL = 12
IMAGES_DOC = {"type": "array", "items": {"type": "string"}, "description": "movie names (default: all)"}
TRACE_PARAMS = ("neuropil_r", "baseline_window_s", "baseline_percentile")
EVENT_PARAMS = ("threshold_mad", "min_duration_s")
KINDS = ("calcium_rois", "calcium_params")
LABEL_NAME = re.compile(r"(label|mask|rois?)(s)?([_\-. ]|$)", re.I)


def _sess(ws) -> CalciumSession:
    s = ws.assays.get("calcium")
    if s is None:
        raise ToolError("call calcium_load first")
    return s


def _run(ws, fn, *a, **kw):
    """Run a session op; push the findings it raised to the workspace and return them with keys."""
    s = _sess(ws)
    before = {(f.code, tuple(f.samples), f.message) for f in s.findings}
    try:
        res = fn(*a, **kw)
    except CalciumError as e:
        raise ToolError(str(e)) from None
    new = [f for f in s.findings if (f.code, tuple(f.samples), f.message) not in before]
    ws.findings.extend(new)
    if isinstance(res, dict):
        res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in new]
    return res


def _trim(res, keep):
    mv = res.get("movies")
    if isinstance(mv, list) and len(mv) > MAX_DETAIL:
        res["movies"] = [{k: r.get(k) for k in keep if k in r} for r in mv]
        res["note"] = (f"{len(mv)} movies: per-movie detail trimmed to {keep}; the full values are artifacts "
                       "(list_artifacts prefix calcium/<movie>/)")
    return res


def _movie_files(ws):
    out = []
    for p in find_movies(ws.data_dir):
        if LABEL_NAME.search(p.stem) and p.suffix.lower() in (".tif", ".tiff", ".png"):
            continue                                       # a label image or ROI mask, not a movie
        out.append(p)
    return out


@tool("Load calcium-imaging movies (all TIFF movies in the data folder if none are named): OME-TIFF / ImageJ "
      "hyperstacks with a time axis (TYX, TCYX), ScanImage TIFFs, plain multi-page TIFFs (pages read as frames; the "
      "result says so), or one file per frame (<movie>_t0001.tif, image00001.tiff, or frame_pattern). Frames are read "
      "memory-mapped or in chunks; large movies can be cut (frame_range, crop) or binned (spatial_bin, temporal_bin) "
      "and are binned automatically past ~1.5 GB. The frame rate comes from frame_rate_hz (give it from the sheet "
      "when the files lack it) or the metadata; without one no event rates or kinetics are reported. Two channels "
      "named 340/380 (or ratio_channels) analyse a Fura-2 ratio. Findings: no frame rate, few frames, pages assumed "
      "to be frames, duplicated movies, frame-rate conflicts, missing frame files.",
      {"files": {"type": "array", "items": {"type": "string"}},
       "frame_rate_hz": {"type": "number", "description": "frames per second (overrides the metadata)"},
       "pixel_size_um": {"type": "number"},
       "channel": {"type": "string", "description": "the indicator channel when the movie has several"},
       "channel_names": {"type": "array", "items": {"type": "string"}},
       "ratio_channels": {"type": "array", "items": {"type": "string"},
                          "description": "[numerator, denominator] for ratio dyes, e.g. ['340', '380']"},
       "sample_map": {"type": "object", "additionalProperties": {"type": "string"},
                      "description": "{file or movie name: sample (animal, slice or culture)}"},
       "pages_are": {"type": "string", "enum": ["frames"],
                     "description": "read z planes / unnamed pages as frames (a movie saved as a stack)"},
       "frame_pattern": {"type": "string", "description": "regex with named groups movie and t for per-frame files"},
       "spatial_bin": {"type": "integer"}, "temporal_bin": {"type": "integer"},
       "frame_range": {"type": "array", "items": {"type": "integer"}, "description": "[first, last] frame, 0-based"},
       "crop": {"type": "array", "items": {"type": "integer"}, "description": "[y0, y1, x0, x1] px"},
       "max_frames": {"type": "integer"}, "bit_depth": {"type": "integer"},
       "offset": {"type": "number", "description": "camera dark level subtracted before dF/F (default 0)"}})
def calcium_load(ws, files=None, frame_rate_hz=None, pixel_size_um=None, channel=None, channel_names=None,
                 ratio_channels=None, sample_map=None, pages_are=None, frame_pattern=None, spatial_bin=None,
                 temporal_bin=None, frame_range=None, crop=None, max_frames=None, bit_depth=None, offset=None):
    paths = [ws.data_path(f) for f in files] if files else _movie_files(ws)
    if not paths:
        raise ToolError("no TIFF movies or frame files in the data directory")
    s = CalciumSession(ws.store, ws.data_dir)
    ws.assays["calcium"] = s
    res = _run(ws, s.load, paths, frame_rate_hz=frame_rate_hz, channel=channel, channel_names=channel_names,
               ratio_channels=ratio_channels, pixel_size_um=pixel_size_um, sample_map=sample_map, pages_are=pages_are,
               frame_pattern=frame_pattern, spatial_bin=spatial_bin, temporal_bin=temporal_bin,
               frame_range=frame_range, crop=crop, max_frames=max_frames, bit_depth=bit_depth, offset=offset or 0.0)
    return _trim(res, ["movie", "sample", "frames", "frame_rate_hz"])


@tool("Rigid motion correction of the loaded movies by subpixel phase cross-correlation against a reference averaged "
      "over the most stable segment (or reference_frames). Reports per movie the largest shift and displacement, "
      "abrupt jumps, and frames with residual motion after correction (z motion or non-rigid deformation); per-frame "
      "shifts are stored (calcium/<movie>/motion/shifts). Frames are compared at cell scale with the vignetting and "
      "frame edges taken out (one-photon movies register on vessels and texture); a frame with a weak correlation peak "
      "is registered as the mean of its neighbours, else checked against its neighbours' shifts. Findings: large or "
      "abrupt motion, residual motion, motion_unreliable (most frames could not be placed: the movie is left "
      "uncorrected). Run it before calcium_detect_rois.",
      {"images": IMAGES_DOC,
       "reference_frames": {"type": "array", "items": {"type": "integer"}, "description": "[first, last] frame"},
       "max_shift_px": {"type": "number", "description": "larger estimated shifts count as failed (default 1/4 frame)"}})
def calcium_motion_correct(ws, images=None, reference_frames=None, max_shift_px=None):
    s = _sess(ws)
    return _trim(_run(ws, s.motion_correct, images=images, reference_frames=reference_frames,
                      max_shift_px=max_shift_px), ["movie", "max_shift_px", "n_residual_motion_frames"])


@tool("Find regions of interest (cells) in the movies. method 'auto' (default): 'cellpose' when cellpose 4 and its "
      "model are on this computer, else 'correlation' (the method used is recorded). 'cellpose': Cellpose-SAM on the "
      "mean and correlation images at the stated diameter; finds cells by shape, silent ones too (on Neurofinder "
      "00.00 development data about twice the annotated cells of 'correlation', and more of the active ones); "
      "downloads its model (about 1.2 GB) once if missing. 'correlation' (active cells): seeds where a "
      "soma-sized disk's pixels share activity beyond what the surrounding neuropil carries (each pixel's partial "
      "correlation with its disk, the ring around taken out; a Laplacian of Gaussian matched to the diameter, peaks "
      "above 3.5 robust SD), watershed, each ROI cut at 0.3 of its peak within 0.75 cell diameters, size filter "
      "0.25-2.5 x a disk of the diameter; on a one-photon movie (miniscope, wide-field) 'correlation' instead seeds "
      "as CNMF-E/Minian do: frames band-passed against the smooth background, peaks of peak-to-noise ratio x local "
      "correlation above the 99.5th percentile of the same on the movie's negative excursions (the null), "
      "out-of-focus seeds dropped, correlated neighbours merged ('auto' uses it when the modality is stated or the "
      "sheet says one-photon); 'mean': local blobs on the mean image, cut at half-maximum (dye-loaded or silent "
      "cells); 'labels': the scientist's label image or ImageJ ROI set (label_file); "
      "'grid' (grid_px tiles) or 'whole_field' for cultures with synchronous activity. Give the soma diameter "
      "(cell_diameter_um with a pixel size, else cell_diameter_px). Each ROI gets shape measures and flags (small, "
      "large, elongated, irregular, no_soma_in_mean_image). modality: 'auto' (default: from the sheet, else the images), "
      "'one_photon' (miniscope, wide-field: no soma or neuropil flags, which mislabel real cells there) or "
      "'two_photon'. Findings: ROIs that may not be cells (a heuristic: check them, then remove those that are not "
      "cells with calcium_traces remove_rois, or acknowledge why they are kept), no ROIs. Stores calcium/<movie>/rois "
      "and a figure of the ROIs on the mean and correlation images.",
      {"method": {"type": "string", "enum": ["auto", "cellpose", "correlation", "mean", "labels", "grid",
                                             "whole_field"]},
       "cell_diameter_um": {"type": "number"}, "cell_diameter_px": {"type": "number"},
       "threshold": {"type": "string", "description": "'auto' (median + 3 robust SD) or a number of robust SDs "
                     "(one-photon 'correlation': 'auto' = the null's 99.5th percentile, a number = robust SDs "
                     "above the null's median)"},
       "label_file": {"type": "string", "description": "label image (TIFF/PNG/NPY) or ImageJ ROI set (.zip/.roi)"},
       "grid_px": {"type": "integer"}, "min_area_px": {"type": "number"}, "max_area_px": {"type": "number"},
       "modality": {"type": "string", "enum": ["auto", "one_photon", "two_photon"]},
       "images": IMAGES_DOC})
def calcium_detect_rois(ws, method="auto", cell_diameter_um=None, cell_diameter_px=None, threshold="auto",
                        label_file=None, grid_px=None, min_area_px=None, max_area_px=None, images=None,
                        modality="auto"):
    s = _sess(ws)
    if label_file:
        ws.data_path(label_file)
    return _trim(_run(ws, s.detect_rois, method=method, cell_diameter_um=cell_diameter_um,
                      cell_diameter_px=cell_diameter_px, threshold=threshold, label_file=label_file, grid_px=grid_px,
                      min_area_px=min_area_px, max_area_px=max_area_px, images=images, modality=modality),
                 ["movie", "rois", "flagged_not_cells"])


@tool("Extract fluorescence traces and dF/F: mean F per ROI minus neuropil_r (default 0.7) x the mean of a neuropil "
      "ring around it (2 px outside the ROI to one diameter further, no ROI pixels); ratio mode for 340/380 movies. "
      "Baseline F0: a rolling baseline_percentile (default 10) over baseline_window_s (default 30 s), or the mean over "
      "baseline_period=[start, end] (s). dF/F = (F - F0) / F0. remove_rois: 'flagged' (the ROIs flagged as not cells), "
      "a list of ROI ids, or {movie: [ids]}. Findings: photobleaching (% lost, exponential fit), neuropil "
      "contamination, saturated ROIs, focus drift, movie too short for the baseline window, non-positive baselines. "
      "Stores calcium/<movie>/noise_dff_median, bleach_pct, focus_change_pct and the per-ROI table.",
      {"neuropil_r": {"type": "number"}, "baseline": {"type": "string", "enum": ["rolling", "period"]},
       "baseline_window_s": {"type": "number"}, "baseline_percentile": {"type": "number"},
       "baseline_window_frames": {"type": "integer", "description": "the window in frames (movies without a rate)"},
       "baseline_period": {"type": "array", "items": {"type": "number"}, "description": "[start, end] s"},
       "remove_rois": {"description": "'flagged', [ids] or {movie: [ids]}"},
       "images": IMAGES_DOC})
def calcium_traces(ws, neuropil_r=0.7, baseline="rolling", baseline_window_s=30.0, baseline_percentile=10.0,
                   baseline_window_frames=None, baseline_period=None, remove_rois=None, images=None):
    s = _sess(ws)
    return _trim(_run(ws, s.traces, neuropil_r=neuropil_r, baseline=baseline, baseline_window_s=baseline_window_s,
                      baseline_window_frames=baseline_window_frames, baseline_percentile=baseline_percentile,
                      baseline_period=baseline_period, remove_rois=remove_rois, images=images),
                 ["movie", "rois_used", "bleach_pct"])


@tool("Detect calcium events in dF/F: peaks of the lightly smoothed trace more than threshold_mad (default 3) robust "
      "SDs of the noise above the median and above the preceding trough, at least min_duration_s (default 0.2 s) "
      "wide. Per event amplitude, rise 10-90%, decay half-time and tau; per ROI rate (events/min), median amplitude and "
      "SNR; per movie the fraction of active ROIs, mean event rate, amplitude, kinetics (only with a frame rate). "
      "Active: the ROI's largest event exceeds what 95% of soma-sized background sites (away from every ROI, "
      "analysed the same way) reach, since neuropil alone gives many of them an event (calcium/<movie>/"
      "active_level_sigma); with too few sites or in ratio mode, at least one event (a finding says so). "
      "Findings: low SNR. Stores calcium/<movie>/event_rate_per_min_mean, fraction_active_pct, amplitude_dff_median, "
      "rise_s_median, decay_half_s_median, the event table and dF/F trace / heatmap figures.",
      {"threshold_mad": {"type": "number"}, "min_duration_s": {"type": "number"},
       "min_duration_frames": {"type": "integer"}, "images": IMAGES_DOC})
def calcium_events(ws, threshold_mad=3.0, min_duration_s=0.2, min_duration_frames=None, images=None):
    s = _sess(ws)
    return _trim(_run(ws, s.events, threshold_mad=threshold_mad, min_duration_s=min_duration_s,
                      min_duration_frames=min_duration_frames, images=images),
                 ["movie", "events", "fraction_active_pct", "event_rate_per_min_mean"])


@tool("Stimulus-aligned responses when the sheet gives stimulus times: peri-stimulus dF/F per ROI (pre_s before to "
      "post_s after), response = mean over response_s after minus mean over pre_s before; responders by a stated test "
      "('auto': one-sided Wilcoxon signed-rank over trials with Benjamini-Hochberg FDR across ROIs for 6+ trials, else "
      "trial-averaged response > 3 SD of the baseline). stim_times_s: a list for every movie or {movie: [s]}; or "
      "stim_frames; or stim_file (CSV with time_s and optionally movie). Stores calcium/<movie>/stim/responders_pct, "
      "response_dff_mean, the test text and a peri-stimulus figure.",
      {"stim_times_s": {"description": "[t, ...] in s, or {movie: [t, ...]}"},
       "stim_frames": {"description": "[frame, ...] or {movie: [frame, ...]}"},
       "stim_file": {"type": "string"}, "pre_s": {"type": "number"}, "post_s": {"type": "number"},
       "response_s": {"description": "response window end in s (or [start, end])"},
       "test": {"type": "string", "enum": ["auto", "wilcoxon", "zscore"]}, "images": IMAGES_DOC})
def calcium_stimulus(ws, stim_times_s=None, stim_frames=None, stim_file=None, pre_s=2.0, post_s=5.0, response_s=None,
                     test="auto", images=None):
    s = _sess(ws)
    if stim_file:
        ws.data_path(stim_file)
    return _trim(_run(ws, s.stimulus, stim_times_s=stim_times_s, stim_frames=stim_frames, stim_file=stim_file,
                      pre_s=pre_s, post_s=post_s, response_s=response_s, test=test, images=images),
                 ["movie", "trials", "responders_pct"])


@tool("Synchrony: mean pairwise Pearson correlation of dF/F (all ROI pairs and pairs >= 2 diameters apart) and "
      "network bursts (runs of frames with at least burst_fraction of the ROIs in an event, default 0.5): count, rate, "
      "participation, inter-burst interval mean and CV. Stores calcium/<movie>/sync/...",
      {"burst_fraction": {"type": "number"}, "min_burst_s": {"type": "number"}, "images": IMAGES_DOC})
def calcium_synchrony(ws, burst_fraction=0.5, min_burst_s=None, images=None):
    s = _sess(ws)
    return _trim(_run(ws, s.synchrony, burst_fraction=burst_fraction, min_burst_s=min_burst_s, images=images),
                 ["movie", "corr_mean", "bursts"])


@tool("Aggregate per sample: ROIs are averaged within each movie, then movies within each sample (the sample, i.e. "
      "animal, slice or culture, is the replicate, never the cell). Stored as calcium/sample/<sample>/<metric> (e.g. "
      "event_rate_per_min_mean, fraction_active_pct, amplitude_dff_median, stim_responders_pct, "
      "sync_burst_rate_per_min); use these in compare_groups (value_id calcium/sample/{sample}/<metric>). group_by a "
      "condition field also averages samples per group. Excluded movies/samples are left out.",
      {"group_by": {"type": "string", "description": "'sample' (default) or a condition field"}})
def calcium_summarize(ws, group_by="sample"):
    s = _sess(ws)
    return _run(ws, s.summarize, group_by=group_by, excluded=ws.excluded, conditions=ws.conditions)


@tool("Write a calcium table to a CSV: what='movies' (one row per movie), 'samples', 'groups' (after "
      "calcium_summarize with group_by), 'rois' (one row per ROI with its measures and flags), 'events' (one row per "
      "event) or 'dff' (frames x ROIs of one movie, give movie). columns gives the sheet's columns in order: a list of "
      "table columns (any case), {\"sheet name\": \"table column\"} to rename, \"column|first\" / |last / |count / "
      "|round:N to reshape, |mul:X / |div:X to rescale, |map:a=b;c=d to relabel, {\"col\": \"const:X\"} for a "
      "constant.",
      {"filename": {"type": "string"},
       "what": {"type": "string", "enum": ["movies", "samples", "groups", "rois", "events", "dff"]},
       "movie": {"type": "string"},
       "columns": {"type": ["array", "object"],
                   "description": "[\"roi\", {\"area\": \"area_px\"}, \"wells|first\"] or {output: table column}"}},
      ["filename", "what"])
def calcium_write_table(ws, filename, what, movie=None, columns=None):
    s = _sess(ws)
    if what == "movies":
        df = s.movie_table(ws.excluded)
    elif what in ("samples", "groups"):
        group_by = (s.summary or {}).get("group_by") or "sample"
        if what == "groups" and group_by == "sample":
            raise ToolError("call calcium_summarize with group_by=<condition field> first")
        _run(ws, s.summarize, group_by=group_by, excluded=ws.excluded, conditions=ws.conditions)
        df = s.summary["samples"] if what == "samples" else s.summary["groups"]
        if what == "samples":
            df = df.drop(columns=["group"], errors="ignore")
    elif what == "rois":
        try:
            df = s.roi_table(ws.excluded)
        except CalciumError as e:
            raise ToolError(str(e)) from None
    elif what == "events":
        try:
            df = s.event_table()
        except CalciumError as e:
            raise ToolError(str(e)) from None
        if ws.excluded:
            df = df[[not s.is_excluded(n, ws.excluded) for n in df["movie"]]]
    elif what == "dff":
        names = s._names([movie] if movie else None)
        if len(names) != 1:
            raise ToolError(f"give movie= one of {names}")
        m = s.movies[names[0]]
        if m.tr is None:
            raise ToolError("no traces yet; call calcium_traces")
        df = pd.DataFrame(m.tr["dff"], columns=list(m.rois.roi))
        df.insert(0, "time_s" if m.frame_rate_hz else "frame", m.time())
    else:
        raise ToolError("what is 'movies', 'samples', 'groups', 'rois', 'events' or 'dff'")
    if columns:
        from .tablecols import ColumnError, select_columns
        spec = [columns] if isinstance(columns, dict) else list(columns) if isinstance(columns, (list, tuple)) \
            else [columns]
        try:
            out = select_columns(df, list(df.columns), spec, what=f"the {what} table")
        except ColumnError as e:
            raise ToolError(str(e)) from None
        if "excluded" in df.columns and "excluded" not in out.columns and (df["excluded"].astype(str) != "").any():
            out["excluded"] = df["excluded"].reset_index(drop=True).to_numpy()
        df = out
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    head = df.head(30).where(df.head(30).notna(), None).to_dict("records") if what in ("movies", "samples", "groups") \
        else []
    return {"wrote": p.name, "rows": len(df), "columns": list(df.columns)[:60], "rows_preview": head}


# ------------------------------------------------------------------ review (interactive runs)
def _rerun_tail(ws, s, ops):
    """Run the steps after the last ROI detection again with `ops` (the movies and ROIs stay as they are)."""
    k = max([i for i, o in enumerate(ops) if o["op"] in ("load", "motion_correct", "detect_rois")], default=-1)
    s.ops = list(ops[:k + 1])
    before = {(f.code, tuple(f.samples), f.message) for f in s.findings}
    for op in ops[k + 1:]:
        kw = {a: b for a, b in op.items() if a != "op"}
        try:
            getattr(s, op["op"])(**kw)
        except CalciumError as e:
            raise ToolError(f"re-running {op['op']} with the changes failed: {e}") from None
    ws.findings.extend([f for f in s.findings if (f.code, tuple(f.samples), f.message) not in before])


def merged_removal(s, spec, remove=None, restore=None):
    """The removal spec as explicit ids per movie ({movie: [ids]}) with `remove` added and `restore` taken out."""
    out = {}
    for n, m in s.movies.items():
        if m.rois is None:
            continue
        cur = set(s._removal(m, spec)) if spec not in (None, "", [], {}) else set()
        cur |= {str(x) for x in (remove or {}).get(n, [])}
        cur -= {str(x) for x in (restore or {}).get(n, [])}
        if cur:
            out[n] = sorted(cur)
    return out


def apply_changes(ws, s, remove=None, restore=None, params=None):
    """New ops: the last traces call with the merged removals and trace parameters, the last events call with the
    event parameters. Returns the ops (unchanged object when nothing changed)."""
    import copy
    ops = copy.deepcopy(s.ops)
    tr = next((o for o in reversed(ops) if o["op"] == "traces"), None)
    ev = next((o for o in reversed(ops) if o["op"] == "events"), None)
    if tr is None:
        raise ToolError("no traces yet (calcium_traces) to apply the review to")
    changed = False
    if remove or restore:
        tr["remove_rois"] = merged_removal(s, tr.get("remove_rois"), remove, restore) or None
        changed = True
    for k, v in (params or {}).items():
        if v is None or v == "":
            continue
        if k in TRACE_PARAMS:
            tr[k] = float(v)
            changed = True
        elif k in EVENT_PARAMS:
            if ev is None:
                raise ToolError("no events yet (calcium_events) to change their parameters")
            ev[k] = float(v)
            changed = True
        else:
            raise ToolError(f"unknown parameter {k!r}; parameters are {list(TRACE_PARAMS + EVENT_PARAMS)}")
    return ops if changed else s.ops


def response_to_changes(response):
    out = []
    rem = (response or {}).get("remove_rois") or {}
    res = (response or {}).get("restore_rois") or {}
    for mv in sorted(set(rem) | set(res)):
        out.append({"kind": "calcium_rois", "target": str(mv), "remove": [str(x) for x in rem.get(mv, [])],
                    "restore": [str(x) for x in res.get(mv, [])]})
    params = {k: v for k, v in ((response or {}).get("params") or {}).items() if v not in (None, "")}
    if params:
        out.append({"kind": "calcium_params", "target": "params", "params": params})
    return out


@tool("Show the scientist the ROIs for review: per movie the mean and correlation images with the ROI outlines (flagged "
      "ROIs marked), each ROI's flags, SNR and event rate, and the trace parameters (neuropil r, baseline window and "
      "percentile, event threshold, minimum duration). They may approve, remove or restore ROIs, change the "
      "parameters, or reject. Call it after calcium_events (and calcium_stimulus/synchrony if used) and before "
      "calcium_summarize, outputs or the report. The harness applies their changes and recomputes every trace, event "
      "and summary; use the values that come back. Their decision is final.",
      {"note": {"type": "string", "description": "what you want them to check, in one or two sentences"}})
def review_calcium(ws, note=""):
    from .tools_review import NO_REVIEWER, _ask, note_applied
    s = _sess(ws)
    payload = s.review_payload(ws.out_dir, prefix="review/calcium")
    if not payload["movies"]:
        raise ToolError("no ROIs to review yet (calcium_detect_rois)")
    request = {"kind": "calcium", "title": "Check the ROIs and the trace parameters", "note": note, **payload,
               "help": "Click an ROI to remove it (click again to keep it); flagged ROIs are orange. Change a parameter "
                       "only if you know the acquisition calls for it. Approve, apply your changes, or reject with a "
                       "comment."}
    request, response = _ask(ws, request)
    if response is None:
        return {"decision": None, "instruction": NO_REVIEWER}
    out = {"decision": response["decision"], "comment": response.get("comment")}
    if response["decision"] == "reject":
        out["instruction"] = ("The scientist rejected the ROIs or parameters. Read their comment, redo the steps it is "
                              "about (ROI detection, parameters), and call review_calcium again.")
        return out
    rem = {str(k): [str(x) for x in v] for k, v in (response.get("remove_rois") or {}).items()}
    res = {str(k): [str(x) for x in v] for k, v in (response.get("restore_rois") or {}).items()}
    params = response.get("params") or {}
    for mv in set(rem) | set(res):
        if mv not in s.movies:
            raise ToolError(f"no movie {mv!r}; movies are {list(s.movies)}")
        known = set(s.movies[mv].rois.roi)
        bad = [x for x in rem.get(mv, []) + res.get(mv, []) if x not in known]
        if bad:
            raise ToolError(f"{mv} has no ROI(s) {bad}")
    if response["decision"] != "adjust" or not (rem or res or params):
        out["instruction"] = "Approved as it is. Continue; mention in the report that the ROIs were reviewed."
        return out
    ops = apply_changes(ws, s, rem, res, params)
    if ops is not s.ops:
        _rerun_tail(ws, s, ops)
    applied = {k: v for k, v in (("removed", rem), ("restored", res), ("params", params)) if v}
    out["applied"] = applied
    note_applied(ws, response_to_changes({"remove_rois": rem, "restore_rois": res, "params": params}))
    out["now"] = [{"movie": n, "rois_used": int(s._used(m).sum()) if m.tr is not None else None,
                   "removed": sorted(m.removed)} for n, m in s.movies.items()]
    out["instruction"] = ("The scientist's changes are applied and every trace, event and summary after ROI detection "
                          "is recomputed. Use the new values; re-run calcium_summarize and rewrite outputs that depend "
                          "on them; mention the review in the report.")
    return out


# ------------------------------------------------------------- revise.regate (no model)
def change_hook(ws, name, args, changes):
    mine = [c for c in changes if c.get("kind") in KINDS]
    if not mine or name not in ("calcium_traces", "calcium_events"):
        return None
    new, keys = dict(args), set()
    s = ws.assays.get("calcium")
    for c in mine:
        k = revise._change_key(c)
        if c["kind"] == "calcium_rois" and name == "calcium_traces" and s is not None:
            mv = c.get("target")
            new["remove_rois"] = merged_removal(s, new.get("remove_rois"), {mv: c.get("remove") or []},
                                                {mv: c.get("restore") or []}) or None
            keys.add(k)
        elif c["kind"] == "calcium_params":
            p = c.get("params") or {}
            use = TRACE_PARAMS if name == "calcium_traces" else EVENT_PARAMS
            hit = {a: float(v) for a, v in p.items() if a in use and v not in (None, "")}
            if hit:
                new.update(hit)
                keys.add(k)
    return (new, keys) if keys else None


def _txt_rois(c):
    parts = []
    if c.get("remove"):
        parts.append("removed " + ", ".join(c["remove"]))
    if c.get("restore"):
        parts.append("kept " + ", ".join(c["restore"]))
    return f"{c.get('target')}: " + "; ".join(parts)


def review_present(ws):
    return "calcium" in ws.assays


def _register_with_revise():
    """Register the change hook, its texts and the review tool with revise. When revise is mid-import (revise ->
    tools -> this module) it is skipped here and revise calls it once complete. Idempotent."""
    if not hasattr(revise, "REVIEW_TOOLS"):
        return False
    if change_hook not in revise.CHANGE_HOOKS:
        revise.CHANGE_HOOKS.append(change_hook)
    revise.CHANGE_TEXT.update({
        "calcium_rois": _txt_rois,
        "calcium_params": lambda c: "calcium parameters " + ", ".join(f"{k} = {v}" for k, v in (c.get("params") or {}).items()),
    })
    revise.SKIP_ON_REPLAY.add("review_calcium")
    if not any(n == "review_calcium" for n, _ in revise.REVIEW_TOOLS):
        revise.REVIEW_TOOLS = tuple(revise.REVIEW_TOOLS) + (("review_calcium", review_present),)
    return True


_register_with_revise()
INTERACTIVE_TOOLS.add("review_calcium")
T.REVIEW_FOR = tuple(T.REVIEW_FOR) + (("review_calcium", "calcium", "calcium.review", review_present),)
