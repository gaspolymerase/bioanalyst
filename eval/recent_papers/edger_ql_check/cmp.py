import sys, numpy as np, pandas as pd
for d in sys.argv[1:]:
    p = pd.read_csv(f"{d}/port.csv"); e = pd.read_csv(f"{d}/edger.csv")
    def rel(a, b): a, b = np.asarray(a, float), np.asarray(b, float); return np.nanmax(np.abs(a - b) / np.maximum(np.abs(b), 1e-12))
    lp, le = -np.log10(p.p.clip(1e-300)), -np.log10(e.PValue.clip(1e-300))
    sig_p, sig_e = p.fdr < 0.05, e.FDR < 0.05
    print(d, f"genes {len(p)}  logFC max abs diff {np.max(np.abs(p.log2fc - e.logFC)):.2e}  disp max rel {rel(p.dispersion, e.disp):.2e}  "
          f"F max rel {rel(p.F, e.F):.2e}  -log10p max abs {np.max(np.abs(lp - le)):.2e}  FDR<0.05 port {sig_p.sum()} edgeR {sig_e.sum()} both {(sig_p & sig_e).sum()}")
