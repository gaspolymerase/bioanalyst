"""ba-native (native/, Rust) and its Python fallback (benchanalyst/native.py): the same answers either way, and the
library scan built on them (the same experiments as the os.walk scan it replaced, reusing unchanged folders).

The native cases skip when the binary is not built (cd native && cargo build --release)."""

import hashlib
import json
import os
import shutil
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from benchanalyst import detect, native
from benchanalyst import library as L
from benchanalyst.library import Library

BIN = native._REPO_BIN if native._REPO_BIN.is_file() else (os.environ.get("BIOANALYST_NATIVE") or None)
HAVE_BIN = bool(BIN) and BIN != "off" and Path(BIN).is_file()
MODES = ["python", pytest.param("native", marks=pytest.mark.skipif(not HAVE_BIN, reason="ba-native not built"))]


@pytest.fixture(params=MODES)
def mode(request, monkeypatch):
    monkeypatch.setenv("BIOANALYST_NATIVE", str(BIN) if request.param == "native" else "off")
    assert native.available() == (request.param == "native")
    return request.param


def _tree(root):
    """Hidden and skipped folders, a deep chain, symlinks to a folder, a file and nowhere, files of several sizes."""
    for d in ["a/x", "a/y", "b", ".hidden/in", "node_modules/pkg", "BenchAnalyst/runs", "deep/1/2/3/4/5/6/7/8",
              "Zed", "émigré"]:
        (root / d).mkdir(parents=True, exist_ok=True)
    for i, f in enumerate(["a/one.csv", "a/x/two.fcs", "b/.dot.csv", "b/readme.md", "deep/1/2/3/4/5/6/f.tif",
                           "deep/1/2/3/4/5/6/7/g.tif", "émigré/ü.txt", "top.txt"]):
        (root / f).write_bytes(b"x" * (i * 100 + 1))
    os.symlink(root / "a", root / "link_dir")
    os.symlink(root / "top.txt", root / "a" / "link_file.txt")
    os.symlink(root / "nowhere", root / "b" / "broken")
    return root


def _walk_reference(base, max_depth, max_dirs, skip):
    """Library.scan's os.walk before ba-native, kept as the specification: [(path, depth, files)], capped."""
    out, n = [], 0
    for dirpath, dirnames, _ in os.walk(base):
        depth = len(Path(dirpath).relative_to(base).parts)
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in skip)
        if depth >= max_depth:
            dirnames[:] = []
        n += 1
        if n > max_dirs:
            return out, True
        files = sorted((p.name, p.stat().st_size) for p in Path(dirpath).iterdir() if p.is_file())
        out.append((str(Path(dirpath)), depth, files))
    return out, False


def _shape(tree):
    return [(d["path"], d["depth"], sorted((f["name"], f["size"]) for f in d["files"])) for d in tree["dirs"]]


# ----------------------------------------------------------------- scan
def test_scan_matches_os_walk(mode, tmp_path):
    base = _tree(tmp_path / "root")
    for depth in (0, 1, 2, 6):
        ref, capped = _walk_reference(base, depth, 10 ** 6, L.SKIP_DIRS)
        got = native.scan_tree(base, depth, 10 ** 6, L.SKIP_DIRS)
        assert _shape(got) == ref and got["capped"] is capped is False
    n = len(_walk_reference(base, 6, 10 ** 6, L.SKIP_DIRS)[0])
    for cap in range(1, n + 2):            # the cap falls on the same folder as os.walk's
        ref, capped = _walk_reference(base, 6, cap, L.SKIP_DIRS)
        got = native.scan_tree(base, 6, cap, L.SKIP_DIRS)
        assert _shape(got) == ref and got["capped"] == capped == (cap < n)
    got = {d["rel"]: d for d in native.scan_tree(base, 6, 10 ** 6, L.SKIP_DIRS)["dirs"]}
    assert "link_dir" not in got and ".hidden" not in got and "node_modules" not in got
    assert "link_dir" in got["."]["subdirs"] and "node_modules" in got["."]["subdirs"]   # listed, not entered
    assert [f["name"] for f in got["a"]["files"]].count("link_file.txt") == 1           # a symlink to a file is one
    assert "broken" not in [f["name"] for f in got["b"]["files"]]
    assert ".dot.csv" in [f["name"] for f in got["b"]["files"]]                         # hidden files are listed
    assert got["deep/1/2/3/4/5"]["depth"] == 6 and "deep/1/2/3/4/5/6" not in got     # listed, not entered


@pytest.mark.skipif(not HAVE_BIN, reason="ba-native not built")
def test_native_scan_is_the_python_scan(tmp_path, monkeypatch):
    base = _tree(tmp_path / "root")
    monkeypatch.setenv("BIOANALYST_NATIVE", str(BIN))
    for depth, cap in ((6, 10 ** 6), (2, 5), (6, 3)):
        a = native.scan_tree(base, depth, cap, L.SKIP_DIRS)
        b = native._scan_py(str(base), depth, cap, set(L.SKIP_DIRS))
        # everything, mtimes to the last bit and files in directory order
        assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_scan_of_a_missing_folder_is_empty(mode, tmp_path):
    assert native.scan_tree(tmp_path / "nope", 6, 100) == {"dirs": [], "capped": False}


# ----------------------------------------------------------------- hash
def test_hash(mode, tmp_path):
    (tmp_path / "a").write_bytes(b"abc")
    want = hashlib.blake2b(b"abc").hexdigest()
    out = native.hash_files([tmp_path / "a", tmp_path / "missing"], algo="blake2b")["files"]
    assert out[0] == {"path": str(tmp_path / "a"), "size": 3, "hash": want, "algo": "blake2b"}
    assert set(out[1]) == {"path", "error"}
    default = native.hash_files([tmp_path / "a"])["files"][0]
    assert default["algo"] == ("blake3" if mode == "native" or native._blake3 else "blake2b")
    if default["algo"] == "blake3":
        assert default["hash"] == "6437b3ac38465133ffb63b75273a8db548c558465d79db03fd359c6cd5bd9d85"


# ----------------------------------------------------------- copy, undo
def _files(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_copy_then_undo_restores_exactly(mode, tmp_path):
    src = tmp_path / "drop"
    src.mkdir()
    rng = np.random.default_rng(0)
    big = rng.integers(0, 255, 3_000_000, dtype=np.uint8).tobytes()
    (src / "s1.fcs").write_bytes(big)
    (src / "notes.txt").write_text("stained on Monday")
    (src / "move_me.csv").write_text("a,b\n1,2\n")
    os.utime(src / "s1.fcs", ns=(1_600_000_000_123_456_789, 1_600_000_000_123_456_789))
    lab = tmp_path / "lab"
    (lab / "existing").mkdir(parents=True)
    before_src, before_lab = _files(src), _files(lab)
    ops = [{"src": src / "s1.fcs", "dst": lab / "2026-12 blood" / "flow" / "s1.fcs", "mode": "copy"},
           {"src": src / "notes.txt", "dst": lab / "2026-12 blood" / "notes.txt", "mode": "copy"},
           {"src": src / "move_me.csv", "dst": lab / "existing" / "move_me.csv", "mode": "move"}]
    seen = []
    j = tmp_path / "j.jsonl"
    rep = native.copy_plan(ops, j, dst_root=lab, on_progress=lambda d, t, i: seen.append((d, t, i)))
    assert rep["ok"], rep
    assert [o["status"] for o in rep["ops"]] == ["copied", "copied", "moved"]
    assert rep["ops"][0]["made_dirs"] == [str(lab / "2026-12 blood"), str(lab / "2026-12 blood" / "flow")]
    assert rep["ops"][1]["made_dirs"] == []
    assert rep["ops"][0]["algo"] == ("blake3" if mode == "native" else native._py_algo())
    assert (lab / "2026-12 blood" / "flow" / "s1.fcs").read_bytes() == big
    assert (lab / "2026-12 blood" / "flow" / "s1.fcs").stat().st_mtime_ns == 1_600_000_000_123_456_789
    assert not (src / "move_me.csv").exists()
    assert seen and seen[-1][0] == seen[-1][1] == len(big) + 17 + 8
    # the journal is the report, one line per op, written as it went
    assert native.read_journal(j) == rep["ops"]
    u = native.undo(j)
    assert u["ok"], u
    assert [o["status"] for o in u["ops"]] == ["restored", "removed", "removed"]
    assert _files(src) == before_src and _files(lab) == before_lab
    assert not (lab / "2026-12 blood").exists()          # the folders it made are gone again
    assert all(o["status"] == "missing" for o in native.undo(j)["ops"])     # undoing twice changes nothing


def test_never_overwrites(mode, tmp_path):
    (tmp_path / "new.csv").write_text("new")
    (tmp_path / "old.csv").write_text("old")
    rep = native.copy_plan([{"src": tmp_path / "new.csv", "dst": tmp_path / "old.csv", "mode": "copy"},
                            {"src": tmp_path / "new.csv", "dst": tmp_path / "old.csv", "mode": "move"}],
                           tmp_path / "j")
    assert [o["status"] for o in rep["ops"]] == ["exists", "exists"] and rep["ok"]
    assert (tmp_path / "old.csv").read_text() == "old" and (tmp_path / "new.csv").read_text() == "new"
    assert all(o["status"] == "skipped" for o in native.undo(tmp_path / "j")["ops"])
    assert (tmp_path / "old.csv").read_text() == "old"


def test_undo_keeps_an_edited_copy(mode, tmp_path):
    (tmp_path / "a").write_text("data")
    native.copy_plan([{"src": tmp_path / "a", "dst": tmp_path / "d" / "a", "mode": "copy"}], tmp_path / "j")
    (tmp_path / "d" / "a").write_text("edited since")
    u = native.undo(tmp_path / "j")
    assert not u["ok"] and u["ops"][0]["status"] == "changed"
    assert (tmp_path / "d" / "a").read_text() == "edited since"


def test_vanished_destination_stops_the_batch(mode, tmp_path):
    (tmp_path / "a").write_text("1")
    (tmp_path / "b").write_text("2")
    share = tmp_path / "share"           # not mounted: its folder is not there
    rep = native.copy_plan([{"src": tmp_path / "a", "dst": share / "a"}, {"src": tmp_path / "b", "dst": share / "b"}],
                           tmp_path / "j", dst_root=share)
    assert [o["status"] for o in rep["ops"]] == ["failed", "not_started"] and not rep["ok"]
    assert not share.exists()


@pytest.mark.skipif(not HAVE_BIN, reason="ba-native not built")
def test_native_undoes_a_python_journal(tmp_path, monkeypatch):
    (tmp_path / "a").write_text("data")
    monkeypatch.setenv("BIOANALYST_NATIVE", "off")
    native.copy_plan([{"src": tmp_path / "a", "dst": tmp_path / "d" / "a"}], tmp_path / "j")
    assert native.read_journal(tmp_path / "j")[0]["algo"] == native._py_algo()
    monkeypatch.setenv("BIOANALYST_NATIVE", str(BIN))
    u = native.undo(tmp_path / "j")
    assert u["ok"] and u["ops"][0]["status"] == "removed" and not (tmp_path / "d").exists()


# ------------------------------------------------- library scan, incremental
def _legacy_describe(folder):
    """describe_folder before it took a listing (iterdir + is_file + stat), kept as the specification."""
    f = Path(folder)
    by, n, size, sheet = {}, 0, 0, None
    try:
        entries = list(f.iterdir())
    except OSError:
        return None
    for p in entries:
        if p.name.startswith(".") or not p.is_file():
            continue
        low = p.name.lower()
        if low in L.SHEET_NAMES and sheet is None:
            sheet = p.name
        a = L.DATA_SUFFIXES.get(p.suffix.lower())
        if low.endswith(".mtx.gz"):
            a = "scrna"
        if a:
            by[a] = by.get(a, 0) + 1
            n += 1
            size += p.stat().st_size
    if sheet and not by:
        csvs = [p for p in entries if p.suffix.lower() in (".csv", ".tsv") and p.is_file()]
        txt = (f / sheet).read_text(errors="ignore").lower()
        if csvs and any(k in txt for k in ("qpcr", "rt-pcr", "ct value", " cq", "quantstudio", "cfx", "ddct", "δδct")):
            by["qpcr"] = len(csvs)
            n += len(csvs)
        elif csvs and any(k in txt for k in ("ic50", "ec50", "viability", "celltiter", "mtt", "resazurin", "cytotox",
                                             "bca", "bradford", "protein assay", "luciferase", "reporter",
                                             "plate reader", "plate-reader", "384-well", "luminescence")):
            by["platereader"] = len(csvs)
            n += len(csvs)
        elif csvs and any(k in txt for k in ("elisa", "od450", "absorbance", "standard curve", "plate map", "96-well")):
            by["elisa"] = len(csvs)
            n += len(csvs)
    if "ihc" in by:
        from benchanalyst.assays.gel import folder_is_gel
        if folder_is_gel(f):
            by["gel"] = by.pop("ihc")
    if "ihc" in by and sheet:
        from benchanalyst.assays.westernblot import is_blot_folder
        if is_blot_folder(f):
            by["westernblot"] = by.pop("ihc")
    if "ihc" in by and len(by) > 1:
        by.pop("ihc")
    if not by and not sheet:
        return None
    out = {"assays": sorted(by, key=lambda a: -by[a]), "files_by_assay": by, "n_data_files": n,
           "bytes": size, "sheet": sheet}
    if "ihc" in by:
        try:
            from benchanalyst.assays.ihc_fluor import guess_image_modality
            out["ihc_modality"] = guess_image_modality(
                [p for p in entries if p.is_file() and L.DATA_SUFFIXES.get(p.suffix.lower()) == "ihc"])
        except Exception:  # noqa: BLE001
            pass
    return out


def _legacy_scan(lib):
    """Library.scan before ba-native (os.walk, describe and detect every folder every time)."""
    for r in lib.data["roots"]:
        base = Path(r["path"])
        seen, n_dirs = set(), 0
        for dirpath, dirnames, _ in os.walk(base):
            depth = len(Path(dirpath).relative_to(base).parts)
            dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in L.SKIP_DIRS)
            if depth >= L.MAX_DEPTH:
                dirnames[:] = []
            n_dirs += 1
            if n_dirs > L.MAX_DIRS:
                break
            desc = _legacy_describe(dirpath)
            if desc is None:
                continue
            eid = L.exp_id(dirpath)
            seen.add(eid)
            old = lib.data["experiments"].get(eid, {})
            det = lib._detect(dirpath, old)
            first = old.get("assay_override") or det.get("assay")
            rest = [a for a in desc["assays"] if not (first and a in ("ihc", "elisa", "platereader", "westernblot")
                                                      and first in ("ihc", "if", "elisa", "platereader", "westernblot"))]
            desc["assays"] = list(dict.fromkeys(([first] if first else []) + rest))
            rel = str(Path(dirpath).relative_to(base)) or "."
            lib.data["experiments"][eid] = {**old, "id": eid, "root": r["id"], "path": str(Path(dirpath)),
                                            "relpath": rel,
                                            "name": L._given_name(dirpath) or (Path(dirpath).name if rel != "."
                                                                               else r["label"]),
                                            **desc, "missing": False, "detected": det,
                                            "modified": Path(dirpath).stat().st_mtime,
                                            "first_seen": old.get("first_seen", time.time())}
        for eid, e in lib.data["experiments"].items():
            if e["root"] == r["id"] and eid not in seen:
                e["missing"] = True


def _lab(root, flow_dir):
    shutil.copytree(flow_dir.path, root / "2026-11 blood" / "flow")
    (root / "2026-11 blood" / "notes").mkdir()
    (root / "2026-11 blood" / "notes" / "todo.txt").write_text("x")
    q = root / "2026-12 qpcr"
    q.mkdir()
    (q / "experiment.md").write_text("# GAPDH qPCR\nCt values from the QuantStudio, ddCt against vehicle.\n")
    (q / "plate1.csv").write_text("Well,Sample,Target,Ct\nA1,veh,GAPDH,18.2\nA2,drug,GAPDH,18.4\n")
    img = root / "stains" / "IF"
    img.mkdir(parents=True)
    rng = np.random.default_rng(3)
    for i in range(2):
        Image.fromarray(rng.integers(0, 255, (32, 32), dtype=np.uint8)).save(img / f"field{i}.png")
    (img / "raw").mkdir()
    (img / "raw" / "field9.png").write_bytes((img / "field0.png").read_bytes())
    (root / "fetched").mkdir()
    (root / "fetched" / "SOURCE.json").write_text(json.dumps({"name": "MC38 tumour growth"}))
    (root / "fetched" / "readme.md").write_text("tumour volumes")
    (root / "fetched" / "linked").symlink_to(root / "2026-12 qpcr")     # a symlinked subfolder: never cached
    return root


def _norm(exps):
    return {k: {kk: vv for kk, vv in e.items() if kk != "first_seen"} for k, e in exps.items()}


def test_scan_is_the_old_scan_and_reuses_unchanged_folders(mode, tmp_path, flow_dir, monkeypatch):
    root = _lab(tmp_path / "share", flow_dir)
    ref = Library(tmp_path / "ref")
    ref.add_root(str(root))
    _legacy_scan(ref)
    lib = Library(tmp_path / "home")
    lib.add_root(str(root))
    calls = []
    real = detect.detect_folder
    monkeypatch.setattr(detect, "detect_folder", lambda folder, *a, **k: calls.append(str(folder)) or real(folder))
    res = lib.scan()
    assert res == {"experiments": len(ref.data["experiments"]), "capped": []}
    assert _norm(lib.data["experiments"]) == _norm(ref.data["experiments"])   # a first scan: exactly as before
    assert {e["name"] for e in lib.data["experiments"].values()} >= {"MC38 tumour growth", "IF"}
    first = len(calls)
    assert first == len(ref.data["experiments"])

    calls.clear()
    lib.scan()                                    # nothing changed: only the uncacheable folder is read again
    assert calls == [str(root / "fetched")]
    assert _norm(lib.data["experiments"]) == _norm(ref.data["experiments"])

    # a changed file, a new file in an image subfolder: those experiments (and only those) are read again
    time.sleep(0.01)
    (root / "2026-12 qpcr" / "plate1.csv").write_text("Well,Sample,Target,Ct\nA1,veh,GAPDH,18.9\n")
    (root / "stains" / "IF" / "raw" / "gel_ladder.png").write_bytes((root / "stains" / "IF" / "field0.png").read_bytes())
    calls.clear()
    lib.scan()
    assert sorted(calls) == sorted(str(root / p) for p in ("2026-12 qpcr", "stains/IF", "stains/IF/raw", "fetched"))
    _legacy_scan(ref)
    assert _norm(lib.data["experiments"]) == _norm(ref.data["experiments"])
    # the cache survives a reload of library.json
    calls.clear()
    Library(tmp_path / "home").scan()
    assert calls == [str(root / "fetched")]


def test_scan_ignores_a_cache_from_other_code(mode, tmp_path, flow_dir, monkeypatch):
    root = _lab(tmp_path / "share", flow_dir)
    lib = Library(tmp_path / "home")
    lib.add_root(str(root))
    lib.scan()
    calls = []
    real = detect.detect_folder
    monkeypatch.setattr(detect, "detect_folder", lambda folder, *a, **k: calls.append(folder) or real(folder))
    monkeypatch.setattr(L, "_code_stamp", lambda: "a newer BenchAnalyst")
    lib.scan()
    assert len(calls) == len(lib.data["experiments"])
