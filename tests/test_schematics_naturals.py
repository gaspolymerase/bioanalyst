"""The natural colour table (naturals.py): soft families at fixed tiers, snapped to by Pen.nat, named in specs."""

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import naturals as N
from benchanalyst.schematics import styles as S
from benchanalyst.schematics.svg import Doc


def test_the_table_is_soft_and_named_by_family_and_tier():
    t = N.table()
    assert {"flesh", "flesh light", "blood deep", "leaf pale", "fur dark", "glass pale"} <= set(t)
    for name, c in t.items():
        L, C, h = S.to_oklch(c)
        assert C <= S.SOFT_C + 0.001 and S.purity(c) <= S.SOFT_SHARE + 0.02, (name, c)   # (hex rounding)
    # a bare family means its mid tier, or the deep one for blood, a vein, a leaf and melanin
    assert N.lookup("flesh") == t["flesh"] and N.lookup("blood") == t["blood deep"]
    assert N.lookup("Blood-Mid") == t["blood"] and N.lookup("fur_dark") == t["fur dark"] and N.lookup("nope") is None


def test_near_duplicates_become_one_colour_and_an_accent_far_from_all_stays():
    pinks = ("#E9A79B", "#EFA9A2", "#E8A69A", "#EDB3A8")
    assert len({N.snap(c) for c in pinks}) == 1
    assert N.snap("#2B6CB0") == "#2B6CB0"          # far from every entry: left as it is


def test_an_element_draws_its_naturals_from_the_table_and_a_spec_names_one():
    d = Doc(S.get("flat"), 200, 200)
    svg = G.draw(d, "heart", 100, 100, 90, 60)
    t = set(N.table().values())
    assert any(c in svg for c in t)
    st = S.get("nature")
    assert S.resolve_color("flesh light", st) == N.table()["flesh light"]
    # the classic theme keeps an element's own colours as written
    d = Doc(S.get({"base": "nature", "theme": "classic"}), 200, 200)
    assert not any(c in G.draw(d, "fly", 100, 100, 90, 60) for c in t - {"#FFFFFF"})
