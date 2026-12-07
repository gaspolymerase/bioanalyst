import json

import numpy as np
import pytest

from benchanalyst import agent
from benchanalyst.agent import AgentConfig
from benchanalyst.chat import LabChat
from benchanalyst.kb import KB
from conftest import TASK, ScriptedClient, synth_sample, write_fcs

PANEL = {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}


def _dataset(root, name, t_fracs):
    """Six mice: WT and KO, the T-cell fraction set per mouse."""
    rng = np.random.default_rng(abs(hash(name)) % 2**32)
    d = root / name
    d.mkdir()
    for i, ft in enumerate(t_fracs):
        x, _ = synth_sample(rng, n=2500, frac_t=ft)
        write_fcs(d / f"m{i + 1}.fcs", x)
    (d / "task.md").write_text(f"# {name}: T cells in WT vs KO blood\n\n" + TASK)
    return d


def _run(d, out, conditions):
    steps = [
        [("flow_load", {}), ("flow_declare_panel", {"panel": PANEL})],
        [("flow_gate", {"name": "dead", "parent": "root", "rules": [{"channel": "PI", "op": ">", "threshold": "auto"}]})],
        [("flow_combine", {"name": "live", "include": ["root"], "exclude": ["dead"]})],
        [("flow_gate", {"name": "T", "parent": "live", "rules": [{"channel": "CD3", "op": ">", "threshold": "auto"}]})],
        [("flow_metric", {"name": "pct_t_of_live", "numerator": "T", "denominator": "live"})],
        [("record_conditions", {"conditions": conditions})],
        [("compare_groups", {"name": "t_ko_vs_wt", "value_id": "flow/metric/pct_t_of_live/{sample}",
                             "group_field": "genotype", "design": "two_group", "order": ["WT", "KO"]})],
        [("write_metrics_csv", {"filename": "summary.csv", "columns": {"pct_t_of_live": "pct_t_of_live"}})],
        [("verify", {})],
        [("finish", {"report": "KO minus WT: [[stats/t_ko_vs_wt/difference]] (p [[stats/t_ko_vs_wt/p]])."})],
    ]
    meta = agent.analyze(d, out, AgentConfig(max_turns=15), client=ScriptedClient(steps))
    assert meta["finished"], meta
    return out


@pytest.fixture
def lab(tmp_path):
    cond = {f"m{i}": {"genotype": "WT" if i <= 3 else "KO", "subject": f"mouse{i}"} for i in range(1, 7)}
    # experiment 1: KO has more T cells; experiment 2 (same mice): fewer
    e1 = _run(_dataset(tmp_path, "exp1", [0.3, 0.32, 0.28, 0.6, 0.62, 0.58]), tmp_path / "run1", cond)
    e2 = _run(_dataset(tmp_path, "exp2", [0.6, 0.62, 0.58, 0.3, 0.32, 0.28]), tmp_path / "run2", cond)
    kb = KB(tmp_path / "lab" / "lab.db")
    ids = [kb.ingest_run(e1), kb.ingest_run(e2)]
    return kb, ids


def test_ingest_and_search(lab):
    kb, (a, b) = lab
    ov = kb.overview()
    assert len(ov["experiments"]) == 2 and ov["condition_fields"]["genotype"] == ["KO", "WT"]
    assert any(e["target_id"] == "CD3E" for e in ov["entities"])
    rows = kb.search(entity="CD3", measure="percent_of_parent", conditions={"genotype": "KO"})
    assert rows and all(r["conditions"]["genotype"] == "KO" for r in rows)
    assert "CD3+" in rows[0]["phenotype"] and "not dead" in rows[0]["phenotype"]
    # ingesting again replaces, not duplicates
    n = len(kb.search(limit=10**6))
    kb.ingest_run(kb.experiment(a)["run_dir"])
    assert len(kb.search(limit=10**6)) == n


def test_conflicts_found(lab):
    kb, (a, b) = lab
    kinds = {c["kind"] for c in kb.conflicts()}
    assert "opposite_effects" in kinds and "same_subject_disagrees" in kinds


def test_chat_answers_with_citations(lab):
    kb, (a, b) = lab

    def answer(messages):
        res = next(json.loads(m["content"]) for m in reversed(messages)
                   if m["role"] == "tool" and m["content"].startswith('{"n"'))
        ko = [r for r in res["results"] if r["conditions"]["genotype"] == "KO" and r["experiment"] == a][0]
        return [("answer", {"text": f"In {a}, mouse {ko['sample']} (KO) had [[{ko['cite']}]] T cells of live."})]

    client = ScriptedClient([
        [("kb_overview", {})],
        [("kb_search", {"entity": "CD3 T cells", "measure": "percent_of_parent", "conditions": {"genotype": "KO"}})],
        [("answer", {"text": "KO mice had 99.9% T cells."})],      # rejected: number not looked up
        answer,
    ])
    out = LabChat(kb, client=client).ask("How many T cells did KO mice have?")
    assert out["finished"] and "%" in out["answer"] and "[[" not in out["answer"]
    c = out["citations"][0]["cite"]
    assert c.startswith(f"kb:{a}/flow/metric/pct_t_of_live/") or (c.startswith(f"kb:{a}/flow/m")
                                                                    and c.endswith("/T/pct_of_parent"))
