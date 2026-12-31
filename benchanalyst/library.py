"""The data library: experiments where the lab already keeps them.

The scientist registers folders (roots): a folder on this computer, a mounted server or NAS share
(SMB, NFS, AFP, WebDAV: they appear as folders, e.g. /Volumes/LabShare), or a cloud-sync folder
(Dropbox, OneDrive, Google Drive, Box). Nothing is copied or moved. BenchAnalyst walks each root and
treats a folder as an experiment when it holds data files it can analyze (FCS, h5ad/10x/loom, images,
plate exports) or an experiment sheet.

Each experiment keeps BenchAnalyst's own files next to its data, in a `BenchAnalyst/` subfolder:
analyses (runs/<id>/), the experiment log (log.jsonl, LOG.md), notes, settings and methods. If the
experiment folder cannot be written (a read-only share), they go to <home>/experiments/<id>/ instead,
and the library remembers where.

The library itself is <home>/library.json (roots, and the experiments found at the last scan).
"""

import copy
import functools
import hashlib
import json
import os
import platform
import subprocess
import threading
import time
from pathlib import Path

from . import native

DATA_SUFFIXES = {
    ".fcs": "flow", ".lmd": "flow",
    ".h5ad": "scrna", ".loom": "scrna", ".mtx": "scrna", ".h5": "scrna",
    ".tif": "ihc", ".tiff": "ihc", ".svs": "ihc", ".ndpi": "ihc", ".jpg": "ihc", ".jpeg": "ihc", ".png": "ihc",
    ".xlsx": "elisa", ".xls": "elisa",
}
SHEET_NAMES = ("experiment.md", "experiment.yaml", "experiment.yml", "sheet.md", "task.md", "readme.md")
BA_DIR = "BenchAnalyst"
SKIP_DIRS = {BA_DIR, "__pycache__", "node_modules", ".git", "$RECYCLE.BIN", "System Volume Information"}
MAX_DEPTH = 6
MAX_DIRS = 20000          # a scan of a large share stops here and says so
NETWORK_FS = {"smbfs", "nfs", "nfs4", "afpfs", "webdav", "cifs", "smb3", "fuse.sshfs", "macfuse", "osxfuse"}
_LOCK = threading.Lock()


def _given_name(folder):
    """The name a folder's experiment has in the app it was fetched from (SOURCE.json, written by biomanager.py), so
    the sidebar says "MC38 tumour growth: anti-PD-1" rather than the folder's "2-MC38-tumour-growth-anti-PD-1"."""
    try:
        d = json.loads((Path(folder) / "SOURCE.json").read_text())
    except (OSError, ValueError):
        return None
    name = d.get("name") if isinstance(d, dict) else None
    return str(name).strip()[:200] or None if name else None


def exp_id(path):
    return hashlib.sha1(str(Path(path).resolve()).encode()).hexdigest()[:12]


def mounts():
    """{mount point: file-system type} for this machine (empty if it cannot be read)."""
    out = {}
    try:
        if platform.system() == "Darwin":
            txt = subprocess.run(["mount"], capture_output=True, text=True, timeout=5).stdout
            for line in txt.splitlines():   # "//user@server/share on /Volumes/share (smbfs, nodev, ...)"
                if " on " in line and "(" in line:
                    point = line.split(" on ", 1)[1].rsplit(" (", 1)[0]
                    fstype = line.rsplit("(", 1)[1].split(",")[0].strip(" )")
                    out[point] = fstype
        else:
            for line in Path("/proc/mounts").read_text().splitlines():
                parts = line.split()
                if len(parts) >= 3:
                    out[parts[1]] = parts[2]
    except (OSError, subprocess.SubprocessError):
        pass
    return out


def root_kind(path, mount_table=None):
    """local, server (a network share), cloud (a sync folder) or removable (an external disk)."""
    p = str(Path(path).expanduser().resolve())
    home = str(Path.home())
    if "/Library/CloudStorage/" in p or any(p.startswith(f"{home}/{d}") for d in
                                            ("Dropbox", "OneDrive", "Google Drive", "Box", "iCloud Drive")):
        return "cloud"
    mt = mount_table if mount_table is not None else mounts()
    best = max((m for m in mt if p == m or p.startswith(m.rstrip("/") + "/")), key=len, default=None)
    if best and mt[best].lower() in NETWORK_FS:
        return "server"
    if p.startswith("/Volumes/") or p.startswith("/media/") or p.startswith("/mnt/"):
        return "removable"
    return "local"


def suggestions():
    """Folders worth offering when the library is empty: cloud-sync folders and mounted shares."""
    home = Path.home()
    cands = []
    cs = home / "Library" / "CloudStorage"
    if cs.is_dir():
        cands += [p for p in cs.iterdir() if p.is_dir() and not p.name.startswith(".")]
    for d in ("Dropbox", "OneDrive", "Google Drive", "Box"):
        if (home / d).is_dir():
            cands.append(home / d)
    mt = mounts()
    for m, t in mt.items():
        if t.lower() in NETWORK_FS and Path(m).is_dir():
            cands.append(Path(m))
    vol = Path("/Volumes")
    if vol.is_dir():
        cands += [p for p in vol.iterdir() if p.is_dir() and not p.is_symlink() and p.name != "Macintosh HD"]
    seen, out = set(), []
    for p in cands:
        r = str(p.resolve())
        if r not in seen:
            seen.add(r)
            out.append({"path": r, "label": p.name, "kind": root_kind(r, mt)})
    return out


def describe_folder(folder, files=None):
    """What is in a folder (not recursing): data files by assay, sheet, size. files: the folder's listing from a scan
    (native.list_files shape, in directory order), so a scan does not list each folder twice."""
    f = Path(folder)
    by, n, size, sheet = {}, 0, 0, None
    if files is None:
        listing = native.list_files(f)
        if listing is None:
            return None
        files = listing[0]
    # regular files only, as before (every use below wanted p.is_file()); directory order kept, as the first sheet wins
    entries = [(f / x["name"], x["size"]) for x in files]
    for p, nbytes in entries:
        if p.name.startswith("."):
            continue
        low = p.name.lower()
        if low in SHEET_NAMES and sheet is None:
            sheet = p.name
        a = DATA_SUFFIXES.get(p.suffix.lower())
        if low.endswith(".mtx.gz"):
            a = "scrna"
        if a:
            by[a] = by.get(a, 0) + 1
            n += 1
            size += nbytes
    # a plate export is often a CSV: count CSVs as ELISA only when the sheet describes a plate assay
    if sheet and not by:
        csvs = [p for p, _ in entries if p.suffix.lower() in (".csv", ".tsv")]
        txt = (f / sheet).read_text(errors="ignore").lower()
        if csvs and any(k in txt for k in ("qpcr", "rt-pcr", "ct value", " cq", "quantstudio", "cfx", "ddct", "δδct")):
            by["qpcr"] = len(csvs)
            n += len(csvs)
        elif csvs and any(k in txt for k in ("ic50", "ec50", "viability", "celltiter", "mtt", "resazurin", "cytotox",
                                             "bca", "bradford", "protein assay", "luciferase", "reporter",
                                             "plate reader", "plate-reader", "384-well", "luminescence")):
            by["platereader"] = len(csvs)
            n += len(csvs)
        elif csvs and any(k in txt for k in ("elisa", "od450", "absorbance", "standard curve", "plate map", "96-well")):
            by["elisa"] = len(csvs)
            n += len(csvs)
    # DNA gel images: the sheet (a DNA ladder, bp sizes, genotyping words) or the file names say so
    if "ihc" in by:
        from .assays.gel import folder_is_gel
        if folder_is_gel(f):
            by["gel"] = by.pop("ihc")
    # blot scans are images too: the sheet tells them apart (a folder without a sheet stays IHC)
    if "ihc" in by and sheet:
        from .assays.westernblot import is_blot_folder
        if is_blot_folder(f):
            by["westernblot"] = by.pop("ihc")
    # images in a folder with flow or scRNA data are usually figures, not IHC
    if "ihc" in by and len(by) > 1:
        by.pop("ihc")
    if not by and not sheet:
        return None
    out = {"assays": sorted(by, key=lambda a: -by[a]), "files_by_assay": by, "n_data_files": n,
           "bytes": size, "sheet": sheet}
    if "ihc" in by:     # fluorescence or brightfield, from the TIFF headers (labels the folder in the library)
        try:
            from .assays.ihc_fluor import guess_image_modality
            out["ihc_modality"] = guess_image_modality(
                [p for p, _ in entries if DATA_SUFFIXES.get(p.suffix.lower()) == "ihc"])
        except Exception:  # noqa: BLE001 - a label only
            pass
    return out


_UNSET = object()
_QUANT_FILES = ("quant.sf", "abundance.tsv", "abundance.h5")     # what detect_folder looks for in subfolders


@functools.lru_cache(maxsize=None)
def _code_stamp():
    """Changes when BenchAnalyst's code does, so an update with better detection re-detects every folder."""
    from . import __version__
    pkg = Path(__file__).parent
    parts = [__version__]
    for p in sorted([*pkg.glob("*.py"), *pkg.glob("assays/*.py")]):
        try:
            st = p.stat()
            parts.append(f"{p.relative_to(pkg)}:{st.st_size}:{st.st_mtime_ns}")
        except OSError:
            pass
    return hashlib.blake2b("\n".join(parts).encode(), digest_size=16).hexdigest()


def _subtree_names(d, dirs):
    """File and folder names under the scanned folder d (what folder_is_gel reads, through data_files), or None when
    part of it was not scanned (a symlinked, skipped or too-deep folder), which the scan cannot vouch for."""
    out, stack = [], [d]
    while stack:
        x = stack.pop()
        out.append([x["rel"], [f["name"] for f in x["files"]], x["subdirs"]])
        for s in x["subdirs"]:
            if s.startswith(".") or s == BA_DIR:
                continue
            c = dirs.get(os.path.join(x["path"], s))
            if c is None:
                return None
            stack.append(c)
    return out


def _fingerprint(d, dirs):
    """A hash of everything describe_folder and detect_folder read for the scanned folder d: its files (names, sizes,
    times: a file's contents change its time), its subfolders, the quantification files in them, and for an image
    folder the names in its whole subtree. None when that cannot be vouched for (some subfolder was not scanned)."""
    def row(f):
        return [f["name"], f["size"], f["mtime"]]
    parts = [_code_stamp(), d["mtime"], [row(f) for f in d["files"]], d["subdirs"]]
    images = any(DATA_SUFFIXES.get(Path(f["name"]).suffix.lower()) == "ihc" for f in d["files"])
    for s in d["subdirs"]:
        if s.startswith(".") or s == BA_DIR:
            continue
        child = dirs.get(os.path.join(d["path"], s))
        if child is None:
            return None
        parts.append([s, [row(f) for f in child["files"] if f["name"].lower() in _QUANT_FILES]])
        if images:
            names = _subtree_names(child, dirs)
            if names is None:
                return None
            parts.append(names)
    return hashlib.blake2b(json.dumps(parts, separators=(",", ":")).encode(), digest_size=16).hexdigest()


class Library:
    def __init__(self, home):
        self.home = Path(home).expanduser()
        self.path = self.home / "library.json"
        self.data = {"roots": [], "experiments": {}, "scanned": {}}
        if self.path.exists():
            try:
                self.data.update(json.loads(self.path.read_text()))
            except json.JSONDecodeError:
                pass

    def save(self):
        with _LOCK:
            self.home.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=1))
            tmp.replace(self.path)

    # ----------------------------------------------------------------- roots
    def roots(self):
        mt = mounts()
        out = []
        for r in self.data["roots"]:
            online = Path(r["path"]).is_dir()
            out.append({**r, "online": online, "kind": root_kind(r["path"], mt) if online else r.get("kind"),
                        "scanned": self.data["scanned"].get(r["id"]),
                        "n_experiments": sum(1 for e in self.data["experiments"].values() if e["root"] == r["id"])})
        return out

    def update_root(self, root_id, label=None, description=None):
        for r in self.data["roots"]:
            if r["id"] == root_id:
                if label:
                    r["label"] = label
                if description is not None:
                    r["description"] = description
                self.save()
                return r
        raise KeyError(root_id)

    def add_root(self, path, label=None):
        p = Path(path).expanduser()
        if not p.is_absolute():
            raise ValueError("give the full path of the folder")
        if not p.is_dir():
            raise ValueError(f"not a folder (or not mounted): {p}")
        p = p.resolve()
        for r in self.data["roots"]:
            if Path(r["path"]) == p:
                return r
            if p in Path(r["path"]).parents or Path(r["path"]) in p.parents:
                raise ValueError(f"overlaps the folder already in the library: {r['path']}")
        r = {"id": exp_id(p), "path": str(p), "label": label or p.name, "kind": root_kind(p), "added": time.time()}
        self.data["roots"].append(r)
        self.save()
        return r

    def remove_root(self, root_id):
        """Forget a root and its experiments (nothing on disk is touched)."""
        gone = [os.path.join(r["path"], "") for r in self.data["roots"] if r["id"] == root_id]
        self.data["roots"] = [r for r in self.data["roots"] if r["id"] != root_id]
        self.data["experiments"] = {k: e for k, e in self.data["experiments"].items() if e["root"] != root_id}
        self.data["scanned"].pop(root_id, None)
        cache = self.data.get("fingerprints", {})
        for k in [k for k in cache if any(os.path.join(k, "").startswith(g) for g in gone)]:
            del cache[k]
        self.save()

    # ------------------------------------------------------------------ scan
    def scan(self, root_id=None):
        """Walk the roots (or one) and record the experiments found. Experiments already known keep their
        notes and pointers; folders that disappeared are marked missing rather than dropped.

        The walk is native.scan_tree (the ba-native binary when present: parallel listing, which is what a network
        share needs). A folder whose listing is unchanged since the last scan (its fingerprint, kept in
        data["fingerprints"] by path) keeps its earlier description and detection instead of reading its files
        again."""
        found_total, capped = 0, []
        cache = self.data.setdefault("fingerprints", {})
        for r in self.data["roots"]:
            if root_id and r["id"] != root_id:
                continue
            base = Path(r["path"])
            if not base.is_dir():
                continue
            tree = native.scan_tree(str(base), MAX_DEPTH, MAX_DIRS, SKIP_DIRS)
            if tree["capped"]:
                capped.append(r["path"])
            dirs = {d["path"]: d for d in tree["dirs"]}
            seen, fresh = set(), {}
            for d in tree["dirs"]:
                dirpath = d["path"]
                fp, hit = _UNSET, cache.get(dirpath)
                if hit is not None:
                    fp = _fingerprint(d, dirs)
                    if fp is None or fp != hit.get("fp"):
                        hit = None
                desc = copy.deepcopy(hit["desc"]) if hit else describe_folder(dirpath, d["files"])
                if desc is None:
                    continue
                eid = exp_id(dirpath)
                seen.add(eid)
                old = self.data["experiments"].get(eid, {})
                if hit and old.get("detected") is not None:
                    det = old["detected"]
                else:
                    det = self._detect(dirpath, old)
                if fp is _UNSET:      # only experiments need one, so the many other folders skip the hashing
                    fp = _fingerprint(d, dirs)
                if fp is not None and not any(str(i).startswith("detection failed") for i in det.get("issues") or []):
                    fresh[dirpath] = {"fp": fp, "desc": copy.deepcopy(desc)}
                # the assay shown: the scientist's correction, else the content detection, else the extension guess
                # (extension guesses for images and plates are dropped once the contents say what they are)
                first = old.get("assay_override") or det.get("assay")
                rest = [a for a in desc["assays"] if not (first and a in ("ihc", "elisa", "platereader", "westernblot")
                                                          and first in ("ihc", "if", "elisa", "platereader", "westernblot"))]
                desc["assays"] = list(dict.fromkeys(([first] if first else []) + rest))
                rel = str(Path(d["rel"]))
                # SOURCE.json is only read when the listing has one (any case: macOS shares are case-insensitive)
                given = _given_name(dirpath) if any(f["name"].lower() == "source.json" for f in d["files"]) else None
                self.data["experiments"][eid] = {**old, "id": eid, "root": r["id"], "path": str(Path(dirpath)),
                                                 "relpath": rel,
                                                 "name": given or (Path(dirpath).name if rel != "." else r["label"]),
                                                 **desc, "missing": False, "detected": det,
                                                 "modified": d["mtime"],
                                                 "first_seen": old.get("first_seen", time.time())}
            for eid, e in self.data["experiments"].items():
                if e["root"] == r["id"] and eid not in seen:
                    e["missing"] = True
            under = os.path.join(str(base), "")
            for k in [k for k in cache if k == str(base) or k.startswith(under)]:
                del cache[k]
            cache.update(fresh)
            self.data["scanned"][r["id"]] = time.time()
            found_total += len(seen)
        self.save()
        return {"experiments": found_total, "capped": capped}

    def _detect(self, folder, old):
        """Content-based detection (detect.py), kept small: no per-file list, at most 50 sample names."""
        from .detect import detect_folder
        try:
            d = detect_folder(folder)
        except Exception as e:  # noqa: BLE001 - detection is advice; a scan never fails on it
            return {"assay": None, "confidence": "low", "evidence": [], "issues": [f"detection failed: {e}"]}
        keep = {k: d.get(k) for k in ("assay", "label", "confidence", "evidence", "issues", "panel", "sample_key",
                                      "cells", "draft_sheet", "sheet_votes")}
        keep["samples"] = (d.get("samples") or [])[:50]
        keep["n_samples"] = len(d.get("samples") or [])
        keep["file_kinds"] = sorted({f.get("kind") or f.get("assay") or "other" for f in d.get("files", [])})
        return keep

    def set_assay(self, eid, assay):
        """The scientist's correction of the detected assay (None clears it; "other": none of the assays fits)."""
        from .detect import ASSAY_LABEL
        if assay is not None and assay not in ASSAY_LABEL and assay != "other":
            raise ValueError(f"assay must be one of {sorted(ASSAY_LABEL)} or other")
        e = self.get(eid)
        e["assay_override"] = assay
        det = (e.get("detected") or {}).get("assay")
        e["assays"] = [a for a in [assay or det] + [x for x in e.get("assays", []) if x not in (assay, det)] if a]
        self.save()
        return e

    # ----------------------------------------------------------- experiments
    def experiments(self, root_id=None, assay=None, q=None):
        out = []
        for e in self.data["experiments"].values():
            if root_id and e["root"] != root_id:
                continue
            if assay and assay not in e.get("assays", []):
                continue
            if q and q.lower() not in (e["relpath"] + " " + e["name"]).lower():
                continue
            out.append({**e, "n_runs": len(self.runs(e["id"]))})
        return sorted(out, key=lambda e: -e.get("modified", 0))

    def get(self, eid):
        e = self.data["experiments"].get(eid)
        if e is None:
            raise KeyError(eid)
        return e

    def ba_dir(self, eid):
        """Where this experiment's BenchAnalyst files live: next to the data when that folder is writable."""
        e = self.get(eid)
        if e.get("ba_dir") and Path(e["ba_dir"]).is_dir():
            return Path(e["ba_dir"])
        want = Path(e["path"]) / BA_DIR
        try:
            want.mkdir(exist_ok=True)
            probe = want / ".write-test"
            probe.write_text("")
            probe.unlink()
            d = want
        except OSError:
            d = self.home / "experiments" / eid
            d.mkdir(parents=True, exist_ok=True)
        e["ba_dir"] = str(d)
        self.save()
        return d

    def log(self, eid):
        from .explog import ExperimentLog
        e = self.get(eid)
        return ExperimentLog(self.ba_dir(eid), e["name"])

    def runs(self, eid):
        e = self.data["experiments"].get(eid) or {}
        d = e.get("ba_dir")
        if not d or not (Path(d) / "runs").is_dir():
            return []
        return sorted((p.name for p in (Path(d) / "runs").iterdir() if p.is_dir()), reverse=True)

    def files(self, eid):
        """The experiment folder's files (one level, and the BenchAnalyst folder left out)."""
        base = Path(self.get(eid)["path"])
        out = []
        for p in sorted(base.iterdir()):
            if p.name.startswith(".") or p.name == BA_DIR:
                continue
            st = p.stat()
            out.append({"name": p.name, "dir": p.is_dir(), "bytes": st.st_size if p.is_file() else None,
                        "modified": st.st_mtime, "assay": DATA_SUFFIXES.get(p.suffix.lower())})
        return out

    def nested(self, path):
        """Folders of other experiments inside path (each is an analysis of its own, never part of this one)."""
        p = Path(path).resolve()
        out = []
        for e in self.data["experiments"].values():
            q = Path(e["path"]).resolve()
            if q != p and p in q.parents:
                out.append(q)
        return sorted(out)

    def run_data_dir(self, eid):
        """The data folder an analysis of this experiment reads: the experiment folder itself, or, when other
        experiments are nested in it, a staged folder (hard links in its BenchAnalyst folder) holding only its own
        files, so the agent never loads another experiment's data."""
        from .datafiles import stage_own_files
        e = self.get(eid)
        inner = self.nested(e["path"])
        if not inner:
            return Path(e["path"])
        dst = self.ba_dir(eid) / "inputs" / time.strftime("%Y%m%d-%H%M%S")
        return stage_own_files(e["path"], dst, exclude=inner)

    def experiment_for_path(self, path):
        p = Path(path).resolve()
        for e in self.data["experiments"].values():
            if Path(e["path"]) == p:
                return e
        return None
