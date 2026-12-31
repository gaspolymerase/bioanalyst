"""What each analysis step is, in bench words: the registry behind the Analysis stage's Steps, Result and Adjust panes.

Every tool the agent can call (tools.TOOLS) has an entry here, or a deliberate fallback built from its schema. An entry
gives the step

- a plain-language name ("Find the cells", not "Calcium detect rois"), which may use the call's arguments ({name});
- a one-line summary template filled from the stored results ("{sum:calcium/*/rois_detected} cells"), see fill();
- its parameters: plain name, unit, type, valid range or choices, default, one sentence on what it changes, whether a
  dry run can adjust it, and the goals a request in words maps to ("too many events" -> raise the threshold);
- which stored results are its key numbers, figures and tables (artifact ID patterns: `*` is one ID segment, `**` any
  number of them, {arg} the call's argument as an ID part).

Kinds: "load" (reads the files), "analysis", "stats" (a test), "output" (writes a table; shown once at the end),
"setup" (records conditions or exclusions; changed in Labeling, not here) and "hidden" (bookkeeping that changes no
result: reading the sheet, describing a channel, verify, finish, the review pauses).

    meta_for(op) -> StepMeta (the entry, or a fallback from the tool's schema with .fallback = True)
    fill(template, store, args) -> the summary line ("" when nothing it names is stored)
    REGISTRY: {op: StepMeta}
"""

import inspect
import math
import re
from dataclasses import dataclass, replace

MISSING = object()


@dataclass
class Param:
    key: str
    name: str
    unit: str = ""
    type: str = ""              # number | integer | choice | boolean | text | list | object | polygon (from the schema if "")
    min: float | None = None
    max: float | None = None
    choices: tuple = ()         # allowed values for "choice"; for numbers, special words also allowed (e.g. "auto")
    default: object = MISSING   # from the tool's signature when not given
    does: str = ""              # one sentence: what changing it does
    adjustable: bool = True     # a dry run can change it (False: shown, changed elsewhere or not at all)
    step: float | None = None   # slider step
    goals: tuple = ()           # ((regex over the scientist's words, "up" | "down" | value, reason), ...)

    def public(self):
        d = {k: getattr(self, k) for k in ("key", "name", "unit", "type", "min", "max", "does", "adjustable", "step")}
        d["choices"] = list(self.choices)
        d["default"] = None if self.default is MISSING else self.default
        return d


@dataclass
class Key:
    pattern: str
    label: str
    agg: str = "sum"            # sum | mean | min | max | each | count
    unit: str = ""


@dataclass
class StepMeta:
    op: str
    name: str
    summary: str = ""
    params: tuple = ()
    key: tuple = ()
    figures: tuple = ()
    tables: tuple = ()
    kind: str = "analysis"
    assay: str = ""
    merge: str = "once"         # once: repeated calls are one step; each: every call is its own step
    panels: tuple = ()          # final-figure panel IDs (fnmatch) that show this step's result; {arg} as in figures
    fallback: bool = False
    # how figures and panels combine in the Result pane: "" the figures, else the panels; "panels": the panels first
    # (the step's own result), then the figures; "figures": the figures first (a dry run redraws them), then the panels
    combine: str = ""

    def param(self, key):
        return next((p for p in self.params if p.key == key), None)


REGISTRY: dict[str, StepMeta] = {}


def _reg(op, name, summary="", params=(), key=(), figures=(), tables=(), kind="analysis", assay="", merge="once",
         panels=()):
    if not assay:
        assay = op.split("_")[0] if "_" in op else ""
    REGISTRY[op] = StepMeta(op, name, summary, tuple(params), tuple(key), tuple(figures), tuple(tables), kind,
                            assay, merge, tuple(panels))


def _hidden(*ops, assay=""):
    for op in ops:
        _reg(op, op.replace("_", " ").capitalize(), kind="hidden", assay=assay)


P, K = Param, Key
AUTO = ("auto",)
AUTO_B = ("auto", "auto_batch")
IMG = P("images", "Images", type="list", adjustable=False, does="Which images the step ran on (all when empty).")
MOV = P("images", "Movies", type="list", adjustable=False, does="Which movies the step ran on (all when empty).")
STK = P("images", "Stacks", type="list", adjustable=False, does="Which stacks the step ran on (all when empty).")
EXCL_WELLS = P("exclude_wells", "Wells left out", type="list", adjustable=False,
               does="Wells left out of the fit (change them on the plate map in Adjust).")
OUTLIERS = P("outliers", "Outlier check", type="choice", choices=("rout", "grubbs", "none"),
             does="How replicate wells are checked for outliers; candidates are proposed, never removed.")
OUTLIER_Q = P("outlier_q", "Outlier false-discovery rate", "%", min=0.1, max=10, step=0.1,
              does="ROUT Q: higher flags more wells as outlier candidates.")
BLANK = P("blank_subtract", "Subtract the blank", type="boolean",
          does="Subtract the mean of the blank wells from every well first.")

# ---------------------------------------------------------------- bookkeeping: changes no result
_hidden("read_file", "list_files", "list_artifacts", "verify", "acknowledge", "finish", "ask_user",
        "propose_labels", "propose_plan", "flow_channel_summary", "flow_scatter_summary", "flow_tree",
        "review_gates", "review_labels", "review_plate", "review_qpcr", "review_cells", "review_blot", "review_gel",
        "review_calcium", "review_multiplex", "review_omics", "review_survival", "request_package")

# ---------------------------------------------------------------- shared steps
_reg("record_conditions", "Record the groups", "{len:conditions} samples", kind="setup",
     assay="study", params=[P("conditions", "Conditions", type="object", adjustable=False,
                              does="Each sample's group and conditions; change them in Labels.")])
_reg("exclude_samples", "Leave samples out", "{arg:samples}: {arg:reason}", kind="setup", assay="study",
     params=[P("samples", "Samples", type="list", adjustable=False, does="Samples left out of every result."),
             P("reason", "Reason", type="text", adjustable=False, does="Why they were left out.")])
_reg("compare_groups", "Compare the groups ({name})",
     "{val:stats/{name}/test}[, p = {val:stats/{name}/p}]", kind="stats", assay="study", merge="each",
     params=[P("design", "Test design", type="choice", choices=("two_group", "multi_group", "paired", "repeated",
                                                                "two_group_rank", "paired_rank", "multi_group_rank"),
               does="Which test compares the groups: two groups (Welch t), several (ANOVA with Tukey), paired, "
                    "or repeated measures (mixed model); or rank-based: Mann-Whitney, Wilcoxon signed-rank, "
                    "Kruskal-Wallis with Dunn."),
             P("group_field", "Groups from", type="text", adjustable=False, does="The condition field that holds the groups."),
             P("subject_field", "Subjects from", type="text", adjustable=False,
               does="The condition field that says which samples come from one subject (paired and repeated designs)."),
             P("value_id", "Value compared", type="text", adjustable=False, does="The per-sample value that is compared."),
             P("order", "Reference group first", type="list", adjustable=False, does="The order of the groups."),
             P("transform", "Scale of the test", type="choice", choices=("none", "log", "log2", "log10", "logit"),
               does="Log for concentrations, ratios and fold changes (results come back as ratios); logit for "
                    "fractions or percentages (odds ratios)."),
             P("censored", "Values outside the range", type="choice",
               choices=("rank", "half_lloq", "tobit", "exclude"),
               does="How samples stored as <LLOQ or >ULOQ enter the test: ranked at the bottom or top, set to half "
                    "the LLOQ (with a check at 0 and the LLOQ), modelled as censored at their limit (Tobit), or left "
                    "out (biased)."),
             P("df_method", "Degrees of freedom (mixed model)", type="choice",
               choices=("satterthwaite", "kenward_roger", "between_within"),
               does="For repeated measures: Satterthwaite (default), Kenward-Roger (also adjusts the standard "
                    "errors; better with few subjects and unbalanced data), or the conservative between-within "
                    "count.")],
     key=[K("stats/{name}/p", "p-value", "each"), K("stats/{name}/mean/*", "group mean", "each")])
# the statistics guide (tools_statsguide.py): a lookup that changes no result
_reg("stats_advice", "Stats advice", kind="hidden", assay="study",
     params=[P("assay", "Experiment type", type="text", adjustable=False, does="Which experiment the advice is for."),
             P("question", "Question", type="text", adjustable=False, does="The question in words."),
             P("design", "Test design", type="text", adjustable=False, does="The design the advice is about."),
             P("n_per_group", "Replicates per group", type="integer", adjustable=False,
               does="Biological replicates in the smallest group (pairs if paired)."),
             P("paired", "Paired", type="boolean", adjustable=False, does="Whether each subject is measured under "
                                                                          "every condition."),
             P("groups", "Groups", type="integer", adjustable=False, does="How many groups are compared.")])
# counts against expected ratios (tools_ratio.py)
_reg("ratio_test", "Ratio test: {name}", "{val:stats/ratio/{name}/test}[, p = {val:stats/ratio/{name}/p}]",
     assay="study", kind="stats",
     params=[P("name", "Name", type="text", adjustable=False, does="The test's name in the stored results."),
             P("counts", "Counts", type="object", adjustable=False,
               does="Where the counts per category come from (stored results, a table column, stored calls)."),
             P("expected", "Expected ratio", type="text", adjustable=False,
               does="The ratio the counts are tested against, e.g. 1:2:1."),
             P("method", "Test", type="choice", choices=("auto", "chisq", "exact"), adjustable=False,
               does="Chi-square when every expected count is at least 5, else the exact test (auto).")],
     key=[K("stats/ratio/{name}/p", "p-value", "each"),
          K("stats/ratio/{name}/cat/*/observed_prop", "observed proportion", "each")])
_reg("custom_step", "Custom step: {name}", "{count:custom/{name}/**} stored results", assay="custom", merge="each",
     params=[P("purpose", "What it computes", type="text", adjustable=False, does="The step's purpose in words."),
             P("code", "Code", type="text", adjustable=False, does="The step's Python code (shown in the Steps detail)."),
             P("inputs", "Inputs", type="list", adjustable=False, does="The files or stored tables it reads.")],
     figures=["custom/{name}/*"], key=[K("custom/{name}/*", "result", "each")])
_reg("write_metrics_csv", "Write the table", "{arg:filename}", kind="output", assay="flow")
_reg("write_values_csv", "Write the table", "{arg:filename}", kind="output", assay="study")
_reg("write_stored_table", "Write the table", "{arg:filename} from {arg:table}", kind="output", assay="study")
_reg("write_elisa_csv", "Write the table", "{arg:filename}", kind="output", assay="elisa",
     params=[P("what", "Table", type="choice", choices=("samples", "standards"), adjustable=False,
               does="Sample concentrations, or one row per standard (nominal, OD, back-calculated, recovery).")])
_reg("flow_write_assignments", "Write each event's population", "{arg:filename}", kind="output", assay="flow")
for _op in ("bulk_write_table", "calcium_write_table", "gel_write_table", "ihc_write_table", "ihc3d_write_table",
            "multiplex_write_table", "plate_write_table", "prot_write_table", "qpcr_write_table", "scrna_write_table",
            "survival_write_table", "wb_write_table"):
    _reg(_op, "Write the table", "{arg:filename}", kind="output")
_reg("prot_write_table", "Write the table", "{arg:filename}", kind="output",
     params=[P("tested_only", "Tested groups only", type="boolean", adjustable=False,
               does="For the DE table: only the protein groups that were tested.")])
_reg("bulk_write_table", "Write the table", "{arg:filename}", kind="output",
     params=[P("fdr", "Summary false discovery rate", min=0.0001, max=1, step=0.001, adjustable=False,
               does="For the summary table: genes with an FDR at most this are counted up or down."),
             P("min_lfc", "Summary smallest fold change", "log2", min=0, max=20, step=0.1, adjustable=False,
               does="For the summary table: genes count only when |log2 fold change| is above this.")])

# ---------------------------------------------------------------- flow cytometry
_reg("flow_load", "Load the files", "{res:samples|len} samples, {res:samples.*.events|sum} events", kind="load",
     params=[P("files", "Files", type="list", adjustable=False, does="Which FCS files were read (all when empty).")],
     key=[K("flow/*/root/count", "events", "each")])
_reg("flow_declare_panel", "Record the panel", "{arg:panel}", kind="load",
     params=[P("panel", "Panel", type="object", adjustable=False, does="Which stain is on each detector.")])
_reg("flow_compensate", "Compensate spillover", "{res:compensated|len} files[, {arg:matrix} matrix]",
     params=[P("matrix", "Spillover matrix", type="choice", choices=("file",), adjustable=False,
               does="'file' uses each file's own spillover matrix.")], tables=["flow/*/compensation"])
_reg("flow_set_transform", "Set the display scale", "{arg:kind} on {arg:channel}[, cofactor {arg:cofactor}]",
     params=[P("kind", "Scale", type="choice", choices=("none", "asinh", "log10"),
               does="The scale the channel is gated on; fixed cuts on this channel are on this scale."),
             P("cofactor", "Asinh cofactor", min=5, max=2000, step=5,
               does="Where asinh turns from linear to logarithmic: smaller spreads the dim events more."),
             P("channel", "Channel", type="text", adjustable=False, does="The channel the scale is for.")])
_reg("flow_gate", "Gate {name}", "{range:flow/*/{name}/pct_of_parent}% of {arg:parent}", merge="each",
     params=[P("rules", "Cut", type="threshold", does="Where the gate cuts; drag it on the plot or type it.")],
     key=[K("flow/*/{name}/pct_of_parent", "% of parent", "each", "%")])
_reg("flow_gate_2d", "Gate {name}", "{range:flow/*/{name}/pct_of_parent}% of {arg:parent}", merge="each",
     params=[P("polygon", "Gate shape", type="polygon", does="The gate's corners; drag them on the plot.")],
     key=[K("flow/*/{name}/pct_of_parent", "% of parent", "each", "%")])
_reg("flow_combine", "Combine into {name}", "{range:flow/*/{name}/pct_of_parent}%", merge="each",
     params=[P("include", "Included", type="list", adjustable=False, does="Populations joined."),
             P("exclude", "Taken out", type="list", adjustable=False, does="Populations removed.")],
     key=[K("flow/*/{name}/pct_of_parent", "% of parent", "each", "%")])
_reg("flow_cluster", "Cluster {parent}", "{arg:k} clusters", merge="each",
     params=[P("k", "Clusters", type="integer", min=2, max=20, step=1, does="How many clusters the population is split into."),
             P("channels", "Channels", type="list", adjustable=False, does="Channels clustered on.")])
_reg("flow_remove", "Remove {name}", "", merge="each", params=[P("name", "Population", type="text", adjustable=False)])
_reg("flow_metric", "Percent {numerator} of {denominator}", "{range:flow/metric/{name}/*}%", merge="each",
     params=[P("numerator", "Counted", type="text", adjustable=False, does="The population counted."),
             P("denominator", "Out of", type="text", adjustable=False, does="The population it is a percentage of.")],
     key=[K("flow/metric/{name}/*", "%", "each", "%")])

# ---------------------------------------------------------------- ELISA
_reg("elisa_analyze", "Fit the standard curve", "R² {val:elisa/{name}/fit/r2}, range {val:elisa/{name}/lloq} to "
     "{val:elisa/{name}/uloq}[, {count:elisa/{name}/*/conc} samples quantified]",
     params=[P("dilution", "Sample dilution", "x", min=1, max=10000, step=1,
               does="Every sample's concentration is multiplied by this dilution factor."),
             P("units", "Units", type="text", adjustable=False, does="Concentration units of the standards."),
             P("plate_file", "Plate", type="text", adjustable=False), P("layout_file", "Plate map", type="text", adjustable=False),
             P("standards_file", "Standards", type="text", adjustable=False),
             P("dilutions", "Per-sample dilutions", type="object", adjustable=False)],
     key=[K("elisa/{name}/fit/r2", "R²", "each"), K("elisa/{name}/lloq", "lower limit", "each"),
          K("elisa/{name}/uloq", "upper limit", "each"), K("elisa/{name}/*/conc", "concentration", "each")],
     figures=["elisa/{name}/fig/*"], panels=["elisa*"], assay="elisa")

# ---------------------------------------------------------------- plate reader
_reg("plate_load", "Load the plate", "{val:plate/{name}/format}", kind="load", assay="platereader",
     params=[P("readout", "Readout", type="choice", choices=("absorbance", "fluorescence", "luminescence"), adjustable=False),
             P("reader_max", "Reader saturation", min=0, max=1e9, does="Wells at or above this are saturated."),
             P("plate_file", "Plate file", type="text", adjustable=False), P("layout_file", "Plate map", type="text", adjustable=False)])
_reg("plate_load_kinetic", "Load the kinetic plate", "{val:plate/{name}/format}", kind="load", assay="platereader",
     params=[P("time_units", "Time units", type="choice", choices=("s", "min", "h"), adjustable=False),
             P("reader_max", "Reader saturation", min=0, max=1e9, does="Wells at or above this are saturated.")])
_reg("plate_qc", "Check the plate", "Z' {val:plate/{plate}/qc/zprime}", assay="platereader",
     params=[EXCL_WELLS], key=[K("plate/{plate}/qc/*", "quality", "each")])
_reg("plate_dose_response", "Fit the dose-response curves",
     "{count:plate/{plate}/*/ic50} compounds[, IC50 {range:plate/{plate}/*/ic50}]", assay="platereader",
     params=[P("direction", "Direction", type="choice", choices=("inhibition", "activation"),
               does="Whether the compound lowers (inhibition) or raises the signal."),
             P("constrain", "Plateaus", type="choice", choices=("auto", "none", "both"),
               does="auto fixes only plateaus the data do not reach; both fixes top and bottom at the controls."),
             P("ic50_type", "IC50 reported", type="choice", choices=("relative", "absolute"),
               does="relative = the curve midpoint; absolute = where the response crosses 50%."),
             P("hill", "Fixed Hill slope", min=0.1, max=10, step=0.1, does="Fix the steepness for every compound (empty = fitted)."),
             OUTLIERS, OUTLIER_Q, BLANK, EXCL_WELLS],
     key=[K("plate/{plate}/*/ic50", "IC50", "each"), K("plate/{plate}/*/r2", "R²", "each")],
     figures=["plate/{plate}/fig/dose_response"], panels=["plate*"])
_reg("plate_protein_quant", "Quantify against the standards", "{count:plate/{plate}/*/conc} samples quantified",
     assay="platereader",
     params=[P("model", "Curve model", type="choice", choices=("auto", "linear", "quadratic", "4pl", "5pl"),
               does="The standard-curve model; auto chooses linear or quadratic by an F-test."),
             P("weighting", "Weighting", type="choice", choices=("none", "1/y", "1/y2", "1/x", "1/x2"),
               does="Weights the standards so the low end counts more."),
             P("loq", "Quantifiable range from", type="choice", choices=("recovery", "standards")),
             P("dilution", "Sample dilution", "x", min=1, max=10000, step=1,
               does="Dilution for samples without one in the plate map."), OUTLIERS, OUTLIER_Q, BLANK, EXCL_WELLS],
     key=[K("plate/{plate}/*/conc", "concentration", "each")], figures=["plate/{plate}/fig/*"], panels=["plate*"])
_reg("plate_reporter", "Normalise the reporter", "{count:plate/{plate}/*/fold} conditions[, fold {range:plate/{plate}/*/fold}]",
     assay="platereader",
     params=[P("control", "Reference condition", type="text", adjustable=False), OUTLIERS, OUTLIER_Q, BLANK, EXCL_WELLS],
     key=[K("plate/{plate}/*/fold", "fold change", "each")], figures=["plate/{plate}/fig/*"], panels=["plate*"])
_reg("plate_kinetic", "Measure the rates", "{count:plate/{plate}/*/vmax} conditions", assay="platereader",
     params=[P("window", "Slope window", "points", type="integer", min=3, max=50, step=1,
               does="Points in the sliding window for the maximum slope: more smooths noise but blurs fast changes."),
             P("threshold", "Signal threshold", min=0, max=1e9, does="Time to reach this blank-subtracted signal is reported."),
             P("scale", "Scale", type="choice", choices=("linear", "log"), does="log fits growth rates and doubling times."),
             P("direction", "Direction", type="choice", choices=("increase", "decrease")), OUTLIERS, OUTLIER_Q, BLANK, EXCL_WELLS],
     key=[K("plate/{plate}/*/vmax", "Vmax", "each")], figures=["plate/{plate}/fig/*"], panels=["plate*"])

# ---------------------------------------------------------------- qPCR
_reg("qpcr_load", "Load the Ct values", "{count:qpcr/*/*/ct_mean} sample × target pairs", kind="load", assay="qpcr",
     params=[P("rep_sd_max", "Replicate SD limit", "Ct", min=0.05, max=2, step=0.05,
               does="Technical replicates further apart than this are flagged as outliers.",
               goals=(("outlier|replicate|too strict|flag", "up", "A looser SD limit flags fewer replicates."),)),
             P("exclude_wells", "Wells left out", type="object", adjustable=False, does="Wells left out, with the reason."),
             P("plate_map", "Plate map", type="text", adjustable=False)],
     key=[K("qpcr/*/*/ct_sd", "replicate SD", "max", "Ct")], figures=["qpcr/fig/*"])
_reg("qpcr_standard_curve", "Fit the standard curves", "efficiency {range:qpcr/*/efficiency}%", assay="qpcr",
     key=[K("qpcr/*/efficiency", "efficiency", "each", "%"), K("qpcr/*/r2", "R²", "each")],
     figures=["qpcr/fig/standard_curves"])
_reg("qpcr_melt_curves", "Check the melt curves", "", assay="qpcr",
     params=[P("secondary_ratio", "Second peak limit", min=0.05, max=1, step=0.05,
               does="A second melt peak above this fraction of the main one is flagged."),
             P("tm_tolerance", "Tm tolerance", "°C", min=0.2, max=5, step=0.1,
               does="A main peak further than this from the target's median Tm is a different product.")])
_reg("qpcr_reference_stability", "Rank the reference genes", "", assay="qpcr",
     params=[P("v_cutoff", "Pairwise variation cutoff (geNorm V)", min=0.05, max=0.5, step=0.01,
               does="The number of reference genes needed is the smallest with V below this.")],
     key=[K("qpcr/refs/*/genorm_M", "geNorm M", "each")])
_reg("qpcr_relative_expression", "Relative expression",
     "fold change {range:qpcr/*/group/*/fold_change}[ vs {arg:control_group}]", assay="qpcr",
     params=[P("method", "Method", type="choice", choices=("auto", "livak", "pfaffl", "qbase"),
               does="Livak assumes 100% efficiency; Pfaffl uses the measured efficiencies."),
             P("reference_genes", "Reference genes", type="list", adjustable=False, does="Genes the targets are normalised to."),
             P("control_group", "Control group", type="text", adjustable=False, does="The group fold changes are relative to.")],
     key=[K("qpcr/*/group/*/fold_change", "fold change", "each", "fold")], figures=["qpcr/fig/*"])
_reg("qpcr_absolute_quantification", "Absolute quantity", "", assay="qpcr",
     params=[P("loq_cv_pct", "Quantification CV limit", "%", min=5, max=100, step=1,
               does="The lowest standard with a back-calculated CV under this is the limit of quantification.")])

# ---------------------------------------------------------------- western blot
_reg("wb_load", "Load the blots", "{count:wb/*/image} images", kind="load", assay="westernblot",
     params=[P("inverted", "Bands are dark", type="choice", choices=("auto", "true", "false"), adjustable=False),
             P("imaging", "Imaging", type="choice", choices=("auto", "film", "digital"), adjustable=False)],
     figures=["wb/*/image"])
_reg("wb_detect_lanes", "Find the lanes ({blot})", "{val:wb/{blot}/n_lanes} lanes", assay="westernblot", merge="each",
     params=[P("n_lanes", "Lanes", type="integer", min=1, max=40, step=1, does="Every lane on the blot, the ladder included."),
             P("width_frac", "Lane width", min=0.3, max=1.0, step=0.05,
               does="Fraction of the lane spacing that is integrated."),
             P("lane_labels", "Lane labels", type="list", adjustable=False)],
     figures=["wb/{blot}/fig/overlay"])
_reg("wb_ladder", "Calibrate the size ladder", "", assay="westernblot")
_reg("wb_detect_bands", "Find the {target} bands", "found in {res:lanes.*.detected|sum} of {res:lanes|len} lanes", assay="westernblot",
     merge="each", params=[P("window", "Search window", "px", type="integer", min=3, max=200, step=1,
                             does="How far around the expected row the band is looked for."),
                           P("mw_kda", "Expected size", "kDa", min=5, max=500, does="Where to look, after the ladder.")],
     figures=["wb/{blot}/fig/overlay"])
_reg("wb_quantify", "Measure the {target} bands", "{res:lanes|len} lanes, {arg:background} background", assay="westernblot",
     merge="each",
     params=[P("background", "Background", type="choice", choices=("rolling_ball", "linear", "border_median", "none"),
               does="How the background under each band is estimated and subtracted."),
             P("radius_px", "Rolling-ball radius", "px", type="integer", min=2, max=200, step=1,
               does="Larger keeps more of broad bands; smaller removes more background."),
             P("max_saturated_pct", "Saturation limit", "%", min=0, max=20, step=0.5,
               does="Bands with more clipped pixels than this are flagged.")],
     key=[K("wb/{blot}/*/{target|lower}/density", "density", "each")], figures=["wb/{blot}/fig/overlay"])
_reg("wb_total_protein", "Measure total protein", "", assay="westernblot",
     params=[P("background", "Background", type="choice", choices=("border_median", "none")),
             P("border_px", "Border width", "px", type="integer", min=1, max=20, step=1)],
     figures=["wb/{blot}/fig/overlay"])
_reg("wb_normalize", "Normalise {target} to {loading}", "{res:lanes.*.normalized|range} × control",
     assay="westernblot", merge="each",
     params=[P("control_lanes", "Control lanes", type="list", adjustable=False, does="Lanes set to 1."),
             P("lane_offset", "Lane offset", type="integer", adjustable=False,
               does="Pairs target lane k with loading lane k + offset (two strips of one scan).")],
     key=[K("wb/{target_blot}/*/{target|lower}/normalized", "relative to control", "each")])
_reg("wb_linear_range", "Check the linear range", "", assay="westernblot")
_reg("wb_summarize", "Summarise per sample", "", assay="westernblot",
     params=[P("target", "Target", type="text", adjustable=False, does="The protein summarised (all when empty)."),
             P("replicate", "Biological replicate", type="object", adjustable=False,
               does="Which lanes come from one biological sample (a condition field or a map); their lanes and "
                    "blots are averaged first, and n counts biological replicates.")])

# ---------------------------------------------------------------- DNA gels
_reg("gel_load", "Load the gel", "{count:gel/*/image} images", kind="load", figures=["gel/*/image"],
     params=[P("inverted", "Bands are dark", type="choice", choices=("auto", "true", "false"), adjustable=False)])
_reg("gel_detect_lanes", "Find the lanes", "{val:gel/{gel}/n_lanes} lanes", merge="each",
     params=[P("n_lanes", "Lanes", type="integer", min=1, max=60, step=1, does="Every lane, ladders included."),
             P("width_frac", "Lane width", min=0.3, max=1.0, step=0.05, does="Fraction of the lane spacing in each profile."),
             P("lane_labels", "Lane labels", type="list", adjustable=False),
             P("borders", "Tray borders", type="choice", choices=("auto", "keep"),
               does="auto: strips of the tray or cassette at the image sides are not taken for lanes.")],
     figures=["gel/{gel}/fig/annotated"])
_reg("gel_ladder", "Fit the size ladder", "smile {val:gel/{gel}/ladder/smile_px} px", merge="each",
     params=[P("method", "Fit", type="choice", choices=("pchip", "southern", "piecewise_loglinear"),
               does="How size is interpolated between ladder bands."),
             P("ladder", "Ladder", type="text", adjustable=False),
             P("ladder_source", "Ladder source", type="text", adjustable=False)],
     key=[K("gel/{gel}/ladder/*/rms_pct", "fit error", "max", "%")], figures=["gel/{gel}/fig/ladder_fit"])
_reg("gel_detect_bands", "Find and size the bands", "{sum:gel/{gel}/*/n_bands} bands in {count:gel/{gel}/*/n_bands} lanes",
     merge="each",
     params=[P("min_snr", "Band signal-to-noise", min=1, max=30, step=0.5,
               does="A peak must stand this far above the lane's noise to count as a band.",
               goals=(("faint|missed|weak|more bands|too few", "down", "A lower signal-to-noise finds fainter bands."),
                      ("too many|noise|spurious|extra bands|false", "up", "A higher signal-to-noise keeps only clear bands."))),
             P("primer_dimer_max_bp", "Primer-dimer limit", "bp", min=20, max=300, step=5,
               does="Bands below this size are called primer dimers.")],
     key=[K("gel/{gel}/*/n_bands", "bands", "sum")], figures=["gel/{gel}/fig/annotated"])
_reg("gel_genotype", "Call the genotypes", "{count:gel/sample/*/genotype} samples called", merge="each",
     params=[P("tolerance_pct", "Size tolerance", "%", min=1, max=30, step=0.5,
               does="A band within this % of an allele's expected size counts as that allele.",
               goals=(("unexpected|no call|not called|mismatch", "up", "A wider tolerance matches bands a little off size."),)),
             P("alleles", "Expected bands", type="object", adjustable=False),
             P("controls", "Controls", type="object", adjustable=False)],
     key=[K("gel/sample/*/genotype", "genotype", "each")], figures=["gel/{gel}/fig/annotated", "gel/{gel}/fig/genotype_table"])
_reg("gel_digest", "Check the digests", "", merge="each",
     params=[P("tolerance_pct", "Size tolerance", "%", min=1, max=30, step=0.5,
               does="A band within this % of an expected fragment counts as it.")], figures=["gel/{gel}/fig/annotated"])

# ---------------------------------------------------------------- calcium imaging
_reg("calcium_load", "Load the movies", "{count:calcium/*/frames} movies, {mean:calcium/*/duration_s} s each",
     kind="load",
     params=[P("frame_rate_hz", "Frame rate", "Hz", min=0.1, max=1000, step=0.1,
               does="Frames per second; every time in seconds depends on it."),
             P("pixel_size_um", "Pixel size", "µm", min=0.01, max=50, step=0.01, does="Micrometres per pixel."),
             P("spatial_bin", "Spatial binning", type="integer", min=1, max=8, step=1, does="Pixels averaged together."),
             P("temporal_bin", "Temporal binning", type="integer", min=1, max=16, step=1, does="Frames averaged together."),
             P("files", "Files", type="list", adjustable=False)],
     key=[K("calcium/*/frames", "frames", "each")])
_reg("calcium_motion_correct", "Correct motion", "largest shift {max:calcium/*/motion/max_shift_px} px",
     params=[P("max_shift_px", "Largest shift allowed", "px", min=1, max=200, step=1,
               does="Larger estimated shifts count as failed frames."), MOV],
     key=[K("calcium/*/motion/max_shift_px", "largest shift", "max", "px")], figures=["calcium/*/fig/motion"])
_reg("calcium_detect_rois", "Find the cells",
     "{sum:calcium/*/rois_detected} cells[, {sum:calcium/*/rois_flagged_not_cells} flagged as not cell-like]",
     params=[P("method", "Detection", type="choice",
               choices=("auto", "cellpose", "correlation", "mean", "labels", "grid", "whole_field"),
               does="cellpose finds cells by their shape, silent ones too (auto uses it when it is installed); "
                    "correlation finds active cells; mean finds bright blobs on the mean image."),
             P("cell_diameter_um", "Cell diameter", "µm", min=2, max=60, step=0.5,
               does="The expected soma size: ROIs much smaller or larger than this are dropped.",
               goals=(("small cells|missed small|tiny", "down", "A smaller diameter keeps smaller cells."),
                      ("large cells|big cells|merged|two cells", "up", "A larger diameter keeps larger cells together."))),
             P("threshold", "Detection threshold", "robust SD", type="number", min=1, max=10, step=0.25,
               choices=AUTO, does="How far above the background a seed must be ('auto' = 3 robust SD).",
               goals=(("missed|edge|dim|faint|more cells|too few", 2.5,
                       "A lower detection threshold picks up dimmer cells, such as those near the edge."),
                      ("too many cells|not cells|background|false cells", 4.0,
                       "A higher detection threshold keeps only clearly active cells."))),
             P("min_area_px", "Smallest ROI", "px", min=1, max=10000, does="ROIs smaller than this are dropped."),
             P("max_area_px", "Largest ROI", "px", min=1, max=100000, does="ROIs larger than this are dropped."), MOV],
     key=[K("calcium/*/rois_detected", "cells found", "sum"), K("calcium/*/rois_flagged_not_cells", "flagged", "sum")],
     figures=["calcium/*/fig/rois"])
_reg("calcium_traces", "Measure the traces", "{sum:calcium/*/rois_used} cells measured[, noise {mean:calcium/*/noise_dff_median} dF/F]",
     params=[P("neuropil_r", "Neuropil correction", min=0, max=1, step=0.05,
               does="How much of the surrounding neuropil signal is subtracted from each cell.",
               goals=(("neuropil|contamination|background signal|halo", "up",
                       "More neuropil correction removes more of the surrounding signal."),)),
             P("baseline_window_s", "Baseline window", "s", min=2, max=600, step=1,
               does="The window the rolling baseline F0 is taken over: shorter follows slow drift more closely.",
               goals=(("drift|bleach|slow", "down", "A shorter baseline window follows slow drift."),)),
             P("baseline_percentile", "Baseline percentile", min=1, max=50, step=1,
               does="Which percentile of the window is the baseline F0."),
             P("baseline", "Baseline", type="choice", choices=("rolling", "period"), adjustable=False),
             P("remove_rois", "ROIs left out", type="choice", choices=("flagged",), adjustable=False,
               does="'flagged' leaves out ROIs flagged as not cell-like."), MOV],
     key=[K("calcium/*/rois_used", "cells measured", "sum"), K("calcium/*/noise_dff_median", "noise", "mean", "dF/F")])
_reg("calcium_events", "Detect events",
     "{sum:calcium/*/n_events} events, {mean:calcium/*/event_rate_per_min_mean} per cell per minute",
     params=[P("threshold_mad", "Event threshold", "robust SD", min=1, max=10, step=0.25,
               does="How far above the noise a peak must rise to count as an event.",
               goals=(("too many|fewer|false|noise|spurious|over-?count|events look", "up",
                       "A higher event threshold counts only clear transients, so noise is not counted as events."),
                      ("too few|more events|missed|miss|small events", "down",
                       "A lower event threshold counts smaller transients."))),
             P("min_duration_s", "Shortest event", "s", min=0.02, max=5, step=0.02,
               does="Peaks narrower than this are not events.",
               goals=(("short|brief|spike|fast noise", "up", "A longer minimum duration ignores brief spikes."),)),
             P("min_duration_frames", "Shortest event (frames)", type="integer", min=1, max=100, adjustable=False), MOV],
     key=[K("calcium/*/n_events", "events", "sum"), K("calcium/*/event_rate_per_min_mean", "event rate", "mean", "/min"),
          K("calcium/*/fraction_active_pct", "active cells", "mean", "%")],
     figures=["calcium/*/fig/raster", "calcium/*/fig/traces"])
_reg("calcium_stimulus", "Responses to the stimulus", "{mean:calcium/*/stim/responders_pct}% responders",
     params=[P("pre_s", "Before the stimulus", "s", min=0.2, max=60, step=0.1, does="The baseline window before each stimulus."),
             P("post_s", "After the stimulus", "s", min=0.5, max=120, step=0.5, does="How long after each stimulus is shown."),
             P("test", "Responder test", type="choice", choices=("auto", "wilcoxon", "zscore"),
               does="How a responding cell is decided."),
             P("stim_times_s", "Stimulus times", "s", type="list", adjustable=False), MOV],
     key=[K("calcium/*/stim/responders_pct", "responders", "mean", "%")], figures=["calcium/*/fig/stimulus"])
_reg("calcium_synchrony", "Measure synchrony", "{sum:calcium/*/sync/bursts} network bursts",
     params=[P("burst_fraction", "Burst participation", min=0.1, max=1, step=0.05,
               does="The share of cells that must fire together for a network burst."),
             P("min_burst_s", "Shortest burst", "s", min=0.05, max=10, step=0.05), MOV],
     key=[K("calcium/*/sync/bursts", "bursts", "sum"), K("calcium/*/sync/corr_mean", "mean correlation", "mean")])
_reg("calcium_summarize", "Summarise per {group_by}", "{count:calcium/sample/*/n_movies} samples",
     params=[P("group_by", "Group by", type="text", adjustable=False, does="Movies are averaged within each sample, or group.")],
     key=[K("calcium/sample/*/event_rate_per_min_mean", "event rate", "each", "/min")],
     figures=["calcium/fig/*"])

# ---------------------------------------------------------------- IHC / IF, 2-D
_reg("ihc_load", "Load the images", "{res:samples|len} samples, {count:ihc/*/pixel_size_um} images", kind="load", assay="ihc",
     params=[P("pixel_size_um", "Pixel size", "µm", min=0.01, max=50, step=0.01, does="Micrometres per pixel."),
             P("modality", "Modality", type="choice", choices=("auto", "brightfield", "fluorescence"), adjustable=False),
             P("flatfield", "Flat-field correction", type="choice", choices=("auto", "on", "off"),
               does="Correct uneven illumination before segmentation."),
             P("channel_names", "Channel names", type="list", adjustable=False)])
_reg("ihc_qc", "Check the images", "", assay="ihc",
     params=[P("tissue_od", "Tissue threshold", "OD", min=0.005, max=0.5, step=0.005,
               does="Mean optical density above glass that counts as tissue."), IMG])
_reg("ihc_flatfield", "Correct the illumination", "", assay="ihc", figures=["ihc/flatfield/*/fig"],
     params=[P("apply", "Apply", type="choice", choices=("on", "auto", "off")),
             P("method", "Surface", type="choice", choices=("polynomial", "gaussian")),
             P("sigma_frac", "Smoothing", min=0.02, max=0.5, step=0.01), IMG])
_reg("ihc_segment", "Find the nuclei", "{sum:ihc/*/nuclei/count} nuclei in {count:ihc/*/nuclei/count} images", assay="ihc",
     params=[P("nucleus_diameter_um", "Nucleus diameter", "µm", min=2, max=60, step=0.5,
               does="The expected nucleus size: sets smoothing, splitting and the size filter.",
               goals=(("merged|clumped|touching|under-?split", "down", "A smaller diameter splits touching nuclei more."),
                      ("over-?split|fragment|broken|split in two", "up", "A larger diameter keeps nuclei whole."))),
             P("threshold", "Threshold", choices=AUTO, min=0, max=65535,
               does="Intensity above which pixels are nuclear ('auto' from the image).",
               goals=(("missed|dim|faint|more nuclei", "down", "A lower threshold picks up dimmer nuclei."),)),
             P("method", "Method", type="choice", choices=("skimage", "cellpose", "stardist"), adjustable=False),
             P("exclude_border", "Drop edge nuclei", type="choice", choices=(False, True),
               does="Leave out nuclei touching the image edge (cut-off nuclei)."),
             P("channel", "Channel", type="text", adjustable=False), IMG],
     key=[K("ihc/*/nuclei/count", "nuclei", "sum")], figures=["ihc/*/fig/nuclei"])
_reg("ihc_positive_cells", "Call positive cells", "{range:ihc/*/*_pos/pct_of_nuclei}% positive", assay="ihc",
     params=[P("threshold", "Positivity threshold", choices=("auto", "auto_batch", "auto_image", "valley"), min=0, max=5,
               step=0.01, does="Marker intensity above which a cell is positive.",
               goals=(("too many positive|background|over-?call", "up", "A higher threshold calls fewer cells positive."),
                      ("too few positive|missed positive|under-?call|dim positive", "down",
                       "A lower threshold calls dimmer cells positive."))),
             P("measure", "Measure", type="choice", choices=("mean", "max", "median"), does="How the marker is summarised per nucleus."),
             P("ring_px", "Ring around the nucleus", "px", type="integer", min=0, max=30, step=1,
               does="Grow each nucleus by this much (0 for a nuclear stain)."),
             P("objects", "Objects", type="choice", choices=("auto", "nuclei", "marker"), adjustable=False), IMG],
     key=[K("ihc/*/*_pos/pct_of_nuclei", "% positive", "each", "%")], figures=["ihc/*/fig/*_pos"])
_reg("ihc_stained_area", "Measure the stained area", "{range:ihc/*/*/area_pct}% of tissue", assay="ihc",
     params=[P("threshold", "Stain threshold", choices=AUTO_B, min=0, max=3, step=0.01,
               does="Optical density above which tissue counts as stained."), IMG],
     key=[K("ihc/*/*/area_pct", "% area", "each", "%")])
_reg("ihc_cell_intensities", "Measure every cell", "{sum:ihc/*/cells/count} cells", assay="ihc",
     params=[P("ring_um", "Cell ring", "µm", min=0.5, max=20, step=0.5, does="How far each nucleus is grown to make the cell."),
             P("background", "Background", type="choice", choices=("percentile", "rolling_ball", "none")),
             P("background_percentile", "Background percentile", min=1, max=99, step=1), IMG],
     key=[K("ihc/*/cells/count", "cells", "sum")])
_reg("ihc_positive_combinations", "Call marker combinations", "{range:ihc/*/*_pos/pct_of_cells}% positive", assay="ihc",
     params=[P("threshold", "Positivity threshold", type="text", choices=("auto", "auto_batch", "valley"),
               does="How each marker's positive threshold is set ('auto' per image)."),
             P("compartment", "Measured in", type="text", choices=("cell", "nucleus", "ring")),
             P("measure", "Measure", type="choice", choices=("mean", "integrated")),
             P("markers", "Markers", type="list", adjustable=False), IMG],
     key=[K("ihc/*/*_pos/pct_of_cells", "% positive", "each", "%")], figures=["ihc/*/fig/*_pos"])
_reg("ihc_translocation", "Nuclear to cytoplasmic ratio", "{res:images|len} images, {arg:channel}", assay="ihc",
     params=[P("gap_px", "Gap", "px", type="integer", min=0, max=10, step=1, does="Gap between the nucleus and the ring."),
             P("nucleus_shrink_px", "Nucleus shrink", "px", type="integer", min=0, max=10, step=1),
             P("ring_px", "Ring width", "px", type="integer", min=1, max=40, step=1),
             P("cytoplasm", "Cytoplasm", type="choice", choices=("ring", "cell"),
               does="ring: a band around each nucleus; cell: whole cells grown from the nuclei."),
             P("background", "Background", type="choice", choices=("none", "percentile")),
             P("channel", "Channel", type="text", adjustable=False), IMG],
     key=[K("ihc/*/*/nuc_cyto_ratio", "N/C ratio", "each")])
_reg("ihc_colocalization", "Colocalisation", "", assay="ihc",
     params=[P("threshold", "Thresholds", type="text", choices=("costes", "otsu")),
             P("region", "Region", type="choice", choices=("auto", "cells", "nuclei", "foreground", "image")), IMG])
_reg("ihc_dose_response", "Dose-response of {readout}", "", assay="ihc",
     params=[P("per", "Per", type="choice", choices=("sample", "image"))])
_reg("ihc_zprime", "Plate quality (Z')", "Z' {res:zprime}", assay="ihc",
     params=[P("per", "Per", type="choice", choices=("sample", "image"))], key=[K("ihc/zprime/**", "Z'", "each")])
_reg("ihc_summarize", "Summarise per {group_by}", "{res:samples|len} samples", assay="ihc",
     params=[P("group_by", "Group by", type="text", adjustable=False),
             P("sample_map", "Sample of each image", type="object", adjustable=False,
               does="Images pooled into one sample (e.g. the tiles of one donor and layer)."),
             P("sample_pattern", "Sample from file names", type="text", adjustable=False,
               does="Regular expression on image names; its named groups (e.g. donor, layer) define the sample.")])
_reg("ihc_count_objects", "Count {channel} objects", "", assay="ihc", merge="each",
     params=[P("method", "Method", type="choice", choices=("threshold", "log")),
             P("diameter_um", "Object diameter", "µm", min=0.1, max=200, step=0.1),
             P("threshold", "Threshold", choices=AUTO_B + ("background",), min=0, max=65535),
             P("object_type", "Object type", type="choice", choices=("cell", "plaque"),
               does="plaque: deposits 15-50 µm with a batch/background threshold that can find none."),
             P("second_chromogen", "Second stain", type="choice", choices=("none", "blue", "red", "aec", "green"),
               does="Pixels coloured like this counterstain/second chromogen are not counted."),
             P("classify", "Shape classes", type="choice", choices=("shape", "none"),
               does="shape: cell-body-like objects (small, compact, sharp-edged) are not counted as deposits."),
             P("background_by", "Background per", type="text", adjustable=False,
               does="Images sharing one background reference: the batch, each image, each sample or a slide regex."),
             P("min_size_um2", "Smallest object", "µm²", min=0, max=10000),
             P("max_size_um2", "Largest object", "µm²", min=0, max=1e6), IMG])
_reg("ihc_measure_objects", "Measure the objects", "", assay="ihc",
     params=[P("background", "Background", type="choice", choices=("percentile", "ring", "none")), IMG])
_reg("ihc_split_channels", "Export the channels", "", kind="output", assay="ihc")

# ---------------------------------------------------------------- IHC / IF, 3-D
_reg("ihc3d_load", "Load the z-stacks", "", kind="load",
     params=[P("voxel_size_um", "Voxel size", "µm", type="list", adjustable=False, does="z, y, x in micrometres."),
             P("channel_names", "Channel names", type="list", adjustable=False)])
_reg("ihc3d_qc", "Check the stacks", "", params=[STK])
_reg("ihc3d_project", "Project to 2-D", "{arg:method} projection",
     params=[P("method", "Projection", type="choice", choices=("max", "mean", "sum", "edf"),
               does="How the planes are combined into one image."), STK])
_reg("ihc3d_segment", "Find the nuclei in 3-D", "{res:stacks.*.count|sum} objects",
     params=[P("nucleus_diameter_um", "Nucleus diameter", "µm", min=2, max=60, step=0.5,
               does="The expected nucleus size: sets smoothing and splitting."),
             P("threshold", "Threshold", choices=AUTO_B, min=0, max=1, step=0.01,
               does="Fraction of the camera range above which voxels are nuclear."),
             P("min_volume_um3", "Smallest object", "µm³", min=0, max=1e5),
             P("max_volume_um3", "Largest object", "µm³", min=0, max=1e7),
             P("channel", "Channel", type="text", adjustable=False), STK],
     key=[K("ihc3d/*/objects/count", "objects", "sum")])
_reg("ihc3d_measure", "Measure the 3-D objects", "",
     params=[P("background", "Background", type="choice", choices=("percentile", "none")), STK])
_reg("ihc3d_positive", "Call positive objects", "{range:ihc3d/*/*_pos/pct_of_objects}% positive",
     params=[P("threshold", "Positivity threshold", choices=AUTO_B, min=0, max=1, step=0.01,
               does="Marker intensity (0-1) above which an object is positive."),
             P("measure", "Measure", type="choice", choices=("mean", "max", "median")), STK],
     key=[K("ihc3d/*/*_pos/pct_of_objects", "% positive", "each", "%")])
_reg("ihc3d_count_spots", "Count the spots", "",
     params=[P("spot_diameter_um", "Spot diameter", "µm", min=0.1, max=5, step=0.05,
               does="The lateral size of a spot (0.4-0.6 µm for diffraction-limited spots)."),
             P("threshold", "Threshold", choices=AUTO, min=0, max=1, step=0.01),
             P("within", "Count within", type="choice", choices=("image", "objects")), STK])
_reg("ihc3d_summarize", "Summarise per {group_by}", "", params=[P("group_by", "Group by", type="text", adjustable=False)])

# ---------------------------------------------------------------- single-cell RNA-seq
_reg("scrna_load", "Load the cells", "{val:scrna/load/n_cells} cells, {val:scrna/load/n_genes} genes", kind="load",
     params=[P("sample_key", "Sample column", type="text", adjustable=False),
             P("sample_sheet", "Sample sheet", type="text", adjustable=False)],
     key=[K("scrna/qc/*/n_cells_loaded", "cells", "each")])
_reg("scrna_qc_summary", "Check cell quality", "suggested: at least {val:scrna/qc/suggested/min_genes} genes[, at most "
     "{val:scrna/qc/suggested/max_pct_mito}% mitochondrial]",
     params=[P("doublets", "Estimate doublets", type="boolean", does="Run a doublet detector on each sample.")],
     figures=["scrna/fig/qc"])
_reg("scrna_filter", "Filter low-quality cells",
     "{val:scrna/qc/n_cells_after_filter} cells kept[, {val:scrna/qc/n_genes_after_filter} genes]",
     params=[P("min_genes", "Fewest genes per cell", min=0, max=10000, step=10,
               does="Cells with fewer detected genes are removed (empty droplets, damaged cells).",
               goals=(("empty|low quality|debris|dying", "up", "A higher gene minimum removes more low-quality cells."),
                      ("lost cells|too many removed|keep more", "down", "A lower gene minimum keeps more cells."))),
             P("max_genes", "Most genes per cell", min=100, max=50000, step=100,
               does="Cells with more genes are removed (likely doublets)."),
             P("min_counts", "Fewest UMIs per cell", min=0, max=100000, step=50),
             P("max_counts", "Most UMIs per cell", min=100, max=1e6, step=100),
             P("max_pct_mito", "Most mitochondrial reads", "%", min=1, max=100, step=0.5,
               does="Cells above this share of mitochondrial reads are removed (stressed or dying cells).",
               goals=(("mito|stress|dying|dead", "down", "A lower mitochondrial limit removes more stressed cells."),)),
             P("min_cells_per_gene", "Fewest cells per gene", type="integer", min=0, max=100, step=1),
             P("remove_doublets", "Remove doublets", type="boolean", does="Drop cells called doublets."),
             P("drop_samples", "Samples dropped", type="list", adjustable=False)],
     key=[K("scrna/qc/*/n_cells_after_filter", "cells kept", "each")], figures=["scrna/fig/qc"])
_reg("scrna_process", "Cluster the cells", "{val:scrna/clusters/n_clusters} clusters",
     params=[P("resolution", "Clustering resolution", min=0.05, max=5, step=0.05,
               does="Higher gives more, smaller clusters.",
               goals=(("too many clusters|over-?cluster|merge clusters|fewer clusters", "down",
                       "A lower resolution merges clusters."),
                      ("too few clusters|mixed|under-?cluster|split|more clusters|subtypes", "up",
                       "A higher resolution splits mixed clusters."))),
             P("n_hvg", "Variable genes", type="integer", min=100, max=10000, step=100,
               does="How many highly variable genes are used."),
             P("n_pcs", "Principal components", type="integer", min=2, max=100, step=1,
               does="How many principal components build the neighbour graph."),
             P("n_neighbors", "Neighbours", type="integer", min=2, max=100, step=1,
               does="Neighbours per cell in the graph: more gives smoother, larger clusters."),
             P("batch_key", "Batch correction by", type="text", adjustable=False),
             P("umap", "Draw a UMAP", type="boolean", adjustable=False)],
     key=[K("scrna/clusters/n_clusters", "clusters", "each"), K("scrna/clusters/*/n_cells", "cells per cluster", "each")],
     figures=["scrna/fig/umap"])
_reg("scrna_markers", "Find marker genes", "top markers for {count:scrna/reference/leiden/*/label} clusters",
     params=[P("n", "Genes per cluster", type="integer", min=1, max=50, step=1, does="How many marker genes are listed."),
             P("include_uninformative", "Include housekeeping genes", type="boolean"),
             P("tissue", "Tissue", type="text", adjustable=False)])
_reg("scrna_annotate", "Name the cell types", "{count:scrna/cell_types/*/n_cells} cell types",
     params=[P("mapping", "Names", type="object", adjustable=False, does="Cluster names; change them on the board."),
             P("marker_sets", "Marker sets", type="object", adjustable=False),
             P("accept_suggested", "Use suggested names", type="boolean", adjustable=False)],
     key=[K("scrna/cell_types/*/n_cells", "cells", "each")], figures=["scrna/fig/umap"])
_reg("scrna_subtypes", "Score cell subtypes", "subtype scores for each cluster",
     params=[P("clusters", "Clusters", type="list", adjustable=False),
             P("groupby", "Clusters from", type="text", adjustable=False)])
_reg("scrna_cnv", "Find malignant cells (copy-number signal)", "copy-number signal for each cluster",
     params=[P("clusters", "Clusters", type="list", adjustable=False),
             P("reference", "Normal reference clusters", type="list", adjustable=False,
               does="Clusters of normal cells to compare with; default: immune, vascular and stromal clusters and "
                    "cells from normal samples."),
             P("groupby", "Clusters from", type="text", adjustable=False)],
     key=[K("scrna/cnv/leiden/*/clear_pct", "%", "each")], figures=["scrna/fig/cnv"])
_reg("scrna_celltypist", "Compare with a reference (CellTypist)", "CellTypist votes per cluster ({arg:model})",
     params=[P("model", "Reference model", type="text", adjustable=False,
               does="The CellTypist model; auto picks one by tissue. Evidence only: it never names a cluster."),
             P("majority_voting", "Vote within clusters", type="boolean", adjustable=False)])
_reg("scrna_subcluster", "Split mixed clusters", "",
     params=[P("resolution", "Resolution", min=0.05, max=5, step=0.05, does="Higher splits each cluster into more parts."),
             P("clusters", "Clusters", type="list", adjustable=False)])
_reg("scrna_composition", "Compare cell-type composition", "{arg:group_b} vs {arg:group_a}",
     kind="stats", params=[P("group_key", "Groups from", type="text", adjustable=False)],
     key=[K("scrna/composition/*/*/p", "p-value", "each")])
_reg("scrna_pseudobulk_de", "Differential expression in {cell_type}", "{arg:group_b} vs {arg:group_a}", kind="stats",
     merge="each",
     params=[P("method", "Test", type="choice", choices=("moderated_t", "nb_glm", "welch"),
               does="limma-trend moderated t (default), a negative-binomial GLM or Welch t."),
             P("min_cells", "Fewest cells per sample", type="integer", min=1, max=500, step=1,
               does="Samples with fewer cells of this type are left out.")])
# each step's own result in the Result pane (figures_scrna.py and figures.py draw the panels from stored values): the
# named populations and their markers for the naming step, the QC distributions with the thresholds, the volcano per
# population, the composition by group with its test
for _op, _panels, _combine in (
        ("scrna_qc_summary", ("scrna_qc",), "panels"),
        ("scrna_filter", ("scrna_qc",), "figures"),
        ("scrna_process", ("scrna_umap_cluster", "scrna_umap_sample"), "figures"),
        ("scrna_markers", ("scrna_dotplot", "scrna_markers"), "panels"),
        ("scrna_annotate", ("scrna_umap", "scrna_dotplot", "scrna_umap_cluster", "scrna_umap_sample"), "panels"),
        ("scrna_composition", ("scrna_composition_test_{contrast}", "scrna_composition"), "panels"),
        ("scrna_pseudobulk_de", ("scrna_volcano_{contrast}__{cell_type}", "scrna_de_summary_{contrast}"), "panels")):
    REGISTRY[_op] = replace(REGISTRY[_op], panels=_panels, combine=_combine)
REGISTRY["scrna_pseudobulk_de"] = replace(
    REGISTRY["scrna_pseudobulk_de"],
    summary="{arg:group_b} vs {arg:group_a}[: {val:scrna/de/{contrast}/{cell_type}/n_sig} genes at FDR < 0.05]",
    key=(K("scrna/de/{contrast}/{cell_type}/n_sig", "genes at FDR < 0.05", "sum"),
         K("scrna/de/{contrast}/{cell_type}/n_up", "genes higher in the second group", "sum"),
         K("scrna/de/{contrast}/{cell_type}/n_down", "genes lower in the second group", "sum")))
REGISTRY["scrna_composition"] = replace(
    REGISTRY["scrna_composition"],
    key=(K("scrna/composition/{contrast}/*/fdr", "FDR", "each"),
         K("scrna/composition/{contrast}/*/diff_pct_points", "difference (percentage points)", "each")))

# ---------------------------------------------------------------- survival and tumour growth
SURV_DATASET = P("dataset", "Dataset", type="text", adjustable=False,
                 does="Which loaded dataset (population, cohort, experiment) the step ran on; 'all' for each one.")
_reg("survival_load", "Load the animals", "{sum:survival/group/*/animals} animals, {sum:survival/group/*/events} events",
     kind="load", assay="survival",
     params=[P("invert_event", "Event coding is reversed", type="boolean",
               does="Flip the event column when the file codes 1 as censored.",
               goals=(("backwards|reversed|inverted|flipped|censor", True, "The status column looks coded backwards."),)),
             P("volume_formula", "Tumour volume formula", type="choice", choices=("lw2_half", "pi6_lw2", "pi6_lw_15", "given"),
               does="How length and width become a volume."),
             P("weight_loss_limit_pct", "Weight-loss limit", "%", min=5, max=50, step=1,
               does="Body-weight loss beyond this is flagged."),
             P("columns", "Columns", type="object", adjustable=False),
             P("dataset", "Dataset", type="text", adjustable=False,
               does="The dataset's name (population, cohort, experiment); several datasets stay side by side."),
             P("reset", "Start over", type="boolean", adjustable=False,
               does="Discard the datasets loaded before.")],
     key=[K("survival/group/*/events", "events", "each"), K("survival/group/*/animals", "animals", "each")])
_reg("survival_km", "Kaplan-Meier survival", "median {range:survival/survival/*/median} days[, log-rank p = "
     "{val:survival/survival/logrank/p}]", assay="survival", kind="stats",
     params=[P("group_by", "Group by", type="text", adjustable=False),
             P("strata", "Stratified by", type="text", adjustable=False),
             P("times", "Survival at", "days", type="list", adjustable=False), SURV_DATASET],
     key=[K("survival/survival/*/median", "median survival", "each", "days"), K("survival/survival/logrank/p", "log-rank p", "each")],
     panels=["survival_km_*"])
_reg("survival_cox", "Hazard ratios (Cox)", "", assay="survival", kind="stats",
     params=[P("ph_transform", "PH test time scale", type="choice", choices=("km", "identity", "log", "rank")),
             P("covariates", "Covariates", type="list", adjustable=False), SURV_DATASET],
     key=[K("survival/survival/cox/*/*/hr", "hazard ratio", "each")], panels=["survival_forest*"])
_reg("survival_rmst", "Restricted mean survival", "", assay="survival", kind="stats",
     params=[P("tau", "Time horizon", "days", min=0.001, max=100000, step=1, adjustable=False,
               does="RMST is the mean time free of the event up to this time; default the shortest of the groups' "
                    "longest follow-up."),
             P("group_by", "Group by", type="text", adjustable=False),
             P("reference", "Reference group", type="text", adjustable=False,
               does="The group the others are compared with (default the control)."), SURV_DATASET],
     key=[K("survival/survival/rmst/*/rmst", "RMST", "each", "days"),
          K("survival/survival/rmst/*/p", "RMST difference p", "each")])
_reg("tumour_growth", "Tumour growth", "", assay="survival",
     params=[P("baseline_day", "Baseline day", "day", min=-30, max=365, step=1, does="Volumes are relative to this day."),
             P("until_day", "Until day", "day", min=1, max=365, step=1, does="Measurements after this day are left out."),
             SURV_DATASET],
     key=[K("tumour/group/*/volume_last_available", "last volume", "each", "mm³")], panels=["tumour_growth*", "tumour_waterfall*"])
_reg("tumour_tgi", "Tumour growth inhibition (day {day})", "TGI {range:tumour/tgi/day{day}/*/tgi_available}%",
     assay="survival", kind="stats", merge="each",
     params=[P("day", "Day", "day", min=1, max=365, step=1, does="The day TGI is computed on."),
             P("method", "Method", type="choice", choices=("delta", "ratio"),
               does="delta uses the change from day 0; ratio compares volumes (T/C)."),
             P("tolerance", "Day tolerance", "days", min=0, max=7, step=0.5,
               does="Animals measured within this many days of the day count."), SURV_DATASET],
     key=[K("tumour/tgi/day{day}/*/tgi_available", "TGI", "each", "%"), K("tumour/tgi/day{day}/*/p", "p-value", "each")])
_reg("tumour_mixed_model", "Growth-rate model", "", assay="survival", kind="stats",
     params=[P("random", "Random effects", type="choice", choices=("auto", "slope", "intercept")),
             P("until_day", "Until day", "day", min=1, max=365, step=1), SURV_DATASET],
     key=[K("tumour/mixed/*/p", "p-value", "each")])
_reg("tumour_time_to_threshold", "Time to {threshold_mm3} mm³", "", assay="survival", kind="stats",
     params=[P("threshold_mm3", "Volume threshold", "mm³", min=10, max=5000, step=10,
               does="The volume each tumour must reach to count as an event."), SURV_DATASET])
_reg("survival_write_table", "Write the table", "{arg:filename}", kind="output", params=[SURV_DATASET])

# ---------------------------------------------------------------- multiplex immunoassays
_reg("multiplex_load", "Load the plate", "{count:mplex/*/*/median_beads} analytes", kind="load",
     params=[P("min_beads", "Fewest beads per well", min=1, max=500, step=1,
               does="Wells with fewer beads per region are flagged."),
             P("dilution", "Sample dilution", "x", min=1, max=10000, step=1, does="Every sample is multiplied by this."),
             P("format", "Format", type="choice", choices=("auto", "xponent", "bioplex", "msd", "long", "legendplex"),
               adjustable=False),
             P("analytes", "Analytes", type="list", adjustable=False)],
     key=[K("mplex/*/*/median_beads", "median beads", "each")])
_reg("multiplex_analyze", "Fit the standard curves", "{count:mplex/*/*/n_in_range} analytes[, {sum:mplex/*/*/n_in_range} sample values in range]",
     params=[P("model", "Curve model", type="choice", choices=("auto", "4pl", "5pl"),
               does="4PL is symmetric; 5PL allows an asymmetric curve; auto picks by the fit."),
             P("min_beads", "Fewest beads per well", min=1, max=500, step=1, does="Wells with fewer beads are flagged."),
             P("exclude_analytes", "Analytes left out", type="list", adjustable=False),
             P("exclude_wells", "Wells left out", type="list", adjustable=False)],
     key=[K("mplex/*/*/n_in_range", "samples in range", "each"), K("mplex/*/*/lloq", "lower limit", "each")],
     figures=["mplex/*/fig/curves"], panels=["mplex*", "multiplex*"])
_reg("multiplex_compare_groups", "Compare the groups per analyte", "", kind="stats",
     params=[P("design", "Test design", type="choice", choices=("two_group", "multi_group", "paired", "repeated",
                                                                "two_group_rank", "paired_rank", "multi_group_rank"),
               does="Which test compares the groups for each analyte."),
             P("transform", "Scale of the test", type="choice", choices=("none", "log", "log2", "log10", "logit"),
               does="Log is usual for concentrations; results come back as ratios."),
             P("censored", "Values outside the range", type="choice",
               choices=("rank", "half_lloq", "tobit", "exclude"),
               does="How samples stored as <LLOQ or >ULOQ enter the tests."),
             P("correction", "Correction across analytes", type="choice", choices=("bh", "holm", "none"),
               does="Adjusts the p-values for testing many analytes: false discovery rate (BH) or family-wise "
                    "(Holm)."),
             P("include_out_of_range", "Test analytes mostly out of range", type="boolean",
               does="Also test analytes whose samples are mostly outside the quantifiable range."),
             P("group_field", "Groups from", type="text", adjustable=False)],
     key=[K("stats/mplex_*/p", "p-value", "each")])

# ---------------------------------------------------------------- bulk RNA-seq
_reg("bulk_load", "Load the counts", "{res:samples|len} samples, {res:genes} genes", kind="load",
     params=[P("organism", "Organism", type="choice", choices=("human", "mouse", "other"), adjustable=False),
             P("sample_sheet", "Sample sheet", type="text", adjustable=False),
             P("batch_names", "Batch names", type="object", adjustable=False,
               does="Names for count files of different genomes (file or automatic name: strain), used in every "
                    "table."),
             P("replicate_of", "Biological sample of each run", type="text", adjustable=False,
               does="The sheet column (or run: sample map) naming each run's biological sample; technical runs are "
                    "summed per sample.")])
_reg("bulk_lookup", "Look up genes", "{res:rows|len} rows", merge="each",
     params=[P("genes", "Genes", type="list", adjustable=False, does="Symbols, Ensembl IDs or aliases to look up."),
             P("de", "DE result", type="text", adjustable=False, does="One DE result; every tested one when empty."),
             P("filename", "File", type="text", adjustable=False, does="Writes the rows to this CSV."),
             P("columns", "Columns", type="list", adjustable=False, does="The CSV's columns, as in the writer."),
             P("name", "Name", type="text", adjustable=False, does="Name of the stored lookup table.")],
     tables=["bulk/lookup/*"])
_reg("bulk_qc", "Check the samples", "{res:samples|len} samples[, {res:samples.*.outlier|sum} outliers]", key=[K("bulk/*/median_correlation", "median correlation", "each")],
     panels=["bulk*pca*", "bulk*corr*"])
_reg("bulk_filter", "Filter low-count genes", "{val:bulk/filter/n_kept} genes kept",
     params=[P("min_count", "Fewest reads per gene", min=0, max=1000, step=1,
               does="CPM equivalent of this many reads at the median library size, in enough samples."),
             P("min_total_count", "Fewest reads in total", min=0, max=10000, step=1),
             P("group_field", "Groups from", type="text", adjustable=False)],
     key=[K("bulk/filter/n_kept", "genes kept", "each")])
_reg("bulk_normalize", "Normalise library sizes", "{arg:method}",
     params=[P("method", "Method", type="choice", choices=("tmm", "median_ratio"),
               does="edgeR TMM or DESeq2 median-ratio size factors.")])
_reg("bulk_de", "Differential expression", "{sum:bulk/de/*/n_sig} genes at FDR {arg:fdr}",
     kind="stats",
     params=[P("fdr", "False discovery rate", min=0.001, max=0.25, step=0.005,
               does="Genes below this FDR are called differentially expressed.",
               goals=(("too few|more genes|nothing significant|lenient", "up", "A higher FDR calls more genes."),
                      ("too many|strict|fewer genes", "down", "A lower FDR calls fewer, surer genes."))),
             P("method", "Method", type="choice", choices=("voom", "trend", "edger_ql", "nb_glm")),
             P("lfc_shrink", "Shrink fold changes", type="boolean"),
             P("group_field", "Groups from", type="text", adjustable=False),
             P("contrasts", "Contrasts", type="text", adjustable=False), P("covariates", "Covariates", type="list", adjustable=False),
             P("block", "Pairing / block", type="text", adjustable=False,
               does="The pairing unit (donor, mouse, passage): a factor, samples compared within each level.")],
     key=[K("bulk/de/*/n_sig", "significant genes", "each"), K("bulk/de/*/n_up", "up", "each"), K("bulk/de/*/n_down", "down", "each")],
     panels=["bulk*volcano*", "bulk*ma*", "bulk*heat*", "bulk*genes*"])
_reg("bulk_genesets", "Gene-set analysis", "{sum:bulk/**/n_sets_sig} sets at FDR 0.05",
     params=[P("method", "Method", type="choice", choices=("gsea", "ora")),
             P("fdr", "FDR for ORA", min=0.001, max=0.25, step=0.005),
             P("min_size", "Smallest set", type="integer", min=2, max=500, step=1),
             P("max_size", "Largest set", type="integer", min=10, max=5000, step=10),
             P("gmt", "Gene sets", type="text", adjustable=False)],
     key=[K("bulk/**/n_sets_sig", "significant sets", "each")], panels=["bulk*gsea*"])

# ---------------------------------------------------------------- proteomics
_reg("prot_load", "Load the protein table", "{res:protein_groups} protein groups in {res:samples|len} samples", kind="load", assay="proteomics",
     params=[P("quantity", "Quantity", type="text", adjustable=False), P("file", "File", type="text", adjustable=False),
             P("genes_from", "Gene names from", type="text", adjustable=False,
               does="Another protein table of the same search whose gene names fill the groups this one lacks."),
             P("replicate_of", "Biological sample of each run", type="text", adjustable=False,
               does="The sheet column (or run: sample map) naming each run's biological sample; technical runs are "
                    "averaged on the log2 scale.")])
_reg("prot_lookup", "Look up proteins", "{res:rows|len} rows", merge="each", assay="proteomics",
     params=[P("proteins", "Proteins", type="list", adjustable=False,
               does="Gene names, UniProt accessions or aliases to look up."),
             P("de", "DE result", type="text", adjustable=False, does="One DE result; every tested one when empty."),
             P("filename", "File", type="text", adjustable=False, does="Writes the rows to this CSV."),
             P("columns", "Columns", type="list", adjustable=False, does="The CSV's columns, as in the writer."),
             P("name", "Name", type="text", adjustable=False, does="Name of the stored lookup table.")],
     tables=["prot/lookup/*"])
_reg("prot_filter", "Filter protein groups", "{res:kept} of {res:of} kept", assay="proteomics",
     params=[P("min_valid", "Fewest valid values", type="integer", min=1, max=50, step=1,
               does="Keep proteins with at least this many values in a group."),
             P("min_valid_mode", "Counted in", type="choice", choices=("any_group", "all_groups", "total")),
             P("single_peptide", "Single-peptide proteins", type="choice", choices=("flag", "filter")),
             P("contaminants", "Remove contaminants", type="boolean"), P("decoys", "Remove decoys", type="boolean")])
_reg("prot_process", "Log-transform and normalise", "{arg:normalization}", assay="proteomics",
     params=[P("normalization", "Normalisation", type="choice", choices=("auto", "median", "none"),
               does="auto leaves already-normalised MaxLFQ values alone; median centres each sample.")])
_reg("prot_qc", "Check the samples", "{res:complete_proteins} proteins in every sample", assay="proteomics", panels=["prot*pca*", "prot*corr*"])
_reg("prot_missingness", "Characterise missing values", "", assay="proteomics")
_reg("prot_impute", "Impute missing values", "{arg:method}", assay="proteomics",
     params=[P("method", "Imputation", type="choice", choices=("none", "downshift", "knn"),
               does="none tests observed values only; downshift fills low values (missing below detection)."),
             P("shift", "Downshift", "SD", min=0.5, max=3, step=0.1), P("width", "Width", "SD", min=0.1, max=1, step=0.05),
             P("k", "Neighbours", type="integer", min=1, max=50, step=1)])
_reg("prot_de", "Differential abundance", "{sum:prot/de/*/n_sig} proteins at FDR {arg:fdr}", assay="proteomics",
     kind="stats",
     params=[P("fdr", "False discovery rate", min=0.001, max=0.25, step=0.005,
               does="Proteins below this FDR are called changed.",
               goals=(("too few|more proteins|nothing significant", "up", "A higher FDR calls more proteins."),
                      ("too many|fewer proteins|strict", "down", "A lower FDR calls fewer proteins."))),
             P("min_obs", "Fewest observed values", type="integer", min=1, max=20, step=1),
             P("group_field", "Groups from", type="text", adjustable=False)],
     key=[K("prot/de/*/n_sig", "significant proteins", "each")], panels=["prot*volcano*", "prot*ma*", "prot*heat*"])
_reg("prot_genesets", "Gene-set analysis", "", assay="proteomics",
     params=[P("method", "Method", type="choice", choices=("gsea", "ora")),
             P("fdr", "FDR for ORA", min=0.001, max=0.25, step=0.005)])

# one sentence for the parameters above that do not carry their own
_DOES = {
    ("plate_protein_quant", "loq"): "Where the quantifiable range comes from: standard recovery, or the standards' span.",
    ("plate_kinetic", "direction"): "Whether the signal rises (growth, product) or falls over time.",
    ("wb_total_protein", "background"): "How the background of each lane is subtracted.",
    ("wb_total_protein", "border_px"): "Width of the border the median background is taken from.",
    ("calcium_synchrony", "min_burst_s"): "Shorter runs of co-active frames are not network bursts.",
    ("ihc_flatfield", "apply"): "Whether the illumination correction is applied.",
    ("ihc_flatfield", "method"): "The surface fitted through the median image.",
    ("ihc_flatfield", "sigma_frac"): "Smoothing of the flat field, as a fraction of the shorter side.",
    ("ihc_cell_intensities", "background"): "How each image's background is subtracted before measuring.",
    ("ihc_cell_intensities", "background_percentile"): "Which percentile of the pixels outside cells is the background.",
    ("ihc_positive_combinations", "compartment"): "Where each marker is measured: the whole cell, the nucleus or the ring.",
    ("ihc_positive_combinations", "measure"): "Mean or integrated intensity per cell.",
    ("ihc_translocation", "nucleus_shrink_px"): "How far the nucleus is shrunk so its edge is left out.",
    ("ihc_translocation", "ring_px"): "Width of the cytoplasmic ring around each nucleus.",
    ("ihc_translocation", "background"): "Whether a background is subtracted before the ratio.",
    ("ihc_colocalization", "threshold"): "How the two channels' thresholds are set.",
    ("ihc_colocalization", "region"): "Which pixels the colocalisation is measured over.",
    ("ihc_dose_response", "per"): "Whether a well's images are averaged first (sample) or fitted one by one.",
    ("ihc_zprime", "per"): "Whether a well's images are averaged first (sample) or used one by one.",
    ("ihc_count_objects", "method"): "threshold finds blobs; log finds spots of a given size.",
    ("ihc_count_objects", "diameter_um"): "The expected object or spot size.",
    ("ihc_count_objects", "threshold"): "Intensity above which an object is counted ('auto' per image; 'background' "
                                        "from the tissue background of the batch or of each sample, so a section can have none).",
    ("ihc_count_objects", "min_size_um2"): "Smaller objects are not counted.",
    ("ihc_count_objects", "max_size_um2"): "Larger objects are not counted.",
    ("ihc_measure_objects", "background"): "How the background is subtracted before measuring intensities.",
    ("ihc3d_segment", "min_volume_um3"): "Smaller objects are dropped.",
    ("ihc3d_segment", "max_volume_um3"): "Larger objects are dropped.",
    ("ihc3d_measure", "background"): "Whether the median outside objects is subtracted.",
    ("ihc3d_positive", "measure"): "How the marker is summarised per object.",
    ("ihc3d_count_spots", "threshold"): "Filter response above which a spot is counted ('auto' from the data).",
    ("ihc3d_count_spots", "within"): "Count spots in the whole stack, or per segmented object.",
    ("scrna_filter", "min_counts"): "Cells with fewer UMIs are removed.",
    ("scrna_filter", "max_counts"): "Cells with more UMIs are removed (likely doublets).",
    ("scrna_filter", "min_cells_per_gene"): "Genes detected in fewer cells are removed.",
    ("scrna_markers", "include_uninformative"): "Also list mitochondrial, ribosomal and similar genes.",
    ("survival_cox", "ph_transform"): "The time scale of the proportional-hazards test.",
    ("tumour_mixed_model", "random"): "Random intercept and slope per animal, or intercept only.",
    ("tumour_mixed_model", "until_day"): "Measurements after this day are left out of the model.",
    ("bulk_filter", "min_total_count"): "Genes with fewer reads across all samples are removed.",
    ("bulk_de", "method"): "voom and trend are limma's moderated tests; edger_ql is edgeR's quasi-likelihood F-test; "
                           "nb_glm is a DESeq2-style negative-binomial model.",
    ("bulk_de", "lfc_shrink"): "Shrink noisy fold changes of low-count genes towards zero.",
    ("bulk_genesets", "method"): "gsea ranks every gene; ora tests the significant genes only.",
    ("bulk_genesets", "fdr"): "Genes below this FDR count as significant for over-representation.",
    ("bulk_genesets", "min_size"): "Smaller gene sets are not tested.",
    ("bulk_genesets", "max_size"): "Larger gene sets are not tested.",
    ("prot_filter", "min_valid_mode"): "Whether the valid values are counted in any group, every group or in total.",
    ("prot_filter", "single_peptide"): "Keep and flag proteins seen with one peptide, or remove them.",
    ("prot_filter", "contaminants"): "Remove common contaminants.",
    ("prot_filter", "decoys"): "Remove reverse (decoy) hits.",
    ("prot_impute", "shift"): "How far below the mean the imputed values are drawn.",
    ("prot_impute", "width"): "How spread the imputed values are.",
    ("prot_impute", "k"): "Neighbouring proteins used to impute each missing value.",
    ("prot_de", "min_obs"): "Proteins with fewer observed values per group are not tested.",
    ("prot_genesets", "method"): "gsea ranks every protein; ora tests the significant ones only.",
    ("prot_genesets", "fdr"): "Proteins below this FDR count as significant for over-representation.",
}
for (_o, _k), _d in _DOES.items():
    _m = REGISTRY[_o]
    REGISTRY[_o] = replace(_m, params=tuple(replace(q, does=q.does or _d) if q.key == _k else q for q in _m.params))
del _op, _o, _k, _d, _m

# Which findings (by code, fnmatch) each step raises; a finding no step claims belongs to its assay's first step.
FINDINGS = {
    "flow_load": ("flow.duplicate*", "flow.*file*", "flow.*channel*", "flow.saturat*", "flow.panel*"),
    "flow_compensate": ("flow.compens*", "flow.spill*"),
    "elisa_analyze": ("elisa.*",),
    "plate_qc": ("plate.zprime*", "plate.edge*", "plate.signal*", "plate.cv*"),
    "plate_dose_response": ("plate.ic50*", "plate.curve*", "plate.outlier*", "plate.fit*"),
    "qpcr_load": ("qpcr.replicate*", "qpcr.ntc*", "qpcr.melt*", "qpcr.undetermined*"),
    "qpcr_standard_curve": ("qpcr.efficiency*", "qpcr.standard*"),
    "qpcr_relative_expression": ("qpcr.reference*", "qpcr.fold*"),
    "wb_detect_lanes": ("wb.lane*",), "wb_detect_bands": ("wb.missing*", "wb.band*", "wb.smil*"),
    "wb_quantify": ("wb.saturat*", "wb.weak*"), "wb_total_protein": ("wb.total*",),
    "gel_load": ("gel.non_quant*", "gel.8bit*", "gel.jpeg*"), "gel_detect_lanes": ("gel.lane*",),
    "gel_ladder": ("gel.smile", "gel.ladder*"), "gel_detect_bands": ("gel.faint*", "gel.primer*", "gel.smile_in*"),
    "gel_genotype": ("gel.unexpected*", "gel.control*", "gel.ntc*", "gel.genotype*"),
    "calcium_load": ("calcium.frame*", "calcium.load*", "calcium.bit*"),
    "calcium_motion_correct": ("calcium.motion*", "calcium.shift*", "calcium.jump*"),
    "calcium_detect_rois": ("calcium.rois*", "calcium.no_rois*"),
    "calcium_traces": ("calcium.saturat*", "calcium.bleach*", "calcium.neuropil*", "calcium.focus*", "calcium.noise*"),
    "calcium_events": ("calcium.event*", "calcium.silent*", "calcium.active*"),
    "calcium_stimulus": ("calcium.stim*",), "calcium_summarize": ("calcium.single_movie*",),
    "ihc_qc": ("ihc.blur*", "ihc.saturat*", "ihc.uneven*", "ihc.tissue*"),
    "ihc_flatfield": ("ihc.flatfield*",), "ihc_segment": ("ihc.nuclei*", "ihc.segment*"),
    "ihc_positive_cells": ("ihc.positive*", "ihc.threshold*"), "ihc_zprime": ("ihc.zprime*",),
    "scrna_qc_summary": ("scrna.qc*", "scrna.doublet*"), "scrna_filter": ("scrna.filter*", "scrna.low_cells*"),
    "scrna_process": ("scrna.cluster*", "scrna.batch*"), "scrna_annotate": ("scrna.annot*", "scrna.label*"),
    "survival_load": ("survival.censor*", "survival.event*", "survival.coding*", "tumour.weight*"),
    "survival_cox": ("survival.cox*", "survival.ph*"), "tumour_growth": ("tumour.dropout*", "tumour.baseline*"),
    "multiplex_load": ("multiplex.low_bead*", "multiplex.format*"),
    "multiplex_analyze": ("multiplex.hook*", "multiplex.standards*", "multiplex.blank*", "multiplex.curve*"),
    "bulk_qc": ("bulkrna.outlier*", "bulkrna.sex*", "bulkrna.duplicate*", "bulkrna.low_library*"),
    "bulk_de": ("bulkrna.confound*", "bulkrna.de*"),
    "prot_load": ("proteomics.contaminant*",), "prot_impute": ("proteomics.imput*",),
    "prot_de": ("proteomics.imputation_driven*", "proteomics.confound*"),
}

# ---------------------------------------------------------------- the scientist's own steps (tools_marks.py)
_MARKED = [P("probability_threshold", "Object probability", min=0.05, max=0.95, step=0.05,
             does="How sure the classifier must be that a voxel is inside an object: higher gives fewer, smaller "
                  "objects.",
             goals=(("merged|clumped|touching|too big|too large", "up", "A higher probability keeps only the cores, "
                     "so touching nuclei separate."),
                    ("missed|dim|faint|too small|more nuclei", "down", "A lower probability takes in dimmer objects."))),
           P("nucleus_diameter_um", "Nucleus diameter", "µm", min=2, max=60, step=0.5,
             does="Sets the classifier's grid and feature sizes, the splitting of touching objects and the size "
                  "filter."),
           P("edges", "Object edges", type="choice", choices=("image", "probability"),
             does="Where an object's edge is: at its own half-maximum (image), or on the classifier's contour."),
           P("start_from", "Start from", type="choice", choices=("none", "automatic"),
             does="Your marks alone, or the automatic segmentation corrected by your marks."),
           P("n_trees", "Trees", type="integer", min=8, max=256, step=8,
             does="Trees in the random forest: more is steadier and slower."),
           P("marks", "Your marks", type="list", adjustable=False,
             does="The + and − strokes and boxes you painted; paint more in the 3-D view and run again."),
           P("scales", "Feature scales", type="list", adjustable=False,
             does="Sizes of the features, in voxels of the classifier's grid."),
           P("features", "Features", type="list", adjustable=False, does="Which kinds of features the classifier uses."),
           P("channel", "Channel", type="text", adjustable=False)]
_reg("ihc3d_segment_marked", "Find the nuclei from your marks", "{sum:ihc3d/*/objects/count} objects from your marks",
     params=_MARKED + [P("min_volume_um3", "Smallest object", "µm³", min=0, max=1e5, does="Smaller objects are dropped."),
                       P("max_volume_um3", "Largest object", "µm³", min=0, max=1e7, does="Larger objects are dropped."),
                       STK],
     key=[K("ihc3d/*/objects/count", "objects", "sum"),
          K("ihc3d/*/marked/oob_accuracy", "classifier right on held-out marks", "mean")],
     figures=["ihc3d/*/fig/marked", "ihc3d/*/fig/objects"], assay="ihc3d")
_reg("ihc_segment_marked", "Find the nuclei from your marks", "{sum:ihc/*/nuclei/count} nuclei from your marks",
     params=_MARKED + [IMG], key=[K("ihc/*/nuclei/count", "nuclei", "sum"),
                                  K("ihc/*/marked/oob_accuracy", "classifier right on held-out marks", "mean")],
     figures=["ihc/*/fig/nuclei"], assay="ihc")
_reg("render_movie", "Make a movie", "{arg:mode}[, {res:frames} frames at {res:fps} fps]", merge="each", assay="movie",
     params=[P("fps", "Frame rate", "fps", min=1, max=60, step=1, does="Frames per second of the movie."),
             P("seconds", "Length", "s", min=0.5, max=60, step=0.5, does="How long a rotation takes."),
             P("quality", "Render quality", type="choice", choices=("draft", "standard", "high"),
               does="Voxels per side of the rotating volume: draft is quick, high is sharp."),
             P("overlay", "Show the objects", type="boolean", does="Draw the segmentation's outlines on the frames."),
             P("background", "Background", type="choice", choices=("black", "white"),
               does="The colour behind the stack, for slides or for print."),
             P("width", "Width", "px", type="integer", min=160, max=3840, step=2, adjustable=False),
             P("height", "Height", "px", type="integer", min=120, max=2160, step=2, adjustable=False),
             P("mode", "Kind", type="choice", choices=("rotate", "zsweep", "timelapse"), adjustable=False,
               does="A turning 3-D view, a sweep through the planes, or a time-lapse."),
             P("source", "Of", type="text", adjustable=False, does="The stack or movie file."),
             P("path", "Angle path", type="object", adjustable=False, does="Rotation axis, start, end and tilt."),
             P("channels", "Channels", type="list", adjustable=False, does="Channels shown, their colours and contrast.")],
     key=[K("movie/*/frames", "frames", "sum"), K("movie/*/seconds", "seconds", "sum", "s")],
     figures=["movie/*/fig/poster"])
FINDINGS["ihc3d_segment_marked"] = ("ihc3d.marks*",)
FINDINGS["ihc_segment_marked"] = ("ihc.marks*",)

# Other assays' steps that showed no figure of their own: their result is a final-figure panel already drawn from the
# stored values (the test's per-sample values with its bracket, the reference-gene stability, the growth curves a TGI
# is read from, the normalised blot, the translocation dose response)
for _op, _panels, _combine in (
        ("compare_groups", ("value:{value_id}",), "panels"),
        ("qpcr_reference_stability", ("qpcr_reference_stability",), ""),
        ("qpcr_melt_curves", ("qpcr_melt_*",), ""),
        ("tumour_tgi", ("tumour_growth*", "tumour_waterfall*"), ""),
        ("tumour_mixed_model", ("tumour_growth*",), ""),
        ("tumour_time_to_threshold", ("tumour_growth*",), ""),
        ("wb_normalize", ("wb_blot_*",), ""),
        ("wb_summarize", ("wb_blot_*",), ""),
        ("ihc_translocation", ("ihc_transloc*",), "figures"),
        ("multiplex_compare_groups", ("mplex_heatmap",), "")):
    if _op in REGISTRY:
        REGISTRY[_op] = replace(REGISTRY[_op], panels=_panels, combine=_combine)
# calcium: the traces the step measured, and the raster synchrony is read from (both stored by the tools)
REGISTRY["calcium_traces"] = replace(REGISTRY["calcium_traces"], figures=("calcium/*/fig/traces",))
REGISTRY["calcium_synchrony"] = replace(REGISTRY["calcium_synchrony"], figures=("calcium/*/fig/raster",))

# --------------------------------------------------------------------------- tabs of the Result pane
# the bench names each figure of a step by what it shows (fnmatch on the figure's artifact ID or panel ID)
TABS = (("scrna_umap", "Cell types"), ("scrna_dotplot", "Marker genes"), ("scrna_markers", "Per cluster"),
        ("scrna_umap_cluster", "Clusters"), ("scrna_umap_sample", "Samples"), ("scrna/fig/umap", "Clusters and samples"),
        ("scrna_qc", "Per sample"), ("scrna/fig/qc", "Box plots"), ("scrna_composition_test_*", "By group"),
        ("scrna_composition", "Per sample"), ("scrna_volcano_*", "Volcano"), ("scrna_de_summary_*", "All populations"),
        ("scrna/fig/cnv", "Copy number"), ("qpcr_reference_stability", "Stability"), ("qpcr_melt_*", "Melt curves"),
        ("tumour_growth*", "Growth curves"), ("tumour_waterfall*", "Waterfall"), ("wb_blot_*", "Blot"),
        ("ihc_transloc*", "Dose response"), ("mplex_heatmap", "Heat map"))


def tab_for(fid):
    import fnmatch
    return next((t for pat, t in TABS if fnmatch.fnmatchcase(fid, pat)), None)


def call_args(args):
    """A call's arguments with the values its tool computes from them, for ID patterns: {contrast} (a test's name, else
    <group_b>_vs_<group_a>, as the scRNA tests name their stored results)."""
    a = dict(args or {})
    if "contrast" not in a and (a.get("name") or (a.get("group_a") is not None and a.get("group_b") is not None)):
        from .artifacts import clean_id_part
        a["contrast"] = clean_id_part(a.get("name") or f"{a.get('group_b')}_vs_{a.get('group_a')}")
    return a


# --------------------------------------------------------------------------- lookups
_SCHEMA_TYPES = {"number": "number", "integer": "integer", "boolean": "boolean", "string": "text", "array": "list",
                 "object": "object"}
_PREFIX_ASSAY = {"plate": "platereader", "wb": "westernblot", "prot": "proteomics", "bulk": "bulkrna",
                 "tumour": "survival", "ihc3d": "ihc3d"}


def _signature_defaults(op):
    from . import tools as T
    t = T.TOOLS.get(op)
    if not t:
        return {}, {}
    try:
        sig = inspect.signature(t["fn"])
    except (TypeError, ValueError):
        return {}, {}
    props = t["schema"]["function"]["parameters"].get("properties") or {}
    defaults = {k: v.default for k, v in sig.parameters.items() if v.default is not inspect._empty}
    return defaults, props


def _complete(m: StepMeta) -> StepMeta:
    """Types and defaults the entry leaves out, from the tool's schema and signature."""
    defaults, props = _signature_defaults(m.op)
    out = []
    for p in m.params:
        q = p
        sch = props.get(p.key) or {}
        if not q.type:
            if sch.get("enum"):
                q = replace(q, type="choice", choices=tuple(sch["enum"]))
            else:
                typ = sch.get("type")
                typ = typ[0] if isinstance(typ, list) else typ
                q = replace(q, type=_SCHEMA_TYPES.get(typ, "number" if q.min is not None else "text"))
        if q.default is MISSING and p.key in defaults:
            q = replace(q, default=defaults[p.key])
        out.append(q)
    return replace(m, params=tuple(out))


_COMPLETED: dict[str, StepMeta] = {}


def meta_for(op) -> StepMeta:
    """The registry entry for a tool, completed from its schema; for a tool with no entry, a fallback from the schema
    (plain name from the tool name, numeric and choice arguments adjustable within the schema's limits)."""
    if op in _COMPLETED:
        return _COMPLETED[op]
    if op in REGISTRY:
        m = _complete(REGISTRY[op])
    else:
        m = fallback(op)
    _COMPLETED[op] = m
    return m


def fallback(op) -> StepMeta:
    defaults, props = _signature_defaults(op)
    head, _, rest = op.partition("_")
    words = (rest or op).replace("_", " ").strip()
    params = []
    for k, sch in props.items():
        typ = sch.get("type")
        typ = typ[0] if isinstance(typ, list) else typ
        if sch.get("enum"):
            p = Param(k, k.replace("_", " ").capitalize(), type="choice", choices=tuple(sch["enum"]))
        elif typ in ("number", "integer"):
            p = Param(k, k.replace("_", " ").capitalize(), type=typ, min=sch.get("minimum"), max=sch.get("maximum"),
                      adjustable=False)
        elif typ == "boolean":
            p = Param(k, k.replace("_", " ").capitalize(), type="boolean")
        else:
            p = Param(k, k.replace("_", " ").capitalize(), type=_SCHEMA_TYPES.get(typ, "text"), adjustable=False)
        p.does = (sch.get("description") or "")[:160]
        if k in defaults:
            p.default = defaults[k]
        params.append(p)
    return StepMeta(op, words[:1].upper() + words[1:], "", tuple(params), assay=_PREFIX_ASSAY.get(head, head),
                    fallback=True)


def plain_name(m: StepMeta, args) -> str:
    """The step's name with its arguments filled in ("Gate CD4+"); an argument left out takes the tool's default, and
    a placeholder with neither is dropped. Names with underscores read as words ("pct t of live")."""
    defaults = {p.key: p.default for p in m.params if p.default is not MISSING}
    if m.op and not m.fallback:
        defaults = {**_signature_defaults(m.op)[0], **defaults}

    def sub(mt):
        k = mt.group(1)
        v = (args or {}).get(k)
        if v is None or v == "":
            v = defaults.get(k)
        if v is None or v == "" or v is inspect._empty:
            return ""
        if isinstance(v, (list, tuple)):
            return ", ".join(str(x) for x in v)
        v = str(v)
        return v.replace("_", " ") if k in ("name", "group_by", "loading", "readout") else v
    name = re.sub(r"\{(\w+)\}", sub, m.name)
    name = re.sub(r"\s*\(\s*\)", "", name)
    return re.sub(r"\s{2,}", " ", name).strip() or m.op


# --------------------------------------------------------------------------- the summary line
def _id_part(v):
    from .artifacts import clean_id_part
    return clean_id_part(v)


def expand(pattern, args):
    """An ID pattern with the call's arguments in it ({name} -> the argument as an ID part); None when an argument it
    names is missing."""
    miss = []

    def sub(mt):
        v = (args or {}).get(mt.group(1))
        if v is None or isinstance(v, (dict, list)):
            miss.append(mt.group(1))
            return "_"
        v = _id_part(v)
        return v.lower() if mt.group(2) == "|lower" else v
    out = re.sub(r"\{(\w+)(\|lower)?\}", sub, pattern)
    return None if miss else out


def _rx(pattern):
    parts = []
    for seg in pattern.split("/"):
        if seg == "**":
            parts.append(r".+")
        else:
            parts.append(re.escape(seg).replace(r"\*", r"[^/]+"))
    return re.compile("^" + "/".join(parts) + "$")


def matching(store_items, pattern):
    """Artifacts whose ID matches the pattern, as [(id, artifact)] sorted by ID."""
    rx = _rx(pattern)
    return sorted(((k, a) for k, a in store_items.items() if rx.match(k)), key=lambda x: x[0])


def fmt(v, unit=""):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        f = float(v)
        if not math.isfinite(f):
            return ""
        if unit in ("%",):
            s = f"{f:.1f}"
        elif f.is_integer() and abs(f) < 1e9:
            s = f"{int(f)}"
        elif abs(f) >= 1000:
            s = f"{f:,.0f}"
        elif abs(f) >= 10:
            s = f"{f:.1f}"
        elif abs(f) >= 0.01:
            s = f"{f:.3g}"
        elif f == 0:
            s = "0"
        else:
            s = f"{f:.2g}"
        return s
    if isinstance(v, dict):
        return ", ".join(f"{k} {fmt(x)}" for k, x in list(v.items())[:6])
    if isinstance(v, (list, tuple)):
        return ", ".join(fmt(x) for x in v[:8]) + ("…" if len(v) > 8 else "")
    return str(v)


def _numbers(items):
    out = []
    for _, a in items:
        if a.kind == "number" and isinstance(a.value, (int, float)) and math.isfinite(float(a.value)):
            out.append(float(a.value))
    return out


def _path(obj, path):
    """A value from a tool's result: "a.b", "list.*.key" (every item's key)."""
    cur = [obj]
    for part in path.split("."):
        nxt = []
        for c in cur:
            if part == "*":
                nxt += list(c) if isinstance(c, list) else list(c.values()) if isinstance(c, dict) else []
                continue
            v = c.get(part) if isinstance(c, dict) else None
            if v is not None:
                nxt.append(v)
        cur = nxt
    return cur


def _result_field(arg, result):
    if not isinstance(result, dict):
        return ""
    path, *ops = arg.split("|")
    vals = _path(result, path)
    if not vals:
        return ""
    op = ops[0] if ops else ""
    if op == "len":
        v = vals[0] if len(vals) == 1 else vals
        return str(len(v)) if isinstance(v, (list, dict)) else str(len(vals))
    nums = [float(v) for v in vals if isinstance(v, (int, float)) and not (isinstance(v, float) and math.isnan(v))]
    if op in ("sum", "mean", "max", "min", "range"):
        if not nums:
            return ""
        if op == "sum":
            return fmt(sum(nums))
        if op == "mean":
            return fmt(sum(nums) / len(nums))
        if op == "range":
            lo, hi = fmt(min(nums)), fmt(max(nums))
            return lo if lo == hi else f"{lo}–{hi}"
        return fmt(max(nums) if op == "max" else min(nums))
    return fmt(vals[0])


def _field(fn, arg, items, args, result=None):
    """One {fn:arg} of a summary template."""
    if fn == "arg":
        v = (args or {}).get(arg)
        if arg == "parent" and v == "root":          # flow's top population, in words
            return "all events"
        return fmt(v)
    if fn == "len":
        v = (args or {}).get(arg)
        return str(len(v)) if isinstance(v, (list, dict)) and v else ""
    if fn == "res":
        return _result_field(arg, result)
    pat = expand(arg, args)
    if pat is None:
        return ""
    got = matching(items, pat)
    if fn == "count":
        return str(len(got)) if got else ""
    if fn == "val":
        if not got:
            return ""
        a = got[0][1]
        return fmt(a.value, a.unit) if a.kind == "number" else str(a.value or "")
    vals = _numbers(got)
    if not vals:
        return ""
    if fn == "sum":
        return fmt(sum(vals))
    if fn == "mean":
        return fmt(sum(vals) / len(vals))
    if fn == "min":
        return fmt(min(vals))
    if fn == "max":
        return fmt(max(vals))
    if fn == "range":
        lo, hi = fmt(min(vals)), fmt(max(vals))
        return lo if lo == hi else f"{lo}–{hi}"
    return ""


_FIELD = re.compile(r"\{(arg|len|res|val|count|sum|mean|min|max|range):([^{}]*(?:\{[\w|]+\}[^{}]*)*)\}")


def fill(template, store_items, args, result=None):
    """The summary line: each {fn:pattern} filled from the stored results (fn: sum, mean, min, max, range, count, val)
    or the call's arguments (arg). [optional parts] are dropped when a field in them is empty; the line is "" when
    the fields outside optional parts are all empty."""
    if not template:
        return ""

    def fill_part(text):
        empty = [False]
        n = [0]

        def sub(mt):
            n[0] += 1
            v = _field(mt.group(1), mt.group(2), store_items, args, result)
            if v == "":
                empty[0] = True
            return v
        return _FIELD.sub(sub, text), empty[0], n[0]

    def opt(mt):
        s, empty, _ = fill_part(mt.group(1))
        return "" if empty else s
    body = re.sub(r"\[([^\[\]]*)\]", opt, template)
    out, _, n = fill_part(body)
    fields = [_field(m.group(1), m.group(2), store_items, args, result) for m in _FIELD.finditer(body)]
    if n and not any(fields):
        return ""
    out = re.sub(r"\b1 (sample|movie|image|lane|file|cell|event|analyte|gene|stack|well|group|protein)s\b", r"1 \1", out)
    out = re.sub(r"\s+([,.;:])", r"\1", out)
    out = re.sub(r"^[,;:\s]+|[,;:\s]+$", "", out)
    return re.sub(r"\s{2,}", " ", out)


def coverage():
    """{op: "entry" | "hidden" | "fallback"} for every registered tool."""
    from . import tools as T
    return {op: ("fallback" if op not in REGISTRY else "hidden" if REGISTRY[op].kind == "hidden" else "entry")
            for op in T.TOOLS}

