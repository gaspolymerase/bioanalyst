"""Lineage vetoes and subtype refinement for scRNA cell-type names (panels in scrna_panels.json).

Lineage vetoes. A name of a lineage needs that lineage's markers in the cluster, measured as the share of the cluster's
cells that detect them (composition-independent, unlike z-scores across all cells): an immune name needs PTPRC (CD45)
in at least `gate_min` of the cells (plasma cells and microglia, which carry it low, need their own markers instead) and
its sub-lineage's markers; epithelial, endothelial, mural and neuronal names need their lineage's markers; a
glutamatergic name is vetoed where GABAergic markers are clearly up and glutamatergic ones are not, and the reverse.
A lineage's presence in a cluster is the mean detection of its two best-detected markers.

Subtype refinement. Each family (endothelial, stromal, lymphoid, myeloid, B lineage, neural, kidney, airway and
intestinal epithelium) refines a few broad names (`parents`) into subtypes scored from their own panels. A subtype's
score in a group is the mean, over its four best markers, of half the share of cells detecting the marker and half its
detection above the family's median group (so it works in a dataset of one subtype and separates subtypes in a mixed
one), minus half the mean detection of its negative markers. The best subtype is taken when it scores at least
SUB_MIN and leads the next by SUB_MARGIN; otherwise the broad name stays. Level-2 families (PBMC subsets: naive / memory T and B cells,
CD56bright / CD56dim NK, cDC1 / cDC2; blood and lymphoid-organ data only) then refine a level-1 subtype by the same rule. Panels and thresholds come from the
literature (sources in the panel file), not from evaluation labels.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

PANELS_FILE = Path(__file__).with_name("scrna_panels.json")
PRESENT_MIN = 0.2          # a lineage is present when its two best markers are detected in >= 20% of the cells
PRESENT_STRONG = 0.5       # and clearly expressed from 50% and above PRESENT_RATIO x any other lineage's presence
PRESENT_RATIO = 0.6        # (then the composition-dependent z-score check cannot veto it)
NEURON_OPPOSITE_MIN = 0.4  # glutamatergic vs GABAergic: the other class's markers clearly up ...
NEURON_OWN_MAX = 0.25      # ... the named class's markers not ...
NEURON_GAP = 0.25          # ... by this margin
SUB_MIN = 0.3              # a subtype is named when it scores at least this
SUB_MARGIN = 0.08          # and leads the next subtype by this
SUB_TOP = 4                # markers per subtype that count (its best-detected ones)
SUB_CONFIRM = 0.15         # a subtype counts as present in a group from this score (no lead needed): it keeps a
                           # reference subtype, and names a group left broad after its family's others
MIN_GENES_FOR_ABSENCE = 5000   # a panel gene missing from data with this many genes counts as not detected
AMBIENT_MIN_CELLS = 30     # groups with fewer cells do not set the ambient floor (ambient_corrected)
DEVELOPING_WORDS = ("post-fertilization", "carnegie", "embryo", "fetal", "foetal", "gestation", "organoid")


@lru_cache(maxsize=1)
def panels():
    return json.loads(PANELS_FILE.read_text())


def panels_version():
    return panels()["version"]


def lineage_of(label):
    """Lineage key a cell-type name belongs to (scrna_panels.json lineage_words, first match; words match at the
    start of a word), or None."""
    low = str(label).lower()
    for words, lin in panels()["lineage_words"]:
        if any(re.search(r"(?<![a-z0-9])" + re.escape(w), low) for w in words):
            return lin
    return None


def neuron_class(label):
    lin = lineage_of(label)
    return lin if lin in ("glutamatergic", "GABAergic") else None


def panel_genes():
    """Every gene of the lineage panels and subtype families."""
    p = panels()
    genes = set()
    for e in p["lineages"].values():
        genes |= set(e["markers"]) | ({e["gate"]} if e.get("gate") else set())
    for f in p["families"].values():
        for e in f["subtypes"].values():
            genes |= set(e["markers"]) | set(e.get("neg", ()))
    return genes


def detection_table(X, var_names, groups, genes, n_vars=None):
    """(P, M): share of each group's cells detecting each gene, and mean expression; groups x genes DataFrames. Genes
    not in the data are absent columns, except when the data hold many genes (then they count as never detected)."""
    from .scrna_reference import _natural, group_stats
    upper = {}
    for g in var_names:
        upper.setdefault(str(g).upper(), g)
    want = sorted({str(g).upper() for g in genes})
    have = [g for g in want if g in upper]
    groups = pd.Series(np.asarray(groups).astype(str))
    names = sorted(groups.unique(), key=_natural)
    codes = groups.map({g: i for i, g in enumerate(names)}).to_numpy()
    col = {g: i for i, g in enumerate(var_names)}
    if have:
        P, _, M = group_stats(X[:, [col[upper[g]] for g in have]], codes, len(names))
    else:
        P = M = np.zeros((len(names), 0))
    Pd = pd.DataFrame(P, index=names, columns=have)
    Md = pd.DataFrame(M, index=names, columns=have)
    if (n_vars or len(var_names)) >= MIN_GENES_FOR_ABSENCE:
        miss = [g for g in want if g not in Pd.columns]
        if miss:
            Pd = pd.concat([Pd, pd.DataFrame(0.0, index=names, columns=miss)], axis=1)
            Md = pd.concat([Md, pd.DataFrame(0.0, index=names, columns=miss)], axis=1)
    Pd.attrs["n"] = dict(zip(names, np.bincount(codes, minlength=len(names)).tolist()))   # cells per group
    return Pd, Md


def lineage_presence(P):
    """groups x lineages: mean detection of each lineage's two best-detected markers (lineages with a gene in P), plus
    a column 'gate:<gene>' with the immune gate gene's detection."""
    out = {}
    for lin, e in panels()["lineages"].items():
        g = [m for m in e["markers"] if m in P.columns]
        if not g:
            continue
        top = np.sort(P[g].to_numpy(), axis=1)[:, ::-1][:, :2]
        out[lin] = top.mean(1)
        if e.get("gate") and e["gate"] in P.columns:
            out[f"gate:{e['gate']}"] = P[e["gate"]].to_numpy()
    return pd.DataFrame(out, index=P.index)


MAJOR = ("immune", "epithelial", "endothelial", "mural", "fibroblast", "neuron")


def best_lineage(row):
    """(lineage, presence) of the most present major lineage (immune counts only with its gate gene)."""
    cand = {}
    for lin in MAJOR:
        if lin not in row.index:
            continue
        v = float(row[lin])
        if lin == "immune":
            gate = panels()["lineages"]["immune"]["gate"]
            v = min(v, float(row.get(f"gate:{gate}", v)))
        cand[lin] = v
    if not cand:
        return None, 0.0
    lin = max(cand, key=cand.get)
    return lin, cand[lin]


def veto(label, row):
    """Why a cluster's markers rule out this name (a dict: lineage, reason, genes), or None. row: one row of
    lineage_presence."""
    lin = lineage_of(label)
    if lin is None or row is None:
        return None
    L = panels()["lineages"]
    e = L.get(lin)
    if e is None or e.get("no_veto"):
        return None
    chain = [lin] + ([e["parent"]] if e.get("parent") else [])
    gate_spec = L["immune"]
    for c in chain:
        ce = L[c]
        if c == "immune" or ce.get("parent") == "immune":
            if ce.get("no_gate") or e.get("no_gate"):
                continue
            col = f"gate:{gate_spec['gate']}"
            if col in row.index and row[col] < gate_spec["gate_min"]:
                return {"lineage": lin, "reason": f"{gate_spec['gate']} (CD45, on every nucleated immune cell) is "
                        f"detected in {100 * row[col]:.0f}% of its cells (an immune name needs >= "
                        f"{100 * gate_spec['gate_min']:.0f}%)", "genes": [gate_spec["gate"]]}
            break
    if lin in ("glutamatergic", "GABAergic"):
        other = "GABAergic" if lin == "glutamatergic" else "glutamatergic"
        if lin in row.index and other in row.index and row[other] >= NEURON_OPPOSITE_MIN and \
                row[lin] < NEURON_OWN_MAX and row[other] - row[lin] >= NEURON_GAP:
            return {"lineage": lin, "reason": f"{other} markers ({', '.join(L[other]['markers'][:5])}) are detected in "
                    f"{100 * row[other]:.0f}% of its cells and {lin} markers ({', '.join(e['markers'][:5])}) in "
                    f"{100 * row[lin]:.0f}%", "genes": L[other]["markers"][:5], "other": other}
    # a glutamatergic or GABAergic name is vetoed by the other class's markers, not by its own panel missing (cerebellar
    # granule cells are glutamatergic with few of the panel's cortical genes; round-2 medulla); the neuron rule below
    # still needs neuronal markers
    if lin in row.index and lin not in ("immune", "glutamatergic", "GABAergic") and row[lin] < PRESENT_MIN:
        return {"lineage": lin, "reason": f"its {lin} markers ({', '.join(e['markers'][:5])}) are detected in "
                f"{100 * row[lin]:.0f}% of its cells (best two; a {lin} name needs >= {100 * PRESENT_MIN:.0f}%)",
                "genes": e["markers"][:5]}
    if e.get("parent") == "neuron" and "neuron" in row.index and row["neuron"] < PRESENT_MIN and lin in row.index \
            and row[lin] < PRESENT_MIN:
        return {"lineage": lin, "reason": f"neither neuronal ({', '.join(L['neuron']['markers'][:4])}) nor {lin} "
                f"markers are detected (best two in {100 * row['neuron']:.0f}% of its cells)",
                "genes": L["neuron"]["markers"][:4]}
    return None


def is_developing(stage_text, P=None):
    """Developing tissue (fetal stage words in the metadata), or neural progenitors seen in the data: a group where
    EOMES (intermediate progenitors exist only in the developing cortex) or both SOX2 and PAX6 together with MKI67 are
    detected in >= 30% / 20% of the cells."""
    low = str(stage_text or "").lower()
    if any(w in low for w in DEVELOPING_WORDS):
        return True
    if P is None:
        return False
    if "EOMES" in P.columns and (P["EOMES"] >= 0.3).any():
        return True
    need = ["SOX2", "PAX6", "MKI67"]
    if all(g in P.columns for g in need):
        return bool(((P["SOX2"] >= 0.3) & (P["PAX6"] >= 0.3) & (P["MKI67"] >= 0.2)).any())
    return False


def family_of(label, tags=(), developing=False, level=1):
    """(family key, family dict) whose parents include this name (tissue-specific families only for their tissue).
    Level-1 families refine broad names; level-2 families (level: 2 in the panel file) refine a level-1 subtype further
    (CD4 T into naive / central memory / effector memory). At level 1 a level-2 subtype name counts as its family's
    first parent, so 'naive B cell' and 'memory B cell' are one B-lineage family for the mixed-cluster rules."""
    import os
    tags = set(tags or ())
    for k, f in panels()["families"].items():
        if f.get("level", 1) != level:
            continue
        if f.get("tissues") and not (set(f["tissues"]) & tags):
            continue
        if k == "skin_epidermis" and "no_new_types" in os.environ.get("BA_SCRNA_ABLATE", ""):
            continue          # evaluation switch (eval/SCRNA-DIAGNOSIS-4.md ablations)
        if label in f["parents"] or label in f["subtypes"]:
            return k, f
    if level == 1:
        for f in panels()["families"].values():
            if f.get("level", 1) == 2 and label in f["subtypes"] and label not in f["parents"]:
                return family_of(f["parents"][0], tags, developing, 1)
    return None, None


def family_subtypes(fam, tags=(), developing=False):
    tags = set(tags or ())
    out = {}
    for t, e in fam["subtypes"].items():
        if e.get("tissues") and not (set(e["tissues"]) & tags):
            continue
        if t in fam.get("developing_only", ()) and not developing:
            continue
        out[t] = e
    return out


def ambient_corrected(P):
    """Detection above the ambient floor: (P - floor) / (1 - floor), floor = the lowest detection of the gene in any
    group of the dataset. Very abundant transcripts are detected in cells that do not express them (ambient RNA:
    round-2 airway detected SCGB1A1 and SCGB3A1 in 98-100% of every cluster, fibroblasts and basal cells included, so
    every airway cluster scored as club cells and basal cells were penalised for 'club' genes). Without ambient-level
    expression the floor is ~0 and nothing changes. Off with BA_SCRNA_ABLATE=no_ambient."""
    import os
    if P.empty or len(P.index) < 3 or "no_ambient" in os.environ.get("BA_SCRNA_ABLATE", ""):
        return P
    # groups too small to estimate a detection rate (an 8-cell cluster in round 2's airway) do not set the floor
    n = P.attrs.get("n") or {}
    big = [g for g in P.index if n.get(g, AMBIENT_MIN_CELLS) >= AMBIENT_MIN_CELLS]
    floor = (P.loc[big] if len(big) >= 2 else P).min(axis=0)
    out = ((P - floor) / (1.0 - floor).clip(lower=1e-6)).clip(lower=0.0)
    out.attrs = dict(P.attrs)
    return out


def subtype_scores(P, groups, fam, tags=(), developing=False):
    """groups x subtypes scores of one family over the given groups (rows of P), the module docstring's rule."""
    subs = family_subtypes(fam, tags, developing)
    groups = [g for g in groups if g in P.index]
    if not groups or not subs:
        return pd.DataFrame(index=groups)
    Pf = ambient_corrected(P).loc[groups]
    med = Pf.median(axis=0)
    out = {}
    for t, e in subs.items():
        mk = [m for m in e["markers"] if m in Pf.columns]
        if len(mk) < 2:
            continue
        ev = 0.5 * Pf[mk] + 0.5 * (Pf[mk] - med[mk]).clip(lower=0)
        top = np.sort(ev.to_numpy(), axis=1)[:, ::-1][:, :SUB_TOP].mean(1)
        neg = [m for m in e.get("neg", ()) if m in Pf.columns]
        pen = 0.5 * Pf[neg].mean(axis=1).to_numpy() if neg else 0.0
        out[t] = top - pen
    return pd.DataFrame(out, index=groups)


def pick_subtype(srow):
    """(subtype, score, margin, runner-up) for one group's subtype scores, or None when no subtype is clear."""
    if srow is None or not len(srow):
        return None
    s = srow.sort_values(ascending=False)
    best, top = s.index[0], float(s.iloc[0])
    nxt = float(s.iloc[1]) if len(s) > 1 else 0.0
    second = s.index[1] if len(s) > 1 else None
    if top >= SUB_MIN and top - nxt >= SUB_MARGIN:
        return best, top, top - nxt, second
    return None


def subtype_markers(P, group, fam, subtype, k=3):
    e = fam["subtypes"][subtype]
    mk = [m for m in e["markers"] if m in P.columns]
    return [(m, float(P.loc[group, m])) for m in sorted(mk, key=lambda m: -P.loc[group, m])[:k]]


def sources_of(keys):
    src = panels()["sources"]
    return [src.get(k, k) for k in keys]
