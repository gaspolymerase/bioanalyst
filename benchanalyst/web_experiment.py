"""The routes of the redesigned experiment page (desktop/ui/experiment.js). Registered from web.py's create_app.

    GET /api/library/experiments/{eid}/overview              the page's overview (exp_overview.py): the title and date
                                                             from the sheet, the question, the facts at a glance, the
                                                             plate map by role, the files by role, why the assay was
                                                             detected in plain words, where results go
    GET /api/library/experiments/{eid}/preview/info?path=REL  a file's small preview (web_preview.py's readers): a
                                                             sheet's text, a table's first rows or a plate, an FCS
                                                             file's channels, cell and gene counts, an image's size
    GET /api/library/experiments/{eid}/preview/image?path=REL a PNG: an image's thumbnail or an FCS density plot
        [&size=thumb|large][&plane=N|mean][&x=CH&y=CH]

REL is one of the experiment folder's own files (web_preview.safe_path: no absolute paths, no '..', no hidden parts, no
BenchAnalyst folder, no nested experiment). Previews are cached in the experiment's BenchAnalyst/.previews folder.
"""

import json
import re
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import Response

from . import exp_overview
from . import web_preview as wp


def register(app, *, library):
    def experiment(eid):
        try:
            return library.get(eid)
        except KeyError:
            raise HTTPException(404, "no such experiment (scan the library?)") from None

    def folder_of(e):
        d = Path(e["path"])
        if not d.is_dir():
            raise HTTPException(409, "the experiment folder is not reachable (is the share mounted?)")
        return d

    @app.get("/api/library/experiments/{eid}/overview")
    def experiment_overview(eid: str):
        e = experiment(eid)
        d = folder_of(e)
        out = dict(exp_overview.overview(d, assay=e.get("assay_override"), sheet_name=e.get("sheet"),
                                         detected=e.get("detected")))
        ba = library.ba_dir(eid)
        out.update(override=e.get("assay_override"), path=str(d), results_dir=str(ba),
                   results_inside=Path(ba).resolve().parent == d.resolve(),
                   draft_sheet=bool((e.get("detected") or {}).get("draft_sheet")) and not out.get("sheet"))
        return out

    def resolve(eid, rel):
        e = experiment(eid)
        d = folder_of(e)
        p = wp.safe_path(d, rel, exclude=library.nested(d))
        return d, p, Path(library.ba_dir(eid)) / ".previews"

    @app.get("/api/library/experiments/{eid}/preview/info")
    def experiment_preview_info(eid: str, path: str):
        d, p, cache = resolve(eid, path)
        from .detect import sniff
        sn = sniff(p) or {}
        kind = wp.preview_kind(p, sn)
        cfile = cache / f"{wp._key(p, 'info', kind)}.json"
        if cfile.exists():
            try:
                return json.loads(cfile.read_text())
            except ValueError:
                pass
        try:
            if kind in ("image", "movie", "stack", "channels", "gel"):
                out = wp.image_info(p)
            elif kind == "fcs":
                out = wp.fcs_info(p)
            elif kind == "cells":
                out = wp.cells_info(p)
            elif kind in ("plate", "matrix", "table"):
                out = wp.table_info(p, kind)
            elif kind in ("text", "pdf"):
                out = wp.text_info(p)
            else:
                out = {"type": "none"}
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001 - an unreadable file gets a sentence, not a 500
            out = {"type": "none", "error": f"could not read it: {type(e).__name__}"}
        out.update(kind=kind, name=str(p.relative_to(d.resolve())), bytes=p.stat().st_size, why=sn.get("why"))
        try:
            cache.mkdir(exist_ok=True)
            cfile.write_text(json.dumps(out, default=str))
        except OSError:
            pass
        return out

    @app.get("/api/library/experiments/{eid}/preview/image")
    def experiment_preview_image(eid: str, path: str, size: str = "thumb", plane: str = "mean", x: str | None = None,
                                 y: str | None = None):
        _, p, cache = resolve(eid, path)
        px = wp.THUMB if size == "thumb" else wp.LARGE
        if plane != "mean" and not re.match(r"^\d{1,6}$", plane):
            raise HTTPException(400, "plane is a number or 'mean'")
        suffix = p.suffix.lower()
        if suffix == ".fcs":
            if not x or not y:
                _, names, stains = wp._fcs_channels(p)
                x, y = wp.default_axes(names, stains)
            if not x or not y:
                raise HTTPException(404, "no channels to plot")
            key = wp._key(p, "fcs", x, y, px)
        elif suffix in wp.IMAGE_SUFFIXES:
            key = wp._key(p, "img", plane, px)
        else:
            raise HTTPException(404, "no image preview for this file")
        cfile = cache / f"{key}.png"
        if cfile.exists():
            return Response(cfile.read_bytes(), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})
        try:
            png = wp.fcs_png(p, x, y, 360 if size == "thumb" else 560) if suffix == ".fcs" else wp.image_png(p, px, plane)
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            raise HTTPException(422, f"could not draw a preview: {type(e).__name__}") from None
        try:
            cache.mkdir(exist_ok=True)
            cfile.write_bytes(png)
        except OSError:
            pass
        return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})
