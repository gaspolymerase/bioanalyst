"""Previews of the raw data files for the Raw data stage (DESIGN-SYSTEM-2 "Raw data"). Registered from web.py.

    GET /api/runs/{id}/rawdata                       the data folder's own files, each with what it looks like (detect.py)
                                                     and the preview it gets: image, movie, stack, channels, gel, fcs,
                                                     cells, plate, matrix, table, text, pdf or none
    GET /api/runs/{id}/rawdata/info?path=REL         a small JSON preview: an image's size, axes, planes, pixel size and
                                                     frame interval; an FCS file's events and channels; h5ad / 10x cell
                                                     and gene counts and obs columns; a table's first rows (and a plate's
                                                     values as a grid for its heat map); a sheet's text, Markdown rendered
    GET /api/runs/{id}/rawdata/image?path=REL        a PNG: an image's thumbnail (size=thumb) or large view (size=large);
        [&size=thumb|large][&plane=N|mean]           for a movie or z-stack the mean image or one frame or plane; for an
        [&x=CH&y=CH]                                 FCS file the two-channel density plot

Fast and small: movies are averaged over at most MEAN_PLANES sampled frames, FCS plots over at most FCS_EVENTS
events, tables read from their first 64 KB, images scaled to at most 320 px (thumb) or 1024 px (large). Results are
cached in the run folder (.previews/), keyed by the file's path, size and modification time.

Safe: REL is a path inside the run's data folder, one of its own data files (datafiles.data_files: no hidden files,
no BenchAnalyst folder, no nested experiment); anything else (absolute, '..', a symlink out of the folder) is 404.
"""

import hashlib
import io
import json
import re
from pathlib import Path

import numpy as np
from fastapi import HTTPException
from fastapi.responses import Response

THUMB, LARGE = 320, 1024
MEAN_PLANES = 48
FCS_EVENTS = 20_000
FCS_MAX_BYTES = 400 * 1024 * 1024
HEAD_BYTES = 64 * 1024
TABLE_ROWS, TABLE_COLS = 12, 10
IMAGE_SUFFIXES = {".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp", ".gif"}
TABLE_SUFFIXES = {".csv", ".tsv", ".txt", ".tab", ".xlsx", ".xlsm", ".xls", ".sf", ".counts"}
TEXT_SUFFIXES = {".md", ".markdown", ".yaml", ".yml"}
CELL_SUFFIXES = {".h5ad", ".h5", ".loom", ".mtx"}
SHEET_NAMES = {"experiment.md", "experiment.yaml", "experiment.yml", "sheet.md", "task.md", "readme.md", "notes.txt"}
PLANE_WORD = {"T": "Frame", "Z": "Plane", "C": "Channel", "I": "Page", "Q": "Page", "R": "Position", "S": "Sample"}
ROWS = "ABCDEFGHIJKLMNOP"


# ------------------------------------------------------------------ what preview a file gets
def preview_kind(path, sniffed):
    """The preview a file gets in the grid, from its name and what detect.sniff found (no file is read here)."""
    name, s = path.name.lower(), path.suffix.lower()
    sn = sniffed or {}
    if name in SHEET_NAMES or s in TEXT_SUFFIXES:
        return "text"
    if s == ".pdf":
        return "pdf"
    if s == ".fcs":
        return "fcs"
    if s in CELL_SUFFIXES or name.endswith(".mtx.gz"):
        return "cells" if sn.get("assay") == "scrna" or s != ".h5" else "none"
    if s in IMAGE_SUFFIXES:
        if sn.get("timeseries"):
            return "movie"
        if sn.get("zstack") == "stack":
            return "stack"
        if sn.get("assay") in ("westernblot", "gel") or re.search(r"(gel|blot|western)", name):
            return "gel"
        if (sn.get("channels") or 1) > 1:
            return "channels"
        return "image"
    if s in TABLE_SUFFIXES:
        if sn.get("assay") == "plate" and sn.get("kind") in ("reads", "map"):
            return "plate"
        if sn.get("assay") in ("bulkrna", "proteomics") or sn.get("format") == "matrix":
            return "matrix"
        if s == ".txt" and not sn.get("assay"):
            return "text"
        return "table"
    return "none"


# ------------------------------------------------------------------ images
def _tiff_layout(t):
    s = t.series[0]
    axes, shape = s.axes.upper(), tuple(int(x) for x in s.shape)
    rgb = axes.endswith("S") and shape[-1] in (3, 4)
    lead = [(a, n) for a, n in zip(axes, shape) if a not in "YXS"]
    planes = int(np.prod([n for _, n in lead])) if lead else 1
    axis = next((a for a, n in lead if n > 1), None)
    return s, axes, shape, rgb, planes, axis


def _ome_meta(t):
    """Pixel size (µm) and frame interval (s) from OME-XML, when the file says."""
    out = {}
    try:
        xml = t.ome_metadata or ""
    except Exception:  # noqa: BLE001
        xml = ""
    for key, attr in (("pixel_size_um", "PhysicalSizeX"), ("frame_interval_s", "TimeIncrement")):
        m = re.search(attr + r'="([0-9.eE+-]+)"', xml)
        if m:
            try:
                out[key] = float(m.group(1))
            except ValueError:
                pass
    if "frame_interval_s" not in out:
        dts = [float(x) for x in re.findall(r'DeltaT="([0-9.eE+-]+)"', xml)[:3]]
        if len(dts) >= 2 and dts[1] > dts[0]:
            out["frame_interval_s"] = dts[1] - dts[0]
    return out


def image_info(path):
    s = path.suffix.lower()
    if s in (".tif", ".tiff"):
        import tifffile
        with tifffile.TiffFile(path) as t:
            series, axes, shape, rgb, planes, axis = _tiff_layout(t)
            h, w = shape[axes.index("Y")], shape[axes.index("X")]
            info = {"type": "image", "width": w, "height": h, "axes": axes, "shape": list(shape), "dtype": str(series.dtype),
                    "rgb": rgb, "planes": planes, "plane_axis": axis, "plane_word": PLANE_WORD.get(axis or "", "Plane"),
                    **_ome_meta(t)}
            if "Z" in axes and shape[axes.index("Z")] > 1:
                # a z-stack: its planes are its z planes (the pages also count channels), and its channels apart
                info.update(planes=shape[axes.index("Z")], plane_axis="Z", plane_word="Plane",
                            channels=shape[axes.index("C")] if "C" in axes else 1)
            if axis in ("T", "Z", "I", "Q") and planes > 1:
                info["mean"] = True
            if info.get("frame_interval_s"):
                info["frame_rate_hz"] = round(1 / info["frame_interval_s"], 3)
            return info
    from PIL import Image
    with Image.open(path) as im:
        return {"type": "image", "width": im.size[0], "height": im.size[1], "mode": im.mode, "planes": getattr(im, "n_frames", 1),
                "plane_axis": None, "rgb": im.mode in ("RGB", "RGBA")}


def _stretch(a):
    a = np.asarray(a, dtype=np.float32)
    finite = a[np.isfinite(a)]
    if finite.size == 0:
        return np.zeros(a.shape, dtype=np.uint8)
    sample = finite if finite.size <= 400_000 else finite[:: max(1, finite.size // 400_000)]
    lo, hi = np.percentile(sample, [0.5, 99.8])
    if hi <= lo:
        hi = lo + 1
    return (np.clip((a - lo) / (hi - lo), 0, 1) * 255).astype(np.uint8)


def image_png(path, size, plane):
    """PNG bytes of an image, scaled to fit size: plane 'mean' (or None) for the mean of a movie or stack (the first
    channel of a multichannel image), an integer for one frame, plane or channel."""
    from PIL import Image
    s = path.suffix.lower()
    if s in (".tif", ".tiff"):
        import tifffile
        with tifffile.TiffFile(path) as t:
            series, axes, shape, rgb, planes, axis = _tiff_layout(t)
            pages = series.pages
            if plane in (None, "mean") and axis in ("T", "Z", "I", "Q") and planes > 1:
                idx = np.unique(np.linspace(0, planes - 1, min(MEAN_PLANES, planes)).round().astype(int))
                acc = None
                for i in idx:
                    a = pages[int(i)].asarray().astype(np.float32)
                    acc = a if acc is None else acc + a
                arr = acc / len(idx)
            else:
                k = 0 if plane in (None, "mean") else max(0, min(planes - 1, int(plane)))
                arr = pages[k].asarray() if planes > 1 else series.asarray()
        if rgb and arr.ndim == 3:
            img = Image.fromarray(arr[..., :3] if arr.dtype == np.uint8 else _stretch(arr[..., :3]), "RGB")
        else:
            while arr.ndim > 2:           # an unexpected extra axis: its first slice
                arr = arr[0]
            img = Image.fromarray(_stretch(arr), "L")
    else:
        with Image.open(path) as im0:
            if plane not in (None, "mean") and getattr(im0, "n_frames", 1) > 1:
                im0.seek(max(0, min(im0.n_frames - 1, int(plane))))
            img = im0.convert("RGB" if im0.mode in ("RGB", "RGBA", "P", "CMYK") else "L")
            if img.mode == "L" and im0.mode in ("I;16", "I;16B", "I", "F"):
                img = Image.fromarray(_stretch(np.asarray(im0)), "L")
    img.thumbnail((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ------------------------------------------------------------------ FCS
def _fcs_channels(path):
    import flowio
    f = flowio.FlowData(str(path), only_text=True)
    names = list(f.pnn_labels)
    stains = [s or "" for s in f.pns_labels]
    return f, names, stains


def fcs_info(path):
    f, names, stains = _fcs_channels(path)
    x, y = default_axes(names, stains)
    return {"type": "fcs", "events": int(f.text.get("tot", 0) or 0), "cytometer": f.text.get("cyt"),
            "channels": [{"name": n, "stain": s} for n, s in zip(names, stains)], "x": x, "y": y}


def default_axes(names, stains):
    """Two channels worth plotting first: forward against side scatter, else the first two stained channels."""
    low = [n.lower() for n in names]
    pick = lambda *keys: next((names[i] for i, n in enumerate(low) if any(n.startswith(k) for k in keys)), None)  # noqa: E731
    fsc, ssc = pick("fsc-a", "fsc"), pick("ssc-a", "ssc")
    if fsc and ssc:
        return fsc, ssc
    stained = [n for n, s in zip(names, stains) if s and not n.lower().startswith("time")]
    rest = [n for n in names if not n.lower().startswith("time")]
    both = (stained + [n for n in rest if n not in stained])[:2]
    return (both + [None, None])[0], (both + [None, None])[1]


VIRIDIS = [(68, 1, 84), (72, 40, 120), (62, 74, 137), (49, 104, 142), (38, 130, 142), (31, 158, 137), (53, 183, 121),
           (109, 205, 89), (180, 222, 44), (253, 231, 37)]


def _viridis(t):
    t = np.clip(t, 0, 1) * (len(VIRIDIS) - 1)
    i = np.floor(t).astype(int).clip(0, len(VIRIDIS) - 2)
    f = (t - i)[..., None]
    lut = np.array(VIRIDIS, dtype=np.float32)
    return (lut[i] * (1 - f) + lut[i + 1] * f).astype(np.uint8)


def _scale(v):
    """asinh display scale: linear near zero, logarithmic for large values (scatter and fluorescence alike)."""
    cof = max(1.0, float(np.percentile(np.abs(v), 50)) / 4)
    return np.arcsinh(v / cof)


def fcs_png(path, x, y, size):
    import flowio
    from PIL import Image
    if path.stat().st_size > FCS_MAX_BYTES:
        raise HTTPException(413, "this FCS file is too large to preview")
    f = flowio.FlowData(str(path))
    names = list(f.pnn_labels)
    if x not in names or y not in names:
        raise HTTPException(400, "unknown channel")
    ev = np.reshape(np.asarray(f.events, dtype=np.float64), (-1, f.channel_count))
    if len(ev) > FCS_EVENTS:
        ev = ev[np.random.default_rng(0).choice(len(ev), FCS_EVENTS, replace=False)]
    a, b = _scale(ev[:, names.index(x)]), _scale(ev[:, names.index(y)])
    bins = 160

    def span(v):
        lo, hi = np.percentile(v, [0.2, 99.8])
        pad = (hi - lo) * 0.06 or 1.0
        return [lo - pad, hi + pad]
    hist, _, _ = np.histogram2d(b, a, bins=bins, range=[span(b), span(a)])
    hist = np.flipud(hist)                      # y grows upwards
    dens = np.log1p(hist) / max(np.log1p(hist).max(), 1e-9)
    rgb = _viridis(dens)
    rgb[hist == 0] = (255, 255, 255)
    img = Image.fromarray(rgb, "RGB").resize((size, size), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ------------------------------------------------------------------ cells (h5ad, 10x)
def cells_info(path):
    name, s = path.name.lower(), path.suffix.lower()
    out = {"type": "cells"}
    if s == ".h5ad":
        import anndata
        a = anndata.read_h5ad(path, backed="r")
        try:
            cols = list(a.obs.columns)
            key = next((c for c in cols if c.lower() in ("donor_id", "donor", "sample", "sample_id", "orig.ident", "batch",
                                                         "patient", "individual", "mouse", "animal")), None)
            out.update(cells=int(a.n_obs), genes=int(a.n_vars), obs=cols[:40], sample_key=key,
                       layers=[k for k in a.layers.keys() if k][:10], obsm=[k for k in a.obsm.keys() if k][:10])
            if key:
                vals = a.obs[key].astype(str)
                out["samples"] = sorted(map(str, vals.unique()))[:40]
            cats = [c for c in cols if c.lower() in ("cell_type", "celltype", "cell_ontology_class", "leiden", "louvain")]
            if cats:
                out["labels"] = cats
        finally:
            a.file.close()
    elif s == ".h5":
        import h5py
        with h5py.File(path, "r") as h:
            g = h.get("matrix") or next((h[k] for k in h.keys() if isinstance(h[k], h5py.Group) and "shape" in h[k]), None)
            if g is None or "shape" not in g:
                return {"type": "cells", "note": "not a 10x matrix"}
            genes, cells = (int(x) for x in g["shape"][:2])
            out.update(cells=cells, genes=genes, format="10x HDF5")
    elif s == ".mtx" or name.endswith(".mtx.gz"):
        import gzip
        opener = gzip.open if name.endswith(".gz") else open
        with opener(path, "rt", errors="replace") as fh:
            for line in fh:
                if line.startswith("%"):
                    continue
                parts = line.split()
                if len(parts) >= 3:
                    out.update(genes=int(parts[0]), cells=int(parts[1]), nonzero=int(parts[2]), format="Matrix Market")
                break
    return out


# ------------------------------------------------------------------ tables and plates
def _head_rows(path):
    s = path.suffix.lower()
    if s in (".xlsx", ".xlsm", ".xls"):
        from .tabular import rows
        return rows(path, limit=60), None
    with open(path, "rb") as fh:
        raw = fh.read(HEAD_BYTES)
    if raw[:2] == b"\x1f\x8b":
        import gzip
        raw = gzip.open(path).read(HEAD_BYTES)
    text = raw.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    if len(raw) >= HEAD_BYTES and lines:
        lines = lines[:-1]                      # the last line may be cut
    lines = [ln for ln in lines if ln.strip()][:200]
    delim = "\t" if s in (".tsv", ".tab", ".sf") else max([",", "\t", ";"], key=lambda d: "\n".join(lines[:50]).count(d))
    import csv
    return [[c.strip() for c in r] for r in csv.reader(lines, delimiter=delim)], delim


def _count_lines(path):
    size = path.stat().st_size
    if path.suffix.lower() in (".xlsx", ".xlsm", ".xls") or size == 0:
        return None
    with open(path, "rb") as fh:
        if size <= 64 * 1024 * 1024:
            return sum(chunk.count(b"\n") for chunk in iter(lambda: fh.read(1 << 20), b""))
        head = fh.read(HEAD_BYTES)
    return int(size / max(1, len(head)) * head.count(b"\n"))       # an estimate for a very large file


def _isnum(v):
    try:
        float(v)
        return True
    except ValueError:
        return False


def plate_grid(rows):
    """A plate laid out as a grid (a row of column numbers 1..12 or 1..24, then rows labelled A..P): its values (numbers,
    or None) or labels, or None when the table is not a plate."""
    for i, r in enumerate(rows):
        nums = [c for c in r if c.strip()]
        if len(nums) >= 12 and all(n.isdigit() for n in nums[:12]) and [int(n) for n in nums[:12]] == list(range(1, 13)):
            cols = [int(n) for n in nums if n.isdigit()]
            body = [rr for rr in rows[i + 1:i + 17] if rr and re.match(r"^[A-Pa-p]$", rr[0].strip())]
            if not body:
                continue
            values, labels = [], []
            for rr in body:
                cells = (rr[1:] + [""] * len(cols))[:len(cols)]
                values.append([float(c) if _isnum(c) else None for c in cells])
                labels.append(cells)
            numeric = sum(v is not None for row in values for v in row)
            filled = sum(bool(c.strip()) for row in labels for c in row) or 1
            out = {"rows": [rr[0].strip().upper() for rr in body], "cols": cols}
            if numeric / filled > 0.8:
                flat = [v for row in values for v in row if v is not None]
                out.update(values=values, min=min(flat), max=max(flat))
            else:
                out["labels"] = labels
            return out
    return None


def table_info(path, kind):
    rows, delim = _head_rows(path)
    rows = [r for r in rows if any(c for c in r)]
    out = {"type": "table", "plate": None}
    if kind == "plate":
        out["plate"] = plate_grid(rows)
    n_lines = _count_lines(path)
    # the header is the first row about as wide as the table: an instrument's preamble ("Program, xPONENT", "Date, ...")
    # is skipped
    widest = max((sum(1 for c in r if c) for r in rows[:200]), default=0)
    start = next((i for i, r in enumerate(rows[:200]) if sum(1 for c in r if c) >= max(2, 0.6 * widest)), 0)
    if start:
        out["skipped"] = start
        rows = rows[start:]
        if n_lines:
            n_lines -= start
    head = rows[0] if rows else []
    width = max((len(r) for r in rows[:50]), default=0)
    out.update(header=head[:TABLE_COLS], rows=[(r + [""] * TABLE_COLS)[:min(width, TABLE_COLS)] for r in rows[1:TABLE_ROWS + 1]],
               n_cols=width, n_rows=(n_lines - 1) if n_lines else len(rows) - 1, more_cols=max(0, width - TABLE_COLS))
    return out


# ------------------------------------------------------------------ text
def text_info(path):
    s = path.suffix.lower()
    if s == ".pdf":
        from pypdf import PdfReader
        r = PdfReader(str(path))
        text = "\n\n".join((p.extract_text() or "") for p in r.pages[:6])
        return {"type": "text", "text": text[:20000], "pages": len(r.pages)}
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read(60000)
    if s in (".md", ".markdown"):
        from .web import md_to_html
        return {"type": "text", "html": md_to_html(text)}
    return {"type": "text", "text": text}


# ------------------------------------------------------------------ routes
def _data_dir(j):
    from .versions import _read
    meta = _read(Path(j.out_dir) / "meta.json", {}) or {}
    rec = _read(Path(j.out_dir) / "job.json", {}) or {}
    raw = meta.get("data_dir") or rec.get("data_dir") or (str(j.data_dir) if getattr(j, "data_dir", None) else "")
    d = Path(raw) if raw else None
    return d if d is not None and d.is_dir() else None


def safe_path(data, rel, exclude=()):
    """The data file at rel inside data, or 404: no absolute paths, no '..', no hidden parts, nothing outside the folder
    (symlinks are resolved first), only the folder's own data files."""
    from .datafiles import APP_DIR
    if not rel or rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel):
        raise HTTPException(404, "no such file")
    parts = Path(rel.replace("\\", "/")).parts
    if any(p in ("..", ".") or p.startswith(".") or p == APP_DIR for p in parts):
        raise HTTPException(404, "no such file")
    root = data.resolve()
    p = (root / Path(*parts)).resolve()
    if root not in p.parents or not p.is_file():
        raise HTTPException(404, "no such file")
    for ex in exclude:
        if Path(ex).resolve() in p.parents:
            raise HTTPException(404, "no such file")
    return p


def _key(p, *extra):
    st = p.stat()
    return hashlib.sha1(json.dumps([str(p), st.st_size, st.st_mtime_ns, *extra]).encode()).hexdigest()[:20]


def register(app, *, job_or_404, library):
    def resolve(jid, rel):
        j = job_or_404(jid)
        data = _data_dir(j)
        if data is None:
            raise HTTPException(404, "the data folder is not available")
        p = safe_path(data, rel, exclude=library.nested(data))
        cache = Path(j.out_dir) / ".previews"
        return j, data, p, cache

    @app.get("/api/runs/{jid}/rawdata")
    def rawdata(jid: str):
        from .stages import raw_files
        j = job_or_404(jid)
        data = _data_dir(j)
        if data is None:
            return {"folder": None, "online": False, "files": []}
        files = raw_files(data, exclude=library.nested(data))
        for f in files:
            p = data / f["name"]
            f["preview"] = preview_kind(p, f)
        return {"folder": str(data), "online": True, "files": files}

    @app.get("/api/runs/{jid}/rawdata/info")
    def rawdata_info(jid: str, path: str):
        _, data, p, cache = resolve(jid, path)
        from .detect import sniff
        sn = sniff(p) or {}
        kind = preview_kind(p, sn)
        cfile = cache / f"{_key(p, 'info', kind)}.json"
        if cfile.exists():
            try:
                return json.loads(cfile.read_text())
            except ValueError:
                pass
        try:
            if kind in ("image", "movie", "stack", "channels", "gel"):
                out = image_info(p)
            elif kind == "fcs":
                out = fcs_info(p)
            elif kind == "cells":
                out = cells_info(p)
            elif kind in ("plate", "matrix", "table"):
                out = table_info(p, kind)
            elif kind in ("text", "pdf"):
                out = text_info(p)
            else:
                out = {"type": "none"}
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001 - an unreadable file gets a sentence, not a 500
            out = {"type": "none", "error": f"could not read it: {type(e).__name__}"}
        out.update(kind=kind, name=str(p.relative_to(data.resolve())), bytes=p.stat().st_size, why=sn.get("why"))
        cache.mkdir(exist_ok=True)
        cfile.write_text(json.dumps(out, default=str))
        return out

    app.state.rawdata_info = rawdata_info    # the composer's answers on Raw data read the selected file (web_ask.py)

    @app.get("/api/runs/{jid}/rawdata/image")
    def rawdata_image(jid: str, path: str, size: str = "thumb", plane: str = "mean", x: str | None = None,
                      y: str | None = None):
        _, data, p, cache = resolve(jid, path)
        px = THUMB if size == "thumb" else LARGE
        if plane != "mean" and not re.match(r"^\d{1,6}$", plane):
            raise HTTPException(400, "plane is a number or 'mean'")
        suffix = p.suffix.lower()
        if suffix == ".fcs":
            names = None
            if not x or not y:
                _, names, stains = _fcs_channels(p)
                x, y = default_axes(names, stains)
            if not x or not y:
                raise HTTPException(404, "no channels to plot")
            key = _key(p, "fcs", x, y, px)
        elif suffix in IMAGE_SUFFIXES:
            key = _key(p, "img", plane, px)
        else:
            raise HTTPException(404, "no image preview for this file")
        cfile = cache / f"{key}.png"
        if cfile.exists():
            return Response(cfile.read_bytes(), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})
        try:
            png = fcs_png(p, x, y, 360 if size == "thumb" else 560) if suffix == ".fcs" else image_png(p, px, plane)
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            raise HTTPException(422, f"could not draw a preview: {type(e).__name__}") from None
        cache.mkdir(exist_ok=True)
        cfile.write_bytes(png)
        return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})
