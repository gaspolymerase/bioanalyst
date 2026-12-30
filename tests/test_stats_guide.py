"""The statistics guide: every assay has an entry, advice() works, the tool is registered, and the data agree with
docs/STATISTICS-GUIDE.md (every reference cited in the data is in the document's reference list with the same DOI)."""

import re
from pathlib import Path

import pytest

from benchanalyst import stats as stats_mod
from benchanalyst import stats_guide as G
from benchanalyst import step_meta as sm
from benchanalyst import tools as T

ASSAYS = ("flow", "scrna", "bulkrna", "proteomics", "elisa", "multiplex", "platereader", "qpcr", "westernblot", "gel",
          "ihc", "ihc3d", "calcium", "survival", "tumour")
DOC = Path(__file__).resolve().parents[1] / "docs" / "STATISTICS-GUIDE.md"


def test_every_assay_has_an_entry():
    assert set(ASSAYS) | {"general"} <= set(G.GUIDE)
    for key, g in G.GUIDE.items():
        assert g["unit"] and g["pitfalls"] and g["refs"] and g["today"], key
        assert g["default_design"] in {**g["designs"], **G.COMPARE_DESIGNS}, key
        for d, spec in g["designs"].items():
            assert spec["test"] and spec["when"] and spec["bioanalyst"], (key, d)


def test_compare_designs_match_the_stats_module():
    assert set(G.COMPARE_DESIGNS) == set(stats_mod.DESIGNS)


def test_references_are_in_the_document_with_the_same_doi():
    text = DOC.read_text()
    refs = text.split("## 5. References")[1]
    for key, (cite, doi) in G.REFS.items():
        entry = re.search(rf"^- {re.escape(key)}\. (.+?)(?=^- |\Z)", refs, re.S | re.M)
        assert entry, key
        body = " ".join(entry.group(1).split())
        if doi:
            assert body.endswith(f"doi:{doi}"), (key, body[-60:])
        else:
            assert "no DOI" in body, key
    used = {r for g in G.GUIDE.values() for r in g["refs"]} | {r for t in G.TOPICS.values() for r in t["refs"]}
    assert used <= set(G.REFS)
    # every [Author year] citation in the document body has an entry in its reference list
    body = text.split("## 5. References")[0]
    cited = {c.strip() for grp in re.findall(r"\[([^\]]*\d{4}[^\]]*|ICH M10)\]", body) for c in grp.split(";")}
    assert cited <= set(G.REFS), cited - set(G.REFS)


def test_resolve_aliases_and_tool_prefixes():
    assert G.resolve("wb") == "westernblot"
    assert G.resolve("bulk_de") == "bulkrna"
    assert G.resolve("prot") == "proteomics"
    assert G.resolve("Tumor growth") == "tumour"
    assert G.resolve("plate_dose_response") == "platereader"
    with pytest.raises(ValueError):
        G.resolve("astrology")


def test_rank_test_floors():
    assert G.min_rank_p("two_group_rank", 3) == pytest.approx(0.1)
    assert G.min_rank_p("two_group_rank", 4) == pytest.approx(2 / 70)
    assert G.min_rank_p("paired_rank", 5) == pytest.approx(0.0625)
    assert G.min_rank_p("paired_rank", 6) < 0.05
    assert G.min_rank_p("two_group", 3) is None


def test_advice_defaults_and_warnings():
    a = G.advice("flow")
    assert a["design"] == "two_group" and "Welch" in a["test"] and "compare_groups" in a["bioanalyst"]
    assert "events" in a["unit"] and a["sentence"].startswith("Flow cytometry")
    assert G.advice("ihc", paired=True)["design"] == "paired"
    assert G.advice("elisa", groups=4)["design"] == "multi_group"
    assert G.advice("survival")["design"] == "km_logrank"
    assert G.advice("tumour")["design"] == "mixed_model"
    # a rank test that cannot reach p < 0.05
    a = G.advice("qpcr", design="two_group_rank", n=3)
    assert any("cannot reach p < 0.05" in w for w in a["warnings"])
    assert "cannot reach" in a["sentence"]
    # too few replicates, and paired data analysed unpaired
    assert any("no test" in w for w in G.advice("elisa", n=2)["warnings"])
    assert any("paired" in w for w in G.advice("westernblot", design="two_group", paired=True)["warnings"])
    # omics: small n is allowed but flagged
    assert any("6 per group" in w for w in G.advice("bulkrna", n=3)["warnings"])
    # design aliases and unknown designs
    assert G.advice("calcium", design="Mann-Whitney")["design"] == "two_group_rank"
    with pytest.raises(ValueError):
        G.advice("gel", design="banana")


def test_advice_answers_a_question():
    a = G.advice("qpcr", question="Should I show SEM or SD, and can I test 2^-ddCt?")
    topics = {n["topic"] for n in a["notes"]}
    assert {"error_bars", "transform"} <= topics
    assert all(n["refs"] for n in a["notes"])
    assert any("doi:10.1083/jcb.200611141" in r for r in a["refs"])        # Cumming 2007, from the SEM question


def test_tool_registered_and_runs(tmp_path):
    assert "stats_advice" in T.TOOLS
    assert sm.coverage()["stats_advice"] == "hidden"
    (tmp_path / "data").mkdir()
    ws = T.Workspace(tmp_path / "data", tmp_path / "out")
    out, is_error = T.execute(ws, "stats_advice", {"assay": "wb", "n_per_group": 3, "question": "outliers?"})
    assert not is_error and "Western blot" in out and "outliers" in out
    assert not ws.store.items                                              # a lookup: nothing stored
    out, is_error = T.execute(ws, "stats_advice", {"assay": "astrology"})
    assert is_error and "no statistics guide" in out
