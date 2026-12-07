"""Agent tools for 3-D (z-stack) images (registered with the shared @tool registry).

The session lives in ws.assays["ihc3d"]; every number a tool returns is stored as an artifact
(ihc3d/<stack>/..., ihc3d/sample/<sample>/...) that the report cites. ihc3d_project writes 2-D projections and
loads them into the 2-D session (ws.assays["ihc"]) so the ihc_ tools work on them.
"""

import pandas as pd

from .assays.ihc import IhcSession
from .assays.ihc3d import UNDERCOUNT_NOTE, Ihc3dSession, find_stacks
from .tools import ToolError, tool

MAX_DETAIL = 20
IMAGES_DOC = {"type": "array", "items": {"type": "string"}, "description": "stack names (default: all)"}


def _sess(ws) -> Ihc3dSession:
    s = ws.assays.get("ihc3d")
    if s is None:
        raise ToolError("call ihc3d_load first")
    return s


def _run(ws, fn, *a, **kw):
    """Run a session op; push the findings it raised to the workspace and return them with keys."""
    s = _sess(ws)
    before = {(f.code, tuple(f.samples), f.message) for f in s.findings}
    res = fn(*a, **kw)
    new = [f for f in s.findings if (f.code, tuple(f.samples), f.message) not in before]
    ws.findings.extend(new)
    if isinstance(res, dict):
        res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in new]
    return res


def _trim(res, keep):
    st = res.get("stacks")
    if isinstance(st, list) and len(st) > MAX_DETAIL:
        res["stacks"] = [{k: r.get(k) for k in keep if k in r} for r in st]
        res["note"] = (f"{len(st)} stacks: per-stack detail trimmed to {keep}; the full values are artifacts "
                       "(list_artifacts prefix ihc3d/<stack>/)")
    return res


@tool("Load 3-D z-stacks (all TIFFs in the data folder if none are named): OME-TIFF or ImageJ hyperstacks (ZYX, ZCYX, "
      "ZYXC; axes read from the file's metadata, a file whose axes are not stored is refused), or one file per "
      "plane named <image>_z01.tif / <image>_z01_<channel>.tif (or matched by z_pattern). Time series are refused. "
      "The voxel size (z, y, x in um) comes from OME/ImageJ metadata unless voxel_size_um is given (per-plane "
      "files carry no z step: give it). Reports per stack shape, planes, channels, bit depth, voxel size and its "
      "source, and anisotropy (z step / xy pixel). Findings: no voxel size (no volumes or densities), z step "
      "missing, strong anisotropy (> 4: 3-D shape measures unreliable), fewer than 5 planes, duplicated stacks. "
      "Use this instead of ihc_load for z-stacks.",
      {"files": {"type": "array", "items": {"type": "string"}},
       "voxel_size_um": {"type": "array", "items": {"type": "number"},
                         "description": "[z, y, x] (or [z, xy]) in um for every stack, e.g. [1.0, 0.3, 0.3]; "
                                        "overrides the metadata"},
       "channel_names": {"type": "array", "items": {"type": "string"},
                         "description": "channel names in acquisition order (override the names in the files)"},
       "sample_map": {"type": "object", "additionalProperties": {"type": "string"},
                      "description": "{file or stack name: sample}"},
       "bit_depth": {"type": "integer", "enum": [8, 10, 12, 14, 16]},
       "z_pattern": {"type": "string", "description": "regex with named groups image and z (and optionally channel) "
                                                      "for per-plane file names, e.g. "
                                                      "'(?P<image>.+)_plane(?P<z>\\d+)_(?P<channel>\\w+)'"}})
def ihc3d_load(ws, files=None, voxel_size_um=None, channel_names=None, sample_map=None, bit_depth=None,
               z_pattern=None):
    paths = [ws.data_path(f) for f in files] if files else find_stacks(ws.data_dir)
    if not paths:
        raise ToolError("no TIFF files in the data directory (z-stacks are OME-TIFF, ImageJ TIFF or one TIFF per "
                        "plane)")
    s = Ihc3dSession(ws.store)
    ws.assays["ihc3d"] = s
    res = _run(ws, s.load, paths, voxel_size_um=voxel_size_um, channel_names=channel_names, sample_map=sample_map,
               bit_depth=bit_depth, z_pattern=z_pattern)
    return _trim(res, ["stack", "sample", "planes", "voxel_size_um_zyx"])


@tool("Per-plane QC of z-stacks: focus (variance of the Laplacian; and an edge sharpness normalized for the amount "
      "of signal), % saturated, mean signal, empty planes at the ends, and depth attenuation per channel (bright "
      "signal against depth, exponential fit, % lost from one end of the stack to the other, decay length). "
      "Findings: depth attenuation > 30% (counts, volumes and positives biased with depth), saturated planes, "
      "out-of-focus planes, empty end planes. Stored as ihc3d/<stack>/qc/... and a signal-vs-depth figure.",
      {"images": IMAGES_DOC})
def ihc3d_qc(ws, images=None):
    s = _sess(ws)
    return _trim(_run(ws, s.qc, images), ["stack", "empty_planes"])


@tool("Project z-stacks to 2-D images: 'max', 'mean' or 'sum' intensity projection, or 'edf' (extended depth of "
      "field: each pixel from its sharpest plane), over all planes or z_range=[first, last] (0-based). The "
      "projections are written to projections/ as 2-D TIFFs with the stack's pixel size and channel names and are "
      "loaded into the 2-D image session, so every ihc_ tool (ihc_qc, ihc_segment, ihc_positive_cells, "
      "ihc_cell_intensities, ...) works on them; the 2-D image names are <stack>_<method>. Counts on a projection "
      "undercount objects that overlap in z: use ihc3d_segment for 3-D counts.",
      {"method": {"type": "string", "enum": ["max", "mean", "sum", "edf"]},
       "channels": {"type": "array", "items": {"type": "string"}, "description": "channels to keep (default all)"},
       "z_range": {"type": "array", "items": {"type": "integer"}, "description": "[first, last] plane, 0-based"},
       "images": IMAGES_DOC})
def ihc3d_project(ws, method="max", channels=None, z_range=None, images=None):
    s = _sess(ws)
    res = _run(ws, s.project, method=method, channels=channels, z_range=z_range, images=images)
    # the 2-D session: a fresh one holding every projection made so far, unless it already holds other images
    # (then the new projections are added to it)
    old = ws.assays.get("ihc")
    new_names = [r["image"] for r in res["projections"]]
    proj = s.projections
    only_proj = old is None or all(n in proj for n in getattr(old, "images", {}))
    if only_proj:
        recs = list(proj.values())
        sess2 = IhcSession(ws.store)
        ws.assays["ihc"] = sess2
        replaced = old is not None and bool(getattr(old, "images", None))
    else:
        recs = [proj[n] for n in new_names]
        sess2 = old
        replaced = False
    bits = {r["bit_depth"] for r in recs}
    # a one-channel TIFF carries no channel axis, so its name is lost on reading: give the names when the
    # projections share them
    chans = {tuple(r["channels"]) for r in recs}
    before = {(f.code, tuple(f.samples), f.message) for f in sess2.findings}
    try:
        sess2.load([r["path"] for r in recs], sample_map={r["path"].name: r["sample"] for r in recs},
                   modality="fluorescence", bit_depth=bits.pop() if len(bits) == 1 and None not in bits else None,
                   channel_names=list(chans.pop()) if len(chans) == 1 else None)
    except ValueError as e:
        raise ToolError(f"the projections could not be loaded into the 2-D session: {e}") from None
    new = [f for f in sess2.findings if (f.code, tuple(f.samples), f.message) not in before]
    ws.findings.extend(new)
    res["findings"] = res.get("findings", []) + [f.to_dict() | {"key": ws.findings.key(f)} for f in new]
    res["ihc_session"] = {"images": list(sess2.images), "new": new_names,
                          "note": ("the 2-D session was rebuilt from the projections: re-run any 2-D steps"
                                   if replaced else "loaded into the 2-D session; use the ihc_ tools on these images")}
    res["note"] = UNDERCOUNT_NOTE
    return res


@tool("3-D segmentation of nuclei (or other blob-like objects) in z-stacks on one channel: anisotropic Gaussian "
      "smoothing in um, a threshold ('auto': half-maximum per stack, 'auto_batch': one for all stacks, or a number "
      "0-1 of the camera range), automatic thresholds refined to each object's local half-maximum, a 3-D distance "
      "transform with the voxel spacing, h-maxima seeds and a 3-D watershed to split touching objects, and a size "
      "filter in um^3 (default: below 0.2 x the volume of a sphere of the given diameter). Give the nucleus "
      "diameter in um (or px). Reports per stack the count, objects cut by the first/last plane (counted separately "
      "and left out of volume quantiles), objects touching the xy border, density per mm^3 of the imaged volume and "
      "a counting-frame density, volume quantiles. Stores the label volume (labels3d/<stack>.npz) and an objects "
      "table (ihc3d/<stack>/objects), and orthogonal-view figures.",
      {"channel": {"type": "string", "description": "e.g. DAPI (default: the nuclear stain)"},
       "nucleus_diameter_um": {"type": "number"}, "nucleus_diameter_px": {"type": "number"},
       "threshold": {"type": "string", "description": "'auto', 'auto_batch' or a number (0-1)"},
       "min_volume_um3": {"type": "number"}, "max_volume_um3": {"type": "number"},
       "images": IMAGES_DOC})
def ihc3d_segment(ws, channel=None, nucleus_diameter_um=None, nucleus_diameter_px=None, threshold="auto",
                  min_volume_um3=None, max_volume_um3=None, images=None):
    s = _sess(ws)
    return _trim(_run(ws, s.segment, channel=channel, nucleus_diameter_um=nucleus_diameter_um,
                      nucleus_diameter_px=nucleus_diameter_px, threshold=threshold, min_volume_um3=min_volume_um3,
                      max_volume_um3=max_volume_um3, images=images),
                 ["stack", "count", "count_complete", "density_per_mm3"])


@tool("Measure each segmented 3-D object: volume (um^3), surface area (marching cubes with the voxel spacing, "
      "um^2), sphericity (1 = sphere), equivalent diameter, centroid and extent (z, y, x um); per channel mean, "
      "integrated and background-corrected integrated intensity (3-D CTCF; background = median outside the objects) "
      "and % saturated voxels. Per stack medians/quantiles over objects not cut by the first/last plane, stored as "
      "ihc3d/<stack>/measure/<column>_median; the per-object table is ihc3d/<stack>/measure.",
      {"channels": {"type": "array", "items": {"type": "string"}},
       "background": {"type": "string", "enum": ["percentile", "none"]},
       "images": IMAGES_DOC})
def ihc3d_measure(ws, channels=None, background="percentile", images=None):
    s = _sess(ws)
    return _trim(_run(ws, s.measure, channels=channels, background=background, images=images),
                 ["stack", "objects", "complete_objects"])


@tool("Call each 3-D object positive or negative by its marker intensity (mean, max or median over the object). "
      "Default threshold 'auto_batch' (isodata over all stacks: stacks stained together share one rule); 'auto' "
      "per stack or a number (0-1). Reports count, % of objects, density per mm^3, the per-object marker quantiles "
      "and split quality (Ashman's D > 2 = clean). Stored as ihc3d/<stack>/<name>/count, pct_of_objects, "
      "density_per_mm3.",
      {"marker_channel": {"type": "string"},
       "threshold": {"type": "string", "description": "'auto_batch' (default), 'auto' or a number (0-1)"},
       "measure": {"type": "string", "enum": ["mean", "max", "median"]},
       "name": {"type": "string", "description": "population name (default <channel>_pos)"},
       "images": IMAGES_DOC}, ["marker_channel"])
def ihc3d_positive(ws, marker_channel, threshold="auto_batch", measure="mean", name=None, images=None):
    s = _sess(ws)
    return _trim(_run(ws, s.positive, marker_channel=marker_channel, threshold=threshold, measure=measure, name=name,
                      images=images), ["stack", "threshold", "positive", "pct_positive", "ashman_d"])


@tool("Count 3-D spots/puncta (FISH dots, foci) in one channel with a scale-normalized 3-D Laplacian of Gaussian "
      "(anisotropic: the axial sigma is 3x the lateral) and local maxima above a threshold ('auto': the clean split "
      "of the candidate maxima, else median + 6 robust SD of the filter response; or a number). spot_diameter_um "
      "is the lateral spot size (FWHM, e.g. 0.4-0.6 for diffraction-limited spots). within='objects' assigns each "
      "spot to the segmented object it lies in: spots per object (mean, median, distribution), % of objects with "
      ">= 1 spot, spots outside objects. Stored as ihc3d/<stack>/spots/<channel>/...",
      {"channel": {"type": "string"}, "spot_diameter_um": {"type": "number"},
       "threshold": {"type": "string", "description": "'auto' or a number (filter response, 0-1 units)"},
       "within": {"type": "string", "enum": ["image", "objects"]},
       "images": IMAGES_DOC}, ["channel", "spot_diameter_um"])
def ihc3d_count_spots(ws, channel, spot_diameter_um, threshold="auto", within="image", images=None):
    s = _sess(ws)
    return _trim(_run(ws, s.count_spots, channel=channel, spot_diameter_um=spot_diameter_um, threshold=threshold,
                      within=within, images=images), ["stack", "spots", "spots_per_object_mean"])


@tool("Aggregate the 3-D results per sample: mean over the sample's stacks of every per-stack result (counts, "
      "densities per mm^3, median volumes and sphericity, positive %, spots per object) and positive % pooled over "
      "all its objects. Excluded stacks/samples are left out. Stored as ihc3d/sample/<sample>/<metric> (e.g. "
      "ihc3d/sample/S1/objects_density_per_mm3). group_by a condition field also averages samples per group.",
      {"group_by": {"type": "string", "description": "'sample' (default) or a condition field"}})
def ihc3d_summarize(ws, group_by="sample"):
    s = _sess(ws)
    return _run(ws, s.summarize, group_by=group_by, excluded=ws.excluded, conditions=ws.conditions)


@tool("Write a 3-D results table to a CSV: what='stacks' (one row per stack), 'samples', 'groups' (after "
      "ihc3d_summarize with group_by), 'objects' (one row per 3-D object with measurements, positive calls and "
      "spot counts) or 'spots' (one row per spot). columns picks and renames columns: {output column: table "
      "column}, or a list of table columns.",
      {"filename": {"type": "string"},
       "what": {"type": "string", "enum": ["stacks", "samples", "groups", "objects", "spots"]},
       "columns": {"type": "object", "additionalProperties": {"type": "string"},
                   "description": "{output column: table column}; a list keeps those columns as they are"}},
      ["filename", "what"])
def ihc3d_write_table(ws, filename, what, columns=None):
    s = _sess(ws)
    if what == "stacks":
        df = s.stack_table(ws.excluded)
    elif what in ("samples", "groups"):
        group_by = (s.summary or {}).get("group_by") or "sample"
        if what == "groups" and group_by == "sample":
            raise ToolError("call ihc3d_summarize with group_by=<condition field> first")
        _run(ws, s.summarize, group_by=group_by, excluded=ws.excluded, conditions=ws.conditions)
        df = s.summary["samples"] if what == "samples" else s.summary["groups"]
        if what == "samples":
            df = df.drop(columns=["group"], errors="ignore")
    elif what == "objects":
        df = s.objects_table()
        if ws.excluded:
            df = df[[not s.is_excluded(n, ws.excluded) for n in df["stack"]]]
    elif what == "spots":
        df = s.spots_table()
        if ws.excluded:
            df = df[[not s.is_excluded(n, ws.excluded) for n in df["stack"]]]
    else:
        raise ToolError("what is 'stacks', 'samples', 'groups', 'objects' or 'spots'")
    if columns:
        cmap = {str(c): str(c) for c in columns} if isinstance(columns, list) else \
            {str(k): str(v) for k, v in columns.items()}
        unknown = sorted({v for v in cmap.values() if v not in df.columns})
        if unknown:
            raise ToolError(f"no column(s) {unknown} in the {what} table; its columns are {list(df.columns)}")
        out = pd.DataFrame({k: df[v].to_numpy() for k, v in cmap.items()})
        if "excluded" in df.columns and "excluded" not in cmap and (df["excluded"].astype(str) != "").any():
            out["excluded"] = df["excluded"].to_numpy()
        df = out
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    head = df.head(30).where(df.head(30).notna(), None).to_dict("records") if what not in ("objects", "spots") else []
    return {"wrote": p.name, "rows": len(df), "columns": list(df.columns), "rows_preview": head}


from . import tools_marks  # noqa: E402,F401  (ihc3d_segment_marked, ihc_segment_marked, render_movie: the scientist's)
