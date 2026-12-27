"""Rebuild from an example: a schematic dropped on the page is read for its style, and (once a vision model is
served) for its content.

Engine A, here and now, no model: classical image analysis measures the background, the ink, the palette (k-means
in CIELAB on the coloured pixels, ranked by share), whether shapes are outlined and shaded, how much of the page is
used, the panel grid (figgrid.py) and the page's proportions. From these it proposes a style (a base style with the
measured colours mapped onto roles) and a kind. Nothing of the image is kept but these numbers.

Engine B, held: a vision-language model (Qwen4, to be served on the lab's GPU; Claude Code also reads images) is
asked for a spec of what the example shows, using the same guide as drafting (spec.guide). vision_messages() builds
the request, from_vision() reads the reply; the endpoint calls it only when vision is switched on
(cfg.schematic_vision, or BIOANALYST_SCHEMATIC_VISION=1), which is off until the server is chosen.

    analyze(image_bytes) -> card            {background, ink, palette, outline, shading, density, aspect, grid,
                                             kind_guess, style: {base, tokens..., palette}, notes}
    style_from_card(card, name) -> dict     a user style (styles.get accepts it)
    vision_messages(image_bytes, kind=None, mime="image/png") -> messages
    from_vision(reply) -> (spec, notes, problems)
"""

import base64
import colorsys
import math

import numpy as np

from . import spec as P
from . import styles as S

ROLE_ORDER = ("accent", "accent_2", "protein", "receptor", "ligand", "kinase", "enzyme", "tf", "pathogen",
              "mitochondrion", "small_molecule", "drug", "rna", "dna")


def _load(image_bytes):
    from ..figmatch import _load as load
    return load(image_bytes, max_side=700)


def _lab(rgb):
    """rgb (n, 3) 0-1 -> CIELAB (n, 3)."""
    c = np.where(rgb > .04045, ((rgb + .055) / 1.055) ** 2.4, rgb / 12.92)
    M = np.array([[.4124, .3576, .1805], [.2126, .7152, .0722], [.0193, .1192, .9505]])
    xyz = c @ M.T / np.array([.95047, 1.0, 1.08883])
    fx = np.where(xyz > .008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * fx[:, 1] - 16, 500 * (fx[:, 0] - fx[:, 1]), 200 * (fx[:, 1] - fx[:, 2])], 1)


def _hex(rgb):
    return S.hexc(*(float(v) * 255 for v in rgb))


def _kmeans(X, k, iters=20):
    """Deterministic k-means (initial centres spread along lightness and hue)."""
    order = np.lexsort((np.arctan2(X[:, 2], X[:, 1]), X[:, 0]))
    C = X[order[np.linspace(0, len(X) - 1, k).astype(int)]].copy()
    for _ in range(iters):
        d = ((X[:, None, :] - C[None]) ** 2).sum(-1)
        lab = d.argmin(1)
        for j in range(k):
            m = lab == j
            if m.any():
                C[j] = X[m].mean(0)
    return C, lab


def analyze(image_bytes):
    try:
        a = _load(image_bytes)
    except Exception as e:   # noqa: BLE001
        raise ValueError(f"not an image the app can read ({type(e).__name__})") from None
    H, W = a.shape[:2]
    if H < 40 or W < 40:
        raise ValueError("the image is too small to read")
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    q = np.round(border * 15).astype(int)                 # the most common border colour, not a blend of several
    keys, counts = np.unique(q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2], return_counts=True)
    top = keys[counts.argmax()]
    m = (q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]) == top
    bg = np.median(border[m], 0)
    px = a.reshape(-1, 3)
    diff = np.abs(px - bg).max(1)
    fg = px[diff > .08]
    density = float(len(fg) / len(px))
    notes = []
    if len(fg) < 50:
        raise ValueError("the image looks empty")
    bg_l = float(_lab(bg[None])[0, 0])
    dark = bg_l < 40
    lum = fg @ np.array([.299, .587, .114])
    mx, mn = fg.max(1), fg.min(1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
    ink_px = fg[(lum < .3) if not dark else (lum > .8)]
    ink = _hex(np.median(ink_px, 0)) if len(ink_px) > 20 else ("#1A1A1A" if not dark else "#ECEFF3")
    col = fg[sat > .18]
    palette = []
    shading = 0.0
    if len(col) > 40:
        rng = np.random.default_rng(0)
        sample = col[rng.choice(len(col), min(len(col), 12000), replace=False)]
        X = _lab(sample)
        k = int(min(8, max(2, round(math.sqrt(len(sample) / 300)))))
        C, lab = _kmeans(X, k)
        shares = np.bincount(lab, minlength=k) / len(lab)
        # merge clusters closer than dE 12
        groups = []
        for j in np.argsort(-shares):
            for g in groups:
                if np.linalg.norm(C[j] - C[g[0]]) < 12:
                    g.append(j)
                    break
            else:
                groups.append([j])
        for g in groups:
            m = np.isin(lab, g)
            share = float(m.mean())
            if share < .02:
                continue
            rgb = np.median(sample[m], 0)
            l_std = float(X[m, 0].std())
            shading = max(shading, l_std if share > .1 else 0)
            h, li, s_ = colorsys.rgb_to_hls(*rgb)
            palette.append({"hex": _hex(rgb), "share": round(share, 3), "lightness": round(li, 2),
                            "saturation": round(s_, 2)})
    # outlines: dark (or light) pixels hugging coloured regions
    edge_frac = float(len(ink_px) / max(1, len(fg)))
    outline = "ink" if edge_frac > .25 and not palette else ("darker" if edge_frac > .05 else "none")
    gradient = shading > 9
    grid = None
    try:
        from ..figgrid import detect
        grid = detect(a)
    except Exception:   # noqa: BLE001
        grid = None
    aspect = round(H / W, 3)
    if aspect > 1.15 and density > .5:
        kind = "cover"
    elif aspect < .42:
        kind = "experiment" if len(palette) >= 2 else "sequence"
    else:
        kind = "model"
    warm_paper = (not dark) and bg[0] > bg[2] + .015 and bg_l > 92
    if dark:
        base = "dark"
    elif not palette:
        base = "line"
    elif gradient:
        base = "cell"
    elif warm_paper:
        base = "conjecture"
    else:
        base = "nature"
    roles = {}
    vivid = sorted(palette, key=lambda c: (-c["saturation"] * (1 - abs(c["lightness"] - .5)), -c["share"]))
    # a filled shape must stand off the page: colours too close to the background go to no role
    vivid = [c for c in vivid if S.contrast(c["hex"], _hex(bg)) >= 1.7]
    for role, c in zip(ROLE_ORDER, vivid):
        roles[role] = c["hex"]
    light = [c for c in palette if c["lightness"] > .72]
    if light and not dark:            # compartments are pale washes on a light page; a dark style keeps its own
        roles["cell"] = light[0]["hex"]
        roles["nucleus"] = (light[1] if len(light) > 1 else light[0])["hex"]
    if roles.get("accent"):
        roles["inhibit"] = roles["accent"]
        roles["highlight"] = roles["accent"]
    style = {"base": base, "name": "From example", "bg": _hex(bg), "ink": ink,
             "fill": "gradient" if gradient else ("none" if base == "line" else "flat"),
             "outline": outline if base != "line" else "ink", "palette": roles}
    if not palette:
        notes.append("No colours found: the example is drawn in line art")
    if density < .08:
        notes.append("Mostly white space: a sparse, minimal look")
    return {"background": _hex(bg), "ink": ink, "palette": palette, "outline": outline,
            "shading": round(shading, 1), "gradient": gradient, "density": round(density, 3), "aspect": aspect,
            "grid": grid, "kind_guess": kind, "style": style, "notes": notes,
            "vision": {"status": "held", "text": "Reading the content (elements, labels, arrows) waits for the vision "
                                                 "model (Qwen4, served with its vision tower) to be switched on."}}


def style_from_card(card, name="From example"):
    st = dict(card.get("style") or {})
    st["name"] = name or st.get("name") or "From example"
    st["key"] = "lab-" + P.slug(st["name"], "style")
    st["use"] = "Measured from an example figure"
    return st


# ------------------------------------------------------------------ engine B (held until the vision model is served)
VISION_TASK = """Look at this scientific schematic and write the spec that would draw the same figure: the same
kind, elements, labels, groups, steps, compartments and relations, in the same order. Read every label you can; use
the nearest element name from the list for each drawn object. Do not copy decorative detail that carries no meaning.
Reply with the JSON object only."""


def vision_messages(image_bytes, kind=None, mime="image/png"):
    url = f"data:{mime};base64,{base64.b64encode(image_bytes).decode()}"
    return [{"role": "system", "content": P.guide(kind)},
            {"role": "user", "content": [{"type": "text", "text": VISION_TASK},
                                         {"type": "image_url", "image_url": {"url": url}}]}]


def from_vision(reply):
    spec, notes = P.normalize(P.parse_json(reply))
    return spec, notes, P.validate(spec)
