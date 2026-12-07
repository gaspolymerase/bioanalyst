"""Copy-number signal for malignant cells in tumour samples (eval/SCRNA-DIAGNOSIS-4.md): arm-level shifts per cluster and
sample against normal reference cells, malignant suggestions only with tumour metadata, the finding when malignant
clusters get normal names, the scrna_cnv tool and its replay."""

import json

import anndata as ad
import numpy as np
import pandas as pd
import pytest

import benchanalyst.tools_scrna  # noqa: F401  (registers the scrna_* tools)
from benchanalyst import tools as T
from benchanalyst.artifacts import ArtifactStore
from benchanalyst.assays import scrna_cnv as cnv
from benchanalyst.assays.scrna import CELL_TYPE, ScrnaSession, replay

EPI = ["EPCAM", "KRT8", "KRT18", "KRT19", "CDH1", "CLDN4", "ELF3"]
IMM = ["PTPRC", "CORO1A", "LCP1", "CD52", "LAPTM5", "CD3D", "CD3E", "CD3G", "CD2", "TRAC"]
GAIN, LOSS = ("7p", "7q", "20q", "13q"), ("18q", "8p")


def tumour_h5ad(path, n=240, seed=5, tumour=True):
    rng = np.random.default_rng(seed)
    pos = cnv.positions()
    auto = pos[pos["chrom"].isin(cnv.AUTOSOMES)]
    genes = list(dict.fromkeys(list(auto["gene"].iloc[::4]) + EPI + IMM))
    p = pos.reindex([g.upper() for g in genes])
    arm = np.array([cnv.arm_of(c, s) if isinstance(c, str) else None for c, s in zip(p["chrom"], p["start"])])
    base = rng.lognormal(-1.0, 1.2, len(genes))
    gi = {g: i for i, g in enumerate(genes)}
    X, obs = [], []
    for pop in ("tcell", "normal_epi", "malignant"):
        rate = np.tile(base, (n, 1))
        if pop == "tcell":
            rate[:, [gi[g] for g in IMM]] = 40.0
        else:
            rate[:, [gi[g] for g in EPI]] = 40.0
        if pop == "malignant":
            rate[:, np.isin(arm, GAIN)] *= 1.8
            rate[:, np.isin(arm, LOSS)] *= 0.5
        lib = rng.lognormal(np.log(4000), 0.25, n)
        rate = rate / rate.sum(1, keepdims=True)
        X.append(rng.poisson(rate * lib[:, None]).astype(np.float32))
        for i in range(n):
            donor = f"d{i % 2}" if pop == "malignant" else f"d{i % 4}"
            normal_sample = pop != "malignant" and donor in ("d2", "d3")
            dis = "colorectal cancer" if (tumour and not normal_sample) else "normal"
            obs.append({"pop": pop, "donor_id": donor, "disease": dis, "tissue": "sigmoid colon"})
    a = ad.AnnData(X=np.vstack(X), obs=pd.DataFrame(obs, index=[f"c{i}" for i in range(len(obs))]),
                   var=pd.DataFrame(index=genes))
    a.write_h5ad(path)
    return a


def _session(tmp, tumour=True):
    data = tmp / "task"
    data.mkdir()
    truth = tumour_h5ad(data / "t.h5ad", tumour=tumour)
    s = ScrnaSession(ArtifactStore(tmp / "run"))
    s.load(["t.h5ad"], lambda n: data / n, auto_sample_key=True)
    s.process(n_hvg=600, n_pcs=15, resolution=0.4)
    s.markers(n=5)
    return data, truth, s


@pytest.fixture(scope="module")
def tum(tmp_path_factory):
    return _session(tmp_path_factory.mktemp("cnv"))


def _major(s, truth, labels):
    lab = pd.Series(labels, index=s.proc.obs_names)
    return pd.crosstab(truth.obs.loc[lab.index, "pop"], lab).idxmax(axis=1).to_dict()


def test_metadata_words_and_arms():
    assert cnv.is_tumour_text("colorectal cancer") and cnv.is_tumour_text("lung adenocarcinoma")
    assert not cnv.is_tumour_text("normal") and not cnv.is_tumour_text("adjacent normal tissue")
    assert not cnv.is_tumour_text("non-tumour tissue")
    assert cnv.arm_of("8", 10e6) == "8p" and cnv.arm_of("8", 100e6) == "8q" and cnv.arm_of("X", 1e6) is None
    assert cnv.names_malignant("malignant cell") and not cnv.names_malignant("colonocyte")
    assert len(cnv.positions()) > 19000


def test_malignant_clusters_are_suggested_and_normal_ones_are_not(tum):
    data, truth, s = tum
    sug = s._suggestions()[0]
    grp = s.proc.obs["leiden"].astype(str).values
    major = _major(s, truth, [sug[g]["label"] for g in grp])
    assert major["malignant"] == cnv.MALIGNANT_LABEL
    assert major["normal_epi"] != cnv.MALIGNANT_LABEL
    assert major["tcell"] != cnv.MALIGNANT_LABEL
    calls = s._reference()["cnv"]["calls"]
    mal = [g for g in calls.index if calls.loc[g, "call"] == "malignant"]
    arms = " ".join(calls.loc[mal, "arms"])
    assert "+20q" in arms or "+7q" in arms or "-18q" in arms


def test_normal_names_on_malignant_clusters_get_a_finding_and_the_tool_reports(tum):
    data, truth, s = tum
    sug = s._suggestions()[0]
    mapping = {g: ("enterocyte" if v["label"] == cnv.MALIGNANT_LABEL else v["label"]) for g, v in sug.items()}
    s.annotate(mapping=mapping)
    f = [x for x in s.annot_findings if x.code == "scrna.malignant_named_normal"]
    assert f and f[0].severity == "warn" and set(f[0].evidence["fix"].values()) == {cnv.MALIGNANT_LABEL}
    s.annotate(accept_suggested=True)
    assert not [x for x in s.annot_findings if x.code == "scrna.malignant_named_normal"]
    assert _major(s, truth, s.proc.obs[CELL_TYPE].astype(str).values)["malignant"] == cnv.MALIGNANT_LABEL
    rep = s.cnv_report()
    assert rep["malignant"] and rep["tumour_metadata"] == ["disease"]
    assert all(rep["clusters"][g]["call"] == "malignant" for g in rep["malignant"])
    assert s.store.get("scrna/fig/cnv") is not None
    r = replay(s.recipe(), data, ArtifactStore(data.parent / "rep"))
    assert any(o["op"] == "cnv_report" for o in r.ops)
    assert (r.table("cell_labels")["cell_type"].values == s.table("cell_labels")["cell_type"].values).all()


def test_no_malignant_call_without_tumour_metadata(tmp_path):
    data, truth, s = _session(tmp_path, tumour=False)
    sug = s._suggestions()[0]
    assert not any(v["label"] == cnv.MALIGNANT_LABEL for v in sug.values())
    rep = s.cnv_report()                 # the scores are shown, nothing is called malignant
    assert not rep["malignant"] and "note" in rep
    ws = T.Workspace(data, tmp_path / "ws")
    T.execute(ws, "scrna_load", {"files": ["t.h5ad"]})
    T.execute(ws, "scrna_process", {"n_hvg": 600, "n_pcs": 15, "resolution": 0.4})
    text, err = T.execute(ws, "scrna_cnv", {})
    assert not err and "clusters" in json.loads(text)
