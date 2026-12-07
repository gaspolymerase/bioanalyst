"""Walk through the calcium-imaging analyses in Chromium against a running demo server, check what each step should
change, and screenshot it (scale 2). Fails on any console error.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8805 &
    cd /tmp && uv run --no-project --with playwright python <repo>/project/desktop/dev/calcium_walkthrough.py \
        --url http://127.0.0.1:8805 --out <repo>/project/desktop/screenshots/redesign

1. "GCaMP6s movie, waiting for ROI review": the agent waits at review_calcium; the card shows the mean image with the
   ROI outlines (flagged ROIs orange); remove the flagged ROIs and one more by clicking it, switch to the correlation
   image, set the neuropil coefficient to 0.8, apply; the run finishes with the scientist's answer applied.
2. "GCaMP6s cultures, KO vs WT" (finished): the report, the diagnostic figures (ROIs, traces, raster, peri-stimulus,
   event rates by sample), the results; Adjust: the same card on the finished analysis, remove an ROI, make a new version
   (no model) whose meta lists the calcium_rois change; the card in the dark theme.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

REVIEW, FINISHED = "GCaMP6s movie, waiting for ROI review", "GCaMP6s cultures, KO vs WT"


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8805")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    runs = {x["title"]: x["id"] for x in get(f"{args.url}/api/runs")["runs"]}
    errors, report = [], []

    def check(cond, what):
        report.append(("ok  " if cond else "FAIL") + " " + what)
        if not cond:
            print("\n".join(report + errors))
            raise AssertionError(what)

    with sync_playwright() as p:
        browser = p.chromium.launch()

        def page(theme="light", w=1500, h=1000):
            pg = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=2, color_scheme=theme)
            pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e} (after: {report[-1] if report else 'start'})"))
            return pg

        def shot(pg, name, el=None):
            (pg.locator(el).first if el else pg).screenshot(path=str(out / name))
            report.append(f"     screenshot {name}")

        # 1. the run waiting at the ROI review
        rid = runs[REVIEW]
        for _ in range(300):
            st = get(f"{args.url}/api/runs/{rid}")
            if st.get("review"):
                break
            time.sleep(0.3)
        req = st.get("review") or {}
        check(req.get("kind") == "calcium", "the run waits at the calcium review")
        m0 = req["movies"][0]
        flagged = [r["roi"] for r in m0["rois"] if r["flags"]]
        check(len(flagged) >= 1, f"flagged ROIs offered for removal ({flagged})")
        pg = page()
        pg.goto(f"{args.url}/app/#/run/{rid}/steps")
        expect(pg.locator("#run-review .ca-svg").first).to_be_visible(timeout=60000)
        n_poly = pg.locator("#run-review .ca-roi").count()
        check(n_poly == len(m0["rois"]), f"{n_poly} ROI outlines drawn")
        check(pg.locator("#run-review .ca-roi[stroke='#ff9f1a']").count() == len(flagged), "flagged ROIs are orange")
        shot(pg, "calcium-review-light.png", "#run-review")
        pg.click("#run-review .ca-rmflag")
        keep = next(r["roi"] for r in m0["rois"] if not r["flags"])
        pg.locator(f"#run-review .ca-roi[data-roi='{keep}']").click()
        expect(pg.locator("#run-review .ca-count").first).to_contain_text(f"{len(flagged) + 1} removed")
        check(pg.locator("#run-review .ca-roi[stroke='#ff3030']").count() == len(flagged) + 1, "removed ROIs turn red")
        pg.check("#run-review .ca-bg[value='corr']")
        pg.fill("#run-review .ca-par[data-key='neuropil_r']", "0.8")
        shot(pg, "calcium-review-edited-light.png", "#run-review")
        pg.click("#run-review button[data-review='adjust']")
        for _ in range(300):
            st = get(f"{args.url}/api/runs/{rid}")
            if st["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(0.3)
        check(st["status"] == "finished", f"the reviewed run finishes ({st.get('error')})")
        resp = st["reviews"][0]["response"]
        check(sorted(resp["remove_rois"][m0["movie"]]) == sorted(flagged + [keep]), "the removed ROIs reach the agent")
        check(resp["params"] == {"neuropil_r": 0.8}, "the changed neuropil coefficient reaches the agent")
        pg.goto(f"{args.url}/app/#/run/{rid}/report")
        expect(pg.locator("body")).to_contain_text("Reviewed by the scientist", timeout=30000)
        shot(pg, "calcium-review-report-light.png")

        # 2. the finished analysis: report, figures, results, Adjust
        cid = runs[FINISHED]
        st = get(f"{args.url}/api/runs/{cid}")
        check(st["status"] == "finished", "the cultures analysis finished")
        figs = [f for f in st["figures"] if "calcium" in f]
        for want in ("fig__rois", "fig__traces", "fig__raster", "fig__stimulus", "fig__event_rate_by_sample"):
            check(any(want in f for f in figs), f"figure {want}")
        pg.goto(f"{args.url}/app/#/run/{cid}/report")
        expect(pg.locator("body")).to_contain_text("events/min", timeout=30000)
        shot(pg, "calcium-report-light.png")
        pg.goto(f"{args.url}/app/#/run/{cid}/figures")
        pg.wait_for_timeout(1500)
        shot(pg, "calcium-figures-light.png")
        pg.goto(f"{args.url}/app/#/run/{cid}/results")
        pg.wait_for_timeout(2500)
        shot(pg, "calcium-results-light.png")
        pg.goto(f"{args.url}/app/#/run/{cid}/analysis")
        pg.click("button[data-act='adjust-any']")
        expect(pg.locator("#adjust-editor .ca-svg").first).to_be_visible(timeout=120000)
        roi = pg.locator("#adjust-editor .ca-roi").nth(2)
        rname = roi.get_attribute("data-roi")
        mname = roi.get_attribute("data-movie")
        roi.click()
        expect(pg.locator(f"#adjust-editor .ca-count[data-movie='{mname}']")).to_contain_text("removed")
        pg.wait_for_timeout(1500)
        shot(pg, "calcium-adjust-light.png")
        pg.click("button[data-act='make-adjust']")
        pg.wait_for_url(lambda u: "/run/" in u and cid not in u, timeout=60000)
        nid = pg.url.split("/run/")[1].split("/")[0]
        for _ in range(300):
            s2 = get(f"{args.url}/api/runs/{nid}")
            if s2["status"] in ("stopped", "error") or (s2["status"] == "finished" and "changes" in (s2["meta"] or {})):
                break
            time.sleep(0.4)
        check(s2["status"] == "finished", "the adjusted version finishes")
        ch = [c for c in s2["meta"]["changes"] if c["kind"] == "calcium_rois"]
        check(bool(ch) and rname in ch[0]["remove"], f"the new version removes {rname}")
        check(not s2["meta"]["errors"], f"no replay errors ({s2['meta']['errors']})")
        dk = page("dark")
        dk.goto(f"{args.url}/app/#/run/{cid}/analysis")
        dk.click("button[data-act='adjust-any']")
        expect(dk.locator("#adjust-editor .ca-svg").first).to_be_visible(timeout=120000)
        dk.wait_for_timeout(800)
        shot(dk, "calcium-adjust-dark.png")
        ph = page(w=390, h=844)
        ph.goto(f"{args.url}/app/#/run/{cid}/report")
        expect(ph.locator("body")).to_contain_text("events/min", timeout=30000)
        shot(ph, "calcium-report-phone.png")
        browser.close()
    check(not errors, f"no console errors ({errors[:5]})")
    print("\n".join(report))


if __name__ == "__main__":
    main()
