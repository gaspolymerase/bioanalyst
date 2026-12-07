"""Walk through building an analysis by hand, with the AI at any point, and who decides, in Chromium against a running
demo server; check each step and screenshot it. Fails on any console error or failed request.

    .venv/bin/python desktop/dev/demo_server.py --home <scratch>/ba-manual --port 8817 &
    cd <scratch> && uv run --no-project --with playwright python <repo>/project/desktop/dev/manual_walkthrough.py \
        --url http://127.0.0.1:8817 --out <repo>/project/desktop/screenshots/redesign

1. New analysis, "I'll do it myself": the start sheet's Who decides, then the empty bench with the step palette.
2. A flow analysis by hand: load, panel, a dead-cell gate (the form from the registry, the PI histogram and its valley
   while choosing the cut), live cells.
3. "Suggest the next step": the AI's suggestion (the T-cell gate at the CD3 valley), accepted.
4. "Let the AI continue" (scripted): its steps appear marked AI; Take over; carry on by hand (compare, write).
5. Who decides at a step (the small control on the step, and Adjust); in Settings.
6. Finish without a model: the report and the methods name who decided each step.
7. An AI run with the gates set to "I decide": the decide card.
8. Dark mode.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8817")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    home = Path(get(f"{args.url}/api/config")["home"])
    data = home / "demo-data" / "spleen-by-hand"
    files = sorted(str(p) for p in data.iterdir() if p.is_file())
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

        def shot(pg, name, el=None):
            (pg.locator(el) if el else pg).screenshot(path=str(out / name))
            report.append(f"     screenshot {name}")

        def n_steps(pg):
            return pg.locator("#bench-steps .bs-step").count()

        def add(pg, op):
            pg.locator('#bench [data-man="add"]').click()
            pg.wait_for_selector("#bench .man-pal")
            pg.locator(f'#bench .man-pick[data-op="{op}"]').first.click()
            pg.wait_for_selector("#man-form")
            pg.wait_for_timeout(250)

        def run(pg, want):
            before = n_steps(pg)
            pg.locator('#man-form button[type="submit"]').click()
            until(pg, f"document.querySelectorAll('#bench-steps .bs-step').length === {before + 1}")
            until(pg, "!document.querySelector('#man-form')")
            pg.wait_for_timeout(400)
            name = pg.locator("#bench-steps .bs-step").nth(before).locator(".bs-name").inner_text()
            check(name == want, f"step {before + 1} ran: {name!r}")

        # ---- 1. New analysis, "I'll do it myself"
        pg = page()
        pg.goto(f"{args.url}/app/#/new")
        pg.wait_for_selector("#new-form")
        pg.fill("#f-title", "Spleen T cells, built by hand")
        pg.set_input_files('#new-form input[type="file"][name="files"]', files)
        pg.wait_for_selector("#ss-dialog .ss-who-seg", timeout=60000)
        pg.locator('[data-ss-who="manual"]').click()
        check(pg.locator('[data-ss="start"]').inner_text() == "Open the bench", "the start sheet: I'll do it myself opens the bench")
        check(pg.locator('[data-ss-who]').count() == 4, "Who decides: lab settings, I'll do it myself, AI suggests, AI decides")
        shot(pg, "v2-manual-start-sheet.png", "#ss-dialog .ss-card")
        pg.locator('[data-ss="start"]').click()
        pg.wait_for_selector("#bench .man-pal", timeout=60000)
        run_id = pg.evaluate("location.hash").split("/")[2]
        st = get(f"{args.url}/api/runs/{run_id}")
        check(st["status"] == "open" and "manual.json" in st["files"], "a manual analysis, open, with no step and no model")
        groups = pg.locator("#bench .man-group > summary span:first-of-type").all_inner_texts()
        check(groups[:2] == ["Flow cytometry", "Groups and statistics"], f"the palette by assay, the data's first: {groups[:3]}")
        shot(pg, "v2-manual-palette.png")
        pg.fill("#man-q", "gate")
        until(pg, "[...document.querySelectorAll('.man-pick-name')].every(x => /gate/i.test(x.closest('.man-pick').textContent))")
        check(pg.locator(".man-pick").count() >= 2, "searchable: 'gate' finds the gating steps")
        pg.fill("#man-q", "")

        # ---- 2. by hand: load, panel, a dead-cell gate with the data in view, live
        pg.locator('#bench .man-pick[data-op="flow_load"]').click()
        pg.wait_for_selector("#man-form")
        run(pg, "Load the files")
        check(pg.locator("#bench-steps .who-btn").first.inner_text().strip() == "You", "the step is marked: You")
        add(pg, "flow_declare_panel")
        vals = pg.locator('#man-form [data-map-val="panel"]').evaluate_all("els => els.map(e => e.value)")
        check("CD3 FITC" in vals and "PI" in vals, f"the panel's form filled from the files' stain names: {vals}")
        run(pg, "Record the panel")
        add(pg, "flow_gate")
        pg.fill('#man-form [data-f="name"]', "dead")
        pg.select_option('#man-form [data-f="parent"]', "root")
        pg.select_option('#man-form .man-rule [data-rule="channel"]', "PI")
        pg.wait_for_selector('#bench-result .br-fig img', timeout=30000)
        pg.wait_for_selector('#bench-result [data-man="use-valley"]')
        labels = pg.locator("#bench-adjust .man-form .bp-name").all_inner_texts()
        check(any(x.startswith("Cut") for x in labels), f"the form's rows in words: {labels}")
        pg.locator('#bench-result [data-man="use-valley"]').first.click()
        thr = pg.locator('#man-form .man-rule [data-rule="threshold"]').input_value()
        check(float(thr) > 300, f"the cut set at the PI valley the data show: {thr}")
        shot(pg, "v2-manual-form.png")
        run(pg, "Gate dead")
        add(pg, "flow_combine")
        pg.fill('#man-form [data-f="name"]', "live")
        pg.check('#man-form [data-f-multi="include"][value="root"]')
        pg.check('#man-form [data-f-multi="exclude"][value="dead"]')
        run(pg, "Combine into live")

        # ---- 3. the AI suggests the next step; accepted
        pg.locator('#bench [data-man="suggest"]').first.click()
        pg.wait_for_selector("#bench-adjust .ba-sug .sug-tag")
        tag = pg.locator("#bench-adjust .ba-sug .sug-tag").inner_text()
        check(tag == "Next: Gate T", f"the suggestion: {tag}")
        check("CD3" in pg.locator("#bench-adjust .sug-why").inner_text(), "with its reason (the CD3 valley)")
        shot(pg, "v2-manual-suggestion.png")
        pg.locator('#bench [data-man="accept"]').click()
        until(pg, "document.querySelectorAll('#bench-steps .bs-step').length === 5")
        pg.wait_for_timeout(500)
        mark = pg.locator("#bench-steps li").nth(4).locator(".who-btn")
        check(mark.inner_text().strip() == "AI" and "confirmed" in mark.get_attribute("title"), "accepted: marked AI suggested, you confirmed")

        # ---- 4. the AI continues; take over; carry on by hand
        pg.locator('#bench [data-man="continue"]').click()
        pg.fill("#man-note", "compute the T-cell percentage and compare KO with WT")
        pg.locator('#man-continue button[type="submit"]').click()
        pg.wait_for_selector('#bench [data-man="take-over"]', timeout=20000)
        until(pg, "document.querySelectorAll('#bench-steps .bs-step').length >= 6", timeout=30)
        pg.wait_for_timeout(300)
        check(pg.locator("#bench-steps li").nth(5).locator(".who-btn").inner_text().strip() == "AI", "the AI's step appears, marked AI")
        shot(pg, "v2-manual-ai-working.png")
        pg.locator('#bench-foot [data-man="take-over"]').click()
        pg.wait_for_selector('#bench [data-man="suggest"]', timeout=60000)
        pg.wait_for_timeout(600)
        names = pg.locator("#bench-steps .bs-name").all_inner_texts()
        check(names[:5] == ["Load the files", "Record the panel", "Gate dead", "Combine into live", "Gate T"], "your steps kept as you set them")
        check(get(f"{args.url}/api/runs/{run_id}")["status"] == "open", f"taken over: open again, the AI's steps kept ({names[5:]})")
        shot(pg, "v2-manual-taken-over.png")
        if "Compare the groups (pct t of live)" not in names:
            add(pg, "compare_groups")
            run(pg, "Compare the groups (pct t of live)")
        add(pg, "write_metrics_csv")
        check(pg.locator('#man-form [data-f="filename"]').input_value() == "summary.csv", "the table's name from the sheet")
        run(pg, "Write the table")

        # ---- 5. who decides one step: the control on the step, and in Adjust
        gate_t = pg.locator("#bench-steps li", has=pg.locator(".bs-name", has_text="Gate T"))
        gate_t.locator(".bs-step").click()
        pg.wait_for_timeout(500)
        gate_t.locator(".who-btn").click()
        pg.wait_for_selector(".who-menu")
        shot(pg, "v2-manual-step-who.png")
        pg.locator('.who-menu [data-who-mode="manual"]').click()
        until(pg, "!!document.querySelector('#bench-adjust .wd-step [data-wd-mode=\"manual\"].on')")
        tip = pg.locator("#bench-steps li", has=pg.locator(".bs-name", has_text="Gate T")).locator(".who-btn").get_attribute("title")
        check("From now on: I decide" in tip, f"Gate T: I decide, shown on the step and in Adjust ({tip})")
        shot(pg, "v2-manual-adjust-who.png", "#bench-adjust")

        # ---- 6. Finish without a model: the report and the methods name who decided
        pg.locator('#bench-foot [data-man="finish"]').click()
        pg.wait_for_selector("#bench-adjust .ba-body")
        while pg.locator("#bench-adjust .man-ack-block").count():
            f = pg.locator("#bench-adjust .man-ack-block").first
            f.locator('input[name="handling"]').fill("checked by the scientist; noted in the report")
            n0 = pg.locator("#bench-adjust .man-ack-block").count()
            f.locator('button[type="submit"]').click()
            until(pg, f"document.querySelectorAll('#bench-adjust .man-ack-block').length < {n0}")
        shot(pg, "v2-manual-finish.png")
        pg.locator('#bench-adjust [data-man="do-finish"]').first.click()
        until(pg, "location.hash.endsWith('/results')", timeout=60)
        pg.wait_for_timeout(1500)
        pg.goto(f"{args.url}/app/#/run/{run_id}/methods")
        pg.wait_for_selector("#methods-root article", timeout=60000)
        meth = pg.locator("#methods-root article").inner_text()
        check("Who decided." in meth and "The scientist set the PI cut for dead at" in meth, "the methods: the scientist set the PI cut")
        check("suggested the CD3 cut for T" in meth and "the scientist confirmed it" in meth, "the methods: the AI suggested, the scientist confirmed")
        pg.locator("#methods-root").scroll_into_view_if_needed()
        shot(pg, "v2-manual-methods.png")
        rep = (home / "runs" / run_id / "report.md").read_text()
        check("Gate T (suggested by the AI, confirmed by the scientist)" in rep and "Gate dead (the scientist)" in rep, "the report lists who did each step")
        pg.goto(f"{args.url}/app/#/run/{run_id}/report")
        pg.wait_for_selector("#report-details[open] .report", timeout=60000)
        pg.locator("#report-details").scroll_into_view_if_needed()
        shot(pg, "v2-manual-report.png")

        # ---- 5b. who decides in Settings
        pg.goto(f"{args.url}/app/#/settings/analysis")
        pg.wait_for_selector('[data-wd-kind="gates"]', timeout=30000)
        pg.select_option('[data-wd-kind="gates"]', "manual")
        until(pg, "document.querySelector('[data-wd-kind=\"gates\"]').value === 'manual'")
        pg.wait_for_timeout(600)
        check(get(f"{args.url}/api/whodecides")["lab"].get("gates") == "manual", "Settings: gates and thresholds, I decide, saved")
        shot(pg, "v2-manual-settings.png")
        pg.select_option('[data-wd-kind="gates"]', "")
        until(pg, "document.querySelector('[data-wd-kind=\"gates\"]').value === ''")
        pg.wait_for_timeout(400)

        # ---- 7. an AI run with the gates set to I decide: the decide card
        dec = next(r["id"] for r in get(f"{args.url}/api/runs")["runs"] if r["title"] == "Spleen T cells, gates decided by hand")
        pg.goto(f"{args.url}/app/#/run/{dec}/analysis")
        pg.wait_for_selector(".wd-card", timeout=60000)
        pg.wait_for_timeout(800)
        check("you decide" in pg.locator(".wd-card .who").inner_text(), "the decide card: you decide the gate")
        check(pg.locator('.wd-card [data-rule="threshold"]').first.input_value() == "", "no AI value in it: the cut is yours")
        shot(pg, "v2-manual-decide-card.png", "#run-review")

        # ---- 8. dark mode
        dk = page("dark")
        dk.goto(f"{args.url}/app/#/run/{run_id}/analysis")
        dk.wait_for_selector("#bench-steps .who-btn", timeout=60000)
        dk.wait_for_timeout(800)
        shot(dk, "v2-manual-bench-dark.png")
        browser.close()

    print("\n".join(report))
    if errors:
        print("\nCONSOLE / NETWORK ERRORS:\n" + "\n".join(errors))
        raise SystemExit(1)
    print("\nno console errors, no failed requests")


if __name__ == "__main__":
    main()
