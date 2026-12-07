"""Walk through the figure system (inspector, layouts, presets, palettes, artboard, match an example figure) in
Chromium against a running demo server, check each step reached the stored edit set and the exported SVG, and take
the screenshots (light, dark, phone, the layout picker, the match card).

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8797 &
    cd /tmp && uv run --no-project --with playwright python <repo>/project/desktop/dev/figure_system_walkthrough.py \
        --url http://127.0.0.1:8797 --out <repo>/project/desktop/screenshots/redesign --work /tmp/ba-walk

(Run Playwright with --no-project from a folder without pyproject.toml, so uv does not reinstall the package.)

Steps: confirm the Labeling and Plan checkpoints of the flow demo "Lung T cells, KO vs WT" (scripted model) so it
finishes; open its Figures stage; pick the layout "flow B" from the Layout section; switch the summary panel to box +
dots; change the palette to Tol muted; drag the artboard's edge to the 1.5-column width; edit the y-axis label's size
in the inspector; export SVG (checked: 114 mm wide, Tol muted colours, the label size); paste a generated example
figure and apply its style. Fails on any console error.
"""

import argparse
import base64
import json
import re
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

TOL_MUTED = ["#CC6677", "#332288", "#999933", "#882255"]          # Tol muted as re-ordered on 2026-12-05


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


def example_figure(path):
    """A figure 'from a paper': NPG colours, violins, boxed axes, light gridlines (matplotlib)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    rng = np.random.default_rng(5)
    cols = ["#E64B35", "#4DBBD5", "#00A087"]
    fig, ax = plt.subplots(figsize=(3.6, 2.7), dpi=150)
    parts = ax.violinplot([rng.normal(40 + 10 * j, 6, 40) for j in range(3)], positions=range(3), showextrema=False)
    for b, c in zip(parts["bodies"], cols):
        b.set_facecolor(c)
        b.set_edgecolor(c)
        b.set_alpha(0.7)
    ax.set_xticks(range(3), ["Ctrl", "Low", "High"])
    ax.grid(axis="y", color="#C8C8C8", lw=0.8)
    ax.set_axisbelow(True)
    ax.set_ylabel("Signal (a.u.)")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8797")
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", default="/tmp/ba-walk")
    args = ap.parse_args()
    out, work = Path(args.out), Path(args.work)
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
                pg.wait_for_timeout(600)
                return st
            pg.wait_for_timeout(250)
        raise AssertionError(f"edit set did not reach version {n}: {state()['history']}")

    def check(ok, what):
        report.append(("ok  " if ok else "FAIL") + " " + what)
        print(report[-1], flush=True)
        assert ok, what

    def open_sec(pg, key):
        sec = pg.locator(f'.fi-sec[data-sec="{key}"]')
        if "closed" in (sec.get_attribute("class") or ""):
            sec.locator(".fi-head").click()

    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 960}, device_scale_factor=2, accept_downloads=True)
        ctx.add_init_script("try { localStorage.setItem('ba.theme', JSON.stringify('light')); localStorage.removeItem('ba.fi.collapsed') } catch (e) {}")
        pg = ctx.new_page()
        pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
        pg.on("pageerror", lambda e: errors.append(str(e)))
        v0 = state()["history"]["current"]

        # 1. the Figures stage: the page in the middle, the inspector docked on the right
        pg.goto(f"{args.url}/app/#/run/{rid}/figures")
        expect(pg.locator(".fe-page")).to_be_visible(timeout=60000)
        expect(pg.locator(".fe-insp .fi-sec")).not_to_have_count(0)
        names = pg.locator(".fe-insp .fi-head").all_inner_texts()
        check([n.split("·")[0].strip().lower() for n in names][:3] == ["format", "colours", "error bars"],
              f"inspector sections in order: {', '.join(n.split('·')[0].strip() for n in names)}")

        # 2. the layout picker: thumbnails of this analysis's layouts; pick flow B
        open_sec(pg, "layout")
        pg.locator('.fi-sec[data-sec="layout"]').scroll_into_view_if_needed()
        expect(pg.locator('.fl-card[data-fl="flow_b"]')).to_be_visible()
        check(pg.locator(".fl-card").count() >= 6, f"{pg.locator('.fl-card').count()} layout thumbnails for a flow analysis")
        pg.locator('.fe-insp').evaluate("(el) => { const s = el.querySelector('.fi-sec[data-sec=\"layout\"]'); el.scrollTop = s.offsetTop - 8; }")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "figures-layout-picker.png"))
        pg.locator('.fl-card[data-fl="flow_b"]').click()
        st = wait_version(pg, v0 + 1)
        ids = [c["id"] for c in st["page"]["cells"]]
        check(ids[:2] == ["flow_strategy", "flow_representatives"] and "flow_pct_t_of_live" in ids,
              f"layout flow B: strategy strip, representatives, summary ({', '.join(ids)})")
        check(st["page"]["template"] == "flow_b" and st["page"]["width_mm"] == 174, "page at the preset's double column")

        # 3. the summary panel: box + dots
        pg.locator('.fe-cell[data-pid="flow_pct_t_of_live"] .fe-hit').click(position={"x": 30, "y": 10})
        open_sec(pg, "journal")             # chart types live in Format since 2026-12-05
        box = pg.locator('.fi-form[data-v="box"]')
        expect(box).to_be_enabled()
        check(pg.locator('.fi-form[data-v="violin"]').is_enabled(),
              "violin offered at n = 3 per group (the figure check warns when it is chosen)")
        box.click()
        st = wait_version(pg, v0 + 2)
        meta = next(x for x in st["panels"] if x["id"] == "flow_pct_t_of_live")["meta"]
        check(meta["form"] == "box" and st["edits"]["show_as"]["flow_pct_t_of_live"] == "box", "summary drawn as box + dots")

        # 4. palette: Tol muted
        pg.locator('[data-fe="select-page"]').first.click()
        open_sec(pg, "colours")
        pg.locator('.ps[data-v="muted"]').click()
        st = wait_version(pg, v0 + 3)
        check(st["edits"]["palette"] == "muted" and st["series"][0]["color"] == TOL_MUTED[0],
              f"palette Tol muted (first group {st['series'][0]['color']})")

        # 5. drag the artboard's edge to the 1.5-column width (Standard format, Cell Press's rules: 114 mm)
        stage = pg.locator("#fe-stage").bounding_box()
        k = stage["width"] / st["page"]["width_mm"]
        handle = pg.locator(".fe-artboard").bounding_box()
        x0, y0 = handle["x"] + handle["width"] / 2, handle["y"] + handle["height"] / 2
        pg.mouse.move(x0, y0)
        pg.mouse.down()
        for i in range(1, 13):
            pg.mouse.move(x0 - (174 - 113.2) * k * i / 12, y0)
            pg.wait_for_timeout(30)
        lab = pg.locator("#fe-artboard-label").inner_text()
        pg.mouse.up()
        st = wait_version(pg, v0 + 4)
        check("114" in lab and "snapped" in lab, f"artboard shows the width live and snaps: “{lab}”")
        check(st["page"]["width_mm"] == 114 and st["page"]["journal"] == "onehalf",
              f"page {st['page']['width_mm']} mm (1.5 columns); panels reflowed: "
              + ", ".join(f"{c['id']} {c['w_mm']} mm" for c in st["page"]["cells"]))
        check(all(c["x_mm"] + c["w_mm"] <= 114.01 for c in st["page"]["cells"]), "every panel inside the new page")

        # 6. the y-axis label of the summary: its size in the inspector
        lbl = pg.locator('.fe-cell[data-pid="flow_pct_t_of_live"] [data-el="ba-ax0-ylabel"]')
        lbl.click()
        open_sec(pg, "text")
        size = pg.locator('.fi-num[data-fi-num="size"] input')
        expect(size).to_be_visible()
        new_pt = 8.5 if size.input_value() == "8" else 8.0         # a value that differs (a rerun on the same demo)
        size.fill(f"{new_pt:g}")
        size.press("Enter")
        st = wait_version(pg, v0 + 5)
        check(st["edits"]["text"]["flow_pct_t_of_live"]["ba-ax0-ylabel"]["size"] == new_pt, f"axis label at {new_pt:g} pt")
        check(pg.locator('.fi-num[data-fi-num="size"]').get_attribute("class").find("nondef") >= 0,
              "a changed value shows its reset dot")
        pg.locator('[data-fe="select-page"]').first.click()
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(out / "figures-editor-light.png"))

        # 7. export SVG: the page width, the palette, the label size
        with pg.expect_download() as d:
            pg.locator('[data-fe="export"][data-v="svg"]').click()
        svg = Path(d.value.path()).read_text()
        (work / "figure.svg").write_text(svg)
        w_pt = float(re.search(r'<svg[^>]*width="([\d.]+)pt"', svg).group(1))
        check(abs(w_pt - 114 / 25.4 * 72) < 0.3, f"exported SVG {w_pt / 72 * 25.4:.1f} mm wide")
        low = svg.lower()
        check(sum(c.lower() in low for c in TOL_MUTED[:2]) >= 2, "exported SVG in Tol muted")
        check(f"font-size: {new_pt:g}px" in svg, f"exported SVG carries the {new_pt:g} pt axis label")

        # 8. match an example figure: paste it, read the card, apply its style
        ex = work / "example.png"
        example_figure(ex)
        pg.locator('[data-fe="match"]').click()
        expect(pg.locator(".fm-panel")).to_be_visible()
        b64 = base64.b64encode(ex.read_bytes()).decode()
        pg.evaluate("""async (b64) => {
            const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
            const dt = new DataTransfer();
            dt.items.add(new File([bin], 'example.png', { type: 'image/png' }));
            document.querySelector('#fe-canvas').dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true }));
        }""", b64)
        expect(pg.locator(".fm-found")).to_be_visible(timeout=30000)
        found = {k: pg.locator(f'[data-fm="{k}"]').input_value() for k in ("chart", "palette", "spines")}
        check(found["palette"] == "npg", f"found palette NPG ({found})")
        check(pg.locator(".fm-found").inner_text().find("font family") >= 0, "font family listed as not matched")
        pg.locator(".fm-panel").scroll_into_view_if_needed()
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "figures-match-card.png"))
        pg.locator('[data-fm-apply="all"]').click()
        st = wait_version(pg, v0 + 6)
        check(st["edits"]["palette"] == "npg" and (st["edits"]["match"] or {}).get("palette") == "npg",
              "matched style applied: NPG palette")
        check(any("not colour-blind safe" in c["text"] for c in st["check"] if not c["ok"]),
              "the figure check flags NPG as not colour-blind safe")
        check(any("gridlines" in (n or "") for n in (st["edits"]["match"] or {}).get("notes", [])) or
              (st["edits"]["details"].get("*") or {}).get("grid") == "y", "gridlines from the example (or the preset's rule)")
        pg.locator("[data-fm-close]").click()

        # 9. undo the match (one step back), dark theme, phone
        pg.locator('[data-fe="undo"]').click()
        t0 = time.time()
        while state()["history"]["current"] != v0 + 5 and time.time() - t0 < 60:
            pg.wait_for_timeout(250)
        expect(pg.locator("#fe-busy .spinner")).to_have_count(0, timeout=60000)
        pg.wait_for_timeout(1500)
        check(state()["edits"]["palette"] == "muted", "undo takes the matched style back (Tol muted again)")
        pg.evaluate("document.documentElement.dataset.theme = 'dark'")
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(out / "figures-editor-dark.png"))
        pg.evaluate("document.documentElement.dataset.theme = 'light'")
        phone = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        phone.add_init_script("try { localStorage.setItem('ba.theme', JSON.stringify('light')) } catch (e) {}")
        pp = phone.new_page()
        pp.on("console", lambda m: m.type == "error" and errors.append(m.text))
        pp.on("pageerror", lambda e: errors.append(str(e)))
        pp.goto(f"{args.url}/app/#/run/{rid}/figures")
        expect(pp.locator(".fe-page")).to_be_visible(timeout=60000)
        pp.wait_for_timeout(1200)
        pp.screenshot(path=str(out / "figures-editor-phone.png"))
        check(pp.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "no horizontal page scroll on a phone")
        check(not errors, f"no console errors ({errors[:3]})")
        b.close()
    (work / "walkthrough.txt").write_text("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    main()
