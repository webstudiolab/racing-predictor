"""EV, value flags and staking (spec 9.5, 9.6)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from racepred.config import cfg


def full_kelly(p: float | np.ndarray, price: float | np.ndarray) -> np.ndarray:
    p, price = np.asarray(p, dtype=float), np.asarray(price, dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        return (p * price - 1) / (price - 1)


def kelly_fraction(p, price) -> np.ndarray:
    v = cfg("value")
    f = float(v["kelly_fraction"]) * full_kelly(p, price)
    return np.clip(np.nan_to_num(f, nan=0.0), 0.0, float(v["max_stake_fraction"]))


def kelly_stake(p, price) -> np.ndarray:
    pounds = kelly_fraction(p, price) * float(cfg("value", "bank"))
    return np.floor(pounds * 100 + 0.5 + 1e-9) / 100  # half up: 15.625 -> 15.63


def value_flags(df: pd.DataFrame) -> pd.Series:
    """df needs p_final, price, r_field_size, region."""
    v = cfg("value")
    ev = df["p_final"] * df["price"] - 1
    return (
        (ev >= v["min_ev"])
        & df["price"].between(v["min_price"], v["max_price"])
        & (df["p_final"] >= v["min_model_prob"])
        & (df["r_field_size"] >= v["min_field_size"])
        & (df["region"].astype(str).str.upper() == "GB")
    ).fillna(False)


def add_value_columns(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["fair_odds"] = 1.0 / out["p_final"]
    out["ev"] = out["p_final"] * out["price"] - 1
    out["value_flag"] = value_flags(out).astype(bool)
    out["stake_level"] = np.where(out["value_flag"], 1.0, 0.0)
    out["stake_kelly"] = np.where(out["value_flag"], kelly_stake(out["p_final"], out["price"].fillna(0)), 0.0)
    return out
