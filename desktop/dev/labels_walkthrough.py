"""Walk through the Labels stage (design system 2) in Chromium against a freshly started demo server: the Labeling
checkpoint first (it waits a few minutes only), then the board (drag one and several chips, undo, the selection bar,
apply), groups (add, rename, remove), roles from a chip's menu, keyboard moves, Then by swimlanes, a correction in words
through the docked composer (previewed on the board and the table, accepted; one refused), the model's suggestions
(review, accept all), the plate map (paint the multiplex and ELISA plates, a column, a keyboard rectangle), dark mode and
a 1024 px window. Screenshots go to <out>/v2-labels-*.png. Fails on any console error.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-labels --port 8813 &
    cd /tmp && uv run --no-project --with playwright python <repo>/project/desktop/dev/labels_walkthrough.py \
        --url http://127.0.0.1:8813 --out <repo>/project/desktop/screenshots/redesign [--only words]

(--no-project from a folder without pyproject.toml, so uv does not reinstall the package into the shared venv.) The
walk changes the demo's labels, so run it once per fresh demo home.
"""
import argparse
import json
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument("--url", default="http://127.0.0.1:8813")
ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "screenshots" / "redesign"))
ap.add_argument("--only", default=None, help="run only the steps whose name contains this")
ARGS = ap.parse_args()
BASE = ARGS.url.rstrip("/")
SHOTS = Path(ARGS.out)
SHOTS.mkdir(parents=True, exist_ok=True)
ONLY = ARGS.only
ERRORS = []


def get(path):
    return json.load(urllib.request.urlopen(f"{BASE}{path}"))


RUNS = get("/api/runs")
RUNS = RUNS if isinstance(RUNS, list) else RUNS.get("runs", RUNS)


def rid(part):
    return next(r["id"] for r in RUNS if part.lower() in r["title"].lower())


def page(b, dark=False, width=1440, height=900):
    ctx = b.new_context(viewport={"width": width, "height": height}, color_scheme="dark" if dark else "light")
    pg = ctx.new_page()
    pg.on("console", lambda m: ERRORS.append(f"{m.type}: {m.text}") if m.type == "error" else None)
    pg.on("pageerror", lambda e: ERRORS.append(f"pageerror: {e}"))
    return pg


def open_labels(pg, part):
    pg.goto(f"{BASE}/app/#/run/{rid(part)}/label")
    pg.wait_for_selector("#lb-view .lbb, #lb-view .lbb-prompt, #lb-view table, #lb-view .lbp", timeout=15000)
    pg.wait_for_timeout(700)


def settle(pg, ms=500):
    pg.wait_for_load_state("networkidle")
    pg.wait_for_timeout(ms)


def shot(pg, name):
    pg.screenshot(path=str(SHOTS / f"v2-labels-{name}.png"))
    print("  shot", name)


def center(box, dy=None):
    return box["x"] + box["width"] / 2, box["y"] + (dy if dy is not None else box["height"] / 2)


def drag(pg, src, dst):
    pg.locator(src).first.evaluate("el => el.scrollIntoView({block: 'center'})")    # clear of the sticky dock
    a, b = pg.locator(src).first.bounding_box(), pg.locator(dst).first.bounding_box()
    x, y = center(a)
    pg.mouse.move(x, y)
    pg.mouse.down()
    pg.mouse.move(x + 8, y + 8, steps=3)
    tx, ty = center(b, min(b["height"] / 2, 50))
    pg.mouse.move(tx, ty, steps=14)
    pg.wait_for_timeout(120)
    pg.mouse.up()
    settle(pg)


def in_col(pg, s, v, t=None):
    sel = f'.lbb-cell[data-v="{v}"]' + (f'[data-t="{t}"]' if t is not None else "") + f' .lbb-chip[data-s="{s}"]'
    return pg.locator(sel).count() == 1


def check(cond, what):
    print(("  ok   " if cond else "  FAIL ") + what)
    if not cond:
        raise AssertionError(what)


def step(name):
    def deco(fn):
        def run(b):
            if ONLY and ONLY not in name:
                return
            print(f"* {name}")
            fn(b)
        run.__name__ = name
        return run
    return deco


@step("board: drag one and several chips, then apply")
def s_drag(b):
    pg = page(b)
    open_labels(pg, "lymph node")
    shot(pg, "board-light")
    drag(pg, '.lbb-chip[data-s="m1"]', '.lbb-cell[data-v="KO"]')
    check(in_col(pg, "m1", "KO"), "m1 dragged to KO")
    check(pg.locator("#lb-foot:not([hidden])").count() == 1 and "1 change" in pg.inner_text("#lb-foot"), "the footer shows 1 change waiting")
    pg.click('.lbb-chip[data-s="m2"]')
    pg.click('.lbb-chip[data-s="m3"]', modifiers=["Meta"])
    check(pg.locator(".lbb-chip.sel").count() == 2, "Cmd-click selects two chips")
    check("2 selected" in pg.inner_text("#lbb-selbar"), "the selection bar says 2 selected")
    check("m2" in pg.inner_text("#composer-ctx") and "m3" in pg.inner_text("#composer-ctx"), "the composer's context chip names the selection")
    drag(pg, '.lbb-chip[data-s="m3"]', '.lbb-cell[data-v="KO"]')
    check(in_col(pg, "m2", "KO") and in_col(pg, "m3", "KO"), "m2 and m3 dragged together to KO")
    check(pg.evaluate("getSelection().toString()") == "", "dragging selects no text")
    shot(pg, "drag-several")
    # Undo the last move, then redo it with the selection bar (the menu alternative to dragging)
    pg.click('[data-lb="undo"]'); settle(pg)
    check(in_col(pg, "m2", "WT") and in_col(pg, "m1", "KO"), "Undo puts m2 and m3 back, keeps m1")
    pg.click('.lbb-chip[data-s="m2"]')
    pg.click('.lbb-chip[data-s="m3"]', modifiers=["Shift"])
    pg.select_option('[data-lbb-sel="move"]', "KO"); settle(pg)
    check(in_col(pg, "m2", "KO") and in_col(pg, "m3", "KO"), "Shift-click range and Move to via the selection bar")
    # the table agrees with the board before anything is saved
    pg.click('[data-lb-view="table"]'); settle(pg, 300)
    check(pg.locator('.lb-cell.pending[data-s="m1"][data-f="genotype"]').count() == 1, "the table shows m1's pending change")
    shot(pg, "table-pending")
    pg.click('[data-lb-view="board"]'); settle(pg, 300)
    pg.click('[data-lb="apply"]'); settle(pg, 900)
    labels = get(f"/api/runs/{rid('lymph node')}/sheet")["labels"]
    check(all(labels[s]["group"] == "KO" for s in ("m1", "m2", "m3")), "Apply saved m1-m3 as KO in a new version")
    pg.close()


@step("board: add, rename and remove a group; roles; keyboard")
def s_columns(b):
    pg = page(b)
    open_labels(pg, "lymph node")
    pg.click('[data-lbb="add-group"]')
    pg.fill('[data-lbb-add] input', "HET"); pg.press('[data-lbb-add] input', "Enter"); settle(pg)
    check(pg.locator('.lbb-head[data-v="HET"]').count() == 1, "a new empty group HET has its column")
    drag(pg, '.lbb-chip[data-s="m4"]', '.lbb-cell[data-v="HET"]')
    check(in_col(pg, "m4", "HET"), "m4 dragged into HET")
    pg.click('[data-lbb-col="HET"]')
    pg.click("[data-lbb-renamecol]")
    pg.fill('[data-lbb-rename="HET"] input', "Het"); pg.press('[data-lbb-rename="HET"] input', "Enter"); settle(pg)
    check(in_col(pg, "m4", "Het") and pg.locator('.lbb-head[data-v="HET"]').count() == 0, "renaming the column renames m4's value")
    shot(pg, "columns")
    # roles from the chip menu
    pg.hover('.lbb-chip[data-s="m8"]')
    pg.click('[data-lbb-menu="m8"]')
    shot(pg, "chip-menu")
    pg.click('#lb-pop [data-lbb-role="unstained"]'); settle(pg)
    check("Unstained" in pg.inner_text('.lbb-chip[data-s="m8"]'), "m8 shows its role, Unstained")
    # keyboard: focus m5, move down, select, press the Het group's number, open the menu, Escape
    pg.locator('.lbb-chip[data-s="m5"]').focus()
    pg.keyboard.press("ArrowDown")
    focused = pg.evaluate("document.activeElement.dataset.s")
    check(focused == "m6", f"ArrowDown moves focus to the next chip ({focused})")
    pg.keyboard.press("Space")
    check(pg.locator('.lbb-chip.sel[data-s="m6"]').count() == 1, "Space selects the focused chip")
    order = [h.get_attribute("data-v") for h in pg.locator(".lbb-head").all()]
    n = order.index("Het") + 1
    pg.keyboard.press(str(n)); settle(pg)
    check(in_col(pg, "m6", "Het"), f"pressing {n} moves m6 to Het")
    check(pg.evaluate("document.activeElement.dataset.s") == "m6", "focus follows the moved chip")
    shot(pg, "keyboard")
    pg.keyboard.press("Alt+ArrowLeft"); settle(pg)
    left = order[order.index("Het") - 1]
    check(in_col(pg, "m6", left), f"Alt+Left moves m6 to the group on the left ({left})")
    pg.keyboard.press("Enter")
    check(pg.locator("#lb-pop").count() == 1, "Enter opens the chip's menu")
    pg.keyboard.press("Escape")
    check(pg.locator("#lb-pop").count() == 0 and pg.evaluate("document.activeElement.dataset.s") == "m6", "Escape closes it and returns focus")
    pg.keyboard.press("0"); settle(pg)
    check(in_col(pg, "m6", ""), "0 moves m6 to Not assigned")
    # remove the Het group: m4 goes to Not assigned
    pg.click('[data-lbb-col="Het"]')
    pg.click("[data-lbb-removecol]"); settle(pg)
    check(in_col(pg, "m4", "") and pg.locator('.lbb-head[data-v="Het"]').count() == 0, "removing Het sends m4 to Not assigned")
    pg.click('[data-lb="apply"]'); settle(pg, 900)
    sh = get(f"/api/runs/{rid('lymph node')}/sheet")
    check(sh["labels"]["m4"]["group"] == "" and sh["labels"]["m8"]["control"] == "unstained", "applied: m4 not assigned, m8 unstained")
    pg.close()


@step("then by: swimlanes on FKHR (compound, then dose)")
def s_thenby(b):
    pg = page(b, height=1400)       # the lanes fit without autoscroll moving the target under the pointer
    open_labels(pg, "FKHR")
    pg.select_option("#lb-thenby", "dose"); settle(pg)
    check(pg.locator(".lbb-grid.lanes").count() == 1 and pg.locator(".lbb-lane").count() >= 2, "Then by dose shows swimlanes")
    lanes = [x.inner_text().split("\n")[0] for x in pg.locator(".lbb-lane:not(.add)").all()]
    cells = pg.locator(".lbb-cell[data-t] .lbb-chip[data-s]")
    s = cells.first.get_attribute("data-s")
    cell = pg.locator(f'.lbb-chip[data-s="{s}"]').locator("xpath=..")
    v0, t0 = cell.get_attribute("data-v"), cell.get_attribute("data-t")
    lane_vals = list(dict.fromkeys(c.get_attribute("data-t") for c in pg.locator(".lbb-cell[data-t]").all()))
    i0 = lane_vals.index(t0)
    target_t = lane_vals[i0 + 1] if i0 + 1 < len(lane_vals) and lane_vals[i0 + 1] else lane_vals[i0 - 1]   # the next lane
    target_v = next(c.get_attribute("data-v") for c in pg.locator(".lbb-head").all() if c.get_attribute("data-v") not in (v0, ""))
    pg.locator(f'.lbb-chip[data-s="{s}"]').scroll_into_view_if_needed()
    drag(pg, f'.lbb-chip[data-s="{s}"]', f'.lbb-cell[data-v="{target_v}"][data-t="{target_t}"]')
    check(in_col(pg, s, target_v, target_t), f"{s} dropped in {target_v}, {target_t}: both fields change (lanes {lanes})")
    shot(pg, "thenby")
    pg.click('[data-lb="discard"]'); settle(pg)
    pg.close()


@step("words through the composer: preview on the board and the table, then accept")
def s_words(b):
    pg = page(b)
    open_labels(pg, "cohort 1")
    check(pg.locator(".lb-assist, #lb-ask").count() == 0, "no separate assistant box")
    check("Correct the labels in words" in pg.get_attribute("#composer-text", "placeholder"), "the composer's placeholder is the labels one")
    pg.fill("#composer-text", "m3 and m4 are WT")
    pg.press("#composer-text", "Enter"); settle(pg, 700)
    check(pg.locator(".lb-banner.active [data-lb='accept-proposal']").count() == 1, "the proposal shows Accept and Discard in the board's header")
    check(pg.locator(".lbb-chip.proposed").count() == 2 and pg.locator('.lbb-cell[data-v="WT"] .lbb-chip.ghost').count() == 2, "chips highlighted, ghosts in WT")
    check(get(f"/api/runs/{rid('cohort 1')}/sheet")["labels"]["m3"]["group"] == "KO", "nothing changed yet")
    shot(pg, "words-preview")
    pg.click('[data-lb-view="table"]'); settle(pg, 300)
    check(pg.locator(".lb-cell.proposed").count() == 2, "the table highlights the two cells")
    shot(pg, "words-table")
    pg.click('[data-lb-view="board"]'); settle(pg, 300)
    pg.click("[data-lb='accept-proposal']"); settle(pg, 900)
    sh = get(f"/api/runs/{rid('cohort 1')}/sheet")
    check(sh["labels"]["m3"]["group"] == "WT" and sh["labels"]["m4"]["group"] == "WT", "accepted: m3 and m4 are WT in a new version")
    check(sh["edits"][0]["words"] == "m3 and m4 are WT", "the edit log keeps the words")
    # a correction that cannot be read is refused, and nothing changes
    pg.fill("#composer-text", "m9 is KO"); pg.press("#composer-text", "Enter"); settle(pg, 600)
    check(pg.locator(".lb-banner.refused").count() == 1 and "m9" in pg.inner_text(".lb-banner.refused"), "an unknown sample is refused, with the reason")
    shot(pg, "words-refused")
    pg.close()


@step("model suggestions: review, then accept all")
def s_suggestions(b):
    pg = page(b)
    open_labels(pg, "cohort 2")
    txt = pg.inner_text("#lb-toolbar")
    check("3 suggestions from the model" in txt, "the toolbar says 3 suggestions from the model")
    check(pg.locator(".lbb-chip.sugg").count() == 3, "suggested chips have a dashed outline")
    pg.click('[data-lb="review"]'); settle(pg, 300)
    check(pg.locator("[data-lbb-accept]").count() == 3, "Review offers a check on each suggested chip")
    shot(pg, "review")
    pg.click('[data-lbb-accept="m5"]'); settle(pg)
    check(pg.locator('.lbb-chip.sugg[data-s="m5"]').count() == 0, "accepting m5 alone ends its suggestion (pending)")
    pg.click('[data-lb="review"]'); settle(pg, 300)
    pg.click('[data-lb="accept-all"]'); settle(pg, 900)
    sh = get(f"/api/runs/{rid('cohort 2')}/sheet")
    check(sh["sheet"]["suggested"] == {}, "Accept all: no suggestions left")
    check("suggestions from the model" not in pg.inner_text("#lb-toolbar"), "the toolbar no longer shows suggestions")
    pg.close()


@step("plate map: paint the ELISA and the multiplex plates")
def s_plate(b):
    pg = page(b)
    open_labels(pg, "Cytokine multiplex")
    pg.click('[data-lb-view="plate"]'); settle(pg, 400)
    check(pg.locator(".lbp-well.grouped").count() >= 40, "the multiplex plate shows the groups")
    wells = pg.locator(".lbp-well[data-s]")
    first = wells.first.get_attribute("data-w")
    pg.click('[data-lbp-value="LPS"]')
    a = pg.locator(f'.lbp-well[data-w="{first}"]').bounding_box()
    s0 = pg.locator(f'.lbp-well[data-w="{first}"]').get_attribute("data-s")
    row, col = first[0], int(first[1:])
    b2 = pg.locator(f'.lbp-well[data-w="{chr(ord(row) + 1)}{col + 1}"]').bounding_box()
    pg.mouse.move(*center(a)); pg.mouse.down(); pg.mouse.move(*center(b2), steps=8)
    pg.wait_for_timeout(100)
    check(pg.locator(".lbp-well.brush").count() == 4, "dragging across wells previews a 2 x 2 rectangle")
    pg.mouse.up(); settle(pg)
    check(pg.locator(f'.lbp-well.pending[data-s="{s0}"]').count() >= 1, f"painted: {s0}'s wells change (all of them)")
    shot(pg, "plate-multiplex")
    pg.click('[data-lb-view="board"]'); settle(pg, 300)
    check(in_col(pg, s0, "LPS"), f"the board agrees: {s0} is in LPS")
    pg.click('[data-lb="discard"]'); settle(pg)
    # ELISA: no fields yet; add one from the toolbar, add two groups on the plate, paint a column
    open_labels(pg, "IL-6 serum ELISA")
    pg.click('[data-lb-view="plate"]'); settle(pg, 300)
    pg.click('#lb-toolbar [data-lb="add-field"]')
    pg.fill('#lb-pop input[type=text]', "treatment"); pg.press('#lb-pop input[type=text]', "Enter"); settle(pg)
    for g in ("vehicle", "LPS"):
        pg.fill("[data-lbp-add] input", g); pg.press("[data-lbp-add] input", "Enter"); settle(pg)
    check(pg.locator('[data-lbp-value="vehicle"]').count() == 1 and pg.locator('[data-lbp-value="LPS"][aria-checked="true"]').count() == 1, "two groups on the palette, the new one picked")
    pg.click('[data-lbp-col="5"]'); settle(pg)
    pg.click('[data-lbp-value="vehicle"]')
    pg.click('[data-lbp-col="3"]'); settle(pg)
    painted = pg.locator(".lbp-well.grouped").count()
    check(painted >= 8, f"painting columns 3 and 5 labels their samples ({painted} wells)")
    # keyboard paint: focus a well, extend with Shift+Right, Space
    pg.click('[data-lbp-value="LPS"]')
    w = pg.locator('.lbp-well[data-w="E7"]')
    w.focus(); pg.keyboard.press("Shift+ArrowRight"); pg.keyboard.press("Space"); settle(pg)
    shot(pg, "plate-elisa")
    pg.click('[data-lb="apply"]'); settle(pg, 900)
    sh = get(f"/api/runs/{rid('IL-6 serum ELISA')}/sheet")
    check("treatment" in sh["sheet"]["fields"] and sum(1 for s in sh["labels"].values() if s["group"]) >= 4, "applied: the ELISA samples have their treatment")
    pg.close()


@step("checkpoint: edits stay local, Confirm sends them")
def s_checkpoint(b):
    pg = page(b)
    open_labels(pg, "Lung T cells")
    check("Checkpoint" in pg.inner_text("#lb-head"), "the checkpoint callout")
    check(pg.locator('#lb-foot [data-lb="confirm"]').count() == 1, "Confirm labels in the footer")
    drag(pg, '.lbb-chip[data-s="k1"]', '.lbb-cell[data-v="WT"]')
    check(in_col(pg, "k1", "WT"), "k1 dragged to WT")
    pg.fill("#composer-text", "k1 is KO"); pg.press("#composer-text", "Enter"); settle(pg, 600)
    check(pg.locator(".lbb-chip.proposed[data-s='k1']").count() == 1, "words work at the checkpoint (the composer is not disabled)")
    pg.click("[data-lb='accept-proposal']"); settle(pg)
    check(in_col(pg, "k1", "KO"), "accepted locally: k1 back in KO")
    drag(pg, '.lbb-chip[data-s="w3"]', '.lbb-cell[data-v="KO"]')
    check(in_col(pg, "w3", "KO") and "1 change" in pg.inner_text("#lb-foot"), "w3 dragged to KO: 1 change to send")
    check(pg.evaluate("getSelection().toString()") == "", "dragging selects no text")
    pg.locator("#lb-view").evaluate("el => el.scrollIntoView({block: 'start'})")
    shot(pg, "checkpoint")
    pg.click('#lb-foot [data-lb="confirm"]'); settle(pg, 1500)
    d = get(f"/api/runs/{rid('Lung T cells')}")
    check((d.get("review") or {}).get("kind") != "labels_sheet", f"confirmed: the run moved on ({(d.get('review') or {}).get('kind')})")
    sent = get(f"/api/runs/{rid('Lung T cells')}/sheet")["labels"]
    check(sent["w3"]["group"] == "KO" and sent["k1"]["group"] == "KO", "the agent got the edited labels (w3 is KO)")
    pg.close()


@step("themes and widths: dark mode, 1024 px")
def s_themes(b):
    pg = page(b, dark=True)
    open_labels(pg, "lymph node")
    pg.click('.lbb-chip[data-s="m5"]')
    shot(pg, "board-dark")
    pg.click('[data-lb-view="table"]'); settle(pg, 300)
    shot(pg, "table-dark")
    open_labels(pg, "Cytokine multiplex")
    pg.click('[data-lb-view="plate"]'); settle(pg, 300)
    shot(pg, "plate-dark")
    pg.close()
    pg = page(b, width=1024, height=760)
    open_labels(pg, "FKHR")
    pg.select_option("#lb-thenby", "dose"); settle(pg)
    sw = pg.evaluate("document.documentElement.scrollWidth")
    check(sw <= 1024, f"no horizontal page scroll at 1024 px ({sw})")
    shot(pg, "1024")
    pg.click('[data-lb-view="table"]'); settle(pg, 300)
    shot(pg, "table-1024")
    pg.close()
    pg = page(b, width=390, height=844)
    open_labels(pg, "cohort 2")
    sw = pg.evaluate("document.documentElement.scrollWidth")
    check(sw <= 390, f"no horizontal page scroll on a phone either ({sw}); the board scrolls inside itself")
    pg.close()


STEPS = [s_checkpoint, s_drag, s_columns, s_thenby, s_words, s_suggestions, s_plate, s_themes]   # the checkpoint waits a few minutes only

with sync_playwright() as p:
    b = p.chromium.launch()
    failed = []
    for s in STEPS:
        try:
            s(b)
        except Exception as e:  # noqa: BLE001
            failed.append((s.__name__, e))
            print("  ERROR", type(e).__name__, str(e)[:400])
    b.close()
print("console errors:", ERRORS or "none")
print("failed steps:", [f[0] for f in failed] or "none")
sys.exit(1 if failed or ERRORS else 0)
