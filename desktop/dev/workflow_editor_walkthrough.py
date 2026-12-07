"""Walk through the workflow editor (workflows.js, web_workflows.py) and "save this setup as a workflow" (start.js) in
Chromium against a running demo server (no model), check each step reached the server, and take the screenshots
(scale 2: light, dark, a phone).

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-wf --port 8807 &
    cd /tmp && uv run --no-project --with playwright python <repo>/project/desktop/dev/workflow_editor_walkthrough.py \
        --url http://127.0.0.1:8807 --out <repo>/project/desktop/screenshots/redesign

(Run uv from outside the project with --no-project, so it does not sync the project's environment.)

1. "Ifng KO cohort 1" (a finished flow analysis, its figures in Compact format and Tol muted): the header's ⋯ menu ›
   Save as workflow… › saved, Open the workflow.
2. The editor: rename it, move "Gate B" above "Gate T" (the arrow) and back down by dragging, try to leave out the dead-
   cell gate (kept: the live population needs it, and the page says so), set the T-cell threshold default to 450, a
   default question, a sample column "sex"; a threshold "abc" is refused on Save (said under its row), 450 saved: the
   history shows the edit. Restore it (the in-app dialog), then undo the restore. "Replace from an analysis…" lists
   the flow analyses; the lymph node analysis's page (layout flow B) replaces the figure page.
3. Duplicate it; the copy is deleted again through the in-app confirmation. The Workflows list shows each workflow's
   assay, steps, question, figure page and last update.
4. A new analysis from the start sheet with it: the chip shows its question and figure page on hover; Start; the run's
   header shows the question and the workflow.
5. The start sheet of the ELISA plate: a question, "Save as workflow…", the lab's settings pinned: a workflow with no
   steps yet. Its first run (started through the API without the checkpoints, as the demo's script has none) finishes,
   and the keep card offers to save that analysis's steps into it.
Fails on any console error.
"""

import argparse
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

SOURCE = "Ifng KO cohort 1"
EIGHT = "Ifng KO lymph node T cells"
NAME = "Blood T cells, cohort 1"
RENAMED = "Blood T cells (PI, then CD3), edited"
QUESTION = "Do T-cell percentages differ between wild type and knockout?"
SETUP = "IL-6 ELISA setup"


def call(url, body=None, method=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"},
                                 method=method or ("POST" if body is not None else "GET"))
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8807")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    base, out = args.url, Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    home = Path(call(f"{base}/api/config")["home"])
    data = home / "demo-data"
    runs = {x["title"]: x["id"] for x in call(f"{base}/api/runs")["runs"]}
    src = runs[SOURCE]
    errors, report = [], []

    def check(ok, what):
        report.append(("ok  " if ok else "FAIL") + " " + what)
        print(report[-1], flush=True)
        assert ok, what

    def wf_get(slug):
        return call(f"{base}/api/workflows/{slug}")

    # a re-run on the same demo starts from the same place
    for w in call(f"{base}/api/workflows")["workflows"]:
        if w["name"] != "Blood T cells (PI, then CD3)":
            call(f"{base}/api/workflows/{w['slug']}", method="DELETE")
    ed = call(f"{base}/api/runs/{src}/figure-editor")["edits"]
    call(f"{base}/api/runs/{src}/figure-edits", {"edits": {**ed, "palette": "muted", "preset": "nature"},
                                                 "summary": "the lab's look"}, method="PUT")
    eight = runs[EIGHT]                         # another flow analysis with a figure page of its own: a layout
    call(f"{base}/api/runs/{eight}/figure-layout", {"layout": "flow_b"})
    ed = call(f"{base}/api/runs/{eight}/figure-editor")["edits"]
    call(f"{base}/api/runs/{eight}/figure-edits", {"edits": {**ed, "preset": "nature", "palette": "tol_bright"},
                                                   "summary": "a page for the workflow"}, method="PUT")

    with sync_playwright() as p:
        browser = p.chromium.launch()

        def page(theme="light", w=1440, h=1000, **kw):
            ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, color_scheme=theme, **kw)
            ctx.add_init_script(f"try {{ localStorage.setItem('ba.theme', JSON.stringify('{theme}')); "
                                "localStorage.removeItem('ba.keep.pending') } catch (e) {}")
            pg = ctx.new_page()
            pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e} (after: {report[-1] if report else 'start'})"))
            return pg

        def shot(pg, name, top=None):
            if top:
                pg.locator(top).first.evaluate("el => el.scrollIntoView({block: 'start'})")
            expect(pg.locator("#backend-banner")).to_be_hidden(timeout=9000)     # a toast gone first
            pg.wait_for_timeout(450)
            pg.screenshot(path=str(out / name))

        def steps_text(pg):
            return pg.locator(".wfe-step-text").evaluate_all("els => els.map(e => e.value)")

        # ------------------------------------------------------------ 1. Save as workflow… from the header menu
        pg = page()
        pg.goto(f"{base}/app/#/run/{src}/results")
        menu = pg.locator("[data-wfe-menu='run']")
        expect(menu).to_be_visible(timeout=30000)
        menu.click()
        expect(pg.locator("#wfe-run-menu [data-wfe-item='save-workflow']")).to_be_focused()
        check(pg.locator("#wfe-run-menu").inner_text().startswith("Save as workflow…"),
              "the analysis header's ⋯ menu offers Save as workflow… (on Results, not only in the Steps view)")
        shot(pg, "workflow-menu-light.png")
        pg.locator("#wfe-run-menu [data-wfe-item='save-workflow']").click()
        form = pg.locator("#wfe-save-form")
        expect(form).to_be_visible()
        form.locator("input[name='name']").fill(NAME)
        form.locator("input[name='description']").fill("Dead cells on PI, T cells on CD3 within live")
        form.locator("button.primary").click()
        saved = pg.locator(".wfe-saved")
        expect(saved).to_contain_text(f"Saved as the workflow {NAME}", timeout=20000)
        slug = next(w["slug"] for w in call(f"{base}/api/workflows")["workflows"] if w["name"] == NAME)
        wf = wf_get(slug)
        check(len(wf["steps"]) == 6 and "Tol muted" in (wf["figure_page"] or {}).get("summary", ""),
              f"saved: {len(wf['steps'])} steps, figure page “{wf['figure_page']['summary']}”")
        saved.locator("a", has_text="Open the workflow").click()

        # ------------------------------------------------------------ 2. the editor
        expect(pg.locator("#wfe-root")).to_be_visible(timeout=20000)
        before = steps_text(pg)
        t_i = next(i for i, s in enumerate(before) if s.startswith("Gate T"))
        b_i = next(i for i, s in enumerate(before) if s.startswith("Gate B"))
        check(b_i == t_i + 1, f"steps: {', '.join(s.split(':')[0] for s in before)}")
        pg.locator("#wfe-name").fill(RENAMED)
        expect(pg.locator("#wfe-bar")).to_contain_text("1 unsaved change")
        # move Gate B up with its arrow (keyboard users), then down again by dragging, then up again
        pg.locator(f"[data-wfe='up'][data-i='{b_i}']").click()
        now = steps_text(pg)
        check(now[t_i].startswith("Gate B") and now[b_i].startswith("Gate T"), "the up arrow moves Gate B above Gate T")
        expect(pg.locator(f"[data-wfe='up'][data-i='{t_i}']")).to_be_focused()
        pg.locator(f".wfe-step[data-k='{t_i}'] .wfe-grip").drag_to(pg.locator(f".wfe-step[data-k='{b_i}']"),
                                                                     target_position={"x": 40, "y": 40})
        now = steps_text(pg)
        check(now[t_i].startswith("Gate T") and now[b_i].startswith("Gate B"), "dragging Gate B below Gate T puts it back")
        pg.locator(f".wfe-step[data-k='{b_i}'] .wfe-step-text").focus()
        pg.keyboard.press("Alt+ArrowUp")
        now = steps_text(pg)
        check(now[t_i].startswith("Gate B"), "Alt+↑ in a step's text moves it up too")
        # leaving out the dead-cell gate is refused: the page says why and keeps the step
        dead = next(i for i, s in enumerate(now) if s.startswith("Gate dead"))
        pg.locator(f"[data-wfe='remove-step'][data-i='{dead}']").click()
        note = pg.locator(f".wfe-step[data-k='{dead}'] .wfe-err")
        expect(note).to_contain_text("a replay without the model needs it", timeout=10000)
        check("“Define live” uses dead" in note.inner_text() and steps_text(pg) == now,
              f"leaving out the dead-cell gate is refused and the step kept: “{note.inner_text()}”")
        # a threshold default, the question, a sample column
        key = next(q["key"] for q in wf["parameters"] if q["key"].startswith("gate:T:"))
        pg.locator(f"[data-param='{key}']").fill("450")
        pg.locator("#wfe-q").fill(QUESTION)
        pg.locator("#wfe-add-col input").fill("sex")
        pg.locator("#wfe-add-col button").click()
        expect(pg.locator("[data-col='1']")).to_have_value("sex")
        expect(pg.locator("#wfe-bar")).to_contain_text("5 unsaved changes")
        shot(pg, "workflow-editor-light.png", top="#wfe-root")
        pg.locator("#wfe-sec-params").scroll_into_view_if_needed()
        shot(pg, "workflow-editor-params-light.png", top="#wfe-sec-params")
        # the server checks each value: a threshold “abc” is refused, said under its row, and nothing is saved
        pg.locator(f"[data-param='{key}']").fill("abc")
        pg.locator("[data-wfe='save']").click()
        err = pg.locator(f"[data-row='param:{key}'] .wfe-err")
        expect(err).to_contain_text("a number, or auto", timeout=10000)
        check(wf_get(slug)["name"] == NAME, f"a threshold “abc” is refused on the server, nothing saved: “{err.inner_text()}”")
        pg.locator(f"[data-param='{key}']").fill("450")
        expect(err).to_have_count(0)
        pg.locator("[data-wfe='save']").click()
        expect(pg.locator("#wfe-bar")).to_be_hidden(timeout=15000)
        wf = wf_get(slug)
        p450 = next(q for q in wf["parameters"] if q["key"] == key)["value"]
        check(wf["name"] == RENAMED and wf["question"] == QUESTION and p450 == 450.0
              and wf["sheet_columns"] == ["genotype", "sex"] and wf["steps"][t_i].startswith("Gate B"),
              "saved: the name, the order, the T threshold 450, the question and the column “sex” reached the server")
        first = pg.locator(".wfe-hist").first
        check("Renamed" in first.inner_text() and "450" in first.inner_text() and first.locator("[data-wfe='restore']").count() == 1,
              f"the history shows the edit: {' / '.join(first.locator('.wfe-hist-what li').all_inner_texts())}")
        # restore it (the app's own dialog), then restore the restore
        first.locator("[data-wfe='restore']").click()
        dlg = pg.locator(".wfe-dialog")
        expect(dlg).to_be_visible()
        check("Restore an earlier version?" in dlg.inner_text(), "Restore asks in the app's own dialog")
        shot(pg, "workflow-restore-light.png")
        dlg.locator("[data-dlg='ok']").click()
        expect(pg.locator("#wfe-name")).to_have_value(NAME, timeout=15000)
        wf = wf_get(slug)
        check(wf["question"] is None and wf["history"][0]["parts"] == ["restore"], f"restored: “{wf['history'][0]['words']}”")
        pg.locator(".wfe-hist").first.locator("[data-wfe='restore']").click()
        pg.locator(".wfe-dialog [data-dlg='ok']").click()
        expect(pg.locator("#wfe-name")).to_have_value(RENAMED, timeout=15000)
        wf = wf_get(slug)
        check(wf["question"] == QUESTION and wf["history"][0]["words"].startswith("Undid the restore"),
              f"the restore undone the same way: “{wf['history'][0]['words']}”, the edits back")
        # the figure page: Replace from an analysis… lists the flow analyses with their pages; the lymph node page
        pg.locator("[data-wfe='replace-page']").click()
        dlg = pg.locator(".wfe-dialog")
        expect(dlg.locator(".wfe-pick-row").first).to_be_visible(timeout=15000)
        check(dlg.locator(".wfe-pick-row:not(.off)").count() >= 2 and SOURCE in dlg.inner_text(),
              f"Replace from an analysis… lists {dlg.locator('.wfe-pick-row').count()} flow analyses, those with a page of their own selectable")
        dlg.locator(".wfe-pick-row", has_text=EIGHT).locator("input").check()
        shot(pg, "workflow-replace-light.png")
        dlg.locator("[data-dlg='ok']").click()
        expect(pg.locator("#wfe-sec-figure .wfe-fig-text")).to_contain_text("Layout flow B", timeout=20000)
        page_sum = wf_get(slug)["figure_page"]["summary"]
        check(page_sum.startswith("Layout flow B") and pg.locator("#wfe-sec-figure svg.wfe-thumb text").count() >= 3,
              f"the figure page replaced from {EIGHT}: “{page_sum}”, its thumbnail drawn from the layout")
        shot(pg, "workflow-history-light.png", top="#wfe-sec-figure")

        # ------------------------------------------------------------ 3. duplicate, delete, the list
        pg.locator("[data-wfe='duplicate']").click()
        expect(pg.locator("#wfe-name")).to_have_value(f"{RENAMED} (copy)", timeout=15000)
        copy = pg.evaluate("document.querySelector('#wfe-root').dataset.slug")
        check(wf_get(copy)["question"] == QUESTION and wf_get(copy)["history"][0]["parts"] == ["duplicate"],
              f"duplicated as “{RENAMED} (copy)”, with a history of its own")
        pg.locator("[data-wfe='delete']").click()
        dlg = pg.locator(".wfe-dialog")
        expect(dlg).to_contain_text("Delete")
        dlg.locator("[data-dlg='ok']").click()
        expect(pg.locator("#wfl-root .wfe-item").first).to_be_visible(timeout=15000)
        try:
            wf_get(copy)
            gone = False
        except urllib.error.HTTPError:
            gone = True
        check(gone, "the copy deleted after the in-app confirmation")
        item = pg.locator(f".wfe-item[data-wf='{slug}']")
        txt = item.inner_text()
        check(QUESTION in txt and "6 steps" in txt and "Layout flow B" in txt and "Flow cytometry" in txt and "Updated" in txt,
              "the Workflows list shows the assay, steps, question, figure page and last update")
        shot(pg, "workflow-list-light.png")

        # ------------------------------------------------------------ 4. a new analysis from the start sheet with it
        lung = data / "lung"
        pg.goto(f"{base}/app/#/new")
        expect(pg.locator("#new-form")).to_be_visible(timeout=10000)
        pg.locator("#f-title").fill("Lung T cells, with the workflow")
        pg.locator("#new-form input[type=file]").set_input_files(sorted(str(x) for x in lung.iterdir() if x.is_file()))
        chip = pg.locator(f"#ss-dialog .ss-wf[data-ss-wf='{slug}']")
        expect(chip).to_be_visible(timeout=20000)
        chip.hover()
        info = pg.locator("#ss-wf-info")
        expect(info).to_contain_text(QUESTION)
        check("Layout flow B" in info.inner_text() and "6 steps" in info.inner_text(),
              "the workflow chip shows its question and figure page on hover")
        shot(pg, "workflow-start-chip-light.png")
        chip.focus()
        expect(info).to_contain_text(QUESTION)
        chip.click()
        pg.locator("#ss-dialog [data-ss='start']").click()
        focus = pg.locator("#run-focus .run-focus")
        expect(focus).to_contain_text(QUESTION, timeout=20000)
        check(RENAMED in focus.inner_text(), f"the run's header shows the question and the workflow: “{focus.inner_text()}”")
        rid = pg.url.split("#/run/")[1].split("/")[0]
        st = call(f"{base}/api/runs/{rid}")
        check(st["focus"]["question"] == QUESTION and st["focus"]["workflow_slug"] == slug,
              "the run records the workflow's question as its focus")
        shot(pg, "workflow-run-header-light.png")

        # ------------------------------------------------------------ 5. save this setup (ELISA), its first run
        elisa = data / "elisa"
        lab0 = call(f"{base}/api/settings")["lab"]
        call(f"{base}/api/settings", {"values": {**lab0, "elisa.units": "pg/mL"}}, method="PUT")
        pg.goto(f"{base}/app/#/new")
        expect(pg.locator("#new-form")).to_be_visible(timeout=10000)
        pg.locator("#f-title").fill("")
        pg.locator("#new-form input[type=file]").set_input_files(sorted(str(x) for x in elisa.iterdir()
                                                                       if x.is_file() and x.suffix in (".csv", ".md")))
        expect(pg.locator("#ss-dialog .ss-opt").first).to_be_visible(timeout=20000)
        check("ELISA" in pg.locator("#ss-dialog .ss-line").inner_text(), "the start sheet reads an ELISA plate")
        pg.locator("#ss-dialog .ss-opt").nth(1).click()
        q2 = pg.locator("#ss-dialog .ss-opt.on").inner_text()
        pg.locator("#ss-dialog [data-ss='save-setup']").click()
        panel = pg.locator("#ss-dialog .ss-save")
        expect(panel).to_be_visible()
        pg.locator("#ss-save-name").fill(SETUP)
        pg.locator("#ss-save-pin").check()
        check(q2 in panel.inner_text() and "Steps come from the first analysis run with it" in panel.inner_text(),
              "Save as workflow… says what is kept: the assay, the question, the sheet; steps from the first run")
        shot(pg, "workflow-setup-light.png")
        panel.locator("[data-ss='save-confirm']").click()
        expect(pg.locator("#ss-dialog .ss-saved")).to_contain_text(SETUP, timeout=15000)
        s_slug = next(w["slug"] for w in call(f"{base}/api/workflows")["workflows"] if w["name"] == SETUP)
        sw = wf_get(s_slug)
        call(f"{base}/api/settings", {"values": lab0}, method="PUT")
        check(sw["steps"] == [] and sw["steps_pending"] and sw["assays"] == ["elisa"] and sw["question"] == q2
              and "IL-6" in sw["sheet_template"] and sw["settings"].get("elisa.units") == "pg/mL",
              "saved without running: ELISA, the question, the sheet template, the lab's ELISA units pinned, no steps")
        check(pg.locator(f"#ss-dialog .ss-wf[data-ss-wf='{s_slug}']").count() == 1, "the new workflow is a chip on the sheet")
        pg.locator("#ss-dialog .ss-saved a").click()
        expect(pg.locator("#wfe-root .wfe-pending")).to_contain_text("Steps come from the first analysis run with it",
                                                                      timeout=15000)
        check(pg.locator("#ss-dialog").count() == 0, "Open it goes to the workflow page, which says where its steps come from")
        shot(pg, "workflow-setup-editor-light.png", top="#wfe-root")
        # its first run (through the API: the demo's ELISA script has no checkpoints) offers to keep its steps
        det = call(f"{base}/api/setup/stage", {"paths": [str(elisa)]})
        run2 = call(f"{base}/api/setup/{det['token']}/start", {"workflow": s_slug, "title": "IL-6 plate, from the setup",
                                                              "checkpoints": False})["id"]
        t0 = time.time()
        while time.time() - t0 < 120 and call(f"{base}/api/runs/{run2}")["status"] not in ("finished", "stopped", "error"):
            time.sleep(0.4)
        check(call(f"{base}/api/runs/{run2}")["status"] == "finished", "the first run of the setup finished")
        pg.goto(f"{base}/app/#/run/{run2}/results")
        card = pg.locator("#keep-card")
        expect(card).to_contain_text(f"Save this analysis's steps into workflow “{SETUP}”", timeout=20000)
        shot(pg, "workflow-steps-offer-light.png")
        card.locator("button", has_text="Save this analysis's steps").click()
        expect(card).to_contain_text("Workflow updated", timeout=30000)
        sw = wf_get(s_slug)
        n = len(sw["steps"])
        check(n and not sw["steps_pending"] and sw["question"] == q2,
              f"the keep card saved the run's {n} step{'s' if n != 1 else ''} into “{SETUP}” (its question kept)")
        pg.close()

        # ------------------------------------------------------------ dark and a phone
        dk = page("dark")
        dk.goto(f"{base}/app/#/workflows/{slug}")
        expect(dk.locator("#wfe-root")).to_be_visible(timeout=20000)
        dk.locator("#wfe-q").fill(QUESTION + " And B cells?")
        shot(dk, "workflow-editor-dark.png", top="#wfe-root")
        dk.locator("[data-wfe='discard']").click()
        dk.goto(f"{base}/app/#/workflows")
        expect(dk.locator(".wfe-item").first).to_be_visible(timeout=20000)
        shot(dk, "workflow-list-dark.png")
        dk.close()
        ph = page(w=390, h=844, is_mobile=True, has_touch=True)
        ph.goto(f"{base}/app/#/workflows/{slug}")
        expect(ph.locator("#wfe-root")).to_be_visible(timeout=20000)
        check(ph.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "no horizontal page scroll on a phone")
        ph.locator(f"[data-wfe='down'][data-i='{t_i}']").tap()
        expect(ph.locator("#wfe-bar")).to_be_visible()
        shot(ph, "workflow-editor-phone.png", top="#wfe-sec-steps")
        ph.goto(f"{base}/app/#/workflows")
        expect(ph.locator(".wfe-item").first).to_be_visible(timeout=20000)
        shot(ph, "workflow-list-phone.png")
        ph.close()
        browser.close()
    check(not errors, f"no console errors ({errors[:3]})")
    print("\n".join(report))


if __name__ == "__main__":
    main()
