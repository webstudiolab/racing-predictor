"""Stage A fitting and walk forward evaluation (spec 9.2 to 9.4)."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from racepred.config import cfg
from racepred.model.clogit import CLogit
from racepred.model.gbm import GBMRanker, race_log_loss
from racepred.model.prep import Imputer, code_features
from racepred.model.stage_b import apply_stage_b, fit_stage_b, market_prob


@dataclass
class StageA:
    code: str
    algo: str
    imputer: Imputer
    estimator: object
    hyper: dict = field(default_factory=dict)

    @property
    def features(self) -> list[str]:
        return self.imputer.output_columns

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        return self.estimator.predict_proba(self.imputer.transform(df), df["race_id"].to_numpy())

    def contributions(self, df: pd.DataFrame) -> np.ndarray:
        return self.estimator.contributions(self.imputer.transform(df))


def _holdout_split(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Last training year held out; with under two years of data, the last quarter of dates."""
    end = df["date"].max()
    cut = end - pd.DateOffset(years=1)
    if df["date"].min() > cut - pd.DateOffset(years=1):
        dates = np.sort(df["date"].unique())
        cut = pd.Timestamp(dates[int(len(dates) * 0.75)]) if len(dates) > 3 else end
    return df[df["date"] < cut], df[df["date"] >= cut]


def within_race_spread(scores: np.ndarray, race_ids: np.ndarray) -> float:
    """Standard deviation of scores after removing each race's mean (what a race softmax sees)."""
    s = pd.Series(np.asarray(scores, dtype=float))
    return float((s - s.groupby(np.asarray(race_ids)).transform("mean")).std(ddof=0))


def fit_stage_a(train: pd.DataFrame, code: str, algo: str) -> StageA:
    cols = code_features(train, code)
    imp = Imputer().fit(train, cols)
    fit_part, hold = _holdout_split(train)
    if algo == "clogit":
        best, best_ll = float(cfg("model", "clogit_l2_options")[0]), np.inf
        if len(hold) and len(fit_part):
            Xf, Xh = imp.transform(fit_part), imp.transform(hold)
            for l2 in cfg("model", "clogit_l2_options"):
                m = CLogit(l2=float(l2)).fit(Xf, fit_part["race_id"].to_numpy(), fit_part["won"].to_numpy())
                ll = race_log_loss(m.predict_proba(Xh, hold["race_id"].to_numpy()), hold["won"].to_numpy())
                if ll < best_ll:
                    best, best_ll = float(l2), ll
        est = CLogit(l2=best).fit(imp.transform(train), train["race_id"].to_numpy(), train["won"].to_numpy())
        return StageA(code, algo, imp, est, {"l2": best})
    gbm = GBMRanker()
    if len(hold) and len(fit_part):
        tmp = GBMRanker().fit(
            imp.transform(fit_part), fit_part["race_id"].to_numpy(), fit_part["position"].to_numpy()
        )
        Xh, rh = imp.transform(hold), hold["race_id"].to_numpy()
        tmp.fit_beta(Xh, rh, hold["won"].to_numpy())
    gbm.fit(imp.transform(train), train["race_id"].to_numpy(), train["position"].to_numpy())
    if len(hold) and len(fit_part):
        # beta was fitted for tmp's score scale; the refit on all data can have a very different one.
        # Carry over beta x within-race spread on the held out races, not beta itself.
        full_spread = within_race_spread(gbm.scores(Xh), rh)
        if full_spread > 1e-12:
            gbm.beta = tmp.beta * within_race_spread(tmp.scores(Xh), rh) / full_spread
    return StageA(code, algo, imp, gbm, {"beta": gbm.beta, **gbm.params})


def quarters(first: str, last_date: pd.Timestamp) -> list[pd.Period]:
    """Calendar quarters from `first` to the last complete quarter before last_date."""
    q = pd.Period(first, freq="Q")
    end = pd.Period(last_date, freq="Q")
    if last_date < end.end_time.normalize():
        end -= 1
    out = []
    while q <= end:
        out.append(q)
        q += 1
    return out


def folds(data: pd.DataFrame, provisional: bool) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """(test start, test end exclusive) periods. Provisional: one split on the last 25% of dates."""
    if not provisional:
        qs = quarters(cfg("model", "walkforward_first_test_quarter"), data["date"].max())
        qs = [q for q in qs if (data["date"] < q.start_time).any()]
        if qs:
            return [(q.start_time, (q + 1).start_time) for q in qs]
    dates = np.sort(data["date"].unique())
    cut = pd.Timestamp(dates[int(len(dates) * 0.75)])
    return [(cut, pd.Timestamp(dates[-1]) + pd.Timedelta(days=1))]


def walk_forward(
    data: pd.DataFrame, code: str, provisional: bool = False, only_last: bool = False, algos=("clogit", "gbm")
) -> pd.DataFrame:
    """Out of sample predictions for every fold and algorithm."""
    fl = folds(data, provisional)
    if only_last:
        fl = fl[-1:]
    parts = []
    for start, end in fl:
        train = data[data["date"] < start]
        test = data[(data["date"] >= start) & (data["date"] < end)]
        if train["race_id"].nunique() < 20 or test.empty:
            continue
        out = test[["race_id", "horse_id", "date", "region", "won", "sp_decimal"]].copy()
        out["field_size"] = test["r_field_size"].to_numpy()
        out["p_market_sp"] = market_prob(test["sp_decimal"].to_numpy(), test["race_id"].to_numpy())
        for algo in algos:
            out[f"p_{algo}"] = fit_stage_a(train, code, algo).predict(test)
        out["fold_start"] = start
        parts.append(out)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def choose_and_combine(
    oos: pd.DataFrame, algos=("clogit", "gbm")
) -> tuple[str, dict, float, float, pd.DataFrame]:
    """Pick the algorithm with lower OOS log loss, then fit Stage B on its OOS predictions with SP."""
    lls = {
        a: race_log_loss(oos[f"p_{a}"].to_numpy(), oos["won"].to_numpy()) for a in algos if f"p_{a}" in oos
    }
    algo = min(lls, key=lls.get)
    d = oos.copy()
    d["p_model"] = d[f"p_{algo}"]
    full_priced = d.groupby("race_id")["p_market_sp"].transform(lambda s: s.notna().all())
    fit = d[full_priced]
    alpha, beta = fit_stage_b(
        fit["p_model"].to_numpy(),
        fit["p_market_sp"].to_numpy(),
        fit["race_id"].to_numpy(),
        fit["won"].to_numpy(),
    )
    d["p_final"] = apply_stage_b(
        d["p_model"].to_numpy(), d["p_market_sp"].to_numpy(), d["race_id"].to_numpy(), alpha, beta
    )
    return algo, lls, alpha, beta, d
