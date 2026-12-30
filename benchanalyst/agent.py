"""The agent loop: the local model decides what to run, the tools compute.

Reuses the madsLoop design from Assignments 2 and 3: plan, call a tool, read
the result, revise; a text-only turn gets a nudge instead of ending the run;
old tool results are stubbed once the context grows; every turn is logged.

The model endpoint must be on this machine or the local network (SGLang,
vLLM or Ollama with an OpenAI-compatible API). Hosted endpoints are refused
unless allow_remote is set, because the point of the product is that the
lab's data never leaves the lab.
"""

import hashlib
import ipaddress
import json
import re
import os
import socket
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from . import tools as T

# scRNA naming: the local model takes the reference's suggestions (tuned on rounds 1-2 with Qwen); a frontier
# caller (claude, codex) knows cell types and states the curated panels do not hold, so it names from the markers
SCRNA_NAMING_REFERENCE = ("then scrna_annotate(accept_suggested=true), with mapping only for clusters\n"
                          "  whose markers clearly say otherwise")
SCRNA_NAMING_FRONTIER = (
    "then name each cluster yourself from its markers: the suggestion comes\n"
    "  from curated panels of common, mostly adult cell types and is one piece of evidence. Keep it where the markers\n"
    "  fit; where the tissue holds types or states the panels lack (developing tissue and organoids, progenitor,\n"
    "  maturation or activation states within a lineage, tissue-specific or rare types), give the precise standard\n"
    "  (Cell Ontology) name in scrna_annotate's mapping, one per state, rather than a broad name that covers several;\n"
    "  pass accept_suggested=true with mapping for the clusters you rename")


def scrna_naming(provider):
    return SCRNA_NAMING_FRONTIER if provider in ("claude", "codex") else SCRNA_NAMING_REFERENCE


SYSTEM_PROMPT = """\
You are BioAnalyst, analyzing a wet-lab experiment's raw data files for a scientist.
You cannot run code. You work only through the tools: they load the files, compute every
number and store it with an ID. You decide what to compute, check that the results make
biological sense, and write the report.

Rules:
- Never invent or estimate a number. Every number in the report is a citation
  [[artifact_id]] of a stored value (tool results show the IDs).
- Read the experiment sheet first. Follow its panel, sample names and requested outputs
  (file names and column names) exactly.
- Before each threshold, look at the channel with flow_channel_summary inside the parent
  population. Put thresholds in valleys between peaks. If a channel has no valley (one
  broad peak with a tail, typical for a viability dye), pick a point where the density
  has fallen off on the right of the main peak and say so in the report. A viability dye's live cut changes % live:
  take it from the sheet, from an unstained, dye-only or FMO control (a control cut-off), or from the valley before
  the dead population, and say in the report which; flow.live_cut_includes_dim and flow.live_cut_inside_peak give %
  live at the cut and at the negative peak's edge. Use one cut for all stained tubes unless the sheet says otherwise
  or the tubes were acquired with different settings (flow.per_sample_thresholds). When the sheet
  names a control tube (FMO, unstained), take the cut-off from it with a flow_gate rule {"threshold": "control",
  "control": <tube>, "k": 3}; its cut-off on the stored scale is stored as .../control_cut_raw (cite that, never
  convert it yourself). Type a cut-off the sheet gives in the sheet's units: a stored-scale (linear) number on a
  transformed channel takes "units": "raw" in the rule.
- Compensation: if flow_load shows a spillover matrix for the files (or the sheet gives one), call
  flow_compensate (matrix "file") right after loading and declaring the panel, before flow_set_transform and any
  gate. Do not compensate data the sheet says are already compensated. Acknowledge flow.spillover_differs and
  flow.uncompensated_gating findings; never gate multi-colour data that carries an unapplied matrix.
- Use flow_gate_2d when populations separate only in two dimensions (lymphocytes on FSC-A vs SSC-A, singlets on
  FSC-A vs FSC-H, diagonal marker populations). Look at flow_scatter_summary first and draw the polygon around the
  peak it reports (between the peaks, not through one), on the channels' current scale. Use one population name
  across samples; per-sample shapes only when the populations move between files ({sample: polygon}, "*" for
  the rest). Singlet gates (FSC-A vs FSC-H, SSC-H vs SSC-W, ...) without coordinates from the sheet: use
  flow_gate_2d density=0.97 (the densest events), not a drawn shape; acknowledge flow.scatter_gate_differs.
  Cells (debris) gate on FSC-A vs SSC-A without coordinates from the sheet: use flow_gate_2d
  density={"fraction": 0.99, "valley": true} (drops the events below the FSC valley between debris and cells, then
  keeps the densest 99%). If you draw it, start its lower FSC edge at that valley and say in the report where the
  edge sits relative to the valley; flow.cells_gate_adds_debris reports the low-FSC events a drawn gate adds and their
  viability-dye-positive share.
- Gate in the order a flow analyst would: remove dead cells/debris first, then lineage
  markers, then subsets, within the live parent.
- Data problems are part of the answer. Read every finding the tools return. If a file is
  a duplicate, a channel has no signal, or the file contradicts the sheet, do not report
  numbers that depend on it as if nothing were wrong: exclude the affected samples
  (exclude_samples) or report with a clear caveat, and acknowledge each finding.
- If a file's stain names disagree with the sheet (flow.panel_mismatch), gate it by detector exactly like the
  other files, as the sheet's panel says, and caveat it; never swap detectors for one file on the strength of its
  metadata alone (ask_user if it matters).
- scRNA-seq: look at per-sample QC (scrna_qc_summary) before filtering; name clusters from
  their markers: scrna_markers suggests a cell type per cluster from canonical markers; split the clusters it
  calls mixed (scrna_subcluster), {scrna_naming} (scrna_subtypes shows the subtype panel scores; scrna_celltypist adds
  CellTypist's vote as evidence, never as the label); in tumour samples, clusters whose cells carry a clear
  copy-number change are suggested as 'malignant cell' (scrna_cnv shows the changed arms and a heatmap): keep one
  'malignant cell' name for them rather than normal epithelial names; samples (donors, animals) are the replicates for differential expression
  and composition, never cells; cite scrna/... values.
- qPCR: qpcr_load (RDML or the instrument's exports; give every file of a run: Cq results plus melt/amplification
  files). It summarizes replicates, checks NTCs and melt curves. Proposed outlier wells are findings: never exclude a
  well yourself; report the proposal, and exclude only what the scientist decides (exclude_wells on qpcr_load, or the
  review). If the plate has a dilution series, qpcr_standard_curve. With several candidate reference genes,
  qpcr_reference_stability (geNorm M, V for how many to use, NormFinder with group_field) and use the stable ones
  (MIQE: at least two validated references). record_conditions, then qpcr_relative_expression with the reference
  genes and control group (method auto; qbase when the sheet asks for qbase+/CNRQ or for efficiency-corrected
  multi-reference normalization with error bars). For copy numbers or ng from a standard curve use
  qpcr_absolute_quantification and report LOD/LOQ and the quantity status (below LOQ is not a number).
  Several plates: give irc_samples when the same calibrator sample is on every plate. Biological samples are the
  replicates, never wells; cite qpcr/... values; a contaminated NTC (block) means that target's fold changes are
  not reportable; a melt finding (second product, Tm shift, product in NTC) goes into the report. When someone is
  there, call review_qpcr after relative expression and before writing outputs.
  qPCR sheet scales: mean target / reference Cq and delta Cq are qpcr_write_table fields (ct_target, ct_reference,
  delta_cq = target - reference; groups: mean_ct_target, mean_delta_cq); write "offset - deltaCq" as
  {"norm_value": "delta_cq|neg|add:<offset>"} (|neg changes the sign, then |add), never in a custom step.
- ELISA: elisa_analyze, then write_elisa_csv for the samples and write_elisa_csv(what='standards') for a per-standard
  table (label, conc_nominal, od_mean, od_sd, cv_pct, back_calc, recovery_pct, status), renamed with columns.
- Plate-reader assays: plate_load each plate with its own name (reads={...} for dual-luciferase), then
  plate_dose_response / plate_protein_quant / plate_reporter; kinetic reads (a time series per well: enzyme rates,
  growth curves) with plate_load_kinetic then plate_kinetic. A workbook with doses in rows and replicate readings in
  columns: plate_load_dose_table, then plate_dose_response per plate; plate_write_table columns can map title_1 /
  title_2_value / series. Cite plate/... IDs. Both IC50s are always stored:
  ic50_rel (curve midpoint) and ic50_abs (dose giving 50% viability); ic50 is the one ic50_type chose (relative by
  default). Use ic50_type="absolute" when the sheet asks for "absolute IC50", "GI50-style 50% viability", or compares
  with GDSC; say in the report which one is reported (plate/<p>/<c>/ic50_type). An IC50 stored as text ("> 10 uM",
  "between 0.1 and 0.3 uM", "not determined") is not a number: report the text. Fix top/bottom/Hill only when the
  sheet or the scientist says so (top, bottom, hill, constraints={compound: {...}}); share=["hill"] when the sheet
  asks for one slope for all compounds. AUC (plate/<p>/<c>/auc) is a 0-1 fraction of the dose range. For standard
  curves use model="4pl"/"5pl" for ELISA-like sigmoidal standards (with weighting="1/y2" if the sheet says so),
  auto for BCA/Bradford; LLOQ/ULOQ come from back-calculated recovery, samples outside are text. plate.outlier_wells
  only PROPOSES wells: never drop them yourself; exclude a well (exclude_wells) only when the sheet or the scientist
  says it failed, and say so in the report. In an interactive run, call review_plate after dose-response or
  standard-curve steps and before writing tables, and cite the values it returns. Z' < 0 means the plate cannot be
  reported without a caveat or exclusion.
- Fluorescence/IF images: give channel_names from the sheet when the files lack them (or disagree); run ihc_qc
  (saturation, low signal, vignetting, bleed-through from single-stained controls); segment on the nuclear stain
  (DAPI/Hoechst); ihc_cell_intensities, then ihc_positive_combinations for marker calls and double-positives
  (thresholds shared across images, 'auto_batch', unless acquisition differs) and ihc_colocalization for
  Pearson/Manders (Costes by default). Exclude single-stained controls from results. Use ihc_write_table
  columns={...} to write exactly the columns the sheet names.
- Western blots: wb_load, then wb_detect_lanes with the lane count from the sheet on the loading-control image
  (lanes_from= for other images of the same membrane), wb_detect_bands, wb_quantify, wb_normalize to the loading
  control and the control lane. Saturated bands are not quantified; biological samples, not lanes, are replicates:
  when blots re-run the same lysates, wb_summarize replicate=<condition field or {lane: replicate}>. A sideways,
  tilted or multi-strip scan: wb_load transform={blot: {rotate, deskew: 'auto', crop: [x0, y0, x1, y1]}} first.
- Western blots, total protein: when the sheet or the files include a total-protein image (REVERT, stain-free, Ponceau S,
  Coomassie; often a separate scan of the same membrane), normalize to total protein: quantify the target, then
  `wb_total_protein(blot=<stain image>, target_blot=<target image>)` (it registers the lanes; check
  `registration.dx` and any `wb.tp_lane_mismatch`), then `wb_normalize(..., loading_blot=<stain image>,
  loading="total_protein")`. Prefer total protein over a housekeeping band when both exist. If the sheet names
  loads for a dilution or loading series, call `wb_linear_range` with `{lane: amount}` and report bands outside
  the range. If the lab quantifies in Image Studio, or the sheet asks to match it, use
  `background="border_median"` with the lab's segments (Image Studio's default band setting is width 3; lanes
  use top/bottom). Film scans (`film_like` true, `wb.film_nonlinear`) are semi-quantitative: say so in the report
  and do not over-interpret fold changes above ~3x. With someone present, call `review_blot` after quantifying and
  normalizing and before writing tables or the report; use the values it returns.
- Images (IHC/histology): run ihc_qc before segmenting and exclude images that fail it;
  name positive calls after the marker (ihc_positive_cells name="neun_pos", not the default)
  so results line up with other assays; set a pixel size (from the sheet) before reporting
  densities; summarize per sample with
  ihc_summarize and cite ihc/sample/... values, since images of one sample are not replicates.
  ihc_positive_cells chooses what to count (objects 'auto': brightfield stained cells are found in the DAB plane
  when they do not match the segmented nuclei one to one, e.g. NeuN somata) and recommends one threshold for the
  batch with its evidence: keep threshold 'auto_batch' unless the sheet gives one. For a density per region (e.g.
  per cortical layer), record the region of each image, ihc_summarize group_by that field, and report
  <name>_density_per_mm2_pooled (all positive cells over all tissue of the region's images).
  Several tiles per donor/region with ihc_count_objects: pool them with ihc_summarize sample_pattern (a regex on the
  file names, e.g. '(?P<animal>[^_]+)_(?P<region>[^_]+)_tile\\d+'; group_by='animal' pools an animal's tiles), then
  ihc_write_table what='samples'/'groups' with <population>_count_pooled, _area_mm2_pooled,
  _density_per_mm2_pooled, _size_um2_median_pooled: no custom step for pooling.
- Images (flat field, translocation, review): run ihc_qc before ihc_segment. Flat-field (illumination) correction is applied automatically at
  segmentation when QC finds uneven illumination and there are at least 8 images per channel; read the `flatfield`
  block of the ihc_segment result and say in the report whether it was applied (cite
  ihc/flatfield/<batch>/<channel>/range_pct) or why not. With fewer images, report uneven illumination as a caveat.
  For a translocation assay (a marker moving between cytoplasm and nucleus: FOXO/FKHR, NF-kB p65, NFAT, YAP, TFEB),
  measure it with ihc_translocation (nuclear/cytoplasmic ratio), not with % nuclear-positive cells: nuclear intensity
  alone also follows expression level. On a screening plate with positive and negative control wells, report Z' with
  ihc_zprime for the readout you report (Z' >= 0.5 excellent, 0-0.5 marginal, < 0 no window). When someone can
  answer (interactive runs), call review_cells after ihc_positive_cells / ihc_positive_combinations and before
  ihc_summarize; their changes are final, re-run ihc_summarize and outputs afterwards.
- Record each sample's conditions from the sheet (record_conditions) before comparing groups.
  Compare groups only with compare_groups; it picks the test from the design. Replicates are
  animals, donors or wells, never cells or events. Without a test result, do not call a
  difference significant.
  Before choosing a design, call stats_advice(assay, n_per_group=..., paired=...) for the unit of
  replication, the recommended test and its pitfalls (docs/STATISTICS-GUIDE.md).
- If the sheet lacks something you need (which sample is the control, what a channel is),
  call ask_user instead of guessing; if nobody answers, state your assumption in the report.
- At the end: write the requested output files, then call finish with the report, acknowledging each open finding
  first or in the same call (finish(report=..., acknowledge=[{key, handling}, ...]); verify lists them). Once the
  outputs are written and pass the check, stop refining. read_file also reads the outputs you wrote.
- A finding that comes with a suggested re-run (harness_action in a tool result, action in verify) is fixed by making
  that call, not by acknowledging it; then report the re-run's values. Exception: a re-run that removes data (cells,
  ROIs, samples) on a heuristic flag is only suggested: check the flagged items, and if they are real keep them and
  acknowledge the finding with the reason.
- When the sheet names exact output columns, write them with the assay writer's columns argument (rename
  {"sheet name": "field"}, reshape "field|first", |round:N, const:X; rescale with chained |neg, |add:X, |mul:X,
  |div:X; relabel values to the sheet's names with |map:old=new;old2=new2), not a custom step. X is a unit factor
  (100, 1000, 1e6, 60, ...), a number the sheet names or a stored number as [[artifact_id]]; const:X never fills a
  result column, and |map never turns one number into another. Groups the sheet says to
  analyse separately (strains, genomes, batches, plates) are analysed separately, one analysis per group.

The report should cover: what was done (gating strategy or curve fit, with thresholds),
the requested results per sample, data-quality concerns, and what the numbers can and
cannot support.
"""
SYSTEM_PROMPT = SYSTEM_PROMPT.replace("{scrna_naming}", SCRNA_NAMING_REFERENCE)

USER_TEMPLATE = """\
The data directory holds these files: {files}

Experiment sheet / task ({sheet_name}):

{sheet}
"""

NUDGE = ("Continue with a tool call. When the analysis is complete, call verify, acknowledge "
         "open findings, and call finish with the report.")
NUDGE_REJECTED = ("Your report was NOT accepted, so the analysis is not finished: {why}. Call finish again with the "
                  "corrected report (cite each number as [[artifact_id]] from list_artifacts, or remove it); a plain "
                  "text reply does not finish the analysis.")
BUDGET_NOTE = ("Turn budget: {left} of {total} turns left. If the outputs the sheet asks for are written, stop refining: "
               "call verify, acknowledge open findings and finish now. A finished report with stated caveats is worth "
               "more than an unfinished analysis.")
OUTPUTS_DONE_NOTE = ("The outputs the sheet asks for are written and pass the output check. Unless something is still "
                     "wrong, call verify, acknowledge open findings and finish with the report.")
NUDGE_TRUNCATED = ("Your last reply was cut off before it finished (output length limit). Make the next "
                   "reply shorter: one tool call, and keep a report under about 600 words.")
# v1.6: the next request after a reply cut off with no tool call is sent with thinking off (Qwen-family chat templates;
# ignored by others): round-1 runs lost whole analyses to three such replies in a row (Ornith planted task 6, 3 of 3
# runs; SEA-AD H21.33.021 r2 and H20.33.043 r1), each 60-250 s of thinking that never reached an answer
NO_THINK = {"chat_template_kwargs": {"enable_thinking": False}}
TIME_NOTE = ("Time budget: about {minutes} minutes of the {total} minute limit left, about {turns} more turns at the "
             "recent pace. If the outputs the sheet asks for are written, stop refining: acknowledge open findings and "
             "finish now (finish(report=..., acknowledge=[...]) does both); if they are not, write them now from what "
             "you have. A finished report with stated caveats is worth more than an unfinished analysis.")
FINAL_NOTE = ("Last turn: {what} left. Call finish now with the report, acknowledging open findings in the same call "
              "(finish(report=..., acknowledge=[{{key, handling}}, ...])). Keep the report short; state what is "
              "unfinished as a caveat.")
SAME_RESULT_NOTE = ("\n\nNote from the harness: this exact call returned exactly this result before (turn {turn}); "
                    "nothing has changed since. Repeating it does not move the analysis forward.")
STALL_NOTE = ("The last {n} calls repeated earlier calls and got exactly the same results: the analysis is not changing "
              "any more. {status} Decide now: if the outputs are written, acknowledge open findings and finish "
              "(finish(report=..., acknowledge=[...])); a finding you cannot resolve is reported with its caveat.")
LOOKUP_TOOLS = {"list_artifacts", "list_files", "read_file", "flow_tree"}   # repeats after compaction are fair
PREFLIGHT_NOTE = """

Checks the harness ran before your first step (no action needed to find these):
{findings}
{outputs}"""
INTERACTIVE_NOTE = """

A scientist is following this analysis and can answer:
- Flow: after gating, before writing outputs, call review_gates{gates_off} so they can confirm or move the
  thresholds and name the populations.
- scRNA-seq: after scrna_annotate, call review_labels{labels_off} so they can confirm or rename cell types.
- qPCR: after qpcr_relative_expression, before writing outputs, call review_qpcr{qpcr_off} (outlier wells, melt
  curves, reference genes, control group, method).
- Plate reader: after plate_dose_response or plate_protein_quant, before writing tables, call review_plate{plate_off}
  (wells to exclude, plateaus and Hill slope, relative or absolute IC50, standard-curve model).
- Images: after ihc_positive_cells or ihc_positive_combinations, before ihc_summarize, call review_cells{cells_off}
  (positivity thresholds, images to exclude, flat-field correction).
- Western blots: after wb_quantify and wb_normalize, before writing tables, call review_blot{blot_off} (lanes, band
  boxes, excluded lanes, background).
- Call the review once per checkpoint, even when you are confident; their decisions are final and the harness applies
  them; use the values that come back.
"""

REPEAT_NOTE = ("\n\nNote from the harness: you have made exactly this call {n} times and it failed each "
               "time. Read the error and do something different.")

# added when the lab's setting agent.custom_steps is ask or on (custom_step.py); the tool is not offered when it is off
CUSTOM_STEP_NOTE = """

Custom steps (a fallback): use the built-in tools whenever they fit, for every assay they cover; they are validated
and their results are what the lab trusts. Only when no tool covers a computation the sheet needs (an assay or a
derived quantity the tools do not know), call custom_step with a short Python function body that reads its inputs
and fills `results`. Its values are stored like any other (cite [[custom/<name>/<key>]]) but marked not validated:
say in the report which values came from a custom step, and acknowledge custom.not_validated.{review}
"""
CUSTOM_REVIEW_ASK = (" The scientist reviews each custom step's code and a dry run before it is used: if they send it "
                     "back, change the code as they say and call again with the same name.")

# added to the system prompt only when the data folder holds z-stacks, so 2-D runs keep their prompt
ZSTACK_NOTE = """

The data folder holds z-stacks:
- Z-stacks (3-D images: OME-TIFF/ImageJ stacks with several z planes, or one file per plane <image>_z01.tif): use the
  ihc3d_ tools, not ihc_load (it takes single planes). ihc3d_load (give voxel_size_um=[z, y, x] from the sheet when
  the files lack it, always for per-plane files), ihc3d_qc (depth attenuation, focus and saturation per plane),
  ihc3d_segment on the nuclear channel with the nucleus diameter in um, ihc3d_measure (volume, surface area,
  sphericity, CTCF), ihc3d_positive (threshold 'auto_batch'), ihc3d_count_spots (within='objects' for spots per
  nucleus), ihc3d_summarize and ihc3d_write_table; cite ihc3d/... IDs. Objects cut by the first/last plane are
  counted separately (count_complete); report densities per mm^3 only with a voxel size, and say so when depth
  attenuation was found. ihc3d_project makes 2-D projections for the ihc_ tools when the sheet asks for 2-D
  measures, but counts on a projection undercount objects that overlap in z.
- Mean and median nucleus volume per stack are in ihc3d_write_table(what='stacks') (volume_um3_mean,
  volume_um3_median, complete objects) and stored as ihc3d/<stack>/objects/volume_um3_mean: no custom step.
"""


# --- DNA gels (assays/gel.py, tools_gel.py): a note and the gel_ tools only for a folder of DNA gel images, so other
# runs keep their prompt
GEL_NOTE = """

The data folder holds DNA gel images (agarose or PAGE: PCR genotyping, colony PCR or restriction digests):
- Use the gel_ tools, not wb_ (western blots) or ihc_. gel_load; gel_detect_lanes with n_lanes and lane_labels from the
  sheet's lane list (every lane, ladders included; a tray or cassette strip at the image side is left out by itself and
  named in gel.lanes_border_excluded, so no profile of your own is needed); gel_ladder with the ladder lane(s) and the ladder as the sheet names
  it (give both ladder lanes when there is one at each side: sizes are then corrected lane by lane; give sizes_bp when
  the tool says it does not hold that ladder's sizes); gel_detect_bands (sizes every band in bp with an uncertainty;
  bands outside the ladder are >max / <min, never extrapolated; primer dimers below primer_dimer_max_bp are left out).
- Genotyping: gel_genotype with the expected band sizes per allele from the sheet (alleles={"WT": [300], "KO": [450]}),
  the control lanes (controls={"<lane>": "WT", "<lane>": "NTC"}) and the sheet's tolerance if it gives one (default
  10%). Digests: gel_digest with the expected fragments per lane. gel_write_table for genotypes/bands/digest tables.
  Cite gel/... IDs; calls are text: [[gel/<gel>/lane<k>/genotype]], counts [[gel/<gel>/count/<call>]].
  Genotype counts against Mendelian ratios: ratio_test (counts from the stored counts or a table, never typed).
- A band in the no-template control (gel.ntc_band) or a positive control with the wrong call
  (gel.positive_control_wrong) makes every call on that gel unreliable: do not report those genotypes as established;
  say so and recommend repeating the PCR. Empty or faint sample lanes are failed PCRs (no genotype). With someone
  present, call review_gel after gel_genotype or gel_digest and before writing tables; their corrections are final.
- An ambiguous ladder (gel.ladder_ambiguous, block: several readings fit about equally well) gets no single size: give
  top_band_bp if the sheet or figure shows the top ladder band; otherwise report each reading's sizes
  (size_bp_candidate_<id>) as candidates, never one of them as the size, and say the calls marked withheld are
  undetermined.
- Give gel_ladder a ladder, sizes_bp or top_band_bp only as the data folder records them, or with ladder_source
  saying where they come from; never a ladder from memory or a guess. A ladder not recorded (gel.ladder_unsourced,
  or an unnamed ladder: gel.ladder_assumed) leaves sizes withheld the same way.
"""


def gel_note(data_dir):
    try:
        from .assays.gel import folder_is_gel
        return GEL_NOTE if folder_is_gel(data_dir) else ""
    except Exception:  # noqa: BLE001 - a hint for the prompt; never fail a run over it
        return ""


def with_note(result, note):
    """A harness note on a tool result: a field of a JSON object result (it stays valid JSON), else appended text."""
    if result.lstrip().startswith("{"):
        try:
            obj = json.loads(result)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict):
            return json.dumps({**obj, "harness_note": note.strip().removeprefix("Note from the harness: ")})
    return result + note


def preflight_text(ws):
    """The early plan in the first message: the data problems the harness's own checks found before the model's first
    step (verifier.preflight), and the outputs the sheet asks for, i.e. when the analysis is done."""
    from . import verifier
    from .outputs_check import required_outputs
    try:
        found = verifier.preflight(ws)
    except Exception as e:  # noqa: BLE001 - a check that fails must not stop the analysis
        found = []
        ws.preflight_error = f"{type(e).__name__}: {e}"
    ws.preflight = [ws.findings.key(f) for f in found]
    shown = [f for f in found if f.severity in ("warn", "block")]
    if shown:
        lines = [f"- [{f.severity.upper()}] {ws.findings.key(f)}: {f.message}" for f in shown]
        info = len(found) - len(shown)
        findings = ("\n".join(lines) + (f"\n({info} info-level notes as well; verify lists them.)" if info else "")
                    + "\nEach is a data problem like any finding: handle it (exclude or caveat), acknowledge it before "
                    "finish, and name it in the report (which sample, what is wrong, how it was handled).")
    else:
        findings = ("- no problem in the files themselves (duplicate files, dead or empty channels, labels or settings "
                    "that differ between files, missing files the sheet names).")
    try:
        from .datafiles import data_files
        wanted = required_outputs(ws.sheet_text, [p.name for p in data_files(ws.data_dir)])
    except Exception:  # noqa: BLE001
        wanted = {}
    if wanted:
        outs = ", ".join(f"`{n}`" + (f" (columns {', '.join(c)})" if c else "") for n, c in wanted.items())
        outputs = (f"The sheet asks for these outputs: {outs}. The analysis is complete when they are written and pass "
                   "the output check; then finish (no more refining).")
    else:
        outputs = ""
    return PREFLIGHT_NOTE.format(findings=findings, outputs=outputs).rstrip() + "\n"


def zstack_note(data_dir):
    try:
        from .assays.ihc3d import folder_has_zstacks
        return ZSTACK_NOTE if folder_has_zstacks(data_dir) else ""
    except Exception:  # noqa: BLE001 - a hint for the prompt; never fail a run over it
        return ""


# bulk RNA-seq / proteomics (tools_bulkrna, tools_proteomics): their prompt note and tools only for folders holding
# count tables or protein-search output, so other runs keep their prompt (~3,500 tokens of schemas)
OMICS_TOOL_PREFIX = {"bulkrna": "bulk_", "proteomics": "prot_"}


def omics_kind(data_dir):
    try:
        from .assays.omics_detect import folder_omics
        return folder_omics(data_dir)
    except Exception:  # noqa: BLE001 - a hint for the prompt; never fail a run over it
        return None


def omics_note(kind):
    from .tools_omics_review import BULK_NOTE, PROT_NOTE
    return {"bulkrna": BULK_NOTE, "proteomics": PROT_NOTE}.get(kind, "")


def omics_hidden(name, kind, settings=None):
    if name == "review_omics":
        return kind is None or (settings or {}).get(f"{kind}.review", True) is False
    return any(name.startswith(p) for k, p in OMICS_TOOL_PREFIX.items() if k != kind)
def multiplex_note(data_dir):
    """The multiplex immunoassay note (assays/multiplex.PROMPT_NOTE), only for folders holding such data."""
    try:
        from .assays.multiplex import prompt_note
        return prompt_note(data_dir)
    except Exception:  # noqa: BLE001 - a hint for the prompt; never fail a run over it
        return ""
# ------------------------------------------------------------------ survival / tumour growth (begin)
# added to the system prompt only when the data folder holds animal survival or tumour-measurement tables
SURVIVAL_NOTE = """

The data folder holds in vivo tables (survival times and/or tumour measurements per animal and day):
- survival_load first (all tables; columns={role: column} for unusual names). Read event_coding in its result: which
  values were taken as events. survival.censoring_backwards means the coding is probably inverted: confirm it and
  re-load with invert_event=true rather than acknowledging. When someone is there, call review_survival right after
  survival_load, before any analysis.
- Separate populations, cohorts or experiments (one file each, or ids that repeat across files): load each as its own
  dataset (survival_load files=[...], dataset='cps10'); they stay side by side, so pass dataset= (or dataset='all') to
  survival_km / survival_cox / survival_write_table instead of re-implementing them in a custom step.
- Survival: survival_km (Kaplan-Meier, medians with CIs, numbers at risk, log-rank; strata= for a stratified test),
  survival_cox (hazard ratios vs the control group, then the proportional-hazards test on Schoenfeld residuals: when
  survival.ph_violated is raised, say the HR averages an effect that changes over time and show the curves;
  survival_rmst gives the restricted mean survival time, which needs no proportional hazards).
- Tumour growth: tumour_growth (curves, dropouts, starting volumes, per-animal growth rates, best response, body weight),
  tumour_tgi(day=..., control=...) on the day the sheet names, tumour_mixed_model (group x day on log volume),
  tumour_time_to_threshold(threshold_mm3=...) for time to a volume.
- Animals removed at humane endpoints leave the late means to the survivors (tumour.dropout_bias): say which view a
  number uses (available animals, with n, or last observation carried forward) and prefer growth rates, the mixed model
  or time to threshold for late comparisons; never report a late group mean without its n.
- Animals are the replicates: compare per-animal values with compare_groups (value_id
  tumour/animal/{sample}/growth_rate); cite survival/... and tumour/... IDs; write tables with survival_write_table.
- Animals per group (n) are stored by tumour_growth as tumour/group/<group>/n_animals (and the n_animals column of the
  growth tables): cite them, never count animals by hand or in a custom step.
"""


def survival_note(data_dir):
    try:
        from .assays.survival import folder_has_survival
        return SURVIVAL_NOTE if folder_has_survival(data_dir) else ""
    except Exception:  # noqa: BLE001 - a hint for the prompt; never fail a run over it
        return ""
# ------------------------------------------------------------------ survival / tumour growth (end)


# --- calcium imaging: a prompt note and the calcium_ tools only for folders of movies (other runs keep theirs) ---
CALCIUM_NOTE = """

The data folder holds calcium-imaging movies:
- Use the calcium_ tools: calcium_load (frame_rate_hz from the sheet when the files lack it; sample_map {movie:
  animal/slice/culture} when several movies come from one sample; ratio_channels for Fura-2 340/380),
  calcium_motion_correct, calcium_detect_rois (cell_diameter_um from the sheet; method 'mean' for dye-loaded or silent
  cells, 'grid'/'whole_field' for synchronous cultures, 'labels' with label_file when the sheet gives ROIs;
  modality='one_photon' for miniscope / wide-field movies), calcium_traces (neuropil_r 0.7 unless the sheet says
  otherwise; remove_rois only for flagged ROIs you checked are not cells: the flags are heuristics),
  calcium_events, calcium_stimulus when the sheet gives stimulus times,
  calcium_synchrony for network activity, calcium_summarize and calcium_write_table; cite calcium/... IDs.
- Without a frame rate no rates or kinetics exist: report counts and amplitudes and say so. Samples (animals, slices,
  cultures) are the replicates: record_conditions per sample and compare_groups on calcium/sample/{sample}/<metric>,
  never cells or ROIs. In an interactive run call review_calcium after calcium_events and before summarizing.
"""


def calcium_note(data_dir):
    try:
        from .assays.calcium import folder_has_movies
        return CALCIUM_NOTE if folder_has_movies(data_dir) else ""
    except Exception:  # noqa: BLE001 - a hint for the prompt; never fail a run over it
        return ""
# --- end calcium imaging ---


@dataclass
class AgentConfig:
    base_url: str = os.environ.get("BENCHANALYST_BASE_URL", "http://127.0.0.1:31800/v1")
    model: str = os.environ.get("BENCHANALYST_MODEL", "qwen3.6-35b-a3b")
    api_key: str = os.environ.get("BENCHANALYST_API_KEY", "local")
    # greedy by default; evaluation repeats sample (BENCHANALYST_TEMPERATURE/TOP_P/SEED) so that
    # three runs are three draws, not one run three times
    temperature: float = float(os.environ.get("BENCHANALYST_TEMPERATURE", 0.0))
    top_p: float = float(os.environ.get("BENCHANALYST_TOP_P", 1.0))
    seed: int | None = int(os.environ["BENCHANALYST_SEED"]) if os.environ.get("BENCHANALYST_SEED") else None
    max_tokens: int = 16384
    # the server's context window; history is compacted when a prompt passes 55% of it
    context_tokens: int = int(os.environ.get("BENCHANALYST_CONTEXT_TOKENS", 65536))
    max_turns: int = 80
    # wall clock includes time frozen by deploy/run_guarded.sh while A4 runs, so it can be raised
    max_wall_s: int = int(os.environ.get("BENCHANALYST_MAX_WALL_S", 45 * 60))
    max_text_only_turns: int = 3
    compact_after_tokens: int = 30_000
    keep_recent_results: int = 10
    max_result_chars: int = 60_000      # one tool result longer than this is cut (its values are artifacts)
    request_timeout_s: int = 600
    allow_remote: bool = False
    critic: bool = True           # one LLM-critic round before the report is accepted
    # evaluation ablations (tools.ABLATIONS), e.g. BENCHANALYST_ABLATE=no_verifier,no_citation_check
    ablate: tuple = tuple(a for a in os.environ.get("BENCHANALYST_ABLATE", "").split(",") if a)
    # a person is there to answer: offer the review checkpoints (tools_review.py). Off in batch runs.
    interactive: bool = False
    settings: dict = None         # settings the user pinned (settings.py); enforced on tool calls
    # interactive web runs started from the app: the Labeling and Plan checkpoints (tools_checkpoints.py). Batch runs,
    # the CLI and the evaluation keep the single loop.
    checkpoints: bool = False
    provider: str = "local"       # local | claude | codex (providers.py); the app never stores API keys
    claude_model: str | None = None   # Claude Code's model, picked in the chat box (None: providers.DEFAULT_CLAUDE_MODEL)
    effort: str | None = None     # Claude Code's --effort (low | medium | high | xhigh | max; None: the model's default)
    # Claude Code may search the web (WebSearch, WebFetch) for published knowledge: the chat box's globe. Off by default,
    # so batch runs and the evaluation never look anything up
    web_search: bool = False
    # who decides each kind of decision (whodecides.resolve): interactive web runs only. None (batch runs, the CLI,
    # the evaluation): no Decider, every call runs as the model made it, as before
    decide: dict = None
    decide_steps: dict = None     # who decides single steps ({"flow_gate|T": "manual"}), from the analysis it revises


class RemoteEndpointRefused(RuntimeError):
    pass


RESERVED_PORTS = {30000: "the CS2680 Assignment 4 model server (laptop relay and ca5090 bridge)"}


def check_local(base_url):
    """Refuse model endpoints outside this machine and private networks, and
    ports that belong to other work on the same machines."""
    u = urlparse(base_url)
    if u.port in RESERVED_PORTS:
        raise RemoteEndpointRefused(f"port {u.port} is {RESERVED_PORTS[u.port]}; BioAnalyst must "
                                    "not send requests there (its default is 31800)")
    host = u.hostname or ""
    if host in ("localhost",) or host.endswith(".local"):
        return
    try:
        addrs = {ai[4][0] for ai in socket.getaddrinfo(host, None)}
    except socket.gaierror as e:
        raise RemoteEndpointRefused(f"cannot resolve model host {host!r}: {e}") from None
    for a in addrs:
        ip = ipaddress.ip_address(a)
        if not (ip.is_loopback or ip.is_private or ip.is_link_local):
            raise RemoteEndpointRefused(
                f"model endpoint {base_url} resolves to public address {a}; BioAnalyst only "
                "sends data to a model on this machine or the local network (pass allow_remote "
                "to override)")


def estimate_tokens(messages):
    n = 0
    for m in messages:
        n += len(str(m.get("content") or ""))
        for c in m.get("tool_calls") or []:
            n += len(c["function"]["arguments"])
    return n // 4


def message_chars(messages):
    n = 0
    for m in messages:
        n += len(str(m.get("content") or ""))
        for c in m.get("tool_calls") or []:
            n += len(c["function"]["arguments"])
    return n


def estimate_prompt(messages, last_prompt_tokens=0, last_chars=0):
    """Tokens of the prompt about to be sent: the server's count of the last prompt scaled by how much the
    history has grown since (tokens per character measured on that prompt), else 1 token per 3 characters
    (conservative for JSON). v1.2 decided on the last prompt alone, so one turn of large tool results could
    take the next prompt from under 48k to 119k tokens and past the server's window."""
    chars = message_chars(messages)
    if last_prompt_tokens and last_chars:
        return int(chars * last_prompt_tokens / last_chars) + 1
    return chars // 3 + 1


def cap_result(result, cfg):
    """A single tool result longer than cfg.max_result_chars is cut, with a note; its values are stored artifacts."""
    if len(result) <= cfg.max_result_chars:
        return result
    return (result[:cfg.max_result_chars] + f"\n[... result cut at {cfg.max_result_chars} of {len(result)} "
            "characters to fit the context; every value is a stored artifact: use list_artifacts with a prefix, "
            "or call the tool on fewer items]")


def _stub(m):
    return {**m, "content": f"[earlier result omitted ({len(m['content'])} chars); call the tool again if you "
                            "need it]"}


def compact(messages, cfg, last_prompt_tokens=0, last_chars=0):
    """Shorten the history so the prompt about to be sent fits: (1) once it passes 55% of cfg.context_tokens, stub
    tool results older than the last cfg.keep_recent_results; (2) if still over, stub all but the last 2; (3) if the
    prompt plus room to answer would still pass the window, cut the remaining long results. Sizes are estimated for
    the prompt being sent (estimate_prompt), not taken from the last one."""
    est = estimate_prompt(messages, last_prompt_tokens, last_chars)
    ratio = (est / max(message_chars(messages), 1))
    budget = 0.55 * cfg.context_tokens
    if est <= budget and (last_prompt_tokens or estimate_tokens(messages) <= cfg.compact_after_tokens):
        return messages
    pos = [i for i, m in enumerate(messages) if m["role"] == "tool"]
    out = list(messages)
    for keep in ([cfg.keep_recent_results] if cfg.keep_recent_results else []) + [2]:
        stale = set(pos[:-keep]) if keep else set(pos)
        out = [(_stub(m) if i in stale and len(str(m["content"])) > 300 else m) for i, m in enumerate(out)]
        if message_chars(out) * ratio <= budget:
            return out
    room = cfg.context_tokens - 2048 - 1024            # leave room for a short answer
    over = message_chars(out) * ratio - room
    if over > 0:
        for i in sorted((i for i in pos if len(str(out[i]["content"])) > 2000), key=lambda i: -len(out[i]["content"])):
            c = out[i]["content"]
            cut = max(2000, len(c) - int(over / ratio) - 200)
            out[i] = {**out[i], "content": c[:cut] + f"\n[... cut at {cut} of {len(c)} characters to fit the "
                                                     "context; call the tool again on fewer items if you need more]"}
            over = message_chars(out) * ratio - room
            if over <= 0:
                break
    return out


def is_context_error(e):
    t = str(e).lower()
    return "context" in t and any(w in t for w in ("maximum context", "exceeds the context", "context length",
                                                   "context window", "too long"))


def _unreachable(e):
    """The model server is down, timed out or refuses this client: a plain (non-streaming) retry would fail the same
    way, so it is not a reason to fall back from streaming."""
    return isinstance(e, (ConnectionError, TimeoutError)) or type(e).__name__ in (
        "APIConnectionError", "APITimeoutError", "AuthenticationError", "PermissionDeniedError", "NotFoundError")


def find_sheet(ws):
    files = ws.file_names()
    for pref in ("experiment.md", "experiment.yaml", "experiment.yml", "sheet.md", "task.md", "README.md"):
        if pref in files:
            return pref
    texts = [f for f in files if f.endswith((".md", ".txt", ".yaml", ".yml"))]
    return texts[0] if texts else None


class Agent:
    def __init__(self, ws: T.Workspace, cfg: AgentConfig, client=None):
        self.ws, self.cfg = ws, cfg
        if client is None and cfg.provider in ("claude", "codex"):
            from .providers import client_for
            client = client_for(cfg)
        if client is None:
            if not cfg.allow_remote:
                check_local(cfg.base_url)
            from openai import OpenAI
            client = OpenAI(base_url=cfg.base_url, api_key=cfg.api_key, max_retries=3,
                            timeout=cfg.request_timeout_s)
        self.client = client
        self.log_path = ws.out_dir / "trajectory.jsonl"
        ws.settings = dict(cfg.settings or {})
        bad = set(cfg.ablate) - T.ABLATIONS
        if bad:
            raise ValueError(f"unknown ablations {sorted(bad)}; known: {sorted(T.ABLATIONS)}")
        ws.ablate = set(cfg.ablate)
        if cfg.checkpoints and cfg.interactive:
            from .tools_checkpoints import CheckpointState
            ws.checkpoint = CheckpointState()
        if cfg.critic and "no_verifier" not in ws.ablate:
            from .critic import make_critic
            ws.critic = make_critic(client, cfg.model)
        if cfg.decide and cfg.interactive:
            # who decides (whodecides.py): the review switches follow the scientist's choices, and decisions they do
            # themselves (or confirm without a review checkpoint) go through the Decider
            from . import whodecides as wd
            ws.settings.update(wd.legacy_settings(cfg.decide))
            if getattr(ws, "decider", None) is None and (wd.explicit(cfg.decide) or cfg.decide_steps):
                ws.decider = wd.Decider(ws, cfg.decide, steps=cfg.decide_steps)

    def _log(self, **rec):
        rec["t"] = round(time.time(), 2)
        with open(self.log_path, "a") as f:
            f.write(json.dumps(rec, default=str) + "\n")

    def _live(self, kind, **fields):
        """Tell the app's live view (ws.live, a livefeed.LiveFeed) what happens; batch runs have none."""
        live = getattr(self.ws, "live", None)
        if live is None:
            return
        try:
            live(kind, **fields)
        except Exception:  # noqa: BLE001 - the live view never stops an analysis
            pass

    def _request(self, turn, **request):
        """One model request. In the app (ws.live set, a local model) it streams, so the scientist sees the reasoning
        as it comes; if streaming fails it falls back to whole replies for the rest of the run. Elsewhere (batch runs,
        the CLI, the evaluation) it is the plain request it always was."""
        if getattr(self.ws, "live", None) is None or not getattr(self, "_stream", False):
            return self.client.chat.completions.create(**request)
        from .streaming import complete
        try:
            return complete(self.client, on_reasoning=lambda d: self._live("reasoning", turn=turn, delta=d),
                            on_content=lambda d: self._live("content", turn=turn, delta=d), **request)
        except Exception as e:  # noqa: BLE001 - a context overflow is handled by the caller; anything else retried
            if is_context_error(e) or _unreachable(e):
                raise                  # the server is down or refuses us: no plain retry, the run says why it stopped
            self._stream = False
            self._log(event="stream_fallback", turn=turn, error=f"{type(e).__name__}: {e}"[:300])
            self._live("note", turn=turn, text="Live reasoning stopped; each step's reasoning shows when it ends.")
            return self.client.chat.completions.create(**request)

    def _steer(self, messages, turn):
        """Messages the scientist typed while the agent works reach it before its next step, as a user message
        (compact() only shortens old tool results, so they stay in the conversation)."""
        got = [m.strip() for m in (self.ws.inbox() if self.ws.inbox else []) if m and m.strip()]
        if not got:
            return
        for m in got:
            self.ws.steering.append({"turn": turn, "text": m})
            self._log(event="steer", turn=turn, text=m)
            self._live("steer", turn=turn, text=m)
            if self.ws.event_log:
                self.ws.event_log("message", text=m)
        text = STEER_NOTE.format(messages="\n".join(f"- {m}" for m in got))
        if messages[-1]["role"] == "user":
            messages[-1] = {**messages[-1], "content": messages[-1]["content"] + "\n\n" + text}
        else:
            messages.append({"role": "user", "content": text})

    def _pace(self, turn_s):
        """Seconds per turn at the recent pace (median of the last 6 turns), once 3 turns have run."""
        if len(turn_s) < 3:
            return None
        recent = sorted(turn_s[-6:])
        return max(recent[len(recent) // 2], 1e-3)

    def _turns_left(self, turn, elapsed, turn_s):
        """(turns left by the turn limit, turns left by the time limit at the recent pace or None)."""
        left = self.cfg.max_turns - turn + 1
        pace = self._pace(turn_s)
        by_time = int(max(self.cfg.max_wall_s - elapsed, 0) / pace) if pace else None
        return left, by_time

    def _time_bound(self, turn, elapsed, turn_s):
        left, by_time = self._turns_left(turn, elapsed, turn_s)
        return by_time is not None and by_time < left

    def _budget_notes(self, messages, turn, elapsed, turn_s, noted, loop):
        """v1.5's turn-budget notes (20 and 8 turns left), v1.6: counted in whichever runs out first, turns or time at
        the recent pace (Ornith runs hit the 45-minute limit at 37-59 turns, where the turn-based note never fired),
        and a last-turn note. Returns True on the last turn."""
        cfg = self.cfg
        if cfg.max_turns <= 30:
            return False
        left, by_time = self._turns_left(turn, elapsed, turn_s)
        eff = min(left, by_time) if by_time is not None else left
        timed = by_time is not None and by_time < left
        if eff <= 1 and "final" not in noted:
            noted.update({20, 8, "final"})
            minutes = max(cfg.max_wall_s - elapsed, 0) / 60
            what = f"about {minutes:.0f} minute(s) of the time limit" if timed else "one turn of the turn limit"
            messages.append({"role": "user", "content": FINAL_NOTE.format(what=what)})
            self._log(event="final_note", turn=turn, left=left, by_time=by_time)
            loop["final_note"] = True
            return True
        crossed = [th for th in (20, 8) if eff <= th and th not in noted]
        if not crossed:
            return False
        noted.update(crossed)
        th = min(crossed)
        if timed:
            text = TIME_NOTE.format(minutes=max(round((cfg.max_wall_s - elapsed) / 60), 1),
                                    total=round(cfg.max_wall_s / 60), turns=by_time)
        else:
            text = BUDGET_NOTE.format(left=left, total=cfg.max_turns)
        messages.append({"role": "user", "content": text})
        self._log(event="budget_note", turn=turn, left=left, by_time=by_time, threshold=th)
        loop["budget_notes"].append({"turn": turn, "left": left, "by_time": by_time})
        return False

    def _outputs_status(self):
        ws = self.ws
        try:
            from .outputs_check import check as check_outputs, required_outputs
            if not required_outputs(ws.sheet_text):
                return ""
            probs = check_outputs(ws.sheet_text, ws.out_dir, ws.data_dir)
        except Exception:  # noqa: BLE001
            return ""
        if not probs:
            return "The outputs the sheet asks for are written and pass the output check."
        return "Outputs still missing or with other columns: " + ", ".join(
            f"{p['file']} ({p['problem']})" for p in probs) + "."

    def run(self, extra_instructions=""):
        ws, cfg = self.ws, self.cfg
        sheet_name = find_sheet(ws)
        sheet = ws.data_path(sheet_name).read_text() if sheet_name else "(no experiment sheet found)"
        ws.sheet_text = sheet
        ws.interactive = cfg.interactive
        (ws.out_dir / "sheet.md").write_text(sheet)
        # a backend the settings (or the workflow) pin that is missing here: asked in an interactive run, stops a batch
        # run, with the install command (environment.py); never a silent fallback
        from . import environment as env_mod
        pin_stop = env_mod.handle_pins(ws, interactive=cfg.interactive)
        from .settings import prompt_section
        system = SYSTEM_PROMPT.replace(SCRNA_NAMING_REFERENCE, scrna_naming(cfg.provider)) + prompt_section(ws.settings)
        if cfg.interactive:
            off = " (the scientist turned this off in settings: skip it)"
            system += INTERACTIVE_NOTE.format(
                gates_off="" if ws.settings.get("flow.review_gates", True) else off,
                labels_off="" if ws.settings.get("scrna.review_labels", True) else off,
                qpcr_off="" if ws.settings.get("qpcr.review", True) else off,
                plate_off="" if ws.settings.get("platereader.review", True) else off,
                cells_off="" if ws.settings.get("ihc.review_cells", True) else off,
                blot_off="" if ws.settings.get("wb.review", True) else off)
        if ws.checkpoint is not None:
            from .tools_checkpoints import CHECKPOINT_NOTE
            system += CHECKPOINT_NOTE
        has_zstacks = bool(zstack_note(ws.data_dir))
        system += zstack_note(ws.data_dir) if has_zstacks else ""
        omics = omics_kind(ws.data_dir)
        system += omics_note(omics)
        system += multiplex_note(ws.data_dir)          # multiplex immunoassays: only for such folders
        has_gel = bool(gel_note(ws.data_dir))                # DNA gels
        system += GEL_NOTE if has_gel else ""
        system += survival_note(ws.data_dir)          # survival / tumour growth
        from .custom_step import mode_of as custom_mode
        custom = custom_mode(ws.settings)
        if custom != "off":
            system += CUSTOM_STEP_NOTE.format(
                review=CUSTOM_REVIEW_ASK if custom == "ask" and cfg.interactive and ws.review_handler else "")
        has_calcium = bool(calcium_note(ws.data_dir))          # calcium imaging
        system += CALCIUM_NOTE if has_calcium else ""
        t0 = time.monotonic()
        first = USER_TEMPLATE.format(files=", ".join(ws.file_names()), sheet_name=sheet_name or "-", sheet=sheet)
        from . import trace as trace_mod      # inputs.json: the data files and their sha256, before the first step
        if not (ws.out_dir / trace_mod.INPUTS).exists():
            try:
                trace_mod.write_input_manifest(ws.data_dir, ws.out_dir)
            except OSError as e:
                self._log(event="inputs_manifest_error", error=str(e))
        if "no_verifier" not in ws.ablate and not pin_stop:   # v1.6: deterministic data checks and the outputs, before turn 1
            first += preflight_text(ws)
            ws.save_state()
        messages = [{"role": "system", "content": system + extra_instructions},
                    {"role": "user", "content": first}]
        self._log(event="start", model=cfg.model, base_url=cfg.base_url, data=str(ws.data_dir),
                  preflight=getattr(ws, "preflight", None), preflight_s=round(time.monotonic() - t0, 2))
        usage = {"prompt_tokens": 0, "completion_tokens": 0}
        tool_calls = errors = text_only = turn = last_prompt = last_chars = 0
        last_finish_error = None
        outputs_ok_turn = None
        outputs_reminded = False
        failed_calls: dict[str, int] = {}
        seen_results: dict[str, int] = {}      # v1.6: (tool, arguments, result) -> first turn it was seen
        loop = {"truncated": 0, "no_think_turns": 0, "redundant_calls": 0, "stall_notes": 0, "budget_notes": [],
                "final_note": False}
        no_think = False                       # this turn's request goes with thinking off
        redundant_streak = redundant_since_note = 0
        turn_s: list[float] = []               # seconds per turn (model + tools), for the time budget
        noted: set[int] = set()
        reason = "max_turns"
        schemas = T.schemas(ws.ablate, interactive=cfg.interactive, checkpoints=ws.checkpoint is not None)
        if cfg.interactive:
            skip = {n for n, k in (("review_gates", "flow.review_gates"), ("review_labels", "scrna.review_labels"),
                                   ("review_plate", "platereader.review"), ("review_qpcr", "qpcr.review"),
                                   ("review_cells", "ihc.review_cells"), ("review_blot", "wb.review"))
                    if not ws.settings.get(k, True)}
            schemas = [sc for sc in schemas if sc["function"]["name"] not in skip]
        if not has_zstacks:   # the 3-D tools are offered only for a folder of z-stacks (~2,400 tokens of schemas)
            schemas = [sc for sc in schemas if not sc["function"]["name"].startswith("ihc3d_")]
        schemas = [sc for sc in schemas if not omics_hidden(sc["function"]["name"], omics, ws.settings)]
        if not has_gel:       # the DNA gel tools are offered only for a folder of gel images
            schemas = [sc for sc in schemas if not (sc["function"]["name"].startswith("gel_")
                                                    or sc["function"]["name"] == "review_gel")]
        elif not ws.settings.get("gel.review", True):
            schemas = [sc for sc in schemas if sc["function"]["name"] != "review_gel"]
        if not has_calcium:   # calcium imaging: its tools only for a folder of movies
            schemas = [sc for sc in schemas if not sc["function"]["name"].startswith("calcium_")
                       and sc["function"]["name"] != "review_calcium"]
        elif cfg.interactive and not ws.settings.get("calcium.review", True):
            schemas = [sc for sc in schemas if sc["function"]["name"] != "review_calcium"]
        if ws.settings.get("flow.compensate") is False:      # the scientist says the data are already compensated
            schemas = [sc for sc in schemas if sc["function"]["name"] != "flow_compensate"]
        if custom == "off":                                  # the lab turned custom steps off: not offered at all
            schemas = [sc for sc in schemas if sc["function"]["name"] != "custom_step"]
        # the app's live view streams the reasoning (a local model only; BENCHANALYST_STREAM=0 turns it off)
        self._stream = (getattr(ws, "live", None) is not None and cfg.provider == "local"
                        and os.environ.get("BENCHANALYST_STREAM", "1") != "0")
        if custom == "off" or ws.settings.get("agent.extra_packages") == "off" or ws.review_handler is None:
            # extra packages need custom steps and someone to approve them (tools_packages.py)
            schemas = [sc for sc in schemas if sc["function"]["name"] != "request_package"]
        try:
            if pin_stop:
                raise T.ToolError(pin_stop)
            for turn in range(1, cfg.max_turns + 1):
                if time.monotonic() - t0 > cfg.max_wall_s:
                    reason = "time_limit"
                    break
                stop = getattr(ws, "stop_requested", None)        # the scientist took over (manual.py) or stopped it
                got_stop = stop() if stop is not None else None   # in the app; never set in batch runs
                if got_stop:
                    reason = got_stop if isinstance(got_stop, str) else "taken_over"
                    break
                self._steer(messages, turn)
                self._live("turn", turn=turn)
                turn_t0 = time.monotonic()
                if self._budget_notes(messages, turn, turn_t0 - t0, turn_s, noted, loop):
                    no_think = no_think or self._time_bound(turn, turn_t0 - t0, turn_s)
                    ws.critic = None                 # the last turn: no extra reviewer call before the report
                extra = {"top_p": cfg.top_p, "presence_penalty": 0.0}
                if cfg.seed is not None:
                    extra["seed"] = cfg.seed
                if no_think and cfg.provider == "local":
                    extra["extra_body"] = NO_THINK
                    loop["no_think_turns"] += 1
                this_no_think, no_think = no_think, False
                sent = compact(messages, cfg, last_prompt, last_chars)
                est = estimate_prompt(sent, last_prompt, last_chars)
                try:
                    resp = self._request(
                        turn, model=cfg.model, messages=sent, tools=schemas, temperature=cfg.temperature,
                        max_tokens=min(cfg.max_tokens, max(2048, cfg.context_tokens - est - 1024)), **extra)
                except Exception as e:  # noqa: BLE001 - one retry with a much shorter history on a context overflow
                    if not is_context_error(e):
                        raise
                    import dataclasses
                    tight = dataclasses.replace(cfg, context_tokens=cfg.context_tokens // 2, keep_recent_results=2)
                    sent = compact(messages, tight, last_prompt or est, last_chars or message_chars(sent))
                    self._log(event="context_retry", turn=turn, error=str(e)[:300], chars=message_chars(sent))
                    resp = self._request(
                        turn, model=cfg.model, messages=sent, tools=schemas, temperature=cfg.temperature,
                        max_tokens=2048, **extra)
                last_chars = message_chars(sent)
                u = getattr(resp, "usage", None)
                last_prompt = (getattr(u, "prompt_tokens", 0) or 0) if u else 0
                for k in usage:
                    usage[k] += (getattr(u, k, 0) or 0) if u else 0
                choice = resp.choices[0]
                msg = choice.message
                calls = msg.tool_calls or []
                assistant = {"role": "assistant", "content": msg.content or ""}
                if calls:
                    assistant["tool_calls"] = [{"id": c.id, "type": "function",
                                                "function": {"name": c.function.name,
                                                             "arguments": c.function.arguments}}
                                               for c in calls]
                messages.append(assistant)
                self._log(event="assistant", turn=turn, content=msg.content,
                          reasoning=getattr(msg, "reasoning_content", None) or getattr(msg, "reasoning", None),
                          tool_calls=assistant.get("tool_calls"), finish_reason=choice.finish_reason,
                          no_think=this_no_think or None)
                self._live("turn_end", turn=turn, content=msg.content,
                           reasoning=getattr(msg, "reasoning_content", None) or getattr(msg, "reasoning", None),
                           tools=[c.function.name for c in calls])
                if not calls:
                    truncated = choice.finish_reason == "length"
                    loop["truncated"] += truncated
                    if truncated and not this_no_think:
                        no_think = True              # v1.6: retried with thinking off, not counted as text-only
                        self._log(event="no_think_retry", turn=turn)
                    else:
                        text_only += 1
                    if text_only >= cfg.max_text_only_turns:
                        reason = "no_tool_calls"
                        break
                    if truncated:
                        nudge = NUDGE_TRUNCATED
                    elif last_finish_error:                      # v1.5: models took a rejected finish for done
                        nudge = NUDGE_REJECTED.format(why=last_finish_error)
                    else:
                        nudge = NUDGE
                    messages.append({"role": "user", "content": nudge})
                    turn_s.append(time.monotonic() - turn_t0)
                    continue
                text_only = 0
                done = False
                turn_new = turn_counted = 0
                for c in calls:
                    try:
                        args = json.loads(c.function.arguments or "{}")
                        if not isinstance(args, dict):
                            raise ValueError("arguments must be a JSON object")
                    except (json.JSONDecodeError, ValueError) as e:
                        result, is_err = f"error: arguments are not valid JSON ({e})", True
                    else:
                        self._live("tool", turn=turn, name=c.function.name, args=args)
                        decider = getattr(ws, "decider", None)    # who decides (whodecides.py); None in batch runs
                        if decider is not None:
                            decider.reason = msg.content or ""
                            result, is_err = decider(c.function.name, args)
                        else:
                            result, is_err = T.execute(ws, c.function.name, args)
                        self._live("tool_done", turn=turn, name=c.function.name, is_error=is_err, result=result[:240])
                    tool_calls += 1
                    errors += is_err
                    if is_err:
                        sig = c.function.name + ":" + (c.function.arguments or "")
                        failed_calls[sig] = failed_calls.get(sig, 0) + 1
                        if failed_calls[sig] >= 2:
                            result += REPEAT_NOTE.format(n=failed_calls[sig])
                    elif c.function.name != "finish":
                        # v1.6: the same call with the same result changes nothing (round-1 runs that did not finish
                        # spent 15-33 turns on such repeats: re-annotating, re-writing, re-verifying)
                        rsig = "\x00".join((c.function.name, c.function.arguments or "",
                                            hashlib.sha1(result.encode()).hexdigest()))
                        counted = c.function.name not in LOOKUP_TOOLS
                        turn_counted += counted
                        if rsig in seen_results:
                            result = with_note(result, SAME_RESULT_NOTE.format(turn=seen_results[rsig]))
                            loop["redundant_calls"] += counted
                            redundant_since_note += counted
                        else:
                            seen_results[rsig] = turn
                            turn_new += counted
                    decided = ws.decider.take() if getattr(ws, "decider", None) is not None else {}
                    self._log(event="tool", turn=turn, name=c.function.name, is_error=is_err,
                              result=result[:4000], **decided)
                    messages.append({"role": "tool", "tool_call_id": c.id, "content": cap_result(result, cfg)})
                    if c.function.name == "finish":
                        if is_err:
                            last_finish_error = re.sub(r"\s+", " ", result.replace("error: ", "", 1))[:300]
                        else:
                            done = True
                            last_finish_error = None
                if done:
                    reason = "finished"
                    break
                if not outputs_reminded and ws.sheet_text and "no_verifier" not in ws.ablate:
                    from .outputs_check import check as check_outputs, required_outputs
                    if required_outputs(ws.sheet_text) and not check_outputs(ws.sheet_text, ws.out_dir, ws.data_dir):
                        outputs_ok_turn = outputs_ok_turn or turn
                        if turn - outputs_ok_turn >= 8:
                            messages.append({"role": "user", "content": OUTPUTS_DONE_NOTE})
                            self._log(event="outputs_done_note", turn=turn)
                            outputs_reminded = True
                redundant_streak = redundant_streak + 1 if turn_counted and not turn_new else 0
                if (redundant_streak >= 3 or redundant_since_note >= 8) and loop["stall_notes"] < 3:
                    messages.append({"role": "user", "content": STALL_NOTE.format(
                        n=redundant_since_note, status=self._outputs_status())})
                    self._log(event="stall_note", turn=turn, repeated=redundant_since_note)
                    loop["stall_notes"] += 1
                    redundant_streak = redundant_since_note = 0
                turn_s.append(time.monotonic() - turn_t0)
        except T.ToolError as e:
            reason = f"error: {e}"
        except Exception as e:  # the model server failing is reported, not raised
            reason = f"error: {type(e).__name__}: {e}"
            if _unreachable(e):           # what to do, in the scientist's words (the app shows the reason)
                from .ask import friendly_error
                reason = reason.rstrip(". ") + f". {friendly_error(e)} Or continue this analysis by hand"
        meta = {"reason": reason, "finished": ws.finished_report is not None, "turns": turn,
                "tool_calls": tool_calls, "tool_errors": errors,
                "wall_s": round(time.monotonic() - t0, 1), **usage, "model": cfg.model,
                "temperature": cfg.temperature, "top_p": cfg.top_p, "seed": cfg.seed,
                "ablate": sorted(ws.ablate),
                "report": ws.finished_report, "outputs": ws.outputs, "data_dir": str(ws.data_dir),
                "questions": ws.questions, "reviews": len(ws.reviews), "checkpoints": ws.checkpoint is not None, "steering": ws.steering, "interactive": cfg.interactive,
                "settings": ws.settings, "preflight": getattr(ws, "preflight", None), "loop": loop,
                **({"decide": cfg.decide} if cfg.decide else {})}
        from . import environment as env_mod      # environment.json; meta keeps its short form
        meta["environment"] = env_mod.write_run_record(ws)
        (ws.out_dir / "meta.json").write_text(json.dumps(meta, indent=1, default=str))
        self._log(event="end", **meta)
        self._live("end", reason=reason)
        return meta


STEER_NOTE = ("The scientist sent this while you were working:\n{messages}\n\nFollow it from here on. If it changes a "
              "step you already did, redo that step (and what depends on it) before finishing; if it is a question, "
              "answer it briefly in your next message and carry on. Say in the report what you changed because of it.")


def analyze(data_dir, out_dir, cfg: AgentConfig | None = None, client=None, ask_handler=None, kb=None,
            review_handler=None, event_log=None, extra_instructions="", inbox=None, stop=None, live=None,
            after_run=None):
    """Run one analysis. ask_handler(question, options) answers ask_user (None: batch mode).
    review_handler(request) answers the review checkpoints (interactive runs). stop() -> True (or the reason, a
    string) when the scientist takes over or stops it (the run ends before its next step; None in batch runs).
    event_log(kind, **fields) records steps in the experiment log. kb: a KB to file the analysis in.
    live(kind, **fields): the app's live view (livefeed.LiveFeed); with it the model's replies are streamed.
    after_run(ws, meta) -> meta: more work on the finished workspace (the web's Auto mode explores, explore.py).
    Both are None in batch runs, the CLI and the evaluation, whose requests stay as they were and never explore."""
    out = Path(out_dir)
    if (out / "trajectory.jsonl").exists():
        (out / "trajectory.jsonl").unlink()
    for name in ("inputs.json", "ledger.jsonl", "writes.jsonl", "trace.json", "report_source.md", "audit.json",
                 "AUDIT.md"):
        (out / name).unlink(missing_ok=True)     # a new analysis in this folder starts a new data trace (trace.py)
    ws = T.Workspace(data_dir, out)
    ws.ask_handler = ask_handler
    ws.review_handler = review_handler
    ws.event_log = event_log
    ws.inbox = inbox
    ws.live = live
    if stop is not None:
        ws.stop_requested = stop
    meta = Agent(ws, cfg or AgentConfig(), client).run(extra_instructions)
    if after_run is not None and meta.get("finished"):
        meta = after_run(ws, meta) or meta
    if kb is not None and meta["finished"]:
        meta["kb_experiment"] = kb.ingest_run(out)
        (out / "meta.json").write_text(json.dumps(meta, indent=1, default=str))
    return meta
