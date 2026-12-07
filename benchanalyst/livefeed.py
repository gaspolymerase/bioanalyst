"""What a running analysis is doing now, for the thinking strip above the app's composer: the model's reasoning as it
streams, the step it runs, the scientist's messages and the agent's replies.

The web server keeps one LiveFeed per analysis it runs (in memory, never written) and hands it to the agent as
ws.live; GET /api/runs/{id}/live (web_ask.py) streams it. Batch runs, the CLI and the evaluation have no feed, so the
agent loop sends its plain requests there, as it always did.

    feed(kind, **fields)      the agent's calls:
        turn        turn                        a model request starts
        reasoning   turn, delta                 reasoning as it streams
        content     turn, delta                 the agent's message as it streams
        turn_end    turn, reasoning, content, tools   the request answered (reasoning given when it was not streamed)
        tool        turn, name, args            a step starts
        tool_done   turn, name, is_error, result
        steer       turn, text                  a message from the scientist reached the agent
        note        turn, text                  e.g. streaming fell back to whole replies
        end         reason                      the analysis stopped
    feed.since(seq) -> (events after seq, or None when they were dropped), feed.snapshot() -> the state now
"""

import threading
import time

MAX_EVENTS = 6000
MAX_REASONING = 12000          # characters of one turn's reasoning kept for a late reader
KEEP_TURNS = 16


def step_label(name, args=None):
    """The step in bench words ("Find the cells"), from the step registry; the tool name when it has none."""
    try:
        from . import step_meta as sm
        m = sm.meta_for(name)
        if m is not None and m.kind != "hidden":
            return sm.plain_name(m, args or {})
        if m is not None and m.kind == "hidden":
            return HIDDEN_WORDS.get(name) or sm.plain_name(m, args or {})
    except Exception:  # noqa: BLE001 - a label is only a convenience
        pass
    return name.replace("_", " ").capitalize()


HIDDEN_WORDS = {"read_file": "Read a file", "list_files": "List the files", "verify": "Check the results",
                "finish": "Write the report", "list_artifacts": "Look up stored values", "ask_user": "Ask you",
                "propose_labels": "Propose the sample labels", "propose_plan": "Propose the plan"}


class LiveFeed:
    def __init__(self):
        self.lock = threading.Lock()
        self.events: list[dict] = []
        self.seq = 0
        self.turns: dict[int, dict] = {}
        self.current: dict | None = None
        self.messages: list[dict] = []        # the scientist's messages, with the turn they reached the agent
        self.ended: str | None = None
        self.started = time.time()

    # ------------------------------------------------------------------ the agent's side
    def __call__(self, kind, **f):
        try:
            self._take(kind, f)
        except Exception:  # noqa: BLE001 - the feed never stops an analysis
            pass

    def _turn(self, n):
        t = self.turns.get(n)
        if t is None:
            t = self.turns[n] = {"turn": n, "t0": time.time(), "secs": None, "reasoning": "", "reply": "",
                                 "steps": [], "streamed": False}
            for k in sorted(self.turns)[:-KEEP_TURNS]:
                del self.turns[k]
        return t

    def _take(self, kind, f):
        now = time.time()
        with self.lock:
            n = f.get("turn")
            ev = {"kind": kind, "t": round(now, 2)}
            if kind == "turn":
                t = self._turn(n)
                self.current = {"turn": n, "phase": "thinking", "step": None, "since": round(now, 2)}
                ev["turn"] = n
            elif kind == "reasoning":
                t = self._turn(n)
                t["reasoning"] = (t["reasoning"] + f["delta"])[-MAX_REASONING:]
                t["streamed"] = True
                ev.update(turn=n, delta=f["delta"])
            elif kind == "content":
                t = self._turn(n)
                t["reply"] = (t["reply"] + f["delta"])[-4000:]
                if self.current and self.current.get("turn") == n:
                    self.current["phase"] = "writing"
                ev.update(turn=n, delta=f["delta"])
            elif kind == "turn_end":
                t = self._turn(n)
                t["secs"] = round(now - t["t0"], 1)
                r = f.get("reasoning") or ""
                if r and not t["streamed"]:
                    t["reasoning"] = r[-MAX_REASONING:]
                c = (f.get("content") or "").strip()
                if c:
                    t["reply"] = c[:4000]
                ev.update(turn=n, secs=t["secs"], tools=list(f.get("tools") or []),
                          reasoning=None if t["streamed"] else (t["reasoning"] or None), reply=t["reply"] or None)
            elif kind == "tool":
                t = self._turn(n)
                label = step_label(f.get("name") or "", f.get("args"))
                t["steps"].append({"name": f.get("name"), "label": label, "error": None})
                self.current = {"turn": n, "phase": "step", "step": label, "name": f.get("name"),
                                "since": round(now, 2)}
                ev.update(turn=n, name=f.get("name"), label=label)
            elif kind == "tool_done":
                t = self._turn(n)
                for s in reversed(t["steps"]):
                    if s["name"] == f.get("name") and s["error"] is None:
                        s["error"] = bool(f.get("is_error"))
                        break
                ev.update(turn=n, name=f.get("name"), is_error=bool(f.get("is_error")),
                          result=str(f.get("result") or "")[:240])
            elif kind == "steer":
                m = {"turn": n, "text": f.get("text") or "", "t": round(now, 2)}
                self.messages.append(m)
                ev.update(turn=n, text=m["text"])
            elif kind == "note":
                ev.update(turn=n, text=f.get("text") or "")
            elif kind == "end":
                self.ended = str(f.get("reason") or "ended")
                self.current = None
                ev["reason"] = self.ended
            else:
                return
            self.seq += 1
            ev["seq"] = self.seq
            self.events.append(ev)
            if len(self.events) > MAX_EVENTS:
                del self.events[: len(self.events) - MAX_EVENTS]

    # ------------------------------------------------------------------ the reader's side
    def since(self, seq):
        """Events after seq, oldest first; None when some were dropped (read the snapshot again)."""
        with self.lock:
            if seq >= self.seq:
                return []
            if self.events and self.events[0]["seq"] > seq + 1:
                return None
            return [e for e in self.events if e["seq"] > seq]

    def snapshot(self):
        with self.lock:
            turns = [{"turn": t["turn"], "t0": round(t["t0"], 2), "secs": t["secs"], "reasoning": t["reasoning"],
                      "reply": t["reply"], "steps": [dict(s) for s in t["steps"]]} for _, t in sorted(self.turns.items())]
            return {"seq": self.seq, "turns": turns, "current": dict(self.current) if self.current else None,
                    "messages": list(self.messages), "ended": self.ended, "started": round(self.started, 2),
                    "now": round(time.time(), 2)}


def coalesce(events):
    """Consecutive reasoning (or content) deltas of one turn joined, so a reader sends a few events, not one per
    token."""
    out = []
    for e in events:
        if out and e["kind"] in ("reasoning", "content") and out[-1]["kind"] == e["kind"] \
                and out[-1].get("turn") == e.get("turn"):
            out[-1] = {**out[-1], "delta": out[-1]["delta"] + e["delta"], "seq": e["seq"]}
        else:
            out.append(dict(e))
    return out
