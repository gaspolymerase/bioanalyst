"""A BenchAnalyst server with a scripted stand-in for the model, for working on the interface.

    .venv/bin/python desktop/dev/demo_server.py --home /tmp/ba-demo --port 8790
    open http://127.0.0.1:8790/app/

It writes synthetic data (flow cytometry with a planted duplicate file, an ELISA plate with a
bad replicate, a Seahorse XF Mito Stress Test that only a custom step can analyse), runs scripted
analyses through the real tools, verifier and citation checker, and leaves runs waiting for the
scientist (an answer, the Labeling checkpoint, the custom step's review card). The lab chat answers from the
knowledge base with a scripted client too. No model server is needed, and no number is made up:
every value comes from the tools, as in a real run. The scripts follow tests/test_agent.py.
"""

import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import demo_ask  # noqa: E402 - the composer's calls and streamed replies
import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from benchanalyst.agent import AgentConfig  # noqa: E402
from benchanalyst.synth_elisa import make_plate  # noqa: E402
from benchanalyst.web import create_app  # noqa: E402
from conftest import synth_sample, write_fcs  # noqa: E402

PANEL = {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}

FLOW_SHEET = """# {title}

Blood from {n} mice, one FCS file each ({samples}). Panel: FL1-H CD3 FITC (T cells),
FL2-H CD19 PE (B cells), FL3-H PI (dead cells).

Conditions: {conds}.

Report the percentage of live cells that are T cells for each sample in `summary.csv`
with columns `subject,pct_t_of_live`.
"""

ELISA_SHEET = """# IL-6 in serum, plate 3

One 96-well plate: 8-point standard curve in duplicate (top 1000 pg/mL, 2-fold), 24 serum
samples in duplicate at a 1:2 dilution. Files: plate.csv (OD450), layout.csv (plate map),
standards.csv.

Report each sample's concentration in `concentrations.csv`.
"""


def flow_steps(samples, report, extra=(), ask=None, conditions=None, review=False):
    steps = [[("read_file", {"name": "experiment.md"})],
             "I will load the files and declare the panel from the sheet, then gate dead cells on PI.",
             [("flow_load", {}), ("flow_declare_panel", {"panel": PANEL})]]
    if ask:
        steps.append([("ask_user", {"question": ask[0], "options": ask[1]})])
    if conditions:
        steps.append([("record_conditions", {"conditions": conditions})])
    steps += [
        [("flow_channel_summary", {"channel": "PI"})],
        [("flow_gate", {"name": "dead", "parent": "root", "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]})],
        [("flow_combine", {"name": "live", "include": ["root"], "exclude": ["dead"]})],
        [("flow_channel_summary", {"channel": "CD3", "parent": "live"})],
        [("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": "auto"}]}),
         ("flow_gate", {"name": "B", "parent": "live", "rules": [{"channel": "CD3", "op": "<", "threshold": "auto"}]})],
        *([[("review_gates", {"note": "The CD3 valley is shallow in s2; please check the T-cell cut."})]] if review else []),
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})],
        *extra,
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})],
        [("verify", {})],
        "The verifier's findings are handled; writing the report.",
        [("finish", {"report": report})],
    ]
    return steps


def elisa_steps():
    def ack_all(messages):
        res = json.loads(messages[-1]["content"])
        return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat; the replicate CV is shown per sample"})
                for f in res.get("open_findings", [])] or [("list_artifacts", {"prefix": "elisa/plate/fit"})]
    return [
        [("read_file", {"name": "experiment.md"})],
        [("elisa_analyze", {"plate_file": "plate.csv", "layout_file": "layout.csv", "standards_file": "standards.csv",
                            "dilution": 2, "name": "plate"})],
        [("write_elisa_csv", {"filename": "concentrations.csv", "plate": "plate"})],
        [("verify", {})],
        ack_all,
        [("finish", {"report": (
            "## Curve fit\n\nA four-parameter logistic fit to the standards had R^2 [[elisa/plate/fit/r2]]. "
            "The quantifiable range, from standard recovery and the precision profile, is "
            "[[elisa/plate/lloq]] to [[elisa/plate/uloq]] (in the well).\n\n## Samples\n\n"
            "S02 read [[elisa/plate/S02/conc]] and S05 [[elisa/plate/S05/conc]]; S01 is [[elisa/plate/S01/status]]. "
            "Samples outside the range are reported as `<LLOQ` or `>ULOQ` "
            "rather than extrapolated. All concentrations are in `concentrations.csv`.\n")})],
    ]


FLOW_REPORT_A = (
    "## Gating\n\nDead cells were removed with a PI threshold placed where the density falls off to the "
    "right of the main peak; T cells were gated on CD3 within live cells, at the valley between the "
    "CD3-negative and CD3-positive peaks.\n\n## Results\n\n"
    "| Sample | T cells (% of live) |\n| --- | --- |\n"
    "| m3 | [[flow/metric/pct_t_of_live/m3]] |\n| m4 | [[flow/metric/pct_t_of_live/m4]] |\n\n"
    "m1 and m2 are the same file (identical events), so neither is reported: there is no way to "
    "tell which mouse the data belongs to.\n\n## What this supports\n\nTwo usable samples cannot "
    "support a comparison between groups; the values above describe those two mice only.\n")

FLOW_REPORT_B = (
    "## Gating\n\nSame strategy as the first cohort: PI-negative live cells, then CD3 within live.\n\n"
    "## Results\n\nT cells were [[flow/metric/pct_t_of_live/m3]] of live cells in m3, "
    "[[flow/metric/pct_t_of_live/m5]] in m5 and [[flow/metric/pct_t_of_live/m6]] in m6.\n")


def comp_steps():
    from benchanalyst.synth_flow_comp import LYMPH_POLYGON
    return [
        [("flow_load", {}), ("flow_declare_panel", {"panel": {"FITC-A": "CD4 FITC", "PE-A": "CD8 PE"}})],
        "The files carry a spillover matrix; I will compensate before gating, then separate lymphocytes in 2-D.",
        [("flow_compensate", {"matrix": "file"})],
        [("flow_set_transform", {"channel": "FITC-A", "kind": "asinh", "cofactor": 150}),
         ("flow_set_transform", {"channel": "PE-A", "kind": "asinh", "cofactor": 150})],
        [("flow_scatter_summary", {"x": "FSC-A", "y": "SSC-A"})],
        [("flow_gate_2d", {"name": "lymph", "parent": "root", "x": "FSC-A", "y": "SSC-A", "polygon": LYMPH_POLYGON})],
        [("flow_gate", {"name": "CD4", "parent": "lymph", "rules": [{"channel": "CD4", "op": ">", "threshold": 2.8}]})],
        [("flow_metric", {"name": "pct_cd4_of_lymph", "numerator": "CD4", "denominator": "lymph"})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_cd4_of_lymph": "pct_cd4_of_lymph"}})],
        [("verify", {})],
        lambda m: [("acknowledge", {"key": f["key"], "handling": "noted"})
                   for f in json.loads(m[-1]["content"]).get("open_findings", [])] or [("flow_tree", {})],
        [("finish", {"report": "CD4+ cells were [[flow/metric/pct_cd4_of_lymph/c1]], [[flow/metric/pct_cd4_of_lymph/c2]] "
                               "and [[flow/metric/pct_cd4_of_lymph/c3]] of lymphocytes (compensated with the files' "
                               "spillover matrices; lymphocytes gated on FSC-A vs SSC-A)."})],
    ]


CHECKPOINT_SHEET = """# Lung T cells, Ifng KO vs WT (checkpoint demo)

Lungs from 6 mice, one FCS file each: w1, w2, w3 wild type; k1, k2, k3 Ifng knockout. Panel: FL1-H CD3 FITC (T cells),
FL2-H CD19 PE (B cells), FL3-H PI (dead cells). Biological replicates: one mouse each.

Report the percentage of live cells that are T cells for each sample in `summary.csv`
with columns `subject,pct_t_of_live`.
"""


def checkpoint_steps():
    """An interactive analysis with the two checkpoints (tools_checkpoints.py): labels, then the plan, then compute."""
    labels = {s: {"group": "WT" if s.startswith("w") else "KO", "replicate": "biological", "control": "none",
                  "units": "% of live"} for s in ("w1", "w2", "w3", "k1", "k2", "k3")}
    plan = [{"tool": "flow_gate", "args": {"name": "dead", "parent": "root",
                                           "rules": [{"channel": "PI", "op": ">", "threshold": 450}]},
             "title": "Dead cells", "param": "PI > 450"},
            {"tool": "flow_combine", "args": {"name": "live", "include": ["root"], "exclude": ["dead"]},
             "title": "Live cells", "param": "all − dead"},
            {"tool": "flow_gate", "args": {"name": "T", "parent": "live",
                                           "rules": [{"channel": "CD3", "op": ">", "threshold": 420}]},
             "title": "T cells", "param": "CD3 > 420"},
            {"tool": "flow_metric", "args": {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"},
             "title": "% of live", "param": "T / live"},
            {"tool": "compare_groups", "args": {"name": "pct_t_of_live", "value_id": "flow/metric/pct_t_of_live/{sample}",
                                                "group_field": "group", "design": "two_group"},
             "title": "KO vs WT", "param": "Welch's t-test"}]
    return [
        [("read_file", {"name": "experiment.md"})],
        "Loading the six files and declaring the panel; then I will pre-fill the labels from the sheet.",
        [("flow_load", {}), ("flow_declare_panel", {"panel": PANEL})],
        [("propose_labels", {"samples": labels, "note": "Groups from the sheet: w = wild type, k = knockout."})],
        [("flow_channel_summary", {"channel": "PI"})],
        [("flow_channel_summary", {"channel": "CD3"})],
        [("propose_plan", {"steps": plan, "note": "Cuts at the valleys of PI and CD3; the CD3 valley is shallow in k2."})],
        *[[(s["tool"], s["args"])] for s in plan],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})],
        [("verify", {})],
        lambda m: [("acknowledge", {"key": f["key"], "handling": "noted in the report"})
                   for f in json.loads(m[-1]["content"]).get("open_findings", [])] or [("flow_tree", {})],
        [("finish", {"report": "T cells were [[flow/metric/pct_t_of_live/w1]], [[flow/metric/pct_t_of_live/w2]] and "
                               "[[flow/metric/pct_t_of_live/w3]] of live cells in wild type, and "
                               "[[flow/metric/pct_t_of_live/k1]], [[flow/metric/pct_t_of_live/k2]] and "
                               "[[flow/metric/pct_t_of_live/k3]] in knockouts ([[stats/pct_t_of_live/test]], "
                               "p = [[stats/pct_t_of_live/p]])."})],
    ]


class DemoClient:
    """Answers like the model would, from a script chosen by the experiment sheet's title. The step
    is the number of assistant turns so far, so one instance serves every run."""

    def __init__(self, scripts):
        self.scripts = scripts
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        self.models = SimpleNamespace(list=lambda: SimpleNamespace(data=[SimpleNamespace(id="demo-scripted")]))

    def _reply(self, content="", calls=()):
        msg = SimpleNamespace(content=content, tool_calls=[
            SimpleNamespace(id=f"c{time.monotonic_ns()}_{j}", function=SimpleNamespace(name=n, arguments=json.dumps(a)))
            for j, (n, a) in enumerate(calls)] or None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")],
                               usage=SimpleNamespace(prompt_tokens=900, completion_tokens=120))

    def create(self, model, messages, tools=None, **kw):
        if tools is None:                       # the composer's route and answer (demo_ask.py)
            got = demo_ask.handle(messages, kw.get("stream"))
            if got is not None:
                return got
        r = self._create(model, messages, tools, **kw)
        if kw.get("stream") and tools is not None:      # the app's live view: the reasoning streams, then the calls
            m = r.choices[0].message
            calls = [(c.function.name, json.loads(c.function.arguments)) for c in (m.tool_calls or [])]
            return demo_ask.stream(_reasoning(messages, calls), m.content or "", calls, pace=demo_ask.AGENT_PACE)
        return r

    def _create(self, model, messages, tools=None, **kw):
        time.sleep(0.15)
        if tools is None:
            if "Say OK" in str(messages[-1]["content"]):
                return self._reply("OK")
            return self._reply('{"issues": []}')          # the critic: nothing unsupported
        names = {t["function"]["name"] for t in tools}
        if "kb_search" in names:
            return self._chat(messages)
        sheet = messages[1]["content"]
        script = next(s for key, s in self.scripts.items() if key in sheet)
        n = sum(1 for m in messages if m["role"] == "assistant")
        if "steer demo" in sheet:
            # one short turn at a time until the scientist's message arrives (it is delivered between turns)
            k = next((i for i, m in enumerate(messages) if m["role"] == "user" and "The scientist sent this" in str(m["content"])), None)
            if k is None and n < 14:
                time.sleep(1.0)
                return self._reply("", [("list_files", {})])
            n -= sum(1 for m in messages[:k] if m["role"] == "assistant")
        # past the script (e.g. a refused finish): call the script's finish again, as the model would
        last = next((s for s in reversed(script) if isinstance(s, list) and any(c == "finish" for c, _ in s)), None)
        step = script[n] if n < len(script) else (last or [("finish", {"report": "Done."})])
        if callable(step):
            step = step(messages)
        if isinstance(step, str):
            return self._reply(step)
        return self._reply("", step)

    def _chat(self, messages):
        tool_msgs = [m for m in messages if m["role"] == "tool"]
        q = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        if not tool_msgs:
            if "problem" in q.lower() or "quality" in q.lower():
                return self._reply("", [("kb_overview", {})])
            return self._reply("", [("kb_search", {"entity": "CD3"})])
        last = tool_msgs[-1]["content"]
        try:
            res = json.loads(last)
        except json.JSONDecodeError:   # cut at the chat's result limit: read the rows it has
            res = {"results": [{"cite": c, "sample": s, "experiment": e} for c, s, e in re.findall(
                r'"cite": "(kb:[^"]+)".*?"sample": "([^"]*)".*?"experiment": "([^"]+)"', last)]}
        if isinstance(res, dict) and "results" in res:
            rows = [r for r in res["results"] if r["cite"].endswith("/T/pct_of_parent")][:5]
            if rows:
                exps = sorted({r["experiment"] for r in rows})
                parts = [f"{r['sample']} [[{r['cite']}]] (experiment {exps.index(r['experiment']) + 1})" for r in rows]
                text = ("T cells (CD3+, as a share of live cells): " + "; ".join(parts) + ".\n\n"
                        + ("m3 was measured in two experiments and the values disagree; see Conflicts. "
                           if len(exps) > 1 else "")
                        + "Samples excluded by the verifier (duplicate files) are not listed.")
                return self._reply("", [("answer", {"text": text})])
        if isinstance(res, dict) and "experiments" in res:
            return self._reply("", [("kb_conflicts", {})])
        return self._reply("", [("answer", {"text": "The knowledge base has no stored results on that. "
                                                    "A flow analysis with a CD3 stain would answer it."})])


def _reasoning(messages, calls):
    """What the stand-in thinks before a step, for the live view: it reads the last result and names the next step."""
    from benchanalyst.livefeed import step_label
    last = next((m for m in reversed(messages) if m["role"] in ("tool", "user")), {})
    seen = str(last.get("content") or "")[:160].replace("\n", " ")
    nxt = ", ".join(step_label(n, a) for n, a in calls) or "the report"
    return (f"The last result says: {seen} That settles this part, so the next step is {nxt.lower()}. "
            "I keep every number as a stored value, so the report can cite it, and I check the findings before "
            "writing anything up.")


def write_flow(d, fracs, sheet, dup=None, seed=1):
    d.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    for name, ft in fracs.items():
        x, _ = synth_sample(rng, frac_t=ft)
        write_fcs(d / f"{name}.fcs", x)
    if dup:
        shutil.copy(d / f"{dup[0]}.fcs", d / f"{dup[1]}.fcs")
    (d / "experiment.md").write_text(sheet)


def build(home, wait_s=120):
    home = Path(home).expanduser()
    data = home / "demo-data"
    if data.exists():
        shutil.rmtree(data)
    a = data / "cohort1"
    write_flow(a, {"m1": .35, "m3": .55, "m4": .62}, FLOW_SHEET.format(
        title="T cells in Ifng knockout blood, cohort 1", n=4, samples="m1 to m4",
        conds="m1, m2 wild type; m3, m4 knockout"), dup=("m1", "m2"))
    b = data / "cohort2"
    write_flow(b, {"m3": .25, "m5": .5, "m6": .45}, FLOW_SHEET.format(
        title="T cells in Ifng knockout blood, cohort 2", n=3, samples="m3, m5, m6",
        conds="m3 knockout (re-bled); m5, m6 wild type"), seed=5)
    c = data / "cohort3"
    write_flow(c, {"m7": .4, "m8": .6, "m9": .5}, FLOW_SHEET.format(
        title="T cells after anti-CD3 treatment", n=3, samples="m7 to m9", conds="see the cage cards"), seed=9)
    from benchanalyst.synth_flow_comp import make_comp_dataset
    comp = data / "comp"
    make_comp_dataset(comp, seed=4)
    write_flow(data / "lung", {"w1": .32, "w2": .36, "w3": .30, "k1": .55, "k2": .6, "k3": .52}, CHECKPOINT_SHEET, seed=21)
    st = data / "steer"
    write_flow(st, {"t1": .35, "t2": .55, "t3": .5}, FLOW_SHEET.format(
        title="Thymus T cells (steer demo)", n=3, samples="t1 to t3", conds="t1 control; t2, t3 treated"), seed=13)
    import demo_flowboard                       # eight mice, six gates: the flow working board demo
    board8 = data / "lymph-node"
    demo_flowboard.make_data(board8)
    e = data / "elisa"
    make_plate(e, seed=7, plant=("bad_replicate",), dilution=2)
    (e / "task.md").unlink(missing_ok=True)
    (e / "experiment.md").write_text(ELISA_SHEET)

    conds_a = {"m1": {"genotype": "WT", "subject": "m1"}, "m2": {"genotype": "WT", "subject": "m2"},
               "m3": {"genotype": "KO", "subject": "m3"}, "m4": {"genotype": "KO", "subject": "m4"}}
    conds_b = {"m3": {"genotype": "KO", "subject": "m3"}, "m5": {"genotype": "WT", "subject": "m5"},
               "m6": {"genotype": "WT", "subject": "m6"}}
    dup_fix = [[("exclude_samples", {"samples": ["m1", "m2"], "reason": "m1 and m2 are the same file"}),
                ("acknowledge", {"key": "flow.duplicate_file:m1,m2",
                                 "handling": "both excluded; neither mouse is reported"})]]
    import demo_assays
    import custom_scripts                       # a Seahorse XF Mito Stress Test: no tool covers it, a custom step does
    from benchanalyst.synth_seahorse import make_mito_stress
    make_mito_stress(data / "seahorse", seed=0)
    scripts = {
        "custom step demo": custom_scripts.mito_steps(),
        "Plate-reader analysis task": demo_assays.plate_steps(review=True),
        "cohort 1": flow_steps(["m1", "m2", "m3", "m4"], FLOW_REPORT_A, extra=dup_fix, conditions=conds_a),
        "cohort 2": flow_steps(["m3", "m5", "m6"], FLOW_REPORT_B, conditions=conds_b),
        "IL-6": elisa_steps(),
        "spleen": flow_steps(["s1", "s2", "s3"], "T cells were [[flow/metric/pct_t_of_live/s1]], "
                             "[[flow/metric/pct_t_of_live/s2]] and [[flow/metric/pct_t_of_live/s3]] of live spleen cells.",
                             review=True),
        # waits (up to 120 s) for a message from the scientist, then answers it and goes on
        "Compensation and 2-D gating": comp_steps(),
        "checkpoint demo": checkpoint_steps(),
        demo_flowboard.KEY: demo_flowboard.steps(),
        "steer demo": flow_steps(["t1", "t2", "t3"], "T cells: [[flow/metric/pct_t_of_live/t1]]."),
        "anti-CD3": flow_steps(["m7", "m8", "m9"], "T cells: [[flow/metric/pct_t_of_live/m7]].",
                               ask=("The sheet says 'see the cage cards' for conditions. Which of m7, m8 and m9 "
                                    "received anti-CD3, and which are controls?",
                                    ["m7 control; m8, m9 treated", "m7, m8 control; m9 treated"])),
    }
    import demo_multiplex                       # multiplex immunoassays (demo_multiplex.py); its keys first
    scripts = {**demo_multiplex.scripts(), **scripts}
    import demo_gel                             # DNA gels: one gel analysis waits at its review card
    gel_dir, scripts[demo_gel.KEY] = demo_gel.waiting_data(data)
    import demo_omics                           # bulk RNA-seq / proteomics: a run waiting at its design review
    om_dir, om_truth = demo_omics.review_folder(data)
    scripts[demo_omics.REVIEW_KEY] = demo_omics.bulk_steps(None, review=True)
    import demo_survival                       # survival / tumour growth: a finished analysis and one at its review
    scripts.update(demo_survival.scripts(data))
    # --- calcium imaging: a finished analysis and one waiting at the ROI review (movies generated here) ---
    import demo_calcium
    scripts.update({demo_calcium.KEY: demo_calcium.steps(), demo_calcium.KEY_REVIEW: demo_calcium.steps(review=True)})
    # --- end calcium imaging ---
    import demo_ihc3d                           # 3-D z-stacks: the viewer, the + / - marks, movies
    scripts[demo_ihc3d.KEY] = demo_ihc3d.steps()
    import demo_manual                          # analyses built by hand: the AI continuing, a decide card
    scripts.update(demo_manual.scripts())
    demo = DemoClient(scripts)
    app = create_app(home, AgentConfig(max_turns=40, base_url="http://127.0.0.1:31800/v1", model="demo-scripted"),
                     client_factory=lambda: demo, cors_origins=["tauri://localhost", "http://tauri.localhost"],
                     edit_step_delay=0.7)      # live edits slowed down so the status card can be watched
    app.state.labeling_assistant = "rules"     # no model here: the Labeling assistant reads simple patterns
    app.state.bench_assistant = "rules"        # and the bench's suggestions come from the step registry's goals
    tc = TestClient(app)
    # the bundled community gallery (project/gallery: example packages and their index.json) is a gallery source
    tc.put("/api/gallery/sources", json={"sources": [{"location": str(ROOT / "gallery"), "label": "BenchAnalyst examples"}]})
    ids = []
    for path, title in ((a, "Ifng KO cohort 1"), (b, "Ifng KO cohort 2"), (e, "IL-6 serum ELISA, plate 3"),
                        (comp, "Blood CD4, compensated"), (board8, demo_flowboard.TITLE)):
        jid = tc.post("/api/runs/local", json={"paths": [str(path)], "title": title}).json()["id"]
        t0 = time.time()
        while time.time() - t0 < wait_s:
            st = tc.get(f"/api/runs/{jid}").json()
            if st["status"] in ("finished", "stopped", "error"):
                break
            time.sleep(0.3)
        print(f"{title}: {st['status']} {st.get('error') or ''}", flush=True)
        ids.append(jid)
        time.sleep(1.1)   # distinct run ids and start times
    jid = tc.post("/api/runs/local", json={"paths": [str(c)], "title": "Anti-CD3 treatment"}).json()["id"]
    print("waiting run:", jid, flush=True)
    time.sleep(1.1)
    # an interactive analysis with the two checkpoints, waiting at the Labeling checkpoint
    jid = tc.post("/api/runs/local", json={"paths": [str(data / "lung")], "title": "Lung T cells, KO vs WT",
                                           "checkpoints": True}).json()["id"]
    for _ in range(200):
        if (tc.get(f"/api/runs/{jid}").json().get("review") or {}).get("kind") == "labels_sheet":
            break
        time.sleep(0.1)
    print("run waiting at the Labeling checkpoint:", jid, flush=True)
    time.sleep(1.1)
    # a Seahorse analysis waiting at the custom step's review card (code, inputs, dry-run outputs and figure)
    jid = tc.post("/api/runs/local", json={"paths": [str(data / "seahorse")],
                                           "title": "Mito Stress Test, C2C12 (custom step)"}).json()["id"]
    for _ in range(300):
        if (tc.get(f"/api/runs/{jid}").json().get("review") or {}).get("kind") == "custom_step":
            break
        time.sleep(0.1)
    print("run waiting at the custom step review:", jid, flush=True)

    # the data library: a lab share with experiments where the lab keeps them, a saved workflow, and an
    # analysis of one experiment waiting at the gate review
    share = data / "lab-share"
    write_flow(share / "2026-11-18 spleen", {"s1": .3, "s2": .45, "s3": .5}, FLOW_SHEET.format(
        title="T cells in spleen, treated vs control", n=3, samples="s1 to s3",
        conds="s1 control; s2, s3 treated").replace("Blood from", "Spleen from"), seed=11)
    shutil.copytree(e, share / "2026-11-20 serum IL-6", ignore=shutil.ignore_patterns("BenchAnalyst"))
    (share / "2026-11-21 new cohort").mkdir()
    for name, ft in {"n1": .4, "n2": .5}.items():
        x, _ = synth_sample(np.random.default_rng(3), frac_t=ft)
        write_fcs(share / "2026-11-21 new cohort" / f"{name}.fcs", x)
    from benchanalyst.synth_if import make_if_images
    from benchanalyst.synth_platereader import make_task as make_plates
    from benchanalyst.synth_qpcr import make_run
    from benchanalyst.synth_westernblot import make_blot
    make_run(share / "2026-11-19 qPCR LPS", seed=1)
    make_plates(share / "2026-11-19 viability screen", seed=1, parts=("viability",))
    make_blot(share / "2026-11-20 pAKT blot", seed=1)
    make_if_images(share / "2026-11-21 GFP RFP imaging", seed=1, n_images=3)
    shutil.copytree(data / "seahorse", share / "2026-12-01 XF Mito Stress")   # a workflow with a custom step replays it
    tc.post("/api/projects", json={"path": str(share), "name": "Lab share",
                                   "description": "Ifng knockout follow-up: flow, ELISA, qPCR, viability, blots, imaging"})
    # finished analyses of the other assays (their review cards open with "Adjust"), and one plate analysis waiting
    # at its review card
    for title, (rid, ok) in demo_assays.seed(home, data).items():
        print(f"{title}: {'finished' if ok else 'stopped'} {rid}", flush=True)
    for title, (rid, ok) in demo_multiplex.seed(home, data).items():     # a finished multiplex analysis
        print(f"{title}: {'finished' if ok else 'stopped'} {rid}", flush=True)
    for title, (rid, ok) in demo_gel.seed(home, data).items():        # DNA gels: a finished analysis (Adjust)
        print(f"{title}: {'finished' if ok else 'stopped'} {rid}", flush=True)
    gj = tc.post("/api/runs/local", json={"paths": [str(gel_dir)], "title": "Genotyping gel, waiting for review"}).json()["id"]
    print("gel review run:", gj, flush=True)
    for title, (rid, ok) in demo_survival.seed(home, data, tc).items():      # survival / tumour growth
        print(f"{title}: {'finished' if ok else 'waiting'} {rid}", flush=True)
    from benchanalyst.synth_platereader import make_task as make_plate_task
    make_plate_task(data / "plate-review", seed=3, parts=("viability",))
    pj = tc.post("/api/runs/local", json={"paths": [str(data / "plate-review")], "title": "Viability, waiting for review"}).json()["id"]
    print("plate review run:", pj, flush=True)
    # bulk RNA-seq and proteomics (demo_omics.py): two finished analyses, and one waiting at its design review
    for title, (rid, ok) in demo_omics.seed(home, data).items():
        print(f"{title}: {'finished' if ok else 'stopped'} {rid}", flush=True)
    oj = tc.post("/api/runs/local", json={"paths": [str(om_dir)], "title": demo_omics.REVIEW_TITLE}).json()["id"]
    print("omics review run:", oj, flush=True)
    # --- calcium imaging ---
    for folder, title, review in ((data / "calcium-cultures", demo_calcium.TITLE, False),
                                  (data / "calcium-review", demo_calcium.TITLE_REVIEW, True)):
        demo_calcium.make_data(folder, review=review)
        cj = tc.post("/api/runs/local", json={"paths": [str(folder)], "title": title}).json()["id"]
        for _ in range(600):
            st = tc.get(f"/api/runs/{cj}").json()
            if st["status"] in ("finished", "stopped", "error") or st.get("review"):
                break
            time.sleep(0.2)
        print(f"calcium run ({title}):", cj, st["status"], "waiting for review" if st.get("review") else "", flush=True)
        time.sleep(1.1)
    # --- end calcium imaging ---
    # --- 3-D z-stacks (demo_ihc3d.py) ---
    zdir = demo_ihc3d.make_data(data / "organoid-zstacks")
    zj = tc.post("/api/runs/local", json={"paths": [str(zdir)], "title": demo_ihc3d.TITLE}).json()["id"]
    for _ in range(900):
        st = tc.get(f"/api/runs/{zj}").json()
        if st["status"] in ("finished", "stopped", "error"):
            break
        time.sleep(0.2)
    print(f"3-D run ({demo_ihc3d.TITLE}):", zj, st["status"], st.get("error") or "", flush=True)
    time.sleep(1.1)
    # --- end 3-D z-stacks ---
    got = demo_manual.seed(home, data, tc)      # a folder to build by hand, and an AI run waiting at a decide card
    print("decide card run:", got["decide_run"], "; build by hand from:", got["by_hand_data"], flush=True)
    time.sleep(1.1)
    tc.post("/api/workflows", json={"run": ids[1], "name": "Blood T cells (PI, then CD3)",
                                    "description": "dead cells on PI, T cells on CD3 within live"})
    exps = {x["name"]: x["id"] for x in tc.get("/api/library/experiments").json()["experiments"]}
    sp = exps["2026-11-18 spleen"]
    tc.post(f"/api/library/experiments/{sp}/notes", json={"text": "Spleens processed on Monday; new CD3 antibody lot (A23)."})
    tc.put(f"/api/library/experiments/{sp}/settings", json={"values": {"flow.review_gates": True}})
    time.sleep(1.1)
    rid = tc.post(f"/api/library/experiments/{sp}/runs", json={"title": "Spleen T cells, first pass"}).json()["id"]
    for _ in range(200):
        if tc.get(f"/api/runs/{rid}").json().get("review"):
            break
        time.sleep(0.1)
    print("run waiting for review:", rid, flush=True)
    demo_ask.AGENT_PACE = 0.05      # from now on the agent's reasoning streams at a pace that can be watched
    return app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home", required=True, help="a scratch folder (runs and the knowledge base go here)")
    ap.add_argument("--port", type=int, default=8790)
    args = ap.parse_args()
    import uvicorn
    app = build(args.home)
    print(f"http://127.0.0.1:{args.port}/app/", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
