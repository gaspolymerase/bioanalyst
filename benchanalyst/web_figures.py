"""The figure system's endpoints (REDESIGN §3.5): journal presets, layouts, "match an example figure" and lab styles.
Registered from web.py's create_app in a few lines; the Figures editor's own endpoints (figure-editor, figure-edits,
undo, redo, export) stay in web.py and get the extra state from extend_state().

    GET  /api/figure-system                         presets, palettes, "Show data as" forms, details
    GET  /api/runs/{id}/figure-layouts              the layout gallery for this analysis (fit, missing slots)
    POST /api/runs/{id}/figure-layout               {layout}: arrange the page in that layout (a new edit version)
    POST /api/runs/{id}/figure-layout/from-example  {grid, apply}: an example figure's rows of panels for this
                                                    analysis (preview, then apply)
    POST /api/figure-match                          an image (raw bytes or {image: data URL}): the found card
    POST /api/runs/{id}/figure-match/apply          {card, scope, save_as}: apply a confirmed card
    GET  /api/figure-styles                         the lab's styles (its own, then shared ones), with provenance
    POST /api/runs/{id}/figure-styles               {name, scope, include_format, share_root}: save this look
    PUT  /api/figure-styles/{slug}                  {name}: rename        DELETE /api/figure-styles/{slug}
    POST /api/runs/{id}/figure-styles/{slug}/apply  {scope}: apply a lab style to every panel or one (an edit version)
    POST /api/runs/{id}/figure-copy                 {panel | null}: the PNG (300 dpi) and SVG to put on the clipboard
    GET  /api/runs/{id}/figure-copy/{panel}/data.tsv  the stored values the panel draws, tab-separated ("Copy data")
"""

import base64
import json
import re
import time
from pathlib import Path

from fastapi import HTTPException, Request
from pydantic import BaseModel

from . import figedits as FE
from . import figlayouts as FL
from . import figmatch as FM
from . import figstyle as FS

MAX_IMAGE = 8 * 1024 * 1024


class LayoutBody(BaseModel):
    layout: str


class GridBody(BaseModel):
    grid: dict                       # the match card's "layout" (figgrid.detect): rows and relative widths
    apply: bool = False              # False: the preview only


class MatchApplyBody(BaseModel):
    card: dict
    scope: str = "*"                 # "*": every panel; else a panel id
    save_as: str | None = None       # also keep it as a lab style under this name


class StyleSaveBody(BaseModel):
    name: str
    scope: str = "*"                 # the look of the whole figure, or of one panel
    include_format: bool = False
    share_root: str | None = None    # a library root: shared in its BenchAnalyst/figure_styles/


class StyleRenameBody(BaseModel):
    name: str


class StyleApplyBody(BaseModel):
    scope: str = "*"


class CopyBody(BaseModel):
    panel: str | None = None         # None: the whole figure page


def system():
    from . import figcharts
    return {"presets": FS.presets_public(), "default_preset": FS.DEFAULT_PRESET, "palettes": FS.palette_info(),
            "categorical": FS.CATEGORICAL, "continuous": FS.CONTINUOUS, "diverging": FS.DIVERGING,
            "palette_groups": [{"key": k, "name": n} for k, n in FS.PALETTE_GROUPS],
            "forms": [{"key": k, **FS.FORMS[k]} for k in FS.FORM_ORDER], "details": FS.DETAILS,
            "charts": figcharts.public(), "boards": FL.BOARDS}


def _svg_numbers(text):
    from . import figures as F
    sizes = F.svg_font_sizes(text)
    strokes = [float(x) for x in re.findall(r"stroke-width:\s*([\d.]+)", text)]
    return sizes, strokes


def preset_rows(out, meta, page, edits):
    """The figure check rows of the journal preset (figstyle.preset_checks) for the page as shown."""
    p = FS.preset(page.get("preset"))
    sizes, strokes = [], []
    for c in page["cells"]:
        f = Path(out) / c["rel"] / f"{c['id']}.svg"
        if f.exists():
            s, w = _svg_numbers(f.read_text())
            sizes += s
            strokes += w
    letters = [c.get("letter") or "" for c in page["cells"]]
    pal = (edits or {}).get("palette") or meta["style"].get("palette")
    by = {x["id"]: x for x in meta["panels"]}
    pm = [{"letter": c.get("letter"), "checks": (by.get(c["id"]) or {}).get("checks") or []} for c in page["cells"]]
    rows = FS.preset_checks(p, page, sizes, strokes, letters, pal, pm)
    st = meta["style"]
    asked = st.get("font_size_asked")
    if asked and abs(float(asked) - float(st.get("font_size") or asked)) > 0.05:
        rows.insert(0, {"ok": False, "key": "text", "text": f"Text size {asked:g} pt kept at {st['font_size']:g} pt: "
                        f"the {p['name']} format allows {p['text']['min']:g}–{p['text']['max']:g} pt (the format wins)"})
    mt = (edits or {}).get("match") or {}
    for n in mt.get("notes") or []:
        rows.append({"ok": True, "key": "match", "text": f"Style “{mt['style_name']}”: {n}" if mt.get("style_name")
                     else f"Matched style: {n}"})
    det = (edits or {}).get("details") or {}
    if any((d or {}).get("grid") == "y" for d in det.values()) and p["key"] in ("nature", "sciadv"):
        rows.append({"ok": False, "key": "grid", "text": f"The {p['name']} format asks for no gridlines ({p.get('rules_from')}'s rules)"})
    info = FS.PALETTES.get(FS.palette_key(pal)) or {}
    n_groups = len(meta.get("groups") or [])
    if info.get("colors") and n_groups > len(info["colors"]):
        rows.append({"ok": False, "key": "palette_size",
                     "text": f"{info['name']} has {len(info['colors'])} colours for {n_groups} groups: colours repeat, "
                             "so two groups share one; choose a palette with more colours"})
    return rows


def workflow_rows(out):
    """Figure check rows for a run whose figures started from a workflow's page (workflows.apply_figure_page)."""
    try:
        rec = json.loads((Path(out) / "final_figures" / "workflow_page.json").read_text())
    except (OSError, json.JSONDecodeError):
        return []
    if rec.get("error"):
        return [{"ok": False, "warn": True, "key": "workflow",
                 "text": f"The figure page of the workflow “{rec.get('workflow')}” could not be applied: {rec['error']}"}]
    rows = [{"ok": True, "key": "workflow", "text": f"Started from the figure page of the workflow “{rec.get('workflow')}”"
             + (f" ({rec['summary']})" if rec.get("summary") else "")}]
    rows += [{"ok": not n.endswith("skipped"), "warn": n.endswith("skipped"), "key": "workflow", "text": f"Workflow page: {n}"}
             for n in rec.get("notes") or []]
    return rows


def extend_state(state, out, meta, edits, styles=None):
    """The Figures editor's state with the figure system: presets, palettes, forms per panel, the layout gallery,
    the journal preset's figure check and the lab styles."""
    page = state["page"]
    by = {p["id"]: p for p in meta["panels"]}
    for p in state["panels"]:
        src = by.get(p["id"]) or {}
        p["meta"] = src.get("meta") or {}
        p["optional"] = bool(src.get("optional"))
        p["checks"] = src.get("checks") or []
    pal_key = FS.palette_key((edits or {}).get("palette") or meta["style"].get("palette"))
    base = FS.palette_colors(pal_key)
    for i, s in enumerate(state.get("series") or []):
        s["default"] = base[i % len(base)]
    state["palette"] = base
    state["palette_key"] = pal_key
    state["continuous_key"] = FS.palette_key((edits or {}).get("continuous") or meta["style"].get("continuous"),
                                             "continuous")
    state["diverging_key"] = FS.palette_key((edits or {}).get("diverging"), "diverging")
    used = {(p.get("meta") or {}).get("map") for p in meta["panels"] if p["id"] in set(meta.get("shown") or [])}
    state["maps_used"] = sorted(x for x in used if x)            # which kinds of colour map the shown panels draw
    state["n_groups"] = len(meta.get("groups") or [])
    state["system"] = system()
    state["preset"] = FS.preset_public(page.get("preset"))
    state["text_size"] = meta["style"].get("font_size")
    state["text_size_asked"] = meta["style"].get("font_size_asked")
    state["min_pt"] = max(FE.MIN_PT, FS.text_limits(FS.preset(page.get("preset")))[0])   # figedits' floor
    try:
        state["layouts"] = FL.gallery(meta)
    except Exception as e:  # noqa: BLE001 - the gallery must not take the editor down
        state["layouts"] = []
        state.setdefault("warnings", []).append(f"Layouts unavailable: {e}")
    state["check"] = list(state.get("check") or []) + preset_rows(out, meta, page, edits) + workflow_rows(out)
    state["styles"] = styles if styles is not None else list_styles(Path(out).resolve().parent.parent)
    state["lab_style"] = (edits or {}).get("lab_style")
    return state


# ------------------------------------------------------------------ lab styles
# A lab style is a figure's look kept by name: from the match card (its card, applied again through figmatch), or saved
# from the inspector ("Save this look as a lab style": palette, colours by group name, "Show data as", details and,
# when asked, the format). Kept in <home>/figure_styles/<slug>.json, or shared through a library root's
# BenchAnalyst/figure_styles/ folder. Applying one is a normal figure edit (a new version; undo takes it back).
def _styles_dir(home):
    return Path(home) / "figure_styles"


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:40] or "style"


def _style_row(p, s, shared):
    frm = s.get("from") or {}
    kind = s.get("kind") or ("match" if s.get("card") else "look")
    prov = ("from the match card" if kind == "match" else
            f"saved from {frm['analysis']}" if frm.get("analysis") else "saved from a figure")
    return {"slug": p.stem, "name": s.get("name") or p.stem, "palette": s.get("palette"),
            "chart_type": s.get("chart_type"), "created": s.get("created"), "kind": kind, "provenance": prov,
            "show_as": s.get("show_as"), "details": s.get("details"), "colors": s.get("colors") or {},
            "preset": s.get("preset"), "shared": shared, "path": str(p)}


def list_styles(home, extra_dirs=()):
    """The lab's styles (its own first, then those shared in library roots), with where each came from."""
    out, seen = [], set()
    for i, d in enumerate([_styles_dir(home), *[Path(x) for x in extra_dirs]]):
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.json")):
            try:
                s = json.loads(p.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            if p.stem in seen:
                continue
            seen.add(p.stem)
            out.append(_style_row(p, s, i > 0))
    return out + FS.builtin_styles()                 # the built-in styles (from the example figures), marked builtin


def _free_slug(d, name, keep=None):
    base = _slug(name)
    slug, k = base, 2
    while (d / f"{slug}.json").exists() and slug != keep:
        slug, k = f"{base[:36]}-{k}", k + 1
    return slug


def save_style(home, name, card, edits, source=None):
    """A matched style kept by name (the match card's "Save as a lab style")."""
    d = _styles_dir(home)
    d.mkdir(parents=True, exist_ok=True)
    slug = _slug(name)
    rec = {"name": str(name)[:60], "kind": "match", "card": card, "palette": edits.get("palette"),
           "chart_type": (card.get("chart_type") or {}).get("value"), "show_as": edits.get("show_as"),
           "details": (edits.get("details") or {}).get("*"), "colors": edits.get("colors"),
           "created": round(time.time(), 1), "from": source or {}}
    (d / f"{slug}.json").write_text(json.dumps(rec, indent=1))
    return slug


def look_of(edits, style, scope="*", include_format=False):
    """The look of a figure (its edit set and drawn style) as a lab style: palette, colours by group name, "Show data
    as" and details (the panel's own over the figure's when scope is a panel) and, when asked, the format."""
    ed = FE.normalize(edits)
    det = dict((ed["details"] or {}).get("*") or {})
    if scope != "*":
        det.update((ed["details"] or {}).get(scope) or {})
    sa = (ed["show_as"] or {}).get(scope) if scope != "*" else None
    sa = sa or (ed["show_as"] or {}).get("*")
    return {"palette": FS.palette_key(ed["palette"] or (style or {}).get("palette")), "colors": dict(ed["colors"] or {}),
            "show_as": sa, "details": det or None,
            "preset": (ed["preset"] or (style or {}).get("preset")) if include_format else None,
            "chart_type": sa}


def save_look(home, name, look, source=None, folder=None):
    """A figure's look kept as a lab style (the inspector's "Save this look as a lab style"); returns its slug."""
    if not str(name or "").strip():
        raise ValueError("give the lab style a name")
    d = Path(folder) if folder else _styles_dir(home)
    d.mkdir(parents=True, exist_ok=True)
    slug = _free_slug(d, name)
    rec = {"name": str(name).strip()[:60], "kind": "look", "v": 1, **look, "created": round(time.time(), 1),
           "from": source or {}}
    (d / f"{slug}.json").write_text(json.dumps(rec, indent=1))
    return slug


def look_edits(rec, edits, scope="*"):
    """The edit set with a saved look applied: to every panel ("*"), or its "Show data as" and details to one panel.
    The palette and the colours by group name are the figure's (one colour per group in every panel)."""
    ed = FE.normalize(edits)
    if rec.get("palette"):
        ed["palette"] = rec["palette"]
        ed["colors"] = {}
    if rec.get("colors"):
        ed["colors"] = dict(rec["colors"])
    if rec.get("preset") and scope == "*":
        ed["preset"] = rec["preset"]
    sa, det = dict(ed["show_as"] or {}), dict(ed["details"] or {})
    if rec.get("show_as"):
        if scope == "*":
            sa = {"*": rec["show_as"]}
        else:
            sa[scope] = rec["show_as"]
    if rec.get("details"):
        if scope == "*":
            det = {"*": dict(rec["details"])}
        else:
            det[scope] = {**(det.get(scope) or {}), **rec["details"]}
    ed["show_as"], ed["details"] = sa, det
    return ed


def _image_bytes(raw, ctype):
    if "json" in (ctype or ""):
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HTTPException(400, "send an image, or {image: data URL}") from None
        data = str(body.get("image") or "")
        m = re.match(r"^data:image/[a-z+.-]+;base64,(.+)$", data, re.S)
        if not m:
            raise HTTPException(400, "image must be a data URL (data:image/png;base64,...)")
        try:
            return base64.b64decode(m.group(1), validate=False)
        except ValueError:
            raise HTTPException(400, "the image data is not base64") from None
    return raw


def register(app, *, job_or_404, final_figures, editor_state, home, shared_style_dirs=lambda: [],
             share_roots=lambda: []):
    """Add the figure system's routes to the app."""

    def _save_and_redraw(jid, edits, summary, warnings=()):
        from . import figspec
        from . import figures as F
        out = job_or_404(jid).out_dir
        m = final_figures(jid)
        cols = figspec.sample_colors(out)
        try:
            clean, warn = FE.validate(edits, {p["id"]: p for p in m["panels"]}, series=cols["order"], style=m["style"])
        except FE.Refused as e:
            raise HTTPException(400, str(e)) from None
        FE.save(out, clean, summary)
        F.build(out)
        return editor_state(jid, list(warnings) + list(warn))

    @app.get("/api/figure-system")
    def figure_system():
        return system()

    # copying a figure (figcopy.py): the page or one panel as the figure system drew it, and the table behind a panel
    @app.post("/api/runs/{jid}/figure-copy")
    def figure_copy(jid: str, body: CopyBody | None = None):
        from . import figcopy
        out = job_or_404(jid).out_dir
        m = final_figures(jid)
        try:
            r = figcopy.copy_files(out, (body.panel if body else None) or None, m)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        r["urls"] = {k: f"/runs/{jid}/files/{r[k]}" for k in ("png", "svg") if r.get(k)}
        if r.get("panel"):
            r["data_url"] = f"/api/runs/{jid}/figure-copy/{r['panel']}/data.tsv"
        return r

    @app.get("/api/runs/{jid}/figure-copy/{pid}/data.tsv")
    def figure_copy_data(jid: str, pid: str):
        from fastapi.responses import PlainTextResponse

        from . import figcopy
        out = job_or_404(jid).out_dir
        got = figcopy.panel_table(out, pid, final_figures(jid))
        if not got:
            raise HTTPException(404, "this panel draws no table of values (an image or a blot): nothing to copy as data")
        cols, rows, what = got
        return PlainTextResponse(figcopy.tsv(cols, rows), media_type="text/tab-separated-values; charset=utf-8",
                                 headers={"X-Rows": str(len(rows)), "X-What": what.encode("ascii", "replace").decode()})

    @app.get("/api/runs/{jid}/figure-layouts")
    def figure_layouts(jid: str):
        m = final_figures(jid)
        return {"layouts": FL.gallery(m), "boards": {b: FL.BOARDS[b] for b in FL.boards_of(m)}}

    @app.post("/api/runs/{jid}/figure-layout")
    def figure_layout(jid: str, body: LayoutBody):
        out = job_or_404(jid).out_dir
        m = final_figures(jid)
        ed = FE.load(out)
        try:
            new = FL.apply(m, body.layout, ed, ed.get("preset") or m.get("preset"))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        L = FL.BY_ID[body.layout]
        miss = [x["text"] for x in (new["layout"].get("missing") or [])]
        return _save_and_redraw(jid, new, f"Layout {L['board']} {L['letter']}: {L['name']}",
                                [f"Not filled: {t}" for t in miss])

    @app.post("/api/runs/{jid}/figure-layout/from-example")
    def figure_layout_from_example(jid: str, body: GridBody):
        out = job_or_404(jid).out_dir
        m = final_figures(jid)
        ed = FE.load(out)
        try:
            new, preview = FL.from_grid(m, body.grid, ed, ed.get("preset") or m.get("preset"))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        if not body.apply:
            return {"preview": preview}
        st = _save_and_redraw(jid, new, f"Layout from an example figure: {preview['text']}")
        st["layout_preview"] = preview
        return st

    @app.post("/api/figure-match")
    async def figure_match(request: Request):
        raw = await request.body()
        if len(raw) > MAX_IMAGE * 1.4:
            raise HTTPException(413, "the image is larger than 8 MB")
        data = _image_bytes(raw, request.headers.get("content-type"))
        if not data:
            raise HTTPException(400, "no image")
        try:
            return {"card": FM.analyze(data)}
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/runs/{jid}/figure-match/apply")
    def figure_match_apply(jid: str, body: MatchApplyBody):
        from . import figspec
        out = job_or_404(jid).out_dir
        m = final_figures(jid)
        ed = FE.load(out)
        groups = figspec.sample_colors(out)["order"]
        scope = body.scope if body.scope == "*" or any(p["id"] == body.scope for p in m["panels"]) else "*"
        new, notes = FM.to_edits(body.card, ed, scope, groups, ed.get("preset") or m.get("preset"))
        if body.save_as:
            save_style(home, body.save_as, body.card, new, {"run": jid, "analysis": job_or_404(jid).title})
            notes = notes + [f"saved as the lab style “{body.save_as}”"]
        st = _save_and_redraw(jid, new, "Matched an example figure" + ("" if scope == "*" else f" ({scope})"))
        st["match_notes"] = notes
        return st

    def styles_now():
        return list_styles(home, shared_style_dirs())

    app.state.lab_styles = styles_now

    def style_path(slug):
        slug = re.sub(r"[^a-z0-9-]", "", slug)
        for d in [_styles_dir(home), *shared_style_dirs()]:
            p = Path(d) / f"{slug}.json"
            if p.exists():
                return p
        raise HTTPException(404, "no such lab style")

    @app.get("/api/figure-styles")
    def figure_styles():
        return {"styles": styles_now()}

    @app.post("/api/runs/{jid}/figure-styles")
    def figure_style_save(jid: str, body: StyleSaveBody):
        """Save this figure's look as a lab style (palette, colours by group, "Show data as", details, optionally the
        format), from the current edit set; shared in a library root when asked."""
        out = job_or_404(jid).out_dir
        m = final_figures(jid)
        scope = body.scope if body.scope == "*" or any(p["id"] == body.scope for p in m["panels"]) else "*"
        folder = None
        if body.share_root:
            r = next((r for r in share_roots() if r["id"] == body.share_root), None)
            if r is None:
                raise HTTPException(400, "that library folder is not available")
            folder = Path(r["path"]) / "BenchAnalyst" / "figure_styles"
        run_name = (job_or_404(jid).title or jid)
        try:
            slug = save_look(home, body.name, look_of(FE.load(out), m["style"], scope, body.include_format),
                             {"run": jid, "analysis": run_name}, folder)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return {"slug": slug, "styles": styles_now()}

    @app.put("/api/figure-styles/{slug}")
    def figure_style_rename(slug: str, body: StyleRenameBody):
        p = style_path(slug)
        if not body.name.strip():
            raise HTTPException(400, "give the lab style a name")
        rec = json.loads(p.read_text())
        rec["name"] = body.name.strip()[:60]
        p.write_text(json.dumps(rec, indent=1))
        return {"styles": styles_now()}

    @app.delete("/api/figure-styles/{slug}")
    def figure_style_delete(slug: str):
        style_path(slug).unlink()
        return {"styles": styles_now()}

    def apply_builtin(jid, slug):
        s = FS.builtin_style(slug)
        out = job_or_404(jid).out_dir
        m = final_figures(jid)
        ed = FE.load(out)
        new, notes = FS.apply_style(s, ed, ed.get("preset") or m.get("preset"), m["panels"])
        st = _save_and_redraw(jid, new, f"Style “{s['name']}” ({s.get('provenance', FS.PROVENANCE)})")
        st["match_notes"] = notes
        return st

    @app.post("/api/runs/{jid}/figure-styles/{slug}/apply")
    def figure_style_apply(jid: str, slug: str, body: StyleApplyBody | None = None):
        """Apply a lab style: a matched one through its card, a saved look directly; to every panel or one panel.
        A normal figure edit (a new version; undo takes it back)."""
        from . import figspec
        if FS.builtin_style(slug):                   # a built-in style (from the example figures)
            return apply_builtin(jid, slug)
        p = style_path(slug)
        rec = json.loads(p.read_text())
        out = job_or_404(jid).out_dir
        m = final_figures(jid)
        ed = FE.load(out)
        scope = (body.scope if body else "*") or "*"
        scope = scope if scope == "*" or any(x["id"] == scope for x in m["panels"]) else "*"
        name = rec.get("name") or p.stem
        if rec.get("card") and (rec.get("kind") or "match") == "match":
            new, _ = FM.to_edits(rec.get("card") or {}, ed, scope, figspec.sample_colors(out)["order"],
                                 ed.get("preset") or m.get("preset"))
        else:
            new = look_edits(rec, ed, scope)
        new["lab_style"] = {"slug": p.stem, "name": name}
        letter = next((x.get("letter") for x in m["panels"] if x["id"] == scope), None)
        return _save_and_redraw(jid, new, f"Lab style “{name}”" + ("" if scope == "*" else f" (panel {letter or scope})"))
