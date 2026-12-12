"""eval/draw_confirmatory.py: the selection rules of the three confirmatory rounds, on a small fake index.

Round 3 (eval/CONFIRMATORY-3.md) adds 10x 5' assays, 3,000-40,000 cells, round 2's collections and the two CellTypist
exclusions; rounds 1 and 2 must keep their recorded draws. The live check of rounds 1 and 2 against the CELLxGENE
index (metadata only) runs with DRAW_CONFIRMATORY_LIVE=1.
"""
import importlib.util
import io
import json
import os
import random
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("draw_confirmatory", ROOT / "eval" / "draw_confirmatory.py")
dc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dc)


def ds(did, col, assays=("10x 3' v3",), cells=10000, donors=3, types=10, organism=("Homo sapiens",)):
    return {"dataset_id": did, "dataset_version_id": "v-" + did, "collection_id": col, "title": f"dataset {did}",
            "cell_count": cells, "assay": [{"label": a} for a in assays],
            "organism": [{"label": o} for o in organism], "donor_id": [f"donor{i}" for i in range(donors)],
            "cell_type": [{"label": f"type{i}"} for i in range(types)], "tissue": [{"label": "lung"}]}


def col(cid, doi=None, first=None, year=None, name=None):
    pm = None
    if first:
        pm = {"authors": [{"family": first, "given": "A."}, {"family": "Other", "given": "B."}],
              "journal": "J", "published_year": year, "is_preprint": False}
    return {"collection_id": cid, "doi": doi, "name": name or f"collection {cid}", "publisher_metadata": pm}


MODELS = {"models": {
    "M_one": {"source": "https://doi.org/10.1/m1",
              "training_sources": [{"study": "Alpha 2020 (lung)", "doi": "10.1/ALPHA"},
                                   {"study": "Voigt 2019 (eye; unresolved)"}]},
    "M_two": {"source": "https://doi.org/10.1/m2-source",
              "training_sources": [{"study": "Beta 2021", "doi": "10.1/beta"},
                                   {"study": "Voigt 2019 (eye; unresolved)"}]},
    "M_bare": {"source": "https://doi.org/10.1/bare", "training_sources_note": "not researched"},
}}
TABLE = {"Voigt 2019": dict(keys=[("Voigt", 2019)], note="test")}
R2 = sorted(dc.ROUND2_COLLECTIONS)[0]


def passes(rule, **kw):
    return bool(dc.passing([ds("a", "c", **kw)], **rule))


# ---- per-dataset limits ----

def test_assay_limits():
    r3, r12 = dc.RULE_R3, dc.RULE_R12
    assert passes(r3, assays=("10x 3' v3",)) and passes(r3, assays=("10x 5' v2",))
    assert passes(r3, assays=("10x 3' v2", "10x 5' v1", "10x 3' transcription profiling"))
    assert not passes(r3, assays=("10x 3' v3", "Smart-seq2"))       # every assay must be 10x 3' or 5'
    assert not passes(r3, assays=("10x multiome",)) and not passes(r3, assays=("10x gene expression flex",))
    assert not passes(r3, assays=())
    assert passes(r12, assays=("10x 3' v2",)) and not passes(r12, assays=("10x 5' v2",))   # rounds 1-2: 3' only


def test_cell_donor_type_and_organism_limits():
    r3, r12 = dc.RULE_R3, dc.RULE_R12
    assert [passes(r3, cells=n) for n in (2999, 3000, 40000, 40001)] == [False, True, True, False]
    assert [passes(r12, cells=n) for n in (4999, 5000, 20000, 20001)] == [False, True, True, False]
    assert [passes(r3, donors=n) for n in (2, 3)] == [False, True]
    assert [passes(r3, types=n) for n in (7, 8, 30, 31)] == [False, True, True, False]
    assert not passes(r3, organism=("Mus musculus",))
    assert not passes(r3, organism=("Homo sapiens", "Mus musculus"))
    assert not dc.passing([{**ds("a", "c"), "cell_count": None}], **r3)


def test_one_per_collection_tie_breaks():
    rows = dc.passing([
        ds("a1", "A", types=10, donors=9), ds("a2", "A", types=12, donors=3),      # most types wins
        ds("b1", "B", types=10, donors=4), ds("b2", "B", types=10, donors=5),      # then more donors
        ds("c-2", "C", types=10, donors=3), ds("c-1", "C", types=10, donors=3),    # then the lower dataset id
    ], **dc.RULE_R3)
    best = dc.one_per_collection(rows)
    assert {k: v["dataset_id"] for k, v in best.items()} == {"A": "a2", "B": "b2", "C": "c-1"}


# ---- the CellTypist exclusions ----

def test_celltypist_dois_and_unresolved_studies():
    dois = dc.celltypist_dois(MODELS)
    assert dois == {"10.1/alpha": ["M_one"], "10.1/beta": ["M_two"]}            # lower-cased; source DOIs not included
    st = dc.unresolved_studies(MODELS, TABLE)
    assert [(s["study"], s["models"], s["keys"]) for s in st] == \
        [("Voigt 2019 (eye; unresolved)", ["M_one", "M_two"], [("Voigt", 2019)])]
    src, bare = dc.source_only_dois(MODELS, dois)
    assert sorted(src) == ["10.1/bare", "10.1/m1", "10.1/m2-source"] and bare == ["M_bare"]


def test_unresolved_study_missing_from_the_table_stops():
    models = {"models": {"M": {"source": "", "training_sources": [{"study": "Gamma 2020 (no DOI)"}]}}}
    with pytest.raises(ValueError, match="Gamma 2020"):
        dc.unresolved_studies(models, TABLE)


def test_the_real_table_covers_every_unresolved_study_in_the_json():
    models = json.loads(dc.MODELS.read_text())
    st = dc.unresolved_studies(models)
    assert st and all(s["keys"] or "no first author" in s["note"] for s in st)


def test_names_compare_without_case_accents_spaces_or_hyphens():
    assert dc.norm_name("Litviňuková") == dc.norm_name("litvinukova")
    assert dc.norm_name("Garcia-Alonso") == dc.norm_name("García Alonso")
    assert dc.norm_doi("https://doi.org/10.1/ABC") == dc.norm_doi("10.1/abc") == "10.1/abc"


def fake_world():
    """72 -> ... style steps on a fake index: one collection per exclusion, a near miss, a clean pool."""
    data = [ds("used-ds", R2), ds("doi-ds", "c-doi"), ds("voigt19-ds", "c-v19"), ds("voigt21-ds", "c-v21"),
            ds("nodoi-ds", "c-nodoi"), ds("fail-ds", "c-fail", cells=50000)]
    data += [ds(f"p{i:02d}", f"c-p{i:02d}") for i in range(12)]
    cols = [col(R2, doi="10.9/r2", first="Round", year=2025), col("c-doi", doi="https://doi.org/10.1/Alpha", first="Alpha", year=2020),
            col("c-v19", doi="10.9/pnas", first="VOIGT", year=2019), col("c-v21", doi="10.9/hmg", first="Voigt", year=2021),
            col("c-nodoi"), col("c-fail", doi="10.1/beta", first="Beta", year=2021),
            col("c-elsewhere", doi="10.9/x", first="Voigt", year=2019)]       # matches, but has no passing dataset
    cols += [col(f"c-p{i:02d}", doi=f"10.9/p{i}", first=f"Author{i}", year=2022) for i in range(12)]
    return data, cols


def test_round3_steps():
    data, cols = fake_world()
    res = dc.round3(data, cols, MODELS, table=TABLE)
    steps = [(s["name"], s["before"], s["after"], s["removed"]) for s in res["steps"]]
    assert steps == [("used", 17, 16, [R2]), ("doi", 16, 15, ["c-doi"]), ("author_year", 15, 14, ["c-v19"])]
    pool = {r["collection_id"] for r in res["pool"]}
    assert "c-v21" in pool and "c-nodoi" in pool and "c-fail" not in pool         # near miss and no-DOI are kept
    assert set(res["by_ay"]) == {"c-v19", "c-elsewhere"}                         # the list covers all collections
    assert [c["collection_id"] for c in res["studies"][0]["other_years"]] == ["c-v21"]


def test_round3_stops_if_a_passing_collection_has_no_record():
    data, cols = fake_world()
    with pytest.raises(ValueError, match="c-doi"):
        dc.round3(data, [c for c in cols if c["collection_id"] != "c-doi"], MODELS, table=TABLE)


def test_written_lists_round_trip_and_staleness(tmp_path):
    data, cols = fake_world()
    res = dc.round3(data, cols, MODELS, table=TABLE)
    mp = tmp_path / "models.json"
    mp.write_text(json.dumps(MODELS))
    f1, f2 = tmp_path / "dois.txt", tmp_path / "studies.txt"
    assert any("missing" in p for p in dc.check_lists(res, f1, f2))
    f1.write_text(dc.doi_text(res["dois"], MODELS, cols, mp, "2026-12-04"))
    f2.write_text(dc.studies_text(res["studies"], cols, mp, "2026-12-04"))
    assert dc.read_doi_file(f1) == {"10.1/alpha", "10.1/beta"}
    assert dc.read_studies_file(f2)[0] == {"Voigt 2019 (eye; unresolved)"}
    assert dc.check_lists(res, f1, f2) == []
    f1.write_text("\n".join(ln for ln in f1.read_text().splitlines() if not ln.startswith("10.1/beta")) + "\n")
    assert any("differs from the json" in p for p in dc.check_lists(res, f1, f2))
    f1.write_text(dc.doi_text(res["dois"], MODELS, cols, mp, "2026-12-04"))
    f2.write_text("\n".join(ln for ln in f2.read_text().splitlines() if "c-elsewhere" not in ln) + "\n")
    assert any("other collections" in p for p in dc.check_lists(res, f1, f2))


def test_studies_file_ids_parse_only_match_lines(tmp_path):
    p = tmp_path / "s.txt"
    p.write_text("study: X 2019\nmatch: none\nmatch: 12345678-1234-1234-1234-123456789abc | A (2019) J | 10.1/x | T\n"
                 "for information, same first author in another year (not matched): "
                 "87654321-1234-1234-1234-123456789abc | A (2020) J | 10.1/y | T\n")
    assert dc.read_studies_file(p) == ({"X 2019"}, {"12345678-1234-1234-1234-123456789abc"})


# ---- the draw ----

def test_the_seed_is_deterministic_and_order_free():
    pool = [{"dataset_id": f"id{i:03d}", "collection_id": f"c{i}"} for i in range(30)]
    a = [r["dataset_id"] for r in dc.draw(pool, 10, 20261204)]
    shuffled = pool[:]
    random.Random(7).shuffle(shuffled)
    assert a == [r["dataset_id"] for r in dc.draw(shuffled, 10, 20261204)]     # sorted by dataset id first
    want = [f"id{i:03d}" for i in np.random.default_rng(20261204).choice(30, 10, replace=False)]
    assert a == want and len(set(a)) == 10
    assert a != [r["dataset_id"] for r in dc.draw(pool, 10, 20261202)]


def test_round_constants():
    assert dc.ROUNDS[1]["seed"] == 20261127 and dc.ROUNDS[1]["rule"] == dc.RULE_R12
    assert dc.ROUNDS[1]["exclude"] == dc.USED_COLLECTIONS
    assert dc.ROUNDS[2]["seed"] == 20261202 and dc.ROUNDS[2]["rule"] == dc.RULE_R12
    assert dc.ROUNDS[2]["exclude"] == dc.USED_COLLECTIONS | dc.ROUND1_COLLECTIONS
    assert dc.RULE_R12 == dict(assays=("10x 3'",), cells=(5000, 20000), donors=3, types=(8, 30))
    assert dc.ROUNDS[3]["seed"] == 20261204
    assert dc.RULE_R3 == dict(assays=("10x 3'", "10x 5'"), cells=(3000, 40000), donors=3, types=(8, 30))
    assert dc.ROUNDS[3]["exclude"] == dc.USED_COLLECTIONS | dc.ROUND1_COLLECTIONS | dc.ROUND2_COLLECTIONS
    assert len(dc.ROUND2_COLLECTIONS) == 10 and not dc.ROUND2_COLLECTIONS & (dc.USED_COLLECTIONS | dc.ROUND1_COLLECTIONS)


def old_scrna(data, n, seed, exclude):
    """Rounds 1-2 as the script was before round 3 (git 4a2c1d81), for comparison."""
    rows = []
    for d in data:
        assays, types, donors = dc.labels(d.get("assay")), dc.labels(d.get("cell_type")), d.get("donor_id") or []
        if dc.labels(d.get("organism")) != ["Homo sapiens"] or not assays or not all(a.startswith("10x 3'") for a in assays):
            continue
        if not (5000 <= (d.get("cell_count") or 0) <= 20000 and len(donors) >= 3 and 8 <= len(types) <= 30):
            continue
        if d.get("collection_id") in exclude:
            continue
        rows.append({"dataset_id": d["dataset_id"], "version_id": d.get("dataset_version_id"),
                     "collection_id": d.get("collection_id"), "title": d.get("title"), "cells": d.get("cell_count"),
                     "types": len(types), "donors": len(donors), "tissue": dc.labels(d.get("tissue"))[:3], "assay": assays})
    best = {}
    for r in sorted(rows, key=lambda r: (-r["types"], -r["donors"], r["dataset_id"])):
        best.setdefault(r["collection_id"], r)
    pool = sorted(best.values(), key=lambda r: r["dataset_id"])
    return [pool[i] for i in np.random.default_rng(seed).choice(len(pool), n, replace=False)]


def test_rounds_1_and_2_unchanged_on_a_random_index(capsys):
    rng = random.Random(3)
    excl = sorted(dc.USED_COLLECTIONS)[:2] + sorted(dc.ROUND1_COLLECTIONS)[:2]
    cols = [f"col{i}" for i in range(25)] + excl
    assays = [("10x 3' v2",), ("10x 3' v3",), ("10x 5' v2",), ("10x 3' v3", "10x 5' v1"), ("10x multiome",)]
    data = [ds(f"{rng.randrange(16**8):08x}", rng.choice(cols), assays=rng.choice(assays),
               cells=rng.randrange(2000, 45000), donors=rng.randrange(1, 9), types=rng.randrange(5, 34))
            for _ in range(800)]
    for rnd in (1, 2):
        r = dc.ROUNDS[rnd]
        got = dc.scrna(seed=r["seed"], exclude=r["exclude"], rule=r["rule"], data=data)
        assert got == old_scrna(data, 10, r["seed"], r["exclude"])
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 20 and all(json.loads(x)["dataset_id"] for x in out)


# ---- the command line: the dry run never draws; the draw needs committed, current lists ----

@pytest.fixture
def cli(tmp_path, monkeypatch):
    data, cols = fake_world()
    mp = tmp_path / "models.json"
    mp.write_text(json.dumps(MODELS))
    monkeypatch.setattr(dc, "fetch", lambda url: data if url == dc.INDEX else cols)   # the real UNRESOLVED table
    monkeypatch.setattr(dc, "DOI_FILE", tmp_path / "dois.txt")
    monkeypatch.setattr(dc, "STUDIES_FILE", tmp_path / "studies.txt")

    def run(*args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            dc.main(["--round", "3", "--models", str(mp), *args])
        return buf.getvalue()
    return run


def no_draw(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the dry run must not draw")
    monkeypatch.setattr(dc, "draw", boom)
    monkeypatch.setattr(dc.np.random, "default_rng", boom)


def test_dry_run_counts_and_never_draws(cli, monkeypatch):
    no_draw(monkeypatch)
    out = cli("--dry-run")
    assert "17 -> 16 collections (removed 1)" in out and "16 -> 15" in out and "15 -> 14" in out
    assert "c-doi" in out and "10.1/alpha: M_one" in out and "c-v19" in out and "[Voigt 2019]" in out
    assert "pool: 14 collections" in out and "not run (--dry-run)" in out
    assert "c-v21" in out and "c-nodoi" in out                                     # kept, listed for information
    assert '"dataset_id"' not in out and "p00" not in out                          # no dataset is printed
    assert "dois.txt is missing" in out


def test_write_exclusions_writes_and_never_draws(cli, monkeypatch):
    no_draw(monkeypatch)
    out = cli("--write-exclusions")
    assert dc.DOI_FILE.exists() and dc.STUDIES_FILE.exists()
    assert "agree with the json and the API" in out


def test_the_draw_refuses_without_committed_current_lists(cli, monkeypatch):
    no_draw(monkeypatch)
    with pytest.raises(SystemExit, match="refusing to draw.*missing"):
        cli()
    cli("--write-exclusions")
    monkeypatch.setattr(dc, "uncommitted", lambda paths: ["dois.txt"])
    with pytest.raises(SystemExit, match="refusing to draw.*not committed"):
        cli()


def test_the_draw_runs_on_fake_data_once_lists_are_committed(cli, monkeypatch):
    cli("--write-exclusions")
    monkeypatch.setattr(dc, "uncommitted", lambda paths: [])
    out = [json.loads(x) for x in cli().splitlines()]
    assert len(out) == 10 and len({r["collection_id"] for r in out}) == 10
    assert not {r["collection_id"] for r in out} & {R2, "c-doi", "c-v19", "c-fail"}


def test_round3_has_no_seaad_and_rounds_1_2_have_no_dry_run():
    with pytest.raises(SystemExit):
        dc.main(["seaad", "x.xlsx", "--round", "3"])
    with pytest.raises(SystemExit):
        dc.main(["scrna", "--round", "2", "--dry-run"])


# ---- round 4 (CONFIRMATORY-4.md): round 3's rule, round 3's collections excluded too, its own two lists ----

R3 = sorted(dc.ROUND3_COLLECTIONS)[0]


def test_round4_constants_and_round3_collections_match_the_data_record():
    r4 = dc.ROUNDS[4]
    assert r4["seed"] == 20261212 and r4["rule"] == dc.RULE_R3 and r4["after"] is None
    assert r4["exclude"] == dc.ROUNDS[3]["exclude"] | dc.ROUND3_COLLECTIONS
    rows = [ln.split("|") for ln in (ROOT / "eval" / "CONFIRMATORY-3-DATA.md").read_text().splitlines()
            if ln.startswith("| r3_")]
    assert len(rows) == 10 and {r[4].strip() for r in rows} == dc.ROUND3_COLLECTIONS   # the collection column
    assert not dc.ROUND3_COLLECTIONS & dc.ROUNDS[3]["exclude"]
    assert dc.lists(3) == (dc.DOI_FILE, dc.STUDIES_FILE)                              # round 3's lists unchanged
    assert [p.name for p in dc.lists(4)] == ["round4_excluded_celltypist_dois.txt", "round4_unresolved_studies.txt"]


def test_round4_draws_ten_or_all_and_none_below_six():
    assert [dc.draw_size(4, n) for n in (24, 10, 9, 6, 5, 0)] == [10, 10, 9, 6, 0, 0]
    assert dc.draw_size(3, 24) == 10


def world4(n_clean=12):
    data, cols = fake_world()
    data = [d for d in data if not d["dataset_id"].startswith("p") or int(d["dataset_id"][1:]) < n_clean]
    return data + [ds("r3-ds", R3)], cols + [col(R3, doi="10.9/r3", first="Three", year=2024)]


@pytest.fixture
def cli4(tmp_path, monkeypatch):
    mp = tmp_path / "models.json"
    mp.write_text(json.dumps(MODELS))
    monkeypatch.setattr(dc, "DOI_FILE_R4", tmp_path / "dois4.txt")
    monkeypatch.setattr(dc, "STUDIES_FILE_R4", tmp_path / "studies4.txt")
    monkeypatch.setattr(dc, "DOI_FILE", tmp_path / "round3-must-not-be-touched.txt")

    def run(*args, world=None):
        data, cols = world or world4()
        monkeypatch.setattr(dc, "fetch", lambda url: data if url == dc.INDEX else cols)
        buf = io.StringIO()
        with redirect_stdout(buf):
            dc.main(["--round", "4", "--models", str(mp), *args])
        return buf.getvalue()
    return run


def test_round4_dry_run_excludes_round3_and_never_draws(cli4, monkeypatch):
    no_draw(monkeypatch)
    out = cli4("--dry-run")
    assert out.startswith("round 4 dry run") and "round 3's 10)" in out
    assert "18 -> 16 collections (removed 2)" in out and f"{R3}" in out and "[round 3]" in out
    assert "pool: 14 collections" in out and "takes 10 of them" in out and "default_rng(20261212)" in out
    assert "dois4.txt is missing" in out and not dc.DOI_FILE.exists()


def test_round4_writes_its_own_lists_and_draws_from_them(cli4, monkeypatch):
    out = cli4("--write-exclusions")
    assert dc.DOI_FILE_R4.exists() and dc.STUDIES_FILE_R4.exists() and not dc.DOI_FILE.exists()
    assert "Round 4 (eval/CONFIRMATORY-4.md)" in dc.DOI_FILE_R4.read_text()
    assert "--round 4 --write-exclusions" in dc.STUDIES_FILE_R4.read_text()
    assert "agree with the json and the API" in out
    with pytest.raises(SystemExit, match="refusing to draw.*not committed"):
        cli4()
    monkeypatch.setattr(dc, "uncommitted", lambda paths: [])
    got = [json.loads(x) for x in cli4().splitlines()]
    assert len(got) == 10 and not {r["collection_id"] for r in got} & {R2, R3, "c-doi", "c-v19", "c-fail"}


def test_round4_draws_all_when_fewer_than_ten_and_refuses_below_six(cli4, monkeypatch):
    cli4("--write-exclusions")
    monkeypatch.setattr(dc, "uncommitted", lambda paths: [])
    got = [json.loads(x) for x in cli4(world=world4(6)).splitlines()]                # pool: c-v21, c-nodoi, 6 clean
    assert len(got) == 8 and len({r["collection_id"] for r in got}) == 8
    with pytest.raises(SystemExit, match="round 4 is not run: 5 collections pass"):
        cli4(world=world4(3))
    assert "takes none (fewer than 6 pass" in cli4("--dry-run", world=world4(3))


# ---- rounds 1 and 2 against the live index (metadata only), opt in ----

ROUND1_VERSIONS = [   # CONFIRMATORY.md, in draw order
    "b3773f9d-db5e-420d-a27e-479edd2d43b3", "4ba08d3c-0f35-49cc-8958-698576ca052d",
    "3e97852a-0caf-4e9b-9355-9d5f408b4fcb", "8bbea7c5-c742-4c27-a597-0f1e1383bb48",
    "1a6bbe2b-4eed-477a-97c9-f7a74d4874d7", "3d400eb9-7e4a-4ac4-8dc2-3bc9f2a59a17",
    "23486660-38ab-4732-9acf-80954b067a9f", "c7e2ddd9-d367-47b6-ad6d-7720cb04993c",
    "0579fd6e-2991-4359-8b95-c1af2f874a17", "9c8cf5c7-6528-4bf0-b482-7ef38e55fe27"]
ROUND2_VERSIONS = [   # CONFIRMATORY-2-DATA.md, in draw order
    "4a986263-f888-4084-83ea-fd3328071269", "6c032332-4b89-49cb-a0b7-70564dbccf19",
    "1c8b4d5e-2645-4b25-bc70-06143d9e6942", "b79f4d5c-4443-4002-95f1-c553ae72d433",
    "402d7faf-aeb2-49b6-8593-285839365098", "77b1bc1e-175f-48bf-8d95-1d97ad4429dc",
    "9fbe9e66-2649-4bc7-b729-f89e37423552", "8886566a-d9ac-4a0e-b944-ac7741049d40",
    "edeeadb2-1264-4fea-a0f5-38e3a092a18d", "7230d258-d920-4b9c-82ce-792736b5cc01"]


@pytest.mark.skipif(os.environ.get("DRAW_CONFIRMATORY_LIVE") != "1",
                    reason="reads the live CELLxGENE index; set DRAW_CONFIRMATORY_LIVE=1")
def test_rounds_1_and_2_reproduce_on_the_live_index(capsys):
    data = dc.fetch(dc.INDEX)
    for rnd, want in ((1, ROUND1_VERSIONS), (2, ROUND2_VERSIONS)):
        r = dc.ROUNDS[rnd]
        got = dc.scrna(seed=r["seed"], exclude=r["exclude"], rule=r["rule"], data=data)
        assert [x["version_id"] for x in got] == want
    err = capsys.readouterr().err
    assert "passing 24; one per collection 21" in err and "passing 12; one per collection 11" in err
