"""Exported final figures pass a journal's figure check: Arial (or its stand-ins) kept as text, nothing under 6 pt at
the printed size, the journal width exactly (nothing cropped or clipped), units and symbols typeset (µM, 2^−ΔΔCt,
channel names as loaded), no id-like titles, and the translocation dose-response drawn with its fitted curve.
Scripted analyses of synthetic plate-reader, qPCR, blot and translocation data, as in the demo."""

import json
import re

import pytest

from benchanalyst import agent
from benchanalyst import figures as F
from benchanalyst.agent import AgentConfig
from conftest import ScriptedClient


def _ack(messages):
    try:
        keys = [f["key"] for f in json.loads(messages[-1]["content"]).get("open_findings", [])]
    except (json.JSONDecodeError, AttributeError):
        keys = list(dict.fromkeys(re.findall(r'"severity": "(?:warn|block)".*?"key": "([^"]+)"',
                                             messages[-1]["content"])))
    return [("acknowledge", {"key": k, "handling": "noted"}) for k in keys] or [("list_artifacts", {})]


def _ack_rest(messages):
    try:
        rest = json.loads(messages[-1]["content"]).get("remaining") or []
    except (json.JSONDecodeError, AttributeError):
        rest = []
    return [("acknowledge", {"key": f["key"], "handling": "noted"}) for f in rest] or [("list_artifacts", {})]


def _finish(report):
    return [[("verify", {})], _ack, _ack_rest, [("finish", {"report": report})]]


def _analyze(data, out, steps):
    meta = agent.analyze(data, out, AgentConfig(max_turns=30), client=ScriptedClient(steps))
    assert meta["finished"], meta
    return out


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    from benchanalyst.synth_platereader import make_task
    from benchanalyst.synth_qpcr import make_run
    from benchanalyst.synth_transloc import make_plate
    from benchanalyst.synth_westernblot import make_blot
    base = tmp_path_factory.mktemp("figstyle")
    out = {}
    d = base / "plate"
    make_task(d, seed=1, parts=("viability",))
    out["plate"] = _analyze(d, base / "run_plate", [
        [("plate_load", {"plate_file": "viability.csv", "layout_file": "viability_layout.csv", "name": "viability",
                         "readout": "luminescence"})],
        [("plate_dose_response", {"plate": "viability"})],
        *_finish("CMP-A IC50 [[plate/viability/CMP-A/ic50]].")])
    d = base / "qpcr"
    info = make_run(d, seed=11)
    out["qpcr"] = _analyze(d, base / "run_qpcr", [
        [("qpcr_load", {})], [("qpcr_standard_curve", {})],
        [("record_conditions", {"conditions": {s: {"treatment": g} for s, g in info["samples"].items()}})],
        [("qpcr_reference_stability", {"genes": ["GAPDH", "ACTB"], "group_field": "treatment"})],
        [("qpcr_relative_expression", {"reference_genes": ["GAPDH", "ACTB"], "control_group": "vehicle"})],
        *_finish("IL6 rose [[qpcr/IL6/group/LPS/fold_change]]-fold.")])
    d = base / "blot"
    truth = make_blot(d, seed=2, total_protein=True, tp_offset=10)
    out["blot"] = _analyze(d, base / "run_blot", [
        [("wb_load", {})],
        [("wb_detect_lanes", {"blot": "blot1_GAPDH", "n_lanes": 8, "lane_labels": list(truth.label)})],
        [("wb_detect_lanes", {"blot": "blot1_pAKT", "lanes_from": "blot1_GAPDH"})],
        [("wb_detect_bands", {"blot": "blot1_pAKT", "target": "pAKT"})],
        [("wb_quantify", {"blot": "blot1_pAKT", "target": "pAKT"})],
        [("wb_total_protein", {"blot": "blot1_TP", "target_blot": "blot1_pAKT"})],
        [("wb_normalize", {"target_blot": "blot1_pAKT", "target": "pAKT", "loading_blot": "blot1_TP",
                           "loading": "total_protein", "control_lanes": [1]})],
        *_finish("lane 3: [[wb/blot1_pAKT/lane3/pakt/normalized]].")])
    d = base / "transloc"
    tr = make_plate(d, seed=2, p_express=1.0).set_index("image")
    conds, doses = {}, {}
    for n, row in tr.iterrows():
        w = n.split("_")[0]
        conds[w] = {"compound": "inhibitor" if row.role == "dose" else "control",
                    "dose": row.dose if row.role == "dose" else (0 if row.role == "negative" else 1000)}
        if row.role == "dose":
            doses[w] = float(row.dose)
    steps = [[("record_conditions", {"conditions": conds})],
             [("ihc_load", {})], [("ihc_qc", {})], [("ihc_segment", {"channel": "DAPI"})],
             [("ihc_translocation", {"channel": "GFP"})],
             [("ihc_cell_intensities", {}), ("ihc_positive_combinations", {"markers": ["GFP"],
                                                                            "threshold": "auto_batch"})],
             [("ihc_zprime", {"readout": "GFP", "positive": ["B*"], "negative": ["A*"]})],
             [("ihc_summarize", {})],
             *_finish("Z' [[ihc/zprime/gfp_nuc_cyto_ratio/zprime]].")]
    out["transloc"] = _analyze(d, base / "run_transloc", steps)
    stored = steps[:7] + [[("ihc_dose_response", {"readout": "GFP", "doses": doses, "units": "nM"})]] + steps[7:]
    out["transloc_fit"] = _analyze(d, base / "run_transloc_fit", stored)
    return {k: (v, F.build(v)) for k, v in out.items()}


def _svgs(runs):
    for name, (d, meta) in runs.items():
        for p in meta["panels"]:
            yield name, p, (d / p["files"]["svg"]).read_text()


def _texts(svg):
    """The text of every <text> element, its tspans joined (mathtext writes one tspan per glyph)."""
    out = []
    for m in re.finditer(r"<text\b[^>]*>(.*?)</text>", svg, re.S):
        inner = m.group(1)
        out.append("".join(re.findall(r">([^<]*)</tspan>", inner)) if "<tspan" in inner else inner.strip())
    return out


def test_style_is_set_once():
    rc = F.pub_rc(F.DEFAULT_STYLE)
    assert rc["font.family"] == "sans-serif"
    assert rc["font.sans-serif"][:3] == ["Arial", "Helvetica", "Liberation Sans"] and "DejaVu Sans" in rc["font.sans-serif"]
    assert rc["svg.fonttype"] == "none" and rc["pdf.fonttype"] == 42
    assert min(v for k, v in rc.items() if k.endswith(("labelsize", "fontsize", "font.size"))
               and isinstance(v, float)) >= F.MIN_PT
    assert F.unit_text("uM") == "µM" and F.unit_text("ug/ml") == "µg/mL" and F.unit_text("ul") == "µL"
    assert F.unit_text("nm", conc=True) == "nM" and F.unit_text("nm") == "nm" and F.unit_text("um2") == "µm²"
    assert F.unit_text("pg/mL") == "pg/mL" and F.unit_text("mL") == "mL" and F.unit_text("cells") == "cells"


def test_exported_svgs_fonts_sizes_and_width(runs):
    allowed = tuple(f"'{f}'" for f in F.FONT_FAMILY)
    seen = set()
    for name, p, svg in _svgs(runs):
        seen.add(p["id"])
        head = re.search(r"<svg\b[^>]*>", svg).group(0)
        width_pt = float(re.search(r'width="([\d.]+)pt"', head).group(1))
        assert abs(width_pt - 85 / 25.4 * 72) < 0.6, (p["id"], width_pt)        # the journal width, not cropped
        assert "overflow_pt" not in p, (p["id"], p.get("overflow_pt"))        # no text past the edges
        assert "<text" in svg                                                  # text stays text
        fams = re.findall(r"font-family:\s*([^;\"]+)", svg)
        assert fams and all(f.strip().startswith(allowed) for f in fams), (p["id"], set(fams))
        sizes = F.svg_font_sizes(svg)
        assert sizes and min(sizes) >= F.MIN_PT, (p["id"], min(sizes))
        strokes = [float(x) for x in re.findall(r"stroke-width:\s*([\d.]+)", svg)]
        assert all(s == 0 or s >= F.MIN_LW - 1e-9 for s in strokes), (p["id"], sorted(set(strokes))[:5])
        pdf = (runs[name][0] / p["files"]["pdf"]).read_bytes()
        assert b"/FontFile2" in pdf and b"/Type3" not in pdf, p["id"]          # TrueType embedded (fonttype 42)
    assert {"plate_dr_viability", "qpcr_IL6", "qpcr_reference_stability", "wb_blot_blot1_pAKT_pakt",
            "ihc_transloc_dr_gfp", "ihc_images_gfp"} <= seen


def test_units_symbols_and_names(runs):
    texts = {(n, p["id"]): _texts(svg) for n, p, svg in _svgs(runs)}
    plate = texts[("plate", "plate_dr_viability")]
    assert "Dose (µM)" in plate and not any("uM" in t for t in plate)        # sentence case, unit in parentheses
    assert "0.01" in plate and "1" in plate                                    # log ticks as plain numbers
    # qPCR fold change on a log2 axis (0.5, 1, 2 evenly spaced, plain numbers); 2^−ΔΔCt is defined in the legend, so
    # the axis title needs no superscript under the journal's minimum
    qp = texts[("qpcr", "qpcr_IL6")]
    assert "IL6 fold change" in qp and "^" not in " ".join(qp) and "1" in qp and "2" in qp
    leg_q = next(p for p in runs["qpcr"][1]["panels"] if p["id"] == "qpcr_IL6")["legend"]
    assert "2^−ΔΔCt" in leg_q and "log2 axis" in leg_q
    tl = texts[("transloc_fit", "ihc_transloc_dr_gfp")]
    assert "Dose (nM)" in tl and any(t.startswith("GFP ") for t in tl) and not any("gfp" in t for t in tl)
    wb = texts[("blot", "wb_blot_blot1_pAKT_pakt")]
    assert any("pAKT" in t for t in wb) and not any("pakt" in t for t in wb)
    leg = next(p for p in runs["plate"][1]["panels"] if p["id"] == "plate_dr_viability")["legend"]
    assert "µM" in leg and " uM" not in leg


def test_no_id_like_titles(runs):
    ids = re.compile(r"_|\bfield\d|: (standard curve|dose-response|melt curves)$|translocation$|\(blot")
    for _, p, svg in _svgs(runs):
        bad = [t for t in _texts(svg) if ids.search(t)]
        assert not bad, (p["id"], bad)
    imgs = _texts(next(svg for n, p, svg in _svgs(runs) if n == "transloc" and p["id"] == "ihc_images_gfp"))
    assert any(re.match(r"^[A-C]\d\d\b", t) for t in imgs) and any("% GFP+" in t for t in imgs)
    assert any(t.endswith("µm") for t in imgs)                                # the scale bar is labelled


def _longest_path(svg):
    return max((d.count("L") for d in re.findall(r'\bd="([^"]+)"', svg)), default=0)


def test_translocation_dose_response_has_a_fitted_curve(runs):
    d, meta = runs["transloc_fit"]
    p = next(x for x in meta["panels"] if x["id"] == "ihc_transloc_dr_gfp")
    svg = (d / p["files"]["svg"]).read_text()
    assert _longest_path(svg) >= 20                                           # a curve, not 8 joined points
    assert any(re.fullmatch(r"EC50 [\d.]+ nM", t) for t in _texts(svg))       # the stored EC50, marked
    assert "stored four-parameter logistic fit" in p["legend"] and "ihc/dose_response/gfp_nuc_cyto_ratio/ec50" \
        in p["legend"] and "not part of the curve" in p["legend"]
    d, meta = runs["transloc"]                                                 # no stored fit: fitted for the figure
    p = next(x for x in meta["panels"] if x["id"] == "ihc_transloc_dr_gfp")
    svg = (d / p["files"]["svg"]).read_text()
    assert _longest_path(svg) >= 20 and "EC50" in _texts(svg)
    assert "fitted for this figure" in p["legend"] and "not a stored result" in p["legend"]
    assert "no dose unit was recorded" in p["legend"]


def test_blot_lane_labels_once_and_compact_stability(runs):
    d, meta = runs["blot"]
    p = next(x for x in meta["panels"] if x["id"] == "wb_blot_blot1_pAKT_pakt")
    t = _texts((d / p["files"]["svg"]).read_text())
    labels = [x for x in t if re.fullmatch(r"S\d|control", x)]
    assert labels and len(labels) == len(set(labels))                         # each lane named once
    d, meta = runs["qpcr"]
    p = next(x for x in meta["panels"] if x["id"] == "qpcr_reference_stability")
    head = re.search(r"<svg\b[^>]*>", (d / p["files"]["svg"]).read_text()).group(0)
    assert float(re.search(r'height="([\d.]+)pt"', head).group(1)) / 72 * 25.4 < 40   # two genes: a short strip
