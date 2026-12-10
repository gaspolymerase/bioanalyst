"""Walk through the notebook (notebook.js, web_notebook.py, kernel.py) in Chromium against a running demo server.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-nb --port 8793 &
    python desktop/dev/notebook_walkthrough.py --url http://127.0.0.1:8793 --out desktop/screenshots/redesign

"PBMC scRNA, treated vs control": a single-cell step's "Open as code" opens the analysis as cells (one per recorded
step, CodeMirror editors); Run all runs them in the kernel with no error and draws the UMAP and the dot plot; a cell
edited in the editor (a renamed cell type) runs; Use labels reads each cluster's label and makes a new version that
carries it. Fails on any console or HTTP error.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

TITLE = "PBMC scRNA, treated vs control"


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8793")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    base, out = args.url, Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rid = {x["title"]: x["id"] for x in sorted(get(f"{base}/api/runs")["runs"], key=lambda r: r.get("started") or 0)
           if x["status"] == "finished"}[TITLE]
    errors, report = [], []

    def check(cond, what):
        report.append(("ok  " if cond else "FAIL") + " " + what)
        print(report[-1], flush=True)
        if not cond:
            raise AssertionError(what)

    def until(pg, js, timeout=180.0):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if pg.evaluate(js):
                return
            time.sleep(0.3)
        raise AssertionError(f"timed out waiting for {js}")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
        pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        pg.on("response", lambda r: errors.append(f"HTTP {r.status} {r.request.method} {r.url}") if r.status >= 400 else None)
        pg.goto(f"{base}/app/#/run/{rid}/analysis")
        pg.wait_for_selector("#bench [data-nb='open']", timeout=60000)
        pg.locator("#bench [data-nb='open']").first.click()
        until(pg, "document.querySelectorAll('#nb-sheet .nb-code .cm-editor').length > 3")
        n = pg.evaluate("document.querySelectorAll('#nb-sheet .nb-code').length")
        check(pg.evaluate("[...document.querySelectorAll('#nb-sheet .nb-code .cm-content')].some((e) => e.textContent.includes('s.process('))"),
              f"the analysis opens as code cells, one per step ({n})")
        pg.locator("#nb-sheet [data-nb='run-all']").click()
        until(pg, f"[...document.querySelectorAll('#nb-sheet .nb-code .nb-count')].filter((c) => /\\[\\d+\\]/.test(c.textContent)).length === {n} || !!document.querySelector('#nb-sheet .nb-error')")
        check(not pg.evaluate("!!document.querySelector('#nb-sheet .nb-error')"), "Run all redoes the analysis with no error")
        check(pg.evaluate("document.querySelectorAll('#nb-sheet .nb-fig').length") >= 2, "the UMAP and the dot plot are drawn")
        pg.evaluate("document.querySelectorAll('#nb-sheet .nb-fig')[0].scrollIntoView({ block: 'center' })")
        pg.screenshot(path=str(out / "notebook-light.png"))
        # edit the last cell in its editor: a renamed cell type
        last = pg.locator("#nb-sheet .nb-code").last
        last.locator(".cm-content").click()
        pg.keyboard.press("Meta+a")
        pg.keyboard.type("adata.obs['my_labels'] = adata.obs['ba_cell_type'].astype(str).replace({'T cell': 'T lymphocyte'})")
        pg.keyboard.press("Escape")
        last.locator("[data-nb='run']").click()
        until(pg, "!document.querySelector('#nb-sheet .nb-running')")
        check(not pg.evaluate("!!document.querySelector('#nb-sheet .nb-error')"), "an edited cell runs")
        pg.locator("#nb-sheet [data-nb='labels']").click()
        pg.locator("#nb-labels [data-nb='labels-read']").click()
        until(pg, "!document.querySelector('#nb-labels [data-nb=\"labels-apply\"]').disabled", 30)
        check("T lymphocyte" in pg.locator("#nb-lab-out").inner_text(), "Use labels reads each cluster's label")
        pg.locator("#nb-labels [data-nb='labels-apply']").click()
        pg.wait_for_url(lambda u: f"/run/{rid}/" not in u, timeout=30000)
        new = pg.url.split("#/run/")[1].split("/")[0]
        for _ in range(360):
            if get(f"{base}/api/runs/{new}")["status"] in ("finished", "error", "stopped"):
                break
            time.sleep(0.5)
        check(get(f"{base}/api/runs/{new}")["status"] == "finished", "the new version with the labels finished")
        check(not errors, f"no console or HTTP errors ({errors[:3]})")
        browser.close()


if __name__ == "__main__":
    main()
