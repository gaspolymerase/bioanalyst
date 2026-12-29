"""Agent tools for IHC / histology images (registered with the shared @tool registry).

The session lives in ws.assays["ihc"]; every number a tool returns is stored
as an artifact (ihc/<image>/..., ihc/sample/<sample>/...) that the report
cites. Tools return compact JSON a text-only model can judge: thresholds,
quantiles, split quality and findings, never pixels.
"""

from .assays.ihc import IhcSession, _maybe_json, find_images
from .tools import ToolError, tool

MAX_DETAIL_IMAGES = 20
THRESHOLD_DOC = ("'auto' (one threshold for the batch when there are several brightfield images, as 'auto_batch'; "
                 "per image for fluorescence), 'auto_batch' (one threshold from all images pooled), 'auto_image' "
                 "(one per image, nuclei mode), 'valley' (per-image density valley; positive_cells only) or a "
                 "number in optical density (log10 OD for brightfield stains, e.g. 0.2; 0-1 intensity for "
                 "fluorescence)")
IMAGES_DOC = {"type": "array", "items": {"type": "string"}, "description": "image names (default: all)"}


def _sess(ws) -> IhcSession:
    s = ws.assays.get("ihc")
    if s is None:
        raise ToolError("call ihc_load first")
    return s


def _run(ws, fn, *a, **kw):
    """Run a session op; push the findings it raised to the workspace and return them with keys."""
    s = _sess(ws)
    before = {(f.code, tuple(f.samples), f.message) for f in s.findings}
    res = fn(*a, **kw)
    new = [f for f in s.findings if (f.code, tuple(f.samples), f.message) not in before]
    ws.findings.extend(new)
    if isinstance(res, dict):
        found = [f.to_dict() | {"key": ws.findings.key(f)} for f in new]
        res.pop("findings", None)
        if "images" in res:     # before the per-image list, so a long result cut at the model's limit keeps them
            res = {**{k: v for k, v in res.items() if k != "images"}, "findings": found, "images": res["images"]}
        else:
            res["findings"] = found
    return res


def _select(df, columns, what, keep=("excluded",)):
    """The writer's columns via tablecols.select_columns (rename, case-insensitive, |first, |round:N, const:X);
    the columns that say why a row is empty (`keep`) stay when they hold anything."""
    from .tablecols import ColumnError, select_columns
    spec = [columns] if isinstance(columns, dict) else list(columns) if isinstance(columns, (list, tuple)) \
        else [columns]
    df = df.reset_index(drop=True)
    try:
        out = select_columns(df, list(df.columns), spec, what=f"the {what} table")
    except ColumnError as e:
        raise ToolError(str(e)) from None
    for k in keep:
        if k in df.columns and k not in out.columns and (df[k].astype(str) != "").any():
            out[k] = df[k].to_numpy()
    return out


def _trim(res, keep):
    """Keep per-image detail readable for large batches."""
    ims = res.get("images")
    if isinstance(ims, list) and len(ims) > MAX_DETAIL_IMAGES:
        res["images"] = [{k: r.get(k) for k in keep if k in r} for r in ims]
        res["note"] = (f"{len(ims)} images: per-image detail trimmed to {keep}; the full per-image values "
                       "are artifacts (list_artifacts prefix ihc/<image>/)")
    return res


@tool("Load brightfield IHC images (RGB TIFF/PNG/JPG) or multichannel fluorescence/IF images (all image "
      "files if none are named). Fluorescence: multichannel TIFF/OME-TIFF stacks (channels first or last), or "
      "one file per channel named <image>_<channel> (img01_DAPI.tif, img01_GFP.tif), stacked into one image; "
      "8/12/16-bit (a 12-bit camera in 16-bit files is detected; or give bit_depth). Channel names come from "
      "the file (OME, ImageJ labels, file names) unless channel_names is given; a disagreement, or a channel "
      "the experiment sheet does not name, is a finding. Images named like ctrl_GFP_only are single-stained "
      "controls (for bleed-through). Reports size, dtype, channels, bit depth, pixel size and where it came "
      "from, and the image-to-sample map (from sample_map, else from file names such as <sample>_roi2.tif). "
      "Findings: unreadable files, duplicated images, different magnifications, grayscale images, "
      "missing pixel size, channel names.",
      {"files": {"type": "array", "items": {"type": "string"}},
       "pixel_size_um": {"type": "number", "description": "um per pixel for every image (overrides metadata); "
                         "give it when the sheet states it and the files lack it"},
       "sample_map": {"type": "object", "additionalProperties": {"type": "string"},
                      "description": "{file or image name: sample}"},
       "modality": {"type": "string", "enum": ["auto", "brightfield", "fluorescence"]},
       "channel_names": {"type": "array", "items": {"type": "string"},
                         "description": "fluorescence channel names in acquisition order, e.g. [\"DAPI\", \"GFP\", "
                                        "\"RFP\"] (overrides the names in the files)"},
       "bit_depth": {"type": "integer", "enum": [8, 10, 12, 14, 16],
                     "description": "camera bit depth, when the sheet states it (e.g. 12 for 12-bit data in 16-bit files)"},
       "channel_pattern": {"type": "string",
                           "description": "regex with named groups image and channel for one-file-per-channel names "
                                          "that are not <image>_<channel>, e.g. '(?P<image>.+)_ch(?P<channel>\\d)'"},
       "single_stain_controls": {"type": "object", "additionalProperties": {"type": "string"},
                                 "description": "{image or file: the one channel stained}, when control names do "
                                                "not say it"},
       "stain_matrix": {"type": "string", "description": "'hed' (H-E-DAB, default) or 'hdx' (H-DAB + residual)"},
       "background": {"type": "string", "description": "brightfield glass: 'auto' (brightest pixels) or 'max'"},
       "flatfield": {"type": "string", "enum": ["auto", "on", "off"],
                     "description": "illumination (flat-field) correction before segmentation: 'auto' (default: "
                                    "applied when QC finds uneven illumination and the batch has >= 8 images per "
                                    "channel that share the pattern), 'on' (always, >= 3 images), 'off'"}})
def ihc_load(ws, files=None, pixel_size_um=None, sample_map=None, modality="auto", channel_names=None,
             stain_matrix=None, background=None, bit_depth=None, channel_pattern=None, single_stain_controls=None,
             flatfield="auto"):
    if files:
        paths = [ws.data_path(f) for f in files]
    else:
        paths = find_images(ws.data_dir)
    if not paths:
        raise ToolError("no image files (.tif .tiff .png .jpg .jpeg .bmp) in the data directory")
    s = IhcSession(ws.store)
    ws.assays["ihc"] = s
    res = _run(ws, s.load, paths, pixel_size_um=pixel_size_um, sample_map=sample_map, modality=modality,
               channel_names=channel_names, stain_matrix=stain_matrix, background=background,
               bit_depth=bit_depth, channel_pattern=channel_pattern, single_stain_controls=single_stain_controls,
               sheet_text=getattr(ws, "sheet_text", "") or None, flatfield=flatfield)
    return _trim(res, ["image", "sample", "pixel_size_um"])


@tool("Image QC per image: tissue fraction, sharpness (1e4 x variance of the Laplacian; low = blurred), "
      "clipped-pixel percentages (saturation), uneven illumination, and per-stain optical-density "
      "quantiles inside tissue after colour deconvolution (hematoxylin, eosin, DAB) with Otsu thresholds. "
      "Fluorescence images: per channel % of pixels at the camera maximum and signal-to-background "
      "(99th percentile / background median), vignetting (nuclear-stain brightness across the field), and "
      "bleed-through measured in single-stained controls (or suspected from neighbouring channels without them). "
      "Findings: out of focus, mostly background, saturated (ihc.channel_saturated for fluorescence), stain "
      "absent, low signal, uneven illumination, bleed-through.",
      {"images": IMAGES_DOC,
       "tissue_od": {"type": "number", "description": "mean OD above glass that counts as tissue (default 0.04; "
                     "paler tissue down to 0.015 OD also counts when it is tinted or textured, glass being "
                     "neutral and flat). Leave it unset unless the tissue mask is clearly wrong"}})
def ihc_qc(ws, images=None, tissue_od=None):
    s = _sess(ws)
    return _trim(_run(ws, s.qc, images, tissue_od), ["image", "tissue_fraction", "sharpness",
                                                     "clipped_bright_pct", "clipped_near_stain_pct"])


@tool("Segment nuclei in each image from the hematoxylin channel (or a named channel: 'od' = all stains, "
      "or a fluorescence channel such as 'DAPI'). method 'skimage' (default): smoothing, threshold, "
      "distance-transform watershed to split touching nuclei, size filter. 'cellpose'/'stardist' only "
      "if installed. Give the nucleus diameter in um (needs a pixel size) or px; otherwise it is estimated "
      "from the image. Reports count, diameter quantiles, % of tissue covered, density per mm^2. In brightfield "
      "H-DAB tissue, segment on the hematoxylin counterstain (the default): it finds DAB-positive nuclei too, "
      "while 'od' (all stains) also segments DAB-stained neuropil and background as nuclei and inflates counts; "
      "the harness cross-checks 'od' against hematoxylin and flags a large excess. Use 'od' only when "
      "hematoxylin clearly misses nuclei. Fluorescence: the default channel is the nuclear stain (DAPI/Hoechst), "
      "searched over the whole field. exclude_border=true drops nuclei touching the image edge (CellProfiler's "
      "default for per-cell measurements: cut nuclei have wrong sizes and intensities; counts and densities then "
      "cover whole nuclei only). Default false.",
      {"method": {"type": "string", "enum": ["skimage", "cellpose", "stardist"]},
       "channel": {"type": "string"},
       "nucleus_diameter_um": {"type": "number"}, "nucleus_diameter_px": {"type": "number"},
       "threshold": {"type": "string", "description": "'auto' or a number in the channel's units"},
       "exclude_border": {"type": "boolean", "description": "drop nuclei touching the image edge (default false)"},
       "images": IMAGES_DOC})
def ihc_segment(ws, method="skimage", channel=None, nucleus_diameter_um=None, nucleus_diameter_px=None,
                threshold="auto", images=None, exclude_border=False):
    s = _sess(ws)
    return _trim(_run(ws, s.segment, method=method, channel=channel, nucleus_diameter_um=nucleus_diameter_um,
                      nucleus_diameter_px=nucleus_diameter_px, threshold=threshold, images=images,
                      exclude_border=exclude_border),
                 ["image", "count", "median_diameter_um", "density_per_mm2"])


@tool("Count marker-positive cells (DAB for brightfield, or a fluorescence channel). Two ways, chosen by objects: "
      "'nuclei' calls each segmented nucleus by its marker intensity (mean, max or median over the nucleus, plus a "
      "ring of ring_px for cytoplasmic/membrane stains); 'marker' (brightfield) detects the stained cells in the "
      "marker plane itself (DAB clearly above the tissue around it, cell-sized after removing processes and "
      "granules, touching cells split) and calls a cell positive when its peak OD is above the threshold, for "
      "markers that fill the nucleus or the cell body (NeuN, Ki-67, ...). 'auto' (default) uses 'marker' for "
      "brightfield DAB unless a ring/max/median is asked or the segmented nuclei match the stained cells one to "
      "one, and says why (objects_why). Reports per image the threshold and how it was set, positive count, % of "
      "nuclei, positive cells per mm^2 of tissue and how cleanly positives separate (Ashman's D > 2 = clean); in "
      "'marker' mode also recommended_threshold (one threshold for the batch: isodata on log peak OD of all "
      "candidate cells, with its evidence) and the batch's pooled density. Stored as ihc/<image>/<name>/count, "
      "pct_of_nuclei, density_per_mm2. Images stained in one batch share one threshold: 'auto' on several "
      "brightfield images is one batch threshold in both modes ('auto_image' asks for one per nucleus-mode image, "
      "which always splits an image in two and calls false positives where real positives are few). Requesting "
      "objects='nuclei' when the stained cells do not match the segmented nuclei one to one raises a blocking "
      "finding (ihc.nuclei_not_cells) with the stained-cell density beside the per-nucleus one; in 'marker' mode "
      "pct_of_nuclei above 100% means the nuclei are undercounted, not the cells overcounted.",
      {"marker_channel": {"type": "string", "description": "default DAB"},
       "threshold": {"type": "string", "description": THRESHOLD_DOC + "; in 'marker' mode a number is a peak OD"},
       "objects": {"type": "string", "enum": ["auto", "nuclei", "marker"],
                   "description": "what is called positive: segmented nuclei, or stained cells detected in the "
                                  "marker plane (brightfield); default auto"},
       "measure": {"type": "string", "enum": ["mean", "max", "median"]},
       "ring_px": {"type": "integer", "description": "grow each nucleus by this many px (0 = nuclear stain)"},
       "min_area_um2": {"type": "number", "description": "'marker' mode: smallest stained cell profile in um^2 "
                                                         "(default 25, half an 8-um nucleus)"},
       "name": {"type": "string", "description": "population name (default <channel>_pos, e.g. dab_pos)"},
       "images": IMAGES_DOC})
def ihc_positive_cells(ws, marker_channel="DAB", threshold="auto", measure="mean", ring_px=0, name=None,
                       images=None, objects="auto", min_area_um2=None):
    s = _sess(ws)
    return _trim(_run(ws, s.positive_cells, marker_channel=marker_channel, threshold=threshold, measure=measure,
                      ring_px=ring_px, images=images, name=name, objects=objects, min_area_um2=min_area_um2),
                 ["image", "threshold", "positive", "pct_positive", "density_per_mm2", "ashman_d"])


@tool("Percentage of tissue area where a stain is above a threshold (amyloid plaques, GFAP, IBA1 area). "
      "Stored as ihc/<image>/<name>/area_pct (name defaults to the channel, e.g. dab).",
      {"channel": {"type": "string", "description": "default DAB"},
       "threshold": {"type": "string", "description": "'auto' (Otsu per image), 'auto_batch' or a number (OD)"},
       "name": {"type": "string"}, "images": IMAGES_DOC})
def ihc_stained_area(ws, channel="DAB", threshold="auto", name=None, images=None):
    s = _sess(ws)
    return _trim(_run(ws, s.stained_area, channel=channel, threshold=threshold, images=images, name=name),
                 ["image", "threshold", "area_pct"])


BACKGROUND_PROPS = {
    "background": {"type": "string", "enum": ["percentile", "rolling_ball", "none"],
                   "description": "background subtracted per image and channel before measuring: 'percentile' "
                                  "(default: a percentile of the pixels outside cells), 'rolling_ball' (uneven "
                                  "background), 'none'"},
    "background_percentile": {"type": "number", "description": "for 'percentile' (default 50 = median)"},
    "rolling_ball_radius_px": {"type": "number", "description": "for 'rolling_ball' (default 2 nucleus diameters)"},
}


@tool("Fluorescence/IF: measure every segmented cell in every channel (run ihc_segment on the nuclear channel "
      "first). Each cell = its nucleus expanded by ring_px/ring_um (default half a nucleus diameter) without "
      "overlapping neighbours; the ring = cell minus nucleus. Per cell and channel: mean and integrated "
      "intensity in the nucleus, ring and whole cell, after per-image background subtraction (method stated), "
      "plus the fraction of saturated pixels. Intensities are fractions of the camera range. Stored as table "
      "ihc/<image>/cells/intensities, ihc/<image>/cells/count, ihc/<image>/intensity/<channel>/background and "
      "<nucleus|ring|cell>_mean_median. Then call ihc_positive_combinations or ihc_colocalization.",
      {"ring_px": {"type": "integer"}, "ring_um": {"type": "number", "description": "ring width in um (needs a pixel size)"},
       **BACKGROUND_PROPS, "images": IMAGES_DOC})
def ihc_cell_intensities(ws, ring_px=None, ring_um=None, background="percentile", background_percentile=50,
                         rolling_ball_radius_px=None, images=None):
    s = _sess(ws)
    return _trim(_run(ws, s.cell_intensities, ring_px=ring_px, ring_um=ring_um, background=background,
                      background_percentile=background_percentile, rolling_ball_radius_px=rolling_ball_radius_px,
                      images=images), ["image", "cells", "ring_px"])


@tool("Fluorescence/IF: call each cell positive or negative for each marker channel (after "
      "ihc_cell_intensities), then count marker combinations: for two markers GFP+RFP+, GFP+RFP-, GFP-RFP+, "
      "GFP-RFP- (all +/- combinations of up to 3 markers by default, or the ones given). Per image: threshold "
      "and how it was set, per-cell value quantiles, split quality (Ashman's D > 2 = clean), count, % of all "
      "cells and per mm^2 of the imaged field (needs a pixel size), and for multi-marker combinations the % of "
      "each marker's positives (e.g. % of GFP+ cells that are RFP+). Stored as ihc/<image>/<marker>_pos/... and "
      "ihc/<image>/<combination>/count|pct_of_cells|density_per_mm2 (e.g. ihc/F1/gfp_pos_rfp_neg/count). Images "
      "acquired with one setting should share thresholds ('auto_batch'); a per-image 'auto' threshold always "
      "splits an image in two. Exclude single-stained controls from the results.",
      {"markers": {"type": "array", "items": {"type": "string"}, "description": "marker channels, e.g. [\"GFP\", \"RFP\"]"},
       "threshold": {"type": "string",
                     "description": "'auto' (isodata per image), 'auto_batch', 'valley', a number (background-"
                                    "subtracted fraction of the camera range), or per marker as JSON, e.g. "
                                    "'{\"GFP\": \"auto_batch\", \"RFP\": 0.08}'"},
       "compartment": {"type": "string",
                       "description": "where markers are measured: 'cell' (default), 'nucleus' (nuclear markers), "
                                      "'ring' (cytoplasmic/membrane), or per marker as JSON, e.g. "
                                      "'{\"NeuN\": \"nucleus\", \"GFP\": \"cell\"}'"},
       "measure": {"type": "string", "enum": ["mean", "integrated"]},
       "combinations": {"type": "array", "items": {"type": "string"},
                        "description": "combinations to count, e.g. [\"GFP+ RFP+\", \"GFP+ RFP-\"] (default: all)"},
       "density_area": {"type": "string", "enum": ["image", "tissue"],
                        "description": "densities per mm^2 of the imaged field (default) or of tissue"},
       "images": IMAGES_DOC}, ["markers"])
def ihc_positive_combinations(ws, markers, threshold="auto", compartment="cell", measure="mean", combinations=None,
                              density_area="image", images=None):
    s = _sess(ws)
    return _trim(_run(ws, s.positive_combinations, markers=markers, threshold=threshold, compartment=compartment,
                      measure=measure, combinations=combinations, density_area=density_area, images=images),
                 ["image", "cells", "markers"])


@tool("Fluorescence/IF: colocalization of two channels per image: Pearson's r over the region's pixels, and "
      "Manders' M1 (share of channel_a signal that lies where channel_b is above its threshold) and M2 (the "
      "reverse), saturated pixels in either channel left out, after per-image background subtraction. "
      "Thresholds: 'costes' (default: automatic, from the pixels that stop correlating; never below 3 background "
      "noise SDs), 'otsu', a number, or [threshold_a, threshold_b] (background-subtracted fraction of the camera "
      "range). region 'auto' = inside cells when nuclei are segmented, else the signal mask. per_cell also "
      "gives r, M1, M2 for every cell. Stored as ihc/<image>/coloc/<a>_<b>/pearson|manders_m1|manders_m2|"
      "threshold_a|threshold_b (and /cells, /per_cell_pearson_median).",
      {"channel_a": {"type": "string"}, "channel_b": {"type": "string"},
       "threshold": {"type": "string",
                     "description": "'costes' (default), 'otsu', a number, or '[threshold_a, threshold_b]'"},
       "region": {"type": "string", "enum": ["auto", "cells", "nuclei", "foreground", "image"]},
       "per_cell": {"type": "boolean"}, **BACKGROUND_PROPS, "images": IMAGES_DOC}, ["channel_a", "channel_b"])
def ihc_colocalization(ws, channel_a, channel_b, threshold="costes", region="auto", per_cell=False,
                       background="percentile", background_percentile=50, rolling_ball_radius_px=None, images=None):
    s = _sess(ws)
    return _trim(_run(ws, s.colocalization, channel_a=channel_a, channel_b=channel_b, threshold=threshold,
                      region=region, per_cell=per_cell, background=background,
                      background_percentile=background_percentile, rolling_ball_radius_px=rolling_ball_radius_px,
                      images=images), ["image", "pearson", "manders_m1", "manders_m2", "threshold_how"])


@tool("Aggregate per sample: mean over the sample's images (and n images) of every per-image result (including "
      "ihc_count_objects counts/densities/sizes/objects per cell and ihc_measure_objects medians), plus "
      "positive % and density pooled over all its nuclei/tissue. Excluded images and samples are left out. "
      "Stored as ihc/sample/<sample>/<metric> (e.g. ihc/sample/D01/dab_pos/pct_of_nuclei). group_by a "
      "condition field (e.g. genotype) also averages the samples per group (ihc/group/<field>/<value>/...). "
      "Counted objects (ihc_count_objects) are also pooled over the sample's (and group's) images: "
      "<population>_count_pooled, _area_mm2_pooled, _density_per_mm2_pooled (all objects / all tissue area, not a mean "
      "of tile densities) and _size_um2_median_pooled/_mean_pooled. Several tiles per sample (e.g. per animal and "
      "region): give sample_pattern, a regex on the image names whose named groups become columns and "
      "group_by fields, e.g. '(?P<animal>[^_]+)_(?P<region>[^_]+)_tile\\d+' makes one sample per animal x region "
      "(columns animal, region) and group_by='animal' then pools all tiles of an animal; or sample_map {image: sample}. "
      "The assignment stays for later tools (ihc_write_table what='samples'/'groups').",
      {"group_by": {"type": "string", "description": "'sample' (default), a condition field or a named group of "
                                                    "sample_pattern"},
       "sample_map": {"type": "object", "additionalProperties": {"type": "string"},
                      "description": "{image, file or file stem: sample}, to pool several images per sample"},
       "sample_pattern": {"type": "string",
                          "description": "regex on the image names: named groups are the sample's fields (sample = "
                                         "group 'sample', else the named groups joined by '_'), e.g. "
                                         "'(?P<animal>[^_]+)_(?P<region>[^_]+)_tile\\d+'"}})
def ihc_summarize(ws, group_by="sample", sample_map=None, sample_pattern=None):
    s = _sess(ws)
    return _run(ws, s.summarize, group_by=group_by, excluded=ws.excluded, conditions=ws.conditions,
                sample_map=_maybe_json(sample_map), sample_pattern=sample_pattern)


@tool("Write a results table to a CSV: what='images' (one row per image), 'samples' (one row per sample), "
      "'groups' (after ihc_summarize with group_by), 'objects' (one row per object: the latest ihc_measure_objects "
      "table, else nuclei with their positive calls; pick another with objects=) or 'cells' (fluorescence: "
      "one row per cell with intensities and marker calls). Excluded images keep their row with empty values "
      "and the reason. columns picks, renames and reshapes (case-insensitive): a list of table columns, "
      "{output column: table column} (e.g. {\"double_pos_pct\": \"gfp_pos_rfp_pos_pct_of_cells\"}), "
      "\"col|first\" / |last / |count, \"col|round:N\", |mul:X, |map:a=b;c=d (relabel), {\"col\": \"const:X\"}.",
      {"filename": {"type": "string"},
       "what": {"type": "string", "enum": ["images", "samples", "groups", "objects", "cells"]},
       "columns": {"description": "list of table columns or {output: column} entries (or one {output: column} "
                                  "object); \"col|round:N\", {\"col\": \"const:X\"}"},
       "objects": {"type": "string",
                   "description": "for what='objects': 'nuclei', 'cells', a population from ihc_count_objects, or a "
                                  "positive-cell population (default: the latest measured objects)"}},
      ["filename"])
def ihc_write_table(ws, filename, what="images", columns=None, objects=None):
    s = _sess(ws)
    if what == "images":
        df = s.image_table(ws.excluded)
        ex = df["excluded"] != ""
        for c in df.columns:
            if c not in ("image", "sample", "file", "excluded", "pixel_size_um"):
                df[c] = df[c].astype(object)
                df.loc[ex, c] = None
    elif what in ("samples", "groups"):
        group_by = (s.summary or {}).get("group_by", "sample") if what == "groups" else \
            ((s.summary or {}).get("group_by") or "sample")
        if what == "groups" and group_by == "sample":
            raise ToolError("call ihc_summarize with group_by=<condition field> first")
        _run(ws, s.summarize, group_by=group_by, excluded=ws.excluded, conditions=ws.conditions)
        df = s.summary["samples"] if what == "samples" else s.summary["groups"]
        if what == "samples":
            df = df.drop(columns=["group"], errors="ignore")
            excl = {img.sample for n, img in s.images.items() if img.sample in ws.excluded}
            for smp in sorted(excl - set(df["sample"])):
                df.loc[len(df), ["sample", "n_images"]] = [smp, 0]
            if ws.excluded:
                df["note"] = ["excluded: " + ws.excluded[x] if x in ws.excluded else "" for x in df["sample"]]
    elif what in ("objects", "cells"):
        df = s.objects_table(objects) if what == "objects" else s.cells_table()
        if ws.excluded:
            df = df[[not s.is_excluded(n, ws.excluded) for n in df["image"]]]
    else:
        raise ToolError("what is 'images', 'samples', 'groups', 'objects' or 'cells'")
    columns = _maybe_json(columns)
    if columns:
        df = _select(df, columns, what, keep=("excluded", "note"))
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    head = df.head(30).where(df.head(30).notna(), None).to_dict("records") if what not in ("objects", "cells") else []
    return {"wrote": p.name, "rows": len(df), "columns": list(df.columns), "rows_preview": head}


@tool("Illumination (flat-field) correction, retrospective: one flat field per channel estimated from all images of "
      "the batch (a smooth surface through the median of the smoothed images, so the cells average out; needs >= 8 images per channel, 3 with "
      "apply='on'), divided out of every plane before segmentation and measurement. With ihc_load flatfield='auto' "
      "(the default) this already happens at ihc_segment when QC found uneven illumination; call this to force it "
      "('on'), remove it ('off'), or set a camera dark offset. Reports the flat field's range per channel and the "
      "brightness range across the field before and after (median over images). Stored as "
      "ihc/flatfield/<batch>/<channel>/range_pct|corner_to_centre|field and "
      "ihc/<image>/qc/illumination_range_pct_corrected. Correcting after segmentation clears it: segment again. "
      "Findings: ihc.flatfield_applied, ihc.flatfield_too_few_images, ihc.uneven_illumination_not_shared.",
      {"apply": {"type": "string", "enum": ["on", "auto", "off"]},
       "dark": {"type": "string", "description": "camera offset in raw counts (e.g. '100') or 'auto' (default none)"},
       "sigma_frac": {"type": "number", "description": "smoothing, as a fraction of the shorter side (default 0.1)"},
       "method": {"type": "string", "enum": ["polynomial", "gaussian"],
                  "description": "surface through the median image: second-order polynomial (default) or Gaussian"},
       "images": IMAGES_DOC})
def ihc_flatfield(ws, apply="on", dark=None, sigma_frac=None, method="polynomial", images=None):
    s = _sess(ws)
    return _run(ws, s.flatfield, apply=apply, dark=dark, sigma_frac=sigma_frac, method=method, images=images)


@tool("Fluorescence/IF translocation readout (e.g. FOXO/FKHR-GFP, NF-kB p65, NFAT): per cell the nuclear / "
      "cytoplasmic ratio of one channel = mean intensity in the nucleus (shrunk by 1 px) over the mean in the "
      "cytoplasm, on flat-field corrected images without background subtraction (the standard, CellProfiler "
      "style; 'percentile' subtracts the background first). cytoplasm 'ring' (default): a ring around the nucleus "
      "(1 px gap, width half a nucleus diameter unless given, not overlapping neighbours); 'cell': the whole cell "
      "propagated from each nucleus over the thresholded cell signal (cell_channel, e.g. a membrane/actin or "
      "cytoplasmic stain; default the mean of the non-nuclear channels) minus the nucleus, like CellProfiler's "
      "Cytoplasm = Cells - Nuclei; use it when the sheet asks for the cell's cytoplasm and a cell-outline stain "
      "exists. Run ihc_segment on the nuclear channel first. Per image: "
      "median and mean of the per-cell ratios, median nuclear fraction, % of cells nuclear-enriched (ratio > 1). "
      "This, not '% nuclear-positive', measures translocation (nuclear intensity alone also follows expression "
      "level). Stored as ihc/<image>/translocation/<channel>/ratio_median|ratio_mean|nuclear_fraction_median|"
      "pct_nuclear_enriched and the per-cell table; ihc_summarize gives per-sample values. Then ihc_zprime for a "
      "screening plate.",
      {"channel": {"type": "string", "description": "the translocating marker, e.g. 'GFP'"},
       "ring_px": {"type": "integer"}, "ring_um": {"type": "number"},
       "gap_px": {"type": "integer", "description": "gap between nucleus and ring (default 1)"},
       "nucleus_shrink_px": {"type": "integer", "description": "default 1"},
       "background": {"type": "string", "enum": ["none", "percentile"]},
       "cytoplasm": {"type": "string", "enum": ["ring", "cell"]},
       "cell_channel": {"type": "string", "description": "for cytoplasm='cell': the channel outlining cells"},
       "images": IMAGES_DOC}, ["channel"])
def ihc_translocation(ws, channel, ring_px=None, ring_um=None, gap_px=1, nucleus_shrink_px=1, background="none",
                      images=None, cytoplasm="ring", cell_channel=None):
    s = _sess(ws)
    return _trim(_run(ws, s.translocation, channel=channel, ring_px=ring_px, ring_um=ring_um, gap_px=gap_px,
                      nucleus_shrink_px=nucleus_shrink_px, background=background, images=images,
                      cytoplasm=cytoplasm, cell_channel=cell_channel),
                 ["image", "cells_measured", "ratio_median"])


@tool("Screening-plate QC: Z'-factor between positive and negative control wells for a per-image readout (e.g. the "
      "translocation ratio '<channel>_nuc_cyto_ratio', or any column of the images table such as gfp_pos_pct_of_cells). "
      "A well is a sample (its images averaged). Also robust Z' (median/MAD), SSMD, signal/background, CVs. Z' >= 0.5 "
      "excellent, 0-0.5 marginal, < 0 the controls overlap (finding ihc.zprime_low). Excluded images are left out. "
      "Stored as ihc/zprime/<readout>/zprime|robust_zprime|ssmd|... and the per-well table.",
      {"readout": {"type": "string", "description": "images-table column, a channel (its nuc/cyto ratio), or "
                                                     "'translocation'"},
       "positive": {"type": "array", "items": {"type": "string"},
                    "description": "positive control wells: sample or image names, or patterns like 'A12' or '*-12'"},
       "negative": {"type": "array", "items": {"type": "string"}},
       "per": {"type": "string", "enum": ["sample", "image"]}}, ["readout", "positive", "negative"])
def ihc_zprime(ws, readout, positive, negative, per="sample"):
    s = _sess(ws)
    return _run(ws, s.zprime, readout=readout, positive=positive, negative=negative, per=per, excluded=ws.excluded)


@tool("Dose-response of a per-well image readout (e.g. the translocation ratio '<channel>_nuc_cyto_ratio' or "
      "'translocation', or a % positive column): a four-parameter logistic on log dose; the EC50 is the curve "
      "midpoint with a 95% CI. A well's value is the mean over its images. Wells at dose 0 are kept in the table but "
      "not fitted. Stored as ihc/dose_response/<readout>/ec50, ec50_ci_low, ec50_ci_high, bottom, top, hill, r2.",
      {"readout": {"type": "string"},
       "doses": {"type": "object", "description": "{well, image or pattern: dose}, e.g. {\"*-03\": 0.98, \"*-04\": 1.95}"},
       "per": {"type": "string", "enum": ["sample", "image"]}, "units": {"type": "string"}}, ["readout", "doses"])
def ihc_dose_response(ws, readout, doses, per="sample", units="nM"):
    s = _sess(ws)
    return _run(ws, s.dose_response, readout=readout, doses=doses, per=per, units=units, excluded=ws.excluded)


from . import tools_ihc_review  # noqa: E402,F401  (review_cells, and the image change hooks for revise.regate)
from . import tools_ihc_objects  # noqa: E402,F401  (ihc_split_channels, ihc_count_objects, ihc_measure_objects)

