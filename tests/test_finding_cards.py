"""Finding cards on the Results stage (redesign option 7A) and the grouped Settings page (8A).

The cards are built from stored results only: every number in a sentence or statistics line is a citation of a
stored value (its display matches the value), the statistics line is the stored test's, and the cards follow the
order rules. Runs are scripted through the real tools (flow, qPCR, plate reader, ELISA), as in test_agent.py."""

import json
import math
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from benchanalyst import agent, finding_cards as fc, report, settings as sett, settings_layout, stats
from benchanalyst.agent import AgentConfig
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.findings import FindingLog
from benchanalyst.tools_study import compare_groups
from benchanalyst.web import create_app
from conftest import ScriptedClient, synth_sample, write_fcs

PANEL = {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}


def _ack(messages):
    try:
        keys = [f["key"] for f in json.loads(messages[-1]["content"]).get("open_findings", [])]
    except (json.JSONDecodeError, AttributeError):
        keys = []
    return [("acknowledge", {"key": k, "handling": "reported with a caveat"}) for k in keys] or [("list_artifacts", {})]


def _ack_rest(messages):
    try:
        rest = json.loads(messages[-1]["content"]).get("remaining") or []
    except (json.JSONDecodeError, AttributeError):
        rest = []
    return [("acknowledge", {"key": f["key"], "handling": "reported"}) for f in rest] or [("list_artifacts", {})]


def _run(data, out, steps):
    meta = agent.analyze(data, out, AgentConfig(max_turns=40), client=ScriptedClient(steps))
    assert meta["finished"], meta
    return out


# ------------------------------------------------------------------ scripted runs of four assays
FLOW_SHEET = """# T cells in KO vs WT blood

Six FCS files: w1, w2, w3 wild type; k1, k2, k3 knockout. Panel: FL1-H CD3 FITC (T cells), FL2-H CD19 PE (B cells),
FL3-H PI (dead cells).

Report the percentage of live cells that are T cells for each sample in `summary.csv` with columns
`subject,pct_t_of_live`.
"""
FRAC_T = {"w1": .30, "w2": .34, "w3": .32, "k1": .55, "k2": .60, "k3": .52}
FRAC_DEAD = {"w1": .05, "w2": .07, "w3": .06, "k1": .06, "k2": .05, "k3": .07}


def flow_steps():
    conds = {s: {"genotype": "WT" if s.startswith("w") else "KO", "subject": s} for s in FRAC_T}
    cmp = lambda name, vid: ("compare_groups", {"name": name, "value_id": vid, "group_field": "genotype",  # noqa: E731
                                                "design": "two_group", "order": ["WT", "KO"]})
    return [
        [("read_file", {"name": "experiment.md"})],
        [("flow_load", {}), ("flow_declare_panel", {"panel": PANEL})],
        [("record_conditions", {"conditions": conds})],
        [("flow_gate", {"name": "dead", "parent": "root", "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]})],
        [("flow_combine", {"name": "live", "include": ["root"], "exclude": ["dead"]})],
        [("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": "auto"}]})],
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"}),
         ("flow_metric", {"name": "pct_dead_of_all", "numerator": "dead", "denominator": "root"})],
        [cmp("t_ko_vs_wt", "flow/metric/pct_t_of_live/{sample}"), cmp("dead_ko_vs_wt", "flow/metric/pct_dead_of_all/{sample}")],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})],
        [("verify", {})], _ack, _ack_rest,
        [("finish", {"report": "KO minus WT: [[stats/t_ko_vs_wt/difference]] (p [[stats/t_ko_vs_wt/p]])."})],
    ]


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    from benchanalyst.synth_elisa import make_plate
    from benchanalyst.synth_platereader import make_task
    from benchanalyst.synth_qpcr import make_run
    base = tmp_path_factory.mktemp("cards")
    out = {}
    d = base / "flow"
    d.mkdir()
    rng = np.random.default_rng(3)
    for s, ft in FRAC_T.items():
        x, _ = synth_sample(rng, frac_t=ft, frac_dead=FRAC_DEAD[s])
        write_fcs(d / f"{s}.fcs", x)
    (d / "experiment.md").write_text(FLOW_SHEET)
    out["flow"] = _run(d, base / "run-flow", flow_steps())

    q = base / "qpcr"
    info = make_run(q, seed=11)
    conds = {s: {"treatment": g} for s, g in info["samples"].items()}
    out["qpcr"] = _run(q, base / "run-qpcr", [
        [("qpcr_load", {})], [("qpcr_standard_curve", {})], [("record_conditions", {"conditions": conds})],
        [("qpcr_relative_expression", {"reference_genes": ["GAPDH", "ACTB"], "control_group": "vehicle"})],
        [("qpcr_write_table", {"filename": "fold_changes.csv", "what": "fold_changes"})],
        [("verify", {})], _ack, _ack_rest,
        [("finish", {"report": "IL6 [[qpcr/IL6/group/LPS/fold_change]]-fold."})]])

    p = base / "plate"
    make_task(p, seed=1, parts=("viability",))
    out["plate"] = _run(p, base / "run-plate", [
        [("plate_load", {"plate_file": "viability.csv", "layout_file": "viability_layout.csv", "name": "viability",
                         "readout": "luminescence"})],
        [("plate_dose_response", {"plate": "viability"})],
        [("plate_write_table", {"filename": "ic50.csv", "what": "ic50",
                                "columns": ["compound", "ic50", "ci_low", "ci_high", "hill", "status"]})],
        [("verify", {})], _ack, _ack_rest,
        [("finish", {"report": "CMP-A IC50 [[plate/viability/CMP-A/ic50]]."})]])

    e = base / "elisa"
    make_plate(e, seed=7, dilution=2)
    conds = {f"S{i:02d}": {"treatment": "control" if i <= 12 else "drug"} for i in range(1, 25)}
    out["elisa"] = _run(e, base / "run-elisa", [
        [("read_file", {"name": "task.md"})],
        [("elisa_analyze", {"plate_file": "plate.csv", "layout_file": "layout.csv", "standards_file": "standards.csv",
                            "dilution": 2, "name": "plate"})],
        [("record_conditions", {"conditions": conds})],
        [("compare_groups", {"name": "il6_drug", "value_id": "elisa/plate/{sample}/conc", "group_field": "treatment",
                             "design": "two_group", "order": ["control", "drug"]})],
        [("write_elisa_csv", {"filename": "concentrations.csv", "plate": "plate"})],
        [("verify", {})], _ack, _ack_rest,
        [("finish", {"report": "The fit had R^2 [[elisa/plate/fit/r2]]."})]])
    return out


# ------------------------------------------------------------------ the citation rule
def _num(text):
    m = re.search(r"[-+−]?\d[\d,]*(?:\.\d+)?", text)
    return None if m is None else (float(m.group(0).replace("−", "-").replace(",", "")), m.group(0))


def assert_cited_only(parts, store):
    """Every number is a citation whose display is the stored value (at the precision shown); text holds none."""
    for p in parts:
        if "cite" in p:
            a = store.get(p["cite"])
            assert a is not None, p
            if a.kind == "text":
                assert p["t"] == str(a.value), p
                continue
            assert a.kind == "number" and math.isfinite(a.value), p
            got = _num(p["t"])
            assert got is not None, p
            v, s = got
            if p["t"].startswith("p < "):
                assert a.value < v, p
                continue
            dec = len(s.split(".")[1]) if "." in s else 0
            tol = 0.5 * 10 ** (-dec) + 1e-9
            assert abs(abs(a.value) - abs(v)) <= tol or (dec == 0 and abs(a.value - v) / max(abs(v), 1) < 0.005) \
                or (abs(v) > 0 and abs(abs(a.value) - abs(v)) / abs(v) < 0.006), (p, a.value)
        elif not (p.get("name") or p.get("quote")):       # names and quoted reasons are words, not results
            assert not report.NUM_RE.search(p["t"]), f"a number outside a citation: {p['t']!r}"


def assert_card_rule(card, store):
    for parts in [card["sentence"], card.get("note") or [], card["stats"], *card["checks"],
                  *[d["parts"] for d in card["details"]]]:
        assert_cited_only(parts, store)
    res = report.check(card["raw"], store)
    assert not res["missing"] and not res["unsupported"], res
    assert fc.raw_of(card["sentence"]) == card["raw"]


def _cites(parts):
    return [p["cite"] for p in parts if "cite" in p]


def _text(parts):
    return "".join(p["t"] for p in parts)


def _build(run):
    from benchanalyst import figures
    return fc.build(run, panels=figures.build(run))


# ------------------------------------------------------------------ flow: two comparisons, one significant
def test_flow_cards_cite_stored_values_and_order(runs):
    run = runs["flow"]
    store = ArtifactStore.load(run)
    res = _build(run)
    cards = res["findings"]
    for c in cards:
        assert_card_rule(c, store)
    ids = [c["id"] for c in cards]
    assert ids[:2] == ["stats/t_ko_vs_wt", "stats/dead_ko_vs_wt"], ids
    t, dead = cards[0], cards[1]
    assert t["significant"] is True and t["section"] == "significant"
    assert dead["significant"] is False and dead["section"] == "not_significant"
    assert _text(t["sentence"]).startswith("T cells were higher in KO than in WT: ")
    assert "of live cells" in _text(t["sentence"]) and _text(t["sentence"]).endswith(" points).")
    assert "did not differ significantly" in _text(dead["sentence"])
    # the statistics line is the stored test's: its test, n per group, difference with CI, p, Hedges' g
    want = ["stats/t_ko_vs_wt/test", "stats/t_ko_vs_wt/n/KO", "stats/t_ko_vs_wt/n/WT", "stats/t_ko_vs_wt/difference",
            "stats/t_ko_vs_wt/ci_low", "stats/t_ko_vs_wt/ci_high", "stats/t_ko_vs_wt/p", "stats/t_ko_vs_wt/hedges_g"]
    assert _cites(t["stats"]) == want
    assert t["stats"][0]["t"] == "Welch t-test"
    assert store.get("stats/t_ko_vs_wt/p").value < 0.05 <= store.get("stats/dead_ko_vs_wt/p").value
    # the sentence's numbers are the group means and the stored difference
    assert _cites(t["sentence"]) == ["stats/t_ko_vs_wt/mean/KO", "stats/t_ko_vs_wt/mean/WT", "stats/t_ko_vs_wt/difference"]
    # what was checked: the normality the test assumes (now stored with it) and the design's assumption
    checks = [_text(x) for x in t["checks"]]
    assert any(x.startswith("Normality (Shapiro–Wilk): ") for x in checks)
    assert any("does not assume equal variances" in x for x in checks)
    assert store.get("stats/t_ko_vs_wt/normality_p/WT") is not None
    # each card carries its figure panel, drawn from the same stored values
    assert t["figure"]["panel"] == "flow_pct_t_of_live" and (run / t["figure"]["file"]).exists()
    # per-sample values in the details are citations too
    assert {d["label"] for d in t["details"] if d.get("sample")} == set(FRAC_T)


def test_focus_question_puts_its_answer_first(runs, tmp_path):
    import shutil
    run = tmp_path / "run"
    shutil.copytree(runs["flow"], run)
    (run / "focus.json").write_text(json.dumps({"focus_question": "Did the share of dead cells differ in the KO mice?"}))
    res = fc.build(run)
    assert res["question"]["text"].startswith("Did the share of dead cells")
    first = res["findings"][0]
    assert first["id"] == "stats/dead_ko_vs_wt" and first["answers_question"] and first["section"] == "answer"
    assert res["findings"][1]["id"] == "stats/t_ko_vs_wt"
    # no focus recorded: nothing is marked, the significant result leads
    assert fc.focus_question(runs["flow"]) is None
    assert not any(c["answers_question"] for c in fc.build(runs["flow"])["findings"])
    # a focus written by the start sheet in job.json (or as an object with the metric) is found as well
    job = json.loads((run / "job.json").read_text()) if (run / "job.json").exists() else {}
    (run / "focus.json").unlink()
    (run / "job.json").write_text(json.dumps({**job, "question": None,
                                              "focus": {"text": "T cells", "value_id": "flow/metric/pct_t_of_live/{sample}"}}))
    res = fc.build(run)
    assert res["findings"][0]["id"] == "stats/t_ko_vs_wt" and res["findings"][0]["answers_question"]


# ------------------------------------------------------------------ qPCR: fold change per target with its CI
def test_qpcr_cards_are_the_stored_group_tests(runs):
    run = runs["qpcr"]
    store = ArtifactStore.load(run)
    cards = _build(run)["findings"]
    for c in cards:
        assert_card_rule(c, store)
    by = {c["id"]: c for c in cards}
    il6 = by["qpcr/IL6/group/LPS"]
    assert il6["significant"] is True and il6["figure"]["panel"] == "qpcr_IL6"
    assert _text(il6["sentence"]).startswith("IL6 expression was higher in LPS than in vehicle: ")
    assert _cites(il6["sentence"]) == ["qpcr/IL6/group/LPS/fold_change", "qpcr/IL6/group/LPS/fc_ci_low",
                                       "qpcr/IL6/group/LPS/fc_ci_high"]
    assert _cites(il6["stats"]) == ["qpcr/IL6/group_test", "qpcr/IL6/group/LPS/n", "qpcr/IL6/group/vehicle/n",
                                    "qpcr/IL6/group/LPS/fold_change", "qpcr/IL6/group/LPS/fc_ci_low",
                                    "qpcr/IL6/group/LPS/fc_ci_high", "qpcr/IL6/group/LPS/p"]
    tnf = by["qpcr/TNF/group/LPS"]
    assert "lower in LPS" in _text(tnf["sentence"])
    assert store.get("qpcr/IL6/group/LPS/normality_p") is not None
    assert any(_text(x).startswith("Normality of ΔCt") for x in il6["checks"])
    sig = [c for c in cards if c["section"] == "significant"]
    assert [c["p"] for c in sig] == sorted(c["p"] for c in sig)


# ------------------------------------------------------------------ plate reader: IC50s, no test stored
def test_plate_card_reports_ic50s_with_their_stored_intervals(runs):
    run = runs["plate"]
    store = ArtifactStore.load(run)
    cards = _build(run)["findings"]
    for c in cards:
        assert_card_rule(c, store)
    card = next(c for c in cards if c["id"] == "plate/viability/ic50")
    assert card["kind"] == "descriptive" and card["significant"] is None
    ic = {c: store.get(f"plate/viability/{c}/ic50").value for c in ("CMP-A", "CMP-B", "CMP-C")}
    top = min(ic, key=ic.get)
    assert _text(card["sentence"]).startswith(f"{top} was the most potent compound: IC50 ")
    assert _cites(card["sentence"])[:3] == [f"plate/viability/{top}/ic50", f"plate/viability/{top}/ic50_ci_low",
                                            f"plate/viability/{top}/ic50_ci_high"]
    assert card["figure"]["panel"] == "plate_dr_viability"
    assert {d["label"] for d in card["details"]} == set(ic)


# ------------------------------------------------------------------ ELISA: concentrations and a group test on them
def test_elisa_cards_range_and_group_test(runs):
    run = runs["elisa"]
    store = ArtifactStore.load(run)
    cards = _build(run)["findings"]
    for c in cards:
        assert_card_rule(c, store)
    by = {c["id"]: c for c in cards}
    test = by["stats/il6_drug"]
    assert test["kind"] == "comparison" and test["stats"][0]["cite"] == "stats/il6_drug/test"
    assert "stats/il6_drug/p" in _cites(test["stats"])
    rng = by["elisa/plate"]
    assert _text(rng["sentence"]).startswith("Concentrations ranged from ")
    outside = [a.id.split("/")[2] for a in store.items.values()
               if re.match(r"^elisa/plate/[^/]+/status$", a.id) and str(a.value) != "ok"]
    assert {p["t"] for p in rng["note"] if p.get("name")} <= set(outside) | {"others"} and (bool(outside) == bool(rng["note"]))
    lo, hi = _cites(rng["sentence"])[:2]
    vals = [a.value for a in store.items.values() if re.match(r"^elisa/plate/[^/]+/conc$", a.id)]
    assert store.get(lo).value == min(vals) and store.get(hi).value == max(vals)
    # the order: a significant test first, a result next, a non-significant test last
    rank = {"answer": 0, "significant": 1, "result": 2, "not_significant": 3}
    assert [rank[c["section"]] for c in cards] == sorted(rank[c["section"]] for c in cards)


# ------------------------------------------------------------------ the other designs, on a hand-made store
def _ws(tmp_path, values, conds, unit="pg/mL"):
    store = ArtifactStore(tmp_path)
    for s, v in values.items():
        store.number(f"assay/x/{s}", v, unit, f"x in {s}")
    return SimpleNamespace(conditions=conds, excluded={}, store=store, findings=FindingLog())


def test_anova_paired_and_untested_cards(tmp_path):
    rng = np.random.default_rng(0)
    vals = {f"{g}{i}": m + rng.normal(0, 1) for g, m in (("a", 10), ("b", 14), ("c", 20)) for i in range(4)}
    conds = {s: {"dose": s[0], "subject": f"m{s[1]}"} for s in vals}
    ws = _ws(tmp_path, vals, conds)
    compare_groups(ws, "dose", "assay/x/{sample}", "dose", "multi_group", order=["a", "b", "c"])
    pair = {s: v for s, v in vals.items() if s[0] in "ab"}
    ws.conditions = {s: c for s, c in conds.items() if s in pair}
    compare_groups(ws, "paired", "assay/x/{sample}", "dose", "paired", subject_field="subject", order=["a", "b"])
    ws.conditions = {"a0": {"g": "x"}, "a1": {"g": "x"}, "b0": {"g": "y"}, "b1": {"g": "y"}}
    compare_groups(ws, "small", "assay/x/{sample}", "g", "two_group")
    # a test whose contrast runs control minus knockout: the sentence is still about the knockout
    ws.conditions = {s: {"geno": "KO" if s[0] == "c" else "WT"} for s in vals if s[0] in "ac"}
    compare_groups(ws, "flip", "assay/x/{sample}", "geno", "two_group", order=["KO", "WT"])
    res = fc.build(tmp_path)
    by = {c["id"]: c for c in res["findings"]}
    for c in res["findings"]:
        assert_card_rule(c, ws.store)
    anova = by["stats/dose"]
    assert anova["significant"] and _text(anova["sentence"]).startswith("X differed between a, b and c: ")
    assert "stats/dose/eta_squared" in _cites(anova["stats"])
    pairs = [d for d in anova["details"] if d["label"] == "Tukey pair"]
    assert len(pairs) == 3 and all(any(p.get("cite", "").endswith("/p_adj") for p in d["parts"]) for d in pairs)
    paired = by["stats/paired"]
    assert "stats/paired/d_z" in _cites(paired["stats"])
    assert any("paired differences" in _text(x) for x in paired["checks"])
    small = by["stats/small"]
    assert small["kind"] == "untested" and small["p"] is None and small["section"] == "result"
    assert "not tested" in _text(small["sentence"]) and ws.store.get("stats/small/normality_p/x") is None
    flip = by["stats/flip"]
    assert _text(flip["sentence"]).startswith("X was higher in KO than in WT: ")
    assert "stats/flip/difference" not in _cites(flip["sentence"])          # its sign runs WT − KO: not quoted here
    assert "difference (WT − KO) −" in _text(flip["stats"]) and ws.store.get("stats/flip/difference").value < 0


def test_normality_is_stored_with_the_test_and_numbers_are_unchanged():
    v = {f"a{i}": x for i, x in enumerate([1.0, 2.1, 2.9, 4.2])} | {f"b{i}": x for i, x in enumerate([5.0, 6.2, 6.8, 8.1])}
    g = {s: s[0] for s in v}
    r, _ = stats.compare(v, g, "two_group", order=["a", "b"])
    assert set(r["normality"]) == {"a", "b"} and all(0 < p <= 1 for p in r["normality"].values())
    assert r["effect"]["difference"] == pytest.approx(np.mean([5.0, 6.2, 6.8, 8.1]) - np.mean([1.0, 2.1, 2.9, 4.2]))
    assert stats.shapiro_p([1, 1, 1]) is None and stats.shapiro_p([1, 2]) is None


# ------------------------------------------------------------------ the API, and a model rewording the sentences
def test_findings_api_and_rewording_keeps_numbers_cited(runs, tmp_path):
    import shutil
    home = tmp_path / "home"
    (home / "runs").mkdir(parents=True)
    shutil.copytree(runs["flow"], home / "runs" / "r1")
    client = ScriptedClient([])
    c = TestClient(create_app(home, AgentConfig(), client_factory=lambda: client))
    res = c.get("/api/runs/r1/findings").json()
    assert res["ready"] and res["findings"][0]["id"] == "stats/t_ko_vs_wt"
    fig = res["findings"][0]["figure"]["file"]
    assert c.get(f"/runs/r1/files/{fig}").status_code == 200
    first = res["findings"][0]
    good = ("In KO mice, T cells made up more of the live cells than in WT: [[stats/t_ko_vs_wt/mean/KO]] against "
            "[[stats/t_ko_vs_wt/mean/WT]] ([[stats/t_ko_vs_wt/difference]] points).")
    bad = first["raw"].replace("[[stats/t_ko_vs_wt/difference]]", "12.5")
    client.critic_reply = json.dumps({"sentences": {first["id"]: good, "stats/dead_ko_vs_wt": bad}})
    out = c.post("/api/runs/r1/findings/reword").json()
    by = {x["id"]: x for x in out["findings"]}
    assert by[first["id"]]["reworded"] and by[first["id"]]["raw"] == good
    shown = {p["cite"]: p["t"] for p in first["sentence"] if "cite" in p}             # each number displayed as before
    assert {p["cite"]: p["t"] for p in by[first["id"]]["sentence"] if "cite" in p} == shown
    assert not by["stats/dead_ko_vs_wt"].get("reworded") and out["kept"]["stats/dead_ko_vs_wt"]
    again = c.get("/api/runs/r1/findings").json()["findings"][0]
    assert again["reworded"] and again["raw"] == good
    # a model that answers nothing usable leaves the computed wording
    client.critic_reply = "no JSON here"
    out = c.post("/api/runs/r1/findings/reword").json()
    assert not any(x.get("reworded") for x in out["findings"])


# ------------------------------------------------------------------ Settings: every setting placed, rows save and load
def test_settings_layout_places_every_setting_once():
    lay = settings_layout.layout()
    keys = [s.key for s in sett.SCHEMA]
    assert sorted(lay["rows"]) == sorted(keys)
    cats = [c["key"] for c in lay["categories"]]
    assert cats == ["model", "analysis", "figures", "lab", "privacy", "appearance"]
    assert all(r["category"] in cats for r in lay["rows"].values())
    shown = [k for k, r in lay["rows"].items() if not r["advanced"]]
    assert "agent.ask_questions" in shown and "flow.review_gates" in shown
    assert lay["rows"]["wb.border_px"]["advanced"] and lay["rows"]["agent.temperature"]["category"] == "model"


def test_settings_rows_save_and_load(tmp_path):
    c = TestClient(create_app(tmp_path / "home", AgentConfig()))
    assert c.get("/api/settings/layout").json()["rows"]["qpcr.method"]["group"] == "qPCR"
    # one row changed at a time, as the page does: the lab's values with this one set
    for key, value in (("qpcr.method", "pfaffl"), ("flow.review_gates", False), ("agent.max_turns", 120)):
        lab = c.get("/api/settings").json()["lab"]
        r = c.put("/api/settings", json={"values": {**lab, key: value}})
        assert r.status_code == 200, r.text
    got = {s["key"]: s for s in c.get("/api/settings").json()["settings"]}
    assert got["qpcr.method"]["value"] == "pfaffl" and got["qpcr.method"]["pinned"]
    assert got["flow.review_gates"]["value"] is False and got["agent.max_turns"]["value"] == 120
    # back to the default: the row's value is removed
    lab = c.get("/api/settings").json()["lab"]
    lab.pop("qpcr.method")
    c.put("/api/settings", json={"values": lab})
    got = {s["key"]: s for s in c.get("/api/settings").json()["settings"]}
    assert not got["qpcr.method"]["pinned"] and got["flow.review_gates"]["pinned"]
    assert c.put("/api/settings", json={"values": {"agent.max_turns": 5}}).status_code == 400   # below its minimum
