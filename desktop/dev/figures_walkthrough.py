"""Walk through the Figures editor (redesign phase 3) in Chromium against a running demo server, check that every edit
reaches the exported files, and screenshot it (light, dark, phone).

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8793 &
    uv run --with playwright python desktop/dev/figures_walkthrough.py --url http://127.0.0.1:8793 \
        --out desktop/screenshots/redesign --downloads /tmp/ba-exports

Opens a finished analysis's Figures stage, edits an axis label in place, changes a series colour, adds a text
annotation, moves a panel on the page, tries a 5 pt size (refused), undoes and redoes, exports SVG, PDF and PNG and
checks each file holds the edits (the label, the colour, the exact page width). Fails on any console error. Also
screenshots the Results stage (cited numbers, step summaries) and the bottom of the Figures stage (nothing hidden by
the composer).
"""

import argparse
import json
import re
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ANALYSIS = "FKHR translocation"
LABEL = "GFP-positive cells (% of cells)"
NOTE = "n = 20 wells"
VERMILION = "#D55E00"


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8793")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    ap.add_argument("--downloads", default="/tmp/ba-exports")
    args = ap.parse_args()
    out, dl = Path(args.out), Path(args.downloads)
    out.mkdir(parents=True, exist_ok=True)
    dl.mkdir(parents=True, exist_ok=True)
    runs = {x["title"]: x["id"] for x in get(f"{args.url}/api/runs")["runs"]}
    rid = runs[ANALYSIS]
    api = f"{args.url}/api/runs/{rid}"
    errors, report = [], []

    def state():
        return get(f"{api}/figure-editor")

    def wait_version(pg, n, t=30):
        t0 = time.time()
        while time.time() - t0 < t:
            st = state()
            if st["history"]["current"] == n and not pg.locator("#fe-busy .spinner").count():
                pg.wait_for_timeout(400)
                return st
            pg.wait_for_timeout(150)
        raise AssertionError(f"edit set did not reach version {n}: {state()['history']}")

    def check(ok, what):
        report.append(("ok  " if ok else "FAIL") + " " + what)
        assert ok, what

    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, accept_downloads=True)
        pg = ctx.new_page()
        pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
        pg.on("pageerror", lambda e: errors.append(str(e)))
        app = f"{args.url}/app/"
        start = state()["history"]["current"]

        # 1. the Figures stage of a finished analysis: the page, layers, inspector, figure check
        pg.goto(f"{app}#/run/{rid}/figures")
        expect(pg.locator(".fe-page")).to_be_visible(timeout=20000)
        expect(pg.locator(".fe-cell")).to_have_count(4)
        pg.wait_for_timeout(600)
        check(pg.locator(".fe-data title").count() > 0, "data marks carry the 'drawn from the stored results' tooltip")

        # 2. edit an axis label in place (panel C)
        cell_c = pg.locator(".fe-cell").nth(2)
        ylabel = cell_c.locator('[data-el="ba-ax0-ylabel"]').first
        ylabel.dblclick()
        ta = pg.locator(".fe-inplace")
        expect(ta).to_be_visible()
        ta.fill(LABEL)
        ta.press("Enter")
        st = wait_version(pg, start + 1)
        pc = st["page"]["cells"][2]["id"]
        check(st["edits"]["text"][pc]["ba-ax0-ylabel"]["text"] == LABEL, "axis label saved as an edit")
        expect(pg.locator(".fe-cell").nth(2).locator('[data-el="ba-ax0-ylabel"]').first).to_contain_text(LABEL)
        pg.screenshot(path=str(out / "phase3-figures-text-light.png"))

        # a size under 6 pt is refused in the inspector (no new version)
        size = pg.locator('[data-fe-in="size"]')
        size.fill("5")
        size.press("Enter")
        pg.wait_for_timeout(600)
        check(state()["history"]["current"] == start + 1, "a 5 pt size is refused (6 pt minimum)")

        # 3. change a series colour from the colour-blind palette
        pg.locator(".fe-canvas").click(position={"x": 8, "y": 8})          # the backdrop: the page inspector
        pg.locator('[data-fe="color-menu"]').nth(1).click()
        pg.locator(f'.fe-pop [data-v="{VERMILION}"]').click()
        st = wait_version(pg, start + 2)
        check(next(s for s in st["series"] if s["name"] == "inhibitor")["color"] == VERMILION, "inhibitor is vermilion")
        check(pg.locator(f'.fe-cell [fill="{VERMILION.lower()}"]').count() > 0, "the panels redraw in the new colour")

        # 4. a text annotation on panel C
        pg.locator('[data-fe="select-panel"]').nth(2).click()
        pg.locator('[data-fe="add-text"]').click()
        ta = pg.locator(".fe-inplace")
        expect(ta).to_be_visible(timeout=15000)
        ta.fill(NOTE)
        ta.press("Enter")
        st = wait_version(pg, start + 4)                                  # added, then its words
        check(any(a["text"] == NOTE for a in st["edits"]["annotations"].get(pc, [])), "annotation saved")

        # 5. move panel D up on the page (drag): it snaps under panel B, in the same column
        P = st["page"]
        cb, pb = P["cells"][1], P["cells"][3]
        before = (pb["x_mm"], pb["y_mm"])
        target = cb["y_mm"] + P["lead_mm"] + cb["h_mm"] + P["gap_mm"]
        pg.locator('[data-fe="select-panel"]').nth(3).click()
        k = pg.locator(".fe-page").bounding_box()["width"] / P["width_mm"]          # px per mm on screen
        box = pg.locator(".fe-cell").nth(3).locator(".fe-hit").bounding_box()
        x0, y0 = box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5
        dy = (target - pb["y_mm"]) * k + 0.6 * k                                   # a little off: snapping fixes it
        pg.mouse.move(x0, y0)
        pg.mouse.down()
        for i in range(1, 13):
            pg.mouse.move(x0 + 0.3 * i, y0 + dy * i / 12)
        pg.mouse.up()
        st = wait_version(pg, start + 5)
        nb = next(c for c in st["page"]["cells"] if c["id"] == pb["id"])
        check(abs(nb["y_mm"] - target) < 0.05 and nb["x_mm"] == pb["x_mm"],
              f"panel D moved from {before} to {(nb['x_mm'], nb['y_mm'])} mm, snapped under panel B")
        check(next(x for x in st["check"] if x.get("key") == "layout")["ok"], "no panels overlap after the move")
        pg.locator('[data-fe="select-panel"]').nth(3).click()
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "phase3-figures-light.png"))

        # 6. undo and redo (the server's versions of the edit set)
        pg.locator('[data-fe="undo"]').click()
        st = wait_version(pg, start + 4)
        ub = next(c for c in st["page"]["cells"] if c["id"] == pb["id"])
        check((ub["x_mm"], ub["y_mm"]) == before, "undo puts panel D back")
        pg.locator('[data-fe="redo"]').click()
        st = wait_version(pg, start + 5)
        rb = next(c for c in st["page"]["cells"] if c["id"] == pb["id"])
        check((rb["x_mm"], rb["y_mm"]) == (nb["x_mm"], nb["y_mm"]), "redo moves it again")
        pg.keyboard.press("Control+z")                                   # keyboard undo inside the editor
        st = wait_version(pg, start + 4)
        pg.keyboard.press("Control+Shift+z")
        st = wait_version(pg, start + 5)
        check(True, "Ctrl+Z / Ctrl+Shift+Z undo and redo")

        # 7. export SVG, PDF and PNG: each holds the edits at the exact page width
        files = {}
        for fmt in ("svg", "pdf", "png"):
            with pg.expect_download() as d:
                pg.locator(f'[data-fe="export"][data-v="{fmt}"]').click()
            path = dl / f"figure.{fmt}"
            d.value.save_as(path)
            files[fmt] = path
        svg = files["svg"].read_text()
        W = st["page"]["width_mm"]
        check(LABEL in svg and NOTE in svg, "SVG holds the edited label and the annotation")
        check(VERMILION.lower() in svg.lower(), "SVG holds the new colour")
        check(re.search(rf'<svg[^>]*width="{W / 25.4 * 72:.1f}pt"', svg) is not None, f"SVG is exactly {W:g} mm wide")
        from pypdf import PdfReader
        pdf = PdfReader(files["pdf"]).pages[0]
        text = pdf.extract_text().replace("\n", " ")
        check("GFP-positive cells" in text and NOTE in text, "PDF holds the edited label and the annotation (as text)")
        check(abs(float(pdf.mediabox.width) - W / 25.4 * 72) < 0.2, f"PDF is exactly {W:g} mm wide")
        from PIL import Image
        import numpy as np
        im = Image.open(files["png"]).convert("RGB")
        a = np.asarray(im).astype(int)
        verm = int((np.abs(a - [0xD5, 0x5E, 0x00]).max(axis=-1) < 8).sum())
        check(abs(im.width - W / 25.4 * 300) <= 1 and verm > 100, f"PNG is {im.width} px (300 dpi at {W:g} mm) with "
              f"{verm} vermilion pixels")
        pg.screenshot(path=str(out / "phase3-figures-export-light.png"))

        # 8. the bottom of the Figures stage scrolls clear of the composer
        pg.evaluate("document.querySelector('.ascroll').scrollTop = 1e6")
        pg.wait_for_timeout(300)
        comp = pg.locator("#composer-wrap").bounding_box()
        last = pg.locator(".fe-status").bounding_box()
        check(last["y"] + last["height"] <= comp["y"], "the last line of the Figures stage is above the composer")
        pg.screenshot(path=str(out / "phase3-figures-bottom-light.png"))

        # 9. Results: cited numbers outside the report, step summaries instead of placeholder icons
        pg.evaluate("document.getElementById('backend-banner').hidden = true")
        pg.goto(f"{app}#/run/{runs['Ifng KO cohort 1']}/results")
        expect(pg.locator(".cited .cite-chip").first).to_be_visible(timeout=15000)
        expect(pg.locator("#figpanel-body img").first).to_be_visible(timeout=15000)
        check(not pg.locator("#report-details").evaluate("d => d.open"), "the full report stays collapsed")
        check(pg.locator(".strip-card .thumb.summary").count() >= 1, "steps without a figure show a summary")
        check(pg.locator(".strip-card .thumb > svg.ic").count() == 0, "no placeholder icons in the step strip")
        pg.evaluate("(() => { const a = document.querySelector('.ascroll'); a.scrollTop += document.querySelector('.stat-cards').getBoundingClientRect().top - a.getBoundingClientRect().top - 12; })()")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "phase3-results-light.png"))
        pg.locator(".cited .cite-chip").first.click()
        expect(pg.locator("#inspector .insp-value")).to_be_visible()
        check("55" in pg.locator("#inspector .insp-value").inner_text(), "a cited number opens where it came from")
        ctx.close()

        # dark and phone
        for name, opts in (("dark", {"viewport": {"width": 1440, "height": 900}, "color_scheme": "dark"}),
                           ("phone", {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True})):
            c2 = b.new_context(device_scale_factor=2, **opts)
            p2 = c2.new_page()
            p2.on("console", lambda m: m.type == "error" and errors.append(m.text))
            p2.on("pageerror", lambda e: errors.append(str(e)))
            p2.goto(f"{app}#/run/{rid}/figures")
            expect(p2.locator(".fe-page")).to_be_visible(timeout=20000)
            p2.wait_for_timeout(500)
            if name == "dark":
                p2.locator('[data-fe="select-panel"]').nth(2).click()
                p2.locator(".fe-cell").nth(2).locator('[data-el="ba-ax0-ylabel"]').first.click()
                p2.wait_for_timeout(300)
                p2.screenshot(path=str(out / "phase3-figures-dark.png"))
            else:
                sw = p2.evaluate("document.documentElement.scrollWidth")
                check(sw <= 390, f"phone: no horizontal scroll (page {sw} px wide)")
                p2.evaluate("window.scrollTo(0, document.querySelector('.fe-bar').getBoundingClientRect().top + window.scrollY - 6)")
                p2.wait_for_timeout(300)
                p2.screenshot(path=str(out / "phase3-figures-phone.png"))
                p2.goto(f"{app}#/run/{runs['Ifng KO cohort 1']}/results")
                expect(p2.locator(".stat-card").first).to_be_visible(timeout=15000)
                p2.wait_for_timeout(300)
                sw = p2.evaluate("document.documentElement.scrollWidth")
                check(sw <= 390, f"phone Results: no horizontal scroll ({sw} px)")
                p2.screenshot(path=str(out / "phase3-results-phone.png"))
            c2.close()
        b.close()
    check(not errors, f"no console errors ({errors[:3]})")
    print("\n".join(report))


if __name__ == "__main__":
    main()
