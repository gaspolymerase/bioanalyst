"""Walk through the experiment page (experiment.js, assaypicker.js, envcard.js) in Chromium against demo_experiment.py,
check each step, and take the screenshots. Fails on any console error.

    .venv/bin/python desktop/dev/demo_experiment.py --home <scratch>/home --project <scratch>/demo-project --port 8826 &
    cd <scratch> && uv run --no-project --with playwright python <repo>/project/desktop/dev/experiment_walkthrough.py \
        --url http://127.0.0.1:8826 --project <scratch>/demo-project --out <repo>/project/desktop/screenshots/redesign

(--project is the demo server's project folder: copies of the demo-real folders 02-elisa-softmax, 01-flow-hsct and
08-scrna-bal-lung. The walkthrough edits a sheet there and puts it back, and edits one run's environment.json to show a
run whose environment differs from now.)

1. The ELISA page: the header (assay tile, the sheet's title, the assay chip, the confidence with its reasons on
   hover, the date and the folder), at a glance with the plate map by role, the question, the sheet as text, the start
   card, the files by role, the environment card and "No analysis yet".
2. The assay picker: every assay with its icon, ELISA tagged Detected; keyboard (arrows, Escape); choose Flow
   cytometry and use it (the page reads the files as flow); then back to ELISA.
3. Edit the sheet, save it (the page shows the new text), and put the original back.
4. The environment card collapsed and expanded, with the package search; a file preview.
5. Start in each mode with the scripted model: Auto on the ELISA experiment (its Raw data stage shows the run's
   environment record, the same as now; then, with its numpy changed, how it differs), With the AI on the flow
   experiment, By hand on the scRNA experiment (the bench opens).
6. The flow and scRNA pages; 1024 px wide; dark mode.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright


def call(url, body=None, method=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"},
                                 method=method or ("POST" if body is not None else "GET"))
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8826")
    ap.add_argument("--project", required=True)
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    base, out, project = args.url, Path(args.out), Path(args.project)
    out.mkdir(parents=True, exist_ok=True)
    exps = {e["name"]: e["id"] for e in call(f"{base}/api/library/experiments")["experiments"]}
    elisa, flow, scrna = exps["02-elisa-softmax"], exps["01-flow-hsct"], exps["08-scrna-bal-lung"]
    for eid in (elisa, flow, scrna):           # each starts as detected (an earlier walk may have stopped mid-way)
        call(f"{base}/api/library/experiments/{eid}/assay", {"assay": None}, method="PUT")
    errors, report = [], []

    def check(cond, what):
        report.append(("ok  " if cond else "FAIL") + " " + what)
        print(report[-1], flush=True)
        if not cond:
            raise AssertionError(what)

    with sync_playwright() as p:
        browser = p.chromium.launch()

        def page_for(scheme="light", width=1440, height=1000, scale=1):
            ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=scale,
                                      color_scheme=scheme)
            pg = ctx.new_page()
            pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            return pg

        def shot(pg, name, full=True):
            """The whole page: the main pane scrolls, so the viewport is grown to the page's height first."""
            if full:
                h = pg.evaluate("Math.max(document.querySelector('#main').scrollHeight, window.innerHeight)")
                vp = pg.viewport_size
                pg.set_viewport_size({"width": vp["width"], "height": min(h, 3200)})
                pg.wait_for_timeout(250)
            pg.screenshot(path=str(out / name))
            if full:
                pg.set_viewport_size(vp)

        def wait_until(pg, js, timeout=15):
            """Poll a page expression (the app's CSP forbids the eval that Playwright's own wait uses)."""
            t0 = time.time()
            while time.time() - t0 < timeout:
                if pg.evaluate(js):
                    return True
                pg.wait_for_timeout(100)
            raise AssertionError(f"timed out waiting for {js}")

        def open_exp(pg, eid, tab=""):
            url = f"{base}/app/#/exp/{eid}{'/' + tab if tab else ''}"
            if pg.url == url:
                pg.reload()                    # the same hash does not route again
            else:
                pg.goto(url)
            pg.wait_for_selector("#exp-root .xp-head h1")
            pg.wait_for_selector("#xp-env .envc-sum span", timeout=15000) if not tab else None

        # ---------------------------------------------------------------- 1. the ELISA page
        pg = page_for()
        open_exp(pg, elisa)
        check(pg.inner_text(".xp-head h1") == "Sandwich ELISA, plate 1", "the title comes from the sheet's first heading")
        meta = pg.inner_text(".xp-meta")
        check("SoftMax Pro run of 18 Sept 2009" in meta and "02-elisa-softmax" in meta, "the date and the folder")
        check("/Users/" not in pg.inner_text(".xp-head") and pg.locator(".page-meta").count() == 0,
              "no long paths in the header")
        check(pg.inner_text("#xp-assay").strip() == "ELISA", "the assay chip says ELISA")
        check("Detected, high confidence" in pg.inner_text(".xp-conf"), "detected, high confidence")
        facts = pg.locator(".xp-fact dt").all_inner_texts()
        check(facts == ["Plate", "Standards", "Samples", "Controls"], f"the ELISA facts at a glance: {facts}")
        vals = pg.locator(".xp-fact .xp-v").all_inner_texts()
        check(vals == ["96 wells", "8 levels, in triplicate", "15, in triplicate", "1 control"], f"their values: {vals}")
        check("3,000 → 46.9 pg/mL" in pg.inner_text(".xp-glance") and "P1–P15, diluted 1:10" in pg.inner_text(".xp-glance"),
              "standards range and the samples' dilution")
        check(pg.locator(".xp-pgrid .xp-w").count() == 96 and pg.locator(".xp-pgrid .r-standard").count() == 24
              and pg.locator(".xp-pgrid .r-control").count() == 3, "the 96-well plate map coloured by role")
        check(pg.inner_text(".xp-question p").startswith("Which samples are inside"), "the question from the sheet")
        check(pg.locator(".xp-prose code.xp-file").count() >= 3, "file names in the sheet are chips")
        check(pg.locator(".xp-seg [role=radio]").count() == 3, "three equal start options")
        check(pg.locator(".xp-start select, .xp-start [name=question]").count() == 1, "no question picker (one select: the workflow)")
        roles = pg.locator(".xp-frow b").all_inner_texts()
        check(roles[:3] == ["Plate reads", "Plate map", "Standards"], f"files by role: {roles}")
        fresh = not call(f"{base}/api/library/experiments/{elisa}")["runs"]
        check(pg.locator(".xp-norun").count() == (1 if fresh else 0), "No analysis yet" if fresh else "its analyses listed")
        shot(pg, "v2-exp-elisa-light.png")
        pg.focus(".xp-conf")
        pg.wait_for_timeout(250)
        tip = pg.locator(".xp-tip")
        check(tip.is_visible() and "Why ELISA: 3 plate files, a plate map naming s1–s8, P1–P15 and Control, and the sheet says ELISA."
              in tip.inner_text(), "the confidence's reasons in plain words, on keyboard focus")
        pg.screenshot(path=str(out / "v2-exp-why-light.png"), clip={"x": 240, "y": 0, "width": 1200, "height": 260})

        # ---------------------------------------------------------------- 2. the assay picker
        pg.click("#xp-assay")
        pop = pg.locator(".ap-pop")
        check(pop.is_visible() and pop.locator(".ap-tile").count() == 16, "the picker lists 16 assays")
        check(pop.locator(".ap-tile.on .ap-name").inner_text() == "ELISA" and pop.locator(".ap-det").count() == 1
              and "ELISA" in pop.locator(".ap-det").locator("xpath=../..").inner_text(), "ELISA is chosen and tagged Detected")
        check(pop.locator("[data-ap-use]").is_disabled(), "Use is off for the assay in use")
        check(pg.evaluate("document.activeElement.dataset.ap") == "elisa", "focus starts on the current assay")
        pg.keyboard.press("ArrowRight")
        check(pg.evaluate("document.activeElement.dataset.ap") == "platereader", "arrows move between tiles")
        pg.keyboard.press("Escape")
        check(pg.locator(".ap-pop").count() == 0 and pg.evaluate("document.activeElement.id") == "xp-assay",
              "Escape closes and returns focus to the chip")
        pg.click("#xp-assay")
        pg.wait_for_timeout(150)
        shot(pg, "v2-exp-assaypicker-light.png", full=False)
        pg.click(".ap-tile[data-ap=flow]")
        check("You chose Flow cytometry. BenchAnalyst detected ELISA" in pg.inner_text(".ap-why"), "the footer explains the change")
        check(pg.inner_text("[data-ap-use]") == "Use Flow cytometry", "Use names the choice")
        pg.click("[data-ap-use]")
        wait_until(pg, "!!document.querySelector('#xp-assay') && document.querySelector('#xp-assay').innerText.trim() === 'Flow cytometry'")
        pg.wait_for_selector("#xp-env .envc-sum span")
        check(call(f"{base}/api/library/experiments/{elisa}/overview")["override"] == "flow", "saved through the assay-override API")
        check("Chosen by you" in pg.inner_text(".xp-conf") and pg.locator(".xp-fact dt").first.inner_text() == "Files",
              "the page reads the files as flow")
        shot(pg, "v2-exp-assay-changed-light.png", full=False)
        pg.click("#xp-assay")
        pg.click(".ap-tile[data-ap=elisa]")
        check("Detected as ELISA with high confidence" in pg.inner_text(".ap-why") or "Why ELISA" in pg.inner_text(".ap-why"),
              "back on the detected assay, the footer says why")
        pg.click("[data-ap-use]")
        wait_until(pg, "!!document.querySelector('#xp-assay') && document.querySelector('#xp-assay').innerText.trim() === 'ELISA'")
        check(call(f"{base}/api/library/experiments/{elisa}/overview")["override"] is None, "restored to the detected assay")

        # ---------------------------------------------------------------- 3. edit and save the sheet
        sheet = project / "02-elisa-softmax" / "experiment.md"
        original = sheet.read_text()
        pg.wait_for_selector("#xp-env .envc-sum span")
        pg.click(".xp-sheet [data-xp=edit-sheet]")
        ta = pg.locator("#xp-sheet-form textarea")
        check(ta.is_visible() and ta.input_value() == original, "Edit sheet shows the raw Markdown")
        ta.fill(original.rstrip() + "\n\nThe plate was read once; no re-reads.\n")
        shot(pg, "v2-exp-sheet-edit-light.png", full=False)
        pg.click("#xp-sheet-form button[type=submit]")
        pg.wait_for_selector(".xp-prose")
        check("The plate was read once; no re-reads." in pg.inner_text(".xp-prose") and
              "no re-reads" in sheet.read_text(), "Save writes the sheet and the page shows it")
        call(f"{base}/api/library/experiments/{elisa}/sheet", {"text": original}, method="PUT")
        check(sheet.read_text() == original, "the original sheet is back")

        # ---------------------------------------------------------------- 4. the environment card, a preview
        open_exp(pg, elisa)
        summ = pg.inner_text("#xp-env .envc-sum")
        check(summ.startswith("Python 3.") and "packages" in summ and "lock " in summ, f"collapsed, one line: {summ!r}")
        pg.click("#xp-env [data-envc-toggle]")
        check(pg.locator("#xp-env .envc-body").is_visible(), "expanded")
        keys = pg.locator("#xp-env .envc-key li span:first-child").all_inner_texts()
        check(keys[:3] == ["numpy", "pandas", "scipy"] or keys[0] in ("scanpy", "anndata", "numpy"),
              f"key analysis packages first: {keys[:6]}")
        n_all = pg.locator("#xp-env .envc-all li").count()
        some = pg.locator("#xp-env .envc-all li span:first-child").nth(4).inner_text()
        pg.fill("#xp-env [data-envc-q]", some)
        shown = pg.locator("#xp-env .envc-all li:not([hidden])").count()
        check(n_all > 20 and 1 <= shown < n_all, f"the searchable list ({n_all} packages, {shown} match {some!r})")
        pg.fill("#xp-env [data-envc-q]", "")
        check("Approved extension packages" in pg.inner_text("#xp-env"), "the approved extensions, apart")
        pg.locator("#xp-env").scroll_into_view_if_needed()
        shot(pg, "v2-exp-env-expanded-light.png")
        pg.click("[data-xp-preview='plate1_layout.csv']")
        pg.wait_for_selector("#xp-pv table")
        check("Plate map" in pg.inner_text("#xp-pv .xp-pv-head"), "a file's preview")
        pg.screenshot(path=str(out / "v2-exp-preview-light.png"))
        pg.keyboard.press("Escape")

        # ---------------------------------------------------------------- 5. start in each mode
        open_exp(pg, elisa)
        pg.click("[data-xp-mode=auto]")
        check("without stopping" in pg.inner_text("#xp-mode-line"), "Auto: one line on what it does")
        pg.click(".xp-go")
        pg.wait_for_url("**/#/run/*/steps")
        rid = pg.url.split("#/run/")[1].split("/")[0]
        check(rid in [r["id"] for r in call(f"{base}/api/library/experiments/{elisa}")["runs"]], "Auto started an analysis of the experiment")
        for _ in range(120):
            st = call(f"{base}/api/runs/{rid}")
            if st["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(0.5)
        meta = json.loads((project / "02-elisa-softmax" / "BenchAnalyst" / "runs" / rid / "meta.json").read_text())
        check(meta["checkpoints"] is False and meta["settings"].get("agent.ask_questions") is False,
              "the Auto run had no checkpoints and asked nothing")
        pg.goto(f"{base}/app/#/run/{rid}/raw")
        pg.wait_for_selector("#rd-env .envc-sum span", timeout=20000)
        pg.click("#rd-env [data-envc-toggle]")
        check("the same as now" in pg.inner_text("#rd-env"), "Raw data: the run's own environment record, the same as now")
        pg.locator("#rd-env").scroll_into_view_if_needed()
        shot(pg, "v2-exp-rawdata-env-light.png", full=False)
        envp = project / "02-elisa-softmax" / "BenchAnalyst" / "runs" / rid / "environment.json"
        rec = json.loads(envp.read_text())
        rec["installed"]["numpy"] = "1.26.4"
        envp.write_text(json.dumps(rec, indent=1))
        pg.reload()
        pg.wait_for_selector("#rd-env .envc-sum span", timeout=20000)
        pg.click("#rd-env [data-envc-toggle]")
        check(pg.locator("#rd-env .envc-body").is_visible() and "numpy 1.26.4 →" in pg.inner_text("#rd-env"),
              "a run recorded with another numpy says how it differs from now")
        pg.locator("#rd-env").scroll_into_view_if_needed()
        shot(pg, "v2-exp-rawdata-env-differs-light.png", full=False)

        open_exp(pg, flow)
        pg.click("[data-xp-mode=assisted]")
        check("stops for you" in pg.inner_text("#xp-mode-line"), "With the AI: one line on what it does")
        pg.click(".xp-go")
        pg.wait_for_url("**/#/run/*/steps")
        fid = pg.url.split("#/run/")[1].split("/")[0]
        check(fid in [r["id"] for r in call(f"{base}/api/library/experiments/{flow}")["runs"]], "With the AI started an analysis")

        open_exp(pg, scrna)
        pg.click("[data-xp-mode=manual]")
        check("You choose each step" in pg.inner_text("#xp-mode-line"), "By hand: one line on what it does")
        check(pg.locator("#xp-wf").is_disabled(), "By hand starts with no workflow")
        pg.click(".xp-go")
        pg.wait_for_url("**/#/run/*/analysis")
        mid = pg.url.split("#/run/")[1].split("/")[0]
        check("steps" in call(f"{base}/api/manual/{mid}"), "By hand opened the bench (an analysis built by hand)")
        check(mid in [r["id"] for r in call(f"{base}/api/library/experiments/{scrna}")["runs"]], "the by-hand analysis belongs to the experiment")
        pg.wait_for_timeout(1200)

        # ---------------------------------------------------------------- 6. other assays, narrow, dark
        open_exp(pg, flow)
        check(pg.locator(".xp-fact dt").all_inner_texts()[:3] == ["Files", "Events", "Panel"], "the flow facts")
        check(pg.locator(".xp-pgrid").count() == 0 and pg.locator(".xp-runlist li").count() >= 1, "no plate map; the analyses listed")
        shot(pg, "v2-exp-flow-light.png")
        open_exp(pg, scrna)
        check(pg.locator(".xp-fact dt").all_inner_texts() == ["Cells", "Genes", "Donors", "Conditions"], "the scRNA facts")
        check("cystic fibrosis (28 donors), normal (8)" in pg.inner_text(".xp-glance"), "conditions with donors per condition")
        shot(pg, "v2-exp-scrna-light.png")
        open_exp(pg, elisa)
        check(pg.locator(".xp-runlist li").count() >= 1, "the ELISA page lists its analysis")
        shot(pg, "v2-exp-elisa-with-run-light.png")
        pg.click(".xp-tabs a[href$='/runs']")
        pg.wait_for_selector(".xp-runs tbody tr")
        check(pg.locator(".xp-runs tbody tr").count() >= 1, "the Analyses tab lists the analyses")
        pg.click(".xp-tabs a[href$='/log']")
        pg.wait_for_selector(".exp-log li")
        check("Analysis started" in pg.inner_text(".exp-log"), "the Log tab shows the experiment's log")
        pg.click(".xp-tabs a[href$='/settings']")
        pg.wait_for_selector("#exp-settings-form")
        check(pg.locator("#exp-settings-form").is_visible(), "the Settings tab shows the experiment's settings")
        pg.context.close()

        pg = page_for(width=1024, height=900)
        open_exp(pg, elisa)
        w = pg.evaluate("document.querySelector('#exp-root').scrollWidth <= document.querySelector('#main').clientWidth")
        check(w, "1024 px: nothing overflows sideways")
        cut = pg.evaluate("[...document.querySelectorAll('.xp-seg button span')].some((s) => s.scrollWidth > s.clientWidth + 1)")
        check(not cut, "1024 px: the three start options are not cut off")
        shot(pg, "v2-exp-elisa-1024-light.png")
        pg.click("#xp-assay")
        shot(pg, "v2-exp-assaypicker-1024-light.png", full=False)
        pg.context.close()

        pg = page_for(scheme="dark")
        open_exp(pg, elisa)
        bg = pg.evaluate("getComputedStyle(document.body).backgroundColor")
        check(bg in ("rgb(11, 23, 38)",), f"dark mode ({bg})")
        shot(pg, "v2-exp-elisa-dark.png")
        pg.click("#xp-assay")
        shot(pg, "v2-exp-assaypicker-dark.png", full=False)
        pg.keyboard.press("Escape")
        open_exp(pg, scrna)
        pg.click("#xp-env [data-envc-toggle]")
        shot(pg, "v2-exp-scrna-dark.png")
        pg.context.close()
        browser.close()

    check(not errors, "no console errors" + ("" if not errors else ": " + " | ".join(errors[:5])))
    print(f"\n{sum(r.startswith('ok') for r in report)} checks passed", flush=True)


if __name__ == "__main__":
    main()
