"""How the extra fields of a DE design entered the model, and the risky ways of using a pairing or batch factor.

In bulk_de and prot_de (omics_de.build_design) both `block` and `covariates` are additive fixed effects in one linear
model; neither is limma's duplicateCorrelation (a random block effect). The difference is the coding:

- block: always a factor, one coefficient per level after the first (~ 0 + group + block). Each level's samples are
  compared within the level: the paired / blocked analysis (edgeR, DESeq2 and limma all do it this way when every
  block holds samples of the compared groups).
- covariates: a field with more than two distinct numbers is one straight-line slope (age, RIN); anything else is a
  factor, the same model as block.

So a pairing factor written with numbers (passage 3, 4, 5; mouse 1-6; plate 1-3) and given as a covariate removes only
a linear trend over its numbers, not the pairing, and the fold change can move. `design_risks` finds that, a pairing
field in the sheet that the design leaves out, and blocks seen in one group only (they add nothing to a fixed-effect
comparison).

    design_terms(design) -> {field: how it entered}
    design_risks(design, info) -> [{"kind", "field", "severity", "message", "evidence"}]
"""

import re

import numpy as np
import pandas as pd

# field names that usually mean a pairing / blocking unit or a batch
PAIRING = re.compile(r"(?i)^(passage|p(?:assage)?[_ ]?(?:no|num|number)|donor|patient|subject|individual|mouse|mice|"
                     r"animal|rat|pig|monkey|litter|cage|pair|pair[_ ]?id|block|batch|plate|run|lane|flow[_ ]?cell|"
                     r"experiment|replicate|rep|bio[_ ]?rep|culture|isolate|cell[_ ]?line|line|clone|"
                     r"family|twin|sibling|matched|match)$")


def _is_numeric_term(design, field):
    return field in design.columns


def design_terms(design):
    """{field: how it entered the model} for the block and every covariate."""
    out = {}
    if design.block:
        n = sum(1 for c in design.columns if c.startswith(design.block + ":")) + 1
        out[design.block] = (f"block: a factor ({n} levels), an additive fixed effect; each level's samples are "
                             "compared within it (paired / blocked design; not a random effect)")
    for cv in design.covariates:
        if _is_numeric_term(design, cv):
            out[cv] = "covariate: numeric, one straight-line slope over its values (centred)"
        else:
            n = sum(1 for c in design.columns if c.startswith(cv + ":")) + 1
            out[cv] = (f"covariate: a factor ({n} levels), an additive fixed effect (the same model as block={cv!r})")
    return out


def _crossed(info, field, factor, samples):
    """Table of samples per field value x group, and whether the field is crossed with the groups: at least two of
    its values, and at least half of them, occur in more than one group (a pairing with a missing partner counts)."""
    tab = pd.crosstab(info.loc[samples, field].astype(str), info.loc[samples, factor].astype(str))
    n_cross = int(((tab > 0).sum(axis=1) >= 2).sum())
    return tab, bool(len(tab) >= 2 and n_cross >= 2 and 2 * n_cross >= len(tab))


def design_risks(design, info):
    """Risky uses of a pairing/batch field in this design (list of dicts; empty when none)."""
    out = []
    samples = list(design.samples)
    info = info.copy()
    info.index = info.index.astype(str)
    info = info.loc[[s for s in samples if s in info.index]]
    if len(info) < len(samples):
        return out
    fac = design.factor
    for cv in design.covariates:
        if not _is_numeric_term(design, cv):
            continue
        tab, crossed = _crossed(info, cv, fac, samples)
        vals = pd.to_numeric(info[cv], errors="coerce")
        integer = bool(np.all(np.isclose(vals, np.round(vals))))
        one_each = bool(crossed and (tab.isin([0, 1])).all().all())
        named = bool(PAIRING.match(str(cv).strip()))
        if named or (integer and one_each):
            why = ("its name says it is a pairing/batch factor" if named else
                   "each of its values holds one sample of each group, as a pairing does")
            out.append({"kind": "pairing_as_numeric_covariate", "field": cv, "severity": "warn",
                        "message": f"{cv} entered the model as a numeric covariate: one straight-line slope over its "
                                   f"values ({', '.join(map(str, sorted(set(info[cv].astype(str)))[:6]))}), but {why}. "
                                   f"A slope removes only a linear trend in {cv}, not the pairing, and the fold "
                                   f"changes can move. If {cv} pairs or batches the samples, run the DE again with "
                                   f"block='{cv}' (one level per value, samples compared within each); keep it as a "
                                   "covariate only if a linear effect of its value is meant (dose, age).",
                        "evidence": {"field": cv, "values_by_group": tab.to_dict(), "crossed": crossed}})
    if design.block:
        tab, _ = _crossed(info, design.block, fac, samples)
        nested = [str(v) for v, row in tab.iterrows() if int((row > 0).sum()) < 2]
        if nested and len(nested) < len(tab):
            out.append({"kind": "block_partly_nested", "field": design.block, "severity": "info",
                        "message": f"{len(nested)} of {len(tab)} {design.block} levels hold samples of one group only "
                                   f"({', '.join(nested[:6])}{' ...' if len(nested) > 6 else ''}): with "
                                   f"{design.block} as a fixed block they add nothing to the comparison; it rests on "
                                   f"the {len(tab) - len(nested)} levels seen in more than one group. A random "
                                   "block effect (limma duplicateCorrelation) would use them; it is not available "
                                   "here, so say how many blocks carry the comparison.",
                        "evidence": {"field": design.block, "nested_levels": nested, "levels": len(tab)}})
    used = set(design.covariates) | ({design.block} if design.block else set()) | {fac}
    for col in info.columns:
        if col in used or not PAIRING.match(str(col).strip()):
            continue
        v = info[col]
        if v.isna().any() or (v.astype(str).str.strip() == "").any():
            continue
        tab, crossed = _crossed(info, col, fac, samples)
        if crossed and len(tab) < len(samples):
            out.append({"kind": "pairing_not_modelled", "field": col, "severity": "info",
                        "message": f"The sample information has {col} ({len(tab)} values, each in more than one "
                                   f"{fac} group), and the design leaves it out. If {col} pairs or batches the "
                                   f"samples, give it as block='{col}' (paired/blocked comparison); if it does not, "
                                   "say why it was left out.",
                        "evidence": {"field": col, "values_by_group": tab.to_dict()}})
    return out
