"""Calcium-imaging demo analyses (scripted, no model), with movies generated on the fly by benchanalyst.synth_calcium
(nothing is committed as data): a finished analysis of six movies (three wild-type and three knockout cultures,
stimulus-evoked responses; its review card opens with "Adjust"), and an interactive analysis of one movie with planted
problems (drift with a jump, a saturated cell, an active vessel that is not a cell) that waits at the ROI review card.

    make_data(folder, review=False) -> folder
    steps(review=False) -> the scripted model turns (tests/conftest.py ScriptedClient format)
"""

import json
import re

from benchanalyst.synth_calcium import make_movie, write_movie

KEY = "Spontaneous and evoked calcium activity"          # the finished analysis (sheet title)
KEY_REVIEW = "calcium review demo"                         # the run that waits at review_calcium
TITLE, TITLE_REVIEW = "GCaMP6s cultures, KO vs WT", "GCaMP6s movie, waiting for ROI review"
STIM = [5.0, 12.0, 19.0, 26.0, 33.0]
SAMPLES = ("wt1", "wt2", "wt3", "ko1", "ko2", "ko3")

SHEET = """# {title}

Two-photon GCaMP6s movies of cortical cultures, one field of view per culture: {movies}. 10 Hz, pixel size 1.0 µm,
somata about 10 µm across. wt1, wt2, wt3 wild type; ko1, ko2, ko3 knockout. A visual stimulus at 5, 12, 19, 26 and 33 s.

Report per culture the event rate, the % of active cells and the % of stimulus responders in `summary.csv` with columns
`sample,event_rate_per_min,active_pct,responders_pct`.
"""


def make_data(folder, review=False):
    if review:
        mv, _ = make_movie(shape=(600, 112, 112), fps=10, n_cells=16, seed=3, drift_px=2.5, jump=(300, (4, -3)),
                           saturate_cell=True, vessel=True, stim_times_s=STIM)
        write_movie(folder, "wt1_fov1", mv, 10.0, 1.0)
        (folder / "experiment.md").write_text(SHEET.format(title=f"{KEY_REVIEW}: one culture", movies="wt1_fov1"))
        return folder
    for k, s in enumerate(SAMPLES):
        fac = 4.0 if s.startswith("ko") else 1.0
        mv, _ = make_movie(shape=(600, 96, 96), fps=10, n_cells=12, seed=40 + k, rate_hz=(0.02 * fac, 0.08 * fac),
                           stim_times_s=STIM, responder_frac=0.4 if s.startswith("ko") else 0.6,
                           saturate_cell=(s == "wt2"))
        write_movie(folder, f"{s}_fov1", mv, 10.0, 1.0)
    (folder / "experiment.md").write_text(SHEET.format(title=KEY, movies=", ".join(f"{s}_fov1" for s in SAMPLES)))
    return folder


def _ack(messages):
    res = messages[-1]["content"]
    try:
        keys = [f["key"] for f in json.loads(res).get("open_findings", [])]
    except (json.JSONDecodeError, AttributeError):
        keys = list(dict.fromkeys(re.findall(r'"severity": "(?:warn|block)".*?"key": "([^"]+)"', res)))
    return [("acknowledge", {"key": k, "handling": "reported with a caveat"}) for k in keys] or [("list_artifacts", {})]


def _ack_rest(messages):
    try:
        rest = json.loads(messages[-1]["content"]).get("remaining") or []
    except (json.JSONDecodeError, AttributeError):
        rest = []
    return [("acknowledge", {"key": f["key"], "handling": "reported"}) for f in rest] or [("list_artifacts", {})]


def steps(review=False):
    samples = ("wt1",) if review else SAMPLES
    conds = {s: {"genotype": "KO" if s.startswith("ko") else "WT"} for s in samples}
    out = [
        [("read_file", {"name": "experiment.md"})],
        "Six GCaMP6s movies at 10 Hz; I will correct motion, find the somata on the correlation image and measure "
        "events and stimulus responses per culture." if not review else
        "One movie; I will correct motion, find the somata and check the ROIs with you before summarizing.",
        [("calcium_load", {"frame_rate_hz": 10, "pixel_size_um": 1.0})],
        [("calcium_motion_correct", {})],
        [("calcium_detect_rois", {"cell_diameter_um": 10})],
        [("calcium_traces", {"remove_rois": "flagged"} if not review else {})],
        [("calcium_events", {})],
        [("calcium_stimulus", {"stim_times_s": STIM})],
        [("calcium_synchrony", {})],
    ]
    if review:
        out.append([("review_calcium", {"note": "An elongated ROI near the top looks like a vessel, and one cell "
                                                "saturates; please check the ROIs."})])
    out += [[("record_conditions", {"conditions": conds})], [("calcium_summarize", {})]]
    if not review:
        out.append([("compare_groups", {"name": "event_rate", "value_id": "calcium/sample/{sample}/event_rate_per_min_mean",
                                        "group_field": "genotype", "design": "two_group", "order": ["WT", "KO"]})])
    out += [
        [("calcium_write_table", {"filename": "summary.csv", "what": "samples",
                                  "columns": {"sample": "sample", "event_rate_per_min": "event_rate_per_min_mean",
                                              "active_pct": "fraction_active_pct",
                                              "responders_pct": "stim_responders_pct"}})],
        [("verify", {})], _ack, _ack_rest,
    ]
    if review:
        rep = ("wt1 fired [[calcium/sample/wt1/event_rate_per_min_mean]] events/min, with "
               "[[calcium/sample/wt1/fraction_active_pct]]% of ROIs active and "
               "[[calcium/sample/wt1/stim_responders_pct]]% responding to the stimulus (ROIs reviewed by the scientist).")
    else:
        rep = ("## Result\n\nKnockout cultures fired [[stats/event_rate/mean/KO]] events/min against "
               "[[stats/event_rate/mean/WT]] in wild type ([[stats/event_rate/test]], p = [[stats/event_rate/p]]; "
               "cultures are the replicates, ROIs averaged within each).\n\n## Per culture\n\n"
               "| culture | events/min | active ROIs (%) |\n| --- | --- | --- |\n"
               + "".join(f"| {s} | [[calcium/sample/{s}/event_rate_per_min_mean]] | "
                         f"[[calcium/sample/{s}/fraction_active_pct]] |\n" for s in SAMPLES)
               + "\nROIs flagged as not cell-like were removed before the traces. One wild-type culture (wt2) has a "
                 "saturated cell, so its amplitudes are underestimated; event rates are not affected.\n")
    out.append([("finish", {"report": rep})])
    return out
