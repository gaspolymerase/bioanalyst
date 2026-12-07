import json

from benchanalyst import tools as T
from benchanalyst.synth_flow import plant


def test_planted_flow_problems_are_caught(flow_dir, tmp_path):
    # two more files so there is one per problem
    import shutil
    src = tmp_path / "src"
    shutil.copytree(flow_dir.path, src)
    shutil.copy(src / "s1.fcs", src / "s4.fcs")   # same mouse acquired twice is itself a duplicate:
    (src / "s4.fcs").unlink()                      # keep 3 distinct files plus generated ones below
    from conftest import synth_sample, write_fcs
    import numpy as np
    rng = np.random.default_rng(5)
    for i in (4, 5, 6, 7):
        x, _ = synth_sample(rng, frac_t=0.4 + 0.05 * i)
        write_fcs(src / f"s{i}.fcs", x)
    out = tmp_path / "planted"
    man = plant(src, out, ["duplicate", "dead_channel", "swapped_names", "few_events", "missing_fmo"], seed=2)
    assert json.loads((tmp_path / "planted_planted.json").read_text()) == man
    ws = T.Workspace(out, tmp_path / "run")
    ws.sheet_text = (out / "task.md").read_text()
    T.execute(ws, "flow_load", {})
    T.execute(ws, "flow_declare_panel", {"panel": {"FL1-H": "CD3 FITC", "FL2-H": "CD19 PE", "FL3-H": "PI"}})
    res, _ = T.execute(ws, "verify", {})
    found = {(f["code"], tuple(sorted(f["samples"]))) for f in json.loads(res)["findings"]}
    codes = {c for c, _ in found}
    for m in man:
        assert m["expect"] in codes, (m, found)
        if m["samples"] and m["expect"] != "intake.missing_file":
            assert any(c == m["expect"] and set(m["samples"]) <= set(s) for c, s in found), (m, found)
    # an output file the sheet asks for is not reported missing
    assert not any("summary.csv" in str(f) for f in json.loads(res)["findings"])
