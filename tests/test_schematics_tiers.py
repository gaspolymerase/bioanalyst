"""Clip-art stays drawable but is not offered; variants know their parent."""
from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import spec
from benchanalyst.schematics import tiers as T
from benchanalyst.schematics.svg import Doc
from benchanalyst.schematics import styles as S


def test_every_listed_name_is_an_element():
    assert all(n in G.GLYPHS for n in T.EXTRA)
    assert all(k in G.GLYPHS and v in G.GLYPHS for k, v in T.VARIANT.items())


def test_extras_are_out_of_the_guide_but_still_draw():
    guide = spec.guide("abstract")
    for n in ("skyline", "stop_sign", "bluetooth_chip"):
        assert f" {n}," not in guide and f" {n}\n" not in guide
        assert "<" in G.draw(Doc(S.get("flat"), 100, 100), n, 50, 50)
    assert " mouse," in guide or " mouse\n" in guide


def test_the_catalog_says_the_tier_and_the_parent():
    cat = {g["name"]: g for g in G.catalog()}
    assert cat["skyline"]["tier"] == "extra" and cat["mouse"]["tier"] == "core"
    assert cat["mouse_liver"]["tier"] == "variant" and cat["mouse_liver"]["parent"] == "mouse"
