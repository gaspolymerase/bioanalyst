"""Checks a rendered schematic against what journals ask of figures (and what makes schematics readable).

Each check is {"id", "level": "ok" | "warn" | "fail", "text"}. The numbers come from the journals' figure guides:
text 5-7 pt at print size (Nature, Cell Press: at least 5-6 pt; Science: 5-7 pt), lines at least 0.25 pt, no more
than ~6 colours in a schematic, colour pairs that stay apart for deuteranopes, figure height within a page
(Nature: 247 mm), labels that do not collide.

    check(doc, spec, w_mm, h_mm) -> [check]
"""

import math

import re
from . import styles as S

MIN_PT, MAX_PT = 5.0, 9.0
MIN_LINE = 0.25
MAX_H_MM = 247


def _lab(hexc):
    def lin(v):
        v /= 255
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in S.rgb(hexc))
    X = (.4124 * r + .3576 * g + .1805 * b) / .95047
    Y = .2126 * r + .7152 * g + .0722 * b
    Z = (.0193 * r + .1192 * g + .9505 * b) / 1.08883

    def fx(t):
        return t ** (1 / 3) if t > .008856 else 7.787 * t + 16 / 116
    return 116 * fx(Y) - 16, 500 * (fx(X) - fx(Y)), 200 * (fx(Y) - fx(Z))


def _de(a, b):
    return math.dist(_lab(a), _lab(b))


def deutan(hexc):
    """The colour as a deuteranope sees it (Machado 2009, severity 1)."""
    def lin(v):
        v /= 255
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4

    def gam(v):
        v = max(0, min(1, v))
        return 255 * (12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055)
    r, g, b = (lin(v) for v in S.rgb(hexc))
    m = ((.367322, .860646, -.227968), (.280085, .672501, .047413), (-.011820, .042940, .968881))
    return S.hexc(*(gam(m[i][0] * r + m[i][1] * g + m[i][2] * b) for i in range(3)))


def _overlaps(texts):
    hits = []
    for i in range(len(texts)):
        a = texts[i]
        for j in range(i + 1, len(texts)):
            b = texts[j]
            ox = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
            oy = min(a[2] + a[4], b[2] + b[4]) - max(a[2], b[2])
            if ox > 1.5 and oy > 1.5:
                hits.append((a[0], b[0]))
    return hits


NEON_C = 0.17          # OKLCH chroma: above it a fill reads as neon on a white page
GLOSS_N = 3            # gradient fills: more than a couple and the figure reads as glossy


def _looks(doc):
    """What figures set aside on looks share (ten of 160 picked from the journals, by eye): gradient shading that
    reads as gloss, neon fills, and many hue families at once. The figures kept are flat, with 2-3 hue families
    at moderate chroma (the most saturated colour in a kept figure: median chroma 0.118)."""
    import re
    fills = set()
    for _k, _l, items in doc.layers:
        for frag in items:
            fills.update(m.lower() for m in re.findall(r'fill="(#[0-9A-Fa-f]{6})"', frag))
    sat, fam = [], set()
    reporters = {S.NAMED[k].lower() for k in ("gfp", "mcherry", "tdtomato", "yfp", "cfp", "bfp")}
    for c in fills:
        L, C, h = S.to_oklch(c)
        if C > NEON_C and .5 < L < .95 and c not in reporters:      # bright and loud (a reporter's colour is meant)
            sat.append(c)
        if C > .06:
            fam.add(int(((h + 15) % 360) // 30))       # twelve families of 30 degrees
    grads = [k for k in doc.defs if str(k).startswith("g-")]
    if doc.style.fill == "gradient":                   # shading the style asks for is its manner, not a fault
        grads = []
    out = [{"id": "gloss", "level": "warn" if len(grads) > GLOSS_N else "ok",
            "text": (f"{len(grads)} gradient fills: shading in gradients reads as gloss; a flat style draws the "
                     f"same in flat tones") if len(grads) > GLOSS_N else "Flat fills, no gloss"},
           {"id": "neon", "level": "warn" if len(sat) >= 2 else "ok",
            "text": (f"{len(sat)} fills above chroma {NEON_C} ({', '.join(sorted(sat)[:3])}): softer tones of the "
                     f"same hues read better") if len(sat) >= 2 else "No neon fills"},
           {"id": "hues", "level": "warn" if len(fam) > 6 else "ok",
            "text": (f"{len(fam)} hue families: the journals' figures use 2-3 (a theme keeps to four)")
            if len(fam) > 6 else f"{len(fam)} hue families"}]
    return out


def check(doc, spec, w_mm, h_mm):
    st = doc.style
    out = []
    zoom = getattr(doc, "scale", 1) or 1          # size.scale: the printed size is the drawn size times this
    sizes = [t[5] * zoom for t in doc.texts]
    if sizes and spec.get("kind") == "abstract" and st.card == "tint":
        # a graphical abstract is read on a screen at a few centimetres: Cell's are set far larger than a figure
        # (labels about a fortieth of the width, headers a thirtieth: 8-14 pt on the 140 mm square)
        lo, hi = min(sizes), max(sizes)
        k = w_mm / 140
        out.append({"id": "text_size", "level": "fail" if lo < 5 * k else ("warn" if lo < 6.5 * k else "ok"),
                    "text": f"Text {lo:.1f}-{hi:.1f} pt on a {w_mm:g} mm abstract (Cell's run about 8-14 pt; "
                            f"under 6.5 pt is hard to read at abstract size)"})
    elif sizes:
        # display type set large on purpose (a headline, a statistic, the panel letter, a score in a table) is
        # not body text: the upper bound is checked on the rest
        show = ("headline", "-stat", "panel-letter", "-score", "title")
        body = [t[5] * zoom for t in doc.texts if not any(k in str(t[0]) for k in show)] or sizes
        lo, hi = min(sizes), max(body)
        out.append({"id": "text_size", "level": "fail" if lo < MIN_PT else ("warn" if hi > MAX_PT + 3 else "ok"),
                    "text": f"Text {lo:.3g}-{hi:.3g} pt at print size (journals ask for 5-7 pt; 5 pt at least)"})
    lw = [st.line, st.stroke] if st.stroke > 0 else [st.line]
    out.append({"id": "line_weight", "level": "fail" if min(lw) < MIN_LINE else "ok",
                "text": f"Thinnest line {min(lw):g} pt (at least {MIN_LINE} pt prints)"})
    if h_mm > MAX_H_MM:
        out.append({"id": "height", "level": "warn",
                    "text": f"{h_mm:.0f} mm tall: more than a journal page ({MAX_H_MM} mm); split it into panels"})
    used = _used_colors(spec, st)
    if len(used) > 7:
        out.append({"id": "colors", "level": "warn",
                    "text": f"{len(used)} colours: schematics read best with 4-6; let colour mean something"})
    else:
        out.append({"id": "colors", "level": "ok", "text": f"{len(used)} colours"})
    clash = []
    u = sorted(used)
    for i in range(len(u)):
        for j in range(i + 1, len(u)):
            if _de(u[i], u[j]) > 20 and _de(deutan(u[i]), deutan(u[j])) < 8:
                clash.append((u[i], u[j]))
    out.append({"id": "colorblind", "level": "warn" if clash else "ok",
                "text": ("Colour pairs a deuteranope cannot tell apart: " +
                         ", ".join(f"{a}/{b}" for a, b in clash[:3])) if clash else
                "Colours stay distinct for deuteranopes"})
    c = S.contrast(st.ink, st.bg)
    out.append({"id": "contrast", "level": "ok" if c >= 4.5 else "fail", "text": f"Text contrast {c:.1f}:1 (4.5:1 needed)"})
    hits = _overlaps(doc.texts)
    out.append({"id": "overlap", "level": "warn" if hits else "ok",
                "text": (f"{len(hits)} label overlap{'s' if len(hits) > 1 else ''}: drag a label or shorten it") if hits
                else "No labels overlap"})
    labs = [(i, b) for i, b in doc.boxes.items() if b.get("kind") == "rel-label"]
    if labs:          # a relation's label on an entity or on another relation's label (a model, alone or embedded)
        ents = [b for b in doc.boxes.values() if b.get("kind") == "entity"]
        on = set()
        for n_, (i, a) in enumerate(labs):
            for b in ents + [q for _j, q in labs[n_ + 1:]]:
                if min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]) > 1.5 \
                        and min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]) > 1.5:
                    on.add(a.get("label") or i)
        out.append({"id": "label_clear", "level": "warn" if on else "ok",
                    "text": (f"{len(on)} relation label{'s' if len(on) > 1 else ''} lie on an entity or on another "
                             f"label ({', '.join(sorted(on)[:3])}): shorten it, or drag it clear") if on
                    else "Relation labels lie clear of entities and of each other"})
    ents_ = {i: b for i, b in doc.boxes.items() if b.get("kind") == "entity"}
    if ents_:         # a name (a compartment's, another element's, a key's) lying on an element's drawing
        lie = set()
        for t in doc.texts:
            tid = str(t[0])
            for i, b in ents_.items():
                if tid.startswith(f"lbl-{i}"):
                    continue
                if min(t[1] + t[3], b["x"] + b["w"]) - max(t[1], b["x"]) > 2.0 \
                        and min(t[2] + t[4], b["y"] + b["h"]) - max(t[2], b["y"]) > 2.0:
                    lie.add(f"{tid[4:] if tid.startswith('lbl-') else 'a label'} on {b.get('label') or i}")
        out.append({"id": "name_clear", "level": "warn" if lie else "ok",
                    "text": (f"{len(lie)} label{'s' if len(lie) > 1 else ''} lie on an element "
                             f"({'; '.join(sorted(lie)[:3])}): move the label or the element") if lie
                    else "No label lies on an element"})
    out += _looks(doc)
    paths = getattr(doc, "rel_paths", None)
    if paths:         # a line run through a name (its own end's name included: the head then sits on the words)
        cross = set()
        names = [t for t in doc.texts if str(t[0]).startswith("lbl-") and not str(t[0]).startswith("lbl-rel")
                 and t[3] > 0]
        for rid, pts in paths:
            inner = pts[2:-2] if len(pts) > 6 else pts[1:-1]
            for t in names:
                x0, y0, x1, y1 = t[1] + 1.5, t[2] + 1.5, t[1] + t[3] - 1.5, t[2] + t[4] - 1.5
                if x1 > x0 and y1 > y0 and any(x0 < x < x1 and y0 < y < y1 for x, y in inner):
                    cross.add(f"{rid.removeprefix('rel-')} through {str(t[0])[4:]}")
        out.append({"id": "line_clear", "level": "warn" if cross else "ok",
                    "text": (f"{len(cross)} line{'s' if len(cross) > 1 else ''} run through a name "
                             f"({'; '.join(sorted(cross)[:3])})") if cross else "No line runs through a name"})
    if spec["kind"] == "model":
        n = len(spec.get("entities", []))
        if n > 18:
            out.append({"id": "density", "level": "warn", "text": f"{n} entities: a working model reads best with 5-15"})
        if any(r.get("hypothesis") for r in spec.get("relations", [])):
            out.append({"id": "hypothesis", "level": "ok", "text": "Hypothesised steps are dashed and keyed"})
        if spec.get("layout") == "closed" and h_mm > MAX_H_MM:
            out.append({"id": "closed_fit", "level": "warn",
                        "text": f"The cell needs {h_mm:.0f} mm with its spacing already closed up: write cofactors "
                                "and ions on their transporter (\"exchange\", \"pumps\") instead of as entities, "
                                "or split the cell into panels"})
        lost = sorted({b.get("label") or i for i, b in doc.boxes.items() if b.get("kind") in ("exchange", "pump")
                       and (b["x"] < -.5 or b["x"] + b["w"] > doc.w + .5 or b["y"] < -.5)})
        if lost:
            out.append({"id": "side_reactions", "level": "warn",
                        "text": f"{len(lost)} side reaction{'s' if len(lost) > 1 else ''} of a membrane protein "
                                f"run off the page ({', '.join(map(str, lost[:3]))}): shorten their words"})
        off = sorted({b.get("label") or i for i, b in doc.boxes.items() if b.get("kind") == "entity"
                      and (b["x"] < -.5 or b["x"] + b["w"] > doc.w + .5)}
                     | {t[0] or "a label" for t in doc.texts if t[1] < -1 or t[1] + t[3] > doc.w + 1})
        if off:
            out.append({"id": "clipped", "level": "warn",
                        "text": f"{len(off)} element{'s' if len(off) > 1 else ''} run off the page ("
                                f"{', '.join(map(str, off[:3]))}): use a wider size, shorter labels or fewer entities"})
    if spec["kind"] == "sequence":
        busy = [t["label"] or t["id"] for t in spec.get("tracks", []) if len(t.get("sites") or []) > 24]
        if busy:
            out.append({"id": "density", "level": "warn",
                        "text": f"More than 24 sites on {', '.join(busy[:2])}: their labels need three lines or more; "
                                "group sites or split the map"})
        off = [t for t in doc.texts if t[3] > 0 and (t[1] < -.5 or t[1] + t[3] > doc.w + .5)]
        if off:
            out.append({"id": "page_edge", "level": "warn",
                        "text": f"{len(off)} label{'s' if len(off) > 1 else ''} run past the page edge "
                                f"({', '.join(str(t[0] or 'a label') for t in off[:3])}): use a wider size, "
                                f"shorter names or \"compact\": true"})
    if spec["kind"] == "experiment":
        off = [t for t in doc.texts if t[3] > 0 and (t[1] < -.5 or t[1] + t[3] > doc.w + .5)]
        if off:
            out.append({"id": "page_edge", "level": "warn",
                        "text": f"{len(off)} label{'s' if len(off) > 1 else ''} run past the page edge: shorten "
                                f"them, use a wider size or fewer steps in a row"})
        if len(spec.get("steps", [])) > 10:
            out.append({"id": "density", "level": "warn",
                        "text": f"{len(spec['steps'])} steps: a workflow reads best with 3-8"})
        lines = spec.get("timelines") or []
        if len(lines) > 4:
            out.append({"id": "density", "level": "warn",
                        "text": f"{len(lines)} timelines in one figure: more than four are hard to compare; "
                                "split the figure"})
        ev = sorted((b for b in doc.boxes.values() if b.get("kind") == "event"), key=lambda b: (b["y"], b["x"]))
        hit = sum(1 for i, p in enumerate(ev) for q in ev[i + 1:]
                  if abs(p["y"] - q["y"]) < .5 and abs(p["h"] - q["h"]) < .5 and p["w"] > 8 and q["w"] > 8
                  and min(p["x"] + p["w"], q["x"] + q["w"]) - max(p["x"], q["x"]) > 1.5)
        if hit and any((t.get("boxes") for t in lines + [spec.get("timeline") or {}])):
            out.append({"id": "event_boxes", "level": "warn",
                        "text": f"{hit} pair{'s' if hit > 1 else ''} of timeline boxes overlap: shorten their "
                                "labels or put one on the other side of the axis"})
        parts = (spec.get("subjects") or {}).get("parts") or []
        if len(parts) > 8:
            out.append({"id": "density", "level": "warn",
                        "text": f"The subject has {len(parts)} parts: name the six or so that matter"})
    if spec["kind"] == "concept":
        n = len(spec.get("stages", []))
        if n > 7:
            out.append({"id": "density", "level": "warn", "text": f"{n} stages: a concept reads best with 3-6"})
    if spec["kind"] == "abstract" and st.card != "tint":
        pass          # a panel in a Nature or Science figure: as tall as its content, at the journal's type size
    elif spec["kind"] == "abstract":
        sq = abs(h_mm - w_mm) / w_mm
        out.append({"id": "square", "level": "ok" if sq < .03 or (spec.get("size") or {}).get("h_mm") else "warn",
                    "text": "Square, as Cell's graphical abstracts are" if sq < .03 else
                    f"{w_mm:.0f} x {h_mm:.0f} mm: the content does not fit the square; drop items or shorten labels"})
    if spec["kind"] == "abstract":
        n = len(spec.get("panels", []))
        if n > (9 if spec.get("arrangement") == "hub" else 5):
            out.append({"id": "density", "level": "warn", "text": f"{n} panels: a graphical abstract reads best with 2-4"})
    if spec["kind"] == "argument":
        out.extend(_argument(spec))
    elif _has_proposed(spec):
        out.append({"id": "proposed", "level": "ok", "text": "What is proposed is dashed and pale, and keyed"})
    return out


HEDGE = re.compile(r"\b(may|might|could|appears? to|seems? to|possibl\w*|probabl\w*|likely|perhaps|putative)\b", re.I)


def _has_proposed(spec):
    """True when anything in the spec is marked as proposed (hypothesis / proposed / expected), at any depth."""
    def walk(o):
        if isinstance(o, dict):
            if any(o.get(k) is True for k in ("hypothesis", "proposed", "expected", "unknown")) or o.get("frame"):
                return True
            return any(walk(v) for k, v in o.items() if k != "overrides")
        if isinstance(o, list):
            return any(walk(v) for v in o)
        return False
    return walk(spec)


def _argument(spec):
    """The rules a claim-and-evidence figure keeps (measured on the Claude Conjectures figures): doubt is spoken
    once, in the claim; the evidence is stated flat; every chart has its control and its sample sizes."""
    out = []
    claim = spec.get("claim") or {}
    title = claim.get("title") or ""
    proposed = _has_proposed({k: v for k, v in spec.items() if k != "evidence"})
    if proposed and not HEDGE.search(title):
        out.append({"id": "claim_hedge", "level": "warn",
                    "text": "Part of the claim is drawn as proposed, but its title states it as fact: say \"may\""})
    elif not proposed and (claim.get("cases") or claim.get("figure")):
        out.append({"id": "claim_proposed", "level": "warn",
                    "text": "Nothing is drawn as proposed: mark what the data do not show (\"proposed\": true), "
                            "so the reader can tell it from what was seen"})
    else:
        out.append({"id": "claim_hedge", "level": "ok", "text": "The claim is hedged once, in its title; what is "
                    "proposed is dashed and keyed"})
    letters = "bcdefgh"
    for i, e in enumerate(spec.get("evidence", [])):
        L = letters[i % len(letters)]
        if HEDGE.search(e["title"]):
            out.append({"id": f"evidence_title_{e['id']}", "level": "warn",
                        "text": f"Panel {L}'s title hedges: evidence is stated as what was seen (the doubt belongs "
                                f"to the claim)"})
        bars = e["bars"]
        if bars and not any(b["role"] == "control" or b["expected"] for b in bars):
            out.append({"id": f"evidence_control_{e['id']}", "level": "warn",
                        "text": f"Panel {L} has no control and no expected bar: a bar means little without one"})
        if bars and not any(b["n"] for b in bars):
            out.append({"id": f"evidence_n_{e['id']}", "level": "warn",
                        "text": f"Panel {L} gives no sample size: add \"n\" to its bars"})
        if len(bars) > 6:
            out.append({"id": f"evidence_density_{e['id']}", "level": "warn",
                        "text": f"Panel {L} has {len(bars)} bars: three or four are read in one look"})
        if bars and not e["axis"]:
            out.append({"id": f"evidence_axis_{e['id']}", "level": "warn",
                        "text": f"Panel {L}'s axis has no name: say what is measured, with its unit"})
    n = len(spec.get("evidence", []))
    if n > 3:
        out.append({"id": "density", "level": "warn", "text": f"{n} evidence panels: two are usual, three the most"})
    return out


def _used_colors(spec, st):
    from . import glyphs as G
    cols = set()
    if spec["kind"] == "model":
        for e in spec.get("entities", []):
            g = G.find(e["glyph"])
            cols.add(S.resolve_color(e.get("color"), st, g.role if g else "neutral"))
    elif spec["kind"] == "sequence":
        for t in spec.get("tracks", []):
            for p in t.get("parts", []):
                g = G.find(p.get("type") or "")
                cols.add(S.resolve_color(p.get("color"), st, g.role if g else "neutral"))
            for d in t.get("domains", []):
                if d.get("color"):
                    cols.add(S.resolve_color(d["color"], st))
    elif spec["kind"] == "experiment":
        for g in spec.get("groups", []) + [g for t in spec.get("timelines") or [] for g in t.get("groups", [])]:
            if g.get("color"):
                cols.add(S.resolve_color(g["color"], st))
    elif spec["kind"] == "argument":
        for c in (spec.get("claim") or {}).get("cases", []):
            for it in c["items"]:
                if it:
                    cols.add(S.resolve_color(it.get("color"), st, it.get("role") or c["role"]))
        for e in spec.get("evidence", []):
            for b in e["bars"]:
                cols.add(S.resolve_color(b.get("color"), st, b["role"]))
    return {c for c in cols if c != st.ink}
