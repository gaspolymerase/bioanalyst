"""Walk through the redesigned Results (finding cards, 7A) and Settings (grouped lists, 8A) in Chromium against a running
demo server, check them, and screenshot them (light, dark, phone; scale 2).

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8795 &
    uv run --no-project --with playwright python desktop/dev/redesign_walkthrough.py --url http://127.0.0.1:8795 \
        --out desktop/screenshots/redesign

First it lets the two demo analyses that wait for the scientist finish (the lung KO vs WT analysis at its Labeling and
Plan checkpoints, the spleen analysis at its gate review), approving what the agent proposed, so a flow comparison with
a test and an experiment with a finished analysis exist. Then: Results of four assays (flow, qPCR, plate reader, ELISA)
show finding cards whose numbers open the inspector and whose figures load; the experiment overview leads with the
latest analysis's headline; Settings has its six categories, its search filters rows across them, and a change is
saved (read back from the API) and reset. Fails on any console error.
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


def post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json"},
                                 method="POST")
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def finish_waiting(base, runs, report):
    """Approve the checkpoints and reviews the demo leaves open, as the scientist would, and wait for the runs."""
    for title in ("Lung T cells, KO vs WT", "Spleen T cells, first pass"):
        rid = runs[title]
        for _ in range(4):
            st = get(f"{base}/api/runs/{rid}")
            if st["status"] in ("finished", "stopped", "error"):
                break
            if st.get("review"):
                post(f"{base}/api/runs/{rid}/review", {"decision": "approve"})
            time.sleep(1.5)
        t0 = time.time()
        while time.time() - t0 < 90:
            st = get(f"{base}/api/runs/{rid}")
            if st["status"] in ("finished", "stopped", "error"):
                break
            if st.get("review"):
                post(f"{base}/api/runs/{rid}/review", {"decision": "approve"})
            time.sleep(0.5)
        report.append(f"{'ok  ' if st['status'] == 'finished' else 'FAIL'} {title}: {st['status']}")
        assert st["status"] == "finished", (title, st["status"], st.get("error"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8795")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    base = args.url
    report, errors = [], []
    runs = {x["title"]: x["id"] for x in get(f"{base}/api/runs")["runs"]}
    finish_waiting(base, runs, report)

    def check(ok, what):
        report.append(("ok  " if ok else "FAIL") + " " + what)
        assert ok, what

    with sync_playwright() as p:
        b = p.chromium.launch()

        def page(width=1440, height=900, dark=False):
            ctx = b.new_context(viewport={"width": width, "height": height}, device_scale_factor=2,
                                color_scheme="dark" if dark else "light")
            pg = ctx.new_page()
            pg.on("console", lambda m: m.type == "error" and errors.append(f"{m.text} @ {pg.url}"))
            pg.on("pageerror", lambda e: errors.append(f"{e} @ {pg.url}"))
            return pg

        def results(pg, title, shot=None, full=False):
            pg.goto(f"{base}/app/#/run/{runs[title]}/results")
            head = pg.locator(".fc-card.headline")
            expect(head).to_be_visible(timeout=30000)
            pg.wait_for_function("() => [...document.querySelectorAll('.fc-card img')].every((i) => i.complete)", timeout=20000)
            pg.wait_for_timeout(400)
            nums = head.locator(".fc-sentence .fc-num")
            sentence = head.locator(".fc-sentence").inner_text()
            check(nums.count() >= 1, f"{title}: the headline “{sentence}” cites {nums.count()} stored value(s)")
            img = head.locator(".fc-fig img")
            check(img.count() == 1 and img.evaluate("(i) => i.naturalWidth > 0"), f"{title}: the headline's figure loads")
            if shot:
                pg.screenshot(path=str(out / f"{shot}.png"), full_page=full)
            return head

        pg = page()
        # Results: flow comparison with a test (Welch), the number opens where it came from
        head = results(pg, "Lung T cells, KO vs WT")
        check("higher in" in head.locator(".fc-sentence").inner_text(), "flow: the headline states the direction of the difference")
        check("Welch" in head.locator(".fc-stats").inner_text(), "flow: the statistics line names the stored test")
        check(head.locator(".fc-checks li").count() >= 2, "flow: what was checked is listed (normality, the design)")
        pg.screenshot(path=str(out / "results-flow-light.png"))
        n = head.locator(".fc-sentence .fc-num").first
        cite = n.get_attribute("data-cite")
        n.click()
        expect(pg.locator("#inspector")).to_be_visible()
        expect(pg.locator("#insp-body .insp-id")).to_have_text(cite)
        check(True, f"flow: clicking {n.inner_text()} opens the stored value {cite} in the inspector")
        pg.screenshot(path=str(out / "results-inspector-light.png"))
        pg.locator("#insp-close").click()
        pg.locator(".fc-card.headline .fc-details > summary").click()
        expect(pg.locator(".fc-card.headline .fc-dl").first).to_be_visible()
        check(pg.locator(".fc-card.headline .fc-dl.samples .fc-num").count() == 6, "flow: the details list every sample's stored value")
        pg.locator("#fc-notes > summary").click()
        pg.locator("#fc-steps > summary").click()
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "results-flow-details-light.png"), full_page=True)

        # qPCR, plate reader, ELISA (and the blot and the imaging plate, less shown)
        head = results(pg, "LPS qPCR", "results-qpcr-light")
        check("-fold" in head.locator(".fc-sentence").inner_text(), "qPCR: the headline gives the fold change")
        check(pg.locator(".fc-card").count() >= 2, "qPCR: one card per target")
        head = results(pg, "Viability IC50s", "results-plate-light")
        check("IC50" in head.locator(".fc-sentence").inner_text(), "plate: the headline gives the IC50s")
        head = results(pg, "IL-6 serum ELISA, plate 3", "results-elisa-light")
        check("Concentrations ranged" in head.locator(".fc-sentence").inner_text(), "ELISA: the headline gives the range")
        results(pg, "FKHR translocation", "results-imaging-light")
        results(pg, "pAKT blot, total protein")

        # the experiment overview leads with its latest analysis's headline
        exps = {x["name"]: x["id"] for x in get(f"{base}/api/library/experiments")["experiments"]}
        pg.goto(f"{base}/app/#/exp/{exps['2026-11-18 spleen']}/overview")
        expect(pg.locator("#exp-headline .fc-card.headline")).to_be_visible(timeout=30000)
        pg.wait_for_function("() => [...document.querySelectorAll('#exp-headline img')].every((i) => i.complete && i.naturalWidth)", timeout=20000)
        top = pg.evaluate("() => document.querySelector('#exp-headline').getBoundingClientRect().top < document.querySelector('.detect-box').getBoundingClientRect().top")
        check(top, "experiment overview: the headline and its figure come before everything else")
        pg.locator("#exp-headline [data-fc-cite]").first.click()
        expect(pg.locator("#inspector")).to_be_visible()
        check(pg.locator("#insp-kind").inner_text() == "Stored value", "experiment overview: a headline number opens from its own run")
        pg.locator("#insp-close").click()
        pg.screenshot(path=str(out / "results-experiment-overview-light.png"))

        # Settings: categories, search, a change saved and read back, then reset
        pg.goto(f"{base}/app/#/settings/model")
        expect(pg.locator(".st-row.provider").first).to_contain_text("Local model", timeout=30000)
        check(pg.locator("#st-nav a[data-cat]").count() == 6, "settings: six categories")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "settings-model-light.png"))
        pg.locator("#st-nav a[data-cat='analysis']").click()
        expect(pg.locator(".st-title")).to_have_text("Analysis")
        sel = pg.locator("select[data-skey='qpcr.method']")
        sel.select_option("pfaffl")
        expect(pg.locator(".st-row[data-row='qpcr.method'] .st-saved")).to_have_text("Saved", timeout=10000)
        lab = get(f"{base}/api/settings")["lab"]
        check(lab.get("qpcr.method") == "pfaffl", "settings: the qPCR method change is saved as the lab default")
        sw = pg.locator(".st-row[data-row='flow.review_gates'] .st-switch")
        sw.click()
        expect(pg.locator(".st-row[data-row='flow.review_gates'] .st-saved")).to_have_text("Saved", timeout=10000)
        check(get(f"{base}/api/settings")["lab"].get("flow.review_gates") is False, "settings: a switch saves (gate review off)")
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(out / "settings-analysis-light.png"))
        pg.locator(".st-row[data-row='flow.review_gates'] .st-switch").click()
        expect(pg.locator(".st-row[data-row='flow.review_gates'] .st-saved")).to_have_text("Saved", timeout=10000)
        pg.locator(".st-row[data-row='qpcr.method'] [data-sreset]").click()
        expect(pg.locator(".st-row[data-row='qpcr.method'] .st-saved")).to_have_text("Saved", timeout=10000)
        lab = get(f"{base}/api/settings")["lab"]
        check("qpcr.method" not in lab and "flow.review_gates" not in lab, "settings: Reset and switching back return to the defaults")
        pg.locator("#st-search").fill("model")
        expect(pg.locator(".st-title")).to_contain_text("matching")
        cats = {c.split(" ›")[0] for c in pg.locator(".st-group h3 .st-crumb").all_inner_texts()}
        check(pg.locator(".st-row").count() >= 3 and len(cats) >= 2,
              f"settings: searching “model” finds {pg.locator('.st-row').count()} rows across {sorted(cats)}")
        pg.screenshot(path=str(out / "settings-search-light.png"))
        pg.locator("#st-search").fill("theme")
        expect(pg.locator(".st-row[data-row='appearance.theme']")).to_be_visible()
        pg.locator("#st-search").fill("")
        pg.locator("#st-nav a[data-cat='lab']").click()
        expect(pg.locator(".st-title")).to_have_text("Lab")     # the Lab page loads its kept choices first
        pg.locator(".st-adv > summary").click()
        expect(pg.locator(".st-row[data-row='engine.address']")).to_be_visible()
        check(True, "settings: the analysis engine sits under Lab › Advanced")
        pg.locator("#st-nav a[data-cat='figures']").click()
        pg.locator("select[data-skey='figures.journal']").select_option("nature")
        expect(pg.locator(".st-row[data-row='figures.journal'] .st-saved")).to_have_text("Saved", timeout=10000)
        check(get(f"{base}/api/settings")["lab"].get("figures.journal") == "nature",
              "settings: the journal preset for new figures is saved as the lab default")
        pg.locator(".st-row[data-row='figures.journal'] [data-sreset]").click()
        for _ in range(40):                          # wait for the reset to reach the server
            if "figures.journal" not in get(f"{base}/api/settings")["lab"]:
                break
            pg.wait_for_timeout(250)
        check("figures.journal" not in get(f"{base}/api/settings")["lab"], "settings: the journal preset resets to the default")
        pg.context.close()

        # dark
        pg = page(dark=True)
        results(pg, "Lung T cells, KO vs WT", "results-flow-dark")
        pg.goto(f"{base}/app/#/settings/analysis")
        expect(pg.locator(".st-title")).to_have_text("Analysis", timeout=30000)
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "settings-dark.png"))
        pg.context.close()

        # phone
        pg = page(390, 844)
        results(pg, "Lung T cells, KO vs WT", "results-phone")
        results(pg, "LPS qPCR", "results-qpcr-phone", full=True)
        pg.goto(f"{base}/app/#/settings/analysis")
        expect(pg.locator(".st-title")).to_have_text("Analysis", timeout=30000)
        wide = pg.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1")
        check(wide, "phone: Settings has no horizontal scroll")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "settings-phone.png"))
        pg.context.close()
        b.close()

    print("\n".join(report))
    if errors:
        print("console errors:\n" + "\n".join(errors))
    assert not errors, errors
    print("no console errors")


if __name__ == "__main__":
    main()
