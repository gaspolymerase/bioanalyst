"""The scRNA working board on real-model runs (confirmatory round 2, eval-v1.6, CELLxGENE data from published
papers), written to a scratch folder.

    .venv/bin/python eval/scrna_board_realruns.py OUT_DIR [heart_infarct medulla_sensory ...]

Result on 2026-12-03 (laptop, Leiden igraph 1.0.0 / leidenalg 0.11.0): 5 runs, 15 new versions, all finished without
errors; every previewed clustering equal to the new version's clusters, every QC preview equal to the new version's
cells kept per sample (330 cells removed in crc_epithelial).
 The run folders are only read. For each run: rebuild the board (its clusters must equal the stored ones),
preview a new resolution, then three new versions: (a) the new resolution with the preview's proposed labels and one
type renamed, (b) a stricter QC threshold (types carried over), (c) a rename only."""
import json, sys, time, traceback, warnings
from pathlib import Path
warnings.filterwarnings("ignore")
from benchanalyst import revise, scrnaboard as sb
from benchanalyst.artifacts import ArtifactStore

R = Path(__import__("os").environ.get("BA_R2_RUNS", Path(__file__).resolve().parents[1]
         / "eval/results/2026-12-03-confirmatory-r2/ba/scrna"))   # round 2's BenchAnalyst scRNA run folders (not published)
OUT = Path(sys.argv[1])
names = sys.argv[2:] or ["heart_infarct", "medulla_sensory", "crc_epithelial", "kidney_normal", "airway"]
summary = []


def log(*a):
    print(*a, flush=True)


def regate(src, tag, response):
    out = OUT / f"{src.name}__{tag}"
    if out.exists():
        import shutil; shutil.rmtree(out)
    out.mkdir(parents=True)
    changes = revise.changes_from_review("scrna", response)
    t = time.time()
    meta = revise.regate(src, out, changes)
    return out, meta, round(time.time() - t, 1), changes


for n in names:
    src = R / f"agent_r2_{n}_r1"
    rec = {"run": src.name}
    try:
        t = time.time()
        b = sb.board(src)
        rec["board_s"] = round(time.time() - t, 1)
        rec["cells"], rec["clusters"], rec["types"] = b["n_cells"], len(b["clusters"]), len(b["cell_types"])
        rec["resolution"] = b["params"]["resolution"]
        log(n, "board", rec)
        new_res = round(float(b["params"]["resolution"]) + 0.5, 2)
        p = sb.recluster(src, resolution=new_res)
        rec["preview"] = {"resolution": new_res, "n_clusters": p["n_clusters"], "s": p["elapsed_s"],
                          "keep_type_pct": p["pct_cells_keep_type"]}
        labels = {r["id"]: r["proposed"] for r in p["clusters"]}
        biggest = b["cell_types"][0]["name"]
        labels = {k: (f"{v} (renamed)" if v == biggest else v) for k, v in labels.items()}
        out, meta, s, ch = regate(src, "a_resolution", {"process": {"resolution": new_res}, "labels": labels})
        st = ArtifactStore.load(out)
        sizes_ok = all(st.get(f"scrna/clusters/{r['id']}/n_cells") is not None and
                       int(st.get(f"scrna/clusters/{r['id']}/n_cells").value) == r["n_cells"] for r in p["clusters"])
        rec["a_resolution"] = {"finished": meta["finished"], "s": s, "errors": meta["errors"][:3],
                               "preview_clusters_equal": sizes_ok, "reason": meta["reason"][:160]}
        log(n, "a", rec["a_resolution"])
        th = dict(b["qc"]["thresholds"])
        stricter = {"min_genes": int((th.get("min_genes") or 200) * 1.5)}
        q = sb.qc_preview(src, {**th, **stricter})
        out, meta, s, ch = regate(src, "b_qc", {"filter": stricter})
        st = ArtifactStore.load(out)
        per_ok = all(st.get(f"scrna/qc/{x['sample']}/n_cells_after_filter") is not None and
                     int(st.get(f"scrna/qc/{x['sample']}/n_cells_after_filter").value) == x["after"]
                     for x in q["samples"] if not x["dropped"])
        rec["b_qc"] = {"finished": meta["finished"], "s": s, "errors": meta["errors"][:3], "removed": q["removed"],
                       "qc_preview_equal": per_ok, "reason": meta["reason"][:160]}
        log(n, "b", rec["b_qc"])
        lab = {c["id"]: (f"{c['label']} (renamed)" if c["label"] == biggest else c["label"]) for c in b["clusters"]}
        out, meta, s, ch = regate(src, "c_rename", {"labels": lab})
        rec["c_rename"] = {"finished": meta["finished"], "s": s, "errors": meta["errors"][:3], "reason": meta["reason"][:160]}
        log(n, "c", rec["c_rename"])
    except Exception as e:  # noqa: BLE001
        rec["error"] = f"{type(e).__name__}: {e}"
        log(n, "ERROR", rec["error"]); traceback.print_exc()
    summary.append(rec)
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
log(json.dumps(summary, indent=1, default=str))
