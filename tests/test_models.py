from __future__ import annotations

import numpy as np
import pandas as pd

from racepred.model.registry import load_card, promote
from racepred.model.stage_b import apply_stage_b, fit_stage_b, market_prob
from racepred.model.walkforward import quarters


def test_quarters_last_complete():
    qs = quarters("2021Q1", pd.Timestamp("2021-12-20"))
    assert [str(q) for q in qs] == ["2021Q1", "2021Q2", "2021Q3"]
    assert [str(q) for q in quarters("2021Q1", pd.Timestamp("2021-12-31"))][-1] == "2021Q4"


def test_market_prob_removes_overround():
    q = market_prob(np.array([2.0, 3.0, 4.0, 2.0, 2.0]), np.array([1, 1, 1, 2, 2]))
    assert np.isclose(q[:3].sum(), 1) and np.isclose(q[3:].sum(), 1)


def test_stage_b_recovers_weights():
    rng = np.random.default_rng(3)
    n_races, size = 4000, 8
    race = np.repeat(np.arange(n_races), size)
    pm = rng.dirichlet(np.ones(size), n_races).ravel()
    q = rng.dirichlet(np.ones(size), n_races).ravel()
    true = apply_stage_b(pm, q, race, 0.6, 0.5)
    won = np.zeros(len(race))
    for r in range(n_races):
        s = slice(r * size, (r + 1) * size)
        won[r * size + rng.choice(size, p=true[s] / true[s].sum())] = 1
    a, b = fit_stage_b(pm, q, race, won)
    assert abs(a - 0.6) < 0.1 and abs(b - 0.5) < 0.1
    p = apply_stage_b(pm, q, race, a, b)
    assert np.allclose(np.bincount(race, weights=p), 1)


def test_replacement_rule(storage):
    promote(storage, "flat", "flat-1", {"version": "flat-1", "logloss_stage_b": 2.000})
    storage.write_json("models/flat/flat-1/model_card.json", {"version": "flat-1", "logloss_stage_b": 2.000})
    ok, _ = promote(storage, "flat", "flat-2", {"version": "flat-2", "logloss_stage_b": 2.0015})
    assert not ok and load_card(storage, "flat")["version"] == "flat-1"
    ok, _ = promote(storage, "flat", "flat-3", {"version": "flat-3", "logloss_stage_b": 2.0009})
    assert ok
