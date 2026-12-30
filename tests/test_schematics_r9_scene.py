"""Schematics, round 9: scenes of a graphical abstract. Members without a place are always drawn, in the ground
the placed ones leave free; a zoom frame set on a member that is not drawn says so and is never empty; every
pair of dividing members gets its mark, the marks apart; receptors keep inside a round frame's outline."""

import copy
import math
import random
import re

from benchanalyst.schematics import render
from benchanalyst.schematics.layouts import abstract as A


def _again(spec, style="nature"):
    r = render(spec, style)
    assert not r["problems"], r["problems"]
    assert render(r["spec"], style)["spec"] == r["spec"]          # a saved spec reads as itself
    return r


def _star(x, y, seed):
    return {"glyph": "aster", "label": "", "size": 2.1, "at": [x, y], "pose": {"arms": 5, "seed": seed}}


EGG = {"kind": "abstract", "arrangement": "zoom", "size": {"preset": "double"}, "legend": False, "panels": [
    {"id": "top", "title": "", "arrows": "none", "items": [
        {"id": "e1", "scene": "cell", "label": "Resting egg", "contents": [
            {"glyph": "nucleus", "count": 1, "label": "", "at": [.3, .5]}]},
        {"id": "e2", "scene": "cell", "label": "Maturing egg", "contents": [
            {"glyph": "disc", "count": 7, "size": .7, "label": "", "vary": .3},
            _star(.33, .27, 0), _star(.73, .3, 1), _star(.28, .7, 2), _star(.66, .76, 3)]}]},
    {"id": "detail", "title": "", "items": [{"id": "d1", "glyph": "disc", "label": "A granule"},
                                            {"id": "d2", "glyph": "aster", "label": "A growing aster"}]}],
    "zoom": {"from": "e2", "to": "detail", "on": "disc:5", "size": .15}}


def _spots(svg, stem):
    """The middles of the round members whose ids start with stem."""
    out = {}
    for eid, body in re.findall(rf'<g id="({re.escape(stem)}[-\d]+)"[^>]*>(.*?)</g>', svg, flags=re.S):
        m = re.search(r'<circle [^>]*cx="([-\d.]+)" cy="([-\d.]+)"', body)
        if m:
            out[eid] = (float(m.group(1)), float(m.group(2)))
    return out


def _frame(svg):
    m = re.search(r'<rect id="zoom-from"[^>]*>', svg).group(0)
    x, y, w, h = (float(re.search(rf' {k}="([-\d.]+)"', m).group(1)) for k in ("x", "y", "width", "height"))
    return x, y, w, h


def test_unplaced_members_are_drawn_among_placed_ones():
    for style in ("nature", "cell", "science", "line"):
        r = _again(EGG, style)
        svg = r["svg"]
        discs = _spots(svg, "e2-1-")
        assert len(discs) == 7, (style, len(discs))               # every one, though four asters hold the ground
        assert not [n for n in r["notes"] if "zoom.on" in n]
        box = r["boxes"]["e2"]
        cx, cy = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
        for x, y in discs.values():                               # inside the egg, clear of its outline
            assert ((x - cx) / (box["w"] / 2)) ** 2 + ((y - cy) / (box["h"] / 2)) ** 2 < .8
        pts = list(discs.values())
        assert min(math.dist(a, b) for i, a in enumerate(pts) for b in pts[i + 1:]) > 2     # no two in one place
    for scale in (.8, 1.3, 1.6):
        for preset in ("single", "double"):
            r = render(dict(copy.deepcopy(EGG), size={"preset": preset, "scale": scale}), "nature")
            assert not r["problems"] and len(_spots(r["svg"], "e2-1-")) == 7


def test_a_zoom_frame_is_never_empty_and_says_what_is_not_drawn():
    r = _again(EGG)
    discs = _spots(r["svg"], "e2-1-")
    x, y, w, h = _frame(r["svg"])
    assert math.dist((x + w / 2, y + h / 2), discs["e2-1-5"]) < .2          # on the fifth disc
    for on, said in (("disc:9", "draws 7 of them"), ("nucleus", "is not drawn in 'e2'")):
        spec = copy.deepcopy(EGG)
        spec["zoom"]["on"] = on
        r = _again(spec)
        note = [n for n in r["notes"] if n.startswith("zoom.on")]
        assert len(note) == 1 and said in note[0], r["notes"]
        x, y, w, h = _frame(r["svg"])
        assert any(x < px < x + w and y < py < y + h for px, py in _spots(r["svg"], "e2-").values())
    spec = copy.deepcopy(EGG)                # like members given one by one are counted on: the third aster
    spec["zoom"]["on"] = "aster:3"
    r = _again(spec)
    assert not [n for n in r["notes"] if "zoom.on" in n]
    box = r["boxes"]["e2"]
    x, y, w, h = _frame(r["svg"])
    assert abs(x + w / 2 - (box["x"] + .28 * box["w"])) < 1.5 and abs(y + h / 2 - (box["y"] + .7 * box["h"])) < 1.5
    spec["zoom"]["on"] = "disc"
    spec["zoom"]["from"] = "e1"              # a scene without that member: said, and the frame on what is there
    r = _again(spec)
    assert [n for n in r["notes"] if "'disc' is not drawn in 'e1'" in n]


def test_scatter_in_free_ground_gives_every_place():
    def ok(x, y, m):
        return (x - 50) ** 2 + (y - 50) ** 2 <= (40 - m) ** 2
    placed = [(35, 35, 12), (65, 35, 12), (35, 65, 12), (65, 65, 12)]
    pts, s = A._c9_scatter(7, (10, 10, 80, 80), ok, placed, 14, random.Random(3))
    assert len(pts) == 7 and 0 < s <= 14
    assert all(ok(x, y, 0) for x, y in pts)
    assert all(math.dist((x, y), q[:2]) > q[2] * .5 for x, y in pts for q in placed)
    assert min(math.dist(a, b) for i, a in enumerate(pts) for b in pts[i + 1:]) >= s
    pts, s = A._c9_scatter(5, (0, 0, 10, 10), lambda x, y, m: False, [], 4, random.Random(1))
    assert len(pts) == 5 and s > 0           # no ground at all: still every member has a place


GERM = {"kind": "abstract", "size": {"preset": "single"}, "legend": False, "panels": [{"title": "", "items": [{
    "id": "gc", "scene": "circle", "zones": ["Outer", "Inner"], "label": "", "contents": [
        {"glyph": "disc", "label": "Stem cell", "count": 1, "zone": "Outer", "at": [[.35, .3]]},
        {"glyph": "disc", "label": "D", "count": 6, "zone": "Inner", "pose": {"receptors": 5}, "named": "once",
         "at": [[.68, .61], [.5, .68], [.31, .72], [.63, .78], [.42, .84], [.54, .93]]}],
    "links": [{"from": "D", "to": "D", "type": "divides"}]}]}]}


def _marks(svg):
    body = svg[svg.index('sc-divides'):]
    body = body[:body.index("</g>")]
    return [tuple(map(float, s.split(","))) for s in sorted(set(re.findall(r'<path d="M([-\d.]+,[-\d.]+) ', body)))]


def test_every_dividing_pair_has_its_mark_and_receptors_keep_inside():
    for style in ("nature", "cell"):
        r = _again(GERM, style)
        pts = _marks(r["svg"])
        assert len(pts) == 3, (style, pts)                        # six daughters: three pairs, three marks
        assert min(math.dist(a, b) for i, a in enumerate(pts) for b in pts[i + 1:]) > 12
        box = r["boxes"]["gc"]
        cx, cy, rad = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2, min(box["w"], box["h"]) / 2
        cells = re.findall(r'<g id="gc-2-\d"[^>]*>(.*?)</g>', r["svg"], flags=re.S)
        assert len(cells) == 6
        for body in cells:                   # every point of every receptor inside the circle, with air to spare
            tips = [tuple(map(float, q)) for q in re.findall(r"[ML]([-\d.]+),([-\d.]+)", body)]
            assert len(tips) >= 20
            assert max(math.dist(q, (cx, cy)) for q in tips) < rad - 1.0, style


def test_pairs_are_the_shortest_taken_together():
    pts = [(68, 61, 5), (50, 68, 5), (31, 72, 5), (63, 78, 5), (42, 84, 5), (54, 90.5, 5)]
    pairs = [(math.dist(a[:2], b[:2]), a, b) for a in pts for b in pts if a is not b]
    got = A._c9_pairs(pairs, True)
    assert len(got) == 3
    ids = sorted(tuple(sorted((pts.index(a), pts.index(b)))) for _d, a, b in got)
    assert ids == [(0, 3), (1, 2), (4, 5)]   # not the nearest two first, which would leave the last two far apart
    assert [q[0] for q in got] == sorted(q[0] for q in got)
    assert A._c9_pairs(pairs, False) == sorted(pairs, key=lambda q: q[0])
    odd = [(math.dist(a[:2], b[:2]), a, b) for a in pts[:5] for b in pts[:5] if a is not b]
    assert len(A._c9_pairs(odd, True)) == 2                       # five: two pairs and one left over
    # a mark is always given a place, the best there is when none is free
    members = [(50, 50, 30)]
    assert A._c8_mark_spot(50, 50, 0, 1, 6, members, []) is None
    x, y, nx, ny = A._c9_mark_spot(50, 50, 0, 1, 6, members, [])
    assert (nx, ny) == (0, 1) and math.dist((x, y), (50, 50)) > 6
