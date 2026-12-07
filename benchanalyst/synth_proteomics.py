"""Synthetic proteomics search-engine outputs with known truth and planted problems.

    make_proteins(folder, fmt="maxquant", plant=(), seed=0, ...) -> truth dict

log2 abundances per protein (normal around 24, SD 2.5), a set of proteins with a known log2 fold change between the
groups, sample noise, and missing values below a detection limit (MNAR: the lower the abundance, the likelier missing).
Contaminants (CON__ keratins, trypsin, albumin) and decoys (REV__) are mixed in.

Formats: maxquant (proteinGroups.txt with LFQ intensity / Intensity, flags, peptides; TMT with plex="tmt"), diann
(report.pg_matrix.tsv), diann_report (report.tsv, long), fragpipe (combined_protein.tsv), spectronaut (long protein
report), matrix (proteins.csv).

Plants: "contaminant_heavy" (one sample's keratins x60), "few_ids" (one sample loses half its identifications),
"missing_by_group" (the second group has many more missing values), "imputation_hits" (proteins present in the second
group only, at low intensity: significant only after down-shift imputation), "log" (the table holds log2 values),
"confounded_batch" (batch = condition), "two_reps", "single_peptides" (a share of groups with one peptide), "tmt"
(MaxQuant TMT reporter intensities in two plexes with a reference channel each).
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

AA = "ACDEFGHIKLMNPQRSTVWY"


def _accession(rng, i):
    return f"P{i:05d}" if i < 99999 else f"Q{i % 99999:05d}"


def simulate(n_proteins=1500, groups=("control", "treated"), n_per_group=3, de_frac=0.08, lfc=1.5, seed=0, plant=(),
             species=None):
    rng = np.random.default_rng(seed)
    samples, cond = [], {}
    for g in groups:
        k = 2 if ("two_reps" in plant and g == groups[-1]) else n_per_group
        for j in range(k):
            s = f"{g[:4]}_{j + 1}"
            samples.append(s)
            cond[s] = g
    n = len(samples)
    acc = [_accession(rng, i + 1) for i in range(n_proteins)]
    genes = [f"PRT{i + 1}" for i in range(n_proteins)]
    sp = np.array(["human"] * n_proteins, dtype=object)
    lfc_true = np.zeros(n_proteins)
    if species:      # {"human": (frac, lfc), "yeast": ..., "ecoli": ...}: a mixed-proteome benchmark
        fr = np.array([v[0] for v in species.values()])
        lab = rng.choice(list(species), n_proteins, p=fr / fr.sum())
        sp = lab.astype(object)
        lfc_true = np.array([species[x][1] for x in lab], float)
        de_idx = np.where(lfc_true != 0)[0]
    else:
        de_idx = rng.choice(n_proteins, int(de_frac * n_proteins), replace=False)
        lfc_true[de_idx] = rng.choice([-1, 1], len(de_idx)) * rng.uniform(lfc * 0.7, lfc * 1.5, len(de_idx))
    mu = rng.normal(24, 2.5, n_proteins)
    L = np.zeros((n_proteins, n))
    for j, s in enumerate(samples):
        L[:, j] = mu + lfc_true * (cond[s] == groups[-1]) + rng.normal(0, 0.25, n_proteins) + rng.normal(0, 0.15)
    # MNAR missingness: P(missing) = logistic((21.5 - value) / 0.7)
    pm = 1 / (1 + np.exp(-(21.5 - L) / 0.7))
    if "missing_by_group" in plant:
        pm[:, [j for j, s in enumerate(samples) if cond[s] == groups[-1]]] += 0.18
    if "few_ids" in plant:
        pm[:, 0] += 0.45
    miss = rng.random(L.shape) < np.clip(pm, 0, 1)
    hits = []
    if "imputation_hits" in plant:
        k = 25
        idx = rng.choice(np.setdiff1d(np.arange(n_proteins), de_idx), k, replace=False)
        for i in idx:
            L[i] = rng.normal(23.5, 0.2, n)
            for j, s in enumerate(samples):
                miss[i, j] = cond[s] == groups[0] or (rng.random() < 0.15 and cond[s] == groups[-1])
        hits = [acc[i] for i in idx]
    I = np.where(miss, np.nan, 2 ** L)
    df = pd.DataFrame(I, columns=samples)
    peptides = rng.integers(1, 40, n_proteins)
    peptides[peptides < 3] = 2
    if "single_peptides" in plant:
        peptides[rng.choice(n_proteins, n_proteins // 10, replace=False)] = 1
    ann = pd.DataFrame({"acc": acc, "gene": genes, "peptides": peptides, "species": sp,
                        "contaminant": False, "decoy": False})
    # contaminants and decoys
    cont = []
    for g, lvl in (("KRT1", 27), ("KRT10", 26.5), ("KRT2", 25.5), ("KRT9", 25), ("TRYP_PIG", 26), ("ALBU_BOVIN", 25)):
        row = 2 ** rng.normal(lvl, 0.4, n)
        if "contaminant_heavy" in plant and g.startswith("KRT"):
            row[1] *= 60
        cont.append((f"CON__{g}", g if g.startswith("KRT") else "", row))
    rows = []
    for name, g, row in cont:
        rows.append({"acc": name, "gene": g, "peptides": 8, "species": "", "contaminant": True, "decoy": False,
                     **dict(zip(samples, row))})
    for k in range(12):
        row = np.where(rng.random(n) < 0.5, np.nan, 2 ** rng.normal(20.5, 1, n))
        rows.append({"acc": f"REV__P{90000 + k}", "gene": "", "peptides": 1, "species": "", "contaminant": False,
                     "decoy": True, **dict(zip(samples, row))})
    full = pd.concat([pd.concat([ann, df], axis=1), pd.DataFrame(rows)], ignore_index=True)
    batch = {s: ("b1" if i % 2 == 0 else "b2") for i, s in enumerate(samples)}
    if "confounded_batch" in plant:
        batch = {s: ("b1" if cond[s] == groups[0] else "b2") for s in samples}
    truth = {"samples": samples, "condition": cond, "batch": batch, "groups": list(groups),
             "de_proteins": [acc[i] for i in de_idx], "lfc": {acc[i]: float(lfc_true[i]) for i in de_idx},
             "imputation_hits": hits, "plant": list(plant)}
    return full, truth


def _zero(x):
    return x.fillna(0)


def make_proteins(folder, fmt="maxquant", plant=(), seed=0, n_proteins=1500, n_per_group=3,
                  groups=("control", "treated"), species=None, sheet=True, lfc=1.5):
    d = Path(folder)
    d.mkdir(parents=True, exist_ok=True)
    full, truth = simulate(n_proteins=n_proteins, groups=groups, n_per_group=n_per_group, seed=seed, plant=plant,
                           species=species, lfc=lfc)
    samples = truth["samples"]
    vals = full[samples]
    if "log" in plant:
        vals = np.log2(vals)
    if species:
        sp_tag = {"human": "_HUMAN", "yeast": "_YEAST", "ecoli": "_ECOLI"}
        names = [f"{g}{sp_tag.get(s, '')}" if s else g for g, s in zip(full["gene"], full["species"])]
    else:
        names = [f"{g}_HUMAN" if g and not c else g for g, c in zip(full["gene"], full["contaminant"])]
    if fmt == "maxquant" and "tmt" in plant:
        cols = {}
        for i, s in enumerate(samples):
            plex = "TMT1" if i % 2 == 0 else "TMT2"
            cols[f"Reporter intensity corrected {i // 2 + 1} {plex}"] = _zero(full[s])
        ref = full[samples].mean(axis=1)
        cols[f"Reporter intensity corrected {len(samples) // 2 + 2} TMT1"] = _zero(ref * 1.1)
        cols[f"Reporter intensity corrected {len(samples) // 2 + 2} TMT2"] = _zero(ref * 0.9)
        tab = pd.DataFrame({"Protein IDs": full["acc"], "Majority protein IDs": full["acc"],
                            "Protein names": names, "Gene names": full["gene"], "Peptides": full["peptides"],
                            "Razor + unique peptides": full["peptides"], "Only identified by site": "",
                            "Reverse": np.where(full["decoy"], "+", ""),
                            "Potential contaminant": np.where(full["contaminant"], "+", ""), **cols})
        tab.to_csv(d / "proteinGroups.txt", sep="\t", index=False)
        truth["files"] = ["proteinGroups.txt"]
        truth["tmt_reference"] = [f"TMT1_{len(samples) // 2 + 2}", f"TMT2_{len(samples) // 2 + 2}"]
    elif fmt == "maxquant":
        tab = pd.DataFrame({"Protein IDs": full["acc"], "Majority protein IDs": full["acc"], "Protein names": names,
                            "Gene names": full["gene"], "Peptides": full["peptides"],
                            "Razor + unique peptides": full["peptides"], "Unique peptides": full["peptides"],
                            "Only identified by site": "", "Reverse": np.where(full["decoy"], "+", ""),
                            "Potential contaminant": np.where(full["contaminant"], "+", "")})
        tab["Only identified by site"] = np.where(np.arange(len(tab)) % 97 == 5, "+", "")
        for s in samples:
            tab[f"Intensity {s}"] = _zero(vals[s] * 1.3)
        for s in samples:
            tab[f"LFQ intensity {s}"] = _zero(vals[s])
        tab["id"] = np.arange(len(tab))
        tab.to_csv(d / "proteinGroups.txt", sep="\t", index=False)
        truth["files"] = ["proteinGroups.txt"]
    elif fmt == "diann":
        pg = full["acc"]
        tab = pd.DataFrame({"Protein.Group": pg, "Protein.Ids": pg, "Protein.Names": names, "Genes": full["gene"],
                            "First.Protein.Description": ""})
        for s in samples:
            tab[f"D:\\runs\\{s}.raw"] = vals[s]
        tab.to_csv(d / "report.pg_matrix.tsv", sep="\t", index=False)
        truth["files"] = ["report.pg_matrix.tsv"]
    elif fmt == "diann_report":
        rows = []
        for i, r in full.iterrows():
            for s in samples:
                v = vals.at[i, s]
                if not np.isfinite(v):
                    continue
                for k in range(min(int(r["peptides"]), 3)):
                    rows.append({"Run": f"{s}", "Protein.Group": r["acc"], "Protein.Ids": r["acc"],
                                 "Protein.Names": names[i], "Genes": r["gene"], "PG.MaxLFQ": v,
                                 "Q.Value": 0.001, "PG.Q.Value": 0.002, "Stripped.Sequence": f"PEPT{i}K{k}",
                                 "Precursor.Id": f"PEPT{i}K{k}2"})
        rep = pd.DataFrame(rows)
        rep.to_csv(d / "report.tsv", sep="\t", index=False)
        truth["files"] = ["report.tsv"]
    elif fmt == "fragpipe":
        prot = [("contam_" if c else ("rev_" if dc else "sp|")) + f"{a}|{g}" for a, g, c, dc in
                zip(full["acc"], names, full["contaminant"], full["decoy"])]
        tab = pd.DataFrame({"Protein": prot, "Protein ID": full["acc"], "Entry Name": names, "Gene": full["gene"],
                            "Protein Length": 400, "Organism": "Homo sapiens", "Description": "",
                            "Combined Total Peptides": full["peptides"], "Combined Spectral Count": full["peptides"] * 3})
        for s in samples:
            tab[f"{s} Spectral Count"] = 3
            tab[f"{s} Intensity"] = _zero(vals[s] * 1.2)
            tab[f"{s} MaxLFQ Intensity"] = _zero(vals[s])
        tab.to_csv(d / "combined_protein.tsv", sep="\t", index=False)
        truth["files"] = ["combined_protein.tsv"]
    elif fmt == "spectronaut":
        rows = []
        for i, r in full.iterrows():
            for s in samples:
                v = vals.at[i, s]
                rows.append({"R.FileName": f"{s}.raw", "R.Condition": truth["condition"][s],
                             "PG.ProteinGroups": r["acc"], "PG.Genes": r["gene"],
                             "PG.Quantity": v if np.isfinite(v) else "Filtered"})
        pd.DataFrame(rows).to_csv(d / "spectronaut_report.tsv", sep="\t", index=False)
        truth["files"] = ["spectronaut_report.tsv"]
    else:
        tab = vals.copy()
        tab.insert(0, "gene", full["gene"])
        tab.insert(0, "protein", full["acc"])
        tab.to_csv(d / "proteins.csv", index=False)
        truth["files"] = ["proteins.csv"]
    if sheet:
        smp = truth["samples"] + list(truth.get("tmt_reference", []))
        rows = []
        for s in smp:
            if s in truth["condition"]:
                rows.append({"sample": s, "condition": truth["condition"][s], "batch": truth["batch"][s]})
        if fmt == "maxquant" and "tmt" in plant:
            ch = {}
            for i, s in enumerate(samples):
                plex = "TMT1" if i % 2 == 0 else "TMT2"
                ch[f"{plex}_{i // 2 + 1}"] = s
            truth["tmt_names"] = ch
            rows = [{"sample": k, "condition": truth["condition"][v], "batch": truth["batch"][v]} for k, v in ch.items()]
        pd.DataFrame(rows).to_csv(d / "samples.csv", index=False)
        g0, g1 = truth["groups"][0], truth["groups"][-1]
        (d / "experiment.md").write_text(
            f"# Proteomics, {g1} vs {g0}\n\nLabel-free quantification of {len(truth['samples'])} samples "
            f"({truth['files'][0]}). Sample sheet: samples.csv (condition, batch). Biological replicates: one culture "
            f"each.\n\nCompare {g1} with {g0} (differential abundance, FDR 0.05). Write the result table to "
            "`proteins_de.csv`.\n")
    (d / ".truth.json").write_text(json.dumps(truth, default=str))
    return truth
