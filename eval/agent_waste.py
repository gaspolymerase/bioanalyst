"""Where agent runs spend their turns and time, and what v1.6's loop changes would save (eval/AGENT-DIAGNOSIS-2.md).

Reads run folders (meta.json, trajectory.jsonl, sheet.md) and, per run: why it stopped, turns and seconds per phase
(setup, QC, compute, outputs, wrap-up, lookups, replies with no tool call), the model's share of the time, when the
sheet's outputs were first all written, what came after, cut-off replies, repeated failing calls, and calls repeated
with the same arguments AND the same result. Then estimates, from the recorded runs (no model), what each v1.6 change
would have saved; an estimate assumes the model follows the harness's note within a few turns, which needs the model to
confirm (the development check).

    .venv/bin/python eval/agent_waste.py --out OUT.json RUN_DIR [RUN_DIR ...]
"""

import argparse
import collections
import hashlib
import json
import re
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from benchanalyst.outputs_check import required_outputs  # noqa: E402

LOOKUP = {"list_artifacts", "list_files", "read_file", "flow_tree"}
WALL_S = 45 * 60                      # the evaluation's time limit (AgentConfig.max_wall_s)
WRAPUP = {"verify", "acknowledge", "finish", "exclude_samples"}


def phase(name):
    n = name.lower()
    if n in WRAPUP:
        return "wrapup"
    if "write" in n:
        return "outputs"
    if n in ("list_files", "read_file", "flow_declare_panel", "record_conditions") or n.endswith(("_load",
                                                                                                   "_load_kinetic")):
        return "setup"
    if n in LOOKUP:
        return "lookup"
    if "qc" in n or (n.endswith("_summary") and "summarize" not in n):
        return "qc"
    return "compute"


PRIO = ["none", "lookup", "setup", "qc", "compute", "outputs", "wrapup"]


def resolve_key(k, keys):
    """tools._resolve_key on a recorded key list."""
    k = str(k or "").strip().strip("`")
    if k in keys:
        return k
    if k + ":" in keys:
        return k + ":"
    code, _, samples = k.partition(":")
    want = {s.strip() for s in samples.split(",") if s.strip()}
    same = [x for x in keys if x.split(":", 1)[0] == code]
    hit = [x for x in same if {s for s in x.split(":", 1)[1].split(",") if s} == want] if want else []
    if len(hit) == 1:
        return hit[0]
    return same[0] if not want and len(same) == 1 else None


def load_turns(d):
    recs = [json.loads(line) for line in (d / "trajectory.jsonl").open()]
    start = next((r["t"] for r in recs if r.get("event") == "start"), recs[0]["t"])
    turns, prev, cur = [], start, None
    for r in recs:
        ev = r.get("event")
        if ev == "assistant":
            cur = {"turn": r["turn"], "model_s": r["t"] - prev, "tool_s": 0.0, "finish_reason": r.get("finish_reason"),
                   "pending": [(c["function"]["name"], c["function"]["arguments"]) for c in r.get("tool_calls") or []],
                   "calls": []}
            turns.append(cur)
            prev = r["t"]
        elif ev == "tool" and cur is not None:
            args = ""
            for i, (n, a) in enumerate(cur["pending"]):
                if n == r["name"]:
                    args = a
                    cur["pending"].pop(i)
                    break
            cur["tool_s"] += r["t"] - prev
            prev = r["t"]
            cur["calls"].append({"name": r["name"], "args": args or "", "err": bool(r.get("is_error")),
                                 "result": r.get("result", "")})
    return turns


def analyze(d):
    d = Path(d)
    meta = json.loads((d / "meta.json").read_text())
    sheet = (d / "sheet.md").read_text() if (d / "sheet.md").exists() else ""
    want = list(required_outputs(sheet))
    turns = load_turns(d)
    secs = [t["model_s"] + t["tool_s"] for t in turns]
    med = statistics.median(secs) if secs else 0.0
    phases = collections.defaultdict(lambda: [0, 0.0])
    first_write, fails, seen = {}, collections.Counter(), {}
    redundant, red_turns = 0, set()
    streak = since = 0
    stall_turn = None
    trunc_streaks, cur_streak = [], []
    read_out_fail = ack_fixable = ack_err = ack_then_finish = refusal_runs = 0
    refusals = []
    for i, t in enumerate(turns):
        ph = [phase(c["name"]) for c in t["calls"]] or ["none"]
        p = max(ph, key=PRIO.index)
        phases[p][0] += 1
        phases[p][1] += secs[i]
        if not t["calls"]:
            cur_streak.append((t["finish_reason"] == "length", secs[i]))
        else:
            if cur_streak:
                trunc_streaks.append(cur_streak)
            cur_streak = []
        new = counted = 0
        for c in t["calls"]:
            if c["err"]:
                fails[(c["name"], c["args"])] += 1
                if c["name"] == "read_file" and re.search(r"\.(csv|tsv)\b", c["args"]) and "no file" in c["result"]:
                    read_out_fail += 1
                if c["name"] == "acknowledge":
                    ack_err += 1
                    m = re.search(r"keys: (\[.*\])", c["result"])
                    try:
                        keys = json.loads(m.group(1).replace("'", '"')) if m else []
                        a = json.loads(c["args"] or "{}")
                        todo = list(a.get("items") or []) + ([{"key": a["key"]}] if a.get("key") else [])
                        if todo and all(resolve_key(x.get("key"), keys) for x in todo if isinstance(x, dict)):
                            ack_fixable += 1
                    except (json.JSONDecodeError, AttributeError, TypeError):
                        pass
                if c["name"] == "finish":
                    r = c["result"]
                    kind = ("citation" if "citation checker" in r else "findings" if "open findings" in r else
                            "outputs" if "outputs that are missing" in r else "critic" if "reviewer" in r else "other")
                    refusals.append((t["turn"], kind))
            elif c["name"] != "finish":
                sig = c["name"] + "\x00" + c["args"] + "\x00" + hashlib.sha1(c["result"].encode()).hexdigest()
                cnt = c["name"] not in LOOKUP
                counted += cnt
                if sig in seen:
                    redundant += cnt
                    since += cnt
                    if cnt:
                        red_turns.add(t["turn"])
                else:
                    seen[sig] = t["turn"]
                    new += cnt
                m = re.search(r'"wrote": "([^"]+)"', c["result"])
                if m and "write" in c["name"]:
                    first_write.setdefault(m.group(1), t["turn"])
        streak = streak + 1 if counted and not new else 0
        if stall_turn is None and (streak >= 3 or since >= 8):
            stall_turn = t["turn"]
        names = [c["name"] for c in t["calls"]]
        if names and set(names) <= {"acknowledge", "verify"} and i + 1 < len(turns) and \
                any(c["name"] == "finish" for c in turns[i + 1]["calls"]):
            ack_then_finish += 1
    if cur_streak:
        trunc_streaks.append(cur_streak)
    for a, b in zip(refusals, refusals[1:]):
        if b[0] - a[0] <= 3 and a[1] != b[1]:
            refusal_runs += 1
    done = max((first_write.get(w, 10 ** 6) for w in want), default=None) if want else None
    done = None if done == 10 ** 6 else done
    after = [i for i, t in enumerate(turns) if done and t["turn"] > done]
    # cut-off replies: v1.6 retries the next request with thinking off. A streak of k cut-off replies becomes one cut-off
    # reply and one short no-think reply; a run that v1.5 stopped after 3 replies with no tool call continues.
    trunc = [s for st in trunc_streaks for (tr, s) in st if tr]
    saved_trunc_s = sum(sum(s for tr, s in st[1:] if tr) - (med if len(st) > 1 else 0) for st in trunc_streaks
                        if any(tr for tr, _ in st))
    ended_by_trunc = meta.get("reason") == "no_tool_calls" and bool(trunc_streaks) and any(tr for tr, _ in
                                                                                        trunc_streaks[-1])
    time_note_turn = None             # the turn v1.6's time note (20 turns left at the recent pace) would come before
    if meta.get("reason") == "time_limit":
        el = 0.0
        for i, t in enumerate(turns):
            if i >= 3 and (WALL_S - el) / max(statistics.median(secs[max(0, i - 6):i]), 1e-3) <= 20:
                time_note_turn = t["turn"]
                break
            el += secs[i]
    return {
        "run": str(d), "reason": meta.get("reason"), "finished": bool(meta.get("finished")),
        "turns": meta.get("turns"), "wall_s": meta.get("wall_s"),
        "model_share": round(sum(t["model_s"] for t in turns) / max(sum(secs), 1e-9), 3),
        "median_turn_s": round(med, 1),
        "phases": {k: {"turns": v[0], "s": round(v[1])} for k, v in phases.items()},
        "outputs_wanted": want, "outputs_written_turn": done,
        "after_outputs": {"turns": len(after), "s": round(sum(secs[i] for i in after))},
        "truncated": len(trunc), "truncated_s": round(sum(trunc)), "ended_by_truncation": ended_by_trunc,
        "saved_s_no_think": round(max(saved_trunc_s, 0)),
        "repeated_failing": {f"{n}:{a[:70]}": k for (n, a), k in fails.items() if k >= 2},
        "repeated_failing_extra": sum(k - 1 for k in fails.values() if k >= 2),
        "same_call_same_result": redundant, "same_result_turns": len(red_turns),
        "stall_note_turn": stall_turn,
        "turns_after_stall_note": (meta.get("turns") - stall_turn) if stall_turn else 0,
        "read_output_failures": read_out_fail, "acknowledge_errors": ack_err, "acknowledge_errors_resolved": ack_fixable,
        "acknowledge_then_finish": ack_then_finish, "finish_refusals": len(refusals),
        "refusals_of_another_kind_within_3_turns": refusal_runs,
        "time_note_turn": time_note_turn,
    }


def summarize(rows):
    out = {}
    by = collections.defaultdict(list)
    for r in rows:
        parts = Path(r["run"]).parts
        by[f"{parts[-3]}/{parts[-2]}"].append(r)
    for k, rs in sorted(by.items()):
        n = len(rs)
        un = [r for r in rs if not r["finished"]]
        out[k] = {
            "runs": n, "finished": sum(r["finished"] for r in rs),
            "stopped": dict(collections.Counter(r["reason"] for r in un)),
            "unfinished_with_outputs_written": sum(1 for r in un if r["outputs_written_turn"]),
            "unfinished_turns_after_outputs": sum(r["after_outputs"]["turns"] for r in un),
            "unfinished_s_after_outputs": sum(r["after_outputs"]["s"] for r in un),
            "model_share": round(statistics.mean(r["model_share"] for r in rs), 3),
            "median_turn_s": round(statistics.median(r["median_turn_s"] for r in rs), 1),
            "same_call_same_result_per_run": {"unfinished": round(statistics.mean([r["same_result_turns"] for r in un]),
                                                                  1) if un else None,
                                              "finished": round(statistics.mean([r["same_result_turns"] for r in rs
                                                                                 if r["finished"]]), 1)
                                              if any(r["finished"] for r in rs) else None},
            "unfinished_stall_note_fired": sum(1 for r in un if r["stall_note_turn"]),
            "unfinished_turns_after_stall_note": sum(r["turns_after_stall_note"] for r in un),
            "finished_turns_after_stall_note": sum(r["turns_after_stall_note"] for r in rs if r["finished"]),
            "truncated": sum(r["truncated"] for r in rs), "truncated_s": sum(r["truncated_s"] for r in rs),
            "ended_by_truncation": sum(r["ended_by_truncation"] for r in rs),
            "saved_s_no_think": sum(r["saved_s_no_think"] for r in rs),
            "read_output_failures": sum(r["read_output_failures"] for r in rs),
            "acknowledge_errors": sum(r["acknowledge_errors"] for r in rs),
            "acknowledge_errors_resolved": sum(r["acknowledge_errors_resolved"] for r in rs),
            "acknowledge_then_finish": sum(r["acknowledge_then_finish"] for r in rs),
            "finish_refusals": sum(r["finish_refusals"] for r in rs),
            "refusals_mergeable": sum(r["refusals_of_another_kind_within_3_turns"] for r in rs),
            "repeated_failing_extra": sum(r["repeated_failing_extra"] for r in rs),
            "time_limit_runs_time_note_turn": [r["time_note_turn"] for r in un if r["reason"] == "time_limit"],
        }
        a = out[k]
        a["saved_turns_per_run_finished_runs"] = round(
            (a["read_output_failures"] + a["acknowledge_errors_resolved"] + a["acknowledge_then_finish"]
             + a["refusals_mergeable"]) / n, 2)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("runs", nargs="+")
    args = ap.parse_args()
    rows = [analyze(d) for d in args.runs if (Path(d) / "meta.json").exists() and (Path(d) / "trajectory.jsonl").exists()]
    res = {"runs": rows, "summary": summarize(rows)}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res["summary"], indent=1))


if __name__ == "__main__":
    main()
