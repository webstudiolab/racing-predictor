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


def test_within_race_spread_ignores_race_level_shifts():
    import numpy as np
    import pytest

    from racepred.model.walkforward import within_race_spread

    races = np.array([1, 1, 2, 2])
    assert within_race_spread(np.array([0.0, 2.0, 10.0, 12.0]), races) == pytest.approx(1.0)
    assert within_race_spread(np.array([5.0, 5.0, 7.0, 7.0]), races) == 0.0


def test_gbm_beta_transfers_by_score_spread(monkeypatch):
    """A flat-scoring calibration model must not hand an extreme beta to the full refit."""
    import numpy as np
    import pandas as pd

    from racepred.model import walkforward as wf

    rng = np.random.default_rng(3)
    n_races, per = 80, 8
    race_id = np.repeat(np.arange(n_races), per)
    x = rng.normal(size=n_races * per)
    pos = pd.Series(-(x + 2.0 * rng.normal(size=x.size))).groupby(race_id).rank(method="first").to_numpy()
    df = pd.DataFrame(
        {
            "race_id": race_id,
            "horse_id": np.arange(n_races * per),
            "date": pd.Timestamp("2026-09-01") + pd.to_timedelta(race_id // 10, unit="D"),
            "x": x,
            "position": pos,
            "won": (pos == 1).astype(int),
        }
    )
    monkeypatch.setattr(wf, "code_features", lambda train, code: ["x"])
    st = wf.fit_stage_a(df, "jumps", "gbm")
    s = st.estimator.scores(df[["x"]].to_numpy())
    p = st.estimator.predict_proba(df[["x"]].to_numpy(), race_id)
    assert np.isfinite(st.estimator.beta) and st.estimator.beta * wf.within_race_spread(s, race_id) < 20
    assert p.min() > 1e-3  # no near-certain losers from a mis-scaled beta
    won = df["won"].to_numpy() == 1
    assert -np.log(p[won]).mean() < np.log(per)  # better than uniform on a noisy but real signal
