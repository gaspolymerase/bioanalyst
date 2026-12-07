"""Walk through the redesigned figure style controls (the 2026-12-05 review) in Chromium against a running demo
server: the Format section's chart types on a group panel and on a survival panel (with the types the data cannot
support greyed and their reasons), palette strips, the in-app colour picker, and a pasted example figure. Checks each
step reached the stored edit set, measures the sections' heights, fails on any console error, and writes the
screenshots v2-figstyle-*.png (light, dark, 1024 px, Settings).

    .venv/bin/python desktop/dev/demo_server.py --home <scratch>/ba-home --port 8823 &
    cd <scratch> && uv run --no-project --with playwright python <repo>/project/desktop/dev/figstyle_walkthrough.py \
        --url http://127.0.0.1:8823 --out <repo>/project/desktop/screenshots/redesign

--measure-only prints the heights of Format (+ "Show data as" when the build has it), Colours and the match card
for the flow demo, so the same numbers can be read off an older build.
"""

import argparse
import base64
import io
import json
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

GROUP_PID = "flow_pct_t_of_live"
KM_PID = "survival_km_survival"


def call(url, body=None, method=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"},
                                 method=method or ("POST" if body is not None else "GET"))
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def run_id(base, prefix):
    for _ in range(600):
        runs = call(f"{base}/api/runs")["runs"]
        hit = next((r for r in runs if r["title"].startswith(prefix) and r["status"] == "finished"), None)
        if hit:
            return hit["id"]
        time.sleep(1)
    raise AssertionError(f"no finished run titled {prefix!r}")


def example_png():
    """A figure 'from a paper': two violins in Tol bright colours with open circles (matplotlib)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    rng = np.random.default_rng(3)
    fig, ax = plt.subplots(figsize=(3.2, 2.6), dpi=150)
    data = [rng.normal(30, 5, 30), rng.normal(44, 6, 30)]
    parts = ax.violinplot(data, positions=[0, 1], showextrema=False)
    for b, c in zip(parts["bodies"], ["#4477AA", "#EE6677"]):
        b.set_facecolor(c)
        b.set_edgecolor(c)
        b.set_alpha(0.55)
    for i, d in enumerate(data):
        ax.scatter(np.full(len(d), i) + rng.normal(0, 0.05, len(d)), d, s=10, facecolors="white",
                   edgecolors=["#4477AA", "#EE6677"][i], linewidths=0.8)
    ax.set_xticks([0, 1], ["Control", "Treated"])
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_ylabel("Signal (a.u.)")
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8823")
    ap.add_argument("--out", required=True)
    ap.add_argument("--measure-only", action="store_true")
    args = ap.parse_args()
    base, out = args.url, Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    errors, report = [], []

    def check(ok, what):
        report.append(("ok  " if ok else "FAIL") + " " + what)
        print(report[-1], flush=True)
        assert ok, what

    flow = run_id(base, "Ifng KO cohort 2")

    def state(rid):
        return call(f"{base}/api/runs/{rid}/figure-editor")

    def wait_version(pg, rid, n, t=120):
        t0 = time.time()
        while time.time() - t0 < t:
            st = state(rid)
            if st["history"]["current"] >= n and not pg.locator("#fe-busy .spinner").count():
                pg.wait_for_timeout(700)
                return st
            pg.wait_for_timeout(250)
        raise AssertionError(f"the edit set did not reach version {n}")

    def open_sec(pg, key):
        sec = pg.locator(f'.fi-sec[data-sec="{key}"]')
        if sec.count() and "closed" in (sec.get_attribute("class") or ""):
            sec.locator(".fi-head").click()

    def close_keep(pg):                                          # "Use this next time?" cards (keep.js)
        for _ in range(3):
            btn = pg.locator('[data-keep="close"]')
            if not btn.count():
                return
            btn.first.click()
            pg.wait_for_timeout(250)

    def height(pg, sel):
        loc = pg.locator(sel)
        return round(loc.bounding_box()["height"]) if loc.count() else 0

    def open_figures(pg, rid):
        url = f"{base}/app/#/run/{rid}/figures"
        if pg.url == url:
            pg.reload()                               # the same address: reload, so the editor state is fresh
        else:
            pg.goto(url)
        expect(pg.locator(".fe-page")).to_be_visible(timeout=90000)
        expect(pg.locator(".fe-insp .fi-sec")).not_to_have_count(0)
        pg.wait_for_timeout(800)

    def select_panel(pg, pid):
        pg.locator(f'.fe-layer-main[data-pid="{pid}"]').first.click() if pg.locator(f'.fe-layer-main[data-pid="{pid}"]').count() \
            else pg.locator(f'.fe-cell[data-pid="{pid}"] .fe-hit').click(position={"x": 20, "y": 8})
        pg.wait_for_timeout(500)

    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 960}, device_scale_factor=2)
        ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=base)
        ctx.add_init_script("try { localStorage.setItem('ba.theme', JSON.stringify('light')); localStorage.removeItem('ba.fi.collapsed');"
                            " localStorage.removeItem('ba.fi.width') } catch (e) {}")
        pg = ctx.new_page()
        pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
        pg.on("pageerror", lambda e: errors.append(str(e)))

        # heights: Format (with "Show data as" where a build still has it), Colours, the match card, page selected
        open_figures(pg, flow)
        for k in ("journal", "show", "colours"):
            open_sec(pg, k)
        pg.wait_for_timeout(400)
        hs = {"format": height(pg, '.fi-sec[data-sec="journal"]'), "show": height(pg, '.fi-sec[data-sec="show"]'),
              "colours": height(pg, '.fi-sec[data-sec="colours"]')}
        if not args.measure_only:
            pg.screenshot(path=str(out / "v2-figstyle-format.png"))
        pg.locator('[data-fe="match"]').click()
        pg.wait_for_timeout(500)
        hs["match"] = height(pg, ".fm-panel")
        if not args.measure_only:
            pg.screenshot(path=str(out / "v2-figstyle-match-empty.png"))
        print("HEIGHTS", json.dumps(hs), flush=True)
        if args.measure_only:
            b.close()
            return
        pg.locator("[data-fm-close]").click()
        pg.wait_for_timeout(300)

        # 1. chart type on a group panel: offered types, greyed ones with their reasons, switch, undo
        v0 = state(flow)["history"]["current"]
        select_panel(pg, GROUP_PID)
        open_sec(pg, "journal")
        charts = pg.locator('.fe-insp .fi-charts .fi-form')
        whys = pg.locator(".fe-insp .fi-whys li").all_inner_texts()
        check(charts.count() + len(whys) >= 8, f"{charts.count()} chart types offered for the group panel, {len(whys)} not")
        check(len(whys) >= 2, f"{len(whys)} greyed with a reason: " + " | ".join(w.replace(chr(10), ' ') for w in whys))
        check(any("15 values per group" in w for w in whys), "a histogram is refused at n = 1-2 per group, with the reason")
        pg.locator('.fi-form[data-v="strip"]').click()
        st = wait_version(pg, flow, v0 + 1)
        meta = next(x for x in st["panels"] if x["id"] == GROUP_PID)["meta"]
        check(st["edits"]["show_as"].get(GROUP_PID) == "strip" and meta["chart"] == "strip",
              "dots only drawn and stored as a figure edit (a new version)")
        pg.locator('.fi-form[data-v="bar"]').click()
        st = wait_version(pg, flow, v0 + 2)
        check(next(x for x in st["panels"] if x["id"] == GROUP_PID)["meta"]["chart"] == "bar", "bars + dots")
        close_keep(pg)
        pg.locator('.fe-insp').evaluate("(el) => { el.scrollTop = 0; }")
        pg.screenshot(path=str(out / "v2-figstyle-chart-group.png"))
        pg.locator('[data-fe="undo"]').click()
        t0 = time.time()
        while time.time() - t0 < 60 and state(flow)["history"]["current"] != v0 + 1:
            pg.wait_for_timeout(300)
        st = state(flow)
        check(st["edits"]["show_as"].get(GROUP_PID) == "strip", "Undo goes back to dots only")
        check(any(r.get("key") in ("text", "lines") for r in st["check"]), "the figure check still runs")

        # 2. the survival panel: Kaplan-Meier, cumulative incidence, forest; histograms refused for censoring
        surv = run_id(base, "MC38 efficacy")
        sv0 = state(surv)["history"]["current"]
        open_figures(pg, surv)
        select_panel(pg, KM_PID)
        open_sec(pg, "journal")
        whys = pg.locator(".fe-insp .fi-whys li").all_inner_texts()
        check(any("censored animals" in w for w in whys), "histogram of survival times greyed: “" + next(
            (w for w in whys if "censored" in w), "") + "”")
        pg.locator('.fi-form[data-v="cuminc"]').click()
        st = wait_version(pg, surv, sv0 + 1)
        p_ = next(x for x in st["panels"] if x["id"] == KM_PID)
        check(p_["meta"]["chart"] == "cuminc" and "1 − the Kaplan–Meier" in p_["legend"], "cumulative incidence (1 − KM)")
        close_keep(pg)
        pg.locator('.fe-insp').evaluate("(el) => { el.scrollTop = 0; }")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "v2-figstyle-chart-survival.png"))
        pg.locator('.fi-form[data-v="forest"]').click()
        st = wait_version(pg, surv, sv0 + 2)
        check(next(x for x in st["panels"] if x["id"] == KM_PID)["meta"]["chart"] == "forest", "hazard ratios drawn in the panel")
        pg.locator('.fi-form[data-v="km"]').click()
        wait_version(pg, surv, sv0 + 3)

        # 3. palettes as strips: a group tab, pick one, hover a block for its hex
        open_figures(pg, flow)
        v1 = state(flow)["history"]["current"]
        pg.locator('[data-fe="select-page"]').first.click() if pg.locator('[data-fe="select-page"]').count() else None
        open_sec(pg, "colours")
        pg.locator('.fe-insp [data-fi="ptab"][data-v="categorical"]').click()
        pg.wait_for_timeout(300)
        strip = pg.locator('.fe-insp .ps[data-v="tol_vibrant"]')
        strip.click()
        st = wait_version(pg, flow, v1 + 1)
        check(st["edits"]["palette"] == "tol_vibrant" and st["series"][0]["color"] == "#EE7733",
              f"palette Tol vibrant (first group {st['series'][0]['color']})")
        check(pg.locator('.fe-insp .ps.on[data-v="tol_vibrant"]').count() == 1, "one selected strip")
        close_keep(pg)
        pg.locator('.fe-insp').evaluate("(el) => { const s = el.querySelector('.fi-sec[data-sec=\"colours\"]'); el.scrollTop = s.offsetTop - 8; }")
        pg.locator('.fe-insp .ps[data-v="tol_vibrant"] .ps-b').nth(1).hover()
        pg.wait_for_timeout(400)
        check(pg.locator('.fe-insp .ps[data-v="tol_vibrant"] .ps-b').nth(1).locator(".ps-hex").is_visible(), "hex shown on hover")
        pg.screenshot(path=str(out / "v2-figstyle-palettes.png"))

        # 4. one colour picker: no native colour input; a hex typed reaches the figure; a suggestion too
        check(pg.locator('input[type="color"]').count() == 0, "no native colour input anywhere")
        close_keep(pg)
        pg.locator('.fe-insp [data-fe="color-menu"][data-i="0"]').click()
        expect(pg.locator(".cp-pop")).to_be_visible()
        hexf = pg.locator(".cp-pop [data-cp-hex]")
        check(hexf.evaluate("(el) => el === document.activeElement"), "the hex field has the focus")
        pg.locator(".cp-pop .cp-strip").nth(2).locator(".cp-b").nth(2).hover()
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "v2-figstyle-picker.png"))
        name = st["series"][0]["name"]
        hexf.fill("#2A9D8F")
        hexf.press("Enter")
        st = wait_version(pg, flow, v1 + 2)
        check(st["edits"]["colors"].get(name) == "#2A9D8F", f"#2A9D8F typed reaches the edit set for {name}")
        svg = urllib.request.urlopen(f"{base}{next(c for c in st['page']['cells'] if c['id'] == GROUP_PID)['svg']}").read().decode()
        check("#2a9d8f" in svg.lower(), "and the drawn panel")
        close_keep(pg)
        pg.locator('.fe-insp [data-fe="color-menu"][data-i="1"]').click()
        sug = pg.locator(".cp-pop .cp-strip").nth(1).locator(".cp-b").first
        sug.focus()
        pg.keyboard.press("ArrowRight")
        hexv = pg.evaluate("() => document.activeElement.dataset.cpPick")
        pg.keyboard.press("Enter")
        st = wait_version(pg, flow, v1 + 3)
        check(st["edits"]["colors"].get(st["series"][1]["name"]) == hexv, f"a suggestion picked with the keyboard ({hexv})")
        pg.keyboard.press("Escape")

        # 4b. copy straight to the clipboard: a panel (PNG at 300 dpi plus its SVG as HTML), its data, the Results
        # card, the Analysis bench's figure; read back from the clipboard each time
        close_keep(pg)
        select_panel(pg, GROUP_PID)
        cell = next(c for c in state(flow)["page"]["cells"] if c["id"] == GROUP_PID)
        pg.evaluate("() => { navigator.clipboard.writeText(''); const b = document.querySelector('#backend-banner'); if (b) b.textContent = ''; }")
        pg.locator('[data-fe="copy"]').click()
        expect(pg.locator("#backend-banner")).to_contain_text("Copied panel", timeout=30000)
        clip = pg.evaluate("""async () => { const items = await navigator.clipboard.read(); const out = {};
            for (const it of items) for (const t of it.types) {
              const b = await it.getType(t);
              if (t === 'image/png') { const bm = await createImageBitmap(b); out[t] = { w: bm.width, h: bm.height, size: b.size }; }
              else { const s = await b.text(); out[t] = s.includes('<svg') ? '<svg …' : s.slice(0, 200); }
            } return out; }""")
        want_px = cell["w_mm"] / 25.4 * 300
        check("image/png" in clip and abs(clip["image/png"]["w"] - want_px) <= 4,
              f"panel copied as a PNG {clip.get('image/png', {}).get('w')} px wide ({cell['w_mm']} mm at 300 dpi = {want_px:.0f} px)")
        check("<svg" in (clip.get("text/html") or clip.get("image/svg+xml") or ""), "and its vectors (SVG in the HTML flavour)")
        pg.screenshot(path=str(out / "v2-figstyle-copy.png"))
        pg.locator('[data-fe="copy-data"]').click()
        expect(pg.locator("#backend-banner")).to_contain_text("Copied the data", timeout=30000)
        tsv = pg.evaluate("() => navigator.clipboard.readText()")
        check(tsv.startswith("sample\t") and tsv.count("\n") >= 3, f"Copy data: tab-separated, {tsv.count(chr(10)) - 1} rows")
        pg.locator('#fe-canvas').focus()
        pg.evaluate("() => { navigator.clipboard.writeText(''); const b = document.querySelector('#backend-banner'); if (b) b.textContent = ''; }")
        pg.keyboard.press("Meta+c")
        expect(pg.locator("#backend-banner")).to_contain_text("Copied panel", timeout=30000)
        types = pg.evaluate("async () => (await navigator.clipboard.read()).flatMap((i) => i.types)")
        check("image/png" in types, "⌘C on the selected panel copies it")
        pg.goto(f"{base}/app/#/run/{flow}/results")
        btn = pg.locator('.fc-card [data-copy="figure"]').first
        expect(btn).to_be_visible(timeout=60000)
        pg.evaluate("() => { navigator.clipboard.writeText(''); const b = document.querySelector('#backend-banner'); if (b) b.textContent = ''; }")
        btn.click()
        expect(pg.locator("#backend-banner")).to_contain_text("Copied", timeout=30000)
        types = pg.evaluate("async () => (await navigator.clipboard.read()).flatMap((i) => i.types)")
        check("image/png" in types, "a Results card's figure copies")
        fb = pg.locator(".br-fig .fig-copy-float").first
        for title in ("MC38 efficacy", "Viability IC50s", "Ifng KO cohort 2"):   # a run whose bench shows a figure
            pg.goto(f"{base}/app/#/run/{run_id(base, title)}/analysis")
            try:
                pg.wait_for_selector(".br-fig img", timeout=20000)
                break
            except Exception:  # noqa: BLE001 - this run's selected step draws no figure: try the next
                print(f"     (the bench of {title} shows no figure for its selected step)")
        if pg.locator(".br-fig img").count():
            expect(fb).to_be_visible(timeout=30000)
            pg.evaluate("() => { navigator.clipboard.writeText(''); const b = document.querySelector('#backend-banner'); if (b) b.textContent = ''; }")
            fb.click()
            expect(pg.locator("#backend-banner")).to_contain_text("Copied", timeout=30000)
            types = pg.evaluate("async () => (await navigator.clipboard.read()).flatMap((i) => i.types)")
            check("image/png" in types, "the Analysis bench's result figure copies")
        open_figures(pg, flow)

        close_keep(pg)
        # 5. paste an example figure: a small drop zone, what was found appears only then; apply to all
        pg.locator('[data-fe="match"]').click()
        expect(pg.locator(".fm-panel")).to_be_visible()
        check(pg.locator(".fm-found").count() == 0, "nothing found shown before a paste")
        b64 = example_png()
        pg.evaluate("""(b64) => { const bin = atob(b64); const u = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
            const dt = new DataTransfer(); dt.items.add(new File([u], 'example.png', { type: 'image/png' }));
            document.querySelector('.fm-drop').dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true })); }""", b64)
        expect(pg.locator(".fm-found")).to_be_visible(timeout=60000)
        pg.wait_for_timeout(500)
        hs["match_after_paste"] = height(pg, ".fm-panel")
        pg.screenshot(path=str(out / "v2-figstyle-match.png"))
        v2 = state(flow)["history"]["current"]
        pg.locator('[data-fm-apply="all"]').click()
        st = wait_version(pg, flow, v2 + 1)
        check(st["edits"].get("match") is not None or st["edits"]["palette"], "the matched style applied as a new version")

        # 6. states: dark, 1024 px, a long lab style name, Settings
        call(f"{base}/api/runs/{flow}/figure-styles", {"name": "Muted boxes for the reviewers' second round of revisions"})
        pg.locator("[data-fm-close]").click()
        open_figures(pg, flow)
        pg.evaluate("() => { window.BA.prefs.set('theme', 'dark'); window.BA.applyTheme(); }")
        select_panel(pg, GROUP_PID)
        open_sec(pg, "journal")
        open_sec(pg, "colours")
        pg.locator('.fe-insp').evaluate("(el) => { el.scrollTop = 0; }")
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(out / "v2-figstyle-dark.png"))
        pg.locator('.fe-insp').evaluate("(el) => { const s = el.querySelector('.fi-sec[data-sec=\"colours\"]'); el.scrollTop = s.offsetTop - 8; }")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(out / "v2-figstyle-dark-colours.png"))
        pg.evaluate("() => { window.BA.prefs.set('theme', 'light'); window.BA.applyTheme(); }")
        pg.set_viewport_size({"width": 1024, "height": 860})
        open_figures(pg, flow)
        pg.locator('[data-fe="match"]').click()
        pg.wait_for_timeout(500)
        pg.screenshot(path=str(out / "v2-figstyle-1024.png"))
        over = pg.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check(over <= 1, f"no horizontal page scroll at 1024 px ({over} px)")
        pg.wait_for_timeout(600)
        names = pg.evaluate("() => [...document.querySelectorAll('.fm-builtin .fm-b-name')].map((el) => [el.textContent, el.scrollWidth, el.clientWidth, el.getBoundingClientRect().height])")
        long = next((n for n in names if "second round" in n[0]), None)
        check(long is not None and long[1] > long[2] and long[3] < 24,
              f"a long lab style name is cut with an ellipsis on one line, not wrapped ({long})")
        pg.set_viewport_size({"width": 1440, "height": 960})
        pg.goto(f"{base}/app/#/settings/figures")
        expect(pg.locator(".st-pal .ps")).not_to_have_count(0, timeout=30000)
        pg.locator('.st-row[data-row="figures.palette"]').scroll_into_view_if_needed()
        pg.wait_for_timeout(400)
        pg.locator('.st-row[data-row="figures.palette"]').screenshot(path=str(out / "v2-figstyle-settings.png"))

        print("HEIGHTS", json.dumps(hs), flush=True)
        check(not errors, "no console errors" + ("" if not errors else f": {errors[:3]}"))
        b.close()
    print("\n".join(report))


if __name__ == "__main__":
    main()
