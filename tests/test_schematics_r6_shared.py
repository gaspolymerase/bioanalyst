"""What every kind shares: a pose may carry small records, and a call-out finds a part the pose adds."""
from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import spec as P
from benchanalyst.schematics import styles as S
from benchanalyst.schematics.render import render


def test_a_pose_carries_a_list_of_records_and_a_call_out_finds_a_posed_part():
    pose = {"receptors": [{"name": "KIT", "color": "#3A8FD0", "angle": -40, "shape": "y"},
                          {"name": "CXCR4", "color": "#C0392B", "angle": 200, "shape": "coil"}]}
    kept = P._pose({"pose": pose})
    assert kept == pose                                         # nothing dropped, nothing renamed
    assert G.part_at("round_cell", "KIT") is None               # the plain cell has no such part
    at = G.part_at("round_cell", "KIT", kept)
    assert at and 0 <= at[0] <= 1 and 0 <= at[1] <= 1
    notes = []
    calls = P._callouts({"KIT": "KIT"}, "round_cell", notes, "items[0]", kept)
    assert not notes and calls[0]["label"] == "KIT" and calls[0]["at"] == [round(at[0], 3), round(at[1], 3)]
    assert P._callouts({"KIT": "KIT"}, "round_cell", notes, "items[0]") == [] and notes   # without the pose: said
    x = {"kind": "abstract", "arrangement": "flow", "panels": [{"items": [
        {"glyph": "round_cell", "label": "Stem cell", "size": 2, "pose": pose}]}]}
    r = render(x, "cell")
    assert not r["problems"] and render(r["spec"], "cell")["spec"] == r["spec"]
    assert r["svg"] != render({**x, "panels": [{"items": [{"glyph": "round_cell", "label": "Stem cell",
                                                          "size": 2}]}]}, "cell")["svg"]


def test_the_wide_fork_holds_its_strands_further_apart_and_a_ring_sets_a_name_between_them():
    from benchanalyst.schematics import glyphs as G, render

    assert G.find("te_fork_wide").h > G.find("te_fork").h
    assert G.find("te_excised_wide").h > G.find("te_excised").h
    for name in ("te_fork_wide", "te_excised_wide"):
        assert G.part_at(name, "site")

    def ring(glyph):
        return {"kind": "concept", "arrangement": "cycle", "style": "nature",
                "size": {"preset": "single", "scale": 1.25},
                "stages": [{"id": "a", "title": "Reporter locus", "glyph": "te_duplex"},
                           {"id": "b", "title": "Acceptor joint", "glyph": glyph, "label_side": "inside",
                            "pose": {"site": "TTGAT", "primers": True}},
                           {"id": "c", "title": "", "glyph": "te_fork", "pose": {"primers": True}}],
                "links": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}, {"from": "c", "to": "a"}]}
    out = render(ring("te_excised_wide"))
    assert not out["problems"]
    assert render(out["spec"])["spec"] == out["spec"]
    tall = render(ring("te_excised"))
    assert not tall["problems"]


def test_a_soft_virion_can_be_an_open_ring_and_a_micrograph_a_speckled_field():
    from benchanalyst.schematics import render

    def fig(pose):
        return {"kind": "abstract", "style": "science", "panel_style": "none",
                "panels": [{"title": "Particle", "items": [{"glyph": "coronavirus", "label": "", "pose": pose}]}]}
    ball = render(fig({"shaded": True, "detail": True}))["svg"]
    ring = render(fig({"shaded": True, "detail": True, "open": True}))["svg"]
    pale = f'fill="{_pale_ball("science")}"'                  # the ball's one pale tone (was a gradient)
    assert pale in ball and pale not in ring

    def tiles(style):
        return {"kind": "experiment", "style": "science",
                "steps": [{"label": "Infect cells", "glyph": "none"},
                          {"label": "Stain and image", "glyph": "micrograph_pair",
                           "pose": {"style": style, "top": ["#D2232A"], "bottom": ["#5DBB46", "#D2232A"],
                                    "labels": ["mock", "virus"], "labels_side": "left"}}]}
    lawn, field = render(tiles("confluent")), render(tiles("speckled"))
    assert not field["problems"]
    assert field["svg"].count("<circle") > 2 * lawn["svg"].count("<circle")
    assert render(field["spec"])["spec"] == field["spec"]


def _pale_ball(style):
    """The flat pale fill of a soft virion's ball (it was a radial gradient, g-virion-; the pool draws no
    gradients of its own, so the ball is one pale tone, or the style's cel band)."""
    st = S.get(style)
    return S.mix(S.mix(st.ink, st.bg, .62), st.bg, .9)
