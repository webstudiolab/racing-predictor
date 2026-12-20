"""Stage B (spec 9.5): p_final proportional to exp(alpha log p_model + beta log q)."""

from __future__ import annotations

import numpy as np

from racepred.model.clogit import CLogit, race_softmax


def market_prob(price: np.ndarray, race_ids: np.ndarray) -> np.ndarray:
    inv = np.where(np.asarray(price, dtype=float) > 1, 1.0 / np.asarray(price, dtype=float), np.nan)
    order_ids = np.asarray(race_ids)
    tot = np.bincount(np.unique(order_ids, return_inverse=True)[1], weights=np.nan_to_num(inv))
    return inv / tot[np.unique(order_ids, return_inverse=True)[1]]


def _design(p_model: np.ndarray, q: np.ndarray) -> np.ndarray:
    return np.column_stack([np.log(np.clip(p_model, 1e-9, 1)), np.log(np.clip(q, 1e-9, 1))])


def fit_stage_b(
    p_model: np.ndarray, q: np.ndarray, race_ids: np.ndarray, won: np.ndarray
) -> tuple[float, float]:
    ok = ~np.isnan(q) & ~np.isnan(p_model)
    # Keep only races where every runner has a price and there is one winner
    m = CLogit(l2=0.0, standardise=False).fit(
        _design(p_model[ok], q[ok]), np.asarray(race_ids)[ok], np.asarray(won)[ok]
    )
    return float(m.theta[0]), float(m.theta[1])


def apply_stage_b(
    p_model: np.ndarray, q: np.ndarray, race_ids: np.ndarray, alpha: float, beta: float
) -> np.ndarray:
    """Runners without a market price use p_model alone for that term (q is set to p_model)."""
    q = np.where(np.isnan(q), p_model, q)
    u = _design(p_model, q) @ np.array([alpha, beta])
    return race_softmax(u, np.asarray(race_ids))
