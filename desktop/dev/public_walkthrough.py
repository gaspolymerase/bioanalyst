"""Walk through Public data and paper reproduction in Chromium against a running demo server, on a real paper and
real public data (needs the internet), check each step and screenshot it (scale 2). Fails on any console error.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8797 &
    cd /tmp && uv run --no-project --with playwright python <repo>/project/desktop/dev/public_walkthrough.py \
        --url http://127.0.0.1:8797 --out <repo>/project/desktop/screenshots/redesign

1. Public data: search single-cell databases for myocardial infarction; open a CELLxGENE collection (its files).
2. Reproduce Kuppe et al. 2022 (Nature, doi:10.1038/s41586-022-05060-x): the parameters read from its methods, each
   with its sentence; the CELLxGENE collection it points to; choose the ischemic-zone snRNA dataset; fetch and run the
   paper pipeline (no model).
3. The run's Results: the reproduction card (ARI with the authors' labels, each type's share); its Analysis: the scRNA
   working board on the paper's data.
"""

import argparse
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

DOI = "10.1038/s41586-022-05060-x"


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8797")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    errors, report = [], []

    def check(cond, what):
        report.append(("ok  " if cond else "FAIL") + " " + what)
        if not cond:
            print("\n".join(report + errors))
            raise AssertionError(what)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page(viewport={"width": 1500, "height": 980}, device_scale_factor=2)
        pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(f"pageerror: {e} (after: {report[-1] if report else 'start'})"))

        def until(js, timeout=60.0):
            t0 = time.time()
            while time.time() - t0 < timeout:
                if pg.evaluate(js):
                    return
                pg.wait_for_timeout(200)
            raise AssertionError(f"timed out waiting for {js}")

        def shot(name, el=None):
            (pg.locator(el) if el else pg).screenshot(path=str(out / name))
            report.append(f"     screenshot {name}")

        # 1. search
        pg.goto(f"{args.url}/app/#/public")
        pg.wait_for_selector("#pub-search", timeout=30000)
        check(pg.locator("#nav-public.on").count() == 1, "Public data is in the sidebar")
        pg.click("[data-pubgroup='scrna']")
        pg.fill("#pub-search input[name=q]", "myocardial infarction")
        pg.click("#pub-search button")
        pg.wait_for_selector(".pub-group", timeout=120000)
        groups = pg.locator(".pub-group-h b").all_inner_texts()
        check(any("CELLxGENE" in g for g in groups) and any("GEO" in g for g in groups), f"single-cell databases searched: {groups}")
        check(pg.locator(".pub-hit").count() > 3, "hits listed")
        shot("public-search-light.png")
        cx = pg.locator(".pub-group", has_text="CELLxGENE").locator(".pub-hit").first
        cx.click()
        pg.wait_for_selector(".pub-files", timeout=60000)
        check(pg.locator(".pub-f").count() > 0, "a CELLxGENE collection's files (h5ad per dataset)")
        shot("public-record-light.png")

        # 2. reproduce a paper
        pg.goto(f"{args.url}/app/#/public")
        pg.wait_for_selector("#pub-repro-form")
        pg.fill("#pub-repro-form input[name=paper]", DOI)
        pg.click("#pub-repro-form button")
        pg.wait_for_selector(".pub-params", timeout=180000)
        params = pg.locator(".pub-params tbody tr").count()
        check(params >= 5, f"{params} parameters read from the methods, each with its sentence")
        check("less than 300 genes" in pg.locator(".pub-params").inner_text(), "the QC sentence is quoted")
        check(pg.locator(".pub-chip.differs").count() >= 1, "methods the paper used that BenchAnalyst does differently")
        check(pg.locator(".pub-ds", has_text="CELLxGENE").count() >= 1, "the CELLxGENE collection it points to")
        pg.wait_for_timeout(300)
        shot("reproduce-paper-light.png")
        # the ischemic-zone snRNA dataset only
        n = pg.locator(".pub-h5").count()
        for k in range(n):                       # each click redraws the list: find the boxes again every time
            cb = pg.locator(".pub-h5").nth(k)
            want = "Ischemia-snRNA" in cb.locator("xpath=ancestor::tr").inner_text()
            if cb.is_checked() != want:
                cb.click()
                pg.wait_for_timeout(200)
        chosen = [pg.locator(".pub-h5").nth(k).locator("xpath=ancestor::tr").inner_text()
                  for k in range(pg.locator(".pub-h5").count()) if pg.locator(".pub-h5").nth(k).is_checked()]
        check(len(chosen) == 1 and "Ischemia-snRNA" in chosen[0], f"the ischemic-zone snRNA dataset chosen ({len(chosen)})")
        pg.click("[data-pub='run']")
        until("location.hash.startsWith('#/run/')", timeout=600)
        rid = pg.evaluate("location.hash").split("/")[2]
        t0 = time.time()
        while time.time() - t0 < 900:
            st = get(f"{args.url}/api/runs/{urllib.parse.quote(rid)}")["status"]
            if st in ("finished", "stopped", "error"):
                break
            time.sleep(2)
        check(st == "finished", f"the paper pipeline finished ({st})")

        # 3. the results and the board
        pg.goto(f"{args.url}/app/#/run/{rid}/results")
        pg.wait_for_selector(".repro-card", timeout=120000)
        txt = pg.locator(".repro-card").inner_text()
        check("ARI with the authors' labels" in txt, "the reproduction card compares with the authors' labels")
        r = get(f"{args.url}/api/runs/{rid}/reproduction")
        lab = next(t for t in r["targets"] if t["what"] == "author_labels")
        check(lab["ari"] is not None and lab["ari"] > 0.5, f"ARI {lab['ari']} with the authors' cell types")
        check(all(p["same"] for p in r["parameters"]), "every parameter used as the paper states")
        pg.wait_for_timeout(400)
        shot("reproduce-result-light.png")
        pg.goto(f"{args.url}/app/#/run/{rid}/analysis")
        pg.wait_for_selector("#scrnaboard .sb-grid", timeout=240000)
        until("document.querySelector('#sb-umap') && document.querySelector('#sb-umap').width > 0", timeout=60)
        pg.wait_for_timeout(500)
        shot("reproduce-board-light.png")
        browser.close()
    print("\n".join(report))
    if errors:
        print("\n".join(errors))
        raise SystemExit("console errors")
    print("no console errors")


if __name__ == "__main__":
    main()
