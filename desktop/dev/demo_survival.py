"""Survival / tumour growth demo analyses (scripted, no model) for the demo server and its browser walk-through:

- "MC38 efficacy" (finished): caliper tumour growth and survival of three groups, analysed end to end (Kaplan-Meier,
  Cox, growth with both views, TGI on day 14, mixed model), with humane-endpoint dropouts flagged;
- "B16 survival, review demo" (waiting): the same kind of study with the status column coded backwards; the agent
  stops at the survival review card after loading, so the scientist can invert the coding before any analysis.

    scripts(data) -> {sheet key: steps}       writes both data folders; the DemoClient picks a script by its key
    seed(home, data, tc) -> {title: (run id, finished)}
"""

import json

from benchanalyst.synth_survival import make_study

FINISHED_KEY = "MC38 efficacy study"
REVIEW_KEY = "B16 survival, review demo"
TITLE_FINISHED = "MC38 efficacy: survival and tumour growth"
TITLE_REVIEW = "B16 survival, waiting for review"


def _ack(messages, key="open_findings"):
    try:
        res = json.loads(messages[-1]["content"])
    except (json.JSONDecodeError, AttributeError):
        res = {}
    items = res.get(key) or res.get("remaining") or []
    return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat in the report"}) for f in items] \
        or [("list_artifacts", {"prefix": "survival/survival/"})]


def _report(removed):
    return ("## Survival\n\nMedian survival was [[survival/survival/vehicle/median]] days with vehicle and "
            "[[survival/survival/drug_A/median]] days with drug A (log-rank [[survival/survival/logrank/p]]). Against "
            "vehicle, drug B had a hazard ratio of [[survival/survival/cox/group/group_drug_B/hr]] (CI "
            "[[survival/survival/cox/group/group_drug_B/hr_ci_low]] to "
            "[[survival/survival/cox/group/group_drug_B/hr_ci_high]]).\n\n"
            "## Tumour growth\n\nOn day 14, when every mouse was still measured, drug B inhibited tumour growth by "
            "[[tumour/tgi/day14/drug_B/tgi]]% and drug A by [[tumour/tgi/day14/drug_A/tgi]]% against vehicle. In the "
            "mixed model, drug B slowed the log growth rate by [[tumour/mixed/drug_B/rate_diff]] per day.\n\n"
            f"## Data quality\n\nMice were removed at the humane endpoint ({removed}); after the first removal the "
            "group means are over the remaining, smaller tumours, so late comparisons use the mixed model and growth "
            "rates, and both views (animals measured, last observation carried forward) are in the growth figure.\n")


def _steps(removed, review=False):
    return [
        [("read_file", {"name": "experiment.md"})],
        "I will load the measurements and the survival table and check how events were coded.",
        [("survival_load", {})],
        *([[("review_survival", {"note": "Most 'events' fall on the last day of the study: please check whether the "
                                         "status column is inverted."})]] if review else []),
        [("survival_km", {})], [("survival_cox", {})],
        [("tumour_growth", {})], [("tumour_tgi", {"day": 14})], [("tumour_mixed_model", {})],
        [("survival_write_table", {"filename": "medians.csv", "what": "medians"})],
        [("survival_write_table", {"filename": "tgi.csv", "what": "tgi"})],
        [("verify", {})], _ack, lambda m: _ack(m, "remaining"),
        [("finish", {"report": _report(removed)})],
    ]


_REMOVED = {}


def scripts(data):
    out = {}
    for key, folder, plant in ((FINISHED_KEY, "mc38-efficacy", ()), (REVIEW_KEY, "b16-survival", ("backwards_censoring",))):
        d = data / folder
        truth = make_study(d, seed=3, plant=plant)
        if key == REVIEW_KEY:
            sheet = (d / "experiment.md").read_text().replace("MC38 efficacy study", REVIEW_KEY).replace("MC38", "B16")
            (d / "experiment.md").write_text(sheet)
        removed = ", ".join(sorted(a for a, day in truth["removed"].items() if day is not None))
        _REMOVED[key] = removed
        out[key] = _steps(removed, review=key == REVIEW_KEY)
    return out


def seed(home, data, tc):
    """The finished analysis (written like a finished run) and the analysis waiting at the review card."""
    import time

    import demo_assays
    if FINISHED_KEY not in _REMOVED:
        scripts(data)
    rid, meta = demo_assays._finished(home, data / "mc38-efficacy", TITLE_FINISHED, _steps(_REMOVED[FINISHED_KEY]))
    out = {TITLE_FINISHED: (rid, bool(meta.get("finished")))}
    jid = tc.post("/api/runs/local", json={"paths": [str(data / "b16-survival")], "title": TITLE_REVIEW}).json()["id"]
    for _ in range(300):
        if (tc.get(f"/api/runs/{jid}").json().get("review") or {}).get("kind") == "survival":
            break
        time.sleep(0.1)
    out[TITLE_REVIEW] = (jid, False)
    return out
