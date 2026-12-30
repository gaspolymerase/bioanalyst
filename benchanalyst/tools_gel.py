"""Agent tools for DNA gels: band sizing, genotype calls, digest checks (registered with the shared @tool registry).

The session lives in ws.assays["gel"]; every number a tool returns is stored as an artifact (gel/<gel>/lane<k>/band<j>/
size_bp, gel/<gel>/lane<k>/genotype (text), gel/<gel>/ladder/lane<k>/rms_pct, ...) that the report cites. Tools return
compact JSON a text-only model can judge: lanes, ladder matches and residuals, band sizes with uncertainties, calls and
findings, never pixels.

review_gel (interactive only) shows the scientist the annotated gel with each lane's call; they accept or correct calls
and exclude lanes. Their corrections are applied by rewriting the session's recorded operations and replaying them; the
same changes ({"kind": "gel_calls" | "gel_exclude", ...}) make a new version of a finished run without the model
(revise.regate, through the hook registered at the bottom of this file).
"""

import json

from .assays import gel as gm
from .assays.gel import GelError, GelSession, find_images
from .tablecols import ColumnError, select_columns
from .tools import INTERACTIVE_TOOLS, ToolError, tool

LANES_DOC = {"type": "array", "items": {"type": "integer"}, "description": "lane numbers (default: every sample lane)"}


def _sess(ws) -> GelSession:
    s = ws.assays.get("gel")
    if s is None:
        raise ToolError("call gel_load first")
    return s


TEXT_SUFFIXES = (".md", ".txt", ".csv", ".tsv", ".yaml", ".yml", ".json", ".rtf", ".log")


def data_text(ws):
    """The data folder's text a ladder must be recorded in: the experiment sheet, every small text file (notes,
    metadata, tables) and every file name."""
    from .datafiles import data_files
    parts = [getattr(ws, "sheet_text", "") or ""]
    try:
        files = data_files(ws.data_dir)
    except OSError:
        files = []
    for p in files:
        parts.append(str(p.relative_to(ws.data_dir)))
        if p.suffix.lower() in TEXT_SUFFIXES:
            try:
                if p.stat().st_size <= 2_000_000:
                    parts.append(p.read_text(errors="ignore")[:200_000])
            except OSError:
                pass
    return "\n".join(parts)


def _run(ws, fn, *a, **kw):
    """Run a session op; push the findings it raised (or changed) to the workspace, return them with keys."""
    s = _sess(ws)
    before = {(f.code, tuple(f.samples), f.message) for f in s.findings}
    try:
        res = fn(*a, **kw)
    except GelError as e:
        raise ToolError(str(e)) from None
    new = [f for f in s.findings if (f.code, tuple(f.samples), f.message) not in before]
    cur = {(f.code, tuple(f.samples)) for f in s.findings}
    ws.findings.items = [f for f in ws.findings.items
                         if not f.code.startswith("gel.") or (f.code, tuple(f.samples)) in cur]
    ws.findings.extend(new)
    if isinstance(res, dict):
        res["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in new]
    return res


@tool("Load DNA gel images (agarose or PAGE; TIFF 8/16-bit, PNG, JPG; all image files if none are named). Dark bands on "
      "a light background are detected and inverted. 8-bit and JPEG images are flagged as non-quantitative (sizes are "
      "fine, intensities approximate). Reports size, bit depth, polarity and the strongest band rows.",
      {"files": {"type": "array", "items": {"type": "string"}},
       "names": {"type": "object", "additionalProperties": {"type": "string"},
                 "description": "{file: gel name} (default: the file name without extension)"},
       "inverted": {"type": "string", "enum": ["auto", "true", "false"]},
       "channel": {"type": "string", "description": "for colour files: 0-based channel or red/green/blue"}})
def gel_load(ws, files=None, names=None, inverted="auto", channel=None):
    paths = [ws.data_path(f) for f in files] if files else find_images(ws.data_dir)
    if not paths:
        raise ToolError("no image files (.tif .tiff .png .jpg .jpeg .bmp) in the data directory")
    if isinstance(inverted, str) and inverted.lower() in ("true", "false"):
        inverted = inverted.lower() == "true"
    s = GelSession(ws.store)
    ws.assays["gel"] = s
    return _run(ws, s.load, paths, names=names, inverted=inverted, channel=channel)


@tool("Find the lanes of a gel from its column profile on a regular lane grid. Give n_lanes (every lane, ladders "
      "included) and lane_labels (left to right, as the sheet lists them: ladder, samples, controls) so an empty lane "
      "(a clean no-template control) keeps its place; or lane_boundaries [[x0, x1], ...] in px. Lanes labelled NTC / "
      "water / no template are treated as no-template controls. A lane count that does not fit the gel is a finding. "
      "Strips at the image sides that are no lane (the tray or cassette edge: bright over the full height with no "
      "bands; or the dark area outside the gel) are found and left out of the lane search (gel.lanes_border_excluded, "
      "with their columns); borders='keep' turns that off.",
      {"gel": {"type": "string"}, "n_lanes": {"type": "integer"},
       "lane_labels": {"type": "array", "items": {"type": "string"}},
       "lane_boundaries": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
       "rows": {"type": "array", "items": {"type": "integer"}, "description": "[top, bottom] rows for the column profile"},
       "width_frac": {"type": "number", "description": "fraction of the lane spacing in each lane profile (default 0.7)"},
       "exclude_lanes": {"type": "array", "items": {"type": "integer"}}, "exclude_reason": {"type": "string"},
       "borders": {"type": "string", "enum": ["auto", "keep"],
                   "description": "'auto' (default): tray/cassette strips at the image sides are left out of the lane "
                                  "search; 'keep': search the whole width"}},
      ["gel"])
def gel_detect_lanes(ws, gel, n_lanes=None, lane_labels=None, lane_boundaries=None, rows=None, width_frac=0.7,
                     exclude_lanes=None, exclude_reason=None, borders="auto"):
    return _run(ws, _sess(ws).detect_lanes, gel, n_lanes=n_lanes, lane_boundaries=lane_boundaries,
                lane_labels=lane_labels, rows=rows, width_frac=width_frac, exclude_lanes=exclude_lanes,
                exclude_reason=exclude_reason, borders=borders or "auto")


@tool("Fit the DNA ladder: its bands are matched to the vendor's sizes (ladder = the name in the sheet, e.g. "
      "'GeneRuler 1 kb Plus (Thermo)', '1 Kb Plus DNA Ladder (Invitrogen)', a catalog number; or sizes_bp for a custom "
      "ladder or one whose sizes BioAnalyst does not hold) and log10(bp) is fitted against migration (method 'pchip' "
      "default, 'southern', 'piecewise_loglinear'; a global log-linear fit is the check). Give every ladder lane: with "
      "two (one at each side) sizes are corrected lane by lane for a smile or tilt. Reports bands matched, bands not "
      "seen, leave-one-out residuals (%) and R^2. top_band_bp = the size of the top ladder band visible, when bands ran "
      "off or the match is ambiguous. A ladder, sizes_bp or top_band_bp the data folder does not record needs "
      "ladder_source (where it comes from: lab notebook, the paper's methods); without it gel.ladder_unsourced blocks "
      "and no size is reported. Ladder not recorded: leave ladder and sizes_bp out and every ladder in the table is "
      "tried and the best fit named (gel.ladder_assumed), but a best fit alone is not used for sizes: bands get one size "
      "per candidate ladder (size_bp_candidate_A/_B), band order stands. When another reading (another ladder, or the same "
      "ladder shifted by a band or more) fits about as well and top_band_bp does not settle it, no single size is "
      "reported: bands get one size per reading (size_bp_candidate_A/_B), genotypes are called only where every reading "
      "agrees, and gel.ladder_ambiguous blocks (an interactive analysis asks the scientist which reading is right).",
      {"gel": {"type": "string"}, "lanes": {"type": "array", "items": {"type": "integer"}},
       "ladder": {"type": "string"}, "sizes_bp": {"type": "array", "items": {"type": "number"}},
       "top_band_bp": {"type": "number"},
       "ladder_source": {"type": "string", "description": "where the ladder (or its sizes, or top_band_bp) comes from "
                         "when the data folder does not say it, e.g. 'lab notebook', 'paper methods p.3'"},
       "method": {"type": "string", "enum": ["pchip", "southern", "piecewise_loglinear"]},
       "rows": {"type": "array", "items": {"type": "integer"}}}, ["gel", "lanes"])
def gel_ladder(ws, gel, lanes, ladder=None, sizes_bp=None, top_band_bp=None, method="pchip", rows=None,
               ladder_source=None):
    if isinstance(lanes, (int, str)):
        lanes = [int(lanes)]
    _sess(ws).source_text = data_text(ws)
    res = _run(ws, _sess(ws).ladder, gel, lanes, ladder=ladder, sizes_bp=sizes_bp, top_band_bp=top_band_bp,
               method=method or "pchip", rows=rows, ladder_source=ladder_source)
    got = _ask_ladder_source(ws, res)
    if got is not None:         # the scientist named the ladder: fit it again as theirs
        lad_id, top = got
        res = _run(ws, _sess(ws).ladder, gel, lanes, ladder=lad_id, sizes_bp=sizes_bp if lad_id == "custom" else None,
                   top_band_bp=top, method=method or "pchip", rows=rows, ladder_source=SCIENTIST_SOURCE)
        res["ladder_from_scientist"] = {"ladder": lad_id, **({"top_band_bp": top} if top else {})}
        ladder, ladder_source = lad_id, SCIENTIST_SOURCE
    pick = _ask_ladder_reading(ws, res)
    if pick is not None:        # the scientist settled an ambiguous ladder: fit it again with that top band
        res = _run(ws, _sess(ws).ladder, gel, lanes, ladder=ladder, sizes_bp=sizes_bp, top_band_bp=pick,
                   method=method or "pchip", rows=rows, ladder_source=ladder_source or SCIENTIST_SOURCE)
        res["settled_by_scientist"] = {"top_band_bp": pick}
    return res


SCIENTIST_SOURCE = "the scientist, asked during the analysis"


def _ask_ladder_source(ws, res):
    """A ladder not recorded in the data folder (named by the agent without a source, or not named) in an interactive
    analysis: ask the scientist which ladder was loaded. Returns (ladder id, top_band_bp or None), or None (batch
    run, no answer, or 'not sure': sizes stay withheld and the finding blocks)."""
    uns = (res or {}).get("unsourced") if isinstance(res, dict) else None
    if not uns or not getattr(ws, "interactive", False) or not getattr(ws, "ask_handler", None):
        return None
    cands = uns["candidates"]
    opts = [f"{c['id']}: {c['label'].split(', the band')[0]} (top ladder band seen: {c['top_band_bp']:g} bp)"
            for c in cands]
    unsure = "Not sure: leave the gel unsized"
    named = res.get("sizes_withheld") == "unsourced"
    q = (f"The ladder on {res['gel']} is not recorded in the data folder"
         + (" (it was named without a source)" if named else "")
         + ". Which ladder was loaded? Band sizes depend on it, so they are withheld until it is known.")
    ans = ws.ask_handler(q, opts + [unsure])
    ws.questions.append({"question": q, "options": opts + [unsure], "answer": ans})
    for c, o in zip(cands, opts):
        a = str(ans or "").strip()
        if a and (a == o or a.upper().startswith(f"{c['id']}:") or a.upper() == c["id"]):
            if res.get("ambiguous"):             # each reading of an ambiguous ladder is settled by its top band
                return c["ladder"], c["top_band_bp"]
            fit = _sess(ws).ladders.get(res["gel"]) or {}
            return c["ladder"], (fit.get("top_band_bp") if c["id"] == "A" else None)
    return None


def _ask_ladder_reading(ws, res):
    """An ambiguous ladder in an interactive analysis: ask the scientist which reading is right (the size of the top
    ladder band seen). Returns that top_band_bp, or None (batch run, no answer, or 'not sure': the gel stays unsized
    and gel.ladder_ambiguous blocks)."""
    amb = (res or {}).get("ambiguous") if isinstance(res, dict) else None
    if not amb or not getattr(ws, "interactive", False) or not getattr(ws, "ask_handler", None):
        return None
    opts = [f"{c['id']}: {c['label']} (top ladder band {c['top_band_bp']:g} bp)" for c in amb["candidates"]]
    unsure = "Not sure: leave the gel unsized"
    q = (f"The ladder on {res['gel']} can be read in {len(opts)} ways that fit about equally well, and they give "
         "different band sizes. Which is right? (What is the size of the top ladder band you can see?)")
    ans = ws.ask_handler(q, opts + [unsure])
    ws.questions.append({"question": q, "options": opts + [unsure], "answer": ans})
    for c, o in zip(amb["candidates"], opts):
        if ans and (str(ans).strip() == o or str(ans).strip().upper().startswith(f"{c['id']}:")
                    or str(ans).strip().upper() == c["id"]):
            return c["top_band_bp"]
    return None


@tool("Find and size the bands in every sample lane (call gel_ladder first): peaks of each lane's background-"
      "subtracted profile, doublets split when resolvable, each sized in bp with an uncertainty from the ladder fit; "
      "bands outside the ladder are '>max'/'<min' (never extrapolated), bands below primer_dimer_max_bp (default 100) "
      "are primer dimers, wells are left out. Reports per lane the bands (size, share of the lane's signal, flags) and "
      "its signal relative to the median lane. Stored as gel/<gel>/lane<k>/band<j>/size_bp (and .../size as text).",
      {"gel": {"type": "string"}, "lanes": LANES_DOC,
       "min_snr": {"type": "number", "description": "band prominence over the profile noise (default 5)"},
       "rows": {"type": "array", "items": {"type": "integer"}},
       "primer_dimer_max_bp": {"type": "number"}}, ["gel"])
def gel_detect_bands(ws, gel, lanes=None, min_snr=5.0, rows=None, primer_dimer_max_bp=100):
    return _run(ws, _sess(ws).detect_bands, gel, lanes=lanes, min_snr=min_snr, rows=rows,
                primer_dimer_max_bp=primer_dimer_max_bp)


@tool("Call genotypes from band sizes: alleles = the expected band sizes per allele from the sheet, e.g. {\"WT\": [300], "
      "\"KO\": [450]} (an allele with two bands lists both). Calls default to WT / het (both) / KO for two alleles; give "
      "calls={call: [alleles present]} otherwise ({\"Tg+\": [\"Tg\"], \"Tg-\": []}). Each lane: the call, 'no "
      "amplification' or 'unexpected' (a band matching no allele within tolerance_pct, default 10). controls = "
      "{lane: expected call or \"NTC\"}: a band in a no-template control or a positive control with the wrong call "
      "makes every call on the gel unreliable (block). Het lanes report the molar allele ratio. Stored as "
      "gel/<gel>/lane<k>/genotype (text) and gel/<gel>/count/<call>.",
      {"gel": {"type": "string"},
       "alleles": {"type": "object", "additionalProperties": {"type": "array", "items": {"type": "number"}}},
       "calls": {"type": "object", "additionalProperties": {"type": "array", "items": {"type": "string"}}},
       "tolerance_pct": {"type": "number"},
       "controls": {"type": "object", "additionalProperties": {"type": "string"},
                    "description": "{lane: expected call, or 'NTC'}, e.g. {\"12\": \"WT\", \"14\": \"NTC\"}"},
       "lanes": LANES_DOC, "primer_set": {"type": "string", "description": "name of the primer set (several on one gel)"},
       "overrides": {"type": "object", "additionalProperties": {"type": "string"},
                     "description": "calls corrected by the scientist {lane: call}; normally from review_gel"}},
      ["gel", "alleles"])
def gel_genotype(ws, gel, alleles, calls=None, tolerance_pct=10.0, controls=None, lanes=None, primer_set=None,
                 overrides=None):
    return _run(ws, _sess(ws).genotype, gel, alleles, calls=calls, tolerance_pct=tolerance_pct, controls=controls,
                lanes=lanes, primer_set=primer_set, overrides=overrides)


@tool("Check restriction digests (or any expected fragments): expected = {lane: [fragment sizes bp]} ('*' for every "
      "sample lane); uncut_bp = the plasmid size (default the sum). Per lane: as expected, partial digest (extra bands the "
      "size of two fragments or uncut DNA), missing fragment(s), unexpected band(s). Fragments outside the ladder are "
      "not checked. Stored as gel/<gel>/lane<k>/digest (text).",
      {"gel": {"type": "string"},
       "expected": {"type": "object", "additionalProperties": {"type": "array", "items": {"type": "number"}}},
       "tolerance_pct": {"type": "number"}, "uncut_bp": {"type": "number"}, "lanes": LANES_DOC},
      ["gel", "expected"])
def gel_digest(ws, gel, expected, tolerance_pct=10.0, uncut_bp=None, lanes=None):
    return _run(ws, _sess(ws).digest, gel, expected, tolerance_pct=tolerance_pct, uncut_bp=uncut_bp, lanes=lanes)


COLUMNS_SCHEMA = {"anyOf": [{"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "object"}]}},
                             {"type": "object", "additionalProperties": {"type": "string"}}],
                  "description": 'output columns in order: table columns, or {"output name": "column"}; '
                                 '"col|first", "col|round:N", {"col": "const:X"}'}


def column_spec(columns):
    """The columns argument as tablecols takes it: a list of names / {out: field} dicts (a dict alone, a JSON string or
    a comma-separated string are accepted too)."""
    if isinstance(columns, str):
        t = columns.strip()
        if t[:1] in "{[":
            try:
                columns = json.loads(t)
            except ValueError:
                raise ToolError(f"columns is not valid JSON: {t[:80]}") from None
        else:
            columns = [c.strip() for c in t.split(",") if c.strip()]
    if isinstance(columns, dict):
        return [columns]
    return list(columns or [])


@tool("Write a gel results table to a CSV: what='genotypes' (gel, lane, sample, role, genotype, auto_call, status, "
      "bands, unexpected, het_molar_ratio), 'bands' (every band: size_bp, size_unc_bp, size text, intensity, fraction, "
      "flags), 'digest' or 'ladder'. columns: the output columns in order, each a table column (case-insensitive), "
      '{"output name": "column"} to rename (e.g. {"lane": "lane", "genotype": "genotype"}), or a reshape: "col|first" / '
      '|last / |count, "col|round:N", |map:a=b;c=d (relabel), {"col": "const:X"}. Excluded samples keep their '
      'row with no genotype.',
      {"filename": {"type": "string"}, "what": {"type": "string", "enum": ["genotypes", "bands", "digest", "ladder"]},
       "columns": COLUMNS_SCHEMA}, ["filename"])
def gel_write_table(ws, filename, what="genotypes", columns=None):
    s = _sess(ws)
    try:
        df = {"genotypes": lambda: s.genotypes_table(ws.excluded), "bands": s.bands_table, "digest": s.digest_table,
              "ladder": s.ladder_table}[what]()
    except KeyError:
        raise ToolError("what is 'genotypes', 'bands', 'digest' or 'ladder'") from None
    except GelError as e:
        raise ToolError(str(e)) from None
    try:
        df = select_columns(df, list(df.columns), column_spec(columns), what=f"the {what} table")
    except ColumnError as e:
        raise ToolError(str(e)) from None
    p = ws.out_path(filename)
    df.to_csv(p, index=False)
    ws.outputs.append(p.name)
    head = df.head(30).astype(object).where(df.head(30).notna(), None).to_dict("records")
    return {"wrote": p.name, "rows": len(df), "columns": list(df.columns), "rows_preview": head}


# ------------------------------------------------------------------ review
REVIEW_HELP = ("Accept each lane's call, or choose another (correct a call), or exclude lanes; approve when they are "
               "right, or reject with a comment. Bands are labelled with their sizes; * marks a call whose status is "
               "not ok.")
RESPONSE_FORMAT = {"decision": "approve | adjust | reject", "calls": {"<gel>": {"<lane>": "<call>"}},
                   "exclude_lanes": {"<gel>": [0]}, "comment": ""}


def apply_review_changes(ws, changes):
    """Rewrite the session's operations with the changes and replay them into a fresh session (same store)."""
    s = _sess(ws)
    ops, applied = gm.rewrite_ops(s.ops, changes)
    paths = [g.path for g in s.gels.values()]
    old_ops = [dict(o) for o in s.ops]

    def _replay(op_list):
        for aid in [a for a in ws.store.items if a.startswith("gel/")]:
            ws.store.items.pop(aid)
        ws.store.save()
        return gm.replay({"ops": op_list}, paths, ws.store, figures=True)

    try:
        new = _replay(ops)
    except (GelError, ValueError, KeyError) as e:
        ws.assays["gel"] = _replay([{k: v for k, v in o.items() if not k.startswith("_")} for o in old_ops])
        raise ToolError(f"the review's changes could not be applied ({e}); the analysis is unchanged") from None
    ws.assays["gel"] = new
    ws.findings.items = [f for f in ws.findings.items if not f.code.startswith("gel.")]
    ws.findings.extend(list(new.findings))
    return new, applied


@tool("Show the scientist each gel for review (DNA gels): the annotated gel with lanes, band sizes and each lane's call. "
      "They may accept the calls, correct a call, exclude lanes, or reject. Call it after gel_genotype (or gel_digest), "
      "before writing tables or the report. The harness applies their corrections; use the values it returns. Their "
      "decision is final.",
      {"note": {"type": "string", "description": "what you want them to check, in one or two sentences"},
       "gels": {"type": "array", "items": {"type": "string"}, "description": "default: every gel"}})
def review_gel(ws, note="", gels=None):
    from .tools_review import NO_REVIEWER, _ask, note_applied
    s = _sess(ws)
    if not s.calls and not s.digests:
        raise ToolError("nothing to review yet (gel_genotype or gel_digest first)")
    names = [s.gel(g).name for g in gels] if gels else None
    request = {"kind": "gel", "title": "Check the gel calls", "note": note, "gels": s.review_payload(names),
               "help": REVIEW_HELP, "response_format": RESPONSE_FORMAT}
    request, response = _ask(ws, request)
    if response is None:
        return {"decision": None, "instruction": NO_REVIEWER}
    out = {"decision": response["decision"], "comment": response.get("comment")}
    if response["decision"] == "adjust":
        changes = gm.changes_from_response(response)
        if not changes:
            out["instruction"] = "No change was given; treat it as approved. Continue."
            return out
        new, applied = apply_review_changes(ws, changes)
        note_applied(ws, [c for c in changes if gm.change_key(c) in applied])
        out["changes"] = changes
        out["applied"] = [gm.change_text(c) for c in changes if gm.change_key(c) in applied]
        out["now"] = {g: {k: {"call": v["call"], "status": v["status"]} for k, v in c["lanes"].items()}
                      for g, c in new.calls.items()}
        out["findings"] = [f.to_dict() | {"key": ws.findings.key(f)} for f in new.findings]
        out["instruction"] = ("The scientist's corrections are applied and recorded (artifact IDs are the same; corrected "
                              "calls carry the status 'corrected in review'). Rewrite tables and the report from the new "
                              "values; mention the review in the report.")
    elif response["decision"] == "reject":
        out["instruction"] = ("The scientist rejected the gel analysis. Read their comment, redo the steps it is about "
                              "(lanes, ladder, expected sizes, controls), and call review_gel again.")
    else:
        out["instruction"] = "Approved as it is. Continue; mention in the report that the calls were reviewed."
    return out


INTERACTIVE_TOOLS.add("review_gel")


# ------------------------------------------------------------------ new versions without the model (revise.regate)
def _regate_hook(ws, name, args, changes):
    if not name.startswith("gel_"):
        return None
    return gm.apply_changes_to_call(name, args, changes)


def _register():
    import sys
    rev = sys.modules.get("benchanalyst.revise")
    if rev is not None and not hasattr(rev, "REVIEW_TOOLS"):   # revise mid-import: it calls this once complete
        return False
    from . import revise
    from . import tools as T
    revise.SKIP_ON_REPLAY.add("review_gel")
    if _regate_hook not in revise.CHANGE_HOOKS:
        revise.CHANGE_HOOKS.append(_regate_hook)
    for k in gm.CHANGE_KINDS:
        revise.CHANGE_TEXT[k] = gm.change_text
    if not any(r[0] == "review_gel" for r in T.REVIEW_FOR):   # the review a finished interactive run must offer
        T.REVIEW_FOR = T.REVIEW_FOR + (("review_gel", "gel", "gel.review",
                                        lambda ws: "gel" in ws.assays and bool(ws.assays["gel"].calls
                                                                              or ws.assays["gel"].digests)),)
    if not any(r[0] == "review_gel" for r in revise.REVIEW_TOOLS):   # "Adjust" on a finished analysis
        revise.REVIEW_TOOLS = revise.REVIEW_TOOLS + (("review_gel", lambda ws: "gel" in ws.assays and bool(
            ws.assays["gel"].calls or ws.assays["gel"].digests)),)
    return True


_register_with_revise = _register   # the name revise looks for when it completes
_register()
