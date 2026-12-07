"""The Figures editor's edits: a declarative presentation layer over the final figures (REDESIGN §3.5, Phase 3).

The figures are drawn only from stored results (figures.py). What the scientist changes in the editor is kept apart,
as data keyed by the stable element ids figures.py gives every text and mark it draws:

    {"v": 1,
     "text": {panel id: {element id: {"text": "...", "size": 7.0}}},     titles, axis labels, legend entries, sizes
     "annotations": {panel id: [{"id": "n1", "text": "...", "x": .5, "y": .1, "size": 7}]},  x, y: 0-1 from top left
     "colors": {series name: "#rrggbb"},           a group's (or, with no groups, a sample's) colour in every panel
     "layout": {"journal": "double", "panels": [{"id", "x_mm", "y_mm", "w_mm"}]},   the figure page; order = letters
     "letters": {"size": 10, "text": {panel id: "a"}},
     "hidden": [panel id],
     -- the figure system (v2, all optional) --
     "preset": "nature",                            the journal preset (figstyle.JOURNALS); page widths, text limits
     "palette": "muted",                            a categorical palette preset (figstyle.PALETTES)
     "continuous": "cividis",                       the map of densities and heat maps (viridis, cividis)
     "diverging": "puor",                           the map of data with a midpoint (z-score heat maps)
     "text_size": 7,                                the figure's text size (kept within the preset's limits)
     "show_as": {"*": "box", panel id: "km"},       each panel's chart type (figcharts.py); "*" for every group panel
     "details": {"*": {...}, panel id: {...}},      point size, error bars, axis range ... (figstyle.DETAILS)
     "shown_extra": [panel id],                     layout-only panels (figpanels.py) shown without a layout
     "layout_template": "flow_b",                   the layout picked from the gallery (figlayouts.py)
     "match": {...},                                what "match an example figure" applied, and what it clamped
     "lab_style": {"slug", "name"}}                 the lab style last applied (web_figures.py), for the workflow page
Text edits may also move a text ({"dx": pt, "dy": pt}, from where it was drawn) and colour it ({"color": "#hex"}).

Element ids (figures.py assigns them; each is also the SVG id of the drawn element):
    ba-ax<k>-title, -title-l, -title-r, ba-fig-suptitle        titles: text and size
    ba-ax<k>-xlabel, -ylabel                                    axis labels: text (the unit kept) and size
    ba-ax<k>-xticks, -yticks                                    tick labels: size only (the numbers are data)
    ba-ax<k>-legend-<entry>, ba-ax<k>-legendtitle               legend entries: text and size
    ba-ax<k>-text<i>, ba-fig-text<i>                            labels drawn from the data (p-values...): size only
    ba-ann-<id>                                                 annotations the scientist added: text, size, place
    ba-ax<k>-data<i>                                            data marks (bars, points, curves, error bars,
                                                                images): never editable, their values are stored
Every edit set saved is a version (the versions.py pattern): final_figures/edits/versions/<n>.json holds the edit set
and its parent, final_figures/edits/current.json points at the current one; undo moves the pointer to the parent and
redo moves it back; nothing is deleted. final_figures/figure_edits.json is the current edit set, next to panels.json:
figures.build() applies it whenever panels are drawn, so edits survive a redraw, carry over to a new version of the
analysis (inherit()) and reach every export (SVG, PDF, PNG).

    load(run_dir) -> edit set          validate(edits, ...) -> warnings, or raises Refused
    save / undo / redo / history       palette_check({name: hex}) -> colour-blind contrast of a set of colours
"""

import copy
import json
import math
import re
import threading
import time
from pathlib import Path

OUT = "final_figures"
FILE = "figure_edits.json"
MIN_PT = 6.0                    # figures.MIN_PT: the smallest text at the printed size
MAX_PT = 24.0
MIN_PANEL_MM = 35.0             # narrower than this, panel text no longer fits at 6 pt
GAP_MM = 4.0                    # between panels on the page: two 85 mm panels fill a 174 mm page
JOURNAL_WIDTHS = {"single": 85.0, "onehalf": 114.0, "double": 174.0}
JOURNAL_NAMES = {"single": "single column", "onehalf": "1.5 columns", "double": "double column"}
OKABE_ITO = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#000000"]
CVD_MIN_DE = 10.0               # CIEDE2000 distance two series need under every simulated vision to stay apart

_LOCK = threading.RLock()
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


class Refused(ValueError):
    """An edit that would break a figure rule (data marks, units, the 6 pt minimum, the page width)."""


def empty():
    return {"v": 2, "text": {}, "annotations": {}, "colors": {}, "layout": None, "letters": {}, "hidden": [],
            "preset": None, "palette": None, "continuous": None, "diverging": None, "text_size": None, "show_as": {},
            "details": {},
            "shown_extra": [], "layout_template": None, "match": None, "lab_style": None}


def is_empty(e):
    e = normalize(e)
    return not any(e[k] for k in e if k != "v")


def normalize(e):
    out = empty()
    for k, v in (e or {}).items():
        if k in out and v is not None:
            out[k] = copy.deepcopy(v)
    out["v"] = 2
    return out


def _read(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, json.JSONDecodeError):
        return default


def _write(p, obj):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(obj, indent=1))
    tmp.replace(p)


# ------------------------------------------------------------------ element ids and what may change on each
ROLES = [  # (pattern, role, text editable, size editable)
    (r"^ba-ax\d+-data\d+$", "data", False, False),
    (r"^ba-ax\d+-[xy]ticks$", "ticks", False, True),
    (r"^ba-ax\d+-[xy]label$", "axis label", True, True),
    (r"^ba-ax\d+-title(-[lr])?$|^ba-fig-suptitle$", "title", True, True),
    (r"^ba-(ax\d+|fig)-legend(\d+)?-[a-z0-9-]+$|^ba-(ax\d+|fig)-legendtitle(\d+)?$", "legend", True, True),
    (r"^ba-(ax\d+|fig)-text\d+$", "label", False, True),
    (r"^ba-ann-[a-z0-9]{1,24}$", "annotation", True, True),
]
WHY_LOCKED = {
    "data": "Data marks are drawn from the stored results: their values cannot be changed here.",
    "ticks": "Tick labels are the axis numbers: only their size can change.",
    "label": "This label is drawn from the stored results (a p-value or a value): only its size can change.",
}


def role_of(eid):
    """(role, text editable, size editable) of an element id, or None for an id figures.py never gives."""
    for pat, role, t, s in ROLES:
        if re.match(pat, str(eid or "")):
            return role, t, s
    return None


def slug(text, taken=()):
    s = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:28] or "x"
    out, i = s, 2
    while out in taken:
        out, i = f"{s}-{i}", i + 1
    return out


def unit_of(text):
    """The unit an axis label carries in its trailing parentheses: 'T (% of live)' -> '% of live'."""
    m = re.search(r"\(([^()]+)\)\s*$", str(text or ""))
    return m.group(1).strip() if m else None


def _squash(s):
    return re.sub(r"\s+", "", str(s)).lower()


# ------------------------------------------------------------------ colour-blind contrast (Machado et al. 2009)
CVD = {
    "protanopia": [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
    "deuteranopia": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
    "tritanopia": [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]],
}


def _lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _rgb(hexc):
    h = hexc.lstrip("#")
    return [_lin(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4)]


def _lab(lin):
    r, g, b = (min(max(x, 0.0), 1.0) for x in lin)
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def _sim(lin, kind):
    if kind == "normal":
        return lin
    m = CVD[kind]
    return [sum(m[i][j] * lin[j] for j in range(3)) for i in range(3)]


def delta_e(lab1, lab2):
    """CIEDE2000 colour difference."""
    L1, a1, b1 = lab1
    L2, a2, b2 = lab2
    C1, C2 = math.hypot(a1, b1), math.hypot(a2, b2)
    Cm = (C1 + C2) / 2
    G = 0.5 * (1 - math.sqrt(Cm ** 7 / (Cm ** 7 + 25 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1p = math.degrees(math.atan2(b1, a1p)) % 360
    h2p = math.degrees(math.atan2(b2, a2p)) % 360
    dLp, dCp = L2 - L1, C2p - C1p
    dh = 0.0 if C1p * C2p == 0 else (h2p - h1p if abs(h2p - h1p) <= 180 else h2p - h1p - 360 if h2p > h1p
                                     else h2p - h1p + 360)
    dHp = 2 * math.sqrt(C1p * C2p) * math.sin(math.radians(dh / 2))
    Lm, Cmp = (L1 + L2) / 2, (C1p + C2p) / 2
    if C1p * C2p == 0:
        hm = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hm = (h1p + h2p) / 2
    else:
        hm = (h1p + h2p + 360) / 2 if h1p + h2p < 360 else (h1p + h2p - 360) / 2
    T = (1 - 0.17 * math.cos(math.radians(hm - 30)) + 0.24 * math.cos(math.radians(2 * hm))
         + 0.32 * math.cos(math.radians(3 * hm + 6)) - 0.20 * math.cos(math.radians(4 * hm - 63)))
    dth = 30 * math.exp(-(((hm - 275) / 25) ** 2))
    Rc = 2 * math.sqrt(Cmp ** 7 / (Cmp ** 7 + 25 ** 7))
    Sl = 1 + 0.015 * (Lm - 50) ** 2 / math.sqrt(20 + (Lm - 50) ** 2)
    Sc, Sh = 1 + 0.045 * Cmp, 1 + 0.015 * Cmp * T
    Rt = -math.sin(math.radians(2 * dth)) * Rc
    return math.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2 + Rt * (dCp / Sc) * (dHp / Sh))


def palette_check(colors, min_de=CVD_MIN_DE):
    """Can every pair of these series still be told apart with normal vision and the three colour-vision
    deficiencies? colors: {series name: hex}. Returns {ok, worst: {a, b, vision, delta_e} | None, text}."""
    items = [(n, c) for n, c in colors.items() if isinstance(c, str) and _HEX.match(c)]
    worst = None
    for vision in ("normal", "deuteranopia", "protanopia", "tritanopia"):
        labs = [(n, _lab(_sim(_rgb(c), vision))) for n, c in items]
        for i in range(len(labs)):
            for j in range(i + 1, len(labs)):
                d = delta_e(labs[i][1], labs[j][1])
                if worst is None or d < worst["delta_e"]:
                    worst = {"a": labs[i][0], "b": labs[j][0], "vision": vision, "delta_e": round(d, 1)}
    ok = worst is None or worst["delta_e"] >= min_de
    if not ok:                                       # two colours anyone confuses: say so, not a deficiency
        labs = [(n, _lab(_rgb(c))) for n, c in items]
        d = delta_e(dict(labs)[worst["a"]], dict(labs)[worst["b"]])
        if d < min_de:
            worst = {**worst, "vision": "normal", "delta_e": round(d, 1)}
    text = ("Colour-blind safe: every series stays distinct" if ok else
            f"{worst['a']} and {worst['b']} are hard to tell apart"
            + (" for anyone" if worst["vision"] == "normal" else f" with {worst['vision']}")
            + f" (difference {worst['delta_e']:g}, needs {min_de:g})")
    return {"ok": ok, "worst": worst, "text": text}


# ------------------------------------------------------------------ the page: widths and the default layout
def page_width(journal, style=None, preset=None, width_mm=None):
    """The page width (mm): a column of the journal preset (Cell Press when none is given), or a custom width."""
    from . import figstyle
    p = figstyle.preset(preset or (style or {}).get("preset"))
    if journal in JOURNAL_WIDTHS:
        return figstyle.column_width(p, journal)
    return float(width_mm or (style or {}).get("width_mm") or figstyle.column_width(p, "double"))


def column_widths(width_mm):
    """The widths a panel snaps to on a page: whole, 3/4, 2/3, 1/2, 1/3 and 1/4 of it (gaps between columns)."""
    W = float(width_mm)
    out = {W}
    for n in (2, 3, 4):
        col = (W - GAP_MM * (n - 1)) / n
        for k in range(1, n):
            out.add(round(col * k + GAP_MM * (k - 1), 2))
    return sorted(w for w in out if w >= MIN_PANEL_MM - 1e-6)


def default_cols(width_mm, panel_mm):
    """How many panels drawn panel_mm wide fit across the page (at least 1)."""
    return max(1, int((float(width_mm) + GAP_MM + 0.01) // (float(panel_mm) + GAP_MM)))


def default_layout(order, width_mm, panel_mm, heights_mm, lead_mm):
    """Panels in reading order, as many per row as fit at their drawn width. heights_mm: {id: mm at panel_mm}."""
    W = float(width_mm)
    w = min(float(panel_mm), W)
    cols = default_cols(W, w)
    out, y, row = [], 0.0, []
    for i, pid in enumerate(order):
        row.append(pid)
        out.append({"id": pid, "x_mm": round((len(row) - 1) * (w + GAP_MM), 2), "y_mm": round(y, 2), "w_mm": round(w, 2)})
        if len(row) == cols or i == len(order) - 1:
            y += lead_mm + max(heights_mm.get(p, w * 0.75) for p in row) + GAP_MM
            row = []
    return out


# ------------------------------------------------------------------ rules
def _num(v, what):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise Refused(f"{what} must be a number") from None
    if not math.isfinite(x):
        raise Refused(f"{what} must be a number")
    return x


def _size(v, what, floor=MIN_PT):
    x = _num(v, what)
    if x < floor - 1e-9:
        raise Refused(f"{what}: {x:g} pt is below the {floor:g} pt minimum at the printed size (journals ask for "
                      f"at least 5-7 pt); refused")
    if x > MAX_PT:
        raise Refused(f"{what}: {x:g} pt is larger than {MAX_PT:g} pt; refused")
    return round(x, 2)


def _text(v, what):
    lines = [re.sub(r"[ \t\r\f\v]+", " ", x).strip() for x in str(v if v is not None else "").split("\n")]
    t = "\n".join(x for x in lines if x)
    if t.count("\n") > 3:
        raise Refused(f"{what} has more than four lines")
    if not t:
        raise Refused(f"{what} cannot be empty (use Reset to go back to the drawn text)")
    if len(t) > 200:
        raise Refused(f"{what} is longer than 200 characters")
    return t


def validate(edits, panels=None, series=None, shown=None, style=None):
    """Check an edit set against the figure rules; returns (clean edit set, warnings). Raises Refused.
    panels: {panel id: panel dict from panels.json, with its "elements"} (units of axis labels, letters);
    series: the series names colours may be set for; shown: the panels on the page."""
    from . import figstyle
    e = normalize(edits)
    panels = panels or {}
    warnings = []
    known = set(panels) if panels else None
    if e["preset"] is not None and e["preset"] not in figstyle.JOURNALS:
        raise Refused(f"the journal preset must be one of {', '.join(figstyle.JOURNAL_ORDER)}")
    pkey = e["preset"] or (style or {}).get("preset")
    floor = max(MIN_PT, figstyle.text_limits(figstyle.preset(pkey))[0])

    def pname(pid):
        p = panels.get(pid) or {}
        return f"panel {p['letter']}" if p.get("letter") else f"panel {pid}"

    clean_text = {}
    for pid, els in (e["text"] or {}).items():
        if not isinstance(els, dict):
            raise Refused("text edits are {element id: {text, size}}")
        if known is not None and pid not in known:
            warnings.append(f"Edits for {pid} are kept but there is no such panel now")
        elements = {x["id"]: x for x in ((panels.get(pid) or {}).get("elements") or [])}
        out = {}
        for eid, ch in els.items():
            r = role_of(eid)
            if r is None:
                raise Refused(f"{eid!r} is not an element of the figure")
            role, can_text, can_size = r
            if role == "data":
                raise Refused(WHY_LOCKED["data"])
            if role == "annotation":
                raise Refused("annotations are edited as annotations")
            if not isinstance(ch, dict) or not ch or set(ch) - {"text", "size", "dx", "dy", "color"}:
                raise Refused(f"an edit of {eid} sets its text, size, position (dx, dy) or colour")
            o = {}
            if "text" in ch and ch["text"] is not None:
                if not can_text:
                    raise Refused(WHY_LOCKED[role])
                o["text"] = _text(ch["text"], f"The {role} of {pname(pid)}")
                orig = (elements.get(eid) or {}).get("orig")
                u = unit_of(orig) if role == "axis label" else None
                if u and _squash(u) not in _squash(o["text"]):
                    raise Refused(f"Keep the unit “{u}” in the axis label of {pname(pid)}: it comes from the stored "
                                  "results and says what the numbers are")
            if "size" in ch and ch["size"] is not None:
                o["size"] = _size(ch["size"], f"The {role} of {pname(pid)}", floor)
            for k in ("dx", "dy"):
                if ch.get(k) not in (None, 0, 0.0):
                    if role == "ticks":
                        raise Refused(WHY_LOCKED["ticks"])
                    v = _num(ch[k], k)
                    if abs(v) > 400:
                        raise Refused(f"The {role} of {pname(pid)} would move off its panel")
                    o[k] = round(v, 2)
            if ch.get("color"):
                if role == "ticks":
                    raise Refused(WHY_LOCKED["ticks"])
                if not isinstance(ch["color"], str) or not _HEX.match(ch["color"]):
                    raise Refused("a text colour is a hex colour like #000000")
                o["color"] = ch["color"].upper()
            if o:
                out[eid] = o
            if elements and eid not in elements:
                warnings.append(f"{pname(pid)} has no {eid} now: that edit is kept but not shown")
        if out:
            clean_text[pid] = out
    e["text"] = clean_text

    clean_ann = {}
    for pid, anns in (e["annotations"] or {}).items():
        out, ids = [], set()
        for a in anns or []:
            if not isinstance(a, dict):
                raise Refused("an annotation is {id, text, x, y, size}")
            aid = str(a.get("id") or "")
            if not re.match(r"^[a-z0-9]{1,24}$", aid) or aid in ids:
                raise Refused("each annotation needs its own short id (letters and digits)")
            ids.add(aid)
            out.append({"id": aid, "text": _text(a.get("text"), "An annotation"),
                        "x": round(min(max(_num(a.get("x", 0.5), "x"), 0.0), 1.0), 4),
                        "y": round(min(max(_num(a.get("y", 0.1), "y"), 0.0), 1.0), 4),
                        "size": _size(a.get("size", 7), "An annotation", floor)})
        if out:
            clean_ann[pid] = out
    e["annotations"] = clean_ann

    clean_col = {}
    for name, c in (e["colors"] or {}).items():
        if not isinstance(c, str) or not _HEX.match(c):
            raise Refused(f"the colour of {name} must be a hex colour like #0072B2")
        if series is not None and name not in series:
            warnings.append(f"No series is called {name} now: its colour is kept but not used")
        clean_col[str(name)] = c.upper()
    e["colors"] = clean_col

    lt = e["letters"] or {}
    if set(lt) - {"size", "text"}:
        raise Refused("letters are {size, text}")
    clean_lt = {}
    if lt.get("size") is not None:
        clean_lt["size"] = _size(lt["size"], "Panel letters", floor)
    if lt.get("text"):
        clean_lt["text"] = {}
        for pid, t in lt["text"].items():
            t = _text(t, "A panel letter")
            if len(t) > 3:
                raise Refused("a panel letter is at most 3 characters")
            clean_lt["text"][pid] = t
    e["letters"] = clean_lt

    e["hidden"] = sorted({str(x) for x in (e["hidden"] or [])})
    if known is not None:
        e["hidden"] = [x for x in e["hidden"] if x in known]

    if e["layout"]:
        L = e["layout"]
        journal = L.get("journal") or "double"
        if journal not in JOURNAL_WIDTHS and journal != "custom":
            raise Refused(f"the page width must be one of {', '.join(JOURNAL_WIDTHS)} or a custom width")
        cw = None
        if journal == "custom":
            cw = _num(L.get("width_mm"), "the page width")
            if not 40 - 1e-6 <= cw <= 300 + 1e-6:
                raise Refused("a custom page is 40 to 300 mm wide")
            cw = round(cw, 2)
        W = page_width(journal, style, pkey, cw)
        seen, out = set(), []
        for c in L.get("panels") or []:
            pid = str(c.get("id"))
            if pid in seen:
                raise Refused(f"{pname(pid)} is on the page twice")
            seen.add(pid)
            x, y, w = (_num(c.get(k), k) for k in ("x_mm", "y_mm", "w_mm"))
            if w < MIN_PANEL_MM - 1e-6:
                raise Refused(f"{pname(pid)} cannot be narrower than {MIN_PANEL_MM:g} mm: its text would print "
                              f"under {MIN_PT:g} pt")
            if w > W + 0.01:
                raise Refused(f"{pname(pid)} is wider than the {W:g} mm page")
            if x < -0.01 or x + w > W + 0.01:
                raise Refused(f"{pname(pid)} would run past the edge of the {W:g} mm page")
            if y < -0.01 or y > 1000:
                raise Refused(f"{pname(pid)} is off the page")
            cell = {"id": pid, "x_mm": round(max(x, 0.0), 2), "y_mm": round(max(y, 0.0), 2), "w_mm": round(w, 2)}
            if c.get("row") is not None:                 # a layout's row: y follows the rows above it
                cell["row"] = int(min(max(int(_num(c["row"], "row")), 0), 20))
            out.append(cell)
        miss = []
        for m in (L.get("missing") or [])[:20]:
            if not isinstance(m, dict):
                raise Refused("a missing slot is {row, x_mm, w_mm, text}")
            miss.append({"row": int(min(max(int(_num(m.get("row", 0), "row")), 0), 20)),
                         "x_mm": round(min(max(_num(m.get("x_mm", 0), "x"), 0.0), W), 2),
                         "w_mm": round(min(max(_num(m.get("w_mm", MIN_PANEL_MM), "w"), MIN_PANEL_MM), W), 2),
                         "role": str(m.get("role") or "")[:30], "label": str(m.get("label") or "")[:60],
                         "text": str(m.get("text") or "not stored")[:200]})
        e["layout"] = {"journal": journal, "panels": out, **({"width_mm": cw} if cw else {}),
                       **({"missing": miss} if miss else {}),
                       **({"template": str(L["template"])[:40]} if L.get("template") else {})}

    # the figure system: palette, preset, text size, forms, details
    if e["palette"] is not None and e["palette"] not in figstyle.CATEGORICAL:
        raise Refused(f"the palette must be one of {', '.join(figstyle.CATEGORICAL)}")
    if e["continuous"] is not None and e["continuous"] not in figstyle.CONTINUOUS:
        raise Refused(f"continuous data use {' or '.join(figstyle.CONTINUOUS)}")
    if e["diverging"] is not None and e["diverging"] not in figstyle.DIVERGING:
        raise Refused(f"data with a midpoint use {', '.join(figstyle.DIVERGING)}")
    if e["text_size"] is not None:
        e["text_size"] = _size(e["text_size"], "The figure's text size", min(floor, 5.0))
    from . import figcharts
    sa = {}
    for k, v in (e["show_as"] or {}).items():
        if v in (None, "auto"):
            continue
        if str(k) == "*" and v not in figstyle.FORMS:
            raise Refused(f"show data as one of {', '.join(figstyle.GROUP_CHARTS)} (every group panel)")
        if v not in figcharts.CHARTS:
            raise Refused(f"show data as a chart type: {v!r} is not one ({', '.join(figcharts.CHARTS)})")
        sa[str(k)] = v
    e["show_as"] = sa
    det = {}
    for k, d in (e["details"] or {}).items():
        try:
            c = figstyle.clean_details(d, "the figure's details" if k == "*" else f"the details of {pname(k)}")
        except ValueError as err:
            raise Refused(str(err)) from None
        if c:
            det[str(k)] = c
    e["details"] = det
    e["shown_extra"] = sorted({str(x) for x in (e["shown_extra"] or [])})
    if e["layout_template"] is not None and not re.match(r"^[a-z0-9_]{1,40}$", str(e["layout_template"])):
        raise Refused("unknown layout")
    if e["match"] is not None:
        m = e["match"]
        if not isinstance(m, dict) or len(json.dumps(m)) > 8000:
            raise Refused("the matched style is a short record")
    if e["lab_style"] is not None:
        ls = e["lab_style"]
        if not isinstance(ls, dict) or not re.match(r"^[a-z0-9-]{1,40}$", str(ls.get("slug") or "")):
            raise Refused("a lab style is {slug, name}")
        e["lab_style"] = {"slug": str(ls["slug"]), "name": str(ls.get("name") or ls["slug"])[:60]}
    return e, warnings


# ------------------------------------------------------------------ storage: one version per saved edit set
def _dir(run_dir):
    return Path(run_dir) / OUT / "edits"


def load(run_dir):
    """The current edit set of a run (empty when it has none)."""
    return normalize(_read(Path(run_dir) / OUT / FILE, None))


def _pointer(run_dir):
    return _read(_dir(run_dir) / "current.json", {}) or {}


def _version(run_dir, n):
    return _read(_dir(run_dir) / "versions" / f"{n}.json")


def _versions(run_dir):
    d = _dir(run_dir) / "versions"
    out = []
    if d.is_dir():
        for p in d.glob("*.json"):
            v = _read(p)
            if isinstance(v, dict) and "n" in v:
                out.append(v)
    return sorted(out, key=lambda v: v["n"])


def _materialize(run_dir, n):
    v = _version(run_dir, n) if n else None
    edits = normalize(v["edits"]) if v else empty()
    _write(Path(run_dir) / OUT / FILE, edits)
    return edits


def history(run_dir):
    """{current, can_undo, can_redo, versions: [{n, parent, created, summary}]} (newest last)."""
    ptr = _pointer(run_dir)
    cur = ptr.get("current") or 0
    vs = _versions(run_dir)
    return {"current": cur, "can_undo": cur > 0, "can_redo": bool(ptr.get("redo")),
            "inherited_from": ptr.get("inherited_from"),
            "versions": [{k: v.get(k) for k in ("n", "parent", "created", "summary")} for v in vs]}


def save(run_dir, edits, summary="", **extra):
    """A new version on top of the current one, which it becomes. Returns its record."""
    with _LOCK:
        ptr = _pointer(run_dir)
        cur = ptr.get("current") or 0
        n = max([v["n"] for v in _versions(run_dir)] + [0]) + 1
        rec = {"n": n, "parent": cur, "created": round(time.time(), 2), "summary": str(summary or "")[:200],
               "edits": normalize(edits)}
        _write(_dir(run_dir) / "versions" / f"{n}.json", rec)
        _write(_dir(run_dir) / "current.json", {**ptr, "current": n, "redo": [], "t": rec["created"]})
        _materialize(run_dir, n)
        return {k: rec[k] for k in ("n", "parent", "created", "summary")}


def undo(run_dir):
    """Back to the parent edit set (0: none). Returns the new current number."""
    with _LOCK:
        ptr = _pointer(run_dir)
        cur = ptr.get("current") or 0
        if not cur:
            raise Refused("nothing to undo")
        parent = (_version(run_dir, cur) or {}).get("parent") or 0
        _write(_dir(run_dir) / "current.json", {**ptr, "current": parent, "redo": [*(ptr.get("redo") or []), cur],
                                                "t": round(time.time(), 2)})
        _materialize(run_dir, parent)
        return parent


def redo(run_dir):
    with _LOCK:
        ptr = _pointer(run_dir)
        stack = list(ptr.get("redo") or [])
        if not stack:
            raise Refused("nothing to redo")
        n = stack.pop()
        _write(_dir(run_dir) / "current.json", {**ptr, "current": n, "redo": stack, "t": round(time.time(), 2)})
        _materialize(run_dir, n)
        return n


def inherit(run_dir, parent_dir, parent_id=None):
    """A new version of an analysis starts from its parent's edits (same element ids, same series names). Once:
    a run that has its own edit history keeps it. Returns True when edits were carried over."""
    with _LOCK:
        if _dir(run_dir).exists() or (Path(run_dir) / OUT / FILE).exists() or not parent_dir:
            return False
        got = load(parent_dir)
        if is_empty(got):
            return False
        save(run_dir, got, "Carried over from the previous version of the analysis")
        ptr = _pointer(run_dir)
        _write(_dir(run_dir) / "current.json", {**ptr, "inherited_from": parent_id or Path(parent_dir).name})
        return True


def stamp(run_dir):
    """Changes whenever the current edit set does (to know when drawings made with older edits are stale)."""
    p = Path(run_dir) / OUT / FILE
    return round(p.stat().st_mtime, 3) if p.exists() else 0
