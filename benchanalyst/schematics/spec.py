"""The schematic spec: the figure's logic as data, small enough for any model to write and any person to edit.

A spec says WHAT is in the figure (subjects, groups and timepoints; constructs, exons and domains; compartments,
molecules and how they act on each other; the stages of a concept) and never WHERE: the layouts (layouts/*.py)
place everything. What a person moves or relabels by hand is kept apart in "overrides", keyed by element id, so the
logic can change and the hand edits survive a re-layout.

Six kinds:

    experiment   who (subjects, groups), what happens when (a timeline or a chain of steps), and what is measured
    sequence     tracks: genetic constructs (SBOL Visual parts), genes (exons, introns, sites), proteins (domains,
                 sites, mutations) and residue sequences
    model        a working model: compartments (extracellular, membrane, cytoplasm, nucleus ...), entities and their
                 relations (activates, inhibits, binds, translocates ...), with hypothesised steps dashed
    concept      a claim, graphical abstract or study overview: stages as cards (title, icon, caption) joined by
                 labelled arrows, grouped in phases, with a conclusion
    abstract     a graphical abstract (the square first-page working model of a Cell paper): panels of items in
                 one of Cell's arrangements (bands, compare, flow, zoom, timeline, hub), with a headline, numbered
                 steps, a table of outcomes, a key and a take-home band
    argument     a claim and its evidence (the figure of a Claude Conjectures page): panel a draws the claim, as
                 cases set side by side with what is seen solid and what is proposed dashed; panels b, c ... each
                 give one piece of evidence as a small bar chart with its control

Common fields: kind, title, style (a style key or tokens), theme (a colour theme, themes.py), size ({"preset"} or
{"w_mm", "h_mm"}), extras (free glyphs: [{id, glyph, label, x, y, w}] in mm from the top left), notes ([{id, text, x,
y, size}]), overrides ({element id: {dx, dy, label, color, hidden, scale}}, dx/dy in pt).

    normalize(raw) -> (spec, notes)     parse a model's reply (JSON in prose, fences, trailing commas, synonyms),
                                        fill ids and defaults, map unknown glyphs to the nearest; notes say what changed
    validate(spec) -> [problem]         what is still wrong, each {path, message, fix}: [] when the spec renders as meant
    guide(kind=None) -> str             the spec, for a model's system prompt (short enough for a local 27B model)
    SIZES                               the page sizes, with where each number comes from
"""

import copy
import json
import re

from . import glyphs as G
from . import styles as S

KINDS = ("experiment", "sequence", "model", "concept", "abstract", "argument")

# page sizes in mm. Widths are the journals' column widths; graphical abstracts are as the journals' artist pages gave
# them when written (verified: False: confirm on the journal's current guide before submitting).
SIZES = {
    "single": {"w_mm": 89, "name": "One column (Nature, 89 mm)", "verified": True},
    "onehalf": {"w_mm": 120, "name": "1.5 columns (Nature, 120 mm)", "verified": True},
    "double": {"w_mm": 183, "name": "Two columns (Nature, 183 mm)", "verified": True},
    "cell_single": {"w_mm": 85, "name": "One column (Cell Press, 85 mm)", "verified": True},
    "cell_double": {"w_mm": 174, "name": "Two columns (Cell Press, 174 mm)", "verified": True},
    "science_single": {"w_mm": 57, "name": "One column (Science, 5.7 cm)", "verified": True},
    "science_double": {"w_mm": 121, "name": "Two columns (Science, 12.1 cm)", "verified": True},
    "abstract": {"w_mm": 140, "h_mm": 140, "name": "Graphical abstract (square)", "verified": False},
    "argument": {"w_mm": 141, "name": "Claim and evidence (141 mm)", "verified": True},
    "slide": {"w_mm": 254, "h_mm": 142.9, "name": "Slide (16:9)", "verified": True},
    "poster_panel": {"w_mm": 280, "name": "Poster panel (280 mm)", "verified": True},
}
DEFAULT_SIZE = {"experiment": "double", "sequence": "double", "model": "onehalf", "concept": "double",
                "abstract": "abstract", "argument": "argument"}

RELATIONS = {
    # type: (line, head, meaning)
    "activates": ("solid", "arrow", "A activates or leads to B"),
    "inhibits": ("solid", "tbar", "A inhibits or represses B"),
    "binds": ("solid", "dot", "A binds B (a complex forms)"),
    "phosphorylates": ("solid", "arrow", "A phosphorylates B (B shows a P)"),
    "ubiquitinates": ("solid", "arrow", "A ubiquitinates B (B shows Ub)"),
    "cleaves": ("solid", "arrow", "A cleaves B"),
    "catalyzes": ("solid", "circle", "A catalyses a reaction of B"),
    "converts": ("solid", "arrow", "A is converted into B"),
    "translocates": ("dashed", "arrow", "A moves to B's place (e.g. into the nucleus)"),
    "secretes": ("solid", "arrow", "A releases B"),
    "expresses": ("solid", "arrow", "gene A makes RNA or protein B"),
    "recruits": ("solid", "arrow", "A brings B to it"),
    "degrades": ("solid", "tbar", "A degrades B"),
    "associates": ("solid", "none", "A and B are associated (no direction)"),
    "reversible": ("solid", "equil", "A and B interconvert (two half arrows, one each way)"),
}
REL_ALIASES = {
    "activate": "activates", "activation": "activates", "stimulates": "activates", "induces": "activates",
    "promotes": "activates", "upregulates": "activates", "increases": "activates", "leads to": "activates",
    "causes": "activates", "arrow": "activates", "->": "activates", "positive": "activates", "signals": "activates",
    "inhibit": "inhibits", "inhibition": "inhibits", "represses": "inhibits", "blocks": "inhibits",
    "suppresses": "inhibits", "downregulates": "inhibits", "decreases": "inhibits", "negative": "inhibits",
    "-|": "inhibits", "antagonizes": "inhibits", "bind": "binds", "binding": "binds", "interacts": "binds",
    "complexes with": "binds", "phosphorylation": "phosphorylates", "phosphorylate": "phosphorylates",
    "ubiquitination": "ubiquitinates", "cleave": "cleaves", "cleavage": "cleaves", "catalysis": "catalyzes",
    "catalyses": "catalyzes", "conversion": "converts", "becomes": "converts", "produces": "converts",
    "translocation": "translocates", "moves": "translocates", "enters": "translocates", "imports": "translocates",
    "secretion": "secretes", "releases": "secretes", "transcribes": "expresses", "transcription": "expresses",
    "translates": "expresses", "encodes": "expresses", "expression": "expresses", "recruitment": "recruits",
    "degradation": "degrades", "association": "associates", "correlates": "associates", "line": "associates",
}

COMPARTMENTS = {
    # type: (band order, role of the fill, label)
    "extracellular": (0, "neutral", "Extracellular"),
    "membrane": (1, "membrane", "Plasma membrane"),
    "cytoplasm": (2, "cell", "Cytoplasm"),
    "mitochondrion": (3, "mitochondrion", "Mitochondrion"),
    "er": (3, "organelle", "Endoplasmic reticulum"),
    "golgi": (3, "organelle", "Golgi"),
    "endosome": (3, "organelle", "Endosome"),
    "lysosome": (3, "accent", "Lysosome"),
    "nucleus": (4, "nucleus", "Nucleus"),
    "cell": (2, "cell", "Cell"),
    "region": (2, "neutral", ""),
}
COMP_ALIASES = {"outside": "extracellular", "extracellular space": "extracellular", "ecm": "extracellular",
                "plasma membrane": "membrane", "cell membrane": "membrane", "pm": "membrane", "cytosol": "cytoplasm",
                "intracellular": "cytoplasm", "nuclear": "nucleus", "mitochondria": "mitochondrion",
                "endoplasmic reticulum": "er"}

TRACKS = ("construct", "fusion", "gene", "protein", "genome", "residues", "drawing")
FUSION_KINDS = ("tag", "site", "linker", "signal", "protein", "fp", "domain", "reporter", "other")
TRACK_ALIASES = {"boxes": "fusion", "protein construct": "fusion", "expression construct": "fusion",
                 "fusion protein": "fusion", "orf": "fusion", "plasmid": "construct", "vector": "construct", "cassette": "construct", "genetic": "construct",
                 "locus": "gene", "transcript": "gene", "exons": "gene", "domain": "protein", "domains": "protein",
                 "sequence": "residues", "aa": "residues", "dna sequence": "residues", "alignment": "residues",
                 "map": "genome", "orfs": "genome", "genome map": "genome", "viral genome": "genome",
                 "chromosome": "genome", "bar": "protein", "domain map": "protein", "glyph": "drawing",
                 "icon": "drawing", "rna": "drawing", "structure": "drawing"}
SITE_MARKERS = ("tick", "lollipop", "triangle", "star", "box", "arrow", "none")
SEGMENTS = {"butted": "butted", "contiguous": "butted", "abutting": "butted", "joined": "butted", "flat": "butted",
            "spaced": "spaced", "separate": "spaced", "gapped": "spaced", "rounded": "spaced", "beads": "spaced"}
SITE_KINDS = ("mutation", "ptm", "binding", "cleavage", "guide", "primer", "snp", "deletion", "insertion",
              "loxp", "frt", "label")

EVENT_KINDS = ("point", "period")

_ID = re.compile(r"[^A-Za-z0-9_\-]+")


def slug(s, fallback="x"):
    s = _ID.sub("-", str(s or "").strip()).strip("-").lower()
    return s[:40].strip("-") or fallback


# ------------------------------------------------------------------ parsing a model's reply
def parse_json(text):
    """The first JSON object in text: fences, <think> blocks, trailing commas, // comments and smart quotes
    are tolerated (what local models emit)."""
    if isinstance(text, dict):
        return text
    t = str(text or "")
    t = re.sub(r"<think>.*?</think>", "", t, flags=re.DOTALL)
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", t, re.DOTALL)
    if m:
        t = m.group(1)
    start = t.find("{")
    if start < 0:
        raise ValueError("no JSON object in the reply")
    depth, end, ins, escp = 0, None, False, False
    for i in range(start, len(t)):
        ch = t[i]
        if ins:
            if escp:
                escp = False
            elif ch == "\\":
                escp = True
            elif ch == '"':
                ins = False
            continue
        if ch == '"':
            ins = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    body = t[start:end] if end else t[start:]
    body = body.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    body = re.sub(r"//[^\n\"]*\n", "\n", body)
    body = re.sub(r",\s*([}\]])", r"\1", body)
    try:
        return json.loads(body)
    except ValueError:
        if end is None:   # cut off: close what is open
            opens = body.count("{") - body.count("}")
            arr = body.count("[") - body.count("]")
            return json.loads(body + "]" * max(arr, 0) + "}" * max(opens, 0))
        body2 = re.sub(r"'([^'\n]*)'", r'"\1"', body)
        return json.loads(body2)


# ------------------------------------------------------------------ normalizing
def _list(v):
    if v is None:
        return []
    if isinstance(v, list):
        return v
    if isinstance(v, dict):    # {"id": {...}} -> [{"id": id, ...}]
        return [{"id": k, **(x if isinstance(x, dict) else {"label": x})} for k, x in v.items()]
    return [v]


def _num(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        if isinstance(v, str):
            m = re.search(r"-?\d+(?:\.\d+)?", v)
            if m:
                return float(m.group())
        return default


class _Ids:
    def __init__(self):
        self.used = set()

    def take(self, want, prefix):
        base = slug(want, prefix) if want else prefix
        i, cand = 1, base
        while cand in self.used:
            i += 1
            cand = f"{base}-{i}"
        self.used.add(cand)
        return cand


def _glyph(name, notes, where, default="protein"):
    if not name:
        return default
    g = G.find(name)
    if g:
        return g.name
    n = G.nearest(name, default)
    notes.append(f"{where}: no element named '{name}', drawn as '{n}'")
    return n


MODEL_LAYOUTS = {"cell": "cell", "cells": "cell", "bands": "cell", "flow": "flow", "chain": "flow",
                 "states": "states", "state series": "states", "series": "states", "state_series": "states",
                 "closed": "closed", "outline": "closed", "closed cell": "closed", "cell outline": "closed",
                 "bacterium": "closed", "whole cell": "closed", "cartoon": "cartoon", "in-cell cartoon": "cartoon",
                 "molecular cartoon": "cartoon", "groups": "cartoon"}
_TEXT_NAMES = ("text", "label", "plain", "word", "metabolite text", "none")
_BOX_NAMES = ("box", "statement", "concept", "process", "phenotype", "outcome", "node")


def _side(v):
    return {"left": "left", "west": "left", "right": "right", "east": "right", "top": "top", "north": "top",
            "up": "top", "above": "top", "bottom": "bottom", "south": "bottom", "down": "bottom",
            "below": "bottom"}.get(str(v or "").lower().strip())


def _wall_corner(side, corner=None):
    """A corner of a closed cell: "bottom right", "lower-left", or a side with "corner": the wall (top or bottom)
    and the end of it (left or right); None when no corner is named."""
    words = [_side(w) for w in re.split(r"[^a-z]+", f"{side or ''} {corner or ''}".lower().replace("lower", "bottom")
                                         .replace("upper", "top")) if w]
    v = next((w for w in words if w in ("top", "bottom")), None)
    h = next((w for w in words if w in ("left", "right")), None)
    return (v, h) if v and h else None


def _weight(v):
    """A line weight in pt from a number or a word (light, regular, heavy); None when it is neither."""
    w = {"hairline": .35, "light": .5, "thin": .5, "regular": .75, "normal": .75, "medium": .75, "bold": 1.0,
         "heavy": 1.0, "strong": 1.0, "thick": 1.4}.get(str(v).lower().strip()) or _num(v, 0)
    return max(.25, min(3.0, float(w))) if w and w > 0 else None


def _entity_glyph(gname, notes, where):
    g = str(gname or "").lower().strip()
    if g in _BOX_NAMES:
        return "box"
    if g in _TEXT_NAMES:
        return "text"
    return _glyph(gname, notes, where, "protein")


def _entity_place(where, comps, ids, notes, at):
    """The id of the compartment an entity names (by id, type or a synonym), added when it is a known type."""
    if not where:
        return None
    w = str(where)
    ty = COMP_ALIASES.get(w.lower(), w.lower())
    match = next((c["id"] for c in comps if c["id"] == w or c["type"] == ty), None)
    if not match and ty in COMPARTMENTS and ids is not None:
        comps.append({"id": ids.take(ty, ty), "type": ty, "label": COMPARTMENTS[ty][2], "color": None})
        match = comps[-1]["id"]
        notes.append(f"{at}: compartment '{w}' added")
    return match


def _entity_states(e):
    state = e.get("state") or e.get("states") or e.get("modifications") or []
    if isinstance(state, str):
        state = [s_.strip() for s_ in re.split(r"[,+ ]+", state) if s_.strip()]
    return [_state(s_) for s_ in _list(state) if _state(s_)]


def _model_entity(e, i, ids, notes, comps, alias):
    """One entity of a model, cleaned. alias collects the names a relation may use for it."""
    if isinstance(e, str):
        e = {"label": e}
    want = e.get("id") or e.get("label") or e.get("name")
    eid = ids.take(want, f"e{i + 1}")
    if e.get("id"):                     # an id names its entity whatever another entity's label says ("per", "PER")
        alias[str(e["id"])] = eid
    for k in (e.get("id"), e.get("label"), e.get("name")):
        if k:
            alias.setdefault(str(k), eid)
            alias.setdefault(str(k).lower(), eid)
    rod = str(e.get("shape") or e.get("glyph") or "").lower().strip() in ("rod", "cylinder", "stick")
    g = _entity_glyph((e.get("glyph") if not rod or e.get("shape") else "protein") or (not rod and e.get("shape"))
                      or e.get("type") or e.get("kind"), notes, f"entities[{i}]")
    where = _entity_place(e.get("in") or e.get("compartment") or e.get("location"), comps, ids, notes,
                          f"entities[{i}]")
    if not where and g in G.GLYPHS and G.GLYPHS[g].membrane:
        where = next((c["id"] for c in comps if c["type"] == "membrane"), None)
    # a label given as "" stays empty (a bare shape); only a missing label falls back on the name or the id
    lab = e["label"] if e.get("label") is not None else (e.get("name") or e.get("id") or "")
    ent = {"id": eid, "label": str(lab).strip(), "glyph": g, "in": where, "color": e.get("color"),
           "state": _entity_states(e),
           "knockout": bool(e.get("knockout") or e.get("ko")),
           "highlight": bool(e.get("highlight")), "hypothesis": bool(e.get("hypothesis")),
           "count": max(1, min(4, int(_num(e.get("count"), 1)))),
           "detail": str(e.get("detail") or "")}
    if e.get("label_color") or e.get("text_color"):
        ent["label_color"] = e.get("label_color") or e.get("text_color")
    xy = e.get("at") if isinstance(e.get("at"), (list, tuple)) else e.get("pin")
    if isinstance(xy, (list, tuple)) and len(xy) == 2 and all(_num(v) is not None for v in xy):
        ent["at"] = [max(0.0, min(1.0, float(_num(v)))) for v in xy]     # a place in a closed cell, 0 to 1
    elif isinstance(xy, (list, tuple)):
        notes.append(f"entities[{i}].at: two numbers from 0 to 1 (across, down), left out")
    alg = e.get("along") if e.get("along") is not None else e.get("along_wall")
    if _num(alg) is not None and not isinstance(alg, bool):
        ent["along"] = max(0.0, min(1.0, float(_num(alg))))     # where along its wall, 0 (left, top) to 1
    elif alg is not None:
        notes.append(f"entities[{i}].along: a number from 0 to 1 along the wall, left out")
    at = str((e.get("at") if not isinstance(e.get("at"), (list, tuple)) else "") or e.get("on") or "").lower()
    if any(w in at for w in ("wall", "membrane", "border", "outline", "envelope")) or e.get("wall") is True:
        ent["wall"] = True                          # on the wall of a closed cell, whatever its shape
    if _side(e.get("side")) or _side(at.replace("wall", "").strip()):
        # which wall of a closed cell it sits on (or lies outside of)
        ent["side"] = _side(e.get("side")) or _side(at.replace("wall", "").strip())
    crn = _wall_corner(e.get("side"), e.get("corner")) or _wall_corner(at.replace("wall", ""))
    if crn:                                         # a corner of a closed cell: the wall, and the end of it
        ent["side"], ent["corner"] = crn
    if e.get("outside"):
        ent["outside"] = True                       # in a flow with a container: drawn outside the outline
    if e.get("callouts"):
        ent["callouts"] = _callouts(e["callouts"], g, notes, f"entities[{i}]", _pose(e))
    if _pose(e):
        ent["pose"] = _pose(e)
    big = _num(e.get("size") if not isinstance(e.get("size"), dict) else None, 0) or \
        {"large": 1.5, "big": 1.5, "small": .7}.get(str(e.get("size") or "").lower(), 0)
    if big and abs(big - 1) > .01:
        ent["size"] = max(.5, min(5.0, float(big)))
    if rod:
        ent["shape"] = "rod"                        # a plain cylinder seen from the side (a helix, a peptide)
    ent.update(_m7_wall_fields(e, notes, f"entities[{i}]", rod))
    turn = _num(e.get("angle") if e.get("angle") is not None else e.get("rotate"), 0)
    if turn and -360 <= turn <= 360:
        ent["angle"] = float(turn)                  # turned by so many degrees (clockwise)
    tall = _num(e.get("stretch") if e.get("stretch") is not None else e.get("tall"), 0)
    if tall and abs(tall - 1) > .01:                # drawn that much taller at the same width
        ent["stretch"] = max(.5, min(2.5, float(tall)))
    ent.update(_entity_reactions(e, notes, f"entities[{i}]"))
    parts = []
    for j, p_ in enumerate(_list(e.get("complex") or e.get("parts") or e.get("subunits"))):
        if isinstance(p_, str):                     # the drawn parts of a complex, in contact (layout "cartoon")
            p_ = {"glyph": p_}
        if not isinstance(p_, dict):
            continue
        part = {"glyph": _glyph(p_.get("glyph") or p_.get("shape") or p_.get("type"), notes,
                                f"entities[{i}].complex[{j}]", "protein"),
                "label": str(p_.get("label") or p_.get("name") or "").strip(), "color": p_.get("color")}
        if _num(p_.get("size"), 0) and abs(_num(p_.get("size"), 1) - 1) > .01:
            part["size"] = max(.4, min(3.0, float(_num(p_.get("size"), 1))))
        part.update(_m7_part_place(p_, notes, f"entities[{i}].complex[{j}]"))
        part.update(_m8_part_fields(p_, notes, f"entities[{i}].complex[{j}]"))
        if _pose(p_):
            part["pose"] = _pose(p_)
        if p_.get("glow") or p_.get("halo"):        # a halo behind this part alone
            v_ = p_.get("glow") or p_.get("halo")
            part["pose"] = dict(part.get("pose") or {}, glow=True if v_ is True else str(v_)[:24])
        parts.append(part)
    if len(parts) > 6:
        notes.append(f"entities[{i}].complex: more than 6 parts, the first 6 drawn")
    if parts:
        ent["complex"] = parts[:6]
    apart = e.get("released", e.get("apart"))
    if apart is True or str(apart).strip().lower() in ("true", "yes", "1", "apart", "released"):
        ent["released"] = True                      # its parts drawn apart: a product let go
    elif apart not in (None, False, "", 0, "false", "no"):
        notes.append(f"entities[{i}].released: true or false, not {str(apart)[:20]!r}; left out")
    if str(e.get("caption") or "").strip():
        ent["caption"] = str(e["caption"]).strip()
    loc = e.get("locus") if e.get("locus") is not None else e.get("on_dna")
    if loc is True or str(loc or "").lower().strip() in ("true", "yes", "loop", "locus", "chromosome", "dna"):
        ent["locus"] = True                         # a gene on a drawn loop of DNA, its name in the gene's box
    ent.update(_m8_cartoon_fields(e, loc, notes, f"entities[{i}]"))
    glow = e.get("glow") if e.get("glow") is not None else e.get("halo")
    if glow is True or (isinstance(glow, str) and glow.strip() and glow.strip().lower() not in ("false", "no", "off")):
        ent["glow"] = True if glow is True or glow.strip().lower() in ("true", "yes", "on") else glow.strip()[:24]
    step = e.get("step") if e.get("step") is not None else e.get("number")
    if step is not None and step is not False and str(step).strip():
        ent["step"] = str(int(step) if isinstance(step, float) and step == int(step) else step).strip()[:3]
    return ent


_M7_SHAPES = {"box": "box", "square": "box", "rect": "box", "rectangle": "box", "disc": "disc", "disk": "disc",
              "circle": "disc", "round": "disc", "lozenge": "lozenge", "pill": "lozenge", "stadium": "lozenge",
              "oval": "lozenge", "capsule": "lozenge"}
_M7_FACES = {"inner": "inner", "inside": "inner", "in": "inner", "cytoplasmic": "inner", "inner wall": "inner",
             "inner membrane": "inner", "outer": "outer", "out": "outer", "outer wall": "outer",
             "outer membrane": "outer", "periplasmic": "outer"}
_M7_SIDES = {"left": "left", "right": "right", "above": "above", "over": "above", "top": "above", "up": "above",
             "below": "below", "under": "below", "bottom": "below", "down": "below"}


def _m7_wall_fields(e, notes, at, rod=False):
    """What a protein on the wall of a closed cell may say of its outline: "shape" (box, disc, lozenge), "face"
    (inner or outer: it lies against that line of the wall instead of across it), "width" (as a part of the
    cell's inside) and "exchange_style" (stacked or row: where its second side reaction is written)."""
    out = {}
    shp = str(e.get("shape") or "").lower().strip()
    if not rod and shp in _M7_SHAPES:
        out["shape"] = _M7_SHAPES[shp]
    fc = e.get("face") if e.get("face") is not None else e.get("lies_on")
    if fc is None and str(e.get("on") or "").lower().strip() in _M7_FACES:
        fc = e.get("on")
    if fc is not None:
        if str(fc).lower().strip() in _M7_FACES:
            out["face"] = _M7_FACES[str(fc).lower().strip()]
        else:
            notes.append(f"{at}.face: \"inner\" or \"outer\", left out")
    wd = e.get("width") if e.get("width") is not None else e.get("length")
    if _num(wd) is not None and not isinstance(wd, bool) and float(_num(wd)) > 0:
        out["width"] = max(.02, min(.6, float(_num(wd))))       # as a part of the cell's inside width
    elif wd is not None:
        notes.append(f"{at}.width: a part of the cell's width (0.02 to 0.6), left out")
    xs = e.get("exchange_style") if e.get("exchange_style") is not None else e.get("stack")
    if xs is not None:
        v = str(xs).lower().strip()
        if xs is True or v in ("stacked", "stack", "true", "yes", "beside", "side"):
            out["exchange_style"] = "stacked"
        elif xs is False or v in ("row", "false", "no", "along", "line"):
            out["exchange_style"] = "row"
        else:
            notes.append(f"{at}.exchange_style: \"stacked\" or \"row\", left out")
    return out


def _m7_part_place(p_, notes, at):
    """Where a part of a complex is docked, when the spec says: "at" [x, y] (its centre from the first part's
    centre, in widths and heights of the first part: [0.5, -0.5] is on its upper right corner), "angle" (turned
    clockwise, degrees), "behind" (drawn under the first part)."""
    out = {}
    xy = p_.get("at") if p_.get("at") is not None else p_.get("offset")
    if isinstance(xy, (list, tuple)) and len(xy) == 2 and all(_num(v) is not None for v in xy):
        out["at"] = [max(-3.0, min(3.0, float(_num(v)))) for v in xy]
    elif xy is not None:
        notes.append(f"{at}.at: two numbers (across, down, in sizes of the first part), left out")
    turn = _num(p_.get("angle") if p_.get("angle") is not None else p_.get("rotate"))
    if turn is not None and not isinstance(turn, bool) and turn and -360 <= turn <= 360:
        out["angle"] = float(turn)
    if p_.get("behind") is True or str(p_.get("behind") or "").lower() in ("true", "yes"):
        out["behind"] = True
    return out


_M8_BRANCH = {"up": "up", "above": "up", "top": "up", "upper": "up", "down": "down", "below": "down",
              "bottom": "down", "lower": "down"}
_M8_LONG = ("long", "long loop", "plasmid", "wide", "large", "genome")
_M8_MARKS = {"plain": "plain", "text": "plain", "?": "plain", "letter": "plain", "badge": "badge", "disc": "badge",
             "circle": "badge", "none": "none", "off": "none", "false": "none", "no": "none"}


def _m8_cartoon_fields(e, loc, notes, at):
    """What an entity of a cartoon may say more: "locus": "long" (the loop of DNA drawn long, a plasmid),
    "array": true or its name (a second, plain box on the loop: a repeat array), "branch": "up" | "down" (its
    place in its column: above or below the row's line) and "label_side": "right" (its name beside it on one
    line, after its step number, instead of under it), "above" (over it: the default of a branch "up", so that
    the arrow from the row meets the drawing) or "below"."""
    out = {}
    if str(loc or "").lower().strip() in _M8_LONG:
        out["locus"] = "long"
    arr = next((e[k_] for k_ in ("array", "spacer_array", "crispr_array", "repeats") if e.get(k_) is not None), None)
    if arr is True or str(arr or "").lower().strip() in ("true", "yes"):
        out["array"] = True
    elif isinstance(arr, str) and arr.strip() and arr.strip().lower() not in ("false", "no", "none"):
        out["array"] = arr.strip()[:24]
    elif arr not in (None, False, "", 0, "false", "no", "none"):
        notes.append(f"{at}.array: true or the array's name, left out")
    br = e.get("branch") if e.get("branch") is not None else e.get("lane")
    if br is not None:
        if str(br).lower().strip() in _M8_BRANCH:
            out["branch"] = _M8_BRANCH[str(br).lower().strip()]
        else:
            notes.append(f"{at}.branch: \"up\" or \"down\", left out")
    ls = e.get("label_side") if e.get("label_side") is not None else e.get("name_side")
    if ls is not None:
        v = _M7_SIDES.get(str(ls).lower().strip())
        if v in ("right", "above") or (v == "below" and out.get("branch") == "up"):
            out["label_side"] = v     # (below is said only where it is not the default: on a branch "up")
        elif v != "below":
            notes.append(f"{at}.label_side: \"right\" (beside the drawing, on one line), \"above\" or "
                         "\"below\", left out")
    return out


def _m8_part_fields(p_, notes, at):
    """A part of a complex drawn as loose scraps round it: "scatter": 4 (that many small copies set about the
    complex, each turned its own way; they take no room in the row)."""
    out = {}
    sc = next((p_[k_] for k_ in ("scatter", "loose", "scraps") if p_.get(k_) is not None), None)
    if sc is True:
        out["scatter"] = 4
    elif _num(sc) is not None and not isinstance(sc, bool) and float(_num(sc)) >= 1:
        out["scatter"] = int(max(1, min(8, float(_num(sc)))))
    elif sc not in (None, False, 0, "", "false", "no"):
        notes.append(f"{at}.scatter: a count from 1 to 8, left out")
    tall = p_.get("stretch") if p_.get("stretch") is not None else p_.get("tall")
    if _num(tall) is not None and not isinstance(tall, bool) and float(_num(tall)) > 0:
        if abs(float(_num(tall)) - 1) > .01:
            out["stretch"] = max(.5, min(2.5, float(_num(tall))))     # that much taller at the same width
    elif tall is not None:
        notes.append(f"{at}.stretch: a number (1.5: half as tall again at the same width), left out")
    return out


def _m8_model_top(raw, out, notes):
    """Top-level fields of a model: "shaded": true | false (the parts of drawn complexes with soft shading,
    whatever the style) and "proposed_mark": "plain" | "badge" | "none" (the "?" on a proposed step)."""
    sh = raw.get("shaded") if raw.get("shaded") is not None else raw.get("shading")
    if isinstance(sh, bool) or str(sh).lower().strip() in ("true", "yes", "soft", "on", "false", "no", "off", "flat"):
        out["shaded"] = sh is True or str(sh).lower().strip() in ("true", "yes", "soft", "on")
    elif sh is not None:
        notes.append("shaded: true or false, left out")
    pm = next((raw[k_] for k_ in ("proposed_mark", "question_mark", "hypothesis_mark") if raw.get(k_) is not None),
              None)
    if pm is not None:
        v = _M8_MARKS.get(str(pm).lower().strip())
        if v:
            out["proposed_mark"] = v
        else:
            notes.append("proposed_mark: plain, badge or none; the style's is used")


def _m8_relation_fields(r, rel, notes, at):
    """A relation's "head": false (the line alone, no arrowhead) or true (a relation that ends on another keeps
    the head it would merge without)."""
    hd = r.get("head") if r.get("head") is not None else r.get("arrowhead")
    if hd is None:
        return
    v = str(hd).lower().strip()
    if hd is True or v in ("true", "yes", "arrow", "keep"):
        rel["head"] = True
    elif hd is False or v in ("false", "no", "none", "off", "merge"):
        rel["head"] = False
    else:
        notes.append(f"{at}: head is true or false; left out")


def _m7_relation_fields(r, rel, notes, at):
    """A relation's "sweep" (with a route: the turn as one curve), and "label_side" (left, right, above, below:
    where its label stands by its line)."""
    sw = r.get("sweep") if r.get("sweep") is not None else r.get("curved")
    rt = str(r.get("route") or "").lower()
    if (sw is True or str(sw).lower() in ("true", "yes") or "sweep" in rt or "curve" in rt) \
            and rel.get("route") in ("hv", "vh"):
        rel["sweep"] = True
    on = r.get("at") if r.get("at") is not None else (r["to"].get("at") if isinstance(r.get("to"), dict) else None)
    if _num(on) is not None and not isinstance(on, (bool, list, tuple, dict)):
        rel["at"] = max(.05, min(.95, float(_num(on))))        # where along the other relation's line it ends
    ls = r.get("label_side")
    if ls is not None:
        if str(ls).lower().strip() in _M7_SIDES:
            rel["label_side"] = _M7_SIDES[str(ls).lower().strip()]
        else:
            notes.append(f"{at}: label_side is left, right, above or below; left out")


WIDER = {"single": "onehalf", "onehalf": "double", "cell_single": "cell_double", "science_single": "science_double"}


def _room_for_states(out, notes, per_state=48, side=22):
    """A model drawn as states side by side needs about 48 mm a state (and the compartment names at the left):
    two states in one 89 mm column leave each 37 mm, too little for an element, its name and a labelled arrow,
    so the figure takes the next width of the same journal."""
    if out.get("kind") != "model" or out.get("layout") != "states" or out["size"].get("w_mm") \
            or out["size"].get("scale"):           # (sized by hand: the row is drawn smaller to fit instead)
        return
    n = len(out.get("states") or [])
    pre = out["size"].get("preset")
    need = side + per_state * n
    was = pre
    while pre in WIDER and SIZES[pre]["w_mm"] < need:
        pre = WIDER[pre]
    if pre != was:
        out["size"]["preset"] = pre
        notes.append(f"size: {n} states need about {need} mm; drawn at '{pre}' ({SIZES[pre]['w_mm']} mm) instead "
                     f"of '{was}'")


def _pose(e):
    """How an element is drawn this time (a receptor's loop swung out, a ligand in its pocket): plain values
    handed to the element's drawing, which uses the ones it knows."""
    raw = e.get("pose") or e.get("params") or e.get("options")
    if isinstance(raw, str):
        raw = {"loop": raw}
    if not isinstance(raw, dict):
        return {}
    def plain(v_, n=40):
        return v_ if isinstance(v_, (bool, int, float)) else str(v_)[:n]
    def flat(d_):
        return {str(a)[:24]: plain(b) for a, b in list(d_.items())[:8] if isinstance(b, (bool, int, float, str))}
    out = {}
    for k_, v_ in list(raw.items())[:12]:
        if k_ == "rotate":
            continue
        if isinstance(v_, (bool, int, float, str)):
            out[str(k_)[:24]] = plain(v_, 300 if k_ in ("pdb", "file") else 40)   # a structure's file path
        elif isinstance(v_, (list, tuple)):          # a short list of plain values (the states of several genes),
            got = [plain(x) if isinstance(x, (bool, int, float, str)) else flat(x)   # or of small records (a
                   for x in v_[:12] if isinstance(x, (bool, int, float, str, dict))]  # cell's named receptors)
            out[str(k_)[:24]] = [x for x in got if x != {}]
        elif isinstance(v_, dict):                   # a colour for each named part
            out[str(k_)[:24]] = flat(v_)
    return {k_: v_ for k_, v_ in out.items() if v_ not in ([], {})}


def _entity_reactions(e, notes, at):
    """What a membrane protein does beside its main arrows: "exchange" (a substrate turned into a product at it: a
    small curved arrow inside the membrane), "pumps" (an ion carried through the membrane), and "marks" (a small
    sign at an end of a filament or bar)."""
    out = {}
    ex = []
    for v in _list(e.get("exchange") or e.get("exchanges") or e.get("side_reactions") or e.get("reactions")):
        if isinstance(v, str):
            ab = [t_.strip() for t_ in re.split(r"\s*(?:->|=>|→|>|/)\s*", v) if t_.strip()]
            v = {"in": ab[0], "out": ab[1]} if len(ab) == 2 else {}
        elif isinstance(v, (list, tuple)) and len(v) == 2:
            v = {"in": v[0], "out": v[1]}
        if not isinstance(v, dict):
            continue
        a = v.get("in") if v.get("in") is not None else (v.get("from") or v.get("substrate") or "")
        b = v.get("out") if v.get("out") is not None else (v.get("to") or v.get("product") or "")
        if str(a).strip() and str(b).strip():
            ex.append({"in": str(a).strip(), "out": str(b).strip()})
        else:
            notes.append(f"{at}.exchange: needs both \"in\" and \"out\", left out")
    if len(ex) > 3:
        notes.append(f"{at}.exchange: more than 3 side reactions, the first 3 drawn")
    if ex:
        out["exchange"] = ex[:3]
    pumps = []
    raw = e.get("pumps") if e.get("pumps") is not None else (e.get("pump") or e.get("ions"))
    for v in ([raw] if isinstance(raw, (dict, str)) else _list(raw)):
        if isinstance(v, str):
            v = {"label": v}
        if not isinstance(v, dict) or not str(v.get("label") or v.get("ion") or "").strip():
            continue
        d = str(v.get("direction") or v.get("dir") or "out").lower().strip()
        d = {"in": "in", "inward": "in", "import": "in", "imports": "in", "into": "in", "uptake": "in"}.get(d, "out")
        pm = {"label": str(v.get("label") or v.get("ion")).strip(), "direction": d}
        if str(v.get("at") or "").lower().strip() in ("in", "inside", "inner"):
            pm["at"] = "inside"                 # the ion written at the inner end of the arrow
        pumps.append(pm)
    if pumps:
        out["pumps"] = pumps[:2]
    marks = []
    for v in _list(e.get("marks") or e.get("ends")):
        if isinstance(v, str):
            v = {"text": v}
        if not isinstance(v, dict) or not str(v.get("text") or v.get("label") or "").strip():
            continue
        where = str(v.get("at") or v.get("end") or "end").lower().strip()
        where = {"start": "start", "left": "start", "minus": "start", "pointed": "start", "end": "end",
                 "right": "end", "plus": "end", "barbed": "end", "top": "top", "above": "top", "bottom": "bottom",
                 "below": "bottom"}.get(where)
        if not where:
            notes.append(f"{at}.marks: \"at\" is start, end, top or bottom; set at the end")
            where = "end"
        marks.append({"at": where, "text": str(v.get("text") or v.get("label")).strip()[:4]})
    if marks:
        out["marks"] = marks[:4]
    return out


def _entity_change(v, notes, at, comps):
    """What a state changes on an entity: only the fields given, cleaned as an entity's are."""
    ch = {}
    if v.get("label") is not None:
        ch["label"] = str(v["label"]).strip()
    if v.get("glyph") or v.get("shape"):
        ch["glyph"] = _entity_glyph(v.get("glyph") or v.get("shape"), notes, at)
    if v.get("in") or v.get("compartment") or v.get("location") or v.get("moved_to"):
        where = _entity_place(v.get("in") or v.get("compartment") or v.get("location") or v.get("moved_to"), comps,
                              None, notes, at)
        if where:
            ch["in"] = where
        else:
            notes.append(f"{at}: no such compartment, the entity stays where it is")
    for k in ("color", "label_color", "detail"):
        if v.get(k) is not None:
            ch[k] = v[k]
    for k in ("knockout", "highlight", "hypothesis"):
        if k in v:
            ch[k] = bool(v[k])
    if _pose(v):
        ch["pose"] = _pose(v)
    if "state" in v or "states" in v or "modifications" in v:
        ch["state"] = _entity_states(v)
    if "count" in v:
        ch["count"] = max(1, min(4, int(_num(v.get("count"), 1))))
    if _side(v.get("side")):
        ch["side"] = _side(v.get("side"))
    return ch


_ROUTES = {"hv": "hv", "h": "hv", "horizontal": "hv", "horizontalvertical": "hv", "acrossdown": "hv", "across": "hv",
           "vh": "vh", "v": "vh", "vertical": "vh", "verticalhorizontal": "vh", "downacross": "vh", "down": "vh",
           "loop": "loop", "c": "loop", "arc": "loop", "bow": "loop", "hvsweep": "hv", "vhsweep": "vh",
           "sweephv": "hv", "sweepvh": "vh", "hvcurve": "hv", "vhcurve": "vh", "hvcurved": "hv", "vhcurved": "vh"}


def _model_relations(raw_rels, ids, notes, alias, at, known=()):
    """The relations of a model, cleaned. A relation may end on another relation ("to": {"relation": [from, to]} or
    that relation's own "id"): it is then drawn to the middle of that relation's line. "from" may be a list: the
    sources are gathered by a brace (or a junction) and one arrow leaves it. known: relations read earlier (the
    scene's, when these are a state's) that one of these may end on."""
    def ent(v):
        return alias.get(str(v)) or alias.get(str(v).lower())

    rels, late = [], []
    named = {}
    for i, r in enumerate(_list(raw_rels)):
        if not isinstance(r, dict):
            continue
        src = r.get("from") if r.get("from") is not None else r.get("source")
        if isinstance(r.get("from_all"), list) and len(r["from_all"]) > 1:
            src = r["from_all"]
        dst = r.get("to") if r.get("to") is not None else r.get("target")
        srcs = [ent(v) for v in src] if isinstance(src, (list, tuple)) else [ent(src)]
        srcs = [v for j, v in enumerate(srcs) if v and v not in srcs[:j]]
        on_rel = isinstance(dst, dict) or (isinstance(dst, str) and not ent(dst))
        b = None if on_rel else ent(dst)
        if not srcs or (not b and not on_rel):
            notes.append(f"{at}[{i}]: '{src}' or '{dst}' is not an entity, left out")
            continue
        a = srcs[0]
        ty = str(r.get("type") or r.get("kind") or r.get("relation") or "activates").lower().strip()
        ty = REL_ALIASES.get(ty, ty)
        if ty not in RELATIONS:
            notes.append(f"{at}[{i}]: type '{ty}' drawn as 'activates'")
            ty = "activates"
        rel = {"id": ids.take(r.get("id") or f"rel-{a}-{b or 'on'}", "rel"), "from": a, "to": b, "type": ty,
               "label": str(r.get("label") or ""),
               "hypothesis": bool(r.get("hypothesis") or r.get("hypothetical") or r.get("predicted")
                                  or str(r.get("evidence", "")).lower() in
                                  ("hypothesis", "predicted", "proposed", "conjecture"))}
        if r.get("id"):
            named[str(r["id"])] = rel["id"]
        if r.get("dashed") or str(r.get("line") or "").lower() in ("dashed", "dotted"):
            rel["dashed"] = True                # a line style (something moving, an indirect step), not a claim
        if r.get("color"):
            rel["color"] = r["color"]           # a palette role or a hex: the line, its head and its label
        wt = _weight(r.get("weight") if r.get("weight") is not None else r.get("width"))
        if wt:
            rel["weight"] = wt                  # this arrow's line weight, pt
        elif r.get("weight") is not None:
            notes.append(f"{at}[{i}]: weight is a number of points or light, regular, heavy; left out")
        bnd = r.get("bend") if r.get("bend") is not None else r.get("curve")
        if _num(bnd) is not None and not isinstance(bnd, bool):
            rel["bend"] = max(-3.0, min(3.0, float(_num(bnd))))     # how far the line bows (0 straight, - the
        elif bnd is not None:                                         # other way)
            notes.append(f"{at}[{i}]: bend is a number (0 straight, 0.3 a bow, -0.3 the other way), left out")
        if r.get("route") is not None:          # an elbow: across then down ("hv"), or down then across ("vh")
            rt = _ROUTES.get(str(r["route"]).lower().replace(" ", "").replace("-", "").replace("_", ""))
            if rt:
                rel["route"] = rt
            else:
                notes.append(f"{at}[{i}]: route '{r['route']}' is not known (\"hv\", \"vh\" or \"loop\"), left out")
        _m7_relation_fields(r, rel, notes, f"{at}[{i}]")
        _m8_relation_fields(r, rel, notes, f"{at}[{i}]")
        if r.get("mark"):                       # a sign on the middle of the line: a small crossed circle
            mk = str(r["mark"]).lower().strip()
            if mk in ("cross", "x", "crossed", "crossed circle", "blocked", "block", "junction", "studied", "\u2297"):
                rel["mark"] = "cross"
            else:
                notes.append(f"{at}[{i}]: mark '{r['mark']}' is not known (use \"cross\"), left out")
        if len(srcs) > 1:
            rel["from_all"] = srcs[:4]          # several sources gathered into one arrow
            j = str(r.get("join") or r.get("merge") or "brace").lower()
            rel["join"] = "junction" if j in ("junction", "node", "point", "bus", "line") else "brace"
        step = r.get("step") if r.get("step") is not None else r.get("number")
        if step is not None and str(step).strip() and step is not False:
            rel["step"] = str(int(step) if isinstance(step, float) and step == int(step) else step).strip()[:3]
        if on_rel:
            late.append((i, rel, dst))
        else:
            rels.append(rel)
    for i, rel, dst in late:                    # ends on another relation: found by its id or by its two ends
        pool = [q for q in list(known) + rels if not q.get("to_relation")]
        hit = None
        said = dst
        if isinstance(dst, dict):
            ends = dst.get("relation") or dst.get("rel") or dst.get("between") or [dst.get("from"), dst.get("to")]
            if isinstance(ends, str):
                dst = ends
            elif isinstance(ends, (list, tuple)) and len(ends) == 2:
                want = [ent(ends[0]), ent(ends[1])]
                hit = next((q["id"] for q in pool if [q["from"], q["to"]] == want), None) \
                    or next((q["id"] for q in pool if [q["to"], q["from"]] == want), None)
        if hit is None and isinstance(dst, str):
            hit = named.get(dst) or next((q["id"] for q in pool if q["id"] in (dst, slug(dst))), None)
        if not hit:
            notes.append(f"{at}[{i}]: '{said}' is not an entity or a relation, left out")
            continue
        rel.update(to=hit, to_relation=True)
        rels.append(rel)
    return rels


def _kind_of(raw):
    k = str(raw.get("kind") or raw.get("type") or "").lower().strip()
    k = {"design": "experiment", "experimental design": "experiment", "timeline": "experiment",
         "workflow": "experiment", "protocol": "experiment", "construct": "sequence", "gene": "sequence",
         "protein": "sequence", "genetic": "sequence", "map": "sequence", "mechanism": "model",
         "working model": "model", "pathway": "model", "signaling": "model", "signalling": "model",
         "graphical abstract": "abstract", "abstract": "abstract", "visual abstract": "abstract",
         "ga": "abstract", "first-page model": "abstract", "overview": "concept", "conjecture": "concept",
         "claim": "concept", "hypothesis": "concept", "chain": "concept", "study design": "concept",
         "summary": "concept", "claim and evidence": "argument", "claim + evidence": "argument",
         "claim+evidence": "argument", "evidence": "argument", "conjecture figure": "argument",
         "claim figure": "argument"}.get(k, k)
    if k in ("concept", "") and (raw.get("evidence") or raw.get("cases") or isinstance(raw.get("claim"), dict)):
        k = "argument"           # a claim with cases or evidence charts is the claim-and-evidence figure
    if k == "abstract" and raw.get("stages") and not raw.get("panels"):
        k = "concept"            # stage cards written before graphical abstracts were their own kind
    if k in KINDS:
        return k
    if raw.get("panels") or raw.get("arrangement"):
        return "abstract"
    if raw.get("tracks") or raw.get("parts"):
        return "sequence"
    if raw.get("entities") or raw.get("relations") or raw.get("nodes") or raw.get("edges"):
        return "model"
    if raw.get("timeline") or raw.get("steps") or raw.get("groups") or raw.get("readouts"):
        return "experiment"
    if raw.get("stages") or raw.get("cards") or raw.get("conclusion"):
        return "concept"
    return "model"


def normalize(raw):
    """A clean spec from a model's or a person's spec, with notes on what was changed."""
    notes = []
    raw = copy.deepcopy(parse_json(raw)) if not isinstance(raw, dict) else copy.deepcopy(raw)
    if "spec" in raw and isinstance(raw["spec"], dict) and "kind" not in raw:
        raw = raw["spec"]
    kind = _kind_of(raw)
    ids = _Ids()
    out = {"kind": kind, "title": str(raw.get("title") or "").strip()}
    for k in ("caption", "show_title"):
        if k in raw:
            out[k] = raw[k]
    if raw.get("key") is False and kind != "argument":
        out["key"] = False                   # no seen / proposed key under the figure
    st = raw.get("style")
    if isinstance(st, str) and st not in S.STYLES and not st.startswith("lab-"):   # lab-: a saved lab style
        m = {"nature": "nature", "journal": "nature", "clean": "nature", "flat": "nature", "cell": "cell",
             "graphical": "cell", "line": "line", "outline": "line", "mono": "line", "3d": "soft3d",
             "biorender": "soft3d", "dark": "dark", "anthropic": "conjecture", "minimal": "conjecture"}
        st2 = next((v for k2, v in m.items() if k2 in st.lower()), S.DEFAULT)
        notes.append(f"style: no style '{st}', using '{st2}'")
        st = st2
    out["style"] = st or S.DEFAULT
    th = raw.get("theme", raw.get("colors") if isinstance(raw.get("colors"), str) else None)
    if th not in (None, "", "default", "style"):
        from . import themes
        k = str(th).lower().strip()
        if k in themes.THEMES:
            out["theme"] = k
        elif k in S.CLASSIC_NAMES:           # the style's own measured colours, saturated as printed
            out["theme"] = "classic"
        else:
            notes.append(f"theme: no theme '{th}' ({', '.join(themes.THEMES)}), the style's colours are used")
    size = raw.get("size") or {}
    if isinstance(size, str):
        size = {"preset": size}
    preset = size.get("preset")
    if preset and preset not in SIZES:
        notes.append(f"size: no preset '{preset}', using '{DEFAULT_SIZE[kind]}'")
        preset = None
    out["size"] = {"preset": preset or (None if size.get("w_mm") else DEFAULT_SIZE[kind])}
    for k in ("w_mm", "h_mm"):
        if _num(size.get(k)):
            out["size"][k] = _num(size.get(k))
    sc = _num(size.get("scale") or size.get("zoom") or raw.get("scale"))
    if sc and abs(sc - 1) > .01:
        if not .6 <= sc <= 2:
            notes.append(f"size.scale: {sc:g} is outside 0.6-2, using {max(.6, min(2.0, sc)):g}")
        out["size"]["scale"] = round(max(.6, min(2.0, sc)), 2)
    letter = raw.get("letter") or raw.get("panel_letter") or raw.get("panel")
    if isinstance(letter, str) and 0 < len(letter.strip()) <= 3:
        out["letter"] = letter.strip()
    getattr(_Norm, kind)(raw, out, ids, notes)
    _room_for_states(out, notes)
    out["extras"] = []
    for i, e in enumerate(_list(raw.get("extras"))):
        if isinstance(e, str):
            e = {"glyph": e}
        out["extras"].append({"id": ids.take(e.get("id") or e.get("glyph"), "extra"),
                              "glyph": _glyph(e.get("glyph") or e.get("type"), notes, f"extras[{i}]"),
                              "label": str(e.get("label") or ""), "x": _num(e.get("x"), 10),
                              "y": _num(e.get("y"), 10), "w": _num(e.get("w")), "color": e.get("color"),
                              "rotate": _num(e.get("rotate"))})
    out["notes"] = []
    for i, n in enumerate(_list(raw.get("notes"))):
        if isinstance(n, str):
            n = {"text": n}
        out["notes"].append({"id": ids.take(n.get("id"), "note"), "text": str(n.get("text") or ""),
                             "x": _num(n.get("x"), 5), "y": _num(n.get("y"), 5 + 6 * i), "size": _num(n.get("size")),
                             "color": n.get("color"), "weight": n.get("weight")})
    ov = raw.get("overrides") or {}
    out["overrides"] = {str(k): {kk: vv for kk, vv in v.items()
                                 if kk in ("dx", "dy", "label", "color", "hidden", "scale", "glyph", "size")}
                        for k, v in ov.items() if isinstance(v, dict)}
    return out, notes


class _Norm:
    @staticmethod
    def experiment(raw, out, ids, notes):
        subj = raw.get("subjects") or raw.get("subject") or raw.get("model_system") or {}
        if isinstance(subj, list):
            subj = subj[0] if subj else {}
        if isinstance(subj, str):
            subj = {"label": subj}
        out["subjects"] = {"glyph": _glyph(subj.get("glyph") or subj.get("organism") or subj.get("label") or "mouse",
                                           [], "subjects", "mouse"),
                           "label": str(subj.get("label") or ""), "n": str(subj.get("n") or "")} if subj else None
        if subj and subj.get("color"):
            out["subjects"]["color"] = subj["color"]
        if subj and _pose(subj):
            out["subjects"]["pose"] = _pose(subj)
        if subj and (subj.get("arrow", subj.get("to")) is False or str(subj.get("arrow", subj.get("to")) or "").lower()
                     in ("none", "no", "false", "off")):
            out["subjects"]["arrow"] = False       # no arrow from the subject into the design
        chain = []                                 # a subject drawn as a chain of named parts (a receptor's domains)
        for i, p_ in enumerate(_list(subj.get("parts") or subj.get("domains") or subj.get("chain")) if subj else []):
            if not isinstance(p_, dict):
                p_ = {"label": str(p_)}
            lab = str(p_.get("label") or p_.get("name") or "")
            mem = p_.get("membrane", p_.get("tm", p_.get("transmembrane")))
            chain.append({"id": ids.take(p_.get("id") or lab, f"part{i + 1}"), "label": lab, "color": p_.get("color"),
                          "membrane": bool(mem) and str(mem).lower() not in ("false", "no", "0")})
            g_ = p_.get("glyph") or p_.get("icon")
            sh = str(p_.get("shape") or "").lower().strip()
            if g_ and str(g_).lower() in _Norm.EXP_PART_SHAPES and not sh:
                g_, sh = None, str(g_).lower()     # a shape named as the glyph
            if g_:                                 # an element drawn in the part's place
                chain[-1]["glyph"] = _glyph(g_, notes, f"subjects.parts[{i}]")
                if _pose(p_):
                    chain[-1]["pose"] = _pose(p_)
            if sh:
                if _Norm.EXP_PART_SHAPES.get(sh):
                    if _Norm.EXP_PART_SHAPES[sh] != "box":
                        chain[-1]["shape"] = _Norm.EXP_PART_SHAPES[sh]
                else:
                    notes.append(f"subjects.parts[{i}].shape: no shape '{p_.get('shape')}' (box, oval, pair: two "
                                 "lobes joined by a looped linker), drawn as a box")
            fl = p_.get("fill", False if p_.get("outline") is True else None)
            if fl is False or str(fl).lower() in ("false", "none", "no", "outline", "white"):
                chain[-1]["fill"] = False          # outline only, in the part's colour as given
            elif fl not in (None, True) and str(fl).lower() not in ("true", "yes", "tint"):
                notes.append(f"subjects.parts[{i}].fill: '{fl}' is not true or false, drawn filled")
            for k_ in p_:
                if k_ not in ("id", "label", "name", "color", "membrane", "tm", "transmembrane", "glyph", "icon",
                              "shape", "fill", "outline", "pose", "params", "options"):
                    notes.append(f"subjects.parts[{i}].{k_}: not a field of a part, left out")
        if chain:
            out["subjects"]["parts"] = chain[:12]
            if len(chain) > 12:
                notes.append("subjects.parts: more than 12 parts, the rest left out")
        out["groups"] = _Norm._experiment_groups(raw.get("groups") or raw.get("arms") or raw.get("conditions"), ids)
        many = [t for t in _list(raw.get("timelines") or raw.get("studies")) if isinstance(t, (dict, list))]
        tl = raw.get("timeline") or {}
        if isinstance(tl, list) and tl and all(isinstance(t, dict) and ("events" in t or "ticks" in t) for t in tl):
            many, tl = many or tl, {}              # "timeline": [two timelines] means "timelines"
        if len(many) == 1 and not tl:
            many, tl = [], many[0]
        if isinstance(tl, list):
            tl = {"events": tl}
        out["timeline"] = None
        if many:
            if tl:
                notes.append("timeline: left out, the figure draws its timelines")
            lines = []
            for i, t_ in enumerate(many):
                t_ = {"events": t_} if isinstance(t_, list) else t_
                own = t_.get("groups") or t_.get("arms")
                if own:
                    gs_ = _Norm._experiment_groups(own, ids)
                elif i == 0 or not out["groups"]:
                    gs_ = out["groups"]
                else:                              # shared groups: each timeline draws its own copy of the rows
                    gs_ = [dict(g, id=ids.take(f"{g['id']}-{i + 1}", f"group{i + 1}")) for g in out["groups"]]
                gref = {}
                for g, g0 in zip(gs_, out["groups"] if not own else gs_):
                    for key in (g0["id"], g0["label"], g["id"], g["label"]):
                        gref.setdefault(str(key), g["id"])
                one = _Norm._experiment_timeline(t_, [], gref, ids, notes, f"timelines[{i}]")
                if not one:
                    notes.append(f"timelines[{i}]: no events and no ticks, left out")
                    continue
                one["id"] = ids.take(t_.get("id") or t_.get("title") or t_.get("label"), f"timeline{i + 1}")
                if raw.get("lanes") and gs_:
                    one["lanes"] = True
                one["groups"] = gs_
                lines.append(one)
            out["groups"] = []
            if lines:
                out["timelines"] = lines[:6]
        else:
            gref = {}
            for g in out["groups"]:
                gref.setdefault(g["id"], g["id"])
            for g in out["groups"]:
                gref.setdefault(g["label"], g["id"])
            if isinstance(tl, dict) and raw.get("timeline_share") and "share" not in tl:
                tl = dict(tl, share=raw["timeline_share"])
            out["timeline"] = _Norm._experiment_timeline(tl, raw.get("events"), gref, ids, notes, "timeline")
            if out["timeline"] and raw.get("lanes"):
                out["timeline"]["lanes"] = True
        _Norm._experiment_steps(raw, out, ids, notes)
        _Norm._experiment_apparatus(raw, out, ids, notes)
        v = raw.get("arrows", raw.get("flow_arrow", raw.get("arrow_style")))
        if v is not None:
            a_ = _Norm.EXP_ARROWS.get(str(v).lower().strip())
            if a_:
                out["arrows"] = a_
            else:
                notes.append(f"arrows: no arrow form '{v}' (block or line), using the style's")
        v = raw.get("arrow_tone", raw.get("arrow_color", raw.get("arrows_tone")))
        if v is not None:                          # block arrows: solid dark grey with a slim shaft, or pale
            t_ = {"dark": "dark", "solid": "dark", "grey": "dark", "gray": "dark", "black": "dark", "pale": "pale",
                  "light": "pale"}.get(str(v).lower().strip())
            if t_ == "dark":
                out["arrow_tone"] = "dark"
            elif not t_:
                notes.append(f"arrow_tone: '{v}' is not dark or pale, drawn pale")
        v = raw.get("arrow_label_side", raw.get("arrow_labels_at", raw.get("arrow_labels_side")))
        if v is not None:                          # the words of a block arrow: inside it, or over it
            s_ = {"above": "above", "over": "above", "top": "above", "inside": "inside", "in": "inside"}.get(
                str(v).lower().strip())
            if s_ == "above":
                out["arrow_label_side"] = "above"
            elif not s_:
                notes.append(f"arrow_label_side: '{v}' is not above or inside, set inside")
        v = next((raw[k_] for k_ in ("numbering", "numbers", "step_numbers", "numbered") if k_ in raw), None)
        if v is not None:
            n_ = _Norm.EXP_NUMBERING.get(v if isinstance(v, bool) else str(v).lower().strip())
            if n_:
                out["numbering"] = n_
            else:
                notes.append(f"numbering: no form '{v}' (circle, badge, tint, plain or none), using the style's")
        v = raw.get("number_color", raw.get("number_colour", raw.get("numbers_color")))
        if isinstance(v, str) and v.strip():       # the disc of a "tint" number: a pale tint of this colour
            out["number_color"] = v.strip()[:24]
        elif v not in (None, ""):
            notes.append("number_color: a colour is '#hex' or a name, left out")
        v = raw.get("headings", raw.get("step_headings", raw.get("heading")))
        if v is not None:
            h_ = _Norm.EXP_HEADINGS.get(v if isinstance(v, bool) else str(v).lower().strip())
            if h_:
                out["headings"] = h_
            else:
                notes.append(f"headings: no form '{v}' (bar, plain or caption), using caption")
        v = raw.get("heading_row", raw.get("headings_at", raw.get("heading_at", raw.get("headings_row"))))
        if v is not None:                          # the headings in one row along the top, or each on its step
            r_ = {"top": "top", "row": "top", "above": "top", "first": "top", "one": "top", "true": "top",
                  "step": "step", "steps": "step", "each": "step", "own": "step", "false": "step"}.get(
                      str(v).lower().strip())
            if r_:
                out["heading_row"] = r_
            else:
                notes.append(f"heading_row: '{v}' is not top or step, chosen by the layout")
        if raw.get("compact") is True or str(raw.get("compact") or "").lower() in ("true", "yes", "tight"):
            out["compact"] = True                  # a workflow's arms drawn compact: names and captions wrap sooner
        v = raw.get("title_weight", raw.get("title_style"))
        if v is not None:                          # a shown title: its weight and where it stands on its line
            w_ = _Norm.EXP_WEIGHT.get(str(v).lower().strip())
            if w_:
                out["title_weight"] = w_
            else:
                notes.append(f"title_weight: '{v}' is not bold or regular, set by the style")
        v = raw.get("title_align", raw.get("title_at"))
        if v is not None:
            a_ = {"left": "left", "start": "left", "center": "center", "centre": "center", "middle": "center",
                  "right": "right", "end": "right"}.get(str(v).lower().strip())
            if a_ in ("center", "right"):
                out["title_align"] = a_
            elif not a_:
                notes.append(f"title_align: '{v}' is not left, center or right, set at the left")
        v = raw.get("arrow_labels", raw.get("arrow_label_size", raw.get("caption_size")))
        if v is not None:                          # the words on a workflow's arrows: small, or at the label size
            a_ = {"label": "label", "large": "label", "big": "label", "labels": "label", "normal": "label",
                  "small": "small", "caption": "small"}.get(str(v).lower().strip())
            if a_:
                out["arrow_labels"] = a_
            else:
                notes.append(f"arrow_labels: '{v}' is not label or small, set by the style")
        v = raw.get("heading_style", raw.get("stage_headings"))
        if v is not None:                          # how a stage's heading is set
            words = [w_ for w_ in ("bold", "italic", "regular") if w_ in str(v).lower().replace("normal", "regular")]
            if words:
                out["heading_style"] = " ".join(words)
            else:
                notes.append(f"heading_style: '{v}' is not bold, italic, bold italic or regular, set by the style")
        v = raw.get("workflow_at", raw.get("steps_at", raw.get("workflow_side")))
        if v is not None:
            w_ = {"left": "left", "before": "left", "beside": "left", "above": "above", "top": "above",
                  "over": "above"}.get(str(v).lower().strip())
            if w_:
                out["workflow_at"] = w_
            else:
                notes.append(f"workflow_at: no place '{v}' (left or above), chosen by the layout")
        v = raw.get("icons", raw.get("icon_style"))
        if v is not None:
            if str(v).lower().strip() in ("line", "lines", "line art", "lineart", "outline", "outlines", "mono"):
                out["icons"] = "line"
            elif str(v).lower().strip() not in ("style", "default", "filled", "colour", "color"):
                notes.append(f"icons: no icon form '{v}' (line), drawn in the style's own")
        n_tl = len(out.get("timelines") or []) or (1 if out.get("timeline") else 0)
        out["readouts"] = []
        for i, r in enumerate(_list(raw.get("readouts") or raw.get("assays") or raw.get("measurements"))):
            if isinstance(r, str):
                r = {"label": r}
            times = [_num(t) for t in _list(r.get("t") if r.get("t") is not None else r.get("times") or r.get("at"))]
            out["readouts"].append({"id": ids.take(r.get("id") or r.get("label"), f"readout{i + 1}"),
                                    "label": str(r.get("label") or r.get("name") or ""),
                                    "glyph": _glyph(r.get("glyph") or r.get("icon") or r.get("label"), [],
                                                    f"readouts[{i}]", "bar_chart"),
                                    "detail": str(r.get("detail") or ""), "color": r.get("color"),
                                    "t": sorted({t for t in times if t is not None}) if n_tl else []})
            if _pose(r):
                out["readouts"][-1]["pose"] = _pose(r)
            z = _num(r.get("size", r.get("icon_size")))
            if z and abs(z - 1) > .01:             # an image tile as a readout: drawn that much larger
                out["readouts"][-1]["size"] = round(max(.5, min(5.0, z)), 2)
            which = _num(r.get("timeline"))        # with several timelines: the one (1, 2 ...) its times are on
            if which and 1 < which <= n_tl:
                out["readouts"][-1]["timeline"] = int(which)

    @staticmethod
    def _experiment_apparatus(raw, out, ids, notes):
        """An apparatus drawn as a plan: "chambers" joined by "channels", with "spans" measured under it."""
        ref, chambers = {}, []
        for i, c in enumerate(_list(raw.get("chambers") or raw.get("compartments") or raw.get("rooms"))):
            if not isinstance(c, dict):
                c = {"label": str(c)}
            label = str(c.get("label") or c.get("name") or "")
            ch = {"id": ids.take(c.get("id") or label, f"chamber{i + 1}"), "label": label,
                  "w": round(max(.2, min(8.0, _num(c.get("w", c.get("width")), 1.5))), 2),
                  "h": round(max(.2, min(6.0, _num(c.get("h", c.get("height")), 1.0))), 2)}
            has = c.get("contains") or c.get("holds") or c.get("content") or c.get("glyph")
            if isinstance(has, str):
                has = {"glyph": has, "count": c.get("count")}
            held = []                              # what the chamber holds: one kind, or a list of them
            for j, h_ in enumerate(([has] if isinstance(has, (dict, str)) else _list(has))
                                   + _list(c.get("contains_more"))):
                if isinstance(h_, str):
                    h_ = {"glyph": h_}
                if not (isinstance(h_, dict) and (h_.get("glyph") or h_.get("icon"))):
                    continue
                n = _num(h_.get("count", h_.get("n")), 1)
                one = {"glyph": _glyph(h_.get("glyph") or h_.get("icon"), notes, f"chambers[{i}].contains"),
                       "count": int(max(1, min(60, n)))}
                if _pose(h_):
                    one["pose"] = _pose(h_)
                if h_.get("color"):
                    one["color"] = h_["color"]
                z = _num(h_.get("size", h_.get("scale")))
                if z and abs(z - 1) > .01:         # drawn that much larger than the plan would draw it
                    if not .4 <= z <= 4:
                        notes.append(f"chambers[{i}].contains.size: {z:g} is outside 0.4-4, "
                                     f"using {max(.4, min(4.0, z)):g}")
                    one["size"] = round(max(.4, min(4.0, z)), 2)
                at_ = str(h_.get("at") or h_.get("place") or h_.get("side") or "").lower().strip()
                if at_:                            # where one thing stands in its chamber
                    pl = {"left": "left", "right": "right", "top": "top", "above": "top", "bottom": "bottom",
                          "below": "bottom", "center": "center", "centre": "center", "middle": "center"}.get(at_)
                    if pl and pl != "center":
                        one["at"] = pl
                    elif not pl:
                        notes.append(f"chambers[{i}].contains.at: '{h_.get('at') or at_}' is not left, right, top, "
                                     "bottom or center, drawn in the middle")
                held.append(one)
            if held:
                ch["contains"] = held[0]
            if held[1:]:
                ch["contains_more"] = held[1:4]
            sd = str(c.get("label_side") or c.get("label_at") or "").lower()
            sd = "inside" if sd in ("inside", "in", "center", "centre") else _Norm.EXP_SIDE.get(sd)
            if sd:
                ch["label_side"] = sd
            if str(c.get("shape") or "").lower() in ("round", "rounded", "circle", "oval", "pill"):
                ch["shape"] = "round"
            if c.get("color"):
                ch["color"] = c["color"]
            chambers.append(ch)
            for key in (c.get("id"), label, ch["id"]):
                if key and str(key) not in ref:
                    ref[str(key)] = ch["id"]
        arr = str(raw.get("arrangement") or raw.get("layout") or "").lower()
        if arr in ("apparatus", "plan", "device", "maze", "floor plan") and not chambers:
            notes.append('arrangement: an apparatus needs "chambers", drawn as a workflow or timeline instead')
        if not chambers:
            return
        out["arrangement"] = "apparatus"
        out["chambers"] = chambers[:24]
        channels = []
        for i, c in enumerate(_list(raw.get("channels") or raw.get("tubes") or raw.get("pipes"))):
            if not isinstance(c, dict):
                continue
            ends = {}
            for key, names in (("from", ("from", "source")), ("to", ("to", "target", "into"))):
                got = next((c[n_] for n_ in names if c.get(n_) is not None), None)
                ends[key] = []
                for x in _list(got) if not isinstance(got, dict) else [got.get("id")]:
                    if str(x) in ref and ref[str(x)] not in ends[key]:
                        ends[key].append(ref[str(x)])
                    elif str(x).lower() not in ("", "in", "out", "inlet", "outlet", "outside", "open", "none"):
                        notes.append(f"channels[{i}].{key}: no chamber '{x}', left open")
            if not ends["from"] and not ends["to"]:
                notes.append(f"channels[{i}]: joins no chamber, left out")
                continue
            ch = {"id": ids.take(c.get("id"), f"channel{i + 1}"), "from": ends["from"], "to": ends["to"],
                  "label": str(c.get("label") or c.get("name") or "")}
            for key, lo, hi in (("w", .08, 1.0), ("length", 0.0, 3.0)):
                v = _num(c.get(key, c.get("width") if key == "w" else None))
                if v is not None:
                    ch[key] = round(max(lo, min(hi, v)), 2)
            a_ = str(c.get("arrow") if c.get("arrow") is not None else "").lower()
            if a_ in ("in", "out", "none", "false", "no"):
                ch["arrow"] = a_ if a_ in ("in", "out") else "none"
            sd = _Norm.EXP_SIDE.get(str(c.get("side") or "").lower())
            if sd:
                ch["side"] = sd
            channels.append(ch)
        out["channels"] = channels[:40]
        spans = []
        for i, s_ in enumerate(_list(raw.get("spans") or raw.get("dimensions") or raw.get("measures"))):
            a, b = (ref.get(str(s_.get(k_))) for k_ in ("from", "to")) if isinstance(s_, dict) else (None, None)
            if not a or not b:
                notes.append(f"spans[{i}]: a span runs from one chamber to another, left out")
                continue
            spans.append({"id": ids.take(s_.get("id"), f"span{i + 1}"), "from": a, "to": b,
                          "label": str(s_.get("label") or s_.get("text") or "")})
        if spans:
            out["spans"] = spans[:8]

    @staticmethod
    def _experiment_groups(raw_groups, ids):
        out = []
        for i, g in enumerate(_list(raw_groups)):
            if isinstance(g, str):
                g = {"label": g}
            if not isinstance(g, dict):
                continue
            out.append({"id": ids.take(g.get("id") or g.get("label"), f"group{i + 1}"),
                        "label": str(g.get("label") or g.get("name") or g.get("id") or f"Group {i + 1}"),
                        "color": g.get("color"), "n": str(g.get("n") or ""),
                        "detail": str(g.get("detail") or g.get("treatment") or "")})
        return out

    @staticmethod
    def _experiment_timeline(tl, fallback, gref, ids, notes, where):
        """One timeline in its stored form, or None when it has neither events nor ticks. gref: the group each
        name an event may use (an id or a label) stands for."""
        def _uniq(xs):
            return [x for i_, x in enumerate(xs) if x not in xs[:i_]]
        events, ticks_in = [], []
        for i, e in enumerate(_list(tl.get("events") or fallback)):
            if isinstance(e, str):
                e = {"label": e, "t": i}
            t0 = _num(e.get("t", e.get("time", e.get("day", e.get("start")))), float(i))
            t1 = _num(e.get("t_end", e.get("end", e.get("until"))))
            ev = {"id": ids.take(e.get("id") or e.get("label"), f"ev{i + 1}"), "t": t0,
                  "label": str(e.get("label") or e.get("name") or ""),
                  "kind": "period" if t1 is not None and t1 > t0 else "point",
                  "glyph": _glyph(e.get("glyph") or e.get("icon"), notes, f"{where}.events[{i}]", "")
                  if (e.get("glyph") or e.get("icon")) else "",
                  "groups": _uniq([gref[str(g)] for g in _list(e.get("groups", e.get("group")))
                                    if str(g) in gref]), "detail": str(e.get("detail") or ""),
                  "color": e.get("color")}
            mk = str(e.get("marker") or e.get("mark") or "").lower()
            if mk in ("up", "down", "dot", "diamond", "none"):
                ev["marker"] = mk
            if ev["groups"] and str(e.get("inside") or e.get("dose") or "").strip():
                ev["inside"] = str(e.get("inside") or e.get("dose")).strip()[:6]      # words set inside its mark
            if _pose(e) and ev["glyph"]:
                ev["pose"] = _pose(e)
            sz = _num(e.get("size", e.get("icon_size")))
            if sz and ev["glyph"] and abs(sz - 1) > .01:      # an icon drawn larger or smaller than the others
                if not .5 <= sz <= 5:
                    notes.append(f"{where}.events[{i}].size: {sz:g} is outside 0.5-5, using {max(.5, min(5.0, sz)):g}")
                ev["size"] = round(max(.5, min(5.0, sz)), 2)
            tall = _num(e.get("tall", e.get("stretch")))
            if tall and ev["glyph"] and abs(tall - 1) > .01:      # its drawing that much taller than its element is
                if not .6 <= tall <= 1.8:
                    notes.append(f"{where}.events[{i}].tall: {tall:g} is outside 0.6-1.8, "
                                 f"using {max(.6, min(1.8, tall)):g}")
                ev["tall"] = round(max(.6, min(1.8, tall)), 2)
            side = _Norm.EXP_SIDE.get(str(e.get("side") or e.get("position") or "").lower())
            if side in ("above", "below"):
                ev["side"] = side
            v = e.get("icon_side", e.get("glyph_side", e.get("icon_at", "left" if e.get("beside") is True else None)))
            if v not in (None, "") and ev["glyph"]:    # with boxes: its drawing beside its box, not over it
                sd = {"left": "left", "beside": "left", "before": "left", "right": "right", "after": "right"}.get(
                    str(v).lower().strip())
                if sd:
                    ev["icon_side"] = sd
                elif str(v).lower().strip() not in ("above", "over", "top", "below", "under"):
                    notes.append(f"{where}.events[{i}].icon_side: '{v}' is not left or right, drawn over its box")
            if ev["kind"] == "period":
                ev["t_end"] = t1
            if ev["kind"] == "point" and not ev["label"] and not ev["glyph"] and not ev["groups"]:
                ticks_in.append({"t": t0})         # an event with nothing to show is a bare tick
                ids.used.discard(ev["id"])
                continue
            events.append(ev)
        events.sort(key=lambda e: e["t"])
        tk = tl.get("ticks") if tl.get("ticks") is not None else tl.get("tick_labels")
        if isinstance(tk, dict):
            tk = [{"t": k_, "label": v_} for k_, v_ in tk.items()]
        ticks, seen_t = [], set()
        for x in _list(tk) + ticks_in:
            t_ = _num(x.get("t", x.get("time", x.get("at")))) if isinstance(x, dict) else _num(x)
            if t_ is None:
                notes.append(f"{where}.ticks: '{x}' has no time, left out")
                continue
            lab = str(x.get("label") or x.get("text") or "") if isinstance(x, dict) else ""
            if t_ in seen_t and not lab:
                continue
            seen_t.add(t_)
            ticks.append({"t": t_, "label": lab})
        ticks.sort(key=lambda x: x["t"])
        phases = []
        for i, p_ in enumerate(_list(tl.get("phases") or tl.get("phase_band"))):
            if not isinstance(p_, dict):
                continue
            a_ = _num(p_.get("t", p_.get("start", p_.get("from"))))
            b_ = _num(p_.get("t_end", p_.get("end", p_.get("to", p_.get("until")))))
            if a_ is None or b_ is None or b_ <= a_:
                notes.append(f"{where}.phases[{i}]: a phase needs t and a later t_end, left out")
                continue
            phases.append({"id": ids.take(p_.get("id") or p_.get("label"), f"phase{i + 1}"), "t": a_, "t_end": b_,
                           "label": str(p_.get("label") or p_.get("name") or ""), "color": p_.get("color")})
        if not events and not ticks:
            return None
        res = {"unit": str(tl.get("unit") or "day"), "events": events,
               "label_format": str(tl.get("label_format") or "")}
        if ticks:
            res["ticks"] = ticks
        if phases:
            res["phases"] = phases
        as_ = str(tl.get("events_as") or tl.get("style") or tl.get("draw") or "").lower()
        if tl.get("boxes") or as_ in ("box", "boxes"):
            res["boxes"] = True
        _Norm._experiment_timeline_r8(tl, res, as_, notes, where)
        if tl.get("lanes") or str(tl.get("rows") or "").lower() in ("lane", "lanes"):
            res["lanes"] = True
        if res.get("boxes") and any(e["kind"] == "period" and e["glyph"] for e in events):
            notes.append(f"{where}: a period's glyph is not drawn when events are boxes")
        lt = tl.get("letter") or tl.get("panel_letter") or tl.get("panel")
        if isinstance(lt, str) and 0 < len(lt.strip()) <= 3:
            res["letter"] = lt.strip()           # this part's own panel letter
        for key, names in (("title", ("title", "label", "name")), ("axis_label", ("axis_label", "axis", "unit_label"))):
            v = next((tl[n_] for n_ in names if isinstance(tl.get(n_), str) and tl[n_].strip()), None)
            if v:
                res[key] = v.strip()
        ax = tl.get("axis") if isinstance(tl.get("axis"), dict) else {"weight": tl.get("axis_weight")}
        if str(ax.get("weight") or "").lower() in ("bold", "heavy", "thick"):
            res["axis"] = {"weight": "bold"}
        v = ax.get("style", tl.get("axis_style"))
        if v not in (None, ""):                    # the axis as a row of chevrons, each time's name inside its own
            if str(v).lower().strip() in ("chevrons", "chevron", "arrows", "blocks", "cells"):
                res.setdefault("axis", {})["style"] = "chevrons"
            elif str(v).lower().strip() not in ("line", "axis", "default"):
                notes.append(f"{where}.axis.style: '{v}' is not chevrons or line, drawn as a line")
        v = tl.get("phase_style", tl.get("phases_as"))
        if v not in (None, ""):                    # the phases as names over a thin rule with ticks, not chevrons
            if str(v).lower().strip() in ("rule", "rules", "line", "bracket", "thin"):
                res["phase_style"] = "rule"
            elif str(v).lower().strip() not in ("chevrons", "chevron", "band"):
                notes.append(f"{where}.phase_style: '{v}' is not rule or chevrons, drawn as chevrons")
        v = _num(tl.get("share", tl.get("width_share")))
        if v:                                      # beside a workflow: the timeline's share of the width
            if not .3 <= v <= .85:
                notes.append(f"{where}.share: {v:g} is outside 0.3-0.85, using {max(.3, min(.85, v)):g}")
            res["share"] = round(max(.3, min(.85, v)), 2)
        if tl.get("pack") is True or str(tl.get("pack") or "").lower() in ("true", "tight", "packed", "yes"):
            res["pack"] = True                     # a series of marks in the groups' rows stands edge to edge
        v = tl.get("lane_style", tl.get("lanes") if isinstance(tl.get("lanes"), str) else None)
        if v not in (None, ""):                    # how a lane is drawn: a box, a thin box in a tighter row, a rule
            ls_ = {"box": "box", "boxes": "box", "outline": "box", "thin": "thin", "tight": "thin", "hairline": "thin",
                   "rule": "rule", "rules": "rule", "line": "rule", "lines": "rule", "bold": "bold", "heavy": "bold",
                   "thick": "bold"}.get(str(v).lower().strip())
            if ls_ in ("thin", "rule", "bold"):
                res["lane_style"] = ls_
                res["lanes"] = True
            elif not ls_ and str(v).lower().strip() not in ("lane", "lanes", "true"):
                notes.append(f"{where}.lane_style: '{v}' is not box, thin, bold or rule, drawn as boxes")
        v = tl.get("label_size", tl.get("text_size", tl.get("type_size")))
        if v not in (None, ""):                    # the words of the timeline (times, boxes, bars): one size larger
            z = 1.17 if str(v).lower() in ("large", "label", "big", "larger") else \
                (1.0 if str(v).lower() in ("small", "normal", "default") else _num(v))
            if z is None or not .8 <= z <= 1.6:
                notes.append(f"{where}.label_size: '{v}' is not \"large\" or a factor from 0.8 to 1.6, left out")
            elif abs(z - 1) > .01:
                res["label_size"] = round(z, 2)
        v = tl.get("marks", tl.get("mark_shape", tl.get("marks_as")))
        if v not in (None, ""):                    # dose marks: upright (as wide as tall), or the wide ones
            if str(v).lower().strip() in ("tall", "upright", "narrow", "slim"):
                res["marks"] = "tall"
            elif str(v).lower().strip() not in ("wide", "default", "flat"):
                notes.append(f"{where}.marks: '{v}' is not tall or wide, drawn wide")
        v = tl.get("align", tl.get("icons_align", tl.get("drawings_align")))
        if v not in (None, ""):                    # drawings under the times: hung from the axis, or centred on a line
            if str(v).lower().strip() in ("middle", "center", "centre", "centered", "centred", "mid"):
                res["align"] = "middle"
            elif str(v).lower().strip() not in ("top", "axis", "hang", "default"):
                notes.append(f"{where}.align: '{v}' is not middle or top, hung from the axis")
        gr = tl.get("grow")
        if gr:                                     # stage drawings that grow along the axis: to this size at the last
            res["grow"] = round(max(1.2, min(5.0, 2.2 if gr is True else (_num(gr) or 2.2))), 2)
        br = tl.get("breaks", tl.get("break", tl.get("axis_breaks")))
        if br is False or (isinstance(br, str) and br.lower().strip() in ("none", "no", "off", "false")):
            res["breaks"] = False                  # no break marks at all
        elif br is not None and br is not True:
            got = [_num(x.get("after", x.get("t")) if isinstance(x, dict) else x) for x in _list(br)]
            if any(x is None for x in got):
                notes.append(f"{where}.breaks: a break is the time of the tick it follows; the others left out")
            res["breaks"] = sorted({x for x in got if x is not None})
        _Norm._experiment_axis_share(tl, res, events, ticks, notes, where)
        return res

    @staticmethod
    def _experiment_axis_share(tl, res, events, ticks, notes, where):
        """Times set at a share of the axis: "axis_share": [{"t": 64, "at": 0.6}] (or {"64": 0.6}), or a
        break that says where the stretch after it starts ("breaks": [{"after": 7, "start": 0.6}])."""
        times = sorted({e["t"] for e in events} | {e["t_end"] for e in events if e.get("t_end") is not None}
                       | {t["t"] for t in ticks})
        v = tl.get("axis_share", tl.get("axis_shares", tl.get("pins")))
        raw = [{"t": k_, "at": a_} for k_, a_ in v.items()] if isinstance(v, dict) and "t" not in v else \
            (_list(v) if not isinstance(v, dict) else [v])
        br = tl.get("breaks", tl.get("break", tl.get("axis_breaks")))
        for x in _list(br) if isinstance(br, (list, dict)) else []:
            st_ = x.get("start", x.get("at", x.get("share"))) if isinstance(x, dict) else None
            after = _num(x.get("after", x.get("t"))) if isinstance(x, dict) else None
            if st_ is not None and after is not None:      # the first time after the break
                nxt = min([t for t in times if t > after], default=None)
                raw.append({"t": nxt, "at": st_})
        out = []
        for i, x in enumerate(raw):
            t_ = _num(x.get("t", x.get("time"))) if isinstance(x, dict) else None
            a_ = _num(x.get("at", x.get("share", x.get("start")))) if isinstance(x, dict) else None
            if t_ is None or a_ is None or t_ not in times or not 0 < a_ < 1:
                notes.append(f"{where}.axis_share[{i}]: a time of the axis and a share between 0 and 1, left out")
            elif not any(o["t"] == t_ for o in out):
                out.append({"t": t_, "at": round(max(.05, min(.95, a_)), 3)})
        out.sort(key=lambda o: o["t"])
        keep = [o for i, o in enumerate(out) if all(p["at"] < o["at"] for p in out[:i])]
        if len(keep) < len(out):
            notes.append(f"{where}.axis_share: the shares must rise with the times; the others left out")
        if keep:
            res["axis_share"] = keep

    @staticmethod
    def _experiment_timeline_r8(tl, res, as_, notes, where):
        """Names on hooked arrows, the times over the axis, and small ticks through a span of it."""
        v = str(tl.get("event_style") or tl.get("events_style") or as_ or "").lower().strip()
        if v in ("hook", "hooks", "hooked", "flag", "flags"):      # names in bold at the axis, each after a hook
            if res.get("boxes"):
                notes.append(f"{where}.event_style: hooks are not drawn when events are boxes, left out")
            else:
                res["event_style"] = "hook"
        elif tl.get("event_style") not in (None, "") and v not in ("arrow", "arrows", "default", "plain"):
            notes.append(f"{where}.event_style: '{tl.get('event_style')}' is not hook or arrow, drawn as arrows")
        v = tl.get("times", tl.get("times_side", tl.get("tick_side", tl.get("ticks_side"))))
        if v not in (None, ""):                    # the times over the axis: what is under it stands close
            if _Norm.EXP_SIDE.get(str(v).lower().strip()) == "above":
                res["times"] = "above"
            elif _Norm.EXP_SIDE.get(str(v).lower().strip()) != "below":
                notes.append(f"{where}.times: '{v}' is not above or below, written below the axis")
        v = tl.get("mark_size", tl.get("marks_size", tl.get("dose_size")))
        z = _num(v) if v not in (None, "") else None
        if v not in (None, "") and (z is None or z <= 0):
            notes.append(f"{where}.mark_size: '{v}' is not a factor from 0.5 to 1.6, left out")
        elif z and abs(z - 1) > .01:               # the marks in the groups' rows larger or smaller than usual
            if not .5 <= z <= 1.6:
                notes.append(f"{where}.mark_size: {z:g} is outside 0.5-1.6, using {max(.5, min(1.6, z)):g}")
            res["mark_size"] = round(max(.5, min(1.6, z)), 2)
        spans = []
        mt = tl.get("minor_ticks", tl.get("minor", tl.get("subticks")))
        for i, x in enumerate(_list(mt) if not isinstance(mt, dict) else [mt]):
            if not isinstance(x, dict):
                notes.append(f"{where}.minor_ticks[{i}]: a span is {{t, t_end, step}}, left out")
                continue
            a_ = _num(x.get("t", x.get("from", x.get("start"))))
            b_ = _num(x.get("t_end", x.get("to", x.get("end", x.get("until")))))
            per = _num(x.get("per", x.get("per_unit")))
            step = _num(x.get("step", x.get("every"))) or (1 / per if per and per > 0 else 1.0)
            if a_ is None or b_ is None or b_ <= a_ or step <= 0:
                notes.append(f"{where}.minor_ticks[{i}]: a span needs t, a later t_end and a step over 0, left out")
                continue
            if (b_ - a_) / step > 300:
                notes.append(f"{where}.minor_ticks[{i}]: more than 300 ticks, the step is made larger")
                step = (b_ - a_) / 300
            spans.append({"t": a_, "t_end": b_, "step": round(step, 5)})
        if spans:
            res["minor_ticks"] = spans[:6]

    EXP_PART_SHAPES = {"box": "box", "rect": "box", "pair": "pair", "scfv": "pair", "scfv_pair": "pair",
                       "double": "pair", "lobes": "pair", "two": "pair", "oval": "oval", "round": "oval",
                       "ellipse": "oval", "circle": "oval"}
    EXP_SIDE = {"above": "above", "top": "above", "up": "above", "over": "above", "below": "below",
                "bottom": "below", "down": "below", "under": "below", "left": "left", "right": "right"}
    EXP_ARROWS = {"block": "block", "blocks": "block", "thick": "block", "fat": "block", "line": "line",
                  "lines": "line", "thin": "line", "hairline": "line", "plain": "line"}
    EXP_NUMBERING = {True: "on", False: "none", "true": "on", "yes": "on", "on": "on", "false": "none", "no": "none",
                     "off": "none", "none": "none", "circle": "circle", "circled": "circle", "circles": "circle",
                     "badge": "badge", "badges": "badge", "disc": "badge", "filled": "badge", "plain": "plain",
                     "tint": "tint", "pale": "tint", "soft": "tint", "tinted": "tint",
                     "number": "plain", "numbers": "plain", "text": "plain"}
    EXP_HEADINGS = {True: "bar", False: "caption", "bar": "bar", "bars": "bar", "grey": "bar", "gray": "bar",
                    "band": "bar", "true": "bar", "plain": "plain", "above": "plain", "top": "plain", "text": "plain",
                    "caption": "caption", "captions": "caption", "under": "caption", "below": "caption",
                    "none": "caption", "false": "caption"}
    EXP_JOIN = {"fan": "fan", "arrows": "fan", "converge": "fan", "bus": "bus", "tree": "bus", "elbow": "bus",
                "bracket": "bracket", "brace": "bracket"}

    EXP_WEIGHT = {"bold": "bold", "heavy": "bold", "strong": "bold", "semibold": "bold", "regular": "regular",
                  "normal": "regular", "plain": "regular", "light": "regular", "roman": "regular"}

    @staticmethod
    def _experiment_step_extras(s_, st_, where, notes):
        """What a step, a source or a small step in a stage's row may say about its words: on which side of the
        drawing they stand, their weight, and (for words alone) an outline round them."""
        v = s_.get("label_side", s_.get("label_at", s_.get("caption_side")))
        if v not in (None, ""):
            sd = _Norm.EXP_SIDE.get(str(v).lower().strip())
            if sd in ("above", "below"):
                st_["label_side"] = sd
            else:
                notes.append(f"{where}.label_side: '{v}' is not above or below, left out")
        v = s_.get("weight", s_.get("font_weight", "bold" if s_.get("bold") is True else None))
        if v not in (None, ""):
            w_ = _Norm.EXP_WEIGHT.get(str(v).lower().strip())
            if w_:
                st_["weight"] = w_
            else:
                notes.append(f"{where}.weight: '{v}' is not bold or regular, left out")
        if s_.get("italic") is True or str(s_.get("italic")).lower() in ("true", "yes"):
            st_["italic"] = True
        v = s_.get("emphasis", s_.get("strong", s_.get("bold_part")))
        if v not in (None, "", False):             # a part of its label in bold (the rest as the label is set)
            ph, words = str(v).split(), str(st_.get("label") or "").split()
            if ph and any(words[i:i + len(ph)] == ph for i in range(len(words) - len(ph) + 1)):
                st_["emphasis"] = " ".join(ph)
            else:
                notes.append(f"{where}.emphasis: '{v}' is not a run of whole words of the label, left out")
        v = s_.get("shape", s_.get("outline"))
        if v not in (None, "", False):
            sh = {"circle": "circle", "round": "circle", "ring": "circle", "disc": "circle", "oval": "circle",
                  "box": "box", "rect": "box", "rectangle": "box", "square": "box", "pill": "pill",
                  "rounded": "pill", "capsule": "pill"}.get(str(v).lower().strip())
            if sh and not st_["glyph"]:
                st_["shape"] = sh
            elif sh:
                notes.append(f"{where}.shape: an outline goes round words alone (\"glyph\": \"none\"), left out")
            else:
                notes.append(f"{where}.shape: '{v}' is not circle, box or pill, left out")

    @staticmethod
    def _experiment_steps(raw, out, ids, notes):
        """The steps of a workflow in one form. A plain list is a chain. "sources" (inputs that converge on the
        first step), a step's "branches" (arms that each go on with their own steps; the step after them joins
        the arms again) and a step's "from" are all stored the same way: every step then carries "from": [the
        ids of the steps whose arrows come into it] ([] for a step nothing comes into)."""
        steps, ref, graph = [], {}, []

        def one(s_, where, source=False):
            if not isinstance(s_, dict):
                s_ = {"label": str(s_)}
            label = str(s_.get("label") or s_.get("name") or "")
            g = s_.get("glyph") if s_.get("glyph") not in (None, "") else s_.get("icon", s_.get("glyph"))
            source = source or s_.get("source") is True
            many = [x for x in _list(s_.get("glyphs") or s_.get("drawings")) if isinstance(x, (dict, str))]
            row = [x for x in _list(s_.get("chain") or s_.get("row") or s_.get("substeps"))
                   if isinstance(x, (dict, str))]
            if many and g in (None, ""):          # several drawings in one step: the first names the step's icon
                g = many[0].get("glyph", many[0].get("icon")) if isinstance(many[0], dict) else many[0]
            if g is False or str(g or "").lower() in ("none", "text", "no") or (source and not g) or (row and not g):
                glyph = ""                        # words alone, no icon
            else:
                glyph = _glyph(g or label, [], where, "tube")
            st_ = {"id": ids.take(s_.get("id") or label, f"step{len(steps) + 1}"), "label": label, "glyph": glyph,
                   "detail": str(s_.get("detail") or s_.get("note") or s_.get("n") or ""),
                   "arrow": str(s_.get("arrow") or s_.get("via") or "") if s_.get("arrow") is not False else ""}
            if source:
                st_["source"] = True
            elif not glyph:
                st_["icon"] = False               # (so that it is read as words alone again)
            if s_.get("color") or s_.get("colour"):
                st_["color"] = s_.get("color") or s_.get("colour")
            if _pose(s_) and glyph:
                st_["pose"] = _pose(s_)            # how its icon is drawn this time
            z = _num(s_.get("size", s_.get("icon_size")))
            if z and (glyph or s_.get("shape")) and abs(z - 1) > .01:   # its drawing larger or smaller than the others'
                st_["size"] = round(max(.5, min(4.0, z)), 2)
            _Norm._experiment_step_extras(s_, st_, where, notes)
            if s_.get("repeat_heads") is True or s_.get("repeat_branches") is True or \
                    str(s_.get("branch_heads") or "").lower().strip() in ("repeat", "repeated", "copy"):
                st_["repeat_heads"] = True        # a stage's arms start again with a copy of their first small step
            if s_.get("arrow") is False or s_.get("linked") is False or s_.get("link") is False:
                st_["linked"] = False             # no arrow into this step: a stage that stands on its own
            if "number" in s_ and (s_["number"] is False or str(s_["number"]).strip()):
                st_["number"] = False if s_["number"] is False else str(s_["number"]).strip()[:4]
            n_ = _num(s_.get("count", s_.get("cluster")))
            if n_ and glyph and n_ >= 2:          # its drawing as a small cluster of that many (three cells)
                st_["count"] = int(max(2, min(7, n_)))
            if len(many) > 1 and glyph:           # several drawings side by side in one step
                st_["glyphs"] = []
                for j, x in enumerate(many[:4]):
                    x = {"glyph": x} if isinstance(x, str) else x
                    d_ = {"glyph": _glyph(x.get("glyph") or x.get("icon"), notes, f"{where}.glyphs[{j}]", glyph)}
                    if x.get("color") or x.get("colour"):
                        d_["color"] = x.get("color") or x.get("colour")
                    if _pose(x):
                        d_["pose"] = _pose(x)
                    if str(x.get("label") or "").strip():
                        d_["label"] = str(x["label"]).strip()
                    z = _num(x.get("size"))
                    if z and abs(z - 1) > .01:
                        d_["size"] = round(max(.4, min(2.5, z)), 2)
                    st_["glyphs"].append(d_)
            if row and not source:                # a row of small steps under this step's heading (a stage)
                st_["chain"] = []
                for j, x in enumerate(row[:8]):
                    x = {"label": x} if isinstance(x, str) else x
                    if any(x.get(k_) is True for k_ in ("blank", "skip", "empty", "spacer")):
                        st_["chain"].append({"id": ids.take(x.get("id") or f"{st_['id']}-{j + 1}",
                                                            f"{st_['id']}-{j + 1}"), "label": "", "glyph": "",
                                             "detail": "", "arrow": "", "icon": False, "blank": True})
                        continue                  # an empty place in the row: the next arrow runs through it
                    xl = str(x.get("label") or x.get("name") or "")
                    xg = x.get("glyph") if x.get("glyph") not in (None, "") else x.get("icon", x.get("glyph"))
                    words = xg is False or str(xg or "").lower() in ("none", "text", "no") \
                        or (not xg and x.get("shape"))
                    c_ = {"id": ids.take(x.get("id") or f"{st_['id']}-{j + 1}", f"{st_['id']}-{j + 1}"), "label": xl,
                          "glyph": "" if words else _glyph(xg or xl, [], f"{where}.chain[{j}]", "tube"),
                          "detail": str(x.get("detail") or x.get("note") or ""),
                          "arrow": str(x.get("arrow") or x.get("via") or "") if x.get("arrow") is not False else ""}
                    if not c_["glyph"]:
                        c_["icon"] = False
                    if x.get("color") or x.get("colour"):
                        c_["color"] = x.get("color") or x.get("colour")
                    if _pose(x) and c_["glyph"]:
                        c_["pose"] = _pose(x)
                    z = _num(x.get("size", x.get("icon_size")))
                    if z and abs(z - 1) > .01:
                        c_["size"] = round(max(.5, min(4.0, z)), 2)
                    n_ = _num(x.get("count", x.get("cluster")))
                    if n_ and c_["glyph"] and n_ >= 2:
                        c_["count"] = int(max(2, min(7, n_)))
                    _Norm._experiment_step_extras(x, c_, f"{where}.chain[{j}]", notes)
                    st_["chain"].append(c_)
                if len(row) > 8:
                    notes.append(f"{where}.chain: more than 8 small steps, the rest left out")
            outs = [str(o_.get("label") or "") if isinstance(o_, dict) else str(o_)
                    for o_ in _list(s_.get("outputs") or s_.get("outlets") or s_.get("fractions"))]
            outs = [o_ for o_ in outs if o_.strip()]
            if outs and glyph:
                st_["outputs"] = outs[:5]         # names written at the icon's outlets; they are not steps
            elif outs:
                notes.append(f"{where}.outputs: a step without an icon has no outlets to name, left out")
            j = _Norm.EXP_JOIN.get(str(s_.get("join") or s_.get("merge") or "").lower())
            if j:
                st_["join"] = j
            v = s_.get("gather", s_.get("shares_arrow", s_.get("arrow_group")))
            if source and v not in (None, "", False):     # inputs that share ONE arrow into their step
                st_["gather"] = str(v).strip()[:12]
            elif v not in (None, "", False):
                notes.append(f"{where}.gather: only a source shares its arrow with its neighbours, left out")
            steps.append(st_)
            for key in (s_.get("id"), label, st_["id"]):
                if key and str(key) not in ref:
                    ref[str(key)] = st_["id"]
            return st_, s_

        prev = []
        for i, s_ in enumerate(_list(raw.get("sources") or raw.get("inputs"))):
            st_, _ = one(s_, f"sources[{i}]", source=True)
            st_["_from"] = []
            prev.append(st_["id"])
            graph.append(1)
        for i, s_ in enumerate(_list(raw.get("steps") or raw.get("workflow") or raw.get("procedure"))):
            st_, rs = one(s_, f"steps[{i}]")
            fr = next((rs[k_] for k_ in ("from", "after", "inputs") if rs.get(k_) is not None), None)
            if fr is not None:
                st_["_raw"] = _list(fr) if not isinstance(fr, dict) else [fr]
                if isinstance(rs.get("from_labels"), dict):      # (as written here: the words on each arrow in)
                    st_["_raw"] = [{"id": x, "label": rs["from_labels"][x]} if isinstance(x, str) and rs[
                        "from_labels"].get(x) else x for x in st_["_raw"]]
                graph.append(1)
            else:
                st_["_from"] = list(prev)
            prev = [st_["id"]]
            arms = rs.get("branches") or rs.get("arms")
            if arms:
                ends = []
                for bi, b in enumerate(arms if isinstance(arms, list) else [arms]):
                    named = isinstance(b, dict) and isinstance(b.get("steps"), list)
                    chain = b["steps"] if named else (b if isinstance(b, list) else [b])
                    p_ = st_["id"]
                    for ci, c in enumerate(chain):
                        c_, _ = one(c, f"steps[{i}].branches[{bi}]")
                        c_["_from"] = [p_]
                        if named and ci == 0 and b.get("label") and not c_["arrow"]:
                            c_["arrow"] = str(b["label"])
                        p_ = c_["id"]
                    ends.append(p_)
                prev = ends
                graph.append(1)
        into = {}                                  # accepted arrows, to refuse one that would close a loop

        def reaches(a, b, seen=()):
            return a == b or any(reaches(x, b, seen + (a,)) for x in into.get(a, []) if x not in seen)

        for st_ in steps:
            fr, labels = st_.pop("_from", None), {}
            if "_raw" in st_:
                fr = []
                for x in st_.pop("_raw"):
                    name = x.get("id", x.get("step", x.get("from"))) if isinstance(x, dict) else x
                    sid = ref.get(str(name))
                    if not sid or sid == st_["id"]:
                        notes.append(f"steps.{st_['id']}.from: no step '{name}', left out")
                        continue
                    if isinstance(x, dict) and (x.get("label") or x.get("arrow")):
                        labels[sid] = str(x.get("label") or x.get("arrow"))
                    if sid not in fr:
                        fr.append(sid)
            ok = []
            for sid in fr or []:
                if reaches(sid, st_["id"]):
                    notes.append(f"steps.{st_['id']}.from: '{sid}' comes after this step, left out")
                else:
                    ok.append(sid)
            into[st_["id"]] = ok
            if graph:
                st_["from"] = ok
                if labels:
                    st_["from_labels"] = {k_: v_ for k_, v_ in labels.items() if k_ in ok}
        out["steps"] = steps
        brackets = []
        for i, b in enumerate(_list(raw.get("brackets") or raw.get("braces"))):
            if not isinstance(b, dict):
                continue
            names = _list(b.get("steps") or b.get("over") or b.get("items") or b.get("ids"))
            members = [ref[str(x)] for x in names if str(x) in ref]
            if not members:
                notes.append(f"brackets[{i}]: names no step, left out")
                continue
            side = _Norm.EXP_SIDE.get(str(b.get("side") or "").lower(), "below")
            brackets.append({"id": ids.take(b.get("id"), f"bracket{i + 1}"), "steps": members,
                             "label": str(b.get("label") or b.get("text") or ""), "side": side})
            if b.get("line") is False or str(b.get("line", "")).lower() in ("false", "none", "no"):
                brackets[-1]["line"] = False       # the words alone: a heading over (or under) a group of steps
            if str(b.get("detail") or b.get("sub") or "").strip():
                brackets[-1]["detail"] = str(b.get("detail") or b.get("sub")).strip()     # words inside the bracket
            v = b.get("span", b.get("spans", "arrows" if b.get("arrows") is True else None))
            if v not in (None, ""):                # over the arrows into its steps (and their words), not the steps
                if str(v).lower().strip() in ("arrows", "arrow", "captions", "links"):
                    brackets[-1]["span"] = "arrows"
                elif str(v).lower().strip() not in ("steps", "step", "icons"):
                    notes.append(f"brackets[{i}].span: '{v}' is not arrows or steps, set over the steps")
        if brackets:
            out["brackets"] = brackets

    @staticmethod
    def sequence(raw, out, ids, notes):
        tracks = _list(raw.get("tracks"))
        if not tracks and raw.get("parts"):
            tracks = [{"type": "construct", "parts": raw.get("parts"), "label": raw.get("title", "")}]
        out["tracks"] = []
        out["same_scale"] = bool(raw.get("same_scale")) or str(raw.get("scale") or "").lower() in (
            "common", "same", "shared", "to scale")
        seg = _segments(raw.get("segments"), notes, "segments")
        if seg:
            out["segments"] = seg
        lab = str(raw.get("labels") or raw.get("track_labels") or "").lower()
        if lab in ("above", "top", "over"):
            out["labels"] = "above"
        elif lab in ("left", "side", "column", "beside"):
            out["labels"] = "left"
        elif lab:
            notes.append(f"labels: '{lab}' is not above or left, left out")
        if raw.get("compact") is True or str(raw.get("compact")).lower() in ("true", "yes"):
            out["compact"] = True

        def keyline(v, where):
            """"outline": true | "ink" (a dark keyline round every box) | false | "none" -> "ink" | "none" | None."""
            if v is None or v == "":
                return None
            low = str(v).lower()
            if v is True or low in ("true", "yes", "on", "ink", "black", "dark", "keyline", "line"):
                return "ink"
            if low in ("tone", "toned", "darker", "own", "shade"):
                return "tone"                    # each box edged in a darker tone of its own fill
            if v is False or low in ("false", "no", "off", "none"):
                return "none"
            notes.append(f"{where}: '{v}' is not true, \"ink\", \"tone\" or false, left out")
            return None

        def first(d, *keys):
            return next((d[k_] for k_ in keys if d.get(k_) is not None), None)

        if keyline(first(raw, "outline", "keyline", "outlines"), "outline"):
            out["outline"] = keyline(first(raw, "outline", "keyline", "outlines"), "")
        for i, t in enumerate(tracks):
            if not isinstance(t, dict):
                continue
            ty = str(t.get("type") or "").lower()
            ty = TRACK_ALIASES.get(ty, ty)
            if ty not in TRACKS:
                ty = "construct" if t.get("parts") else "protein" if t.get("domains") else \
                    "gene" if t.get("exons") else "residues" if t.get("sequence") else "construct"
                notes.append(f"tracks[{i}]: type set to '{ty}'")
            ori = str(t.get("orientation") or t.get("direction") or ("vertical" if t.get("vertical") else "")).lower()
            vertical = ori in ("vertical", "v", "column", "down", "top-down", "top to bottom", "upright")
            if ori and not vertical and ori not in ("horizontal", "h", "row"):
                notes.append(f"tracks[{i}].orientation: '{ori}' is not horizontal or vertical, drawn horizontal")
            if vertical and ty == "construct":
                ty = "fusion"                    # stood on end, a construct is its parts as named blocks
                notes.append(f"tracks[{i}]: a vertical construct is drawn as a fusion (named blocks on the chain)")
            elif vertical and ty != "fusion":
                vertical = False
                notes.append(f"tracks[{i}].orientation: only a fusion or a construct stands vertical, drawn horizontal")
            tid = ids.take(t.get("id") or t.get("label") or ty, f"track{i + 1}")
            tr = {"id": tid, "type": ty, "label": str(t.get("label") or t.get("name") or "")}
            hv = t.get("height") if t.get("height") is not None else t.get("bar")
            hv = {"thin": .6, "slim": .6, "low": .6, "tall": 1.3, "thick": 1.3, "normal": 1}.get(
                str(hv).lower(), _num(hv)) if hv is not None else None
            if hv and ty in ("protein", "genome", "gene", "fusion", "construct") and not vertical:
                tr["height"] = max(.4, min(2.0, hv))
            elif hv is not None and not hv:
                notes.append(f"tracks[{i}].height: '{t.get('height', t.get('bar'))}' is not thin, tall or a number, "
                             f"left out")
            seg = _segments(t.get("segments"), notes, f"tracks[{i}].segments")
            if seg:
                tr["segments"] = seg
            kl = keyline(first(t, "outline", "keyline", "outlines"), f"tracks[{i}].outline")
            if kl:
                tr["outline"] = kl
            pl = first(t, "letter", "panel_letter", "panel")
            if isinstance(pl, str) and 0 < len(pl.strip()) <= 3:   # a second panel of the figure starts at this track
                tr["letter"] = pl.strip()
            elif pl is not None and pl != "":
                notes.append(f"tracks[{i}].letter: use one to three characters (\"b\"), left out")
            wt = first(t, "weight", "site_weight", "sites_weight", "label_weight")
            if str(wt or "").lower() in ("bold", "heavy", "strong"):
                tr["weight"] = "bold"            # every site label of the track in bold
            elif wt not in (None, "", "normal", "regular"):
                notes.append(f"tracks[{i}].weight: '{wt}' is not bold, left out")
            if t.get("row") is not None and str(t.get("row")).strip() != "":
                tr["row"] = str(t.get("row"))
            if _num(t.get("width")):
                tr["width"] = _num(t.get("width"))
            if t.get("full_width") or str(t.get("scale") or "").lower() in ("full", "full width", "own"):
                tr["full_width"] = True
            ss = first(t, "site_size", "sites_size", "site_label_size")
            ss = {"small": .85, "large": 1.2}.get(str(ss).lower(), _num(ss)) if ss is not None else None
            if ss and ss != 1 and ty != "residues":
                tr["site_size"] = max(.6, min(1.6, ss))        # the site labels, relative to their usual size
            co = str(first(t, "site_labels", "callouts_style", "leaders") or "").lower()
            if co in ("straight", "stacked", "over", "upright"):
                tr["site_labels"] = "straight"   # each label over its own site, on further lines where they touch
            elif co and co != "fan":
                notes.append(f"tracks[{i}].site_labels: '{co}' is not straight or fan, left out")
            plc = str(first(t, "place", "placement", "beside") or "").lower()
            plc = {"below": "under", "centre": "under", "center": "under", "beneath": "under"}.get(plc, plc)
            if plc in ("left", "right", "under") and ty in ("drawing", "fusion"):
                tr["place"] = plc                # a zoom set to one side of the region it enlarges, or under it
            elif plc:
                notes.append(f"tracks[{i}].place: left, right or under, on a drawing or fusion that is a zoom; "
                             f"left out")
            gp_ = first(t, "gap", "gap_above", "space_above")
            gp = {"close": .35, "tight": .35, "near": .35, "wide": 1.6, "far": 1.6}.get(str(gp_).lower(), _num(gp_)) \
                if gp_ is not None else None
            if gp and gp > 0 and gp != 1:
                tr["gap"] = max(.1, min(3.0, gp))      # the room over this track, relative to the usual
            elif gp_ not in (None, "") and gp != 1:
                notes.append(f"tracks[{i}].gap: '{first(t, 'gap', 'gap_above', 'space_above')}' is not close, wide "
                             f"or a number, left out")
            un = first(t, "under", "continues", "second_row_of")
            if isinstance(un, str) and un.strip():
                tr["under"] = un.strip()         # a second row of that earlier track: set close under it
            ns = first(t, "name_side", "label_side", "name_at", "label_at")
            if str(ns or "").strip().lower() in ("right", "end", "after"):
                tr["name_side"] = "right"        # the track's name after the right end of its bar
            elif ns not in (None, "") and str(ns).strip().lower() not in ("left", "start", "before", "above"):
                notes.append(f"tracks[{i}].name_side: '{ns}' is not right or left, left out")
            z = t.get("zoom_of") or t.get("zoom") or t.get("enlarges")
            if z:
                z = {"track": z} if not isinstance(z, dict) else z
                tr["zoom_of"] = {"track": str(z.get("track") or z.get("of") or z.get("id") or ""),
                                 "start": _num(z.get("start")), "end": _num(z.get("end")),
                                 "from": z.get("from") if z.get("from") is not None else (
                                     z.get("start") if _num(z.get("start")) is None else None) or z.get("part"),
                                 "to": z.get("to") if z.get("to") is not None else (
                                     z.get("end") if _num(z.get("end")) is None else None) or z.get("part")}
            if ty == "construct":
                tr["parts"] = []
                tr["scale"] = "bp" if t.get("scale") == "bp" else "glyph"
                ends = str(t.get("ends") or "").lower()
                tr["circular"] = bool(t.get("circular")) or ends in ("circular", "closed", "plasmid", "ring")
                if tr["circular"] and (t.get("backbone") or t.get("plasmid")):
                    tr["backbone"] = str(t.get("backbone") or t.get("plasmid"))
                raw_parts = [({"type": p} if isinstance(p, str) else p) for p in _list(t.get("parts"))]
                if ends in ("ltr", "itr", "ltrs", "itrs"):       # repeats at both ends, unless they are there
                    cap = {"type": "itr", "label": ends[:3].upper()}

                    def is_cap(p):
                        return isinstance(p, dict) and str(p.get("type") or "").lower() in ("itr", "ltr")

                    if not raw_parts or not is_cap(raw_parts[0]):
                        raw_parts.insert(0, dict(cap))
                    if len(raw_parts) < 2 or not is_cap(raw_parts[-1]):
                        raw_parts.append(dict(cap))
                    tr["ends"] = ends[:3]
                elif ends and not tr["circular"] and ends != "open":
                    notes.append(f"tracks[{i}].ends: '{ends}' is not open, ltr, itr or circular; drawn open")
                for j, p in enumerate(raw_parts):
                    if not isinstance(p, dict):
                        continue
                    g = G.find(p.get("type") or p.get("glyph") or "")
                    if not g or g.category != "genetic":
                        cand = G.nearest(p.get("type") or p.get("glyph") or p.get("label") or "", "cds")
                        g2 = G.GLYPHS[cand] if G.GLYPHS[cand].category == "genetic" else G.GLYPHS["cds"]
                        if p.get("type"):
                            notes.append(f"tracks[{i}].parts[{j}]: '{p.get('type')}' drawn as '{g2.name}'")
                        g = g2
                    tr["parts"].append({"id": ids.take(p.get("id") or f"{tid}-{g.name}", f"{tid}-p{j + 1}"),
                                        "type": g.name, "label": str(p.get("label") or p.get("name") or ""),
                                        "color": p.get("color"), "bp": _num(p.get("bp") or p.get("length")),
                                        "strand": "-" if str(p.get("strand") or "+") in ("-", "reverse", "rev") else "+"})
                    _part_extras(p, tr["parts"][-1], notes, f"tracks[{i}].parts[{j}]")
                tr["sites"] = _part_sites(t.get("sites") or t.get("callouts"), tr["parts"], tid, ids, notes, i)
                tr["regions"] = _part_regions(t.get("regions") or t.get("brackets"), tr["parts"], tid, ids, notes, i)
            elif ty == "fusion":
                tr["parts"] = []
                tr["scale"] = "aa" if t.get("scale") == "aa" else "label"
                for j, p in enumerate(_list(t.get("parts") or t.get("boxes"))):
                    if isinstance(p, str):
                        p = {"label": p}
                    if not isinstance(p, dict):
                        continue
                    lbl = str(p.get("label") or p.get("name") or "")
                    kd = str(p.get("kind") or p.get("type") or "").lower()
                    kd = {"protease": "site", "cleavage": "site", "tev": "site", "3c": "site", "signal peptide": "signal",
                          "sp": "signal", "fluorescent": "fp", "fluorophore": "fp", "gfp": "fp", "epitope": "tag",
                          "his": "tag", "flag": "tag", "ha": "tag", "gs": "linker"}.get(kd, kd)
                    if kd not in FUSION_KINDS:
                        low = lbl.lower()
                        kd = "tag" if re.search(r"his|flag|\bha\b|myc|strep|v5|avi|halo|snap", low) else \
                            "site" if re.search(r"tev|3c|prescission|thrombin|furin|p2a|t2a|ires", low) else \
                            "linker" if re.search(r"linker|gs|ggs", low) else \
                            "signal" if re.search(r"signal|\bsp\b|leader|nls|nes", low) else \
                            "fp" if re.search(r"gfp|cherry|venus|tomato|scarlet|neongreen|rfp|cfp|yfp|bfp", low) else "protein"
                    tr["parts"].append({"id": ids.take(p.get("id") or f"{tid}-{lbl or kd}", f"{tid}-b{j + 1}"),
                                        "label": lbl, "kind": kd, "color": p.get("color"),
                                        "aa": _num(p.get("aa") or p.get("length"))})
                    if str(p.get("shape") or "").lower() in ("pair", "double", "two", "scfv", "lobes", "dimer") or \
                            str(p.get("kind") or p.get("type") or "").lower() == "scfv":
                        tr["parts"][-1]["shape"] = "pair"
                    pw_ = {"narrow": .35, "sliver": .35, "thin": .35}.get(str(p.get("w") or p.get("width")).lower(),
                                                                         _num(p.get("w") or p.get("width")))
                    if pw_ and pw_ > 0:
                        tr["parts"][-1]["w"] = max(.1, min(30.0, pw_))   # the box's width, in bar heights
                    ls_ = {"above": "above", "over": "above", "top": "above", "below": "below", "under": "below",
                           "bottom": "below", "outside": "above"}.get(
                        str(p.get("label_side") or p.get("name_side") or "").lower())
                    if ls_:
                        tr["parts"][-1]["label_side"] = ls_      # the name outside the box, on a short leader
                    if _bold(p):
                        tr["parts"][-1]["bold"] = True
                if vertical:
                    tr["vertical"] = True
                    m = t.get("membrane")
                    m = {"at": m} if isinstance(m, str) else m if isinstance(m, dict) else None
                    if m:
                        btw = m.get("between")
                        got = {}
                        if isinstance(btw, (list, tuple)) and len(btw) == 2:
                            a_, b_ = _part_id(btw[0], tr["parts"]), _part_id(btw[1], tr["parts"])
                            if a_ and b_:
                                got = {"between": [a_, b_]}
                        elif _part_id(m.get("at") or m.get("part") or m.get("on"), tr["parts"]):
                            got = {"at": _part_id(m.get("at") or m.get("part") or m.get("on"), tr["parts"])}
                        if got:
                            if m.get("label"):
                                got["label"] = str(m["label"])
                            tr["membrane"] = got
                        else:
                            notes.append(f"tracks[{i}].membrane: needs \"at\": a part, or \"between\": two parts; "
                                         f"left out")
                    if t.get("sites") or t.get("mutations") or t.get("callouts"):
                        notes.append(f"tracks[{i}].sites: not drawn on a vertical track")
                elif t.get("membrane"):
                    notes.append(f"tracks[{i}].membrane: drawn only on a vertical track (\"orientation\": "
                                 f"\"vertical\"), left out")
                tr["sites"] = _part_sites(t.get("sites") or t.get("mutations") or t.get("callouts"), tr["parts"],
                                          tid, ids, notes, i)
                tr["regions"] = _part_regions(t.get("regions") or t.get("brackets"), tr["parts"], tid, ids, notes, i)
            elif ty == "gene":
                L = _num(t.get("length")) or 0
                ex = []
                for e in _list(t.get("exons")):
                    extra = {}
                    if isinstance(e, dict):
                        a, b = _num(e.get("start")), _num(e.get("end"))
                        kind_ = "utr" if str(e.get("kind", "")).lower() in ("utr", "noncoding", "5utr", "3utr") else "coding"
                        extra = {k_: e[k_] for k_ in ("label", "color", "id") if e.get(k_)}
                        if str(e.get("style") or "").lower() in ("deleted", "removed", "floxed-out", "dashed") or e.get("deleted"):
                            extra["style"] = "deleted"
                    elif isinstance(e, (list, tuple)) and len(e) >= 2:
                        a, b, kind_ = _num(e[0]), _num(e[1]), (str(e[2]) if len(e) > 2 else "coding")
                    else:
                        continue
                    if a is not None and b is not None and b > a:
                        ex.append({"start": a, "end": b, "kind": "utr" if kind_ == "utr" else "coding", **extra})
                ex.sort(key=lambda e: e["start"])
                tr.update({"length": max(L, max((e["end"] for e in ex), default=0)), "exons": ex,
                           "strand": "-" if str(t.get("strand") or "+") in ("-", "reverse") else "+",
                           "unit": str(t.get("unit") or "bp"), "numbered": bool(t.get("numbered") or t.get("numbers")),
                           "scale_bar": t.get("scale_bar", True) is not False,
                           "tss": t.get("tss", True) is not False})
                tr["sites"] = _sites(t.get("sites") or t.get("features"), tid, ids)
                tr["regions"] = _regions(t.get("regions") or t.get("brackets"), tid, ids)
                _ruler(t, tr, "below", notes, i)
            elif ty in ("protein", "genome"):
                L = _num(t.get("length")) or 0
                doms = []
                for j, d in enumerate(_list(t.get("domains") or t.get("orfs") or t.get("genes") or t.get("blocks")
                                            or (t.get("segments") if isinstance(t.get("segments"), list) else None)
                                            or (t.get("parts") if ty == "genome" else None))):
                    if not isinstance(d, dict):
                        continue
                    a, b = _num(d.get("start")), _num(d.get("end"))
                    if a is None or b is None or b <= a:
                        notes.append(f"tracks[{i}].domains[{j}]: start/end missing, left out")
                        continue
                    doms.append({"id": ids.take(d.get("id") or f"{tid}-{d.get('label', 'd')}", f"{tid}-d{j + 1}"),
                                 "start": a, "end": b, "label": str(d.get("label") or d.get("name") or ""),
                                 "color": d.get("color"), "style": "hatched" if str(d.get("style", "")) in
                                 ("hatched", "disordered", "idr") else "solid"})
                    kd = str(d.get("kind") or d.get("type") or "").lower()
                    kd = {"signal peptide": "signal", "sp": "signal", "leader": "signal", "spacer": "linker",
                          "hinge": "linker"}.get(kd, kd)
                    if kd in ("signal", "linker"):
                        doms[-1]["kind"] = kd
                    # drawn not to scale: "w" a relative width (every domain needs one); "h" the segment's height
                    # and "dy" its shift down, in bar heights (a gene in another frame, a small ORF)
                    ls_ = {"above": "above", "over": "above", "top": "above", "below": "below", "under": "below",
                           "bottom": "below", "outside": "above"}.get(
                        str(d.get("label_side") or d.get("name_side") or "").lower())
                    if ls_:
                        doms[-1]["label_side"] = ls_           # the name outside its segment, on that side
                    for k_, lo_, hi_ in (("w", .02, 100.0), ("h", .2, 1.6), ("dy", -.6, .6)):
                        v = _num(d.get(k_))
                        if v is not None and (v > 0 or k_ == "dy") and v != (0 if k_ == "dy" else None):
                            doms[-1][k_] = max(lo_, min(hi_, v))
                nb = t.get("numbers", True)
                pairs = str(nb).lower() in ("both", "pairs", "pair", "paired") or t.get("number_pairs") is True
                if str(nb).lower() in ("ends", "end", "first and last", "termini") or t.get("number_ends") is True:
                    tr["number_ends"] = True                   # only the first and the last number, over the ends
                    nb = "above" if str(nb).lower() not in ("above", "below") else nb
                nb = {"above": "above", "top": "above", "over": "above", "below": "below", "under": "below",
                      "bottom": "below"}.get(str(nb).lower(), nb is not False and str(nb).lower() not in ("none", "no"))
                tr.update({"length": max(L, max((d["end"] for d in doms), default=0)), "domains": doms,
                           "unit": str(t.get("unit") or ("aa" if ty == "protein" else "nt")), "numbers": nb})
                if ty == "genome" and "numbers" not in t:
                    tr["numbers"] = False                      # a genome is read off its ruler
                if pairs and tr["numbers"]:
                    tr["number_pairs"] = True                  # where two domains meet, the last and the first number
                nc = first(t, "numbers_color", "number_color", "numbers_colour")
                if nc is not None and str(nc).strip():
                    tr["numbers_color"] = str(nc).strip()[:24]
                th = first(t, "thousands", "number_separator", "thousands_separator")
                if th is True or str(th or "").strip() in (",", "comma", "true"):
                    tr["thousands"] = ","                      # 1,368
                elif str(th or "").strip() in ("space", "thin", " ", "\u2009"):
                    tr["thousands"] = "\u2009"
                elif th not in (None, "", False):
                    notes.append(f"tracks[{i}].thousands: use \",\" or \"space\", left out")
                nmc = str(first(t, "name_color", "names_color", "name_style") or "").strip()
                if nmc.lower() in ("halo", "glow", "outlined"):
                    tr["name_color"] = "halo"                  # dark names with a white glow, on any fill
                elif nmc.lower() in ("ink", "black", "dark", "white", "light"):
                    tr["name_color"] = "ink" if nmc.lower() in ("ink", "black", "dark") else "white"
                elif nmc:
                    notes.append(f"tracks[{i}].name_color: '{nmc}' is not halo, ink or white, left out")
                tl = first(t, "tail", "poly_a", "polya")
                if tl:
                    tr["tail"] = "AAAAA" if tl is True else str(tl)[:16]   # pale letters after the bar's end
                no = str(first(t, "names_outside", "outside_names", "small_names") or "").lower()
                no = {"over": "above", "top": "above", "under": "below", "bottom": "below"}.get(no, no)
                if no in ("above", "below"):
                    tr["names_outside"] = no                   # where a name too long for its segment goes
                elif no:
                    notes.append(f"tracks[{i}].names_outside: '{no}' is not above or below, left out")
                if first(t, "names_inside", "inside_names") is True:
                    tr["names_inside"] = True                  # a name kept in its segment, smaller, to its edges
                ang = t.get("number_angle", t.get("numbers_angle"))
                if ang is not None:
                    ang = {"vertical": 90, "upright": 90, "rotated": 90, "angled": 45, "slanted": 45, "diagonal": 45,
                           "horizontal": 0, "level": 0, "flat": 0}.get(str(ang).lower(), _num(ang))
                    if ang in (0, 45, 90):
                        tr["number_angle"] = int(ang)
                    else:
                        notes.append(f"tracks[{i}].number_angle: use 0, 45 or 90 (vertical), left out")
                nm = str(t.get("names") or t.get("domain_labels") or "").lower()
                nm = {"under": "below", "bottom": "below", "over": "above", "top": "above", "in": "inside"}.get(nm, nm)
                if nm in ("above", "below"):
                    tr["names"] = nm
                elif nm and nm != "inside":
                    notes.append(f"tracks[{i}].names: '{nm}' is not inside, above or below, left out")
                for k_ in ("compact", "termini"):
                    if t.get(k_) or (k_ == "termini" and t.get("ends") in (True, "NC", "N-C")):
                        tr[k_] = True
                if str(t.get("termini")).lower() in ("stub", "dash", "line", "tick", "joined"):
                    tr["termini"] = "stub"                     # N and C joined to the bar by a short heavy line
                if t.get("stagger") is True or str(first(t, "stagger", "levels", "staggered") or "").lower() in (
                        "true", "yes", "2", "two", "alternate"):
                    tr["stagger"] = True                       # every second segment a level lower (tiled pieces)
                lk = str(t.get("linker") or "").lower()
                if lk in ("line", "bar"):
                    tr["linker"] = lk
                tr["sites"] = _sites(t.get("sites") or t.get("mutations") or t.get("features"), tid, ids)
                tr["regions"] = _regions(t.get("regions") or t.get("brackets"), tid, ids)
                _ruler(t, tr, "above" if ty == "genome" else "below", notes, i, default=ty == "genome")
            elif ty == "drawing":
                gname = t.get("glyph") or t.get("element") or t.get("drawing") or "stem_loop"
                tr.update({"glyph": _glyph(gname, notes, f"tracks[{i}]", "stem_loop"), "color": t.get("color")})
                if _pose(t):
                    tr["pose"] = _pose(t)
                dz = first(t, "size", "drawing_size")
                dz = {"small": .67, "large": 1.4, "big": 1.4}.get(str(dz).lower(), _num(dz)) if dz is not None else None
                if dz and dz != 1:
                    tr["size"] = max(.3, min(3.0, dz))         # the drawing, relative to its usual size
            else:
                seq = re.sub(r"\s+", "", str(t.get("sequence") or ""))
                tr.update({"sequence": seq[:400], "start": int(_num(t.get("start"), 1)),
                           "highlights": [{"start": int(_num(h.get("start"), 1)), "end": int(_num(h.get("end"), 1)),
                                           "label": str(h.get("label") or ""), "color": h.get("color")}
                                          for h in _list(t.get("highlights")) if isinstance(h, dict)]})
                if len(seq) > 400:
                    notes.append(f"tracks[{i}]: sequence cut to 400 residues")
            out["tracks"].append(tr)
        # a zoom names an earlier track (by id or by label) and, on a construct, the parts it opens from
        for i, tr in enumerate(out["tracks"]):
            if tr.get("under"):
                want = tr["under"].lower()
                src = next((o for o in out["tracks"][:i] if o["id"].lower() == want or o["label"].lower() == want
                            or slug(o["label"]).lower() == slug(want).lower()), None)
                if src is None and i and want in ("above", "previous", "true"):
                    src = out["tracks"][i - 1]
                if src is None:
                    notes.append(f"tracks[{i}].under: no earlier track '{tr['under']}', left out")
                    del tr["under"]
                else:
                    tr["under"] = src["id"]
            z = tr.get("zoom_of")
            if not z:
                continue
            want = z["track"].strip().lower()
            src = next((o for o in out["tracks"][:i] if o["id"].lower() == want or o["label"].lower() == want
                        or slug(o["label"]).lower() == slug(want).lower()), None)
            if src is None and i and want in ("", "above", "previous", "true"):
                src = out["tracks"][i - 1]
            if src is None:
                notes.append(f"tracks[{i}].zoom_of: no earlier track '{z['track']}', left out")
                del tr["zoom_of"]
                continue
            z["track"] = src["id"]
            for k_ in ("from", "to"):
                z[k_] = _part_id(z.get(k_), src.get("parts") or [])

    @staticmethod
    def model(raw, out, ids, notes):
        comps = []
        seen = set()
        for i, c in enumerate(_list(raw.get("compartments"))):
            if isinstance(c, str):
                c = {"type": c}
            ty = str(c.get("type") or c.get("id") or "").lower()
            ty = COMP_ALIASES.get(ty, ty)
            if ty not in COMPARTMENTS:
                ty = "region"
            cid = c.get("id") or ty
            cid = ids.take(cid, ty) if cid in seen or cid in ids.used else (ids.used.add(slug(cid)) or slug(cid))
            seen.add(cid)
            comp = {"id": cid, "type": ty, "label": str(c.get("label") if c.get("label") is not None
                                                        else COMPARTMENTS[ty][2]),
                    "color": c.get("color")}
            env = c.get("envelope") if c.get("envelope") is not None else c.get("outline")
            env = "none" if env is False else str(env or "").lower().strip()
            env = {"no": "none", "off": "none", "tint": "none", "false": "none", "two": "double"}.get(env, env)
            if env in ("double", "single", "none"):
                comp["envelope"] = env          # a closed outline: one line, two for a bacterial envelope, or none
                #                                 (a tinted region with no line round it: a condensate, a domain)
            if str(c.get("heads") or "").lower().strip() in ("pale", "plain", "light", "soft"):
                comp["heads"] = "pale"          # a short piece of bilayer with soft grey heads, no outlines
            side = _side(c.get("beside") or c.get("side"))
            if side:
                comp["beside"] = side           # a region set beside the cell (a neighbouring cell or tissue)
                wd = c.get("width") if c.get("width") is not None else c.get("share")
                if _num(wd) is not None and not isinstance(wd, bool) and 0 < float(_num(wd)) < 1:
                    comp["width"] = max(.05, min(.6, float(_num(wd))))      # its part of the page, pinned cells
                elif wd is not None:
                    notes.append(f"compartments[{len(comps)}].width: the region's part of the page width "
                                 "(0.2), left out")
            comps.append(comp)
        alias = {}
        ents = [_model_entity(e, i, ids, notes, comps, alias) for i, e in
                enumerate(_list(raw.get("entities") or raw.get("nodes")))]
        rels = _model_relations(raw.get("relations") or raw.get("edges") or raw.get("interactions"), ids, notes,
                                alias, "relations")
        lay = str(raw.get("layout") or "").lower().strip()
        lay = MODEL_LAYOUTS.get(lay, lay)
        if lay not in ("cell", "flow", "states", "closed", "cartoon"):
            lay = "states" if raw.get("states") else ("cell" if comps else "flow")
        if lay == "cell" and not comps:
            lay = "flow"
        out["routing"] = "curved" if str(raw.get("routing") or "").lower() in ("curved", "curve", "bezier", "smooth") \
            else "orthogonal"
        out.update({"layout": lay, "compartments": comps, "entities": ents, "relations": rels,
                    "direction": "down" if str(raw.get("direction", "")).lower() in ("down", "tb", "vertical") else "right"})
        if raw.get("legend") is False or str(raw.get("legend", "")).lower() in ("false", "none", "off", "no"):
            out["legend"] = False               # no key of the relation types under the figure
        elif lay == "cartoon" and (raw.get("legend") is True or str(raw.get("legend", "")).lower() in ("true", "yes")):
            out["legend"] = True                # (a cartoon has none unless asked)
        for ent, src in zip(ents, _list(raw.get("entities") or raw.get("nodes"))):
            w = src.get("with") if isinstance(src, dict) else None      # drawn docked on these, as one group
            w = [alias.get(str(v)) or alias.get(str(v).lower()) for v in ([w] if isinstance(w, str) else _list(w))]
            if [v for v in w if v and v != ent["id"]]:
                ent["with"] = [v for j, v in enumerate(w) if v and v != ent["id"] and v not in w[:j]][:5]
            if None in w:
                notes.append(f"entities: '{ent['id']}'.with names something that is not an entity, left out")
        num = raw.get("numbering") if raw.get("numbering") is not None else raw.get("step_numbers")
        if num is not None:                     # how the steps written on relations ("step": 1) are numbered
            num = {"true": "circle", "circled": "circle", "ring": "circle", "false": "none", "off": "none",
                   "no": "none", "number": "plain", "text": "plain"}.get(str(num).lower().strip(),
                                                                       str(num).lower().strip())
            if num in ("circle", "plain", "badge", "none"):
                out["numbering"] = num
            else:
                notes.append("numbering: circle, plain, badge or none; the style's is used")
        _m8_model_top(raw, out, notes)
        if _weight(raw.get("weight")):
            out["weight"] = _weight(raw.get("weight"))       # the weight of every arrow, pt
        wall = str(raw.get("wall") or "").lower().strip()
        if wall in ("double", "two", "envelope", "wide", "gram-negative"):
            out["wall"] = "double"              # a closed cell's wall as two outlines apart, its proteins across both
        arr = str(raw.get("arrange") or "").lower().strip()
        if arr in ("pinned", "pins", "pin", "fixed", "placed", "manual", "as drawn", "by hand"):
            out["arrange"] = "pinned"           # a closed cell laid out by its entities' "at" alone
        elif arr and arr not in ("auto", "automatic", "packed", "grid"):
            notes.append(f"arrange: '{arr}' is not known (\"pinned\"), the cell is arranged for you")
        asp = raw.get("aspect")
        if isinstance(asp, str) and re.fullmatch(r"\s*[\d.]+\s*[:/x]\s*[\d.]+\s*", asp):
            asp = [_num(v) for v in re.split(r"[:/x]", asp)]
        if isinstance(asp, (list, tuple)) and len(asp) == 2 and all(_num(v) for v in asp):
            asp = float(_num(asp[0])) / float(_num(asp[1]))
        if _num(asp) is not None and not isinstance(asp, bool) and float(_num(asp)) > 0:
            out["aspect"] = round(max(.4, min(4.0, float(_num(asp)))), 3)     # the cell's inside, width / height
        elif asp is not None:
            notes.append("aspect: the width of the cell's inside over its height (1.6, or \"16:10\"), left out")
        mem = raw.get("membrane")
        if mem is None:
            mem = next((c.get("extent") or c.get("length") or ("short" if c.get("short") else None)
                        for c in _list(raw.get("compartments")) if isinstance(c, dict)
                        and COMP_ALIASES.get(str(c.get("type") or "").lower(), str(c.get("type") or "").lower())
                        == "membrane"), None)
        if str(mem or "").lower().strip() in ("short", "piece", "patch", "local"):
            out["membrane"] = "short"           # a short piece of bilayer round the membrane proteins, not a band
        # entities on a ring, joined by curved arrows (a metabolic cycle, the cell cycle)
        cycles = []
        named = {}
        for e, src in zip(ents, _list(raw.get("entities") or raw.get("nodes"))):
            if isinstance(src, dict) and src.get("cycle"):
                named.setdefault(str(src["cycle"]), []).append(e["id"])
        raw_cycles = _list(raw.get("cycles") or raw.get("cycle") or raw.get("rings"))
        raw_cycles += [{"label": k, "members": v} for k, v in named.items()]
        for i, c in enumerate(raw_cycles):
            if isinstance(c, list):
                c = {"members": c}
            if not isinstance(c, dict):
                continue
            mem = []
            for m in _list(c.get("members") or c.get("entities") or c.get("nodes")):
                m = alias.get(str(m)) or alias.get(str(m).lower())
                if m and m not in mem and not any(m in c2["members"] for c2 in cycles):
                    mem.append(m)
            if len(mem) < 3:
                notes.append(f"cycles[{i}]: a ring needs three or more entities, left out")
                continue
            lab = c.get("label") if c.get("label") is not None else (c.get("center") or c.get("centre") or "")
            cycles.append({"id": ids.take(c.get("id") or f"cycle-{lab or i + 1}", "cycle"), "members": mem,
                           "label": str(lab), "clockwise": c.get("clockwise") is not False})
            xy = c.get("at")
            if isinstance(xy, (list, tuple)) and len(xy) == 2 and all(_num(v) is not None for v in xy):
                cycles[-1]["at"] = [max(0.0, min(1.0, float(_num(v)))) for v in xy]     # its centre in a closed cell
            elif xy is not None:
                notes.append(f"cycles[{i}].at: two numbers from 0 to 1 (across, down), left out")
            if _num(c.get("radius")) is not None and float(_num(c["radius"])) > 0:
                cycles[-1]["radius"] = max(.02, min(.5, float(_num(c["radius"]))))  # as a part of the cell's width
        if cycles:
            out["cycles"] = cycles
        cont = raw.get("container")
        if cont and lay in ("flow", "cartoon"):
            if not isinstance(cont, dict):
                cont = {"label": "" if cont is True else str(cont)}
            g = str(cont.get("glyph") or cont.get("type") or "cell").lower()
            out["container"] = {"id": ids.take(cont.get("id") or "container", "container"),
                                "label": str(cont.get("label") or ""), "color": cont.get("color"),
                                "envelope": "double" if g in ("bacterium", "bacteria", "envelope", "double")
                                or str(cont.get("envelope") or "").lower() == "double" else "single"}
        if lay != "states":
            return
        # a state series: the scene above written once, each state listing what differs
        scene = MODEL_LAYOUTS.get(str(raw.get("scene") or "").lower(), "")
        has_mem = any(e["glyph"] in G.GLYPHS and G.GLYPHS[e["glyph"]].membrane for e in ents)
        out["scene"] = scene if scene in ("cell", "flow", "closed") else ("cell" if comps or has_mem else "flow")
        states, added = [], {}
        for i, s_ in enumerate(_list(raw.get("states"))):
            if isinstance(s_, str):
                s_ = {"title": s_}
            if not isinstance(s_, dict):
                continue
            sid = ids.take(s_.get("id") or f"state{i + 1}", "state")
            changes = {}
            ch = s_.get("changes") or s_.get("change") or {}
            for k, v in (ch.items() if isinstance(ch, dict) else
                         [(c.get("id"), c) for c in _list(ch) if isinstance(c, dict)]):
                eid = alias.get(str(k)) or alias.get(str(k).lower())
                if not eid or not isinstance(v, dict):
                    notes.append(f"states[{i}].changes: '{k}' is not an entity, left out")
                    continue
                changes[eid] = _entity_change(v, notes, f"states[{i}].changes.{k}", comps)
            add = []
            for j, e in enumerate(_list(s_.get("add") or s_.get("adds"))):
                if isinstance(e, str):
                    e = {"label": e}
                key = str(e.get("id") or e.get("label") or "")
                if key in added:                    # the same thing added in a later state: one entity, one place
                    ent = dict(_model_entity(dict(e, id=None), j, _Ids(), notes, comps, {}), id=added[key])
                else:
                    ent = _model_entity(e, len(ents) + len(added) + j, ids, notes, comps, alias)
                    added[key] = ent["id"]
                add.append(ent)
            remove = []
            for k in _list(s_.get("remove") or s_.get("hide") or s_.get("without")):
                if isinstance(k, dict):             # a relation named by its ends: {"from": "A", "to": "B"}
                    ends = [alias.get(str(k.get(e_))) or alias.get(str(k.get(e_)).lower()) for e_ in ("from", "to")]
                    hit = [r["id"] for r in rels if [r["from"], r["to"]] == ends]
                else:
                    eid = alias.get(str(k)) or alias.get(str(k).lower())
                    hit = [eid] if eid else [r["id"] for r in rels if r["id"] in (str(k), slug(str(k)))]
                if hit:
                    remove.extend(hit)
                else:
                    notes.append(f"states[{i}].remove: '{k}' is not an entity or a relation, left out")
            res = s_.get("result") if s_.get("result") is not None else s_.get("outcome")
            if isinstance(res, str):
                res = {"text": res}
            state = {"id": sid, "title": str(s_.get("title") or s_.get("label") or s_.get("name") or ""),
                     "changes": changes, "add": add, "remove": remove,
                     "relations": _model_relations(s_.get("relations") or s_.get("add_relations"), ids, notes, alias,
                                                   f"states[{i}].relations", known=rels),
                     "result": {"text": str(res.get("text") or res.get("label") or ""), "color": res.get("color")}
                     if isinstance(res, dict) else None}
            states.append(state)
        if len(states) > 5:
            notes.append("states: more than 5 states, the first 5 drawn")
            states = states[:5]
        out["states"] = states
        tr = raw.get("transitions") if raw.get("transitions") is not None else raw.get("transition")
        trs = []
        for i in range(max(len(states) - 1, 0)):
            t = tr[i] if isinstance(tr, list) and i < len(tr) else (None if isinstance(tr, list) else tr)
            if isinstance(t, str) or t is None or t is False or t is True:
                t = {"type": t}
            ty = str(t.get("type") if t.get("type") not in (None, True) else "arrow").lower()
            ty = {"equilibrium": "reversible", "reversible": "reversible", "both": "reversible", "<->": "reversible",
                  "none": "none", "false": "none", "off": "none", "": "none"}.get(ty, "arrow")
            trs.append({"id": ids.take(f"transition{i + 1}", "transition"), "type": ty,
                        "label": str(t.get("label") or t.get("caption") or ""), "color": t.get("color"),
                        "dashed": bool(t.get("dashed"))})
        out["transitions"] = trs
        tl = raw.get("transition_length") if raw.get("transition_length") is not None else raw.get("arrow_length")
        if _num(tl) is not None and not isinstance(tl, bool) and float(_num(tl)) > 0:
            if abs(float(_num(tl)) - 1) > .01:      # the arrows between states that many times as long
                out["transition_length"] = max(.5, min(3.0, float(_num(tl))))
        elif tl is not None:
            notes.append("transition_length: a number (2: the arrows between states twice as long), left out")
        cl = str(raw.get("compartment_labels") if raw.get("compartment_labels") is not None else "first").lower()
        out["compartment_labels"] = {"all": "all", "true": "all", "none": "none", "false": "none",
                                     "off": "none"}.get(cl, "first")

    @staticmethod
    def concept(raw, out, ids, notes):
        stages = _list(raw.get("stages") or raw.get("cards") or raw.get("steps") or raw.get("nodes"))
        out["stages"] = []
        alias = {}
        for i, st_ in enumerate(stages):
            if isinstance(st_, str):
                st_ = {"title": st_}
            if not isinstance(st_, dict):
                continue
            gl = st_.get("glyphs") or st_.get("icons") or ([st_.get("glyph") or st_.get("icon")]
                                                          if st_.get("glyph") or st_.get("icon") else [])
            if isinstance(gl, str):
                gl = [gl]
            items = st_.get("items") or st_.get("bullets") or st_.get("points") or []
            if isinstance(items, str):
                items = [items]
            title = str(st_.get("title") or st_.get("label") or st_.get("name") or "")
            new_id = ids.take(st_.get("id") or title or f"stage{i + 1}", f"stage{i + 1}")
            for k_ in (st_.get("id"), title):
                if k_:
                    alias[str(k_)] = alias[str(k_).lower()] = new_id
            # a count of things, some of them coloured by kind (10 people, 3 of them infected), drawn as a block
            # of small pictograms; and a statistic set large ("86%"), which is then what the stage is about
            pic = st_.get("pictogram") or st_.get("people") or st_.get("counts")
            if pic is None and st_.get("count"):
                pic = {"glyph": gl[0] if gl else "human", "count": st_.get("count"),
                       "parts": [{"n": st_.get("highlight"), "color": st_.get("highlight_color")}]
                       if st_.get("highlight") else []}
                gl = gl[1:]
            if isinstance(pic, (int, float)):
                pic = {"count": pic}
            if isinstance(pic, dict):
                n_ = max(1, min(60, int(_num(pic.get("count") or pic.get("n") or pic.get("total"), 10) or 10)))
                parts = []
                for q in _list(pic.get("parts") or pic.get("groups") or pic.get("highlight"))[:5]:
                    q = {"n": q} if isinstance(q, (int, float)) else q if isinstance(q, dict) else {}
                    qn = int(_num(q.get("n") or q.get("count"), 0) or 0)
                    if qn > 0:
                        parts.append({"n": qn, "color": q.get("color"), "label": str(q.get("label") or "")})
                pic = {"glyph": _glyph(pic.get("glyph") or pic.get("icon") or "human", notes,
                                       f"stages[{i}].pictogram", "human"),
                       "count": max(n_, sum(q["n"] for q in parts)), "parts": parts, "color": pic.get("color"),
                       "rest": str(pic.get("rest") or pic.get("label") or "")}
            else:
                pic = None
            stat = st_.get("stat") or st_.get("statistic") or st_.get("number") or st_.get("value")
            if isinstance(stat, dict):
                stat = {"value": str(stat.get("value") or stat.get("text") or ""),
                        "note": str(stat.get("note") or stat.get("range") or stat.get("ci") or ""),
                        "color": stat.get("color")}
            elif stat not in (None, ""):
                stat = {"value": str(stat), "note": str(st_.get("stat_note") or st_.get("range") or ""),
                        "color": st_.get("stat_color")}
            out["stages"].append({
                "id": new_id, "title": title,
                "glyphs": [_glyph(g, notes, f"stages[{i}].glyph") for g in gl[:3] if g],
                "caption": str(st_.get("caption") or st_.get("text") or st_.get("detail") or ""),
                "items": [str(x) for x in items[:6]], "color": st_.get("color"),
                "hypothesis": bool(st_.get("hypothesis") or st_.get("proposed")),
                "pictogram": pic, "stat": stat if stat and stat.get("value") else None})
            if _pose(st_):
                out["stages"][-1]["pose"] = _pose(st_)
            # where the stage's name stands on a ring (under its drawing unless said) and its colour
            ls_ = str(st_.get("label_side") or st_.get("title_side") or "").lower()
            if ls_ in ("inside", "in", "within", "on"):
                out["stages"][-1]["label_side"] = "inside"
            elif ls_ and ls_ not in ("below", "under"):
                notes.append(f"stages[{i}].label_side: '{ls_}' is not inside or below, left out")
            lc = st_.get("label_color") or st_.get("title_color") or st_.get("name_color")
            if lc:
                out["stages"][-1]["label_color"] = str(lc)[:24]
        known = {s_["id"] for s_ in out["stages"]}

        def find(x):
            x = str(x or "")
            return x if x in known else alias.get(x, alias.get(x.lower(), x))
        links = []
        raw_links = raw.get("links") or raw.get("relations") or raw.get("edges") or raw.get("arrows")
        arr = str(raw.get("arrangement") or raw.get("layout") or "").lower().strip()
        cyc = arr in ("cycle", "ring", "circle", "loop", "circular")
        if raw_links is None:                       # a chain in the order given (a ring, for a cycle)
            raw_links = [{"from": a["id"], "to": b["id"]} for a, b in zip(out["stages"], out["stages"][1:])]
            if cyc and len(out["stages"]) > 2:
                raw_links.append({"from": out["stages"][-1]["id"], "to": out["stages"][0]["id"]})
        if cyc:
            out["arrangement"] = "cycle"
            out["center"] = str(raw.get("center") or raw.get("centre") or raw.get("middle") or "")
        for i, l_ in enumerate(_list(raw_links)):
            if not isinstance(l_, dict):
                continue
            a, b = find(l_.get("from") or l_.get("source")), find(l_.get("to") or l_.get("target"))
            if a not in known or b not in known:
                notes.append(f"links[{i}]: '{l_.get('from')}' or '{l_.get('to')}' is not a stage, left out")
                continue
            ty = str(l_.get("type") or "activates").lower().strip()
            ty = REL_ALIASES.get(ty, ty)
            if ty not in RELATIONS:
                ty = "activates"
            links.append({"id": ids.take(l_.get("id") or f"link-{a}-{b}", "link"), "from": a, "to": b, "type": ty,
                          "label": str(l_.get("label") or ""), "color": l_.get("color"),
                          "dashed": bool(l_.get("dashed")),
                          "hypothesis": bool(l_.get("hypothesis") or l_.get("proposed"))})
            lz = l_.get("label_size") if l_.get("label_size") is not None else l_.get("size")
            lz = {"large": 1.2, "big": 1.2, "small": .85}.get(str(lz).lower(), _num(lz)) if lz is not None else None
            if lz and lz != 1:
                links[-1]["label_size"] = max(.7, min(1.6, lz))   # the label's size, relative to the usual
        out["links"] = links
        if cyc:
            lz = raw.get("label_size") if raw.get("label_size") is not None else raw.get("link_label_size")
            lz = {"large": 1.2, "big": 1.2, "small": .85}.get(str(lz).lower(), _num(lz)) if lz is not None else None
            if lz and lz != 1:
                out["label_size"] = max(.7, min(1.6, lz))         # every arc label of the ring
            aw = _num(raw.get("arrow_weight") if raw.get("arrow_weight") is not None else raw.get("link_weight"))
            if aw and aw != 1:
                out["arrow_weight"] = max(.5, min(3.0, aw))       # the arcs' line weight, relative to the usual
            cw = _num(raw.get("center_width") if raw.get("center_width") is not None else raw.get("centre_width"))
            if cw:
                out["center_width"] = max(.2, min(1.0, cw))       # the middle words' line, as a share of the width
            rg = str(raw.get("ring") or raw.get("cycle_shape") or raw.get("ring_shape") or "").lower().strip()
            rg_ = {"box": "box", "rectangle": "box", "rect": "box", "square": "box", "columns": "box",
                   "round": "round", "circle": "round", "ellipse": "round", "oval": "round", "ring": "round"}.get(rg)
            if rg_:
                out["ring"] = rg_                                 # the round on a rectangle, or on an ellipse
            elif rg and rg != "auto":
                notes.append(f"ring: '{rg}' is not box or round, the usual round is drawn")
        out["phases"] = []
        for i, ph in enumerate(_list(raw.get("phases") or raw.get("groups") or raw.get("bands"))):
            if not isinstance(ph, dict):
                continue
            mem = [str(x) for x in _list(ph.get("stages") or ph.get("members"))]
            mem = [find(m) for m in mem]
            mem = [m for m in mem if m in known]
            if not mem:
                notes.append(f"phases[{i}]: no stages it names, left out")
                continue
            title = str(ph.get("title") or ph.get("label") or "")
            out["phases"].append({"id": ids.take(ph.get("id") or f"phase-{title or i + 1}", f"phase{i + 1}"),
                                  "title": title, "stages": mem, "color": ph.get("color")})
        out["conclusion"] = str(raw.get("conclusion") or raw.get("takeaway") or raw.get("summary") or "")

    @staticmethod
    def abstract(raw, out, ids, notes):
        arr = str(raw.get("arrangement") or raw.get("layout") or "").lower().strip()
        arr = ARRANGEMENTS.get(arr, arr)
        panels = _list(raw.get("panels") or raw.get("stages") or raw.get("columns") or raw.get("rows"))
        # a grid: the panels are its columns, "rows" names its rows, and item i of a column sits in row i
        grid_rows = None
        rows_ = raw.get("grid_rows") or raw.get("rows")
        if arr in ("grid", "table", "matrix") and (raw.get("panels") or raw.get("columns")) and rows_:
            panels = _list(raw.get("columns") or raw.get("panels"))
            grid_rows = [str((r.get("label") or r.get("title") or "") if isinstance(r, dict) else (r or ""))
                         for r in _list(rows_)][:8]
            row_cols = [(r.get("color") if isinstance(r, dict) else None) for r in _list(rows_)][:8]
            if not any(row_cols) and isinstance(raw.get("grid_row_colors"), list):
                row_cols = (list(raw["grid_row_colors"]) + [None] * 8)[:len(grid_rows)]
            if any(row_cols):
                out["grid_row_colors"] = row_cols     # a soft wash behind a row
            arr = "grid"
        elif arr in ("grid", "table", "matrix"):
            arr = "flow"
        alias = {}
        out["panels"] = []
        # a strip: one more panel, drawn across the full width above the arrangement (the mechanism over the
        # conditions it explains); normalised with the panels, then taken out again below
        strip = raw.get("strip") or raw.get("mechanism") or raw.get("lead")
        strip = dict(strip, _strip=True) if isinstance(strip, dict) and (
            strip.get("items") or strip.get("model") or strip.get("glyph") or _f7_has_diagram(strip)) else None
        if strip:
            panels = [strip] + list(panels)
        for i, p in enumerate(panels):
            if isinstance(p, str):
                p = {"title": p}
            if not isinstance(p, dict):
                continue
            title = str(p.get("title") or p.get("label") or p.get("name") or "")
            pid = ids.take(p.get("id") or title or ("strip" if p.get("_strip") else f"panel{i + 1}"),
                           f"panel{i + 1}")
            for k_ in (p.get("id"), title):
                if k_:
                    alias.setdefault(str(k_), pid)
                    alias.setdefault(str(k_).lower(), pid)
            items = []
            raw_items = p.get("items") or p.get("elements") or p.get("icons") or p.get("glyphs") or []
            if isinstance(raw_items, (str, dict)):
                raw_items = [raw_items]
            if not raw_items and (p.get("glyph") or p.get("icon")):
                raw_items = [{"glyph": p.get("glyph") or p.get("icon"), "label": p.get("caption") or ""}]
            for j, it in enumerate(raw_items[:8]):
                it = _abstract_item(it)
                if not it or (isinstance(it, dict) and it.get("empty")):
                    if grid_rows is not None:      # an empty cell keeps its place
                        items.append({"id": ids.take((it or {}).get("id") or f"{pid}-cell{j + 1}",
                                                     f"{pid}-cell{j + 1}"), "glyph": "",
                                      "empty": True, "label": "", "sub": "", "count": 1, "highlight": 0,
                                      "mark": None, "color": None})
                    continue
                lbl = str(it.get("label") or it.get("name") or it.get("title") or "")
                iid = ids.take(it.get("id") or lbl or it.get("glyph") or f"{pid}-item{j + 1}", f"{pid}-item{j + 1}")
                for k_ in (it.get("id"), lbl):
                    if k_:
                        alias.setdefault(str(k_), iid)
                        alias.setdefault(str(k_).lower(), iid)
                mark = str(it.get("mark") or it.get("change") or "").lower().strip() or None
                mark = MARK_ALIASES.get(mark, mark)
                cnt = int(_num(it.get("count"), 1) or 1)
                g_word = str(it.get("glyph") or it.get("icon") or it.get("type") or "").lower().strip()
                words = it.get("box") if isinstance(it.get("box"), str) else None
                if g_word in ("box", "text", "label", "words") or words:
                    # words in the place of a drawing: in a keyline box ("box"), or plain ("text")
                    it = {k_: v for k_, v in it.items() if k_ not in ("glyph", "icon", "type", "text", "box")}
                    it["_words"] = {"text": words or lbl, "boxed": bool(words) or g_word == "box"}
                    it["glyph"] = "protein"
                    lbl = lbl if words else ""
                elif not g_word and isinstance(it.get("words"), str) and it["words"].strip():
                    # (the form this function writes, read again: a saved spec is drawn the same)
                    it = dict(it, _words={"text": it["words"], "boxed": bool(it.get("boxed"))}, glyph="protein")
                items.append({
                    "id": iid, "glyph": _glyph(it.get("glyph") or it.get("icon") or it.get("type") or _guess_glyph(lbl),
                                               notes, f"panels[{i}].items[{j}]", "cell"),
                    "label": lbl, "sub": str(it.get("sub") or it.get("caption") or it.get("detail") or ""),
                    "count": max(1, min(60, cnt)), "highlight": int(_num(it.get("highlight"), 0) or 0),
                    "highlight_style": it.get("highlight_style"), "highlight_color": it.get("highlight_color"),
                    "mark": mark, "mark_color": it.get("mark_color"), "step": it.get("step"),
                    "color": it.get("color"), "legend": it.get("legend"),
                    "bold": bool(it.get("bold") or str(it.get("weight") or "").lower() == "bold")})
                if _pose(it):
                    items[-1]["pose"] = _pose(it)
                if it.get("arrow") is True or str(it.get("arrow") or "").lower() in ("right", "true", "under"):
                    items[-1]["arrow"] = True        # a long thin arrow under the caption
                    if it.get("arrow_color"):
                        items[-1]["arrow_color"] = it["arrow_color"]
                if _corner(it.get("corner")) in ("top left", "top right", "bottom left", "bottom right"):
                    items[-1]["corner"] = _corner(it.get("corner"))   # set on a corner of the panel's scene
                big = _num(it.get("size"), 0) if not isinstance(it.get("size"), dict) else 0
                words = {"large": 1.6, "big": 1.6, "hero": 2.0, "small": .7}
                big = big or words.get(str(it.get("size") or "").lower(), 0)
                if big and abs(big - 1) > .01:
                    items[-1]["size"] = max(.5, min(3.0, float(big)))
                asm = it.get("assembly") or it.get("subunits") or (it.get("parts") if isinstance(
                    it.get("parts"), list) and all(isinstance(q, str) for q in it["parts"]) else None)
                if isinstance(asm, list) and len(asm) >= 2:
                    # a complex as its named parts, docked: ["ZnF", "vWA", "UIM"] or [{label, color}]
                    parts_ = [{"label": str(q.get("label") or q.get("name") or ""), "color": q.get("color"),
                               **_c8_part(q, notes, f"panels[{i}].items[{j}]")}
                              if isinstance(q, dict) else {"label": str(q), "color": None} for q in asm][:7]
                    items[-1].update({"glyph": "", "assembly": [q for q in parts_ if q["label"]]})
                if it.get("_words"):
                    items[-1].update({"glyph": "", "words": it["_words"]["text"], "boxed": it["_words"]["boxed"]})
                m_ = it.get("meter") if it.get("meter") is not None else it.get("level")
                if m_ is not None and (it.get("meter") is not None or not (it.get("glyph") or it.get("icon"))):
                    # a level on a low-to-high scale: a slider in the item's place, or beside its drawing
                    v_ = {"low": .15, "medium": .5, "mid": .5, "moderate": .5, "high": .85, "none": 0, "max": 1,
                          "very high": .95, "very low": .05}.get(str(m_).lower().strip(), _num(m_))
                    if v_ is not None:
                        ends = [str(e) for e in _list(it.get("scale") or it.get("ends") or it.get("meter_ends"))][:2]
                        items[-1].update({"meter": max(0.0, min(1.0, v_ / 100 if v_ > 1 else v_)),
                                          "meter_ends": ends if len(ends) == 2 else ["Low", "High"]})
                        if not (it.get("glyph") or it.get("icon")):
                            items[-1]["glyph"] = ""
                        if str(it.get("meter_style") or "").lower().startswith(("v", "up")):
                            items[-1]["meter_style"] = "vertical"
                        items[-1].update(_sc_meter(it))
                if (it.get("callouts") or it.get("parts")) and not items[-1].get("assembly"):
                    # (with the pose, so a call-out can name a part the pose adds: a receptor, a posed loop)
                    items[-1]["callouts"] = _callouts(
                        it.get("callouts") or it.get("parts"), items[-1]["glyph"], notes, f"panels[{i}].items[{j}]",
                        dict(_pose(it), **({"receptors": _sc_receptors(it)} if _sc_receptors(it) else {})))
                items[-1].update(_sc_item(it, notes, f"panels[{i}].items[{j}]"))
                if it.get("scene") or it.get("contents"):
                    items[-1]["scene"] = _scene(it, notes, f"panels[{i}].items[{j}]")
                    if not (it.get("glyph") or it.get("icon")):
                        items[-1]["glyph"] = "round_cell"
                score = it.get("text") if it.get("text") is not None else it.get("score", it.get("value"))
                if not (it.get("glyph") or it.get("icon") or it.get("type")) and (score is not None or
                                                                                (mark and not lbl)):
                    # no drawing, only a score ("+++", "-", "42%") or a mark: set large in the item's place
                    sc_ = str(score).strip() if score is not None else ""
                    mk_ = MARK_ALIASES.get(sc_.lower()) or (sc_.lower() if sc_.lower() in MARK_NAMES else None)
                    items[-1].update({"glyph": "", "score": "" if mk_ else sc_, "mark": mk_ or mark})
                ch_ = it.get("chart")
                ch_ = {"type": ch_} if isinstance(ch_, str) else ch_ if isinstance(ch_, dict) else None
                if ch_:                  # a tiny schematic chart, no data: line | bars | heat, the axes named
                    ty_ = str(ch_.get("type") or "line").lower()
                    ty_ = "heat" if ty_.startswith(("heat", "field", "map")) else "bars" if ty_.startswith(
                        "bar") else "line"
                    items[-1]["chart"] = {"type": ty_, "x": str(ch_.get("x") or ""), "y": str(ch_.get("y") or ""),
                                          "title": str(ch_.get("title") or ""), "color": ch_.get("color"),
                                          "color2": ch_.get("color2")}
                    if not (it.get("glyph") or it.get("icon")):
                        items[-1]["glyph"] = "line_plot"
                plot = PLOTS.get(str(it.get("plot") or "").lower().strip())
                vals = it.get("values") or it.get("data")
                if plot and isinstance(vals, list) and vals:
                    def _nums(v):
                        return [n_ for n_ in (_num(x) for x in _list(v)) if n_ is not None]
                    series = [_nums(v) for v in vals] if isinstance(vals[0], list) else [_nums(vals)]
                    items[-1].update({"plot": plot, "values": [x for x in series if x][:6],
                                      "colors": [str(c) for c in _list(it.get("colors"))][:12],
                                      "labels": [str(c) for c in _list(it.get("labels"))][:12]})
                    if not (it.get("glyph") or it.get("icon")):
                        items[-1]["glyph"] = {"bars": "bar_chart", "line": "line_plot", "dots": "scatter_plot"}[plot]
            arrows = str(p.get("arrows") or ("none" if p.get("chain") is False else "chain")).lower()
            entry = {"id": pid, "title": title, "color": p.get("color"), "items": items,
                     "arrows": "none" if arrows in ("none", "no", "false", "off") else "chain",
                     "note": str(p.get("note") or p.get("caption") or ""), "step": p.get("step")}
            entry.update(_sc_panel(p))
            if isinstance(p.get("model"), dict):
                entry["model"] = p["model"]
            dg_ = p.get("diagram") if isinstance(p.get("diagram"), dict) else p.get("detail")
            if isinstance(dg_, dict) and (dg_.get("entities") or dg_.get("items") or dg_.get("nodes")):
                entry["diagram"] = _diagram(dg_, ids, pid, notes, f"panels[{i}].diagram")
            for k_ in ("sequence", "map", "figure", "embed"):   # a map (or another figure) drawn inside the panel
                if isinstance(p.get(k_), dict) and "model" not in entry:
                    kind_ = p[k_].get("kind") or ("sequence" if k_ in ("sequence", "map") else _kind_of(p[k_]))
                    if kind_ in ("model", "sequence", "experiment", "concept"):
                        entry["model"] = dict(p[k_], kind=kind_)
            out["panels"].append(entry)
        known_i = {it["id"] for p_ in out["panels"] for it in p_["items"]}
        known_e = {}                                # the entities of the panels' free diagrams, by id
        for p_ in out["panels"]:
            for e_ in (p_.get("diagram") or {}).get("entities") or []:
                known_e[e_["id"]] = p_["id"]
                if e_["label"]:
                    alias.setdefault(e_["label"], e_["id"])
                    alias.setdefault(e_["label"].lower(), e_["id"])
        if strip and out["panels"]:
            out["strip"] = out["panels"].pop(0)
        for k_ in ("under", "sequence", "map"):      # one map across the full width under all the panels
            u_ = raw.get(k_)
            if isinstance(u_, dict) and isinstance(u_.get("model"), dict) and u_["model"].get("kind"):
                u_ = u_["model"]
            if isinstance(u_, dict) and "under" not in out:
                kind_ = u_.get("kind") or ("sequence" if k_ != "under" or u_.get("tracks") else _kind_of(u_))
                if kind_ in ("model", "sequence", "experiment", "concept"):
                    out["under"] = {"id": ids.take("under", "under"), "title": "", "items": [], "color": None,
                                    "arrows": "none", "note": "", "step": None, "model": dict(u_, kind=kind_)}
                    out["under"].update(_f8_under(raw.get(k_), u_))
        known_p = {p_["id"] for p_ in out["panels"]}

        def find(x):
            x = str(x or "")
            if x in known_p or x in known_i or x in known_e:
                return x
            return alias.get(x, alias.get(x.lower(), x))
        links = []
        raw_links = raw.get("links") or raw.get("arrows") or raw.get("relations") or raw.get("edges")
        # (an empty list is "no arrows", not "the usual ones": a flow keeps none)
        no_links = raw_links is None and (raw.get("links") == [] or raw.get("links") is False)
        for i, l_ in enumerate(_list(raw_links)):
            if not isinstance(l_, dict):
                continue
            a, b = find(l_.get("from") or l_.get("source")), find(l_.get("to") or l_.get("target"))
            ok = (a in known_p and b in known_p) or (a in known_i and b in known_i)
            free = (a in known_e or b in known_e) and (a in known_e or a in known_i) and (
                b in known_e or b in known_i) and a != b
            free = free or (a in known_e and b in known_p)      # an entity to a panel (a column's head)
            if not (ok or free):
                notes.append(f"links[{i}]: '{l_.get('from')}' -> '{l_.get('to')}' must join two panels or two items, "
                             f"left out")
                continue
            ty = str(l_.get("type") or "activates").lower().strip()
            ty = REL_ALIASES.get(ty, ty)
            links.append({"id": ids.take(l_.get("id") or f"link-{a}-{b}", "link"), "from": a, "to": b,
                          "type": ty if ty in RELATIONS else "activates", "label": str(l_.get("label") or ""),
                          "color": l_.get("color"), "blocked": bool(l_.get("blocked") or l_.get("stop")),
                          "style": "hollow" if str(l_.get("style") or "").lower() in ("hollow", "outline", "open")
                          else None,
                          "hypothesis": bool(l_.get("hypothesis") or l_.get("proposed") or l_.get("dashed"))})
            links[-1].update(_sc_item_link(l_))
            links[-1].update(_c8_link(l_))
            if free:                 # from an entity of one panel's diagram to one of another's: a drawn line
                links[-1].update(_free_line(l_, str(l_.get("type") or "").lower() == "block" or bool(
                    l_.get("block"))), free=True, dashed=bool(l_.get("dashed")), hypothesis=False)
                if _num(l_.get("bend")) is not None:
                    links[-1]["bend"] = max(-2.5, min(2.5, _num(l_.get("bend"))))
            if l_.get("step") is not None or l_.get("number") is not None:     # a numbered badge on the arrow
                n_ = l_.get("step") if l_.get("step") is not None else l_.get("number")
                links[-1]["step"] = str(int(n_) if isinstance(n_, float) and n_ == int(n_) else n_).strip()[:3]
        out["links"] = links
        if grid_rows is not None:
            out["grid_rows"] = grid_rows
        out.update(_sc_page(raw))
        out.update(_c8_page(raw, notes))
        pr_ = raw.get("per_row") if raw.get("per_row") is not None else raw.get("columns")
        if isinstance(pr_, (int, float)) and not isinstance(pr_, bool) and pr_ >= 1:
            out["per_row"] = int(pr_)
        rows = []
        for r in _list(raw.get("compare") or raw.get("outcomes") or raw.get("table")):
            if isinstance(r, dict) and (r.get("label") or r.get("measure")):
                vals = r.get("values") or r.get("marks") or [r.get("left"), r.get("right")]
                vals = [MARK_ALIASES.get(str(v).lower().strip(), v) if v is not None else "" for v in _list(vals)]
                rows.append({"label": str(r.get("label") or r.get("measure")), "values": vals,
                             "colors": r.get("colors")})
                if r.get("color"):
                    rows[-1]["color"] = r["color"]
        out["compare"] = rows
        tl = raw.get("timeline")
        if isinstance(tl, str):
            tl = {"label": tl}
        if isinstance(tl, dict):
            out["timeline"] = {k: str(tl.get(k) or "") for k in ("start", "end", "label")}
            out["timeline"]["color"] = tl.get("color")
        # tracks: long coloured arrows in lanes under the panels (lineages, treatments, phases), each from one
        # panel to another or to the end, and one may branch off another
        tracks, tnames = [], {}
        for i, t in enumerate(_list(raw.get("tracks") or raw.get("lineages") or raw.get("lanes"))[:6]):
            t = {"label": t} if isinstance(t, str) else t if isinstance(t, dict) else None
            if not t:
                continue
            lbl = str(t.get("label") or t.get("name") or t.get("title") or "")
            tid = ids.take(t.get("id") or (f"track-{lbl}" if lbl else None) or f"track{i + 1}", f"track{i + 1}")
            for k_ in (t.get("id"), lbl):
                if k_:
                    tnames[str(k_).lower()] = tid
            a_, b_ = find(t.get("from") or t.get("start")), find(t.get("to") or t.get("end"))
            br = t.get("branch") or t.get("from_track") or t.get("branches_from") or t.get("parent")
            tracks.append({"id": tid, "label": lbl, "color": t.get("color"),
                           "from": a_ if a_ in known_p else None, "to": b_ if b_ in known_p else None,
                           "branch": str(br).lower() if br else None,
                           "rise_to": (lambda r_: r_ if r_ in known_p else None)(
                               find(t.get("rise_to") or t.get("reaches") or t.get("until"))),
                           "note": str(t.get("note") or t.get("caption") or t.get("detail") or ""),
                           "dashed": bool(t.get("dashed"))})
        for t in tracks:                    # a track may branch off one that is listed after it
            t["branch"] = tnames.get(t["branch"], t["branch"] if t["branch"] in {x["id"] for x in tracks} else None)
            if t["branch"] == t["id"]:
                t["branch"] = None
        if tracks:
            out["tracks"] = tracks
        z = raw.get("zoom") or raw.get("inset") or raw.get("callout")
        if isinstance(z, dict):
            out["zoom"] = {"from": find(z.get("from") or z.get("item")), "to": find(z.get("to") or z.get("panel"))}
            out["zoom"].update(_f7_zoom(z))
        lg = raw.get("legend") or raw.get("key")
        lp_ = str(raw.get("legend_place") or (lg if isinstance(lg, str) else "")).lower().strip()
        if lp_ in ("inside", "in", "box", "inset") and any(p_.get("diagram") for p_ in out["panels"]):
            out["legend_place"] = "inside"            # a grey box inside the diagram panel, not a row under
            out["legend_corner"] = _corner(raw.get("legend_corner"), "left")
        if lp_ in ("right", "side", "column", "beside"):
            out["legend_place"] = "right"             # a column at the right of the panels, not a strip under
        if isinstance(lg, list):
            out["legend"] = [dict({"glyph": _glyph(e.get("glyph") or e.get("icon"), notes, f"legend[{i}]", "cell"),
                                   "label": str(e.get("label") or ""), "color": e.get("color")},
                                  **({"highlight": True} if e.get("highlight") or e.get("ring") else {}),
                                  **_sc_key_shape(e))
                             for i, e in enumerate(lg) if isinstance(e, dict)]
        elif lg:
            out["legend"] = True
        ps_ = PANEL_STYLES.get(str(raw.get("panel_style") or raw.get("panels_style") or "").lower().strip())
        if ps_:
            out["panel_style"] = ps_
        pc_ = raw.get("panel_color") or raw.get("panels_color")
        if isinstance(pc_, str) and pc_.strip():     # every panel the same plain colour ("grey": Cell's #EDEDED)
            out["panel_color"] = {"grey": "#EDEDED", "gray": "#EDEDED"}.get(pc_.lower().strip(), pc_.strip())
        ss_ = {"none": "none", "plain": "none", "bare": "none", "ellipse": "ellipse", "oval": "ellipse",
               "card": "card"}.get(str(raw.get("strip_style") or "").lower().strip())
        if ss_ and ss_ != "card":
            out["strip_style"] = ss_
        if str(raw.get("measure_style") or "").lower().strip() in ("word", "words", "text", "plain"):
            out["measure_style"] = "word"
        gr_ = raw.get("ground") if "ground" in raw else raw.get("background")
        if gr_ is False or (isinstance(gr_, str) and gr_.lower() in ("none", "white", "no")):
            out["ground"] = False                 # a white page even where the style tints it
        elif isinstance(gr_, str) and gr_:
            out["ground"] = gr_
        hs_ = str(raw.get("headline_style") or "").lower()
        if hs_ in ("banner", "bar", "box"):
            out["headline_style"] = "banner"
        elif hs_ in ("underline", "underlined", "rule", "ruled"):
            out["headline_style"] = "underline"
        out.update(_f8_headline(raw))
        for k_ in ("headline", "takeaway"):
            v = raw.get(k_) or (raw.get("banner") if k_ == "headline" else raw.get("conclusion") or raw.get("message"))
            if v:
                out[k_] = " \u2192 ".join(map(str, v)) if isinstance(v, (list, tuple)) else str(v)
        # a headline that is a causal chain: terms, each with an optional up / down mark, joined by arrows
        # (Cell PMC9596383: "M. tuberculosis -> up mTORC1 signalling -> up OXPHOS -> down macrophage death")
        hl = raw.get("headline") or raw.get("banner")
        chain = raw.get("headline_chain")
        if chain is None and (isinstance(hl, (list, tuple)) or (hs_ == "chain" and isinstance(hl, str))):
            chain = hl if isinstance(hl, (list, tuple)) else re.split(r"\s*(?:\u2192|->|=>)\s*", hl)
        if chain:
            terms = [dict(_chain_term(t), **_c8_term(t, notes)) for t in _list(chain)]
            terms = [t for t in terms if t["text"]][:6]
            if len(terms) >= 2:
                out["headline_chain"] = terms
                out["headline"] = " \u2192 ".join(
                    (MARK_GLYPH_TEXT.get(t["mark"], "") + t["text"]) for t in terms)
                out.pop("headline_style", None)
        if not arr or arr not in ARRANGEMENTS.values():
            n = len(out["panels"])
            if out.get("zoom"):
                arr = "zoom"
            elif out.get("timeline") or out.get("tracks"):
                arr = "timeline"
            elif raw.get("hub") or raw.get("center") or raw.get("centre"):
                arr = "hub"
            elif rows or n == 2:
                arr = "compare"
            elif n >= 3 and all(len(p_["items"]) >= 2 for p_ in out["panels"]) and raw_links is None:
                arr = "bands"
            else:
                arr = "flow"
        out["arrangement"] = arr
        if arr == "flow" and raw_links is not None and not links:
            out["arrows"] = "none"                   # (asked for: read again, no arrows are added)
        if arr == "flow" and raw_links is None and not no_links:      # panels in order, a block arrow each
            ps_ = out["panels"]
            out["links"] = [{"id": ids.take(f"flow-{a['id']}-{b['id']}", "link"), "from": a["id"], "to": b["id"],
                             "type": "activates", "label": "", "color": None, "blocked": False, "style": None,
                             "hypothesis": False}
                            for a, b in zip(ps_, ps_[1:])]


    @staticmethod
    def argument(raw, out, ids, notes):
        claim = raw.get("claim") or {}
        if isinstance(claim, str):
            claim = {"title": claim}
        title = str(claim.get("title") or claim.get("text") or raw.get("headline") or raw.get("title") or "").strip()
        arr = str(claim.get("arrange") or claim.get("arrangement") or raw.get("arrange")
                  or raw.get("arrangement") or "").lower().strip()
        arr = {"rows": "rows", "row": "rows", "bands": "rows", "stacked": "rows", "lineages": "rows",
               "columns": "columns", "column": "columns", "side by side": "columns", "compare": "columns"}.get(arr)
        stages = [str(x.get("label") or x.get("title") or "") if isinstance(x, dict) else str(x)
                  for x in _list(claim.get("stages") or claim.get("rows") or raw.get("stages"))][:6]
        cases = []
        raw_cases = _list(claim.get("cases") or raw.get("cases") or claim.get("conditions") or raw.get("conditions"))
        for i, c in enumerate(raw_cases[:5]):
            if isinstance(c, str):
                c = {"title": c}
            if not isinstance(c, dict):
                continue
            ctitle = str(c.get("title") or c.get("label") or c.get("name") or "")
            cid = ids.take(c.get("id") or ctitle or f"case{i + 1}", f"case{i + 1}")
            role = _arg_role(c.get("role"))
            if not role:
                role = "subject" if (i > 0 or len(raw_cases) == 1) else "reference"
            cprop = bool(c.get("proposed") or c.get("hypothesis"))
            items = []
            raw_items = c.get("items") or c.get("elements") or c.get("cells") or []
            if isinstance(raw_items, (str, dict)):
                raw_items = [raw_items]
            for j, it in enumerate(raw_items[:8]):
                if it is None or it == "" or it is False:
                    items.append(None)          # nothing at this stage in this case
                    continue
                it = _abstract_item(it)
                if not it:
                    items.append(None)
                    continue
                lbl = str(it.get("label") or it.get("name") or it.get("title") or "")
                g_raw = it.get("glyph") or it.get("icon") or it.get("type")
                box = str(g_raw or "").lower() in ("box", "pill", "text", "label") or (not g_raw and it.get("box"))
                iid = ids.take(it.get("id") or (f"{cid}-{lbl}" if lbl else None) or f"{cid}-item{j + 1}",
                               f"{cid}-item{j + 1}")
                mark = str(it.get("mark") or "").lower().strip() or None
                mark = MARK_ALIASES.get(mark, mark)
                items.append({
                    "id": iid,
                    "glyph": "box" if box else _glyph(g_raw or _guess_glyph(lbl), notes,
                                                      f"claim.cases[{i}].items[{j}]", "protein"),
                    "label": lbl, "note": str(it.get("note") or it.get("sub") or it.get("caption") or ""),
                    "proposed": bool(it.get("proposed") or it.get("hypothesis") or it.get("predicted")
                                     or (cprop and it.get("proposed") is not False)),
                    "role": _arg_role(it.get("role")), "color": it.get("color"),
                    "absent": bool(it.get("absent") or it.get("lost") or it.get("missing")),
                    "unknown": bool(it.get("unknown")) or mark == "?",
                    "mark": mark if mark in ("x", "check", "up", "down") else None,
                    "via": str(it.get("via") or it.get("arrow") or ""),
                    "count": max(1, min(6, int(_num(it.get("count"), 1) or 1))),
                    "italic": bool(it.get("italic") or it.get("gene"))})
            icon = c.get("icon") or c.get("organism") or c.get("glyph")
            cases.append({"id": cid, "title": ctitle, "icon": _glyph(icon, notes, f"claim.cases[{i}].icon", "cell")
                          if icon else None, "role": role, "proposed": cprop, "items": items,
                          "note": str(c.get("note") or c.get("sub") or ""),
                          "frame": str(c.get("frame") or ""),
                          "result": str(c.get("result") or c.get("outcome") or ""),
                          "arrows": "none" if str(c.get("arrows") or "").lower() in ("none", "no", "false", "off")
                          or c.get("arrows") is False else "chain"})
        fig = claim.get("figure") or claim.get("model") or raw.get("figure")
        out["claim"] = {"title": title, "stages": stages, "cases": cases,
                        "arrange": arr or ("rows" if len(cases) > 3 else "columns")}
        if isinstance(fig, dict) and not cases:
            if "kind" not in fig and claim.get("model"):
                fig = dict(fig, kind="model")
            out["claim"]["figure"] = fig
        out["title"] = out["title"] or title
        ev = []
        raw_ev = _list(raw.get("evidence") or raw.get("charts") or raw.get("panels"))
        for i, e in enumerate(raw_ev[:4]):
            if isinstance(e, str):
                e = {"title": e}
            if not isinstance(e, dict):
                continue
            eid = ids.take(e.get("id") or f"ev{i + 1}", f"ev{i + 1}")
            bars = []
            raw_bars = e.get("bars") or e.get("values") or e.get("data") or []
            if isinstance(raw_bars, dict):
                raw_bars = [{"label": k_, "value": v_} for k_, v_ in raw_bars.items()]
            for j, b in enumerate(_list(raw_bars)[:8]):
                if not isinstance(b, dict):
                    b = {"value": b}
                lbl = str(b.get("label") or b.get("name") or "")
                note = str(b.get("note") or b.get("sub") or "")
                words = f"{lbl} {note}".lower()
                expected = bool(b.get("expected") or b.get("proposed") or b.get("null")
                                or re.search(r"\b(expected|by chance|if inherited|predicted)\b", words))
                role = _arg_role(b.get("role"))
                if not role:
                    ctrl = (b.get("control") or expected
                            or re.search(r"\b(control|chance|shuffled|random|scrambled|background|decoy)", words))
                    role = "control" if ctrl else "subject"
                n = b.get("n")
                if isinstance(n, (int, float)) and not isinstance(n, bool):
                    n = f"n = {n:,}" if float(n).is_integer() else f"n = {n}"
                segs = []
                for sg in _list(b.get("segments") or b.get("parts")):
                    if isinstance(sg, dict) and _num(sg.get("value")) is not None:
                        segs.append({"value": _num(sg.get("value")), "role": _arg_role(sg.get("role")) or "subject",
                                     "color": sg.get("color"), "label": str(sg.get("label") or "")})
                rng = b.get("range") or b.get("error")
                rng = [_num(rng[0]), _num(rng[1])] if isinstance(rng, list) and len(rng) == 2 else None
                if rng and (rng[0] is None or rng[1] is None):
                    rng = None
                val = _num(b.get("value"))
                if val is None and not segs:
                    notes.append(f"evidence[{i}].bars[{j}]: no value, left out")
                    continue
                gl = b.get("glyph") or b.get("icon")
                bars.append({"id": ids.take(b.get("id") or (f"{eid}-{lbl}" if lbl else None) or f"{eid}-bar{j + 1}",
                                            f"{eid}-bar{j + 1}"),
                             "label": lbl, "n": str(n or ""), "note": note,
                             "value": val if val is not None else sum(x["value"] for x in segs),
                             "segments": segs[:5], "role": role, "color": b.get("color"), "expected": expected,
                             "range": rng, "text": str(b.get("text") if b.get("text") is not None else ""),
                             "glyph": _glyph(gl, notes, f"evidence[{i}].bars[{j}].glyph") if gl else None,
                             "italic": bool(b.get("italic") or b.get("gene"))})
            ev.append({"id": eid, "title": str(e.get("title") or e.get("finding") or e.get("label") or ""),
                       "axis": str(e.get("axis") or e.get("xlabel") or e.get("measure") or e.get("unit") or ""),
                       "max": _num(e.get("max")), "bars": bars})
        out["evidence"] = ev
        key = raw.get("key")
        if key is False or (isinstance(key, str) and key.lower() in ("none", "no", "false", "off")):
            out["key"] = False
        else:
            key = key if isinstance(key, dict) else {}
            out["key"] = {"seen": str(key.get("seen") or "seen"), "proposed": str(key.get("proposed") or "proposed")}


def _arg_role(r):
    k = str(r or "").lower().strip()
    return {"subject": "subject", "new": "subject", "proposed": "subject", "focus": "subject", "accent": "subject",
            "reference": "reference", "known": "reference", "usual": "reference", "typical": "reference",
            "ref": "reference", "control": "control", "context": "control", "neutral": "control",
            "background": "control", "third": "third", "other": "third", "site": "third",
            "highlight": "third"}.get(k)


ARRANGEMENTS = {"bands": "bands", "rows": "bands", "stacked": "bands", "stack": "bands", "conditions": "bands",
                "compare": "compare", "comparison": "compare", "side by side": "compare", "side-by-side": "compare",
                "versus": "compare", "vs": "compare", "columns": "compare",
                "flow": "flow", "workflow": "flow", "steps": "flow", "chain": "flow",
                "grid": "grid", "table": "grid", "matrix": "grid",
                "zoom": "zoom", "inset": "zoom", "callout": "zoom", "magnify": "zoom", "zoom in": "zoom",
                "timeline": "timeline", "time": "timeline", "progression": "timeline", "course": "timeline",
                "hub": "hub", "radial": "hub", "spokes": "hub", "centre": "hub", "center": "hub"}
MARK_GLYPH_TEXT = {"up": "\u2191 ", "down": "\u2193 ", "up2": "\u2191\u2191 ", "down2": "\u2193\u2193 ",
                   "x": "\u2717 ", "check": "\u2713 "}


def _chain_term(t):
    """One term of a headline chain: {"text", "mark"} from a dict, or from a string such as "up mTORC1" or
    "\u2191 OXPHOS"."""
    if isinstance(t, dict):
        text = str(t.get("text") or t.get("label") or "").strip()
        mark = MARK_ALIASES.get(str(t.get("mark") or "").lower().strip(), t.get("mark") or None)
    else:
        text, mark = str(t).strip(), None
        m_ = re.match(r"^(\u2191\u2191|\u2193\u2193|\u2191|\u2193|up|down|increased|decreased|higher|lower)\s+(.+)$",
                      text, re.I)
        if m_:
            mark, text = MARK_ALIASES.get(m_.group(1).lower(), m_.group(1).lower()), m_.group(2).strip()
    if mark not in ("up", "down", "up2", "down2", "x", "check"):
        mark = None
    return {"text": text, "mark": mark}


MARK_NAMES = ("up", "down", "up2", "down2", "x", "check", "block", "?")
MARK_ALIASES = {"increase": "up", "increased": "up", "higher": "up", "more": "up", "\u2191": "up",
                "decrease": "down", "decreased": "down", "lower": "down", "less": "down", "\u2193": "down",
                "none": "x", "absent": "x", "lost": "x", "no": "x", "cross": "x", "\u2717": "x",
                "yes": "check", "present": "check", "tick": "check", "\u2713": "check", "blocked": "block",
                "stop": "block", "unknown": "?", "\u2191\u2191": "up2", "strongly increased": "up2",
                "much higher": "up2", "double up": "up2", "\u2193\u2193": "down2", "strongly decreased": "down2",
                "much lower": "down2", "double down": "down2"}
PANEL_STYLES = {"tint": "tint", "tinted": "tint", "rules": "rules", "dashed": "rules", "separators": "rules",
                "lines": "rules", "cards": "cards", "grey": "cards", "gray": "cards",
                "outline": "outline", "boxes": "outline", "border": "outline", "plain": "plain", "none": "plain",
                "unframed": "plain", "open": "plain", "free": "plain", "bare": "plain"}
PLOTS = {"bars": "bars", "bar": "bars", "bar chart": "bars", "line": "line", "lines": "line", "curve": "line",
         "dots": "dots", "dot": "dots", "points": "dots"}


def _callouts(raw, glyph, notes, where, pose=None):
    """Labels on leader lines to parts of one element: {"spike": "S protein"} or [{"part"|"at": [x, y], "label",
    "side"?}]. A part is one the element names (glyphs.PARTS) or a place in its box as two fractions. pose: how the
    element is drawn this time, so that a part the pose adds or moves (a named receptor, a loop's tip) is found."""
    if isinstance(raw, dict):
        raw = [{"part": k, "label": v} if not isinstance(v, dict) else {"part": k, **v} for k, v in raw.items()]
    out = []
    for c in _list(raw)[:10]:
        if not isinstance(c, dict):
            continue
        at = c.get("at")
        part = str(c.get("part") or c.get("of") or "").strip()
        if isinstance(at, (list, tuple)) and len(at) == 2 and all(isinstance(v, (int, float)) for v in at):
            xy = (max(0., min(1., float(at[0]))), max(0., min(1., float(at[1]))))
        else:
            xy = G.part_at(glyph, part, pose) if pose else G.part_at(glyph, part)
        if not xy:
            known = sorted(G.PARTS.get(glyph, {}))
            notes.append(f"{where}: '{glyph}' names no part '{part}'"
                         + (f" (it has: {', '.join(known)})" if known else "; give \"at\": [x, y] as fractions")
                         + "; call-out dropped")
            continue
        side = str(c.get("side") or "").lower()
        out.append({"part": part, "at": [round(xy[0], 3), round(xy[1], 3)],
                    "label": str(c.get("label") or c.get("text") or part),
                    "side": side if side in ("left", "right") else None})
    return out


def _abstract_item(it):
    """An item from a dict, a glyph name, or "glyph: label"."""
    if isinstance(it, dict):
        return it
    if not isinstance(it, str) or not it.strip():
        return None
    t = it.strip()
    if ":" in t:
        g, lbl = (x.strip() for x in t.split(":", 1))
        if G.find(g):
            return {"glyph": g, "label": lbl}
    if G.find(t):
        return {"glyph": t, "label": ""}
    return {"label": t}


SCENE_FRAMES = {"vessel": "vessel", "blood vessel": "vessel", "blood": "vessel", "capillary": "vessel",
                "tissue": "tissue", "box": "tissue", "region": "tissue", "niche": "tissue", "medium": "tissue",
                "dish": "dish", "well": "dish", "culture": "dish", "tube": "dish",
                "circle": "circle", "round": "circle", "follicle": "circle", "ellipse": "circle",
                "cell": "cell", "field": "none", "none": "none", "open": "none",
                "room": "room", "place": "room", "site": "room", "setting": "room", "container": "room"}
_ZONE = {"top": 0, "upper": 0, "left": 0, "first": 0, "a": 0, "0": 0, "1": 0,
         "bottom": 1, "lower": 1, "right": 1, "second": 1, "b": 1, "2": 1,
         "center": 2, "centre": 2, "both": 2, "middle": 2, "across": 2}
ZONES = ("first", "second", "center")     # how a content's zone is written in a normalised spec


def _scene(it, notes, where):
    """A small scene in an item's place: a frame (a vessel, a tissue, a dish, a circle, one cell, or none) with
    kinds of cells scattered in it, a row of cells lining one side, and at most two zones."""
    sc = it.get("scene")
    d = sc if isinstance(sc, dict) else {}
    fr_ = d.get("frame") if isinstance(d.get("frame"), dict) else it.get("frame") if isinstance(
        it.get("frame"), dict) else None
    fglyph, fpose = d.get("frame_glyph") if d.get("frame") == "glyph" else None, d.get("frame_pose")
    if fr_ and (fr_.get("glyph") or fr_.get("element")):     # any element as the frame, drawn at the frame's size
        fglyph, fpose = slug(str(fr_.get("glyph") or fr_.get("element")), "cell").replace("-", "_"), _pose(fr_)
    if fglyph and not G.find(fglyph):
        notes.append(f"{where}: scene frame '{fglyph}' is not an element this engine draws; drawn as a plain cell")
    frame = "glyph" if fglyph else str((sc if isinstance(sc, str) else None) or (
        d.get("frame") if isinstance(d.get("frame"), str) else None) or d.get("in") or (
        it.get("frame") if isinstance(it.get("frame"), str) else None) or "tissue").lower().strip()
    if frame not in SCENE_FRAMES and not fglyph:
        notes.append(f"{where}: scene frame '{frame}' is not one of vessel, tissue, dish, circle, cell, room, none; "
                     "drawn as a tissue")
    zones = []
    for z in _list(d.get("zones") or it.get("zones"))[:2]:
        z = {"label": z} if isinstance(z, str) else z if isinstance(z, dict) else {}
        zones.append({"label": str(z.get("label") or z.get("title") or z.get("name") or ""),
                      "color": z.get("color"), "result": str(z.get("result") or z.get("outcome") or "")})
    znames = {z["label"].lower(): k for k, z in enumerate(zones) if z["label"]}
    contents = []
    for c in _list(d.get("contents") or it.get("contents") or d.get("cells") or it.get("cells"))[:8]:
        c = _abstract_item(c)
        if not c:
            continue
        lbl = str(c.get("label") or c.get("name") or "")
        zk = str(c.get("zone") if c.get("zone") is not None else "").lower().strip()
        g_raw = c.get("glyph") or c.get("icon")
        names = c.get("names")           # one short name beside each individual: ["A", "B"] or "A B"
        names = [str(n)[:6] for n in (names.split() if isinstance(names, str) else _list(names))][:40]
        mode = str(c.get("named") or c.get("naming") or "").lower().strip()
        if not mode and str(c.get("name") or "").lower() in ("once", "each", "none") and c.get("label"):
            mode = str(c["name"]).lower()
        mode = {"all": "each", "every": "each", "no": "none", "false": "none", "first": "once"}.get(mode, mode)
        cols = [str(v) for v in _list(c.get("colors") or c.get("shades")) if isinstance(v, str)][:40]
        calls = []                       # a part of one member named on a short leader: "BCR" or {label, side}
        for q in _list(c.get("callouts") or c.get("callout"))[:3]:
            q = {"label": q} if isinstance(q, str) else q if isinstance(q, dict) else {}
            if q.get("label"):
                calls.append({"label": str(q["label"]), "side": _sc_side(q.get("side")) or ""})
                lead = q.get("leader") if q.get("leader") is not None else q.get("line")
                if lead is False or (lead is None and re.fullmatch(r"\(?\d{1,2}\)?", str(q["label"]).strip())):
                    calls[-1]["leader"] = False       # a bare step mark stands beside its cell, no leader
        at = c.get("at") or c.get("position") or c.get("positions") or []
        if isinstance(at, (list, tuple)) and len(at) == 2 and all(isinstance(v, (int, float)) for v in at):
            at = [at]                    # where a member sits in the frame: [x, y] from 0 to 1, or one pair each
        at = [[max(0.0, min(1.0, float(q[0]))), max(0.0, min(1.0, float(q[1])))] for q in _list(at)
              if isinstance(q, (list, tuple)) and len(q) == 2 and all(isinstance(v, (int, float)) for v in q)][:40]
        em = c.get("emits") or c.get("secretes") or c.get("releases") or c.get("dots")
        if em:                           # small dots round each member: what it secretes or sheds
            em = em if isinstance(em, dict) else {"color": em} if isinstance(em, str) else {}
            em = dict({"color": em.get("color"), "label": str(em.get("label") or em.get("name") or ""),
                       "count": max(3, min(60, int(_num(em.get("count") or em.get("n"), 9) or 9)))},
                      **_c7_emits(em))
        extra = dict(_sc_member(c, notes, where), **_c8_member(c))
        contents.append({"glyph": _glyph(g_raw, notes, where, "round_cell") if g_raw else "round_cell",
                         "emits": em or None, "pose": _pose(c),
                         "count": max(1, min(40, int(_num(c.get("count") or c.get("n"),
                                                          len(names) or len(cols) or len(at) or 1) or 1))),
                         "names": names, "named": mode if mode in ("once", "each", "none") else None,
                         "colors": cols, "callouts": calls, "at": at,
                         "color": c.get("color"), "label": lbl,
                         "size": max(.4, min(4.0, _num(c.get("size"), 1) or 1)),
                         "zone": ZONES[znames.get(zk, _ZONE.get(zk, 0)) if len(zones) == 2 else 0], **extra})
    lining = d.get("lining") or it.get("lining")
    lining = _abstract_item(lining) if lining else None
    if lining:
        side = str(lining.get("side") or "bottom").lower()
        lining = {"glyph": _glyph(lining.get("glyph") or lining.get("icon") or "epithelial_cell", notes, where,
                                  "epithelial_cell"),
                  "count": max(2, min(24, int(_num(lining.get("count") or lining.get("n"), 8) or 8))),
                  "color": lining.get("color"), "label": str(lining.get("label") or ""),
                  "side": side if side in ("bottom", "top") else "bottom"}
    names_ = {c["label"].lower(): k for k, c in enumerate(contents) if c["label"]}
    links = []                                     # arrows between the kinds inside: (1) capture, (2) help ...
    for ln in _list(d.get("links") or it.get("links") or d.get("arrows") or it.get("arrows"))[:12]:
        if not isinstance(ln, dict):
            continue
        ends = []
        for key in ("from", "to"):
            v = ln.get(key)
            k = names_.get(str(v).lower().strip())
            if k is None and isinstance(v, (int, float)) and 1 <= int(v) <= len(contents):
                k = int(v) - 1
            w_ = ln.get("a" if key == "from" else "b")       # (as this function writes it: a place, from 0)
            if v is None and isinstance(w_, int) and not isinstance(w_, bool) and 0 <= w_ < len(contents):
                k = w_
            ends.append(k)
        if None in ends:
            notes.append(f"{where}: a scene link names '{ln.get('from')}' -> '{ln.get('to')}', not both labels of "
                         "its contents; dropped")
            continue
        typ = str(ln.get("type") or "").lower()
        if ln.get("divides") or typ.startswith(("divid", "division", "prolif")):
            links.append({"a": ends[0], "b": ends[1], "label": "", "touching": False, "dashed": False,
                          "head": "arrow", "divides": True})
            continue
        links.append({"a": ends[0], "b": ends[1], "label": str(ln.get("label") or ""),
                      "touching": bool(ln.get("touching") or ln.get("contact") or typ.startswith(("touch", "contact"))),
                      "dashed": bool(ln.get("dashed") or ln.get("hypothesis")),
                      "head": "tbar" if typ.startswith(("inhib", "block", "repress")) or ln.get("head") == "tbar"
                      else "arrow"})
        links[-1].update(_sc_link(ln, links[-1]["touching"]))
    split = str(d.get("split") or it.get("split") or "horizontal").lower()
    icon = d.get("icon") or it.get("icon")         # a room's sign on its top edge: house, train, building, hospital
    name = d.get("name") or d.get("inside_label") or d.get("frame_label") or it.get("frame_label")
    out = {"frame": "glyph" if fglyph else SCENE_FRAMES.get(frame, "tissue"), "contents": contents, "lining": lining,
           "icon": _glyph(icon, notes, where, "house") if icon else None, "links": links,
           "zones": zones if len(zones) == 2 else [],
           "split": "vertical" if split.startswith(("v", "left", "side")) else "horizontal"}
    if isinstance(name, str) and name.strip():     # the frame's own name, written inside it
        out["name"] = name.strip()[:40]
    if fglyph:
        out.update({"frame_glyph": fglyph, "frame_pose": fpose})
    badge = d.get("badge") or it.get("badge")
    if badge:                                      # a small sign on the frame's lower left corner
        out["badge"] = _glyph(badge, notes, where, "chip")
    return out


CORNERS = {"top left": "top left", "upper left": "top left", "tl": "top left", "top right": "top right",
           "upper right": "top right", "tr": "top right", "bottom left": "bottom left", "lower left": "bottom left",
           "bl": "bottom left", "bottom right": "bottom right", "lower right": "bottom right", "br": "bottom right",
           "left": "left", "right": "right", "top": "top", "bottom": "bottom"}


def _corner(v, default=None):
    return CORNERS.get(str(v or "").lower().replace("-", " ").replace("_", " ").strip(), default)


def _xy(v):
    """A place as two fractions of a box, or None."""
    if isinstance(v, (list, tuple)) and len(v) == 2 and all(
            isinstance(q, (int, float)) and not isinstance(q, bool) for q in v):
        return [max(0.0, min(1.0, float(v[0]))), max(0.0, min(1.0, float(v[1])))]
    return None


_SC_SIDES = {"top": "top", "above": "top", "up": "top", "over": "top", "north": "top", "bottom": "bottom",
             "below": "bottom", "under": "bottom", "down": "bottom", "south": "bottom", "left": "left",
             "west": "left", "right": "right", "east": "right", "top left": "top left", "upper left": "top left",
             "top right": "top right", "upper right": "top right", "bottom left": "bottom left",
             "lower left": "bottom left", "bottom right": "bottom right", "lower right": "bottom right"}


def _sc_side(v):
    """A side (or a corner) written any way: top | bottom | left | right | top left ... or None."""
    return _SC_SIDES.get(str(v or "").lower().replace("-", " ").replace("_", " ").strip())


def _sc_receptors(c):
    """Named receptors standing on a cell: "receptors" (on the item, or in its pose) [{name, color, angle (degrees
    clockwise from the right, or a side in words), shape y|rod|coil|pair, size, drug (a mark docked on its tip:
    true or a colour), label (true: its name beside it)}] or ["KIT", ...]. A number is a count and stays in the
    pose."""
    raw = c.get("receptors")
    out = []
    for r in raw[:8] if isinstance(raw, (list, tuple)) else []:
        if isinstance(r, str) and r.strip():         # ("KIT", or the short form "KIT, #3A8FD0, 40, y")
            out.append(r.strip()[:40])
        if not isinstance(r, dict):
            continue
        q = {"name": str(r.get("name") or r.get("id") or "")[:24]}
        for k_ in ("color", "shape", "angle", "size", "drug", "label"):
            v_ = r.get(k_)
            if isinstance(v_, (bool, int, float)) or (isinstance(v_, str) and v_.strip()):
                q[k_] = v_ if not isinstance(v_, str) else v_.strip()[:24]
        q.update(_c7_drug(r))
        out.append(q)
    return out


def _sc_member(c, notes, where):
    """What a scene member may say about its own name and seat: "label_side" (which side of it the name stands
    on), "label_at" [x, y] (the name set at that place in the frame), "bold" / "italic", "on" lining | wall
    (seated on the lining, or drawn across the vessel's wall)."""
    out = {}
    side = c.get("label_side") if c.get("label_side") is not None else c.get("name_side")
    if side is not None:
        if _sc_side(side):
            out["label_side"] = _sc_side(side)
        else:
            notes.append(f"{where}: label_side '{side}' is not top, bottom, left, right or a corner; left out")
    at = c.get("label_at") if c.get("label_at") is not None else c.get("name_at")
    if _xy(at):
        out["label_at"] = _xy(at)
    for k_ in ("bold", "italic"):
        if c.get(k_) or str(c.get("weight") or c.get("font") or c.get("label_style") or "").lower() == k_:
            out[k_] = True
    ls_ = _num(c.get("label_size") if c.get("label_size") is not None else c.get("name_size"))
    if ls_ and abs(ls_ - 1) > .01:
        out["label_size"] = max(.7, min(2.2, float(ls_)))
    ang = _num(c.get("angle") if c.get("angle") is not None else c.get("rotate"))
    if ang:
        out["angle"] = max(-180.0, min(180.0, float(ang)))
    if _sc_receptors(c):
        out["receptors"] = _sc_receptors(c)
    on = str(c.get("on") or c.get("seat") or "").lower().strip()
    if str(side or "").lower().strip() in ("inside", "center", "centre", "on", "within"):
        out["label_side"] = "inside"
        notes[:] = [n_ for n_ in notes if f"label_side '{side}'" not in n_]
    on = {"lining": "lining", "floor": "lining", "layer": "lining", "wall": "wall", "crossing": "wall",
          "across": "wall", "membrane": "wall", "edge": "wall", "border": "wall"}.get(on)
    if on:
        out["on"] = on
    return out


def _sc_item_link(l_):
    """What a thin arrow between two items of a row may carry: "pointers" [{text, type: arrow | bar}] (words over
    the line, each with a small pointer down onto it; the link's label then stands under the line) and "misses"
    (the arrow arcs over the item it names and comes down beyond it: a step that does not take place)."""
    out = {}
    ps = []
    for q in _list(l_.get("pointers") or l_.get("pointer"))[:4]:
        q = {"text": q} if isinstance(q, str) else q if isinstance(q, dict) else {}
        t_ = str(q.get("text") or q.get("label") or "").strip()
        ty = str(q.get("type") or "arrow").lower()
        if t_:
            ps.append({"text": t_[:24], "type": "bar" if ty.startswith(("bar", "inhib", "block", "tbar", "repress"))
                       else "arrow"})
    if ps:
        out["pointers"] = ps
    if l_.get("misses") or str(l_.get("curve") or "").lower() in ("over", "miss", "misses"):
        out["misses"] = True
    return out


def _sc_meter(it):
    """A gauge standing on its drawing: "meter_style": "inset" (a slim white box with the scale), "meter_from"
    (where the level was: a small arrow beside the marker from there), and their colours."""
    out = {}
    if str(it.get("meter_style") or "").lower().strip() in ("inset", "box", "boxed", "on", "inside"):
        out["meter_style"] = "inset"
    mf = it.get("meter_from") if it.get("meter_from") is not None else it.get("from_level")
    words = {"low": .15, "medium": .5, "mid": .5, "high": .85, "none": 0, "max": 1}
    v_ = words.get(str(mf).lower().strip(), _num(mf)) if mf is not None else None
    if v_ is not None:
        out["meter_from"] = max(0.0, min(1.0, v_ / 100 if v_ > 1 else v_))
    for k_ in ("meter_color", "meter_arrow_color"):
        if isinstance(it.get(k_), str) and it[k_].strip():
            out[k_] = it[k_].strip()
    return out


def _sc_item(it, notes, where):
    """What any item may carry besides its own drawing: "over" {glyph, pose, color, size} (a second drawing set
    over the first in the same cell)."""
    out = {}
    if _sc_receptors(it):
        out["receptors"] = _sc_receptors(it)
    out.update(_c7_item(it))
    out.update(_c8_item(it, notes, where))
    ov = it.get("over") if it.get("over") is not None else it.get("above")
    ov = {"glyph": ov} if isinstance(ov, str) else ov if isinstance(ov, dict) else None
    if ov and (ov.get("glyph") or ov.get("icon")):
        out["over"] = {"glyph": _glyph(ov.get("glyph") or ov.get("icon"), notes, f"{where}.over", "protein"),
                       "color": ov.get("color"), "label": str(ov.get("label") or ""),
                       "size": max(.5, min(2.0, _num(ov.get("size"), 1) or 1)), "pose": _pose(ov)}
    return out


def _sc_panel(p):
    """What a panel may carry as a column of a grid or a band: "outcome" (a word under the column, under a block
    arrow), "wash" (a band: one flat colour across the full width, no card)."""
    out = {}
    oc = p.get("outcome") if p.get("outcome") is not None else p.get("result")
    if isinstance(oc, (str, int, float)) and str(oc).strip():
        out["outcome"] = str(oc).strip()[:40]
    out.update(_c7_panel(p))
    if str(p.get("frame") or p.get("border") or "").lower().strip() in ("rule", "top rule", "ruled", "top"):
        out["frame"] = "rule"            # square, no card, under a heavy black rule along its top
    return out


def _sc_page(raw):
    """Page-wide choices of grids and bands: "head_style" bar | plain | arrow (column heads), "row_labels" turned
    | none, "side_arrow" (a word on an arrow down the left of a grid), "band_style" wash | card."""
    out = {}
    hs = {"bar": "bar", "bars": "bar", "grey": "bar", "gray": "bar", "plain": "plain", "words": "plain",
          "bold": "plain", "arrow": "arrow", "arrows": "arrow", "graded": "graded", "gradient": "graded",
          "fade": "graded", "shaded": "graded"}.get(str(raw.get("head_style") or "").lower().strip())
    if hs:
        out["head_style"] = hs
    rl = {"turned": "turned", "rotated": "turned", "vertical": "turned", "sideways": "turned", "none": "none",
          "off": "none", "hidden": "none"}.get(str(raw.get("row_labels") or raw.get("row_label_style")
                                                    or "").lower().strip())
    if rl:
        out["row_labels"] = rl
    if str(raw.get("band_style") or raw.get("bands_style") or "").lower().strip() in ("wash", "flat", "washes",
                                                                                      "full", "stripe"):
        out["band_style"] = "wash"
    sa = raw.get("side_arrow") if raw.get("side_arrow") is not None else raw.get("time_arrow")
    if sa:
        out["side_arrow"] = "time" if sa is True else str(sa)[:24]
    if raw.get("compact") is True or str(raw.get("compact") or raw.get("spacing") or "").lower() in (
            "true", "yes", "compact", "tight", "close"):
        out["compact"] = True            # a close-set page: half the margins, gaps and paddings
    return out


def _c7_drug(r):
    """What is docked on a receptor's tip, with its name: "drug": "AMD3100" (a word that is not a colour),
    {"name", "color"}, or "drug": true with "drug_name"; "drug_side"? above|below|left|right (where the name
    stands). Written back as drug (true or a colour), drug_name and drug_side."""
    d = r.get("drug")
    out = {}
    name = r.get("drug_name") or r.get("drug_label")
    col = None
    if isinstance(d, dict):
        name = name or d.get("name") or d.get("label")
        col = d.get("color") if isinstance(d.get("color"), str) else None
        out["drug"] = col.strip()[:24] if col and col.strip() else True
    elif isinstance(d, str) and d.strip() and not name and d.strip().lower() not in ("true", "yes", "false", "no"):
        t = d.strip()
        if not (t.startswith("#") or t.lower() in S.NAMED or t.lower() in S.ROLES):
            name, out["drug"] = t, True              # a word that is no colour is the drug's name
    if isinstance(name, (str, int, float)) and not isinstance(name, bool) and str(name).strip():
        out["drug_name"] = str(name).strip()[:24]
        out.setdefault("drug", r.get("drug") if isinstance(r.get("drug"), (bool, str)) and r.get("drug") else True)
        side = _sc_side(r.get("drug_side"))
        if side in ("top", "bottom", "left", "right"):
            out["drug_side"] = side
    return out


def _c7_emits(em):
    """Where the name of what a member emits stands ("side": top|bottom|left|right) and its weight ("bold")."""
    out = {}
    side = _sc_side(em.get("side") if em.get("side") is not None else em.get("label_side"))
    if side in ("top", "left", "right", "bottom"):
        out["side"] = side
    if em.get("bold"):
        out["bold"] = True
    to = em.get("to") if em.get("to") is not None else em.get("toward")
    to = [str(t).strip()[:40] for t in (_list(to) if not isinstance(to, str) else [to]) if str(t).strip()][:6]
    if to:                               # short dashed arrows from the cloud toward these members
        out["to"] = to
    sp = _num(em.get("spread"))
    if sp and abs(sp - 1) > .01:         # how far the cloud reaches (1: close round the member)
        out["spread"] = max(.5, min(3.0, float(sp)))
    return out


def _c7_item(it):
    """An item's name in its own colour ("label_color"), and its second line ("sub_color", "sub_bold")."""
    out = {}
    for k_, alias in (("label_color", "name_color"), ("sub_color", "caption_color")):
        v_ = it.get(k_) if it.get(k_) is not None else it.get(alias)
        if isinstance(v_, str) and v_.strip():
            out[k_] = v_.strip()[:24]
    if it.get("sub_bold") or str(it.get("sub_weight") or "").lower() == "bold":
        out["sub_bold"] = True
    return out


def _c7_panel(p):
    """A panel's second line under its title: "subtitle" (a few words, e.g. in capitals) with "subtitle_color";
    "title_color" for the title itself."""
    out = {}
    st_ = p.get("subtitle") if p.get("subtitle") is not None else p.get("tagline")
    if isinstance(st_, dict):
        p = dict(p, subtitle_color=st_.get("color") or p.get("subtitle_color"))
        st_ = st_.get("text") or st_.get("label")
    if isinstance(st_, (str, int, float)) and not isinstance(st_, bool) and str(st_).strip():
        out["subtitle"] = str(st_).strip()[:60]
        if isinstance(p.get("subtitle_color"), str) and p["subtitle_color"].strip():
            out["subtitle_color"] = p["subtitle_color"].strip()[:24]
    return out


def _c8_page(raw, notes):
    """Round-8 page choices of a grid: "wash" right | left (each row's colour graded inside every cell, gathering
    at that side), "head_size" and "row_size" (the column heads' and row names' type, as a factor)."""
    out = {}
    v = raw.get("wash") if raw.get("wash") is not None else raw.get("row_wash", raw.get("grid_wash"))
    if v not in (None, False, ""):
        side = {"right": "right", "to right": "right", "left to right": "right", "graded": "right", "true": "right",
                "left": "left", "to left": "left", "right to left": "left"}.get(str(v).lower().strip())
        if side:
            out["wash"] = side
        else:
            notes.append(f"wash: '{v}' is not right or left, left flat")
    hm = str(raw.get("headline_marks") or raw.get("headline_arrows") or "").lower().strip()
    if hm in ("thin", "plain", "line", "lines", "arrow", "arrows"):
        out["headline_marks"] = "thin"   # plain thin up / down arrows in a headline chain
    for k_, alias in (("head_size", "head_scale"), ("row_size", "row_label_size")):
        v = _num(raw.get(k_) if raw.get(k_) is not None else raw.get(alias))
        if v and abs(v - 1) > .01:
            if not .6 <= v <= 2:
                notes.append(f"{k_}: {v:g} is outside 0.6-2, the nearest taken")
            out[k_] = round(max(.6, min(2.0, float(v))), 2)
    return out


def _c8_part(q, notes, where):
    """A part of a complex with an outline of its own: "shape" (one the element protein_part draws: body, oval,
    saddle, cap, shield, cloud, tricorn, ...) or "glyph" (any element, with its "pose"); "angle" (degrees, turned
    in place) and "dock" (how far it sits into the part before it, 0-0.6 of its size)."""
    out = {}
    known = getattr(G, "_M7_PART_NAMES", {})
    sh = str(q.get("shape") or q.get("outline") or "").lower().strip()
    g = q.get("glyph") or q.get("icon")
    if g and G.find(str(g)):
        out["glyph"] = G.find(str(g)).name
        if _pose(q):
            out["pose"] = _pose(q)
    elif g:
        notes.append(f"{where}: a part's glyph '{g}' is not an element this engine draws; "
                     + ("its shape is drawn" if sh in known else "drawn as a plain body"))
    if sh and sh in known:
        out["shape"] = sh
    elif sh and "glyph" not in out:
        notes.append(f"{where}: a part's shape '{sh}' is not one of {', '.join(sorted(set(known.values())))}; "
                     f"drawn as a plain body")
    if out:
        ang = _num(q.get("angle") if q.get("angle") is not None else q.get("rotate"))
        if ang:
            out["angle"] = round(max(-180.0, min(180.0, float(ang))), 1)
        dk = _num(q.get("dock"))
        if dk is not None and abs(dk - .2) > .005:
            out["dock"] = round(max(0.0, min(.6, float(dk))), 2)
    return out


def _c8_member(c):
    """A scene member (or a headline term's drawing) longer for its height ("length": 2) and as its plain flat
    body ("flat": true: one flat fill, no highlight, none of its small parts)."""
    out = {}
    ln = _num(c.get("length") if c.get("length") is not None else c.get("elongate"))
    if ln and abs(ln - 1) > .01:
        out["length"] = round(max(.4, min(4.0, float(ln))), 2)
    if c.get("flat") is True or str(c.get("flat") or "").lower() in ("true", "yes"):
        out["flat"] = True
    sz = [max(.3, min(3.0, float(v))) for v in _list(c.get("sizes")) if isinstance(v, (int, float))
          and not isinstance(v, bool)][:40]
    if sz and any(abs(v - 1) > .01 for v in sz):     # each individual's own size, against the member's
        out["sizes"] = [round(v, 2) for v in sz]
    va = _num(c.get("vary") if c.get("vary") is not True else .3)
    if va and not sz:
        out["vary"] = round(max(.05, min(.7, float(va))), 2)
    return out


def _c8_term(t, notes):
    """What a term of a headline chain may carry besides its words: "italic": true, and a small drawing under it
    ("glyph", with "color", "length", "flat", "angle", "pose")."""
    if not isinstance(t, dict):
        return {}
    out = {}
    if t.get("italic") or str(t.get("style") or "").lower() == "italic":
        out["italic"] = True
    g = t.get("glyph") or t.get("icon") or t.get("drawing")
    if g:
        out["glyph"] = _glyph(g, notes, "headline", "protein")
        if isinstance(t.get("color"), str) and t["color"].strip():
            out["color"] = t["color"].strip()[:24]
        if _num(t.get("angle")):
            out["angle"] = round(max(-180.0, min(180.0, float(_num(t.get("angle"))))), 1)
        if _pose(t):
            out["pose"] = _pose(t)
        out.update(_c8_member(t))
    return out


def _c8_link(l_):
    """A link's caption in bold ink ("bold": true), as a statement on the arrow."""
    if l_.get("bold") or l_.get("label_bold") or str(l_.get("weight") or "").lower() == "bold":
        return {"bold": True}
    return {}


def _c8_item(it, notes, where):
    """Round-8 item choices: "bleed": true (or "fit": "fill"): in a grid, the drawing fills its cell from edge to
    edge and is clipped by it; with it "crop": {"left": 0.15} (or "right"): that share of the drawing's width is
    left outside the cell at that side. "label_colors" {"a piece of the name": colour}: those pieces of the name
    in their own colours."""
    out = {}
    lc = it.get("label_colors") if it.get("label_colors") is not None else it.get("name_colors")
    if isinstance(lc, dict):
        name = str(it.get("label") or it.get("name") or "")
        keep = {}
        for k_, v_ in list(lc.items())[:8]:
            if isinstance(v_, str) and v_.strip() and str(k_).strip() and str(k_) in name:
                keep[str(k_)] = v_.strip()[:24]
            else:
                notes.append(f"{where}: label_colors '{k_}' is not a piece of the name (or has no colour), left out")
        if keep:
            out["label_colors"] = keep
    if it.get("bleed") is True or str(it.get("bleed") or it.get("fit") or "").lower().strip() in (
            "true", "yes", "fill", "bleed", "cover"):
        out["bleed"] = True
        cr = it.get("crop")
        cr = {"left": cr} if isinstance(cr, (int, float)) and not isinstance(cr, bool) else cr
        if isinstance(cr, dict):
            cut = {k_: round(max(0.0, min(.45, _num(cr.get(k_)) or 0)), 3) for k_ in ("left", "right")}
            cut = {k_: v_ for k_, v_ in cut.items() if v_ > 0}
            if cut:
                out["crop"] = cut
    return out


KEY_SHAPES = {"wedge": "wedge", "spike": "wedge", "trapezoid": "wedge", "bar": "bar", "rod": "bar",
              "rect": "bar", "triangle": "triangle", "bead": "bead", "oval": "bead", "lozenge": "bead",
              "zigzag": "zigzag", "wave": "zigzag", "strand": "zigzag", "hairpin": "hairpin", "loop": "hairpin",
              "line": "line", "dot": "dot", "circle": "dot", "box": "box", "square": "box"}


def _sc_key_shape(e):
    """A key entry drawn as a plain mark, not an element: {"shape": "wedge", label, color}."""
    sh = KEY_SHAPES.get(str(e.get("shape") or e.get("mark") or "").lower().strip())
    out = {"shape": sh} if sh else {}
    if _pose(e):                         # the entry drawn as its element is drawn in the figure (a rod, not beads)
        out["pose"] = _pose(e)
    return out


def _sc_link(ln, touching):
    """What a link inside a scene may carry besides its ends: at a contact, the receptor of each cell that meets
    the other's ("receptors": ["Notch", "Delta"] or [{name, color, shape, size}, ...], in the order from, to)."""
    out = {}
    rc = ln.get("receptors") or ln.get("via")
    if touching and isinstance(rc, (list, tuple)) and len(rc) == 2:
        pair = []
        for q in rc:
            q = {"name": q} if isinstance(q, str) else q if isinstance(q, dict) else None
            if q and (q.get("name") or q.get("label")):
                r_ = {"name": str(q.get("name") or q.get("label"))[:24]}
                r_.update({k_: str(q[k_])[:24] for k_ in ("color", "shape") if q.get(k_)})
                if isinstance(q.get("size"), (int, float)) and not isinstance(q["size"], bool):
                    r_["size"] = max(.6, min(1.5, float(q["size"])))
                pair.append(r_)
            else:
                pair.append(None)
        if any(pair):
            out["receptors"] = pair
    return out


def _diagram(d, ids, pid, notes, where):
    """A free diagram in a panel (any panel of any arrangement; a figure may be one such panel): entities placed
    by "at" (fractions of the panel's box; left out, the layout places them: subjects first, the rest round what
    they are related to), relations between them (curved, dashed, turning, a number or a red cross riding on the
    line, to the panel's edge), tinted regions behind (a disc, a box, a half of the panel), an axis arrow along
    the bottom or the left, a small summary network in one corner ("inset") and the key in a grey box ("key")."""
    ents, alias = [], {}
    raw = [_abstract_item(e) for e in _list(d.get("entities") or d.get("items") or d.get("nodes"))[:40]]
    raw = [_f8_stat_raw(e) for e in raw if e]
    for j, e in enumerate(raw):
        lbl = str(e.get("label") or e.get("name") or (e.get("text") if isinstance(e.get("text"), str) else "") or "")
        g_raw = str(e.get("glyph") or e.get("icon") or "").lower().strip()
        badge = g_raw in ("step", "badge", "number")
        words = g_raw in ("text", "label", "words", "none") or (not g_raw and not e.get("chart") and (
            e.get("words") or e.get("box")))
        eid = ids.take(e.get("id") or lbl or f"{pid}-e{j + 1}", f"{pid}-e{j + 1}")
        for k_ in (e.get("id"), lbl):
            if k_:
                alias.setdefault(str(k_), eid)
                alias.setdefault(str(k_).lower(), eid)
        marks = [dict({"at": "start" if str(m_.get("at") or "").lower() in ("start", "left", "minus") else "end",
                       "text": str(m_.get("text") or m_.get("label") or "")[:3]}, **_f7_mark(m_))
                 for m_ in _list(e.get("marks")) if isinstance(m_, dict)][:2]
        glyph = "step" if badge else "text" if words else _glyph(g_raw or _guess_glyph(lbl), notes, where, "protein")
        bold = bool(e.get("bold")) or str(e.get("weight") or "").lower() in ("bold", "heavy", "strong", "700")
        ent = {"id": eid, "glyph": glyph, "label": lbl, "color": e.get("color"),
               "at": _xy(e.get("at") or e.get("position")),
               "size": max(.3, min(8.0, _num(e.get("size"), 1) or 1)),
               "highlight": bool(e.get("highlight") or e.get("ring")), "pose": _pose(e),
               "angle": max(-180.0, min(180.0, _num(e.get("angle") or e.get("rotate"), 0) or 0)),
               "label_side": _free_side(e.get("label_side") if e.get("label_side") is not None else e.get("side")),
               "marks": marks, "bold": bold}
        for k_, v_ in _free_type(e).items():
            ent[k_] = v_
        ent.update(_f7_entity(e, words))
        ent.update(_f8_entity(e, words))
        if e.get("flip") or e.get("mirror"):
            ent["flip"] = True
        cnt = int(_num(e.get("count"), 1) or 1)
        if cnt > 1 and not (words or badge):
            ent["count"] = min(40, cnt)
            if e.get("cluster") or str(e.get("arrange") or "").lower() in ("cluster", "loose", "cloud"):
                ent["cluster"] = True
            cols = [str(c) for c in _list(e.get("colors")) if isinstance(c, str)][:8]
            if cols:
                ent["colors"] = cols
        nm = e.get("names")
        nm = nm.split() if isinstance(nm, str) else [str(q) for q in nm] if isinstance(nm, list) else []
        if nm and not (words or badge):        # a row of copies, each with its own short name beside it
            ent.update(count=min(40, len(nm)), names=nm[:40])
            ent.pop("cluster", None)
        if isinstance(_num(e.get("per_row")), float) and ent.get("count"):
            ent["per_row"] = max(1, min(40, int(_num(e["per_row"]))))
        ch_ = e.get("chart")
        ch_ = {"type": ch_} if isinstance(ch_, str) else ch_ if isinstance(ch_, dict) else None
        if ch_:                              # a tiny schematic chart as an entity (as a panel's chart item)
            ty_ = str(ch_.get("type") or "line").lower()
            ent["chart"] = {"type": "heat" if ty_.startswith(("heat", "field", "map")) else "bars"
                            if ty_.startswith("bar") else "line", "x": str(ch_.get("x") or ""),
                            "y": str(ch_.get("y") or ""), "title": str(ch_.get("title") or ""),
                            "color": ch_.get("color"), "color2": ch_.get("color2")}
            ent["chart"].update(_f8_chart(ch_))
            ent["chart"].update(_f9_chart(ch_))
            ent["glyph"] = "line_plot"
        bx = e.get("box") if e.get("box") is not None else e.get("boxed")
        if bx and (words or badge):
            ent["box"] = "dashed" if str(bx).lower().startswith(("dash", "dot")) else "line"
            if e.get("box_color"):
                ent["box_color"] = str(e["box_color"])
        wd = _num(e.get("width") if e.get("width") is not None else e.get("max_w"))
        if wd and words:
            ent["width"] = max(.05, min(1.0, wd))
        n_ = _free_step(e.get("step") if e.get("step") is not None else e.get("number"))
        if n_ and not badge:
            ent["step"] = n_
        ents.append(ent)
    known = {e["id"] for e in ents}
    regs = [r_ for r_ in _list(d.get("regions")) if isinstance(r_, (dict, str))] if isinstance(
        d.get("regions"), list) else []
    if d.get("region"):
        regs.insert(0, d["region"])
    regions = [q for q in (_free_region(r_, notes, where) for r_ in regs[:12]) if q]
    for q, r_ in zip(regions, regs):          # a region with an id of its own can be an end of a relation
        if isinstance(r_, dict) and r_.get("id"):
            q["id"] = ids.take(r_["id"], f"{pid}-region")
            alias.setdefault(str(r_["id"]), q["id"])
            known.add(q["id"])
    for q, r_ in zip(regions, regs):          # a region fitted round entities it names
        q.update(_f7_around(r_, alias, {e["id"] for e in ents}))
    rels, rid = [], {}

    def end(v):
        """An end of a relation: an entity, a relation named earlier, an edge of the panel or a point."""
        if _xy(v):
            return _xy(v)
        s = str(v)
        got = alias.get(s, alias.get(s.lower(), s))
        got = rid.get(got, got)
        if got in known or got in rid.values():
            return got
        side = s.lower().replace("edge", "").replace("@", "").strip(" :_-")
        side = {"out": "right", "next": "right", "": "right"}.get(side, side) if "edge" in s.lower() or s.startswith(
            "@") or side in ("left", "right", "top", "bottom") else None
        return "@" + side if side in ("left", "right", "top", "bottom") else None
    for j, r in enumerate(_list(d.get("relations") or d.get("links") or d.get("arrows"))[:40]):
        if not isinstance(r, dict):
            continue
        a, b = end(r.get("from")), end(r.get("to"))
        if a is None or b is None or (isinstance(a, str) and a not in known and not a.startswith("@")):
            notes.append(f"{where}: relation '{r.get('from')}' -> '{r.get('to')}' names no entity of the diagram; "
                         "left out")
            continue
        ty = str(r.get("type") or r.get("style") or "activates").lower().strip()
        block = ty in ("block", "heavy", "wide", "fat") or bool(r.get("block"))
        wedge = ty in ("wedge", "opens", "zoom", "detail", "callout") or bool(r.get("wedge"))
        if ty in ("line", "rule", "plain", "none"):      # a plain line (a rule, a boundary): straight unless bent
            ty, r = "associates", dict(r, bend=r.get("bend", 0))
        ty = REL_ALIASES.get(ty, ty)
        new = ids.take(r.get("id") or f"{pid}-rel{j + 1}", f"{pid}-rel{j + 1}")
        if r.get("id"):
            rid[str(r["id"])] = new
        rid[new] = new
        rel = {"id": new, "from": a, "to": b, "type": ty if ty in RELATIONS else "activates",
               "label": str(r.get("label") or ""), "color": r.get("color"),
               "dashed": bool(r.get("dashed") or r.get("hypothesis")),
               "bend": (max(-2.5, min(2.5, _num(r.get("bend")))) if _num(r.get("bend")) is not None else None)}
        rel.update(_free_line(r, block))
        if wedge:
            rel["wedge"] = True
        rels.append(rel)
    out = {"entities": ents, "relations": rels,
           "aspect": max(.12, min(1.6, _num(d.get("aspect") or d.get("height"), .4) or .4))}
    out.update(_f7_height(d))
    out.update(_f8_rows(d, ents))
    if regions:
        out["regions"] = regions
    ax = d.get("axis") or d.get("axes")
    ax = {"x": ax} if isinstance(ax, str) else ax if isinstance(ax, dict) else None
    if ax:
        axis = {k_: str(ax[k_]) for k_ in ("x", "y") if isinstance(ax.get(k_), str)}
        if ax.get("y") is True:
            axis["y"] = ""
        if axis:
            out["axis"] = axis
    net = d.get("inset") or d.get("summary") or d.get("network")
    if isinstance(net, dict):
        names = [str(n_) for n_ in _list(net.get("nodes") or net.get("names")) if str(n_).strip()][:4]
        low = {n_.lower(): k for k, n_ in enumerate(names)}
        arcs = []
        for a_ in _list(net.get("arrows") or net.get("arcs") or net.get("relations"))[:8]:
            if not isinstance(a_, dict):
                continue
            ends = []
            for key in ("from", "to"):
                v = a_.get(key, a_.get("a" if key == "from" else "b"))
                k = low.get(str(v).lower().strip())
                if k is None and isinstance(v, int) and not isinstance(v, bool) and 0 <= v < len(names) \
                        and key not in a_:
                    k = v                # (as this function writes it: a place, from 0)
                ends.append(k)
            if None in ends:
                continue
            ty = str(a_.get("type") or "").lower()
            arcs.append({"a": ends[0], "b": ends[1], "label": str(a_.get("label") or ""),
                         "head": "tbar" if ty.startswith(("inhib", "block", "repress")) or a_.get("head") == "tbar"
                         else "arrow"})
        if len(names) >= 2 and arcs:
            out["inset"] = {"nodes": names, "arrows": arcs, "corner": _corner(net.get("corner"), "top right")}
            out["inset"].update(_f7_inset(net))
    key = d.get("key") or d.get("legend")
    if isinstance(key, list):
        ks = [{"glyph": _glyph(e.get("glyph") or e.get("icon"), notes, where, "protein"),
               "label": str(e.get("label") or ""), "color": e.get("color"),
               "highlight": bool(e.get("highlight") or e.get("ring")),
               **({"pose": _pose(e)} if _pose(e) else {})} for e in key if isinstance(e, dict)][:10]
        if ks:
            out["key"] = ks
            out["key_corner"] = _corner(d.get("key_corner") or d.get("legend_corner"), "left")
    return out


FREE_SIZES = {"label": "label", "normal": "label", "body": "label", "headline": "headline", "head": "headline",
              "title": "headline", "large": "headline", "big": "headline", "small": "small", "sub": "small",
              "caption": "small"}
FREE_SHAPES = {"disc": "disc", "circle": "disc", "round": "disc", "box": "box", "rect": "box", "rectangle": "box",
               "rounded": "box", "room": "box", "ellipse": "ellipse", "oval": "ellipse", "left": "left",
               "right": "right", "top": "top", "bottom": "bottom", "upper": "top", "lower": "bottom",
               "page": "page", "frame": "page", "figure": "page"}


def _free_side(v):
    """Where a label stands: a side, "none", an offset [dx, dy] in fractions of the panel's box, or None (the
    layout finds a clear side)."""
    if isinstance(v, (list, tuple)) and len(v) == 2 and all(
            isinstance(q, (int, float)) and not isinstance(q, bool) for q in v):
        return [max(-1.0, min(1.0, float(v[0]))), max(-1.0, min(1.0, float(v[1])))]
    s = {"over": "above", "top": "above", "under": "below", "bottom": "below", "hidden": "none", "off": "none",
         "inside": "inside", "on": "inside", "center": "inside", "centre": "inside"}.get(
        str(v or "").lower().strip(), str(v or "").lower().strip())
    return s if s in ("above", "below", "left", "right", "none", "inside") else None


def _free_type(e):
    """How an entity's words are set: label_size (label | headline | small | a factor), italic, label_color."""
    out = {}
    ls = e.get("label_size") if e.get("label_size") is not None else e.get("text_size")
    if isinstance(ls, (int, float)) and not isinstance(ls, bool):
        out["label_size"] = max(.6, min(3.0, float(ls)))
    elif FREE_SIZES.get(str(ls or "").lower().strip()):
        out["label_size"] = FREE_SIZES[str(ls).lower().strip()]
    if e.get("italic") or str(e.get("style") or "").lower() == "italic":
        out["italic"] = True
    if isinstance(e.get("label_color"), str) and e["label_color"].strip():
        out["label_color"] = e["label_color"].strip()
    if str(e.get("align") or "").lower() in ("left", "start", "right", "end"):
        out["align"] = "left" if str(e["align"]).lower() in ("left", "start") else "right"
    return out


def _free_step(n_):
    if n_ is None or n_ is False or n_ == "":
        return None
    return str(int(n_) if isinstance(n_, float) and n_ == int(n_) else n_).strip()[:3] or None


def _free_line(r, block=False):
    """The optional fields of a drawn line (a relation of a diagram, a link between two diagrams): a heavy block
    arrow, its weight, a number riding on it, a red cross or a no-entry sign on it, a path with corners."""
    out = {}
    if block:
        out["block"] = True
    wt = r.get("weight") if r.get("weight") is not None else r.get("width")
    wt = {"heavy": 2.0, "bold": 2.0, "thick": 2.0, "light": .7, "thin": .7}.get(str(wt).lower(), _num(wt))
    if wt and abs(wt - 1) > .01:
        out["weight"] = max(.5, min(4.0, float(wt)))
    n_ = _free_step(r.get("step") if r.get("step") is not None else r.get("number"))
    if n_:
        out["step"] = n_
    mk = str(r.get("mark") or ("blocked" if r.get("blocked") or r.get("stop") else "")).lower().strip()
    mk = {"x": "cross", "cross": "cross", "crossed": "cross", "blocked": "blocked", "block": "blocked",
          "stop": "blocked", "no": "blocked", "?": "question", "question": "question"}.get(mk)
    if mk:
        out["mark"] = mk
    rt = str(r.get("route") or "").lower().strip()
    if rt in ("hv", "vh", "hvh", "vhv"):
        out["route"] = rt
        if str(r.get("corner") or r.get("corners") or "").lower() in ("round", "arc", "curved", "sweep"):
            out["corner"] = "round"
    ls = r.get("label_size")
    if isinstance(ls, (int, float)) and not isinstance(ls, bool):
        out["label_size"] = max(.6, min(3.0, float(ls)))
    elif FREE_SIZES.get(str(ls or "").lower().strip()):
        out["label_size"] = FREE_SIZES[str(ls).lower().strip()]
    side = str(r.get("label_side") or "").lower().strip()
    if side in ("above", "below", "left", "right"):
        out["label_side"] = side
    at = _num(r.get("at")) if not isinstance(r.get("at"), (list, tuple)) else None
    if at is not None and 0 < at < 1:
        out["at"] = at                     # where along the line its number, mark and label ride
    if block and (r.get("fade") or r.get("gradient")):
        out["fade"] = True                 # a block arrow that fades in from its tail
    out.update(_f8_line(r, block))
    return out


def _free_region(reg, notes, where):
    """One region behind a diagram: a disc, an ellipse, a rounded box, or a half of the panel."""
    reg = {"shape": reg} if isinstance(reg, str) else reg
    shape = FREE_SHAPES.get(str(reg.get("shape") or reg.get("side") or "disc").lower().strip(), "disc")
    size = _xy(reg.get("size")) or ([_num(reg.get("w"), .5) or .5, _num(reg.get("h"), .7) or .7]
                                    if reg.get("w") is not None or reg.get("h") is not None else [.5, .7])
    out = {"shape": shape, "at": _xy(reg.get("at")) or [.5, .5], "color": reg.get("color"),
           "r": max(.04, min(.6, _num(reg.get("r") or reg.get("radius"), .44) or .44)),
           "size": [max(.02, min(1.0, float(size[0]))), max(.02, min(1.0, float(size[1])))],
           "label": str(reg.get("label") or "")}
    ln = reg.get("line") if reg.get("line") is not None else reg.get("outline", reg.get("rule"))
    if ln:
        out["line"] = "dashed" if str(ln).lower().startswith(("dash", "dot")) else "line"
        if isinstance(reg.get("line_color"), str):
            out["line_color"] = reg["line_color"]
    if reg.get("fill") is False or str(reg.get("color") or "").lower() in ("none", "white", "transparent"):
        out["fill"] = False
        out["color"] = None
        out.setdefault("line", "line")
    if shape in ("left", "right", "top", "bottom"):
        sp = _num(reg.get("split") if reg.get("split") is not None else reg.get("share"))
        out["split"] = max(.1, min(.9, sp)) if sp else .5
    ic = reg.get("icon") or reg.get("pictogram") or reg.get("sign")
    if ic:
        out["icon"] = _glyph(ic, notes, where, "house")
        out["icon_corner"] = _corner(reg.get("icon_corner") or reg.get("icon_at"), "top")
    bd = reg.get("badge")
    if bd:
        out["badge"] = _glyph(bd, notes, where, "chip")
    ls = FREE_SIZES.get(str(reg.get("label_size") or "").lower().strip())
    if ls:
        out["label_size"] = ls
    return out


def _f7_has_diagram(p):
    """Whether a panel (a strip) holds a free diagram with something in it."""
    d = p.get("diagram") if isinstance(p.get("diagram"), dict) else p.get("detail")
    return isinstance(d, dict) and bool(d.get("entities") or d.get("items") or d.get("nodes"))


def _f7_true(v):
    return v is True or str(v or "").lower().strip() in ("true", "yes", "1", "on")


def _f7_mark(m_):
    """A mark at a filament's end may be set at a size of its own ("size": 1.5, in label sizes)."""
    sz = _num(m_.get("size"))
    return {"size": max(.6, min(3.0, sz))} if sz else {}


def _f7_entity(e, words):
    """More an entity of a diagram may ask for: "outside": true (it, or its label, may leave the panel's box: a
    name set in the gap between two panels), "stat": true (a statistic set large on purpose: display type)."""
    out = {}
    if _f7_true(e.get("outside") if e.get("outside") is not None else e.get("free")):
        out["outside"] = True
        at = e.get("at") or e.get("position")
        if isinstance(at, (list, tuple)) and len(at) == 2 and all(
                isinstance(q, (int, float)) and not isinstance(q, bool) for q in at):
            out["at"] = [max(-.5, min(1.5, float(at[0]))), max(-.5, min(1.5, float(at[1])))]
    ns = _num(e.get("name_size"))
    if ns and e.get("names"):              # the letter beside each copy of a row, in label sizes
        out["name_size"] = max(.6, min(3.0, ns))
    st_ = e.get("stat") if e.get("stat") is not None else e.get("statistic")
    ls = e.get("label_size") if e.get("label_size") is not None else e.get("text_size")
    lbl = str(e.get("label") or e.get("name") or "")
    big = isinstance(ls, (int, float)) and not isinstance(ls, bool) and ls >= 1.5
    if words and st_ is False:
        out["stat"] = False
    elif words and (_f7_true(st_) or (big and len(lbl) <= 12 and any(c.isdigit() for c in lbl))):
        out["stat"] = True
    return out


def _f7_around(reg, alias, known):
    """A region fitted round the entities it names: "around": ["a", "b"], "pad"? (a fraction of the panel's
    smaller side, or [across, down])."""
    ar = reg.get("around") if isinstance(reg, dict) else None
    ar = [ar] if isinstance(ar, str) else ar if isinstance(ar, list) else []
    got = [alias.get(str(a), alias.get(str(a).lower(), str(a))) for a in ar]
    got = [a for a in got if a in known][:20]
    if not got:
        return {}
    pad = reg.get("pad") if reg.get("pad") is not None else reg.get("margin")
    if _xy(pad):                         # [across, down]: fractions of the panel's width and height
        return {"around": got, "pad": [min(.3, q) for q in _xy(pad)]}
    return {"around": got, "pad": max(0.0, min(.3, _num(pad))) if _num(pad) is not None else .03}


def _f7_height(d):
    """A diagram panel's own height in millimetres ("h_mm": 38): exactly that at any type size."""
    h = _num(d.get("h_mm") if d.get("h_mm") is not None else d.get("height_mm"))
    return {"h_mm": max(8.0, min(250.0, h))} if h else {}


def _f7_inset(net):
    """The summary network's type: "font": "serif", "weight": "regular" (bold is the default)."""
    out = {}
    if str(net.get("font") or net.get("family") or "").lower().strip() in ("serif", "roman", "times"):
        out["font"] = "serif"
    if str(net.get("weight") or "").lower().strip() in ("regular", "normal", "plain", "light") or net.get(
            "bold") is False:
        out["weight"] = "regular"
    return out


def _f7_zoom(z):
    """The zoom frame: "on" (the member of the scene it is set on: its label, glyph or "glyph:3"), "size" (the
    frame's side as a share of the scene's smaller side), "names": "above" (the context's names over their drawings)."""
    out = {}
    on = z.get("on") if z.get("on") is not None else z.get("member")
    if isinstance(on, (str, int)) and not isinstance(on, bool) and str(on).strip():
        out["on"] = str(on).strip()[:40]
        sz = _num(z.get("size"))
        out["size"] = max(.05, min(.6, sz)) if sz else .16
    if str(z.get("names") or z.get("labels") or "").lower().strip() in ("above", "top", "over"):
        out["names"] = "above"
    return out


def _f8_stat_raw(e):
    """A statistic block written as an entity: {"stat": "94.4%", "range"?, "caption"?, "heading"?, "note"?,
    "arrow"? false, "arrow_color"?} or with "stats": [{value, range, caption}, ...] (side by side). It is kept as
    words ("glyph": "text", "stat": true) with "block": {heading, note, arrow, stats}."""
    blk = e.get("block") if isinstance(e.get("block"), dict) else {}
    one = e.get("stat")
    vals = e.get("stats") if isinstance(e.get("stats"), list) else blk.get("stats") if isinstance(
        blk.get("stats"), list) else None
    if vals is None and isinstance(one, dict):
        vals = [one]
    elif vals is None and isinstance(one, str) and one.strip() and one.strip().lower() not in ("true", "false"):
        vals = [{"value": one, "range": e.get("range"), "caption": e.get("caption")}]
    stats = []
    for v in vals or []:
        v = {"value": v} if isinstance(v, str) else v
        if isinstance(v, dict) and str(v.get("value") or v.get("label") or "").strip():
            stats.append({"value": str(v.get("value") or v.get("label")).strip()[:16],
                          "range": str(v.get("range") or "").strip()[:40],
                          "caption": str(v.get("caption") or "").strip()[:80]})
    if not stats:
        return e

    def pick(k_, k2=None):
        v = e.get(k_) if e.get(k_) is not None else e.get(k2) if k2 and e.get(k2) is not None else blk.get(k_)
        return str(v or "").strip()
    arrow = e.get("arrow") if e.get("arrow") is not None else blk.get("arrow", True)
    block = {"heading": pick("heading", "title")[:80], "note": pick("note", "text")[:240],
             "arrow": arrow is not False, "stats": stats[:4]}
    ac = e.get("arrow_color") or blk.get("arrow_color")
    if isinstance(ac, str) and ac.strip():
        block["arrow_color"] = ac.strip()[:24]
    out = {k_: v for k_, v in e.items() if k_ not in ("stats", "text", "title")}
    out.update(glyph="text", label=stats[0]["value"], stat=True, block=block)
    return out


def _f8_entity(e, words):
    """Round 8: a statistic block ("block", made by _f8_stat_raw) and "unit": false (a statistic's unit sign at
    the number's own size)."""
    out = {}
    if words and isinstance(e.get("block"), dict) and e["block"].get("stats"):
        out["block"] = e["block"]
    if words and e.get("unit") is False:
        out["unit"] = False
    return out


def _f8_under(outer, inner):
    """Round 8: "lift" on the map under the panels (true: its bar close under them, what it carries above the
    bar over the band's lower edge; a number: that many mm, 0.5-30)."""
    for d in (outer, inner):
        v = d.get("lift") if isinstance(d, dict) else None
        if v is True or str(v).lower() == "true":
            return {"lift": True}
        if _num(v) and not isinstance(v, bool):
            return {"lift": max(.5, min(30.0, _num(v)))}
    return {}


def _f8_chart(ch):
    """Round 8: a chart entity's colour key ("key": true; also colorbar, colour_key)."""
    return {"key": True} if any(ch.get(k_) for k_ in ("key", "colorbar", "colourbar", "color_key", "colour_key")) \
        else {}


def _f9_chart(ch):
    """Round 9: a chart entity's tick values: "ticks": {"x": [10, 30, 50], "y": [...], "key": [0.1, 0, -0.1]}
    (up to eight a list; the key's values also as "key": {"ticks": [...]} or "key": [...])."""
    tk = ch.get("ticks") if isinstance(ch.get("ticks"), dict) else {}
    kv = ch.get("key")
    kv = kv.get("ticks") if isinstance(kv, dict) else kv
    out = {}
    for name, vals in (("x", tk.get("x")), ("y", tk.get("y")), ("key", tk.get("key") or kv)):
        if isinstance(vals, (list, tuple)):
            got = [(f"{v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v).strip())[:8]
                   for v in vals if isinstance(v, (int, float, str)) and not isinstance(v, bool)]
            got = [v.replace("-", "\u2212") if re.fullmatch(r"-\d+(\.\d+)?", v) else v for v in got if v]
            if got:
                out[name] = got[:8]
    return {"ticks": out} if out else {}


def _f8_rows(d, ents):
    """Round 8: "rows": [{"y": 0.86, "of": [entity ids or labels], "align"? left|center|right}] (the entities
    of a row space themselves from the left at that height; no x needed)."""
    known = {e["id"]: e["id"] for e in ents}
    known.update({e["label"]: e["id"] for e in ents if e.get("label") and e["label"] not in known})
    rows = []
    raw = d.get("rows")
    for r in raw if isinstance(raw, list) else []:
        r = {"of": r} if isinstance(r, list) else r
        if not isinstance(r, dict):
            continue
        of = r.get("of") or r.get("entities") or r.get("ids") or []
        got = [known[str(i)] for i in (of if isinstance(of, list) else []) if str(i) in known]
        y = _num(r.get("y") if r.get("y") is not None else r.get("at"))
        if len(got) < 2 or y is None:
            continue
        row = {"y": max(0.0, min(1.0, y)), "of": got}
        al = {"centre": "center", "middle": "center"}.get(str(r.get("align") or "").lower(),
                                                        str(r.get("align") or "").lower())
        if al in ("center", "right"):
            row["align"] = al
        xr = r.get("x")
        if isinstance(xr, list) and len(xr) == 2 and all(_num(q) is not None for q in xr) and _num(xr[0]) < _num(xr[1]):
            row["x"] = [max(0.0, min(1.0, _num(xr[0]))), max(0.0, min(1.0, _num(xr[1])))]
        rows.append(row)
    return {"rows": rows[:12]} if rows else {}


def _f8_headline(raw):
    """Round 8: "headline_align": left|right, and "headline_figure": {"glyph", "after"? (the word it follows;
    left out: before the first word), "color"?, "size"? 0.5-3, "pose"?} (a small drawing set in the line)."""
    out = {}
    al = str(raw.get("headline_align") or "").lower().strip()
    if al in ("left", "right"):
        out["headline_align"] = al
    fg = raw.get("headline_figure") or raw.get("headline_glyph") or raw.get("headline_icon")
    fg = {"glyph": fg} if isinstance(fg, str) else fg
    if isinstance(fg, dict) and G.find(str(fg.get("glyph") or fg.get("icon") or "")):
        fig = {"glyph": G.find(str(fg.get("glyph") or fg.get("icon"))).name}
        if isinstance(fg.get("after"), str) and fg["after"].strip():
            fig["after"] = fg["after"].strip()[:40]
        if isinstance(fg.get("color"), str) and fg["color"].strip():
            fig["color"] = fg["color"].strip()[:24]
        if _num(fg.get("size")) and not isinstance(fg.get("size"), bool):
            fig["size"] = max(.5, min(3.0, _num(fg["size"])))
        if isinstance(fg.get("pose"), dict):
            fig["pose"] = fg["pose"]
        out["headline_figure"] = fig
    return out


def _f8_line(r, block):
    """Round 8: "head" (a relation's arrowhead that many times its usual size: a thin line with a broad head)."""
    hd = _num(r.get("head") if r.get("head") is not None else r.get("head_size"))
    return {"head": max(.5, min(6.0, hd))} if hd and abs(hd - 1) > .01 and not block else {}


def _guess_glyph(label):
    """The element a bare label most likely names (its words, then its last word): 'Germ-free mice' -> mouse."""
    words = re.findall(r"[A-Za-z]+", str(label).lower())
    for w in reversed(words):
        for cand in (w, w.rstrip("s"), w[:-2] if w.endswith("es") else w):
            g = G.find(cand)
            if g:
                return g.name
    return "cell"


def _state(s):
    k = str(s).strip().lower()
    return {"p": "phospho", "phospho": "phospho", "phosphorylated": "phospho", "ub": "ubiquitin",
            "ubiquitin": "ubiquitin", "ubiquitinated": "ubiquitin", "ac": "acetyl", "acetyl": "acetyl",
            "acetylated": "acetyl", "me": "methyl", "methyl": "methyl", "methylated": "methyl",
            "glyco": "glyco", "glycosylated": "glyco", "active": "active", "inactive": "inactive"}.get(k)


def _sites(raw, tid, ids):
    out = []
    for j, s in enumerate(_list(raw)):
        if not isinstance(s, dict):
            continue
        at = next((_num(s.get(k_)) for k_ in ("at", "position", "pos", "start") if _num(s.get(k_)) is not None), None)
        if at is None:
            continue
        k = str(s.get("kind") or s.get("type") or "label").lower()
        k = {"phospho": "ptm", "phosphorylation": "ptm", "modification": "ptm", "sgrna": "guide", "grna": "guide",
             "variant": "mutation", "point mutation": "mutation", "missense": "mutation", "del": "deletion",
             "ins": "insertion", "lox": "loxp", "loxp site": "loxp", "lox2272": "loxp", "frt site": "frt",
             "sgrna site": "guide", "crrna": "guide"}.get(k, k)
        out.append({"id": ids.take(s.get("id") or f"{tid}-{s.get('label', 'site')}", f"{tid}-s{j + 1}"),
                    "at": at, "end": _num(s.get("end")), "label": str(s.get("label") or ""),
                    "kind": k if k in SITE_KINDS else "label", "color": s.get("color"),
                    "strand": "-" if str(s.get("strand") or "+") in ("-", "reverse", "rev") else "+",
                    "key": _bold(s), **_site_extras(s)})
        if out[-1].pop("kind_hint", None):
            out[-1]["kind"] = "insertion"
    return out


def _bold(s):
    """A site whose label is set bold: "key": true, "bold": true or "weight": "bold"."""
    return bool(s.get("key") or s.get("bold")) or str(s.get("weight") or "").lower() in ("bold", "heavy", "strong")


def _site_extras(s):
    """What any site may carry: the side of the bar, the marker, a group name, an inserted cassette."""
    ex = {}
    side = {"above": "above", "top": "above", "over": "above", "up": "above", "below": "below", "bottom": "below",
            "under": "below", "down": "below"}.get(str(s.get("side") or s.get("position") or "").lower())
    if side:
        ex["side"] = side
    mk = str(s.get("marker") or s.get("mark") or s.get("shape") or "").lower()
    mk = {"line": "tick", "bar": "tick", "pin": "lollipop", "dot": "lollipop", "circle": "lollipop",
          "arrowhead": "triangle", "wedge": "triangle", "asterisk": "star", "no": "none", "square": "box",
          "block": "box", "rect": "box", "rectangle": "box", "motif": "box", "bent": "arrow",
          "bent arrow": "arrow", "bent_arrow": "arrow", "promoter": "arrow", "tss": "arrow"}.get(mk, mk)
    if mk in SITE_MARKERS:
        ex["marker"] = mk
    if s.get("group"):
        ex["group"] = str(s["group"])
    bx = s.get("boxed") if s.get("boxed") is not None else s.get("frame", s.get("label_box"))
    if bx is True or str(bx or "").lower() in ("true", "yes", "box", "outline", "outlined"):
        ex["boxed"] = True                       # the name in an outlined box (a boxed call-out)
    z = s.get("size") if s.get("size") is not None else s.get("label_size")
    z = {"small": .8, "large": 1.25, "big": 1.25}.get(str(z).lower(), _num(z)) if z is not None else None
    if z and z > 0 and z != 1:
        ex["size"] = max(.6, min(1.8, float(z)))             # this site's name, relative to the track's site labels
    for k_, lo_, hi_ in (("w", .08, 3.0), ("h", .15, 2.5)):       # a box marker's size, in bar heights
        v = _num(s.get(k_) if s.get(k_) is not None else s.get({"w": "width", "h": "height"}[k_]))
        if v is not None and v > 0 and ex.get("marker") == "box":
            ex[k_] = max(lo_, min(hi_, v))
    cas = []
    for c in _list(s.get("cassette") or s.get("insert")):
        if isinstance(c, str):
            c = {"label": c}
        if isinstance(c, dict) and (c.get("label") or c.get("name")):
            cas.append({"label": str(c.get("label") or c.get("name")), "color": c.get("color")})
    if cas:
        ex["cassette"] = cas
        ex["kind_hint"] = "insertion"
    return ex


REL_LENGTH = {"short": .4, "small": .4, "half": .5, "long": 1.6, "normal": 1, "medium": 1}


def _part_extras(p, part, notes, where):
    """What a construct part may also say: a relative length ("short" for an RNA gene beside protein genes, or
    a number: 1 is the usual length), and for a repeat-spacer array the number of repeats and their name."""
    ln = p.get("length") if p.get("length") is not None else p.get("rel", p.get("relative_length", p.get("size")))
    if isinstance(ln, str) and ln.strip().lower() in REL_LENGTH:
        part["rel"], part["bp"] = REL_LENGTH[ln.strip().lower()], _num(p.get("bp"))
    elif _num(ln) is not None and 0 < _num(ln) <= 8:
        part["rel"], part["bp"] = max(.2, min(8.0, _num(ln))), _num(p.get("bp"))
    elif isinstance(ln, str) and _num(ln) is None:
        notes.append(f"{where}.length: '{ln}' is not short, long or a number, left out")
    if _pose(p):
        part["pose"] = _pose(p)                  # handed to the part's drawing, as for any element
    ov = p.get("over") if p.get("over") is not None else p.get("overlap", p.get("overlaps"))
    if ov is True or (isinstance(ov, str) and ov.strip().lower() in ("true", "yes", "previous", "half")):
        part["over"] = .5                        # drawn over the part before it, covering that share of it
    elif _num(ov) and 0 < _num(ov) <= 1:
        part["over"] = max(.1, float(_num(ov)))
    elif ov not in (None, False, "", 0):
        notes.append(f"{where}.over: true or a share from 0.1 to 1 (of the part before it), left out")
    sd = str(p.get("side") or p.get("position") or "").lower()
    if sd in ("below", "under", "bottom", "beneath") and part["type"] == "promoter":
        part["side"] = "below"                   # a bent arrow hung under the line (under the part it drives)
    elif sd in ("below", "under", "bottom", "beneath"):
        notes.append(f"{where}.side: only a promoter stands under the line, left out")
    n = _num(p.get("repeats") if p.get("repeats") is not None else p.get("repeat_count"))
    if n is not None and part["type"] == "crispr_array":
        if n >= 1:
            part["repeats"] = int(max(1, min(12, n)))
            if p.get("repeat_label") or p.get("repeat_name"):
                part["repeat_label"] = str(p.get("repeat_label") or p.get("repeat_name"))
            if p.get("spacers") is False or (p.get("spacers") is not None and
                                             str(p.get("spacers")).lower() in ("none", "no", "false")):
                part["spacers"] = False
            cols = p.get("colors") or p.get("repeat_colors")
            if isinstance(cols, list) and cols:
                part["colors"] = [str(c) for c in cols]
            sl = p.get("spacer_labels") if p.get("spacer_labels") is not None else \
                p.get("spacer_label", p.get("spacer_names"))
            if isinstance(sl, str) and sl.strip():           # one name for every spacer, or a name for each
                sl = [sl.strip()] * (part["repeats"] - 1)
            if isinstance(sl, list) and sl and part.get("spacers") is not False:
                part["spacer_labels"] = [str(v)[:16] for v in sl[:part["repeats"] - 1]]
            elif sl:
                notes.append(f"{where}.spacer_labels: needs spacers and a name or a list of names, left out")
        else:
            notes.append(f"{where}.repeats: needs a count of 1 or more, left out")
    elif n is not None:
        notes.append(f"{where}.repeats: only a crispr_array has repeats, left out")


def _part_id(want, parts):
    """The id of the part a name points at (its id, or its label; None when there is none)."""
    if want is None or want == "":
        return None
    w = str(want).strip().lower()
    for p in parts:
        if p["id"].lower() == w:
            return p["id"]
    for p in parts:
        if p["label"].strip().lower() == w or slug(p["label"]).lower() == slug(w).lower():
            return p["id"]
    try:                                     # a number: the n-th part
        n = int(float(w))
        return parts[n - 1]["id"] if 1 <= n <= len(parts) else None
    except ValueError:
        return None


def _part_sites(raw, parts, tid, ids, notes, ti):
    """Sites on a construct or a fusion: each sits on a part ("on": its id or label), not at a position."""
    out = []
    for j, s in enumerate(_list(raw)):
        if not isinstance(s, dict):
            continue
        on = _part_id(s.get("on") or s.get("part") or s.get("at") or s.get("from"), parts)
        if on is None:
            notes.append(f"tracks[{ti}].sites[{j}]: no part '{s.get('on') or s.get('part') or s.get('at')}', left out")
            continue
        k = str(s.get("kind") or s.get("type") or "label").lower()
        k = {"variant": "mutation", "point mutation": "mutation", "missense": "mutation", "del": "deletion",
             "ins": "insertion", "phospho": "ptm"}.get(k, k)
        fr = _num(s.get("frac") if s.get("frac") is not None else s.get("fraction"))
        ex = _site_extras(s)
        if ex.pop("kind_hint", None):
            k = "insertion"
        out.append({"id": ids.take(s.get("id") or f"{tid}-{s.get('label', 'site')}", f"{tid}-s{j + 1}"),
                    "on": on, "to": _part_id(s.get("to"), parts),
                    "frac": None if fr is None else max(0.0, min(1.0, fr)),
                    "label": str(s.get("label") or ""), "color": s.get("color"),
                    "kind": k if k in ("mutation", "ptm", "binding", "cleavage", "snp", "insertion") else "label",
                    "strand": "+", "key": _bold(s), **ex})
    return out


def _part_regions(raw, parts, tid, ids, notes, ti):
    """Brackets over a run of parts: [{from, to, label, side?}] (from/to: part ids or labels)."""
    out = []
    for j, r in enumerate(_list(raw)):
        if not isinstance(r, dict):
            continue
        a = _part_id(r.get("from") or r.get("start") or r.get("on") or r.get("part"), parts)
        b = _part_id(r.get("to") or r.get("end"), parts) or a
        if a is None:
            notes.append(f"tracks[{ti}].regions[{j}]: no part '{r.get('from') or r.get('start')}', left out")
            continue
        out.append({"id": ids.take(r.get("id") or f"{tid}-{r.get('label', 'region')}", f"{tid}-r{j + 1}"),
                    "from": a, "to": b, "label": str(r.get("label") or r.get("name") or ""), **_region_side(r)})
    return out


def _region_side(r):
    """What a bracket may say beside its span: its side, a dotted or dashed line, legs that run to the bar."""
    side = {"above": "above", "top": "above", "over": "above", "below": "below", "bottom": "below",
            "under": "below"}.get(str(r.get("side") or r.get("position") or "").lower())
    ex = {"side": side} if side else {}
    ln = {"dotted": "dotted", "dots": "dotted", "dot": "dotted", "dashed": "dashed", "dash": "dashed"}.get(
        str(r.get("line") or r.get("stroke") or r.get("style") or "").lower())
    if ln:
        ex["line"] = ln
    if r.get("drop") is True or str(r.get("drop") or r.get("legs") or "").lower() in ("true", "yes", "bar", "long"):
        ex["drop"] = True
    sz = r.get("size") if r.get("size") is not None else r.get("label_size")
    sz = {"large": 1.3, "big": 1.3, "small": .85}.get(str(sz).lower(), _num(sz)) if sz is not None else None
    if sz and sz != 1:
        ex["size"] = max(.6, min(1.8, sz))       # the name's size, relative to the other bracket names
    return ex


def _segments(v, notes, where):
    """"butted" | "spaced" from what a spec says (None when it says nothing usable)."""
    if v is None or isinstance(v, (list, dict)):
        return None
    got = SEGMENTS.get(str(v).strip().lower())
    if not got:
        notes.append(f"{where}: '{v}' is not butted or spaced, left out")
    return got


def _ruler(t, tr, side, notes, ti, default=False):
    """A track's ruler: true, a side, a tick step, or {step, unit, side}."""
    ru = t.get("ruler", t.get("axis", default))
    if not ru:
        if default:
            tr["ruler"] = False             # declined where one is drawn by default
        return
    if not isinstance(ru, dict):
        ru = {"side": ru} if isinstance(ru, str) else {"step": ru} if isinstance(ru, (int, float)) and ru is not True \
            else {}
    sd = {"above": "above", "top": "above", "over": "above", "below": "below", "bottom": "below",
          "under": "below"}.get(str(ru.get("side") or ru.get("position") or "").lower(), side)
    step = _num(ru.get("step") or ru.get("tick") or ru.get("every"))
    unit = str(ru.get("unit") or tr.get("unit") or "")
    if step is not None and step <= 0:
        notes.append(f"tracks[{ti}].ruler: step must be positive, chosen automatically")
        step = None
    tr["ruler"] = {"side": sd, "step": step, "unit": unit}


def _regions(raw, tid, ids):
    """Named spans bracketed on a gene or protein: [{start, end, label}]."""
    out = []
    for j, r in enumerate(_list(raw)):
        if not isinstance(r, dict):
            continue
        a, b = _num(r.get("start")), _num(r.get("end"))
        if a is None or b is None or b <= a:
            continue
        out.append({"id": ids.take(r.get("id") or f"{tid}-{r.get('label', 'region')}", f"{tid}-r{j + 1}"),
                    "start": a, "end": b, "label": str(r.get("label") or r.get("name") or ""), **_region_side(r)})
    return out


# ------------------------------------------------------------------ validating
def validate(spec):
    """Problems that remain after normalize: [{path, message, fix}]. [] means it renders as meant."""
    p = []

    def add(path, msg, fix):
        p.append({"path": path, "message": msg, "fix": fix})

    k = spec.get("kind")
    if k not in KINDS:
        add("kind", f"kind must be one of {', '.join(KINDS)}", "set kind")
        return p
    if k == "experiment":
        if not spec.get("timeline") and not spec.get("timelines") and not spec.get("steps") \
                and not spec.get("chambers"):
            add("timeline", "an experiment needs a timeline (events with times) or steps",
                'add "timeline": {"unit": "day", "events": [{"t": 0, "label": "..."}]} or "steps": [...]')
        for g in spec.get("groups", []) + [g for t in spec.get("timelines") or [] for g in t.get("groups", [])]:
            if not g["label"]:
                add(f"groups.{g['id']}", "a group has no label", "give each group a label")
        if spec.get("subjects") and spec["subjects"].get("parts") and \
                not any(p_["label"] for p_ in spec["subjects"]["parts"]):
            add("subjects.parts", "the parts of the subject have no names", 'give each part a "label"')
    elif k == "sequence":
        if not spec.get("tracks"):
            add("tracks", "a sequence figure needs at least one track", 'add "tracks": [{"type": "construct", ...}]')
        for t in spec.get("tracks", []):
            if t["type"] in ("construct", "fusion") and not t.get("parts"):
                add(f"tracks.{t['id']}", "a construct has no parts", 'add "parts": [{"type": "promoter"}, ...]')
            if t["type"] in ("gene", "protein", "genome") and not t.get("length"):
                add(f"tracks.{t['id']}", f"a {t['type']} track needs a length",
                    'add "length" (bp for genes, aa for proteins, nt for genomes)')
            if t["type"] in ("protein", "genome"):
                for d in t.get("domains", []):
                    if d["end"] > t["length"]:
                        add(f"tracks.{t['id']}.{d['id']}", "a domain ends after the protein", "check start/end")
            if t["type"] == "residues" and not t.get("sequence"):
                add(f"tracks.{t['id']}", "a residues track needs a sequence", 'add "sequence"')
    elif k == "model":
        if not spec.get("entities"):
            add("entities", "a model needs entities", 'add "entities": [{"id": "A", "label": "...", "glyph": "protein"}]')
        if len(spec.get("entities", [])) > 24:
            add("entities", "more than 24 entities: a working model reads best with 5-15",
                "split it into panels or drop minor players")
        ids_ = {e["id"] for e in spec.get("entities", [])}
        rel_ids = {r["id"] for r in spec.get("relations", []) if not r.get("to_relation")}
        for r in spec.get("relations", []):
            if r.get("to_relation"):
                if r["from"] not in ids_ or r["to"] not in rel_ids:
                    add(f"relations.{r['id']}", "a relation that ends on another relation names one that does not "
                        "exist", 'fix "to": {"relation": [from id, to id]}')
            elif r["from"] not in ids_ or r["to"] not in ids_ or any(i not in ids_ for i in r.get("from_all", [])):
                add(f"relations.{r['id']}", "a relation names an entity that does not exist", "fix from/to")
        if spec.get("layout") == "closed" and len(spec.get("entities", [])) > 36:
            add("entities", f"{len(spec['entities'])} entities in one closed cell: it cannot stay within a page",
                'write cofactors and ions on their transporter ("exchange", "pumps") instead of as entities, or '
                "split the cell into panels")
        if spec.get("layout") == "states":
            if len(spec.get("states", [])) < 2:
                add("states", "a state series needs two or more states",
                    'add "states": [{"title": "Resting"}, {"title": "Active", "changes": {"R": {"state": ["P"]}}}]')
            size = spec.get("size") or {}
            w_mm = (size.get("w_mm") or (SIZES.get(size.get("preset") or "") or {}).get("w_mm") or 120) / (
                size.get("scale") or 1)
            if w_mm / max(len(spec.get("states", [])), 1) < 28:
                add("states", f"{len(spec['states'])} states on {w_mm:g} mm: each is too narrow to read",
                    "use a wider size or fewer states")
    elif k == "concept":
        if not spec.get("stages"):
            add("stages", "a concept needs stages", 'add "stages": [{"title": "...", "glyph": "cell", "caption": "..."}]')
        if len(spec.get("stages", [])) > 10:
            add("stages", "more than 10 stages: a concept reads best with 3-6", "merge stages or split the figure")
        for s_ in spec.get("stages", []):
            if not s_["title"] and not s_["glyphs"]:
                add(f"stages.{s_['id']}", "a stage has neither a title nor an icon", "give it a title")
    elif k == "abstract":
        ps = spec.get("panels", [])
        if not ps:
            add("panels", "a graphical abstract needs panels",
                'add "panels": [{"title": "...", "items": [{"glyph": "mouse", "label": "..."}]}]')
        if len(ps) > 6:
            add("panels", "more than 6 panels: a graphical abstract reads best with 2-4", "merge panels")
        for p_ in ps:
            if len(p_["items"]) > 5 and not p_.get("model"):
                add(f"panels.{p_['id']}", "more than 5 items in a panel: it will be crowded at abstract size",
                    "keep 2-4 items a panel")
            if not (p_["items"] or p_.get("model") or p_.get("diagram") or p_["title"]):
                add(f"panels.{p_['id']}", "a panel has neither items nor a title", "give it items")
        if spec.get("arrangement") == "zoom" and len(ps) < 2:
            add("zoom", "a zoom needs a context panel and a detail panel", "add a second panel")
    elif k == "argument":
        cl = spec.get("claim") or {}
        if not cl.get("title"):
            add("claim.title", "the claim has no title", 'add "claim": {"title": "X may do Y", ...}: the claim '
                'as one sentence')
        if not cl.get("cases") and not cl.get("figure"):
            add("claim.cases", "the claim has nothing drawn", 'add "cases": [{"title": "Usual", "items": [...]}, '
                '{"title": "Proposed", "items": [...]}] or "figure": a whole model, sequence or concept spec')
        for c in cl.get("cases", []):
            if not [it for it in c["items"] if it]:
                add(f"claim.cases.{c['id']}", "a case has no items", "give it items, one per stage")
        if not spec.get("evidence"):
            add("evidence", "a claim needs evidence panels", 'add "evidence": [{"title": "what was seen", "axis": '
                '"Reads (%)", "bars": [{"label": "...", "n": 75, "value": 51}, {"label": "...", "note": "control", '
                '"value": 5}]}]')
        for e in spec.get("evidence", []):
            if not e["bars"]:
                add(f"evidence.{e['id']}", "an evidence panel has no bars", 'add "bars": [{"label", "value"}]')
            if not e["title"]:
                add(f"evidence.{e['id']}", "an evidence panel has no title", "say what was seen, as a sentence")
    return p


# ------------------------------------------------------------------ the guide for models
def _glyph_list(cats=None):
    by = {}
    for g in G.GLYPHS.values():
        if (cats and g.category not in cats) or g.extra.get("tier") == "extra":
            continue                               # clip-art stays drawable but is not offered (tiers.py)
        if g.extra.get("guide") is False:
            continue                               # found by name, alias and the catalogue, not listed here
        by.setdefault(g.category, []).append(g.name)
    return "\n".join(f"  {G.CATEGORIES.get(c, c)}: {', '.join(v)}" for c, v in by.items())


EXAMPLES = {
    "experiment": {
        "kind": "experiment", "title": "Drug X in a syngeneic tumour model",
        "subjects": {"glyph": "mouse", "label": "C57BL/6J, female, 8 weeks", "n": "n = 10 per group"},
        "groups": [{"id": "veh", "label": "Vehicle"}, {"id": "drug", "label": "Drug X, 10 mg/kg"}],
        "timeline": {"unit": "day", "events": [
            {"t": 0, "label": "MC38 cells s.c.", "glyph": "syringe"},
            {"t": 7, "t_end": 21, "label": "Treatment i.p., daily"},
            {"t": 21, "label": "Harvest", "glyph": "scissors"}]},
        "readouts": [{"label": "Tumour volume", "glyph": "line_plot"}, {"label": "Flow cytometry", "glyph": "flow_cytometer"},
                     {"label": "scRNA-seq", "glyph": "umap"}]},
    "sequence": {
        "kind": "sequence", "title": "Reporter construct and protein",
        "tracks": [
            {"type": "construct", "label": "AAV-CAG-EGFP", "parts": [
                {"type": "itr"}, {"type": "promoter", "label": "CAG"}, {"type": "cds", "label": "EGFP", "color": "green"},
                {"type": "utr", "label": "WPRE"}, {"type": "polyA", "label": "bGH pA"}, {"type": "itr"}]},
            {"type": "protein", "label": "p53", "length": 393, "domains": [
                {"start": 1, "end": 61, "label": "TAD"}, {"start": 94, "end": 292, "label": "DNA-binding"},
                {"start": 325, "end": 356, "label": "Tet"}],
             "sites": [{"at": 175, "label": "R175H", "kind": "mutation"}, {"at": 15, "label": "pS15", "kind": "ptm"}]}]},
    "model": {
        "kind": "model", "title": "IL-6 signalling", "layout": "cell",
        "compartments": [{"type": "extracellular"}, {"type": "membrane"}, {"type": "cytoplasm"}, {"type": "nucleus"}],
        "entities": [
            {"id": "IL6", "label": "IL-6", "glyph": "cytokine", "in": "extracellular"},
            {"id": "R", "label": "gp130", "glyph": "cytokine_receptor", "in": "membrane"},
            {"id": "JAK", "label": "JAK1", "glyph": "kinase", "in": "cytoplasm"},
            {"id": "STAT", "label": "STAT3", "glyph": "tf", "in": "cytoplasm", "state": ["P"]},
            {"id": "SOCS", "label": "Socs3", "glyph": "dna", "in": "nucleus"}],
        "relations": [
            {"from": "IL6", "to": "R", "type": "binds"}, {"from": "R", "to": "JAK", "type": "activates"},
            {"from": "JAK", "to": "STAT", "type": "phosphorylates"}, {"from": "STAT", "to": "SOCS", "type": "translocates"},
            {"from": "SOCS", "to": "JAK", "type": "inhibits", "hypothesis": True}]},
    "concept": {
        "kind": "concept", "title": "A secreted factor reprograms host cells",
        "stages": [
            {"id": "src", "title": "Symbiont", "glyph": "bacterium", "caption": "Releases a nuclease-like protein"},
            {"id": "fac", "title": "Secreted factor", "glyph": "protein", "caption": "Enters host germline cells"},
            {"id": "dna", "title": "Germline DNA", "glyph": "dna", "caption": "Targeted change at one locus",
             "hypothesis": True},
            {"id": "out", "title": "Host phenotype", "glyph": "fly", "caption": "Altered sex ratio"}],
        "links": [{"from": "src", "to": "fac", "label": "secretes"},
                  {"from": "fac", "to": "dna", "label": "cuts?", "hypothesis": True},
                  {"from": "dna", "to": "out"}],
        "phases": [{"title": "Shown", "stages": ["src", "fac"]}, {"title": "Proposed", "stages": ["dna", "out"]}],
        "conclusion": "One secreted protein could explain the sex-ratio shift"},
    "argument": {
        "kind": "argument",
        "claim": {"title": "A gut commensal may set the phase of the intestinal clock",
                  "stages": ["Lumen", "Epithelium", "Clock"],
                  "cases": [
                      {"title": "Germ-free mice", "icon": "mouse", "role": "reference", "items": [
                          None,
                          {"glyph": "epithelium", "label": "No signal"},
                          {"glyph": "clock", "label": "Damped rhythm"}]},
                      {"title": "Colonized mice", "icon": "mouse", "role": "subject", "items": [
                          {"glyph": "bacterium", "label": "Commensal"},
                          {"glyph": "small_molecule", "label": "Metabolite M", "proposed": True, "via": "may secrete"},
                          {"glyph": "clock", "label": "Robust rhythm", "via": "may entrain", "proposed": True}]}]},
        "evidence": [
            {"title": "Colonized mice keep a stronger rhythm", "axis": "Per2 amplitude (fold)", "bars": [
                {"label": "Colonized", "n": 12, "value": 3.4},
                {"label": "Germ-free", "n": 12, "note": "control", "value": 1.2}]},
            {"title": "The rhythm returns with the commensal", "axis": "Rhythmic genes (%)", "bars": [
                {"label": "Recolonized", "n": 8, "value": 61},
                {"label": "Heat-killed", "n": 8, "note": "control", "value": 14},
                {"label": "By chance", "value": 5, "expected": True}]}]},
    "abstract": {
        "kind": "abstract", "headline": "A gut microbe tunes host circadian feeding",
        "arrangement": "compare",
        "panels": [
            {"id": "spf", "title": "Colonized", "items": [
                {"glyph": "bacterium", "label": "Commensal", "sub": "secretes metabolite M"},
                {"glyph": "intestine", "label": "Gut epithelium", "mark": "up"},
                {"glyph": "clock", "label": "Robust rhythm"}]},
            {"id": "gf", "title": "Germ-free", "items": [
                {"glyph": "intestine", "label": "Gut epithelium", "mark": "down"},
                {"glyph": "clock", "label": "Damped rhythm", "mark": "x"}]}],
        "compare": [{"label": "Clock gene amplitude", "values": ["up", "down"]},
                    {"label": "Feeding at night", "values": ["+++", "+"]}],
        "takeaway": "Metabolite M sets the phase of the gut clock"},
}


def _theme_keys():
    from . import themes
    return list(themes.THEMES)


def guide(kind=None):
    """The spec for a model's system prompt. With a kind, only that kind's part and example."""
    kinds = [kind] if kind in KINDS else list(KINDS)
    parts = ["""You write scientific schematics as ONE JSON object (no prose, no code fences). Say WHAT is in the
figure; never give coordinates: the layout engine places everything. Use only the element names listed. Keep
labels short (1-4 words); gene names italic is handled by the renderer. Mark anything proposed but not shown
by data as "hypothesis": true (drawn dashed with a question mark).

Common fields: "kind", "title", "style" (one of: """ + ", ".join(S.STYLES) + """), "theme"? (colours only: """
                 + ", ".join(_theme_keys()) + """), "size": {"preset": one of """
                 + ", ".join(SIZES) + """, "scale"? 1.2-1.6 (type and elements that much larger on the same page: for a
figure with few elements, which the journals draw large)}; "letter"? "a" (the panel letter, bold at the top left).
A model entity or an abstract item takes "size"? 1.5-2.5 (the figure's subject, drawn that much larger). An
element (a model entity, an abstract item, a concept stage) takes "pose"? {...}: how it is drawn this time.
Poses (all keys optional). Embryos (eight_cell, morula, early_blastocyst, late_blastocyst): {"inner", "epi", "pre":
colours, "irregular": true}; te_duplex: {"site": "TTGAT"}; te_fork, te_excised: {"lower_copy": true, "cuts": true,
"site"}; gpcr: {"view": "bundle" (a tilted helix bundle), "loop": "wide"|"close"|"left", "loop_color", "ghosts":
true, "probes": true|[c1, c2], "ligand": colour|{"color", "label", "side"}}; coronavirus: {"detail": true (S, M, E, N
as distinct shapes; call-outs "S", "M", "E", "N", "membrane", "RNA"), "colors": {"S": colour}, "empty": true (no
genome), "shaded": true}; mouse, rat: {"organ": "lung"|"liver"|"gut"|"brain", "organ_color", "cutaway": true (the
organ fills the open trunk), "arrows": true}; macrophage_ruffled: {"blebbing": "right"|"left"|"all"};
epithelium_section: {"senescent": 1, "infected": true, "signals": 12}; b_cell, t_cell, disc: {"receptors": 6};
plant: {"stage": "juvenile"|"rosette"|"flowering"|"bushy"}; protein_lobed: {"lobes": 2|3, "colors": [..], "cleft":
true, "cut": true}; fdc: {"arms": 6, "antigen": false}; flask, shake_flask: {"cap": colour, "medium": colour,
"tilt": true}; plasmid: {"arc": colour, "arrow": false}; tube_round: {"liquid": colour, "level": 0.4, "beads":
true}; column: {"resin": colour}; bone_cut: {"marrow": colour}; micrograph: {"colors": ["green", "red"], "density":
0.8, "label"}; micrograph_pair: {"top", "bottom", "labels": ["mock", "treated"]}; scatter_pair: {"x", "y"}; well:
{"shape": "flat"|"round"|"v", "medium"}; rna_fold: {"stems": 2|3|4, "open": true, "arms": 3}; rna_duplex:
{"style": "hook"}; te_fork, te_excised: {"primers": true}; bone_cut: {"view": "shaft"}; sorter: {"view": "side"};
well_plate: {"tilt": true, "colors": [..]}; dna: {"upright": true} or {"style": "ribbon", "turns": 3.5}; reads:
{"helix": true}; gel: {"ladder": true, "bands": [0.3, 0.5]}; column: {"tall": true, "tip": colour}; infusion_bag,
syringe: {"style": "flat"}; micrograph, micrograph_pair: {"style": "confluent", "labels_side": "left"}; rnap:
{"style": "oval", "label", "ub": 3, "broken": true}; pool_box: {"count": 8}; actin: {"style": "rod"}; nucleus:
{"plain": true}; aster: {"curved": true}; blastocyst, late_blastocyst: {"layer": "thin", "zona": "shaded"};
egg_cylinder, gastrula, headfold_embryo: {"palette": "soft"}; scfv: {"pair": true, "fill": false}; gpcr: {"heads":
"pale", "binder": {"color", "label"}}; b_cell, t_cell, round_cell, disc: {"receptors": [{"name", "color", "angle"
(clockwise from the right), "shape": "y"|"rod"|"coil"|"pair"}], "receptor_labels": true} (a call-out can name
one); fdc: {"uneven": true}; mouse, rat: {"view": "top"|"supine"|"rear", "facing": "left", "back": "dark"};
"colors": {part: colour} recolours parts (fur, nucleus); neuron: {"myelin": true}; mouse_head_fixed: {"under":
"wheel", "objective": true}; stereotaxic_frame: {"tool": "fiber"}; mouse_injection: {"route": "sc"|"iv"};
protein_lobed: {"shape":
"crescent"|"bean"|"wedge"|"blob"|"trefoil", "glow": colour}; epithelium_section: {"invaders": 3}; vignette (people
in a place, an editorial picture): {"scene": "park"|"home"|"play"|"street", "color", "ground", "accent"}; adult,
child: {"pose": "stand"|"wave"|"walk"|"reach"|"sit"}; family: {"count": 4}; virus_mix: {"count": 5}; hand:
{"sleeve": colour}; pictogram: {"sign": "home"|"train"|"work"|"bluetooth"|"clinic"|"phone"|"school"};
mitochondrion: {"cristae": true}, {"damaged": true}; mouse, rat: {"style": "flat", "organ": "lung", "cutaway":
true}; virus_mix: {"faces": true}; dropper: {"color"}; proteasome: {"caps": true, "bound": true, "debris": true};
shake_flask, tube_round: {"shading": "soft"}; coronavirus: {"shaded": true, "detail": true, "open": true};
micrograph(_pair): {"style": "speckled"}; epithelium_section: {"style": "columnar"}; neural_net: {"trained":
true, "layers": [3, 3, 1]}; scatter_pair: {"points": 7}; blastocysts: {"zona": "faint", "layer": "patchy",
"tall": 1.1}; fdc: {"dots": "plain"}; vignette: {"detail": "rich"}; gpcr: {"ensemble": 6, "lid": true,
"lipids": 2}; protein_part: {"shape": "body"|"oval"|"saddle"|"cap"|"shield"|"cloud"|"tricorn"}; actin_network:
{"fill": true, "filaments": 8}; aster: {"arms": 5}; apoptotic_cell: {"style": "plain"}; bacterium: {"style": "flat",
"length": 4.5}; mouse, rat: {"posture": "hunched"}; flagellum: {"body": "white"}; person_flat: {"arms": "out"};
drug_bundle: {"pills": "short"}; coronavirus: {"cargo": "hairpin"}; virion_part: {"part": "S"|"M"|"E"|"N"|"gRNA"|
"hairpin"} (a key mark); dose_mark: {"n": 25, "dir": "down"}; epithelium_section: {"bleed": 0.13, "graded": true};
scatter_pair: {"frame": "heavy"}; part_cup, part_wedge, part_lobe (docking parts): {"side": "left"};
protein_part: {"shaded": true}; gpcr: {"helix_width": 1.35, "ensemble_style": "ovals"}.
structure: {"pdb": "4HHB", "by": "chain"}; mouse_3d: {"pose": "walk"|"rear"|"groom"|"curl",
"scene": "open_field"|"cage"|"plus_maze"|"rotarod"|"water_maze"|"head_fixed", "implant": "fiber"}."""]
    if "experiment" in kinds:
        parts.append("""
kind "experiment": "subjects" {glyph, label, n}; "groups" [{id, label, detail?}]; either "timeline"
{"unit": "day"|"week"|"hour"|"min", "events": [{t, t_end? (a period), label, glyph?, groups? [group ids: the
event is drawn in those groups' rows, e.g. a dose with its amount as the label], marker? up|down|dot|diamond,
color?, side? above|below}], "ticks"? [times shown with no event: 7, 14 or {t, label: "Screening"} to name a
tick], "boxes"? true (events as small tinted boxes alternately above and below the axis, each with a leader to
its tick; "side" places one), "lanes"? true (each group's row as a long outlined lane on the
axis holding its marks, the group's detail written at its start), "phases"? [{t, t_end, label}] (a band of
chevrons over the axis: the phases of a protocol)} or
"steps" [{id?, label, glyph ("none": words alone), detail?, arrow? (a caption on the arrow into it)}] (a
workflow, left to right; up to 7 steps stay in one row; a longer chain wraps). "show_title": true writes the
title as a heading at the top left, after the panel letter. Steps can converge and branch: "sources" [{label,
detail?, glyph?}] are inputs whose arrows meet on the first step (sources with the same "gather": "a" share
ONE arrow); a step's "branches": [[steps], [steps]] are
arms that each go on with their own steps (the next step joins them again); or give any step "from": [ids] (or
[{id, label}] to caption each arrow). "join": "bracket" on a step gathers its inputs with a bracket and one
arrow ("bus": right angles; left out: arrows that fan in). "brackets"? [{steps: [ids], label, side?
below|above|left|right}] gather steps under one label (two over the same steps are nested; "line": false: the
words alone; "detail": a second line inside the bracket; "span": "arrows": over the arrows into its steps and
their words, not the steps). "arrows"? "block"|"line" and "numbering"? "circle"|"badge"|"tint"|"plain"|"none"
override the style ("tint": white on a tinted disc; "number_color": "#7C83C8" tints it); block arrows take "arrow_tone":
"dark" (solid dark grey, slim) and "arrow_label_side": "above" (the time over the arrow, not inside).
"readouts" [{label, glyph}].
More for a workflow: "headings": "bar"|"plain" writes each step's label ABOVE its icon (bar: on a pale grey bar,
as stage headings) and keeps "detail" under it ("caption", the default: both under). "heading_row": "top" sets
the headings in ONE row along the top, level with the first source (bars beside sources do so; "step": each over
its step). A step takes "color" (its icon's colour), "outputs": ["HSC", "B cell"] (names at the icon's outlets;
not steps) and "count": 3 (its drawing as a small cluster). "icons": "line": every icon as black line art.
More for a timeline: an event with t and t_end is a box or bar from its start tick to its end tick; with "boxes"
the boxes of one side sit in one row, a point event's centred on its tick; boxes that would touch wrap their words.
"breaks": [-14] puts an axis break (//) after the tick at that time (gaps drawn much shorter than they are get
one anyway; "breaks": false for none). "axis_label": "Study week" names the axis at its start.
"axis_share": [{"t": 64, "at": 0.6}] sets the tick of that time at that share of the axis (a break may say it for
the time after it: "breaks": [{"after": 7, "start": 0.6}]): a long group name then has its room before the marks.
Without boxes an event comes onto the axis from above; "side": "below" hangs it (icon, then label) under the
times, and a period with "side": "above" is a bar over the axis. An event's icon takes "size"? 0.5-5 and "tall":
1.3 (drawn taller than its element is); a rising series of stages under the times: sizes 2, 2.4, 3 ... with the
timeline's "align": "middle" (centred on one line; neighbours step aside before they shrink). A period with a
"glyph" is a device over its span: the icon ("size" 2-3), its name and a bracket (above; "side": "below").
Several parts in one figure: "steps" (or "sources") AND a "timeline": the workflow is drawn first, its
last step (or its arms) arriving at the start of the axis ("workflow_at": "left"|"above"; left out: by size).
"timelines": [{"title": "Study 1", unit, events, ticks, groups? [...], lanes? ...}, {"title": "Study 2", ...}]
stacks timelines, each with its own title, axis and group rows (top-level "groups" are repeated under each
timeline that names none; an event's "groups" may use group ids or labels). A timeline takes "letter": "b":
its own panel letter (a workflow as a, its timeline as b).
A subject as a chain of parts: "subjects": {"label": "Receptor", "parts": [{"label": "Binder", "color": "teal"},
{"label": "TM", "membrane": true}, {"label": "Signal"}]} draws the parts stacked, named at the right, the
membrane as two dashed lines; "arrow": false: no arrow from the subject into the design.
An apparatus as a plan (a maze, a flow cell): "chambers" [{id, label, w, h (relative sizes),
contains? {glyph, count}, label_side? above|below|inside, shape? "round", color?}] joined left to right by
"channels" [{from, to, label?, length? (0: a doorway), w?}]: tubes that open into the chambers, one outline.
Two channels out of one chamber are parallel arms; a trap in an arm is a small chamber. A channel with only
"to" or only "from" (a list: a fork) is an open end with words and "arrow": "in"|"out"|"none" ("side": "above").
"spans" [{from, to, label}] are dimension arrows under the plan.
A step, source, readout, event or the subjects takes "pose" and "color" (handed to its element); a step or
readout takes "size"? 0.5-4 (an image tile at 1.8-3.5; in a row too long for the page the sizes over 1 give
way first). "(n = 38)" in a detail gets an italic n. A one-row workflow starts at the panel letter's line.
Dose series: an event in "groups" takes "inside": "25" (the dose inside its mark); marks at consecutive times
stand close together; "marks": "tall" on the timeline: upright marks, and a second kind at the same times (up,
then down) stands in the gap after its tick. A timeline takes "grow": true (its icons grow from first to last) and
"axis": {"weight": "bold"}; with "boxes" a hex "color" (or "pink") is used as given.
A step, a source or a small step takes "label_side": "above"|"below" (a source's name under its icon),
"weight": "bold"|"regular", "italic": true; words alone take "shape":
"circle"|"box"|"pill" (an outline). "glyphs": [{glyph, pose?, color?, label?, size?}, ...] sets several
drawings side by side in ONE step. "arrow_labels": "label"|"small" sizes the words on arrows.
A stage: a step with "chain": [{glyph or words, label?, detail?, arrow?}] is a short row of small steps joined
by thin arrows under ONE number, the step's label its heading ("heading_style": "bold italic"); arms in
"branches" may be stages (short rows stacked); a small step's drawing takes "size" (to 4: a scatter at 2) and
"pose". "arrow": false: no arrow into a step; "number": "2a"|false. "emphasis": "two words" sets those words
of a step's label in bold (a heading with "weight": "regular"). "repeat_heads": true on a stage whose
"branches" are stages that begin with words: a compact block (the stage, short arrows, a copy of each arm's
first small step), the arms starting again beside it with no long arrow; {"blank": true} in an arm's chain
leaves that place empty: a long arrow runs through it and the next small step stands under the same one of the
arm above; a heading stands on the small steps
under it, so a tall drawing at the end of a row rises beside it (end a heading's line with "\n" to keep it short).
"compact": true draws a workflow's arms tight.
"show_title" takes "title_weight": "regular"|"bold" and "title_align": "center"|"right".
A subject's part takes "shape": "pair" (two lobes, a looped linker)|"oval", or "glyph" and "pose"
(an element in its place), and "fill": false (outline only, in its colour).
A timeline takes "label_size": "large" (its words one size larger); "pack": true (a dose series edge to edge);
"lane_style": "thin"|"bold"|"rule" (tighter rows; bold: a heavy outline and bold words; a lane's words are set
smaller or on two lines, never cut); "axis": {"style": "chevrons"} (each time's name inside a chevron)
with "phase_style": "rule" (phases as names over a thin ticked rule); beside a workflow "share": 0.7 (its share
of the width). With "boxes" an event's "icon_side": "left"|"right" sets its drawing beside its box ("size": 2);
a box's words break where the lines come out alike, never before a one- or two-letter word ("\n" is kept).
A shallow header: "event_style": "hook" (each event's name in bold at the axis after a small hooked arrow; the
timeline's title on that line) with "times": "above" (the times over the axis, the lanes close under it);
"minor_ticks": [{"t": 4, "t_end": 9.7, "per": 7}] (small ticks through a span; "step": 0.5 instead of per);
"mark_size": 0.8 (dose marks smaller or larger, 0.5-1.6; under 1 their words go under 5 pt in print).
A device over a short period may be wider than its bracket where its neighbours leave room.
A chamber's "contains" takes "size" (2-3: larger) and "at": "left"|"right"|"top"|"bottom", or a list:
[{glyph: "fly", count: 20}, {glyph: "hand", "at": "right"}].""")
    if "sequence" in kinds:
        parts.append("""
kind "sequence": "tracks" [...], each one of
  {"type": "construct", label, parts: [{type: promoter|rbs|cds|terminator|operator|insulator|origin|
     primer_binding|restriction_site|recombination_site|polyA|itr|utr|sgrna_site|engineered_region, label?,
     color?, strand? "+"|"-"}], ends? "ltr"|"itr"|"circular" (a ring, named by "backbone": "pUC19")}
  {"type": "fusion", label, parts: [{label, kind: tag|site|linker|signal|protein|fp|domain}]}  (an expression
     construct as abutting boxes, e.g. His6 | TEV | Cas9 | NLS | mCherry)
  {"type": "gene", label, length (bp), strand, numbered? true, exons: [[start, end, "coding"|"utr"] or
     {start, end, kind, label?, style? "deleted"}], sites, regions, ruler?}
  {"type": "protein", label, length (aa), domains: [{start, end, label, color?, kind? "signal"|"linker",
     style? "hatched" for disordered}], sites, regions, numbers? "above"|"below"|false, termini? true (N, C),
     compact? true (a thin bar without names)}
  {"type": "genome", label, length (nt), domains: [{start, end, label, color?}] (ORFs to scale), ruler?
     {step: 5000, unit: "nt"|"kb", side: "above"|"below"}}
  {"type": "residues", label, sequence, start, highlights: [{start, end, label}]}
  {"type": "drawing", label, glyph: "stem_loop"|"duplex"|"rna_fold" (a strand folding into three stems)|
     "rna_duplex_hairpin" (a hairpin strand paired to a short one)|..., pose?, zoom_of, "size"? 0.67 (the
     drawing smaller or larger)}  (one drawn element under a map)
  More construct parts: {"type": "end", label: "TE"} (the end of a mobile element: a pale square over and
     under the line; aliases te, ir, tir); {"type": "crispr_array", "repeats": 3, "repeat_label"? "DR",
     "colors"? [...], "spacers"? false} (that many named diamonds on a thick line, spacer boxes between); any
     part "length": "short"|"long"|0.5 (relative: a short RNA gene beside protein genes) and "over": true|0.5
     (drawn over the part before it, covering half of it: an arrow starting on an end box). A promoter with
     "side": "below" hangs under the gene it drives ("strand": "-": listed after its gene, pointing left).
  A fusion (or construct) can stand on end: "orientation": "vertical" stacks the parts top to bottom, pale with
     a darker outline, each named at its right (a receptor through a membrane, 25-40 mm wide): "membrane":
     {"at": part label} or {"between": [part, part], "label"?} draws two dashed lines across; part "shape":
     "pair" is two lobes side by side (an scFv), kind "linker" the bare chain; regions are brackets at the left.
  protein/genome also: "number_angle"? 0|45|90 (boundary numbers that would touch are turned to read upward
     instead of dropped; 0 keeps them level), "names"? "below"|"above" (every name outside its segment),
     "height"? "thin"|"tall"|0.6 (the bar; also gene, fusion, construct). A name that does not fit its segment is set
     smaller, then turned to read upward inside a bar tall enough ("height": 1.8), then named outside on a
     short leader. "number_angle": 0 keeps touching numbers level: on one line, moved a little apart or set a
     little smaller, and only then on two lines; none is dropped.
     "numbers": "both": where two domains meet, both numbers as an upright pair (249 250); "numbers_color":
     "ink"; "stagger": true: every second segment a level lower (overlapping fragments). "numbers": "ends":
     only the first and last number; "thousands": "," (1,368). "termini": "stub" joins N and C to the bar by a
     short line; "tail": "AAAAA" (pale letters after the bar); "name_color": "halo" (dark names with a white
     glow on any fill) | "ink" | "white". Not to scale: give every domain "w" (a relative width). A domain may
     take "h" (0.8: its height in bar heights), "dy" (0.15: shifted down, another reading frame) and
     "label_side": "above"|"below" (the name outside, right over the segment; a close run of small segments
     gets one tight line of names, the fewest lifted to a second line on a short stem); "names_outside":
     "above"|"below" for the names that do not fit, or "names_inside": true (kept in their segments: smaller
     still, up to the edges).
  Any track: "outline"? true (a dark keyline round every domain / box; false: none; also on the figure for all
     tracks; "tone": each box edged in a darker tone of its fill), "letter"? "b" (a second panel starts at this
     track: its letter at the top left, as the figure's), "site_size"? 0.85 (site labels smaller or larger),
     "site_labels"? "straight" (each label over its own site, on up to three lines, instead of a fan),
     "gap"? "close"|0.5 (the room over this track, relative to the usual: a drawing close under its locus),
     "name_side"? "right" (the track's name after the right end of its bar, level with it).
  crispr_array also "spacer_labels"? "sp" or ["sp1", "sp2"] (a small name under each spacer). Each repeat takes
     its own name over it; where they would touch, one name over a bracket (spacers likewise).
  sites: [{at, end?, label, kind: mutation|ptm|binding|cleavage|guide|primer|snp|deletion|insertion|loxp|frt,
     side? "above"|"below", marker? tick|lollipop|triangle|star|box|arrow|none, color?, group? "name" (one
     bracket and name for the sites of a group), weight? "bold" (also on the track, for all its sites)}];
     labels fan out on leaders, so close sites stay readable. Marker "box": a small box in the site's colour
     on the bar, its letter over it (motifs; "w", "h" in bar heights, e.g. 0.4, 0.5: it straddles the bar's
     edge; with "at" and "end" it is as wide as that span and stands on the bar: an element lying over a
     junction of two segments); "arrow": a bent arrow (T7). A label may hold "\n"; "boxed": true sets it in
     an outlined box on a leader (a boxed call-out), "size": 0.8 this one label smaller or larger. A deletion
     with at and end is a dashed gap; an insertion with "cassette": ["P2A", "GFP"] opens to those boxes. On a
     construct or fusion a site names its part: {"on": part label, label}.
  regions (brackets): [{start, end, label, side? "above"|"below", line? "dotted"|"dashed", drop? true (legs
     down to the bar, the name set in the line), size? 1.3 (the name larger)}]; on a construct or fusion
     [{"from": part label, "to": part label, label}], e.g. extracellular / TM / intracellular.
  Any track: "row": 1 (tracks with one row sit side by side); "zoom_of": "earlier track" or {"track",
     "start", "end"} or {"track", "from": part, "to": part} (this track enlarges that region: two hairlines
     join them); "segments": "butted" (default: flat squares sharing edges) | "spaced" (rounded boxes).
     A zoomed fusion stands close under its region, beside a neighbouring site name where there is free
     ground (not a line lower); a second row: {"type": "fusion", "under": "that track", parts}
     (set close under it, same left edge). A fusion part takes "w" (0.35: a sliver, in bar heights) and
     "label_side": "above" (its name outside), "bold". A zoomed drawing takes "place": "left"|"right"|"under"
     (to that side of its region, its name beside it, the two lines opening to both). A construct part's
     "length" may be up to 8 (a long gene 5 beside short ones, whose names are set smaller); on a
     crispr_array it spreads the repeats.
  Top level: "same_scale": true draws all proteins (genes) to one scale, not each to full width; "compact":
     true for a map inside a small panel (track names over the tracks, tighter rows); "labels": "above"|"left"
     (track names over the tracks, the default under about 70 mm, or in a column at the left).""")
    if "model" in kinds:
        parts.append("""
kind "model" (a working model): "layout": "cell" (compartments as bands, top to bottom), "flow" (a plain
left-to-right chain), "closed" (one cell as a closed rounded outline that fills the figure) or "states" (the
same scene drawn once per state, side by side); "compartments" [{type: extracellular|membrane|cytoplasm|
mitochondrion|er|golgi|endosome|lysosome|nucleus, label?}] in order outside to inside; "entities" [{id, label
("" for none), glyph, in (a compartment), color?, label_color?, state? ["P","Ub","Ac","Me"], knockout?,
highlight?, count? 1-4, callouts? {"spike": "S"} (labels on leaders to named parts)}]. glyph "box" is a
statement in a rounded box, "text" a bare word (a metabolite, an outcome; "color" colours it); "relations" [{from,
to, type:
""" + "|".join(RELATIONS) + """, label?, hypothesis? (proposed: dashed with a "?"), dashed? (a dashed
line only: an indirect step), color? (a role such as "ligand" or a hex: line, head and
label), step? 1 (a ringed number at the start of the arrow; top-level "numbering": "circle"|"plain"|"none"),
mark? "cross" (a crossed circle on the line: the step blocked, or the one studied)}].
A relation may end on another relation: "to": {"relation": [from id, to id]} (a regulator of that step, drawn to
the middle of its line); "from": ["a", "b"] gathers several sources with a brace into one arrow ("join":
"junction" for plain lines). Membrane proteins (receptor, receptor_dimer, cytokine_receptor, gpcr, channel,
transporter) go "in": "membrane"; a target gene is glyph "gene". "legend": false leaves out the key of relation
types. A membrane protein's side reactions are written on it, not as entities: "exchange": [{"in": "ADP", "out":
"ATP"}] (a small curved arrow on its inner face) and "pumps": {"label": "H^{+}", "direction": "out"|"in"} (a
short arrow through the membrane, the ion outside). Entity "marks": [{"at": "start"|"end"|"top", "text": "+"}]
(a small sign at an end of a filament). What binds a membrane protein from inside is drawn docked under it.
"pose" on a gpcr: {"loop": "wide"|"close"|"left" (its long inner loop swung out, folded close, swung left),
"loop_color", "probes": true (a labelled site on the core and one at the loop's tip), "ghosts": true (the other
poses faint behind), "ligand": true, a colour or {"color", "label"} (in the pocket,
named on a short leader; over a "view": "bundle" the name stands above the helices, left of the lid)}; a state may
change "pose".
"cycles"? [{members: [entity ids in order], label? (the name in the middle, e.g. "Clock"), clockwise? false}]: the
members sit on a ring joined by curved arrows (any layout).
layout "closed": compartments [{type: "cell", label?, envelope? "double" (two lines, a bacterium) | "none" (with
"color": a tinted region with no outline: a condensate, a domain), color?}, {type: "membrane"}, {type: "region",
label, beside: "right"|"left", color?} (a neighbouring cell or tissue, a soft tint)]; a membrane
entity takes "side": left|right|top|bottom (its wall; "bottom right": a corner); entities "in" the region or
"extracellular", or
with "outside": true, lie outside the wall they face ("side" too), beside the wall protein they are linked to; the
rest fill the inside: the first chain of relations you declare runs along the top from its wall inward, so write
relations in reading order. "at": "wall" puts any entity (a box, a complex) on the wall; without "side" it takes the
wall of the membrane entities declared next to it. glyph "flagellum" on the wall: a wavy filament out of the cell.
"wall": "double" (top level): two outlines apart, the wall proteins as lozenges across both. An inside entity takes
"at": [x, y] (0 to 1 across and down the cell): it is put there and the rest packed round it. "weight": 1 (top
level, or on a relation): the arrows' line in pt (light|regular|heavy); in the plain manner a closed cell's are 1.
"arrange": "pinned" (top level; or "at" on every inside entity): nothing is packed, and size.scale changes type and
elements only. "at" is then the centre as a part of the inside of the wall; "aspect": 1.2 is that inside's width over
its height; a wall entity takes "along": 0.2 (0 to 1 along its wall), an outside entity "at" in its strip or region
(the region's "width": 0.2 of the page), a cycle "at" and "radius": 0.1 (of the inside's width; first member on top).
A relation takes "route": "hv"|"vh" (across then down or up, or the reverse, in one round turn; "sweep": true: the
whole turn one curve) or "bend": 0.3 (its middle that part of its length to the right of its way; 0 straight,
negative to the left); "route": "loop" with "bend" leaves and enters on one side (a C); "label_side":
left|right|above|below; ending on a relation, "at": 0.8 (where along it); a "converts" that ends on a relation
merges with it without a head ("head": true keeps it; "head": false takes the head off any relation). A told loop
or bend keeps clear of the names it passes. "proposed_mark": "plain"|"badge"|"none" is the "?" on a "hypothesis"
relation (plain in the nature and science styles). A wall entity takes "shape":
box|disc|lozenge, "face": "inner"|"outer" (it lies against that line of the wall, not across it), "width": 0.2 (of
the inside) and "exchange_style": "stacked"|"row" (its second side reaction beside it | in a row).
layout "flow" takes "container"? {label, glyph: "cell"|"bacterium"}: the chain drawn inside one cell outline; an
entity with "outside": true stays out of it.
layout "cartoon" (an in-cell molecular cartoon: one rounded cell, free groups of drawn shapes in contact, short
plain arrows, no boxes, no key): an entity with "complex": [{glyph, color?, label?, size?, pose?, at? [0.2, -0.6]
(its centre from the first part's, in that part's widths and heights), angle?, behind?}] is a group (2-5 parts
touching, the largest first; glyph "protein_part" gives each its own outline; its "label", or "caption", is the
line under it; "released": true draws the parts,
or the "count" copies, apart), or "with": [ids] docks whole entities together. Relations run group to group
("step", "label", "hypothesis" for a "?"); "at": "wall" stands an entity on the outline (a phage), its relation a
thread hanging inside; "container". Too wide for the page, the groups go on in a second row (a note says so).
A cartoon entity takes "glow": true or a colour (a soft halo: active; also on a complex part), "step": 2 (a ringed
number before its name: a numbered outcome) and, with glyph "gene", "locus": true (a loop of DNA with the gene's box
and its name on it; entities "with" it sit bound on the DNA) or "locus": "long" (a wide plasmid loop; a text entity
it leads to is written in the loop's open corner), "array": true or a name (a second plain box on the loop).
"branch": "up"|"down" sets an entity above or below the row's line (two outcomes of one step fork); "label_side":
"right" writes its name beside it on one line (drawing, number, name), "above" over it (the default of a branch
"up": the arrow from the row meets the drawing). No arrow between groups is shorter than about 10 pt: the long
loop, then the drawings, give way first, and an arrow there is no room for is named in a note. A complex part
takes "stretch": 1.3 (taller at the same width) and "scatter": 3 (that many loose copies round the complex: scraps,
taking no room in the row).
Top-level "shaded": true draws every protein_part with a soft highlight and core shadow in any style (the default
in cell, soft3d and dark). Names beside parts and branches reach into the arrows' room and do not widen the row.
layout "states": write the scene once (compartments, entities, relations), then "states" [{title, changes?
{entity id: {color?, label?, glyph?, in? (moved to that compartment), state?, pose?, knockout?, highlight?}}, remove?
[entity or relation ids], add? [entities only this state has], relations? [only this state's], result? {text,
color?} (a line under the state)}] (2-4 states) and "transitions": "arrow"|"reversible"|"none" or one per gap
[{type, label?}] ("transition_length": 2: twice as long); "compartment_labels": "first" (named once, the
default)|"all"|"none"; "membrane": "short"
(only a short piece of bilayer either side of the membrane proteins; a gpcr pose "heads": "pale" draws soft grey
lipids; "ensemble": 7 a cloud of loose faint strands that may lie over the neighbour state's and takes no room in
the row; "helix_width": 1.35 fatter cylinders; "lid": true the outer loops in front).
An entity's "size" enlarges it as far as the row has room (a note says when it has not); "stretch": 1.6
draws it that much taller at the same width; "shape": "rod" with "angle" is a plain cylinder (docked on a gpcr
seen from the side it lies along the foot, its name at the lower right). Arrows run at
right angles; "routing": "curved" for curves. 5-15 entities read best.""")
    if "concept" in kinds:
        parts.append("""
kind "concept" (a claim, graphical abstract or study overview, left to right): "stages" [{id, title (1-4
words), glyph or glyphs [up to 3], caption (one short sentence), items? [short bullets], hypothesis?}];
"links" [{from, to, label? (1-3 words), hypothesis?}] (left out: a chain in stage order; one stage to several
splits along a spine); "phases"? [{title, stages: [ids]}] (a dashed frame round consecutive stages);
"conclusion"? (the take-home line); "arrangement": "cycle" puts the stages on a ring, read clockwise, with
"center"? (a line of text in the middle; "center_width"? 0.5 of the page for its lines), "label_size"? 1.15
and "arrow_weight"? 1.3 for the arcs (also "label_size" on one link), "ring"? "box"|"round" (box: the first
stage top centre and two columns under it, every arc a bow of a least length, the centre between the rows; what
five or more long drawings get by default); on a ring a stage takes "label_side":
"inside" (its name in clear ground between the drawing's lines, never on one; where a drawing has none at
the name's size, every name stands under) and "label_color": "grey". A stage may also carry
"pictogram" {glyph (default human), count,
parts: [{n, color, label}]} (a block of small figures, n of them in each colour: who was infected, who was
protected) and "stat" {value: "86%", note: "95% CI 81-91"} (the number set large). 3-6 stages read best.""")
    if "abstract" in kinds:
        parts.append("""
kind "abstract" (a graphical abstract: Cell's square first-page working model): "panels" [{id, title (1-4
words), items: [{id, glyph, label (1-3 words), sub?, mark? up|down|x|check|block|?, count? (a row of pictograms,
e.g. 10 people), highlight? (how many of them in colour), step? (a red numbered circle), callouts? {"spike":
"S protein", "rna": "Genome"} (leader lines to named parts; or [{"at": [x, y], label}])}; {"box": "words"} is
a keyline box of words, {"glyph": "text", label} plain words, {"assembly": ["ZnF", "vWA", "UIM"], label} a
complex as its named parts docked together (or [{label, color, shape? body|oval|saddle|cap|shield|cloud|
tricorn | glyph? + pose? (its own outline, sat into the part before it), angle?, dock? 0-0.6}]); an item's
"label_colors"?
{"Wnt": "blue"} (those pieces of its name in their own colours); a name breaks at spaces and "\\n", never
inside a word], arrows? "chain"|"none",
note?, model? (a whole "model" spec drawn inside the panel), sequence? (a whole "sequence" spec under the
panel's items), diagram? {"aspect"? 0.4 | "h_mm"? 30 (its height), "entities": [{id, glyph ("text": words
alone; "step": a numbered circle), label, at? [x, y] (0-1 in the panel; left out: placed), size? (1; a subject
3-5), color, pose?, flip?, angle?, count? + "cluster": true | colors? |
names? "A B" (a row, a letter each; name_size?), label_side? above|below|left|right|[dx, dy], label_size?
label|headline|small|a factor, weight? "bold", italic?, label_color?, step?, highlight?, outside? true (it or
its label may leave the panel), marks? [{at: start|end, text: "+", size?}]; words also box? true|"dashed",
align? "left"; chart? {type, x, y, key? true (a colour key at its right), ticks? {x: [10, 50, 90], y, key}
(tick values)}; a statistic: {id, stat: "94.4%",
range?, caption?, heading?, note?, color} or stats: [{value, range, caption}] (a heading, a long arrow, the
number large with its unit sign small; "unit": false keeps the sign full size); scenes and statistics with no
"at" are set in the declared order (scene, statistic, scene ...), the scenes out to the page's edge (one given
"at" keeps that place)}],
"rows"? [{y: 0.86, of: [ids], align?, x? [0.05, 1]}] (those entities space themselves at that height),
"relations": [{from, to (an entity, a region's or a relation's id, [x, y], or "@right": the panel's edge), type
(or "block": a heavy arrow, fade?; "wedge": a pale wedge onto `to`; "line"), label, bend?, dashed?,
head? 2.5 (its arrowhead that many times larger),
color?, weight?, step?, mark? "cross"|"blocked", route? "hv"|"vh" ("corner": "round"),
at? (0-1 along it)}], "regions"? [{shape: disc|box|ellipse|left|right|top|bottom|page, at, r | w, h (or
around: [entity ids], pad?), color, line? true|"dashed", label?, icon? glyph, badge?, id?}], "axis"? {"x":
"Time", "y"? "Day 1"}, "inset"? {corner, nodes: ["A", "B"], arrows: [{from, to, label: "I", type?}], font?
"serif"}} (a panel composed freely: a subject, drawings and words round it;
"legend_place": "inside" sets the key in a grey box; a top-level link {from, to, bend?, step?, label?, type?
"block"} joins entities of two panels' diagrams, or an entity and a panel (a grid column's head))}];
an item may instead be a small scene: {"scene": vessel|tissue|dish|circle|cell|room|none, label, size? 1.15
(fills its slot), "contents": [{glyph
(default round_cell; "disc": a flat cell), count, color, label (named once in place;
"named": each|once|none; "label_side"? top|bottom|left|right|inside or a corner, "label_at"? [x, y], bold?,
italic?, label_size?), colors? [one per member], callouts? ["BCR"] or [{label, side}] (a part named on a short
leader; "(1)" stands bare beside it), names? ["A", "B"] (a letter beside each), at? [[x, y], ...] (each
member's place in the frame, 0 to 1; the rest scatter in the ground left free), "on"? lining|wall (seated on
the lining | crossing the vessel's wall),
emits? {color, count, label, side?, spread?, to? [members: short dashed arrows]} (a cloud of dots: what it
secretes), size?, sizes? [1, 0.6] (one each) | vary? 0.3 (mixed sizes), angle?, length? 2 (longer for its
height), flat? true (its plain flat body), pose?,
receptors? [{name, color, angle, shape: y|rod|coil|pair, drug? true|"its
name", label? true}] (also on any cell item)}],
"frame"? {glyph, pose} (any element as the frame, the contents inside its body; with two zones the panel's
halves take the zones' colours, names and results), "name"? (written inside the frame), "icon"? (a room's
sign: house|train|building|hospital), "badge"? glyph (lower left), "links"?
[{from, to (labels of contents), label? "(1)", dashed?, type? "inhibits" | "divides" (small paired arrows
between two members: one mark a pair, 6 members 3 marks), touching? true (drawn in contact, no arrow; the label
beside the contact; "receptors"?
["Notch", "Delta"]: each one's receptor, meeting the other's)}], "lining"?
{glyph, count, color} (cells along the bottom), "zones"? [two names] with "zone" on each content (two
halves; "split": "vertical" with scene "cell" is one cell in two states: zones take {label, color, result};
"zone": "center" sits across the divide)}; another item of that panel with "corner": "bottom right" (a wedge,
a key) is set on that corner of the scene, over the frame's edge. An item may also be {"chart": {type:
line|bars|heat, x, y, title}} (a tiny plot, no data); {"text": "86%", size? 1.5, "arrow"? true} is a
number set large (arrow: a long thin arrow under its caption); any item may take "over"? {glyph, pose} (a
second drawing over the first), bold?, label_color?, size? (it grows into its band; the page stays);
"arrangement": bands (conditions stacked, each a chain left to right) | compare (two conditions side by side) |
flow (panels in order with block arrows, "links": "none" for none; "per_row"? how many to a row) |
zoom (a context on top, its enlarged detail below) | timeline |
hub (one subject, what was measured around it) | grid (a table: the panels are its columns, "rows": [row names],
item i of a column sits in row i; an item may be null (empty), {"text": "+++"} / {"mark": "up"} (a score with
no drawing) or {"meter": low|medium|high|0-1, "scale"? ["Low", "High"]} (a slider; with "glyph" the
two share the cell; "meter_style": "vertical" (upright) | "inset" (a white boxed scale ON the drawing;
"meter_from"? 0-1: an arrow beside the marker; callouts {"nucleus": "Nucleus"}: words set in clear ground
beside the named parts, or [{at, label}] at a place; "bleed"? true: the drawing fills its cell edge to edge,
clipped by it, "size" enlarging it there, "crop"? {"left": 0.15} leaving that share outside)); a row may be
{label, color} for a soft wash behind it ("wash"? "right"|"left": graded in each cell, the colour gathering at
that side and fading to white at the other, each cell an outlined panel); "head_style"? bar | graded | plain |
arrow (bold words, block arrows down into the grid); "head_size"?, "row_size"? (a factor on their type);
"row_labels"? turned | none; "side_arrow"? "time" (down the
left); a column's "outcome"? (a word under a block arrow)); left out, it is chosen from the content.
"band_style"? "wash" (bands: each one flat colour across the page, no card). "panel_style"?
tint|outline|cards|rules|none; "panel_color"? "grey" (every panel that
plain colour, titles in ink); a panel's "subtitle"? + "subtitle_color" (a
line under its title), "frame"? "rule" (square, no card, under a heavy black top rule); "compact"? true (a
close-set page: half the gaps); "strip_style"? ellipse|none; "measure_style"?
"word" (compare: measures as bold coloured words).
"links"? [{from, to, label?, bold? (the label in bold ink), blocked?, hypothesis?, step? (a numbered badge on
the arrow)}] between two items
(thin arrows) or two panels (block arrows);
an item link may carry "pointers"? [{text, type: arrow|bar}] (words over the line pointing onto it; the
label then under it) or "misses"? true (it arcs over the item, past it);
"legend_place"? "right" (the key as a column at the right; an entry may be {shape: wedge|bar|triangle|bead|
zigzag|hairpin|line|dot|box, label, color});
"compare"? [{label (the measure), values: [left, right], colors? [left, right]}]: each value up|down|x|check,
text such as "+++", or a number (numbers are drawn as bars to one scale);
"zoom"? {from: item id, to: panel id, on? "disc:2" (a small frame on that member), size? 0.16,
names? "above"}; "timeline"? {start, end, label}; "legend"? true or [{glyph, label}];
"strip"? {title, items | diagram, arrows} (one more panel across the full width above the others: the mechanism
over the conditions it explains); "under"? {tracks: [...], lift? true | mm} (one map, as in kind sequence,
across the full width under the panels; lift: its bar close under them, a site's name over the band's edge);
"tracks"? [{label, color, from? (panel), to? (panel; left out: runs on), branch? (another track's label: it
splits off there; "rise_to"? a later panel), note?}] with arrangement timeline: long coloured arrows in lanes
under the panels;
"headline"? (a bold line across the top; a list ["Microbe", "up clock output", "down weight"]
draws a causal chain with up / down marks and arrows; a term may be {text, mark?, italic?, glyph? (a small
drawing under it; color?, length?, flat?)}; "headline_marks"? "thin" (plain thin up / down arrows);
"headline_style"? banner | underline (a regular line over a thin rule)); "headline_align"? left|right;
"headline_figure"? {glyph, after? "Subject", color?, size?} (a small drawing in the line); "takeaway"? (the
message, in a band at the bottom).
2-4 panels and 2-4 items a panel read best at abstract size.""")
    if "argument" in kinds:
        parts.append("""
kind "argument" (a claim and its evidence): "claim" {title (one sentence, with "may" when not shown yet),
stages? [the steps the cases share, e.g. "DNA", "mRNA", "Protein"], cases: [{title (e.g. "Typical animals"),
icon? (a glyph: who it is about), role: reference (the known case, first) | subject (the new one) | control |
third, items: [one per stage, null where a case has nothing: {glyph (or "box": the label in a box), label, note?,
proposed? (not seen: dashed and pale), absent? (looked for, not found: a crossed box), unknown? (a "?"), via?
(words on the arrow into it, e.g. "may cut")}], result?, frame? (names a dashed box round the case)}], arrange?
"columns" (cases side by side) | "rows" (cases stacked)}, or "claim" {title, figure: a whole model / sequence /
concept spec}. "evidence" [2 read best: {title (what was seen, stated flat: no "may"), axis (the measure and its
unit), max?, bars: [{label, n?, note? (e.g. "control"), value, role?, expected? (what chance would give:
dashed), range? [lo, hi], text?, glyph?}]}]. Every chart needs a control or an expected bar. Draw the same
shapes in the same order in every case, so the one difference shows.""")
    cats = None
    if kinds == ["sequence"]:
        cats = {"genetic"}
    parts.append("\nElement names (glyph):\n" + _glyph_list(cats))
    parts.append("\nExample" + ("s" if len(kinds) > 1 else "") + ":\n" +
                 "\n".join(json.dumps(EXAMPLES[k], separators=(",", ":")) for k in kinds))
    return "\n".join(parts)
