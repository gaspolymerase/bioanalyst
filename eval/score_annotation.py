"""Score scRNA cell-type annotation (make_cellxgene_task.py) against author labels.

- ari, nmi: agreement of the predicted grouping with the author labels, names ignored, on cells
  the system kept (cells labelled `removed` are scored separately).
- named_accuracy: fraction of kept cells whose predicted name resolves to exactly the author
  label's Cell Ontology ID. Names resolve through the Cell Ontology's own names and exact/related
  synonyms when --cl gives cl-basic.obo (plurals, underscores and case ignored), else through
  benchanalyst.ontology. `name_resolved` is the fraction of kept cells whose predicted name
  resolved at all.
- named_accuracy_lenient: also counts a correct broader term (the predicted ID is an ancestor of the
  author's, e.g. "leukocyte" for a T cell) as right; needs --cl.
- removed_pct: cells the system removed in QC.

    python eval/score_annotation.py --labels DATA/labels/<name>_celltypes.csv --run RUN [--cl cl-basic.obo]
"""

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from benchanalyst.ontology import Ontology  # noqa: E402


def _key(name):
    s = re.sub(r"[_\-]+", " ", str(name).lower()).strip()
    s = re.sub(r"[^a-z0-9+ ]", "", s)
    s = re.sub(r"\s+", " ", s)
    words = [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in s.split()]
    return " ".join(words)


def load_cl(path):
    """Cell Ontology: name/synonym -> id, and id -> set of ancestor ids (is_a)."""
    names, parents, cur = {}, {}, None
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if line == "[Term]":
            cur = {"id": None, "names": [], "is_a": [], "obsolete": False}
            continue
        if line.startswith("[") and line != "[Term]":
            cur = None
            continue
        if cur is None or not line:
            if cur is not None and cur["id"] and cur["id"].startswith("CL:") and not cur["obsolete"]:
                for n in cur["names"]:
                    names.setdefault(_key(n), cur["id"])
                parents[cur["id"]] = cur["is_a"]
            if not line:
                cur = None if cur is None else cur
            continue
        if line.startswith("id: "):
            cur["id"] = line[4:]
        elif line.startswith("name: "):
            cur["names"].insert(0, line[6:])
        elif line.startswith("synonym: ") and (" EXACT" in line or " RELATED" in line):
            m = re.match(r'synonym: "([^"]+)"', line)
            if m:
                cur["names"].append(m.group(1))
        elif line.startswith("is_a: "):
            cur["is_a"].append(line[6:].split()[0])
        elif line.startswith("is_obsolete: true"):
            cur["obsolete"] = True
    anc = {}

    def ancestors(i, seen=()):
        if i in anc:
            return anc[i]
        out = set()
        for p in parents.get(i, []):
            if p not in seen:
                out |= {p} | ancestors(p, seen + (i,))
        anc[i] = out
        return out
    return names, ancestors


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--cl", help="cl-basic.obo for name resolution and ontology-aware accuracy")
    args = ap.parse_args()
    truth = pd.read_csv(args.labels)
    run = Path(args.run)
    out = {"run": str(run), "n_cells": len(truth), "n_types": int(truth.cell_type.nunique())}
    p = run / "cell_labels.csv"
    if not p.exists():
        print(json.dumps(out | {"scored": False}))
        return
    pred = pd.read_csv(p)
    pred.columns = [c.strip().lower() for c in pred.columns]
    m = truth.merge(pred[["cell_id", "cell_type"]].rename(columns={"cell_type": "pred"}), on="cell_id", how="left")
    out["missing_cells"] = int(m.pred.isna().sum())
    m["pred"] = m.pred.fillna("__missing__").astype(str)
    removed = m.pred.str.lower().isin(["removed", "__missing__"])
    out["removed_pct"] = round(100 * removed.mean(), 2)
    k = m[~removed]
    out["ari"] = round(adjusted_rand_score(k.cell_type, k.pred), 4)
    out["nmi"] = round(normalized_mutual_info_score(k.cell_type, k.pred), 4)
    onto = Ontology()
    cl_names, ancestors = load_cl(args.cl) if args.cl else ({}, None)

    def resolve(name):
        hit = cl_names.get(_key(name))
        if hit is None:
            m = onto.match(name)
            hit = m["id"] if m and str(m["id"]).startswith("CL:") else None
        return hit
    ids = {name: resolve(name) for name in k.pred.unique()}
    resolved = k.pred.map(ids)
    out["name_resolved"] = round(float(resolved.notna().mean()), 4)
    out["named_accuracy"] = round(float((resolved == k.cell_type_id).mean()), 4)
    if ancestors is not None:
        ok = [p == t or (p is not None and isinstance(p, str) and p in ancestors(t))
              for p, t in zip(resolved, k.cell_type_id)]
        out["named_accuracy_lenient"] = round(float(np.mean(ok)), 4)
        out["unresolved_names"] = sorted(n for n, i in ids.items() if i is None)[:20]
    out["n_predicted_types"] = int(k.pred.nunique())
    print(json.dumps(out))


if __name__ == "__main__":
    main()
