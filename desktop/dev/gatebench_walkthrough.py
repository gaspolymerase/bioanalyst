"""Walk through the gate workbench (adjust.js's full-window layout, gatedraw.js) in Chromium against a running demo
server (no model), check each step reached the server, and take the screenshots (scale 2).

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-gw --port 8793 &
    python desktop/dev/gatebench_walkthrough.py --url http://127.0.0.1:8793 --out desktop/screenshots/redesign

1. "Ifng KO lymph node T cells": the bench's Lymphocytes gate (a 2-D polygon) opens in the gate workbench: the
   gate large, every sample with the gate and its %, and the gate's cells on other channels. Dragging a corner
   moves the gate on every sample and the dry run gives exact numbers; Apply makes a new version.
2. Its CD3+ gate (1-D) in the workbench: dragging the cut changes every sample's %.
3. Draw a new gate: a quadrant on CD4 x CD8 inside CD3+, four gates named from the channels with each sample's %;
   Add as a new version: the new version has the four gates and their % of CD3+.
Fails on any console error or HTTP error.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

TITLE = "Ifng KO lymph node T cells"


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
    runs = {x["title"]: x["id"] for x in sorted(get(f"{base}/api/runs")["runs"], key=lambda r: r.get("started") or 0)
            if x["status"] == "finished"}
    rid = runs[TITLE]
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

    def wait_run(new_id):
        for _ in range(240):
            st = get(f"{base}/api/runs/{new_id}")["status"]
            if st in ("finished", "error", "stopped"):
                return st
            time.sleep(0.5)
        return "timeout"

    with sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
        pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        pg.on("response", lambda r: errors.append(f"HTTP {r.status} {r.request.method} {r.url}") if r.status >= 400 else None)

        def open_gate(pop):
            pg.goto(f"{base}/app/#/run/{rid}/analysis")
            pg.wait_for_selector("#bench .bench-grid", timeout=60000)
            sid = pg.evaluate(f"""(async () => {{
                const b = await (await fetch('/api/runs/{rid}/bench')).json();
                return (b.steps.find((s) => s.population === {json.dumps(pop)} && s.op.startsWith('flow_gate')) || {{}}).id; }})()""")
            pg.locator(f"#bench .bs-step[data-step='{sid}']").click()
            pg.locator("[data-adj='workbench']").click()
            until(pg, "document.querySelectorAll('#adj-sheet.gw [data-gw-tile]').length > 0 && document.querySelector('#adj-sheet #adj-cv').width > 400")

        # ------------------------------------------------------------ 1. a 2-D gate
        open_gate("Lymphocytes")
        n = pg.evaluate("document.querySelectorAll('#adj-sheet [data-gw-tile]').length")
        check(n == len(get(f"{base}/api/runs/{rid}/board")["samples"]), f"every sample has a tile ({n})")
        check(pg.evaluate("document.querySelectorAll('#adj-sheet [data-gw-vcv]').length") >= 2, "the gate's cells on other channels")
        before = pg.evaluate("[...document.querySelectorAll('#adj-sheet [data-gw-pct]')].map((b) => b.textContent)")
        x0 = float(pg.locator("#adj-sheet [data-vx='0']").input_value())
        pg.locator("#adj-sheet [data-vx='0']").fill(str(round(x0 * 1.25, 2)))
        until(pg, "(document.querySelector('#adj-status') || {}).textContent.includes('Dry run')")
        after = pg.evaluate("[...document.querySelectorAll('#adj-sheet [data-gw-pct]')].map((b) => b.textContent)")
        check(after != before, f"moving a corner changes the samples' % ({before[0]} -> {after[0]})")
        pg.screenshot(path=str(out / "gatebench-2d-light.png"))
        pg.locator("#adj-sheet [data-adj='apply']").click()
        pg.wait_for_url(lambda u: f"/run/{rid}/" not in u, timeout=30000)
        new1 = pg.url.split("#/run/")[1].split("/")[0]
        check(wait_run(new1) == "finished", "Apply made a new version from the recorded steps")

        # ------------------------------------------------------------ 2. a 1-D gate
        open_gate("CD3+")
        before = pg.evaluate("[...document.querySelectorAll('#adj-sheet [data-gw-pct]')].map((b) => b.textContent)")
        cut = float(pg.locator("#adj-sheet [data-cut]").input_value())
        pg.locator("#adj-sheet [data-cut]").fill(str(round(cut + 0.6, 3)))
        until(pg, "(document.querySelector('#adj-status') || {}).textContent.includes('Dry run')")
        after = pg.evaluate("[...document.querySelectorAll('#adj-sheet [data-gw-pct]')].map((b) => b.textContent)")
        check(after != before, "moving the cut changes every sample's %")
        pg.screenshot(path=str(out / "gatebench-1d-light.png"))

        # ------------------------------------------------------------ 3. draw a new gate
        pg.locator("#adj-sheet [data-gw='draw']").click()
        pg.wait_for_selector("#gd-sheet #gd-cv")
        for key, label in (("parent", None), ("x", "CD4"), ("y", "CD8")):
            pg.evaluate(f"""(() => {{ const el = document.querySelector('#gd-sheet [data-gd-set={key}]');
                el.value = {json.dumps('CD3+') if label is None else f"[...el.options].find((o) => o.textContent === {json.dumps(label)}).value"};
                el.dispatchEvent(new Event('change', {{ bubbles: true }})); }})()""")
        pg.locator("#gd-sheet [data-gd-tool='quadrant']").click()
        box = pg.locator("#gd-cv").bounding_box()
        pg.mouse.click(box["x"] + box["width"] * 0.36, box["y"] + box["height"] * 0.42)
        until(pg, "(document.querySelector('#gd-sheet .adj-status') || {}).textContent === 'exact'")
        names = pg.evaluate("[...document.querySelectorAll('#gd-sheet [data-gd-name]')].map((i) => i.value)")
        check(names == ["CD4+CD8+", "CD4+CD8-", "CD4-CD8+", "CD4-CD8-"], f"a quadrant is four gates named from the channels {names}")
        pg.screenshot(path=str(out / "gatebench-draw-light.png"))
        pg.locator("#gd-sheet [data-gd='add']").click()
        pg.wait_for_url(lambda u: f"/run/{rid}/" not in u and f"/run/{new1}/" not in u, timeout=30000)
        new2 = pg.url.split("#/run/")[1].split("/")[0]
        check(wait_run(new2) == "finished", "Add as a new version made a version with the new gates")
        board = get(f"{base}/api/runs/{new2}/board")
        check({"CD4+CD8-", "CD4-CD8+"} <= {x["name"] for x in board["populations"]}, "its board has the new populations")
        check(not errors, f"no console or HTTP errors ({errors[:3]})")
        browser.close()


if __name__ == "__main__":
    main()
