"""Fixed pipeline with no LLM: unsupervised clustering with default settings.

Per FCS file, cluster the four fluorescence channels with a Gaussian mixture
(k=5, the number of expert populations, which is generous) and with k-means
(k=5). No gating logic and no names, so this scores gating F1 only.

Usage: python baseline_nollm.py --task data/task_hsct --out runs/nollm_gmm
"""

import argparse
from pathlib import Path

import flowio
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.mixture import GaussianMixture
from sklearn.preprocessing import StandardScaler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--method", choices=["gmm", "kmeans"], default="gmm")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    rows = []
    for fcs in sorted(Path(args.task).glob("*.fcs")):
        f = flowio.FlowData(str(fcs))
        x = np.reshape(f.events, (-1, f.channel_count))
        x = StandardScaler().fit_transform(x)
        if args.method == "gmm":
            lab = GaussianMixture(args.k, random_state=args.seed).fit_predict(x)
        else:
            lab = KMeans(args.k, random_state=args.seed, n_init=10).fit_predict(x)
        rows.append(pd.DataFrame({"subject": fcs.stem, "event_index": np.arange(len(lab)), "population": lab}))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    pd.concat(rows).to_csv(out / "predictions.csv", index=False)


if __name__ == "__main__":
    main()
