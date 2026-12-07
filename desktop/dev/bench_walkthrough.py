"""Walk through the analysis bench (the Analysis stage: Steps | Result | Adjust) in Chromium against a running demo
server, check what each step should change, and screenshot it. Fails on any console error.

    .venv/bin/python desktop/dev/demo_server.py --home <scratch>/ba-bench --port 8814 &
    cd <scratch> && uv run --no-project --with playwright python <repo>/project/desktop/dev/bench_walkthrough.py \
        --url http://127.0.0.1:8814 --out <repo>/project/desktop/screenshots/redesign

(Run uv from outside the project with --no-project, so it does not sync the project's environment.)

1. Steps across assays: calcium, ELISA, a gel, multiplex, scRNA, survival, a western blot; each step's own figure or
   table in the centre and its parameters, in words, in Adjust.
2. Calcium, "Detect events": the event threshold changed -> a dry run (progress, then Before / After of the raster,
   the effect on the events, the event rate and the KO vs WT test), nothing saved; Apply as new version -> the new
   version opens on the same step with "This version: ..." and Undo.
3. The composer on Analysis: "the events look too many" -> a suggestion (the step, the change and why), already
   dry-run, with Apply and Dismiss.
4. Flow: the gating hierarchy as steps; the CD3+ gate's cut dragged on the plot in the centre, its effect in Adjust;
   Explore with another plot type and a sample side by side.
5. 1024 px: Adjust is a drawer. 6. Dark mode.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

CALCIUM = "GCaMP6s cultures, KO vs WT"
FLOW = "Ifng KO lymph node T cells"
TOUR = ["IL-6 serum ELISA, plate 3", "Ifng KO genotyping gel", "Cytokine multiplex, plate 1", "PBMC scRNA, treated vs control",
        "MC38 efficacy: survival and tumour growth", "pAKT blot, total protein"]


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8814")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    runs = {}
    for x in sorted(get(f"{args.url}/api/runs")["runs"], key=lambda r: r.get("started") or 0):
        if x["status"] == "finished":
            runs[x["title"]] = x["id"]            # the newest version of each analysis
    errors, report = [], []

    def check(cond, what):
        report.append(("ok  " if cond else "FAIL") + " " + what)
        print(report[-1], flush=True)
        if not cond:
            raise AssertionError(what)

    with sync_playwright() as p:
        browser = p.chromium.launch()

        def page(theme="light", w=1440, h=900):
            pg = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=2, color_scheme=theme)
            pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e} (after: {report[-1] if report else 'start'})\n{e.stack}"))
            pg.on("response", lambda r: errors.append(f"HTTP {r.status} {r.request.method} {r.url} (after: {report[-1] if report else 'start'})")
                  if r.status >= 400 else None)
            return pg

        def until(pg, js, timeout=60.0):
            t0 = time.time()
            while time.time() - t0 < timeout:
                if pg.evaluate(js):
                    return
                pg.wait_for_timeout(150)
            raise AssertionError(f"timed out waiting for {js}")

        def open_bench(pg, title, stage="analysis"):
            pg.goto(f"{args.url}/app/#/run/{runs[title]}/{stage}")
            pg.wait_for_selector("#bench .bench-grid", timeout=60000)
            until(pg, "!!document.querySelector('#bench-steps .bs-step')")
            pg.wait_for_timeout(400)

        def select(pg, name):
            pg.locator("#bench-steps .bs-step", has=pg.locator(".bs-name", has_text=name)).first.click()
            until(pg, f"(document.querySelector('#bench-result .bp-title')||{{}}).textContent === {json.dumps(name)}")
            pg.wait_for_timeout(300)

        def shot(pg, name, el=None):
            (pg.locator(el) if el else pg).screenshot(path=str(out / name))
            report.append(f"     screenshot {name}")

        # ---- 1. steps across assays
        pg = page()
        open_bench(pg, CALCIUM)
        names = pg.locator("#bench-steps .bs-name").all_inner_texts()
        check(names[:5] == ["Load the movies", "Correct motion", "Find the cells", "Measure the traces", "Detect events"],
              f"calcium steps in bench words: {names[:6]}")
        check(not any("_" in n for n in names), "no tool names in the step list")
        select(pg, "Find the cells")
        check("cells" in pg.locator("#bench-result .br-sum").inner_text(), "Find the cells: what it found, in a line")
        check(pg.locator("#bench-result .br-fig img").count() == 1, "its figure, large, in the centre")
        labels = pg.locator("#bench-adjust .bp-name").all_inner_texts()
        check("Cell diameter" in labels and "Detection threshold" in labels, f"its parameters in words: {labels}")
        tip = pg.locator("#bench-adjust .bp", has=pg.locator(".bp-name", has_text="Cell diameter")).get_attribute("title")
        check(tip.startswith("cell_diameter_um"), "the code name only in a tooltip")
        shot(pg, "v2-bench-calcium-steps.png")
        for t in TOUR:
            if t not in runs:
                continue
            open_bench(pg, t)
            n = pg.locator("#bench-steps .bs-step").count()
            first = pg.locator("#bench-result .bp-title").inner_text()
            check(n >= 2 and first, f"{t}: {n} steps, opened on {first!r}")
            if t.startswith("Ifng KO genotyping"):
                select(pg, "Call the genotypes")
                shot(pg, "v2-bench-gel.png")
            if t.startswith("MC38"):
                select(pg, "Kaplan-Meier survival")
                check(pg.locator("#bench-result .br-fig img, #bench-result .kt").count() >= 1, "survival: its panel or table")
                shot(pg, "v2-bench-survival.png")
            if t.startswith("PBMC"):
                select(pg, "Cluster the cells")
                shot(pg, "v2-bench-scrna.png")
            if t.startswith("Cytokine"):
                select(pg, "Fit the standard curves")
                shot(pg, "v2-bench-multiplex.png")

        # ---- 2. change a parameter: a dry run, Before / After, the effect; Apply
        open_bench(pg, CALCIUM)
        select(pg, "Detect events")
        box = pg.locator("#bench-adjust .bp", has=pg.locator(".bp-name", has_text="Event threshold")).locator("input[type=number]")
        cur = box.input_value()
        new = "2" if cur != "2" else "2.5"
        box.fill(new)
        box.dispatch_event("input")
        until(pg, "!!document.querySelector('#bench-result .br-view')", timeout=120)
        until(pg, "!document.querySelector('#bench-result .br-progress')", timeout=120)
        check(pg.locator("#bench-result .br-fig.after img").count() == 1, "the raster redrawn after the change (After)")
        eff = pg.locator("#ba-effect").inner_text()
        check("→" in eff and "Events" in eff, f"the effect on the key numbers, before -> after: {eff[:120]!r}")
        check("p " in eff, "and on the KO vs WT test")
        check("nothing saved" in pg.locator("#ba-status").inner_text(), "a dry run: nothing saved")
        shot(pg, "v2-bench-calcium-dryrun.png")
        pg.locator("#bench-result [data-bench-view=before]").click()
        check(pg.locator("#bench-result .br-fig.after").count() == 0, "Before shows the analysis as it is")
        pg.locator("#bench-result [data-bench-view=after]").click()
        n_versions = len(get(f"{args.url}/api/runs")["runs"])
        pg.locator("#bench-adjust [data-bench=apply]").first.click()
        until(pg, f"location.hash.indexOf({json.dumps(runs[CALCIUM])}) < 0", timeout=60)
        pg.wait_for_selector("#bench .bench-grid", timeout=180000)
        until(pg, "!!document.querySelector('#bench-result .br-banner')", timeout=180)
        check(f"event threshold {cur} → {new}" in pg.locator("#bench-result .br-banner").inner_text(),
              "the new version opens on the same step and says what changed")
        check(len(get(f"{args.url}/api/runs")["runs"]) == n_versions + 1, "Apply made one new version")
        thr = pg.locator("#bench-adjust .bp", has=pg.locator(".bp-name", has_text="Event threshold")).locator("input[type=number]").input_value()
        check(thr == new, "its step shows the new value")
        shot(pg, "v2-bench-calcium-applied.png")

        # ---- 3. the composer: words -> a suggestion, previewed
        open_bench(pg, CALCIUM)
        select(pg, "Find the cells")
        chip = pg.locator("#composer-ctx").inner_text()
        check(chip == "On: Analysis, Find the cells", f"the composer knows the stage and the step: {chip!r}")
        pg.fill("#composer-text", "the events look too many")
        pg.press("#composer-text", "Enter")
        until(pg, "!!document.querySelector('#bench-adjust .ba-sug .sug-tag')", timeout=60)
        check(pg.locator("#bench-result .bp-title").inner_text() == "Detect events", "the suggestion selects the step to change")
        sug = pg.locator("#bench-adjust .ba-sug").inner_text()
        check("Event threshold" in sug and "→" in sug, f"what to change: {sug[:140]!r}")
        until(pg, "!!document.querySelector('#bench-result .br-view')", timeout=120)
        until(pg, "!document.querySelector('#bench-adjust .ba-sug [data-bench=apply]').disabled", timeout=120)
        check(pg.locator("#bench-adjust .ba-sug [data-bench=dismiss]").count() >= 1, "with Apply and Dismiss, already dry-run")
        shot(pg, "v2-bench-suggestion.png")
        pg.locator("#bench-adjust .ba-sug .ba-actions [data-bench=dismiss]").click()
        check(pg.locator("#bench-adjust .ba-sug").count() == 0, "Dismiss puts the step back")
        here = pg.evaluate("location.hash")
        pg.fill("#composer-text", "fewer false events, change it for me")
        pg.press("#composer-text", "Enter")
        until(pg, f"location.hash !== {json.dumps(here)}", timeout=180)
        pg.wait_for_selector("#bench .bench-grid", timeout=180000)
        until(pg, "!!document.querySelector('#bench-result .br-banner')", timeout=180)
        check("Event threshold" in pg.locator("#bench-result .br-banner").inner_text().replace("event threshold", "Event threshold"),
              "'change it for me' applies the suggestion as a new version")
        check(pg.locator("#bench-result [data-bench=undo]").count() == 1, "which can be undone")
        pg.locator("#bench-result [data-bench=undo]").click()
        until(pg, f"location.hash === {json.dumps(here)}", timeout=60)
        check(True, "Undo goes back to the version before")

        # ---- 4. flow: the hierarchy as steps, the gate dragged on the plot
        open_bench(pg, FLOW)
        names = pg.locator("#bench-steps .bs-name").all_inner_texts()
        check("Gate CD3+" in names and "Gate Lymphocytes" in names, "the gates are steps")
        check(pg.locator("#bench-steps .bs-step.depth-2").count() >= 1, "indented under their parent (the hierarchy)")
        select(pg, "Gate CD3+")
        until(pg, "!!document.querySelector('#bench-result canvas.adj-cv') && document.querySelector('#bench-result canvas.adj-cv').width > 0")
        until(pg, "!!document.querySelector('#adj-effect')")
        cv = pg.locator("#bench-result canvas.adj-cv")
        b = cv.bounding_box()
        before = pg.locator("#bench-adjust input[data-cut]").first.input_value()
        val = float(before)
        pg.evaluate("""(v) => { const i = document.querySelector('#bench-adjust input[data-cut]'); i.value = v; i.dispatchEvent(new Event('input', {bubbles: true})); }""", val * 1.12)
        until(pg, "(document.querySelector('#adj-status')||{}).textContent.indexOf('nothing saved') >= 0", timeout=60)
        typed = pg.locator("#bench-adjust input[data-cut]").first.input_value()
        check(typed != before, "typing the cut moves it")
        # drag on the plot: press on the plot body (a click sets the cut there), then move
        pg.mouse.move(b["x"] + b["width"] * 0.62, b["y"] + b["height"] * 0.5)
        pg.mouse.down()
        pg.mouse.move(b["x"] + b["width"] * 0.66, b["y"] + b["height"] * 0.5, steps=6)
        pg.mouse.up()
        until(pg, "(document.querySelector('#adj-status')||{}).textContent.indexOf('nothing saved') >= 0", timeout=60)
        dragged = pg.locator("#bench-adjust input[data-cut]").first.input_value()
        check(dragged != typed, f"dragging the line on the plot moves the cut ({before} -> {typed} -> {dragged})")
        eff = pg.locator("#adj-effect").inner_text()
        check("→" in eff, "its effect, from a dry run, in Adjust")
        shot(pg, "v2-bench-flow-gate.png")
        pg.locator("#bench [data-bf-mode=explore]").click()
        pg.locator("#bench [data-bf-type=contour]").click()
        pg.select_option("#bench [data-bf-ctl=compare]", index=2)
        until(pg, "document.querySelectorAll('#bench canvas.bf-cv').length === 2")
        check(True, "Explore: another plot type, a second sample side by side")
        shot(pg, "v2-bench-flow-explore.png")
        pg.locator("#bench [data-bf-mode=gate]").click()

        # ---- 5. 1024 px: Adjust is a drawer
        pg2 = page(w=1024, h=768)
        open_bench(pg2, CALCIUM)
        select(pg2, "Detect events")
        vis = pg2.evaluate("getComputedStyle(document.querySelector('#bench-adjust')).visibility")
        check(vis == "hidden", "at 1024 px Adjust starts closed")
        pg2.locator("#bench-result [data-bench=drawer]").click()
        pg2.wait_for_timeout(400)
        check(pg2.evaluate("getComputedStyle(document.querySelector('#bench-adjust')).visibility") == "visible", "the Adjust button opens the drawer")
        shot(pg2, "v2-bench-1024-drawer.png")
        pg2.keyboard.press("Escape")
        pg2.close()

        # ---- 6. dark mode
        pg3 = page(theme="dark")
        open_bench(pg3, CALCIUM)
        select(pg3, "Detect events")
        bg = pg3.evaluate("getComputedStyle(document.querySelector('.bench')).backgroundColor")
        check(bg == "rgb(11, 23, 38)", f"dark paper: {bg}")
        shot(pg3, "v2-bench-dark.png")
        open_bench(pg3, FLOW)
        select(pg3, "Gate CD3+")
        until(pg3, "!!document.querySelector('#bench-result canvas.adj-cv')")
        pg3.wait_for_timeout(800)
        shot(pg3, "v2-bench-flow-dark.png")
        browser.close()

    print("\n".join(report))
    if errors:
        print("\nconsole errors:\n" + "\n".join(errors))
        raise SystemExit(1)
    print("\nno console errors")


if __name__ == "__main__":
    main()
