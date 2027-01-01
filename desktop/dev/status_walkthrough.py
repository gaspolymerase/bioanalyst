"""The status lights and the alerts, walked through in Chromium against a small scripted server, checked and screenshot.

    .venv/bin/python desktop/dev/status_walkthrough.py --serve --home /tmp/ba-status --port 8824 &
    uv run --no-project --with playwright --with pillow python desktop/dev/status_walkthrough.py \
        --url http://127.0.0.1:8824 --out desktop/screenshots/redesign

The server (--serve) has a scripted stand-in for the model (demo_server.DemoClient, every number from the real tools):
one finished flow analysis to look at, and data folders the walk-through starts analyses on while it looks at that one:
a slow one (about 20 s), one that stops at the Labels checkpoint, one whose model server is down.

Checks (fails on the first that does not hold, and on any console error, page error or failed request):
  - nothing asks for notification permission on load;
  - a started analysis gets a breathing --strand light; every light is on the document timeline's phase, so the
    sidebar's redraws do not restart the breath;
  - an analysis reaching a review checkpoint while another is on screen: one toast ("... needs your answer: confirm the
    sample labels", with Open), an amber light on its row, a count on the Inbox, "(1) BenchAnalyst", an amber dot on the
    favicon; the in-app prompt for system notifications, once; no duplicate toast over later reads;
  - the slow analysis finishing: a toast and a green check, which clears once the analysis is opened and stays cleared
    after a reload; Open on the toast opens the waiting analysis, whose header carries the amber light;
  - with the window in the background, a model server failure: a toast with the error in plain words and a system
    notification;
  - Settings › Notifications; prefers-reduced-motion keeps the shapes and stops the animation; dark mode.
Screenshots: v2-status-*.png and two GIFs of the breathing and the attention pulse (scale 2).
"""

import argparse
import io
import json
import shutil
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

SLOW = 1.4          # seconds per model turn of the slow analysis


# ------------------------------------------------------------------ the scripted server
def serve(home, port):
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "tests"))
    sys.path.insert(0, str(HERE))
    import uvicorn
    from fastapi.testclient import TestClient

    from benchanalyst.agent import AgentConfig
    from benchanalyst.web import create_app
    from demo_server import (CHECKPOINT_SHEET, FLOW_REPORT_B, FLOW_SHEET, DemoClient, checkpoint_steps, flow_steps,
                             write_flow)

    class Client(DemoClient):
        def create(self, model, messages, tools=None, **kw):
            if tools is not None and "slow demo" in messages[1]["content"]:
                time.sleep(SLOW)
            return super().create(model, messages, tools=tools, **kw)

    def down(_messages):
        raise ConnectionError("Connection refused")

    home = Path(home).expanduser()
    if home.exists():
        shutil.rmtree(home)
    data = home / "demo-data"
    write_flow(data / "cohort2", {"m3": .25, "m5": .5, "m6": .45}, FLOW_SHEET.format(
        title="T cells in Ifng knockout blood, cohort 2", n=3, samples="m3, m5, m6",
        conds="m3 knockout (re-bled); m5, m6 wild type"), seed=5)
    write_flow(data / "lung", {"w1": .32, "w2": .36, "w3": .30, "k1": .55, "k2": .6, "k3": .52}, CHECKPOINT_SHEET, seed=21)
    write_flow(data / "thymus", {"t1": .35, "t2": .55, "t3": .5}, FLOW_SHEET.format(
        title="Thymus T cells (slow demo)", n=3, samples="t1 to t3", conds="t1 control; t2, t3 treated"), seed=13)
    write_flow(data / "spleen", {"s1": .3, "s2": .45}, FLOW_SHEET.format(
        title="Spleen T cells (server down demo)", n=2, samples="s1, s2", conds="s1 control; s2 treated"), seed=11)
    conds_b = {"m3": {"genotype": "KO", "subject": "m3"}, "m5": {"genotype": "WT", "subject": "m5"},
               "m6": {"genotype": "WT", "subject": "m6"}}
    scripts = {
        "cohort 2": flow_steps(["m3", "m5", "m6"], FLOW_REPORT_B, conditions=conds_b),
        "checkpoint demo": checkpoint_steps(),
        "slow demo": flow_steps(["t1", "t2", "t3"], "T cells were [[flow/metric/pct_t_of_live/t1]], "
                                "[[flow/metric/pct_t_of_live/t2]] and [[flow/metric/pct_t_of_live/t3]] of live cells."),
        "server down demo": [[("read_file", {"name": "experiment.md"})], down],
    }
    demo = Client(scripts)
    app = create_app(home, AgentConfig(max_turns=40, base_url="http://127.0.0.1:31800/v1", model="demo-scripted"),
                     client_factory=lambda: demo)
    tc = TestClient(app)
    jid = tc.post("/api/runs/local", json={"paths": [str(data / "cohort2")], "title": "Ifng KO cohort 2"}).json()["id"]
    for _ in range(600):
        st = tc.get(f"/api/runs/{jid}").json()
        if st["status"] in ("finished", "stopped", "error"):
            break
        time.sleep(0.2)
    print(f"Ifng KO cohort 2: {st['status']}", flush=True)
    print(f"http://127.0.0.1:{port}/app/", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


# ------------------------------------------------------------------ the walk-through
FAKE_NOTIFICATION = """
(() => {
  window.__permAsked = 0; window.__notes = [];
  class FakeNotification {
    constructor(title, opts) { window.__notes.push({ title, body: (opts || {}).body, tag: (opts || {}).tag }); this.onclick = null; }
    close() {}
    static requestPermission() {
      window.__permAsked += 1; FakeNotification.permission = 'granted';
      try { sessionStorage.setItem('fake.permission', 'granted'); } catch (e) {}
      return Promise.resolve('granted');
    }
  }
  let kept = null;
  try { kept = sessionStorage.getItem('fake.permission'); } catch (e) {}
  FakeNotification.permission = kept || 'default';     // what the browser remembers across a reload
  window.Notification = FakeNotification;
})();
"""
FRESH_SEEN = """try { if (!localStorage.getItem('ba.status.seen.v1')) localStorage.setItem('ba.status.seen.v1', JSON.stringify({ since: 0, runs: {} })); } catch (e) {}"""

# a sheet of every light with its word, drawn by status.js's own markup and its styles (shell.css)
LEGEND = """async () => {
  const m = await import('/app/status.js');
  const box = document.createElement('div');
  box.id = 'sl-legend';
  box.className = 'page';
  box.style.maxWidth = '340px';
  const rows = [['running', 'Working'], ['queued', 'Queued'], ['input', 'Needs your answer'], ['done', 'Finished, not opened yet'],
    ['error', 'Stopped with an error'], ['stopped', 'Stopped before it finished']];
  box.innerHTML = '<h1>Status lights</h1>' + rows.map(([k, w]) => `<div class="an-row">${m.lightHtml(k)}<span class="aname">${w}</span></div>`).join('')
    + '<div class="proj-row"><span class="pname">Inbox</span>' + m.groupBadge([{ status: 'waiting' }, { status: 'waiting' }]) + '<span class="pcount">7</span></div>';
  const main = document.querySelector('#main');
  main.innerHTML = '';
  main.appendChild(box);
}"""


def post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json"}, method="POST")
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def walk(base, out):
    from playwright.sync_api import sync_playwright
    out.mkdir(parents=True, exist_ok=True)
    home = Path(get(f"{base}/api/health")["home"])
    data = home / "demo-data"
    runs = {x["title"]: x["id"] for x in get(f"{base}/api/runs")["runs"]}
    report, problems = [], []

    def check(ok, what):
        report.append(("ok   " if ok else "FAIL ") + what)
        print(report[-1], flush=True)
        assert ok, what

    def start(folder, title, **kw):
        return post(f"{base}/api/runs/local", {"paths": [str(data / folder)], "title": title, **kw})["id"]

    with sync_playwright() as p:
        b = p.chromium.launch()

        def page(dark=False, reduced=False, fresh_seen=False, w=1440, h=900):
            ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2,
                                color_scheme="dark" if dark else "light", reduced_motion="reduce" if reduced else "no-preference")
            ctx.add_init_script(FAKE_NOTIFICATION)
            if fresh_seen:
                ctx.add_init_script(FRESH_SEEN)
            pg = ctx.new_page()
            pg.on("console", lambda m: problems.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: problems.append(f"page error: {e}"))
            pg.on("response", lambda r: problems.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)
            return pg

        def shot(pg, name, **kw):
            pg.screenshot(path=str(out / f"v2-status-{name}.png"), **kw)

        def frames(pg, name, anim, period, n, hold=()):
            """n frames of one period, the lights' animations held at fixed times (no timing jitter), then a GIF; the
            animations in `hold` stay still (another period would not loop)"""
            from PIL import Image
            paths = []
            box = pg.locator("#tree").bounding_box()
            clip = {"x": box["x"], "y": box["y"], "width": box["width"], "height": min(box["height"], 150)}
            pg.evaluate("names => { for (const a of document.getAnimations()) if (names.includes(a.animationName)) a.pause(); }", list(hold))
            for i in range(n):
                t = period * i / n
                pg.evaluate("""([names, t]) => { for (const a of document.getAnimations())
                  if (names.includes(a.animationName)) { a.pause(); a.currentTime = t; } }""", [anim, t])
                f = out / f".frame-{name}-{i}.png"
                pg.screenshot(path=str(f), clip=clip)
                paths.append(f)
            pg.evaluate("names => { for (const a of document.getAnimations()) if (names.includes(a.animationName)) a.play(); }", [*anim, *hold])
            ims = [Image.open(f).convert("RGB") for f in paths]
            ims[0].save(out / f"v2-status-{name}.gif", save_all=True, append_images=ims[1:], duration=int(period / n), loop=0,
                        optimize=True)
            shutil.copy(paths[0], out / f"v2-status-{name}-1.png")
            shutil.copy(paths[n // 2], out / f"v2-status-{name}-2.png")
            for f in paths:
                f.unlink()

        def row(pg, name):
            return pg.locator(".an-row", has_text=name)

        # ---------------------------------------------------------------- looking at one analysis
        pg = page()
        cohort = runs["Ifng KO cohort 2"]
        pg.goto(f"{base}/app/#/run/{cohort}")
        pg.wait_for_selector("#run-title", timeout=20000)
        pg.wait_for_selector(".an-row.on", timeout=20000)
        pg.wait_for_timeout(1500)
        check(pg.evaluate("window.__permAsked") == 0, "no notification permission is asked on load")
        check(pg.title() == "BenchAnalyst", "the title has no count while nothing waits")
        check(row(pg, "Ifng KO cohort 2").locator(".sl").count() == 0, "the finished analysis on screen has no light")
        print("document.hasFocus() in this browser:", pg.evaluate("document.hasFocus()"), flush=True)

        # ---------------------------------------------------------------- another analysis starts: the breathing light
        start("thymus", "Thymus T cells")
        light = row(pg, "Thymus T cells").locator(".sl-running")
        light.wait_for(timeout=20000)
        check(light.get_attribute("role") == "img" and light.get_attribute("aria-label") == "Working", "running: role img, aria-label Working")
        anim = pg.evaluate("() => getComputedStyle(document.querySelector('.an-row .sl-running'), '::before').animationName")
        check(anim == "sl-breathe", f"running: the dot breathes ({anim})")
        pg.wait_for_timeout(4500)            # two redraws of the sidebar at least
        drift = pg.evaluate("""() => {
          const now = document.timeline.currentTime, P = 2400;
          return document.getAnimations().filter((a) => a.animationName === 'sl-breathe')
            .map((a) => { const t = a.effect.getComputedTiming().localTime - a.effect.getTiming().delay; const d = Math.abs(((t % P) + P) % P - now % P); return Math.min(d, P - d); });
        }""")
        check(drift and max(drift) < 20, f"running: every breathing light is on the timeline's phase after redraws (off by {max(drift or [0]):.0f} ms)")
        frames(pg, "breathing", ["sl-breathe"], 2400, 12)
        shot(pg, "running")

        # ---------------------------------------------------------------- one reaches a checkpoint while another is on screen
        start("lung", "Lung T cells, KO vs WT", checkpoints=True)
        toast = pg.locator(".al-item.al-input")
        toast.wait_for(timeout=30000)
        text = toast.inner_text()
        check("Lung T cells, KO vs WT needs your answer: confirm the sample labels" in text.replace("\n", " "),
              f"needs input: the toast says who and what ({text.splitlines()[0]})")
        check(toast.locator("[data-al-open]").inner_text() == "Open", "needs input: the toast has Open")
        pg.wait_for_function("document.title === '(1) BenchAnalyst'", timeout=10000)
        check(True, "needs input: the title reads (1) BenchAnalyst")
        lung = row(pg, "Lung T cells, KO vs WT").locator(".sl-input")
        lung.wait_for(timeout=10000)
        check(lung.get_attribute("aria-label") == "Needs your answer", "needs input: an amber light on its row, aria-label Needs your answer")
        check("confirm the sample labels" in (lung.get_attribute("title") or ""), "needs input: the light's hover text says what")
        attn = pg.evaluate("() => getComputedStyle(document.querySelector('.an-row .sl-input'), '::after').animationName")
        check(attn == "sl-attn", f"needs input: its own pulse, not the breath ({attn})")
        count = pg.locator(".proj-row .sl-count").first
        check(count.inner_text() == "1" and "1 analysis needs your answer" in count.get_attribute("aria-label"), "needs input: a count on the Inbox header")
        fav = pg.evaluate("document.querySelector('link[rel=icon]').getAttribute('href')")
        check(fav.startswith("data:image/svg+xml"), "needs input: the favicon carries the amber dot")
        ask = pg.locator(".al-item.al-ask")
        check(ask.count() == 1 and pg.evaluate("window.__permAsked") == 0, "the in-app prompt for system notifications appears, no browser dialog yet")
        shot(pg, "input")
        frames(pg, "attention", ["sl-attn"], 2000, 10, hold=["sl-breathe"])
        pg.click(".al-item.al-ask [data-al-allow]")
        pg.wait_for_timeout(300)
        check(pg.evaluate("window.__permAsked") == 1 and pg.locator(".al-item.al-ask").count() == 0, "Allow asks the browser once, from the click")
        pg.wait_for_timeout(5000)            # more reads of the tree: the same event never toasts twice
        check(pg.locator(".al-item.al-input").count() == 1, "no duplicate toast over later reads")

        # ---------------------------------------------------------------- the slow one finishes
        fin = pg.locator(".al-item.al-finished")
        fin.wait_for(timeout=90000)
        check("Thymus T cells finished" in fin.inner_text().replace("\n", " "), "finished: a toast")
        done = row(pg, "Thymus T cells").locator(".sl-done")
        done.wait_for(timeout=10000)
        check(done.get_attribute("aria-label") == "Finished", "finished: a green check on its row, aria-label Finished")
        shot(pg, "finished")
        # Open on the waiting analysis's toast
        pg.click(".al-item.al-input [data-al-open]")
        pg.wait_for_selector("#run-title .sl-input", timeout=20000)
        pg.wait_for_function("() => !document.querySelector('.al-item.al-input')", timeout=3000)
        check(True, "Open: the toast goes, the analysis opens")
        check("Needs your answer" in pg.locator("#run-meta").inner_text(), "the run header's status line says Needs your answer, with the amber light")
        pg.wait_for_timeout(600)
        shot(pg, "header", clip={"x": 240, "y": 0, "width": 1200, "height": 190})
        # opening the finished one clears its check, for good
        row(pg, "Thymus T cells").click()
        pg.wait_for_function("() => !document.querySelector('.an-row.on .sl-done') && document.querySelector('.an-row.on')?.textContent.includes('Thymus')", timeout=10000)
        check(row(pg, "Thymus T cells").locator(".sl").count() == 0, "opened: the finished analysis settles to no mark")
        pg.wait_for_function("() => !document.querySelector('.al-item.al-finished')", timeout=3000)
        check(True, "opened: its toast goes too")
        pg.goto(f"{base}/app/#/run/{cohort}")
        pg.reload()
        pg.wait_for_selector(".an-row.on", timeout=20000)
        pg.wait_for_timeout(1200)
        check(row(pg, "Thymus T cells").locator(".sl-done").count() == 0, "seen is remembered after a reload")
        check(pg.title() == "(1) BenchAnalyst", "after a reload: the title still counts the waiting analysis, no toast repeats")
        check(pg.locator(".al-item").count() == 0, "after a reload: no alert repeats")
        shot(pg, "seen", clip={"x": 0, "y": 0, "width": 240, "height": 360})

        # ---------------------------------------------------------------- in the background: an error
        pg.evaluate("() => { document.hasFocus = () => false; }")
        start("spleen", "Spleen T cells")
        err = pg.locator(".al-item.al-error")
        err.wait_for(timeout=30000)
        check("Spleen T cells stopped with an error: could not reach the model server" in err.inner_text().replace("\n", " "),
              "error: the toast says it in plain words")
        notes = pg.evaluate("window.__notes")
        check(any(n["title"] == "Spleen T cells" and "could not reach the model server" in (n["body"] or "") for n in notes),
              f"error: a system notification while the window is in the background ({len(notes)} sent)")
        check(row(pg, "Spleen T cells").locator(".sl-error").get_attribute("aria-label") == "Stopped with an error", "error: a red square on its row")
        pg.evaluate("() => { delete document.hasFocus; }")
        shot(pg, "error")
        pg.locator(".al-item [data-al-close]").first.click()

        # ---------------------------------------------------------------- folders in the sidebar
        runs_before = sorted(p.name for p in (home / "runs").iterdir())
        pg.hover(".proj-row")
        pg.click('[data-new-folder="_inbox"]')
        pg.fill("#tf-pop input[name=name]", "Lung study")
        pg.click("#tf-pop button.primary")
        folder = pg.locator(".tf-folder", has_text="Lung study")
        folder.wait_for(timeout=10000)
        check(folder.locator(":scope > .tf-row .pcount").inner_text() == "0", "folders: a new folder in the Inbox, empty (count 0)")
        pg.drag_and_drop('.an-row:has-text("Lung T cells, KO vs WT")', '.tf-folder:has-text("Lung study") > .tf-row')
        pg.wait_for_function("() => document.querySelector('.tf-folder .an-row')?.textContent.includes('Lung T cells')", timeout=10000)
        check(folder.locator(":scope > .tf-row .pcount").inner_text() == "1", "folders: an analysis dragged in, the folder counts 1")
        check(folder.locator(":scope > .tf-row .sl-count").inner_text() == "1", "folders: the amber roll-up shows it needs an answer")
        # the keyboard way: the row's ⋯ menu, Move to folder…
        menu = pg.locator('.an-row:has-text("Thymus T cells") + .an-menu')
        menu.focus()
        pg.keyboard.press("Enter")
        pg.wait_for_selector('#tf-pop [data-tf-act="move-list"]')
        check(pg.evaluate("document.activeElement.dataset.tfAct") == "move-list", "folders: the ⋯ menu opens with the focus on Move to folder…")
        pg.keyboard.press("Enter")
        pg.wait_for_selector('#tf-pop [data-tf-act="move-to"]')
        shot(pg, "folders-move")
        pg.click('#tf-pop [data-tf-act="move-to"]:has-text("Lung study")')
        pg.wait_for_function("() => document.querySelectorAll('.tf-folder .an-row').length === 2", timeout=10000)
        check(folder.locator(":scope > .tf-row .pcount").inner_text() == "2", "folders: Move to folder… from the keyboard, the count is 2")
        # a subfolder, with the failed analysis in it: the folder's count takes it in
        pg.locator('.tf-folder:has-text("Lung study") > .tf-row .tf-menu-btn').click()
        pg.click('#tf-pop [data-tf-act="new-sub"]')
        pg.fill("#tf-pop input[name=name]", "Reruns")
        pg.click("#tf-pop button.primary")
        pg.locator(".tf-sub", has_text="Reruns").wait_for(timeout=10000)
        pg.locator('.an-row:has-text("Spleen T cells") + .an-menu').click()
        pg.click('#tf-pop [data-tf-act="move-list"]')
        pg.click('#tf-pop [data-tf-act="move-to"]:has-text("Reruns")')
        pg.wait_for_function("() => document.querySelector('.tf-sub .an-row')?.textContent.includes('Spleen')", timeout=10000)
        check(folder.locator(":scope > .tf-row .pcount").inner_text() == "3", "folders: a subfolder's analyses count in its folder (3)")
        pg.reload()
        pg.wait_for_selector(".tf-folder", timeout=20000)
        pg.wait_for_timeout(800)
        check(pg.locator(".tf-folder", has_text="Lung study").locator(":scope > .tf-row .pcount").inner_text() == "3", "folders: they survive a reload")
        shot(pg, "folders", clip={"x": 0, "y": 0, "width": 240, "height": 420})
        # deleting the folder: its analyses go back to the Inbox, nothing is deleted
        pg.locator('.tf-folder:has-text("Lung study") > .tf-row .tf-menu-btn').click()
        pg.click('#tf-pop [data-tf-act="delete"]')
        conf = pg.locator("#tf-pop .tf-confirm").inner_text()
        check("move to Inbox" in conf and "No analysis is deleted" in conf, f"folders: the delete confirm says where the analyses go ({conf.splitlines()[0][:60]}…)")
        shot(pg, "folders-delete")
        pg.click('#tf-pop [data-tf-act="delete-yes"]')
        pg.wait_for_function("() => ![...document.querySelectorAll('.tf-name')].some((n) => n.textContent === 'Lung study')", timeout=10000)
        check(row(pg, "Lung T cells, KO vs WT").count() == 1 and row(pg, "Thymus T cells").count() >= 1, "folders: deleted, its analyses are back in the Inbox")
        check(pg.locator(".tf-folder", has_text="Reruns").count() == 1, "folders: its subfolder moved up a level, with its analysis")
        check(sorted(p.name for p in (home / "runs").iterdir()) == runs_before, "folders: no run folder moved")

        # ---------------------------------------------------------------- an analysis's files in groups
        pg.goto(f"{base}/app/#/run/{cohort}/results")
        pg.wait_for_selector("#fc-files", timeout=20000)
        pg.click("#fc-files > summary")
        groups = pg.locator("#fc-files .og-group > summary .og-title").all_inner_texts()
        check(groups == ["Tables", "Report and methods", "Data and environment"] or groups[:1] == ["Tables"],
              f"files: grouped ({', '.join(groups)})")
        pg.locator("#fc-files").scroll_into_view_if_needed()
        pg.wait_for_timeout(400)
        shot(pg, "files")
        with urllib.request.urlopen(f"{base}/api/runs/{cohort}/archive") as r:
            names = zipfile.ZipFile(io.BytesIO(r.read())).namelist()
        check(f"{cohort}/Tables/summary.csv" in names and f"{cohort}/Data and environment/reproduce.py" in names,
              "files: the export zip uses the same folders")
        pg.goto(f"{base}/app/#/run/{cohort}/figures")
        pg.wait_for_selector(".og-section .og-group", timeout=30000)
        check(pg.locator(".og-section .og-group").count() >= 3, "files: the Figures stage lists the same groups below the figure editor")

        # ---------------------------------------------------------------- Settings › Notifications
        pg.goto(f"{base}/app/#/settings/notifications")
        pg.wait_for_selector("[data-notify-mode]", timeout=20000)
        on = pg.locator("[data-notify-mode].on")
        check(on.get_attribute("data-notify-mode") == "notify", "Settings: Notify is the default")
        check(pg.locator('[data-notify-mode="front"]').is_disabled(), "Settings: bring to front is offered, disabled in a browser tab (desktop only)")
        pg.click('[data-notify-mode="off"]')
        check(pg.evaluate("JSON.parse(localStorage.getItem('ba.notify.mode'))") == "off", "Settings: the choice is kept")
        pg.click('[data-notify-mode="notify"]')
        shot(pg, "settings")

        # ---------------------------------------------------------------- the lights at rest, reduced motion, dark
        for name, kw in (("legend", {}), ("legend-dark", {"dark": True}), ("reduced-motion", {"reduced": True})):
            pg = page(**kw)
            pg.goto(f"{base}/app/#/settings/notifications")
            pg.wait_for_selector("[data-notify-mode]", timeout=20000)
            pg.evaluate(LEGEND)
            pg.wait_for_selector("#sl-legend .sl-input")
            if kw.get("reduced"):
                names = pg.evaluate("""() => [...document.querySelectorAll('#sl-legend .sl')].flatMap((e) =>
                  [getComputedStyle(e, '::before').animationName, getComputedStyle(e, '::after').animationName])""")
                check(set(names) == {"none"}, "reduced motion: no light moves")
                ring = pg.evaluate("() => getComputedStyle(document.querySelector('#sl-legend .sl-input'), '::after').borderTopWidth")
                check(ring.endswith("px") and float(ring[:-2]) >= 1, f"reduced motion: the shapes stay (the bullseye's ring, {ring})")
            pg.wait_for_timeout(300)
            shot(pg, name, clip={"x": 240, "y": 0, "width": 420, "height": 330})
        pg = page(reduced=True, fresh_seen=True)
        start("thymus", "Thymus T cells, again")
        pg.goto(f"{base}/app/#/run/{cohort}")
        pg.wait_for_selector(".an-row .sl-running", timeout=20000)
        pg.wait_for_timeout(800)
        shot(pg, "reduced-motion-sidebar", clip={"x": 0, "y": 0, "width": 240, "height": 360})
        pg = page(dark=True, fresh_seen=True)
        pg.goto(f"{base}/app/#/run/{cohort}")
        pg.wait_for_selector(".an-row .sl-input", timeout=20000)
        pg.wait_for_timeout(800)
        shot(pg, "dark", clip={"x": 0, "y": 0, "width": 240, "height": 360})
        b.close()

    check(not problems, f"no console errors, page errors or failed requests ({problems[:3]})")
    print(f"\n{len(report)} checks passed", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--serve", action="store_true", help="run the scripted server instead of the walk-through")
    ap.add_argument("--home", help="a scratch folder for --serve (it is emptied)")
    ap.add_argument("--port", type=int, default=8824)
    ap.add_argument("--url", default="http://127.0.0.1:8824")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    if args.serve:
        if not args.home:
            ap.error("--serve needs --home")
        serve(args.home, args.port)
    else:
        walk(args.url, Path(args.out))


if __name__ == "__main__":
    main()
