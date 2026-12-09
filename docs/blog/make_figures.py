"""Figures for the course blog post (HarvardMadSys/cs2680-blog, content/2026/project/haoxuantang/): the poster's own
figures, in the poster's colours, and the app's main window with its parts labelled.

    uv run --no-project --with playwright --with pillow python docs/blog/make_figures.py \
        --out ~/Code/cs2680-blog/content/2026/project/haoxuantang

Writes, into --out:
    app_window.webp      the main window (desktop/screenshots/redesign/flow-board-light.png), each part labelled
    how_it_works.webp    the poster's "How it works" diagram (docs/poster/poster.html, section 2), shown at 600 px
    what_sets_it_apart.webp  the poster's comparison with current tools (section 7), shown at 720 px
    fig_round3.svg       the poster's round 3 figure (docs/poster/fig_latest.svg)
    fig_every_assay.svg  the poster's every-analysis-type figure (docs/poster/fig_matrix_poster.svg)
    pubfig.webp          the poster's publication figure (docs/poster/pubfig.png)
"""

import argparse
import io
import json
import re
import sys
import tempfile
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
POSTER = ROOT / "docs" / "poster"
FONTS = ROOT / "desktop" / "ui" / "fonts"
SHOT = ROOT / "desktop" / "screenshots" / "redesign" / "flow-board-light.png"
sys.path.insert(0, str(POSTER))
from build import page_html  # noqa: E402

# the poster's "navy" design (poster.html :root), in place of matplotlib's colours
NAVY = {"#0b0b0b": "#102a4c", "#000000": "#102a4c", "#52514e": "#4a5d78", "#e4e2dc": "#d8dee7"}
WIDTH = 1760          # pixels across for the raster figures: twice the blog's 880 px column

# The window's parts. Coordinates are in a 1600 x 1000 copy of the screenshot. Each label hangs from its leader
# line: "x" is the line, "dot" the point it marks; "row" 1 or 2 is the band above the window (1 is the higher),
# "below" the band under it; "side" says which way the text runs from the line.
PARTS = [
    dict(row=2, x=236, dot=(236, 194), side="right", w=430, title="Experiments",
         text="The lab's projects; each analysis with its assay and how recent it is"),
    dict(row=1, x=765, dot=(765, 117), side="right", w=320, title="Five stages",
         text="From raw files to figures; a tick marks a finished stage"),
    dict(row=2, x=1046, dot=(977, 530), side="left", w=250, title="The gate's plot",
         text="Drag the cut; every number and test updates"),
    dict(row=1, x=1100, dot=(1100, 268), side="right", w=440, title="Gating strategy",
         text="One thumbnail per gate, in order; click one to open it"),
    dict(row=2, x=1520, dot=(1520, 178), side="left", w=290, title="Board or steps",
         text="The same analysis as this board or as its list of steps"),
    dict(row="below", x=150, dot=(150, 910), side="right", w=290, title="Lab tools",
         text="Saved workflows, lab chat, and results that disagree across experiments"),
    dict(row="below", x=445, dot=(445, 838), side="right", w=270, title="Samples and gates",
         text="Pick a sample; each gate with its % of parent"),
    dict(row="below", x=1000, dot=(1000, 915), side="left", w=300, title="One chat box",
         text="Ask about or change the analysis in words; the model runs on the lab's GPU"),
    dict(row="below", x=1565, dot=(1565, 560), side="left", w=300, title="Stored numbers",
         text="The selected gate's numbers for every sample, as the analysis stored them"),
]

PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
@font-face { font-family: "Instrument Sans"; src: url("FONTS/InstrumentSans-latin.woff2") format("woff2"); font-weight: 400 700; }
:root { --ink: #102a4c; --ink-2: #4a5d78; --accent: #2a78d6; --rule: #d8dee7; }
html, body { margin: 0; background: #fff; }
#fig { position: relative; width: Wpx; height: Hpx; font-family: "Instrument Sans", "Helvetica Neue", Arial, sans-serif; }
#win { position: absolute; left: PADpx; top: TOPpx; width: 1600px; height: 1000px; border: 2px solid var(--rule);
       border-radius: 14px; overflow: hidden; box-shadow: 0 6px 24px rgba(16, 42, 76, .10); }
#win img { width: 100%; height: 100%; display: block; }
.lab { position: absolute; color: var(--ink-2); font-size: 23px; line-height: 1.28; }
.lab b { display: block; color: var(--ink); font-size: 27px; line-height: 1.2; margin-bottom: 3px; }
.lab.left { text-align: right; }
svg { position: absolute; left: 0; top: 0; overflow: visible; }
.halo { stroke: #fff; stroke-width: 9; fill: none; stroke-linecap: round; stroke-linejoin: round; }
.ln { stroke: var(--ink); stroke-width: 2.6; fill: none; stroke-linejoin: round; }
.dot { fill: var(--accent); stroke: #fff; stroke-width: 3.5; }
</style></head><body><div id="fig"><div id="win"><img src="SHOT"></div>LABELS<svg id="lines" width="W" height="H"></svg></div>
<script>
const parts = PARTS, pad = PAD, top0 = TOP, ns = "http://www.w3.org/2000/svg";
document.fonts.ready.then(() => {
  const svg = document.getElementById("lines");
  const add = (tag, attrs) => { const e = document.createElementNS(ns, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]); svg.appendChild(e); return e; };
  const fig = document.getElementById("fig").getBoundingClientRect();
  parts.forEach((p, i) => {
    const r = document.getElementById("lab" + i).getBoundingClientRect();
    const x = pad + p.x, dx = pad + p.dot[0], dy = top0 + p.dot[1];
    const y0 = p.row === "below" ? r.top - fig.top - 10 : r.bottom - fig.top + 10;
    const d = `M${x},${y0} L${x},${dy} L${dx},${dy}`;
    add("path", {d, class: "halo"}); add("path", {d, class: "ln"});
    add("circle", {cx: dx, cy: dy, r: 8.5, class: "dot"});
  });
  document.body.dataset.ready = "1";
});
</script></body></html>"""


def window_figure(browser, out):
    pad, row1, row2, top, below = 24, 14, 128, 262, 150
    w, h = 1600 + 2 * pad, top + 1000 + 40 + below
    labels = []
    for i, p in enumerate(PARTS):
        y = {1: row1, 2: row2}.get(p["row"], top + 1000 + 40)
        if p["side"] == "right":
            pos = f"left:{pad + p['x'] - 10}px"
        else:
            pos = f"right:{w - (pad + p['x'] + 10)}px"
        labels.append(f'<div class="lab {p["side"]}" id="lab{i}" style="{pos};top:{y}px;width:{p["w"]}px">'
                      f'<b>{p["title"]}</b>{p["text"]}</div>')
    html = (PAGE.replace("FONTS", FONTS.as_uri()).replace("SHOT", SHOT.as_uri()).replace("LABELS", "".join(labels))
            .replace("PARTS", json.dumps(PARTS)).replace("PAD", str(pad)).replace("TOP", str(top))
            .replace("Wpx", f"{w}px").replace("Hpx", f"{h}px").replace('"W"', f'"{w}"').replace('"H"', f'"{h}"'))
    tmp = Path(tempfile.mkstemp(suffix=".html")[1])   # the page names its files by absolute path
    tmp.write_text(html)
    page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=WIDTH / w * 1.25)
    page.goto(tmp.as_uri())
    page.wait_for_selector("body[data-ready='1']")
    png = page.locator("#fig").screenshot()
    page.close()
    tmp.unlink()
    save_webp(Image.open(io.BytesIO(png)), out / "app_window.webp")


def poster_part(browser, out, selectors, name, width):
    """a part of the poster (the union of the selectors' boxes), as the poster draws it, with a margin so no stroke is
    cut; saved "width" pixels across, which is twice the width it is shown at in the post"""
    tmp = POSTER / ".blog-part.html"         # next to poster.html, so its relative paths resolve
    tmp.write_text(page_html("navy"))
    view = {"width": 4494, "height": 3179}    # the poster's 1189 x 841 mm page

    def box(page):
        bs = [page.locator(s).bounding_box() for s in selectors]
        x0, y0 = min(b["x"] for b in bs), min(b["y"] for b in bs)
        return x0, y0, max(b["x"] + b["width"] for b in bs) - x0, max(b["y"] + b["height"] for b in bs) - y0

    page = browser.new_page(viewport=view)
    page.goto(tmp.as_uri())
    scale = width * 1.25 / box(page)[2]
    page.close()
    page = browser.new_page(viewport=view, device_scale_factor=scale)
    page.goto(tmp.as_uri())
    page.evaluate("document.fonts.ready")
    page.wait_for_timeout(400)
    (x, y, w, h), m = box(page), 8
    png = page.screenshot(clip={"x": x - m, "y": y - m, "width": w + 2 * m, "height": h + 2 * m})
    page.close()
    tmp.unlink()
    save_webp(Image.open(io.BytesIO(png)), out / name, width=width)


def save_webp(im, path, width=WIDTH):
    im = im.convert("RGB")
    if im.width != width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    im.save(path, "WEBP", quality=88, method=6)
    print(f"{path.name}: {im.width}x{im.height}, {path.stat().st_size // 1024} KB")


def poster_svg(name, path, xlabel=()):
    """a poster figure in the poster's colours; "xlabel" adds centred lines of (text, x, size, colour) under the axes,
    for a figure whose axis title the poster put in its caption"""
    svg = (POSTER / name).read_text()
    for old, new in NAVY.items():
        svg = svg.replace(old, new)
    if xlabel:
        m = re.search(r'height="([\d.]+)pt" viewBox="0 0 ([\d.]+) ([\d.]+)"', svg)
        h0 = float(m.group(3))
        h = h0 + 4 + 13 * len(xlabel)
        svg = svg.replace(m.group(0), f'height="{h:g}pt" viewBox="0 0 {m.group(2)} {h:g}"', 1)
        font = "'Instrument Sans', 'Helvetica Neue', Arial, sans-serif"
        lines = "".join(f'<text x="{x:g}" y="{h0 + 13 * (i + 1) - 1:g}" text-anchor="middle" '
                        f'style="font: {size}px {font}; fill: {colour}">{text}</text>'
                        for i, (text, x, size, colour) in enumerate(xlabel))
        svg = svg.replace("</svg>", lines + "</svg>")
    path.write_text(svg)
    print(f"{path.name}: {path.stat().st_size // 1024} KB (from {name})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    out = Path(ap.parse_args().out).expanduser()
    poster_svg("fig_latest.svg", out / "fig_round3.svg")
    mid = (111.34 + 462.88) / 2      # the middle of the three panels, in the SVG's own units
    poster_svg("fig_matrix_poster.svg", out / "fig_every_assay.svg", xlabel=[
        ("Difference in accuracy points (BenchAnalyst minus the system)", mid, 10, "#102a4c"),
        ("Right of 0: BenchAnalyst better; left of 0: the system better", mid, 9, "#4a5d78")])
    save_webp(Image.open(POSTER / "pubfig.png"), out / "pubfig.webp", width=1600)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        window_figure(browser, out)
        poster_part(browser, out, ["svg.flow"], "how_it_works.webp", 1200)                  # section 2
        poster_part(browser, out, ["table.vs", "p.vs-key"], "what_sets_it_apart.webp", 1440)  # section 7
        browser.close()


if __name__ == "__main__":
    main()
