"""The composer: a message is a question (answered, nothing changes) or a change request (a versioned edit).

    classify(text) -> "question" | "change"
    interpret(text, ctx) -> what a change request does: a figure style, a new chart panel from stored results, a
        flow threshold (a new version without the model), an Analysis step that must run first (when the request
        needs numbers that are not stored, §4.5), or a revision by the agent (anything else)
    setting_proposal(text, lab, ask_model) -> "always use Pfaffl", "from now on use SEM": a proposal to change one lab
        setting (settings.SCHEMA's own words), or KeepRefused; nothing changes until the scientist clicks (keep.py)
    EditEngine: one queue per analysis. Each edit runs in a background thread with a step checklist the app shows
        while it works (§4.3); messages sent meanwhile wait in the queue. Every change makes a version (versions.py)
        and every turn is written to the history.

Charts made here go through figspec.validate: a panel can only name stored result keys, so a request for numbers
that were never computed becomes a proposal ("Add an Analysis step: ..."), which the scientist confirms; the step
runs (a new version of the analysis without the model), and only then is the chart drawn.
"""

import collections
import json
import re
import threading
import time
import uuid
from pathlib import Path

from . import figspec

QUESTION = re.compile(r"^\s*(why|what|which|how|is|are|was|were|does|do|did|can|could|would|should|where|when|who|"
                      r"explain|tell me|any)\b|\?\s*$", re.I)
CHANGE = re.compile(r"^\s*(please\s+)?(make|draw|plot|add|change|set|use|switch|exclude|remove|move|label|recolou?r|"
                    r"show|put|rename|redo|re-?run|split|merge|gate|turn|try|apply|lower|raise|increase|decrease|"
                    r"compute|calculate|report|give|create)\b", re.I)


def classify(text):
    t = (text or "").strip()
    if CHANGE.match(t):
        return "change"
    if QUESTION.search(t):
        return "question"
    return "change" if re.search(r"\b(chart|plot|graph|threshold|cut|palette|colou?rs?|style|error bars?)\b", t, re.I) \
        else "question"


# ------------------------------------------------------------------ what a change request means
PALETTE_WORDS = {"grayscale": "grayscale", "greyscale": "grayscale", "gray": "grayscale", "grey": "grayscale",
                 "black and white": "grayscale", "okabe": "colorblind", "colou?r-?blind": "colorblind",
                 "muted": "muted"}
CHART_WORDS = (("stacked", "stacked"), ("pie|donut|doughnut", "pie"), ("dots?|dot plot|points", "dots"),
               ("box", "box"), ("bar", "bar"))


def _tokens(s):
    return set(re.findall(r"[a-z0-9]+", s.lower().replace("⁺", "+").replace("⁻", "-")))


def _match_series(text, cat):
    """The stored series a request names (best token overlap), or None."""
    t = _tokens(text)
    best, score = None, 0
    for c in cat:
        words = _tokens(c["label"]) | _tokens(c["key"].replace("{sample}", ""))
        if c.get("population"):
            words |= {c["population"].lower()}
        sc = len(t & words) + (0.5 if c.get("reported") else 0)
        if sc > score:
            best, score = c, sc
    return best if score >= 1.5 else None


def _negatives(text):
    """Populations the request names with a minus ("CD4- ", "CD4⁻", "CD4 negative")."""
    t = text.replace("⁻", "-").replace("−", "-")
    return [m.group(1) for m in re.finditer(r"\b([A-Za-z]+\d*[a-z]?)\s*(?:-(?![A-Za-z0-9])|\s+neg(?:ative)?\b)", t)]


def interpret(text, ctx):
    """ctx: {run_dir, catalog, recipe, figure (current spec), shown_panels (letters used)}"""
    t = text.strip()
    low = t.lower()
    cat = ctx["catalog"]
    spec = ctx.get("figure") or {"style": {}, "panels": []}
    # 1. change an existing chat panel's chart type ("make panel c a stacked bar", "make it dots")
    m = re.search(r"\b(?:panel\s+([a-z])|it|that)\b.*?\b(stacked bar|stacked|bar|dots?|box|pie|donut)s?\b", low)
    if m and spec.get("panels"):
        p = next((x for x in spec["panels"] if m.group(1) and x.get("letter") == m.group(1)), None) or spec["panels"][-1]
        chart = next(v for k, v in CHART_WORDS if re.search(k, m.group(2)))
        return {"kind": "panel_chart", "panel": p["id"], "chart": chart, "target": {"stage": "figures", "panel": p.get("letter")},
                "summary": f"Panel {p.get('letter')} is now a {'stacked bar' if chart == 'stacked' else chart} chart, "
                           "from the same stored results.",
                "chips": [{"stage": "figures", "label": f"Figures · panel {p.get('letter')}"}],
                "steps": ["Read stored results", f"Redrawing panel {p.get('letter')} in Figures", "Write the legend",
                          "Run the figure check"]}
    # 2. figure style: palette, error bars, journal style, points
    style = {}
    for k, v in PALETTE_WORDS.items():
        if re.search(rf"\b{k}\b", low):
            style["palette"] = v
    if re.search(r"\bsem\b|standard error", low):
        style["error"] = "sem"
    elif re.search(r"\b95\s*%?\s*ci\b|confidence interval", low):
        style["error"] = "ci95"
    elif re.search(r"\bsd\b|standard deviation", low):
        style["error"] = "sd"
    if "nature" in low:
        style.update(journal="custom", width_mm=89, font_size=7)
    if re.search(r"double column|183 ?mm|full width", low):
        style.update(journal="custom", width_mm=183)
    if re.search(r"(hide|no|without) (the )?(points|dots)", low):
        style["show_points"] = False
    if style and not re.search(r"\b(chart|plot|graph|pie|donut)\b", low):
        words = []
        if "palette" in style:
            words.append({"grayscale": "grayscale", "colorblind": "Okabe–Ito colours", "muted": "muted colours"}[style["palette"]])
        if "error" in style:
            words.append({"sem": "SEM", "sd": "SD", "ci95": "95% CI"}[style["error"]] + " error bars")
        if style.get("width_mm") == 89:
            words.append("Nature style: 89 mm wide, Arial 7 pt")
        elif style.get("width_mm"):
            words.append(f"{style['width_mm']:g} mm wide")
        if style.get("show_points") is False:
            words.append("no individual points")
        return {"kind": "figure_style", "style": style, "target": {"stage": "figures"},
                "summary": "Switched to " + ", ".join(words) + ".",
                "chips": [{"stage": "figures", "label": "Figures · style"}],
                "steps": ["Read the figure style", "Redrawing the panels in Figures", "Write the legends",
                          "Run the figure check"]}
    # 3. a flow threshold ("set the CD4 cut to 3", "CD4 threshold 3.0", "move the T gate to 600")
    gates = [o for o in ((ctx.get("recipe") or {}).get("flow") or {}).get("ops", []) if o.get("op") == "gate"]
    nums = re.findall(r"(?<![A-Za-z0-9.])(-?\d+(?:\.\d+)?)(?![A-Za-z])", t)
    if gates and nums and re.search(r"threshold|cut|gate|>|<", low):
        toks = _tokens(t)
        g = next((o for o in gates if o["name"].lower() in toks), None) or \
            next((o for o in gates for r in o.get("rules", []) if r["channel"].lower() in toks), None)
        if g is not None and len(g.get("rules") or []) == 1:
            val = float(nums[-1])
            r = g["rules"][0]
            k = gates.index(g)
            return {"kind": "threshold", "changes": [{"gate": g["name"], "channel": r["channel"], "threshold": val}],
                    "target": {"stage": "analysis", "step": g["name"]},
                    "summary": f"New version without the model: {g['name']} gated at {r['channel']} {r.get('op', '>')} {val:g}; "
                               "every result, figure and cited number recomputed.",
                    "chips": [{"stage": "analysis", "label": f"Analysis · {g['name']} threshold"},
                              {"stage": "results", "label": "Results · recomputed"}],
                    "steps": [f"Re-run the recorded steps with {r['channel']} {r.get('op', '>')} {val:g}",
                              "Recompute every result", "Write the new version"], "step_index": k}
    # 4. a chart from stored results
    cm = next((v for k, v in CHART_WORDS if re.search(rf"\b(?:{k})", low)), None)
    if re.search(r"\b(chart|plot|graph|pie|donut|figure|panel)\b", low) and cm:
        series = _match_series(t, cat)
        negs = _negatives(t)
        if series is None:
            return {"kind": "revise", "request": t, "summary": "Asked the agent: nothing stored matches, so it is "
                    "computed first.", "chips": [{"stage": "analysis", "label": "Analysis · new version (agent)"}],
                    "target": {"stage": "analysis"}, "steps": ["Start a new version with the agent"]}
        letter = _next_letter(ctx)
        panel = {"id": f"chat_{letter}", "letter": letter, "chart": cm,
                 "title": t[0].upper() + t[1:].rstrip(".") if len(t) < 70 else series["label"],
                 "series": [{"label": series["label"].split(" (")[0] + ("+" if negs else ""), "key": series["key"]}]}
        if negs:
            pop = negs[0]
            par = series.get("parent") or _parent_from_key(series["key"])
            neg_key, calls = _complement(series, pop, par, ctx)
            panel["series"].append({"label": f"{pop}-", "key": neg_key})
            panel["title"] = f"{pop}+ vs {pop}− within {par}"
        try:
            figspec.validate({"panels": [panel]}, ctx["store"], ctx.get("excluded") or ())
        except figspec.NotStored as e:
            if negs and calls:
                return {"kind": "propose_step", "panel": panel, "missing": e.missing,
                        "proposal": {"title": f"Compute {negs[0]}⁻ as % of {par}",
                                     "detail": f"{negs[0]}⁻ is not stored yet: add an Analysis step that defines "
                                               f"{negs[0]}neg = {par} minus {negs[0]} and reports it as % of {par}, "
                                               "for every sample. The step runs on the recorded analysis without the "
                                               "model, then the chart is drawn from the stored results.",
                                     "calls": calls},
                        "target": {"stage": "analysis"},
                        "summary": f"{negs[0]}⁻ is not a stored result, so the chart cannot be drawn yet. Proposed an "
                                   "Analysis step that computes it.",
                        "chips": [{"stage": "analysis", "label": "Analysis · proposed step"}],
                        "steps": ["Read stored results", "Check that every number is stored", "Propose an Analysis step"]}
            return {"kind": "revise", "request": f"Compute what this needs, then report it: {t}",
                    "summary": "The numbers are not stored; asked the agent to compute them first.",
                    "chips": [{"stage": "analysis", "label": "Analysis · new version (agent)"}],
                    "target": {"stage": "analysis"}, "steps": ["Start a new version with the agent"]}
        n = len(figspec.panel_samples(panel, ctx["store"], ctx.get("excluded") or ()))
        out = {"kind": "figure_panel", "panel": panel, "target": {"stage": "figures", "panel": letter},
               "summary": f"Added panel {letter} from the stored results. Colours match the other panels.",
               "chips": [{"stage": "figures", "label": f"+ Figures · panel {letter}", "new": True}],
               "steps": [f"Read stored results · {n * len(panel['series'])} values", f"Drawing panel {letter} in Figures",
                         "Write the legend", "Run the figure check"]}
        out["suggest"] = suggestion(cm, n, letter)
        return out
    return {"kind": "revise", "request": t, "summary": "Started a new version with the agent for this change.",
            "chips": [{"stage": "analysis", "label": "Analysis · new version (agent)"}],
            "target": {"stage": "analysis"}, "steps": ["Start a new version with the agent"]}


# ------------------------------------------------------------------ "always use Pfaffl": a lab default, proposed
# A message that asks for something beyond this analysis ("always", "from now on", "by default", "next time") becomes a
# proposal to change one lab setting (settings.SCHEMA), never a change: nothing happens until the scientist clicks.
# The setting and its value are found from the schema itself (its label, other names, choice values and their words);
# a model, when one is configured, is asked only when that finds nothing, and its answer must name a setting and a
# value the schema accepts, else it is refused.
KEEP_INTENT = re.compile(
    r"\b(always|from now on|by default|as (?:the |a |our |my )?(?:lab(?:'s)? )?default|default to|next time|"
    r"every time|each time|in (?:the )?future|going forward|for (?:all|every) (?:new |future )?"
    r"(?:analys[ie]s|figures?|runs?|experiments?)|(?:make|set) (?:it|this|that|[\w+\-^ ]{1,30}) (?:as )?(?:the )?"
    r"(?:lab(?:'s)? )?default)\b", re.I)
_STOP = {"the", "a", "an", "of", "on", "in", "for", "to", "with", "and", "or", "use", "set", "show", "make", "my",
         "our", "me", "it", "is", "be", "as", "per", "by", "from", "at", "this", "that", "new", "please", "lab",
         "default", "always", "time", "next", "now", "every", "each"}
_NEG = re.compile(r"\b(no|not|don'?t|do not|never|hide|off|without|stop|disable|turn off)\b", re.I)
ASSAY_WORDS = {"flow": "flow|cytometry|facs|gates|gating", "qpcr": "qpcr|pcr|ct|rt-qpcr", "westernblot": "blot|blots|western",
               "ihc": "image|images|imaging|ihc|if|fluorescence|microscopy|histology", "elisa": "elisa",
               "platereader": "plate|plates|plate reader|dose|ic50", "scrna": "scrna|single-cell|single cell|clusters",
               "figures": "figure|figures|plot|plots|graph|graphs|chart|charts", "agent": "agent|model"}
ASSAY_NAMES = {"flow": "flow cytometry", "qpcr": "qPCR", "westernblot": "western blots", "ihc": "images",
               "elisa": "ELISA", "platereader": "the plate reader", "scrna": "single-cell RNA-seq", "figures": "new figures",
               "agent": "the agent"}
ASSAY_WORDS["survival"] = "survival|tumour|tumor|kaplan|hazard|mice|animals"     # survival / tumour growth
ASSAY_NAMES["survival"] = "survival and tumour growth"
TOPIC = {"qpcr.method": "qPCR", "figures.error": "error bars", "figures.palette": "figure colours",
         "figures.show_as": "how figures show data", "figures.journal": "the figure format",
         "flow.transform_cofactor": "the arcsinh cofactor", "wb.background": "blot background subtraction",
         "platereader.ic50_type": "the IC50 definition"}
KEEP_QUESTION = {"figures.show_ns": lambda v, vw: "Show “ns” on brackets in new figures by default?" if v else
            "Stop showing “ns” on brackets in new figures by default?",
            "figures.show_as": lambda v, vw: f"Show data as {vw.lower()} in new figures by default?"}


class KeepRefused(ValueError):
    """A request to keep something that no lab setting (or no valid value of one) matches."""


def keep_intent(text):
    """Does the message ask for something beyond this analysis ("always", "from now on", "by default" ...)?"""
    return bool(KEEP_INTENT.search(text or ""))


def _strip_intent(text):
    """The message without its "always" words (they are not the setting): "make violin the default" keeps "violin"."""
    def rep(m):
        mm = re.match(r"(?:make|set)\s+(.*?)\s+(?:as\s+)?(?:the\s+)?(?:lab(?:'s)?\s+)?default$", m.group(0), re.I)
        return f" {mm.group(1)} " if mm else " "
    return KEEP_INTENT.sub(rep, text or "")


GENERIC_VALUES = {"on", "off", "none", "auto", "all", "both", "linear", "log", "relative", "absolute"}


def _norm(text):
    t = (text or "").lower().replace("“", '"').replace("”", '"').replace("’", "'").replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", t)


def _phrase_spans(text, phrase):
    p = re.escape(phrase.lower()).replace(r"\ ", r"\s+")
    return [(m.start(), m.end()) for m in re.finditer(rf"(?<![a-z0-9]){p}(?![a-z0-9])", text)]


def _setting_words(s):
    """The phrases that name a setting: its label's words (without stop words), its other names, its assay's words."""
    label = [w for w in re.findall(r"[a-z0-9%]+", _norm(s.label)) if w not in _STOP and len(w) > 1]
    return label, [w.lower() for w in s.words], ASSAY_WORDS.get(s.assay, "").split("|")


def _choice_hits(text, s):
    """[(value, start, end)] for every word naming one of a choice setting's values in the text."""
    hits = []
    words = {v: (name, alt) for v, name, alt in s.choice_words}
    for c in s.choices:
        name, alt = words.get(c, ("", ""))
        phrases = {c.lower(), c.lower().replace("_", " "), name.lower()} | {a for a in alt.lower().split("|") if a}
        for ph in phrases:
            if len(ph) < 2:
                continue
            for a, b in _phrase_spans(text, ph):
                hits.append((c, a, b))
    return hits


def _number(text):
    m = re.findall(r"(?<![a-z0-9.])(-?\d+(?:\.\d+)?)(?![a-z0-9])", text)
    return float(m[-1]) if m else None


def _candidates(text):
    from . import settings as sett
    t = _norm(text)
    found = []
    for s in sett.SCHEMA:
        if s.type == "text" or s.assay == "compute":
            continue                          # free text (gene names, units) and the cluster's job sizes (whose
                                              # words, cells and cluster, are scRNA-seq's too) are typed in Settings
        label, names, assay = _setting_words(s)
        name_score = sum(2 for n in names if _phrase_spans(t, n)) + sum(1 for w in set(label) if _phrase_spans(t, w))
        assay_hit = any(a and _phrase_spans(t, a) for a in assay)
        value, vscore = None, 0
        if s.type == "choice":
            hits = _choice_hits(t, s)
            # a phrase inside a longer one names nothing ("science" in "science advances")
            hits = [h for h in hits if not any(o != h and o[1] <= h[1] and h[2] <= o[2] and (o[2] - o[1]) > (h[2] - h[1])
                                                 for o in hits)]
            vals = {h[0] for h in hits}
            if name_score < 1:                # "on", "none", "auto" name a value only once the setting is named
                vals -= GENERIC_VALUES
            if len(vals) == 1:
                value, vscore = vals.pop(), 3
            elif len(vals) > 1:
                continue                      # two values of one setting named: not a clear request
        elif s.type == "boolean":
            if name_score >= 2:
                value, vscore = (not _NEG.search(t)), 1
        elif s.type in ("number", "integer"):
            num = _number(t)
            if s.key == "ihc.positive_threshold" and re.search(r"\bauto\b", t) and name_score >= 2:
                value, vscore = "auto", 1
            elif num is not None and name_score >= 1:
                value, vscore = (int(num) if s.type == "integer" and num == int(num) else num), 1
        if value is None:
            continue
        found.append({"key": s.key, "value": value, "score": vscore + name_score + (1 if assay_hit else 0),
                      "named": name_score})
    return found


def _proposal(key, value, lab, source, text):
    from . import settings as sett
    s = sett.BY_KEY[key]
    try:
        v = sett.coerce(key, value)
    except sett.SettingError as e:
        raise KeepRefused(str(e)) from None
    if v is None:
        raise KeepRefused(f"{s.label}: no value given")
    old = (lab or {}).get(key)
    vw = sett.value_words(key, v)
    topic = TOPIC.get(key) or f"{s.label[0].lower() + s.label[1:]} ({ASSAY_NAMES.get(s.assay, s.assay)})"
    if key in KEEP_QUESTION:
        question = KEEP_QUESTION[key](v, vw)
    elif s.type == "boolean":
        question = f"Make “{s.label.replace('“', '‘').replace('”', '’')}” {'on' if v else 'off'} by default?"
    else:
        question = f"Make {vw} the lab default for {topic}?"
    where = "new figures" if s.assay == "figures" else f"new {ASSAY_NAMES.get(s.assay, s.assay)} analyses"
    return {"key": key, "value": v, "label": s.label, "assay": s.assay, "value_words": vw, "old": old,
            "old_words": sett.value_words(key, old), "same": old == v, "question": question, "source": source,
            "detail": f"{s.label}: {sett.value_words(key, old)} → {vw}. Only {where} use it; nothing changes until you "
                      "click.", "figure": s.assay == "figures", "text": text}


def setting_proposal(text, lab=None, ask_model=None):
    """A message asking for a lab default ("always use Pfaffl") as a proposal {key, value, question, detail, ...};
    None when the message does not ask for one. Raises KeepRefused when it does but no setting (or no valid value)
    matches. ask_model(prompt) -> str, optional: asked only when the schema's words find nothing; its answer must be
    {"key", "value"} naming a setting and a value the schema accepts."""
    from . import settings as sett
    if not keep_intent(text):
        return None
    cands = sorted(_candidates(_strip_intent(text)), key=lambda c: -c["score"])
    if cands:
        top = [c for c in cands if c["score"] == cands[0]["score"]]
        if len({c["key"] for c in top}) > 1:
            names = " or ".join(f"“{sett.BY_KEY[c['key']].label}” ({ASSAY_NAMES.get(sett.BY_KEY[c['key']].assay, '')})"
                                for c in top[:3])
            raise KeepRefused(f"That could be {names}: say which (for example with the assay's name). Nothing changed.")
        return _proposal(top[0]["key"], top[0]["value"], lab, "rules", text)
    if ask_model is not None:
        listing = "\n".join(f"{s.key} ({s.type}{': ' + '|'.join(s.choices) if s.choices else ''}): {s.label}"
                            for s in sett.SCHEMA if s.type != "text")
        prompt = ("A scientist wrote: " + json.dumps(text) + "\nWhich ONE lab setting below does it ask to change, and "
                  "to what value? Answer only JSON {\"key\": ..., \"value\": ...}, or {\"key\": null} if none fits.\n"
                  + listing)
        try:
            raw = ask_model(prompt) or ""
        except Exception:  # noqa: BLE001 - no model answer: the rules' refusal below
            raw = ""
        m = re.search(r"\{.*\}", raw, re.S)
        try:
            got = json.loads(m.group(0)) if m else {}
        except json.JSONDecodeError:
            got = {}
        key = got.get("key") if isinstance(got, dict) else None
        if key:
            if key not in sett.BY_KEY or sett.BY_KEY[key].type == "text":
                raise KeepRefused(f"The model named “{key}”, which is not a lab setting this can change. Nothing changed.")
            return _proposal(key, got.get("value"), lab, "model", text)
    raise KeepRefused("No lab setting matches that. Nothing changed; Settings lists every lab default.")


def suggestion(chart, n, letter):
    """One sentence and a button when a better chart exists (§4.5); the requested chart is drawn regardless."""
    if chart == "pie":
        return {"text": "A stacked bar would be easier to compare across samples.", "label": "Make it a stacked bar",
                "message": f"Make panel {letter} a stacked bar"}
    if chart == "bar" and n < 10:
        return {"text": f"With {n} samples, dots with the mean show every value better than bars.",
                "label": "Show dots + mean", "message": f"Make panel {letter} dots"}
    return None


def _parent_from_key(key):
    m = re.match(r"^flow/metric/pct_.+_of_(.+)/\{sample\}$", key)
    return m.group(1) if m else "parent"


def _complement(series, pop, parent, ctx):
    """The stored key for "pop minus" as % of parent, and the flow calls that would compute it."""
    neg = f"{re.sub(r'[^A-Za-z0-9]', '', pop)}neg"
    metric = f"pct_{neg.lower()}_of_{parent.lower()}"
    key = f"flow/metric/{metric}/{{sample}}"
    flow = ((ctx.get("recipe") or {}).get("flow") or {}).get("ops") or []
    names = {o.get("name") for o in flow}
    if pop not in names or parent not in names:
        return key, None
    return key, [{"tool": "flow_combine", "args": {"name": neg, "include": [parent], "exclude": [pop]},
                  "title": f"{neg} = {parent} − {pop}"},
                 {"tool": "flow_metric", "args": {"name": metric, "numerator": neg, "denominator": parent},
                  "title": f"{neg} as % of {parent}"}]


def _next_letter(ctx):
    used = set(ctx.get("shown_letters") or []) | {p.get("letter") for p in (ctx.get("figure") or {}).get("panels") or []}
    for c in "abcdefghijklmnopqrstuvwxyz":
        if c not in used:
            return c
    return "z"


# ------------------------------------------------------------------ the queue and the live edit
class Stopped(Exception):
    pass


class Edit:
    def __init__(self, key, words, stage, mode):
        self.id = uuid.uuid4().hex[:10]
        self.key, self.words, self.stage, self.mode = key, words, stage, mode
        self.status = "queued"           # queued | running | waiting | done | stopped | error
        self.kind = None
        self.steps = []                  # [{label, state: done | running | waiting}]
        self.started = None
        self.finished = None
        self.target = None
        self.result = None
        self.proposal = None
        self.error = None
        self.stop = threading.Event()
        self.confirm = threading.Event()
        self.confirmed = None
        self.turn_id = None

    def public(self):
        return {"id": self.id, "key": self.key, "words": self.words, "stage": self.stage, "status": self.status,
                "kind": self.kind, "steps": self.steps, "started": self.started, "finished": self.finished,
                "elapsed": round((self.finished or time.time()) - self.started, 1) if self.started else 0,
                "target": self.target, "result": self.result, "proposal": self.proposal, "error": self.error,
                "turn": self.turn_id}

    def begin(self, labels):
        self.steps = [{"label": lb, "state": "waiting"} for lb in labels]

    def step(self, i, label=None, delay=0.0):
        if self.stop.is_set():
            raise Stopped()
        for k, s in enumerate(self.steps):
            s["state"] = "done" if k < i else "running" if k == i else "waiting"
        if label:
            self.steps[i]["label"] = label
        if delay:
            time.sleep(delay)
        if self.stop.is_set():
            raise Stopped()

    def done(self):
        for s in self.steps:
            s["state"] = "done"


class EditEngine:
    """runner(edit) does the work of one edit (in web.py, which knows the runs); this class keeps the queues."""

    def __init__(self, runner):
        self.runner = runner
        self.lock = threading.Lock()
        self.queues = collections.defaultdict(collections.deque)
        self.current = {}
        self.last = {}

    def submit(self, key, words, stage, mode="auto"):
        e = Edit(key, words, stage, mode)
        with self.lock:
            busy = key in self.current
            self.queues[key].append(e)
            pos = len(self.queues[key]) if busy else 0
            if not busy:
                self._start_next(key)
        return e, pos

    def _start_next(self, key):
        if not self.queues[key]:
            self.current.pop(key, None)
            return
        e = self.queues[key].popleft()
        self.current[key] = e
        threading.Thread(target=self._run, args=(e,), daemon=True).start()

    def _run(self, e):
        e.status, e.started = "running", time.time()
        try:
            self.runner(e)
            if e.status == "running":
                e.status = "done"
            e.done()
        except Stopped:
            e.status = "stopped"
        except Exception as ex:  # noqa: BLE001 - shown on the status card
            e.status, e.error = "error", f"{type(ex).__name__}: {ex}"
        e.finished = time.time()
        with self.lock:
            self.last[e.key] = e
            self._start_next(e.key)

    def status(self, key):
        with self.lock:
            cur = self.current.get(key)
            return {"current": cur.public() if cur else None,
                    "queue": [{"id": q.id, "words": q.words} for q in self.queues[key]],
                    "last": self.last[key].public() if key in self.last else None}

    def stop(self, key):
        with self.lock:
            cur = self.current.get(key)
            if cur:
                cur.stop.set()
                cur.confirm.set()
            return bool(cur)

    def answer_proposal(self, key, accept):
        with self.lock:
            cur = self.current.get(key)
        if not cur or cur.status != "waiting":
            raise LookupError("no proposal is waiting")
        cur.confirmed = bool(accept)
        cur.confirm.set()
        return cur


def wait_for(fn, timeout=600, every=0.3, stop=None):
    """Poll fn() until it returns something truthy (or timeout / stop)."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        if stop is not None and stop.is_set():
            raise Stopped()
        got = fn()
        if got:
            return got
        time.sleep(every)
    raise TimeoutError("the new version did not finish in time")


def stored_count(run_dir):
    from .artifacts import ArtifactStore
    return sum(1 for a in ArtifactStore.load(Path(run_dir)).items.values() if a.kind == "number")
