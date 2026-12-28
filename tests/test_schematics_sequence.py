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
    assert 'fill="#D55E00"' in re.search(r'id="axin2-b".*?</g>', r["svg"], re.DOTALL).group(0)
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
