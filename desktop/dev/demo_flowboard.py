"""A flow analysis for the working board demo (desktop/dev/demo_server.py): eight mice (four WT, four Ifng KO) with a
seven-parameter panel and six gates, the way the approved board mockup shows it: lymphocytes on FSC-A/SSC-A, single
cells on FSC-A/FSC-H, live (Zombie NIR negative), CD3+ T cells, then CD4+ and CD8+, with the KO vs WT test.

Synthetic events (no real data): debris, doublets, dead cells, myeloid cells and lymphocytes; KO mice have more T cells
among live cells; one KO mouse (m6) has a dimmer CD3 peak, so its CD3 cut sits in a denser region. Every number the
demo shows comes from the tools, as in a real run.

    make_data(folder) writes m1.fcs .. m8.fcs and experiment.md
    steps() -> the scripted analysis (the stand-in for the model)
"""

import json

import flowio
import numpy as np

KEY = "eight mice, board demo"          # the script is chosen by this phrase in the experiment sheet
TITLE = "Ifng KO lymph node T cells"
CHANNELS = ["FSC-A", "FSC-H", "SSC-A", "FITC-A", "PE-A", "APC-A", "APC-Cy7-A"]
STAINS = ["", "", "", "CD3 FITC", "CD4 PE", "CD8 APC", "Zombie NIR"]
PANEL = {"FITC-A": "CD3 FITC", "PE-A": "CD4 PE", "APC-A": "CD8 APC", "APC-Cy7-A": "Zombie NIR"}
MICE = {"m1": ("WT", 0.54), "m2": ("WT", 0.51), "m3": ("WT", 0.56), "m4": ("WT", 0.53),
        "m5": ("KO", 0.62), "m6": ("KO", 0.60), "m7": ("KO", 0.64), "m8": ("KO", 0.61)}
LYMPH = [[38000, 9000], [86000, 9000], [92000, 50000], [42000, 52000]]
SINGLETS = [[20000, 15000], [125000, 95000], [125000, 128000], [20000, 21000]]

SHEET = f"""# {TITLE} ({KEY})

Lymph nodes from 8 mice, one FCS file each: m1 to m4 wild type, m5 to m8 Ifng knockout. Panel: FITC-A CD3,
PE-A CD4, APC-A CD8, APC-Cy7-A Zombie NIR (dead cells). FSC-A, FSC-H and SSC-A are scatter.

Gate lymphocytes, single cells, live cells, then CD3+ T cells and CD4+ / CD8+ T cells. Report the percentage of
live cells that are T cells, and of T cells that are CD4+, per mouse in `summary.csv` (columns
`subject,pct_t_of_live,pct_cd4_of_t`), and compare KO with WT.
"""


def _mouse(rng, frac_t, dim_cd3=False, n=6000):
    k_debris, k_cells = int(n * 0.10), n - int(n * 0.10)
    k_doub = int(k_cells * 0.05)
    k_sing = k_cells - k_doub
    k_dead = int(k_sing * 0.09)
    k_live = k_sing - k_dead
    k_lym = int(k_live * 0.72)
    k_mye = k_live - k_lym
    k_t = int(k_lym * frac_t)
    k_cd4, k_cd8 = int(k_t * 0.63), int(k_t * 0.31)
    k_dn = k_t - k_cd4 - k_cd8
    k_nt = k_lym - k_t
    fl_neg = lambda m: rng.normal(30, 160, m)                                      # noqa: E731 - compensated negatives
    rows = []

    def add(m, fsc, ssc, ratio, cd3, cd4, cd8, zombie):
        fa = np.clip(rng.normal(*fsc, m), 1000, 262000)
        rows.append(np.column_stack([fa, np.clip(fa * rng.normal(*ratio, m), 500, 262000), np.clip(rng.normal(*ssc, m), 500, 262000),
                                     cd3, cd4, cd8, zombie]))
    cd3_pos = (lambda m: rng.normal(2300, 900, m)) if dim_cd3 else (lambda m: rng.normal(4800, 1500, m))
    live = lambda m: rng.normal(120, 220, m)                                       # noqa: E731
    lym = ((62000, 8000), (28000, 6000), (0.88, 0.035))
    add(k_cd4, *lym, cd3_pos(k_cd4), rng.normal(6500, 2000, k_cd4), fl_neg(k_cd4), live(k_cd4))
    add(k_cd8, *lym, cd3_pos(k_cd8), fl_neg(k_cd8), rng.normal(5200, 1600, k_cd8), live(k_cd8))
    add(k_dn, *lym, cd3_pos(k_dn), fl_neg(k_dn), fl_neg(k_dn), live(k_dn))
    add(k_nt, *lym, fl_neg(k_nt), fl_neg(k_nt), fl_neg(k_nt), live(k_nt))
    add(k_mye, (112000, 14000), (92000, 17000), (0.88, 0.035), fl_neg(k_mye), rng.normal(700, 300, k_mye), fl_neg(k_mye), live(k_mye))
    add(k_dead, (52000, 12000), (36000, 9000), (0.88, 0.04), rng.normal(900, 1500, k_dead), rng.normal(400, 800, k_dead),
        rng.normal(300, 700, k_dead), rng.normal(9000, 2600, k_dead))
    add(k_doub, (80000, 9000), (34000, 7000), (0.55, 0.05), rng.normal(2500, 2500, k_doub), rng.normal(3000, 3000, k_doub),
        fl_neg(k_doub), live(k_doub))
    d = np.column_stack([np.clip(rng.normal(14000, 6000, k_debris), 500, None), np.clip(rng.normal(12000, 5000, k_debris), 400, None),
                         np.clip(rng.normal(9000, 5000, k_debris), 300, None), fl_neg(k_debris), fl_neg(k_debris),
                         fl_neg(k_debris), rng.normal(600, 900, k_debris)])
    rows.append(d)
    x = np.vstack(rows)
    return x[rng.permutation(len(x))]


def make_data(folder, seed=31):
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    for name, (_, ft) in MICE.items():
        x = _mouse(rng, ft, dim_cd3=name == "m6")
        with open(folder / f"{name}.fcs", "wb") as fh:
            flowio.create_fcs(fh, x.astype(np.float32).flatten().tolist(), channel_names=CHANNELS,
                              opt_channel_names=STAINS, metadata_dict={"$CYT": "synthetic"})
    (folder / "experiment.md").write_text(SHEET)


def steps():
    conds = {m: {"genotype": g, "subject": m} for m, (g, _) in MICE.items()}
    report = ("## Gating\n\nLymphocytes were gated on FSC-A/SSC-A, single cells on FSC-A/FSC-H, live cells as Zombie "
              "NIR negative, then CD3+ T cells and CD4+ / CD8+ T cells (asinh scale, cofactor 150).\n\n## Results\n\n"
              "| Mouse | T cells (% of live) | CD4+ (% of T) |\n| --- | --- | --- |\n"
              + "".join(f"| {m} ({g}) | [[flow/metric/pct_t_of_live/{m}]] | [[flow/metric/pct_cd4_of_t/{m}]] |\n"
                        for m, (g, _) in MICE.items())
              + "\nT cells as a share of live cells: KO vs WT, [[stats/pct_t_of_live/test]], p = "
              "[[stats/pct_t_of_live/p]]. CD4+ share of T cells: p = [[stats/pct_cd4_of_t/p]].\n")
    tf = [("flow_set_transform", {"channel": ch, "kind": "asinh", "cofactor": 150}) for ch in PANEL]
    return [
        [("read_file", {"name": "experiment.md"})],
        "Loading the eight files and the panel; fluorescence on an asinh scale, then gating from scatter inwards.",
        [("flow_load", {}), ("flow_declare_panel", {"panel": PANEL})],
        tf,
        [("record_conditions", {"conditions": conds})],
        [("flow_scatter_summary", {"x": "FSC-A", "y": "SSC-A"})],
        [("flow_gate_2d", {"name": "Lymphocytes", "parent": "root", "x": "FSC-A", "y": "SSC-A", "polygon": LYMPH})],
        [("flow_gate_2d", {"name": "Singlets", "parent": "Lymphocytes", "x": "FSC-A", "y": "FSC-H", "polygon": SINGLETS})],
        [("flow_channel_summary", {"channel": "Zombie", "parent": "Singlets"})],
        [("flow_gate", {"name": "Live", "parent": "Singlets", "rules": [{"channel": "Zombie", "op": "<", "threshold": "auto"}]})],
        [("flow_channel_summary", {"channel": "CD3", "parent": "Live"})],
        [("flow_gate", {"name": "CD3+", "parent": "Live", "rules": [{"channel": "CD3", "op": ">", "threshold": "auto"}]})],
        [("flow_gate", {"name": "CD4+", "parent": "CD3+", "rules": [{"channel": "CD4", "op": ">", "threshold": 2.6},
                                                                     {"channel": "CD8", "op": "<", "threshold": 2.6}]}),
         ("flow_gate", {"name": "CD8+", "parent": "CD3+", "rules": [{"channel": "CD8", "op": ">", "threshold": 2.6},
                                                                     {"channel": "CD4", "op": "<", "threshold": 2.6}]})],
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "CD3+", "denominator": "Live"}),
         ("flow_metric", {"name": "pct_cd4_of_t", "numerator": "CD4+", "denominator": "CD3+"})],
        [("compare_groups", {"name": "pct_t_of_live", "value_id": "flow/metric/pct_t_of_live/{sample}",
                             "group_field": "genotype", "design": "two_group", "order": ["WT", "KO"]}),
         ("compare_groups", {"name": "pct_cd4_of_t", "value_id": "flow/metric/pct_cd4_of_t/{sample}",
                             "group_field": "genotype", "design": "two_group", "order": ["WT", "KO"]})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live",
                                                                       "pct_cd4_of_t": "pct_cd4_of_t"}})],
        [("verify", {})],
        lambda m: [("acknowledge", {"key": f["key"], "handling": "noted in the report"})
                   for f in json.loads(m[-1]["content"]).get("open_findings", [])] or [("flow_tree", {})],
        [("finish", {"report": report})],
    ]
