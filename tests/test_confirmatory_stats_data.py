"""eval/confirmatory_stats.py --data (round 4): labels and task folders from another folder, scoring unchanged."""
import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def write_csv(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def test_data_option_reads_labels_and_tasks_from_another_folder(tmp_path):
    data, ba, cc = tmp_path / "round4", tmp_path / "runs" / "ba", tmp_path / "runs" / "cc"
    cells = [(f"c{i}", ["T cell", "B cell", "NK cell"][i % 3]) for i in range(60)]
    for t in ("t1", "t2"):
        write_csv(data / "labels" / f"{t}_celltypes.csv", ["cell_id", "cell_type", "cell_type_id", "donor_id"],
                  [(c, y, "CL:0000000", "d1") for c, y in cells])
        (data / f"task_scrna_{t}").mkdir(parents=True)
        (data / f"task_scrna_{t}" / "task.md").write_text("# task\n")
        for r in (1, 2, 3):
            write_csv(ba / "scrna" / f"agent_{t}_r{r}" / "cell_labels.csv", ["cell_id", "cell_type"],
                      [(c, y.upper()) for c, y in cells])                                  # the same grouping
            write_csv(cc / "scrna" / f"claude_{t}_r{r}" / "cell_labels.csv", ["cell_id", "cell_type"],
                      [(c, "cell") for c, _ in cells])                                     # one label for all
    out = tmp_path / "stats"
    p = subprocess.run([sys.executable, str(ROOT / "eval" / "confirmatory_stats.py"), "--data", str(data),
                        "--arm", f"BA={tmp_path / 'runs' / 'ba'}:agent", "--arm", f"SB={tmp_path / 'runs' / 'cc'}:claude",
                        "--scrna", "t1,t2", "--out", str(out)], capture_output=True, text=True, cwd=str(ROOT))
    assert p.returncode == 0, p.stderr[-2000:]
    rows = list(csv.DictReader(open(out / "scores.csv")))
    assert len(rows) == 12 and all(r["exists"] == "True" for r in rows)
    assert {float(r["score"]) for r in rows if r["arm"] == "BA"} == {1.0}
    assert {float(r["score"]) for r in rows if r["arm"] == "SB"} == {0.0}


def test_the_default_data_folder_is_unchanged():
    spec = importlib.util.spec_from_file_location("cs", ROOT / "eval" / "confirmatory_stats.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.D == Path.home() / "Code/cs2680-scratch/benchanalyst-data"
