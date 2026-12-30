"""Round 5 (group L, round-4 next plan 3): the proteomics writer. prot_write_table tested_only= keeps the tested
protein groups only; the DE table carries every gene name of a group (genes); gene names come from another protein
table of the same search (the DIA-NN pg_matrix's Genes column) when the loaded table has none. Synthetic data
(synth_proteomics)."""

import json

import pandas as pd

import benchanalyst.tools_proteomics  # noqa: F401  (registers the prot_ tools)
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import proteomics
from benchanalyst.synth_proteomics import make_proteins


def _matrix_without_genes(d):
    """proteins.csv: the pg_matrix's protein groups and intensities, no gene column (an export that drops it)."""
    pg = pd.read_csv(d / "report.pg_matrix.tsv", sep="\t")
    runs = [c for c in pg.columns if c.startswith("D:")]
    m = pg[["Protein.Group"] + runs].rename(columns={"Protein.Group": "protein"})
    m.columns = ["protein"] + [c.split("\\")[-1].rsplit(".", 1)[0] for c in runs]
    m.to_csv(d / "proteins.csv", index=False)
    return pg


def _run_tools(ws, calls):
    out = {}
    for name, args in calls:
        txt, err = T.execute(ws, name, args)
        assert not err, (name, txt)
        out[name] = json.loads(txt)
    return out


def test_tested_only_and_genes_column(tmp_path):
    d = tmp_path / "prot"
    make_proteins(d, fmt="diann", plant=("missing_by_group",), seed=2)
    ws = T.Workspace(d, tmp_path / "out")
    res = _run_tools(ws, [("prot_load", {}), ("prot_filter", {"group_field": "condition", "min_valid": 1}),
                          ("prot_process", {}), ("prot_de", {"group_field": "condition"})])
    n_tested = res["prot_de"]["contrasts"][0]["n_tested"]
    _run_tools(ws, [("prot_write_table", {"filename": "all.csv", "what": "de"}),
                    ("prot_write_table", {"filename": "tested.csv", "what": "de", "tested_only": True})])
    full, tested = pd.read_csv(ws.out_dir / "all.csv"), pd.read_csv(ws.out_dir / "tested.csv")
    assert full["p"].isna().any() and len(full) > len(tested) == n_tested
    assert tested["p"].notna().all() and list(tested.columns) == list(full.columns)
    assert "genes" in full.columns and full["genes"].notna().mean() > 0.9
    txt, err = T.execute(ws, "prot_write_table", {"filename": "x.csv", "what": "proteins", "tested_only": True})
    assert err and "what='de'" in txt


def test_gene_names_from_the_pg_matrix_when_the_table_has_none(tmp_path):
    d = tmp_path / "prot"
    make_proteins(d, fmt="diann", seed=1)
    pg = _matrix_without_genes(d)
    genes = dict(zip(pg["Protein.Group"].astype(str), pg["Genes"].fillna("").astype(str)))
    ws = T.Workspace(d, tmp_path / "out")
    res = _run_tools(ws, [("prot_load", {"file": "proteins.csv"})])["prot_load"]
    assert res["genes_from"]["file"] == "report.pg_matrix.tsv" and res["genes_from"]["filled"] > 0
    s = ws.assays["proteomics"]
    named = s.annot[s.annot["protein_ids"].map(genes).fillna("") != ""]
    assert (named["gene"] == named["protein_ids"].map(genes).str.split(";").str[0]).all()
    assert (named["label"] == named["gene"]).all()
    assert any(f.code == "proteomics.genes_from_other_table" for f in ws.findings.items)
    # replay from the recipe fills the same names
    r = proteomics.replay(s.recipe(), d, ArtifactStore(tmp_path / "replay"))
    assert list(r.annot["label"]) == list(s.annot["label"])
    # a table that has its own gene names is left alone
    ws2 = T.Workspace(d, tmp_path / "out2")
    res2 = _run_tools(ws2, [("prot_load", {"file": "report.pg_matrix.tsv"})])["prot_load"]
    assert "genes_from" not in res2


def test_genes_from_given_explicitly_and_methods_param():
    from benchanalyst import step_meta as sm
    props = T.TOOLS["prot_load"]["schema"]["function"]["parameters"]["properties"]
    assert "genes_from" in props
    assert "tested_only" in T.TOOLS["prot_write_table"]["schema"]["function"]["parameters"]["properties"]
    assert "genes_from" in [p.key for p in sm.meta_for("prot_load").params]
    assert "tested_only" in [p.key for p in sm.meta_for("prot_write_table").params]
