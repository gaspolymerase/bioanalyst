"""Draw the confirmatory sets by the rules in eval/CONFIRMATORY.md (round 1), eval/CONFIRMATORY-2.md (round 2),
eval/CONFIRMATORY-3.md (round 3) and eval/CONFIRMATORY-4.md (round 4), each registered before this script ran for it.
Metadata only.

    python eval/draw_confirmatory.py scrna            # round 1: prints the 10 datasets (JSON lines) and the passing count
    python eval/draw_confirmatory.py seaad QUANT.xlsx # round 1: prints the 12 donors (bucket checked)
    python eval/draw_confirmatory.py scrna --round 2  # round 2: round 1's collections excluded too, seed 20261202
    python eval/draw_confirmatory.py seaad QUANT.xlsx --round 2   # round 2: the next 12 donors after round 1's
    python eval/draw_confirmatory.py --round 3 --write-exclusions # round 3: write the two exclusion lists; no draw
    python eval/draw_confirmatory.py --round 3 --dry-run          # round 3: counts and removed collections; no draw
    python eval/draw_confirmatory.py --round 3                    # round 3: the draw, once both lists are committed
    python eval/draw_confirmatory.py --round 4 --write-exclusions # round 4: as round 3, with round 3's collections
    python eval/draw_confirmatory.py --round 4 --dry-run          #   excluded too, seed 20261212 and its own two lists
    python eval/draw_confirmatory.py --round 4                    #   (round4_*.txt); 10 drawn, or all if fewer pass

Round 3 (scRNA only) reads the CellTypist training sources from benchanalyst/assays/celltypist_models.json (--models
for the copy at another version) and the collections' publications from CELLxGENE's curation API (collections
endpoint). It draws only when the two committed lists (round3_excluded_celltypist_dois.txt,
round3_unresolved_studies.txt) still agree with the json and the API, and are committed unchanged. Round 4 does the
same with round4_excluded_celltypist_dois.txt and round4_unresolved_studies.txt. If fewer than 10 collections pass in
round 4, all of them are drawn; with fewer than 6 it refuses (CONFIRMATORY-4.md: the round is not run).
"""

import argparse
import datetime
import hashlib
import json
import re
import subprocess
import sys
import unicodedata
import urllib.request
from pathlib import Path

import numpy as np

INDEX = "https://api.cellxgene.cziscience.com/curation/v1/datasets"
COLLECTIONS = "https://api.cellxgene.cziscience.com/curation/v1/collections"
BUCKET = "https://sea-ad-quantitative-neuropathology.s3.us-west-2.amazonaws.com"
HERE = Path(__file__).resolve().parent
MODELS = HERE.parent / "benchanalyst" / "assays" / "celltypist_models.json"
DOI_FILE = HERE / "round3_excluded_celltypist_dois.txt"
STUDIES_FILE = HERE / "round3_unresolved_studies.txt"
DOI_FILE_R4 = HERE / "round4_excluded_celltypist_dois.txt"
STUDIES_FILE_R4 = HERE / "round4_unresolved_studies.txt"
USED_COLLECTIONS = {   # every scRNA set so far: 2026-11-04 (5) + development (1) + v1.2 (4) + v1.3 (4)
    "e5f58829-1a66-40b5-a624-9046778e74f5", "120e86b4-1195-48c5-845b-b98054105eec",
    "ab6823e0-506e-461b-b1f9-d30e69a01687", "22ccff12-9a18-4b01-ba10-302df57a01f8",
    "bd3f7d45-43a0-4944-8327-62d6c89e2ae1",
    "30704a65-1b50-409b-9cf6-1f26bf644c99", "64b24fda-6591-4ce1-89e7-33eb6c43ad7b",
    "bd5230f4-cd76-4d35-9ee5-89b3e7475659", "2f4c738f-e2f3-4553-9db2-0582a38ea4dc",
    "065ad318-59fd-4f8c-b4b1-66caa7665409", "4b54248f-2165-477c-a027-dd55082e8818",
    "579203e2-182f-47bc-8230-7aa47247e2a4",
}
V12_SIX = ["H20.33.031", "H21.33.022", "H21.33.009", "H20.33.028", "H21.33.041", "H20.33.015"]
V13_SIX = ["H21.33.027", "H21.33.033", "H20.33.030", "H20.33.035", "H21.33.037", "H21.33.018"]
# round 1's 10 sets (CONFIRMATORY.md), collections looked up in the index by their dataset version ids on 2026-12-02
ROUND1_COLLECTIONS = {
    "74e10dc4-cbb2-4605-a189-8a1cd8e44d8c", "981b0c87-76d0-4edf-b201-58c52b5cd2f0",   # c_liver_cd45neg, c_kidney_fetal
    "4d82bd8e-8827-410b-8fc7-685b7dd92585", "16c1e722-96ae-4bf6-b408-cd7f8918484f",   # c_colorectum_stromal, c_brain_ms_oligo
    "c353707f-09a4-4f12-92a0-cb741e57e5f0", "62e8f058-9c37-48bc-9200-e767f318a8ec",   # c_skin_aging, c_sclc_immune
    "af286675-7167-4816-a907-c72d41b73d37", "7d66d871-091f-4602-9f42-85f86d2853e0",   # c_ureter_immune, c_meninges_immune
    "03cdc7f4-bd08-49d0-a395-4487c0e5a168", "60358420-6055-411d-ba4f-e8ac80682a2e",   # c_lung_alveolus, c_colon_development
}
# round 2's 10 sets (CONFIRMATORY-2-DATA.md), collections looked up in the index by their dataset version ids on
# 2026-12-04 (all 10 still there at the recorded versions, each in the collection CONFIRMATORY-2-DATA.md records)
ROUND2_COLLECTIONS = {
    "1cbfb478-2c7f-4d15-b522-9f74e9fe52a8", "3472f32d-4a33-48e2-aad5-666d4631bf4c",   # r2_crc_epithelial, r2_retina_adult
    "2d40e6a7-f2fd-49ba-9db9-6b97e4c6dad5", "283d65eb-dd53-496d-adb7-7570c7caa443",   # r2_muscle_vascular, r2_medulla_sensory
    "10d0c48e-0a15-406f-9d5e-40a2dda6e705", "8191c283-0816-424b-9b61-c3e1d6258a77",   # r2_forebrain_organoid, r2_heart_infarct
    "d2684035-a36e-458e-96af-8e37930bfdf6", "939769a8-d8d2-4d01-abfc-55699893fd49",   # r2_tendon_hamstring, r2_eye_nonneuronal
    "6ff3401b-d72c-4940-a00c-3f0792397082", "1df8c90d-d299-4b2e-a54d-a5a80f36e780",   # r2_airway, r2_kidney_normal
}
# round 3's 10 sets (CONFIRMATORY-3-DATA.md, its collection column), in draw order
ROUND3_COLLECTIONS = {
    "2d42fb2f-e635-466e-a2f4-9ea34f2e0feb", "7651ac1a-f947-463a-9223-a9e408a41989",   # r3_lung_tip_organoid, r3_small_intestine_fetal
    "b1fd6a09-eb76-44ca-822d-68318548094c", "9a71db9e-687f-41f0-b88e-544eb1314ef6",   # r3_skin_psoriasis, r3_liver_immune
    "3a2af25b-2338-4266-aad3-aa8d07473f50", "9b02383a-9358-4f0f-9795-a891ec523bcc",   # r3_tonsil, r3_kidney_cortex
    "e2a4a67f-6a18-431a-ab9c-6e77dd31cc80", "2902f08c-f83c-470e-a541-e463e25e5058",   # r3_prostate, r3_ovary
    "48259aa8-f168-4bf5-b797-af8e88da6637", "59c9ecfe-c47d-4a6a-bab0-895cc0c1942b",   # r3_breast_immune, r3_ofc_nuclei
}
ROUND1_DONORS = ["H21.33.044", "H20.33.037", "H20.33.012", "H21.33.029", "H21.33.006", "H20.33.043",
                 "H21.33.011", "H20.33.039", "H21.33.021", "H21.33.004", "H20.33.034", "H21.33.031"]
# the per-dataset scRNA filters: assay label prefixes (every assay must start with one), cells, minimum donors, types
RULE_R12 = dict(assays=("10x 3'",), cells=(5000, 20000), donors=3, types=(8, 30))            # CONFIRMATORY(-2).md
RULE_R3 = dict(assays=("10x 3'", "10x 5'"), cells=(3000, 40000), donors=3, types=(8, 30))    # CONFIRMATORY-3.md
ROUNDS = {   # round: scRNA seed, filters, collections excluded, SEA-AD donors to continue after (in the v1.2 order)
    1: dict(seed=20261127, rule=RULE_R12, exclude=USED_COLLECTIONS, after=V13_SIX),
    2: dict(seed=20261202, rule=RULE_R12, exclude=USED_COLLECTIONS | ROUND1_COLLECTIONS, after=ROUND1_DONORS),
    3: dict(seed=20261204, rule=RULE_R3, exclude=USED_COLLECTIONS | ROUND1_COLLECTIONS | ROUND2_COLLECTIONS,
            after=None),   # no SEA-AD in round 3; the CellTypist exclusions are applied by round3()
    4: dict(seed=20261212, rule=RULE_R3,
            exclude=USED_COLLECTIONS | ROUND1_COLLECTIONS | ROUND2_COLLECTIONS | ROUND3_COLLECTIONS,
            after=None),   # CONFIRMATORY-4.md: round 3's rule and exclusions, round 3's sets excluded too
}
LISTED = (3, 4)          # the rounds with the CellTypist exclusion lists, the dry run and round3()
MIN_SETS = {4: 6}        # round 4: all passing collections if fewer than 10, none (not run) if fewer than 6


def lists(rnd):
    """The two exclusion lists of a round (module globals, so tests can point them elsewhere)."""
    return (DOI_FILE, STUDIES_FILE) if rnd == 3 else (DOI_FILE_R4, STUDIES_FILE_R4)
# Round 3: the CellTypist training studies that have no DOI in celltypist_models.json, keyed by how their "study" text
# starts, with the first author and year(s) each is matched on (CONFIRMATORY-3.md: "matches, by first author and
# year"). A study the json gives no first author or year for has no key: the rule has nothing to match it on, and the
# written list says so. `authors` (any year) and `titles` (words in a collection's title) only add collections listed
# for information; they never exclude. unresolved_studies() stops if a DOI-less study is missing here.
UNRESOLVED = {
    "Voigt 2019": dict(keys=[("Voigt", 2019)],
                       note="the json leaves open which Voigt 2019 paper it is (PNAS RPE/choroid or Exp Eye Res "
                            "fovea/periphery); first author and year cover either"),
    "HCA Immune 2018": dict(keys=[], titles=["Census of Immune Cells"],
                            note="a Human Cell Atlas data release (Census of Immune Cells: bone marrow, cord blood), "
                                 "not a paper: no first author to match on"),
    "Natri 2023": dict(keys=[("Natri", 2023)], note="the json cites it as a 2023 bioRxiv preprint"),
    "Unpublished:": dict(keys=[("Jain", 2021), ("Misharin", 2021)], authors=["Nawijn", "Banovich", "Kropski"],
                         note="unpublished HLCA data. Jain_Misharin_2021 is matched on both names in its label, with "
                              "its year. Nawijn and Banovich/Kropski have no year in the json; they are pooled with "
                              "Vieira Braga 2019 and Habermann 2020, whose DOIs are in the DOI list"),
    "Brazovskaja 2021/2024": dict(keys=[("Brazovskaja", 2021), ("Brazovskaja", 2024)],
                                  note="both years the json gives (2021, and Nat Commun 2024)"),
    "Winkler 2022": dict(keys=[("Winkler", 2022)], note=""),
    "Allen Institute": dict(keys=[], titles=["SEA-AD"],
                            note="Allen Institute reference data (Human MTG 10x, SEA-AD): no first author or year in "
                                 "the json"),
}


def labels(x):
    return [d.get("label", "") for d in (x or []) if isinstance(d, dict)]


def fetch(url):
    return json.load(urllib.request.urlopen(url, timeout=120))


def passing(data, assays=("10x 3'",), cells=(5000, 20000), donors=3, types=(8, 30)):
    """The index entries that pass the per-dataset filters (organism, assays, cells, donors, author cell types)."""
    rows = []
    for d in data:
        a, t, dn = labels(d.get("assay")), labels(d.get("cell_type")), d.get("donor_id") or []
        if labels(d.get("organism")) != ["Homo sapiens"] or not a or not all(x.startswith(assays) for x in a):
            continue
        if not (cells[0] <= (d.get("cell_count") or 0) <= cells[1] and len(dn) >= donors
                and types[0] <= len(t) <= types[1]):
            continue
        rows.append({"dataset_id": d["dataset_id"], "version_id": d.get("dataset_version_id"),
                     "collection_id": d.get("collection_id"), "title": d.get("title"), "cells": d.get("cell_count"),
                     "types": len(t), "donors": len(dn), "tissue": labels(d.get("tissue"))[:3], "assay": a})
    return rows


def one_per_collection(rows):
    """{collection id: its dataset with the most types, then more donors, then the lower dataset id}."""
    best = {}
    for r in sorted(rows, key=lambda r: (-r["types"], -r["donors"], r["dataset_id"])):
        best.setdefault(r["collection_id"], r)
    return best


def draw(pool, n, seed):
    """n datasets without replacement from the pool sorted by dataset id, with numpy.random.default_rng(seed)."""
    pool = sorted(pool, key=lambda r: r["dataset_id"])
    return [pool[i] for i in np.random.default_rng(seed).choice(len(pool), n, replace=False)]


def scrna(n=10, seed=20261127, exclude=USED_COLLECTIONS, rule=RULE_R12, data=None):
    """Rounds 1 and 2: prints the drawn datasets (JSON lines) and the counts (stderr)."""
    data = fetch(INDEX) if data is None else data
    rows = [r for r in passing(data, **rule) if r["collection_id"] not in exclude]
    pool = list(one_per_collection(rows).values())
    pick = draw(pool, n, seed)
    print(f"index {len(data)}; passing {len(rows)}; one per collection {len(pool)}; drawn {n}", file=sys.stderr)
    for r in pick:
        print(json.dumps(r))
    return pick


# ---- round 3: the CellTypist exclusions ----

def norm_doi(x):
    x = (x or "").strip().lower()
    for p in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/", "doi:"):
        if x.startswith(p):
            x = x[len(p):]
    return x


def norm_name(x):
    """A surname without case, accents, spaces, hyphens or other non-letters (Litviňuková = litvinukova)."""
    return re.sub(r"[^a-z]", "", unicodedata.normalize("NFKD", x or "").encode("ascii", "ignore").decode().lower())


def publication(col):
    """A collection's publication from the collections endpoint: DOI, first author, year and a short citation."""
    pm = col.get("publisher_metadata") or {}
    authors = [a for a in pm.get("authors") or [] if isinstance(a, dict)]
    first = (authors[0].get("family") or authors[0].get("name") or "") if authors else ""
    year = pm.get("published_year")
    cite = f"{first}{' et al.' if len(authors) > 1 else ''} ({year}) {pm.get('journal') or ''}".strip() if first else ""
    return dict(doi=norm_doi(col.get("doi")), first=first, year=year, citation=cite)


def celltypist_dois(models):
    """{DOI: [models]} for every CellTypist training source with a DOI."""
    out = {}
    for name, m in models["models"].items():
        for s in m.get("training_sources") or []:
            if s.get("doi"):
                out.setdefault(norm_doi(s["doi"]), set()).add(name)
    return {k: sorted(v) for k, v in sorted(out.items())}


def unresolved_studies(models, table=UNRESOLVED):
    """The training studies without a DOI, each with its models and its entry in `table` (keys, note, info)."""
    found = {}
    for name, m in models["models"].items():
        for s in m.get("training_sources") or []:
            if not s.get("doi"):
                found.setdefault(s["study"], set()).add(name)
    out = []
    for study, names in sorted(found.items()):
        hits = [k for k in table if study.startswith(k)]
        if len(hits) != 1:
            raise ValueError(f"CellTypist training study without a DOI, {'not in' if not hits else 'twice in'} "
                             f"UNRESOLVED: {study!r}")
        e = table[hits[0]]
        out.append(dict(study=study, models=sorted(names), keys=list(e.get("keys", [])),
                        authors=list(e.get("authors", [])), titles=list(e.get("titles", [])), note=e.get("note", "")))
    return out


def match_unresolved(studies, collections):
    """Adds to each study the collections it matches by first author and year ("matches") and, for information
    only, the collections with a key's first author in another year, an `authors` name or a `titles` word."""
    pubs = [(c, publication(c)) for c in collections]
    for s in studies:
        keys = {(norm_name(a), y) for a, y in s["keys"]}
        names = {norm_name(a) for a, _ in s["keys"]}
        s["matches"] = [c for c, p in pubs if p["first"] and (norm_name(p["first"]), p["year"]) in keys]
        hit = {c["collection_id"] for c in s["matches"]}
        s["other_years"] = [c for c, p in pubs if p["first"] and norm_name(p["first"]) in names
                            and c["collection_id"] not in hit]
        extra = {norm_name(a) for a in s["authors"]}
        s["info_authors"] = [c for c, p in pubs if p["first"] and norm_name(p["first"]) in extra]
        s["info_titles"] = [c for c in collections if any(w.lower() in (c.get("name") or "").lower() for w in s["titles"])]
    return studies


def source_only_dois(models, dois):
    """Model source DOIs that are not training sources, and models that list no training studies (information)."""
    src = {}
    for name, m in models["models"].items():
        d = norm_doi(m.get("source"))
        if d.startswith("10.") and d not in dois:
            src.setdefault(d, []).append(name)
    bare = [name for name, m in models["models"].items() if not m.get("training_sources")]
    return src, bare


def round3(data, collections, models, exclude=ROUNDS[3]["exclude"], rule=RULE_R3, table=UNRESOLVED):
    """The round-3 (and round-4: pass its exclude) pool and each exclusion step, without drawing. Steps run in the
    order of CONFIRMATORY-3.md: collections used so far, CellTypist training-source DOIs, unresolved training studies
    by first author and year."""
    rows = passing(data, **rule)
    best = one_per_collection(rows)
    cols = {c["collection_id"]: c for c in collections}
    missing = sorted(set(best) - set(cols))
    if missing:   # the publication of a passing collection must be known, or the CellTypist rules cannot be applied
        raise ValueError(f"passing collections not in the collections endpoint: {missing}")
    dois = celltypist_dois(models)
    studies = match_unresolved(unresolved_studies(models, table), collections)
    by_ay = {}
    for s in studies:
        for c in s["matches"]:
            by_ay.setdefault(c["collection_id"], []).append(s["study"])
    left, steps = dict(best), []

    def step(name, ids):
        before = len(left)
        removed = [cid for cid in sorted(left) if cid in ids]
        for cid in removed:
            del left[cid]
        steps.append(dict(name=name, before=before, after=len(left), removed=removed))

    step("used", set(exclude))
    step("doi", {cid for cid in left if publication(cols[cid])["doi"] in dois})
    step("author_year", set(by_ay))
    return dict(rows=rows, best=best, pool=list(left.values()), steps=steps, dois=dois, studies=studies,
                cols=cols, by_ay=by_ay, models=models)


# ---- round 3: the two lists committed before the draw ----

def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _col_line(c):
    p = publication(c)
    return " | ".join([c["collection_id"], p["citation"] or "no publication", p["doi"] or "no DOI", c.get("name") or ""])


def doi_text(dois, models, collections, models_path, today, rnd=3):
    src, bare = source_only_dois(models, dois)
    by_doi = {}
    for c in collections:
        by_doi.setdefault(publication(c)["doi"], []).append(c)
    out = [
        f"# Round {rnd} (eval/CONFIRMATORY-{rnd}.md), CellTypist exclusion by DOI: a dataset is excluded when its collection's",
        "# publication DOI (CELLxGENE curation API, collections endpoint) is one of the DOIs below.",
        "# The DOIs are every training source with a DOI in benchanalyst/assays/celltypist_models.json",
        f"# ({len(models['models'])} models; sha256 {sha256(models_path)}).",
        "# One DOI per line (lower case; DOIs are compared without case), a tab, then the models trained on that study.",
        f"# Written by `python eval/draw_confirmatory.py --round {rnd} --write-exclusions`, {today}.",
    ]
    out += [f"{d}\t{', '.join(m)}" for d, m in dois.items()]
    out += ["#", "# For information only (outside the rule; nothing below is excluded):"]
    for d, names in sorted(src.items()):
        cs = "; ".join(_col_line(c) for c in by_doi.get(d, [])) or "no CELLxGENE collection has it"
        out.append(f"# - model source DOI that is not a training source: {d} ({', '.join(names)}). CELLxGENE: {cs}")
    for name in bare:
        m = models["models"][name]
        out.append(f"# - model with no training studies listed: {name} ({m.get('training_sources_note', 'none listed')};"
                   f" source {m.get('source')})")
    return "\n".join(out) + "\n"


def studies_text(studies, collections, models_path, today, rnd=3):
    out = [
        f"# Round {rnd} (eval/CONFIRMATORY-{rnd}.md), CellTypist exclusion by first author and year: a dataset is excluded when",
        "# its collection's publication matches, by first author and year, a CellTypist training study whose DOI is not",
        "# resolved in benchanalyst/assays/celltypist_models.json",
        f"# (sha256 {sha256(models_path)}).",
        "# First author and year: the collection's publisher_metadata (first author's family name, or a consortium's",
        f"# name; published_year) from CELLxGENE's curation API, collections endpoint ({len(collections)} collections).",
        "# Names are compared without case, accents, spaces or hyphens.",
        "# Per study: the study as the json gives it, its models, what it is matched on, and its matching collections.",
        "# The 'match:' lines are the exclusion (the draw stops if they no longer agree with the API). Lines starting",
        "# 'for information' are not excluded.",
        f"# Written by `python eval/draw_confirmatory.py --round {rnd} --write-exclusions`, {today}.",
    ]
    for s in studies:
        on = "; ".join(f"first author {a}, year {y}" for a, y in s["keys"]) or \
            "nothing (no first author or year in the json, so the rule cannot match this study)"
        out += ["", f"study: {s['study']}", f"models: {', '.join(s['models'])}", f"match on: {on}"]
        out += [f"match: {_col_line(c)}" for c in s["matches"]] or ["match: none"]
        for c in s["other_years"]:
            out.append(f"for information, same first author in another year (not matched): {_col_line(c)}")
        if s["authors"]:
            got = [_col_line(c) for c in s["info_authors"]] or ["none"]
            out += [f"for information, collections with first author {' or '.join(s['authors'])} (any year): {g}"
                    for g in got]
        for w in s["titles"]:
            got = [_col_line(c) for c in s["info_titles"] if w.lower() in (c.get("name") or "").lower()] or ["none"]
            out += [f"for information, collections whose title contains '{w}': {g}" for g in got]
        if s["note"]:
            out.append(f"note: {s['note']}")
    return "\n".join(out) + "\n"


def read_doi_file(path):
    return {norm_doi(ln.split("\t")[0]) for ln in Path(path).read_text().splitlines() if ln.strip() and not ln.startswith("#")}


def read_studies_file(path):
    """(the studies listed, the collection ids on their 'match:' lines)."""
    studies, ids = set(), set()
    for ln in Path(path).read_text().splitlines():
        if ln.startswith("study: "):
            studies.add(ln[len("study: "):])
        elif ln.startswith("match: "):
            first = ln[len("match: "):].split(" | ")[0].strip()
            if first and first != "none":
                ids.add(first)
    return studies, ids


def check_lists(res, doi_file=DOI_FILE, studies_file=STUDIES_FILE):
    """Problems with the written lists: missing, or no longer what the json and the API give."""
    problems = []
    for p in (doi_file, studies_file):
        if not Path(p).exists():
            problems.append(f"{Path(p).name} is missing (write it with --write-exclusions and commit it)")
    if problems:
        return problems
    have, want = read_doi_file(doi_file), set(res["dois"])
    if have != want:
        problems.append(f"{Path(doi_file).name} differs from the json: extra {sorted(have - want)}, "
                        f"missing {sorted(want - have)}")
    studies, ids = read_studies_file(studies_file)
    want = {s["study"] for s in res["studies"]}
    if studies != want:
        problems.append(f"{Path(studies_file).name} lists other studies than the json: extra {sorted(studies - want)}, "
                        f"missing {sorted(want - studies)}")
    want = set(res["by_ay"])
    if ids != want:
        problems.append(f"{Path(studies_file).name} matches other collections than the API now: extra "
                        f"{sorted(ids - want)}, missing {sorted(want - ids)}")
    return problems


def uncommitted(paths):
    """The paths that are untracked or differ from HEAD (git)."""
    bad = []
    for p in paths:
        tracked = subprocess.run(["git", "-C", str(HERE), "ls-files", "--error-unmatch", str(p)],
                                 capture_output=True).returncode == 0
        clean = subprocess.run(["git", "-C", str(HERE), "diff", "--quiet", "HEAD", "--", str(p)],
                               capture_output=True).returncode == 0
        if not (tracked and clean):
            bad.append(Path(p).name)
    return bad


def report(res, data, collections, models_path, out=None, rnd=3):
    """The dry run: counts before and after each exclusion and the collections each removed. Never draws."""
    out = out or sys.stdout
    cols, rows, best = res["cols"], res["rows"], res["best"]
    title = lambda cid: (cols.get(cid) or {}).get("name") or "(not in the collections endpoint)"   # noqa: E731
    w = lambda s="": print(s, file=out)   # noqa: E731
    w(f"round {rnd} dry run: index {len(data)} datasets, collections endpoint {len(collections)} collections; "
      f"celltypist_models.json sha256 {sha256(models_path)}")
    w(f"passing the dataset filters (Homo sapiens; every assay 10x 3' or 10x 5'; 3,000-40,000 cells; >= 3 donors; "
      f"8-30 cell types): {len(rows)} datasets in {len(best)} collections")
    groups = [("earlier sets", USED_COLLECTIONS), ("round 1", ROUND1_COLLECTIONS), ("round 2", ROUND2_COLLECTIONS),
              ("round 3", ROUND3_COLLECTIONS)]
    names = {"used": "collections used so far (USED_COLLECTIONS: the 12 collections of the sets before round 1; "
                     "round 1's 10; round 2's 10" + ("; round 3's 10)" if rnd == 4 else ")"),
             "doi": f"CellTypist training-source DOIs ({len(res['dois'])} DOIs)",
             "author_year": "unresolved CellTypist training studies, by first author and year"}
    for s in res["steps"]:
        w(f"- {names[s['name']]}: {s['before']} -> {s['after']} collections (removed {len(s['removed'])})")
        for cid in s["removed"]:
            if s["name"] == "used":
                why = next((g for g, ids in groups if cid in ids), "excluded")
            elif s["name"] == "doi":
                d = publication(cols[cid])["doi"]
                why = f"{d}: {', '.join(res['dois'][d])}"
            else:
                why = "; ".join(st.split(" (")[0] for st in res["by_ay"][cid])
            w(f"    {cid}  {title(cid)}  [{why}]")
        if s["name"] == "used":
            gone = sorted(set(ROUNDS[rnd]["exclude"]) - set(best))
            if gone:
                w(f"    (excluded collections with no dataset passing the filters: {len(gone)})")
    pool = res["pool"]
    n = draw_size(rnd, len(pool))
    w(f"pool: {len(pool)} collections, one dataset each. The draw takes "
      + (f"{n} of them" if n else f"none (fewer than {MIN_SETS.get(rnd)} pass: the round is not run)")
      + f" with numpy.random.default_rng({ROUNDS[rnd]['seed']}); not run (--dry-run).")
    left = {r["collection_id"] for r in pool}
    nodoi = sorted(cid for cid in left if not publication(cols.get(cid, {}))["doi"])
    w(f"for information, kept: {len(nodoi)} pool collections have no publication DOI in CELLxGENE, so neither "
      f"CellTypist rule can test them" + ("" if not nodoi else ":"))
    for cid in nodoi:
        w(f"    {cid}  {title(cid)}")
    src, _ = source_only_dois(res["models"], res["dois"])
    for s in res["studies"]:
        for c in s["other_years"] + s["info_authors"] + s["info_titles"]:
            if c["collection_id"] in left:
                p = publication(c)
                w(f"for information, kept: {c['collection_id']}  {c.get('name')}  [{p['citation']}; near "
                  f"'{s['study'].split(' (')[0]}', not a first-author-and-year match]")
    for d, ns in src.items():
        for cid in left:
            if publication(cols.get(cid, {}))["doi"] == d:
                w(f"for information, kept: {cid}  {title(cid)}  [source DOI of {', '.join(ns)}, not a training source]")


def draw_size(rnd, pool):
    """How many datasets a round draws from a pool of this size: round 3 always 10; round 4 10, or all if fewer pass,
    and 0 (not run) below MIN_SETS."""
    if rnd not in MIN_SETS:
        return 10
    return min(10, pool) if pool >= MIN_SETS[rnd] else 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", nargs="?", default="scrna", choices=["scrna", "seaad"])
    ap.add_argument("quant", nargs="?", help="the SEA-AD quantification workbook (seaad only)")
    ap.add_argument("--round", type=int, choices=sorted(ROUNDS), default=1)
    ap.add_argument("--dry-run", action="store_true",
                    help="rounds 3-4: counts before and after each exclusion and what each removed; no draw")
    ap.add_argument("--write-exclusions", action="store_true",
                    help="rounds 3-4: write the two exclusion lists (commit them before the draw); no draw")
    ap.add_argument("--models", default=str(MODELS), help="rounds 3-4: celltypist_models.json (default: this checkout's)")
    a = ap.parse_args(argv)
    r = ROUNDS[a.round]
    if a.round not in LISTED:
        if a.dry_run or a.write_exclusions:
            ap.error("--dry-run and --write-exclusions are for --round 3 and --round 4")
        if a.stage == "scrna":
            scrna(seed=r["seed"], exclude=r["exclude"], rule=r["rule"])
        else:
            if not a.quant:
                ap.error("seaad needs QUANT.xlsx")
            seaad(a.quant, after=r["after"])
        return
    if a.stage != "scrna":
        ap.error(f"round {a.round} draws scRNA datasets only (CONFIRMATORY-{a.round}.md)")
    doi_file, studies_file = lists(a.round)
    models = json.loads(Path(a.models).read_text())
    data, collections = fetch(INDEX), fetch(COLLECTIONS)
    res = round3(data, collections, models, exclude=r["exclude"], rule=r["rule"])
    if a.write_exclusions:
        today = datetime.date.today().isoformat()
        doi_file.write_text(doi_text(res["dois"], models, collections, a.models, today, a.round))
        studies_file.write_text(studies_text(res["studies"], collections, a.models, today, a.round))
        print(f"wrote {doi_file.name} ({len(res['dois'])} DOIs) and {studies_file.name} "
              f"({len(res['studies'])} studies, {len(res['by_ay'])} matching collections)")
    problems = check_lists(res, doi_file, studies_file)
    if a.dry_run or a.write_exclusions:
        if a.dry_run:
            report(res, data, collections, a.models, rnd=a.round)
        bad = [] if problems else uncommitted([doi_file, studies_file])
        print("exclusion lists: " + ("; ".join(problems) if problems else
                                      "agree with the json and the API" +
                                      (f"; not committed yet: {', '.join(bad)}" if bad else "; committed")))
        return
    bad = uncommitted([doi_file, studies_file])
    if problems or bad:
        sys.exit("refusing to draw: " + "; ".join(problems + [f"{b} is not committed unchanged" for b in bad]))
    n = draw_size(a.round, len(res["pool"]))
    if not n:
        sys.exit(f"round {a.round} is not run: {len(res['pool'])} collections pass, fewer than {MIN_SETS[a.round]} "
                 f"(CONFIRMATORY-{a.round}.md)")
    pick = draw(res["pool"], n, r["seed"])
    s = res["steps"]
    print(f"index {len(data)}; passing {len(res['rows'])} datasets in {len(res['best'])} collections; "
          + "; ".join(f"after {x['name']} {x['after']}" for x in s) + f"; drawn {n}", file=sys.stderr)
    for x in pick:
        print(json.dumps(x))


def has_neun_slide(donor):
    xml = urllib.request.urlopen(f"{BUCKET}/?list-type=2&prefix=middle-temporal-gyrus/{donor}/", timeout=60).read().decode()
    keys = re.findall(r"<Key>([^<]*)</Key>", xml)
    svs = [k for k in keys if "NEUN" in k.upper() and k.endswith(".svs")]
    ann = [k for k in keys if "NEUN" in k.upper() and k.endswith(".annotations")]
    return (svs[0].split("/")[2] if svs and ann else None)


def seaad(quant, n=12, after=V13_SIX):
    import pandas as pd
    col, layers = "number of NeuN positive cells per area", ["Layer1", "Layer2", "Layer3", "Layer4", "Layer5-6"]
    q = pd.read_excel(quant, sheet_name="MTG")
    ok = q[q[col].notna()]
    donors = sorted(ok["Donor ID"].astype(str).unique())
    pool = [d for d in donors if d != "H20.33.001"]
    heldout = sorted(str(d) for d in np.random.default_rng(0).choice(pool, 12, replace=False))
    rest = [d for d in pool if d not in heldout]
    order = [str(d) for d in np.random.default_rng(1).permutation(rest)]
    complete = {d for d in rest if set(layers) <= set(ok.loc[ok["Donor ID"].astype(str) == d, "analysis region"].astype(str))}
    start = max(order.index(d) for d in after) + 1
    got, skipped = [], []
    for d in order[start:]:
        if d not in complete:
            skipped.append((d, "incomplete layers"))
            continue
        slide = has_neun_slide(d)
        if slide is None:
            skipped.append((d, "no NeuN slide"))
            continue
        got.append((d, slide))
        if len(got) == n:
            break
    print(f"start after {order[start - 1]}; skipped {skipped}", file=sys.stderr)
    for d, s in got:
        print(json.dumps({"donor": d, "slide": s}))


if __name__ == "__main__":
    main()
