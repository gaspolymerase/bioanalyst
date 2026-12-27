"""The lab's own element pool: SVG icons brought in from open libraries (Bioicons, NIH BioArt Source, Reactome's
icon library, SciDraw, Servier Medical Art) or drawn in-house, kept with their licence and attribution so a figure
can say where every element came from.

Imported icons are sanitized (no scripts, event handlers, external references or foreignObject), kept as files
under <home>/schematic_assets/, and join the element library (glyphs.register) in their own category. "recolor"
replaces the icon's fills with the style's colour for its role, so it follows a style change like a built-in glyph.

    LICENSES                                     the licences the import form offers, with what each allows
    import_svg(home, svg, name, label, license, source="", author="", url="", category="imported", role="neutral",
               recolor=False) -> entry
    entries(home) -> [entry]        remove(home, name)        load(home) -> count registered
    attributions(spec, home) -> [str]           the credit lines for the imported icons a spec uses
"""

import json
import re
import time
from pathlib import Path

from . import glyphs as G
from .svg import f

LICENSES = {
    "CC0-1.0": {"name": "CC0 (public domain)", "publish": True, "credit": False},
    "public-domain": {"name": "Public domain (e.g. NIH BioArt)", "publish": True, "credit": False},
    "CC-BY-4.0": {"name": "CC BY 4.0", "publish": True, "credit": True},
    "CC-BY-3.0": {"name": "CC BY 3.0 (Servier Medical Art)", "publish": True, "credit": True},
    "CC-BY-SA-4.0": {"name": "CC BY-SA 4.0", "publish": True, "credit": True},
    "MIT": {"name": "MIT", "publish": True, "credit": True},
    "CC-BY-NC-4.0": {"name": "CC BY-NC 4.0 (no commercial use)", "publish": False, "credit": True},
    "own": {"name": "Our own drawing", "publish": True, "credit": False},
}
MAX_BYTES = 400_000
_BAD = re.compile(r"<\s*(script|foreignObject|iframe|object|embed)\b.*?(</\s*\1\s*>|/>)", re.S | re.I)
_ON = re.compile(r"""\s+on[a-z]+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""", re.I)
_HREF = re.compile(r"""\s(?:xlink:)?href\s*=\s*("(?!#)[^"]*"|'(?!#)[^']*')""", re.I)


def _dir(home):
    d = Path(home) / "schematic_assets"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _manifest(home):
    p = _dir(home) / "manifest.json"
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return []


def _save_manifest(home, items):
    (_dir(home) / "manifest.json").write_text(json.dumps(items, indent=1))


def sanitize(svg):
    """(inner markup, viewBox) of an SVG, without anything that could run or fetch."""
    if len(svg.encode()) > MAX_BYTES:
        raise ValueError(f"the SVG is larger than {MAX_BYTES // 1000} kB")
    s = re.sub(r"<\?xml.*?\?>|<!DOCTYPE.*?>|<!--.*?-->", "", svg, flags=re.S)
    s = s.replace("<!ENTITY", "")
    s = _BAD.sub("", s)
    s = re.sub(r"<\s*(script|foreignObject)\b[^>]*>", "", s, flags=re.I)
    s = _ON.sub("", s)
    s = _HREF.sub("", s)
    s = re.sub(r"javascript:", "", s, flags=re.I)
    m = re.search(r"<svg\b([^>]*)>(.*)</svg>", s, re.S | re.I)
    if not m:
        raise ValueError("not an SVG file")
    attrs, inner = m.group(1), m.group(2)
    vb = re.search(r'viewBox\s*=\s*["\']([^"\']+)["\']', attrs)
    if vb:
        viewbox = vb.group(1).strip()
    else:
        w = re.search(r'width\s*=\s*["\']([\d.]+)', attrs)
        h = re.search(r'height\s*=\s*["\']([\d.]+)', attrs)
        if not (w and h):
            raise ValueError("the SVG has neither a viewBox nor a width and height")
        viewbox = f"0 0 {w.group(1)} {h.group(1)}"
    nums = [float(x) for x in re.split(r"[\s,]+", viewbox) if x]
    if len(nums) != 4 or nums[2] <= 0 or nums[3] <= 0:
        raise ValueError("the SVG's viewBox is not readable")
    return inner, nums


def _glyph_for(entry, inner, vb):
    aspect = vb[3] / vb[2]
    w = 30.0
    h = w * aspect
    if h > 40:
        h, w = 40.0, 40.0 / aspect

    def draw(p):
        body = inner
        if entry.get("recolor"):
            body = re.sub(r'fill\s*=\s*"(?!none)[^"]*"', f'fill="{p.color}"', body)
            body = re.sub(r"fill\s*:\s*(?!none)[^;\"']+", f"fill:{p.color}", body)
        p.out.append(f'<svg x="{f(p.x0)}" y="{f(p.y0)}" width="{f(p.w)}" height="{f(p.h)}" '
                     f'viewBox="{" ".join(f(v) for v in vb)}" preserveAspectRatio="xMidYMid meet" '
                     f'overflow="visible">{body}</svg>')
    g = G.Glyph(entry["name"], entry.get("category") or "imported", entry["label"], w, h,
                entry.get("role") or "neutral", draw, False, tuple(entry.get("aliases", [])))
    g.source = entry.get("source") or "imported"
    g.license = LICENSES.get(entry.get("license"), {}).get("name", entry.get("license", ""))
    g.extra = {"author": entry.get("author", ""), "url": entry.get("url", ""), "imported": True}
    return g


def import_svg(home, svg, name, label, license, source="", author="", url="", category="imported",
               role="neutral", recolor=False, aliases=()):
    if license not in LICENSES:
        raise ValueError(f"choose a licence: {', '.join(LICENSES)}")
    inner, vb = sanitize(svg)
    from .spec import slug
    key = "x_" + slug(name or label, "icon").replace("-", "_")
    if key in G.GLYPHS and not G.GLYPHS[key].extra.get("imported"):
        raise ValueError(f"'{key}' is a built-in element")
    clean = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{" ".join(f(v) for v in vb)}">{inner}</svg>'
    (_dir(home) / f"{key}.svg").write_text(clean)
    entry = {"name": key, "label": label or name, "license": license, "source": source, "author": author,
             "url": url, "category": category or "imported", "role": role, "recolor": bool(recolor),
             "aliases": [a for a in aliases if a], "imported_at": int(time.time()),
             "publishable": LICENSES[license]["publish"]}
    items = [e for e in _manifest(home) if e["name"] != key] + [entry]
    _save_manifest(home, items)
    G.register(_glyph_for(entry, inner, vb))
    if "imported" not in G.CATEGORIES:
        G.CATEGORIES["imported"] = "Imported icons"
    return entry


def entries(home):
    return _manifest(home)


def remove(home, name):
    items = _manifest(home)
    keep = [e for e in items if e["name"] != name]
    if len(keep) == len(items):
        raise KeyError(name)
    _save_manifest(home, keep)
    try:
        (_dir(home) / f"{name}.svg").unlink()
    except OSError:
        pass
    if name in G.GLYPHS and G.GLYPHS[name].extra.get("imported"):
        del G.GLYPHS[name]
        G._INDEX = None


def load(home):
    n = 0
    for e in _manifest(home):
        try:
            inner, vb = sanitize((_dir(home) / f"{e['name']}.svg").read_text())
        except (OSError, ValueError):
            continue
        G.register(_glyph_for(e, inner, vb))
        n += 1
    if n:
        G.CATEGORIES.setdefault("imported", "Imported icons")
    return n


def attributions(spec, home):
    used = set()

    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k in ("glyph", "type") and isinstance(x, str):
                    used.add(x)
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(spec)
    out = []
    for e in _manifest(home):
        if e["name"] in used and LICENSES.get(e["license"], {}).get("credit"):
            who = f" by {e['author']}" if e.get("author") else ""
            src = f", {e['source']}" if e.get("source") else ""
            warn = "" if LICENSES[e["license"]]["publish"] else \
                " - not for a journal that publishes under a commercial licence: ask the author or redraw it"
            out.append(f"{e['label']}{who}{src}, {LICENSES[e['license']]['name']}"
                       + (f" ({e['url']})" if e.get("url") else "") + warn)
    return out
