"""Anchoring a finished run outside its folder (anchor.py) and the model-free replay of group statistics
(study_replay.py): a consistent rewrite of the whole ledger fails the audit, a forged anchor fails its signature, and
compare_groups results replay to `verified` (or `mismatch` when a stored statistic was tampered with)."""

import inspect
import json
import os
import shutil
import stat

import pandas as pd
import pytest

from benchanalyst import anchor, audit, cli, study_replay, trace
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore

REPORT = ("Mean OD was higher in group B than in group A (difference [[stats/ab/difference]], 95% CI "
          "[[stats/ab/ci_low]] to [[stats/ab/ci_high]]; Welch t-test p = [[stats/ab/p]]).")


@pytest.fixture(scope="module")
def stats_run(tmp_path_factory):
    """An ELISA plate analysed through the real harness, with conditions, a group test and a summary file."""
    from benchanalyst.synth_elisa import make_plate
    base = tmp_path_factory.mktemp("anchor")
    data = base / "data"
    make_plate(data, seed=3, dilution=2)
    ws = T.Workspace(data, base / "run")
    trace.write_input_manifest(ws.data_dir, ws.out_dir)

    def run(name, args):
        txt, err = T.execute(ws, name, args)
        assert not err, txt
        return txt
    run("elisa_analyze", {"plate_file": "plate.csv", "layout_file": "layout.csv", "standards_file": "standards.csv",
                          "dilution": 2, "name": "plate"})
    samples = sorted({r["sample"] for r in ws.plates["plate"].result["samples"]})
    run("record_conditions", {"conditions": {s: {"group": "A" if int(s[1:]) % 2 else "B"} for s in samples}})
    run("compare_groups", {"name": "ab", "value_id": "elisa/plate/{sample}/od_mean", "group_field": "group",
                           "design": "two_group", "order": ["A", "B"]})
    run("write_values_csv", {"filename": "summary.csv", "rows": [
        {"contrast": "B - A", "difference": "[[stats/ab/difference]]", "ci_low": "[[stats/ab/ci_low]]",
         "ci_high": "[[stats/ab/ci_high]]", "p": "[[stats/ab/p]]"}]})
    run("verify", {})
    for _ in range(3):
        res = json.loads(run("verify", {}))
        for f in res.get("open_findings", []):
            run("acknowledge", {"key": f["key"], "handling": "reported with a caveat"})
    txt, err = T.execute(ws, "finish", {"report": REPORT})
    if err:                                   # a checker asked for a change once: the same report is then accepted
        txt, err = T.execute(ws, "finish", {"report": REPORT})
    assert not err, txt
    return data, ws.out_dir


def _copy(src, dst):
    shutil.copytree(src, dst)
    return dst


def _home():
    return anchor.home_dir()


def _rewrite_ledger(run, aid, value):
    """Change one stored number in artifacts.json and rewrite the whole ledger consistently (every hash recomputed),
    as someone with write access to the folder could."""
    data = json.loads((run / "artifacts.json").read_text())
    next(d for d in data if d["id"] == aid)["value"] = value
    (run / "artifacts.json").write_text(json.dumps(data))
    entries, _ = trace.read_jsonl(run / trace.LEDGER)
    prev, lines = "", []
    for e in entries:
        if e["id"] == aid:
            e["value"] = value
        e["prev"] = prev
        e["hash"] = trace.entry_hash(e)
        prev = e["hash"]
        lines.append(json.dumps(e))
    (run / trace.LEDGER).write_text("\n".join(lines) + "\n")
    return prev


# ------------------------------------------------------------------ the anchor
def test_anchor_written_at_finish(stats_run):
    data, run = stats_run
    rec = json.loads((run / anchor.RUN_ANCHOR).read_text())
    n, head = trace.ledger_head(run)
    assert rec["ledger_head"] == head and rec["ledger_entries"] == n and rec["signature"]
    assert rec["inputs_sha256"] == trace.sha256_file(run / trace.INPUTS)
    home = _home()
    log, _ = trace.read_jsonl(home / anchor.ANCHORS)
    mine = [e for e in log if e["run_id"] == rec["run_id"]]
    assert mine and mine[-1]["hash"] == rec["anchor_hash"] and not trace.check_chain(log)[0]
    key = home / anchor.KEY
    assert stat.S_IMODE(os.stat(key).st_mode) == 0o600
    assert key.read_text().strip() not in "".join(p.read_text(errors="replace") for p in run.glob("*.json*"))
    assert "anchors.jsonl" in (run / "report.md").read_text()
    res = audit.audit(run, data, write=False)
    assert res["anchor"].get("signature_ok") and not [r for r in res["reasons"] if r["check"] == "anchor"
                                                      and r["level"] != "note"], res["reasons"]


def test_consistent_ledger_rewrite_fails(stats_run, tmp_path):
    data, run = stats_run
    run = _copy(run, tmp_path / "run")
    _rewrite_ledger(run, "stats/ab/p", 0.001)
    led = trace.check_ledger(run)
    assert not led["broken"] and not led["edited"]          # the ledger alone cannot see it
    res = audit.audit(run, data, write=False)
    assert res["verdict"] == "FAIL"
    assert any(r["check"] == "anchor" and "ledger head not the one anchored at finish" in r["text"]
               for r in res["reasons"] if r["level"] == "FAIL")


def test_forged_anchor_fails_signature(stats_run, tmp_path):
    data, run = stats_run
    run = _copy(run, tmp_path / "run")
    home = _copy(_home(), tmp_path / "home")
    head = _rewrite_ledger(run, "stats/ab/p", 0.001)
    # the forger also updates anchor.json and the anchors log entry, chain included, but cannot sign without the key
    rec = json.loads((run / anchor.RUN_ANCHOR).read_text())
    rec["ledger_head"] = head
    entries, _ = trace.read_jsonl(home / anchor.ANCHORS)
    prev, lines = "", []
    for e in entries:
        if e["run_id"] == rec["run_id"]:
            e["ledger_head"] = head
        e["prev"] = prev
        e["hash"] = trace.entry_hash(e)
        prev = e["hash"]
        lines.append(json.dumps(e))
        if e["run_id"] == rec["run_id"]:
            rec["anchor_hash"] = e["hash"]
    (home / anchor.ANCHORS).write_text("\n".join(lines) + "\n")
    (run / anchor.RUN_ANCHOR).write_text(json.dumps(rec))
    res = audit.audit(run, data, write=False, home=home)
    fails = [r["text"] for r in res["reasons"] if r["level"] == "FAIL" and r["check"] == "anchor"]
    assert res["verdict"] == "FAIL" and any("signature does not match" in t for t in fails), res["reasons"]
    assert not any("ledger head" in t for t in fails)


def test_anchor_on_another_installation_and_missing_anchor(stats_run, tmp_path):
    data, run = stats_run
    other = tmp_path / "other_home"
    other.mkdir()
    res = audit.audit(run, data, write=False, home=other)
    mine = [r for r in res["reasons"] if r["check"] == "anchor"]
    assert mine and all(r["level"] == "note" for r in mine)
    assert any("signing key is not on this computer" in r["text"] for r in mine)
    # a run with no anchor: REVIEW
    run2 = _copy(run, tmp_path / "run2")
    (run2 / anchor.RUN_ANCHOR).unlink()
    res = audit.audit(run2, data, write=False)
    assert any(r["check"] == "anchor" and r["level"] == "REVIEW" for r in res["reasons"])
    # a record forged on this installation but absent from its log: FAIL
    run3 = _copy(run, tmp_path / "run3")
    rec = json.loads((run3 / anchor.RUN_ANCHOR).read_text())
    rec["run_id"], rec["anchor_hash"] = "0" * 32, "f" * 64
    (run3 / anchor.RUN_ANCHOR).write_text(json.dumps(rec))
    res = audit.audit(run3, data, write=False)
    assert any(r["check"] == "anchor" and r["level"] == "FAIL" and "not in the installation's anchors log" in r["text"]
               for r in res["reasons"])


def test_export_anchor_and_check_against_it(stats_run, tmp_path, capsys):
    data, run = stats_run
    assert cli.main(["audit", "--export-anchor", str(run)]) == 0
    rec = json.loads(capsys.readouterr().out)
    assert rec["ledger_head"] and rec["signature"] and "anchors_log" not in rec
    kept = tmp_path / "kept.json"
    kept.write_text(json.dumps(rec))
    res = audit.audit(run, data, write=False, anchor_record=json.loads(kept.read_text()))
    assert any("matches the exported anchor record" in r["text"] for r in res["reasons"])
    rec["ledger_head"] = "0" * 64
    res = audit.audit(run, data, write=False, anchor_record=rec)
    assert any(r["level"] == "FAIL" and "exported anchor record" in r["text"] for r in res["reasons"])


# ------------------------------------------------------------------ replay of group statistics
def test_study_calls_recorded_with_every_argument(stats_run):
    data, run = stats_run
    rec = json.loads((run / "recipe.json").read_text())
    calls = rec[study_replay.RECIPE_KEY]
    assert [c["tool"] for c in calls] == ["record_conditions", "compare_groups"]
    params = set(inspect.signature(T.TOOLS["compare_groups"]["fn"]).parameters) - {"ws"}
    cg = calls[1]
    assert set(cg["args"]) == params and cg["args"]["order"] == ["A", "B"]
    assert cg["conditions"] and cg["reads"] and all(v.endswith("/od_mean") for v in cg["reads"].values())


def test_replayed_compare_groups_is_verified(stats_run):
    data, run = stats_run
    res = audit.audit(run, data, replay=True, timeout=600, write=False)
    assert res["replay"]["ok"], res["replay"]
    assert res["replay"]["artifacts"]["mismatch"] == 0, res["replay"]["mismatch"]
    counts = res["cells"]["summary.csv"]["counts"]
    assert counts.get("verified") == 4 and "traced" not in counts, counts
    assert res["verdict"] == "PASS", res["reasons"]


def test_tampered_statistic_is_mismatch(stats_run, tmp_path):
    data, run = stats_run
    run = _copy(run, tmp_path / "run")
    store = ArtifactStore.load(run)
    fake = round(store.get("stats/ab/difference").value * 1.5, 6)
    d = json.loads((run / "artifacts.json").read_text())
    next(x for x in d if x["id"] == "stats/ab/difference")["value"] = fake
    (run / "artifacts.json").write_text(json.dumps(d))
    out = pd.read_csv(run / "summary.csv")
    out.loc[0, "difference"] = fake
    out.to_csv(run / "summary.csv", index=False)
    res = audit.audit(run, data, replay=True, timeout=600, write=False)
    assert res["verdict"] == "FAIL"
    assert "stats/ab/difference" in {m["id"] for m in res["replay"]["mismatch"]}
    cells = res["cells"]["summary.csv"]
    assert cells["counts"].get("mismatch") == 1 and cells["mismatch"][0]["source"] == "stats/ab/difference"


def test_replay_leaves_out_a_test_whose_values_were_not_recomputed(tmp_path):
    st = ArtifactStore(tmp_path)
    calls = [{"tool": "compare_groups", "args": {"name": "x", "value_id": "m/{sample}", "group_field": "g",
                                                  "design": "two_group", "subject_field": None, "order": None},
              "conditions": {f"s{i}": {"g": "A" if i < 3 else "B"} for i in range(6)}, "excluded": {},
              "reads": {f"s{i}": f"m/s{i}" for i in range(6)}}]
    for i in range(5):                        # s5 was not recomputed
        st.number(f"m/s{i}", float(i))
    r = study_replay.replay(calls, tmp_path, st)
    assert not r[0]["ok"] and "m/s5" in r[0]["error"] and st.get("stats/x/p") is None
    st.number("m/s5", 5.0)
    st.number("m/s6", 9.0)                    # stored later than the test: left out, as it was then
    calls[0]["conditions"]["s6"] = {"g": "B"}
    r = study_replay.replay(calls, tmp_path, st)
    assert r[0]["ok"], r
    assert st.get("stats/x/n/B").value == 3


def _replay_and_compare(ws, tmp_path):
    """reproduce.py on a workspace's recorded steps: {artifact id: match | mismatch | not_replayed}."""
    import subprocess
    import sys
    T.export_reproduction(ws)
    out = tmp_path / "replayed"
    p = subprocess.run([sys.executable, str(ws.out_dir / "reproduce.py"), str(ws.data_dir), str(out),
                        "--allow-env-change"], capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "NOT replayed" not in p.stdout, p.stdout
    status, details = audit.compare_stores(ws.out_dir, ArtifactStore.load(ws.out_dir), out, ArtifactStore.load(out))
    return status, details


def test_multiplex_compare_groups_replays_with_correction(tmp_path):
    from benchanalyst.synth_multiplex import ANALYTES, make_plate
    d = tmp_path / "d"
    t = make_plate(d, seed=1, fmt="xponent")
    ws = T.Workspace(d, tmp_path / "run")
    ws.sheet_text = (d / "experiment.md").read_text()
    for name, args in (("multiplex_load", {"analytes": list(ANALYTES)}), ("multiplex_analyze", {}),
                       ("record_conditions", {"conditions": {s: {"group": v["group"]}
                                                             for s, v in t["samples"].items()}}),
                       ("multiplex_compare_groups", {"group_field": "group", "design": "two_group",
                                                     "order": ["control", "LPS"]})):
        txt, err = T.execute(ws, name, args)
        assert not err, txt
    calls = study_replay.calls(ws)
    assert [c["tool"] for c in calls] == ["record_conditions", "multiplex_compare_groups"]   # not the inner tests
    status, details = _replay_and_compare(ws, tmp_path)
    stats_ids = [k for k in status if k.startswith("stats/mplex_")]
    assert any(k.endswith("/p_adj") for k in stats_ids)
    assert stats_ids and all(status[k] == "match" for k in stats_ids), {k: status[k] for k in stats_ids
                                                                        if status[k] != "match"}


def test_ratio_test_replays(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    geno = ["+/+"] * 9 + ["+/-"] * 21 + ["-/-"] * 2
    pd.DataFrame({"pup": range(1, len(geno) + 1), "genotype": geno}).to_csv(d / "pups.csv", index=False)
    ws = T.Workspace(d, tmp_path / "run")
    ws.sheet_text = "Het x het cross; 32 pups genotyped at P10."
    (ws.out_dir / "sheet.md").write_text(ws.sheet_text)
    for args in ({"name": "pups", "expected": {"WT": 1, "Het": 2, "KO": 1},
                  "counts": {"file": "pups.csv", "column": "genotype", "map": {"+/+": "WT", "+/-": "Het", "-/-": "KO"}}},
                 {"name": "sheet", "expected": "1:1", "counts": {"m": 32, "f": "[[stats/ratio/pups/cat/Het/observed]]"}},
                 {"name": "typed", "expected": "1:1", "counts": {"m": 32, "f": 7}}):
        txt, err = T.execute(ws, "ratio_test", args)
        assert not err or "typed" in txt, txt
    # the refused call (a typed count the sheet does not write) is not recorded
    assert [c["args"]["name"] for c in study_replay.calls(ws)] == ["pups", "sheet"]
    status, _ = _replay_and_compare(ws, tmp_path)
    ids = [k for k in status if k.startswith("stats/ratio/")]
    assert {k.split("/")[2] for k in ids} == {"pups", "sheet"} and all(status[k] == "match" for k in ids)


def test_censored_compare_groups_replays_without_mismatch(tmp_path):
    """compare_groups with censored values (<LLOQ / >ULOQ) reads the limits from stored results, so the model-free
    replay recomputes the same statistics (verified, no mismatch) for both censored modes."""
    from benchanalyst.synth_elisa import make_plate
    data = tmp_path / "data"
    make_plate(data, seed=5, dilution=2)
    ws = T.Workspace(data, tmp_path / "run")
    trace.write_input_manifest(ws.data_dir, ws.out_dir)

    def run(name, args):
        txt, err = T.execute(ws, name, args)
        assert not err, txt
        return txt
    run("elisa_analyze", {"plate_file": "plate.csv", "layout_file": "layout.csv", "standards_file": "standards.csv",
                          "dilution": 2, "name": "plate"})
    rows = ws.plates["plate"].result["samples"]
    samples = sorted({r["sample"] for r in rows})
    statuses = {ws.store.get(f"elisa/plate/{s}/status").value for s in samples
                if ws.store.get(f"elisa/plate/{s}/status") is not None}
    run("record_conditions", {"conditions": {s: {"group": "A" if i % 2 else "B"} for i, s in enumerate(samples)}})
    for mode in ("rank", "half_lloq"):
        run("compare_groups", {"name": f"c_{mode}", "value_id": "elisa/plate/{sample}/conc", "group_field": "group",
                               "design": "two_group", "order": ["A", "B"], "censored": mode})
    status, details = _replay_and_compare(ws, tmp_path)
    stats_ids = {k: v for k, v in status.items() if k.startswith("stats/c_")}
    assert any(v == "match" for v in stats_ids.values()), stats_ids
    assert not [k for k, v in status.items() if v == "mismatch"], (statuses, details)
    assert any(s.startswith("<") or s.startswith(">") for s in statuses), statuses   # the plate has censored samples
