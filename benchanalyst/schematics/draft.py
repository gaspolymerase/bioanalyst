"""Drafting a schematic from words, with whichever model the lab uses: the local model (any OpenAI-compatible
endpoint), Claude Code or Codex. The model only writes the spec (spec.guide is its whole instruction, ~1-2k tokens);
the layouts do the drawing, so a small model's spec renders as cleanly as a large one's.

Robustness for small models: the reply is parsed leniently (spec.parse_json), normalized (synonyms, nearest element
names, ids), validated, and when problems remain the model is asked once more with the exact problems listed. A spec
that validates is then drawn, and what the drawing shows to be wrong (labels on each other or on an element) goes
back to the model once, with what to change. If it still fails, the best spec so far is returned with its problems,
never nothing.

    draft(client, model, description, kind=None, current=None, tries=2, extra_body=None) -> {spec, notes, problems,
                                                                                            attempts, raw}
    messages(description, kind=None, current=None) -> [system, user]
"""

import json

from . import spec as P


def messages(description, kind=None, current=None):
    user = description.strip()
    if current:
        user = ("Here is the current schematic spec:\n" + json.dumps(current, ensure_ascii=False) +
                "\n\nChange it as asked, keeping everything else (and the ids) as it is:\n" + user)
    elif kind:
        user = f'Make a schematic of kind "{kind}":\n' + user
    return [{"role": "system", "content": P.guide(kind)}, {"role": "user", "content": user}]


# what the drawing can show to be wrong, and what the model can change about it
LOOKS = {"overlap": "two labels overlap: shorten one, or set the relation's \"label_side\"",
         "label_clear": "a relation's label lies on an element: shorten it, set its \"label_side\", or drop it",
         "name_clear": "a label lies on an element's drawing: shorten or drop that label, or move the element "
                       "(another compartment, or another place in the chain)",
         "line_clear": "an arrow runs through an element's name: list that element earlier or later among the "
                       "entities, or give the relation a \"route\""}


def looks(spec):
    """What the drawing of a spec shows to be wrong, as problems a model can act on ([] when it draws cleanly or
    cannot be drawn here)."""
    try:
        from .render import render
        checks = render(spec)["checks"]
    except Exception:                       # noqa: BLE001  (a drawing that fails is the validator's business)
        return []
    return [{"path": "drawing", "message": c["text"], "fix": LOOKS[c["id"]]}
            for c in checks if c["id"] in LOOKS and c["level"] != "ok"]


def draft(client, model, description, kind=None, current=None, tries=2, extra_body=None, look=True):
    msgs = messages(description, kind, current)
    best = None
    raw = ""
    looked, answered = not look, False
    limit = max(1, tries)
    attempt = 0
    while attempt < limit:
        attempt += 1
        kw = {"model": model, "messages": msgs, "temperature": 0.2, "max_tokens": 3000}
        if extra_body:
            kw["extra_body"] = extra_body
        r = client.chat.completions.create(**kw)
        raw = r.choices[0].message.content or ""
        try:
            spec, notes = P.normalize(P.parse_json(raw))
        except (ValueError, TypeError) as e:
            problems = [{"path": "", "message": f"the reply was not a JSON object ({e})",
                         "fix": "reply with one JSON object only"}]
            spec, notes = None, []
        else:
            if kind and spec["kind"] != kind:
                notes.append(f"the model wrote a {spec['kind']} figure; {kind} was asked")
            problems = P.validate(spec)
            if not problems and (not looked or answered):   # it validates: does it also draw cleanly?
                problems = looks(spec)
                looked = looked or not problems
        if spec is not None and (best is None or _rank(problems) < _rank(best["problems"])):
            best = {"spec": spec, "notes": notes, "problems": problems, "attempts": attempt, "raw": raw}
        if spec is not None and (not problems or (answered and _drawn(problems))):
            break                               # clean, or the drawing was reported once already
        if spec is not None and _drawn(problems):
            looked = answered = True            # the drawing is reported once, and gets its own try
            limit = max(limit, attempt + 1)
        msgs = msgs + [{"role": "assistant", "content": raw},
                       {"role": "user", "content": "That spec has problems:\n" +
                        "\n".join(f"- {p['path']}: {p['message']} ({p['fix']})" for p in problems) +
                        "\nReply with the corrected JSON object only."}]
    if best is None:
        raise ValueError("the model did not reply with a spec: " + raw[:200])
    if _drawn(best["problems"]):               # only looks remain: the spec is good, the notes say what to touch up
        best["notes"] = best["notes"] + [f"{p['message']} ({p['fix']})" for p in best["problems"]]
        best["problems"] = []
    return best


def _rank(problems):
    """Fewer problems with the spec first, then fewer with its drawing."""
    drawn = sum(1 for p in problems if p.get("path") == "drawing")
    return (len(problems) - drawn, drawn)


def _drawn(problems):
    return bool(problems) and all(p.get("path") == "drawing" for p in problems)
