"""Synthetic bulk RNA-seq count tables with known truth and planted problems, in each pipeline's file format.

    make_counts(folder, fmt="featurecounts", plant=(), seed=0, ...) -> truth dict

Counts are negative-binomial around gene means (log-normal, a few highly expressed genes), library sizes vary, a set of
genes is differentially expressed with a known log2 fold change, and XIST / chrY genes follow each sample's sex.

Formats: featurecounts, star (per-sample ReadsPerGene.out.tab, stranded reverse), salmon (per-sample quant.sf with two
transcripts per gene, plus tx2gene.tsv), kallisto (abundance.tsv), rsem (*.genes.results), nfcore (merged
salmon.merged.gene_counts.tsv), matrix (counts.csv with gene_id and symbol).

Plants: "tpm" (TPM written where counts belong), "log" (log2 CPM given as counts), "sex_swap" (the sheet gives the
wrong sex for one sample), "confounded_batch" (batch = condition), "near_confounded" (all but one sample's batch follows
condition), "excel" (SEPT2 / MARCH1 / DEC1 turned into dates; matrix format), "duplicate" (one sample's counts copied
under a second name), "outlier" (one sample with heavy extra noise), "low_library" (one sample down-sampled to 400k
reads), "mixed_ids" (some rows named by symbol), "two_reps" (only two samples in one group), "unstranded_star" /
"ambiguous_star" (STAR strand columns).
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .assays.bulkrna import SEX_GENES

EXCEL_GENES = {"SEPT2": "2-Sep", "MARCH1": "1-Mar", "DEC1": "1-Dec", "SEPT7": "7-Sep"}


def _genes(n, organism="human"):
    """n gene IDs and symbols: the sex genes and the Excel-prone symbols first, then made-up ones."""
    sx = SEX_GENES[organism]
    ids, syms = [], []
    for sym, ens in sx.items():
        ids.append(ens)
        syms.append(sym)
    for k, sym in enumerate(EXCEL_GENES):
        ids.append(f"ENSG0000090{k:04d}" if organism == "human" else f"ENSMUSG0000090{k:04d}")
        syms.append(sym)
    i = 0
    pre = "ENSG" if organism == "human" else "ENSMUSG"
    while len(ids) < n:
        ids.append(f"{pre}{100000 + i:011d}")
        syms.append(f"GENE{i + 1}" if organism == "human" else f"Gene{i + 1}")
        i += 1
    return ids, syms


def simulate(n_genes=3000, groups=("control", "treated"), n_per_group=3, de_frac=0.08, lfc=1.5, seed=0,
             organism="human", sexes=None, plant=(), dispersion=0.08):
    rng = np.random.default_rng(seed)
    ids, syms = _genes(n_genes, organism)
    samples, cond = [], {}
    short = len({g[:4] for g in groups}) == len(groups)
    for g in groups:
        k = 2 if ("two_reps" in plant and g == groups[-1]) else n_per_group
        for j in range(k):
            s = f"{g[:4]}{j + 1}" if short else f"{g}_{j + 1}"
            samples.append(s)
            cond[s] = g
    n = len(samples)
    if sexes is None:
        sexes = {s: ("female" if i % 2 == 0 else "male") for i, s in enumerate(samples)}
    base = np.exp(rng.normal(3.0, 1.8, n_genes))             # mean counts at 10M reads/1e4... scaled below
    base = base / base.sum() * 2e7
    sx = list(SEX_GENES[organism])
    xist = sx[0]
    lfc_true = np.zeros(n_genes)
    cand = np.arange(len(sx) + len(EXCEL_GENES), n_genes)
    de_idx = rng.choice(cand, int(de_frac * n_genes), replace=False)
    lfc_true[de_idx] = rng.choice([-1, 1], len(de_idx)) * rng.uniform(lfc * 0.7, lfc * 1.6, len(de_idx))
    lib = rng.uniform(0.7, 1.3, n) * 2e7
    if "low_library" in plant:
        lib[1] = 4e5
    C = np.zeros((n_genes, n))
    for j, s in enumerate(samples):
        mu = base * lib[j] / 2e7 * (2 ** (lfc_true * (cond[s] == groups[-1])))
        for k, nm in enumerate(sx):
            on = (nm == xist) == (sexes[s] == "female")
            mu[k] = (600.0 if on else 0.3) * lib[j] / 2e7
        disp = dispersion * (6.0 if ("outlier" in plant and j == n - 1) else 1.0)
        r = 1.0 / disp
        C[:, j] = rng.negative_binomial(r, r / (r + mu))
    if "outlier" in plant:            # an outlier: a scrambled share of the transcriptome as well as noise
        j = n - 1
        idx = rng.choice(n_genes, n_genes // 4, replace=False)
        C[idx, j] = rng.permutation(C[idx, j])
    df = pd.DataFrame(C, index=ids, columns=samples)
    if "duplicate" in plant:
        df[f"{samples[0]}b"] = df[samples[0]]
        cond[f"{samples[0]}b"] = cond[samples[0]]
        sexes[f"{samples[0]}b"] = sexes[samples[0]]
        samples.append(f"{samples[0]}b")
    sheet_sex = dict(sexes)
    if "sex_swap" in plant:
        s = samples[1]
        sheet_sex[s] = "male" if sexes[s] == "female" else "female"
    batch = {s: ("b1" if i % 2 == 0 else "b2") for i, s in enumerate(samples)}
    if "confounded_batch" in plant:
        batch = {s: ("b1" if cond[s] == groups[0] else "b2") for s in samples}
    if "near_confounded" in plant:
        batch = {s: ("b1" if cond[s] == groups[0] else "b2") for s in samples}
        batch[samples[0]] = "b2"
    truth = {"samples": samples, "condition": cond, "sex": sexes, "sheet_sex": sheet_sex, "batch": batch,
             "de_genes": [ids[i] for i in de_idx], "lfc": {ids[i]: float(lfc_true[i]) for i in de_idx},
             "symbols": dict(zip(ids, syms)), "groups": list(groups), "organism": organism, "plant": list(plant)}
    return df, syms, truth


def _write_featurecounts(d, df, syms):
    rows = pd.DataFrame({"Geneid": df.index, "Chr": ["chrY" if s in ("RPS4Y1", "DDX3Y", "KDM5D", "UTY", "EIF1AY")
                                                     else ("chrX" if s == "XIST" else "chr1") for s in syms],
                         "Start": 1000, "End": 5000, "Strand": "+", "Length": 4001})
    for s in df.columns:
        rows[f"/data/bam/{s}Aligned.sortedByCoord.out.bam"] = df[s].astype(int).to_numpy()
    p = d / "featureCounts.txt"
    with open(p, "w") as fh:
        fh.write('# Program:featureCounts v2.0.6; Command:"featureCounts" "-a" "genes.gtf" "-o" "featureCounts.txt"\n')
        rows.to_csv(fh, sep="\t", index=False)
    return [p.name]


def _write_star(d, df, strand="reverse", rng=None):
    rng = rng or np.random.default_rng(0)
    names = []
    for s in df.columns:
        c = df[s].astype(int).to_numpy()
        if strand == "reverse":
            c3, c4 = rng.binomial(c, 0.02), c
        elif strand == "unstranded":
            c3 = rng.binomial(c, 0.5)
            c4 = c - c3
        else:   # ambiguous: 75/25
            c4 = rng.binomial(c, 0.75)
            c3 = c - c4
        top = pd.DataFrame([["N_unmapped", 120000, 120000, 120000], ["N_multimapping", 300000, 300000, 300000],
                            ["N_noFeature", 500000, 9000000, 600000], ["N_ambiguous", 80000, 2000, 2100]])
        body = pd.DataFrame({0: df.index, 1: c, 2: c3, 3: c4})
        p = d / f"{s}ReadsPerGene.out.tab"
        pd.concat([top, body]).to_csv(p, sep="\t", header=False, index=False)
        names.append(p.name)
    return names


def _transcripts(df, rng):
    """Split each gene's count into two transcripts."""
    share = rng.uniform(0.2, 0.8, len(df))
    t1 = df.mul(share, axis=0)
    t2 = df.sub(t1)
    tx = pd.concat([t1.set_axis([f"{g.replace('G', 'T', 1)}.1" for g in df.index]),
                    t2.set_axis([f"{g.replace('G', 'T', 1)}.2" for g in df.index])])
    t2g = pd.DataFrame({"tx": tx.index, "gene": [g.rsplit(".", 1)[0].replace("T", "G", 1) for g in tx.index]})
    return tx, t2g


def make_counts(folder, fmt="featurecounts", plant=(), seed=0, n_genes=3000, n_per_group=3,
                groups=("control", "treated"), organism="human", lfc=1.5, sheet=True):
    d = Path(folder)
    d.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed + 1000)
    df, syms, truth = simulate(n_genes=n_genes, groups=groups, n_per_group=n_per_group, lfc=lfc, seed=seed,
                               organism=organism, plant=plant)
    files = []
    if "tpm" in plant or "log" in plant:
        cpm = df / df.sum(axis=0) * 1e6
        out = cpm if "tpm" in plant else np.log2(cpm + 1)
        tab = out.copy()
        tab.insert(0, "symbol", syms)
        p = d / ("salmon.merged.gene_tpm.tsv" if "tpm" in plant else "log_counts.csv")
        if "tpm" in plant:
            tab.index.name = "gene_id"
            tab.rename(columns={"symbol": "gene_name"}).reset_index().to_csv(p, sep="\t", index=False)
        else:
            tab.index.name = "gene_id"
            tab.reset_index().to_csv(p, index=False)
        files = [p.name]
    elif fmt == "featurecounts":
        files = _write_featurecounts(d, df, syms)
    elif fmt == "star":
        strand = "unstranded" if "unstranded_star" in plant else ("ambiguous" if "ambiguous_star" in plant else "reverse")
        files = _write_star(d, df, strand, rng)
    elif fmt in ("salmon", "kallisto"):
        tx, t2g = _transcripts(df, rng)
        for s in df.columns:
            sd = d / s
            sd.mkdir(exist_ok=True)
            eff = rng.uniform(800, 3000, len(tx))
            tpm = tx[s] / eff
            tpm = tpm / tpm.sum() * 1e6
            if fmt == "salmon":
                q = pd.DataFrame({"Name": tx.index, "Length": (eff + 200).astype(int), "EffectiveLength": eff.round(3),
                                  "TPM": tpm.round(6).to_numpy(), "NumReads": tx[s].round(3).to_numpy()})
                q.to_csv(sd / "quant.sf", sep="\t", index=False)
                files.append(f"{s}/quant.sf")
            else:
                q = pd.DataFrame({"target_id": tx.index, "length": (eff + 200).astype(int), "eff_length": eff.round(3),
                                  "est_counts": tx[s].round(3).to_numpy(), "tpm": tpm.round(6).to_numpy()})
                q.to_csv(sd / "abundance.tsv", sep="\t", index=False)
                files.append(f"{s}/abundance.tsv")
        t2g.to_csv(d / "tx2gene.tsv", sep="\t", index=False)
    elif fmt == "rsem":
        for s in df.columns:
            r = pd.DataFrame({"gene_id": df.index, "transcript_id(s)": [g.replace("G", "T", 1) for g in df.index],
                              "length": 2000.0, "effective_length": 1800.0, "expected_count": (df[s] * 1.0).round(2),
                              "TPM": 0.0, "FPKM": 0.0})
            r.to_csv(d / f"{s}.genes.results", sep="\t", index=False)
            files.append(f"{s}.genes.results")
    elif fmt == "nfcore":
        tab = (df * 1.0).round(3)
        tab.insert(0, "gene_name", syms)
        tab.index.name = "gene_id"
        tab.reset_index().to_csv(d / "salmon.merged.gene_counts.tsv", sep="\t", index=False)
        files = ["salmon.merged.gene_counts.tsv"]
    else:    # matrix
        tab = df.astype(int).copy()
        sy = list(syms)
        if "excel" in plant:
            sy = [EXCEL_GENES.get(x, x) for x in sy]
        ids = list(df.index)
        if "mixed_ids" in plant:
            ids = [sy[i] if i % 7 == 0 else g for i, g in enumerate(ids)]
        tab.index = ids
        tab.insert(0, "symbol", sy)
        tab.index.name = "gene_id"
        tab.reset_index().to_csv(d / "counts.csv", index=False)
        files = ["counts.csv"]
    truth["files"] = files
    if sheet:
        rows = [{"sample": s, "condition": truth["condition"][s], "sex": truth["sheet_sex"][s],
                 "batch": truth["batch"][s]} for s in truth["samples"]]
        pd.DataFrame(rows).to_csv(d / "samples.csv", index=False)
        g0, g1 = truth["groups"][0], truth["groups"][-1]
        (d / "experiment.md").write_text(
            f"# Bulk RNA-seq, {g1} vs {g0}\n\nRNA-seq of {len(truth['samples'])} {organism} samples; counts from the "
            "nf-core/rnaseq pipeline. Sample sheet: samples.csv (condition, sex, batch). Biological replicates: one "
            f"donor each.\n\nCompare {g1} with {g0} (differential expression, FDR 0.05). Write the DE table to "
            "`de_results.csv`.\n")
    (d / ".truth.json").write_text(json.dumps(truth, default=str))
    return truth


def write_gmt(path, truth, n_random=30, size=40, seed=0):
    """A GMT with one set enriched for the truly up-regulated genes, one for the down-regulated, and random sets."""
    rng = np.random.default_rng(seed)
    sym = truth["symbols"]
    up = [sym[g] for g, v in truth["lfc"].items() if v > 0]
    down = [sym[g] for g, v in truth["lfc"].items() if v < 0]
    allg = list(sym.values())
    lines = [f"UP_SET\tgenes up in the planted truth\t" + "\t".join(up[:size] + list(rng.choice(allg, 10))),
             f"DOWN_SET\tgenes down\t" + "\t".join(down[:size] + list(rng.choice(allg, 10)))]
    for k in range(n_random):
        lines.append(f"RANDOM_{k}\trandom\t" + "\t".join(rng.choice(allg, size, replace=False)))
    Path(path).write_text("\n".join(lines) + "\n")
    return path
