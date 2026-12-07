"""Walk through the Labeling sheet with its assistant (redesign 3C) and the start sheet of a new analysis (4A) in
Chromium against a running demo server, check each step reached the server, and screenshot it (light, dark, phone).

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8794 &
    uv run --no-project --with playwright python desktop/dev/setup_walkthrough.py --url http://127.0.0.1:8794 \
        --out desktop/screenshots/redesign

(--no-project: without it, uv run inside project/ syncs the package into .venv as an editable install of this
checkout, which repoints a shared venv.)

Labeling (LPS qPCR, 8 samples): add a genotype column, select 4 rows with click and shift-click, bulk-set genotype =
WT, apply (a new version); write a correction to the assistant, see the proposed cells highlighted (old struck
through), accept (another version, logged as the assistant's). Raw data and Labeling show only this analysis's files
and samples. New analysis: choose the lung files, the start sheet shows what was detected, the groups and the
suggested questions; pick one, start; the run's header shows the question and the agent stops at the Labeling
checkpoint, where the same sheet is shown. Fails on any console error.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ANALYSIS = "LPS qPCR"


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8794")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    ap.add_argument("--data", default=None, help="the demo server's demo-data folder (default: from /api/config)")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    home = Path(get(f"{args.url}/api/config")["home"])
    data = Path(args.data) if args.data else home / "demo-data"
    runs = {x["title"]: x["id"] for x in get(f"{args.url}/api/runs")["runs"]}
    rid = runs[ANALYSIS]
    errors, report = [], []

    def check(ok, what):
        report.append(("ok  " if ok else "FAIL") + " " + what)
        assert ok, what

    def shot(pg, name, top=None):
        if top:                                   # frame the stage from this element down
            pg.locator(top).first.evaluate("el => el.scrollIntoView({block: 'start'})")
        pg.wait_for_timeout(450)
        pg.screenshot(path=str(out / f"setup-{name}.png"))

    def theme(pg, name):
        pg.evaluate(f"localStorage.setItem('ba.theme', JSON.stringify('{name}'))")
        pg.reload()

    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 1280}, device_scale_factor=2)
        pg = ctx.new_page()
        pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
        pg.on("pageerror", lambda e: errors.append(str(e)))
        app = f"{args.url}/app/"
        key = get(f"{args.url}/api/runs/{rid}/analysis")["key"]
        v_start = get(f"{args.url}/api/analyses/{key}/versions")["current"]

        # 0. scoping: Raw data lists only this analysis's files, Labeling only its samples
        pg.goto(f"{app}#/run/{rid}/raw")
        expect(pg.locator("#raw-root .file-row").first).to_be_visible(timeout=20000)
        files = pg.locator("#raw-root .fname").all_inner_texts()
        want = [f["name"] for f in get(f"{args.url}/api/runs/{rid}/inputs")["files"]]
        check(files == want and "results.csv" in files and not any("BenchAnalyst" in f for f in files),
              f"Raw data shows only this analysis's files: {files}")

        # 1. the sheet: 8 samples, the agent's labels marked as suggested
        pg.goto(f"{app}#/run/{rid}/label")
        expect(pg.locator("#lb-table tr.lb-row")).to_have_count(8, timeout=20000)
        samples = pg.locator("#lb-table tr.lb-row").evaluate_all("rs => rs.map(r => r.dataset.s)")
        check(samples == ["C01", "C02", "C03", "C04", "T01", "T02", "T03", "T04"], f"Labeling shows its 8 samples: {samples}")
        check(pg.locator(".lb-cell.sugg").count() == 8, "the agent's treatment labels are marked as suggested")
        # add a column
        pg.locator("#lb-toolbar [data-lb='add-field']").click()
        pg.locator("#lb-menu input").fill("genotype")
        pg.locator("#lb-menu button[type=submit]").click()
        expect(pg.locator("#lb-table thead [data-lb-head='genotype']")).to_be_visible()
        # select 4 rows: click, then shift-click
        pg.locator("#lb-table tr.lb-row[data-s='C01'] .lb-sname").click()
        pg.locator("#lb-table tr.lb-row[data-s='C04'] .lb-sname").click(modifiers=["Shift"])
        expect(pg.locator("#lb-table tr.lb-row.on")).to_have_count(4)
        expect(pg.locator("#lb-bulk .lb-nsel")).to_have_text("4 selected")
        pg.locator("#lb-bf").select_option("genotype")
        pg.locator("#lb-bv").fill("WT")
        pg.locator("#lb-bulk [data-lb='set']").click()
        expect(pg.locator(".lb-cell.pending")).to_have_count(4)
        check(pg.locator(".lb-cell.pending .lb-new").first.inner_text() == "WT", "bulk set shows the pending value")
        shot(pg, "labeling-bulk-light", top="#lb-toolbar")
        pg.locator("#lb-bulk [data-lb='apply']").click()
        expect(pg.locator(".lb-cell.pending")).to_have_count(0, timeout=15000)
        vs = get(f"{args.url}/api/analyses/{key}/versions")
        check(vs["current"] == v_start + 1, f"apply made a new version ({vs['current']})")
        v = get(f"{args.url}/api/analyses/{key}/versions/{vs['current']}")
        check(all(v["labels"][s]["fields"]["genotype"] == "WT" for s in ("C01", "C02", "C03", "C04"))
              and "genotype" not in v["labels"]["T01"].get("fields", {}), "the version holds the bulk-set labels")
        check(v["stale"] == ["analysis", "results", "figures"], "later stages are marked for a re-run")
        expect(pg.locator("#lb-head .callout")).to_contain_text("re-run")
        # 2. the assistant: a correction in words, the proposed cells highlighted, accept
        pg.locator("#lb-ask-text").fill("T01 and T02 are WT too, the plate map is misleading")
        pg.locator("#lb-ask-text").press("Enter")
        expect(pg.locator(".lb-cell.proposed")).to_have_count(2, timeout=15000)
        check(pg.locator(".lb-cell.proposed .lb-new").all_inner_texts() == ["WT", "WT"], "the proposal highlights T01, T02 → WT")
        check("simple rules" in pg.locator("#lb-msgs").inner_text(), "the reply says it was read with simple rules (no model)")
        check(get(f"{args.url}/api/analyses/{key}/versions")["current"] == v_start + 1, "nothing changed before Accept")
        shot(pg, "labeling-light", top="#lb-toolbar")
        pg.locator("#lb-msgs [data-lb='accept']").click()
        expect(pg.locator(".lb-cell.proposed")).to_have_count(0, timeout=15000)
        vs = get(f"{args.url}/api/analyses/{key}/versions")
        v = get(f"{args.url}/api/analyses/{key}/versions/{vs['current']}")
        check(vs["current"] == v_start + 2 and v["labels"]["T02"]["fields"]["genotype"] == "WT",
              "accepting made a version with the assistant's change")
        log = get(f"{args.url}/api/runs/{rid}/sheet")["edits"]
        check(log[0]["via"] == ["assistant:rules"] and log[0]["who"], f"the edit log records who and how: {log[0]['via']}")
        # select all where genotype = WT from the column menu; group by genotype
        pg.locator("#lb-table thead [data-lb-head='genotype']").click()
        pg.locator("#lb-menu [data-lb-selwhere='WT']").click()
        expect(pg.locator("#lb-table tr.lb-row.on")).to_have_count(6)
        pg.locator("#lb-groupby").select_option("genotype")
        expect(pg.locator("#lb-table tr.lb-grp")).to_have_count(2)
        pg.locator("#lb-log summary").click()
        shot(pg, "labeling-grouped-light", top="#lb-toolbar")
        pg.locator("#lb-bulk [data-lb='sel-none']").click()
        pg.locator("#lb-groupby").select_option("")

        # dark theme and phone
        theme(pg, "dark")
        expect(pg.locator("#lb-table tr.lb-row").first).to_be_visible(timeout=20000)
        pg.locator("#lb-table tr.lb-row[data-s='T03'] .lb-sname").click()
        pg.locator("#lb-table tr.lb-row[data-s='T04'] .lb-sname").click(modifiers=["Shift"])
        pg.locator("#lb-ask-text").fill("set genotype of T03 and T04 to KO")
        pg.locator("#lb-ask-text").press("Enter")
        expect(pg.locator(".lb-cell.proposed")).to_have_count(2, timeout=15000)
        shot(pg, "labeling-dark", top="#lb-toolbar")
        pg.locator("#lb-msgs [data-lb='undo']").click()
        expect(pg.locator(".lb-cell.proposed")).to_have_count(0)
        theme(pg, "light")
        phone = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        pp = phone.new_page()
        pp.on("console", lambda m: m.type == "error" and errors.append(m.text))
        pp.on("pageerror", lambda e: errors.append(str(e)))
        pp.goto(f"{app}#/run/{rid}/label")
        expect(pp.locator("#lb-table tr.lb-row").first).to_be_visible(timeout=20000)
        pp.locator("#lb-table tr.lb-row[data-s='C01'] input[type=checkbox]").tap()
        pp.locator("#lb-table tr.lb-row[data-s='C02'] input[type=checkbox]").tap()
        expect(pp.locator("#lb-bulk .lb-nsel")).to_have_text("2 selected")
        over = pp.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check(over <= 1, f"no sideways page scroll on a phone ({over}px)")
        pp.locator("#lb-toolbar").evaluate("el => el.scrollIntoView({block: 'start'})")
        pp.wait_for_timeout(400)
        pp.screenshot(path=str(out / "setup-labeling-phone.png"))
        phone.close()

        # 3. a new analysis: the start sheet
        lung = data / "lung"
        pg.goto(f"{app}#/new")
        expect(pg.locator("#new-form")).to_be_visible(timeout=10000)
        pg.locator("#f-title").fill("Lung T cells, from the start sheet")
        pg.locator("#new-form input[type=file]").set_input_files(sorted(str(x) for x in lung.iterdir() if x.is_file()))
        expect(pg.locator("#ss-dialog .ss-opt").first).to_be_visible(timeout=20000)
        line = pg.locator("#ss-dialog .ss-line").inner_text()
        check("6 FCS files" in line and "Flow cytometry" in line and "2 groups" in line, f"what was detected: {line}")
        opts = pg.locator("#ss-dialog .ss-opt").all_inner_texts()
        check(3 <= len(opts) <= 4 and "wild type" in opts[0] and "T-cell" in opts[0], f"suggested questions: {opts}")
        check(pg.locator("#ss-dialog .ss-wf").count() >= 1, "saved workflows are offered as chips")
        pg.locator("#ss-dialog .ss-opt").nth(0).click()
        shot(pg, "start-light")
        q = opts[0]
        pg.locator("#ss-dialog [data-ss='start']").click()
        expect(pg.locator("#run-focus .run-focus")).to_contain_text(q, timeout=20000)
        new_id = pg.url.split("#/run/")[1].split("/")[0]
        st = get(f"{args.url}/api/runs/{new_id}")
        check(st["focus"]["question"] == q, "the run records the question (the unit tests check the agent's prompt)")
        t0 = time.time()
        while time.time() - t0 < 30 and (get(f"{args.url}/api/runs/{new_id}").get("review") or {}).get("kind") != "labels_sheet":
            time.sleep(0.3)
        pg.goto(f"{app}#/run/{new_id}/label")
        expect(pg.locator("#lb-table tr.lb-row")).to_have_count(6, timeout=20000)
        check(pg.locator(".checkpoint").count() == 1 and pg.locator("[data-lb='confirm']").count() == 1,
              "the Labeling checkpoint shows the sheet with Confirm")
        shot(pg, "start-run-focus-light")
        # the dark start sheet
        pg.goto(f"{app}#/new")
        theme(pg, "dark")
        expect(pg.locator("#new-form")).to_be_visible(timeout=10000)
        pg.locator("#new-form input[type=file]").set_input_files(sorted(str(x) for x in lung.iterdir() if x.is_file()))
        expect(pg.locator("#ss-dialog .ss-opt").first).to_be_visible(timeout=20000)
        pg.locator("#ss-own").fill("Is k2's shallow CD3 valley a problem for the T-cell cut?")
        shot(pg, "start-dark")
        pg.keyboard.press("Escape")
        pg.evaluate("localStorage.setItem('ba.theme', JSON.stringify('light'))")
        b.close()

    check(not errors, f"no console errors: {errors[:5]}")
    print("\n".join(report))


if __name__ == "__main__":
    main()
