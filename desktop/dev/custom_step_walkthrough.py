"""Walk through a custom analysis step (custom_step.py, customstep.js) in Chromium against a running demo server (no
model), check each step reached the server, and take the screenshots (scale 2).

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-custom --port 8806 &
    cd /tmp && uv run --no-project --with playwright python <repo>/project/desktop/dev/custom_step_walkthrough.py \
        --url http://127.0.0.1:8806 --out <repo>/project/desktop/screenshots/redesign

1. "Mito Stress Test, C2C12 (custom step)" (a Seahorse XF export: no built-in tool reads it) waits at the custom step's
   review card: the purpose, the code (read-only, with Copy), the input, the sandbox, and the dry run's figure, the
   per-well table with B05 flagged ("no FCCP response") and the values. Revise… opens the words for the agent
   (cancelled); Accept stores the outputs and the agent finishes.
2. Results: the report's values from the step carry a dagger and a dashed underline, and the report ends with
   "Custom steps (not validated)". A cited value opens with its code in the inspector.
3. Analysis: the bench's custom step opens its code (read-only, Copy), inputs, outputs and figure in a drawer; Edit
   the code gives the editor, Try it a dry run, and Make a new version runs the edited code (recorded as the
   scientist's).
4. Save as workflow (through the API), then replay it without the model on the lab share's XF experiment: the app shows
   the code and asks to approve it on this computer first; approved, the replay finishes with the same numbers.
Fails on any console error.
"""

import argparse
import json
import re
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

TITLE = "Mito Stress Test, C2C12 (custom step)"
EXPERIMENT = "2026-12-01 XF Mito Stress"


def call(url, body=None, method=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"},
                                 method=method or ("POST" if body is not None else "GET"))
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8806")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    base, out = args.url, Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    runs = {x["title"]: x["id"] for x in call(f"{base}/api/runs")["runs"]}
    rid = runs[TITLE]
    errors, report = [], []

    def check(ok, what):
        report.append(("ok  " if ok else "FAIL") + " " + what)
        print(report[-1], flush=True)
        assert ok, what

    def wait_run(run_id, pred, t=60):
        t0 = time.time()
        while time.time() - t0 < t:
            st = call(f"{base}/api/runs/{run_id}")
            if pred(st):
                return st
            time.sleep(0.3)
        raise AssertionError(f"timed out waiting for {run_id}")

    st = call(f"{base}/api/runs/{rid}")
    if (st.get("review") or {}).get("kind") != "custom_step":      # a second walk on the same demo: a fresh run
        home = Path(call(f"{base}/api/config")["home"])
        rid = call(f"{base}/api/runs/local", {"paths": [str(home / "demo-data" / "seahorse")], "title": TITLE})["id"]
        st = wait_run(rid, lambda s: (s.get("review") or {}).get("kind") == "custom_step")
    check((st.get("review") or {}).get("kind") == "custom_step", "the Seahorse analysis waits at the custom step review")

    with sync_playwright() as p:
        browser = p.chromium.launch()

        def page(theme="light", w=1440, h=1000):
            ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, color_scheme=theme)
            ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=base)
            ctx.add_init_script(f"try {{ localStorage.setItem('ba.theme', JSON.stringify('{theme}')); "
                                "localStorage.removeItem('ba.keep.pending') } catch (e) {}")
            pg = ctx.new_page()
            pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e} (after: {report[-1] if report else 'start'})"))
            return pg

        def shot(pg, name, top=None, full=False):
            if top:
                pg.locator(top).first.evaluate("el => el.scrollIntoView({block: 'start'})")
            expect(pg.locator("#backend-banner")).to_be_hidden(timeout=9000)
            pg.wait_for_timeout(450)
            pg.screenshot(path=str(out / name), full_page=full)

        # ------------------------------------------------------------ 1. the review card
        dark = page("dark")
        dark.goto(f"{base}/app/#/run/{rid}/analysis")
        expect(dark.locator(".cs-review")).to_be_visible(timeout=30000)
        expect(dark.locator(".cs-review .cs-fig img")).to_be_visible()
        dark.wait_for_function("() => [...document.querySelectorAll('.cs-review .cs-fig img')].every(i => i.naturalWidth > 0)")
        shot(dark, "custom-review-dark.png", ".cs-review")
        dark.context.close()

        pg = page()
        pg.goto(f"{base}/app/#/run/{rid}/analysis")
        card = pg.locator(".cs-review")
        expect(card).to_be_visible(timeout=30000)
        check("mito_stress" in card.locator(".who").inner_text().lower() and card.locator(".cs-badge").count() >= 1,
              "the card names the step and carries the custom badge")
        code = card.locator(".cs-code").inner_text()
        check("phase(w, 10, 12).min()" in code and card.locator(".cs-code").get_attribute("tabindex") == "0",
              "the agent's code is shown read-only")
        check("seahorse_mito_stress.csv" in card.locator(".cs-inputs").inner_text(), "the input file is listed")
        pg.wait_for_function("() => [...document.querySelectorAll('.cs-review .cs-fig img')].every(i => i.naturalWidth > 0)")
        check(card.locator(".cs-fig img").count() == 1, "the dry run's figure is shown")
        flagged = card.locator("tr.cs-flagged")
        check(flagged.count() == 1 and "B05" in flagged.inner_text() and "no FCCP response" in flagged.inner_text(),
              "the per-well table flags B05 (no FCCP response)")
        check("B05" in card.locator(".cs-callout").inner_text(), "the flagged well is called out above the outputs")
        check("no network" in card.locator(".cs-sandbox").inner_text(), "the sandbox is described")
        shot(pg, "custom-review-light.png", ".cs-review")
        shot(pg, "custom-review-outputs-light.png", ".cs-review .cs-col:nth-of-type(2)")
        card.locator("[data-cs-act='revise']").click()
        expect(card.locator(".cs-revise")).to_be_visible()
        card.locator("#cs-revise-text").fill("Also report ECAR at baseline per group.")
        card.locator(".cs-revise").evaluate("el => el.scrollIntoView({block: 'center'})")
        shot(pg, "custom-review-revise-light.png")
        card.locator("[data-cs-act='revise-cancel']").click()
        expect(card.locator(".cs-revise")).to_be_hidden()
        card.locator("[data-cs-act='accept']").click()
        st = wait_run(rid, lambda s: s["status"] in ("finished", "stopped", "error"))
        check(st["status"] == "finished", f"accepted: the agent finished ({st['status']} {st.get('error') or ''})")
        a = call(f"{base}/api/runs/{rid}/artifacts/custom/mito_stress/basal/B02")
        check(a["provenance"]["reviewed"] == "accepted by the scientist", "stored with the review in its provenance")

        # ------------------------------------------------------------ 2. the report
        pg.goto(f"{base}/app/#/run/{rid}/results")
        full = pg.locator("#report-details")
        expect(full).to_be_attached(timeout=30000)
        if full.get_attribute("open") is None:
            full.locator("summary").first.click()
        sec = pg.locator("#report-details h2", has_text="Custom steps (not validated)")
        expect(sec).to_be_visible(timeout=30000)
        cites = pg.locator("#report-details button.cite.custom")
        check(cites.count() >= 18 and "†" in cites.first.inner_text(), f"{cites.count()} custom values are tagged †")
        shot(pg, "custom-report-light.png", "#report-details")
        shot(pg, "custom-report-section-light.png", "#report-details h2:has-text('Custom steps (not validated)')")
        cites.first.scroll_into_view_if_needed()
        cites.first.click()
        expect(pg.locator("#inspector .cs-prov")).to_be_visible(timeout=10000)
        check("phase(" in pg.locator("#inspector .cs-prov .cs-code").inner_text(),
              "a cited value opens with the code that computed it")
        shot(pg, "custom-inspector-light.png")
        pg.locator("#insp-close").click()

        # ------------------------------------------------------------ 3. the Analysis stage
        pg.goto(f"{base}/app/#/run/{rid}/analysis")
        step = pg.locator("#bench .bs-step[title*='custom_step']")
        expect(step).to_be_visible(timeout=30000)
        step.click()
        sc = pg.locator("#bench [data-custom]")              # the bench's "Show the step's code"
        expect(sc).to_be_visible(timeout=10000)
        shot(pg, "custom-analysis-light.png", "#bench")
        sc.click()
        dr = pg.locator("#cs-drawer")
        expect(dr.locator(".cs-code")).to_be_visible(timeout=10000)
        expect(dr.locator(".cs-fig img")).to_be_visible()
        expect(dr.locator(".cs-table table").first).to_be_visible(timeout=10000)
        check("phase(w, 3, 3)" in dr.locator(".cs-code").inner_text(), "the drawer shows the code, read-only")
        check(dr.locator("tr.cs-flagged").count() >= 1, "the drawer's per-well table flags B05")
        dr.locator("[data-cs-act='copy']").first.click()
        expect(pg.locator("#backend-banner")).to_contain_text(re.compile("cop", re.I), timeout=5000)
        pg.wait_for_timeout(300)
        shot(pg, "custom-code-light.png")
        # Edit the code: the editor, a dry run (nothing stored), then a new version with the scientist's code
        dr.locator("[data-cs-act='edit']").click()
        expect(dr.locator(".code-host .cm-editor")).to_be_visible(timeout=10000)
        dr.locator(".cm-content").click()
        pg.keyboard.press("Meta+End")
        pg.keyboard.press("Enter")
        pg.keyboard.type('results["n_wells"] = int(df["Well"].nunique())')
        pg.keyboard.press("Escape")
        dr.locator("[data-cs-act='try']").click()
        expect(dr.locator(".cs-try")).to_contain_text("n_wells", timeout=30000)
        shot(pg, "custom-edit-light.png")
        dr.locator("[data-cs-act='new-version']").click()
        pg.wait_for_url(re.compile(r"#/run/(?!" + re.escape(rid) + r")[^/]+/analysis"), timeout=30000)
        new_id = re.search(r"#/run/([^/]+)/analysis", pg.url).group(1)
        for _ in range(120):
            if call(f"{base}/api/runs/{new_id}")["status"] in ("finished", "error", "stopped"):
                break
            time.sleep(0.5)
        got = call(f"{base}/api/runs/{new_id}/custom-steps")["steps"][0]
        check(got["reviewed"] == "edited by the scientist", "the new version runs the scientist's edited code")
        check(any(v["id"].endswith("/n_wells") for v in got["values"]), "the edited code's new value is stored")
        pg.goto(f"{base}/app/#/run/{rid}/analysis")

        # ------------------------------------------------------------ 4. a workflow replay asks for approval
        for w in call(f"{base}/api/workflows")["workflows"]:
            if w["name"] == "Mito Stress Test":
                call(f"{base}/api/workflows/{w['slug']}", method="DELETE")
        wf = call(f"{base}/api/workflows", {"run": rid, "name": "Mito Stress Test",
                                            "description": "Seahorse XF parameters with a custom step"})
        for sha in list(call(f"{base}/api/custom-steps/approvals")["approvals"]):
            call(f"{base}/api/custom-steps/approvals/{sha}", method="DELETE")
        exps = {x["name"]: x["id"] for x in call(f"{base}/api/library/experiments")["experiments"]}
        eid = exps[EXPERIMENT]
        pg.goto(f"{base}/app/#/exp/{eid}")
        form = pg.locator("#xp-start-form")              # the experiment page's start card (experiment.js)
        expect(form).to_be_visible(timeout=30000)
        form.locator(".xp-more summary").click()           # More options: name, saved workflow
        form.locator("#xp-wf").select_option(wf["slug"])
        expect(pg.locator(".cs-wf-hint")).to_be_visible(timeout=10000)
        expect(form.locator("input[name=replay]")).to_be_visible()
        form.locator("input[name=replay]").check()
        before = {x["id"] for x in call(f"{base}/api/runs")["runs"]}
        form.locator(".xp-go").click()
        dlg = pg.locator("dialog.cs-approve")
        expect(dlg).to_be_visible(timeout=15000)
        check("phase(" in dlg.locator(".cs-code").inner_text(), "the replay first shows the code to approve")
        shot(pg, "custom-approve-light.png")
        dlg.locator("[data-cs-dlg='approve']").click()
        pg.wait_for_url("**#/run/**", timeout=20000)
        new = [x["id"] for x in call(f"{base}/api/runs")["runs"] if x["id"] not in before]
        check(len(new) == 1, "approved: the replay started")
        st = wait_run(new[0], lambda s: s["status"] in ("finished", "stopped", "error"))
        check(st["status"] == "finished", f"the replay without the model finished ({st.get('error') or ''})")
        a2 = call(f"{base}/api/runs/{new[0]}/artifacts/custom/mito_stress/basal/B02")
        check(a2["value"] == a["value"], "the replay reproduces the stored value (same data)")
        approvals = call(f"{base}/api/custom-steps/approvals")["approvals"]
        check(len(approvals) == 1, "the approval is kept on this computer by the code's sha256")
        browser.close()
    check(not errors, f"no console errors ({errors[:3]})")
    print("\n".join(report))


if __name__ == "__main__":
    main()
