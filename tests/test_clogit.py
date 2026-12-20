from __future__ import annotations

import numpy as np
from scipy.optimize import approx_fprime

from racepred.model.clogit import CLogit, _segments, nll_and_grad


def _simulate(n_races=3000, k=3, seed=1):
    rng = np.random.default_rng(seed)
    theta = np.array([1.0, -0.5, 0.25])[:k]
    sizes = rng.integers(4, 12, n_races)
    race = np.repeat(np.arange(n_races), sizes)
    X = rng.normal(size=(len(race), k))
    u = X @ theta + rng.gumbel(size=len(race))
    won = np.zeros(len(race))
    starts = np.r_[0, np.cumsum(sizes)[:-1]]
    for s, n in zip(starts, sizes, strict=True):
        won[s + np.argmax(u[s : s + n])] = 1
    return X, race, won, theta


def test_gradient_matches_finite_differences():
    X, race, won, _ = _simulate(200)
    starts, seg = _segments(race)
    theta = np.array([0.3, -0.2, 0.1])
    _, g = nll_and_grad(theta, X, starts, seg, won, 0.5)
    num = approx_fprime(theta, lambda t: nll_and_grad(t, X, starts, seg, won, 0.5)[0], 1e-6)
    assert np.allclose(g, num, rtol=1e-4, atol=1e-3)


def test_probabilities_sum_to_one_per_race():
    X, race, won, _ = _simulate(300)
    m = CLogit(l2=0.1).fit(X, race, won)
    p = m.predict_proba(X, race)
    sums = np.bincount(race, weights=p)
    assert np.allclose(sums, 1.0)


def test_recovers_known_theta():
    X, race, won, theta = _simulate(4000)
    m = CLogit(l2=0.0, standardise=False).fit(X, race, won)
    assert np.all(np.abs(m.theta - theta) < 0.1)
