"""Agent tools: channel export, object counting and per-object measurement for 2-D IHC/IF images
(registered with the shared @tool registry; imported from tools_ihc). The computation is in assays/ihc_objects.py."""

from .assays.ihc import _maybe_json
from .tools import tool
from .tools_ihc import IMAGES_DOC, _run, _sess, _trim


def _args(**kw):
    """The model sometimes sends lists/objects as JSON text ('["a", "b"]', '{"S1": 0.2}'); decode those."""
    return {k: _maybe_json(v) for k, v in kw.items()}


@tool("Export each image's channels as separate files in the run folder channels/ (for viewing in ImageJ/Fiji or "
      "sharing; changes no measurement). Fluorescence: one 2-D file per channel in raw units (same dtype as the file). "
      "Brightfield: the colour-deconvolved stain planes (hematoxylin, eosin, DAB) as float32 optical-density TIFFs, "
      "plus with previews an RGB rendering of each stain alone (like ImageJ's Colour Deconvolution). PNG previews are "
      "8-bit with the stretch stated. Grayscale images have no channels to split (refused). Returns the file list "
      "(image, channel, path, dtype, min/max), stored as table ihc/channels/files.",
      {"images": IMAGES_DOC,
       "format": {"type": "string", "enum": ["tif", "png"],
                  "description": "raw fluorescence planes as TIFF (default) or 16/8-bit PNG; stain planes are always "
                                 "float32 TIFF"},
       "previews": {"type": "boolean", "description": "also write 8-bit PNG previews (default true)"}})
def ihc_split_channels(ws, images=None, format="tif", previews=True):
    s = _sess(ws)
    a = _args(images=images)
    return _run(ws, s.split_channels, images=a["images"], format=format, previews=previews)


@tool("Count objects in any channel or stain plane, not only nuclei. method 'log': spots/puncta/foci by "
      "Laplacian-of-Gaussian detection at the given spot diameter (diameter_um or diameter_px required). method "
      "'threshold' (default): blobs such as plaques, cells, colonies: smoothing, threshold ('auto' = Otsu per image, "
      "'auto_batch' = one threshold for all images, 'background' = tissue background (of the batch, or per "
      "background_by) + max(5 robust SD, "
      "0.1 OD), or a number in the channel's units: OD for brightfield stains, 0-1 of the camera range for "
      "fluorescence), distance-transform watershed for touching objects, size filter (min/max_size_um2; default drops "
      "objects under a quarter of the expected area). Per-image Otsu always splits something, so it counts specks in "
      "images that have no objects. For amyloid plaques or other extracellular deposits (6e10, 4G8, Abeta, tau "
      "plaques) use object_type='plaque': 25 um working diameter, objects under a 10 um disc (78.5 um^2) dropped, and "
      "'auto' becomes the batch Otsu moved with each sample's tissue background (and at least that sample's "
      "background threshold; background_by: 'batch', 'image', 'sample' or a regex naming the slide), so a slide "
      "with a darker background does not count pale cell bodies and plaque-free tissue can give zero; "
      "classify='shape' (opt-in) also drops cell-like objects (area <= 400 um^2, compact, sharp-edged, no halo: "
      "e.g. APP+ neuronal somata on 6e10), reported per image as excluded_cell_like with an object_classes table "
      "(features and class of every candidate); it also drops some small compact plaques, so use it where stained "
      "cell bodies are a known contaminant (e.g. plaque-free or sparse tissue) and report the excluded count. "
      "In a duplex stain give second_chromogen (e.g. 'blue' for a blue Iba1/AP chromogen) so that its pixels are not "
      "counted as DAB. within: 'image' (whole field), "
      "'tissue' (brightfield tissue mask; density per mm^2 of tissue) or 'cells' (needs ihc_segment, and "
      "ihc_cell_intensities for whole cells: each object is assigned to the cell its centre falls in, and objects per "
      "cell are reported: mean, median, % of cells with >= 1, distribution). Per image: count, density per mm^2 (needs "
      "a pixel size), size quantiles (um^2, else px^2), the threshold and how it was set, split quality. Stored as "
      "ihc/<image>/<name>/count|density_per_mm2|size_um2_median|threshold (|per_cell_mean|pct_cells_with_any), the "
      "objects table and an overlay figure. Findings: objects at the size limits (merged/fragmented), spots closer "
      "than their diameter (LoG undercounts), weak threshold split, no pixel size. To count cells in crowded fields, count "
      "the nuclear stain: overlapping cell bodies merge and are undercounted (35% on BBBC005). Then ihc_measure_objects "
      "objects=<name> for per-object sizes and intensities.",
      {"channel": {"type": "string", "description": "a fluorescence channel (e.g. 'GFP') or stain: 'dab', "
                                                    "'hematoxylin', 'eosin', 'od'"},
       "method": {"type": "string", "enum": ["threshold", "log"]},
       "diameter_um": {"type": "number", "description": "object/spot diameter in um (needs a pixel size)"},
       "diameter_px": {"type": "number", "description": "object/spot diameter in px"},
       "threshold": {"type": "string", "description": "'auto', 'auto_batch', 'background' or a number (log: the "
                                                      "minimum filter response, about half a spot's peak height above "
                                                      "background)"},
       "object_type": {"type": "string", "enum": ["cell", "plaque"],
                       "description": "'plaque' (alias 'deposit'): preset for 15-50 um deposits that can return zero; "
                                      "explicit diameter/min_size/threshold override it. Default: as 'cell'"},
       "second_chromogen": {"type": "string",
                            "description": "brightfield duplex: the other chromogen not to count, 'blue', 'red', "
                                           "'aec', 'green' or an RGB OD vector '[r, g, b]'"},
       "classify": {"type": "string", "enum": ["shape", "none"],
                    "description": "'shape': drop cell-body-like objects (area <= 400 um^2, solidity >= 0.8, sharp "
                                   "edge, no halo), deposits kept; default 'none'"},
       "background_by": {"type": "string",
                         "description": "which images share the background reference of a 'background' threshold or "
                                        "the plaque preset: 'batch' (all images), 'image', 'sample', or a regex "
                                        "naming the slide in the image name (e.g. '^(H\\d+\\.\\d+\\.\\d+)_'); "
                                        "stain uptake differs between slides"},
       "min_size_um2": {"type": "number"}, "max_size_um2": {"type": "number"},
       "within": {"type": "string", "enum": ["image", "tissue", "cells"]},
       "name": {"type": "string", "description": "population name (default <channel>_objects or <channel>_spots)"},
       "images": IMAGES_DOC}, ["channel"])
def ihc_count_objects(ws, channel, method="threshold", diameter_um=None, diameter_px=None, threshold="auto",
                      min_size_um2=None, max_size_um2=None, within="image", name=None, images=None, object_type=None,
                      second_chromogen=None, classify=None, background_by=None):
    s = _sess(ws)
    a = _args(images=images, threshold=threshold, second_chromogen=second_chromogen)
    return _trim(_run(ws, s.count_objects, channel, method=method, diameter_um=diameter_um, diameter_px=diameter_px,
                      threshold=a["threshold"], min_size_um2=min_size_um2, max_size_um2=max_size_um2, within=within,
                      name=name, images=a["images"], object_type=object_type,
                      second_chromogen=a["second_chromogen"], classify=classify, background_by=background_by),
                 ["image", "count", "density_per_mm2", "threshold", "per_cell", "classify"])


@tool("Per-object measurements for the segmented nuclei ('nuclei', after ihc_segment), cells ('cells': the cells of "
      "ihc_cell_intensities, else nuclei grown by half a diameter) or a population counted with ihc_count_objects "
      "(its name). Morphology: area (um^2, else px^2), perimeter, circularity 4*pi*A/P^2, solidity, eccentricity, "
      "major/minor axis, maximum Feret diameter. Per channel (fluorescence channels in raw camera counts; brightfield "
      "stain planes in optical density): mean, integrated intensity and CTCF = integrated - area x background mean "
      "(corrected total cell fluorescence), background 'percentile' (default: median of the pixels away from all "
      "objects), 'ring' (each object's own surrounding ring) or 'none'. Objects with saturated pixels are flagged. "
      "Per image: medians and quantiles, stored as ihc/<image>/<objects>/measure/<metric>_median and "
      "ihc/<image>/<objects>/measure/<channel>/<mean|integrated|ctcf>_median; the per-object table is "
      "ihc/<image>/<objects>/measurements (ihc_write_table what='objects' writes it, with column renaming).",
      {"objects": {"type": "string", "description": "'nuclei' (default), 'cells' or a counted population name"},
       "channels": {"type": "array", "items": {"type": "string"},
                    "description": "channels/stains to measure (default: all fluorescence channels, or the "
                                   "brightfield stains)"},
       "background": {"type": "string", "enum": ["percentile", "ring", "none"]},
       "images": IMAGES_DOC})
def ihc_measure_objects(ws, objects="nuclei", channels=None, background="percentile", images=None):
    s = _sess(ws)
    a = _args(images=images, channels=channels)
    return _trim(_run(ws, s.measure_objects, objects=objects, channels=a["channels"], background=background,
                      images=a["images"]), ["image", "count", "morphology", "saturated_objects"])
