"""The demo server's stand-in for the model on the composer's calls (web_ask.py) and for streamed replies.

    route_reply(messages) -> the JSON route, read with the same rules the app falls back to
    answer_reply(messages) -> (reasoning, answer): an answer built only from the context the app sent (its sections and
        stored values, cited as [[id]]), with a SUGGEST line when the stage can send one
    stream(reasoning, content, calls, pace) -> chunks as a streaming model sends them (reasoning first)

No number is made up: the answer cites stored values the context lists, or repeats numbers the context gives.
"""

import json
import re
import time
from types import SimpleNamespace

from benchanalyst import ask as A

AGENT_PACE = 0.0           # seconds between streamed pieces of the agent's reasoning (0 while the demo builds)


def _msg(content="", reasoning=None, calls=()):
    m = SimpleNamespace(content=content, reasoning_content=reasoning, tool_calls=[
        SimpleNamespace(id=f"c{time.monotonic_ns()}_{j}", function=SimpleNamespace(name=n, arguments=json.dumps(a)))
        for j, (n, a) in enumerate(calls)] or None)
    return SimpleNamespace(choices=[SimpleNamespace(message=m, finish_reason="stop")],
                           usage=SimpleNamespace(prompt_tokens=900, completion_tokens=120))


def _chunk(reasoning=None, content=None, tool_calls=None, finish=None, usage=None):
    d = SimpleNamespace(content=content, reasoning_content=reasoning, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(delta=d, finish_reason=finish)] if (
        reasoning or content or tool_calls or finish) else [], usage=usage)


def stream(reasoning="", content="", calls=(), pace=0.03):
    """Chunks of a streamed reply: the reasoning a few words at a time (pace seconds apart), then the content."""
    words = re.findall(r"\S+\s*", reasoning or "")
    for i in range(0, len(words), 3):
        time.sleep(pace)
        yield _chunk(reasoning="".join(words[i:i + 3]))
    for i in range(0, len(content or ""), 24):
        yield _chunk(content=content[i:i + 24])
    for k, (n, a) in enumerate(calls):
        yield _chunk(tool_calls=[SimpleNamespace(index=k, id=f"s{time.monotonic_ns()}_{k}",
                                                 function=SimpleNamespace(name=n, arguments=json.dumps(a)))])
    yield _chunk(finish="tool_calls" if calls else "stop")
    yield _chunk(usage=SimpleNamespace(prompt_tokens=900, completion_tokens=120))


# ------------------------------------------------------------------ the route
def route_reply(messages):
    user = messages[-1]["content"]
    text = json.loads(user.split("Message: ", 1)[1])
    stage = re.search(r"Stage: ([^.]*)\.", user)
    st = {"Labels": "label", "Analysis": "analysis", "Raw data": "raw"}.get(stage.group(1) if stage else "", "")
    reader = (lambda s: bool(re.match(r"^\s*[A-Za-z]+\d+\b.*\b(is|are)\b", s))) if st == "label" else None
    asked = re.search(r'the agent asked the scientist: (".*?")(?: \(options: ([^)]*)\))?', user)
    flags = {"asking": {"question": json.loads(asked.group(1)),
                        "options": [o.strip() for o in (asked.group(2) or "").split(";") if o.strip()]}} if asked else None
    r = A.route_rules(text, st, flags, change_reader=reader)
    r.pop("via", None)
    return json.dumps(r)


# ------------------------------------------------------------------ the answer
def _sections(ctx):
    out = {}
    for m in re.finditer(r"^## ([^\n]+)\n(.*?)(?=^## |\Z)", ctx, re.S | re.M):
        out[m.group(1).strip()] = m.group(2).strip()
    return out


def answer_reply(messages):
    sys, user = messages[0]["content"], messages[-1]["content"]
    ctx = user.split("Context:\n", 1)[-1].split("\n\nThe scientist: ", 1)[0]
    q = user.rsplit("The scientist: ", 1)[-1].strip()
    sec = _sections(ctx)
    kinds = set(re.findall(r"^- (labels|bench|steer|change|start): ", sys, re.M))
    ql = q.lower()
    think = [f"The scientist asks: “{q}”. "]
    parts, sug = [], None
    values = [ln for ln in (sec.get("Stored values") or "").splitlines() if ln.startswith("[[")]
    if "Labels" in sec:
        lab = sec["Labels"]
        sizes = re.search(r"Group sizes[^:]*: ([^\n]+?)\.\n", lab + "\n")
        cols = re.search(r"Columns: ([^;.\n]+)", lab)
        think.append("The labels table is in the context; I read the columns and the group sizes from it. ")
        if sizes:
            parts.append(f"The samples are compared by their groups: {sizes.group(1)} (controls and technical "
                         "replicates left out).")
        elif cols:
            parts.append(f"The labels have the columns {cols.group(1)}, with no groups compared yet.")
        stat = re.search(r"Statistics chosen from the labels: ([^\n]+)", lab)
        if stat and ("test" in ql or "stat" in ql or "compare" in ql or "groups" in ql):
            parts.append(stat.group(1).strip())
        if "control" in ql and "labels" in kinds:
            sug = "SUGGEST labels: w1 is the control"
    if "Steps so far" in sec:
        steps = [re.sub(r"^- turn \d+: ", "", ln).split(" (")[0] for ln in sec["Steps so far"].splitlines()
                 if ln.startswith("- turn")]
        now = re.search(r"Now: ([^\n(]+)", sec.get("Analysis", ""))
        think.append("The analysis is still running, so I look at the steps it has done so far and what it does now. ")
        if steps:
            parts.append("So far the agent has done: " + ", ".join(dict.fromkeys(steps[-5:])) + ".")
        if now:
            parts.append(f"Right now it is {now.group(1).strip().lower()}.")
        if "steer" in kinds:
            sug = "SUGGEST steer: also report the share of B cells (CD19+) of live cells for each sample"
    if "Selected step" in sec:
        first = sec["Selected step"].splitlines()
        think.append("A step is selected on the bench; its parameters and key numbers are in the context. ")
        parts.append(f"The selected step: {first[0]}")
        par = next((ln[2:] for ln in first if ln.startswith("- parameter")), None)
        if par:
            parts.append(f"Its first parameter: {par.split(';')[0]}.")
        if "bench" in kinds and ("many" in ql or "few" in ql or "miss" in ql or "strict" in ql):
            sug = "SUGGEST bench: the events look too many"
    sel = next((k for k in sec if k.startswith("Selected file ")), None)
    if sel:
        think.append(f"The scientist selected {sel[14:]}; its preview summary is in the context. ")
        kind = re.search(r'"kind": "(\w+)"', sec[sel])
        bits = [f"{k} {v}" for k, v in re.findall(r'"(events|n_events|frames|planes|cells|genes)": (\d+)', sec[sel])]
        parts.append(f"{sel[14:]} is a {kind.group(1) if kind else 'data'} file"
                     + (f" ({', '.join(bits[:3])})" if bits else "") + ".")
    if "What was detected" in sec or "The experiment" in sec:
        det = sec.get("What was detected") or sec.get("The experiment")
        think.append("No analysis exists yet, so I answer from what was detected in the folder and its sheet. ")
        parts.append(det.splitlines()[0].rstrip(".") + ".")
        files = [ln for ln in (sec.get("Files") or "").splitlines() if ln.startswith("- ")]
        if files:
            parts.append(f"The folder holds {len(files)} data file{'s' if len(files) != 1 else ''}, for example "
                         f"{files[0][2:].split(':')[0]}.")
        if "start" in kinds:
            sug = "SUGGEST start: Do the groups differ in the main readout?"
    if values and not parts or (values and any(w in ql for w in ("value", "result", "number", "how many", "percent",
                                                                  "%", "high", "low", "share"))):
        think.append("The question asks for results, so I cite the stored values instead of writing numbers. ")
        words = set(re.findall(r"[a-z0-9]{2,}", ql))
        ranked = sorted(values, key=lambda ln: -sum(w in ln.lower() for w in words))[:3]
        cites = []
        for ln in ranked:
            m = re.match(r"\[\[([^\]]+)\]\]\s*([^:]*):", ln)
            if m:
                cites.append(f"{m.group(2).strip() or m.group(1)} [[{m.group(1)}]]")
        if cites:
            parts.append("The stored results: " + "; ".join(cites) + ".")
    if "ratio" in ql and "change" in kinds:
        parts.append("That ratio is not computed yet.")
        sug = "SUGGEST change: add a step that computes the ratio of the two groups' means"
    if not parts:
        parts.append("What this stage shows does not answer that directly. Select a step or a file and ask again, "
                     "or ask about the samples and their groups.")
    think.append("Every number I write must be a citation or a number given in the context; I keep the answer short.")
    answer = " ".join(parts) + (f"\n{sug}" if sug else "")
    return "".join(think), answer


def handle(messages, stream_it):
    """The composer's two calls, or None when the messages are not one of them."""
    sys = str(messages[0].get("content") or "")
    if sys.startswith("You sort one message"):
        time.sleep(0.2)
        return _msg(route_reply(messages))
    if sys.startswith("You are BenchAnalyst's assistant"):
        reasoning, answer = answer_reply(messages)
        if "Your answer was not accepted" in str(messages[-1].get("content")):
            answer = re.sub(r"\d+(\.\d+)?%?", "", answer)
        if stream_it:
            return stream(reasoning, answer, pace=0.06)
        return _msg(answer, reasoning)
    return None
