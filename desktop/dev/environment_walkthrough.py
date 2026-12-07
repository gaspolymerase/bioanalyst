"""Walk through the environment record (environment.py, environment.js) in Chromium against a running demo server,
check each step, and take the screenshots (scale 2: light, dark, a phone). Fails on any console error other than the
409 answers the replay checks are expected to give.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-env --port 8809 &
    cd /tmp && uv run --no-project --with playwright python <repo>/project/desktop/dev/environment_walkthrough.py \
        --url http://127.0.0.1:8809 --home /tmp/ba-env --out <repo>/project/desktop/screenshots/redesign

(Run uv from outside the project with --no-project, so it does not sync the project's environment. --home is the demo
server's data folder: the walkthrough edits run records there to simulate a changed environment.)

1. Settings › About › Environment: Python and BenchAnalyst, the lock's sha256 and that the installed set matches it, the
   extras and backends, the CellTypist models, the uv sync command to copy (light, dark, phone).
2. "Ifng KO cohort 1", recorded as if numpy had been another version: adjust the CD3 cut on the working board, Apply:
   the replay asks first (numpy then and now); Replay anyway: the new version records both environments, and its run
   details show the record and the rebuild command.
3. "Ifng KO cohort 2", recorded as if it had segmented with StarDist: Apply is refused with what to install; Close
   makes no version.
4. A workflow package whose analysis used StarDist: the import preview's Environment section says what is missing here.
"""

import argparse
import io
import json
import time
import urllib.request
import zipfile
from pathlib import Path

from playwright.sync_api import sync_playwright

COHORT = "Ifng KO cohort 1"
OTHER = "Ifng KO cohort 2"


def call(url, body=None, raw=False, method=None, data=None, headers=None):
    req = urllib.request.Request(url, data=data if data is not None else (json.dumps(body).encode() if body is not None
                                                                           else None),
                                 headers=headers or {"Content-Type": "application/json"},
                                 method=method or ("POST" if body is not None or data is not None else "GET"))
    with urllib.request.urlopen(req) as r:
        return r.read() if raw else json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8809")
    ap.add_argument("--home", required=True)
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    base, out = args.url, Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    runs = {x["title"]: x["id"] for x in call(f"{base}/api/runs")["runs"]}
    errors, report = [], []

    def check(cond, what):
        report.append(("ok  " if cond else "FAIL") + " " + what)
        print(report[-1], flush=True)
        if not cond:
            raise AssertionError(what)

    def record_path(rid):
        return Path(call(f"{base}/api/runs/{rid}")["path"]) / "environment.json"

    def tamper(rid, fn):
        p = record_path(rid)
        rec = json.loads(p.read_text())
        fn(rec)
        p.write_text(json.dumps(rec, indent=1))
        return rec

    with sync_playwright() as p:
        browser = p.chromium.launch()

        def page(theme="light", w=1440, h=900):
            pg = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=2, color_scheme=theme)

            def on_console(m):
                if m.type == "error" and not ("409" in m.text and "Failed to load resource" in m.text):
                    errors.append(f"{m.type}: {m.text}")
            pg.on("console", on_console)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            return pg

        def until(pg, js, timeout=30.0):
            t0 = time.time()
            while time.time() - t0 < timeout:
                if pg.evaluate(js):
                    return
                pg.wait_for_timeout(100)
            raise AssertionError(f"timed out waiting for {js}")

        def shot(pg, name, el=None):
            (pg.locator(el) if el else pg).screenshot(path=str(out / name))
            report.append(f"     screenshot {name}")
            print(report[-1], flush=True)

        def drag(pg, sel, f0, f1, fy=0.55):
            bb = pg.locator(sel).bounding_box()
            y = bb["y"] + bb["height"] * fy
            pg.mouse.move(bb["x"] + bb["width"] * f0, y)
            pg.mouse.down()
            for k in range(1, 13):
                pg.mouse.move(bb["x"] + bb["width"] * (f0 + (f1 - f0) * k / 12), y)
                pg.wait_for_timeout(25)
            pg.mouse.up()

        def adjust_t(pg, rid):
            pg.goto(f"{base}/app/#/run/{rid}/analysis")
            pg.wait_for_selector("#flowboard .fb-grid", timeout=30000)
            until(pg, "!!document.querySelector('canvas.fb-cv') && document.querySelector('canvas.fb-cv').width > 0")
            pg.wait_for_timeout(500)
            pg.dblclick(".fb-tile[data-pop='T']")
            pg.wait_for_selector("#adj-cv", timeout=15000)
            pg.wait_for_timeout(400)
            drag(pg, "#adj-cv", 0.47, 0.72)
            until(pg, "((document.querySelector('#adj-status') || {}).textContent || '').startsWith('dry run,')")
            pg.wait_for_timeout(200)
            pg.click("[data-adj='apply']")

        # ------------------------------------------------------------ 1. Settings › About › Environment
        env = call(f"{base}/api/environment")
        for theme in ("light", "dark"):
            pg = page(theme, h=1500)
            pg.goto(f"{base}/app/#/settings/about")
            pg.wait_for_selector(".st-row[data-row='env.lock']", timeout=30000)
            txt = pg.locator("#st-pane").inner_text()
            if theme == "light":
                check(env["lock"]["sha256"][:16] in txt, "About › Environment: the lock's sha256")
                check("matches the lock" in txt if env["matches_lock"] else "does not match" in txt,
                      f"the installed set against the lock ({env['matches_lock']})")
                check(env["python"]["version"] in txt and "BenchAnalyst" in txt, "Python and BenchAnalyst versions")
                check("uv sync --frozen --all-extras" in txt, "the uv sync command, to copy (no install button)")
                check(pg.locator("#st-pane button", has_text="Install").count() == 0, "nothing installs from here")
                check(pg.locator(".env-chip", has_text="leiden").count() >= 1, "extras shown (leiden)")
                check(("Leiden" in txt) == (env["backends"]["scrna.clustering"]["value"] == "leiden"),
                      "the clustering backend present")
                n = len(env["celltypist_models"])
                check(n == 0 or f"{n} models" in txt, f"CellTypist models found ({n})")
            shot(pg, f"env-settings-about-{theme}.png", ".st-page")
            pg.close()
        pg = page("light", 390, 844)
        pg.goto(f"{base}/app/#/settings/about")
        pg.wait_for_selector(".st-row[data-row='env.lock']", timeout=30000)
        shot(pg, "env-settings-about-phone.png")
        pg.close()
        # an installed set that drifted from the lock (the server's answer edited in the browser: the real venv is
        # never changed): the differences and the command that fixes them
        pg = page("light", h=1500)

        def drifted(route):
            got = route.fetch().json()
            got["matches_lock"] = False
            got["lock_mismatches"] = {"version": [{"name": "numpy", "locked": "2.5.5", "installed": "2.6.0"}],
                                      "missing": [{"name": "leidenalg", "locked": "0.11.0"}],
                                      "not_in_lock": [{"name": "cellpose", "installed": "4.0.6", "in_lock": False}]}
            route.fulfill(json=got)
        pg.route("**/api/environment", drifted)
        pg.goto(f"{base}/app/#/settings/about")
        pg.wait_for_selector(".env-mism", timeout=30000)
        txt = pg.locator("#st-pane").inner_text()
        check("does not match the lock, 3 differences" in txt and "numpy" in txt and "leidenalg" in txt
              and "Make it match the lock" in txt, "a drifted installed set: the differences and the command to fix them")
        shot(pg, "env-settings-mismatch-light.png", ".st-page")
        pg.close()

        # ------------------------------------------------------------ 2. a replay in a changed environment asks first
        rid = runs[COHORT]
        rec = tamper(rid, lambda r: r["tool_packages"].update({"numpy": "2.4.0"}))
        (record_path(rid).parent / "environment_confirmed.json").unlink(missing_ok=True)   # asked afresh on a re-run
        check(call(f"{base}/api/runs/{rid}/environment")["check"]["level"] == "warn",
              "cohort 1, recorded with numpy 2.4.0: the check says result-affecting")
        before = {x["id"] for x in call(f"{base}/api/runs")["runs"]}
        pg = page()
        adjust_t(pg, rid)
        pg.wait_for_selector("#env-dialog", timeout=15000)
        dlg = pg.locator("#env-dialog").inner_text()
        check("The environment changed since this analysis ran" in dlg and "numpy" in dlg and "2.4.0" in dlg
              and env["python"]["version"] and "Replay anyway" in dlg, "Apply: the replay asks first, numpy then and now")
        check({x["id"] for x in call(f"{base}/api/runs")["runs"]} == before, "nothing replayed before the answer")
        shot(pg, "env-replay-warning-light.png")
        pg.click("[data-env-confirm]")
        until(pg, f"!location.hash.includes('{rid}')")
        new = pg.evaluate("location.hash.split('/')[2]")
        for _ in range(300):
            if call(f"{base}/api/runs/{new}")["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(0.2)
        got = call(f"{base}/api/runs/{new}/environment")
        check(got["replay"]["confirmed"] and any(d["what"] == "numpy" for d in got["replay"]["differences"]),
              "Replay anyway: the new version records both environments and the confirmation")
        check(got["rebuild"]["lock_store"] and got["rebuild"]["lock_store"].endswith(rec["lock"]["sha256"]),
              "its rebuild command points at the stored lock")
        check(call(f"{base}/api/runs/{rid}/environment")["confirmed"], "the confirmation is kept with the analysis")
        pg.goto(f"{base}/app/#/run/{new}/report")
        pg.wait_for_timeout(1200)
        if pg.locator("#keep-card [data-keep='close']").count():          # "Use this next time?": not this walkthrough's
            pg.locator("#keep-card [data-keep='close']").first.click()
            pg.wait_for_timeout(300)
        pg.locator("[data-act='details'], [data-act='run-details'], button[aria-label='Run details']").first.click()
        pg.wait_for_selector("#run-env-slot .env-run", timeout=15000)
        drawer = pg.locator("#run-details").inner_text()
        check("uv sync --frozen --all-extras --project" in drawer and "git checkout" in drawer,
              "run details: the record, and the rebuild command with the commit to check out")
        pg.locator("#run-env-slot").scroll_into_view_if_needed()
        shot(pg, "env-run-record-light.png", "#run-details")
        pg.close()

        # ------------------------------------------------------------ 3. a backend it used is missing: refused
        rid2 = runs[OTHER]
        tamper(rid2, lambda r: r.update(backends_used={"ihc.segmentation": {"value": "stardist", "method": "stardist"}}))
        before = {x["id"] for x in call(f"{base}/api/runs")["runs"]}
        pg = page()
        adjust_t(pg, rid2)
        pg.wait_for_selector("#env-dialog", timeout=15000)
        dlg = pg.locator("#env-dialog").inner_text()
        check("cannot be replayed here" in dlg and "stardist" in dlg and "Replay anyway" not in dlg,
              "StarDist used and missing: refused, no way to replay anyway, with what to install")
        shot(pg, "env-replay-refused-light.png")
        pg.locator("#env-dialog button", has_text="Close").click()
        pg.wait_for_timeout(500)
        check({x["id"] for x in call(f"{base}/api/runs")["runs"]} == before, "Close: no new version")
        pg.close()

        # ------------------------------------------------------------ 4. a workflow package's environment
        wfs = call(f"{base}/api/workflows")["workflows"]
        slug = next(w["slug"] for w in wfs if w["name"].startswith("Blood T cells"))
        data = call(f"{base}/api/workflows/{slug}/export", {}, raw=True)
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as z, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as o:
            for n in z.namelist():
                b = z.read(n)
                if n == "manifest.json":
                    m = json.loads(b)
                    check(bool(m["environment"]["lock_sha256"]), "the manifest records the lock sha256")
                    m["environment"]["backends"]["ihc.segmentation"] = {"value": "stardist"}
                    b = json.dumps(m).encode()
                o.writestr(n, b)
        tok = call(f"{base}/api/packages/preview?name=blood-t-cells.bawf", data=buf.getvalue(),
                   headers={"Content-Type": "application/octet-stream"})["token"]
        pg = page(h=1400)
        pg.goto(f"{base}/app/#/import/{tok}")
        pg.wait_for_selector("#gal-sec-env", timeout=20000)
        sec = pg.locator("#gal-sec-env").inner_text()
        check("uv.lock" in sec and "missing here" in sec and "Segmentation" in sec,
              "import preview: the environment it was made in, and what is missing here")
        # the section at the top of the page (the import bar sticks to the bottom of the window)
        pg.evaluate("(() => { const s = document.querySelector('#gal-sec-env'); s.scrollIntoView({block: 'start'}); "
                    "const m = document.querySelector('#main'); if (m) m.scrollTop -= 90; })()")
        pg.wait_for_timeout(300)
        shot(pg, "env-import-preview-light.png")
        pg.close()
        browser.close()
    if errors:
        print("\n".join(errors))
        raise AssertionError(f"{len(errors)} console errors")
    print(f"{sum(r.startswith('ok') for r in report)} checks passed")


if __name__ == "__main__":
    main()
