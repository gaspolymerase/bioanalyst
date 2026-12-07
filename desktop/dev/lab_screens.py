"""Drive the lab views (data library, experiment, review checkpoint, methods, workflows, settings) in a
browser against the demo server, check each does what it should, and screenshot them.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8790 &
    uv run --with playwright python desktop/dev/lab_screens.py --url http://127.0.0.1:8790 --out desktop/screenshots

Uses the installed Google Chrome (channel "chrome"); `--chromium` uses Playwright's own Chromium instead.
Fails if the page logs an error, breaks its Content-Security-Policy, or a view does not show what it should.
"""

import argparse
import json
import re
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def wait_until(fn, t=90, every=0.3):
    t0 = time.time()
    while time.time() - t0 < t:
        got = fn()
        if got:
            return got
        time.sleep(every)
    raise AssertionError("timed out")


def phase2(page, url, out):
    """The redesigned stages (REDESIGN §3-4): the two checkpoints, step cards edited in place, Results, the model
    picker, a live edit with its status card and in-place mark, history, undo, full-page history, the plate map."""
    out.mkdir(parents=True, exist_ok=True)
    shot = lambda name: page.screenshot(path=str(out / f"phase2-{name}.png"))  # noqa: E731
    runs = {r["title"]: r["id"] for r in get(f"{url}/api/runs")["runs"]}

    # checkpoint 1: the agent pre-filled the labels and waits
    lung = runs["Lung T cells, KO vs WT"]
    page.goto(f"{url}/app/#/run/{lung}")
    expect(page.locator(".checkpoint")).to_contain_text("confirm the sample labels", timeout=30000)
    expect(page.locator("#run-tabs a[data-stage='label']")).to_have_class(re.compile("on"))
    expect(page.locator("#labels-table tbody tr")).to_have_count(6)
    expect(page.locator("#label-choice")).to_contain_text("Welch")
    shot("label-checkpoint-light")
    page.click("button[data-act='labels-confirm']")
    wait_until(lambda: (get(f"{url}/api/runs/{lung}").get("review") or {}).get("kind") == "plan", 60)
    # checkpoint 2: the plan as step cards; the CD3 cut edited in place
    page.goto(f"{url}/app/#/run/{lung}/analysis")
    expect(page.locator("#plan-root .step-card")).to_have_count(5, timeout=30000)
    thr = page.locator("input[data-plan-thr='2']")
    thr.fill("430")
    page.check("#adv-toggle")
    expect(page.locator("#plan-root button[data-plan='remove']").first).to_be_visible()
    page.uncheck("#adv-toggle")
    expect(page.locator("#plan-root .stats-choice")).to_contain_text("Welch")
    page.wait_for_timeout(2500)
    shot("plan-checkpoint-light")
    page.click("button[data-act='plan-confirm']")
    wait_until(lambda: get(f"{url}/api/runs/{lung}")["status"] in ("finished", "stopped", "error"), 90)
    assert get(f"{url}/api/runs/{lung}")["status"] == "finished"
    cards = get(f"{url}/api/runs/{lung}/step-cards")["steps"]
    assert any(c["param"] == "CD3 > 430" for c in cards), [c["param"] for c in cards]
    page.goto(f"{url}/app/#/run/{lung}/results")
    expect(page.locator(".stat-card")).to_have_count(6, timeout=30000)
    expect(page.locator(".stats-box")).to_contain_text("Welch")
    expect(page.locator(".key-finding")).to_contain_text("vs")
    page.wait_for_timeout(1200)
    shot("results-stats-light")
    page.goto(f"{url}/app/#/run/{lung}/analysis")
    expect(page.locator("#step-cards .step-card").first).to_be_visible(timeout=30000)
    page.wait_for_timeout(800)
    shot("analysis-light")

    # the compensated CD4 analysis: Raw data, Results, the model picker
    cid = runs["Blood CD4, compensated"]
    key = f"run:{cid}"
    b = get(f"{url}/api/analyses/{key}/versions")["current"]      # versions made earlier in the walk-through
    cid = get(f"{url}/api/analyses/{key}/versions")["run"]        # open the current version
    page.goto(f"{url}/app/#/run/{cid}/raw")
    expect(page.locator(".chan-list")).to_contain_text("FITC-A", timeout=30000)
    shot("raw-flow-light")
    page.goto(f"{url}/app/#/run/{cid}/label")
    expect(page.locator("#labels-table tbody tr")).to_have_count(3, timeout=30000)
    shot("label-light")
    page.goto(f"{url}/app/#/run/{cid}/results")
    expect(page.locator(".stat-card")).to_have_count(3, timeout=30000)
    expect(page.locator(".key-finding")).to_contain_text("of lymph")
    expect(page.locator("#results-root .callout")).to_contain_text("No groups labeled")
    expect(page.locator(".step-strip .strip-card")).to_have_count(4)
    page.wait_for_function("() => { const i = document.querySelector('#figpanel img'); return i && i.complete && i.naturalWidth > 0; }",
                           timeout=30000)
    shot("results-light")
    page.click("button[data-act='model-menu']")
    menu = page.locator("#model-menu")
    for name in ("Claude Code", "Codex", "Local model"):
        expect(menu).to_contain_text(name)
    expect(menu).to_contain_text("never stores API keys")
    shot("model-menu-light")
    page.keyboard.press("Escape")

    def open_history():
        if page.locator("#history-sheet").count() == 0:
            page.click("button[data-act='history-toggle']")
        expect(page.locator("#history-sheet")).to_be_visible()

    def send(text):
        page.fill("#composer-text", text)
        page.click("#composer .send-btn")

    def edit_done(n_turns):
        wait_until(lambda: len([t for t in get(f"{url}/api/analyses/{key}/history")["turns"]
                                if t["kind"] not in ("working", "proposal")]) >= n_turns, 120)
        wait_until(lambda: get(f"{url}/api/analyses/{key}/edit")["current"] is None, 60)

    # a style change, then a question (answer only), then a chart of numbers that are not stored yet
    send("Use the Nature style for the figures")
    expect(page.locator(".status-card")).to_be_visible(timeout=10000)
    edit_done(1)
    send("Why is there no p-value?")
    edit_done(2)
    send("Make a pie chart of CD4+ vs CD4- per sample")
    expect(page.locator(".status-card .proposal")).to_contain_text("CD4", timeout=60000)
    shot("proposal-light")
    page.click("button[data-act='proposal-yes']")
    expect(page.locator("#figpanel .live-mark")).to_be_visible(timeout=60000)
    expect(page.locator("#run-tabs a.editing")).to_have_count(1)
    shot("live-edit-light")
    edit_done(3)
    v = get(f"{url}/api/analyses/{key}/versions")
    new_run = v["run"]
    assert new_run != cid and v["current"] == b + 2, v
    page.wait_for_url(lambda u: new_run in u, timeout=30000)
    expect(page.locator("#figpanel .figcard.is-new")).to_be_visible(timeout=30000)
    expect(page.locator("#figpanel .badge")).to_contain_text("New")
    page.wait_for_function("() => [...document.querySelectorAll('#figpanel img')].every(i => i.complete && i.naturalWidth > 0)",
                           timeout=30000)
    open_history()
    sheet = page.locator("#history-sheet")
    expect(sheet).to_contain_text("Make a pie chart")
    expect(sheet).to_contain_text("Answer only")
    expect(sheet.locator(".cchip.add", has_text="Figures · panel c")).to_have_count(1)
    expect(sheet.locator("button[data-act='undo']")).to_have_count(1)
    page.wait_for_timeout(3300)          # the toast goes away
    shot("history-drawer-light")
    page.click("button[data-ba='before']")
    expect(page.locator("#figpanel .figcard[data-panel='c']")).to_have_count(0, timeout=15000)
    page.click("button[data-ba='after']")
    expect(page.locator("#figpanel .figcard[data-panel='c']")).to_have_count(1, timeout=15000)
    # the suggestion: one sentence and a button; the pie was drawn as asked
    page.click("#history-sheet button[data-suggest-msg]")
    edit_done(4)
    spec = get(f"{url}/api/analyses/{key}/versions/{get(f'{url}/api/analyses/{key}/versions')['current']}")["figure"]
    assert spec["panels"][-1]["chart"] == "stacked" and "value" not in json.dumps(spec["panels"][-1]["series"])
    # undo: the pointer moves back, nothing is deleted
    page.goto(f"{url}/app/#/run/{new_run}/results")
    expect(page.locator(".stat-card").first).to_be_visible(timeout=30000)
    open_history()
    page.click("#history-sheet button[data-act='undo']")
    wait_until(lambda: get(f"{url}/api/analyses/{key}/versions")["current"] == b + 2, 30)
    # full-page history: every turn and version, filter, before / after, restore
    page.goto(f"{url}/app/#/history/{key}")
    expect(page.locator(".ver-list li")).to_have_count(b + 3, timeout=30000)
    page.locator(".ver-list button[data-compare]").first.click()
    expect(page.locator(".ba-grid img").first).to_be_visible(timeout=30000)
    page.wait_for_timeout(800)
    page.wait_for_timeout(2500)
    shot("full-history-light")
    page.check("#hf-changes")
    expect(page.locator(".hs-list.full")).not_to_contain_text("Answer only")
    page.locator(f".ver-list button[data-restore='{b + 3}']").click()
    wait_until(lambda: get(f"{url}/api/analyses/{key}/versions")["current"] == b + 3, 30)

    # a key parameter edited in place on its step card: a new version without the model
    cur = get(f"{url}/api/analyses/{key}/versions")["run"]
    page.goto(f"{url}/app/#/run/{cur}/analysis")
    page.locator("#step-cards button[data-edit-step]").first.click()
    inp = page.locator("#step-cards .sc-param.editing input")
    inp.fill("3.1")
    inp.press("Enter")
    expect(page.locator(".status-card")).to_be_visible(timeout=10000)
    shot("analysis-edit-light")
    wait_until(lambda: get(f"{url}/api/analyses/{key}/versions")["current"] == b + 4, 120)
    v5 = get(f"{url}/api/analyses/{key}/versions")
    assert get(f"{url}/api/runs/{v5['run']}")["meta"]["changes"][0]["threshold"] == 3.1

    # Labeling on a plate assay: paint a group onto wells
    el = runs["IL-6 serum ELISA, plate 3"]
    page.goto(f"{url}/app/#/run/{el}/raw")
    expect(page.locator(".plate .well.std").first).to_be_visible(timeout=30000)
    shot("raw-plate-light")
    page.goto(f"{url}/app/#/run/{el}/label")
    expect(page.locator(".plate.paint")).to_be_visible(timeout=30000)
    page.fill("#paint-new", "treated")
    page.click("button[data-act='paint-add']")
    a, b = page.locator(".plate .well[data-well='C3']"), page.locator(".plate .well[data-well='F5']")
    ba, bb = a.bounding_box(), b.bounding_box()
    page.mouse.move(ba["x"] + ba["width"] / 2, ba["y"] + ba["height"] / 2)
    page.mouse.down()
    page.mouse.move(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2, steps=10)
    page.mouse.up()
    expect(page.locator(".plate .well.grouped").first).to_be_visible()
    assert page.locator("#labels-table input[data-f='group'][value='treated']").count() >= 2
    page.wait_for_timeout(3300)
    shot("label-plate-light")
    page.click("button[data-act='labels-save']")
    expect(page.locator("#run-tabs a[data-stage='results'] .mark.attn")).to_be_visible(timeout=15000)
    # qPCR: the Ct table
    page.goto(f"{url}/app/#/run/{runs['LPS qPCR']}/raw")
    expect(page.locator(".labels-table")).to_contain_text("GAPDH", timeout=30000)
    shot("raw-qpcr-light")
    page.goto(f"{url}/app/#/settings/model")
    expect(page.locator(".provider").first).to_contain_text("Local model", timeout=30000)
    shot("settings-model-light")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8790")
    ap.add_argument("--out", default="desktop/screenshots")
    ap.add_argument("--chromium", action="store_true")
    ap.add_argument("--only-phase2", action="store_true", help="only the redesigned stages, on a fresh demo server")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    runs = {r["title"]: r["id"] for r in get(f"{args.url}/api/runs")["runs"]}
    rid = runs["Spleen T cells, first pass"]
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch() if args.chromium else p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": 1360, "height": 900}, device_scale_factor=2)
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)
        shot = lambda name: page.screenshot(path=str(out / f"{name}.png"))  # noqa: E731
        if args.only_phase2:          # quicker while working on the redesigned stages; the full run covers them too
            phase2(page, args.url, out / "redesign")
            browser.close()
            bad = [e for e in errors if "favicon" not in e and not e.startswith("Failed to load resource")]
            if bad:
                raise SystemExit("page errors:\n" + "\n".join(bad))
            print("phase 2 ok; screenshots in", out / "redesign")
            return

        # projects: the folder is scanned and every experiment identified from its files
        page.goto(f"{args.url}/app/#/projects")
        expect(page.locator(".proj-card")).to_contain_text("Lab share")
        expect(page.locator(".proj-card")).to_contain_text("qPCR")
        shot("23-projects-light")
        page.click(".proj-card")
        table = page.locator(".project-table")
        for name, label in (("2026-11-18 spleen", "Flow cytometry"), ("2026-11-19 qPCR LPS", "qPCR"),
                            ("2026-11-19 viability screen", "Plate reader"), ("2026-11-20 pAKT blot", "Western blot"),
                            ("2026-11-21 GFP RFP imaging", "Immunofluorescence"), ("2026-11-20 serum IL-6", "ELISA")):
            expect(table.locator("tr", has_text=name)).to_contain_text(label)
        expect(table.locator("tr", has_text="2026-11-21 new cohort")).to_contain_text("needs a sheet")
        shot("24-project-light")
        page.click(".project-table a:text-is('2026-11-21 new cohort')")
        expect(page.locator(".detect-box")).to_contain_text("Flow cytometry")
        page.click("button[data-act='use-draft']")
        expect(page.locator("#exp-body textarea.sheet")).to_contain_text("FL1-H", timeout=10000)
        page.select_option("#exp-assay", "ihc")
        expect(page.locator(".detect-box")).to_contain_text("confirmed by you")
        page.click("button[data-act='assay-reset']")
        expect(page.locator(".detect-box")).not_to_contain_text("confirmed by you")
        shot("25-detected-light")
        page.goto(f"{args.url}/app/#/library")
        expect(page.locator("#lib-body")).to_contain_text("Lab share")
        expect(page.locator("#lib-body")).to_contain_text("2026-11-18 spleen")
        expect(page.locator("#lib-body")).to_contain_text("2026-11-20 serum IL-6")
        shot("13-library-light")
        page.fill("#lib-q", "spleen")
        expect(page.locator("table.experiments tbody tr")).to_have_count(1)
        page.click("text=2026-11-18 spleen")
        expect(page.locator("#exp-body")).to_contain_text("Experiment sheet")
        expect(page.locator("#exp-body textarea.sheet")).to_contain_text("Spleen")
        page.select_option("#exp-wf", label="Blood T cells (PI, then CD3) (flow)")
        expect(page.locator("#exp-params")).to_contain_text("T: CD3 >")
        expect(page.locator("#exp-replay")).to_be_visible()
        shot("14-experiment-overview-light")
        page.click("#exp-root nav.tabs >> text=Log")
        expect(page.locator(".exp-log")).to_contain_text("new CD3 antibody lot")
        expect(page.locator(".exp-log")).to_contain_text("Analysis started")
        page.fill("#note-form input", "Re-stained s2 on Friday.")
        page.click("#note-form button")
        expect(page.locator(".exp-log")).to_contain_text("Re-stained s2 on Friday.")
        shot("15-experiment-log-light")
        page.click("#exp-root nav.tabs >> text=Settings")
        expect(page.locator("#exp-settings-form")).to_contain_text("Confirm gates with me")
        page.fill("input[name='scrna.max_pct_mito']", "12.5")
        page.click("#exp-settings-form button.primary")
        expect(page.locator(".setting.pinned")).to_have_count(2)
        shot("16-experiment-settings-light")

        # the review checkpoint
        page.goto(f"{args.url}/app/#/run/{rid}")
        card = page.locator("#run-review .review")
        expect(card).to_contain_text("Check the gating")
        expect(card).to_contain_text("The CD3 valley is shallow")
        expect(card.locator("svg.gate-plot").first).to_be_visible()
        assert card.locator("svg.gate-plot polyline").count() >= 3, "no density curves in the gate plots"
        page.evaluate("document.getElementById('main').scrollTop = 0")
        shot("17-review-gates-light")
        # drag the s2 cut on the T plot: the number box and % of parent follow the line
        thr = card.locator("input.thr[data-gate='T'][data-sample='s2']")
        before, pct0 = thr.input_value(), card.locator(".pct[data-gate='T'][data-sample='s2']").inner_text()
        handle = card.locator(".cut.handle[data-gate='T'][data-sample='s2'] rect")
        handle.scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        box = handle.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(box["x"] + 60, box["y"] + 5, steps=8)
        page.mouse.up()
        assert thr.input_value() != before, "dragging the cut did not move the threshold"
        assert card.locator(".pct[data-gate='T'][data-sample='s2']").inner_text() != pct0, "% of parent did not update"
        shot("17b-review-drag-light")
        thr.fill("600")
        card.locator("input.rename[data-gate='B']").fill("non_T")
        card.locator("input[name='comment']").fill("s2 cut sits in the T population; moved up")
        card.locator("button[data-review='adjust']").click()
        page.wait_for_function(f"""async () => {{ const r = await fetch('/api/runs/{rid}'); const d = await r.json();
            return d.status === 'finished'; }}""", timeout=60000)
        page.goto(f"{args.url}/app/#/run/{rid}/report")
        expect(page.locator(".report")).to_contain_text("Reviewed by the scientist")
        expect(page.locator(".report")).to_contain_text("B -> non_T")
        st = get(f"{args.url}/api/runs/{rid}")
        ch = st["reviews"][0]["response"]["changes"]
        assert ch and ch[0]["gate"] == "T" and ch[0]["threshold"]["s2"] == 600, ch
        # final figures: the Figures editor (the page at its journal width, panels drawn from the stored results)
        page.goto(f"{args.url}/app/#/run/{rid}/final")
        expect(page.locator(".fe-page")).to_be_visible(timeout=60000)
        expect(page.locator(".fe-layers")).to_contain_text("Gating strategy")
        shot("21-final-figures-light")
        page.locator('[data-fe="select-panel"]').last.click()
        page.fill("[data-fe-in='add-title']", "T cells in spleen")
        page.press("[data-fe-in='add-title']", "Enter")
        expect(page.locator(".fe-page")).to_contain_text("T cells in spleen", timeout=60000)
        page.locator(".fe-canvas").click(position={"x": 6, "y": 6})
        page.select_option("#fe-style select[name='palette']", "grayscale")
        page.click("#fe-style button.primary")
        expect(page.locator("#fe-style select[name='palette']")).to_have_value("grayscale", timeout=60000)
        shot("26-composite-light")
        # 2-D gate: drag a polygon corner on the scatter plot -> a new version with the new polygon
        cid = runs["Blood CD4, compensated"]
        page.goto(f"{args.url}/app/#/run/{cid}/analysis")
        page.click("button[data-act=\'adjust-gates\']")
        sc = page.locator("#gate-editor .scatter-plot").first
        expect(sc).to_be_visible(timeout=60000)
        vtx = sc.locator("circle.vtx").nth(1)
        box = vtx.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(box["x"] - 80, box["y"] + 60, steps=8)
        page.mouse.up()
        expect(page.locator("#gate-editor .edited").first).to_have_text("changed")
        expect(page.locator("#gate-editor .pct[data-gate='lymph']").first).to_contain_text("≈")
        sc.scroll_into_view_if_needed()
        shot("29-gate2d-light")
        page.click("button[data-act='make-regate']")
        page.wait_for_url(lambda u: "/run/" in u and cid not in u)
        v3 = page.url.split("/run/")[1].split("/")[0]
        for _ in range(150):
            st3 = get(f"{args.url}/api/runs/{v3}")
            if st3["status"] in ("stopped", "error") or (st3["status"] == "finished" and "changes" in (st3["meta"] or {})):
                break
            time.sleep(0.4)
        assert st3["status"] == "finished" and st3["meta"]["changes"][0]["gate"] == "lymph" \
            and st3["meta"]["changes"][0]["polygon"], st3["meta"]
        expect(page.locator("#run-body")).to_contain_text("lymph: new polygon", timeout=30000)
        # plate reader: the agent waits at its review card; exclude a well and switch to the absolute IC50
        runs = {r["title"]: r["id"] for r in get(f"{args.url}/api/runs")["runs"]}
        pr = runs["Viability, waiting for review"]
        for _ in range(100):
            if get(f"{args.url}/api/runs/{pr}").get("review"):
                break
            time.sleep(0.3)
        page.goto(f"{args.url}/app/#/run/{pr}/steps")
        expect(page.locator("#run-review .rc-heat").first).to_be_visible(timeout=30000)
        page.locator("#run-review .rc-well").nth(13).click()
        expect(page.locator("#run-review .rc-excl").first).to_contain_text("Excluded")
        page.check("#run-review .rc-ic50[value='absolute']")
        shot("30-plate-review-light")
        page.click("#run-review button[data-review='adjust']")
        for _ in range(150):
            st = get(f"{args.url}/api/runs/{pr}")
            if st["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(0.3)
        assert st["status"] == "finished", st.get("error")
        rv = st["reviews"][0]
        assert rv["response"]["ic50"] == "absolute" and rv["response"]["exclude_wells"], rv["response"]

        def adjust_and_check(title, act, kind_prefix, shot_name):
            rid = runs[title]
            page.goto(f"{args.url}/app/#/run/{rid}/analysis")
            page.click("button[data-act=\'adjust-any\']")
            expect(page.locator("#adjust-editor .rc-card").first).to_be_visible(timeout=90000)
            act()
            shot(shot_name)
            page.click("button[data-act='make-adjust']")
            page.wait_for_url(lambda u: "/run/" in u and rid not in u)
            nid = page.url.split("/run/")[1].split("/")[0]
            for _ in range(200):
                s2 = get(f"{args.url}/api/runs/{nid}")
                if s2["status"] in ("stopped", "error") or (s2["status"] == "finished" and "changes" in (s2["meta"] or {})):
                    break
                time.sleep(0.4)
            assert s2["status"] == "finished" and any(c["kind"].startswith(kind_prefix) for c in s2["meta"]["changes"]), s2["meta"]
            assert not s2["meta"]["errors"], s2["meta"]["errors"]

        def qpcr_act():
            chip = page.locator("#adjust-editor .rc-chip.prop").first
            chip.click()
            expect(chip).to_have_class(re.compile("off"))
        adjust_and_check("LPS qPCR", qpcr_act, "qpcr_exclude", "31-qpcr-adjust-light")

        def blot_act():
            band = page.locator("#adjust-editor .rc-band-r").nth(2)
            band.scroll_into_view_if_needed()
            bb = band.bounding_box()
            page.mouse.move(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
            page.mouse.down()
            page.mouse.move(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2 + 12, steps=6)
            page.mouse.up()
        adjust_and_check("pAKT blot, total protein", blot_act, "blot_bands", "32-blot-adjust-light")

        def cells_act():
            cut = page.locator("#adjust-editor .rc-cut rect").first
            cut.scroll_into_view_if_needed()
            bb = cut.bounding_box()
            page.mouse.move(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
            page.mouse.down()
            page.mouse.move(bb["x"] + 60, bb["y"] + bb["height"] / 2, steps=6)
            page.mouse.up()
            expect(page.locator("#adjust-editor .rc-pct").first).to_contain_text("≈")
        adjust_and_check("FKHR translocation", cells_act, "cells_threshold", "33-cells-adjust-light")

        # steering: a message to the agent while it works reaches it before its next step
        cohort = get(f"{args.url}/api/runs/{runs['Ifng KO cohort 1']}")["meta"]["data_dir"]
        req = urllib.request.Request(f"{args.url}/api/runs/local", method="POST", headers={"Content-Type": "application/json"},
                                     data=json.dumps({"paths": [str(Path(cohort).parent / "steer")], "title": "Thymus, steered"}).encode())
        with urllib.request.urlopen(req) as r:
            sid = json.load(r)["id"]
        page.goto(f"{args.url}/app/#/run/{sid}/steps")
        expect(page.locator("#composer[data-mode='steer']")).to_be_visible(timeout=30000)
        page.fill("#composer-text", "t1 is the control; report % of live")
        shot("28-steer-light")
        page.click("#composer .send-btn")
        expect(page.locator(".steps li.say.you")).to_contain_text("t1 is the control", timeout=30000)
        for _ in range(150):
            if get(f"{args.url}/api/runs/{sid}")["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(0.4)
        assert get(f"{args.url}/api/runs/{sid}")["status"] == "finished"
        expect(page.locator("#composer[data-mode='steer']")).to_have_count(0, timeout=10000)
        page.goto(f"{args.url}/app/#/run/{sid}/report")
        expect(page.locator("#run-body")).to_contain_text("Instructions from the scientist during the analysis", timeout=30000)
        # a figure across the project's analyses
        page.goto(f"{args.url}/app/#/projects")
        page.click(".proj-card")
        page.click("button[data-act='proj-fig-load']")
        picks = page.locator("#proj-figure input[data-panel]")
        expect(picks.first).to_be_visible(timeout=60000)
        picks.nth(0).check()
        picks.nth(1).check()
        expect(page.locator("#proj-figure label.proj-fig-pick[data-letter='B']")).to_have_count(1)
        page.click("button[data-act='proj-fig-make']")
        expect(page.locator("#pf-out img.composite-img")).to_be_visible(timeout=60000)
        page.wait_for_function("() => { const i = document.querySelector('#pf-out img'); return i && i.complete && i.naturalWidth > 0; }")
        page.locator("#proj-figure").scroll_into_view_if_needed()
        shot("27-project-figure-light")
        # adjust the gates of the finished analysis -> a new version without the model
        page.goto(f"{args.url}/app/#/run/{rid}/analysis")
        page.click("button[data-act=\'adjust-gates\']")
        expect(page.locator("#gate-editor svg.gate-plot").first).to_be_visible(timeout=60000)
        page.fill("#gate-editor input.thr[data-gate='T'][data-sample='s1']", "620")
        shot("22-adjust-gates-light")
        page.click("button[data-act='make-regate']")
        page.wait_for_url("**/report")
        v2 = page.url.split("/run/")[1].split("/")[0]
        for _ in range(150):
            if get(f"{args.url}/api/runs/{v2}")["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(0.2)
        page.goto(f"{args.url}/app/#/run/{v2}/report")
        expect(page.locator(".report")).to_contain_text("New version")
        expect(page.locator("#run-meta")).to_contain_text("New version of")
        # revise with the agent (the demo's scripted model redoes the analysis)
        page.goto(f"{args.url}/app/#/run/{rid}/analysis")
        page.click("button[data-act='revise']")
        page.fill("#revise-form textarea", "Report B cells too.")
        page.click("#revise-form button.primary")
        page.wait_for_url("**/steps")
        page.goto(f"{args.url}/app/#/run/{rid}/methods")
        expect(page.locator("#methods-root")).to_contain_text("Flow cytometry")
        expect(page.locator("#methods-root")).to_contain_text("reviewed by the investigator")
        shot("18-methods-light")
        page.goto(f"{args.url}/app/#/run/{rid}/analysis")
        page.click("button[data-act='save-workflow']")
        page.fill("#wfe-save-form input[name='name']", "Spleen T cells")          # workflows.js
        page.click("#wfe-save-form button.primary")
        expect(page.locator("#backend-banner")).to_contain_text("Saved workflow")

        page.goto(f"{args.url}/app/#/workflows")
        expect(page.locator("#wfl-body .wfe-item")).to_have_count(2)
        page.click("#wfl-body .wfe-item:has-text('Spleen T cells')")
        expect(page.locator("#wfe-steps")).to_contain_text("Gate T inside live")
        shot("19-workflow-light")
        page.goto(f"{args.url}/app/#/settings/analysis")
        expect(page.locator("#st-pane")).to_contain_text("Maximum mitochondrial %")
        shot("20-lab-settings-light")

        # replay a workflow on a new experiment, from the experiment page
        page.goto(f"{args.url}/app/#/library")
        page.fill("#lib-q", "")
        page.click("#lib-body a:text-is('2026-11-21 new cohort')")
        page.click("#xp-start-form .xp-more summary")      # More options on the start card (experiment.js)
        page.select_option("#xp-wf", label="Blood T cells (PI, then CD3) (flow)")
        page.check("#xp-start-form input[name='replay']")
        page.click("#xp-start-form .xp-go")
        page.wait_for_url("**/steps")
        new_id = page.url.split("/run/")[1].split("/")[0]
        for _ in range(100):
            if get(f"{args.url}/api/runs/{new_id}")["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(0.2)
        page.goto(f"{args.url}/app/#/run/{new_id}/report")
        expect(page.locator(".report")).to_contain_text("applied without the model")

        phase2(page, args.url, out / "redesign")

        page.emulate_media(color_scheme="dark")
        page.goto(f"{args.url}/app/#/library")
        expect(page.locator("#lib-body")).to_contain_text("Lab share")
        shot("13-library-dark")
        runs = {r["title"]: r["id"] for r in get(f"{args.url}/api/runs")["runs"]}
        cur = get(f"{args.url}/api/analyses/run:{runs['Blood CD4, compensated']}/versions")["run"]
        page.goto(f"{args.url}/app/#/run/{cur}/results")
        expect(page.locator(".key-finding")).to_be_visible(timeout=30000)
        page.wait_for_timeout(1500)
        page.screenshot(path=str(out / "redesign" / "phase2-results-dark.png"))
        page.goto(f"{args.url}/app/#/run/{runs['Lung T cells, KO vs WT']}/analysis")
        expect(page.locator("#step-cards .step-card").first).to_be_visible(timeout=30000)
        page.wait_for_timeout(800)
        page.screenshot(path=str(out / "redesign" / "phase2-analysis-dark.png"))
        browser.close()
    # failed requests are judged by their URL (the browser's own favicon request is expected to 404);
    # the console's generic "Failed to load resource" line has no URL and is covered by that
    bad = [e for e in errors if "favicon" not in e and not e.startswith("Failed to load resource")]
    if bad:
        raise SystemExit("page errors:\n" + "\n".join(bad))
    print("lab views ok; screenshots in", out)


if __name__ == "__main__":
    main()
