"""Tool fixes from runs with Claude as the calling model (eval/claude_matrix.py, 2026-12-11): what still went wrong
with a strong model calling the tools was the tools' own."""
import json

import pandas as pd
import pytest

from benchanalyst import custom_step as cs
from benchanalyst import report as R
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore


def test_a_stored_table_is_read_by_the_name_it_was_given(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "plate.csv").write_text("x\n1\n")
    ws = T.Workspace(tmp_path / "d", tmp_path / "w")
    ws.settings = {"agent.custom_steps": "on"}
    ws.store.table("qpcr/replicates", pd.DataFrame({"ct": [20.0, 21.0, 22.0]}), "reps")
    code = ("a = read_table('table:qpcr/replicates')\nb = read_table('qpcr/replicates')\n"
            "c = read_table('qpcr__replicates.csv')\nresults['n'] = len(a) + len(b) + len(c)")
    for given in ("table:qpcr/replicates", "qpcr__replicates.csv"):
        text, err = T.execute(ws, "custom_step", {"name": "reps", "purpose": "count", "code": code, "inputs": [given]})
        assert not err, text
        assert json.loads(text)["values"]["n"] == 9


@pytest.mark.parametrize("sentence,refused", [
    ("Shown with the 95% CI of the mean.", []),
    ("Both efficiencies are within the 90–110% range.", []),
    ("Genes at FDR < 0.1 and p < 0.05 are listed.", []),
    ("The standard curve has R² > 0.98.", []),
    ("The kidney value was 5.6.", ["5.6"]),
    ("Of the cells, 95 were bad.", ["95"]),
    ("It reached 110% of control.", ["110%"]),
    ("The FDR was 0.04.", ["0.04"]),
])
def test_stated_method_constants_pass_and_results_do_not(tmp_path, sentence, refused):
    got = R.check(sentence, ArtifactStore(tmp_path))
    assert [u["text"] for u in got["unsupported"]] == refused
