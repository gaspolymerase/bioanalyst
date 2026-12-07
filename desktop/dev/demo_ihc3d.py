"""A 3-D (z-stack) demo analysis (scripted, no model), with stacks generated on the fly by benchanalyst.synth_ihc3d
(nothing is committed as data): four confocal z-stacks of nuclei (DAPI), a proliferation marker (Ki67) and FISH spots,
anisotropic voxels (1.0 x 0.3 x 0.3 µm), some nuclei touching. The finished analysis loads, checks, segments in 3-D,
measures, calls Ki67+ nuclei and counts spots per nucleus; the 3-D viewer, the + / − marks and the movies work on it.

    make_data(folder) -> folder
    steps() -> the scripted model turns (tests/conftest.py ScriptedClient format)
"""

import json
import re

from benchanalyst.synth_ihc3d import make_stacks

KEY = "Ki67 and FISH in 3-D organoid sections"            # the sheet title the scripted client keys on
TITLE = "Organoid nuclei in 3-D, Ki67 and FISH"
STACKS = ("ctl1", "ctl2", "trt1", "trt2")

SHEET = """# {title}

Confocal z-stacks of organoid sections, one field each: {stacks}. Channels DAPI (nuclei), Ki67 (proliferation) and a
FISH probe (spots). Voxel size 1.0 µm in z and 0.3 µm in x and y; nuclei are about 6.5 µm across. ctl1, ctl2 control;
trt1, trt2 treated.

Report per stack the nuclei, the % Ki67-positive and the FISH spots per nucleus in `stacks.csv`.
"""


def make_data(folder):
    make_stacks(folder, n_stacks=len(STACKS), names=list(STACKS), seed=11, touching_pairs=3, n_nuclei=22,
                shape=(30, 176, 176))
    (folder / "experiment.md").write_text(SHEET.format(title=KEY, stacks=", ".join(STACKS)))
    return folder


def _ack(messages):
    res = messages[-1]["content"]
    try:
        keys = [f["key"] for f in json.loads(res).get("open_findings", [])]
    except (json.JSONDecodeError, AttributeError):
        keys = list(dict.fromkeys(re.findall(r'"severity": "(?:warn|block)".*?"key": "([^"]+)"', res)))
    return [("acknowledge", {"key": k, "handling": "reported with a caveat"}) for k in keys] or [("list_artifacts", {})]


def steps():
    conds = {s: {"treatment": "treated" if s.startswith("trt") else "control"} for s in STACKS}
    rep = ("## Nuclei\n\n" + "".join(f"{s}: [[ihc3d/{s}/objects/count]] nuclei ([[ihc3d/{s}/objects/count_complete]] "
                                     f"not cut by the stack), Ki67+ [[ihc3d/{s}/ki67_pos/pct_of_objects]]%.\n"
                                     for s in STACKS)
           + "\nNuclei were segmented in 3-D with the voxel spacing; objects touching the first or last plane are "
             "counted separately and left out of the volume statistics.\n")
    return [
        [("read_file", {"name": "experiment.md"})],
        "Four z-stacks with anisotropic voxels; I will check the planes, segment the nuclei in 3-D, measure them, call "
        "Ki67-positive nuclei and count FISH spots per nucleus.",
        [("ihc3d_load", {"voxel_size_um": [1.0, 0.3, 0.3]})],
        [("ihc3d_qc", {})],
        [("ihc3d_segment", {"channel": "DAPI", "nucleus_diameter_um": 6.5})],
        [("ihc3d_measure", {})],
        [("ihc3d_positive", {"marker_channel": "Ki67"})],
        [("ihc3d_count_spots", {"channel": "FISH", "spot_diameter_um": 0.5, "within": "objects"})],
        [("record_conditions", {"conditions": conds})],
        [("ihc3d_summarize", {})],
        [("ihc3d_write_table", {"filename": "stacks.csv", "what": "stacks"})],
        [("verify", {})], _ack, _ack,
        [("finish", {"report": rep})],
    ]
