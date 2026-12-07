"""An analysis's own files in four groups, for the file lists (desktop/ui/outputs.js) and the export zip.

    Tables                  csv, tsv, xlsx
    Figures                 png, svg, pdf, mp4 (and other images and movies)
    Report and methods      md, html
    Data and environment    everything else: json, jsonl, reproduce.py, lock files, ...

A grouped view only: the files stay where they are in the run folder. In the zip each file goes under its group with
its own path below it ("Tables/summary.csv", "Figures/final_figures/fig1.png"); reproduce.py and recipe.json stay side
by side (both in Data and environment), so the zipped reproduce.py still runs. The same rule is in
desktop/ui/outputs.js and in the desktop shell's export (src-tauri/src/commands.rs).
"""

from pathlib import PurePosixPath

GROUPS = ("Tables", "Figures", "Report and methods", "Data and environment")
_BY_EXT = {
    **{x: "Tables" for x in ("csv", "tsv", "xlsx", "xls")},
    **{x: "Figures" for x in ("png", "svg", "pdf", "mp4", "jpg", "jpeg", "gif", "tif", "tiff", "webm")},
    **{x: "Report and methods" for x in ("md", "html", "htm")},
}


def group_of(rel):
    """The group a run file (its path inside the run folder) is listed under."""
    ext = PurePosixPath(str(rel).replace("\\", "/")).suffix.lower().lstrip(".")
    return _BY_EXT.get(ext, "Data and environment")


def zip_name(prefix, rel):
    """Where a run file goes in the export zip: <prefix>/<group>/<its path in the run folder>."""
    rel = str(rel).replace("\\", "/")
    return f"{prefix}/{group_of(rel)}/{rel}"
