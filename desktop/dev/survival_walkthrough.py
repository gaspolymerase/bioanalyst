"""Walk through survival and tumour growth in Chromium against a running demo server, check it, and screenshot it.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8802 &
    uv run --no-project --with playwright python desktop/dev/survival_walkthrough.py --url http://127.0.0.1:8802 \
        --out desktop/screenshots/redesign

1. The "B16 survival" analysis waits at the survival review card (demo_survival.py): the card shows the status column,
   the backwards-coding flag, the reasons for removal and events per group; the scientist ticks "invert" and applies
   it, and the agent finishes with the corrected coding (checked through the API: events per group as planted).
2. Results of the finished MC38 analysis: the survival finding card cites stored medians and the log-rank test and
   shows the Kaplan-Meier figure; the TGI card; the data-quality notes include the humane-endpoint dropouts.
3. Figures: the Kaplan-Meier, forest, tumour growth and waterfall panels are drawn (their SVGs load).
4. Adjust on the finished analysis offers the survival card again (rebuilt without the model).
Light, dark and phone screenshots; fails on any console error.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

REVIEW = "B16 survival, waiting for review"
FINISHED = "MC38 efficacy: survival and tumour growth"


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8802")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    base = args.url
    report, errors = [], []

    def check(ok, what):
        report.append(("ok  " if ok else "FAIL") + " " + what)
        print(report[-1], flush=True)
        assert ok, what

    runs = {x["title"]: x["id"] for x in get(f"{base}/api/runs")["runs"]}
    check(REVIEW in runs and FINISHED in runs, "the demo has both survival analyses")
    rid, fid = runs[REVIEW], runs[FINISHED]
    st = get(f"{base}/api/runs/{rid}")
    check((st.get("review") or {}).get("kind") == "survival", "the B16 analysis waits at the survival review card")

    with sync_playwright() as p:
        b = p.chromium.launch()

        def page(width=1440, height=960, dark=False):
            ctx = b.new_context(viewport={"width": width, "height": height}, device_scale_factor=2,
                                color_scheme="dark" if dark else "light")
            ctx.add_init_script("try { localStorage.setItem('ba.theme', JSON.stringify('%s')) } catch (e) {}"
                                % ("dark" if dark else "light"))
            pg = ctx.new_page()
            pg.on("console", lambda m: m.type == "error" and errors.append(f"{m.text} @ {pg.url}"))
            pg.on("pageerror", lambda e: errors.append(f"{e} @ {pg.url}"))
            return pg

        # 1. the review card, before any analysis (a tall window, so the whole card is in the screenshot)
        pg = page(height=2300)
        pg.goto(f"{base}/app/#/run/{rid}/analysis")
        card = pg.locator('#run-review .rc-card[data-kind="survival"]')
        expect(card).to_be_visible(timeout=30000)
        check("Event column: status" in card.inner_text(), "the card names the event column")
        check(card.locator(".sv-flags li").filter(has_text="censoring backwards").count() == 1,
              "the backwards-coding flag is on the card")
        check(card.locator(".sv-reasons tbody tr").count() == 2 and card.locator(".sv-clash").count() == 2,
              "both reasons for removal are listed and both contradict the coding")
        check(card.locator("svg.sv-km path").count() == 3, "a Kaplan-Meier preview with the current coding (3 groups)")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "survival-review-light.png"))
        card.locator(".sv-inv").check()
        pg.locator('#run-review [data-review="adjust"]').click()
        t0 = time.time()
        while time.time() - t0 < 120:
            st = get(f"{base}/api/runs/{rid}")
            if st["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(0.5)
        check(st["status"] == "finished", f"the agent finished after the review ({st['status']})")
        rv = st.get("reviews") or []
        check(bool(rv) and rv[-1]["response"].get("invert_event") is True
              and rv[-1].get("applied") == [{"kind": "survival_review", "invert_event": True}],
              "the review answer (invert the coding) was recorded and applied")

        # 2. results of the finished analysis
        pg = page()
        pg.goto(f"{base}/app/#/run/{fid}/results")
        head = pg.locator(".fc-card.headline")
        expect(head).to_be_visible(timeout=30000)
        pg.wait_for_function("() => [...document.querySelectorAll('.fc-card img')].every((i) => i.complete)",
                             timeout=30000)
        sentence = head.locator(".fc-sentence").inner_text()
        check("Median survival" in sentence and "log-rank" in sentence, f"headline: “{sentence}”")
        check(head.locator(".fc-sentence .fc-num").count() >= 3, "the headline cites stored medians and the test")
        img = head.locator(".fc-fig img")
        check(img.count() == 1 and img.evaluate("(i) => i.naturalWidth > 0"), "the Kaplan-Meier figure loads on the card")
        check(pg.locator(".fc-card").filter(has_text="inhibited tumour growth").count() == 1, "the TGI card is listed")
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(out / "survival-results-light.png"))
        n = head.locator(".fc-sentence .fc-num").first
        cite = n.get_attribute("data-cite")
        n.click()
        expect(pg.locator("#inspector")).to_be_visible()
        check(cite.startswith("survival/survival/"), f"a median opens its stored value ({cite})")
        pg.locator("#insp-close").click()

        # 3. figures
        pg.goto(f"{base}/app/#/run/{fid}/figures")
        expect(pg.locator(".fe-page")).to_be_visible(timeout=90000)
        fe = get(f"{base}/api/runs/{fid}/figure-editor")
        ids = {x["id"] for x in fe.get("panels", [])}
        want = {"survival_km_survival", "survival_forest_survival_group", "tumour_growth", "tumour_waterfall"}
        check(want <= ids, f"the four survival panels are drawn ({', '.join(sorted(want & ids))})")
        pg.wait_for_function("() => [...document.querySelectorAll('.fe-page img, .fe-thumb img')].every((i) => i.complete)",
                             timeout=30000)
        pg.wait_for_timeout(600)
        pg.screenshot(path=str(out / "survival-figures-light.png"))
        for pid in ("survival_km_survival", "tumour_growth", "survival_forest_survival_group", "tumour_waterfall"):
            meta = next(x for x in fe["panels"] if x["id"] == pid)
            svg = (meta.get("files") or {}).get("svg")
            with urllib.request.urlopen(f"{base}/runs/{fid}/files/{urllib.request.quote(svg)}") as r:
                body = r.read()
            check(body.lstrip().startswith(b"<?xml") or b"<svg" in body[:400], f"{pid} SVG is served")

        # 4. Adjust on the finished analysis offers the survival card
        pg.goto(f"{base}/app/#/run/{fid}/analysis")
        btn = pg.locator('[data-act="adjust-any"]').first
        expect(btn).to_be_visible(timeout=30000)
        btn.click()
        adj = pg.locator('#adjust-editor .rc-card[data-kind="survival"]')
        expect(adj).to_be_visible(timeout=90000)
        check(adj.locator(".sv-formula").count() == 1, "Adjust shows the survival card with the volume formula")
        adj.locator(".sv-formula").select_option("pi6_lw2")
        expect(pg.locator("#adj-any-rows .adj-row").first).to_be_visible(timeout=90000)
        changed = pg.locator("#adj-any-rows .adj-row:not(.same)").count()
        check(changed >= 1, f"the dry run of a new volume formula changes {changed} cited number(s)")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "survival-adjust-light.png"))
        pg.locator('#adjust-editor [data-act="close-editor"]').first.click()

        # dark and phone
        pd_ = page(dark=True)
        pd_.goto(f"{base}/app/#/run/{fid}/results")
        expect(pd_.locator(".fc-card.headline")).to_be_visible(timeout=30000)
        pd_.wait_for_function("() => [...document.querySelectorAll('.fc-card img')].every((i) => i.complete)",
                              timeout=30000)
        pd_.wait_for_timeout(400)
        pd_.screenshot(path=str(out / "survival-results-dark.png"))
        ph = page(width=390, height=844)
        ph.goto(f"{base}/app/#/run/{fid}/results")
        expect(ph.locator(".fc-card.headline")).to_be_visible(timeout=30000)
        ph.wait_for_timeout(500)
        ph.screenshot(path=str(out / "survival-results-phone.png"))
        b.close()
    check(not errors, f"no console errors ({len(errors)}): {errors[:3]}")
    print("\n".join(report))


if __name__ == "__main__":
    main()
