"""Publication movies of a z-stack or a time series: a rotating 3-D view, a z-sweep, or a time-lapse.

Rendered on the server from the data, with numpy, scipy and Pillow, so a recorded movie step (render_movie) makes the
same frames again on replay. On every frame: a scale bar in µm, the channels' names in their colours, the plane
number with its depth (z-sweep), the time (time-lapse) or the angle (rotation), the segmentation's outlines when asked.

Output, under the run's movies/ folder:
  <name>.mp4         H.264 (yuv420p, CRF 18, +faststart) when an encoder is found: imageio-ffmpeg's bundled ffmpeg if
                     that package is installed, else an ffmpeg on the PATH (or BENCHANALYST_FFMPEG); a journal can take
                     it as it is. BENCHANALYST_NO_FFMPEG=1 turns the server encoder off.
  <name>_frames.zip  always: every frame as a PNG at the chosen size, plus movie.json (settings, frame rate), so a
                     journal-grade encode can be made elsewhere (and the app records a WebM in the browser when the
                     server has no encoder);
  <name>_poster.png  the middle frame;  <name>.json  the settings, the source and what was written.

Rotation: orthographic maximum-intensity projection of the stack resampled to isotropic voxels (at most QUALITY[q]
voxels per side), turned about the vertical (y) or horizontal (x) screen axis from start to end degrees, tilted by
tilt degrees; orthographic, so one scale bar holds for the whole frame.
"""

import io
import json
import math
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import numpy as np
from scipy import ndimage as ndi

MODES = ("rotate", "zsweep", "timelapse")
QUALITY = {"draft": 96, "standard": 128, "high": 192}
OUTLINE = (0.24, 0.56, 0.84)          # --strand: the segmentation's outlines
MAX_FRAMES = 1200
MAX_PIXELS = 3840 * 2160


class MovieError(ValueError):
    pass


# ------------------------------------------------------------------ settings
def check_settings(s, n_channels=1, planes=1, frames=None):
    """Settings with defaults filled in and checked."""
    s = dict(s or {})
    mode = str(s.get("mode") or "rotate").lower()
    if mode not in MODES:
        raise MovieError("mode is 'rotate' (a turning 3-D view), 'zsweep' (plane by plane) or 'timelapse'")
    w, h = int(s.get("width") or 1280), int(s.get("height") or 720)
    w, h = w - w % 2, h - h % 2
    if not (160 <= w <= 3840 and 120 <= h <= 2160) or w * h > MAX_PIXELS:
        raise MovieError("the frame size is 160 x 120 to 3840 x 2160 pixels")
    fps = float(s.get("fps") or (24 if mode == "rotate" else 10))
    if not 1 <= fps <= 60:
        raise MovieError("fps is between 1 and 60")
    out = {"mode": mode, "width": w, "height": h, "fps": fps, "overlay": bool(s.get("overlay", False)),
           "scale_bar_um": s.get("scale_bar_um", "auto"), "labels": bool(s.get("labels", True)),
           "stamp": bool(s.get("stamp", True)), "title": str(s.get("title") or "")[:120],
           "quality": str(s.get("quality") or "standard"), "background": str(s.get("background") or "black")}
    if out["quality"] not in QUALITY:
        raise MovieError(f"quality is one of {list(QUALITY)}")
    if out["background"] not in ("black", "white"):
        raise MovieError("background is black or white")
    if out["scale_bar_um"] not in (None, "auto", "none", "off"):
        try:
            out["scale_bar_um"] = float(out["scale_bar_um"])
        except (TypeError, ValueError):
            raise MovieError("scale_bar_um is 'auto', 'none' or a length in um") from None
    chans = s.get("channels")
    if chans is not None and not isinstance(chans, list):
        raise MovieError("channels is a list of {name, color, window, on}")
    out["channels"] = chans
    if mode == "rotate":
        p = dict(s.get("path") or {})
        axis = str(p.get("axis") or "y").lower()
        if axis not in ("x", "y"):
            raise MovieError("the rotation axis is 'y' (turn left to right) or 'x' (tip forward)")
        start, end = float(p.get("start_deg", 0)), float(p.get("end_deg", 360))
        tilt = float(p.get("tilt_deg", 15))
        if not (-720 <= start <= 720 and -720 <= end <= 720 and -89 <= tilt <= 89):
            raise MovieError("angles: start and end within ±720°, tilt within ±89°")
        secs = float(s.get("seconds") or 6)
        if not 0.5 <= secs <= 60:
            raise MovieError("seconds is between 0.5 and 60")
        n = int(round(secs * fps))
        out.update(path={"axis": axis, "start_deg": start, "end_deg": end, "tilt_deg": tilt,
                         "ease": bool(p.get("ease", False))}, seconds=secs, frames=n)
    elif mode == "zsweep":
        zr = s.get("z_range") or [0, planes - 1]
        z0, z1 = int(zr[0]), int(zr[1])
        if not (0 <= z0 <= z1 < planes):
            raise MovieError(f"z_range is [first, last] plane within 0 to {planes - 1}")
        back = bool(s.get("there_and_back", False))
        n = (z1 - z0 + 1) * (2 if back else 1) - (1 if back else 0)
        out.update(z_range=[z0, z1], there_and_back=back, frames=n, seconds=round(n / fps, 2))
    else:
        total = frames or 1
        tr = s.get("t_range") or [0, total - 1]
        t0, t1 = int(tr[0]), int(tr[1])
        step = max(1, int(s.get("step") or 1))
        if not (0 <= t0 <= t1 < total):
            raise MovieError(f"t_range is [first, last] frame within 0 to {total - 1}")
        n = len(range(t0, t1 + 1, step))
        out.update(t_range=[t0, t1], step=step, frames=n, seconds=round(n / fps, 2))
    if out["frames"] < 1 or out["frames"] > MAX_FRAMES:
        raise MovieError(f"a movie has 1 to {MAX_FRAMES} frames (asked {out['frames']})")
    return out


# ------------------------------------------------------------------ colour and text
def _rgb(hexcol):
    h = str(hexcol).lstrip("#")
    if len(h) != 6:
        return (1.0, 1.0, 1.0)
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def channel_plan(view, chosen):
    """[(index, name, rgb, lo, hi)] of the channels shown, in raw units: the viewer's choices (name, color, window,
    on) where given, else every channel with its default colour and window."""
    cols = view.colors()
    plan = []
    by = {str(c.get("name")).lower(): c for c in (chosen or []) if isinstance(c, dict)}
    for i, name in enumerate(view.channels):
        c = by.get(str(name).lower(), {})
        if chosen and c.get("on") is False:
            continue
        if chosen and not c and any(isinstance(x, dict) and x.get("on") is not None for x in chosen):
            continue
        r0, r1, w0, w1, _ = view.stats(i)
        win = c.get("window") or [w0, w1]
        lo, hi = float(win[0]), float(win[1])
        if hi <= lo:
            hi = lo + 1e-6
        plan.append((i, str(name), _rgb(c.get("color") or cols[i]), lo, hi))
    if not plan:
        raise MovieError("no channel is shown")
    return plan


def composite(planes, plan):
    """RGB float (H, W, 3) from one plane per shown channel: each scaled by its window and added in its colour."""
    h, w = planes[0].shape
    out = np.zeros((h, w, 3), np.float32)
    for p, (_, _, rgb, lo, hi) in zip(planes, plan):
        v = np.clip((p.astype(np.float32) - lo) / (hi - lo), 0, 1)
        out += v[..., None] * np.array(rgb, np.float32)
    return np.clip(out, 0, 1)


def _font(size):
    from PIL import ImageFont
    import matplotlib
    for f in (Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf",):
        try:
            return ImageFont.truetype(str(f), size)
        except OSError:
            pass
    return ImageFont.load_default()


def nice_length(um):
    """A round scale-bar length (1, 2 or 5 x 10^k um) near um."""
    if um <= 0:
        return 1.0
    k = 10 ** math.floor(math.log10(um))
    for m in (5, 2, 1):
        if m * k <= um:
            return m * k
    return k


def fit(img, w, h, bg):
    """img (H, W, 3 float) letterboxed into w x h (aspect kept); returns (uint8 frame, scale out px / in px, offset)."""
    from PIL import Image
    ih, iw = img.shape[:2]
    sc = min(w / iw, h / ih)
    nw, nh = max(1, int(round(iw * sc))), max(1, int(round(ih * sc)))
    im = Image.fromarray(np.round(img * 255).astype(np.uint8), "RGB").resize(
        (nw, nh), Image.BICUBIC if sc > 1 else Image.LANCZOS)
    frame = Image.new("RGB", (w, h), (0, 0, 0) if bg == "black" else (255, 255, 255))
    ox, oy = (w - nw) // 2, (h - nh) // 2
    frame.paste(im, (ox, oy))
    return frame, sc, (ox, oy, nw, nh)


def annotate(frame, s, plan, um_per_px, corner_text, outline=False):
    """Scale bar, channel names in their colours, the plane / time / angle, the title."""
    from PIL import ImageDraw
    d = ImageDraw.Draw(frame)
    w, h = frame.size
    fs = max(12, int(round(h * 0.032)))
    font = _font(fs)
    ink = (255, 255, 255) if s["background"] == "black" else (16, 42, 76)
    pad = int(round(fs * 0.9))
    if s["labels"]:
        x = pad
        for _, name, rgb, _, _ in plan:
            col = tuple(int(round(c * 255)) for c in rgb)
            if s["background"] == "white" and sum(col) > 600:
                col = (60, 60, 60)
            d.text((x, pad), name, fill=col, font=font)
            x += int(d.textlength(name, font=font)) + pad
        if outline:
            col = tuple(int(c * 255) for c in OUTLINE)
            d.text((x, pad), "objects", fill=col, font=font)
    if s["stamp"] and corner_text:
        tw = d.textlength(corner_text, font=font)
        d.text((w - pad - tw, pad), corner_text, fill=ink, font=font)
    if s["title"]:
        tw = d.textlength(s["title"], font=font)
        d.text(((w - tw) / 2, h - pad - fs), s["title"], fill=ink, font=font)
    sb = s["scale_bar_um"]
    if um_per_px and sb not in (None, "none", "off"):
        L = nice_length(0.18 * w * um_per_px) if sb == "auto" else float(sb)
        px = L / um_per_px
        if 4 <= px <= 0.8 * w:
            th = max(3, int(round(fs * 0.28)))
            y = h - pad - th - (fs + 4 if s["title"] else 0)
            d.rectangle([pad, y, pad + px, y + th], fill=ink)
            lab = f"{L:g} µm"
            d.text((pad, y - fs - 4), lab, fill=ink, font=font)
    return frame


# ------------------------------------------------------------------ the three kinds of frames
def _outline_plane(lab):
    from skimage.segmentation import find_boundaries
    return find_boundaries(lab, mode="inner")


def zsweep_frames(view, s, plan, labels=None):
    z0, z1 = s["z_range"]
    seq = list(range(z0, z1 + 1))
    if s.get("there_and_back"):
        seq += list(range(z1 - 1, z0 - 1, -1))
    sp = view.spacing
    for z in seq:
        img = composite([view.arr[z, :, :, i] for i, *_ in plan], plan)
        if labels is not None and s["overlay"]:
            b = _outline_plane(labels[z])
            img[b] = OUTLINE
        frame, sc, _ = fit(img, s["width"], s["height"], s["background"])
        upp = (sp[2] / sc) if sp else None
        depth = f", {z * sp[0]:.1f} µm" if sp else ""
        yield annotate(frame, s, plan, upp, f"z {z + 1} of {view.shape[0]}{depth}",
                       labels is not None and s["overlay"])


def _iso_volume(view, plan, max_side, labels=None):
    """Each shown channel (and the label boundaries) resampled to isotropic voxels of at most max_side per side."""
    from .assays.marks import block_mean
    sp = view.spacing or (1.0, 1.0, 1.0)
    Z, Y, X = view.shape
    ext = np.array([Z * sp[0], Y * sp[1], X * sp[2]])
    iso = float(ext.max() / max_side)
    iso = max(iso, min(sp))
    out_shape = [max(2, int(round(e / iso))) for e in ext]
    vols = []
    for i, *_ in plan:
        f = [max(1, int(math.floor(iso / s))) for s in sp]
        v = block_mean(view.arr[..., i], f)
        zoom = [o / n for o, n in zip(out_shape, v.shape)]
        vols.append(ndi.zoom(v, zoom, order=1, grid_mode=True, mode="nearest").astype(np.float32))
    bnd = None
    if labels is not None:
        from skimage.segmentation import find_boundaries
        f = [max(1, int(math.floor(iso / s))) for s in sp]
        small = labels[::f[0], ::f[1], ::f[2]]
        b = find_boundaries(small, mode="inner").astype(np.float32)
        zoom = [o / n for o, n in zip(out_shape, b.shape)]
        bnd = np.clip(ndi.zoom(b, zoom, order=1, grid_mode=True, mode="grid-constant"), 0, 1)
    return vols, bnd, iso


def _rot(axis, ang, tilt):
    """Rotation (volume z, y, x coordinates) for a turn of ang about the screen axis, after a tilt about screen x."""
    a, t = math.radians(ang), math.radians(tilt)
    # screen axes: depth = volume z at rest, rows = y, columns = x
    if axis == "y":
        R1 = np.array([[math.cos(a), 0, -math.sin(a)], [0, 1, 0], [math.sin(a), 0, math.cos(a)]])
    else:
        R1 = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    R2 = np.array([[math.cos(t), -math.sin(t), 0], [math.sin(t), math.cos(t), 0], [0, 0, 1]])
    return R2 @ R1


def _extent(shape, R):
    """The rotated box's extent along each output axis (depth, rows, columns), in voxels."""
    n = np.array(shape, float)
    corners = np.array([[a, b, c] for a in (0, 1) for b in (0, 1) for c in (0, 1)]) * (n - 1) - (n - 1) / 2
    rc = corners @ R.T
    return np.ceil(rc.max(0) - rc.min(0)).astype(int) + 2


def mip(vol, R, out_hw):
    """Orthographic maximum-intensity projection of vol after rotation R (about the volume's centre), along axis 0,
    on an out_hw plane centred on the volume; only the depth the rotated box spans is sampled."""
    n = np.array(vol.shape, float)
    oh, ow = out_hw
    depth = int(_extent(vol.shape, R)[0])
    c_in = (n - 1) / 2
    c_out = np.array([(depth - 1) / 2, (oh - 1) / 2, (ow - 1) / 2])
    Rinv = R.T
    offset = c_in - Rinv @ c_out
    out = ndi.affine_transform(vol, Rinv, offset=offset, output_shape=(depth, oh, ow), order=1, mode="constant",
                               cval=0.0, prefilter=False)
    return out.max(axis=0)


def rotate_frames(view, s, plan, labels=None):
    vols, bnd, iso = _iso_volume(view, plan, QUALITY[s["quality"]], labels if s["overlay"] else None)
    p = s["path"]
    n = s["frames"]
    full = p["end_deg"] - p["start_deg"] in (360, -360)
    angles = []
    for k in range(n):
        t = k / max(1, n) if full else k / max(1, n - 1)
        if p.get("ease"):
            t = 0.5 - 0.5 * math.cos(math.pi * t)
        angles.append(p["start_deg"] + (p["end_deg"] - p["start_deg"]) * t)
    # one plane size for every frame (the largest the turning box needs), so nothing zooms during the turn
    ext = np.max([_extent(vols[0].shape, _rot(p["axis"], a, p["tilt_deg"])) for a in angles[::max(1, n // 36)]
                  + [angles[-1]]], axis=0)
    hw = (int(ext[1]), int(ext[2]))
    for ang in angles:
        R = _rot(p["axis"], ang, p["tilt_deg"])
        planes = [mip(v, R, hw) for v in vols]
        img = np.zeros(hw + (3,), np.float32)
        for pl, (_, _, rgb, lo, hi) in zip(planes, plan):
            img += np.clip((pl - lo) / (hi - lo), 0, 1)[..., None] * np.array(rgb, np.float32)
        if bnd is not None:
            b = mip(bnd, R, hw)[..., None]
            img = img * (1 - 0.7 * b) + 0.7 * b * np.array(OUTLINE, np.float32)
        img = np.clip(img, 0, 1)
        frame, sc, _ = fit(img, s["width"], s["height"], s["background"])
        upp = iso / sc if view.spacing else None
        yield annotate(frame, s, plan, upp, f"{ang % 360:.0f}°", bnd is not None)


def timelapse_frames(series, s, plan, frame_interval_s=None, labels2d=None, spacing_xy=None):
    t0, t1 = s["t_range"]
    step = s["step"]
    idx = list(range(t0, t1 + 1, step))
    chunk = 32
    for a in range(0, len(idx), chunk):
        part = idx[a:a + chunk]
        block = series.read(part[0], part[-1] + 1)            # (T, Y, X) or (T, Y, X, C)
        for t in part:
            fr = block[t - part[0]]
            planes = [fr[..., i] if fr.ndim == 3 else fr for i, *_ in plan]
            img = composite(planes, plan)
            if labels2d is not None and s["overlay"]:
                img[_outline_plane(labels2d)] = OUTLINE
            frame, sc, _ = fit(img, s["width"], s["height"], s["background"])
            stamp = f"{t * frame_interval_s:.1f} s" if frame_interval_s else f"frame {t + 1}"
            yield annotate(frame, s, plan, (spacing_xy / sc) if spacing_xy else None, stamp,
                           labels2d is not None and s["overlay"])


# ------------------------------------------------------------------ encoding
def ffmpeg_path():
    """An H.264-capable ffmpeg, or None: imageio-ffmpeg's bundled binary, BENCHANALYST_FFMPEG, or one on the PATH."""
    if os.environ.get("BENCHANALYST_NO_FFMPEG"):
        return None
    cands = []
    try:
        import imageio_ffmpeg
        cands.append(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:  # noqa: BLE001 - not installed: look further
        pass
    if os.environ.get("BENCHANALYST_FFMPEG"):
        cands.append(os.environ["BENCHANALYST_FFMPEG"])
    w = shutil.which("ffmpeg")
    if w:
        cands.append(w)
    for c in cands:
        if c and Path(c).exists() and _has_h264(c):
            return c
    return None


_H264 = {}


def _has_h264(exe):
    if exe not in _H264:
        try:
            r = subprocess.run([exe, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20)
            _H264[exe] = "libx264" in r.stdout
        except (OSError, subprocess.SubprocessError):
            _H264[exe] = False
    return _H264[exe]


def encoder_info():
    exe = ffmpeg_path()
    return {"server_mp4": exe is not None, "encoder": "ffmpeg libx264 (H.264)" if exe else None,
            "fallback": None if exe else "the browser records a WebM (or MP4 where it can) from the PNG frames"}


class _Writer:
    def __init__(self, path, w, h, fps):
        self.exe = ffmpeg_path()
        self.proc = None
        self.path = Path(path)
        if self.exe:
            self.proc = subprocess.Popen(
                [self.exe, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
                 "-r", f"{fps:g}", "-i", "-", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                 "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-threads", "2", str(self.path)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    def write(self, rgb):
        if self.proc is not None:
            self.proc.stdin.write(np.asarray(rgb, np.uint8).tobytes())

    def close(self):
        if self.proc is None:
            return None
        self.proc.stdin.close()
        err = self.proc.stderr.read().decode(errors="replace")
        code = self.proc.wait()
        if code != 0 or not self.path.exists():
            self.path.unlink(missing_ok=True)
            return f"ffmpeg failed: {err[:300]}"
        return None


def render(frames_iter, s, out_dir, name, meta=None, progress=None):
    """Write the frames: MP4 (when an encoder is found), the PNG frames zip, a poster and the settings JSON. Returns
    what was written."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    mp4 = out_dir / f"{name}.mp4"
    zpath = out_dir / f"{name}_frames.zip"
    writer = _Writer(mp4, s["width"], s["height"], s["fps"])
    n = s["frames"]
    poster_at = n // 2
    poster = None
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_STORED) as z:
        for k, fr in enumerate(frames_iter):
            arr = np.asarray(fr.convert("RGB"))
            writer.write(arr)
            buf = io.BytesIO()
            fr.save(buf, "PNG", optimize=False, compress_level=6)
            z.writestr(f"frames/frame_{k + 1:04d}.png", buf.getvalue())
            if k in (0, poster_at):
                poster = buf.getvalue()
            if progress:
                progress(k + 1, n)
        info = {**(meta or {}), "settings": s, "frames": n, "fps": s["fps"], "size": [s["width"], s["height"]],
                "pattern": "frames/frame_%04d.png",
                "encode_hint": f"ffmpeg -framerate {s['fps']:g} -i frames/frame_%04d.png -c:v libx264 -crf 18 "
                               f"-pix_fmt yuv420p {name}.mp4"}
        z.writestr("movie.json", json.dumps(info, indent=1, default=str))
    err = writer.close()
    (out_dir / f"{name}_poster.png").write_bytes(poster or b"")
    files = {"frames_zip": zpath.name, "poster": f"{name}_poster.png"}
    if writer.exe and err is None and mp4.exists():
        files["mp4"] = mp4.name
    rec = {**(meta or {}), "name": name, "settings": s, "files": files,
           "encoder": "ffmpeg libx264 (H.264)" if "mp4" in files else None, "encoder_error": err,
           "frames": n, "seconds": round(n / s["fps"], 2)}
    (out_dir / f"{name}.json").write_text(json.dumps(rec, indent=1, default=str))
    return rec


def movie_name(s, source):
    from .artifacts import clean_id_part
    return clean_id_part(f"{source}_{s['mode']}")[:60]
