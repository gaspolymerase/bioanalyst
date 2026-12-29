"""Round 7, sequence and concept: a cycle laid on a rectangle with arcs of a least length; boundary numbers kept on
one line before any is lifted; a drawing's size and a track's gap; a part drawn over the one before it; the names
of a close run of small segments on one tight line."""

import math
import re

from benchanalyst.schematics import spec as P
from benchanalyst.schematics.render import render

_SCALES = [(p, s) for p in ("single", "double") for s in (.8, 1.0, 1.3, 1.6)]


def _overlap(r):
    return next(c["level"] for c in r["checks"] if c["id"] == "overlap")


def _cycle(n=5, **kw):
    names = ["Fertilised egg", "Larva", "Juvenile", "Adult", "Spawning pair", "Ageing", "Rest"][:n]
    glyphs = ["embryo", "zebrafish_larva", "zebrafish", "zebrafish", "zebrafish", "zebrafish", "zebrafish_larva"]
    steps = ["Hatching", "Metamorphosis", "Maturation", "Pairing", "Spawning", "Decline", "Renewal"]
    ids = "abcdefg"[:n]
    return {"kind": "concept", "arrangement": "cycle", "center": "Zebrafish life cycle",
            "stages": [{"id": i, "title": t, "glyph": g} for i, t, g in zip(ids, names, glyphs)],
            "links": [{"from": ids[i], "to": ids[(i + 1) % n], "label": steps[i]} for i in range(n)], **kw}


def _arcs(r):
    """The length of each link's bow: (id, chord length) from its path's first and last point."""
    out = {}
    for m in re.finditer(r'<g id="(link-[^"]+)"[^>]*>(.*?)</g>', r["svg"], re.S):
        d = re.search(r'<path d="M([-\d.]+),([-\d.]+) A[^"]*? ([-\d.]+),([-\d.]+)"', m.group(2))
        tip = re.search(r'class="sc-arrowhead" d="M([-\d.]+),([-\d.]+)', m.group(2))
        if d:
            x0, y0 = float(d.group(1)), float(d.group(2))
            x1, y1 = (float(tip.group(1)), float(tip.group(2))) if tip else (float(d.group(3)), float(d.group(4)))
            out[m.group(1)] = math.hypot(x1 - x0, y1 - y0)
    return out


def test_a_cycle_of_long_drawings_stands_on_a_rectangle_and_no_arc_is_a_stub():
    for style in ("nature", "cell", "science"):
        for preset, scale in _SCALES:
            r = render(_cycle(size={"preset": preset, "scale": scale}), style)
            assert not r["problems"] and _overlap(r) == "ok", (style, preset, scale)
            b = r["boxes"]
            mid = {i: (b[i]["x"] + b[i]["w"] / 2, b[i]["y"] + b[i]["h"] / 2) for i in "abcde"}
            # the first stage top centre; two columns under it, each row level, the lower pair as far apart as
            # the upper pair
            assert mid["a"][1] < mid["b"][1] < mid["c"][1], (style, preset, scale)
            assert abs(mid["b"][1] - mid["e"][1]) < .6 and abs(mid["c"][1] - mid["d"][1]) < .6
            assert abs(mid["b"][0] - mid["c"][0]) < .6 and abs(mid["e"][0] - mid["d"][0]) < .6
            assert abs((mid["b"][0] + mid["e"][0]) / 2 - mid["a"][0]) < 1
            arcs = _arcs(r)
            assert len(arcs) == 5
            assert min(arcs.values()) >= 20, (style, preset, scale, arcs)       # none a stub (pt on the layout)
            assert max(arcs.values()) <= min(arcs.values()) * 3.6, (style, preset, scale, arcs)
            # the words in the middle stand between the two rows, clear of every stage
            m = re.search(r'<text[^>]*id="lbl-center"[^>]*>', r["svg"]).group(0)
            cy = float(re.search(r'\by="([-\d.]+)"', m).group(1))
            assert b["b"]["y"] + b["b"]["h"] - 6 < cy < b["c"]["y"] + 6, (style, preset, scale)
            for i in "abcde":                                                   # nothing off the page
                assert b[i]["x"] >= 0 and b[i]["x"] + b[i]["w"] <= r["w_pt"] + .5
    wide = render(_cycle(size={"preset": "single"}), "nature")
    assert wide["w_mm"] > wide["h_mm"]                                          # wider than deep


def test_the_ring_can_be_asked_round_or_box_and_reads_back():
    box = render(_cycle(), "nature")
    rnd = render(_cycle(ring="round"), "nature")
    assert rnd["spec"]["ring"] == "round" and "ring" not in box["spec"]
    assert box["svg"] != rnd["svg"]
    b = rnd["boxes"]                                 # on the round the lower pair stands nearer than the upper
    assert abs(b["c"]["x"] - b["d"]["x"]) < abs(b["b"]["x"] - b["e"]["x"]) - 5
    for n in (3, 4, 6, 7):                           # a box holds any count: an even one has a stage at the foot
        for style in ("nature", "conjecture"):
            for scale in (.8, 1.0, 1.4):
                r = render(_cycle(n, ring="rectangle", size={"preset": "single", "scale": scale}), style)
                assert r["spec"]["ring"] == "box" and not r["problems"] and _overlap(r) == "ok", (n, style, scale)
                arcs = _arcs(r)
                assert len(arcs) == n and min(arcs.values()) >= 18, (n, style, scale, arcs)
                if n % 2 == 0:
                    foot, top = r["boxes"]["abcdefg"[n // 2]], r["boxes"]["a"]
                    assert abs(foot["x"] + foot["w"] / 2 - top["x"] - top["w"] / 2) < 1
                    assert foot["y"] > max(r["boxes"][i]["y"] for i in "abcdefg"[:n] if i != "abcdefg"[n // 2])
    clean, notes = P.normalize(_cycle(ring="hexagon"))
    assert "ring" not in clean and any("ring" in n_ for n_ in notes)
    one = render(_cycle(ring="box", center_width=.5), "nature")
    assert render(one["spec"], "nature")["spec"] == one["spec"]
    assert 'id="link-a-b" class="sc-el sc-relation"' in one["svg"] and 'class="sc-arrowhead"' in one["svg"]


_BAR = {"type": "protein", "id": "bar", "label": "", "length": 353, "numbers": "above", "number_angle": 0,
        "names_inside": True, "domains": [
            {"start": 1, "end": 60, "label": "N"}, {"start": 60, "end": 92, "label": "A"},
            {"start": 92, "end": 113, "label": "B"}, {"start": 113, "end": 130, "label": "C"},
            {"start": 130, "end": 161, "label": "D"}, {"start": 161, "end": 180, "label": "E"},
            {"start": 180, "end": 254, "label": "F"}, {"start": 254, "end": 268, "label": "G"},
            {"start": 268, "end": 287, "label": "H"}, {"start": 287, "end": 353, "label": "C-term"}]}


def _nums(r):
    out = []
    for t in re.findall(r'<text[^>]*sc-num[^>]*>(?:<tspan[^>]*>)?[\d,]+<', r["svg"]):
        out.append((int(re.search(r'>(\d+)<$', t.replace(",", "")).group(1)),
                    float(re.search(r'\bx="([-\d.]+)"', t).group(1)), float(re.search(r'\by="([-\d.]+)"', t).group(1)),
                    float(re.search(r'font-size="([\d.]+)"', t).group(1))))
    return out


def test_touching_boundary_numbers_stay_on_one_line_before_any_is_lifted():
    spec = {"kind": "sequence", "size": {"w_mm": 136, "scale": 1.15}, "tracks": [_BAR]}
    for style in ("nature", "science", "cell"):
        r = render(spec, style)
        assert not r["problems"] and _overlap(r) == "ok", style
        nums = _nums(r)
        assert sorted(n for n, *_ in nums) == [1, 60, 92, 113, 130, 161, 180, 254, 268, 287, 353], style
        assert len({round(y, 1) for _, _, y, _ in nums}) == 1, style            # eleven numbers, one level
        assert "sc-num-lead" not in r["svg"] and "note" not in r["boxes"]["bar"]
        assert len({z for *_, z in nums}) == 1                                  # and one size
    for preset, scale in _SCALES:                    # at any size: every number drawn or named in the note
        r = render({"kind": "sequence", "size": {"preset": preset, "scale": scale}, "tracks": [_BAR]}, "nature")
        assert not r["problems"] and _overlap(r) == "ok", (preset, scale)
        lost = {1, 60, 92, 113, 130, 161, 180, 254, 268, 287, 353} - {n for n, *_ in _nums(r)}
        assert not lost or all(str(v) in r["boxes"]["bar"].get("note", "") for v in lost), (preset, scale, lost)


def _loci(**draw):
    return {"kind": "sequence", "tracks": [
        {"type": "construct", "label": "Reporter locus", "id": "locus", "parts": [
            {"type": "promoter"}, {"type": "end", "label": "IR", "id": "ir"},
            {"type": "cds", "id": "rna", "label": "", "length": "short", **draw.pop("part", {})},
            {"type": "cds", "label": "gfp"}]},
        {"type": "drawing", "id": "fold", "glyph": "rna_fold", "label": "guide RNA",
         "zoom_of": {"track": "locus", "from": "ir", "to": "rna"}, "place": "under", **draw}]}


def test_a_drawing_takes_a_size_and_a_track_a_gap():
    for style in ("nature", "cell"):
        for preset, scale in _SCALES:
            sz = {"preset": preset, "scale": scale}
            full = render({**_loci(), "size": sz}, style)
            small = render({**_loci(size=.67), "size": sz}, style)
            close = render({**_loci(size=.67, gap="close"), "size": sz}, style)
            for r in (full, small, close):
                assert not r["problems"] and _overlap(r) == "ok", (style, preset, scale)
            assert small["h_pt"] < full["h_pt"] - 3 and close["h_pt"] < small["h_pt"] - 5, (style, preset, scale)
            bl, bf = close["boxes"]["locus"], close["boxes"]["fold"]
            assert bf["y"] >= bl["y"] + bl["h"] - .5                             # still under the locus, not on it
            assert 'id="zoom-fold"' in close["svg"]
    clean, notes = P.normalize(_loci(size="small", gap=.4))
    assert clean["tracks"][1]["size"] == .67 and clean["tracks"][1]["gap"] == .4 and not notes
    clean, notes = P.normalize(_loci(gap="sideways"))
    assert "gap" not in clean["tracks"][1] and any("gap" in n_ for n_ in notes)
    one = render(_loci(size=.67, gap="close", part={"over": True}), "nature")
    assert render(one["spec"], "nature")["spec"] == one["spec"]


def test_a_part_is_drawn_over_the_one_before_it():
    for style in ("nature", "science", "conjecture"):
        for preset, scale in _SCALES:
            sz = {"preset": preset, "scale": scale}
            apart = render({**_loci(), "size": sz}, style)["boxes"]
            r = render({**_loci(part={"over": .5}), "size": sz}, style)
            assert not r["problems"] and _overlap(r) == "ok", (style, preset, scale)
            b = r["boxes"]
            assert apart["rna"]["x"] >= apart["ir"]["x"] + apart["ir"]["w"] - .1
            mid = b["ir"]["x"] + b["ir"]["w"] / 2
            assert abs(b["rna"]["x"] - mid) < .6, (style, preset, scale)         # it starts at the end box's middle
            assert r["svg"].index('id="rna"') > r["svg"].index('id="ir"')        # and is drawn after it: on top
            assert b["rna"]["w"] == apart["rna"]["w"]
    clean, notes = P.normalize(_loci(part={"overlap": True}))
    assert clean["tracks"][0]["parts"][2]["over"] == .5
    clean, notes = P.normalize(_loci(part={"over": 7}))
    assert "over" not in clean["tracks"][0]["parts"][2] and any("over" in n_ for n_ in notes)


_GENOME = {"type": "genome", "id": "g", "label": "", "length": 30000, "unit": "nt", "height": .7,
           "ruler": {"step": 5000, "side": "above"}, "domains": [
               {"start": 470, "end": 20900, "label": "Replicase"},
               {"start": 20930, "end": 25150, "label": "Spike"}] + [
               {"start": a, "end": b, "label": n, "label_side": "above", **({"dy": .15} if i % 2 else {})}
               for i, (a, b, n) in enumerate([(25220, 25780, "3a"), (25920, 26250, "E"), (26480, 27090, "M"),
                                              (27140, 27490, "6"), (27610, 27890, "7a"), (27980, 28270, "7b"),
                                              (28360, 28780, "8"), (28900, 29440, "N"), (29600, 30000, "UTR")])]}


def test_the_names_of_a_close_run_of_segments_stand_on_one_tight_line():
    spec = {"kind": "sequence", "size": {"w_mm": 110}, "tracks": [_GENOME]}
    for style in ("science", "nature"):
        r = render(spec, style)
        assert not r["problems"] and _overlap(r) == "ok", style
        ys = {}
        for n in ("3a", "E", "M", "6", "7a", "7b", "8", "N", "UTR"):
            m = re.search(r'<text[^>]*id="lbl-g-' + re.escape(n.lower()) + r'"[^>]*>', r["svg"], re.I)
            assert m, (style, n)
            ys[n] = round(float(re.search(r'\by="([-\d.]+)"', m.group(0)).group(1)), 1)
        near = max(ys.values())                      # the line next to the bar
        lifted = [n for n, y in ys.items() if y < near - 1]
        assert len(lifted) <= 2, (style, ys)         # the fewest lifted (first-fit lifted four of the nine)
        assert len({y for y in ys.values()}) <= 2
    for preset, scale in _SCALES:
        r = render({"kind": "sequence", "size": {"preset": preset, "scale": scale}, "tracks": [_GENOME]}, "science")
        assert not r["problems"] and _overlap(r) == "ok", (preset, scale)
