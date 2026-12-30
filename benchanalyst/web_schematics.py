"""The Schematics page's endpoints (benchanalyst/schematics/): the element library, styles, templates, rendering,
saved schematics, drafting with the lab's model, reading an example figure, and the lab's imported icons.

    GET  /api/schematics/system                  kinds, styles (built-in and the lab's), sizes, relations, element
                                                 catalog, templates, licences, whether vision is on
    GET  /api/schematics/glyph/{name}.svg        one element, drawn in a style (?style=&color=&w=)
    POST /api/schematics/render                  {spec, style?}: the SVG, element boxes, notes, problems, checks
    GET  /api/schematics/template-spec/{id}     a template's spec
    GET  /api/schematics  POST /api/schematics   the saved schematics; {spec | template}: a new one
    GET|PUT|DELETE /api/schematics/{slug}        one schematic; PUT {spec} saves (and keeps the previous for undo)
    POST /api/schematics/{slug}/undo
    GET  /api/schematics/{slug}/export.svg       the editable SVG (layers, ids, real text, the spec in metadata)
    POST /api/schematics/open-svg                an exported SVG back into a spec
    POST /api/schematics/draft                   {description, kind?, current?}: a spec from the lab's model
    POST /api/schematics/example                 an image (raw bytes or {image: data URL}): the style card
    POST /api/schematics/example/vision          the content of an example, by the vision model (held: 409)
    GET|POST /api/schematics/styles  DELETE /api/schematics/styles/{key}         lab styles
    GET|POST /api/schematics/assets  DELETE /api/schematics/assets/{name}        imported icons with licences
"""

import base64
import json
import os
import re

from fastapi import HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from .schematics import assets as A
from .schematics import example as X
from .schematics import glyphs as G
from .schematics import spec as P
from .schematics import store
from .schematics import styles as S
from .schematics import templates as T
from .schematics import themes as TH
from .schematics.render import render
from .schematics.svg import spec_from_svg

MAX_IMAGE = 8 * 1024 * 1024


class RenderBody(BaseModel):
    spec: dict
    style: str | dict | None = None


class CreateBody(BaseModel):
    spec: dict | None = None
    template: str | None = None


class SaveBody(BaseModel):
    spec: dict


class DraftBody(BaseModel):
    description: str
    kind: str | None = None
    current: dict | None = None


class StyleBody(BaseModel):
    style: dict | None = None
    card: dict | None = None
    name: str | None = None


class AssetBody(BaseModel):
    svg: str
    name: str
    label: str = ""
    license: str
    source: str = ""
    author: str = ""
    url: str = ""
    category: str = "imported"
    role: str = "neutral"
    recolor: bool = False


class OpenSvgBody(BaseModel):
    svg: str


def _image_bytes(raw, ctype):
    if ctype.startswith("application/json"):
        try:
            d = json.loads(raw)
            url = d.get("image") or ""
            m = re.match(r"data:image/[\w.+-]+;base64,(.*)", url, re.S)
            raw = base64.b64decode(m.group(1) if m else url)
        except (ValueError, TypeError, AttributeError):
            raise HTTPException(400, "expected an image or {image: data URL}") from None
    if not raw:
        raise HTTPException(400, "no image")
    if len(raw) > MAX_IMAGE:
        raise HTTPException(413, "the image is larger than 8 MB")
    return raw


def register(app, *, home, cfg=None, client=lambda: None):
    try:
        A.load(home)
    except Exception:   # noqa: BLE001  a broken pool must not stop the app
        pass

    def style_of(st):
        if isinstance(st, str) and st.startswith("lab-"):
            return store.style_by_key(home, st) or S.DEFAULT
        return st

    def vision_on():
        # off until the vision model is served (docs/SCHEMATICS.md): the config flag, or BIOANALYST_SCHEMATIC_VISION=1
        return bool(getattr(cfg, "schematic_vision", False)) or os.environ.get("BIOANALYST_SCHEMATIC_VISION") == "1"

    @app.get("/api/schematics/system")
    def system():
        return {"kinds": list(P.KINDS), "styles": S.public(), "lab_styles": store.styles(home), "default_style": S.DEFAULT,
                "sizes": P.SIZES, "default_size": P.DEFAULT_SIZE, "relations": {k: v[2] for k, v in P.RELATIONS.items()},
                "compartments": {k: v[2] for k, v in P.COMPARTMENTS.items()}, "categories": G.CATEGORIES,
                "glyphs": G.catalog(), "templates": T.public(), "licenses": A.LICENSES, "vision": vision_on(),
                "roles": list(S.ROLES),
                "themes": TH.public()}

    @app.get("/api/schematics/glyph/{name}.svg")
    def glyph_svg(name: str, style: str = S.DEFAULT, color: str | None = None, w: float = 40):
        g = G.find(name)
        if not g:
            raise HTTPException(404, "no such element")
        from .schematics.svg import Doc
        st = S.get(style_of(style))
        k = max(.3, min(4.0, w / max(g.w, g.h)))
        d = Doc(st, g.w * k + 4, g.h * k + 4)
        d.add("g", G.draw(d, g.name, d.w / 2, d.h / 2, g.w * k, g.h * k,
                          color=S.resolve_color(color, st, g.role) if color else None))
        svg = d.render(w_mm=d.w / 2.83).replace(f'fill="{st.bg}"/>', 'fill="none"/>', 1)
        return Response(svg, media_type="image/svg+xml", headers={"Cache-Control": "max-age=300"})

    @app.post("/api/schematics/render")
    def do_render(body: RenderBody):
        try:
            r = render(body.spec, style_of(body.style or body.spec.get("style")))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        r["attributions"] = A.attributions(r["spec"], home)
        return r

    @app.get("/api/schematics/template-spec/{tid}")
    def template_spec(tid: str):
        t = T.get(tid)
        if not t:
            raise HTTPException(404, "no such template")
        return {"spec": {**t["spec"], "title": t["spec"].get("title") or t["name"]}}

    @app.get("/api/schematics")
    def list_saved():
        return {"schematics": store.list_all(home)}

    @app.post("/api/schematics")
    def create(body: CreateBody):
        spec = body.spec
        if body.template:
            t = T.get(body.template)
            if not t:
                raise HTTPException(404, "no such template")
            spec = {**t["spec"], "title": t["spec"].get("title") or t["name"]}
        if not spec:
            raise HTTPException(400, "give a spec or a template")
        return {"slug": store.create(home, spec)}

    @app.post("/api/schematics/open-svg")
    def open_svg(body: OpenSvgBody):
        sp = spec_from_svg(body.svg)
        if not sp:
            raise HTTPException(400, "this SVG was not exported from Schematics (no spec inside)")
        return {"spec": P.normalize(sp)[0]}

    @app.post("/api/schematics/draft")
    def draft(body: DraftBody):
        from .schematics import draft as D
        if body.kind and body.kind not in P.KINDS:
            raise HTTPException(400, f"kind is one of {', '.join(P.KINDS)}")
        cl = client()
        if cl is None:
            if not getattr(cfg, "model", None) or not getattr(cfg, "base_url", None):
                raise HTTPException(409, "No model is set up: choose one in Settings › Model")
            from openai import OpenAI

            from .agent import check_local
            if not getattr(cfg, "allow_remote", False):
                check_local(cfg.base_url)
            cl = OpenAI(base_url=cfg.base_url, api_key=getattr(cfg, "api_key", None) or "none", timeout=180,
                        max_retries=0)
        extra = None
        if getattr(cfg, "provider", "local") == "local":
            from .agent import NO_THINK
            extra = NO_THINK
        try:
            out = D.draft(cl, getattr(cfg, "model", None) or "local", body.description, body.kind, body.current,
                          extra_body=extra)
        except Exception as e:   # noqa: BLE001  the model's failure is the user's information
            raise HTTPException(502, f"The model could not draft it: {e}") from None
        out.pop("raw", None)
        return out

    @app.post("/api/schematics/example")
    async def example(request: Request):
        raw = _image_bytes(await request.body(), request.headers.get("content-type", ""))
        try:
            card = X.analyze(raw)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        card["vision"]["enabled"] = vision_on()
        return card

    @app.post("/api/schematics/example/vision")
    async def example_vision(request: Request):
        if not vision_on():
            raise HTTPException(409, "Reading an example's content waits for the vision model (Qwen4): it is "
                                     "switched off until its server is set up")
        raw = _image_bytes(await request.body(), request.headers.get("content-type", ""))
        cl = client()
        if cl is None:
            from openai import OpenAI

            from .agent import check_local
            if not getattr(cfg, "allow_remote", False):
                check_local(cfg.base_url)     # an example figure may be unpublished work: it stays on this network
            cl = OpenAI(base_url=cfg.base_url, api_key=getattr(cfg, "api_key", None) or "none", timeout=300,
                        max_retries=0)
        r = cl.chat.completions.create(model=getattr(cfg, "vision_model", None) or cfg.model,
                                       messages=X.vision_messages(raw), temperature=0.1, max_tokens=3000)
        spec, notes, problems = X.from_vision(r.choices[0].message.content or "")
        return {"spec": spec, "notes": notes, "problems": problems}

    @app.get("/api/schematics/styles")
    def list_styles():
        return {"styles": store.styles(home)}

    @app.post("/api/schematics/styles")
    def save_style(body: StyleBody):
        if body.card:
            st = X.style_from_card(body.card, body.name or "From example")
        elif body.style:
            st = {**body.style, "name": body.name or body.style.get("name") or "Lab style"}
        else:
            raise HTTPException(400, "give a style or an example card")
        return store.save_style(home, st)

    @app.delete("/api/schematics/styles/{key}")
    def delete_style(key: str):
        try:
            store.delete_style(home, key)
        except KeyError:
            raise HTTPException(404, "no such style") from None
        return {"ok": True}

    @app.get("/api/schematics/assets")
    def list_assets():
        return {"assets": A.entries(home), "licenses": A.LICENSES}

    @app.post("/api/schematics/assets")
    def add_asset(body: AssetBody):
        try:
            return A.import_svg(home, body.svg, body.name, body.label, body.license, body.source, body.author, body.url,
                                body.category, body.role, body.recolor)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.delete("/api/schematics/assets/{name}")
    def delete_asset(name: str):
        try:
            A.remove(home, name)
        except KeyError:
            raise HTTPException(404, "no such icon") from None
        return {"ok": True}

    # the routes with a slug last, so that /styles, /assets ... are not read as slugs
    @app.get("/api/schematics/{slug}")
    def get_one(slug: str):
        try:
            return store.get(home, slug)
        except KeyError:
            raise HTTPException(404, "no such schematic") from None

    @app.put("/api/schematics/{slug}")
    def save(slug: str, body: SaveBody):
        try:
            return store.save(home, slug, body.spec)
        except KeyError:
            raise HTTPException(404, "no such schematic") from None

    @app.delete("/api/schematics/{slug}")
    def delete(slug: str):
        try:
            store.delete(home, slug)
        except KeyError:
            raise HTTPException(404, "no such schematic") from None
        return {"ok": True}

    @app.post("/api/schematics/{slug}/undo")
    def undo(slug: str):
        try:
            return store.undo(home, slug)
        except KeyError:
            raise HTTPException(404, "no such schematic") from None
        except ValueError as e:
            raise HTTPException(409, str(e)) from None

    @app.get("/api/schematics/{slug}/export.svg")
    def export_svg(slug: str):
        try:
            rec = store.get(home, slug)
        except KeyError:
            raise HTTPException(404, "no such schematic") from None
        spec = dict(rec["spec"])
        if isinstance(spec.get("style"), str) and spec["style"].startswith("lab-"):
            spec["style"] = style_of(spec["style"])   # carry a lab style's tokens, so the file opens anywhere
        r = render(spec, style_of(spec.get("style")), check=False)
        name = P.slug(rec["spec"].get("title") or slug, "schematic")
        return Response(r["svg"], media_type="image/svg+xml",
                        headers={"Content-Disposition": f'attachment; filename="{name}.svg"'})
