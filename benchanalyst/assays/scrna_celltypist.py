"""CellTypist predictions as evidence for scRNA annotation (scrna_celltypist).

CellTypist (Dominguez Conde et al. 2022, Science 376:eabl5197; celltypist 1.7.1, MIT licence) is a logistic-regression
classifier trained per reference atlas. Here it is evidence beside the marker scores, never the label source: its
per-cluster vote is shown in scrna_markers and scrna_annotate, and a finding says when it puts a cluster in another
lineage than its label. Models are read from a local folder (no network during an analysis); a missing model gives the
command that downloads it. The model registry (celltypist_models.json) records each model's version, source,
licence, scope (all cells, or immune / vascular cells only) and the studies it was trained on, so provenance names
them and an evaluation can leave out data the model has seen.

Prediction is CellTypist's own 'best match' rule (models.Model.predict_labels_and_prob), computed in chunks: the
cells' log1p counts-per-10k of the model's genes, scaled with the model's scaler (clipped at 10), times the
coefficients; the label is the class with the largest decision score, the confidence its logistic probability.
Majority voting is over the session's clusters (each cluster's most frequent label), not CellTypist's own
over-clustering, so the vote matches the clusters being named.
"""

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

REGISTRY_FILE = Path(__file__).with_name("celltypist_models.json")
ENV_DIR = "BENCHANALYST_CELLTYPIST_MODELS"
CHUNK = 4000


class CelltypistError(ValueError):
    pass


@lru_cache(maxsize=1)
def registry():
    return json.loads(REGISTRY_FILE.read_text())


def model_dirs():
    """Folders searched, in order (environment.celltypist_dirs: $BENCHANALYST_CELLTYPIST_MODELS, then CellTypist's own
    $CELLTYPIST_FOLDER or ~/.celltypist, data/models)."""
    try:
        from ..environment import celltypist_dirs
        return celltypist_dirs()
    except ImportError:
        return [Path(os.environ.get(ENV_DIR) or (Path.home() / ".celltypist" / "data" / "models"))]


def model_path(name):
    dirs = model_dirs()
    for d in dirs:
        if (d / f"{name}.pkl").is_file():
            return d / f"{name}.pkl"
    return dirs[0] / f"{name}.pkl"


def model_info(name):
    name = str(name).removesuffix(".pkl")
    info = registry()["models"].get(name)
    if info is None:
        raise CelltypistError(f"unknown CellTypist model {name!r}; registered models: {sorted(registry()['models'])}")
    return name, info


def choose(tags, developing=False, tissue_text=""):
    """(model name, why) for the tissue tags (scrna_reference.tissue_tags) and stage: the registry's auto rules, first
    match; tissues without a model get the immune model (its votes count only for immune clusters)."""
    low = str(tissue_text or "").lower()
    tags = set(tags or ())
    for rule in registry()["auto"]:
        if rule.get("developing") is not None and bool(rule["developing"]) != bool(developing):
            continue
        if rule.get("tags") and not (set(rule["tags"]) & tags):
            continue
        if rule.get("words") and not any(w in low for w in rule["words"]):
            continue
        return rule["model"], rule["why"]
    return registry()["default"], "no model for this tissue: the immune model, for the immune cells only"


def missing_message(name, path):
    where = ", ".join(str(d) for d in model_dirs())
    return (f"CellTypist model {name} is not in {where} (no download during an analysis). Download it once, "
            f"with network access, before the analysis: python -c \"import celltypist; "
            f"celltypist.models.download_models(model=['{name}.pkl'])\" (saves to ~/.celltypist/data/models), or put "
            f"{name}.pkl in a folder and set {ENV_DIR} to it.")


def load(name):
    """(classifier, scaler, info) of a registered model from the local folder; info adds file, sha256, n_features."""
    import pickle
    name, info = model_info(name)
    path = model_path(name)
    if not path.is_file():
        raise CelltypistError(missing_message(name, path))
    raw = path.read_bytes()
    obj = pickle.loads(raw)
    clf, scaler = obj["Model"], obj["Scaler_"]
    desc = obj.get("description") or {}
    out = dict(info, model=name, file=str(path), sha256=hashlib.sha256(raw).hexdigest(),
               n_features=int(len(clf.features)), n_cell_types=int(len(clf.classes_)),
               file_version=desc.get("version", ""), file_date=desc.get("date", ""))
    return clf, scaler, out


def predict(clf, scaler, X, var_names):
    """Per cell: (label, confidence) arrays, and the number of the model's genes found. X: cells x genes,
    log1p counts per 10k (sparse or dense); var_names: gene symbols."""
    from scipy import sparse
    from scipy.special import expit
    feats = np.asarray(clf.features).astype(str)
    pos = {g: i for i, g in enumerate(map(str, var_names))}
    have = [i for i, g in enumerate(feats) if g in pos]
    if not have:
        raise CelltypistError("none of the model's genes are in the data (CellTypist models use gene symbols)")
    cols = [pos[feats[i]] for i in have]
    mean = scaler.mean_[have] if getattr(scaler, "with_mean", True) else 0.0
    sd = scaler.scale_[have]
    coef = clf.coef_[:, have]
    icpt = clf.intercept_
    classes = np.asarray(clf.classes_).astype(str)
    X = sparse.csr_matrix(X)
    labels, conf = [], []
    for s in range(0, X.shape[0], CHUNK):
        x = X[s:s + CHUNK][:, cols].toarray().astype(np.float64)
        z = (x - mean) / sd
        z[z > 10] = 10
        sc = z @ coef.T + icpt
        if sc.ndim == 1 or sc.shape[1] == 1:
            sc = np.column_stack([-sc.ravel(), sc.ravel()])
        k = sc.argmax(1)
        labels.append(classes[k])
        conf.append(expit(sc[np.arange(len(k)), k]))
    return np.concatenate(labels), np.concatenate(conf), len(have)


def votes(labels, groups, conf=None):
    """{group: {label, frac, second, second_frac, n, mean_conf}} of per-cell labels within each group."""
    df = pd.DataFrame({"g": np.asarray(groups).astype(str), "l": np.asarray(labels).astype(str)})
    if conf is not None:
        df["c"] = np.asarray(conf, float)
    out = {}
    for g, sub in df.groupby("g", sort=False):
        vc = sub["l"].value_counts(normalize=True)
        top = vc.index[0]
        out[g] = {"label": str(top), "frac": float(vc.iloc[0]), "n": int(len(sub)),
                  "second": str(vc.index[1]) if len(vc) > 1 else None,
                  "second_frac": float(vc.iloc[1]) if len(vc) > 1 else 0.0,
                  "mean_conf": float(sub.loc[sub["l"] == top, "c"].mean()) if "c" in sub else None}
    return out


def training_note(info):
    src = info.get("training_sources") or []
    if not src:
        return "training sources not recorded"
    return "; ".join(f"{s.get('study')}" + (f" ({s['doi']})" if s.get("doi") else "") for s in src)
