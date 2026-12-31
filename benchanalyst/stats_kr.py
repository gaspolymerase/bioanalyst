"""Kenward-Roger small-sample inference for the fixed effects of a linear mixed model.

The adjusted covariance of the fixed effects and the denominator degrees of freedom of Kenward and Roger (1997), as
R's pbkrtest computes them (vcovAdj, KRmodcomp; also what lmerTest's ddf="Kenward-Roger" and emmeans use): the
covariance of the data is written as V = sum_k theta_k G_k (one theta per random-effect variance or covariance and
the residual variance), the REML estimates of theta are refined by Fisher scoring, and then

    Phi_A = Phi + 2 Phi U Phi,   U = sum_ij W_ij (Q_ij - P_i Phi P_j),   W = 2 I_E^-1

with Phi = (X' V^-1 X)^-1, P_i = -X' V^-1 G_i V^-1 X, Q_ij = X' V^-1 G_i V^-1 G_j V^-1 X and I_E the expected REML
information tr(P G_i P G_j) (P the REML projection). A contrast L (one row: a t-test; several: an F-test) gets the
degrees of freedom and F scaling of pbkrtest's .KR_adjust. V is block-diagonal by the statsmodels group, so every
quantity is a sum over groups and large data sets cost little.

Supported: statsmodels MixedLM fits (one grouping factor, random intercept and slopes with a free covariance, and
variance components inside the groups, e.g. a nested random intercept). Checked against published pbkrtest and
emmeans output (tests/test_stats_kr.py). Raises StatsError when a variance is estimated on its boundary (pbkrtest
then uses a generalised inverse; here the caller falls back to Satterthwaite, then between-within) or the model is
not supported.
"""

import math

import numpy as np
from scipy import stats as sps

from .stats import StatsError

MAX_GROUP_ROWS = 3000        # one group larger than this: refuse (dense per-group matrices)
T_INFERENCE_KR = ("t reference with Kenward-Roger degrees of freedom and the Kenward-Roger adjusted standard errors "
                  "computed from the REML fit (as pbkrtest and lmerTest's ddf=\"Kenward-Roger\"); the Wald z results "
                  "(unadjusted standard errors) are kept as p_z")


class _Design:
    """Per-group design of a statsmodels MixedLM model and the G matrices of its covariance parameters."""

    def __init__(self, fit):
        m = fit.model
        self.p = int(m.k_fe)
        self.q = int(m.k_re)
        k_vc = int(getattr(m, "k_vc", 0) or 0)
        self.groups = []
        tri = [(i, j) for j in range(self.q) for i in range(j, self.q)]     # lower triangle, column-wise (R order)
        self.labels = [f"re[{i},{j}]" for i, j in tri] + \
            [f"vc[{nm}]" for nm in (list(m.exog_vc.names) if k_vc else [])] + ["residual"]
        for gi, (X, Z, y) in enumerate(zip(m.exog_li, m.exog_re_li, m.endog_li)):
            X, Z, y = np.asarray(X, float), np.asarray(Z, float), np.asarray(y, float)
            n = len(y)
            if n > MAX_GROUP_ROWS:
                raise StatsError(f"Kenward-Roger: a group has {n} rows (more than {MAX_GROUP_ROWS})")
            G = []
            for i, j in tri:
                E = np.zeros((self.q, self.q))
                E[i, j] = E[j, i] = 1.0
                G.append(Z @ E @ Z.T)
            for v in range(k_vc):
                M = np.asarray(m.exog_vc.mats[v][gi], float)
                G.append(M @ M.T if M.size else np.zeros((n, n)))
            G.append(np.eye(n))
            self.groups.append((X, y, G))
        self.K = len(self.labels)
        self.tri = tri
        k_re = len(tri)
        cov_re = np.atleast_2d(np.asarray(fit.cov_re, float))
        start = [cov_re[i, j] for i, j in tri]
        if k_vc:
            start += [float(v) for v in np.asarray(fit.vcomp, float)]
        start.append(float(fit.scale))
        self.start = np.array(start, float)
        self.k_re, self.k_vc = k_re, k_vc

    def valid(self, theta):
        if theta[-1] <= 0 or np.any(theta[self.k_re:self.k_re + self.k_vc] < 0):
            return False
        if self.q:
            C = np.zeros((self.q, self.q))
            for t, (i, j) in zip(theta[:self.k_re], self.tri):
                C[i, j] = C[j, i] = t
            if np.linalg.eigvalsh(C).min() < 0:
                return False
        return True

    def parts(self, theta, full=True):
        """REML deviance, its gradient in theta, the expected information tr(P G_i P G_j) and (full) the pieces
        Kenward-Roger needs: Phi, beta, P (list), Q (dict)."""
        p, K = self.p, self.K
        XtVX, XtVy, logdet = np.zeros((p, p)), np.zeros(p), 0.0
        per = []
        for X, y, G in self.groups:
            V = sum(t * g for t, g in zip(theta, G))
            try:
                c = np.linalg.cholesky(V)
            except np.linalg.LinAlgError:
                raise StatsError("Kenward-Roger: the fitted covariance is not positive definite") from None
            ci = np.linalg.inv(c)
            Vi = ci.T @ ci
            logdet += 2 * float(np.log(np.diag(c)).sum())
            VX = Vi @ X
            XtVX += X.T @ VX
            XtVy += VX.T @ y
            per.append((X, y, G, Vi, VX))
        Phi = np.linalg.inv(XtVX)
        beta = Phi @ XtVy
        P = [np.zeros((p, p)) for _ in range(K)]
        Q = {(a, b): np.zeros((p, p)) for a in range(K) for b in range(a, K)}
        Kt = np.zeros((K, K))
        trVG, yPGPy, rss = np.zeros(K), np.zeros(K), 0.0
        for X, y, G, Vi, VX in per:
            r = y - X @ beta
            a = Vi @ r
            rss += float(r @ a)
            H = [g @ Vi for g in G]                   # G_k V^-1
            O = [h @ X for h in H]                    # G_k V^-1 X
            for k in range(K):
                P[k] -= O[k].T @ VX
                trVG[k] += float(np.trace(H[k]))
                yPGPy[k] += float(a @ G[k] @ a)
                for b in range(k, K):
                    Q[(k, b)] += O[k].T @ Vi @ O[b]
                    Kt[k, b] += float(np.sum(H[k].T * H[b]))
        for k in range(K):
            for b in range(k):
                Kt[k, b] = Kt[b, k]
        dev = logdet + float(np.linalg.slogdet(XtVX)[1]) + rss
        grad = np.array([trVG[k] + float(np.sum(Phi * P[k])) - yPGPy[k] for k in range(K)])
        IE = np.zeros((K, K))
        for i in range(K):
            PhiPi = Phi @ P[i]
            for j in range(i, K):
                IE[i, j] = IE[j, i] = Kt[i, j] - 2 * float(np.sum(Phi * Q[(i, j)])) + \
                    float(np.sum(PhiPi * (P[j] @ Phi)))
        return {"deviance": dev, "grad": grad, "info": IE, "Phi": Phi, "beta": beta, "P": P, "Q": Q}


def reml_fit(fit, max_iter=200):
    """REML estimates of the covariance parameters of a statsmodels MixedLM fit, refined by Fisher scoring from
    statsmodels' estimates. Returns (design, theta, parts at theta). Raises StatsError at a boundary."""
    if not getattr(fit.model, "reml", True):
        raise StatsError("Kenward-Roger needs a REML fit")
    D = _Design(fit)
    theta = D.start.copy()
    if not D.valid(theta):
        theta = np.maximum(theta, 1e-8 * max(1.0, abs(theta[-1])))
    cur = D.parts(theta)
    for _ in range(max_iter):
        try:
            step = np.linalg.solve(cur["info"], cur["grad"])
        except np.linalg.LinAlgError:
            raise StatsError("Kenward-Roger: the REML information matrix is singular") from None
        t, new = 1.0, None
        while t > 1e-10:
            cand = theta - t * step
            if D.valid(cand):
                try:
                    pc = D.parts(cand)
                    if pc["deviance"] <= cur["deviance"] + 1e-12 * abs(cur["deviance"]):
                        new = (cand, pc)
                        break
                except StatsError:
                    pass
            t /= 2
        if new is None:
            break
        moved = float(np.max(np.abs(new[0] - theta) / np.maximum(np.abs(theta), 1e-8 * abs(theta[-1]))))
        theta, cur = new
        if moved < 1e-10:
            break
    scale = max(abs(theta[-1]), 1e-300)
    var_idx = [k for k, (i, j) in enumerate(D.tri) if i == j] + list(range(D.k_re, D.k_re + D.k_vc))
    if any(theta[k] <= 1e-6 * scale for k in var_idx) or \
            np.max(np.abs(cur["grad"])) > 1e-3 * max(1.0, abs(cur["deviance"])):
        raise StatsError("Kenward-Roger: a variance is estimated on its boundary (or the REML fit did not converge)")
    if D.q > 1:
        C = np.zeros((D.q, D.q))
        for tv, (i, j) in zip(theta[:D.k_re], D.tri):
            C[i, j] = C[j, i] = tv
        ev = np.linalg.eigvalsh(C)
        if ev.min() <= 1e-8 * max(1.0, float(np.abs(ev).max())):
            raise StatsError("Kenward-Roger: the random-effects covariance is on its boundary")
    return D, theta, cur


def kr_parts(fit):
    """{"Phi": unadjusted covariance, "PhiA": Kenward-Roger adjusted covariance, "beta", "P", "W", "theta",
    "labels"} for a statsmodels MixedLM REML fit (lists of plain numbers via to_plain())."""
    D, theta, cur = reml_fit(fit)
    Phi, P, Q, IE = cur["Phi"], cur["P"], cur["Q"], cur["info"]
    K = D.K
    ev = np.linalg.eigvalsh(IE)
    W = 2 * (np.linalg.inv(IE) if np.min(np.abs(ev)) > 1e-10 else np.linalg.pinv(IE))
    U = np.zeros_like(Phi)
    for i in range(K - 1):
        for j in range(i + 1, K):
            U += W[i, j] * (Q[(i, j)] - P[i] @ Phi @ P[j])
    U = U + U.T
    for i in range(K):
        U += W[i, i] * (Q[(i, i)] - P[i] @ Phi @ P[i])
    PhiA = Phi + 2 * Phi @ U @ Phi
    return {"Phi": Phi, "PhiA": PhiA, "beta": cur["beta"], "P": P, "W": W, "theta": theta, "labels": D.labels}


def to_plain(parts):
    return {"Phi": parts["Phi"].tolist(), "PhiA": parts["PhiA"].tolist(), "beta": parts["beta"].tolist(),
            "P": [x.tolist() for x in parts["P"]], "W": parts["W"].tolist()}


def from_plain(d):
    return {"Phi": np.asarray(d["Phi"], float), "PhiA": np.asarray(d["PhiA"], float),
            "beta": np.asarray(d["beta"], float), "P": [np.asarray(x, float) for x in d["P"]],
            "W": np.asarray(d["W"], float)}


def kr_test(parts, L, beta_h=0.0):
    """Kenward-Roger test of L beta = beta_h (pbkrtest's .KR_adjust). L: a vector (t-test) or a matrix with q rows
    (F-test). Returns {ndf, ddf, F, F_unscaled, F_scaling, p, estimate (L beta), se (adjusted, for one row),
    se_unadjusted}."""
    Phi, PhiA, P, W, beta = parts["Phi"], parts["PhiA"], parts["P"], parts["W"], parts["beta"]
    L = np.atleast_2d(np.asarray(L, float))
    q = int(np.linalg.matrix_rank(L))
    Theta = L.T @ np.linalg.solve(L @ Phi @ L.T, L)
    TP = Theta @ Phi
    K = len(P)
    A1 = A2 = 0.0
    us = [TP @ P[i] @ Phi for i in range(K)]
    for i in range(K):
        for j in range(i, K):
            e = 1.0 if i == j else 2.0
            A1 += e * W[i, j] * float(np.trace(us[i])) * float(np.trace(us[j]))
            A2 += e * W[i, j] * float(np.sum(us[i] * us[j].T))
    B = (A1 + 6 * A2) / (2 * q)
    g = ((q + 1) * A1 - (q + 4) * A2) / ((q + 2) * A2) if A2 else 0.0
    den = 3 * q + 2 * (1 - g)
    c1, c2, c3 = g / den, (q - g) / den, (q + 2 - g) / den
    V0, V1, V2 = 1 + c1 * B, 1 - c2 * B, 1 - c3 * B
    V0 = 0.0 if abs(V0) < 1e-10 else V0
    ratio = (1 - A2 / q) / V1 if V1 else 0.0
    rho = (ratio ** 2) * V0 / V2 / q if V2 else float("inf")
    ddf = 4 + (q + 2) / (q * rho - 1) if q * rho != 1 else float("inf")
    scaling = 1.0 if abs(ddf - 2) < 1e-2 else ddf * (1 - A2 / q) / (ddf - 2)
    est = L @ beta - beta_h
    wald = float(est @ np.linalg.solve(L @ PhiA @ L.T, est))
    Fu = wald / q
    F = scaling * Fu
    ok = math.isfinite(ddf) and ddf > 0
    p = float(sps.f.sf(F, q, ddf)) if ok else float("nan")
    out = {"ndf": q, "ddf": float(ddf) if ok else None, "F": F, "F_unscaled": Fu, "F_scaling": float(scaling),
           "p": p, "estimate": est.tolist()}
    if L.shape[0] == 1:
        out["se"] = float(math.sqrt(max(L[0] @ PhiA @ L[0], 0.0)))
        out["se_unadjusted"] = float(math.sqrt(max(L[0] @ Phi @ L[0], 0.0)))
    return out


def kr_df(parts, L):
    """The Kenward-Roger denominator df of a contrast (None when undefined)."""
    try:
        return kr_test(parts, L)["ddf"]
    except (ValueError, ZeroDivisionError, np.linalg.LinAlgError):
        return None
