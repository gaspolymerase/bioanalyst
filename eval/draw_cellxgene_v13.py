"""Draw the v1.3 held-out scRNA sets by the v1.2 rule (PROTOCOL.md, 2026-11-27). Metadata only: prints candidates.

Rule (applied to the CELLxGENE curation index): Homo sapiens only; every assay 10x 3'; 5,000-20,000 cells; >= 3 donors;
8-30 cell types (the `cell_type` labels the builder takes as truth); not in a collection used before; tissue not used in
any test set. Each passing dataset's tissue is the first tissue label; the 4 tissues whose best dataset has the most
cell types (ties: more donors) are taken, and within a tissue the dataset with the most types (ties: more donors).

    python eval/draw_cellxgene_v13.py [--all]
"""

import json
import re
import sys
import urllib.request

INDEX = "https://api.cellxgene.cziscience.com/curation/v1/datasets"
USED_COLLECTIONS = {   # the ten scRNA test sets so far (from their downloads' uns["citation"])
    "e5f58829-1a66-40b5-a624-9046778e74f5",   # Tabula Sapiens (ts_skin, ts_pancreas)
    "120e86b4-1195-48c5-845b-b98054105eec",   # kidney_immune
    "ab6823e0-506e-461b-b1f9-d30e69a01687",   # endometrium_immune
    "22ccff12-9a18-4b01-ba10-302df57a01f8",   # hippocampus
    "bd3f7d45-43a0-4944-8327-62d6c89e2ae1",   # dental_pulp (development)
    "30704a65-1b50-409b-9cf6-1f26bf644c99",   # bal_lung (v1.2)
    "64b24fda-6591-4ce1-89e7-33eb6c43ad7b",   # gut_epithelium (v1.2)
    "bd5230f4-cd76-4d35-9ee5-89b3e7475659",   # liver (v1.2)
    "2f4c738f-e2f3-4553-9db2-0582a38ea4dc",   # retina_fovea (v1.2)
}
# tissues of the ten sets (skin, pancreas, kidney, uterus/endometrium, hippocampus/brain, dental pulp, lung/airway,
# intestine/colon, liver, retina/eye)
USED_TISSUE = re.compile(r"skin|pancrea|islet|kidney|renal|uter|endometri|hippocamp|brain|cortex|cerebr|dental|pulp|"
                         r"tooth|lung|bronch|alveol|airway|trache|intestin|colon|ileum|jejun|duoden|rectum|caecum|"
                         r"cecum|gut|liver|hepat|retina|fovea|macula|eye|medulla oblongata|myelencephal|brainstem|pons|cerebell|"
                         r"thalam|spinal cord", re.I)


def labels(x):
    return [d.get("label", "") for d in (x or []) if isinstance(d, dict)]


def main():
    data = json.load(urllib.request.urlopen(INDEX, timeout=120))
    rows = []
    for d in data:
        org, assays = labels(d.get("organism")), labels(d.get("assay"))
        types, donors = labels(d.get("cell_type")), d.get("donor_id") or []
        tissues = labels(d.get("tissue"))
        n = d.get("cell_count") or 0
        if org != ["Homo sapiens"] or not assays or not all(a.startswith("10x 3'") for a in assays):
            continue
        if not (5000 <= n <= 20000 and len(donors) >= 3 and 8 <= len(types) <= 30):
            continue
        if d.get("collection_id") in USED_COLLECTIONS or not tissues or USED_TISSUE.search(" ".join(tissues)):
            continue
        rows.append({"tissue": tissues[0], "tissues": tissues, "types": len(types), "donors": len(donors), "cells": n,
                     "dataset_id": d.get("dataset_id"), "version_id": d.get("dataset_version_id"),
                     "collection_id": d.get("collection_id"), "title": d.get("title"), "assay": assays,
                     "dev_stage": sorted(set(labels(d.get("development_stage"))))[:3],
                     "disease": sorted(set(labels(d.get("disease"))))})
    print(f"index: {len(data)} datasets; passing the rule: {len(rows)}", file=sys.stderr)
    best = {}
    for r in sorted(rows, key=lambda r: (-r["types"], -r["donors"])):
        best.setdefault(r["tissue"], r)
    pick = sorted(best.values(), key=lambda r: (-r["types"], -r["donors"]))[:4]
    show = rows if "--all" in sys.argv else pick
    for r in sorted(show, key=lambda r: (-r["types"], -r["donors"])):
        print(json.dumps(r))


if __name__ == "__main__":
    main()
