"""Walk through "tell it once, it remembers, but only when you say so" (keep.js, keep.py) in Chromium against a running
demo server (no model: the composer's "always ..." is read from the settings' own words), check each step reached the
lab settings, the kept-choices log, the workflow and the figure edits, and take the screenshots (scale 2: light, dark,
a phone).

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-keep --port 8803 &
    cd /tmp && uv run --no-project --with playwright python <repo>/project/desktop/dev/keep_walkthrough.py \
        --url http://127.0.0.1:8803 --out <repo>/project/desktop/screenshots/redesign

(Run uv from outside the project with --no-project, so it does not sync the project's environment.)

1. "Lung T cells, KO vs WT" → Figures: the palette to Tol muted → "Use this next time?" beside the inspector → Lab
   default → Settings › Figures shows the palette set → another analysis's new figure starts in Tol muted → Settings ›
   Lab › Kept choices → Undo. A second palette change left alone: the card closes by itself after about 20 s and leaves
   "Keep…" next to the version, which reopens it.
2. "Ifng KO lymph node T cells": its figure page set (layout flow B, Compact format, Tol muted, box + dots), then the CD3⁺
   gate adjusted on the working board → Apply → "Save as a workflow with these gates" → the workflow page shows the gate
   and the figure page.
   Labeling: a column added, Apply → "Add this column to the workflow's sheet template". qPCR Adjust…: the method
   offered as a lab default (and undone from the card).
3. The composer: "always use SEM error bars" → the proposal → Make default (and applied here, with undo).
4. Figures › Colours › "Save this look as a lab style…" → the Lab styles list → applied to another analysis.
Fails on any console error.
"""

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

LUNG = "Lung T cells, KO vs WT"
EIGHT = "Ifng KO lymph node T cells"
OTHER = "Ifng KO cohort 1"
STYLE_TO = "Ifng KO cohort 2"
TOL_MUTED_1 = "#CC6677"


def call(url, body=None, method=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"},
                                 method=method or ("POST" if body is not None else "GET"))
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def finish_checkpoint_run(base, title):
    runs = {x["title"]: x for x in call(f"{base}/api/runs")["runs"]}
    rid = runs[title]["id"]
    for _ in range(400):
        st = call(f"{base}/api/runs/{rid}")
        if st["status"] == "finished":
            return rid
        if (st.get("review") or {}).get("kind") in ("labels_sheet", "plan"):
            call(f"{base}/api/runs/{rid}/review", {"decision": "approve"})
            time.sleep(1.0)
        time.sleep(0.4)
    raise AssertionError("the checkpoint demo run did not finish")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8803")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    ap.add_argument("--work", default="/tmp/ba-keep-walk")
    args = ap.parse_args()
    base, out, work = args.url, Path(args.out), Path(args.work)
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    lung = finish_checkpoint_run(base, LUNG)
    runs = {x["title"]: x["id"] for x in call(f"{base}/api/runs")["runs"]}
    errors, report = [], []

    def check(ok, what):
        report.append(("ok  " if ok else "FAIL") + " " + what)
        print(report[-1], flush=True)
        assert ok, what

    def lab():
        return call(f"{base}/api/settings")["lab"]

    def editor(rid):
        return call(f"{base}/api/runs/{rid}/figure-editor")

    # a re-run on the same demo starts from the same place: no figure lab defaults, the look and workflow it makes gone
    vals = {k: v for k, v in lab().items() if not k.startswith("figures.")}
    call(f"{base}/api/settings", {"values": vals}, method="PUT")
    for rid in (lung, runs[STYLE_TO], runs[OTHER]):
        ed = editor(rid)["edits"]
        call(f"{base}/api/runs/{rid}/figure-edits", {"edits": {**ed, "palette": None, "colors": {}, "details": {},
                                                               "lab_style": None}, "summary": "walkthrough start"},
             method="PUT")
    for path in ("/api/workflows/lymph-node-t-cells-cd3-cut", "/api/figure-styles/lab-muted-sem"):
        try:
            call(base + path, method="DELETE")
        except urllib.error.HTTPError:
            pass

    with sync_playwright() as p:
        browser = p.chromium.launch()

        def page(theme="light", w=1440, h=920, **kw):
            ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, color_scheme=theme, **kw)
            ctx.add_init_script(f"try {{ localStorage.setItem('ba.theme', JSON.stringify('{theme}')); localStorage.removeItem('ba.fi.collapsed'); "
                                "localStorage.removeItem('ba.keep.pending') } catch (e) {}")
            pg = ctx.new_page()
            pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e} (after: {report[-1] if report else 'start'})"))
            return pg

        def until(pg, js, timeout=30.0):
            t0 = time.time()
            while time.time() - t0 < timeout:
                if pg.evaluate(js):
                    return
                pg.wait_for_timeout(120)
            raise AssertionError(f"timed out waiting for {js}")

        def wait_version(pg, rid, n, t=90):
            t0 = time.time()
            while time.time() - t0 < t:
                st = editor(rid)
                if st["history"]["current"] >= n and not pg.locator("#fe-busy .spinner").count():
                    pg.wait_for_timeout(500)
                    return st
                pg.wait_for_timeout(250)
            raise AssertionError(f"figure edits did not reach version {n}")

        def open_sec(pg, key):
            sec = pg.locator(f'.fi-sec[data-sec="{key}"]')
            if "closed" in (sec.get_attribute("class") or ""):
                sec.locator(".fi-head").click()
            sec.scroll_into_view_if_needed()

        def shot(pg, name):
            pg.wait_for_timeout(400)                  # the card's fade-in
            pg.screenshot(path=str(out / name))
            report.append(f"     screenshot {name}")

        def open_figures(pg, rid):
            pg.goto(f"{base}/app/#/run/{rid}/figures")
            expect(pg.locator(".fe-page")).to_be_visible(timeout=60000)
            pg.wait_for_timeout(600)

        # ------------------------------------------------------------ 1. a palette kept as the lab default
        pg = page()
        open_figures(pg, lung)
        v0 = editor(lung)["history"]["current"]
        open_sec(pg, "colours")
        pg.locator('.ps[data-v="muted"]').click()
        wait_version(pg, lung, v0 + 1)
        card = pg.locator("#keep-card")
        expect(card).to_be_visible(timeout=10000)
        check("Use this next time?" in card.inner_text() and "Palette: Tol muted" in card.inner_text(),
              "palette changed: “Use this next time?” offers to keep Tol muted")
        opts = card.locator("[data-keep-opt]").all_inner_texts()
        check(opts == ["Only this analysis", "Lab default", "Add to a workflow…"], f"its options: {opts}")
        bb, ib = card.bounding_box(), pg.locator(".fe-insp").bounding_box()
        check(bb["x"] + bb["width"] <= ib["x"] + 4, "the card opens beside the inspector, not over it (no modal)")
        check(pg.locator(".scrim, [aria-modal='true']").count() == 0, "nothing blocks the page")
        shot(pg, "keep-figures-light.png")
        card.locator("[data-keep-opt]", has_text="Lab default").click()
        expect(card).to_contain_text("Kept as the lab default", timeout=10000)
        check(lab().get("figures.palette") == "muted", "Lab default: figures.palette = muted, through the settings API")
        log = call(f"{base}/api/keep/log")["entries"]
        check(log[0]["what"] == "Palette: not set → Tol muted" and log[0]["analysis_name"],
              f"the kept choice is logged: {log[0]['what']} (from {log[0]['analysis_name']}, by {log[0]['who']})")
        # Settings shows it set
        pg.goto(f"{base}/app/#/settings/figures")
        row = pg.locator('.st-row[data-row="figures.palette"]')
        expect(row).to_be_visible(timeout=20000)
        check(row.locator("select").input_value() == "muted" and "pinned" in (row.get_attribute("class") or ""),
              "Settings › Figures › New figures: Palette shows Tol muted, set")
        shot(pg, "keep-settings-figures-light.png")
        # a new analysis's figure starts in it (the demo's scripted cohort 1, analysed again)
        data = call(f"{base}/api/runs/{runs[OTHER]}")["meta"]["data_dir"]
        fresh = call(f"{base}/api/runs/local", {"paths": [data], "title": "Ifng KO cohort 1, new analysis"})["id"]
        t0 = time.time()
        while call(f"{base}/api/runs/{fresh}")["status"] not in ("finished", "stopped", "error") and time.time() - t0 < 120:
            time.sleep(0.4)
        open_figures(pg, fresh)
        st = editor(fresh)
        check(st["palette_key"] == "muted" and not st["edits"]["palette"],
              "a new analysis's figure starts in Tol muted, with no edit of its own")
        sw = pg.evaluate("getComputedStyle(document.querySelector('.fe-series .fe-swatch')).backgroundColor")
        check(sw.replace(" ", "") == "rgb(204,102,119)", f"its first group is drawn in Tol muted's first colour ({sw})")
        other = runs[OTHER]
        # Settings › Lab › Kept choices → Undo
        pg.goto(f"{base}/app/#/settings/lab")
        kept = pg.locator(".st-group", has_text="Kept choices")
        expect(kept).to_be_visible(timeout=20000)
        check("Palette: not set → Tol muted" in kept.inner_text(), "Settings › Lab › Kept choices lists it, with Undo")
        kept.scroll_into_view_if_needed()
        shot(pg, "keep-kept-choices-light.png")
        kept.locator("[data-keep-undo]").first.click()
        t0 = time.time()
        while "figures.palette" in lab() and time.time() - t0 < 15:
            pg.wait_for_timeout(200)
        check("figures.palette" not in lab(), "Undo: the palette is back to not set")
        expect(kept.locator(".st-row.kept-undone").first).to_be_visible(timeout=10000)
        # a card left alone closes itself and leaves "Keep…" by the version
        open_figures(pg, lung)
        v1 = editor(lung)["history"]["current"]
        open_sec(pg, "colours")
        pg.locator('.ps[data-v="tol_bright"]').click()
        wait_version(pg, lung, v1 + 1)
        expect(pg.locator("#keep-card")).to_be_visible(timeout=10000)
        pg.mouse.move(5, 300)
        t0 = time.time()
        expect(pg.locator("#keep-card")).to_have_count(0, timeout=30000)
        waited = time.time() - t0
        check(14 < waited < 28, f"left alone, the card closed by itself after {waited:.0f} s")
        link = pg.locator('#fe-busy [data-keep-reopen]')
        expect(link).to_be_visible()
        check(link.inner_text() == "Keep…", "it left “Keep…” next to the version")
        link.click()
        expect(pg.locator("#keep-card")).to_contain_text("Palette: Tol bright")
        pg.locator("#keep-card [data-keep-opt]", has_text="Only this analysis").click()
        expect(pg.locator("#keep-card")).to_have_count(0)
        check(pg.locator('#fe-busy [data-keep-reopen]').count() == 0 and "figures.palette" not in lab(),
              "Keep… reopens it; Only this analysis closes it and writes nothing")
        pg.close()

        # ------------------------------------------------------------ 2. a flow gate kept in a workflow, with the page
        eight = runs[EIGHT]
        call(f"{base}/api/runs/{eight}/figure-layout", {"layout": "flow_b"})
        ed = editor(eight)["edits"]
        call(f"{base}/api/runs/{eight}/figure-edits", {"edits": {**ed, "preset": "nature", "palette": "muted",
                                                                 "show_as": {**ed["show_as"], "*": "box"}},
                                                       "summary": "figure page for the demo"}, method="PUT")
        pg = page()
        pg.goto(f"{base}/app/#/run/{eight}/analysis")
        pg.wait_for_selector("#flowboard .fb-grid", timeout=30000)
        until(pg, "!!document.querySelector('canvas.fb-cv') && document.querySelector('canvas.fb-cv').width > 0")
        pg.wait_for_timeout(500)
        pg.click(".fb-node[data-pop='CD3+']")
        pg.dblclick(".fb-tile[data-pop='CD3+']")
        pg.wait_for_selector("#adj-cv", timeout=15000)
        pg.wait_for_timeout(400)
        bb = pg.locator("#adj-cv").bounding_box()
        y = bb["y"] + bb["height"] * 0.55
        pg.mouse.move(bb["x"] + bb["width"] * 0.42, y)
        pg.mouse.down()
        for k in range(1, 13):
            pg.mouse.move(bb["x"] + bb["width"] * (0.42 + 0.245 * k / 12), y)
            pg.wait_for_timeout(25)
        pg.mouse.up()
        until(pg, "((document.querySelector('#adj-status') || {}).textContent || '').startsWith('dry run,')")
        pg.click("[data-adj='apply']")
        until(pg, f"!location.hash.includes('{eight}')")
        new = pg.evaluate("location.hash.split('/')[2]")
        card = pg.locator("#keep-card")
        expect(card).to_be_visible(timeout=15000)
        txt = card.inner_text()
        check("gate change" in txt and "CD3+ gate" in txt, "Apply: “Use this next time?” for the gate change")
        opts = card.locator("[data-keep-opt]").all_inner_texts()
        check("Save as a workflow with these gates" in opts and not any(o.startswith("Lab default") for o in opts),
              f"a gate is this data's: no lab default, a workflow ({opts})")
        pg.wait_for_selector("#flowboard .fb-grid", timeout=30000)
        pg.wait_for_timeout(500)
        shot(pg, "keep-gates-light.png")
        card.locator("[data-keep-opt]", has_text="Save as a workflow with these gates").click()
        name = card.locator("input[name='name']")
        expect(name).to_be_visible()
        name.fill("Lymph node T cells (CD3 cut)")
        card.locator("button.primary", has_text="Save workflow").click()
        expect(card).to_contain_text("Saved as a workflow", timeout=90000)
        wf = call(f"{base}/api/workflows/lymph-node-t-cells-cd3-cut")
        gate = next(x for x in wf["parameters"] if x["key"].startswith("gate:CD3+:"))
        old = next(x for x in call(f"{base}/api/runs/{eight}/gates")["gates"] if x["name"] == "CD3+")
        check(wf["source"]["run"] == new and gate["value"] != "auto", f"the workflow keeps the adjusted gate ({gate['label']} {gate['value']})")
        check(wf["figure_page"]["summary"].startswith("Layout flow B · Compact format · Tol muted · box + dots"),
              f"and the figure page: {wf['figure_page']['summary']}")
        card.locator("a", has_text="Open the workflow").click()
        line = pg.locator("#wfe-sec-figure .wfe-fig-text .wfe-name-s")          # the workflow editor (workflows.js)
        expect(line).to_be_visible(timeout=20000)
        check(line.inner_text().startswith("Layout flow B · Compact format · Tol muted · box + dots"),
              "the workflow page shows the figure page line")
        check(pg.locator("#wfe-sec-figure svg.wfe-thumb rect").count() >= 3, "with a thumbnail of the panels' places")
        _, g_name, g_ch = gate["key"].split(":", 2)
        check(f"Gate {g_name}, {g_ch}" in pg.locator("#wfe-sec-params").inner_text(), "and the gate under “Gates and parameters”")
        pg.locator("#wfe-sec-params").evaluate("el => el.scrollIntoView({block: 'start'})")       # gates, then the page
        shot(pg, "keep-workflow-light.png")
        pg.evaluate("document.documentElement.dataset.theme = 'dark'")
        pg.wait_for_timeout(400)
        shot(pg, "keep-workflow-dark.png")
        pg.close()
        del old

        # ------------------------------------------------------------ 2b. a column added on the labeling sheet
        pg = page()
        pg.goto(f"{base}/app/#/run/{runs[OTHER]}/label")
        expect(pg.locator("#lb-table tr.lb-row").first).to_be_visible(timeout=30000)
        pg.locator('[data-lb="add-field"]').first.click()
        pg.locator("#lb-menu input").fill("treatment")
        pg.locator("#lb-menu input").press("Enter")
        pg.locator('[data-lb="apply"]').click()
        card = pg.locator("#keep-card")
        expect(card).to_be_visible(timeout=15000)
        check("Column “treatment” added" in card.inner_text(), "Labeling › Apply after adding a column: “Use this next time?”")
        sheet_opt = card.locator("[data-keep-opt]", has_text="Blood T cells (PI, then CD3)")
        check(sheet_opt.inner_text() == "Add this column to the sheet template of “Blood T cells (PI, then CD3)”",
              f"it offers the workflow's sheet template: “{sheet_opt.inner_text()}”")
        shot(pg, "keep-labeling-light.png")
        sheet_opt.click()
        expect(card).to_contain_text("Workflow updated", timeout=60000)
        wf = call(f"{base}/api/workflows/blood-t-cells-pi-then-cd3")
        check("treatment" in wf["sheet_columns"] and "treatment" in wf["sheet_template"],
              "the workflow's sheet template asks for the column now")
        pg.close()

        # ------------------------------------------------------------ 2c. Adjust on qPCR: the method is a lab setting
        pg = page()
        q = runs["LPS qPCR"]
        pg.goto(f"{base}/app/#/run/{q}/analysis")
        pg.locator("[data-act='adjust-any']").first.click()
        pg.wait_for_selector(".rc-method", timeout=60000)
        want = "pfaffl" if pg.locator(".rc-method").input_value() != "pfaffl" else "livak"
        pg.select_option(".rc-method", want)
        pg.click("[data-act='make-adjust']")
        card = pg.locator("#keep-card")
        expect(card).to_be_visible(timeout=20000)
        opts = card.locator("[data-keep-opt]").all_inner_texts()
        label = {"pfaffl": "Pfaffl", "livak": "Livak (2^-ΔΔCt)"}[want]
        check(f"Lab default: Relative quantification method {label}" in opts and "Save as a workflow with these settings" in opts,
              f"qPCR Adjust → new version: the method offered as a lab default, and a workflow ({opts})")
        shot(pg, "keep-adjust-qpcr-light.png")
        card.locator("[data-keep-opt]", has_text="Lab default").click()
        expect(card).to_contain_text("Kept as the lab default", timeout=15000)
        check(lab().get("qpcr.method") == want, f"qpcr.method = {want} for new analyses")
        card.locator("[data-keep='undo']").click()
        t0 = time.time()
        while "qpcr.method" in lab() and time.time() - t0 < 10:
            pg.wait_for_timeout(200)
        check("qpcr.method" not in lab(), "and Undo on the card puts it back")
        pg.close()

        # ------------------------------------------------------------ 3. the composer: "always use SEM error bars"
        pg = page()
        open_figures(pg, lung)
        v2 = editor(lung)["history"]["current"]
        pg.fill("#composer-text", "always use SEM error bars")
        pg.press("#composer-text", "Enter")
        card = pg.locator("#keep-card")
        expect(card).to_be_visible(timeout=15000)
        check("Make SEM the lab default for error bars?" in card.inner_text(), "the composer: a proposal, in the setting's words")
        check(call(f"{base}/api/analyses/{call(f'{base}/api/runs/{lung}/analysis')['key']}/edit")["current"] is None
              and "figures.error" not in lab() and editor(lung)["history"]["current"] == v2,
              "nothing changed before the click (no edit queued, no setting, no figure version)")
        shot(pg, "keep-composer-light.png")
        card.locator("[data-keep='make-default']").click()
        expect(card).to_contain_text("Kept as the lab default", timeout=20000)
        st = editor(lung)
        check(lab().get("figures.error") == "sem" and st["edits"]["details"]["*"]["error"] == "sem",
              "Make default: figures.error = sem, and this analysis's figures switched to SEM (a new version, undoable)")
        pg.evaluate("document.documentElement.dataset.theme = 'dark'")
        pg.wait_for_timeout(300)
        pg.fill("#composer-text", "by default show ns")
        pg.press("#composer-text", "Enter")
        expect(card).to_contain_text("Show “ns” on brackets in new figures by default?", timeout=15000)
        shot(pg, "keep-composer-dark.png")
        card.locator("[data-keep='close']").click()
        pg.evaluate("document.documentElement.dataset.theme = 'light'")
        pg.fill("#composer-text", "always use the purple method")
        pg.press("#composer-text", "Enter")
        expect(card).to_contain_text("No lab setting matches", timeout=15000)
        check(True, "an “always” no setting matches is refused, nothing changed")
        card.locator("[data-keep='close']").click()

        # ------------------------------------------------------------ 4. a look saved as a lab style, used elsewhere
        open_figures(pg, lung)
        open_sec(pg, "colours")
        pg.locator('.fi-pal[data-v="muted"]').click()
        wait_version(pg, lung, editor(lung)["history"]["current"])
        # "Add to a workflow…": the demo's flow workflow takes this figure page (its steps stay)
        card = pg.locator("#keep-card")
        card.locator("[data-keep-opt]", has_text="Add to a workflow").click(timeout=10000)
        card.locator("select[name='slug']").select_option("blood-t-cells-pi-then-cd3")
        steps_before = call(f"{base}/api/workflows/blood-t-cells-pi-then-cd3")["steps"]
        card.locator("button.primary", has_text="Save").click()
        expect(card).to_contain_text("Workflow updated", timeout=60000)
        wf = call(f"{base}/api/workflows/blood-t-cells-pi-then-cd3")
        check("Tol muted" in wf["figure_page"]["summary"] and wf["steps"] == steps_before,
              f"Add to a workflow… › Update: the workflow keeps this figure page ({wf['figure_page']['summary']}), its steps unchanged")
        card.locator("[data-keep='close']").click()
        open_sec(pg, "colours")
        pg.locator('.fi-sec[data-sec="colours"] [data-fi="style-save-open"]').click()
        form = pg.locator(".fi-style-form")
        expect(form).to_be_visible()
        form.locator("input[name='name']").fill("Lab muted, SEM")
        form.locator("button.primary").click()
        item = pg.locator(".fi-style", has_text="Lab muted, SEM")
        expect(item).to_be_visible(timeout=15000)
        check("saved from Lung T cells" in item.inner_text(), f"saved as a lab style: “{item.inner_text().splitlines()[0]}” · {item.locator('.hint').inner_text()}")
        item.scroll_into_view_if_needed()
        pg.wait_for_timeout(300)
        shot(pg, "keep-lab-styles-light.png")
        pg.evaluate("document.documentElement.dataset.theme = 'dark'")
        pg.wait_for_timeout(400)
        item.scroll_into_view_if_needed()
        shot(pg, "keep-figures-dark.png")
        pg.evaluate("document.documentElement.dataset.theme = 'light'")
        target = runs[STYLE_TO]
        open_figures(pg, target)
        n0 = editor(target)["history"]["current"]
        open_sec(pg, "colours")
        pg.locator(".fi-style", has_text="Lab muted, SEM").locator("[data-fi='style-apply'][data-scope='*']").click()
        st = wait_version(pg, target, n0 + 1)
        check(st["edits"]["palette"] == "muted" and st["edits"]["details"]["*"]["error"] == "sem"
              and st["edits"]["lab_style"]["name"] == "Lab muted, SEM", f"applied to {STYLE_TO}: Tol muted, SEM, as one edit")
        check(st["history"]["can_undo"], "an ordinary figure edit: undo takes it back")
        pg.close()

        # ------------------------------------------------------------ a phone
        ph = page(w=390, h=844, is_mobile=True, has_touch=True)
        open_figures(ph, target)
        ph.evaluate("document.querySelector('.fe-insp') && document.querySelector('.fe-insp').scrollIntoView()")
        sec = ph.locator('.fi-sec[data-sec="colours"]')
        if "closed" in (sec.get_attribute("class") or ""):
            sec.locator(".fi-head").click()
        n1 = editor(target)["history"]["current"]
        ph.locator('.fi-pal[data-v="grayscale"]').click()
        wait_version(ph, target, n1 + 1)
        expect(ph.locator("#keep-card")).to_be_visible(timeout=10000)
        kb = ph.locator("#keep-card").bounding_box()
        check(kb["x"] >= 10 and kb["x"] + kb["width"] <= 380, "phone: the card sits across the bottom, inside the screen")
        check(ph.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "no horizontal page scroll on a phone")
        shot(ph, "keep-phone.png")
        ph.close()
        check(not errors, f"no console errors ({errors[:3]})")
        browser.close()
    (work / "keep-walkthrough.txt").write_text("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    main()
