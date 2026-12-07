"""Walk through the 3-D features in Chromium against a running demo server, check what each should do, and screenshot
it. Fails on any console error, page error or failed request.

    .venv/bin/python desktop/dev/demo_server.py --home <scratch>/ba-3d --port 8816 &
    cd <scratch> && uv run --no-project --with playwright --with numpy python <repo>/project/desktop/dev/viewer3d_walkthrough.py \
        --url http://127.0.0.1:8816 --out <repo>/project/desktop/screenshots/redesign

1. Raw data: the z-stack's large preview is the 3-D viewer: orthogonal slices at the voxel aspect, then the 3-D view,
   turned by dragging; the objects as outlines on the slices and as surfaces in 3-D; clicking one shows its measurements.
2. A movie: rendered on the server (MP4 when there is an encoder, always the PNG frames), downloaded; a WebM recorded in
   the browser from the frames.
3. Marks: + on three nuclei and − on background on the XY slice, the live preview on the visible slices, the whole stack
   from the marks, then "Save as a step": the new version's bench has "Find the nuclei from your marks", and Adjust
   (a higher object probability) dry-runs it and applies a new version that replays it.
4. The movie as a step: Figures lists it with its provenance.
"""

import argparse
import json
import struct
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from playwright.sync_api import sync_playwright

TITLE = "Organoid nuclei in 3-D, Ki67 and FISH"
STACK = "ctl1"


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def get_bin(url):
    with urllib.request.urlopen(url) as r:
        b = r.read()
    n = struct.unpack("<I", b[:4])[0]
    return json.loads(b[4:4 + n]), b[4 + n:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8816")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    dl = Path(tempfile.mkdtemp(prefix="v3d-downloads-"))       # the downloaded movie files, outside the repository
    runs = {}
    for x in sorted(get(f"{args.url}/api/runs")["runs"], key=lambda r: r.get("started") or 0):
        if x["status"] == "finished":
            runs[x["title"]] = x["id"]
    rid = runs[TITLE]
    errors, report = [], []

    def check(cond, what):
        report.append(("ok  " if cond else "FAIL") + " " + what)
        print(report[-1], flush=True)
        if not cond:
            raise AssertionError(what)

    # nuclei and background on the middle plane, from the run's own labels (where a scientist would paint)
    lh, lb = get_bin(f"{args.url}/api/runs/{rid}/v3d/labels?stack={STACK}&axis=z&index=15")
    H, W = lh["shape"]
    import numpy as np
    lab = np.frombuffer(lb[:H * W * 2], np.uint16).reshape(H, W)
    ids = [int(v) for v in np.unique(lab) if v]
    sizes = {i: int((lab == i).sum()) for i in ids}
    big = sorted(ids, key=lambda i: -sizes[i])[1:4]
    plus = [tuple(np.argwhere(lab == i).mean(0)) for i in big]
    r = 9                                   # background: no object within 9 pixels (a box sum over the labels)
    cs = np.pad((lab > 0).astype(np.int32), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    ys, xs = np.mgrid[r:H - r, r:W - r]
    s = cs[ys + r + 1, xs + r + 1] - cs[ys - r, xs + r + 1] - cs[ys + r + 1, xs - r] + cs[ys - r, xs - r]
    cand = np.argwhere(s == 0) + r
    rng = np.random.default_rng(0)
    minus = [tuple(cand[k]) for k in rng.choice(len(cand), 3, replace=False)]

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])

        def page(theme="light", w=1440, h=960):
            ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, color_scheme=theme,
                                      accept_downloads=True)
            pg = ctx.new_page()
            pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e} (after: {report[-1] if report else 'start'})"))
            pg.on("response", lambda r: errors.append(f"HTTP {r.status} {r.request.method} {r.url}")
                  if r.status >= 400 else None)
            return pg

        def until(pg, js, timeout=90.0):
            t0 = time.time()
            while time.time() - t0 < timeout:
                if pg.evaluate(js):
                    return
                pg.wait_for_timeout(200)
            raise AssertionError(f"timed out waiting for {js}")

        def shot(pg, name, el=None):
            (pg.locator(el) if el else pg).screenshot(path=str(out / name))
            report.append(f"     screenshot {name}")

        def canvas_lit(pg, sel):
            return pg.evaluate("""(sel) => { const c = document.querySelector(sel); if (!c) return 0;
              const t = document.createElement('canvas'); t.width = 64; t.height = 64; const g = t.getContext('2d');
              g.drawImage(c, 0, 0, 64, 64); const d = g.getImageData(0, 0, 64, 64).data; let n = 0;
              for (let i = 0; i < d.length; i += 4) if (d[i] + d[i + 1] + d[i + 2] > 60) n++; return n / 4096; }""", sel)

        # ---- 1. Raw data: the viewer
        pg = page()
        pg.goto(f"{args.url}/app/#/run/{rid}/raw")
        pg.wait_for_selector(f'.rd-card[data-rd-file="{STACK}.ome.tif"]', timeout=60000)
        pg.click(f'.rd-card[data-rd-file="{STACK}.ome.tif"]')
        pg.wait_for_selector('#rd-view [data-v3d] canvas[data-c="xy"]', timeout=60000)
        until(pg, "document.querySelector('#rd-view [data-tag=\"xy\"]')?.textContent.startsWith('z ')")
        pg.wait_for_timeout(600)
        check(canvas_lit(pg, '#rd-view canvas[data-c="xy"]') > 0.01, "XY slice drawn at full resolution")
        dims = pg.evaluate("""() => ['xy','xz','yz'].map(k => { const r = document.querySelector(`#rd-view [data-panel="${k}"]`).getBoundingClientRect(); return [r.width, r.height]; })""")
        # 176 x 176 voxels of 0.3 um and 30 planes of 1 um: XZ is 52.8 x 30 um, so its height / width = 0.57
        ratio = dims[1][1] / dims[1][0]
        check(abs(ratio - 30 / 52.8) < 0.06, f"XZ panel at the voxel aspect (height/width {ratio:.2f}, expected 0.57)")
        check(pg.locator('#rd-view .v3d-ch').count() == 3, "three channels with their own contrast")
        shot(pg, "v2-3d-raw-slices.png", "#rd-detail")
        # the plane slider moves the XY plane
        pg.evaluate("""() => { const s = document.querySelector('#rd-view [data-v3d-plane="xy"]'); s.value = 22; s.dispatchEvent(new Event('input', {bubbles: true})); }""")
        until(pg, "document.querySelector('#rd-view [data-tag=\"xy\"]').textContent.startsWith('z 23')")
        check(True, "the XY plane slider moves to plane 23")
        # 3-D view, turned by dragging
        pg.click('#rd-view [data-v3d-tab="3d"]')
        pg.wait_for_selector('#rd-view canvas[data-c="gl"]')
        pg.wait_for_timeout(800)
        lit0 = canvas_lit(pg, '#rd-view canvas[data-c="gl"]')
        check(lit0 > 0.02, f"3-D volume rendered ({lit0:.2f} of the view lit)")
        box = pg.locator('#rd-view canvas[data-c="gl"]').bounding_box()
        before = pg.evaluate("() => document.querySelector('#rd-view canvas[data-c=\"gl\"]').toDataURL().length")
        pg.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        pg.mouse.down()
        for k in range(12):
            pg.mouse.move(box["x"] + box["width"] / 2 + 12 * k, box["y"] + box["height"] / 2 + 3 * k)
            pg.wait_for_timeout(30)
        pg.mouse.up()
        pg.wait_for_timeout(500)
        after = pg.evaluate("() => document.querySelector('#rd-view canvas[data-c=\"gl\"]').toDataURL().length")
        check(before != after, "dragging turns the 3-D view")
        shot(pg, "v2-3d-raw-volume.png", "#rd-detail")
        # surfaces: the objects in 3-D, and a click shows the measurements
        until(pg, "!!document.querySelector('#rd-view .v3d-ov:not([hidden]) input')")
        pg.wait_for_timeout(1500)
        pg.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        pg.wait_for_timeout(500)
        if pg.locator('#rd-view [data-v3d-pop]:not([hidden])').count() == 0:
            # the centre may fall between objects: try a few points
            for dx, dy in ((40, 0), (-40, 0), (0, 40), (0, -40), (60, 60), (-60, -60)):
                pg.mouse.click(box["x"] + box["width"] / 2 + dx, box["y"] + box["height"] / 2 + dy)
                pg.wait_for_timeout(300)
                if pg.locator('#rd-view [data-v3d-pop]:not([hidden])').count():
                    break
        check(pg.locator('#rd-view [data-v3d-pop]:not([hidden])').count() == 1, "clicking a surface shows the object's measurements")
        pop = pg.locator('#rd-view [data-v3d-pop]').inner_text()
        check("Volume" in pop and "µm³" in pop, f"its volume in µm³ ({pop.splitlines()[0]})")
        shot(pg, "v2-3d-surfaces.png", "#rd-detail")
        # slices with outlines
        pg.click('#rd-view [data-v3d-tab="slices"]')
        pg.wait_for_selector('#rd-view canvas[data-c="xy"]')
        pg.wait_for_timeout(900)
        shot(pg, "v2-3d-slices-overlay.png", "#rd-detail")
        pg.click('#rd-view [data-v3d-tab="mip"]')
        pg.wait_for_timeout(700)
        check(canvas_lit(pg, '#rd-view canvas[data-c="mip"]') > 0.02, "maximum-intensity projection drawn")
        pg.click('#rd-view [data-v3d-tab="slices"]')
        pg.wait_for_timeout(600)

        # ---- 2. a movie
        pg.click('#rd-view [data-movie-open]')
        pg.wait_for_selector('dialog.mv-dialog[open]')
        pg.select_option('dialog.mv-dialog select[name="size"]', "960x540")
        pg.fill('dialog.mv-dialog input[name="seconds"]', "2")
        pg.fill('dialog.mv-dialog input[name="fps"]', "12")
        pg.select_option('dialog.mv-dialog select[name="quality"]', "draft")
        pg.fill('dialog.mv-dialog input[name="title"]', "ctl1, DAPI Ki67 FISH")
        pg.click('dialog.mv-dialog [data-mv-render]')
        pg.wait_for_selector('dialog.mv-dialog .mv-result', timeout=180000)
        has_mp4 = pg.locator('dialog.mv-dialog video.mv-video').count() == 1
        check(pg.locator('dialog.mv-dialog a:has-text("PNG frames")').count() == 1, "the PNG frames are offered")
        pg.wait_for_timeout(700)
        shot(pg, "v2-3d-movie-dialog.png", "dialog.mv-dialog")
        with pg.expect_download() as d:
            pg.click('dialog.mv-dialog a:has-text("PNG frames")')
        zp = dl / "frames.zip"
        d.value.save_as(zp)
        with zipfile.ZipFile(zp) as z:
            names = z.namelist()
            info = json.loads(z.read("movie.json"))
        check(len([n for n in names if n.endswith(".png")]) == 24 and info["size"] == [960, 540],
              f"PNG frames downloaded: {len(names) - 1} frames at {info['size']}")
        if has_mp4:
            with pg.expect_download() as d:
                pg.click('dialog.mv-dialog a:has-text("Download MP4")')
            mp = dl / "movie.mp4"
            d.value.save_as(mp)
            check(mp.stat().st_size > 10000 and mp.read_bytes()[4:8] == b"ftyp", f"MP4 (H.264) downloaded, {mp.stat().st_size // 1024} KB")
        pg.click('dialog.mv-dialog [data-mv-webm]')
        pg.wait_for_selector('dialog.mv-dialog [data-mv-rec] a[download]', timeout=60000)
        with pg.expect_download() as d:
            pg.click('dialog.mv-dialog [data-mv-rec] a[download]')
        wb = dl / ("browser." + d.value.suggested_filename.split(".")[-1])
        d.value.save_as(wb)
        check(wb.stat().st_size > 5000, f"recorded in the browser: {wb.name}, {wb.stat().st_size // 1024} KB")
        pg.click('dialog.mv-dialog footer [data-mv-close]')

        # ---- 3. marks on the slices
        pg.evaluate("""() => { const s = document.querySelector('#rd-view [data-v3d-plane="xy"]'); s.value = 15; s.dispatchEvent(new Event('input', {bubbles: true})); }""")
        until(pg, "document.querySelector('#rd-view [data-tag=\"xy\"]').textContent.startsWith('z 16')")
        bar_y = pg.locator('#rd-view canvas[data-c="xy"]').bounding_box()["y"]

        def to_px(y, x):
            cv = pg.locator('#rd-view canvas[data-c="xy"]').bounding_box()
            return cv["x"] + (x + 0.5) * cv["width"] / W, cv["y"] + (y + 0.5) * cv["height"] / H

        def stroke(y, x, dx=4):
            a, b = to_px(y, x - dx), to_px(y, x + dx)
            pg.mouse.move(*a)
            pg.mouse.down()
            for t in range(1, 7):
                pg.mouse.move(a[0] + (b[0] - a[0]) * t / 6, a[1] + (b[1] - a[1]) * t / 6)
                pg.wait_for_timeout(15)
            pg.mouse.up()
            pg.wait_for_timeout(120)
        pg.click('#rd-view [data-mk-tool="plus"]')
        check(abs(pg.locator('#rd-view canvas[data-c="xy"]').bounding_box()["y"] - bar_y) < 1,
              "choosing a marking tool does not move the slices")
        for y, x in plus:
            stroke(y, x, 3)
        pg.click('#rd-view [data-mk-tool="minus"]')
        for y, x in minus:
            stroke(y, x, 5)
        n_marks = pg.locator('#rd-view .mk-list li').count()
        if n_marks != 6:
            shot(pg, "debug-marks.png", "#rd-detail")
        check(n_marks == 6, f"six marks listed (3 on objects, 3 on background): {n_marks}")
        until(pg, "(document.querySelector('#rd-view [data-mk-status]')||{}).textContent.startsWith('Preview from')", 60)
        check(True, "live preview on the visible slices: " + pg.locator('#rd-view [data-mk-status]').inner_text())
        pg.click('#rd-view [data-mk-tool="look"]')
        pg.wait_for_timeout(500)
        shot(pg, "v2-3d-marks-preview.png", "#rd-detail")
        pg.click('#rd-view [data-mk="run"]')
        pg.wait_for_selector('#rd-view .mk-done', timeout=120000)
        res = pg.locator('#rd-view .mk-done').inner_text()
        check("objects" in res, f"the whole stack from the marks: {res.split('.')[0]}")
        pg.wait_for_timeout(900)
        shot(pg, "v2-3d-marks-run.png", "#rd-detail")
        pg.click('#rd-view [data-mk="save"]')
        pg.wait_for_url("**/analysis", timeout=30000)
        new_id = pg.url.split("#/run/")[1].split("/")[0]
        t0 = time.time()
        while time.time() - t0 < 240:
            st = get(f"{args.url}/api/runs/{new_id}")
            if st["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(1)
        check(st["status"] == "finished", f"the new version with the marked step finished ({new_id})")
        pg.goto(f"{args.url}/app/#/run/{new_id}/analysis")
        pg.wait_for_selector("#bench .bench-grid", timeout=60000)
        until(pg, "!!document.querySelector('#bench-steps .bs-step')")
        names = pg.locator("#bench-steps .bs-name").all_inner_texts()
        check("Find the nuclei from your marks" in names, f"the step in the bench: {names}")
        check(sum(n == "Measure the 3-D objects" for n in names) == 1, "measuring runs once, after the marked segmentation")
        pg.locator("#bench-steps .bs-step", has=pg.locator(".bs-name", has_text="Find the nuclei from your marks")).first.click()
        until(pg, "(document.querySelector('#bench-result .bp-title')||{}).textContent === 'Find the nuclei from your marks'")
        pg.wait_for_selector('#bench-result [data-v3d] canvas[data-c="xy"]', timeout=60000)
        pg.wait_for_timeout(1200)
        labels = pg.locator("#bench-adjust .bp-name").all_inner_texts()
        check("Object probability" in labels and "Nucleus diameter" in labels, f"its parameters in words: {labels[:6]}")
        shot(pg, "v2-3d-bench-marked.png")
        # Adjust: a higher object probability, a dry run that replays the marks, then a new version
        pg.evaluate("""() => { const bp = [...document.querySelectorAll('#bench-adjust .bp')].find(b => b.querySelector('.bp-name').textContent === 'Object probability');
          const r = bp.querySelector('input[type=range]'); r.value = 0.7; r.dispatchEvent(new Event('input', {bubbles: true})); }""")
        until(pg, "(document.querySelector('#ba-status')||{}).textContent.startsWith('Dry run,')", 240)
        check(True, "dry run of the marked step: " + pg.locator("#ba-status").inner_text())
        shot(pg, "v2-3d-bench-dryrun.png")
        pg.click('#bench-adjust [data-bench="apply"]')
        t0 = time.time()
        while new_id in pg.url and time.time() - t0 < 30:          # the app opens the new version
            pg.wait_for_timeout(200)
        adj_id = pg.url.split("#/run/")[1].split("/")[0]
        t0 = time.time()
        while time.time() - t0 < 240:
            st = get(f"{args.url}/api/runs/{adj_id}")
            if st["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(1)
        check(st["status"] == "finished" and not (st.get("meta") or {}).get("errors"), f"Adjust replayed it as a new version ({adj_id})")
        doc = get(f"{args.url}/api/runs/{adj_id}/bench")
        seg = next(s for s in doc["steps"] if s["op"] == "ihc3d_segment_marked")
        thr = next(p for p in seg["params"] if p["key"] == "probability_threshold")
        check(thr["value"] == 0.7 and len(seg["args"]["marks"]) == 6, "the new version's step: probability 0.7, the same six marks")

        # ---- 4. the movie as a step, listed in Figures
        pg.goto(f"{args.url}/app/#/run/{adj_id}/analysis")
        pg.wait_for_selector("#bench .bench-grid", timeout=60000)
        pg.locator("#bench-steps .bs-step", has=pg.locator(".bs-name", has_text="Find the nuclei from your marks")).first.click()
        pg.wait_for_selector('#bench-result [data-movie-open]', timeout=60000)
        pg.click('#bench-result [data-movie-open]')
        pg.wait_for_selector('dialog.mv-dialog[open]')
        pg.check('dialog.mv-dialog input[name="mode"][value="zsweep"]', force=True)
        pg.select_option('dialog.mv-dialog select[name="size"]', "960x540")
        pg.click('dialog.mv-dialog [data-mv-save]')
        pg.wait_for_url("**/figures", timeout=30000)
        mv_id = pg.url.split("#/run/")[1].split("/")[0]
        t0 = time.time()
        while time.time() - t0 < 240:
            st = get(f"{args.url}/api/runs/{mv_id}")
            if st["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(1)
        check(st["status"] == "finished", f"the version with the movie step finished ({mv_id})")
        pg.goto(f"{args.url}/app/#/run/{mv_id}/figures")
        pg.wait_for_selector("#movie-list .mv-card", timeout=60000)
        card = pg.locator("#movie-list .mv-card").first.inner_text()
        check("Made by" in card and "Step" in card and "Make a movie" in card, "Figures lists the movie with the step that made it")
        pg.locator("#movie-list").scroll_into_view_if_needed()
        pg.wait_for_timeout(600)
        shot(pg, "v2-3d-figures-movie.png", "#movie-list")
        # dark mode
        pd = page("dark")
        pd.goto(f"{args.url}/app/#/run/{rid}/raw")
        pd.wait_for_selector(f'.rd-card[data-rd-file="{STACK}.ome.tif"]', timeout=60000)
        pd.click(f'.rd-card[data-rd-file="{STACK}.ome.tif"]')
        pd.wait_for_selector('#rd-view canvas[data-c="xy"]', timeout=60000)
        pd.wait_for_timeout(1200)
        shot(pd, "v2-3d-dark.png")
        browser.close()
    check(not errors, "no console errors:\n  " + "\n  ".join(errors[:20]))
    print("\n".join(report))


if __name__ == "__main__":
    main()
