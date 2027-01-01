"""The element pool is drawn in one language (docs/SCHEMATICS.md, "The element pool"); poolcheck counts where it is
not. The counts may only fall: lower a ceiling here when the pool gets better, never raise one."""

import re

from benchanalyst.schematics import glyphs as G
from benchanalyst.schematics import poolcheck as P
from benchanalyst.schematics.svg import Doc

CEILING = {"no_parts": 77, "bare": 73, "hairline": 10, "loud": 3, "black_line": 3, "busy": 2,
           "own_gradient": 0, "gloss": 0}


def test_the_pool_only_gets_better():
    report = P.audit()
    count = P.summary(report)
    errors = {n: v for n, v in report.items() if any(i.startswith("error") for i in v)}
    assert not errors, errors
    for issue, n in count.items():
        assert issue in CEILING, (issue, n)
        assert n <= CEILING[issue], (issue, n, sorted(k for k, v in report.items() if issue in v))


def test_no_style_draws_gloss_and_the_volume_styles_draw_two_flat_tones():
    for style in ("cell", "soft3d", "dark"):
        d = Doc(style, 200, 200)
        svg = G.draw(d, "cell", 100, 100, 80, 80) + "".join(d.defs.values())
        assert "url(#cel-" in svg and "radialGradient" not in svg, style
        stops = re.findall(r'offset="([\d.]+)" stop-color="(#[0-9A-F]{6})"', svg)
        assert len({c for _, c in stops}) == 2 * len(re.findall(r"<linearGradient", svg)), style   # two tones each
    d = Doc("nature", 200, 200)
    assert "url(#" not in G.draw(d, "cell", 100, 100, 80, 80)


def test_a_part_takes_its_own_colour_and_the_detail_follows_the_size():
    assert "nucleus" in G.parts("cell")
    d = Doc("flat", 200, 200)
    plain = G.draw(d, "cell", 100, 100, 80, 80)
    d = Doc("flat", 200, 200)
    tinted = G.draw(d, "cell", 100, 100, 80, 80, params={"colors": {"nucleus": "#336699"}})
    assert plain != tinted and "#336699" in tinted
    # a catalogue entry carries the parts
    entry = next(e for e in G.catalog() if e["name"] == "cell")
    assert "nucleus" in entry["parts"]

    class _P:
        def __init__(self, w, h, pose):
            self.w, self.h, self.p = w, h, pose
    rich = G.Pen.rich.fget
    assert rich(_P(80, 80, {})) and not rich(_P(24, 24, {}))
    assert rich(_P(24, 24, {"detail": "rich"})) and not rich(_P(80, 80, {"detail": "simple"}))
