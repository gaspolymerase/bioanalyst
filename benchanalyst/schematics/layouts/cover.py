"""Journal covers: a hero subject at a focal point, motifs at three depths (far and soft, middle, near and out of
focus), an optional web of thin connections, on a mood's background. No text: the journal sets its masthead and
cover lines, so the top 18% and a lower-left block are kept free of the hero and the near motifs (a guides layer
shows these zones; it is hidden unless asked for).

The arrangement comes from a seeded Poisson-disc sample, so "seed" gives another composition of the same elements.
"""

import math
import random

from .. import glyphs as G
from .. import styles as S
from ..svg import esc, f
from .common import Ctx

ROUND_CELLS = {"cell", "t_cell", "b_cell", "nk_cell", "stem_cell", "cancer_cell", "neutrophil", "cell_blob", "yeast",
               "exosome", "vesicle", "organoid"}
HOLLOW = {"organoid", "vesicle", "exosome"}   # round, but nothing stands on their rim: a lumen or a membrane sac
SURFACE = {"receptor", "receptor_dimer", "gpcr", "channel", "transporter", "antibody", "glyco", "protein"}
FOCAL = {"right": (.64, .58), "left": (.36, .58), "center": (.5, .55), "low": (.5, .7)}


def _bg(doc, mood, W, H, fx, fy):
    st = doc.style
    if mood == "dark":
        c0, c1 = S.mix(st.color("accent_2"), "#05070A", .72), "#05070A"
    elif mood == "warm":
        c0, c1 = S.mix(st.color("accent"), "#FFF8F0", .86), S.mix(st.color("accent"), "#3A2418", .55)
    elif mood == "cool":
        c0, c1 = S.mix(st.color("accent_2"), "#F5FAFF", .85), S.mix(st.color("accent_2"), "#0E2236", .35)
    else:
        c0, c1 = "#FFFFFF", S.mix(st.color("accent_2"), "#FFFFFF", .8)
    doc.defs["g-cover-bg"] = (f'<radialGradient id="g-cover-bg" cx="{f(fx)}" cy="{f(fy)}" r="0.85">'
                              f'<stop offset="0" stop-color="{c0}"/><stop offset="1" stop-color="{c1}"/></radialGradient>')
    return f'<rect x="0" y="0" width="{f(W)}" height="{f(H)}" fill="url(#g-cover-bg)"/>'


def _poisson(rnd, W, H, r, n, reject, tries=30):
    pts = []
    attempts = 0
    while len(pts) < n and attempts < n * tries:
        attempts += 1
        x, y = rnd.uniform(-.05 * W, 1.05 * W), rnd.uniform(-.05 * H, 1.05 * H)
        if reject(x, y):
            continue
        if all((x - a) ** 2 + (y - b) ** 2 >= r * r for a, b in pts):
            pts.append((x, y))
    return pts


def layout(doc, spec, W):
    # a cover is a page drawn large: lines scale with it, or DNA and outlines vanish into hairlines
    base = doc.style
    fk = max(1.0, W / 240)
    doc.style = S.get({**base.tokens(), "base": base.key, "key": base.key, "name": base.name,
                       "stroke": base.stroke * fk, "line": base.line * fk})
    ctx = Ctx(doc, spec)
    st = doc.style
    H = doc.h
    rnd = random.Random(spec.get("seed", 7))
    fx, fy = FOCAL.get(spec.get("focal", "right"), FOCAL["right"])
    hx, hy = ctx.at("hero", fx * W, fy * H)
    hero = spec["hero"]
    hg = G.find(hero["glyph"]) or G.GLYPHS["cell"]
    hw = hero["scale"] * W * ctx.scale("hero")
    hh = hw * hg.h / hg.w
    mood = spec.get("mood", "dark")
    doc.add("background", _bg(doc, mood, W, H, hx / W, hy / H))
    mast = H * .18
    text_zone = (0, H * .78, W * .55, H)

    def in_text(x, y):
        return text_zone[0] <= x <= text_zone[2] and text_zone[1] <= y <= text_zone[3]

    def near_hero(x, y, pad=1.0):
        return ((x - hx) / (hw * .6 * pad)) ** 2 + ((y - hy) / (hh * .6 * pad)) ** 2 < 1

    motifs = [m for m in spec.get("motifs", [])]
    if not motifs:
        motifs = [{"glyph": "protein", "count": 30, "color": None}]
    total = sum(m["count"] for m in motifs)
    bag = []
    for m in motifs:
        bag += [m] * m["count"]
    rnd.shuffle(bag)
    # three depths: 50% far, 35% middle, 15% near
    n_far, n_mid = int(total * .5), int(total * .35)
    depth = ["far"] * n_far + ["mid"] * n_mid + ["near"] * (total - n_far - n_mid)
    far_pts = _poisson(rnd, W, H, W * .06, n_far, lambda x, y: False)
    mid_pts = _poisson(rnd, W, H, W * .09, n_mid, lambda x, y: near_hero(x, y, 1.15) or y < mast * .8 or in_text(x, y))
    near_pts = _poisson(rnd, W, H, W * .22, total - n_far - n_mid,
                        lambda x, y: near_hero(x, y, 1.4) or (y < mast and .1 * W < x < .9 * W) or in_text(x, y)
                        or (.15 * W < x < .85 * W and .15 * H < y < .85 * H))
    pts = {"far": iter(far_pts), "mid": iter(mid_pts), "near": iter(near_pts)}
    spec_d = {"far": (.035, .32, W * .004), "mid": (.07, .85, 0), "near": (.16, .55, W * .01)}
    placed_mid = []
    layers = {"far": [], "mid": [], "near": []}
    for m, d in zip(bag, depth):
        try:
            x, y = next(pts[d])
        except StopIteration:
            continue
        g = G.find(m["glyph"]) or G.GLYPHS["protein"]
        size, op, blur = spec_d[d]
        w = W * size * rnd.uniform(.7, 1.3)
        h = w * g.h / g.w
        col = S.resolve_color(m.get("color"), st, g.role)
        if mood == "dark" and d == "far":
            col = S.mix(col, "#000000", .25)
        rot = rnd.uniform(-35, 35) if g.category not in ("organisms", "lab") else rnd.uniform(-8, 8)
        filt = f' filter="{doc.blur_filter(blur)}"' if blur else ""
        body = G.draw(doc, g.name, x, y, w, h, color=col, params={"rotate": rot})
        layers[d].append(f'<g opacity="{f(op)}"{filt}>{body}</g>')
        if d == "mid":
            placed_mid.append((x, y))
    doc.add("far", f'<g id="motifs-far" class="sc-el sc-motifs" data-kind="motifs" data-depth="far">{"".join(layers["far"])}</g>')
    if spec.get("connections") and len(placed_mid) > 2:
        lines = []
        col = S.mix(st.color("accent_2"), "#FFFFFF" if mood == "dark" else "#000000", .3)
        for i, (x, y) in enumerate(placed_mid):
            near = sorted(placed_mid[:i] + placed_mid[i + 1:], key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)[:2]
            for (a, b) in near:
                mx, my = (x + a) / 2 + (b - y) * .15, (y + b) / 2 - (a - x) * .15
                lines.append(f'<path d="M{f(x)},{f(y)} Q{f(mx)},{f(my)} {f(a)},{f(b)}" fill="none" stroke="{col}" '
                             f'stroke-width="{f(W * .0012)}" stroke-opacity=".45"/>')
            if i % 3 == 0:          # a thread to the hero, ending at its rim (never across a lumen or a face)
                dd = math.hypot(x - hx, y - hy) or 1
                rim = .5 * min(hw, hh)
                ex, ey = hx + (x - hx) / dd * rim, hy + (y - hy) / dd * rim
                lines.append(f'<path d="M{f(x)},{f(y)} Q{f((x + ex) / 2)},{f((y + ey) / 2 - H * .03)} {f(ex)},{f(ey)}" '
                             f'fill="none" stroke="{col}" stroke-width="{f(W * .0009)}" stroke-opacity=".25"/>')
        doc.add("connections", f'<g id="connections" class="sc-el" data-kind="connections">{"".join(lines)}</g>')
    doc.add("mid", f'<g id="motifs-mid" class="sc-el sc-motifs" data-kind="motifs" data-depth="mid">{"".join(layers["mid"])}</g>')
    # the hero, with a glow behind
    hcol = ctx.color("hero", hero.get("color"), hg.role)
    doc.defs["g-glow"] = (f'<radialGradient id="g-glow"><stop offset="0" stop-color="{S.lighter(hcol, .3)}" '
                          f'stop-opacity=".55"/><stop offset="1" stop-color="{hcol}" stop-opacity="0"/></radialGradient>')
    parts = [f'<ellipse cx="{f(hx)}" cy="{f(hy)}" rx="{f(hw * .95)}" ry="{f(hh * .95)}" fill="url(#g-glow)"/>']
    if hg.category == "molecules" and any(m["glyph"] in ("dna", "rna", "mrna") for m in motifs):
        # a molecule on its substrate: a long strand through the hero, corner to corner
        strand = next(m["glyph"] for m in motifs if m["glyph"] in ("dna", "rna", "mrna"))
        L = math.hypot(W, H) * .9
        ang = math.degrees(math.atan2(H * .5, W)) * (1 if fx < .5 else -1)
        parts.append(G.draw(doc, strand, hx, hy + hh * .1, L, L * .07, params={"rotate": ang}))
    n = hero.get("count", 1)
    for i in range(n):
        if n == 1:
            ox = oy = 0
            s_ = 1
        else:
            a = i / n * 2 * math.pi + .4
            ox, oy = math.cos(a) * hw * .45, math.sin(a) * hh * .45
            s_ = .62
        parts.append(G.draw(doc, hg.name, hx + ox, hy + oy, hw * s_, hh * s_, color=hcol))
        if hg.name in ROUND_CELLS and hg.name not in HOLLOW and hero.get("decorate", True):
            # surface molecules around the rim, pointing outward: what makes a cell read as a cover subject
            sg = next((G.find(m["glyph"]) for m in motifs if m["glyph"] in SURFACE), None) or G.GLYPHS["receptor"]
            nrim = 22
            rx, ry = hw * s_ * .43, hh * s_ * .43
            for j in range(nrim):
                a = j / nrim * 2 * math.pi + rnd.uniform(-.06, .06)
                px, py = hx + ox + rx * math.cos(a), hy + oy + ry * math.sin(a)
                sw = hw * s_ * .085
                sh = sw * sg.h / sg.w
                ang = math.degrees(a) + 90
                if sg.membrane:     # a membrane protein sits across the rim; else it stands on it
                    cx_, cy_ = px, py
                else:
                    cx_, cy_ = px + math.cos(a) * sh * .45, py + math.sin(a) * sh * .45
                parts.append(G.draw(doc, sg.name, cx_, cy_, sw, sh, params={"rotate": ang}))
    doc.add("hero", f'<g id="hero" class="sc-el sc-hero" data-kind="hero" data-glyph="{hg.name}">{"".join(parts)}</g>')
    doc.box("hero", hx - hw / 2, hy - hh / 2, hw, hh, kind="hero", glyph=hg.name)
    doc.add("near", f'<g id="motifs-near" class="sc-el sc-motifs" data-kind="motifs" data-depth="near">{"".join(layers["near"])}</g>')
    show = spec.get("show_guides")
    disp = "" if show else ' display="none"'
    doc.add("guides", f'<g id="guides" class="sc-guides"{disp}><rect x="{f(W * .03)}" y="{f(H * .02)}" width="{f(W * .94)}" '
                      f'height="{f(mast - H * .02)}" fill="none" stroke="#FF3B30" stroke-width="1" stroke-dasharray="6 4"/>'
                      f'<rect x="{f(W * .03)}" y="{f(text_zone[1])}" width="{f(text_zone[2] - W * .03)}" '
                      f'height="{f(H * .2)}" fill="none" stroke="#FF3B30" stroke-width="1" stroke-dasharray="6 4"/>'
                      f'<text x="{f(W * .05)}" y="{f(H * .05)}" font-size="{f(W * .025)}" fill="#FF3B30" '
                      f'font-family="{esc(st.font)}">Masthead: kept clear</text>'
                      f'<text x="{f(W * .05)}" y="{f(text_zone[1] + W * .04)}" font-size="{f(W * .025)}" fill="#FF3B30" '
                      f'font-family="{esc(st.font)}">Cover lines</text></g>')
    doc.h = H
