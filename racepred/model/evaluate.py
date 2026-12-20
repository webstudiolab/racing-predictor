"""Log loss, calibration, health and SP paper trading over out of sample predictions (spec 9.7)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from racepred.config import cfg


def per_race_log_loss(df: pd.DataFrame, col: str) -> float:
    w = df[df["won"] == 1]
    if w.empty:
        return float("nan")
    return float(-np.mean(np.log(np.clip(w[col].astype(float), 1e-12, 1))))


def calibration_table(df: pd.DataFrame, col: str = "p_final", bins: int = 10) -> list[dict]:
    d = df[[col, "won"]].dropna()
    if d.empty:
        return []
    d["bin"] = pd.qcut(d[col], bins, duplicates="drop", labels=False)
    t = d.groupby("bin").agg(predicted=(col, "mean"), actual=("won", "mean"), n=("won", "size")).reset_index()
    return t.to_dict("records")


def sp_paper_by_month(df: pd.DataFrame) -> list[dict]:
    """Flagged runners (value rules with SP as price), level stakes settled at SP."""
    v = cfg("value")
    d = df.copy()
    d["ev"] = d["p_final"] * d["sp_decimal"] - 1
    flag = (
        (d["ev"] >= v["min_ev"]) & d["sp_decimal"].between(v["min_price"], v["max_price"])
        & (d["p_final"] >= v["min_model_prob"]) & (d["field_size"] >= v["min_field_size"]) & (d["region"] == "GB")
    )  # fmt: skip
    f = d[flag]
    if f.empty:
        return []
    f = f.assign(pnl=np.where(f["won"] == 1, f["sp_decimal"] - 1, -1.0), month=f["date"].dt.strftime("%Y-%m"))
    t = f.groupby("month").agg(bets=("pnl", "size"), winners=("won", "sum"), pnl=("pnl", "sum")).reset_index()
    t["roi"] = t["pnl"] / t["bets"]
    return t.to_dict("records")


def health_summary(oos: pd.DataFrame) -> dict:
    """Over the last health_window_months of GB out of sample predictions."""
    gb = oos[oos["region"] == "GB"]
    if gb.empty:
        return {"health": "amber", "races": 0, "logloss_stage_b": None, "logloss_market": None}
    end = gb["date"].max()
    start = end - pd.DateOffset(months=int(cfg("model", "health_window_months")))
    w = gb[gb["date"] > start]
    w = w[w["p_market_sp"].notna()]
    lb, lm = per_race_log_loss(w, "p_final"), per_race_log_loss(w, "p_market_sp")
    monthly = []
    for m, g in w.groupby(w["date"].dt.strftime("%Y-%m")):
        monthly.append(
            {
                "month": m,
                "stage_b": per_race_log_loss(g, "p_final"),
                "market": per_race_log_loss(g, "p_market_sp"),
                "model": per_race_log_loss(g, "p_model"),
            }
        )
    return {
        "health": "green" if lb < lm else "amber",
        "races": int(w["race_id"].nunique()),
        "logloss_stage_b": lb,
        "logloss_market": lm,
        "logloss_model": per_race_log_loss(w, "p_model"),
        "monthly_logloss": monthly,
        "calibration": calibration_table(w),
        "sp_paper_by_month": sp_paper_by_month(w),
    }
