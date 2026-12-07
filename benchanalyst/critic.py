"""The LLM critic: a second reading of the report before it is accepted.

The rule checks catch numbers that were not computed; the critic looks for
claims the numbers do not support: significance claimed without a test,
causal language from a handful of animals, a finding the report glosses
over, a sample reported although it was excluded, an answer to a different
question than the sheet asked. It sees the sheet, the findings and how each
was handled, the rendered report, and the stored values the report cites.

It runs once per analysis (one round of revisions). `block` issues send the
report back to the agent; `warn` issues are listed in the report.
"""

import json
import re

from . import report as report_mod

PROMPT = """\
You are reviewing a data-analysis report before it goes to a scientist. Judge only whether the
report's statements are supported by the computed values and the data-quality findings below.

Raise an issue for:
- a claim of a difference, effect, or significance with no statistical result cited for it;
- causal or general conclusions that a few samples cannot support;
- numbers or samples reported although a finding says they are invalid or excluded;
- a data-quality finding that the report contradicts or omits from its interpretation;
- a requested output in the experiment sheet that the report does not answer.
Do not raise style issues. Do not ask for analyses beyond the sheet.

Reply with JSON only: {{"issues": [{{"severity": "block" or "warn", "claim": "...", "problem": "..."}}]}}
Use "block" only when the report says something false or unsupported that a scientist could act on.

## Experiment sheet
{sheet}

## Data-quality findings and their handling
{findings}

## Excluded samples
{excluded}

## Values cited in the report
{values}

## Report
{report}
"""


def make_critic(client, model, max_tokens=4096):
    def critic(ws, report_text):
        chk = report_mod.check(report_text, ws.store, ws.sheet_text)
        rendered, _ = report_mod.render(report_text, ws.store)
        vals = []
        for aid in dict.fromkeys(chk["cited"]):
            a = ws.store.get(aid)
            if a is not None:
                vals.append(f"- {aid}: {a.value!r} {a.unit} ({a.label})")
        fnd = "\n".join(f"- [{f['severity']}] {f['code']} {f['samples']}: {f['message']} "
                        f"Handling: {f.get('acknowledged') or 'none'}" for f in ws.findings.to_list()) or "(none)"
        prompt = PROMPT.format(sheet=(ws.sheet_text or "")[:4000], findings=fnd,
                               excluded=json.dumps(ws.excluded) if ws.excluded else "(none)",
                               values="\n".join(vals) or "(none)", report=rendered[:8000])
        r = client.chat.completions.create(model=model, messages=[{"role": "user", "content": prompt}],
                                           temperature=0.0, max_tokens=max_tokens)
        return parse_issues(r.choices[0].message.content or "")
    return critic


def parse_issues(text):
    """Pull the issues list out of the critic's reply; tolerate prose and code fences around it."""
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    out = []
    for i in data.get("issues", []) if isinstance(data, dict) else []:
        if isinstance(i, dict) and i.get("problem"):
            sev = i.get("severity") if i.get("severity") in ("block", "warn") else "warn"
            out.append({"severity": sev, "claim": str(i.get("claim", ""))[:500],
                        "problem": str(i["problem"])[:800]})
    return out
