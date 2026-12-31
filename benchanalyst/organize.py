"""Putting dropped files where they belong: a plan first, then the copy, and Undo.

A scientist drops files on the window (the instrument's export folder, a USB stick, Downloads). When they are already
inside a project folder, in a folder that reads as an experiment, nothing moves: the experiment is analysed where it
is. Otherwise BioAnalyst proposes where each file goes, in the lab's own folder names, and does nothing until the
scientist says so. Then the files are copied (or moved, if asked), each checked against the original after the copy,
never over a file that is already there; the batch is recorded so that Undo puts everything back.

    plan(paths, library, project=None, experiment=None, home)  -> the plan (also kept in <home>/organize/<id>/plan.json)
    apply(plan_id, home, library, mode="copy", skip=(), rename={}) -> {ops, ok, experiments}
    undo(plan_id, home, library)                                 -> {ops, ok}

The plan:
    {id, created, in_place: {experiment, path} | None, root: {id, path, label} | None, mode,
     convention: {date_format, sep, example},
     groups: [{key, assay, label, name, date, dest, match: {kind: "experiment"|"new", id, name}, why, files: [i, ...]}],
     files: [{src, rel, size, assay, dst, status: "copy"|"same"|"renamed"}], notes: [...]}

The copying itself is ba-native's (Rust, native.py): it streams each file while hashing it, checks the copy, keeps a
journal line per file as it goes, and stops the batch when the destination volume goes away. Without the native
binary, native.py does the same in Python.

How a new experiment folder is named is learnt from the experiments already in the project: a date in front, in the
form they use (2026-11-18, 20261118 or 261118), then the separator they use, then the name. A project with no dated
folders gets "YYYY-MM-DD_name".
"""

import json
import os
import re
import time
import uuid
from collections import Counter
from datetime import date, datetime
from pathlib import Path

MAX_FILES = 5000
SKIP_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
DATE_FORMATS = {           # how a folder name may start with a date
    "%Y-%m-%d": re.compile(r"^(\d{4})-(\d{2})-(\d{2})"),
    "%Y%m%d": re.compile(r"^(20\d{2})(\d{2})(\d{2})(?!\d)"),
    "%y%m%d": re.compile(r"^(\d{2})(\d{2})(\d{2})(?!\d)"),
}
# a date anywhere in a file or folder name: 2026-11-18, 2026_11_18, 20261118
ANY_DATE = re.compile(r"(?<!\d)(20\d{2})[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d)")


# ------------------------------------------------------------------ helpers
def _plans_dir(home):
    d = Path(home).expanduser() / "organize"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _within(p, parent):
    try:
        Path(p).resolve().relative_to(Path(parent).resolve())
        return True
    except ValueError:
        return False


def _slug(s, n=60):
    s = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", " ", str(s or "")).strip()       # what no file system accepts
    s = re.sub(r"\s+", " ", s)
    return s[:n].strip(" .") or "experiment"


def _date_in(name):
    m = ANY_DATE.search(name or "")
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


def _loose_context(fp):
    """A loose file's date and name: from its own name, else from its folder's when that is dated
    ("2026-11-18 spleen/s1.fcs" is spleen's file of 18 November); a folder such as Downloads says nothing."""
    own = _date_in(fp.name)
    parent = fp.parent.name
    pdate = _date_in(parent)
    name = _strip_date(parent) if pdate else ""
    d = own or pdate or datetime.fromtimestamp(fp.stat().st_mtime).date()
    return d, name


def _date_of(name, mtime):
    m = ANY_DATE.search(name or "")
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    return datetime.fromtimestamp(mtime).date()


def _strip_date(name):
    """A name without its date, so "2026-11-18_spleen" and "spleen 20261118" both read "spleen"."""
    s = ANY_DATE.sub(" ", name or "")
    s = re.sub(r"^[\s_\-.]+|[\s_\-.]+$", "", re.sub(r"[\s_\-.]{2,}", " ", s))
    return s


def _expand(paths):
    """Every file under the dropped paths: [(file, the dropped item it came from, its path inside that item)]."""
    out = []
    for raw in paths:
        p = Path(raw).expanduser()
        if not p.exists():
            raise ValueError(f"not found: {p}")
        if p.is_file():
            out.append((p, p, Path(p.name)))
            continue
        for dirpath, dirnames, filenames in os.walk(p):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d != "BenchAnalyst")
            for f in sorted(filenames):
                if f.startswith(".") or f in SKIP_NAMES:
                    continue
                fp = Path(dirpath) / f
                out.append((fp, p, fp.relative_to(p.parent)))
                if len(out) > MAX_FILES:
                    raise ValueError(f"more than {MAX_FILES} files: drop the folders one at a time")
    return out


def learn_convention(library, root_id):
    """How the project names its experiment folders: the date form in front and the separator after it."""
    names = [Path(e["relpath"]).parts[0] for e in library.data.get("experiments", {}).values()
             if e.get("root") == root_id and e.get("relpath") not in (None, ".")]
    forms, seps = Counter(), Counter()
    for n in names:
        for fmt, rx in DATE_FORMATS.items():
            m = rx.match(n)
            if m:
                forms[fmt] += 1
                rest = n[m.end():]
                seps[rest[:1] if rest[:1] in "_- " else ""] += 1
                break
    if forms:
        fmt = forms.most_common(1)[0][0]
        sep = seps.most_common(1)[0][0] if seps else "_"
    else:
        fmt, sep = "%Y-%m-%d", "_"
    example = next((n for n in names if DATE_FORMATS[fmt].match(n)), None)
    return {"date_format": fmt, "sep": sep or "_", "example": example, "learnt_from": sum(forms.values())}


def folder_name(conv, d, name):
    return f"{d.strftime(conv['date_format'])}{conv['sep']}{_slug(name)}"


def _sniff(path):
    from .detect import sniff
    try:
        r = sniff(path) or {}
    except Exception:  # noqa: BLE001 - detection is advice; a plan never fails on it
        r = {}
    if not r.get("assay"):
        from .library import DATA_SUFFIXES
        r = {"assay": DATA_SUFFIXES.get(path.suffix.lower()), "why": "file type"}
    return r


def _root_for(library, project):
    roots = library.data.get("roots", [])
    if project:
        r = next((r for r in roots if r["id"] == project or r.get("label") == project), None)
        if r:
            return r
    return roots[0] if len(roots) == 1 else None


def _same_file(a, b):
    try:
        return a.stat().st_size == b.stat().st_size and _digest(a) == _digest(b)
    except OSError:
        return False


def _digest(p):
    from . import native
    return native.hash_files([str(p)])["files"][0]["hash"]


# ------------------------------------------------------------------ the plan
def plan(paths, library, home, project=None, experiment=None):
    """Where the dropped files would go. Nothing is written but the plan itself."""
    paths = [str(Path(p).expanduser()) for p in paths if str(p).strip()]
    if not paths:
        raise ValueError("no files")
    pid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    notes = []

    # already in a project, in an experiment folder: analysed where it is
    exps = library.data.get("experiments", {})
    if not experiment and len(paths) == 1:
        here = Path(paths[0])
        folder = here if here.is_dir() else here.parent
        hit = next((e for e in exps.values() if not e.get("missing") and Path(e["path"]) == folder), None)
        if hit:
            out = {"id": pid, "created": time.time(), "in_place": {"experiment": hit["id"], "path": hit["path"], "name": hit.get("name")},
                   "root": None, "groups": [], "files": [], "notes": ["These files are already in an experiment folder of a project."]}
            _save(home, out)
            return out

    files = _expand(paths)
    target_exp = exps.get(experiment) if experiment else None
    root = None
    if target_exp:
        root = next((r for r in library.data.get("roots", []) if r["id"] == target_exp["root"]), None)
    else:
        root = _root_for(library, project)
    if root is None:
        raise ValueError("choose the project the files go to" if library.data.get("roots") else
                         "add a project folder first (Projects): the files are organised inside it")
    conv = learn_convention(library, root["id"])

    # group: each dropped folder is one experiment; loose files are grouped by assay and date
    groups, order = {}, []
    rows = []
    for i, (fp, item, rel) in enumerate(files):
        st = fp.stat()
        sn = _sniff(fp)
        if target_exp:
            key = ("exp", experiment)
        elif item.is_dir():
            key = ("dir", str(item))
        else:
            ld, lname = _loose_context(fp)
            key = ("loose", sn.get("assay") or "other", ld.isoformat(), lname)
        if key not in groups:
            groups[key] = {"key": "|".join(key), "files": [], "assays": Counter(), "item": item, "mtimes": []}
            order.append(key)
        g = groups[key]
        g["files"].append(i)
        g["assays"][sn.get("assay") or "other"] += 1
        g["mtimes"].append(st.st_mtime)
        # a file dropped inside a folder keeps its place in that folder; a loose file goes in at the top
        rows.append({"src": str(fp), "rel": str(rel if item.is_dir() else Path(fp.name)), "size": st.st_size,
                     "assay": sn.get("assay"), "why": sn.get("why")})

    from .detect import ASSAY_LABEL
    out_groups = []
    for key in order:
        g = groups[key]
        assay = g["assays"].most_common(1)[0][0]
        item = g["item"]
        first = min(g["mtimes"]) if g["mtimes"] else time.time()
        if target_exp:
            dest = Path(target_exp["path"])
            name, d = target_exp.get("name") or dest.name, None
            match, why = {"kind": "experiment", "id": experiment, "name": name}, "the experiment you dropped them on"
            sub = ""
        else:
            raw_name = item.name if item.is_dir() else ""
            d = _date_of(raw_name, first) if raw_name else date.fromisoformat(key[2])
            name = _strip_date(raw_name) or (key[3] if not item.is_dir() else "") or ASSAY_LABEL.get(assay, "experiment")
            # a loose file's own words count too ("spleen 2026-11-18 s2.fcs" belongs with spleen)
            hint = name if item.is_dir() else " ".join([name] + [_strip_date(Path(rows[i]["src"]).stem) for i in g["files"][:20]])
            hit = _match(exps, root["id"], d, hint, assay)
            if hit:
                dest = Path(hit["path"])
                match, why = {"kind": "experiment", "id": hit["id"], "name": hit.get("name")}, hit["why"]
            else:
                dest = Path(root["path"]) / folder_name(conv, d, name)
                match = {"kind": "new", "id": None, "name": dest.name}
                why = (f"a new experiment, named as the project's folders are (e.g. {conv['example']})" if conv["example"]
                       else "a new experiment folder, dated")
            sub = item.name if item.is_dir() else ""
        for i in g["files"]:
            r = rows[i]
            rel = Path(r["rel"])
            if sub and rel.parts and rel.parts[0] == sub:       # the dropped folder becomes the experiment folder
                rel = Path(*rel.parts[1:]) if len(rel.parts) > 1 else Path(rel.name)
            r["dst"] = str(dest / rel)
        out_groups.append({"key": g["key"], "assay": assay, "label": ASSAY_LABEL.get(assay, "Other files"), "name": name,
                           "date": d.isoformat() if d else None, "dest": str(dest), "match": match, "why": why,
                           "files": g["files"]})

    # never over a file: the same file already there is left alone; another file of that name gets " (2)"
    taken = set()
    for r in rows:
        dst = Path(r["dst"])
        if dst.exists() and _same_file(Path(r["src"]), dst):
            r["status"] = "same"
            continue
        n, cand = 2, dst
        while cand.exists() or str(cand) in taken:
            cand = dst.with_name(f"{dst.stem} ({n}){dst.suffix}")
            n += 1
        r["status"] = "renamed" if cand != dst else "copy"
        r["dst"] = str(cand)
        taken.add(str(cand))
    if any(r["status"] == "same" for r in rows):
        notes.append(f"{sum(r['status'] == 'same' for r in rows)} file(s) are already there, identical: left as they are.")
    if any(r["status"] == "renamed" for r in rows):
        notes.append("Files with a name already taken get a number, e.g. “plate (2).csv”; nothing is overwritten.")

    out = {"id": pid, "created": time.time(), "in_place": None,
           "root": {"id": root["id"], "path": root["path"], "label": root.get("label")},
           "convention": conv, "groups": out_groups, "files": rows, "notes": notes,
           "total_bytes": sum(r["size"] for r in rows if r["status"] != "same")}
    _save(home, out)
    return out


def _match(exps, root_id, d, name, assay):
    """An experiment already in the project these files belong to: the same date and a shared word of its name,
    or the same date and the same assay when the name says nothing."""
    words = {w for w in re.split(r"[\W_]+", name.lower()) if len(w) > 2}
    best = None
    for e in exps.values():
        if e.get("root") != root_id or e.get("missing"):
            continue
        en = Path(e.get("relpath") or "").parts[0] if e.get("relpath") not in (None, ".") else ""
        ed = ANY_DATE.search(en) or ANY_DATE.search(e.get("name") or "")
        if not ed:
            continue
        try:
            same_day = date(int(ed.group(1)), int(ed.group(2)), int(ed.group(3))) == d
        except ValueError:
            continue
        if not same_day:
            continue
        ewords = {w for w in re.split(r"[\W_]+", _strip_date(e.get("name") or en).lower()) if len(w) > 2}
        if words & ewords:
            return {**e, "why": f"the experiment of the same day with “{', '.join(sorted(words & ewords))}” in its name"}
        if assay and assay in (e.get("assays") or []) and best is None:
            best = {**e, "why": "the experiment of the same day with the same kind of data"}
    return best


def _save(home, p):
    d = _plans_dir(home) / p["id"]
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "plan.json.tmp"
    tmp.write_text(json.dumps(p, indent=1), encoding="utf-8")
    tmp.replace(d / "plan.json")


def load(home, plan_id):
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{4}", plan_id or ""):
        raise KeyError(plan_id)
    p = _plans_dir(home) / plan_id / "plan.json"
    if not p.exists():
        raise KeyError(plan_id)
    return json.loads(p.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ doing it, and undoing it
def apply(plan_id, home, library, mode="copy", skip=(), dest=None):
    """Copy (or move) the files as planned. skip: file indices left out; dest: {group key: another folder}."""
    from . import native
    if mode not in ("copy", "move"):
        raise ValueError("mode is copy or move")
    p = load(home, plan_id)
    if p.get("applied"):
        raise ValueError("this plan was already carried out")
    if p.get("in_place"):
        return {"ops": [], "ok": True, "experiments": [p["in_place"]["path"]]}
    skip = {int(i) for i in skip}
    dest = dest or {}
    ops, dests = [], set()
    for g in p["groups"]:
        new_dest = dest.get(g["key"])
        if new_dest:
            new_dest = Path(new_dest).expanduser()
            if not _within(new_dest, p["root"]["path"]):
                raise ValueError("a folder must stay inside the project's folder")
        for i in g["files"]:
            if i in skip:
                continue
            r = p["files"][i]
            if r["status"] == "same":
                continue
            dst = Path(r["dst"])
            if new_dest:
                dst = new_dest / Path(r["dst"]).relative_to(g["dest"])
            ops.append({"src": r["src"], "dst": str(dst), "mode": mode})
            dests.add(str(new_dest or g["dest"]))
    root = Path(p["root"]["path"])
    if ops and not root.is_dir():
        # an unmounted share leaves an empty mount point (or none): never copy onto the local disk in its place
        raise ValueError(f"The project's folder is not reachable: {root}. Mount the share or connect the disk, then try again.")
    journal = _plans_dir(home) / plan_id / "journal.jsonl"
    # dst_root: if the volume goes away during the batch, the rest stops instead of landing somewhere else
    res = native.copy_plan(ops, str(journal), dst_root=str(root)) if ops else {"ops": [], "ok": True}
    p.update(applied=time.time(), mode=mode, result_ok=bool(res.get("ok")))
    _save(home, p)
    _rescan(library, p["root"]["id"])
    from .library import exp_id
    known = library.data.get("experiments", {})
    ids = [exp_id(Path(x)) for x in sorted(dests)]
    return {**res, "experiments": sorted(dests), "experiment_ids": [i for i in ids if i in known], "journal": str(journal)}


def undo(plan_id, home, library):
    """Put everything back as it was: copies removed (if unchanged since), moved files moved back."""
    from . import native
    p = load(home, plan_id)
    if not p.get("applied"):
        raise ValueError("nothing to undo: this plan was not carried out")
    if p.get("undone"):
        raise ValueError("already undone")
    journal = _plans_dir(home) / plan_id / "journal.jsonl"
    res = native.undo(str(journal)) if journal.exists() else {"ops": [], "ok": True}
    p.update(undone=time.time(), undo_ok=bool(res.get("ok")))
    _save(home, p)
    if p.get("root"):
        _rescan(library, p["root"]["id"])
    return res


def _rescan(library, root_id):
    try:
        library.scan(root_id)
    except Exception:  # noqa: BLE001 - the files are in place either way; the next scan finds them
        pass
