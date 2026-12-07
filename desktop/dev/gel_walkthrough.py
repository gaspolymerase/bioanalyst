"""Walk through the DNA gel screens in Chromium against a running demo server, check them, and screenshot them.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8803 &
    cd <a scratch folder> && uv run --no-project --with playwright python <repo>/project/desktop/dev/gel_walkthrough.py \
        --url http://127.0.0.1:8803 --out <repo>/project/desktop/screenshots/redesign

1. The gel analysis waiting at its review card: the annotated gel (lanes, band sizes, calls) and the call table; one call
   is corrected and "Apply my changes" sends it; the run finishes with the correction recorded.
2. The finished gel analysis: its report, the annotated-gel and ladder-fit figures, and "Adjust" with the gel card;
   a corrected call makes a new version without the model (change kind gel_calls).
3. The same card in dark mode. Fails on any console error or page error.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def wait_review(base, rid, kind, timeout=180):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = get(f"{base}/api/runs/{rid}")
        if (st.get("review") or {}).get("kind") == kind:
            return st
        if st["status"] in ("finished", "stopped", "error"):
            raise AssertionError(f"run ended before its {kind} review: {st['status']} {st.get('error')}")
        time.sleep(0.5)
    raise AssertionError(f"no {kind} review after {timeout} s")


def wait_done(base, rid, timeout=180):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = get(f"{base}/api/runs/{rid}")
        if st["status"] in ("finished", "stopped", "error"):
            return st
        time.sleep(0.5)
    raise AssertionError("run did not finish")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8803")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    base, out = args.url, Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    runs = {r["title"]: r["id"] for r in get(f"{base}/api/runs")["runs"]}
    wait_id, done_id = runs["Genotyping gel, waiting for review"], runs["Ifng KO genotyping gel"]
    errors, report = [], []
    with sync_playwright() as p:
        b = p.chromium.launch()

        def page(dark=False):
            ctx = b.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark" if dark else "light",
                                device_scale_factor=2)
            pg = ctx.new_page()
            pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
            pg.on("pageerror", lambda e: errors.append(str(e)))
            return pg

        def shot(pg, name, full=False):
            pg.wait_for_timeout(300)
            pg.screenshot(path=str(out / f"{name}.png"), full_page=full)
            report.append(f"shot {name}.png")

        # 1. the review card of a running analysis
        req = wait_review(base, wait_id, "gel")["review"]
        g0 = req["gels"][0]
        assert g0["calls"] and g0["ladder"] and "het" in g0["call_options"], g0.keys()
        pg = page()
        pg.goto(f"{base}/app/#/run/{wait_id}/steps")
        expect(pg.locator("#run-review .gc-gel").first).to_be_visible(timeout=30000)
        assert pg.locator("#run-review .gc-size").count() > 10          # band sizes drawn on the gel
        assert pg.locator("#run-review .gc-call").count() >= 10        # a call under every genotyped lane
        pg.locator("#run-review .gc-gel").first.scroll_into_view_if_needed()
        shot(pg, "gel-review-light")
        sel = pg.locator("#run-review select.gc-sel:not([disabled])").first
        lane = sel.get_attribute("data-lane")
        cur = sel.input_value()
        new = next(o for o in ("WT", "het", "KO") if o != cur)
        sel.select_option(new)
        expect(pg.locator("#run-review .gc-call.changed")).to_have_count(1)
        pg.locator("#run-review .gc-table").scroll_into_view_if_needed()
        shot(pg, "gel-review-corrected-light")
        pg.click("#run-review button[data-review='adjust']")
        st = wait_done(base, wait_id)
        assert st["status"] == "finished", st.get("error")
        resp = st["reviews"][0]["response"]
        assert resp["calls"]["gel1"][lane] == new, resp
        report.append(f"ok   review: lane {lane} corrected {cur} -> {new}; run finished")
        pg.goto(f"{base}/app/#/run/{wait_id}/report")
        expect(pg.locator(".report").first).to_be_visible(timeout=30000)
        assert "check the gel calls" in pg.locator(".report").first.inner_text().lower()   # the review is in the report

        # 2. the finished analysis: report, figures, Adjust
        pg.goto(f"{base}/app/#/run/{done_id}/report")
        expect(pg.locator(".report .cite").first).to_be_visible(timeout=30000)
        txt = pg.locator(".report").first.inner_text()
        assert "[[" not in txt and "WT pups" in txt, txt[:300]
        shot(pg, "gel-report-light")
        pg.goto(f"{base}/app/#/run/{done_id}/analysis")
        pg.click("button[data-act='adjust-any']")
        expect(pg.locator("#adjust-editor .gc-gel").first).to_be_visible(timeout=90000)
        sel = pg.locator("#adjust-editor select.gc-sel:not([disabled])").nth(1)
        cur = sel.input_value()
        sel.select_option(next(o for o in ("WT", "het", "KO") if o != cur))
        pg.locator("#adjust-editor .gc-gel").first.scroll_into_view_if_needed()
        shot(pg, "gel-adjust-light")
        pg.click("button[data-act='make-adjust']")
        pg.wait_for_url(lambda u: "/run/" in u and done_id not in u, timeout=60000)
        nid = pg.url.split("/run/")[1].split("/")[0]
        for _ in range(300):
            s2 = get(f"{base}/api/runs/{nid}")
            if s2["status"] in ("stopped", "error") or (s2["status"] == "finished" and "changes" in (s2["meta"] or {})):
                break
            time.sleep(0.4)
        assert s2["status"] == "finished" and any(c["kind"] == "gel_calls" for c in s2["meta"]["changes"]), s2["meta"]
        assert not s2["meta"]["errors"], s2["meta"]["errors"]
        report.append(f"ok   adjust: new version {nid} with {s2['meta']['changes'][0]['kind']}")
        pg.goto(f"{base}/runs/{done_id}/files/artifacts/gel__gel1__fig__annotated.png")
        shot(pg, "gel-annotated-figure")
        pg.goto(f"{base}/runs/{done_id}/files/artifacts/gel__gel1__fig__ladder_fit.png")
        shot(pg, "gel-ladder-fit-figure")

        # 3. dark mode
        pd = page(dark=True)
        pd.goto(f"{base}/app/#/run/{done_id}/analysis")
        pd.click("button[data-act='adjust-any']")
        expect(pd.locator("#adjust-editor .gc-gel").first).to_be_visible(timeout=90000)
        pd.locator("#adjust-editor .gc-gel").first.scroll_into_view_if_needed()
        shot(pd, "gel-adjust-dark")
        b.close()
    report.append(f"console/page errors: {len(errors)}")
    print("\n".join(report))
    assert not errors, errors


if __name__ == "__main__":
    main()
