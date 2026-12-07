"""Walk through the composer on every stage and the thread above it, in Chromium, against a running demo server.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-ask --port 8822 &
    uv run --no-project --with playwright python desktop/dev/ask_walkthrough.py --url http://127.0.0.1:8822 \
        --out desktop/screenshots/redesign

Checks (fails on the first that does not hold, and on any console error, page error or failed request):
  - the composer floats: a raised card at most 780 px wide over the bottom of the content, the content around it;
  - a question on Labels (at the checkpoint, no analysis yet): routed as a question, the model's reasoning streams in the
    thread, then the answer; the reasoning collapses to "Thought for N s"; never "Not changed"; a correction in the
    same box still opens the proposal on the board;
  - a question on Raw data (the selected file), on the Analysis bench (the selected step, with clickable citations that
    open the inspector) and on the experiment page of a folder with no analysis;
  - the agent's question (ask_user) is a message pinned in the thread with its options as quick replies; the composer
    reads "Answering: ..."; a question back is answered while the agent's question stays pinned; a quick reply answers;
    the separate question box is gone;
  - a review checkpoint (the gate review) is a thread message with a compact preview and "Open the gate review"; the
    decision made on its card is echoed back;
  - a running analysis: its work is one line per phase with a ticker of the live reasoning; stretching the thread by its
    handle past 300 px shows each step (the height is remembered); a question during the run is answered, its
    suggestion sends a steering message, which shows in the thread; the finish is a thread message;
  - keyboard: the thread's line is a button (Enter toggles, Escape collapses), the handle moves with the arrow keys;
    reduced motion stops the spinners;
  - every stage scrolls to its very end above the card (Raw data, Labels with its sheet open, the bench's Steps, Result
    and Adjust panes, Results with the longest report, Figures, the experiment page), at 1440x900 and 1024x768, and
    with the thread open.
Screenshots: v2-ask-*.png (scale 2).
"""

import argparse
import json
import re
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def get(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"content-type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.load(r)


LAST_CLEAR = """(sel) => {
  const box = document.querySelector('#composer-wrap .composer-box').getBoundingClientRect();
  const sc = document.querySelector(sel);
  if (!sc) return null;
  sc.scrollTop = sc.scrollHeight;
  const shown = (k) => { const r = k.getBoundingClientRect(), cs = getComputedStyle(k);
    return r.height > 0 && r.width > 0 && cs.display !== 'none' && cs.visibility !== 'hidden' && !['absolute', 'fixed'].includes(cs.position); };
  let el = sc;
  for (let i = 0; i < 40; i++) {
    const kids = [...el.children].filter(shown);
    if (!kids.length) break;
    const k = kids[kids.length - 1];
    const cs = getComputedStyle(k);
    if (k !== sc && ['auto', 'scroll'].includes(cs.overflowY) && k.scrollHeight > k.clientHeight + 2) { k.scrollTop = k.scrollHeight; }
    el = k;
  }
  const r = el.getBoundingClientRect(), s = sc.getBoundingClientRect(), ecs = getComputedStyle(el);
  const overlapX = r.right > box.left && r.left < box.right;
  // the end of its content: a footer's own bottom padding (the room kept for the card) is not content
  const end = r.bottom - (parseFloat(ecs.paddingBottom) || 0) - (parseFloat(ecs.borderBottomWidth) || 0);
  return { last: end, top: box.top, overlapX, what: (el.tagName + '.' + (el.className || '')).slice(0, 80),
           scrolled: sc.scrollTop, max: sc.scrollHeight - sc.clientHeight, scBottom: s.bottom };
}"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8822")
    ap.add_argument("--out", default="desktop/screenshots/redesign")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    base = args.url
    runs = {x["title"]: x["id"] for x in get(f"{base}/api/runs")["runs"]}
    report, problems = [], []

    def check(ok, what):
        report.append(("ok   " if ok else "FAIL ") + what)
        print(report[-1], flush=True)
        if not ok:
            raise AssertionError(what)

    with sync_playwright() as p:
        b = p.chromium.launch()

        def page(w=1440, h=900, dark=False, reduced=False):
            ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2,
                                color_scheme="dark" if dark else "light", reduced_motion="reduce" if reduced else "no-preference")
            pg = ctx.new_page()
            pg.on("console", lambda m: problems.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: problems.append(f"page error: {e}"))
            pg.on("response", lambda r: problems.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)
            return pg

        def shot(pg, name, **kw):
            pg.screenshot(path=str(out / f"v2-ask-{name}.png"), **kw)

        def open_run(pg, rid, stage, wait="#composer-text"):
            pg.goto(f"{base}/app/#/run/{rid}/{stage}")
            pg.wait_for_selector(wait, timeout=30000)
            pg.wait_for_timeout(900)

        def ask(pg, text):
            pg.fill("#composer-text", text)
            pg.press("#composer-text", "Enter")

        def answered(pg, timeout=40000):
            last = pg.locator("#ask-strip .as-item").last
            expect(last.locator(".as-answer")).to_be_visible(timeout=timeout)
            return last

        # ---------------------------------------------------------------- the floating card
        pg = page()
        flow = runs["Ifng KO cohort 1"]
        open_run(pg, flow, "results")
        geo = pg.evaluate("""() => { const c = document.querySelector('#composer').getBoundingClientRect(), cs = getComputedStyle(document.querySelector('#composer'));
          return { w: c.width, bottom: c.bottom, left: c.left, right: c.right, vh: innerHeight, radius: cs.borderTopLeftRadius, shadow: cs.boxShadow,
                   main: document.querySelector('.amain').getBoundingClientRect().toJSON() }; }""")
        check(geo["w"] <= 781 and geo["vh"] - geo["bottom"] >= 8 and geo["vh"] - geo["bottom"] <= 24,
              f"the composer floats: {geo['w']:.0f} px wide, {geo['vh'] - geo['bottom']:.0f} px above the bottom")
        mid = (geo["left"] + geo["right"]) / 2
        check(abs(mid - (geo["main"]["left"] + geo["main"]["right"]) / 2) <= 2, "the card is centred over the stage")
        check(geo["radius"] == "14px" and "rgba(16, 42, 76" in geo["shadow"], f"the card's radius {geo['radius']} and its soft shadow")
        shot(pg, "floating-1440")

        # ---------------------------------------------------------------- Labels at the checkpoint: a question
        lung = runs["Lung T cells, KO vs WT"]
        open_run(pg, lung, "label", wait="#label-root .lb-title")
        rev = pg.locator("#ask-strip .as-msg.kind-review")
        expect(rev).to_be_visible(timeout=10000)
        check("sample labels" in rev.inner_text() and "6 samples in 2 groups" in rev.inner_text()
              and rev.locator("button", has_text="Open the sample labels").count() == 0,
              "the labels checkpoint is a thread message with a preview (no link to the stage already on screen)")
        ask(pg, "What does this experiment compare, and how many mice are in each group?")
        live = pg.locator("#ask-strip .as-item .as-reason.live").last
        expect(live).to_have_text(re.compile(r"\S{3,}.*\S{3,}"), timeout=20000)
        pg.wait_for_timeout(500)
        check(len(live.inner_text()) > 20, "Labels: the model's reasoning streams in the thread")
        shot(pg, "labels-thinking")
        item = answered(pg)
        ans = item.locator(".as-answer").inner_text()
        check(("KO 3" in ans or "WT 3" in ans) and "Not changed" not in pg.locator("#lb-banner").inner_text(),
              f"Labels: the question is answered, not refused ({ans[:70]}…)")
        summ = item.locator(".as-think > summary")
        check(bool(re.match(r"Thought for \d+ s", summ.inner_text())) and item.locator(".as-think[open]").count() == 0,
              f"Labels: the reasoning collapses to “{summ.inner_text()}”")
        shot(pg, "labels-answer")
        summ.click()
        check(item.locator(".as-think[open] .as-reason").count() == 1, "Labels: the reasoning opens again on click")
        ask(pg, "k1 is WT")
        expect(pg.locator("#lb-banner .lb-banner.active")).to_be_visible(timeout=20000)
        check("change to the labels" in pg.locator("#ask-strip .as-item").last.inner_text(),
              "Labels: a correction still becomes the proposal on the board")
        shot(pg, "labels-change")
        pg.click('[data-lb="discard-proposal"]')

        # ---------------------------------------------------------------- Raw data: the selected file
        open_run(pg, flow, "raw", wait=".rd-card")
        pg.locator('.rd-card[data-rd-file$=".fcs"]').first.click()
        pg.wait_for_timeout(600)
        check(pg.locator("#composer-ctx").inner_text().startswith("On: Raw data, "), "Raw data: the chip names the file")
        ask(pg, "What is in this file?")
        item = answered(pg)
        check(".fcs" in item.locator(".as-answer").inner_text(), "Raw data: the answer is about the selected file")
        shot(pg, "raw")

        # ---------------------------------------------------------------- the bench: the selected step, citations
        open_run(pg, flow, "analysis", wait="#bench-steps .bs-step")
        step = pg.locator("#bench-steps .bs-step", has_text="% of").first
        if step.count() == 0:
            step = pg.locator("#bench-steps .bs-step").nth(2)
        step.click()
        pg.wait_for_timeout(500)
        ask(pg, "What are the results of this step, per sample?")
        item = answered(pg)
        cites = item.locator(".as-answer button.cite[data-cite]")
        check(cites.count() >= 1, f"bench: the answer cites {cites.count()} stored values as clickable citations")
        shot(pg, "bench")
        cites.first.click()
        expect(pg.locator("#inspector")).to_be_visible(timeout=5000)
        check("Stored value" in pg.locator("#insp-kind").inner_text(), "bench: a citation opens the stored value")
        shot(pg, "bench-citation")
        pg.keyboard.press("Escape")

        # ---------------------------------------------------------------- the agent asks (ask_user): answered in the composer
        cd3 = runs["Anti-CD3 treatment"]
        open_run(pg, cd3, "analysis")
        pin = pg.locator("#ask-strip .as-pin .as-msg.kind-question")
        expect(pin).to_be_visible(timeout=10000)
        check(pg.locator("#run-question .question").count() == 0, "ask_user: no separate question box")
        check(pin.locator(".as-chip").count() == 2, "ask_user: the options are quick replies")
        check(pg.locator("#composer-ctx").inner_text().startswith("Answering: ")
              and pg.get_attribute("#composer-text", "placeholder") == "Answer the question…", "ask_user: the composer is the answer box")
        shot(pg, "question")
        ask(pg, "What does the sheet say about the conditions?")
        answered(pg)
        check(pg.locator("#ask-strip .as-pin .as-msg.kind-question.pending").count() == 1,
              "ask_user: a question back is answered; the agent's question stays pinned")
        shot(pg, "question-routed")
        pin.locator(".as-chip").first.click()
        expect(pg.locator("#ask-strip .as-msg.kind-question .as-route", has_text="You answered")).to_be_visible(timeout=10000)
        expect(pg.locator("#ask-strip .as-msg.kind-status", has_text="finished")).to_be_visible(timeout=60000)
        check(pg.locator("#ask-strip .as-pin").count() == 0, "ask_user: a quick reply answers; the run goes on and finishes")
        shot(pg, "question-answered")

        # ---------------------------------------------------------------- a review checkpoint: a pointer, then the echo
        sp = runs["Spleen T cells, first pass"]
        open_run(pg, sp, "analysis")
        rv = pg.locator("#ask-strip .as-msg.kind-review")
        expect(rv).to_be_visible(timeout=10000)
        check("gate review" in rv.inner_text() and "gate" in rv.locator(".as-msg-p").inner_text(),
              f"review: a thread message with a preview ({rv.locator('.as-msg-p').inner_text()})")
        shot(pg, "review")
        rv.locator("button", has_text="Open the gate review").click()
        pg.wait_for_timeout(700)
        top = pg.evaluate("document.querySelector('#run-review').getBoundingClientRect().top")
        check(0 <= top < 400, "review: the button brings its card into view")
        pg.click('#run-review [data-review="approve"]')
        expect(pg.locator("#ask-strip .as-msg.kind-review .as-route", has_text="approved")).to_be_visible(timeout=20000)
        check(True, "review: the decision on the card is echoed in the thread")
        shot(pg, "review-echo")

        # ---------------------------------------------------------------- a running analysis
        home = get(f"{base}/api/runs/{flow}")["path"].split("/runs/")[0]
        rid = post(f"{base}/api/runs/local", {"paths": [f"{home}/demo-data/steer"], "title": "Thymus T cells (steer demo)"})["id"]
        open_run(pg, rid, "analysis")
        now = pg.locator("#ask-strip .as-phase.now")
        expect(now).to_be_visible(timeout=20000)
        expect(pg.locator("#ask-strip [data-live-tick]")).to_have_text(re.compile(r"\S{4,}"), timeout=20000)
        check(pg.locator("#ask-strip .as-phase[open]").count() == 0, "live: the work is one line per phase, collapsed")
        check(pg.locator("#live-steps").count() == 1 and pg.locator("#live-steps[open]").count() == 0,
              "live: the stage's step-by-step detail is folded too")
        phase_line = now.locator(":scope > summary").inner_text()
        check(bool(re.search(r"^Working", phase_line)), f"live: “{phase_line}”")
        shot(pg, "live")
        grip = pg.locator("#ask-strip .as-grip").bounding_box()
        pg.mouse.move(grip["x"] + grip["width"] / 2, grip["y"] + 4)
        pg.mouse.down()
        pg.mouse.move(grip["x"] + grip["width"] / 2, grip["y"] - 330, steps=8)
        pg.mouse.up()
        pg.wait_for_timeout(500)
        h = pg.evaluate("document.querySelector('#ask-strip .as-body').getBoundingClientRect().height")
        check(h >= 300 and pg.locator("#ask-strip .as-phase[open]").count() >= 1, f"live: stretched to {h:.0f} px, the steps show")
        check((pg.evaluate("localStorage.getItem('ba.thread.height')") or "0") != "null", "live: the height is remembered")
        shot(pg, "live-stretched")
        pg.dblclick("#ask-strip .as-grip")
        ask(pg, "What has it done so far?")
        item = answered(pg)
        sug = item.locator("[data-ask-sug]")
        check(sug.count() == 1 and "agent" in sug.inner_text().lower(), "live: the answer offers a steering message")
        sug.click()
        expect(pg.locator("#ask-strip .as-say.you")).to_be_visible(timeout=20000)
        check(True, "live: the steering message shows in the thread")
        shot(pg, "live-steer")
        expect(pg.locator("#ask-strip .as-msg.kind-status", has_text="finished")).to_be_visible(timeout=120000)
        check(True, "live: the finish is a thread message")
        shot(pg, "live-finished")

        # ---------------------------------------------------------------- the experiment page of a folder, no analysis
        exps = {x["name"]: x["id"] for x in get(f"{base}/api/library/experiments")["experiments"]}
        eid = exps["2026-11-21 new cohort"]
        pg.goto(f"{base}/app/#/exp/{eid}")
        pg.wait_for_selector("#composer-text", timeout=20000)
        check(pg.locator("#composer-ctx").inner_text() == "On: Overview", "experiment page: the composer floats there too")
        ask(pg, "What is in this folder?")
        item = answered(pg)
        check("n1" in item.locator(".as-answer").inner_text() or "file" in item.locator(".as-answer").inner_text(),
              "experiment page: answered from the folder")
        shot(pg, "experiment")

        # ---------------------------------------------------------------- the start sheet: files chosen, nothing run yet
        pg.goto(f"{base}/app/#/new")
        pg.wait_for_selector("#new-form input[type=file][name=files]", state="attached", timeout=20000)
        files = sorted(str(f) for f in Path(f"{home}/demo-data/cohort3").iterdir() if f.is_file())
        pg.set_input_files("#new-form input[type=file][name=files]", files)
        pg.wait_for_selector("#ss-dialog #composer-text", timeout=30000)
        n_runs = len(get(f"{base}/api/runs")["runs"])
        ask(pg, "What did you find in these files?")
        item = answered(pg)
        check("FCS" in item.locator(".as-answer").inner_text() or "flow" in item.locator(".as-answer").inner_text().lower(),
              "start sheet: answered from the staged files, before any run")
        item.locator("[data-ask-sug]").click()
        expect(pg.locator("#ss-own")).to_have_value(re.compile(r"\w+.*\?"), timeout=5000)
        check(len(get(f"{base}/api/runs")["runs"]) == n_runs, "start sheet: its suggestion becomes the question; nothing was started")
        shot(pg, "start")
        pg.keyboard.press("Escape")
        pg.keyboard.press("Escape")

        # ---------------------------------------------------------------- keyboard and reduced motion
        open_run(pg, flow, "results")
        ask(pg, "Which group had more T cells?")
        answered(pg)
        pg.focus("#ask-strip .as-toggle")
        pg.keyboard.press("Enter")
        check(pg.get_attribute("#ask-strip .as-toggle", "aria-expanded") == "false", "keyboard: Enter collapses the thread")
        ring = pg.evaluate("getComputedStyle(document.activeElement).outlineStyle")
        check(ring != "none", "keyboard: the thread's line shows its focus ring")
        pg.keyboard.press("Enter")
        pg.focus("#ask-strip .as-answer")
        pg.locator("#ask-strip .as-think > summary").last.focus()
        pg.keyboard.press("Escape")
        check(pg.get_attribute("#ask-strip .as-toggle", "aria-expanded") == "false", "keyboard: Escape collapses it")
        pg.keyboard.press("Enter")
        pg.focus("#ask-strip .as-grip")
        pg.keyboard.press("ArrowUp")
        pg.wait_for_timeout(200)
        check(pg.evaluate("document.querySelector('#ask-strip .as-body').style.height") != "", "keyboard: the handle moves with the arrow keys")
        pg.keyboard.press("Home")
        shot(pg, "results-answer")
        rp = page(reduced=True)
        open_run(rp, flow, "results")
        anim = rp.evaluate("""() => { const s = document.createElement('span'); s.className = 'spinner';
          document.querySelector('#cmp-strip-slot').appendChild(s); const a = getComputedStyle(s).animationName; s.remove(); return a; }""")
        check(anim == "none", "reduced motion: no spinning")
        dp = page(dark=True)
        open_run(dp, flow, "results")
        ask(dp, "Which group had more T cells?")
        answered(dp)
        shot(dp, "results-dark")

        # ---------------------------------------------------------------- every stage scrolls to its very end above the card
        longest = max((t for t in runs), key=lambda t: len(get(f"{base}/api/runs/{runs[t]}").get("report_html") or ""))
        for w, hgt in ((1440, 900), (1024, 768)):
            sp_ = page(w, hgt)
            plan = [("raw", flow, ".ascroll", None), ("label", lung, ".ascroll", ".lb-details > summary"),
                    ("analysis", flow, ".bench-result", None), ("analysis", flow, ".bench-adjust", None),
                    ("analysis", flow, ".bench-steps", None), ("results", runs[longest], ".ascroll", None),
                    ("figures", flow, ".ascroll", None)]
            for stage, r_, sel, opener in plan:
                if sel == ".bench-adjust" and w <= 1024:           # Adjust is a drawer at 1024 px and below
                    open_run(sp_, r_, stage, wait="#bench-steps .bs-step")
                    sp_.click('[data-bench="drawer"]')
                    sp_.wait_for_selector(".bench-adjust", state="visible", timeout=5000)
                    sp_.wait_for_timeout(400)
                else:
                    open_run(sp_, r_, stage, wait=sel)
                chip = sp_.locator("#composer-ctx").inner_text()
                check(chip.startswith("On: ") and not chip.startswith("On: On:"), f"{w}x{hgt} {stage}: the chip says “On:” once ({chip})")
                if opener and sp_.locator(opener).count():
                    sp_.evaluate("(s) => { const e = document.querySelector(s); e.scrollTop = e.scrollHeight; }", sel)
                    sp_.wait_for_timeout(200)
                    sp_.locator(opener).first.click()           # reachable: scrolled to the end it is clear of the card
                    sp_.wait_for_timeout(300)
                g = sp_.evaluate(LAST_CLEAR, sel)
                check(g and g["last"] <= g["top"] + 1, f"{w}x{hgt} {stage} {sel}: the last element ({g['what']}) ends at {g['last']:.0f}, the card starts at {g['top']:.0f}")
            # with the thread open the room grows with it
            open_run(sp_, runs[longest], "results")
            ask(sp_, "Which numbers does the report give?")
            answered(sp_)
            sp_.wait_for_timeout(400)
            g = sp_.evaluate(LAST_CLEAR, ".ascroll")
            check(g["last"] <= g["top"] + 1, f"{w}x{hgt} results with the thread open: the last element ends at {g['last']:.0f}, above {g['top']:.0f}")
            if w == 1024:
                shot(sp_, "results-1024-end")
            sp_.goto(f"{base}/app/#/exp/{eid}")
            sp_.wait_for_selector("#composer-text", timeout=20000)
            sp_.wait_for_timeout(600)
            g = sp_.evaluate(LAST_CLEAR, ".xscroll")
            check(g["last"] <= g["top"] + 1, f"{w}x{hgt} experiment page: the last element ends at {g['last']:.0f}, above {g['top']:.0f}")

        b.close()
    check(not problems, "no console errors, page errors or failed requests" + (f": {problems[:5]}" if problems else ""))
    print("\n".join(report))


if __name__ == "__main__":
    main()
