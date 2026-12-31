"""Settings the user can adjust, with what each one does, and how a pinned value is enforced.

Every setting has a default of None ("the agent decides from the data") or a value. A value the user
sets is *pinned*: when the agent calls the tool the setting belongs to, the harness puts the user's
value in that argument, whatever the model asked for, and tells the model it did. So a lab can fix,
for example, its mitochondrial cut-off or its pixel size once and every analysis uses it.

Settings are kept at three levels, later ones winning: the lab's (home/settings.json), the
experiment's (<experiment>/BenchAnalyst/settings.json) and the run's (given when it starts).
Agent-level settings (interaction, limits) are not tool arguments; the web layer reads them.
"""

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import figstyle as _fs


@dataclass(frozen=True)
class Setting:
    key: str
    assay: str              # flow, scrna, ihc, elisa, agent
    label: str
    help: str
    type: str               # number, integer, boolean, choice, text
    default: object = None  # None: the agent decides
    min: float | None = None
    max: float | None = None
    choices: tuple = ()
    tool: str | None = None  # the tool whose argument it pins
    arg: str | None = None
    unit: str = ""
    # how people say it (the composer's "always use Pfaffl", edits.setting_proposal): other names of the setting, and
    # per choice its readable name and other words for it ((value, "name", "other|words"), ...)
    words: tuple = ()
    choice_words: tuple = ()


def _choice_words(*rows):
    return tuple((v, name, alt) for v, name, alt in rows)


def _palette_words():
    alt = {"colorblind": "okabe ito|okabe-ito|okabe|colour-blind|color-blind|colourblind|colorblind|wong",
           "tol_bright": "tol bright|bright", "tol_vibrant": "tol vibrant|vibrant", "muted": "tol muted|muted",
           "tol_high_contrast": "tol high-contrast|tol high contrast|high-contrast|high contrast",
           "grey_accent": "grey + one accent|grey accent|gray accent|one accent|accent",
           "grayscale": "greyscale|grayscale|grey scale|gray scale|black and white|black-and-white",
           "npg": "npg|nature publishing"}
    return tuple((k, _fs.PALETTES[k]["name"], alt.get(k, "")) for k in _fs.CATEGORICAL)


def _form_words():
    alt = {"dots": "dots|dot plot|dot plots|points|scatter|mean and sd|dots + mean", "box": "box|boxes|box plot|box plots|boxplot|box and whisker",
           "violin": "violin|violins|violin plot|violin plots", "bar": "bar|bars|bar chart|bar charts|bar graph",
           "superplot": "superplot|superplots|super plot"}
    return tuple((k, _fs.FORMS[k]["label"], alt.get(k, "")) for k in _fs.FORM_ORDER)


SCHEMA = (
    # flow
    Setting("flow.transform_cofactor", "flow", "Arcsinh cofactor",
            "Cofactor of the arcsinh transform when the agent transforms a channel (150 is usual for "
            "conventional flow, 5 for mass cytometry).", "number", None, 1, 10000,
            tool="flow_set_transform", arg="cofactor", words=("cofactor", "arcsinh", "asinh")),
    Setting("flow.compensate", "flow", "Apply the file's spillover matrix",
            "Compensate with the spillover matrix stored in each FCS file before gating. Off: the data are already "
            "compensated (the agent does not compensate). Not set: the agent decides from the files and the sheet.",
            "boolean", None),
    Setting("flow.review_gates", "flow", "Confirm gates with me",
            "Pause after gating so you can approve or change each threshold before anything is reported.",
            "boolean", True),
    # scRNA-seq
    Setting("scrna.min_genes", "scrna", "Minimum genes per cell", "Cells with fewer detected genes are removed.",
            "integer", None, 0, 20000, tool="scrna_filter", arg="min_genes"),
    Setting("scrna.max_genes", "scrna", "Maximum genes per cell",
            "Cells with more detected genes are removed (likely doublets).", "integer", None, 0, 50000,
            tool="scrna_filter", arg="max_genes"),
    Setting("scrna.max_pct_mito", "scrna", "Maximum mitochondrial %",
            "Cells with a larger share of mitochondrial counts are removed (damaged cells).", "number", None, 0, 100,
            tool="scrna_filter", arg="max_pct_mito", unit="%"),
    Setting("scrna.remove_doublets", "scrna", "Remove predicted doublets", "Drop cells the doublet score flags.",
            "boolean", None, tool="scrna_filter", arg="remove_doublets"),
    Setting("scrna.n_hvg", "scrna", "Highly variable genes", "Genes used for PCA and clustering.", "integer", None,
            200, 10000, tool="scrna_process", arg="n_hvg"),
    Setting("scrna.n_pcs", "scrna", "Principal components", "Components used for the neighbour graph.", "integer",
            None, 5, 100, tool="scrna_process", arg="n_pcs"),
    Setting("scrna.resolution", "scrna", "Clustering resolution",
            "Leiden resolution: higher gives more, smaller clusters.", "number", None, 0.05, 5,
            tool="scrna_process", arg="resolution"),
    Setting("scrna.n_neighbors", "scrna", "Neighbours", "Size of the local neighbourhood in the cell graph.",
            "integer", None, 3, 200, tool="scrna_process", arg="n_neighbors"),
    Setting("scrna.batch_key", "scrna", "Batch column", "Correct for this obs column (e.g. a sequencing run).",
            "text", None, tool="scrna_process", arg="batch_key"),
    # a backend pin (environment.py): when the pinned clustering is missing here, an interactive analysis asks and a
    # batch one stops, instead of falling back silently; unset, what is installed is used and recorded with the run
    Setting("scrna.clustering", "scrna", "Clustering algorithm",
            "Leiden needs the leiden extra (igraph); if it is pinned and missing, the analysis asks (or stops in batch) "
            "instead of falling back to Louvain. Unset: what is installed, recorded with each analysis.", "choice",
            None, choices=("leiden", "louvain"),
            choice_words=_choice_words(("leiden", "Leiden (igraph)", "leiden"),
                                       ("louvain", "Louvain (networkx fallback)", "louvain"))),
    Setting("scrna.review_labels", "scrna", "Confirm cell-type labels with me",
            "Pause after annotation so you can confirm, rename or merge cluster labels.", "boolean", True),
    # IHC / histology
    Setting("ihc.pixel_size_um", "ihc", "Pixel size", "Microns per pixel of the images (needed for densities).",
            "number", None, 0.01, 50, tool="ihc_load", arg="pixel_size_um", unit="µm/px"),
    Setting("ihc.segment_method", "ihc", "Nucleus segmentation",
            "skimage (watershed, always available), cellpose or stardist (if installed).", "choice", None,
            choices=("skimage", "cellpose", "stardist"), tool="ihc_segment", arg="method"),
    Setting("ihc.nucleus_diameter_um", "ihc", "Nucleus diameter", "Typical nucleus diameter for segmentation.",
            "number", None, 1, 100, tool="ihc_segment", arg="nucleus_diameter_um", unit="µm"),
    Setting("ihc.positive_threshold", "ihc", "Positive-cell threshold",
            "Marker optical density above which a cell is positive ('auto' picks it from the data).", "number",
            None, 0, 5, tool="ihc_positive_cells", arg="threshold"),
    # fluorescence microscopy (part of the image module)
    Setting("ihc.channel_names", "ihc", "Channel names",
            "Fluorescence channel names in acquisition order, comma-separated (e.g. DAPI, GFP, RFP); overrides the "
            "names stored in the files.", "text", None, tool="ihc_load", arg="channel_names"),
    Setting("ihc.bit_depth", "ihc", "Camera bit depth",
            "Bit depth of the camera (12 for 12-bit data saved in 16-bit files); detected when not set.",
            "integer", None, 8, 16, tool="ihc_load", arg="bit_depth"),
    Setting("ihc.cell_ring_um", "ihc", "Cell ring width",
            "How far each nucleus is grown to make the cell (cytoplasm ring).", "number", None, 0.2, 50,
            tool="ihc_cell_intensities", arg="ring_um", unit="µm"),
    Setting("ihc.fl_background", "ihc", "Fluorescence background",
            "Background subtracted per image and channel before measuring cells.", "choice", None,
            choices=("percentile", "rolling_ball", "none"), tool="ihc_cell_intensities", arg="background"),
    Setting("ihc.coloc_background", "ihc", "Colocalization background",
            "Background subtracted before colocalization (keep it the same as for cells).", "choice", None,
            choices=("percentile", "rolling_ball", "none"), tool="ihc_colocalization", arg="background"),
    Setting("ihc.marker_threshold", "ihc", "Marker positive threshold",
            "'auto' (per image), 'auto_batch' (one for all images), a number (background-subtracted fraction of the "
            "camera range) or per marker as JSON, e.g. {\"GFP\": 0.08}.", "text", None,
            tool="ihc_positive_combinations", arg="threshold"),
    Setting("ihc.coloc_threshold", "ihc", "Colocalization threshold",
            "'costes' (automatic), 'otsu', or a number for both channels.", "text", None,
            tool="ihc_colocalization", arg="threshold"),
    Setting("ihc.flatfield", "ihc", "Illumination (flat-field) correction",
            "Correct uneven illumination with a flat field estimated from all images of the batch. Auto: when QC "
            "finds uneven illumination, there are at least 8 images per channel and it helps. On: always. Off: never.",
            "choice", None, choices=("auto", "on", "off"), tool="ihc_load", arg="flatfield"),
    Setting("ihc.translocation_background", "ihc", "Translocation background",
            "Background subtracted before the nuclear/cytoplasmic ratio: none, or a percentile of pixels outside "
            "cells.", "choice", None, choices=("none", "percentile"), tool="ihc_translocation", arg="background"),
    Setting("ihc.review_cells", "ihc", "Confirm positive-cell thresholds with me",
            "Pause after marker calling so you can check each marker's threshold on the per-cell histogram and "
            "example images.", "boolean", True),
    Setting("ihc.coloc_per_cell", "ihc", "Colocalization per cell",
            "Also compute Pearson and Manders for every cell.", "boolean", None,
            tool="ihc_colocalization", arg="per_cell"),
    # ELISA
    Setting("elisa.units", "elisa", "Concentration units", "Units of the standards and results.", "text", None,
            tool="elisa_analyze", arg="units"),
    Setting("elisa.dilution", "elisa", "Sample dilution", "Dilution factor applied to every sample.", "number", None,
            1, 1e6, tool="elisa_analyze", arg="dilution"),
    # plate reader
    Setting("platereader.reader_max", "platereader", "Reader saturation value",
            "Signal at or above which a well counts as saturated and is left out (e.g. 3.5 OD, or the "
            "luminometer's maximum RLU).", "number", None, 0, 1e12, tool="plate_load", arg="reader_max"),
    Setting("platereader.dose_units", "platereader", "Dose units",
            "Concentration units of the compounds in the plate map (uM, nM).", "text", None,
            tool="plate_dose_response", arg="units"),
    Setting("platereader.curve_constraint", "platereader", "Dose-response plateaus",
            "auto: fix only plateaus the data do not reach at the control values; none: all free; both: "
            "top and bottom fixed at vehicle and positive control.", "choice", None,
            choices=("auto", "none", "both"), tool="plate_dose_response", arg="constrain"),
    Setting("platereader.protein_model", "platereader", "Protein standard curve",
            "auto picks quadratic only when an F-test shows it fits better; or force linear/quadratic.",
            "choice", None, choices=("auto", "linear", "quadratic", "4pl", "5pl"), tool="plate_protein_quant", arg="model"),
    Setting("platereader.ic50_type", "platereader", "IC50 definition",
            "Relative: the curve midpoint (Prism's IC50). Absolute: the dose giving 50% viability (GDSC, NCATS). Both "
            "are always stored; this picks the reported one.", "choice", None, choices=("relative", "absolute"),
            tool="plate_dose_response", arg="ic50_type"),
    Setting("platereader.hill", "platereader", "Fixed Hill slope", "Fix the Hill slope of every curve (e.g. 1); "
            "empty = fitted.", "number", None, 0.1, 10, tool="plate_dose_response", arg="hill"),
    Setting("platereader.top", "platereader", "Fixed top plateau", "Fix the top plateau (% response), e.g. 100; "
            "empty = fitted.", "number", None, -100, 250, tool="plate_dose_response", arg="top"),
    Setting("platereader.bottom", "platereader", "Fixed bottom plateau", "Fix the bottom plateau (% response), e.g. 0.",
            "number", None, -100, 250, tool="plate_dose_response", arg="bottom"),
    Setting("platereader.share", "platereader", "Shared parameters",
            "Fit these once for all compounds (global fit).", "choice", None,
            choices=("none", "hill", "top,bottom", "top,bottom,hill"), tool="plate_dose_response", arg="share"),
    Setting("platereader.outliers", "platereader", "Outlier screen",
            "ROUT (Q = 1%) or Grubbs on replicate wells of dose-response curves; outliers are only proposed, never "
            "removed.", "choice", None, choices=("rout", "grubbs", "none"), tool="plate_dose_response", arg="outliers"),
    Setting("platereader.curve_weighting", "platereader", "Standard curve weighting",
            "Prism-style weighting of the standard-curve fit.", "choice", None,
            choices=("none", "1/y", "1/y2", "1/x", "1/x2"), tool="plate_protein_quant", arg="weighting"),
    Setting("platereader.loq_rule", "platereader", "LLOQ/ULOQ rule",
            "recovery: the standards back-calculating within 80-120% with CV <= 20%; standards: the lowest and "
            "highest non-zero standard.", "choice", None, choices=("recovery", "standards"),
            tool="plate_protein_quant", arg="loq"),
    Setting("platereader.kinetic_scale", "platereader", "Kinetic scale",
            "linear: rate of signal (enzyme Vmax); log: ln signal (growth rate, doubling time).", "choice", None,
            choices=("linear", "log"), tool="plate_kinetic", arg="scale"),
    Setting("platereader.kinetic_window", "platereader", "Kinetic slope window",
            "Points in the sliding window for Vmax / growth rate.", "integer", None, 3, 50,
            tool="plate_kinetic", arg="window"),
    Setting("platereader.review", "platereader", "Confirm plate results with me",
            "Pause after dose-response or standard-curve fits so you can exclude wells, fix plateaus and choose the "
            "IC50 definition.", "boolean", True),
    Setting("platereader.protein_units", "platereader", "Protein units", "Units of the protein standards.",
            "text", None, tool="plate_protein_quant", arg="units"),
    Setting("platereader.protein_dilution", "platereader", "Lysate dilution",
            "Dilution factor for samples without one in the plate map.", "number", None, 1, 1e6,
            tool="plate_protein_quant", arg="dilution"),
    # western blot
    Setting("wb.n_lanes", "westernblot", "Lanes per blot",
            "Number of lanes on each blot, ladder included (keeps empty lanes in place).", "integer", None, 1, 60,
            tool="wb_detect_lanes", arg="n_lanes"),
    Setting("wb.lane_width_frac", "westernblot", "Lane width integrated",
            "Fraction of the lane spacing summed for each lane.", "number", None, 0.2, 1.0,
            tool="wb_detect_lanes", arg="width_frac"),
    Setting("wb.background", "westernblot", "Background subtraction",
            "Per-lane background: rolling ball, a straight baseline under the band, or none.", "choice", None,
            choices=("rolling_ball", "linear", "border_median", "none"), tool="wb_quantify", arg="background",
            words=("background", "blot background")),
    Setting("wb.border_px", "westernblot", "Border width (median background)",
            "Pixels of the border used by the median background (Image Studio default 3).", "integer", None, 1, 20,
            tool="wb_quantify", arg="border_px", unit="px"),
    Setting("wb.border_segments", "westernblot", "Border sides (median background)",
            "Which sides of each band box give the median background.", "choice", None,
            choices=("top_bottom", "left_right", "all"), tool="wb_quantify", arg="border_segments"),
    Setting("wb.imaging", "westernblot", "Imaging", "auto, film (semi-quantitative, nonlinear) or digital.",
            "choice", None, choices=("auto", "film", "digital"), tool="wb_load", arg="imaging"),
    Setting("wb.review", "westernblot", "Confirm lanes and bands with me",
            "Pause after quantifying so you can move lanes and band boxes, exclude lanes or change the background.",
            "boolean", True),
    Setting("wb.rolling_ball_radius_px", "westernblot", "Rolling-ball radius",
            "Radius of the rolling-ball background (default 1.5 x the band FWHM).", "integer", None, 3, 500,
            tool="wb_quantify", arg="radius_px", unit="px"),
    Setting("wb.max_saturated_pct", "westernblot", "Saturation limit",
            "A band with more than this % of its pixels clipped is not quantified.", "number", None, 0, 100,
            tool="wb_quantify", arg="max_saturated_pct", unit="%"),
    # DNA gels (assays/gel.py)
    Setting("gel.tolerance_pct", "gel", "Band size tolerance",
            "A band matches an expected allele or fragment when its size is within this % of the expected size "
            "(default 10%).", "number", None, 1, 30, tool="gel_genotype", arg="tolerance_pct", unit="%",
            words=("band size tolerance", "size tolerance", "genotype tolerance")),
    Setting("gel.primer_dimer_max_bp", "gel", "Primer-dimer cutoff",
            "Bands below this size are primer dimers and never count towards a genotype (default 100 bp).", "number",
            None, 0, 1000, tool="gel_detect_bands", arg="primer_dimer_max_bp", unit="bp",
            words=("primer dimer", "primer-dimer")),
    Setting("gel.review", "gel", "Confirm gel calls with me",
            "Pause after the genotype or digest calls so you can accept or correct each lane's call.", "boolean", True),
    # qPCR
    Setting("qpcr.method", "qpcr", "Relative quantification method",
            "auto: 2^-ddCt (Livak) when efficiencies are 90-110% or unmeasured, Pfaffl with the measured "
            "efficiencies otherwise; or always livak / always pfaffl.", "choice", None,
            choices=("auto", "livak", "pfaffl", "qbase"), tool="qpcr_relative_expression", arg="method",
            words=("quantification method", "relative quantification", "qpcr method", "ddct method"),
            choice_words=_choice_words(("auto", "automatic (Livak or Pfaffl)", "automatic"),
                                       ("livak", "Livak (2^-ΔΔCt)", "livak|2^-ddct|2^-δδct|2-ddct|ddct|δδct|delta delta ct|delta-delta ct"),
                                       ("pfaffl", "Pfaffl", "pfaffl|efficiency corrected|efficiency-corrected"),
                                       ("qbase", "qbase", "qbase|qbase+"))),
    Setting("qpcr.rep_sd_max", "qpcr", "Replicate SD limit",
            "Technical replicate sets with a larger Ct SD are flagged and the replicate furthest from the median is "
            "proposed as an outlier (never removed without you).", "number", None, 0.05, 2, tool="qpcr_load",
            arg="rep_sd_max", unit="Ct"),
    Setting("qpcr.melt_secondary_ratio", "qpcr", "Second melt peak limit",
            "A second melt peak higher than this fraction of the main peak is flagged.", "number", None, 0.05, 0.9,
            tool="qpcr_melt_curves", arg="secondary_ratio"),
    Setting("qpcr.melt_tm_tolerance", "qpcr", "Tm tolerance",
            "A main melt peak further than this from the target's Tm is flagged as a different product.", "number",
            None, 0.2, 5, tool="qpcr_melt_curves", arg="tm_tolerance", unit="°C"),
    Setting("qpcr.genorm_v_cutoff", "qpcr", "geNorm V cutoff",
            "Number of reference genes: the smallest n whose pairwise variation V is below this.", "number", None,
            0.05, 0.5, tool="qpcr_reference_stability", arg="v_cutoff"),
    Setting("qpcr.loq_cv_pct", "qpcr", "LOQ precision",
            "The limit of quantification is the lowest standard with a CV at most this.", "number", None, 5, 100,
            tool="qpcr_absolute_quantification", arg="loq_cv_pct", unit="%"),
    Setting("qpcr.review", "qpcr", "Confirm qPCR with me",
            "Pause after relative expression so you can check outliers, melt curves, reference genes, calibrator "
            "and method.", "boolean", True),
    Setting("qpcr.reference_genes", "qpcr", "Reference genes",
            "Comma-separated reference (housekeeping) genes, e.g. GAPDH,ACTB; several are combined by geometric mean.",
            "text", None, tool="qpcr_relative_expression", arg="reference_genes"),
    # multiplex immunoassays (assays/multiplex.py, tools_multiplex.py)
    Setting("multiplex.min_beads", "multiplex", "Minimum beads per region",
            "Wells with fewer beads in an analyte's region are flagged (their MFI is the median of few beads). Luminex "
            "practice is often 35-50.", "number", 50, 1, 1000, tool="multiplex_load", arg="min_beads",
            unit="beads", words=("bead count", "beads per region", "minimum beads")),
    Setting("multiplex.model", "multiplex", "Multiplex curve model",
            "auto: the 4PL unless the 5PL fits significantly better (F test p < 0.05, at least 6 standards); or always "
            "4PL / 5PL.", "choice", None, choices=("auto", "4pl", "5pl"), tool="multiplex_analyze", arg="model",
            words=("multiplex model", "luminex model", "bead assay curve")),
    Setting("multiplex.units", "multiplex", "Multiplex units", "Units of the standards and results (from the file "
            "when it says).", "text", None, tool="multiplex_load", arg="units"),
    Setting("multiplex.dilution", "multiplex", "Multiplex sample dilution", "Dilution factor of every sample "
            "(replaces the file's).", "number", None, 1, 1e6, tool="multiplex_load", arg="dilution"),
    Setting("multiplex.review", "multiplex", "Confirm standard curves with me",
            "Pause after the multiplex curves are fitted so you can accept or exclude analytes and change a model.",
            "boolean", True),
    # --- calcium imaging ---
    Setting("calcium.frame_rate_hz", "calcium", "Frame rate",
            "Frames per second of the movies, when the files do not store it (no rates or kinetics without one).",
            "number", None, 0.01, 10000, tool="calcium_load", arg="frame_rate_hz", unit="Hz",
            words=("frame rate", "acquisition rate", "imaging rate")),
    Setting("calcium.cell_diameter_um", "calcium", "Cell diameter",
            "Soma diameter used to find ROIs (12 µm when not set).", "number", None, 1, 200,
            tool="calcium_detect_rois", arg="cell_diameter_um", unit="µm", words=("soma diameter", "cell size")),
    Setting("calcium.neuropil_r", "calcium", "Neuropil coefficient",
            "r in F = F_ROI − r × F_neuropil (0.7 when not set; 0 turns neuropil subtraction off).", "number", None,
            0, 1.5, tool="calcium_traces", arg="neuropil_r", words=("neuropil coefficient", "neuropil factor")),
    Setting("calcium.baseline_window_s", "calcium", "Baseline window",
            "Length of the rolling-percentile baseline F0 (30 s when not set).", "number", None, 1, 3600,
            tool="calcium_traces", arg="baseline_window_s", unit="s", words=("baseline window", "f0 window")),
    Setting("calcium.baseline_percentile", "calcium", "Baseline percentile",
            "Percentile of the rolling baseline F0 (10th when not set).", "number", None, 1, 50,
            tool="calcium_traces", arg="baseline_percentile", words=("baseline percentile", "f0 percentile")),
    Setting("calcium.event_threshold_mad", "calcium", "Event threshold",
            "Events must rise this many robust SDs of the noise above baseline (3 when not set).", "number", None, 1, 20,
            tool="calcium_events", arg="threshold_mad", words=("event threshold", "mad threshold")),
    Setting("calcium.review", "calcium", "Confirm ROIs with me",
            "Pause after event detection so you can remove ROIs that are not cells and check the trace parameters.",
            "boolean", True),
    # --- end calcium imaging ---
    # figures (figstyle.py): the lab's default journal preset and significance labels
    Setting("figures.journal", "figures", "Figure format",
            "Size rules for new figures (widths, text sizes, panel letters, thinnest line) from a journal's author "
            "guide; not a style. Standard (Cell Press's rules) when not set.", "choice",
            None, choices=("nature", "cell", "science", "sciadv", "plos", "poster"), words=("format", "journal format"),
            choice_words=_choice_words(
                ("nature", "Compact", "compact|nature"), ("cell", "Standard", "standard|cell press|cell"),
                ("science", "Narrow column", "narrow column|narrow|science"),
                ("sciadv", "Myriad sans", "myriad sans|myriad|science advances|sciadv"),
                ("plos", "Large type", "large type|plos"), ("poster", "Poster", "poster"))),
    Setting("figures.palette", "figures", "Palette",
            "The colours new figures start in (Okabe–Ito when not set); each figure can still change it in the "
            "Figures editor.", "choice", None, choices=tuple(_fs.CATEGORICAL),
            words=("palette", "colours", "colors", "colour scheme", "color scheme"), choice_words=_palette_words()),
    Setting("figures.show_as", "figures", "Show data as",
            "How new figures show groups of points (automatic when not set: dots + mean ± SD for n < 20, a box "
            "above); a form the data cannot support falls back to automatic.", "choice", None,
            choices=tuple(_fs.FORM_ORDER), words=("show data as", "chart form", "chart type", "plot type"),
            choice_words=_form_words()),
    Setting("figures.error", "figures", "Error bars",
            "The error bars new figures draw (SD when not set); qPCR fold changes keep their stored 95% CI.",
            "choice", None, choices=("sd", "sem", "ci95"), words=("error bars", "error bar", "errors", "whiskers"),
            choice_words=_choice_words(("sd", "SD", "sd|standard deviation|standard deviations"),
                                       ("sem", "SEM", "sem|s.e.m.|standard error|standard errors"),
                                       ("ci95", "95% CI", "95% ci|95 % ci|95 ci|ci95|confidence interval|confidence intervals"))),
    Setting("figures.show_ns", "figures", "Show “ns” on brackets",
            "With stars, label pairs over P = 0.05 “ns” instead of leaving them out (exact P is the default).",
            "boolean", False, words=("ns", "n.s.", "not significant")),
    # agent
    Setting("agent.ask_questions", "agent", "Ask me when the sheet is unclear",
            "Let the agent pause to ask you about missing information instead of assuming.", "boolean", True),
    Setting("agent.max_turns", "agent", "Step limit", "Most model steps one analysis may take.", "integer", 80,
            10, 300),
    Setting("agent.temperature", "agent", "Model temperature",
            "0 gives the same analysis each time; higher values vary between runs.", "number", 0.0, 0, 1.5),
    Setting("agent.custom_steps", "agent", "Custom analysis steps",
            "When no built-in tool covers the data, the agent may write a short Python step that runs in a sandbox; "
            "its results are marked not validated. Ask: you review each step's code and a dry run before it is used "
            "(batch runs run it and flag it as unreviewed). On: run without review. Off: never offered.",
            "choice", "ask", choices=("off", "ask", "on"), words=("custom steps", "custom step", "custom code"),
            choice_words=_choice_words(("off", "Off", "off|never|no custom"), ("ask", "Ask me", "ask|review"),
                                       ("on", "On", "on|always|without review"))),
    Setting("agent.custom_step_timeout_s", "agent", "Custom step time limit",
            "Seconds one custom step may run before it is stopped.", "integer", 60, 5, 600, unit="s"),
    # Auto mode (explore.py) and extra packages for custom steps (extensions.py)
    Setting("agent.explore_turns", "agent", "Auto mode: exploration steps",
            "In Auto mode, after answering the sheet's question, the most model steps spent exploring what else the "
            "data show (0: the standard extended analyses only, written up from their stored results).", "integer",
            12, 0, 60, words=("exploration steps", "explore steps", "auto mode steps")),
    Setting("agent.explore_minutes", "agent", "Auto mode: exploration time",
            "In Auto mode, the most minutes the exploration after the question may take.", "number", 10, 0.5, 120,
            unit="min", words=("exploration time", "explore time", "auto mode time")),
    Setting("agent.extra_packages", "agent", "Extra Python packages for custom steps",
            "Whether the agent may ask to add a Python package from PyPI for a custom step no built-in tool covers. "
            "Ask: you approve each package (name, exact version, licence) before it is installed into BioAnalyst's "
            "separate extensions environment, never the app's own. Off: never asked. Batch runs never add packages.",
            "choice", "ask", choices=("off", "ask"), words=("extra packages", "python packages", "pip packages"),
            choice_words=_choice_words(("off", "Off", "off|never"), ("ask", "Ask me", "ask|approve"))),
)
# bulk RNA-seq and proteomics (tools_bulkrna.py, tools_proteomics.py)
SCHEMA = SCHEMA + (
    Setting("bulkrna.de_method", "bulkrna", "Differential expression method",
            "Unset: nb_glm (negative-binomial GLM, the counts model) when a group has 4 or fewer samples, voom "
            "(limma-voom) otherwise. Or always voom, trend (limma-trend on log-CPM) or nb_glm.", "choice", None, choices=("voom", "trend", "nb_glm"), tool="bulk_de", arg="method",
            words=("de method", "differential expression method", "rna-seq method"),
            choice_words=_choice_words(("voom", "limma-voom", "voom|limma-voom|limma voom"),
                                       ("trend", "limma-trend", "limma-trend|limma trend|trend"),
                                       ("nb_glm", "negative-binomial GLM", "deseq2|edger|nb glm|negative binomial"))),
    Setting("bulkrna.normalization", "bulkrna", "Library normalization", "TMM (edgeR) or median of ratios (DESeq2).",
            "choice", None, choices=("tmm", "median_ratio"), tool="bulk_normalize", arg="method",
            words=("normalization", "library normalization")),
    Setting("bulkrna.review", "bulkrna", "Confirm the design and outliers with me",
            "Pause after differential expression so you can check the design, the contrasts and the outlier decision.",
            "boolean", True),
    Setting("proteomics.imputation", "proteomics", "Missing-value imputation",
            "none (test observed values), downshift (Perseus-style normal below detection) or knn.", "choice", None,
            choices=("none", "downshift", "knn"), tool="prot_impute", arg="method", words=("imputation", "impute")),
    Setting("proteomics.normalization", "proteomics", "Normalization",
            "auto (none for MaxLFQ values, else median centring), median or none.", "choice", None,
            choices=("auto", "median", "none"), tool="prot_process", arg="normalization"),
    Setting("proteomics.single_peptide", "proteomics", "One-peptide protein groups",
            "flag (keep and mark them) or filter (remove them).", "choice", None, choices=("flag", "filter"),
            tool="prot_filter", arg="single_peptide", words=("single peptide", "one peptide", "one-hit wonders")),
    Setting("proteomics.min_valid", "proteomics", "Minimum valid values per group",
            "A protein group is kept with at least this many quantified samples in at least one group.", "integer",
            None, 1, 50, tool="prot_filter", arg="min_valid"),
    Setting("proteomics.review", "proteomics", "Confirm the design and outliers with me",
            "Pause after the test so you can check the design, the contrasts and the outlier decision.", "boolean",
            True),
)
# survival / tumour growth (begin)
SCHEMA = SCHEMA + (
    Setting("survival.volume_formula", "survival", "Tumour volume formula",
            "How caliper length L (the longer diameter) and width W give the volume: L × W² / 2 (the usual), "
            "π/6 × L × W², π/6 × (L × W)^1.5, or the volume column of the file.", "choice", None,
            choices=("lw2_half", "pi6_lw2", "pi6_lw_15", "given"), tool="survival_load", arg="volume_formula",
            words=("volume formula", "tumour volume", "tumor volume", "caliper"),
            choice_words=_choice_words(("lw2_half", "L × W² / 2", "lw2/2|l*w^2/2|half"),
                                       ("pi6_lw2", "π/6 × L × W²", "pi/6|ellipsoid"),
                                       ("pi6_lw_15", "π/6 × (L × W)^1.5", "1.5"),
                                       ("given", "Volume column of the file", "given|file volume"))),
    Setting("survival.weight_loss_limit_pct", "survival", "Body-weight loss limit",
            "Animals that lose more than this % of their first body weight are flagged (often a humane endpoint).",
            "number", None, 5, 50, tool="survival_load", arg="weight_loss_limit_pct", unit="%",
            words=("weight loss", "body weight")),
    Setting("survival.review", "survival", "Confirm event coding and endpoints with me",
            "Pause after loading survival or tumour data so you can confirm which values are events and which "
            "reasons for removal count as events, before anything is analysed.", "boolean", True),
)
# survival / tumour growth (end)
# the lab's cluster (compute.py): the few heavy steps run as Slurm jobs on a compute node. Not tool arguments; the
# tools read them from ws.settings. Off by default, so a lab without a cluster computes everything where it did.
SCHEMA = SCHEMA + (
    Setting("compute.slurm", "compute", "Run heavy steps on the cluster (Slurm)",
            "Run the heaviest steps (scRNA-seq processing of large datasets, Cellpose and StarDist segmentation) as "
            "Slurm jobs on a compute node; everything else stays where the analysis runs. Needs sbatch where the "
            "analysis server runs (a cluster login node) and a run folder the compute nodes can read.", "boolean",
            False, words=("slurm", "hpc", "sbatch")),
    Setting("compute.partition", "compute", "Partition", "Slurm partition (queue) for the jobs; unset: the "
            "cluster's default.", "text", None, words=("partition", "queue")),
    Setting("compute.account", "compute", "Account", "Slurm account the jobs are charged to; unset: your default.",
            "text", None, words=("slurm account", "allocation")),
    Setting("compute.time_limit", "compute", "Time limit",
            "Wall time one job may run, as Slurm writes it (HH:MM:SS, or D-HH:MM:SS); the job is stopped after it.",
            "text", "02:00:00", words=("time limit", "wall time", "walltime")),
    Setting("compute.memory", "compute", "Memory", "Memory per job, as Slurm writes it (e.g. 64G, 500M).", "text",
            "64G", words=("job memory",)),
    Setting("compute.cpus", "compute", "CPUs per job", "CPU cores per job (--cpus-per-task).", "integer", 8, 1, 256),
    Setting("compute.gpus", "compute", "GPUs per job",
            "GPUs per job (--gres=gpu:N); 0 asks for none. Cellpose and StarDist use one when they get it.",
            "integer", 0, 0, 16),
    Setting("compute.scrna_min_cells", "compute", "scRNA-seq: cluster from this many cells",
            "scRNA-seq processing (normalization to clustering) runs on the cluster from this many cells; smaller "
            "datasets are processed where the analysis runs, which is quicker than waiting in the queue.",
            "integer", 150000, 0, 100_000_000, unit="cells"),
)
BY_KEY = {s.key: s for s in SCHEMA}
PINS = {(s.tool, s.arg): s for s in SCHEMA if s.tool}


class SettingError(ValueError):
    pass


def coerce(key, value):
    """Check and convert one value for its setting. None clears it (back to the default)."""
    s = BY_KEY.get(key)
    if s is None:
        raise SettingError(f"unknown setting {key!r}")
    if value is None or value == "":
        return None
    try:
        if s.type == "boolean":
            if isinstance(value, str):
                if value.lower() not in ("true", "false", "yes", "no", "1", "0"):
                    raise ValueError(value)
                value = value.lower() in ("true", "yes", "1")
            v = bool(value)
        elif s.type == "integer":
            v = int(value)
            if float(value) != v:
                raise ValueError(value)
        elif s.type == "number":
            if key == "ihc.positive_threshold" and str(value).lower() == "auto":
                return "auto"
            v = float(value)
        elif s.type == "choice":
            v = str(value)
            if v not in s.choices:
                raise SettingError(f"{s.label}: choose one of {', '.join(s.choices)}")
        else:
            v = str(value).strip()
    except (TypeError, ValueError):
        raise SettingError(f"{s.label}: {value!r} is not a valid {s.type}") from None
    if s.type in ("number", "integer") and ((s.min is not None and v < s.min) or (s.max is not None and v > s.max)):
        raise SettingError(f"{s.label}: {v} is outside {s.min}-{s.max}")
    if key in SLURM_FORMATS:          # these go into a batch script's #SBATCH lines: only what Slurm itself accepts
        pattern, example = SLURM_FORMATS[key]
        if not re.fullmatch(pattern, v, re.IGNORECASE):
            raise SettingError(f"{s.label}: {v!r} is not in Slurm's form ({example})")
        v = v.upper() if key == "compute.memory" else v
    return v


SLURM_FORMATS = {
    "compute.partition": (r"[A-Za-z0-9_.-]+(,[A-Za-z0-9_.-]+)*", "a partition name, or several separated by commas"),
    "compute.account": (r"[A-Za-z0-9_.-]+", "an account name"),
    "compute.time_limit": (r"(\d+-\d{1,2}(:\d{1,2}){0,2}|\d+(:\d{1,2}){0,2}|unlimited|infinite)",
                           "e.g. 02:00:00, 90 (minutes) or 1-12:00:00"),
    "compute.memory": (r"\d+[KMGT]?", "e.g. 64G or 500M"),
}


def clean(values):
    """A checked copy of {key: value}, without cleared values."""
    out = {}
    for k, v in (values or {}).items():
        v = coerce(k, v)
        if v is not None:
            out[k] = v
    return out


def load(path):
    p = Path(path)
    if not p.exists():
        return {}
    try:
        return clean(json.loads(p.read_text()))
    except (json.JSONDecodeError, SettingError):
        return {}


def save(path, values):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    vals = clean(values)
    p.write_text(json.dumps(vals, indent=1, sort_keys=True))
    return vals


def merge(*levels):
    """Lab, then experiment, then run settings: later levels win."""
    out = {}
    for lv in levels:
        out.update(clean(lv))
    return out


def effective(values):
    """Every setting with its value in force and where it comes from (for the settings panel)."""
    vals = clean(values)
    out = [{**{k: v for k, v in asdict(s).items() if k not in ("words", "choice_words")}, "choices": list(s.choices),
            "choice_labels": choice_labels(s), "value": vals.get(s.key, s.default), "pinned": s.key in vals}
           for s in SCHEMA]
    for row in out:                    # the palette setting is chosen from strips: each palette's colours and checks
        if row["key"] == "figures.palette":
            info = {p["key"]: p for p in _fs.palette_info()}
            row["palettes"] = [{k: info[c].get(k) for k in ("key", "name", "colors", "kind", "group", "labels",
                                                            "cvd_safe", "check_text", "harmony", "note")}
                               for c in row["choices"] if c in info]
            row["palette_groups"] = [{"key": k, "name": n} for k, n in _fs.PALETTE_GROUPS
                                     if any(p["group"] == k for p in row["palettes"])]
    return out


def choice_labels(s):
    """{choice: readable name} of a choice setting (its own value when it has no other name)."""
    names = {v: name for v, name, _ in s.choice_words}
    return {c: names.get(c, c.replace("_", " ")) for c in s.choices}


def value_words(key, value):
    """A value as people read it: 'Tol muted' for figures.palette 'muted', 'On' / 'Off', '150', 'not set'."""
    s = BY_KEY.get(key)
    if value is None or value == "":
        return "not set" + (f" ({value_words(key, s.default)})" if s is not None and s.default is not None else "")
    if s is None:
        return str(value)
    if s.type == "boolean":
        return "On" if value else "Off"
    if s.type == "choice":
        return choice_labels(s).get(value, str(value))
    return (f"{value:g}" if isinstance(value, float) else str(value)) + (f" {s.unit}" if s.unit else "")


def apply_pins(tool_name, args, values):
    """Put pinned values into a tool call. Returns (args, notes) where notes say what was changed."""
    notes = []
    if not values:
        return args, notes
    args = dict(args)
    for (tool, arg), s in PINS.items():
        if tool != tool_name or s.key not in values:
            continue
        want = values[s.key]
        if args.get(arg) != want:
            if arg in args:
                notes.append(f"{arg}={args[arg]!r} replaced by the user's setting {s.label} = {want!r}")
            else:
                notes.append(f"{arg} set to the user's setting {s.label} = {want!r}")
            args[arg] = want
    return args, notes


def prompt_section(values):
    """Text for the system prompt: the settings the user pinned, so the model plans with them."""
    vals = clean(values)
    pinned = [s for s in SCHEMA if s.key in vals and s.tool]
    extra = ""
    if vals.get("flow.compensate") is True:
        extra = ("\n\nThe user asks to apply the files' spillover matrices: call flow_compensate with matrix \"file\" "
                 "right after flow_load and flow_declare_panel, before any transform or gate.\n")
    elif vals.get("flow.compensate") is False:
        extra = "\n\nThe user says the flow data are already compensated: do not compensate them again.\n"
    if not pinned:
        return extra
    lines = [f"- {s.label} ({s.tool} {s.arg}) = {vals[s.key]}{(' ' + s.unit) if s.unit else ''}" for s in pinned]
    return ("\n\nThe user fixed these settings; the tools use them whatever you pass, so plan with them:\n"
            + "\n".join(lines) + "\n" + extra)


@dataclass
class SettingsLevels:
    lab: dict = field(default_factory=dict)
    experiment: dict = field(default_factory=dict)
    run: dict = field(default_factory=dict)

    def merged(self):
        return merge(self.lab, self.experiment, self.run)
