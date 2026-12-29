"""Round 8, sequence: a zoomed row placed by the free ground beside a neighbouring site name; a site's name in an
outlined box and one name set smaller; a box site as wide as its span, standing on the bar over a junction; a
track's name after the right end of its bar; these inside an abstract page."""

import re

from benchanalyst.schematics import spec as P
from benchanalyst.schematics.render import render
from benchanalyst.schematics.svg import measure

_SCALES = [(p, s) for p in ("single", "double") for s in (.8, 1.0, 1.3, 1.6)]
_NUM = r'="([-\d.]+)"'


def _overlap(r):
    return next(c["level"] for c in r["checks"] if c["id"] == "overlap")


def _rect(svg, cls):
    """(x, y, w, h) of the first rect of a class."""
    m = re.search(rf'<rect class="{cls}" x{_NUM} y{_NUM} width{_NUM} height{_NUM}', svg)
    return tuple(float(v) for v in m.groups()) if m else None


def _first_rect(svg, eid):
    """(x, y, w, h) of the first rect inside the element with this id."""
    m = re.search(rf'<g id="{re.escape(eid)}"[^>]*>.*?<rect x{_NUM} y{_NUM} width{_NUM} height{_NUM}', svg, re.S)
    return tuple(float(v) for v in m.groups())


def _text(svg, eid):
    """(x, y, font size, anchor) of the text with this id."""
    m = re.search(rf'<text[^>]*id="{re.escape(eid)}"[^>]*>', svg).group(0)
    return (float(re.search(rf'\bx{_NUM}', m).group(1)), float(re.search(rf'\by{_NUM}', m).group(1)),
            float(re.search(rf'font-size{_NUM}', m).group(1)), re.search(r'text-anchor="(\w+)"', m).group(1))


def _locus(sites=None, **kw):
    segs = [("ex1", 0, 1500), ("ex2", 1500, 3200), ("ex3", 3200, 5000), ("ex4", 5000, 7400), ("ex5", 7400, 9000),
            ("ex6", 9000, 10000)]
    if sites is None:
        sites = [{"at": 9700, "label": "Stop\ncassette", "side": "below", "marker": "tick", "weight": "bold"},
                 {"at": 9700, "label": "polyA signal", "boxed": True, "size": 0.8, "marker": "tick"},
                 {"at": 2000, "label": "Clock enhancer", "marker": "tick"}]
    return {"kind": "sequence", "title": "Reporter locus", "same_scale": True, "tracks": [
        {"type": "genome", "id": "locus", "label": "", "length": 10000, "numbers": False,
         "site_labels": "straight", "domains": [{"start": a, "end": b, "label": n} for n, a, b in segs],
         "sites": sites},
        {"type": "fusion", "id": "rep", "label": "", "gap": "close",
         "zoom_of": {"track": "locus", "start": 5000, "end": 7400},
         "parts": [{"label": "Venus", "kind": "fp", "w": 3.5}, {"label": "P2A", "kind": "site", "w": 0.5},
                   {"label": "NLS-mCherry", "kind": "fp", "w": 4.5}]}], **kw}


def _junction(**track):
    return {"kind": "sequence", "title": "Organoid reporter RNA", "tracks": [
        {"type": "genome", "id": "rna", "label": "reporter RNA", "length": 10000, "ruler": False, "names": "below",
         "domains": [{"start": 200, "end": 6000, "label": "Wnt target"}, {"start": 6000, "end": 8400, "label": "Venus"},
                     {"start": 8900, "end": 9200, "label": "a"}, {"start": 9500, "end": 9900, "label": "b"}],
         "sites": [{"at": 5400, "end": 6600, "label": "Tag", "shape": "box", "color": "#B03A78"}], **track}]}


def test_a_zoomed_row_stands_beside_a_neighbouring_site_name_not_a_line_under_it():
    for style in ("science", "nature", "cell"):
        for preset, scale in _SCALES:
            r = render(_locus(size={"preset": preset, "scale": scale}), style)
            assert not r["problems"] and _overlap(r) == "ok", (style, preset, scale, r["problems"])
            if preset != "double":
                continue
            b = r["boxes"]
            name, bar = b["locus-stop-cassette"], b["locus-ex4"]
            left, right = b["rep-venus"], b["rep-nls-mcherry"]
            # the row starts over the name's foot (it is not stacked under the name) and ends before the name
            assert left["y"] < name["y"] + name["h"] - 2, (style, scale)
            assert right["x"] + right["w"] <= name["x"] - 1.5, (style, scale)
            # close under the bar it enlarges, and still under its region
            assert left["y"] - (bar["y"] + bar["h"]) < 16, (style, scale, left["y"] - bar["y"] - bar["h"])
            assert left["x"] < bar["x"] + bar["w"] and right["x"] + right["w"] > bar["x"], (style, scale)


def test_a_row_steps_sideways_only_as_far_as_its_region_allows():
    from benchanalyst.schematics.layouts.sequence import _q8_free_ground
    # a name stands under the bar at 180-210; the row (100-184) may step left by up to its overhang
    dx, clear = _q8_free_ground([(180, 210, 60)], 120, 160, 100, 184, 40, 10, 300)
    assert dx < 0 and 184 + dx <= 180 - 3 and clear == 40
    # no room to step (the row is as wide as its region): it stays, and the ground is the name's foot
    dx, clear = _q8_free_ground([(150, 210, 60)], 100, 184, 100, 184, 40, 10, 300)
    assert dx == 0 and clear == 60
    # nothing under the bar: no step
    assert _q8_free_ground([], 120, 160, 100, 184, 40, 10, 300) == (0.0, 40)


def test_a_site_name_in_an_outlined_box_and_one_name_set_smaller():
    for style in ("science", "nature", "dark"):
        r = render(_locus(), style)
        assert not r["problems"] and _overlap(r) == "ok", (style, r["problems"])
        x, y, w, h = _rect(r["svg"], "sc-site-frame")
        tx, ty, size, anchor = _text(r["svg"], "lbl-locus-polya-signal")
        assert anchor == "middle" and x + 1 < tx < x + w - 1 and y < ty < y + h      # the name inside its frame
        assert abs(tx - (x + w / 2)) < .6
        other = _text(r["svg"], "lbl-locus-clock-enhancer")
        assert size < other[2] and abs(size / other[2] - .8) < .12                   # "size": 0.8
        assert r["svg"].count('class="sc-site-frame"') == 1                          # only the site that asks
    s = render(_locus(), "science")["spec"]
    site = s["tracks"][0]["sites"][1]
    assert site["boxed"] is True and site["size"] == .8
    for alias in ({"frame": True}, {"label_box": "outline"}, {"boxed": "yes"}):
        n, _ = P.normalize(_locus(sites=[{"at": 500, "label": "Wnt site", **alias}]))
        assert n["tracks"][0]["sites"][0].get("boxed") is True, alias
    n, _ = P.normalize(_locus(sites=[{"at": 500, "label": "Wnt site", "boxed": False, "label_size": "small"},
                                     {"at": 900, "label": "b", "size": 9}, {"at": 1200, "label": "c", "size": "x"}]))
    a, b_, c = n["tracks"][0]["sites"]
    assert "boxed" not in a and a["size"] == .8 and b_["size"] == 1.8 and "size" not in c


def test_a_box_site_with_a_span_is_a_wide_box_standing_on_the_bar():
    for style in ("science", "cell", "line"):
        for preset, scale in _SCALES:
            r = render(dict(_junction(), size={"preset": preset, "scale": scale}), style)
            assert not r["problems"] and _overlap(r) == "ok", (style, preset, scale, r["problems"])
            svg = r["svg"]
            x, y, w, h = _rect(svg, "sc-site-box")
            a, b = _first_rect(svg, "rna-wnt-target"), _first_rect(svg, "rna-venus")
            per = (b[0] + b[2] - a[0]) / (8400 - 200)                    # pt per nt along the bar
            assert abs(w - 1200 * per) < .6, (style, preset, scale)      # as wide as its span
            assert abs(x + w / 2 - (a[0] + a[2])) < .8                   # centred on the junction
            assert abs(y + h - a[1]) < .6 and h > a[3] * .6              # standing on the bar's top edge
            tx, ty, _size, _anchor = _text(svg, "lbl-rna-tag")
            assert abs(tx - (x + w / 2)) < 1 and ty < y                  # its name over it
    # a box site at one position stays the small marker it was
    r = render(_junction(sites=[{"at": 6000, "label": "Tag", "shape": "box"}]), "science")
    assert not r["problems"] and _rect(r["svg"], "sc-site-box")[2] < 6
    # "h" sets the wide box's height in bar heights
    r = render(_junction(sites=[{"at": 5400, "end": 6600, "label": "Tag", "shape": "box", "h": .5}]), "science")
    bar = _first_rect(r["svg"], "rna-wnt-target")
    assert abs(_rect(r["svg"], "sc-site-box")[3] - bar[3] * .5) < .4


def test_a_track_name_after_the_right_end_of_its_bar():
    for style in ("science", "nature", "soft3d"):
        for preset, scale in _SCALES:
            r = render(dict(_junction(name_side="right"), size={"preset": preset, "scale": scale}), style)
            assert not r["problems"] and _overlap(r) == "ok", (style, preset, scale, r["problems"])
            svg = r["svg"]
            tx, ty, size, anchor = _text(svg, "lbl-rna")
            first, last = _first_rect(svg, "rna-wnt-target"), _first_rect(svg, "rna-b")
            assert anchor == "start" and tx > last[0] + last[2] + 2, (style, preset, scale)
            assert first[1] - 1 < ty < first[1] + first[3] + size * .5           # level with the bar
            assert tx + measure("reporter RNA", size, True) < r["w_pt"] - 2      # on the page
    left = render(_junction(), "science")
    assert _text(left["svg"], "lbl-rna")[3] == "end"                             # the usual column at the left
    assert _first_rect(left["svg"], "rna-wnt-target")[0] > _first_rect(
        render(_junction(name_side="right"), "science")["svg"], "rna-wnt-target")[0]    # the bar takes that room
    for alias in ({"name_side": "Right"}, {"label_at": "end"}, {"name_at": "after"}):
        n, notes = P.normalize(_junction(**alias))
        assert n["tracks"][0].get("name_side") == "right" and not notes, alias
    n, notes = P.normalize(_junction(name_side="below"))
    assert "name_side" not in n["tracks"][0] and any("name_side" in x for x in notes)
    n, notes = P.normalize(_junction(name_side="left"))
    assert "name_side" not in n["tracks"][0] and not notes


def test_the_tail_keeps_its_place_before_a_name_at_the_right():
    r = render(_junction(name_side="right", tail="AAAA"), "science")
    assert not r["problems"] and _overlap(r) == "ok"
    tail, name = _text(r["svg"], "lbl-rna-tail"), _text(r["svg"], "lbl-rna")
    assert name[0] > tail[0] + 8


def test_the_wide_box_and_the_name_at_the_right_inside_an_abstract_page():
    page = {"kind": "abstract", "arrangement": "flow", "letter": "A", "panel_style": "none", "arrows": "none",
            "panels": [{"title": "Wild type", "items": [{"glyph": "organoid", "label": ""}]},
                       {"title": "Reporter line", "items": [{"glyph": "organoid", "label": ""}]}],
            "sequence": {"tracks": [dict(_junction()["tracks"][0], name_side="right", height=.6)]}}
    for style in ("science", "nature", "conjecture"):
        for scale in (.8, 1.0, 1.3):
            r = render(dict(page, size={"preset": "double", "scale": scale}), style)
            assert not r["problems"] and _overlap(r) == "ok", (style, scale, r["problems"])
            svg = r["svg"]
            x, y, w, h = _rect(svg, "sc-site-box")
            rid = re.search(r'<g id="([^"]*rna-wnt-target)"', svg).group(1)
            pre = rid[:-len("rna-wnt-target")]
            a, last = _first_rect(svg, rid), _first_rect(svg, pre + "rna-b")
            assert w > a[3] * 1.5 and abs(y + h - a[1]) < .6 and abs(x + w / 2 - (a[0] + a[2])) < .8
            name = _text(svg, pre + "lbl-rna")
            assert name[3] == "start" and name[0] > last[0] + last[2] + 2


def test_the_new_fields_read_back_as_themselves_and_stand_in_the_guide():
    for sp in (_locus(), _junction(name_side="right"), _junction(name_side="right", tail="AAAA")):
        once = render(sp, "science")["spec"]
        assert render(once, "science")["spec"] == once
    g = P.guide("sequence")
    assert '"name_side"' in g and '"boxed"' in g and len(g) < 20000


def test_a_long_name_keeps_air_from_the_short_names_packed_beside_it():
    segs = [("a", 8200, 8500), ("b", 8550, 8800), ("c", 8850, 9100), ("d", 9150, 9400), ("e", 9450, 9700),
            ("3'UTR", 9750, 10000)]
    sp = {"kind": "sequence", "title": "Clock gene cluster", "size": {"w_mm": 110}, "tracks": [
        {"type": "genome", "id": "g", "label": "", "length": 10000, "numbers": False, "ruler": False,
         "domains": [{"start": 0, "end": 8150, "label": "per1"}] +
                    [{"start": a, "end": b, "label": n, "label_side": "above"} for n, a, b in segs]}]}
    for style in ("science", "nature", "cell"):
        r = render(sp, style)
        assert not r["problems"] and _overlap(r) == "ok", (style, r["problems"])
        n_, u_ = _text(r["svg"], "lbl-g-e"), _text(r["svg"], "lbl-g-3-utr")
        if abs(n_[1] - u_[1]) < .5:                                          # on one line: a clear gap between
            gap = (u_[0] - measure("3'UTR", u_[2]) / 2) - (n_[0] + measure("e", n_[2]) / 2)
            assert gap > u_[2] * .25, (style, gap)
