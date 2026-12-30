"""Colour themes: a palette from four hues and lightness tiers, usable with any style."""

from benchanalyst.schematics import styles as S
from benchanalyst.schematics import themes as TH
from benchanalyst.schematics.render import render
from benchanalyst.schematics.spec import guide, normalize

MODEL = {"kind": "model", "layout": "cell",
         "compartments": [{"type": "extracellular"}, {"type": "membrane"}, {"type": "cytoplasm"}, {"type": "nucleus"}],
         "entities": [{"id": "L", "label": "Ligand", "glyph": "ligand", "in": "extracellular"},
                      {"id": "R", "label": "Receptor", "glyph": "receptor", "in": "membrane"},
                      {"id": "K", "label": "Kinase", "glyph": "kinase", "in": "cytoplasm"},
                      {"id": "G", "label": "Target", "glyph": "gene", "in": "nucleus"}],
         "relations": [{"from": "L", "to": "R", "type": "binds"}, {"from": "R", "to": "K"},
                       {"from": "K", "to": "G", "type": "translocates"}]}


def test_every_theme_fills_every_role():
    for key in TH.THEMES:
        pal = TH.palette(key)
        missing = [r for r in S.ROLES if r not in pal]
        assert not missing, (key, missing)
        assert all(S._is_hex(c) for c in pal.values()), key
        for r in ("subject", "reference", "control", "third"):
            assert r in pal


def test_tiers_order_lightness():
    # grounds lighter than cells, cells lighter than molecules, ink darkest
    for key in TH.THEMES:
        p = TH.palette(key)
        L = {r: S.to_oklch(p[r])[0] for r in ("tissue", "cell", "protein", "gene")}
        assert L["tissue"] > L["cell"] > L["protein"] > L["gene"], (key, L)


def test_dark_ground_flips_tiers():
    p = TH.palette("coral", dark=True)
    assert S.to_oklch(p["cell"])[0] < S.to_oklch(p["protein"])[0]
    assert S.to_oklch(p["activate"])[0] > 0.8


def test_hue_jobs_follow_the_theme():
    p = TH.palette("sage")
    assert abs(S.to_oklch(p["reference"])[2] - 145) < 12
    assert abs(S.to_oklch(p["subject"])[2] - 32) < 12


def test_role_overrides_and_per_hue_vividness():
    mist = TH.palette("mist")
    # the tissue of the quiet theme is its blue-grey, not the warm subject's pale
    assert abs(S.to_oklch(mist["tissue"])[2] - 262) < 15
    # its one accent keeps full colour while the rest runs at half
    assert S.to_oklch(mist["subject"])[1] > 1.5 * S.to_oklch(mist["protein"])[1]


def test_style_dict_takes_theme_and_palette_wins():
    st = S.get({"base": "flat", "theme": "violet", "palette": {"kinase": "#123456"}})
    assert st.palette["kinase"] == "#123456"
    assert st.palette["subject"] == TH.palette("violet")["subject"]
    assert st.fill == "flat" and st.outline == "tone"      # a theme recolours; the drawing stays the style's
    plain = S.get("flat")
    assert plain.palette["subject"] != st.palette["subject"]


def test_spec_theme_field_normalised_and_rendered():
    clean, notes = normalize({**MODEL, "theme": "Teal"})
    assert clean["theme"] == "teal"
    bad, notes = normalize({**MODEL, "theme": "rainbow"})
    assert "theme" not in bad and any("theme" in n for n in notes)
    a = render({**MODEL, "style": "flat"})
    b = render({**MODEL, "style": "flat", "theme": "teal"})
    assert a["svg"] != b["svg"]
    used = {c.lower() for c in TH.palette("teal").values()} - {c.lower() for c in S.get("flat").palette.values()}
    assert sum(c in b["svg"].lower() for c in used) >= 3      # the theme's own colours are drawn
    assert b["style"] == "flat"


def test_theme_with_each_builtin_style():
    for key in S.STYLES:
        r = render({**MODEL, "style": key, "theme": "sun"})
        assert r["svg"].startswith("<svg") or "<svg" in r["svg"][:200], key
        assert not r["problems"], (key, r["problems"])


def test_public_lists_themes_and_guide_names_them():
    pub = TH.public()
    assert [t["key"] for t in pub] == list(TH.THEMES)
    assert all(len(t["swatch"]) == 6 and t["palette"] for t in pub)
    g = guide("model")
    assert '"theme"' in g and "sage" in g
