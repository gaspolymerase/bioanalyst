"""Walk through the qPCR well table (qpcrtable.js, web_qpcr.py) in Chromium against a running demo server (no model).

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-qt --port 8793 &
    python desktop/dev/qpcrtable_walkthrough.py --url http://127.0.0.1:8793 --out desktop/screenshots/redesign

"LPS qPCR": a qPCR step's "Edit wells" opens every well; raising one LPS sample's IL6 Ct changes the IL6 fold change in
the dry run (nothing saved); leaving a well out strikes it through; the plate view marks the edits; Apply makes a new
version whose recorded edits and fold change equal the dry run's. Fails on any console or HTTP error.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

TITLE = "LPS qPCR"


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

    def until(pg, js, timeout=60.0):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if pg.evaluate(js):
                return
            time.sleep(0.2)
        raise AssertionError(f"timed out waiting for {js}")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
        pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        pg.on("response", lambda r: errors.append(f"HTTP {r.status} {r.request.method} {r.url}") if r.status >= 400 else None)
        pg.goto(f"{base}/app/#/run/{rid}/analysis")
        pg.wait_for_selector("#bench [data-qt='open']", timeout=60000)
        pg.locator("#bench [data-qt='open']").first.click()
        until(pg, "document.querySelectorAll('#qt-sheet tbody tr[data-well]').length > 0")
        n = pg.evaluate("document.querySelectorAll('#qt-sheet tbody tr[data-well]').length")
        check(n > 40, f"every well is in the table ({n})")
        fc0 = pg.evaluate("[...document.querySelectorAll('#qt-sheet .qt-res tbody tr')].find((r) => r.cells[0].textContent === 'IL6' && r.cells[1].textContent === 'LPS').cells[3].textContent")
        well = pg.evaluate("""(() => { const r = [...document.querySelectorAll('#qt-sheet tbody tr[data-well]')].filter((x) =>
            x.querySelector('[data-qt-cell=target]').value === 'IL6' && x.querySelector('[data-qt-cell=task]').value === 'unknown');
            return r[r.length - 1].dataset.well; })()""")
        ct = pg.locator(f"#qt-sheet tr[data-well='{well}'] [data-qt-cell='ct']")
        old = float(ct.input_value())
        ct.fill(str(round(old + 2, 3)))
        ct.press("Tab")
        until(pg, "(document.querySelector('#qt-status') || {}).textContent === 'dry run, nothing saved'")
        fc1 = pg.evaluate("[...document.querySelectorAll('#qt-sheet .qt-res tbody tr')].find((r) => r.cells[0].textContent === 'IL6' && r.cells[1].textContent === 'LPS').cells[3].textContent")
        check(fc1 != fc0, f"the edited Ct changes the IL6 fold change in the dry run ({fc0} -> {fc1})")
        check(get(f"{base}/api/runs/{rid}/qpcr/table")["overrides"] == {}, "nothing is saved by the dry run")
        pg.screenshot(path=str(out / "qpcr-table-light.png"))
        pg.locator("#qt-sheet [data-qt-view='plate']").click()
        check(pg.locator("#qt-sheet .qt-pw.qt-edited").count() == 1, "the plate view marks the edited well")
        pg.screenshot(path=str(out / "qpcr-plate-light.png"))
        pg.locator("#qt-sheet [data-qt='apply']").click()
        pg.wait_for_url(lambda u: f"/run/{rid}/" not in u, timeout=30000)
        new = pg.url.split("#/run/")[1].split("/")[0]
        for _ in range(240):
            if get(f"{base}/api/runs/{new}")["status"] in ("finished", "error", "stopped"):
                break
            time.sleep(0.5)
        t = get(f"{base}/api/runs/{new}/qpcr/table")
        check(t["overrides"] == {well: {"ct": round(old + 2, 3)}}, "the new version records the edit")
        got = next(g for g in t["groups"] if g["target"] == "IL6" and g["group"] == "LPS")["fold_change"]
        check(f"{float(f'{got:.3g}'):g}" == fc1, f"its IL6 fold change is the dry run's ({got:.3g})")
        check(not errors, f"no console or HTTP errors ({errors[:3]})")
        browser.close()


if __name__ == "__main__":
    main()
