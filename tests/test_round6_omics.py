"""Round 6 (group Q): gaps the held-out omics tasks showed. bulk_lookup / prot_lookup return named genes' stored DE
results (or why there is none); replicate_of= sums (bulk) or log2-averages (proteomics) technical runs per biological
sample, and a finding flags run names / sheet columns that look like technical repeats; the DE result says how block
and covariates entered, and a pairing written as numbers given as a covariate is flagged. Synthetic data only."""

import json

import numpy as np
import pandas as pd

from benchanalyst import tools as T  # (imports the bulk_ and prot_ tools)
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import bulkrna, omics_reps, proteomics
from benchanalyst.synth_bulkrna import make_counts
from benchanalyst.synth_proteomics import make_proteins


def _call(ws, name, args, ok=True):
    txt, err = T.execute(ws, name, args)
    assert bool(err) != ok, (name, txt)
    return json.loads(txt) if not err else txt


def _codes(res):
    return {f["code"] for f in res.get("findings", [])}


# ---------------------------------------------------------------- lookup
def test_bulk_lookup_by_symbol_id_alias_and_filtered_reason(tmp_path):
    d = tmp_path / "d"
    tr = make_counts(d, fmt="matrix", seed=3, n_per_group=4)
    ws = T.Workspace(d, tmp_path / "out")
    _call(ws, "bulk_load", {})
    _call(ws, "bulk_filter", {"group_field": "condition"})
    _call(ws, "bulk_normalize", {})
    _call(ws, "bulk_de", {"group_field": "condition"})
    s = ws.assays["bulkrna"]
    low = s.keep[~s.keep].index[0]
    gid = tr["de_genes"][0]
    sym = tr["symbols"][gid]
    res = _call(ws, "bulk_lookup", {"genes": [sym.lower(), gid + ".12", tr["symbols"][low], "SEPTIN2", "NOTAGENE"],
                                    "filename": "genes.csv"})
    rows = res["rows"]
    t = s.de_runs[list(s.de_runs)[-1]]["table"].set_index("feature")
    by = {r["query"]: r for r in rows}
    # by symbol (any case) and by versioned Ensembl ID: the stored DE row
    for q in (sym.lower(), gid + ".12"):
        r = by[q]
        assert r["status"] == "tested" and r["feature"] == gid
        for k in ("log2fc", "p", "fdr", "ci_low", "ave_expr"):        # stored exactly (the tool output is rounded)
            assert np.isclose(s.store.get(r["ids"][k]).value, t.at[gid, k], rtol=1e-12, atol=0)
            assert np.isclose(r[k], t.at[gid, k], rtol=1e-3, atol=1e-4)
    # a gene the expression filter removed: kept with the reason
    f = by[tr["symbols"][low]]
    assert f["status"] == "filtered" and "filterByExpr" in f["reason"] and f["log2fc"] is None
    assert f["samples_above_cutoff"] < f["samples_needed"] or f["total_reads"] < 15
    # an HGNC symbol finds the old symbol in the table (SEPT2 -> SEPTIN2)
    assert by["SEPTIN2"]["symbol"] == "SEPT2" and "HGNC" in by["SEPTIN2"]["matched_by"]
    assert by["NOTAGENE"]["status"] == "not found"
    out = pd.read_csv(ws.out_dir / "genes.csv")
    assert len(out) == 5 and {"status", "reason", "log2fc", "fdr", "mean_cpm"} <= set(out.columns)
    assert s.store.get(res["table"]) is not None
    # replay without the model gives the same lookup table and numbers
    r2 = bulkrna.replay(s.recipe(), d, ArtifactStore(tmp_path / "rep"))
    a = s.store.items[res["table"]]
    b = r2.store.items[res["table"]]
    ta = pd.read_csv(s.store.run_dir / a.path)
    tb = pd.read_csv(r2.store.run_dir / b.path)
    pd.testing.assert_frame_equal(ta, tb)
    assert "Named genes were read" in bulkrna.methods_text(s.recipe())


def test_prot_lookup_tested_untested_filtered_and_isoform(tmp_path):
    d = tmp_path / "d"
    make_proteins(d, fmt="maxquant", plant=("missing_by_group",), seed=2, n_per_group=4)
    ws = T.Workspace(d, tmp_path / "out")
    _call(ws, "prot_load", {})
    _call(ws, "prot_filter", {"group_field": "condition"})
    _call(ws, "prot_process", {})
    _call(ws, "prot_de", {"group_field": "condition"})
    s = ws.assays["proteomics"]
    t = s.de_runs[list(s.de_runs)[-1]]["table"]
    tested, untested = t[t.p.notna()].iloc[0], t[t.p.isna()].iloc[0]
    ann = s.annot
    con = ann[ann.contaminant].iloc[0]
    few = ann[(~s.keep) & ~ann.contaminant & ~ann.decoy & ~ann.only_by_site].iloc[0]
    q = [tested.label, tested.feature.split(";")[0] + "-2", con.protein_ids, untested.label, few.label]
    rows = _call(ws, "prot_lookup", {"proteins": q})["rows"]
    by = {r["query"]: r for r in rows}
    assert by[tested.label]["status"] == "tested"
    assert np.isclose(s.store.get(by[tested.label]["ids"]["log2fc"]).value, tested.log2fc)
    assert by[q[1]]["status"] == "tested" and "isoform" in by[q[1]]["matched_by"]
    assert by[con.protein_ids]["status"] == "filtered" and "contaminant" in by[con.protein_ids]["reason"]
    assert by[untested.label]["status"] == "not tested" and "too few observed" in by[untested.label]["reason"]
    assert by[few.label]["status"] == "filtered" and "too few valid values" in by[few.label]["reason"]
    r2 = proteomics.replay(s.recipe(), d, ArtifactStore(tmp_path / "rep"))
    a = {k: v.value for k, v in s.store.items.items() if v.kind == "number" and "/de/" in k}
    b = {k: v.value for k, v in r2.store.items.items() if v.kind == "number" and "/de/" in k}
    assert a and set(a) == set(b) and all(np.isclose(a[k], b[k], equal_nan=True) for k in a)


# ---------------------------------------------------------------- technical replicates
def _tech_counts(d, n_bio=4, n_tech=2, n_genes=1500, seed=0, names="lane"):
    """Null data (no true DE): biological NB counts per sample, each split into technical libraries (binomial
    thinning, as sequencing one library on several lanes does). Sheet: run, sample, condition, lane."""
    rng = np.random.default_rng(seed)
    mu = np.exp(rng.normal(4.0, 1.5, n_genes))
    runs, sheet = {}, []
    for g in ("control", "treated"):
        for b in range(n_bio):
            bio = f"{g[:4]}{b + 1}"
            r = 1 / 0.15
            tot = rng.negative_binomial(r, r / (r + mu * rng.uniform(1.5, 2.5)))
            left = tot.copy()
            for k in range(n_tech):
                part = left if k == n_tech - 1 else rng.binomial(left, 1 / (n_tech - k))
                left = left - part
                run = f"{bio}_L00{k + 1}" if names == "lane" else f"run{len(runs) + 1:02d}"
                runs[run] = part
                sheet.append({"run": run, "sample": bio, "condition": g, "lane": f"L00{k + 1}"})
    d.mkdir(parents=True, exist_ok=True)
    tab = pd.DataFrame(runs, index=[f"ENSG{100000 + i:011d}" for i in range(n_genes)])
    tab.insert(0, "symbol", [f"GENE{i + 1}" for i in range(n_genes)])
    tab.index.name = "gene_id"
    tab.reset_index().to_csv(d / "counts.csv", index=False)
    pd.DataFrame(sheet).to_csv(d / "samples.csv", index=False)
    return tab, pd.DataFrame(sheet)


def test_bulk_technical_libraries_are_summed_and_keep_the_false_positive_rate(tmp_path):
    d = tmp_path / "d"
    tab, sheet = _tech_counts(d, seed=4)
    # without replicate_of: run names look like lanes of one library -> a finding; the runs are 16 "samples"
    ws = T.Workspace(d, tmp_path / "o1")
    r = _call(ws, "bulk_load", {"sample_sheet": "samples.csv"})
    assert "bulkrna.technical_replicates_possible" in _codes(r) and len(r["samples"]) == 16
    _call(ws, "bulk_filter", {"group_field": "condition"})
    _call(ws, "bulk_normalize", {})
    _call(ws, "bulk_de", {"group_field": "condition", "method": "voom"})
    p_runs = ws.assays["bulkrna"].de_runs[list(ws.assays["bulkrna"].de_runs)[-1]]["table"]["p"]
    # with replicate_of: 8 biological samples, counts summed, lane (run-level) left out of the sheet
    ws2 = T.Workspace(d, tmp_path / "o2")
    r2 = _call(ws2, "bulk_load", {"sample_sheet": "samples.csv", "replicate_of": "sample"})
    assert sorted(r2["samples"]) == sorted(sheet["sample"].unique())
    assert "bulkrna.technical_replicates_possible" not in _codes(r2)
    s2 = ws2.assays["bulkrna"]
    assert np.array_equal(s2.counts["cont1"].to_numpy(), tab[["cont1_L001", "cont1_L002"]].sum(axis=1).to_numpy())
    assert r2["technical_replicates"]["run_level_columns_left_out"] == ["lane"]
    assert "condition" in s2.sheet.columns and s2.store.get("bulk/cont1/n_runs").value == 2
    _call(ws2, "bulk_filter", {"group_field": "condition"})
    _call(ws2, "bulk_normalize", {})
    _call(ws2, "bulk_de", {"group_field": "condition", "method": "voom"})
    p_bio = s2.de_runs[list(s2.de_runs)[-1]]["table"]["p"]
    fp_runs, fp_bio = float((p_runs < 0.05).mean()), float((p_bio < 0.05).mean())
    assert fp_bio < 0.08 and fp_runs > 1.5 * fp_bio, (fp_runs, fp_bio)
    assert "summed per biological sample" in bulkrna.methods_text(s2.recipe())
    # replay sums the same way
    rep = bulkrna.replay(s2.recipe(), d, ArtifactStore(tmp_path / "rep"))
    assert rep.counts.equals(s2.counts)


def test_replicate_of_errors_and_mapping(tmp_path):
    d = tmp_path / "d"
    _tech_counts(d, n_bio=3, seed=1)
    ws = T.Workspace(d, tmp_path / "o")
    txt = _call(ws, "bulk_load", {"sample_sheet": "samples.csv", "replicate_of": "culture"}, ok=False)
    assert "no column 'culture'" in txt
    m = {f"{g}{b}_L00{k}": f"{g}{b}" for g in ("cont", "trea") for b in (1, 2, 3) for k in (1, 2)}
    r = _call(ws, "bulk_load", {"sample_sheet": "samples.csv", "replicate_of": m})
    assert len(r["samples"]) == 6 and r["technical_replicates"]["from"] == "replicate_of mapping"


def _tech_proteins(d, n_bio=3, n_tech=3, n_prot=800, seed=0, miss=0.05):
    """Null data: log2 abundance per protein + biological sample effect (SD 0.4) + injection noise (SD 0.1); some
    injections miss a value. Runs are named r01, r02 ...; the sheet's culture column names the biological sample."""
    rng = np.random.default_rng(seed)
    base = rng.normal(24, 2, n_prot)
    cols, sheet = {}, []
    for g in ("control", "treated"):
        for b in range(n_bio):
            bio = base + rng.normal(0, 0.4, n_prot)
            for k in range(n_tech):
                run = f"r{len(cols) + 1:02d}"
                v = bio + rng.normal(0, 0.1, n_prot)
                v[rng.random(n_prot) < miss] = np.nan
                cols[run] = 2 ** v
                sheet.append({"run": run, "culture": f"{g}_c{b + 1}", "condition": g, "injection": k + 1})
    d.mkdir(parents=True, exist_ok=True)
    tab = pd.DataFrame(cols)
    tab.insert(0, "gene", [f"PRT{i + 1}" for i in range(n_prot)])
    tab.insert(0, "protein", [f"P{10000 + i}" for i in range(n_prot)])
    tab.to_csv(d / "proteins.csv", index=False)
    pd.DataFrame(sheet).to_csv(d / "samples.csv", index=False)
    return tab, pd.DataFrame(sheet)


def test_prot_technical_runs_are_log2_averaged(tmp_path):
    d = tmp_path / "d"
    tab, sheet = _tech_proteins(d, seed=5)
    ws = T.Workspace(d, tmp_path / "o1")
    r = _call(ws, "prot_load", {"file": "proteins.csv", "sample_sheet": "samples.csv"})
    hint = [f for f in r["findings"] if f["code"] == "proteomics.technical_replicates_possible"]
    assert hint and "'culture'" in hint[0]["message"] and "order" in hint[0]["message"]
    _call(ws, "prot_filter", {"group_field": "condition"})
    _call(ws, "prot_process", {})
    _call(ws, "prot_de", {"group_field": "condition"})
    p_runs = ws.assays["proteomics"].de_runs[list(ws.assays["proteomics"].de_runs)[-1]]["table"]["p"].dropna()
    ws2 = T.Workspace(d, tmp_path / "o2")
    r2 = _call(ws2, "prot_load", {"file": "proteins.csv", "sample_sheet": "samples.csv", "replicate_of": "culture"})
    assert sorted(r2["samples"]) == sorted(sheet["culture"].unique())
    s2 = ws2.assays["proteomics"]
    runs = sheet.loc[sheet.culture == "control_c1", "run"].tolist()
    want = np.log2(tab[runs]).mean(axis=1, skipna=True)
    assert np.allclose(np.log2(s2.raw["control_c1"]), want, equal_nan=True)
    _call(ws2, "prot_filter", {"group_field": "condition"})
    _call(ws2, "prot_process", {})
    res = _call(ws2, "prot_de", {"group_field": "condition"})
    p_bio = s2.de_runs[list(s2.de_runs)[-1]]["table"]["p"].dropna()
    fp_runs, fp_bio = float((p_runs < 0.05).mean()), float((p_bio < 0.05).mean())
    assert fp_bio < 0.09 and fp_runs > 1.5 * fp_bio, (fp_runs, fp_bio)
    assert res["samples_per_group"] == {"control": 3, "treated": 3}
    assert "averaged per biological sample" in proteomics.methods_text(s2.recipe())


def test_technical_hint_rules():
    assert omics_reps.technical_hint(["S1_inj1", "S1_inj2", "S2_inj1", "S2_inj2"])["by"] == "names"
    assert omics_reps.technical_hint(["WT_rep1", "WT_rep2", "KO_rep1", "KO_rep2"]) is None
    assert omics_reps.technical_hint(["Ctr1", "Ctr2", "Tr1", "Tr2"]) is None
    # a paired design (donor in both conditions) is not a technical-replicate column
    sh = pd.DataFrame({"donor": ["d1", "d1", "d2", "d2", "d3", "d3"], "condition": ["a", "b"] * 3},
                      index=[f"s{i}" for i in range(6)])
    assert omics_reps.technical_hint(list(sh.index), sh) is None
    sh2 = pd.DataFrame({"mouse": ["m1", "m1", "m2", "m2", "m3", "m3"], "condition": ["a", "a", "a", "b", "b", "b"]},
                       index=[f"s{i}" for i in range(6)])
    assert omics_reps.technical_hint(list(sh2.index), sh2) is None      # m2 spans conditions: not technical
    sh3 = sh2.assign(condition=["a", "a", "b", "b", "b", "b"])
    assert omics_reps.technical_hint(list(sh3.index), sh3)["column"] == "mouse"


# ---------------------------------------------------------------- block vs covariate
def _passage_counts(d, seed=0, n_genes=1200):
    """Cells at passages 3-6, each passage one control and one treated culture, except passage 6 (treated only);
    a strong passage effect that is not linear in the passage number, and 10% of genes truly changed (log2FC 1)."""
    rng = np.random.default_rng(seed)
    mu = np.exp(rng.normal(4.5, 1.3, n_genes))
    pas_eff = {3: 0.0, 4: 1.2, 5: -0.8, 6: 1.0}
    lfc = np.where(np.arange(n_genes) < n_genes // 10, 1.0, 0.0)
    gene_pas = rng.normal(0, 1, n_genes)
    cols, sheet = {}, []
    for p in (3, 4, 5, 6):
        for g in (("control", "treated") if p < 6 else ("treated",)):
            m = mu * 2 ** (pas_eff[p] * gene_pas + lfc * (g == "treated"))
            r = 1 / 0.03
            name = f"{g[:4]}_p{p}"
            cols[name] = rng.negative_binomial(r, r / (r + m))
            sheet.append({"sample": name, "condition": g, "passage": str(p)})
    d.mkdir(parents=True, exist_ok=True)
    tab = pd.DataFrame(cols, index=[f"ENSG{200000 + i:011d}" for i in range(n_genes)])
    tab.index.name = "gene_id"
    tab.reset_index().to_csv(d / "counts.csv", index=False)
    pd.DataFrame(sheet).to_csv(d / "samples.csv", index=False)
    return lfc, tab.index


def test_block_vs_numeric_covariate_findings_and_terms(tmp_path):
    d = tmp_path / "d"
    lfc, genes = _passage_counts(d, seed=2)
    ws = T.Workspace(d, tmp_path / "o")
    _call(ws, "bulk_load", {})
    _call(ws, "bulk_filter", {"group_field": "condition"})
    _call(ws, "bulk_normalize", {})
    s = ws.assays["bulkrna"]
    out = {}
    for label, args in (("none", {}), ("covariate", {"covariates": ["passage"]}), ("block", {"block": "passage"})):
        r = _call(ws, "bulk_de", {"group_field": "condition", "method": "voom", "name": label, **args})
        t = s.de_runs[label]["table"].set_index("feature")
        out[label] = (r, t)
    r_none, r_cov, r_blk = out["none"][0], out["covariate"][0], out["block"][0]
    assert "bulkrna.pairing_not_modelled" in _codes(r_none)
    assert "bulkrna.pairing_as_numeric_covariate" in _codes(r_cov)
    assert "slope" in r_cov["design_terms"]["passage"]
    assert "bulkrna.pairing_as_numeric_covariate" not in _codes(r_blk)
    assert r_blk["design_terms"]["passage"].startswith("block: a factor (4 levels)")
    truth = pd.Series(lfc, index=genes)
    err = {k: float((t["log2fc"] - truth.reindex(t.index)).abs().median()) for k, (_, t) in out.items()}
    calls = {k: t.index[t["fdr"] < 0.05] for k, (_, t) in out.items()}
    true_calls = {k: int((truth.reindex(c) != 0).sum()) for k, c in calls.items()}
    # blocking finds the changed genes (few false calls) and estimates the fold changes better; a slope over the
    # passage numbers does not remove a passage effect that is not linear, so it finds almost none
    assert true_calls["block"] >= 0.5 * (truth != 0).sum() and len(calls["block"]) - true_calls["block"] < \
        0.2 * len(calls["block"]), (len(calls["block"]), true_calls["block"])
    assert len(calls["covariate"]) < len(calls["block"]) / 3 and len(calls["none"]) < len(calls["block"]) / 3
    assert err["block"] < err["covariate"] and err["block"] < err["none"], err
    assert "passage was a blocking factor" in bulkrna.methods_text(s.recipe())


def test_prot_numeric_donor_covariate_flagged(tmp_path):
    d = tmp_path / "d"
    rng = np.random.default_rng(0)
    n = 300
    base = rng.normal(24, 2, n)
    cols, sheet = {}, []
    for donor in (1, 2, 3, 4):
        de = rng.normal(0, 1, n)
        for g in ("control", "treated"):
            cols[f"{g}_{donor}"] = 2 ** (base + de + rng.normal(0, 0.2, n))
            sheet.append({"sample": f"{g}_{donor}", "condition": g, "donor": donor})
    d.mkdir()
    tab = pd.DataFrame(cols)
    tab.insert(0, "protein", [f"P{20000 + i}" for i in range(n)])
    tab.to_csv(d / "proteins.csv", index=False)
    pd.DataFrame(sheet).to_csv(d / "samples.csv", index=False)
    ws = T.Workspace(d, tmp_path / "o")
    _call(ws, "prot_load", {"file": "proteins.csv", "sample_sheet": "samples.csv"})
    _call(ws, "prot_filter", {})
    _call(ws, "prot_process", {"normalization": "none"})
    r = _call(ws, "prot_de", {"group_field": "condition", "covariates": ["donor"]})
    assert "proteomics.pairing_as_numeric_covariate" in _codes(r)
    r = _call(ws, "prot_de", {"group_field": "condition", "block": "donor"})
    assert "proteomics.pairing_as_numeric_covariate" not in _codes(r) and "block" in r["design_terms"]["donor"]


# ---------------------------------------------------------------- the real harness: replay audit passes
def _ack(messages):
    try:
        res = json.loads(messages[-1]["content"])
        items = res.get("open_findings") or res.get("remaining") or []
    except (json.JSONDecodeError, AttributeError, TypeError):
        items = []
    return [("acknowledge", {"key": f["key"], "handling": "reported with a caveat in the report"})
            for f in items if f.get("key")] or [("list_artifacts", {"prefix": ""})]


def _finish(messages):
    aid = None
    for m in reversed(messages):
        try:
            items = json.loads(m["content"]) if m.get("role") == "tool" else None
        except (json.JSONDecodeError, TypeError):
            items = None
        if isinstance(items, list):
            aid = next((a["id"] for a in items if isinstance(a, dict) and a.get("kind") == "number"
                        and isinstance(a.get("value"), (int, float)) and np.isfinite(a["value"])), None)
            if aid:
                break
    return [("finish", {"report": "The analysis followed the recorded steps; technical runs were combined per "
                                  "biological sample." + (f" One stored result: [[{aid}]]." if aid else "")})]


def _audited(tmp_path, steps, prefix):
    from conftest import ScriptedClient

    from benchanalyst import agent, audit
    from benchanalyst.agent import AgentConfig
    steps = steps + [[("verify", {})], _ack, _ack, [("list_artifacts", {"prefix": prefix})]] + [_finish] * 5
    run = tmp_path / "run"
    meta = agent.analyze(tmp_path / "d", run, AgentConfig(max_turns=len(steps) + 10), client=ScriptedClient(steps))
    assert meta["finished"], meta
    errors = [e for e in map(json.loads, (run / "trajectory.jsonl").read_text().splitlines())
              if e.get("event") == "tool" and e.get("is_error") and e.get("name") != "finish"]
    assert not errors, [(e["name"], str(e.get("content") or e.get("result") or "")[:300]) for e in errors]
    res = audit.audit(run, tmp_path / "d", replay=True, timeout=900, write=False)
    rep = res.get("replay") or {}
    assert rep.get("ok"), rep.get("error") or rep.get("stderr_tail")
    assert rep["artifacts"]["mismatch"] == 0, rep["mismatch"]
    assert res["verdict"] == "PASS", [r for r in res["reasons"] if r["level"] != "note"]
    return run


def test_bulk_replicates_and_lookup_replay_and_audit_pass(tmp_path):
    _tech_counts(tmp_path / "d", n_bio=3, n_genes=800, seed=2)
    (tmp_path / "d" / "experiment.md").write_text("Bulk RNA-seq, treated vs control; each library was sequenced on "
                                                  "two lanes (samples.csv: run, sample, condition, lane).\n")
    run = _audited(tmp_path, [
        [("read_file", {"name": "experiment.md"})],
        [("bulk_load", {"sample_sheet": "samples.csv", "replicate_of": "sample"})],
        [("bulk_filter", {"group_field": "condition"})], [("bulk_normalize", {})],
        [("bulk_de", {"group_field": "condition", "method": "voom"})],
        [("bulk_lookup", {"genes": ["GENE5", "gene700", "NOTAGENE"], "filename": "genes.csv"})],
        [("bulk_write_table", {"filename": "de_results.csv", "what": "de"})]], "bulk/de")
    recipe = json.loads((run / "recipe.json").read_text())
    assert (run / "genes.csv").exists() and "summed per biological sample" in bulkrna.methods_text(recipe["assays"]["bulkrna"])


def test_prot_replicates_and_lookup_replay_and_audit_pass(tmp_path):
    _tech_proteins(tmp_path / "d", n_prot=400, seed=3)
    (tmp_path / "d" / "experiment.md").write_text("Proteomics, treated vs control; three injections per culture "
                                                  "(samples.csv: run, culture, condition, injection).\n")
    run = _audited(tmp_path, [
        [("read_file", {"name": "experiment.md"})],
        [("prot_load", {"file": "proteins.csv", "sample_sheet": "samples.csv", "replicate_of": "culture"})],
        [("prot_filter", {"group_field": "condition"})], [("prot_process", {})],
        [("prot_de", {"group_field": "condition"})],
        [("prot_lookup", {"proteins": ["PRT3", "P10010", "nope"], "filename": "lookup.csv"})]], "prot/de")
    assert (run / "lookup.csv").exists()
