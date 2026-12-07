"""Suggestions on the bench: the scientist says what is wrong or what they want ("the events look too many"), and the
model proposes which step and which parameters to change, and why. When no parameter answers it ("the DEG in each
population, disease vs control"), it proposes steps to add from the registry (added_steps.py plans and checks them
from the data: every cell type with enough donors per group, the groups from the labels) and figures a step already
draws ("the labelled populations"); applying the added steps makes a new version (revise add_calls).

Local models (Qwen) send their reasoning separately and may wrap the JSON in sentences: parse() reads it leniently and
every value is validated against the registry and the data, so "the reply was not usable" is said only when there was
no JSON at all and nothing matched, with what to try.

The model gets the analysis's steps with their parameters (plain names, units, ranges, defaults, what each changes),
the key numbers and the open findings, and the scientist's words, and answers with JSON. Every suggestion is checked
against the step registry (bench.check_params): an unknown step or parameter, one a dry run cannot change, or a value
out of range is dropped and noted, never passed on. Without a model (the demo server, tests), or when the model's
answer has nothing usable, the same registry's goals answer instead: each parameter can say which words it answers
("too many events" -> raise the event threshold) and in which direction.

    suggest(run_dir, text, step=None, ask=None) -> {"suggestions", "dropped", "via", "apply", "answer", "note"}
    validate(raw, doc) -> (suggestions, dropped)
    rules(doc, text, step=None) -> suggestions
    wants_apply(text) -> bool  ("change it for me", "just do it")
"""

import json
import re

from . import bench
from . import step_meta as sm

MAX_SUGGESTIONS = 3
APPLY_WORDS = re.compile(r"\b(change it for me|do it for me|fix it for me|just (do|fix|change|apply) it|apply it|go ahead|"
                         r"make the change|for me)\b", re.I)


def wants_apply(text):
    return bool(APPLY_WORDS.search(text or ""))


# ------------------------------------------------------------------ what the model sees
def _num_text(v, unit=""):
    s = sm.fmt(v, unit)
    return f"{s} {unit}".strip() if s else "n/a"


def context(doc, max_steps=40):
    """The steps as the model reads them: only what a dry run can change is offered as a parameter."""
    out = []
    for st in doc["steps"][:max_steps]:
        if st["kind"] in ("output", "setup"):
            continue
        params = []
        for p in st["params"]:
            if not p.get("adjustable"):
                continue
            d = {"key": p["key"], "name": p["name"], "value": p.get("value") if p.get("values") is None else p.get("values")}
            for k in ("unit", "min", "max", "default", "does"):
                if p.get(k) not in (None, "", []):
                    d[k] = p[k]
            if p.get("choices"):
                d["choices"] = p["choices"]
            if p["type"] != "number":
                d["type"] = p["type"]
            params.append(d)
        keys = []
        for k in st.get("key_numbers") or []:
            if k.get("agg") != "each" and k.get("before") is not None:
                keys.append(f"{k['label']} {_num_text(k['before'], k.get('unit', ''))}")
            elif k.get("rows"):
                vals = [r["before"] for r in k["rows"] if isinstance(r.get("before"), (int, float))]
                if vals:
                    lo, hi = min(vals), max(vals)
                    keys.append(f"{k['label']} {sm.fmt(lo)}" + (f" to {sm.fmt(hi)}" if sm.fmt(lo) != sm.fmt(hi) else "")
                                + (f" {k.get('unit')}" if k.get("unit") else ""))
        out.append({"step": st["id"], "name": st["name"], "did": st.get("summary") or "", "parameters": params,
                    "key_numbers": keys[:6], "findings": [f["message"][:220] for f in st.get("findings") or []][:3]})
    return out


def addable(run_dir):
    """The steps the scientist's words may add to this analysis, with the values the data offer (added_steps.py)."""
    from . import added_steps as AS
    ctx = AS.context(run_dir)
    tools = {k: v["answers"] for k, v in AS.ADDABLE.items() if v["assay"] in ("*", ctx["assay"])}
    if ctx["assay"] != "scrna":
        tools.pop("scrna_pseudobulk_de", None)
        tools.pop("scrna_composition", None)
    out = {"tools": tools, "condition_fields": ctx["fields"]}
    if ctx["assay"] == "scrna":
        out["cell_types"] = ctx["cell_types"][:40]
        out["default_contrast"] = ctx.get("contrast")
        out["args"] = {"scrna_pseudobulk_de": "cell_type (a cell type, or \"each\" for every population with enough "
                                              "samples), group_key, group_a (reference), group_b",
                       "scrna_composition": "group_key, group_a (reference), group_b"}
    return out


def prompt(doc, text, step=None, run_dir=None):
    sel = next((s for s in doc["steps"] if s["id"] == step), None)
    add = addable(run_dir) if run_dir is not None else None
    return (
        "You help a bench scientist with a finished analysis. Each step below lists the parameters a dry run can "
        "change, with their current value, unit, valid range or choices, default and what changing it does, and the "
        "step's key numbers and findings.\n\n"
        f"Steps (JSON):\n{json.dumps(context(doc), default=str)}\n\n"
        + (f"Steps that can be ADDED to this analysis (JSON): {json.dumps(add, default=str)}\n\n" if add else "")
        + (f"The scientist is looking at step {sel['id']} ({sel['name']}).\n" if sel else "")
        + f"The scientist says: \"{(text or '').strip()[:1500]}\"\n\n"
        "If changing a parameter answers it, propose which step and parameters to change, and why. If the scientist "
        "asks for an analysis the steps do not do (for example differential expression in each population between "
        "two groups), propose steps to ADD from the list, with their arguments taken from the values listed. If they "
        "ask to see a figure a step already draws, name that step in show. Plain words a biologist uses (no code "
        f"names) in reason, why and answer. At most {MAX_SUGGESTIONS} suggestions, best first; give nothing you are "
        "not sure of.\nReply with JSON only, in this form:\n"
        '{"suggestions": [{"step": "s5", "changes": {"<parameter key>": <value>}, "reason": "one or two sentences"}], '
        '"add_steps": [{"tool": "<a tool listed under steps that can be added>", "args": {"<argument>": <value>}, '
        '"why": "one sentence"}], "show": [{"step": "s6", "why": "one sentence"}], '
        '"answer": "one sentence for the scientist"}')


def _candidates(t):
    """Balanced {...} spans of a text, the longest first (a reply may wrap its JSON in sentences)."""
    out = []
    for i, ch in enumerate(t):
        if ch != "{":
            continue
        depth, inq, esc = 0, False, False
        for j in range(i, len(t)):
            c = t[j]
            if inq:
                esc = (c == "\\" and not esc)
                if c == '"' and not esc:
                    inq = False
                continue
            if c == '"':
                inq = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    out.append(t[i:j + 1])
                    break
        if len(out) >= 12:
            break
    return sorted(out, key=len, reverse=True)


def _loads(c):
    """JSON as models write it: strict, then with trailing commas and smart quotes fixed, then as a Python literal
    (single quotes, True/None)."""
    for fix in (lambda x: x,
                lambda x: re.sub(r",\s*([}\]])", r"\1", x.replace("“", '"').replace("”", '"'))):
        try:
            got = json.loads(fix(c))
            if isinstance(got, dict):
                return got
        except json.JSONDecodeError:
            pass
    import ast
    try:
        got = ast.literal_eval(re.sub(r"\btrue\b", "True", re.sub(r"\bfalse\b", "False", re.sub(r"\bnull\b", "None", c))))
        return got if isinstance(got, dict) else None
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return None


KEYS = ("suggestions", "add_steps", "show", "answer", "steps")


def parse(content):
    """The JSON object in a model's reply: fenced or bare, wrapped in text or after a <think> block (Qwen's reasoning
    when the server leaves it in the content), with trailing commas or single quotes; the object holding the reply's
    keys is preferred. {} when there is none."""
    if not content:
        return {}
    t = str(content).strip()
    t = re.sub(r"<think>.*?</think>", " ", t, flags=re.S)
    t = re.sub(r"^.*</think>", " ", t, flags=re.S)                # the opening tag cut off by the server
    cand = [m.group(1) for m in re.finditer(r"```(?:json|JSON)?\s*(\{.*?\})\s*```", t, re.S)] + _candidates(t)
    fallback = {}
    for c in cand:
        got = _loads(c)
        if not isinstance(got, dict):
            continue
        if any(k in got for k in KEYS):
            return got
        fallback = fallback or got
    return fallback


# ------------------------------------------------------------------ checking a suggestion
def validate(raw, doc):
    """Model (or rule) suggestions checked against the registry. Returns (kept, dropped): each kept one has step,
    name, changes {key: value}, words ({key: "old -> new unit"}) and reason; each dropped item says why."""
    kept, dropped = [], []
    items = raw.get("suggestions") if isinstance(raw, dict) else raw
    for s in items or []:
        if not isinstance(s, dict):
            dropped.append({"reason": "a suggestion that is not an object"})
            continue
        sid = str(s.get("step") or "")
        st = next((x for x in doc["steps"] if x["id"] == sid), None)
        if st is None:      # the model may name the step instead of its id
            st = next((x for x in doc["steps"] if x["name"].lower() == sid.lower()), None)
        if st is None:
            dropped.append({"step": sid, "reason": f"there is no step {sid!r}"})
            continue
        ch = s.get("changes") if isinstance(s.get("changes"), dict) else {}
        if not ch:
            dropped.append({"step": st["id"], "reason": "no parameter change given"})
            continue
        clean, problems = bench.check_params(st, ch)
        for p in problems:
            dropped.append({"step": st["id"], **p})
        rows = {p["key"]: p for p in st["params"]}
        clean = {k: v for k, v in clean.items() if bench._differs(rows[k], v)}
        if not clean:
            if not problems:
                dropped.append({"step": st["id"], "reason": "the values asked are the current ones"})
            continue
        words = {}
        for k, v in clean.items():
            p = rows[k]
            words[k] = (f"{p['name']}: {sm.fmt(p.get('value')) if p.get('value') is not None else 'default'} → {sm.fmt(v)}"
                        + (f" {p['unit']}" if p.get("unit") else ""))
        reason = re.sub(r"\s+", " ", str(s.get("reason") or "")).strip()[:400]
        kept.append({"step": st["id"], "name": st["name"], "op": st["op"], "changes": clean, "words": words,
                     "reason": reason})
        if len(kept) >= MAX_SUGGESTIONS:
            break
    return kept, dropped


# ------------------------------------------------------------------ the scripted path: the registry's goals
def _current(p):
    v = p.get("value")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    d = p.get("default")
    if isinstance(d, (int, float)) and not isinstance(d, bool):
        return float(d)
    vals = p.get("values")
    if isinstance(vals, dict):
        nums = [float(x) for x in vals.values() if isinstance(x, (int, float))]
        if nums:
            return sum(nums) / len(nums)
    return None


def _moved(p, direction):
    cur = _current(p)
    if cur is None:
        return None
    lo, hi = p.get("min"), p.get("max")
    if p.get("key", "").startswith("cut:"):
        span = abs(cur) * 0.08 or 1.0
        new = cur + span if direction == "up" else cur - span
    elif cur == 0:
        new = (p.get("step") or 1) * (1 if direction == "up" else -1)
    else:
        new = cur * 1.5 if direction == "up" else cur / 1.5
    if p.get("step"):
        st = float(p["step"])
        new = round(round(new / st) * st, 10)
    if lo is not None:
        new = max(lo, new)
    if hi is not None:
        new = min(hi, new)
    if p.get("type") == "integer":
        new = int(round(new))
    if abs(new - cur) < 1e-12:
        return None
    return float(f"{new:.6g}") if p.get("type") != "integer" else new


def _flow_goals(st, p):
    """A flow gate's cut answers words about its population: fewer/too many -> move the cut so the gate takes less."""
    pop = re.escape(str(st.get("population") or ""))
    if not pop:
        return ()
    less = "up" if p.get("op", ">") == ">" else "down"
    more = "down" if less == "up" else "up"
    return ((rf"(too many|fewer|too high|over).{{0,30}}\b{pop}\b|\b{pop}\b.{{0,30}}(too many|too high|too much|fewer)",
             less, f"Moving the {p['name'].lower()} cut makes the {st['population']} gate take fewer events."),
            (rf"(too few|more|missed|too low|under).{{0,30}}\b{pop}\b|\b{pop}\b.{{0,30}}(too few|too low|missed|more)",
             more, f"Moving the {p['name'].lower()} cut lets the {st['population']} gate take more events."))


def rules(doc, text, step=None):
    """Suggestions from the registry's goals: the parameters whose words match, the selected step first."""
    t = (text or "").lower()
    found = []
    for order, st in enumerate(doc["steps"]):
        m = sm.meta_for(st["op"]) if st["op"] != "output" else None
        for p in st["params"]:
            if not p.get("adjustable"):
                continue
            goals = ()
            if st["op"] == "flow_gate":
                goals = _flow_goals(st, p)
            elif m is not None and m.param(p["key"]) is not None:
                goals = m.param(p["key"]).goals
            for rx, direction, reason in goals:
                if not re.search(rx, t, re.I):
                    continue
                if direction in ("up", "down"):
                    new = _moved(p, direction)
                else:
                    new = direction
                if new is None:
                    continue
                score = (3 if st["id"] == step else 0) + len(re.findall(rx, t, re.I)) - order * 0.01
                found.append((score, {"step": st["id"], "changes": {p["key"]: new}, "reason": reason}))
                break
    found.sort(key=lambda x: -x[0])
    seen, out = set(), []
    for _, s in found:
        if s["step"] in seen:
            continue
        seen.add(s["step"])
        out.append(s)
    return out[:MAX_SUGGESTIONS]


# ------------------------------------------------------------------ the whole round
def _show(raw_show, doc):
    """Figures the model pointed at ({"step", "why"}), kept when the step exists and draws one."""
    out = []
    for s in raw_show or []:
        if not isinstance(s, dict):
            continue
        sid = str(s.get("step") or "")
        st = next((x for x in doc["steps"] if x["id"] == sid or x["name"].lower() == sid.lower()), None)
        if st is None or not st.get("figures"):
            continue
        f = st["figures"][0]
        out.append({"step": st["id"], "name": st["name"], "figure": f["id"], "tab": f.get("tab"), "drawn": True,
                    "why": re.sub(r"\s+", " ", str(s.get("why") or "")).strip()[:300]})
    return out


def _what_to_try(doc):
    if doc.get("assay") == "scrna":
        return ("Try naming the result you want, e.g. “differential expression in each cell type, disease vs "
                "control”, “show the labelled cell types”, or what looks wrong (“too many clusters”).")
    return ("Try naming what looks wrong (too many or too few cells, events or bands; a cut too high or low), or the "
            "result you want, or select the step first.")


def suggest(run_dir, text, step=None, ask=None):
    """Suggestions for the scientist's words on this analysis. ask(prompt) -> the model's reply text, or None to
    answer from the registry's goals and the planner. Returns the checked parameter suggestions, the steps to add
    (planned from the data, checked: added_steps.validate) and figures to show, what was dropped and why, where they
    came from ("model" or "rules"), whether the words asked to apply directly, and the model's sentence.

    "The model's reply was not usable" is said only when the reply held no JSON at all and the words matched nothing
    the steps or the planner know; it then says what to try."""
    from . import added_steps as AS
    doc = bench.steps(run_dir)
    note, answer, via = None, "", "rules"
    kept, dropped, steps, show, skipped = [], [], [], [], []
    unusable = failed = None
    if ask is not None:
        try:
            reply = ask(prompt(doc, text, step, run_dir))
        except Exception as e:  # noqa: BLE001 - no model answering: the registry's goals answer
            reply = None
            failed = type(e).__name__
        if reply is not None:
            raw = parse(reply)
            if not raw:
                unusable = re.sub(r"\s+", " ", str(reply or "")).strip()[:160]
            else:
                via = "model"
                kept, dropped = validate(raw, doc)
                steps, d2 = AS.validate(raw.get("add_steps") or raw.get("steps") or [], run_dir, doc)
                dropped += d2
                show = _show(raw.get("show"), doc)
                answer = str(raw.get("answer") or "")[:400]
    # the planner answers what the words ask for when the model did not (or there is no model)
    planned = AS.from_words(run_dir, text, doc)
    if not steps and planned["steps"]:
        steps = planned["steps"]
        skipped = planned["skipped"]
        via = via if kept or show else "rules"
    elif steps:
        skipped = [d for d in dropped if d.get("cell_type")]
    if not show and planned["show"]:
        show = planned["show"]
    if not kept and not steps:
        k2, d2 = validate(rules(doc, text, step), doc)
        if k2:
            kept, via = k2, "rules"
            dropped += d2
    found = bool(kept or steps or show)
    if failed:
        note = (f"The model did not answer ({failed}); " + ("suggested from the steps' own rules and the data instead."
                                                            if found else _what_to_try(doc)))
    elif unusable is not None and not found:
        note = (f"The model's reply had no suggestion in it" + (f" (it began: “{unusable}”)" if unusable else "")
                + ". " + _what_to_try(doc))
    elif via == "model" and not found and dropped:
        why = "; ".join(d["reason"] for d in dropped[:2] if d.get("reason"))
        note = (f"Nothing was added: {len(dropped)} suggestion{'s' if len(dropped) != 1 else ''} from the model did not "
                "fit the steps or the data" + (f" ({why})" if why else "") + ". " + _what_to_try(doc))
    elif ask is not None and via == "rules" and found:
        note = ("The model's reply held no suggestion; s" if unusable is not None else "S") + \
            "uggested from the steps' own rules and the data."
    if not found and not answer:
        answer = "No step parameter or step that can be added clearly answers that. " + _what_to_try(doc)
    if steps and not answer:
        n = len(steps)
        answer = (f"{n} step{'s' if n != 1 else ''} to add: " + "; ".join(s["title"] for s in steps[:4])
                  + ("…" if n > 4 else "") + ". They run as a new version; nothing changes until you apply.")
    return {"suggestions": kept, "steps": steps, "show": show, "skipped": skipped, "dropped": dropped, "via": via,
            "apply": wants_apply(text) and bool(kept), "answer": answer, "note": note, "text": text, "step": step,
            "intents": planned["intents"]}
