"""Seal export (anchor.py): at finish the run's signed record is copied to the folders and git repositories the lab
setting integrity.seal_export names; a failed copy is a warn finding, never a failed run; and the audit fails a run
that was rewritten and signed again on this computer once it no longer matches its exported copy."""

import json
import os
import shutil
import subprocess

import pytest

from benchanalyst import anchor, audit, cli, trace
from benchanalyst import settings as sett
from benchanalyst import settings_layout
from benchanalyst import tools as T

REPORT = ("Mean OD was higher in group B than in group A (difference [[stats/ab/difference]], 95% CI "
          "[[stats/ab/ci_low]] to [[stats/ab/ci_high]]; Welch t-test p = [[stats/ab/p]]).")


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def _git_repo(path):
    path.mkdir(parents=True)
    _git(path, "init", "-q")
    return path


def finished_run(data, out):
    """A synthetic ELISA plate analysed through the real harness up to finish (anchored and exported at finish)."""
    from benchanalyst.synth_elisa import make_plate
    make_plate(data, seed=3, dilution=2)
    ws = T.Workspace(data, out)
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
    for _ in range(4):
        res = json.loads(run("verify", {}))
        for f in res.get("open_findings", []):
            run("acknowledge", {"key": f["key"], "handling": "reported with a caveat"})
    txt, err = T.execute(ws, "finish", {"report": REPORT})
    if err:                                   # a checker asked for a change once: the same report is then accepted
        txt, err = T.execute(ws, "finish", {"report": REPORT})
    assert not err, txt
    return ws


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("BIOANALYST_HOME", str(h))
    return h


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    """A home with a folder and a git repository as destinations, and a run finished there."""
    base = tmp_path_factory.mktemp("seal")
    home, folder, repo = base / "home", base / "shared", _git_repo(base / "seals")
    home.mkdir()
    folder.mkdir()
    old = os.environ.get("BIOANALYST_HOME")
    os.environ["BIOANALYST_HOME"] = str(home)
    try:
        anchor.add_destination(folder)
        anchor.add_destination(repo)
        ws = finished_run(base / "data", base / "run")
    finally:
        os.environ["BIOANALYST_HOME"] = old
    return {"base": base, "home": home, "folder": folder, "repo": repo, "data": base / "data", "run": ws.out_dir}


def _audit(run, data, home, **kw):
    return audit.audit(run, data, write=False, home=home, **kw)


def _anchor_texts(res, level):
    return [r["text"] for r in res["reasons"] if r["check"] == "anchor" and r["level"] == level]


# ------------------------------------------------------------------ the setting and the CLI
def test_setting_and_layout(home):
    assert sett.coerce("integrity.seal_export", " /a ; /b ") == "/a ; /b"
    assert settings_layout.layout()["rows"]["integrity.seal_export"]["category"] == "lab"
    sett.save(home / "settings.json", {"integrity.seal_export": "/srv/seals;/mnt/drive/seals", "scrna.n_hvg": 3000})
    assert anchor.export_destinations(home) == ["/srv/seals", "/mnt/drive/seals"]
    # adding through anchor keeps the lab's other settings
    d = home / "x"
    d.mkdir()
    anchor.add_destination(d, home)
    assert sett.load(home / "settings.json")["scrna.n_hvg"] == 3000
    assert anchor.export_destinations(home)[-1] == str(d.resolve())


def test_cli_seal_export(home, tmp_path, capsys):
    d = tmp_path / "drive"
    d.mkdir()
    repo = _git_repo(tmp_path / "repo")
    assert cli.main(["seal-export", "--list"]) == 0
    assert "No seal export" in capsys.readouterr().out
    assert cli.main(["seal-export", "--add", str(d)]) == 0
    assert cli.main(["seal-export", "--add", str(repo)]) == 0
    out = capsys.readouterr().out
    assert f"{d.resolve()}  (folder)" in out and f"{repo.resolve()}  (git)" in out
    assert cli.main(["seal-export", "--add", str(tmp_path / "missing")]) == 2
    assert "not a folder" in capsys.readouterr().out
    assert cli.main(["seal-export", "--remove", str(d)]) == 0
    assert anchor.export_destinations() == [str(repo.resolve())]


# ------------------------------------------------------------------ export at finish
def test_record_exported_to_folder_and_git_at_finish(exported):
    run, folder, repo = exported["run"], exported["folder"], exported["repo"]
    rec = json.loads((run / anchor.RUN_ANCHOR).read_text())
    assert [x["ok"] for x in rec["exports"]] == [True, True], rec["exports"]
    assert rec["exports"][1]["kind"] == "git" and rec["exports"][1]["commit"]
    lines = [json.loads(x) for x in (folder / anchor.EXPORT_FILE).read_text().splitlines()]
    assert len(lines) == 1 and lines[0]["run_id"] == rec["run_id"] and lines[0]["signature"] == rec["signature"]
    assert (exported["home"] / anchor.KEY).read_text().strip() not in (folder / anchor.EXPORT_FILE).read_text()
    assert _git(repo, "log", "--format=%s").strip() == f"BioAnalyst seal of run {rec['run_id']}"
    assert _git(repo, "status", "--porcelain").strip() == ""            # committed, nothing left over
    assert not _git(repo, "remote").strip()                             # never pushed anywhere
    assert "A copy of the signed record was kept in" in (run / "report.md").read_text()
    findings = json.loads((run / "findings.json").read_text())
    assert not [f for f in findings if f["code"] == "anchor.export_failed"]
    res = _audit(run, exported["data"], exported["home"])
    notes = [r["text"] for r in res["reasons"] if r["check"] == "anchor" and r["level"] == "note"]
    assert sum("matches the exported copy" in t for t in notes) == 2, res["reasons"]
    assert not _anchor_texts(res, "FAIL") and not _anchor_texts(res, "REVIEW"), res["reasons"]
    assert {x["status"] for x in res["anchor"]["exports"]} == {"matches"}


def _isolated(exported, tmp_path):
    """Copies of the run, the home and both destinations (with the settings pointing to the copies)."""
    run = shutil.copytree(exported["run"], tmp_path / "run")
    home = shutil.copytree(exported["home"], tmp_path / "home")
    folder = shutil.copytree(exported["folder"], tmp_path / "shared")
    repo = shutil.copytree(exported["repo"], tmp_path / "seals")
    (home / "settings.json").write_text(json.dumps({anchor.EXPORT_SETTING: f"{folder}\n{repo}"}))
    rec = json.loads((run / anchor.RUN_ANCHOR).read_text())
    rec["exports"] = [{**rec["exports"][0], "dest": str(folder)}, {**rec["exports"][1], "dest": str(repo)}]
    (run / anchor.RUN_ANCHOR).write_text(json.dumps(rec))
    return run, home, folder, repo


def _rewrite_ledger(run, aid, value):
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


def test_resigned_run_fails_against_exported_copy(exported, tmp_path):
    run, home, folder, repo = _isolated(exported, tmp_path)
    _rewrite_ledger(run, "stats/ab/p", 0.001)
    # someone with write access to the run and the BioAnalyst folder re-signs it, with the export switched off
    (home / "settings.json").write_text("{}")
    anchor.anchor_run(run, home)
    (home / "settings.json").write_text(json.dumps({anchor.EXPORT_SETTING: f"{folder}\n{repo}"}))
    res = _audit(run, exported["data"], home)
    fails = _anchor_texts(res, "FAIL")
    assert res["verdict"] == "FAIL" and any("seal differs from the exported copy" in t for t in fails), res["reasons"]
    assert not any("signature does not match" in t or "ledger head not the one" in t for t in fails)
    # without the exported copies the re-signed run would pass the anchor checks
    (home / "settings.json").write_text("{}")
    rec = json.loads((run / anchor.RUN_ANCHOR).read_text())
    rec.pop("exports", None)
    (run / anchor.RUN_ANCHOR).write_text(json.dumps(rec))
    assert not _anchor_texts(_audit(run, exported["data"], home), "FAIL")
    # an exported log given to the audit (--anchor FOLDER) catches it again
    res = _audit(run, exported["data"], home, anchor_logs=[str(repo)])
    assert any("seal differs from the exported copy" in t for t in _anchor_texts(res, "FAIL"))


def test_resigned_with_export_on_still_fails(exported, tmp_path):
    """Re-signing through the app with the export on adds a second exported seal; the first one no longer describes
    the ledger, so the audit fails."""
    run, home, folder, repo = _isolated(exported, tmp_path)
    _rewrite_ledger(run, "stats/ab/p", 0.001)
    rec = anchor.anchor_run(run, home)
    assert all(x["ok"] for x in rec["exports"])
    res = _audit(run, exported["data"], home)
    fails = _anchor_texts(res, "FAIL")
    assert any("the ledger is not the one sealed at" in t for t in fails), res["reasons"]
    # a run finished again without any rewrite (the ledger only grew) stays consistent with both seals
    run2, home2, folder2, repo2 = _isolated(exported, tmp_path / "b")
    anchor.anchor_run(run2, home2)
    res = _audit(run2, exported["data"], home2)
    assert not _anchor_texts(res, "FAIL"), res["reasons"]
    assert any("2 seals of this run" in t for t in _anchor_texts(res, "note"))


def test_line_removed_from_exported_folder_is_review(exported, tmp_path):
    run, home, folder, repo = _isolated(exported, tmp_path)
    (folder / anchor.EXPORT_FILE).write_text("")
    res = _audit(run, exported["data"], home)
    assert any("not in the exported log" in t and "lines were removed" in t for t in _anchor_texts(res, "REVIEW"))
    # in git the committed copy is still read when the working copy loses the line
    (repo / anchor.EXPORT_FILE).write_text("")
    res = _audit(run, exported["data"], home)
    assert any(x["dest"] == str(repo) and x["status"] == "matches" for x in res["anchor"]["exports"])


def test_cli_audit_anchor_accepts_an_exported_log(exported, tmp_path, capsys):
    run, home, folder, repo = _isolated(exported, tmp_path)
    (home / "settings.json").write_text("{}")
    code = cli.main(["audit", str(run), "--data", str(exported["data"]), "--home", str(home), "--anchor", str(folder),
                     "--json"])
    out = json.loads(capsys.readouterr().out)
    assert code in (0, 1) and any(x["status"] == "matches" for x in out["anchor"]["exports"])
    lines = (folder / anchor.EXPORT_FILE).read_text().splitlines()
    e = json.loads(lines[0])
    e["ledger_head"] = "0" * 64
    tampered = tmp_path / "kept.jsonl"
    tampered.write_text(json.dumps(e) + "\n")
    assert cli.main(["audit", str(run), "--data", str(exported["data"]), "--home", str(home), "--anchor",
                     str(tampered)]) == 2
    txt = capsys.readouterr().out
    assert "seal differs from the exported copy" in txt, txt


# ------------------------------------------------------------------ failures never fail the run
def test_failed_export_is_a_warn_finding(home, tmp_path):
    gone = tmp_path / "gone"
    gone.mkdir()
    repo = _git_repo(tmp_path / "hooked")
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    anchor.add_destination(gone)
    anchor.add_destination(repo)
    gone.rmdir()                                  # e.g. a network drive not mounted at finish
    ws = finished_run(tmp_path / "data", tmp_path / "run")
    rec = json.loads((ws.out_dir / anchor.RUN_ANCHOR).read_text())
    errs = {x["dest"]: x for x in rec["exports"]}
    assert not errs[str(gone.resolve())]["ok"] and "does not exist" in errs[str(gone.resolve())]["error"]
    assert not errs[str(repo.resolve())]["ok"] and "git commit failed" in errs[str(repo.resolve())]["error"]
    assert ws.finished_report and (ws.out_dir / "report.md").exists()
    f = [x for x in json.loads((ws.out_dir / "findings.json").read_text()) if x["code"] == "anchor.export_failed"]
    assert len(f) == 1 and f[0]["severity"] == "warn" and str(gone.resolve()) in f[0]["message"]
    assert "could not be copied" in (ws.out_dir / "report.md").read_text()


def test_export_record_never_raises(home, tmp_path):
    f = tmp_path / "file.txt"
    f.write_text("x")
    res = anchor.export_record({"run_id": "r", "signature": "s"}, home, dests=[str(f), str(tmp_path / "nope")])
    assert [x["ok"] for x in res] == [False, False]
