"""Drafting a schematic from words, with whichever model the lab uses: the local model (any OpenAI-compatible
endpoint), Claude Code or Codex. The model only writes the spec (spec.guide is its whole instruction, ~1-2k tokens);
the layouts do the drawing, so a small model's spec renders as cleanly as a large one's.

Robustness for small models: the reply is parsed leniently (spec.parse_json), normalized (synonyms, nearest element
names, ids), validated, and when problems remain the model is asked once more with the exact problems listed. If it
still fails, the best spec so far is returned with its problems, never nothing.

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


def draft(client, model, description, kind=None, current=None, tries=2, extra_body=None):
    msgs = messages(description, kind, current)
    best = None
    raw = ""
    for attempt in range(1, max(1, tries) + 1):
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
        if spec is not None and (best is None or len(problems) < len(best["problems"])):
            best = {"spec": spec, "notes": notes, "problems": problems, "attempts": attempt, "raw": raw}
        if spec is not None and not problems:
            break
        msgs = msgs + [{"role": "assistant", "content": raw},
                       {"role": "user", "content": "That spec has problems:\n" +
                        "\n".join(f"- {p['path']}: {p['message']} ({p['fix']})" for p in problems) +
                        "\nReply with the corrected JSON object only."}]
    if best is None:
        raise ValueError("the model did not reply with a spec: " + raw[:200])
    return best
