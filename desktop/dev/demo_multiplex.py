"""The multiplex immunoassay demo (scripted, no model): a finished Luminex analysis whose review card opens with
"Adjust", and a second plate for the start-sheet walkthrough (desktop/dev/multiplex_walkthrough.py), which runs as an
interactive analysis with the two checkpoints and stops at the standard-curve review.

    seed(home, data) -> {title: (run id, finished)}      writes the finished analysis and the walkthrough's folder
    scripts() -> {sheet key: steps}                       the DemoClient scripts (keys come first: the sheets name IL-6)
"""

import json
import re

from benchanalyst.synth_multiplex import ANALYTES, make_plate

TITLE = "Cytokine multiplex, plate 1"
NEW_FOLDER = "multiplex-plate2"          # demo-data/<this>: the walkthrough uploads these files
GROUPS = {f"S{i:02d}": ("control" if i <= 12 else "LPS") for i in range(1, 25)}


def _ack(messages):
    res = messages[-1]["content"]
    try:
        keys = [f["key"] for f in json.loads(res).get("open_findings", [])]
    except (json.JSONDecodeError, AttributeError):
        keys = list(dict.fromkeys(re.findall(r'"severity": "(?:warn|block)".*?"key": "([^"]+)"', res)))
    return [("acknowledge", {"items": [{"key": k, "handling": "named in the report with the analyte"} for k in keys]})] \
        if keys else [("list_artifacts", {"prefix": "mplex/IL-6/"})]


def _ack_rest(messages):
    try:
        rest = json.loads(messages[-1]["content"]).get("remaining") or []
    except (json.JSONDecodeError, AttributeError):
        rest = []
    return [("acknowledge", {"items": [{"key": f["key"], "handling": "reported"} for f in rest]})] if rest \
        else [("list_artifacts", {"prefix": "mplex/TNF-a/"})]


def _report(plate):
    p = f"mplex/{plate}"
    return (f"LPS raised IL-6 in serum ([[stats/mplex_IL-6/test]], p = [[stats/mplex_IL-6/p]]): S13 read "
            f"[[mplex/IL-6/S13/conc]] pg/mL against [[mplex/IL-6/S01/conc]] pg/mL in S01.\n\n"
            f"## Standard curves\n\nEach analyte was fitted with the model its rule chose (IL-6: "
            f"[[{p}/IL-6/fit/model]], quantifiable range [[{p}/IL-6/lloq]]-[[{p}/IL-6/uloq]] pg/mL in the well).\n\n"
            "## Data quality\n\n"
            "- IFN-g: the standards do not rise in order (swapped or mislabelled); IFN-g is not quantified.\n"
            "- IL-1b: hook effect at the top standard, which was left out of the fit.\n"
            "- IL-8: high blank; the curve's own bottom is used, samples near the blank are not interpreted.\n"
            "- IL-10: low bead count in its region in most wells.\n"
            "- TNF-a: one well (G4, S07) below the bead count threshold; its replicate is kept.\n"
            "- IL-17A: most samples are below the LLOQ (S01: [[mplex/IL-17A/S01/status]]); not tested.\n")


def _finished_steps(plate):
    return [
        [("read_file", {"name": "experiment.md"})],
        [("multiplex_load", {"analytes": list(ANALYTES)})],
        [("multiplex_analyze", {})],
        [("record_conditions", {"conditions": {s: {"group": g} for s, g in GROUPS.items()}})],
        [("multiplex_compare_groups", {"group_field": "group", "design": "two_group", "order": ["control", "LPS"]})],
        [("multiplex_write_table", {"filename": "cytokines.csv", "what": "long",
                                    "columns": ["sample", "analyte", "conc", "status"]})],
        [("verify", {})], _ack, _ack_rest,
        [("finish", {"report": _report(plate)})]]


def _checkpoint_steps(plate):
    """The walkthrough's run: labels, plan, compute, the standard-curve review, outputs."""
    labels = {s: {"group": g, "replicate": "biological", "control": "none", "units": "pg/mL"} for s, g in GROUPS.items()}
    plan = [{"tool": "multiplex_analyze", "args": {"model": "auto"}, "title": "Standard curves",
             "param": "4PL, or 5PL when an F test favours it"},
            {"tool": "multiplex_compare_groups", "args": {"group_field": "group", "design": "two_group",
                                                          "order": ["control", "LPS"]},
             "title": "LPS vs control", "param": "one test per analyte"}]
    return [
        [("read_file", {"name": "experiment.md"})],
        "A Luminex xPONENT export with 8 analytes; loading it with the sheet's analyte names.",
        [("multiplex_load", {"analytes": list(ANALYTES)})],
        [("propose_labels", {"samples": labels, "note": "Groups from the sheet: S01-S12 control, S13-S24 LPS."})],
        [("propose_plan", {"steps": plan, "note": "IL-10's bead region looks under-loaded; check its curve."})],
        [("multiplex_analyze", {"model": "auto"})],
        [("review_multiplex", {"note": "IL-10 has few beads in every well and IFN-g's standards are out of order "
                                       "(refused). Untick an analyte you do not trust."})],
        [("multiplex_compare_groups", {"group_field": "group", "design": "two_group", "order": ["control", "LPS"]})],
        [("multiplex_write_table", {"filename": "cytokines.csv", "what": "long",
                                    "columns": ["sample", "analyte", "conc", "status"]})],
        [("verify", {})], _ack, _ack_rest,
        [("finish", {"report": _report(plate).replace("- IL-10: low bead count in its region in most wells.\n",
                                                      "- IL-10: low bead count in most wells; excluded at review.\n")})]]


def scripts():
    return {"Cytokine multiplex, LPS vs control serum (plate Plate1)": _finished_steps("Plate1_xponent"),
            "Cytokine multiplex, LPS vs control serum (plate Plate2)": _checkpoint_steps("Plate2_xponent")}


def seed(home, data):
    import demo_assays
    d1 = data / "multiplex-plate1"
    make_plate(d1, seed=1, fmt="xponent", plate="Plate1")
    out = {TITLE: demo_assays._finished(home, d1, TITLE, _finished_steps("Plate1_xponent"))}
    make_plate(data / NEW_FOLDER, seed=5, fmt="xponent", plate="Plate2")
    return {k: (v[0], bool(v[1].get("finished"))) for k, v in out.items()}
