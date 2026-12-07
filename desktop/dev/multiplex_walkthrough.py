"""Walk through a multiplex immunoassay analysis in Chromium against a running demo server: detect the folder on the
start sheet, start the analysis, confirm the Labeling and Plan checkpoints, answer the standard-curve review card
(leave out the low-bead analyte), then Results and Figures; also open the finished plate's card with "Adjust".
Screenshots go to <out>/multiplex-*.png. Fails on any console error.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8801 &
    cd /tmp && uv run --no-project --with playwright python <repo>/project/desktop/dev/multiplex_walkthrough.py \
        --url http://127.0.0.1:8801 --out <repo>/project/desktop/screenshots/redesign

(--no-project from a folder without pyproject.toml, so uv does not reinstall the package into the shared venv.)
"""

import argparse
import json
import re
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

NEW_FOLDER = "multiplex-plate2"
FINISHED = "Cytokine multiplex, plate 1"


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def wait_until(fn, timeout=60, every=0.3):
    t0 = time.time()
    while time.time() - t0 < timeout:
        got = fn()
        if got:
            return got
        time.sleep(every)
    raise AssertionError("timed out")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8801")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    url, out = args.url, Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    home = Path(get(f"{url}/api/config")["home"])
    folder = home / "demo-data" / NEW_FOLDER
    errors, report = [], []

    def check(ok, what):
        report.append(("ok  " if ok else "FAIL") + " " + what)
        assert ok, what

    def shot(pg, name, top=None):
        if top:
            pg.locator(top).first.evaluate("el => el.scrollIntoView({block: 'start'})")
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(out / f"multiplex-{name}.png"))

    def theme(pg, name):
        pg.evaluate(f"localStorage.setItem('ba.theme', JSON.stringify('{name}'))")
        pg.reload()

    def review_of(rid):
        return (get(f"{url}/api/runs/{rid}").get("review") or {}).get("kind")

    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 1100}, device_scale_factor=2)
        pg = ctx.new_page()
        pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
        pg.on("pageerror", lambda e: errors.append(str(e)))
        app = f"{url}/app/"

        # 1. the start sheet: the folder is detected as a multiplex immunoassay, with groups and questions
        pg.goto(f"{app}#/new")
        expect(pg.locator("#new-form")).to_be_visible(timeout=15000)
        pg.locator("#f-title").fill("Cytokine multiplex, plate 2")
        files = sorted(str(x) for x in folder.iterdir() if x.is_file() and not x.name.startswith("."))
        pg.locator("#new-form input[type=file]").set_input_files(files)
        expect(pg.locator("#ss-dialog .ss-opt").first).to_be_visible(timeout=30000)
        line = pg.locator("#ss-dialog .ss-line").inner_text()
        check("Multiplex immunoassay" in line and "multiplex file" in line and "2 groups" in line, f"detected: {line}")
        opts = pg.locator("#ss-dialog .ss-opt").all_inner_texts()
        check(3 <= len(opts) <= 4 and "control and LPS" in opts[0] and "IL-6" in opts[0], f"questions: {opts}")
        pg.locator("#ss-dialog .ss-opt").nth(0).click()
        shot(pg, "start-light")
        pg.locator("#ss-dialog [data-ss='start']").click()
        expect(pg.locator("#run-focus .run-focus")).to_contain_text(opts[0], timeout=30000)
        rid = pg.url.split("#/run/")[1].split("/")[0]

        # 2. the Labeling checkpoint, then the Plan checkpoint
        wait_until(lambda: review_of(rid) == "labels_sheet", 60)
        pg.goto(f"{app}#/run/{rid}/label")
        expect(pg.locator("#lb-table tr.lb-row")).to_have_count(24, timeout=30000)
        check(pg.locator(".checkpoint").count() == 1 and pg.locator("[data-lb='confirm']").count() == 1,
              "the Labeling checkpoint shows the 24 samples with Confirm")
        shot(pg, "labels-light")
        pg.locator("[data-lb='confirm']").click()
        wait_until(lambda: review_of(rid) == "plan", 60)
        pg.goto(f"{app}#/run/{rid}/analysis")
        expect(pg.locator("#plan-root .step-card")).to_have_count(2, timeout=30000)
        check("Standard curves" in pg.locator("#plan-root").inner_text(), "the plan shows the standard-curve step")
        pg.click("button[data-act='plan-confirm']")

        # 3. the standard-curve review card
        wait_until(lambda: review_of(rid) == "multiplex", 90)
        pg.goto(f"{app}#/run/{rid}")
        expect(pg.locator("#run-review .mx-card")).to_have_count(8, timeout=30000)
        txt = pg.locator("#run-review").inner_text()
        check("hook effect" in txt and "not quantified" in txt and "IFN-g" in txt, "the card flags the hook and the "
              "refused analyte")
        check("<LLOQ" in txt and ">ULOQ" in txt, "the status counts are shown as text")
        check(pg.locator("#run-review .mx-card.mx-refused").count() == 1, "one analyte refused (IFN-g)")
        check(pg.locator("#run-review .mx-plot polyline").count() == 7, "seven fitted curves drawn")
        check(pg.locator("#run-review .mx-plot .pband").count() == 7, "seven quantifiable ranges shaded")
        check(pg.locator("#run-review .mx-hook").count() >= 1, "the hook standard drawn as a cross")
        shot(pg, "review-light", top="#run-review")
        il10 = pg.locator("#run-review .mx-card", has_text="IL-10").first
        il10.locator("input.mx-use").uncheck()
        expect(il10).to_have_class(re.compile("mx-off"))
        shot(pg, "review-exclude-light", top="#run-review")
        pg.locator("#run-review button[data-review='adjust']").click()
        wait_until(lambda: get(f"{url}/api/runs/{rid}")["status"] in ("finished", "stopped", "error"), 120)
        st = get(f"{url}/api/runs/{rid}")
        check(st["status"] == "finished", f"the analysis finished ({st['status']} {st.get('error') or ''})")

        # 4. Results and Figures
        pg.goto(f"{app}#/run/{rid}/results")
        expect(pg.locator(".fc-card").first).to_be_visible(timeout=30000)
        root = pg.locator(".fc-root").inner_text()
        check("IL-6 concentration was higher in LPS" in root, "Results lead with the IL-6 finding (from the stored test)")
        check("data-quality" in root, "the data-quality notes are listed")
        shot(pg, "results-light")
        pg.locator("#fc-values summary").click()
        expect(pg.locator("#fc-values .stat-card").first).to_be_visible(timeout=10000)
        n = pg.locator("#fc-values .stat-card").count()
        check(n >= 20, f"per-sample IL-6 cards ({n})")
        shot(pg, "results-values-light", top="#fc-values")
        pg.goto(f"{app}#/run/{rid}/figures")
        expect(pg.locator(".fe-page")).to_be_visible(timeout=60000)
        pg.wait_for_timeout(3000)
        ids = [x["id"] for x in get(f"{url}/api/runs/{rid}/final-figures").get("panels", [])]
        check({"mplex_curves_Plate2_xponent", "mplex_heatmap", "mplex_IL-6"} <= set(ids) and "mplex_IL-10" not in ids,
              f"curve, heatmap and group panels, none for the excluded IL-10: {ids}")
        shot(pg, "figures-light")

        # 5. Adjust on the finished plate (dark): the same card rebuilt without the model; leave out IL-17A, which a
        #    new version then reports as excluded
        runs = {x["title"]: x["id"] for x in get(f"{url}/api/runs")["runs"]}
        fid = runs[FINISHED]
        pg.evaluate("localStorage.setItem('ba.theme', JSON.stringify('dark'))")
        pg.goto(f"{app}#/run/{fid}/analysis")
        pg.reload()                                  # a fresh load of this run (not an in-app hop from the last one)
        expect(pg.locator("button[data-act='adjust-any']").first).to_be_visible(timeout=30000)
        pg.wait_for_timeout(800)
        pg.locator("button[data-act='adjust-any']").first.click()
        expect(pg.locator("#adjust-editor .mx-card").first).to_be_visible(timeout=90000)
        check(pg.locator("#adjust-editor .mx-card").count() == 8, "Adjust rebuilds the card of the finished run")
        il17 = pg.locator("#adjust-editor .mx-card", has_text="IL-17A").first
        il17.locator("input.mx-use").uncheck()
        shot(pg, "adjust-dark", top="#adjust-editor")
        pg.click("button[data-act='make-adjust']")
        pg.wait_for_url(lambda u: "/run/" in u and fid not in u, timeout=30000)
        nid = pg.url.split("/run/")[1].split("/")[0]
        s2 = wait_until(lambda: (lambda s: s if s["status"] in ("stopped", "error") or (
            s["status"] == "finished" and "changes" in (s.get("meta") or {})) else None)(get(f"{url}/api/runs/{nid}")),
            120)
        ch = (s2.get("meta") or {}).get("changes") or []
        check(s2["status"] == "finished" and ch and ch[0]["kind"] == "multiplex_analytes" and ch[0]["exclude"] == ["IL-17A"],
              f"a new version without the model, IL-17A excluded ({s2['status']}, {ch})")
        check(not (s2.get("meta") or {}).get("errors"), f"no replay errors: {(s2.get('meta') or {}).get('errors')}")
        theme(pg, "light")
        b.close()

    check(not errors, f"no console errors: {errors[:5]}")
    print("\n".join(report))


if __name__ == "__main__":
    main()
