"""Shared helpers for the public-data validation scripts (see eval/PUBLIC-VALIDATION.md).

Downloaded data live outside the repository, under SCRATCH/<assay>/ (override with the
PV_SCRATCH environment variable); converted inputs go to SCRATCH/<assay>/converted/, and the
small result tables are written next to the scripts, under results/.
"""

import json
import os
import shutil
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRATCH = Path(os.environ.get("PV_SCRATCH", Path.home() / "Code" / "cs2680-scratch" / "public-validation"))
RESULTS = HERE / "results"


def assay_dir(assay):
    d = SCRATCH / assay
    d.mkdir(parents=True, exist_ok=True)
    return d


def converted_dir(assay):
    d = assay_dir(assay) / "converted"
    d.mkdir(parents=True, exist_ok=True)
    return d


def fetch(url, dest):
    """Download url to dest unless it is already there."""
    dest = Path(dest)
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (BenchAnalyst public validation)"})
    with urllib.request.urlopen(req, timeout=600) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)
    return dest


def task_sheet(assay, name, text):
    """The experiment sheet, kept in the repo (tasks/) and copied next to the converted data."""
    d = HERE / "tasks"
    d.mkdir(exist_ok=True)
    (d / f"{name}.md").write_text(text)
    (converted_dir(assay) / f"{name}.task.md").write_text(text)


def save(name, df=None, obj=None):
    RESULTS.mkdir(exist_ok=True)
    if df is not None:
        df.to_csv(RESULTS / f"{name}.csv", index=False)
    if obj is not None:
        (RESULTS / f"{name}.json").write_text(json.dumps(obj, indent=1, default=str))


def findings_list(findings):
    return [{"code": f.code, "severity": f.severity, "message": f.message} for f in findings]


def rel_err(x, ref):
    return abs(x - ref) / abs(ref)
