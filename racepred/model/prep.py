"""Training data selection (spec 9.1) and missing value handling (spec 8.9)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from racepred.config import cfg
from racepred.features.build import feature_columns


def training_rows(feats: pd.DataFrame, code: str) -> pd.DataFrame:
    df = feats[(feats["code"] == code) & feats["won"].notna()]
    df = df[df["date"] >= pd.Timestamp(cfg("train_start"))]
    df = df[df["region"].isin(["GB", "IRE"])]
    winners = df.groupby("race_id")["won"].transform("sum")
    finishers = (df["status"] == "finished").groupby(df["race_id"]).transform("sum")
    df = df[(winners == 1) & (finishers > 0)]
    return df.sort_values(["race_id", "horse_id"], kind="mergesort").reset_index(drop=True)


def code_features(feats: pd.DataFrame, code: str) -> list[str]:
    cols = feature_columns(feats)
    if code == "flat":
        cols = [c for c in cols if not c.startswith("r_race_type_")]
    else:
        cols = [c for c in cols if c != "d_draw_bias"]
    return cols


class Imputer:
    """Median fill; `{name}_missing` flags for features with > 1% missing in training data."""

    def fit(self, df: pd.DataFrame, cols: list[str]) -> Imputer:
        X = df[cols].astype(float)
        miss = X.isna().mean()
        self.cols = [c for c in cols if miss[c] < 1.0 and X[c].nunique(dropna=True) > 1]
        self.flags = [c for c in self.cols if miss[c] > 0.01]
        self.medians = {c: float(X[c].median()) for c in self.cols}
        return self

    @property
    def output_columns(self) -> list[str]:
        return self.cols + [f"{c}_missing" for c in self.flags]

    def transform(self, df: pd.DataFrame) -> np.ndarray:
        n = len(df)
        out = np.empty((n, len(self.cols) + len(self.flags)))
        for i, c in enumerate(self.cols):
            v = df[c].to_numpy(dtype=float, na_value=np.nan) if c in df.columns else np.full(n, np.nan)
            out[:, i] = np.where(np.isnan(v), self.medians[c], v)
        for j, c in enumerate(self.flags):
            v = df[c].to_numpy(dtype=float, na_value=np.nan) if c in df.columns else np.full(n, np.nan)
            out[:, len(self.cols) + j] = np.isnan(v)
        return out
