"""Experiment schematics: workflows that size their icons from the page, converge, branch and carry brackets;
timelines with free ticks, boxed events, lanes and a phase band; the plain manner of the journal styles."""

import re

import pytest

from benchanalyst.schematics import render
from benchanalyst.schematics import spec as P

STEPS = [("Dissect", "scissors"), ("Dissociate", "tube"), ("Flow sorting", "sorter"), ("Clonal expansion", "plate_3d"),
         ("Size-exclusion chromatography", "column"), ("Library preparation", "tube"), ("Sequencing", "sequencer"),
         ("Analysis", "computer")]


def _wf(n, preset="double", **kw):
    return {"kind": "experiment", "size": {"preset": preset},
            "steps": [{"label": a, "glyph": g} for a, g in STEPS[:n]], **kw}


def _ok(r):
    assert not r["problems"], r["problems"]
    assert not [c for c in r["checks"] if c["level"] != "ok"], [c for c in r["checks"] if c["level"] != "ok"]


def test_arrows_and_numbering_are_asked_for_in_the_spec():
    s, notes = P.normalize(_wf(3, arrows="blocks", numbers=False))
    assert (s["arrows"], s["numbering"]) == ("block", "none") and not notes
    assert P.normalize(_wf(3, numbering="circled"))[0]["numbering"] == "circle"
    assert P.normalize(_wf(3, numbers=True))[0]["numbering"] == "on"
    s, notes = P.normalize(_wf(3, arrows="wavy", numbering="roman"))
    assert "arrows" not in s and "numbering" not in s and len(notes) == 2
    for style in ("nature", "science", "cell", "conjecture"):
        plain = render(_wf(3), style)["svg"]
        assert "sc-block-arrow" not in plain
        assert "sc-block-arrow" in render(_wf(3, arrows="block"), style)["svg"]
        on, off = render(_wf(3, numbering="circle"), style), render(_wf(3, numbering="none"), style)
        assert on["svg"].count("<circle") - off["svg"].count("<circle") == 3
        _ok(on)
    bare = render(_wf(3, numbers=False), "nature")["svg"]
    assert render(_wf(3), "nature")["svg"].count("<circle") == bare.count("<circle")   # none unless asked
    assert "numbering" in P.guide("experiment") and '"arrows"' in P.guide("experiment")


@pytest.mark.parametrize("style", ["nature", "science", "cell"])
def test_icons_take_their_size_from_the_page_and_arrows_stay_short_and_equal(style):
    for n in (3, 4, 6):
        r = render(_wf(n), style)
        _ok(r)
        boxes = [r["boxes"][s["id"]] for s in r["spec"]["steps"]]
        W = r["w_pt"]
        assert max(max(b["w"], b["h"]) for b in boxes) > (.09 if n == 6 else .12) * W     # r1 drew them at 5-7 %
        assert max(max(b["w"], b["h"]) for b in boxes) < .19 * W
        runs = [float(a) - float(b) for b, a in re.findall(
            r'class="sc-el sc-flow" data-kind="flow"><path d="M([\d.]+),[\d.]+ L([\d.]+),', r["svg"])]
        assert len(runs) == n - 1 and max(runs) - min(runs) < .5 and max(runs) < .1 * W


@pytest.mark.parametrize("style", ["nature", "science", "cell"])
@pytest.mark.parametrize("preset", ["single", "double"])
@pytest.mark.parametrize("n", [5, 6, 8])
def test_a_long_chain_wraps_into_rows_read_left_to_right(style, preset, n):
    r = render(_wf(n, preset), style)
    _ok(r)
    boxes = [r["boxes"][s["id"]] for s in r["spec"]["steps"]]
    rows = []
    for b in boxes:                                    # rows by the icons' centre lines
        cy = b["y"] + b["h"] / 2
        if not rows or abs(rows[-1][0] - cy) > 12:
            rows.append((cy, []))
        rows[-1][1].append(b["x"])
    assert [y for y, _ in rows] == sorted(y for y, _ in rows)             # top to bottom
    assert all(xs == sorted(xs) for _, xs in rows)                         # left to right in every row
    if preset == "single" and n == 8:
        assert len(rows) > 1 and "sc-return" in r["svg"]
    # no label is cut letter by letter: every line of a step label holds a whole word or a hyphenated piece
    for t in re.findall(r"<tspan[^>]*>([^<]+)</tspan>", r["svg"]):
        assert len(t.strip()) > 2 or t.strip().isdigit(), t


def test_the_plain_manner_is_black_hairlines_and_plain_names():
    spec = {"kind": "experiment", "subjects": {"glyph": "zebrafish", "label": "Zebrafish larvae"},
            "groups": [{"id": "c", "label": "Control", "detail": "(n = 12)"}, {"id": "t", "label": "Wnt inhibitor"}],
            "steps": [{"label": "Inject", "glyph": "syringe", "detail": "1 nl", "arrow": "24 h"},
                      {"label": "Image", "glyph": "microscope", "arrow": "5 dpf"}]}
    nat, cell = render(spec, "nature"), render(spec, "cell")
    _ok(nat)
    _ok(cell)
    st = nat["spec"]
    g = re.search(r'<g id="c" class="sc-el sc-group".*?</g>', nat["svg"], re.S).group(0)
    assert "<rect" not in g and "font-weight" not in g                   # a name in plain type, no pill
    assert "<rect" in re.search(r'<g id="c" class="sc-el sc-group".*?</g>', cell["svg"], re.S).group(0)
    arrow = re.search(r'<g id="image-arrow".*?</g>', nat["svg"], re.S).group(0)
    assert 'stroke="#111111"' in arrow and "font-style" not in arrow and 'fill="#111111"' in arrow
    assert "font-style" in re.search(r'<g id="image-arrow".*?</g>', cell["svg"], re.S).group(0)
    assert st["steps"][0]["detail"] == "1 nl"
    assert re.search(r'<text[^>]*fill="#111111"[^>]*>1 nl</text>', nat["svg"])        # a step's detail in ink
    assert not re.search(r'<text[^>]*fill="#111111"[^>]*>1 nl</text>', cell["svg"])   # (muted in the tinted styles)
    tl = {"kind": "experiment",
          "timeline": {"events": [{"t": 0, "label": "Amputation"}, {"t": 3, "label": "Blastema"}]}}
    ev = re.search(r'<g id="amputation".*?</g>', render(tl, "nature")["svg"], re.S).group(0)
    assert 'stroke="#111111"' in ev
    ev = re.search(r'<g id="amputation".*?</g>', render({**tl, "timeline": {"events": [
        {"t": 0, "label": "Amputation", "color": "red"}, {"t": 3, "label": "Blastema"}]}}, "nature")["svg"],
        re.S).group(0)
    assert 'stroke="#111111"' not in ev                                   # its own colour still wins


def test_sources_converge_and_arms_branch_in_one_spec_form():
    conv = {"kind": "experiment", "size": {"preset": "onehalf"},
            "sources": [{"label": "Fin", "detail": "(n = 8)", "glyph": "zebrafish"}, "Heart", {"label": "Retina"}],
            "steps": [{"label": "Dissociate", "glyph": "tube"}, {"label": "Sequence", "glyph": "sequencer"}]}
    s, notes = P.normalize(conv)
    assert not notes
    assert [x.get("from") for x in s["steps"]] == [[], [], [], ["fin", "heart", "retina"], ["dissociate"]]
    assert s["steps"][1]["glyph"] == "" and s["steps"][0]["source"]
    for style in ("nature", "science", "cell"):
        r = render(conv, style)
        _ok(r)
        b = r["boxes"]
        assert b["fin"]["y"] < b["heart"]["y"] < b["retina"]["y"]                # the inputs stacked
        assert b["fin"]["x"] + b["fin"]["w"] < b["dissociate"]["x"] < b["sequence"]["x"]
        mid = b["dissociate"]["y"] + b["dissociate"]["h"] / 2
        assert b["fin"]["y"] < mid < b["retina"]["y"] + b["retina"]["h"]         # the step they meet on, beside them
        join = re.search(r'<g id="dissociate-arrow" class="sc-el sc-flow sc-join-fan".*?</g>', r["svg"], re.S).group(0)
        assert join.count("marker-end") == 3
    branch = {"kind": "experiment", "steps": [
        {"id": "org", "label": "Organoids", "glyph": "organoid", "branches": [
            [{"id": "a", "label": "Wnt on", "glyph": "dish"}, {"id": "a2", "label": "Image", "glyph": "microscope"}],
            [{"id": "b", "label": "Wnt off", "glyph": "dish"}]]},
        {"id": "seq", "label": "Sequence", "glyph": "sequencer", "join": "bracket"}]}
    s, _ = P.normalize(branch)
    assert {x["id"]: x["from"] for x in s["steps"]} == {"org": [], "a": ["org"], "a2": ["a"], "b": ["org"],
                                                         "seq": ["a2", "b"]}
    same, _ = P.normalize({"kind": "experiment", "steps": [
        {"id": "org", "label": "Organoids", "glyph": "organoid"},
        {"id": "a", "label": "Wnt on", "glyph": "dish", "from": ["org"]},
        {"id": "a2", "label": "Image", "glyph": "microscope", "from": "a"},
        {"id": "b", "label": "Wnt off", "glyph": "dish", "from": ["Organoids"]},
        {"id": "seq", "label": "Sequence", "glyph": "sequencer", "join": "bracket",
         "from": [{"id": "a2", "label": "day 5"}, "b", "seq", "zz"]}]})
    assert [x["from"] for x in same["steps"]] == [x["from"] for x in s["steps"]]
    assert same["steps"][-1]["from_labels"] == {"a2": "day 5"}
    for style in ("nature", "cell"):
        r = render(branch, style)
        _ok(r)
        b = r["boxes"]
        assert b["a"]["y"] < b["b"]["y"] and abs(b["a"]["x"] - b["b"]["x"]) < 1   # the arms stacked in one column
        mid = {i: b[i]["y"] + b[i]["h"] / 2 for i in ("a", "a2")}
        assert abs(mid["a"] - mid["a2"]) < 1 and b["a2"]["x"] > b["a"]["x"]     # an arm goes on along its row
        assert b["seq"]["x"] > b["a2"]["x"] and "sc-join-bracket" in r["svg"]
    loop, notes = P.normalize({"kind": "experiment", "steps": [{"id": "x", "label": "X", "from": ["y"]},
                                                              {"id": "y", "label": "Y", "from": ["x"]}]})
    assert [x["from"] for x in loop["steps"]] == [["y"], []] and any("comes after" in n for n in notes)
    assert not render(loop, "nature")["problems"]
    plain, _ = P.normalize(_wf(3))
    assert all("from" not in x for x in plain["steps"])                   # a plain chain stays a plain chain
    assert "sources" in P.guide("experiment") and "branches" in P.guide("experiment")


def test_brackets_gather_steps_under_one_label():
    spec = _wf(4, brackets=[{"steps": ["Dissociate", "flow-sorting"], "label": "On ice", "side": "under"},
                            {"steps": ["nothing"], "label": "x"}])
    s, notes = P.normalize(spec)
    assert s["brackets"] == [{"id": "bracket1", "steps": ["dissociate", "flow-sorting"], "label": "On ice",
                              "side": "below"}] and len(notes) == 1
    for style in ("nature", "science", "cell"):
        r = render(spec, style)
        _ok(r)
        b = r["boxes"]
        br = b["bracket1"]
        assert br["kind"] == "bracket" and br["y"] > b["dissociate"]["y"] + b["dissociate"]["h"]
        last = b["flow-sorting"]
        assert br["x"] <= b["dissociate"]["x"] + 1 and br["x"] + br["w"] >= last["x"] + last["w"] - 1
        assert r["h_pt"] > render(_wf(4), style)["h_pt"]                      # the page grows to hold it
    over = render(_wf(4, brackets=[{"steps": ["dissect", "dissociate"], "label": "Day 1", "side": "above"}]), "nature")
    _ok(over)
    assert over["boxes"]["bracket1"]["y"] >= 0
    assert over["boxes"]["bracket1"]["y"] + over["boxes"]["bracket1"]["h"] <= over["boxes"]["dissect"]["y"] + 1


TL = {"kind": "experiment", "size": {"preset": "double"}, "subjects": {"glyph": "mouse", "label": "Mice"},
      "timeline": {"unit": "day", "label_format": "D{t}", "events": [
          {"t": -14, "label": "Genotyping"}, {"t": -11, "label": "Surgery and recovery"},
          {"t": -11, "t_end": -4, "label": "Cell manufacturing"}, {"t": -4, "t_end": -2, "label": "LD"},
          {"t": 0, "label": "Infusion", "glyph": "infusion_bag"},
          {"t": 0, "t_end": 28, "label": "28-day intensive monitoring of the animals"},
          {"t": 28, "label": "Optional second infusion by another route", "glyph": "syringe"}]}}


def _texts(svg, eid):
    return re.search(rf'<text class="[^"]*" id="{eid}" x="([-\d.]+)" y="([-\d.]+)"', svg)


@pytest.mark.parametrize("preset", ["onehalf", "double"])
def test_period_labels_sit_with_their_own_bars_and_nothing_leaves_the_page(preset):
    spec = {**TL, "size": {"preset": preset}}
    for style in ("nature", "science", "cell"):
        r = render(spec, style)
        _ok(r)                                               # no overlap, nothing past the page edge
        b = r["boxes"]
        bars = [e["id"] for e in r["spec"]["timeline"]["events"] if e["kind"] == "period"]
        for i in bars:                                       # a label is inside its bar, or level with it beside it
            y = float(_texts(r["svg"], f"lbl-{i}").group(2))
            assert b[i]["y"] - 1 < y < b[i]["y"] + b[i]["h"] + 1


def test_free_ticks_and_named_ticks():
    spec = {"kind": "experiment", "timeline": {"unit": "day", "ticks": [7, 14, {"t": -3, "label": "Screening"}],
                                               "events": [{"t": 0, "label": "Dose"}, {"t": 21, "label": "Harvest"},
                                                          {"t": 10, "label": ""}]}}
    s, notes = P.normalize(spec)
    assert [(t["t"], t["label"]) for t in s["timeline"]["ticks"]] == [(-3, "Screening"), (7, ""), (10, ""), (14, "")]
    assert len(s["timeline"]["events"]) == 2                 # an event with nothing to show is a bare tick
    r = render(spec, "nature")
    _ok(r)
    axis = re.search(r'<g id="timeline-axis".*?</g>', r["svg"], re.S).group(0)
    assert axis.count("<text") == 6 and "Screening" in axis and "Day 7" in axis and "Day -3" not in axis
    only = render({"kind": "experiment", "timeline": {"ticks": [0, 1, 2]}}, "nature")
    assert not only["problems"] and "Day 2" in only["svg"]


def test_events_as_boxes_on_both_sides_of_the_axis():
    spec = {"kind": "experiment", "timeline": {"unit": "day", "boxes": True, "ticks": [7, 14], "events": [
        {"t": -7, "label": "Baseline imaging"}, {"t": 0, "label": "Amputation", "glyph": "scissors"},
        {"t": 3, "label": "Blastema", "side": "top"}, {"t": 0, "t_end": 21, "label": "Wnt reporter imaging"},
        {"t": 21, "label": "Regenerated fin", "color": "green"}]}}
    s, _ = P.normalize(spec)
    assert s["timeline"]["boxes"] is True and s["timeline"]["events"][3]["side"] == "above"
    for style in ("nature", "science", "cell"):
        r = render(spec, style)
        _ok(r)
        b = r["boxes"]
        axis = b["timeline-axis"]["y"] + 3
        above = [i for i in ("baseline-imaging", "blastema") if b[i]["y"] + b[i]["h"] < axis]
        below = [i for i in ("amputation", "wnt-reporter-imaging") if b[i]["y"] > axis]
        assert above == ["baseline-imaging", "blastema"] and below == ["amputation", "wnt-reporter-imaging"]
        assert r["svg"].count("sc-event-box") == 4
        fills = set(re.findall(r'<g id="[^"]+" class="sc-el sc-event sc-event-box"[^>]*>.*?<rect[^>]*'
                               r'fill="(#[0-9A-Fa-f]+)"', r["svg"], re.S))
        assert len(fills) >= 3                                # a tint of its own for each
    assert '"boxes"' in P.guide("experiment") and '"ticks"' in P.guide("experiment")


def test_group_rows_as_lanes_and_a_phase_band():
    spec = {"kind": "experiment", "groups": [{"id": "a", "label": "Group 1", "detail": "Drug, 10 mg/kg (n = 5)"},
                                             {"id": "b", "label": "Group 2", "detail": "Vehicle (n = 5)"}],
            "timeline": {"unit": "week", "lanes": True,
                         "phases": [{"t": 0, "t_end": 4, "label": "Induction"},
                                    {"t": 4, "t_end": 8, "label": "Treatment"}, {"t": 9, "label": "no end"}],
                         "events": [{"t": 0, "label": "Infection"}, {"t": 8, "label": "Stop"}] +
                         [{"t": t, "label": str(25 * (t - 3)), "groups": ["a"], "marker": "up"} for t in (4, 5, 6)] +
                         [{"t": t, "label": "", "groups": ["b"], "marker": "up"} for t in (4, 5, 6)]}}
    s, notes = P.normalize(spec)
    assert s["timeline"]["lanes"] is True and len(s["timeline"]["phases"]) == 2 and len(notes) == 1
    for style in ("science", "nature", "cell"):
        r = render(spec, style)
        _ok(r)
        b = r["boxes"]
        assert b["a-lane"]["kind"] == "lane" and b["a-lane"]["w"] > .5 * r["w_pt"]
        assert b["a-lane"]["y"] + b["a-lane"]["h"] <= b["b-lane"]["y"] + .5
        lane = re.search(r'<g id="a-lane".*?</g>', r["svg"], re.S).group(0)
        assert "Drug, 10 mg/kg" in lane                       # the group's detail at the start of its lane
        assert b["induction"]["kind"] == "phase" and b["induction"]["y"] < b["timeline-axis"]["y"]
        assert abs(b["induction"]["x"] + b["induction"]["w"] - b["treatment"]["x"]) < .5
    assert '"lanes"' in P.guide("experiment") and '"phases"' in P.guide("experiment")


# ---------------------------------------------------------------- several parts, headings, boxes, chains
ARMS = [{"id": "fish", "label": "Larvae", "glyph": "dish", "branches": [
    [{"id": "a1", "label": "Reporter line", "glyph": "none"},
     {"id": "a2", "label": "", "glyph": "round_cell", "color": "green", "arrow": "heat shock"}],
    [{"id": "b1", "label": "Wild type", "glyph": "none"},
     {"id": "b2", "label": "", "glyph": "round_cell", "color": "blue", "arrow": "no treatment"}]]}]
COURSE = {"unit": "day", "phases": [{"t": 0, "t_end": 2, "label": "Induction"}, {"t": 2, "t_end": 6, "label": "Chase"}],
          "events": [{"t": 0, "label": "Aggregate", "glyph": "dish"}, {"t": 2, "label": "Image", "glyph": "microscope"},
                     {"t": 6, "label": "Fix"}]}


def test_a_workflow_feeds_a_timeline_beside_it_or_under_it():
    spec = {"kind": "experiment", "numbering": "none", "steps": ARMS, "timeline": COURSE}
    for style in ("cell", "nature", "science"):
        r = render(spec, style)
        _ok(r)
        b = r["boxes"]
        axis = b["timeline-axis"]
        assert 'id="workflow-out"' in r["svg"] and b["induction"]["kind"] == "phase"
        for i in ("fish", "a2", "b2"):                        # the workflow ends before the axis starts
            assert b[i]["x"] + b[i]["w"] < axis["x"]
        ends = [b[i]["y"] + b[i]["h"] / 2 for i in ("a2", "b2")]
        assert abs(sum(ends) / 2 - (axis["y"] + axis["h"] / 2)) < 1          # its arms arrive level with the axis
        assert abs(b["a1"]["y"] + b["a1"]["h"] / 2 - ends[0]) < 1             # and each arm runs level
        assert r["h_mm"] < 90
    chain = {"kind": "experiment", "workflow_at": "top", "subjects": {"glyph": "zebrafish", "label": "Larvae"},
             "steps": [{"label": a, "glyph": g} for a, g in STEPS[:4]], "groups": ["Wnt3a", "Vehicle"],
             "timeline": {"unit": "hour", "events": [{"t": 0, "label": "Add ligand"}, {"t": 24, "label": "Fix"},
                                                    {"t": 0, "t_end": 24, "label": "Reporter", "groups": ["Wnt3a"]}]}}
    assert P.normalize(chain)[0]["workflow_at"] == "above"
    assert any("workflow_at" in n for n in P.normalize(dict(chain, workflow_at="diagonal"))[1])
    for style in ("nature", "conjecture"):
        r = render(chain, style)
        _ok(r)
        b = r["boxes"]
        assert max(b[i]["y"] + b[i]["h"] for i in ("dissect", "flow-sorting")) < b["timeline-axis"]["y"]
        assert b["wnt3a"]["y"] > b["timeline-axis"]["y"] and 'id="workflow-out"' in r["svg"]
    wide = dict(chain, steps=[{"label": a, "glyph": g} for a, g in STEPS[:5]])
    wide.pop("workflow_at")                                   # a long chain goes above without being asked
    r = render(wide, "science")
    _ok(r)
    assert r["boxes"]["analysis" if "analysis" in r["boxes"] else "dissect"]["y"] < r["boxes"]["timeline-axis"]["y"]
    assert '"workflow_at"' in P.guide("experiment")


def test_timelines_stacked_each_with_its_title_axis_and_groups():
    def study(title, weeks, gids):
        return {"title": title, "unit": "week", "label_format": "{t}", "axis_label": "Study week", "lanes": True,
                "groups": [{"id": gids[0], "label": "Group 1", "detail": "Drug (n = 5)"},
                           {"id": gids[1], "label": "Group 2", "detail": "Vehicle (n = 5)"}],
                "events": [{"t": 0, "label": "Infection"}, {"t": weeks[-1] + 9, "label": "Stop"}] +
                [{"t": t, "label": "25", "groups": [gids[0]], "marker": "up"} for t in weeks] +
                [{"t": t, "label": "", "groups": ["Group 2"], "marker": "up"} for t in weeks]}
    spec = {"kind": "experiment", "timelines": [study("Study 1", [60, 61, 62], "ab"), study("Study 2", [50, 51], "cd")]}
    s, notes = P.normalize(spec)
    assert [t["id"] for t in s["timelines"]] == ["study-1", "study-2"] and not notes and s["timeline"] is None
    assert [e["groups"] for e in s["timelines"][1]["events"] if e["groups"]][-1] == ["d"]     # a group by its label
    assert P.normalize(s)[0]["timelines"] == s["timelines"]                                  # and stable
    for style in ("science", "nature", "cell"):
        r = render(spec, style)
        _ok(r)
        b = r["boxes"]
        assert b["study-1-title"]["y"] < b["study-1-axis"]["y"] < b["a-lane"]["y"] < b["b-lane"]["y"]
        assert b["b-lane"]["y"] + b["b-lane"]["h"] < b["study-2-title"]["y"] < b["study-2-axis"]["y"]
        assert b["study-2-axis"]["y"] < b["c-lane"]["y"]
        assert b["study-1-axis"]["x"] == b["study-2-axis"]["x"] and r["svg"].count(">Study week<") == 2
        assert r["h_mm"] < 150
    shared = {"kind": "experiment", "groups": [{"id": "g", "label": "Drug"}, {"id": "v", "label": "Vehicle"}],
              "timelines": [{"title": "Cohort A", "events": [{"t": 0, "label": "Dose", "groups": ["g"]}, {"t": 7}]},
                            {"title": "Cohort B",
                             "events": [{"t": 0, "label": "Dose", "groups": ["g", "v"]}, {"t": 3}]},
                            {"title": "Empty"}]}
    s, notes = P.normalize(shared)
    assert [g["id"] for g in s["timelines"][1]["groups"]] == ["g-2", "v-2"] and len(notes) == 1
    assert s["timelines"][1]["events"][0]["groups"] == ["g-2", "v-2"]
    r = render(shared, "nature")
    _ok(r)
    assert r["boxes"]["g"]["y"] < r["boxes"]["cohort-b-axis"]["y"] < r["boxes"]["g-2"]["y"]
    assert not P.validate(s) and '"timelines"' in P.guide("experiment")


def test_step_labels_as_headings_over_the_icons():
    spec = _wf(4, headings="bar")
    for s in spec["steps"]:
        s["detail"] = "30 min"
    assert P.normalize(dict(spec, headings=True))[0]["headings"] == "bar"
    assert "headings" not in P.normalize(_wf(3))[0] and P.normalize(dict(spec, headings="diagonal"))[1]
    for style in ("nature", "science", "cell", "line"):
        r = render(spec, style)
        _ok(r)
        assert r["svg"].count("sc-heading-bar") == 4
        if style != "line":
            assert r["svg"].count('fill="#D5D5D5"') == 4 and 'fill="#D5D5D5" stroke' not in r["svg"]
        bars = [float(y) for y in re.findall(r'class="sc-heading-bar" x="[^"]+" y="([^"]+)"', r["svg"])]
        assert len(set(bars)) == 1 and bars[0] < min(r["boxes"][i]["y"] for i in ("dissect", "flow-sorting"))
        plain = render(dict(spec, headings="plain"), style)
        _ok(plain)
        assert "sc-heading-bar" not in plain["svg"]
        assert plain["h_pt"] < render(dict(spec, headings="caption"), style)["h_pt"] + 12
    assert '"headings"' in P.guide("experiment")


def test_timeline_boxes_sit_in_one_row_and_periods_span_their_ticks():
    tl = {"unit": "day", "boxes": True, "breaks": [-14],
          "ticks": [{"t": -14, "label": "Screening"}, -1, 7, 14, 21],
          "events": [{"t": -14, "label": "Genotype confirmed", "side": "below"},
                     {"t": -11, "label": "Leukapheresis and shipping", "side": "below"},
                     {"t": -11, "t_end": -4, "label": "Cell manufacturing", "side": "above"},
                     {"t": -4, "label": "Conditioning", "side": "below"},
                     {"t": 0, "label": "Infusion", "glyph": "infusion_bag", "side": "above"},
                     {"t": 0, "t_end": 28, "label": "Monitoring", "side": "below"},
                     {"t": 28, "label": "Second infusion", "glyph": "syringe", "side": "above"}]}
    spec = {"kind": "experiment", "timeline": tl}
    assert P.normalize(spec)[0]["timeline"]["breaks"] == [-14.0]
    assert P.normalize({"kind": "experiment", "timeline": dict(tl, breaks="none")})[0]["timeline"]["breaks"] is False
    for style in ("nature", "science", "cell"):
        r = render(spec, style)
        _ok(r)
        b = r["boxes"]
        below = [b[i] for i in ("genotype-confirmed", "leukapheresis-and-shipping", "conditioning", "monitoring")]
        assert len({(round(x["y"], 1), round(x["h"], 1)) for x in below}) == 1          # one row, one height
        for p, q in zip(below, below[1:]):
            assert p["x"] + p["w"] <= q["x"] + .01                                       # butted, never overlapping
        assert below[1]["x"] - (below[0]["x"] + below[0]["w"]) >= 2                       # and standing clear
        made, bag, mon, late = b["cell-manufacturing"], b["infusion"], b["monitoring"], b["second-infusion"]
        assert abs(bag["x"] + bag["w"] / 2 - mon["x"]) < .5                              # a box centred on its tick,
        assert abs(late["x"] + late["w"] / 2 - (mon["x"] + mon["w"])) < .5               # a period from tick to tick
        assert abs(made["x"] - (b["leukapheresis-and-shipping"]["x"] + b["leukapheresis-and-shipping"]["w"] / 2)) < 30
        axis = re.search(r'<g id="timeline-axis".*?</g>', r["svg"], re.S).group(0)
        assert axis.count('height="3"') == 1                                             # the break that was asked for
        box = re.search(r'<g id="conditioning".*?<rect[^>]*stroke-width="([\d.]+)"', r["svg"], re.S).group(1)
        line = float(re.search(r'<path d="M[^"]+" fill="none" stroke="[^"]+" stroke-width="([\d.]+)"', axis).group(1))
        assert abs(float(box) / line - 1.5) < .05
        icon = re.search(r'<g id="infusion".*?</g>\s*</g>', r["svg"], re.S).group(0)
        assert "sc-glyph-infusion_bag" in icon and bag["h"] > .045 * r["w_pt"]            # an icon one can read
    none = render({"kind": "experiment", "timeline": dict(tl, breaks=False)}, "nature")
    assert re.search(r'<g id="timeline-axis".*?</g>', none["svg"], re.S).group(0).count('height="3"') == 0
    clash = render({"kind": "experiment", "timeline": {"boxes": True, "events": [
        {"t": 0, "label": "Dose", "side": "above"}, {"t": 0, "label": "Bleed", "side": "above"},
        {"t": 5, "label": "Image", "side": "above"}]}}, "nature")
    _ok(clash)
    assert clash["boxes"]["dose"]["y"] != clash["boxes"]["bleed"]["y"]                   # the same time: a second row
    assert '"breaks"' in P.guide("experiment")


def test_a_subject_as_a_chain_of_named_parts():
    spec = {"kind": "experiment",
            "subjects": {"label": "Receptor", "parts": [{"label": "Binder", "color": "teal"},
                                                        {"label": "TM helix", "membrane": True}, "Costim", "Signal"]},
            "timeline": {"boxes": True, "events": [{"t": 0, "label": "Infusion"}, {"t": 7, "label": "Imaging"},
                                                   {"t": 0, "t_end": 28, "label": "Monitoring", "side": "below"}]}}
    s, notes = P.normalize(spec)
    assert [p["id"] for p in s["subjects"]["parts"]] == ["binder", "tm-helix", "costim", "signal"] and not notes
    assert [p["membrane"] for p in s["subjects"]["parts"]] == [False, True, False, False]
    for style in ("nature", "cell", "line"):
        r = render(spec, style)
        _ok(r)
        b = r["boxes"]
        parts = [b[i] for i in ("binder", "tm-helix", "costim", "signal")]
        assert all(p["kind"] == "part" for p in parts) and len({p["x"] for p in parts}) == 1
        assert all(p["y"] + p["h"] < q["y"] for p, q in zip(parts, parts[1:]))            # stacked, top to bottom
        assert parts[-1]["y"] + parts[-1]["h"] - parts[0]["y"] > .5 * (r["h_pt"] - 30)     # as tall as the figure
        tm = re.search(r'<g id="tm-helix" class="sc-el sc-part sc-membrane".*?</g>', r["svg"], re.S).group(0)
        assert tm.count("stroke-dasharray") == 2 and ">TM helix<" in tm.replace("</tspan>", "<")
        assert b["subjects"]["x"] + b["subjects"]["w"] < b["timeline-axis"]["x"]
    assert '"parts"' in P.guide("experiment")


def test_outlets_named_icons_coloured_and_line_art():
    spec = {"kind": "experiment", "steps": [
        {"label": "Sort", "glyph": "sorter", "outputs": ["GFP+", "GFP-"]},
        {"label": "Reporter", "glyph": "plasmid", "color": "green"},
        {"label": "Control", "glyph": "plasmid", "color": "#C96A2B"},
        {"label": "Words", "glyph": "none", "outputs": ["x"]}]}
    s, notes = P.normalize(spec)
    assert s["steps"][0]["outputs"] == ["GFP+", "GFP-"] and "outputs" not in s["steps"][3] and len(notes) == 1
    for style in ("nature", "cell"):
        r = render(spec, style)
        _ok(r)
        assert r["svg"].count("sc-outlet") == 2 and len(r["spec"]["steps"]) == 4          # names, not steps
        outs = [t for t in re.findall(r'<text[^>]*sc-outlet[^>]*>', r["svg"])]
        xs = [float(re.search(r' x="([\d.]+)"', t).group(1)) for t in outs]
        assert all(r["boxes"]["sort"]["x"] + r["boxes"]["sort"]["w"] < x < r["boxes"]["reporter"]["x"] for x in xs)
        a, c = (re.search(rf'<g id="{i}".*?(?=<g id="{j}")', r["svg"], re.S).group(0)
                for i, j in (("reporter", "control"), ("control", "words")))
        assert "#C96A2B" in c.upper() and "#C96A2B" not in a.upper()                      # each plasmid its colour
    s, notes = P.normalize(dict(spec, icons="line art"))
    assert s["icons"] == "line"
    filled, line = render(spec, "cell"), render(dict(spec, icons="line"), "cell")
    _ok(line)
    g0, g1 = ("".join(re.findall(r'<g class="sc-el sc-glyph-.*?</g>', x["svg"], re.S)) for x in (filled, line))
    from benchanalyst.schematics import styles as S
    red = S.get("cell").palette["accent"]                            # (soft-tuned from the measured #9E3432)
    assert g0 != g1 and red in g0 and red not in g1                  # the style's own colours are left out
    assert '"outputs"' in P.guide("experiment") and '"icons"' in P.guide("experiment")


def test_plain_manner_second_lines_are_black_and_label_size():
    spec = dict(_wf(3), readouts=[{"label": "Clone size", "glyph": "bar_chart", "detail": "per colony"}])
    spec["steps"][0]["detail"] = "30 min"
    r = render(spec, "nature")
    _ok(r)
    sizes = {float(z) for z in re.findall(r'font-size="([\d.]+)"', r["svg"])}
    fills = set(re.findall(r'<text[^>]*fill="([^"]+)"', r["svg"]))
    assert len(sizes) == 1 and len(fills) == 1


def _scaled(spec, preset, scale):
    return dict(spec, size={"preset": preset, "scale": scale})


def _ok_at(r, scale):
    """No problem and no failed check; away from scale 1 the type is not at print size, by request."""
    assert not r["problems"], r["problems"]
    bad = [c for c in r["checks"] if c["level"] != "ok" and not (scale != 1 and c["id"] == "text_size")]
    assert not bad, bad


@pytest.mark.parametrize("style,preset", [("science", "science_double"), ("nature", "double"), ("cell", "cell_double")])
def test_a_short_chain_stays_in_one_row_at_any_scale(style, preset):
    spec = {"kind": "experiment", "arrows": "block", "steps": [
        {"label": "Infect organoids with a reporter virus", "glyph": "organoid"},
        {"label": "Treat with 1,900 compounds", "glyph": "pills", "arrow": "1 hour"},
        {"label": "Stain and image", "glyph": "microscope", "arrow": "4 days"}],
        "readouts": [{"label": "% infected", "glyph": "scatter_plot"}]}
    for scale in (.6, .8, 1.0, 1.3, 1.6):
        r = render(_scaled(spec, preset, scale), style)
        _ok_at(r, scale)
        ys = {round(r["boxes"][s["id"]]["y"] + r["boxes"][s["id"]]["h"] / 2) for s in r["spec"]["steps"]}
        assert len(ys) == 1 and not r["notes"], (scale, ys, r["notes"])              # one row, nothing to say
        assert "sc-return" not in r["svg"]
        xs = [r["boxes"][s["id"]] for s in r["spec"]["steps"]]
        assert all(a["x"] + a["w"] < b["x"] for a, b in zip(xs, xs[1:]))
        assert all(b["x"] >= 0 and b["x"] + b["w"] <= r["w_pt"] for b in r["boxes"].values())
    # type is set smaller only down to the floor: a chain that cannot be one row wraps, and a note says so
    long = {"kind": "experiment", "size": {"preset": "science_single", "scale": 1.6}, "steps": [
        {"label": f"Dissociation step {i}", "glyph": "tube"} for i in range(6)]}
    r = render(long, style)
    _ok_at(r, 1.6)
    assert "sc-return" in r["svg"] and any("one row" in n and "size.scale" in n for n in r["notes"])
    sizes = {float(z) for z in re.findall(r'font-size="([\d.]+)"', render(_scaled(spec, preset, 1.6), style)["svg"])}
    from benchanalyst.schematics import styles
    assert min(sizes) >= styles.get(style).small_size * .7


@pytest.mark.parametrize("style", ["cell", "nature", "science"])
def test_event_sides_icon_sizes_devices_and_fitted_phase_labels(style):
    stages = ["zygote", "morula", "late_blastocyst", "egg_cylinder", "gastrula"]
    spec = {"kind": "experiment", "timeline": {"unit": "day", "phases": [
        {"t": 0, "t_end": 1, "label": "Medium A+inhibitor"},
        {"t": 1, "t_end": 2, "label": "Wnt medium, low serum, no feeders"},
        {"t": 2, "t_end": 4, "label": "B"}],
        "events": [{"t": 0, "t_end": 2, "label": "Static culture", "glyph": "well_plate"},
                   {"t": 2, "t_end": 4, "label": "Roller culture", "glyph": "incubator", "size": 1.4},
                   {"t": 1, "t_end": 3, "label": "Wnt on", "side": "above"},
                   {"t": 3, "t_end": 4, "label": "Wash"},
                   {"t": 0, "label": "Seed", "side": "above"},
                   {"t": 5, "label": "Fix", "side": "below"}]
        + [{"t": i, "label": f"E{i + 3}.5", "glyph": g, "side": "below", "size": 1 + .5 * i}
           for i, g in enumerate(stages)]}}
    s, notes = P.normalize(dict(spec))
    ev = {e["label"]: e for e in s["timeline"]["events"]}
    assert ev["E7.5"]["size"] == 3.0 and "size" not in ev["E3.5"] and ev["E4.5"]["side"] == "below" and not notes
    for scale in (.8, 1.0, 1.3, 1.6):
        r = render(_scaled(spec, "double", scale), style)
        _ok_at(r, scale)
        b, axis = r["boxes"], r["boxes"]["timeline-axis"]
        ay = axis["y"] + axis["h"] / 2
        icons = [b[ev[f"E{i + 3}.5"]["id"]] for i in range(5)]
        assert all(i_["y"] > ay for i_ in icons) and b[ev["Fix"]["id"]]["y"] > ay             # asked below: under
        assert b[ev["Seed"]["id"]]["y"] < ay
        assert [round(i_["h"], 1) for i_ in icons] == sorted(round(i_["h"], 1) for i_ in icons)   # they grow
        assert icons[-1]["h"] > 1.5 * icons[0]["h"]
        assert all(p["x"] + p["w"] <= q["x"] + .5 for p, q in zip(icons, icons[1:]))          # and do not touch
        for name in ("Static culture", "Roller culture", "Wnt on"):                           # periods over the axis
            assert b[ev[name]["id"]]["y"] + b[ev[name]["id"]]["h"] <= ay + .5, name
        assert b[ev["Wash"]["id"]]["y"] > ay                                                  # a plain period: under
        assert r["svg"].count("sc-device") == 2 and 'data-glyph="incubator"' in r["svg"]
        # the phase labels: whole, inside the chevron or set over or under it
        where = dict(re.findall(r'data-label="([^"]*)" data-label-at="(\w+)"', r["svg"]))
        assert where["B"] == "in" and (scale < 1.3 or where["Wnt medium, low serum, no feeders"] != "in")
        names = re.findall(r'<text[^>]*id="lbl-(?:medium|wnt-medium)[^"]*"[^>]*>([^<]*)<', r["svg"])
        assert sorted(names) == ["Medium A+inhibitor", "Wnt medium, low serum, no feeders"]     # never cut
    assert '"size"? 0.5-5' in P.guide("experiment")


def test_title_heading_sits_beside_the_letter_and_parts_take_letters():
    wf = {"kind": "experiment", "title": "Two-choice assay", "show_title": True, "letter": "A",
          "steps": [{"label": "Load", "glyph": "tube"}, {"label": "Image", "glyph": "microscope"}]}
    for style in ("cell", "nature", "science"):
        for scale in (.8, 1.0, 1.3, 1.6):
            r = render(_scaled(wf, "single", scale), style)
            _ok_at(r, scale)
            t = re.search(r'<text[^>]*id="title-text"[^>]*>', r["svg"]).group(0)
            L = re.search(r'<text[^>]*id="panel-letter-text"[^>]*>', r["svg"]).group(0)
            tx, ty, lx, ly = (float(re.search(rf' {a}="([\d.]+)"', s_).group(1)) for s_ in (t, L) for a in "xy")
            lb = r["boxes"]["panel-letter"]
            assert ty == ly and tx > lb["x"] + lb["w"]                       # one line: the letter, then the title
            assert float(re.search(r'font-size="([\d.]+)"', t).group(1)) <= float(
                re.search(r'font-size="([\d.]+)"', L).group(1))
            assert ("font-weight" in t) == (style != "nature")
            assert min(b["y"] for i, b in r["boxes"].items() if i != "panel-letter") >= lb["y"] + lb["h"] - .5
        plain = render(dict(wf, letter=""), style)
        _ok(plain)
        assert 'id="title-text"' in plain["svg"]
    # a second letter: the timeline of a figure whose first part is a workflow, a subject, or another timeline
    tl = {"unit": "day", "letter": "b", "events": [{"t": 0, "label": "Dose"}, {"t": 7, "label": "Harvest"}]}
    for extra in ({"steps": wf["steps"], "workflow_at": "left"}, {"steps": wf["steps"], "workflow_at": "above"},
                  {"subjects": {"label": "Receptor", "parts": ["Binder", {"label": "TM", "membrane": True}]}}):
        for scale in (.8, 1.0, 1.3, 1.6):
            r = render(_scaled(dict(kind="experiment", letter="a", timeline=tl, **extra), "double", scale), "nature")
            _ok_at(r, scale)
            a, b2 = r["boxes"]["panel-letter"], r["boxes"]["timeline-letter"]
            assert r["spec"]["timeline"]["letter"] == "b" and b2["label"] == "b"
            if extra.get("workflow_at") == "above":
                assert b2["y"] > a["y"] + a["h"] and b2["x"] == a["x"]          # under the workflow, at the left
            else:
                assert abs(b2["y"] - a["y"]) < .5 and b2["x"] > a["x"] + 20     # the same line, further right
            others = [v for i, v in r["boxes"].items() if i not in ("timeline-letter", "panel-letter")]
            assert not any(v["x"] < b2["x"] + b2["w"] and b2["x"] < v["x"] + v["w"] and v["y"] < b2["y"] + b2["h"] - 1
                           and b2["y"] < v["y"] + v["h"] for v in others if v["kind"] != "axis")
    two = {"kind": "experiment", "letter": "a", "timelines": [dict(tl, letter="", title="Study 1"),
                                                             dict(tl, title="Study 2")]}
    r = render(two, "science")
    _ok(r)
    assert r["boxes"]["study-2-letter"]["y"] > r["boxes"]["study-1-title"]["y"] + 10
    assert '"letter": "b"' in P.guide("experiment") and '"show_title"' in P.guide("experiment")


def test_brackets_nest_keep_to_their_steps_and_headings_use_free_width():
    spec = {"kind": "experiment", "size": "single", "steps": [
        {"id": "a", "label": "Lyse", "glyph": "tube"}, {"id": "b", "label": "Bind", "glyph": "culture_tube"},
        {"id": "c", "label": "Wash", "glyph": "culture_tube"}, {"id": "d", "label": "Run", "glyph": "gel"}],
        "brackets": [{"steps": ["a", "b", "c"], "label": "% recovered"}, {"steps": ["b", "c"], "label": "% bound"},
                     {"steps": ["d"], "label": "Readout"}]}
    for style in ("cell", "nature", "science"):
        for scale in (.8, 1.0, 1.3, 1.6):
            r = render(dict(spec, size={"preset": "single", "scale": scale}), style)
            _ok_at(r, scale)
            b = r["boxes"]
            outer, inner, lone = b["bracket1"], b["bracket2"], b["bracket3"]
            assert inner["y"] + inner["h"] <= outer["y"] + 1.5                  # the inner one nearer the steps
            assert outer["x"] <= inner["x"] and inner["x"] + inner["w"] <= outer["x"] + outer["w"] + .5
            assert abs(lone["y"] - inner["y"]) < 1                              # nothing under it: next to its step
            assert abs(inner["x"] - b["b"]["x"]) < 1 and abs(inner["x"] + inner["w"] - b["c"]["x"] - b["c"]["w"]) < 1
            assert r["h_pt"] >= outer["y"] + outer["h"]
    wf = {"kind": "experiment", "headings": "plain", "size": "double", "steps": [
        {"label": "", "glyph": "erlenmeyer"}, {"label": "Affinity beads", "glyph": "culture_tube"},
        {"label": "Anion exchange or heparin beads", "glyph": "culture_tube"},
        {"label": "", "glyph": "column", "detail": "size-exclusion chromatography"},
        {"label": "Gel", "glyph": "gel"}], "brackets": [{"steps": ["affinity-beads", "anion-exchange-or-heparin-beads"],
                                                         "label": "Two steps"}]}
    for style in ("nature", "science"):
        r = render(wf, style)
        _ok(r)
        b = r["boxes"]
        runs = [float(x1) - float(x0) for x0, x1 in re.findall(
            r'class="sc-el sc-flow" data-kind="flow"><path d="M([\d.]+),[\d.]+ L([\d.]+),', r["svg"])]
        assert len(runs) == 4 and max(runs) - min(runs) < .1                    # even, whatever a step says
        ends = [float(x) for x in re.findall(
            r'class="sc-el sc-flow" data-kind="flow"><path d="M[\d.]+,[\d.]+ L([\d.]+),', r["svg"])]
        col, gel = (b[r["spec"]["steps"][i]["id"]] for i in (3, 4))
        assert col["x"] - ends[2] < gel["w"] / 2 and gel["x"] - ends[3] < 8     # no gap opens before the column
        long = re.search(r'<text[^>]*id="lbl-anion-exchange-or-heparin-beads".*?</text>', r["svg"], re.S).group(0)
        assert long.count("<tspan") <= 2 and "-<" not in long                   # uses the room beside it, no hyphen
        br = b["bracket1"]
        last = b["anion-exchange-or-heparin-beads"]
        assert br["x"] + br["w"] <= last["x"] + last["w"] + .5                  # ends at the last step it names


def test_line_icons_hold_the_line_manner_in_every_glyph():
    from benchanalyst.schematics import glyphs as G
    names = [n for n in G.GLYPHS if n not in ("up", "down")]
    for style in ("cell", "science"):
        for i in range(0, len(names), 12):
            spec = {"kind": "experiment", "icons": "line", "size": "double",
                    "steps": [{"label": n, "glyph": n} for n in names[i:i + 12]]}
            r = render(spec, style)
            assert not r["problems"]
            for g in re.findall(r'<g class="sc-el sc-glyph-.*?</g>', r["svg"], re.S):
                for attr, v in re.findall(r'\b(fill|stroke)="(#[0-9A-Fa-f]{6}|url[^"]*)"', g):
                    assert v.startswith("#"), (attr, v)
                    rgb = [int(v[j:j + 2], 16) for j in (1, 3, 5)]
                    assert max(rgb) - min(rgb) <= 24, (attr, v, g[:80])           # ink, white or a grey: no colour


# ---------------------------------------------------------------- an apparatus as a plan, clustered doses, poses
MAZE = {"kind": "experiment", "title": "Choice assay", "chambers": [
    {"id": "tank", "label": "Home tank", "w": 3.2, "h": 2.2, "contains": {"glyph": "zebrafish_larva", "count": 18}},
    {"id": "a1", "label": "Test arm", "w": 1.5, "h": 0.6, "contains": {"glyph": "zebrafish_larva", "count": 5}},
    {"id": "a2", "label": "", "w": 1.5, "h": 0.6, "contains": {"glyph": "zebrafish_larva", "count": 1}},
    {"id": "gate1", "label": "Gate", "w": 0.5, "h": 0.3, "label_side": "below"},
    {"id": "gate2", "w": 0.5, "h": 0.3},
    {"id": "c1", "label": "Cue 1", "w": 0.8, "h": 0.6}, {"id": "c2", "label": "Cue 2", "w": 0.8, "h": 0.6}],
    "channels": [{"to": "tank", "label": "Start", "arrow": "none"},
                 {"from": "tank", "to": "a1"}, {"from": "tank", "to": "a2"},
                 {"from": "a1", "to": "gate1", "length": 0.15}, {"from": "a2", "to": "gate2", "length": 0.15},
                 {"from": "gate1", "to": "c1", "length": 0.15}, {"from": "gate2", "to": "c2", "length": 0.15},
                 {"from": ["c1", "c2"], "label": "Fresh\nwater", "arrow": "in", "length": 0.3}],
    "spans": [{"from": "a2", "to": "gate2", "label": "% Attracted"},
              {"from": "tank", "to": "gate2", "label": "% Active"}]}


@pytest.mark.parametrize("style", ["cell", "nature", "science", "line"])
def test_an_apparatus_is_one_outline_plan_with_things_inside(style):
    r = render(dict(MAZE, size={"preset": "double"}), style)
    _ok(r)
    assert r["spec"]["arrangement"] == "apparatus" and not r["notes"]
    b, svg = r["boxes"], r["svg"]
    assert all(b[c["id"]]["kind"] == "chamber" for c in MAZE["chambers"])
    assert 'id="apparatus-outline"' in svg and svg.count('class="sc-el sc-chamber"') == 7
    assert svg.count("sc-el sc-channel") == 8 and svg.count('class="sc-el sc-span"') == 2
    tank, a1, a2 = b["tank"], b["a1"], b["a2"]
    assert a1["y"] + a1["h"] < a2["y"] and a1["x"] == a2["x"] > tank["x"] + tank["w"]      # two parallel arms
    assert tank["y"] < a1["y"] and a2["y"] + a2["h"] < tank["y"] + tank["h"]              # that open from its wall
    assert abs(tank["w"] / tank["h"] - 3.2 / 2.2) < .01                                   # sizes as given
    assert svg.count("sc-glyph-zebrafish_larva") == 18 + 5 + 1                            # scattered inside
    assert svg == render(dict(MAZE, size={"preset": "double"}), style)["svg"]             # and the same every time
    assert b["span1"]["y"] > a2["y"] + a2["h"] and b["span2"]["y"] > tank["y"] + tank["h"]   # each under what it spans
    assert b["span1"]["y"] < b["span2"]["y"] and b["span2"]["w"] > b["span1"]["w"]
    assert 'marker-start' in re.search(r'<g id="span1".*?</g>', svg, re.S).group(0)
    assert render(r["spec"], style)["spec"] == r["spec"]


def test_a_plan_keeps_on_the_page_at_any_scale_and_other_devices_come_out_of_the_same_fields():
    for preset in ("single", "double", "cell_single"):
        for scale in (.6, .8, 1.0, 1.3, 1.6):
            r = render(dict(MAZE, size={"preset": preset, "scale": scale}), "cell")
            assert not r["problems"]
            assert not [c for c in r["checks"] if c["level"] != "ok" and c["id"] != "text_size"], (preset, scale)
            assert all(v["x"] >= -.5 and v["x"] + v["w"] <= r["w_pt"] + .5 for v in r["boxes"].values())
    box = {"kind": "experiment", "arrangement": "apparatus", "chambers": [
        {"id": "p", "label": "Paired side", "w": 2.4, "h": 1.8, "color": "#E8A33D",
         "contains": {"glyph": "mouse", "count": 1}}, {"id": "q", "label": "Unpaired side", "w": 2.4, "h": 1.8}],
        "channels": [{"from": "p", "to": "q", "length": 0, "w": 0.5, "label": "Door"}],
        "spans": [{"from": "p", "to": "p", "label": "Time on side"}]}
    r = render(box, "cell")
    _ok(r)
    p, q = r["boxes"]["p"], r["boxes"]["q"]
    assert abs(p["x"] + p["w"] - q["x"]) < 2 and 'id="lbl-channel1"' in r["svg"]          # one wall, with a door
    flow = {"kind": "experiment", "chambers": [{"id": "res", "label": "Reservoir", "w": 1, "h": 1.4, "shape": "round"},
                                               {"id": "cell", "label": "Imaging chamber", "w": 3.2, "h": 0.8,
                                                "contains": {"glyph": "bacterium", "count": 12}},
                                               {"id": "waste", "label": "Waste", "w": 1, "h": 1.4}],
            "channels": [{"from": "res", "to": "cell", "label": "Medium"}, {"from": "cell", "to": "waste"},
                         {"to": "cell", "side": "above", "label": "Dye pulse"}, {"from": "waste", "label": "Vacuum"},
                         {"from": "nowhere", "to": "elsewhere"}]}
    r = render(flow, "science")
    _ok(r)
    assert any("channels[4]" in n for n in r["notes"]) and len(r["spec"]["channels"]) == 4
    assert r["boxes"]["channel3"]["y"] < r["boxes"]["cell"]["y"]                          # an inlet from above
    assert render(r["spec"], "science")["spec"] == r["spec"]
    assert P.validate(P.normalize({"kind": "experiment", "arrangement": "apparatus"})[0])  # no chambers: said


DOSES = {"kind": "experiment", "lanes": True, "timelines": [
    {"title": "Study 1", "unit": "week", "label_format": "{t}", "axis_label": "Week", "ticks": [0, 7, 79],
     "groups": [{"id": "g1", "label": "Group 1", "detail": "Wnt agonist 25-100 µg/kg (n=5)", "color": "#1F45D8"},
                {"id": "g2", "label": "Group 2", "detail": "Vehicle (n=5)", "color": "#C1272D"}],
     "events": [{"t": 0, "label": "Infection"}, {"t": 64, "label": "Treatment"}]
     + [{"t": 64 + i, "groups": ["g1"], "marker": "up", "inside": d} for i, d in enumerate(["25", "25", "50", "100"])]
     + [{"t": 64 + i, "groups": ["g2"], "marker": "up"} for i in range(4)]},
    {"title": "Study 2", "unit": "week", "label_format": "{t}", "axis_label": "Week", "ticks": [0, 8, 77],
     "groups": [{"id": "h1", "label": "Group 1", "detail": "Agonist + antibody (n=8)", "color": "#1F45D8"}],
     "events": [{"t": 60 + i, "groups": ["h1"], "marker": "up", "inside": d} for i, d in enumerate(["25", "50", "75"])]
     + [{"t": 61, "groups": ["h1"], "marker": "down", "color": "#555555"}]}]}


@pytest.mark.parametrize("style", ["science", "nature"])
def test_a_dose_series_stands_close_with_its_doses_inside_the_marks(style):
    for scale in (.8, 1.0, 1.3):
        r = render(dict(DOSES, size={"preset": "double", "scale": scale}), style)
        _ok(r)                                                                            # type 5 pt or more at .8
        svg = r["svg"]
        ev = re.findall(r'<g id="ev\d+(?:-\d+)?-g1" class="sc-el sc-event".*?<path d="M([\d.]+),', svg)
        xs = sorted(float(x) for x in ev)
        steps = [b_ - a_ for a_, b_ in zip(xs, xs[1:])]
        axis = r["boxes"]["study-1-axis"]
        assert len(xs) == 4 and max(steps) - min(steps) < .5 and max(steps) < .12 * axis["w"]   # tight, evenly
        assert xs[0] > axis["x"] + .3 * axis["w"]                                         # clear of the lane's words
        doses = re.findall(r'font-weight="bold">(\d+)</text>', svg)
        assert doses.count("25") == 3 and "100" in doses                                 # set inside the triangles
        assert r["boxes"]["study-1-axis"]["x"] == r["boxes"]["study-2-axis"]["x"]         # one left edge
        lane = r["boxes"]["g1-lane"]
        assert lane["h"] < 3 * 7 * 1.3 and 'data-kind="lane"' in svg                      # a thin box
    assert render(r["spec"], style)["spec"] == r["spec"]
    small = render(dict(DOSES, size={"preset": "science_single", "scale": 1.6}), style)
    assert any("group rows" in n for n in small["notes"]) and small["spec"]["size"].get("scale", 1) < 1.6


def test_a_pose_and_a_colour_reach_every_drawing_of_an_experiment():
    def one(**kw):
        spec = {"kind": "experiment", "subjects": {"glyph": "zebrafish", "label": "Larvae", "n": "n = 12", **kw},
                "steps": [{"id": "grow", "label": "Culture", "glyph": "shake_flask", **kw},
                          {"id": "spin", "label": "Lyse", "glyph": "tube_round", "detail": "(n = 38)"}],
                "readouts": [{"id": "img", "label": "Imaging", "glyph": "micrograph", **kw}]}
        r = render(spec, "nature")
        _ok(r)
        return r
    plain, posed = one(), one(pose={"cap": "#E0772B", "medium": "#F2A3A0", "colors": ["green"], "tilt": True})
    cut = {i: re.search(rf'<g id="{i}" class="sc-el.*?</g></g>', r_["svg"], re.S).group(0)
           for i in ("grow", "img") for r_ in (plain,)}
    for i in ("grow", "img"):
        assert re.search(rf'<g id="{i}" class="sc-el.*?</g></g>', posed["svg"], re.S).group(0) != cut[i]
    assert posed["spec"]["steps"][0]["pose"]["cap"] == "#E0772B" and "pose" in posed["spec"]["readouts"][0]
    assert "#E0772B" in posed["svg"] and "#E0772B" not in plain["svg"]
    tinted = one(color="#7B2D8E")
    assert tinted["svg"].count("#7B2D8E") > plain["svg"].count("#7B2D8E")
    assert plain["svg"].count('<tspan font-style="italic">n</tspan>') == 2               # n = 12 and (n = 38)
    tl = {"kind": "experiment", "timeline": {"unit": "day", "grow": True, "axis": {"weight": "bold"}, "events": [
        {"t": i, "label": f"E{i}", "glyph": g, "side": "below", **({"pose": {"inner": "#C0392B"}} if i == 1 else {})}
        for i, g in enumerate(["zygote", "morula", "late_blastocyst", "egg_cylinder", "gastrula"])]}}
    r = render(tl, "cell")
    _ok(r)
    hs = [r["boxes"][e["id"]]["h"] for e in r["spec"]["timeline"]["events"]]
    assert hs == sorted(hs) and hs[-1] > 1.6 * hs[0]                                      # stages that grow
    assert "#C0392B" in r["svg"] and r["spec"]["timeline"]["grow"] == 2.2
    thin = render({"kind": "experiment", "timeline": dict(tl["timeline"], axis={})}, "cell")
    assert 'id="timeline-axis"' in r["svg"] and r["svg"] != thin["svg"]
    assert render(r["spec"], "cell")["spec"] == r["spec"] and render(posed["spec"], "nature")["spec"] == posed["spec"]


def test_headings_wrap_least_words_alone_wrap_and_a_bracket_spans_one_step():
    spec = {"kind": "experiment", "headings": "plain", "size": {"preset": "double", "scale": 1.2},
            "sources": [{"label": "Reporter", "glyph": "plasmid"}, {"label": "Driver", "glyph": "plasmid"}],
            "steps": [{"label": "", "glyph": "shake_flask", "join": "bracket"},
                      {"id": "a", "label": "Nickel beads", "glyph": "tube_round"},
                      {"id": "b", "label": "Anti-tag or streptavidin XT beads", "glyph": "tube_round"},
                      {"label": "", "glyph": "column", "detail": "size exclusion"},
                      {"label": "Gel", "glyph": "gel"}]}
    r = render(spec, "nature")
    _ok(r)
    long = re.search(r'<text[^>]*id="lbl-b".*?</text>', r["svg"], re.S).group(0)
    assert long.count("<tspan") == 2                                                      # two lines, not three
    one = {"kind": "experiment", "size": {"preset": "cell_single"}, "subjects": {"glyph": "fly", "label": "Start"},
           "steps": [{"id": "box", "label": "Arena", "glyph": "cage"}, {"id": "t", "label": "Trap", "glyph": "tube"},
                     {"id": "air", "label": "Filtered humid air + odour", "glyph": "none"}],
           "brackets": [{"steps": ["t"], "label": "% Caught", "side": "below"}]}
    r = render(one, "cell")
    _ok(r)                                                                                # nothing past the page edge
    assert re.search(r'<text[^>]*id="lbl-air".*?</text>', r["svg"], re.S).group(0).count("<tspan") >= 2
    assert r["boxes"]["bracket1"]["w"] >= r["boxes"]["t"]["w"] and r["boxes"]["bracket1"]["w"] >= 14
    big = {"kind": "experiment", "steps": [{"label": "Infect", "glyph": "none"},
                                           {"id": "pic", "label": "Stain and image", "glyph": "micrograph_pair",
                                            "size": 1.9, "pose": {"labels": ["mock", "virus"]}}]}
    r = render(big, "science")
    r1 = render({**big, "steps": [big["steps"][0], dict(big["steps"][1], size=1)]}, "science")
    _ok(r)
    assert r["boxes"]["pic"]["h"] > 1.6 * r1["boxes"]["pic"]["h"] and r["spec"]["steps"][1]["size"] == 1.9


def test_a_wide_workflow_steps_its_scale_down_instead_of_leaving_the_page():
    arms = {"kind": "experiment", "subjects": {"glyph": "zebrafish", "label": "Start"}, "steps": [
        {"id": "box", "label": "Tank", "glyph": "cage", "branches": [
            [{"label": "Reporter line", "glyph": "tube"}, {"label": "Imaging", "glyph": "microscope"}],
            [{"label": "Control line", "glyph": "tube"}, {"label": "Imaging", "glyph": "microscope"}]]},
        {"label": "Clock genes", "detail": "by qPCR", "glyph": "none", "join": "bus"}]}
    for preset in ("single", "cell_single"):
        r = render(dict(arms, size={"preset": preset, "scale": 1.6}), "cell")
        assert not r["problems"] and any("branching workflow" in n for n in r["notes"])
        assert all(v["x"] >= -.5 and v["x"] + v["w"] <= r["w_pt"] + .5 for v in r["boxes"].values())
        assert not [c for c in r["checks"] if c["id"] == "page_edge"]
    feed = {"kind": "experiment",
            "steps": [{"label": "Dissociate", "glyph": "tube"}, {"label": "Sort", "glyph": "sorter"}],
            "timeline": {"unit": "day", "events": [{"t": 0, "label": "Inject"}, {"t": 7, "label": "Image"}]}}
    for scale in (1.0, 1.6):
        r = render(dict(feed, size={"preset": "double", "scale": scale}), "nature")
        _ok(r)
        st_, ax = r["boxes"][r["spec"]["steps"][-1]["id"]], r["boxes"]["timeline-axis"]
        assert st_["x"] + st_["w"] < ax["x"]                                              # beside it at any scale asked
    assert any("beside its timeline" in n for n in r["notes"])


# ---- round 6: names under sources, drawings and stages in a step, part shapes, timeline manner, plan contents
def _txt(r, eid):
    return re.search(rf'<text[^>]*id="{eid}".*?</text>', r["svg"], re.S).group(0)


def _size_of(r, eid):
    return float(re.search(r'font-size="([\d.]+)"', _txt(r, eid)).group(1))


def _inside(r, pad=.5):
    return all(v["x"] >= -pad and v["x"] + v["w"] <= r["w_pt"] + pad for v in r["boxes"].values())


SRC = {"kind": "experiment", "size": {"preset": "double"}, "headings": "plain",
       "sources": [{"id": "p1", "label": "Reporter", "glyph": "plasmid", "label_side": "below", "weight": "bold"},
                   {"id": "p2", "label": "Wnt3a", "glyph": "plasmid", "label_side": "under", "weight": "heavy"}],
       "steps": [{"id": "cells", "label": "", "glyph": "flask", "arrow": "HEK293", "join": "bracket"},
                 {"id": "beads", "label": "Affinity beads", "glyph": "tube_round"},
                 {"id": "col", "label": "Size exclusion", "glyph": "column", "label_side": "below"},
                 {"id": "gel", "label": "Gel", "glyph": "gel", "weight": "bold"}]}


def test_a_source_is_named_under_its_icon_in_bold_and_arrow_words_are_label_size():
    s, notes = P.normalize(SRC)
    assert not notes and [x.get("label_side") for x in s["steps"][:2]] == ["below", "below"]
    assert s["steps"][0]["weight"] == "bold" and s["steps"][4]["label_side"] == "below"
    for style in ("nature", "cell", "science"):
        r = render(SRC, style)
        _ok(r)
        b = r["boxes"]["p1"]
        m = re.search(r'id="lbl-p1" x="([\d.]+)" y="([\d.]+)"', r["svg"])
        assert float(m.group(2)) > b["y"] + b["h"] and abs(float(m.group(1)) - b["x"] - b["w"] / 2) < 1   # under it
        assert 'font-weight="bold"' in _txt(r, "lbl-p1") and 'font-weight="bold"' in _txt(r, "lbl-gel")
        y = {i: float(re.search(rf'id="lbl-{i}" x="[\d.]+" y="([\d.]+)"', r["svg"]).group(1)) for i in ("beads", "col")}
        assert y["col"] > r["boxes"]["col"]["y"] + r["boxes"]["col"]["h"] > r["boxes"]["beads"]["y"] > y["beads"]
    r = render(SRC, "nature")                      # the plain manner: the words on an arrow at the label size
    assert _size_of(r, "lbl-cells-arrow") == _size_of(r, "lbl-beads")
    assert _size_of(render(dict(SRC, arrow_labels="small"), "nature"), "lbl-cells-arrow") < _size_of(r, "lbl-beads")
    assert _size_of(render(dict(SRC, arrow_labels="label"), "cell"), "lbl-cells-arrow") == \
        _size_of(render(SRC, "cell"), "lbl-beads")
    _, notes = P.normalize(dict(SRC, steps=[dict(SRC["steps"][1], label_side="sideways", weight="thin")]))
    assert any("label_side" in n for n in notes) and any("weight" in n for n in notes)
    big = dict(SRC, sources=[{"id": "p1", "label": "Fin clip", "detail": "(n = 12)", "glyph": "zebrafish", "size": 1.5},
                             {"id": "p2", "label": "Blood", "glyph": "blood_cells"}])
    r = render(big, "nature")                      # an input drawn larger beside its name does not touch it
    _ok(r)
    one = render(dict(big, sources=[dict(big["sources"][0], size=1), big["sources"][1]]), "nature")
    assert r["boxes"]["p1"]["w"] > one["boxes"]["p1"]["w"] + 3        # the column is as much wider as the drawing
    grp = {"id": "both", "over": ["p1", "p2"], "label": "Cotransfection", "side": "above"}
    with_line, bare = (render(dict(SRC, brackets=[dict(grp, **kw)]), "nature") for kw in ({}, {"line": False}))
    _ok(bare)                                      # a group named without a line: the words alone
    one_g = [re.search(r'<g id="both".*?</g>', x["svg"], re.S).group(0) for x in (with_line, bare)]
    assert "<path" in one_g[0] and "<path" not in one_g[1] and "Cotransfection" in one_g[1]
    assert bare["spec"]["brackets"][0]["line"] is False and "line" not in with_line["spec"]["brackets"][0]
    assert render(bare["spec"], "nature")["spec"] == bare["spec"]


def test_several_drawings_stand_side_by_side_in_one_step():
    spec = {"kind": "experiment", "steps": [
        {"label": "Sort", "glyph": "sorter"},
        {"id": "seq", "label": "Sequencing", "detail": "20x per colony",
         "glyphs": [{"glyph": "dna", "color": "#D9434E", "size": 0.8, "label": "DNA"}, {"glyph": "reads"}]}]}
    s, notes = P.normalize(spec)
    assert not notes and s["steps"][1]["glyph"] == "dna" and [g["glyph"] for g in s["steps"][1]["glyphs"]] == [
        "dna", "reads"]
    for style in ("nature", "cell", "line"):
        r = render(spec, style)
        _ok(r)
        a, b, whole = r["boxes"]["seq-g1"], r["boxes"]["seq-g2"], r["boxes"]["seq"]
        assert a["x"] + a["w"] <= b["x"] and whole["x"] - .5 <= a["x"]
        assert b["x"] + b["w"] <= whole["x"] + whole["w"] + .5
        assert 'id="seq-g1" class="sc-el sc-step-drawing"' in r["svg"] and 'id="lbl-seq-g1"' in r["svg"]
    assert render(r["spec"], "line")["spec"] == r["spec"]


STAGES = {"kind": "experiment", "size": {"preset": "double"}, "numbering": "circle", "heading_style": "bold italic",
          "steps": [
              {"id": "split", "label": "Divide the clutch", "chain": [
                  {"id": "all", "label": "All\n(240)", "glyph": "none", "shape": "circle", "weight": "bold"}],
               "branches": [
                   [{"id": "train", "label": "Image the reporter line", "chain": [
                       {"id": "tr", "label": "Reporter\n(200)", "shape": "circle"},
                       {"id": "m1", "glyph": "microscope", "detail": "(day 1)"},
                       {"id": "m2", "glyph": "microscope", "detail": "(day 3)"},
                       {"id": "pl", "glyph": "scatter_plot", "label": "Compare:", "label_side": "above"}]}],
                   [{"id": "test", "label": "Image the wild type", "chain": [
                       {"id": "te", "label": "Wild type\n(40)", "shape": "circle"},
                       {"id": "m3", "glyph": "microscope"}, {"id": "p2", "glyph": "scatter_plot"}]}]]},
              {"id": "last", "label": "Score every embryo for the clock phase", "arrow": False, "chain": [
                  {"id": "net", "glyph": "neural_net"},
                  {"id": "lib", "label": "Scores\n(240)", "shape": "circle", "size": 1.5}]}]}


def test_a_stage_is_a_row_of_small_steps_under_one_number_and_arms_stack_as_stages():
    s, notes = P.normalize(STAGES)
    assert not notes and [len(x.get("chain") or []) for x in s["steps"]] == [1, 4, 3, 2]
    assert s["steps"][3]["linked"] is False and s["heading_style"] == "bold italic"
    assert s["steps"][1]["chain"][0]["shape"] == "circle" and s["steps"][1]["chain"][0]["glyph"] == ""
    for style in ("science", "nature", "cell"):
        r = render(STAGES, style)
        _ok(r)
        b = r["boxes"]
        assert r["svg"].count('class="sc-el sc-step sc-stage"') == 4
        assert r["svg"].count('class="sc-el sc-step sc-substep"') == 10
        row = [b[i] for i in ("tr", "m1", "m2", "pl")]             # one row, left to right, joined by thin arrows
        assert all(p["x"] + p["w"] < q["x"] for p, q in zip(row, row[1:]))
        mid = [p["y"] + p["h"] / 2 for p in row]
        assert max(mid) - min(mid) < 1 and all(f'id="{i}-arrow" class="sc-el sc-flow sc-subflow"' in r["svg"]
                                               for i in ("m1", "m2", "pl"))
        assert b["te"]["y"] > b["tr"]["y"] + b["tr"]["h"]          # the second arm under the first
        assert b["train"]["y"] + b["train"]["h"] <= b["tr"]["y"] + .5      # its heading over its row
        assert abs(b["train"]["x"] - b["test"]["x"]) < 1            # the stacked rows start on one line
        assert b["net"]["x"] > b["pl"]["x"] + b["pl"]["w"]         # the last stage at the right
        assert 'id="train-arrow"' in r["svg"] and 'id="last-arrow"' not in r["svg"]       # "arrow": false
        assert 'font-style="italic"' in _txt(r, "lbl-train") and 'font-weight="bold"' in _txt(r, "lbl-train")
        assert r["svg"].count('class="sc-outline"') == 4            # words in circles
        again = render(r["spec"], style)
        assert again["spec"] == r["spec"] and again["svg"] == r["svg"]
    r = render(STAGES, "science")                  # four numbers for four stages, none on the small steps
    nums = re.findall(r'<circle[^>]*/><text[^>]*>(\d)</text>', r["svg"])
    assert nums == ["1", "2", "3", "4"]
    for scale in (.8, 1.3, 1.6):
        r = render(dict(STAGES, size={"preset": "double", "scale": scale}), "science")
        assert not r["problems"] and _inside(r)
    plain = {"kind": "experiment", "steps": [{"label": "Dissect", "glyph": "scissors"},
                                             {"id": "st", "label": "Image", "number": "2a", "chain": [
                                                 {"glyph": "microscope"}, {"glyph": "line_plot", "arrow": "fit"}]}]}
    r = render(plain, "cell")                      # a stage in a plain chain; a number of its own
    _ok(r)
    assert ">2a<" in r["svg"] and 'id="st-2-arrow"' in r["svg"] and "lbl-st-2-arrow" in r["svg"]
    _, notes = P.normalize({"kind": "experiment", "steps": [{"label": "Mix", "glyph": "tube", "shape": "star"}],
                            "heading_style": "wavy", "arrow_labels": "huge"})
    assert sum(k in " ".join(notes) for k in ("shape", "heading_style", "arrow_labels")) == 3


def test_a_part_takes_a_shape_an_element_or_an_outline_and_says_what_it_does_not_know():
    spec = {"kind": "experiment", "subjects": {"label": "", "arrow": False, "parts": [
        {"label": "Binder", "color": "#2AA7C9", "shape": "pair", "fill": False},
        {"label": "TM", "color": "#E9A03B", "membrane": True, "fill": False},
        {"label": "Signal", "color": "#9B6BC8", "shape": "oval"},
        {"label": "Tag", "glyph": "phospho"}]},
        "timeline": {"unit": "day", "events": [{"t": 0, "label": "Inject"}, {"t": 7, "label": "Image"}]}}
    s, notes = P.normalize(spec)
    ps = s["subjects"]["parts"]
    assert not notes and ps[0]["shape"] == "pair" and ps[0]["fill"] is False and ps[3]["glyph"] == "phospho"
    for style in ("nature", "cell", "line"):
        r = render(spec, style)
        _ok(r)
        g = re.search(r'<g id="binder".*?</g>', r["svg"], re.S).group(0)
        assert g.count("<rect") == 2 and 'class="sc-linker"' in g           # two lobes and their looped linker
        if style != "line":
            assert g.count('stroke="#2AA7C9"') == 2 and g.count(f'fill="{"#FFFFFF"}"') == 2      # outline only
        assert "<ellipse" in re.search(r'<g id="signal".*?</g>', r["svg"], re.S).group(0)
        assert 'data-glyph="phospho"' in re.search(r'<g id="tag".*?</g></g>', r["svg"], re.S).group(0)
        assert render(r["spec"], style)["spec"] == r["spec"]
    _, notes = P.normalize({"kind": "experiment", "subjects": {"parts": [
        {"label": "Binder", "shape": "spiral"}, {"label": "Hinge", "glyph": "scfv_pair"}, {"label": "X", "size": 3}]}})
    assert any("shape" in n and "spiral" in n for n in notes) and any("size" in n for n in notes)
    assert P.normalize({"kind": "experiment", "subjects": {"parts": [{"label": "B", "glyph": "pair"}]}})[0][
        "subjects"]["parts"][0]["shape"] == "pair"                             # a shape named as the glyph


BOXED = {"kind": "experiment", "size": {"preset": "double"},
         "timeline": {"unit": "day", "boxes": True, "label_size": "large", "events": [
             {"t": -11, "t_end": -4, "label": "Cell manufacturing", "side": "above"},
             {"id": "inf", "t": 0, "label": "Infusion", "glyph": "infusion_bag", "side": "above", "size": 2,
              "icon_side": "left"},
             {"t": 0, "t_end": 28, "label": "Monitoring", "side": "below"},
             {"id": "opt", "t": 28, "label": "Optional second infusion", "glyph": "syringe", "side": "above", "size": 2,
              "icon_side": "left"}]}}


def test_timeline_words_one_size_larger_and_a_device_beside_its_box():
    s, notes = P.normalize(BOXED)
    assert not notes and s["timeline"]["label_size"] == 1.17 and s["timeline"]["events"][1]["icon_side"] == "left"
    small = dict(BOXED, timeline={k: v for k, v in BOXED["timeline"].items() if k != "label_size"})
    for style in ("nature", "cell"):
        r, r0 = render(BOXED, style), render(small, style)
        _ok(r)
        assert _size_of(r, "lbl-inf") > 1.1 * _size_of(r0, "lbl-inf")
        g = re.search(r'<g id="inf".*?</g></g>', r["svg"], re.S).group(0)
        rect = re.search(r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"', g)
        bx, by, bw, bh = (float(v) for v in rect.groups())
        whole = r["boxes"]["inf"]
        assert whole["w"] > bw + 5 and abs(whole["x"] + whole["w"] - bx - bw) < 1      # the drawing at the box's left
        assert whole["h"] > bh                                                        # and taller than the box
        assert "manu-" not in r["svg"]                                                # no word is cut in a box
        assert _inside(r)
        assert render(r["spec"], style)["spec"] == r["spec"]
    for preset in ("single", "double"):
        for scale in (.8, 1.0, 1.3, 1.6):
            r = render(dict(BOXED, size={"preset": preset, "scale": scale}), "nature")
            assert not r["problems"] and _inside(r, 1.0), (preset, scale)
    _, notes = P.normalize({"kind": "experiment", "timeline": {"label_size": "enormous", "lane_style": "wavy", "axis": {
        "style": "dots"}, "phase_style": "zigzag", "share": 2, "events": [{"t": 0, "label": "a", "glyph": "syringe",
                                                                         "icon_side": "diagonal"}]}})
    assert sum(k in " ".join(notes) for k in ("label_size", "lane_style", "axis.style", "phase_style", "share",
                                              "icon_side")) == 6


def _doses(**tl):
    ev = [{"t": 0, "label": "Infection"}, {"t": 7, "label": "Therapy"}, {"t": 79, "label": "Stop"}]
    ev += [{"t": 64 + i, "groups": ["g1"], "marker": "up", "inside": str(25 * (1 + i // 2))} for i in range(6)]
    ev += [{"t": 64 + i, "groups": ["g2"], "marker": "up"} for i in range(6)]
    return {"kind": "experiment", "size": {"preset": "double"}, "timeline": {
        "unit": "week", "label_format": "{t}", "lanes": True, "events": ev, **tl},
        "groups": [{"id": "g1", "label": "Group 1", "detail": "Agonist, rising dose"},
                   {"id": "g2", "label": "Group 2", "detail": "Vehicle"}]}


def test_a_dose_series_packs_edge_to_edge_and_lanes_can_be_thin():
    s, notes = P.normalize(_doses(pack=True, lane_style="thin"))
    assert not notes and s["timeline"]["pack"] is True and s["timeline"]["lane_style"] == "thin"

    def xs(r):
        return sorted(float(x) for x in re.findall(r'data-group="g1"><path d="M([\d.]+),', r["svg"]))
    for style in ("science", "nature"):
        r0, r1 = render(_doses(), style), render(_doses(pack=True, lane_style="thin"), style)
        _ok(r1)
        a, b = xs(r0), xs(r1)
        assert len(b) == 6 and b[1] - b[0] < .8 * (a[1] - a[0])
        base = float(re.search(r'data-group="g1"><path d="M([\d.]+),[\d.]+ L([\d.]+),', r1["svg"]).group(2)) - b[0]
        assert base <= b[1] - b[0] <= base + 3                      # edge to edge: a step is one mark wide
        assert r1["boxes"]["g1-lane"]["h"] < r0["boxes"]["g1-lane"]["h"]
        r2 = render(_doses(lane_style="rule"), style)
        _ok(r2)
        assert "<rect" not in re.search(r'<g id="g1-lane".*?</g>', r2["svg"], re.S).group(0)
        assert render(r1["spec"], style)["spec"] == r1["spec"]
    for scale in (.8, 1.3, 1.6):
        r = render(dict(_doses(pack=True, lane_style="thin"), size={"preset": "double", "scale": scale}), "science")
        assert not r["problems"] and _inside(r)


STAGED = {"kind": "experiment", "size": {"preset": "double"}, "compact": True, "numbering": "none",
          "steps": [{"id": "esc", "label": "Stem cells", "glyph": "dish", "branches": [
              [{"id": "a", "label": "Induced line one", "glyph": "none"},
               {"id": "c1", "label": "", "glyph": "round_cell", "arrow": "inducer for one day, then base medium"}],
              [{"id": "b", "label": "Wild type line", "glyph": "none"},
               {"id": "c2", "label": "", "glyph": "round_cell", "arrow": "base medium"}]]}],
          "timeline": {"unit": "day", "share": 0.7, "axis": {"style": "chevrons"}, "phase_style": "rule", "grow": True,
                       "phases": [{"t": 0, "t_end": 1, "label": "Start medium"},
                                  {"t": 1, "t_end": 3, "label": "Medium A"},
                                  {"t": 3, "t_end": 5, "label": "Medium B"}],
                       "events": [{"t": 0, "t_end": 3, "label": "Static culture", "side": "above", "glyph": "well"}]
                       + [{"t": t, "label": "", "glyph": g, "side": "below"} for t, g in enumerate(
                           ["morula", "blastocyst", "egg_cylinder", "gastrula", "headfold_embryo", "embryo"])]}}


def test_an_axis_of_chevrons_phases_on_a_rule_and_the_timeline_given_its_share():
    s, notes = P.normalize(STAGED)
    tl = s["timeline"]
    assert not notes and tl["axis"] == {"style": "chevrons"} and tl["phase_style"] == "rule" and tl["share"] == .7
    assert s["compact"] is True
    wide = {**STAGED, "timeline": {k: v for k, v in STAGED["timeline"].items() if k != "share"}}
    wide.pop("compact")
    for style in ("cell", "nature", "science"):
        r, r0 = render(STAGED, style), render(wide, style)
        _ok(r)
        assert 'class="sc-el sc-axis sc-axis-chevrons"' in r["svg"] and r["svg"].count('class="sc-chevron"') == 6
        axis = re.search(r'<g id="timeline-axis".*?</g>', r["svg"], re.S).group(0)
        assert all(f">Day {t}<" in axis for t in range(6))             # each day's name inside its chevron
        assert r["svg"].count("sc-phase-rule") == 3
        ax, ph = r["boxes"]["timeline-axis"], r["boxes"]["medium-a"]
        assert ph["y"] + ph["h"] <= ax["y"] + 1                        # the rule over the chevrons
        assert ax["w"] > 1.08 * r0["boxes"]["timeline-axis"]["w"]      # the timeline takes its share
        assert _txt(r, "lbl-a").count("<tspan") == 2 and _txt(r, "lbl-c1-arrow").count("<tspan") >= 2
        assert _inside(r)
        assert render(r["spec"], style)["spec"] == r["spec"]
    for preset, scales in (("double", (.8, 1.3, 1.6)), ("single", (.8, 1.0))):
        for scale in scales:
            r = render(dict(STAGED, size={"preset": preset, "scale": scale}), "cell")
            assert not r["problems"] and _inside(r, 1.0), (preset, scale)


PLAN = {"kind": "experiment", "title": "Two-choice assay", "show_title": True, "title_weight": "regular",
        "title_align": "right", "letter": "A", "icons": "line", "size": {"preset": "cell_single"},
        "chambers": [{"id": "box", "label": "Arena", "w": 3, "h": 2,
                      "contains": {"glyph": "fly", "count": 12, "size": 2.5}},
                     {"id": "tube", "label": "Tube", "w": 1.5, "h": .8, "contains": {"glyph": "fly", "count": 3}},
                     {"id": "stim", "label": "Stimulus", "w": 1, "h": .8,
                      "contains": [{"glyph": "fly", "count": 2}, {"glyph": "light", "at": "right"}]}],
        "channels": [{"from": "box", "to": "tube", "length": .3}, {"from": "tube", "to": "stim", "length": .2}]}


def test_a_plan_sets_its_title_and_the_size_and_place_of_what_a_chamber_holds():
    s, notes = P.normalize(PLAN)
    c = s["chambers"]
    assert not notes and s["title_weight"] == "regular" and s["title_align"] == "right"
    assert c[0]["contains"]["size"] == 2.5 and c[2]["contains_more"] == [{"glyph": "light", "count": 1, "at": "right"}]
    r = render(PLAN, "cell")
    _ok(r)
    t = _txt(r, "title-text")
    assert "font-weight" not in t and float(re.search(r' x="([\d.]+)"', t).group(1)) > r["w_pt"] * .4
    assert 'font-weight="bold"' in _txt(render({k: v for k, v in PLAN.items() if not k.startswith("title_")}, "cell"),
                                        "title-text")
    mid = _txt(render(dict(PLAN, title_align="center"), "cell"), "title-text")
    mid = float(re.search(r' x="([\d.]+)"', mid).group(1))
    assert r["w_pt"] * .15 < mid < float(re.search(r' x="([\d.]+)"', t).group(1))

    def scale_of(rr, cid):
        g = rr["svg"][rr["svg"].index(f'<g id="{cid}" class="sc-el sc-chamber"'):]
        return float(re.search(r'scale\(([\d.]+)\)', g).group(1))
    small = dict(PLAN, chambers=[dict(PLAN["chambers"][0], contains={"glyph": "fly", "count": 12})]
                 + PLAN["chambers"][1:])
    assert scale_of(r, "box") > 1.8 * scale_of(render(small, "cell"), "box")              # twice the size and more

    def held_x(rr):
        return float(re.search(r'class="sc-held" data-glyph="light"><g[^>]*><path d="M([\d.]+),', rr["svg"]).group(1))
    left = dict(PLAN, chambers=PLAN["chambers"][:2] + [dict(PLAN["chambers"][2], w=2, contains=[
        {"glyph": "fly", "count": 2}, {"glyph": "light", "at": "left"}])])
    right = dict(PLAN, chambers=PLAN["chambers"][:2] + [dict(PLAN["chambers"][2], w=2, contains=[
        {"glyph": "fly", "count": 2}, {"glyph": "light", "at": "right"}])])
    assert held_x(render(right, "cell")) > held_x(render(left, "cell")) + 5               # at the side it names
    assert render(r["spec"], "cell")["spec"] == r["spec"]
    for scale in (.8, 1.3, 1.6):
        rr = render(dict(PLAN, size={"preset": "cell_single", "scale": scale}), "cell")
        assert not rr["problems"]
    _, notes = P.normalize(dict(PLAN, title_weight="thin", title_align="diagonal", chambers=[
        {"label": "Arena", "contains": {"glyph": "fly", "size": 9, "at": "ceiling"}}]))
    assert sum(k in " ".join(notes) for k in ("title_weight", "title_align", "contains.size", "contains.at")) == 4
