"""Figure layouts (REDESIGN §3.5; the seven Layouts boards): templates that arrange an analysis's panels on the page
at the journal preset's width, each slot filled from what the analysis stored, or saying what is missing.

A template is rows of slots; each slot names a role ("strategy", "group", "dose_table" ...) and its share of the
row. Applying one writes an edit set (figedits.py): the page width (a column of the preset), the panels in rows
(their heights come from their own drawings, so text keeps its printed size), the layout panels shown and the
others hidden, a "Show data as" form or detail where the template asks, and the slots nothing fills ("missing",
drawn on the page as a note, never exported). Undo goes back to the page before.

    LAYOUTS                                   every template: board, letter, name, width, rows, built or "needs"
    gallery(run_dir, meta) -> [layout]        the templates of this analysis's assays, each with fit and missing
    apply(run_dir, layout_id, meta) -> edits  the edit set that puts the panels in that layout
"""

import re

from . import figedits as FE
from . import figstyle as FS

BOARDS = {"groups": "Comparing groups", "flow": "Flow cytometry", "scrna": "Single-cell RNA-seq",
          "plate": "ELISA, plate reader, dose–response", "qpcr": "qPCR", "blot": "Western blot",
          "imaging": "IF and IHC imaging"}


def _L(id_, board, letter, name, width, rows=None, use="", needs=None, form=None, details=None):
    return {"id": id_, "board": board, "letter": letter, "name": name, "width": width, "rows": rows or [],
            "use": use, "built": needs is None, "needs": needs, "form": form, "details": details or {}}


def S(role, w=1.0, label=None, many=False, form=None, optional=False):
    """A slot. optional: left out (its width shared by the others) when nothing fills it, instead of a note."""
    return {"role": role, "w": w, "label": label or ROLE_LABELS.get(role, role), "many": many, "form": form,
            "optional": optional}


ROLE_LABELS = {
    "group": "groups, dots + mean ± SD", "groups_row": "one panel per measure", "paired": "paired, lines join pairs",
    "superplot": "SuperPlot", "strategy": "gating strategy", "representatives": "representatives per group",
    "summary": "% per mouse", "histogram": "histogram overlay", "mfi": "MFI per mouse", "counts": "cells/µL",
    "composition": "composition per mouse", "elisa_curve": "standard curve", "elisa_samples": "samples (pg/mL)",
    "analytes": "one panel per analyte", "dose_table": "dose–response + IC50 table", "dose": "dose–response",
    "forest": "IC50 with 95% CI", "fc_one": "fold change, log2 axis", "genes": "gene panel, shared log2 axis",
    "time": "time course", "time_point": "key time point", "blot_strip": "blot with MW marks", "blot_quant":
    "quantification", "tp_strip": "blot + total protein", "channels": "channels + merge", "quant": "per animal",
    "objects": "outlines", "density": "density", "area": "object area", "umap": "UMAP, labels on the data",
    "dotplot": "marker dot plot", "composition_sc": "composition per sample", "estimation": "effect and 95% CI",
}

LAYOUTS = [
    # comparing groups (Layouts-Groups)
    _L("groups_a", "groups", "A", "One measure, one column", "single", [[S("group")]],
       "One comparison is the finding (KO vs WT). Default for 2–4 groups with n < 20."),
    _L("groups_b", "groups", "B", "Small multiples, one row", "double", [[S("groups_row", many=True)]],
       "Several populations or readouts with the same groups."),
    _L("groups_c", "groups", "C", "Two factors, clustered", "onehalf", needs="two factors recorded for the samples "
       "(e.g. genotype and drug) and a stored two-way test"),
    _L("groups_d", "groups", "D", "Paired, before and after", "single", [[S("paired")]],
       "The same mouse, donor or well measured twice (a subject column in Labeling)."),
    _L("groups_e", "groups", "E", "SuperPlot (cells within replicates)", "onehalf", [[S("superplot", form="superplot")]],
       "Per-cell values from a few independent replicates; the test runs on the replicate values."),
    _L("groups_f", "groups", "F", "Estimation plot (effect and 95% CI)", "single",
       needs="a floating-axis estimation panel (the stored difference and CI are there; this panel is not built yet)"),
    # flow cytometry (Layouts-Flow)
    _L("flow_a", "flow", "A", "Gating strategy strip", "double", [[S("strategy")]],
       "Every flow analysis: left to right, each plot titled by its parent (Nature reporting summary)."),
    _L("flow_b", "flow", "B", "Strategy, representatives, summary", "double",
       [[S("strategy")], [S("representatives", 0.5), S("summary", 0.25), S("summary", 0.25, optional=True)]],
       "The standard immunology figure: how we gated, what it looks like per group, the numbers per mouse."),
    _L("flow_c", "flow", "C", "Batch grid: samples × gates", "double",
       needs="the batch-grid panel (one tile per sample and gate) is not built yet"),
    _L("flow_d", "flow", "D", "Histogram overlay + MFI", "double",
       [[S("histogram", 0.5), S("mfi", 0.25), S("summary", 0.25)]],
       "Expression level of one marker, not a population's size."),
    _L("flow_e", "flow", "E", "Backgating check", "double", needs="the backgating panel is not built yet"),
    _L("flow_f", "flow", "F", "Percent and absolute counts", "double",
       [[S("summary", 0.25), S("counts", 0.25), S("composition", 0.5)]],
       "When one subset expands, others' percentages drop without fewer cells."),
    # single-cell RNA-seq (Layouts-scRNA)
    _L("scrna_a", "scrna", "A", "Atlas: UMAP + marker dot plot", "double", [[S("umap", 0.45), S("dotplot", 0.55)]],
       "The cell types found and the evidence for each label."),
    _L("scrna_b", "scrna", "B", "Composition by condition", "double", [[S("composition_sc", 0.6), S("group", 0.4)]],
       "Which cell types change in proportion between conditions, with samples as replicates."),
    _L("scrna_c", "scrna", "C", "Genes on the embedding", "double", needs="per-gene UMAP panels (expression on the "
       "embedding) are not stored by the analysis"),
    _L("scrna_d", "scrna", "D", "Quality control per sample", "double", needs="per-sample QC distributions (genes, "
       "counts, % mito per cell) as a stored table"),
    _L("scrna_e", "scrna", "E", "Subclustering a parent type", "double", needs="a stored subcluster step"),
    _L("scrna_f", "scrna", "F", "Differential expression (pseudobulk)", "double", needs="a stored pseudobulk "
       "differential-expression table"),
    # ELISA, plate reader, dose-response (Layouts-Plate)
    _L("elisa_a", "plate", "A", "Standard curve + sample concentrations", "double",
       [[S("elisa_curve", 0.5), S("elisa_samples", 0.5)]],
       "Every ELISA: the curve shows the assay worked; the samples are the result, in concentration units."),
    _L("elisa_b", "plate", "B", "Multi-analyte panel", "double", [[S("analytes", many=True)]],
       "Cytokine panels and multiplex bead assays: one small panel per analyte, same groups."),
    _L("dr_c", "plate", "C", "Dose–response with IC50 table", "double", [[S("dose_table")]],
       "Drug or inhibitor titrations on several lines or compounds."),
    _L("dr_d", "plate", "D", "IC50 comparison (forest)", "double", [[S("dose", 0.5), S("forest", 0.5)]],
       "Many lines or compounds where the potency ranking is the result."),
    _L("plate_e", "plate", "E", "Plate QC", "double", needs="the raw signal of every well as a stored table (a plate "
       "heatmap panel is not built yet)"),
    # qPCR (Layouts-qPCR)
    _L("qpcr_a", "qpcr", "A", "One gene, fold change", "single", [[S("fc_one")]],
       "A single target relative to control; the control mean at 1 on a log2 axis.", details={"log2": "on"}),
    _L("qpcr_b", "qpcr", "B", "Gene panel, shared axis", "double", [[S("genes")]],
       "A handful of targets in the same samples; one shared log2 axis."),
    _L("qpcr_c", "qpcr", "C", "Heatmap of log2 fold change", "onehalf", needs="many genes × conditions or time points "
       "(a heatmap panel is not built yet)"),
    _L("qpcr_d", "qpcr", "D", "Time course", "double", use="Induction kinetics after stimulation, with the key time "
       "point broken out as dots.", needs="a time column (e.g. 0, 6, 24 h) in Labeling; the time-course panel itself is "
       "not built yet"),
    _L("qpcr_e", "qpcr", "E", "Assay QC", "double", needs="standard-curve efficiency, melt and reference-Cq panels "
       "side by side (melt and reference stability are drawn as separate panels)"),
    # western blot (Layouts-Blot)
    _L("blot_a", "blot", "A", "Blot + quantification", "double", [[S("blot_strip", 0.5), S("blot_quant", 0.5)]],
       "One target and its control, with the quantification from every lane beside it."),
    _L("blot_b", "blot", "B", "Pathway time course", "double", needs="time points recorded per lane and phospho/total "
       "pairs from the same lysate"),
    _L("blot_c", "blot", "C", "Total-protein normalisation", "double", [[S("tp_strip", 0.5), S("blot_quant", 0.5)]],
       "When no housekeeping protein is shown to be stable (JBC's preference)."),
    _L("blot_d", "blot", "D", "Uncropped membranes", "double", needs="an uncropped-membrane panel with crop boxes "
       "(not built yet; the stored blot images are the uncropped scans)"),
    _L("blot_e", "blot", "E", "Knock-down check + phenotype", "double", needs="two reagents (siRNAs or guides) and a "
       "phenotype readout recorded in the same samples"),
    # IF and IHC imaging (Layouts-Imaging)
    _L("img_a", "imaging", "A", "Channel grid + quantification", "double", [[S("channels", 0.6), S("quant", 0.4)]],
       "Multiplex IF: each marker alone, then the merge, per condition; the value per sample beside it."),
    _L("img_b", "imaging", "B", "Overview + inset + SuperPlot", "double", needs="an overview with a marked inset "
       "(not built yet); the SuperPlot itself is a “Show data as” form"),
    _L("img_c", "imaging", "C", "Object counting with outlines", "double",
       [[S("objects", 0.5), S("density", 0.25), S("area", 0.25)]],
       "Cell or nucleus counts per area, where readers need to trust the segmentation."),
    _L("img_d", "imaging", "D", "Cortical layer profile", "double", needs="layer or depth bands recorded on the images"),
    _L("img_e", "imaging", "E", "3D stack: projection + orthogonal views", "double", needs="a 3D stack analysis "
       "(objects per stack)"),
    _L("img_f", "imaging", "F", "IHC scoring", "double", needs="scored cores or sections (H-score or score categories)"),
]
BY_ID = {x["id"]: x for x in LAYOUTS}

MISSING = {
    "mfi": "no MFI stored: add a median fluorescence (MFI) metric for the population",
    "counts": "no absolute counts: add counting beads or a volume",
    "time": "no time points recorded: add a time column (e.g. 0, 6, 24 h) in Labeling",
    "time_point": "no time points recorded: add a time column in Labeling",
    "area": "no object area per sample stored: add an object-size summary step",
    "paired": "no pairing: record a subject column (the same mouse or donor in each group) and a paired test",
    "superplot": "no nested data: a SuperPlot needs per-cell values within replicates (an imaging analysis)",
    "analytes": "only one analyte stored: a multi-analyte panel needs two or more",
    "groups_row": "only one measure stored: small multiples need two or more with the same groups",
    "strategy": "no gating tree to draw (the FCS files or the reported population are missing)",
    "representatives": "no groups recorded: representatives need a group column in Labeling",
    "histogram": "no threshold gate on the reported population to draw a histogram of",
    "composition": "no sibling populations with a stored % of the same parent",
    "summary": "no per-sample flow value by group",
    "group": "no per-sample value by group",
    "elisa_curve": "no stored standard curve", "elisa_samples": "no sample concentrations stored",
    "dose_table": "no stored dose-response fits", "dose": "no stored dose-response fits",
    "forest": "fewer than two compounds with a stored IC50 and 95% CI",
    "fc_one": "no qPCR fold change stored", "genes": "fewer than two targets with a stored fold change by group",
    "blot_strip": "no quantified blot with lanes and bands", "tp_strip": "no total-protein normalisation stored",
    "blot_quant": "no normalized band values stored", "channels": "no raw multichannel images found next to the "
    "analysis", "quant": "no per-sample image value", "objects": "no stored segmentation overlay",
    "density": "no per-sample nuclei density stored", "umap": "no stored UMAP", "dotplot": "no stored marker table",
    "composition_sc": "no stored cell-type proportions",
}


# ------------------------------------------------------------------ which panels fill which roles
def _results(meta):
    return [p for p in meta["panels"] if p.get("kind") == "results" and not p.get("optional")
            and (p.get("meta") or {}).get("kind") == "results"]


def candidates(meta):
    """{role: [panel ids]} from this analysis's drawn panels."""
    ps = meta["panels"]
    ids = [p["id"] for p in ps]
    res = _results(meta)
    grouped = [p for p in res if (p.get("meta") or {}).get("grouped")]
    out = {r: [] for r in ROLE_LABELS}

    def pick(pred):
        return [p["id"] for p in ps if pred(p)]
    flow_res = [p["id"] for p in grouped if p["id"].startswith("flow_")]
    out["summary"] = [i for i in flow_res if "mfi" not in i]
    out["mfi"] = [i for i in flow_res if "mfi" in i]
    out["counts"] = [p["id"] for p in grouped if p["id"].startswith("flow_") and re.search(r"count|per_ul|cells_ul",
                                                                                           p["id"])]
    out["group"] = [p["id"] for p in grouped if not p["id"].startswith(("wb_", "ihc_nuclei"))] or \
        [p["id"] for p in res if not p["id"].startswith("wb_")]
    out["groups_row"] = [p["id"] for p in grouped if not p["id"].startswith(("wb_",))]
    out["paired"] = [p["id"] for p in grouped if (p.get("meta") or {}).get("paired")]
    out["superplot"] = [p["id"] for p in grouped if (p.get("meta") or {}).get("nested")]
    out["strategy"] = pick(lambda p: p["id"] == "flow_strategy")
    out["representatives"] = pick(lambda p: p["id"] == "flow_representatives")
    out["histogram"] = pick(lambda p: p["id"] == "flow_histogram")
    out["composition"] = pick(lambda p: p["id"].startswith("flow_composition_"))
    out["elisa_curve"] = pick(lambda p: p["id"].startswith(("elisa_curve_", "plate_std_")))
    out["elisa_samples"] = [p["id"] for p in res if p["id"].startswith("elisa_") and not p["id"].startswith(
        "elisa_curve_")] or pick(lambda p: p["id"].startswith("plate_protein_"))
    out["analytes"] = out["elisa_samples"] if len(out["elisa_samples"]) >= 2 else []
    out["dose_table"] = pick(lambda p: p["id"].startswith("plate_drt_"))
    out["dose"] = pick(lambda p: p["id"].startswith("plate_dr_"))
    out["forest"] = pick(lambda p: p["id"].startswith("plate_forest_"))
    out["fc_one"] = [p["id"] for p in res if p["id"].startswith("qpcr_") and (p.get("meta") or {}).get("is_fc")]
    out["genes"] = pick(lambda p: p["id"] == "qpcr_genes")
    out["blot_strip"] = pick(lambda p: p["id"].startswith("wb_strip_"))
    out["tp_strip"] = pick(lambda p: p["id"].startswith("wb_strip_") and p.get("total_protein"))
    out["blot_quant"] = [p["id"] for p in res if p["id"].startswith("wb_")]
    out["channels"] = pick(lambda p: p["id"] == "ihc_channels")
    out["quant"] = [p["id"] for p in res if p["id"].startswith("ihc_") and p["id"] != "ihc_nuclei_density"]
    out["objects"] = pick(lambda p: p["id"] == "ihc_objects")
    out["density"] = pick(lambda p: p["id"] == "ihc_nuclei_density")
    out["umap"] = pick(lambda p: p["id"] == "scrna_umap")
    out["dotplot"] = pick(lambda p: p["id"] == "scrna_dotplot")
    out["composition_sc"] = pick(lambda p: p["id"] == "scrna_composition")
    for k in out:
        out[k] = [i for i in out[k] if i in ids]
    return out


def boards_of(meta):
    """The boards that apply to this analysis, from its panels."""
    ids = [p["id"] for p in meta["panels"]]
    b = []
    if _results(meta) and any((p.get("meta") or {}).get("grouped") for p in _results(meta)):
        b.append("groups")
    if any(i.startswith("flow_") for i in ids):
        b.append("flow")
    if any(i.startswith("scrna_") for i in ids):
        b.append("scrna")
    if any(i.startswith(("elisa_", "plate_")) for i in ids):
        b.append("plate")
    if any(i.startswith("qpcr_") for i in ids):
        b.append("qpcr")
    if any(i.startswith("wb_") for i in ids):
        b.append("blot")
    if any(i.startswith("ihc_") for i in ids):
        b.append("imaging")
    return b


def resolve(layout, cands):
    """[[{slot, panel | None, missing}]] for each row of a template (many-slots expand into every candidate)."""
    used, rows = set(), []
    for row in layout["rows"]:
        out = []
        for s in row:
            pool = [i for i in cands.get(s["role"], []) if i not in used]
            if s["many"]:
                if len(pool) >= (2 if s["role"] in ("groups_row", "analytes") else 1):
                    for i in pool[:5]:
                        out.append({"slot": {**s, "w": 1.0 / min(len(pool), 5)}, "panel": i, "missing": None})
                        used.add(i)
                else:
                    out.append({"slot": s, "panel": None, "missing": MISSING.get(s["role"], "not stored")})
                continue
            if pool:
                out.append({"slot": s, "panel": pool[0], "missing": None})
                used.add(pool[0])
            elif s.get("optional"):
                continue
            else:
                out.append({"slot": s, "panel": None, "missing": MISSING.get(s["role"], "not stored")})
        rows.append(out)
    return rows


def gallery(meta):
    """The templates of this analysis's boards with how well each fits: 'fits', 'partial' (some slots missing),
    'empty' (nothing to fill it with) or 'listed' (not built: what it needs)."""
    cands = candidates(meta)
    boards = boards_of(meta)
    out = []
    for L in LAYOUTS:
        if L["board"] not in boards:
            continue
        item = {k: L[k] for k in ("id", "board", "letter", "name", "width", "use", "built", "needs")}
        item["board_name"] = BOARDS[L["board"]]
        item["rows"] = [[{"role": s["role"], "w": s["w"], "label": s["label"], "many": s["many"]} for s in r]
                        for r in L["rows"]]
        if not L["built"]:
            item["fit"], item["missing"] = "listed", [L["needs"]]
        else:
            got = resolve(L, cands)
            filled = [c for r in got for c in r if c["panel"]]
            miss = list(dict.fromkeys(c["missing"] for r in got for c in r if not c["panel"]))
            item["fit"] = "fits" if not miss else ("partial" if filled else "empty")
            item["missing"] = miss
            item["panels"] = [c["panel"] for c in filled]
        out.append(item)
    order = {"fits": 0, "partial": 1, "empty": 2, "listed": 3}
    return sorted(out, key=lambda x: (boards.index(x["board"]), order[x["fit"]], x["letter"]))


def apply(meta, layout_id, edits, preset_key=None):
    """The edit set that puts this analysis's panels in a layout (rows of slots at the preset's width). Panels not
    in the layout are hidden; layout-only panels are shown; missing slots are kept as notes for the page."""
    L = BY_ID.get(layout_id)
    if L is None:
        raise ValueError(f"no layout {layout_id!r}")
    if not L["built"]:
        raise ValueError(f"{L['name']} is not built yet: it needs {L['needs']}")
    pre = FS.preset(preset_key)
    W = FS.column_width(pre, L["width"])
    rows = resolve(L, candidates(meta))
    if not any(c["panel"] for r in rows for c in r):
        raise ValueError(f"nothing in this analysis fills {L['name']}: " + "; ".join(
            c["missing"] for r in rows for c in r if c["missing"]))
    panels, missing = [], []
    for k, row in enumerate(rows):
        n = len(row)
        avail = W - FE.GAP_MM * (n - 1)
        x = 0.0
        for c in row:
            w = max(FE.MIN_PANEL_MM, round(avail * float(c["slot"]["w"]) / sum(float(cc["slot"]["w"]) for cc in row), 2))
            w = min(w, round(W - x, 2))
            if w < FE.MIN_PANEL_MM - 1e-6:
                break
            if c["panel"]:
                panels.append({"id": c["panel"], "x_mm": round(x, 2), "y_mm": 0.0, "w_mm": w, "row": k})
            else:
                missing.append({"row": k, "x_mm": round(x, 2), "w_mm": w, "role": c["slot"]["role"],
                                "label": c["slot"]["label"], "text": c["missing"]})
            x += w + FE.GAP_MM
    placed = [p["id"] for p in panels]
    ed = FE.normalize(edits)
    optional = {p["id"] for p in meta["panels"] if p.get("optional")}
    ed["layout"] = {"journal": L["width"], "panels": panels, "missing": missing, "template": L["id"]}
    ed["hidden"] = sorted({p["id"] for p in meta["panels"] if p["id"] not in placed and p["id"] not in optional})
    ed["shown_extra"] = sorted(set(placed) & optional)
    ed["layout_template"] = L["id"]
    show_as = dict(ed.get("show_as") or {})
    det = dict(ed.get("details") or {})
    for row in rows:
        for c in row:
            if c["panel"] and c["slot"].get("form"):
                show_as[c["panel"]] = c["slot"]["form"]
            if c["panel"] and L.get("details"):
                det[c["panel"]] = {**(det.get(c["panel"]) or {}), **L["details"]}
    ed["show_as"], ed["details"] = show_as, det
    if preset_key:
        ed["preset"] = preset_key
    return ed


# ------------------------------------------------------------------ a layout read off an example figure (figgrid.py)
def clean_grid(grid):
    """The rows and relative widths of a detected panel grid, checked: [[share, ...], ...] (1-8 rows of 1-8)."""
    rows = (grid or {}).get("widths")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 8:
        raise ValueError("a layout is 1 to 8 rows of panels")
    out = []
    for r in rows:
        if not isinstance(r, list) or not 1 <= len(r) <= 8:
            raise ValueError("a row holds 1 to 8 panels")
        try:
            ws = [float(x) for x in r]
        except (TypeError, ValueError):
            raise ValueError("panel widths are numbers") from None
        if any(not w > 0 for w in ws):
            raise ValueError("panel widths are positive")
        out.append([w / sum(ws) for w in ws])
    return out


def _row_widths(shares, W):
    """Panel widths (mm) for a row of relative shares on a W mm page: gaps between, none under the 35 mm minimum
    (a narrow panel takes the minimum, the others share the rest)."""
    n = len(shares)
    avail = W - FE.GAP_MM * (n - 1)
    if n * FE.MIN_PANEL_MM > avail + 1e-6:
        return None
    ws = [avail * s for s in shares]
    for _ in range(n):
        small = [i for i, w in enumerate(ws) if w < FE.MIN_PANEL_MM - 1e-6]
        if not small:
            break
        rest = [i for i in range(n) if i not in small]
        left = avail - FE.MIN_PANEL_MM * len(small)
        tot = sum(shares[i] for i in rest) or 1.0
        ws = [FE.MIN_PANEL_MM if i in small else left * shares[i] / tot for i in range(n)]
    return [round(w, 2) for w in ws]


def from_grid(meta, grid, edits, preset_key=None):
    """The layout of an example figure for this analysis: (edits, preview). A template of this analysis's boards
    with the same rows of panels is used when one exists; otherwise a custom page with the example's rows and
    relative widths, filled with this analysis's panels in order (the panels on the page, then its layout panels:
    gating strategy, representatives ...); slots left over stay as notes on the page (never exported), panels left
    over are hidden and named. Nothing of the example's content is used."""
    rows = clean_grid(grid)
    counts = [len(r) for r in rows]
    titles = {p["id"]: p.get("title") or p["id"] for p in meta["panels"]}
    cands = candidates(meta)
    for item in gallery(meta):                       # a template that has the same rows
        if item["fit"] not in ("fits", "partial"):
            continue
        L = BY_ID[item["id"]]
        if [len(r) for r in resolve(L, cands)] == counts:
            ed = apply(meta, L["id"], edits, preset_key)
            return ed, _preview(ed, titles, f"{L['board'].capitalize()} {L['letter']}: {L['name']}", counts, [
                f"the closest layout of this analysis: {BOARDS[L['board']]} {L['letter']}, {L['name']} (same rows)"])
    pre = FS.preset(preset_key or (edits or {}).get("preset") or meta.get("preset"))
    W = FS.column_width(pre, "double")
    shown = [i for i in meta.get("shown") or [] if i in titles]
    extra = [p["id"] for p in meta["panels"] if p.get("optional") and p["id"] not in shown]
    order = shown + extra
    notes, panels, missing = [], [], []
    k = 0
    placed_rows = []
    for r, shares in enumerate(rows):
        ws = _row_widths(shares, W)
        if ws is None:                               # too many panels for the page: as many as fit, equal
            n = max(1, int((W + FE.GAP_MM) // (FE.MIN_PANEL_MM + FE.GAP_MM)))
            ws = _row_widths([1.0 / n] * n, W)
            notes.append(f"row {r + 1} keeps {n} panels: more would be narrower than {FE.MIN_PANEL_MM:g} mm")
        x, row = 0.0, []
        for w in ws:
            letter = chr(65 + len([s for rr in placed_rows for s in rr]) + len(row))
            if k < len(order):
                row.append({"id": order[k], "x_mm": round(x, 2), "y_mm": 0.0, "w_mm": w, "row": r})
                k += 1
            else:
                row.append({"missing": True, "row": r, "x_mm": round(x, 2), "w_mm": w, "role": "example",
                            "label": f"panel {letter}", "text": f"nothing left to place in the example's panel {letter}"})
            x += w + FE.GAP_MM
        placed_rows.append(row)
    while placed_rows and all(s.get("missing") for s in placed_rows[-1]):
        placed_rows.pop()                            # a row nothing fills is left out
        notes.append(f"the example's row {len(placed_rows) + 1} is left out: this analysis has no more panels")
    for row in placed_rows:
        for s in row:
            (missing if s.get("missing") else panels).append({k_: v for k_, v in s.items() if k_ != "missing"})
    if k < len(order):
        notes.append(f"{len(order) - k} panel{'s' if len(order) - k > 1 else ''} not placed (the example has "
                     f"{sum(counts)}): " + ", ".join(titles[i] for i in order[k:k + 4]) + ("…" if len(order) - k > 4 else ""))
    if any(w < FE.MIN_PANEL_MM + 0.01 for r in rows for w in (_row_widths(r, W) or [])):
        notes.append(f"panels narrower than {FE.MIN_PANEL_MM:g} mm are kept at {FE.MIN_PANEL_MM:g} mm (their text "
                     "must stay readable)")
    placed = [p["id"] for p in panels]
    optional = {p["id"] for p in meta["panels"] if p.get("optional")}
    ed = FE.normalize(edits)
    ed["layout"] = {"journal": "double", "panels": panels, "missing": missing, "template": "from_example"}
    ed["hidden"] = sorted({p["id"] for p in meta["panels"] if p["id"] not in placed and p["id"] not in optional})
    ed["shown_extra"] = sorted(set(placed) & optional)
    ed["layout_template"] = "from_example"
    if preset_key:
        ed["preset"] = preset_key
    return ed, _preview(ed, titles, None, counts, notes)


def _preview(ed, titles, template, counts, notes):
    """What the confirmation shows before a layout is applied: each row's slots with their panel or note."""
    L = ed["layout"]
    rows = {}
    for p in L["panels"]:
        rows.setdefault(p.get("row", 0), []).append({"id": p["id"], "title": titles.get(p["id"], p["id"]),
                                                     "x_mm": p["x_mm"], "w_mm": p["w_mm"]})
    for m in L.get("missing") or []:
        rows.setdefault(m.get("row", 0), []).append({"missing": m["text"], "label": m.get("label"), "x_mm": m["x_mm"],
                                                     "w_mm": m["w_mm"]})
    out = [sorted(rows[r], key=lambda s: s["x_mm"]) for r in sorted(rows)]
    k = 0
    for row in out:
        for s in row:
            s["letter"] = chr(65 + k) if k < 26 else str(k + 1)
            k += 1
    return {"rows": out, "template": template, "journal": L["journal"], "counts": counts,
            "text": f"{len(counts)} row{'s' if len(counts) != 1 else ''} ({' · '.join(map(str, counts))} panels)",
            "notes": notes[:6]}
