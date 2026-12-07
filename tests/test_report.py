from benchanalyst.artifacts import ArtifactStore
from benchanalyst.report import check, render


def _store(tmp_path):
    st = ArtifactStore(tmp_path)
    st.number("flow/metric/donor/subject_05", 79.8912, "%")
    st.number("flow/subject_05/donor/count", 7396, "events")
    st.number("elisa/plate/S01/conc", 123.456, "pg/mL")
    return st


def test_render_substitutes_values(tmp_path):
    st = _store(tmp_path)
    out, missing = render("Donor [[flow/metric/donor/subject_05]] of live, "
                          "[[flow/subject_05/donor/count]] events, [[nope/x]].", st)
    assert "79.9%" in out and "7396 events" in out and missing == ["nope/x"]


def test_check_rejects_invented_numbers_and_ignores_identifiers(tmp_path):
    st = _store(tmp_path)
    text = ("In subject_05 the CD45.1 FL3-H gate gave [[flow/metric/donor/subject_05]]; "
            "4 mice; the 4PL fit on IL-6. Mac1+ was 57.3% of donors.")
    r = check(text, st)
    assert [u["text"] for u in r["unsupported"]] == ["57.3%"]


def test_check_accepts_hand_written_stored_values_and_sheet_numbers(tmp_path):
    st = _store(tmp_path)
    r = check("Donor chimerism was 79.9%, S01 was 123.5 pg/mL, read at 450 nm, diluted 1:20.", st,
              sheet_text="absorbance at 450 nm, samples diluted 1:20")
    assert r["unsupported"] == []
    assert {m["artifact"] for m in r["matched"]} == {"flow/metric/donor/subject_05", "elisa/plate/S01/conc"}


def test_numbers_from_tool_output_need_an_exact_match(tmp_path):
    from benchanalyst.report import numbers_in
    st = _store(tmp_path)
    seen = numbers_in('{"rows": 39128, "pct_at_min": 100.0, "falls_below_25pct": {"at": 459.6}}')
    r = check("All 39,128 events; 100% at the minimum; cut where density falls below 25% of the peak, "
              "at 459.6. Invented: 459.7 and 57.3%.", st, seen=seen)
    assert {u["text"] for u in r["unsupported"]} == {"459.7", "57.3%"}
    assert {x["text"] for x in r["from_tool_output"]} == {"39,128", "100%", "25%", "459.6"}
