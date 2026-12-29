"""Round 7: the free panel of an abstract: a strip that is a diagram, links from it to a grid's columns, a region
fitted round entities, bowed block arrows, a row height in millimetres, the key's rod, the zoom frame on one
member of a scene, names above the context, the summary network's type, a label that leaves its panel, a
statistic as display type."""
import re

import pytest

from benchanalyst.schematics import spec as SPEC
from benchanalyst.schematics.render import render

STYLES = ("cell", "nature", "science")


def _box(r, eid):
    b = r["boxes"][eid]
    return b["x"], b["y"], b["w"], b["h"]


def _group(svg, eid):
    """The element's own markup: from its opening tag to the next element of the figure."""
    m = re.search(rf'<g id="{re.escape(eid)}"[^>]*>', svg)
    assert m, eid
    nxt = re.search(r'<(g|rect|path) id="[^"]*" class="sc-el', svg[m.end():])
    return svg[m.start():m.end() + (nxt.start() if nxt else len(svg))]


def _grid(**top):
    """A mechanism drawn freely across the top, a table of conditions under it."""
    strip = {"id": "mech", "title": "", "diagram": {
        "aspect": .3,
        "regions": [{"id": "oval", "shape": "ellipse", "around": ["a", "b"], "pad": [.03, .08], "color": "#FFFFFF",
                     "line": True, "line_color": "#E8622C"}],
        "entities": [
            {"id": "a", "glyph": "rnap", "at": [.3, .32], "size": 2.4, "label": ""},
            {"id": "b", "glyph": "ribosome", "at": [.66, .32], "size": 2.4, "label": ""},
            {"id": "pool", "glyph": "pool_box", "at": [.06, .7], "size": 1.4, "label": "Pool", "label_side": "above"},
            {"id": "ref", "glyph": "gene_states", "at": [.5, .82], "size": 3, "label": "",
             "pose": {"genes": ["on", "on"]}}],
        "relations": [
            {"id": "step", "from": [.4, .32], "to": [.56, .32], "type": "block", "bend": 0},
            {"id": "sweep", "from": "pool", "to": [.2, .45], "type": "block", "color": "#2F5F9E", "bend": .8}]}}
    cols = [{"title": t, "items": [{"glyph": "gene", "label": ""}, {"glyph": "gene", "label": ""}], "outcome": o}
            for t, o in (("Wild type", "grows"), ("Mutant", "stalls"), ("Rescue", "grows"))]
    s = {"kind": "abstract", "arrangement": "grid", "legend": False, "strip": strip, "strip_style": "none",
         "rows": ["Lights on", "Lights off"], "panels": cols, "head_style": "arrow",
         "links": [{"from": "ref", "to": t, "type": "block", "fade": True, "weight": 1.5}
                   for t in ("Wild type", "Mutant", "Rescue")]}
    s.update(top)
    return s


@pytest.mark.parametrize("style", STYLES)
def test_a_strip_that_is_a_diagram_is_kept_and_linked_to_the_columns(style):
    r = render(_grid(), style)
    assert not r["problems"], r["problems"]
    assert not r["notes"], r["notes"]
    assert r["spec"]["strip"]["diagram"]["entities"]
    assert 'id="mech-diagram"' in r["svg"]
    links = [l_ for l_ in r["spec"]["links"] if l_.get("free")]
    assert len(links) == 3 and all(l_["block"] and l_["fade"] for l_ in links)
    heads = re.findall(r'class="sc-el sc-relation sc-free-link sc-block"', r["svg"])
    assert len(heads) == 3
    gx, gy, gw, gh = _box(r, "ref")
    for l_, pid in zip(links, ("wild-type", "mutant", "rescue")):
        d = re.search(r'd="M([-\d.]+),([-\d.]+)[^"]*"', _group(r["svg"], l_["id"]))
        px, py, pw, ph = _box(r, pid)
        pts = [tuple(map(float, q)) for q in re.findall(r'([-\d.]+),([-\d.]+)', d.group(0))]
        tip = max(pts, key=lambda q: q[1])
        assert px <= tip[0] <= px + pw               # it ends over its own column
        assert gy + gh - 1 <= tip[1] <= py + 40      # between the gene and the head's words
    if style == "cell":
        assert "linearGradient id=\"fade-" in r["svg"]


def test_a_region_round_entities_holds_them():
    r = render(_grid(), "cell")
    ox, oy, ow, oh = _box(r, "oval")
    for eid in ("a", "b"):
        x, y, w, h = _box(r, eid)
        assert ox < x and x + w < ox + ow and oy < y and y + h < oy + oh
    px, py, pw, ph = _box(r, "pool")
    assert px + pw < ox + ow * .2                    # the pool stands outside the oval's body
    reg = r["spec"]["strip"]["diagram"]["regions"][0]
    assert reg["around"] == ["a", "b"] and reg["pad"] == [.03, .08]


def test_a_block_arrow_bows_with_bend():
    r = render(_grid(), "cell")
    straight, bowed = _group(r["svg"], "step"), _group(r["svg"], "sweep")
    assert len(re.findall(r" L", straight)) == 6
    assert len(re.findall(r" L", bowed)) > 20        # the shaft follows a curve
    assert 'data-type="block"' in bowed


def _bands(**size):
    def band(pid, h_mm):
        return {"id": pid, "title": "", "diagram": {
            "h_mm": h_mm, "axis": {"x": "Time", "y": "Day 1"},
            "regions": [{"id": f"{pid}-tank", "shape": "box", "at": [.2, .5], "w": .3, "h": .8, "line": True,
                         "label": "Tank"}],
            "entities": [{"id": f"{pid}-fish", "glyph": "zebrafish", "names": "A B", "at": [.2, .6], "size": 1,
                          "name_size": 1.3, "label": ""},
                         {"id": f"{pid}-w", "glyph": "text", "label": "Fed at dawn", "at": [.7, .5]}],
            "relations": [{"from": f"{pid}-tank", "to": f"{pid}-w", "bend": 0}]}}
    return {"kind": "abstract", "arrangement": "bands", "panel_style": "none", "legend": False,
            "size": dict({"preset": "double"}, **size), "panels": [band("d1", 24), band("d2", 30)]}


@pytest.mark.parametrize("preset", ("single", "double"))
@pytest.mark.parametrize("scale", (.8, 1.0, 1.3, 1.6))
def test_a_diagram_band_is_as_tall_as_asked_at_any_scale(preset, scale):
    r = render(_bands(preset=preset, scale=scale), "science")
    assert not r["problems"], r["problems"]
    assert not r["notes"], r["notes"]
    k = r["w_mm"] / r["w_pt"]                        # millimetres at print size for one unit of the drawing
    for pid, mm in (("d1", 24), ("d2", 30)):
        x, y, w, h = _box(r, pid)
        pads = h * k - mm                            # the panel is the diagram's height and its two pads
        assert 2 < pads < 12, (pid, h * k, pads)
    assert r["h_mm"] < 24 + 30 + 45                  # two bands, the gap and the margins: no taller
    assert abs((_box(r, "d2")[3] - _box(r, "d1")[3]) * k - 6) < .2


def test_the_letter_beside_each_copy_has_its_own_size():
    a = render(_bands(), "science")
    s = _bands()
    for p in s["panels"]:
        p["diagram"]["entities"][0]["name_size"] = 1
    b = render(s, "science")
    fa = max(float(q) for q in re.findall(r'font-size="([\d.]+)"', _group(a["svg"], "d1-fish")))
    fb = max(float(q) for q in re.findall(r'font-size="([\d.]+)"', _group(b["svg"], "d1-fish")))
    assert fa == pytest.approx(fb * 1.3, rel=.02)
    assert a["spec"]["panels"][0]["diagram"]["entities"][0]["name_size"] == 1.3


def _zoom(**z):
    cell = {"id": "o2", "scene": "cell", "label": "Maturing egg", "color": "#EDB7D5", "contents": [
        {"glyph": "disc", "count": 5, "color": "#4E7D6B", "size": .7, "label": ""},
        {"glyph": "aster", "count": 2, "color": "#C9278D", "label": "", "size": 1.4}]}
    rest = {"id": "o1", "scene": "cell", "label": "Resting egg", "color": "#EDB7D5", "contents": [
        {"glyph": "nucleus", "count": 1, "color": "#B1B1B1", "label": "", "size": 1.3}]}
    detail = {"id": "detail", "title": "", "diagram": {
        "aspect": .34, "region": {"shape": "disc", "at": [.5, .5], "r": .44, "color": "#CFE7DB"},
        "entities": [
            {"id": "w", "glyph": "ligand", "color": "#17A85A", "at": [.4, .4], "label": ""},
            {"id": "rod", "glyph": "actin", "color": "#B3278D", "at": [.56, .5], "angle": -70, "size": 1.5,
             "label": "", "pose": {"style": "rod"},
             "marks": [{"at": "start", "text": "-", "size": 1.4}, {"at": "end", "text": "+", "size": 1.4}]}],
        "relations": [{"from": "w", "to": "rod", "label": "I"}],
        "inset": {"corner": "top right", "nodes": ["Wnt", "Actin"], "font": "serif",
                  "arrows": [{"from": "Wnt", "to": "Actin", "label": "I"},
                             {"from": "Actin", "to": "Wnt", "label": "II", "type": "inhibits"}]}}}
    return {"kind": "abstract", "arrangement": "zoom", "size": {"preset": "double"},
            "panels": [{"id": "top", "title": "", "arrows": "none", "items": [rest, cell]}, detail],
            "zoom": dict({"from": "o2", "to": "detail"}, **z),
            "legend": [{"glyph": "ligand", "label": "Wnt", "color": "#17A85A"},
                       {"glyph": "actin", "label": "Filament", "color": "#B3278D", "pose": {"style": "rod"}}],
            "legend_place": "inside"}


@pytest.mark.parametrize("style", ("nature", "science", "cell"))
def test_the_key_draws_a_rod_as_a_rod(style):
    r = render(_zoom(), style)
    assert not r["problems"], r["problems"]
    key = _group(r["svg"], "detail-key")
    m = re.search(r'<rect class="sc-glyph sc-key-rod"[^>]*width="([\d.]+)" height="([\d.]+)"', key)
    assert m
    w, h = float(m.group(1)), float(m.group(2))
    dot = min(float(q) for q in re.findall(r'<circle[^>]* r="([\d.]+)"', key) or ["3"])
    assert h >= 2.5 and w > 3 * h and h > dot * .5   # a thick short bar beside the dots, not a hairline


def test_the_zoom_frame_sits_on_one_member():
    plain = render(_zoom(), "nature")
    r = render(_zoom(on="disc:2", size=.15), "nature")
    assert not r["problems"], r["problems"]
    assert r["spec"]["zoom"]["on"] == "disc:2" and r["spec"]["zoom"]["size"] == .15

    def frame(svg):
        m = re.search(r'<rect id="zoom-from"[^>]*x="([\d.]+)" y="([\d.]+)" width="([\d.]+)"', svg)
        return tuple(float(q) for q in m.groups())
    fx, fy, fs = frame(r["svg"])
    assert fs < frame(plain["svg"])[2] * .75         # a small frame
    m = re.search(r'<circle cx="([\d.]+)" cy="([\d.]+)"', _group(r["svg"], "o2-1-2"))
    cx, cy = float(m.group(1)), float(m.group(2))
    assert fx + fs / 2 == pytest.approx(cx, abs=.6) and fy + fs / 2 == pytest.approx(cy, abs=.6)
    sx, sy, sw, sh = _box(r, "o2")
    assert sx < fx and fx + fs < sx + sw and sy < fy and fy + fs < sy + sh
    lines = _group(r["svg"], "zoom-lines")           # the guide lines leave the frame's lower corners
    pts = [tuple(map(float, q)) for q in re.findall(r'M([-\d.]+),([-\d.]+)', lines)]
    assert pts[0] == pytest.approx((fx, fy + fs), abs=.6) and pts[1] == pytest.approx((fx + fs, fy + fs), abs=.6)
    assert "zoom-lines" not in plain["svg"]
    nearest = render(_zoom(on="disc"), "nature")     # no number: the member nearest the middle
    nx, ny, ns = frame(nearest["svg"])
    assert abs(nx + ns / 2 - (sx + sw / 2)) < sw * .35


def test_the_context_names_stand_above_where_asked():
    below, above = render(_zoom(), "nature"), render(_zoom(names="above"), "nature")
    assert not above["problems"], above["problems"]

    def name_y(r):
        return float(re.search(r'<text class="sc-label" id="lbl-o2"[^>]* y="([\d.]+)"', r["svg"]).group(1))
    y_b, y_a = name_y(below), name_y(above)
    _, sy_b, _, sh_b = _box(below, "o2")
    _, sy_a, _, _ = _box(above, "o2")
    assert y_b > sy_b + sh_b and y_a < sy_a
    assert above["spec"]["zoom"]["names"] == "above"


def test_the_summary_network_takes_a_serif_face_and_marks_a_size():
    r = render(_zoom(), "nature")
    node = re.search(r'<text[^>]*id="detail-inset-node1"[^>]*>', r["svg"]).group(0)
    assert "serif" in node and "Georgia" in node and 'font-weight="bold"' in node
    s = _zoom()
    s["panels"][1]["diagram"]["inset"]["weight"] = "regular"
    node = re.search(r'<text[^>]*id="detail-inset-node1"[^>]*>', render(s, "nature")["svg"]).group(0)
    assert "font-weight" not in node
    rod = _group(r["svg"], "rod")
    sizes = sorted({float(q) for q in re.findall(r'<text[^>]*font-size="([\d.]+)"[^>]*>[+-]<', rod)})
    lab = min(float(q) for q in re.findall(r'<text class="sc-rel-label"[^>]*font-size="([\d.]+)"', r["svg"]))
    assert sizes and sizes[0] == pytest.approx(lab * 1.4, rel=.03)
    assert all(c["level"] == "ok" for c in r["checks"] if c["id"] == "text_size")


def _pair(**ent):
    def panel(pid, extra):
        return {"id": pid, "title": pid.title(), "diagram": {"aspect": .8, "entities": [
            {"id": f"{pid}-gene", "glyph": "gene", "at": [.5, .3], "size": 2, "label": ""},
            dict({"id": f"{pid}-tf", "glyph": "disc", "count": 2, "cluster": True, "at": [.5, .7], "label": ""},
                 **extra)],
            "relations": [{"from": f"{pid}-tf", "to": f"{pid}-gene", "type": "inhibits", "bend": .8}]}}
    return {"kind": "abstract", "arrangement": "compare", "legend": False,
            "panels": [panel("closed", dict({"label": "CLOCK\nREPRESSOR", "label_side": [.56, 0],
                                             "weight": "bold", "label_size": "small"}, **ent)),
                       panel("open", {})]}


def test_a_label_may_leave_its_panel_where_asked():
    kept, out = render(_pair(), "cell"), render(_pair(outside=True), "cell")
    assert not out["problems"], out["problems"]

    def label(r):
        m = re.search(r'<text class="sc-label" id="lbl-closed-tf" x="([\d.]+)"', r["svg"])
        return float(m.group(1))
    x, _, w, _ = _box(out, "closed")
    ox, _, _, _ = _box(out, "open")
    assert label(kept) < x + w                       # kept inside its own panel
    assert x + w - 4 < label(out) < ox + 4           # in the gap between the two panels
    assert out["spec"]["panels"][0]["diagram"]["entities"][1]["outside"] is True
    words = _pair()
    words["panels"][0]["diagram"]["entities"].append(
        {"id": "note", "glyph": "text", "label": "shared", "at": [1.06, .5], "outside": True})
    r = render(words, "cell")
    nx, _, nw, _ = _box(r, "note")
    assert nx + nw / 2 > x + w


def _stats(**ent):
    return {"kind": "abstract", "arrangement": "flow", "panel_style": "none", "legend": False,
            "size": {"preset": "double"}, "panels": [{"id": "p", "title": "", "diagram": {"aspect": .3, "entities": [
                {"id": "fish", "glyph": "zebrafish", "size": 3, "at": [.2, .5], "label": ""},
                dict({"id": "big", "glyph": "text", "label": "94.4%", "label_size": 2.4, "at": [.6, .4],
                      "color": "#EE6C5A"}, **ent),
                {"id": "cap", "glyph": "text", "label": "of larvae recover", "label_size": "small",
                 "at": [.6, .7]}], "relations": []}}]}


def test_a_statistic_set_large_is_display_type():
    r = render(_stats(), "science")
    assert r["spec"]["panels"][0]["diagram"]["entities"][1]["stat"] is True
    assert 'id="lbl-big-stat"' in r["svg"]
    assert all(c["level"] == "ok" for c in r["checks"] if c["id"] == "text_size")
    plain = render(_stats(stat=False), "science")
    assert plain["spec"]["panels"][0]["diagram"]["entities"][1]["stat"] is False
    assert any(c["level"] == "warn" for c in plain["checks"] if c["id"] == "text_size")
    words = render(_stats(label="Recovery"), "science")       # large words are not a statistic unless said to be
    assert "stat" not in words["spec"]["panels"][0]["diagram"]["entities"][1]


@pytest.mark.parametrize("make", (_grid, _bands, _zoom, _pair, _stats))
def test_a_saved_round_7_spec_is_read_and_drawn_the_same_again(make):
    s = make()
    if make is _zoom:
        s["zoom"].update(on="disc:2", size=.15, names="above")
    if make is _pair:
        s["panels"][0]["diagram"]["entities"][1]["outside"] = True
    a = render(s, "cell")
    b = render(a["spec"], "cell")
    assert b["spec"] == a["spec"]
    assert b["boxes"] == a["boxes"]


@pytest.mark.parametrize("preset", ("single", "double"))
@pytest.mark.parametrize("scale", (.8, 1.0, 1.3, 1.6))
def test_round_7_devices_hold_at_any_scale(preset, scale):
    for make, style in ((_grid, "cell"), (_zoom, "nature")):
        s = make()
        s["size"] = {"preset": preset, "scale": scale}
        if make is _zoom:
            s["zoom"].update(on="disc:2", names="above")
        r = render(s, style)
        assert not r["problems"], (make.__name__, r["problems"])
        for eid, b in r["boxes"].items():            # nothing past the page's edges
            if b.get("kind") in ("item", "region", "key", "inset", "panel"):
                assert b["x"] > -1 and b["x"] + b["w"] < r["w_pt"] + 1, (make.__name__, eid, b)
                assert b["y"] > -1 and b["y"] + b["h"] < r["h_pt"] + 1, (make.__name__, eid, b)


def test_the_guide_names_the_new_fields_and_fits():
    g = SPEC.guide("abstract")
    assert len(g) < 16000
    for word in ("h_mm", "outside", "around", "fade", "name_size", 'on? "disc:2"', 'names? "above"', "serif",
                 "items | diagram", "a grid column's head"):
        assert word in g, word
