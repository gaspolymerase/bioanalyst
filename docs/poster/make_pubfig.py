"""The poster's publication-figure example, made the way the app makes one (no model, no numbers typed in).

    .venv/bin/python docs/poster/make_pubfig.py [HOME]       # HOME: a scratch folder (default: a temporary one)

Runs three of the app's scripted demo analyses on synthetic data through the real tools (an 8-mouse flow
cytometry study from desktop/dev/demo_flowboard.py, a viability dose-response plate and a survival / tumour growth
study from desktop/dev/demo_assays.py and demo_survival.py), draws their figure panels with benchanalyst.figures in
one palette (Paul Tol's "bright"), shows the flow result as a box plot with points, and composes four panels from the
three analyses into one double-column (174 mm) figure: docs/poster/pubfig.png.
"""

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "desktop/dev"), str(ROOT / "tests"), str(ROOT)]

import demo_assays  # noqa: E402
import demo_flowboard  # noqa: E402
import demo_survival  # noqa: E402
from benchanalyst import figedits, figures  # noqa: E402
from benchanalyst.synth_platereader import make_task  # noqa: E402

PALETTE, WIDTH_MM, COLS = "tol_bright", 174, 2


def main():
    home = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="ba-pubfig-"))
    data = home / "data"
    flow_dir = data / "flow"
    flow_dir.mkdir(parents=True, exist_ok=True)
    demo_flowboard.make_data(flow_dir)
    flow, _ = demo_assays._finished(home, flow_dir, demo_flowboard.TITLE, demo_flowboard.steps())
    plates = data / "viability-plates"
    make_task(plates, seed=1, parts=("viability",))
    plate, _ = demo_assays._finished(home, plates, "Viability IC50s", demo_assays.plate_steps())
    demo_survival.scripts(data)
    surv, _ = demo_assays._finished(home, data / "mc38-efficacy", demo_survival.TITLE_FINISHED,
                                    demo_survival._steps(demo_survival._REMOVED[demo_survival.FINISHED_KEY]))
    flow, plate, surv = (home / "runs" / r for r in (flow, plate, surv))

    for rd in (flow, plate, surv):
        ed = figedits.load(rd)
        ed["palette"] = PALETTE
        if rd == flow:
            ed["show_as"] = {"flow_pct_t_of_live": "box"}
        figedits.save(rd, ed, "poster figure")
    items = []
    for rd, pid in ((flow, "flow_pct_t_of_live"), (plate, "plate_drt_viability"),
                    (surv, "survival_km_survival"), (surv, "tumour_growth")):
        cells = rd / "final_figures" / ".poster_cells"
        meta = figures.draw_for_composite(rd, cells, WIDTH_MM, COLS)
        p = {x["id"]: x for x in meta["panels"]}[pid]
        items.append({"dir": rd, "files_dir": cells, "id": pid, "title": p["title"], "legend": p["legend"]})
    out = figures.compose(items, home / "figure", "pubfig", COLS, WIDTH_MM, 8)
    shutil.copy(home / "figure" / "pubfig.png", Path(__file__).resolve().parent / "pubfig.png")
    print(out["width_mm"], "x", out["height_mm"], "mm;", out["note"])


if __name__ == "__main__":
    main()
