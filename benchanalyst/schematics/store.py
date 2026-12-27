"""Saved schematics and lab styles, as JSON under <home>/schematics/ and <home>/schematic_styles/.

Each schematic keeps its spec and a short history of earlier specs (undo goes back one save at a time).

    list_all(home) -> [{slug, title, kind, style, updated}]
    create(home, spec) -> slug          get(home, slug) -> record        save(home, slug, spec) -> record
    undo(home, slug) -> record          delete(home, slug)
    styles(home) -> [style]             save_style(home, style) -> style        delete_style(home, key)
"""

import json
import time
import uuid
from pathlib import Path

from .spec import normalize, slug as slugify

HISTORY = 50


def _dir(home, sub="schematics"):
    d = Path(home) / sub
    d.mkdir(parents=True, exist_ok=True)
    return d


def _path(home, slug):
    s = slugify(slug, "")
    if not s or s != slug:
        raise KeyError(slug)
    return _dir(home) / f"{s}.json"


def _read(home, slug):
    p = _path(home, slug)
    if not p.exists():
        raise KeyError(slug)
    return json.loads(p.read_text())


def _write(home, slug, rec):
    p = _path(home, slug)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False))
    tmp.replace(p)


def list_all(home):
    out = []
    for p in sorted(_dir(home).glob("*.json"), key=lambda p: -p.stat().st_mtime):
        try:
            r = json.loads(p.read_text())
        except ValueError:
            continue
        sp = r.get("spec", {})
        out.append({"slug": p.stem, "title": sp.get("title") or "Untitled", "kind": sp.get("kind"),
                    "style": sp.get("style") if isinstance(sp.get("style"), str) else "custom",
                    "updated": r.get("updated")})
    return out


def create(home, spec):
    clean, _ = normalize(spec)
    base = slugify(clean.get("title") or clean["kind"], "schematic")[:24]
    slug = f"{base}-{uuid.uuid4().hex[:6]}"
    _write(home, slug, {"spec": clean, "history": [], "created": time.time(), "updated": time.time()})
    return slug


def get(home, slug):
    r = _read(home, slug)
    return {"slug": slug, "spec": r["spec"], "can_undo": bool(r.get("history")), "updated": r.get("updated")}


def save(home, slug, spec):
    r = _read(home, slug)
    clean, notes = normalize(spec)
    if clean != r["spec"]:
        r["history"] = (r.get("history") or [])[-(HISTORY - 1):] + [r["spec"]]
        r["spec"] = clean
        r["updated"] = time.time()
        _write(home, slug, r)
    return {**get(home, slug), "notes": notes}


def undo(home, slug):
    r = _read(home, slug)
    if not r.get("history"):
        raise ValueError("nothing to undo")
    r["spec"] = r["history"].pop()
    r["updated"] = time.time()
    _write(home, slug, r)
    return get(home, slug)


def delete(home, slug):
    p = _path(home, slug)
    if not p.exists():
        raise KeyError(slug)
    p.unlink()


def styles(home):
    out = []
    for p in sorted(_dir(home, "schematic_styles").glob("*.json")):
        try:
            out.append(json.loads(p.read_text()))
        except ValueError:
            continue
    return out


def save_style(home, style):
    key = style.get("key") or ("lab-" + slugify(style.get("name") or "style", "style"))
    if not key.startswith("lab-"):
        key = "lab-" + slugify(key, "style")
    style = {**style, "key": key}
    (_dir(home, "schematic_styles") / f"{slugify(key, 'style')}.json").write_text(json.dumps(style, indent=1))
    return style


def delete_style(home, key):
    p = _dir(home, "schematic_styles") / f"{slugify(key, 'style')}.json"
    if not p.exists():
        raise KeyError(key)
    p.unlink()


def style_by_key(home, key):
    return next((s for s in styles(home) if s.get("key") == key), None)
