"""Walk through BenchAnalyst beyond the standard pipeline in Chromium against desktop/dev/demo_beyond.py, check each
part, and screenshot it (desktop/screenshots/redesign/v2-auto-*.png). Fails on any console error.

    .venv/bin/python desktop/dev/demo_beyond.py --home <scratch>/ba-beyond --port 8825 &
    cd <scratch> && uv run --no-project --with playwright python <repo>/project/desktop/dev/beyond_walkthrough.py \
        --url http://127.0.0.1:8825 --data <scratch>/ba-beyond-data/pbmc-auto --out <repo>/project/desktop/screenshots/redesign

1. The scRNA analysis's "Name the cell types": the labelled UMAP of the named populations by default, the marker dot
   plot, clusters and samples one tab away.
2. The scientist's sentence in the composer ("labeled population figures and the DEG in each population compared to
   disease and control"): Adjust proposes the DE steps, one per population with enough donors, with their parameters
   and why; the labelled UMAP is shown.
3. Run as new version: the new version's DE steps show their volcano and the genes up and down in every population.
4. The start sheet with Auto checked; the Auto run finishes on its own and its report has "Also found".
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

TITLE = "PBMC scRNA, treated vs control"
SENTENCE = ("I want to see labeled population figures and also the DEG in each population compared to disease and "
            "control")


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8825")
    ap.add_argument("--data", required=True, help="the folder to start the Auto run on")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    errors, report = [], []

    def check(cond, what):
        report.append(("ok  " if cond else "FAIL") + " " + what)
        print(report[-1], flush=True)
        if not cond:
            raise AssertionError(what)

    def runs():                       # the first analysis of each title (new versions keep the title)
        out = {}
        for x in sorted(get(f"{args.url}/api/runs")["runs"], key=lambda r: r.get("started") or 0):
            out.setdefault(x["title"], x)
        return out

    with sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
        pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        pg.on("response", lambda r: errors.append(f"HTTP {r.status} {r.request.method} {r.url}") if r.status >= 400 else None)

        def until(js, timeout=90.0):
            t0 = time.time()
            while time.time() - t0 < timeout:
                if pg.evaluate(js):
                    return
                pg.wait_for_timeout(200)
            raise AssertionError(f"timed out waiting for {js}")

        def open_bench(rid):
            pg.goto(f"{args.url}/app/#/run/{rid}/analysis")
            pg.wait_for_selector("#bench .bench-grid", timeout=90000)
            until("!!document.querySelector('#bench-steps .bs-step')")
            pg.wait_for_timeout(500)

        def select(name):
            pg.locator("#bench-steps .bs-step", has=pg.locator(".bs-name", has_text=name)).first.click()
            until(f"(document.querySelector('#bench-result .bp-title')||{{}}).textContent === {json.dumps(name)}")
            pg.wait_for_timeout(400)

        def shot(name, el=None):
            (pg.locator(el) if el else pg).screenshot(path=str(out / name))
            report.append(f"     screenshot {name}")

        def tabs():
            return pg.locator("#bench-result .br-kinds button").all_inner_texts()

        # ---- 1. Name the cell types shows the named populations
        rid = runs()[TITLE]["id"]
        open_bench(rid)
        select("Name the cell types")
        src = pg.locator("#bench-result .br-fig img").get_attribute("src")
        check("scrna_umap.png" in src, f"Name the cell types opens on the labelled UMAP ({src.split('/')[-1]})")
        t = tabs()
        check(t[:2] == ["Cell types", "Marker genes"] and "Clusters" in t and "Samples" in t,
              f"markers, clusters and samples one tab away: {t}")
        shot("v2-auto-name-step.png")
        pg.locator("#bench-result .br-kinds button", has_text="Clusters").first.click()
        pg.wait_for_timeout(300)
        check("scrna_umap_cluster.png" in pg.locator("#bench-result .br-fig img").get_attribute("src"), "the clusters tab")
        select("Check cell quality")
        check("scrna_qc.png" in pg.locator("#bench-result .br-fig img").get_attribute("src"), "QC violins with thresholds")
        shot("v2-auto-qc-step.png")

        # ---- 2. the sentence proposes the DE steps
        pg.fill("#composer-text", SENTENCE)
        pg.press("#composer-text", "Enter")
        until("!!document.querySelector('#bench-adjust .addsteps .as-step')", timeout=60)
        n_steps = pg.locator("#bench-adjust .as-step").count()
        names = pg.locator("#bench-adjust .as-step b").all_inner_texts()
        check(n_steps >= 3 and all(x.startswith("Differential expression in") for x in names),
              f"Adjust proposes {n_steps} DE steps: {names}")
        chips = pg.locator("#bench-adjust .as-step").first.locator(".chip").all_inner_texts()
        check(any("vs" in c for c in chips) and any("replicates" in c for c in chips), f"with their parameters: {chips}")
        check(pg.locator("#bench-adjust .as-why").count() == n_steps, "and why")
        check("scrna_umap.png" in pg.locator("#bench-result .br-fig img").get_attribute("src"),
              "the labelled populations shown (already drawn)")
        check("not usable" not in pg.locator("#bench-adjust").inner_text(), "no 'not usable' note")
        shot("v2-auto-adjust-steps.png")

        # ---- 3. apply: the new version's volcanoes
        before = set(runs())
        pg.locator("#bench-adjust [data-addsteps='apply']").click()
        until("location.hash.includes('/analysis') && !location.hash.includes(" + json.dumps(rid) + ")", timeout=30)
        nid = pg.evaluate("decodeURIComponent(location.hash.split('/')[2])")
        t0 = time.time()
        while time.time() - t0 < 240:
            st = get(f"{args.url}/api/runs/{nid}")
            if st["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(1)
        check(st["status"] == "finished", f"the new version {nid} finished ({st['status']})")
        open_bench(nid)
        des = [x for x in pg.locator("#bench-steps .bs-name").all_inner_texts() if x.startswith("Differential expression")]
        check(len(des) >= 1 + n_steps, f"the new version has the added DE steps: {des}")
        select(des[-1])
        check("scrna_volcano_" in pg.locator("#bench-result .br-fig img").get_attribute("src"), f"{des[-1]}: its volcano")
        shot("v2-auto-volcano.png")
        pg.locator("#bench-result .br-kinds button", has_text="All populations").first.click()
        pg.wait_for_timeout(300)
        check("scrna_de_summary_" in pg.locator("#bench-result .br-fig img").get_attribute("src"),
              "the genes up and down in every population")
        shot("v2-auto-de-summary.png")
        _ = before

        # ---- 4. Auto mode from the start sheet
        pg.goto(f"{args.url}/app/#/new")
        pg.wait_for_selector("#new-form input[type=file]")
        files = sorted(str(f) for f in Path(args.data).iterdir() if f.is_file())
        pg.fill("#f-title", "PBMC scRNA, Auto")
        pg.set_input_files("#new-form input[type=file]", files)
        pg.wait_for_selector("#ss-dialog .ss-auto", timeout=60000)
        pg.locator("#ss-dialog [data-ss-auto]").check()
        check(pg.locator("#ss-dialog .ss-auto.on").count() == 1, "the start sheet's Auto option")
        shot("v2-auto-start-sheet.png", "#ss-dialog .ss-card")
        pg.locator("#ss-dialog [data-ss='start']").click()
        until("location.hash.includes('#/run/')", timeout=30)
        aid = pg.evaluate("decodeURIComponent(location.hash.split('/')[2])")
        t0 = time.time()
        while time.time() - t0 < 300:
            st = get(f"{args.url}/api/runs/{aid}")
            if st["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(1)
        check(st["status"] == "finished" and not st.get("review"), f"the Auto run finished without stopping ({st['status']})")
        meta = st.get("meta") or {}
        check(meta.get("run_mode") == "auto" and (meta.get("explore") or {}).get("calls"),
              f"it explored: {len((meta.get('explore') or {}).get('calls') or [])} steps")
        pg.goto(f"{args.url}/app/#/run/{aid}/results")
        pg.wait_for_selector("#report-details summary", timeout=60000)
        if not pg.evaluate("document.querySelector('#report-details').open"):
            pg.locator("#report-details summary").click()
        until("(document.querySelector('#report-details')||{}).innerText.includes('Also found')", timeout=30)
        check(True, "the report's Also found section is shown (Results, Full report)")
        loc = pg.locator("#report-details").get_by_text("Also found (exploratory)").first
        loc.scroll_into_view_if_needed()
        pg.wait_for_timeout(400)
        shot("v2-auto-also-found.png")
        open_bench(aid)
        n = sum(1 for x in pg.locator("#bench-steps .bs-name").all_inner_texts() if x.startswith("Differential expression"))
        check(n >= 3, f"the exploration's steps are on the bench: {n} DE steps")
        shot("v2-auto-run-bench.png")
        browser.close()
    real = [e for e in errors if "favicon" not in e]
    check(not real, "no console errors" + (": " + "; ".join(real[:5]) if real else ""))
    print("\n".join(report))


if __name__ == "__main__":
    main()
