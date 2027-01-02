"""The interface's design rules, read from the stylesheets so they don't drift (BioManager's tests/test_design.py does
the same for its own): text sizes come from the type scale and corners from the radius tokens; colours are tokens,
defined once in tokens.css, and the dark theme redefines every colour that changes with the theme; index.html loads
every stylesheet, in one order, and no script adds one behind its back."""
from __future__ import annotations

import re
from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "desktop" / "ui"
TOKENS = UI / "tokens.css"

# The stylesheets, in the order index.html loads them: later ones may override earlier ones, so the order is part of
# the design. tokens first; the shell (sidebar, pages, buttons, fields); the shared components; then one per screen.
STYLESHEETS = ["tokens.css", "shell.css", "components.css", "stages.css", "start.css", "results.css", "settings.css",
               "bench.css", "figures.css", "ask.css", "experiment.css", "home.css"]

# The type scale (tokens.css --fs-*), BioManager's: 10 for dense grids, 11-17 for the interface, 22 and 28 for
# titles, 16 for long reading text, 32 and 40 for display numbers.
SCALE = {10, 11, 12, 13, 15, 16, 17, 22, 28, 32, 40}

# Data drawings size their own labels: an SVG's text is in the drawing's units, and a plate map's or a thumbnail's
# labels are as small as the wells they name. A rule may set a px font size only if every selector in it is one of
# these (matched at the start of the selector or of a part after a space).
DATA_TEXT = (
    ".plate .well",     # the Labels stage's plate grid (platemap.js)
    ".xp-pgrid",        # the experiment page's plate grid
    ".rd-mini", ".rd-plate",            # raw data: a table's preview, the plate map (rawdata.js)
    ".rc-plot", ".rc-heat",             # review cards' dose-response plot and heat map (review_cards.js)
    ".gc-lane-n", ".gc-lane-l", ".gc-size", ".gc-lsize", ".gc-call",    # the gel drawing's labels (gel_card.js)
    ".om-pca",          # the omics card's PCA plot (omics_cards.js)
    ".fm-lsvg",         # the figure layout picker's drawings (figlayouts.js)
    ".wf-thumb", ".wfe-thumb",          # workflow thumbnails (workflows.js)
)

# Data drawings keep their literal colours: the chart-type icons (figures.css .fi-thumb, .fl-thumb) and the gel
# card's lane palette (gel_card.js) are drawings in fixed colours on white paper, and the raw-data plate map
# (.rd-plate) draws its wells in the colours of the plate reader's own software. Everything else uses tokens.css.
DATA_COLOURS = (".fi-thumb", ".fl-thumb", ".gc-gel", ".gc-lane", ".gc-band", ".gc-size", ".gc-lsize", ".gc-c", ".rd-plate")

HEX = re.compile(r"#[0-9A-Fa-f]{3,8}\b")
PX = re.compile(r"(?<![\w.-])(\d*\.?\d+)px\b")


def _strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)


def _rules(path: Path):
    """(selector, at-rule context, body, line) for each style rule, at-rules descended into."""
    text = _strip_comments(path.read_text(encoding="utf-8"))
    stack, start = [], 0
    for m in re.finditer(r"[{}]", text):
        if m.group(0) == "{":
            prelude = text[start:m.start()].strip()
            # a style rule's body has no braces: read it whole
            if not prelude.startswith("@"):
                end = text.index("}", m.end())
                yield prelude, tuple(stack), text[m.end():end], text.count("\n", 0, m.start()) + 1
                start = end + 1
                stack.append(None)          # its closing brace pops this
                continue
            stack.append(prelude)
            start = m.end()
        else:
            if stack:
                stack.pop()
            start = m.end()


def _declarations(body: str):
    for decl in body.split(";"):
        if ":" in decl:
            prop, _, value = decl.partition(":")
            yield prop.strip().lower(), value.strip()


def _only(selector: str, allowed: tuple[str, ...]) -> bool:
    parts = [" ".join(s.split()) for s in selector.split(",")]
    return all(any(p.startswith(a) or (" " + a) in p for a in allowed) for p in parts)


def _sheets():
    return sorted(p for p in UI.glob("*.css"))


def _font_size(prop: str, value: str) -> str | None:
    """The size part of a font-size or font declaration."""
    if prop == "font-size":
        return value
    if prop == "font":
        # [style] [variant] [weight] size[/line-height] family: the size is the token before the family or the slash
        m = re.match(r"^(?:(?:italic|oblique|normal|small-caps|bold|bolder|lighter|\d{3})\s+)*(\S+?)(?:/|\s)", value)
        return m.group(1) if m else None
    return None


def test_text_sizes_are_on_the_type_scale():
    found = []
    for path in _sheets():
        if path == TOKENS:
            continue
        for selector, _, body, line in _rules(path):
            for prop, value in _declarations(body):
                size = _font_size(prop, value)
                if size and PX.search(size) and not _only(selector, DATA_TEXT):
                    found.append(f"{path.name}:{line} {selector[:60]} {{ {prop}: {value} }}")
    assert found == [], "a text size in px: use var(--fs-N) from tokens.css\n" + "\n".join(found)


def test_the_type_scale_tokens_are_the_scale():
    text = TOKENS.read_text(encoding="utf-8")
    defined = {int(n): int(v) for n, v in re.findall(r"--fs-(\d+):\s*(\d+)px", text)}
    assert set(defined) == SCALE and all(n == v for n, v in defined.items()), defined
    used = {int(n) for p in _sheets() for n in re.findall(r"var\(--fs-(\d+)\)", p.read_text(encoding="utf-8"))}
    assert used <= SCALE, f"var(--fs-N) not on the scale: {sorted(used - SCALE)}"


def test_corners_are_radius_tokens():
    """A corner is 0, a percentage (a circle), a --radius-* token, or a calc() from one (a concentric corner)."""
    found = []
    for path in _sheets():
        if path == TOKENS:
            continue
        for selector, _, body, line in _rules(path):
            for prop, value in _declarations(body):
                if not re.fullmatch(r"border(-[a-z]+)*-radius", prop):
                    continue
                rest = re.sub(r"calc\(var\(--radius-[\w-]+\)[^)]*\)", "", value)
                if PX.search(rest) and not all(float(n) == 0 for n in PX.findall(rest)):
                    found.append(f"{path.name}:{line} {selector[:60]} {{ {prop}: {value} }}")
    assert found == [], "a corner in px: use a --radius-* token from tokens.css\n" + "\n".join(found)


def test_colours_are_tokens():
    found = []
    for path in _sheets():
        if path == TOKENS:
            continue
        for selector, _, body, line in _rules(path):
            if HEX.search(body) and not _only(selector, DATA_COLOURS):
                found.append(f"{path.name}:{line} {selector[:60]}: {', '.join(HEX.findall(body))}")
    assert found == [], "a raw colour: name it in tokens.css and use the variable\n" + "\n".join(found)


def _token_blocks():
    """The custom properties tokens.css defines for light (plain :root), for the OS's dark mode with the "system"
    theme, for the dark theme, and in the constants block (the :root block whose comment begins "constants:")."""
    text = TOKENS.read_text(encoding="utf-8")
    m = re.search(r"/\*[^*]*?constants:(?:[^*]|\*(?!/))*\*/\s*:root\s*\{([^}]*)\}", text)
    constants = dict(p for p in _declarations(_strip_comments(m.group(1))) if p[0].startswith("--")) if m else {}
    light, system, dark = {}, {}, {}
    for selector, context, body, _ in _rules(TOKENS):
        props = {p: v for p, v in _declarations(body) if p.startswith("--")}
        sel = " ".join(selector.split())
        if sel == ':root[data-theme="system"]' and any(c and "prefers-color-scheme: dark" in c for c in context):
            system.update(props)
        elif sel == ':root[data-theme="dark"]':
            dark.update(props)
        elif sel == ":root" and not context and props.keys() != constants.keys():
            light.update(props)
    return light, system, dark, constants


def test_dark_mode_defines_every_theme_colour():
    """A colour token that changes with the theme is redefined in both dark blocks (the OS's dark mode with the
    "system" theme, and the dark theme), so dark mode never shows a light colour. Colours that are the same in both
    themes (figure paper and ink, the data palettes, the image stage) live in the constants block instead."""
    light, system, dark, constants = _token_blocks()
    assert light and system and dark and constants
    coloured = {p for p, v in light.items() if HEX.search(v)}
    assert not coloured - set(system), f"missing in the system theme's dark block: {sorted(coloured - set(system))}"
    assert not coloured - set(dark), f"missing in the dark theme's block: {sorted(coloured - set(dark))}"
    stray = (set(system) | set(dark)) - set(light) - set(constants)
    assert not stray, f"dark blocks define tokens light doesn't: {sorted(stray)}"
    both = set(light) & set(constants)
    assert not both, f"defined both as a theme token and a constant: {sorted(both)}"


# custom properties a script sets on an element and a rule reads without a fallback: a plate's column count, a well's
# group colour, the plate map's brush (others a script sets, such as the composer's --cmp-*, come with a fallback)
SET_BY_SCRIPTS = {"--cols", "--gc", "--brush"}


def test_every_variable_used_is_defined():
    """A var() without a fallback names a token some stylesheet defines: a typo would silently drop the declaration."""
    defined = set(SET_BY_SCRIPTS)
    for path in _sheets():
        defined |= set(re.findall(r"(--[\w-]+)\s*:", _strip_comments(path.read_text(encoding="utf-8"))))
    found = []
    for path in _sheets():
        text = _strip_comments(path.read_text(encoding="utf-8"))
        for m in re.finditer(r"var\((--[\w-]+)\s*([,)])", text):
            if m.group(2) == ")" and m.group(1) not in defined:
                found.append(f"{path.name}: {m.group(1)}")
    assert found == [], "var() of a token defined nowhere\n" + "\n".join(sorted(set(found)))


def test_index_loads_every_stylesheet_in_order():
    html = (UI / "index.html").read_text(encoding="utf-8")
    linked = re.findall(r'<link rel="stylesheet" href="([^"]+)">', html)
    assert linked == STYLESHEETS
    assert sorted(STYLESHEETS) == [p.name for p in _sheets()], "a stylesheet index.html doesn't load, or one missing"


def test_no_script_adds_a_stylesheet():
    """Styles live in the stylesheets index.html loads, so the cascade has one order."""
    found = [p.name for p in UI.glob("*.js")
             if re.search(r"createElement\(\s*['\"](link|style)['\"]|\.rel\s*=\s*['\"]stylesheet", p.read_text(encoding="utf-8"))]
    assert found == []


def test_the_page_toolbar_has_one_primary_at_most():
    """P2.5: the list and tool pages draw their top with lib/toolbar.js (title, line, actions, one primary), as
    BioManager's pages do; no page writes its own <h1> header any more, except the workspace headers (the analysis
    page, the experiment page, the workflow editor's editable name)."""
    import shutil
    import subprocess
    node = shutil.which("node")
    root = Path(__file__).resolve().parents[1]
    if node:
        out = subprocess.run([node, "--test", str(root / "tests" / "js" / "toolbar.test.mjs")],
                             capture_output=True, text=True, timeout=120, cwd=root)
        assert out.returncode == 0, out.stdout[-4000:] + out.stderr[-2000:]
    ui = root / "desktop" / "ui"
    own = {p.name for p in ui.glob("*.js") if "<h1" in p.read_text(encoding="utf-8")}
    assert own <= {"experiment.js", "runpage.js"}, f"a page header of its own: use pageHead() from lib/toolbar.js: {sorted(own)}"
