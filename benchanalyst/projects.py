"""Projects and the analyses in them: the sidebar tree.

A project is a folder the lab gives BenchAnalyst (a library root, scanned for experiments) with a name and a place
in the sidebar: Project {id, name, created_at, sort_order, root_id}. An analysis is one experiment folder (its
runs are its versions) or, for data analyzed outside the library, one chain of runs linked by their parent
pointers. An analysis belongs to its folder's project, unless the scientist dragged it elsewhere; analyses that
belong to no project are in the Inbox.

The Inbox and each project can hold folders the scientist makes, with one level of subfolders inside them. A folder
is a name in the index, never a directory: run folders are provenance and stay where they are.

Everything here lives in one index file, <home>/projects.json:
    {"version": 1, "projects": {id: {...}}, "placement": {analysis key: project id | null}, "created": time,
     "folders": {id: {id, name, project_id (null: the Inbox), parent (a folder id, or null), created_at}},
     "folder_of": {analysis key: folder id}}
Building it (the "migration") only reads the existing analyses: run folders, their job.json and the library are
never rewritten, moved or deleted, and moving an analysis between projects or folders changes this index only.

    ProjectIndex(home, library).tree()
        -> {"projects": [... each with "folders"], "inbox": [...], "inbox_folders": [...]}
    .move(key, project_id | None, folder_id=None), .reorder([project ids]), .rename(project_id, name)
    .add_folder(name, project_id | None, parent=None), .rename_folder(id, name), .delete_folder(id)
    .mirror(key, group, path)   where another app (the lab's BioManager) keeps the analysis's experiment

An analysis of an experiment brought in from BioManager goes where BioManager keeps that experiment: a project of the
index named as BioManager's project (with no library root of its own: its folders all live in the BioManager root), and
its folders and subfolders named as BioManager's. BioManager's folders can go deeper than one level of subfolders; the
deeper ones are joined into the subfolder's name ("Pilot › Day 7"). Each is made the first time it is needed, renamed
when BioManager's name changes, and dropped when nothing is in it any more. An analysis the scientist moved into a
project of their own stays there.
"""

import json
import threading
import time
import uuid
from pathlib import Path

_LOCK = threading.Lock()
INBOX = None


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


def run_assay(run):
    """The assay a run analyzed, from its recipe (cheap)."""
    rec = _read(Path(run) / "recipe.json", {}) or {}
    if (rec.get("flow") or {}).get("ops"):
        return "flow"
    if rec.get("plates"):
        return "elisa"
    assays = [a for a, v in (rec.get("assays") or {}).items() if (v or {}).get("ops")]
    if assays:
        a = assays[0]
        return {"ihc": "ihc", "scrna": "scrna", "qpcr": "qpcr", "platereader": "platereader",
                "westernblot": "westernblot"}.get(a, a)
    return None


class ProjectIndex:
    def __init__(self, home, library):
        self.home = Path(home)
        self.library = library
        self.path = self.home / "projects.json"

    # -------------------------------------------------------------- the index file
    def load(self):
        d = _read(self.path)
        if not isinstance(d, dict) or d.get("version") != 1:
            d = {"version": 1, "projects": {}, "placement": {}, "created": time.time()}
        d.setdefault("projects", {})
        d.setdefault("placement", {})
        d.setdefault("folders", {})
        d.setdefault("folder_of", {})
        return d

    def save(self, d):
        with _LOCK:
            self.home.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, indent=1))
            tmp.replace(self.path)

    def sync(self):
        """Every library root has a project (new ones go last); projects whose folder was removed are kept,
        marked without a folder, so nothing placed in them is lost."""
        d = self.load()
        changed = not self.path.exists()
        order = max([p.get("sort_order", 0) for p in d["projects"].values()] + [-1])
        roots = {r["id"]: r for r in self.library.roots()}
        for rid, r in roots.items():
            p = d["projects"].get(rid)
            if p is None:
                order += 1
                d["projects"][rid] = {"id": rid, "name": r.get("label") or Path(r["path"]).name,
                                      "created_at": r.get("added") or time.time(), "sort_order": order,
                                      "root_id": rid}
                changed = True
            elif p.get("name") != (r.get("label") or p.get("name")):
                p["name"] = r["label"]
                changed = True
        for pid, p in d["projects"].items():
            gone = p.get("root_id") and p["root_id"] not in roots
            if bool(p.get("folder_missing")) != bool(gone):
                p["folder_missing"] = bool(gone)
                changed = True
        if changed:
            self.save(d)
        return d

    # -------------------------------------------------------------- analyses
    def _runs(self):
        """{run id: {id, parent, experiment, started, title}} for every run the server knows."""
        out = {}
        rd = self.home / "runs"
        if not rd.is_dir():
            return out
        for p in rd.iterdir():
            if not p.is_dir():
                continue
            rec = _read(p / "job.json", {}) or {}
            out[p.name] = {"id": p.name, "parent": rec.get("parent"), "experiment": rec.get("experiment"),
                           "started": rec.get("started") or p.stat().st_mtime, "title": rec.get("title"),
                           "dir": p}
        return out

    def analyses(self):
        """[{key, name, project_id, experiment, runs (newest first), latest, assay, updated}]."""
        runs = self._runs()
        exps = {e["id"]: e for e in self.library.experiments()}
        by_exp, loose = {}, {}
        for r in runs.values():
            if r["experiment"] and r["experiment"] in exps:
                by_exp.setdefault(r["experiment"], []).append(r)
            else:
                loose[r["id"]] = r

        def chain_root(r):
            seen = set()
            while r["parent"] and r["parent"] in loose and r["id"] not in seen:
                seen.add(r["id"])
                r = loose[r["parent"]]
            return r["id"]
        chains = {}
        for r in loose.values():
            chains.setdefault(chain_root(r), []).append(r)
        out = []
        for eid, e in exps.items():
            rs = sorted(by_exp.get(eid, []), key=lambda r: -r["started"])
            assay = (e.get("assay_override") or (e.get("detected") or {}).get("assay")
                     or ((e.get("assays") or [None])[0]))
            out.append({"key": f"exp:{eid}", "name": e["name"], "experiment": eid, "root": e.get("root"),
                        "runs": [r["id"] for r in rs], "latest": rs[0]["id"] if rs else None,
                        "assay": assay or (run_assay(rs[0]["dir"]) if rs else None),
                        "updated": rs[0]["started"] if rs else e.get("modified"), "missing": e.get("missing")})
        for root, rs in chains.items():
            rs.sort(key=lambda r: -r["started"])
            first = next(r for r in rs if r["id"] == root)
            out.append({"key": f"run:{root}", "name": first["title"] or root, "experiment": None, "root": None,
                        "runs": [r["id"] for r in rs], "latest": rs[0]["id"], "assay": run_assay(rs[0]["dir"]),
                        "updated": rs[0]["started"]})
        return out

    def tree(self):
        d = self.sync()
        projects = sorted(d["projects"].values(), key=lambda p: (p.get("sort_order", 0), p["name"].lower()))
        rows = {p["id"]: [] for p in projects}
        inbox = []
        folders = d["folders"]
        for a in self.analyses():
            pid = d["placement"][a["key"]] if a["key"] in d["placement"] else a["root"]
            a["project_id"] = pid if pid in rows else None
            f = folders.get(d["folder_of"].get(a["key"]))
            # a folder of its own group only (an index edited by hand could say otherwise)
            a["folder"] = f["id"] if f and f.get("project_id") == a["project_id"] else None
            (rows[a["project_id"]] if a["project_id"] else inbox).append(a)
        key = lambda a: -(a.get("updated") or 0)  # noqa: E731

        def folders_in(pid):
            fs = [f for f in folders.values() if f.get("project_id") == pid]
            return sorted(fs, key=lambda f: (f["name"].lower(), f.get("created_at", 0)))
        return {"projects": [{**p, "analyses": sorted(rows[p["id"]], key=key), "count": len(rows[p["id"]]),
                              "folders": folders_in(p["id"])} for p in projects],
                "inbox": sorted(inbox, key=key), "inbox_folders": folders_in(None)}

    def analysis_of_run(self, run_id):
        for a in self.analyses():
            if run_id in a["runs"]:
                return a
        return None

    # -------------------------------------------------------------- edits (the index only)
    def move(self, key, project_id, folder_id=None):
        """Put an analysis in a project (None: the Inbox) at its top level, or in a folder (and so in the folder's
        project or the Inbox)."""
        d = self.sync()
        if folder_id is not None:
            if folder_id not in d["folders"]:
                raise KeyError(folder_id)
            project_id = d["folders"][folder_id].get("project_id")
        if project_id is not None and project_id not in d["projects"]:
            raise KeyError(project_id)
        if not any(a["key"] == key for a in self.analyses()):
            raise KeyError(key)
        d["placement"][key] = project_id
        if folder_id is None:
            d["folder_of"].pop(key, None)
        else:
            d["folder_of"][key] = folder_id
        self.save(d)
        return d

    # -------------------------------------------------------------- folders (names in the index, never directories)
    def add_folder(self, name, project_id=None, parent=None):
        """A folder in the Inbox (project_id None) or a project; `parent` makes it a subfolder of a top-level folder
        (one level only), in that folder's group."""
        d = self.sync()
        if parent is not None:
            pf = d["folders"].get(parent)
            if pf is None:
                raise KeyError(parent)
            if pf.get("parent"):
                raise ValueError("a subfolder cannot hold folders: folders go one level deep")
            project_id = pf.get("project_id")
        if project_id is not None and project_id not in d["projects"]:
            raise KeyError(project_id)
        fid = "f" + uuid.uuid4().hex[:10]
        d["folders"][fid] = {"id": fid, "name": (name or "").strip()[:80] or "New folder", "project_id": project_id,
                             "parent": parent, "created_at": time.time()}
        self.save(d)
        return d["folders"][fid]

    def rename_folder(self, folder_id, name):
        d = self.sync()
        if folder_id not in d["folders"]:
            raise KeyError(folder_id)
        name = (name or "").strip()[:80]
        if name:
            d["folders"][folder_id]["name"] = name
            self.save(d)
        return d["folders"][folder_id]

    def delete_folder(self, folder_id):
        """Remove a folder: its analyses move to its parent (the folder above, or the top of its group) and its
        subfolders move up a level. No analysis is deleted; no file is touched. Returns how many analyses moved."""
        d = self.sync()
        f = d["folders"].pop(folder_id, None)
        if f is None:
            raise KeyError(folder_id)
        up = f.get("parent")
        moved = 0
        for key, fid in list(d["folder_of"].items()):
            if fid == folder_id:
                moved += 1
                if up:
                    d["folder_of"][key] = up
                else:
                    del d["folder_of"][key]
        for sub in d["folders"].values():
            if sub.get("parent") == folder_id:
                sub["parent"] = None
        self.save(d)
        return {"moved": moved, "to": up}

    # -------------------------------------------------------------- where another app keeps it
    def mirror(self, key, group, path, d=None):
        """Put analysis `key` where another app keeps its experiment: `path` is [(id, name), ...] from that app's
        project down to its folder (empty: in no project there, so back to its library root's project). `group`
        names the app (one lab's BioManager), so its ids never meet another's. Returns the index; with `d` given,
        changes that index without saving it (mirror_many saves once)."""
        own = d is None
        d = self.sync() if own else d
        if key in d["placement"]:
            cur = d["projects"].get(d["placement"][key])
            if not (cur and cur.get("external") == group):
                return d        # the scientist put it somewhere (a project of theirs, the Inbox): theirs to keep
        if not path:
            d["placement"].pop(key, None)
            d["folder_of"].pop(key, None)
        else:
            (pid_ext, pname), rest = path[0], list(path[1:])
            pid = f"ext-{group}-{pid_ext}"
            p = d["projects"].get(pid)
            if p is None:
                order = max([q.get("sort_order", 0) for q in d["projects"].values()] + [-1]) + 1
                p = d["projects"][pid] = {"id": pid, "name": str(pname), "created_at": time.time(),
                                          "sort_order": order, "root_id": None, "external": group}
            p["name"] = str(pname)
            d["placement"][key] = pid
            folder = None
            if rest:
                first_id, first_name = rest[0]
                folder = self._external_folder(d, group, first_id, first_name, pid, None)
                if len(rest) > 1:
                    last_id = rest[-1][0]
                    name = " › ".join(str(n) for _, n in rest[1:])
                    folder = self._external_folder(d, group, last_id, name, pid, folder)
            if folder:
                d["folder_of"][key] = folder
            else:
                d["folder_of"].pop(key, None)
        self._drop_empty_external(d, group)
        if own:
            self.save(d)
        return d

    def mirror_many(self, items, group):
        """mirror() for [(key, path), ...], saved once."""
        d = self.sync()
        for key, path in items:
            self.mirror(key, group, path, d)
        self.save(d)
        return d

    @staticmethod
    def _external_folder(d, group, ext_id, name, project_id, parent):
        fid = f"ext-{group}-{ext_id}"
        f = d["folders"].get(fid)
        if f is None:
            f = d["folders"][fid] = {"id": fid, "name": "", "project_id": project_id, "parent": parent,
                                     "created_at": time.time(), "external": group}
        f.update({"name": str(name)[:80] or "Folder", "project_id": project_id, "parent": parent})
        return fid

    @staticmethod
    def _drop_empty_external(d, group):
        """Projects and folders made for `group` that nothing is placed in any more go."""
        used_folders = set(d["folder_of"].values())
        for fid, f in list(d["folders"].items()):
            if f.get("external") == group and fid not in used_folders and not any(
                    g.get("parent") == fid and g_id in used_folders for g_id, g in d["folders"].items()):
                del d["folders"][fid]
        used = set(d["placement"].values())
        for pid, p in list(d["projects"].items()):
            if p.get("external") == group and pid not in used:
                del d["projects"][pid]
                for fid, f in list(d["folders"].items()):
                    if f.get("project_id") == pid:
                        del d["folders"][fid]

    def reorder(self, ids):
        d = self.sync()
        known = [i for i in ids if i in d["projects"]]
        rest = sorted((p for p in d["projects"].values() if p["id"] not in known), key=lambda p: p.get("sort_order", 0))
        for k, pid in enumerate(known + [p["id"] for p in rest]):
            d["projects"][pid]["sort_order"] = k
        self.save(d)
        return d

    def rename(self, project_id, name):
        d = self.sync()
        if project_id not in d["projects"]:
            raise KeyError(project_id)
        name = name.strip() or d["projects"][project_id]["name"]
        if d["projects"][project_id].get("root_id"):
            self.library.update_root(d["projects"][project_id]["root_id"], label=name)   # the folder's name in the library
        d["projects"][project_id]["name"] = name
        self.save(d)
        return d
