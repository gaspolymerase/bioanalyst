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
        assert below[1]["x"] - (below[0]["x"] + below[0]["w"]) < 2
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
    assert g0 != g1 and "#9E3432" in g0 and "#9E3432" not in g1         # the style's own colours are left out
    assert '"outputs"' in P.guide("experiment") and '"icons"' in P.guide("experiment")


def test_plain_manner_second_lines_are_black_and_label_size():
    spec = dict(_wf(3), readouts=[{"label": "Clone size", "glyph": "bar_chart", "detail": "per colony"}])
    spec["steps"][0]["detail"] = "30 min"
    r = render(spec, "nature")
    _ok(r)
    sizes = {float(z) for z in re.findall(r'font-size="([\d.]+)"', r["svg"])}
    fills = set(re.findall(r'<text[^>]*fill="([^"]+)"', r["svg"]))
    assert len(sizes) == 1 and len(fills) == 1
