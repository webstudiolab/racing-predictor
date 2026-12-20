"""LightGBM lambdarank with race softmax calibration (spec 9.3)."""

from __future__ import annotations

import numpy as np
from scipy.optimize import minimize_scalar

from racepred.config import cfg
from racepred.model.clogit import race_softmax


def rank_labels(position: np.ndarray) -> np.ndarray:
    pos = np.nan_to_num(np.asarray(position, dtype=float), nan=99)
    return np.select([pos == 1, pos == 2, pos == 3], [3, 2, 1], 0)


def _groups(race_ids: np.ndarray) -> np.ndarray:
    _, counts = np.unique(race_ids, return_counts=True)
    return counts


def race_log_loss(p: np.ndarray, won: np.ndarray) -> float:
    w = np.asarray(won) == 1
    return float(-np.mean(np.log(np.clip(p[w], 1e-12, 1))))


class GBMRanker:
    algo = "gbm"

    def __init__(self, params: dict | None = None) -> None:
        self.params = dict(params or cfg("model", "gbm"))
        self.beta = 1.0
        self.model = None

    def fit(self, X, race_ids, position, X_cal=None, race_cal=None, won_cal=None) -> GBMRanker:
        import lightgbm as lgb

        order = np.argsort(race_ids, kind="mergesort")
        X, race_ids, position = np.asarray(X)[order], np.asarray(race_ids)[order], np.asarray(position)[order]
        p = self.params
        self.model = lgb.LGBMRanker(
            objective="lambdarank", n_estimators=p["n_estimators"], learning_rate=p["learning_rate"],
            num_leaves=p["num_leaves"], min_child_samples=p["min_data_in_leaf"], colsample_bytree=p["feature_fraction"],
            subsample=p["bagging_fraction"], subsample_freq=p["bagging_freq"], verbose=-1, random_state=7,
            deterministic=True, force_row_wise=True, n_jobs=1,
        )  # fmt: skip
        self.model.fit(X, rank_labels(position), group=_groups(race_ids))
        if X_cal is not None and len(X_cal):
            self.fit_beta(X_cal, race_cal, won_cal)
        return self

    def scores(self, X) -> np.ndarray:
        return self.model.predict(np.asarray(X, dtype=float))

    def fit_beta(self, X, race_ids, won) -> None:
        s = self.scores(X)
        race_ids, won = np.asarray(race_ids), np.asarray(won)
        res = minimize_scalar(
            lambda b: race_log_loss(race_softmax(b * s, race_ids), won), bounds=(0.01, 20), method="bounded"
        )
        self.beta = float(res.x)

    def predict_proba(self, X, race_ids) -> np.ndarray:
        return race_softmax(self.beta * self.scores(X), np.asarray(race_ids))

    def contributions(self, X) -> np.ndarray:
        """SHAP values (pred_contrib=True), without the bias column, scaled by beta."""
        c = self.model.predict(np.asarray(X, dtype=float), pred_contrib=True)
        return c[:, :-1] * self.beta
