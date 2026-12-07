"""Walk through the design-system-2 shell in Chromium against a running demo server, check it, and screenshot it.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-v2 --port 8812 &
    uv run --no-project --with playwright python desktop/dev/shell_v2_walkthrough.py --url http://127.0.0.1:8812 \
        --out desktop/screenshots/redesign

Checks (fails on the first that does not hold, and on any console error, page error or failed request):
  - the header and the stage strand at each of the five stages: real links in order, the one on screen marked
    aria-current="step" with the enzyme mark, each stage's state in words for screen readers, the focus ring visible
    when tabbing onto a stage; #/run/<id>/labeling opens Labels (it showed Results);
  - the composer floating over the bottom of the workspace at 1440x900 and 1024x768, with the last line of a long stage
    scrolled clear above it;
  - attaching a file (the attach button and a drop) shows its chip with name, kind and size, and the server lists it;
    removing the chip removes it from the message;
  - the Raw data previews of flow, calcium, multiplex, gel, bulk RNA-seq, scRNA and survival demo runs: a grid of
    previews and a large preview of the selected file (an image, a density plot, a table, cell counts);
  - dark mode, and the small mark at 16 and 32 px.
Screenshots: v2-shell-*.png (scale 2).
"""

import argparse
import json
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

MARK = """<!doctype html><meta charset="utf-8"><style>
body { margin: 0; font: 13px system-ui; display: grid; grid-template-columns: 1fr 1fr; }
section { padding: 18px 22px; display: flex; gap: 22px; align-items: center; }
.light { background: #FBFCFE; color: #102A4C; } .dark { background: #0B1726; color: #E6F0FA; }
figure { margin: 0; display: grid; justify-items: center; gap: 6px; }
</style>
<section class="light"><figure><img src="/app/brand/benchanalyst-mark.svg" width="16" height="16" alt=""><span>16</span></figure>
<figure><img src="/app/brand/benchanalyst-mark.svg" width="32" height="32" alt=""><span>32</span></figure>
<figure><img src="/app/brand/benchanalyst-mark.svg" width="28" height="28" alt=""><span>28, sidebar</span></figure>
<figure><img src="/app/brand/benchanalyst-icon.svg" width="64" height="64" alt=""><span>icon</span></figure></section>
<section class="dark"><figure><img src="/app/brand/benchanalyst-mark.svg" width="16" height="16" alt=""><span>16</span></figure>
<figure><img src="/app/brand/benchanalyst-mark.svg" width="32" height="32" alt=""><span>32</span></figure>
<figure><img src="/app/brand/benchanalyst-mark-dark.svg" width="32" height="32" alt=""><span>32, dark</span></figure>
<figure><img src="/app/brand/benchanalyst-icon-dark.svg" width="64" height="64" alt=""><span>icon, dark</span></figure></section>"""

RAW = {  # demo run title -> (file to select, what its large preview shows)
    "Ifng KO cohort 1": ("m1.fcs", "#rd-view img"),
    "GCaMP6s cultures, KO vs WT": ("ko1_fov1.ome.tif", "#rd-plane"),
    "Cytokine multiplex, plate 1": ("Plate1_xponent.csv", "#rd-view table"),
    "Ifng KO genotyping gel": ("gel1.tif", "#rd-view img"),
    "Bulk RNA-seq, treated vs control": ("salmon.merged.gene_counts.tsv", "#rd-view table"),
    "PBMC scRNA, treated vs control": ("s1.h5ad", ".rd-cells"),
    "MC38 efficacy: survival and tumour growth": ("survival.csv", "#rd-view table"),
}


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8812")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    base = args.url
    runs = {x["title"]: x["id"] for x in get(f"{base}/api/runs")["runs"]}
    report, problems = [], []

    def check(ok, what):
        report.append(("ok   " if ok else "FAIL ") + what)
        assert ok, what

    with sync_playwright() as p:
        b = p.chromium.launch()

        def page(w=1440, h=900, dark=False):
            ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2,
                                color_scheme="dark" if dark else "light")
            pg = ctx.new_page()
            pg.on("console", lambda m: problems.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: problems.append(f"page error: {e}"))
            pg.on("response", lambda r: problems.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)
            return pg

        def shot(pg, name, **kw):
            pg.screenshot(path=str(out / f"v2-shell-{name}.png"), **kw)

        def open_stage(pg, rid, stage, wait=".sg-item.current"):
            pg.goto(f"{base}/app/#/run/{rid}/{stage}")
            pg.wait_for_selector(wait, timeout=20000)
            pg.wait_for_timeout(900)

        # ---------------------------------------------------------------- header and strand at each stage
        pg = page()
        flow = runs["Ifng KO cohort 1"]
        names = ["Raw data", "Labels", "Analysis", "Results", "Figures"]
        for i, stage in enumerate(["raw", "label", "analysis", "results", "figures"]):
            open_stage(pg, flow, stage)
            links = pg.locator("#run-tabs a[data-stage]")
            check(links.count() == 5, f"strand at {stage}: five stage links")
            check([pg.locator("#run-tabs .sg-label").nth(k).inner_text() for k in range(5)] == names, f"strand at {stage}: in order")
            cur = pg.locator('#run-tabs a[aria-current="step"]')
            check(cur.count() == 1 and cur.get_attribute("data-stage") == stage, f"strand at {stage}: aria-current on it")
            check(pg.locator(".sg-item.current .sg-mark").count() == 1, f"strand at {stage}: the enzyme mark on it")
            sr = cur.locator(".sr-only").inner_text()
            check(f"stage {i + 1} of 5" in sr and any(w in sr for w in ("done", "not done yet", "running now")),
                  f"strand at {stage}: its state in words ({sr.strip()})")
            shot(pg, f"strand-{stage}", clip={"x": 240, "y": 0, "width": 1200, "height": 112})
        shot(pg, "figures-1440")
        # keyboard focus on the strand is visible
        open_stage(pg, flow, "results")
        pg.focus('#run-tabs a[data-stage="analysis"]')
        pg.keyboard.press("Shift+Tab")
        pg.keyboard.press("Tab")
        focused = pg.evaluate("document.activeElement.dataset.stage")
        ring = pg.evaluate("getComputedStyle(document.activeElement).outlineStyle")
        check(focused == "analysis" and ring != "none", "strand: keyboard focus lands on a stage with a visible ring")
        shot(pg, "strand-focus", clip={"x": 240, "y": 0, "width": 1200, "height": 112})
        # an analysis waiting at its Labels checkpoint: the chains part after Raw data and stay zipped ahead
        open_stage(pg, runs["Lung T cells, KO vs WT"], "label")
        check(pg.locator("#run-tabs .sg-chain.fork").count() == 1 and pg.locator("#run-tabs .sg-chain.zipped").count() >= 2,
              "strand: parted behind, the fork, zipped ahead (a run waiting at Labels)")
        shot(pg, "strand-zipped", clip={"x": 240, "y": 0, "width": 1200, "height": 112})
        shot(pg, "labels-checkpoint-1440")
        # the Labeling URL of a finished calcium run opens Labels
        cal = runs["GCaMP6s cultures, KO vs WT"]
        pg.goto(f"{base}/app/#/run/{cal}/labeling")
        pg.wait_for_selector("#run-root", timeout=20000)
        pg.wait_for_timeout(800)
        check(pg.get_attribute("#run-root", "data-stage") == "label", "#/run/<calcium>/labeling opens Labels")

        # ---------------------------------------------------------------- the composer docked, never over the content
        for w, h in ((1440, 900), (1024, 768)):
            pg = page(w, h)
            open_stage(pg, cal, "analysis", wait="#composer-text")
            pg.wait_for_timeout(1200)
            geo = pg.evaluate("""() => {
              const c = document.querySelector('#composer').getBoundingClientRect();
              const s = document.querySelector('.ascroll'); const r = s.getBoundingClientRect();
              s.scrollTop = s.scrollHeight;
              const last = document.querySelector('#run-body').getBoundingClientRect().bottom;
              const hit = document.elementFromPoint(c.left + 40, c.top + c.height / 2);
              return { cTop: c.top, cBottom: c.bottom, sBottom: r.bottom, last, vh: innerHeight, vw: innerWidth,
                       docW: document.documentElement.scrollWidth, inComposer: !!(hit && hit.closest('#composer-wrap')) };
            }""")
            # the composer floats over the bottom of the content since 2026-12-05 (ask_walkthrough.py checks every stage)
            check(geo["vh"] - geo["cBottom"] <= 24, f"{w}x{h}: the composer floats at the bottom (bottom {geo['cBottom']:.0f} of {geo['vh']})")
            check(geo["last"] <= geo["cTop"] + 1, f"{w}x{h}: scrolled to the end, the last line is above the composer")
            check(geo["inComposer"], f"{w}x{h}: nothing is drawn over the composer")
            check(geo["docW"] <= geo["vw"], f"{w}x{h}: no horizontal overflow")
            shot(pg, f"composer-{w}")

        # ---------------------------------------------------------------- attachments: the button and a drop
        pg = page()
        open_stage(pg, flow, "results", wait="#composer-text")
        with tempfile.TemporaryDirectory() as tmp:
            note = Path(tmp) / "gating_methods.md"
            note.write_text("# Methods\n\nGated on FSC-A, then PI negative.\n")
            pg.set_input_files("#composer-file", str(note))
            chip = pg.locator(".att-chip.ready").first
            expect(chip).to_be_visible(timeout=10000)
            check("gating_methods.md" in chip.inner_text() and "Paper" in chip.inner_text(), "attach button: the chip shows name and kind")
        pg.evaluate("""() => {
          const dt = new DataTransfer();
          dt.items.add(new File(['sample,group\\nm1,WT\\nm3,KO\\n'], 'groups.csv', { type: 'text/csv' }));
          const z = document.querySelector('#composer-wrap .composer');
          for (const t of ['dragenter', 'dragover', 'drop']) z.dispatchEvent(new DragEvent(t, { dataTransfer: dt, bubbles: true }));
        }""")
        expect(pg.locator(".att-chip.ready", has_text="groups.csv")).to_be_visible(timeout=10000)
        check("Table" in pg.locator(".att-chip", has_text="groups.csv").inner_text(), "drop onto the composer: the chip shows a table")
        pg.fill("#composer-text", "Use the attached methods for the gating.")
        shot(pg, "attach-1440")
        listed = [a["name"] for a in get(f"{base}/api/runs/{flow}/attachments")["attachments"]]
        check("gating_methods.md" in listed and "groups.csv" in listed, "the server lists both attachments")
        pg.click('.att-chip:has-text("groups.csv") .att-x')
        check(pg.locator(".att-chip", has_text="groups.csv").count() == 0, "removing a chip takes it off the message")
        check(pg.locator("#composer-ctx").inner_text().startswith("On: Results"), "the context chip names the stage")

        # ---------------------------------------------------------------- raw-data previews
        for title, (fname, sel) in RAW.items():
            rid = runs[title]
            pg = page()
            open_stage(pg, rid, "raw", wait=".rd-card")
            pg.click(f'.rd-card[data-rd-file="{fname}"]')
            pg.wait_for_selector(sel, timeout=20000)
            pg.wait_for_function("() => [...document.querySelectorAll('#rd-view img')].every((i) => i.complete && i.naturalWidth > 0)",
                                 timeout=20000)
            pg.wait_for_timeout(1200)
            n = pg.locator(".rd-card").count()
            check(n >= 2, f"raw data of {title}: a grid of {n} previews and the large preview of {fname}")
            if title.startswith("GCaMP6s"):
                pg.locator("#rd-plane").fill("120")
                pg.wait_for_timeout(800)
                check("Frame 120 of 600" in pg.locator("#rd-plane-word").inner_text(), "calcium movie: the frame scrubber")
            slug = title.split(",")[0].split(":")[0].lower().replace(" ", "-")
            shot(pg, f"raw-{slug}")
        pg = page(1024, 768)
        open_stage(pg, runs["GCaMP6s cultures, KO vs WT"], "raw", wait=".rd-card")
        pg.wait_for_timeout(1500)
        shot(pg, "raw-calcium-1024")

        # ---------------------------------------------------------------- dark mode, and the marks
        pg = page(dark=True)
        open_stage(pg, cal, "raw", wait=".rd-card")
        pg.wait_for_timeout(1500)
        shot(pg, "dark-raw")
        open_stage(pg, flow, "results", wait="#composer-text")
        pg.wait_for_timeout(1800)
        shot(pg, "dark-results")
        open_stage(pg, cal, "analysis", wait="#composer-text")
        pg.wait_for_timeout(1500)
        shot(pg, "dark-analysis")
        pg = page(760, 150)
        pg.set_content(MARK.replace('src="/app/', f'src="{base}/app/'))
        pg.wait_for_timeout(500)
        shot(pg, "marks")
        b.close()

    report += [f"FAIL {x}" for x in problems]
    print("\n".join(report))
    if problems:
        raise SystemExit(f"{len(problems)} console errors or failed requests")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"done in {time.time() - t0:.0f} s")
