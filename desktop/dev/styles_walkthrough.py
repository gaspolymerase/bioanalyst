"""Walk through the built-in styles, "match an example figure" on the user's own example figures, the layout read off
a multi-panel example, and the flow board's remembered view, in Chromium against a running demo server; check each
step reached the stored edit set, and take the screenshots (scale 2). Fails on any console error.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8804 &
    cd /tmp && uv run --no-project --with playwright python <repo>/project/desktop/dev/styles_walkthrough.py \
        --url http://127.0.0.1:8804 --out <repo>/project/desktop/screenshots/redesign

(Run Playwright with --no-project from a folder without pyproject.toml, so uv does not reinstall the package.)

The example figures are the user's (a published paper's), read from --examples (default
~/Code/cs2680-scratch/style-examples); they are pasted into the app only, never saved into the repository, and the
screenshots of the match card leave the pasted image out (they show the card's column only). Without the folder the
paste steps are skipped.

Steps: confirm the checkpoints of "Lung T cells, KO vs WT" (3 KO vs 3 WT) so it finishes; in its Figures stage apply the
built-in style "Violin, open dots · grey vs blue" (violin at n = 3 with the figure check's warning, open circles, grey
vs blue); apply "Bars + paired lines · greens" (no subject column: the figure check says the pairing is missing);
paste r_B and see the S1-like card; paste r_layout_full, see "Layout found: 3 rows (3 · 2 · 2 panels)", preview and
apply it; on the flow board of "Ifng KO lymph node T cells" change the plot type, axes, scale, overlay, population and
sample, leave, come back (and reload): the view is kept; "Reset view".
"""

import argparse
import base64
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

S1 = "builtin-violin-open-grey-blue"
S3 = "builtin-bars-paired-greens"
EIGHT = "Ifng KO lymph node T cells"


def call(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"}, method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def finish_checkpoint_run(base):
    runs = {x["title"]: x for x in call(f"{base}/api/runs")["runs"]}
    rid = next(r["id"] for t, r in runs.items() if t.startswith("Lung T cells"))
    for _ in range(400):
        st = call(f"{base}/api/runs/{rid}")
        if st["status"] == "finished":
            return rid
        if (st.get("review") or {}).get("kind") in ("labels_sheet", "plan"):
            call(f"{base}/api/runs/{rid}/review", {"decision": "approve"})
            time.sleep(1.0)
        time.sleep(0.4)
    raise AssertionError("the checkpoint demo run did not finish")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8804")
    ap.add_argument("--out", required=True)
    ap.add_argument("--examples", default=str(Path.home() / "Code" / "cs2680-scratch" / "style-examples"))
    ap.add_argument("--work", default="/tmp/ba-styles-walk")
    args = ap.parse_args()
    out, work, exdir = Path(args.out), Path(args.work), Path(args.examples)
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    rid = finish_checkpoint_run(args.url)
    api = f"{args.url}/api/runs/{rid}"
    errors, report = [], []

    def state():
        return call(f"{api}/figure-editor")

    def wait_version(pg, n, t=90):
        t0 = time.time()
        while time.time() - t0 < t:
            st = state()
            if st["history"]["current"] >= n and not pg.locator("#fe-busy .spinner").count():
                pg.wait_for_timeout(700)
                return st
            pg.wait_for_timeout(250)
        raise AssertionError(f"edit set did not reach version {n}: {state()['history']}")

    def check(ok, what):
        report.append(("ok  " if ok else "FAIL") + " " + what)
        print(report[-1], flush=True)
        assert ok, what

    def shot(target, name):
        target.screenshot(path=str(out / name))
        report.append(f"     screenshot {name}")

    def el_shot(sel, name, from_sel=None):
        """An element on a tall viewport, centred, clear of the sticky toolbar and the composer; from_sel: start the
        picture at that element's left edge (the match card without the pasted example beside it)."""
        pg.set_viewport_size({"width": 1440, "height": 1800})
        pg.wait_for_timeout(400)
        loc = pg.locator(sel).first
        loc.evaluate("(el) => el.scrollIntoView({block: 'center'})")
        pg.wait_for_timeout(400)
        bb = loc.bounding_box()
        x0 = pg.locator(from_sel).first.bounding_box()["x"] - 6 if from_sel else bb["x"]
        pg.screenshot(path=str(out / name), clip={"x": x0, "y": max(0, bb["y"] - 6), "width": bb["x"] + bb["width"] - x0 + 6,
                                                  "height": min(bb["height"] + 12, 1700)})
        report.append(f"     screenshot {name}")
        pg.set_viewport_size({"width": 1440, "height": 960})
        pg.wait_for_timeout(300)

    def open_sec(pg, key):
        sec = pg.locator(f'.fi-sec[data-sec="{key}"]')
        if "closed" in (sec.get_attribute("class") or ""):
            sec.locator(".fi-head").click()

    def scroll_insp(pg, key):
        pg.locator(".fe-insp").evaluate(
            f"(el) => {{ const s = el.querySelector('.fi-sec[data-sec=\"{key}\"]'); if (s) el.scrollTop = s.offsetTop - 8; }}")
        pg.wait_for_timeout(300)

    def paste(pg, path):
        b64 = base64.b64encode(Path(path).read_bytes()).decode()
        pg.evaluate("""async (b64) => {
            const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
            const dt = new DataTransfer();
            dt.items.add(new File([bin], 'example.png', { type: 'image/png' }));
            document.querySelector('#fe-canvas').dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true }));
        }""", b64)

    def until(pg, js, timeout=30.0):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if pg.evaluate(js):
                return
            pg.wait_for_timeout(120)
        raise AssertionError(f"timed out waiting for {js}")

    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 960}, device_scale_factor=2)
        ctx.add_init_script("try { localStorage.setItem('ba.theme', JSON.stringify('light')); localStorage.removeItem('ba.fi.collapsed') } catch (e) {}")
        pg = ctx.new_page()
        pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
        pg.on("pageerror", lambda e: errors.append(str(e)))
        v0 = state()["history"]["current"]

        # 1. the built-in styles, from the match panel
        pg.goto(f"{args.url}/app/#/run/{rid}/figures")
        expect(pg.locator(".fe-page")).to_be_visible(timeout=60000)
        pg.locator('[data-fe="match"]').click()
        expect(pg.locator(".fm-builtin")).to_have_count(5)
        names = pg.locator(".fm-builtin .fm-b-name").all_inner_texts()
        check(names[0] == "Violin, open dots · grey vs blue" and "Bars + paired lines · greens" in names,
              f"five built-in styles listed: {', '.join(names)}")
        check(pg.locator(".fm-builtin .fm-b-from").first.inner_text() == "from your example figures",
              "each built-in style shows its provenance")
        el_shot(".fm-panel > .fm-col:last-child", "styles-builtin-list.png")

        # 2. S1 on a two-group analysis (3 KO vs 3 WT)
        pg.locator(f'.fm-builtin[data-fm-style="{S1}"]').click()
        st = wait_version(pg, v0 + 1)
        meta = next(x for x in st["panels"] if x["id"] == "flow_pct_t_of_live")["meta"]
        check(st["edits"]["palette"] == "ex_grey_blue" and meta["form"] == "violin",
              f"S1 applied: palette grey vs blue, the summary as a violin (n = {meta['ns']})")
        det = st["edits"]["details"]["*"]
        check(det["point_fill"] == "open" and det["violin_lines"] == "quartiles" and det["ns_text"] == "n.s.",
              "S1's open circles, median and quartile lines, n.s.")
        warn = [c for c in st["check"] if "the shape is drawn from few points" in c["text"]]
        check(bool(warn) and warn[0].get("warn"), f"figure check warns about the small n: “{warn[0]['text'] if warn else ''}”")
        svg = Path(urllib.request.urlretrieve(f"{args.url}{next(c['svg'] for c in st['page']['cells'] if c['id'] == 'flow_pct_t_of_live')}",
                                               work / "s1.svg")[0]).read_text().lower()
        check("fill: #ffffff; stroke: #4e80bc" in svg and "#8babd3" in svg, "the drawn panel: open blue circles on a light blue violin")
        pg.locator("[data-fm-close]").click()
        pg.locator('[data-fe="select-page"]').first.click() if pg.locator('[data-fe="select-page"]').count() else None
        pg.wait_for_timeout(600)
        shot(pg, "styles-s1-applied.png")
        open_sec(pg, "points")
        scroll_insp(pg, "points")
        rows = pg.locator('.fi-sec[data-sec="points"] [data-schema]').count()
        check(rows >= 4, f"the inspector renders the new details from the schema ({rows} rows in Points)")
        el_shot('.fi-sec[data-sec="points"]', "styles-inspector-schema.png")
        open_sec(pg, "check")
        scroll_insp(pg, "check")
        expect(pg.locator(".fe-check-list li.warnrow").first).to_be_visible()
        el_shot('.fi-sec[data-sec="check"]', "styles-s1-figure-check.png")

        # 3. S3: no subject column in this analysis, so the figure check says the pairing is missing
        pg.locator('[data-fe="match"]').click()
        pg.locator(f'.fm-builtin[data-fm-style="{S3}"]').click()
        st = wait_version(pg, v0 + 2)
        meta = next(x for x in st["panels"] if x["id"] == "flow_pct_t_of_live")["meta"]
        miss = [c for c in st["check"] if "no subject or pair column" in c["text"]]
        check(meta["form"] == "bar" and not meta.get("paired") and bool(miss),
              f"S3 applied: bars, points unpaired, and the note “{miss[0]['text'] if miss else ''}”")
        pg.locator("[data-fm-close]").click()
        pg.wait_for_timeout(500)
        open_sec(pg, "check")
        scroll_insp(pg, "check")
        shot(pg, "styles-s3-pairing-note.png")

        have_examples = (exdir / "r_B_violin_ns.png").exists() and (exdir / "r_layout_full.png").exists()
        if have_examples:
            # 4. paste r_B: an S1-like card (the screenshot is the card column only, not the pasted image)
            pg.locator('[data-fe="match"]').click()
            paste(pg, exdir / "r_B_violin_ns.png")
            expect(pg.locator(".fm-found")).to_be_visible(timeout=30000)
            found = {k: pg.locator(f'[data-fm="{k}"]').input_value() for k in ("chart", "points", "palette", "spines")}
            check(found["chart"] == "violin" and found["points"] == "open" and found["palette"] == "ex_grey_blue",
                  f"r_B: violin, open circles, grey vs blue ({found})")
            check("Violin, open dots · grey vs blue" in pg.locator(".fm-suggest").inner_text(), "r_B: S1 suggested")
            el_shot(".fm-panel", "styles-match-rb-card.png", from_sel=".fm-card")

            # 5. paste the multi-panel page: its layout, a preview, then apply
            paste(pg, exdir / "r_layout_full.png")
            expect(pg.locator(".fm-layout")).to_be_visible(timeout=60000)
            txt = " ".join(pg.locator(".fm-layout").inner_text().split())
            check("Layout found: 3 rows (3 · 2 · 2 panels)" in txt, f"r_layout_full: “{txt}”")
            n_before = state()["history"]["current"]
            pg.locator('[data-fm-apply="layout"]').click()
            expect(pg.locator(".fm-lprev")).to_be_visible(timeout=30000)
            check(state()["history"]["current"] == n_before, "the preview changes nothing")
            el_shot(".fm-panel", "layout-match-preview.png", from_sel=".fm-card")
            pg.locator('[data-fm-apply="layout-confirm"]').click()
            st = wait_version(pg, n_before + 1)
            check(st["page"]["template"] == "from_example" and len(st["page"]["cells"]) >= 3,
                  "layout applied: " + ", ".join(f"{c['id']} {c['w_mm']} mm (row {c.get('row', 0)})" for c in st["page"]["cells"]))
            pg.locator("[data-fm-close]").click()
            pg.wait_for_timeout(800)
            shot(pg, "layout-match-applied.png")
        else:
            report.append("skip the example figures are not here: paste steps skipped")

        # 6. the flow board remembers its view
        runs = {x["title"]: x["id"] for x in call(f"{args.url}/api/runs")["runs"]}
        frid = runs[EIGHT]

        def open_board():
            pg.goto(f"{args.url}/app/#/run/{frid}/analysis")
            pg.wait_for_selector("#flowboard .fb-grid", timeout=60000)
            until(pg, "!!document.querySelector('canvas.fb-cv') && document.querySelector('canvas.fb-cv').width > 0")
            pg.wait_for_timeout(500)

        open_board()
        pops = pg.locator(".fb-node").evaluate_all("(els) => els.map((e) => e.dataset.pop)")
        target = next((x for x in pops if x.startswith("CD4")), pops[-1])
        pg.click(f".fb-node[data-pop='{target}']")
        pg.wait_for_timeout(300)
        samples = pg.locator(".fb-sample").evaluate_all("(els) => els.map((e) => e.dataset.sample)")
        pg.click(f".fb-sample[data-sample='{samples[2]}']")
        pg.wait_for_timeout(400)
        pg.click("#flowboard .fb-types [data-type='contour']")
        pg.wait_for_timeout(300)
        xs = pg.locator("[data-ctl='x'] option").evaluate_all("(els) => els.map((e) => e.value)")
        new_x = xs[-1] if xs[-1] != pg.locator("[data-ctl='x']").input_value() else xs[0]
        pg.select_option("[data-ctl='x']", new_x)
        pg.wait_for_timeout(300)
        pg.select_option("[data-ctl='scale']", "linear")
        pg.wait_for_timeout(300)
        pg.select_option("[data-ctl='overlay']", samples[3])
        pg.wait_for_timeout(600)
        want = {"pop": target, "sample": samples[2], "type": "contour", "x": new_x, "scale": "linear", "overlay": samples[3]}

        def view():
            return {"pop": pg.locator(".fb-node.on").get_attribute("data-pop"),
                    "sample": pg.locator(".fb-sample.on").get_attribute("data-sample"),
                    "type": pg.locator(".fb-types [data-type].on").get_attribute("data-type"),
                    "x": pg.locator("[data-ctl='x']").input_value(), "scale": pg.locator("[data-ctl='scale']").input_value(),
                    "overlay": pg.locator("[data-ctl='overlay']").input_value()}
        check(view() == want, f"board view set: {want}")
        pg.goto(f"{args.url}/app/#/")
        pg.wait_for_timeout(800)
        open_board()
        check(view() == want, "leave and come back: the plot type, axes, scale, overlay, population and sample are kept")
        pg.reload()
        pg.wait_for_selector("#flowboard .fb-grid", timeout=60000)
        until(pg, "!!document.querySelector('canvas.fb-cv') && document.querySelector('canvas.fb-cv').width > 0")
        pg.wait_for_timeout(500)
        check(view() == want, "after a reload too (kept in this browser per analysis)")
        check(pg.locator(".fb-restored").count() == 1, "the board says it is your last view")
        el_shot("#flowboard", "styles-flowboard-view-kept.png")
        pg.click("[data-fb='reset-view']")
        pg.wait_for_timeout(600)
        v = view()
        check(v["type"] == "pseudocolor" and v["scale"] == "gating" and v["overlay"] == "", f"Reset view: back to the default ({v})")

        check(not errors, f"no console errors ({errors[:3]})")
        b.close()
    (work / "walkthrough.txt").write_text("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    main()
