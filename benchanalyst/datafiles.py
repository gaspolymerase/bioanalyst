"""Which files in a data folder are the data of its analysis.

A library experiment keeps BenchAnalyst's own files next to its data, in a `BenchAnalyst/` subfolder: every earlier
analysis of it (artifacts, figures, tables, the files an Adjust session copies) lives there. A data folder can also
hold other experiments in subfolders (the library treats every folder with data files as an experiment of its own).
Neither belongs to the analysis of the folder: reading them made a second analysis load the first one's figure PNGs as
images, and showed samples from other experiments in its Raw data and Labeling stages.

    data_files(folder, suffixes=None, exclude=()) -> [Path]   the folder's own data files (recursive, sorted)
    stage_own_files(src, dst, exclude=()) -> dst              hard links (copies across disks) of those files
"""

import os
import shutil
from pathlib import Path

APP_DIR = "BenchAnalyst"          # library.BA_DIR: BenchAnalyst's own folder inside an experiment


def data_files(folder, suffixes=None, exclude=()):
    """Every file under folder that is data for its analysis, sorted. Hidden files and folders, BenchAnalyst's own
    folder and the folders in exclude (other experiments nested in this one) are left out. suffixes: lower-case
    extensions to keep (None: all). Symlinked folders are not followed (as Path.rglob)."""
    root = Path(folder)
    skip = {Path(p).resolve() for p in exclude}
    keep = {s.lower() for s in suffixes} if suffixes else None
    out = []
    if not root.is_dir():
        return out
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d != APP_DIR
                             and (here / d).resolve() not in skip)
        for f in filenames:
            if f.startswith("."):
                continue
            p = here / f
            if keep is not None and p.suffix.lower() not in keep:
                continue
            out.append(p)
    return sorted(out)


def _link_or_copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def stage_own_files(src, dst, exclude=()):
    """A folder holding only src's own data files (data_files), at the same relative paths: hard links where the disk
    allows, copies otherwise. Returns dst."""
    src, dst = Path(src), Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for p in data_files(src, exclude=exclude):
        _link_or_copy(p, dst / p.relative_to(src))
    return dst
