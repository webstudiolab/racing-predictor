"""Prediction for a date (spec 11.3 steps 4 and 5, refresh step 3)."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from racepred.clock import nominal_daily_utc
from racepred.config import cfg
from racepred.features.store import build_day_features, day_key
from racepred.model.registry import load_card, load_model
from racepred.model.stage_b import apply_stage_b
from racepred.pipeline.settle import update_paper_bets
from racepred.predict.value import add_value_columns
from racepred.storage import Storage

PRED_COLS = [
    "race_id", "horse_id", "created_utc", "run_kind", "code", "model_version", "p_model", "p_market", "p_final",
    "fair_odds", "price", "price_source", "price_captured_utc", "overround", "ev", "value_flag", "stake_level",
    "stake_kelly", "health",
]  # fmt: skip


def latest_prices(storage: Storage, day: dt.date, as_of: pd.Timestamp) -> pd.DataFrame:
    keys = [k for k in storage.list(f"prices/date={day.isoformat()}/") if k.endswith(".parquet")]
    if not keys:
        return pd.DataFrame(
            columns=["race_id", "horse_id", "price_decimal", "source", "captured_utc", "non_runner"]
        )
    p = pd.concat([storage.read_parquet(k) for k in keys], ignore_index=True)
    p["captured_utc"] = pd.to_datetime(p["captured_utc"], utc=True)
    p = p[p["captured_utc"] <= as_of].sort_values(["race_id", "horse_id", "captured_utc"], kind="mergesort")
    return p.drop_duplicates(["race_id", "horse_id"], keep="last")


def predict_day(
    storage: Storage,
    day: dt.date,
    run_kind: str = "morning",
    race_ids: list[int] | None = None,
    created: dt.datetime | pd.Timestamp | None = None,
) -> pd.DataFrame:
    created_ts = nominal_daily_utc(day) if run_kind == "morning" or created is None else pd.Timestamp(created)
    created_ts = (
        created_ts.tz_localize("UTC") if created_ts.tzinfo is None else created_ts.tz_convert("UTC")
    ).floor("s")
    feats = (
        storage.read_parquet(day_key(day))
        if storage.exists(day_key(day))
        else build_day_features(storage, day)
    )
    if feats.empty:
        return pd.DataFrame(columns=PRED_COLS)
    regions = [r.upper() for r in cfg("regions_predict")]
    feats = feats[feats["region"].isin(regions)]
    if race_ids is not None:
        feats = feats[feats["race_id"].isin(race_ids)]
    prices = latest_prices(storage, day, created_ts)
    nr = prices.loc[prices["non_runner"].astype(bool), ["race_id", "horse_id"]]
    if len(nr):
        feats = feats.merge(nr.assign(_nr=1), on=["race_id", "horse_id"], how="left")
        feats = feats[feats["_nr"].isna()].drop(columns="_nr")
        feats["r_field_size"] = feats.groupby("race_id")["horse_id"].transform("count")
    parts = []
    for code in cfg("model", "codes"):
        d = feats[feats["code"] == code].sort_values(["race_id", "horse_id"]).reset_index(drop=True).copy()
        bundle = load_model(storage, code)
        if d.empty or bundle is None:
            continue
        card = load_card(storage, code) or {}
        stage_a = bundle["stage_a"]
        d["p_model"] = stage_a.predict(d)
        d = d.merge(
            prices[["race_id", "horse_id", "price_decimal", "source", "captured_utc"]],
            on=["race_id", "horse_id"],
            how="left",
        )
        d = d.copy()
        d["price"] = d["price_decimal"].where(d["price_decimal"] > 1)
        inv = 1.0 / d["price"]
        d["overround"] = inv.groupby(d["race_id"]).transform("sum")
        d["p_market"] = inv / d["overround"]
        d["p_final"] = apply_stage_b(
            d["p_model"].to_numpy(),
            d["p_market"].to_numpy(),
            d["race_id"].to_numpy(),
            bundle["alpha"],
            bundle["beta"],
        )
        d = add_value_columns(d).copy()
        d["code"] = code
        d["model_version"] = bundle["version"]
        d["health"] = "amber" if card.get("provisional") else card.get("health", "amber")
        d["price_source"] = d["source"]
        d["price_captured_utc"] = d["captured_utc"]
        parts.append(d)
    if not parts:
        return pd.DataFrame(columns=PRED_COLS)
    out = pd.concat(parts, ignore_index=True)
    out["created_utc"] = created_ts
    out["run_kind"] = run_kind
    out = out[PRED_COLS].sort_values(["race_id", "horse_id"], kind="mergesort").reset_index(drop=True)
    for c in (
        "p_model",
        "p_market",
        "p_final",
        "fair_odds",
        "price",
        "overround",
        "ev",
        "stake_level",
        "stake_kelly",
    ):
        out[c] = out[c].astype("float32")
    for c in ("run_kind", "code", "model_version", "price_source", "health"):
        out[c] = out[c].astype("string")
    out["price_captured_utc"] = pd.to_datetime(out["price_captured_utc"], utc=True)
    out["value_flag"] = out["value_flag"].astype(bool)
    storage.write_parquet(f"predictions/date={day.isoformat()}/pred_{created_ts:%H%M%S}.parquet", out)
    latest_key = f"predictions/date={day.isoformat()}/latest.parquet"
    old = storage.read_parquet_or_empty(latest_key)
    if len(old):
        old = old[~old["race_id"].isin(out["race_id"])]
    latest = pd.concat([x for x in (old, out) if len(x)], ignore_index=True).sort_values(
        ["race_id", "horse_id"], kind="mergesort"
    )
    storage.write_parquet(latest_key, latest.reset_index(drop=True))
    update_paper_bets(storage, day)
    return out


def check_predictions(preds: pd.DataFrame) -> dict:
    """Acceptance criterion 4 checks."""
    sums = preds.groupby("race_id")["p_final"].sum()
    fair_ok = np.allclose(preds["fair_odds"], 1 / preds["p_final"], rtol=1e-5)
    from racepred.predict.value import value_flags

    f = preds[preds["value_flag"]]
    rules_ok = True
    if len(f):
        v = cfg("value")
        rules_ok = bool(
            ((f["p_final"] * f["price"] - 1 >= v["min_ev"] - 1e-6) & f["price"].between(v["min_price"], v["max_price"])
             & (f["p_final"] >= v["min_model_prob"])).all()
        )  # fmt: skip
    _ = value_flags
    return {
        "races": int(sums.size),
        "max_sum_error": float((sums - 1).abs().max()) if len(sums) else 0.0,
        "sums_ok": bool(((sums - 1).abs() <= 1e-4).all()),
        "fair_odds_ok": bool(fair_ok),
        "flag_rules_ok": rules_ok,
        "flags": int(preds["value_flag"].sum()),
    }
