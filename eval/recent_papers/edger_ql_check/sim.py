"""Simulate NB counts, run benchanalyst's edger_ql port, write inputs for edgeR."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[3]))
from benchanalyst.assays import omics_de as ode
out = sys.argv[1]; seed = int(sys.argv[2]); n_per = int(sys.argv[3])
rng = np.random.default_rng(seed)
G = 3000
base = np.exp(rng.normal(3.5, 2.0, G))
disp = 0.05 + 0.6 / np.sqrt(base)
grp = np.repeat([0, 1], n_per)
fc = np.ones(G); de = rng.choice(G, 300, replace=False); fc[de] = np.exp(rng.choice([-1, 1], 300) * rng.uniform(0.7, 2.0, 300))
libsz = rng.uniform(0.7, 1.4, 2 * n_per)
mu = base[:, None] * libsz[None, :] * np.where(grp[None, :] == 1, fc[:, None], 1.0)
r = 1 / disp[:, None]
C = rng.negative_binomial(r, r / (r + mu))
C[:20, grp == 1] = 0                                # genes with a group of zeros
keep = (C / C.sum(0) * 1e6 >= 1).sum(1) >= n_per     # a filterByExpr-like filter
C = C[keep]
pd.DataFrame(C).to_csv(f"{out}/counts.csv", index=False)
lib = C.sum(0).astype(float)                         # norm factors 1: compare the model, not TMM
X = np.column_stack([np.ones(2 * n_per), grp])
tabs, info = ode.edger_ql(C, X, lib, {"t": np.array([0.0, 1.0])})
t = tabs["t"]; t.to_csv(f"{out}/port.csv", index=False)
print(list(t.columns)); print({k: v for k, v in info.items() if not hasattr(v, '__len__') or isinstance(v, str)})
