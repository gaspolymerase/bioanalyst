"""Drive the interface in Chromium against a running demo server and screenshot each view.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8790 &
    uv run --with playwright python desktop/dev/screenshots.py --url http://127.0.0.1:8790 --out desktop/screenshots

(`uv run --with playwright playwright install chromium` once.) Fails if the page logs an error,
breaks its Content-Security-Policy, or a view does not show what it should.
"""

import argparse
import json
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def runs(url):
    with urllib.request.urlopen(f"{url}/api/runs") as r:
        return {x["title"]: x["id"] for x in json.load(r)["runs"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8790")
    ap.add_argument("--out", default="desktop/screenshots")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    ids = runs(args.url)
    c1, c2, el, wait = (ids["Ifng KO cohort 1"], ids["Ifng KO cohort 2"], ids["IL-6 serum ELISA, plate 3"],
                        ids["Anti-CD3 treatment"])
    errors = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        for scheme in ("dark", "light"):   # dark first: the light pass answers the question
            ctx = b.new_context(viewport={"width": 1320, "height": 860}, color_scheme=scheme, device_scale_factor=2)
            pg = ctx.new_page()
            pg.on("console", lambda m: m.type == "error" and errors.append(m.text))
            pg.on("pageerror", lambda e: errors.append(str(e)))
            app = f"{args.url}/app/"

            def shot(name):
                pg.wait_for_timeout(250)
                pg.screenshot(path=str(out / f"{name}-{scheme}.png"))

            # report with a citation opened in the inspector
            pg.goto(f"{app}#/run/{c1}/report")
            cite = pg.locator(".report .cite").first
            expect(cite).to_be_visible()
            cite.click()
            expect(pg.locator("#inspector .insp-value")).to_be_visible()
            expect(pg.locator("#inspector")).to_contain_text("Provenance")
            shot("01-report-citation")
            if scheme == "dark":
                pg.goto(f"{app}#/run/{c1}/findings")
                expect(pg.locator(".finding").first).to_be_visible()
                shot("02-findings")
                pg.goto(f"{app}#/run/{wait}")
                expect(pg.locator(".question")).to_be_visible()
                shot("05-question")
                continue
            pg.goto(f"{app}#/run/{c1}/findings")
            expect(pg.locator(".refused")).to_contain_text("m1")
            shot("02-findings")
            pg.goto(f"{app}#/run/{c1}/steps")
            expect(pg.locator(".steps li").first).to_be_visible()
            shot("03-steps")
            pg.goto(f"{app}#/run/{c1}/figures")
            expect(pg.locator(".fig img").first).to_be_visible()
            pg.wait_for_function("[...document.querySelectorAll('.fig img')].every(i => i.complete && i.naturalWidth > 0)")
            shot("04-figures")
            pg.goto(f"{app}#/run/{el}/report")
            expect(pg.locator(".report .cite").first).to_be_visible()
            pg.locator(".report .cite").nth(1).click()
            expect(pg.locator("#inspector .insp-value")).to_be_visible()
            shot("06-elisa-report")
            pg.goto(f"{app}#/run/{el}/files")
            expect(pg.locator(".files")).to_contain_text("reproduce.py")
            shot("07-files")
            # the agent's question, answered inline
            pg.goto(f"{app}#/run/{wait}")
            expect(pg.locator(".question")).to_be_visible()
            shot("05-question")
            pg.locator(".question [data-answer]").first.click()
            expect(pg.locator(".question")).to_have_count(0, timeout=10000)
            expect(pg.locator("#run-meta")).to_contain_text("Finished", timeout=60000)
            # per-run chat and lab chat with knowledge-base citations
            pg.goto(f"{app}#/run/{c2}/chat")
            pg.fill("#chat-form textarea", "What were the T-cell percentages?")
            pg.keyboard.press("Enter")
            expect(pg.locator(".msg-a .cite").first).to_be_visible(timeout=30000)
            shot("08-run-chat")
            pg.goto(f"{app}#/chat")
            pg.locator("[data-suggest]").first.click()
            expect(pg.locator(".msg-a .cite").first).to_be_visible(timeout=30000)
            pg.locator(".msg-a .cite").first.click()
            expect(pg.locator("#inspector")).to_contain_text("Knowledge-base result")
            shot("09-lab-chat")
            pg.goto(f"{app}#/conflicts")
            expect(pg.locator("#conf-body table, #conf-body .conflict").first).to_be_visible()
            shot("10-conflicts")
            pg.goto(f"{app}#/new")
            pg.click("[data-act=sheet-template]")
            pg.click("[data-act=check-new]")
            expect(pg.locator("#new-endpoint")).to_contain_text("Answers", timeout=15000)
            shot("11-new-analysis")
            pg.goto(f"{app}#/settings")
            pg.fill("#s-url", "http://127.0.0.1:30000/v1")
            pg.click("[data-act=check-settings]")
            expect(pg.locator("#settings-endpoint")).to_contain_text("Refused", timeout=15000)
            shot("12-settings-refused")
            pg.reload()
            pg.click("[data-act=check-settings]")
            expect(pg.locator("#settings-endpoint")).to_contain_text("Answers", timeout=15000)
            shot("12-settings")
            ctx.close()
        b.close()
    if errors:
        raise SystemExit("page errors:\n" + "\n".join(errors))
    print("ok:", sorted(p.name for p in out.glob("*.png")))


if __name__ == "__main__":
    main()
