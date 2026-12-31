"""Where each lab setting (settings.SCHEMA) sits on the Settings page (redesign option 8A: grouped lists).

The page has six categories; each holds a few groups of rows, and rarely changed settings go under that category's
"Advanced". The app's own preferences (model provider, endpoint, figure defaults, theme, data folder) are rows the
interface adds itself; this module places the settings the analyses read, so every one of them stays reachable.

    layout() -> {"categories": [...], "rows": {key: {category, group, advanced, order}}}
"""

from . import settings as sett

CATEGORIES = (("model", "Model"), ("analysis", "Analysis"), ("figures", "Figures"), ("lab", "Lab"),
              ("privacy", "Privacy"), ("appearance", "Appearance"))

# (category, group, [keys shown], [keys under Advanced])
PLACES = (
    ("model", "Limits", [], ["agent.max_turns", "agent.temperature", "agent.custom_step_timeout_s"]),
    ("analysis", "While an analysis runs",
     ["agent.ask_questions", "flow.review_gates", "qpcr.review", "platereader.review", "wb.review", "ihc.review_cells",
      "scrna.review_labels", "agent.custom_steps", "multiplex.review"], []),
    ("analysis", "Flow cytometry", ["flow.compensate", "flow.transform_cofactor"], []),
    ("analysis", "qPCR", ["qpcr.method", "qpcr.reference_genes"],
     ["qpcr.rep_sd_max", "qpcr.melt_secondary_ratio", "qpcr.melt_tm_tolerance", "qpcr.genorm_v_cutoff",
      "qpcr.loq_cv_pct"]),
    ("analysis", "Plate reader", ["platereader.ic50_type", "platereader.dose_units", "platereader.curve_constraint"],
     ["platereader.reader_max", "platereader.outliers", "platereader.hill", "platereader.top", "platereader.bottom",
      "platereader.share", "platereader.protein_model", "platereader.curve_weighting", "platereader.loq_rule",
      "platereader.protein_units", "platereader.protein_dilution", "platereader.kinetic_scale",
      "platereader.kinetic_window"]),
    ("analysis", "ELISA", ["elisa.units", "elisa.dilution"], []),
    ("analysis", "Multiplex immunoassays", ["multiplex.min_beads", "multiplex.model"],
     ["multiplex.units", "multiplex.dilution"]),
    ("figures", "New figures", ["figures.journal", "figures.palette", "figures.show_as", "figures.error",
                                "figures.show_ns"], []),
    ("analysis", "Western blot", ["wb.background", "wb.imaging"],
     ["wb.n_lanes", "wb.lane_width_frac", "wb.border_px", "wb.border_segments", "wb.rolling_ball_radius_px",
      "wb.max_saturated_pct"]),
    ("analysis", "DNA gels", ["gel.tolerance_pct", "gel.review"], ["gel.primer_dimer_max_bp"]),
    ("analysis", "Images", ["ihc.pixel_size_um", "ihc.channel_names", "ihc.segment_method"],
     ["ihc.nucleus_diameter_um", "ihc.positive_threshold", "ihc.marker_threshold", "ihc.bit_depth", "ihc.cell_ring_um",
      "ihc.fl_background", "ihc.flatfield", "ihc.translocation_background", "ihc.coloc_background",
      "ihc.coloc_threshold", "ihc.coloc_per_cell"]),
    ("analysis", "Single-cell RNA-seq", ["scrna.max_pct_mito", "scrna.min_genes", "scrna.resolution"],
     ["scrna.max_genes", "scrna.remove_doublets", "scrna.n_hvg", "scrna.n_pcs", "scrna.n_neighbors",
      "scrna.batch_key", "scrna.clustering"]),
    # bulk RNA-seq and proteomics
    ("analysis", "Bulk RNA-seq", ["bulkrna.review", "bulkrna.de_method"], ["bulkrna.normalization"]),
    ("analysis", "Proteomics", ["proteomics.review", "proteomics.imputation", "proteomics.single_peptide"],
     ["proteomics.normalization", "proteomics.min_valid"]),
    # --- calcium imaging ---
    ("analysis", "Calcium imaging", ["calcium.frame_rate_hz", "calcium.cell_diameter_um", "calcium.review"],
     ["calcium.neuropil_r", "calcium.baseline_window_s", "calcium.baseline_percentile", "calcium.event_threshold_mad"]),
)
PLACES += (("analysis", "Survival and tumour growth",                  # survival / tumour growth
            ["survival.review", "survival.volume_formula", "survival.weight_loss_limit_pct"], []),)
# the lab's cluster (compute.py): on/off and where the jobs go are shown; their size under Advanced
PLACES += (("analysis", "Cluster (Slurm)", ["compute.slurm", "compute.partition", "compute.account"],
            ["compute.time_limit", "compute.memory", "compute.cpus", "compute.gpus", "compute.scrna_min_cells"]),)


def layout():
    rows, order = {}, 0
    for cat, group, shown, advanced in PLACES:
        for keys, adv in ((shown, False), (advanced, True)):
            for k in keys:
                if k in rows:
                    raise ValueError(f"setting {k} is placed twice")
                if k not in sett.BY_KEY:
                    raise ValueError(f"unknown setting {k}")
                rows[k] = {"category": cat, "group": group, "advanced": adv, "order": order}
                order += 1
    missing = [s.key for s in sett.SCHEMA if s.key not in rows]
    if missing:                                     # a new setting nobody placed yet: under Analysis, Advanced
        for k in missing:
            rows[k] = {"category": "analysis", "group": "Other", "advanced": True, "order": order}
            order += 1
    return {"categories": [{"key": k, "label": lab} for k, lab in CATEGORIES], "rows": rows,
            "groups": [{"category": c, "group": g} for c, g, _, _ in PLACES]}
