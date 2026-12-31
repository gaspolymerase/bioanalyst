"""Files a cloud drive keeps online only: their names are here, their contents are not.

OneDrive, Dropbox, Google Drive, Box and iCloud Drive can leave a file in the cloud and show it in the folder anyway.
Reading one makes the drive download it first, which takes minutes for a large image or stops the analysis when the
computer is offline. So before an analysis reads a folder, or the start sheet links its files, this says which files
are not on this computer, and the scientist downloads them first.

    online_only(paths)   -> (the first MAX_LISTED such files, how many there are)
    message(found, n)    -> the sentence that says so

How a file is known to be online only:
  macOS     the SF_DATALESS flag (File Provider: iCloud Drive, OneDrive, Dropbox, Google Drive, Box), or an old-style
            iCloud placeholder ".name.icloud" standing for "name"
  Windows   FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS, RECALL_ON_OPEN or OFFLINE (OneDrive's Files On-Demand)
  Linux     no drive marks them; nothing is found (rclone and the like download as they read)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

SF_DATALESS = 0x40000000                 # macOS <sys/stat.h>: the contents are not on this disk
WIN_OFFLINE = 0x00001000
WIN_RECALL_ON_OPEN = 0x00040000
WIN_RECALL_ON_DATA_ACCESS = 0x00400000
MAX_FILES = 20000                        # files looked at in one folder tree (a large share is not walked whole)
MARKS = sys.platform in ("darwin", "win32")   # elsewhere no drive marks a file: only the names are looked at
MAX_LISTED = 8


def is_online_only(path: Path, st: os.stat_result | None = None, marks: bool | None = None) -> bool:
    name = path.name
    if name.startswith(".") and name.endswith(".icloud") and len(name) > 8:
        return True
    if not (MARKS if marks is None else marks) and st is None:
        return False
    try:
        st = st or os.lstat(path)
    except OSError:
        return False
    if getattr(st, "st_flags", 0) & SF_DATALESS:
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & (WIN_OFFLINE | WIN_RECALL_ON_OPEN | WIN_RECALL_ON_DATA_ACCESS))


def shown_name(path: Path) -> Path:
    """The name the person sees: an iCloud placeholder ".x.tif.icloud" stands for x.tif."""
    n = path.name
    return path.with_name(n[1:-7]) if n.startswith(".") and n.endswith(".icloud") else path


def online_only(paths, max_files: int = MAX_FILES) -> tuple[list[Path], int]:
    """The files under paths (files or folders) that are online only: the first MAX_LISTED, and how many."""
    found: list[Path] = []
    n = seen = 0
    for p in paths:
        p = Path(p)
        if not p.is_dir():
            if is_online_only(p):
                n += 1
                found.append(shown_name(p))
            continue
        for d, dirs, files in os.walk(p):
            dirs[:] = [x for x in dirs if not x.startswith(".")]     # a run's .compute, .bioanalyst, .git
            for f in files:
                seen += 1
                fp = Path(d) / f
                if is_online_only(fp):
                    n += 1
                    if len(found) < MAX_LISTED:
                        found.append(shown_name(fp))
            if seen >= max_files:
                return found, n
    return found, n


def message(found: list[Path], n: int) -> str:
    names = ", ".join(f.name for f in found[:MAX_LISTED]) + (f" and {n - len(found)} more" if n > len(found) else "")
    what = "This file is" if n == 1 else f"These {n} files are"
    return (f"{what} only in the cloud, not on this computer: {names}. Download {'it' if n == 1 else 'them'} first "
            "(in Finder: right-click › Download Now, or Always Keep on This Device; in Explorer: Always keep on this "
            "device), then start again.")


def refuse_if_online_only(paths) -> None:
    """Raise ValueError with message() when any file under paths is online only."""
    found, n = online_only(paths)
    if n:
        raise ValueError(message(found, n))
