"""Sequence maps: butted segments in the journals' manner, site call-outs, rulers, zooms, rows, brackets, indels."""
import re

from benchanalyst.schematics import spec as P
from benchanalyst.schematics import styles as S
from benchanalyst.schematics.render import render
from benchanalyst.schematics.svg import measure

PROTEIN = {"type": "protein", "label": "Axin2", "length": 840, "domains": [
    {"start": 1, "end": 20, "label": "SP"}, {"start": 80, "end": 200, "label": "RGS", "color": "#C0392B"},
    {"start": 200, "end": 460, "label": "Catenin-binding", "color": "#F5E8A0"},
    {"start": 760, "end": 840, "label": "DIX", "color": "#2E4E9E"}]}


def _overlap(r):
    return next(c for c in r["checks"] if c["id"] == "overlap")["level"]


def test_domains_butt_square_and_names_follow_the_fill_in_the_journal_styles():
    spec = {"kind": "sequence", "tracks": [PROTEIN]}
    for style in ("nature", "science"):
        r = render(spec, style)
        assert not r["problems"]
        rgs, cat = r["boxes"]["axin2-rgs"], r["boxes"]["axin2-catenin-binding"]
        assert abs(rgs["x"] + rgs["w"] - cat["x"]) < .05          # neighbours share an edge
        dom = re.search(r'id="axin2-rgs".*?</g>', r["svg"], re.DOTALL).group(0)
        assert "rx=" not in dom                                   # square corners
        assert 'fill="#FFFFFF"' in dom and "font-weight" not in dom   # white, regular, on the saturated fill
        pale = re.search(r'id="axin2-catenin-binding".*?</g>', r["svg"], re.DOTALL).group(0)
        assert f'fill="{S.get(style).ink}"' in pale                # ink on the pale one
        assert 'class="sc-chain"' in r["svg"] and "<rect class=\"sc-chain\"" not in r["svg"]   # a hairline linker
        num = re.search(r'<text class="sc-label sc-num" x="[\d.]+" y="([\d.]+)"', r["svg"])
        assert float(num.group(1)) < rgs["y"]                      # boundary numbers over the bar
    plain = re.search(r'id="axin2-rgs".*?</g>', render(spec, "nature")["svg"], re.DOTALL).group(0)
    assert 'stroke="#C0392B"' in plain                             # Nature: no outline but the fill's own
    r = render(spec, "nature")
    assert 'font-weight="bold"' not in re.search(r'<text[^>]*id="lbl-axin2"[^>]*>', r["svg"]).group(0)
    assert 'font-weight="bold"' in re.search(r'<text[^>]*id="lbl-axin2"[^>]*>', render(spec, "cell")["svg"]).group(0)


def test_segments_switch_and_signal_peptide():
    clean, notes = P.normalize({"kind": "sequence", "segments": "contiguous", "tracks": [
        dict(PROTEIN, segments="rounded"), dict(PROTEIN, segments="wobbly")]})
    assert clean["segments"] == "butted" and clean["tracks"][0]["segments"] == "spaced"
    assert "segments" not in clean["tracks"][1] and any("wobbly" in n for n in notes)
    r = render({"kind": "sequence", "tracks": [dict(PROTEIN, segments="spaced")]}, "cell")
    assert not r["problems"] and re.search(r'id="axin2-rgs"[^>]*><rect[^>]* rx="[1-9]', r["svg"])
    r = render({"kind": "sequence", "tracks": [PROTEIN]}, "cell")
    sp = re.search(r'id="axin2-sp"[^>]*><rect[^>]*fill="(#[0-9A-F]{6})"', r["svg"]).group(1)
    assert S.luminance(sp) > .5                                    # a pale grey segment, square, no end cap
    assert not re.search(r'rx="[1-9.]', re.search(r'id="axin2-sp".*?</g>', r["svg"], re.DOTALL).group(0))


def test_many_close_sites_fan_without_overlap_on_either_side():
    sites = [{"at": 500 + 6 * i, "label": f"S{500 + 6 * i}A", "kind": "mutation"} for i in range(10)]
    for side in ("above", "below"):
        t = dict(PROTEIN, sites=[dict(s, side=side) for s in sites])
        for style in ("nature", "cell", "science"):
            r = render({"kind": "sequence", "tracks": [t]}, style)
            assert not r["problems"] and _overlap(r) == "ok"
            assert r["svg"].count(f'data-side="{side}"') == 10
            bar = r["boxes"]["axin2-rgs"]
            ys = [float(m) for m in re.findall(r'id="lbl-axin2-s5\d\da" x="[\d.]+" y="([\d.]+)"', r["svg"])]
            assert len(ys) == 10
            assert all(y < bar["y"] for y in ys) if side == "above" else all(y > bar["y"] + bar["h"] for y in ys)
            xs = [float(m) for m in re.findall(r'id="lbl-axin2-s5\d\da" x="([\d.]+)"', r["svg"])]
            assert xs == sorted(xs) and xs[-1] - xs[0] > 100       # spread along the bar, in the sites' order


def test_site_markers_colours_and_a_shared_bracket():
    t = dict(PROTEIN, sites=[
        {"at": 100, "label": "a", "marker": "tick"}, {"at": 300, "label": "b", "marker": "pin", "color": "red"},
        {"at": 500, "label": "c", "marker": "triangle", "group": "hotspot"},
        {"at": 520, "label": "d", "marker": "star", "group": "hotspot"}, {"at": 700, "label": "e", "marker": "wavy"}])
    clean, _ = P.normalize({"kind": "sequence", "tracks": [t]})
    assert [s.get("marker") for s in clean["tracks"][0]["sites"]] == ["tick", "lollipop", "triangle", "star", None]
    r = render({"kind": "sequence", "tracks": [t]}, "nature")
    assert not r["problems"] and _overlap(r) == "ok"
    for m in ("tick", "lollipop", "triangle", "star"):
        assert f'data-marker="{m}"' in r["svg"]
    assert f'fill="{S.soften("#D55E00")}"' in re.search(r'id="axin2-b".*?</g>', r["svg"], re.DOTALL).group(0)
    assert r["svg"].count('class="sc-el sc-site-group"') == 1 and ">hotspot<" in r["svg"]
    g, c, d = r["boxes"]["axin2-c-group"], r["boxes"]["axin2-c"], r["boxes"]["axin2-d"]
    assert g["x"] <= c["x"] + .1 and g["x"] + g["w"] >= d["x"] + d["w"] - .1


def test_ruler_units_and_common_scale():
    g = {"type": "genome", "label": "Genome", "length": 30000, "ruler": {"step": 5000}, "domains": [
        {"start": 0, "end": 13000, "label": "orf1a"}, {"start": 13000, "end": 21000, "label": "orf1b"},
        {"start": 27000, "end": 27300, "label": "E"}]}
    r = render({"kind": "sequence", "tracks": [g]}, "science")
    assert not r["problems"] and _overlap(r) == "ok"
    assert 'class="sc-el sc-ruler"' in r["svg"] and ">30000 nt<" in r["svg"] and ">15000<" in r["svg"]
    assert r["boxes"]["genome-ruler"]["y"] < r["boxes"]["genome-orf1a"]["y"]      # a genome's ruler is over it
    r = render({"kind": "sequence", "tracks": [dict(g, ruler={"unit": "kb", "side": "below"})]}, "nature")
    assert ">30 kb<" in r["svg"] and r["boxes"]["genome-ruler"]["y"] > r["boxes"]["genome-orf1a"]["y"]
    gene = {"type": "gene", "label": "axin2", "length": 12000, "ruler": True, "exons": [[0, 900], [5000, 6000]]}
    r = render({"kind": "sequence", "tracks": [gene]})
    assert 'class="sc-el sc-ruler"' in r["svg"] and 'id="scale-bar"' not in r["svg"]
    two = [dict(PROTEIN, label="Long", length=1680), dict(PROTEIN, label="Short")]
    full = render({"kind": "sequence", "tracks": two})
    same = render({"kind": "sequence", "same_scale": True, "tracks": two})
    assert abs(full["boxes"]["short-dix"]["w"] - 2 * same["boxes"]["short-dix"]["w"]) < 1


def test_zoom_joins_a_region_to_the_next_track_and_rows_sit_side_by_side():
    spec = {"kind": "sequence", "tracks": [
        {"type": "construct", "label": "Locus A", "row": 1, "parts": [
            {"type": "promoter"}, {"type": "cds", "label": "wnt3"}, {"type": "cds", "label": "wnt9b"}]},
        {"type": "construct", "label": "Locus B", "row": 1, "parts": [{"type": "cds", "label": "axin2"}]},
        {"type": "protein", "label": "Wnt3", "length": 355, "zoom_of": {"track": "Locus A", "from": "wnt3"},
         "domains": [{"start": 1, "end": 20, "label": "SP"}, {"start": 40, "end": 340, "label": "Wnt"}]},
        {"type": "drawing", "label": "guide RNA", "glyph": "stem_loop", "zoom_of": "Locus B"},
        {"type": "protein", "label": "x", "length": 100, "zoom_of": "nowhere", "domains": []}]}
    clean, notes = P.normalize(spec)
    assert clean["tracks"][2]["zoom_of"]["from"] == "locus-a-cds" and "zoom_of" not in clean["tracks"][4]
    assert any("nowhere" in n for n in notes)
    for style in ("nature", "cell"):
        r = render(spec, style)
        assert not r["problems"] and _overlap(r) == "ok"
        a, b = r["boxes"]["locus-a"], r["boxes"]["locus-b"]
        assert a["x"] + a["w"] < b["x"] and abs(a["y"] - b["y"]) < 30      # one row, left and right
        assert r["svg"].count('class="sc-el sc-zoom"') == 2
        d = re.search(r'id="zoom-wnt3"[^>]*><path d="([^"]+)"', r["svg"]).group(1)
        pts = [tuple(map(float, p.split(","))) for p in re.findall(r"[ML]([\d.]+,[\d.]+)", d)]
        gene, bar = r["boxes"]["locus-a-cds"], r["boxes"]["wnt3-wnt"]
        assert abs(pts[0][0] - gene["x"]) < .1 and abs(pts[3][0] - (gene["x"] + gene["w"])) < .1
        assert pts[2][1] < bar["y"] and pts[2][1] > gene["y"] + gene["h"] * .8


def test_brackets_on_either_side_and_over_parts():
    spec = {"kind": "sequence", "tracks": [
        dict(PROTEIN, regions=[{"start": 80, "end": 460, "label": "core"},
                               {"start": 80, "end": 460, "label": "scaffold", "side": "below"}]),
        {"type": "fusion", "label": "Receptor", "parts": ["scFv", "hinge", "TM", "4-1BB", "CD3z"],
         "regions": [{"from": "scFv", "to": "hinge", "label": "extracellular"}, {"from": "TM", "label": "TM"},
                     {"from": "4-1BB", "to": "CD3z", "label": "intracellular"}, {"from": "nope", "label": "x"}],
         "sites": [{"on": "CD3z", "label": "Y142F", "kind": "mutation"}, {"on": "nope", "label": "lost"}]}]}
    clean, notes = P.normalize(spec)
    assert len(clean["tracks"][1]["regions"]) == 3 and len(clean["tracks"][1]["sites"]) == 1
    assert sum("no part" in n for n in notes) == 2
    for style in ("nature", "cell"):
        r = render(spec, style)
        assert not r["problems"] and _overlap(r) == "ok"
        bar = r["boxes"]["axin2-rgs"]
        assert r["boxes"]["axin2-core"]["y"] < bar["y"] < r["boxes"]["axin2-scaffold"]["y"]
        ys = {round(r["boxes"][f"receptor-{n}"]["y"]) for n in ("extracellular", "tm-2", "intracellular")
              if f"receptor-{n}" in r["boxes"]}
        assert len(ys) == 1                                        # adjoining brackets share one line
        box = r["boxes"]["receptor-cd3z"]
        assert box["y"] > r["boxes"]["receptor-y142f"]["y"]         # the call-out is over its part


def test_insertion_cassette_and_deletion_gap():
    gene = {"type": "gene", "label": "axin2", "length": 12000, "exons": [[0, 900], [5000, 6000], [8000, 8600]],
            "sites": [{"at": 5500, "label": "knock-in", "cassette": ["P2A", "GFP"]},
                      {"at": 7800, "end": 9000, "kind": "deletion"}]}
    clean, _ = P.normalize({"kind": "sequence", "tracks": [gene]})
    assert clean["tracks"][0]["sites"][0]["kind"] == "insertion"
    for style in ("nature", "cell"):
        prot = dict(PROTEIN, sites=[{"at": 500, "end": 700, "kind": "del"}])
        r = render({"kind": "sequence", "tracks": [gene, prot]}, style)
        assert not r["problems"] and _overlap(r) == "ok"
        assert 'data-marker="cassette"' in r["svg"] and ">GFP<" in r["svg"] and ">knock-in<" in r["svg"]
        assert r["svg"].count('class="sc-gap"') == 2 and r["svg"].count(">\u0394<") == 2


def test_construct_in_the_plain_manner_fits_names_and_closes_ends():
    spec = {"kind": "sequence", "size": {"preset": "single"}, "tracks": [
        {"type": "construct", "label": "Reporter", "ends": "ltr", "scale": "bp", "parts": [
            {"type": "promoter", "label": "EF1a", "bp": 300},
            {"type": "cds", "label": "Destabilised luciferase", "bp": 200},
            {"type": "cds", "label": "mCherry", "bp": 700}]},
        {"type": "construct", "label": "Plasmid", "ends": "circular", "backbone": "pUC19", "parts": [
            {"type": "promoter"}, {"type": "cds", "label": "KanR"}]}]}
    clean, _ = P.normalize(spec)
    assert [p["type"] for p in clean["tracks"][0]["parts"]][::4] == ["itr", "itr"] and clean["tracks"][1]["circular"]
    r = render(spec, "nature")
    assert not r["problems"] and _overlap(r) == "ok"
    pro = re.search(r'id="reporter-promoter".*?</g>', r["svg"], re.DOTALL).group(0)
    assert f'stroke="{S.get("nature").ink}"' in pro and "#D" not in pro       # a black hairline arrow
    cds = r["boxes"]["reporter-cds"]
    lbl = re.search(r'id="lbl-reporter-cds" x="([\d.]+)" y="([\d.]+)"[^>]*font-size="([\d.]+)"', r["svg"])
    size = float(lbl.group(3))                                     # the name stays in its box (smaller if need be)
    assert size <= S.get("nature").font_size and measure("Destabilised luciferase", size) < cds["w"]
    crowd = {"kind": "sequence", "size": {"preset": "single"}, "tracks": [{"type": "construct", "parts": [
        {"type": "cds", "label": f"Long gene name {i}"} for i in range(7)]}]}
    r2 = render(crowd, "nature")
    assert not r2["problems"] and _overlap(r2) == "ok"
    box = r2["boxes"]["construct-cds"]
    y = float(re.search(r'id="lbl-construct-cds" x="[\d.]+" y="([\d.]+)"', r2["svg"]).group(1))
    assert y > box["y"] + box["h"] * .82                           # and goes underneath when even that is too wide
    assert 'class="sc-ring"' in r["svg"] and ">pUC19<" in r["svg"]
    assert render(spec, "cell")["problems"] == [] and render(spec, "science")["problems"] == []


def test_the_guide_names_the_new_fields():
    g = P.guide("sequence")
    for word in ("zoom_of", '"row"', "ruler", "cassette", '"segments"', "same_scale", "marker", "genome", '"on"'):
        assert word in g


# ------------------------------------------------------------------ narrow maps, new parts, a chain stood on end
CROWDED = {"type": "protein", "label": "Clock kinase", "length": 900, "termini": True, "domains": [
    {"start": 5, "end": 30, "label": "N"}, {"start": 50, "end": 250, "label": "Kinase", "color": "#F5D547"},
    {"start": 250, "end": 360, "label": "Interface", "color": "#F08A2E"},
    {"start": 360, "end": 580, "label": "PAS-A", "color": "#3B6FD4"},
    {"start": 580, "end": 810, "label": "PAS-B", "color": "#D8362E"},
    {"start": 810, "end": 900, "label": "Tail", "color": "#3FA24A"}],
    "sites": [{"at": 500, "label": "S500", "marker": "lollipop"}]}


def test_numbers_that_crowd_on_a_narrow_map_are_turned_not_dropped():
    spec = {"kind": "sequence", "size": {"preset": "science_single"}, "tracks": [CROWDED]}
    for style in ("science", "nature", "cell"):
        r = render(spec, style)
        assert not r["problems"] and _overlap(r) == "ok"
        nums = re.findall(r'<text transform="rotate\(-90 [^"]*" class="sc-label sc-num"[^>]*>(\d+)<', r["svg"])
        assert {"30", "50", "250", "360", "580", "810", "900"} <= set(nums)       # every boundary is there
        assert "page_edge" not in [c["id"] for c in r["checks"]]
        # the track's name sits over the track in a narrow figure, and is no larger than the names in the bar
        name = re.search(r'<text[^>]*id="lbl-clock-kinase"[^>]*>', r["svg"]).group(0)
        assert 'text-anchor="start"' in name
        size = float(re.search(r'font-size="([\d.]+)"', name).group(1))
        assert size <= S.get(style).small_size + .5 + 1e-6
    wide = render({"kind": "sequence", "size": {"preset": "double"}, "tracks": [CROWDED]}, "nature")
    assert "rotate(-90" not in wide["svg"]                                      # room enough: level numbers
    level = dict(CROWDED, number_angle=0)
    r = render({"kind": "sequence", "size": {"preset": "science_single"}, "tracks": [level]}, "science")
    assert "rotate(" not in r["svg"]
    slant = dict(CROWDED, number_angle="angled", sites=[])
    r = render({"kind": "sequence", "size": {"preset": "single"}, "tracks": [slant]}, "cell")
    assert "rotate(-45" in r["svg"] and not r["problems"]


def test_many_outside_names_on_a_narrow_map_read_upward_and_stay_apart():
    doms = [{"start": 1 + 60 * i, "end": 60 * (i + 1), "label": f"Repeat {i + 1}"} for i in range(14)]
    spec = {"kind": "sequence", "size": {"w_mm": 60}, "tracks": [
        {"type": "protein", "label": "Titin fragment", "length": 840, "domains": doms}]}
    for style in ("nature", "cell", "science"):
        r = render(spec, style)
        assert not r["problems"] and _overlap(r) == "ok"
        assert len(re.findall(r'id="lbl-titin-fragment-repeat-\d+"', r["svg"])) == 14
        assert next(c for c in r["checks"] if c["id"] == "text_size")["level"] == "ok"
    below = {"kind": "sequence", "tracks": [dict(PROTEIN, names="below")]}
    r = render(below, "cell")
    rgs = r["boxes"]["axin2-rgs"]
    y = float(re.search(r'<text[^>]*id="lbl-axin2-rgs"[^>]*\by="([\d.]+)"', r["svg"]).group(1))
    assert y > rgs["y"] + rgs["h"] and _overlap(r) == "ok"                       # every name under its segment


def test_templates_stay_clean_at_small_widths_and_compact_puts_names_over_the_tracks():
    from benchanalyst.schematics import templates as T
    for t in T.TEMPLATES:
        if t["spec"]["kind"] != "sequence":
            continue
        for w in (60, 90):
            for style in ("nature", "cell", "science"):
                r = render(dict(t["spec"], size={"w_mm": w}), style)
                bad = [c["id"] for c in r["checks"] if c["id"] in ("overlap", "page_edge", "text_size")
                       and c["level"] != "ok"]
                assert not r["problems"] and not bad, (t["id"], w, style, bad)
    spec = {"kind": "sequence", "compact": True, "tracks": [PROTEIN, dict(PROTEIN, label="Axin1")]}
    r, loose = render(spec, "nature"), render(dict(spec, compact=False), "nature")
    assert P.normalize(spec)[0]["compact"] is True
    assert 'text-anchor="start"' in re.search(r'<text[^>]*id="lbl-axin2"[^>]*>', r["svg"]).group(0)
    assert r["boxes"]["axin2"]["w"] > loose["boxes"]["axin2"]["w"]               # no column of names


def test_mobile_element_ends_a_named_repeat_array_a_short_gene_and_the_rna_drawings():
    spec = {"kind": "sequence", "tracks": [
        {"type": "construct", "label": "Transposon locus", "parts": [
            {"type": "promoter"}, {"type": "te", "label": "TE"},
            {"type": "cds", "id": "guide", "label": "", "length": "short", "color": "#E76363"},
            {"type": "cds", "label": "tnpB"}, {"type": "repeat end", "id": "te2"},
            {"type": "crispr_array", "id": "array", "repeats": 3, "colors": ["#4BC3FF", "#7CE37C", "#C9278D"]}]},
        {"type": "drawing", "glyph": "rna_fold", "label": "guide RNA", "zoom_of": {
            "track": "Transposon locus", "from": "guide", "to": "guide"}},
        {"type": "drawing", "glyph": "paired guide", "label": "dual guide"}]}
    clean, notes = P.normalize(spec)
    parts = clean["tracks"][0]["parts"]
    assert [p["type"] for p in parts] == ["promoter", "end", "cds", "cds", "end", "crispr_array"] and not notes
    assert parts[2]["rel"] == .4 and parts[5]["repeats"] == 3
    assert clean["tracks"][2]["glyph"] == "rna_duplex_hairpin"
    for style in ("nature", "science", "cell", "line"):
        r = render(spec, style)
        assert not r["problems"] and _overlap(r) == "ok"
        assert r["boxes"]["guide"]["w"] < r["boxes"]["transposon-locus-cds"]["w"] * .6   # a short RNA gene
        arr = re.search(r'id="array".*?</g>', r["svg"], re.DOTALL).group(0)
        assert arr.count('class="sc-repeat"') == 3 and arr.count(">DR<") == 3
        assert 'class="sc-array-line"' in arr
        assert 'data-glyph="end"' in r["svg"] and 'sc-glyph-rna_fold' in r["svg"]
        assert 'id="zoom-guide-rna"' in r["svg"]
    _, notes = P.normalize({"kind": "sequence", "tracks": [{"type": "construct", "parts": [
        {"type": "cds", "label": "a", "repeats": 3}, {"type": "cds", "label": "b", "length": "tiny"}]}]})
    assert any("repeats" in n for n in notes) and any("length" in n for n in notes)


def test_a_fusion_stands_on_end_through_a_membrane_at_thirty_millimetres():
    track = {"type": "fusion", "label": "Reporter receptor", "orientation": "vertical", "parts": [
        {"label": "nanobody", "shape": "pair", "color": "teal"}, {"label": "hinge", "kind": "linker"},
        {"label": "Notch core", "color": "orange"}, {"label": "Gal4", "color": "purple"},
        {"label": "VP64", "color": "red"}],
        "membrane": {"at": "Notch core"},
        "regions": [{"from": "Gal4", "to": "VP64", "label": "intracellular"}]}
    for w in (25, 30, 40):
        for style in ("nature", "cell", "science", "line"):
            r = render({"kind": "sequence", "size": {"w_mm": w}, "tracks": [track], "overrides": {
                "reporter-receptor": {"label": "Receptor"}}}, style)
            assert not r["problems"] and _overlap(r) == "ok", (w, style)
            assert "page_edge" not in [c["id"] for c in r["checks"]], (w, style)
            b = r["boxes"]
            ys = [b[i]["y"] for i in ("reporter-receptor-nanobody", "reporter-receptor-notch-core",
                                      "reporter-receptor-gal4", "reporter-receptor-vp64")]
            assert ys == sorted(ys)                                              # top to bottom
            core, mem = b["reporter-receptor-notch-core"], b["reporter-receptor-membrane"]
            assert mem["y"] < core["y"] and mem["y"] + mem["h"] > core["y"] + core["h"]
            assert mem["x"] < core["x"] and mem["x"] + mem["w"] > core["x"] + core["w"]
            name = re.search(r'<text[^>]*id="lbl-reporter-receptor-gal4"[^>]*\bx="([\d.]+)"', r["svg"])
            assert float(name.group(1)) > b["reporter-receptor-gal4"]["x"] + b["reporter-receptor-gal4"]["w"]
            assert 'stroke-dasharray' in re.search(r'id="reporter-receptor-membrane".*?</g>', r["svg"],
                                                   re.DOTALL).group(0)
            assert b["reporter-receptor-intracellular"]["x"] < b["reporter-receptor-gal4"]["x"]
    gap = dict(track, membrane={"between": ["hinge", "Notch core"], "label": "membrane"})
    r = render({"kind": "sequence", "size": {"w_mm": 60}, "tracks": [gap]}, "nature")
    m = r["boxes"]["reporter-receptor-membrane"]
    assert m["y"] >= r["boxes"]["reporter-receptor-hinge"]["y"] and \
        m["y"] + m["h"] <= r["boxes"]["reporter-receptor-notch-core"]["y"] + .01 and ">membrane<" in r["svg"]
    clean, notes = P.normalize({"kind": "sequence", "tracks": [
        {"type": "construct", "orientation": "vertical", "parts": [{"type": "cds", "label": "GFP"}]},
        {"type": "protein", "orientation": "vertical", "length": 10, "domains": []},
        {"type": "fusion", "parts": ["GFP"], "membrane": "GFP"}]})
    assert clean["tracks"][0]["type"] == "fusion" and clean["tracks"][0]["vertical"] is True
    assert "vertical" not in clean["tracks"][1] and len(notes) == 3


# ---- names turned inside a tall bar, keylines, repeat names, numbers on two lines, a second panel letter
_KINASE = {"type": "protein", "label": "Clock kinase", "length": 600, "termini": True, "domains": [
    {"start": 1, "end": 22, "label": "SP"}, {"start": 22, "end": 180, "label": "Kinase"},
    {"start": 180, "end": 205, "label": "Linker region"}, {"start": 205, "end": 300, "label": "Interface"},
    {"start": 300, "end": 318, "label": "Hinge"}, {"start": 318, "end": 332, "label": "Zn"},
    {"start": 332, "end": 600, "label": "Regulatory"}]}
_SCALES = [(p, s) for p in ("single", "double") for s in (.8, 1.0, 1.3, 1.6)]


def _text(r, eid):
    m = re.search(r'<text[^>]*id="' + re.escape(eid) + r'"[^>]*>', r["svg"])
    return m.group(0) if m else None


def test_a_name_too_wide_for_its_segment_is_shrunk_then_turned_then_set_outside():
    tall = dict(_KINASE, height=1.8)
    for style in ("science", "nature", "cell"):
        for preset, scale in _SCALES:
            r = render({"kind": "sequence", "size": {"preset": preset, "scale": scale}, "tracks": [tall]}, style)
            assert not r["problems"] and _overlap(r) == "ok", (style, preset, scale)
            assert "page_edge" not in [c["id"] for c in r["checks"] if c["level"] != "ok"], (style, preset, scale)
            for d in tall["domains"]:                        # every name is drawn once, inside or outside
                assert r["svg"].count(f'>{d["label"]}<') == 1, (style, preset, scale, d["label"])
    r = render({"kind": "sequence", "size": {"preset": "double"}, "tracks": [tall]}, "science")
    hinge = _text(r, "lbl-clock-kinase-hinge")
    assert "rotate(-90" in hinge and "sc-turned" in hinge                       # reads upward inside its segment
    b = r["boxes"]["clock-kinase-hinge"]
    x, y = (float(v) for v in re.search(r'rotate\(-90 ([\d.]+) ([\d.]+)\)', hinge).groups())
    assert b["x"] < x < b["x"] + b["w"] and b["y"] < y < b["y"] + b["h"]
    assert "rotate" not in _text(r, "lbl-clock-kinase-kinase")
    size = float(re.search(r'font-size="([\d.]+)"', hinge).group(1))
    assert size >= 5 and measure("Hinge", size) <= b["h"] - 2
    low = render({"kind": "sequence", "size": {"preset": "double"}, "tracks": [_KINASE]}, "science")
    name = _text(low, "lbl-clock-kinase-linker-region")                         # a low bar: the name goes outside
    bar = low["boxes"]["clock-kinase-linker-region"]
    assert "rotate" not in name and float(re.search(r'\by="([\d.]+)"', name).group(1)) > bar["y"] + bar["h"]


def test_a_keyline_round_every_domain_when_asked():
    spec = {"kind": "sequence", "tracks": [dict(_KINASE, id="k"), {"type": "fusion", "id": "f", "label": "Fusion",
                                                                 "parts": ["His6", "TEV", "Kinase"]}]}

    def strokes(r, eid):
        g = re.search(r'<g id="' + eid + r'".*?</g>', r["svg"], re.DOTALL).group(0)
        return re.search(r'<rect[^>]*stroke="([^"]+)"', g).group(1).lower()

    for style in ("cell", "nature", "conjecture"):
        ink = S.get(style).ink.lower()
        plain = render(spec, style)
        assert strokes(plain, "k-kinase") != ink and not plain["problems"]
        on = render(dict(spec, outline=True), style)
        assert strokes(on, "k-kinase") == ink and strokes(on, "f-tev") == ink and not on["problems"]
        one = render({**spec, "tracks": [dict(spec["tracks"][0], outline="ink"), spec["tracks"][1]]}, style)
        assert strokes(one, "k-kinase") == ink and strokes(one, "f-tev") != ink
    off = render(dict(spec, outline=False), "science")                           # science draws it by default
    assert strokes(render(spec, "science"), "k-kinase") == S.get("science").ink.lower()
    assert strokes(off, "k-kinase") != S.get("science").ink.lower()
    clean, notes = P.normalize(dict(spec, outline="wavy"))
    assert "outline" not in clean and any("outline" in n for n in notes)
    assert P.normalize(dict(spec, keyline="ink"))[0]["outline"] == "ink"


def test_each_repeat_and_spacer_of_an_array_takes_its_own_name_or_one_name_over_a_bracket():
    def spec(n, labels, **size):
        return {"kind": "sequence", "size": size or {"preset": "double"}, "tracks": [
            {"type": "construct", "label": "Locus", "parts": [
                {"type": "promoter"}, {"type": "cds", "label": "casA"},
                {"type": "crispr_array", "id": "arr", "repeats": n, "repeat_label": "DR", "spacer_labels": labels}]}]}

    for style in ("nature", "science", "cell"):
        for preset, scale in _SCALES:
            r = render(spec(3, ["sp1", "sp2"], preset=preset, scale=scale), style)
            assert not r["problems"] and _overlap(r) == "ok", (style, preset, scale)
            xs = [float(re.search(r'\bx="([\d.]+)"', _text(r, f"lbl-arr-{i}")).group(1)) for i in (1, 2, 3)]
            assert xs == sorted(xs) and min(b - a for a, b in zip(xs, xs[1:])) >= measure("DR", 5) + 2
            assert _text(r, "lbl-arr-spacer1") and _text(r, "lbl-arr-spacer2") and "sc-array-bracket" not in r["svg"]
            assert r["svg"].count('class="sc-spacer"') == 2
    r = render(spec(12, "spacer", w_mm=40), "nature")                            # no room: named once, bracketed
    assert not r["problems"] and r["svg"].count(">DR<") == 1 and r["svg"].count(">spacer<") == 1
    assert r["svg"].count("sc-array-bracket") == 2
    clean, notes = P.normalize(spec(3, 7))
    assert "spacer_labels" not in clean["tracks"][0]["parts"][2] and any("spacer_labels" in n for n in notes)
    assert P.normalize(spec(3, "sp"))[0]["tracks"][0]["parts"][2]["spacer_labels"] == ["sp", "sp"]


def test_level_boundary_numbers_go_on_two_lines_and_none_is_dropped_without_a_note():
    track = dict(_KINASE, id="k", numbers="above", number_angle=0)
    want = {"1", "22", "180", "205", "300", "318", "332", "600"}
    for style in ("nature", "science", "cell"):
        for preset, scale in _SCALES:
            r = render({"kind": "sequence", "size": {"preset": preset, "scale": scale}, "tracks": [track]}, style)
            assert not r["problems"] and _overlap(r) == "ok", (style, preset, scale)
            nums = re.findall(r'<text[^>]*class="sc-label sc-num"[^>]*>(?:<tspan[^>]*>)?([\d,]+)<', r["svg"])
            lost = want - set(nums)
            note = r["boxes"]["k"].get("note", "")
            assert not lost or all(v in note for v in lost), (style, preset, scale, lost, note)
            turned = "rotate(-90" in "".join(re.findall(r'<text[^>]*sc-num[^>]*>', r["svg"]))
            assert not turned or "turned" in note                               # level was asked: said when not kept
    # (numbers that touch are first moved a little apart or set a little smaller on ONE line: at 1.3 that holds
    # them all; at 1.6 it does not, and they go on two lines)
    for scale, lines in ((1.3, 1), (1.6, 2)):
        r = render({"kind": "sequence", "size": {"preset": "double", "scale": scale}, "tracks": [track]}, "nature")
        num = 'class="sc-label sc-num"'
        ys = {round(float(y), 1) for y in re.findall(r'<text[^>]*\by="([\d.]+)"[^>]*' + num, r["svg"])}
        ys |= {round(float(y), 1) for y in re.findall(r'<text[^>]*' + num + r'[^>]*\by="([\d.]+)"', r["svg"])}
        assert len(ys) == lines and "rotate" not in "".join(re.findall(r'<text[^>]*sc-num[^>]*>', r["svg"]))
        assert "note" not in r["boxes"]["k"] and 'data-note' not in r["svg"]


def test_a_track_takes_its_own_panel_letter():
    spec = {"kind": "sequence", "letter": "a", "tracks": [
        {"type": "construct", "label": "Reporter", "parts": [{"type": "promoter"}, {"type": "cds", "label": "gfp"}]},
        dict(_KINASE, id="k", letter="b"),
        {"type": "fusion", "id": "f", "label": "Fusion", "parts": ["His6", "Kinase"], "panel": "c"}]}
    for style in ("nature", "science", "cell"):
        for preset, scale in _SCALES:
            r = render({**spec, "size": {"preset": preset, "scale": scale}}, style)
            assert not r["problems"] and _overlap(r) == "ok", (style, preset, scale)
            b = r["boxes"]
            a_, b_, c_ = b["panel-letter"], b["letter-k"], b["letter-f"]
            assert abs(b_["x"] - a_["x"]) < .01 and abs(b_["h"] - a_["h"]) < .01 and b_["kind"] == "letter"
            assert b["reporter"]["y"] + b["reporter"]["h"] <= b_["y"] + 1        # under the first block
            assert b_["y"] + b_["h"] <= b["k"]["y"] + .1 and c_["y"] + c_["h"] <= b["f"]["y"] + .1
            assert b_["y"] < c_["y"] and 'id="letter-k" class="sc-el sc-letter"' in r["svg"]
            fa = re.search(r'font-size="([\d.]+)"', _text(r, "panel-letter-text")).group(1)
            lt = _text(r, "letter-k-text")
            assert f'font-size="{fa}"' in lt and 'font-weight="bold"' in lt
    hid = render(dict(spec, overrides={"letter-k": {"hidden": True}}), "nature")
    assert "letter-k" not in hid["boxes"]
    clean, notes = P.normalize({**spec, "tracks": [dict(_KINASE, letter="panel b")]})
    assert "letter" not in clean["tracks"][0] and any("letter" in n for n in notes)


def test_the_enveloped_virus_draws_its_proteins_apart_when_its_pose_asks():
    from benchanalyst.schematics import glyphs as G
    from benchanalyst.schematics.svg import Doc
    for style in ("cell", "science", "line", "dark"):
        plain = G.draw(Doc(style, 100, 100), "coronavirus", 50, 50, 60, 60)
        full = G.draw(Doc(style, 100, 100), "coronavirus", 50, 50, 60, 60, params={"detail": True})
        vlp = G.draw(Doc(style, 100, 100), "coronavirus", 50, 50, 60, 60,
                     params={"proteins": ["S", "M", "E", "N"], "empty": True})
        sm = G.draw(Doc(style, 100, 100), "coronavirus", 50, 50, 60, 60, params={"proteins": "S, M"})
        assert plain.count("<ellipse") == 12 and "<ellipse" not in full                # the default is as it was
        assert full.count("<circle") == 2 + 6 and sm.count("<circle") == 2             # membrane, then the N beads
        assert full.count("<path") == 6 + 6 + 3 + 1 and vlp.count("<path") == 15 and sm.count("<path") == 13
        if style != "line":
            for c in G._VIRION_COLORS.values():       # the four proteins' colours (the soft rule keeps E's yellow
                assert c.lower().lstrip("#") in full.lower()  # soft: it was a pure #F2D43D)
            red = G.draw(Doc(style, 100, 100), "coronavirus", 50, 50, 60, 60,
                         params={"detail": True, "colors": {"S": "#C0504D"}})
            assert "c0504d" in red.lower() and "d9b36c" not in red.lower()
    for part in ("S", "M", "E", "N", "membrane", "RNA", "spike", "envelope"):
        assert G.part_at("coronavirus", part)
    assert len({G.part_at("coronavirus", k) for k in ("s", "m", "e", "n", "membrane", "rna")}) == 6
    r = render({"kind": "abstract", "arrangement": "flow", "panels": [
        {"title": "Virion", "items": [{"id": "v", "glyph": "coronavirus", "label": "", "size": 1.6,
                                       "pose": {"detail": True, "colors": {"N": "#4F81BD"}},
                                       "callouts": {"S": "S", "M": "M", "E": "E", "N": "N", "RNA": "genome"}}]},
        {"title": "Particle", "items": [{"id": "p", "glyph": "coronavirus", "label": "",
                                         "pose": {"proteins": ["S", "M"], "empty": True}}]}]}, "science")
    assert not r["problems"] and r["svg"].count('data-kind="callout"') == 5 and "4f81bd" in r["svg"].lower()
    assert r["spec"]["panels"][1]["items"][0]["pose"] == {"empty": True, "proteins": ["S", "M"]}


# ---- round 5: motif boxes under a dotted bracket, number pairs, bold site labels, a hung promoter, tiled pieces
_MOTIFS = {"type": "protein", "label": "", "length": 900, "termini": True, "numbers": "both", "numbers_color": "ink",
           "domains": [{"start": 5, "end": 30, "label": "", "color": "#F2E533"},
                       {"start": 31, "end": 52, "label": "\u03b2", "color": "#7FD3E0"},
                       {"start": 53, "end": 250, "label": "Cap", "color": "#F2E533"},
                       {"start": 251, "end": 580, "label": "Fingers", "color": "#4A59B8"},
                       {"start": 581, "end": 900, "label": "Palm", "color": "#E8302A"}],
           "regions": [{"start": 251, "end": 900, "label": "Core", "line": "dotted", "drop": True}],
           "sites": [{"at": 300, "label": "G", "shape": "box", "color": "#C9B8A0"},
                     {"at": 420, "label": "F", "shape": "box", "color": "#3A4AA8"},
                     {"at": 640, "label": "A", "shape": "box", "color": "#F5E82E"},
                     {"at": 672, "label": "B", "shape": "box", "color": "#C2272D"},
                     {"at": 704, "label": "C", "shape": "box", "color": "#3BAA4A"}]}


def test_motifs_are_coloured_boxes_on_the_bar_under_one_dotted_bracket_that_runs_to_the_bar():
    spec = {"kind": "sequence", "tracks": [_MOTIFS], "size": {"w_mm": 80}}
    clean, notes = P.normalize(spec)
    tr = clean["tracks"][0]
    assert all(s["marker"] == "box" for s in tr["sites"]) and tr["number_pairs"] is True
    assert tr["regions"][0]["line"] == "dotted" and tr["regions"][0]["drop"] is True and tr["numbers_color"] == "ink"
    for style in ("science", "nature", "cell", "line"):
        r = render(spec, style)
        assert not r["problems"] and _overlap(r) == "ok", style
        assert render(r["spec"], style)["spec"] == r["spec"]                  # a saved spec reads as itself
        svg, b = r["svg"], r["boxes"]
        assert svg.count('class="sc-site-box"') == 5 and svg.count('data-marker="box"') == 5
        bar = b[tr["domains"][3]["id"]]
        for s in tr["sites"]:
            g = re.search(rf'id="{s["id"]}".*?</g>', svg, re.DOTALL).group(0)
            if style != "line":
                assert f'fill="{s["color"]}"' in g                            # the box takes the site's colour
            y, h = (float(v) for v in re.search(
                r'sc-site-box" x="[\d.]+" y="([\d.]+)" width="[\d.]+" height="([\d.]+)"', g).groups())
            assert y < bar["y"] < y + h                                       # it stands on the bar's top edge
            assert "<path" not in g                                           # its letter over it, no leader
        reg = re.search(rf'id="{tr["regions"][0]["id"]}".*?</g>', svg, re.DOTALL).group(0)
        assert 'data-line="dotted"' in reg and "stroke-dasharray" in reg
        d = re.search(r'class="sc-bracket" d="([^"]+)"', reg).group(1)
        ys = [float(v) for v in re.findall(r",([\d.]+)", d)]
        assert abs(max(ys) - bar["y"]) < .6 and d.count("M") == 2             # legs to the bar, the line opened
        nums = re.findall(r'sc-num"[^>]*>(\d+)<', svg)
        for pair in (("30", "31"), ("52", "53"), ("250", "251"), ("580", "581")):
            assert all(v in nums for v in pair), (style, pair)                # both numbers at each boundary
        assert all("rotate(-90" in m for m in re.findall(r'<text transform="([^"]+)" class="sc-label sc-num"', svg))
        ink = S.get(style).ink
        assert all(f'fill="{ink}"' in t for t in re.findall(r'<text[^>]*sc-num[^>]*>', svg))
        beta = b[tr["domains"][1]["id"]]
        assert re.search(rf'id="lbl-{tr["domains"][1]["id"]}"', svg) and beta["w"] >= measure("\u03b2", 5) + 1
        assert r["h_mm"] < 30                                                 # a compact strip, as the journals set it
    # the same map with a name over it: the name stands beside the bracket, not a line above it
    named = render({"kind": "sequence", "labels": "above", "size": {"w_mm": 80},
                    "tracks": [dict(_MOTIFS, label="Pol")]}, "science")
    assert not named["problems"] and named["h_mm"] <= render(spec, "science")["h_mm"] + .5


def test_number_pairs_and_motif_boxes_hold_in_a_narrow_column_and_at_any_scale():
    for preset in ("science_single", "science_double"):
        for scale in (.8, 1.0, 1.3, 1.6):
            r = render({"kind": "sequence", "tracks": [_MOTIFS], "size": {"preset": preset, "scale": scale}}, "science")
            assert not r["problems"] and _overlap(r) == "ok", (preset, scale)
            assert r["svg"].count('class="sc-site-box"') == 5
            bx = sorted((float(x), float(w)) for x, w in re.findall(
                r'sc-site-box" x="([\d.]+)" y="[\d.]+" width="([\d.]+)"', r["svg"]))
            assert all(a_[0] + a_[1] <= b_[0] + .05 for a_, b_ in zip(bx, bx[1:]))     # no two boxes overlap
            if preset == "science_single" and scale > 1.2:    # too large for every pair: stepped down, and said
                assert any("the map" in n for n in r["notes"]) or r["svg"].count("sc-num") >= 10


def test_site_labels_take_bold_and_a_close_fan_stands_on_two_lines_at_one_size():
    muts = ["G339D", "S371L", "S373P", "S375F", "K417N", "N440K", "G446S", "S477N", "T478K", "E484A", "Q493R"]
    spec = {"kind": "sequence", "size": {"preset": "cell_double"}, "tracks": [
        {"type": "protein", "label": "Reporter A", "length": 460, "numbers": False, "weight": "bold",
         "domains": [{"start": 20, "end": 240, "label": "Half A"}, {"start": 240, "end": 460, "label": "Half B"}],
         "sites": [{"at": 118, "label": "K417N", "side": "below", "marker": "tick"},
                   {"at": 185, "label": "E484K", "side": "below", "marker": "tick"}]},
        {"type": "protein", "label": "Reporter B", "length": 460, "numbers": False,
         "domains": [{"start": 20, "end": 240, "label": "Half A"}, {"start": 240, "end": 460, "label": "Half B"}],
         "sites": [{"at": 300 + 10 * i, "label": m, "side": "below", "marker": "tick", "weight": "bold"}
                   for i, m in enumerate(muts)] + [{"at": 60, "label": "L452R", "side": "below", "marker": "tick"}]}]}
    clean, _ = P.normalize(spec)
    assert clean["tracks"][0]["weight"] == "bold" and all(s["key"] for s in clean["tracks"][1]["sites"][:-1])
    for style in ("cell", "nature"):
        r = render(spec, style)
        assert not r["problems"] and _overlap(r) == "ok", style
        assert render(r["spec"], style)["spec"] == r["spec"]
        t0, t1 = r["spec"]["tracks"]
        lab = {s["label"]: re.search(rf'<text[^>]*id="lbl-{s["id"]}"[^>]*>', r["svg"]).group(0)
               for t in (t0, t1) for s in t["sites"]}
        assert all('font-weight="bold"' in lab[m] for m in muts + ["K417N", "E484K"])
        assert 'font-weight="bold"' not in lab["L452R"]
        sizes = {re.search(r'font-size="([\d.]+)"', v).group(1) for v in lab.values()}
        assert len(sizes) == 1                                            # one size for every site label
        ys = {round(float(re.search(r' y="([\d.]+)"', lab[m]).group(1)), 1) for m in muts}
        assert len(ys) == 2                                               # the close run on two staggered lines
        far, site = r["boxes"][t1["sites"][-1]["id"]], t1["sites"][-1]
        assert far["w"] < measure(site["label"], 8) + 12                  # the lone site keeps its label under it


def test_a_promoter_hangs_under_its_gene_and_array_names_keep_the_label_size():
    spec = {"kind": "sequence", "size": {"preset": "single"}, "tracks": [{"type": "construct", "label": "Locus",
                                                                           "parts": [
        {"type": "cds", "id": "g1", "label": "", "color": "#E76363", "length": "short"},
        {"type": "promoter", "id": "pr", "strand": "-", "side": "below"},
        {"type": "cds", "label": "reporter", "length": "long"}, {"type": "cds", "label": "luc"},
        {"type": "promoter", "id": "p2"},
        {"type": "crispr_array", "id": "arr", "repeats": 3, "repeat_label": "DR", "spacers": False}]}]}
    clean, notes = P.normalize(spec)
    assert clean["tracks"][0]["parts"][1]["side"] == "below"
    _, n2 = P.normalize({"kind": "sequence", "tracks": [{"type": "construct", "parts": [
        {"type": "cds", "label": "x", "side": "below"}]}]})
    assert any("only a promoter" in n for n in n2)
    for style in ("nature", "science", "cell"):
        r = render(spec, style)
        assert not r["problems"] and _overlap(r) == "ok", style
        assert render(r["spec"], style)["spec"] == r["spec"]
        b = r["boxes"]
        assert 'data-side="below"' in r["svg"] and b["pr"]["kind"] == "part"
        g1 = b["g1"]
        assert b["pr"]["y"] > g1["y"] + g1["h"] * .4                      # under the line
        assert g1["x"] - 1 <= b["pr"]["x"] and b["pr"]["x"] + b["pr"]["w"] <= g1["x"] + g1["w"] + 6   # under its gene
        nxt = b[clean["tracks"][0]["parts"][2]["id"]]
        assert nxt["x"] - (g1["x"] + g1["w"]) < 6                         # it took no place of its own
        fs = S.get(style).font_size
        for i in (1, 2, 3):
            t = re.search(rf'<text[^>]*id="lbl-arr-{i}"[^>]*>', r["svg"]).group(0)
            assert abs(float(re.search(r'font-size="([\d.]+)"', t).group(1)) - fs) < .01
    if True:                                                              # the bent arrow is no higher than a gene box
        r = render(spec, "nature")
        g = re.search(r'id="p2".*?</g>', r["svg"], re.DOTALL).group(0)
        ys = [float(v) for v in re.findall(r"[ML][\d.]+,([\d.]+)", g)]
        box = r["boxes"]["g1"]
        assert max(ys) - min(ys) <= box["h"] * .5


def test_tiled_pieces_a_bent_arrow_mark_two_line_site_labels_and_a_posed_drawing():
    spec = {"kind": "sequence", "size": {"preset": "science_double"}, "tracks": [
        {"type": "genome", "id": "frags", "label": "Pieces", "length": 9000, "ruler": False, "stagger": True,
         "domains": [{"start": i * 1500, "end": (i + 1) * 1500, "label": str(i + 1), "color": "#D9D9D9"}
                     for i in range(6)],
         "sites": [{"at": 0, "label": "T7", "marker": "arrow", "key": True},
                   {"at": 2200, "label": "Lesion\nK164A / H165A", "side": "below", "marker": "tick"},
                   {"at": 800, "label": "tag", "side": "below", "marker": "tick"}]},
        {"type": "drawing", "id": "fold", "glyph": "rna_fold", "label": "fold", "color": "#E76363",
         "pose": {"stems": 4, "lead": "#3FC8D8"}, "zoom_of": {"track": "frags", "start": 1500, "end": 3000}}]}
    clean, _ = P.normalize(spec)
    assert clean["tracks"][0]["stagger"] is True and clean["tracks"][0]["sites"][0]["marker"] == "arrow"
    assert clean["tracks"][1]["pose"] == {"stems": 4, "lead": "#3FC8D8"}
    part, _ = P.normalize({"kind": "sequence", "tracks": [{"type": "construct", "parts": [
        {"type": "cds", "label": "x", "pose": {"open": True}}]}]})
    assert part["tracks"][0]["parts"][0]["pose"] == {"open": True}           # any drawn part keeps its pose
    for style in ("science", "nature", "cell"):
        r = render(spec, style)
        assert not r["problems"] and _overlap(r) == "ok", style
        assert render(r["spec"], style)["spec"] == r["spec"]
        doms = [re.search(rf'id="{d["id"]}".*?<rect x="([\d.]+)" y="([\d.]+)"', r["svg"], re.DOTALL)
                for d in r["spec"]["tracks"][0]["domains"]]
        ys = [float(m.group(2)) for m in doms]
        assert ys[0] == ys[2] == ys[4] and ys[1] == ys[3] == ys[5] and ys[1] > ys[0] + 3     # two levels
        assert 'data-marker="arrow"' in r["svg"] and "sc-site-reach" in r["svg"]
        two = re.search(r'<text[^>]*id="lbl-[^"]*lesion[^"]*"[^>]*>.*?</text>', r["svg"], re.DOTALL).group(0)
        assert two.count("<tspan") == 2
        assert "zoom-" in r["svg"]
        fold = re.search(r'<g id="fold".*?</g>\s*</g>', r["svg"], re.DOTALL).group(0)
        other = dict(spec, tracks=[spec["tracks"][0], dict(spec["tracks"][1], pose={"stems": 2, "lead": False})])
        fold2 = re.search(r'<g id="fold".*?</g>\s*</g>', render(other, style)["svg"], re.DOTALL).group(0)
        assert fold != fold2                                                  # the pose reaches the drawing
        assert "#e76363" in fold.lower() and "#3fc8d8" in fold.lower() and "#3fc8d8" not in fold2.lower()


def test_a_cycle_in_one_column_wraps_its_arc_labels_and_keeps_the_middle_clear():
    spec = {"kind": "concept", "arrangement": "cycle", "center": "Reporter-mediated cut and paste cycling",
            "stages": [{"id": f"s{i}", "title": t, "glyph": g, "caption": ""} for i, (t, g) in enumerate(
                [("Element at rest", "te_duplex"), ("", "te_fork"), ("Donor joint", "te_excised"),
                 ("Acceptor joint", "te_excised"), ("", "te_fork")])],
            "links": [{"from": f"s{i}", "to": f"s{(i + 1) % 5}", "label": lab} for i, lab in enumerate(
                ["DNA replication", "Excision", "Target search", "Integration", "DNA replication"])]}
    for scale in (1.0, 1.25):
        r = render(dict(spec, size={"preset": "single", "scale": scale}), "nature")
        assert not r["problems"] and _overlap(r) == "ok", scale
        assert r["h_mm"] <= r["w_mm"] * 1.12, (scale, r["h_mm"])              # a round, not a lanky ring
        first = re.search(r'<text[^>]*id="lbl-[^"]*"[^>]*>(?:(?!</text>).)*DNA.*?</text>', r["svg"], re.DOTALL).group(0)
        assert first.count("<tspan") == (2 if scale > 1.2 else 0)             # large type: "DNA" over "replication"
        under = re.search(r'<text[^>]*>Target search</text>', r["svg"])
        assert under                                                          # one line under the ring
        fork = r["boxes"]["s1"]
        assert fork["w"] >= .2 * r["w_mm"] / 25.4 * 72 / scale                # the drawings keep a fifth of the width


# ---------------------------------------------------------------- round 6: maps drawn as the journals set them
def _r6_protein():
    return {"kind": "sequence", "letter": "A", "size": {"w_mm": 92}, "tracks": [{
        "type": "protein", "id": "pol", "label": "", "length": 900, "termini": "stub", "numbers": "both",
        "outline": "tone", "name_color": "halo", "site_size": 0.85,
        "domains": [{"start": 4, "end": 250, "label": "Cap", "color": "#E9E023", "w": 30},
                    {"start": 251, "end": 365, "label": "Bridge", "color": "#E2A332", "w": 30},
                    {"start": 366, "end": 900, "label": "Core", "color": "#4550A9", "w": 60}],
        "regions": [{"start": 366, "end": 900, "label": "Core fold", "line": "dotted", "drop": True, "size": 1.3}],
        "sites": [{"at": 420, "label": "A", "shape": "box", "color": "#C5AD91", "w": 0.4, "h": 0.5},
                  {"at": 640, "label": "B", "shape": "box", "color": "#BF2B2B", "w": 0.3, "h": 0.5}]}]}


def test_motif_boxes_take_a_size_and_straddle_the_edge_and_a_bar_can_be_divided_by_given_widths():
    spec = _r6_protein()
    for style in ("science", "nature", "cell"):
        for scale in (0.8, 1.0, 1.3, 1.6):
            r = render(dict(spec, size={"w_mm": 92, "scale": scale}), style)
            assert not r["problems"] and _overlap(r) == "ok", (style, scale)
        r = render(spec, style)
        assert render(r["spec"], style)["spec"] == r["spec"]
        t = r["spec"]["tracks"][0]
        assert t["termini"] == "stub" and t["name_color"] == "halo" and t["outline"] == "tone"
        assert t["sites"][0]["w"] == 0.4 and t["sites"][0]["h"] == 0.5 and t["regions"][0]["size"] == 1.3
        bx = r["boxes"]
        cap, bridge, core = bx["pol-cap"], bx["pol-bridge"], bx["pol-core"]
        assert abs(cap["w"] - bridge["w"]) < 2 and abs(core["w"] - 2 * cap["w"]) < 4      # by "w", not by residues
        box = re.search(r'<rect class="sc-site-box" x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"',
                        r["svg"])
        x, y, w, h = (float(v) for v in box.groups())
        assert w < h and abs(h - 0.5 * cap["h"]) < 0.6                       # narrower than tall, half a bar
        assert y < cap["y"] < y + h                                          # it straddles the bar's top edge
        assert "sc-termini" in r["svg"] and 'stroke="#FFFFFF"' in r["svg"]    # the stubs; names with a glow


def test_a_genome_names_its_small_genes_over_them_and_a_second_row_stands_under_a_zoomed_fusion():
    spec = {"kind": "sequence", "same_scale": True, "size": {"w_mm": 110}, "tracks": [
        {"type": "genome", "id": "g", "label": "", "length": 30000, "tail": "AAAAA", "height": 0.7,
         "ruler": {"step": 5000, "side": "above"},
         "domains": [{"start": 300, "end": 21000, "label": "Replicase", "color": "#D9D9D9"},
                     {"start": 21000, "end": 25000, "label": "Coat", "color": "#1A1A1A", "h": 0.9, "dy": 0.15}]
         + [{"start": 25200 + 600 * i, "end": 25600 + 600 * i, "label": n, "color": "#D9D9D9",
             "label_side": "above"} for i, n in enumerate(["3a", "E", "M", "6", "7a", "7b", "8"])]},
        {"type": "genome", "id": "frags", "label": "", "length": 30600, "ruler": False, "stagger": True,
         "site_labels": "straight", "site_size": 1.3,
         "domains": [{"start": 5000 * i, "end": 5000 * i + 5300, "label": str(i + 1), "color": "#D9D9D9"}
                     for i in range(6)],
         "sites": [{"at": 28000, "label": "N", "side": "below", "marker": "none", "key": True},
                   {"at": 30300, "label": "Self-cleaving\nribozyme", "side": "below", "marker": "tick"}]},
        {"type": "fusion", "id": "rep1", "label": "", "zoom_of": {"track": "frags", "start": 15000, "end": 20300},
         "parts": [{"label": "NeoR", "color": "#C098C8", "w": 3.5},
                   {"label": "T2A", "kind": "site", "color": "#3F4FA8", "w": 0.35, "label_side": "above"},
                   {"label": "Reporter", "kind": "fp", "color": "#8DB600", "w": 3.5}]},
        {"type": "fusion", "id": "rep2", "label": "", "under": "rep1",
         "parts": [{"label": "NeoR", "color": "#C098C8", "w": 3.5},
                   {"label": "Luciferase", "kind": "fp", "color": "#FFE600", "w": 3.9}]}]}
    for style in ("science", "nature", "cell"):
        for preset in ("single", "double"):
            for scale in (0.8, 1.0, 1.3, 1.6):
                r = render(dict(spec, size={"preset": preset, "scale": scale}), style)
                assert not r["problems"], (style, preset, scale, r["problems"])
        r = render(spec, style)
        assert _overlap(r) == "ok", style
        assert render(r["spec"], style)["spec"] == r["spec"]
        tr = r["spec"]["tracks"]
        assert tr[0]["tail"] == "AAAAA" and tr[0]["domains"][1]["dy"] == 0.15 and tr[3]["under"] == "rep1"
        assert tr[2]["parts"][1]["w"] == 0.35 and tr[2]["parts"][1]["label_side"] == "above"
        bx = r["boxes"]
        assert "sc-tail" in r["svg"]
        a, b = bx["rep1-neor"], bx["rep2-neor"]
        assert abs(a["x"] - b["x"]) < 0.5 and 0 < b["y"] - (a["y"] + a["h"]) < a["h"]      # close under, same edge
        src = bx["frags-4"]
        mid = (bx["rep1-neor"]["x"] + bx["rep1-reporter"]["x"] + bx["rep1-reporter"]["w"]) / 2
        assert abs(mid - (src["x"] + src["w"] / 2)) < src["w"]               # the zoom stands under its region
        assert bx["rep1-t2a"]["w"] < a["h"]                                  # a sliver, its name outside
        assert bx["g-coat"]["y"] > bx["g-replicase"]["y"]                     # the shifted gene sits lower
        n_ = bx["frags-n"]
        assert n_["y"] + n_["h"] < bx["frags-self-cleaving-ribozyme"]["y"] + bx["frags-self-cleaving-ribozyme"]["h"]


def test_a_locus_keeps_its_proportions_and_a_drawing_stands_beside_its_region():
    spec = {"kind": "sequence", "size": {"preset": "double"}, "tracks": [
        {"type": "construct", "id": "locus", "label": "Reporter locus", "parts": [
            {"type": "promoter"}, {"type": "cds", "id": "long", "label": "polA", "length": 4.5},
            {"type": "cds", "id": "short", "label": "gfp"}, {"type": "promoter", "id": "p2"},
            {"type": "crispr_array", "id": "arr", "repeats": 3, "repeat_label": "DR", "spacers": False,
             "length": 1.8}]},
        {"type": "drawing", "id": "fold", "glyph": "rna_fold", "label": "guide RNA", "place": "right",
         "zoom_of": {"track": "locus", "from": "long", "to": "arr"}},
        {"type": "protein", "id": "prot", "label": "PolA", "length": 1368, "numbers": "ends", "thousands": ",",
         "domains": [{"start": 1, "end": 700, "label": "N lobe"}, {"start": 701, "end": 1368, "label": "C lobe"}]}]}
    for style in ("nature", "science", "cell"):
        for scale in (0.8, 1.0, 1.3, 1.6):
            r = render(dict(spec, size={"preset": "double", "scale": scale}), style)
            assert not r["problems"] and _overlap(r) == "ok", (style, scale)
        r = render(spec, style)
        assert render(r["spec"], style)["spec"] == r["spec"]
        tr = r["spec"]["tracks"]
        assert tr[0]["parts"][1]["rel"] == 4.5 and tr[1]["place"] == "right" and tr[2]["number_ends"] is True
        bx = r["boxes"]
        assert bx["long"]["w"] > 3.5 * bx["short"]["w"]                      # about as much longer as asked
        nums = re.findall(r'class="sc-label sc-num"[^>]*>([^<]+)<', r["svg"])
        assert nums == ["1", "1,368"]
        zoom = bx["zoom-fold"]
        assert abs(zoom["x"] + zoom["w"] - (bx["arr"]["x"] + bx["arr"]["w"])) < 12      # set to the right-hand end
    line = re.search(r'class="sc-array-line" d="M([\d.]+),[\d.]+ L([\d.]+),', render(spec, "nature")["svg"])
    dna = re.search(r'class="sc-dna" d="[^"]* L([\d.]+),[\d.]+"', render(spec, "nature")["svg"])
    assert abs(float(line.group(2)) - float(dna.group(1))) < 0.5             # the heavy line runs to the track's end


def test_three_lines_of_straight_site_labels():
    spec = {"kind": "sequence", "size": {"preset": "single"}, "tracks": [{
        "type": "protein", "id": "p", "label": "", "length": 300, "numbers": False, "site_labels": "straight",
        "domains": [{"start": 1, "end": 300, "label": "Kinase"}],
        "sites": [{"at": 80, "label": "T80A / S81A / Y82F", "marker": "tick", "id": "a"},
                  {"at": 124, "label": "S124A", "marker": "tick", "id": "b"},
                  {"at": 142, "label": "K142R / K143R / K144R", "marker": "tick", "id": "c"}]}]}
    for style in ("cell", "nature", "science"):
        r = render(spec, style)
        assert not r["problems"] and _overlap(r) == "ok", style
        assert r["spec"]["tracks"][0]["site_labels"] == "straight"
        assert render(r["spec"], style)["spec"] == r["spec"]
        ha, hb, hc = (r["boxes"][i]["h"] for i in "abc")
        assert ha + 6 < hb < hc - 6                                          # three lines, each over its own site
        fan = dict(spec, tracks=[{k_: v for k_, v in spec["tracks"][0].items() if k_ != "site_labels"}])
        assert len({round(render(fan, style)["boxes"][i]["h"]) for i in "abc"}) < 3       # the fan keeps to two


def test_a_ring_sets_stage_names_inside_in_grey_and_its_arcs_heavier():
    spec = {"kind": "concept", "arrangement": "cycle", "center": "Reporter-mediated cut and paste cycling",
            "center_width": 0.5, "label_size": 1.1,
            "stages": [{"id": f"s{i}", "title": t, "glyph": g, "caption": "", "label_color": "grey",
                        **({"label_side": "inside"} if "joint" in t else {})} for i, (t, g) in enumerate(
                [("Mobile element at rest", "te_duplex"), ("", "te_fork"), ("Donor joint", "te_excised"),
                 ("Acceptor joint", "te_excised"), ("", "te_fork")])],
            "links": [{"from": f"s{i}", "to": f"s{(i + 1) % 5}", "label": lab} for i, lab in enumerate(
                ["DNA replication", "Excision", "Target search", "Integration", "DNA replication"])]}
    for style in ("nature", "science", "cell"):
        for preset in ("single", "double"):
            for scale in (0.8, 1.0, 1.3, 1.6):
                r = render(dict(spec, size={"preset": preset, "scale": scale}), style)
                assert not r["problems"], (style, preset, scale, r["problems"])
        r = render(dict(spec, size={"preset": "single", "scale": 1.25}), style)
        assert render(r["spec"], style)["spec"] == r["spec"]
        st3 = r["spec"]["stages"][3]
        assert st3["label_side"] == "inside" and st3["label_color"] == "grey" and r["spec"]["label_size"] == 1.1
        name = re.search(r'<text[^>]*id="lbl-s3"[^>]*>', r["svg"]).group(0)
        y = float(re.search(r' y="([\d.]+)"', name).group(1))
        b = r["boxes"]["s3"]
        assert b["y"] < y < b["y"] + b["h"]                                  # the name stands on the drawing
    r = render(dict(spec, size={"preset": "single", "scale": 1.25}), "nature")
    assert r["svg"].count("sc-arrowhead") == 5                               # solid heads drawn with the arcs
    top = re.search(r'<text[^>]*id="lbl-s0"[^>]*>.*?</text>', r["svg"], re.DOTALL).group(0)
    assert "<tspan" not in top and "#6B6B6B" in top                          # one grey line under the long drawing


def test_a_name_inside_a_drawing_stands_in_clear_ground_or_under_it():
    from benchanalyst.schematics.layouts.concept import _clear_spot
    two = '<path d="M0,0 L100,0 M0,20 L100,20"/>'
    x, y = _clear_spot(two, 0, 0, 100, 20.5, 40, 8)
    assert 20 <= x <= 80 and 7 <= y <= 13                                    # midway between the two lines
    assert _clear_spot(two.replace('"/>', ' M0,10 L100,10"/>'), 0, 0, 100, 20.5, 40, 12) is None  # a line through
    assert _clear_spot('<path d="M0,20 L100,20"/>', 0, 0, 100, 20.5, 40, 8) is None    # open above: not inside
    assert _clear_spot('<g transform="rotate(30)"><path d="M0,0 L9,9"/></g>', 0, 0, 100, 20, 40, 8) is None

    def ring(names):
        return {"kind": "concept", "arrangement": "cycle", "size": {"preset": "single", "scale": 1.25},
                "stages": [{"id": f"s{i}", "title": t, "glyph": g, "caption": "", "label_color": "grey",
                            "pose": {"lower_copy": True, "primers": True, **({"cuts": True} if i == 3 else {})},
                            **({"label_side": "inside"} if i in (2, 3) else {})} for i, (t, g) in enumerate(
                    [("Element at rest", "te_duplex"), ("", "te_fork"), (names[0], "te_excised"),
                     (names[1], "te_excised"), ("", "te_fork")])],
                "links": [{"from": f"s{i}", "to": f"s{(i + 1) % 5}", "label": "Step"} for i in range(5)]}

    def foot(r, sid):                    # how far over the foot of its stage a name's line stands
        name = re.search(rf'<text[^>]*id="lbl-{sid}"[^>]*>', r["svg"]).group(0)
        y = float(re.search(r' y="([\d.]+)"', name).group(1))
        return r["boxes"][sid]["y"] + r["boxes"][sid]["h"] - y
    for style in ("nature", "science"):
        r = render(ring(("Joint", "Joint")), style)
        assert not r["problems"] and render(r["spec"], style)["spec"] == r["spec"]
        assert foot(r, "s2") > 4 and foot(r, "s3") > 4                       # both between the strands
        r = render(ring(("Joint", "A joint with a name far too long")), style)
        assert not r["problems"]
        assert foot(r, "s2") < 4                                             # one cannot: both under, alike


def test_a_long_gene_stays_as_long_as_asked_and_names_are_kept_inside():
    spec = {"kind": "sequence", "size": {"w_mm": 136, "scale": 1.15}, "tracks": [
        {"type": "construct", "id": "locus", "label": "Reporter locus", "height": 0.75, "parts": [
            {"type": "promoter"}, {"type": "cds", "id": "long", "label": "polA", "length": 5},
            {"type": "cds", "id": "g1", "label": "gfp1"}, {"type": "cds", "id": "g2", "label": "gfp2"},
            {"type": "cds", "id": "g3", "label": "gfp3"}, {"type": "promoter", "id": "p2"},
            {"type": "crispr_array", "id": "arr", "repeats": 3, "repeat_label": "DR", "spacers": False}]},
        {"type": "construct", "id": "other", "label": "Second locus", "row": 1, "parts": [
            {"type": "cds", "id": "o1", "label": "lacZ"}]},
        {"type": "protein", "id": "prot", "label": "PolA", "length": 353, "names_inside": True, "height": 0.75,
         "domains": [{"start": 1, "end": 113, "label": "N lobe"}, {"start": 113, "end": 130, "label": "LNK"},
                     {"start": 130, "end": 353, "label": "C lobe"}]}]}
    for style in ("nature", "science"):
        for scale in (0.8, 1.0, 1.3, 1.6):
            r = render(dict(spec, size={"preset": "double", "scale": scale}), style)
            assert not r["problems"] and _overlap(r) == "ok", (style, scale)
        r = render(spec, style)
        assert not r["problems"] and _overlap(r) == "ok" and render(r["spec"], style)["spec"] == r["spec"]
        tr = r["spec"]["tracks"]
        assert tr[0]["height"] == 0.75 and tr[2]["names_inside"] is True
        bx = r["boxes"]
        assert 4.5 < bx["long"]["w"] / bx["g1"]["w"] < 5.5                   # five times, as asked
        for sid in ("g1", "g2", "g3"):                                       # the short genes' names, smaller, in them
            name = re.search(rf'<text[^>]*id="lbl-{sid}"[^>]*>', r["svg"]).group(0)
            x, y = (float(re.search(rf' {a}="([\d.]+)"', name).group(1)) for a in "xy")
            assert bx[sid]["x"] < x < bx[sid]["x"] + bx[sid]["w"] and bx[sid]["y"] < y < bx[sid]["y"] + bx[sid]["h"]
