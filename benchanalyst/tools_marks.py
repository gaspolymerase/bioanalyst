"""Steps the scientist runs from the app, recorded like the agent's own calls so a new version, Adjust, reproduce.py
and workflows replay them (registered with the shared @tool registry; imported by tools_ihc3d):

    ihc3d_segment_marked   3-D objects from the scientist's + / − marks (assays/marks.py)
    ihc_segment_marked     the same on 2-D images
    render_movie           a publication movie of a z-stack or a time series (movie.py)

They are never offered to the model (tools.SCIENTIST_TOOLS): the marks are painted by a person, and a movie's angle
path and contrast are the person's choice. The model can suggest where marks would help (marks.suggest_marks, from
the automatic segmentation and its findings) but never paints them.
"""

import json
from pathlib import Path

import numpy as np

from . import tools as T
from .assays import marks as marks_mod
from .tools import ToolError, tool

MARKS_DOC = {"type": "array", "items": {"type": "object"},
             "description": "the scientist's marks: [{label: '+'|'-', kind: 'stroke'|'box', plane: 'xy'|'xz'|'yz', "
                            "index, points: [[u, v], ...], radius_um, stack}]"}
SCALES_DOC = {"type": "array", "items": {"type": "number"},
              "description": "feature scales in working voxels (default [1, 2, 4])"}
FEATURES_DOC = {"type": "array", "items": {"type": "string", "enum": list(marks_mod.FEATURES)},
                "description": "feature kinds (default all five)"}


def _sess3d(ws):
    s = ws.assays.get("ihc3d")
    if s is None:
        raise ToolError("call ihc3d_load first")
    return s


@tool("3-D segmentation from the scientist's + / − marks (painted in the app on any slice: strokes or boxes; + on "
      "objects, − on background or false objects). A random forest (fixed seed) on per-voxel Gaussian, LoG, DoG, "
      "gradient-magnitude and structure-tensor features at several scales (anisotropic for the voxel size) gives "
      "each voxel a probability of being inside an object; objects come from it with the 3-D object stage (each "
      "region's edge at its own half-maximum, distance transform, h-maxima seeds, watershed, size filter). Trained "
      "on the marked stacks, applied to every stack in images (default all). The labels replace the automatic ones "
      "(labels3d/<stack>.npz, ihc3d/<stack>/objects/...), so ihc3d_measure / ihc3d_positive / ihc3d_count_spots "
      "use them. start_from='automatic' corrects the automatic segmentation (its objects and background are weak "
      "examples; the marks win).",
      {"marks": MARKS_DOC, "channel": {"type": "string"}, "nucleus_diameter_um": {"type": "number"},
       "nucleus_diameter_px": {"type": "number"}, "probability_threshold": {"type": "number"},
       "start_from": {"type": "string", "enum": ["none", "automatic"]},
       "edges": {"type": "string", "enum": ["image", "probability"]},
       "scales": SCALES_DOC, "features": FEATURES_DOC, "n_trees": {"type": "integer"},
       "min_volume_um3": {"type": "number"}, "max_volume_um3": {"type": "number"},
       "images": {"type": "array", "items": {"type": "string"}, "description": "stacks to segment (default all)"}},
      ["marks"])
def ihc3d_segment_marked(ws, marks, channel=None, nucleus_diameter_um=None, nucleus_diameter_px=None,
                         probability_threshold=0.5, start_from="none", edges="image", scales=None, features=None,
                         n_trees=marks_mod.N_TREES, min_volume_um3=None, max_volume_um3=None, images=None):
    from .tools_ihc3d import _run, _trim
    s = _sess3d(ws)
    try:
        res = _trim(_run(ws, s.segment_marked, marks, channel=channel, nucleus_diameter_um=nucleus_diameter_um,
                         nucleus_diameter_px=nucleus_diameter_px, probability_threshold=probability_threshold,
                         start_from=start_from, edges=edges, scales=scales, features=features, n_trees=n_trees,
                         min_volume_um3=min_volume_um3, max_volume_um3=max_volume_um3, images=images),
                    ["stack", "count", "count_complete", "density_per_mm3"])
    except marks_mod.MarksError as e:
        raise ToolError(str(e)) from None
    # kept whole in the recorded trajectory (results are cut at 4000 characters there): the per-stack detail is
    # also stored as artifacts
    if len(json.dumps(res, default=str)) > 3600:
        keep = ("stack", "count", "count_complete", "cut_by_top_bottom", "density_per_mm3", "threshold_how", "ids")
        res["stacks"] = [{k: r.get(k) for k in keep if k in r} for r in res["stacks"]]
    return res


@tool("2-D nuclei from the scientist's + / − marks on the images (plane 'xy'): the same pixel classifier as "
      "ihc3d_segment_marked with 2-D features, objects by peaks of the distance transform and a watershed. Stored "
      "as the images' nuclei (ihc/<image>/nuclei/...), so positive cells, cell intensities and the rest use them.",
      {"marks": MARKS_DOC, "channel": {"type": "string"}, "nucleus_diameter_um": {"type": "number"},
       "nucleus_diameter_px": {"type": "number"}, "probability_threshold": {"type": "number"},
       "start_from": {"type": "string", "enum": ["none", "automatic"]},
       "edges": {"type": "string", "enum": ["image", "probability"]},
       "scales": SCALES_DOC, "features": FEATURES_DOC, "n_trees": {"type": "integer"},
       "images": {"type": "array", "items": {"type": "string"}}}, ["marks"])
def ihc_segment_marked(ws, marks, channel=None, nucleus_diameter_um=None, nucleus_diameter_px=None,
                       probability_threshold=0.5, start_from="none", edges="image", scales=None, features=None,
                       n_trees=marks_mod.N_TREES, images=None):
    s = ws.assays.get("ihc")
    if s is None:
        raise ToolError("call ihc_load first")
    before = {(f.code, tuple(f.samples), f.message) for f in s.findings}
    try:
        res = s.segment_marked(marks, channel=channel, nucleus_diameter_um=nucleus_diameter_um,
                               nucleus_diameter_px=nucleus_diameter_px, probability_threshold=probability_threshold,
                               start_from=start_from, edges=edges, scales=scales, features=features, n_trees=n_trees,
                               images=images)
    except marks_mod.MarksError as e:
        raise ToolError(str(e)) from None
    new = [f for f in s.findings if (f.code, tuple(f.samples), f.message) not in before]
    ws.findings.extend(new)
    res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in new]
    return res


# ------------------------------------------------------------------ movies
def movie_source(ws, source):
    """(kind, view or series, labels or None, extra) for a movie source: a stack of the run's 3-D session, a z-stack
    file in the data folder, or a time series file (time-lapse)."""
    from . import viewer3d
    s3 = ws.assays.get("ihc3d")
    if s3 is not None and source in s3.stacks:
        st = s3.stacks[source]
        shown = getattr(st, "file_channels", None) or []
        names = [str(c) for c in shown] if len(shown) == len(st.channels) else st.channels
        view = viewer3d.StackView(source, st.arr, names, st.spacing(), st.vmax, str(st.path))
        lab = s3.seg[source]["labels"] if source in s3.seg else None
        return "stack", view, lab, {}
    p = ws.data_path(source)
    from .assays.ihc3d import TimeSeriesError, TimeSeriesTiff, timeseries_hint
    if timeseries_hint(p):
        try:
            series = TimeSeriesTiff(p)
        except TimeSeriesError as e:
            raise ToolError(str(e)) from None
        k = min(series.n_frames, 64)
        idx = np.unique(np.linspace(0, series.n_frames - 1, k).round().astype(int))
        sample = np.stack([series.read(int(i), int(i) + 1)[0] for i in idx])
        names = series.channel_names or [f"c{i}" for i in range(series.n_channels)]
        px = series.pixel_um
        view = viewer3d.StackView(Path(source).stem, sample, names, (1.0, px, px) if px else None,
                                  float(np.iinfo(series.dtype).max) if np.issubdtype(series.dtype, np.integer) else 1.0,
                                  str(p))
        roi = None
        from .artifacts import clean_id_part
        from .assays.ihc import _stem
        rp = Path(ws.out_dir) / "calcium_rois" / f"{clean_id_part(_stem(p))}.npz"
        if rp.exists():
            with np.load(rp) as z:
                roi = z["labels"] if "labels" in z else None
        return "series", view, roi, {"series": series, "frame_interval_s": (1 / series.frame_rate_hz)
                                     if series.frame_rate_hz else None, "pixel_um": px}
    try:
        view = viewer3d.open_file(p)
    except viewer3d.ViewerError as e:
        raise ToolError(str(e)) from None
    lab = None
    lp = Path(ws.out_dir) / "labels3d" / f"{view.name}.npz"
    if lp.exists():
        with np.load(lp) as z:
            lab = z["labels"]
    return "stack", view, lab, {}


def make_movie(ws, source, settings, out_dir, name=None, progress=None):
    """Render a movie of source into out_dir: the shared body of the render_movie step and the app's preview."""
    from . import movie
    kind, view, lab, extra = movie_source(ws, source)
    try:
        if kind == "series":
            series = extra["series"]
            s = movie.check_settings({**settings, "mode": "timelapse"}, len(view.channels), 1, series.n_frames)
        else:
            s = movie.check_settings(settings, len(view.channels), view.shape[0])
            if s["mode"] == "timelapse":
                raise movie.MovieError("a time-lapse needs a time series (a movie file); this is a z-stack")
        plan = movie.channel_plan(view, s.get("channels"))
        if s["overlay"] and lab is None:
            s["overlay"] = False
        if kind == "series":
            frames = movie.timelapse_frames(series, s, plan, extra.get("frame_interval_s"),
                                            lab if s["overlay"] else None, extra.get("pixel_um"))
        elif s["mode"] == "rotate":
            frames = movie.rotate_frames(view, s, plan, lab)
        else:
            frames = movie.zsweep_frames(view, s, plan, lab)
        name = name or movie.movie_name(s, view.name)
        meta = {"source": source, "stack": view.name, "kind": kind, "channels_shown": [p[1] for p in plan],
                "spacing_um": list(view.spacing) if view.spacing else None}
        rec = movie.render(frames, s, out_dir, name, meta, progress)
    except movie.MovieError as e:
        raise ToolError(str(e)) from None
    finally:
        if kind == "series":
            extra["series"].close()
    return rec


@tool("Render a publication movie of a z-stack or a time series: mode 'rotate' (an orthographic maximum-intensity "
      "view turning along an angle path), 'zsweep' (plane by plane) or 'timelapse' (frame by frame of a movie "
      "file). On screen: a scale bar in um, the channels' names in their colours, the plane / time / angle, and "
      "the segmentation's outlines when overlay is on. Written to movies/: an H.264 MP4 when the server has an "
      "encoder, always a zip of PNG frames at the chosen size and frame rate, and a poster frame. source: a stack "
      "name of the 3-D session or a file in the data folder.",
      {"source": {"type": "string"}, "mode": {"type": "string", "enum": ["rotate", "zsweep", "timelapse"]},
       "width": {"type": "integer"}, "height": {"type": "integer"}, "fps": {"type": "number"},
       "seconds": {"type": "number"},
       "path": {"type": "object", "description": "rotation: {axis: 'y'|'x', start_deg, end_deg, tilt_deg, ease}"},
       "z_range": {"type": "array", "items": {"type": "integer"}},
       "t_range": {"type": "array", "items": {"type": "integer"}}, "step": {"type": "integer"},
       "there_and_back": {"type": "boolean"},
       "channels": {"type": "array", "items": {"type": "object"},
                    "description": "[{name, color, window: [lo, hi] raw units, on}]"},
       "overlay": {"type": "boolean"}, "scale_bar_um": {"type": "string"}, "labels": {"type": "boolean"},
       "stamp": {"type": "boolean"}, "title": {"type": "string"},
       "quality": {"type": "string", "enum": ["draft", "standard", "high"]},
       "background": {"type": "string", "enum": ["black", "white"]}, "name": {"type": "string"}},
      ["source"])
def render_movie(ws, source, mode="rotate", width=1280, height=720, fps=None, seconds=None, path=None, z_range=None,
                 t_range=None, step=None, there_and_back=False, channels=None, overlay=False, scale_bar_um="auto",
                 labels=True, stamp=True, title=None, quality="standard", background="black", name=None):
    from .artifacts import clean_id_part
    settings = {"mode": mode, "width": width, "height": height, "fps": fps, "seconds": seconds, "path": path,
                "z_range": z_range, "t_range": t_range, "step": step, "there_and_back": there_and_back,
                "channels": channels, "overlay": overlay, "scale_bar_um": scale_bar_um, "labels": labels,
                "stamp": stamp, "title": title, "quality": quality, "background": background}
    name = clean_id_part(name) if name else None
    rec = make_movie(ws, source, settings, Path(ws.out_dir) / "movies", name)
    nm = rec["name"]
    P = f"movie/{clean_id_part(nm)}"
    prov = {"tool": "render_movie", "source": source, "mode": rec["settings"]["mode"]}
    ws.store.text(f"{P}/settings", json.dumps(rec["settings"], default=str), f"settings of the movie {nm}", prov)
    ws.store.number(f"{P}/frames", rec["frames"], "", f"frames in the movie {nm}", prov)
    ws.store.number(f"{P}/fps", rec["settings"]["fps"], "fps", f"frame rate of the movie {nm}", prov)
    ws.store.number(f"{P}/seconds", rec["seconds"], "s", f"length of the movie {nm}", prov)
    files = {k: f"movies/{v}" for k, v in rec["files"].items()}
    ws.store.text(f"{P}/file", files.get("mp4") or files["frames_zip"], f"the movie {nm}", prov)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from PIL import Image
    im = Image.open(Path(ws.out_dir) / files["poster"])
    fig, ax = plt.subplots(figsize=(6.4, 6.4 * im.size[1] / im.size[0]))
    ax.imshow(np.asarray(im))
    ax.axis("off")
    fig.subplots_adjust(0, 0, 1, 1)
    ws.store.figure(f"{P}/fig/poster", fig, f"{nm}: poster frame ({rec['settings']['mode']})", prov)
    plt.close(fig)
    for f in files.values():
        if f not in ws.outputs:
            ws.outputs.append(f)
    return {"movie": nm, "files": files, "frames": rec["frames"], "fps": rec["settings"]["fps"],
            "seconds": rec["seconds"], "encoder": rec["encoder"] or "none on this computer: the PNG frames are "
            "written, and the app records a WebM in the browser", "size": [rec["settings"]["width"],
                                                                           rec["settings"]["height"]],
            "ids": {"settings": f"{P}/settings", "file": f"{P}/file"}}


T.SCIENTIST_TOOLS |= {"ihc3d_segment_marked", "ihc_segment_marked", "render_movie"}


def marks_moved_hook(ws, name, args, changes):
    """revise.CHANGE_HOOKS entry: a marked segmentation added to a finished analysis ({"kind": "add_calls", "calls":
    [...], "moved": [recorded call indices]}) moves the steps that used the automatic labels (measure, positive calls,
    spots, the summary and its tables) after it, so they run once, on the new labels: here they are left out where
    they were recorded, and the add_calls change runs them after the marked segmentation."""
    i = getattr(ws, "replay_index", None)
    for c in changes:
        if c.get("kind") == "add_calls" and i is not None and i in {int(x) for x in (c.get("moved") or [])}:
            from . import revise
            return None, {revise._change_key(c)}
    return None


def _register_with_revise():
    """Register the hook with revise (the pattern of tools_survival); revise registers it itself when it is
    mid-import."""
    import sys
    rev = sys.modules.get("benchanalyst.revise")
    if rev is not None and not hasattr(rev, "REVIEW_TOOLS"):
        return False
    from . import revise as rev
    if marks_moved_hook not in rev.CHANGE_HOOKS:
        rev.CHANGE_HOOKS.append(marks_moved_hook)
    return True


_register_with_revise()
