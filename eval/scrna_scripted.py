"""Scripted scRNA annotation run: the tool calls a sensible model makes, taking the tools' own suggestions, with
no model in the loop. Measures what the tools give (ARI against the author labels) apart from the model.

    python eval/scrna_scripted.py --out OUT_DIR [--sets dental_pulp,hippocampus,...] [--data DATA_DIR]

Calls (through benchanalyst.tools.execute, as the agent makes them): scrna_load (sample_key=donor_id),
scrna_qc_summary, scrna_filter with the suggested thresholds (and remove_doublets when doublets were scored),
scrna_process (defaults), scrna_markers, then
- tools with suggestions (accept_suggested in scrna_annotate): scrna_subcluster on the clusters scrna_markers
  lists as mixed (once; since v1.8 only clusters that mix lineages are listed there), and
  scrna_annotate(accept_suggested=true);
- older tools: scrna_annotate(marker_sets=<the tools' own canonical marker sets>), the closest a model gets to
  the tool's knowledge there;
and scrna_write_table(cell_labels). Scored like eval/score_annotation.py (ARI on the cells kept).

Data: <DATA>/task_scrna_<set>/<set>.h5ad and <DATA>/labels/<set>_celltypes.csv, as eval/make_cellxgene_task.py writes
them from CELLxGENE h5ads (the Census bucket's h5ads/<dataset_id>.h5ad, saved as <set>.h5ad).

Only the sets listed in ALLOWED can be run (development and already-seen evaluation sets); nothing globs the data
folder.

Options (eval/SCRNA-DIAGNOSIS-3.md): --per-sample-qc filters with scrna_filter(per_sample=true) instead of the pooled
suggested thresholds; --celltypist also runs scrna_celltypist(model='auto') after the markers, and names a cluster by
CellTypist's vote where the marker suggestion is low confidence (or kept apart) and at least 60% of the cluster's
cells get the same CellTypist label (inside the model's scope), dropping any such name the lineage check blocks.
CellTypist-assisted numbers count only for sets with no training overlap with the model used
(eval/celltypist_overlap.json).
"""

import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd
from sklearn.metrics import adjusted_rand_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DEV = ["dental_pulp", "ts_skin", "ts_pancreas", "kidney_immune", "endometrium_immune", "hippocampus",
       "pbmc_chip", "pbmc_hao", "pbmc_covid", "pbmc_wilk", "pbmc_autoimm",
       "pbmc_chip_d405", "pbmc_hao_d405", "pbmc_covid_d405"]
# *_d405 (PROTOCOL.md amendment 2026-12-31): the same cells as pbmc_chip / pbmc_hao / pbmc_covid with their UMI counts
# binomially thinned by one fraction per set to a median of 405 UMI per cell (no public 10x 3' v3 PBMC set in the
# Census is that shallow); built by thinning the 20,000-cell draws, seed 20261231
# PBMC development sets (PROTOCOL.md amendment 2026-12-28), built with eval/make_cellxgene_task.py --max-cells 20000
# from the public Census h5ads (2025-11-10): pbmc_chip = Heimlich 2024 clonal haematopoiesis PBMCs (dataset
# 19e46756-9100-4e01-8b0e-23b557558a4c), pbmc_hao = Hao 2021 healthy PBMCs (ed5d841d-6346-47d4-ab2f-7119ad7e3a35),
# pbmc_covid = Arunachalam 2020 COVID-19 and healthy PBMCs as annotated by Jin 2021 (59b69042-47c2-47fd-ad03-d21beb99818f)
# pbmc_wilk (PROTOCOL.md amendment 2026-12-30): Wilk 2020 COVID-19 and healthy PBMCs, Seq-Well, low depth (median about
# 1,300 UMI per cell), dataset 456e8b9b-f872-488b-871d-94534090a865; pbmc_autoimm: CZI COVID-19 consortium
# "Autoimmunity PBMCs", 10x 5' v1, dataset c2a461b1-0c15-4047-9fcb-1f966fe55100; same draw as above
CHECK = ["bal_lung", "retina_fovea", "liver", "gut_epithelium"]
# confirmatory round 1 (results 2026-11-30), development data since then (eval/SCRNA-DIAGNOSIS-2.md)
ROUND1 = ["c_brain_ms_oligo", "c_colon_development", "c_colorectum_stromal", "c_kidney_fetal", "c_liver_cd45neg",
          "c_lung_alveolus", "c_meninges_immune", "c_sclc_immune", "c_skin_aging", "c_ureter_immune"]
# confirmatory round 2 (results 2026-12-03); evaluated once as the less-biased check (eval/SCRNA-DIAGNOSIS-3.md)
ROUND2 = ["r2_airway", "r2_crc_epithelial", "r2_eye_nonneuronal", "r2_forebrain_organoid", "r2_heart_infarct",
          "r2_kidney_normal", "r2_medulla_sensory", "r2_muscle_vascular", "r2_retina_adult", "r2_tendon_hamstring"]
# confirmatory round 3 (results 2026-12-05), development data since then (PROTOCOL.md 2026-12-05)
ROUND3 = ["r3_breast_immune", "r3_kidney_cortex", "r3_liver_immune", "r3_lung_tip_organoid", "r3_ofc_nuclei",
          "r3_ovary", "r3_prostate", "r3_skin_psoriasis", "r3_small_intestine_fetal", "r3_tonsil"]
ALLOWED = DEV + CHECK + ROUND1 + ROUND2 + ROUND3
DATA = Path.home() / "Code/cs2680-scratch/benchanalyst-data"
CT_MIN_VOTE = 0.6


def _vote(text):
    """('label', fraction) from a CellTypist vote text 'label 75%, second 10%'."""
    first = str(text).split(",")[0].replace(" (outside the model's scope)", "").strip()
    lab, _, pct = first.rpartition(" ")
    try:
        return lab, float(pct.rstrip("%")) / 100
    except ValueError:
        return None, 0.0


def run_set(name, data_root, out_root, per_sample_qc=False, celltypist=False):
    import benchanalyst.tools_scrna  # noqa: F401  (registers the scrna_* tools)
    from benchanalyst import tools as T
    if name not in ALLOWED:
        raise SystemExit(f"{name} is not an allowed set ({ALLOWED})")
    task = data_root / f"task_scrna_{name}"
    out = out_root / name
    ws = T.Workspace(task, out)
    calls = []

    def call(tool, **args):
        t0 = time.time()
        text, err = T.execute(ws, tool, args)
        calls.append({"tool": tool, "args": {k: v for k, v in args.items() if k != "marker_sets"},
                      "error": err, "s": round(time.time() - t0, 1), "chars": len(text)})
        if err:
            raise RuntimeError(f"{name}: {tool} failed: {text[:400]}")
        try:
            return json.loads(text)
        except json.JSONDecodeError:          # cut at the tool-result limit: the model saw a truncated result
            calls[-1]["truncated"] = True
            return {"truncated": True}

    call("scrna_load", files=[f"{name}.h5ad"], sample_key="donor_id")
    qc = call("scrna_qc_summary", doublets=True)
    th = {k: v for k, v in qc["suggested_thresholds"].items() if v is not None}
    scored = not str(qc.get("doublets") or "").startswith("skipped")
    if per_sample_qc:
        call("scrna_filter", per_sample=True, remove_doublets=scored)
    else:
        call("scrna_filter", **th, remove_doublets=scored)
    proc = call("scrna_process")
    mk = call("scrna_markers")
    new_tools = "accept_suggested" in T.TOOLS["scrna_annotate"]["schema"]["function"]["parameters"]["properties"]
    ct_info = None
    if new_tools:
        if mk.get("mixed_clusters"):
            mk = call("scrna_subcluster", clusters=sorted(mk["mixed_clusters"]))
        over = {}
        if celltypist:
            ct = call("scrna_celltypist", model="auto")
            ct_info = {"model": ct.get("model"), "chosen": ct.get("chosen")}
            sug = mk.get("suggested") or {}
            for c, txt in sug.items():
                if not ("low confidence" in txt or "kept apart" in txt or "name no type" in txt):
                    continue
                v = (ct.get("votes") or {}).get(c)
                if v is None or "outside the model's scope" in v:
                    continue
                lab, frac = _vote(v)
                if lab and frac >= CT_MIN_VOTE:
                    over[c] = lab
            ct_info["overrides"] = over
        ann = call("scrna_annotate", accept_suggested=True, **({"mapping": over} if over else {}))
        if over:
            blocked = {c for f in ann.get("findings", []) if f.get("code") == "scrna.label_contradicts_markers"
                       for c in (f.get("evidence") or {}).get("clusters", [])}
            if blocked & set(over):
                over = {c: v for c, v in over.items() if c not in blocked}
                ct_info["dropped_by_lineage_check"] = sorted(blocked)
                ann = call("scrna_annotate", accept_suggested=True, **({"mapping": over} if over else {}))
    else:
        from benchanalyst.assays.scrna import CANONICAL
        ann = call("scrna_annotate", marker_sets=CANONICAL)
    call("scrna_write_table", filename="cell_labels.csv", what="cell_labels")
    truth = pd.read_csv(data_root / "labels" / f"{name}_celltypes.csv")
    pred = pd.read_csv(out / "cell_labels.csv")
    m = truth.merge(pred[["cell_id", "cell_type"]].rename(columns={"cell_type": "pred"}), on="cell_id", how="left")
    m["pred"] = m["pred"].fillna("removed").astype(str)
    k = m[m["pred"].str.lower() != "removed"]
    return {"set": name, "ari": round(adjusted_rand_score(k["cell_type"], k["pred"]), 4),
            "removed_pct": round(100 * (1 - len(k) / len(m)), 2), "n_clusters": proc["n_clusters"],
            "n_clusters_final": ann.get("n_groups", len(ann.get("clusters", [])) or None),
            "n_predicted_types": int(k["pred"].nunique()),
            "n_author_types": int(m["cell_type"].nunique()), "clustering": proc.get("clustering"),
            "max_result_chars": max(c["chars"] for c in calls), "celltypist": ct_info,
            "truncated_results": [c["tool"] for c in calls if c.get("truncated")], "calls": calls}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--sets", default=",".join(DEV), help=f"comma-separated, from {ALLOWED}")
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--per-sample-qc", action="store_true")
    ap.add_argument("--celltypist", action="store_true")
    args = ap.parse_args()
    names = [s for s in args.sets.split(",") if s]
    bad = [s for s in names if s not in ALLOWED]
    if bad:
        raise SystemExit(f"not allowed: {bad}; allowed: {ALLOWED}")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for s in names:
        t0 = time.time()
        r = run_set(s, Path(args.data), out, per_sample_qc=args.per_sample_qc, celltypist=args.celltypist)
        r["wall_s"] = round(time.time() - t0, 1)
        print(json.dumps({k: v for k, v in r.items() if k != "calls"}), flush=True)
        with open(out / "results.jsonl", "a") as fh:
            fh.write(json.dumps(r) + "\n")


if __name__ == "__main__":
    main()
