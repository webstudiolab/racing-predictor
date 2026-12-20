"""Conditional logit (spec 9.2): p_j = exp(x_j . theta) / sum_k exp(x_k . theta) within each race."""

from __future__ import annotations

import numpy as np
from scipy.optimize import minimize


def _segments(race_ids: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """race_ids must be sorted. Returns (segment start indices, segment index per row)."""
    change = np.r_[True, race_ids[1:] != race_ids[:-1]]
    starts = np.flatnonzero(change)
    seg = np.cumsum(change) - 1
    return starts, seg


def race_softmax(u: np.ndarray, race_ids: np.ndarray) -> np.ndarray:
    """Softmax of utilities within races. Rows need not be sorted."""
    order = np.argsort(race_ids, kind="mergesort")
    us, rs = u[order], race_ids[order]
    starts, seg = _segments(rs)
    mx = np.maximum.reduceat(us, starts)
    e = np.exp(us - mx[seg])
    p = e / np.add.reduceat(e, starts)[seg]
    out = np.empty_like(p)
    out[order] = p
    return out


def nll_and_grad(
    theta: np.ndarray, X: np.ndarray, starts: np.ndarray, seg: np.ndarray, won: np.ndarray, l2: float
):
    """Negative log likelihood (+ L2) and gradient. X sorted by race, `won` is 0/1 with one winner per race."""
    u = X @ theta
    mx = np.maximum.reduceat(u, starts)
    e = np.exp(u - mx[seg])
    denom = np.add.reduceat(e, starts)
    logsum = np.log(denom) + mx
    nll = -(np.sum(u * won) - np.sum(logsum)) + l2 * np.sum(theta**2)
    p = e / denom[seg]
    grad = -(X.T @ won - X.T @ p) + 2 * l2 * theta
    return nll, grad


class CLogit:
    algo = "clogit"

    def __init__(self, l2: float = 1.0, standardise: bool = True) -> None:
        self.l2 = l2
        self.standardise = standardise
        self.theta: np.ndarray | None = None
        self.mean: np.ndarray | None = None
        self.std: np.ndarray | None = None

    def _x(self, X: np.ndarray) -> np.ndarray:
        X = np.asarray(X, dtype=float)
        if not self.standardise:
            return X
        return (X - self.mean) / self.std

    def fit(self, X: np.ndarray, race_ids: np.ndarray, won: np.ndarray) -> CLogit:
        X = np.asarray(X, dtype=float)
        race_ids = np.asarray(race_ids)
        order = np.argsort(race_ids, kind="mergesort")
        X, race_ids, won = X[order], race_ids[order], np.asarray(won, dtype=float)[order]
        if self.standardise:
            self.mean = X.mean(axis=0)
            sd = X.std(axis=0)
            self.std = np.where(sd > 0, sd, 1.0)
        Xs = self._x(X)
        starts, seg = _segments(race_ids)
        res = minimize(
            nll_and_grad, np.zeros(X.shape[1]), args=(Xs, starts, seg, won, self.l2),
            jac=True, method="L-BFGS-B", options={"maxiter": 1000},
        )  # fmt: skip
        self.theta = res.x
        return self

    def utility(self, X: np.ndarray) -> np.ndarray:
        return self._x(X) @ self.theta

    def predict_proba(self, X: np.ndarray, race_ids: np.ndarray) -> np.ndarray:
        return race_softmax(self.utility(X), np.asarray(race_ids))

    def contributions(self, X: np.ndarray) -> np.ndarray:
        """Coefficient x standardised value, per feature."""
        return self._x(X) * self.theta
