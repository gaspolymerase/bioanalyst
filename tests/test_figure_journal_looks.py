"""Chart looks and palettes from the chart study of Cell, Nature and Science figures, and the palettes that share a
schematic theme's colours."""

from benchanalyst import figedits as E
from benchanalyst import figstyle as FS
from benchanalyst import palettes as PL
from benchanalyst.schematics import themes as TH


def test_journal_and_theme_palettes_are_listed_and_colour_blind_safe():
    keys = [k for k in FS.CATEGORICAL if k.startswith(("j_", "theme_"))]
    assert {"j_grey_red", "j_black_magenta", "j_grey_green", "j_blue_red"} <= set(keys)
    assert {"theme_" + k for k in TH.THEMES} <= set(keys)
    info = {p["key"]: p for p in FS.palette_info()}
    for k in keys:
        assert info[k]["cvd_safe"], (k, info[k]["labels"])
        assert PL.check(FS.PALETTES[k]["colors"], pairs="all")["cvd"]["state"] != "fail", k
        assert FS.PALETTES[k]["group"] in {g for g, _ in FS.PALETTE_GROUPS}


def test_theme_palette_is_the_schematic_theme():
    for k in TH.THEMES:
        p = FS.PALETTES["theme_" + k]
        assert p["colors"] == TH.chart_colors(k) and p["theme"] == k
        assert len(p["fills"]) == len(p["colors"])
        roles = FS.palette_roles("theme_" + k)
        assert roles[1]["fill"] == p["fills"][1] and roles[1]["color"] == p["colors"][1]
    # the control is a grey (low chroma), the subject a colour
    c = TH.chart_colors("coral")
    assert PL.oklch(c[0])[1] < 0.04 < PL.oklch(c[1])[1]


def test_journal_looks_apply_and_say_where_they_come_from():
    looks = [s for s in FS.BUILTIN_STYLES if s.get("provenance") == FS.JOURNAL_PROVENANCE]
    assert [s["slug"] for s in looks] == ["builtin-journal-dots-grey-red", "builtin-journal-bars-solid",
                                          "builtin-journal-box-white"]
    listed = {s["slug"]: s for s in FS.builtin_styles()}
    for s in looks:
        assert listed[s["slug"]]["provenance"] == FS.JOURNAL_PROVENANCE
        ed, notes = FS.apply_style(s, {}, "nature", [])
        assert ed["palette"] == s["palette"] and ed["show_as"] == {"*": s["show_as"]}
        det = ed["details"]["*"]
        assert FS.clean_details(det) == det or all(FS.clean_details(det)[k] == v for k, v in det.items())
        assert any(FS.JOURNAL_PROVENANCE in n for n in notes)
        assert E.validate(ed)[0]["palette"] == s["palette"]
    dots = FS.builtin_style("builtin-journal-dots-grey-red")["details"]
    assert dots["p_format"] == "p" and dots["bracket_ends"] == "none"           # exact P over plain brackets
    bars = FS.builtin_style("builtin-journal-bars-solid")["details"]
    assert bars["bar_alpha"] == 1.0 and bars["p_format"] == "stars" and bars["bracket_ends"] == "down"
