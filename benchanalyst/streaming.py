"""Streaming a chat completion: the model's reasoning and answer as they arrive, the whole reply at the end.

    events(client, **request) -> iterator of ("reasoning", text) | ("content", text) | ("reply", Reply)
        Sends the request with stream=True (and the usage asked for) and yields the deltas as they arrive, then the
        whole reply. A client that does not stream (a scripted stand-in, Claude Code or Codex) returns a whole
        response: it is passed on as it is, its reasoning and content yielded in one piece first.
    complete(client, on_reasoning=None, on_content=None, **request) -> Reply
        The same with callbacks, for a caller that only wants the reply (the agent loop).
    Reply: .choices[0].message (.content, .tool_calls, .reasoning_content), .choices[0].finish_reason, .usage, the
        shape the agent loop reads from a response that was not streamed.

Reasoning arrives as delta.reasoning_content (vLLM's reasoning parsers), delta.reasoning (newer vLLM), or inside the
content between <think> and </think> (a server without a reasoning parser, or a template that opens the block in the
prompt so only </think> comes back); all of them end up as reasoning, never as the answer.
"""

from types import SimpleNamespace

OPEN, CLOSE = "<think>", "</think>"


def field(obj, name):
    """An attribute of an SDK object that may be an extra field (reasoning_content is not in the OpenAI schema)."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(name)
    v = getattr(obj, name, None)
    if v is None:
        extra = getattr(obj, "model_extra", None)
        if isinstance(extra, dict):
            v = extra.get(name)
    return v


def reasoning_of(msg):
    return field(msg, "reasoning_content") or field(msg, "reasoning") or ""


class ThinkSplitter:
    """Content that carries its reasoning between <think> and </think>: fed in pieces, it returns
    (reasoning, content) for each piece. Only a block at the very start counts (after white space)."""

    def __init__(self):
        self.state, self.buf = "start", ""

    def feed(self, text):
        self.buf += text or ""
        r = c = ""
        while True:
            if self.state == "start":
                s = self.buf.lstrip()
                if s.startswith(OPEN):
                    self.state, self.buf = "think", s[len(OPEN):]
                    continue
                if OPEN.startswith(s):          # still could be the tag (or only white space so far)
                    return r, c
                self.state = "content"
                continue
            if self.state == "think":
                i = self.buf.find(CLOSE)
                if i >= 0:
                    r += self.buf[:i]
                    self.state, self.buf = "content", self.buf[i + len(CLOSE):].lstrip("\n")
                    continue
                keep = len(CLOSE) - 1           # the closing tag may be split across pieces
                if len(self.buf) > keep:
                    r += self.buf[:-keep]
                    self.buf = self.buf[-keep:]
                return r, c
            c += self.buf
            self.buf = ""
            return r, c

    def flush(self):
        """What is left at the end: an unclosed block is reasoning, anything else content."""
        left, self.buf = self.buf, ""
        if self.state == "think":
            return left, ""
        if self.state == "start":
            return "", left
        return "", left


def split_late_close(reasoning, content):
    """A template that opens <think> in the prompt returns 'reasoning</think>answer' with no opening tag: move the
    part before </think> to the reasoning."""
    if CLOSE in content and OPEN not in content:
        i = content.find(CLOSE)
        return reasoning + content[:i], content[i + len(CLOSE):].lstrip("\n")
    return reasoning, content


def _reply(content, reasoning, tool_calls, finish, usage):
    msg = SimpleNamespace(content=content or None, tool_calls=tool_calls or None, reasoning_content=reasoning or None)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason=finish)], usage=usage)


def events(client, **request):
    """See the module docstring. The stream is closed when the caller stops reading (GeneratorExit)."""
    req = dict(request)
    req["stream"] = True
    req.setdefault("stream_options", {"include_usage": True})
    resp = client.chat.completions.create(**req)
    if hasattr(resp, "choices"):                       # not streamed: pass it on whole
        msg = resp.choices[0].message
        r = reasoning_of(msg)
        if r:
            yield "reasoning", r
        if msg.content:
            yield "content", msg.content
        yield "reply", resp
        return
    split = ThinkSplitter()
    content, reasoning, finish, usage = [], [], None, None
    calls: dict[int, dict] = {}
    try:
        for chunk in resp:
            u = field(chunk, "usage")
            if u is not None:
                usage = u
            for ch in field(chunk, "choices") or []:
                if field(ch, "finish_reason"):
                    finish = field(ch, "finish_reason")
                d = field(ch, "delta")
                if d is None:
                    continue
                r = field(d, "reasoning_content") or field(d, "reasoning")
                if r:
                    reasoning.append(r)
                    yield "reasoning", r
                text = field(d, "content")
                if text:
                    r2, c2 = split.feed(text)
                    if r2:
                        reasoning.append(r2)
                        yield "reasoning", r2
                    if c2:
                        content.append(c2)
                        yield "content", c2
                for tc in field(d, "tool_calls") or []:
                    i = field(tc, "index")
                    i = len(calls) if i is None else i
                    slot = calls.setdefault(i, {"id": None, "name": "", "arguments": ""})
                    if field(tc, "id"):
                        slot["id"] = field(tc, "id")
                    fn = field(tc, "function")
                    if fn is not None:
                        if field(fn, "name"):
                            slot["name"] += field(fn, "name")
                        if field(fn, "arguments"):
                            slot["arguments"] += field(fn, "arguments")
    finally:
        close = getattr(resp, "close", None)
        if callable(close):
            try:
                close()
            except Exception:  # noqa: BLE001 - closing a finished stream
                pass
    r2, c2 = split.flush()
    if r2:
        reasoning.append(r2)
        yield "reasoning", r2
    if c2:
        content.append(c2)
        yield "content", c2
    full_r, full_c = split_late_close("".join(reasoning), "".join(content))
    tool_calls = [SimpleNamespace(id=c["id"] or f"call_{i}", type="function",
                                  function=SimpleNamespace(name=c["name"], arguments=c["arguments"] or "{}"))
                  for i, c in sorted(calls.items()) if c["name"]]
    if tool_calls and finish in (None, "stop"):
        finish = "tool_calls"
    yield "reply", _reply(full_c, full_r, tool_calls, finish or "stop", usage)


def complete(client, on_reasoning=None, on_content=None, **request):
    reply = None
    for kind, val in events(client, **request):
        if kind == "reasoning" and on_reasoning:
            on_reasoning(val)
        elif kind == "content" and on_content:
            on_content(val)
        elif kind == "reply":
            reply = val
    return reply
