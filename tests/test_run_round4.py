"""eval/run_round4.py: the registered run order and layout, the usage cap, and re-running only usage-limit stops."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("run_round4", ROOT / "eval" / "run_round4.py")
rr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rr)


def test_names_are_fixed_by_rule():
    rows = [{"tissue": ["lung epithelium"]}, {"tissue": ["peripheral zone of prostate", "transition zone"]},
            {"tissue": []}, {}]
    assert rr.task_names(rows) == ["r4_01_lung_epithelium", "r4_02_peripheral_zone_of_prost", "r4_03_set",
                                   "r4_04_set"]


def test_order_alternates_arms_per_rep_and_set():
    got = [x for pair in rr.order(["a", "b"]) for x in pair]
    assert got[:6] == [("ba", "a", 1), ("cc", "a", 1), ("ba", "a", 2), ("cc", "a", 2), ("ba", "a", 3), ("cc", "a", 3)]
    assert got[6] == ("ba", "b", 1) and len(got) == 12
    assert all(len(p) == 2 for p in rr.order(["a", "b"]))


def test_layout_is_what_confirmatory_stats_reads(tmp_path):
    assert rr.run_dir(tmp_path, "ba", "r4_01_x", 2) == tmp_path / "ba" / "scrna" / "agent_r4_01_x_r2"
    assert rr.run_dir(tmp_path, "cc", "r4_01_x", 3) == tmp_path / "cc" / "scrna" / "claude_r4_01_x_r3"


def test_five_hour_reads_the_last_rate_limit_event():
    lines = [{"type": "system"},
             {"type": "rate_limit_event", "rate_limit_info": {"resetsAt": 100, "unifiedWindows": {
                 "five_hour": {"utilization": 0.17, "resetsAt": 100}}}},
             {"type": "rate_limit_event", "rate_limit_info": {"resetsAt": 100, "unifiedWindows": {
                 "five_hour": {"utilization": 0.18, "resetsAt": 100}}}}]
    assert rr.five_hour("\n".join(json.dumps(x) for x in lines) + "\nnot json") == (0.18, 100)
    assert rr.five_hour('{"type": "result"}') == (None, None)


def test_wait_for_room_waits_for_the_reset_and_gives_up_when_unreadable():
    reads = iter([(0.55, 1000), (0.02, 19000)])
    slept = []
    got = rr.wait_for_room(0.5, lambda m: None, read=lambda env: next(reads), sleep=slept.append, now=lambda: 400)
    assert got == 0.02 and slept == [720]                      # 600 s to the reset + 120 s
    slept.clear()
    assert rr.wait_for_room(0.5, lambda m: None, read=lambda env: (None, None), sleep=slept.append) is False
    assert slept == [60] * 4
    assert rr.wait_for_room(0.5, lambda m: None, read=lambda env: (0.0, 5)) == 0.0   # 0% still goes


def test_limit_detection(tmp_path):
    run = tmp_path / "r"
    run.mkdir()
    (run / "trajectory.jsonl").write_text(json.dumps({"type": "rate_limit_event"}) + "\n"
                                          + json.dumps({"type": "result", "is_error": False, "result": "done"}))
    assert not rr.cc_limited(run)                               # routine rate_limit_event lines do not count
    (run / "trajectory.jsonl").write_text(json.dumps({"type": "result", "is_error": True,
                                                      "result": "You've hit your 5-hour limit · resets 8pm"}))
    assert rr.cc_limited(run)
    (run / "trajectory.jsonl").write_text("")
    (run / "stderr.txt").write_text("API Error: usage limit reached")
    assert rr.cc_limited(run)
    assert rr.ba_limited("Traceback ...\nbenchanalyst.providers.CLIUsageLimit: claude -p: hit your limit")
    assert not rr.ba_limited("finished")


def fake_args(tmp_path, **kw):
    return SimpleNamespace(out=str(tmp_path / "out"), tasks=["s1", "s2"], reps=(1, 2), arms=("ba", "cc"),
                           cap=0.5, max_pairs=None, **kw)


def test_run_all_runs_pairs_resumes_and_reruns_only_limit_stops(tmp_path):
    calls, limit_once = [], {("cc", "s1", 2)}

    def runner(arm, task, rep, a, env):
        calls.append((arm, task, rep))
        run = rr.run_dir(a.out, arm, task, rep)
        run.mkdir(parents=True, exist_ok=True)
        status = "limit" if (arm, task, rep) in limit_once else ("error" if (arm, task, rep) == ("ba", "s2", 1) else "ok")
        limit_once.discard((arm, task, rep))
        return {"arm": arm, "task": task, "rep": rep, "run": str(run), "status": status, "wall_s": 1.0}

    a = fake_args(tmp_path)
    recs = rr.run_all(a, runner=runner, room=lambda cap: 0.1, log=lambda m: None)
    assert len(recs) == 9                                      # 8 runs + the one re-run after the limit stop
    assert calls.count(("cc", "s1", 2)) == 2 and calls.count(("ba", "s1", 2)) == 1
    assert calls[:2] in ([("ba", "s1", 1), ("cc", "s1", 1)], [("cc", "s1", 1), ("ba", "s1", 1)])
    aside = list((Path(a.out) / "infra_failed_limit" / "cc").iterdir())
    assert len(aside) == 1 and aside[0].name.startswith("claude_s1_r2.")
    assert all(json.loads(x)["window_before"] == 0.1 for x in (Path(a.out) / "runs.jsonl").read_text().splitlines())
    calls.clear()
    assert rr.run_all(a, runner=runner, room=lambda cap: 0.1, log=lambda m: None) == [] and calls == []   # an error is not re-run


def test_run_all_stops_when_usage_is_unreadable_and_at_max_pairs(tmp_path):
    runner = lambda *x: (_ for _ in ()).throw(AssertionError("must not run"))   # noqa: E731
    assert rr.run_all(fake_args(tmp_path), runner=runner, room=lambda cap: False, log=lambda m: None) == []
    seen = []

    def ok(arm, task, rep, a, env):
        seen.append((arm, task, rep))
        return {"arm": arm, "task": task, "rep": rep, "run": "x", "status": "ok", "wall_s": 1.0}
    a = fake_args(tmp_path / "b", )
    a.max_pairs = 1
    rr.run_all(a, runner=ok, room=lambda cap: 0.2, log=lambda m: None)
    assert sorted(seen) == [("ba", "s1", 1), ("cc", "s1", 1)]


def test_plan_and_names_command_line(tmp_path, capsys):
    rr.main(["plan", "--tasks", "s1", "--reps", "1,2"])
    assert capsys.readouterr().out.splitlines() == ["1 ba s1 r1  cc s1 r1", "2 ba s1 r2  cc s1 r2"]
    draw = tmp_path / "draw.jsonl"
    draw.write_text(json.dumps({"version_id": "v1", "tissue": ["liver"]}) + "\n")
    rr.main(["names", str(draw)])
    assert capsys.readouterr().out == "r4_01_liver v1\n"


def test_runner_script_flags_only_when_asked(tmp_path):
    """baselines/run_claude_code.sh with a fake `claude` on PATH: no CC_* is eval-v1.1's call; round 4 adds four flags."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    fake = bin_ / "claude"
    fake.write_text('#!/bin/sh\nif [ "$1" = "--version" ]; then echo "9.9.9 (Claude Code)"; exit 0; fi\n'
                    'for x in "$@"; do printf "%s\\n" "$x"; done > args.txt\n')
    fake.chmod(0o755)
    task = tmp_path / "task"
    task.mkdir()
    (task / "task.md").write_text("Do the task.")

    def call(extra):
        run = tmp_path / f"run{len(extra)}"
        env = {"PATH": f"{bin_}:/usr/bin:/bin", "HOME": str(tmp_path), **extra}
        subprocess.run(["sh", str(ROOT / "baselines" / "run_claude_code.sh"), str(task), str(run), str(tmp_path)],
                       env=env, check=True)
        return (run / "args.txt").read_text().splitlines(), run

    args, run = call({})
    assert "--model" not in args and "--setting-sources" not in args and "--effort" not in args
    assert args[args.index("--allowedTools") + 1] == "Bash,Read,Write,Edit,Glob,Grep"
    assert (run / "cli_version.txt").read_text().strip() == "9.9.9 (Claude Code)" and (run / "meta.json").exists()
    args, _ = call({"CC_MODEL": "claude-sonnet-5-5", "CC_EFFORT": "high", "CC_ISOLATED": "1"})
    assert args[args.index("--model") + 1] == "claude-sonnet-5-5" and args[args.index("--effort") + 1] == "high"
    assert args[args.index("--setting-sources") + 1] == ""
    assert args[args.index("--disallowedTools") + 1] == "WebSearch WebFetch"
    assert args[:4] == ["-p", "Do the task.", "", "The files are in the current directory."]   # task.md as written
