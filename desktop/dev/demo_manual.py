"""Demo data and scripted AI turns for analyses built by hand (manual.py) and who decides (whodecides.py).

- "by hand demo": six spleens (w1-w3 wild type, k1-k3 knockout) for a flow analysis the scientist builds in the bench.
  When they let the AI continue, the scripted AI computes the T-cell percentage, records the groups and compares them
  (one turn is slow, so the scientist can take over mid-way), then writes the table and finishes.
- "decide demo": the same panel, analysed by the AI with the gates set to "I decide": it waits at the decide card.
"""

import json
import time
from pathlib import Path

import numpy as np

KEY = "by hand demo"
TITLE = "Spleen T cells, built by hand"
DECIDE_KEY = "decide demo"
DECIDE_TITLE = "Spleen T cells, gates decided by hand"

SHEET = """# Spleen T cells, Ifng KO vs WT ({key})

Spleens from 6 mice, one FCS file each: w1, w2, w3 wild type; k1, k2, k3 Ifng knockout. Panel: FL1-H CD3 FITC
(T cells), FL2-H CD19 PE (B cells), FL3-H PI (dead cells). One mouse per file: the mice are the replicates.

Report the percentage of live cells that are T cells for each sample in `summary.csv` with columns
`subject,pct_t_of_live`, and compare knockout with wild type.
"""

GROUPS = {"w1": "WT", "w2": "WT", "w3": "WT", "k1": "KO", "k2": "KO", "k3": "KO"}


def make_data(folder, key=KEY, seed=31):
    from conftest import synth_sample, write_fcs
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    fracs = {"w1": .32, "w2": .36, "w3": .30, "k1": .55, "k2": .60, "k3": .52}
    for name, ft in fracs.items():
        x, _ = synth_sample(rng, frac_t=ft)
        write_fcs(folder / f"{name}.fcs", x)
    (folder / "experiment.md").write_text(SHEET.format(key=key))
    return folder


def _ack(messages):
    res = json.loads(messages[-1]["content"])
    return [("acknowledge", {"key": f["key"], "handling": "noted in the report"})
            for f in res.get("open_findings", [])] or [("list_artifacts", {"prefix": "flow/metric"})]


def _slow(call, seconds):
    def step(messages):
        time.sleep(seconds)               # a slow turn: time for the scientist to take over
        return [call]
    return step


def continue_steps():
    """The AI's turns when it continues the scientist's analysis (load, panel, dead, live and T are theirs)."""
    conds = {s: {"group": g, "subject": s} for s, g in GROUPS.items()}
    return [
        "Your steps are kept. I will compute the T-cell percentage of live cells, record the groups and compare them.",
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})],
        _slow(("record_conditions", {"conditions": conds}), 6.0),
        [("compare_groups", {"name": "pct_t_of_live", "value_id": "flow/metric/pct_t_of_live/{sample}",
                             "group_field": "group", "design": "two_group"})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})],
        [("verify", {})], _ack,
        [("finish", {"report": "T cells: [[flow/metric/pct_t_of_live/w1]] of live cells in w1 and "
                               "[[flow/metric/pct_t_of_live/k1]] in k1."})],
    ]


def decide_steps():
    """An AI run whose gates the scientist decides: it waits at the first decide card."""
    return [
        [("read_file", {"name": "experiment.md"})],
        "Loading the six files and declaring the panel; then dead cells on PI.",
        [("flow_load", {}), ("flow_declare_panel", {"panel": {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}})],
        [("flow_channel_summary", {"channel": "PI"})],
        "Dead cells: one PI gate inside all events.",
        [("flow_gate", {"name": "dead", "parent": "root", "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]})],
        [("flow_combine", {"name": "live", "include": ["root"], "exclude": ["dead"]})],
        [("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": "auto"}]})],
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})],
        [("verify", {})], _ack,
        [("finish", {"report": "T cells: [[flow/metric/pct_t_of_live/w1]] of live cells in w1."})],
    ]


def scripts():
    return {KEY: continue_steps(), DECIDE_KEY: decide_steps()}


def seed(home, data, tc):
    """The data folders, and an AI run waiting at its decide card (gates set to I decide for that analysis)."""
    hand = make_data(Path(data) / "spleen-by-hand", KEY)
    dec = make_data(Path(data) / "spleen-decide", DECIDE_KEY, seed=37)
    tok = tc.post("/api/setup/stage", json={"paths": [str(dec)]}).json()["token"]
    rid = tc.post(f"/api/setup/{tok}/start", json={"title": DECIDE_TITLE, "decide": {"gates": "manual"},
                                                   "checkpoints": False}).json()["id"]
    for _ in range(300):
        if (tc.get(f"/api/runs/{rid}").json().get("review") or {}).get("kind") == "decide":
            break
        time.sleep(0.1)
    return {"by_hand_data": str(hand), "decide_run": rid}
