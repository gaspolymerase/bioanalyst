"""Walk through bulk RNA-seq and proteomics in Chromium against a running demo server, check them, and screenshot
them (light, dark; scale 2). Fails on any console error.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8804 &
    uv run --no-project --with playwright python desktop/dev/omics_walkthrough.py --url http://127.0.0.1:8804 \
        --out desktop/screenshots/redesign

1. The bulk RNA-seq analysis waiting at its design review: the card shows the PCA, the samples with their QC (the
   planted outlier marked), the contrasts and the model; ticking the outlier and applying reruns the test without it
   and the analysis finishes.
2. The finished bulk RNA-seq analysis: the Results headline cites the stored numbers of genes, its volcano loads, the
   sex-mismatch note is listed; the Figures stage shows the omics panels; Adjust rebuilds the design card.
3. The finished proteomics analysis: Results headline and figure, the imputation check, the Figures stage.
"""

import argparse
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BULK = "Bulk RNA-seq, treated vs control"
PROT = "Proteomics, treated vs control"
REVIEW = "Bulk RNA-seq, waiting for the design review"


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8804")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    base = args.url
    report, errors = [], []

    def check(ok, what):
        report.append(("ok  " if ok else "FAIL") + " " + what)
        assert ok, what

    runs = {x["title"]: x["id"] for x in get(f"{base}/api/runs")["runs"]}
    for t in (BULK, PROT, REVIEW):
        check(t in runs, f"the demo has the run “{t}”")
    rid = runs[REVIEW]
    t0 = time.time()
    while time.time() - t0 < 120:
        st = get(f"{base}/api/runs/{rid}")
        if (st.get("review") or {}).get("kind") == "omics":
            break
        time.sleep(0.5)
    check((st.get("review") or {}).get("kind") == "omics", "the bulk RNA-seq run waits at its design review")
    outlier = (st["review"].get("outliers") or [None])[0]
    check(outlier is not None, f"the review names the planted outlier ({outlier})")

    with sync_playwright() as p:
        b = p.chromium.launch()

        def page(width=1440, height=900, dark=False):
            ctx = b.new_context(viewport={"width": width, "height": height}, device_scale_factor=2,
                                color_scheme="dark" if dark else "light")
            pg = ctx.new_page()
            pg.on("console", lambda m: m.type == "error" and errors.append(f"{m.text} @ {pg.url}"))
            pg.on("pageerror", lambda e: errors.append(f"{e} @ {pg.url}"))
            return pg

        # 1. the design review card
        pg = page()
        pg.goto(f"{base}/app/#/run/{rid}/analysis")
        card = pg.locator("#run-review .rc-card[data-kind='omics']")
        expect(card).to_be_visible(timeout=30000)
        check(card.locator("svg.om-pca circle.om-pt").count() == 8, "review: the PCA shows the 8 samples")
        rows = card.locator("table.om-samples tbody tr")
        check(rows.count() == 8, "review: one row per sample with its group and QC")
        check(card.locator("tr.warnrow").filter(has_text=outlier).count() == 1, f"review: {outlier} is marked as the outlier")
        check(card.locator("input.om-c").count() == 1 and "treated" in card.locator(".om-cons").inner_text(),
              "review: the contrast treated vs control is listed with its number of genes")
        check(card.locator("select.om-method").input_value() == "voom", "review: the method (limma-voom) can be changed")
        pg.locator("#run-review").scroll_into_view_if_needed()
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "bulkrna-review-light.png"))
        card.locator("table.om-samples").scroll_into_view_if_needed()
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "bulkrna-review-samples-light.png"))
        card.locator(f"input.om-ex[data-sample='{outlier}']").check()
        pg.locator("#run-review button[data-review='adjust']").click()
        t0 = time.time()
        while time.time() - t0 < 120:
            st = get(f"{base}/api/runs/{rid}")
            if st["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(0.5)
        check(st["status"] == "finished", f"review: the analysis finishes after the change ({st['status']})")
        rec = json.loads(urllib.request.urlopen(f"{base}/runs/{rid}/files/recipe.json").read())
        check(outlier in (rec.get("excluded") or {}), f"review: {outlier} is excluded as the scientist decided")
        de_ops = [o for o in rec["assays"]["bulkrna"]["ops"] if o["op"] == "de"]
        check(outlier in de_ops[-1]["excluded"], "review: the test was rerun without it")
        pg.goto(f"{base}/app/#/run/{rid}/results")
        expect(pg.locator(".fc-card.headline")).to_be_visible(timeout=30000)
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(out / "bulkrna-after-review-light.png"))

        def results(title, shot, words):
            pg.goto(f"{base}/app/#/run/{runs[title]}/results")
            head = pg.locator(".fc-card.headline")
            expect(head).to_be_visible(timeout=30000)
            pg.wait_for_function("() => [...document.querySelectorAll('.fc-card img')].every((i) => i.complete)",
                                 timeout=20000)
            pg.wait_for_timeout(400)
            sent = head.locator(".fc-sentence").inner_text()
            check(words in sent, f"{title}: the headline says “{sent}”")
            check(head.locator(".fc-sentence .fc-num").count() >= 3, f"{title}: the headline cites the stored numbers")
            img = head.locator(".fc-fig img")
            check(img.count() == 1 and img.evaluate("(i) => i.naturalWidth > 0"), f"{title}: its volcano plot loads")
            pg.screenshot(path=str(out / f"{shot}.png"))
            return head

        # 2. the finished bulk RNA-seq analysis
        head = results(BULK, "bulkrna-results-light", "genes were differentially expressed")
        n = head.locator(".fc-sentence .fc-num").first
        cite = n.get_attribute("data-cite")
        n.click()
        expect(pg.locator("#insp-body .insp-id")).to_have_text(cite)
        check(cite.startswith("bulk/de/"), f"bulk: clicking the number opens the stored value {cite}")
        pg.locator("#insp-close").click()
        pg.locator("#fc-notes > summary").click()
        check("xist" in pg.locator("#fc-notes").inner_text().lower(), "bulk: the sex-mismatch note (XIST/chrY) is listed")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "bulkrna-results-notes-light.png"), full_page=True)

        def figures(title, shot, prefix):
            pg.goto(f"{base}/app/#/run/{runs[title]}/figures")
            expect(pg.locator(".fe-page")).to_be_visible(timeout=60000)
            expect(pg.locator(".fe-cell").first).to_be_visible(timeout=60000)
            pg.wait_for_timeout(800)
            meta = get(f"{base}/runs/{runs[title]}/files/final_figures/panels.json")
            ids = {x["id"] for x in meta["panels"]}
            want = {f"{prefix}_pca", f"{prefix}_correlation", f"{prefix}_volcano_treated_vs_control",
                    f"{prefix}_heatmap_treated_vs_control"}
            check(want <= ids, f"{title}: the figure system drew {sorted(i for i in ids if i.startswith(prefix))}")
            pg.screenshot(path=str(out / f"{shot}.png"))
            cells = pg.locator(".fe-cell")
            if cells.count() > 4:                      # the result panels further down the page
                cells.nth(4).scroll_into_view_if_needed()
                pg.wait_for_timeout(500)
                pg.screenshot(path=str(out / f"{shot.replace('-light', '')}-panels-light.png"))
            return ids

        ids = figures(BULK, "bulkrna-figures-light", "bulk")
        check("bulk_gsea_treated_vs_control" in ids, "bulk: the GSEA running-score panel is drawn")
        pg.goto(f"{base}/app/#/run/{runs[BULK]}/analysis")
        btn = pg.locator("[data-act='adjust-any']")
        expect(btn).to_be_visible(timeout=30000)
        btn.click()
        card = pg.locator("#adjust-editor .rc-card[data-kind='omics']")
        expect(card).to_be_visible(timeout=60000)
        check(card.locator("table.om-samples tbody tr").count() == 8, "bulk: Adjust rebuilds the design card without the model")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "bulkrna-adjust-light.png"))

        # 3. proteomics
        head = results(PROT, "proteomics-results-light", "proteins differed in abundance")
        check("imputed" in head.inner_text(), "proteomics: the card states the hits that depend on imputed values")
        figures(PROT, "proteomics-figures-light", "prot")
        pg.goto(f"{base}/app/#/run/{runs[PROT]}/results")
        expect(pg.locator(".fc-card.headline")).to_be_visible(timeout=30000)
        pg.locator("#fc-notes > summary").click()
        txt = pg.locator("#fc-notes").inner_text().lower()
        check("keratin" in txt and "imputed values" in txt,
              "proteomics: the keratin and imputation notes are listed")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "proteomics-results-notes-light.png"), full_page=True)
        pg.context.close()

        pg = page(dark=True)
        results(BULK, "bulkrna-results-dark", "genes were differentially expressed")
        results(PROT, "proteomics-results-dark", "proteins differed in abundance")
        pg.context.close()
        b.close()

    print("\n".join(report))
    if errors:
        print("console errors:\n" + "\n".join(errors))
    assert not errors, errors
    print("no console errors")


if __name__ == "__main__":
    main()
