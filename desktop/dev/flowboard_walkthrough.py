"""Walk through the flow working board and the threshold-adjusting layout in Chromium against a running demo server,
check what each step should change, and screenshot it (scale 2, light and dark). Fails on any console error.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8796 &
    cd /tmp && uv run --no-project --with playwright python <repo>/project/desktop/dev/flowboard_walkthrough.py \
        --url http://127.0.0.1:8796 --out <repo>/project/desktop/screenshots/redesign

(Run uv from outside the project with --no-project, so it does not sync the project's environment.)

1. "Ifng KO cohort 1" → Analysis: the board; click T (the CD3⁺ population of this analysis) in the tree: the strategy
   strip and the statistics follow; the six plot types; double-click the T tile: the adjusting layout, drag the CD3 cut,
   the live effect from the dry run (no new version yet); Apply to all samples: a new version appears and its board
   opens; add the plot to the figures: the panel is in the final figures.
2. "Ifng KO lymph node T cells" (8 mice, 6 gates): click CD4⁺, backgate it onto FSC-A/SSC-A, show another mouse next
   to it, histograms of every sample; adjust the CD3⁺ gate with the KO vs WT p in the effect, "this sample only";
   dark theme.
3. "Viability IC50s" → Adjust…: the plate card with the live effect beside it.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

COHORT = "Ifng KO cohort 1"
EIGHT = "Ifng KO lymph node T cells"
PLATE = "Viability IC50s"
TYPES = ["dot", "pseudocolor", "contour", "density", "zebra", "histogram"]


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8796")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    runs = {x["title"]: x["id"] for x in get(f"{args.url}/api/runs")["runs"]}
    errors, report = [], []

    def check(cond, what):
        report.append(("ok  " if cond else "FAIL") + " " + what)
        if not cond:
            raise AssertionError(what)

    with sync_playwright() as p:
        browser = p.chromium.launch()

        def page(theme="light", w=1440, h=900):
            pg = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=2, color_scheme=theme)
            pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e} (after: {report[-1] if report else 'start'})\n{e.stack}"))
            return pg

        def until(pg, js, timeout=20.0):
            """Poll a page expression from here (the app's CSP refuses wait_for_function's in-page eval)."""
            t0 = time.time()
            while time.time() - t0 < timeout:
                if pg.evaluate(js):
                    return
                pg.wait_for_timeout(100)
            raise AssertionError(f"timed out waiting for {js}")

        def open_board(pg, rid):
            pg.goto(f"{args.url}/app/#/run/{rid}/analysis")
            pg.wait_for_selector("#flowboard .fb-grid", timeout=30000)
            until(pg, "!!document.querySelector('canvas.fb-cv') && document.querySelector('canvas.fb-cv').width > 0")
            pg.wait_for_timeout(500)

        def shot(pg, name, el=None):
            (pg.locator(el) if el else pg).screenshot(path=str(out / name))
            report.append(f"     screenshot {name}")

        def canvas_sig(pg):
            return pg.evaluate("document.querySelector('canvas.fb-cv').toDataURL().length")

        def drag(pg, sel, f0, f1, fy=0.55):
            bb = pg.locator(sel).bounding_box()
            y = bb["y"] + bb["height"] * fy
            pg.mouse.move(bb["x"] + bb["width"] * f0, y)
            pg.mouse.down()
            for k in range(1, 13):
                pg.mouse.move(bb["x"] + bb["width"] * (f0 + (f1 - f0) * k / 12), y)
                pg.wait_for_timeout(25)
            pg.mouse.up()

        def wait_dry_run(pg):
            until(pg, "((document.querySelector('#adj-status') || {}).textContent || '').startsWith('dry run,')")
            pg.wait_for_timeout(200)

        # ---------------------------------------------------------------- 1. cohort 1
        rid = runs[COHORT]
        pg = page()
        open_board(pg, rid)
        check(pg.locator("#flowboard .fb-left").is_visible() and pg.locator("#fb-strip .fb-tile").count() >= 1,
              "cohort 1: the working board is the Analysis stage (samples, hierarchy, strip, plot, statistics)")
        check(pg.locator(".fb-sample.excl").count() == 2, "cohort 1: m1 and m2 are marked excluded")
        pg.click(".fb-node[data-pop='B']")
        check(pg.locator("#fb-stats-label").text_content().startswith("B"), "click B: the statistics follow")
        before = pg.locator("#fb-strip").inner_html()
        pg.click(".fb-node[data-pop='T']")
        pg.wait_for_timeout(200)
        check(pg.locator(".fb-tile.on[data-pop='T']").count() == 1 and pg.locator("#fb-strip").inner_html() != before,
              "click T (CD3⁺) in the tree: the strategy strip updates to live → T")
        check("T · all samples" in pg.locator("#fb-stats-label").text_content(), "the right panel shows T across samples")
        shot(pg, "flow-board-cohort1-light.png")
        sigs = set()
        for t in TYPES:
            pg.click(f"#flowboard .fb-types [data-type='{t}']")
            pg.wait_for_timeout(150)
            check(pg.locator(f".fb-types [data-type='{t}'].on").count() == 1, f"plot type {t}: selected and drawn")
            sigs.add(canvas_sig(pg))
            shot(pg, f"flow-type-{t}-light.png", "#flowboard .fb-plotcol")
        check(len(sigs) == len(TYPES), "the six plot types draw six different plots")
        pg.click("#flowboard .fb-types [data-type='pseudocolor']")
        n_versions = len(get(f"{args.url}/api/analyses/{get(f'{args.url}/api/runs/{rid}/analysis')['key']}/versions")["versions"])
        pg.dblclick(".fb-tile[data-pop='T']")
        pg.wait_for_selector("#adj-cv", timeout=15000)
        pg.wait_for_timeout(400)
        check(pg.locator("#adj-sheet").is_visible(), "double-click the T tile: the threshold-adjusting layout opens")
        drag(pg, "#adj-cv", 0.47, 0.72)
        wait_dry_run(pg)
        eff = pg.locator("#adj-effect").inner_text()
        check("→" in eff and "pct_t_of_live" in eff, "drag the CD3 cut: the effect (population %, samples, metric) from the dry run")
        k = get(f"{args.url}/api/runs/{rid}/analysis")["key"]
        check(len(get(f"{args.url}/api/analyses/{k}/versions")["versions"]) == n_versions, "no new version before Apply")
        shot(pg, "flow-adjust-cohort1-light.png")
        check(pg.locator("[data-adj-mode='all'].on").count() >= 1, "Apply to: all samples")
        pg.click("[data-adj='apply']")
        until(pg, f"!location.hash.includes('{rid}')")
        new = pg.evaluate("location.hash.split('/')[2]")
        t0 = time.time()
        while time.time() - t0 < 60 and get(f"{args.url}/api/runs/{new}")["status"] not in ("finished", "error", "stopped"):
            time.sleep(0.3)
        pg.wait_for_selector("#flowboard .fb-grid", timeout=30000)
        pg.wait_for_timeout(600)
        chip = pg.locator("#run-actions").inner_text()
        check(f"Version {n_versions + 1} of {n_versions + 1}" in chip, f"Apply: a new version appears ({chip.splitlines()[-1]})")
        shot(pg, "flow-new-version-light.png")
        pg.click("[data-fb='steps']")
        pg.wait_for_selector("#step-cards", timeout=15000)
        check(pg.locator("[data-act='flow-board']").count() == 1, "Board / Steps: the step list (with Adjust gates…, Revise…) is one click away")
        pg.click("[data-act='flow-board']")
        pg.wait_for_selector("#flowboard .fb-grid", timeout=15000)
        until(pg, "!!document.querySelector('canvas.fb-cv') && document.querySelector('canvas.fb-cv').width > 0")
        pg.click("[data-fb='fig-menu']")
        pg.click("[data-figure='flow_plot']")
        pg.wait_for_selector(".fb-answer a[href*='figures']", timeout=20000)
        m = get(f"{args.url}/api/runs/{new}/final-figures")
        check(any(p["id"].startswith("flowboard_") for p in m["panels"]), "Add to figures: the plot is a final-figures panel")
        pg.click("[data-fb='fig-menu']")
        pg.click("[data-figure='flow_strategy']")
        pg.wait_for_timeout(2500)
        pg.goto(f"{args.url}/app/#/run/{new}/figures")
        pg.wait_for_timeout(3500)
        shot(pg, "flow-figures-light.png")
        pg.close()

        # ---------------------------------------------------------------- 2. eight mice, six gates
        rid = runs[EIGHT]
        for theme in ("light", "dark"):
            pg = page(theme)
            open_board(pg, rid)
            pg.click(".fb-node[data-pop='CD4+']")
            pg.wait_for_timeout(300)
            check(pg.locator("#fb-strip .fb-tile").count() == 5, f"{theme}: CD4⁺: strip of five gates from all events")
            shot(pg, f"flow-board-{theme}.png")
            if theme == "light":
                pg.click(".fb-chip:has-text('Backgate')")
                pg.wait_for_timeout(300)
                check(pg.locator("select[data-ctl='backgate']").input_value() == "Lymphocytes", "backgate CD4⁺ onto FSC-A/SSC-A")
                shot(pg, "flow-backgate-light.png")
                pg.select_option("select[data-ctl='backgate']", "")
                pg.click(".fb-chip:has-text('next to')")
                pg.wait_for_timeout(400)
                check(pg.locator("canvas.fb-cv").count() == 2, "show another mouse next to the selected one")
                shot(pg, "flow-compare-light.png")
                pg.click("[data-fb='uncompare']")
                pg.click(".fb-node[data-pop='CD3+']")
                pg.click(".fb-chip:has-text('histograms')")
                pg.wait_for_timeout(600)
                shot(pg, "flow-histogram-overlay-light.png")
                pg.click("#flowboard .fb-types [data-type='pseudocolor']")
            pg.click(".fb-node[data-pop='CD3+']")
            pg.dblclick(".fb-tile[data-pop='CD3+']")
            pg.wait_for_selector("#adj-cv", timeout=15000)
            pg.wait_for_timeout(400)
            drag(pg, "#adj-cv", 0.42, 0.665)
            wait_dry_run(pg)
            eff = pg.locator("#adj-effect").inner_text()
            check("p " in eff and "WT vs KO" in eff, f"{theme}: adjusting CD3⁺ shows the KO vs WT p before → after")
            shot(pg, f"flow-adjust-{theme}.png")
            if theme == "light":
                pg.click(".adj-mode [data-adj-mode='this']")
                wait_dry_run(pg)
                check(pg.locator(".adj-stab .fb-tag").count() >= 1, "this sample only: the sample with its own cut is marked")
                shot(pg, "flow-adjust-this-sample-light.png")
            pg.close()

        # ---------------------------------------------------------------- the assistant box asks the analysis's chat
        pg = page()
        open_board(pg, runs["Ifng KO cohort 2"])
        pg.fill("#fb-ask input", "Which mouse has the most T cells?")
        pg.click("#fb-ask button")
        until(pg, "!!document.querySelector('.fb-answer') && !document.querySelector('.fb-answer').textContent.includes('Working on it')", 60)
        check("%" in pg.locator(".fb-answer").inner_text(), "the assistant box: a question to the analysis's chat, answered with stored numbers")
        shot(pg, "flow-assistant-light.png")
        pg.close()

        # ---------------------------------------------------------------- 3. another assay: the plate card's live effect
        rid = runs[PLATE]
        pg = page()
        pg.goto(f"{args.url}/app/#/run/{rid}/analysis")
        pg.wait_for_selector("[data-act='adjust-any']", timeout=20000)
        pg.click("[data-act='adjust-any']")
        pg.wait_for_selector("#adj-any-effect", timeout=60000)
        pg.locator(".rc-ic50[value='absolute']").first.check()
        until(pg, "((document.querySelector('#adj-any-status') || {}).textContent || '').startsWith('dry run,')", 40)
        check("→" in pg.locator("#adj-any-rows").inner_text(), "plate Adjust…: the cited numbers before → after from a dry run")
        pg.locator("#adjust-editor").scroll_into_view_if_needed()
        shot(pg, "flow-adjust-plate-light.png")
        pg.close()
        browser.close()

    print("\n".join(report))
    if errors:
        print("console errors:\n" + "\n".join(errors))
        raise SystemExit(1)
    print("no console errors")


if __name__ == "__main__":
    main()
