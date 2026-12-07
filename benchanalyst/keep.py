"""“Use this next time?”: what a change the scientist accepted can be kept as, and the lab's log of kept choices.

Nothing is kept silently. After a change is accepted (a figure's format, palette, "Show data as", error bars or "ns"; a
flow gate or another assay's adjustment; a column added or renamed on the labeling sheet; an "always ..." message in
the composer), the app asks with a small card, and offer(change) says what that change may be kept as:

    only           only this analysis (the card closes; nothing is written)
    lab_default    a lab setting (settings.SCHEMA), written to the lab's settings as the Settings page writes it. Only
                   for real settings: a gate's threshold is this data's, so a gate never becomes a lab default
    workflow       a saved workflow (workflows.py): a new one from this analysis, or an update of one: its steps and
                   gates ("steps"), its figure page ("figure_page"), or its sheet's sample columns ("sheet")

Every choice kept is logged (who, when, from which analysis, old -> new) in <home>/kept_choices.json; Undo puts the old
value back (for a workflow: the file from before the change, or no file when it was new). Settings › Lab lists them.

    offer(change, lab, workflows, run_assays) -> {title, what, options}
    settings_from_changes(changes) -> [(key, value)]      the lab settings an adjustment's changes map to
    set_lab_default(home, key, value, ...) -> entry       undo(home, entry_id, workflows) -> entry
    KeptLog(home).entries()
"""

import getpass
import json
import threading
import time
import uuid
from pathlib import Path

from . import settings as sett

TITLE = "Use this next time?"
FIG_KEYS = {"preset": "figures.journal", "palette": "figures.palette", "show_as": "figures.show_as",
            "error": "figures.error", "show_ns": "figures.show_ns"}
FIG_WORDS = {"preset": "Format", "palette": "Palette", "show_as": "Show data as", "error": "Error bars",
             "show_ns": "“ns” on brackets"}
_LOCK = threading.RLock()


def who():
    try:
        return getpass.getuser() or "scientist"
    except Exception:  # noqa: BLE001 - no login name (a service account): still recorded
        return "scientist"


# ------------------------------------------------------------------ the lab log of kept choices
class KeptLog:
    def __init__(self, home):
        self.path = Path(home).expanduser() / "kept_choices.json"

    def entries(self):
        try:
            got = json.loads(self.path.read_text())
            return got if isinstance(got, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self, items):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f".{self.path.name}.tmp")
        tmp.write_text(json.dumps(items, indent=1, default=str))
        tmp.replace(self.path)

    def add(self, **rec):
        with _LOCK:
            items = self.entries()
            e = {"id": uuid.uuid4().hex[:10], "t": round(time.time(), 2), "who": rec.pop("who", None) or who(),
                 "undone": None, **rec}
            items.append(e)
            self._save(items[-500:])
            return e

    def get(self, eid):
        e = next((x for x in self.entries() if x.get("id") == eid), None)
        if e is None:
            raise KeyError(eid)
        return e

    def update(self, eid, **fields):
        with _LOCK:
            items = self.entries()
            for x in items:
                if x.get("id") == eid:
                    x.update(fields)
                    self._save(items)
                    return x
        raise KeyError(eid)


def _lab(home):
    return sett.load(Path(home).expanduser() / "settings.json")


def set_lab_default(home, key, value, *, source="", run=None, analysis=None, analysis_name=None, who_=None):
    """Write one lab setting (checked against the schema; None clears it) and log it. Returns the log entry."""
    s = sett.BY_KEY.get(key)
    if s is None:
        raise sett.SettingError(f"unknown setting {key!r}")
    new = sett.coerce(key, value)
    with _LOCK:
        vals = _lab(home)
        old = vals.get(key)
        if new is None:
            vals.pop(key, None)
        else:
            vals[key] = new
        sett.save(Path(home).expanduser() / "settings.json", vals)
    ow, nw = sett.value_words(key, old), sett.value_words(key, new)
    return KeptLog(home).add(kind="lab_default", key=key, label=s.label, assay=s.assay, old=old, new=new,
                             old_words=ow, new_words=nw, what=f"{s.label}: {ow} → {nw}", source=source, run=run,
                             analysis=analysis, analysis_name=analysis_name, who=who_)


def log_workflow(home, kind, wf, path, backup, *, source="", run=None, analysis=None, analysis_name=None, what=""):
    """A workflow saved or updated from a kept choice, logged with the file from before (for Undo)."""
    return KeptLog(home).add(kind=kind, workflow=wf.get("slug"), workflow_name=wf.get("name"), path=str(path),
                             backup=str(backup) if backup else None, what=what, source=source, run=run,
                             analysis=analysis, analysis_name=analysis_name)


def undo(home, eid, workflows=None):
    """Put back what a kept choice replaced: the old lab setting, or the workflow file from before (none: removed)."""
    log = KeptLog(home)
    e = log.get(eid)
    if e.get("undone"):
        raise ValueError("this choice was already undone")
    note = ""
    if e["kind"] == "lab_default":
        with _LOCK:
            vals = _lab(home)
            if vals.get(e["key"]) != e.get("new"):
                note = f"{e['label']} had changed since ({sett.value_words(e['key'], vals.get(e['key']))}); "
            if e.get("old") is None:
                vals.pop(e["key"], None)
            else:
                vals[e["key"]] = e["old"]
            sett.save(Path(home).expanduser() / "settings.json", vals)
        note += f"{e['label']} is {sett.value_words(e['key'], e.get('old'))} again"
    else:
        from .workflows import Workflows
        res = (workflows or Workflows(home)).restore(e["path"], e.get("backup"))
        note = {"restored": f"“{e.get('workflow_name')}” is as it was before",
                "removed": f"“{e.get('workflow_name')}” removed (it was new)",
                "gone": f"“{e.get('workflow_name')}” no longer exists"}[res]
    return log.update(eid, undone={"t": round(time.time(), 2), "who": who(), "note": note})


# ------------------------------------------------------------------ what a change can be kept as
def settings_from_changes(changes):
    """[(key, value)] of the lab settings an adjustment's regate changes name (qPCR method and reference genes, IC50
    definition, standard-curve model, marker thresholds, flat-field, blot background, arcsinh cofactor). Gates,
    excluded wells, lanes and band boxes are this data's: none of them is a lab setting."""
    out, markers = [], {}
    for c in changes or []:
        k = c.get("kind")
        if k == "qpcr_method":
            out.append(("qpcr.method", c.get("method")))
        elif k == "qpcr_reference_genes" and c.get("genes"):
            out.append(("qpcr.reference_genes", ", ".join(str(g) for g in c["genes"])))
        elif k == "plate_ic50":
            out.append(("platereader.ic50_type", c.get("ic50")))
        elif k == "plate_model" and c.get("model") in sett.BY_KEY["platereader.protein_model"].choices:
            out.append(("platereader.protein_model", c.get("model")))
        elif k == "cells_threshold" and isinstance(c.get("threshold"), (int, float)):
            markers[str(c.get("target"))] = c["threshold"]
        elif k == "cells_flatfield" and c.get("flatfield") is not None:
            out.append(("ihc.flatfield", "on" if c["flatfield"] else "off"))
        elif k == "blot_background" and c.get("method"):
            out.append(("wb.background", c["method"]))
            for a, key in (("radius_px", "wb.rolling_ball_radius_px"), ("border_px", "wb.border_px"),
                           ("border_segments", "wb.border_segments")):
                if c.get(a) is not None:
                    out.append((key, c[a]))
        elif k == "scrna_process":
            for a, v in (c.get("process") or {}).items():
                if f"scrna.{a}" in sett.BY_KEY:
                    out.append((f"scrna.{a}", v))
        elif k == "scrna_filter":
            for a, v in (c.get("filter") or {}).items():
                if f"scrna.{a}" in sett.BY_KEY and v is not None:
                    out.append((f"scrna.{a}", v))
        elif c.get("cofactor") is not None:
            out.append(("flow.transform_cofactor", c["cofactor"]))
    if markers:
        out.append(("ihc.marker_threshold", json.dumps(markers)))
    good, seen = [], set()
    for key, v in out:
        try:
            cv = sett.coerce(key, v)
        except sett.SettingError:
            continue
        if cv is not None and key not in seen:
            seen.add(key)
            good.append((key, cv))
    return good


def _default_option(key, value, lab, detail=None):
    s = sett.BY_KEY[key]
    vw = sett.value_words(key, value)
    same = (lab or {}).get(key) == value
    where = "New figures" if s.assay == "figures" else "New analyses"
    return {"id": f"lab_default:{key}", "kind": "lab_default", "key": key, "value": value, "same": same,
            "label": "Already the lab default" if same else "Lab default",
            "title": f"{s.label}: {vw}", "old_words": sett.value_words(key, (lab or {}).get(key)), "new_words": vw,
            "detail": detail or f"{where} use {vw} ({s.label}, Settings)."}


def _wf_rows(workflows, run_assays):
    rows = []
    for w in workflows or []:
        common = bool(set(w.get("assays") or []) & set(run_assays or [])) if run_assays else True
        rows.append({"slug": w["slug"], "name": w["name"], "assays": w.get("assays") or [], "matches": common,
                     "shared": bool(w.get("shared")), "figure_page": w.get("figure_page")})
    rows.sort(key=lambda r: (not r["matches"], r["name"].lower()))
    return rows


def figure_words(field, value):
    """'Palette: Tol muted' for a figure change."""
    from . import figstyle as FS
    if field == "preset":
        v = FS.preset(value)["name"] + " format"
    elif field == "palette":
        v = (FS.PALETTES.get(value) or {}).get("name", value)
    elif field == "show_as":
        from . import figcharts
        v = figcharts.label(value) or "automatic"
    elif field == "error":
        v = {"sd": "SD", "sem": "SEM", "ci95": "95% CI"}.get(value, value)
    else:
        v = "shown" if value else "left out"
    return f"{FIG_WORDS.get(field, field)}: {v}"


def offer(change, lab=None, workflows=(), run_assays=()):
    """The card for one accepted change: {title, what, options}. change: {kind: figure, field, value} | {kind: gates |
    adjust, changes} | {kind: labeling, add: [...], renamed: {old: new}} | {kind: setting, key, value} | {kind:
    workflow_steps, slug}: a finished analysis run from a workflow that has no steps yet, whose steps it can take."""
    kind = (change or {}).get("kind")
    only = {"id": "only", "kind": "only", "label": "Only this analysis"}
    opts, what = [only], ""
    wfs = _wf_rows(workflows, run_assays)
    matching = [w for w in wfs if w["matches"]]
    if kind == "figure":
        field, value = change.get("field"), change.get("value")
        if field not in FIG_KEYS:
            raise ValueError(f"no lab setting for the figure's {field!r}")
        what = figure_words(field, value)
        if value not in (None, "", "auto"):
            try:
                opts.append(_default_option(FIG_KEYS[field], sett.coerce(FIG_KEYS[field], value), lab))
            except sett.SettingError:
                pass
        opts.append({"id": "workflow", "kind": "workflow", "mode": "choose", "label": "Add to a workflow…",
                     "parts": ["figure_page"], "workflows": matching or wfs, "allow_new": True,
                     "detail": "The workflow keeps this figure page; analyses run from it start from this look."})
    elif kind in ("gates", "adjust"):
        defaults = settings_from_changes(change.get("changes"))
        n = len(change.get("changes") or [])
        if kind == "gates":
            what = f"{n} gate change{'s' if n != 1 else ''}" + (f" ({change['label']})" if change.get("label") else "")
        else:
            named = [f"{sett.BY_KEY[k].label}: {sett.value_words(k, v)}" for k, v in defaults]
            rest = n - len({c.get("kind") for c in change.get("changes") or [] if settings_from_changes([c])})
            what = "; ".join(named) if named else f"{n} adjustment{'s' if n != 1 else ''}"
            if named and rest > 0:
                what += f" (and {rest} change{'s' if rest != 1 else ''} of this data's own)"
        for key, v in defaults:
            o = _default_option(key, v, lab)
            o["label"] = "Already the lab default" if o["same"] else f"Lab default: {sett.BY_KEY[key].label} {o['new_words']}"
            opts.append(o)
        noun = "gates" if kind == "gates" else "settings"
        opts.append({"id": "workflow:new", "kind": "workflow", "mode": "new", "parts": ["steps", "figure_page"],
                     "label": f"Save as a workflow with these {noun}",
                     "detail": f"The workflow keeps these {noun}, the steps and the figure page."})
        for w in matching[:3]:
            opts.append({"id": f"workflow:update:{w['slug']}", "kind": "workflow", "mode": "update", "slug": w["slug"],
                         "parts": ["steps", "figure_page"], "label": f"Update workflow “{w['name']}”",
                         "detail": f"Its steps take these {noun}; the old version is kept for Undo."})
        if not defaults and kind == "gates":
            opts[0]["detail"] = "A gate belongs to this data, so it is never a lab default."
    elif kind == "labeling":
        add = [str(c) for c in change.get("add") or []]
        ren = {str(a): str(b) for a, b in (change.get("renamed") or {}).items()}
        bits = [f"column “{c}” added" for c in add] + [f"“{a}” renamed “{b}”" for a, b in ren.items()]
        what = "; ".join(bits)[:1].upper() + "; ".join(bits)[1:] if bits else "Sheet columns"
        word = "this column" if len(add) + len(ren) == 1 else "these columns"
        for w in (matching or wfs)[:3]:
            opts.append({"id": f"workflow:sheet:{w['slug']}", "kind": "workflow", "mode": "sheet", "slug": w["slug"],
                         "add": add, "renamed": ren, "label": f"Add {word} to the sheet template of “{w['name']}”",
                         "detail": "Analyses run from the workflow ask for this column."})
        opts.append({"id": "workflow:new", "kind": "workflow", "mode": "new", "parts": ["steps", "figure_page"],
                     "add": add, "renamed": ren, "label": "Save as a workflow with this sheet",
                     "detail": "A new workflow from this analysis, its sheet template with these columns."})
    elif kind == "setting":
        key, value = change.get("key"), change.get("value")
        if key not in sett.BY_KEY:
            raise ValueError(f"unknown setting {key!r}")
        what = f"{sett.BY_KEY[key].label}: {sett.value_words(key, value)}"
        opts.append(_default_option(key, sett.coerce(key, value), lab))
    elif kind == "workflow_steps":
        # a finished analysis started from a workflow saved on the start sheet, which has no steps yet
        w = next((x for x in wfs if x["slug"] == change.get("slug")), None)
        if w is None:
            raise ValueError("that workflow no longer exists")
        pending = next((x.get("steps_pending") for x in workflows or [] if x.get("slug") == w["slug"]), False)
        if not pending:
            raise ValueError(f"the workflow “{w['name']}” has its steps already")
        what = f"“{w['name']}” has no steps yet: they come from the first analysis run with it"
        only["label"] = "Not now"
        opts.append({"id": f"workflow:update:{w['slug']}", "kind": "workflow", "mode": "update", "slug": w["slug"],
                     "parts": ["steps"], "label": f"Save this analysis's steps into workflow “{w['name']}”",
                     "detail": "The workflow takes this analysis's steps, gates and settings; its question and sheet "
                               "stay. The workflow from before is kept for Undo."})
    else:
        raise ValueError(f"nothing to keep for a {kind!r} change")
    return {"title": TITLE, "what": what, "kind": kind, "options": opts, "change": change}
