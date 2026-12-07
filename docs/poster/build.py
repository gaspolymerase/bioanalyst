"""Render poster.html in one of the designs in designs.css (A0 landscape), or all ten with a contact sheet.

    uv run --no-project --with playwright --with pillow python docs/poster/build.py                # design "navy"
    uv run --no-project --with playwright --with pillow python docs/poster/build.py --design teal
    uv run --no-project --with playwright --with pillow python docs/poster/build.py --all          # designs/
    uv run --no-project --with playwright --with pillow python docs/poster/build.py --extra        # extra.pdf (A3)

One design writes docs/poster/poster.pdf and poster-preview.png; --all writes designs/NN-name.pdf and .png and
designs/contact-sheet.png. All of these are gitignored. The results chart is inlined with its colours mapped to the
design's tokens, so it follows the palette and the font. The type size of each design is fitted so its fullest column just fits;
each run prints that scale and the space left at the foot of every column.
"""

import argparse
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
MM = 96 / 25.4  # CSS px per mm
DESIGNS = ["navy", "editorial", "teal", "swiss", "forest", "plum", "midnight", "mono", "gradient", "classic"]
CHART_COLOURS = {"#2a78d6": "var(--ba)", "#0b0b0b": "var(--ink)", "#52514e": "var(--ink-2)",
                 "#e4e2dc": "var(--rule)", "#ffffff": "var(--paper)", "#000000": "var(--ink)",
                 "#eb6834": "var(--sb)", "#1baf7a": "var(--bi)"}


def page_html(design):
    html = (HERE / "poster.html").read_text()
    svg = (HERE / "fig_latest.svg").read_text()
    svg = svg[svg.index("<svg"):]
    svg = re.sub(r'<svg [^>]*?width="[^"]+" height="[^"]+"', lambda m: re.sub(r' (width|height)="[^"]+"', "", m.group(0)), svg, count=1)
    svg = svg.replace("<svg ", '<svg class="chart-svg" ', 1)
    for hexcol, var in CHART_COLOURS.items():
        svg = svg.replace(hexcol, var)
    html, n = re.subn(r'<img class="chart" src="fig_latest.svg"[^>]*>', lambda m: svg, html)
    assert n == 1, "the chart image was not found"
    if 'src="fig_matrix_poster.svg"' in html:     # section 7, drawn by make_matrix.py (theme colours like fig_latest)
        msvg = inline_svg("fig_matrix_poster.svg")
        for hexcol, var in CHART_COLOURS.items():
            msvg = msvg.replace(hexcol, var)
        html, n = re.subn(r'<img class="chart" src="fig_matrix_poster.svg"[^>]*>', lambda m: msvg, html)
        assert n == 1, "the matrix image was not found"
    return html.replace("<body>", f'<body data-design="{design}">', 1)


def inline_svg(name):
    svg = (HERE / name).read_text()
    svg = svg[svg.index("<svg"):]
    svg = re.sub(r'<svg [^>]*?width="[^"]+" height="[^"]+"', lambda m: re.sub(r' (width|height)="[^"]+"', "", m.group(0)), svg, count=1)
    return svg.replace("<svg ", '<svg class="chart-svg" ', 1)


def extra_html():
    """extra.html with its charts inlined, the sections whose chart is not drawn yet left out, and every {{key}}
    filled from extra_values.json (make_extra.py)."""
    import json
    html = (HERE / "extra.html").read_text()
    values = json.loads((HERE / "extra_values.json").read_text())

    def section(m):
        name = m.group(1)
        if not (HERE / name).exists():
            return ""
        return re.sub(rf'<img class="chart" src="{re.escape(name)}"[^>]*>', lambda _: inline_svg(name), m.group(0))
    html = re.sub(r'<section data-chart="([^"]+)">.*?</section>', section, html, flags=re.S)
    html = re.sub(r'<section data-value="([^"]+)">.*?</section>',            # a section drawn from values only
                  lambda m: m.group(0) if m.group(1) in values else "", html, flags=re.S)

    def fill(m):
        v = values
        for k in m.group(1).split("."):
            v = v[k]
        return str(v)
    html = re.sub(r"\{\{([\w.]+)\}\}", fill, html)
    if html.count("<section") == 2:
        html = html.replace("<main>", '<main class="two">', 1)
    return html


def render_extra(browser):
    tmp = HERE / ".build-extra.html"
    tmp.write_text(extra_html())
    page = browser.new_page(viewport={"width": round(420 * MM), "height": round(297 * MM)}, device_scale_factor=2)
    page.goto(tmp.as_uri())
    page.evaluate("document.fonts.ready")
    page.wait_for_timeout(500)
    over = page.evaluate("() => { const s = document.querySelector('.sheet'); return s.scrollHeight - s.clientHeight; }")
    print(f"extra: overflow {over} px" if over > 0 else "extra: fits")
    page.screenshot(path=str(HERE / "extra-preview.png"))
    page.pdf(path=str(HERE / "extra.pdf"), width="420mm", height="297mm", print_background=True)
    page.close()
    tmp.unlink()
    print(HERE / "extra.pdf")


# the free space at the foot of each column, from its sections' own heights (a margin-top: auto box counts as
# packed under the others), in mm
FREE_JS = """() => [...document.querySelectorAll('.col')].map(col => {
    const kids = [...col.children], gap = parseFloat(getComputedStyle(col).rowGap) || 0;
    const used = kids.reduce((a, k) => a + k.getBoundingClientRect().height, 0) + gap * (kids.length - 1);
    return Math.round((col.getBoundingClientRect().height - used) / (96 / 25.4)); })"""


def fit_type(page, lo=0.78, hi=1.25, margin_mm=4):
    """The largest type scale (--fs) at which every column still fits, with margin_mm to spare: a design with a
    narrower font gets larger type rather than empty space."""
    def fits(v):
        page.evaluate(f"document.body.style.setProperty('--fs', '{v}')")
        page.wait_for_timeout(30)
        return min(page.evaluate(FREE_JS)) >= margin_mm
    for _ in range(9):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if fits(mid) else (lo, mid)
    fits(lo)
    return lo


def render(browser, design, pdf=None, png=None, scale=0.5):
    tmp = HERE / f".build-{design}.html"   # next to poster.html, so relative paths resolve
    tmp.write_text(page_html(design))
    page = browser.new_page(viewport={"width": round(1189 * MM), "height": round(841 * MM)}, device_scale_factor=scale)
    page.goto(tmp.as_uri())
    page.evaluate("document.fonts.ready")
    page.wait_for_timeout(500)
    fs = fit_type(page)
    free = page.evaluate(FREE_JS)
    print(f"{design:10s} type x{fs:.3f}, free mm per column: {free}" + ("  OVERFLOW" if min(free) < 0 else ""))
    if png:
        page.screenshot(path=str(png))
    if pdf:
        page.pdf(path=str(pdf), width="1189mm", height="841mm", print_background=True)
    page.close()
    tmp.unlink()


def contact_sheet(paths, out):
    from PIL import Image, ImageDraw, ImageFont

    thumbs = [Image.open(p) for p in paths]
    w = 900
    h = round(thumbs[0].height * w / thumbs[0].width)
    pad, label = 30, 56
    sheet = Image.new("RGB", (2 * w + 3 * pad, 5 * (h + label + pad) + pad), "#e9ebef")
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 34)
    except OSError:
        font = ImageFont.load_default()
    draw = ImageDraw.Draw(sheet)
    for i, (im, p) in enumerate(zip(thumbs, paths)):
        x = pad + (i % 2) * (w + pad)
        y = pad + (i // 2) * (h + label + pad)
        draw.text((x, y + 8), p.stem.replace("-", ". ", 1), fill="#111111", font=font)
        sheet.paste(im.resize((w, h), Image.LANCZOS), (x, y + label))
    sheet.save(out)
    print(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--design", default="navy", choices=DESIGNS)
    ap.add_argument("--all", action="store_true", help="render every design and a contact sheet")
    ap.add_argument("--extra", action="store_true", help="the A3 exploratory sheet (extra.html -> extra.pdf)")
    args = ap.parse_args()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        if args.extra:
            render_extra(browser)
        elif args.all:
            out = HERE / "designs"
            out.mkdir(exist_ok=True)
            paths = []
            for i, d in enumerate(DESIGNS, 1):
                paths.append(out / f"{i:02d}-{d}.png")
                render(browser, d, png=paths[-1], pdf=out / f"{i:02d}-{d}.pdf", scale=0.6)
            contact_sheet(paths, out / "contact-sheet.png")
        else:
            render(browser, args.design, pdf=HERE / "poster.pdf", png=HERE / "poster-preview.png")
            print(HERE / "poster.pdf")
        browser.close()


if __name__ == "__main__":
    main()
