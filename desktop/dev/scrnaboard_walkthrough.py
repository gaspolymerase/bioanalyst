"""Walk through the scRNA-seq working board in Chromium against a running demo server, check what each step should
change, and screenshot it (scale 2). Fails on any console error.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8797 &
    cd /tmp && uv run --no-project --with playwright python <repo>/project/desktop/dev/scrnaboard_walkthrough.py \
        --url http://127.0.0.1:8797 --out <repo>/project/desktop/screenshots/redesign

"PBMC scRNA, treated vs control" → Analysis: the board coloured by cell type; add CD14 from the gene search (the UMAP
is coloured by it, the dot plot has it); the dot plot by cluster; resolution 1.5: the preview's clusters with labels
proposed from the current cell types; rename one; the effect on the report's numbers (dry run, no version); Apply: the
new version's board has the preview's clusters; QC: a stricter genes-per-cell minimum and the cells it keeps; colour
by a sample field and by mitochondrial %; dark theme.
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
    ap.add_argument("--url", default="http://127.0.0.1:8797")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    runs = {x["title"]: x["id"] for x in get(f"{args.url}/api/runs")["runs"]}
    rid = runs[TITLE]
    errors, report = [], []

    def check(cond, what):
        report.append(("ok  " if cond else "FAIL") + " " + what)
        if not cond:
            print("\n".join(report + errors))
            raise AssertionError(what)

    with sync_playwright() as p:
        browser = p.chromium.launch()

        def page(theme="light", w=1500, h=980):
            pg = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=2, color_scheme=theme)
            pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e} (after: {report[-1] if report else 'start'})"))
            return pg

        def until(pg, js, timeout=60.0):
            t0 = time.time()
            while time.time() - t0 < timeout:
                if pg.evaluate(js):
                    return
                pg.wait_for_timeout(100)
            raise AssertionError(f"timed out waiting for {js}")

        def open_board(pg, run):
            pg.goto(f"{args.url}/app/#/run/{run}/analysis")
            pg.wait_for_selector("#scrnaboard .sb-grid", timeout=90000)
            until(pg, "!!document.querySelector('#sb-umap') && document.querySelector('#sb-umap').width > 0")
            pg.wait_for_timeout(400)

        def shot(pg, name, el=None):
            (pg.locator(el) if el else pg).screenshot(path=str(out / name))
            report.append(f"     screenshot {name}")

        pg = page()
        open_board(pg, rid)
        b = get(f"{args.url}/api/runs/{rid}/scrna-board")
        check(pg.locator("#sb-color").input_value() == "cell_type", "coloured by cell type")
        n_leg = pg.locator("#sb-legend .sb-leg").count()
        check(n_leg == len(b["cell_types"]), f"legend lists the {len(b['cell_types'])} cell types")
        check(pg.locator("#sb-dot svg circle").count() > 0, "the dot plot shows the suggested genes")
        shot(pg, "scrna-board-light.png")

        # a gene from the search
        pg.locator("#sb-chips [data-ungene]").first.wait_for()
        pg.fill("#sb-gene-in", "CD1")
        pg.wait_for_selector("#sb-sugg button[data-addgene='CD14']")
        pg.click("#sb-sugg button[data-addgene='CD14']")
        until(pg, "document.querySelector('#sb-color').value === 'gene:CD14'")
        check("CD14" in pg.locator("#sb-dot").inner_text(), "CD14 is in the dot plot and colours the UMAP")
        pg.hover("#sb-umap", position={"x": 300, "y": 220})
        pg.wait_for_timeout(200)
        shot(pg, "scrna-gene-light.png")
        pg.locator("#sb-dot").scroll_into_view_if_needed()
        pg.wait_for_timeout(200)
        shot(pg, "scrna-dotplot-light.png", ".sb-center")
        pg.click("[data-dotby='cluster']")
        check(pg.locator("#sb-dot .sb-dot-row").count() == len(b["clusters"]), "the dot plot by cluster")

        # a different resolution: the preview
        pg.evaluate("document.querySelector('#sb-umap').scrollIntoView({block: 'center'})")
        pg.fill(".sb-res input[type=number]", "1.5")
        pg.wait_for_selector(".sb-pstat", timeout=60000)
        until(pg, "document.querySelector('#sb-color').value === 'preview'")
        prev = get(f"{args.url}/api/runs/{rid}/scrna-board")      # unchanged: a preview writes nothing
        check(prev["params"]["resolution"] == b["params"]["resolution"], "the preview changes nothing stored")
        n_prev = pg.locator(".sb-ctable tbody tr").count()
        check(n_prev > len(b["clusters"]), f"resolution 1.5 previews {n_prev} clusters (now {len(b['clusters'])})")
        # rename the CD14 monocyte clusters of the preview "classical monocyte"
        mono = pg.locator(".sb-ctable input.sb-lab[value='CD14 monocyte']")
        check(mono.count() >= 1, "the preview proposes CD14 monocyte for some clusters")
        for k in range(mono.count()):            # the value attribute stays as drawn, so nth(k) is stable
            mono.nth(k).fill("classical monocyte")
        until(pg, "document.querySelector('#sb-legend').innerText.includes('classical monocyte')")
        pg.evaluate("document.querySelector('#scrnaboard').scrollIntoView({block: 'start'})")
        pg.wait_for_timeout(200)
        check("labeled" in pg.locator(".sb-what").inner_text(), "Apply says what it will do")
        shot(pg, "scrna-resolution-light.png")
        ids = {x["id"] for x in get(f"{args.url}/api/runs")["runs"]}
        pg.click("[data-sb='effect']")
        pg.wait_for_selector(".sb-effect", timeout=120000)
        check("nothing saved" in pg.locator("#sb-apply").inner_text(), "the effect comes from a dry run")
        check({x["id"] for x in get(f"{args.url}/api/runs")["runs"]} == ids, "no new version from the dry run")
        shot(pg, "scrna-effect-light.png", "#sb-apply")

        # Apply: a new version with the preview's clusters
        pg.click("[data-sb='apply']")
        until(pg, f"!location.hash.includes('{rid}')", timeout=30)
        new = pg.evaluate("location.hash").split("/")[2]
        t0 = time.time()
        while time.time() - t0 < 240:
            st = get(f"{args.url}/api/runs/{new}")["status"]
            if st in ("finished", "stopped", "error"):
                break
            time.sleep(1)
        check(st == "finished", f"the new version finished ({st})")
        pg.goto(f"{args.url}/app/#/run/{new}/analysis")
        pg.wait_for_selector("#scrnaboard .sb-grid", timeout=90000)
        nb = get(f"{args.url}/api/runs/{new}/scrna-board")
        check(len(nb["clusters"]) == n_prev and nb["params"]["resolution"] == 1.5,
              f"the new version has the preview's {n_prev} clusters at resolution 1.5")
        check(any(c["label"] == "classical monocyte" for c in nb["clusters"]) and
              not any(c["label"] == "CD14 monocyte" for c in nb["clusters"]), "and the label given")
        check({t["name"] for t in nb["cell_types"]} == {t["name"] for t in b["cell_types"]} - {"CD14 monocyte"}
              | {"classical monocyte"}, "the cell types are the old ones, with the rename")
        until(pg, "document.querySelector('#sb-umap').width > 0")
        pg.wait_for_timeout(400)
        shot(pg, "scrna-new-version-light.png")

        # QC on the first version (not applied)
        pg.close()
        pg = page()
        open_board(pg, rid)
        pg.click("[data-sbtab='qc']")
        pg.fill("input[data-th='min_genes']", "420")
        pg.wait_for_selector("#sb-panel table td.chg", timeout=30000)
        check(pg.locator(".sb-what").count() == 1, "Apply lists the QC change")
        check("cell types carried over" in pg.locator(".sb-what").inner_text(), "a QC change carries the cell types over")
        pg.select_option("#sb-color", "qc:pct_mito")
        pg.wait_for_timeout(300)
        shot(pg, "scrna-qc-light.png")
        pg.click("[data-sb='reset']")
        f = b["group_field"]
        pg.select_option("#sb-color", f"field:{f}")
        check(pg.locator("#sb-legend .sb-leg").count() == 2, f"coloured by {f}: two groups")
        pg.close()

        pg = page("dark")
        open_board(pg, rid)
        pg.fill(".sb-res input[type=number]", "1.0")
        pg.wait_for_selector(".sb-pstat", timeout=60000)
        shot(pg, "scrna-board-dark.png")
        pg.close()
        browser.close()
    print("\n".join(report))
    if errors:
        print("\n".join(errors))
        raise SystemExit("console errors")
    print("no console errors")


if __name__ == "__main__":
    main()
